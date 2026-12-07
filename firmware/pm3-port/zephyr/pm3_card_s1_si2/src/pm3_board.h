//-----------------------------------------------------------------------------
// Copyright (C) Proxmark3 contributors. See AUTHORS.md for details.
//
// This program is free software: you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation, either version 3 of the License, or
// (at your option) any later version.
//
// This program is distributed in the hope that it will be useful,
// but WITHOUT ANY WARRANTY; without even the implied warranty of
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
// GNU General Public License for more details.
//
// You should have received a copy of the GNU General Public License
// along with this program.  If not, see <https://www.gnu.org/licenses/>.
//-----------------------------------------------------------------------------
// What the PM3 command handler needs from the board. The firmware and the
// host loopback test each provide their own.

#ifndef PM3_BOARD_H
#define PM3_BOARD_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "pm3_fpga.h"
#include "pm3_power.h"

#define PM3_BOARD_NAME "PM3-Card-S1-SI2"
#define PM3_BOARD_MCU "nRF52840"
#define PM3_BOARD_FPGA "XC7S15-1FTGB196C"

// Milliseconds since boot, and a pause of that length
uint32_t pm3_board_now_ms(void);
void pm3_board_sleep_ms(uint32_t ms);
// Microseconds since boot, of the resolution of the system tick: how long a
// capture was waited for and a frame took to read
uint32_t pm3_board_now_us(void);

// Transmitters off, rails off, clocks and inputs in their reset state
int pm3_board_init(void);

// Part number of the MCU silicon, for CMD_STATUS
uint32_t pm3_board_chip_id(void);
// Flash and RAM of the MCU, in bytes
uint32_t pm3_board_flash_size(void);
uint32_t pm3_board_ram_size(void);
// Bytes of flash occupied by this image
uint32_t pm3_board_fw_size(void);
// Writes at most 16 bytes and returns their count
size_t pm3_board_unique_id(uint8_t *out, size_t len);
void pm3_board_reset(void);

// The Xilinx .bit file of this firmware, NULL and 0 without one
void pm3_board_image(const uint8_t **data, size_t *len);

// The digital domain of the FPGA, pm3_power.h. The rails as a mask of
// PM3_RAIL_*. The analog front end is not among them and stays off.
// Returns 0, or a negative errno when an enable did not move.
int pm3_board_rails_set(uint8_t mask);
// The enable pins read back: PM3_RAIL_SYS AUX IO, and PM3_RAIL_AFE
uint8_t pm3_board_en_levels(void);
// Millivolts of CORE_PG, negative when it cannot be read
int pm3_board_core_mv(void);
// The configuration port, driven only while the I/O rail is up
const pm3_fpga_pins_t *pm3_board_fpga_pins(void);

// State of the FPGA configuration, reported by CMD_VERSION
const char *pm3_board_fpga_image(void);
// Runtime information, one line per pm3_core_log() call
void pm3_board_status(void);
// Every transmitter off, no reply follows
void pm3_board_field_off(void);

#endif // PM3_BOARD_H
