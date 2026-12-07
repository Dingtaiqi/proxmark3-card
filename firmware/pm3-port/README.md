# nRF52840 的 PM3 设备端移植

本目录按上游 Proxmark3 提交 `1f335b40a3338ca4567fcd17221f04f689485c0c` 保存移植源码。`zephyr/` 包含板定义、固件、主机回环和 SPI 测试。`pm3-tests.patch` 给该提交的测试脚本增加 `loopback`、`board`、`rtl`、`si3` 四个入口。

从卡片仓库根目录，在 Windows Git Bash 中将移植放入一份新的上游检出：

```sh
card=$(pwd)
git clone https://github.com/RfidResearchGroup/proxmark3.git ../proxmark3-port
cd ../proxmark3-port
git switch --detach 1f335b40a3338ca4567fcd17221f04f689485c0c
cp -R "$card/firmware/pm3-port/zephyr" .
git apply --check "$card/firmware/pm3-port/pm3-tests.patch"
git apply "$card/firmware/pm3-port/pm3-tests.patch"
export PM3_CARD_FPGA="$(cygpath -am "$card/fpga")"
SKIPUV=1 ./tools/pm3_tests.sh loopback
```

嵌入仓库提供的 SI3 单帧位流时，在同一个终端进入应用目录构建：

```sh
cd zephyr/pm3_card_s1_si2
python build.py --bitstream "$PM3_CARD_FPGA/si3/prebuilt/si3_frame.bit"
```

构建环境、串口模拟、Vivado 仿真和各入口的要求见[移植说明](zephyr/README.md)。旧日志中的盘符对应开发机。源文件保留各自的版权声明，见[随附许可证](LICENSE.txt)。
