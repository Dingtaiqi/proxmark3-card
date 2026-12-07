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
// The device side of the board-less loopback: the firmware's protocol core
// behind a TCP socket, for a client built from upstream comms.c and uart
// backend. The frames on the wire are theirs, the commands are the core's.
// --serial COMx puts one end of a virtual serial pair (com0com) in place of
// the socket: the board self-test tool, which takes a COM port and nothing
// else, is tested through the serial backend of the tree this way.
//
// One connection is one boot of the device. CMD_HARDWARE_RESET drops the
// link and boots again, the client has to connect again as with a real one.
//
// The fault modes make the link worse than USB is, loopback_fault.h lists them.
// The scenarios make the hardware fail, loopback_scenario.h lists them; the
// model behind them is in device_model.c. With the link fault "usb_drop" the
// host goes away while the FPGA is configured and the device keeps running:
// the next connection continues that boot instead of starting a new one.
// --permit and --status-lines change what CMD_STATUS tells of the AFE permit
// and of the enable pins, print by print, with the firmware untouched: they
// are for a tool that has to judge one answer of CMD_STATUS on its own. So
// are --pin-fail, a pin whose reading fails, and --mask-or, a mask of the
// enables that disagrees with the pins. --stall and --vanish count from the
// first command of the boot when they name a number after the time.
//
// --board says which FPGA is behind the SPI of the board the sim stands for:
// si2, the default, the self-test port of PM3-Card-S1-SI2; si3, the frame
// port of PM3-Card-SI3 (sim/fpga_frame_model.c) with the digital input of its
// bench. --stimulus drives START_TEST of that FPGA, the pin the firmware holds
// low as AFE_PERMIT: the testbench alone, without it no frame completes.
// --frame-flip OFFSET has one byte of the frame come back wrong on the bus,
// --frame-swap CHUNK has another frame in the store by every read of that chunk,
// and --drop-link CMD[:FROM] closes the link before the FROM-th one of that
// command is answered, once: the host is gone in the middle of whatever it
// was reading, the board runs on. --stimulus-off CMD[:FROM] takes START_TEST
// down from the FROM-th one of that command on: the converter stands still
// from there, and no frame is whole again, whatever is asked of the port.

#include <setjmp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#ifdef _WIN32
#include <winsock2.h>
#include <ws2tcpip.h>
#else
#include <arpa/inet.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <signal.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <unistd.h>
#endif

#include "pm3_board.h"
#include "pm3_core.h"
#include "pm3_power.h"
#include "pm3_si2_cmds.h"
#include "pm3_transport.h"
#include "pm3_usb.h"
#include "crc16.h"
#include "pm3_cmd.h"
#include "loopback_fault.h"
#include "loopback_scenario.h"
#include "device_model.h"
#include "host_time.h"
#include "serial_link.h"

#ifdef _WIN32
typedef SOCKET socket_t;
#define BAD_SOCKET INVALID_SOCKET
#define close_socket closesocket
#else
typedef int socket_t;
#define BAD_SOCKET (-1)
#define close_socket close
#endif

// The device is gone this long after CMD_HARDWARE_RESET, a real one re-enumerates
#define REBOOT_MS 300
// Pause between the two pieces of a command in segment mode, well under the frame gap of the core
#define PACKET_GAP_MS 20
#define PACKET_SPLIT_BYTES 5
// A stage holds what one USB packet would
#define STAGE_BYTES 64
#define COMMAND_MAX_BYTES (sizeof(PacketCommandNGPreamble) + PM3_CMD_DATA_SIZE + sizeof(PacketCommandNGPostamble))
#define RESPONSE_MAX_BYTES (sizeof(PacketResponseNGPreamble) + PM3_CMD_DATA_SIZE + sizeof(PacketResponseNGPostamble))

// Set by pm3_board_reset(), which is CMD_HARDWARE_RESET and does not return
extern jmp_buf g_sim_reset;

// The scenario of the hardware, read by the model
extern scenario_t g_scenario;

