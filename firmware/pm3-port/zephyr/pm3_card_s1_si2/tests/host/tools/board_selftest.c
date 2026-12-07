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
// The digital self-test of a PM3-Card-S1-SI2 on the bench, from one COM
// port the user names. Everything runs through the client of the tree: the
// serial backend (uart_win32.c), the protocol (comms.c) and the BigBuf
// download (GetFromDevice), as the loopback harness drives them.
//
//     pm3_board_selftest COM7 [--load]
//
// The port is the only one opened; nothing is searched for, no other device
// is touched. --load configures the FPGA again even when a self-test port
// already answers.
//
//  1. handshake: CMD_PING echoed, CMD_CAPABILITIES accepted
//  2. the board: CMD_VERSION names it, or its bring-up commands answer
//  3. the analog front end and the transmitters are off; if not, the digital
//     domain is switched off and that is read back
//  4. the digital domain on: CMD_SI2_POWER, stage READY, the enables read
//     back, CORE_PG inside 970..1030 mV
//  5. the bitstream with the self-test port: confirmed by a status read of
//     the port, or loaded with CMD_SI2_FPGA_LOAD and confirmed then
//  6. one burst of the test source, 4096 bytes, read back where BigBuf is
//     downloaded, against the test source computed here
//  7. the board while the domain is on: one answer of CMD_STATUS, the AFE
//     enable and its permit read 0
//  8. the digital domain off with CMD_SI2_POWER, the stage and the enable
//     pins read back
//
// The digital domain holds for 30 s in the firmware from the request that
// brought it up. This asks for it again when a step took most of that time,
// and says so. The reads in between do not touch the hold. The AFE rail is
// never asked for, and no command of the RF side is sent.
//
// Every end that can still talk to the board switches the digital domain
// off and reads the stage back. When the link is gone it says that the
// power-off was not confirmed.
//
// "Off" is said from what one question got as its answer, never from what an
// earlier one printed: the report of CMD_SI2_POWER for the stage and the mask
// of the enables, and the lines of one print of CMD_STATUS for the pins
// themselves and for the permit of the AFE, which no reply carries. A line
// that is missing, readings that disagree, a pin that could not be read, a
// question without an answer: none of them is an off, and the tool ends with
// 13 instead of the words of a success. The lines of a print come before its
// reply; the lines that arrive after the question was asked are the answer.
//
// Exit codes:
//   0  passed
//   1  the bytes read back are not the test source: the first mismatch is printed
//   2  arguments
//   3  Windows has no port of that name: no board, or no driver
//   4  the port exists and cannot be opened: in use by another program
//   5  the port opens and nothing answers the handshake: not a PM3, or the firmware is not running
//   6  it answers, but it is not this board's firmware
//   7  the digital domain did not come up
//   8  the bitstream was not loaded, or the self-test port does not answer
//   9  the self-test command failed
//  10  the link is gone: the power-off was not confirmed
//  11  the board answers and the digital domain is not off
//  12  the AFE permit is on and could not be switched off
//  13  the answer of CMD_STATUS is not one whole valid status: a line is
//      missing, readings conflict, a level is unknown, or there is no answer.
//      The power-off is NOT CONFIRMED

#include <ctype.h>
#include <inttypes.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

// ui.h brings the pthreads of the host, on Windows those of shim/pthread.h,
// and with them windows.h: it has to stay ahead of the system headers below
#include "ui.h"
#include "comms.h"
#include "commonutil.h"
#include "util_posix.h" // msclock, msleep
#include "pm3_cmd.h"
#include "pm3_board.h"
#include "client_stubs.h"
#include "pm3_fpga.h"
#include "pm3_power.h"
#include "pm3_si2_cmds.h"
#include "pm3_fpga_spi.h"
#include "pm3_fpga_testsrc.h"

#ifdef _WIN32
#include <windows.h>
#endif

enum {
    EXIT_PASS = 0,
    EXIT_MISMATCH = 1,
    EXIT_USAGE = 2,
    EXIT_NO_PORT = 3,
    EXIT_PORT_BUSY = 4,
    EXIT_NO_HANDSHAKE = 5,
    EXIT_NOT_BOARD = 6,
    EXIT_POWER = 7,
    EXIT_FPGA = 8,
    EXIT_TEST = 9,
    EXIT_OFF_UNCONFIRMED = 10,
    EXIT_STILL_ON = 11,
    EXIT_AFE = 12,
    EXIT_READBACK = 13,
};

#define COMMAND_MS 3000
// The hold of the digital domain, and when this asks for it again
#define RENEW_AFTER_MS ((PM3_POWER_HOLD_MS) / 3 * 2)

static pm3_device_t *g_dev;
// --load: the bitstream is loaded again even when a self-test port answers
static bool g_load;
// When the digital domain was last asked for
static uint64_t g_hold_since;

// The reasons of the firmware in words, in the order of their enums
static const char *power_error_name(int error) {
    static const char *const names[] = {
        "ok", "the core did not reach its window", "the core left its window",
        "core voltage before the request", "no reading of the core voltage", "an enable did not take its level",
    };
    return (unsigned)error < sizeof(names) / sizeof(names[0]) ? names[error] : "?";
}

