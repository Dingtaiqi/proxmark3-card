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
// The board hooks of the device sim, on a model of the hardware: the four
// enables with the core voltage that follows them, CORE_PG as the SAADC
// would read it, and the configuration port of a 7 series FPGA. The model
// checks every bit of the image against the one of the build, and keeps
// count of what the software drove, for CMD_STATUS.
//
// The clock of the model is the real time of the host plus whatever the
// firmware asked to wait: its sleeps and pauses pass in an instant here, and
// the rails move on as if they had taken the time. What the firmware times
// is therefore deterministic, what the host takes between two commands is
// still in it.
//
// The numbers below are model inputs, not measurements. The first board
// measures the rails, INIT_B and the rest; software delays only order the
// enables and prove nothing about the slope of a rail.

#include <errno.h>
#include <stdio.h>
#include <string.h>

#include "device_model.h"
#include "host_time.h"
#include "pm3_board.h"
#include "pm3_core.h"
#include "pm3_fpga_image.h"

scenario_t g_scenario = SCENARIO_OK;

// What the permit line of CMD_STATUS says, print by print, and which lines of
// the pins a print carries: what device_sim.c was asked for. Nothing by
// default, the model has no pin that could raise the permit. The modes of the
// lines: 0 both, 1 no permit line, 2 the enable pins on the odd prints and
// the permit on the even ones, 3 no permit line from the second print on.
#define PERMIT_PRINTS 16
static uint8_t g_permit[PERMIT_PRINTS];
static int g_permit_prints, g_status_lines;
static unsigned g_status_prints;
static uint8_t g_permit_after;

#define CORE_NOMINAL_MV 1000
#define CORE_PREBIASED_MV 400
#define CORE_STALLED_MV 850
#define CORE_SAGGED_MV 820
#define CLEAR_US 1000 // INIT_B comes up this long after PROGRAM_B
#define SLOW_CLEAR_US 300000 // longer than the firmware waits
#define DONE_AFTER_CLOCKS 8 // DONE this many CCLK edges after the last bit
#define DROP_AT_BYTES 3000 // SCENARIO_FPGA_INIT_DROP
#define SAG_AT_BYTES 2000 // SCENARIO_POWER_PG_LOST_IN_LOAD
#define SAG_AFTER_CCLK_US 500 // SCENARIO_POWER_SAG_ONCE: the core goes this long into the download
#define BIT_US 2 // one CCLK period of the board, 4 Mbit/s

#define NO_BIT 0xFFFFFFFFu

static uint64_t g_wait_us; // what the firmware asked to wait

static uint64_t now_us(void) {
    return host_now_us() + g_wait_us;
}

static struct {
    uint8_t en; // levels on the enables, PM3_RAIL_*; the analog rail has none here
    uint64_t sys_on_us;
    uint64_t pg_good_us; // CORE_PG first read in the window after that
    unsigned starts; // times SYS_5V was enabled since the boot
    int core_mv; // the last reading
    unsigned readings;
    unsigned writes, changes;
    unsigned violations;
    bool sag_seen, sag_done; // SCENARIO_POWER_SAG_ONCE
    char first_violation[64];
} g_power;

enum fpga_state { FPGA_UNCONFIGURED, FPGA_CLEARING, FPGA_TAKING_DATA, FPGA_LAST_BIT_OUT, FPGA_STARTUP, FPGA_CRC_FAILED };

static struct {
    int prog, cclk, din; // as the software drives them, 1 when released to the pull-up
    int init, done; // as the FPGA answers, 0 without IO_3V3
    enum fpga_state state;
    uint64_t clear_done_us;
    uint64_t first_cclk_us; // the first configuration clock after SYS_5V
    uint32_t bits, clocks, pulses, loads;
    uint32_t first_bad_bit;
    uint32_t sent; // bytes of the image since the last PROGRAM_B pulse
    uint32_t drop_link_at;
    bool link_dropped;
} g_fpga;