static fault_t g_fault;
static socket_t g_peer = BAD_SOCKET;
#ifdef _WIN32
// --serial COMx: this end of a virtual pair, instead of the socket
static const char *g_serial_port;
static serial_link_t *g_serial;
#endif
// --mute: the port is held and nothing answers
static bool g_mute;
// --stall CMD:MS: that command is worked on this long before the device sees
// it, from the g_stall_from-th one of it on
static uint16_t g_stall_cmd;
static uint32_t g_stall_ms;
static unsigned g_stall_from, g_stall_seen;
// --vanish CMD[:FROM]: the sim ends once that command arrived, from the
// g_vanish_from-th one of it on, the board is gone
static uint16_t g_vanish_cmd;
static unsigned g_vanish_from, g_vanish_seen;
// --drop-link CMD[:FROM]: the link closes before the g_drop_from-th one of that
// command is answered, once; the device runs on and the next connection finds
// that boot, as after --link-fault usb_drop
static uint16_t g_drop_cmd;
static unsigned g_drop_from, g_drop_seen;
static bool g_keep_boot;
// --stimulus-off CMD[:FROM]: START_TEST goes low from the g_stimulus_from-th
// one of that command on, the bench stops its digital input
static uint16_t g_stimulus_cmd;
static unsigned g_stimulus_from, g_stimulus_seen;
// --other-board: the version names another board, the bring-up commands are dropped
static bool g_other_board;
// Bytes between the socket and the device: staged ones are what the device reads next
static uint8_t g_stage[STAGE_BYTES];
static size_t g_stage_len, g_stage_pos;
// and these are still waiting, the rest of the command being delivered
static uint8_t g_rest[COMMAND_MAX_BYTES];
static size_t g_rest_len;
// Counters of a boot, for the fault modes
static unsigned g_pings, g_chunks, g_test_drops;
// --trace: every command and reply on stderr
static bool g_trace;
// The host is gone before the reply of a configuration, the boot goes on
static bool g_link_drop;
static bool g_same_boot;

static bool linked(void) {
#ifdef _WIN32
    if (g_serial_port != NULL) {
        return g_serial != NULL;
    }
#endif
    return g_peer != BAD_SOCKET;
}

static void peer_gone(void) {
    if (g_peer != BAD_SOCKET) {
        close_socket(g_peer);
        g_peer = BAD_SOCKET;
    }
#ifdef _WIN32
    if (g_serial != NULL) {
        serial_link_close(g_serial);
        g_serial = NULL;
    }
#endif
    g_stage_len = g_stage_pos = 0;
    g_rest_len = 0;
}

// The next connection: a socket, or the serial port opened again
static bool link_accept(socket_t listener) {
#ifdef _WIN32
    if (g_serial_port != NULL) {
        // The client is not told apart from the port: the sim takes its end
        // as soon as it is free, and waits for bytes
        while ((g_serial = serial_link_open(g_serial_port)) == NULL) {
            host_sleep_ms(100);
        }
        return true;
    }
#else
    (void)listener;
#endif
    g_peer = accept(listener, NULL, NULL);
    return g_peer != BAD_SOCKET;
}

// Moves what fits of the waiting bytes into the stage
static void fill_stage(void) {
    size_t count = MIN(g_rest_len, sizeof(g_stage));

    memcpy(g_stage, g_rest, count);
    memmove(g_rest, g_rest + count, g_rest_len - count);
    g_rest_len -= count;
    g_stage_len = count;
    g_stage_pos = 0;
}

// Waits for the host to send something
static bool wait_readable(uint32_t timeout_ms) {
#ifdef _WIN32
    if (g_serial != NULL) {
        return serial_link_wait(g_serial, timeout_ms);
    }
#endif
    fd_set read_set;
    struct timeval timeout;

    FD_ZERO(&read_set);
    FD_SET(g_peer, &read_set);
    timeout.tv_sec = timeout_ms / 1000;
    timeout.tv_usec = (timeout_ms % 1000) * 1000;
    return select((int)g_peer + 1, &read_set, NULL, NULL, &timeout) > 0;
}

