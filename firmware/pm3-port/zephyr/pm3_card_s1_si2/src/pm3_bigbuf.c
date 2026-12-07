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

#include "pm3_bigbuf.h"
#include "pm3_testdata.h"
#include "crc32.h"

#include <string.h>

static uint8_t bigbuf[PM3_BIGBUF_SIZE] __attribute__((aligned(4)));
static uint32_t valid_len;

uint8_t *pm3_bigbuf_addr(void) {
    return bigbuf;
}

uint32_t pm3_bigbuf_size(void) {
    return sizeof(bigbuf);
}

uint32_t pm3_bigbuf_valid(void) {
    return valid_len;
}

void pm3_bigbuf_set_valid(uint32_t len) {
    valid_len = len > sizeof(bigbuf) ? sizeof(bigbuf) : len;
}

void pm3_bigbuf_clear(void) {
    memset(bigbuf, 0, sizeof(bigbuf));
    valid_len = 0;
}

void pm3_bigbuf_load_testblock(void) {
    pm3_testdata_hdr_t *header = (pm3_testdata_hdr_t *)bigbuf;
    uint32_t state = PM3_TESTDATA_SEED;

    for (size_t i = sizeof(*header); i < sizeof(bigbuf); i++) {
        bigbuf[i] = (uint8_t)pm3_testdata_step(&state);
    }

    header->magic = PM3_TESTDATA_MAGIC;
    header->version = PM3_TESTDATA_VERSION;
    header->header_bytes = sizeof(*header);
    header->block_bytes = sizeof(bigbuf);
    header->seed = PM3_TESTDATA_SEED;
    crc32_ex(bigbuf + sizeof(*header), sizeof(bigbuf) - sizeof(*header), (uint8_t *)&header->payload_crc32);
    valid_len = sizeof(bigbuf);
}