// The image of the build, and a copy of it for the scenarios of the file
static const uint8_t *g_expect;
static size_t g_expect_bytes;
static uint8_t g_image[PM3_FPGA_IMAGE_FILE_BYTES];
static size_t g_image_len;

static void violate(const char *what) {
    g_power.violations++;
    if (g_power.first_violation[0] == '\0') {
        snprintf(g_power.first_violation, sizeof(g_power.first_violation), "%s", what);
    }
}

static bool fpga_powered(void) {
    return (g_power.en & PM3_RAIL_IO) != 0;
}

// IO_3V3 gone: the configuration is gone with it, the pull-ups read low
static void io_lost(void) {
    g_fpga.state = FPGA_UNCONFIGURED;
    g_fpga.init = g_fpga.done = 0;
    fpga_spi_model_lost(); // the self-test port is part of the FPGA
    fpga_frame_model_lost();
}

// A rising edge of CCLK with the FPGA powered
static void rising_edge(void) {
    if (g_fpga.first_cclk_us == 0) {
        g_fpga.first_cclk_us = now_us() - g_power.sys_on_us;
    }
    switch (g_fpga.state) {
        case FPGA_TAKING_DATA: {
            uint32_t index = g_fpga.bits;
            if (index >= g_expect_bytes * 8) {
                break;
            }
            int bit = (g_expect[index >> 3] >> (7 - (index & 7))) & 1;
            if (bit != g_fpga.din && g_fpga.first_bad_bit == NO_BIT) {
                g_fpga.first_bad_bit = index;
            }
            g_fpga.bits++;
            if (g_fpga.bits == g_expect_bytes * 8) {
                // The last bit is in. The CRC of the image is checked now,
                // INIT_B drops and stays low when it fails.
                g_fpga.state = FPGA_LAST_BIT_OUT;
                g_fpga.clocks = 0;
            }
            break;
        }
        case FPGA_LAST_BIT_OUT:
            g_fpga.clocks++;
            if (g_fpga.clocks >= DONE_AFTER_CLOCKS) {
                if (g_fpga.first_bad_bit != NO_BIT) {
                    g_fpga.state = FPGA_CRC_FAILED;
                    g_fpga.init = 0;
                } else if (g_scenario != SCENARIO_FPGA_DONE_NEVER) {
                    g_fpga.state = FPGA_STARTUP;
                    g_fpga.done = 1;
                    g_fpga.clocks = 0;
                    g_fpga.loads++;
                }
            }
            break;
        case FPGA_STARTUP:
            g_fpga.clocks++; // the start-up sequence runs on these
            break;
        default:
            break;
    }
}

static int model_set_prog(bool level) {
    int before = g_fpga.prog;

    if (!fpga_powered()) {
        violate("PROGRAM_B driven without IO_3V3");
    }
    if (g_scenario == SCENARIO_FPGA_GPIO && !level && before) {
        return -EIO; // the pin does not move
    }
    g_fpga.prog = level;
    if (before && !level && fpga_powered()) {
        // The configuration is forgotten, INIT_B and DONE follow at once
        g_fpga.pulses++;
        g_fpga.bits = g_fpga.clocks = g_fpga.sent = 0;
        g_fpga.first_bad_bit = NO_BIT;
        g_fpga.link_dropped = false;
        g_fpga.done = g_scenario == SCENARIO_FPGA_DONE_STUCK;
        g_fpga.init = g_scenario == SCENARIO_FPGA_INIT_STUCK;
        g_fpga.state = FPGA_CLEARING;
    } else if (!before && level) {
        g_fpga.clear_done_us = now_us() + (g_scenario == SCENARIO_FPGA_INIT_SLOW ? SLOW_CLEAR_US : CLEAR_US);
    }
    return 0;
}

static int model_set_cclk(bool level) {
    int before = g_fpga.cclk;

    if (!fpga_powered()) {
        violate("CCLK driven without IO_3V3");
    }
    g_fpga.cclk = level;
    if (!before && level && fpga_powered()) {
        rising_edge();
    }
    return 0;
}

