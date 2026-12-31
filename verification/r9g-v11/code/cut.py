"""Crop only inert single-layer test structures. No original archive is uploaded."""
from pathlib import Path
import csv,json,math,zipfile,hashlib
import shapely as s
import numpy as np
o=Path(__file__).resolve().parents[1]
dat=o/'01-版图输入'
a=json.loads((dat/'线段与过孔.json').read_text(encoding='utf8'))
z=zipfile.ZipFile(dat/'islands.zip')
layers={}
def at(l,n):
 if l not in layers:layers[l]=json.loads(z.read(str(l)+'.json'))
 return [s.from_wkb(w)for name,w in layers[l] if name==n]
gnd=s.union_all(at(1,'GND'));s.prepare(gnd)
def pos(k):return np.array(a['pads'][k][0][:2])
ble=next(k for k,g in a['pads'].items() if g[0][2]=='BLE_ANT' and k.startswith('U6_'))
regions={'device':(['USB_DP','USB_DM'],['U6_AD6','U6_AD4','D1_1','D1_3']),'connector':(['USB_DP_J','USB_DM_J'],['D1_6','D1_4','J1_A6','J1_A7','J1_B6','J1_B7']),'feed':(['BLE_ANT'],[ble,'L1_1','C43_1'])}
result,summary={},{}
for name,(nets,pads) in regions.items():
 polys=[at(0,n)[0] for n in nets]
 assert all(len(at(0,n))==1 for n in nets)
 center=np.array(s.union_all(polys).bounds[:2]);envelopes={};wires=[]
 for n,poly in zip(nets,polys):
  assert not poly.interiors
  g=poly.simplify(.0008)
  wires.append((np.array(g.exterior.coords)[:-1]-center).round(6).tolist())
  envelopes[n]=dict(area_mm2=poly.area,reduction_delta_pct=100*(g.area/poly.area-1),GND_area_pct=100*poly.intersection(gnd).area/poly.area)
 pp=[]
 for k in pads:
  idx=nets.index(a['pads'][k][0][2])
  p=pos(k);assert polys[idx].covers(s.Point(p))
  pp.append((p-center).round(6).tolist())
 result[name]=dict(wires=wires,pads=pp)
 summary[name]=dict(nets=nets,pads=pads,coord_offset_mm=center.tolist(),polygons=envelopes)
print(json.dumps(summary,indent=1))
(o/'input').mkdir(exist_ok=True)
(o/'input'/'coupons.json').write_text(json.dumps(result,separators=(',',':')),encoding='utf8')
(dat/'局部几何映射.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf8')

