from report_kit import *
def rest():
 page(5,'模拟前端    /    小信号交流','测到 ADC 引脚，前级源阻抗是关键变量','用本地 TI OPA354 宏模型和 ngspice 36 复算 U32、R106、U22、R80、C112 至 U2.6。器件在正常供电下工作，结果为小信号传递函数。')
 metrics(145,[('−0.51 dB','50 Ω 源，13.56 MHz 幅值',False),('−41.0°','同一条件下的相位',False),('37.1 MHz','同一条件下的 −3 dB 带宽',False)])
 subhead(232,'源阻抗越大，输入端寄生的影响越明显','横轴为对数刻度')
 aa=read(Q/'ac0.csv');bb=read(Q/'ac5.csv');cc=read(Q/'ac6.csv')
 chart(252,170,[('50 Ω',aa[0]/1e6,aa[4],green),('100 Ω',bb[0]/1e6,bb[4],blue),('250 Ω',cc[0]/1e6,cc[4],orange)],[.1,.5,1,5,10,20,40,80],[-12,-9,-6,-3,0,1],'频率 / MHz','幅值 / dB',[(-3,'−3 dB')],True)
 subhead(451,'13.56 MHz 下的参数扫描','每行 64 个组合，另有 7 个独立对照')
 gr=csvrows(Q/'源阻抗分组.csv')
 table(466,[92,111,112,111,105],['源阻抗','幅值低端 / dB','幅值高端 / dB','带宽低端 / MHz','带宽高端 / MHz'],[[f"{float(r['Rs_ohm']):g} Ω",f"{float(r['low_db']):.3f}",f"{float(r['high_db']):.3f}",f"{float(r['bw_min_MHz']):.2f}",f"{float(r['bw_max_MHz']):.2f}"] for r in gr],h=21,size=9.0,em=3)
 wrap(x0,615,'TMUX1101 在 5 V 下的导通电容典型值为 17 pF。固定 50 Ω 源，12 pF 和 17 pF 分别得到 −0.493 与 −0.506 dB，差约 0.013 dB。手册未承诺 17 pF 是上限。',sz=9.5,leading=14.6,limit=3)
 call(667,'本轮无法验证 ADC 的实际采样保真度','R80 为 68 Ω，C112 为 68 pF。U2 输入按 3 pF 和 4 pF 静态负载分别求解，未模拟开关采样回冲、满量程失真及实际前级。实测时同步记录 TP14、R80.1 与 C112.1，标注探头电容和源阻抗。',h=78)
 source(775,[('TI TMUX1101 · pp.5–6',ti('tmux1101')),('TI OPA354 · pp.5、18–19',ti('opa354')),('TI ADC08100 · p.17',ti('adc08100'))])
 end()
 page(6,'数字信号    /    回流与串扰','时钟回流要看铜面属于哪个网络','下图来自六层 Gerber。虚线之间截取约 6.36 mm 铜形，在连续参考面与 L5 实际地铜开口两种条件下比较。截面两端使用 50 Ω 端口。')
 y=143
 imagefile(x0,y,span,span*655/1629,A/'clock.png')
 for x,l,cc in [(x0,'ADC_CLOCK','#ff8757'),(x0+118,'ADC_RETURN','#EDB923'),(x0+237,'L5 地铜','#2a6263'),(x0+324,'其他铜','#a8bfc0'),(x0+410,'无铜','#dfe8e7')]:
    box(x,364,10,8,cc,1);txt(x+15,372,l,8.2,'R',sub)
 subhead(404,'1 ns 边沿下的近端串扰','归一到 1 V 入射阶跃，局部对比')
 cs={r['case']:r for r in csvrows(K/'时钟算例总表.csv')}
 pairs=[('40 µm，左端激励','ckPlane40','ckCut40'),('25 µm，左端激励','ckPlane25','ckCut25'),('40 µm，实际方向','ckRplane40','ckRcut40'),('25 µm，实际方向','ckRplane25','ckRcut25'),('40 µm，调制脉冲','ckBandPlane40','ckBandCut40'),('25 µm，调制脉冲','ckBandPlane25','ckBandCut25'),('40 µm，扩大窗口','ckBandLargePlane','ckBandLargeCut')]
 rr=[]
 for label,k,q in pairs:
    if k not in cs or q not in cs:continue
    left,right=cs[k],cs[q]
    rr.append([label,'%.3f%%'%float(left['raw_1ns_NEXT']),'%.3f%%'%float(right['raw_1ns_NEXT']),'%.1f mV'%(float(right['raw_1ns_NEXT'])*10),'均达标' if left['threshold']=='True' and right['threshold']=='True' else '仅作对照'])
 table(419,[135,83,90,100,101],['算例','连续地','地铜开口','开口侧幅度','−60 dB 条件'],rr,h=18.6,size=8.7)
 wrap(x0,585,'从 R76 向 U4 传播为图中右至左。前四行为宽带激励，其余为同向调制脉冲。每对算例中只更换 L5 地铜。L4 简化为连续参考，外侧设人工地框。图中浅色非地铜未参与计算。',sz=9.5,leading=14.7,limit=3)
 wrap(x0,637,'原始投影中，ADC_CLOCK 最近邻层有铜约 90.45%，其中地铜只占走线长度的 78.80%。ADC_RETURN 和 ADC_LOCAL_CLK 的地铜投影分别约 66.71%、35.41%。投影不能直接当作回流质量或误码率。',sz=9.5,leading=14.7,limit=3)
 call(686,'扩大窗口后，开口模型从约 1.20% 变为 1.34%','数值随边界变化，不能用作全板上限。宽带算例有残余振荡。先测 R76、R84 与 U4.2 的边沿和二次过阈。若实测异常，再评估 L5 开口附近的回流连续性。',h=66,alert=True)
 source(775,[('openEMS · 网格与端口对齐','https://docs.openems.de/en/stable/concepts/mesh.html'),('本地数据　08-时钟耦合 / 时域交叉复核.csv',None)])
 end()
 page(7,'电磁仿真    /    模型边界','局部全波结果和限流脚寄生','外层线宽 0.15 mm、主并行段边距 0.16 mm，按 3313 介质厚 0.0994 mm 建模。USB 的连接器与主控两段分开算。两端口之间不含真实 D1、连接器模型与线缆。')
 subhead(157,'局部全波结果','下列细网格算例均达到 −60 dB 能量条件')
 rfrows=csvrows(R/'局部全波汇总.csv')
 cases=[('U6 至 D1','pdev30',500),('D1 至 J1，A6 / A7','pconA30',500),('D1 至 J1，B6 / B7','pconB30',500),('U6 至 L1 焊盘，无 C43','pf9open25',2440),('同段加入 C43 = 0.8 pF','pf9cap25',2440)]
 dd=[]
 for name,id,mhz in cases:
    r=next(v for v in rfrows if v['case']==id and float(v['freq_MHz'])==mhz)
    assert r['threshold_met']=='True'
    dd.append([name,str(mhz),f"{float(r['s11_db']):.2f}",f"{float(r['s21_db']):.3f}",f"{float(r['delay_ps']):.2f}"])
 table(174,[177,79,85,84,85],['局部结构','MHz','S11 / dB','S21 / dB','群延时 / ps'],dd,h=23,size=9.0)
 wrap(x0,335,'USB 是 90 Ω 差分参考，500 MHz 用于观察高频分量。2.44 GHz 用 50 Ω 单端参考，终点止于 L1 一侧焊盘，不含 L1、C44、AE1 和整机环境。C43 对照只反映该端口假设，不能据此删料或判断天线效率。',sz=9.5,leading=15,limit=3)
 wrap(x0,386,'实际 L2 地铜覆盖了四段 USB 中心线和 BLE_ANT 中心线。全波模型使用理想连续地及无损介质，BLE_ANT 含焊盘的实际地铜面积覆盖约 91.85%。相邻铜、铜损和阻焊差异仍会影响结果。',sz=9.5,leading=15,limit=3)
 subhead(445,'差分阻抗的几何敏感性','二维静电求解，矩形铜截面')
 metrics(460,[('91.84 Ω','USB 主段，Dk = 4.2',False),('52.21 Ω','0.15 mm 单端截面',False),('约 80 至 103 Ω','人为组合偏差，非工厂公差',True)])
 wrap(x0,544,'按 35 µm 铜厚、10 µm 阻焊和理想参考面计算。组合偏差示例同时改变线宽 ±15 µm、介质厚 90 至 110 µm 及 Dk 4.05 至 4.55。单根 0.094 mm 的 USB_DM_J 分支不能套用等宽差分对结果。',sz=9.5,leading=15,limit=3)
 subhead(605,'U9.9 至 R107.1 的三维静电提取','约 2,100 万个节点')
 wrap(x0,627,'保留实际焊盘、两只过孔和内层走线。假定邻近铜全为交流地，14 µm 网格约 1.036 pF。16 µm 网格平移半格后约 1.045 pF。20 µm 下改变介电常数得到约 0.987 至 1.102 pF。',sz=9.5,leading=15,limit=3)
 call(678,'板级寄生较低，仍应验证实际限流点','TI 建议 ILM 总寄生低于 50 pF。这里未计入封装、元件本体和探头。R107 为 5.1 kΩ，按 3334 / R 估算限流约 0.654 A，未计入芯片本身的离散。',h=68)
 source(774,[('TI TPS25947 · pp.32、35、63',ti('tps25947')),('openEMS · 仿真网格','https://docs.openems.de/en/stable/concepts/mesh.html'),('叠层依据为用户提供的 JLC06161H-3313 截图',None)])
 end()
 page(8,'热设计    /    稳态敏感性','同样的总功率，热源分布决定热点','取 5 V、448 mA，假设 2.24 W 全部变成板内热量，双面等效换热系数均为 10 W/(m²·K)。图中为板面相对环境的温升。器件结温和可触表面温度仍须实测。')
 width=(span-14)/2
 for j,(tag,name,val) in enumerate([('uniform','全板顶面均匀分布','+24.9°C'),('half_U5','50% 在 U5 区域，其余均匀','+57.3°C')]):
    xx=x0+(width+14)*j
    imagefile(xx,151,width,width*54/85.6,A/(tag+'.png'))
    txt(xx,330,name,9.3,'B',ink,width=width-55);txt(xx+width,330,val,10.3,'B',orange if j else green,'right')
 imagefile(x0,350,span,7,A/'scale.png')
 for j in [8,20,30,40,50,60]:txt(x0+(j-8)/52*span,371,str(j)+'°C',8,'R',sub,'center')
 subhead(409,'网格细化后，热点估值趋于稳定','输入热量与表面散热已做能量平衡核对')
 rows=[]
 for g in ('mid','fine','mesh50','mesh25'):
    t=load(T/('thermal_'+g+'.json'));u=t['scenario_2p24_W_all_local']
    rows.append([str(round(t['pitch_mm']*1000)),f"{t['grid_points']:,}",f"{u['uniform_top_peak_K']:.2f}",f"{u['half_in_U5_peak_K']:.2f}"])
 table(424,[83,119,137,174],['网格 / µm','热节点数','均布峰值 / °C','50% 集中于 U5 的峰值 / °C'],rows,h=23,em=4)
 wrap(x0,565,'用 Gerber 铜占比、通孔和六个热传导层建模。取铜导热率 385 W/(m·K)、FR-4 为 0.3 W/(m·K)，孔壁铜厚取 20 µm。未建模实际风速、焊点、器件内部热阻、外壳、接触和散热片。',sz=9.5,leading=15,limit=3)
 wrap(x0,618,'相同 200 µm 网格、相同热源假设下，将底面换热系数从 10 降至 2 W/(m²·K)，50% 集中发热的峰值由 47.4°C 温升变为 67.2°C 温升。遮挡背面会改变结果，温升不应直接用于人体接触判断。',sz=9.5,leading=15,limit=3)
 call(673,'先确认功耗去向，再判断散热需求','从低负载逐级测量。记录环境温度、输入电流、各路功率和热像时间序列。同步接触测量 U5、U17/U18、各稳压器附近和最终可触表面。无实际损耗分配时不判定持续负载合格。',h=74,alert=True)
 source(774,[('TI · 热参数的适用条件','https://www.ti.com/document-viewer/lit/html/SSZT389/GUID-393F4128-89A6-4180-BD98-9F6DAFCA379B'),('TI · 自然对流示例','https://www.ti.com/document-viewer/lit/html/SSZTCT5/GUID-36CE88B1-C26A-4BBD-BBE7-68A67A44BD71'),('源数据　07-温升 / 热模型敏感性.csv',None)])
 end()
 page(9,'首板验证    /    复现实验','首板测量顺序与复核记录','随附的离线定位图可切换正反面。正面 USB 在右，背面左右镜像。先在低负载下记录基线，保留原始波形、探头量程、通道校准与当前 BOM。')
 subhead(151,'首板电子记录至少覆盖六组测试')
 table(168,[101,171,246],['顺序','主要测点','需要留下的数据'],[
 ['01  USB 插入','C42、C123、C124、R16','微秒峰值、接入电流、插入后超过 100 ms 的记录'],
 ['02  上电顺序','TP11、TP12、TP6、TP19','热启动、冷启动、预偏置、单调性与 90% 时间'],
 ['03  AUX 带载','C52、C18、C16','同条件电压差、纹波、对应的 AUX 实测电流'],
 ['04  分域掉电','C111、C128、R83、R106、TP14','两种顺序下的残压、注入电荷、回灌支路与净电流'],
 ['05  时钟与模拟量','R76、R84、R80、C112','实际边沿、二次过阈、两路相位及探头附加电容'],
 ['06  连续负载','输入端、分路、器件与接触面','同步功率、温升曲线、装机条件与环境温度']],h=28,size=8.5)
 subhead(392,'如何复核这些数字')
 wrap(x0,414,'独立读取原生工程和 Gerber，按孔位建立六层连通关系，再用网表与飞针中心标注铜岛。参考面投影采用几何交集，未把所有金属区域都当作地。交付工程厚度 1.6001 mm，生产截图的铜与介质合计 1.5384 mm，不含阻焊。',sz=9.6,leading=15,limit=3)
 wrap(x0,471,'服务器为双路 Xeon E5-2696 v4，44 核、88 线程。openEMS 0.0.35 采用 CPU 引擎，ngspice 36 做电路分析。矩形空腔解析频率 6.24568 GHz，两档网格误差分别为 0.0147% 和 0.0037%。这只验证求解流程。',sz=9.6,leading=15,limit=3)
 wrap(x0,529,'电源与回流网络用六层电阻网格。主算例采用外铜 35 µm、内铜 15.2 µm、孔壁 20 µm，另算 15 和 25 µm。20°C 铜电阻率取 17.24 nΩ·m。对 51 个算例检查电流残差、互易性和损耗平衡。',sz=9.6,leading=15,limit=3)
 wrap(x0,588,'假设 U9 承担 448 mA，U10 至 U13 各用四分之一，另忽略 U8 等常供支路，按 U9 的 28.2 mΩ 估算。从 J1 到四路输入含回流的压降为 65 至 92 mV。28.2 mΩ 是参考条件典型值，实际压降随分流和温度变化。',sz=9.6,leading=15,limit=3)
 stats=load(o/'校验统计.json')
 call(651,'保留未达到能量条件的对照算例',f"USB 与馈线中 {len(stats['FDTD_passed_coupons'])} / 16 组达到 −60 dB 能量条件，时钟区为 {stats['FDTD_clock_converged']} / {stats['FDTD_clock_case_count']} 组。其余算例单独标识，供分析残余振荡。所有分组可从汇总表追到网格、终止日志和原始端口文件。",h=75)
 txt(x0,750,'仍需实物或厂商模型确认天线本体、低频线圈负载、整机电磁兼容、热保护及长期可靠性。',8.8,'B',sub)
 source(776,[('NIST · 铜电阻率','https://nvlpubs.nist.gov/nistpubs/Legacy/circ/nbscircular31e4.pdf#page=14'),('TI TPS25947 · p.9',ti('tps25947')),('openEMS · 求解器基准','https://docs.openems.de/en/latest/development/benchmark.html')])
 end()