// What the link holds, up to len bytes; below zero when it went away
static int read_bytes(uint8_t *data, size_t len) {
#ifdef _WIN32
    if (g_serial != NULL) {
        return serial_link_read(g_serial, data, len);
    }
#endif
    return recv(g_peer, (char *)data, (int)len, 0);
}

static bool read_exact(uint8_t *data, size_t len) {
    while (len > 0) {
        if (!wait_readable(5000)) {
            peer_gone();
            return false;
        }
        int count = read_bytes(data, len);
        if (count <= 0) { // closed by the peer, or reset
            peer_gone();
            return false;
        }
        data += count;
        len -= (size_t)count;
    }
    return true;
}

// The stream is in sync whenever nothing is staged: the device consumes
// whole frames, and what it must not see is dropped here, on the way.
static bool fetch_command(void) {
    uint8_t frame[COMMAND_MAX_BYTES] __attribute__((aligned(4)));
    uint32_t magic;
    uint16_t cmd;

    if (!read_exact(frame, sizeof(PacketCommandNGPreamble))) {
        return false;
    }
    // Read through the structs of the tree, the way the device does
    const PacketCommandNGPreamble *pre = (const PacketCommandNGPreamble *)frame;
    magic = pre->magic;
    cmd = pre->cmd;

    size_t total = sizeof(PacketCommandOLD); // anything else is a bootrom frame
    if (magic == COMMANDNG_PREAMBLE_MAGIC) {
        total = sizeof(PacketCommandNGPreamble) + pre->length + sizeof(PacketCommandNGPostamble);
    }
    if (g_trace) {
        fprintf(stderr, "device: < %s frame, cmd 0x%04x, %u bytes\n",
                magic == COMMANDNG_PREAMBLE_MAGIC ? "NG" : "OLD", cmd, (unsigned)total);
    }
    if (total > sizeof(frame)) {
        peer_gone();
        return false;
    }
    if (!read_exact(frame + sizeof(PacketCommandNGPreamble), total - sizeof(PacketCommandNGPreamble))) {
        return false;
    }

    if (magic == COMMANDNG_PREAMBLE_MAGIC && cmd == g_vanish_cmd && ++g_vanish_seen >= g_vanish_from) {
        // The board is gone from the port: nothing answers from here on
        printf("device: gone on cmd 0x%04x\n", cmd);
        fflush(stdout);
        exit(0);
    }
    if (magic == COMMANDNG_PREAMBLE_MAGIC && cmd == g_drop_cmd && ++g_drop_seen >= g_drop_from) {
        g_drop_cmd = 0xFFFF; // once
        printf("device: the link goes on cmd 0x%04x, the board runs on\n", cmd);
        fflush(stdout);
        peer_gone();
        g_keep_boot = true;
        return false; // the command never reaches the device
    }
    if (magic == COMMANDNG_PREAMBLE_MAGIC && cmd == g_stimulus_cmd && ++g_stimulus_seen >= g_stimulus_from) {
        // Before the device works on the command: what it asks of the port finds no converter running
        if (g_stimulus_seen == g_stimulus_from) {
            printf("device: START_TEST goes low on cmd 0x%04x, the board runs on\n", cmd);
            fflush(stdout);
        }
        fpga_frame_model_stimulus(false);
    }
    if (magic == COMMANDNG_PREAMBLE_MAGIC && cmd == g_stall_cmd && ++g_stall_seen >= g_stall_from) {
        printf("device: cmd 0x%04x takes %lu ms\n", cmd, (unsigned long)g_stall_ms);
        fflush(stdout);
        host_sleep_ms(g_stall_ms);
    }
    // The firmware of another board: it has none of the bring-up commands
    if (magic == COMMANDNG_PREAMBLE_MAGIC && g_other_board
            && (cmd == CMD_SI2_POWER || cmd == CMD_SI2_FPGA_LOAD || cmd == CMD_SI2_FPGA_TEST || cmd == CMD_SI3_FRAME)) {
        return true;
    }
    if (g_mute) {
        return false; // read and dropped: nothing arrives at the device
    }

    if (magic == COMMANDNG_PREAMBLE_MAGIC && cmd == CMD_PING && ++g_pings == FAULT_PING_INDEX) {
        if (g_fault == FAULT_TRUNCATE) {
            // A valid preamble, half the payload, then nothing
            total = sizeof(PacketCommandNGPreamble) + (total - sizeof(PacketCommandNGPreamble)) / 2;
            if (g_trace) {
                fprintf(stderr, "device: cut to %u bytes\n", (unsigned)total);
            }
        } else if (g_fault == FAULT_BADCRC) {
            // The true CRC complemented: neither the placeholder nor a match.
            // The frame carries it low byte first.
            uint8_t first, second;
            compute_crc(CRC_14443_A, frame, total - sizeof(PacketCommandNGPostamble), &first, &second);
            frame[total - 2] = (uint8_t)(second ^ 0xFF);
            frame[total - 1] = (uint8_t)(first ^ 0xFF);
        }
    }

    if (g_fault == FAULT_SEGMENT && total > PACKET_SPLIT_BYTES) {
        memcpy(g_stage, frame, PACKET_SPLIT_BYTES);
        g_stage_len = PACKET_SPLIT_BYTES;
        memcpy(g_rest, frame + PACKET_SPLIT_BYTES, total - PACKET_SPLIT_BYTES);
        g_rest_len = total - PACKET_SPLIT_BYTES;
    } else {
        memcpy(g_rest, frame, total);
        g_rest_len = total;
        fill_stage();
    }
    g_stage_pos = 0;
    return true;
}

