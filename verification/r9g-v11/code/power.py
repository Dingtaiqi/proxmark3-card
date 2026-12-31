"""ngspice USB plug sensitivities, isolated RLC and U9 current envelope, short sanity cross-checks.
Assumed cable and host. The host carries no active current protection model.
The late waveform is illustrative only, not firmware timing or collapse of a particular port."""
from pathlib import Path
import csv,subprocess,sys,os,math,hashlib,itertools,json
import numpy as np
from scipy import signal
base=Path(__file__).resolve().parents[1];results=base/'results'
work=base/'work'/'power';work.mkdir(exist_ok=True)
def execute(txt,tag=None):
    deck=work/'in.cir'
    deck.write_text(txt,encoding='ascii')
    file=work/'trace.dat';file.unlink(missing_ok=True)
    p=subprocess.run(['ngspice','-b','in.cir'],cwd=work,text=True,capture_output=True,timeout=80)
    msg=p.stdout+p.stderr
    if tag:(results/(tag+'.cir')).write_text(txt);(results/(tag+'.log')).write_text(msg)
    if p.returncode!=0 or not file.exists() or any(k in msg.lower() for k in ['aborted','error','warning','timestep too small']):raise RuntimeError(str(p.returncode)+msg[-1500:])
    return np.loadtxt(file,skiprows=1)
def plug(v,r,l,c,tr,esr=.025,detail=False,name=None):
    stop=max(100.,tr+90.)
    txt=f"""Plug step. Source and ESR are assumptions
.options reltol=1e-6 abstol=1e-11 vntol=1e-8 trtol=1
Vhost h 0 DC 0 PWL(0 0 {tr}u {v})
Rcable h l {r}
Lcable l bus {l}u
Resr bus cap {esr}
Cvb cap 0 {c}u
.control
set wr_singlescale
set wr_vecnames
set numdgt=12
tran 2n {stop}u 0 {5 if detail else 35}n
wrdata trace.dat v(bus) v(cap) i(Vhost)
quit
.endc
.end
"""
    q=execute(txt,name);t,x,cap,raw=q.T
    assert np.isfinite(q).all() and t[-1]>=stop*.999e-6
    j=np.argmax(x);peak=x[j]
    # Analytic response: roots of L C s^2 + (R+ESR) C s +1 for a ramp, then subtract a delayed ramp.
    C=c*1.e-6;L=l*1.e-6;T=tr*1e-6
    r1,r2=np.roots([L*C,(r+esr)*C,1]).astype(complex)
    def ramp(t):
        a=np.maximum(t,0.)
        return (a-r*C+(1+esr*C*r1)/(L*C*r1**2*(r1-r2))*np.exp(r1*a)+(1+esr*C*r2)/(L*C*r2**2*(r2-r1))*np.exp(r2*a)).real
    va=v*(ramp(t)-ramp(t-T))/T
    maxerr=float(np.max(abs(x-va)))
    if name:
        np.savetxt(results/(name+'.csv'),np.c_[t,x,cap,-raw,va],delimiter=',',header='s,VBUS_V,ideal_cap_V,source_A,closed_form_V',comments='',fmt='%.11g')
    return dict(source_V=v,R_ohm=r,L_uH=l,Ceff_uF=c,ramp_us=tr,ESR_ohm=esr,peak_V=peak,peak_at_us=t[j]*1e6,Ipeak_A=-min(raw),over_U6_abs_5p8=int(peak>5.8),over_C42_v11_6p3=int(peak>6.3),over_U8_abs_6p5=int(peak>6.5),peak_charge_uC=cap.max()*c,closed_form_err_V=maxerr)
