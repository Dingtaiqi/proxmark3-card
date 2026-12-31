set -eu
D="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$D"
unset PYTHONPATH
export PATH="$D/venv/bin:$D/tools/usr/bin:/usr/bin:/bin"
export LD_LIBRARY_PATH="$D/tools/usr/lib/x86_64-linux-gnu:/usr/lib/x86_64-linux-gnu"
export ZEPHYR_BASE="$D/sdk/zephyr"
export Zephyr_DIR="$D/sdk/zephyr/share/zephyr-package/cmake"
export ZEPHYR_TOOLCHAIN_VARIANT=gnuarmemb GNUARMEMB_TOOLCHAIN_PATH="$D/tools/usr"
export XDG_CACHE_HOME="$D/cache"
export HOME="$D/home"
mkdir -p "$HOME" "$D/tools/usr/arm-none-eabi"
if [ ! -e "$D/tools/usr/arm-none-eabi/include" ];then ln -s ../include/newlib "$D/tools/usr/arm-none-eabi/include";fi
if [ ! -e "$D/tools/usr/arm-none-eabi/lib" ];then ln -s ../lib/arm-none-eabi/newlib "$D/tools/usr/arm-none-eabi/lib";fi
export ZMODS="$D/sdk/modules/hal/nordic;$D/sdk/modules/hal/cmsis;$D/sdk/modules/hal/cmsis_6"
export IVLROOT="$D/tools/usr/lib/x86_64-linux-gnu/ivl"
export LC_ALL=C.UTF-8
