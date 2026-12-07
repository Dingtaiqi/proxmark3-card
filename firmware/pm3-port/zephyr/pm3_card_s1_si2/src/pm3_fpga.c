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
#include "pm3_fpga.h"
#include "pm3_board.h"
#include "pm3_power.h"

#include <string.h>

#define MIN(a, b) ((a) < (b) ? (a) : (b))

bool pm3_fpga_bitstream_data(const uint8_t *file, size_t file_len, const uint8_t **data, size_t *data_len) {
    static const uint8_t magic[13] = {0x00, 0x09, 0x0f, 0xf0, 0x0f, 0xf0, 0x0f, 0xf0, 0x0f, 0xf0, 0x00, 0x00, 0x01};

    if (file_len < sizeof(magic) + 7 || memcmp(file, magic, sizeof(magic)) != 0) {
        return false;
    }

    size_t pos = sizeof(magic);
    for (int fields = 0; fields < 8; fields++) {
        if (pos + 3 > file_len) {
            return false;
        }
        uint8_t key = file[pos];
        if (key < 'a' || key > 'e') {
            return false;
        }
        pos++;

        if (key == 'e') {
            // The length of the data is four bytes and nothing follows it
            if (pos + 4 > file_len) {
                return false;
            }
            size_t length = ((size_t)file[pos] << 24) | ((size_t)file[pos + 1] << 16) | ((size_t)file[pos + 2] << 8) | file[pos + 3];
            pos += 4;
            if (length == 0 || length > file_len - pos) {
                return false;
            }
            *data = file + pos;
            *data_len = length;
            return true;
        }
        size_t length = ((size_t)file[pos] << 8) | file[pos + 1];
        pos += 2;
        if (length > file_len - pos) {
            return false;
        }
        pos += length;
    }
    return false;
}

int pm3_fpga_send_bytes_generic(const pm3_fpga_pins_t *pins, const uint8_t *data, size_t len) {
    while (len--) {
        uint8_t byte = *data++;

        for (int bit = 7; bit >= 0; bit--) {
            int rc = pins->set_din((byte >> bit) & 1);

            if (rc == 0) {
                rc = pins->set_cclk(true);
            }
            if (rc == 0) {
                rc = pins->set_cclk(false);
            }
            if (rc) {
                return rc;
            }
        }
    }
    return 0;
}

static enum pm3_fpga_error finish(const pm3_fpga_pins_t *pins, pm3_fpga_result_t *result, uint32_t start,
                                  enum pm3_fpga_error error) {
    result->init = pins->get_init();
    result->done = pins->get_done();
    result->elapsed_ms = pins->now_ms() - start;
    return error;
}

// A rail that left while the data went out takes the FPGA with it. That is
// not a CRC error of the image, the digital domain is looked at first.
static enum pm3_fpga_error power_check(const pm3_fpga_pins_t *pins) {
    if (pins->keep_powered != NULL && !pins->keep_powered()) {
        return PM3_FPGA_POWER_LOST;
    }
    return PM3_FPGA_OK;
}

// One CCLK period through the single pin functions
static int clock_once(const pm3_fpga_pins_t *pins) {
    int rc = pins->set_cclk(true);

    if (rc == 0) {
        rc = pins->set_cclk(false);
    }
    return rc;
}

enum pm3_fpga_error pm3_fpga_configure(const pm3_fpga_pins_t *pins, const uint8_t *data, size_t len, pm3_fpga_result_t *result) {
    uint32_t start = pins->now_ms();
    bool init_went_low = false, done_went_low = false;

    memset(result, 0, sizeof(*result));

    // Idle clock and data, then PROGRAM_B: the FPGA forgets its configuration
    int rc = pins->set_cclk(false);

    if (rc == 0) {
        rc = pins->set_din(false);
    }
    if (rc == 0) {
        rc = pins->set_prog(false);
    }
    if (rc == 0) {
        pins->sleep_us(PM3_FPGA_PROGRAM_LOW_US);
        // The FPGA answers with INIT_B and DONE low. With no FPGA the pull-ups
        // of the board keep them up, and so does a pin shorted to its rail.
        init_went_low = !pins->get_init();
        done_went_low = !pins->get_done();
        rc = pins->set_prog(true);
    }
    if (rc) {
        return finish(pins, result, start, PM3_FPGA_GPIO_FAULT);
    }
    if (!init_went_low) {
        return finish(pins, result, start, PM3_FPGA_INIT_STUCK);
    }
    if (!done_went_low) {
        return finish(pins, result, start, PM3_FPGA_DONE_STUCK);
    }

