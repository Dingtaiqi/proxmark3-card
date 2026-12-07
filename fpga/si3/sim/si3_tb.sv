`timescale 1ns/1ps
// PM3-Card-SI3 (R9B), si3_top in the simulator: the 40 MS/s path takes one
// frame of 16384 bytes, and the frame goes over the SPI of the nRF in chunks.
// The board is that of the bench of reports/硬件改版/PM3-Card-SI3-R9-采样验证
// (R9A-STA-13, 全地址读回/tap_all_addresses.sv): the converter U2 follows the
// clock the FPGA forwards, the latch U3 returns its clock as ADC_RETURN and
// puts its outputs on the eight lines, the converter turns the reproducible
// stream of the bench (xorshift32 from 94a7da31, the low byte) into samples.
// By default the delays are the nominal ones; CORNER_SLOW and CORNER_FAST
// take the two cases of stimulus.json.
// The master is the SPIM of the nRF52840 as in fpga/sim/selftest_tb.sv: 4 MHz
// with RATE_4M, else 8 MHz; MOSI valid 59 ns after the falling edge; MISO
// watched from 19 ns before the sampling edge to 18 ns after it, both ends
// included, by event, and read at five points.
// What is checked, against the stream of the bench and nothing of the design:
//   * the request alone does not start the converter: START_TEST is needed;
//   * a whole frame is announced, and every byte of it is the stream, read in
//     four chunks of 4096: the first and the last byte, the three boundaries
//     between the chunks, and all the others;
//   * the edges of the range of a READ;
//   * a CAPTURE over a whole frame replaces it;
//   * a frame being written reads as no data;
//   * a frame cancelled half way leaves no byte in the next one;
//   * the transmitters stay off, and the clock of the converter runs only in
//     a capture with START_TEST high.
// With SHORT defined only the ends of a frame and the neighbourhoods of the
// boundaries of the chunks are read, for the netlist with its delays, which
// runs slowly. With GATE defined the internals of the design are not looked at.
// Every transaction is written to trace.txt in the build directory, in the
// form mosi:miso, for tools/si3_trace_check.py to check once more.
module si3_tb;
`ifdef RATE_4M
    parameter real HALF_NS=125; // 4 MHz, the rate of the first board
`else
    parameter real HALF_NS=62.5; // 8 MHz, the most the nRF SPIM does
`endif
    parameter real MOSI_VALID_NS=59; // nRF52840 PS v1.1, 6.25.7.1, tSPIM,VMO
    localparam real SETUP_NS=19;     // tSPIM,SUMI, MISO to the sampling edge
    localparam real HOLD_NS=18;      // tSPIM,HMI, the sampling edge to MISO
    localparam real FAST_NS=1000.0/216.96,PHASE_NS=FAST_NS/8;
    // The stream has room for 105 ms of a converter clocking without a pause:
    // the request stays on after a frame is whole, as in the bench, until the
    // port withdraws it, so the converter runs through the read-out as well
    localparam FRAME_BYTES=16384,CHUNK_BYTES=4096,STREAM=4200000,VERSION=8'h02;
`ifdef CORNER_SLOW
    localparam integer PERIOD_HIGH=13750,ADC_DELAY=12000,Q_DELAY=10211,RET_DELAY=12457;
`elsif CORNER_FAST
    localparam integer PERIOD_HIGH=11250,ADC_DELAY=4050,Q_DELAY=1709,RET_DELAY=23593;
