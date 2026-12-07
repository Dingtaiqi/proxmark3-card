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
// The transaction layer of the firmware, run against the RTL.
//
//   pm3_spi_trace stimulate STIMULUS [--short]
//       Writes the bytes the layer would put on MOSI for a fixed list of
//       operations, one line per transaction. The testbench of the FPGA
//       (fpga/sim/selftest_tb.sv) drives them. --short takes the short list,
//       every kind of operation with few bytes: for the routed netlist with
//       its delays, which simulates about a millisecond in a quarter of an hour.
//   pm3_spi_trace check TRACE [--short] [--flip N | --flip-first]
//       Reads what the RTL answered, transaction by transaction: the bytes it
//       saw on MOSI must be the ones the layer sends, the layer takes the
//       MISO bytes the way the firmware does, and every data byte is compared
//       with the test source. --flip damages one data byte of transaction N
//       first, --flip-first that of the first transaction with data: the check
//       has to fail then.

#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "device_model.h"
#include "pm3_board.h"
#include "pm3_core.h"
#include "pm3_fpga_spi.h"
#include "pm3_fpga_testsrc.h"

#define TRANSACTION_MAX_BYTES (PM3_FPGA_SPI_HEADER_BYTES + PM3_FPGA_SPI_BUFFER_BYTES)
// Requests at the edge of the buffer, the last one is twice the buffer
#define EDGE_BYTES 8191
// A line of the trace: every byte is xx:xx and a blank
#define LINE_BYTES (6 * (PM3_FPGA_SPI_HEADER_BYTES + EDGE_BYTES) + 2)
// An out of range request: 32 bytes from 4080
#define RANGE_ADDR 4080
#define RANGE_LEN 32

static FILE *g_file;
static bool g_record;
static long g_transactions, g_bytes_compared, g_mismatches, g_failures;
// check mode: the transaction whose first data byte is damaged, counted from
// 1; 0 is the first one with data, -1 none
static long g_flip = -1;
static bool g_short;

void pm3_board_sleep_ms(uint32_t ms) {
    (void)ms; // a burst is over by the next line of the trace
}

// The frame port of SI3 waits on this clock. The list here is the port of SI2,
// which never asks for it: the clock stands still
uint32_t pm3_board_now_us(void) {
    return 0;
}

// The record mode talks to the model of the port, a healthy one: the layer takes
// the same decisions as against the RTL later, and sends the same bytes
scenario_t g_scenario = SCENARIO_OK;
bool device_model_configured(void) {
    return true;
}
// The model reports its counters through the log of the firmware, the tool has none
void pm3_core_log(const char *format, ...) {
    (void)format;
}

static int xfer_record(const uint8_t *tx, uint8_t *rx, size_t len) {
    for (size_t i = 0; i < len; i++) {
        fprintf(g_file, "%02x%c", tx[i], i + 1 < len ? ' ' : '\n');
    }
    int rc = fpga_spi_model_xfer(tx, rx, len);
    g_transactions++;
    return rc;
}

static int xfer_check(const uint8_t *tx, uint8_t *rx, size_t len) {
    // a byte is xx:xx and a blank on the line
    char line[LINE_BYTES];
    const char *text = line;
    size_t count = 0;

    if (fgets(line, sizeof(line), g_file) == NULL) {
        printf("  FAIL  transaction %ld: the trace ended, %u bytes were asked for\n", g_transactions + 1, (unsigned)len);
        g_failures++;
        return -EIO;
    }
    while (*text == ' ') {
        text++;
    }
    while (*text != '\0' && *text != '\n' && *text != '\r') {
        unsigned mosi, miso;
        int used = 0;

        if (sscanf(text, "%x:%x%n", &mosi, &miso, &used) != 2 || count >= len) {
            printf("  FAIL  transaction %ld: a byte too many, or not of the form mosi:miso\n", g_transactions + 1);
            g_failures++;
            return -EIO;
        }
        if (mosi != tx[count]) {
            printf("  FAIL  transaction %ld byte %u: the RTL saw %02x, the layer sends %02x\n", g_transactions + 1,
                   (unsigned)count, mosi, tx[count]);
            g_failures++;
        }
        rx[count] = (uint8_t)miso;
        text += used;
        while (*text == ' ') {
            text++;
        }
        count++;
    }
    g_transactions++;
    if (count != len) {
        printf("  FAIL  transaction %ld: %u bytes in the trace, %u were asked for\n", g_transactions, (unsigned)count, (unsigned)len);
        g_failures++;
        return -EIO;
    }
    if (g_flip == 0 && len > PM3_FPGA_SPI_HEADER_BYTES) {
        g_flip = g_transactions;
    }
    if (g_transactions == g_flip && len > PM3_FPGA_SPI_HEADER_BYTES) {
        // The damage of the negative test, in the first data byte
        rx[PM3_FPGA_SPI_HEADER_BYTES] ^= 0x5A;
    }
    return 0;
}

