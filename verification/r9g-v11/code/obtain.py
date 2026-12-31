"""Unpack packages locally, using release-metadata digests. No package manager changes."""
import apt, sys, urllib.request, subprocess, hashlib, concurrent.futures as cf, pathlib, os, time
from pathlib import Path
def sha(f):return hashlib.sha256(Path(f).read_bytes()).hexdigest()
cache=apt.Cache()
def recipes(name):
    vers=cache[name].versions
    return name,[(v.filename,v.sha256,v.version) for v in vers if v.filename and v.sha256]
targets=[recipes(k) for k in sys.argv[1:]]
def fetch(plan):
    name,choices=plan
    for path,digest,version in choices:
        dst=Path('deb')/path.split('/')[-1]
        if dst.is_file() and sha(dst)==digest:return name,dst,version,digest
        for base in ('https://mirrors.tuna.tsinghua.edu.cn/ubuntu/','https://mirrors.aliyun.com/ubuntu/','https://archive.ubuntu.com/ubuntu/'):
            try:
                with urllib.request.urlopen(base+path,timeout=14) as r: buf=r.read()
                if hashlib.sha256(buf).hexdigest()!=digest: raise ValueError('hash mismatch')
                dst.write_bytes(buf)
                return name,dst,version,digest
            except Exception as exc:print(name,str(exc)[:80],flush=True)
    return name,None,None,None
with cf.ThreadPoolExecutor(6) as pool:
    res=list(pool.map(fetch,targets))
missing=[]
for name,dst,version,digest in res:
    if not dst:missing.append(name);continue
    subprocess.run(['dpkg-deb','-x',str(dst),'tools'],check=True)
    with open('results/packages.tsv','a') as f:f.write(f"{name}\t{version}\t{digest}\n")
    print('OK',name,version,flush=True)
if missing:sys.exit('Not downloaded '+str(missing))

