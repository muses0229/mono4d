"""Pack reference cases without dropping frames or gaussians.

Run: python3 site/assets/viewer/build_scenes.py [scene-id ...]
Writes gzip-transported 20-byte rows under site/assets/viewer/scenes/.
"""
from pathlib import Path
import argparse
import gzip
import json
import shutil
import subprocess
import sys
import numpy as np
from build_camera_calibration import build_calibration

viewer = Path(__file__).resolve().parent
root = viewer.parents[2]
sys.path.insert(0, str(root))
from ply_to_packed import read_vertices, gather, pack, SCALE_MIN, SCALE_MAX

older = root / 'vivo_splat_train_dev_xhs_stage2_new'
uuid = '1b5553bf-40a3-46ed-9bdf-bd4244fa19f4'
sources = {
    'portrait-1b5553bf': (
        root / f'Mono4D/outputs_test_data_1106_v1/{uuid}-lateral-0.06-zoom-0.2',
        root / f'Mono4D/aa_test_data/vggt-omega/vggt_omega_{uuid}'),
    'clip-b4b4a31ed1': (
        root / 'Mono4D/outputs_test_data_1207_v1_noloma/clip-b4b4a31ed1-lateral-0.025-zoom-0.2',
        root / 'Mono4D/dataset_vepfs/4DAnyone_demo_v3_crop/vggt-omega/vggt_omega_clip-b4b4a31ed1'),
    'movie': (
        root / 'Mono4D/outputs_test_data_1207_v1_noloma/movie-lateral-0.05-zoom-0.2',
        root / 'Mono4D/dataset_ql/test_data_NeoVerse/videos/vggt_omega_movie'),
    'movie-v3': (
        root / 'Mono4D/outputs_test_data_1207_v3_noloma_nocompress/movie-lateral-0.05-zoom-0.2',
        root / 'Mono4D/dataset_ql/test_data_NeoVerse/videos/vggt_omega_movie'),
}
for key in ['phone-talk', 'room-argue', 'women-talk']:
    suffix = '-lateral-0.1-zoom-0.25' if key == 'women-talk' else '-lateral-0.2-zoom-0.2'
    sources[key] = (
        older / f'outputs_vista4d_0901_v1_SAVE_keyframe_0.5/{key}{suffix}',
        older / f'dataset_vepfs/Vista4D-Eval-Data/all_video_vggt_omega/vggt_omega_{key}')
for stem, lateral in [('kSo4Hrfo46El7TjiT2J', '0.05'), ('nywh5FnQJPXQExS6Yty', '0.03')]:
    sources['xhs-' + stem.lower()] = (
        root / f'Mono4D/outputs_demo_xhs_1207-v2_2videos/{stem}-lateral-{lateral}-zoom-0.2',
        root / f'Mono4D/dataset_vepfs/demo_xhs_processed_0915/vggt-omega/vggt_omega_{stem}')
parser = argparse.ArgumentParser()
parser.add_argument('scenes', nargs='*', choices=list(sources))
parser.add_argument('--ffmpeg', default=shutil.which('ffmpeg'),
                    help='FFmpeg executable (defaults to ffmpeg on PATH)')
args = parser.parse_args()
if not args.ffmpeg:
    parser.error('FFmpeg is required; pass --ffmpeg /path/to/ffmpeg')
ffmpeg = Path(args.ffmpeg).resolve(strict=True)
catalog = json.loads((viewer / 'scene-catalog.json').read_text())
configs = {s['id']: s for s in catalog['scenes']}

