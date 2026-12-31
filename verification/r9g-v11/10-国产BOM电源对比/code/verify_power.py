from pathlib import Path
import json,csv,re,io,hashlib,zipfile,math,collections
import openpyxl,numpy as np
o=Path(__file__).resolve().parents[1];r=o/'results';out=o.parent;ws=out.parents[1]
def load(f):return json.loads(f.read_text(encoding='utf-8'))
def table(f):return list(csv.DictReader(f.read_text(encoding='utf-8-sig').splitlines()))
def save(f,rows):
    with f.open('w',newline='',encoding='utf-8-sig')as h:
        w=csv.DictWriter(h,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
dg=load(o/'input/input_digests.json')
pcb=ws/'交付/R9G-PROTO-Neon/R9G'
q=ws/'outputs/r9g-v11-smt-20261214/晚成鸟-1215-按参数复核/R9G-v11-正确BOM-直接按此重新核价.xlsx'
assert all(sha(pcb/n)==h for n,h in dg['design'].items()) and sha(q)==dg['quote']
assert all((r/('base_'+k)).read_bytes()==(out/'03-电源'/k).read_bytes() for k in ['plug_grid.csv','plug_reservoir.csv','host_grid.csv'])
with zipfile.ZipFile(o/'power_verified.zip')as z:
 assert z.testzip()is None
 for k in z.namelist():
    if k.startswith(('input/','code/','results/')):assert z.read(k)==(o/k).read_bytes(),k
old=table(r/'base_plug_grid.csv')+table(r/'base_plug_reservoir.csv')
new=table(r/'usb_cases.csv')
assert len(old)==1224 and len(new)==13356
A={(('P',i+1)if i<576 else ('R',i-575)):x for i,x in enumerate(old)}
dgset=collections.defaultdict(dict)
for y in new:
    key=(y['group'],int(y['index']));d=dgset[y['scenario']]
    assert key not in d
    peak=float(y['peak_V']); assert math.isfinite(peak)
    d[key]=peak
    assert abs(peak-float(A[key]['peak_V'])-float(y['delta_to_old_V']))<2e-10
assert len(dgset)==14 and len(dgset['B0'])==1224
assert max(abs(v-float(A[k]['peak_V']))for k,v in dgset['B0'].items())<1e-9
s=load(r/'usb_summary.json')
for l in s['results']:
 g=dgset[l['label']];Y={k:v for k,v in g.items()if k[0] in l['group']}
 assert len(Y)==l['n'] and sum(t>5.8 for t in Y.values())==l['over']
 X=dgset['QA_Ref']if l['label'].startswith('Q')else dgset['B0']
 assert abs(sum(Y[k]-X[k]for k in Y)*1e3/len(Y)-l['mean_delta_mV'])<1e-6
assert sum(y>5.8 for y in dgset['B0'].values())==455
il=table(r/'inductor_grid.csv');assert len(il)==6480
for a in il:
 assert abs(float(a['Pdc_mW'])-float(a['Icoil_mean_mA'])**2*float(a['dcr_mohm'])*1e-6)<1e-7
 assert abs(float(a['balance_resid_mW']))<.05 and float(a['analytic_pp_error_A'])<.003
def mainpick(x):return x['T_C']=='25' and x['connector_or_pin_V']=='5.0' and x['dcr_kind']=='typ' and float(x['L_uH'])==dict(L2=2.2,L3=2.2,L4=1.5,L5=.47)[x['ref']] and float(x['f_MHz'])==(2.25 if x['ref']=='L5'else 2.5)and float(x['mixed_alpha'])in (0,.1)
main=[x for x in il if mainpick(x)];assert len(main)==40
save(r/'inductor_nominal.csv',main)
for v in ['A','B']:
 for k in ['eq448','coreheavy','ioheavy','mcu20']:
    assert abs(sum(float(x['Iin_mA']) for x in main if x['case']==k and x['variant']==v)+(0 if k=='eq448' else 20)-448)<.001
b=table(r/'banks.csv');aux=table(r/'aux_grid.csv')
assert len(b)==96 and len(aux)==384 and len(table(r/'cap_used.csv'))==2560
for family,fields in [(b,('rail','mode')),(aux,('mode','css','temperature_C','Ifinal_mA'))]:
 g=collections.defaultdict(dict)
 for x in family:g[tuple(x[i]for i in fields)][x['scenario']]=x
 for k,y in g.items():
    assert len(y)==16
    for n,m in [('nomA','nomB'),('Aref','Bfit')]:
        for field in y[n]:
            if field in ('scenario','vendor_count'):continue
            assert y[n][field]==y[m][field],(k,n,field)
qrows=list(openpyxl.load_workbook(q,read_only=True,data_only=True).active.values)[1:]
quoted={n:row for row in qrows for n in row[1].split(',')}
source={n:row for row in table(pcb/'SMT-BOM.csv') for n in row['Designator'].split(',')}
rails=load(o/'input/rails.json');railref={n:k for k,v in rails.items() for n in v}
nets={d['props']['Designator']:sorted({i['net'] for i in d['pinInfoMap'].values()}-{'GND'}) for d in load(pcb/'schematic-netlist.json')['components'].values()}
parts={v['ref'] for v in load(o/'input/power_parts.json') if v['changed']}
parts|={'C32','C73','C122'}
extra={'C32':'DEC1 去耦','C73':'偏置滤波','C122':'ADC 电源旁路','C34':'内部去耦','C35':'内部去耦','C60':'反馈滤波','C96':'电荷泵旁路','C97':'电荷泵旁路','C103':'基准滤波','C104':'基准滤波','C112':'输入滤波'}
for x in parts:
 assert source[x]['Manufacturer Part']!=quoted[x][2]
rows=[]
for n in sorted(parts,key=lambda s:(s[0],int(s[1:]))):
 v=source[n];m=quoted[n]
 src=v['Manufacturer Part'];model=src in ['GRM188R60J475KE19D','GRM21BR60J476ME11L','GRM155R71H104KE14D','GRM188R71A225KE15D']
 if n in railref:scope='USB 入口情景'if railref[n]=='VBUS'else '电容组敏感性'
 elif n.startswith('L'):scope='绕组逐周期与额定值核对'
 elif n.startswith('R'):scope='阻值与容差核对'
 elif n in ['C48','C99','C100','C125','C55']:scope='定时元件标称值核对'
 else:scope=extra.get(n,'旁路滤波')+'，仅核对标称值'
 rows.append(dict(位号=n,电源或功能=' / '.join(nets[n])if n[0]=='C'else('功率电感'if n[0]=='L'else'分压或上拉'),原型号=src,核价料号=m[2],立创编号=m[3],原值=v['Value'],核价表描述=m[7],核价工作表行=m[0]+1,本轮覆盖=scope,原件模型=('村田 25°C 小信号' if model else '同系列料号手册' if n.startswith('L') else '未获得精确偏压模型'if n.startswith('C') else '静态'),新件模型=('DCR 与电流额定' if n.startswith('L') else '无独立偏压及 ESR 曲线'if n.startswith('C')else '静态')))
save(o/'电源与滤波换料台账.csv',rows)
separate=table(r/'aux_independent.csv');assert len(separate)==722
for current in [300.,448.]:
 subset=[v for v in separate if float(v['Ifinal_mA'])==current]
 assert len(subset)==361
 ref=next(k for k in subset if float(k['f16'])==float(k['f52'])==0.)
 ref2=next(k for k in aux if float(k['Ifinal_mA'])==current and k['mode']=='step' and k['css']=='nom'and k['temperature_C']=='25'and k['scenario']=='Aref')
 assert abs(float(ref['drop_at_5us_mV'])-float(ref2['drop_at_5us_mV']))<1.e-6
 assert len(set((v['f16'],v['R16_mohm'],v['f52'],v['R52_mohm'])for v in subset))==361
assert sha(r/'aux_independent.csv')=='51ce0f6fda1a0ec02ae9b25ae47c51191f7eb3e3334b2df3bc3dbfd76417aa41'
details={'aux_independent':len(separate),'rail_caps':len(railref),'rail_cap_changes':sum(x in parts for x in railref),'power_and_filter_positions':len(rows),'old_peak_over':455,'paired_equal_delta':0,'usb_runs':len(new),'inductor_runs':len(il),'aux_tests':len(aux),'cap_bank_tests':len(b),'peak_ripple_diff_A':max(float(x['analytic_pp_error_A'])for x in il),'power_balance_mW':max(abs(float(x['balance_resid_mW']))for x in il),'baseline_exact':True,'source_sha256':dg}
(o/'检查结果.json').write_text(json.dumps(details,ensure_ascii=False,indent=2),encoding='utf8')
print(str(details)[:315]);print('max ESR/tol model',max(abs(float(t['static_residual_uV']))for t in aux))
print('C42 thresholds',s['charge_C42_100kHz_uF'])
