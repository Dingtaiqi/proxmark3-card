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
// The client side of the loopback: upstream comms.c and its uart backend,
// driven the way proxmark3.c, cmdhw.c and the data commands drive them.
// Every check prints one line, the exit code is the number of failed ones.
// The port is tcp:host:port or the name of a serial port; --frame CASE runs
// the frame command of PM3-Card-SI3 alone, against the device sim.

#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "comms.h"
#include "commonutil.h"
#include "util_posix.h" // msclock, msleep
#include "crc32.h"
#include "pm3_cmd.h"
#include "client_stubs.h"
#include "loopback_fault.h"
#include "loopback_scenario.h"
#include "pm3_fpga.h"
#include "pm3_power.h"
#include "pm3_si2_cmds.h"
#include "pm3_testdata.h"
#include "pm3_fpga_spi.h"
#include "pm3_fpga_testsrc.h"

// The payload of CMD_VERSION, read the same way in client/src/cmdhw.c
struct version_payload {
    uint32_t id;
    uint32_t section_size;
    uint32_t versionstr_len;
    char versionstr[PM3_CMD_DATA_SIZE - 12];
} PACKED;

// The frames on the wire, as GCC lays them out for the client's own builds
// and for the firmware. pm3_core.c asserts the same on the device side.
_Static_assert(sizeof(PacketCommandNGPreamble) == 8, "NG command preamble is 8 bytes on the wire");
_Static_assert(sizeof(PacketResponseNGPreamble) == 10, "NG response preamble is 10 bytes on the wire");
_Static_assert(sizeof(PacketCommandOLD) == 544 && sizeof(PacketResponseOLD) == 544, "OLD frames are 544 bytes on the wire");
_Static_assert(sizeof(capabilities_t) == 18, "CMD_CAPABILITIES carries 18 bytes");
_Static_assert(sizeof(PacketResponseNGRaw) == 10 + PM3_CMD_DATA_SIZE + 2, "NG response frame");

static fault_t g_fault;
static scenario_t g_scenario = SCENARIO_OK;
// Only the scenario runs, not the protocol checks before it
static bool g_scenario_only;
static bool g_usb_drop;
// The frame port case to run, -1 for the protocol checks of the other modes
static int g_frame_case = -1;
static int g_checks, g_failures;
// The test block built by its rule, to compare a download against
static uint8_t g_expected[PM3_BIGBUF_SIZE];
// test_drop: the reply of the first self-test command of a boot is lost
static unsigned g_test_dropped;

#define CHECK(condition, ...) \
    do { \
        g_checks++; \
        if (condition) { \
            printf("  ok    " __VA_ARGS__); \
            printf("\n"); \
        } else { \
            g_failures++; \
            printf("  FAIL  " __VA_ARGS__); \
            printf("   [line %d]\n", __LINE__); \
        } \
    } while (0)

static void build_expected_block(void) {
    pm3_testdata_hdr_t *header = (pm3_testdata_hdr_t *)g_expected;
    uint32_t state = PM3_TESTDATA_SEED;

    for (size_t i = sizeof(*header); i < sizeof(g_expected); i++) {
        g_expected[i] = (uint8_t)pm3_testdata_step(&state);
    }
    header->magic = PM3_TESTDATA_MAGIC;
    header->version = PM3_TESTDATA_VERSION;
    header->header_bytes = sizeof(*header);
    header->block_bytes = sizeof(g_expected);
    header->seed = PM3_TESTDATA_SEED;
    crc32_ex(g_expected + sizeof(*header), sizeof(g_expected) - sizeof(*header), (uint8_t *)&header->payload_crc32);
}

// Whether a request of this size must come back intact. In corrupt mode the
// damage sits in the 2nd chunk, only a request reaching it can see it.
static bool expect_intact(uint32_t bytes) {
    return g_fault != FAULT_CORRUPT || bytes <= g_conn.max_cmd_data_size - sizeof(download_chunk_t);
}

static bool ping_bytes(const uint8_t *data, uint16_t len, PacketResponseNG *resp) {
    clearCommandBuffer();
    SendCommandNG(CMD_PING, (uint8_t *)data, len);
    return WaitForResponseTimeout(CMD_PING, resp, 1000);
}

// One GetFromDevice(BIG_BUF), the way every data command reads BigBuf
static bool download(uint32_t offset, uint32_t bytes, uint8_t *dest, PacketResponseNG *resp) {
    return GetFromDevice(BIG_BUF, dest, bytes, offset, NULL, 0, resp, 10000, false);
}

// The terminator of a download carries the count sent and the valid bytes of BigBuf
static bool terminator_ok(const PacketResponseNG *resp, uint32_t bytes, uint32_t valid) {
    download_done_t done;

    if (resp->cmd != CMD_DOWNLOAD_BIGBUF || !resp->ng || resp->status != PM3_SUCCESS || resp->length != sizeof(done)) {
        return false;
    }
    memcpy(&done, resp->data.asBytes, sizeof(done));
    return done.bytes_sent == bytes && done.extra == valid;
}

// Checks one request against the test block. Nothing was written into dest
// beforehand, so bytes the device left out show up as well.
static void check_download(const char *what, uint32_t offset, uint32_t bytes, uint8_t *dest) {
    PacketResponseNG resp;
    uint64_t start = msclock();

    memset(dest, 0xA5, bytes);
    bool got = download(offset, bytes, dest, &resp);
    CHECK(got && terminator_ok(&resp, bytes, PM3_BIGBUF_SIZE),
          "download %s: %u bytes from %u, terminator in %" PRIu64 " ms", what, bytes, offset, msclock() - start);

    bool intact = memcmp(dest, g_expected + offset, bytes) == 0;
    if (expect_intact(bytes)) {
        CHECK(intact, "download %s: every byte is the test block's", what);
    } else {
        CHECK(!intact, "download %s: the flipped byte is noticed", what);
    }
}

// hw reset, client/src/cmdhw.c sends it without waiting for a reply
static void reset_and_reconnect(pm3_device_t **dev, const char *port) {
    g_test_dropped = 0; // the device boots with every connection
    clearCommandBuffer();
    SendCommandNG(CMD_HARDWARE_RESET, NULL, 0);

    uint64_t start = msclock();
    while (!IsCommunicationThreadDead() && msclock() - start < 5000) {
        msleep(10);
    }
    CHECK(IsCommunicationThreadDead(), "CMD_HARDWARE_RESET: the device leaves the bus, the comm thread stops");

    CloseProxmark(*dev);
    free(*dev);
    *dev = NULL;
    CHECK(OpenProxmark(dev, port, true, 40, false, 460800), "the device comes back on the bus (--wait)");
    CHECK(TestProxmark(*dev) == PM3_SUCCESS, "handshake again after the reset");
}

// ---- The digital domain and the configuration of the FPGA, loopback_scenario.h.
// What the sim makes the hardware do is its model; these checks are about the
// answers of the firmware: the command entry, the bytes that went out, the
// rails after a failure, the clock between CORE_PG and the first configuration
// clock, and what a retry gets.

#define SIM_IMAGE_BYTES 8200u // the data section of the synthetic .bit file of the sim build, 8 + 8192

// What the device answers to a request in a scenario
struct power_expectation {
    int status, reason;
};

struct load_expectation {
    int status, reason;
    uint32_t bytes;
    uint8_t init, done;
    const char *model_state; // of the FPGA model of the sim after that load
};

// The answers of a scenario, the index is the scenario: as the request comes
// the first time, and after the rails were off and on again: the retry
struct scenario_expectation {
    struct power_expectation power, power_retry;
    int early_status, early_reason; // of a load before any request for the rails
    struct load_expectation load, load_retry;
};

#define POWER_OK {PM3_SUCCESS, PM3_POWER_OK}
#define POWER_FAIL(status, reason) {status, reason}
#define LOAD_OK {PM3_SUCCESS, PM3_FPGA_OK, SIM_IMAGE_BYTES, 1, 1, "configured"}
#define LOAD_FAIL(status, reason, bytes, init, done, state) {status, reason, bytes, init, done, state}
#define LOAD_NONE {0, 0, 0, 0, 0, ""}
#define EARLY_NO_POWER PM3_EINVARG, PM3_FPGA_NOT_POWERED

static const struct scenario_expectation s_expected[SCENARIO_COUNT] = {
    /* ok */              {POWER_OK, POWER_OK, EARLY_NO_POWER, LOAD_OK, LOAD_OK},
    /* pg_timeout */      {POWER_FAIL(PM3_ETIMEOUT, PM3_POWER_PG_TIMEOUT), POWER_FAIL(PM3_ETIMEOUT, PM3_POWER_PG_TIMEOUT), EARLY_NO_POWER, LOAD_NONE, LOAD_NONE},
    /* prebiased */       {POWER_FAIL(PM3_EIO, PM3_POWER_CORE_PREBIASED), POWER_FAIL(PM3_EIO, PM3_POWER_CORE_PREBIASED), EARLY_NO_POWER, LOAD_NONE, LOAD_NONE},
    /* adc */             {POWER_FAIL(PM3_EIO, PM3_POWER_ADC_FAULT), POWER_FAIL(PM3_EIO, PM3_POWER_ADC_FAULT), EARLY_NO_POWER, LOAD_NONE, LOAD_NONE},
    /* gpio */            {POWER_FAIL(PM3_EIO, PM3_POWER_RAIL_FAULT), POWER_FAIL(PM3_EIO, PM3_POWER_RAIL_FAULT), EARLY_NO_POWER, LOAD_NONE, LOAD_NONE},
    /* pg_lost_in_load */ {POWER_OK, POWER_OK, EARLY_NO_POWER, LOAD_FAIL(PM3_EIO, PM3_FPGA_POWER_LOST, 2048, 0, 0, "unconfigured"), LOAD_FAIL(PM3_EIO, PM3_FPGA_POWER_LOST, 2048, 0, 0, "unconfigured")},
    /* fpga_gpio */       {POWER_OK, POWER_OK, EARLY_NO_POWER, LOAD_FAIL(PM3_EIO, PM3_FPGA_GPIO_FAULT, 0, 1, 0, "unconfigured"), LOAD_FAIL(PM3_EIO, PM3_FPGA_GPIO_FAULT, 0, 1, 0, "unconfigured")},
    /* init_stuck */      {POWER_OK, POWER_OK, EARLY_NO_POWER, LOAD_FAIL(PM3_EIO, PM3_FPGA_INIT_STUCK, 0, 1, 0, "clearing"), LOAD_FAIL(PM3_EIO, PM3_FPGA_INIT_STUCK, 0, 1, 0, "clearing")},
    /* init_stuck_low */  {POWER_OK, POWER_OK, EARLY_NO_POWER, LOAD_FAIL(PM3_ETIMEOUT, PM3_FPGA_INIT_TIMEOUT, 0, 0, 0, "clearing"), LOAD_FAIL(PM3_ETIMEOUT, PM3_FPGA_INIT_TIMEOUT, 0, 0, 0, "clearing")},
    /* init_slow */       {POWER_OK, POWER_OK, EARLY_NO_POWER, LOAD_FAIL(PM3_ETIMEOUT, PM3_FPGA_INIT_TIMEOUT, 0, 0, 0, "clearing"), LOAD_FAIL(PM3_ETIMEOUT, PM3_FPGA_INIT_TIMEOUT, 0, 0, 0, "clearing")},
    /* init_drop */       {POWER_OK, POWER_OK, EARLY_NO_POWER, LOAD_FAIL(PM3_EIO, PM3_FPGA_CRC_ERROR, 3072, 0, 0, "crc failed"), LOAD_FAIL(PM3_EIO, PM3_FPGA_CRC_ERROR, 3072, 0, 0, "crc failed")},
    /* done_stuck */      {POWER_OK, POWER_OK, EARLY_NO_POWER, LOAD_FAIL(PM3_EIO, PM3_FPGA_DONE_STUCK, 0, 0, 1, "clearing"), LOAD_FAIL(PM3_EIO, PM3_FPGA_DONE_STUCK, 0, 0, 1, "clearing")},
    /* done_never */      {POWER_OK, POWER_OK, EARLY_NO_POWER, LOAD_FAIL(PM3_ETIMEOUT, PM3_FPGA_DONE_TIMEOUT, SIM_IMAGE_BYTES, 1, 0, "last bit out"), LOAD_FAIL(PM3_ETIMEOUT, PM3_FPGA_DONE_TIMEOUT, SIM_IMAGE_BYTES, 1, 0, "last bit out")},
    /* image_none */      {POWER_OK, POWER_OK, PM3_ENOTIMPL, PM3_FPGA_NO_IMAGE, LOAD_FAIL(PM3_ENOTIMPL, PM3_FPGA_NO_IMAGE, 0, 0, 0, ""), LOAD_FAIL(PM3_ENOTIMPL, PM3_FPGA_NO_IMAGE, 0, 0, 0, "")},
    /* image_cut_file */  {POWER_OK, POWER_OK, PM3_EINVARG, PM3_FPGA_BAD_IMAGE, LOAD_FAIL(PM3_EINVARG, PM3_FPGA_BAD_IMAGE, 0, 0, 0, ""), LOAD_FAIL(PM3_EINVARG, PM3_FPGA_BAD_IMAGE, 0, 0, 0, "")},
    /* image_cut_data */  {POWER_OK, POWER_OK, EARLY_NO_POWER, LOAD_FAIL(PM3_ETIMEOUT, PM3_FPGA_DONE_TIMEOUT, SIM_IMAGE_BYTES - 1000, 1, 0, "taking data"), LOAD_FAIL(PM3_ETIMEOUT, PM3_FPGA_DONE_TIMEOUT, SIM_IMAGE_BYTES - 1000, 1, 0, "taking data")},
    /* pg_early */        {POWER_OK, POWER_OK, EARLY_NO_POWER, LOAD_OK, LOAD_OK},
    /* pg_ramp_2ms */     {POWER_OK, POWER_OK, EARLY_NO_POWER, LOAD_OK, LOAD_OK},
    /* pg_late */         {POWER_OK, POWER_OK, EARLY_NO_POWER, LOAD_OK, LOAD_OK},
    /* pg_too_late */     {POWER_FAIL(PM3_ETIMEOUT, PM3_POWER_PG_TIMEOUT), POWER_FAIL(PM3_ETIMEOUT, PM3_POWER_PG_TIMEOUT), EARLY_NO_POWER, LOAD_NONE, LOAD_NONE},
    /* pg_timeout_once */ {POWER_FAIL(PM3_ETIMEOUT, PM3_POWER_PG_TIMEOUT), POWER_OK, EARLY_NO_POWER, LOAD_NONE, LOAD_OK},
    /* pg_sag_once */     {POWER_OK, POWER_OK, EARLY_NO_POWER, LOAD_FAIL(PM3_EIO, PM3_FPGA_POWER_LOST, 512, 0, 0, "unconfigured"), LOAD_OK},
    /* spi_silent */      {POWER_OK, POWER_OK, EARLY_NO_POWER, LOAD_OK, LOAD_OK},
    /* spi_not_running */ {POWER_OK, POWER_OK, EARLY_NO_POWER, LOAD_OK, LOAD_OK},
    /* spi_no_data */     {POWER_OK, POWER_OK, EARLY_NO_POWER, LOAD_OK, LOAD_OK},
    /* spi_fill_stuck */  {POWER_OK, POWER_OK, EARLY_NO_POWER, LOAD_OK, LOAD_OK},
    /* spi_header */      {POWER_OK, POWER_OK, EARLY_NO_POWER, LOAD_OK, LOAD_OK},
    /* spi_range */       {POWER_OK, POWER_OK, EARLY_NO_POWER, LOAD_OK, LOAD_OK},
    /* spi_flip */        {POWER_OK, POWER_OK, EARLY_NO_POWER, LOAD_OK, LOAD_OK},
};
_Static_assert(sizeof(s_expected) / sizeof(s_expected[0]) == SCENARIO_COUNT, "one row per scenario");

