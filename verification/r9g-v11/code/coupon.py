"""R9G: isolated lossless copper windows on a full reference plane (not a device/antenna model)."""
from pathlib import Path
import numpy as np
from CSXCAD import ContinuousStructure
from openEMS import openEMS
import math,sys,json,time,os,resource
base=Path(__file__).resolve().parents[1]
tag,kind,dx,er,config,border,exc,nt,steps=sys.argv[1:]
dx,er,border=map(float,(dx,er,border));nt,steps=int(nt),int(steps)
c=json.loads((base/'input/coupons.json').read_text())[kind]
wires=[np.array(a) for a in c['wires']]; pads=np.asarray(c['pads'])
xymax=np.max(np.vstack(wires),axis=0)
h=.0994;t=.035
def grad(k):
    arr=[0.]
    while arr[-1]<border: arr.append(arr[-1]+min(k*1.2**len(arr),.38))
    if tag.startswith('p'): arr.extend([arr[-1]+i*min(k*1.2**(len(arr)-1),.38) for i in range(1,9)])
    return np.array(arr[1:])
def axis(x):
    u=np.arange(-4,math.ceil(x/dx)+5)*dx
    return np.r_[u[0]-grad(dx)[::-1],u,u[-1]+grad(dx)]
g=[axis(x) for x in xymax]
nz={True:3,False:5}[dx>=.033];nz=6 if dx<.021 else nz
ntop=1 if dx>=.03 else 2
g.append(np.r_[np.linspace(0,h,nz+1),np.linspace(h,h+t,ntop+1)[1:],h+t+grad(t/ntop)])
cs=ContinuousStructure();mesh=cs.GetGrid();mesh.SetDeltaUnit(1e-3)
for k,lin in zip('xyz',g):mesh.AddLine(k,lin)
s=openEMS(NrTS=steps,EndCriteria=1e-6);s.SetCSX(cs)
bc='PML_8' if tag.startswith('p') else 'MUR'
s.SetBoundaryCond([bc,bc,bc,bc,'PEC',bc])
s.SetTimeStepFactor(.9 if tag.startswith('p') else 1.0)
fc=9e9 if tag.startswith('pf9') else 18e9
s.SetGaussExcite(0,fc);s.SetOverSampling(12)
mat=cs.AddMaterial('PP',epsilon=er);mat.AddBox([g[0][0],g[1][0],0],[g[0][-1],g[1][-1],h],priority=1)
for i,p in enumerate(wires):
    metal=cs.AddMetal('signal'+str(i+1))
    metal.AddLinPoly(p.T.tolist(),norm_dir='z',elevation=h,length=t,priority=10)
def snap(p):
    return [float(lin[np.argmin(np.abs(lin-pt))]) for lin,pt in zip(g,p)]
ps=[snap(pos) for pos in pads]
if kind=='feed':
    indices=[0,1];Z0=50.;pol=[1.,1.];drive=[int(exc)]
    if config!='off':
        csh=cs.AddLumpedElement('pad_cap',ny=2,caps=True,C=float(config)*1e-12)
        x,y=ps[2];csh.AddBox([x,y,0],[x,y,h],priority=25)
else:
    indices=[0,1,2,3] if config=='A' else [0,1,4,5];Z0=45.;pol=[1.,-1.,1.,-1.]
    drive=[0,1] if exc=='0' else [2,3]
ports=[]
for j,index in enumerate(indices):
    x,y=ps[index]; ports.append(s.AddLumpedPort(j+1,Z0,[x,y,0],[x,y,h],'z',excite=(pol[j] if j in drive else 0.),priority=35))
dest=base/'work'/tag;dest.mkdir(exist_ok=True)
cs.Write2XML(str(dest/'geometry.xml'))
print('nodes',[len(q) for q in g],'launch',tag,'ports',ps,flush=True)
tic=time.perf_counter();rc=s.Run(str(dest),cleanup=False,verbose=1,numThreads=nt);elap=time.perf_counter()-tic
freq=np.unique(np.r_[12,50,80,100,240,500,800,1000,2000,2400,2440,2480,3000,5000,8000,np.arange(10,8001,10)])*1.e6
for p in ports:p.CalcPort(str(dest),freq)
A=np.array([p.uf_inc for p in ports]);B=np.array([p.uf_ref for p in ports])
v=np.array([p.uf_tot for p in ports]);i=np.array([p.if_tot for p in ports])
other=1-int(exc)
if kind=='feed':
    src=A[int(exc)]
    r=B[int(exc)]/src;tran=B[other]/src
    rcm=np.zeros_like(r);tcm=np.zeros_like(r)
    leakage=abs(A[other]/src)
    zin=v[int(exc)]/i[int(exc)]
else:
    a,b=drive;u,w=([2,3] if a==0 else [0,1])
    src=A[a]-A[b]
    r=(B[a]-B[b])/src;tran=(B[u]-B[w])/src
    rcm=(B[a]+B[b])/src;tcm=(B[u]+B[w])/src
    leakage=np.maximum(np.abs(A[u]-A[w]),np.maximum(np.abs(A[u]+A[w]),np.abs(A[a]+A[b])))/np.abs(src)
    zin=2*(v[a]-v[b])/(i[a]-i[b])
def mag(x):return 20*np.log10(np.maximum(1e-15,np.abs(x)))
def parray(q):return np.column_stack((q.real,q.imag))
power=np.abs(r)**2+np.abs(tran)**2+np.abs(rcm)**2+np.abs(tcm)**2
assert np.all(np.isfinite(power))
delay=-np.gradient(np.unwrap(np.angle(tran)),freq)/(2*math.pi)*1.e12
values=np.column_stack([freq*1e-6,mag(r),mag(tran),np.angle(tran,deg=True),delay,mag(rcm),mag(tcm),leakage,power,zin.real,zin.imag,parray(r),parray(tran),parray(rcm),parray(tcm)])
np.savetxt(base/'results'/(tag+'.csv'),values,delimiter=',',header='MHz,Sdd11_dB,Sdd21_dB,phase21_deg,tau_ps,Scd11_dB,Scd21_dB,residual_incident_frac,Pout_Pin,Zin_real,Zin_imag,r_re,r_im,t_re,t_im,rcm_re,rcm_im,tcm_re,tcm_im',comments='',fmt='%.11g')
key=2440 if kind=='feed' else 500
info=dict(pulse_fc=fc,boundary=bc,tag=tag,case=kind,mesh_step_mm=dx,mesh=[len(k) for k in g],eps=er,border_mm=border,source_pair=exc,Z_per_pin=Z0,pad_snap_mm=ps,threshold=1e-6,time_s=elap,steps_max=steps,nthreads=nt,maxrss_MiB=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,max_p=float(np.max(power)),max_extra_incident=float(np.max(leakage)),key=values[np.where(freq==key*1e6)[0][0],:11].tolist())
(base/'results'/(tag+'.json')).write_text(json.dumps(info,indent=2))
print('RESULT',info,flush=True)
