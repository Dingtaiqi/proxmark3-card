#include <zephyr/device.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/drivers/adc.h>
#include <zephyr/drivers/spi.h>
#include <zephyr/kernel.h>
#include <errno.h>
#include "power_sequence.h"
#include "adc_window.h"

/* SWD watch window. The debugger writes only command. */
volatile struct {
    uint32_t signature, command, stage, fault, enabled_rails, core_pg, jedec_id, samples;
    int32_t io_error, core_mv;
} a0_bench = { .signature = 0x41304254 };
enum { READ_FLASH_ID = 3 };
#define PINS DT_PATH(zephyr_user)
static const struct gpio_dt_spec enables[] = {
    GPIO_DT_SPEC_GET(PINS, system_en_gpios), GPIO_DT_SPEC_GET(PINS, aux_en_gpios),
    GPIO_DT_SPEC_GET(PINS, io_en_gpios), GPIO_DT_SPEC_GET(PINS, afe_en_gpios)
};
static const struct adc_dt_spec core_sense = ADC_DT_SPEC_GET(PINS);
static const struct gpio_dt_spec cs = GPIO_DT_SPEC_GET(PINS, flash_cs_gpios);
static const struct device *const flash = DEVICE_DT_GET(DT_NODELABEL(spi1));
static const struct spi_config flash_config = {
    .frequency = 1000000, .operation = SPI_OP_MODE_MASTER | SPI_TRANSFER_MSB | SPI_WORD_SET(8)
};

static const struct gpio_dt_spec adc_permit=GPIO_DT_SPEC_GET(PINS,sam_din_gpios);
static const struct gpio_dt_spec fpga_done=GPIO_DT_SPEC_GET(PINS,fpga_done_gpios);
static const struct gpio_dt_spec mux[]={
    GPIO_DT_SPEC_GET(PINS,muxsel_loraw_gpios), GPIO_DT_SPEC_GET(PINS,muxsel_hiraw_gpios),
    GPIO_DT_SPEC_GET(PINS,muxsel_lopkd_gpios), GPIO_DT_SPEC_GET(PINS,muxsel_hipkd_gpios)
};
/* Set requested_path before command 5; active_path and permit are observed via SWD. */
volatile struct { uint32_t requested_path,active_path,powered,permit,starts; int error; } adc_bench;

static int analog_off(void)
{
    int err=gpio_pin_set_dt(&adc_permit,0);
    k_busy_wait(2);
    for(unsigned i=0;i<ARRAY_SIZE(mux);++i) {
        int rc=gpio_pin_set_dt(&mux[i],0);
        if (!err) err=rc;
    }
    int rc=gpio_pin_set_dt(&enables[3],0);
    adc_bench.powered=0; adc_bench.permit=0; adc_bench.active_path=0;
    return err ? err : rc;
}

static void analog_tick(struct adc_window *w, uint32_t command, bool ready, uint32_t now)
{
    bool was_on=w->active, was_permitted=w->permit;
    int done=gpio_pin_get_dt(&fpga_done);
    int err=adc_window_tick(w,now,ready,done>0,command,adc_bench.requested_path);
    if (command==ADC_ARM || err) adc_bench.error=err;
    if (was_on && !w->active) {
        int rc=analog_off();
        if (rc) adc_bench.error=rc;
        return;
    }
    if (!was_on && w->active) {
        err=gpio_pin_set_dt(&enables[3],1);
        if (!err) {adc_bench.powered=1; ++adc_bench.starts;}
    }
    if (!err && w->permit && !was_permitted) {
        if (w->path) err=gpio_pin_set_dt(&mux[w->path-1],1);
        if (!err) err=gpio_pin_set_dt(&adc_permit,1);
        if (!err) {adc_bench.permit=1; adc_bench.active_path=w->path;}
    }
    if (err && w->active && err!=-EBUSY) {
        (void)analog_off();w->active=false;w->permit=false;adc_bench.error=err;
    }
}
static int read_flash_id(void)
{
    uint8_t tx[] = {0x9f, 0, 0, 0}, rx[sizeof(tx)] = {0};
    struct spi_buf txbuf = {tx, sizeof(tx)}, rxbuf = {rx, sizeof(rx)};
    struct spi_buf_set out = {&txbuf, 1}, in = {&rxbuf, 1};
    int err = gpio_pin_set_dt(&cs, 1);
    if (!err) err = spi_transceive(flash, &flash_config, &out, &in);
    int end = gpio_pin_set_dt(&cs, 0);
    if (err || end) return err ? err : end;
    a0_bench.jedec_id = ((uint32_t)rx[1] << 16) | ((uint32_t)rx[2] << 8) | rx[3];
    return a0_bench.jedec_id == 0xef4016 ? 0 : -ENODEV;
}

