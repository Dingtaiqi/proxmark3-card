"""Two falling voltages, both exponential. Open-circuit relative voltage before protection action only."""
from pathlib import Path
import csv,itertools,subprocess,math,numpy as np
base=Path(__file__).resolve().parents[1];w=base/'work'/'decay';w.mkdir(exist_ok=True)
dd=base/'results'
with (dd/'drop_afe_first.csv').open('w',newline='')as f:
 for case,(src,ratio) in enumerate(itertools.product([.5,1.,1.65,2.5,3.3],[.25,.5,1.,1.5,2.,3.,4.,5.,8.,10.,20.,50.,100.])):
    tau=1e-3
    t=0 if ratio<=1 else tau*math.log(5*ratio/src)/(1-1/ratio)
    peak=0 if ratio<=1 else src*math.exp(-t/(tau*ratio))-5*math.exp(-t/tau)
    txt=f"""Hold-up envelope no clamp
Cvv rail 0 1u ic=5
Rv rail 0 1k
Csrc src 0 1u ic={src}
Rs src 0 {ratio}k
.control
set wr_vecnames
set wr_singlescale
set numdgt=12
tran 1u 20m 0 2u uic
wrdata release.dat v(rail) v(src)
quit
.endc
.end
"""
    (w/'t.cir').write_text(txt);(w/'release.dat').unlink(missing_ok=True)
    r=subprocess.run(['ngspice','-b','t.cir'],capture_output=True,cwd=w,timeout=20,text=True)
    assert not r.returncode and not any(x in (r.stderr+r.stdout).lower()for x in ('warning','aborted','error'))
    a=np.loadtxt(w/'release.dat',skiprows=1);tt,v,y=a.T
    err=abs(peak-max(0,np.max(y-v)))
    assert err<2e-5
    if src==1.65 and ratio in [1.,3.,5.,10.]:
        np.savetxt(dd/('drop_AFE_r'+str(int(ratio))+'.csv'),np.c_[tt,v,y,y-v],delimiter=',',header='s,AFE5V,ADC_IN,ADC_IN_minus_AFE',comments='',fmt='%.12g')
    rec=dict(assumed_start_V=src,tau_supply_ms=1.,tau_ratio=ratio,peak_rel_V=peak,time_ms=t*1e3 if ratio>1 else '',over_0p5V=int(peak>.5),ng_compare_error_V=err)
    if case==0:writer=csv.DictWriter(f,fieldnames=rec);writer.writeheader()
    writer.writerow(rec)
print('pass',case+1)
