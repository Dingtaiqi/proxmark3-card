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
// The commands every PM3 device answers, whatever its RF hardware is.
// The replies follow PacketReceived() in armsrc/appmain.c.

#include "pm3_core.h"
#include "pm3_board.h"
#include "pm3_bigbuf.h"
#include "pm3_fpga.h"
#include "pm3_power.h"
#include "pm3_fpga_spi.h"
#include "pm3_si2_cmds.h"
#include "pm3_usb.h"

#include "../../../armsrc/cmd.h"
#include "commonutil.h"

#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#define LOG_MAX_TEXT 200
// Nothing to do: sleep until host bytes arrive or this long
#define IDLE_WAIT_MS 100
// uint32_t is unsigned long on some ARM libcs, neither %u nor %lu fits both
#define U32(x) ((unsigned long)(x))

// The frames on the wire have the layout of the structs of pm3_cmd.h. These
// sizes are the ones of GCC, which builds this firmware and the client of the
// tree. A compiler with the MSVC ABI gives the 1-bit bool of the two preambles
// a byte of its own and every NG frame grows by one; tests/host lays the
// header out like GCC for its build.
_Static_assert(sizeof(PacketCommandNGPreamble) == 8, "NG command preamble is 8 bytes on the wire");
_Static_assert(sizeof(PacketResponseNGPreamble) == 10, "NG response preamble is 10 bytes on the wire");
_Static_assert(sizeof(PacketCommandOLD) == 544 && sizeof(PacketResponseOLD) == 544, "OLD frames are 544 bytes on the wire");
_Static_assert(sizeof(capabilities_t) == 18, "CMD_CAPABILITIES carries 18 bytes");

int g_dbglevel = DBG_ERROR;

static uint32_t g_hf_field_timeout_ms;
static pm3_core_stats_t g_stats;
// not on the stack: a whole frame, and the command handlers are already deep
static uint8_t g_dl_chunkbuf[sizeof(download_chunk_t) + DOWNLOAD_CHUNK_MAX];

static void append(char *dst, size_t size, const char *text) {
    size_t used = strlen(dst);
    snprintf(dst + used, size - used, "%.*s", (int)(size - used - 1), text);
}

void pm3_core_log_line(const char *text) {
    struct {
        uint16_t flag;
        uint8_t buf[LOG_MAX_TEXT];
    } PACKED data;

    data.flag = FLAG_LOG;
    size_t len = strlen(text);
    if (len > sizeof(data.buf)) {
        len = sizeof(data.buf);
    }
    memcpy(data.buf, text, len);
    reply_ng(CMD_DEBUG_PRINT_STRING, PM3_SUCCESS, (const uint8_t *)&data, sizeof(data.flag) + len);
}

void pm3_core_log(const char *fmt, ...) {
    char text[LOG_MAX_TEXT + 1];
    va_list ap;

    va_start(ap, fmt);
    vsnprintf(text, sizeof(text), fmt, ap);
    va_end(ap);
    pm3_core_log_line(text);
}

// Same text as FormatVersionInformation() in common/commonutil.c
static void append_version(char *dst, size_t size) {
    const struct version_information_t *v = &g_version_information;

    append(dst, size, "  OS......... ");
    if (v->magic != VERSION_INFORMATION_MAGIC || v->versionversion != 1) {
        append(dst, size, "Missing/Invalid version information\n");
        return;
    }
    if (!v->present) {
        append(dst, size, "Version information not available\n");
        return;
    }
    append(dst, size, v->gitversion);
    if (v->clean == 0) {
        append(dst, size, "-unclean");
    } else if (v->clean == 2) {
        append(dst, size, "-suspect");
    }
    append(dst, size, " ");
    append(dst, size, v->buildtime);
    append(dst, size, " ");
    append(dst, size, v->armsrc);
    append(dst, size, "\n");
}

// The chip id of CMD_VERSION is an AT91 CIDR, lookupChipID() in the client
// decodes it field by field. This MCU has none, so the fields that can state
// a fact get one: the size codes of its RAM and flash, "embedded flash" as
// type. The rest decodes as Unknown. The part number is in the string above
// and in CMD_STATUS.
// Codes as client/src/cmdhw.c reads them, index is the code, content is kB
static const uint32_t sram_kb[16] = {0, 1, 2, 6, 112, 4, 80, 160, 8, 16, 32, 64, 128, 256, 96, 512};
static const uint32_t flash_kb[16] = {0, 8, 16, 32, 0, 64, 0, 128, 0, 256, 512, 0, 1024, 0, 2048, 0};

