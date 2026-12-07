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
#include "pm3_fpga_spi.h"
#include "pm3_board.h"

#include <string.h>

// NOP: status, 'P', 'M', version, count, kbytes
#define NOP_BYTES 6
// A burst takes 5 µs in the FPGA; the status read after it is far longer
#define FILL_POLLS 20
// A frame of the frame port takes 410 µs, 16384 samples at 40 MS/s, and every
// poll is a NOP on the bus: the wait ends by itself. These bound it should the
// converter never start, START_TEST being the pin the firmware holds low
#define FRAME_WAIT_US 20000u
#define FRAME_POLLS 4096u

// One transaction is at most a chunk of the buffer and its header
#define TRANSFER_BYTES (PM3_FPGA_SPI_HEADER_BYTES + PM3_FPGA_SPI_CHUNK_BYTES)

static uint8_t g_tx[TRANSFER_BYTES];
static uint8_t g_rx[TRANSFER_BYTES];

const char *fpga_spi_result_name(enum pm3_fpga_spi_result result) {
    switch (result) {
        case FPGA_SPI_OK:
            return "ok";
        case FPGA_SPI_NO_ANSWER:
            return "no self-test port answering";
        case FPGA_SPI_NOT_RUNNING:
            return "clock not stable";
        case FPGA_SPI_REFUSED:
            return "fill refused";
        case FPGA_SPI_TIMEOUT:
            return "fill never ended";
        case FPGA_SPI_RANGE:
            return "outside the buffer";
        case FPGA_SPI_HEADER:
            return "reply does not match the request";
        case FPGA_SPI_VERSION:
            return "a version the firmware does not know";
        case FPGA_SPI_CAPACITY:
            return "a buffer that does not go with the version";
        case FPGA_SPI_SHORT:
            return "the transfer ended early";
        case FPGA_SPI_NO_FRAME:
            return "no whole frame in the port";
        case FPGA_SPI_FRAME_CHANGED:
            return "the frame changed during the read";
    }
    return "?";
}

enum pm3_fpga_spi_result fpga_spi_port(pm3_fpga_port_t *port) {
    const uint8_t tx[NOP_BYTES] = {PM3_FPGA_SPI_NOP};
    uint8_t rx[NOP_BYTES] = {0};

    if (pm3_board_spi_xfer(tx, rx, sizeof(rx))) {
        return FPGA_SPI_SHORT;
    }
    // The call sign of the ports. A floating MISO or another slave fails here.
    if (rx[1] != 'P' || rx[2] != 'M' || (rx[0] & 0x0F) != 0) {
        return FPGA_SPI_NO_ANSWER;
    }
    port->status = rx[0];
    port->version = rx[3];
    port->count = rx[4];
    // The version and the buffer it names are read from the wire, and have to
    // agree. The buffer is a count of kbytes there, and is judged as that: 80 of
    // them are not the 16 of the frame port, whatever sixteen bits make of them
    // in bytes
    if (port->version != PM3_FPGA_SPI_VERSION && port->version != PM3_FPGA_FRAME_VERSION) {
        return FPGA_SPI_VERSION;
    }
    if (rx[5] != (port->version == PM3_FPGA_SPI_VERSION ? PM3_FPGA_SPI_BUFFER_BYTES : PM3_FPGA_FRAME_BYTES) / 1024) {
        return FPGA_SPI_CAPACITY;
    }
    port->bytes = (uint16_t)((uint32_t)rx[5] << 10);
    return FPGA_SPI_OK;
}

enum pm3_fpga_spi_result fpga_spi_status(pm3_fpga_spi_status_t *status) {
    // The port of SI2 only. Everything else on the bus is no answer, as it always was
    pm3_fpga_port_t port;

    if (fpga_spi_port(&port) != FPGA_SPI_OK || port.version != PM3_FPGA_SPI_VERSION) {
        return FPGA_SPI_NO_ANSWER;
    }
    status->status = port.status;
    status->fill_count = port.count;
    return FPGA_SPI_OK;
}

