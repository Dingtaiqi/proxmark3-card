"""Render Gerber data as a probe map with positions read directly from flying-probe records."""
from pathlib import Path
from collections import defaultdict
import zipfile,json,sys,math,csv,base64
import numpy as np, cv2
import shapely as sh
o=Path(__file__).resolve().parents[1]; ws=o.parents[1];a=o/'input'/'art'; a.mkdir(exist_ok=True)
sys.path.insert(0,str(ws/'reports/硬件改版/SI3-R9G-全面闭环'));sys.dont_write_bytecode=True
from verify_r9g import parse_gerber_shapes
p=ws/'交付/R9G-PROTO-Neon/R9G'
geo=o/'01-版图输入'
z=zipfile.ZipFile(geo/'islands.zip')
ger=zipfile.ZipFile(p/'gerber.zip')
fly=json.loads(ger.read('FlyingProbeTesting.json'))['pins']['rows']
drills=json.loads((geo/'线段与过孔.json').read_text(encoding='utf8'))['holes']
descriptions={
 'C42_1':'U6 入口侧的 VBUS。与 C42.2 成对，优先捕获最初几十微秒。','C123_1':'U9 输入侧。和 C42.1 比较，可分辨板上供电路径差异。','C124_1':'U9 输出侧。取 SYS_5V 的斜率和使能后压降。','R16_1':'U9 的实际使能信号。判断第二段上升是何时开始的。','TP1_1':'单独核对主控电源建立及断电。','TP11_1':'记录 FPGA 核心 1.0 V 的建立时间。','TP12_1':'背面 AUX 测点。测电源顺序很方便，负载端精度优先看 C18。','TP6_1':'在同一次冷启动中记录 IO_3V3，检查三路电源先后。','TP19_1':'CORE_PG 通过 R19 上拉到 1.0 V。按模拟电压观察。','C52_1':'稳压器端 AUX。与 C52.2 成对观察本地输出。','C18_1':'以 C18.2 为地，和 C52 同步比较。100 mA 直流模型中读数较 U5 低约 0.56 mV。','C16_1':'远端储能电容，可与 C18 比较。100 mA 直流模型中读数较 U5 高约 2.6 mV。','C125_1':'软启动斜率参考。探头电容会影响时序。','C111_1':'U22 旁的 IO_3V3。与 C111.2 就地量。','C128_1':'U32 旁的 AFE_5V。确认掉电方向。','R83_1':'U28 输出和 U32 使能。观测关断时刻。','R106_1':'隔离开关输出。与 R106.2 同时测，差压除以 1 kΩ。','R106_2':'U22 同相输入。差分探测，检查与 IO_3V3 的瞬态电位差。','TP14_1':'U32 之前的 ADC_IN。特别留意 AFE 先掉时 S 脚相对 VDD 的电压。','R80_1':'缓冲器输出端。比较 R80 前后相位和振铃。','C112_1':'ADC_SAMPLE，与 C112.2 成对。探头电容必须计入负载。','TP13_1':'记录模拟电源的建立和衰减。','C46_1':'U8 入口附近的 VBUS 电容，检查局部振铃。'}
descriptions.update({
'R76_1':'43 Ω 电阻的源端。与 R76.2 比较，先记录电平和上升时间。','R76_2':'时钟走线端，与 U4.2 对照。高速测量要记录探头输入电容。','U4_2':'ADC_CLOCK 接收端。观察过冲和二次过阈。使用低电容探头并防止邻脚短接。','R84_1':'47 Ω 返回电阻的源端。用作 ADC_RETURN 的边沿参考。','R84_2':'返回线的走线端。与 R76.2 同步测量，板上实测包含主动驱动和反射。','R100_2':'ADC_LOCAL_CLK 的走线端。不要在晶体负载端接测量线。','U2_24':'ADC 本地时钟接收端。结合 R100.2 核对振铃与门限。'})
groups=[
 ['USB 插入','以 C42.1 上升沿触发，保存一份微秒级放大波形和一份超过 100 ms 的长记录。','C42_1 C123_1 C124_1 R16_1 C46_1'],
 ['冷启动','四路同步看核心、辅助、IO 和 CORE_PG。AUX 计时按从地到标称电压的 90%。','TP11_1 TP12_1 TP6_1 TP19_1 TP1_1 TP13_1'],
 ['AUX 压降','正面两只电容分别跨自己的地端比较。先记录静态值，再记录负载跳变。','C52_1 C18_1 C16_1 C125_1'],
 ['IO 先掉','优先同时看 IO_3V3、OE 和 R106 两端。压差给出 R106 支路电流，包含充放电分量。','C111_1 R83_1 R106_1 R106_2 C128_1'],
 ['AFE 先掉','观察 U32 供电下降时模拟输入是否仍被驱动。前后两面分开定位。','C128_1 C111_1 R83_1 TP14_1 TP13_1'],
 ['时钟对照','比较走线两端的波形。报告中的 50 Ω 是模型端口，探测实板逻辑引脚时用低电容高阻探头。','R76_1 R76_2 U4_2 R84_1 R84_2 R100_2 U2_24'],
 ['模拟链','记录输入和 ADC 引脚之间的幅相。使用低电容探头，避免读数被额外负载改变。','TP14_1 R106_2 R80_1 C112_1']]
