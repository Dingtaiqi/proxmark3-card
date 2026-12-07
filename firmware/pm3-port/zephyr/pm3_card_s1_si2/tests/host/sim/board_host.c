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
// The board hooks of the simulated device that need no hardware model. The
// ones that stand for pins and rails are in device_model.c. The sizes are
// those of the nRF52840 on the real board, a reset starts the next
// connection of the device sim instead of the MCU.

#include <setjmp.h>
#include <string.h>

#include "device_model.h"
#include "pm3_board.h"
#include "pm3_core.h"

// Longjmp target of CMD_HARDWARE_RESET, device_sim.c sets it per connection
jmp_buf g_sim_reset;

// Counted since the boot, the harness reads it back through CMD_STATUS
static unsigned g_field_off_count;

int pm3_board_init(void) {
    g_field_off_count = 0;
    device_model_boot();
    return 0;
}

uint32_t pm3_board_chip_id(void) {
    return 0x00052840; // FICR INFO PART of the nRF52840
}

uint32_t pm3_board_flash_size(void) {
    return 1024u * 1024u;
}

uint32_t pm3_board_ram_size(void) {
    return 256u * 1024u;
}

// The size of a firmware image, the loopback has none of its own
uint32_t pm3_board_fw_size(void) {
    return 54u * 1024u;
}

size_t pm3_board_unique_id(uint8_t *out, size_t len) {
    static const uint8_t id[8] = {'P', 'M', '3', 'S', 'I', 'M', '0', '1'};

    if (len > sizeof(id)) {
        len = sizeof(id);
    }
    memcpy(out, id, len);
    return len;
}

void pm3_board_reset(void) {
    longjmp(g_sim_reset, 1);
}

void pm3_board_status(void) {
    pm3_core_log("  Host....... simulated device, field off %u times, scenario %s", g_field_off_count,
                 scenario_name(g_scenario));
    device_model_status();
}

void pm3_board_field_off(void) {
    g_field_off_count++;
}

// The bus to the FPGA: the model of the port of the board answers
int pm3_board_spi_xfer(const uint8_t *tx, uint8_t *rx, size_t len) {
    return g_board == BOARD_SI3 ? fpga_frame_model_xfer(tx, rx, len) : fpga_spi_model_xfer(tx, rx, len);
}
