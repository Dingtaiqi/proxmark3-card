"""Build a local offline evidence bundle from the intended deliverables only. No SSH helper files."""
from pathlib import Path
import hashlib,zipfile,csv,io,os,re,sys,json
base=Path(__file__).resolve().parents[1]
out=base/'R9G-v11-仿真复核与原始数据.zip'
doc=base/'output'/'pdf'/'R9G-v11-硬件仿真复核.pdf'
ordered=[doc,base/'R9G-v11-测点定位.html',base/'首板测点.csv',base/'复算说明.md',base/'复算目录-服务器.md',base/'校验统计.json',base/'求解器运行索引.csv']
files=ordered[:]
for sub in sorted(base.glob('0?-*'))+[base/'input',base/'code']:
 for f in sorted(sub.rglob('*')):
    if not f.is_file():continue
    if f.resolve()==Path(__file__).resolve() or f.name.startswith(('recovery','remote-inputs1.')) or f.name in ('服务器配置.txt',) or '__pycache__' in f.parts:continue
    files.append(f)
assert len(files)==len(set(files))
def hashdata(b):return hashlib.sha256(b).hexdigest()
def name(f):return f.relative_to(base).as_posix()
def checktext(n,b):
 if n.endswith(('.csv','.md','.txt','.log','.py','.html','.json','.sh','.xml','.tsv','.cir')):
    s=b.decode('utf-8-sig',errors='replace')
    assert not re.search(r'(?i)BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY|root@|\.xuanyuan\.run|[A-Za-z]:[\\/]Users[\\/]|[Pp]assword\s*[:=]|ToDesk|SSH-2\.0|(?:http|https)://\d+\.\d+\.\d+\.\d+',s),(n,'credentials/host check')
links=(base/'R9G-v11-测点定位.html').read_text(encoding='utf-8')
assert '__MAPS__' not in links and '__DATA__' not in links and links.count('data:image/png;base64,')==2
digest={}
for f in files:
 b=f.read_bytes();n=name(f);assert f.resolve().is_relative_to(base) and len(b)>0,n
 checktext(n,b)
 if f.suffix in ('.zip','.npz'):
    with zipfile.ZipFile(f)as z:
        assert not z.testzip()
        assert all(not Path(q).is_absolute() and '..' not in Path(q).parts for q in z.namelist())
 digest[n]=hashdata(b)
index=base/'SHA256SUMS.txt'
index.write_text(''.join(f'{sha}  {rel}\n'for rel,sha in digest.items()),encoding='utf-8')
with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
 for file in files+[index]:
    z.write(file,name(file),compress_type=zipfile.ZIP_STORED if file.suffix in ('.zip','.npz','.png','.pdf') else zipfile.ZIP_DEFLATED)
with zipfile.ZipFile(out)as z:
 assert z.testzip()is None
 assert len(z.namelist())==len(digest)+1
 for n,sha in digest.items():assert hashdata(z.read(n))==sha,n
 assert z.read(name(index))==index.read_bytes()
print('OK',len(files)+1,'members',out.stat().st_size,'bytes',hashdata(out.read_bytes()))
