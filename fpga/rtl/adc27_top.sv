`timescale 1ns/1ps
module adc27_top(input wire CLK27,AFE_PERMIT,input wire [7:0] ADC_D,output wire ADC_CLOCK,
    input wire SPI_SCK,SPI_MOSI,SPI_CS_N,output wire SPI_MISO,
    output wire TX_HF,TX_LF,TXOE1_N,TXOE2_N,TXOE3_N,TXOE4_N,LF_TUNE_EN,LF_TUNE_A0,LF_TUNE_A1);

    wire lfclk,lfsel,lftck,lfcap,lfshift,lfupdate,lftdi,lftdo,lfack,lfrq,lfready,lfon;
    wire [5:0] lfword; wire ready_status,emit_status;
    assign TX_HF=0;assign TXOE1_N=1;assign TXOE4_N=1;
    assign TXOE2_N=~lfon;assign TXOE3_N=~lfon;
    BSCANE2 #(.JTAG_CHAIN(2)) lfscan(.TCK(lftck),.SEL(lfsel),.CAPTURE(lfcap),.SHIFT(lfshift),
        .UPDATE(lfupdate),.TDI(lftdi),.TDO(lftdo),.DRCK(),.RESET(),.RUNTEST(),.TMS());
    lf_jtag lfport(lftck,lfsel,lfcap,lfshift,lfupdate,lftdi,lfack,ready_status,emit_status,AFE_PERMIT,
                   lftdo,lfrq,lfword);
    lf_carrier carrier(lfclk,AFE_PERMIT,lfrq,lfword,lfack,lfready,lfon,TX_LF,
                       {LF_TUNE_A1,LF_TUNE_A0},LF_TUNE_EN,ready_status,emit_status);
    wire ref_clock,fast_raw,fast,fb_raw,fb,locked;
    BUFG lf_reference(.I(ref_clock),.O(lfclk));
    IBUF reference_pad(.I(CLK27),.O(ref_clock));
    MMCME2_BASE #(.CLKIN1_PERIOD(36.873156),.DIVCLK_DIVIDE(1),
       .CLKFBOUT_MULT_F(32.0),.CLKOUT0_DIVIDE_F(4.0),.STARTUP_WAIT("FALSE"))
       mm(.CLKIN1(ref_clock),.CLKFBIN(fb),.CLKFBOUT(fb_raw),.CLKOUT0(fast_raw),
          .LOCKED(locked),.PWRDWN(1'b0),.RST(1'b0));
    BUFG feedback(.I(fb_raw),.O(fb)); BUFG sampling_clock(.I(fast_raw),.O(fast));
    (* ASYNC_REG="TRUE" *) reg [2:0] startup=0;
    always @(posedge fast or negedge locked)
        if (!locked) startup<=0;else startup<={startup[1:0],1'b1};
    (* ASYNC_REG="TRUE" *) reg [2:0] permit_sync=0;
    always @(posedge fast) permit_sync<={permit_sync[1:0],AFE_PERMIT};
    wire bad_capture;
    wire tck,sel,cap,sh,upd,tdi,tdo,accepted,finished,request,drive_high;
    wire [8:0] addr;wire [72:0] data;wire [41:0] settings;
    BSCANE2 #(.JTAG_CHAIN(1)) scan(.TCK(tck),.SEL(sel),.CAPTURE(cap),.SHIFT(sh),
        .UPDATE(upd),.TDI(tdi),.TDO(tdo),.DRCK(),.RESET(),.RUNTEST(),.TMS());
    trace_jtag port(tck,sel,cap,sh,upd,tdi,locked,accepted,finished,permit_sync[2],bad_capture,data,tdo,addr,request,settings);
    adc_capture adc(.fast(fast),.running(startup[2]),.permit(permit_sync[2]),.bad_capture(bad_capture),.adc_d(ADC_D),.request(request),.settings(settings),
        .accepted(accepted),.finished(finished),.drive_high(drive_high),.sample(),.sample_valid(),
        .read_clock(tck),.read_addr(addr),.read_data(data));
    ODDR #(.DDR_CLK_EDGE("SAME_EDGE"),.INIT(1'b0)) forward(.C(fast),.CE(1'b1),
        .D1(drive_high),.D2(drive_high),.Q(ADC_CLOCK),.R(1'b0),.S(1'b0));
    // Digital self-test towards the nRF, rtl/selftest_port.sv. Its own buffer,
    // the capture and its JTAG read-out above are not part of it.
    selftest_port #(.SEED(32'ha5a55a5a)) selftest(.fast(fast),.running(startup[2]),.sck(SPI_SCK),
        .mosi(SPI_MOSI),.cs_n(SPI_CS_N),.miso(SPI_MISO));
endmodule
