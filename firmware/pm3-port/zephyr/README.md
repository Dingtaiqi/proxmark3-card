# PM3 Card S1 SI2 软件移植

nRF52840 + XC7S15-1FTGB196C 板 **PM3-Card-S1-SI2** 上的 Proxmark3 设备端。
本目录是独立板级目标，不改树内任何共享文件；上游其它硬件目标的构建不受影响。

当前进度（全部是无板验证，可在本机复现）：

* 客户端握手、版本查询、已知数据回读。
* 数字域上电时序（CORE_PG 经 P0.05/AIN3 采样）、FPGA 从串配置，以及两者的故障回归。
* FPGA 数字自检口：一段逐字节可核对的测试数据，经原有 SPI 引脚进入 BigBuf，再由 PM3 的
  `CMD_DOWNLOAD_BIGBUF` 下载回 PC。事务层已对 **Vivado 仿真器里的真实 RTL** 逐字节核对。
* PM3-Card-SI3 的帧端口（同一份固件按线上版本识别）：`CMD_SI3_FRAME` 采一帧 40 MS/s 共 16384 字节，
  分四块读回，主机独立生成期望值逐字节核对。事务层对 SI3 的 RTL 与布线后网表的轨迹重放通过，
  设备仿真与主机 harness 走 TCP 和 com0com 串口对通过（见“PM3-Card-SI3 的帧端口与帧命令”）。

RF 采样、五频切换未开始。本阶段没有任何路径会打开模拟电源或抬高 `AFE_PERMIT`。

## 目录

| 路径 | 内容 |
|---|---|
| `cmake/PM3Version.cmake` | 生成 `version_pm3.c`，算法与 `tools/mkversion.sh` 相同 |
| `cmake/PM3DeviceSources.cmake` | 设备协议核的源文件列表，固件与回环共用 |
| `cmake/PM3FpgaImage.cmake` | 把 Xilinx `.bit` 文件变成固件里的数组 |
| `pm3_card_s1_si2/src/` | 协议核与固件 |
| `pm3_card_s1_si2/boards/` | 板定义，`zephyr,user` 节点含全部已核对引脚，`spi1` 为自检口 |
| `pm3_card_s1_si2/dts/bindings/` | 自检口设备的绑定 |
| `pm3_card_s1_si2/tests/host/` | 无板回环、RTL 轨迹的激励与核对工具；`run_si3.py` 是 SI3 帧路径的入口 |
| `pm3_card_s1_si2/build.py` | 用本机 nRF Connect SDK 构建固件 |

`src/` 分两层。与硬件无关的部分由固件和回环共同编译：

| 文件 | 作用 |
|---|---|
| `pm3_transport.h` | 主机与设备之间的字节流接口（板上为 USB CDC，回环为 TCP） |
| `pm3_usb.c` | 用一个 `pm3_transport_t` 实现上游 `usb_cdc_apis`，使 `armsrc/cmd.c` 原样运行 |
| `pm3_bigbuf.c`、`pm3_testdata.h` | BigBuf 及开机即载入的已知测试块（头 + xorshift32 载荷 + CRC32） |
| `pm3_core.c` | 命令分发，应答方式参照 `armsrc/appmain.c` 的 `PacketReceived()` |
| `pm3_power.c` | 数字域的上电时序，状态机与 SI1 ADC 台架的 `power_sequence.c` 相同 |
| `pm3_fpga.c` | `.bit` 头解析与从串配置 |
| `pm3_fpga_spi.c` | 自检口（版本 1）与帧端口（版本 2）的事务层：固件、设备仿真、两套轨迹核对共用同一份；按线上应答识别端口 |
| `pm3_fpga_testsrc.c` | 测试源算法，主机据此知道应当读回什么 |
| `pm3_si2_cmds.h` | 0x0190–0x0193 的命令号、请求与应答结构（0x0193 是帧命令） |
| `upstream_cmd.c`、`upstream_commonutil.c` | 从树内原样编译 `armsrc/cmd.c`、`common/commonutil.c` |

固件独有的部分：`usb_cdc_zephyr.c`（Zephyr USB 设备栈上的 CDC ACM 传输）、
`board_nrf52840.c`（`pm3_board.h` 钩子的 nRF 实现）、`main.c`。

## 构建

```
cd zephyr/pm3_card_s1_si2
python build.py                      # 不带位流
python build.py --bitstream FILE.bit # 嵌入 Xilinx .bit
# 本轮用的位流（自检口 B 版）：--bitstream D:/360Downloads/promark3.5/proxmark3-card/fpga/prebuilt/adc27_selftest_b.bit
```

默认输出在 `D:/360Downloads/.pm3-si2-build/firmware`，不落在源码树内。三种构建均零告警：
不带位流 FLASH 68560 B（6.54%），RAM 62856 B（23.98%）；嵌入对照位流 `adc27_selftest.bit` 时 FLASH 349528 B（33.33%），
嵌入本轮的 `adc27_selftest_b.bit` 时 FLASH 380676 B（36.30%），RAM 相同（上一轮的数）。加上帧命令后，2026-12-06 从空目录
全新构建嵌入 `adc27_selftest_b.bit` 的固件：退出 0，日志里没有一条 warning，FLASH **382340 B（36.46%）**，RAM 相同
（`D:/360Downloads/.pm3-si2-build/firmware-build-r54.log`，产物在 `firmware-r54/`）；嵌入 SI3 位流 `si3_frame.bit`
（`fpga/si3` 在 13 % guard 下的构建，234369 字节）的固件同样从空目录全新构建：退出 0，没有一条 warning，FLASH
**304612 B（29.05%）**，RAM 相同（`firmware-build-r54-si3.log`，产物在 `firmware-r54-si3/`）。2026-12-07 复核修改（容量按线上原始的 KB 数判断、帧端口上不留旧帧）之后，两种固件又各从空目录
全新构建一次：退出 0，没有一条编译器 warning，FLASH **382356 B（36.46%）** 与 **304628 B（29.05%）**，各比修改前
多 16 字节，RAM 相同（`firmware-build-r55.log`、`firmware-build-r55-si3.log`，产物在 `firmware-r55/`、
`firmware-r55-si3/`）。两轮的日志里各有一行设备树提示 `unknown vendor prefix 'pm3'`，是板级 dts 自己的
compatible，不是编译器 warning。不带位流与嵌入对照位流 `adc27_selftest.bit` 的两种构建本轮没有重编。两份自检位流都带数字自检口；
`fpga/prebuilt/adc27.bit` 是原台架位流，没有改。

不带位流时 `CMD_SI2_FPGA_LOAD` 回 `PM3_ENOTIMPL`，其余功能相同。`.bit` 头按 Vivado 2025.2 的
格式解析：13 个魔术字节，`a`–`d` 字段各为键 + 2 字节长度，`e` 字段为键 + **4 字节**大端长度，
其后是数据。已对照卡仓 `fpga/prebuilt/adc27.bit`（135 + 0x42F74 字节）、`adc27_selftest.bit`（135 + 0x448EC，共 280947 字节）
和 `adc27_selftest_b.bit`（135 + 0x4C298，共 312095 字节）。

## 回环

```
./tools/pm3_tests.sh loopback
./tools/pm3_tests.sh rtl
./tools/pm3_tests.sh board
./tools/pm3_tests.sh si3
python zephyr/pm3_card_s1_si2/tests/host/run_loopback.py [--mode NAME]...
python zephyr/pm3_card_s1_si2/tests/host/run_loopback.py --rtl [--gate DIR]
python zephyr/pm3_card_s1_si2/tests/host/run_loopback.py --serial
python zephyr/pm3_card_s1_si2/tests/host/run_si3.py [--traces DIR] [--netlist DIR] [--only STAGE]...
# 同一个入口再走布线后网表：DIR 是卡仓 build.tcl 的输出目录（post.v、slow.sdf、fast.sdf、cdc.rpt）
PM3_GATE_NETLIST=DIR ./tools/pm3_tests.sh rtl
# SI3：复用与本 RTL 一致的轨迹和网表，不再跑仿真与构建
PM3_SI3_TRACES=轨迹目录 PM3_SI3_NETLIST=网表目录 ./tools/pm3_tests.sh si3
```

`run_loopback.py` 的退出码：0 通过，1 一项检查失败（设备、RTL、板级工具或门级时序检查），
2 缺东西（参数、编译器、Vivado、卡仓的 RTL、网表目录——什么都没跑或无法判定），3 测试自身失序
（有输出却没有判定行、比较器异常退出、损坏的轨迹被当成好的）。`run_si3.py` 相同：2 是**没有测**
（含轨迹与当前 RTL 或测试台的指纹不符），`--only` 没选的阶段写明 `SKIPPED by request`。

**本项目四个入口的判定比上游的 `CheckExecute` 严**：`CheckStrict` 同时要求子进程退出 0 **且**
输出的最后一行就是完整的成功标记（`loopback: 35 of 35 modes passed`、`rtl self-test: PASS`、
`board self-test over serial: PASS`、`si3 frame path: PASS`，后两者在没有虚拟串口时接受各自的
`NOT TESTED` 行并标 `BOUNDARY`）。
只打印成功标记而退出非 0 的命令会被判失败；上游其余目标仍用 `CheckExecute`，语义不变。
判定器自己先过自检：伪造的“退出 1 + 通过行”、`0xC0000005` 崩溃、比较器打不开文件、不存在的网表目录、
没有构建产物的目录，都要被认作框架错误；真正损坏一个字节的轨迹要恰好报 1 处不同、退出 1。

`pm3_device_sim` 把同一份协议核挂在 TCP 端口上，`pm3_client_harness` 编译上游
`client/src/comms.c`、`uart/uart_win32.c`、`uart_common.c`、`ringbuffer.c` 原文件，
按 `proxmark3.c`、`cmdhw.c` 的用法驱动它们。共 **35 个模式、3849 项检查**，全部通过
（2026-12-05，Vivado 目标另计）。每个模式是一轮完整的握手指令序列。

链路故障 6 个，每个之后都在健康模型上再走一遍电源、配置和自检口：

| 模式 | 链路上做了什么 | 期望 |
|---|---|---|
| clean | 原样 | 全部通过 |
| segment | 应答按 64 字节分片，每条命令中途暂停 | 设备按帧间隙等待并拼回整帧 |
| truncate | 本次上电的第 2 条 CMD_PING 被截半 | 设备不回包、记一条帧错误，下一条命令正常 |
| badcrc | 第 2 条 CMD_PING 带 CRC 且不匹配 | 同上 |
| corrupt | 每次下载的第 2 块翻转 1 字节 | 主机侧对比测试块、FPGA 测试源与头内 CRC32 能发现 |
| test_drop | 本次上电第 1 条 `CMD_SI2_FPGA_TEST` 的应答丢失 | 客户端等 500 ms 放弃，设备仍在，命令重发成功 |

