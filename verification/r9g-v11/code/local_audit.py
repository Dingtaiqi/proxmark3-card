"""Final numeric assertions, probe-transfer check, and a reusable data index."""
from pathlib import Path
import numpy as np, math,csv,json,zipfile,hashlib,collections,sys
o=Path(__file__).resolve().parents[1]
i=o/'01-版图输入';q=o/'02-模拟链';p=o/'03-电源';rf=o/'04-三维与截面';d=o/'05-铜面压降';c=o/'06-限流寄生';h=o/'07-温升';k=o/'08-时钟耦合'
def table(f):return list(csv.DictReader(f.read_text(encoding='utf-8-sig').splitlines()))
def get(f):return json.loads(f.read_text(encoding='utf-8'))
def mark(f,x):f.write_text(json.dumps(x,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
def save(f,x):
 with f.open('w',newline='',encoding='utf-8-sig') as of:
    out=csv.DictWriter(of,fieldnames=x[0].keys());out.writeheader();out.writerows(x)
def fsum(t,key):return sum(float(x[key]) for x in t)
usb=table(p/'plug_grid.csv');reserv=table(p/'plug_reservoir.csv')
assert len(usb)==576 and len(reserv)==648
iso=table(q/'isolation.csv');hold=table(p/'drop_afe_first.csv')
assert len(iso)==194 and len(hold)==65
assert max(float(x['closed_form_err_V'])for x in usb)<.002
assert max(float(x['Q_error_uC'])for x in reserv)<.002
assert max(float(x['ng_compare_error_V'])for x in hold)<.00002
for name in ['host_fast','host_normal','host_slow']:
 a=np.loadtxt(p/(name+'.csv'),skiprows=1,delimiter=',')
 assert np.isfinite(a).all() and a[-1,0]>=.219999 and np.ptp(a[:,4])>.3 and a[0,0]<1e-8
for row in table(p/'host_grid.csv'):
 assert abs(float(row['Iefuse_inrush_mA'])-float(row['Iefuse_calc_mA']))<.002
ana=table(q/'analog.csv');assert len(ana)==327
for j in range(7):
 a=np.loadtxt(q/('ac'+str(j)+'.csv'),skiprows=1,delimiter=',')
 assert abs(np.interp(np.log(13.56e6),np.log(a[:,0]),a[:,4])-float(ana[j]['SAMPLE_13p56_dB']))<1.e-7
ac_group=[]
for r in (.01,10,50,100,250):
 a=[d for d in ana[7:] if float(d['source_R_ohm'])==r]
 ac_group.append(dict(Rs_ohm=r,number=len(a),low_db=min(float(v['SAMPLE_13p56_dB']) for v in a),high_db=max(float(v['SAMPLE_13p56_dB']) for v in a),bw_min_MHz=min(float(v['bw3_MHz']) for v in a),bw_max_MHz=max(float(v['bw3_MHz']) for v in a)))
save(q/'源阻抗分组.csv',ac_group)
cam=get(i/'铜面连通核对.json')
assert cam['named_nets']==202 and cam['via_count']==951 and cam['pad_keys']==1142 and not (cam['opens'] or cam['shorts'] or cam['missing'])
assert len(table(i/'参考铜面按网络.csv'))>=45
assert get(i/'核价BOM一致性.json')['refs']==280
tm=get(o/'input/art/targets.json');assert all(t['aperture'] for t in tm['pins'].values())
gs=get(d/'r2dc_GND_g25.json')
ps=get(d/'r2dc_AUX_1V8_dense.json');g=np.array(gs['transfer_mohm']);m=np.array(ps['transfer_mohm'])
def idx(sheet,s):
 return [row['destination'] for row in sheet['contacts']].index(s)
def pair(top,bottom):
 # A 1A test from U5 supply balls back to U11 ground, no input currents included.
 dt=m[idx(ps,top),0]-m[idx(ps,'R101_1'),0]; gnd=idx(gs,bottom)
 neg=(g[gnd,4]-g[gnd,1])-(g[5,4]-g[5,1])
 return float(dt+neg)
actual=pair('U5_*','U5_*')
points=[]
for s,t in [('U5_*','U5_*')]+[(f'C{j}_1',f'C{j}_2')for j in (52,16,17,18,19)]+[('TP12_1','PAD16_PWR5'),('PAD13_PWR2','PAD16_PWR5')]:
 v=pair(s,t)
 points.append(dict(positive=s,negative=t,drop_per_100mA_mV=.1*v,difference_vs_fpga_mV_per_100mA=.1*(actual-v)))
save(d/'AUX测点对照.csv',points)
assert min(points[1:],key=lambda v:abs(v['difference_vs_fpga_mV_per_100mA']))['positive']=='C18_1'
dc_cases=[]
for f in d.glob('r2dc_*.json'):
 t=get(f);M=np.array(t['transfer_mohm']);assert not t['disconnected'] and np.max(abs(M-M.T))<1.e-4
 assert all(cc['residual']<2e-6 and cc['I2R_error']<1e-5 for cc in t['contacts']);dc_cases.append(f.name)
assert len(dc_cases)==51
ilm=[]
for f in sorted(c.glob('ilm*.json')):
 ctl,y=get(f)
 assert abs(ctl['c_from_Q_pF']/(12*4.2*8.8541878128e-3)-1)<1e-8
 assert y['charge_balance']<1e-4 and y['residual']<1e-6 and abs(y['c_from_energy_pF']-y['c_from_Q_pF'])<1e-4
 ilm.append(dict(name=f.stem,**y))
save(c/'电容收敛.csv',ilm)
assert len(ilm)==13
therms=[]
for f in sorted(h.glob('thermal_*.json')):
 t=get(f)
 for n,v in t['unit_sources'].items():
    assert v['energy_err']<1e-4 and v['residual']<1e-5
    if t['htop']==t['hbottom']:
        assert abs(t['area_one_side_m2']*t['htop']*(v['top_mean']+v['bottom_mean'])-1)<1.e-4
 therms.append(dict(name=f.stem,pitch_mm=t['pitch_mm'],htop=t['htop'],hbottom=t['hbottom'],kfr=t['kfr'],plate_mm=t['barrel_mm'],grid=t['grid_points'],**t['scenario_2p24_W_all_local']))
save(h/'热模型敏感性.csv',therms);assert len(therms)==9
qrf=table(rf/'局部全波汇总.csv');valid={v['case'] for v in qrf if v['threshold_met']=='True'}
assert set('pconA30 pconB30 pdev30 pf9open25 pf9cap25'.split())<=valid
assert max(float(v['max_power_ratio'])for v in qrf if v['case'] in valid)<1.01
ck=table(k/'时域交叉复核.csv')
for v in ck:
 assert math.isfinite(float(v['next_raw_pct']))
 assert float(v['max_p_0_to_3GHz'])<1.15 and float(v['baseline_pct'])<2.0, v
clks=[]
for name in sorted({row['tag']for row in ck}):
 rows=[v for v in ck if v['tag']==name and v['rise_ns']=='1.0']
 assert len(rows) in (1,3)
 full=rows[0]
 clks.append(dict(case=name,drive=full['drive_port'],dx_um=full['dx_um'],raw_1ns_NEXT=float(full['next_raw_pct']),taper1=float(rows[1]['next_raw_pct']) if len(rows)>1 else '',taper2=float(rows[2]['next_raw_pct']) if len(rows)>1 else '',raw_1ns_FEXT=float(full['fext_raw_pct']),threshold=full['threshold_met'],energy_dB=float(full['last_energy_db'])))
save(k/'时钟算例总表.csv',clks)
assert max(float(v['raw_max_complex_diff']) for v in table(k/'频域重算误差.csv'))<1.e-6
stats=dict(USB_simple_count=len(usb),USB_reservoir_count=len(reserv),usb_simple_over_5p8=int(fsum(usb,'over_U6_abs_5p8')),usb_reservoir_over_5p8=int(fsum(reserv,'over_5V8')),DC_model_count=len(dc_cases),thermal_cases=len(therms),ILM_cases=len(ilm),FDTD_passed_coupons=sorted(valid),FDTD_clock_case_count=len(clks),FDTD_clock_converged=sum(r['threshold']=='True'for r in clks),AFE_AC_cases=len(ana),IO_decay_cases=len(iso),AFE_decay_cases=len(hold),probe_centres=len(tm['pins']))
mark(o/'校验统计.json',stats)
print('AUDIT',stats);print('probes',[(v['positive'],round(v['drop_per_100mA_mV'],3))for v in points])
