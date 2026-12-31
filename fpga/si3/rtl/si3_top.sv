`timescale 1ns/1ps
// PM3-Card-SI3 (R9B): the 40 MS/s path of the board behind the SPI of the
// nRF: one frame of 16384 bytes, and the continuous receive path, for the
// first board. A design of its own next to adc27_top, the capture of SI2:
// nothing of the trace, the LF carrier or the JTAG read-out is in it.
//   * ADC_REF40 (H11), the 80 MHz oscillator X4, clocks the capture: it makes
//     the clock of the converter (ADC_CLOCK, D4) and, back from the latch U3,
//     the clock the frame is written with (ADC_RETURN, H2);
//   * CLK27 (G11), the 27.12 MHz crystal X1, is multiplied to 216.96 MHz, the
//     clock of the port; the port runs three clocks of the fast clock after
//     the lock of the MMCM;
//   * START_TEST (D13, SAM_DIN in the netlist of the board, P1.00 of the nRF
//     behind R78) has to be high for the clock of the converter to run, for
//     a frame or for the stream;
//   * the transmitters stay off whatever the port does: TX_HF and TX_LF low,
//     the four TXOE_N high, the LF tuning switch U19 disabled.
// The frame is the capture front, the store and the frame port, as before. The
// continuous path takes the same samples (`sample_valid` and `sampled`) into
// the decimator of si3_iq_dsp.sv and the buffer of si3_stream_buffer.sv, and
// has its commands in si3_stream_port.sv, on the lines of the same port. The
// clock of the converter runs for a frame request or while the stream makes
// pairs; the frame is written only for its own request, and a STOP leaves the
// clock off again with what is in the buffer still there to be read.
module si3_top #(parameter [7:0] VERSION=8'h02)(
    input wire CLK27,ADC_REF40,ADC_RETURN,START_TEST,input wire [7:0] ADC_D,output wire ADC_CLOCK,
    input wire SPI_SCK,SPI_MOSI,SPI_CS_N,output wire SPI_MISO,
    output wire TX_HF,TX_LF,output wire [3:0] TXOE_N,
    output wire LF_TUNE_EN,LF_TUNE_A0,LF_TUNE_A1);
    assign TX_HF=1'b0;
    assign TX_LF=1'b0;
    assign TXOE_N=4'b1111;
    assign LF_TUNE_EN=1'b0;
    assign LF_TUNE_A0=1'b0;
    assign LF_TUNE_A1=1'b0;

    wire ref_clock,fast_raw,fast,fb_raw,fb,locked;
    IBUF reference_pad(.I(CLK27),.O(ref_clock));
    MMCME2_BASE #(.CLKIN1_PERIOD(36.873156),.DIVCLK_DIVIDE(1),
       .CLKFBOUT_MULT_F(32.0),.CLKOUT0_DIVIDE_F(4.0),.STARTUP_WAIT("FALSE"))
       mm(.CLKIN1(ref_clock),.CLKFBIN(fb),.CLKFBOUT(fb_raw),.CLKOUT0(fast_raw),
          .CLKFBOUTB(),.CLKOUT0B(),.CLKOUT1(),.CLKOUT1B(),.CLKOUT2(),.CLKOUT2B(),
          .CLKOUT3(),.CLKOUT3B(),.CLKOUT4(),.CLKOUT5(),.CLKOUT6(),
          .LOCKED(locked),.PWRDWN(1'b0),.RST(1'b0));
    BUFG feedback(.I(fb_raw),.O(fb));BUFG port_clock(.I(fast_raw),.O(fast));
    (* ASYNC_REG="TRUE" *) reg [2:0] startup=0;
    always @(posedge fast or negedge locked)
        if (!locked) startup<=0;else startup<={startup[1:0],1'b1};

    wire frozen,want;
    wire [7:0] frame_count,frame_data;
    wire [13:0] read_addr;
    wire wr_clk,wr_ready,wr_en,sample_valid;
    wire [13:0] wr_addr;
    wire [7:0] wr_data;
    // The continuous path
    wire stream_on,stream_go,stream_epoch,stream_iq,stream_inc,stream_max;
    wire [24:0] freed_gray;
    wire [31:0] written_gray,dropped_gray;
    wire [15:0] stops_gray;
    wire [7:0] session_gray;
    wire stream_beat,stream_overrun,stream_wr_en;
    wire [13:0] stream_wr_addr,stream_rd_addr;
    wire [8:0] stream_wr_data,stream_rd_data;
    // The lines of the port as synchronized, and the reply of the stream
    wire synced,sck_rise,sck_fall,mosi_synced;
    // The stream asks for the clock of the converter while it is on and going.
    // It goes to the synchronizer of the capture from a register of the clock
    // of the port: nothing combinational stands before a synchronizer
    reg stream_clock=0;
    always @(posedge fast) stream_clock<=stream_on&&stream_go;
    // The reply of the stream port to the output register of the frame port
    wire stream_own,stream_bit;

    si3_frame_capture #(.WARMUP(16)) capture(
        .adc_ref(ADC_REF40),.adc_return(ADC_RETURN),.adc_d(ADC_D),.enable(START_TEST),
        .fast(fast),.want(want),.clock_req(stream_clock),.frame_count(frame_count),.frozen(frozen),.adc_clock(ADC_CLOCK),
        .wr_clk(wr_clk),.wr_ready(wr_ready),.wr_en(wr_en),.wr_addr(wr_addr),.wr_data(wr_data),
        .sample_valid(sample_valid));
    si3_frame_store #(.ADDR_BITS(14)) store(
        .wr_clk(wr_clk),.wr_en(wr_en),.wr_addr(wr_addr),.wr_data(wr_data),
        .rd_clk(fast),.rd_addr(read_addr),.rd_data(frame_data));
    si3_stream_producer producer(
        .rclock(wr_clk),.sample_valid(sample_valid),.code(wr_data),
        .on(stream_on),.go(stream_go),.epoch(stream_epoch),
        .mode_iq(stream_iq),.mode_inc(stream_inc),.mode_max(stream_max),
        .freed_gray(freed_gray),
        .written_gray(written_gray),.dropped_gray(dropped_gray),.stops_gray(stops_gray),.session_gray(session_gray),
        .beat(stream_beat),.overrun(stream_overrun),
        .wr_en(stream_wr_en),.wr_addr(stream_wr_addr),.wr_data(stream_wr_data));
    si3_stream_buffer buffer(
        .wr_clk(wr_clk),.wr_en(stream_wr_en),.wr_addr(stream_wr_addr),.wr_data(stream_wr_data),
        .rd_clk(fast),.rd_addr(stream_rd_addr),.rd_data(stream_rd_data));
    si3_stream_port stream_port(
        .fast(fast),.running(startup[2]),
        .selected(synced),.sck_rise(sck_rise),.sck_fall(sck_fall),.mosi_bit(mosi_synced),
        .rd_addr(stream_rd_addr),.rd_data(stream_rd_data),
        .written_gray(written_gray),.dropped_gray(dropped_gray),.stops_gray(stops_gray),
        .session_gray(session_gray),.beat(stream_beat),.overrun(stream_overrun),
        .freed_gray(freed_gray),
        .on(stream_on),.go(stream_go),.epoch(stream_epoch),
        .mode_iq(stream_iq),.mode_inc(stream_inc),.mode_max(stream_max),
        .own(stream_own),.out_bit(stream_bit));
    si3_frame_port #(.VERSION(VERSION)) frame_port(
        .fast(fast),.running(startup[2]),.sck(SPI_SCK),.mosi(SPI_MOSI),.cs_n(SPI_CS_N),.miso(SPI_MISO),
        .synced(synced),.rise(sck_rise),.fall(sck_fall),.mosi_synced(mosi_synced),
        .stream_own(stream_own),.stream_bit(stream_bit),
        .want(want),.frozen(frozen),.frame_count(frame_count),.frame_data(frame_data),.read_addr(read_addr));
endmodule
