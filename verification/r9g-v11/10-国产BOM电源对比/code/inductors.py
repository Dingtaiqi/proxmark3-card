"""Periodic conduction envelope, commanded voltage states, full-cycle ngspice cross-check. Not IC macromodels."""
from pathlib import Path
import numpy as np, math,itertools,os,subprocess,csv,json,concurrent.futures as cf
from scipy.optimize import brentq,root
o=Path(__file__).resolve().parents[1];r=o/'results'
# nominal uH, MHz, rail, part, DCR typ/max milliohm at reference temp, Isat at 30%, 40K heating
parts={
'L2':(2.2,2.5,.8*(1+976/3900),'U10',('XFL4020-222MEC',21.35,23.5,3.7,8.,25.),('FTC303020D2R2MBCA',37.,45.,6.,4.7,25.)),
'L3':(2.2,2.5,3.3,'U12',('XFL4020-222MEC',21.35,23.5,3.7,8.,25.),('FTC303020D2R2MBCA',37.,45.,6.,4.7,25.)),
'L4':(1.5,2.5,.8*(1+52.3/10.),'U13',('XFL4020-152MEC',14.4,15.8,4.6,9.1,25.),('FTC303020D1R5MBCA',19.,25.,7.,6.3,25.)),
'L5':(.47,2.25,.6*(1+100/49.9),'U11',('DFE201610E-R47M=P2',26.,32.,4.8,3.6,20.),('FTC201610SR47MBCA',22.,25.,6.3,5.5,25.))}
# input copper matrix referenced to J1, 20C. nominal U9 28.2 mohm.
def z(n):return np.array(json.loads((o/'input'/('r2dc_'+n+'.json')).read_text())['transfer_mohm'])*1e-3
Zs=z('SYS_5V_dense'); Zg=z('GND_g25'); Zv=z('VBUS_dense')
regs=['U10','U11','U12','U13']
loads={'eq448':([.112]*4,0.),'mcu20':([.107]*4,.020),'coreheavy':([.20,.08,.08,.068],.020),'ioheavy':([.07,.058,.20,.10],.020),'load448':(None,0.)}
def phase(i,u,h,rl,L):
    a=rl*h/L
    b=math.expm1(-a)
    end=i+(i-u/rl)*b
    mean=(u/rl)+(i-u/rl)*(-b/a) if a>1e-12 else i
    return end,mean
