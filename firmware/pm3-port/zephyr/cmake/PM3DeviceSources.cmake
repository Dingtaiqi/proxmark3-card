# Copyright (C) Proxmark3 contributors. See AUTHORS.md for details.
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

# The device side of the PM3 protocol. The firmware and the host loopback
# test compile these files, so the test covers what goes into the image.
# The caller sets PM3_ROOT, PM3_BIGBUF_SIZE and PM3_POWER_HOLD_MS before
# including this file.
set(PM3_APP_DIR ${PM3_ROOT}/zephyr/pm3_card_s1_si2)

set(PM3_DEVICE_SOURCES
    ${PM3_APP_DIR}/src/pm3_bigbuf.c
    ${PM3_APP_DIR}/src/pm3_core.c
    ${PM3_APP_DIR}/src/pm3_fpga.c
    ${PM3_APP_DIR}/src/pm3_fpga_spi.c
    ${PM3_APP_DIR}/src/pm3_fpga_testsrc.c
    ${PM3_APP_DIR}/src/pm3_power.c
    ${PM3_APP_DIR}/src/pm3_usb.c
    ${PM3_APP_DIR}/src/upstream_cmd.c
    ${PM3_APP_DIR}/src/upstream_commonutil.c
    ${PM3_ROOT}/common/crc16.c
    ${PM3_ROOT}/common/crc32.c
    ${PM3_ROOT}/common_arm/usb/usb_read_ng.c
)

# armsrc stays off the include path: its private string.h would replace the
# libc one, compat/ holds the one header a tree source needs instead of it
set(PM3_DEVICE_INCLUDES
    ${PM3_APP_DIR}/compat
    ${PM3_APP_DIR}/src
    ${PM3_ROOT}/common
    ${PM3_ROOT}/common_arm
    ${PM3_ROOT}/common_arm/usb
    ${PM3_ROOT}/include
)

# ON_DEVICE is what makes pm3_cmd.h the device side of the protocol
set(PM3_DEVICE_DEFINITIONS
    ON_DEVICE
    PM3_BIGBUF_SIZE=${PM3_BIGBUF_SIZE}
    PM3_POWER_HOLD_MS=${PM3_POWER_HOLD_MS}
)