static int model_set_din(bool level) {
    if (!fpga_powered()) {
        violate("DIN driven without IO_3V3");
    }
    g_fpga.din = level ? 1 : 0;
    return 0;
}

static bool model_get_init(void) {
    if (!fpga_powered()) {
        return false;
    }
    if (g_fpga.state == FPGA_CLEARING && g_fpga.prog && now_us() >= g_fpga.clear_done_us) {
        if (g_scenario == SCENARIO_FPGA_INIT_STUCK_LOW) {
            g_fpga.clear_done_us = now_us() + SLOW_CLEAR_US; // never cleared
        } else {
            g_fpga.init = 1;
            g_fpga.state = FPGA_TAKING_DATA;
        }
    }
    if (g_fpga.state == FPGA_TAKING_DATA && g_scenario == SCENARIO_FPGA_INIT_DROP && g_fpga.bits >= DROP_AT_BYTES * 8) {
        g_fpga.state = FPGA_CRC_FAILED;
        g_fpga.init = 0;
    }
    return g_fpga.init != 0;
}

static bool model_get_done(void) {
    return fpga_powered() && g_fpga.done;
}

// The fast way of the board: the bits go out back to back
static int model_send_bytes(const uint8_t *data, size_t len) {
    if (!fpga_powered()) {
        violate("data shifted without IO_3V3");
        return -EIO;
    }
    for (size_t i = 0; i < len; i++) {
        for (int bit = 7; bit >= 0; bit--) {
            g_fpga.din = (data[i] >> bit) & 1;
            g_fpga.cclk = 1;
            rising_edge();
            g_fpga.cclk = 0;
        }
        g_wait_us += 8 * BIT_US;
        g_fpga.sent++;
        if (g_fpga.drop_link_at != 0 && !g_fpga.link_dropped && g_fpga.sent >= g_fpga.drop_link_at) {
            g_fpga.link_dropped = true;
            g_fpga.drop_link_at = 0; // once per boot, a retry gets through
            sim_link_dropped();
        }
    }
    return 0;
}

static void model_sleep_us(uint32_t us) {
    g_wait_us += us;
}

static bool model_keep_powered(void) {
    pm3_power_service(pm3_board_now_ms(), PM3_POWER_NO_REQUEST);
    return pm3_power_ready();
}

static const pm3_fpga_pins_t g_model_pins = {
    .set_prog = model_set_prog,
    .set_cclk = model_set_cclk,
    .set_din = model_set_din,
    .get_init = model_get_init,
    .get_done = model_get_done,
    .send_bytes = model_send_bytes,
    .sleep_us = model_sleep_us,
    .now_ms = pm3_board_now_ms,
    .keep_powered = model_keep_powered,
};

const pm3_fpga_pins_t *pm3_board_fpga_pins(void) {
    return &g_model_pins;
}

uint32_t pm3_board_now_ms(void) {
    return (uint32_t)(now_us() / 1000);
}

void pm3_board_sleep_ms(uint32_t ms) {
    g_wait_us += (uint64_t)ms * 1000;
}

uint32_t pm3_board_now_us(void) {
    return (uint32_t)now_us();
}

// Time the hardware takes without the firmware asking: the wire time of a
// transaction on the bus to the FPGA
void device_model_wait_us(uint32_t us) {
    g_wait_us += us;
}

