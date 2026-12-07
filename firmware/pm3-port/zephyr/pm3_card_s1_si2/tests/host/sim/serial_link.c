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
// The board's end of a serial port for the device sim: the same port the
// firmware's USB CDC would be, held by Win32 calls. No flow control, so a
// peer that reads nothing never blocks the sim. A read comes back at once
// with what the port holds; waiting is polling, the sim's loop is coarse
// anyway.

#include "serial_link.h"

#ifdef _WIN32

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <windows.h>

struct serial_link {
    HANDLE handle;
};

serial_link_t *serial_link_open(const char *port) {
    char name[64];

    // COM10 and above need this form, the client's backend writes it too
    snprintf(name, sizeof(name), "\\\\.\\" "%s", port);
    HANDLE handle = CreateFileA(name, GENERIC_READ | GENERIC_WRITE, 0, NULL, OPEN_EXISTING, 0, NULL);
    if (handle == INVALID_HANDLE_VALUE) {
        return NULL;
    }
    DCB dcb;
    memset(&dcb, 0, sizeof(dcb));
    dcb.DCBlength = sizeof(dcb);
    // The line coding of the client: the firmware ignores it, a virtual pair has no baud
    if (!BuildCommDCBA("baud=460800 parity=N data=8 stop=1", &dcb) || !SetCommState(handle, &dcb)) {
        CloseHandle(handle);
        return NULL;
    }
    COMMTIMEOUTS timeouts;
    memset(&timeouts, 0, sizeof(timeouts));
    timeouts.ReadIntervalTimeout = MAXDWORD; // a read returns at once with what is there
    timeouts.WriteTotalTimeoutConstant = 2000;
    if (!SetCommTimeouts(handle, &timeouts)) {
        CloseHandle(handle);
        return NULL;
    }
    serial_link_t *link = calloc(1, sizeof(*link));
    if (link == NULL) {
        CloseHandle(handle);
        return NULL;
    }
    link->handle = handle;
    return link;
}

bool serial_link_wait(serial_link_t *link, uint32_t timeout_ms) {
    ULONGLONG deadline = GetTickCount64() + timeout_ms;

    for (;;) {
        DWORD errors = 0;
        COMSTAT status;
        if (!ClearCommError(link->handle, &errors, &status)) {
            return false;
        }
        if (status.cbInQue > 0) {
            return true;
        }
        if (GetTickCount64() >= deadline) {
            return false;
        }
        Sleep(1);
    }
}

int serial_link_read(serial_link_t *link, uint8_t *data, size_t len) {
    DWORD count = 0;

    if (!ReadFile(link->handle, data, (DWORD)len, &count, NULL)) {
        return -1;
    }
    return (int)count;
}

int serial_link_write(serial_link_t *link, const uint8_t *data, size_t len) {
    while (len > 0) {
        DWORD count = 0;
        if (!WriteFile(link->handle, data, (DWORD)len, &count, NULL) || count == 0) {
            return -1;
        }
        data += count;
        len -= count;
    }
    return 0;
}

void serial_link_close(serial_link_t *link) {
    if (link != NULL) {
        CloseHandle(link->handle);
        free(link);
    }
}

#endif // _WIN32
