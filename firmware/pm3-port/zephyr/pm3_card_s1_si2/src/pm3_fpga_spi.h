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
// The transaction layer between the nRF and the ports of the FPGA. One
// firmware talks to two of them; which one is there is read from the wire
// (fpga_spi_port), never assumed:
//  - the digital self-test port of PM3-Card-S1-SI2, proxmark3-card
//    fpga/rtl/selftest_port.sv: version 0x01, a buffer of 4096 bytes, FILL;
//  - the frame port of PM3-Card-SI3, proxmark3-card
//    fpga/si3/rtl/si3_frame_port.sv: version 0x02, a frame of 16384 bytes,
//    CAPTURE and CANCEL.
// The firmware talks to the FPGA with it, the device sim of the host loopback
// answers it from a model, and the host tools read the traces of the
// simulated RTL through it: one implementation of the contract everywhere.
//
// SPI mode 0, most significant bit first. One command byte per transaction,
// then what the command asks for; every byte out has a byte in.
//   0x00 NOP     status, 'P', 'M', version, count, kbytes, then 0
//   0x01 READ    status, count, version, addr echo (2), flags, data
//   0x02 FILL    SI2: status. One burst of the test source into the buffer
//       CAPTURE  SI3: status. A new frame into the store
//   0x03 CANCEL  SI3: status. The capture in progress is abandoned
// A READ is six header bytes, then addr (2, big endian), len (2, big endian)
// on MOSI, and six reply bytes, then len data bytes on MISO. Inside the port
// the data follows, outside every data byte reads 0. The count is the bursts
// of the self-test port and the frames of the frame port, 8 bits both.
//
// status: bit 7 a burst or a frame is being written, bit 6 the last FILL,
//         CAPTURE or CANCEL was not one command byte, or the port was not
//         running, bit 5 the clock is stable, bit 4 a burst was completed,
//         or a whole frame is in the store
// flags:  bit 0 addr + len is outside, bit 1 (the frame port) no whole frame

#ifndef PM3_FPGA_SPI_H
#define PM3_FPGA_SPI_H

#include <stddef.h>
#include <stdint.h>

#define PM3_FPGA_SPI_BUFFER_BYTES 4096
#define PM3_FPGA_SPI_VERSION 0x01
#define PM3_FPGA_FRAME_VERSION 0x02
#define PM3_FPGA_FRAME_BYTES 16384
// One READ carries at most this many bytes: a frame goes over the bus in four
#define PM3_FPGA_SPI_CHUNK_BYTES 4096
#define PM3_FPGA_SPI_HEADER_BYTES 6

enum { PM3_FPGA_SPI_NOP = 0x00, PM3_FPGA_SPI_READ = 0x01, PM3_FPGA_SPI_FILL = 0x02, PM3_FPGA_SPI_CANCEL = 0x03 };

// Bits of the status byte
#define PM3_FPGA_SPI_ST_FILLING 0x80  // a burst is being written, a frame is being captured
#define PM3_FPGA_SPI_ST_REFUSED 0x40  // the last command of a capture was not one command byte, or the port was not running
#define PM3_FPGA_SPI_ST_RUNNING 0x20  // the clock is stable
#define PM3_FPGA_SPI_ST_HAS_DATA 0x10 // a burst has been completed, a whole frame is in the store
// Bits of the flags byte of a READ
#define PM3_FPGA_SPI_FLAG_RANGE 0x01 // addr + len is outside: the data bytes read 0
#define PM3_FPGA_SPI_FLAG_NO_FRAME 0x02 // the frame port: no whole frame is in the store

// What the layer answers
enum pm3_fpga_spi_result {
    FPGA_SPI_OK = 0,
    FPGA_SPI_NO_ANSWER,  // not the port, or nothing, on the bus
    FPGA_SPI_NOT_RUNNING,
    FPGA_SPI_REFUSED,
    FPGA_SPI_TIMEOUT,    // a burst never ended
    FPGA_SPI_RANGE,      // addr + len outside the buffer
    FPGA_SPI_HEADER,     // the reply does not echo the request
    // From here the port is told apart more finely. The calls that know the
    // self-test port (fpga_spi_status, fpga_spi_fill, fpga_spi_read) answer
    // NO_ANSWER to all of them, as they always did.
    FPGA_SPI_VERSION,    // the port names a version this firmware does not know
    FPGA_SPI_CAPACITY,   // the buffer the port names does not go with its version
    FPGA_SPI_SHORT,      // the transfer ended before every byte came through
    FPGA_SPI_NO_FRAME,   // no whole frame is in the store, or the port lost it
    FPGA_SPI_FRAME_CHANGED, // the frame changed between two chunks of one read
};

