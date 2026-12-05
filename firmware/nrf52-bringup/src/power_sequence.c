#include "power_sequence.h"

uint8_t rail_mask(enum stage stage)
{
    switch (stage) {
    case CORE_RAMP:
    case AUX_DISCHARGE: return SYS;
    case AUX_RAMP:
    case IO_DISCHARGE: return SYS | AUX;
    case IO_RAMP:
    case DIGITAL_READY: return SYS | AUX | IO;
    default: return 0;
    }
}

static void enter(struct sequence *s, enum stage stage, uint32_t now)
{
    s->stage = stage;
    s->entered_ms = now;
}

static void stop(struct sequence *s, uint32_t now)
{
    if (s->stage == IO_RAMP || s->stage == DIGITAL_READY) {
        enter(s, IO_DISCHARGE, now);
    } else if (s->stage == AUX_RAMP) {
        enter(s, AUX_DISCHARGE, now);
    } else if (s->stage == CORE_RAMP) {
        enter(s, OFF, now);
    }
}

void power_tick(struct sequence *s, uint32_t now, int core_mv, enum request command)
{
    /* Board measurement window. The SAADC result is a supervisory indication;
     * sub-millisecond ripple is characterized separately at the FPGA. */
    bool pg = core_mv >= 970 && core_mv <= 1030;
    uint32_t elapsed = now - s->entered_ms;
    if (command == STOP_DIGITAL && s->stage >= CORE_RAMP && s->stage <= DIGITAL_READY) {
        stop(s, now);
        return;
    }
    if (!pg && s->stage >= AUX_RAMP && s->stage <= DIGITAL_READY) {
        s->error = core_mv < 0 ? ADC_FAULT : PG_LOST;
        stop(s, now);
        return;
    }
    switch (s->stage) {
    case OFF:
        if (command == START_DIGITAL) {
            if (core_mv < 0 || core_mv > 100) {
                s->error = core_mv < 0 ? ADC_FAULT : CORE_PREBIASED;
                break;
            }
            s->consecutive_good = 0;
            s->error = POWER_OK;
            enter(s, CORE_RAMP, now);
        }
        break;
    case CORE_RAMP:
        if (core_mv < 0) {
            s->error = ADC_FAULT;
            enter(s, OFF, now);
        } else if (elapsed >= 40) {
            s->error = PG_TIMEOUT;
            enter(s, OFF, now);
        } else if (elapsed >= 5) {
            s->consecutive_good = pg ? (uint8_t)(s->consecutive_good + 1) : 0;
            if (s->consecutive_good >= 3) enter(s, AUX_RAMP, now);
        }
        break;
    case AUX_RAMP:
        if (elapsed >= 5) enter(s, IO_RAMP, now);
        break;
    case IO_RAMP:
        if (elapsed >= 5) enter(s, DIGITAL_READY, now);
        break;
    case DIGITAL_READY:
        if (elapsed >= 30000) stop(s, now);
        break;
    case IO_DISCHARGE:
        if (elapsed >= 5) enter(s, AUX_DISCHARGE, now);
        break;
    case AUX_DISCHARGE:
        if (elapsed >= 5) enter(s, OFF, now);
        break;
    }
}
