set -eu
source "$(dirname "$0")/prepare.sh"
cmake -S rail_bench -B "$1" -GNinja -DBOARD=pm3_card_s1f/nrf52840 -DBUILD_VERSION=4.4.2-33fa6a7aac6a -DCONFIG_BUILD_OUTPUT_HEX=y -DCONFIG_BUILD_OUTPUT_BIN=y -DZEPHYR_MODULES="$ZMODS" -DZephyr_DIR="$Zephyr_DIR" -DPython3_EXECUTABLE="$D/venv/bin/python" -DDTC="$D/tools/usr/bin/dtc" -DZEPHYR_TOOLCHAIN_VARIANT=gnuarmemb -DGNUARMEMB_TOOLCHAIN_PATH="$GNUARMEMB_TOOLCHAIN_PATH"
cmake --build "$1" --parallel 12
