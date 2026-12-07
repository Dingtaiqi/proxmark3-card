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
// usb_cdc_apis for a pm3_transport_t, so armsrc/cmd.c runs unchanged.

#include "usb_cdc_apis.h"
#include "usb_read_ng.h"
#include "pm3_cmd.h"
#include "pm3_transport.h"
#include "pm3_usb.h"

// A frame may be split over several USB packets, the rest gets this long to arrive
#define FRAME_GAP_MS 250

static const pm3_transport_t *g_transport;
static uint8_t g_read_buffer[64];
static uint32_t g_frame_start_ms;
static bool g_in_frame;

static bool frame_gap_open(void) {
    return g_in_frame && (uint32_t)(g_transport->now_ms() - g_frame_start_ms) < FRAME_GAP_MS;
}

static bool link_ready(void) {
    return g_transport->link_ready();
}

// usb_read_ng polls this while a frame is incomplete, wait a little each time
static bool data_ready(void) {
    return g_transport->rx_wait(frame_gap_open() ? 1 : 0);
}

static uint16_t byte_count(void) {
    return g_transport->rx_available();
}

static uint8_t read_fifo(void) {
    return g_transport->rx_byte();
}

static void clear_ready(void) {}

static const usb_read_ng_config_t g_read_config = {
    .is_link_ready = link_ready,
    .is_data_ready = data_ready,
    .get_byte_count = byte_count,
    .read_fifo = read_fifo,
    .clear_ready = clear_ready,
    .buffer = g_read_buffer,
    .buffer_size = sizeof(g_read_buffer),
    .timeout = UINT16_MAX,
};

void pm3_usb_attach(const pm3_transport_t *transport) {
    g_transport = transport;
    usb_read_ng_init(&g_read_config);
}

void usb_disable(void) {
    if (g_transport && g_transport->disable) {
        g_transport->disable();
    }
}

void usb_enable(void) {
    if (g_transport && g_transport->enable) {
        g_transport->enable();
    }
}

bool usb_check(void) {
    return g_transport && g_transport->link_ready();
}

bool usb_poll(void) {
    return usb_check() && g_transport->rx_wait(0);
}

void pm3_usb_wait(uint32_t timeout_ms) {
    g_transport->rx_wait(timeout_ms);
}

uint16_t usb_available_length(void) {
    return usb_poll() ? g_transport->rx_available() : 0;
}

bool usb_poll_validate_length(void) {
    if (usb_read_ng_has_buffered_data()) {
        g_in_frame = true;
        g_frame_start_ms = g_transport->now_ms();
        return true;
    }
    if (!usb_poll()) {
        return false;
    }
    if (g_transport->rx_available() > 0) {
        g_in_frame = true;
        g_frame_start_ms = g_transport->now_ms();
        return true;
    }
    return false;
}

uint32_t usb_read(uint8_t *data, size_t len) {
    g_in_frame = true;
    g_frame_start_ms = g_transport->now_ms();
    uint32_t received = usb_read_ng(data, len);

    while (received < len && usb_check() && frame_gap_open()) {
        received += usb_read_ng(data + received, len - received);
    }
    g_in_frame = false;
    return received;
}

int usb_write(const uint8_t *data, const size_t len) {
    if (len == 0) {
        return PM3_EINVARG;
    }
    if (!usb_check()) {
        return PM3_EIO;
    }
    return g_transport->write(data, len) == 0 ? PM3_SUCCESS : PM3_EIO;
}