int pm3_board_spi_xfer(const uint8_t *tx, uint8_t *rx, size_t len) {
    return g_record ? xfer_record(tx, rx, len) : xfer_check(tx, rx, len);
}

// The operations, in order. Both modes run the same list: the stimulus is
// what the layer sends when the firmware is asked the same.
static void op_status(const char *what, uint8_t need, uint8_t forbidden) {
    pm3_fpga_spi_status_t status;

    enum pm3_fpga_spi_result result = fpga_spi_status(&status);
    if (!g_record) {
        bool ok = result == FPGA_SPI_OK && (status.status & need) == need && (status.status & forbidden) == 0;

        printf("  %s  status %s: %s, 0x%02x, %u bursts\n", ok ? "ok   " : "FAIL ", what, fpga_spi_result_name(result),
               result == FPGA_SPI_OK ? status.status : 0, result == FPGA_SPI_OK ? status.fill_count : 0);
        g_failures += !ok;
    }
}

static void op_fill(const char *what, uint8_t bursts) {
    pm3_fpga_spi_status_t status;

    enum pm3_fpga_spi_result result = fpga_spi_fill(&status);
    if (!g_record) {
        bool ok = result == FPGA_SPI_OK && status.fill_count == bursts;

        printf("  %s  fill %s: %s, burst %u of %u\n", ok ? "ok   " : "FAIL ", what, fpga_spi_result_name(result),
               result == FPGA_SPI_OK ? status.fill_count : 0, bursts);
        g_failures += !ok;
    }
}

static void op_read(const char *what, uint32_t addr, uint32_t len, uint8_t burst) {
    static uint8_t dest[PM3_FPGA_SPI_BUFFER_BYTES], expected[PM3_FPGA_SPI_BUFFER_BYTES];
    uint8_t fill_count = 0;

    enum pm3_fpga_spi_result result = fpga_spi_read(addr, len, dest, &fill_count);
    if (g_record) {
        return;
    }
    bool ok = result == FPGA_SPI_OK && fill_count == burst;

    printf("  %s  read %s: %u bytes from %u, %s, burst %u\n", ok ? "ok   " : "FAIL ", what, (unsigned)len, (unsigned)addr,
           fpga_spi_result_name(result), fill_count);
    g_failures += !ok;
    if (result != FPGA_SPI_OK) {
        return;
    }

    pm3_fpga_testsrc_bytes(addr, burst, expected, len);
    long bad = 0;
    for (uint32_t i = 0; i < len; i++) {
        if (dest[i] != expected[i]) {
            if (bad == 0) {
                printf("          first mismatch at buffer byte %u: read %02x, expected %02x\n", (unsigned)(addr + i), dest[i], expected[i]);
            }
            bad++;
        }
    }
    g_bytes_compared += len;
    g_mismatches += bad;
    if (bad != 0) {
        printf("  FAIL  read %s: %ld of %u bytes differ from the test source\n", what, bad, (unsigned)len);
        g_failures++;
    }
}