static uint32_t size_code(const uint32_t *sizes_kb, uint32_t bytes) {
    for (uint32_t code = 1; code < 16; code++) {
        if (sizes_kb[code] * 1024u == bytes) {
            return code;
        }
    }
    return 0; // Unknown
}

static uint32_t version_chip_id(void) {
    // bits 30:28 type, 19:16 SRAM size, 11:8 flash size
    return (2u << 28) | (size_code(sram_kb, pm3_board_ram_size()) << 16) | (size_code(flash_kb, pm3_board_flash_size()) << 8);
}

static void send_version(void) {
    char version_string[PM3_CMD_DATA_SIZE - 12] = {'\0'};
    struct p {
        uint32_t id;
        uint32_t section_size;
        uint32_t versionstr_len;
        char versionstr[PM3_CMD_DATA_SIZE - 12];
    } PACKED payload;

    append(version_string, sizeof(version_string), " [ ARM ]\n");
    append_version(version_string, sizeof(version_string));
#if defined(__clang__)
    append(version_string, sizeof(version_string), "  Compiler... Clang/LLVM " __VERSION__ "\n");
#elif defined(__GNUC__) || defined(__GNUG__)
    append(version_string, sizeof(version_string), "  Compiler... GCC " __VERSION__ "\n");
#endif
    append(version_string, sizeof(version_string),
           "  Board...... " PM3_BOARD_NAME " / " PM3_BOARD_MCU " / " PM3_BOARD_FPGA "\n");

    append(version_string, sizeof(version_string), "\n [ FPGA ] \n");
    append(version_string, sizeof(version_string), "  Device..... " PM3_BOARD_FPGA "\n");
    append(version_string, sizeof(version_string), "  Image...... ");
    append(version_string, sizeof(version_string), pm3_board_fpga_image());
    append(version_string, sizeof(version_string), "\n");

    payload.id = version_chip_id();
    payload.section_size = pm3_board_fw_size();
    payload.versionstr_len = strlen(version_string) + 1;
    memcpy(payload.versionstr, version_string, payload.versionstr_len);

    uint32_t reply_len = 12 + payload.versionstr_len;
    // The flash size follows the string, older clients stop at the string
    if (reply_len + sizeof(uint32_t) <= sizeof(payload)) {
        uint32_t flash_size = pm3_board_flash_size();
        memcpy(payload.versionstr + payload.versionstr_len, &flash_size, sizeof(flash_size));
        reply_len += sizeof(flash_size);
    }

    reply_ng(CMD_VERSION, PM3_SUCCESS, (const uint8_t *)&payload, reply_len);
}

// Only what this firmware was built with, the client refuses the rest
static void send_capabilities(void) {
    capabilities_t capabilities = {0};

    capabilities.version = CAPABILITIES_VERSION;
    capabilities.max_cmd_data_size = reply_ng_max_data_size();
    capabilities.via_fpc = g_reply_via_fpc;
    capabilities.via_usb = g_reply_via_usb;
    capabilities.bigbuf_size = pm3_bigbuf_size();
    capabilities.baudrate = 0; // no real baudrate for USB-CDC

    reply_ng(CMD_CAPABILITIES, PM3_SUCCESS, (const uint8_t *)&capabilities, sizeof(capabilities));
}

static void print_debug_level(void) {
    const char *level = "invalid";

    switch (g_dbglevel) {
        case DBG_NONE:
            level = "off";
            break;
        case DBG_ERROR:
            level = "error";
            break;
        case DBG_INFO:
            level = "info";
            break;
        case DBG_DEBUG:
            level = "debug";
            break;
        case DBG_EXTENDED:
            level = "extended";
            break;
    }
    pm3_core_log("  Debug log level..... %d ( %s )", g_dbglevel, level);
}

