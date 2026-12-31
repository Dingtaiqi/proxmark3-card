# PM3-Card-SI3：40 MS/s 单帧采样与帧端口（R9B）

## 连续接收开发分支进度

`wip/si3-continuous-rx` 保存 2026-12-07 暂停时的 I/Q 运算、查找表、缓冲和采样前端改动。已用 Vivado 2025.2 重新运行独立 I/Q 测试，Python 模型逐条核对 5,422 对输出，全部一致。测试在卡片仓库根目录运行，选择一个新的构建目录：

```sh
python -I -B fpga/si3/tools/si3_iq_model.py vectors build/iq
vivado -mode batch -source fpga/si3/tools/si3_iq_sim.tcl -tclargs build/iq
python -I -B fpga/si3/tools/si3_iq_model.py check build/iq
```

接手从顶层接线开始。采样前端已增加 `clock_req` 与 `sample_valid`，顶层仍使用原单帧接口。还需连接流缓冲、SPI 读端与固件，验证时钟域交叉、停读溢出及 4/8/32 MHz 的有效吞吐。下文的整帧结果和 [si3_frame.bit](prebuilt/si3_frame.bit) 对应 `main` 的单帧基线。连续模式的整机位流和端到端验证仍待完成。

`fpga/si3/` 是 PM3-Card-SI3（R9B）上 FPGA 的一帧采样设计，带一个 SPI 从机帧端口，由 nRF52840 的固件经原有 SPI_SCK / MOSI / MISO / CS_N 四根线分块读回。设计取自 `reports/硬件改版/PM3-Card-SI3-R9-采样验证` 的台架（`timing40.v`、`burst_store.v`），把 JTAG 读出换成 nRF 的端口。

**当前状态：无板验证通过，真实板未测。** 这份 README 写清三件事：哪些结论来自哪一层（串口模拟、RTL、布线后网表），哪些必须首板实测，以及哪些要交回硬件决定。制造文件、电源、射频和板级引脚分配不在本目录范围内。

## 板型差异（FPGA 看到的部分）

| 项 | SI2-CFG：`adc27_top` + `selftest_port.sv` | SI3 R9B：`si3_top` |
|---|---|---|
| 转换器与时钟 | TLC5540，27.12 MS/s，ADC 时钟由 FPGA 给出 | ADS830E（U2），40 MS/s；FPGA 在 D4 给出 25.0 ns 周期的 ADC_CLOCK，经 U4 到 U2 与锁存器 U3 |
| 新增输入 | — | ADC_REF40（H11）：X4，KC3225K80.0000C1GE00，80 MHz；ADC_RETURN（H2）：锁存器 U3（SN74LVC574APWR）的时钟经 U23 回来 |
| 数据线 | ADC_D[0..7]：C1 D1 F1 G1 H1 J1 K3 L1 | 同一组球，经 R68–R75；在 returned 时钟的下降沿取数 |
| SPI | H13 B13 B14 C11 | 相同 |
| D13 | `AFE_PERMIT`，下拉 | `START_TEST`（网表名 SAM_DIN，R78 下拉，FPGA 内部再下拉）。**固件仍把它当 AFE_PERMIT，默认输出 0** |
| 端口 | v1，4096 字节，命令 NOP / READ / FILL | v2，16384 字节，命令 NOP / READ / CAPTURE / CANCEL |
| TX 与调谐 | TX_HF、TX_LF 为 0，TXOE*_N 为 1 | 相同，都是常量 |
| 参考时钟 | CLK27（G11，36.873 ns） | 同上，另有 reference80 12.499 ns、returned 24.999 ns 三个互不相关的时钟 |

板上的电源、辅助供电（R9B）等改动由硬件报告负责，这里没有评价。引脚全部取自 `reports/硬件改版/PM3-Card-SI3-R9B-辅助电源/R9B-AUX-precision-native/schematic-netlist.json` 与 BOM。

## 与 SI2 不同的约束（`si3.xdc`）

