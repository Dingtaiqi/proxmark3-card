from pathlib import Path
import zipfile, hashlib, sys
root=Path(__file__).resolve().parents[1]
mode=sys.argv[1]
names=[]
for j in sorted((root/'results').glob('*.json')):
 if not j.stem.startswith(('pf9','ck','pdev','pcon','pfeed','device45','feed35','cavity')):continue
 if not (root/'work'/j.stem).exists():continue
 if mode=='rf' and j.stem.startswith('ck'):continue
 if mode=='clock' and not j.stem.startswith('ck'):continue
 names.append(j.stem)
p=root/'work'/('wave-'+mode+'.zip')
with zipfile.ZipFile(p,'w',zipfile.ZIP_DEFLATED) as z:
 for n in names:
    for fn in ['results/'+n+'.json','results/'+n+'.csv','results/'+n+'_step.csv','log/'+n+'.log']:
        if (root/fn).is_file():z.write(root/fn,fn)
    for pp in (root/'work'/n).iterdir():
       if pp.name.startswith(('port_it_','port_ut_')) or pp.name in ('voltage','geometry.xml'):
          z.write(pp,'probes/'+n+'/'+pp.name)
print(names)
print(hashlib.sha256(p.read_bytes()).hexdigest())
print(p.stat().st_size)