// Outside the buffer, straight to the FPGA: it flags the request and reads zeros
static void op_range(void) {
    static uint8_t dest[RANGE_LEN];
    uint8_t fill_count = 0;

    enum pm3_fpga_spi_result result = fpga_spi_read_raw(RANGE_ADDR, RANGE_LEN, dest, &fill_count, NULL);
    if (g_record) {
        return;
    }
    bool zeros = true;
    for (uint32_t i = 0; i < RANGE_LEN; i++) {
        zeros = zeros && dest[i] == 0;
    }
    bool ok = result == FPGA_SPI_RANGE && zeros;

    printf("  %s  read 4080..4112: %s, data bytes %s\n", ok ? "ok   " : "FAIL ", fpga_spi_result_name(result), zeros ? "all zero" : "not zero");
    g_failures += !ok;
    g_bytes_compared += RANGE_LEN;
    g_mismatches += !zeros;
}

// The edge of the buffer, straight to the port as the contract allows it: the
// port decides alone whether addr + len lies inside. An inside request brings
// the first burst, an outside one zeros and the flag.
static uint8_t g_edge_tx[PM3_FPGA_SPI_HEADER_BYTES + EDGE_BYTES], g_edge_rx[PM3_FPGA_SPI_HEADER_BYTES + EDGE_BYTES];
static void op_edge(uint32_t addr, uint32_t len, bool inside) {
    uint32_t bytes = PM3_FPGA_SPI_HEADER_BYTES + len;
    static uint8_t expected[PM3_FPGA_SPI_BUFFER_BYTES];

    memset(g_edge_tx, 0, bytes);
    g_edge_tx[0] = PM3_FPGA_SPI_READ;
    g_edge_tx[1] = (uint8_t)(addr >> 8);
    g_edge_tx[2] = (uint8_t)addr;
    g_edge_tx[3] = (uint8_t)(len >> 8);
    g_edge_tx[4] = (uint8_t)len;
    pm3_board_spi_xfer(g_edge_tx, g_edge_rx, bytes);
    if (g_record) {
        return;
    }
    bool ok = (g_edge_rx[0] & PM3_FPGA_SPI_ST_RUNNING) != 0 && g_edge_rx[2] == PM3_FPGA_SPI_VERSION &&
              g_edge_rx[3] == g_edge_tx[1] && g_edge_rx[4] == g_edge_tx[2] && (g_edge_rx[5] & PM3_FPGA_SPI_FLAG_RANGE) == (inside ? 0 : 1);
    long bad = 0;

    if (inside) {
        pm3_fpga_testsrc_bytes(addr, 1, expected, len);
    }
    for (uint32_t i = 0; i < len; i++) {
        uint8_t want = inside ? expected[i] : 0;
        bad += g_edge_rx[PM3_FPGA_SPI_HEADER_BYTES + i] != want;
    }
    ok = ok && bad == 0;
    printf("  %s  %u bytes from %u: %s the buffer, %s, %ld bytes not as expected\n", ok ? "ok   " : "FAIL ", (unsigned)len,
           (unsigned)addr, inside ? "inside" : "outside", g_edge_rx[5] & PM3_FPGA_SPI_FLAG_RANGE ? "flagged" : "not flagged", bad);
    g_failures += !ok;
    g_bytes_compared += len;
    g_mismatches += bad;
}

// A FILL with a second byte: refused, the flag says so until a good fill
static void op_malformed_fill(void) {
    const uint8_t tx[2] = {PM3_FPGA_SPI_FILL, 0};
    uint8_t rx[2] = {0};

    pm3_board_spi_xfer(tx, rx, sizeof(rx));
}

