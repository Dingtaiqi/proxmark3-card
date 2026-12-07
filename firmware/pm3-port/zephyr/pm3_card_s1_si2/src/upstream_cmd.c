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
// armsrc/cmd.c is compiled from the tree, so the frames are the upstream ones.
// Two headers of its freestanding neighbourhood do not fit a hosted build:
//   string.h  the AT91 firmware's own libc, this build links a real one
//   BigBuf.h  RAMFUNC forces ARM mode, a Cortex-M has none. cmd.c uses no BigBuf.
// Their guards are defined after the libc header, so both are skipped.

#include <string.h>

#define __STRING_H
#define __BIGBUF_H

#include "../../../armsrc/cmd.c"
