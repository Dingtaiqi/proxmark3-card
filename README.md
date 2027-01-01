# Proxmark3 Card

**当前硬件为 SI3 R9G-PROTO v12，处于工程样板复核阶段。** 板框为 85.60 × 54.00 mm，六层，281 颗器件全部在顶面。v12 新增 U15 的 100 nF 旁路 C129，并移动 C70。USB 入口阻尼和 U17、U18 的额外旁路仍为仿真候选。尚未完成首板实测。

[硬件说明](hardware/si3/r9g-v12/) · [嘉立创 EDA 工程](hardware/si3/r9g-v12/R9G/si3-r9g-v12-u15-native.epro2) · [八页投板前速览](verification/r9g-v12/18-v12投板前电源与去耦/v12投板前速览.pdf) · [v12 验证索引](verification/r9g-v12/) · [离线看板](verification/r9g-v11/R9G-v11-全仿真总览看板.html#t8)

![v12 顶面新增 C129、移动 C70 及内层电源路径](hardware/si3/r9g-v12/review/v12顶面改动和内层接线.png)

## 选用 v12 文件

| 用途 | 文件与注意事项 |
| --- | --- |
| 打开工程 | 嘉立创 EDA 专业版可直接导入 [原生 .epro2](hardware/si3/r9g-v12/R9G/si3-r9g-v12-u15-native.epro2)。也可解压[文件夹工程 ZIP](hardware/si3/r9g-v12/PCB/si3-r9g-v12-u15-folder.zip)，保留完整目录并打开其中的 .eprj3。 |
| 裸板加工 | [Gerber 和钻孔](hardware/si3/r9g-v12/R9G/gerber.zip)。标称板厚 1.6 mm。盘中孔按树脂塞孔与电镀盖帽核对。 |
| 单板 SMT 询价 | [Excel](hardware/si3/r9g-v12/quotation/SMT-BOM.xlsx) 或 [CSV](hardware/si3/r9g-v12/quotation/SMT-BOM.csv) 任选一份，配合 [v12 顶面坐标](hardware/si3/r9g-v12/R9G/SMT-CPL.csv)。92 行、281 颗，其中 9 颗客供、272 颗厂供。 |
| 追溯原始设计 | [EDA 工程 BOM](hardware/si3/r9g-v12/R9G/SMT-BOM.csv) · [原理图网表](hardware/si3/r9g-v12/R9G/schematic-netlist.json) · [供料与装配说明](hardware/si3/r9g-v12/quotation/) · [SHA-256 清单](hardware/si3/r9g-v12/SHA256.txt) |

**BOM、CPL 与 Gerber 请按版本成套使用。** v11 只有 280 个位号，C70 的位置也不同。v12 设计 BOM 中 C42 为 6.3 V，询价版将 C42 单独列为 16 V。投产前还需核实入口过压、掉电反灌、L2–L5 焊盘和钢网、阻焊桥与温升。

## 验证进度

| 范围 | 已有记录 | 首板重点 |
| --- | --- | --- |
| v12 设计与制造 | [DRC 和飞线](hardware/si3/r9g-v12/R9G/pcb-check.json) 0 / 0。[ERC](hardware/si3/r9g-v12/R9G/erc.json) 0 错误、10 项警告。[18 µm](hardware/si3/r9g-v12/R9G/CAM-0.018mm.json) 和 [25 µm](hardware/si3/r9g-v12/R9G/CAM-0.025mm.json) 两档 CAM 均未检出开短路。 | [DFM](hardware/si3/r9g-v12/R9G/DFM-audit-R9G.json) 和 [U17/U18 供电路径](hardware/si3/r9g-v12/review/U17-U18.svg) |
| v12 任务 18 | [投板前综合复核](verification/r9g-v12/18-v12投板前电源与去耦/v12投板前复核.md) 覆盖 USB 插拔、AUX、去耦、C70 移位、温升、贴装公差和三维场对比。 | 先测 U6、U8 与 U9 两侧的电压和掉电反灌，再测 U15 纹波、AUX 负载瞬态和外壳温升。 |
| v11 任务 17 | [谐波和板内自干扰](verification/r9g-v11/17-13p56MHz谐波与板内自干扰EMI/13p56MHz谐波与板内自干扰EMI报告.md) · [空白记录表](verification/r9g-v11/17-13p56MHz谐波与板内自干扰EMI/首板复核记录.csv) | 优先测 40.68 MHz。同一时间窗内 v11 与 v12 的场强差异小于模型不确定性，尚无整机合规结论。 |
| v11 任务 15–16 | [数据线与 USB](verification/r9g-v11/15-数据线与USB线缆SI/数据线与USB线缆SI复核.md) · [EMI、电源与底噪](verification/r9g-v11/16-EMI与电源模拟补全/EMI与电源模拟补全报告.md) · [首板记录](verification/r9g-v11/16-EMI与电源模拟补全/首板摸底记录.csv) | 抓取首峰并记录插入 100 ms 后的电压，核实实际联调频率与电源时序。 |

## FPGA、固件与历史版本

v12 保留双频线圈、nRF52840、Spartan-7 XC7S15、ADC08100 和 X4 的 80 MHz 参考时钟。已有 [v11 构建与回归记录](verification/r9g-v11/14-深度全波与固件渲染/WAVE5_7_SUMMARY.md)。v12 尚无实板验证的位流和固件组合。

- [v11 硬件交付](hardware/si3/r9g-v11/) · [v11 验证资料与离线看板](verification/r9g-v11/) · [测点定位](verification/r9g-v11/R9G-v11-测点定位.html)
- [SI3 RTL](fpga/si3/README.md) · [实现记录](fpga/si3/prebuilt/) · [nRF 台架](firmware/nrf52-bringup/) · [PM3 移植记录](firmware/pm3-port/)
- [SI2 与 R9B 历史记录](docs/si2-and-r9b.md)

项目参考 [Proxmark3 上游源码](https://github.com/RfidResearchGroup/proxmark3/tree/1f335b40a3338ca4567fcd17221f04f689485c0c) 和[原版硬件资料](https://github.com/RfidResearchGroup/proxmark3/tree/1f335b40a3338ca4567fcd17221f04f689485c0c/doc/original_proxmark3)。
