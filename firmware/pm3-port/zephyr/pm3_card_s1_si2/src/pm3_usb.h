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
// The usb_cdc_apis of armsrc, on a pm3_transport_t.

#ifndef PM3_USB_H
#define PM3_USB_H

#include "usb_cdc_apis.h"
#include "pm3_transport.h"

void pm3_usb_attach(const pm3_transport_t *transport);
// Waits for host bytes or the timeout
void pm3_usb_wait(uint32_t timeout_ms);

#endif // PM3_USB_H
