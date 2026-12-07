"""Exercise the actual viewer code against complete packed scene sequences.

Run: python3 site/tests/check_viewer.py (requires Node.js).
No browser or GPU is needed for the sorting/upload/playback regression checks.
"""
from pathlib import Path
import json
import re
import subprocess
import tempfile
import sys

site = Path(__file__).resolve().parents[1]
html = (site / 'assets/viewer/viewer.html').read_text()
assert 'frameLabel' not in html, 'Frame count is still displayed in the HUD'
source = re.search(r'<script type="module">(.*?)</script>', html, re.S).group(1)
# Disable automatic network/GL startup; all tested functions remain unchanged.
source = source.replace('initGL();\nloadScene().catch', 'Promise.resolve().catch')
source += '''
export function fixture(m,c,bg,frames,config,stability) {
  foregroundStabilization=stability;
  sceneConfig=config; FRAME_MS=1000/config.fps;
  configureCameraEnvelope();
  manifest=m; calibration=c; bounds.min=m.min; bounds.span=m.span;
  scaleRange=m.scaleRange; frameCount=m.frames.length; STRIDE=m.row;
  baseDist=m.camera.baseDist; cam.target=m.camera.pivot.slice(); updateEye();
  bgData=bg; bgSorted=depthSort(bg,STRIDE); fgCache.clear();
  frames.forEach((bytes,i)=>fgCache.set(i,depthSort(bytes,STRIDE,i)));
}
export function check() {
  const before=[...fgCache.values()].map(f=>f.data.length);
  const checksum=(bytes, count=bytes.length/STRIDE) => {
    const words=new Uint32Array(bytes.buffer,bytes.byteOffset,count*5);
    let sum=0;
    for(let i=0;i<count;i++) {
      for(let k=0;k<4;k++) sum=(sum+words[i*5+k])>>>0;
      sum=(sum+(words[i*5+4]&0xffff00ff))>>>0;
    }
    return sum;
  };
  let checks=0;
  for(let cycle=0;cycle<3;cycle++) {
    for(let i=0;i<frameCount;i++) {
      frameIndex=i; cam.offset=[cycle%2?sceneConfig.lateral:-sceneConfig.lateral,0,0]; resortVisible();
      const fg=fgCache.get(i), count=mergeLayers(fg,i);
      let flagged=0;
      for(let j=0;j<count;j++) flagged+=mergedBuf[j*STRIDE+17]===1;
      if(fg.data.length!==before[i] || flagged!==before[i]/STRIDE)
        throw new Error('Foreground lost during re-sort: '+i);
      if(cycle===0 && i%12===0 && checksum(mergedBuf,count)!==
         ((checksum(bgSorted.data)+checksum(fg.data))>>>0))
        throw new Error('Merge changed packed attributes: '+i);
      checks++;
    }
  }
  let rejected=false;
  try { depthSort(fgCache.get(0),STRIDE); } catch { rejected=true; }
  if(!rejected) throw new Error('Invalid sort input was not rejected');
  let uploads=0,draws=0;
  gl=new Proxy({COLOR_BUFFER_BIT:1,TRIANGLE_STRIP:2,
    bufferData(){uploads++;},drawArraysInstanced(){draws++;}}, {get(o,k){return o[k]??(()=>{});}});
  frameIndex=0; render(); render(); render();
  if(uploads!==1) throw new Error('Unchanged frame was repeatedly uploaded');
  if(draws!==1) throw new Error('Unchanged frame was repeatedly drawn');
  cam.offset=[0.02,0,0]; render();
  if(draws!==2 || uploads!==1) throw new Error('Manual translation re-uploaded the point cloud');
  resortVisible(); render();
  if(uploads!==2) throw new Error('New sort did not refresh the GPU buffer');
  for(const [width,height] of [[1280,800],[640,480],[720,1280]]) {
    window.innerWidth=width; window.innerHeight=height; resize();
    if(Math.abs(canvas.width/canvas.height-sceneConfig.aspect)>0.005)
      throw new Error('Canvas aspect ratio differs from reference');
  }
  const last=fgCache.get(frameCount-1); fgCache.delete(frameCount-1);
  frameIndex=0; loop(1000);
  if(frameIndex!==0) throw new Error('Animation started before buffering');
  fgCache.set(frameCount-1,last);
  for(const offset of [[100,100,100],[-100,100,-100],[0,0,100],[100,0,100]]) {
    cam.offset=offset.slice(); updateEye();
    if(Math.hypot(eye[0],eye[1])>cameraEnvelope.lateral+1e-9 ||
       eye[2]<0 || eye[2]>cameraEnvelope.forward+1e-9 ||
       Math.hypot(...eye)>cameraEnvelope.radius+1e-9)
      throw new Error('User view exceeds the reference camera envelope');
  }
  cam.offset=[0,0,0]; updateEye();
  const fixedCamera=JSON.stringify([eye,viewTarget]);
  for(let i=0;i<120;i++) {
    loop(1000+(i+1)*(FRAME_MS+0.1));
    if(frameIndex!==(i+1)%frameCount)
      throw new Error('Foreground sequence skipped a frame');
    if(JSON.stringify([eye,viewTarget])!==fixedCamera)
      throw new Error('Playback moved the camera without user input');
  }
  return {reSortChecks:checks,uploads,playbackSteps:120,cameraFixed:true};
}
'''

