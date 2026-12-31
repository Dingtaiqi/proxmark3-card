"""Isolated four-port L6 near-end crosstalk on a cropped window; same launch on split and solid references."""
from pathlib import Path
import numpy as np
from CSXCAD import ContinuousStructure
from openEMS import openEMS
import math,json,sys,resource,time
base=Path(__file__).resolve().parents[1];tag,kind,pitch,th,source=sys.argv[1:]
d=float(pitch);threads=int(th);drive=int(source)
w=json.loads((base/'input/clock_enlarged.json').read_text());h=.0994;t=.035
def coords(a,b,step):
 q=np.arange(math.floor(a/step)-1,math.ceil(b/step)+2)*step
 ends=np.cumsum(np.minimum(step*1.21**np.arange(19),.32))
 return np.r_[q[0]-ends[::-1],q,q[-1]+ends]
# y width and trace spacing sized separately to limit staircasing of the long parallel run
gx=coords(-1.00,7.7,d*1.55);gy=coords(-1.45,2.80,d)
nz=4 if d>=.030 else 5
z0=-.5652
gz=np.r_[np.linspace(z0,-.0152,11),0.,np.linspace(0,h,nz+1)[1:],h+t,h+t+np.cumsum(np.minimum(.035*1.24**np.arange(20),.3))]
cs=ContinuousStructure();grid=cs.GetGrid();grid.SetDeltaUnit(1e-3)
for n,p in zip('xyz',[gx,gy,gz]):grid.AddLine(n,p)
band=tag.startswith('ckBand')
sim=openEMS(NrTS=99000,EndCriteria=1e-6)
sim.SetCSX(cs);sim.SetBoundaryCond(['PML_8']*4+['PEC','PML_8']);sim.SetTimeStepFactor(.91)
narrow=tag.startswith('ck3') or band
fc=1.30e9 if band else (3e9 if narrow else 22e9)
f0=1.9e9 if band else 0.
sim.SetGaussExcite(f0,fc);sim.SetOverSampling(12)
cs.AddMaterial('dielectric',epsilon=4.2).AddBox([gx[0],gy[0],z0],[gx[-1],gy[-1],h],priority=1)
ref=cs.AddMetal('L5')
(x0,y0,x1,y1)=w['frame']
assert gx[8]<x0 and gx[-9]>x1 and gy[8]<y0 and gy[-9]>y1
if kind=='plane':ref.AddBox([x0,y0,-.0152],[x1,y1,0],priority=10)
elif kind=='gerber':
 for p in w['plane']:ref.AddLinPoly(np.array(p).T.tolist(),'z',-.0152,.0152,priority=10)
else:raise ValueError(kind)
for a,b,diam in w['barrels']:ref.AddCylinder([a,b,z0],[a,b,0],diam/2,priority=10)
# Explicitly tie the artificial rim to the deep reference at corners. Same in both controls.
for x in [x0+.15,x1-.15]:
 for y in [y0+.15,y1-.15]:ref.AddCylinder([x,y,z0],[x,y,0],.12,priority=10)
for j,p in enumerate(w['wires']):
 cs.AddMetal('trace'+str(j)).AddLinPoly(np.array(p).T.tolist(),'z',h,t,priority=10)
ports=[];coords_xy=[]
for j,(xx,yy) in enumerate(w['pads']):
 x=gx[abs(gx-xx).argmin()];y=gy[abs(gy-yy).argmin()]
 ports.append(sim.AddLumpedPort(j+1,50.,[x,y,0],[x,y,h],'z',excite=int(drive==j),priority=20));coords_xy.append([float(x),float(y)])
dest=base/'work'/tag;dest.mkdir(exist_ok=True)
cs.Write2XML(str(dest/'geometry.xml'));print('shape',list(map(len,[gx,gy,gz])),'ports',coords_xy,flush=True)
toc=time.perf_counter();sim.Run(str(dest),cleanup=False,verbose=1,numThreads=threads);elapsed=time.perf_counter()-toc
freq=np.arange(1,601 if narrow else 1201)*5e6
for p in ports:p.CalcPort(str(dest),freq)
A=np.array([p.uf_inc for p in ports]);B=np.array([p.uf_ref for p in ports]);S=B/A[drive]
out_pow=(abs(S)**2).sum(axis=0);extra=max(np.max(abs(a/A[drive])) for j,a in enumerate(A) if j!=drive)
assert np.isfinite(S).all()
np.savetxt(base/'results'/(tag+'.csv'),np.c_[freq,S.T.real,S.T.imag],delimiter=',',fmt='%.12g',header='freq_Hz,re1,re2,re3,re4,im1,im2,im3,im4',comments='')
m=4096*8;dt=1/(m*5e6);t=np.arange(m)*dt; tcen=20e-9
rows=[]
# Inverse-transform response to 10–90% Gaussian rise. Units relative to an incident 1 V step.
for rise in [.5,1.,2.]:
 sigma=rise*1e-9/2.563103131
 def trace(k):
    spec=np.zeros(m//2+1,dtype=complex)
    s=S[k]
    spec[1:1+len(freq)]=s*np.exp(-.5*(2*np.pi*freq*sigma)**2-2j*np.pi*freq*tcen)/(2j*np.pi*freq)
    spec[0]=s[0].imag/(2*np.pi*freq[0])
    return np.fft.irfft(spec,m)/dt
 near=trace([1,0,3,2][drive]);far=trace([3,2,1,0][drive])
 window=abs(t-tcen)<7e-9
 summary=dict(tr_ns=rise,NEXT_pct=float(np.max(abs(near[window]))*100),FEXT_pct=float(np.max(abs(far[window]))*100),baseline_pct=float(np.max(abs(near[t<tcen*.5]))*100))
 rows.append(summary)
 if rise==1.:
    np.savetxt(base/'results'/(tag+'_step.csv'),np.c_[(t[window]-tcen)*1e9,near[window],far[window]],delimiter=',',header='ns,nearV,farV',comments='')
data=dict(tag=tag,excitation_f0=f0,excitation_fc=fc,kind=kind,step_mm=d,grid=list(map(len,[gx,gy,gz])),ports=coords_xy,driven=drive+1,seconds=elapsed,max_port_power=float(np.max(out_pow)),max_wrong_incident=float(extra),rise=rows)
(base/'results'/(tag+'.json')).write_text(json.dumps(data,indent=1))
print('RESULT',data)
