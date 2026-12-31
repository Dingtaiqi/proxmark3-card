"""Empty PEC cavity reference frequency. No board data."""
import time, os, sys, pathlib, json, math, resource
import numpy as np
from scipy.optimize import minimize_scalar
from CSXCAD import ContinuousStructure
from openEMS import openEMS
tag=sys.argv[1]; dx=float(sys.argv[2]); steps,threads=map(int,sys.argv[3:5])
path=pathlib.Path('work').resolve()/tag
path.mkdir(exist_ok=True)
ref=299792458/2*math.hypot(1/.04,1/.03)
cs=ContinuousStructure()
mesh=cs.GetGrid()
mesh.SetDeltaUnit(1e-3)
for k,l in zip('xyz',[40.,30.,20.]):mesh.AddLine(k,np.linspace(0,l,int(round(l/dx))+1))
s=openEMS(NrTS=steps,EndCriteria=1.e-11)
s.SetCSX(cs);s.SetBoundaryCond(['PEC']*6)
s.SetGaussExcite(ref,3.4e9)
s.SetOverSampling(10)
cs.AddExcitation('src',exc_type=0,exc_val=[0,0,1]).AddBox([18,16,9],[18,16,11])
cs.AddProbe('voltage',p_type=0,weight=1.).AddBox([20,15,9],[20,15,11])
cs.Write2XML(str(path/'geometry.xml'))
start=time.perf_counter()
rc=s.Run(str(path),cleanup=False,verbose=1,numThreads=threads)
duration=time.perf_counter()-start
t,v=np.loadtxt(path/'voltage',comments='%',unpack=True)
assert np.isfinite(v).all() and np.ptp(v)>1e-18
data=dict(tag=tag,dx_mm=dx,cells=int(round(40/dx)*round(30/dx)*round(20/dx)),requested_steps=steps,threads=threads,elapsed_s=duration,reference_hz=ref,record_length_ns=t[-1]*1e9,samples=len(t),rss_MiB=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024)
if t[-1]>4e-9:
 sel=t>=1.3e-9; w=t[sel];g=v[sel]*np.hanning(w.size);f=lambda freq:-abs((np.exp(-2j*np.pi*freq*w)*g).sum())
 best=minimize_scalar(f,bounds=(ref*.96,ref*1.04),method='bounded')
 data.update(peak_hz=best.x,error_pct=100*(best.x/ref-1),reference_check=bool(abs(best.x/ref-1)<.005))
else:data['note']='throughput test only'
ans=path.parent.parent/'results'/(tag+'.json')
ans.write_text(json.dumps(data,indent=2))
print('RESULT',json.dumps(data),flush=True)

