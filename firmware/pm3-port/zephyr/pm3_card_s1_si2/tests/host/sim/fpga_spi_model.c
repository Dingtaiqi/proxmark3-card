//-----------------------------------------------------------------------------
// Copyright (C) Proxmark3 contributors. See AUTHORS.md for details.
//
// This program is free software: you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation, either version 3 of the License, or
// (at your option) any later version.
//
// This program is distributed in the hope that it will be useful,
// but WITHOUT ANY WARRANTY; even the implied warranty of
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
// GNU General Public License for more details.
//
// You should have received a copy of the GNU General Public License
// along with this program.  If not, see <https://www.gnu.org/licenses/>.
//-----------------------------------------------------------------------------
// The self-test port of the FPGA as the host loopback sees it: the contract of
// rtl/selftest_port.sv, written once more in C, for the transaction layer of
// the firmware to talk to. This is a mock on both ends of the loopback: the
// RTL itself is checked against the same layer through the trace of its
// simulation (tools/spi_trace.c). The scenarios of the SPI make it fail.
// Every transaction is counted and the last READ kept with what it asked for:
// CMD_STATUS reports both, the harness reads the numbers from there.

#include <string.h>

#include "device_model.h"
#include "loopback_scenario.h"
#include "pm3_core.h"
#include "pm3_fpga_spi.h"
#include "pm3_fpga_testsrc.h"

static uint8_t g_buffer[PM3_FPGA_SPI_BUFFER_BYTES];
static uint8_t g_fill_count;
static bool g_has_data, g_refused;
static struct {
    unsigned nop, read, fill, other;
    uint32_t read_addr, read_len;
} g_seen;

void fpga_spi_model_lost(void) {
    g_fill_count = 0;
    g_has_data = g_refused = false;
}

void fpga_spi_model_status(void) {
    pm3_core_log("  SPI port.... %u NOP, %u READ, %u FILL, %u other, last read %lu bytes from %lu (model)",
                 g_seen.nop, g_seen.read, g_seen.fill, g_seen.other, (unsigned long)g_seen.read_len,
                 (unsigned long)g_seen.read_addr);
}

static bool port_running(void) {
    return device_model_configured() && g_scenario != SCENARIO_SPI_NOT_RUNNING;
}

static uint8_t status_byte(void) {
    return (g_scenario == SCENARIO_SPI_FILL_STUCK && g_fill_count != 0 ? PM3_FPGA_SPI_ST_FILLING : 0) |
           (g_refused ? PM3_FPGA_SPI_ST_REFUSED : 0) | (port_running() ? PM3_FPGA_SPI_ST_RUNNING : 0) |
           (g_has_data ? PM3_FPGA_SPI_ST_HAS_DATA : 0);
}

// One transaction, every byte at once. The host tools record what the layer
// sends against this model and check it against the trace of the RTL.
int fpga_spi_model_xfer(const uint8_t *tx, uint8_t *rx, size_t len) {
    memset(rx, 0, len);
    // Nothing on the bus answers: MISO reads what it is pulled to
    if (g_scenario == SCENARIO_SPI_SILENT || !device_model_configured() || len == 0) {
        g_seen.other++;
        return 0;
    }
    uint8_t command = tx[0];

    rx[0] = status_byte();
    if (command == PM3_FPGA_SPI_NOP && len >= PM3_FPGA_SPI_HEADER_BYTES) {
        g_seen.nop++;
        rx[1] = 'P';
        rx[2] = 'M';
        rx[3] = PM3_FPGA_SPI_VERSION;
        rx[4] = g_fill_count;
        rx[5] = PM3_FPGA_SPI_BUFFER_BYTES / 1024;
    } else if (command == PM3_FPGA_SPI_READ && len >= PM3_FPGA_SPI_HEADER_BYTES) {
        uint32_t addr = (uint32_t)tx[1] << 8 | tx[2], length = (uint32_t)tx[3] << 8 | tx[4];

        g_seen.read++;
        g_seen.read_addr = addr;
        g_seen.read_len = length;
        rx[1] = g_fill_count;
        rx[2] = g_scenario == SCENARIO_SPI_HEADER ? 0x7F : PM3_FPGA_SPI_VERSION;
        rx[3] = tx[1]; // the echo of the address
        rx[4] = tx[2];
        bool outside = length == 0 || addr > PM3_FPGA_SPI_BUFFER_BYTES || length > PM3_FPGA_SPI_BUFFER_BYTES - addr;

        if (outside || g_scenario == SCENARIO_SPI_RANGE) {
            rx[5] = PM3_FPGA_SPI_FLAG_RANGE; // and the data bytes read 0
        } else {
            memcpy(rx + PM3_FPGA_SPI_HEADER_BYTES, g_buffer + addr, length);
            if (g_scenario == SCENARIO_SPI_FLIP && length != 0) {
                rx[PM3_FPGA_SPI_HEADER_BYTES + length / 2] ^= 0x5A; // one byte wrong in every read
            }
        }
    } else if (command != PM3_FPGA_SPI_FILL) {
        g_seen.other++;
    }

    // The FILL runs at the end of its transaction, and only as a single byte
    if (command == PM3_FPGA_SPI_FILL) {
        if (len == 1 && port_running()) {
            g_fill_count++;
            pm3_fpga_testsrc_bytes(0, g_fill_count, g_buffer, sizeof(g_buffer));
            g_has_data = g_scenario != SCENARIO_SPI_NO_DATA;
            g_refused = false;
        } else {
            g_refused = true;
        }
        g_seen.fill++;
    }
    return 0;
}
