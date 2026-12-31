"""Index all jobs from actual solver output. Re-evaluate checks from local data."""
import re,sys,json,csv,hashlib,zipfile
from pathlib import Path
import numpy as np
base=Path(__file__).resolve().parents[1]; data=base/'input'
table=[]
def digest(b):return hashlib.sha256(b).hexdigest()
def log_group(group):
 z=zipfile.ZipFile(data/('wave-'+group+'.zip'))
 for p in sorted(z.namelist()):
    if not p.endswith('.json') or not p.startswith('results/'):continue
    d=json.loads(z.read(p));tag=d['tag'];s=z.read('log/'+tag+'.log').decode(errors='replace')
    limit=int(re.search(r'Max. number of timesteps: (\d+)',s)[1])
    req=int(re.search(r'Multithreaded engine using (\d+) threads',s)[1])
    timing=re.search(r'Time for (\d+) iterations with ([\d.eE+.-]+) cells\s*: ([.0-9]+) sec',s)
    it=int(timing[1]);sec=float(timing[3])
    h=re.findall(r'([+-]?\s*[\d.]+)dB\)',s)
    last=float(h[-1].replace(' ','')) if h else None
    cond=(it<limit and 'timesteps was reached' not in s and last is not None and last<=-59.99)
    geom=z.read(f'probes/{tag}/geometry.xml')
    if tag.startswith('cavity'):
        section='空腔'; cmd=f"python3 code/cavity.py {tag} {d['dx_mm']} {limit} {req}"
        key='校验解析频率'
        assert d['reference_check']
    elif group=='clock':
        section='时钟区'
        filename='window_trial.py' if 'Large' in tag else 'clock_window.py'
        cmd=f"python3 code/{filename} {tag} {d['kind']} {d['step_mm']} {req} {d['driven']-1}"
        key='达到能量条件' if cond else '步数上限，仅作敏感性对照'
    else:
        section='器件侧' if d['case']=='device' else ('连接器侧' if d['case']=='connector' else '馈线')
        arg='B' if 'conB' in tag else 'A'
        if d['case']=='feed':arg='off' if (tag=='pfeedBare' or 'open' in tag) else '0.8'
        cmd=f"python3 code/coupon.py {tag} {d['case']} {d['mesh_step_mm']} {d['eps']} {arg} {d['border_mm']} {d['source_pair']} {req} {limit}"
        key='达到能量条件' if cond else '步数上限，仅作敏感性对照'
        assert req==d['nthreads'] and limit==d['steps_max']
    table.append(dict(case=tag,region=section,steps=it,step_cap=limit,elapsed_s=sec,threads=req,last_reported_dB=last,status=key,mesh_sha256=digest(geom),command_in_independent_folder=cmd))
log_group('clock');log_group('rf')
with (base/'求解器运行索引.csv').open('w',encoding='utf-8-sig',newline='')as f:
 w=csv.DictWriter(f,fieldnames=list(table[0]));w.writeheader();w.writerows(table)
print(len(table), 'runs incl references,',sum(t['status']=='达到能量条件' for t in table),'field passes')
print('summed stepping time h',round(sum(t['elapsed_s']for t in table)/3600,2))

