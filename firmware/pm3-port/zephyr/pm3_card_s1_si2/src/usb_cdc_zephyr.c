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
// pm3_transport_t over a Zephyr USB CDC ACM instance.

#include <zephyr/device.h>
#include <zephyr/drivers/uart.h>
#include <zephyr/kernel.h>
#include <zephyr/sys/atomic.h>
#include <zephyr/sys/ring_buffer.h>
#include <zephyr/usb/usbd.h>

#include "pm3_cdc_zephyr.h"
#include "pm3_transport.h"
#include "pm3_usb.h"

#ifdef CONFIG_USBD_CDC_ACM_WORKQUEUE
#error "PM3 uses the CDC ACM UART API from its own thread, keep the class on the system workqueue"
#endif

#define STATE_VBUS 0
#define STATE_CONFIGURED 1
// Two frames, the host gets this long to take what is queued
#define TX_RING_SIZE 2048
#define TX_TIMEOUT_MS 1000

// The class moves bytes only from its workqueue, and only while its TX interrupt is enabled
RING_BUF_DECLARE(g_tx_ring, TX_RING_SIZE);
static struct k_spinlock g_tx_lock;
// Host bytes arrived or the class took some away
static K_SEM_DEFINE(g_event_sem, 0, 1);

volatile pm3_bench_t pm3_bench = { .signature = PM3_BENCH_SIGNATURE };

static atomic_t g_usb_state;

static const struct device *const g_cdc = DEVICE_DT_GET(DT_NODELABEL(pm3_cdc_acm));

USBD_DEVICE_DEFINE(pm3_usbd, DEVICE_DT_GET(DT_NODELABEL(zephyr_udc0)), CONFIG_PM3_USB_VID, CONFIG_PM3_USB_PID);
USBD_DESC_LANG_DEFINE(pm3_lang);
USBD_DESC_MANUFACTURER_DEFINE(pm3_mfr, CONFIG_PM3_USB_MANUFACTURER);
USBD_DESC_PRODUCT_DEFINE(pm3_product, CONFIG_PM3_USB_PRODUCT);
USBD_DESC_SERIAL_NUMBER_DEFINE(pm3_serial);
USBD_DESC_CONFIG_DEFINE(pm3_fs_cfg_desc, "PM3 Data");
// The board draws all its power from VBUS
USBD_CONFIGURATION_DEFINE(pm3_fs_config, 0, CONFIG_PM3_USB_MAX_POWER, &pm3_fs_cfg_desc);

static void refresh_state(void) {
    pm3_bench.usb_state = atomic_get(&g_usb_state);
}

static void pm3_usbd_msg_cb(struct usbd_context *const ctx, const struct usbd_msg *msg) {
    pm3_bench.last_msg = msg->type;

    switch (msg->type) {
        case USBD_MSG_VBUS_READY:
            atomic_set_bit(&g_usb_state, STATE_VBUS);
            pm3_bench.usbd_enable_result = usbd_enable(ctx);
            break;
        case USBD_MSG_VBUS_REMOVED:
            usbd_disable(ctx);
            atomic_clear_bit(&g_usb_state, STATE_CONFIGURED);
            atomic_clear_bit(&g_usb_state, STATE_VBUS);
            k_sem_give(&g_event_sem);
            break;
        case USBD_MSG_RESET:
            atomic_clear_bit(&g_usb_state, STATE_CONFIGURED);
            break;
        case USBD_MSG_CONFIGURATION:
            atomic_set_bit(&g_usb_state, STATE_CONFIGURED);
            break;
        case USBD_MSG_UDC_ERROR:
        case USBD_MSG_STACK_ERROR:
            pm3_bench.usbd_error = msg->type;
            pm3_bench.usbd_error_count++;
            break;
        default:
            break;
    }
    refresh_state();
}

static int usbd_setup(void) {
    int err = usbd_add_descriptor(&pm3_usbd, &pm3_lang);

    if (err) {
        return err;
    }
    err = usbd_add_descriptor(&pm3_usbd, &pm3_mfr);
    if (err) {
        return err;
    }
    err = usbd_add_descriptor(&pm3_usbd, &pm3_product);
    if (err) {
        return err;
    }
    err = usbd_add_descriptor(&pm3_usbd, &pm3_serial);
    if (err) {
        return err;
    }
    err = usbd_add_configuration(&pm3_usbd, USBD_SPEED_FS, &pm3_fs_config);
    if (err) {
        return err;
    }
    err = usbd_register_all_classes(&pm3_usbd, USBD_SPEED_FS, 1, NULL);
    if (err) {
        return err;
    }
    // The class code belongs to the interface association descriptor
    usbd_device_set_code_triple(&pm3_usbd, USBD_SPEED_FS, USB_BCC_MISCELLANEOUS, 0x02, 0x01);
    usbd_self_powered(&pm3_usbd, false);
    err = usbd_msg_register_cb(&pm3_usbd, pm3_usbd_msg_cb);
    if (err) {
        return err;
    }
    return usbd_init(&pm3_usbd);
}