static void send_status(void) {
    const struct pm3_power_sequence *power = pm3_power_state();
    uint8_t rails = pm3_power_rail_mask(power->stage);

    pm3_core_log_line("");
    pm3_core_log(" [ %s ]", PM3_BOARD_NAME);
    pm3_core_log("  MCU........ %s", PM3_BOARD_MCU);
    pm3_core_log("  FPGA....... %s, %s", PM3_BOARD_FPGA, pm3_board_fpga_image());
    pm3_core_log("  BigBuf..... %lu bytes, %lu valid", U32(pm3_bigbuf_size()), U32(pm3_bigbuf_valid()));
    // Three different things: what the sequence concluded, which levels it asked
    // the enables for, and what the board reads back and measures right now
    pm3_core_log("  Digital.... stage %s, rails 0x%02x (software); EN pins 0x%02x (read back); CORE_PG %d mV (sampled now), %s",
                 pm3_power_stage_name(power->stage), rails, pm3_board_en_levels(), pm3_board_core_mv(),
                 pm3_power_error_name(power->error));
    pm3_core_log("  Image...... %lu bytes of bitstream%s", U32(pm3_fpga_image_size()),
                 pm3_fpga_image_size() ? "" : ", the firmware was built without one");
    pm3_core_log("  USB........ %s, %lu byte frames", usb_check() ? "connected" : "disconnected", U32(reply_ng_max_data_size()));
    pm3_core_log("  Traffic.... %lu frames in, %lu errors, %lu not implemented, %lu downloads",
                 U32(g_stats.frames_rx), U32(g_stats.rx_errors), U32(g_stats.unknown_cmds), U32(g_stats.downloads));
    pm3_core_log("  HF field timeout... %lu ms", U32(g_hf_field_timeout_ms));
    pm3_board_status();
    print_debug_level();
    pm3_core_log_line("");
    reply_ng(CMD_STATUS, PM3_SUCCESS, NULL, 0);
}

static int reply_download_chunk(uint16_t cmd, uint32_t offset, const uint8_t *data, uint16_t len) {
    download_chunk_t *chunk = (download_chunk_t *)g_dl_chunkbuf;

    chunk->offset = offset;
    if (len && data) {
        memcpy(chunk->data, data, len);
    }
    return reply_ng(cmd, PM3_SUCCESS, g_dl_chunkbuf, sizeof(download_chunk_t) + len);
}

static void download_bigbuf(const PacketCommandNG *packet) {
    download_req_t request;
    uint32_t size = pm3_bigbuf_size();

    if (packet->length < sizeof(request)) {
        reply_ng(CMD_DOWNLOAD_BIGBUF, PM3_EINVARG, NULL, 0);
        return;
    }
    memcpy(&request, packet->data.asBytes, sizeof(request));
    if (request.start_index > size || request.bytes > size - request.start_index) {
        reply_ng(CMD_DOWNLOAD_BIGBUF, PM3_EINVARG, NULL, 0);
        return;
    }

    uint8_t *mem = pm3_bigbuf_addr() + request.start_index;
    const size_t chunk_bytes = reply_ng_max_data_size() - sizeof(download_chunk_t);

    for (uint32_t offset = 0; offset < request.bytes; offset += chunk_bytes) {
        size_t len = MIN((uint64_t)(request.bytes - offset), chunk_bytes);
        if (reply_download_chunk(CMD_DOWNLOADED_BIGBUF, offset, mem + offset, (uint16_t)len) != PM3_SUCCESS) {
            return; // link gone, the terminator would not arrive either
        }
    }

    download_done_t done = {
        .bytes_sent = request.bytes,
        .extra = pm3_bigbuf_valid(),
    };
    reply_ng(CMD_DOWNLOAD_BIGBUF, PM3_SUCCESS, (const uint8_t *)&done, sizeof(done));
}

// The rails settle in tens of milliseconds. A request is answered once the
// digital domain is up or down again; this bounds the wait if neither happens.
#define POWER_SETTLE_MS 200
#define POWER_TICK_MS 2