enum pm3_fpga_spi_result fpga_spi_fill(pm3_fpga_spi_status_t *status) {
    // The port has to answer for itself, and be running, before its buffer is written
    enum pm3_fpga_spi_result result = fpga_spi_status(status);

    if (result != FPGA_SPI_OK) {
        return result;
    }
    if (!(status->status & PM3_FPGA_SPI_ST_RUNNING)) {
        return FPGA_SPI_NOT_RUNNING;
    }
    const uint8_t tx[1] = {PM3_FPGA_SPI_FILL};
    uint8_t rx[1] = {0};

    // One byte and no more: the FPGA runs the command at the end of the
    // transaction only then. The buffer is nobody else's while it is written,
    // the nRF is the only master of the bus.
    if (pm3_board_spi_xfer(tx, rx, sizeof(rx))) {
        return FPGA_SPI_NO_ANSWER;
    }
    for (int poll = 0; poll < FILL_POLLS; poll++) {
        enum pm3_fpga_spi_result result = fpga_spi_status(status);

        if (result != FPGA_SPI_OK) {
            return result;
        }
        if (!(status->status & PM3_FPGA_SPI_ST_FILLING)) {
            if (status->status & PM3_FPGA_SPI_ST_REFUSED) {
                return FPGA_SPI_REFUSED;
            }
            // A burst that ended has data; the flag clears only with a configuration
            return status->status & PM3_FPGA_SPI_ST_HAS_DATA ? FPGA_SPI_OK : FPGA_SPI_HEADER;
        }
        pm3_board_sleep_ms(1);
    }
    return FPGA_SPI_TIMEOUT;
}

// One READ on the bus, len at most a chunk. The reply is checked against the
// request and against the port it came from: the version and the echo of the
// address, then that the port runs. The data stays in g_rx; flags gets the
// flags byte of the reply, count the count in it. What the port said of itself
// is kept, also when it says it is not running
static enum pm3_fpga_spi_result read_transfer(pm3_fpga_port_t *port, uint32_t addr, uint32_t len, uint8_t *flags,
                                              uint8_t *count) {
    g_tx[0] = PM3_FPGA_SPI_READ;
    g_tx[1] = (uint8_t)(addr >> 8);
    g_tx[2] = (uint8_t)addr;
    g_tx[3] = (uint8_t)(len >> 8);
    g_tx[4] = (uint8_t)len;
    g_tx[5] = 0;
    if (pm3_board_spi_xfer(g_tx, g_rx, PM3_FPGA_SPI_HEADER_BYTES + len)) {
        return FPGA_SPI_SHORT;
    }
    // The port echoes what it understood, and says what it is
    if (g_rx[2] != port->version || g_rx[3] != g_tx[1] || g_rx[4] != g_tx[2]) {
        return FPGA_SPI_HEADER;
    }
    port->status = g_rx[0];
    port->count = g_rx[1];
    port->flags = g_rx[5];
    if (!(g_rx[0] & PM3_FPGA_SPI_ST_RUNNING)) {
        return FPGA_SPI_NOT_RUNNING;
    }
    *flags = g_rx[5];
    *count = g_rx[1];
    return FPGA_SPI_OK;
}

enum pm3_fpga_spi_result fpga_spi_read_raw(uint32_t addr, uint32_t len, uint8_t *dest, uint8_t *fill_count, uint8_t *flags) {
    pm3_fpga_port_t port = {.version = PM3_FPGA_SPI_VERSION, .bytes = PM3_FPGA_SPI_BUFFER_BYTES};
    uint8_t reply_flags = 0, count = 0;

    if (len == 0 || len > PM3_FPGA_SPI_BUFFER_BYTES) {
        return FPGA_SPI_RANGE;
    }
    enum pm3_fpga_spi_result result = read_transfer(&port, addr, len, &reply_flags, &count);

