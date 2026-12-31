"""2-D electrostatic solver on a non-uniform rectangular dual grid.
All coordinates mm. Ground truncation, adjacent planes, mask and etched shape are explicit assumptions."""
from pathlib import Path
import sys,math,csv,json,os
import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as la
base=Path(__file__).resolve().parents[1]
out=base/'results'
out.mkdir(exist_ok=True)
eps0=8.8541878128e-12
c0=299792458.
def lines(stop,features,delta):
    seeds=sorted(set(round(t,8) for t in features+[0.,stop]))
    parts=[]
    for a,b in zip(seeds,seeds[1:]):
        n=1
        while True:
            pos=np.minimum(np.arange(n),np.arange(n)[::-1]); widths=delta*1.18**pos
            if widths.sum()>=b-a-1.e-10:break
            n+=1
        parts.extend(a+np.r_[0.,np.cumsum(widths[:-1])]*(b-a)/widths.sum())
    return np.asarray(parts+[seeds[-1]])
def simulate(w,t,h,g,dk,mask,mdk,step,extent,top=0,taper=0,side=0):
    # External ground at y=0, broadside upper air boundary at y=extent+h+t. For stripline top is a real grounded plane.
    pair=g>0
    xc=(w+g)/2 if pair else 0.
    inner=xc-w/2;outer=xc+w/2
    side_at=outer+side
    xx=lines(extent+outer,[abs(inner),outer,side_at] if side else [abs(inner),outer],step)
    x=np.r_[-xx[:0:-1],xx]
    yy=[h,h+t]
    if mask: yy+=[h+mask,h+t+mask]
    y=lines(h+t+(top or extent),yy,step)
    xx,yy=np.meshgrid(x,y)
    xa,ya=np.meshgrid(.5*(x[1:]+x[:-1]),.5*(y[1:]+y[:-1]))
    mask_eps=np.where(ya<h,dk,1.)
    if top:mask_eps[:]=dk
    if mask:
        above=np.abs(np.abs(xa)-xc)<=.5*w
        mask_eps[(ya>h)&(ya<h+mask+t*above)]=mdk
    active=(np.abs(np.abs(xx)-xc)<=w/2-taper*np.clip((yy-h)/t,0,1)+1e-9)&(yy>=h-1e-9)&(yy<=h+t+1e-9)
    fixed=active.copy()
    if side:fixed|=(abs(xx)>=side_at-1e-9)&(yy>=h-1e-9)&(yy<=h+t+1e-9)
    fixed[0,:]=fixed[-1,:]=True;fixed[:,0]=fixed[:,-1]=True
    free=np.where(~fixed.ravel())[0]
    nx=len(x);ny=len(y)
    U=np.zeros((ny*nx,2 if pair else 1))
    aa=active.ravel()
    U[aa,0]=1.
    if pair: U[aa,1]=np.sign(xx.ravel()[aa])
    dx=np.diff(x);dy=np.diff(y)
    def solve(er):
        h1=er*dy[:,None]/(2*dx[None,:]); v1=er*dx[None,:]/(2*dy[:,None])
        gx=np.r_[np.zeros((1,nx-1)),h1]+np.r_[h1,np.zeros((1,nx-1))]
        gy=np.c_[np.zeros(ny-1),v1]+np.c_[v1,np.zeros(ny-1)]
        off_x=-np.c_[gx,np.zeros(ny)].ravel()[:-1];off_y=-gy.ravel()
        lap=sp.diags([off_x,off_x,off_y,off_y],[-1,1,-nx,nx],shape=(nx*ny,nx*ny),format='csr')
        lap.setdiag(-np.asarray(lap.sum(axis=1)).ravel())
        vals=U.copy()
        vals[free,:]=np.asarray(la.spsolve(lap[free,:][:,free].tocsc(),-(lap@U)[free,:])).reshape((len(free),-1))
        q=lap@vals
        assert np.max(abs(q[free,:]))<5e-10
        return np.sum(vals*q,axis=0)*eps0/(2 if pair else 1)
    air=solve(np.ones_like(mask_eps));diel=solve(mask_eps)
    z=1/(c0*np.sqrt(diel*air));delay=np.sqrt(diel/air)*1e9/c0
    return dict(mesh_n=nx*ny,Z_single_ohm=(z[0] if not pair else None),Z_odd_ohm=(z[1] if pair else None),Z_even_ohm=(z[0] if pair else None),Z_diff_ohm=(2*z[1] if pair else None),C_pFmm=diel[-1]*1e9,delay_psmm=delay[-1],dk_eff=diel[-1]/air[-1])
def run():
    tasks=[]
    for label,w,g,h,t,top in [('USB',.15,.16,.0994,.035,0),('outer',.15,0,.0994,.035,0),('inner10',.1,0,.0994,.0152,.55),('inner11',.11,0,.0994,.0152,.55),('single094',.094,0,.0994,.035,0),('clock_pair',.12,.2,.0994,.035,0),('L4_D3',.125,0,.1088,.0152,.55)]:
        for step,ext in [(.006,2.),(.003,2.),(.0015,2.),(.0015,4.)]:
            tasks.append((label,'grid',w,t,h,g,4.2,.01 if not top else 0.,3.3,step,ext,top,0.,0.))
        if label in ['USB','outer']:
            for er in [4.05,4.1,4.55]:
                tasks.append((label,'DK',w,t,h,g,er,.01,3.3,.003,2.,0.,0.,0.))
            for m in [0.,.015,.025]:
                tasks.append((label,'mask',w,t,h,g,4.2,m,3.3,.003,2.,0.,0.,0.))
            for delta_w in [-.015,.015]:
                tasks.append((label,'etched width',w+delta_w,t,h,g-delta_w if g else 0.,4.2,.010,3.3,.003,2.,0.,0.,0.))
            for d in [.090,.110]:
                tasks.append((label,'height',w,t,d,g,4.2,.01,3.3,.003,2.,0.,0.,0.))
            for side in [.15,.3]:
                tasks.append((label,'coplanar ground',w,t,h,g,4.2,.01,3.3,.003,2.,0.,0.,side))
            # Geometric examples, not a manufacturing tolerance declaration.
            for delta_w,d,er in [(-.015,.11,4.05),(.015,.09,4.55)]:
                tasks.append((label,'combined stress',w+delta_w,t,d,g-delta_w if g else 0.,er,.01,3.3,.003,2.,0.,0.,0.))
    for d in [.10,.125,.15]:
        tasks.append(('symmetric_stripline','reference',d,.015,.10,0.,4.,0.,3.3,.003,2.,.10,0.,0.))
    for i,task in enumerate(tasks):
        lab,run,*v=task
        x=simulate(*v)
        if lab=='symmetric_stripline':assert abs(x['dk_eff']-4.)<1e-7
        row={**dict(zip('id group w_mm t_mm h_mm gap_mm Er mask_mm mask_Er fine_step_mm truncation_mm upper_gap_mm taper sideground_gap_mm'.split(),task)),**x}
        if i==0:
            stream=(out/'section.csv').open('w',newline='');writer=csv.DictWriter(stream,fieldnames=row.keys());writer.writeheader()
        writer.writerow(row);stream.flush()
        if run in ('grid','combined stress'):print(lab,run,round(v[7]*1e3,2),x['mesh_n'],round(x['Z_diff_ohm'] or x['Z_single_ohm'],4),round(x['delay_psmm'],4))
    stream.close()
if __name__=='__main__':run()

