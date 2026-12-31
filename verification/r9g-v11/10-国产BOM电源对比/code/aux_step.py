"""Load transients with a prescribed current hold; two curve equivalents for ramp and sustained bias.
The controller is an envelope, not a TI switching macro. Seven-port DC transfer data are from the v11 Gerber solves."""
from pathlib import Path
import numpy as np,math,csv,itertools,subprocess,os,json,concurrent.futures as cf
o=Path(__file__).resolve().parents[1];d=o/'results';inp=o/'input'
def loadf(n):return json.loads((inp/n).read_text())
def z(n):
 t=loadf('r2dc_'+n+'.json');return np.array(t['transfer_mohm'])*.001,[r['destination'] for r in t['contacts']]
G,gn=z('GND_g25');P,pn=z('AUX_1V8_dense')
names=['C52','C16','C17','C18','C19']; gi=[gn.index(n)for n in ['U5_*']+[k+'_2'for k in names]];pi=[pn.index(n) for n in ['U5_*']+[k+'_1'for k in names]]
reg=gn.index('U11_8')
M=P[np.ix_(pi,pi)]+G[np.ix_(gi,gi)]-G[reg,gi][None,:]-G[gi,reg][:,None]+G[reg,reg]
assert np.linalg.eigvalsh(M).min()>1.e-5
A=list(csv.DictReader((inp/'Murata_AC.csv').read_text().splitlines()))
def model(part,v,mode):
 t=[i for i in A if i['MPN']==part and abs(float(i['Hz'])-100000)<.1]
 a=np.array([[float(i[k])for k in ['Vdc','C_series_uF','ESR_mohm']]for i in t])
 y=np.r_[a[a[:,0]<v,0],v]
 cv=np.interp(y,a[:,0],a[:,1])
 return (np.trapz(cv,y)/v if mode=='charge' else cv[-1]),np.interp(v,a[:,0],a[:,2])
def pars(part,volts,mode,scenario):
 cap=part['uF'];name=part['orig']
 if scenario in ['nomA','nomB']:return cap,10.,'nominal control'
 if scenario=='Aref' or not part['changed']:
    if name in ('GRM188R60J475KE19D','GRM21BR60J476ME11L','GRM155R71H104KE14D','GRM188R71A225KE15D'):
        c,e=model(name,volts,mode)
        return c,e,'Murata_LT_25C_100k'
    return cap*(.6 if cap>=4.7 else .85),10.,'common proxy'
 if scenario=='Bfit':
    old=pars(part,volts,mode,'Aref')
    return old[0],old[1],'paired-identical proxy'
 a,b=map(float,scenario[1:].split('_'))
 return cap*(a if cap>=4.7 else .85),b,'sensitivity'
raw=loadf('power_parts.json')
items={v['ref']:v for v in raw}
caps=loadf('rails.json')
for gr,ps in caps.items():
 for k,f in ps.items():items[k]['uF']=f
groups={'SYS_5V':4.9,'AUX_1V8':1.8,'CORE_1V0':1.,'IO_3V3':3.3,'AFE_5V':4.984,'NRF_3V3':3.3}
scenarios=['nomA','nomB','Aref','Bfit']+['B'+str(f)+'_'+str(es) for f,es in itertools.product([.35,.60,.85,1.],[2,10,35])]
def ng(txt,save):
    wd=o/'work'/('step_'+str(os.getpid()));wd.mkdir(exist_ok=True);tr=wd/'o.dat'
    tr.unlink(missing_ok=True);(wd/'case.cir').write_text(txt)
    p=subprocess.run(['ngspice','-b','case.cir'],cwd=wd,capture_output=True,text=True,timeout=65)
    st=p.stdout+p.stderr
    if save:(d/(save+'.cir')).write_text(txt);(d/(save+'.log')).write_text(st)
    if p.returncode or any(s in st.lower() for s in ['warning','error','timestep too small','aborted'])or not tr.exists():
        (wd/'fail.log').write_text(st);raise RuntimeError(st[-660:])
    x=np.loadtxt(tr,skiprows=1)
    assert np.isfinite(x).all()
    return x