int pm3_board_rails_set(uint8_t mask) {
    g_power.writes++;
    if (mask & PM3_RAIL_AFE) {
        violate("AFE_ENABLE asked for");
    }
    uint8_t next = mask & (PM3_RAIL_SYS | PM3_RAIL_AUX | PM3_RAIL_IO);
    uint8_t before = g_power.en;
    int rc = 0;

    if (g_scenario == SCENARIO_POWER_GPIO && (mask & PM3_RAIL_AUX)) {
        // The AUX_ENABLE line is open, the pin does not move
        next &= (uint8_t)~PM3_RAIL_AUX;
        rc = -EIO;
    }
    // The enables come up in the order of the sequence and leave the other way
    if ((next & PM3_RAIL_AUX) && !(next & PM3_RAIL_SYS)) {
        violate("AUX enabled without SYS");
    }
    if ((next & PM3_RAIL_IO) && !(next & PM3_RAIL_AUX)) {
        violate("IO enabled without AUX");
    }
    if (next != before) {
        g_power.changes++;
    }
    if ((next & PM3_RAIL_SYS) && !(before & PM3_RAIL_SYS)) {
        g_power.sys_on_us = now_us();
        g_power.pg_good_us = 0;
        g_fpga.first_cclk_us = 0;
        g_power.starts++;
    }
    if (!(next & PM3_RAIL_SYS) && (before & PM3_RAIL_SYS) && g_power.sag_seen) {
        // The one sag of the scenario is spent with this attempt
        g_power.sag_done = true;
    }
    g_power.en = next;
    if (!(next & PM3_RAIL_IO)) {
        io_lost(); // the pull-ups of the port hang on a rail that is low
        if (next == 0) {
            // The board lets go of the port: the pull-ups take PROGRAM_B up
            g_fpga.prog = 1;
            g_fpga.cclk = g_fpga.din = 0;
        }
    } else if (!(before & PM3_RAIL_IO)) {
        // IO_3V3 on an unconfigured FPGA: it cleared its memory after power-on
        // and waits for a PROGRAM_B pulse, INIT_B up and DONE low
        g_fpga.state = FPGA_UNCONFIGURED;
        g_fpga.init = 1;
        g_fpga.done = 0;
    }
    return rc;
}

// Enables whose reading fails (--pin-fail), PM3_RAIL_SYS AUX IO AFE and 0x10
// for the permit of the AFE, and bits the firmware's mask of the enables has
// on whatever the pins read (--mask-or)
static unsigned g_pin_fail, g_mask_or;

void device_model_pin_fail(unsigned mask) {
    g_pin_fail = mask;
}

void device_model_mask_or(unsigned mask) {
    g_mask_or = mask;
}

uint8_t pm3_board_en_levels(void) {
    // A pin whose reading failed is left out of the mask, as the firmware
    // makes it: a failed reading counts as 0 there
    return (uint8_t)((g_power.en & ~g_pin_fail) | g_mask_or);
}

// The level of an enable for the line of the pins: -1 when its reading fails
static int pin_level(unsigned rail) {
    return (g_pin_fail & rail) != 0 ? -1 : (g_power.en & rail) != 0;
}

// When CORE_PG comes into the window after SYS_5V was enabled, in µs. A model
// input from the regulator review (reports/SI2-CFG-仿真复核/核心电源闭环):
// the board as built reaches 90 % in 60 µs, the candidate of the next board
// in 2.118 ms with CORE_PG over 0.8 V at 2.248 ms, and two arrivals placed
// around the 40 ms the firmware waits for the core.
static uint64_t pg_release_us(void) {
    switch (g_scenario) {
        case SCENARIO_PG_RAMP_2MS:
            return 2300;
        case SCENARIO_PG_LATE:
            return 33900;
        case SCENARIO_PG_TOO_LATE:
            return 36000;
        default:
            return 100;
    }
}

