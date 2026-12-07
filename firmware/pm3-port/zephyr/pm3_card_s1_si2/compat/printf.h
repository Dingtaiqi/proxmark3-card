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
// Stands in for armsrc/printf.h, which tree sources include when ON_DEVICE is
// defined. That one declares the firmware's own sprintf, this build has the libc one.
#ifndef PM3_COMPAT_PRINTF_H
#define PM3_COMPAT_PRINTF_H

#include <stdio.h>

#endif // PM3_COMPAT_PRINTF_H
