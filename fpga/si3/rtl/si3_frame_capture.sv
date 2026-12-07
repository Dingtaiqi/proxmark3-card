`timescale 1ns/1ps
// The 40 MS/s capture front of PM3-Card-SI3 (R9B): the bench of
// reports/硬件改版/PM3-Card-SI3-R9-采样验证 (timing40.v, burst_store.v) behind
// a port of the nRF instead of JTAG, and with the count of completed frames
// in the clock of the port.
//   * ADC_REF40 (H11) is the 80 MHz oscillator X4: buffered, it clocks the
//     control and makes the clock of the converter. The 40 MHz sampling clock
//     toggles only on rising edges of it, from a register in the IOB (D4);
//     through U4 it clocks the converter (U2) and the latch U3.
//   * ADC_RETURN (H2) is the clock of the latch, back through U23: the eight
//     latch outputs ADC_D are taken at its falling edge, in the middle of
//     their eye, and written at its rising edge.
//   * START_TEST (D13, SAM_DIN in the netlist of the board) has to be high
//     together with the request of the port, or with the continuous path of
//     si3_stream_port.sv (`clock_req`), for the clock to run. The requests and
//     the enable arrive through their own synchronizers and are combined
//     behind them, one clock behind: the write side counts three clocks of
//     the returned clock after the clock of the converter runs, and WARMUP
//     clocks more, before its first write.
//   * one frame is 16384 samples. When the last is written the frame is
//     complete and nothing writes any more until the request goes: the
//     buffer is frozen for the port. A frame that is cancelled is dropped
//     where it stands: the permission clears the write side at once, without
//     waiting for a clock that has just stopped, and the next one starts at
//     address 0 and covers every address again before it is complete.
//   * `sample_valid` says the clock runs and is warm: a sample a clock, for
//     the continuous path (si3_stream_producer.sv). The frame is written only
//     while its own request is there, so the clock can run for the stream
//     with no frame being written, and a CAPTURE during a stream starts its
//     frame at the next sample. The clock stopping with the permission clears
//     the write side at once, as before.
// The permission reaches the write side the way it does in the bench: it is
// cleared asynchronously by the control, and set three clocks later behind two
// registers of its own, so the write side never starts on a clock that is
// still settling.
module si3_frame_capture #(parameter WARMUP=16)(
    input wire adc_ref,adc_return,input wire [7:0] adc_d,input wire enable,
    input wire fast,input wire want,input wire clock_req,
    output reg [7:0] frame_count=0,output wire frozen,
    output wire adc_clock,
    output wire wr_clk,wr_ready,wr_en,output wire [13:0] wr_addr,output wire [7:0] wr_data,
    output wire sample_valid);
    wire ref_pad,ret_pad,rclock,fw;
    IBUF reference_pad(.I(adc_ref),.O(ref_pad));
    BUFG reference_buffer(.I(ref_pad),.O(fw));
    IBUF return_pad(.I(adc_return),.O(ret_pad));
    BUFR #(.BUFR_DIVIDE("BYPASS"),.SIM_DEVICE("7SERIES")) return_clock(.I(ret_pad),.O(rclock),.CE(1'b1),.CLR(1'b0));
    assign wr_clk=rclock;

    // The 80 MHz domain
    (* ASYNC_REG="TRUE" *) reg [1:0] want_sync=0,enable_sync=0,run_sync=0,clock_sync=0;
    reg run=0;
    (* IOB="TRUE" *) reg forwarded_q=0;
    always @(posedge fw) begin
        want_sync<={want_sync[0],want};
        enable_sync<={enable_sync[0],enable};
        run_sync<={run_sync[0],want_sync[1]};
        clock_sync<={clock_sync[0],clock_req};
        run<=(run_sync[1]||clock_sync[1])&&enable_sync[1];
        forwarded_q<=run&&!forwarded_q;
    end
    assign adc_clock=forwarded_q;
    wire clocks_ready=run;

    // The returned clock: the samples, and the write side of the store. The
    // request of the frame has a synchronizer of its own behind the clock,
    // cleared with it, apart from the one that says the clock is good.
    (* IOB="FALSE" *) reg [7:0] sampled;
    always @(negedge rclock) sampled<=adc_d;
    (* ASYNC_REG="TRUE" *) reg [1:0] ready_sync=0,frame_sync=0;
    (* ASYNC_REG="TRUE" *) reg [2:0] start_sync=0;
    always @(posedge rclock) ready_sync<={ready_sync[0],clocks_ready};
    always @(posedge rclock or negedge clocks_ready) begin
        if (!clocks_ready) begin start_sync<=0;frame_sync<=0;end
        else begin start_sync<={start_sync[1:0],ready_sync[1]};frame_sync<={frame_sync[0],want};end
    end
    localparam COUNT_BITS=$clog2(WARMUP+1);
    reg [COUNT_BITS-1:0] warm=0;
    reg [13:0] address=0;
    reg complete=0;
    always @(posedge rclock) begin
        // the warm-up follows the clock alone: the stream samples from its end
        if (!start_sync[2]) warm<=0;
        else if (warm<WARMUP) warm<=warm+1'b1;
        // the frame follows its request
        if (!frame_sync[1]) begin address<=0;complete<=0;end
        else if (sample_valid&&!complete) begin
            if (&address) complete<=1;
            else address<=address+1'b1;
        end
    end
    assign sample_valid=start_sync[2]&&warm==WARMUP;
    assign wr_ready=start_sync[2];
    assign wr_en=sample_valid&&frame_sync[1]&&!complete;
    assign wr_addr=address;
    assign wr_data=sampled;

    // Back to the port. The completion of a frame arrives through a
    // synchronizer; a whole frame is announced on the edge of its arrival
    // only, and the announcement ends the moment the request goes, so a frame
    // that is being written over an old one is never read as whole. A
    // completion that arrives with the request already gone is no frame.
    (* ASYNC_REG="TRUE" *) reg [1:0] complete_sync=0;
    reg complete_seen=0,frame_whole=0;
    always @(posedge fast) begin
        complete_sync<={complete_sync[0],complete};
        complete_seen<=complete_sync[1];
        if (!want) frame_whole<=0;
        else if (complete_sync[1]&&!complete_seen) begin frame_whole<=1;frame_count<=frame_count+8'd1;end
    end
    assign frozen=frame_whole;
endmodule
