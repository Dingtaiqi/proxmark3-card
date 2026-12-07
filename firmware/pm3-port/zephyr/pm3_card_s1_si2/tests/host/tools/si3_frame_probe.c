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
// What the transaction layer of the firmware does with the frame port of
// PM3-Card-SI3 (proxmark3-card fpga/si3) and with the self-test port of SI2:
// the layer as the firmware has it, src/pm3_fpga_spi.c, twice over.
//   pm3_si3_probe TRACE [--canned]
// TRACE is what fpga/si3/sim/si3_tb.sv writes: one line a transaction, its
// bytes as mosi:miso in hex. The trace is replayed in its own order: the Nth
// transfer of the layer is answered with the Nth line, and only when the bytes
// the layer puts on MOSI are the bytes the RTL saw; a line is never chosen by
// its request. Every byte of a frame read back is compared with the digital
// input of the bench (the low byte of xorshift32 from 0x94a7da31), computed
// here from that sentence alone: where a frame begins is found from the first
// eight bytes read at 0. Then the command of the firmware (a status read, a
// CAPTURE, the polls until the frame is whole, four chunks of 4096) runs over
// the same lines of the trace.
// --canned answers the layer from canned replies instead: the reasons it tells
// apart, one case each, for both ports.
// The exit code is 0 when everything held, 1 when something did not, 2 on usage.
#include <errno.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "pm3_board.h"
#include "pm3_fpga_spi.h"

#define STREAM_SEED 0x94A7DA31u
#define STREAM_BYTES 4200000 // the stream the testbench fills
#define LINE_PAIRS (PM3_FPGA_SPI_HEADER_BYTES + PM3_FPGA_SPI_CHUNK_BYTES)
#define LINE_TEXT (LINE_PAIRS * 6 + 8) // a byte is xx:yy and a blank
#define TRACE_LINES 1024

static int g_failures;
static unsigned g_checks;

static void ok(const char *what) {
    g_checks++;
    printf("  ok    %s\n", what);
}

static void fail(const char *what, const char *why, ...) {
    va_list args;

    g_checks++;
    g_failures++;
    printf("  FAIL  %s: ", what);
    va_start(args, why);
    vprintf(why, args);
    va_end(args);
    printf("\n");
}

// ---- The digital input of the bench, computed once

static uint8_t g_stream[STREAM_BYTES];

static void make_stream(void) {
    uint32_t x = STREAM_SEED;

    for (uint32_t i = 0; i < STREAM_BYTES; i++) {
        x ^= x << 13;
        x ^= x >> 17;
        x ^= x << 5;
        g_stream[i] = (uint8_t)x;
    }
}

// Where a frame begins on the stream: the one place its first eight bytes are.
// -1 when they are nowhere, -2 when in more than one place
static long find_anchor(const uint8_t *bytes) {
    long found = -1;

    for (long i = 0; i + PM3_FPGA_FRAME_BYTES <= STREAM_BYTES; i++) {
        if (g_stream[i] == bytes[0] && memcmp(g_stream + i, bytes, 8) == 0) {
            if (found >= 0) {
                return -2;
            }
            found = i;
        }
    }
    return found;
}

// ---- The clock of the tools: a transaction is a NOP of 12 µs on the wire

static uint32_t g_now_us;

uint32_t pm3_board_now_us(void) {
    return g_now_us;
}

void pm3_board_sleep_ms(uint32_t ms) {
    g_now_us += ms * 1000;
}

typedef int (*bus_t)(const uint8_t *tx, uint8_t *rx, size_t len);

static bus_t g_bus;

int pm3_board_spi_xfer(const uint8_t *tx, uint8_t *rx, size_t len) {
    return g_bus(tx, rx, len);
}

// ---- The trace: one line a transaction, all of it in memory

typedef struct {
    size_t pairs;
    uint8_t mosi[LINE_PAIRS], miso[LINE_PAIRS];
} line_t;

static line_t *g_lines[TRACE_LINES];
static int g_count, g_at; // the lines, and the next one to answer
static long g_replayed;   // transactions that went over the trace

static int hex_digit(int c) {
    if (c >= '0' && c <= '9') {
        return c - '0';
    }
    if (c >= 'a' && c <= 'f') {
        return c - 'a' + 10;
    }
    return -1;
}

static void load_trace(const char *path) {
    FILE *file = fopen(path, "r");
    char text[LINE_TEXT];

    if (file == NULL) {
        fprintf(stderr, "pm3_si3_probe: cannot read %s\n", path);
        exit(2);
    }
    while (fgets(text, sizeof(text), file) != NULL) {
        const char *at = text;
        line_t *line = calloc(1, sizeof(*line));

        while (*at == ' ') {
            at++;
        }
        while (*at != '\0' && *at != '\n' && *at != '\r') {
            const int high = hex_digit(at[0]), low = hex_digit(at[1]);
            const int high_back = hex_digit(at[3]), low_back = hex_digit(at[4]);

            if (high < 0 || low < 0 || at[2] != ':' || high_back < 0 || low_back < 0 || line->pairs >= LINE_PAIRS) {
                fprintf(stderr, "pm3_si3_probe: line %d of %s is not bytes as mosi:miso\n", g_count + 1, path);
                exit(2);
            }
            line->mosi[line->pairs] = (uint8_t)((high << 4) | low);
            line->miso[line->pairs] = (uint8_t)((high_back << 4) | low_back);
            line->pairs++;
            at += 5;
            while (*at == ' ') {
                at++;
            }
        }
        if (line->pairs == 0) {
            free(line); // a blank line
            continue;
        }
        if (g_count == TRACE_LINES) {
            fprintf(stderr, "pm3_si3_probe: %s has more than %d transactions\n", path, TRACE_LINES);
            exit(2);
        }
        g_lines[g_count++] = line;
    }
    fclose(file);
    printf("the trace: %d transactions, %s\n", g_count, path);
}