def run(t):
 ref,variant,case,Vs,lmult,flimit,rt,tc,alpha=t
 val,f,vo,reg,A,B=parts[ref];p=A if variant=='A'else B
 ll=val*lmult; freq=f*flimit;rl=p[1 if rt=='typ'else 2]*.001*(1+.00393*(tc-p[5]))
 loads_in,keep=loads[case];j=regs.index(reg)
 if loads_in:
    loads_in=np.array(loads_in); assert abs(.448-sum(loads_in)-keep)<1.e-9
    drop=(((Zs+Zg[:4,:4])@loads_in)[j]+Zv[0,0]*sum(loads_in)+Zv[0,1]*keep)*(1+.00393*(tc-20))+.0282*sum(loads_in)
    v=Vs-drop;target=loads_in[j];refmode='input'
 else:v=Vs;target=.448;refmode='output'
 duration=1/freq if ref!='L4' else 2/freq
 def evaluate(i0,seg):
    i=i0;cin=cout=0;peak=bottom=i0
    for length,u,from_source,to_load in seg:
        i,imean=phase(i,u,length,rl,ll)
        cin+=imean*length*from_source;cout+=imean*length*to_load
        peak=max(peak,i);bottom=min(bottom,i)
    return i,cin/duration,cout/duration,peak,bottom
 def residual(sol,segfun):
    i0,x=sol
    y=evaluate(i0,segfun(x))
    return y[0]-i0,y[1 if refmode=='input'else 2]-target
 if ref!='L4':
    segfun=lambda d:[(duration*d,v-vo,1,1),(duration*(1-d),-vo,0,1)]
    d=vo/v
    sol=root(residual,[target/d if loads_in is not None else target,d],args=(segfun,))
    assert max(abs(a)for a in sol.fun)<1e-8
    i0,d=sol.x;segs=segfun(d);mode='CCM'
    if i0<0:
        def dcseg(k):
            im=phase(0,v-vo,k*duration,rl,ll)[0]
            fall=ll/rl*math.log1p(im*rl/vo)
            return [(k*duration,v-vo,1,1),(fall,-vo,0,1),((1-k)*duration-fall,0.,0,0)]
        lim=brentq(lambda x:dcseg(x)[2][0],1.e-8,.9999)
        d=brentq(lambda x:evaluate(0,dcseg(x))[1 if refmode=='input' else 2]-target,1e-5,lim)
        segs=dcseg(d);i0=0.;mode='DCM_fixed_frequency_proxy'
 else:
    # Buck through / freewheel, then boost charge / through, over two periods.
    a=alpha+max(0.,2*(1-vo/v))
    segfun=lambda b:[((1-a)/freq,v-vo,1,1),(a/freq,-vo,0,1),(b/freq,v,1,0),((1-b)/freq,v-vo,1,1)]
    sol=root(residual,[target,2-(2-a)*v/vo],args=(segfun,))
    assert max(abs(a)for a in sol.fun)<1.e-8
    i0,b=sol.x;segs=segfun(b);mode='mixed_PWM_proxy'
 assert min(x[0] for x in segs)>0,(t,segs)
 iend,inp,out,ip,im=evaluate(i0,segs)
 assert abs(iend-i0)<1e-7
 # PWL drive across the winding and DCR. Units: uH, us. Transition time 0.2 ps.
 pts=[];e=.0000002
 for k in range(3):
    tt=k*duration
    for index,(h,u,_,__)in enumerate(segs):
        pts.append((tt if not pts else tt+e,u));tt+=h; pts.append((tt,u))
 deck='Winding loss envelope '+ref+' '+variant+' '+case+'\n.options reltol=1e-7 abstol=1e-10 method=gear maxord=2\nVcoil src 0 DC 0 PWL('+' '.join(f'{t0:.12g}u {u:.12g}'for t0,u in pts)+')\n'+f"""Lcoil src b {ll}u IC={i0:.13g}
Rdcr b 0 {rl}
.control
set wr_singlescale
set wr_vecnames
set numdgt=14
tran {duration/500}u {3*duration}u 0 {duration/500}u uic
wrdata t.dat i(Lcoil) v(src)
quit
.endc
.end
"""
 wrk=o/'work'/('ind'+str(os.getpid()));wrk.mkdir(exist_ok=True)
 (wrk/'coil.cir').write_text(deck);(wrk/'t.dat').unlink(missing_ok=True)
 cp=subprocess.run(['ngspice','-b','coil.cir'],cwd=wrk,capture_output=True,text=True,timeout=45)
 msg=cp.stdout+cp.stderr
 assert not cp.returncode and not any(k in msg.lower()for k in ['warning','error','abort','too small']),msg[-400:]
 w=np.loadtxt(wrk/'t.dat',skiprows=1);tx=w[:,0]*1e6; ix=w[:,1]
 x=np.linspace(duration*2,duration*3,1401);y=np.interp(x,tx,ix)
 Iave=np.trapz(y,x)/duration;Irms=np.sqrt(np.trapz(y*y,x)/duration);delta=max(y)-min(y)
 err=abs(delta-(ip-im))
 assert err<.003 and tx[-1]>=2.9999*duration,(err,t)
 power_balance=1000*(v*inp-vo*out-rl*Irms**2)
 assert abs(power_balance)<.05,(power_balance,t)
 if case in ('eq448','load448') and Vs==5 and lmult==1 and flimit==1 and rt=='typ' and tc==25 and (ref!='L4' or alpha==.1):
    prefix=f'{ref}_{case}_{variant}'
    (r/(prefix+'.cir')).write_text(deck)
    np.savetxt(r/(prefix+'.csv'),np.c_[x,y],header='time_us,winding_A',comments='',delimiter=',',fmt='%.11g')
 return dict(ref=ref,variant=variant,PN=p[0],case=case,controlled=refmode,connector_or_pin_V=Vs,Vin_V=v,Vout_V=vo,L_uH=ll,f_MHz=freq,dcr_kind=rt,T_C=tc,dcr_mohm=rl*1e3,mixed_alpha=alpha,buck_off=(a if ref=='L4'else None),boost_charge=(b if ref=='L4'else None),mode=mode,Iin_mA=inp*1e3,Iout_mA=out*1e3,Icoil_mean_mA=Iave*1000,Irms_mA=Irms*1000,Ipeak_mA=ip*1000,Imin_mA=im*1000,ripple_mApp=delta*1e3,Pdc_mW=Iave**2*rl*1e3,Pcu_rms_mW=Irms**2*rl*1000,Isat_A=p[3],heat_rating_A=p[4],sat_util=ip/p[3],heat_util=Irms/p[4],analytic_pp_error_A=err,balance_resid_mW=power_balance)
if __name__=='__main__':
 tests=[]
 for k in parts:
    tests+=list(itertools.product([k],['A','B'],loads,[4.75,5.,5.25],[.8,1,1.2],[.9,1.,1.1],['typ','max'],[25,80],[.065,.1,.15]if k=='L4'else[0]))
 print(len(tests))
 with cf.ProcessPoolExecutor(14)as pool,(r/'inductor_grid.csv').open('w',newline='')as out:
    for j,y in enumerate(pool.map(run,tests,chunksize=4)):
        if j==0:writer=csv.DictWriter(out,fieldnames=list(y));writer.writeheader()
        writer.writerow(y)
        if j%300==0:out.flush();print(j)
 print('DONE',len(tests))