static const char *fpga_error_name(int error) {
    static const char *const names[] = {
        "ok", "the firmware carries no bitstream", "not a bitstream of this FPGA",
        "the digital domain is not ready", "a pin of the port could not be driven",
        "INIT_B never went low: no FPGA answering PROGRAM_B", "DONE never went low",
        "INIT_B did not come up: the memory was not cleared", "INIT_B dropped during the download",
        "DONE did not come", "CORE_PG left its window during the download",
    };
    return (unsigned)error < sizeof(names) / sizeof(names[0]) ? names[error] : "?";
}

static const char *test_error_name(int error) {
    static const char *const names[] = {
        "ok", "the digital domain is not ready", "bad request", "no self-test port answering",
        "the clock of the FPGA is not stable", "the port refused the FILL", "a burst never ended",
        "the port flags the request as outside its buffer", "the reply does not echo the request",
        "no burst completed",
    };
    return (unsigned)error < sizeof(names) / sizeof(names[0]) ? names[error] : "?";
}

static const char *stage_name(uint8_t stage) {
    static const char *const names[] = {
        "OFF", "CORE_RAMP", "AUX_RAMP", "IO_RAMP", "READY", "IO_DISCHARGE", "AUX_DISCHARGE",
    };
    return stage < sizeof(names) / sizeof(names[0]) ? names[stage] : "?";
}

// The same stage as the firmware spells it in its status print: lower case,
// a space for the underscore
static const char *stage_text(uint8_t stage) {
    static char text[24];
    size_t i = 0;

    for (const char *at = stage_name(stage); at[i] != '\0' && i + 1 < sizeof(text); i++) {
        text[i] = at[i] == '_' ? ' ' : (char)tolower((unsigned char)at[i]);
    }
    text[i] = '\0';
    return text;
}

static void line(const char *fmt, ...) {
    va_list args;

    fputs("        ", stdout);
    va_start(args, fmt);
    vprintf(fmt, args);
    va_end(args);
    putchar('\n');
    fflush(stdout);
}

// The last line of every run: the verdict, the exit code, and what it is about
static int finish(int code, const char *fmt, ...) {
    va_list args;

    printf("pm3_board_selftest: %s, exit %d", code == EXIT_PASS ? "PASS" : "FAIL", code);
    if (fmt != NULL) {
        fputs(": ", stdout);
        va_start(args, fmt);
        vprintf(fmt, args);
        va_end(args);
    }
    putchar('\n');
    if (g_dev != NULL) {
        CloseProxmark(g_dev);
        free(g_dev);
    }
    return code;
}

// ---- The port

static bool same_text(const char *a, const char *b, size_t n) {
    for (size_t i = 0; i < n; i++) {
        if (tolower((unsigned char)a[i]) != tolower((unsigned char)b[i])) {
            return false;
        }
    }
    return true;
}

// "COM7" or "com7", with or without the \\.\ of Windows: a COM port and nothing else
static bool com_port_name(const char *given, char *out, size_t size) {
    const char *name = given;

    if (strncmp(name, "\\\\.\\", 4) == 0 || strncmp(name, "\\\\?\\", 4) == 0) {
        name += 4;
    }
    if (!same_text(name, "COM", 3)) {
        return false;
    }
    name += 3;
    size_t digits = strlen(name);
    if (digits == 0 || digits > 3) {
        return false;
    }
    for (size_t i = 0; i < digits; i++) {
        if (!isdigit((unsigned char)name[i])) {
            return false;
        }
    }
    snprintf(out, size, "COM%s", name);
    return true;
}

// Whether Windows knows the port, by its name alone: nothing is opened
static bool port_exists(const char *port, char *target, size_t size) {
#ifdef _WIN32
    target[0] = '\0';
    return QueryDosDeviceA(port, target, (DWORD)size) != 0;
#else
    (void)port;
    (void)target;
    (void)size;
    return true;
#endif
}

// ---- The commands, as the client of the tree sends them

// op 0: off, 1: on, 2: the report only (it does not touch the hold)
static bool power_request(uint8_t op, pm3_si2_power_t *state, int *status, int *reason) {
    PacketResponseNG resp;

    clearCommandBuffer();
    SendCommandNG(CMD_SI2_POWER, op < 2 ? &op : NULL, op < 2 ? 1 : 0);
    if (!WaitForResponseTimeout(CMD_SI2_POWER, &resp, COMMAND_MS)) {
        return false;
    }
    *status = resp.status;
    *reason = resp.reason;
    if (resp.length != sizeof(*state)) {
        return false;
    }
    memcpy(state, resp.data.asBytes, sizeof(*state));
    return true;
}