static void si2_power(const PacketCommandNG *packet) {
    enum pm3_power_request request = PM3_POWER_NO_REQUEST;

    if (packet->length == 1 && packet->data.asBytes[0] == 1) {
        request = PM3_POWER_START;
    } else if (packet->length == 1 && packet->data.asBytes[0] == 0) {
        request = PM3_POWER_STOP;
    } else if (packet->length != 0) {
        reply_ng(CMD_SI2_POWER, PM3_EINVARG, NULL, 0);
        return;
    }

    uint32_t start = pm3_board_now_ms();
    pm3_power_service(start, request);
    for (uint32_t waited = 0; pm3_power_active() && !pm3_power_ready(); waited += POWER_TICK_MS) {
        if (waited >= POWER_SETTLE_MS) {
            break;
        }
        pm3_board_sleep_ms(POWER_TICK_MS);
        pm3_power_service(pm3_board_now_ms(), PM3_POWER_NO_REQUEST);
    }

    const struct pm3_power_sequence *power = pm3_power_state();
    pm3_si2_power_t state = {
        .stage = (uint8_t)power->stage,
        .rails = pm3_power_rail_mask(power->stage),
        .pins = pm3_board_en_levels(),
        // Read again now: the sequence took its last one before the rails moved
        .core_mv = (int16_t)pm3_board_core_mv(),
        .elapsed_ms = (uint16_t)(pm3_board_now_ms() - start),
    };
    // The status says whether the sequence ended where the request wanted it:
    // on for a start, off for a stop or a plain report. The reason keeps the
    // last error of the sequence, also after a stop that cleaned up after it.
    bool there = power->stage == (request == PM3_POWER_START ? PM3_POWER_READY : PM3_POWER_OFF);
    int status = there ? PM3_SUCCESS
                 : power->error == PM3_POWER_PG_TIMEOUT || power->error == PM3_POWER_OK ? PM3_ETIMEOUT
                 : PM3_EIO;
    reply_reason(CMD_SI2_POWER, status, (int8_t)power->error, (const uint8_t *)&state, sizeof(state));
    char core[24];
    if (state.core_mv < 0) {
        snprintf(core, sizeof(core), "error %d", state.core_mv);
    } else {
        snprintf(core, sizeof(core), "%d mV", state.core_mv);
    }
    pm3_core_log("  power...... stage %s, rails 0x%02x (software), EN pins 0x%02x (read back), CORE_PG %s (sampled), %lu ms, %s",
                 pm3_power_stage_name(power->stage), state.rails, state.pins, core, U32(state.elapsed_ms),
                 pm3_power_error_name(power->error));
}

static void si2_fpga_load(void) {
    pm3_fpga_result_t result;
    enum pm3_fpga_error error = pm3_fpga_load(&result);
    int status = error == PM3_FPGA_OK ? PM3_SUCCESS
                 : error == PM3_FPGA_NO_IMAGE ? PM3_ENOTIMPL
                 : error == PM3_FPGA_NOT_POWERED || error == PM3_FPGA_BAD_IMAGE ? PM3_EINVARG
                 : error == PM3_FPGA_INIT_TIMEOUT || error == PM3_FPGA_DONE_TIMEOUT ? PM3_ETIMEOUT
                 : PM3_EIO;

    pm3_si2_fpga_t reply = {
        .bytes_sent = result.bytes_sent,
        .elapsed_ms = result.elapsed_ms,
        .init = result.init,
        .done = result.done,
    };
    reply_reason(CMD_SI2_FPGA_LOAD, status, (int8_t)error, (const uint8_t *)&reply, sizeof(reply));
    pm3_core_log("  fpga....... %s, %lu bytes in %lu ms, INIT_B %u, DONE %u",
                 pm3_fpga_error_name(error), U32(result.bytes_sent), U32(result.elapsed_ms), result.init, result.done);
}

static const char *fpga_test_error_name(enum pm3_fpga_test_error error) {
    static const char *const names[] = {
        "ok", "digital domain not ready", "bad request",
        "no self-test port answering", "clock not stable", "fill refused", "fill never ended",
        "outside the buffer", "reply does not match the request", "no burst completed",
    };

    return (unsigned)error < sizeof(names) / sizeof(names[0]) ? names[error] : "?";
}

