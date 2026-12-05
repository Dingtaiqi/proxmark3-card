# Proxmark3 Card

一块卡片大小、单面贴装的 Proxmark3 硬件移植板。SI2 采用 nRF52840 和 Spartan-7，把 LF、HF 线圈与读写电路放在同一块 85.60 × 54.00 mm 的六层 PCB 上。

**当前阶段为投板前验证。** 仓库包含可编辑的硬件、制造文件、FPGA 采集逻辑和 nRF 上电台架。五频 LF 已完成电路与逻辑仿真，实际场强、读距和连续运行温升待首板测量。PM3 客户端到设备的 USB 命令通路正在单独移植。

![SI2 顶面 Gerber 渲染，左侧为 HF 和 LF 线圈，右侧为 FPGA、MCU 和模拟电路](hardware/si2/top-view.png)

## 文件入口

| 用途 | 文件 |
| --- | --- |
| 查看或修改电路 | [17 页原理图 PDF](hardware/si2/PM3-Card-S1-SI2-原理图.pdf) · [嘉立创 EDA 专业版可编辑工程](hardware/si2/PM3-Card-S1-SI2.epro2) |
| 裸板和单面 SMT 询价 | [六层 Gerber](hardware/si2/fabrication/PM3-Card-S1-SI2-Gerber.zip) · [BOM](hardware/si2/fabrication/PM3-Card-S1-SI2-BOM.xlsx) · [毫米贴装坐标](hardware/si2/fabrication/单面实装坐标.csv) |
| FPGA 采集与 LF 控制 | [SystemVerilog 源码](fpga/rtl) · [管脚约束](fpga/pins.xdc) · [台架位流](fpga/prebuilt/adc27.bit) |
| nRF 台架 | [Zephyr 应用、板级定义和电源时序测试](firmware/nrf52-bringup) |
| 复核与首板测量 | [首板复核与测试顺序](docs/首板复核.txt) · [板级检查结果及网表](verification/si2) · [LF 仿真数据与 SPICE 电路](verification/lf) |

## SI2 硬件

- **FPGA 与 ADC** 使用 XC7S15-1FTGB196C 和 8 位 TLC5540。FPGA 以 27.12 MS/s 进行定长采集，随后读回缓存。该速率指 ADC 采样率。
- **LF** 使用上下两层各 31 匝的板载线圈。U19 切换匹配电容，支持 125、134、250、375、500 kHz。四档驱动占空比分别为 12.5%、18.75%、25%、50%。控制器在切档时静默，撤销模拟电源许可后立即停发。原理图第 15 页给出匹配电路，第 17 页给出切换支路。
- **HF** 使用板载 13.56 MHz 线圈。LF 调谐器位于其内窗靠电子区一侧，首板需复测 HF 谐振及加载后的响应。
- **制造** 采用 1.6 mm 六层板、顶面 205 个实装器件，最小过孔钻径 0.30 mm。贴装坐标已剔除铜测试点。整板原生 ERC、DRC 均为 0，制造 Gerber 按两种栅格重建后，160 个网络、807 个命名接点的开短路检查均通过。

## 构建台架

在仓库根目录的 Vivado 2025.2 命令环境运行

```sh
vivado -mode batch -source fpga/build.tcl -tclargs build/fpga
```

脚本选择器件 `xc7s15ftgb196-1` 和顶层 `adc27_top`，输出 `build/fpga/adc27.bit`、布线检查点及报告。Hardware Manager 的 USER1 用于 ADC 采集，USER2 用于 LF 控制。配套脚本位于 [fpga/tools](fpga/tools)。

在已激活的 nRF Connect SDK v3.4.1 环境，由仓库根目录运行

```sh
west build --no-sysbuild -b pm3_card_s1f/nrf52840 -d build/nrf firmware/nrf52-bringup
```

该应用沿用 S1F 板名，负责电源时序、模拟输入选择及 ADC 许可。SI2 台架将 FPGA 的 D13 用作 `AFE_PERMIT`，可在移植 MCU 与 FPGA 的通信协议时对照 [pins.xdc](fpga/pins.xdc) 和 [SI2 网表](verification/si2/netlist.json)。

## 验证边界

最终 FPGA 实现的建立余量为 1.239 ns，最差保持余量为 0.081 ns。快慢两角的布线延迟仿真各对比了 2,036 个留出采样字。LF 五频四档的 20 个工作点均有独立的 SPICE 输入文件。首板优先检查 1.0 V 核心轨的动态最低电压、500 kHz 实际匹配点、发射时的 ADC 噪声和裸板温升。测量条件与模型假设见 [首板复核](docs/首板复核.txt)。

上游软件移植使用提交 `1f335b40a3338ca4567fcd17221f04f689485c0c` 作为对照。原 Proxmark3 的电路图与 PCB 保存在上游的硬件参考目录。[上游源码](https://github.com/RfidResearchGroup/proxmark3/tree/1f335b40a3338ca4567fcd17221f04f689485c0c) · [原版硬件参考](https://github.com/RfidResearchGroup/proxmark3/tree/1f335b40a3338ca4567fcd17221f04f689485c0c/doc/original_proxmark3)