硬件场景 28 个，由 `loopback_scenario.h` 命名，只跑电源、配置和自检口：

| 组 | 场景 | 覆盖什么 |
|---|---|---|
| 电源 | `pg_timeout` `prebiased` `adc` `gpio` | CORE_PG 始终不到、上电前已有电压、AIN3 读失败、使能脚不跟随；四者都回到全关 |
| 配置 | `pg_lost_in_load` `fpga_gpio` `init_stuck` `init_stuck_low` `init_slow` `init_drop` `done_stuck` `done_never` | 配置中途掉电、引脚驱动失败、INIT_B 不先落下、存储清除超时、中途落下（CRC 错）、DONE 事先为高、数据发完 DONE 不来 |
| 镜像 | `image_none` `image_cut_file` `image_cut_data` | 没有位流、文件头被截、数据段短 1000 字节 |
| 上电时序 | `pg_early` `pg_ramp_2ms` `pg_late` `pg_too_late` `pg_timeout_once` `pg_sag_once` | 见下一节 |
| 自检口 | `spi_silent` `spi_not_running` `spi_no_data` `spi_fill_stuck` `spi_header` `spi_range` `spi_flip` | 总线上没有应答、时钟不稳、突发结束却没有数据标志、突发不结束、应答与请求对不上、越界请求、每次读错 1 字节 |

另有一个链路故障 `usb_drop`：FPGA 配置途中主机消失，设备照常配完，重连后读到 1 次配置完成。

每个场景都记录：EN 引脚读数、软件推断的阶段、CORE_PG 的实际采样值（三者分开）、发出的字节数、
失败后把电源关掉再开一次所得到的结果，以及 MCU 复位后的结果。

### 上电时序在虚拟时钟上

设备仿真里的时间是“主机实际时间 + 固件请求过的等待”。CORE_PG 的 AIN3 读数按这个时间变化，
所以 40 ms 的超时、3 次连续合格读数和 5 ms 一档的等待都能在确定的位置被走到：

| 场景 | CORE_PG | 结果 |
|---|---|---|
| 默认（`ok` 等） | 上电后很快到位 | 约 2 ms 进入窗口，READY 约 22 ms |
| `pg_early` | 立即 | 约 2 ms / 22 ms |
| `pg_ramp_2ms` | TPS62140 候选：2.118 ms 爬升，2.248 ms 过 0.8 V | 约 4 ms / 22 ms，只作测试输入 |
| `pg_late` | 33.9 ms 才到 | 34 ms 进窗口，50 ms 就绪；首次 CCLK 在合格后 17 ms |
| `pg_too_late` | 36 ms 才到 | 40 ms 超时，轨全关，没有任何配置时钟 |
| `pg_timeout` | 始终不到 | 超时 |
| `pg_timeout_once` | 第一次不到，第二次到 | 首次失败，关电重开可重试成功 |
| `pg_sag_once` | 首个 CCLK 后 500 µs 掉一次 | 首次配置在 512 字节处 `POWER_LOST`，重试成功 |

每个有配置时钟的场景都核对“首个 CCLK 相对 CORE_PG 合格时刻”：时序保证不少于 15 ms
（3 次读数 + AUX 5 ms + IO 5 ms），实测值里另含主机所花的时间。约 2.1 ms 的候选电源爬升
**不用于缩短**固件的等待时间。U12 的候选接法只有 `IO_ENABLE`，没有可供软件读取的 IO_PG。

### 真实 RTL 的核对