for key in args.scenes or configs:
    source, cameras = sources[key]
    source = source.resolve(strict=True)
    cameras = cameras.resolve(strict=True)
    info = json.loads((source / 'infer_info.json').read_text())
    files = sorted((source / 'ply_uncompressed').glob('fg_frame_*.ply'))
    if len(files) != info['num_frames']:
        raise ValueError(f'{key}: missing foreground PLYs')
    output = viewer / 'scenes' / key
    data = output / 'data'
    data.mkdir(parents=True, exist_ok=True)
    bg_file = source / 'ply_uncompressed/bg.ply'
    if not bg_file.is_file():
        bg_file = source / 'ply/bg.ply'
    all_files = [bg_file] + files
    # Include all foreground bounds as well, so no moving points get clipped.
    lo = np.full(3, np.inf)
    hi = np.full(3, -np.inf)
    for file in all_files:
        v = read_vertices(str(file))
        xyz = np.stack([v['x'], v['y'], v['z']], axis=1)
        if not np.isfinite(xyz).all(): raise ValueError(f'Non-finite positions in {file.name}')
        for attr in ('f_dc_0', 'f_dc_1', 'f_dc_2', 'scale_0', 'scale_1', 'scale_2',
                     'rot_0', 'rot_1', 'rot_2', 'rot_3'):
            if not np.isfinite(v[attr]).all():
                raise ValueError(f'Non-finite {attr} in {file.name}')
        # +inf is the PLY logit for an opacity of exactly one; NaN and -inf
        # indicate corrupt or invisible points in these opacity-filtered PLYs.
        if np.isnan(v['opacity']).any() or np.isneginf(v['opacity']).any():
            raise ValueError(f'Invalid opacity in {file.name}')
        lo = np.minimum(lo, xyz.min(axis=0))
        hi = np.maximum(hi, xyz.max(axis=0))
    lo = lo.astype(np.float32)
    span = np.maximum(hi - lo, 1e-5).astype(np.float32)
    # Sky can be thousands of depth units away. Linear 16-bit bounds then
    # collapse nearby surfaces onto a coarse grid. Signed-log coordinates keep
    # near-scene precision while retaining every distant gaussian in 20 bytes.
    signed_log = key.startswith('xhs-') or key in ('clip-b4b4a31ed1', 'movie', 'movie-v3')
    encode_position = lambda xyz: np.sign(xyz) * np.log1p(np.abs(xyz))
    packed_lo = encode_position(lo) if signed_log else lo
    packed_span = np.maximum(encode_position(hi) - packed_lo, 1e-5) if signed_log else span
    entries = []
    pivot_depth = None
    for index, file in enumerate(all_files):
        xyz, rgb, alpha, logscale, rotation, _ = gather(read_vertices(str(file)))
        rows = pack(encode_position(xyz) if signed_log else xyz,
                    rgb, alpha, logscale, rotation, packed_lo, packed_span)
        name = 'bg.bin.gz' if index == 0 else f'fg_{index-1:03d}.bin.gz'
        columns = rows.T.copy()
        delta = columns.copy()
        delta[:, 1:] = columns[:, 1:] - columns[:, :-1]
        with gzip.GzipFile(filename=str(data / name), mode='wb', compresslevel=6, mtime=0) as stream:
            stream.write(delta.tobytes())
        entries.append({'file': name, 'count': len(rows), 'row': 20,
                        'bytes': rows.nbytes, 'transferBytes': (data / name).stat().st_size,
                        'encoding': 'gzip', 'layout': 'delta-columns'})
        if index == 1:
            pivot_depth = float(np.median(xyz[:, 2]))
        if index % 12 == 0 or index == len(all_files)-1:
            print(key, index, '/', len(files), 'points',len(rows), flush=True)
    K = np.asarray(info['intrinsics'])
    height, width = info['input_size']
    manifest = {
        'format': 'mono4d-packed-20', 'row': 20,
        'min': lo.tolist(), 'span': span.tolist(), 'scaleRange': [SCALE_MIN, SCALE_MAX],
        'background': entries[0], 'frames': entries[1:],
        'totalBytes': sum(e['bytes'] for e in entries),
        'transferBytes': sum(e['transferBytes'] for e in entries),
        'camera': {'focalNorm':float(K[0,0]/width), 'focalNormY':float(K[1,1]/height),
                   'fovY':float(2*np.arctan(height/(2*K[1,1]))),
                   'pivot':[0,0,pivot_depth], 'baseDist':pivot_depth,
                   'yawLimit':0.045,'pitchLimit':0.035,'zoomMin':0.95,'zoomMax':1.05},
    }
    if signed_log:
        manifest.update(positionEncoding='signed-log',
                        positionMin=packed_lo.tolist(), positionSpan=packed_span.tolist())
    (data / 'manifest.json').write_text(json.dumps(manifest, separators=(',', ':')))
    (output / 'camera-calibration.json').write_text(json.dumps(build_calibration(cameras, info), separators=(',', ':')))
    reference = source / 'renderings_uncompressed/all_frames.mp4'
    if not reference.is_file():
        reference = source / 'renderings/all_frames.mp4'
    shutil.copyfile(reference, output / 'reference.mp4')
    subprocess.run([str(ffmpeg), '-v', 'error', '-i', str(reference), '-frames:v', '1',
                    '-vf', 'scale=320:-2', '-q:v', '2', '-y', str(output / 'poster.jpg')], check=True)
    print(key, 'DONE', len(files), 'frames;', manifest['transferBytes']/1e6, 'MB transport', flush=True)
