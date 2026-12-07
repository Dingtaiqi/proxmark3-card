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
// The test source of the FPGA, rtl/selftest_port.sv, written out again for a
// host that wants to know what to expect, byte for byte.
//
// Word i of burst n is lfsr ^ {i, ~i} ^ n: a 32 bit XNOR register (taps
// 32 22 2 1) after i+1 steps from the seed, the 16 bit index in both halves,
// and the number of the burst in the low byte. A second burst differs from
// the first in every word, a stale read cannot pass for a new one.

#ifndef PM3_FPGA_TESTSRC_H
#define PM3_FPGA_TESTSRC_H

#include <stdint.h>

#define PM3_FPGA_TESTSRC_SEED 0xA5A55A5Au

// The state of the register after steps from the seed
uint32_t pm3_fpga_testsrc_lfsr(uint32_t steps);
// Word i of burst n
uint32_t pm3_fpga_testsrc_word(uint32_t i, uint8_t burst);
// len bytes of the buffer from byte addr, as the FPGA holds them
void pm3_fpga_testsrc_bytes(uint32_t addr, uint8_t burst, uint8_t *out, uint32_t len);

#endif // PM3_FPGA_TESTSRC_H