    if (result == FPGA_SPI_SHORT) {
        return FPGA_SPI_NO_ANSWER; // the answer of this port's calls, as it always was
    }
    if (result != FPGA_SPI_OK) {
        return result;
    }
    // The data comes back also when the request was outside: zeros then
    memcpy(dest, g_rx + PM3_FPGA_SPI_HEADER_BYTES, len);
    if (fill_count != NULL) {
        *fill_count = count;
    }
    if (flags != NULL) {
        *flags = reply_flags;
    }
    if (reply_flags & PM3_FPGA_SPI_FLAG_RANGE) {
        return FPGA_SPI_RANGE;
    }
    return FPGA_SPI_OK;
}

enum pm3_fpga_spi_result fpga_spi_read(uint32_t addr, uint32_t len, uint8_t *dest, uint8_t *fill_count) {
    if (len == 0 || addr > PM3_FPGA_SPI_BUFFER_BYTES || len > PM3_FPGA_SPI_BUFFER_BYTES - addr) {
        return FPGA_SPI_RANGE;
    }
    return fpga_spi_read_raw(addr, len, dest, fill_count, NULL);
}

// ---- The frame port of PM3-Card-SI3. The three single commands put one
// transaction on the bus each, of a port that said what it is (fpga_spi_port)

enum pm3_fpga_spi_result fpga_spi_frame_start(pm3_fpga_port_t *port) {
    if (port->version != PM3_FPGA_FRAME_VERSION) {
        return FPGA_SPI_VERSION;
    }
    if (!(port->status & PM3_FPGA_SPI_ST_RUNNING)) {
        return FPGA_SPI_NOT_RUNNING;
    }
    const uint8_t tx[1] = {PM3_FPGA_SPI_FILL};
    uint8_t rx[1] = {0};

    // One byte and no more: the port asks for the frame at the end of the
    // transaction only then
    if (pm3_board_spi_xfer(tx, rx, sizeof(rx))) {
        return FPGA_SPI_SHORT;
    }
    port->status = rx[0];
    return FPGA_SPI_OK;
}

enum pm3_fpga_spi_result fpga_spi_frame_cancel(pm3_fpga_port_t *port) {
    if (port->version != PM3_FPGA_FRAME_VERSION) {
        return FPGA_SPI_VERSION;
    }
    if (!(port->status & PM3_FPGA_SPI_ST_RUNNING)) {
        return FPGA_SPI_NOT_RUNNING;
    }
    const uint8_t tx[1] = {PM3_FPGA_SPI_CANCEL};
    uint8_t rx[1] = {0};

    if (pm3_board_spi_xfer(tx, rx, sizeof(rx))) {
        return FPGA_SPI_SHORT;
    }
    port->status = rx[0];
    return FPGA_SPI_OK;
}

enum pm3_fpga_spi_result fpga_spi_frame_wait(pm3_fpga_port_t *port, uint32_t *wait_us) {
    uint32_t start = pm3_board_now_us();

    for (unsigned poll = 0; poll < FRAME_POLLS; poll++) {
        enum pm3_fpga_spi_result result = fpga_spi_port(port);

        if (result != FPGA_SPI_OK) {
            return result;
        }
        if (port->version != PM3_FPGA_FRAME_VERSION) {
            return FPGA_SPI_VERSION;
        }
        if (!(port->status & PM3_FPGA_SPI_ST_RUNNING)) {
            return FPGA_SPI_NOT_RUNNING;
        }
        // A CAPTURE that was not one command byte is refused, and nothing is captured
        if (port->status & PM3_FPGA_SPI_ST_REFUSED) {
            return FPGA_SPI_REFUSED;
        }
        if (port->status & PM3_FPGA_SPI_ST_HAS_DATA) {
            if (wait_us != NULL) {
                *wait_us = pm3_board_now_us() - start;
            }
            return FPGA_SPI_OK;
        }
        // Every poll is a transaction on the bus, the clock moves on with it
        if (pm3_board_now_us() - start > FRAME_WAIT_US) {
            return FPGA_SPI_TIMEOUT;
        }
    }
    return FPGA_SPI_TIMEOUT;
}