static bool link_ready(void) {
    return linked();
}

static bool rx_wait(uint32_t timeout_ms) {
    if (g_stage_pos < g_stage_len) {
        return true;
    }
    if (!linked()) {
        return false;
    }
    if (g_rest_len > 0) {
        if (g_fault == FAULT_SEGMENT) {
            host_sleep_ms(PACKET_GAP_MS);
        }
        fill_stage();
        return true;
    }
    if (!wait_readable(timeout_ms)) {
        return false;
    }
    return fetch_command();
}

static uint16_t rx_available(void) {
    return (uint16_t)(g_stage_len - g_stage_pos);
}

static uint8_t rx_byte(void) {
    return g_stage[g_stage_pos++];
}

static void link_noop(void) {}

// The model of the FPGA asks for it when the link fault is due
void sim_link_dropped(void) {
    if (g_trace) {
        fprintf(stderr, "device: the host is gone in the middle of a configuration\n");
    }
    peer_gone();
}

// One call per frame
static int link_write(const uint8_t *data, size_t len) {
    uint8_t frame[RESPONSE_MAX_BYTES] __attribute__((aligned(4)));
    uint16_t cmd;

    if (len > sizeof(frame)) {
        return -1;
    }
    memcpy(frame, data, len);

    const PacketResponseNGPreamble *pre = (const PacketResponseNGPreamble *)frame;
    cmd = pre->cmd;
    // The version of another board: its name spelled into the text wherever it
    // stands, the OS line and the board line, the CRC of the frame redone
    if (g_other_board && cmd == CMD_VERSION) {
        bool renamed = false;
        for (size_t pos = 0; pos + sizeof(PM3_BOARD_NAME) <= len; pos++) {
            if (memcmp(frame + pos, PM3_BOARD_NAME, sizeof(PM3_BOARD_NAME) - 1) == 0) {
                frame[pos + sizeof(PM3_BOARD_NAME) - 2] = '9';
                renamed = true;
            }
        }
        if (renamed) {
            uint8_t first, second;
            compute_crc(CRC_14443_A, frame, len - sizeof(PacketResponseNGPostamble), &first, &second);
            frame[len - 2] = second;
            frame[len - 1] = first;
        }
    }
    if (g_trace) {
        fprintf(stderr, "device: > cmd 0x%04x, status %d, %u bytes\n", cmd, pre->status, (unsigned)len);
    }

    if (cmd == CMD_DOWNLOAD_BIGBUF) {
        g_chunks = 0; // the request was answered, the next chunks are a new download
    }
    if (cmd == CMD_DOWNLOADED_BIGBUF && g_fault == FAULT_CORRUPT && ++g_chunks == 2 &&
            len > sizeof(PacketResponseNGPreamble) + sizeof(download_chunk_t) + sizeof(PacketResponseNGPostamble)) {
        // Last byte of the chunk data, so a one byte chunk is hit as well
        frame[len - sizeof(PacketResponseNGPostamble) - 1] ^= 0xFF;
    }

    // The self-test command was worked on, its reply goes missing once per boot
    if (cmd == CMD_SI2_FPGA_TEST && g_fault == FAULT_TEST_DROP && g_test_drops++ == 0) {
        if (g_trace) {
            fprintf(stderr, "device: the reply to CMD_SI2_FPGA_TEST is lost\n");
        }
        return 0;
    }
    size_t piece = g_fault == FAULT_SEGMENT ? 64 : len;
    for (size_t pos = 0; pos < len; pos += piece) {
        if (pos > 0) {
            host_sleep_ms(1);
        }
        size_t count = MIN(len - pos, piece);
        bool sent;
#ifdef _WIN32
        if (g_serial != NULL) {
            sent = serial_link_write(g_serial, frame + pos, count) == 0;
        } else
#endif
        {
            sent = send(g_peer, (const char *)frame + pos, (int)count, 0) == (int)count;
        }
        if (!sent) {
            peer_gone();
            return -1;
        }
    }
    return 0;
}

