#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include "power_sequence.h"

static void expect(const struct sequence *s, enum stage stage, uint8_t mask)
{
    assert(s->stage == stage);
    assert(rail_mask(s->stage) == mask);
}

static void start(struct sequence *s, uint32_t base)
{
    power_tick(s, base, 0, START_DIGITAL);
    expect(s, CORE_RAMP, SYS);
    for (unsigned i = 1; i <= 7; ++i)
        power_tick(s, base + i, 1000, NO_REQUEST);
    expect(s, AUX_RAMP, SYS | AUX);
    power_tick(s, base + 12, 1000, NO_REQUEST);
    expect(s, IO_RAMP, SYS | AUX | IO);
    power_tick(s, base + 17, 1000, NO_REQUEST);
    expect(s, DIGITAL_READY, SYS | AUX | IO);
}

static void reverse(struct sequence *s, uint32_t t)
{
    expect(s, IO_DISCHARGE, SYS | AUX);
    power_tick(s, t + 4, 0, START_DIGITAL);
    expect(s, IO_DISCHARGE, SYS | AUX);
    power_tick(s, t + 5, 0, NO_REQUEST);
    expect(s, AUX_DISCHARGE, SYS);
    power_tick(s, t + 10, 0, NO_REQUEST);
    expect(s, OFF, 0);
}

int main(void)
{
    struct sequence normal = {0};
    expect(&normal, OFF, 0);
    start(&normal, 0);
    power_tick(&normal, 18, 1000, STOP_DIGITAL);
    reverse(&normal, 18);
    assert(normal.error == POWER_OK);

    struct sequence timeout = {0};
    power_tick(&timeout, 0, 0, START_DIGITAL);
    for (unsigned t = 1; t < 40; ++t) {
        power_tick(&timeout, t, 0, NO_REQUEST);
        expect(&timeout, CORE_RAMP, SYS);
    }
    power_tick(&timeout, 40, 0, NO_REQUEST);
    expect(&timeout, OFF, 0);
    assert(timeout.error == PG_TIMEOUT);
    start(&timeout, 100);
    assert(timeout.error == POWER_OK);

    struct sequence glitch = {0};
    power_tick(&glitch, 0, 0, START_DIGITAL);
    for (unsigned t = 5; t <= 9; ++t)
        power_tick(&glitch, t, t == 7 ? 0 : 1000, NO_REQUEST);
    expect(&glitch, CORE_RAMP, SYS);
    power_tick(&glitch, 10, 1000, NO_REQUEST);
    expect(&glitch, AUX_RAMP, SYS | AUX);
    power_tick(&glitch, 11, 0, NO_REQUEST);
    expect(&glitch, AUX_DISCHARGE, SYS);
    assert(glitch.error == PG_LOST);
    power_tick(&glitch, 16, 0, NO_REQUEST);
    expect(&glitch, OFF, 0);

    struct sequence lost = {0};
    start(&lost, 50);
    power_tick(&lost, 68, 0, NO_REQUEST);
    reverse(&lost, 68);
    assert(lost.error == PG_LOST);

    struct sequence wrap = {0};
    uint32_t base = UINT32_MAX - 8u;
    start(&wrap, base);
    power_tick(&wrap, base + 30016u, 1000, START_DIGITAL);
    expect(&wrap, DIGITAL_READY, SYS | AUX | IO);
    power_tick(&wrap, base + 30017u, 1000, NO_REQUEST);
    reverse(&wrap, base + 30017u);

    struct sequence cancel = {0};
    power_tick(&cancel, 1, 0, START_DIGITAL);
    power_tick(&cancel, 2, 0, STOP_DIGITAL);
    expect(&cancel, OFF, 0);
    struct sequence bad = {0};
    power_tick(&bad, 0, 1000, START_DIGITAL);
    expect(&bad, OFF, 0);
    assert(bad.error == CORE_PREBIASED);
    power_tick(&bad, 1, -5, START_DIGITAL);
    expect(&bad, OFF, 0);
    assert(bad.error == ADC_FAULT);
    power_tick(&bad, 2, 0, START_DIGITAL);
    power_tick(&bad, 3, -5, NO_REQUEST);
    expect(&bad, OFF, 0);
    for (int i = 0; i < 2; ++i) {
        struct sequence out = {0};
        power_tick(&out, 0, 0, START_DIGITAL);
        for (unsigned ms = 1; ms <= 40; ++ms)
            power_tick(&out, ms, i ? 1031 : 969, NO_REQUEST);
        expect(&out, OFF, 0);
        assert(out.error == PG_TIMEOUT);
    }
    struct sequence failed = {0};
    start(&failed, 0);
    power_tick(&failed, 18, -5, NO_REQUEST);
    reverse(&failed, 18);
    assert(failed.error == ADC_FAULT);
    puts("PASS: stuck high, no rise, failed conversion, undervoltage, overvoltage and fault shutdown.");
    puts("PASS: initial masks, ordered power-up, reverse shutdown, missing PG, retry, qualification, loss in AUX and READY, repeated start, time limit, tick wrap, early cancellation.");
    return 0;
}