// The bus of the trace: the next line answers, when its request is the one the layer sends
static int trace_xfer(const uint8_t *tx, uint8_t *rx, size_t len) {
    g_now_us += 12;
    if (g_at >= g_count) {
        if (g_at == g_count) {
            fail("the order of the trace", "it ended under the layer: %u bytes were asked for after transaction %d", (unsigned)len, g_at);
        }
        g_at++;
        return -EIO;
    }
    const line_t *line = g_lines[g_at];

    if (line->pairs < len) {
        fail("the order of the trace", "transaction %d has %u bytes, the layer asks for %u", g_at + 1, (unsigned)line->pairs,
             (unsigned)len);
        g_at++;
        return -EIO;
    }
    for (size_t i = 0; i < len; i++) {
        if (line->mosi[i] != tx[i]) {
            fail("the order of the trace", "transaction %d byte %u: the RTL saw %02x, the layer sends %02x", g_at + 1, (unsigned)i,
                 line->mosi[i], tx[i]);
            g_at++;
            return -EIO;
        }
    }
    memcpy(rx, line->miso, len);
    g_at++;
    g_replayed++;
    return 0;
}

// ---- What was read, against the stream

static uint8_t g_dest[LINE_PAIRS], g_frame[PM3_FPGA_FRAME_BYTES];
static long g_compared, g_differ, g_first_error;
static int g_saw_first, g_saw_4095, g_saw_4096, g_saw_last;

// Compares a read that gave data with the stream behind the anchor of its frame.
// Counts what was compared; says how many bytes differ
static long count_differences(long base, uint32_t addr, uint32_t len, const uint8_t *data) {
    long bad = 0;

    if (base + addr + len > STREAM_BYTES) {
        return len; // the frame runs past the stream
    }
    for (uint32_t i = 0; i < len; i++) {
        g_compared++;
        if (data[i] != g_stream[base + addr + i]) {
            bad++;
            if (g_first_error < 0) {
                g_first_error = addr + i;
            }
        }
    }
    g_saw_first |= addr == 0;
    // The two bytes either side of the boundary of the chunks: read together, or one by each of the chunks
    g_saw_4095 |= addr <= PM3_FPGA_SPI_CHUNK_BYTES - 1 && addr + len > PM3_FPGA_SPI_CHUNK_BYTES - 1;
    g_saw_4096 |= addr <= PM3_FPGA_SPI_CHUNK_BYTES && addr + len > PM3_FPGA_SPI_CHUNK_BYTES;
    g_saw_last |= addr + len == PM3_FPGA_FRAME_BYTES;
    return bad;
}

static uint32_t address_of(const line_t *line) {
    return (uint32_t)line->mosi[1] << 8 | line->mosi[2];
}

static uint32_t length_of(const line_t *line) {
    return (uint32_t)line->mosi[3] << 8 | line->mosi[4];
}

static int is_read_of(const line_t *line, uint32_t addr, uint32_t len) {
    return line->mosi[0] == PM3_FPGA_SPI_READ && address_of(line) == addr && length_of(line) == len
           && line->pairs == len + PM3_FPGA_SPI_HEADER_BYTES;
}

// ---- The replay, line by line: every line is one call of the layer

static unsigned g_frames, g_captures, g_cancels, g_malformed, g_nops, g_reads;
static long g_refused, g_refused_right, g_before_bus, g_base; // reads the port refused, those the layer named right, and those it refused before the bus

