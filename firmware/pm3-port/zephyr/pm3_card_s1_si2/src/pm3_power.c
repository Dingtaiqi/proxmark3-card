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

#include "pm3_power.h"
#include "pm3_board.h"

static struct pm3_power_sequence g_sequence;
static uint8_t g_rails;
static int g_core_mv;

uint8_t pm3_power_rail_mask(enum pm3_power_stage stage) {
    switch (stage) {
        case PM3_POWER_CORE_RAMP:
            return PM3_RAIL_SYS;
        case PM3_POWER_AUX_RAMP:
        case PM3_POWER_IO_DISCHARGE:
            return PM3_RAIL_SYS | PM3_RAIL_AUX;
        case PM3_POWER_IO_RAMP:
        case PM3_POWER_READY:
            return PM3_RAIL_SYS | PM3_RAIL_AUX | PM3_RAIL_IO;
        case PM3_POWER_AUX_DISCHARGE:
            return PM3_RAIL_SYS;
        case PM3_POWER_OFF:
            break;
    }
    return 0;
}

const char *pm3_power_stage_name(enum pm3_power_stage stage) {
    switch (stage) {
        case PM3_POWER_OFF:
            return "off";
        case PM3_POWER_CORE_RAMP:
            return "core ramp";
        case PM3_POWER_AUX_RAMP:
            return "aux ramp";
        case PM3_POWER_IO_RAMP:
            return "io ramp";
        case PM3_POWER_READY:
            return "ready";
        case PM3_POWER_IO_DISCHARGE:
            return "io discharge";
        case PM3_POWER_AUX_DISCHARGE:
            return "aux discharge";
    }
    return "?";
}

const char *pm3_power_error_name(enum pm3_power_error error) {
    switch (error) {
        case PM3_POWER_OK:
            return "ok";
        case PM3_POWER_PG_TIMEOUT:
            return "power good timeout";
        case PM3_POWER_PG_LOST:
            return "power good lost";
        case PM3_POWER_CORE_PREBIASED:
            return "core already powered";
        case PM3_POWER_ADC_FAULT:
            return "no core reading";
        case PM3_POWER_RAIL_FAULT:
            return "enable pin not driven";
    }
    return "?";
}

static void enter(struct pm3_power_sequence *s, enum pm3_power_stage stage, uint32_t now) {
    s->stage = stage;
    s->entered_ms = now;
}

static void stop(struct pm3_power_sequence *s, uint32_t now) {
    if (s->stage == PM3_POWER_IO_RAMP || s->stage == PM3_POWER_READY) {
        enter(s, PM3_POWER_IO_DISCHARGE, now);
    } else if (s->stage == PM3_POWER_AUX_RAMP) {
        enter(s, PM3_POWER_AUX_DISCHARGE, now);
    } else if (s->stage == PM3_POWER_CORE_RAMP) {
        enter(s, PM3_POWER_OFF, now);
    }
}

void pm3_power_tick(struct pm3_power_sequence *s, uint32_t now, int core_mv, enum pm3_power_request command) {
    // A supervisory indication, the window above
    bool pg = core_mv >= PM3_POWER_CORE_MIN_MV && core_mv <= PM3_POWER_CORE_MAX_MV;
    uint32_t elapsed = now - s->entered_ms;

    if (command == PM3_POWER_STOP && s->stage >= PM3_POWER_CORE_RAMP && s->stage <= PM3_POWER_READY) {
        stop(s, now);
        return;
    }
    if (!pg && s->stage >= PM3_POWER_AUX_RAMP && s->stage <= PM3_POWER_READY) {
        s->error = core_mv < 0 ? PM3_POWER_ADC_FAULT : PM3_POWER_PG_LOST;
        stop(s, now);
        return;
    }

    switch (s->stage) {
        case PM3_POWER_OFF:
            if (command == PM3_POWER_START) {
                if (core_mv < 0 || core_mv > 100) {
                    s->error = core_mv < 0 ? PM3_POWER_ADC_FAULT : PM3_POWER_CORE_PREBIASED;
                    break;
                }
                s->consecutive_good = 0;
                s->error = PM3_POWER_OK;
                s->rail_errno = 0;
                enter(s, PM3_POWER_CORE_RAMP, now);
            }
            break;
        case PM3_POWER_CORE_RAMP:
            if (core_mv < 0) {
                s->error = PM3_POWER_ADC_FAULT;
                enter(s, PM3_POWER_OFF, now);
            } else if (elapsed >= 40) {
                s->error = PM3_POWER_PG_TIMEOUT;
                enter(s, PM3_POWER_OFF, now);
            } else if (elapsed >= 5) {
                s->consecutive_good = pg ? (uint8_t)(s->consecutive_good + 1) : 0;
                if (s->consecutive_good >= 3) {
                    enter(s, PM3_POWER_AUX_RAMP, now);
                }
            }
            break;
        case PM3_POWER_AUX_RAMP:
            if (elapsed >= 5) {
                enter(s, PM3_POWER_IO_RAMP, now);
            }
            break;
        case PM3_POWER_IO_RAMP:
            if (elapsed >= 5) {
                enter(s, PM3_POWER_READY, now);
            }
            break;
        case PM3_POWER_READY:
            // Another request for the rails starts the hold over, the rails stay as they are
            if (command == PM3_POWER_START) {
                s->entered_ms = now;
            } else if (elapsed >= PM3_POWER_HOLD_MS) {
                stop(s, now);
            }
            break;
        case PM3_POWER_IO_DISCHARGE:
            if (elapsed >= 5) {
                enter(s, PM3_POWER_AUX_DISCHARGE, now);
            }
            break;
        case PM3_POWER_AUX_DISCHARGE:
            if (elapsed >= 5) {
                enter(s, PM3_POWER_OFF, now);
            }
            break;
    }
}

// No mask has been applied since an enable refused to move
#define RAILS_UNKNOWN 0xFF

void pm3_power_service(uint32_t now, enum pm3_power_request command) {
    g_core_mv = pm3_board_core_mv();
    pm3_power_tick(&g_sequence, now, g_core_mv, command);

    uint8_t mask = pm3_power_rail_mask(g_sequence.stage);
    if (mask != g_rails) {
        if ((g_rails & PM3_RAIL_IO) && !(mask & PM3_RAIL_IO)) {
            // PROGRAM_B low: the design is stopped before the I/O rail collapses
            pm3_board_fpga_pins()->set_prog(false);
        }
        int rc = pm3_board_rails_set(mask);

        g_rails = rc ? RAILS_UNKNOWN : mask;
        if (rc && g_sequence.stage != PM3_POWER_OFF) {
            // A rail is not what the sequence asked for: nothing can be trusted
            // on it, everything goes off. The state machine is told nothing, it
            // would read the core of a half powered domain.
            g_sequence.stage = PM3_POWER_OFF;
            g_sequence.error = PM3_POWER_RAIL_FAULT;
            g_sequence.rail_errno = rc;
            g_rails = pm3_board_rails_set(0) ? RAILS_UNKNOWN : 0;
        }
    }
}

bool pm3_power_active(void) {
    return g_sequence.stage != PM3_POWER_OFF;
}

bool pm3_power_ready(void) {
    return g_sequence.stage == PM3_POWER_READY;
}

const struct pm3_power_sequence *pm3_power_state(void) {
    return &g_sequence;
}

int pm3_power_core_mv(void) {
    return g_core_mv;
}
