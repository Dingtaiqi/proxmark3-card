# Proxmark3 Card

**当前首板推荐版本为 SI3 R9G-PROTO v13.1。** 85.60 × 54.00 mm，六层，顶面贴装 300 颗，背面 0 颗。已冻结 PCB、原理图、101 行 BOM 与坐标。8 对 0402 附近器件的间距已调整。尚未打板，电源表现与良率待实物验证。

[封版硬件](hardware/si3/r9g-v13.1/) · [导入嘉立创 EDA 专业版](hardware/si3/r9g-v13.1/R9G/si3-r9g-v13p1-native.epro2) · [逐脚与装配复核](verification/r9g-v13.1/) · [184 脚四路核对表](verification/r9g-v13.1/关键器件逐脚四路核对.csv)

## 首板文件

| 用途 | 文件与注意事项 |
|---|---|
| 嘉立创制板 | [Gerber 和钻孔](hardware/si3/r9g-v13.1/R9G/gerber.zip) · [制板备注](hardware/si3/r9g-v13.1/给嘉立创.txt)。按 1.6 mm 档、JLC06161H-3313、树脂塞孔加电镀盖帽核对。 |
| 晚成鸟核价 | [完整询价包](hardware/si3/r9g-v13.1/quotation/R9G-v13.1-晚成鸟单面询价-首板封版.zip) 内有单表 Excel、CPL、Gerber、供料说明和两张装配图。9 颗客供，291 颗厂供。 |
| 设计与装配 | [工程 BOM](hardware/si3/r9g-v13.1/R9G/SMT-BOM.csv) · [CPL](hardware/si3/r9g-v13.1/R9G/SMT-CPL.csv) · [网表](hardware/si3/r9g-v13.1/R9G/schematic-netlist.json) · [核价表逐件核对](verification/r9g-v13.1/核价与工程逐位号.csv) · [校验清单](hardware/si3/r9g-v13.1/SHA256SUMS.txt) |

请使用同一套文件。Gerber 校验值以 `a5583a391cd3` 开头，勿与早期坐标混用。嘉立创 EDA 专业版 4.1.123 原生 DRC 0、飞线 0，ERC 0 错误、12 项属性警告。18 µm、25 µm 两档 CAM 均无开短路。最小顶面阻焊桥 83 µm。

## 首板固件与装配注意事项

1. **先确认 IO_3V3，再轮询 AFE_PG。** U13 的 AFE_5V 在 C55 为 100 nF 的厂商模型中约 46.72 ms 到 90%，约 46.83 ms 时 PG 越过 2.31 V。约 47 ms 是仿真参考，尚未实测。U6.W24 / P1.02 读取 AFE_PG，应设置超时和故障处理，首板同步测 AFE_5V，不用固定延时放行负载。
2. **分开处理 AUX 电压和 PG。** U6.B9 / P0.30 / AIN6 通过 R115 10 kΩ 采样 AUX_1V8，固件应使用 SAADC。U11.6 AUX_PG 以 R113 3 kΩ 上拉到 SYS_5V，仅送 U33.1。U6.A12 / P0.02 请求 IO，U33.4 允许 U12 启动。失压先撤销请求，故障恢复须防止未经确认再次上电。本次只封硬件，原应用固件未改。
3. **晚成鸟先核对 U6 钢网。** 73 个外围开口在 0.10 mm 钢网下最低面积比为 0.651，局部 0.09 mm 为 0.723，请厂方确认印刷、脱模和首件 SPI。U15 还需确认实际塑封飞边。U33 旁的旧 R17 字样及 D7 邻近丝印要让开焊盘，先看 CAM 生产稿再投产。

![封版顶面视图。D6 的阴极朝下，D7 的阴极朝上，U33 的 1 脚在左上。](verification/r9g-v13.1/顶面极性与联锁引脚.png)

## 验证记录与历史版本

