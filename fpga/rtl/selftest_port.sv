`timescale 1ns/1ps
// Digital self-test of the path FPGA -> nRF. A test source fills a 1024 x 32 bit
// buffer in one burst, an SPI slave reads it out. Nothing here needs or looks
// at AFE_PERMIT. The buffer is its own: trace, the capture memory, and its
// JTAG read-out stay as they were.
//
// SPI mode 0, most significant bit first, one command byte per transaction.
// Everything runs on the fast clock: SCK is oversampled, no logic is clocked by
// SCK itself. MISO is driven low while CS_N is high.
//   0x00 NOP    status, 'P', 'M', version, fill_count, buffer kbytes, then 0
//   0x01 READ   status, fill_count, version, addr echo (2), flags, then data
//               addr and len are 2 bytes each, big endian; data starts at byte 6
//   0x02 FILL   status. Fills at the end of a one byte transaction
// status: bit 7 fill in progress, bit 6 last FILL refused, bit 5 running,
//         bit 4 a burst has been completed, bits 3:0 zero
// flags:  bit 0 addr + len outside the buffer: every data byte reads 0
//
// Test source: word i of burst n is lfsr ^ {i, ~i} ^ n, lfsr being a 32 bit
// XNOR register (taps 32 22 2 1) after i+1 steps from SEED, n the fill_count
// the burst gets when it completes. In the buffer a word is 4 bytes big endian.
//
// A byte that ends is answered two fast clocks later, and every path that
// gets there is kept to one or two levels of logic, so the port meets the
// fast clock with the margin the capture logic asks for:
//   * what the byte on its way in is gets registered with its bits, at every
//     rising edge of SCK, not compared when the byte ends;
//   * the reply is chosen from registers: the header bytes are prepared while
//     the byte comes in and held when it ends, the first data byte has a
//     register of its own;
//   * the range check of a READ is a compare that comes in pieces: the upper
//     six bits of the low length byte are compared while they arrive, two bits
//     are left for the end of the byte;
//   * the count of data bytes served is a counter that only counts, whether
//     more data follows is a flag next to it; the sums the read pointer needs
//     sit in registers;
//   * every register has its own enable, decoded from the slot and the bit
//     count while the byte is still coming in, so the falling edge of SCK has
//     one gate to pass.
// The reply goes into a register first and from there into the shift register,
// so no long path ends at the 32 bits that move. Only a data byte inside a
// word of the buffer needs no lookup, it is one more shift at once.
// CS_N may rise together with the last falling edge of SCK, the byte that
// ends in that cycle counts.
// Placed and routed (fpga/tools/selftest_gate.tcl measures it): MISO moves
// 26.8 to 40.6 ns after the falling edge it follows at the slow corner, the
// input buffer, four or five fast clocks of detection, the pipeline and the
// output buffer included, and 21.9 to 35.7 ns at the fast corner. The SPIM of
// the nRF52840 wants MISO from 19 ns before its sampling edge: at the 4 MHz of
// the first board that leaves 65 ns, at 8 MHz 3 ns, before the board adds its
// own delays.
module selftest_port #(parameter [31:0] SEED=32'ha5a55a5a)(
    input wire fast,running,sck,mosi,cs_n,output wire miso
);
    localparam WORDS=1024,NOP=8'h00,READ=8'h01,FILL=8'h02,VERSION=8'h01;
    (* ram_style="block" *) reg [31:0] buffer[0:WORDS-1];

    // The three inputs only reach synchronizers
    (* ASYNC_REG="TRUE" *) reg [2:0] sck_sync=0,mosi_sync=0,cs_sync=3'b111;
    always @(posedge fast) begin
        sck_sync<={sck_sync[1:0],sck};mosi_sync<={mosi_sync[1:0],mosi};cs_sync<={cs_sync[1:0],cs_n};
    end
    reg sck_seen=0;
    always @(posedge fast) sck_seen<=sck_sync[2];
    wire sck_rise=sck_sync[2]&~sck_seen,sck_fall=~sck_sync[2]&sck_seen,selected=~cs_sync[2];
    reg was_selected=0;
    always @(posedge fast) was_selected<=selected;
    wire deselect=was_selected&&!selected; // the cycle CS_N is seen high again

    reg [31:0] lfsr=0;
    reg [9:0] index=0;
    reg [7:0] burst_number=0,fill_count=0;
    reg filling=0,has_data=0,fill_refused=0;
    wire [31:0] stepped={lfsr[30:0],~(lfsr[31]^lfsr[21]^lfsr[1]^lfsr[0])};
    wire [15:0] word_index={6'b0,index};
    wire [31:0] source_word=stepped^{word_index,~word_index}^{24'b0,burst_number};
    wire [7:0] status={filling,fill_refused,running,has_data,4'b0000};
    // The first byte of every transaction, in a register of its own
    reg [31:0] status_word=0;
    always @(posedge fast) status_word<={status,24'b0};

    // The output register sits in the IOB: MISO leaves the pad with no logic behind it
    (* IOB="TRUE" *) reg miso_bit=0;
    assign miso=miso_bit;

    // The request, byte by byte
    reg [7:0] rx_byte=0;
    wire [7:0] rx_next={rx_byte[6:0],mosi_sync[2]};
    // What the byte on its way in is, registered with its bits, and what the
    // command byte turned out to be
    reg rx_is_nop=0,rx_is_read=0,rx_is_fill=0;
    reg is_nop=1,is_read=0,is_fill=0;
    reg [2:0] rx_bits=0;
    reg byte_full=0;            // eight bits came: the next falling edge ends a byte
    reg [3:0] bytes_in=0;       // complete bytes of the transaction
    // The byte on its way in, one hot: 0 to 5 a header byte, 6 a data byte.
    // The one that just ended is kept the same way.
    reg [6:0] slot=7'b0000001,ended=0;
    always @(posedge fast) byte_full<=rx_bits==0;
    // Decoded while the byte comes in: the falling edge ends the byte, and the
    // slot says which registers take it
    wire [6:0] ready=slot&{7{byte_full}};
    wire go=sck_fall&&byte_full; // the byte in rx_byte is complete in this cycle

    reg [15:0] addr=0,length=0;
    reg in_buffer=0;
    // Data bytes of the request served so far, in a counter that only counts,
    // and whether more data bytes follow the one just served: a flag next to
    // it, so no wide compare ends at the logic that asks
    reg [15:0] served=0,served_plus1=0;
    reg more=0;
    always @(posedge fast) served_plus1<=served+16'd1;

    // Whether the READ asked for lies in the buffer: nothing outside the
    // address, at least one byte, and up to byte 4095. A length below 4097 is
    // a question about its low byte against the room the high byte and the
    // address left, 4097 - 256 * (len >> 8) - addr, a signed number: the byte
    // has to stay below it. 4096 from 0 is the whole buffer.
    reg signed [13:0] room=0;
    always @(posedge fast) room<=14'sd4097-{6'b0,length[11:8],8'b0}-{2'b0,addr[11:0]};
    wire [3:0] len_high=length[15:12];
    reg high_len=0,mid_zero=0;  // the length is 4096 and above; its bits 11:8 are zero
    always @(posedge fast) high_len<=len_high!=4'd0;
    always @(posedge fast) mid_zero<=length[11:8]==4'd0;
    // Outside whatever the low byte says: the address is too high, or the
    // length is 4096 and above but the request is not the whole buffer
    reg addr_zero=0,outside_high=0,room_big=0,room_low=0;
    always @(posedge fast) addr_zero<=addr==16'd0;
    always @(posedge fast) outside_high<=addr[15:12]!=4'b0||(high_len&&!(len_high==4'd1&&mid_zero&&addr_zero));
    always @(posedge fast) room_big<=~room[13]&&room[12:8]!=5'b0; // 256 or more left: any low byte fits
    always @(posedge fast) room_low<=room[13:8]==6'b0;            // 0 to 255: the low byte decides
    // The low byte of len below the low byte of the room, in pieces: the upper
    // four bits and the next two from registers fed with every byte as it
    // comes in, valid well before the byte ends, the last two at the end
    reg hi_lt=0,hi_eq=0,mid_lt=0,mid_eq=0,zero_hi=0;
    always @(posedge fast) begin
        hi_lt<=rx_byte[7:4]<room[7:4];hi_eq<=rx_byte[7:4]==room[7:4];
        mid_lt<=rx_byte[2:1]<room[3:2];mid_eq<=rx_byte[2:1]==room[3:2];
        zero_hi<=rx_byte[7:2]==6'b0;
    end
    // 4096 and above is inside only as the whole buffer: the low byte has to
    // be 0. Below, a zero length is outside, and so is a byte that does not
    // fit the room: nothing left, or not below the room when 255 or less is left
    wire whole_byte=zero_hi&&rx_byte[1:0]==2'b0;
    wire zero_or_not_whole=high_len ? !whole_byte : (whole_byte&&mid_zero);
    wire nothing_left=~high_len&&!room_big&&!room_low;
    wire above_upper=hi_lt||(hi_eq&&mid_lt);
    wire not_above=~high_len&&!room_big&&!above_upper;
    wire request_outside=outside_high||zero_or_not_whole||nothing_left||(not_above&&!(hi_eq&&mid_eq&&rx_byte[1:0]<room[1:0]));

    // CS_N may rise together with the last falling edge: the byte completing in
    // that cycle is part of the transaction, and two bytes never make a FILL
    wire fill_first=is_fill||(go&&rx_is_fill&&bytes_in==0);
    wire fill_only=(is_fill&&bytes_in==1&&!go)||(go&&rx_is_fill&&bytes_in==0);

    reg [1:0] byte_in_word=0;
    reg [9:0] read_addr=0,read_addr_plus1=0,addr_word_plus1=0;
    reg [31:0] read_word=0,held=0,first_data=0;
    // The sums the read pointer needs, each in a register of its own
    always @(posedge fast) read_addr_plus1<=read_addr+10'd1;
    always @(posedge fast) addr_word_plus1<=addr[11:2]+10'd1;
    // The first data byte of a READ inside the buffer: the word at addr,
    // turned to the byte addr points at
    always @(posedge fast) first_data<=is_read&&in_buffer?held<<{addr[1:0],3'b000}:32'b0;
    // A data byte that just ended inside a word, more to come: one more shift
    wire continuing=slot[6]&&more&&byte_in_word!=3;

    // What NOP and READ answer the first four bytes of a request, from
    // registered state while the byte is on its way in, held when it ends
    reg [7:0] nop_byte=8'h04,read_byte=0,nop_held=0,read_held=0;
    always @(posedge fast) begin
        case (1'b1)
            slot[0]: begin nop_byte<=8'h50;read_byte<=fill_count;end
            slot[1]: begin nop_byte<=8'h4d;read_byte<=VERSION;end
            slot[2]: begin nop_byte<=VERSION;read_byte<=addr[15:8];end
            slot[3]: begin nop_byte<=fill_count;read_byte<=addr[7:0];end
            default: nop_byte<=8'd4;
        endcase
        if (go) begin nop_held<=nop_byte;read_held<=read_byte;end
    end

    // What the byte after the one that ended carries, from registers
    wire [31:0] reply_wire=
        ended[5]?first_data:
        ended[6]?(is_read&&more?held:32'b0):
        {ended[4]?(is_nop?8'd4:is_read?{7'b000,~in_buffer}:8'h00):is_nop?nop_held:is_read?read_held:8'h00,24'b0};
    reg [31:0] reply=0,shifted=0;
    reg reply_pending=0,loading=0,fall_shift=0;

    always @(posedge fast) begin
        // The shift register moves at the next falling edge: inside a byte,
        // or at its end when the next byte needs no lookup
        fall_shift<=rx_bits!=0||continuing;
        if (sck_rise) begin
            rx_byte<=rx_next;rx_bits<=rx_bits+1'b1;
            rx_is_nop<=rx_next==NOP;rx_is_read<=rx_next==READ;rx_is_fill<=rx_next==FILL;
        end else if (go) begin
            if (bytes_in!=15) bytes_in<=bytes_in+1'b1; // stays at the last one
            ended<=slot;
            slot<=slot[6]?slot:{slot[5:0],1'b0};
            reply_pending<=!continuing;
        end else if (!selected) begin
            // Idle: the counters start over
            slot<=7'b0000001;ended<=0;rx_bits<=0;bytes_in<=0;is_nop<=1;is_read<=0;is_fill<=0;
        end
        // What the byte that ends writes. Each register group has its own
        // enable, decoded before the falling edge came.
        if (sck_fall&&ready[0]) begin is_nop<=rx_is_nop;is_read<=rx_is_read;is_fill<=rx_is_fill;end
        if (sck_fall&&ready[1]) addr[15:8]<=rx_byte;
        if (sck_fall&&ready[2]) addr[7:0]<=rx_byte;
        if (sck_fall&&ready[3]) begin length[15:8]<=rx_byte;read_addr<=addr[11:2];end
        if (sck_fall&&ready[4]) begin
            length[7:0]<=rx_byte;in_buffer<=~request_outside;more<=~request_outside;served<=0;
        end
        if (sck_fall&&ready[5]) begin
            // The flags went out, the first data byte follows
            byte_in_word<=addr[1:0];read_addr<=addr_word_plus1;
            if (more) begin served<=served_plus1;more<=served_plus1!=length;end
        end
        if (sck_fall&&ready[6]) begin
            byte_in_word<=byte_in_word+1'b1;
            if (more) begin served<=served_plus1;more<=served_plus1!=length;end
            // One word read to its end: the one after next is looked up
            if (byte_in_word==3) read_addr<=read_addr_plus1;
        end

        // The reply goes into its register one clock after the byte ended, and
        // from there into the shift register one clock later
        if (reply_pending) begin reply<=reply_wire;reply_pending<=0;loading<=1;end
        if (loading) begin shifted<=reply;loading<=0;end
        else if (sck_fall&&fall_shift) shifted<={shifted[30:0],1'b0};
        else if (!selected) shifted<=status_word; // the first byte of the next transaction
        miso_bit<=selected&shifted[31];
        // One read port, clocked like the write port: the data is held one
        // stage later, far from the byte that needs it
        read_word<=buffer[read_addr];
        held<=read_word;
    end

    // The FILL command runs at the end of its transaction, and only when the
    // transaction was the one command byte. The start is a register: the burst
    // begins one clock after the transaction ended. The burst and the refusal
    // are written apart: what the burst writes takes its enable from the
    // registers of the burst alone, the refusal touches one flag
    reg start_fill=0;
    always @(posedge fast) begin
        start_fill<=deselect&&fill_only&&running;
        if (start_fill) begin
            filling<=1;index<=0;lfsr<=SEED;burst_number<=fill_count+8'd1;fill_refused<=0;
        end else if (filling) begin
            index<=index+1'b1;lfsr<=stepped;
            if (&index) begin filling<=0;fill_count<=burst_number;has_data<=1;end
        end
        if (deselect&&fill_first&&!(fill_only&&running)) fill_refused<=1;
    end
    always @(posedge fast) if (filling) buffer[index]<=source_word;
endmodule