// Before the regulator releases its PG the pin reads low whatever the core does
int pm3_board_core_mv(void) {
    g_power.readings++;
    if (g_scenario == SCENARIO_POWER_ADC && g_power.readings > 2) {
        return -EIO;
    }
    int mv = 0;

    if (g_power.en & PM3_RAIL_SYS) {
        uint64_t elapsed = now_us() - g_power.sys_on_us;

        mv = elapsed >= pg_release_us() ? CORE_NOMINAL_MV : 0;
        switch (g_scenario) {
            case SCENARIO_POWER_PREBIASED:
                if (mv < CORE_PREBIASED_MV) {
                    mv = CORE_PREBIASED_MV;
                }
                break;
            case SCENARIO_POWER_PG_TIMEOUT:
                mv = CORE_STALLED_MV; // never
                break;
            case SCENARIO_POWER_PG_TIMEOUT_ONCE:
                if (g_power.starts == 1) {
                    mv = CORE_STALLED_MV; // the first attempt of a boot only
                }
                break;
            case SCENARIO_POWER_PG_LOST_IN_LOAD:
                // The core sags under the load of the configuration
                if (g_fpga.bits >= SAG_AT_BYTES * 8) {
                    mv = CORE_SAGGED_MV;
                }
                break;
            case SCENARIO_POWER_SAG_ONCE:
                // Once per boot, half a millisecond into the download
                if (!g_power.sag_done && g_fpga.first_cclk_us != 0 &&
                        now_us() - g_power.sys_on_us >= g_fpga.first_cclk_us + SAG_AFTER_CCLK_US) {
                    mv = CORE_SAGGED_MV;
                    g_power.sag_seen = true;
                }
                break;
            default:
                break;
        }
        if (mv >= PM3_POWER_CORE_MIN_MV && mv <= PM3_POWER_CORE_MAX_MV && g_power.pg_good_us == 0) {
            g_power.pg_good_us = elapsed;
        }
    } else if (g_scenario == SCENARIO_POWER_PREBIASED) {
        mv = CORE_PREBIASED_MV; // on before anything asked
    }
    g_power.core_mv = mv;
    return mv;
}

void pm3_board_image(const uint8_t **data, size_t *len) {
    *data = g_image_len ? g_image : NULL;
    *len = g_image_len;
}

bool device_model_configured(void) {
    return g_fpga.state == FPGA_STARTUP;
}

const char *pm3_board_fpga_image(void) {
    static char text[80];

    snprintf(text, sizeof(text), device_model_configured() ? "configured, %lu bytes of bitstream"
                                                           : "not configured, %lu bytes of bitstream",
             (unsigned long)(g_expect ? g_expect_bytes : 0));
    return text;
}

void device_model_boot(void) {
    memset(&g_power, 0, sizeof(g_power));
    memset(&g_fpga, 0, sizeof(g_fpga));
    g_fpga.prog = 1; // the pull-up of the board
    g_fpga.state = FPGA_UNCONFIGURED;
    g_fpga.first_bad_bit = NO_BIT;
    fpga_spi_model_lost();
    fpga_frame_model_lost();

    // The image of the build, cut the way the scenario wants it
    g_expect = NULL;
    g_expect_bytes = 0;
    g_image_len = 0;
    if (g_scenario == SCENARIO_IMAGE_NONE) {
        return;
    }
    memcpy(g_image, pm3_fpga_image, PM3_FPGA_IMAGE_FILE_BYTES);
    g_image_len = PM3_FPGA_IMAGE_FILE_BYTES;
    if (!pm3_fpga_bitstream_data(g_image, g_image_len, &g_expect, &g_expect_bytes)) {
        g_image_len = 0;
        return;
    }
    size_t offset = (size_t)(g_expect - g_image);

    if (g_scenario == SCENARIO_IMAGE_CUT_FILE) {
        g_image_len -= 10; // the header still promises the whole data
    } else if (g_scenario == SCENARIO_IMAGE_CUT_DATA) {
        // A file that lost data and says so: the FPGA never gets to the end
        uint32_t shorter = (uint32_t)(g_expect_bytes - 1000);

        for (int i = 0; i < 4; i++) {
            g_image[offset - 1 - i] = (uint8_t)(shorter >> (8 * i));
        }
        g_image_len = offset + shorter;
    }
}

void device_model_drop_link_at(uint32_t bytes) {
    g_fpga.drop_link_at = bytes;
}

bool device_model_permit_schedule(const char *schedule) {
    int count = 0;

    g_permit_after = 0;
    if (*schedule == '\0') {
        return false;
    }
    while (*schedule != '\0') {
        if ((*schedule != '0' && *schedule != '1') || count == PERMIT_PRINTS) {
            return false;
        }
        g_permit[count++] = (uint8_t)(*schedule++ - '0');
        if (*schedule == '+') {
            g_permit_after = g_permit[count - 1];
            schedule++;
            break;
        }
        if (*schedule == ',') {
            schedule++;
        }
    }
    if (*schedule != '\0') {
        return false;
    }
    g_permit_prints = count;
    return true;
}

