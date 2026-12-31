"""Abnormal power removal envelopes. Clamp values are hypotheses, NOT characterized device curves."""
import numpy as np, subprocess,itertools,math,sys,csv
from pathlib import Path
root=Path(__file__).resolve().parents[1]
W=root/'work'/'isolation';W.mkdir(exist_ok=True)
D=root/'results'
def sim(name,txt,save=False):
 (W/'m.cir').write_text(txt);(W/'s.dat').unlink(missing_ok=True)
 r=subprocess.run(['ngspice','-b','m.cir'],cwd=W,capture_output=True,text=True,timeout=45)
 msg=r.stderr+r.stdout
 if save:
    (D/(name+'.cir')).write_text(txt); (D/(name+'.log')).write_text(msg)
 if r.returncode or 'aborted' in msg.lower() or 'error' in msg.lower() or 'warning' in msg.lower():raise RuntimeError(msg[-550:])
 a=np.loadtxt(W/'s.dat',skiprows=1);assert np.all(np.isfinite(a))
 return a
def one(name,vin,tf,delay,vf,vt,save=False):
 # U21 nominal crossing and hypothetical delay; U27 asserted; logic delay folded in.
 off=1+tf*(1-vt/3.3)+delay
 end=1+tf+delay+3
 txt=f"""IO fall; AFE stays on. Assumed clamp; SEL fall represents logic + comparator delay.
.options reltol=1e-6 abstol=1e-12 itl4=200 method=gear maxord=2
Vio io 0 DC 3.3 PWL(0 3.3 1u 3.3 {1+tf}u 0 {end}u 0)
Vinput in 0 {vin}
Vsel en 0 DC 5 PWL(0 5 {off}u 5 {off+0.012}u 0 {end}u 0)
Siso in out en 0 ss
.model ss SW(Ron=1.8 Roff=1e12 Vt=2.5 Vh=0)
Cswitch out 0 17.71p
R106 out sense 1k
Cin sense 0 4.66p
Bin sense i_inj I=max(0,(v(sense)-v(io)-{vf})/5)
Vread i_inj io 0
Rbleed sense 0 1e10
.control
set wr_vecnames
set wr_singlescale
set numdgt=12
tran 1n {end}u 0 {max(.0005,min(tf/1000,.025))}u
wrdata s.dat v(io) v(sense) i(Vread) v(en) v(out)
quit
.endc
.end
"""
 t,v,vs,ii,en,n=sim(name,txt,save).T
 if save:np.savetxt(D/(name+'.csv'),np.c_[t,v,vs,ii,en,n],delimiter=',',header='s,IO_V,sense_V,clamp_A,SEL_V,iso_V',comments='',fmt='%.11g')
 assert t[-1]>.9999*end*1e-6
 q=np.trapz(ii,t)
 return dict(input_V=vin,fall_us=tf,delay_us=delay,assumed_clamp_V=vf,supervisor_threshold_V=vt,IO_at_SEL50_V=np.interp((off+.006)*1e-6,t,v),Ipeak_mA=ii.max()*1e3,Qinject_nC=q*1e9,equivalent_rise_on_115u14_mV=q*1e9/115.14,peak_sense_minus_IO_V=np.max(vs-v),Ipeak_before_open_mA=ii[t<=off*1e-6].max()*1e3)
def raw_dc():
 txt="""DC clamp check - TI macromodel was not qualified below its operating supply
.include ../../input/OPA354.lib
.options itl1=4000 itl4=500 abstol=2e-13 reltol=1e-6 gminsteps=0 srcsteps=240 noopiter
Vio io 0 3.3
Vsource in 0 1.65
Rpath in sense 1001.8
Xopa sense output io 0 output OPA354
Rtest output 0 10meg
.nodeset V(sense)=1.65 V(output)=1.65 V(io)=3.3
.control
set wr_vecnames
set wr_singlescale
set numdgt=12
dc Vio 3.3 0 -0.01
wrdata s.dat v(io) v(sense) v(output) i(Vsource) i(Vio)
quit
.endc
.end
"""
 a=sim('opaque_dc',txt,True)
 np.savetxt(D/'opaque_dc.csv',a,delimiter=',',header='Vrail_sweep,Vio,Vsense,Vbuf,I_Vsource_A,I_Vio_A',comments='',fmt='%.12g')
 print('dc, supply below 2.5 V unsupported, rows',len(a),'end',a[-1])
def run():
 trip=1.242*(1+13.7/10)
 cases=list(itertools.product([1.65,2.5,3.3],[.5,1.,5.,20.,100.,1000.],[2,4,10],[.3,.5,.7],[trip]))
 cases+=list(itertools.product([1.65,2.5],[1.,5.,20.,100.],[2,4],[.5],[(1.223-.009-.008)*(1+13.7*.99/10.1),(1.260+.009+.008)*(1+13.7*1.01/9.9)]))
 with (D/'isolation.csv').open('w',newline='') as f:
    for i,(vin,tf,delay,vf,vt) in enumerate(cases):
        save=vin==1.65 and tf in [1.,5.,100.] and delay==4 and vf==.5 and vt==trip
        r=one('fall'+str(int(tf)),vin,tf,delay,vf,vt,save)
        if not i: writer=csv.DictWriter(f,fieldnames=r.keys());writer.writeheader()
        if save: print('case',tf, r)
        writer.writerow(r)
 print('scenarios complete',len(cases))
 raw_dc()
if __name__=='__main__':run()