static bool load_request(pm3_si2_fpga_t *result, int *status, int *reason) {
    PacketResponseNG resp;

    clearCommandBuffer();
    SendCommandNG(CMD_SI2_FPGA_LOAD, NULL, 0);
    if (!WaitForResponseTimeout(CMD_SI2_FPGA_LOAD, &resp, COMMAND_MS)) {
        return false;
    }
    *status = resp.status;
    *reason = resp.reason;
    if (resp.length != sizeof(*result)) {
        return false;
    }
    memcpy(result, resp.data.asBytes, sizeof(*result));
    return true;
}

static bool test_request(const pm3_si2_fpga_test_req_t *request, pm3_si2_fpga_test_t *reply, int *status, int *reason) {
    PacketResponseNG resp;

    clearCommandBuffer();
    SendCommandNG(CMD_SI2_FPGA_TEST, (uint8_t *)request, sizeof(*request));
    if (!WaitForResponseTimeout(CMD_SI2_FPGA_TEST, &resp, COMMAND_MS)) {
        return false;
    }
    *status = resp.status;
    *reason = resp.reason;
    if (resp.length != sizeof(*reply)) {
        return false;
    }
    memcpy(reply, resp.data.asBytes, sizeof(*reply));
    return true;
}

static bool status_query(int *status) {
    PacketResponseNG resp;

    clearCommandBuffer();
    SendCommandNG(CMD_STATUS, NULL, 0);
    if (!WaitForResponseTimeout(CMD_STATUS, &resp, COMMAND_MS)) {
        return false;
    }
    *status = resp.status;
    return true;
}

static bool ping(void) {
    PacketResponseNG resp;

    clearCommandBuffer();
    SendCommandNG(CMD_PING, NULL, 0);
    return WaitForResponseTimeout(CMD_PING, &resp, 500) && resp.status == PM3_SUCCESS;
}

// ---- The digital domain

static void print_power(const char *what, const pm3_si2_power_t *state, int status, int reason) {
    line("%s: status %d, reason %d (%s), stage %s, rails 0x%02x (software), EN pins 0x%02x (read back), CORE_PG %d mV, %u ms",
         what, status, reason, power_error_name(reason), stage_name(state->stage), state->rails, state->pins, state->core_mv,
         (unsigned)state->elapsed_ms);
}

// The stage the firmware is in, without touching it
static bool power_report(pm3_si2_power_t *state) {
    int status = 0, reason = 0;

    if (!power_request(2, state, &status, &reason)) {
        line("CMD_SI2_POWER as a report: no answer");
        return false;
    }
    print_power("digital domain, reported", state, status, reason);
    return true;
}

// CMD_SI2_POWER 1: READY, the three digital enables asked for and read back,
// no AFE, CORE_PG in its window
static bool power_on(pm3_si2_power_t *state) {
    int status = 0, reason = 0;

    if (!power_request(1, state, &status, &reason)) {
        line("CMD_SI2_POWER 1: no answer");
        return false;
    }
    print_power("digital domain on", state, status, reason);
    bool ok = status == PM3_SUCCESS && reason == PM3_POWER_OK && state->stage == PM3_POWER_READY
              && state->rails == (PM3_RAIL_SYS | PM3_RAIL_AUX | PM3_RAIL_IO)
              && state->pins == (PM3_RAIL_SYS | PM3_RAIL_AUX | PM3_RAIL_IO)
              && state->core_mv >= PM3_POWER_CORE_MIN_MV && state->core_mv <= PM3_POWER_CORE_MAX_MV;
    if (ok) {
        g_hold_since = msclock();
    }
    return ok;
}

// ---- One answer of CMD_STATUS

#define READBACK_BYTES 8192
// How long the end of the print may take behind its reply
#define READBACK_WAIT_MS 200

// What one answer of CMD_STATUS says about the board. Three of its lines
// count, and only together:
//   Digital.... stage %s, rails 0x%02x (software); EN pins 0x%02x (read back); CORE_PG %d mV (sampled now), %s
//   EN pins.... SYS %d AUX %d IO %d AFE %d, read back
//   AFE........ permit %d
// The mask of the first line is what the firmware makes of the pins, and a
// pin it could not read counts as 0 there: the second line has the readings
// themselves, a negative one is unknown. The permit of the AFE is in the
// third line only, no reply carries it.
typedef struct {
    bool answered;             // the reply came
    int status;                // and says this
    bool ended;                // the last line of the print came
    bool valid;                // one whole valid answer
    char problem[512];         // why not, every reason
    char text[READBACK_BYTES]; // what came in since the question
    bool have_digital, have_pins, have_permit;
    char stage[24];
    uint8_t rails, en_mask;
    int core_mv;
    int sys, aux, io, afe;     // the enable pins as read
    int permit;
} board_readback;

// One line of the text at at, without its newline; where the next one starts
static const char *next_line(const char *at, char *out, size_t size) {
    size_t len = strcspn(at, "\n");

    if (len >= size) {
        len = size - 1;
    }
    memcpy(out, at, len);
    out[len] = '\0';
    at += len;
    return *at == '\n' ? at + 1 : at;
}

