"""6-layer steady sheet conduction with vertical paths. Dimensionless unit heat inputs, not junction or touch temperatures."""
from pathlib import Path
import json,sys,time,resource
import numpy as np, scipy.sparse as sp
from scipy.sparse.linalg import cg, splu
import pyamg
o=Path(__file__).resolve().parents[1];s=np.load(o/'input'/'heat25.npz')
label,step,htop,hbot,kfr,wall=sys.argv[1:]; d,htop,hbot,kfr,wall=map(float,(step,htop,hbot,kfr,wall))
t0=time.monotonic();f=round(d/.025);nx=round(85.6/d);ny=round(54./d)
cu=np.array([.035,.0152,.0152,.0152,.0152,.035])*1e-3
gap=np.array([.0994,.55,.1088,.55,.0994])*1e-3
dz=gap+.5*(cu[:-1]+cu[1:]);sublam=.5*(np.r_[0,gap]+np.r_[gap,0])
kcu=385.;pitch=d*.001
Y,X=np.mgrid[0:ny,0:nx];X=(X+.5)*d;Y=(Y+.5)*d
area=(np.maximum(0,abs(X-42.8)-39.8)**2+np.maximum(0,abs(Y-27)-24)**2)<=9
a=area.sum()*pitch*pitch
fraction=np.asarray([s[str(k)].reshape(ny,f,nx,f).mean(axis=(1,3)) for k in range(6)])
kt=kcu*cu[:,None,None]*fraction+kfr*(sublam[:,None,None]+(1.-fraction)*cu[:,None,None])
viacu=np.zeros_like(X)
for x,y,diam in s['barrels']:
 if 0<=x<nx*d and 0<=y<ny*d: viacu[int(y/d),int(x/d)]+=np.pi*diam*wall*1e-6
gx=2./(1./kt[:,:,:-1]+1./kt[:,:,1:])*(area[:,:-1]&area[:,1:])[None]
gy=2./(1./kt[:,:-1,:]+1./kt[:,1:,:])*(area[:-1,:]&area[1:,:])[None]
gz=(kfr*pitch**2+kcu*viacu[None])/dz[:,None,None]*area[None]
ax=-np.pad(gx,((0,0),(0,0),(0,1))).ravel()[:-1]
ay=-np.pad(gy,((0,0),(0,1),(0,0))).ravel()[:-nx]
az=-gz.ravel()
N=nx*ny*6
K=sp.diags([ax,ax,ay,ay,az,az],[-1,1,-nx,nx,-nx*ny,nx*ny],shape=(N,N),format='csr')
amb=np.zeros((6,ny,nx));amb[0]=htop*pitch*pitch*area;amb[-1]=hbot*pitch*pitch*area;amb[:,~area]=1.
K.setdiag(-np.asarray(K.sum(axis=1)).ravel()+amb.ravel());K.sort_indices()
del ax,ay,az,gx,gy,gz,kt,viacu,fraction
names=['U5','U6','U9','U2','U17','U18','U10','U11','U12','U13']
regions={}
for k in names:
 x,y,w,h=s[k]
 regions[k]=area&(abs(X-x)<=w/2)&(abs(Y-y)<=h/2)
assert all(r.any() for r in regions.values())
def source(r):
  v=np.zeros((6,ny,nx));v[0,r]=1./r.sum();return v
patterns={'uniform':area,'U5':regions['U5']}
if label=='mid':
 for k in names[1:]:patterns[k]=regions[k]
print(label,'grid',N,'area m^2',a,flush=True)
if N<1000000:
 solve=splu(K.tocsc(),permc_spec='MMD_AT_PLUS_A',diag_pivot_thresh=0.,options={'SymmetricMode':True}).solve
else:
 pre=pyamg.ruge_stuben_solver(K,max_coarse=300).aspreconditioner()
 def solve(rhs):
    val,rc=cg(K,rhs,M=pre,rtol=1e-9,atol=0,maxiter=300);assert rc==0,rc;return val
ans={}
maps={}
for title,region in patterns.items():
    src=source(region)
    theta=solve(src.ravel()).reshape(6,ny,nx)
    err=abs((theta*amb).sum()-src.sum())
    rel=np.linalg.norm(K@theta.ravel()-src.ravel())/np.linalg.norm(src.ravel())
    assert err<1e-4 and rel<1e-5 and theta[:,area].min()>0,(err,rel)
    ans[title]=dict(max_K_per_W=theta.max(),top_mean=float(np.mean(theta[0,area])),bottom_mean=float(np.mean(theta[-1,area])),u5_average=float(theta[0,regions['U5']].mean()),residual=rel,energy_err=err)
    print(title,round(theta.max(),4),err,flush=True)
    if title in ('uniform','U5'):maps[title]=theta[0].copy()
maps['half_U5']=.5*(maps['uniform']+maps['U5'])
maps['area']=area;maps['dx']=np.asarray([d])
maps_small={k:arr[::max(1,round(.1/d)),::max(1,round(.1/d))].astype(np.float32) for k,arr in maps.items() if k!='dx'}
maps_small['dx']=np.asarray([max(d,.1)])
np.savez_compressed(o/'results'/('thermal_'+label+'.npz'),**maps_small)
data=dict(tag=label,pitch_mm=d,htop=htop,hbottom=hbot,kfr=kfr,kcu=kcu,barrel_mm=wall,barrels=len(s['barrels']),area_one_side_m2=a,grid_points=N,unit_sources=ans,elapsed_s=time.monotonic()-t0,peak_MiB=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,
 scenario_2p24_W_all_local=dict(average_both_surfaces_K_if_symmetric=1./((htop+hbot)*a)*2.24 if htop==hbot else None,uniform_top_peak_K=2.24*maps['uniform'].max(),half_in_U5_peak_K=2.24*maps['half_U5'].max(),all_in_U5_peak_K=2.24*maps['U5'].max()))
(o/'results'/('thermal_'+label+'.json')).write_text(json.dumps(data,indent=2));print('OK',label,flush=True)