static const pm3_transport_t g_transport = {
    .link_ready = link_ready,
    .rx_wait = rx_wait,
    .rx_available = rx_available,
    .rx_byte = rx_byte,
    .write = link_write,
    .enable = link_noop,
    .disable = link_noop,
    .now_ms = host_now_ms,
};

// "0x0191:2500" or "401:2500": a command and a time, the time may be left out.
// A third number counts from which one of the command the time holds, 1 is
// the first; left out: every one
static bool command_and_time(const char *text, uint16_t *cmd, uint32_t *ms, unsigned *from) {
    char *end;

    *ms = 0;
    if (from != NULL) {
        *from = 1;
    }
    *cmd = (uint16_t)strtoul(text, &end, 0);
    if (end == text) {
        return false;
    }
    if (*end == ':') {
        *ms = (uint32_t)strtoul(end + 1, &end, 10);
    }
    if (from != NULL && *end == ':') {
        *from = (unsigned)strtoul(end + 1, &end, 10);
        if (*from == 0) {
            return false;
        }
    }
    return *end == '\0';
}

// CMD[:FROM] for the two options without a time: from the FROM-th one of that
// command on, 1 the first. CMD:MS:FROM of the stall syntax is taken too, its
// time ignored
static bool command_and_count(const char *text, uint16_t *cmd, unsigned *from) {
    uint32_t ignored;
    const char *first = strchr(text, ':');

    if (!command_and_time(text, cmd, &ignored, from)) {
        return false;
    }
    if (first != NULL && strchr(first + 1, ':') == NULL) {
        // Two fields: the second is the count, which command_and_time took for a time
        *from = (unsigned)strtoul(first + 1, NULL, 10);
        if (*from == 0) {
            return false;
        }
    }
    return true;
}

