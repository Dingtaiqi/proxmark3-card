# SI3-R9G-PROTO v11 全链路仿真与验证数据包

本目录归档 **SI3-R9G-PROTO v11**（6 层 1.6 mm ENIG + POFV，XC7S15 + nRF52840，双频 RFID + BLE 2.4 GHz）进入首板试制前的完整仿真、RTL 回归、国产替代 A/B 对比、固件构建及 3D 渲染验证产物（已精简剔除重复 ZIP 归档、第三方 SDK 源码包及临时缓存）。

## 快捷入口

- **离线交互总览看板**：[`R9G-v11-全仿真总览看板.html`](R9G-v11-全仿真总览看板.html)（含全部图表、红绿灯结论、固件下载与 10 项可勾选首板实测清单）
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
| `code` | 复算脚本与校验索引 |