required={r for label,note,ks in groups for r in ks.split()}
ground_refs={'TP1_1':'TP5_1','TP11_1':'PAD16_PWR5','TP12_1':'PAD16_PWR5','TP13_1':'PAD16_PWR5','TP19_1':'PAD16_PWR5','TP6_1':'TP20_1','TP14_1':'TP15_1','R16_1':'R16_2','R83_1':'R83_2'}
ground_refs.update({'R76_1':'C70_2','R76_2':'C70_2','R84_1':'C113_2','R84_2':'C113_2','R100_2':'C40_2','U2_24':'C122_2','R80_1':'C111_2','U4_2':'U4_3'})
for k in required:
 if k.startswith('C'):ground_refs[k]=k.split('_')[0]+'_2'
pinmap={}; sides={}
S=30;H=54*S;W=round(85.6*S)
def rgb(cl):return tuple(bytes.fromhex(cl)[::-1])
for L,side,ext in [(0,'T','GTS'),(5,'B','GBS')]:
 bg=np.zeros((H,W,3),np.uint8);bg[:]=rgb('0b252b')
 def pix(points):
    ar=np.asarray(points).copy()
    if side=='B':ar[:,0]=85.6-ar[:,0]
    ar[:,1]=54-ar[:,1]
    return np.round(ar*S).astype(np.int32)
 def poly(g,col):
    if not g.geom_type=='Polygon':
        for part in sh.get_parts(g):
            if part.geom_type=='Polygon':poly(part,col)
        return
    cv2.fillPoly(bg,[pix(q.coords) for q in [g.exterior,*g.interiors]],rgb(col),lineType=cv2.LINE_8)
 for n,raw in json.loads(z.read(str(L)+'.json')):
    col='24565a' if n=='GND' else '316969' if n in ('LF_WIND','HF_WIND') else '37646b'
    if n in ('VBUS','SYS_5V','IO_3V3','AUX_1V8','AFE_5V','CORE_1V0','NRF_3V3'):col='39777b'
    poly(sh.from_wkb(raw),col)
 openings=parse_gerber_shapes(ger,ext);tree=sh.STRtree(openings)
 for g in openings:poly(g,'cfb77e')
 for x,y,d,slot,n,li in drills:
    xx=int(round(S*(85.6-x if side=='B' else x)));yy=int(round(S*(54-y)))
    if d>.4:cv2.circle(bg,(xx,yy),max(1,int(S*d/2)),rgb('081d22'),-1)
    elif d>=.18:cv2.circle(bg,(xx,yy),max(1,int(S*.045)),rgb('72918a'),-1)
 (a/('pcb'+side+'.png')).write_bytes(cv2.imencode('.png',bg,[cv2.IMWRITE_PNG_COMPRESSION,9])[1].tobytes())
 for v in fly:
    key=v[1];x=v[2]*.0254;y=v[3]*.0254
    if key not in required|set(ground_refs.values()) or v[4]!=side:continue
    if key in pinmap:continue
    openflag=len(tree.query(sh.Point(x,y),predicate='covered_by'))>0
    c=ground_refs.get(key,'');pinmap[key]=dict(id=key,label=key.replace('_1','') if key.startswith('TP') else key.replace('_','.'),net=v[6],x=round(x,4),y=round(y,4),side=side,gnd=c,aperture=bool(openflag),note=descriptions.get(key,'参考地'))
assert required.issubset(pinmap)
for k in ground_refs.values():assert pinmap[k]['net']=='GND',(k,pinmap[k])
info=dict(pins=pinmap,groups=[dict(title=t,note=n,ids=s.split()) for t,n,s in groups])
(a/'targets.json').write_text(json.dumps(info,ensure_ascii=False,indent=1),encoding='utf8')
with (o/'首板测点.csv').open('w',encoding='utf-8-sig',newline='') as f:
 w=csv.writer(f);w.writerow(['测试组','位号.脚','网络','面','原始X mm','原始Y mm','该面朝上时距左边 mm','距下边 mm','中心阻焊开窗','参考地（优先短接地弹簧）','说明'])
 for grp in info['groups']:
    for idx in grp['ids']:
        r=pinmap[idx];isT=r['side']=='T'
        w.writerow([grp['title'],r['label'],r['net'],'正面' if isT else '背面',r['x'],r['y'],r['x'] if isT else round(85.6-r['x'],4),r['y'],'是' if r['aperture'] else '需复核',pinmap[r['gnd']]['label'] if r['gnd'] else '使用低电容差分探头',r['note']])
print(len(pinmap),'unique pads incl. returns, verify mask:',[k for k,p in pinmap.items() if not p['aperture']]); print('image size',W,H)
