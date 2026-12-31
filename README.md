# Proxmark3 Card

**当前硬件为 SI3 R9G-PROTO v11，处于首板询价和装配复核阶段。** 这块 85.60 × 54.00 mm 的六层 PCB 集成了 LF/HF 线圈、nRF52840、Spartan-7 XC7S15 和 ADC08100。23 页原理图、PCB、制造文件及静态检查记录均已入库。首板电气测试和整机联调尚未完成。

[硬件说明与首板清单](hardware/si3/r9g-v11/) · [嘉立创 EDA 工程包](hardware/si3/r9g-v11/R9G/SI3-R9G-PROTO-native.epro2) · [Gerber](hardware/si3/r9g-v11/R9G/gerber.zip) · [单板询价 BOM](hardware/si3/r9g-v11/quotation/SMT-BOM.xlsx) · [贴片坐标](hardware/si3/r9g-v11/R9G/SMT-CPL.csv) · [全链路仿真数据包](verification/r9g-v11/)

![R9G v11 顶层 Gerber 预览，左侧为两组板载线圈，右侧为器件焊盘和走线](hardware/si3/r9g-v11/top-view.png)

*上图由 v11 Gerber 绘制。青绿色表示顶层铜，金色表示阻焊开窗下的铜，白色表示顶层丝印。*

## 选用文件

| 用途 | 使用方法 |
| --- | --- |
| 打开工程 | 嘉立创 EDA 专业版可导入 [原生 .epro2](hardware/si3/r9g-v11/R9G/SI3-R9G-PROTO-native.epro2)。使用文件夹工程时，先完整下载 [PCB 目录](hardware/si3/r9g-v11/PCB/)，再打开其中的 `si3-r9g-proto.eprj3`。 |
| 裸板加工 | 使用 [Gerber 和钻孔文件](hardware/si3/r9g-v11/R9G/gerber.zip)。设计板厚 1.6 mm，六层，沉金。盘中孔按树脂塞孔及电镀盖帽复核。 |
| 单板 SMT 询价 | [Excel](hardware/si3/r9g-v11/quotation/SMT-BOM.xlsx) 和 [CSV](hardware/si3/r9g-v11/quotation/SMT-BOM.csv) 任选一份，配合 [顶面 CPL](hardware/si3/r9g-v11/R9G/SMT-CPL.csv)。共 92 行、280 颗，其中 9 颗客供、271 颗厂供。 |
| 追溯原始设计 | [EDA 原始 BOM](hardware/si3/r9g-v11/R9G/SMT-BOM.csv) 与 [原理图网表](hardware/si3/r9g-v11/R9G/schematic-netlist.json) 对应原工程。核对文件完整性见 [SHA-256 清单](hardware/si3/r9g-v11/SHA256.txt)。 |

**给贴片厂只发一份选料表。** 询价版含替代料，按位号与 CPL 对应。型号、立创编号和供料方式以询价表为准，位置及角度以 CPL 为准。L2、L3、L4 使用 3 mm 电感配原 4 mm 焊盘，贴装前需确认端电极与钢网。详见[供料与装配说明](hardware/si3/r9g-v11/quotation/)。

## 验证进度