- **三个时钟**用 `set_clock_groups -asynchronous` 隔开：crystal 36.873 ns、reference80 12.499 ns、returned 24.999 ns。端口自己的时钟 `fast_raw` 是 MMCM 的输出，4.609 ns。
- **八条数据线的输入延迟按板预算逐条设**（`tools/si3_budget.tcl`）。原始窗口取自 `reports/硬件改版/PM3-Card-SI3-R9-采样验证/R9A-STA-13/board-budget.json`（384 个链路情形：X4、FPGA、U4、U2、U3），按 guard 放大、向外取整到 1 ps。13 % 时 ADC_D0 是 −11.327 … 11.398 ns。
- **采样沿**：八条线在 returned 时钟的下降沿取（上升沿后 12.4995 ns）。不确定度：returned 建立 0.25 ns、保持 0.15 ns；reference80 与端口时钟保持各 0.20 ns。
- **采样触发器的座位和走线取自签核检查点**（`tools/si3_build.tcl` 的 `capture_seat` 与路由表，来源 `PM3-Card-SI3-R8-时钟工作区/guard14-perlane/40MSps`）。预算在引脚上只留约 2 ns 宽的窗口，而采样时钟到达触发器比数据线晚 0.4 ns（快角）到 1.6 ns（慢角），一条线能否满足取决于它的走线落在一个约四分之一 ns 宽的带里；让布线器自己布时，两次都在慢角差 0.18–0.34 ns。
- **伪路径**：各同步器的第一级（SPI 三根线、CAPTURE 请求、START_TEST 许可、帧完成、写侧就绪）、SPI 输入、常量输出；`SPI_MISO` 用 `set_max_delay 20` 限界，它在 SCK 周期里的位置由测试台监视。
- `ADC_CLOCK` 的压摆率为 FAST，其余输出 SLOW / 8 mA；CFGBVS=VCCO、CONFIG_VOLTAGE=3.3、UNUSEDPIN=PULLNONE，与 SI2 相同。

## 未连接、冲突与待硬件决定的事项

| 事项 | 现状 | 代码位置与证据 |
|---|---|---|
| START_TEST 与 AFE_PERMIT 共用 D13 | 位流要 D13 为高才给转换器时钟；固件把 D13 当 AFE_PERMIT，默认输出 0。所以**烧上 SI3 位流后，不另行驱动 D13 就采不到帧**。本轮由测试台提供数字激励，没有改固件的硬件许可策略 | 固件 `src/board_nrf52840.c` 第 55–56 行（`afe_permit` 的 GPIO 规格）、第 94 行（上电配置为输出、无效电平）、第 341 行（状态打印）、第 355–356 行（`pm3_board_field_off` 拉低）；`fpga/si3/si3.xdc` 的 START_TEST；SI2-CFG `fpga/pins.xdc` 的 AFE_PERMIT |
| 谁来给 START_TEST 高电平 | 待定：改板把它与 AFE_PERMIT 分开，还是固件在采样命令里给高并撤销即停 | 同上；台架 `timing40.v` 的 START_TEST 用法 |
| IO_ENABLE、AUX_ENABLE 没有电源良好信号 | U12 候选接法只有 IO_ENABLE，没有可读的 IO_PG。固件按固定等待处理 | 固件 `src/pm3_power.c` 的时序；CORE PG 为 P0.05/AIN3，AFE PG 为 P1.02 |
| 发射与 LF 调谐在此位流里不可控 | TX_HF / TX_LF = 0，TXOE_N = 1111，LF_TUNE_* = 0，都是常量。四路 TX 持续关断由测试台在全部仿真里断言 | `rtl/si3_top.sv`；`sim/si3_tb.sv` 在每个 CLK27 上升沿断言 |
| 连续 40 MB/s 流出不去 | 现有出口 SPI 最高 8 MHz，约 1 MB/s；读一帧 32.8 ms，是采样时间（409.6 µs）的 80 倍。只能单帧触发加慢读 | RTL 全量仿真 `readout:` 行 |
| 8 MHz 读出只是压力条件 | MISO 一侧窗口只剩 11.2 ns，未扣板级走线。首板用 4 MHz | RTL 8 MHz 仿真的 `window margins:` 行 |

## 线协议 v2（`rtl/si3_frame_port.sv`，SPI 模式 0，高位先出，每笔一个命令字节）

| 命令 | 应答 | 说明 |
|---|---|---|
| 0x00 NOP | status, 'P', 'M', 0x02, frame_count, 16, 0 | 前几个字节与 SI2 的自检口相同，版本与容量不同 |
| 0x01 READ | status, frame_count, 0x02, addr 回显（2）, flags, 数据 | addr、len 各 2 字节，大端，数据从第 6 字节起。界内：addr < 16384，len ≥ 1，addr + len ≤ 16384。界外或库里没有整帧时数据全为 0 |
| 0x02 CAPTURE | status | 只有一字节的事务才算：请求先落下，库里原来的帧不再是整帧；应答里的 status 是**命令之前**的状态 |
| 0x03 CANCEL | status | 同上；转换器时钟停，已写的不再是帧，库里的帧也不完整 |