def extended(name,v=5,r=.25,l=.6,C=6.7,tR=10,Csys=84.2,c48=4700,load=.448,enable=120,drop=180):
    sr=2000/c48;total=220
    txt=f"""Controlled host fall at t=180 ms. Simplified current-limited eFuse envelope.
.options reltol=1e-5 trtol=1 itl4=1000 abstol=1e-9
Vhost h 0 DC 0 PWL(0 0 {tR}u {v} {drop}m {v} {drop+.2}m 0 {total}m 0)
Rcable h l {r}
Lcable l bus {l}u
Resr bus cap .025
Cvb cap 0 {C}u
Ralways bus 0 250
Venable en 0 DC 0 PWL(0 0 {enable-.01}m 0 {enable}m 3.3 {total}m 3.3)
Vlim rampref 0 DC 0 PWL(0 0 {enable}m 0 {enable+5.6/sr}m 5.6 {total}m 5.6)
Bef bus insense I=max(0,min({3334/5100:.12g},(min(v(bus),v(rampref))-v(sys))/.028))
Vsense insense sys 0
Rout sys sCap 0.02
Csys sCap 0 {Csys}u
Vload gate 0 DC 0 PWL(0 0 138m 0 138.5m 1 {total}m 1)
Bload sys 0 I=v(gate)*v(sys)*{load/5:.12g}
Rleak sys 0 10meg
.control
set wr_vecnames
set wr_singlescale
set noaskquit
set numdgt=12
tran .1u {total}m 0 10u
wrdata trace.dat v(bus) v(sys) i(Vhost) i(Vsense) v(en) v(gate)
quit
.endc
.end
"""
    q=execute(txt,name);t,b,o,i,u,en,g=q.T
    assert np.all(np.isfinite(q)) and t[-1]>=.21999
    charge=(t>=enable/1e3)&(t<.138)
    steady=(t>.158)&(t<.178)
    at100=np.interp(.100,t,b)
    np.savetxt(results/(name+'.csv'),np.c_[t,b,o,-i,u,en,g],delimiter=',',header='s,VBUS_V,SYS_5V_V,Ihost_A,Iefuse_A,assumed_enable_V,assumed_load_factor',comments='',fmt='%.11g')
    def tlev(f):
        ind=np.where(o>=np.mean(o[steady])*f)[0][0]
        return t[ind]*1e3
    return dict(tag=name,Vsource=v,Rcable=r,L_uH=l,Cbus_uF=C,Csys_uF=Csys,enable_ms=enable,C48_pF=c48,max_t_ms=t.max()*1e3,VBUS100_ms_V=at100,VBUS_wire_peak_V=b.max(),SYS_rise10_90_ms=tlev(.9)-tlev(.1),Iefuse_inrush_mA=u[charge].max()*1e3,Iefuse_calc_mA=Csys*sr,host_mean_mA=-i[steady].mean()*1e3,sys_mean_V=o[steady].mean(),downstream_mean_mA=u[steady].mean()*1e3,sys_180p2ms_V=np.interp(.1802,t,o),sys_181ms_V=np.interp(.181,t,o),source_min_A=-max(i))
def write(table,name):
 with open(results/(name+'.csv'),'w',newline='') as f:
    w=csv.DictWriter(f,fieldnames=table[0].keys());w.writeheader();w.writerows(table)
def main():
    runs=[]
    for case in itertools.product([4.75,5.,5.25],[.08,.15,.25,.5],[.2,.6,1.5],[2.68,4.69,6.7,7.37],[.1,1.,10.,100.]):
        runs.append(plug(*case))
    write(runs,'plug_grid')
    details=[plug(5,.25,.6,6.7,1,detail=True,name='plug1us'),plug(5,.25,.6,6.7,10,detail=True,name='plug10us'),plug(5.25,.08,1.5,2.68,.1,detail=True,name='plug_stress')]
    write(details,'plug_detail');print(len(runs),max(x['closed_form_err_V'] for x in runs),details)
    stages=[extended('host_normal'),extended('host_fast',v=5.25,r=.15,l=.6,C=4.69,tR=1,Csys=101.04,c48=4465),extended('host_slow',v=4.75,r=.50,l=1.5,C=7.37,tR=100,Csys=33.68,c48=4935)]
    write(stages,'host_grid');print('late runs',stages)
    print('finished')
if __name__=='__main__':main()