static bool power_command(uint8_t op, pm3_si2_power_t *state, int *status, int *reason) {
    PacketResponseNG resp;

    clearCommandBuffer();
    if (op < 2) {
        SendCommandNG(CMD_SI2_POWER, &op, 1);
    } else {
        SendCommandNG(CMD_SI2_POWER, NULL, 0); // only the report
    }
    if (!WaitForResponseTimeout(CMD_SI2_POWER, &resp, 3000)) {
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

static bool load_command(pm3_si2_fpga_t *result, int *status, int *reason) {
    PacketResponseNG resp;

    clearCommandBuffer();
    SendCommandNG(CMD_SI2_FPGA_LOAD, NULL, 0);
    if (!WaitForResponseTimeout(CMD_SI2_FPGA_LOAD, &resp, 3000)) {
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

static bool status_command(void) {
    PacketResponseNG resp;

    clearCommandBuffer();
    SendCommandNG(CMD_STATUS, NULL, 0);
    return WaitForResponseTimeout(CMD_STATUS, &resp, 3000) && resp.status == PM3_SUCCESS;
}

// The three views of the digital domain: what the software concluded, what it
// asked the enable pins for, and what was read back and measured
static void print_power(const char *what, const pm3_si2_power_t *state, int status, int reason) {
    printf("        power %-6s status %d, reason %d, stage %d, rails 0x%02x (software), EN pins 0x%02x (read back),"
           " CORE_PG %d mV (sampled), %u ms\n",
           what, status, reason, state->stage, state->rails, state->pins, state->core_mv, (unsigned)state->elapsed_ms);
}

static void print_load(const char *what, const pm3_si2_fpga_t *result, int status, int reason) {
    printf("        load %-6s status %d, reason %d, %u bytes sent, %u ms, INIT_B %u, DONE %u\n",
           what, status, reason, (unsigned)result->bytes_sent, (unsigned)result->elapsed_ms, result->init, result->done);
}

// The status text, then a number the model of the sim put in it: -1 when there is none
static long model_number(const char *text) {
    long number = -1;

    return status_command() && stub_log_last_number(text, &number) ? number : -1;
}

// hw status: the four enables and the permit read low
static bool everything_low(void) {
    return status_command() && stub_log_contains("EN pins.... SYS 0 AUX 0 IO 0 AFE 0") && stub_log_contains("AFE........ permit 0");
}

static void check_load(const char *what, const char *name, const struct load_expectation *e) {
    pm3_si2_fpga_t result;
    int status = 0, reason = 0;
    bool got = load_command(&result, &status, &reason);

    print_load(what, &result, status, reason);
    CHECK(got && status == e->status && reason == e->reason, "%s: load %s: status %d, reason %d", name, what, status, reason);
    CHECK(got && result.bytes_sent == e->bytes && result.init == e->init && result.done == e->done,
          "%s: load %s: %u bytes went out, INIT_B %u, DONE %u at the end", name, what, (unsigned)result.bytes_sent, result.init, result.done);
    if (e->model_state[0]) {
        char text[80];

        snprintf(text, sizeof(text), "INIT_B %u DONE %u, %s (model", e->init, e->done, e->model_state);
        stub_log_clear();
        CHECK(status_command() && stub_log_contains(text), "%s: load %s: the model of the FPGA is left %s", name, what, e->model_state);
    }
}

// The request for the rails, and what came back. The state is for the caller.
static pm3_si2_power_t check_power_on(const char *what, const char *name, const struct power_expectation *e) {
    pm3_si2_power_t state;
    int status = 0, reason = 0;
    bool got = power_command(1, &state, &status, &reason);

    print_power(what, &state, status, reason);
    CHECK(got && status == e->status && reason == e->reason, "%s: power %s: status %d, reason %d", name, what, status, reason);
    if (e->status == PM3_SUCCESS) {
        CHECK(got && state.stage == PM3_POWER_READY && state.rails == 7 && state.pins == 7
              && state.core_mv >= PM3_POWER_CORE_MIN_MV && state.core_mv <= PM3_POWER_CORE_MAX_MV,
              "%s: power %s: SYS AUX IO on and read back, CORE_PG %d mV", name, what, state.core_mv);
    } else {
        CHECK(got && state.stage == PM3_POWER_OFF && state.rails == 0 && state.pins == 0,
              "%s: power %s: off again after the failure, EN pins all low", name, what);
    }
    return state;
}

static void check_power_off(const char *what, const char *name) {
    pm3_si2_power_t state;
    int status = 0, reason = 0;
    bool got = power_command(0, &state, &status, &reason);

    print_power(what, &state, status, reason);
    CHECK(got && status == PM3_SUCCESS && state.stage == PM3_POWER_OFF && state.pins == 0,
          "%s: power %s: EN pins all low", name, what);
}

// The FPGA of the model without its rails: nothing configured, the port released
static void check_fpga_off(const char *what, const char *name) {
    stub_log_clear();
    CHECK(everything_low() && stub_log_contains("FPGA....... PROGRAM_B 1 CCLK 0 DIN 0 INIT_B 0 DONE 0, unconfigured (model)"),
          "%s: %s: enables and permit low, the FPGA holds no configuration", name, what);
}

// The clock between CORE_PG coming into the window and the first configuration
// clock. The model counts both from the request for the rails; between its
// fixed waits there is whatever the host took for the commands.
static void check_timing(const char *what, const char *name, bool clocked) {
    long good = model_number("in window at "), first = model_number("CCLK first. "), span = model_number("SYS_5V, ");

    printf("        timing %-4s CORE_PG in window at %ld ms, first CCLK at %ld ms, %ld ms later\n", what, good, first, span);
    if (clocked) {
        // AUX and IO take 5 ms each after three good readings 2 ms apart
        // What the host took for the load command is in the span as well
        CHECK(good >= 0 && first >= good + 15 && span >= 15 && span < 5000,
              "%s: %s: the first configuration clock comes %ld ms after CORE_PG was in window", name, what, span);
    } else {
        CHECK(first < 0, "%s: %s: no configuration clock without the digital domain ready", name, what);
    }
}

// ---- The digital self-test port of the FPGA, CMD_SI2_FPGA_TEST. The data
// path FPGA -> nRF -> BigBuf -> download: the reply of the command, the bytes
// against the test source, and what the model of the port saw on the bus.

// What the command answers in a scenario with the digital domain on and the
// FPGA configured: a STATUS op, then a FILL_READ of the whole buffer
// What BigBuf holds after a FILL_READ
enum test_data {
    TEST_DATA_SOURCE,    // the test source, burst by burst
    TEST_DATA_ONE_WRONG, // the test source with one byte wrong
    TEST_DATA_ZEROS,     // nothing: the port refused the request as outside
};

struct test_expectation {
    struct power_expectation port; // STATUS op: status and reason of the reply
    uint8_t port_byte;             // status byte of the port in it
    struct power_expectation fill; // FILL_READ of the whole buffer
    uint8_t fill_byte, fill_count, flags;
    bool in_bigbuf;                // the reply says the bytes are in BigBuf
    enum test_data data;
};

#define TEST_PORT(byte) {PM3_SUCCESS, PM3_FPGA_TEST_OK}, byte
#define TEST_FILL(status, reason, byte, fill, flags, in, data) {status, reason}, byte, fill, flags, in, data
// A healthy port: RUNNING before the burst, RUNNING | HAS_DATA after it
#define TEST_GOOD TEST_PORT(0x20), TEST_FILL(PM3_SUCCESS, PM3_FPGA_TEST_OK, 0x30, 1, 0, true, TEST_DATA_SOURCE)
// Nothing of the port reaches the nRF
#define TEST_DOWN {POWER_FAIL(PM3_EIO, PM3_FPGA_TEST_NO_ANSWER), 0, POWER_FAIL(PM3_EIO, PM3_FPGA_TEST_NO_ANSWER), 0, 0, 0, false, TEST_DATA_SOURCE}

static const struct test_expectation s_test_down = TEST_DOWN;
// The digital domain is not on
static const struct test_expectation s_test_off = {
    POWER_FAIL(PM3_EINVARG, PM3_FPGA_TEST_NOT_POWERED), 0,
    POWER_FAIL(PM3_EINVARG, PM3_FPGA_TEST_NOT_POWERED), 0, 0, 0, false, TEST_DATA_SOURCE,
};

// The index is the scenario, for a FPGA the load left configured: there the
// port is healthy unless the scenario is one of the SPI ones.
static const struct test_expectation s_test_expected[SCENARIO_COUNT] = {
    /* ok */              {TEST_GOOD},
    /* pg_timeout */      {TEST_GOOD},
    /* prebiased */       {TEST_GOOD},
    /* adc */             {TEST_GOOD},
    /* gpio */            {TEST_GOOD},
    /* pg_lost_in_load */ {TEST_GOOD},
    /* fpga_gpio */       {TEST_GOOD},
    /* init_stuck */      {TEST_GOOD},
    /* init_stuck_low */  {TEST_GOOD},
    /* init_slow */       {TEST_GOOD},
    /* init_drop */       {TEST_GOOD},
    /* done_stuck */      {TEST_GOOD},
    /* done_never */      {TEST_GOOD},
    /* image_none */      {TEST_GOOD},
    /* image_cut_file */  {TEST_GOOD},
    /* image_cut_data */  {TEST_GOOD},
    /* pg_early */        {TEST_GOOD},
    /* pg_ramp_2ms */     {TEST_GOOD},
    /* pg_late */         {TEST_GOOD},
    /* pg_too_late */     {TEST_GOOD},
    /* pg_timeout_once */ {TEST_GOOD},
    /* pg_sag_once */     {TEST_GOOD},
    // Nothing answers on the bus
    /* spi_silent */      TEST_DOWN,
    // The port answers, but says its clock is not stable: no burst is taken
    /* spi_not_running */ {TEST_PORT(0x00), TEST_FILL(PM3_EIO, PM3_FPGA_TEST_NOT_RUNNING, 0x00, 0, 0, false, TEST_DATA_SOURCE)},
    // A burst ends without the flag that says so: nothing of it is accepted
    /* spi_no_data */     {TEST_PORT(0x20), TEST_FILL(PM3_EIO, PM3_FPGA_TEST_HEADER, 0x20, 1, 0, false, TEST_DATA_SOURCE)},
    // The burst never ends: the firmware stops polling and says so
    /* spi_fill_stuck */  {TEST_PORT(0x20), TEST_FILL(PM3_ETIMEOUT, PM3_FPGA_TEST_TIMEOUT, 0xB0, 1, 0, false, TEST_DATA_SOURCE)},
    // Another port, or a damaged one: the reply does not match the request
    /* spi_header */      {TEST_PORT(0x20), TEST_FILL(PM3_EIO, PM3_FPGA_TEST_HEADER, 0x30, 1, 0, false, TEST_DATA_SOURCE)},
    // The port flags the request as outside: its data bytes read 0, the answer refuses them
    /* spi_range */       {TEST_PORT(0x20), TEST_FILL(PM3_EINVARG, PM3_FPGA_TEST_RANGE, 0x30, 1, 0x01, true, TEST_DATA_ZEROS)},
    // One byte of every read is wrong: the compare has to see it
    /* spi_flip */        {TEST_PORT(0x20), TEST_FILL(PM3_SUCCESS, PM3_FPGA_TEST_OK, 0x30, 1, 0, true, TEST_DATA_ONE_WRONG)},
};

// What the self-test answers after a power request and a load: with the rails
// off nothing runs, with the FPGA not configured nothing answers
static const struct test_expectation *test_after(const struct power_expectation *power, const struct load_expectation *load,
                                                 scenario_t scenario) {
    if (power->status != PM3_SUCCESS || load->reason == PM3_FPGA_POWER_LOST) {
        return &s_test_off;
    }
    return load->status == PM3_SUCCESS ? &s_test_expected[scenario] : &s_test_down;
}
_Static_assert(sizeof(s_test_expected) / sizeof(s_test_expected[0]) == SCENARIO_COUNT, "one row per scenario");

static bool test_command_raw(const pm3_si2_fpga_test_req_t *request, pm3_si2_fpga_test_t *reply, int *status, int *reason) {
    PacketResponseNG resp;

    clearCommandBuffer();
    SendCommandNG(CMD_SI2_FPGA_TEST, (uint8_t *)request, sizeof(*request));
    if (!WaitForResponseTimeout(CMD_SI2_FPGA_TEST, &resp, 3000)) {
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

// In test_drop mode the first reply of a boot is lost on the way: the client
// gives up waiting, the device is still there, and the command goes again
static bool test_command(const pm3_si2_fpga_test_req_t *request, pm3_si2_fpga_test_t *reply, int *status, int *reason) {
    if (g_fault == FAULT_TEST_DROP && g_test_dropped++ == 0) {
        PacketResponseNG resp;

        clearCommandBuffer();
        SendCommandNG(CMD_SI2_FPGA_TEST, (uint8_t *)request, sizeof(*request));
        CHECK(!WaitForResponseTimeout(CMD_SI2_FPGA_TEST, &resp, 500),
              "the reply to the self-test command is lost on the way: the client gives up after 500 ms");
        CHECK(ping_bytes(NULL, 0, &resp), "the device answers again after the lost reply");
    }
    return test_command_raw(request, reply, status, reason);
}

// The bytes the command put at the start of BigBuf, downloaded the way every
// data command reads BigBuf, against the test source.
static void check_test_download(const char *what, const char *name, uint32_t offset, uint32_t length, uint8_t burst,
                                 enum test_data data) {
    static uint8_t got[PM3_FPGA_SPI_BUFFER_BYTES], expected[PM3_FPGA_SPI_BUFFER_BYTES];
    PacketResponseNG resp;
    long differ = 0, first = -1;

    memset(got, 0xA5, length);
    pm3_fpga_testsrc_bytes(offset, burst, expected, length);
    bool ok = download(0, length, got, &resp);
    for (uint32_t i = 0; ok && i < length; i++) {
        if (got[i] != expected[i]) {
            differ++;
            if (first < 0) {
                first = i;
            }
        }
    }
    CHECK(ok && terminator_ok(&resp, length, length),
          "%s: %s: %u bytes downloaded from BigBuf, terminator says %u valid", name, what, length, length);
    if (data == TEST_DATA_ZEROS) {
        bool zeros = ok;
        for (uint32_t i = 0; ok && i < length; i++) {
            zeros = zeros && got[i] == 0;
        }
        CHECK(ok && zeros, "%s: %s: every byte is 0, the port gave nothing for a request outside the buffer", name, what);
        return;
    }
    if (data == TEST_DATA_SOURCE && expect_intact(length)) {
        CHECK(ok && differ == 0, "%s: %s: every byte is the test source's, burst %u, %u bytes from %u", name, what, burst,
              length, offset);
    } else if (data == TEST_DATA_SOURCE) {
        // The link fault corrupt damages a byte of the second chunk
        CHECK(ok && differ == 1, "%s: %s: the byte the damaged link flipped is noticed (%ld of %u differ)", name, what, differ,
              length);
    } else {
        CHECK(ok && differ == 1 && first == (long)length / 2,
              "%s: %s: the one wrong byte of the port is noticed: %ld of %u differ, the first at %ld", name, what, differ, length,
              first);
    }
}

// The valid bytes of BigBuf as the terminator of a download reports them, -1 without an answer
static long bigbuf_valid(void) {
    PacketResponseNG resp;
    download_done_t done;
    uint8_t byte = 0;

    if (!download(0, 1, &byte, &resp) || resp.cmd != CMD_DOWNLOAD_BIGBUF || !resp.ng || resp.status != PM3_SUCCESS
            || resp.length != sizeof(done)) {
        return -1;
    }
    memcpy(&done, resp.data.asBytes, sizeof(done));
    return (long)done.extra;
}

// Without the digital domain: refused before the port, and BigBuf keeps what it holds
static void check_fpga_test_off(const char *what, const char *name) {
    pm3_si2_fpga_test_req_t request = {.op = PM3_FPGA_TEST_STATUS};
    pm3_si2_fpga_test_t reply;
    int status = 0, reason = 0;
    long before = bigbuf_valid();

    bool got = test_command(&request, &reply, &status, &reason);
    CHECK(got && status == PM3_EINVARG && reason == PM3_FPGA_TEST_NOT_POWERED && reply.length == 0,
          "%s: %s: status of the port without the digital domain: status %d, reason %d", name, what, status, reason);
    request.op = PM3_FPGA_TEST_FILL_READ;
    request.length = 16;
    got = test_command(&request, &reply, &status, &reason);
    CHECK(got && status == PM3_EINVARG && reason == PM3_FPGA_TEST_NOT_POWERED && reply.length == 0,
          "%s: %s: a burst without the digital domain: status %d, reason %d, nothing in BigBuf", name, what, status, reason);
    CHECK(before >= 0 && bigbuf_valid() == before, "%s: %s: BigBuf still holds its %ld valid bytes", name, what, before);
}

// A STATUS op, then a FILL_READ of the whole buffer: what the scenario has to answer
static void check_fpga_test(const char *what, const char *name, const struct test_expectation *t) {
    pm3_si2_fpga_test_req_t request = {.op = PM3_FPGA_TEST_STATUS};
    pm3_si2_fpga_test_t reply;
    int status = 0, reason = 0;

    bool got = test_command(&request, &reply, &status, &reason);
    CHECK(got && status == t->port.status && reason == t->port.reason && reply.op == PM3_FPGA_TEST_STATUS && reply.length == 0,
          "%s: %s: status of the port: status %d, reason %d, port 0x%02x", name, what, status, reason, reply.status);
    CHECK(got && (t->port.status != PM3_SUCCESS || (reply.status == t->port_byte && reply.fill_count == 0)),
          "%s: %s: the port says 0x%02x, no burst yet", name, what, reply.status);

    request.op = PM3_FPGA_TEST_FILL_READ;
    request.length = PM3_FPGA_SPI_BUFFER_BYTES;
    got = test_command(&request, &reply, &status, &reason);
    printf("        test  %-6s status %d, reason %d, port 0x%02x, burst %u, flags 0x%02x, %u bytes, %u ms\n", what, status,
           reason, reply.status, reply.fill_count, reply.flags, reply.length, reply.elapsed_ms);
    CHECK(got && status == t->fill.status && reason == t->fill.reason,
          "%s: %s: a burst and the whole buffer: status %d, reason %d", name, what, status, reason);
    CHECK(got && reply.op == PM3_FPGA_TEST_FILL_READ && reply.offset == 0 && reply.fill_count == t->fill_count
          && reply.flags == t->flags && reply.length == (t->in_bigbuf ? PM3_FPGA_SPI_BUFFER_BYTES : 0)
          && (t->fill.status != PM3_SUCCESS || reply.status == t->fill_byte),
          "%s: %s: reply: op %u, port 0x%02x, burst %u, flags 0x%02x, %u bytes in BigBuf, %u ms", name, what, reply.op,
          reply.status, reply.fill_count, reply.flags, reply.length, reply.elapsed_ms);
    if (t->in_bigbuf) {
        check_test_download(what, name, 0, PM3_FPGA_SPI_BUFFER_BYTES, t->fill_count, t->data);
    }
}

static bool test_healthy(const struct test_expectation *t) {
    return t->fill.status == PM3_SUCCESS && t->data == TEST_DATA_SOURCE;
}

// The rails are asked for again without a check: the hold of the digital
// domain is shorter than this block takes on a slow link
static void keep_the_domain_on(void) {
    pm3_si2_power_t state;
    int status = 0, reason = 0;

    power_command(1, &state, &status, &reason);
}

// The whole path on a healthy port, after the first burst of a configuration:
// requests that never reach the port, the first and the last byte, pieces
// across the chunks of a download, the same read again, a second burst, and
// the transactions the model of the port saw. The hold of the digital domain
// is asked for again on the way: a READ is a status read and a READ on the
// bus, a FILL a status read, the FILL and the status read after it.
static void check_fpga_test_more(const char *name) {
    static const struct power_expectation on = POWER_OK;
    pm3_si2_fpga_test_req_t request = {.op = PM3_FPGA_TEST_READ, .offset = 0, .length = PM3_FPGA_SPI_BUFFER_BYTES};
    pm3_si2_fpga_test_t reply;
    PacketResponseNG resp;
    int status = 0, reason = 0;

    check_power_on("keep", name, &on);

    long nops = model_number("SPI port.... "), reads = model_number("NOP, "), fills = model_number("READ, "), others = model_number("FILL, ");

    // Malformed requests are refused before anything reaches the port
    uint8_t short_request[5] = {0};
    clearCommandBuffer();
    SendCommandNG(CMD_SI2_FPGA_TEST, short_request, sizeof(short_request));
    CHECK(WaitForResponseTimeout(CMD_SI2_FPGA_TEST, &resp, 1000) && resp.status == PM3_EINVARG && resp.reason == PM3_FPGA_TEST_BAD_ARG,
          "%s: a request of 5 bytes is refused", name);
    const pm3_si2_fpga_test_req_t bad[] = {
        {.op = 3},                                                       // no such op
        {.op = PM3_FPGA_TEST_READ, .reserved = 1},                       // the reserved byte is not 0
        {.op = PM3_FPGA_TEST_READ, .length = 0},                         // nothing to read
        {.op = PM3_FPGA_TEST_FILL_READ, .offset = PM3_FPGA_SPI_BUFFER_BYTES, .length = 1},
        {.op = PM3_FPGA_TEST_READ, .offset = PM3_FPGA_SPI_BUFFER_BYTES - 1, .length = 2},
        {.op = PM3_FPGA_TEST_READ, .offset = 1, .length = PM3_FPGA_SPI_BUFFER_BYTES},
    };
    for (size_t i = 0; i < sizeof(bad) / sizeof(bad[0]); i++) {
        bool got = test_command(&bad[i], &reply, &status, &reason);
        CHECK(got && status == PM3_EINVARG && reason == PM3_FPGA_TEST_BAD_ARG && reply.length == 0,
              "%s: request %u (op %u, %u bytes from %u) is refused before the port", name, (unsigned)i, bad[i].op,
              bad[i].length, bad[i].offset);
    }
    CHECK(model_number("SPI port.... ") == nops && model_number("NOP, ") == reads && model_number("READ, ") == fills
          && model_number("FILL, ") == others && others == 0,
          "%s: the refused requests put nothing on the bus", name);

    // First and last byte, pieces across the chunk edges of a download, an unaligned start
    const struct {
        uint32_t offset, length;
        const char *what;
    } pieces[] = {
        {0, 620, "first chunk"},
        {618, 4, "across the first chunk edge"},
        {620, 620, "second chunk"},
        {1237, 6, "across the second chunk edge"},
        {3476, 620, "last chunk"},
        {0, 1, "first byte"},
        {4095, 1, "last byte"},
        {3, 1004, "unaligned"},
        {2000, 1000, "from the middle"},
    };
    for (size_t i = 0; i < sizeof(pieces) / sizeof(pieces[0]); i++) {
        keep_the_domain_on();
        request.offset = pieces[i].offset;
        request.length = pieces[i].length;
        bool got = test_command(&request, &reply, &status, &reason);
        CHECK(got && status == PM3_SUCCESS && reason == PM3_FPGA_TEST_OK && reply.op == PM3_FPGA_TEST_READ
              && reply.status == 0x30 && reply.fill_count == 1 && reply.flags == 0 && reply.offset == pieces[i].offset
              && reply.length == pieces[i].length,
              "%s: read %s: %u bytes from %u, the first burst", name, pieces[i].what, pieces[i].length, pieces[i].offset);
        check_test_download(pieces[i].what, name, pieces[i].offset, pieces[i].length, 1, TEST_DATA_SOURCE);
    }
    CHECK(model_number("other, last read ") == 1000 && model_number("bytes from ") == 2000,
          "%s: the port was asked for the last piece as 1000 bytes from 2000", name);

    check_power_on("keep", name, &on);

    // The same request again reads the same burst, nothing was filled in between
    request.offset = 0;
    request.length = PM3_FPGA_SPI_BUFFER_BYTES;
    bool got = test_command(&request, &reply, &status, &reason);
    CHECK(got && status == PM3_SUCCESS && reply.fill_count == 1 && reply.length == PM3_FPGA_SPI_BUFFER_BYTES,
          "%s: the whole buffer read again is still the first burst", name);
    check_test_download("read again", name, 0, PM3_FPGA_SPI_BUFFER_BYTES, 1, TEST_DATA_SOURCE);

    // A second burst: another number in every word, the stale read cannot pass for it
    keep_the_domain_on();
    request.op = PM3_FPGA_TEST_FILL_READ;
    got = test_command(&request, &reply, &status, &reason);
    CHECK(got && status == PM3_SUCCESS && reason == PM3_FPGA_TEST_OK && reply.fill_count == 2 && reply.flags == 0
          && reply.length == PM3_FPGA_SPI_BUFFER_BYTES,
          "%s: a second burst: reply says burst 2, %u bytes in BigBuf, %u ms", name, reply.length, reply.elapsed_ms);
    check_test_download("second burst", name, 0, PM3_FPGA_SPI_BUFFER_BYTES, 2, TEST_DATA_SOURCE);
    bool words_differ = true;
    for (uint32_t i = 0; i < 1024; i++) {
        words_differ = words_differ && pm3_fpga_testsrc_word(i, 1) != pm3_fpga_testsrc_word(i, 2);
    }
    CHECK(words_differ, "the test source: every word of the second burst differs from the first");

    // On the bus since the burst before: a status read before every one of the
    // eleven READs, and for the second burst one more, its FILL and the read
    // after it. Every number costs a status command on a slow link.
    keep_the_domain_on();
    long nops_now = model_number("SPI port.... "), reads_now = model_number("NOP, "), fills_now = model_number("READ, ");
    long others_now = model_number("FILL, "), valid = model_number("bytes, ");

    CHECK(nops_now == nops + 12 && reads_now == reads + 11 && fills_now == fills + 1 && others_now == others,
          "%s: on the bus since the first burst: %ld NOP, %ld READ, %ld FILL", name, nops_now - nops, reads_now - reads,
          fills_now - fills);
    CHECK(valid == PM3_FPGA_SPI_BUFFER_BYTES, "%s: CMD_STATUS counts %ld valid bytes of BigBuf", name, valid);
}

// The enables while the digital domain is on: the three rails and never the analog one
static void check_powered_pins(const char *name) {
    stub_log_clear();
    CHECK(status_command() && stub_log_contains("EN pins.... SYS 1 AUX 1 IO 1 AFE 0") && stub_log_contains("AFE........ permit 0"),
          "%s: powered: SYS AUX IO high, AFE_ENABLE and AFE_PERMIT low", name);
}

static void run_scenario(pm3_device_t **dev, const char *port, scenario_t scenario) {
    const struct scenario_expectation *e = &s_expected[scenario];
    const char *name = scenario_name(scenario);
    const bool powered = e->power.status == PM3_SUCCESS;
    pm3_si2_power_t state;
    pm3_si2_fpga_t early;
    PacketResponseNG resp;
    int status = 0, reason = 0;
    bool got;
    long number;

    // After a boot nothing is on, and nothing switches on without a request
    got = power_command(2, &state, &status, &reason);
    print_power("boot", &state, status, reason);
    CHECK(got && status == PM3_SUCCESS && state.stage == PM3_POWER_OFF && state.rails == 0 && state.pins == 0,
          "%s: after boot the sequence is off, no rail asked for, EN pins all low, CORE_PG %d mV", name, state.core_mv);
    check_fpga_off("boot", name);
    number = model_number("changes, ");
    CHECK(number == 0, "%s: the model saw no rule broken (%ld violations)", name, number);

    got = load_command(&early, &status, &reason);
    print_load("early", &early, status, reason);
    CHECK(got && status == e->early_status && reason == e->early_reason && early.bytes_sent == 0,
          "%s: load before any power request: status %d, reason %d, %u bytes", name, status, reason, (unsigned)early.bytes_sent);
    // The self-test port of the FPGA needs the digital domain first
    check_fpga_test_off("boot", name);
    uint8_t seven = 7;
    clearCommandBuffer();
    SendCommandNG(CMD_SI2_POWER, &seven, 1);
    CHECK(WaitForResponseTimeout(CMD_SI2_POWER, &resp, 1000) && resp.status == PM3_EINVARG && resp.length == 0,
          "%s: power request 7 is refused", name);

    state = check_power_on("on", name, &e->power);
    // The load comes first, right behind the rails: the clock between CORE_PG
    // and the first configuration clock is measured with little else in between.
    // A load that loses the core takes the rails down: the pins are looked at first there.
    const bool sags = e->load.reason == PM3_FPGA_POWER_LOST;
    if (powered && sags) {
        check_powered_pins(name);
    }
    if (powered) {
        if (scenario == SCENARIO_PG_LATE) {
            // CORE_PG arrived at 33.9 ms: three readings, then AUX and IO
            CHECK(state.elapsed_ms >= 48 && state.elapsed_ms < 200, "%s: ready %u ms after the request", name, (unsigned)state.elapsed_ms);
        }
        check_load("first", name, &e->load);
    }
    check_timing("first", name, e->load.bytes > 0);

    // The self-test port of the configured FPGA, or what is left of it
    const struct test_expectation *test = test_after(&e->power, &e->load, scenario);
    check_fpga_test("first", name, test);
    if (test_healthy(test)) {
        check_fpga_test_more(name);
    }

    if (powered && scenario == SCENARIO_OK) {
        // A second request while the rails are on moves nothing. Later the
        // rails go off by themselves, that changes them.
        long writes = model_number("Rails...... "), changes = model_number("writes, ");

        check_power_on("again", name, &e->power);
        CHECK(model_number("Rails...... ") == writes && model_number("writes, ") == changes && writes == 3 && changes == 3,
              "%s: a second power request leaves the rails alone (%ld writes, %ld changes)", name, writes, changes);
    }
    if (powered && !sags) {
        check_powered_pins(name);
    }
    number = model_number("changes, ");
    CHECK(number == 0, "%s: the model saw no rule broken after the request (%ld violations)", name, number);

    if (powered && scenario == SCENARIO_OK) {
        number = model_number("PROGRAM_B pulses, ");
        CHECK(number == PM3_FPGA_STARTUP_CLOCKS, "%s: %ld CCLK cycles after DONE", name, number);

        // Left alone, the rails go off by themselves
        uint64_t start = msclock();
        do {
            msleep(50);
            got = power_command(2, &state, &status, &reason);
        } while (got && state.stage != PM3_POWER_OFF && msclock() - start < 15000);
        print_power("idle", &state, status, reason);
        CHECK(got && status == PM3_SUCCESS && state.stage == PM3_POWER_OFF && state.pins == 0 && msclock() - start < 12000,
              "%s: the rails go off by themselves, %" PRIu64 " ms into waiting", name, msclock() - start);
        check_fpga_off("idle", name);
    }

    // Off, and the same requests again: what a retry gets
    check_power_off("off", name);
    check_fpga_off("off", name);
    check_fpga_test_off("off", name);
    if (test->in_bigbuf) {
        CHECK(bigbuf_valid() == PM3_FPGA_SPI_BUFFER_BYTES,
              "%s: off: the %u bytes of the last read are still in BigBuf after the rails went", name, PM3_FPGA_SPI_BUFFER_BYTES);
    }
    check_power_on("retry", name, &e->power_retry);
    if (e->power_retry.status == PM3_SUCCESS) {
        check_load("retry", name, &e->load_retry);
        // The FPGA was configured again: the burst count starts over
        const struct test_expectation *again = test_after(&e->power_retry, &e->load_retry, scenario);
        check_fpga_test("retry", name, again);
        if (test_healthy(again)) {
            check_fpga_test_more(name);
        }
    }
    check_timing("retry", name, e->load_retry.bytes > 0);
    check_power_off("off", name);

    // A reset of the MCU: every pin back to where it starts, then it works again
    reset_and_reconnect(dev, port);
    if (*dev != NULL) {
        got = power_command(2, &state, &status, &reason);
        print_power("reset", &state, status, reason);
        CHECK(got && status == PM3_SUCCESS && state.stage == PM3_POWER_OFF && state.pins == 0,
              "%s: after the reset every enable is low and nothing is asked for", name);
        check_fpga_off("reset", name);
        check_fpga_test_off("reset", name);
        CHECK(bigbuf_valid() == PM3_BIGBUF_SIZE, "%s: reset: BigBuf holds the test block again", name);
        check_power_on("reset", name, &e->power);
        if (powered) {
            check_load("reset", name, &e->load);
            check_fpga_test("reset", name, test);
            if (test_healthy(test)) {
                check_fpga_test_more(name);
            }
        }
        check_power_off("reset", name);
    }
}

// The host goes away while the FPGA is configured. The device runs on, VBUS
// stays; the next connection finds the boot as it was.
static void run_usb_drop(pm3_device_t **dev, const char *port) {
    PacketResponseNG resp;

    check_power_on("on", "usb_drop", &s_expected[SCENARIO_OK].power);
    clearCommandBuffer();
    SendCommandNG(CMD_SI2_FPGA_LOAD, NULL, 0);
    CHECK(!WaitForResponseTimeout(CMD_SI2_FPGA_LOAD, &resp, 2000), "usb_drop: no reply to the configuration, the link went with the host");

    uint64_t start = msclock();
    while (!IsCommunicationThreadDead() && msclock() - start < 5000) {
        msleep(10);
    }
    CHECK(IsCommunicationThreadDead(), "usb_drop: the comm thread stops with the link");
    CloseProxmark(*dev);
    free(*dev);
    *dev = NULL;

    CHECK(OpenProxmark(dev, port, true, 40, false, 460800), "usb_drop: the device is back (--wait)");
    CHECK(TestProxmark(*dev) == PM3_SUCCESS, "usb_drop: handshake again");
    // The configuration ran to its end while nobody was listening
    long loads = model_number("cycles after DONE, ");
    CHECK(loads == 1, "usb_drop: the FPGA was configured while the host was away (%ld loads)", loads);

    // The port of that configuration, if the digital domain is still on: the
    // status op tells which, and a burst comes back without a rails cycle
    pm3_si2_fpga_test_req_t request = {.op = PM3_FPGA_TEST_STATUS};
    pm3_si2_fpga_test_t reply;
    int status = 0, reason = 0;
    bool got = test_command(&request, &reply, &status, &reason);
    bool running = got && status == PM3_SUCCESS && reason == PM3_FPGA_TEST_OK;

    CHECK(got && (running ? (reply.status & PM3_FPGA_SPI_ST_RUNNING) != 0
                          : status == PM3_EINVARG && reason == PM3_FPGA_TEST_NOT_POWERED),
          "usb_drop: the self-test port after the drop: status %d, reason %d, port 0x%02x", status, reason, reply.status);
    if (running) {
        check_fpga_test("kept", "usb_drop", &s_test_expected[SCENARIO_OK]);
        check_fpga_test_more("usb_drop");
    }

    // What the retry gets: the same as without the drop
    check_power_off("off", "usb_drop");
    check_fpga_off("off", "usb_drop");
    check_power_on("retry", "usb_drop", &s_expected[SCENARIO_OK].power);
    check_load("retry", "usb_drop", &s_expected[SCENARIO_OK].load_retry);
    check_fpga_test("retry", "usb_drop", &s_test_expected[SCENARIO_OK]);
    check_fpga_test_more("usb_drop");
    loads = model_number("cycles after DONE, ");
    CHECK(loads == 2, "usb_drop: the retry configured the FPGA a second time (%ld loads)", loads);
    check_power_off("off", "usb_drop");
}

// "COM7" or "com7", with or without the \\.\ of Windows, or a device of a
// Unix: a serial port by its name, as the client takes it on its command line
static bool serial_port_name(const char *text) {
    if (strncmp(text, "\\\\.\\", 4) == 0) {
        text += 4;
    }
    bool com = (text[0] == 'C' || text[0] == 'c') && (text[1] == 'O' || text[1] == 'o') && (text[2] == 'M' || text[2] == 'm');

    return com || strncmp(text, "/dev/", 5) == 0;
}

// ---- The frame port of PM3-Card-SI3, CMD_SI3_FRAME. Behind the firmware is
// the frame port of the sim (sim/fpga_frame_model.c): it answers in the order
// of the requests, from its state. The host builds the digital input of the
// bench once more by its own rule, and holds every byte of a frame against it:
// 16384 bytes, four chunks of 4096 on the bus. What must never arrive is
// pieces of two frames: not after a cancel, not when a request goes again,
// not when a capture is asked for in the middle of a read, not after the link
// went. And a frame read before is not handed out for a request that left no
// whole frame: the download goes by the size of BigBuf, so a cancel or a
// capture that never completed has to leave nothing of it in the buffer. What
// is kept on purpose is a frame across the digital domain going off: it stays
// in BigBuf, with its count of valid bytes, until the host says CMD_BUFF_CLEAR.

enum {
    FRAME_WHOLE,       // a frame from the first byte to the last, read again, one after the other
    FRAME_NO_STIMULUS, // START_TEST stays low: nothing is sampled, no frame is whole
    FRAME_FLIP,        // one byte of the bus comes back wrong (--frame-flip 4096 of the sim)
    FRAME_SWAP,        // another frame is in the store before the last chunks (--frame-swap 2 of the sim)
    FRAME_LOST,        // the link goes before the third chunk (--drop-link 0x0193:5 of the sim)
    FRAME_STIMULUS_LOST, // START_TEST goes low after a whole frame was read (--stimulus-off 0x0193:4 of the sim)
    FRAME_FPGA_OFF,     // the digital domain goes off after a whole frame was read: the frame stays until the host clears it
    FRAME_SI2,         // the board of SI2 behind the same firmware: no frame port on its bus
    FRAME_CASE_COUNT
};

static const char *const s_frame_names[FRAME_CASE_COUNT] = {"whole", "no_stimulus", "flip", "swap", "lost", "stimulus_lost", "fpga_off",
                                                            "si2_board"};

static int frame_case_from_name(const char *name) {
    for (int i = 0; i < FRAME_CASE_COUNT; i++) {
        if (strcmp(name, s_frame_names[i]) == 0) {
            return i;
        }
    }
    return -1;
}

// The digital input of the bench: the low byte of xorshift32 (13, 17, 5) from
// its seed, a sample every 25 ns at 40 MS/s. Built here a second time, apart
// from the sim: four million samples
#define FRAME_STREAM_SEED 0x94A7DA31u
#define FRAME_STREAM_BYTES (16384u * 256u)
// 16384 samples at 40 MS/s: 409.6 us, the time a frame takes to be sampled
#define FRAME_SAMPLE_US 410u
static uint8_t g_frame_stream[FRAME_STREAM_BYTES];

static void build_frame_stream(void) {
    uint32_t x = FRAME_STREAM_SEED;

    for (uint32_t i = 0; i < FRAME_STREAM_BYTES; i++) {
        x ^= x << 13;
        x ^= x >> 17;
        x ^= x << 5;
        g_frame_stream[i] = (uint8_t)x;
    }
}

// Where a frame begins on the stream: its first eight bytes are in it once,
// or nothing can be said
static long frame_anchor(const uint8_t *head) {
    long found = -1;

    for (uint32_t i = 0; i + PM3_FPGA_FRAME_BYTES <= FRAME_STREAM_BYTES; i++) {
        if (memcmp(g_frame_stream + i, head, 8) == 0) {
            if (found >= 0) {
                return -1;
            }
            found = i;
        }
    }
    return found;
}

// A frame is read from its offset 0 into BigBuf: its first eight bytes say
// where it begins on the stream, -1 when it is not the input
static long bigbuf_frame_anchor(void) {
    uint8_t head[8];
    PacketResponseNG resp;

    return download(0, sizeof(head), head, &resp) ? frame_anchor(head) : -1;
}

// BigBuf[0..length) against the stream from base: how many bytes differ, the
// first of them in *first
static long frame_differences(uint32_t length, long base, long *first) {
    static uint8_t got[PM3_FPGA_FRAME_BYTES];
    PacketResponseNG resp;

    *first = -1;
    memset(got, 0xA5, length);
    bool ok = download(0, length, got, &resp) && terminator_ok(&resp, length, length);
    long differ = ok ? 0 : (long)length;

    for (uint32_t i = 0; ok && i < length; i++) {
        if (got[i] != g_frame_stream[base + i]) {
            if (*first < 0) {
                *first = (long)i;
            }
            differ++;
        }
    }
    return differ;
}

// The frame area of BigBuf downloaded whole, PM3_FPGA_FRAME_BYTES from 0, the
// way a caller asks for it after a frame command. valid is what the terminator
// says is valid. The download is by the size of BigBuf, not by that count
static uint8_t g_frame_area[PM3_FPGA_FRAME_BYTES];

static bool frame_area(uint32_t *valid) {
    PacketResponseNG resp;
    download_done_t done;

    memset(g_frame_area, 0xA5, sizeof(g_frame_area));
    if (!download(0, PM3_FPGA_FRAME_BYTES, g_frame_area, &resp) || resp.cmd != CMD_DOWNLOAD_BIGBUF || !resp.ng
            || resp.status != PM3_SUCCESS || resp.length != sizeof(done)) {
        return false;
    }
    memcpy(&done, resp.data.asBytes, sizeof(done));
    *valid = done.extra;
    return true;
}

// After a request of the frame port that left no whole frame, a cancel or a
// capture that never completed: the download hands out nothing of a frame
// read before. Every byte of the frame area is 0, and none is valid
static void check_frame_area_gone(const char *name, const char *what) {
    uint32_t valid = 0;
    long first = -1, left = 0;

    bool ok = frame_area(&valid);
    for (uint32_t i = 0; ok && i < PM3_FPGA_FRAME_BYTES; i++) {
        if (g_frame_area[i] != 0) {
            if (first < 0) {
                first = (long)i;
            }
            left++;
        }
    }
    CHECK(ok && left == 0 && valid == 0,
          "%s: %s: a download of the %u bytes of the frame area: %ld of them are not 0, the first at %ld, the terminator says %lu valid",
          name, what, PM3_FPGA_FRAME_BYTES, left, first, (unsigned long)valid);
}

// After a read shorter than a frame, of keep bytes from 0: those are the
// stream's, nothing but zeros is after them, and the terminator says keep
static void check_frame_rest_gone(const char *name, const char *what, uint32_t keep, long base) {
    uint32_t valid = 0;
    long first = -1, wrong = 0;

    bool ok = frame_area(&valid);
    for (uint32_t i = 0; ok && i < PM3_FPGA_FRAME_BYTES; i++) {
        if (g_frame_area[i] != (i < keep ? g_frame_stream[base + i] : 0)) {
            if (first < 0) {
                first = (long)i;
            }
            wrong++;
        }
    }
    CHECK(ok && wrong == 0 && valid == keep,
          "%s: %s: %u bytes of the frame and zeros up to %u: %ld bytes are not, the first at %ld, the terminator says %lu valid",
          name, what, keep, PM3_FPGA_FRAME_BYTES, wrong, first, (unsigned long)valid);
}

// Whether BigBuf[0..length) is all zero
static bool bigbuf_zeros(uint32_t length) {
    static uint8_t got[PM3_FPGA_FRAME_BYTES];
    PacketResponseNG resp;

    memset(got, 0xA5, length);
    if (!download(0, length, got, &resp)) {
        return false;
    }
    for (uint32_t i = 0; i < length; i++) {
        if (got[i] != 0) {
            return false;
        }
    }
    return true;
}

static bool frame_command(const pm3_frame_req_t *request, pm3_frame_t *reply, int *status, int *reason) {
    PacketResponseNG resp;

    clearCommandBuffer();
    SendCommandNG(CMD_SI3_FRAME, (uint8_t *)request, sizeof(*request));
    if (!WaitForResponseTimeout(CMD_SI3_FRAME, &resp, 5000)) {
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

// What the model of the frame port saw on the bus, the counts of the status text
struct frame_bus {
    long nops, reads, captures, cancels, others, flips, swaps;
};

static struct frame_bus frame_bus_counts(void) {
    struct frame_bus bus = {.nops = -1, .reads = -1, .captures = -1, .cancels = -1, .others = -1, .flips = -1, .swaps = -1};
    char line[256];

    if (status_command() && stub_log_line("FRAME port.. ", line, sizeof(line))) {
        sscanf(line, "FRAME port.. %ld NOP, %ld READ, %ld CAPTURE, %ld CANCEL, %ld other, frame %*ld, START_TEST %*ld,"
               " %*ld samples delivered, %ld flips, %ld swaps",
               &bus.nops, &bus.reads, &bus.captures, &bus.cancels, &bus.others, &bus.flips, &bus.swaps);
    }
    return bus;
}

static void print_frame_bus(const struct frame_bus *bus) {
    printf("        bus    %ld NOP, %ld READ, %ld CAPTURE, %ld CANCEL, %ld other, %ld flips, %ld swaps (model)\n",
           bus->nops, bus->reads, bus->captures, bus->cancels, bus->others, bus->flips, bus->swaps);
}

// What the model has seen by the end of a case, the index is the case: the
// reads, captures, cancels, flipped bytes and replaced frames of the requests
// below, counted by the port itself
static const struct frame_bus s_frame_seen[FRAME_CASE_COUNT] = {
    /* whole */        {0, 19, 4, 2, 0, 0, 0},
    /* no_stimulus */  {0, 2, 1, 1, 0, 0, 0},
    /* flip */         {0, 7, 3, 0, 0, 2, 0},
    /* swap */         {0, 6, 3, 0, 0, 0, 2},
    /* lost */         {0, 6, 2, 0, 0, 0, 0},
    /* stimulus_lost */ {0, 5, 3, 0, 0, 0, 0},
    // The rails went off after the read: the count of the port started over, and
    // nothing reached the port after that
    /* fpga_off */     {0, 0, 0, 0, 0, 0, 0},
    /* si2_board */    {-1, -1, -1, -1, -1, -1, -1}, // no frame port on the bus, nothing to count
};
// The lost case after the FPGA was configured again on the way: the count of
// the port started over, the capture and the read of the whole frame are left,
// and the status read that found no port behind an FPGA without configuration
static const struct frame_bus s_frame_seen_configured_again = {0, 4, 1, 0, 1, 0, 0};

// One read of the frame. Against the stream from anchor + offset when the
// anchor is known (-1: nothing to hold it against)
struct frame_read {
    bool got;
    int status, reason;
    pm3_frame_t reply;
    long differ, first; // bytes of BigBuf that are not the stream's, -1 when not compared
};

#define READ_OK(piece) ((piece).got && (piece).status == PM3_SUCCESS && (piece).reason == PM3_FRAME_OK)

static struct frame_read read_piece(uint32_t offset, uint32_t length, long anchor) {
    struct frame_read piece = {.differ = -1, .first = -1};
    pm3_frame_req_t request = {.op = PM3_FRAME_READ, .offset = (uint16_t)offset, .length = (uint16_t)length};

    piece.got = frame_command(&request, &piece.reply, &piece.status, &piece.reason);
    if (READ_OK(piece) && anchor >= 0) {
        piece.differ = frame_differences(length, anchor + offset, &piece.first);
    }
    return piece;
}

#define FRAME_WHOLE_READ(status_, reason_, bytes_, what_) \
    "%s: " what_ ": status %d, reason %d, %u bytes in BigBuf, port 0x%02x, frame %u", name, status_, reason_, \
    (unsigned)(bytes_), reply.status, reply.frame_count

static void run_frame(pm3_device_t **dev, const char *port, int frame_case) {
    const char *name = s_frame_names[frame_case];
    const struct power_expectation on = POWER_OK;
    const struct load_expectation load = LOAD_OK;
    pm3_frame_req_t request;
    pm3_frame_t reply;
    pm3_si2_fpga_test_req_t test = {.op = PM3_FPGA_TEST_STATUS};
    pm3_si2_fpga_test_t test_reply;
    struct frame_read piece;
    struct frame_bus before, after;
    PacketResponseNG resp;
    int status = 0, reason = 0;
    bool got;
    // The lost case: the FPGA was configured again before the last frame
    bool configured_again = false;
    long anchor, differ, first;

    build_frame_stream();
    check_power_on("on", name, &on);
    check_load("load", name, &load);

    if (frame_case == FRAME_SI2) {
        // The self-test port of SI2 is on the bus. The status op of the frame
        // command names it as what it is: the host learns the board from it.
        // Every other op is refused, nothing reaches that port as a frame
        // command, and BigBuf keeps what it holds
        request = (pm3_frame_req_t){.op = PM3_FRAME_STATUS};
        got = frame_command(&request, &reply, &status, &reason);
        CHECK(got && status == PM3_SUCCESS && reason == PM3_FRAME_OK && reply.length == 0
              && reply.version == PM3_FPGA_SPI_VERSION && reply.capacity == PM3_FPGA_SPI_BUFFER_BYTES
              && reply.status == PM3_FPGA_SPI_ST_RUNNING && reply.frame_count == 0,
              "%s: the status op finds the self-test port of SI2, no frame port: version %u, %u bytes, port 0x%02x",
              name, reply.version, reply.capacity, reply.status);
        const pm3_frame_req_t asked[] = {
            {.op = PM3_FRAME_CAPTURE_READ, .offset = 0, .length = PM3_FPGA_FRAME_BYTES},
            {.op = PM3_FRAME_CAPTURE},
            {.op = PM3_FRAME_CANCEL},
            {.op = PM3_FRAME_READ, .offset = 0, .length = 8},
        };
        for (size_t i = 0; i < sizeof(asked) / sizeof(asked[0]); i++) {
            got = frame_command(&asked[i], &reply, &status, &reason);
            CHECK(got && status == PM3_EIO && reason == PM3_FRAME_VERSION && reply.length == 0
                  && reply.version == PM3_FPGA_SPI_VERSION,
                  "%s: request %u (op %u) finds no frame port: status %d, reason %d, nothing read", name, (unsigned)i, asked[i].op,
                  status, reason);
        }
        CHECK(bigbuf_valid() == PM3_BIGBUF_SIZE, "%s: BigBuf still holds its %u valid bytes: the frame command left it alone", name,
              PM3_BIGBUF_SIZE);
        // The command of that board answers as it always did
        got = test_command(&test, &test_reply, &status, &reason);
        CHECK(got && status == PM3_SUCCESS && reason == PM3_FPGA_TEST_OK && test_reply.status == PM3_FPGA_SPI_ST_RUNNING
              && test_reply.fill_count == 0,
              "%s: the self-test command of SI2 answers on its port: port 0x%02x, burst %u", name, test_reply.status,
              test_reply.fill_count);
        check_power_off("off", name);
        return;
    }

    // What is on the bus: the frame port, version 2, 16384 bytes
    request = (pm3_frame_req_t){.op = PM3_FRAME_STATUS};
    got = frame_command(&request, &reply, &status, &reason);
    CHECK(got && status == PM3_SUCCESS && reason == PM3_FRAME_OK && reply.op == PM3_FRAME_STATUS
          && reply.version == PM3_FPGA_FRAME_VERSION && reply.capacity == PM3_FPGA_FRAME_BYTES
          && reply.chunk == PM3_FPGA_SPI_CHUNK_BYTES && reply.sample_msps == PM3_FRAME_SAMPLE_MSPS
          && reply.length == 0 && reply.status == PM3_FPGA_SPI_ST_RUNNING && reply.frame_count == 0,
          "%s: the bus carries the frame port: version %u, %u bytes, chunks of %u, %u MS/s, port 0x%02x, frame %u", name,
          reply.version, reply.capacity, reply.chunk, reply.sample_msps, reply.status, reply.frame_count);
    // The self-test command of SI2 on the same lines: no self-test port there
    got = test_command(&test, &test_reply, &status, &reason);
    CHECK(got && status == PM3_EIO && reason == PM3_FPGA_TEST_NO_ANSWER,
          "%s: the self-test command of SI2 finds no self-test port: status %d, reason %d", name, status, reason);

    // Requests refused before anything reaches the port. The lost and the
    // stimulus_lost cases go without them: their sims count the commands of
    // the port up to the one the link goes on or START_TEST goes down, and
    // these would be seven more before it
    if (frame_case != FRAME_LOST && frame_case != FRAME_STIMULUS_LOST) {
        uint8_t short_request[5] = {PM3_FRAME_READ, 0, 0, 0, 8};
        pm3_frame_req_t bad[] = {
            {.op = 5},
            {.op = PM3_FRAME_STATUS, .reserved = 1},
            {.op = PM3_FRAME_READ, .offset = 0, .length = 0},
            {.op = PM3_FRAME_READ, .offset = PM3_FPGA_FRAME_BYTES, .length = 1},
            {.op = PM3_FRAME_READ, .offset = 0, .length = PM3_FPGA_FRAME_BYTES + 1},
            {.op = PM3_FRAME_READ, .offset = PM3_FPGA_FRAME_BYTES - 1, .length = 2},
        };
        long valid_before = bigbuf_valid();
        before = frame_bus_counts();
        for (size_t i = 0; i < sizeof(bad) / sizeof(bad[0]); i++) {
            got = frame_command(&bad[i], &reply, &status, &reason);
            CHECK(got && status == PM3_EINVARG && reason == PM3_FRAME_BAD_ARG && reply.length == 0,
                  "%s: request %u is refused: op %u, reserved %u, %u bytes from %u: status %d, reason %d", name, (unsigned)i,
                  bad[i].op, bad[i].reserved, bad[i].length, bad[i].offset, status, reason);
        }
        clearCommandBuffer();
        SendCommandNG(CMD_SI3_FRAME, short_request, sizeof(short_request));
        got = WaitForResponseTimeout(CMD_SI3_FRAME, &resp, 1000) && resp.length == sizeof(reply);
        if (got) {
            memcpy(&reply, resp.data.asBytes, sizeof(reply));
        }
        CHECK(got && resp.status == PM3_EINVARG && resp.reason == PM3_FRAME_BAD_ARG && reply.length == 0,
              "%s: a request of five bytes is refused: status %d, reason %d, nothing in BigBuf", name, resp.status, resp.reason);
        after = frame_bus_counts();
        CHECK(before.reads >= 0 && after.nops == before.nops && after.reads == before.reads && after.captures == before.captures
              && after.cancels == before.cancels && after.others == before.others && bigbuf_valid() == valid_before,
              "%s: none of the seven reached the port: %ld NOP, %ld READ, %ld CAPTURE, %ld CANCEL before and after, BigBuf still %ld valid",
              name, after.nops, after.reads, after.captures, after.cancels, valid_before);
    }

    if (frame_case == FRAME_NO_STIMULUS) {
        // START_TEST is the pin the firmware knows as AFE_PERMIT and holds low.
        // Nothing runs for the CAPTURE, the wait ends by itself, and no byte
        // of the port goes for a frame
        request = (pm3_frame_req_t){.op = PM3_FRAME_CAPTURE};
        got = frame_command(&request, &reply, &status, &reason);
        CHECK(got && status == PM3_ETIMEOUT && reason == PM3_FRAME_TIMEOUT && reply.length == 0 && reply.frame_count == 0,
              "%s: a capture without START_TEST: status %d, reason %d, port 0x%02x, no frame", name, status, reason, reply.status);
        piece = read_piece(0, 8, -1);
        CHECK(!READ_OK(piece) && piece.got && piece.status == PM3_EIO && piece.reason == PM3_FRAME_NO_FRAME
              && piece.reply.length == 0 && bigbuf_valid() == 0,
              "%s: a read after that: status %d, reason %d, nothing in BigBuf", name, piece.status, piece.reason);
        // The reply of a CANCEL carries the status from before it: what the
        // port is afterwards is read after it
        request = (pm3_frame_req_t){.op = PM3_FRAME_CANCEL};
        got = frame_command(&request, &reply, &status, &reason);
        CHECK(got && status == PM3_SUCCESS && reason == PM3_FRAME_OK && reply.length == 0 && reply.frame_count == 0,
              "%s: the cancel is taken: status %d, reason %d", name, status, reason);
        request = (pm3_frame_req_t){.op = PM3_FRAME_STATUS};
        got = frame_command(&request, &reply, &status, &reason);
        CHECK(got && status == PM3_SUCCESS && reply.status == PM3_FPGA_SPI_ST_RUNNING && reply.frame_count == 0,
              "%s: the port after the cancel: 0x%02x, running, no frame", name, reply.status);
        piece = read_piece(0, 8, -1);
        CHECK(piece.got && piece.status == PM3_EIO && piece.reason == PM3_FRAME_NO_FRAME && piece.reply.length == 0,
              "%s: a read after the cancel: status %d, reason %d, still no frame", name, piece.status, piece.reason);
    } else {
        // One capture. Sampling and readout are counted apart: the frame is
        // whole 410 µs after the request, what the read takes is on the bus
        request = (pm3_frame_req_t){.op = PM3_FRAME_CAPTURE};
        got = frame_command(&request, &reply, &status, &reason);
        CHECK(got && status == PM3_SUCCESS && reason == PM3_FRAME_OK && reply.length == 0 && reply.frame_count == 1
              && reply.status == (PM3_FPGA_SPI_ST_RUNNING | PM3_FPGA_SPI_ST_HAS_DATA) && reply.capture_us >= 400
              && reply.capture_us < 20000,
              "%s: capture: frame %u, port 0x%02x, whole %lu us after the request", name, reply.frame_count, reply.status,
              (unsigned long)reply.capture_us);
        // The stimulus is the sim's alone. The firmware holds AFE_PERMIT, the
        // pin SI3 knows as START_TEST, low, and asks for no analog front end
        check_powered_pins(name);

        if (frame_case == FRAME_WHOLE) {
            long first_anchor;

            // The first eight bytes, and where the frame begins on the stream
            piece = read_piece(0, 8, -1);
            CHECK(READ_OK(piece) && piece.reply.length == 8 && piece.reply.frame_count == 1 && piece.reply.offset == 0,
                  "%s: the first eight bytes of frame 1: status %d, %u bytes in BigBuf, port 0x%02x", name, piece.status,
                  piece.reply.length, piece.reply.status);
            first_anchor = bigbuf_frame_anchor();
            CHECK(first_anchor >= 0, "%s: they are the digital input of the bench: the frame begins at sample %ld", name, first_anchor);
            piece = read_piece(PM3_FPGA_FRAME_BYTES - 1, 1, first_anchor);
            CHECK(READ_OK(piece) && piece.differ == 0, "%s: the last byte, at 16383, is the input's", name);
            piece = read_piece(PM3_FPGA_SPI_CHUNK_BYTES - 4, 8, first_anchor);
            CHECK(READ_OK(piece) && piece.differ == 0,
                  "%s: eight bytes across the first boundary, 4092 to 4099, are the input's", name);

            // The next frame and all of it at once: four chunks of 4096 on the bus
            request = (pm3_frame_req_t){.op = PM3_FRAME_CAPTURE_READ, .offset = 0, .length = PM3_FPGA_FRAME_BYTES};
            got = frame_command(&request, &reply, &status, &reason);
            printf("        frame  frame %u whole %lu us after the capture; %u bytes read in %lu us on the SPI: %lu bytes a second,"
                   " %lu times as long as the %u us the sampling takes (the numbers are of the model's clock)\n",
                   reply.frame_count, (unsigned long)reply.capture_us, reply.length, (unsigned long)reply.read_us,
                   (unsigned long)((double)reply.length * 1e6 / (reply.read_us ? reply.read_us : 1)),
                   (unsigned long)((double)reply.read_us / FRAME_SAMPLE_US), FRAME_SAMPLE_US);
            CHECK(got && status == PM3_SUCCESS && reason == PM3_FRAME_OK && reply.length == PM3_FPGA_FRAME_BYTES
                  && reply.frame_count == 2 && reply.read_us > 0 && bigbuf_valid() == PM3_FPGA_FRAME_BYTES,
                  FRAME_WHOLE_READ(status, reason, reply.length, "capture and read of a whole frame"));
            anchor = bigbuf_frame_anchor();
            differ = frame_differences(PM3_FPGA_FRAME_BYTES, anchor, &first);
            CHECK(anchor > first_anchor && differ == 0,
                  "%s: all %u bytes of frame 2 are the input's, 0 to 16383, the frame begins at sample %ld (%ld differ, the first at %ld)",
                  name, PM3_FPGA_FRAME_BYTES, anchor, differ, first);
            for (uint32_t chunk = 0; chunk < PM3_FPGA_FRAME_BYTES / PM3_FPGA_SPI_CHUNK_BYTES; chunk++) {
                piece = read_piece(chunk * PM3_FPGA_SPI_CHUNK_BYTES, PM3_FPGA_SPI_CHUNK_BYTES, anchor);
                CHECK(READ_OK(piece) && piece.differ == 0 && piece.reply.length == PM3_FPGA_SPI_CHUNK_BYTES
                      && piece.reply.frame_count == 2,
                      "%s: chunk %u, bytes %u to %u, asked for on its own: the input's, %lu us", name, (unsigned)chunk,
                      (unsigned)(chunk * PM3_FPGA_SPI_CHUNK_BYTES), (unsigned)((chunk + 1) * PM3_FPGA_SPI_CHUNK_BYTES - 1),
                      (unsigned long)piece.reply.read_us);
            }
            // A read shorter than a frame leaves what it read and zeros after it:
            // of the whole frame that was in BigBuf before, nothing stays past the valid bytes
            check_frame_rest_gone(name, "chunk 3 of frame 2 read on its own, and zeros where the whole frame was before",
                                  PM3_FPGA_SPI_CHUNK_BYTES, anchor + 3 * PM3_FPGA_SPI_CHUNK_BYTES);
            // The same request a second time: the frame is still whole in the port
            piece = read_piece(PM3_FPGA_SPI_CHUNK_BYTES, PM3_FPGA_SPI_CHUNK_BYTES, anchor);
            CHECK(READ_OK(piece) && piece.differ == 0 && piece.reply.frame_count == 2,
                  "%s: chunk 1 asked for a second time: the same bytes of frame 2", name);

            // A third frame, two chunks of it, then CANCEL: what is in the
            // port is no frame from then on
            request = (pm3_frame_req_t){.op = PM3_FRAME_CAPTURE};
            got = frame_command(&request, &reply, &status, &reason);
            CHECK(got && status == PM3_SUCCESS && reason == PM3_FRAME_OK && reply.frame_count == 3,
                  "%s: a third capture: frame %u, %lu us", name, reply.frame_count, (unsigned long)reply.capture_us);
            piece = read_piece(0, PM3_FPGA_SPI_CHUNK_BYTES, -1);
            CHECK(READ_OK(piece) && piece.reply.frame_count == 3, "%s: chunk 0 of frame 3 is read", name);
            piece = read_piece(PM3_FPGA_SPI_CHUNK_BYTES, PM3_FPGA_SPI_CHUNK_BYTES, -1);
            CHECK(READ_OK(piece) && piece.reply.frame_count == 3, "%s: chunk 1 of frame 3 is read", name);
            // The reply of a CANCEL carries the status from before it: what
            // the port is afterwards is read after it
            request = (pm3_frame_req_t){.op = PM3_FRAME_CANCEL};
            got = frame_command(&request, &reply, &status, &reason);
            CHECK(got && status == PM3_SUCCESS && reason == PM3_FRAME_OK && reply.length == 0,
                  "%s: the cancel: status %d, reason %d", name, status, reason);
            request = (pm3_frame_req_t){.op = PM3_FRAME_STATUS};
            got = frame_command(&request, &reply, &status, &reason);
            CHECK(got && status == PM3_SUCCESS && reply.status == PM3_FPGA_SPI_ST_RUNNING && reply.frame_count == 3,
                  "%s: the port after the cancel: 0x%02x, frame %u, the frame is not whole any more", name, reply.status, reply.frame_count);
            piece = read_piece(2 * PM3_FPGA_SPI_CHUNK_BYTES, PM3_FPGA_SPI_CHUNK_BYTES, -1);
            CHECK(piece.got && piece.status == PM3_EIO && piece.reason == PM3_FRAME_NO_FRAME && piece.reply.length == 0
                  && bigbuf_valid() == 0,
                  "%s: chunk 2 after the cancel: status %d, reason %d, nothing in BigBuf", name, piece.status, piece.reason);
            check_frame_area_gone(name, "a download after the cancel: neither the two chunks of frame 3 nor the frame before them");

            // The frame after the cancel is whole again, all of it
            keep_the_domain_on();
            request = (pm3_frame_req_t){.op = PM3_FRAME_CAPTURE_READ, .offset = 0, .length = PM3_FPGA_FRAME_BYTES};
            got = frame_command(&request, &reply, &status, &reason);
            CHECK(got && status == PM3_SUCCESS && reason == PM3_FRAME_OK && reply.length == PM3_FPGA_FRAME_BYTES
                  && reply.frame_count == 4 && bigbuf_valid() == PM3_FPGA_FRAME_BYTES,
                  FRAME_WHOLE_READ(status, reason, reply.length, "the frame after the cancel"));
            anchor = bigbuf_frame_anchor();
            differ = frame_differences(PM3_FPGA_FRAME_BYTES, anchor, &first);
            CHECK(anchor > first_anchor && differ == 0,
                  "%s: all %u bytes of frame 4 are the input's: the frame begins at sample %ld", name, PM3_FPGA_FRAME_BYTES, anchor);

            // A whole frame read, then CANCEL, then a download: what was read is
            // not what this request delivered. The port has no whole frame, and
            // BigBuf holds none either
            request = (pm3_frame_req_t){.op = PM3_FRAME_CANCEL};
            got = frame_command(&request, &reply, &status, &reason);
            CHECK(got && status == PM3_SUCCESS && reason == PM3_FRAME_OK && reply.length == 0,
                  "%s: the cancel after a whole frame was read: status %d, reason %d", name, status, reason);
            request = (pm3_frame_req_t){.op = PM3_FRAME_STATUS};
            got = frame_command(&request, &reply, &status, &reason);
            CHECK(got && status == PM3_SUCCESS && reply.status == PM3_FPGA_SPI_ST_RUNNING && reply.frame_count == 4,
                  "%s: the port after the cancel: 0x%02x, frame %u, no whole frame", name, reply.status, reply.frame_count);
            check_frame_area_gone(name, "a download after a whole frame was read and cancelled");
        }

        if (frame_case == FRAME_STIMULUS_LOST) {
            // A whole frame, read and held against the stream. Then START_TEST
            // goes low, the sim's doing from the next request on: the capture
            // is asked for, nothing runs for it, and the wait ends by itself
            request = (pm3_frame_req_t){.op = PM3_FRAME_CAPTURE_READ, .offset = 0, .length = PM3_FPGA_FRAME_BYTES};
            got = frame_command(&request, &reply, &status, &reason);
            CHECK(got && status == PM3_SUCCESS && reason == PM3_FRAME_OK && reply.length == PM3_FPGA_FRAME_BYTES
                  && reply.frame_count == 2 && bigbuf_valid() == PM3_FPGA_FRAME_BYTES,
                  FRAME_WHOLE_READ(status, reason, reply.length, "a whole frame, read while START_TEST was high"));
            anchor = bigbuf_frame_anchor();
            differ = frame_differences(PM3_FPGA_FRAME_BYTES, anchor, &first);
            CHECK(anchor >= 0 && differ == 0, "%s: all %u bytes of frame 2 are the input's: the frame begins at sample %ld", name,
                  PM3_FPGA_FRAME_BYTES, anchor);

            // The sim counts the commands of the frame port: the status, the
            // capture, the read before, and now this one, START_TEST low from it on
            request = (pm3_frame_req_t){.op = PM3_FRAME_CAPTURE_READ, .offset = 0, .length = PM3_FPGA_FRAME_BYTES};
            got = frame_command(&request, &reply, &status, &reason);
            CHECK(got && status == PM3_ETIMEOUT && reason == PM3_FRAME_TIMEOUT && reply.length == 0 && reply.frame_count == 2
                  && reply.status == (PM3_FPGA_SPI_ST_RUNNING | PM3_FPGA_SPI_ST_FILLING),
                  "%s: the next capture, START_TEST low: status %d, reason %d, port 0x%02x, frame %u, nothing read", name, status,
                  reason, reply.status, reply.frame_count);
            check_frame_area_gone(name, "a download after the capture that never completed: nothing of frame 2");

            // The port has no whole frame from that capture on, and a read says so
            piece = read_piece(0, 8, -1);
            CHECK(piece.got && piece.status == PM3_EIO && piece.reason == PM3_FRAME_NO_FRAME && piece.reply.length == 0,
                  "%s: a read after that: status %d, reason %d, no whole frame", name, piece.status, piece.reason);
            check_frame_area_gone(name, "a download after a read that found no whole frame");
        }

        if (frame_case == FRAME_FPGA_OFF) {
            // The decision of the review in four steps. A frame is captured, read
            // and held against the stream. The digital domain goes off alone, the
            // nRF runs on, and the frame is still to be had with its count of valid
            // bytes. A CANCEL is refused as NOT_POWERED and leaves it there. The
            // host says CMD_BUFF_CLEAR, and nothing of it is left
            keep_the_domain_on();
            request = (pm3_frame_req_t){.op = PM3_FRAME_CAPTURE_READ, .offset = 0, .length = PM3_FPGA_FRAME_BYTES};
            got = frame_command(&request, &reply, &status, &reason);
            CHECK(got && status == PM3_SUCCESS && reason == PM3_FRAME_OK && reply.length == PM3_FPGA_FRAME_BYTES
                  && reply.frame_count == 2 && bigbuf_valid() == PM3_FPGA_FRAME_BYTES,
                  FRAME_WHOLE_READ(status, reason, reply.length, "step 1: a frame captured and read"));
            anchor = bigbuf_frame_anchor();
            differ = frame_differences(PM3_FPGA_FRAME_BYTES, anchor, &first);
            CHECK(anchor >= 0 && differ == 0,
                  "%s: step 1: all %u bytes of frame 2 are the input's: the frame begins at sample %ld (%ld differ, the first at %ld)",
                  name, PM3_FPGA_FRAME_BYTES, anchor, differ, first);
            before = frame_bus_counts();
            CHECK(before.reads == 4 && before.captures == 2 && before.cancels == 0 && before.others == 0 && before.flips == 0
                  && before.swaps == 0,
                  "%s: step 1: the port saw the capture and the four chunks of the read, nothing else: %ld READ, %ld CAPTURE, %ld CANCEL",
                  name, before.reads, before.captures, before.cancels);

            // Step 2: the digital domain alone goes off. What the port counted
            // starts over with the rails; nothing reaches it from here on
            check_power_off("down", name);
            differ = frame_differences(PM3_FPGA_FRAME_BYTES, anchor, &first);
            CHECK(differ == 0,
                  "%s: step 2: a download with the digital domain off and the nRF running: all %u bytes are those of frame 2, the terminator"
                  " says %u valid (%ld differ, the first at %ld)",
                  name, PM3_FPGA_FRAME_BYTES, PM3_FPGA_FRAME_BYTES, differ, first);

            // Step 3: the frame command is refused before the port, and changes nothing
            request = (pm3_frame_req_t){.op = PM3_FRAME_CANCEL};
            got = frame_command(&request, &reply, &status, &reason);
            CHECK(got && status == PM3_EINVARG && reason == PM3_FRAME_NOT_POWERED && reply.length == 0
                  && reply.op == PM3_FRAME_CANCEL,
                  "%s: step 3: CANCEL with the digital domain off: status %d, reason %d, nothing read", name, status, reason);
            differ = frame_differences(PM3_FPGA_FRAME_BYTES, anchor, &first);
            CHECK(differ == 0,
                  "%s: step 3: a download after the refused CANCEL: all %u bytes are those of frame 2, the terminator says %u valid"
                  " (%ld differ, the first at %ld)",
                  name, PM3_FPGA_FRAME_BYTES, PM3_FPGA_FRAME_BYTES, differ, first);

            // Step 4: the host says what is to be dropped. The command is the nRF's
            // alone, it needs no digital domain, and it has no reply of its own
            clearCommandBuffer();
            SendCommandNG(CMD_BUFF_CLEAR, NULL, 0);
            CHECK(ping_bytes(NULL, 0, &resp), "%s: step 4: the nRF answers after CMD_BUFF_CLEAR with the digital domain off", name);
            check_frame_area_gone(name, "step 4: a download after CMD_BUFF_CLEAR");
        }

        if (frame_case == FRAME_FLIP) {
            // All of a frame at once. The port has no notion of a wrong byte:
            // the compare here has to see it, at its offset
            request = (pm3_frame_req_t){.op = PM3_FRAME_CAPTURE_READ, .offset = 0, .length = PM3_FPGA_FRAME_BYTES};
            got = frame_command(&request, &reply, &status, &reason);
            CHECK(got && status == PM3_SUCCESS && reason == PM3_FRAME_OK && reply.length == PM3_FPGA_FRAME_BYTES
                  && reply.frame_count == 2,
                  FRAME_WHOLE_READ(status, reason, reply.length, "capture and read of a whole frame"));
            anchor = bigbuf_frame_anchor();
            differ = frame_differences(PM3_FPGA_FRAME_BYTES, anchor, &first);
            CHECK(anchor >= 0 && differ == 1 && first == 4096,
                  "%s: one byte of the frame is not the input's: %ld of %u differ, the first at %ld, the first byte of the second chunk",
                  name, differ, PM3_FPGA_FRAME_BYTES, first);
            // The same byte with one request per chunk: the offset in the chunk
            request = (pm3_frame_req_t){.op = PM3_FRAME_CAPTURE};
            got = frame_command(&request, &reply, &status, &reason);
            CHECK(got && status == PM3_SUCCESS && reason == PM3_FRAME_OK && reply.frame_count == 3, "%s: a third capture: frame %u", name,
                  reply.frame_count);
            piece = read_piece(0, PM3_FPGA_SPI_CHUNK_BYTES, -1);
            anchor = bigbuf_frame_anchor();
            CHECK(READ_OK(piece) && anchor >= 0, "%s: chunk 0 of frame 3 is read, the frame begins at sample %ld", name, anchor);
            piece = read_piece(0, PM3_FPGA_SPI_CHUNK_BYTES, anchor);
            CHECK(READ_OK(piece) && piece.differ == 0, "%s: chunk 0 against the stream: every byte is the input's", name);
            piece = read_piece(PM3_FPGA_SPI_CHUNK_BYTES, PM3_FPGA_SPI_CHUNK_BYTES, anchor);
            CHECK(READ_OK(piece) && piece.differ == 1 && piece.first == 0,
                  "%s: chunk 1: one byte differs, at 0 in the chunk, 4096 in the frame", name);
        }

        if (frame_case == FRAME_SWAP) {
            // Another capture comes to its end while the frame is read, at
            // the read of the third chunk: the chunks do not go for one frame,
            // and nothing of the two stays
            request = (pm3_frame_req_t){.op = PM3_FRAME_CAPTURE};
            got = frame_command(&request, &reply, &status, &reason);
            CHECK(got && status == PM3_SUCCESS && reason == PM3_FRAME_OK && reply.frame_count == 2, "%s: a second capture: frame %u", name,
                  reply.frame_count);
            request = (pm3_frame_req_t){.op = PM3_FRAME_READ, .offset = 0, .length = PM3_FPGA_FRAME_BYTES};
            got = frame_command(&request, &reply, &status, &reason);
            CHECK(got && status == PM3_EIO && reason == PM3_FRAME_CHANGED && reply.length == 0 && bigbuf_valid() == 0,
                  "%s: the frame is replaced before the third chunk: status %d, reason %d, 0 bytes in BigBuf, port 0x%02x, frame %u",
                  name, status, reason, reply.status, reply.frame_count);
            CHECK(bigbuf_zeros(PM3_FPGA_FRAME_BYTES), "%s: BigBuf holds none of the two frames: every byte is 0", name);

            // A chunk a request, and a capture asked for in between: the count
            // of the reply names the frame every chunk is of
            request = (pm3_frame_req_t){.op = PM3_FRAME_CAPTURE};
            got = frame_command(&request, &reply, &status, &reason);
            // The port holds the frame the swap put there (3): this capture is the fourth
            CHECK(got && status == PM3_SUCCESS && reason == PM3_FRAME_OK && reply.frame_count == 4, "%s: a third capture: frame %u", name,
                  reply.frame_count);
            piece = read_piece(0, PM3_FPGA_SPI_CHUNK_BYTES, -1);
            anchor = bigbuf_frame_anchor();
            CHECK(READ_OK(piece) && anchor >= 0, "%s: chunk 0 of frame 4 is read, the frame begins at sample %ld", name, anchor);
            piece = read_piece(PM3_FPGA_SPI_CHUNK_BYTES, PM3_FPGA_SPI_CHUNK_BYTES, anchor);
            CHECK(READ_OK(piece) && piece.differ == 0 && piece.reply.frame_count == 4,
                  "%s: chunk 1 is frame 4's: port 0x%02x, frame %u", name, piece.reply.status, piece.reply.frame_count);
            piece = read_piece(2 * PM3_FPGA_SPI_CHUNK_BYTES, PM3_FPGA_SPI_CHUNK_BYTES, anchor);
            CHECK(READ_OK(piece) && piece.reply.frame_count == 5 && piece.differ > 0 && piece.first >= 0,
                  "%s: chunk 2 comes from another frame: the reply says frame %u, %ld of %u bytes are not frame 4's, the first at %ld:"
                  " a host that goes by the count takes none of the two together",
                  name, piece.reply.frame_count, piece.differ, PM3_FPGA_SPI_CHUNK_BYTES, piece.first);
        }

        if (frame_case == FRAME_LOST) {
            // Two chunks of a frame, then the link goes before the third is
            // answered. The board runs on; what the next connection finds is
            // asked of the port, not assumed of the transport
            const bool serial = serial_port_name(port);

            piece = read_piece(0, PM3_FPGA_SPI_CHUNK_BYTES, -1);
            anchor = bigbuf_frame_anchor();
            CHECK(READ_OK(piece) && anchor >= 0, "%s: chunk 0 of frame 1 is read, the frame begins at sample %ld", name, anchor);
            piece = read_piece(PM3_FPGA_SPI_CHUNK_BYTES, PM3_FPGA_SPI_CHUNK_BYTES, anchor);
            CHECK(READ_OK(piece) && piece.differ == 0 && bigbuf_valid() == PM3_FPGA_SPI_CHUNK_BYTES,
                  "%s: chunk 1 of frame 1 is read: %u bytes valid in BigBuf", name, PM3_FPGA_SPI_CHUNK_BYTES);
            // The sim closes the link on this one, no reply comes
            clearCommandBuffer();
            request = (pm3_frame_req_t){.op = PM3_FRAME_READ, .offset = 2 * PM3_FPGA_SPI_CHUNK_BYTES, .length = PM3_FPGA_SPI_CHUNK_BYTES};
            SendCommandNG(CMD_SI3_FRAME, (uint8_t *)&request, sizeof(request));
            CHECK(!WaitForResponseTimeout(CMD_SI3_FRAME, &resp, 3000), "%s: no reply to chunk 2: the link went with it", name);
            uint64_t start = msclock();
            while (!IsCommunicationThreadDead() && msclock() - start < 2000) {
                msleep(10);
            }
            if (serial) {
                // A virtual pair tells the other end nothing of one end closing,
                // as a cable that is pulled on a line without a carrier does not
                CHECK(!IsCommunicationThreadDead(),
                      "%s: over a serial line nothing tells the host that the other end closed: the comm thread runs on, no reply came", name);
            } else {
                CHECK(IsCommunicationThreadDead(), "%s: the comm thread stops with the link", name);
            }
            CloseProxmark(*dev);
            free(*dev);
            *dev = NULL;
            CHECK(OpenProxmark(dev, port, true, 40, false, 460800), "%s: the device is back (--wait)", name);
            if (*dev != NULL) {
                CHECK(TestProxmark(*dev) == PM3_SUCCESS, "%s: handshake again", name);
                // The read of a whole frame never ended: what is in BigBuf is
                // the one chunk that was asked for alone, not a frame
                long valid = bigbuf_valid();

                CHECK(valid >= 0 && valid < PM3_FPGA_FRAME_BYTES,
                      "%s: after the reconnect %ld bytes are valid in BigBuf, no whole frame", name, valid);
                keep_the_domain_on();
                // The port as the next connection finds it: still configured, or
                // the rails went off by the hold while nobody asked, and it is
                // configured again. A configuration starts the count of the port over
                request = (pm3_frame_req_t){.op = PM3_FRAME_STATUS};
                got = frame_command(&request, &reply, &status, &reason);
                bool running = got && status == PM3_SUCCESS && (reply.status & PM3_FPGA_SPI_ST_RUNNING);
                configured_again = got && status == PM3_EIO && reason == PM3_FRAME_NO_ANSWER;
                CHECK(got && (running || configured_again), "%s: the port after the reconnect: status %d, reason %d, port 0x%02x", name,
                      status, reason, reply.status);
                if (configured_again) {
                    printf("        frame  the rails went off by the hold while nobody asked: the FPGA is configured again\n");
                    check_load("again", name, &load);
                }
                request = (pm3_frame_req_t){.op = PM3_FRAME_CAPTURE_READ, .offset = 0, .length = PM3_FPGA_FRAME_BYTES};
                got = frame_command(&request, &reply, &status, &reason);
                CHECK(got && status == PM3_SUCCESS && reason == PM3_FRAME_OK && reply.length == PM3_FPGA_FRAME_BYTES
                      && reply.frame_count == (configured_again ? 1 : 2) && bigbuf_valid() == PM3_FPGA_FRAME_BYTES,
                      FRAME_WHOLE_READ(status, reason, reply.length, "the first frame after the reconnect"));
                anchor = bigbuf_frame_anchor();
                differ = frame_differences(PM3_FPGA_FRAME_BYTES, anchor, &first);
                CHECK(anchor >= 0 && differ == 0, "%s: all %u bytes of the frame after the reconnect are the input's", name,
                      PM3_FPGA_FRAME_BYTES);
            }
        }
    }

    // What the port saw, one request after the other, and the counts of the case
    after = frame_bus_counts();
    print_frame_bus(&after);
    const struct frame_bus *seen = configured_again ? &s_frame_seen_configured_again : &s_frame_seen[frame_case];

    CHECK(after.reads == seen->reads && after.captures == seen->captures && after.cancels == seen->cancels && after.others == seen->others
          && after.flips == seen->flips && after.swaps == seen->swaps,
          "%s: the port answered in the order of the requests: %ld READ, %ld CAPTURE, %ld CANCEL, %ld other, %ld flips, %ld swaps",
          name, after.reads, after.captures, after.cancels, after.others, after.flips, after.swaps);

    // No request of this block asks for the analog front end, and the pin the
    // firmware holds low for it stays low: the four drivers of the board are off
    check_power_off("off", name);
    check_fpga_off("off", name);
    request = (pm3_frame_req_t){.op = PM3_FRAME_STATUS};
    got = frame_command(&request, &reply, &status, &reason);
    CHECK(got && status == PM3_EINVARG && reason == PM3_FRAME_NOT_POWERED && reply.length == 0,
          "%s: the port without the digital domain: status %d, reason %d", name, status, reason);
}

static int finish(pm3_device_t *dev) {
    if (dev != NULL) {
        CloseProxmark(dev);
        free(dev);
    }
    printf("client: %d checks, %d failed (fault %s, scenario %s%s%s%s)\n", g_checks, g_failures, fault_name(g_fault),
           scenario_name(g_scenario), g_usb_drop ? ", link fault usb_drop" : "", g_frame_case >= 0 ? ", frame " : "",
           g_frame_case >= 0 ? s_frame_names[g_frame_case] : "");
    return g_failures > 255 ? 255 : g_failures;
}

int main(int argc, char **argv) {
    const char *port = "tcp:127.0.0.1:18888";
    const char *fault = "clean";
    PacketResponseNG resp;
    uint8_t *dest;
    int scenario = SCENARIO_OK;

    for (int i = 1; i < argc; i++) {
        if (i + 1 < argc && strcmp(argv[i], "--fault") == 0) {
            fault = argv[++i];
        } else if (i + 1 < argc && strcmp(argv[i], "--scenario") == 0) {
            scenario = scenario_from_name(argv[++i]);
            if (scenario < 0) {
                fprintf(stderr, "client: unknown scenario %s\n", argv[i]);
                return 2;
            }
        } else if (strcmp(argv[i], "--scenario-only") == 0) {
            g_scenario_only = true;
        } else if (i + 1 < argc && strcmp(argv[i], "--link-fault") == 0) {
            if (strcmp(argv[++i], LINK_FAULT_USB_DROP) != 0) {
                fprintf(stderr, "client: unknown link fault %s\n", argv[i]);
                return 2;
            }
            g_usb_drop = true;
        } else if (i + 1 < argc && strcmp(argv[i], "--frame") == 0) {
            g_frame_case = frame_case_from_name(argv[++i]);
            if (g_frame_case < 0) {
                fprintf(stderr, "client: unknown frame case %s\n", argv[i]);
                return 2;
            }
        } else if (strncmp(argv[i], "tcp:", 4) == 0 || strncmp(argv[i], "udp:", 4) == 0 || serial_port_name(argv[i])) {
            port = argv[i];
        } else {
            fprintf(stderr, "usage: pm3_client_harness [tcp:host:port | COMx] [--fault clean|segment|truncate|badcrc|corrupt]"
                            " [--scenario NAME] [--scenario-only] [--link-fault %s]"
                            " [--frame whole|no_stimulus|flip|swap|lost|stimulus_lost|fpga_off|si2_board]\n",
                            LINK_FAULT_USB_DROP);
            return 2;
        }
    }
    int mode = fault_from_name(fault);
    if (mode < 0) {
        fprintf(stderr, "client: unknown fault mode %s\n", fault);
        return 2;
    }
    g_fault = (fault_t)mode;
    g_scenario = (scenario_t)scenario;
    printf("client: %s, fault %s, scenario %s\n", port, fault, scenario_name(g_scenario));
    build_expected_block();

    // proxmark3.c main(): open the port, then TestProxmark
    pm3_device_t *dev = NULL;
    if (!OpenProxmark(&dev, port, false, 20, false, 460800)) {
        CHECK(false, "OpenProxmark connects to the device");
        return finish(dev);
    }
    CHECK(true, "OpenProxmark connects to the device");

    int res = TestProxmark(dev);
    CHECK(res == PM3_SUCCESS, "TestProxmark: CMD_PING echoed, CMD_CAPABILITIES accepted (status %d)", res);
    if (res != PM3_SUCCESS) {
        return finish(dev);
    }

    if (g_usb_drop || g_scenario_only || g_frame_case >= 0) {
        if (g_usb_drop) {
            run_usb_drop(&dev, port);
        } else if (g_frame_case >= 0) {
            run_frame(&dev, port, g_frame_case);
        } else {
            run_scenario(&dev, port, g_scenario);
        }
        return finish(dev);
    }

    // What the device says it is: USB and a BigBuf, nothing else is built in yet
    capabilities_t expected = {0};
    expected.version = CAPABILITIES_VERSION;
    expected.max_cmd_data_size = 624;
    expected.via_usb = true;
    expected.bigbuf_size = PM3_BIGBUF_SIZE;
    CHECK(g_conn.max_cmd_data_size == 624, "max frame payload is 624 bytes, the device build rule");
    CHECK(memcmp(&expected, &g_pm3_capabilities, sizeof(expected)) == 0,
          "capabilities: USB, %u byte BigBuf, every RF/flash/smartcard/PM5 flag off", PM3_BIGBUF_SIZE);

    // hw ping, client/src/cmdhw.c CmdPing(). The damaged one is the 2nd ping of the boot
    if (g_fault == FAULT_TRUNCATE || g_fault == FAULT_BADCRC) {
        uint8_t data[32];
        for (size_t i = 0; i < sizeof(data); i++) {
            data[i] = (uint8_t)i;
        }
        CHECK(!ping_bytes(data, sizeof(data), &resp), "a damaged command frame gets no reply");
        CHECK(stub_log_contains("Error in frame reception"), "the device reports the frame error on its log");
    }
    const uint16_t ping_lengths[] = {0, 1, 32, 100, 624};
    for (size_t i = 0; i < sizeof(ping_lengths) / sizeof(ping_lengths[0]); i++) {
        uint8_t data[624];
        for (uint16_t j = 0; j < ping_lengths[i]; j++) {
            data[j] = (uint8_t)j;
        }
        bool answered = ping_bytes(data, ping_lengths[i], &resp);
        CHECK(answered && resp.status == PM3_SUCCESS && resp.length == ping_lengths[i]
              && memcmp(resp.data.asBytes, data, ping_lengths[i]) == 0,
              "ping with a %u byte payload comes back unchanged", ping_lengths[i]);
    }

    // hw version, client/src/cmdhw.c pm3_version()
    clearCommandBuffer();
    SendCommandNG(CMD_VERSION, NULL, 0);
    if (!WaitForResponseTimeout(CMD_VERSION, &resp, 1000)) {
        CHECK(false, "CMD_VERSION answered");
        return finish(dev);
    }
    CHECK(resp.status == PM3_SUCCESS && resp.length >= 12, "CMD_VERSION answered");
    const struct version_payload *version = (const struct version_payload *)resp.data.asBytes;
    uint32_t flash_size = 0;
    if (resp.length >= 12 + version->versionstr_len + sizeof(flash_size)) {
        memcpy(&flash_size, version->versionstr + version->versionstr_len, sizeof(flash_size));
    }
    CHECK(resp.length == 12 + version->versionstr_len + sizeof(flash_size) && flash_size == 1024u * 1024u,
          "version reply carries the flash size: %u bytes", flash_size);
    CHECK(version->section_size > 0 && version->section_size <= flash_size,
          "image size reported: %u bytes, %u %% of flash", version->section_size,
          version->section_size * 100u / 1048576u);
    CHECK(strstr(version->versionstr, "Board...... PM3-Card-S1-SI2 / nRF52840 / XC7S15-1FTGB196C") != NULL,
          "version string names the board, the MCU and the FPGA");
    CHECK(strstr(version->versionstr, "[ FPGA ]") != NULL && strstr(version->versionstr, "Device..... XC7S15-1FTGB196C") != NULL,
          "FPGA section names the part");

    // The client's own check: the last 9 characters of the OS line are the armsrc hash
    const char *os_line = strstr(version->versionstr, "OS......... ");
    const char *os_end = os_line != NULL ? strchr(os_line, '\n') : NULL;
    CHECK(os_end != NULL && strncmp(os_end - 9, g_version_information.armsrc, 9) == 0,
          "armsrc hash of the device equals the client's");
    printf("        device: %.*s\n", os_end != NULL ? (int)(os_end - version->versionstr) : 0, version->versionstr);

    // lookupChipID() of the client decodes the id as an AT91 CIDR. This one
    // has the type and size fields filled with true facts, the rest is Unknown.
    CHECK(version->id == 0x200D0C00, "chip id 0x%08" PRIX32 ": 256K SRAM, 1024K flash, embedded flash, else Unknown", version->id);
    printf("        stock client prints 'FPGA firmware... chip mismatch': its FPGA_TYPE is an AT91 era list\n");

    clearCommandBuffer();
    SendCommandNG(CMD_MAIN_CHIP_UNIQUEID, NULL, 0);
    CHECK(WaitForResponseTimeout(CMD_MAIN_CHIP_UNIQUEID, &resp, 1000) && resp.status == PM3_SUCCESS
          && resp.length == 8 && memcmp(resp.data.asBytes, "PM3SIM01", 8) == 0,
          "CMD_MAIN_CHIP_UNIQUEID returns the simulated id");

    // The known data: whole BigBuf, single chunks, odd pieces
    dest = malloc(PM3_BIGBUF_SIZE);
    check_download("whole BigBuf", 0, PM3_BIGBUF_SIZE, dest);
    const pm3_testdata_hdr_t *header = (const pm3_testdata_hdr_t *)dest;
    CHECK(header->magic == PM3_TESTDATA_MAGIC && header->version == PM3_TESTDATA_VERSION
          && header->header_bytes == sizeof(*header) && header->block_bytes == PM3_BIGBUF_SIZE
          && header->seed == PM3_TESTDATA_SEED,
          "test block header at BigBuf offset 0");
    uint8_t crc[4];
    crc32_ex(dest + sizeof(*header), PM3_BIGBUF_SIZE - sizeof(*header), crc);
    CHECK((memcmp(crc, &header->payload_crc32, sizeof(crc)) == 0) == expect_intact(PM3_BIGBUF_SIZE),
          "CRC32 over the payload %s", expect_intact(PM3_BIGBUF_SIZE) ? "matches the header" : "does not match the header");

    check_download("one chunk", 0, 620, dest);
    check_download("chunk and a byte", 0, 621, dest);
    check_download("single byte", 0, 1, dest);
    check_download("last byte", PM3_BIGBUF_SIZE - 1, 1, dest);
    check_download("odd offset", 12345, 777, dest);
    check_download("tail", PM3_BIGBUF_SIZE - 619, 619, dest);

    // Outside BigBuf. Upstream reads past it, this firmware refuses.
    const struct {
        uint32_t offset, bytes;
    } outside[] = {
        {PM3_BIGBUF_SIZE, 4},
        {PM3_BIGBUF_SIZE - 1, 2},
        {0, PM3_BIGBUF_SIZE + 1},
        {0xFFFFFFFFu, 8},
    };
    for (size_t i = 0; i < sizeof(outside) / sizeof(outside[0]); i++) {
        memset(dest, 0xA5, 64);
        CHECK(!download(outside[i].offset, outside[i].bytes, dest, &resp) && resp.cmd == CMD_DOWNLOAD_BIGBUF
              && resp.status == PM3_EINVARG,
              "download of %u bytes from %u refused with PM3_EINVARG", outside[i].bytes, outside[i].offset);
    }
    uint8_t short_request[4] = {0};
    clearCommandBuffer();
    SendCommandNG(CMD_DOWNLOAD_BIGBUF, short_request, sizeof(short_request));
    CHECK(WaitForResponseTimeout(CMD_DOWNLOAD_BIGBUF, &resp, 1000) && resp.status == PM3_EINVARG,
          "download request shorter than its structure refused with PM3_EINVARG");

    // hw dbg / hw status
    uint8_t level[2] = {3, 0};
    clearCommandBuffer();
    SendCommandNG(CMD_SET_DBGMODE, level, sizeof(level));
    CHECK(WaitForResponseTimeout(CMD_SET_DBGMODE, &resp, 1000) && resp.status == PM3_SUCCESS, "CMD_SET_DBGMODE 3 accepted");
    clearCommandBuffer();
    SendCommandNG(CMD_GET_DBGMODE, NULL, 0);
    CHECK(WaitForResponseTimeout(CMD_GET_DBGMODE, &resp, 1000) && resp.status == PM3_SUCCESS && resp.length == 1
          && resp.data.asBytes[0] == 3, "CMD_GET_DBGMODE reads 3 back");
    level[0] = 1;
    clearCommandBuffer();
    SendCommandNG(CMD_SET_DBGMODE, level, sizeof(level));
    CHECK(WaitForResponseTimeout(CMD_SET_DBGMODE, &resp, 1000) && resp.status == PM3_SUCCESS, "CMD_SET_DBGMODE back to 1");
    clearCommandBuffer();
    SendCommandNG(CMD_SET_DBGMODE, level, 0);
    CHECK(WaitForResponseTimeout(CMD_SET_DBGMODE, &resp, 1000) && resp.status == PM3_EINVARG, "CMD_SET_DBGMODE without a level refused");

    // A field-off command needs no reply. The next ping proves the device got it
    clearCommandBuffer();
    SendCommandNG(CMD_HF_DROPFIELD, NULL, 0);
    ping_bytes(NULL, 0, &resp);
    clearCommandBuffer();
    SendCommandNG(CMD_STATUS, NULL, 0);
    CHECK(WaitForResponseTimeout(CMD_STATUS, &resp, 1000) && resp.status == PM3_SUCCESS && resp.length == 0,
          "CMD_STATUS ends with an empty SUCCESS reply");
    CHECK(stub_log_contains("PM3-Card-S1-SI2") && stub_log_contains("nRF52840") && stub_log_contains("XC7S15-1FTGB196C"),
          "status text names the board, the MCU and the FPGA");
    CHECK(stub_log_contains("field off 1 times"), "status shows that the field-off command arrived");

    // TestProxmark sends this when the session asks for a field timeout
    CHECK(SetHfFieldTimeout(5, true) == PM3_SUCCESS, "SetHfFieldTimeout(5 s) accepted");
    CHECK(SetHfFieldTimeout(0, true) == PM3_SUCCESS, "SetHfFieldTimeout(0 s) accepted");
    uint8_t too_short[3] = {0};
    clearCommandBuffer();
    SendCommandNG(CMD_SET_HF_FIELD_TIMEOUT, too_short, sizeof(too_short));
    CHECK(WaitForResponseTimeout(CMD_SET_HF_FIELD_TIMEOUT, &resp, 1000) && resp.status == PM3_EINVARG,
          "CMD_SET_HF_FIELD_TIMEOUT of 3 bytes refused");

    // RF comes in a later step: an answer, not silence
    clearCommandBuffer();
    SendCommandNG(CMD_LF_ACQ_RAW_ADC, NULL, 0);
    CHECK(WaitForResponseTimeout(CMD_LF_ACQ_RAW_ADC, &resp, 1000) && resp.status == PM3_ENOTIMPL,
          "CMD_LF_ACQ_RAW_ADC answers PM3_ENOTIMPL until sampling exists");

    // The bootrom frames: the client's flasher and old firmware checks still speak them
    clearCommandBuffer();
    SendCommandOLD(CMD_DEVICE_INFO, 0, 0, 0, NULL, 0);
    CHECK(WaitForResponseTimeout(CMD_DEVICE_INFO, &resp, 1000) && !resp.ng
          && (resp.oldarg[0] & DEVICE_INFO_FLAG_OSIMAGE_PRESENT) != 0
          && (resp.oldarg[0] & DEVICE_INFO_FLAG_CURRENT_MODE_OS) != 0
          && (resp.oldarg[0] & (DEVICE_INFO_FLAG_CURRENT_MODE_BOOTROM | DEVICE_INFO_FLAG_UNDERSTANDS_START_FLASH)) == 0,
          "OLD CMD_DEVICE_INFO: OS image running, no bootrom flags");
    clearCommandBuffer();
    SendCommandOLD(CMD_FINISH_WRITE, 0, 0, 0, NULL, 0);
    CHECK(WaitForResponseTimeout(CMD_NACK, &resp, 1000) && !resp.ng, "OLD bootrom command refused with CMD_NACK");

    // data clear: upstream sends CMD_BUFF_CLEAR and expects no reply
    clearCommandBuffer();
    SendCommandNG(CMD_BUFF_CLEAR, NULL, 0);
    ping_bytes(NULL, 0, &resp);
    memset(dest, 0xA5, 256);
    CHECK(download(0, 256, dest, &resp) && terminator_ok(&resp, 256, 0), "download after CMD_BUFF_CLEAR: terminator says 0 valid bytes");
    uint8_t zeros[256] = {0};
    CHECK(memcmp(dest, zeros, sizeof(zeros)) == 0, "download after CMD_BUFF_CLEAR: all zero");

    // The digital domain and the configuration of the FPGA, with the link as
    // bad as this fault mode makes it
    run_scenario(&dev, port, SCENARIO_OK);

    // hw reset
    reset_and_reconnect(&dev, port);
    if (dev != NULL) {
        memset(dest, 0xA5, 256);
        CHECK(download(0, 256, dest, &resp) && terminator_ok(&resp, 256, PM3_BIGBUF_SIZE)
              && ((const pm3_testdata_hdr_t *)dest)->magic == PM3_TESTDATA_MAGIC,
              "after the reset BigBuf holds the test block again");
    }

    // The client ends a session with CMD_QUIT_SESSION and waits for no reply,
    // client/src/proxmark3.c main_loop()
    clearCommandBuffer();
    SendCommandNG(CMD_QUIT_SESSION, NULL, 0);
    CHECK(WaitForTxIdle(100), "CMD_QUIT_SESSION is put on the wire");
    clearCommandBuffer();
    SendCommandNG(CMD_GET_DBGMODE, NULL, 0);
    CHECK(WaitForResponseTimeout(CMD_GET_DBGMODE, &resp, 1000) && resp.status == PM3_SUCCESS,
          "the device answers again after CMD_QUIT_SESSION");

    free(dest);
    return finish(dev);
}