[任务 15 · USB 与数字接口 SI](verification/r9g-v11/15-数据线与USB线缆SI/数据线与USB线缆SI复核.md) 和 [任务 16 · EMI 预合规、电源与底噪](verification/r9g-v11/16-EMI与电源模拟补全/EMI与电源模拟补全报告.md) 已归档。可从 [看板第 7 页](verification/r9g-v11/R9G-v11-全仿真总览看板.html#t7) 查看 13 张图及首板频率建议，并使用 [摸底记录表](verification/r9g-v11/16-EMI与电源模拟补全/首板摸底记录.csv) 记录实测。

**v11 首板关注点**　U15.4 至最近同网 100 nF 电容 C75.1 约 18.51 mm，超过 [厂商建议的 2 mm](https://ww1.microchip.com/downloads/aemDocuments/documents/MSLD/ProductDocuments/DataSheets/MCP6291-Family-Data-Sheet-DS20001812G.pdf#page=17)。优先测 U15 电源纹波和 U6 VBUS 插入峰值。此处为模型和布局复核，仍需实板确认。


| 项目 | v11 已有记录 | 还需确认 |
| --- | --- | --- |
| 原理图与 PCB | [DRC](hardware/si3/r9g-v11/R9G/pcb-check.json) 0 违规、0 飞线。[ERC](hardware/si3/r9g-v11/R9G/erc.json) 0 错误、10 项警告 | 7 项物料属性和 3 项 U9 悬空引脚提示 |
| 制造与贴装 | [18 µm](hardware/si3/r9g-v11/R9G/CAM-0.018mm.json) 和 [25 µm](hardware/si3/r9g-v11/R9G/CAM-0.025mm.json) 两档 CAM 均未发现开短路。[DFM](hardware/si3/r9g-v11/R9G/DFM-audit-R9G.json) 未发现标称本体重叠 | 阻焊桥、钢网开口、替代料尺寸和首件焊点 |
| 电源、电磁与热仿真 | [全链路仿真包](verification/r9g-v11/)（[总览看板](verification/r9g-v11/R9G-v11-全仿真总览看板.html) · [测点定位图](verification/r9g-v11/R9G-v11-测点定位.html)）：已完成 HF/LF 线圈 3D FEM/FDTD、80 MSPS ADC/时钟眼图与 3D 串扰、7 轨 PDN、国产 BOM 对比、3D 瞬态热/外壳、非线性 ESD/热插拔及 `AE1` 远场分析 | 上电顺序、USB 热插拔尖峰、掉电反灌、C16/C52 偏压瞬态、实板温升、模拟频响、BLE 实测距离与 ADC 时序均待首板实测 |
| RTL 与固件 | [Wave 6 回归记录](verification/r9g-v11/14-深度全波与固件渲染/WAVE5_7_SUMMARY.md)：7/7 FPGA RTL 测试台、3/3 主机 C 单元测试通过；已构建 3 套 `pm3-port` 固件及 1 套独立电源自检固件（HEX/BIN） | 尚未完成首板实机烧录、SWD/USB 枚举与全链路联调 |

## FPGA、固件与历史版本

R9G v11 的 X4 提供 **80 MHz 参考时钟**。实际采样率和时序裕量需要按 v11 硬件验证。仓库里已有的 40 MS/s 单帧结果来自 R9B，不能据此确认 v11 的采样性能。

| 版本或目录 | 内容与适用范围 |
| --- | --- |
| [SI3 R9G v11](hardware/si3/r9g-v11/) | 当前硬件，U2 为 ADC08100。仓库尚无经过该版实板验证的位流与固件组合。 |
| [SI3 R9B / 连续接收 RTL](fpga/si3/README.md) | 已合入 `main`：包含单帧采集、连续 I/Q 接收流水线 RTL、仿真台及 [Vivado 位流与实现报告](fpga/si3/prebuilt/)（含 `si3_frame.bit`、`si3_stream.bit`）。 |
| [R9G v11 仿真与交互看板](verification/r9g-v11/) | 01–16 仿真报告、关键数据与图表、RTX 3060 3D 渲染、首板测点定位图、离线总览看板与预编译台架/固件镜像。 |
| [nRF 台架](firmware/nrf52-bringup/) 与 [PM3 固件移植](firmware/pm3-port/) | 早期板级定义、固件构建与无板测试。移植至 v11 前需复核引脚和上电时序。 |
| [SI2 台架与 R9B 历史记录](docs/si2-and-r9b.md) | SI2 板图、制造文件入口、Vivado 构建、SPI 自检、时序数据及已知问题。 |

项目参考 [Proxmark3 上游源码](https://github.com/RfidResearchGroup/proxmark3/tree/1f335b40a3338ca4567fcd17221f04f689485c0c) 和[原版硬件资料](https://github.com/RfidResearchGroup/proxmark3/tree/1f335b40a3338ca4567fcd17221f04f689485c0c/doc/original_proxmark3)。