with tempfile.TemporaryDirectory(prefix='mono4d-viewer-') as temporary:
    directory = Path(temporary)
    module = directory / 'viewer.mjs'
    module.write_text(source)
    subprocess.run(['node', '--check', str(module)], check=True)
    runner = directory / 'check.mjs'
    catalog=json.loads((site/'assets/viewer/scene-catalog.json').read_text())
    selected=[s for s in catalog['scenes'] if s['id'] in (sys.argv[1:] or [catalog['default']])]
    if not selected: raise ValueError('Unknown scene')
    for scene in selected:
        runner.write_text('''
import fs from 'node:fs';
import {gunzipSync} from 'node:zlib';
const element={style:{},classList:{add(){},remove(){}},addEventListener(){}};
globalThis.document={getElementById(){return element;}};
globalThis.window={innerWidth:960,innerHeight:600,devicePixelRatio:1,addEventListener(){}};
globalThis.requestAnimationFrame=()=>{};
const viewer=await import('./viewer.mjs');
const config=''' + json.dumps(scene) + ''';
const root=''' + json.dumps(str(site / 'assets/viewer') + '/') + ''';
const dir=root+config.data;
const m=JSON.parse(fs.readFileSync(dir+'manifest.json','utf8'));
const c=JSON.parse(fs.readFileSync(root+config.calibration,'utf8'));
const stability=config.stabilization?JSON.parse(fs.readFileSync(root+config.stabilization,'utf8')):null;
const quality=config.quality?JSON.parse(fs.readFileSync(root+config.quality,'utf8')):null;
const withQuality=(rows,entry)=>{
  const i=m.frames.indexOf(entry);
  if(!quality || i<0) return rows;
  const qEntry=quality.frames[i];
  const q=gunzipSync(fs.readFileSync(root+config.quality.replace('config.json','')+qEntry.file));
  if(q.length!==entry.count || q.length!==qEntry.count) throw new Error('Quality/frame mismatch');
  let changed=0;
  for(let j=0;j<q.length;j++) {
    if(q[j]===0) throw new Error('Invalid confidence encoding');
    changed+=q[j]<255;
    rows[j*entry.row+18]=q[j];
  }
  if(changed>entry.count*.01) throw new Error('Dense subject points were excessively attenuated');
  return rows;
};
const binary=name=>{
  const bytes=new Uint8Array(name.endsWith('.gz')?gunzipSync(fs.readFileSync(dir+name)):fs.readFileSync(dir+name));
  const entry=[m.background,...m.frames].find(e=>e.file===name);
  if(entry.layout!=='delta-columns') return withQuality(bytes,entry);
  const rows=new Uint8Array(bytes.length);
  for(let column=0;column<entry.row;column++) {
    let value=0;
    for(let point=0;point<entry.count;point++) {
      value=(value+bytes[column*entry.count+point])&255;
      rows[point*entry.row+column]=value;
    }
  }
  return withQuality(rows,entry);
};
viewer.fixture(m,c,binary(m.background.file),m.frames.map(f=>binary(f.file)),config,stability);
console.log(config.id,'regression checks passed:',viewer.check());
''')
        subprocess.run(['node', str(runner)], check=True)