| 范围 | 已有记录 | 首板重点 |
|---|---|---|
| v13.1 封版 | [核查摘要](verification/r9g-v13.1/封版核查摘要.json) · [8 对装配净距](verification/r9g-v13.1/八对0402装配净距.csv) · [ERC](verification/r9g-v13.1/erc.json) | 用限流 5 V 电源分级上电，检查快速重插、AUX 联锁、反灌及掉电，保留插入 100 ms 后波形。 |
| v13.1 缺货与降本 | [全量101行立创盘点](verification/r9g-v13.1/bom-cost-down/v13p1-全量101行立创实时盘点.csv) · [缺货与国产替代](verification/r9g-v13.1/bom-cost-down/v13p1-缺货与高价国产替代清单.md) · [单板 MOQ 控本](verification/r9g-v13.1/bom-cost-down/v13p1-单板MOQ极致控本方案.md) | 2027-01-02 `lceda` 实时盘点（CNY 含 13% 增值税）：零改 PCB 解开 7 行 0 库存；92 行全现货 1 板起购总价由原 85 行 ¥307.61 降至 ¥288.38（Tier 1）或 ¥228.53（Tier 1+2）。 |
| v12 设计与制造 | [DRC 和飞线](hardware/si3/r9g-v12/R9G/pcb-check.json) 0 / 0。[ERC](hardware/si3/r9g-v12/R9G/erc.json) 0 错误、10 项警告。[18 µm](hardware/si3/r9g-v12/R9G/CAM-0.018mm.json) 和 [25 µm](hardware/si3/r9g-v12/R9G/CAM-0.025mm.json) 两档 CAM 均未检出开短路。 | [DFM](hardware/si3/r9g-v12/R9G/DFM-audit-R9G.json) 和 [U17/U18 供电路径](hardware/si3/r9g-v12/review/U17-U18.svg) |
| v12 任务 18 | [投板前综合复核](verification/r9g-v12/18-v12投板前电源与去耦/v12投板前复核.md) 覆盖 USB 插拔、AUX、去耦、C70 移位、温升、贴装公差和三维场对比。 | 先测 U6、U8 与 U9 两侧的电压和掉电反灌，再测 U15 纹波、AUX 负载瞬态和外壳温升。 |
| v11 任务 17 | [谐波和板内自干扰](verification/r9g-v11/17-13p56MHz谐波与板内自干扰EMI/13p56MHz谐波与板内自干扰EMI报告.md) · [空白记录表](verification/r9g-v11/17-13p56MHz谐波与板内自干扰EMI/首板复核记录.csv) | 优先测 40.68 MHz。同一时间窗内 v11 与 v12 的场强差异小于模型不确定性，尚无整机合规结论。 |
| v11 任务 15–16 | [数据线与 USB](verification/r9g-v11/15-数据线与USB线缆SI/数据线与USB线缆SI复核.md) · [EMI、电源与底噪](verification/r9g-v11/16-EMI与电源模拟补全/EMI与电源模拟补全报告.md) · [首板记录](verification/r9g-v11/16-EMI与电源模拟补全/首板摸底记录.csv) | 抓取首峰并记录插入 100 ms 后的电压，核实实际联调频率与电源时序。 |

## FPGA、固件与历史版本

v13.1 保留双频线圈、nRF52840、Spartan-7 XC7S15、ADC08100 和 X4 的 80 MHz 参考时钟。已有 [v11 构建与回归记录](verification/r9g-v11/14-深度全波与固件渲染/WAVE5_7_SUMMARY.md)。v13.1 尚无实板验证的位流和固件组合。

- [v12 硬件交付](hardware/si3/r9g-v12/) · [v12 复核](verification/r9g-v12/) · [v11 与 v12 仿真看板](verification/r9g-v11/R9G-v11-全仿真总览看板.html#t8)
- [v11 硬件交付](hardware/si3/r9g-v11/) · [v11 验证资料与离线看板](verification/r9g-v11/) · [测点定位](verification/r9g-v11/R9G-v11-测点定位.html)
- [SI3 RTL](fpga/si3/README.md) · [实现记录](fpga/si3/prebuilt/) · [nRF 台架](firmware/nrf52-bringup/) · [PM3 移植记录](firmware/pm3-port/)
- [SI2 与 R9B 历史记录](docs/si2-and-r9b.md)

项目参考 [Proxmark3 上游源码](https://github.com/RfidResearchGroup/proxmark3/tree/1f335b40a3338ca4567fcd17221f04f689485c0c) 和[原版硬件资料](https://github.com/RfidResearchGroup/proxmark3/tree/1f335b40a3338ca4567fcd17221f04f689485c0c/doc/original_proxmark3)。
