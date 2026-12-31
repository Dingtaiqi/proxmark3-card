`timescale 1ns/1ps
// The continuous receive path of PM3-Card-SI3 on the SPI of the nRF: the
// commands, and the read side of the buffer of si3_stream_buffer.sv. It shares
// the synchronizers of the three lines and the output register of the port
// with the frame protocol (si3_frame_port.sv): the first byte of every
// transaction is the status, sent by the frame port; from the second byte of
// a transaction whose command byte is one of these, the bits are this port's.
// SPI mode 0, most significant bit first, one command byte a transaction.
//   0x04 CAPS    status, 'C','A','P','S', version 3, the modes as bits (I/Q,
//                1695000 bytes a second, as fast as the buffer takes: 0x07),
//                16 (kbytes), 128 (pairs a block), the pairs a second in
//                three bytes (211875), then 0. A bitstream of the frame port
//                alone answers the status and zeros.
//   0x05 START   status, 0x5A, the mode echo'd, then 0. The second byte of
//                the request is the mode, 1 to 3. It takes effect when that
//                byte has been clocked in: the buffer starts over empty and
//                the clock of the converter runs. The mode echo'd is 0 when
//                it was refused: a mode that does not exist, or no clock of
//                the port yet. A START over a running stream starts it over.
//   0x10 READ    status, the number of the first pair of the batch in four
//                bytes, how many pairs in two bytes, big endian, then the
//                pairs, I and Q, then 0. The second and third byte of the
//                request are how many pairs are asked for, at most 128, and
//                a batch never crosses a block. A pair is consumed when its Q
//                has been clocked out: the eighth rising edge of SCK of that
//                byte. A transaction that ends before leaves the pair for
//                the next READ, whole. With nothing to give, a session that
//                has not started yet or a buffer that is empty, the count
//                is 0 and no pair follows: ask again. The number is 0 there,
//                or that of the pair to come where the block it will be in
//                was written: with no pair it means nothing.
//   0x11 STATUS  status, flags, written, dropped, consumed (four bytes each,
//                big endian), the stops of the clock (two bytes), then 0.
//                flags: bit 0 the stream is on, bit 1 its session has
//                started, bit 2 the clock of the samples runs, bit 3 pairs
//                were dropped in this session, bit 4 a pair of the decimator
//                was not taken in time (a fault of the design).
//   0x12 STOP    status, 0x5A, then 0. The stream stops making pairs when
//                the command byte has been clocked in; what is in the buffer
//                stays there to be read, with its counts, until the next START.
// `written` and `dropped` are the producer's counts, in Gray code over the
// clock domains; `consumed` is here. The numbers of the pairs are the
// producer's, written and dropped alike: a gap is where the first number of a
// batch is more than the number after the last pair of the batch before.
module si3_stream_port(
    input wire fast,running,
    // the three lines, through the synchronizers of the frame port
    input wire selected,sck_rise,sck_fall,mosi_bit,
    // the read port of the buffer
    output wire [13:0] rd_addr,input wire [8:0] rd_data,
    // from the producer, in Gray, and the beat
    input wire [31:0] written_gray,dropped_gray,input wire [15:0] stops_gray,
    input wire [7:0] session_gray,input wire beat,overrun,
    // to the producer: the blocks read entirely, in Gray, and the control
    output reg [24:0] freed_gray=0,
    output reg on=0,go=0,epoch=0,mode_iq=0,mode_inc=0,mode_max=0,
    // to the output register of the frame port: `own` that a byte of a
    // transaction of this port is on the line or begins at the coming
    // falling edge of SCK, and `out_bit` the bit for that edge
    output reg own=0,out_bit=0);
    localparam [7:0] CAPS=8'h04,START=8'h05,READ=8'h10,STATUS=8'h11,STOP=8'h12;
    localparam [7:0] VERSION=8'h03,MODES=8'h07,KBYTES=8'd16,BLOCK_PAIRS=8'd128;
    localparam [23:0] PAIR_RATE=24'd211875;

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
    function is_stream(input [7:0] value);
        is_stream=value==CAPS||value==START||value==READ||value==STATUS||value==STOP;
    endfunction

    // Every line of the producer through two registers of its own, a bit of a
    // bus at a time. A Gray count changes one bit at a time: what the second
    // registers hold is the count of one clock of the producer or of the one
    // before it, never a mix.
    (* ASYNC_REG="TRUE" *) reg [31:0] written_meta=0,dropped_meta=0,written_sync=0,dropped_sync=0;
    (* ASYNC_REG="TRUE" *) reg [15:0] stops_meta=0,stops_sync=0;
    (* ASYNC_REG="TRUE" *) reg [7:0] session_meta=0,session_sync=0;
    (* ASYNC_REG="TRUE" *) reg beat_meta=0,overrun_meta=0;
    (* ASYNC_REG="TRUE" *) reg beat_sync=0,overrun_sync=0;
    integer s;
    always @(posedge fast) begin
        for (s=0;s<32;s=s+1) begin
            written_meta[s]<=written_gray[s];written_sync[s]<=written_meta[s];
            dropped_meta[s]<=dropped_gray[s];dropped_sync[s]<=dropped_meta[s];
        end
        for (s=0;s<16;s=s+1) begin stops_meta[s]<=stops_gray[s];stops_sync[s]<=stops_meta[s];end
        for (s=0;s<8;s=s+1) begin session_meta[s]<=session_gray[s];session_sync[s]<=session_meta[s];end
        beat_sync<=beat_meta;beat_meta<=beat;
        overrun_sync<=overrun_meta;overrun_meta<=overrun;
    end
    wire [31:0] written_now=from_gray(written_sync),dropped_now=from_gray(dropped_sync);
    wire [31:0] stops_all=from_gray({16'd0,stops_sync}),session_all=from_gray({24'd0,session_sync});

    // The read side, in stages, the clock of the port being 4.6 ns: the counts
    // out of Gray (a register), what is ahead of the host and the room to the
    // end of its block (another), what a batch can take (a third). The room
    // is below 128, so the test is on the low byte of what is ahead alone.
    // The session is taken as started only once its counts have had seven
    // clocks to settle: a session that starts over changes more than one bit
    // of them.
    reg [31:0] written=0,dropped=0,ahead=0;
    reg [15:0] avail=0,stops=0;
    reg [7:0] session=0,room=0;
    reg dropped_any=0;
    reg [31:0] consumed=0;
    reg ready=0;
    reg [7:0] expect_session=0;
    reg [2:0] settle=0;
    always @(posedge fast) freed_gray<=to_gray({7'd0,consumed[31:7]});   // the blocks read entirely
    wire [31:0] ahead_next=written>=consumed?written-consumed:32'd0;     // the pairs in the buffer
    wire [7:0] room_next=8'd128-{1'b0,consumed[6:0]};                    // to the end of the block
    always @(posedge fast) begin
        written<=written_now;dropped<=dropped_now;stops<=stops_all[15:0];session<=session_all[7:0];
        ahead<=ahead_next;room<=room_next;
        avail<={8'd0,(ahead[15:8]==0&&ahead[7:0]<room) ? ahead[7:0] : room};
        dropped_any<=dropped!=32'd0;
        if (session==expect_session) settle<=0;
        else if (settle!=3'd7) settle<=settle+1'b1;
        ready<=on&&session!=expect_session&&settle==3'd7;
    end

    // The beat of the clock of the samples: it turns every 102 us; no turn
    // for 2.4 ms says the clock stopped
    reg beat_seen=0,clock_fresh=0;
    reg [18:0] beat_timer=0;
    always @(posedge fast) begin
        beat_seen<=beat_sync;
        if (beat_sync!=beat_seen) begin beat_timer<=0;clock_fresh<=1;end
        else if (beat_timer==19'h7ffff) clock_fresh<=0;
        else beat_timer<=beat_timer+1'b1;
    end
    wire [7:0] flags={3'b000,overrun_sync,dropped_any,clock_fresh,ready,on};

    // The request, byte by byte, from the lines as synchronized
    reg [7:0] rx_byte=0;
    wire [7:0] rx_next={rx_byte[6:0],mosi_bit};
    reg [2:0] rx_bits=0;
    wire byte_end=sck_rise&&rx_bits==3'd7;   // the eighth rising edge of a byte: it is complete
    reg [3:0] bidx=0;                         // the byte on its way in: 0 the command; it stays at 15
    // What the command byte turned out to be: the byte on its way in belongs
    // to a READ, or is the mode byte of a START, each by a register from the
    // end of the command byte. The bytes after it ask in the clock of their
    // own end, and a compare of the command would not fit it with the rest
    reg is_read=0,await_mode=0;
    // The upper six bits of the byte on its way in are 0: known a bit before
    // the byte is whole, and a register from then. With the last two bits it
    // says the byte is one of the three modes
    reg mode_small=0;
    always @(posedge fast) mode_small<=rx_byte[6:1]==6'd0;
    wire mode_ok=mode_small&&(rx_byte[0]|mosi_bit);
    // A START takes effect at the end of its mode byte, when the mode is one
    // and the clock of the port runs. That the end of that byte is the rising
    // edge coming is a register: what the end of a byte decides is one lookup
    // table behind it
    reg mode_end=0;
    always @(posedge fast) mode_end<=await_mode&&(rx_bits==3'd6||rx_bits==3'd7)&&selected&&running;
    wire start_take=sck_rise&&mode_end&&mode_ok;
    // A READ: how many pairs were asked for, its two bytes
    reg [7:0] count_hi=0,count_lo=0;
    reg reply_ok=0;
    reg [15:0] valid=0;
    reg [8:0] limit=0,served=0,served_plus1=0;
    reg sending=0;
    // The tag of the block of the next pair: 32 words of the buffer, the
    // ninth bit of each, read when no data is being read, three clocks a bit.
    // It is read before the first byte of the block goes out, in the idle
    // time or in the first bytes of a transaction; a READ whose tag is not
    // there yet gives nothing, and the host asks again.
    reg [31:0] tag_value=0,tag_block=0;
    reg tag_ok=0,tag_state=0;
    reg [1:0] tag_phase=0;
    reg [5:0] tag_count=0;
    // The number of the next pair is a register: it changes a clock after
    // `consumed`, which moves at the end of a byte alone, and a byte is sixteen
    // clocks of the port at the least. An addition ahead of the byte that
    // follows would not fit the clock
    reg [31:0] seq_next=0;                                // the number of the next pair
    always @(posedge fast) seq_next<=tag_value+{25'd0,consumed[6:0]};
    // Whether the tag read is of the block of the next pair is a register of
    // the read port below (`tag_same`), for the same reason
    reg tag_same=0;
    wire tag_current=tag_ok&&tag_same;
    wire reply_ok_next=ready&&tag_current;             // a READ asked now would give pairs
    // Whether a pair is in the buffer, and whether the buffer is the tag's to
    // read: no transaction under way, or one in its first four bytes. From the
    // fourth bit of the fifth byte on the buffer is the data's: at 32 MHz a tag
    // read begun before then ends two bytes later. Both are registers, so that
    // what moves the tag read is one or two lookup tables deep
    reg have=0,tag_time=0;
    always @(posedge fast) begin
        have<=ahead!=32'd0;
        tag_time<=!selected||bidx<4'd4||(bidx==4'd4&&rx_bits<3'd4);
    end
    wire tag_work=ready&&!tag_current&&have&&tag_time;

    // The reply: the fifteen bytes after the status, in registers. They are
    // taken as the request settles them, most of them at the end of the
    // command byte, and at the end of every byte the byte that goes out next
    // is one of them by the count of the byte: registers side by side, where
    // the fields of a STATUS and the number of a READ each had to cross the
    // port in the clock of the byte's end. Two bytes are the exception, each
    // settled by the byte whose end sends it: the first, at the end of the
    // command byte, and the echo of a START, at the end of the byte that says
    // the mode.
    reg [7:0] reply[0:15];
    wire [7:0] reply_first=rx_next==CAPS?8'h43:(rx_next==START||rx_next==STOP)?8'h5a:
        rx_next==READ?(reply_ok_next?seq_next[31:24]:8'h00):rx_next==STATUS?flags:8'h00;
    reg [7:0] line_byte=0;                    // the byte to go out next, its first bit with it
    // The byte on the line: its register holds the bit on the line at its top
    // and the bits after it; at a falling edge inside the byte it moves on
    reg [31:0] shifted=0;
    reg [1:0] fetch=0;                        // clocks until the word just addressed is at the output
    // How many pairs the READ gives, from the count as it stands in registers
    // at the end of the byte after the one that brought its last byte: the
    // count asked where it is below what is there, else what is there. Whether
    // it is below is compared as the registers stand, every clock, and taken
    // a clock later: the count is whole at the end of its second byte, and the
    // number goes out after the byte after it, so the compare has that byte
    // to settle. What is there is a byte, so a count of more than 255 is never
    // below it. A pair the port counts in the clock between is not in the
    // number: it is what stood a clock before the end of the byte
    wire [15:0] asked={count_hi,count_lo};
    reg count_small=0,fits=0;
    always @(posedge fast) begin
        count_small<=count_hi==8'd0;
        fits<=count_lo<avail[7:0];
    end
    wire [15:0] valid_next=!reply_ok?16'd0:((count_small&&fits)?asked:avail);
    wire sending_next=served_plus1!=limit;
    // The same a clock later: `served` stands still between the ends of two
    // bytes, so at the end of a byte this is what `sending_next` says, and the
    // compare of the last byte meets less logic on the way. Only the two clocks
    // after the end of a byte tell the two apart, and nothing asks there
    reg more_after=0;
    always @(posedge fast) more_after<=sending_next;
    // (a space before a question mark that follows a digit: the two read as a number with a z)
    // The data phase gives what the end of the request counted (`valid`): the
    // bytes of the request after the third are not the count
    wire next_data=is_read&&(bidx==4'd6 ? reply_ok&&valid!=16'd0 : (bidx>4'd6&&sending&&more_after));
    // The command byte was one of this port's
    reg owns=0;

    // `own` for the output register of the frame port: it rises a clock after
    // the end of a byte of a transaction of this port, in the half period
    // before the falling edge of SCK that begins the byte after it, and it
    // stays until the transaction is over. `out_bit` is the bit that register
    // puts on the line at a falling edge of SCK: at the edge that begins a
    // byte the first bit of the byte that goes out next, inside a byte the bit
    // after the one on the line. It is a register a clock behind the end of
    // the byte, two for a byte of data, which is at the least three clocks
    // before the edge at 32 MHz. The line moves four clocks of the port after
    // the falling edge, against five for the frame protocol.
    always @(posedge fast) begin
        served_plus1<=served+9'd1;
        if (fetch!=0) fetch<=fetch-1'b1;
        if (fetch==2'd1) line_byte<=rd_data[7:0];
        if (!selected) begin
            rx_bits<=0;rx_byte<=0;bidx<=0;owns<=0;own<=0;sending<=0;shifted<=0;fetch<=0;is_read<=0;await_mode<=0;
        end else begin
            if (rx_bits==0) own<=owns;
            if (sck_rise) begin rx_byte<=rx_next;rx_bits<=rx_bits+1'b1;end
            // At the end of a byte the register takes the byte that goes out next
            // with its first bit, which is on the line from this edge, at its top;
            // at a falling edge inside a byte it moves on
            if (sck_fall) begin
                if (rx_bits!=0) shifted<={shifted[30:0],1'b0};
                else shifted<={line_byte,24'b0};
            end
            // A byte is complete: what it says, and the byte after it
            if (byte_end) begin
                bidx<=bidx==15?15:bidx+1'b1;
                case (bidx)
                    0: begin
                        is_read<=rx_next==READ;await_mode<=rx_next==START;owns<=is_stream(rx_next);
                        reply_ok<=reply_ok_next;
                        if (rx_next==STOP) go<=0;
                        reply[0]<=reply_first;
                        if (rx_next==CAPS) begin
                            reply[1]<=8'h41;reply[2]<=8'h50;reply[3]<=8'h53;reply[4]<=VERSION;reply[5]<=MODES;
                            reply[6]<=KBYTES;reply[7]<=BLOCK_PAIRS;reply[8]<=PAIR_RATE[23:16];reply[9]<=PAIR_RATE[15:8];
                            reply[10]<=PAIR_RATE[7:0];reply[11]<=8'h00;reply[12]<=8'h00;reply[13]<=8'h00;
                            reply[14]<=8'h00;reply[15]<=8'h00;
                        end else if (rx_next==STATUS) begin
                            reply[1]<=written[31:24];reply[2]<=written[23:16];reply[3]<=written[15:8];reply[4]<=written[7:0];
                            reply[5]<=dropped[31:24];reply[6]<=dropped[23:16];reply[7]<=dropped[15:8];reply[8]<=dropped[7:0];
                            reply[9]<=consumed[31:24];reply[10]<=consumed[23:16];reply[11]<=consumed[15:8];reply[12]<=consumed[7:0];
                            reply[13]<=stops[15:8];reply[14]<=stops[7:0];reply[15]<=8'h00;
                        end else begin
                            // a READ: the number of its first pair; a START, a STOP
                            // and a command of the frame port: nothing
                            reply[1]<=rx_next==READ&&reply_ok_next?seq_next[23:16]:8'h00;
                            reply[2]<=rx_next==READ&&reply_ok_next?seq_next[15:8]:8'h00;
                            reply[3]<=rx_next==READ&&reply_ok_next?seq_next[7:0]:8'h00;
                            reply[4]<=8'h00;reply[5]<=8'h00;reply[6]<=8'h00;reply[7]<=8'h00;reply[8]<=8'h00;
                            reply[9]<=8'h00;reply[10]<=8'h00;reply[11]<=8'h00;reply[12]<=8'h00;reply[13]<=8'h00;
                            reply[14]<=8'h00;reply[15]<=8'h00;
                        end
                    end
                    1: begin
                        if (is_read) count_hi<=rx_next;
                        await_mode<=0;
                        // START takes effect here, its mode byte complete: the
                        // buffer starts over empty
                        if (start_take) begin
                            if (on) epoch<=~epoch;
                            on<=1;go<=1;
                            mode_iq<=rx_next==8'd1;mode_inc<=rx_next==8'd2;mode_max<=rx_next==8'd3;
                            consumed<=0;expect_session<=session;
                        end
                    end
                    2: if (is_read) count_lo<=rx_next;
                    // the count is whole: how many pairs this READ gives; the
                    // byte that says it goes out three byte ends later
                    3: if (is_read) begin valid<=valid_next;reply[5]<=valid_next[7:0];end
                    6: if (is_read) begin
                        // the count went out: the first pair is asked from the buffer,
                        // as many pairs as the end of the request said
                        served<=0;limit<={valid,1'b0};sending<=reply_ok&&valid!=16'd0;
                    end
                    7,8,9,10,11,12,13,14,15: if (is_read&&sending) begin
                        if (served[0]) consumed<=consumed+32'd1;      // the Q went out: the pair is consumed
                        served<=served_plus1;sending<=more_after;
                    end
                    default: begin end
                endcase
                // The byte after the one that ended: a byte of pairs from the
                // buffer, or one of the reply. What a command has nothing to
                // say of is 0, so that a READ short of pairs and a START or a
                // STOP past their bytes end in zeros
                if (next_data) fetch<=2;
                else if (bidx==4'd15) line_byte<=8'h00;
                else if (bidx==4'd0) line_byte<=reply_first;
                else if (await_mode) line_byte<=mode_ok&&running ? rx_next : 8'h00;
                else line_byte<=reply[bidx];
            end
        end
        out_bit<=rx_bits==0 ? (fetch==2'd1 ? rd_data[7] : line_byte[7]) : shifted[30];
    end

    // The read port of the buffer: the words of a READ, then the tag. The two
    // keep a register of their own, and the one reading says which of them is
    // at the buffer: each moves by little logic in the clock of the end of a
    // byte. The word for the byte after the one that ended is addressed at its
    // eighth rising edge and is at the output two clocks later. The tag is
    // read from the first byte of the block on, a byte every three clocks.
    reg [13:0] data_addr=0,data_addr_plus1=0;
    assign rd_addr=tag_state?{consumed[12:7],3'b000,tag_count[4:0]}:data_addr;
    always @(posedge fast) begin
        data_addr_plus1<=data_addr+14'd1;
        if (byte_end) begin
            if (bidx==4'd6) data_addr<={consumed[12:0],1'b0};
            else if (bidx>4'd6&&is_read&&sending&&more_after) data_addr<=data_addr_plus1;
        end
        // The tag in hand is of the block of the next pair while the two say
        // the same block; a tag just read is of it by construction
        tag_same<=tag_block==consumed[31:7];
        if (tag_state==1'b0) begin
            if (tag_work) begin tag_count<=0;tag_phase<=0;tag_state<=1;end
        end else begin
            if (tag_phase==2'd2) begin
                tag_value[tag_count]<=rd_data[8];
                tag_count<=tag_count+1'b1;tag_phase<=0;
                if (tag_count==6'd31) begin tag_state<=0;tag_ok<=1;tag_block<=consumed[31:7];tag_same<=1;end
            end else tag_phase<=tag_phase+1'b1;
        end
        // The tag is given up with the port of the buffer, in this block alone:
        // a READ that has pairs to give takes the port at the end of its count
        // (a tag half read is left, and read whole another time), and a START
        // begins a session over: no tag counts, and none is read
        if (byte_end&&bidx==4'd6&&is_read&&reply_ok&&valid!=16'd0) tag_state<=0;
        if (start_take) begin tag_ok<=0;tag_state<=0;end
    end
endmodule