def aux(task):
    mode,sc,ss,load,lat,temp=task
    ctime,cur={'fast':(4.465,2.8),'nom':(4.7,2.5),'slow':(4.935,2.)}[ss]
    ramp_ms=ctime*.6/cur
    target=.6*(1+100/49.9)
    init=.100
    ssC=[pars(items[n],1.8,mode,sc)for n in names]
    Z=M*(1+.00393*(temp-20))
    Z=Z+np.diag([0]+[v[1]/1000 for v in ssC])
    Y=np.linalg.inv(Z)
    assert np.linalg.norm(Y@Z-np.eye(6))<1e-6
    txt=f"""AUX RC voltage ramp and short hold-up. {mode} {sc}
.options method=gear maxord=2 reltol=1e-6 abstol=1e-10 itl4=500
Vcmd cmd 0 DC 0 PWL(0 0 {ramp_ms}m {target} 3m {target})
Vsw sw 0 DC 1 PWL(0 1 1999.989u 1 1999.991u 0 3m 0)
Shold cmd src sw 0 Sx
.model Sx sw(ron=.0001 roff=1e9 vt=.5 vh=0)
Iheld 0 src DC 0 PWL(0 0 1.6m 0 1.7m {init} 3m {init})
Iload n0 0 DC 0 PWL(0 0 1.6m 0 1.7m {init} 2m {init} 2001u {load} 3m {load})
"""
    # Pairwise conductances conserve current even with one virtual floating regulator node.
    for i in range(6):
        txt+=f'Gr{i} src n{i} src n{i} {Y[i].sum():.13g}\n'
        for j in range(i):
            txt+=f'Gt{i}t{j} n{i} n{j} n{i} n{j} {-Y[i,j]:.13g}\n'
    for j,(c,e,why)in enumerate(ssC):txt+=f'{names[j]} n{j+1} 0 {c:.12g}u\n'
    txt+=""".control
set wr_singlescale
set wr_vecnames
set numdgt=13
tran .2u 2010u 0 .3u
wrdata o.dat v(cmd) v(src) v(n0) v(n1) v(n2) v(n4) i(Vcmd)
quit
.endc
.end
"""
    show=(mode=='step'and sc in ('Aref','nomA','B0.35_10','B0.6_10','B0.85_10') and ss=='nom'and temp==25 and load==.448)
    tag='aux_'+sc if show else ''
    x=ng(txt,tag)
    assert x[-1,0]>=.00200999
    u=x[:,0]*1e6;vu=x[:,3]
    if show:np.savetxt(d/(tag+'.csv'),x,fmt='%.11g',delimiter=',',header='s,Vcmd,Vreg,U5_v,C52_internal,C16_internal,C18_internal,Ivolt',comments='')
    def cross(f):
        j=np.flatnonzero(vu>f*target)[0];return np.interp(f*target,vu[j-1:j+1],u[j-1:j+1])
    stable=np.interp(1999,u,vu);expected=target-Z[0,0]*init
    assert abs(stable-expected)<2e-5,(stable,expected)
    ans=dict(mode=mode,scenario=sc,css=ss,temperature_C=temp,Ifinal_mA=load*1000,start_90_ms=cross(.9)/1000,source_90_ms=ramp_ms*.9,Ctotal_uF=sum(x[0] for x in ssC),C16_uF=ssC[1][0],C52_uF=ssC[0][0],prestep_V=stable,static_residual_uV=(stable-expected)*1e6)
    for delay in [2,5,10]:
        ans['drop_at_'+str(delay)+'us_mV']=(stable-np.interp(2000+delay,u,vu))*1e3
        ans['V_at_'+str(delay)+'us']=np.interp(2000+delay,u,vu)
    return ans
def bank(task):
 rail,sc,mode=task;v=groups[rail];tab=[(n,*pars(items[n],v,mode,sc)) for n in caps[rail]]
 # incremental, no controller. Superposed 100mA step for 10 us; each branch own ESR.
 text=f"""Capacitor bank sensitivity test {rail} {sc}
.options reltol=1e-6 method=gear itl4=200
Itest 0 out DC 0 PWL(0 0 1u 0 2u .1 11u .1)
Rleak out 0 1e9
"""
 for n,c,e,_ in tab:text+=f'R{n} out n{n} {e}m\n{n} n{n} 0 {c}u\n'
 text+=""".control
set wr_singlescale
set wr_vecnames
set numdgt=12
tran .02u 11u 0 .02u
wrdata o.dat v(out)
quit
.endc
.end
"""
 xx=ng(text,None)
 assert xx[-1,0]>10.99e-6
 y=xx[:,1]*1e3;return dict(rail=rail,scenario=sc,mode=mode,nom_uF=sum(caps[rail].values()),total_uF=sum(c for n,c,e,_ in tab),count=len(tab),vendor_count=sum(reason.startswith('Murata')for n,c,e,reason in tab),drop_at_5us_mV=np.interp(6e-6,xx[:,0],y),drop_at_10us_mV=y[-1],charge_value_mV=.95/sum(c for n,c,e,_ in tab)*1e3)
def write(name,data):
 with (d/(name+'.csv')).open('w',newline='')as st:
    wr=csv.DictWriter(st,fieldnames=list(data[0]));wr.writeheader();wr.writerows(data)
if __name__=='__main__':
    rec=[]
    for name in groups:
        for sc in scenarios:
            for mode in ['charge','step']:
                for ref in caps[name]:
                    c,e,why=pars(items[ref],groups[name],mode,sc)
                    rec.append(dict(ref=ref,rail=name,scenario=sc,mode=mode,nom_uF=items[ref]['uF'],assumed_uF=c,ESR_mohm=e,evidence=why))
    write('cap_used',rec)
    with cf.ProcessPoolExecutor(10) as pool:
        v=list(pool.map(bank,itertools.product(groups,scenarios,['step'])))
        write('banks',v)
        print('banks',len(v))
        x=list(pool.map(aux,itertools.product(['charge','step'],scenarios,['fast','nom','slow'],[.300,.448],[10],[25,60])))
        write('aux_grid',x)
        for g in x:
            if g['scenario'] in ('Aref','B0.35_10','B0.6_10','B0.85_10')and g['css']=='nom'and g['Ifinal_mA']==448 and g['temperature_C']==25:
                print(g['scenario'],g['mode'],g['start_90_ms'],g['drop_at_5us_mV'])
        print('DONE',len(x))
