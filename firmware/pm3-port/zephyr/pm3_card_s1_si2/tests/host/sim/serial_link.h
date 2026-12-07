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
// One end of a serial port for the device sim, the board's side of a
// virtual pair (com0com). The client on the other end comes through the
// serial backend of the tree. Windows only, like a COM port.

#ifndef PM3_SERIAL_LINK_H
#define PM3_SERIAL_LINK_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct serial_link serial_link_t;

// The port by name, the only one this opens. NULL when it cannot be opened
serial_link_t *serial_link_open(const char *port);
// True when a byte can be read, after waiting up to timeout_ms
bool serial_link_wait(serial_link_t *link, uint32_t timeout_ms);
// The bytes that are there, up to len; below zero when the link went away
int serial_link_read(serial_link_t *link, uint8_t *data, size_t len);
// 0 once every byte is out, -1 when the link went away
int serial_link_write(serial_link_t *link, const uint8_t *data, size_t len);
void serial_link_close(serial_link_t *link);

#endif // PM3_SERIAL_LINK_H