static void si2_fpga_test(const PacketCommandNG *packet) {
    pm3_si2_fpga_test_req_t request = {0};
    enum pm3_fpga_spi_result result = FPGA_SPI_OK;
    enum pm3_fpga_test_error error = PM3_FPGA_TEST_OK;
    pm3_fpga_spi_status_t port = {0};
    uint8_t flags = 0;
    uint32_t start = pm3_board_now_ms();

    if (packet->length == sizeof(request)) {
        memcpy(&request, packet->data.asBytes, sizeof(request));
    }
    if (packet->length != sizeof(request) || request.op > PM3_FPGA_TEST_FILL_READ || request.reserved != 0) {
        error = PM3_FPGA_TEST_BAD_ARG;
    }
    bool read = request.op != PM3_FPGA_TEST_STATUS;

    if (error == PM3_FPGA_TEST_OK && read &&
        (request.length == 0 || request.offset > PM3_FPGA_SPI_BUFFER_BYTES ||
         request.length > PM3_FPGA_SPI_BUFFER_BYTES - request.offset)) {
        error = PM3_FPGA_TEST_BAD_ARG;
    }
    // The digital domain comes up on its own request, this one only reads from it
    if (error == PM3_FPGA_TEST_OK && !pm3_power_ready()) {
        error = PM3_FPGA_TEST_NOT_POWERED;
    }
    if (error == PM3_FPGA_TEST_OK) {
        result = request.op == PM3_FPGA_TEST_FILL_READ ? fpga_spi_fill(&port) : fpga_spi_status(&port);
        // Without a completed burst the buffer is nothing of the test source
        if (result == FPGA_SPI_OK && read && !(port.status & PM3_FPGA_SPI_ST_HAS_DATA)) {
            error = PM3_FPGA_TEST_NO_DATA;
        } else if (result == FPGA_SPI_OK && read) {
            result = fpga_spi_read_raw(request.offset, request.length, pm3_bigbuf_addr(), &port.fill_count, &flags);
            if (result == FPGA_SPI_OK || result == FPGA_SPI_RANGE) {
                // What the port gave, zeros included, is what gets downloaded
                pm3_bigbuf_set_valid(request.length);
            }
        }
        if (result != FPGA_SPI_OK) {
            error = (enum pm3_fpga_test_error)(result + PM3_FPGA_TEST_NO_ANSWER - FPGA_SPI_NO_ANSWER);
        }
    }

    int status = error == PM3_FPGA_TEST_OK ? PM3_SUCCESS
                 : error == PM3_FPGA_TEST_TIMEOUT ? PM3_ETIMEOUT
                 : error == PM3_FPGA_TEST_NOT_POWERED || error == PM3_FPGA_TEST_BAD_ARG ||
                           error == PM3_FPGA_TEST_RANGE ? PM3_EINVARG
                                                        : PM3_EIO;
    bool in_bigbuf = error == PM3_FPGA_TEST_OK || error == PM3_FPGA_TEST_RANGE;

    pm3_si2_fpga_test_t reply = {
        .op = request.op,
        .status = port.status,
        .fill_count = port.fill_count,
        .flags = flags,
        .offset = request.offset,
        .length = in_bigbuf ? request.length : 0,
        .elapsed_ms = (uint16_t)(pm3_board_now_ms() - start),
    };
    reply_reason(CMD_SI2_FPGA_TEST, status, (int8_t)error, (const uint8_t *)&reply, sizeof(reply));
    pm3_core_log("  fpga test.. %s, op %u, status 0x%02x, burst %u, flags 0x%02x, %u bytes from %u, %lu ms",
                 fpga_test_error_name(error), reply.op, reply.status, reply.fill_count,
                 reply.flags, reply.length, reply.offset, U32(reply.elapsed_ms));
}

static const char *frame_error_name(enum pm3_frame_error error) {
    static const char *const names[] = {
        "ok", "digital domain not ready", "bad request",
        "no port answering", "clock not stable", "capture refused", "no whole frame in the wait",
        "outside the frame", "reply does not match the request", "a version the firmware does not know",
        "a buffer that does not go with the version", "transfer ended early", "no whole frame in the port",
        "frame changed during the read",
    };

    return (unsigned)error < sizeof(names) / sizeof(names[0]) ? names[error] : "?";
}