status：bit 7 正在写帧，bit 6 上一次 CAPTURE/CANCEL 被拒，bit 5 运行，bit 4 库里有整帧。flags：bit 0 越界，bit 1 没有整帧。frame_count 每完成一帧加一，CANCEL 不清零。

## 实现与时序

Vivado 2025.2（SW Build 6299465），器件 xc7s15ftgb196-1。13 % guard 的构建（`tools/si3_build.tcl 13`）：168 LUT、287 FF、4 个 Block RAM Tile、26 IOB、3 BUFGCTRL、1 MMCM，全部网络布通，`report_drc` 0 条 Error、4 条 Warning（见下）。位流 `si3_frame.bit` 234369 字节，SHA-256 `a94b1e34…e22e552`。

| 13 % guard | 余量 | 最差路径 |
|---|---|---|
| 八条线建立 | +0.052 ns | ADC_D[7] → `capture/sampled_reg[7]/D`，数据路径 1.172 ns |
| 八条线保持 | +0.676 ns | ADC_D[5] → `capture/sampled_reg[5]/D`，数据路径 0.933 ns |
| 端口建立 | +0.550 ns | `frame_port/cs_sync_reg[2]/C → miso_bit_reg/D`（慢角） |
| 端口保持 | +0.044 ns | `frame_port/served_plus1_reg[4]/C → served_reg[4]/D`（快角） |

`tools/si3_check.tcl` 在同一个布线检查点上按 guard 重算，每个 guard 分慢角与快角。测试入口跑 10、12、13、14、20 % 五档；留档的 `sta13j` 另有一档 0 %：

| guard | 八条线建立 / 保持 | 设计 WNS / WHS | 结论 |
|---|---|---|---|
| 0 %（不加余量） | 1.404 / 1.969 ns | 0.550 / 0.044 ns | 满足 |
| 10 % | 0.364 / 0.975 ns | 0.364 / 0.044 ns | 满足 |
| 12 % | 0.156 / 0.776 ns | 0.156 / 0.044 ns | 满足 |
| **13 %**（台架签核点） | **0.052 / 0.676 ns** | **0.052 / 0.044 ns** | **满足** |
| 14 % | −0.052 / 0.577 ns | −0.052 / 0.044 ns | 建立差 52 ps，与台架的记录一致 |
| 20 % | −0.676 / −0.020 ns | −0.676 / −0.020 ns | 建立、保持都为负 |

**失效边界**：板级窗口比台架预算再宽 13 % 以上时，ADC_D[7] 的建立先失败；宽到 20 % 时保持也失败。端口一侧的 0.044 ns 保持余量是快角的 `served_plus1 → served` 路径，与八条线无关，不随 guard 变。

- `check_timing`：无时钟 0、内部未约束端点 0；无输入延迟 4 个（SPI_CS_N、SPI_MOSI、SPI_SCK、START_TEST，都是伪路径进同步器），无输出延迟 1 个（ADC_CLOCK）。
- CDC（`report_cdc`，布线后）：0 Critical、0 Warning、7 条 CDC-3 Info（全部是带 ASYNC_REG 的一位同步器）。
- `report_drc`：0 条 Error，**4 条 REQP-1839 Warning**（RAMB36 异步控制检查）。四个 `store/memory_reg_*` 的写使能 ENARDEN 由 `capture/start_sync_reg[2]` 驱动，而这个寄存器带异步复位：START_TEST 撤销时许可按台架的做法异步清掉写侧，不等已经停下的时钟。后果是撤销的瞬间 BRAM 的写使能可能毛刺写入，但这一帧本来就被丢弃，端口只在 `frozen` 之后读库，下一帧从地址 0 重新写满才算完整。这是台架设计带来的，本轮 RTL 没有改；要么接受并在评审里说明，要么把 `start_sync` 链改成同步复位并重跑 STA 与门级，**待定**。
- 构建日志里的 23 条警告都已点名并计数：Synth 8-3917 ×18（九个常量输出，综合打印两遍）、Route 35-328 ×1（布线器在签核走线生效前的估计，最终 STA 满足）、Timing 38-164 ×1 与 38-127 ×3（三个时钟在 1000 个周期里没有公共周期）。`run_si3.py` 只接受这四类、这几个数目，多一条即判失败。