// Adds a reason to the list, separated as the reasons of a sentence
static void say(char *why, size_t size, const char *fmt, ...) {
    size_t used = strlen(why);
    va_list args;

    if (used + 2 < size) {
        if (used != 0) {
            why[used++] = ';';
            why[used++] = ' ';
        }
        va_start(args, fmt);
        vsnprintf(why + used, size - used, fmt, args);
        va_end(args);
    }
}

// Reads the three lines and says whether they are one whole valid answer
static void readback_judge(board_readback *rb) {
    char why[512] = "";
    const char *at = rb->text;
    char l[512];
    unsigned digital = 0, pins = 0, permit = 0, ends = 0, after_end = 0;

    while (*at != '\0') {
        at = next_line(at, l, sizeof(l));
        const char *p = l;
        while (*p == ' ') {
            p++;
        }
        if (strncmp(p, "Debug log level", 15) == 0) {
            ends++;
            rb->ended = true;
            continue;
        }
        int kind = strncmp(p, "Digital....", 11) == 0 ? 0 : strncmp(p, "EN pins....", 11) == 0 ? 1
                  : strncmp(p, "AFE........", 10) == 0                                                            ? 2
                                                                                                                 : -1;
        if (kind < 0) {
            continue;
        }
        if (rb->ended) {
            after_end++;
        }
        if (kind == 0) {
            digital++;
            if (!rb->have_digital
                    && sscanf(p, "Digital.... stage %23[^,], rails 0x%2hhx (software); EN pins 0x%2hhx (read back); CORE_PG %d mV",
                              rb->stage, &rb->rails, &rb->en_mask, &rb->core_mv) == 4) {
                rb->have_digital = true;
            }
        } else if (kind == 1) {
            pins++;
            if (!rb->have_pins && sscanf(p, "EN pins.... SYS %d AUX %d IO %d AFE %d", &rb->sys, &rb->aux, &rb->io, &rb->afe) == 4) {
                rb->have_pins = true;
            }
        } else {
            permit++;
            if (!rb->have_permit && sscanf(p, "AFE........ permit %d", &rb->permit) == 1) {
                rb->have_permit = true;
            }
        }
    }

    // The reply first: without one there is nothing to read in the lines.
    // Then the shape of the lines, then their readings
    if (!rb->answered) {
        if (IsCommunicationThreadDead()) {
            say(why, sizeof(why), "the link is down, CMD_STATUS has no answer");
        } else {
            say(why, sizeof(why), "CMD_STATUS has no answer in %d ms", COMMAND_MS);
        }
    } else if (rb->status != PM3_SUCCESS) {
        say(why, sizeof(why), "CMD_STATUS answers with status %d", rb->status);
    } else {
        if (digital > 1 || pins > 1 || permit > 1 || ends > 1 || after_end > 0) {
            say(why, sizeof(why), "the lines hold %u Digital, %u EN pins and %u AFE lines, %u ends of a print, %u status lines behind its end:"
                   " lines of more than one answer", digital, pins, permit, ends, after_end);
        }
        if (!rb->ended) {
            say(why, sizeof(why), "the print did not end: no Debug log level line");
        }
        if (digital == 0) {
            say(why, sizeof(why), "no Digital line");
        }
        if (pins == 0) {
            say(why, sizeof(why), "no EN pins line");
        }
        if (permit == 0) {
            say(why, sizeof(why), "no AFE line");
        }
        if (digital != 0 && !rb->have_digital) {
            say(why, sizeof(why), "the Digital line does not read: stage, rails, EN pins and CORE_PG");
        }
        if (pins != 0 && !rb->have_pins) {
            say(why, sizeof(why), "the EN pins line does not read: SYS, AUX, IO and AFE");
        }
        if (permit != 0 && !rb->have_permit) {
            say(why, sizeof(why), "the AFE line does not read: the permit");
        }
        const struct { const char *name; int value; bool have; } levels[] = {
            {"SYS", rb->sys, rb->have_pins}, {"AUX", rb->aux, rb->have_pins}, {"IO", rb->io, rb->have_pins},
            {"AFE", rb->afe, rb->have_pins}, {"the AFE permit", rb->permit, rb->have_permit},
        };
        for (size_t i = 0; i < sizeof(levels) / sizeof(levels[0]); i++) {
            if (levels[i].have && levels[i].value < 0) {
                say(why, sizeof(why), "the reading of %s failed (%d): its level is unknown", levels[i].name, levels[i].value);
            }
        }
        // The same pins twice: the mask the firmware made of them, and the readings
        unsigned mask = (unsigned)((rb->sys != 0 ? PM3_RAIL_SYS : 0) | (rb->aux != 0 ? PM3_RAIL_AUX : 0)
                                   | (rb->io != 0 ? PM3_RAIL_IO : 0) | (rb->afe != 0 ? PM3_RAIL_AFE : 0));
        if (rb->have_digital && rb->have_pins && rb->sys >= 0 && rb->aux >= 0 && rb->io >= 0 && rb->afe >= 0 && rb->en_mask != mask) {
            say(why, sizeof(why), "the firmware's mask of the enables is 0x%02x, the pins read SYS %d AUX %d IO %d AFE %d", rb->en_mask,
                rb->sys, rb->aux, rb->io, rb->afe);
        }
    }

    snprintf(rb->problem, sizeof(rb->problem), "%s", why);
    rb->valid = why[0] == '\0';
}

