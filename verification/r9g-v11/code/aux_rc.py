"""Low-frequency distributed RC transient. Final-voltage tolerance, switch ripple, ESL and FPGA load are deliberately separate."""
from pathlib import Path
import json,itertools,math,csv
import numpy as np
from scipy.linalg import expm
from scipy.integrate import solve_ivp
from scipy.optimize import brentq
o=Path(__file__).resolve().parents[1];D=o/'05-铜面压降';P=o/'03-电源'
def load(n):
 q=json.loads((D/('r2dc_'+n+'.json')).read_text(encoding='utf-8'))
 return np.asarray(q['transfer_mohm'])*.001,[c['destination']for c in q['contacts']]
l=['C52','C16','C17','C18','C19']
base=np.array([22.,47.,4.7,.47,.47])*1.e-6
assert np.isclose(base.sum(),74.64e-6,rtol=1e-10)
g,gn=load('GND_g25')
pc=['U5_*','R101_1']+[n+'_1' for n in l]
gc=['U5_*','R102_2']+[n+'_2' for n in l]
gi=[gn.index(x) for x in gc];rg=gn.index('U11_8')
M=g[np.ix_(gi,gi)]+g[rg,rg]-g[rg,gi][None,:]-g[gi,rg][:,None]
def test(tag,sense,cap,r_esr,slope_time,tc):
    p,pp=load('AUX_1V8_'+tag);pi=[pp.index(x)for x in pc]
    R=(p[np.ix_(pi,pi)]+M)*(1+.00393*(tc-20.))
    assert np.max(abs(R.T-R))<1e-8 and np.linalg.eigvalsh(R).min()>0
    if sense=='divider':R-=R[1].copy()[None,:]
    # The power stage is ideal. Either prescribe L5.2-U11.8 or prescribe the voltage R101.1-R102.2.
    C=base*cap
    A=R[2:,2:]+np.eye(len(l))*r_esr
    rate=np.linalg.solve(A,np.diag(1./C))
    assert np.linalg.eigvals(rate).real.min()>0
    voltage=.6*(1+100/49.9);tr=slope_time*1e-3;slope=voltage/tr;target=0.9*voltage
    inf=C*slope
    def get(t):
        if t<=tr: current=inf-expm(-t*rate)@inf
        else: current=expm(-(t-tr)*rate)@(inf-expm(-tr*rate)@inf)
        v=min(voltage,t*slope)-R[:,2:]@current
        return v,current
    crossings=[brentq(lambda time:get(time)[0][j]-target,0,tr*1.5,xtol=1e-14) for j in [0,2,5]]
    probe=tr*.9
    vv,ii=get(probe)
    # Independent implicit ODE in capacitor voltages.
    if (tag,sense,cap,r_esr,slope_time,tc)==('dense','divider',1.,.01,1.128,20):
        def ode(t,u):return np.linalg.solve(A,np.ones(5)*(slope*t)-u)/C
        num=solve_ivp(ode,[0,probe],np.zeros(5),method='Radau',rtol=1e-10,atol=1e-12)
        assert num.success
        checks=vv[2:]-r_esr*ii-num.y[:,-1]
        assert np.max(abs(checks))<2e-7
        times=np.unique(np.r_[np.linspace(0,tr*1.2,810),np.linspace(0,tr*.05,150),np.linspace(.95*tr,1.05*tr,200)])
        traces=[]
        for t in times:
            v,i=get(t);traces.append([t,v[0],v[1],v[2],v[3],v[5],sum(i),*i])
        np.savetxt(P/'AUX_RC_nominal.csv',traces,header='time_s,U5_V,feedback_pair_V,C52_V,C16_V,C18_V,Icharge_A,I_C52_A,I_C16_A,I_C17_A,I_C18_A,I_C19_A',fmt='%.11g',comments='',delimiter=',')
        print('Radau cross-check, V',np.max(abs(checks)))
    return dict(mesh=tag,controlled=sense,C_factor=cap,assumed_branch_ESR_ohm=r_esr,copper_degC=tc,source_ramp_ms=slope_time,source90_ms=slope_time*.9,U5_90_ms=crossings[0]*1e3,U5_incremental_us=(crossings[0]-.9*tr)*1e6,C52_90_ms=crossings[1]*1e3,C18_90_ms=crossings[2]*1e3,U5_at_source90=vv[0],charge_at_source90_mA=1000*sum(ii),slowest_pole_us=1e6/np.linalg.eigvals(rate).real.min())
runs=[]
for cfg in itertools.product(['dense','mid'],['source','divider'],[.35,.7,1.,1.2],[.002,.010,.035],[.9567857142857142,1.128,1.4805],[20,60]):
    runs.append(test(*cfg))
with (P/'AUX_RC_sweep.csv').open('w',newline='')as f:
 w=csv.DictWriter(f,fieldnames=runs[0].keys());w.writeheader();w.writerows(runs)
print(len(runs))
for key in ('U5_90_ms','U5_incremental_us','slowest_pole_us'):print(key,min(row[key]for row in runs),max(row[key]for row in runs))
print('nominal',next(r for r in runs if r['controlled']=='divider' and r['C_factor']==1 and r['source_ramp_ms']==1.128 and r['copper_degC']==20 and r['assumed_branch_ESR_ohm']==.010))