void device_model_status_lines(int mode) {
    g_status_lines = mode;
}

static void ms_text(char *out, size_t size, uint64_t us) {
    snprintf(out, size, "%lu.%03lu ms", (unsigned long)(us / 1000), (unsigned long)(us % 1000));
}

void device_model_status(void) {
    static const char *const states[] = {"unconfigured", "clearing", "taking data", "last bit out", "configured", "crc failed"};
    char good[32] = "never", first[32] = "none", span[32] = "none";

    if (g_power.pg_good_us != 0) {
        ms_text(good, sizeof(good), g_power.pg_good_us);
    }
    if (g_fpga.first_cclk_us != 0) {
        ms_text(first, sizeof(first), g_fpga.first_cclk_us);
        if (g_power.pg_good_us != 0) {
            ms_text(span, sizeof(span), g_fpga.first_cclk_us - g_power.pg_good_us);
        }
    }
    unsigned print = ++g_status_prints;
    // The permit the schedule gives this print, 0 without one
    uint8_t permit = (int)print <= g_permit_prints ? g_permit[print - 1] : g_permit_after;
    bool pins_line = g_status_lines != 2 || print % 2 == 1;
    bool permit_line = g_status_lines == 0 || (g_status_lines == 2 && print % 2 == 0) || (g_status_lines == 3 && print == 1);
    if (pins_line) {
        pm3_core_log("  EN pins.... SYS %d AUX %d IO %d AFE %d, read back (model)", pin_level(PM3_RAIL_SYS),
                     pin_level(PM3_RAIL_AUX), pin_level(PM3_RAIL_IO), pin_level(PM3_RAIL_AFE));
    }
    if (permit_line) {
        if ((g_pin_fail & 0x10) != 0) {
            pm3_core_log("  AFE........ permit %d, status snapshot %u", -1, print);
        } else if (g_permit_prints == 0) {
            // There is no pin in the model that could raise it: no path in the firmware tries
            pm3_core_log("  AFE........ permit 0, never driven high (model)");
        } else {
            pm3_core_log("  AFE........ permit %u, status snapshot %u", (unsigned)permit, print);
        }
    }
    pm3_core_log("  CORE_PG.... %d mV, %u readings, in window at %s after SYS_5V (model)", g_power.core_mv, g_power.readings,
                 good);
    pm3_core_log("  CCLK first. %s after SYS_5V, %s after CORE_PG was in window (model)", first, span);
    pm3_core_log("  Rails...... %u writes, %u changes, %u violations (model)", g_power.writes, g_power.changes,
                 g_power.violations);
    pm3_core_log("  FPGA....... PROGRAM_B %d CCLK %d DIN %d INIT_B %d DONE %d, %s (model)", g_fpga.prog, g_fpga.cclk,
                 g_fpga.din, g_fpga.init, g_fpga.done, states[g_fpga.state]);
    pm3_core_log("  FPGA count. %lu bytes sent, %lu bits of %lu, first bad bit %lu (model)",
                 (unsigned long)g_fpga.sent, (unsigned long)g_fpga.bits, (unsigned long)(g_expect_bytes * 8),
                 (unsigned long)g_fpga.first_bad_bit);
    pm3_core_log("  FPGA start. %lu PROGRAM_B pulses, %lu CCLK cycles after DONE, %lu loads completed (model)",
                 (unsigned long)g_fpga.pulses, (unsigned long)g_fpga.clocks, (unsigned long)g_fpga.loads);
    fpga_spi_model_status();
    if (g_board == BOARD_SI3) {
        fpga_frame_model_status();
    }
    if (g_power.violations) {
        pm3_core_log("  Model...... first violation: %s", g_power.first_violation);
    }
}
