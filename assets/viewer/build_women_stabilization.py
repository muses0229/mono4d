"""Align the women-talk foreground with the fixed frame-0 background.

Background-only tracks remove source-camera image motion. Two seated anchors
stabilize reconstruction depth independently; ray scaling preserves 2D poses.
Run with the sharp Python environment (OpenCV, NumPy) from the workspace.
Original videos and PLYs are read-only; only a small site JSON is generated.
"""
from pathlib import Path
import json
import subprocess
import sys
import cv2
import numpy as np

sys.dont_write_bytecode = True
viewer = Path(__file__).resolve().parent
root = viewer.parents[2]
sys.path.insert(0, str(root))
from ply_to_packed import read_vertices

source = root / 'vivo_splat_train_dev_xhs_stage2_new/outputs_vista4d_0901_v1_SAVE_keyframe_0.5/women-talk-lateral-0.1-zoom-0.25'
ffmpeg = '/opt/conda/envs/sharp/lib/python3.10/site-packages/imageio_ffmpeg/binaries/ffmpeg-linux-x86_64-v7.0.2'
calibration = json.loads((viewer / 'scenes/women-talk/camera-calibration.json').read_text())
info = json.loads((source / 'infer_info.json').read_text())

def decode(name):
    result = subprocess.run([ffmpeg, '-v', 'error', '-i', str(source/name), '-vf', 'scale=640:360',
                             '-f', 'rawvideo', '-pix_fmt', 'rgb24', 'pipe:1'], capture_output=True, check=True)
    return np.frombuffer(result.stdout, dtype=np.uint8).reshape(-1, 360, 640, 3)

images = decode('input_video.mp4')
masks = decode('dyn_mask.mp4')
if len(images) != len(calibration['frames']) or len(masks) != len(images):
    raise ValueError('Video/mask/calibration frame counts differ')
static = (masks.max(axis=(0, 3)) < 64).astype(np.uint8) * 255
static = cv2.erode(static, np.ones((9, 9), np.uint8))
first = cv2.cvtColor(images[0], cv2.COLOR_RGB2GRAY)
features = cv2.goodFeaturesToTrack(first, 500, .01, 6, mask=static)
if features is None or len(features) < 100:
    raise ValueError('Insufficient stationary background features')

fx = info['intrinsics'][0][0] * 640 / info['input_size'][1]
fy = info['intrinsics'][1][1] * 360 / info['input_size'][0]
K = np.array([[fx, 0, 319.5], [0, fy, 179.5], [0, 0, 1]])
matrices = []
tracking_errors = []
inlier_counts = []
anchors = []
for i, image in enumerate(images):
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    dest, valid, _ = cv2.calcOpticalFlowPyrLK(first, gray, features, None, winSize=(21, 21), maxLevel=3)
    back, reverse, _ = cv2.calcOpticalFlowPyrLK(gray, first, dest, None, winSize=(21, 21), maxLevel=3)
    good = (valid[:, 0] > 0) & (reverse[:, 0] > 0) & (np.linalg.norm(back[:, 0]-features[:, 0], axis=1) < 1)
    affine, inliers = cv2.estimateAffinePartial2D(features[good, 0], dest[good, 0],
                                              method=cv2.RANSAC, ransacReprojThreshold=1)
    if affine is None or inliers.sum() < 100:
        raise ValueError(f'Unreliable background tracking in frame {i}')
    predicted = features[good, 0] @ affine[:, :2].T + affine[:, 2]
    error = np.median(np.linalg.norm(predicted-dest[good, 0], axis=1)[inliers[:, 0] > 0])
    if error > 1:
        raise ValueError(f'Background tracking residual too large in frame {i}')
    inlier_counts.append(int(inliers.sum()))
    tracking_errors.append(float(error))
    H = np.eye(3)
    H[:2] = affine
    matrix = np.linalg.inv(K) @ np.linalg.inv(H) @ K
    if i == 0:
        matrix = np.eye(3)
    matrices.append(matrix)

    vertices = read_vertices(str(source / 'ply_uncompressed' / f'fg_frame_{i:04d}.ply'))
    xyz = np.stack([vertices['x'], vertices['y'], vertices['z']], axis=1)
    frame = calibration['frames'][i]
    E = np.asarray(frame['worldToCamera']).reshape(4, 4).T
    camera = (xyz @ E[:3, :3].T + E[:3, 3]) * np.asarray(frame['meanScale'])
    aligned = camera @ matrix.T
    z = aligned[:, 2]
    u = 2*fx*aligned[:, 0]/z + 639.5
    v = 2*fy*aligned[:, 1]/z + 359.5
    # These case-specific seated lower-body regions avoid the gesturing hands.
    near = (z < 2) & (u > 150) & (u < 760) & (v > 450) & (v < 700)
    far = (z > 2) & (u > 760) & (u < 1080) & (v > 450) & (v < 680)
    if near.sum() < 100 or far.sum() < 100:
        raise ValueError(f'Seated anchor missing in frame {i}')
    anchors.append([float(np.median(z[near])), float(np.median(z[far]))])

anchors = np.asarray(anchors)
ratios = anchors[0] / anchors
if np.max(np.abs(ratios-1)) > .1:
    raise ValueError('Depth correction unexpectedly exceeds ten percent')
payload = {
    'format': 'foreground-frame0-stabilization-v1',
    'depthTransition': [1.8, 2.2],
    'frames': [{'matrix': matrix.T.flatten().tolist(), 'depthScale': ratio.tolist()}
               for matrix, ratio in zip(matrices, ratios)],
    'diagnostics': {'backgroundFeatures': len(features), 'minimumInliers': min(inlier_counts),
                    'medianTrackingErrorPixels640': float(np.median(tracking_errors)),
                    'anchorDepthRange': np.ptp(anchors, axis=0).tolist(),
                    'anchorStepMax': np.abs(np.diff(anchors, axis=0)).max(axis=0).tolist(),
                    'correctionRatioRange': [ratios.min(axis=0).tolist(), ratios.max(axis=0).tolist()]},
}
target = viewer / 'scenes/women-talk/stabilization.json'
target.write_text(json.dumps(payload, separators=(',', ':')))
print('Wrote', target, payload['diagnostics'], flush=True)
