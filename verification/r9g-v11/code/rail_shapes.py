"""Local-only reduction of the original Gerber islands to sheet-model inputs."""
import json,zipfile
from pathlib import Path
import shapely as s
import numpy as np
base=Path(__file__).resolve().parents[1]
src=base/'01-版图输入'
nets=['VBUS','SYS_5V','CORE_1V0','AUX_1V8','IO_3V3','NRF_3V3','AFE_5V','GND']
a=json.loads((src/'线段与过孔.json').read_text(encoding='utf-8'))
z=zipfile.ZipFile(src/'islands.zip')
jobs={
'VBUS':['J1_A4B9 J1_B4A9','U9_5','U8_1','U6_AD2'],
'SYS_5V':['U9_6','U10_11 U10_12','U11_1','U12_11 U12_12','U13_12'],
'CORE_1V0':['L2_2','U5_*','U10_14','R17_1'],
'AUX_1V8':['L5_2','U5_*','R101_1','C52_1','C16_1','C17_1','C18_1','C19_1','TP12_1','PAD13_PWR2'],
'IO_3V3':['L3_2','U5_*','U2_1 U2_4 U2_12','U22_5','U12_14'],
'NRF_3V3':['U8_5','U6_*','U7_8'],
'AFE_5V':['U13_4','U32_5','U21_6','U28_5'],
'GND':['J1_A1B12 J1_B1A12','U10_15 U10_16 U10_17','U11_8','U12_15 U12_16 U12_17','U13_2 U13_9','U5_*','R102_2','R18_2','U12_6','U2_2 U2_5 U2_7 U2_8 U2_11','U22_2','C52_2','C16_2','C17_2','C18_2','C19_2','PAD16_PWR5']}
sch=json.loads((base.parents[1]/'交付/R9G-PROTO-Neon/R9G/schematic-netlist.json').read_text(encoding='utf8'))
pinroles={c['props']['Designator']+'_'+k:v['name'] for c in sch['components'].values()for k,v in c['pinInfoMap'].items()}
fly=json.loads(zipfile.ZipFile(base.parents[1]/'交付/R9G-PROTO-Neon/R9G/gerber.zip').read('FlyingProbeTesting.json'))['pins']['rows']
side={x[1]:0 if x[4]=='T' else 5 for x in fly}
out={}
for n,padsets in jobs.items():
 nset={r:pts[0][:2] for r,pts in a['pads'].items() if pts[0][2]==n}
 groups=[]
 for line in padsets:
    names=[p for p in nset if p.startswith(line[:-1])] if line.endswith('*') else line.split()
    if line=='U5_*':names=[k for k in names if pinroles[k].startswith(('VCCO_','VCCAUX','VCCINT','VCCBRAM','GND'))]
    assert names and all(k in nset for k in names)
    assert len({side[u]for u in names})==1
    groups.append(dict(name=line,layer=side[names[0]],pad_names=names,roles=[pinroles.get(p,'')for p in names],positions=[nset[k] for k in names]))
 out[n]=dict(contacts=groups,drills=[(x,y,d,ls) for x,y,d,slot,m,ls in a['holes'] if m==n and len(ls)>1 and not slot])
(base/'input'/'corrected_terms.json').write_text(json.dumps(out),encoding='utf-8')
with zipfile.ZipFile(base/'input'/'power-sheets.zip','w',zipfile.ZIP_DEFLATED,compresslevel=5) as q:
 for l in range(6):
    lay=json.loads(z.read(str(l)+'.json'))
    for n in nets:
        polys=[s.from_wkb(w) for k,w in lay if k==n]
        q.writestr(n+'_'+str(l),s.to_wkb(s.MultiPolygon(polys)))
 q.writestr('terminals.json',json.dumps(out))
print('reduced copper layers:',[(n,len(t['drills'])) for n,t in out.items()])
