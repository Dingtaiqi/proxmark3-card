# Proxmark3 Card

**当前硬件为 SI3 R9G-PROTO v11，处于首板询价和装配复核阶段。** 这块 85.60 × 54.00 mm 的六层 PCB 集成了 LF/HF 线圈、nRF52840、Spartan-7 XC7S15 和 ADC08100。23 页原理图、PCB、制造文件及静态检查记录均已入库。首板电气测试和整机联调尚未完成。

[硬件说明与首板清单](hardware/si3/r9g-v11/) · [嘉立创 EDA 工程包](hardware/si3/r9g-v11/R9G/SI3-R9G-PROTO-native.epro2) · [Gerber](hardware/si3/r9g-v11/R9G/gerber.zip) · [单板询价 BOM](hardware/si3/r9g-v11/quotation/SMT-BOM.xlsx) · [贴片坐标](hardware/si3/r9g-v11/R9G/SMT-CPL.csv)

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

| 项目 | v11 已有记录 | 还需确认 |
| --- | --- | --- |
| 原理图与 PCB | [DRC](hardware/si3/r9g-v11/R9G/pcb-check.json) 0 违规、0 飞线。[ERC](hardware/si3/r9g-v11/R9G/erc.json) 0 错误、10 项警告 | 7 项物料属性和 3 项 U9 悬空引脚提示 |
| 制造与贴装 | [18 µm](hardware/si3/r9g-v11/R9G/CAM-0.018mm.json) 和 [25 µm](hardware/si3/r9g-v11/R9G/CAM-0.025mm.json) 两档 CAM 均未发现开短路。[DFM](hardware/si3/r9g-v11/R9G/DFM-audit-R9G.json) 未发现标称本体重叠 | 阻焊桥、钢网开口、替代料尺寸和首件焊点 |
| 电源与信号 | [硬件修订和计算依据](hardware/si3/r9g-v11/)已记录 | 上电顺序、USB 浪涌、掉电反灌、温升、模拟频响和 ADC 采样时序均待实测 |

## FPGA、固件与历史版本

R9G v11 的 X4 提供 **80 MHz 参考时钟**。实际采样率和时序裕量需要按 v11 硬件验证。仓库里已有的 40 MS/s 单帧结果来自 R9B，不能据此确认 v11 的采样性能。

| 版本或目录 | 内容与适用范围 |
| --- | --- |
| [SI3 R9G v11](hardware/si3/r9g-v11/) | 当前硬件，U2 为 ADC08100。仓库尚无经过该版实板验证的位流与固件组合。 |
| [SI3 R9B](fpga/si3/README.md) | 主分支的 ADS830E 单帧采集设计、仿真方法及[实现报告](fpga/si3/prebuilt/)。 |
| [连续接收开发分支](https://github.com/Dingtaiqi/proxmark3-card/tree/wip/si3-continuous-rx/fpga/si3) | 独立保存的开发工作，尚未合入 main。 |
| [nRF 台架](firmware/nrf52-bringup/) 与 [PM3 固件移植](firmware/pm3-port/) | 早期板级定义、固件构建与无板测试。移植至 v11 前需复核引脚和上电时序。 |
| [SI2 台架与 R9B 历史记录](docs/si2-and-r9b.md) | SI2 板图、制造文件入口、Vivado 构建、SPI 自检、时序数据及已知问题。 |

项目参考 [Proxmark3 上游源码](https://github.com/RfidResearchGroup/proxmark3/tree/1f335b40a3338ca4567fcd17221f04f689485c0c) 和[原版硬件资料](https://github.com/RfidResearchGroup/proxmark3/tree/1f335b40a3338ca4567fcd17221f04f689485c0c/doc/original_proxmark3)。
