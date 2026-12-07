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
// Bring-up commands of the PM3 Card S1 SI2: the digital domain of the FPGA
// and its configuration. The numbers sit above the command list of the tree,
// which was free from 0x0190 on at v4.23346. Only this firmware answers
// them, the client of the tree has no caller.

#ifndef PM3_SI2_CMDS_H
#define PM3_SI2_CMDS_H

#include "common.h"
#include "pm3_fpga_spi.h"

// data: 1 byte, 0 = off, 1 = on. Without data it only reports
#define CMD_SI2_POWER 0x0190
// no data: configures the FPGA with the bitstream of the firmware
#define CMD_SI2_FPGA_LOAD 0x0191
// data: pm3_si2_fpga_test_req_t. The digital self-test port of the configured
// FPGA: a burst of its test source, read back where BigBuf is downloaded
#define CMD_SI2_FPGA_TEST 0x0192

// Reply data of CMD_SI2_POWER, the reason of the reply is a pm3_power_error
typedef struct {
    uint8_t stage;   // pm3_power_stage, what the software concluded
    uint8_t rails;   // PM3_RAIL_* it asked for
    uint8_t pins;    // PM3_RAIL_SYS AUX IO AFE, read back from the enable pins
    int16_t core_mv; // the last reading of CORE_PG
    uint16_t elapsed_ms;
} PACKED pm3_si2_power_t;

// Reply data of CMD_SI2_FPGA_LOAD, the reason of the reply is a pm3_fpga_error
typedef struct {
    uint32_t bytes_sent;
    uint32_t elapsed_ms;
    uint8_t init; // INIT_B when it ended
    uint8_t done; // DONE when it ended
} PACKED pm3_si2_fpga_t;

// op of a CMD_SI2_FPGA_TEST request
enum {
    PM3_FPGA_TEST_STATUS = 0,    // what the port says about itself
    PM3_FPGA_TEST_READ = 1,      // the buffer of the last burst, no new one
    PM3_FPGA_TEST_FILL_READ = 2, // one burst, then the buffer
};

typedef struct {
    uint8_t op;
    uint8_t reserved;
    uint16_t offset; // in the 4096 byte buffer of the port
    uint16_t length; // of a read, 1..4096: BigBuf[0..length) holds the bytes
} PACKED pm3_si2_fpga_test_req_t;

// Reply data of CMD_SI2_FPGA_TEST, the reason of the reply is a pm3_fpga_test_error
typedef struct {
    uint8_t op;
    uint8_t status;     // status byte of the port
    uint8_t fill_count; // bursts the port has completed
    uint8_t flags;      // flags byte of the read, 0 without one
    uint16_t offset;
    uint16_t length;    // bytes now in BigBuf
    uint16_t elapsed_ms;
} PACKED pm3_si2_fpga_test_t;

enum pm3_fpga_test_error {
    PM3_FPGA_TEST_OK = 0,
    PM3_FPGA_TEST_NOT_POWERED, // the digital domain is not ready, the test switches nothing on
    PM3_FPGA_TEST_BAD_ARG,     // not one of the ops, or not inside the buffer
    // The answers of the port follow, in the order of pm3_fpga_spi_result
    PM3_FPGA_TEST_NO_ANSWER,   // not the port on the bus
    PM3_FPGA_TEST_NOT_RUNNING, // the clock of the FPGA is not stable
    PM3_FPGA_TEST_REFUSED,     // the port took the last FILL for malformed
    PM3_FPGA_TEST_TIMEOUT,     // a burst never ended
    PM3_FPGA_TEST_RANGE,       // the port flags the request as outside the buffer
    PM3_FPGA_TEST_HEADER,      // the reply does not echo the request
    PM3_FPGA_TEST_NO_DATA,     // no burst completed since the configuration
};

_Static_assert(sizeof(pm3_si2_power_t) == 7, "pm3_si2_power_t layout");
_Static_assert(sizeof(pm3_si2_fpga_t) == 10, "pm3_si2_fpga_t layout");
_Static_assert(sizeof(pm3_si2_fpga_test_req_t) == 6, "pm3_si2_fpga_test_req_t layout");
_Static_assert(sizeof(pm3_si2_fpga_test_t) == 10, "pm3_si2_fpga_test_t layout");
// The port's answers land on the errors of the test one by one
_Static_assert(PM3_FPGA_TEST_HEADER - PM3_FPGA_TEST_NO_ANSWER == FPGA_SPI_HEADER - FPGA_SPI_NO_ANSWER,
               "pm3_fpga_test_error follows pm3_fpga_spi_result");

