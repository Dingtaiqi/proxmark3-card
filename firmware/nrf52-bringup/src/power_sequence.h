#ifndef PM3_A0_POWER_SEQUENCE_H
#define PM3_A0_POWER_SEQUENCE_H
#include <stdbool.h>
#include <stdint.h>

enum stage { OFF, CORE_RAMP, AUX_RAMP, IO_RAMP, DIGITAL_READY, IO_DISCHARGE, AUX_DISCHARGE };
enum power_error { POWER_OK, PG_TIMEOUT, PG_LOST, CORE_PREBIASED, ADC_FAULT };
enum request { NO_REQUEST, START_DIGITAL, STOP_DIGITAL };
enum rail { SYS = 1, AUX = 2, IO = 4 };
struct sequence {
    enum stage stage;
    enum power_error error;
    uint32_t entered_ms;
    uint8_t consecutive_good;
};
uint8_t rail_mask(enum stage stage);
void power_tick(struct sequence *s, uint32_t now, int core_mv, enum request command);
#endif
