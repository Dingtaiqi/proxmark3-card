"""Local only. Parse the released R9G package, classify Gerber islands from plated holes and the netlist."""
from pathlib import Path
import sys, json, zipfile, collections, csv, hashlib, math, re, time
import shapely as sh
import numpy as np
from shapely.geometry import Point,LineString,box
from shapely.strtree import STRtree
out=Path(__file__).resolve().parent.parent
ws=out.parents[1]
project=ws/'交付'/'R9G-PROTO-Neon'/'R9G'
scripts=ws/'reports'/'硬件改版'/'SI3-R9G-全面闭环'
sys.dont_write_bytecode=True
sys.path.insert(0,str(scripts))
import verify_r9g as vg
from native_archive import read_project, rows, byref
def save(name,x):
    (res/name).write_text(json.dumps(x,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
def table(name,arr):
    with (res/name).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=arr[0].keys());w.writeheader();w.writerows(arr)
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
res=out/'01-版图输入';res.mkdir(exist_ok=True)
m=0.0254
epr=next(project.glob('*.epro2'))
pcb=next(d for d in read_project(epr) if d[0][1]['docType']=='PCB')
ger=project/'gerber.zip'
schfile=project/'schematic-netlist.json'
cplfile=project/'SMT-CPL.csv'
bomfile=project/'SMT-BOM.csv'
sch=json.loads(schfile.read_text(encoding='utf-8'))
cpl={k['Designator']:k for k in vg.table(cplfile)}
bom={t:o for o in vg.table(bomfile) for t in o['Designator'].split(',')}
assert len(bom)==len(cpl)==280 and set(bom)==set(cpl)
base=vg.schematic(sch)
rails=['VBUS','SYS_5V','CORE_1V0','AUX_1V8','IO_3V3','AFE_5V','NRF_3V3']
cap={}
for net in rails:
    cap[net]={}
    for k,(_,_,_,conn,_) in base.items():
        if not k.startswith('C') or set(conn.values())!={net,'GND'} or k not in cpl:continue
        value=cpl[k]['Value'];a=re.fullmatch(r'([.0-9]+)([pnum])F',value);assert a,(k,value)
        cap[net][k]=float(a[1])*{'p':1e-6,'n':1e-3,'u':1.0,'m':1e3}[a[2]]
totals={n:round(sum(d.values()),6) for n,d in cap.items()}
print('caps',totals,flush=True)
assert totals['VBUS']==6.7 and totals['AUX_1V8']==74.64
for ref, p,n in [('U9','5','VBUS'),('U9','6','SYS_5V'),('U9','7','SOFT_CT'),('U11','4','AUX_SS'),('U22','5','IO_3V3'),('U32','5','AFE_5V'),('U32','4','OE_POWER_OK'),('U6','K2','CORE_PG'),('R106','2','U22_SENSE'),('R80','2','ADC_SAMPLE')]:
    assert base[ref][3][p]==n,(ref,p,n)
phys=[dict(layer=json.loads(k)[1],mm=round(v['thickness']*m,7),dk=v['permittivity'],loss=v['lossTangent']) for k,v in rows(pcb,'LAYER_PHYS') if v['thickness']]
mfg_mm=[.035,.0994,.0152,.55,.0152,.1088,.0152,.55,.0152,.0994,.035]
sources={p.name:digest(p) for p in (epr,schfile,cplfile,bomfile,ger)}
save('输入核对.json',dict(sha256=sources,board='v11 delivered native',cad_stackup=phys,order_mm_no_mask=mfg_mm,order_total_no_mask_mm=sum(mfg_mm),caps_uF=cap,cap_totals_uF=totals,rail_terms={ref:{'mpn':base[ref][0],'pins':base[ref][3],'value':cpl[ref]['Value']} for ref in ['R16','U8','U9','U10','U11','U12','U13','U21','U22','U27','U28','U29','U32','R19','R80','R81','R82','R83','R97','R98','R101','R102','R106','R107','C48','C52','C112','C125']}))
exts=['GTL','G1','G2','G3','G4','GBL'];lids=[1,15,16,17,18,2];layer_of={k:i for i,k in enumerate(lids)}
segs=collections.defaultdict(list)
for _,d in rows(pcb,'LINE'):
    n=d.get('netName'); idx=layer_of.get(d['layerId'])
    if n and idx!=None:
        x,y,u,v,w=[round(d[k]*m,7) for k in ('startX','startY','endX','endY','width')]
        if math.dist((x,y),(u,v))>1e-5:segs[n].append((idx,x,y,u,v,w))
vias=[(d.get('netName'),*(round(d[k]*m,6) for k in ['centerX','centerY','viaDiameter','holeDiameter'])) for _,d in rows(pcb,'VIA')]
zs=zipfile.ZipFile(ger)
fly=json.loads(zs.read('FlyingProbeTesting.json'))
assert fly['lengthUnit']=='mil'
pads=fly['pins']['rows']
pin_net={f'{k}_{p}':v for k,o in base.items() for p,v in o[3].items()}
pth=vg.parse_drill(zs,'Drill_PTH_Through.DRL')
actual_vias=vg.parse_drill(zs,'Drill_PTH_Through_Via.DRL')
assert len(vias)==len(actual_vias)
assert np.max(np.abs(np.array(sorted([(round(x,4),round(y,4),round(d,4)) for n,x,y,o,d in vias]))-np.array(sorted([(round(x,4),round(y,4),round(d,4)) for x,y,d,s in actual_vias]))))<.001
via_xy={(round(x,3),round(y,3)):n for n,x,y,o,d in vias}
layer_geom=[];layer_tree=[];roots={};counts=[];pad_by_key=collections.defaultdict(list)
def find_root(n):
    roots.setdefault(n,n)
    while roots[n]!=n:roots[n]=roots[roots[n]];n=roots[n]
    return n
def merge(a,b):roots[find_root(a)]=find_root(b)
def idx_at(L,x,y):
    return [(L,int(k)) for k in layer_tree[L].query(Point(x,y),predicate='covered_by')]
for l,ext in enumerate(exts):
    path=next(f for f in zs.namelist() if f.endswith('.'+ext))
    assert b'%LPC' not in zs.read(path)
    parts=vg.parse_gerber_shapes(zs,ext)
    assert all(sh.is_valid(a) for a in parts)
    print('union',ext,len(parts),flush=True)
    geo=sh.get_parts(sh.union_all(parts,grid_size=0.00001))
    assert all(a.geom_type=='Polygon' for a in geo)
    layer_geom.append(geo);layer_tree.append(STRtree(geo)); counts.append(len(geo))
    print('islands',ext,len(geo),flush=True)
touches=[]
for x,y,d,slot in pth:
    island=[p for L in range(6) for p in idx_at(L,x,y)]
    if not island:raise AssertionError(('no copper PTH',x,y))
    for b in island[1:]:merge(island[0],b)
    touches.append((x,y,d,slot,island))
names=collections.defaultdict(set);owners=collections.defaultdict(set);miss=[]
seen=collections.defaultdict(set)
for p in pads:
    l=0 if p[4]=='T' else 5
    x,y=p[2]*m,p[3]*m;net=pin_net.get(p[1],p[6]); pad_by_key[p[1]].append((x,y,net))
    loc=idx_at(l,x,y)
    if not loc:miss.append(p[1])
    for key in loc:
        r=find_root(key);seen[p[1]].add(r)
        if net:names[r].add(net);owners[net].add(r)
shorts=[list(ns) for ns in names.values() if len(ns)>1]
opens=[k for k,g in owners.items() if len(g)>1]
via_err=[];hole_rec=[]
for x,y,d,slot,group in touches:
    key=find_root(group[0]); v=via_xy.get((round(x,3),round(y,3)))
    if v and names.get(key)!={v}:via_err.append((x,y,v,sorted(names.get(key,[]))))
    hole_rec.append((x,y,d,slot,next(iter(names.get(key,[])),''),[a for a,b in group]))
print('net count',len(owners),'pads',len(seen),'miss',miss[:4],'shorts',shorts[:2],'opens',opens[:5],'via mismatches',len(via_err),via_err[:3],flush=True)
audit=dict(plate_holes=len(pth),via_count=len(vias),copper_islands=counts,named_nets=len(owners),pad_keys=len(seen),split_pads=[k for k,v in seen.items() if len(v)>1],missing=miss,shorts=shorts,opens=opens,via_mismatch=via_err)
save('铜面连通核对.json',audit)
assert not (miss or shorts or opens or via_err or audit['split_pads'])
by_net=collections.defaultdict(list)
for l,geo in enumerate(layer_geom):
    for j,g in enumerate(geo):
        ns=names.get(find_root((l,j)),set());net=next(iter(ns),'')
        by_net[(l,net)].append(g)
areas=[]
for l,ext in enumerate(exts):
    near=sorted([(sum(a.area for a in shapes),n) for (k,n),shapes in by_net.items() if k==l],reverse=True)
    for area,n in near:areas.append(dict(layer=l+1,ext=ext,net=n or '(unassigned)',area_mm2=round(area,6),fragments=len(by_net[l,n])))
    print(ext,'largest area',[(round(a,2),n) for a,n in near[:4]])
table('分层铜面积.csv',areas)
adj=[1,0,3,2,5,4]
report=[];corridors=[];details={};labelled=[]
for l,geo in enumerate(layer_geom):
    idx=np.array([next(iter(names.get(find_root((l,j)),set())),'(unassigned)') for j in range(len(geo))],dtype=object)
    labelled.append(idx);sh.prepare(geo)
def owners_at(L,xs,ys):
    ix,ig=layer_tree[L].query(sh.points(xs,ys),predicate='covered_by')
    nets=np.full(len(xs),'(void)',dtype=object);nets[ix]=labelled[L][ig]
    return nets
watch=['USB_DM','USB_DP','USB_DM_J','USB_DP_J','ADC_CLOCK','ADC_CLOCK_SRC','ADC_RETURN','ADC_RETURN_SRC','ADC_LOCAL_CLK','ADC_LOCAL_SRC','ADC_CLK5','ADC_CLK5_SRC','U9_ILM','ADC_BUF','U22_SENSE','ADC_IN_ISO','ADC_SAMPLE','BLE_ANT','BLE_FEED','CLK27']+[f'ADC{t}_D{i}{s}' for t in ['',5] for i in range(8) for s in ['','_SRC']]
for n in watch:
    if not segs.get(n):continue
    total=0;keys=collections.Counter();peak=0;ls=collections.Counter()
    for l,x,y,u,v,w in segs[n]:
        L=math.hypot(x-u,y-v);stream=LineString([(x,y),(u,v)])
        ref=adj[l];total+=L;ls[l+1]+=L
        found=0
        for j in layer_tree[ref].query(stream,predicate='intersects'):
            pct=layer_geom[ref][j].intersection(stream).length
            keys[labelled[ref][j]]+=pct;found+=pct
        keys['(void)']+=max(0,L-found)
        indexes=layer_tree[ref].query(stream,predicate='intersects')
        ground=[layer_geom[ref][j] for j in indexes if labelled[ref][j]=='GND']
        if ground: stream=sh.difference(stream,sh.union_all(ground) if len(ground)>1 else ground[0])
        for section in sh.get_parts(stream):
            if section.length<0.005:continue
            peak=max(peak,section.length)
            p=section.interpolate(.5,normalized=True); other=owners_at(ref,[p.x],[p.y])[0]
            corridors.append(dict(net=n,signal_layer=l+1,ref_layer=ref+1,span_mm=round(section.length,5),x0=round(section.coords[0][0],5),y0=round(section.coords[0][1],5),x1=round(section.coords[-1][0],5),y1=round(section.coords[-1][1],5),mid_net=other))
    summary=dict(net=n,line_mm=round(total,5),via_count=sum(x[0]==n for x in vias),layer_mm=' '.join('L%d=%.3f'%(j,c) for j,c in sorted(ls.items())),any_copper_pct=round(100*(total-keys['(void)'])/total,3),gnd_pct=round(100*keys['GND']/total,3),other_copper_pct=round(100*(total-keys['(void)']-keys['GND'])/total,3),longest_non_gnd_one_segment_mm=round(peak,5),projected_copper=' '.join('%s=%.3f'%(j,c) for j,c in keys.most_common() if c>0.00001))
    report.append(summary)
table('参考铜面按网络.csv',report)
table('非地投影分段.csv',sorted(corridors,key=lambda d:-d['span_mm']))
# Local geometry for independent follow-up. No native project or full netlist is exported.
save('线段与过孔.json',dict(segs={n:segs[n] for n in watch if n in segs},vias=[v for v in vias if v[0] in watch],holes=hole_rec,pads=pad_by_key))
# Save compact WKB per island. Used for local DC extraction and for cropping before any compute job.
with zipfile.ZipFile(res/'islands.zip','w',zipfile.ZIP_DEFLATED) as cache:
    for l,geo in enumerate(layer_geom):
        cache.writestr(str(l)+'.json',json.dumps([(labelled[l][j],sh.to_wkb(g,hex=True)) for j,g in enumerate(geo)]))
print('complete')