static void replay_trace(void) {
    pm3_fpga_port_t port = {0};

    g_base = -1; // no frame placed on the stream yet
    g_first_error = -1; // no byte that is not the stream's
    while (g_at < g_count) {
        int number = g_at + 1;
        const line_t *line = g_lines[g_at];
        enum pm3_fpga_spi_result result;
        uint32_t addr = address_of(line), len = length_of(line);
        char what[160];

        if (line->mosi[0] == PM3_FPGA_SPI_NOP) {
            g_nops++;
            snprintf(what, sizeof(what), "transaction %d, a status read", number);
            result = fpga_spi_port(&port);
            if (result != FPGA_SPI_OK || port.version != PM3_FPGA_FRAME_VERSION || port.bytes != PM3_FPGA_FRAME_BYTES) {
                fail(what, "%s, version %02x of %u bytes", fpga_spi_result_name(result), port.version, port.bytes);
            } else if (port.status != line->miso[0]) {
                fail(what, "the layer keeps status %02x, the port sent %02x", port.status, line->miso[0]);
            }
        } else if (line->mosi[0] == PM3_FPGA_SPI_READ) {
            g_reads++;
            snprintf(what, sizeof(what), "transaction %d, a read of %u bytes from %u", number, (unsigned)len, (unsigned)addr);
            memset(g_dest, 0xA5, sizeof(g_dest));
            result = fpga_spi_frame_read(addr, len, g_dest, &port);
            int gave = (line->miso[5] & (PM3_FPGA_SPI_FLAG_RANGE | PM3_FPGA_SPI_FLAG_NO_FRAME)) == 0
                       && (line->miso[0] & PM3_FPGA_SPI_ST_HAS_DATA);

            if (gave) {
                if (result != FPGA_SPI_OK) {
                    fail(what, "the port gave a frame, the layer answers %s", fpga_spi_result_name(result));
                } else {
                    if (g_base < 0) {
                        // The frame is placed on the stream by its first eight bytes, read at 0
                        long found = (addr == 0 && len >= 8) ? find_anchor(g_dest) : -1;

                        if (found < 0) {
                            fail(what, "the first data of a frame is not read at 0, or its first eight bytes are on the stream %s",
                                 found == -2 ? "twice" : "nowhere");
                            return;
                        }
                        g_base = found;
                        g_frames++;
                        printf("        frame %u: from index %ld of the stream\n", g_frames, g_base);
                    }
                    // What differs is counted into the sum below: a byte of the trace that is not the
                    // stream's has to fail the replay, as a byte damaged on purpose does
                    g_differ += count_differences(g_base, addr, len, g_dest);
                }
            } else {
                // A read the port refused: bit 0 of the flags outside, bit 1 no whole frame. Every
                // data byte is 0, the layer names the reason and hands nothing to the caller
                int zeros = 1;

                for (size_t i = PM3_FPGA_SPI_HEADER_BYTES; i < line->pairs; i++) {
                    zeros &= line->miso[i] == 0;
                }
                enum pm3_fpga_spi_result wanted = (line->miso[5] & PM3_FPGA_SPI_FLAG_RANGE) ? FPGA_SPI_RANGE : FPGA_SPI_NO_FRAME;

                g_refused++;
                g_refused_right += zeros && result == wanted && g_dest[0] == 0xA5 && (len == 0 || g_dest[len - 1] == 0xA5);
                if (g_refused != g_refused_right) {
                    fail(what, "flags %02x: %s, the data %s, the layer answers %s", line->miso[5],
                         g_dest[0] == 0xA5 ? "left alone" : "written into the caller's buffer", zeros ? "all 0" : "not all 0",
                         fpga_spi_result_name(result));
                }
            }
        } else if (line->mosi[0] == PM3_FPGA_SPI_FILL && line->pairs == 1) {
            g_captures++;
            snprintf(what, sizeof(what), "transaction %d, CAPTURE", number);
            result = fpga_spi_frame_start(&port);
            if (result != FPGA_SPI_OK) {
                fail(what, "%s", fpga_spi_result_name(result));
            }
            g_base = -1; // what was in the store is not a frame from here on
        } else if (line->mosi[0] == PM3_FPGA_SPI_CANCEL && line->pairs == 1) {
            g_cancels++;
            snprintf(what, sizeof(what), "transaction %d, CANCEL", number);
            result = fpga_spi_frame_cancel(&port);
            if (result != FPGA_SPI_OK) {
                fail(what, "%s", fpga_spi_result_name(result));
            }
            g_base = -1;
        } else {
            // A CAPTURE of two bytes: what the layer never sends. It goes on the bus raw,
            // and the refusal shows at the next status read
            uint8_t rx[LINE_PAIRS];

            g_malformed++;
            snprintf(what, sizeof(what), "transaction %d, a malformed command", number);
            if (pm3_board_spi_xfer(line->mosi, rx, line->pairs) != 0) {
                fail(what, "did not go through");
            }
            g_base = -1;
        }
        if (g_at == number - 1) {
            // The layer refused before the bus, by the capacity the port named: the port flags the
            // request outside as well (counted below). The line is not asked for again
            g_before_bus += (line->miso[5] & PM3_FPGA_SPI_FLAG_RANGE) != 0;
            g_at++;
        }
    }
    char text[320];

    if (g_replayed + g_before_bus == g_count) {
        snprintf(text, sizeof(text), "every transaction in the order of the trace: on %ld the layer sent the bytes the RTL saw,"
                                      " %ld more it refused before the bus as the port flags them outside; %u status reads, %u reads,"
                                      " %u CAPTURE, %u CANCEL, %u malformed",
                 g_replayed, g_before_bus, g_nops, g_reads, g_captures, g_cancels, g_malformed);
        ok(text);
    } else {
        fail("the order of the trace", "%ld of %d transactions went over the bus as the testbench sent them, %ld were refused before the bus",
             g_replayed, g_count, g_before_bus);
    }
    snprintf(text, sizeof(text), "%ld data bytes of %u frames against the stream, %ld differ", g_compared, g_frames, g_differ);
    if (g_differ) {
        fail(text, "the first at %ld", g_first_error);
    } else {
        ok(text);
    }
    snprintf(text, sizeof(text), "the first byte, the two bytes at 4096 and the last byte of a frame were read back (first %d, 4095 %d, 4096 %d, last %d)",
             g_saw_first, g_saw_4095, g_saw_4096, g_saw_last);
    if (g_saw_first && g_saw_4095 && g_saw_4096 && g_saw_last && g_differ == 0) {
        ok(text);
    } else {
        fail(text, "not all of them, or not all of them right");
    }
    snprintf(text, sizeof(text), "%ld reads refused by the port, every one with zeros and a reason of its own", g_refused);
    if (g_refused > 0 && g_refused == g_refused_right) {
        ok(text);
    } else {
        fail(text, "%ld of them were", g_refused_right);
    }
}

