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
// The device memory behind CMD_DOWNLOAD_BIGBUF.

#ifndef PM3_BIGBUF_H
#define PM3_BIGBUF_H

#include <stdint.h>

#ifndef PM3_BIGBUF_SIZE
#define PM3_BIGBUF_SIZE 32768
#endif

uint8_t *pm3_bigbuf_addr(void);
uint32_t pm3_bigbuf_size(void);
// Bytes holding the test block or a capture, 0 after pm3_bigbuf_clear()
uint32_t pm3_bigbuf_valid(void);
// Bytes a reader wrote at the start of BigBuf, 0 to accept nothing
void pm3_bigbuf_set_valid(uint32_t len);
void pm3_bigbuf_clear(void);
void pm3_bigbuf_load_testblock(void);

#endif // PM3_BIGBUF_H
