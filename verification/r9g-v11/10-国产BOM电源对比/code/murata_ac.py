"""Use only the public symbol and ordinary LTspice AC analysis. No model internals included."""
import os,pathlib,zipfile,subprocess,re,hashlib,math,csv,json
from pathlib import Path
o=Path(__file__).resolve().parents[1]; temp=Path(os.environ['R9TMP'])
session=temp/'lt-run';session.mkdir(exist_ok=True)
lib=temp/'dynamic.zip'
z=zipfile.ZipFile(lib);sim=temp/'lt-portable'/'LTspice.exe'
res=o/'results';records=[]
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def run(part,maxv):
    name=part[:-1];entry=next((e for e in z.namelist() if e.endswith('/'+name+'_LT.mod')),None)
    if not entry:print('no exact dynamic model for',part);return
    model=session/entry.split('/')[-1];model.write_bytes(z.read(entry))
    values=sorted({*([i*.25 for i in range(int(maxv*4)+1)]),1.8,3.3,4.984,maxv})
    vd=' '.join('%.5g'%v for v in values)
    net=session/(name+'.cir')
    net.write_text(f"""Dynamic small-signal analysis, 25 degrees C
.lib {model.name}
Vtest p 0 DC {{u}} AC 1
Xc p 0 {name} temperature=25
.step param u list {vd}
.temp 25
.ac dec 20 1k 10Meg
.options numdgt=12
.save I(Vtest)
.end
""",encoding='ascii')
    env=os.environ.copy()
    for a in ('APPDATA','LOCALAPPDATA'):env[a]=str(temp/a)
    raw=net.with_suffix('.raw')
    if raw.exists():raw.unlink()
    q=subprocess.run([str(sim),'-b',str(net),'-ascii','-ini',str(session/'config.ini')],env=env,cwd=session,capture_output=True,timeout=120,creationflags=0x08000000)
    assert q.returncode==0 and raw.exists(),q.stdout[:100]
    log=net.with_suffix('.log').read_text(errors='replace')
    assert 'error' not in log.lower() and 'warning' not in log.lower() and 'temp = 25' in log,log[-200:]
    steps=[float(x)for x in re.findall(r'(?i)\.step u=([\d.eE+-]+)',log)]
    assert len(values)==len(steps) and all(abs(x-y)<1e-7 for x,y in zip(values,steps))
    s=raw.read_text(errors='ignore').split('Values:')[1].strip().splitlines()
    assert len(s)==2*81*len(steps)
    for i,v in enumerate(steps):
        for j in range(81):
            ix=(i*81+j)*2
            freq=float(s[ix].split()[-1].split(',')[0])
            assert abs(math.log10(freq)-(3+j/20))<1e-6
            zz=-1/complex(*map(float,s[ix+1].split(',')))
            cap=-1e6/(math.tau*freq*zz.imag) if zz.imag < 0 else None
            records.append([part,v,freq,cap,zz.real*1e3,zz.imag,abs(zz)])
    print(part,'model',sha(model),'points',len(steps)*81,'5V 100k',next(t[3:5]for t in records if t[0]==part and t[1]==5 and abs(t[2]-1e5)<.01))
    (res/(name+'.log')).write_text(log.replace(str(session),'LTspice-work').replace(str(temp),'scratch'),encoding='utf8')
    (res/(name+'.cir')).write_bytes(net.read_bytes())
if __name__=='__main__':
 for pn,vm in [('GRM188R60J475KE19D',6.3),('GRM21BR60J476ME11L',6.3),('GRM31CR60J107ME39L',6.3),('GRM155R71H104KE14D',5.5),('GRM188R71A225KE15D',5.5)]:
    run(pn,vm)
 with (res/'Murata_AC.csv').open('w',newline='') as h:
    c=csv.writer(h);c.writerow('MPN,Vdc,Hz,C_series_uF,ESR_mohm,X_ohm,absZ_ohm'.split(','));c.writerows(records)
 print('simulator',sha(sim),'vendor_zip',sha(lib))
