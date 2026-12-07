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
// What the two sides of the loopback are told to do to the bytes between
// them. USB is a clean byte stream, the loopback can be made worse.

#ifndef PM3_LOOPBACK_FAULT_H
#define PM3_LOOPBACK_FAULT_H

#include <string.h>

typedef enum {
    FAULT_CLEAN,     // bytes as they come
    FAULT_SEGMENT,   // replies in 64 byte pieces, a pause inside every command
    FAULT_TRUNCATE,  // the 2nd CMD_PING of a boot arrives cut in half
    FAULT_BADCRC,    // the 2nd CMD_PING of a boot carries a wrong CRC
    FAULT_CORRUPT,   // one byte flipped in the 2nd chunk of every download
    FAULT_TEST_DROP, // the reply to the first CMD_SI2_FPGA_TEST of a boot is lost
    FAULT_COUNT
} fault_t;

// The CMD_PING of a boot that arrives damaged, counted from the first of a connection
#define FAULT_PING_INDEX 2

static inline const char *fault_name(fault_t fault) {
    static const char *const names[FAULT_COUNT] = {"clean", "segment", "truncate", "badcrc", "corrupt", "test_drop"};
    return fault < FAULT_COUNT ? names[fault] : "none";
}

// -1 when no mode has this name
static inline int fault_from_name(const char *name) {
    for (int fault = 0; fault < FAULT_COUNT; fault++) {
        if (strcmp(name, fault_name((fault_t)fault)) == 0) {
            return fault;
        }
    }
    return -1;
}

#endif // PM3_LOOPBACK_FAULT_H