static bool parse_arguments(int argc, char **argv, uint16_t *port, const char **ready_file) {
    *port = 18888; // the default port of the client's tcp: transport
    *ready_file = NULL;
    g_fault = FAULT_CLEAN;
    g_trace = false;
    g_link_drop = false;
    g_scenario = SCENARIO_OK;
    g_mute = false;
    g_stall_cmd = 0xFFFF; // no command
    g_stall_ms = 0;
    g_vanish_cmd = 0xFFFE; // no command
    g_vanish_from = 1;
    g_vanish_seen = 0;
    g_other_board = false;
    g_drop_cmd = 0xFFFF; // no command
    g_drop_from = 1;
    g_keep_boot = false;
    g_stimulus_cmd = 0xFFFF; // no command
    g_stimulus_from = 1;
    g_stimulus_seen = 0;
    g_board = BOARD_SI2;
    fpga_frame_model_stimulus(false);
#ifdef _WIN32
    g_serial_port = NULL;
#endif

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--fault") == 0 && i + 1 < argc) {
            int fault = fault_from_name(argv[++i]);
            if (fault < 0) {
                fprintf(stderr, "device: unknown fault mode %s\n", argv[i]);
                return false;
            }
            g_fault = (fault_t)fault;
        } else if (strcmp(argv[i], "--port") == 0 && i + 1 < argc) {
            *port = (uint16_t)strtoul(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--ready-file") == 0 && i + 1 < argc) {
            *ready_file = argv[++i];
        } else if (strcmp(argv[i], "--scenario") == 0 && i + 1 < argc) {
            int scenario = scenario_from_name(argv[++i]);
            if (scenario < 0) {
                fprintf(stderr, "device: unknown scenario %s\n", argv[i]);
                return false;
            }
            g_scenario = (scenario_t)scenario;
        } else if (strcmp(argv[i], "--link-fault") == 0 && i + 1 < argc) {
            if (strcmp(argv[++i], LINK_FAULT_USB_DROP) != 0) {
                fprintf(stderr, "device: unknown link fault %s\n", argv[i]);
                return false;
            }
            g_link_drop = true;
        } else if (strcmp(argv[i], "--trace") == 0) {
            g_trace = true;
        } else if (strcmp(argv[i], "--serial") == 0 && i + 1 < argc) {
#ifdef _WIN32
            g_serial_port = argv[++i];
#else
            fprintf(stderr, "device: --serial is for Windows, a COM port\n");
            return false;
#endif
        } else if (strcmp(argv[i], "--mute") == 0) {
            g_mute = true;
        } else if (strcmp(argv[i], "--stall") == 0 && i + 1 < argc) {
            if (!command_and_time(argv[++i], &g_stall_cmd, &g_stall_ms, &g_stall_from)) {
                fprintf(stderr, "device: --stall takes CMD:MS[:FROM]\n");
                return false;
            }
        } else if (strcmp(argv[i], "--vanish") == 0 && i + 1 < argc) {
            if (!command_and_count(argv[++i], &g_vanish_cmd, &g_vanish_from)) {
                fprintf(stderr, "device: --vanish takes CMD[:FROM]\n");
                return false;
            }
        } else if (strcmp(argv[i], "--other-board") == 0) {
            g_other_board = true;
        } else if (strcmp(argv[i], "--board") == 0 && i + 1 < argc) {
            if (strcmp(argv[i + 1], "si2") == 0) {
                g_board = BOARD_SI2;
            } else if (strcmp(argv[i + 1], "si3") == 0) {
                g_board = BOARD_SI3;
            } else {
                fprintf(stderr, "device: --board takes si2 or si3\n");
                return false;
            }
            i++;
        } else if (strcmp(argv[i], "--stimulus") == 0) {
            fpga_frame_model_stimulus(true);
        } else if (strcmp(argv[i], "--frame-flip") == 0 && i + 1 < argc) {
            char *end;
            unsigned long offset = strtoul(argv[++i], &end, 0);

            if (end == argv[i] || *end != '\0' || offset >= PM3_FPGA_FRAME_BYTES) {
                fprintf(stderr, "device: --frame-flip takes the offset of a byte of the frame, 0 to %u\n", PM3_FPGA_FRAME_BYTES - 1);
                return false;
            }
            fpga_frame_model_flip((uint32_t)offset);
        } else if (strcmp(argv[i], "--frame-swap") == 0 && i + 1 < argc) {
            char *end;
            unsigned long chunk = strtoul(argv[++i], &end, 0);

            if (end == argv[i] || *end != '\0' || chunk >= PM3_FPGA_FRAME_BYTES / PM3_FPGA_SPI_CHUNK_BYTES) {
                fprintf(stderr, "device: --frame-swap takes a chunk of the frame, 0 to %u\n",
                        PM3_FPGA_FRAME_BYTES / PM3_FPGA_SPI_CHUNK_BYTES - 1);
                return false;
            }
            fpga_frame_model_swap((uint32_t)chunk);
        } else if (strcmp(argv[i], "--drop-link") == 0 && i + 1 < argc) {
            if (!command_and_count(argv[++i], &g_drop_cmd, &g_drop_from)) {
                fprintf(stderr, "device: --drop-link takes CMD[:FROM]\n");
                return false;
            }
        } else if (strcmp(argv[i], "--stimulus-off") == 0 && i + 1 < argc) {
            if (!command_and_count(argv[++i], &g_stimulus_cmd, &g_stimulus_from)) {
                fprintf(stderr, "device: --stimulus-off takes CMD[:FROM]\n");
                return false;
            }
        } else if (strcmp(argv[i], "--permit") == 0 && i + 1 < argc) {
            if (!device_model_permit_schedule(argv[++i])) {
                fprintf(stderr, "device: --permit takes 0 and 1 by commas, a final + holds the last one\n");
                return false;
            }
        } else if (strcmp(argv[i], "--status-lines") == 0 && i + 1 < argc) {
            const char *mode = argv[++i];
            if (strcmp(mode, "all") == 0) {
                device_model_status_lines(0);
            } else if (strcmp(mode, "no-afe") == 0) {
                device_model_status_lines(1);
            } else if (strcmp(mode, "half") == 0) {
                device_model_status_lines(2);
            } else if (strcmp(mode, "no-afe-late") == 0) {
                device_model_status_lines(3);
            } else {
                fprintf(stderr, "device: unknown status lines %s\n", mode);
                return false;
            }
        } else if (strcmp(argv[i], "--pin-fail") == 0 && i + 1 < argc) {
            unsigned mask = 0;
            const char *name = argv[++i];
            // sys, aux, io, afe and permit, by commas
            while (*name != '\0') {
                static const struct { const char *name; unsigned bit; } pins[] = {
                    {"sys", PM3_RAIL_SYS}, {"aux", PM3_RAIL_AUX}, {"io", PM3_RAIL_IO}, {"afe", PM3_RAIL_AFE}, {"permit", 0x10},
                };
                size_t p;
                for (p = 0; p < sizeof(pins) / sizeof(pins[0]); p++) {
                    size_t len = strlen(pins[p].name);
                    if (strncmp(name, pins[p].name, len) == 0 && (name[len] == '\0' || name[len] == ',')) {
                        mask |= pins[p].bit;
                        name += len;
                        break;
                    }
                }
                if (p == sizeof(pins) / sizeof(pins[0])) {
                    break;
                }
                if (*name == ',') {
                    name++;
                }
            }
            if (*name != '\0') {
                fprintf(stderr, "device: --pin-fail takes sys, aux, io, afe and permit, by commas\n");
                return false;
            }
            device_model_pin_fail(mask);
        } else if (strcmp(argv[i], "--mask-or") == 0 && i + 1 < argc) {
            char *end;
            unsigned long bits = strtoul(argv[++i], &end, 0);
            if (end == argv[i] || *end != '\0' || bits > 0x0F) {
                fprintf(stderr, "device: --mask-or takes a mask of the enables, 0x00 to 0x0f\n");
                return false;
            }
            device_model_mask_or((unsigned)bits);
        } else {
            fprintf(stderr, "usage: pm3_device_sim [--port N | --serial COMx] [--fault clean|segment|truncate|badcrc|corrupt]"
                            " [--scenario NAME] [--link-fault %s] [--ready-file PATH] [--trace]"
                            " [--mute] [--stall CMD:MS[:FROM]] [--vanish CMD[:FROM]] [--other-board]\n"
                            "       [--permit 0,0,1+] [--status-lines all|no-afe|no-afe-late|half]"
                            " [--pin-fail sys,aux,io,afe,permit] [--mask-or 0xNN]"
                            " [--board si2|si3] [--stimulus] [--frame-flip OFFSET] [--frame-swap CHUNK] [--drop-link CMD[:FROM]]"
                            " [--stimulus-off CMD[:FROM]]\n",
                    LINK_FAULT_USB_DROP);
            return false;
        }
    }
    return true;
}