static void run_full(void) {
    op_status("before anything", PM3_FPGA_SPI_ST_RUNNING, 0);
    op_fill("first", 1);
    op_status("after the first burst", PM3_FPGA_SPI_ST_RUNNING | PM3_FPGA_SPI_ST_HAS_DATA, PM3_FPGA_SPI_ST_FILLING);
    op_read("whole burst", 0, 4096, 1);
    op_read("first chunk", 0, 620, 1);
    op_read("second chunk", 620, 620, 1);
    op_read("last chunk", 3476, 620, 1);
    op_read("last byte", 4095, 1, 1);
    op_read("first byte", 0, 1, 1);
    op_read("unaligned", 3, 1004, 1);
    op_read("middle", 2000, 1000, 1);
    op_read("whole burst again", 0, 4096, 1);
    op_range();
    // The last byte, one past it, one past the whole buffer as len, and nothing
    op_edge(4095, 2, false);
    op_edge(1, 4095, true);
    op_edge(0, 4097, false);
    op_edge(4096, 0, false);
    op_edge(0, 0, false);
    op_edge(0, 8191, false);
    op_malformed_fill();
    op_status("after a refused fill", PM3_FPGA_SPI_ST_REFUSED, PM3_FPGA_SPI_ST_FILLING);
    op_fill("second", 2);
    op_status("after the second burst", PM3_FPGA_SPI_ST_RUNNING | PM3_FPGA_SPI_ST_HAS_DATA,
              PM3_FPGA_SPI_ST_FILLING | PM3_FPGA_SPI_ST_REFUSED);
    op_read("whole burst", 0, 4096, 2);
    op_read("whole burst again", 0, 4096, 2);
}

// The short list: the same kinds of transaction, the first and the last byte,
// an unaligned start, a request inside and outside the edge of the buffer, a
// refused fill, a second burst
static void run_short(void) {
    op_status("before anything", PM3_FPGA_SPI_ST_RUNNING, 0);
    op_fill("first", 1);
    op_status("after the first burst", PM3_FPGA_SPI_ST_RUNNING | PM3_FPGA_SPI_ST_HAS_DATA, PM3_FPGA_SPI_ST_FILLING);
    op_read("first bytes", 0, 64, 1);
    op_read("last byte", 4095, 1, 1);
    op_read("unaligned", 3, 61, 1);
    op_range();
    op_edge(4095, 2, false);
    op_edge(1, 33, true);
    op_edge(4096, 0, false);
    op_edge(0, 0, false);
    op_malformed_fill();
    op_status("after a refused fill", PM3_FPGA_SPI_ST_REFUSED, PM3_FPGA_SPI_ST_FILLING);
    op_fill("second", 2);
    op_status("after the second burst", PM3_FPGA_SPI_ST_RUNNING | PM3_FPGA_SPI_ST_HAS_DATA,
              PM3_FPGA_SPI_ST_FILLING | PM3_FPGA_SPI_ST_REFUSED);
    op_read("first bytes", 0, 64, 2);
}

static void run_list(void) {
    if (g_short) {
        run_short();
    } else {
        run_full();
    }
}

int main(int argc, char **argv) {
    if (argc < 3 || (strcmp(argv[1], "stimulate") != 0 && strcmp(argv[1], "check") != 0)) {
        fprintf(stderr, "usage: pm3_spi_trace stimulate STIMULUS [--short] | check TRACE [--short] [--flip N | --flip-first]\n");
        return 2;
    }
    g_record = strcmp(argv[1], "stimulate") == 0;
    for (int i = 3; i < argc; i++) {
        if (strcmp(argv[i], "--short") == 0) {
            g_short = true;
        } else if (!g_record && strcmp(argv[i], "--flip-first") == 0) {
            g_flip = 0;
        } else if (!g_record && strcmp(argv[i], "--flip") == 0 && i + 1 < argc) {
            g_flip = atol(argv[i + 1]);
            i++;
        } else {
            fprintf(stderr, "pm3_spi_trace: unknown option %s\n", argv[i]);
            return 2;
        }
    }
    g_file = fopen(argv[2], g_record ? "w" : "r");
    if (g_file == NULL) {
        fprintf(stderr, "pm3_spi_trace: cannot open %s\n", argv[2]);
        return 2;
    }

    run_list();
    fclose(g_file);

    if (g_record) {
        printf("pm3_spi_trace: %ld transactions written to %s\n", g_transactions, argv[2]);
        return 0;
    }
    if (g_flip > 0) {
        printf("  damaged: the first data byte of transaction %ld was flipped before the check\n", g_flip);
    }
    printf("pm3_spi_trace: %ld transactions, %ld data bytes compared, %ld differ, %ld failures\n", g_transactions,
           g_bytes_compared, g_mismatches, g_failures);
    return g_failures ? 1 : 0;
}
