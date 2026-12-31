from pathlib import Path
from playwright.sync_api import sync_playwright
import json,csv,html,math,sys,os
o=Path(__file__).resolve().parents[1];r=o/'results'
def readcsv(x):return list(csv.DictReader(x.read_text(encoding='utf-8-sig').splitlines()))
def link(label,url):return f'<a href="{url}">{label}</a>'
def table(header,rows):
 return '<table><thead><tr>'+''.join('<th>'+s+'</th>'for s in header)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+str(t)+'</td>' for t in row)+'</tr>'for row in rows)+'</tbody></table>'
pages=[]
def sec(title,sub,text,refs):
 pages.append(f'<section><header><b>SI3　/　R9G v11</b><span>电源替代料复核　 ·　{len(pages)+1} / 4</span></header><h1>{title}</h1><p class="sub">{sub}</p>'+text+f'<footer>{refs}</footer></section>')
usb=json.loads((r/'usb_summary.json').read_text())
U={i['label']:i for i in usb['results']if i['group']=='PR'}
d=json.loads((o/'检查结果.json').read_text(encoding='utf-8'))
src='https://www.ti.com/lit/ds/symlink/'
a=readcsv(r/'inductor_nominal.csv')
def ind(case,ref,revision):return next(v for v in a if v['case']==case and v['ref']==ref and v['variant']==revision)
def row(name,key):
 t=U[key]
 return [name,f"{t['over']} / {t['n']}",f"{t['over_pct']:.2f}%",f"{t['change_pp']:+.2f}",f"{t['mean_delta_mV']:+.1f}",f"{t['max_V']:.3f}"]
