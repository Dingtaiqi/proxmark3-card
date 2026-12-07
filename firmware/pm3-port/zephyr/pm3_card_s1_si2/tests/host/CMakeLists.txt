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

# Board-less loopback of the PM3 protocol: the firmware's protocol core
# behind a TCP socket or one end of a virtual serial pair (pm3_device_sim),
# against upstream comms.c and uart backend (pm3_client_harness, and
# pm3_board_selftest, the digital self-test of a board from a COM port). They
# are compiled from the tree, the device side from the same files as the
# firmware.
#   cmake -G Ninja -DCMAKE_C_COMPILER=<cc> -B build .
#   ninja -C build
#   python run_loopback.py
cmake_minimum_required(VERSION 3.20.0)
project(pm3_loopback C)

get_filename_component(PM3_ROOT ${CMAKE_CURRENT_SOURCE_DIR}/../../../.. ABSOLUTE)
set(PM3_BIGBUF_SIZE 32768 CACHE STRING "BigBuf of the simulated device, bytes")
# Shorter than the 30 s of the firmware, so a run sees the rails go off by themselves
set(PM3_POWER_HOLD_MS 3000 CACHE STRING "Hold of the digital domain in the simulated device, ms")

include(${PM3_ROOT}/zephyr/cmake/PM3Version.cmake)
include(${PM3_ROOT}/zephyr/cmake/PM3DeviceSources.cmake)
include(${PM3_ROOT}/zephyr/cmake/PM3FpgaImage.cmake)
pm3_generate_version(${CMAKE_CURRENT_BINARY_DIR}/version_pm3.c)
# A bitstream of the shape of a Xilinx .bit file, for the configuration path.
# Its bits are checked one by one by the model of the FPGA.
pm3_embed_fpga_image(SYNTHETIC ${CMAKE_CURRENT_BINARY_DIR})

# The two wrappers compile files of the tree, as do crc16.c and friends in PM3_DEVICE_SOURCES
set(PM3_DEVICE_TREE_SOURCES
    ${PM3_APP_DIR}/src/upstream_cmd.c
    ${PM3_APP_DIR}/src/upstream_commonutil.c
    ${PM3_ROOT}/common/crc16.c
    ${PM3_ROOT}/common/crc32.c
    ${PM3_ROOT}/common_arm/usb/usb_read_ng.c
)
add_executable(pm3_device_sim
    sim/device_sim.c
    sim/device_model.c
    sim/fpga_spi_model.c
    sim/fpga_frame_model.c
    sim/board_host.c
    ${CMAKE_CURRENT_BINARY_DIR}/version_pm3.c
    ${CMAKE_CURRENT_BINARY_DIR}/fpga_image.c
    ${PM3_DEVICE_SOURCES}
)
# The board's end of a virtual serial pair, in place of the socket with --serial
if (WIN32)
    target_sources(pm3_device_sim PRIVATE sim/serial_link.c)
endif ()
target_include_directories(pm3_device_sim PRIVATE ${PM3_DEVICE_INCLUDES} ${CMAKE_CURRENT_SOURCE_DIR}
    ${CMAKE_CURRENT_BINARY_DIR})
target_compile_definitions(pm3_device_sim PRIVATE ${PM3_DEVICE_DEFINITIONS})

# The client, as far as the protocol reaches: comms.c needs ui.c and util.c
# for logging and a few helpers, client_stubs.c stands in for those. The
# harness and the board self-test tool are both built on it.
set(CLIENT ${PM3_ROOT}/client/src)
set(CLIENT_TREE_SOURCES
    ${CLIENT}/comms.c
    ${CLIENT}/uart/uart_common.c
    ${CLIENT}/uart/ringbuffer.c
    ${PM3_ROOT}/common/crc16.c
    ${PM3_ROOT}/common/crc32.c
    ${PM3_ROOT}/common/commonutil.c
)

# A host program that talks to a device the way the client of the tree does.
# What it gets beyond that is in ARGN.
function(add_pm3_host_client target)
    add_executable(${target} ${ARGN}
        harness/client_stubs.c
        ${CMAKE_CURRENT_BINARY_DIR}/version_pm3.c
        ${CLIENT_TREE_SOURCES}
    )
    target_include_directories(${target} PRIVATE
        ${CMAKE_CURRENT_SOURCE_DIR}
        ${CMAKE_CURRENT_SOURCE_DIR}/harness
        ${PM3_APP_DIR}/src
        ${PM3_ROOT}/common
        ${PM3_ROOT}/include
        ${CLIENT}
        ${CLIENT}/uart
    )
    if (WIN32)
        target_sources(${target} PRIVATE ${CLIENT}/uart/uart_win32.c)
        # comms.c includes <pthread.h>: a Windows toolchain without pthreads takes the shim
        target_include_directories(${target} BEFORE PRIVATE shim)
        target_link_libraries(${target} PRIVATE ws2_32)
    else ()
        target_sources(${target} PRIVATE ${CLIENT}/uart/uart_posix.c)
        target_link_libraries(${target} PRIVATE pthread)
    endif ()
    target_compile_definitions(${target} PRIVATE _CRT_SECURE_NO_WARNINGS)
    target_compile_options(${target} PRIVATE -Wall -Wextra -Werror)
endfunction()

