"""Small signal transfer of board connections. Does not include converter switching or op-amp power-off behavior."""
import csv,os,sys,subprocess,math,json,itertools,hashlib
from pathlib import Path
import numpy as np
base=Path(__file__).resolve().parents[1]
folder=base/'work'/'afe';folder.mkdir(exist_ok=True)
result=base/'results'; model=base/'input/OPA354.lib'
assert hashlib.sha256(model.read_bytes()).hexdigest()=='48aeb72c445e6387b1a68110ad508658bc263882f394c78753d56201351ccd07'
def solve(j,rs,sw,ron,load,cf,rpct,spare,vc):
    net=f"""Input to ADC small-signal sensitivity
.include ../../input/OPA354.lib
.options itl1=4000 itl4=500 abstol=2e-13 reltol=1e-6
Vio vio 0 {vc}
Vsrc src 0 dc 1.4 ac 1
Rsrc src adc_in {rs}
Ru32a adc_in mid {ron/2}
Csw mid 0 {sw}p
Ru32b mid iso {ron/2}
Ciso iso 0 {0.71*spare}p
R106 iso sense {1000*rpct}
Csense sense 0 {0.16*spare+0.5}p
Xu22 sense buf vio 0 buf OPA354
Cbuf buf 0 {0.5*spare}p
R80 buf sample {68*rpct}
C112 sample 0 {cf}p
Csample sample 0 {load+1.5*spare}p
.control
set noaskquit
set numdgt=15
set wr_singlescale
set wr_vecnames
op
wrdata op.dat v(sense) v(buf) v(sample) i(Vio)
ac dec 180 1k 200Meg
wrdata ac.dat v(adc_in) v(sense) v(buf) v(sample)
quit
.endc
.end
"""
    (folder/'in.cir').write_text(net)
    for k in ['op.dat','ac.dat']:(folder/k).unlink(missing_ok=True)
    q=subprocess.run(['ngspice','-b','in.cir'],cwd=folder,capture_output=True,text=True,timeout=35)
    msg=q.stdout+q.stderr
    if j==0 or q.returncode or not (folder/'ac.dat').exists(): (result/'ngspice-op.log').write_text(msg)
    assert q.returncode==0 and (folder/'ac.dat').exists() and 'analysis aborted' not in msg.lower(),msg[-450:]
    op=np.loadtxt(folder/'op.dat',skiprows=1)
    assert abs(op[3]-1.4)<.05 and abs(op[4])<.05,op
    a=np.loadtxt(folder/'ac.dat',skiprows=1); w=a[:,0]
    z=a[:,1::2]+1j*a[:,2::2];assert z.shape[1]==4 and np.isfinite(z).all()
    db=20*np.log10(abs(z));ang=np.unwrap(np.angle(z),axis=0)*180/np.pi
    def val(v,f):return float(np.interp(math.log(f),np.log(w),v))
    def bw(i):
        x=db[:,i]-db[0,i]+3.0102999566
        neg=np.flatnonzero(x<0)
        if not len(neg): return None
        k=neg[0];return float(math.exp(np.interp(0.,x[k-1:k+1][::-1],np.log(w[k-1:k+1])[::-1]))/1e6)
    row=dict(case=j,source_R_ohm=rs,Cswitch_pF=sw,Ron_ohm=ron,Cadc_pF=load,C112_pF=cf,R_factor=rpct,board_C_factor=spare,Vio=vc,op_sample_v=op[3],op_Iu22_mA=-op[4]*1e3,bw3_MHz=bw(3),peaking_db=np.max(db[:,3]-db[0,3]))
    for k,n in enumerate(['ADCI','SENSE','BUF','SAMPLE']):
        row[n+'_13p56_dB']=val(db[:,k],13.56e6);row[n+'_13p56_deg']=val(ang[:,k],13.56e6)
    for f in [125000,848000,27000000,40000000]: row['SAMPLE_'+str(f)+'Hz_dB']=val(db[:,3],f)
    if j in [0,1,2,3,4,5,6]:
        (result/f'ac{j}.cir').write_text(net)
        np.savetxt(result/f'ac{j}.csv',np.c_[w,db,ang],delimiter=',',header='f,ADCI_db,SENSE_db,BUF_db,SAMPLE_db,ADCI_deg,SENSE_deg,BUF_deg,SAMPLE_deg',comments='')
    return row
cases=[(50,17,1.8,3.5,68,1,1,3.3),(.01,17,1.8,3.5,68,1,1,3.3),(50,12,1.8,3.5,68,1,1,3.3),(50,.001,.001,3.5,68,1,1,3.3),(10,17,1.8,3.5,68,1,1,3.3),(100,17,1.8,3.5,68,1,1,3.3),(250,17,1.8,3.5,68,1,1,3.3)]
cases+=list(itertools.product([.01,10,50,100,250],[17],[1.8,4.9],[3.,4.],[64.6,71.4],[.99,1.01],[.7,1.3],[3.135,3.465]))
with (result/'analog.csv').open('w',newline='') as of:
 for j,case in enumerate(cases):
    row=solve(j,*case)
    if j==0: writer=csv.DictWriter(of,fieldnames=list(row));writer.writeheader()
    if j<7:print(j,row['bw3_MHz'],row['SAMPLE_13p56_dB'],row['SAMPLE_13p56_deg'],flush=True)
    writer.writerow(row)
    if j%20==0:of.flush()
print('complete',len(cases))