def loss(v,k):return sum(float(x[k])for x in a if x['variant']==v and x['case']=='eq448')
sec('国产替代可继续核价，暂缓整批放行','对照 v11 工程 BOM 与晚成鸟核价表。两版均为 280 个位号，基准负载为整板 5 V 输入 448 mA。',f"""
<div class="warn"><b>采购判断</b>　保留 C42 的 16 V 耐压要求。L2、L3、L4 的典型铜损增加，L5 降低。国产电容的偏压及 ESR 数据不充分，暂缓作出“全批持平或更好”的承诺。</div>
<h2>决定是否放行的四项结果</h2>
{table(['对象','已得到的结果','如何处理'],[
 ['USB 插入','同参数复跑 455 / 1,224 组超过 5.8 V','不能因耐压提升就计入降峰收益'],
 ['四只电感','基准直流铜损合计 9.53 → 14.07 mW','增加 4.54 mW，复核尺寸与焊接'],
 ['AUX 启动','分布模型下，A 版约 0.864–1.336 ms','现有证据不要求改 C125'],
 ['AUX 跃变','B 版示例压降约 38.9–69.3 mV','优先确认 C16 和 C52 的有效容值']])}
<h2>比较对象与证据等级</h2>
<p><b>A 版</b> 取原生工程对应的 SMT-BOM.csv。<b>B 版</b> 取“正确BOM”工作表。两版标称电容量相同。电源与旁路清单共登记 {d['power_and_filter_positions']} 个换料位号，七条主供电网上的 83 颗直接并联电容中有 72 颗换料。C51、C57 都在 SYS_5V，分别邻近 U11、U13 输入，不能计入 AUX 和 AFE 输出。</p>
<p>对 4 个精确村田型号用官方 LTspice 动态模型做 25°C 小信号扫频。原版 C10 没有找到完全匹配的动态模型。未用近似后缀冒充原件。国产 MLCC 的参数只按有证据的额定值与明确假设分开处理。</p>
<p>稳压器部分以数据表和真实供电网络作条件分析。没有完整控制器闭环模型、实际分路负载或首板波形。这些结果不能替代制造评审及实测。</p>
<h2>计算和复核</h2>
<p>在 Z2260 重放两套 USB 模型和三条 220 ms 记录，结果与前次文件逐字节相同。新增 13,356 组 USB 输入、6,480 组电感、384 组 AUX 及 96 组电容组分析。另有 722 组 C16 与 C52 独立变化的补充计算。28 个以上的独立参数维度没有被转换为故障概率。</p>
<p><b>先问 C16 的数据。</b> 在 100 → 448 mA、5 µs 情景中，另一颗保持 A 参考，受测支路 ESR 固定 10 mΩ，有效容值保留比例从 35% 改为 85%。单变 C16 时压降为 62.0 → 40.7 mV，单变 C52 时为 49.4 → 43.8 mV。这里的优先级只针对这项压降。</p>
<h2>给晚成鸟的复核要求</h2>
<p>请按核价表原型号保留 C42 的 16 V X7R。请提供 C42、C46、C123、C51、C52 和 C16 在使用电压下的有效电容及 ESR 数据。电感按表中具体后缀保留，先复核 L2、L3、L4 在原焊盘上的焊接条件。缺数据的替换件请另列备选价，暂不授权代换或投产。</p>
<p class="meta">原始 BOM、核价表、PCB、坐标均未修改。未下单。具体假设、CSV 与可复算输入放在本目录。</p>
""".replace('28 个以上的独立参数维度没有被转换为故障概率。','所有比例仅描述有限的工况网格。'),f'输入校验　·　检查结果.json　｜　电源与滤波换料台账.csv　｜　原始记录 power_verified.zip')
sec('提高 C42 耐压不保证降低 VBUS 峰值','C42 从村田 GRM188R60J475KE19D 换为芯声 CGA0603X7R475K160JT。C46 和 C123 也从三星换为风华。三颗标称容量合计仍为 6.7 µF。',f"""
<h2>与原 1,224 组逐工况配对</h2>
{table(['独立假设','超过 5.8 V','比例','变化 / 百分点','均差 / mV','最高 / V'],[row(s,k) for s,k in [('同电气参数','B0'),('仅 C42 有效值 −25%','C42_m25'),('仅 C42 有效值 +25%','C42_p25'),('三颗同时 −25%','all_m25'),('三颗同时 +25%','all_p25'),('等效 ESR 12.5 mΩ','ESR_lo'),('等效 ESR 50 mΩ','ESR_hi')]])}
<p>均差为新场景峰值减原场景峰值的算术平均。先保留原工况的总有效容值，再按 4.7 / 6.7 的份额缩放 C42。原等效 ESR 为 25 mΩ。C42 有效值提高 25% 的情景中，32 组回到限内，另有 5 组从限内变为超限。敏感性倍率不代表产品公差或实际偏压曲线。</p>
<h2>用村田动态模型做第二次对照</h2>
<p>原 C42 在 5 V、100 kHz 的串联等效电容为 1.704 µF，ESR 为 12.29 mΩ。积分 0–5 V 的小信号容量得到约 2.587 µF 的充电等效值。该近似不能重建完整大信号过程。下表取原网格中 468 组无重复输入，另两颗各按 0.85 µF，三颗合并 ESR 固定 25 mΩ。</p>
{table(['分别替代 C42','超过 5.8 V','比例','变化 / 百分点','均差 / mV','最高 / V'],[row(s,k)for s,k in [('村田模型参考','QA_Ref'),('新件保留 40%','QB_40pct'),('新件保留 60%','QB_60pct'),('新件保留 80%','QB_80pct')]])}
<div class="warn"><b>实板优先项</b>　U6 的 VBUS 直接接在 U9 前面。保留 C42 的 16 V 耐压，仍需检查 U6 的 5.8 V 绝对额定。模型未包含真实 D1、主机保护和接触反弹。表中极端峰值不代表实板电压。</div>
""",link('Nordic · VBUS 绝对额定','https://docs.nordicsemi.com/r/bundle/ps_nrf52840/page/abs_max_ratings.html')+'　｜　'+link('村田 · LTspice 动态模型','https://www.murata.com/en-us/tool/library/ltspice')+'　｜　'+link('芯声 C42 · 规格书','https://datasheet.lcsc.com/datasheet/pdf/5f562e2bd417223f1a5dd101768d19c5.pdf?productCode=C22399629'))
def igrid(case):
 out=[]
 for k in ['L2','L3','L4','L5']:
    l=[ind(case,k,z)for z in 'AB']
    double=lambda col,f: ' → '.join(format(float(v[col]),f)for v in l)
    out.append([k,double('Iout_mA','.1f'),double('ripple_mApp','.1f'),double('Pdc_mW','.3f'),double('Pcu_rms_mW','.3f')])
 return table(['位号','支路输出 / mA','电感纹波 / mApp','直流铜损 / mW','含纹波铜损 / mW'],out)