用到真实硬件模型的测试有两个：`./tools/pm3_tests.sh rtl`（自检口，本节）和 `./tools/pm3_tests.sh si3`（SI3 的帧路径，见后文）。
自检口这一项里，主机按 nRF52840 的 SPIM 建模
（[PS v1.1 §6.25.7.1](https://docs.nordicsemi.com/r/bundle/ps_nrf52840/page/spim.html)）：
1. `pm3_spi_trace stimulate` 让固件的事务层对 SPI 契约的 C 模型发出 29 笔固定事务，写下 MOSI 上的每个字节。
2. `fpga/tools/selftest_sim.tcl`（卡仓）用 Vivado 2025.2 的 XSim 编译 `adc27_top`，`selftest_tb.sv` 以模式 0
   把激励送进顶层，逐位记录 MOSI 和 MISO。速率两档：首板的 **4 MHz**，以及 SPIM 上限的 8 MHz（压力测试）。
   MOSI 在下降沿后 59 ns（tSPIM,VMO）才变化；SCK 对 FPGA 的快时钟是异步的，相位按快时钟周期的八分之一逐笔移动，
   八个相位每轮都一样；每个采样沿检查 MISO 在沿前 19 ns、沿后 18 ns 的窗口里稳定，窗口里共读五次，首位、
   字节边界和 CS_N 收尾前的最后一比特都在内。
3. `pm3_spi_trace check` 读回轨迹：MOSI 必须等于事务层发的，MISO 交给同一事务层，数据与测试源逐字节比较。
4. 判定器先过自检（六种情形，见上），再损坏一笔的第一个数据字节，核对必须恰好报 1 处不同、退出 1。

| 速率与模型 | 轨迹 | MISO 在下降沿后多久变化 | 主机窗口的最小余量 |
|---|---|---|---|
| 4 MHz，RTL | 29 笔 / 36667 字节 / 0 处不同 | 18.4–32.3 ns | 73.7 ns |
| 8 MHz，RTL | 29 笔 / 36667 字节 / 0 处不同 | 18.4–32.3 ns | 11.2 ns |
| 4 MHz，布线后网表，慢角 SDF 的 **MAX** 列 | 20 笔 / 257 字节 / 0 处不同 | 26.8–40.6 ns | 65.4 ns |
| 4 MHz，布线后网表，快角 SDF 的 **MIN** 列 | 20 笔 / 257 字节 / 0 处不同 | 21.9–35.7 ns | 70.3 ns |
| 8 MHz，布线后网表，慢角 MAX 列，压力测试 | 20 笔 / 257 字节 / 0 处不同 | 26.8–40.6 ns | 2.9 ns |
| 8 MHz，布线后网表，快角 MIN 列，压力测试 | 20 笔 / 257 字节 / 0 处不同 | 21.9–35.6 ns | 7.9 ns |

RTL 的 29 笔事务覆盖首字节、末字节、跨下载块边界、非对齐地址、整段重复读、第二次突发、越界请求
（末字节再多 1、长度为 0、长度 4097 与 8191、地址 4096）以及“恰好整段”的 (0, 4096) 与 (1, 4095)。
网表只跑工具的短清单（`--short`，20 笔、363 字节）：每种事务都有，字节很少。

单元模型的时序检查按实例汇总，每一行是一次网表仿真里 `xsim.log` 的报告条数（建立、保持各算一条）：

| 网表仿真 | `sck_sync_reg[0]` | `mosi_sync_reg[0]` | `cs_sync_reg[0]` | 合计 | 其余实例 |
|---|---|---|---|---|---|
| 4 MHz，慢角 MAX 列 | 496 | 6 | 6 | 508 | 0 |
| 4 MHz，快角 MIN 列 | 186 | 5 | 2 | 193 | 0 |
| 8 MHz，慢角 MAX 列 | 511 | 4 | 4 | 519 | 0 |
| 8 MHz，快角 MIN 列 | 182 | 2 | 1 | 185 | 0 |

**时序预算**（SDF 的 IBUF / OBUF 延迟已含在量到的 MISO 变化时刻里，不另扣除；板上的走线延迟单列）：

| 方向 | 主机一侧（PS v1.1） | 从机一侧（仿真） | 4 MHz | 8 MHz |
|---|---|---|---|---|
| MISO 建立 | 采样沿前 19 ns 稳定 | 下降沿后最晚 40.6 ns 才更新（慢角） | 125 − 19 − 40.6 = 65.4 ns，再减 SCK 与 MISO 两段走线 | 62.5 − 19 − 40.6 = 2.9 ns，再减走线 |
| MISO 保持 | 采样沿后 18 ns 内不变 | 最早在下一个下降沿后 21.9 ns 才变（快角） | 125 + 21.9 − 18 = 128.9 ns | 62.5 + 21.9 − 18 = 66.4 ns |
| MOSI 建立 | 下降沿后 59 ns 有效 | 在上升沿之后 0–4.61 ns 内的一个快时钟沿采样 | 125 − 59 = 66 ns，再减走线偏斜 | 62.5 − 59 = 3.5 ns，再减偏斜 |
| MOSI 保持 | 上升沿后 20 ns 内不变 | 最晚在上升沿后 4.61 ns 采完 | 不少于 15.4 ns | 不少于 15.4 ns |

所以 8 MHz 只是压力测试：扣掉走线之前 MISO 一侧只剩 2.9 ns，MOSI 一侧 3.5 ns，首板用 4 MHz。

仿真抓到并已修正的 RTL 缺陷：CS_N 与最后一个 SCK 下降沿同时到来时 FILL 丢失；移位寄存器在字节边界多移了 8 位；
预取指针写成了 `+2'b1`（等于 +1）；非对齐起始字节移位方向反了；flags 字节没有放在最高位；越界请求残留上次的
字内计数；应答逻辑到 32 位移位寄存器的组合路径过长。本轮为时序又改了控制逻辑（见“FPGA 实现结果”），
行为仿真的轨迹在新旧实现上逐字节相同。

**布线后的网表也走一遍**：`PM3_GATE_NETLIST=DIR ./tools/pm3_tests.sh rtl`，DIR 是卡仓 `build.tcl` 的输出目录。
`fpga/tools/selftest_gate.tcl` 让同一个测试台驱动 `post.v`，带延迟：慢角标注 `slow.sdf` 的 **MAX** 列（最晚的 MISO），
快角标注 `fast.sdf` 的 **MIN** 列（最早的 MISO），TYP 列没有用。带延迟的网表仿真得很慢（每组 15–20 分钟）。

* 网表里触发器带 `XON="FALSE"`：建立/保持检查只报告，不注入亚稳态的 X。
* **同步器第一级的警告按实例汇总，其余位置的时序违例让测试失败。** 第一级的名单取自 `cdc.rpt`：异步输入落在
  快时钟沿附近时 `sck_sync_reg[0]`、`mosi_sync_reg[0]`、`cs_sync_reg[0]` 报建立/保持违例是常态；
  任何别的实例报一条，脚本就以错误退出，入口判失败。
* **带斜杠的实例名**：实现工具给一部分后加的单元起的名字里带斜杠（本网表 30 个）。XSim 2025.2 对这种实例引脚上的
  互连延迟不标注，却仍报告标注成功，它们的输出在仿真里早约 1.7 ns 翻转。这个网表第一次跑门级时，BRAM 的 ENBWREN
  因此报了近两百条保持违例，测试按规则判了失败（退出 1）。脚本现在在工作目录的网表与 SDF 副本里给这些实例
  换成普通名，两份一致，原文件不动；改名后只剩同步器第一级的报告。
* 预编译的 `unisims_ver` 不认网表给的 `XON` 参数，MMCM 模型也没有时序检查：脚本把用到的单元连同 MMCM 从本机
  UNISIM 源码以 `XIL_TIMING` 编进 `unisims_time` 库。

**覆盖范围的标注**

* 两端都是模型的部分：设备仿真里的引脚、轨、CORE_PG 读数和配置口（`device_model.c`），以及 SPI 契约的 C 模型
  （`fpga_spi_model.c`）。数字都是假设，不是测量。
* 两端都是真实源码的部分：设备协议核、电源时序、配置逻辑、SPI 事务层、命令处理；上游客户端的 `comms.c` 与 uart 后端。
* 没有执行的部分：`board_nrf52840.c` 里 Zephyr 的 GPIO、SAADC、SPIM 调用，以及 nRF 侧的快速移位输出。
* 仿真的边界：测试台给出的是 PS 的数字（MOSI 的 59 ns、MISO 的 19 / 18 ns 窗口），不是 nRF SPIM 的电路模型；
  没有板上的走线延迟、没有串扰和过冲，也不模拟亚稳态。CS_N 到首个 SCK 的间隔 500 ns 是测试台的假设。
  门级的延迟来自 SDF（慢角、快角的**估计值**，不是测量），MMCM 锁定按模型的时间。
* 8 MHz 只在仿真里过：预算里扣掉走线之前只剩 2.9 ns，能否在板上工作必须实测。

### 首板串口数字自检入口

`pm3_board_selftest.exe COM7` 是首板上直接运行的一条命令。它**只打开用户点名的 COM 口**，不搜索、不枚举、
不碰别的设备；串口后端、协议和 BigBuf 下载都是树内客户端的原文件（`uart_win32.c`、`comms.c`、
`GetFromDevice`），与回环 harness 编的是同一份。源码 `tests/host/tools/board_selftest.c`。

```
# 主机测试工具一次编出（设备仿真、客户端 harness、轨迹核对、板级自检）
cmake -G Ninja -S upstream/proxmark3-port/zephyr/pm3_card_s1_si2/tests/host -B D:/pm3-host \
      -DCMAKE_C_COMPILER=D:/LLVM/bin/clang.exe -DCMAKE_MAKE_PROGRAM=<ninja>
cmake --build D:/pm3-host
# 这次构建不是零告警：上游树内的 common/commonutil.c、client/src/comms.c、client/src/uart/uart_common.c、
# client/src/uart/uart_win32.c 在 clang-cl 下有 14 行告警（2026-12-07 的四份入口日志里数过），本目录自己的源文件没有
# 首板：换成设备管理器里的实际口号
D:/pm3-host/pm3_board_selftest.exe COM7
D:/pm3-host/pm3_board_selftest.exe COM7 --load     # 已有自检口应答时也重新配置 FPGA
```

真板上的构建要带固件实际使用的保持时间，主机回环构建里是缩短的 3 s：
`-DPM3_POWER_HOLD_MS=30000`（默认 3000）。

命令依次做：握手（`CMD_PING` 回显、`CMD_CAPABILITIES`）→ 确认板型（`CMD_VERSION` 的 `Board……` 行是
`PM3-Card-S1-SI2`，或它的上电命令能应答）→ 检查 AFE 与发射全关（一整份 `CMD_STATUS` 回读，见下；否则关
数字域再读）→ `CMD_SI2_POWER 1`，等到 READY，核对轨与使能读数、CORE_PG 在 970–1030 mV → 读自检口状态
确认位流（不行就 `CMD_SI2_FPGA_LOAD` 后再确认）→ FILL 读回 4096 字节，用 `GetFromDevice(BIG_BUF)` 下载，
与本机算的测试源逐字节比较 → 数字域还开着时再读一整份 `CMD_STATUS`，AFE 使能和 permit 必须是 0（自检
期间没有开过前端）→ `CMD_SI2_POWER 0`，读回阶段、使能掩码和引脚。数字域保持沿用固件的 30 s 超时：一步用掉
其中三分之二就显式再发一次上电请求并打印说明，普通查询不续时。全程不发任何 RF 命令，不请求 AFE 轨。

| 退出码 | 含义 |
|---|---|
| 0 | 通过。末行 `pm3_board_selftest: PASS, exit 0: COMx, the 4096 bytes of burst N are the test source, the digital domain is off` |
| 1 | 读回的字节不是测试源。打印 `first mismatch at buffer offset N (0xN): expected 0xNN, read 0xNN` |
| 2 | 参数：只接受 COM 口名（可带 `\\.\` 前缀） |
| 3 | Windows 没有这个名字的口：没有板，或没有驱动。`pm3_board_selftest: FAIL, exit 3: no board on COMx, nothing was opened` |
| 4 | 口存在但打不开：被别的程序占用 |
| 5 | 口打开了但握手不应答：不是 PM3，或固件没在跑 |
| 6 | 有应答，但不是这块板的固件（含第一条 `CMD_STATUS` 就无应答） |
| 7 | 数字域没有就绪 |
| 8 | 位流没有加载，或自检口不应答 |
| 9 | 自检口命令失败 |
| 10 | 关电命令或其报告没有应答、链路已断：**关电未确认**，如实打印 `digital domain off: NOT CONFIRMED` |
| 11 | 板还在应答、读数有效，但数字域没有关：使能引脚为 1，或阶段与关电请求/报告不一致 |
| 12 | AFE permit 读到 1：数字域开着时，或关电之后 |
| 13 | `CMD_STATUS` 的回答不是一整份有效状态（缺行、读数冲突、电平未知、无应答、断链）：**关电未确认**，打印 `digital domain off: NOT CONFIRMED, <原因>` |

能通信的每条失败路径都主动关数字域并读回；链路先断时如实报告未确认关电。末行对 10 和 13 写
`the power-off is NOT CONFIRMED`，对 11 和 12 写 `the digital domain is not off`，不混用。

**关电确认只认本次查询的一整份回答。** 每次读回先清空日志缓存（`stub_log_clear`），再发 `CMD_STATUS`，
只判读这之后收到的行（`stub_log_text`）；更早的查询打印过什么不在其中。一份有效回答要同时含下面三行，
并且互相对得上：

| 状态行 | 读出的量 | 来源与用途 |
|---|---|---|
| `Digital.... stage %s, rails 0x%02x (software); EN pins 0x%02x (read back); CORE_PG %d mV` | 阶段、软件轨、EN 掩码 | 与 `CMD_SI2_POWER` 报告的结构化字段（`stage`、`rails`、`pins`）同源，**复用**；两者必须一致，阶段还要等于关电前报告的 `OFF` |
| `EN pins.... SYS %d AUX %d IO %d AFE %d` | 四根使能引脚各自的电平 | **只能从状态行读**。掩码把读取失败的引脚记成 0，这一行才给读数本身；负数 = 电平未知，不算关 |
| `AFE........ permit %d` | AFE permit | **只能从状态行读**，没有任何应答结构携带它 |

以下任一情况都不是“关”：缺其中一行；同一份回答里某行出现两次、或打印结束后还有状态行（多次回答混在
一起）；`Digital` 的掩码与 `EN pins` 的读数对不上；任一值为负；`CMD_STATUS` 无应答或状态不是 0。这些退出 13，
只打印 `digital domain off: NOT CONFIRMED, <原因>`；permit 读到 1 退出 12；引脚为 1 或阶段不是 OFF 退出 11。
成功措辞 `digital domain off: stage OFF, every enable pin and the AFE permit read 0 in one answer of
CMD_STATUS` 只在确认之后打印。每次读回都先打印本次查询的值：`read back from this answer of CMD_STATUS: …`
及其下一行（阶段、掩码、四根引脚、permit），再给判定。

修复前 `analog_off()` 用 `stub_log_contains` 在**全部历史缓存**里找两行字面量，两条状态行可以来自不同的
轮询：设备第 1、2 次 `CMD_STATUS` 报 permit 0、第 3 次报 `permit 1, status snapshot 3` 时，旧工具照打
成功措辞并以退出 0 结束。同一处顺手修了 `selftest_bitstream()`：自检口状态查询没有取得应答时，原来仍把
未初始化的 `reply` 交给 `print_test()`，打出一条全 0 的假状态行；现在打印“无应答或长度不对”后再去加载。

**无板时的串口传输测试**：本机只有 com0com 的虚拟串口对，没有真实 USB 串口。`./tools/pm3_tests.sh board`
让设备仿真占住虚拟对的一端（`--serial COMn`），工具经上游 `uart_win32.c` 从另一端跑完整流程，18 种情形
（原 10 种 + 关电确认 8 种）。每个用例同时核对退出码与**末行判词**（`pm3_board_selftest: PASS, exit 0` /
`FAIL, exit N`）；判失败的关电用例还要求输出里**没有**成功措辞：

| 情形 | 期望 |
|---|---|
| 正常 | 退出 0 |
| 自检口每次读错 1 字节 | 退出 1，`first mismatch at buffer offset 2048 (0x800): expected 0x35, read 0x6F` |
| 配置命令停顿 2.5 s | 退出 0，打印续时说明 |
| 自检命令一到设备就消失 | 退出 10，未确认关电 |
| `pg_timeout` | 退出 7 |
| `image_none` | 退出 8 |
| 应答自称别的板 | 退出 6 |
| 不存在的口 | 退出 3 |
| 被占用的口 | 退出 4 |
| 链路静默 | 退出 5 |
| AFE permit 第 3 次 `CMD_STATUS` 起为 1（`--permit 0,0,1+`） | 退出 12，`digital domain off: the AFE permit reads 1 after the request` |
| 第 2 次起状态行没有 AFE 行（`--status-lines no-afe-late`） | 退出 13，`digital domain off: NOT CONFIRMED, no AFE line` |
| 奇数次只有 EN pins 行、偶数次只有 AFE 行（`--status-lines half`） | 退出 13，`at the start no AFE line` |
| 固件 EN 掩码 0x08 而引脚全 0（`--mask-or 8`） | 退出 13，`the firmware's mask of the enables is 0x08, the pins read SYS 0 AUX 0 IO 0 AFE 0` |
| AFE 使能读取失败，行里是 -1（`--pin-fail afe`） | 退出 13，`the reading of AFE failed (-1): its level is unknown` |
| 关电确认用的那条 `CMD_STATUS` 3.5 s 不应答（`--stall 0x0108:3500:3`） | 退出 13，`the power-off is NOT CONFIRMED` |
| 关电确认用的那条 `CMD_STATUS` 一到设备就消失（`--vanish 0x0108:0:3`） | 退出 13，`digital domain off: NOT CONFIRMED` |
| 第 1 次 permit 1、关电后恢复 0（`--permit 1,0`） | 退出 0：以本次查询为准 |

2026-12-06：新工具 18 of 18，`./tools/pm3_tests.sh board` 退出 0（`D:/360Downloads/.pm3-si2-build/final-reports/item1/`）。
加入帧命令之后，同一天 22:57 在最终的工作树上重跑：仍是 18 of 18，退出 0，其中“第 3 次 `CMD_STATUS` 起 permit 为 1”
退出 12、第 1 次 permit 1 之后恢复 0 退出 0（`D:/360Downloads/.pm3-si2-build/final-reports-si3/pm3_board_self-test_tool.log`）。
**同一组用例跑修复前的工具是 10 of 18**：上表第 11–13 行三个故障它都退出 0 并打印成功措辞。修复前后同一输入的
逐例日志（当前查询的值、判定、返回码）在 `D:/360Downloads/.pm3-si2-build/item1/`：`before_after.txt`、
`before/`、`after/`、`regression_old_tool.log`。

**覆盖边界**：虚拟对上验证的是字节流、协议帧、超时和退出码。真实 USB CDC 枚举、Windows usbser 驱动、
460800 波特率下的实际误码、真板的 CORE_PG 读数、上电与配置时序都**没有验证**，属于“必须首板实测”。

### 线上格式只认 GCC 的布局

`pm3_cmd.h` 的两个 NG 前导是 `uint16_t length : 15; bool ng : 1;`。GCC（固件和上游客户端
的编译器）把它们排进同一个 16 位单元；带 MSVC ABI 的编译器给 `bool` 单独一字节，
每个 NG 帧多 1 字节。`pm3_core.c` 与 harness 用 `_Static_assert` 固定下列尺寸，任何编译器
下不符即编译失败：

| 结构 | 字节 |
|---|---|
| `PacketCommandNGPreamble` / `PacketResponseNGPreamble` | 8 / 10 |
| `PacketCommandOLD` / `PacketResponseOLD` | 544 / 544 |
| `capabilities_t` | 18 |
| NG 帧（`ON_DEVICE`，非 PM5） | 前导 + 624 + 2 |
| `pm3_si2_power_t` / `pm3_si2_fpga_t` | 7 / 10 |
| `pm3_si2_fpga_test_req_t` / `pm3_si2_fpga_test_t` | 6 / 10 |
| `pm3_frame_req_t` / `pm3_frame_t` | 6 / 24 |

### PM3-Card-SI3 的帧端口与帧命令

同一份固件支持 PM3-Card-S1-SI2 / SI2-CFG 的自检口和 PM3-Card-SI3（R9B）的帧端口，**靠线上协议区分**：
`fpga_spi_port()` 先发一次 NOP，`'P'`、`'M'` 之后是版本和缓冲的 KB 数。自检口是版本 1、4096 字节，
帧端口是版本 2、16384 字节。版本不是 1 或 2 回 `FPGA_SPI_VERSION`，容量与版本对不上回
`FPGA_SPI_CAPACITY`；两者和地址回显一起决定一次读是否可信。容量按线上**原始的 KB 数**判断，不先换成字节：
版本 2 报 80 KB 时，换成字节再截成 16 位正好是 16384，这样判断会把它当成合法的帧端口。

| `pm3_fpga_spi_result` | 什么时候 |
|---|---|
| `NO_ANSWER` | 应答里没有 `'P'`、`'M'`，或 status 低四位不为 0 |
| `VERSION` / `CAPACITY` | 线上的版本不认识 / 容量与版本不符 |
| `SHORT` | 传输函数没有送完全部字节 |
| `HEADER` | 应答的版本或地址回显与请求不符 |
| `NOT_RUNNING` / `REFUSED` / `TIMEOUT` | 口的时钟不稳 / 上一次 CAPTURE 被拒 / 等不到整帧 |
| `RANGE` | 请求超出端口自称的容量，或口的 flags 说越界 |
| `NO_FRAME` | 口里没有整帧（正在写，或上次 CANCEL 之后） |
| `FRAME_CHANGED` | 读到后面几块时，口报的帧号与第一块不同 |

版本 1 的三个老调用（`fpga_spi_status`、`fpga_spi_fill`、`fpga_spi_read*`）行为不变：遇到别的端口一律
`NO_ANSWER`，越界在下总线之前就拒，数据按零拷贝。

`CMD_SI3_FRAME`（0x0193）。请求 6 字节：`op`、`reserved`、`offset`、`length`（各 2 字节）。

| op | 做什么 |
|---|---|
| 0 STATUS | 只读一次口：应答里有版本、容量、状态字节、帧号。在自检口上也能用，主机靠它认板型 |
| 1 CAPTURE | 发 CAPTURE，轮询到整帧；应答里 `capture_us` 是从 CAPTURE 到看到整帧的时间 |
| 2 CANCEL | 发 CANCEL |
| 3 READ | `offset`、`length` 指定的一段进 BigBuf[0..length)，总线上一块至多 4096 字节 |
| 4 CAPTURE_READ | 先 CAPTURE，再读 |

应答 24 字节（`pm3_frame_t`），`reason` 是 `pm3_frame_error`，与上表一一对应。状态码：成功 0，
等不到整帧 `PM3_ETIMEOUT`，坏请求 / 数字域没就绪 / 越界 `PM3_EINVARG`，其余 `PM3_EIO`。

几条读的规则：

* **不交付拼接数据。** 一条 READ 命令分成几块，第二块起任何一块的帧号与第一块不同就回
  `FRAME_CHANGED`，整段清零，BigBuf 的有效字节记 0。任何失败都是整段清零。
* **旧帧留不下来。** 在帧端口上，STATUS 之外的每个 op 都把 BigBuf 的帧区（前 16384 字节）换成这一次的结果：
  整段读成就是读到的字节，后面补零，读得比一帧短时上一帧的其余部分不留在有效字节之后；CANCEL、等不到帧、
  读失败，以及只 CAPTURE 还没有读，都是全零，有效字节记 0。`CMD_DOWNLOAD_BIGBUF` 仍按 BigBuf 的总容量放行，
  SI2 的下载行为不变（整块可下载、`CMD_BUFF_CLEAR` 后下载得 0、断电后保留原有内容），所以旧帧要从缓冲里
  擦掉，只把有效长度记 0 是不够的。请求在识别出 SI3 端口之前就被拒时不动 BigBuf：坏参数、数字域没就绪、
  别的端口、第一次读状态就没有应答，返回实际的错误，原有内容连同有效字节一起保留，和 SI2 自检命令断电时
  的规矩一样。所以只给 FPGA 断电、nRF 仍在运行时，主机仍能取回最后一次成功采集的帧（首板调试可以先停掉
  采集电路再分析数据），断电时的 CANCEL 也保留这一帧；主机要丢弃本地数据用已有的 `CMD_BUFF_CLEAR`，它由
  nRF 执行，不看数字域。主机一侧只在本次采集成功时才把下载内容标为新帧。
* **容量参与界限。** `len` 为 0、大于一块，或 `addr + len` 超过端口自称的容量，在下总线之前回 `RANGE`。
* **等帧有上限。** 20 ms 或 4096 次轮询先到者为止。START_TEST 为低时转换器不走，约 1670 次轮询后
  `TIMEOUT`（模型时钟），随后读回 `NO_FRAME`。
* **别的端口不动 BigBuf。** 自检口上除 STATUS 外的 op 回 `VERSION`，没有字节上总线，BigBuf 原样。
* 命令自己不开电源：数字域没就绪回 `PM3_EINVARG` / NOT_POWERED。

**采样的许可没有动。** 位流要 START_TEST 为高才给转换器时钟，而这根线就是固件当作 `AFE_PERMIT`、
默认输出 0 的 D13。本轮的激励全部由测试给出：仿真器 `--stimulus` 只驱动模型的标志，RTL 测试台自己拉高
START_TEST。固件上板的许可策略待定，代码位置列在卡仓 `fpga/si3/README.md`。

测试分四层，`./tools/pm3_tests.sh si3` 一个入口（`tests/host/run_si3.py`）：

| 层 | 做什么 | 结果 |
|---|---|---|
| 单元，罐装 | `tools/si3_frame_probe.c` 自带应答总线：两种端口、版本 0x7F、六种容量不符（含版本 2 报 80 KB、版本 1 报 68 KB 这两个截成 16 位后恰好合法的，以及建在它们上面的 `fpga_spi_frame_capture` 与 `fpga_spi_status`）、无应答、截断（目标缓冲不动）、回显错一字节、无整帧、越界在总线前被拒、v1 调用不变、CAPTURE 的被拒 / 超时 / 成功脚本、整段读的成功 / 换帧清零 / 截断 / 末四字节 | 73 项通过 |
| 单元，轨迹 | 同一份 `pm3_fpga_spi.c` 对卡仓 RTL 与布线后网表的轨迹：逐笔按顺序重放（只在该笔 MOSI 与 RTL 看到的相同时才给出下一行应答），再按固件命令的顺序走一遍：读状态、CAPTURE、轮询、四块读。改坏一个数据字节的副本，轨迹核对和固件层的重放都必须失败并报出位置 | 8 条轨迹各 6 项，0 处不同 |
| 设备仿真与主机 | `sim/fpga_frame_model.c` 是帧端口的第二个 C 实现，按请求的**实际顺序**从自身状态应答；`harness/client_harness.c --frame` 在主机上独立生成台架的数字输入，下载 BigBuf 逐字节比对全部 16384 字节。走 TCP 与 com0com 虚拟串口对 | 八个用例，见下表 |
| 设计本身 | Vivado 2025.2：RTL 五次仿真、13 % guard 的构建与五个 guard 的 STA、布线后网表三次仿真。结果在卡仓 `fpga/si3/README.md` | 通过 |

| 用例 | 仿真器做什么 | 检查数 TCP / 串口 | 主机看到什么 |
|---|---|---|---|
| `whole` | 按状态应答 | 47 / 47 | 首字节、末字节、跨 4096 的 8 字节、整帧两遍、四块各自再读、重复请求得到同一块，短读之后有效字节以外全是 0；两块之后 CANCEL，第三块回 `NO_FRAME`，下载得全零；下一帧完整；整帧读成之后再 CANCEL，下载得全零、终止符报 0 有效 |
| `no_stimulus` | START_TEST 保持低 | 26 / 26 | CAPTURE 回 `ETIMEOUT`，读回 `NO_FRAME`，CANCEL 被接受，之后仍无帧 |
| `flip` | 总线上 4096 处错一字节 | 29 / 29 | 整帧恰好 1 处不同，位置 4096；按块读时是第二块的第 0 字节 |
| `swap` | 读第三块之前库里换成另一帧 | 30 / 30 | 一条命令里回 `FRAME_CHANGED`，BigBuf 全 0；一块一请求时第三块应答的帧号已变，与前面的块拼不成一帧 |
| `lost` | 第三块的命令一到就断链 | 25 / 28 | TCP：通信线程随链路停止；重连后端口仍在，下一帧完整。串口：com0com 不告诉对端，主机只等不到应答；重连时保持时间已过，重新配置后帧号从 1 起 |
| `stimulus_lost` | 一整帧读回之后，下一条帧命令起 START_TEST 拉低 | 21 / 21 | 下一次 CAPTURE 回 `ETIMEOUT`，下载得全零、终止符报 0 有效，读过的那一帧拿不回来；再读回 `NO_FRAME`，下载仍是全零 |
| `fpga_off` | 一整帧读回并逐字节核对之后，只关数字域，nRF 继续运行 | 32 / 32 | 四步：①整帧读回，16384 字节都是输入的；②关电后下载，每个字节与原帧一致，终止符报 16384 有效；③断电时 CANCEL 回 `NOT_POWERED`，再下载原帧和有效长度都在；④`CMD_BUFF_CLEAR` 后下载全零、终止符报 0 有效。关电之后端口的总线计数从零起，没有事务再上总线 |
| `si2_board` | 自检口在同一份固件后面 | 15 / 15 | STATUS 报版本 1、4096 字节；其余 op 回 `VERSION`，BigBuf 的 32768 有效字节没动；自检命令照常 |

每个用例还核对模型数出的总线事务（READ、CAPTURE、CANCEL、翻转、换帧的次数等于主机发出的次数）；
带激励的六个用例在中途读一次状态，AFE 使能与 permit 为低，全部用例在结束时关电并读回使能与 permit 全低。
帧命令块不发任何 RF 命令。

**采样时间和读出时间分开记。** 应答的 `capture_us` 与 `read_us` 是模型时钟上的数：一帧在 CAPTURE 后
410 µs 以上整帧，16384 字节经 SPI（4 MHz，每字节 2 µs）读出约 32.8 ms，约 499 kB/s，是采样时间
409.6 µs 的 80 倍。RTL 全量仿真的同一读法是 32.838 ms、498 933 字节每秒。**这是模型的数字，不是测量。**

2026-12-07 12:14：`./tools/pm3_tests.sh si3` 退出 0，用时 74 s（复用与本 RTL 一致的 8 条轨迹和 13 % 的网表）：罐装 73 项；
8 条轨迹各 6 项，改坏一字节的副本让轨迹核对和固件层重放都报失败；TCP 8 个用例 225 项，com0com（COM3 ↔ COM4）
8 个用例 228 项；DRC 与五个 guard 的 STA 与留档一致。整份输出在
`D:/360Downloads/.pm3-si2-build/final-reports-si3/si3_frame_path.log`。同一目录里 `loopback`（35 of 35）、
`board`（18 of 18）是随后在同一工作树上重跑的；`rtl`（退出 0，带布线后网表，56 分钟）的日志是 12:01 的，这个入口
只运行 `pm3_spi_trace`，不执行 harness，它执行的源文件此后没有改。

**覆盖边界**：虚拟串口对上验证的是字节流、协议帧、超时和退出码。FPGA 在板上是否按协议应答、START_TEST
怎么给高、ADC 时钟与数据线的实际时序，都**没有验证**，属于“必须首板实测”或待硬件决定。

本机只有 MSVC ABI 的 clang，回环构建因此生成一份仅把 `bool ng : 1` 改成 `uint16_t ng : 1`
的 `pm3_cmd.h` 放进构建目录；该写法在两种 ABI 下布局相同。

## 协议链路

握手、版本、回读涉及的命令，以及它们在这一步的设备端行为：

| 命令 | 值 | 客户端调用处 | 设备端（`pm3_core.c`） |
|---|---|---|---|
| CMD_PING | 0x0109 | `TestProxmark()`、`hw ping` | 原样回显载荷 |
| CMD_CAPABILITIES | 0x0112 | `TestProxmark()` | 版本 13；只报 USB、BigBuf 大小，全部 RF/flash/智能卡/PM5 标志为 0 |
| CMD_VERSION | 0x0107 | `hw version` | 版本串（OS 行含 armsrc 哈希、板名/MCU/FPGA）+ 闪存字节数 |
| CMD_MAIN_CHIP_UNIQUEID | 0x010C | `hw version` | `hwinfo` 的器件 ID |
| CMD_DOWNLOAD_BIGBUF | 0x0207 | `GetFromDevice(BIG_BUF)` | 越界回 `PM3_EINVARG`；否则按 620 字节分块 |
| CMD_DOWNLOADED_BIGBUF | 0x0208 | 同上（设备→主机） | 每块带 4 字节偏移头 |
| CMD_STATUS | 0x0108 | `hw status` | 若干条 `CMD_DEBUG_PRINT_STRING`，最后一条空 SUCCESS |
| CMD_HARDWARE_RESET | 0x0004 | `hw reset` | 先拉低许可，`usb_disable()` 后复位 MCU，无应答 |
| CMD_BUFF_CLEAR | 0x0105 | `cmddata.c`、`cmdhficlass.c` | BigBuf 清零，无应答 |
| CMD_HF_DROPFIELD | 0x0430 | 客户端的 `DropField()` 宏 | AFE_PERMIT 立即拉低，无应答 |
| CMD_DEVICE_INFO | 0x0000（OLD 帧） | `proxmark3.c` 启动探测、`flash.c` | `reply_old`：OS 映像在运行，无 bootrom 标志 |
| 其它 OLD 帧 | | bootrom 协议 | `CMD_NACK` |
| 未实现的 NG 命令 | | | `PM3_ENOTIMPL` |

与本阶段相关的三条板上命令（树内客户端没有调用者，命令号在 v4.23346 的命令表之上）：

| 命令 | 值 | 请求数据 | 应答数据 | 状态 |
|---|---|---|---|---|
| CMD_SI2_POWER | 0x0190 | 1 字节：0 关、1 开；不带数据只报告 | `pm3_si2_power_t`：阶段、软件请求的轨、EN 引脚读数、CORE_PG 采样值、耗时 | 结束在请求要的状态为 SUCCESS；`PM3_ETIMEOUT`（超时或仍在变化）；其余 `PM3_EIO` |
| CMD_SI2_FPGA_LOAD | 0x0191 | 无 | `pm3_si2_fpga_t`：已发字节、耗时、结束时 INIT_B 与 DONE | SUCCESS；`PM3_ENOTIMPL`（无位流）；`PM3_EINVARG`（未上电、坏镜像）；`PM3_ETIMEOUT`（INIT_B/DONE 超时）；其余 `PM3_EIO` |
| CMD_SI2_FPGA_TEST | 0x0192 | `pm3_si2_fpga_test_req_t`：op、保留 0、offset、length | `pm3_si2_fpga_test_t`：op、口状态字节、突发号、flags、offset、BigBuf 内字节数、耗时 | SUCCESS；`PM3_EINVARG`（未上电、坏请求、越界）；`PM3_ETIMEOUT`（突发不结束）；其余 `PM3_EIO` |

应答的 reason 是设备端的错误枚举（`pm3_power_error`、`pm3_fpga_error`、`pm3_fpga_test_error`）。
结构体按 GCC 的自然布局放在应答里，与树内其它命令一致；SPI 线上的多字节字段才是大端。

与上游设备端的两处有意差别：

* 下载越界回 `PM3_EINVARG`。上游 `CMD_DOWNLOAD_BIGBUF` 不查边界。
* USB 上行的帧尾 CRC 是占位符 `0x3361`/`0x3362`，载荷没有校验。所以已知数据自带
  CRC32：`corrupt` 模式下上游客户端的 `GetFromDevice()` 会把坏字节原样交给调用者而不报错，
  错误是靠对比测试块发现的。真实采样数据的完整性同样只能靠内容校验，USB 链路层 CRC 之外没有第二道。

SI2 暂时保留 `CMD_VERSION` 的旧 CIDR 容量编码。对于 256 KiB RAM 和 1024 KiB 闪存，
该字段为 `0x200D0C00`。版本文本提供 MCU 型号，`hw status` 提供实际读取的 FICR PART。
旧客户端的 `FPGA firmware... chip mismatch` 来自版本字符串匹配，首板配置仍须看 INIT_B、DONE 和实际配置操作。

## 数字域上电

`pm3_power.c` 的状态机，每一步都由一次 CORE_PG 读数驱动：

```
OFF ─请求→ CORE_RAMP ─≥5 ms 且连续 3 次在窗口内→ AUX_RAMP ─5 ms→ IO_RAMP ─5 ms→ READY
              └─ 40 ms 内做不到：PG_TIMEOUT ─┐                                      │
                                       所有失败：IO_DISCHARGE ─5 ms→ AUX_DISCHARGE ─5 ms→ OFF
READY 保持 PM3_POWER_HOLD_S（默认 30 s），期间再来一次开电请求则重新计时，轨不动。
```

* 窗口 970–1030 mV。CORE_PG 只上拉到 1.0 V，对 3.3 V 的 nRF GPIO 达不到 2.31 V 的高电平门限，
  所以用 SAADC 在 P0.05/AIN3 上读电压值，不把它当数字输入。
* 四路使能都有下拉。开机时四路使能、四根 MUXSEL 和 `AFE_PERMIT` 全部驱动为低，其余朝向
  FPGA 的引脚保持高阻。一个使能不跟随，就全部关掉并报 `RAIL_FAULT`。
* 上电前 CORE_PG 已高于 100 mV 报 `CORE_PREBIASED`；上电后离开窗口报 `PG_LOST`；
* 应答和 `hw status` 把三件事分开写：**EN 引脚读数**（实际读回）、**软件请求的轨与阶段**（推断）、
  **CORE_PG 的 mV**（当下重新采样）。轨电压本身仍需在板上测量。
* 软件的等待只规定上电的先后，**不证明**爬升时间合规。

## FPGA 配置

`CMD_SI2_FPGA_LOAD` 用从串模式，引脚为物理电平（PROGRAM_B、INIT_B、DONE 都是低有效）：

1. PROGRAM_B 拉低至少 5 µs。脉冲结束时 INIT_B 和 DONE 必须已经落下，否则 `INIT_STUCK` / `DONE_STUCK`。
2. 等 INIT_B 升高，上限 200 ms（每 100 µs 查一次），否则 `INIT_TIMEOUT`。
3. 逐字节把 `.bit` 的数据段送上 DIN，高位在前，CCLK 上升沿有效。每 512 字节前查一次
   `keep_powered`：CORE_PG 离开窗口即 `POWER_LOST`。INIT_B 在途中落下是 CRC 错（`CRC_ERROR`）。
4. 数据发完 DONE 必须升高（最多再给 4096 个时钟），否则 `DONE_TIMEOUT`。随后再给 1024 个启动时钟。

配置口只在数字域上电之后到第一次加载时才接上，轨关掉时释放，不去驱动一颗未上电的 FPGA。
CFG 板与旧 SI2 的网表管脚一致，只改了 R6、R7（INIT_B、PROGRAM_B 上拉 3.9 kΩ 到 IO_3V3）和 R8（PUDC_N 270 Ω）。

## 数字自检口

一条独立于采集的入口，只走数字路径，**不涉及也不抬高整集发射许可**；D13/SAM_DIN 仍专用于
`AFE_PERMIT`，`pins.xdc` 保留它的显式下拉。RTL 在 `proxmark3-card/fpga/rtl/selftest_port.sv`，
文件头即契约，下面是摘要。

| 项 | 约定 |
|---|---|
| 缓冲 | 1024 × 32 位 = 4096 字节的独立 BRAM，与采集缓存 `trace`（512 × 73）及其 JTAG USER1 读出无关 |
| 物理层 | SPI 模式 0，高位在前，每个事务一个命令字节；nRF SPIM1，4 MHz |
| 0x00 NOP | 应答 status、`'P'`、`'M'`、版本 0x01、突发号、缓冲 KB 数 4，其后 0 |
| 0x01 READ | 请求：命令、addr（2 字节大端）、len（2 字节大端），其后 0。应答：status、突发号、版本、addr 回显（2）、flags，数据从第 6 字节起 |
| 0x02 FILL | 只在“单字节事务”结束时执行：一个突发写入缓冲，约 4.7 µs（1024 个快时钟） |
| status | 0x80 写入中，0x40 上次 FILL 被拒，0x20 时钟稳定，0x10 已完成过一个突发 |
| flags | bit0 = addr + len 越界：数据字节全 0 |
| 字节序 | 缓冲里的每个字 4 字节，高字节在前 |
| 测试源 | 突发 n 的第 i 个字 = LFSR ^ {i, ~i} ^ n；LFSR 为 XNOR（抽头 32 22 2 1），种子 0xA5A55A5A，走 i+1 步 |
| 时钟域 | 全部逻辑在 216.96 MHz 快时钟上，SCK/MOSI/CS_N 经三级同步器后以过采样检测边沿，没有任何逻辑由 SCK 驱动。MISO 来自快时钟的 IOB 寄存器，CS_N 为高时输出 0 |
| 一致性 | 只有 FPGA 在 FILL 时写、只有 nRF 读。FILL 结束时 FILLING 清零与“已有数据”置位同时发生；固件只在状态说突发结束后才读，读到的要么是上一个完整突发，要么是新的，不会是写了一半的 |

主机侧的用法：`CMD_SI2_FPGA_TEST`，op 0 读口状态，op 1 读上一次突发（不产生新突发），
op 2 先 FILL 再读。`offset`/`length` 是 FPGA 缓冲内的范围，数据落在 BigBuf[0..length)，
`CMD_STATUS` 的“valid”随之变成 length，再用标准的 `GetFromDevice(BIG_BUF)` 下载，与
`pm3_fpga_testsrc_bytes(offset, 突发号)` 逐字节比较。这个命令自己不开电源：数字域没就绪时
回 `PM3_EINVARG` / NOT_POWERED。坏请求（长度不为 6、未知 op、保留字节非 0、范围为空或越界）
在上总线之前就被拒绝。突发号从 1 起，每次重新配置后重新开始。

nRF 侧的引脚：SCK P0.15、MOSI P0.20 由 SPIM1 驱动；MISO P0.17 输入并带下拉（FPGA 无电时
输入有确定电平）；CS_N P0.22 是驱动程序的 GPIO 片选，只在第一次事务到轨关掉之间驱动，
开机与断电时释放，与配置口同一规则。JTAG 读出（USER1/USER2）保持原样。

## 引脚表

引脚依据 SI2 网表和原理图第 5 页。配置上拉修订的工程、BOM、坐标和验证记录位于硬件工作区的
`reports/单面整板验证/PM3-Card-SI2-配置上拉`。U3 是 TSSOP-20 的 SN74LVC245APWR，20 个网表脚与封装对应。U2 才是 TSSOP-24 的 ADC。

方向按相对 nRF 标注。普通 GPIO 的 `PIN_CNF` 复位值为 `0x00000002`，输出驱动关闭、输入缓冲断开、内部上下拉关闭。
表中上拉的高电平仅在对应电源有效且线路被释放时成立。断点暂停可能保留原 GPIO 驱动状态。[Nordic GPIO 规格](https://docs.nordicsemi.com/r/bundle/ps_nrf52840/page/gpio.html)

### nRF52840（U6）

| 网络 | 球位 / 端口 | 方向 | 唯一驱动者 | 外部电阻 | 复位态 | dts 标签 | 本步固件 |
|---|---|---|---|---|---|---|---|
| SYSTEM_EN | A16 / P1.13 | 出 → U9 | nRF | R16 下拉 | SYS_5V 关 | `system-en` | 输出低 |
| AUX_ENABLE | U1 / P0.12 | 出 → U11 | nRF | R20 下拉 | AUX_1V8 关 | `aux-en` | 输出低 |
| IO_ENABLE | A12 / P0.02 | 出 → U12 | nRF | R21 下拉 | IO_3V3 关 | `io-en` | 输出低 |
| AFE_ENABLE | A20 / P1.10 | 出 → U13 | nRF | R22 下拉 | AFE_5V 关 | `afe-en` | 输出低，本固件不开 |
| MUXSEL_LORAW | A10 / P0.29 | 出 → U1.13 | nRF | R1 下拉 | 开关断开 | `muxsel-loraw` | 输出低 |
| MUXSEL_LOPKD | A8 / P0.31 | 出 → U1.5 | nRF | R2 下拉 | 开关断开 | `muxsel-lopkd` | 输出低 |
| MUXSEL_HIRAW | B11 / P0.28 | 出 → U1.6 | nRF | R3 下拉 | 开关断开 | `muxsel-hiraw` | 输出低 |
| MUXSEL_HIPKD | A14 / P1.15 | 出 → U1.12 | nRF | R4 下拉 | 开关断开 | `muxsel-hipkd` | 输出低 |
| SAM_DIN | AD22 / P1.00 | 出 → U5.D13 | nRF | **无** | 悬空，见下 | `afe-permit` | 输出低 |
| SAM_SCK | AD20 / P0.24 | 入 ← D14 经 R59 | FPGA | — | — | `sam-sck` | 未配置 |
| SAM_DOUT | J1 / P0.04 | 入 ← E13 | FPGA | — | — | `sam-dout` | 未配置 |
| SAM_FRAME | AC21 / P0.25 | 入 ← F14 | FPGA | — | — | `sam-frame` | 未配置 |
| SPI_SCK | AD10 / P0.15 | 出 → H13 | nRF | — | — | `spi1` | SPIM1，4 MHz |
| SPI_MOSI | AD16 / P0.20 | 出 → B13 | nRF | — | — | `spi1` | SPIM1 |
| SPI_MISO | AD12 / P0.17 | 入 ← B14 | FPGA | — | — | `spi1` | 输入，下拉 |
| SPI_CS_N | AD18 / P0.22 | 出 → C11 | nRF | R9 上拉到 IO_3V3 | 高 | `spi1` `cs-gpios` | 随电源释放 |
| CFG_DIN | F2 / P0.01 | 出 → B12 | nRF | — | — | `fpga-din` | 配置时输出 |
| CFG_CCLK | AD8 / P0.13 | 出 → A8 | nRF | — | — | `fpga-cclk` | 配置时输出 |
| CFG_PROG_N | R24 / P1.06 | 出 → L7 | nRF | R7，3.9 kΩ，IO_3V3 | 随 IO 电源上拉 | `fpga-prog` | 随电源释放 |
| CFG_INIT_N | AC11 / P0.16 | 入 ← P8 | FPGA | R6，3.9 kΩ，IO_3V3 | 由 FPGA 初始化状态决定 | `fpga-init` | 输入 |
| CFG_DONE | U24 / P1.04 | 入 ← P9 | FPGA | R5，1 kΩ，IO_3V3 | 由 FPGA 配置状态决定 | `fpga-done` | 输入 |
| CORE_PG | K2 / P0.05（AIN3） | 入 ← U10.PG | U10 | R19 上拉到 CORE_1V0 | 低 | `adc` `channel@0` | SAADC 读数 |
| NRST | AC13 / P0.18 | — | — | R13 上拉到 NRF_3V3 | 高 | — | — |
| SWDIO / SWDCLK | AC24 / AA24 | 调试 | — | — | — | — | — |
| USB D- / D+ / VBUS | AD4 / AD6 / AD2 | USB | — | — | — | `zephyr_udc0` | CDC ACM |

P0.00、P0.01 是 XL1/XL2 复用脚，但 32 MHz 晶振 X2 接在专用的 XC1/XC2（B24/A23）上，
所以 P0.00（FLASH_IO3）、P0.01（CFG_DIN）可作普通 GPIO。板上没有 32.768 kHz 晶振，
`prj.conf` 因此选 `CONFIG_CLOCK_CONTROL_NRF_K32SRC_RC=y`。

电源树：VBUS → U8 → NRF_3V3（常开）；VBUS → U9（EN = SYSTEM_EN）→ SYS_5V →
U10 → CORE_1V0（U10 的 EN 与 VIN 同接 SYS_5V）、U11（AUX_ENABLE）→ AUX_1V8、
U12（IO_ENABLE）→ IO_3V3、U13（AFE_ENABLE）→ AFE_5V。

### FPGA（U5）与 ADC（U2）

| 信号 | FPGA 脚 | 相对 FPGA | 时钟域 | 对端 | 未配置 / 复位态 |
|---|---|---|---|---|---|
| CLK27 | G11 | 入 | 27.12 MHz 晶振 X1 | MMCM → 216.96 MHz 采样域 | — |
| ADC_CLOCK | D4 | 出 | 采样域 | R76 → U4（SN74AHCT1G125DBVR，AFE_5V 供电）→ U2.12 | 高阻 |
| ADC_D[7:0] | L1 K3 J1 H1 G1 F1 D1 C1 | 入 | 采样域，须计入 TLC5540 的输出延时 | R68–R75 ← U3（SN74LVC245APWR，IO_3V3 供电）← R60–R67 ← U2.3–10 | — |
| TX_LF / TX_HF | N1 / P2 | 出 | LF 载波逻辑 | U17、U18 栅极驱动 | 高阻 |
| TXOE1_N … TXOE4_N | P3 P4 P5 N4 | 出，**高为关断** | 直流 | U17.1 U18.1 U17.19 U18.19；R35 R45 R36 R46 上拉到 IO_3V3 | 上拉 → 驱动器关断 |
| LF_TUNE_EN | G4 | 出 | 直流 | R77 下拉；U19.10（MAX14778） | 下拉 → 不切换 |
| LF_TUNE_A0 / A1 | K4 / M10 | 出 | 直流 | U19.11 / U19.12 | — |
| CROSS_HF / CROSS_LF | A3 / A4 | 入 | 比较器异步输出 | U16.6 / U16.7 → FPGA | 高阻输入 |
| AFE_PERMIT | D13 | 入 | `adc27_top.sv` 三级 `ASYNC_REG` 同步到采样域 | nRF P1.00，直连无电阻 | xdc 显式下拉 |
| SAM_SCK_SRC / SAM_DOUT / SAM_FRAME | D14 / E13 / F14 | 出 | — | nRF P0.24 / P0.04 / P0.25 | 台架未约束 |
| SPI_SCK / MOSI / MISO / CS_N | H13 / B13 / B14 / C11 | 入 / 入 / 出 / 入 | 同步到 216.96 MHz | nRF | LVCMOS33 |
| CFG_DIN / CFG_CCLK / PROG_N | B12 / A8 / L7 | 入 | — | nRF | 配置引脚 |
| CFG_INIT_N / CFG_DONE | P8 / P9 | 出 | — | nRF，上拉到 IO_3V3 | — |
| PUDC_N | B10 | 入 | — | R8，270 Ω，上拉到 IO_3V3（VCCO_14） | 配置期间不启用普通 I/O 内部上拉 |
| JTAG | A7 P7 P6 M6 | — | — | 测试点 TP7 TP9 TP10 TP8 | — |

**极性边界**：当前 CFG 板 P3/P4/P5/N4 是 `TXOE*_N`，拉高关断，本版位流保持这一极性；自检测试台
在每个时钟上断言四路持续为高。硬件端在仿真另一种“请求极性”，它没有对应的 PCB 版本，
候选极性**没有**写进本版位流。

TLC5540：数据 D0–D7 为脚 3–10；时钟脚 12；模拟输入脚 19（ANALOGIN）；供电 AFE_5V。
模拟输入来自 U1 **74HCT4066** 的四路模拟开关，MUXSEL 是它们的使能，高电平闭合：

| MUXSEL | U1 脚 | 接入 ADC_IN 的信号 |
|---|---|---|
| MUXSEL_LORAW | 13 | RX_LF_RAW |
| MUXSEL_LOPKD | 5 | RX_LF_PKD |
| MUXSEL_HIRAW | 6 | RX_HF_RAW |
| MUXSEL_HIPKD | 12 | RX_HF_PKD |

### SAM_DIN 即 AFE_PERMIT

* `SAM_DIN` 网络在网表里只有两个端点：U5.D13 与 U6.AD22，**没有外部上下拉**。
* 旧台架把它当作 MCU → FPGA 采样链的数据线（与 SAM_SCK、SAM_DOUT、SAM_FRAME 一起
  用 SSC/SPIS 方式传采样）。SI2 台架把 D13 改作 `AFE_PERMIT`：`lf_carrier.sv` 的
  `active = permit && …`，`adc_capture.sv` 在 `!permit` 时置 `bad_capture` 并停止。
  **采样回传不能再占用这根线**，MCU ↔ FPGA 的数据走 SPI，自检口复用 SPI 引脚。
* 固件里 P1.00 只由 `pm3_board_*` 的许可函数驱动，开机为低。`CMD_HF_DROPFIELD` 立即拉低；
  `CMD_HARDWARE_RESET` 先拉低许可，再断开 USB、复位。
* nRF 复位后 P1.00 释放。FPGA 已配置时，台架对已使用的 D13 显式设置了 `PULLDOWN`，正式比特流也应保留。
  `BITSTREAM.CONFIG.UNUSEDPIN PULLNONE` 只管未使用引脚。FPGA 配置前两端都可能高阻。需要在该阶段固定许可电平时，可加外部下拉并核算漏电余量。
  调试器仅暂停 CPU 时，P1.00 可能继续驱动此前的电平。断点测试需先撤销许可。

## FPGA 实现结果

卡仓的 `fpga/build.tcl` 流程没有改（综合、布局布线、布线后 phys_opt 的指令都沿用台架），器件
xc7s15-ftgb196-1，Vivado 2025.2。ADC 输入路径和时钟定义也都没有改。

**两版位流分别留档**，都在卡仓 `fpga/prebuilt/` 下，各自的报告在同名目录里：

| | 对照 A | 本轮 B |
|---|---|---|
| 位流 | `adc27_selftest.bit`，280947 字节，SHA-256 `b907e69deec5…` | `adc27_selftest_b.bit`，312095 字节，SHA-256 `b767393b753a…` |
| 报告 | `adc27_selftest/` | `adc27_selftest_b/`，另有 `ab_vs_reference.txt`、两版的 `clock_networks.rpt` |
| 自检口 RTL | 上一轮的实现，带 `left` 计数器 | 应答路径不超过两级逻辑，字节的判定在到达时就寄存 |

原台架位流 `fpga/prebuilt/adc27.bit` 没有改。

**A 的 PLBUFGOPT-1 及其原因**。以 A 的最终布线检查点为准：正常报告 WNS +0.879 ns、WHS +0.073 ns。
把 `build.tcl` 在实现期间给快时钟加的 1.05 ns 建立不确定度计回复算，WNS 降到 **−0.171 ns**，44 个失败端点，
最差路径 `selftest/slot_reg[4]/C → selftest/left_reg[14]/CE`。布线后的 `phys_opt_design -directive AggressiveExplore`
为救这条路径做了一次时钟偏斜调整（日志 `Clock skew was adjusted for instance selftest/left_reg[7]`，
含不确定度的 WNS 由 −0.265 变为 −0.171 ns）：在 MMCM 输出与原 BUFG 之间**串进一个 BUFG**，
并把自检口的 5 个 `left` 寄存器挪到它上面，让它们比其余逻辑早约 0.86 ns。`report_drc` 因此报
`PLBUFGOPT-1`（BUFG 串联，警告级）。

**B 消除了它**：改的是自检口这段控制逻辑本身，没有试实现策略，`build.tcl`、约束和时钟定义都没动。
每一步都在同一份约束下复算，数据在 `adc27_selftest_b/ab_vs_reference.txt`：

| 同一份约束下复算 | A 对照 | B1 最小改动 | B2 | **B 最终** |
|---|---|---|---|---|
| WNS，含 1.05 ns 不确定度 | −0.171 ns，44 个失败端点 | −0.148 ns，64 个 | +0.017 ns，0 个 | **+0.040 ns，0 个** |
| WNS，报告口径（不确定度 0） | 0.879 ns | 0.902 ns | 1.067 ns | **1.090 ns** |
| WHS | 0.073 ns | 0.064 ns | 0.083 ns | **0.067 ns** |
| 全局时钟缓冲 | 6 个，BUFG 串联 | 5 个，无串联 | 5 个，无串联 | **5 个，无串联** |
| DRC | PLBUFGOPT-1 | 无 | 无 | **无** |
| CDC | CDC-3 Info 15，CDC-6 Warning 2 | 相同 | 相同 | **相同** |
| 自检口 LUT / FF | 342 / 264 | 323 / 263 | 316 / 366 | **315 / 366** |
| 整体 LUT / FF | 566 / 964 | 547 / 963 | 514 / 1066 | **518 / 1066** |

B1 只动了 `left` 计数器这一处，路径仍然为负。B2 把“已服务字节数”改成只做加法的计数器，另用一个
“还有数据”的标志，读指针要用的和放进寄存器，越界判断拆成流水的小比较，突发启动判定寄存一级，
才转正。B 最终版只比 B2 多一处：拒绝 FILL 的标志从突发写入的 if/else-if 链里拆出来，
突发寄存器的使能只取决于突发自己。**B 在附加不确定度下 WNS ≥ 0、WHS ≥ 0，没有新增 CDC 或 DRC 问题。**

B 的最差建立路径（含不确定度）是台架原有的 ADC 通路 `adc/phase_reg[2]/C → forward/D2`，+0.040 ns；
自检口自己的最差路径是 `selftest/shifted_reg → miso_bit_reg/D`，+0.141 ns。最差保持路径在 ADC 采集缓存，
0.067 ns。ADC 输入到 `pad_sample` 的建立余量 1.305 ns（A 1.301 ns，台架报告 1.301 ns）。

**级联 BUFG 留给评审的数据**：只在 A 里，B 已不存在。B 只有一棵快时钟树，自检口的 366 个触发器全在
`selftest/fast` 上（`adc27_selftest_b/clock_networks.rpt`）。A 的两棵树如下（`reference_a_clock_networks.rpt`）：

| 项 | A 对照 |
|---|---|
| 工具插入的位置 | `sampling_clock_replica`，BUFGCTRL_X0Y15，接 `mm/CLKOUT0`；原 `sampling_clock` BUFG（BUFGCTRL_X0Y0）改由它驱动，二者串联，属性 `PHYS_OPT_MODIFIED CLOCK_OPT` |
| 复制树的负载 | 5 个：`selftest/left_reg[3]`、`[4]`、`[6]`、`[7]`、`[14]` |
| 主树的负载 | 615 个：`adc/fast` 345、`selftest/fast` 259、`fast` 7 |
| 主树 → 复制树最差路径 | 建立 0.879 ns（含不确定度 −0.171 ns）：`selftest/slot_reg[4]/C → selftest/left_reg[14]/CE`，时钟偏斜 −0.367 ns |
| 复制树 → 主树最差路径 | 建立 0.935 ns：`selftest/left_reg[7]/C → selftest/reply_reg[1]/R`，时钟偏斜 +0.118 ns |

实现是确定性的：B 的 RTL 先后在三个目录各实现一次，位流数据段（311960 字节）、时序、资源、CDC、DRC
报告和布线网表完全相同，文件只差头部的时间戳。A 当初也复核过两次。

| 项 | B | 对照 |
|---|---|---|
| 建立余量 WNS，快时钟 4.609 ns，慢角 | **1.090 ns** | A 0.879 ns，台架位流 1.239 ns |
| 保持余量 WHS，快角 | 0.067 ns | A 0.073 ns，台架位流 0.081 ns |
| LUT / FF | 518（6.48%）/ 1066（6.66%） | A 566 / 964 |
| BRAM | 2 × RAMB36E1 + 1 × RAMB18E1（2.5 / 10） | 同 A |
| IOB / BUFG | 24 / 5 | A 24 / 6 |
| 布线 | 1452 根可布线网络全部布通，0 错误 | |

**CDC**（`report_cdc -details`，A、B 相同）：CDC-3 Info 15 条，其中 `SPI_SCK`、`SPI_MOSI`、`SPI_CS_N`
各经三级 `ASYNC_REG` 同步器进快时钟，与 `AFE_PERMIT` 同一种；CDC-6 Warning 2 条是台架原有的两组设置总线
（`set_max_delay -datapath_only`）。没有 Critical 或 Error。`report_drc` 没有任何报告。

**未约束路径**（`check_timing -verbose`，与 A 相同）：no_clock 0，unconstrained_internal_endpoints 0。

| 检查 | 数量 | 端口 | 说明 |
|---|---|---|---|
| no_input_delay，带 false path | 4 | `AFE_PERMIT`、`SPI_SCK`、`SPI_MOSI`、`SPI_CS_N` | 只进同步器 |
| no_output_delay，无约束 | 6 | `LF_TUNE_A0`、`LF_TUNE_A1`、`LF_TUNE_EN`、`TXOE2_N`、`TXOE3_N`、`TX_LF` | 台架原有的准静态输出 |
| no_output_delay，带时钟 | 1 | `ADC_CLOCK` | 台架原有的生成时钟 |
| partial_input_delay | 8 | `ADC_D[7:0]` | 台架原有，只有 `set_max_delay 2.80` |

`SPI_MISO` 不在其中：快时钟到引脚有 20 ns 的上界，余量 16.279 ns。该路径是 IOB 寄存器 `miso_bit_reg`
（`IOB=TRUE`）加 OBUF 3.96 ns，**3.72 ns 到引脚**（慢角；OBUF 慢是因为 `pins.xdc` 给全部输出设了
`SLEW SLOW`、`DRIVE 8`）。

约束范围：`pins.xdc` 给 SPI 四脚 LVCMOS33；`build.tcl` 对 `SPI_SCK/MOSI/CS_N` 的输入设 false path
（它们只进同步器），对快时钟到 `SPI_MISO` 设 20 ns 的上界（一次 8 MHz 的半周期是 62.5 ns）。
其余约束与台架位流相同。

## 电源与场强的约束

* 四路使能都有下拉，nRF 复位时它们被拉向低电平。各电源轨按自身负载和储能衰减。固件上电把四路使能、四根 MUXSEL、AFE_PERMIT 全部驱动为低，
  其余朝向 FPGA 的引脚保持高阻，不去驱动一颗未上电的 FPGA。
* AFE_5V 同时给 TLC5540、模拟开关 U1、驱动器 U17/U18 和 ADC 时钟缓冲 U4 供电，
  由 AFE_ENABLE 控制。台架的 LF 档位通过 RTL 改变脉宽，U19 切换调谐电容。U16 是接收链的 TLV3502 双比较器。
* **调场强时禁止改 ADC 的 5 V 供电。默认关闭发射，许可撤销立即停发。**
* `hw status` 的 EN 和 permit 是引脚读数，负数表示读失败。验证轨电压需在板上测量。
* TXOE_N 通过 IO_3V3 上拉。后续启用模拟电源时，应先确认 IO 电压和 OE 电平，关机时先禁止驱动并撤掉 AFE，再撤 IO；复位时两轨衰减顺序要用示波器验证。[AMD UG470 配置引脚说明](https://docs.amd.com/api/khub/documents/FOs3lXmlcWxBhTIFxVKyGA/content#page=22)

## 必须首板实测

以下在无板环境里无法验证。仿真通过不等于首板可用。

* USB 枚举和 Windows usbser / DTR 行为。当前镜像沿用上游 VID/PID `0x9AC4/0x4B8F` 做封闭兼容验证，授权情况待确认。
  对外分发前使用获分配或明确授权的组合。描述符的 500 mA 是申报值，分别实测上电、枚举后及负载峰值电流。
* `hw version` 里 `hwinfo` 唯一 ID、`FICR` 的 PART/FLASH/RAM 实际读数。
* nRF GPIO 复位后的 `PIN_CNF`。SPIM1 从开机起就把 SCK/MOSI 接在外设上：FPGA 无电时这两根线的空闲电平、
  以及流入未上电 FPGA 的电流要量。CS_N 已在开机和断电时释放。
* CORE_PG 的 AIN3 读数与真实读数的偏差、上电时序、各轨的爬升时间。软件的 40 ms 超时和 5 ms 一档的等待
  是否合适，只能由波形回答。
* PROGRAM_B、INIT_B、DONE 的完整过程和配置耗时。首次插 USB 只启动 nRF，先测枚举和静态电流。
* FPGA 的时序余量都是静态分析的值：B 快时钟建立 1.090 ns、保持 0.067 ns，只有一棵快时钟树；计回 1.05 ns 的
  附加不确定度后是 +0.040 ns，最差路径是台架原有的 ADC 通路。板上若出现偶发的采集或自检读回错误，
  先对照温度和核心电压看这里，再查 SPI 线。对照 A 的两棵时钟树（相差约 0.86 ns）不用于本轮固件。
* SPI 线上的实际波形：4 MHz 下的边沿与过冲、nRF SPIM 用 GPIO 片选时 **CS_N 到首个 SCK 的间隔**
  （测试台给 500 ns；从机的第一个比特是 0，CS_N 为高时 MISO 已经是 0，这个间隔的要求因此不严，
  实际值取决于 SPIM 驱动）、SCK 占空比。MISO 在 CS_N 为高时的 0 电平。
  nRF SPIM 采样 MISO 的实际窗口：从机最晚在下降沿后 40.6 ns 才更新（门级仿真，慢角 MAX 列的估计，不是测量），
  最早 21.9 ns（快角 MIN 列）。按 PS 的 19 / 18 ns 窗口，4 MHz 下建立一侧扣掉走线之前余 65.4 ns、保持一侧 128.9 ns，
  要用示波器连同 SCK、MISO 来回过板的延迟一起确认。8 MHz 在仿真里过了压力测试，但预算里 MISO 一侧只剩
  2.9 ns、MOSI 一侧 3.5 ns，能否在板上工作只能实测，首板不用。
  数字自检期间四路 TXOE*_N 是否一直为高、`AFE_PERMIT` 是否一直为低。
* 三种速率分开量：FPGA 测试源的突发（约 4.7 µs，设计值）、一次 4096 字节读取在 SPI 上的时间
  （4 MHz 下线上约 8.2 ms，设计值）、主机经 USB 下载 4096 字节的实际速率。
* `hw reset`：`usb_disable()` 后 `NVIC_SystemReset()`，主机侧重连时间。
* 在受控低功率下同步记录 nRF 复位、SAM_DIN、TXOE_N、IO_3V3、AFE_5V 和线圈包络。分别量出驱动停止和线圈余振衰减的时间。

## 已知限制

* 设备帧载荷 624 字节，沿用上游非 PM5 设备的规则。
* BigBuf 默认 32768 字节。客户端的应答环形缓冲只有 100 项，一次下载请求需少于 100 帧
  （61240 字节），更大的缓冲要由客户端分多次请求。
* 自检口的突发号是 8 位，256 次后回绕。`CMD_SI2_FPGA_TEST` 的 `length` 最大 4096。
* 数字域在 READY 后 `PM3_POWER_HOLD_S` 关电，期间要继续工作需再发一次开电请求。
* 回环里的上游客户端源文件在 MSVC ABI 的 clang 下有若干告警（LLP64 的符号比较、
  CRT 的弃用提示），是这台机器的编译器特有，构建时按上游 `Common.cmake` 的策略只显示不报错。
  本移植自己的源文件为零告警。
* 完整的 `pm3.exe` 需 MinGW/WSL，本机没有，未能构建；回环用的是它的 `comms.c` 和 uart 后端。
  三条板上命令在树内客户端里没有调用者。首板的数字自检有单独的入口 `pm3_board_selftest`（见上），
  其余命令要靠一段几十行的脚本或小程序发送。

## 基线与依赖

* 固件：`upstream/proxmark3-port`，分支 `pm3-s1-si2-nrf52840-port`，基线 `1f335b40a`；
  本目录全部为未提交的工作树改动，另改了 `tools/pm3_tests.sh`（`loopback`、`rtl`、`board` 三个目标，
  判定用 `CheckStrict`）。本轮新增的都在 `tests/host/`：`tools/board_selftest.c`（串口自检工具）、
  `sim/serial_link.c/.h`（设备仿真占住一个串口）、`run_loopback.py` 的 `--serial` 与多速率门级流程。
  根 `.gitignore` 的 `*.cmake` 会把 `zephyr/cmake/` 和板定义的 `board.cmake` 悄悄排除，`zephyr/.gitignore`
  把这一条对本目录取消；提交时请确认这四个文件在暂存区里。
* RTL：`proxmark3-card`，基线 `5ad7bb1`；改了 `fpga/rtl/adc27_top.sv`、`fpga/pins.xdc`、`fpga/build.tcl`、
  `README.md`，新增 `fpga/rtl/selftest_port.sv`、`fpga/sim/selftest_tb.sv`、`fpga/tools/selftest_sim.tcl`、
  `fpga/tools/selftest_gate.tcl`，以及实现产物：对照 `fpga/prebuilt/adc27_selftest.bit` 和
  `fpga/prebuilt/adc27_selftest/`，本轮 `fpga/prebuilt/adc27_selftest_b.bit` 和 `fpga/prebuilt/adc27_selftest_b/`。
  两版都留在工作树里，没有提交。
* 工具：nRF Connect SDK v3.4.1（Zephyr 4.4.2）及其工具链、Vivado 2025.2、LLVM clang（主机回环）、
  python 3。没有下载或安装任何额外软件。
* 板级事实的来源：`reports/单面整板验证/PM3-Card-SI2-配置上拉/验证记录/netlist.json` 与 BOM；
  电源仿真口径见 `reports/SI2-CFG-仿真复核/核心电源闭环/改版依据.txt`。
