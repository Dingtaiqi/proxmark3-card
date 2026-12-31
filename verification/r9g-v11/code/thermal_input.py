"""Local only, super-sample occupied copper by area before averaging. JLC board edge is an R3 rounded rectangle."""
import math,json,zipfile,csv
from pathlib import Path
import numpy as np
import shapely as sh
out=Path(__file__).resolve().parents[1];src=out/'01-版图输入'
step=.025
X=np.arange(0.,85.6,step)+.5*step;Y=np.arange(0.,54.,step)+.5*step
assert len(X)==3424 and len(Y)==2160
z=zipfile.ZipFile(src/'islands.zip'); arrays={};meta=[]
for k in range(6):
 b=np.zeros((len(Y),len(X)),dtype=bool);exact=0.
 for name,w in json.loads(z.read(str(k)+'.json')):
    g=sh.from_wkb(w);sh.prepare(g);exact+=g.area
    x,y,u,v=g.bounds
    i,j=X.searchsorted([x-1.e-8,u+1.e-8]);m,n=Y.searchsorted([y-1.e-8,v+1.e-8])
    b[m:n,i:j]|=sh.contains_xy(g,X[None,i:j],Y[m:n,None])
 # 0.1 mm base grid; fraction is the count in 16 fine cells.
 sum16=b.reshape(len(Y)//4,4,len(X)//4,4).sum(axis=(1,3),dtype=np.uint8)
 arrays[str(k)]=sum16
 meta.append(dict(L=k+1,area_geom=exact,area_mesh=round(float(b.sum())*step*step,5),error_pct=round((b.sum()*step**2/exact-1)*100,5)))
 print(meta[-1],flush=True)
p=json.loads((src/'线段与过孔.json').read_text(encoding='utf-8'))
arrays['barrels']=np.array([[x,y,d] for x,y,d,slot,net,layers in p['holes'] if not slot],float)
cpl=out.parents[1]/'交付/R9G-PROTO-Neon/R9G/SMT-CPL.csv'
spec={'U5':(15,15),'U6':(7,7),'U9':(2,2),'U2':(7.8,4.4),'U17':(6.5,4.4),'U18':(6.5,4.4),'U11':(2.1,1.2),'U13':(2.0,2.5),'U10':(3,3),'U12':(3,3)}
for r in csv.DictReader(cpl.read_text(encoding='utf-8-sig').splitlines()):
 key=r['Designator']
 if key in spec:
    w,h=spec[key]
    if float(r['Rotation'])%180==90 and key in ('U2','U17','U18','U11'):w,h=h,w
    arrays[key]=np.array([float(r['Mid X'][:-2]),float(r['Mid Y'][:-2]),w,h])
np.savez_compressed(out/'input'/'heat.npz',**arrays)
(src/'热网格面积.json').write_text(json.dumps(meta,indent=2),encoding='utf-8')

