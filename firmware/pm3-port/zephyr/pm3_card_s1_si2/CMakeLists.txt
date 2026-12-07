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

cmake_minimum_required(VERSION 3.20.0)

list(APPEND BOARD_ROOT ${CMAKE_CURRENT_SOURCE_DIR})
# The binding of the self-test port of the FPGA
list(APPEND DTS_ROOT ${CMAKE_CURRENT_SOURCE_DIR})
find_package(Zephyr REQUIRED HINTS $ENV{ZEPHYR_BASE})
project(pm3_card_s1_si2 LANGUAGES C)

# The frames on the wire are the upstream ones: the device protocol sources
# are compiled from the tree, like the AT91 and AT32 firmware does.
get_filename_component(PM3_ROOT ${CMAKE_CURRENT_SOURCE_DIR}/../.. ABSOLUTE)

include(${PM3_ROOT}/zephyr/cmake/PM3Version.cmake)
pm3_generate_version(${CMAKE_CURRENT_BINARY_DIR}/version_pm3.c)

# The board and USB layers are the firmware's own, the protocol is shared with tests/host
set(PM3_BIGBUF_SIZE ${CONFIG_PM3_BIGBUF_SIZE})
math(EXPR PM3_POWER_HOLD_MS "${CONFIG_PM3_POWER_HOLD_S} * 1000")
include(${PM3_ROOT}/zephyr/cmake/PM3DeviceSources.cmake)

# A Xilinx .bit file becomes an array of the image, the firmware configures
# the FPGA from it. Without one the firmware answers CMD_SI2_FPGA_LOAD with
# "not implemented" and everything else works the same.
set(PM3_FPGA_BITSTREAM "" CACHE FILEPATH "Xilinx .bit file to embed in the firmware")

target_sources(app PRIVATE
    src/board_nrf52840.c
    src/main.c
    src/usb_cdc_zephyr.c
    ${CMAKE_CURRENT_BINARY_DIR}/version_pm3.c
    ${PM3_DEVICE_SOURCES}
)

target_include_directories(app PRIVATE ${PM3_DEVICE_INCLUDES})
target_compile_definitions(app PRIVATE ${PM3_DEVICE_DEFINITIONS})

if(PM3_FPGA_BITSTREAM)
    include(${PM3_ROOT}/zephyr/cmake/PM3FpgaImage.cmake)
    pm3_embed_fpga_image(${PM3_FPGA_BITSTREAM} ${CMAKE_CURRENT_BINARY_DIR})
    target_sources(app PRIVATE ${CMAKE_CURRENT_BINARY_DIR}/fpga_image.c)
    target_include_directories(app PRIVATE ${CMAKE_CURRENT_BINARY_DIR})
    target_compile_definitions(app PRIVATE PM3_FPGA_IMAGE_EMBEDDED)
endif()