// CMD_SI3_FRAME: the frame port of PM3-Card-SI3. The port is read from the wire
// first: the self-test port of SI2 answers to the same call, and then says its
// own version. A read that did not deliver every chunk of one frame leaves
// nothing in BigBuf for a download: no pieces of two frames ever go for a frame.
// What a request left in the frame area of BigBuf is its read and zeros after
// it, nothing else: the download of BigBuf goes by the size of the buffer, as it
// does for the board of SI2, so a frame read before is not handed out under a
// count of 0 valid bytes, and not after a read shorter than it
static void si3_frame(const PacketCommandNG *packet) {
    pm3_frame_req_t request = {0};
    enum pm3_fpga_spi_result result = FPGA_SPI_OK;
    enum pm3_frame_error error = PM3_FRAME_OK;
    pm3_fpga_port_t port = {0};
    uint32_t capture_us = 0, read_us = 0;

    if (packet->length == sizeof(request)) {
        memcpy(&request, packet->data.asBytes, sizeof(request));
    }
    if (packet->length != sizeof(request) || request.op > PM3_FRAME_CAPTURE_READ || request.reserved != 0) {
        error = PM3_FRAME_BAD_ARG;
    }
    bool read = request.op == PM3_FRAME_READ || request.op == PM3_FRAME_CAPTURE_READ;
    bool capture = request.op == PM3_FRAME_CAPTURE || request.op == PM3_FRAME_CAPTURE_READ;

    if (error == PM3_FRAME_OK && read &&
        (request.length == 0 || request.offset > PM3_FPGA_FRAME_BYTES ||
         request.length > PM3_FPGA_FRAME_BYTES - request.offset)) {
        error = PM3_FRAME_BAD_ARG;
    }
    // The digital domain comes up on its own request, this one only reads from it
    if (error == PM3_FRAME_OK && !pm3_power_ready()) {
        error = PM3_FRAME_NOT_POWERED;
    }
    if (error == PM3_FRAME_OK) {
        result = fpga_spi_port(&port);
        // The port of SI2, or one of another version: the command is not for it.
        // Nothing reaches that port, and BigBuf is left as it is
        if (result == FPGA_SPI_OK && request.op != PM3_FRAME_STATUS && port.version != PM3_FPGA_FRAME_VERSION) {
            result = FPGA_SPI_VERSION;
        } else if (result == FPGA_SPI_OK) {
            if (capture) {
                result = fpga_spi_frame_capture(&port, &capture_us);
            }
            if (result == FPGA_SPI_OK && request.op == PM3_FRAME_CANCEL) {
                result = fpga_spi_frame_cancel(&port);
            }
            if (result == FPGA_SPI_OK && read) {
                result = fpga_spi_frame_read_all(request.offset, request.length, pm3_bigbuf_addr(), &port, &read_us);
            }
            if (request.op != PM3_FRAME_STATUS) {
                // What is in BigBuf counts as a frame only when the whole request was read
                uint32_t keep = result == FPGA_SPI_OK && read ? request.length : 0;

                memset(pm3_bigbuf_addr() + keep, 0, PM3_FPGA_FRAME_BYTES - keep);
                pm3_bigbuf_set_valid(keep);
            }
        }
        if (result != FPGA_SPI_OK) {
            error = (enum pm3_frame_error)(result + PM3_FRAME_NO_ANSWER - FPGA_SPI_NO_ANSWER);
        }
    }

    int status = error == PM3_FRAME_OK ? PM3_SUCCESS
                 : error == PM3_FRAME_TIMEOUT ? PM3_ETIMEOUT
                 : error == PM3_FRAME_NOT_POWERED || error == PM3_FRAME_BAD_ARG || error == PM3_FRAME_RANGE ? PM3_EINVARG
                                                                                                               : PM3_EIO;
    pm3_frame_t reply = {
        .op = request.op,
        .status = port.status,
        .frame_count = port.count,
        .flags = port.flags,
        .version = port.version,
        .capacity = port.bytes,
        .offset = request.offset,
        .length = error == PM3_FRAME_OK && read ? request.length : 0,
        .chunk = PM3_FPGA_SPI_CHUNK_BYTES,
        .sample_msps = PM3_FRAME_SAMPLE_MSPS,
        .capture_us = capture_us,
        .read_us = read_us,
    };
    reply_reason(CMD_SI3_FRAME, status, (int8_t)error, (const uint8_t *)&reply, sizeof(reply));
    pm3_core_log("  frame...... %s, op %u, port version %u, %u bytes, status 0x%02x, frame %u, flags 0x%02x, %u bytes from %u,"
                 " capture %lu us, read %lu us",
                 frame_error_name(error), reply.op, reply.version, reply.capacity, reply.status, reply.frame_count, reply.flags,
                 reply.length, reply.offset, U32(reply.capture_us), U32(reply.read_us));
}

