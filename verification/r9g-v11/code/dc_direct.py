"""2.5-D sheet resistance + vertical annular barrel network. GND and supplies are solved independently.
One ampere spread over receiver disks, source disks at 0 V. Individual ports are not shorted together at the receiver."""
import sys,os,math,time,zipfile,json,resource,gc
from pathlib import Path
import numpy as np
import scipy.sparse as sp
from scipy.sparse import csgraph
from scipy.sparse.linalg import splu
import shapely as sh

base=Path(__file__).resolve().parents[1]
z=zipfile.ZipFile(base/'input'/'power-sheets.zip')
manifest=json.loads((base/'input'/'corrected_terms.json').read_text(encoding='utf8'))
cuthick=np.array([.035,.0152,.0152,.0152,.0152,.035])
between=np.array([.0994,.55,.1088,.55,.0994])
zc=np.r_[0.,np.cumsum(between+.5*(cuthick[:-1]+cuthick[1:]))]
rho=1.724e-5 # ohm mm, bulk copper near 20 deg C
def run(net,dx,plate,edge,offset):
 tic=time.perf_counter(); cfg=manifest[net]; xy=np.array([h[0:2] for h in cfg['drills']])
 X=np.arange(0.,85.65,dx)+dx*offset;Y=np.arange(0.,54.07,dx)+dx*offset
 start=0;U=[];V=[];weights=[];contacts=[None]*len(cfg['contacts']);vias=[[] for e in xy];info=[]
 def add(ii,jj,g):
    ii=np.asarray(ii,dtype=np.int32).ravel();jj=np.asarray(jj,dtype=np.int32).ravel()
    ok=(ii>=0)&(jj>=0)&(ii!=jj)
    U.append(ii[ok]);V.append(jj[ok]);weights.append(np.full(ok.sum(),g))
 for lay in range(6):
    geom=sh.from_wkb(z.read(net+'_'+str(lay)))
    bitmap=np.zeros((len(Y),len(X)),dtype=bool)
    for shape in geom.geoms:
        sh.prepare(shape)
        x,y,u,v=shape.bounds
        i,j=X.searchsorted([x-1e-7,u+1e-7]); k,l=Y.searchsorted([y-1e-7,v+1e-7])
        bitmap[k:l,i:j]|=sh.contains_xy(shape,X[None,i:j],Y[k:l,None])
    idx=np.full(bitmap.shape,-1,dtype=np.int32);n=int(bitmap.sum())
    idx[bitmap]=np.arange(start,start+n,dtype=np.int32);start+=n
    info.append(dict(layer=lay+1,n=n,area=geom.area,discrete_area=n*dx*dx))
    del bitmap
    def disk(x,y,r):
        i,j=X.searchsorted([x-r-1e-6,x+r+1e-6]);k,l=Y.searchsorted([y-r-1e-6,y+r+1e-6])
        ids=idx[k:l,i:j][(X[None,i:j]-x)**2+(Y[k:l,None]-y)**2<=r*r]
        ids=ids[ids>=0]
        if not len(ids):raise RuntimeError(('no contact',net,lay,x,y,r))
        return ids
    # One equipotential central disk per plated barrel and layer, via barrel vertical resistance kept.
    for h,(xx,yy,dd,lands) in enumerate(cfg['drills']):
        if lay not in lands:continue
        v=disk(xx,yy,dd/2);vias[h].append((lay,v))
    for gi,group in enumerate(cfg['contacts']):
        if group['layer']==lay:contacts[gi]=[disk(x,y,edge) for x,y in group['positions']]
    g=cuthick[lay]/rho
    add(idx[:,:-1],idx[:,1:],g);add(idx[:-1,:],idx[1:,:],g)
    del idx
 ids=np.arange(start,dtype=np.int32)
 for ss in vias:
    for l,d in ss:ids[d]=d[0]
 for k,ss in enumerate(vias):
    d=cfg['drills'][k][2]
    for (la,ia),(lb,ib) in zip(ss,ss[1:]):
        barrel_g=math.pi*d*plate/(rho*(zc[lb]-zc[la]))
        add(ia[0:1],ib[0:1],barrel_g)
 a0=np.concatenate(contacts[0]);zero=ids[a0[0]]; ids[ids[a0]]=zero
 ids=ids[ids];ids=ids[ids]
 u=ids[np.concatenate(U)];v=ids[np.concatenate(V)];w=np.concatenate(weights)
 del U,V,weights
 m=sp.coo_matrix((w,(u,v)),shape=(start,start)).tocsr();m=m+m.T
 del u,v,w
 m.setdiag(0.);m.eliminate_zeros()
 nums,grp=csgraph.connected_components(m,directed=False)
 origin=ids[a0[0]];keep=grp==grp[origin];n_conn=int(keep.sum())
 for p,groups in zip(cfg['contacts'],contacts):
    for gg in groups:
        if not np.all(keep[ids[gg]]):raise RuntimeError(('mesh disconnect',net,dx,p['name'],n_conn,start))
 left=int(np.sum((~keep)&(np.diff(m.indptr)>0)))
 keep[origin]=False
 redirect=np.full(len(ids),-1,dtype=np.int32);redirect[keep]=np.arange(int(keep.sum()),dtype=np.int32)
 dof=redirect[ids]
 nums_orig=start
 del redirect,grp,ids
 diag=np.array(m.sum(axis=1)).ravel();m.data*=-1;m.setdiag(diag);m=m[keep,:][:,keep].tocsr();m.sort_indices()
 del keep,diag;gc.collect()
 print(net,dx,'connected_nodes',n_conn,'omitted_disconnected_nodes',left,'build_s',round(time.perf_counter()-tic,2),flush=True)
 LU=splu(m.tocsc(),permc_spec='MMD_AT_PLUS_A',diag_pivot_thresh=0.,options={'SymmetricMode':True})
 ans=[]; transfer=[]
 for g,pp in enumerate(contacts[1:],start=1):
    rhs=np.zeros(m.shape[0])
    for nodes in pp:
        loc=dof[nodes];assert (loc>=0).all()
        np.add.at(rhs,loc,1./(len(pp)*len(loc)))
    assert abs(rhs.sum()-1.)<1e-9
    sol=LU.solve(rhs)
    rel=np.linalg.norm(m@sol-rhs)/np.linalg.norm(rhs)
    dissipated=float(sol@(m@sol));eq=float(rhs@sol)
    assert abs(dissipated-eq)/eq<1e-5 and rel<2e-6 and eq>0
    transfer.append([float(1e3*np.mean([np.mean(sol[dof[d]]) for d in area])) for area in contacts[1:]])
    row=dict(source=cfg['contacts'][0]['name'],destination=cfg['contacts'][g]['name'],n_pads=len(pp),R_mohm=1e3*eq,pad_min_mohm=1e3*min(np.mean(sol[dof[hh]])for hh in pp),pad_max_mohm=1e3*max(np.mean(sol[dof[hh]])for hh in pp),residual=rel,I2R_error=abs(dissipated-eq)/eq)
    ans.append(row)
 print('complete',net,[round(o['R_mohm'],3)for o in ans],flush=True)
 assert np.max(np.abs(np.array(transfer)-np.transpose(transfer)))<1e-4
 res=dict(terminal_version=2,transfer_mohm=transfer,net=net,pitch_mm=dx,barrel_plating_mm=plate,contact_radius_mm=edge,phase=offset,layers=info,contacts=ans,mesh_nodes_before=nums_orig,connected=n_conn,disconnected=left,elapsed=time.perf_counter()-tic,maxrss_MiB=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024)
 path=base/'results'/('r2dc_'+net+'_'+sys.argv[1]+'.json')
 path.write_text(json.dumps(res,indent=1))
if __name__=='__main__':
 tag,n,d,pl,w,off=sys.argv[1:7]
 run(n,float(d),float(pl),float(w),float(off))
