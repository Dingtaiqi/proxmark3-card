"""Electrical change check across user-supplied netlist revisions."""
from pathlib import Path
import json,hashlib,csv
o=Path(__file__).resolve().parents[1];w=o.parents[2]
paths={'R9E rev3':'reports/硬件改版/SI3-R9E-ADC08100/rev3','R9E DFM1':'交付/R9E-DFM1-Neon/DFM1','R9F v7':'交付/R9F-PROTO-Neon/R9F','R9G v11':'交付/R9G-PROTO-Neon/R9G'}
def read(root):
 p=w/root/'schematic-netlist.json'
 return ({v['props']['Designator']:v for v in json.loads(p.read_text(encoding='utf-8-sig'))['components'].values()},hashlib.sha256(p.read_bytes()).hexdigest())
items={n:read(p) for n,p in paths.items()}
assert items['R9F v7'][1]==read('reports/硬件改版/SI3-R9F-稳定性改版/native-v7')[1]
def mpn(parts,n):return parts.get(n,{}).get('props',{}).get('Manufacturer Part','无')
def nets(parts):return {k:(v['name'],v['net'])for k,v in parts['U5']['pinInfoMap'].items()}
ref=nets(items['R9G v11'][0])
table=[]
for rev,(p,h)in items.items():
 a=nets(p)
 assert len(a)==len(ref)==196 and set(a)==set(ref)
 diffs=[k for k,v in a.items() if ref[k]!=v]
 pg=sum(t['net']=='AUX_PG'for v in p.values() for t in v['pinInfoMap'].values())
 power=[s['net']for s in p['U4']['pinInfoMap'].values()if s['name']=='VCC']
 table.append([rev,len(a),len(diffs),pg,*[mpn(p,k)for k in ('U4','U11','U31','U32')],','.join(power),h])
assert all(t[2:4]==[0,0]for t in table)
with (o/'results/四版网表比对.csv').open('w',encoding='utf-8-sig',newline='')as stream:
 wt=csv.writer(stream);wt.writerow(['版次','U5 球位数','相对 v11 的球位功能或网名差异','AUX_PG 网络端点','U4 料号','U11 料号','U31 料号','U32 料号','U4 电源网络','网表 SHA-256']);wt.writerows(table)
print([r[:4]for r in table])