// CMD_STATUS, and nothing but what came in since: the reply and the lines of
// its print. What an earlier question printed is not in it.
static void status_readback(board_readback *rb) {
    uint64_t until;

    memset(rb, 0, sizeof(*rb));
    stub_log_clear();
    rb->answered = status_query(&rb->status);
    // The lines come before the reply; the end of the print may be behind it
    until = msclock() + READBACK_WAIT_MS;
    for (;;) {
        stub_log_text(rb->text, sizeof(rb->text));
        if (strstr(rb->text, "Debug log level") != NULL || msclock() >= until) {
            break;
        }
        msleep(2);
    }
    readback_judge(rb);
}

// A level for the summary: its number, or that there is none
static const char *level_text(int value, bool have, char *out, size_t size) {
    if (have) {
        snprintf(out, size, "%d", value);
    } else {
        snprintf(out, size, "not read");
    }
    return out;
}

// The lines of this answer that matter, then what was read from them
static void print_readback(const board_readback *rb) {
    static const char *const starts[] = {"Digital....", "FPGA.......", "Image......", "EN pins....", "AFE........", "CORE_PG...."};
    const char *at = rb->text;
    char l[512];

    while (*at != '\0') {
        at = next_line(at, l, sizeof(l));
        const char *p = l;
        while (*p == ' ') {
            p++;
        }
        for (size_t i = 0; i < sizeof(starts) / sizeof(starts[0]); i++) {
            if (strncmp(p, starts[i], strlen(starts[i])) == 0) {
                line("%s", p);
            }
        }
    }
    char sys[16], aux[16], io[16], afe[16], permit[16], mask[16];
    if (rb->have_digital) {
        snprintf(mask, sizeof(mask), "0x%02x", rb->en_mask);
    } else {
        snprintf(mask, sizeof(mask), "not read");
    }
    line("read back from this answer of CMD_STATUS: %s", rb->valid ? "one whole valid status" : rb->problem);
    line("stage %s, EN pins %s (the firmware's mask); SYS %s AUX %s IO %s AFE %s (the enable pins); AFE permit %s",
         rb->have_digital ? rb->stage : "not read", mask, level_text(rb->sys, rb->have_pins, sys, sizeof(sys)),
         level_text(rb->aux, rb->have_pins, aux, sizeof(aux)), level_text(rb->io, rb->have_pins, io, sizeof(io)),
         level_text(rb->afe, rb->have_pins, afe, sizeof(afe)), level_text(rb->permit, rb->have_permit, permit, sizeof(permit)));
}

// Whether a valid answer says off: every enable pin and the permit of the
// AFE read 0, and so does the firmware's mask of the enables. NULL when it
// does, otherwise why it does not
static const char *readback_off(const board_readback *rb) {
    if (rb->permit != 0) {
        return "the AFE permit reads 1";
    }
    if (rb->sys != 0 || rb->aux != 0 || rb->io != 0 || rb->afe != 0 || rb->en_mask != 0) {
        return "an enable pin reads 1";
    }
    return NULL;
}

// The digital domain holds for PM3_POWER_HOLD_MS from the last request for
// it. A step that took most of that asks for it again, by its own request.
static bool keep_the_domain_on(void) {
    uint64_t held = msclock() - g_hold_since;

    if (held < RENEW_AFTER_MS) {
        return true;
    }
    pm3_si2_power_t state;
    line("the hold of the digital domain: %" PRIu64 " ms of %d were used, the domain is asked for again", held, PM3_POWER_HOLD_MS);
    return power_on(&state);
}

// Every end comes here while the board still answers: the digital domain
// off, read back twice, as the stage the firmware reports and as the pins
static int power_off(void) {
    pm3_si2_power_t state, again;
    int status = 0, reason = 0;
    bool got = false;

    for (int attempt = 0; attempt < 3 && !got; attempt++) {
        got = power_request(0, &state, &status, &reason);
        if (!got) {
            ping(); // the time a lost reply needs before the next try
        }
    }
    if (!got) {
        line("digital domain off: NOT CONFIRMED, the board does not answer CMD_SI2_POWER 0%s",
             IsCommunicationThreadDead() ? ", the link is down" : "");
        line("the firmware ends the hold by itself if the board still runs; check the board before anything else is connected to it");
        return EXIT_OFF_UNCONFIRMED;
    }
    print_power("digital domain off", &state, status, reason);
    bool off = status == PM3_SUCCESS && state.stage == PM3_POWER_OFF && state.rails == 0 && state.pins == 0;
    // A plain report does not touch the hold: it is what a later reader sees
    if (!power_report(&again)) {
        line("digital domain off: NOT CONFIRMED, the report after the request gives no answer");
        return EXIT_OFF_UNCONFIRMED;
    }
    bool stays = again.stage == PM3_POWER_OFF && again.rails == 0 && again.pins == 0;

    // The pins themselves and the permit of the AFE, from one whole answer of
    // CMD_STATUS after the report: a line that is missing is not an off
    board_readback rb;
    status_readback(&rb);
    print_readback(&rb);
    if (!rb.valid) {
        line("digital domain off: NOT CONFIRMED, %s", rb.problem);
        return EXIT_READBACK;
    }
    if (rb.permit != 0) {
        line("digital domain off: the AFE permit reads %d after the request", rb.permit);
        return EXIT_AFE;
    }
    if (rb.sys != 0 || rb.aux != 0 || rb.io != 0 || rb.afe != 0 || rb.en_mask != 0) {
        line("digital domain off: an enable pin still reads 1 after the request");
        return EXIT_STILL_ON;
    }
    if (strcmp(rb.stage, stage_text(again.stage)) != 0) {
        line("digital domain off: the status print says stage %s, the report before it %s", rb.stage, stage_text(again.stage));
        return EXIT_STILL_ON;
    }
    if (!off || !stays) {
        line("digital domain off: every enable pin and the AFE permit read 0, but the request did not end as asked");
        return EXIT_STILL_ON;
    }
    line("digital domain off: stage %s, every enable pin and the AFE permit read 0 in one answer of CMD_STATUS", stage_name(again.stage));
    return EXIT_PASS;
}