// What a port says about itself
typedef struct {
    uint8_t version;
    uint16_t bytes;     // the buffer it names once that goes with its version, 4096 or 16384; as it was otherwise
    uint8_t status;     // status byte of the last reply
    uint8_t count;      // bursts or frames completed, 8 bits
    uint8_t flags;      // flags byte of the last READ of a frame
} pm3_fpga_port_t;

typedef struct {
    uint8_t status;
    uint8_t fill_count; // bursts completed so far, 8 bits
} pm3_fpga_spi_status_t;

const char *fpga_spi_result_name(enum pm3_fpga_spi_result result);

// One transaction of the bus: tx in, rx out, both len bytes. 0 when every
// byte went through, a negative errno otherwise.
int pm3_board_spi_xfer(const uint8_t *tx, uint8_t *rx, size_t len);
// Microseconds since boot, for the waits of a capture
uint32_t pm3_board_now_us(void);

// ---- What is on the bus
// One NOP. The port is told by its call sign, its version and the buffer it names
enum pm3_fpga_spi_result fpga_spi_port(pm3_fpga_port_t *port);

// ---- The self-test port of SI2, version 0x01
enum pm3_fpga_spi_result fpga_spi_status(pm3_fpga_spi_status_t *status);
// One burst of the test source, returned once it is in the buffer
enum pm3_fpga_spi_result fpga_spi_fill(pm3_fpga_spi_status_t *status);
// len bytes of the buffer from addr, and the burst they belong to
enum pm3_fpga_spi_result fpga_spi_read(uint32_t addr, uint32_t len, uint8_t *dest, uint8_t *fill_count);
// The same without looking at addr and len first: the port flags the request
// in flags. NULL is allowed for both
enum pm3_fpga_spi_result fpga_spi_read_raw(uint32_t addr, uint32_t len, uint8_t *dest, uint8_t *fill_count, uint8_t *flags);

// ---- The frame port of PM3-Card-SI3, version 0x02. The three single commands
// put one transaction each on the bus, of a port that said what it is
// CAPTURE: one byte, a new frame is asked for at the end of the transaction
enum pm3_fpga_spi_result fpga_spi_frame_start(pm3_fpga_port_t *port);
// CANCEL: the capture in progress is abandoned and the frame in the store is not whole any more
enum pm3_fpga_spi_result fpga_spi_frame_cancel(pm3_fpga_port_t *port);
// The status read until a frame is whole: REFUSED, NOT_RUNNING or TIMEOUT as the port says.
// wait_us gets the time from the first poll to the one that saw the frame
enum pm3_fpga_spi_result fpga_spi_frame_wait(pm3_fpga_port_t *port, uint32_t *wait_us);
// A whole capture: the port answers for itself first, then CAPTURE, then the wait
enum pm3_fpga_spi_result fpga_spi_frame_capture(pm3_fpga_port_t *port, uint32_t *wait_us);
// At most PM3_FPGA_SPI_CHUNK_BYTES bytes of the whole frame from addr: version
// and address echoed, running, the frame whole. Nothing is written to dest otherwise
enum pm3_fpga_spi_result fpga_spi_frame_read(uint32_t addr, uint32_t len, uint8_t *dest, pm3_fpga_port_t *port);
// len bytes of the whole frame from addr in chunks over the bus, into dest:
// only while every chunk is of the frame the first one was of. A frame that
// changed on the way is FRAME_CHANGED and leaves dest cleared. read_us gets
// the time the READs took
enum pm3_fpga_spi_result fpga_spi_frame_read_all(uint32_t addr, uint32_t len, uint8_t *dest, pm3_fpga_port_t *port,
                                                      uint32_t *read_us);

#endif // PM3_FPGA_SPI_H
