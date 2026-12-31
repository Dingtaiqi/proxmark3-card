# R9G v11 深度全波、完整 RTL/固件与 GPU 渲染汇总（Waves 5–7）

目录：`D:\360Downloads\promark3.5\outputs\r9g-v11-sim-20261229\14-深度全波与固件渲染\`
总览看板：`D:\360Downloads\promark3.5\outputs\r9g-v11-sim-20261229\R9G-v11-全仿真总览看板.html`

## 1. Wave 5：真实 6 层板 3D 全波 `openEMS` 串扰 + `AE1` 天线 3D 远场

### 1.1 Wave 5A — 真实 6 层跨槽 3D 全波串扰（无源性 `0.9933–0.9958` 严格通过）
- **结果文件**：`wave5_fullwave/wave5a_3d_crosstalk.json`、`wave5_fullwave/wave5a_3d_crosstalk_openems.png`
- **`ADC_D6` vs `TX_HF_5V`（实板 8.25 mm L1/L2 正交叠层跨槽 vs 理想完整 L2 地平面）**：
  - 理想完整 L2 地平面：`NEXT @ 500 MHz = -45.31 dB`，`13.56 MHz 5.0 V (tr=1.5 ns)` 感应峰值 **`6.37 mV`**（`1.0 ns` 为 `9.65 mV`）。
  - **实板 L1/L2 跨槽结构**：`NEXT @ 500 MHz = -18.14 dB`（升高 `27.2 dB`），`13.56 MHz 5.0 V (tr=1.5 ns)` 感应峰值 **`148.21 mV`**（`FEXT = 5.29 mV`；快边沿 `1.0 ns` 为 **`221.95 mV`**）。
  - **工程结论**：L2 地槽确实把近端串扰放大了约 **23 倍**，但距离 `3.3 V LVCMOS` 约 `800 mV` 噪声容限仍有 **5.4 倍裕量**（`1.0 ns` 为 `3.6 倍`），**不构成打板阻塞项**，首板用示波器顺手复核 `R74 / ADC_D6` 即可。
- **`CLK27` vs `LF_ENV`（L4 带状线 10 mm，实板 L3 分割 vs 理想双地）**：
  - 理想双地：`NEXT = 55.51 mV` / `FEXT = 10.26 mV`（`27.12 MHz 3.3 V, 1.5 ns`）。
  - 实板 L3 分割：`NEXT = 69.50 mV` / `FEXT = 23.11 mV`（远端串扰增至 2.25 倍，但在 `LF_ENV` 低通检波后端无实质影响）。

### 1.2 Wave 5B — `AE1`（华新科 `RFECA3216060A1T`）实板净空区 3D 全波 + NF2FF
- **结果文件**：`wave5_fullwave/wave5b_ae1_3d_antenna.json`、`wave5_fullwave/wave5b_ae1_3d_radiation.png`
- **建模边界声明**：`RFECA3216060A1T` 内部多层银浆螺旋细节未公开，本组采用同尺寸 LTCC 陶瓷代理模型置于实板 `8.50 × 3.45 mm` 净空区与 `41.9 × 52.7 mm` 地平面上；**绝对效率值不代表原厂参考板实测值（原厂标称约 55–65%）**，核心工程价值在于 **5 组工况间的相对频偏与外壳衰减对比**：
  - `bare_dk42`（基准免费 FR-4 `Dk = 4.2`）：`f_res = 2.440 GHz`，`S11 @ 2.44 GHz = -28.71 dB`。
  - `bare_dk38`（免费 FR-4 偏低 `Dk = 3.8`）：`f_res = 2.520 GHz`（**`+80 MHz`** 漂移），`S11 @ 2.44 GHz = -4.56 dB`，相对增益跌 `1.77 dB`。
  - `bare_dk46`（免费 FR-4 偏高 `Dk = 4.6`）：`f_res = 2.370 GHz`（**`-70 MHz`** 漂移），`S11 @ 2.44 GHz = -5.22 dB`，相对增益跌 `1.64 dB`。
  - `metal_back_3mm`（全尺寸裸铝背板贴近 3 mm）：`AE1` 正背后镜像电流短路，辐射效率近乎归零。
  - **`hybrid_al_abs_case`（推荐混合外壳：铝壳止于 `Y = 46.5 mm` + `AE1` 区 ABS 透波窗 + 线圈半区 0.25 mm 铁氧体）**：`f_res = 2.425 GHz`（仅漂 `-15 MHz`），`S11 @ 2.44 GHz = -18.60 dB` 保持深匹配，完全规避裸金属屏蔽，且数字区铝壳同时将 `U5` 满载温升从 `96.6 °C` 压至 `53.8 °C`！
- **实板建议**：保留 `C43 / L1 / C44` 0402 匹配元件的可替换性，若免费 FR-4 批次 `Dk` 偏离 `4.2` 导致 BLE 边缘信道 RSSI 偏弱，仅需微调 1 颗匹配电感/电容即可拉回 `2.44 GHz`。

## 2. Wave 6：完整 FPGA RTL 回归（7/7 全通）+ Host C 单元测试（3/3 全通）+ 3 套 `pm3-port` 固件构建 + `D13` 闭环核对
- **结果文件**：`wave6_rtl_fw/wave6_rtl_firmware_summary.json`
- **FPGA RTL 回归（Icarus Verilog 11.0 + Python 黄金模型，仅对隔离副本做零语义改动语法适配，原仓库零修改）**：
  1. `lf_bus_tb`：**PASS**（JTAG USER2 邮箱控制）
  2. `lf_tb_20modes`：**PASS**（`125/134/250/375/500 kHz` × 4 占空比共 20 档载波 + `AFE_PERMIT` 立即静音）
  3. `si3_iq_tb` + `si3_iq_model.py check`：**PASS**（16 组工况 / **1,024,000 采样点 / 5,422 对 I/Q 输出与 Python 黄金模型逐比特零误差**）
  4. `si3_top_4M_short`：**PASS**（122 笔 SPI 事务、700 帧字节 0 差异）
  5. `si3_top_8M_short`：**PASS**（158 笔 SPI 事务、700 帧字节 0 差异）
  6. `adc27_selftest_4M`：**PASS**（完整 `adc27_top` @ 4 MHz，Setup 裕量 `+73.805 ns`）
  7. `adc27_selftest_8M`：**PASS**（完整 `adc27_top` @ 8 MHz，Setup 裕量 `+11.253 ns`）
- **Host C 单元测试（Linux GCC 11）**：
  - `si3_frame_probe --canned`：**PASS（73/73 项协议边界检查全通）**
  - `power_sequence_test`：**PASS**
  - `window_test`：**PASS**
- **3 套完整 `pm3-port` Zephyr 固件镜像（HEX / BIN / ELF 均已拉回本地）**：
  - `R9G-v11-pm3_si3_frame.{hex,bin,elf}`（嵌入 `si3_frame.bit`）：FLASH `305,500 B (29.13%)` / RAM `61,256 B (23.37%)`
  - `R9G-v11-pm3_si3_stream.{hex,bin,elf}`（嵌入 `si3_stream.bit`）：FLASH `376,060 B (35.86%)` / RAM `61,256 B (23.37%)`
  - `R9G-v11-pm3_si2_selftest_b.{hex,bin,elf}`（嵌入 `adc27_selftest_b.bit`）：FLASH `383,224 B (36.55%)` / RAM `61,256 B (23.37%)`
- **`U5.D13` 跨层核对闭环**：原理图网表 `SAM_DIN` = nRF52840 `P1.00`（经下拉电阻 `R78`）= `pins.xdc` 的 `AFE_PERMIT` = `si3.xdc` 的 `START_TEST`；同物理网络、仅逻辑别名不同，且软硬件三重下拉保证上电默认安全关闭。

## 3. Wave 7：RTX 3060 12 GB OptiX 光追 3D 渲染 + 离线交互总览看板
- **GPU 渲染引擎**：Blender 4.2.9 LTS Cycles `OPTIX (NVIDIA GeForce RTX 3060)`，1920×1280，96 采样 AI 降噪，真实还原全部 280 颗器件、双面沉金线圈与净空区：
  - `gpu_renders/render1_pcb_hero_top_gpu.png`（顶面 3/4 实体图）
  - `gpu_renders/render2_pcb_bottom_gpu.png`（背面 3/4 实体图）
  - `gpu_renders/render3_hybrid_enclosure_exploded_gpu.png`（铝散热盖 + U5 1 mm 导热垫 + ABS 透波窗 + 0.25 mm 铁氧体片爆炸装配图）
- **统一离线交互大屏**：`R9G-v11-全仿真总览看板.html`（汇总 01–14 全部图表、数据表、固件下载链接及可勾选保存的 10 项首板验收清单）。