// data: pm3_frame_req_t. The frame port of PM3-Card-SI3 on the same four lines:
// one frame of 40 MS/s, 16384 bytes, read back over the SPI in chunks of 4096
// where BigBuf is downloaded. The same firmware carries both boards: which
// port is behind the SPI is read from the wire (fpga_spi_port), the reply names it
#define CMD_SI3_FRAME 0x0193

// op of a CMD_SI3_FRAME request
enum {
    PM3_FRAME_STATUS = 0,      // what is on the bus: its version, capacity and status
    PM3_FRAME_CAPTURE = 1,     // one capture, returned once a frame is whole
    PM3_FRAME_CANCEL = 2,      // the capture in progress is abandoned, the frame in the port is not whole any more
    PM3_FRAME_READ = 3,        // length bytes of the whole frame from offset: BigBuf[0..length)
    PM3_FRAME_CAPTURE_READ = 4 // one capture, then that
};

typedef struct {
    uint8_t op;
    uint8_t reserved;
    uint16_t offset; // in the 16384 byte frame
    uint16_t length; // of a read, 1..16384: BigBuf[0..length) holds the bytes
} PACKED pm3_frame_req_t;

// The rate the image of PM3-Card-SI3 clocks the converter at, fpga/si3: a
// frame of 16384 samples takes 409.6 µs. The bus cannot tell the rate, this
// is not a measurement
#define PM3_FRAME_SAMPLE_MSPS 40

// Reply data of CMD_SI3_FRAME, the reason of the reply is a pm3_frame_error
typedef struct {
    uint8_t op;
    uint8_t status;      // status byte of the port
    uint8_t frame_count; // frames the port has completed
    uint8_t flags;       // flags byte of the last chunk of the read
    uint8_t version;     // of the port on the bus
    uint8_t reserved;
    uint16_t capacity;   // bytes the port names
    uint16_t offset;
    uint16_t length;     // bytes now in BigBuf, 0 unless the whole request was read
    uint16_t chunk;      // bytes a transaction on the bus takes at the most
    uint16_t sample_msps; // sampling rate of the converter, as the image is designed
    uint32_t capture_us; // from the CAPTURE to the poll that saw the frame whole
    uint32_t read_us;    // the READs of the bus: the readout, apart from the sampling
} PACKED pm3_frame_t;

enum pm3_frame_error {
    PM3_FRAME_OK = 0,
    PM3_FRAME_NOT_POWERED, // the digital domain is not ready, the command switches nothing on
    PM3_FRAME_BAD_ARG,     // not one of the ops, or not inside the frame
    // The answers of the port follow, in the order of pm3_fpga_spi_result
    PM3_FRAME_NO_ANSWER,   // no port on the bus
    PM3_FRAME_NOT_RUNNING, // the clock of the FPGA is not stable
    PM3_FRAME_REFUSED,     // the port took the last CAPTURE for malformed
    PM3_FRAME_TIMEOUT,     // no whole frame in the wait: the converter did not run
    PM3_FRAME_RANGE,       // the port flags the request as outside the frame
    PM3_FRAME_HEADER,      // the reply does not echo the request
    PM3_FRAME_VERSION,     // a port of a version this firmware does not know
    PM3_FRAME_CAPACITY,    // a buffer that does not go with the version
    PM3_FRAME_SHORT,       // a transfer ended before every byte came through
    PM3_FRAME_NO_FRAME,    // no whole frame in the port
    PM3_FRAME_CHANGED,     // the frame changed during the read: nothing of it is in BigBuf
};

_Static_assert(sizeof(pm3_frame_req_t) == 6, "pm3_frame_req_t layout");
_Static_assert(sizeof(pm3_frame_t) == 24, "pm3_frame_t layout");
_Static_assert(PM3_FRAME_CHANGED - PM3_FRAME_NO_ANSWER == FPGA_SPI_FRAME_CHANGED - FPGA_SPI_NO_ANSWER,
               "pm3_frame_error follows pm3_fpga_spi_result");

#endif // PM3_SI2_CMDS_H