// The command of the firmware over the same lines: the testbench asks for a
// frame the way the command does, a status read first, and polls until the
// port says the frame is whole. The layer stops at that poll too, whatever the
// wire took, so both send the same bytes.
static void replay_command(void) {
    pm3_fpga_port_t port = {0};
    char what[320];
    int found = -1;

    // The last capture asked for the way the command does: a status read, a CAPTURE of one byte,
    // status reads that see the frame being written, and one that sees it whole
    for (int i = g_count - 4; i >= 0 && found < 0; i--) {
        if (g_lines[i]->mosi[0] != PM3_FPGA_SPI_NOP || g_lines[i + 1]->mosi[0] != PM3_FPGA_SPI_FILL
                || g_lines[i + 1]->pairs != 1) {
            continue;
        }
        for (int j = i + 2; j < g_count; j++) {
            uint8_t status = g_lines[j]->miso[0];

            if (g_lines[j]->mosi[0] != PM3_FPGA_SPI_NOP || (status & PM3_FPGA_SPI_ST_REFUSED)) {
                break;
            }
            if (status & PM3_FPGA_SPI_ST_HAS_DATA) {
                found = i;
                break;
            }
            if (!(status & PM3_FPGA_SPI_ST_FILLING)) {
                break;
            }
        }
    }
    if (found < 0) {
        fail("the command of the firmware", "the trace has no capture asked for the way the command does, a status read before the CAPTURE:"
                                           " not from fpga/si3/sim/si3_tb.sv as it is");
        return;
    }
    g_at = found;
    uint32_t wait_us = 0, read_us = 0;
    uint8_t count = 0;
    long base = -1;

    enum pm3_fpga_spi_result result = fpga_spi_frame_capture(&port, &wait_us);

    snprintf(what, sizeof(what), "the command of the firmware: a status read, CAPTURE, %d polls to a whole frame (frame %u), then a read",
             g_at - found - 2, port.count);
    if (result != FPGA_SPI_OK || !(port.status & PM3_FPGA_SPI_ST_HAS_DATA) || g_at >= g_count
            || !is_read_of(g_lines[g_at], 0, 8)) {
        fail(what, "%s, status %02x", fpga_spi_result_name(result), port.status);
        return;
    }
    ok(what);

    memset(g_dest, 0xA5, sizeof(g_dest));
    result = fpga_spi_frame_read(0, 8, g_dest, &port);
    if (result == FPGA_SPI_OK) {
        base = find_anchor(g_dest);
    }
    if (result != FPGA_SPI_OK || base < 0) {
        fail("the command of the firmware, the first eight bytes", "%s, on the stream %s", fpga_spi_result_name(result),
             base == -2 ? "twice" : "nowhere");
        return;
    }
    static const uint32_t chunks[] = {0, PM3_FPGA_SPI_CHUNK_BYTES, 2 * PM3_FPGA_SPI_CHUNK_BYTES, 3 * PM3_FPGA_SPI_CHUNK_BYTES};
    int whole = g_at + 4 <= g_count;

    for (int c = 0; c < 4 && whole; c++) {
        whole = is_read_of(g_lines[g_at + c], chunks[c], PM3_FPGA_SPI_CHUNK_BYTES);
    }
    if (!whole) {
        ok("the command of the firmware: this trace reads the ends of a frame after the capture, not the whole of it");
        return;
    }
    count = port.count;
    memset(g_frame, 0xA5, sizeof(g_frame));
    result = fpga_spi_frame_read_all(0, PM3_FPGA_FRAME_BYTES, g_frame, &port, &read_us);
    snprintf(what, sizeof(what), "the command of the firmware: the whole frame in four chunks of 4096 over the bus, against the stream");
    if (result != FPGA_SPI_OK || port.count != count) {
        fail(what, "%s, frame %u then %u", fpga_spi_result_name(result), count, port.count);
        return;
    }
    g_first_error = -1;
    long bad = count_differences(base, 0, PM3_FPGA_FRAME_BYTES, g_frame);

    if (bad) {
        fail(what, "%ld of 16384 differ, the first at %ld", bad, g_first_error);
    } else {
        ok(what);
        printf("        readout by the clock of the tools: four transactions, %lu us\n", (unsigned long)read_us);
    }
}

// ---- Canned replies: the reasons the layer tells apart

static struct {
    uint8_t nop[PM3_FPGA_SPI_HEADER_BYTES];
    uint8_t header[PM3_FPGA_SPI_HEADER_BYTES]; // of a READ: status, count, version, and the flags at [5]
    int echo_delta;      // the address comes back this much off
    int fail_at;         // this transfer of the layer, from 1, does not go through
    uint8_t count_at[4]; // the count in the header of the n-th READ; 0xFF leaves the one of the header
    uint8_t script[16][PM3_FPGA_SPI_HEADER_BYTES]; // what the status reads answer, one after the other, the last one again
    int scripted;        // how many of the script are set; 0: nop[6] answers every one
} g_can;
static int g_can_transfers, g_can_reads, g_can_nops;

static void canned_reset(void) {
    memset(g_can.count_at, 0xFF, sizeof(g_can.count_at));
    memset(&g_can, 0, offsetof(typeof(g_can), count_at));
    memset(g_can.script, 0, sizeof(g_can.script));
    g_can.scripted = 0;
    g_can_transfers = g_can_reads = g_can_nops = 0;
}

// The frame port, whole, frame 7
static void canned_frame_port(void) {
    canned_reset();
    memcpy(g_can.nop, "\x30" "PM" "\x02" "\x07" "\x10", 6);
    memcpy(g_can.header, "\x30" "\x07" "\x02" "\x00" "\x00" "\x00", 6);
}

