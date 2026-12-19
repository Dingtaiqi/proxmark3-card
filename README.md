# Proxmark3 Card

## SI3 · R9G v11 硬件样机

[交付说明与首板测试清单](hardware/si3/r9g-v11/) · [原生工程包](hardware/si3/r9g-v11/R9G/SI3-R9G-PROTO-native.epro2) · [Gerber](hardware/si3/r9g-v11/R9G/gerber.zip) · [EDA 原始 BOM](hardware/si3/r9g-v11/R9G/SMT-BOM.csv) · [贴片坐标](hardware/si3/r9g-v11/R9G/SMT-CPL.csv)

**单板 SMT 询价**　[Excel](hardware/si3/r9g-v11/quotation/SMT-BOM.xlsx) · [CSV](hardware/si3/r9g-v11/quotation/SMT-BOM.csv) · [替代料与贴装注意事项](hardware/si3/r9g-v11/quotation/)

询价时任选一种格式，配合上方 v11 贴片坐标使用。两份询价表内容相同，含 9 颗客供和 271 颗厂供。工程导出的原始 BOM 保留设计选型，供追溯使用。

使用嘉立创 EDA 专业版打开文件夹工程时，请保留整个 [PCB 目录](hardware/si3/r9g-v11/PCB/)，再打开其中的 `si3-r9g-proto.eprj3`。六层板顶面共 280 个贴装位号，BOM 共 92 行。交付包保留了 [DRC 记录](hardware/si3/r9g-v11/R9G/pcb-check.json) 和 [ERC 记录](hardware/si3/r9g-v11/R9G/erc.json)，其中 ERC 有 2 组共 10 项警告。供电时序、USB 浪涌、反灌和温升仍待首板实测。

下文的 SI2 硬件和 SI3 R9B 采集记录对应较早版本。仓库中的 FPGA 位流与固件尚未在 R9G v11 实板上验证。

## SI2 项目概览

一块卡片大小、单面贴装的 Proxmark3 硬件移植板。SI2 采用 nRF52840 和 Spartan-7，把 LF、HF 线圈与读写电路放在同一块 85.60 × 54.00 mm 的六层 PCB 上。

**当前阶段为投板前验证。** 仓库包含 SI2 硬件、FPGA 采集逻辑和 nRF 固件。PM3 命令握手和采样回读已通过无板回归。五频 LF 的实际场强、读距、真实 USB 枚举和连续运行温升待首板测量。

![SI2 顶面 Gerber 渲染，左侧为 HF 和 LF 线圈，右侧为 FPGA、MCU 和模拟电路](hardware/si2/top-view.png)

## 文件入口

| 用途 | 文件 |
| --- | --- |
| 查看或修改电路 | [17 页原理图 PDF](hardware/si2/PM3-Card-S1-SI2-原理图.pdf) · [嘉立创 EDA 专业版可编辑工程](hardware/si2/PM3-Card-S1-SI2.epro2) |
| 裸板和单面 SMT 询价 | [六层 Gerber](hardware/si2/fabrication/PM3-Card-S1-SI2-Gerber.zip) · [BOM](hardware/si2/fabrication/PM3-Card-S1-SI2-BOM.xlsx) · [毫米贴装坐标](hardware/si2/fabrication/单面实装坐标.csv) |
| FPGA 采集与 LF 控制 | [SystemVerilog 源码](fpga/rtl) · [管脚约束](fpga/pins.xdc) · [台架位流](fpga/prebuilt/adc27.bit) · 自检位流 [对照 A](fpga/prebuilt/adc27_selftest.bit) / [本轮 B](fpga/prebuilt/adc27_selftest_b.bit) |
| nRF 台架 | [Zephyr 应用、板级定义和电源时序测试](firmware/nrf52-bringup) |
| PM3 设备端移植 | [在指定的上游版本中构建 nRF 固件并运行测试](firmware/pm3-port) |
| SI3 单帧采集 | [40 MS/s 采集与 SPI 回读](fpga/si3) · [对应位流](fpga/si3/prebuilt/si3_frame.bit) |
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

### FPGA 数字自检口