enum pm3_fpga_spi_result fpga_spi_frame_capture(pm3_fpga_port_t *port, uint32_t *wait_us) {
    // The port has to answer for itself, be the frame port and run, before a capture is asked for
    enum pm3_fpga_spi_result result = fpga_spi_port(port);

    if (result != FPGA_SPI_OK) {
        return result;
    }
    if (port->version != PM3_FPGA_FRAME_VERSION) {
        return FPGA_SPI_VERSION;
    }
    result = fpga_spi_frame_start(port);
    if (result != FPGA_SPI_OK) {
        return result;
    }
    // The status in the reply of the CAPTURE is the one from before the command:
    // whether the port took it is read at the first poll
    return fpga_spi_frame_wait(port, wait_us);
}

enum pm3_fpga_spi_result fpga_spi_frame_read(uint32_t addr, uint32_t len, uint8_t *dest, pm3_fpga_port_t *port) {
    uint8_t flags = 0, count = 0;

    if (port->version != PM3_FPGA_FRAME_VERSION) {
        return FPGA_SPI_VERSION;
    }
    // The capacity the port named on the wire bounds the request, and a transaction is a chunk
    if (len == 0 || len > PM3_FPGA_SPI_CHUNK_BYTES || addr > port->bytes || len > port->bytes - addr) {
        return FPGA_SPI_RANGE;
    }
    enum pm3_fpga_spi_result result = read_transfer(port, addr, len, &flags, &count);

    if (result != FPGA_SPI_OK) {
        return result;
    }
    // Flags bit 0: the port and the firmware do not agree on what is inside.
    // Bit 1, or no whole frame in the status: a frame that is being written,
    // or none since the last CAPTURE or CANCEL, is no data
    if (flags & PM3_FPGA_SPI_FLAG_RANGE) {
        return FPGA_SPI_RANGE;
    }
    if ((flags & PM3_FPGA_SPI_FLAG_NO_FRAME) || !(g_rx[0] & PM3_FPGA_SPI_ST_HAS_DATA)) {
        return FPGA_SPI_NO_FRAME;
    }
    memcpy(dest, g_rx + PM3_FPGA_SPI_HEADER_BYTES, len);
    return FPGA_SPI_OK;
}

enum pm3_fpga_spi_result fpga_spi_frame_read_all(uint32_t addr, uint32_t len, uint8_t *dest, pm3_fpga_port_t *port,
                                                      uint32_t *read_us) {
    uint32_t start = pm3_board_now_us();
    uint32_t done = 0; // bytes of dest that hold a chunk of the frame
    uint8_t count = 0;  // the frame the first chunk came from

    if (port->version != PM3_FPGA_FRAME_VERSION) {
        return FPGA_SPI_VERSION;
    }
    if (len == 0 || addr > port->bytes || len > port->bytes - addr) {
        return FPGA_SPI_RANGE;
    }
    while (done < len) {
        uint32_t chunk = len - done;

        if (chunk > PM3_FPGA_SPI_CHUNK_BYTES) {
            chunk = PM3_FPGA_SPI_CHUNK_BYTES;
        }
        enum pm3_fpga_spi_result result = fpga_spi_frame_read(addr + done, chunk, dest + done, port);

        // Every chunk names the frame it is of: one that was replaced on the way, by a capture
        // asked for elsewhere, ends the read. What was asked for is cleared to its last byte:
        // nothing of two frames stays for the caller
        if (result == FPGA_SPI_OK && done != 0 && port->count != count) {
            result = FPGA_SPI_FRAME_CHANGED;
        }
        if (result != FPGA_SPI_OK) {
            memset(dest, 0, len);
            return result;
        }
        if (done == 0) {
            count = port->count;
        }
        done += chunk;
    }
    if (read_us != NULL) {
        *read_us = pm3_board_now_us() - start;
    }
    return FPGA_SPI_OK;
}
