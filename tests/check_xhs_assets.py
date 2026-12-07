"""Check XHS payload integrity and reprojection precision against source PLYs.

Run from the workspace root: python3 site/tests/check_xhs_assets.py
"""
from pathlib import Path
import gzip
import hashlib
import json
import sys
import numpy as np

site = Path(__file__).resolve().parents[1]
root = site.parent
sys.path.insert(0, str(root))
from ply_to_packed import read_vertices

viewer = site / 'assets/viewer'
catalog = json.loads((viewer / 'scene-catalog.json').read_text())
sources = {
    'xhs-kso4hrfo46el7tjit2j': 'kSo4Hrfo46El7TjiT2J-lateral-0.05-zoom-0.2',
    'xhs-nywh5fnqjpxqexs6yty': 'nywh5FnQJPXQExS6Yty-lateral-0.03-zoom-0.2',
}

def digest(path):
    checksum = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            checksum.update(chunk)
    return checksum.digest()

for scene in catalog['scenes']:
    if scene['id'] not in sources:
        continue
    source = root / 'Mono4D/outputs_demo_xhs_1207-v2_2videos' / sources[scene['id']]
    manifest = json.loads((viewer / scene['data'] / 'manifest.json').read_text())
    calibration = json.loads((viewer / scene['calibration']).read_text())
    info = json.loads((source / 'infer_info.json').read_text())
    assert len(manifest['frames']) == len(calibration['frames']) == info['num_frames']
    assert manifest['positionEncoding'] == 'signed-log'
    assert digest(source / 'renderings_uncompressed/all_frames.mp4') == digest(
        viewer / scene['data'] / '../reference.mp4')
    original = [source / 'ply_uncompressed/bg.ply'] + sorted(
        (source / 'ply_uncompressed').glob('fg_frame_*.ply'))
    assert len(original) == 1 + len(manifest['frames'])
    camera_root = (root / 'Mono4D/dataset_vepfs/demo_xhs_processed_0915/vggt-omega' /
                   ('vggt_omega_' + sources[scene['id']].split('-lateral-')[0]))
    def extrinsic(frame):
        result = np.eye(4)
        result[:3] = np.load(camera_root / 'extrinsics' / f'{frame:06d}.npy')
        return result
    first_inverse = np.linalg.inv(extrinsic(info['frame_indices'][0]))
    for frame_index, cal in zip(info['frame_indices'], calibration['frames']):
        expected = extrinsic(frame_index) @ first_inverse
        expected[:3, 3] *= info['depth_scale']
        np.testing.assert_allclose(np.asarray(cal['worldToCamera']).reshape(4, 4).T,
                                   expected, atol=1e-7, rtol=1e-7)
    worst = 0.0
    for index, (entry, path) in enumerate(zip([manifest['background']] + manifest['frames'], original)):
        vertices = read_vertices(str(path))
        assert entry['count'] == len(vertices), f'{path.name}: gaussians were lost'
        compressed = (viewer / scene['data'] / entry['file']).read_bytes()
        assert len(compressed) == entry['transferBytes']
        delta = np.frombuffer(gzip.decompress(compressed), dtype=np.uint8).reshape(entry['row'], entry['count'])
        rows = (np.cumsum(delta, axis=1, dtype=np.uint32) % 256).astype(np.uint8).T.copy()
        assert rows.nbytes == entry['bytes']
        quantized = rows[:, :6].copy().view('<u2').reshape(-1, 3)
        log_xyz = np.asarray(manifest['positionMin']) + quantized / 65535 * manifest['positionSpan']
        decoded = np.sign(log_xyz) * np.expm1(np.abs(log_xyz))
        xyz = np.stack([vertices[axis] for axis in ('x', 'y', 'z')], axis=1).astype(np.float64)
        if index:
            frame = calibration['frames'][index - 1]
            matrix = np.asarray(frame['worldToCamera']).reshape(4, 4).T
            scale = np.asarray(frame['meanScale'])
            xyz = (xyz @ matrix[:3, :3].T + matrix[:3, 3]) * scale
            decoded = (decoded @ matrix[:3, :3].T + matrix[:3, 3]) * scale
        # Compare camera projections at the reference clip's native resolution.
        # This catches near-surface grid collapse despite a visually plausible sky.
        width, height = (1088, 1920) if scene['id'] == catalog['default'] else (1440, 1920)
        focal = np.array([manifest['camera']['focalNorm'] * width,
                          manifest['camera']['focalNormY'] * height])
        valid = (xyz[:, 2] > .05) & (decoded[:, 2] > .05)
        projected = xyz[valid, :2] / xyz[valid, 2:3] * focal
        reconstructed = decoded[valid, :2] / decoded[valid, 2:3] * focal
        errors = np.linalg.norm(projected - reconstructed, axis=1)
        precision = float(np.quantile(errors, .999))
        worst = max(worst, precision)
        assert precision < .5, f'{path.name}: sub-pixel precision lost ({precision:.3f}px)'
    print(scene['id'], f'assets verified: {len(original)-1} frames; worst 99.9% reprojection error {worst:.3f}px')
