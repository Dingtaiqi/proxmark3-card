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
// The frame port of PM3-Card-SI3 as the host loopback sees it: the contract of
// proxmark3-card fpga/si3/rtl/si3_frame_port.sv, written once more in C, for
// the transaction layer of the firmware to talk to. It answers in the order
// the requests come, from its state: a READ gives the frame in the store at
// that moment, never a line of a recording picked by its request.
//
// Behind the port is the digital input of the bench: the low byte of xorshift32
// (13, 17, 5) from 0x94a7da31, a sample every 25 ns, 40 MS/s. The converter
// runs while a capture is asked for (from a CAPTURE to the CANCEL or the next
// CAPTURE) and while START_TEST is high. That pin is the one the firmware of
// SI2 knows as AFE_PERMIT and holds low: here the sim alone drives it
// (--stimulus), the firmware is not touched. A frame is 16384 samples from
// the moment the capture starts, 16 samples in, and is whole 410 µs later.
//
// The wire takes its time: a transaction costs its bytes at 4 MHz, two
// microseconds each, on the clock of the model. What the firmware measures
// around a frame is that number, an input here and not a measurement; the
// simulation of the RTL measures the same things on the design itself. The
// converter moves along the stream with that wire time alone, while it runs:
// the same requests give the same frames, whatever the host took between them.

#include <string.h>

#include "device_model.h"
#include "pm3_board.h"
#include "pm3_core.h"
#include "pm3_fpga_spi.h"

board_t g_board = BOARD_SI2;

#define STREAM_SEED 0x94A7DA31u
// The capture logic of the RTL warms up before its first sample
#define FRAME_LEAD 16
#define WIRE_US_PER_BYTE 2
#define SAMPLES_PER_US 40
#define FRAME_US 410

static uint8_t g_store[PM3_FPGA_FRAME_BYTES];
static bool g_want, g_frozen, g_refused, g_stimulus;
static uint32_t g_ready_us; // the frame is whole from here on; nothing while START_TEST is low
static uint32_t g_pos;      // samples the converter delivered since the boot
static uint32_t g_base;     // where the frame in the store began on the stream
static uint8_t g_count;
// The register of the stream, at sample g_reg_pos: it only steps forward
static uint32_t g_reg = STREAM_SEED, g_reg_pos;
static uint32_t g_flip_offset, g_swap_chunk;
static bool g_flip, g_swap;
static struct { unsigned nop, read, capture, cancel, other, flips, swaps; } g_seen;

static void step(uint32_t *x) {
    *x ^= *x << 13;
    *x ^= *x >> 17;
    *x ^= *x << 5;
}

// The frame into the store. Sample i of the stream is the register after i + 1
// steps from the seed.
static void fill_frame(void) {
    while (g_reg_pos < g_base) {
        step(&g_reg);
        g_reg_pos++;
    }
    for (uint32_t i = 0; i < PM3_FPGA_FRAME_BYTES; i++) {
        step(&g_reg);
        g_store[i] = (uint8_t)g_reg;
    }
    g_reg_pos = g_base + PM3_FPGA_FRAME_BYTES;
}

void fpga_frame_model_lost(void) {
    // A configuration starts the port over; what the sim was asked for stays
    g_want = g_frozen = g_refused = false;
    g_ready_us = 0;
    g_count = 0;
    memset(&g_seen, 0, sizeof(g_seen));
}

void fpga_frame_model_stimulus(bool on) {
    g_stimulus = on;
}

void fpga_frame_model_flip(uint32_t offset) {
    g_flip = true;
    g_flip_offset = offset;
}

void fpga_frame_model_swap(uint32_t chunk) {
    g_swap = true;
    g_swap_chunk = chunk;
}

void fpga_frame_model_status(void) {
    pm3_core_log("  FRAME port.. %u NOP, %u READ, %u CAPTURE, %u CANCEL, %u other, frame %u, START_TEST %u, %lu samples delivered,"
                 " %u flips, %u swaps (model)",
                 g_seen.nop, g_seen.read, g_seen.capture, g_seen.cancel, g_seen.other, g_count, g_stimulus ? 1 : 0,
                 (unsigned long)g_pos, g_seen.flips, g_seen.swaps);
}