## 仿真结果（RTL 与布线后网表）

测试台 `sim/si3_tb.sv` 用台架的数字输入：xorshift32（13, 17, 5）取低字节，种子 0x94a7da31，25 ns 一个样本。它检查每一笔的应答头、每个数据字节、12 次被拒的读（零与各自的 flags；全量运行另有 4 次长度在 256 附近的）、一帧取消后下一帧里不残留旧字节，并在每个 CLK27 上升沿断言 TXOE_N = 1111、TX_HF / TX_LF / LF_TUNE_* = 0。`whole_frame` 按固件命令在线上的顺序发：先一次 NOP，再 CAPTURE，然后轮询。

| 运行 | 设计与条件 | CAPTURE 到整帧 | 核对的字节 | 主机窗口最小余量 | 结果 |
|---|---|---|---|---|---|
| `rtl_4m_full` | RTL，4 MHz，标称延迟 | 410196 ns（21 次轮询） | 3 帧 49701 字节，0 处不同 | 73.7 ns | PASS |
| `rtl_4m_short` | RTL，4 MHz，标称延迟 | 410196 ns | 924 字节，0 处不同 | 73.7 ns | PASS |
| `rtl_4m_slow` | RTL，4 MHz，板的慢延迟 | 410205 ns | 924 字节，0 处不同 | 73.8 ns | PASS |
| `rtl_4m_fast` | RTL，4 MHz，板的快延迟 | 410219 ns | 924 字节，0 处不同 | 73.8 ns | PASS |
| `rtl_8m_short` | RTL，8 MHz，压力 | 410196 ns（33 次轮询） | 924 字节，0 处不同 | 11.2 ns | PASS |
| `gate_4m_slow` | 布线后网表，慢角，SDF MAX 列，4 MHz | 436661 ns（首次被轮询看到，上界） | 924 字节，0 处不同 | 66.1 ns | PASS |
| `gate_4m_fast` | 布线后网表，快角，SDF MIN 列，4 MHz | 436661 ns（上界） | 924 字节，0 处不同 | 70.6 ns | PASS |
| `gate_4m_full_slow` | 布线后网表，慢角，SDF MAX 列，4 MHz，整帧 | 436661 ns（上界，21 次轮询） | 3 帧 49701 字节，0 处不同 | 66.1 ns | PASS |

- 采样时间与读出时间分开记：一帧 16384 个样本在 40 MS/s 下是 409600 ns，RTL 里 CAPTURE 后 410196 ns 整帧；四块各 4096 字节经 4 MHz SPI 读完用了 32838071 ns，498933 字节每秒。门级整帧运行读的是同一串数字：整帧 436661 ns（首次被轮询看到，是上界），读出 32838071 ns。
- 主机窗口由事件监视（`window monitor`）：两次全量运行各 277352 个采样沿，窗口内 MISO 变化 0 次。ADC_CLOCK 在板上的周期 25.0 ns，高 12.5、低 12.5。
- 门级的单元时序检查只在同步器第一级有报告，其余位置 0 条：慢角短运行 2555 条（`sck_sync_reg[0]` 2510、`mosi_sync_reg[0]` 36、`cs_sync_reg[0]` 7、`complete_sync_reg[0]` 2），快角短运行 871 条（861 / 7 / 3），慢角整帧运行 55778 条（55746 / 28 / 4）。
- 每条轨迹在仿真器之外再核对一次（`tools/si3_trace_check.py`），并把一笔的一个数据字节改坏作负测，核对和固件层的重放都必须报失败。
- 这 8 条轨迹上，固件事务层逐笔按顺序重放（120 / 122 / 158 笔）并再走一遍固件命令的顺序，每条 6 项检查通过；全部 16384 字节由主机在 `pm3_tests.sh si3` 的 tcp、serial 两个阶段独立核对。

## 结果分层

