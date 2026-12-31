"""Run paired ngspice tests against previous grid. No actual C(V) or ESR of a substitute is inferred."""
from pathlib import Path
import numpy as np,csv,subprocess,sys,json,os,itertools,concurrent.futures as cf,hashlib
o=Path(__file__).resolve().parents[1];d=o/'results'
A=lambda f:list(csv.DictReader(f.read_text().splitlines()))
ap=A(o/'baseline/results/plug_grid.csv');ar=A(o/'baseline/results/plug_reservoir.csv')
assert len(ap)==576 and len(ar)==648
def keyed(start,stop,f,n):
    def pairs():
        for idx,r in enumerate(f):
            yield idx,tuple(float(r[k]) for k in n)
    return list(pairs())
# Recreate both published topologies. In the nominal control only the labels in the title change.
fp=keyed(0,576,ap,['source_V','R_ohm','L_uH','Ceff_uF','ramp_us'])
fr=keyed(0,648,ar,['supply_V','Rwire_ohm','Lwire_uH','board_uF','source_limit_A','reservoir_uF'])
cup=np.genfromtxt(o/'input'/'Murata_AC.csv',skip_header=1,delimiter=',',dtype=None,encoding='utf8')
mu=[t for t in cup if t[0]=='GRM188R60J475KE19D' and abs(t[2]-1e5)<1.]
mu=sorted(mu,key=lambda t:t[1])
def eq(v):
 w=[p for p in mu if p[1]<=v+.0001]
 assert abs(w[-1][1]-v)<.001
 return np.trapz([p[3]for p in w],[p[1]for p in w])/v
def run(t):
    kind,ix,vals,when=t
    v,r,l,c0=vals[:4]; rat=c0/6.7
    name,m42,mp,es=when
    cq=eq(v)
    if name.startswith('QA_'):c=cq+2*mp
    elif name.startswith('QB_'):c=4.7*m42+2*mp
    else:c=c0*(4.7*m42+2*mp)/6.7
    if name in ('B0','A0'):c=c0
    wrk=o/'work'/('usb'+str(os.getpid()));wrk.mkdir(exist_ok=True)
    if kind=='P':
        tr=vals[4];stop=max(100.,tr+90.)
        deck=f"""USB source, {name}
.options reltol=1e-6 abstol=1e-11 vntol=1e-8 trtol=1
Vhost h 0 DC 0 PWL(0 0 {tr}u {v})
Rcable h l {r}
Lcable l bus {l}u
Resr bus cap {es}
Cvb cap 0 {c}u
.control
set wr_singlescale
set wr_vecnames
set numdgt=12
tran 2n {stop}u 0 35n
wrdata trace.dat v(bus) v(cap) i(Vhost)
quit
.endc
.end
"""
    else:
        lim,bulk=vals[4:]
        deck=f"""Charged host {name}
.options method=gear maxord=2 reltol=1e-6 abstol=1e-10 vntol=1e-8 itl4=250
Bcharge 0 src I=max(0,min({lim},({v}-v(src))/.05))
Cstore ch 0 {bulk}u IC={v}
Rstore ch src .05
Rcable src mid {r}
Lcable mid usb {l}u IC=0
Rs usb cap {es}
Centry cap 0 {c}u IC=0
Vzero usb load 0
Rpre load 0 250
.control
set wr_vecnames
set wr_singlescale
set numdgt=12
tran 1n 100u 0 25n uic
wrdata trace.dat v(usb) i(lcable) v(src) v(ch) v(cap)
quit
.endc
.end
"""
    (wrk/'x.cir').write_text(deck);out=wrk/'trace.dat';out.unlink(missing_ok=True)
    cp=subprocess.run(['ngspice','-b','x.cir'],cwd=wrk,capture_output=True,text=True,timeout=30)
    st=cp.stderr+cp.stdout
    if cp.returncode or not out.exists()or any(a in st.lower()for a in ('warning','error','aborted','too small')):raise RuntimeError((t,st[-400:]))
    x=np.loadtxt(out,skiprows=1);assert x.shape[0]>100 and x[-1,0]>=99.98e-6 and np.all(np.isfinite(x))
    volt=x[:,1];vm=volt.max();cur=-x[:,3] if kind=='P' else x[:,2]
    refpeak=float((ap if kind=='P' else ar)[ix]['peak_V'])
    if name in ('A0','B0'):assert abs(vm-refpeak)<1.e-6
    if kind=='P'and (v,r,l,c0,tr)==(5.,.25,.6,6.7,1.):
        (d/(name+'.cir')).write_text(deck)
        np.savetxt(d/(name+'_trace.csv'),x[::6],fmt='%.10g',delimiter=',',header='sec,bus_V,cap_V,neg_I_A',comments='')
    return [kind,ix+1,name,v,r,l,c0,*([tr,'','']if kind=='P'else['',lim,bulk]),c,es*1e3,vm,vm-refpeak,int(vm>5.8),int(refpeak>5.8),cur.max(),x[np.argmax(volt),0]*1e6]