    // INIT_B comes up once the configuration memory is cleared
    while (!pins->get_init()) {
        if (pins->now_ms() - start > PM3_FPGA_INIT_WAIT_MS) {
            return finish(pins, result, start, PM3_FPGA_INIT_TIMEOUT);
        }
        pins->sleep_us(PM3_FPGA_INIT_POLL_US);
    }

    // In blocks: between them the digital domain and INIT_B are looked at,
    // the latter drops and stays low on a CRC error
    for (size_t offset = 0; offset < len; offset += PM3_FPGA_BLOCK_BYTES) {
        enum pm3_fpga_error power = power_check(pins);

        if (power != PM3_FPGA_OK) {
            return finish(pins, result, start, power);
        }
        size_t count = MIN(len - offset, PM3_FPGA_BLOCK_BYTES);
        rc = pins->send_bytes(data + offset, count);
        if (rc) {
            return finish(pins, result, start, PM3_FPGA_GPIO_FAULT);
        }
        result->bytes_sent += (uint32_t)count;
        if (!pins->get_init()) {
            return finish(pins, result, start, PM3_FPGA_CRC_ERROR);
        }
    }

    // DONE comes a few clocks after the last bit
    for (uint32_t clocks = 0; !pins->get_done(); clocks++) {
        if (clocks >= PM3_FPGA_DONE_CLOCKS) {
            return finish(pins, result, start, PM3_FPGA_DONE_TIMEOUT);
        }
        rc = clock_once(pins);
        if (rc) {
            return finish(pins, result, start, PM3_FPGA_GPIO_FAULT);
        }
    }

    // The start-up sequence runs on the clock after DONE
    for (uint32_t clocks = 0; clocks < PM3_FPGA_STARTUP_CLOCKS; clocks++) {
        rc = clock_once(pins);
        if (rc) {
            return finish(pins, result, start, PM3_FPGA_GPIO_FAULT);
        }
    }

    finish(pins, result, start, PM3_FPGA_OK);
    if (!result->done || !result->init) {
        return PM3_FPGA_DONE_TIMEOUT;
    }
    return PM3_FPGA_OK;
}

static const char *const s_error_names[] = {
    "configured",                   // PM3_FPGA_OK
    "no image in the firmware",     // PM3_FPGA_NO_IMAGE
    "not a bitstream",              // PM3_FPGA_BAD_IMAGE
    "digital domain off",           // PM3_FPGA_NOT_POWERED
    "configuration pin not driven", // PM3_FPGA_GPIO_FAULT
    "INIT_B did not go low",        // PM3_FPGA_INIT_STUCK
    "DONE did not go low",          // PM3_FPGA_DONE_STUCK
    "INIT_B did not come up",       // PM3_FPGA_INIT_TIMEOUT
    "CRC error",                    // PM3_FPGA_CRC_ERROR
    "DONE did not come",            // PM3_FPGA_DONE_TIMEOUT
    "CORE_PG lost",                 // PM3_FPGA_POWER_LOST
};

const char *pm3_fpga_error_name(enum pm3_fpga_error error) {
    return (unsigned)error < sizeof(s_error_names) / sizeof(s_error_names[0]) ? s_error_names[error] : "?";
}

enum pm3_fpga_error pm3_fpga_load(pm3_fpga_result_t *result) {
    const uint8_t *file, *data;
    size_t file_len, len;

    memset(result, 0, sizeof(*result));
    pm3_board_image(&file, &file_len);
    if (file_len == 0) {
        return PM3_FPGA_NO_IMAGE;
    }
    if (!pm3_fpga_bitstream_data(file, file_len, &data, &len)) {
        return PM3_FPGA_BAD_IMAGE;
    }
    // Nothing starts without the request for the digital domain
    if (!pm3_power_ready()) {
        return PM3_FPGA_NOT_POWERED;
    }
    return pm3_fpga_configure(pm3_board_fpga_pins(), data, len, result);
}

size_t pm3_fpga_image_size(void) {
    const uint8_t *file, *data;
    size_t file_len, len;

    pm3_board_image(&file, &file_len);
    return file_len > 0 && pm3_fpga_bitstream_data(file, file_len, &data, &len) ? len : 0;
}
