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
// See LICENSE.txt for the text of the license.
//-----------------------------------------------------------------------------
// Content of BigBuf from boot until the first clear or capture, so a host
// can check the whole download path byte by byte and by checksum.

#ifndef PM3_TESTDATA_H
#define PM3_TESTDATA_H

#include "common.h"

#define PM3_TESTDATA_MAGIC 0x33544D50 // "PMT3"
#define PM3_TESTDATA_VERSION 1
#define PM3_TESTDATA_SEED 0x63A59F07

// Little endian, at offset 0 of BigBuf, followed by the payload up to its end
typedef struct {
    uint32_t magic;
    uint16_t version;
    uint16_t header_bytes;
    uint32_t block_bytes;
    uint32_t seed;
    uint32_t payload_crc32; // crc32_ex() over the payload
} PACKED pm3_testdata_hdr_t;

_Static_assert(sizeof(pm3_testdata_hdr_t) == 20, "pm3_testdata_hdr_t layout");

// xorshift32, payload byte i is the low byte of the (i+1)th step from the seed
static inline uint32_t pm3_testdata_step(uint32_t *state) {
    *state ^= *state << 13;
    *state ^= *state >> 17;
    *state ^= *state << 5;
    return *state;
}

#endif // PM3_TESTDATA_H
