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
// Byte stream between the host and the PM3 command handler, the USB CDC ACM
// data interface on the board, a socket in the host loopback test.
// Bytes keep their order, the transport may split or join them anywhere.

#ifndef PM3_TRANSPORT_H
#define PM3_TRANSPORT_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct {
    bool (*link_ready)(void);
    // True when a byte can be read, after waiting up to timeout_ms, no wait when zero
    bool (*rx_wait)(uint32_t timeout_ms);
    uint16_t (*rx_available)(void);
    uint8_t (*rx_byte)(void);
    // 0 once every byte is queued, -1 when the link went away
    int (*write)(const uint8_t *data, size_t len);
    void (*enable)(void);
    void (*disable)(void);
    uint32_t (*now_ms)(void);
} pm3_transport_t;

#endif // PM3_TRANSPORT_H
