"""Crop only an internal voltage-control node and the surrounding passive copper for electrostatics."""
from pathlib import Path
import zipfile,json,shapely as sh,collections
root=Path(__file__).resolve().parents[1]
src=root/'01-版图输入'
mask=sh.box(77.5,27.5,84.5,35.5)
srcfile=zipfile.ZipFile(src/'islands.zip')
h=json.loads((src/'线段与过孔.json').read_text(encoding='utf-8'))['holes']
vias=[(x,y,d,1 if net=='U9_ILM' else 0) for x,y,d,slot,net,lands in h if not slot and mask.contains(sh.Point(x,y))]
assert sum(v[-1] for v in vias)==2
with zipfile.ZipFile(root/'input'/'control.zip','w',zipfile.ZIP_DEFLATED) as z:
    z.writestr('barrels',json.dumps(vias))
    for k in range(6):
        tmp={0:[],1:[]}
        for n,wkb in json.loads(srcfile.read(str(k)+'.json')):
            cc=sh.from_wkb(wkb)
            if not cc.intersects(mask):continue
            g=cc.intersection(mask)
            tmp[int(n=='U9_ILM')].append(g)
        a,b=[sh.union_all(x)for x in tmp.values()]
        print(k+1,a.area,b.area,a.distance(b) if not b.is_empty else '-')
        assert not a.intersects(b)
        for j,g in enumerate([a,b]):z.writestr(str(k)+'_'+str(j),sh.to_wkb(g))