// ---- The steps

// The payload of CMD_VERSION, read the same way as client/src/cmdhw.c
struct version_payload {
    uint32_t id;
    uint32_t section_size;
    uint32_t versionstr_len;
    char versionstr[PM3_CMD_DATA_SIZE - 12];
} PACKED;

// Whether CMD_VERSION names the board; the lines that tell what it is are printed
static bool named_board(void) {
    static const char *const starts[] = {"OS......... ", "Build...... ", "Board...... "};
    PacketResponseNG resp;

    clearCommandBuffer();
    SendCommandNG(CMD_VERSION, NULL, 0);
    if (!WaitForResponseTimeout(CMD_VERSION, &resp, COMMAND_MS) || resp.status != PM3_SUCCESS || resp.length < 12) {
        line("CMD_VERSION: no usable answer");
        return false;
    }
    const struct version_payload *version = (const struct version_payload *)resp.data.asBytes;
    // The text, then the size of the flash
    if (resp.length != 12 + version->versionstr_len + sizeof(uint32_t) || version->versionstr_len == 0
            || version->versionstr_len >= sizeof(version->versionstr)) {
        return false;
    }
    bool named = false;
    for (const char *at = version->versionstr; at < version->versionstr + version->versionstr_len;) {
        const char *end = memchr(at, '\n', (size_t)(version->versionstr + version->versionstr_len - at));
        size_t len = (size_t)((end != NULL ? end : version->versionstr + version->versionstr_len) - at);
        while (len > 0 && at[0] == ' ') {
            at++;
            len--;
        }
        static const char board_line[] = "Board...... " PM3_BOARD_NAME;
        if (len >= sizeof(board_line) - 1 && strncmp(at, board_line, sizeof(board_line) - 1) == 0) {
            named = true;
        }
        for (size_t i = 0; i < sizeof(starts) / sizeof(starts[0]); i++) {
            if (len >= strlen(starts[i]) && strncmp(at, starts[i], strlen(starts[i])) == 0) {
                line("version: %.*s", (int)len, at);
            }
        }
        at = end != NULL ? end + 1 : version->versionstr + version->versionstr_len;
    }
    return named;
}

// What the self-test port says about itself, through the firmware
static bool port_status(pm3_si2_fpga_test_t *reply, int *status, int *reason) {
    pm3_si2_fpga_test_req_t request = {.op = PM3_FPGA_TEST_STATUS};

    return test_request(&request, reply, status, reason);
}

static void print_test(const pm3_si2_fpga_test_t *reply, int status, int reason) {
    line("port: status %d, reason %d (%s), byte 0x%02x, burst %u, flags 0x%02x, %u bytes from %u in %u ms", status, reason,
         test_error_name(reason), reply->status, reply->fill_count, reply->flags, reply->length, reply->offset,
         (unsigned)reply->elapsed_ms);
}