// The self-test port of SI2, a burst completed
static void canned_test_port(void) {
    canned_reset();
    memcpy(g_can.nop, "\x30" "PM" "\x01" "\x03" "\x04", 6);
    memcpy(g_can.header, "\x30" "\x03" "\x01" "\x00" "\x00" "\x00", 6);
}

static int canned_xfer(const uint8_t *tx, uint8_t *rx, size_t len) {
    g_now_us += 12;
    if (g_can.fail_at == ++g_can_transfers) {
        return -EIO; // the transfer ended before every byte came through
    }
    memset(rx, 0, len);
    if (len == 0) {
        return 0;
    }
    if (tx[0] == PM3_FPGA_SPI_NOP && len >= PM3_FPGA_SPI_HEADER_BYTES) {
        int one = g_can_nops++;

        memcpy(rx, g_can.scripted ? g_can.script[one < g_can.scripted ? one : g_can.scripted - 1] : g_can.nop, PM3_FPGA_SPI_HEADER_BYTES);
        return 0;
    }
    if (tx[0] == PM3_FPGA_SPI_READ && len >= PM3_FPGA_SPI_HEADER_BYTES) {
        uint8_t header[PM3_FPGA_SPI_HEADER_BYTES];
        int read = g_can_reads++;

        memcpy(header, g_can.header, sizeof(header));
        if (read < 4 && g_can.count_at[read] != 0xFF) {
            header[1] = g_can.count_at[read];
        }
        header[3] = (uint8_t)(tx[1] + (g_can.echo_delta >> 8));
        header[4] = (uint8_t)(tx[2] + g_can.echo_delta);
        memcpy(rx, header, sizeof(header));
        if (header[5] == 0) {
            // The data of the frame: byte i of it is 0x11 + i
            uint32_t addr = (uint32_t)tx[1] << 8 | tx[2];

            for (size_t i = PM3_FPGA_SPI_HEADER_BYTES; i < len; i++) {
                rx[i] = (uint8_t)(0x11 + addr + i - PM3_FPGA_SPI_HEADER_BYTES);
            }
        }
        return 0;
    }
    rx[0] = g_can.header[0]; // CAPTURE or CANCEL: the status alone
    return 0;
}

static void expect(const char *what, enum pm3_fpga_spi_result got, enum pm3_fpga_spi_result wanted) {
    if (got == wanted) {
        ok(what);
    } else {
        fail(what, "%s was wanted, %s came", fpga_spi_result_name(wanted), fpga_spi_result_name(got));
    }
}

// The buffer of the caller still holds the 0xA5 it was given
static void untouched(const char *what, const uint8_t *dest, size_t len) {
    size_t kept = 0;

    for (size_t i = 0; i < len; i++) {
        kept += dest[i] == 0xA5;
    }
    if (kept == len) {
        ok(what);
    } else {
        fail(what, "the buffer of the caller was written");
    }
}

// Nothing of two frames stays for the caller: every byte of the buffer is 0
static void emptied(const char *what, const uint8_t *dest, size_t len) {
    uint8_t left = 0;

    for (size_t i = 0; i < len; i++) {
        left |= dest[i];
    }
    if (left == 0) {
        ok(what);
    } else {
        fail(what, "pieces of the frame are still in the buffer of the caller");
    }
}

// Two calls with nothing between them on the bus
static void nothing_on_the_bus(const char *what, int before) {
    if (g_can_transfers == before) {
        ok(what);
    } else {
        fail(what, "%d transfers went out", g_can_transfers - before);
    }
}