sec('电感对比要保持相同负载口径','表内均为 A → B。DCR 采用 25°C 基准。L5 原厂参考温度为 20°C，按铜温度系数 0.00393/K 折算。其余采用厂家典型值。',f"""
{table(['电感','B 版型号','典型 DCR / mΩ','饱和参考 / A','温升参考 / A'],[['L2、L3','FTC303020D2R2MBCA','21.35 → 37','3.7 → 6.0','8.0 → 4.7'],['L4','FTC303020D1R5MBCA','14.4 → 19','4.6 → 7.0','9.1 → 6.3'],['L5','FTC201610SR47MBCA','26.51 → 22','4.8 → 6.3','3.6 → 5.5']])}
<h2>整板输入 448 mA，四路各分到 112 mA 输入</h2>
{igrid('eq448')}
<p>延用上次等分基准，另扫预留 20 mA、核心偏重和 IO 偏重三类分配。实际分路未知。电源线、地线与 U9 压降按 v11 直流矩阵计入。等分时合计直流铜损 {loss('A','Pdc_mW'):.3f} → {loss('B','Pdc_mW'):.3f} mW，含纹波铜损 {loss('A','Pcu_rms_mW'):.3f} → {loss('B','Pcu_rms_mW'):.3f} mW。</p>
<h2>单路输出 448 mA，单项施压</h2>
{igrid('load448')}
<p>每行单独给稳压器输入端 5 V，并令该路输出 448 mA。不能把四路结果相加理解成 448 mA 整机。直流铜损按平均电流平方乘 DCR，含纹波项按 RMS 电流平方乘 DCR，均不含磁芯损耗、绕组交流附加损耗和芯片自身功耗。</p>
<div class="note">U10 / U12 为 2.5 MHz，U11 为 2.25 MHz，轻载采用固定周期断续近似。U13 用 2.5 MHz 交替降压与升压的代理波形，扫不同开关占比。U13 限流设置和实际模式可能限制输出能力。不能从电感裕量推断整机可持续输出。</div>
<p class="meta">饱和参考按电感下降 30%，温升参考按 40 K。不同厂商定义和安装条件仍有差异。另扫 DCR 上限、±20% 电感、±10% 频率和 80°C 铜温。</p>
""",link('Coilcraft · XFL4020','https://www.coilcraft.com/en-us/products/power/high-voltage-inductors/xfl/xfl4020/')+'　｜　'+link('村田 DFE · p.1','https://www.farnell.com/datasheets/2339713.pdf')+'　｜　'+link('长江微电 · pp.18、26、31','https://atta.szlcsc.com/upload/public/pdf/source/20261209/64A3AC4ADE6D5C250E560FA5E275560D.pdf')+'　｜　'+link('TI U13 · pp.12–16',src+'tps63050.pdf'))
v=readcsv(r/'aux_grid.csv')
def auxrow(name,sc):
 c=[x for x in v if x['mode']=='charge'and x['scenario']==sc]
 a=next(x for x in v if x['mode']=='step'and x['scenario']==sc and x['css']=='nom' and x['temperature_C']=='25'and x['Ifinal_mA']=='448.0')
 return [name,f"{float(a['Ctotal_uF']):.1f}",'–'.join(f"{op([float(t['start_90_ms'])for t in c]):.3f}"for op in (min,max)),f"{float(a['drop_at_5us_mV']):.1f}",f"{float(a['V_at_10us']):.3f}"]
bank=readcsv(r/'banks.csv')
def brow(net):
 v=[next(a for a in bank if a['scenario']==s and a['rail']==net)for s in ['Aref','B0.35_10','B0.6_10','B0.85_10']]
 return [net,f"{float(v[0]['nom_uF']):g}"]+[f"{float(z['drop_at_5us_mV']):.2f}"for z in v]
