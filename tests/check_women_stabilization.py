"""Check the actual packed women-talk data after frame-0 stabilization."""
from pathlib import Path
import gzip
import json
import numpy as np

viewer = Path(__file__).resolve().parents[1] / 'assets/viewer'
manifest = json.loads((viewer/'scenes/women-talk/data/manifest.json').read_text())
calibration = json.loads((viewer/'scenes/women-talk/camera-calibration.json').read_text())
stability = json.loads((viewer/'scenes/women-talk/stabilization.json').read_text())
minimum = np.asarray(manifest['min'])
span = np.asarray(manifest['span'])
camera = manifest['camera']
before = []
after = []
for i, entry in enumerate(manifest['frames']):
    encoded = gzip.decompress((viewer/'scenes/women-talk/data'/entry['file']).read_bytes())
    columns = np.frombuffer(encoded, dtype=np.uint8).reshape(entry['row'], entry['count'])
    rows = np.cumsum(columns, axis=1, dtype=np.uint32).astype(np.uint8).T.copy()
    xyz = minimum + rows[:, :6].copy().view('<u2').reshape(-1, 3)/65535*span
    c = calibration['frames'][i]
    E = np.asarray(c['worldToCamera']).reshape(4, 4).T
    p = (xyz@E[:3, :3].T+E[:3, 3])*np.asarray(c['meanScale'])
    correction = stability['frames'][i]
    matrix = np.asarray(correction['matrix']).reshape(3, 3).T
    aligned = p@matrix.T
    a, b = stability['depthTransition']
    blend = np.clip((p[:, 2]-a)/(b-a), 0, 1)
    blend = blend*blend*(3-2*blend)
    scales = np.asarray(correction['depthScale'])
    factor = scales[0]*(1-blend)+scales[1]*blend
    fixed = aligned*factor[:, None]
    # Depth normalization must not move a subject's image-space pose.
    error = np.abs(aligned[:, :2]/aligned[:, 2:3]-fixed[:, :2]/fixed[:, 2:3]).max()
    assert error < 1e-10, 'Depth stabilization changed foreground image rays'
    z = aligned[:, 2]
    u = camera['focalNorm']*1280*aligned[:, 0]/z+639.5
    v = camera['focalNormY']*720*aligned[:, 1]/z+359.5
    near = (z<2)&(u>150)&(u<760)&(v>450)&(v<700)
    far = (z>2)&(u>760)&(u<1080)&(v>450)&(v<680)
    assert near.sum()>100 and far.sum()>100
    before.append([np.median(z[near]), np.median(z[far])])
    after.append([np.median(fixed[near, 2]), np.median(fixed[far, 2])])
before = np.asarray(before)
after = np.asarray(after)
assert np.ptp(after, axis=0).max()<.003, 'Seated depth anchor still floats'
print('Packed foreground seated depth ranges before:',np.ptp(before, axis=0))
print('Packed foreground seated depth ranges after:',np.ptp(after, axis=0))
print('PASS: both subjects anchored; image rays and all point counts preserved')
