"""Finite-volume C for cropped ILM copper. Unit potential; all other metal at 0. No package capacitances."""
from pathlib import Path
import numpy as np
import json,zipfile,sys,math,time,resource
from scipy.sparse import diags
from scipy.sparse.linalg import cg
import shapely as sh
import pyamg
w=Path(__file__).resolve().parents[1]
zin=zipfile.ZipFile(w/'input'/'control.zip')
eps0=8.8541878128e-12
def solve(h,er,halfwidth,edge,offset=0.,plate=False,mask=False):
    tic=time.perf_counter()
    # grid set with conductor faces and via centers resolved
    X=np.arange(81-halfwidth,81+halfwidth+.1*h,h)+offset*h
    Y=np.arange(31.5-halfwidth-.45,31.5+halfwidth+.45+.1*h,h)+offset*h
    centers=np.cumsum([0,.035,.0994,.0152,.55,.0152,.1088,.0152,.55,.0152,.0994,.035])
    cz=centers.reshape(6,2)
    sl=[0.]
    for a,b in zip(centers,centers[1:]):sl.extend(np.linspace(a,b,1+max(1,math.ceil((b-a)/h-1e-6)))[1:])
    if plate: sl=np.linspace(0.,1.,11);X=np.linspace(0,4,32);Y=np.linspace(0,3,24)
    else:
        air=np.cumsum([.01 if mask else min(.025,h)]+[min(h*(1.28**i),.28) for i in range(9)])
        sl=np.r_[-air[::-1],sl,centers[-1]+air]
    Z=np.asarray(sl)
    nx,ny,nz=len(X),len(Y),len(Z); nn=nx*ny*nz
    fixed=np.full((nz,ny,nx),-1,dtype=np.int8)
    fixed[0,:,:]=0;fixed[-1,:,:]=int(plate)
    if not plate:
        if edge=='ground':
            fixed[:,:,0]=fixed[:,:,-1]=fixed[:,0,:]=fixed[:,-1,:]=0
        for k,(a,b) in enumerate(cz):
            for state in (0,1):
                geo=sh.from_wkb(zin.read(f'{k}_{state}'))
                sh.prepare(geo)
                hit=sh.intersects_xy(geo,X[None,:],Y[:,None])
                zi=np.flatnonzero((Z>=a-1e-8)&(Z<=b+1e-8))
                for z in zi:fixed[z][hit]=state
        zi=np.flatnonzero((Z>=-1e-9)&(Z<=centers[-1]+1e-9))
        for x,y,d,t in json.loads(zin.read('barrels')):
            if x<=X[0] or y<=Y[0] or x>=X[-1] or y>=Y[-1]:continue
            hit=(X[None,:]-x)**2+(Y[:,None]-y)**2<=(d*.5)**2
            for z in zi:
                assert not np.any(fixed[z][hit]==1-t)
                fixed[z][hit]=t
    dx,dy,dz=map(np.diff,[X,Y,Z])
    def dual(d):return np.r_[d[0],d[1:]+d[:-1],d[-1]]*.5
    hx=dual(dx);hy=dual(dy)
    mid=.5*(Z[1:]+Z[:-1])
    perm=np.where((mid<0)|(mid>centers[-1]),1.,er) if not plate else np.full_like(dz,er)
    if mask and not plate:perm[(abs(mid)<.01001)|(abs(mid-centers[-1])<.01001)]=3.3
    hz=dual(dz*perm)
    ax=-hz[:,None,None]*hy[None,:,None]*np.r_[1/dx,0.][None,None,:]
    ay=-hz[:,None,None]*np.r_[1/dy,0.][None,:,None]*hx[None,None,:]
    az=-(perm/dz)[:,None,None]*hy[None,:,None]*hx[None,None,:]
    offx,offy,offz=ax.ravel()[:-1],ay.ravel()[:-nx],az.ravel()
    # x,y,z in mm, so matrix has dimensions of mm. Multiply by eps0*1e-3 for F.
    lap=diags([offx,offx,offy,offy,offz,offz],[-1,1,-nx,nx,-nx*ny,nx*ny],shape=(nn,nn),format='csr')
    del offx,offy,offz,ax,ay,az
    lap.setdiag(-np.asarray(lap.sum(axis=1)).ravel())
    nodes=fixed.ravel();free=nodes<0
    if not plate:assert np.any(nodes==1)
    u=(nodes==1).astype(float);b=-(lap@u)[free];mat=lap[free,:][:,free].tocsr();mat.sort_indices()
    print('grid',nx,ny,nz,'free',np.count_nonzero(free),'setup',round(time.perf_counter()-tic,3),flush=True)
    if plate:
        from scipy.sparse.linalg import spsolve
        u[free]=spsolve(mat,b);rc=0;st=[]
    else:
        ml=pyamg.ruge_stuben_solver(mat,max_coarse=500)
        st=[]
        sol,rc=cg(mat,b,M=ml.aspreconditioner(),rtol=3e-8,atol=0,maxiter=250,callback=lambda x:st.append(0))
        u[free]=sol
    charge=lap@u; cq=charge[nodes==1].sum()*eps0*1e9;cc=(charge@u)*eps0*1e9
    err=np.linalg.norm(charge[free])/np.linalg.norm(b)
    charge_err=abs(charge[nodes>=0].sum())/charge[nodes==1].sum()
    assert rc==0 and err<1e-6 and charge_err<.0001 and abs(cq/cc-1)<.0001,(rc,err,charge_err,cq,cc)
    if plate: assert abs(cq/(12*er*eps0*1e9)-1)<1e-8
    return dict(analytic_control=bool(plate),dx_mm=h,dk=er,halfwidth_mm=halfwidth,side_boundary=edge,shift=offset,outer_mask_10um=mask,xyz=[nx,ny,nz],nodes=nn,free_nodes=int(free.sum()),iter_count=len(st),residual=err,charge_balance=charge_err,c_from_Q_pF=cq,c_from_energy_pF=cc,wall_s=time.perf_counter()-tic,maxrss_MiB=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024)
if __name__=='__main__':
 tag,h,er,hw,edge,off,mask=sys.argv[1:]
 ans=[solve(.1,4.2,1,'open',plate=True),solve(float(h),float(er),float(hw),edge,float(off),mask=bool(int(mask)))]
 (w/'results'/('ilm_'+tag+'.json')).write_text(json.dumps(ans,indent=1))
 print('PASS',ans[-1],flush=True)

