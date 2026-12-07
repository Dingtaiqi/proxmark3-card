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
// What the device sim makes its hardware do: the power of the digital
// domain, the configuration port of the FPGA and the image. The sim acts it
// out in its model, the client harness knows what to expect.

#ifndef PM3_LOOPBACK_SCENARIO_H
#define PM3_LOOPBACK_SCENARIO_H

#include <string.h>

typedef enum {
    SCENARIO_OK,                 // everything answers as it should
    SCENARIO_POWER_PG_TIMEOUT,   // the core stops at 850 mV
    SCENARIO_POWER_PREBIASED,    // 400 mV on the core before any request
    SCENARIO_POWER_ADC,          // the reading of CORE_PG fails after two good ones
    SCENARIO_POWER_GPIO,         // AUX_ENABLE does not reach its pin
    SCENARIO_POWER_PG_LOST_IN_LOAD, // the core sags once the download is under way
    SCENARIO_FPGA_GPIO,          // PROGRAM_B cannot be driven
    SCENARIO_FPGA_INIT_STUCK,    // INIT_B stays up on the PROGRAM_B pulse: no FPGA
    SCENARIO_FPGA_INIT_STUCK_LOW, // the memory is never cleared
    SCENARIO_FPGA_INIT_SLOW,     // the memory clears too slowly for the wait
    SCENARIO_FPGA_INIT_DROP,     // INIT_B drops in the middle of the data
    SCENARIO_FPGA_DONE_STUCK,    // DONE stays up on the PROGRAM_B pulse
    SCENARIO_FPGA_DONE_NEVER,    // the data is out and DONE does not come
    SCENARIO_IMAGE_NONE,         // the firmware carries no image
    SCENARIO_IMAGE_CUT_FILE,     // the image file is shorter than its header says
    SCENARIO_IMAGE_CUT_DATA,     // the header agrees with a file that lost data
    // CORE_PG against the clock after SYS_5V. The ramp of the candidate
    // regulator is an input here, the firmware's waits stay as they are.
    SCENARIO_PG_EARLY,           // 100 µs: the board as built
    SCENARIO_PG_RAMP_2MS,        // 2.3 ms: the candidate of the next board
    SCENARIO_PG_LATE,            // 33.9 ms: just inside the 40 ms the firmware waits
    SCENARIO_PG_TOO_LATE,        // 36 ms: outside
    SCENARIO_POWER_PG_TIMEOUT_ONCE, // never on the first attempt of a boot, then as built
    SCENARIO_POWER_SAG_ONCE,     // the core goes half a millisecond into the first download, once
    // The self-test port of the FPGA over SPI, with the FPGA configured
    SCENARIO_SPI_SILENT,         // nothing on MISO
    SCENARIO_SPI_NOT_RUNNING,    // the clock is not stable, the port says so
    SCENARIO_SPI_NO_DATA,        // a burst never completes
    SCENARIO_SPI_FILL_STUCK,     // the fill flag never clears
    SCENARIO_SPI_HEADER,         // the version of the reply is not the one asked for
    SCENARIO_SPI_RANGE,          // every read is flagged as outside the buffer
    SCENARIO_SPI_FLIP,           // one data byte of every read is wrong: the host must see it
    SCENARIO_COUNT
} scenario_t;

// The link goes away while a configuration is running, the device keeps running
#define LINK_FAULT_USB_DROP "usb_drop"

static inline const char *scenario_name(scenario_t scenario) {
    static const char *const names[SCENARIO_COUNT] = {
        "ok", "pg_timeout", "prebiased", "adc", "gpio", "pg_lost_in_load",
        "fpga_gpio", "init_stuck", "init_stuck_low", "init_slow", "init_drop",
        "done_stuck", "done_never", "image_none", "image_cut_file", "image_cut_data",
        "pg_early", "pg_ramp_2ms", "pg_late", "pg_too_late", "pg_timeout_once", "pg_sag_once",
        "spi_silent", "spi_not_running", "spi_no_data", "spi_fill_stuck", "spi_header", "spi_range", "spi_flip",
    };
    return scenario < SCENARIO_COUNT ? names[scenario] : "?";
}

// -1 when no scenario has this name
static inline int scenario_from_name(const char *name) {
    for (int scenario = 0; scenario < SCENARIO_COUNT; scenario++) {
        if (strcmp(name, scenario_name((scenario_t)scenario)) == 0) {
            return scenario;
        }
    }
    return -1;
}

#endif // PM3_LOOPBACK_SCENARIO_H