sec('AUX 启动余量较大，负载跃变仍待确认','从 L5 输出到四个 FPGA 辅助供电焊球，使用铜层与地网的电阻矩阵。C125 两版均为 4.7 nF ±5%。这里只评估给定电压斜率及短时供流不足。',f"""
<h2>从 100 mA 跳至 448 mA 的单轨条件分析</h2>
{table(['场景','有效 µF','0–90% / ms','5 µs 压降 / mV','10 µs 电压 / V'],[auxrow(s,k) for k,s in [('nomA','两版标称值'),('Aref','A 参考'),('B0.35_10','B 保留 35%'),('B0.6_10','B 保留 60%'),('B0.85_10','B 保留 85%')]])}
<p>A 参考中 C16、C17 使用村田模型，原 C52 假设保留 60%。B 的比例施加于换料的大容量 MLCC。两版 C18、C19 均按 85% 假设，其余参数见 cap_used.csv。启动用充电等效值，阶跃用偏压工作点的等效值。表中非厂家模型的支路 ESR 取 10 mΩ。</p>
<p>阶跃前保持 100 mA，1 µs 内上升，假设控制器短时间仍供原电流。若持续到 10 µs，A 和 B 部分条件均可能低于 1.71 V。该时间是试算输入，未预测控制器实际响应。没有纳入开关纹波、封装电感及完整反馈环路。</p>
<h2>其他电源的电容组对照</h2>
{table(['网络','标称 µF','A 参考','B 35%','B 60%','B 85%'],[brow(k)for k in ['CORE_1V0','IO_3V3','AUX_1V8','SYS_5V','AFE_5V','NRF_3V3']])}
<p class="meta">表内结果为独立电容组遇 100 mA 变化后 5 µs 的电压变化量，单位 mV。1 µs 线性上升，忽略稳压器补偿和分布走线。A 参考也含未知件假设，不能用作原板实测值。</p>
<div class="warn"><b>给采购的条件</b>　优先取得 C42、C46 / C123 在 5 V，C16 / C52 在 1.8 V，C51 在 5 V 的偏压和阻抗数据。C52 若只剩 35%，单颗为 7.7 µF，低于 U11 的 8 µF 有效输出电容下限。其余电容贡献取决于走线和频率，不能只看全网标称和。</div>""",link('TI U11 · pp.5–7、13',src+'tps628511.pdf')+'　｜　'+link('TI U10 / U12 · pp.3、10、13',src+'tps62140.pdf')+'　｜　'+link('AMD · VCCAUX 直流范围','https://docs.amd.com/r/en-US/ds189-spartan-7-data-sheet/DC-Characteristics'))
ht='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>R9G v11 · 国产 BOM 电源对比</title><style>
@page{size:A4;margin:0}*{box-sizing:border-box}body{background:#eaf1f1;margin:0;color:#122f36;font:14px/1.58 "Microsoft YaHei","DengXian",sans-serif}section{background:white;width:210mm;height:297mm;padding:10.5mm 12mm 12mm;margin:16px auto;break-after:page;position:relative}header{font:14px Consolas,"Microsoft YaHei";border-bottom:1px solid #bdcccc;padding-bottom:12px;color:#0d7168;display:flex;justify-content:space-between}h1{font:bold 26px/1.35 "Microsoft YaHei";margin:19px 0 8px}h2{font-size:17px;margin:19px 0 9px;line-height:1.25;color:#00695e}p{margin:11px 0}b{font-weight:bold}.sub{color:#405c65;margin:7px 0 14px;font-size:14px}table{width:100%;border-collapse:collapse;font-size:12.6px;margin-top:9px;font-variant-numeric:tabular-nums}th,td{padding:6px 7px;text-align:left;border-bottom:1px solid #d9e4df}th{background:#153f46;color:white}tr:nth-child(2n+1) td{background:#eff6f4}td:first-child{font-weight:600}.warn,.note{padding:12px 14px;background:#fff1e6;color:#713913;border-left:3px solid #d9863e;margin:14px 0;line-height:1.6}.note{color:#175d58;background:#e7f3f0;border-color:#207b72}.meta,footer{font-size:12.4px;line-height:1.6;color:#48606b}footer{position:absolute;bottom:10mm;left:12mm;right:12mm;border-top:1px solid #bdcccc;padding-top:10px}a{color:#00655e}section:last-child{break-after:auto}section.tight{font-size:13.4px;line-height:1.48}section.tight h2{margin-top:15px}section.tight td,section.tight th{padding-block:4px}section.tight p{margin:9px 0}@media print{body{background:white;print-color-adjust:exact;-webkit-print-color-adjust:exact}section{margin:0}}@media screen and (max-width:800px){section{max-width:100%;height:auto;padding:20px;overflow:auto}footer{position:static;margin-top:20px}}
</style>''' + ''.join(pages)+'</html>'
with sync_playwright() as lib:
 b=lib.chromium.launch(channel='msedge',headless=True,args=['--no-first-run','--disable-background-networking'])
 p=b.new_page(viewport={'width':1100,'height':1230});p.emulate_media(media='print');p.set_content(ht)
 script="()=>Array.from(document.querySelectorAll('section'),e=>{let f=e.querySelector('footer');return Math.round(f.getBoundingClientRect().top-f.previousElementSibling.getBoundingClientRect().bottom)})"
 gap=p.evaluate(script)
 for j,n in enumerate(gap):
    if n<22:p.locator('section').nth(j).evaluate("el=>el.classList.add('tight')")
 gap=p.evaluate(script);print(gap);assert min(gap)>5
 (o/'电源对比.html').write_text(p.content(),encoding='utf8')
 p.pdf(path=str(o/'R9G-v11-电源替代复核.pdf'),print_background=True,prefer_css_page_size=True);b.close()
