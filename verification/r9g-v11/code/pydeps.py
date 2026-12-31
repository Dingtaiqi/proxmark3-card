import json,urllib.request,subprocess,os,sys,hashlib
from pathlib import Path
ref='https://pypi.org/pypi/pip/25.3/json'
with urllib.request.urlopen(ref,timeout=30) as req:
    data=json.load(req)
meta=next(f for f in data['urls'] if f['filename'].endswith('py3-none-any.whl'))
path=Path('deb')/meta['filename']
if not path.exists():
    for base in ('https://pypi.tuna.tsinghua.edu.cn/packages/', 'https://files.pythonhosted.org/packages/'):
        try:
            buf=urllib.request.urlopen(base+meta['url'].split('/packages/')[-1],timeout=25).read()
            if hashlib.sha256(buf).hexdigest()==meta['digests']['sha256']:path.write_bytes(buf);break
        except Exception as e:print(e)
assert hashlib.sha256(path.read_bytes()).hexdigest()==meta['digests']['sha256']
for idx in ('https://pypi.tuna.tsinghua.edu.cn/simple','https://pypi.org/simple'):
    rc=subprocess.call([sys.executable,'-m','pip','install','--disable-pip-version-check','--only-binary=:all:','--target','tools/python','--cache-dir','deb/cache','--retries','1','--timeout','30','--report','log/wheelreport.json','--index-url',idx,'numpy==1.23.5','scipy==1.13.1','shapely==2.1.2','h5py==3.13.0','matplotlib==3.8.4'],env=dict(os.environ,PYTHONPATH=str(path.resolve())))
    if rc==0:break
sys.exit(rc)

