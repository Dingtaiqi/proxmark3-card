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
// Configuration of the FPGA in slave serial mode: a PROGRAM_B pulse, then
// the bitstream most significant bit first on DIN, sampled on the rising
// edge of CCLK. The sequence is the one of common_arm/fpga/fpga_loader.c
// DownloadFPGA(), with the checks the 7 series allow:
// - the FPGA answers the pulse, INIT_B and DONE go low;
// - INIT_B comes up once the configuration memory is cleared;
// - INIT_B drops and stays low on a CRC error, DONE follows the last bit.

#ifndef PM3_FPGA_H
#define PM3_FPGA_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

// How the board drives the configuration port. The setters return 0 when the
// pin took the level, a negative errno otherwise.
typedef struct {
    int (*set_prog)(bool level); // PROGRAM_B
    int (*set_cclk)(bool level);
    int (*set_din)(bool level);
    bool (*get_init)(void); // INIT_B
    bool (*get_done)(void); // DONE
    // Most significant bit first, changed while CCLK is low. 0 when all went out
    int (*send_bytes)(const uint8_t *data, size_t len);
    void (*sleep_us)(uint32_t us);
    uint32_t (*now_ms)(void);
    // Services the digital domain between the blocks. False once it is gone,
    // NULL when there is none to service.
    bool (*keep_powered)(void);
} pm3_fpga_pins_t;

enum pm3_fpga_error {
    PM3_FPGA_OK = 0,
    PM3_FPGA_NO_IMAGE,     // the firmware was built without a bitstream
    PM3_FPGA_BAD_IMAGE,    // not a Xilinx .bit file, or shorter than it says
    PM3_FPGA_NOT_POWERED,  // the digital domain is not ready
    PM3_FPGA_GPIO_FAULT,   // a pin of the port could not be driven
    PM3_FPGA_INIT_STUCK,   // INIT_B never went low: no FPGA answering the pulse
    PM3_FPGA_DONE_STUCK,   // DONE never went low
    PM3_FPGA_INIT_TIMEOUT, // INIT_B did not come up, the memory was not cleared
    PM3_FPGA_CRC_ERROR,    // INIT_B dropped during the download
    PM3_FPGA_DONE_TIMEOUT, // the data is out and DONE did not come
    PM3_FPGA_POWER_LOST,   // CORE_PG left its window during the download
};

typedef struct {
    uint32_t bytes_sent; // of the bitstream
    uint32_t elapsed_ms;
    uint8_t init;        // INIT_B when this ended
    uint8_t done;        // DONE when this ended
} pm3_fpga_result_t;

// PROGRAM_B low for this long, 250 ns is the minimum of the 7 series
#define PM3_FPGA_PROGRAM_LOW_US 5
// INIT_B comes up once the configuration memory is cleared. How long that
// takes on this FPGA is a measurement of the first board, the limit is wide.
#define PM3_FPGA_INIT_WAIT_MS 200
// Between the samples of INIT_B while it is low
#define PM3_FPGA_INIT_POLL_US 100
// INIT_B is looked at between blocks of this size
#define PM3_FPGA_BLOCK_BYTES 512
// CCLK cycles to wait for DONE once the last bit went out
#define PM3_FPGA_DONE_CLOCKS 4096
// CCLK cycles after DONE: the start-up sequence runs on the clock
#define PM3_FPGA_STARTUP_CLOCKS 1024

// The data section of a Xilinx .bit file: 13 fixed bytes, then the fields
// 'a' to 'd' of a key, a two byte big endian length and content, and the
// field 'e' of a key and a four byte big endian length. The bitstream
// follows it to the end of the file.
bool pm3_fpga_bitstream_data(const uint8_t *file, size_t file_len, const uint8_t **data, size_t *data_len);

// Through the three single pin functions, for a board without a faster way
int pm3_fpga_send_bytes_generic(const pm3_fpga_pins_t *pins, const uint8_t *data, size_t len);

enum pm3_fpga_error pm3_fpga_configure(const pm3_fpga_pins_t *pins, const uint8_t *data, size_t len, pm3_fpga_result_t *result);

// Configures the FPGA with the bitstream the board carries, if there is one
enum pm3_fpga_error pm3_fpga_load(pm3_fpga_result_t *result);
// Bytes of the bitstream the board carries, 0 when there is none
size_t pm3_fpga_image_size(void);
const char *pm3_fpga_error_name(enum pm3_fpga_error error);

#endif // PM3_FPGA_H