`adc27_top` 在配置之后带一个 SPI 从机（[selftest_port.sv](fpga/rtl/selftest_port.sv)）：测试源在一个突发里写入 1024 × 32 位的独立 BRAM，nRF 经原有的 SPI_SCK / MOSI / MISO / CS_N 四根线逐字节读回。它不读、不碰 `AFE_PERMIT`，与采集缓存 `trace` 及其 JTAG USER1 读出互不相干；TXOE1_N–TXOE4_N 在自检期间保持关断电平。缓冲深度、命令格式、状态位和测试源算法写在文件头，主机侧的 `pm3_fpga_spi.c`、`pm3_fpga_testsrc.c` 按同一份约定实现。

无板验证用 Vivado 2025.2 自带的仿真器跑这份 RTL。主机测试树先写下事务层要发的字节，测试台 [selftest_tb.sv](fpga/sim/selftest_tb.sv) 把它们送进顶层，逐位记录 MOSI 和 MISO，再由同一事务层核对：

```sh
# proxmark3-port 仓库根目录；主机测试工具生成激励并核对轨迹
./tools/pm3_tests.sh rtl
# 或只用本仓库：BUILD_DIR 内得到 trace.txt，stimulus.txt 为主机工具 pm3_spi_trace stimulate 的输出
vivado -mode batch -source fpga/tools/selftest_sim.tcl -tclargs BUILD_DIR STIMULUS TRACE [4m|8m]
```