int main(int argc, char **argv) {
    uint16_t port;
    const char *ready_file;
    socket_t listener = BAD_SOCKET;
    struct sockaddr_in address;
    int one = 1;
    // With a serial port there is no socket, and its end is taken before the
    // ready file says so: a byte the client sends is not lost
    bool serial = false, accepted = false;

    if (!parse_arguments(argc, argv, &port, &ready_file)) {
        return 2;
    }

#ifdef _WIN32
    serial = g_serial_port != NULL;
    if (serial) {
        accepted = link_accept(BAD_SOCKET);
    } else {
        WSADATA sockets;
        if (WSAStartup(MAKEWORD(2, 2), &sockets) != 0) {
            fprintf(stderr, "device: WSAStartup failed\n");
            return 1;
        }
    }
#else
    signal(SIGPIPE, SIG_IGN);
#endif

    if (!serial) {
        listener = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
        memset(&address, 0, sizeof(address));
        address.sin_family = AF_INET;
        address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
        address.sin_port = htons(port);
        if (listener == BAD_SOCKET
                || setsockopt(listener, SOL_SOCKET, SO_REUSEADDR, (const char *)&one, sizeof(one)) != 0
                || bind(listener, (const struct sockaddr *)&address, sizeof(address)) != 0
                || listen(listener, 1) != 0) {
            fprintf(stderr, "device: cannot listen on 127.0.0.1:%u, is another device sim running?\n", port);
            return 1;
        }
    }
    if (ready_file != NULL) {
        FILE *ready = fopen(ready_file, "w");
        if (ready != NULL) {
            fputs("listening", ready);
            fclose(ready);
        }
    }
    if (serial) {
#ifdef _WIN32
        printf("device: on serial port %s, fault %s, scenario %s%s\n", g_serial_port, fault_name(g_fault),
               scenario_name(g_scenario), g_mute ? ", mute" : "");
#endif
    } else {
        printf("device: listening on 127.0.0.1:%u, fault %s, scenario %s%s\n", port, fault_name(g_fault),
               scenario_name(g_scenario), g_link_drop ? ", link fault usb_drop" : "");
    }
    fflush(stdout);

    // volatile: it goes on counting after a longjmp
    for (volatile unsigned boot = 0;; boot++) {
        if (!accepted && !link_accept(listener)) {
            host_sleep_ms(100);
            continue;
        }
        accepted = false;
        if (!serial) {
            setsockopt(g_peer, IPPROTO_TCP, TCP_NODELAY, (const char *)&one, sizeof(one));
        }
        printf("device: boot %u%s\n", boot, serial ? ", serial link" : "");
        fflush(stdout);

        if (setjmp(g_sim_reset) == 0) {
            g_pings = 0;
            g_chunks = 0;
            g_test_drops = 0;
            g_stall_seen = 0;
            g_vanish_seen = 0;
            g_stimulus_seen = 0;
            g_stage_len = g_stage_pos = 0;
            g_rest_len = 0;
            if (!g_same_boot) {
                pm3_board_init();
                if (g_link_drop) {
                    device_model_drop_link_at(4000); // once per boot
                }
                pm3_core_init();
            }
            g_same_boot = false;
            pm3_usb_attach(&g_transport);
            while (linked()) {
                pm3_core_poll();
            }
            // A drop in a configuration leaves the device running, the next
            // connection finds that boot: what a host that closes the port
            // and opens it again sees, VBUS stays. So it is after --drop-link.
            g_same_boot = g_link_drop || g_keep_boot;
            g_keep_boot = false;
        } else {
            // CMD_HARDWARE_RESET: usb_disable() ran, the MCU restarts
            g_same_boot = false;
            peer_gone();
            host_sleep_ms(REBOOT_MS);
        }
        printf("device: link closed\n");
        fflush(stdout);
    }
}
