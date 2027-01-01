# SI3-R9G-PROTO v11 全链路仿真与验证数据包

本目录归档 **SI3-R9G-PROTO v11**（6 层 1.6 mm ENIG + POFV，XC7S15 + nRF52840，双频 RFID + BLE 2.4 GHz）进入首板试制前的仿真、RTL 回归、国产替代 A/B 对比、固件构建及 3D 渲染验证产物。任务 15–16 保留完整分析、13 张高清图、首板记录表、逐网几何和核心数据，原始场记录、网表、日志与波形仅保存在本地。

## 跨版本更新

[任务 17 · v11 谐波与自干扰](17-13p56MHz谐波与板内自干扰EMI/13p56MHz谐波与板内自干扰EMI报告.md) · [数据](17-13p56MHz谐波与板内自干扰EMI/results/) · [首板复核记录](17-13p56MHz谐波与板内自干扰EMI/首板复核记录.csv) · [校验清单](17-13p56MHz谐波与板内自干扰EMI/SHA256SUMS.txt)

[当前硬件 v12](../../hardware/si3/r9g-v12/) 已增加 C129 并移动 C70。请到[任务 18](../r9g-v12/)查看新铜面的复算，或打开[看板第 8 页](R9G-v11-全仿真总览看板.html#t8)。下方测点与频率建议以 v11 为基准。

## 首板优先检查

**U15 电源旁路**　v11 的 U15.4 接 AFE_5V。最近的同网 100 nF 电容 C75.1 相距 18.51 mm，超出 [Microchip 数据表第 17 页](https://ww1.microchip.com/downloads/aemDocuments/documents/MSLD/ProductDocuments/DataSheets/MCP6291-Family-Data-Sheet-DS20001812G.pdf#page=17)建议的 2 mm。测 U15.4 对 U15.11 的纹波，保留 5–10、20–25、40 MHz 频谱和探头条件。此项是几何偏差，尚无实板振荡结论。

**上电与接口**　U6 的 VBUS 在 U9 前，抓首峰并记录插入 100 ms 后的电压。起步采用 1 m 以内的屏蔽线、90 Ω 差分、供电与回流各 22 AWG 或更粗。QSPI 用高驱动 16 MHz，SPI 与 CFG 各 4 MHz，SWD 从 1 MHz 开始。频率是联调建议，未修改固件。

- [第 7 页 · 数据线 SI 与 EMI 预合规](R9G-v11-全仿真总览看板.html#t7) · [任务 15 报告](15-数据线与USB线缆SI/数据线与USB线缆SI复核.md) · [任务 16 报告](16-EMI与电源模拟补全/EMI与电源模拟补全报告.md)
- [逐网走线表](15-数据线与USB线缆SI/datalines_geometry.csv) · [首板摸底记录](16-EMI与电源模拟补全/首板摸底记录.csv) · [U15 旁路图](16-EMI与电源模拟补全/figures/16D_U15旁路与供电.png)

在本地保留本目录层级，用浏览器打开看板。传导、辐射与稳定性结果用于安排实测，未经暗室认证或闭环实测。图表中的探头位置及改动情景均针对冻结的 v11，不能代替后续布局的复核。

## 快捷入口

- **离线交互总览看板**：[`R9G-v11-全仿真总览看板.html`](R9G-v11-全仿真总览看板.html)（8 个标签页、图表放大、固件下载及 首板实测清单）
- **首板交互测点定位图**：[`R9G-v11-测点定位.html`](R9G-v11-测点定位.html)（覆盖 7 组测试、36 个测点、52 个阻焊开窗焊盘）
- **RFID 双频线圈 3D 电磁报告**：[`09-RFID线圈电磁/overnight/OVERNIGHT_3D_EM_REPORT.md`](09-RFID线圈电磁/overnight/OVERNIGHT_3D_EM_REPORT.md)
- **全板深度仿真补全（Waves 1–4）**：[`13-全板深度仿真补全/WAVE1_4_SUMMARY.md`](13-全板深度仿真补全/WAVE1_4_SUMMARY.md)
- **3D 全波串扰 / AE1 远场 / RTL 与固件 / GPU 渲染（Waves 5–7）**：[`14-深度全波与固件渲染/WAVE5_7_SUMMARY.md`](14-深度全波与固件渲染/WAVE5_7_SUMMARY.md)

## 目录索引

| 目录 | 验证内容 |
|---|---|
| `01-版图输入` ~ `08-时钟耦合` | 六层铜面版图提取、模拟前端 AC、USB 入口 1,224 组充电/储能、2D/3D 截面与电源压降、U9 3D 静电寄生、稳态热、时钟串扰对照 |
| `09-RFID线圈电磁` | HF 13.56 MHz / LF 125–500 kHz 三维麦克斯韦 FEM（NGSolve）、openEMS 共形全波 SRF、4 金属×7 距离失谐与铁氧体寻优、2,000 次蒙特卡洛与 RX 解调、BLE 免费 FR-4 `Dk` 灵敏度 |
| `10-国产BOM电源对比` | 原版 vs 国产替代核价 BOM（C42 16V / 长江微电 L2–L5 / C16 & C52 偏压敏感性）ngspice A/B 对比 |
| `11-首板固件与FPGA核对` | 独立电源自检台架固件（`R9G-v11-nRF52840-POWER-ONLY.hex/.bin`）及 U5 196 球四版网表逐球电气核对 |
| `13-全板深度仿真补全` | Wave 1（80 MSPS ADC/时钟眼图与时序）、Wave 2（7 轨 83 颗电容 PDN 阻抗）、Wave 3（14 芯片 3D 瞬态热与塑料/铝外壳对比）、Wave 4（非线性 `D1`/TVS 热插拔 + `+8 kV` ESD + 2.4G EMI） |
| `14-深度全波与固件渲染` | Wave 5（真实 6 层跨槽 3D 全波串扰 + `AE1` 5 工况 3D NF2FF 远场）、Wave 6（7/7 FPGA RTL 全通 + 3/3 Host C 单元测试 + 3 套 `pm3-port` Zephyr 固件 HEX/BIN + `D13` 核对）、Wave 7（RTX 3060 OptiX 3D 实体与混合外壳渲染） |
| [15-数据线与USB线缆SI](15-数据线与USB线缆SI/) | 5,855 个电路算例。USB 正反插和线损、Flash 主路与支路、SPI 时序、配置与 SWD 飞线。详见 [数值摘要](15-数据线与USB线缆SI/results/summary15.json) |
| [16-EMI与电源模拟补全](16-EMI与电源模拟补全/) | 1,171 个电路算例、7 个全波模型。LISN、线缆共模与磁环、5 mm 近场热点、LC 与偏压、U15 供电和 U27 翻转。详见 [数值摘要](16-EMI与电源模拟补全/results/summary16.json) |
| [17-13p56MHz谐波与板内自干扰EMI](17-13p56MHz谐波与板内自干扰EMI/) | 任务 17，三张图、场强、积分面与电源回路复核、功率电感敏感性。原始波形和全量参数表留在本地。 |
| `code` | 复算脚本与校验索引 |