**主机按 nRF52840 的 SPIM 建模**（[PS v1.1 §6.25.7.1](https://docs.nordicsemi.com/r/bundle/ps_nrf52840/page/spim.html)）。首板配置是 **4 MHz**；8 MHz 是 SPIM 的上限（tSPIM,CSCK 125 ns），另列为压力测试。SCK 对 FPGA 的快时钟是异步的：每笔事务在 CLK27 的一个上升沿之后开始，相位按快时钟周期的八分之一逐笔移动，八个相位每轮都相同，可以复现。测试台检查 MISO 在每个采样沿前 19 ns（tSPIM,SUMI）到沿后 18 ns（tSPIM,HMI）的窗口里保持不变：窗口两端、沿上和两个四分点共读五次，五个读数必须一致，首位、字节边界和 CS_N 收尾前的最后一比特都在内。MOSI 在下降沿后 59 ns（tSPIM,VMO）才变化，不再理想地随下降沿翻转。

| 速率与模型 | 轨迹 | MISO 在下降沿后多久变化 | 主机窗口的最小余量 |
|---|---|---|---|
| 4 MHz，RTL | 29 笔 / 36667 字节 / 0 处不同 | 18.4–32.3 ns | 73.7 ns |
| 8 MHz，RTL | 29 笔 / 36667 字节 / 0 处不同 | 18.4–32.3 ns | 11.2 ns |
| 4 MHz，布线后网表，慢角 SDF 的 **MAX** 列 | 20 笔 / 257 字节 / 0 处不同 | 26.8–40.6 ns | 65.4 ns |
| 4 MHz，布线后网表，快角 SDF 的 **MIN** 列 | 20 笔 / 257 字节 / 0 处不同 | 21.9–35.7 ns | 70.3 ns |
| 8 MHz，布线后网表，慢角 MAX 列，压力测试 | 20 笔 / 257 字节 / 0 处不同 | 26.8–40.6 ns | 2.9 ns |
| 8 MHz，布线后网表，快角 MIN 列，压力测试 | 20 笔 / 257 字节 / 0 处不同 | 21.9–35.6 ns | 7.9 ns |

MISO 的变化时刻含 IBUF、四到五个快时钟的检测、流水线和 OBUF，相对它前面最近的那个下降沿（SCK 或 CS_N）。“最小余量”是测试台量到的：窗口打开时 MISO 距上一次变化至少已经过了这么久。两种模型各有负测：损坏一笔的第一个数据字节，核对必须恰好报 1 处不同、退出 1。

单元模型的时序检查按实例汇总，每一行是一次网表仿真里 `xsim.log` 的报告条数（建立、保持各算一条）：

| 网表仿真 | `sck_sync_reg[0]` | `mosi_sync_reg[0]` | `cs_sync_reg[0]` | 合计 | 其余实例 |
|---|---|---|---|---|---|
| 4 MHz，慢角 MAX 列 | 496 | 6 | 6 | 508 | 0 |
| 4 MHz，快角 MIN 列 | 186 | 5 | 2 | 193 | 0 |
| 8 MHz，慢角 MAX 列 | 511 | 4 | 4 | 519 | 0 |
| 8 MHz，快角 MIN 列 | 182 | 2 | 1 | 185 | 0 |

**时序预算**。SDF 的 IBUF / OBUF 延迟已经包含在上面量到的 MISO 变化时刻里，不另扣除；板上的走线延迟不在仿真里，单列如下。

| 方向 | 主机一侧（PS v1.1） | 从机一侧（仿真） | 4 MHz | 8 MHz |
|---|---|---|---|---|
| MISO 建立 | 采样沿前 19 ns 稳定 | 下降沿后最晚 40.6 ns 才更新（慢角） | 125 − 19 − 40.6 = 65.4 ns，再减 SCK 与 MISO 两段走线 | 62.5 − 19 − 40.6 = 2.9 ns，再减走线 |
| MISO 保持 | 采样沿后 18 ns 内不变 | 最早在下一个下降沿后 21.9 ns 才变（快角） | 125 + 21.9 − 18 = 128.9 ns | 62.5 + 21.9 − 18 = 66.4 ns |
| MOSI 建立 | 下降沿后 59 ns 有效 | 在上升沿之后 0–4.61 ns 内的一个快时钟沿采样 | 125 − 59 = 66 ns，再减 SCK 与 MOSI 的走线偏斜 | 62.5 − 59 = 3.5 ns，再减偏斜 |
| MOSI 保持 | 上升沿后 20 ns 内不变 | 最晚在上升沿后 4.61 ns 采完 | 不少于 15.4 ns | 不少于 15.4 ns |

所以 8 MHz 只是压力测试：MISO 一侧扣掉走线之前只剩 2.9 ns，MOSI 一侧 3.5 ns，首板用 4 MHz。两边剩余的量都要留给 SCK、MOSI、MISO 三根线来回过板的延迟和 nRF 引脚的边沿，这些只能实测。

测试台全程断言四路 TXOE*_N 为高、许可与载波逻辑为零、ADC_CLOCK 不动；CS_N 可以和最后一个 SCK 下降沿同时到来，从机按同一周期处理。`BUILD_DIR/debug.txt` 里写一个事务序号，仿真器就把该事务的内部寄存器打到控制台。

同一个测试台还驱动 `build.tcl` 写出的布线后网表，带上 `slow.sdf` / `fast.sdf` 的延迟：

```sh
# NETLIST_DIR 是 build.tcl 的输出目录（post.v、slow.sdf、fast.sdf、cdc.rpt）；WORK_DIR 内得到 trace.txt
vivado -mode batch -source fpga/tools/selftest_gate.tcl -tclargs NETLIST_DIR WORK_DIR STIMULUS TRACE [slow|fast] [4m|8m]
```

* 慢角标注 SDF 的 **MAX** 列，得到最晚的 MISO；快角标注 **MIN** 列，得到最早的 MISO。TYP 列没有用。
* 网表把单元的时序参数（如触发器的 `XON`）交给模型，预编译的 `unisims_ver` 没有这些参数：脚本把本机 UNISIM 源码里用到的单元连同 MMCM 以 `XIL_TIMING` 编进 `unisims_time` 库，SDF 在 xelab 里标注。带延迟的网表仿真得很慢（完整清单要 12 小时），所以网表只跑主机工具的短清单（`pm3_spi_trace stimulate --short`，20 笔、363 字节）。
* **同步器第一级的警告按实例汇总，其余位置的时序违例让测试失败。** 第一级的名单取自 `cdc.rpt`：异步输入落在快时钟沿附近时，`sck_sync_reg[0]`、`mosi_sync_reg[0]`、`cs_sync_reg[0]` 报建立/保持违例是常态。其余任何实例只要报一条，脚本就以错误退出。网表的 `XON="FALSE"`，时序检查只报告、不注入亚稳态的 X。
* **带斜杠的实例名。** 实现工具给一部分后加的单元起的名字里带斜杠，本网表有 30 个（BRAM 使能门控的两个延迟触发器、采集通路里的 LUT 等）。XSim 2025.2 对这种实例**引脚上的互连延迟不标注**，却仍报告标注成功，于是它们的输出在仿真里早一个时钟网络（约 1.7 ns）翻转：这个网表第一次跑门级时，BRAM 的 ENBWREN 因此报了近两百条保持违例，测试按规则判了失败。脚本现在把网表和 SDF 复制到工作目录，在两份副本里给这些实例换成普通名，并要求改名在两边都找到；原文件不动。改名后同样的激励只剩同步器第一级的报告。

**实现结果，两版位流分别留档**（`fpga/prebuilt/`，各自的报告在同名目录里；台架位流 `fpga/prebuilt/adc27.bit` 没有改）：

| | 对照 A `adc27_selftest.bit` | 本轮 B `adc27_selftest_b.bit` |
|---|---|---|
| 自检口 RTL | 上一轮的实现，带 `left` 计数器 | 应答路径不超过两级逻辑，字节的判定在到达时就寄存 |
| WNS，含 1.05 ns 附加建立不确定度 | **−0.171 ns**，44 个失败端点 | **+0.040 ns**，0 个 |
| WNS，报告口径 | 0.879 ns | 1.090 ns |
| WHS | 0.073 ns | 0.067 ns |
| 全局时钟缓冲 | 6 个，两个 BUFG 串联 | 5 个，无串联 |
| `report_drc` | PLBUFGOPT-1 | 无 |
| CDC | CDC-3 Info 15，CDC-6 Warning 2 | 相同 |
| 自检口 LUT / FF | 342 / 264 | 315 / 366 |

A 的 PLBUFGOPT-1 来自布线后的 `phys_opt_design -directive AggressiveExplore`：以它的最终布线检查点为准，正常 WNS +0.879 ns、WHS +0.073 ns；计回 1.05 ns 的附加不确定度后 WNS 是 −0.171 ns，最差路径 `selftest/slot_reg[4]/C → selftest/left_reg[14]/CE`。工具为救这条路径在 MMCM 输出与原 BUFG 之间**串进一个 BUFG**（`sampling_clock_replica`，BUFGCTRL_X0Y15，属性 `PHYS_OPT_MODIFIED CLOCK_OPT`），原 `sampling_clock` BUFG（BUFGCTRL_X0Y0）改由它驱动，并把自检口的 5 个 `left` 寄存器挪到它上面。

B 改的是自检口这段控制逻辑，没有试实现策略，`build.tcl`、约束、ADC 输入路径和时钟定义都没有动。中间两步也留了数据，都在同一份约束下复算（[ab_vs_reference.txt](fpga/prebuilt/adc27_selftest_b/ab_vs_reference.txt)）：

| 同一份约束下复算 | A 对照 | B1 最小改动 | B2 | **B 最终** |
|---|---|---|---|---|
| WNS，含 1.05 ns 不确定度 | −0.171 ns | −0.148 ns | +0.017 ns | **+0.040 ns** |
| WHS | 0.073 ns | 0.064 ns | 0.083 ns | **0.067 ns** |
| BUFG | 6 个，串联 | 5 个 | 5 个 | **5 个** |
| DRC | PLBUFGOPT-1 | 无 | 无 | **无** |
| 自检口 LUT / FF | 342 / 264 | 323 / 263 | 316 / 366 | **315 / 366** |

B1 只动了 `left` 计数器，仍然为负。B2 把“已服务字节数”改成只做加法的计数器，另用一个“还有数据”的标志，读指针要用的和放进寄存器，越界判断拆成流水的小比较，突发启动判定寄存一级，才转正。B 最终版只比 B2 多一处：拒绝 FILL 的标志从突发写入的 if/else-if 链里拆出来。B 在附加不确定度下 WNS ≥ 0、WHS ≥ 0，没有新增 CDC 或 DRC 问题。B 的最差建立路径（含不确定度）是台架原有的 ADC 通路 `adc/phase_reg[2]/C → forward/D2`，+0.040 ns；自检口自己的最差路径是 `shifted_reg → miso_bit_reg/D`，+0.141 ns。ADC 输入到 `pad_sample` 的建立余量 1.305 ns。

**级联 BUFG 只在 A 里，留给评审**（[reference_a_clock_networks.rpt](fpga/prebuilt/adc27_selftest_b/reference_a_clock_networks.rpt)；B 只有一棵快时钟树，自检口的 366 个触发器全在 `selftest/fast` 上）：

| 项 | A 对照 |
|---|---|
| 插入位置 | `sampling_clock_replica`，BUFGCTRL_X0Y15，接 `mm/CLKOUT0`，与 `sampling_clock` BUFG（BUFGCTRL_X0Y0）串联 |
| 复制树的负载 | 5 个：`selftest/left_reg[3]`、`[4]`、`[6]`、`[7]`、`[14]` |
| 主树的负载 | 615 个：`adc/fast` 345、`selftest/fast` 259、`fast` 7 |
| 主树 → 复制树最差路径 | 建立 0.879 ns（含不确定度 −0.171 ns）：`selftest/slot_reg[4]/C → selftest/left_reg[14]/CE`，时钟偏斜 −0.367 ns |
| 复制树 → 主树最差路径 | 建立 0.935 ns：`selftest/left_reg[7]/C → selftest/reply_reg[1]/R`，时钟偏斜 +0.118 ns |

B 的实现是确定性的：同一份 RTL 在三个目录各实现一次，位流数据段（311960 字节）、时序、资源、CDC、DRC 报告和布线网表完全相同，文件只差头部的时间戳。整体占 518 LUT、1066 FF、2 × RAMB36E1 + 1 × RAMB18E1、24 个 IOB、5 个 BUFG，1452 根可布线网络全部布通。

**两条跨时钟的设置总线**（A、B 两版相同，是 `report_cdc` 里仅有的 2 条 CDC-6 Warning）。它们不是同步器，是“请求应答式”的捆绑数据：数据在源时钟域里更新，目的域等请求经过三级同步器到达后才取用，所以按最大数据路径延迟约束，不做伪路径。

| 总线 | 从 | 到 | 约束（`build.tcl`） | 握手在哪里 |
|---|---|---|---|---|
| LF 的 6 位设置 | `lfport/settings_reg[5:0]/C`（jtag_tck → lf_jtag，80 ns） | `carrier/command_meta_reg[5:0]/D`（lfclk） | `set_max_delay -datapath_only 12` | `rtl/lf_jtag.sv` 第 13–14 行在 `update` 且 `ack_s` 追上 `request` 时才更新 `settings` 并翻转 `request`；`rtl/lf_carrier.sv` 第 34–40 行把 `request` 同步三级，`rq` 与 `ack` 不同才取 `command` |
| 采集的 42 位设置 | `port/settings_reg[41:0]/C`（jtag_tck，80 ns） | `adc/config_meta_reg[41:0]/D`（快时钟） | `set_max_delay -datapath_only 7.0` | `rtl/trace_jtag.sv` 第 18–19 行在 `ready_s`、`done_s`、`ack` 都对上时才更新 `settings` 并翻转 `request`；`rtl/adc_capture.sv` 第 44–45 行、第 75 行在 `request_sync[4]` 追上 `accepted` 且不忙时才取 `config_stable` |

两条的源侧都在时钟沿上更新数据、隔至少一个目的域周期才可能被取用；最大延迟只保证数据比请求的下一拍先到。

**窗口监视器的定向用例。** 监视器按事件盯每个采样沿前 19 ns 到沿后 18 ns 的窗口，窗口两端也算在内。`fpga/sim/selftest_glitch.sv` 在 MISO 上打一个脉冲，`fpga/tools/selftest_glitch.tcl` 在一次 Vivado 会话里跑 13 个：11 个必须被抓到——`between`、`first`（首位）、`boundary`（字节边界）、`last`（末位）、`hold`、`tick`（单个时间步）、`unknown`（X）、`to_open`（窗口刚好打开）、`just_open`、`from_close`（窗口末端，由五次读数抓到）、`just_close`；2 个必须放行且数据不变——`before`（窗口打开前一个时间步）、`after`（窗口关闭后一个时间步）。判定只认日志里的字：抓到的要有监视器或读数的话和脉冲所在的比特，放行的要有“窗口内 0 次变化”和脉冲的记录。RTL 的 4 MHz、8 MHz 各一遍，布线后网表的 4 MHz、8 MHz × 慢角 MAX、快角 MIN 各一遍，每遍都是 11 个抓到、2 个放行（`proxmark3-port` 的 `./tools/pm3_tests.sh rtl`，日志 `FPGA_self-test_port.log`）。

**自检口范围判断的一处位错位，发现后没有改。** `rtl/selftest_port.sv` 第 137 行把长度的第 2、3 位与剩余空间的高两位相比：

```systemverilog
mid_lt<=rx_byte[2:1]<room[3:2];mid_eq<=rx_byte[2:1]==room[3:2];
```

`rx_byte` 是到来的长度字节，这里该用的是 `rx_byte[3:2]`。拿一份 20 笔范围探测的激励分别跑原文件和只改这一行的副本（同一份 `selftest_tb.sv`，Vivado 2025.2）：原文件 9 笔判对、6 笔界内被拒（(4089,7)、(4090,6)、(4092,4)、(4093,3)、(4093,2)、(4094,2)）、4 笔越界被放行并回出回绕的数据（(4090,10)、(4094,8)、(4094,9)、(4095,8)）；改后 20 笔全对。

**经固件走到哪一步，两个方向不同。** 越界被放行这一边走不到：`CMD_SI2_FPGA_TEST` 先在软件里判范围，越界请求不上总线。界内被错拒这一边走得到：读 offset 4089、length 7 这样的合法请求会从口里拿到越界标志和全零，固件回 `RANGE`（`PM3_EINVARG`）而不是数据。失败的方向是安全的——它拒绝，不给出错的数据；默认用法（整段 4096 字节的 FILL_READ，首字节、末字节）也不受影响。既有 29 笔清单里的六笔越界请求都判对。两版位流是只读基线，没有动，这里记下改法，是否重做位流由评审决定。证据在 `D:/360Downloads/.pm3-si2-build/item3/si2_fix_check/`（`orig2/`、`fixed2/` 的轨迹，`range_judge.py`，`stimulus2.txt`）。SI3 的帧端口用的是正确的位。

在已激活的 nRF Connect SDK v3.4.1 环境，由仓库根目录运行

```sh
west build --no-sysbuild -b pm3_card_s1f/nrf52840 -d build/nrf firmware/nrf52-bringup
```

该应用沿用 S1F 板名，负责电源时序、模拟输入选择及 ADC 许可。SI2 台架将 FPGA 的 D13 用作 `AFE_PERMIT`，可在移植 MCU 与 FPGA 的通信协议时对照 [pins.xdc](fpga/pins.xdc) 和 [SI2 网表](verification/si2/netlist.json)。

## PM3-Card-SI3

SI3（R9B）使用 XC7S15 和 v2 帧端口。FPGA 以 40 MS/s 采集 16,384 字节，nRF 以 4 MHz SPI 分四块读回。留档的慢角门级整帧与输入逐字节一致。输入时序预算加严 13% 时，八条线最差建立余量 +0.052 ns、保持余量 +0.676 ns；加严 14% 时建立时序失败。仿真由测试台驱动 D13，固件上电默认将它拉低。实板采集待验证。位流留有 4 条 REQP-1839 告警。[协议、时序与复跑命令](fpga/si3/README.md) · [实现报告和位流](fpga/si3/prebuilt)

## 验证边界

台架位流 `fpga/prebuilt/adc27.bit` 的最终实现建立余量为 1.239 ns，最差保持余量为 0.081 ns；带数字自检口的对照 A `adc27_selftest.bit` 是 0.879 ns / 0.073 ns，本轮的 B `adc27_selftest_b.bit` 是 1.090 ns / 0.067 ns，计回 1.05 ns 的附加不确定度后 A 为 −0.171 ns、B 为 +0.040 ns。采集输入到 `pad_sample` 的余量 B 为 1.305 ns（A 1.301 ns）。快慢两角的布线延迟仿真各对比了 2,036 个留出采样字。B 的布线网表在 4 MHz 与 8 MHz 下各跑了慢角的 MAX 列和快角的 MIN 列，短清单 20 笔事务、257 个数据字节逐字节一致，门级时序检查只在同步器第一级有报告。LF 五频四档的 20 个工作点均有独立的 SPICE 输入文件。首板优先检查 1.0 V 核心轨的动态最低电压、500 kHz 实际匹配点、发射时的 ADC 噪声和裸板温升。测量条件与模型假设见 [首板复核](docs/首板复核.txt)。

上游软件移植使用提交 `1f335b40a3338ca4567fcd17221f04f689485c0c` 作为对照。原 Proxmark3 的电路图与 PCB 保存在上游的硬件参考目录。[上游源码](https://github.com/RfidResearchGroup/proxmark3/tree/1f335b40a3338ca4567fcd17221f04f689485c0c) · [原版硬件参考](https://github.com/RfidResearchGroup/proxmark3/tree/1f335b40a3338ca4567fcd17221f04f689485c0c/doc/original_proxmark3)
