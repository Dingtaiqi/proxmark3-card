`timescale 1ns/1ps
// PM3-Card-SI3 (R9B): the 40 MS/s path of the board behind the SPI of the
// nRF, one frame of 16384 bytes, for the first board. A design of its own
// next to adc27_top, the capture of SI2: nothing of the trace, the LF carrier
// or the JTAG read-out is in it.
//   * ADC_REF40 (H11), the 80 MHz oscillator X4, clocks the capture: it makes
//     the clock of the converter (ADC_CLOCK, D4) and, back from the latch U3,
//     the clock the frame is written with (ADC_RETURN, H2);
//   * CLK27 (G11), the 27.12 MHz crystal X1, is multiplied to 216.96 MHz, the
//     clock of the port; the port runs three clocks of the fast clock after
//     the lock of the MMCM;
//   * START_TEST (D13, SAM_DIN in the netlist of the board, P1.00 of the nRF
//     behind R78) has to be high for the clock of the converter to run;
//   * the transmitters stay off whatever the port does: TX_HF and TX_LF low,
//     the four TXOE_N high, the LF tuning switch U19 disabled.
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
    wire wr_clk,wr_ready,wr_en;
    wire [13:0] wr_addr;
    wire [7:0] wr_data;
    si3_frame_capture #(.WARMUP(16)) capture(
        .adc_ref(ADC_REF40),.adc_return(ADC_RETURN),.adc_d(ADC_D),.enable(START_TEST),
        .fast(fast),.want(want),.frame_count(frame_count),.frozen(frozen),.adc_clock(ADC_CLOCK),
        .wr_clk(wr_clk),.wr_ready(wr_ready),.wr_en(wr_en),.wr_addr(wr_addr),.wr_data(wr_data));
    si3_frame_store #(.ADDR_BITS(14)) store(
        .wr_clk(wr_clk),.wr_en(wr_en),.wr_addr(wr_addr),.wr_data(wr_data),
        .rd_clk(fast),.rd_addr(read_addr),.rd_data(frame_data));
    si3_frame_port #(.VERSION(VERSION)) frame_port(
        .fast(fast),.running(startup[2]),.sck(SPI_SCK),.mosi(SPI_MOSI),.cs_n(SPI_CS_N),.miso(SPI_MISO),
        .want(want),.frozen(frozen),.frame_count(frame_count),.frame_data(frame_data),.read_addr(read_addr));
endmodule
