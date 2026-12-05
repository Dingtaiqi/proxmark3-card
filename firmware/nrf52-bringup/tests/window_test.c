#include <assert.h>
#include <stdio.h>
#include "../src/adc_window.h"
int main(void){
    struct adc_window w={0};
    assert(adc_window_tick(&w,0,false,true,ADC_ARM,0)==-EAGAIN && !w.active);
    assert(adc_window_tick(&w,0,true,false,ADC_ARM,0)==-EAGAIN);
    assert(adc_window_tick(&w,0,true,true,ADC_ARM,5)==-EINVAL);
    for(unsigned path=0;path<=4;path++){
        uint32_t t=UINT32_MAX-5;
        assert(!adc_window_tick(&w,t,true,true,ADC_ARM,path) && w.active && !w.permit);
        assert(adc_window_tick(&w,t+1,true,true,ADC_ARM,0)==-EBUSY && w.path==path);
        assert(!adc_window_tick(&w,t+9,true,true,0,0) && !w.permit);
        assert(!adc_window_tick(&w,t+10,true,true,0,0) && w.permit);
        assert(!adc_window_tick(&w,t+3999,true,true,0,0) && w.permit);
        assert(!adc_window_tick(&w,t+4000,true,true,0,0) && !w.active && !w.permit);
    }
    for(unsigned mode=0;mode<3;mode++){
        assert(!adc_window_tick(&w,0,true,true,ADC_ARM,0));
        adc_window_tick(&w,15,true,true,0,0);assert(w.permit);
        adc_window_tick(&w,20,mode!=0,mode!=1,mode==2?ADC_STOP:0,0);
        assert(!w.active&&!w.permit);
    }
    puts("PASS analog window: all five paths, power, DONE, warmup, rollover, 4s expiry, stop, cancellation");
}
