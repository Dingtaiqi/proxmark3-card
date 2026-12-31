"""Independent re-integration of time-domain probes with measured time offsets.
Compare untapered DFT with two record tapers for 50-ohm paired lines. Sensitivity only; always preserve solver warnings.
"""
import numpy as np, csv, json, re, zipfile, math, sys
from pathlib import Path
o=Path(__file__).resolve().parents[1]
def write(file,rows):
 with file.open('w',newline='',encoding='utf-8-sig')as f:
    w=csv.DictWriter(f,fieldnames=list(rows[0].keys()));w.writeheader(); w.writerows(rows)
def log_meta(t,folder):
 s=(folder/(t+'.log')).read_text(encoding='utf-8',errors='replace')
 m=re.search(r'Time for (\d+) iterations with ([\d.eE+\-]+) cells\s*: ([.0-9]+) sec',s)
 assert m and ('nan' not in s.lower().replace('resonance','') or 'nan' not in s.split() )
 pulse=re.search(r'Excitation signal length is: (\d+)',s)
 dt=float(re.search(r'FDTD timestep is: ([^ ]+)',s)[1])
 h=re.findall(r'([+-]?\s*[\d.]+)dB\)',s)
 return dict(pulse_ns=int(pulse[1])*dt*1e9,duration_ns=int(m[1])*dt*1e9,iters=int(m[1]),cells=round(float(m[2])),runtime_s=float(m[3]),last_energy_db=float(h[-1].replace(' ','')) if h else None,threshold_met=('Max. number of timesteps was reached' not in s and int(m[1])<int(re.search(r'Max\. number of timesteps: (\d+)',s)[1]) and bool(h) and float(h[-1].replace(' ',''))<=-59.99),short_step_message='time' in s and 'very small' in s)
summ=[]
for tag in ['pdev30','pconA30','pconB30','pf9cap35','pf9open35','pf9cap25','pf9open25','pdev40','pdevRev','pconA40','pconB40','pfeedBare','pfeed25','pfeed35','device45','feed35']:
 folder=o/'04-三维与截面'
 a=json.loads((folder/(tag+'.json')).read_text())
 l=log_meta(tag,folder)
 f=np.loadtxt(folder/(tag+'.csv'),skiprows=1,delimiter=',');assert np.all(np.isfinite(f))
 for mhz in ([2400,2440,2480] if a['case']=='feed' else [12,100,240,500,1000]):
    v=f[np.isclose(f[:,0],mhz)][0]
    summ.append(dict(case=tag,step_um=a['mesh_step_mm']*1000,structure=a['case'],freq_MHz=mhz,mode='single' if a['case']=='feed' else 'differential',s11_db=v[1],s21_db=v[2],delay_ps=v[4],max_power_ratio=a['max_p'],**l))
write(folder/'局部全波汇总.csv',summ)
ck=o/'08-时钟耦合'
z=zipfile.ZipFile(o/'input'/'wave-clock.zip')
def fetch(tag,k):
 return np.loadtxt(z.open('probes/'+tag+'/port_'+k),comments='%')
freq=np.arange(1,601)*5e6
def phasor(t,a,taper):
    tau=t/t[-1]
    if taper==0: w=np.ones_like(t)
    else:
        # Only window the decay after the source has ended, leaving 200 ps for the first transmissions.
        pulse_end=(meta['pulse_ns']+.2)/(t[-1]*1.e9)
        k1,k2=(.62,1.) if taper==1 else (.42,.8)
        start,stop=pulse_end+(1-pulse_end)*k1,pulse_end+(1-pulse_end)*k2
        assert start<stop and stop<=1.0000001
        w=.5+.5*np.cos(np.pi*np.clip((tau-start)/(stop-start),0.,1.))
    return np.exp(-2j*np.pi*freq[:,None]*t)@(a*w)*np.median(np.diff(t))
def wave(S,sr=1.0):
 n=32768;dt=1/(n*5e6);time=np.arange(n)*dt-20e-9
 sig=sr*1e-9/2.563103131
 V=np.zeros(n//2+1,complex)
 V[0]=S[0].imag/(2*np.pi*freq[0])
 V[1:1+len(freq)]=S*np.exp(-.5*(sig*2*np.pi*freq)**2)*np.exp(-2j*np.pi*freq*20e-9)/(2j*np.pi*freq)
 arr=np.fft.irfft(V,n)/dt
 baseline=np.mean(arr[(time<-4.e-9)&(time>-6.e-9)])
 # Retain both raw and baseline-adjusted readouts.
 used=np.abs(time)<6e-9
 return np.max(np.abs(arr[used]))*100,np.max(np.abs(arr[used]-baseline))*100,baseline*100
out=[];check=[]
for name in sorted(q for q in z.namelist() if q.endswith('.json') and q.startswith('results/ck')):
    a=json.load(z.open(name));tag=a['tag'];drive=a['driven']-1; meta=log_meta(tag,ck)
    raw=np.loadtxt(z.open('results/'+tag+'.csv'),skiprows=1,delimiter=',')
    uu=[fetch(tag,'ut_'+str(i+1)) for i in range(4)];ii=[fetch(tag,'it_'+str(i+1)) for i in range(4)]
    assert np.max([abs(t1[1,0]-t1[0,0]-(t2[1,0]-t2[0,0])) for t1,t2 in zip(uu,ii)])<1e-15
    def solve(taper):
        # Current probes are shifted by half an FDTD time step. Use their own timestamps.
        def spectra(ls):
            return np.array([phasor(x[:,0],x[:,1],taper) for x in ls])
        U=spectra(uu);I=spectra(ii)
        A=U+50.*I;B=U-50.*I;S=B/A[drive]
        assert np.isfinite(S).all()
        return S
    for opt in (range(3) if meta['duration_ns']>meta['pulse_ns']+.45 else [0]):
        s=solve(opt)
        if opt==0:
            own=np.max(abs(s-(raw[:600,1:5].T+1j*raw[:600,5:9].T)))
            # Retain difference so library assumptions stay inspectable.
            check.append(dict(tag=tag,raw_max_complex_diff=own))
        for tr in [.5,1.,2.]:
            near=wave(s[[1,0,3,2][drive]],tr);far=wave(s[[3,2,1,0][drive]],tr)
            row=dict(tag=tag,drive_port=drive+1,dx_um=a['step_mm']*1000,rise_ns=tr,taper=opt,next_raw_pct=near[0],next_detrended_pct=near[1],baseline_pct=near[2],fext_raw_pct=far[0],fext_detrended_pct=far[1],max_p_0_to_3GHz=np.max((abs(s)**2).sum(axis=0)),**meta)
            out.append(row)
    print(tag,'port',drive+1,'threshold',meta['threshold_met'],'dif',round(float(own),6),'1ns NEXT raw/tapers',*[round(float(r['next_raw_pct']),4)for r in out if r['tag']==tag and r['rise_ns']==1],flush=True)
write(ck/'时域交叉复核.csv',out);write(ck/'频域重算误差.csv',check)