static bool cdc_link_ready(void) {
    const atomic_val_t wanted = BIT(STATE_VBUS) | BIT(STATE_CONFIGURED);

    return (atomic_get(&g_usb_state) & wanted) == wanted;
}

// The class only re-arms its OUT endpoint from poll_in, so every burst starts with one
static uint8_t g_rx_ahead;
static bool g_rx_ahead_valid;
static uint8_t g_rx_burst[64];
static uint16_t g_rx_burst_len, g_rx_burst_pos;

static bool cdc_fetch(void) {
    int burst;

    if (uart_poll_in(g_cdc, &g_rx_ahead) != 0) {
        return false;
    }
    burst = uart_fifo_read(g_cdc, g_rx_burst, sizeof(g_rx_burst));
    g_rx_burst_len = burst > 0 ? (uint16_t)burst : 0;
    g_rx_burst_pos = 0;
    g_rx_ahead_valid = true;
    return true;
}

// Host bytes arrived, or the class took some away. The class only accepts
// bytes on its workqueue, so the queue is emptied here.
static void cdc_event(const struct device *dev, void *user_data) {
    static uint8_t chunk[64];

    ARG_UNUSED(user_data);
    k_sem_give(&g_event_sem);

    k_spinlock_key_t key = k_spin_lock(&g_tx_lock);

    (void)uart_irq_update(dev);
    uint32_t space = uart_irq_tx_ready(dev);

    if (space) {
        uint32_t len = ring_buf_get(&g_tx_ring, chunk, MIN(space, (uint32_t)sizeof(chunk)));

        if (len) {
            (void)uart_fifo_fill(dev, chunk, len);
        }
    }
    // TX ready stays raised while the class ring has room, it has to go once the queue is empty
    if (ring_buf_is_empty(&g_tx_ring)) {
        uart_irq_tx_disable(dev);
    }
    k_spin_unlock(&g_tx_lock, key);
}

static bool cdc_rx_wait(uint32_t timeout_ms) {
    int64_t deadline = k_uptime_get() + timeout_ms;

    while (!g_rx_ahead_valid && !cdc_fetch()) {
        int64_t left = deadline - k_uptime_get();

        if (left <= 0) {
            return false;
        }
        k_sem_take(&g_event_sem, K_MSEC(left));
    }
    return true;
}

static uint16_t cdc_rx_available(void) {
    return (uint16_t)(g_rx_burst_len - g_rx_burst_pos) + (g_rx_ahead_valid ? 1 : 0);
}

static uint8_t cdc_rx_byte(void) {
    if (g_rx_ahead_valid) {
        g_rx_ahead_valid = false;
        return g_rx_ahead;
    }
    if (g_rx_burst_pos < g_rx_burst_len) {
        return g_rx_burst[g_rx_burst_pos++];
    }
    return 0;
}

static int cdc_write(const uint8_t *data, size_t len) {
    int64_t deadline = k_uptime_get() + TX_TIMEOUT_MS;

    while (len) {
        if (!cdc_link_ready()) {
            return -1;
        }

        // Enabling the TX interrupt races with cdc_event() disabling it on an empty queue
        k_spinlock_key_t key = k_spin_lock(&g_tx_lock);
        uint32_t queued = ring_buf_put(&g_tx_ring, data, (uint32_t)len);

        if (queued) {
            uart_irq_tx_enable(g_cdc);
        }
        k_spin_unlock(&g_tx_lock, key);

        if (!queued) {
            if (k_uptime_get() > deadline) {
                return -1;
            }
            k_sem_take(&g_event_sem, K_MSEC(10));
            continue;
        }
        data += queued;
        len -= queued;
    }
    return 0;
}

static void cdc_enable(void) {
    // VBUS_READY in the message callback enables the device otherwise
    if (!usbd_can_detect_vbus(&pm3_usbd)) {
        atomic_set_bit(&g_usb_state, STATE_VBUS);
        pm3_bench.usbd_enable_result = usbd_enable(&pm3_usbd);
        refresh_state();
    }
}

static void cdc_disable(void) {
    atomic_clear_bit(&g_usb_state, STATE_CONFIGURED);
    usbd_disable(&pm3_usbd);
    refresh_state();
}

static uint32_t cdc_now_ms(void) {
    return (uint32_t)k_uptime_get();
}

static const pm3_transport_t g_cdc_transport = {
    .link_ready = cdc_link_ready,
    .rx_wait = cdc_rx_wait,
    .rx_available = cdc_rx_available,
    .rx_byte = cdc_rx_byte,
    .write = cdc_write,
    .enable = cdc_enable,
    .disable = cdc_disable,
    .now_ms = cdc_now_ms,
};

int pm3_cdc_start(void) {
    int err;

    if (!device_is_ready(g_cdc)) {
        return -ENODEV;
    }
    // RX stays enabled, it is what gets cdc_event() called at all
    uart_irq_callback_set(g_cdc, cdc_event);
    uart_irq_rx_enable(g_cdc);

    pm3_usb_attach(&g_cdc_transport);

    err = usbd_setup();
    pm3_bench.usbd_init_result = err;
    if (err) {
        return err;
    }
    usb_enable();
    return 0;
}