`else
    localparam integer PERIOD_HIGH=12500,ADC_DELAY=6200,Q_DELAY=4200,RET_DELAY=2200;
`endif

    reg CLK27=0;
    always #18.436578 CLK27=~CLK27;

    // The board of the bench, its delays in picoseconds as there
    reg refclk=0,permit=0,adcclk=0,regclk=0,retclk=0;
    wire forwarded;
    reg [7:0] data_bus=0,adc_code=0;
    reg [7:0] ref_data[0:STREAM-1];
    reg [7:0] conv_pipeline[0:3];
    integer tx_index=-1;
    realtime want_fell=-1e9; // when the request of the port last dropped
    initial begin
        integer unsigned x;x=32'h94a7da31;
        for (integer i=0;i<STREAM;i++) begin x^=x<<13;x^=x>>17;x^=x<<5;ref_data[i]=x[7:0];end
        for (integer i=0;i<4;i++) conv_pipeline[i]=0;
        forever begin refclk=1;#(PERIOD_HIGH/2000.0);refclk=0;#(12.5-PERIOD_HIGH/2000.0);end
    end
    // The register U3 gets its rising edge after the forwarded clock, the
    // converter U2 its own a little later; RETURN falls a delay after the
    // rising edge of the register and rises again half a period later
    always @(forwarded) begin
        regclk<=#5.6 forwarded;
        adcclk<=#(5.6+(ADC_DELAY==12000?6.079:1.348)) forwarded;
    end
    always @(posedge regclk) begin
        retclk<=#(RET_DELAY/1000.0) 0;
        retclk<=#(RET_DELAY/1000.0+12.5) 1;
    end
    always @(posedge adcclk) begin
        if (permit!==1'b1) $fatal(1,"the clock of the converter ran without START_TEST");
`ifndef GATE
        // The request drops first when a capture starts over or is cancelled;
        // the clock of the converter has to follow within a microsecond
        if (dut.want!==1'b1 && $realtime-want_fell>1000)
            $fatal(1,"the clock of the converter ran %0.0f ns without a capture being asked for",$realtime-want_fell);
`endif
        tx_index=tx_index+1;
        for (integer i=0;i<8;i++) adc_code[i]<=#((ADC_DELAY-65*i)/1000.0) conv_pipeline[3][i];
        for (integer i=3;i>0;i--) conv_pipeline[i]<=conv_pipeline[i-1];
        conv_pipeline[0]<=ref_data[tx_index];
    end
    for (genvar i=0;i<8;i=i+1) always @(posedge regclk) data_bus[i]<=#((Q_DELAY-70*i)/1000.0) adc_code[i];

    reg SPI_SCK=0,SPI_MOSI=0,SPI_CS_N=1;
    wire SPI_MISO,TX_HF,TX_LF,LF_TUNE_EN,LF_TUNE_A0,LF_TUNE_A1;
    wire [3:0] TXOE_N;
    si3_top dut(CLK27,refclk,retclk,permit,data_bus,forwarded,SPI_SCK,SPI_MOSI,SPI_CS_N,SPI_MISO,
                TX_HF,TX_LF,TXOE_N,LF_TUNE_EN,LF_TUNE_A0,LF_TUNE_A1);
    // The four TXOE_N are high, the driver off; the tuning switch of the LF
    // path is disabled; nothing else moves the analog front end
    always @(posedge CLK27) if (TXOE_N!==4'b1111||TX_HF!==0||TX_LF!==0||LF_TUNE_EN!==0||LF_TUNE_A0!==0||LF_TUNE_A1!==0)
        $fatal(1,"a transmitter output is enabled");

    // The clock of the converter as the board sees it: how long it was high
    // and low, and its period
    realtime last_pos=0,last_neg=0;
    real hi_min=1e9,hi_max=0,lo_min=1e9,lo_max=0,period_min=1e9,period_max=0;
    integer pulses=0;
    always @(posedge forwarded) begin
        if (last_neg>0&&$realtime-last_neg<20) begin
            if ($realtime-last_neg<lo_min) lo_min=$realtime-last_neg;
            if ($realtime-last_neg>lo_max) lo_max=$realtime-last_neg;
        end
        if (last_pos>0&&$realtime-last_pos<30) begin
            if ($realtime-last_pos<period_min) period_min=$realtime-last_pos;
            if ($realtime-last_pos>period_max) period_max=$realtime-last_pos;
        end
        last_pos=$realtime;pulses++;
    end
    always @(negedge forwarded) begin
        if (last_pos>0&&$realtime-last_pos<20) begin
            if ($realtime-last_pos<hi_min) hi_min=$realtime-last_pos;
            if ($realtime-last_pos>hi_max) hi_max=$realtime-last_pos;
        end
        last_neg=$realtime;
    end
    // When the port asks and when it has a whole frame
    realtime t_asked=0,t_whole=0;
`ifndef GATE
    always @(posedge dut.want) t_asked=$realtime;
    always @(negedge dut.want) want_fell=$realtime;
    always @(posedge dut.frozen) t_whole=$realtime;
`endif

    // In the build directory: the path of a plusarg does not survive cmd.exe
    localparam TRACE="trace.txt";
    integer trace;

    // The master. When MISO moves, against the falling edge before it, CS_N
    // or SCK: the earliest and the latest move over the run.
    realtime fell_at=0,last_move=-1e9;
    real early=1e6,late=0,d;
    integer moves=0;
    always @(negedge SPI_CS_N) fell_at=$realtime;
    always @(negedge SPI_SCK) fell_at=$realtime;
    // The window of the host at the sampling edge that is coming, watched by
    // event from SETUP_NS before it to HOLD_NS after it, both ends included,
    // with half a time step of tolerance. A move in it fails the run, and so
    // does X or Z. Both ends are fixed at the falling edge before. How long
    // MISO had been stable when the window opened, and how long it stayed so
    // after it closed, the least over the run and at which bit.
    realtime edge_at=0,window_from=-1e9,window_until=-1e9,time_step=0;
    integer window_moves=0,edges=0;
    integer j=0,bits=0,length_now=0,transactions=0;
    real quiet=1e9,hold=1e9;
    integer quiet_j=0,quiet_bits=0,quiet_transactions=0,hold_j=0,hold_bits=0,hold_transactions=0;
    reg hold_pending=0;
    always @(SPI_MISO) begin
        if (!SPI_CS_N) begin
            d=$realtime-fell_at;moves++;
            if (d<early) early=d;
            if (d>late) late=d;
        end
        last_move=$realtime;
        if ($realtime>=window_from-time_step/2&&$realtime<=window_until+time_step/2) begin
            window_moves++;
            $fatal(1,"MISO %s inside the window of the host, %0.3f ns from the sampling edge of byte %0d bit %0d of transaction %0d: %b",
                   $isunknown(SPI_MISO)?"is X or Z":"moves",$realtime-edge_at,j,bits,transactions,SPI_MISO);
        end
        if (hold_pending&&$realtime>window_until+time_step/2) begin
            hold_pending=0;
            if ($realtime-window_until<hold) begin
                hold=$realtime-window_until;hold_j=j;hold_bits=bits;hold_transactions=transactions;
            end
        end
    end

    localparam MAX_BYTES=CHUNK_BYTES+6;
    reg [7:0] mosi[0:MAX_BYTES-1],miso[0:MAX_BYTES-1];
    reg [7:0] rx_mosi,rx_miso;
    string text;

    // One bit, as the master sees it. Mode 0: MOSI changes after the falling
    // edge and is read by the slave at the rising one, MISO the other way
    // round. MISO is read at five points of the window, its two ends among
    // them, and watched by event over all of it.
    task bit_of_master(input mosi_bit);
        reg seen,first;
        begin
            SPI_SCK=0; // the falling edge
            edge_at=$realtime+HALF_NS;
            window_from=edge_at-SETUP_NS;window_until=edge_at+HOLD_NS;
            SPI_MOSI<=#MOSI_VALID_NS mosi_bit;
            #(HALF_NS-SETUP_NS);
            first=SPI_MISO;
            if ($realtime-last_move<quiet) begin
                quiet=$realtime-last_move;quiet_j=j;quiet_bits=bits;quiet_transactions=transactions;
            end
            #(SETUP_NS/2);seen=SPI_MISO;
            if (seen!==first) $fatal(1,"MISO moves inside the window of the host, before its sampling edge: byte %0d bit %0d",j,bits);
            #(SETUP_NS/2);SPI_SCK=1; // the sampling edge
            // The window that just closed, and the bit it belongs to
            hold_j=j;hold_bits=bits;hold_transactions=transactions;hold_pending=1;edges++;
            rx_miso={rx_miso[6:0],SPI_MISO};rx_mosi={rx_mosi[6:0],SPI_MOSI};
            if (SPI_MISO!==first) $fatal(1,"MISO moves inside the window of the host, at its sampling edge: byte %0d bit %0d",j,bits);
            #(HOLD_NS/2);seen=SPI_MISO;
            if (seen!==first) $fatal(1,"MISO moves inside the window of the host, after its sampling edge: byte %0d bit %0d",j,bits);
            #(HOLD_NS/2);seen=SPI_MISO;
            if (seen!==first) $fatal(1,"MISO moves inside the window of the host, at its end: byte %0d bit %0d",j,bits);
            #(HALF_NS-HOLD_NS);
        end
    endtask

    task transaction(input integer length);
        begin
            // Against the fast clock: after an edge of CLK27, by one of eight phases
            length_now=length;
            @(posedge CLK27);#(PHASE_NS*(transactions%8));
            SPI_CS_N=0;#500;text="";
            for (j=0;j<length;j=j+1) begin
                for (bits=7;bits>=0;bits=bits-1) bit_of_master(mosi[j][bits]);
                miso[j]=rx_miso;
                text={text,$sformatf("%02x:%02x",rx_mosi,rx_miso)};if (j<length-1) text={text," "};
            end
            // The last falling edge, and CS_N high with it, as the master does
            SPI_SCK=0;SPI_CS_N=1;
            // MISO reads low again once the port is not selected
            #200;if (SPI_MISO!==0)$fatal(1,"MISO driven while CS_N is high");
            #4800; // with the 200 ns: a restart of the capture takes under 5 us
            $fdisplay(trace,text);transactions++;
        end
    endtask

    // The commands. The reply is in miso after the transaction.
    // status, 'P', 'M', version, frame_count, kbytes, then 0
    task nop;
        begin
            for (integer i=0;i<7;i++) mosi[i]=8'h00;
            transaction(7);
        end
    endtask
    // The count of completed frames is the fifth byte of a NOP
    function [7:0] count_of;
        count_of=miso[4];
    endfunction
    task capture;
        begin mosi[0]=8'h02;transaction(1);end
    endtask
    task cancel;
        begin mosi[0]=8'h03;transaction(1);end
    endtask
    // READ addr, len: the header is five bytes, the flags come in byte 5 and
    // data byte n in byte 6+n
    task read(input integer addr,input integer len);
        begin
            mosi[0]=8'h01;mosi[1]=addr[15:8];mosi[2]=addr[7:0];mosi[3]=len[15:8];mosi[4]=len[7:0];
            for (integer i=5;i<len+6;i++) mosi[i]=8'h00;
            transaction(len+6);
        end
    endtask

    // The bytes of a READ against the stream of the bench behind `base`
    integer checks=0,errors=0,first_error=-1;
    task check_bytes(input integer addr,input integer len,input integer base);
        begin
            for (integer i=0;i<len;i++) begin
                checks++;
                if (miso[6+i]!==ref_data[base+addr+i]) begin errors++;if (first_error<0) first_error=addr+i;end
            end
        end
    endtask
    // The header of a READ of a whole frame
    task check_header(input integer addr);
        begin
            if (miso[0][7]!==1'b0||miso[0][6]!==1'b0||miso[0][4]!==1'b1||miso[2]!==VERSION
                ||miso[3]*256+miso[4]!==addr||miso[5]!==8'h00)
                $fatal(1,"the header of the read of %0d: status %02x version %02x address %02x%02x flags %02x",addr,miso[0],miso[2],miso[3],miso[4],miso[5]);
        end
    endtask
    // A frame asked for at `anchor` on the stream, and waited for. The host
    // reads the status first, then asks for the frame and polls until it is
    // whole: the order of the frame command of the firmware (src/pm3_core.c,
    // si3_frame) on the same lines
    integer anchor=-1,first_index=-1,polls=0;
    task whole_frame(input integer count);
        begin
            nop();
            anchor=tx_index;
`ifdef GATE
            t_asked=$realtime;
`endif
            capture();
            polls=0;nop();
            while (miso[0][4]!==1'b1) begin
                polls++;
                if (polls>3000) $fatal(1,"no whole frame: status %02x after %0d edges of the converter",miso[0],tx_index);
                nop();
            end
`ifdef GATE
            t_whole=$realtime;
`endif
            if (miso[0]!==8'h30||miso[3]!==VERSION||count_of!==count[7:0]||miso[5]!==8'd16)
                $fatal(1,"the whole frame %0d: status %02x, version %02x, count %0d, kbytes %0d",count,miso[0],miso[3],count_of,miso[5]);
        end
    endtask
    // Where on the stream the frame begins: the one place between the anchor
    // and the end of the run of the converter where the first eight bytes fit
    task find_start;
        integer matching,base,good;
        begin
            matching=0;first_index=-1;
            for (base=(anchor>0?anchor:0);base<=tx_index-FRAME_BYTES;base++) begin
                good=1;
                for (integer i=0;i<8;i++) if (miso[6+i][6:0]!==ref_data[base+i][6:0]) good=0;
                if (good) begin matching++;first_index=base;end
            end
            if (matching!=1) $fatal(1,"the first eight bytes fit the stream at %0d places between %0d and %0d",matching,anchor,tx_index);
        end
    endtask
    // A whole frame in four chunks, every byte against the stream; `keep`
    // copies it aside
    reg [7:0] frame_one[0:FRAME_BYTES-1];
    task read_frame(input integer base,input integer keep);
        begin
            for (integer c=0;c<4;c++) begin
                read(c*CHUNK_BYTES,CHUNK_BYTES);
                check_header(c*CHUNK_BYTES);
                check_bytes(c*CHUNK_BYTES,CHUNK_BYTES,base);
                if (keep) for (integer i=0;i<CHUNK_BYTES;i++) frame_one[c*CHUNK_BYTES+i]=miso[6+i];
            end
        end
    endtask
    // The ends of a frame and the neighbourhoods of the boundaries of its chunks
    task read_frame_ends(input integer base);
        begin
            read(0,64);check_header(0);check_bytes(0,64,base);
            for (integer c=1;c<4;c++) begin
                read(c*CHUNK_BYTES-16,32);check_header(c*CHUNK_BYTES-16);check_bytes(c*CHUNK_BYTES-16,32,base);
            end
        read(FRAME_BYTES-64,64);check_header(FRAME_BYTES-64);check_bytes(FRAME_BYTES-64,64,base);
    end
    endtask
    // A READ inside a whole frame: flags 0 and the bytes of the stream behind `base`
    task edge_inside(input integer addr,input integer len,input integer base);
        begin
            read(addr,len);check_header(addr);check_bytes(addr,len,base);
        end
    endtask
    // A READ outside it: the OUTSIDE flag and no data byte
    task edge_outside(input integer addr,input integer len);
        begin
            read(addr,len);
            if (miso[5][0]!==1'b1) $fatal(1,"%0d bytes from %0d are inside the frame: flags %02x",len,addr,miso[5]);
            for (integer i=0;i<len;i++)
                if (miso[6+i]!==8'h00) $fatal(1,"the read of %0d bytes from %0d is outside and still gives data: %02x",len,addr,miso[6+i]);
        end
    endtask

    integer checkpoint=0,same=0,start_one=-1,start_two=-1;
    realtime t_read=0,t_back=0;
    initial begin
        realtime t0;
        if (MOSI_VALID_NS>=HALF_NS) $fatal(1,"MOSI would not be valid at the rising edge of SCK");
        // One time step of this simulation
        t0=$realtime;#1step;time_step=$realtime-t0;
        trace=$fopen(TRACE,"w");
        // The MMCM locks, the design runs: the port says so with RUNNING
        wait (dut.startup[2]===1'b1);
        #1000;

        // 1. Nothing was asked for: the port of SI2 would answer the same
        //    first bytes, with its own version and count of kbytes
        nop();
        if (miso[0]!==8'h20||miso[1]!==8'h50||miso[2]!==8'h4d||miso[3]!==VERSION||miso[4]!==8'd0||miso[5]!==8'd16||miso[6]!==8'd0)
            $fatal(1,"the idle status: %02x %02x %02x %02x %02x %02x %02x",miso[0],miso[1],miso[2],miso[3],miso[4],miso[5],miso[6]);

        // 2. The request alone does not start the converter: START_TEST is needed
        capture();#30000;
        nop();
        if (miso[0]!==8'ha0) $fatal(1,"a capture is asked for without START_TEST: status %02x",miso[0]);
        if (tx_index!=-1) $fatal(1,"the clock of the converter ran without START_TEST: %0d edges",tx_index+1);
        cancel();#2000;
        nop();
        if (miso[0]!==8'h20||tx_index!=-1) $fatal(1,"after CANCEL: status %02x",miso[0]);
        // A CAPTURE of two bytes is refused; a proper one clears the refusal
        mosi[0]=8'h02;mosi[1]=8'h00;transaction(2);
        nop();
        if (miso[0][6]!==1'b1) $fatal(1,"a CAPTURE of two bytes was not refused: %02x",miso[0]);
        capture();#2000;
        nop();
        if (miso[0]!==8'ha0) $fatal(1,"a proper CAPTURE did not clear the refusal: %02x",miso[0]);
        cancel();#2000;

        // 3. The first whole frame
        permit=1;
        whole_frame(1);
        $display("frame 1: whole %0.0f ns after the request rose%0s, after %0d polls of the status; the samples alone are 409600 ns at 40 MS/s",
                 t_whole-t_asked,
`ifdef GATE
                 " (as first seen by a poll, an upper bound)",
`else
                 "",
`endif
                 polls);
        read(0,8);check_header(0);find_start;start_one=first_index;
`ifdef SHORT
        read_frame_ends(first_index);
`else
        t_read=$realtime;read_frame(first_index,1);t_back=$realtime;
`endif
        if (errors!=0) $fatal(1,"frame 1: %0d of %0d bytes differ, the first at %0d",errors,checks,first_error);
        $display("frame 1: from index %0d of the stream, %0d bytes read and none differs",start_one,checks);

        // 4. The edges of the range of a READ
        read(FRAME_BYTES,1);
        if (miso[5][0]!==1'b1||miso[6]!==8'h00) $fatal(1,"an address of 16384 is inside the frame: flags %02x",miso[5]);
        read(0,0);
        if (miso[5][0]!==1'b1) $fatal(1,"a length of 0 is inside the frame: flags %02x",miso[5]);
        read(FRAME_BYTES-1,1);
        if (miso[5]!==8'h00||miso[6]!==ref_data[start_one+FRAME_BYTES-1]) $fatal(1,"the last byte alone: flags %02x data %02x",miso[5],miso[6]);
        read(FRAME_BYTES-1,2);
        if (miso[5][0]!==1'b1) $fatal(1,"two bytes from 16383 are inside the frame: flags %02x",miso[5]);
        read(FRAME_BYTES-4,4);
        if (miso[5]!==8'h00) $fatal(1,"four bytes from 16380 are outside the frame: flags %02x",miso[5]);
        read(FRAME_BYTES-4,5);
        if (miso[5][0]!==1'b1) $fatal(1,"five bytes from 16380 are inside the frame: flags %02x",miso[5]);
        // The end of the frame once more, with lengths of which bits 3 to 1
        // differ: the port of SI2 compares two of these bits against the wrong
        // two of the room there, and refuses reads that end one to three bytes
        // before the end while it lets through reads that end as many after
        // it (proxmark3-card/README.md, the self-test port of SI2)
        edge_inside(FRAME_BYTES-6,6,start_one);
        edge_inside(FRAME_BYTES-7,7,start_one);
        edge_inside(FRAME_BYTES-5,5,start_one);
        edge_inside(FRAME_BYTES-2,2,start_one);
        edge_inside(FRAME_BYTES-8,8,start_one);
        edge_outside(FRAME_BYTES-6,7);
        edge_outside(FRAME_BYTES-5,6);
        edge_outside(FRAME_BYTES-2,3);
        edge_outside(FRAME_BYTES-6,10);
        edge_outside(FRAME_BYTES-4,8);
        edge_outside(FRAME_BYTES-1,8);
`ifndef SHORT
        // The same around a length of 256, where the high byte of the length decides
        edge_inside(FRAME_BYTES-256,256,start_one);
        edge_outside(FRAME_BYTES-256,257);
        edge_inside(FRAME_BYTES-257,257,start_one);
        edge_outside(FRAME_BYTES-257,258);
`endif

        // 5. A CAPTURE over a whole frame replaces it
        whole_frame(2);
        read(0,8);check_header(0);find_start;
        if (first_index==start_one) $fatal(1,"the second frame begins where the first one did");
`ifdef SHORT
        read_frame_ends(first_index);
`else
        read(FRAME_BYTES-8,8);check_bytes(FRAME_BYTES-8,8,first_index);
`endif
        if (errors!=0) $fatal(1,"frame 2: %0d of %0d bytes differ, the first at %0d",errors,checks,first_error);
        $display("frame 2: from index %0d of the stream, a CAPTURE over a whole frame, %0d bytes read and none differs",first_index,checks);

        // 6. A frame being written reads as no data, and one cancelled half
        //    way leaves nothing in the next one
        capture();
        read(0,8);
        if (miso[0][7]!==1'b1||miso[5][1]!==1'b1||miso[5]!==8'h02)
            $fatal(1,"a frame being written: status %02x flags %02x",miso[0],miso[5]);
        check_zeros8;
        #100000;
        cancel();#2000;
        checkpoint=tx_index;#5000;
        if (tx_index!=checkpoint) $fatal(1,"the clock of the converter ran on after CANCEL");
        nop();
        if (miso[0]!==8'h20) $fatal(1,"after the CANCEL of a frame half written: status %02x",miso[0]);
        read(0,4);
        if (miso[5][1]!==1'b1) $fatal(1,"after a CANCEL a read gives data: flags %02x",miso[5]);
        check_zeros4;
        whole_frame(3);
        read(0,8);check_header(0);find_start;start_two=first_index;
        if (start_two==start_one) $fatal(1,"the frame after the cancelled one begins where the first one did");
`ifdef SHORT
        read_frame_ends(first_index);
`else
        t_read=$realtime;read_frame(first_index,0);t_back=$realtime;
        same=0;
        for (integer i=0;i<FRAME_BYTES;i++) begin
            checks++;
            if (frame_one[i]===ref_data[start_two+i]) same++;
        end
`endif
        if (errors!=0) $fatal(1,"frame 3: %0d of %0d bytes differ, the first at %0d",errors,checks,first_error);
        $display("frame 3: from index %0d of the stream, the frame after one cancelled half way, %0d bytes read and none differs: no byte of the cancelled frame or of the older ones is left",start_two,checks);
`ifndef SHORT
        $display("the first frame and the third are different stretches of the stream: %0d of 16384 bytes of the first are what the third has at the same address, about 64 by chance",same);
`endif

        $fclose(trace);
        $display("ADC clock at the board: %0d pulses, high %0.1f..%0.1f ns, low %0.1f..%0.1f ns, period %0.1f..%0.1f ns",
                 pulses,hi_min,hi_max,lo_min,lo_max,period_min,period_max);
        $display("capture: the last frame was whole %0.0f ns after its request rose, against 409600 ns for the 16384 samples alone; the request stays on after that, the converter keeps running until the port withdraws it",
                 t_whole-t_asked);
        $display("MISO moves %0d times, %0.1f .. %0.1f ns after the falling edge before it, CS_N or SCK",moves,early,late);
        $display("host window: %0d sampling edges, half period %0.1f ns, MISO stable from 19 ns before to 18 ns after each, for %0.1f ns at the least; MOSI valid %0.0f ns after the falling edge",
                 edges,HALF_NS,quiet,MOSI_VALID_NS);
        $display("window monitor: %0d sampling edges watched by event, the two ends of the window included; %0d moves of MISO, %0d in a window; one time step %0.4f ns",
                 edges,moves,window_moves,time_step);
        $display("window margins: setup side %0.3f ns to spare at the least, MISO moved %0.3f ns before its sampling edge, byte %0d bit %0d of transaction %0d; hold side %0.3f ns to spare at the least, MISO moved %0.3f ns after its sampling edge, byte %0d bit %0d of transaction %0d",
                 quiet,quiet+SETUP_NS,quiet_j,quiet_bits,quiet_transactions,hold,hold+HOLD_NS,hold_j,hold_bits,hold_transactions);
`ifdef SHORT
        $display("readout: the ends of a frame only in this run, the whole of it in the run without SHORT");
`else
        $display("readout: 16384 bytes in four chunks of 4096 took %0.0f ns at the pins of the host, %0.0f bytes a second; the converter samples 40.0 MB a second, so a frame caught in 409.6 us takes %0.1f ms to read over this SPI, %0.0f times longer",
                 t_back-t_read,16384e9/(t_back-t_read),(t_back-t_read)/1e6,(t_back-t_read)/409600);
`endif
        $display("si3_tb: PASS, %0d transactions, %0d bytes of frames against the stream of the bench, %0d differ; trace in %0s",transactions,checks,errors,TRACE);
        $finish;
    end
    task check_zeros8;
        begin
            for (integer i=0;i<8;i++) if (miso[6+i]!==8'h00) $fatal(1,"a read outside a whole frame gives data: %02x at %0d",miso[6+i],i);
        end
    endtask
    task check_zeros4;
        begin
            for (integer i=0;i<4;i++) if (miso[6+i]!==8'h00) $fatal(1,"a read after a CANCEL gives data: %02x at %0d",miso[6+i],i);
        end
    endtask
`ifdef DEBUG_CAPTURE
    // The writes of the store and the replies of the port, the first of each
    always @(posedge dut.wr_clk) if (dut.wr_en===1'b1 && dut.wr_addr<6)
        $display("DEBUG write %0t addr %0d data %02x; sampled %02x, adc_d %02x, warm %0d",$realtime,dut.wr_addr,dut.wr_data,dut.capture.sampled,data_bus,dut.capture.warm);
    integer shown=0;
    always @(posedge dut.fast) if (dut.frame_port.reply_pending && (dut.frame_port.ended[5]|dut.frame_port.ended[6]) && shown<12) begin
        shown++;
        $display("DEBUG reply %0t ended %b data_ok %b more %b frame_data %02x read_addr %0d in_buffer %b",$realtime,dut.frame_port.ended,dut.frame_port.data_ok,dut.frame_port.more,dut.frame_data,dut.read_addr,dut.frame_port.in_buffer);
    end
`endif
    // No lock, no test; and no run of 500 ms
    initial begin #1000000;if (dut.startup[2]!==1'b1)$fatal(1,"the clock did not lock in 1 ms");end
    initial begin #500000000;$fatal(1,"timeout after %0d transactions, %0d edges of the converter",transactions,tx_index);end
endmodule