# The harness compares what came from the FPGA with the test source, pm3_fpga_testsrc.c
add_pm3_host_client(pm3_client_harness
    harness/client_harness.c
    ${PM3_APP_DIR}/src/pm3_fpga_testsrc.c
)
target_compile_definitions(pm3_client_harness PRIVATE PM3_BIGBUF_SIZE=${PM3_BIGBUF_SIZE})

# The digital self-test of a board from one COM port, for the first board. It
# computes the test source itself. The hold of the digital domain is the one
# of this build: with the firmware's 30 s for the board, the 3 s of the sim in
# the loopback, where a stalled command shows the hold being asked for again.
add_pm3_host_client(pm3_board_selftest
    tools/board_selftest.c
    ${PM3_APP_DIR}/src/pm3_fpga_testsrc.c
)
target_compile_definitions(pm3_board_selftest PRIVATE PM3_POWER_HOLD_MS=${PM3_POWER_HOLD_MS})

if (WIN32)
    list(APPEND CLIENT_TREE_SOURCES ${CLIENT}/uart/uart_win32.c)
    target_link_libraries(pm3_device_sim PRIVATE ws2_32)
endif ()

# The CRT's advice on strncat and the like is for Windows only, the tree does not take it
target_compile_definitions(pm3_device_sim PRIVATE _CRT_SECURE_NO_WARNINGS)
target_compile_options(pm3_device_sim PRIVATE -Wall -Wextra -Werror)

# The transaction layer of the firmware against the trace of the simulated RTL:
# the layer, the test source it is compared with, and the tool that drives them.
add_executable(pm3_spi_trace
    tools/spi_trace.c
    ${PM3_APP_DIR}/src/pm3_fpga_spi.c
    ${PM3_APP_DIR}/src/pm3_fpga_testsrc.c
    sim/fpga_spi_model.c
)
# The model answers in the record mode, see tools/spi_trace.c
target_include_directories(pm3_spi_trace PRIVATE ${PM3_APP_DIR}/src ${CMAKE_CURRENT_SOURCE_DIR}
    ${CMAKE_CURRENT_SOURCE_DIR}/sim)
target_compile_definitions(pm3_spi_trace PRIVATE _CRT_SECURE_NO_WARNINGS)
target_compile_options(pm3_spi_trace PRIVATE -Wall -Wextra -Werror)

# The transaction layer of the firmware against the trace of the frame port of
# PM3-Card-SI3 and against canned replies, tools/si3_frame_probe.c.
# run_si3.py runs it.
add_executable(pm3_si3_probe
    tools/si3_frame_probe.c
    ${PM3_APP_DIR}/src/pm3_fpga_spi.c
)
target_include_directories(pm3_si3_probe PRIVATE ${PM3_APP_DIR}/src)
target_compile_definitions(pm3_si3_probe PRIVATE _CRT_SECURE_NO_WARNINGS)
target_compile_options(pm3_si3_probe PRIVATE -Wall -Wextra -Werror)

# ringbuffer.c defines helpers as plain inline next to declarations without
# it. GCC, the compiler of the tree's own builds, emits external definitions
# for those; clang gives them Microsoft semantics under this ABI and leaves
# out the ones the file itself does not call. Without the keyword they are
# ordinary functions for both.
set_source_files_properties(${CLIENT}/uart/ringbuffer.c PROPERTIES COMPILE_DEFINITIONS "inline=")

# The files of the tree are judged by the warning policy of their own builds,
# common_arm/Common.cmake. The same warnings stay visible here, but do not
# stop this build.
set_source_files_properties(${PM3_DEVICE_TREE_SOURCES} ${CLIENT_TREE_SOURCES} PROPERTIES COMPILE_OPTIONS
    "-Wno-error=sign-compare;-Wno-error=deprecated-declarations;-Wno-error=unused-parameter")

if (CMAKE_C_SIMULATE_ID STREQUAL "MSVC")
    # The two NG preambles end in a 1-bit bool behind a 15-bit uint16_t. GCC,
    # the compiler of the firmware and of the client's own builds, packs both
    # into one 16-bit unit; with the MSVC ABI the bool gets a byte of its own
    # and every NG frame grows by one. For this build alone the bool takes the
    # type of the field in front of it, which lays out the same under both
    # rules. The static asserts of pm3_core.c and of the harness watch it.
    file(READ ${PM3_ROOT}/include/pm3_cmd.h pm3_cmd)
    # counted without the semicolon: a match ending in one splits into two list elements
    string(REGEX MATCHALL "bool ng : 1" ng_bitfields "${pm3_cmd}")
    list(LENGTH ng_bitfields ng_bitfield_count)
    if (NOT ng_bitfield_count EQUAL 2)
        message(FATAL_ERROR "pm3_cmd.h has ${ng_bitfield_count} 'bool ng : 1' bitfields, expected the two of the preambles")
    endif ()
    string(REPLACE "bool ng : 1;" "uint16_t ng : 1;" pm3_cmd "${pm3_cmd}")
    file(WRITE ${CMAKE_CURRENT_BINARY_DIR}/shim/pm3_cmd.h "${pm3_cmd}")
    foreach (target IN ITEMS pm3_device_sim pm3_client_harness pm3_board_selftest)
        target_include_directories(${target} BEFORE PRIVATE ${CMAKE_CURRENT_BINARY_DIR}/shim)
    endforeach ()
endif ()
