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
// The digital domain of the FPGA: the system rail, the core, the auxiliary
// and the I/O rails. The state machine is the one of the SI1 ADC bench
// (reports/SI1-全速ADC/mcu/src/power_sequence.c); the board supplies the
// rails and the reading of the core voltage. The analog front end is not
// part of it and stays off.

#ifndef PM3_POWER_H
#define PM3_POWER_H

#include <stdbool.h>
#include <stdint.h>

enum pm3_power_stage {
    PM3_POWER_OFF,
    PM3_POWER_CORE_RAMP,
    PM3_POWER_AUX_RAMP,
    PM3_POWER_IO_RAMP,
    PM3_POWER_READY,
    PM3_POWER_IO_DISCHARGE,
    PM3_POWER_AUX_DISCHARGE,
};

enum pm3_power_error {
    PM3_POWER_OK,
    PM3_POWER_PG_TIMEOUT,     // the core did not reach its window
    PM3_POWER_PG_LOST,        // it left the window after the I/O rail was on its way
    PM3_POWER_CORE_PREBIASED, // there was core voltage before the request
    PM3_POWER_ADC_FAULT,      // no reading of the core voltage
    PM3_POWER_RAIL_FAULT,     // an enable did not take its level
};

enum pm3_power_request {
    PM3_POWER_NO_REQUEST,
    PM3_POWER_START,
    PM3_POWER_STOP,
};

// Bits of the rail mask, and of the enable levels the board reads back
enum { PM3_RAIL_SYS = 1, PM3_RAIL_AUX = 2, PM3_RAIL_IO = 4, PM3_RAIL_AFE = 8 };

struct pm3_power_sequence {
    enum pm3_power_stage stage;
    enum pm3_power_error error;
    uint32_t entered_ms;
    uint8_t consecutive_good;
    int rail_errno; // of PM3_POWER_RAIL_FAULT
};

// READY lasts PM3_POWER_HOLD_MS from the request that brought it there. A
// later request for the rails starts that time over without moving them.
// CORE_PG is pulled up to the core rail, in regulation it reads about 1000 mV.
// The window is a board measurement, ripple is characterized at the FPGA.
#define PM3_POWER_CORE_MIN_MV 970
#define PM3_POWER_CORE_MAX_MV 1030

// The digital domain goes off again after this long without a request
#ifndef PM3_POWER_HOLD_MS
#define PM3_POWER_HOLD_MS 30000
#endif

uint8_t pm3_power_rail_mask(enum pm3_power_stage stage);
const char *pm3_power_stage_name(enum pm3_power_stage stage);
const char *pm3_power_error_name(enum pm3_power_error error);
void pm3_power_tick(struct pm3_power_sequence *s, uint32_t now, int core_mv, enum pm3_power_request command);

// One reading of the core and a step of the sequence, the rails follow it.
// An enable that does not take its level ends the sequence with the rails off.
void pm3_power_service(uint32_t now, enum pm3_power_request command);
// The sequence is anywhere but off, so it wants to be serviced
bool pm3_power_active(void);
bool pm3_power_ready(void);
const struct pm3_power_sequence *pm3_power_state(void);
int pm3_power_core_mv(void);

#endif // PM3_POWER_H
