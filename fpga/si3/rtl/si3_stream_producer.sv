`timescale 1ns/1ps
// The producer of the continuous receive path of PM3-Card-SI3, in the clock of
// the returned latch clock (40 MHz): the I/Q pairs of si3_iq_dsp.sv, or one of
// the two streams of the bench, into the buffer of si3_stream_buffer.sv.
//   mode 1  the I/Q of the samples: 211875 pairs a second, 423750 bytes
//   mode 2  an incrementing stream of 1695000 bytes a second: 339 pairs in
//           16000 clocks. The bytes are the pair's number, twice: pair n is
//           the bytes 2n and 2n + 1, so a gap in it can be seen in the data
//   mode 3  the same bytes as fast as the buffer takes them: a pair in three
//           clocks, and a tag of 32 clocks at every block
// The buffer is 64 blocks of 128 pairs. A byte is put out for the buffer in
// one clock and goes into it in the next. A pair goes in with its Q, and that
// is the clock in which `written` counts it, never the one before: counted a
// clock sooner, a stop of the clock of the converter in between would hand the
// port a pair counted whose Q is not in the buffer. The producer counts
// everything it made in
// `produced`, written and dropped alike, and the number of the first pair of
// a block is the tag of the block. A block is opened only when one is free:
// `freed` blocks behind the port. At the first pair of a block with none free
// the pair is dropped, and every pair after it until the port has read a
// block. So the pairs in the buffer are contiguous runs, one a block, and the
// port locates a gap by the tags of the blocks on its two sides.
// A session starts when the stream comes on, or when the port turns its
// `epoch` with the stream on, a START over a running stream: everything here
// starts over and the count of sessions goes up by one, which is how the port
// knows the buffer is empty and its counts are this session's. The session is
// not started over when the clock stops with the permission: the state stays,
// and the clock of the samples coming back is counted in `stops`.
// What crosses to the port is in Gray code, one count a bus: `written` and
// `dropped` never change in the same clock. `beat` turns every 4096 clocks of
// valid samples; the port takes its standing still for a clock that stopped.
module si3_stream_producer(
    input wire rclock,
    input wire sample_valid,input wire [7:0] code,
    // from the port: the stream is on and producing, a START turns the epoch,
    // and the mode, one line each
    input wire on,go,epoch,input wire mode_iq,mode_inc,mode_max,
    // from the port: the blocks it has read entirely, in Gray
    input wire [24:0] freed_gray,
    // to the port, in Gray, and the beat
    output reg [31:0] written_gray=0,dropped_gray=0,output reg [15:0] stops_gray=0,
    output reg [7:0] session_gray=0,
    output reg beat=0,output reg overrun=0,
    // the write port of the buffer
    output reg wr_en=0,output reg [13:0] wr_addr=0,output reg [8:0] wr_data=0);
    localparam [1:0] IDLE=2'd0,TAG=2'd1,BYTE_I=2'd2,BYTE_Q=2'd3;

    function [31:0] to_gray(input [31:0] value);
        to_gray=value^(value>>1);
    endfunction
    function [31:0] from_gray(input [31:0] value);
        // From the top: a bit is the exclusive or of the Gray bits above it and
        // itself, four of them at a time, then sixteen: three levels of logic,
        // not the chain of thirty a bit at a time would be
        reg [31:0] four, sixteen;
        begin
            four=value^(value>>1)^(value>>2)^(value>>3);
            sixteen=four^(four>>4)^(four>>8)^(four>>12);
            from_gray=sixteen^(sixteen>>16);
        end
    endfunction

    // Every line of the port through a synchronizer of its own, a bit of the
    // count at a time. A Gray count changes one bit at a time: what
    // `freed_sync` holds is the count of one clock of the port or of the one
    // before it, never a mix (tools/si3_build.tcl bounds the skew).
    (* ASYNC_REG="TRUE" *) reg [1:0] on_sync=0,go_sync=0,epoch_sync=0,mode_iq_sync=0,mode_inc_sync=0,mode_max_sync=0;
    (* ASYNC_REG="TRUE" *) reg [24:0] freed_meta=0,freed_sync=0;
    integer s;
    always @(posedge rclock) begin
        on_sync<={on_sync[0],on};
        go_sync<={go_sync[0],go};
        epoch_sync<={epoch_sync[0],epoch};
        mode_iq_sync<={mode_iq_sync[0],mode_iq};
        mode_inc_sync<={mode_inc_sync[0],mode_inc};
        mode_max_sync<={mode_max_sync[0],mode_max};
        for (s=0;s<25;s=s+1) begin freed_meta[s]<=freed_gray[s];freed_sync[s]<=freed_meta[s];end
    end
    wire [24:0] freed=from_gray({7'd0,freed_sync});

    // The session
    reg [7:0] session=0;
    reg on_was=0,epoch_seen=0,armed=0,run_seen=0,sample_was=0;
    wire began=on_sync[1]&&!on_was;                       // the stream came on
    wire turned=on_sync[1]&&epoch_sync[1]!=epoch_seen;    // a START over a stream that is on
    wire fresh=began||turned;                             // a session starts over
    wire over=fresh||!on_sync[1];                         // no session counts
    wire [7:0] session_next=fresh?session+8'd1:session;

    // What is counted, and what goes to the port
    reg [31:0] written=0,produced=0,dropped=0;
    reg [15:0] stops=0;
    reg [1:0] state=IDLE;
    reg [31:0] block_seq=0;      // the number of the first pair of the block being written
    reg [5:0] tag_count=0;
    reg signed [7:0] i_now=0,q_now=0,i_hold=0,q_hold=0;
    reg dsp_pending=0,inc_due=0;
    reg [15:0] inc_acc=0;

    // The source and the writer
    wire producing=on_sync[1]&&go_sync[1]&&armed&&!fresh;
    wire iq=mode_iq_sync[1];
    wire pair_ready=iq?dsp_pending:inc_due;
    // The number of the pair in hand. The Q of a pair is put out for the buffer
    // in one clock and goes into it in the next, and the pair is counted in
    // that next clock (see the writer below). `q_out` names that clock: the
    // pair the writer takes in it is the one after, and every look at the
    // count for a pair in hand has that pair in it
    reg q_out=0;
    wire [31:0] in_hand=q_out?written+32'd1:written;
    wire take=state==IDLE&&producing&&pair_ready;
    wire at_block=in_hand[6:0]==7'd0;                   // the next pair opens a block
    wire [7:0] ahead_of_freed=in_hand[14:7]-freed[7:0];  // blocks from the first one freed to the one to open
    wire block_free=!at_block||ahead_of_freed<8'd64;
    wire drop=take&&!block_free;
    wire take_dsp=take&&iq,take_inc=take&&!iq;
    wire [7:0] pair_i=iq?i_hold:{produced[6:0],1'b0};
    wire [7:0] pair_q=iq?q_hold:{produced[6:0],1'b1};
    // The tag bits of the two bytes of the pair: the bits of the block's
    // number in its first 16 pairs, 0 after them
    // (a space before a question mark that follows a digit: the two read as a number with a z)
    wire tag_i=in_hand[6:4]==3'd0 ? block_seq[{in_hand[3:0],1'b0}] : 1'b0;
    wire tag_q=in_hand[6:4]==3'd0 ? block_seq[{in_hand[3:0],1'b1}] : 1'b0;

    // The mixer and decimator: a sample while the stream produces
    wire pair_valid_dsp;
    wire signed [7:0] i_dsp,q_dsp;
    si3_iq_dsp dsp(.rclock(rclock),.sample_valid(sample_valid&&producing),.code(code),
                   .pair_valid(pair_valid_dsp),.i_pair(i_dsp),.q_pair(q_dsp));
    // A pair of the decimator is held until the writer takes it. Two in a row
    // would be a fault of the design: the decimator has 188 clocks between
    // pairs and the writer takes at most 35; `overrun` says it happened. The
    // pair held stands over a stop of the clock, and goes in when it returns.
    // In a mode of the bench the decimator still makes pairs and nobody takes
    // them: they are let go, and no fault of the design is said.
    always @(posedge rclock) begin
        if (over||!iq) begin dsp_pending<=0;overrun<=0;end
        else begin
            if (pair_valid_dsp) begin
                dsp_pending<=1;i_hold<=i_dsp;q_hold<=q_dsp;
                if (dsp_pending) overrun<=1;
            end else if (take_dsp) dsp_pending<=0;
        end
    end
    // The streams of the bench. In mode 2 the accumulator of 339 in 16000
    // clocks makes a pair due; in mode 3 one is due whenever the writer is
    // free. A due pair waits for the writer: nothing of them is dropped there.
    wire [16:0] inc_next=inc_acc+16'd339;
    wire inc_carry=inc_next>=16'd16000;
    wire inc_wants=mode_inc_sync[1]?inc_carry:mode_max_sync[1];
    always @(posedge rclock) begin
        if (over||!go_sync[1]||!sample_valid) begin inc_acc<=0;inc_due<=0;end
        else begin
            if (mode_inc_sync[1]) inc_acc<=inc_carry?inc_next[15:0]-16'd16000:inc_next[15:0];
            inc_due<=producing?(inc_wants||(inc_due&&!take_inc)):1'b0;
        end
    end

    // The next values of the counts, to their registers and to the port in
    // the same clock
    wire [31:0] written_next=(q_out&&!over)?written+32'd1:(over?32'd0:written);
    wire [31:0] produced_next=take?produced+32'd1:(over?32'd0:produced);
    wire [31:0] dropped_next=drop?dropped+32'd1:(over?32'd0:dropped);
    wire [15:0] stops_next=over?16'd0:((on_sync[1]&&sample_valid&&!sample_was&&run_seen)?stops+16'd1:stops);
    always @(posedge rclock) begin
        written<=written_next;written_gray<=to_gray(written_next);
        produced<=produced_next;
        dropped<=dropped_next;dropped_gray<=to_gray(dropped_next);
        session<=session_next;session_gray<=to_gray({24'd0,session_next});
        stops<=stops_next;stops_gray<=to_gray({16'd0,stops_next});
    end

    // The writer. A pair inside a block is three clocks: its I put out at the
    // take, in the buffer and its Q put out in the second, the Q in the buffer
    // and the pair counted in the third, in which the next pair is taken. A
    // pair that opens a block writes the tag first, 32 clocks
    always @(posedge rclock) begin
        wr_en<=0;
        q_out<=0;
        if (over) state<=IDLE;
        else case (state)
            IDLE: if (take&&block_free) begin
                i_now<=pair_i;q_now<=pair_q;
                if (at_block) begin block_seq<=produced;tag_count<=0;state<=TAG;end
                else begin
                    wr_en<=1;wr_addr<={in_hand[12:0],1'b0};wr_data<={tag_i,pair_i};
                    state<=BYTE_I;
                end
            end
            TAG: begin
                wr_en<=1;wr_addr<={in_hand[12:7],2'b00,tag_count};wr_data<={block_seq[tag_count[4:0]],8'h00};
                if (tag_count==6'd31) state<=BYTE_I;
                else tag_count<=tag_count+1'b1;
            end
            BYTE_I: begin
                wr_en<=1;wr_addr<={in_hand[12:0],1'b0};wr_data<={tag_i,i_now};
                state<=BYTE_Q;
            end
            BYTE_Q: begin
                wr_en<=1;wr_addr<={in_hand[12:0],1'b1};wr_data<={tag_q,q_now};
                state<=IDLE;q_out<=1;                    // the Q goes into the buffer in the next clock
            end
        endcase
    end

    // The session, and when the producer is armed: after a session starts it
    // waits for the port to say it freed nothing, so that a count of the
    // session before never stands for one of this
    always @(posedge rclock) begin
        on_was<=on_sync[1];
        sample_was<=sample_valid;
        if (over) begin epoch_seen<=epoch_sync[1];armed<=0;run_seen<=0;end
        else begin
            if (!armed&&freed==25'd0) armed<=1;
            if (sample_valid) run_seen<=1;
        end
    end

    // The beat: a turn every 4096 clocks of valid samples, 102.4 us
    reg [11:0] beat_count=0;
    always @(posedge rclock) begin
        if (sample_valid) begin
            if (beat_count==12'd4095) begin beat_count<=0;beat<=~beat;end
            else beat_count<=beat_count+1'b1;
        end
    end
endmodule
