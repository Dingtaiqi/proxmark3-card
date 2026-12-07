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
// USB CDC ACM data interface of the board.

#ifndef PM3_CDC_ZEPHYR_H
#define PM3_CDC_ZEPHYR_H

#include <stdint.h>
#include <zephyr/kernel.h>

// SWD watch window while the firmware runs, USB enumerates or not
#define PM3_BENCH_SIGNATURE 0x504D3353 // "S3MP"
#define PM3_USB_STATE_VBUS 1
#define PM3_USB_STATE_CONFIGURED 2

typedef struct {
    uint32_t signature;
    uint32_t usb_state;
    uint32_t usbd_init_result;
    uint32_t usbd_enable_result;
    uint32_t usbd_error;       // last USBD_MSG_UDC_ERROR or USBD_MSG_STACK_ERROR
    uint32_t usbd_error_count;
    uint32_t last_msg;         // last usbd_msg_type
    int32_t gpio_init_result;  // first board GPIO setup error, available through SWD
} pm3_bench_t;

extern volatile pm3_bench_t pm3_bench;

// Brings the interface up, attaches it to the PM3 command handler
int pm3_cdc_start(void);

#endif // PM3_CDC_ZEPHYR_H