static void canned_cases(void) {
    static uint8_t dest[PM3_FPGA_FRAME_BYTES];
    pm3_fpga_port_t port = {0};
    pm3_fpga_spi_status_t status = {0};
    enum pm3_fpga_spi_result result;
    int before;

    // The frame port names itself, and the calls that know the self-test port do not take it
    canned_frame_port();
    expect("the frame port: fpga_spi_port", fpga_spi_port(&port), FPGA_SPI_OK);
    if (port.version == PM3_FPGA_FRAME_VERSION && port.bytes == PM3_FPGA_FRAME_BYTES && port.status == 0x30 && port.count == 7) {
        ok("the frame port: version 2, 16384 bytes, status 0x30, frame 7, read from the wire");
    } else {
        fail("the frame port: version 2, 16384 bytes", "got version %02x, %u bytes, status %02x, count %u", port.version, port.bytes,
             port.status, port.count);
    }
    expect("the frame port to the calls of SI2: fpga_spi_status", fpga_spi_status(&status), FPGA_SPI_NO_ANSWER);
    expect("the frame port to the calls of SI2: fpga_spi_fill", fpga_spi_fill(&status), FPGA_SPI_NO_ANSWER);
    expect("the frame port to the calls of SI2: fpga_spi_read", fpga_spi_read(0, 8, dest, &status.fill_count), FPGA_SPI_HEADER);
    expect("the frame port to the calls of SI2: the second chunk by fpga_spi_read", fpga_spi_read(4096, 4096, dest, NULL), FPGA_SPI_RANGE);

    // A version this firmware does not know
    canned_frame_port();
    g_can.nop[3] = 0x7F;
    expect("a port of version 0x7f: fpga_spi_port", fpga_spi_port(&port), FPGA_SPI_VERSION);
    if (port.version == 0x7F) {
        ok("a port of version 0x7f: the version is told in the answer");
    } else {
        fail("a port of version 0x7f", "the answer names version %02x", port.version);
    }
    expect("a port of version 0x7f: fpga_spi_status", fpga_spi_status(&status), FPGA_SPI_NO_ANSWER);

    // A buffer that does not go with the version
    canned_frame_port();
    g_can.nop[5] = 4;
    expect("version 2 naming 4 kbytes", fpga_spi_port(&port), FPGA_SPI_CAPACITY);
    canned_test_port();
    g_can.nop[5] = 16;
    expect("version 1 naming 16 kbytes", fpga_spi_port(&port), FPGA_SPI_CAPACITY);
    g_can.nop[5] = 0;
    expect("version 1 naming no buffer", fpga_spi_port(&port), FPGA_SPI_CAPACITY);
    expect("version 1 naming 16 kbytes: fpga_spi_status", fpga_spi_status(&status), FPGA_SPI_NO_ANSWER);

    // A count that is the right one once it is cut to sixteen bits in bytes:
    // 80 kbytes are not the 16 of the frame port, 68 not the 4 of the self-test port
    canned_frame_port();
    g_can.nop[5] = 80;
    expect("version 2 naming 80 kbytes", fpga_spi_port(&port), FPGA_SPI_CAPACITY);
    expect("version 2 naming 80 kbytes: fpga_spi_frame_capture", fpga_spi_frame_capture(&port, NULL), FPGA_SPI_CAPACITY);
    canned_test_port();
    g_can.nop[5] = 68;
    expect("version 1 naming 68 kbytes", fpga_spi_port(&port), FPGA_SPI_CAPACITY);
    expect("version 1 naming 68 kbytes: fpga_spi_status", fpga_spi_status(&status), FPGA_SPI_NO_ANSWER);

    // Not a port at all
    canned_frame_port();
    memset(g_can.nop, 0, 6);
    expect("nothing on the bus", fpga_spi_port(&port), FPGA_SPI_NO_ANSWER);
    memcpy(g_can.nop, "\x30" "XY" "\x02" "\x07" "\x10", 6);
    expect("another call sign", fpga_spi_port(&port), FPGA_SPI_NO_ANSWER);
    memcpy(g_can.nop, "\x31" "PM" "\x02" "\x07" "\x10", 6);
    expect("bits in the status that no port has", fpga_spi_port(&port), FPGA_SPI_NO_ANSWER);

    // The self-test port of SI2 as it always was
    canned_test_port();
    result = fpga_spi_port(&port);
    expect("the self-test port: fpga_spi_port", result, FPGA_SPI_OK);
    if (port.version == PM3_FPGA_SPI_VERSION && port.bytes == PM3_FPGA_SPI_BUFFER_BYTES) {
        ok("the self-test port: version 1, 4096 bytes");
    } else {
        fail("the self-test port: version 1, 4096 bytes", "got version %02x, %u bytes", port.version, port.bytes);
    }
    result = fpga_spi_status(&status);
    if (result == FPGA_SPI_OK && status.status == 0x30 && status.fill_count == 3) {
        ok("the self-test port: fpga_spi_status, status 0x30, burst 3");
    } else {
        fail("the self-test port: fpga_spi_status", "%s, status %02x, burst %u", fpga_spi_result_name(result), status.status,
             status.fill_count);
    }
    result = fpga_spi_read(4095, 1, dest, NULL);
    if (result == FPGA_SPI_OK && dest[0] == (uint8_t)(0x11 + 4095)) {
        ok("the self-test port: the last byte, 1 from 4095");
    } else {
        fail("the self-test port: the last byte", "%s, read %02x", fpga_spi_result_name(result), dest[0]);
    }
    before = g_can_transfers;
    expect("the self-test port: 1 byte from 4096", fpga_spi_read(4096, 1, dest, NULL), FPGA_SPI_RANGE);
    expect("the self-test port: 2 bytes from 4095", fpga_spi_read(4095, 2, dest, NULL), FPGA_SPI_RANGE);
    nothing_on_the_bus("the self-test port: both were refused before the bus", before);
    g_can.header[5] = PM3_FPGA_SPI_FLAG_RANGE;
    memset(dest, 0xA5, 16);
    result = fpga_spi_read_raw(4080, 8, dest, NULL, NULL);
    if (result == FPGA_SPI_RANGE) {
        int zeros = 1;

        for (int i = 0; i < 8; i++) {
            zeros &= dest[i] == 0;
        }
        if (zeros) {
            ok("the self-test port: a read the port flags comes back RANGE with the zeros it gave, as it always did");
        } else {
            fail("the self-test port: a read the port flags", "the zeros were not handed on");
        }
    } else {
        fail("the self-test port: a read the port flags", "%s", fpga_spi_result_name(result));
    }
    g_can.header[5] = 0;
    expect("the self-test port: CAPTURE", fpga_spi_frame_start(&port), FPGA_SPI_VERSION);
    expect("the self-test port: CANCEL", fpga_spi_frame_cancel(&port), FPGA_SPI_VERSION);
    expect("the self-test port: a frame read", fpga_spi_frame_read(0, 8, dest, &port), FPGA_SPI_VERSION);
    expect("the self-test port: a whole frame", fpga_spi_frame_read_all(0, PM3_FPGA_FRAME_BYTES, dest, &port, NULL), FPGA_SPI_VERSION);
    expect("the self-test port: a capture", fpga_spi_frame_capture(&port, NULL), FPGA_SPI_VERSION);

    // The capacity the port named bounds the request, and a transaction is a chunk
    canned_frame_port();
    expect("the frame port: the second chunk, 4096 bytes from 4096, without the port having said what it is",
           fpga_spi_frame_read(4096, 4096, dest, &port), FPGA_SPI_VERSION);
    expect("the frame port: fpga_spi_port", fpga_spi_port(&port), FPGA_SPI_OK);
    expect("the frame port: the second chunk, 4096 bytes from 4096", fpga_spi_frame_read(4096, 4096, dest, &port), FPGA_SPI_OK);
    if (dest[0] == (uint8_t)(0x11 + 4096) && dest[4095] == (uint8_t)(0x11 + 8191)) {
        ok("the frame port: the second chunk is bytes 4096 to 8191 of the frame");
    } else {
        fail("the frame port: the second chunk", "%02x %02x", dest[0], dest[4095]);
    }
    expect("the frame port: the last byte, 1 from 16383", fpga_spi_frame_read(PM3_FPGA_FRAME_BYTES - 1, 1, dest, &port), FPGA_SPI_OK);
    if (dest[0] == (uint8_t)(0x11 + PM3_FPGA_FRAME_BYTES - 1)) {
        ok("the frame port: the last byte is the last byte of the frame");
    } else {
        fail("the frame port: the last byte", "read %02x", dest[0]);
    }
    before = g_can_transfers;
    expect("the frame port: 0 bytes", fpga_spi_frame_read(0, 0, dest, &port), FPGA_SPI_RANGE);
    expect("the frame port: the address after the frame, 1 from 16384", fpga_spi_frame_read(PM3_FPGA_FRAME_BYTES, 1, dest, &port),
           FPGA_SPI_RANGE);
    expect("the frame port: past the end, 2 from 16383", fpga_spi_frame_read(PM3_FPGA_FRAME_BYTES - 1, 2, dest, &port), FPGA_SPI_RANGE);
    expect("the frame port: more than a chunk, 4097 from 0", fpga_spi_frame_read(0, PM3_FPGA_SPI_CHUNK_BYTES + 1, dest, &port),
           FPGA_SPI_RANGE);
    expect("the frame port: the whole frame in one transaction", fpga_spi_frame_read(0, PM3_FPGA_FRAME_BYTES, dest, &port), FPGA_SPI_RANGE);
    nothing_on_the_bus("the frame port: all six were refused before the bus", before);

    // A transfer that ended early
    canned_frame_port();
    g_can.fail_at = 1;
    expect("the bus fails under fpga_spi_port", fpga_spi_port(&port), FPGA_SPI_SHORT);
    expect("the bus fails under fpga_spi_status", fpga_spi_status(&status), FPGA_SPI_NO_ANSWER);
    canned_frame_port();
    (void)fpga_spi_port(&port);
    g_can.fail_at = g_can_transfers + 1;
    memset(dest, 0xA5, 16);
    expect("the bus fails under a frame read", fpga_spi_frame_read(0, 8, dest, &port), FPGA_SPI_SHORT);
    untouched("the bus fails under a frame read: nothing reaches the caller", dest, 16);
    canned_test_port();
    g_can.fail_at = 1;
    expect("the bus fails under fpga_spi_read", fpga_spi_read(0, 8, dest, NULL), FPGA_SPI_NO_ANSWER);

    // A reply that is not the answer to the request
    canned_frame_port();
    (void)fpga_spi_port(&port);
    g_can.echo_delta = 1;
    memset(dest, 0xA5, 16);
    expect("the address comes back wrong", fpga_spi_frame_read(0, 8, dest, &port), FPGA_SPI_HEADER);
    untouched("the address comes back wrong: nothing reaches the caller", dest, 16);
    g_can.echo_delta = 0;
    g_can.header[2] = 0x7F;
    expect("the version in the reply is another one", fpga_spi_frame_read(0, 8, dest, &port), FPGA_SPI_HEADER);
    g_can.header[2] = PM3_FPGA_SPI_VERSION;
    expect("the reply names version 1", fpga_spi_frame_read(0, 8, dest, &port), FPGA_SPI_HEADER);

    // No whole frame
    canned_frame_port();
    (void)fpga_spi_port(&port);
    g_can.header[5] = PM3_FPGA_SPI_FLAG_NO_FRAME;
    memset(dest, 0xA5, 16);
    expect("flags say no whole frame", fpga_spi_frame_read(0, 8, dest, &port), FPGA_SPI_NO_FRAME);
    untouched("no whole frame: nothing reaches the caller", dest, 16);
    g_can.header[5] = 0;
    g_can.header[0] = 0x20;
    expect("the status says no whole frame", fpga_spi_frame_read(0, 8, dest, &port), FPGA_SPI_NO_FRAME);
    expect("the status says no whole frame: CANCEL", fpga_spi_frame_cancel(&port), FPGA_SPI_OK);
    g_can.header[0] = 0x10;
    expect("the port is not running: a read", fpga_spi_frame_read(0, 8, dest, &port), FPGA_SPI_NOT_RUNNING);
    expect("the port is not running: CAPTURE", fpga_spi_frame_start(&port), FPGA_SPI_NOT_RUNNING);

    // The capture: what the polls say
    canned_frame_port();
    g_can.header[0] = 0xA0;
    memcpy(g_can.script[0], "\x20" "PM" "\x02" "\x06" "\x10", 6); // the status read before it
    memcpy(g_can.script[1], "\xA0" "PM" "\x02" "\x06" "\x10", 6); // the polls: being written
    memcpy(g_can.script[2], "\xA0" "PM" "\x02" "\x06" "\x10", 6);
    memcpy(g_can.script[3], "\x30" "PM" "\x02" "\x07" "\x10", 6); // whole
    g_can.scripted = 4;
    uint32_t wait_us = 1, read_us = 0;

    g_now_us = 0;
    result = fpga_spi_frame_capture(&port, &wait_us);
    if (result == FPGA_SPI_OK && port.status == 0x30 && port.count == 7 && wait_us > 0 && wait_us < 100 && g_can_transfers == 5) {
        ok("a capture: status read, CAPTURE, three polls and whole at the third; frame 7; five transactions");
    } else {
        fail("a capture", "%s, status %02x, frame %u, waited %lu us, %d transfers", fpga_spi_result_name(result), port.status,
             port.count, (unsigned long)wait_us, g_can_transfers);
    }
    g_can.script[3][0] = 0xE0; // the CAPTURE was refused
    g_now_us = 0;
    expect("a refused capture", fpga_spi_frame_capture(&port, &wait_us), FPGA_SPI_REFUSED);
    g_can.scripted = 2; // every poll says: being written
    g_now_us = 0;
    before = g_can_transfers;
    expect("a capture that never completes", fpga_spi_frame_capture(&port, &wait_us), FPGA_SPI_TIMEOUT);
    printf("        %d polls before the layer gave up\n", g_can_transfers - before);
    expect("the capture that never completes, then CANCEL", fpga_spi_frame_cancel(&port), FPGA_SPI_OK);
    g_can.scripted = 0;

    // A frame in chunks: only while every chunk is of the same frame
    canned_frame_port();
    (void)fpga_spi_port(&port);
    memset(dest, 0xA5, sizeof(dest));
    result = fpga_spi_frame_read_all(0, PM3_FPGA_FRAME_BYTES, dest, &port, &read_us);
    if (result == FPGA_SPI_OK && port.count == 7 && dest[0] == 0x11 && dest[PM3_FPGA_FRAME_BYTES - 1] == (uint8_t)(0x10 + PM3_FPGA_FRAME_BYTES)
            && dest[PM3_FPGA_SPI_CHUNK_BYTES] == (uint8_t)(0x11 + PM3_FPGA_SPI_CHUNK_BYTES)) {
        ok("the whole frame in four chunks: 16384 bytes, first, 4096 and last in place, frame 7");
    } else {
        fail("the whole frame in four chunks", "%s, frame %u, %02x %02x %02x", fpga_spi_result_name(result), port.count, dest[0],
             dest[PM3_FPGA_SPI_CHUNK_BYTES], dest[PM3_FPGA_FRAME_BYTES - 1]);
    }
    if (g_can_reads == 4 && read_us > 0) {
        ok("the whole frame in four chunks: four READs on the bus, the readout timed");
    } else {
        fail("the whole frame in four chunks on the bus", "%d READs, %lu us", g_can_reads, (unsigned long)read_us);
    }
    canned_frame_port();
    (void)fpga_spi_port(&port);
    g_can.count_at[2] = 8; // another frame by the third chunk
    memset(dest, 0xA5, sizeof(dest));
    result = fpga_spi_frame_read_all(0, PM3_FPGA_FRAME_BYTES, dest, &port, &read_us);
    expect("the frame changes by the third chunk", result, FPGA_SPI_FRAME_CHANGED);
    emptied("the frame changes: the caller gets an empty buffer, not pieces of two frames", dest, sizeof(dest));
    canned_frame_port();
    (void)fpga_spi_port(&port);
    g_can.fail_at = g_can_transfers + 3; // the third chunk
    memset(dest, 0xA5, sizeof(dest));
    expect("the bus fails by the third chunk", fpga_spi_frame_read_all(0, PM3_FPGA_FRAME_BYTES, dest, &port, &read_us), FPGA_SPI_SHORT);
    emptied("the bus fails: the caller gets an empty buffer", dest, sizeof(dest));
    canned_frame_port();
    (void)fpga_spi_port(&port);
    expect("the last four bytes in one chunk", fpga_spi_frame_read_all(PM3_FPGA_FRAME_BYTES - 4, 4, dest, &port, &read_us), FPGA_SPI_OK);
    expect("five bytes from 16380", fpga_spi_frame_read_all(PM3_FPGA_FRAME_BYTES - 4, 5, dest, &port, &read_us), FPGA_SPI_RANGE);
    expect("nothing", fpga_spi_frame_read_all(0, 0, dest, &port, &read_us), FPGA_SPI_RANGE);
}

int main(int argc, char **argv) {
    if (argc < 2 || argc > 3 || (argc == 3 && strcmp(argv[2], "--canned") != 0)) {
        fprintf(stderr, "usage: pm3_si3_probe TRACE [--canned] | --canned\n");
        return 2;
    }
    make_stream();
    int trace = strcmp(argv[1], "--canned") != 0;
    int canned = !trace || argc == 3;

    if (trace) {
        load_trace(argv[1]);
        g_bus = trace_xfer;
        replay_trace();
        replay_command();
    }
    if (canned) {
        printf("canned replies:\n");
        g_bus = canned_xfer;
        canned_cases();
    }
    if (g_failures) {
        printf("si3 frame probe: FAIL, %d of %u checks\n", g_failures, g_checks);
        return 1;
    }
    printf("si3 frame probe: PASS, %u checks", g_checks);
    if (trace) {
        printf("; the trace: %d transactions in order, %u frames, %ld data bytes against the stream, %ld differ, %ld reads refused as they had to be",
               g_count, g_frames, g_compared, g_differ, g_refused);
    }
    printf("\n");
    return 0;
}
