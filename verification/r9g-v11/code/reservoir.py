"""A separate sensitivity test. Abrupt contact, upstream reservoir initially charged, finite charging source.
This isn't a USB compliance model or a prescribed host/connector."""
from pathlib import Path
import itertools,subprocess,csv
import numpy as np
root=Path(__file__).resolve().parents[1];d=root/'results';tmp=root/'work'/'reservoir';tmp.mkdir(exist_ok=True)
def case(h,r,l,c,ilim,bulk,name=None):
  deck=f"""Charged reservoir plus finite upstream current
.options method=gear maxord=2 reltol=1e-6 abstol=1e-10 vntol=1e-8 itl4=250
Bcharge 0 src I=max(0,min({ilim},({h}-v(src))/.05))
Cstore ch 0 {bulk}u IC={h}
Rstore ch src .05
Rcable src mid {r}
Lcable mid usb {l}u IC=0
Rs usb cap .025
Centry cap 0 {c}u IC=0
Vzero usb load 0
Rpre load 0 250
.control
set wr_vecnames
set wr_singlescale
set numdgt=12
tran 1n 100u 0 25n uic
wrdata out.dat v(usb) i(lcable) v(src) v(ch) v(cap)
quit
.endc
.end
"""
  (tmp/'m.cir').write_text(deck);(tmp/'out.dat').unlink(missing_ok=True)
  p=subprocess.run(['ngspice','-b','m.cir'],cwd=tmp,text=True,capture_output=True,timeout=20)
  msg=p.stdout+p.stderr
  if p.returncode or any(k in msg.lower() for k in ('warning','error','abort','too small')):raise RuntimeError(msg[-450:])
  data=np.loadtxt(tmp/'out.dat',skiprows=1);t,v,i,src,bulk_v,cap=data.T
  assert t[-1]>=99.99e-6 and np.all(np.isfinite(data))
  cur=np.clip((h-src)/.05,0,ilim)
  # Total change in capacitor charge must equal charge supplied net of load.
  qsrc=np.trapz(cur-v/250,t)*1e6
  qcap=(bulk_v[-1]-h)*bulk+cap[-1]*c
  if name:
    (d/(name+'.cir')).write_text(deck)
    np.savetxt(d/(name+'.csv'),np.c_[data,cur],delimiter=',',header='s,vbus_V,cable_A,host_V,store_V,ideal_cap_V,source_A',comments='',fmt='%.12g')
  return dict(supply_V=h,Rwire_ohm=r,Lwire_uH=l,board_uF=c,source_limit_A=ilim,reservoir_uF=bulk,peak_V=v.max(),t_peak_us=t[v.argmax()]*1e6,Icable_max_A=i.max(),Iregulated_max_A=cur.max(),Q_error_uC=abs(qsrc-qcap),over_5V8=int(v.max()>5.8))
with (d/'plug_reservoir.csv').open('w',newline='') as f:
 for j,cfg in enumerate(itertools.product([4.75,5.,5.25],[.08,.25,.50],[.2,.6,1.5],[2.68,6.7],[.5,.9,1.5],[1,10,120,470])):
    name=None
    if cfg[:-1]==(5.,.25,.6,6.7,.5):name='plug_store'+str(cfg[-1])
    one=case(*cfg,name=name)
    if j==0:w=csv.DictWriter(f,fieldnames=one.keys());w.writeheader()
    if name: print(name,one)
    w.writerow(one)
    if j%40==0:f.flush()
print('finished',j+1)