int fpga_frame_model_xfer(const uint8_t *tx, uint8_t *rx, size_t len) {
    memset(rx, 0, len);
    if (len == 0) {
        return 0;
    }
    // The transaction takes its time on the wire, and the converter delivers meanwhile
    device_model_wait_us((uint32_t)len * WIRE_US_PER_BYTE);
    if (g_want && g_stimulus) {
        g_pos += (uint32_t)len * WIRE_US_PER_BYTE * SAMPLES_PER_US;
    }
    // Nothing on the bus answers: MISO reads what it is pulled to
    if (g_scenario == SCENARIO_SPI_SILENT || !device_model_configured()) {
        g_seen.other++;
        return 0;
    }
    bool running = g_scenario != SCENARIO_SPI_NOT_RUNNING;

    // The frame ends on its own, between two transactions
    if (g_want && !g_frozen && g_stimulus && (int32_t)(pm3_board_now_us() - g_ready_us) >= 0) {
        fill_frame();
        g_frozen = true;
        g_count++;
    }

    uint8_t command = tx[0];

    rx[0] = (uint8_t)((g_want && !g_frozen ? PM3_FPGA_SPI_ST_FILLING : 0) | (g_refused ? PM3_FPGA_SPI_ST_REFUSED : 0)
                      | (running ? PM3_FPGA_SPI_ST_RUNNING : 0) | (g_frozen ? PM3_FPGA_SPI_ST_HAS_DATA : 0));
    if (command == PM3_FPGA_SPI_NOP && len >= PM3_FPGA_SPI_HEADER_BYTES) {
        g_seen.nop++;
        rx[1] = 'P';
        rx[2] = 'M';
        rx[3] = PM3_FPGA_FRAME_VERSION;
        rx[4] = g_count;
        rx[5] = PM3_FPGA_FRAME_BYTES / 1024;
        if (len > PM3_FPGA_SPI_HEADER_BYTES) {
            rx[PM3_FPGA_SPI_HEADER_BYTES] = 0;
        }
    } else if (command == PM3_FPGA_SPI_READ && len >= PM3_FPGA_SPI_HEADER_BYTES) {
        uint32_t addr = (uint32_t)tx[1] << 8 | tx[2], length = (uint32_t)tx[3] << 8 | tx[4];

        g_seen.read++;
        rx[1] = g_count;
        rx[2] = g_scenario == SCENARIO_SPI_HEADER ? 0x7F : PM3_FPGA_FRAME_VERSION;
        rx[3] = tx[1]; // the echo of the address
        rx[4] = tx[2];
        // Inside: addr below the frame, at least one byte, addr + length at most the frame
        if (length == 0 || addr >= PM3_FPGA_FRAME_BYTES || length > PM3_FPGA_FRAME_BYTES - addr) {
            rx[5] = PM3_FPGA_SPI_FLAG_RANGE; // and the data bytes read 0
        } else if (!g_frozen) {
            rx[5] = PM3_FPGA_SPI_FLAG_NO_FRAME; // and the data bytes read 0
        } else {
            if (g_swap && addr == g_swap_chunk * PM3_FPGA_SPI_CHUNK_BYTES) {
                // A capture asked for elsewhere came to its end: another frame is in the
                // store, from where the converter is, or past the one it replaces. It is
                // so at every read of that chunk, never between two others
                g_seen.swaps++;
                g_base = (g_pos > g_base + PM3_FPGA_FRAME_BYTES ? g_pos : g_base + PM3_FPGA_FRAME_BYTES) + FRAME_LEAD;
                fill_frame();
                g_count++;
                rx[1] = g_count;
            }
            size_t bytes = length < len - PM3_FPGA_SPI_HEADER_BYTES ? length : len - PM3_FPGA_SPI_HEADER_BYTES;

            memcpy(rx + PM3_FPGA_SPI_HEADER_BYTES, g_store + addr, bytes);
            if (g_flip && g_flip_offset >= addr && g_flip_offset < addr + bytes) {
                rx[PM3_FPGA_SPI_HEADER_BYTES + g_flip_offset - addr] ^= 0x5A; // one byte wrong
                g_seen.flips++;
            }
        }
    } else if (command != PM3_FPGA_SPI_FILL && command != PM3_FPGA_SPI_CANCEL) {
        g_seen.other++;
    }

    // CAPTURE and CANCEL run at the end of their transaction, and only as the one
    // command byte. The reply carries the status from before: rx[0] is as it was read
    if (command == PM3_FPGA_SPI_FILL) {
        g_seen.capture++;
        if (len == 1 && running) {
            // The request goes down first and up again: the frame in the store is not a whole one from here
            g_want = true;
            g_frozen = false;
            g_refused = false;
            g_base = g_pos + FRAME_LEAD;
            g_ready_us = pm3_board_now_us() + FRAME_US;
        } else {
            g_refused = true;
        }
    }
    if (command == PM3_FPGA_SPI_CANCEL) {
        g_seen.cancel++;
        if (len == 1 && running) {
            g_want = false; // what was written is not a frame, and a whole one is not whole any more
            g_frozen = false;
            g_refused = false;
        } else {
            g_refused = true;
        }
    }
    return 0;
}
