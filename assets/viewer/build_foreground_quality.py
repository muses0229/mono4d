"""Attenuate detached foreground splats without pruning dense subjects.

Requires both poor local 3D support and absence from adjacent source frames.
Produces small per-point confidence sidecars; original PLYs and packed rows
remain unchanged. Run from the workspace root with optional scene IDs.
"""
from pathlib import Path
import argparse
import gzip
import json
import sys
import numpy as np
from scipy.spatial import cKDTree

sys.dont_write_bytecode = True
viewer = Path(__file__).resolve().parent
root = viewer.parents[2]
sys.path.insert(0, str(root))
from ply_to_packed import read_vertices

parser = argparse.ArgumentParser()
parser.add_argument('scenes', nargs='*')
args = parser.parse_args()
catalog = json.loads((viewer / 'scene-catalog.json').read_text())
allowed = ['phone-talk', 'room-argue', 'women-talk']
selected = args.scenes or allowed
if any(key not in allowed for key in selected):
    raise ValueError('Unknown quality scene')

for key in selected:
    cfg = next(s for s in catalog['scenes'] if s['id'] == key)
    manifest = json.loads((viewer / cfg['data'] / 'manifest.json').read_text())
    calibration = json.loads((viewer / cfg['calibration']).read_text())
    suffix = '-lateral-0.1-zoom-0.25' if key == 'women-talk' else '-lateral-0.2-zoom-0.2'
    source = root / 'vivo_splat_train_dev_xhs_stage2_new/outputs_vista4d_0901_v1_SAVE_keyframe_0.5' / (key + suffix) / 'ply_uncompressed'
    positions = []
    for i, frame in enumerate(calibration['frames']):
        vertices = read_vertices(str(source / f'fg_frame_{i:04d}.ply'))
        if len(vertices) != manifest['frames'][i]['count']:
            raise ValueError('Quality/payload point count mismatch')
        xyz = np.stack([vertices['x'], vertices['y'], vertices['z']], axis=1)
        E = np.asarray(frame['worldToCamera']).reshape(4, 4).T
        xyz = (xyz @ E[:3, :3].T + E[:3, 3]) * np.asarray(frame['meanScale'])
        positions.append(xyz.astype(np.float32))
    output = viewer / 'scenes' / key / 'quality'
    output.mkdir(parents=True, exist_ok=True)
    entries = []
    for i, pos in enumerate(positions):
        z = np.maximum(pos[:, 2], 1e-4)
        local = cKDTree(pos).query(pos, k=9, workers=4)[0][:, -1] / z
        spacing = float(np.median(local))
        spatial_threshold = max(8 * spacing, .004)
        temporal_threshold = max(3 * spacing, .004)
        isolated = np.flatnonzero(local > spatial_threshold)
        nearest = np.full(len(isolated), np.inf)
        # Do not invent a temporal match between the clip's endpoints.
        for neighbor in [i-1, i+1]:
            if 0 <= neighbor < len(positions) and len(isolated):
                distance = cKDTree(positions[neighbor]).query(pos[isolated], k=1, workers=4)[0] / z[isolated]
                nearest = np.minimum(nearest, distance)
        transient = nearest > temporal_threshold
        confidence = np.full(len(pos), 255, np.uint8)
        chosen = isolated[transient]
        if len(chosen):
            weight = (spatial_threshold / local[chosen])**2 * (temporal_threshold / nearest[transient])**2
            confidence[chosen] = np.clip(np.rint(weight * 255), 1, 255).astype(np.uint8)
        name = f'quality_{i:03d}.bin.gz'
        (output / name).write_bytes(gzip.compress(confidence.tobytes(), compresslevel=6, mtime=0))
        entries.append({'file': name, 'count': len(pos), 'attenuated': len(chosen)})
        if i % 12 == 0 or i == len(positions)-1:
            print(key, i, 'attenuated', len(chosen), '/', len(pos), flush=True)
    config = {'format': 'foreground-support-v1', 'frames': entries,
              'criteria': {'spatialMedianFactor': 8, 'temporalMedianFactor': 3, 'minimumNormalizedDistance': .004}}
    (output / 'config.json').write_text(json.dumps(config, separators=(',', ':')))
    counts = np.asarray([entry['attenuated'] for entry in entries])
    print(key, 'first half avg', counts[np.arange(60) % len(counts)].mean(),
          'second half avg', counts[np.arange(60,120) % len(counts)].mean(), flush=True)