static int read_core_mv(bool calibrate)
{
    int16_t raw = 0;
    struct adc_sequence request = {
        .buffer = &raw, .buffer_size = sizeof(raw), .calibrate = calibrate
    };
    int err = adc_sequence_init_dt(&core_sense, &request);
    if (!err) err = adc_read_dt(&core_sense, &request);
    if (err) return err;
    int32_t mv = raw < 0 ? 0 : raw;
    err = adc_raw_to_millivolts_dt(&core_sense, &mv);
    return err ? err : mv;
}

int main(void)
{
    struct sequence state = {0};
    for (unsigned i = 0; i < ARRAY_SIZE(enables); i++) {
        if (gpio_pin_configure_dt(&enables[i], GPIO_OUTPUT_INACTIVE)) {
            a0_bench.io_error = -EIO;
            return 0;
        }
    }
    if (!device_is_ready(flash) || gpio_pin_configure_dt(&cs, GPIO_OUTPUT_INACTIVE)
        || !adc_is_ready_dt(&core_sense) || adc_channel_setup_dt(&core_sense)) {
        a0_bench.io_error = -ENODEV;
        return 0;
    }
    if (gpio_pin_configure_dt(&adc_permit,GPIO_OUTPUT_INACTIVE) ||
        gpio_pin_configure_dt(&fpga_done,GPIO_INPUT)) { a0_bench.io_error=-EIO;return 0; }
    for (unsigned i=0;i<ARRAY_SIZE(mux);++i)
        if (gpio_pin_configure_dt(&mux[i],GPIO_OUTPUT_INACTIVE)) {a0_bench.io_error=-EIO;return 0;}
    struct adc_window window={0};
    bool calibrate = true;
    for (;;) {
        uint32_t command = a0_bench.command;
        if (command) a0_bench.command = 0;
        if (command == READ_FLASH_ID) a0_bench.io_error = read_flash_id();
        int mv = read_core_mv(calibrate);
        if (mv >= 0) calibrate = false;
        else a0_bench.io_error = mv;
        enum request request = command == START_DIGITAL ? START_DIGITAL :
                               command == STOP_DIGITAL ? STOP_DIGITAL : NO_REQUEST;
        uint32_t now=k_uptime_get_32();
        if ((command==DIGITAL_KEEPALIVE || command==ADC_ARM) && state.stage==DIGITAL_READY &&
            mv>=970 && mv<=1030) state.entered_ms=now;
        power_tick(&state,now,mv,request);
        analog_tick(&window,command,state.stage==DIGITAL_READY,now);
        uint8_t mask = rail_mask(state.stage);
        /* Any analog shutdown is completed before the digital rail transitions. */
        for (unsigned i = 0; i < 3; i++) {
            if (gpio_pin_set_dt(&enables[i], (mask >> i) & 1)) {
                (void)analog_off();
                for (int j = 3; j >= 0; j--) (void)gpio_pin_set_dt(&enables[j], 0);
                a0_bench.io_error = -EIO;
                a0_bench.enabled_rails = 0;
                return 0;
            }
        }
        a0_bench.stage = state.stage;
        a0_bench.fault = state.error;
        a0_bench.enabled_rails = mask;
        a0_bench.core_mv = mv;
        a0_bench.core_pg = mv >= 970 && mv <= 1030;
        a0_bench.samples++;
        k_msleep(1);
    }
}
