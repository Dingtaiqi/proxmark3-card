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
// PM3 Card S1 SI2 firmware: the PM3 client protocol over USB, nothing RF yet.

#include <errno.h>

#include <zephyr/kernel.h>

#include "pm3_board.h"
#include "pm3_core.h"
#include "pm3_cdc_zephyr.h"

int main(void) {
    pm3_bench.gpio_init_result = pm3_board_init();
    if (pm3_bench.gpio_init_result < 0) {
        return pm3_bench.gpio_init_result;
    }
    pm3_core_init();

    if (pm3_cdc_start()) {
        // Rails off, permit low, the debugger can still look at pm3_bench
        for (;;) {
            k_sleep(K_FOREVER);
        }
    }

    for (;;) {
        pm3_core_poll();
    }
}