// The bitstream with the self-test port: confirmed, or loaded and confirmed
static bool selftest_bitstream(void) {
    pm3_si2_fpga_test_t reply;
    int status = 0, reason = 0;
    bool load = g_load;

    if (!load) {
        bool answers = port_status(&reply, &status, &reason);
        if (answers) {
            print_test(&reply, status, reason);
        } else {
            line("the status read of the self-test port: no answer, or an answer of another size");
        }
        load = !answers || status != PM3_SUCCESS;
        line(load ? "no self-test port answers: the bitstream of the firmware is loaded"
                  : "a self-test port answers: the bitstream is confirmed, nothing is loaded");
    }
    if (load) {
        pm3_si2_fpga_t result;
        if (!keep_the_domain_on()) {
            return false;
        }
        if (!load_request(&result, &status, &reason)) {
            line("CMD_SI2_FPGA_LOAD: no answer");
            return false;
        }
        line("load: status %d, reason %d (%s), %u bytes in %u ms, INIT_B %u, DONE %u", status, reason, fpga_error_name(reason),
             (unsigned)result.bytes_sent, (unsigned)result.elapsed_ms, result.init, result.done);
        if (!(status == PM3_SUCCESS && reason == PM3_FPGA_OK && result.done == 1)) {
            line(status == PM3_ENOTIMPL ? "the firmware was built without a bitstream: this test needs the firmware with the self-test bitstream"
                                        : "the FPGA was not configured with the bitstream of the firmware");
            return false;
        }
        if (!port_status(&reply, &status, &reason) || status != PM3_SUCCESS) {
            line("the self-test port does not answer after the load: status %d, reason %d (%s)", status, reason, test_error_name(reason));
            return false;
        }
        print_test(&reply, status, reason);
        line("the self-test port answers after the load: the bitstream is confirmed");
    }
    if (!(reply.status & PM3_FPGA_SPI_ST_RUNNING)) {
        line("the clock of the FPGA is not stable: the port is not running");
        return false;
    }
    return true;
}

// One burst, its 4096 bytes where BigBuf is downloaded
static bool burst(uint8_t *number) {
    pm3_si2_fpga_test_req_t request = {.op = PM3_FPGA_TEST_FILL_READ, .offset = 0, .length = PM3_FPGA_SPI_BUFFER_BYTES};
    pm3_si2_fpga_test_t reply;
    int status = 0, reason = 0;

    if (!keep_the_domain_on()) {
        return false;
    }
    if (!test_request(&request, &reply, &status, &reason)) {
        line("CMD_SI2_FPGA_TEST (FILL_READ): no answer");
        return false;
    }
    print_test(&reply, status, reason);
    bool ok = status == PM3_SUCCESS && reason == PM3_FPGA_TEST_OK && reply.op == PM3_FPGA_TEST_FILL_READ && reply.flags == 0
              && reply.offset == 0 && reply.length == PM3_FPGA_SPI_BUFFER_BYTES && (reply.status & PM3_FPGA_SPI_ST_RUNNING)
              && !(reply.status & (PM3_FPGA_SPI_ST_FILLING | PM3_FPGA_SPI_ST_REFUSED));
    if (!ok) {
        line("the port did not produce a burst and put it into BigBuf");
        return false;
    }
    *number = reply.fill_count;
    line("burst %u is in BigBuf: 4096 bytes, the port is running and idle", reply.fill_count);
    return true;
}

// The bytes against the test source, computed here from the number of the burst
static int compare(uint8_t burst_number) {
    static uint8_t got[PM3_FPGA_SPI_BUFFER_BYTES], expected[PM3_FPGA_SPI_BUFFER_BYTES];
    PacketResponseNG resp;
    download_done_t done;
    uint64_t start = msclock();

    memset(got, 0xA5, sizeof(got));
    if (!GetFromDevice(BIG_BUF, got, sizeof(got), 0, NULL, 0, &resp, 10000, false) || resp.cmd != CMD_DOWNLOAD_BIGBUF
            || !resp.ng || resp.status != PM3_SUCCESS || resp.length != sizeof(done)) {
        line("the download of BigBuf did not end with its terminator");
        return EXIT_TEST;
    }
    memcpy(&done, resp.data.asBytes, sizeof(done));
    line("download: %u bytes from BigBuf in %" PRIu64 " ms, %u of BigBuf valid", (unsigned)done.bytes_sent, msclock() - start,
         (unsigned)done.extra);
    if (!(done.bytes_sent == sizeof(got) && done.extra == sizeof(got))) {
        return EXIT_TEST;
    }

    pm3_fpga_testsrc_bytes(0, burst_number, expected, sizeof(expected));
    long differ = 0, first = -1;
    for (size_t i = 0; i < sizeof(got); i++) {
        if (got[i] != expected[i]) {
            differ++;
            if (first < 0) {
                first = (long)i;
            }
        }
    }
    if (differ == 0) {
        line("every one of the 4096 bytes is the test source's, burst %u", burst_number);
        return EXIT_PASS;
    }
    line("first mismatch at buffer offset %ld (0x%lX): expected 0x%02X, read 0x%02X", first, first, expected[first], got[first]);
    line("%ld of 4096 bytes are not the test source's, burst %u", differ, burst_number);
    return EXIT_MISMATCH;
}

