"""Recover the foreground export cameras for the reference NDC renderer.

Run with the original VGGT camera directory and infer_info.json as arguments.
Only writes camera-calibration.json next to this script; source data is read-only.
"""
from pathlib import Path
import argparse
import json
import numpy as np

parser = argparse.ArgumentParser()
parser.add_argument('camera_dir', type=Path)
parser.add_argument('infer_info', type=Path)
args = parser.parse_args()
camera_dir = args.camera_dir.resolve(strict=True)
info = json.loads(args.infer_info.resolve(strict=True).read_text())
indices = info['frame_indices']
K0 = np.asarray(info['intrinsics'])
height, width = info['input_size']
first_k = np.load(camera_dir / 'intrinsics' / f'{indices[0]:06d}.npy')
original_width = round(first_k[0, 2] * 2)
original_height = round(first_k[1, 2] * 2)
def extrinsic(index):
    result = np.eye(4)
    result[:3] = np.load(camera_dir / 'extrinsics' / f'{index:06d}.npy')
    return result
base_inverse = np.linalg.inv(extrinsic(indices[0]))
frames = []
for index in indices:
    K = np.load(camera_dir / 'intrinsics' / f'{index:06d}.npy').copy()
    K[0] *= width / original_width
    K[1] *= height / original_height
    E = extrinsic(index) @ base_inverse
    E[:3, 3] *= info['depth_scale']
    frames.append({
        'worldToCamera': E.T.flatten().tolist(),
        'meanScale': [float(K[0, 0] / K0[0, 0]), float(K[1, 1] / K0[1, 1]), 1.0],
        'inverseExportScale': [float(width / (2*K[0, 0])), float(height / (2*K[1, 1])), float(width / (2*K[0, 0]))],
    })
payload = {'frames': frames, 'inverseRenderScale': [float(width / (2*K0[0, 0])), float(height / (2*K0[1, 1])), 1.0]}
target = Path(__file__).with_name('camera-calibration.json')
target.write_text(json.dumps(payload, separators=(',', ':')))
print('Wrote', target, 'with', len(frames), 'camera calibrations')