static void packet_received(PacketCommandNG *packet) {
    g_stats.last_cmd = packet->cmd;

    switch (packet->cmd) {
        case CMD_PING: {
            reply_ng(CMD_PING, PM3_SUCCESS, packet->data.asBytes, packet->length);
            break;
        }
        case CMD_CAPABILITIES: {
            send_capabilities();
            break;
        }
        case CMD_VERSION: {
            send_version();
            break;
        }
        case CMD_MAIN_CHIP_UNIQUEID: {
            uint8_t uid[16];
            size_t size = pm3_board_unique_id(uid, sizeof(uid));

            reply_ng(CMD_MAIN_CHIP_UNIQUEID, PM3_SUCCESS, uid, size);
            break;
        }
        case CMD_DOWNLOAD_BIGBUF: {
            g_stats.downloads++;
            download_bigbuf(packet);
            break;
        }
        case CMD_BUFF_CLEAR: {
            pm3_bigbuf_clear();
            break;
        }
        case CMD_STATUS: {
            send_status();
            break;
        }
        case CMD_BREAK_LOOP: {
            break;
        }
        case CMD_SET_DBGMODE: {
            if (packet->length < 1) {
                reply_ng(CMD_SET_DBGMODE, PM3_EINVARG, NULL, 0);
                break;
            }
            g_dbglevel = packet->data.asBytes[0];
            if (packet->length == 1 || packet->data.asBytes[1] != 0) {
                print_debug_level();
            }
            reply_ng(CMD_SET_DBGMODE, PM3_SUCCESS, NULL, 0);
            break;
        }
        case CMD_GET_DBGMODE: {
            reply_ng(CMD_GET_DBGMODE, PM3_SUCCESS, (const uint8_t *)&g_dbglevel, 1);
            break;
        }
        case CMD_SET_HF_FIELD_TIMEOUT: {
            if (packet->length != sizeof(uint32_t)) {
                reply_ng(CMD_SET_HF_FIELD_TIMEOUT, PM3_EINVARG, NULL, 0);
                break;
            }
            memcpy(&g_hf_field_timeout_ms, packet->data.asBytes, sizeof(g_hf_field_timeout_ms));
            reply_ng(CMD_SET_HF_FIELD_TIMEOUT, PM3_SUCCESS, NULL, 0);
            break;
        }
        case CMD_HF_DROPFIELD: {
            pm3_board_field_off();
            break;
        }
        case CMD_QUIT_SESSION: {
            g_reply_via_fpc = false;
            g_reply_via_usb = false;
            break;
        }
        case CMD_HARDWARE_RESET: {
            // Transmitters stop while the permit pin still has a driver, a reset lets it float
            pm3_board_field_off();
            usb_disable();
            pm3_board_reset();
            break;
        }
        case CMD_DEVICE_INFO: {
            uint32_t dev_info = DEVICE_INFO_FLAG_OSIMAGE_PRESENT | DEVICE_INFO_FLAG_CURRENT_MODE_OS;
            reply_old(CMD_DEVICE_INFO, dev_info, 0, 0, NULL, 0);
            break;
        }
        case CMD_SI2_POWER: {
            si2_power(packet);
            break;
        }
        case CMD_SI2_FPGA_LOAD: {
            si2_fpga_load();
            break;
        }
        case CMD_SI2_FPGA_TEST: {
            si2_fpga_test(packet);
            break;
        }
        case CMD_SI3_FRAME: {
            si3_frame(packet);
            break;
        }
        default: {
            g_stats.unknown_cmds++;
            if (packet->ng) {
                if (g_dbglevel >= DBG_INFO) {
                    pm3_core_log("  Cmd 0x%04x not implemented, %u bytes", packet->cmd, packet->length);
                }
                reply_ng(packet->cmd, PM3_ENOTIMPL, NULL, 0);
            } else {
                // Old frames are the bootloader protocol, it refuses with CMD_NACK
                reply_old(CMD_NACK, 0, 0, 0, NULL, 0);
            }
            break;
        }
    }
}

void pm3_core_init(void) {
    g_dbglevel = DBG_ERROR;
    g_hf_field_timeout_ms = 0;
    memset(&g_stats, 0, sizeof(g_stats));
    pm3_bigbuf_load_testblock();
}

void pm3_core_poll(void) {
    // Rails on their way up or down want readings, and the digital domain
    // holds only as long as the sequence says so
    bool powering = pm3_power_active();
    if (powering) {
        pm3_power_service(pm3_board_now_ms(), PM3_POWER_NO_REQUEST);
    }

    // receive_ng() waits for the rest of a frame, not for a new one
    if (!usb_poll_validate_length()) {
        pm3_usb_wait(powering ? POWER_TICK_MS : IDLE_WAIT_MS);
        return;
    }

    PacketCommandNG rx;
    int ret = receive_ng(&rx);
    if (ret != PM3_SUCCESS) {
        g_stats.rx_errors++;
        pm3_core_log("Error in frame reception: %d", ret);
        return;
    }
    g_stats.frames_rx++;
    packet_received(&rx);
}

const pm3_core_stats_t *pm3_core_stats(void) {
    return &g_stats;
}
