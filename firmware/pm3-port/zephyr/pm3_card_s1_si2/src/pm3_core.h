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
// PM3 command handling of the board, frames come from armsrc/cmd.c.

#ifndef PM3_CORE_H
#define PM3_CORE_H

#include <stdint.h>

void pm3_core_init(void);
// Serves one command when a whole one arrived
void pm3_core_poll(void);
// Text for the client log, same frame as DbpString()
void pm3_core_log(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
void pm3_core_log_line(const char *text);

typedef struct {
    uint32_t frames_rx, rx_errors, unknown_cmds, downloads;
    uint16_t last_cmd;
} pm3_core_stats_t;

const pm3_core_stats_t *pm3_core_stats(void);

#endif // PM3_CORE_H
