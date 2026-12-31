"""Two passive L6 tracks clipped at x=55.06,61.42 mm. No devices or logic included."""
from pathlib import Path
import shapely as sh,zipfile,json,numpy as np
base=Path(__file__).resolve().parents[1];src=base/'01-版图输入'
z=zipfile.ZipFile(src/'islands.zip')
box=sh.box(55.06,24.7,61.42,25.8);ref=sh.box(53.1,22.95,63.45,27.70)
origin=np.array([55.,24.7])
def coords(poly):return (np.array(poly.exterior.coords)[:-1]-origin).round(6).tolist()
def l(n,k):return sh.union_all([sh.from_wkb(w) for net,w in json.loads(z.read(str(n)+'.json')) if net==k])
clks=[l(5,n).intersection(box) for n in ['ADC_CLOCK','ADC_RETURN']]
assert all(g.geom_type=='Polygon'and len(g.interiors)==0 for g in clks)
plane=l(4,'GND').intersection(ref)
# The ground sheet is embedded in a 300 um guard at the edge of the cutout
shield=sh.union_all([plane,ref.buffer(.3,join_style='mitre').difference(ref)])
pins=[[55.13,25.52],[55.13,25.08],[61.34,25.62],[61.34,24.90]]
for n,(x,y) in enumerate(pins):
 p=sh.Point(x,y);assert plane.covers(p) and clks[n%2].covers(p)
 print('port',n+1,round(plane.boundary.distance(p),3))
# decompose each polygon into disjoint simple polygons, leaving holes open
def parts(p):
 if p.geom_type!='Polygon':
    for t in sh.get_parts(p):
        if t.geom_type=='Polygon':yield from parts(t)
    return
 if not p.interiors:yield p;return
 mid=p.interiors[0].centroid.x
 for region in (sh.box(50,20,mid,30),sh.box(mid,20,66,30)):
    if not p.intersection(region).is_empty:yield from parts(p.intersection(region))
pp=list(parts(shield.simplify(.001)))
assert abs(sum(x.area for x in pp)-shield.area)<.05
vias=[[x-55,y-24.7,d]for x,y,d,ss,n,ls in json.loads((src/'线段与过孔.json').read_text(encoding='utf8'))['holes'] if n=='GND' and 4 in ls and ref.covers(sh.Point(x,y))]
print('shapes',len(pp),'ground area',shield.area,'window',ref.area,'actual GND area',plane.area,'vias',vias)
geo=dict(wires=[coords(p.simplify(.0006))for p in clks],pads=(np.array(pins)-origin).round(6).tolist(),plane=[coords(q) for q in pp],barrels=vias,frame=(np.array(shield.bounds)-np.tile(origin,2)).round(6).tolist())
(base/'input'/'clock_enlarged.json').write_text(json.dumps(geo))