| 结论 | 来自 | 不代表 |
|---|---|---|
| 端口逐字节按协议应答，整帧 16384 字节与数字输入逐字节一致 | RTL 仿真 | 板上的电气与走线延迟 |
| 同上，带上单元延迟，慢角 MAX 与快角 MIN | 布线后网表仿真 | 板级走线、nRF 引脚的边沿、电源噪声 |
| 13 % guard 满足，14 % 起建立失败 | 同一检查点的 STA | 器件实际的工艺角与温度 |
| 固件事务层（`src/pm3_fpga_spi.c`）能认出两种端口并给出可区分的失败原因 | 罐装单测 + 把同一份 C 代码按顺序重放到上面的轨迹上 | 时序 |
| `CMD_SI3_FRAME` 经 PM3 协议到主机，取消、重复请求、换帧、断链都不交付拼接数据 | 设备仿真与主机 harness，走 TCP 与 com0com 虚拟串口对 | FPGA 本身；线上的时间只是模型的时钟 |
| 采样时钟的质量、ADC 的实际孔径、走线偏斜、四路 TX 的关断电平 | — | **必须首板实测** |

## 复跑命令、退出码与日志

```sh
# proxmark3-port 仓库根目录。si3 入口四个阶段：unit、tcp、serial、design
./tools/pm3_tests.sh si3
# 只改了固件或 Python：复用与本 RTL 一致的轨迹和网表，不再跑仿真与构建，只重跑 STA（半分钟）；全程约 3 分钟
PM3_SI3_TRACES=轨迹目录 PM3_SI3_NETLIST=build目录 ./tools/pm3_tests.sh si3
python zephyr/pm3_card_s1_si2/tests/host/run_si3.py --only unit --traces 轨迹目录
python zephyr/pm3_card_s1_si2/tests/host/run_si3.py --only tcp --only serial
python zephyr/pm3_card_s1_si2/tests/host/run_si3.py --stamp 轨迹目录   # 记录轨迹属于现在的 RTL 与测试台

# 只用本仓库与 Vivado 2025.2
vivado -mode batch -source fpga/si3/tools/si3_sim.tcl  -tclargs WORK_DIR 4m full nominal rtl
vivado -mode batch -source fpga/si3/tools/si3_sim.tcl  -tclargs WORK_DIR 4m short nominal NETLIST_DIR slow
vivado -mode batch -source fpga/si3/tools/si3_build.tcl -tclargs BUILD_DIR 13
vivado -mode batch -source fpga/si3/tools/si3_check.tcl -tclargs BUILD_DIR/design.dcp STA_DIR 10 12 13 14 20
python -I fpga/si3/tools/si3_trace_check.py WORK_DIR/trace.txt
```

不带 `PM3_SI3_TRACES` 的全量入口自己跑仿真和构建：RTL 五次各几分钟以内，网表的两个短运行各约一刻钟，网表的整帧运行约两个半小时（本机 21:34 到 00:04）。

退出码：0 全部通过；1 有检查失败；2 环境缺东西、**没有测**（Vivado、卡的 RTL、轨迹文件、编译器），串口对不存在时则退出 0 且最后一行写明 `the serial pair NOT TESTED`；3 测试自身失序。`--only` 没选的阶段写明 `SKIPPED by request`。最后一行是判据。

RTL 或测试台改了，要重跑受影响的行为仿真和快慢两角的门级检查：轨迹目录里的 `design_sha256.txt` 与 `fpga/si3` 现在的文件不符时，`run_si3.py --traces` 退出 2，不重放。只改固件或 Python 时不需要。

本轮本机的留档位置（仓库之外）：

| 内容 | 位置 |
|---|---|
| 13 % 构建与位流 | `D:\360Downloads\.pm3-si2-build\item3\build13j\`（`verdict.txt`、各报告、`design.dcp`、`post.v`、`slow.sdf`、`fast.sdf`、`si3_frame.bit`） |
| 留档的 STA（0、10、13、14、20 %） | `D:\360Downloads\.pm3-si2-build\item3\sta13j\`（`sta.txt`、`budget.txt`、`guard_*\`）；入口每次重跑的 STA 在工作目录的 `sta\` |
| 八次仿真（`final3`） | `D:\360Downloads\.pm3-si2-build\item3\final3\<运行名>\`（`trace.txt`、`run.log`、`xsim.log`），`design_sha256.txt` 记录它们属于现在的 RTL 与测试台 |
| `./tools/pm3_tests.sh si3` 的整份输出 | `D:\360Downloads\.pm3-si2-build\final-reports-si3\si3_frame_path.log`（2026-12-07 12:14，退出 0，74 s；复核修改固件之后重跑，设计文件没改） |
| 固件层单测与串口模拟 | `D:\360Downloads\.pm3-si2-build\final-reports-si3\` |
