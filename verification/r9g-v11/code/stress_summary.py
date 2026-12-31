"""Run locally after receiving rail and SPICE data. Uses existing delivered and quote BOM without editing either."""
import csv,json,math,hashlib,itertools,collections,re,sys
from pathlib import Path
import numpy as np
import openpyxl
o=Path(__file__).resolve().parents[1];ws=o.parents[1]
pd=o/'03-电源'; dd=o/'05-铜面压降'; geo=o/'01-版图输入'
def table(p,records):
    with p.open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,fieldnames=list(records[0])); w.writeheader();w.writerows(records)
def save(p,d):p.write_text(json.dumps(d,indent=2,ensure_ascii=False,allow_nan=False),encoding='utf-8')
def load(p):return json.loads(p.read_text(encoding='utf8'))
def sig(p):return hashlib.sha256(p.read_bytes()).hexdigest()
q=next((ws/'outputs'/'r9g-v11-smt-20261214').rglob('*正确BOM*核价.xlsx'))
sheet=openpyxl.load_workbook(q,read_only=True,data_only=True).active
lines=list(sheet.values)
pn={}; supply=[]
for row in lines[1:]:
    refs=str(row[1]).split(',')
    assert int(row[5])==len(refs)
    for ref in refs:
        assert ref not in pn
        pn[ref]=row
        if '客供' in row[6]:supply.append(ref)
cplfile=ws/'交付/R9G-PROTO-Neon/R9G/SMT-CPL.csv'
cp={r['Designator']:r for r in csv.DictReader(cplfile.read_text(encoding='utf-8-sig').splitlines())}
assert len(pn)==280 and set(pn)==set(cp)
assert set(supply)==set("U2 U5 U6 U12 U14 U16 U19 U22 U29".split())
changes=[];diffs=[]
def value_uF(s):
 m=re.search(r'(\d+(?:\.\d+)?)\s*([mnuµμp])F',s)
 assert m,s
 return float(m[1])*{'p':1e-6,'n':1e-3,'m':1e3,'u':1,'µ':1,'μ':1}[m[2]]
for k,part in pn.items():
    if k.startswith('C'):
        a=value_uF(cp[k]['Value']);b=value_uF(part[7])
        if not np.isclose(a,b,atol=1e-15):diffs.append((k,a,b))
    if k in 'C42 C46 C123 C125 C52 C16 C17 C18 C19 C112 C48 C43 C44 L2 L3 L4 L5 R106 R107 R80 R101 R102 R81 R82 U9 U11 U21 U22 U32'.split():
        changes.append(dict(ref=k,original=cp[k]['Device'],original_value=cp[k]['Value'],quote=part[2],C_code=part[3],description=part[7],supplier=part[6]))
table(geo/'仿真相关物料.csv',changes)
save(geo/'核价BOM一致性.json',dict(file=q.name,sha256=sig(q),rows=len(lines)-1,refs=len(pn),customer=supply,cap_count=sum(k.startswith('C') for k in pn),cap_value_changes_uF=diffs))
print('quote',len(lines)-1,len(pn),len(supply),'cap changes:',diffs,flush=True)
inputs=load(geo/'输入核对.json')
assert all(sig(cplfile.parent/key)==h for key,h in inputs['sha256'].items())
outdc=[]
def z(net,tag):
 q=load(dd/f'r2dc_{net}_{tag}.json')
 assert q['terminal_version']==2
 mat=np.asarray(q['transfer_mohm'])
 assert np.max(np.abs(mat-mat.T))<1.e-4
 return mat
for f in sorted(dd.glob('r2dc*.json')):
 d=load(f);assert d['terminal_version']==2
 for c in d['contacts']:
    outdc.append(dict(net=d['net'],case=f.stem.split('_')[-1],pitch_um=d['pitch_mm']*1000,wall_um=d['barrel_plating_mm']*1000,disconnected=d['disconnected'],**c))
table(dd/'所有端点电阻.csv',outdc)
# Return-network impedance of a 1A test current flowing from U5 to U11,
# relative to the bottom terminal of the feedback divider R102. Other ground currents are zero.
aux_cases=[]
for tag in ['mid','shifted','contact','b15','b25','fine','dense']:
    qp=z('AUX_1V8',tag); qg=z('GND','g25')
    rpos=qp[0,0]-qp[1,0];rneg=(qg[4,4]-qg[4,1])-(qg[5,4]-qg[5,1])
    aux_cases.append(dict(tag=tag,supply_mohm=rpos,return_vs_R102_mohm=rneg,loop_mohm=rpos+rneg))