scenarios=[('B0',1,1,.025),('C42_m25',.75,1,.025),('C42_p25',1.25,1,.025),('all_m25',.75,.75,.025),('all_p25',1.25,1.25,.025),('ESR_lo',1,1,.0125),('ESR_hi',1,1,.05),('stress_hi',1.25,1.25,.0125),('stress_lo',.75,.75,.05)]
# Independent absolute charge-equivalent check. Do not use the earlier aggregate-C grid again here.
abseq=[('QA_Ref',1,.85,.025),('QB_40pct',.4,.85,.025),('QB_60pct',.6,.85,.025),('QB_80pct',.8,.85,.025),('QB_100pct',1,.85,.025)]
def tasks():
 for sc in scenarios+abseq:
    for code,grid in [('P',fp),('R',fr)]:
        for i,v in grid:
            if sc in abseq and v[3]!=6.7:continue
            yield code,i,v,sc
if __name__=='__main__':
 data=list(tasks());print('jobs',len(data));cnt=0
 with cf.ProcessPoolExecutor(14)as pool,(d/'usb_cases.csv').open('w',newline='')as f:
    c=csv.writer(f);c.writerow('group,index,scenario,supply_V,wire_ohm,L_uH,old_total_uF,tr_us,Ilim_A,bulk_uF,new_total_uF,ESR_mohm,peak_V,delta_to_old_V,over58,old_over58,max_A,tmax_us'.split(','))
    for i,row in enumerate(pool.map(run,data,chunksize=6)):
        if i%300==0:print(i,row[:3],flush=True);f.flush()
        c.writerow(row);cnt+=1
 assert cnt==1224*len(scenarios)+468*len(abseq)
 s=A(d/'usb_cases.csv')
 def vals(group,sc):
    return {(k['group'],int(k['index'])):float(k['peak_V'])for k in s if k['scenario']==sc and k['group']in group}
 def summary(group,sc,old):
    y=vals(group,sc);keys=sorted(y);a=np.array([old[k]for k in keys]);b=np.array([y[k]for k in keys]);delta=b-a
    return dict(group=group,label=sc,reference='QA_Ref'if sc.startswith('Q')else'old_1224',n=len(a),old_over=int(sum(a>5.8)),over=int(sum(b>5.8)),over_pct=np.mean(b>5.8)*100,change_pp=100*(np.mean(b>5.8)-np.mean(a>5.8)),peak_mean_V=b.mean(),max_V=b.max(),mean_delta_mV=1000*delta.mean(),min_delta_mV=1000*delta.min(),max_delta_mV=1000*delta.max(),worse=int(sum((a<=5.8)&(b>5.8))),better=int(sum((a>5.8)&(b<=5.8))))
 ans=[]
 old={(t,i+1):float(v['peak_V']) for t,rows in [('P',ap),('R',ar)]for i,v in enumerate(rows)}
 for group in ['P','R','PR']:
    ans.extend(summary(group,cfg[0],old)for cfg in scenarios)
    aa=vals(group,'QA_Ref');ans.extend(summary(group,cfg[0],aa)for cfg in abseq)
 assert len(ans)==42
 (d/'usb_summary.json').write_text(json.dumps(dict(charge_C42_100kHz_uF={str(v):eq(v)for v in (4.75,5,5.25)},cases=cnt,results=ans),indent=1))
 print('done',cnt)
