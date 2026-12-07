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
// What the client harness and the board self-test tool take from
// client_stubs.c in place of the client's ui.c and util.c.

#ifndef PM3_CLIENT_STUBS_H
#define PM3_CLIENT_STUBS_H

#include <stdbool.h>
#include <stddef.h>

// Whether any line printed so far contains the text
bool stub_log_contains(const char *text);
// Forgets the lines, the next checks look at what comes after
void stub_log_clear(void);
// The number that follows the text in the last line that has the text
bool stub_log_last_number(const char *text, long *number);
// A tool with output of its own: only warnings and errors of the client go to
// stdout, the log still takes everything
void stub_log_quiet(bool quiet);
// The last line that has the text, without colour codes and without the "[#] "
// the debug channel of the device puts in front. False without such a line
bool stub_log_line(const char *text, char *out, size_t size);
// Every line since the last stub_log_clear(), as stub_log_line would show it,
// each ended by a newline: what the device printed for one command, and
// nothing from before it. How many bytes were written.
size_t stub_log_text(char *out, size_t size);

#endif // PM3_CLIENT_STUBS_H
