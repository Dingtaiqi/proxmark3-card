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
// The hardware of the board as the device sim sees it: what the firmware's
// board layer would drive, and what answers.

#ifndef PM3_DEVICE_MODEL_H
#define PM3_DEVICE_MODEL_H

#include <stdbool.h>
#include <stdint.h>

#include "loopback_scenario.h"

// What the sim makes the hardware do, set once before the first boot
extern scenario_t g_scenario;

// Everything off, nothing configured: what a boot of the MCU leaves
void device_model_boot(void);
// Drops the link once this many bytes of the image went out, 0 never
void device_model_drop_link_at(uint32_t bytes);
// Runtime information for CMD_STATUS, one line per pm3_core_log() call
void device_model_status(void);
// What the AFE permit line of CMD_STATUS says, print by print: schedule is
// "0", "1" or both, by commas; a final "+" holds the last value for every
// print after it, otherwise they read 0 again. The enables and the stage of
// the firmware are not touched by it. False when the text is not such a list.
bool device_model_permit_schedule(const char *schedule);
// Which lines of the pins a status print carries, for the tests of a tool
// that reads them: 0 both, 1 no permit line, 2 the enable pins on the odd
// prints and the permit on the even ones, 3 no permit line from the second
// print on
void device_model_status_lines(int mode);
// For the tests of a tool that judges the pins from what CMD_STATUS prints:
// enables whose reading fails, as PM3_RAIL_SYS AUX IO AFE and 0x10 for the
// permit of the AFE. The line of the pins shows -1 for them, and the mask
// the firmware makes of the pins leaves them out, as the firmware does
void device_model_pin_fail(unsigned mask);
// Bits the firmware's mask of the enables has on, whatever the pins read:
// the mask and the line of the pins disagree
void device_model_mask_or(unsigned mask);
// True while the model has the FPGA configured
bool device_model_configured(void);
// The clock of the model moves on by this much: what the hardware took on its own
void device_model_wait_us(uint32_t us);
// The SPI model of the self-test port, sim/fpga_spi_model.c
void fpga_spi_model_lost(void); // back to an unconfigured FPGA
int fpga_spi_model_xfer(const uint8_t *tx, uint8_t *rx, size_t len);
void fpga_spi_model_status(void);

// The board the sim stands for, --board: the FPGA behind the SPI answers as
// the self-test port of PM3-Card-S1-SI2 or as the frame port of PM3-Card-SI3
typedef enum { BOARD_SI2, BOARD_SI3 } board_t;
extern board_t g_board;
// The frame port of PM3-Card-SI3, sim/fpga_frame_model.c
void fpga_frame_model_lost(void);
int fpga_frame_model_xfer(const uint8_t *tx, uint8_t *rx, size_t len);
void fpga_frame_model_status(void);
// START_TEST of the FPGA of SI3, the pin the firmware knows as AFE_PERMIT and
// holds low: the testbench of the sim drives it, the firmware is not touched.
// Without it the converter of the model never delivers a sample
void fpga_frame_model_stimulus(bool on);
// One byte of a read of the frame, at this offset, comes back wrong
void fpga_frame_model_flip(uint32_t offset);
// By the read of this chunk, 0 to 3, another frame has replaced the store, as
// a capture asked for elsewhere would: the count moves on and so does the data
void fpga_frame_model_swap(uint32_t chunk);

// Called by the model, written in device_sim.c: the host is gone
void sim_link_dropped(void);

#endif // PM3_DEVICE_MODEL_H
