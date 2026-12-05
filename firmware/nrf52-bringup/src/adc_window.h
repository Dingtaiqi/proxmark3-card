#ifndef SI1_ADC_WINDOW_H
#define SI1_ADC_WINDOW_H
#include <stdbool.h>
#include <stdint.h>
#include <errno.h>
enum { ADC_ARM=5, ADC_STOP=6, DIGITAL_KEEPALIVE=7 };
struct adc_window { unsigned path; bool active, permit; uint32_t since; };
static inline int adc_window_tick(struct adc_window *w,uint32_t now,bool ready,bool done,
                                  unsigned command,unsigned requested_path)
{
    if (w->active && (!ready || !done || command==ADC_STOP || now-w->since>=4000)) {
        w->active=false;w->permit=false;
        return ready && done ? 0 : -ECANCELED;
    }
    if (command==ADC_ARM) {
        if (w->active) return -EBUSY;
        if (!ready || !done) return -EAGAIN;
        if (requested_path>4) return -EINVAL;
        w->since=now;w->path=requested_path;w->permit=false;w->active=true;
    }
    if (w->active && now-w->since>=10) w->permit=true;
    return 0;
}
#endif