table(dd/'AUX静态反馈误差.csv',aux_cases)
r_fb=aux_cases[-1]['loop_mohm']
# 448mA trials, all input via U9; ignore U8 / nRF stand-by current, external supply path and load-line conversion.
# Matrix includes coincident rail currents, respects KCL, assumes return current only from the listed converter pads.
G=z("GND","g25")[:4,:4];P=z("SYS_5V","dense");Rp=z("VBUS","dense")[0,0]
flows=[]
for name,split in [('equal',[.25]*4),('U10_only',[1,0,0,0]),('U11_only',[0,1,0,0]),('U12_only',[0,0,1,0]),('U13_only',[0,0,0,1])]:
 for ia,temp,ron in itertools.product([.1,.448],[20,60],[28.2,45.]):
    i=ia*np.array(split)
    alpha=1+.00393*(temp-20)
    drop=(P+G)@i*alpha+ia*(Rp*alpha+ron)
    for index in np.flatnonzero(i):
        flows.append(dict(test=name,total_A=ia,receiver=['U10','U11','U12','U13'][index],temperature_C=temp,assumed_switch_mohm=ron,Vbus_drop_mV=Rp*ia*alpha,switch_mV=ron*ia,system_conductor_mV=(P@i)[index]*alpha,return_mV=(G@i)[index]*alpha,total_mV=drop[index],drop_power_all_mW=drop@i))
table(dd/'输入压降分配场景.csv',flows)
# Ideal slope from t=C*V/I with data-sheet charging currents and 5% capacitors.
ramps=[]
for rail,reg,ref,vset,vref,ilim in [('CORE_1V0','U10','C99',.8*(1+976/3900),1.25,[2.3,2.5,2.7]),('AUX_1V8','U11','C125',.6*(1+100e3/49.9e3),.6,[2.,2.5,2.8]),('IO_3V3','U12','C100',3.3,1.25,[2.3,2.5,2.7])]:
    assert value_uF(pn[ref][7])==.0047 or abs(value_uF(pn[ref][7])-.0047)<1e-10
    for key,css,curr in [('fast',4.7*.95,ilim[2]),('nominal',4.7,ilim[1]),('slow',4.7*1.05,ilim[0])]:
        full=css*vref/curr
        load=inputs['cap_totals_uF'][rail]
        ramps.append(dict(rail=rail,regulator=reg,cap=ref,scenario=key,Css_nF=css,charge_uA=curr,final_V=vset,total_nominal_C_uF=load,ideal_0_to_100_ms=full,ideal_0_to_90_ms=.9*full,nominal_C_current_mA=load*vset/full))
table(pd/'电源软启动.csv',ramps)
# Treat input leakage with both signs and add it separately as a sensitivity guard band.
vnom=.6*(1+100/49.9)
vlow=.6*.99*(1+99/(49.9*1.001))-70e-9*99000
vhi=.6*1.02*(1+101/(49.9*.999))+70e-9*101000
bounds=[]
for tc,ia in itertools.product([20,60,80],[0,.04,.1,.2,.3,.4,.448,.5,.6,.8,1.]):
 r=r_fb*(1+.00393*(tc-20))
 bounds.append(dict(cu_C=tc,aux_load_mA=ia*1000,loop_mohm=r,margin_to_1p71_mV=(vlow-1.71)*1000-ia*r,fpga_low_V=vlow-ia*r/1e3,fpga_nom_V=vnom-ia*r/1e3,fpga_hi_V=vhi-ia*r/1e3,sensitivity_critical_mA=1.0e6*(vlow-1.71)/r))
table(pd/'AUX负载敏感性.csv',bounds)
sumdata=dict(R_AUX_mohm=r_fb,V_AUX=[vlow,vnom,vhi],taux_90=[x['ideal_0_to_90_ms'] for x in ramps if x['rail']=='AUX_1V8'],dc_test=[x for x in flows if x['total_A']==.448 and x['temperature_C']==20 and x['assumed_switch_mohm']==28.2],R_U9_A=3334/5100,slew_U9_V_ms=2000/4700,charge_U9_ms=5*4700/2000,ilim_only_Rtol_A=[3334/(5100*1.01),3334/(5100*.99)],u21_threshold_V=1.242*(1+13.7/10),u27_threshold_V=2.5*(1+10/11.3),assumed_dc_thermal_W=.448*5.0)
save(pd/'电源计算摘要.json',sumdata)
print('AUX feedback',r_fb,'min,nom,max',vlow,vnom,vhi,'crit mA',bounds[0]['sensitivity_critical_mA'])
print('drop mV',[(x['test'],x['receiver'],round(x['total_mV'],2)) for x in sumdata['dc_test']])
print('dc validation',len(outdc),'max residual',max(r['residual'] for r in outdc),'excluded discrete nodes',max(r['disconnected'] for r in outdc))

