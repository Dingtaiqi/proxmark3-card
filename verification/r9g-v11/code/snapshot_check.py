"""Compare actual files on disk with SSH-delivered SHA-256 inventory. No network required."""
import hashlib, json, zipfile, csv, io
from pathlib import Path
o=Path(__file__).resolve().parents[1]
def sha(data):return hashlib.sha256(data).hexdigest()
saved=o/'00-验机/remote-evidence.json'; d=json.loads(saved.read_text(encoding='utf-8'))
assert sha(saved.read_bytes())=='4757a378fcfd4cdad112d841779b398dfe76a265ca419ac3db078a0402c3b636'
alt={'hardware.txt':'00-验机/服务器配置-换卡前.txt','hardware-after.txt':'00-验机/服务器配置-换卡后.txt','version.txt':'00-验机/求解器版本.txt','packages.tsv':'00-验机/依赖校验.tsv','ngspice-op.log':'02-模拟链/sim.log'}
paths=[f for folder in [o,*[q for q in o.glob('0*') if q.is_dir()],o/'input',o/'code'] for f in folder.iterdir() if f.is_file()]
named={f.name:f for f in paths}
for sub in ('summary','code','inputs','results','waves'):
 for n,dig in d[sub].items():
    path=(o/alt[n]) if n in alt else named[n]
    assert path.is_file() and sha(path.read_bytes())==dig,(sub,n)
with zipfile.ZipFile(o/'input/power-sheets.zip') as z:
 for k,v in d['layers'].items():assert sha(z.read(k))==v,k
 assert json.loads(z.read('terminals.json'))==json.loads((o/'input/corrected_terms.json').read_text())
assert sha((o/'复算目录-服务器.md').read_bytes())==d['readme']
rawfiles=0;tot=0
for name in d['waves']:
 z=zipfile.ZipFile(o/'input'/name);assert z.testzip() is None
 rawfiles+=len(z.namelist())
 for n in z.namelist():
    if n.startswith('results/') and n.endswith('.json'):tot+=1
    if n.startswith('results/'):
        assert sha(z.read(n))==d['results'][Path(n).name]
assert tot==36
summary={k:len(d[k]) for k in ['layers','inputs','code','results','summary','waves']}
summary['field_runs_including_calibration']=tot
summary['records_in_probe_archives']=rawfiles
summary['local_pass']='OK'
(o/'00-验机/同步校验.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
print(summary)

