`timescale 1ns/1ps
// One frame of the 40 MS/s capture of PM3-Card-SI3 behind an SPI slave for
// the nRF: the wire protocol and the pipeline of the digital self-test port
// (rtl/selftest_port.sv), byte for byte, with the commands of a frame.
// SPI mode 0, most significant bit first, one command byte per transaction.
//   0x00 NOP     status, 'P', 'M', version, frame_count, 16 (kbytes), then 0,
//                the first bytes as the port of SI2 answers
//   0x01 READ    status, frame_count, version, addr echo (2), flags, then data
//                addr and len are 2 bytes each, big endian; data starts at byte 6.
//                Inside: addr below 16384, at least one byte, addr + len at
//                most 16384. Outside, or with no whole frame in the store,
//                every data byte reads 0.
//   0x02 CAPTURE status. A new frame is asked for at the end of a one byte
//                transaction: the request goes down first, so the capture lets
//                go of the store everywhere, and up again 96 clocks later.
//   0x03 CANCEL  status. The request is withdrawn at the end of a one byte
//                transaction: the clock of the converter stops, and what was
//                written is not a frame.
// status: bit 7 a frame is being written, bit 6 the last CAPTURE or CANCEL was
//         refused, bit 5 running, bit 4 a whole frame is in the store
// flags:  bit 0 addr + len outside the frame, bit 1 no whole frame in the store
//
// The store is written in the clock of the returned latch clock and read here,
// a block RAM with two ports (rtl/si3_frame_store.sv). It is read only behind
// `frozen`, a register of this clock that the completion of the frame reached
// through a synchronizer, and `frozen` drops the moment CAPTURE withdraws the
// request: a frame being written is never read as if it were whole.
//
// A byte that ends is answered two fast clocks later, with what the paths that
// get there keep to one or two levels of logic, as in the self-test port:
//   * the reply is chosen from registers and from the output of the block RAM,
//     which is always one byte ahead: the read pointer is set to addr with the
//     last byte of the request, and moves on at the end of every data byte;
//   * the range check of a READ compares the length with 16385 - addr, a number
//     kept in a register: the high byte of the length when it has arrived, the
//     upper six bits of the low byte while it comes in, two bits for the end;
//   * whether more data follows is a flag next to the count of bytes served;
//   * every register has its own enable, decoded from the slot and the bit
//     count while the byte is still coming in.
//
// The continuous receive path (si3_stream_port.sv) is a second protocol on
// the same lines. The synchronizers of the three lines and the output
// register are here and shared: this port sends the status in the first byte
// of every transaction, whatever the command byte turns out to be, and keeps
// out of the way from the second byte of one of its transactions on. The
// commands of the stream are not commands here: they change nothing below.
module si3_frame_port #(parameter [7:0] VERSION=8'h02)(
    input wire fast,running,sck,mosi,cs_n,output wire miso,
    // the three lines as synchronized here, for the stream port
    output wire synced,rise,fall,mosi_synced,
    // the reply of the stream port to the output register: `stream_own` that
    // a byte of its transaction is on the line or begins at the coming
    // falling edge of SCK, `stream_bit` the bit for that edge
    input wire stream_own,stream_bit,
    output reg want=0,input wire frozen,input wire [7:0] frame_count,
    input wire [7:0] frame_data,output reg [13:0] read_addr=0
);
    localparam NOP=8'h00,READ=8'h01,CAPTURE=8'h02,CANCEL=8'h03,FRAME_KBYTES=8'd16;

    // The three inputs only reach synchronizers
    (* ASYNC_REG="TRUE" *) reg [2:0] sck_sync=0,mosi_sync=0,cs_sync=3'b111;
    always @(posedge fast) begin
        sck_sync<={sck_sync[1:0],sck};mosi_sync<={mosi_sync[1:0],mosi};cs_sync<={cs_sync[1:0],cs_n};
    end
    reg sck_seen=0;
    always @(posedge fast) sck_seen<=sck_sync[2];
    wire sck_rise=sck_sync[2]&~sck_seen,sck_fall=~sck_sync[2]&sck_seen,selected=~cs_sync[2];
    assign rise=sck_rise;
    assign fall=sck_fall;
    reg was_selected=0;
    always @(posedge fast) was_selected<=selected;
    wire deselect=was_selected&&!selected; // the cycle CS_N is seen high again
    assign synced=selected;
    assign mosi_synced=mosi_sync[2];

    reg capture_refused=0;
    wire [7:0] status={want&&!frozen,capture_refused,running,frozen,4'b0000};
    // The first byte of every transaction, in a register of its own
    reg [31:0] status_word=0;
    always @(posedge fast) status_word<={status,24'b0};

    // The output register sits in the IOB: MISO leaves the pad with no logic
    // behind it, through one lookup table. In a transaction of the stream
    // port the bit on the line is the bit the stream port has ready, taken at
    // the falling edges of SCK and nowhere else, and held in between, so that
    // the line never moves at a rising edge; otherwise it is the top bit of
    // the shift register here, every clock, and low with no transaction. The
    // paths are registers and that one table: the bit of the stream port
    // comes the length of the port in the clock of the falling edge.
    (* IOB="TRUE" *) reg miso_bit=0;
    assign miso=miso_bit;

    // The request, byte by byte
    reg [7:0] rx_byte=0;
    wire [7:0] rx_next={rx_byte[6:0],mosi_sync[2]};
    // What the byte on its way in is, registered with its bits, and what the
    // command byte turned out to be
    reg rx_is_nop=0,rx_is_read=0,rx_is_capture=0,rx_is_cancel=0;
    reg is_nop=1,is_read=0,is_capture=0,is_cancel=0;
    reg [2:0] rx_bits=0;
    reg byte_full=0;            // eight bits came: the next falling edge ends a byte
    reg [3:0] bytes_in=0;       // complete bytes of the transaction
    // The byte on its way in, one hot: 0 to 4 a header byte, 5 the flags, 6 a
    // data byte. The one that just ended is kept the same way.
    reg [6:0] slot=7'b0000001,ended=0;
    always @(posedge fast) byte_full<=rx_bits==0;
    // Decoded while the byte comes in: the falling edge ends the byte, and the
    // slot says which registers take it
    wire [6:0] ready=slot&{7{byte_full}};
    wire go=sck_fall&&byte_full; // the byte in rx_byte is complete in this cycle

    reg [15:0] addr=0,length=0;
    reg in_buffer=0,frame_ok=0,data_ok=0;
    // Data bytes of the request served so far, in a counter that only counts,
    // and whether more data bytes follow the one just served: a flag next to it
    reg [15:0] served=0,served_plus1=0;
    reg more=0;
    always @(posedge fast) served_plus1<=served+16'd1;
    // The sum the read pointer needs, in a register of its own
    reg [13:0] read_addr_plus1=0;
    always @(posedge fast) read_addr_plus1<=read_addr+14'd1;

    // Whether the READ asked for lies in the frame: addr below 16384, at least
    // one byte, and a length below 16385 - addr, a number kept in a register
    // once the address has arrived. The high byte of the length is compared
    // when it has arrived; below the high byte of the room any low byte fits,
    // equal to it the low byte decides, above it nothing fits.
    reg outside_high=0;
    reg [15:0] room_plus1=0;
    reg len_below=0,len_equal=0;
    always @(posedge fast) begin
        outside_high<=addr[15:14]!=2'b00;
        room_plus1<=16'd16385-addr;
        len_below<=length[15:8]<room_plus1[15:8];
        len_equal<=length[15:8]==room_plus1[15:8];
    end
    // The low byte of len below the low byte of the room, in pieces: the upper
    // four bits and the next two from registers fed with every byte as it
    // comes in, valid well before the byte ends, the last two at the end
    reg hi_lt=0,hi_eq=0,mid_lt=0,mid_eq=0,zero_hi=0,below_mid=0;
    always @(posedge fast) begin
        hi_lt<=rx_byte[7:4]<room_plus1[7:4];hi_eq<=rx_byte[7:4]==room_plus1[7:4];
        mid_lt<=rx_byte[3:2]<room_plus1[3:2];mid_eq<=rx_byte[3:2]==room_plus1[3:2];
        zero_hi<=rx_byte[7:2]==6'b0;
        below_mid<=hi_lt||(hi_eq&&mid_lt);
    end
    wire low_below=below_mid||(hi_eq&&mid_eq&&rx_byte[1:0]<room_plus1[1:0]);
    wire nothing=length[15:8]==8'd0&&zero_hi&&rx_byte[1:0]==2'b0;
    wire request_inside=~outside_high&&!nothing&&(len_below||(len_equal&&low_below));

    // What NOP and READ answer the first bytes of a request, from registered
    // state while the byte is on its way in, held when it ends
    reg [7:0] nop_byte=8'h4d,read_byte=0,nop_held=0,read_held=0;
    always @(posedge fast) begin
        case (1'b1)
            slot[0]: begin nop_byte<=8'h50;read_byte<=frame_count;end
            slot[1]: begin nop_byte<=8'h4d;read_byte<=VERSION;end
            slot[2]: begin nop_byte<=VERSION;read_byte<=addr[15:8];end
            slot[3]: begin nop_byte<=frame_count;read_byte<=addr[7:0];end
            default: nop_byte<=8'd0;
        endcase
        if (go) begin nop_held<=nop_byte;read_held<=read_byte;end
    end

    // What the byte after the one that ended carries, from registers. The
    // first data byte is there whenever the request lies in a whole frame;
    // every later one only while `more` says the byte being sent exists
    wire [31:0] reply_wire=
        ended[5]?(data_ok?{frame_data,24'b0}:32'b0):
        ended[6]?(data_ok&&more?{frame_data,24'b0}:32'b0):
        {ended[4]?(is_nop?FRAME_KBYTES:is_read?{6'b000,~frame_ok,~in_buffer}:8'h00):is_nop?nop_held:is_read?read_held:8'h00,24'b0};
    reg [31:0] reply=0,shifted=0;
    reg reply_pending=0,loading=0,fall_shift=0;

    always @(posedge fast) begin
        // The shift register moves at the next falling edge inside a byte; at
        // the end of a byte the reply that was loaded takes its place
        fall_shift<=rx_bits!=0;
        if (sck_rise) begin
            rx_byte<=rx_next;rx_bits<=rx_bits+1'b1;
            rx_is_nop<=rx_next==NOP;rx_is_read<=rx_next==READ;
            rx_is_capture<=rx_next==CAPTURE;rx_is_cancel<=rx_next==CANCEL;
        end else if (go) begin
            if (bytes_in!=15) bytes_in<=bytes_in+1'b1; // stays at the last one
            ended<=slot;
            slot<=slot[6]?slot:{slot[5:0],1'b0};
            reply_pending<=1;
        end else if (!selected) begin
            // Idle: the counters start over
            slot<=7'b0000001;ended<=0;rx_bits<=0;bytes_in<=0;
            is_nop<=1;is_read<=0;is_capture<=0;is_cancel<=0;
        end
        // What the byte that ends writes. Each register group has its own
        // enable, decoded before the falling edge came.
        if (sck_fall&&ready[0]) begin
            is_nop<=rx_is_nop;is_read<=rx_is_read;is_capture<=rx_is_capture;is_cancel<=rx_is_cancel;
        end
        if (sck_fall&&ready[1]) addr[15:8]<=rx_byte;
        if (sck_fall&&ready[2]) addr[7:0]<=rx_byte;
        // The read pointer goes to addr: the output of the store is there
        // long before the first data byte is asked for
        if (sck_fall&&ready[3]) begin length[15:8]<=rx_byte;read_addr<=addr[13:0];end
        if (sck_fall&&ready[4]) begin
            length[7:0]<=rx_byte;in_buffer<=request_inside;frame_ok<=frozen;data_ok<=request_inside&&frozen;
            more<=request_inside;served<=0;
        end
        // The flags went out, the first data byte is being sent: the pointer
        // moves on to the byte after it
        if (sck_fall&&ready[5]) begin served<=0;more<=1;read_addr<=read_addr_plus1;end
        // At the end of every data byte, while the byte being sent exists: the
        // pointer moves on, and the count of bytes says whether the next one is
        // still inside the length
        if (sck_fall&&ready[6]&&more) begin
            served<=served_plus1;more<=served_plus1!=length;read_addr<=read_addr_plus1;
        end

        // The reply goes into its register one clock after the byte ended, and
        // from there into the shift register one clock later
        if (reply_pending) begin reply<=reply_wire;reply_pending<=0;loading<=1;end
        if (loading) begin shifted<=reply;loading<=0;end
        else if (sck_fall&&fall_shift) shifted<={shifted[30:0],1'b0};
        else if (!selected) shifted<=status_word; // the first byte of the next transaction
        // The output register: see the comment above it
        if (!selected) miso_bit<=0;
        else miso_bit<=stream_own?(sck_fall?stream_bit:miso_bit):shifted[31];
    end

    // CAPTURE and CANCEL run at the end of their transaction, and only when the
    // transaction was the one command byte. CAPTURE drops the request first:
    // the capture takes its permission away, the frame in the store is not a
    // whole one from here on, and the request comes back when the capture has
    // let go everywhere. The refusal is written apart from what a start writes.
    wire capture_first=is_capture||(go&&rx_is_capture&&bytes_in==0);
    wire capture_only=(is_capture&&bytes_in==1&&!go)||(go&&rx_is_capture&&bytes_in==0);
    wire cancel_first=is_cancel||(go&&rx_is_cancel&&bytes_in==0);
    wire cancel_only=(is_cancel&&bytes_in==1&&!go)||(go&&rx_is_cancel&&bytes_in==0);
    localparam [6:0] RESTART=7'd96;
    reg [6:0] restart=0;
    reg start_capture=0;
    always @(posedge fast) begin
        start_capture<=deselect&&capture_only&&running;
        if (start_capture) begin
            want<=0;restart<=RESTART;capture_refused<=0;
        end else if (restart!=0) begin
            if (restart==1) want<=1;
            restart<=restart-1'b1;
        end
        if (deselect&&cancel_only&&running) begin want<=0;restart<=0;capture_refused<=0;end
        if (deselect&&(capture_first||cancel_first)&&!((capture_only||cancel_only)&&running)) capture_refused<=1;
    end
endmodule
