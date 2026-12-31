"""Make report figures from verified solver exports and local layer polygons."""
from pathlib import Path
import cv2, json, numpy as np, zipfile, shapely as sh
from PIL import Image
o=Path(__file__).resolve().parents[1]; a=o/'input/art'
temp=o/'07-温升'
c=np.load(temp/'thermal_mesh25.npz')
palette=np.array([[12,36,60],[25,86,109],[23,147,148],[94,186,143],[230,209,100],[244,138,68],[188,59,36],[114,30,47]],float)
def rgb(x):
 u=np.clip((x-8.)/52,0,1)*(len(palette)-1)
 return np.uint8(np.stack([np.interp(u,np.arange(len(palette)),palette[:,i]) for i in range(3)],-1))
for kind in ('uniform','half_U5'):
 v=c[kind]*2.24
 b=rgb(v);b[c['area']==0]=[245,247,247]
 Image.fromarray(b[::-1]).save(a/(kind+'.png'))
Image.fromarray(rgb(np.linspace(8,60,640)[None,:].repeat(10,0))).save(a/'scale.png')
z=zipfile.ZipFile(o/'01-版图输入'/'islands.zip')
x0,y0,x1,y1=53.65,23.42,62.80,27.10
S=178;hs=round((y1-y0)*S);ws=round((x1-x0)*S)
area=sh.box(x0,y0,x1,y1)
im=np.zeros((hs,ws,3),np.uint8)
def B(color):return tuple(bytes.fromhex(color)[::-1])
im[:]=B('dfe8e7')
def coord(poly):
 arr=np.array(poly.coords,dtype=np.float64);arr[:,0]-=x0;arr[:,1]=y1-arr[:,1];return np.round(arr*S).astype('int32')
for lay in [4,5]:
 for net,hx in json.loads(z.read(str(lay)+'.json')):
    if lay==5 and net not in ('ADC_CLOCK','ADC_RETURN'):continue
    g=sh.from_wkb(hx)
    if not sh.intersects(g,area):continue
    col='2a6263' if net=='GND' else ('a8bfc0' if lay==4 else ('ff8757' if net=='ADC_CLOCK' else 'f9d461'))
    for part in sh.get_parts(g.intersection(area)):
        if not isinstance(part,sh.Polygon): continue
        cv2.fillPoly(im,[coord(t)for t in [part.exterior,*part.interiors]],B(col),lineType=cv2.LINE_AA)
for q in (55.06,61.42):
 xx=round((q-x0)*S)
 for y in range(0,hs-5,17):cv2.line(im,(xx,y),(xx,y+7),B('0a2843'),3,cv2.LINE_AA)
(a/'clock.png').write_bytes(cv2.imencode('.png',im)[1].tobytes())
print('figures',ws,hs)

