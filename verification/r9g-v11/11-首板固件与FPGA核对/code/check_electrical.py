"""Read-only electrical audit. Outputs only package classes and rail checks, never new pin assignments."""
from pathlib import Path
import json,csv,zipfile,hashlib,collections,re,subprocess
o=Path(__file__).resolve().parents[1]; w=o.parents[2];pr=w/'proxmark3-card'
p=w/'交付/R9G-PROTO-Neon/R9G';pk=w/'reports/fpga-io/package-io.rpt'
src=[p/'schematic-netlist.json',p/'gerber.zip',next(p.glob('*.epro2')),pr/'fpga/pins.xdc',pr/'fpga/si3/si3.xdc',pk]
sha=lambda f:hashlib.sha256(f.read_bytes()).hexdigest()
design={c['props']['Designator']:c for c in json.loads(src[0].read_text(encoding='utf8'))['components'].values()}
pins=design['U5']['pinInfoMap'];assert design['U5']['props']['Manufacturer Part']=='XC7S15-1FTGB196C'
raw=pk.read_text(encoding='utf8');assert 'Vivado v.2025.2' in raw and 'ftgb196' in raw and 'xc7s15' in raw
pinref={r[0]:r for s in raw.splitlines() if len(r:=[x.strip() for x in s.split('|')[1:-1]])>6 and re.fullmatch('[A-Z][0-9]+',r[0])}
assert set(pinref)==set(pins) and len(pins)==196
fmap={r[1]:r[6]for r in json.loads(zipfile.ZipFile(src[1]).read("FlyingProbeTesting.json"))['pins']['rows']}
z=zipfile.ZipFile(src[2])
raw=z.read(next(p for p in z.namelist() if p.endswith('.epru'))).decode()
pcb={};comp={};active=False
for s in raw.splitlines():
 if not s.startswith(('{"type":"ATTR"','{"type":"PAD_NET"','{"type":"DOCHEAD"')):continue
 h,d=map(json.loads,s[:-1].split('||',1))
 if h['type']=='DOCHEAD':active=d['docType']=='PCB'
 if not active:continue
 if h['type']=='ATTR'and d.get('key')=='Designator':comp[d['value']]=d['parentId']
 if h['type']=='PAD_NET':k=json.loads(h['id']);pcb[k[1],k[2]]=d['padNet']
bypin={x:pcb[comp['U5'],x] for x in pins}
flat={f"{r}_{pin}":a['net']for r,o in design.items()for pin,a in o['pinInfoMap'].items()}
assert set(flat)<=set(fmap)
for k,v in pins.items():
 key='U5_'+k
 if v['net']:assert {p for p in flat if flat[p]==v['net']}=={p for p in flat if fmap[p]==fmap[key]}
 else:assert sum(fmap[pin]==fmap[key]for pin in flat)==1
vcco=collections.defaultdict(list)
for k,d in pins.items():
 if d['name'].startswith('VCCO_'):vcco[d['name'].split('_')[-1]].append(d['net'])
assert all(v==['IO_3V3']*len(v)for v in vcco.values())
def parsed(path):
 t=path.read_text(encoding='utf-8-sig')
 items={}
 for line in t.splitlines():
    if not line.strip().startswith('set_property') or 'PACKAGE_PIN' not in line:continue
    b=re.search(r'PACKAGE_PIN\s+(\S+)',line)[1];s=re.search(r'IOSTANDARD\s+(\w+)',line)[1];n=next(v for v in re.search(r'get_ports\s+(?:\{([^}]+)\}|([A-Za-z0-9_]+))',line).groups() if v)
    assert b not in items and b in pins
    items[b]=(n,s)
 assert len(set(n for n,s in items.values()))==len(items)
 assert 'CONFIG_VOLTAGE 3.3' in t and 'CFGBVS VCCO' in t
 return items
old,new=map(parsed,src[3:5])
def status(b,m):
 if b not in m:return '无用户端口约束'
 port,std=m[b]
 if not pins[b]['name'].startswith('IO_') or pinref[b][2]!='High Range' or vcco.get(pinref[b][6]) is None or std!='LVCMOS33':return '需复核电平'
 actual=pins[b]['net']
 if port==actual:return '同名'
 if re.sub(r'\[(\d+)\]',r'\1',port)==actual or re.sub(r'OE_N\[(\d+)\]',lambda x:'OE'+str(int(x[1])+1)+'_N',port)==actual:return '总线命名差异'
 if port=='ADC_CLOCK' and actual=='ADC_CLOCK_SRC' and {info['net'] for info in design['R76']['pinInfoMap'].values()}=={port,actual}:return '串阻两端名称差异'
 return '逻辑别名待核'
def checkpin(k):
 n=pins[k]['name'];net=pins[k]['net']
 assert pinref[k][3]==n and net==bypin[k]
 fly=fmap['U5_'+k]
 if net=='':
    assert fly=='' or fly.startswith('NET_')
    typ='原理图未连'
 elif net in ('IO_3V3','CORE_1V0','AUX_1V8','GND'):
    typ='电源或固定电平'
 else:typ='普通 I/O' if n.startswith('IO_') else '专用或配置端'
 return [k,typ,pinref[k][6]or'—','一致','一致','相同' if fly==net else ('未连接自动名' if not net else '自动名，全部焊盘成员一致'),status(k,old),status(k,new)]
keys=sorted(pins,key=lambda k:(k[0],int(k[1:])))
rows=[checkpin(k)for k in keys]
with (o/'results/U5-196-电气检查.csv').open('w',encoding='utf-8-sig',newline='')as f:
 wr=csv.writer(f);wr.writerow(['球位','类型','Bank','封装功能名称','原理图对 PCB','飞针网名','pins.xdc','si3.xdc']);wr.writerows(rows)
summary=dict(count=len(rows),vcco={k:len(v)for k,v in vcco.items()},class_counts=dict(collections.Counter(e[1]for e in rows)),physical=dict(collections.Counter(e[5]for e in rows)),pins_xdc=dict(collections.Counter(e[6]for e in rows)),si3_xdc=dict(collections.Counter(e[7]for e in rows)),xdc_counts=[len(old),len(new)],signal_counts=[sum(1 for k,d in pins.items()if d['net']and d['name'].startswith('IO_')and k not in m)for m in (old,new)])
for name,mm in [('base',old),('si3',new)]:
 summary[name+'_connected_unassigned']=dict(collections.Counter(rr[1]for rr in rows if rr[0]not in mm and rr[1]!='原理图未连'))
print(json.dumps(summary,ensure_ascii=False))
for ref,number,expected in [('U4','5','IO_3V3'),('U31','1','IO_3V3'),('U31','8','AFE_5V'),('U32','5','AFE_5V'),('U32','4','OE_POWER_OK'),('U11','6','')]:
 actual=design[ref]['pinInfoMap'][number]['net']
 assert actual==expected and pcb[comp[ref],number]==actual
assert not any(t['net']=='AUX_PG' for d in design.values()for t in d['pinInfoMap'].values())
summary['no_AUX_PG']=True;summary['profile_voltage_static']='LVCMOS33 vs VCCO nominal only'
summary['sha256']={str(x.relative_to(w)):sha(x) for x in src}
summary['git']=subprocess.check_output(['git','-C',str(pr),'rev-parse','HEAD'],text=True).strip()
(o/'results/电气检查.json').write_text(json.dumps(summary,indent=1,ensure_ascii=False),encoding='utf8')
