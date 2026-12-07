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
#include "pm3_fpga_testsrc.h"

uint32_t pm3_fpga_testsrc_lfsr(uint32_t steps) {
    uint32_t lfsr = PM3_FPGA_TESTSRC_SEED;

    while (steps--) {
        uint32_t bit = (lfsr >> 31 ^ lfsr >> 21 ^ lfsr >> 1 ^ lfsr) & 1;
        lfsr = (lfsr << 1) | (~bit & 1);
    }
    return lfsr;
}

uint32_t pm3_fpga_testsrc_word(uint32_t i, uint8_t burst) {
    uint16_t index = (uint16_t)i;

    return pm3_fpga_testsrc_lfsr(i + 1) ^ ((uint32_t)index << 16 | (uint32_t)(uint16_t)~index) ^ burst;
}

void pm3_fpga_testsrc_bytes(uint32_t addr, uint8_t burst, uint8_t *out, uint32_t len) {
    uint32_t lfsr = PM3_FPGA_TESTSRC_SEED;
    uint32_t word = addr / 4;

    // The register runs from the first word on, a step for every word
    for (uint32_t steps = word + 1; steps > 0; steps--) {
        uint32_t bit = (lfsr >> 31 ^ lfsr >> 21 ^ lfsr >> 1 ^ lfsr) & 1;
        lfsr = (lfsr << 1) | (~bit & 1);
    }
    for (uint32_t k = 0; k < len; k++) {
        if (k != 0 && (addr + k) % 4 == 0) {
            uint32_t bit = (lfsr >> 31 ^ lfsr >> 21 ^ lfsr >> 1 ^ lfsr) & 1;
            lfsr = (lfsr << 1) | (~bit & 1);
            word++;
        }
        uint16_t index = (uint16_t)word;
        uint32_t value = lfsr ^ ((uint32_t)index << 16 | (uint32_t)(uint16_t)~index) ^ burst;

        out[k] = (uint8_t)(value >> (8 * (3 - (addr + k) % 4)));
    }
}
