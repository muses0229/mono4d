"""Recover the foreground export cameras for the reference NDC renderer.

Run with the original VGGT camera directory and infer_info.json as arguments.
Only writes camera-calibration.json next to this script; source data is read-only.
"""
from pathlib import Path
import argparse
import json
import numpy as np

def build_calibration(camera_dir, info):
    camera_dir = Path(camera_dir).resolve(strict=True)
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
        if info.get('correct_aspect_ratio', False) and not info.get('no_pad_stretch', False):
            K[0, 0] *= width / max(original_width, original_height)
            K[1, 1] *= height / max(original_width, original_height)
        else:
            K[0] *= width / original_width
            K[1] *= height / original_height
        E = extrinsic(index) @ base_inverse
        E[:3, 3] *= info.get('depth_scale') or 1.0
        frames.append({
            'worldToCamera': E.T.flatten().tolist(),
            'meanScale': [float(K[0, 0] / K0[0, 0]), float(K[1, 1] / K0[1, 1]), 1.0],
            'inverseExportScale': [float(width / (2*K[0, 0])), float(height / (2*K[1, 1])), float(width / (2*K[0, 0]))],
        })
    render_scale = [float(width / (2*K0[0, 0])), float(height / (2*K0[1, 1])), 1.0]
    return {'frames': frames, 'inverseRenderScale': render_scale,
            'inverseBackgroundExportScale': [render_scale[0], render_scale[1], render_scale[0]]}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('camera_dir', type=Path)
    parser.add_argument('infer_info', type=Path)
    args = parser.parse_args()
    info = json.loads(args.infer_info.resolve(strict=True).read_text())
    payload = build_calibration(args.camera_dir, info)
    target = Path(__file__).with_name('camera-calibration.json')
    target.write_text(json.dumps(payload, separators=(',', ':')))
    print('Wrote', target, 'with', len(payload['frames']), 'camera calibrations')