int main(int argc, char **argv) {
    char port[16], target[1024];
    const char *port_arg = NULL;
    pm3_si2_power_t state;
    int status = 0, reason = 0;
    int code;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--load") == 0) {
            g_load = true;
        } else if (port_arg == NULL) {
            port_arg = argv[i];
        } else {
            port_arg = NULL;
            break;
        }
    }
    if (port_arg == NULL || !com_port_name(port_arg, port, sizeof(port))) {
        fprintf(stderr, "usage: pm3_board_selftest COMn [--load]\n"
                        "  one COM port by name, the only port this tool opens; --load configures the FPGA again\n");
        return EXIT_USAGE;
    }
    stub_log_quiet(true); // the client's own lines stay out of the way, warnings included
    printf("pm3_board_selftest: %s\n", port);

    // By name only: a port that is not there is not opened
    if (!port_exists(port, target, sizeof(target))) {
#ifdef _WIN32
        line("Windows has no port of that name (error %lu); connect the board, or install its USB driver",
             (unsigned long)GetLastError());
        return finish(EXIT_NO_PORT, "no board on %s, nothing was opened", port);
#else
        return finish(EXIT_NO_PORT, "no port %s on this system", port);
#endif
    }
    line("%s is %s", port, target);

    if (!OpenProxmark(&g_dev, port, false, 20, false, 460800)) {
        line("another program has the port (a terminal, the proxmark3 client, a serial monitor), or its driver refused");
        return finish(EXIT_PORT_BUSY, "%s exists and cannot be opened", port);
    }
    if (TestProxmark(g_dev) != PM3_SUCCESS) {
        line("not a Proxmark3 on this port, or its firmware is not running");
        return finish(EXIT_NO_HANDSHAKE, "%s opened and nothing answered the handshake", port);
    }
    line("handshake: CMD_PING echoed, CMD_CAPABILITIES accepted");

    // The board, by its name or by its commands
    bool named = named_board();
    bool answers = power_report(&state);
    if (!named && !answers) {
        return finish(EXIT_NOT_BOARD, "it answers the Proxmark3 protocol, but it is not the firmware of a " PM3_BOARD_NAME);
    }
    line("the board: CMD_VERSION %s, the bring-up commands %s", named ? "names " PM3_BOARD_NAME : "does not name the board",
         answers ? "answer" : "do not answer: the firmware predates them");
    if (!answers) {
        return finish(EXIT_NOT_BOARD, "the firmware does not answer CMD_SI2_POWER");
    }

    // Nothing analog on before anything is asked for: one answer of
    // CMD_STATUS, whole, and nothing from an earlier question
    board_readback rb;
    status_readback(&rb);
    print_readback(&rb);
    if (!rb.answered) {
        return finish(EXIT_NOT_BOARD, "%s", rb.problem);
    }
    if (!rb.valid) {
        return finish(EXIT_READBACK, "at the start %s", rb.problem);
    }
    const char *on = readback_off(&rb);
    if (on != NULL) {
        line("at the start %s: the digital domain is switched off and read back", on);
        code = power_off();
        if (code != EXIT_PASS) {
            return finish(code, "the board was not quiet at the start");
        }
    }
    line("at the start: every enable pin and the AFE permit read 0 in one answer of CMD_STATUS");

    if (!power_on(&state)) {
        code = power_off();
        return finish(code == EXIT_PASS ? EXIT_POWER : code, "the digital domain did not come up as asked");
    }

    if (!selftest_bitstream()) {
        code = power_off();
        return finish(code == EXIT_PASS ? EXIT_FPGA : code, "the bitstream with the self-test port");
    }

    uint8_t burst_number = 0;
    if (!burst(&burst_number)) {
        code = power_off();
        return finish(code == EXIT_PASS ? EXIT_TEST : code, "the self-test command");
    }
    code = compare(burst_number);
    if (code != EXIT_PASS) {
        int off = power_off();
        return finish(off == EXIT_PASS ? code : off, NULL);
    }

    // The domain is on and the test is done: one more whole answer of what
    // the board reads. The analog front end, and with it the transmitters,
    // was not enabled while the test ran
    status_readback(&rb);
    print_readback(&rb);
    if (!rb.valid || rb.afe != 0 || rb.permit != 0) {
        int why = rb.valid ? EXIT_AFE : EXIT_READBACK;
        if (rb.valid) {
            line("while the digital domain is on: the AFE enable reads %d, its permit %d", rb.afe, rb.permit);
        }
        code = power_off();
        return finish(code == EXIT_PASS ? why : code, "the status of the board while the digital domain was on");
    }

    // The port after the burst: the data is there, nothing is being written
    pm3_si2_fpga_test_t after;
    if (!port_status(&after, &status, &reason) || status != PM3_SUCCESS || !(after.status & PM3_FPGA_SPI_ST_HAS_DATA)
            || (after.status & PM3_FPGA_SPI_ST_FILLING) || after.fill_count != burst_number) {
        code = power_off();
        return finish(code == EXIT_PASS ? EXIT_TEST : code, "the port after the burst (status %d, reason %d)", status, reason);
    }
    line("the port after the burst: a burst is completed, none is being written, burst %u", after.fill_count);

    code = power_off();
    if (code != EXIT_PASS) {
        // 10 and 13 say themselves that the power-off was not confirmed
        return finish(code, code == EXIT_OFF_UNCONFIRMED || code == EXIT_READBACK
                                    ? "the self-test passed, the power-off is NOT CONFIRMED"
                                    : "the self-test passed, the digital domain is not off");
    }
    return finish(EXIT_PASS, "%s, the 4096 bytes of burst %u are the test source, the digital domain is off", port, burst_number);
}
