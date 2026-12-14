`timescale 1ns/1ps
// PM3-Card-SI3 (R9B), si3_top in the simulator: the continuous receive path,
// from the pins of the converter over the decimator and the buffer to the SPI
// of the nRF, with the frame port as it was next to it. The board and the
// master are those of fpga/si3/sim/si3_tb.sv: the converter follows the clock
// the FPGA forwards, the latch returns it, the master is the SPIM of the
// nRF52840, its window watched by event.
// The bench is built once and runs what stream_cfg.txt in the working
// directory says, a `name value` a line:
//   scenario  iq | protocol | overflow | pause | throughput | rate | negative
//   half_ns   half the period of SCK: 125 is 4 MHz, 62.5 is 8 MHz, 31.25 is 16, 15.625 is 32
//   host      ps, the numbers of nRF52840 PS v1.1 6.25.7.1 (MISO set up 19 ns
//             before the sampling edge, held 18 ns after it, MOSI valid 59 ns
//             after the falling edge), or ideal, none of the three
//   mode      1 the I/Q of the samples, 2 the stream of 1695000 bytes a second,
//             3 the same as fast as the buffer takes it
//   gap_ns    CS_N high between two transactions, 4800 after 200 of the master
//   pause_us, preroll_us, post_us, drain_us   the pause of the host and what
//             it reads before and after it; pauses.txt, a pause a line, for
//             several in a row
//   batches   how many batches a measurement of the throughput runs; polls, a
//             STATUS before every batch if 1; slow_us, a sleep after every
//             batch, the host slowed down on purpose
//   batch     pairs a READ asks for, 128; samples, how many codes a case of the
//             model runs, 64000; dump 1, the pairs of a stream of the I/Q of
//             the codes of the bench go to iq_rtl_stream.txt for the model
//   steps     the steps of the protocol scenario, all ten or the first seven
//             (a netlist is slow)
// What is checked, against the model of tools/si3_iq_model.py and the numbers
// of the sources and nothing of the design:
//   * iq: every pair of the fourteen cases of the model through the whole
//     path, read while the stream runs, the pairs written to iq_rtl_<case>.txt
//     for the model to compare; and the clock stopping in the middle of two;
//   * protocol: the capability probe, the frame commands as they were, START
//     refused and taken, a session begun with the clock a pulse at a time
//     (the first pair, number 0), a transaction cut after the I of a pair,
//     inside its Q and after the eighth rising edge of it, an empty read and a
//     retry, STOP keeping what is there, a START over in the mode as fast as
//     the buffer takes it, the clock stopping with the permission in the
//     middle of a stream and coming back, a frame captured while the stream
//     runs, the frame port alone again;
//   * overflow: the host away while the buffer fills, then draining;
//   * pause: the host away for a time, how much was lost and where;
//   * throughput: the source faster than the line, the host reading without
//     a stop: the bytes a second, headers, polls and gaps included;
//   * rate: a short stream at the SCK the configuration says;
//   * negative: a byte wrong, a pair missing and a host slowed down to
//     overflow, put there on purpose: the checks have to see them.
// The clock of the converter comes from the bench with the permission, and
// the steps of the protocol that want the buffer to hold one pair exactly
// give it a pulse at a time (one_pair, below). With the source running on, a
// reader never finds the buffer empty, whatever its speed: what it takes out
// is made again while it reads. A reader that stops at an empty batch is for
// a stream that was stopped, or a clock that stands.
// Every transaction is written to trace.txt, mosi:miso, for
// tools/si3_trace_check.py; one cut inside a byte ends with `|bits m:b`.
module si3_stream_tb;
    localparam real FAST_NS=1000.0/216.96,PHASE_NS=FAST_NS/8;
    localparam integer PERIOD_HIGH=12500,ADC_DELAY=6200,Q_DELAY=4200,RET_DELAY=2200;
    localparam STREAM=4200000,FRAME_BYTES=16384,CHUNK_BYTES=4096,VERSION=8'h02;
    localparam SAMPLES=64000,BUFFER_BYTES=16384,BLOCK_PAIRS=128;

    reg CLK27=0;
    always #18.436578 CLK27=~CLK27;

    // The board of the bench, its delays in picoseconds as there. With
    // `vector_on` the converter makes the codes of a case of the model instead
    // of the stream of the bench, one a clock from the first
    reg refclk=0,permit=0,adcclk=0,regclk=0,retclk=0;
    wire forwarded;
    reg [7:0] data_bus=0,adc_code=0;
    reg [7:0] ref_data[0:STREAM-1];
    reg [7:0] codes[0:SAMPLES-1];
    reg [7:0] conv_pipeline[0:3];
    reg vector_on=0;
    integer tx_index=-1,vec_count=0;
    // The codes of a case of the model, 64000 unless the configuration says
    // fewer (a netlist is slow); DUMP: the pairs of a stream of the I/Q of the
    // codes of the bench go to iq_rtl_stream.txt as well, for the model over a
    // long stream; STEPS: the steps of the protocol scenario it runs, all ten
    // or the first seven
    integer SAMPLES_N=SAMPLES,DUMP=0,STEPS=10;
    reg clock_asked=0;         // a frame or the stream asks for the clock, see below
    realtime ask_fell=-1e9;     // when the last request for the clock went
    realtime permit_fell=-1e9;  // and when the last permission went
    initial begin
        integer unsigned x;x=32'h94a7da31;
        for (integer i=0;i<STREAM;i++) begin x^=x<<13;x^=x>>17;x^=x<<5;ref_data[i]=x[7:0];end
        for (integer i=0;i<4;i++) conv_pipeline[i]=0;
        for (integer i=0;i<SAMPLES;i++) codes[i]=8'h80;
        forever begin refclk=1;#(PERIOD_HIGH/2000.0);refclk=0;#(12.5-PERIOD_HIGH/2000.0);end
    end
    // The register U3 gets its rising edge after the forwarded clock, the
    // converter U2 its own a little later; RETURN falls a delay after the
    // rising edge of the register and rises again half a period later
    always @(forwarded) begin
        regclk<=#5.6 forwarded;
        adcclk<=#6.948 forwarded;
    end
    always @(posedge regclk) begin
        retclk<=#2.2 0;
        retclk<=#14.7 1;
    end
    always @(posedge adcclk) begin
        // The permission gone, the clock of the converter runs two or three
        // clocks more, the time of its synchronizer in the FPGA
        if (permit!==1'b1&&$realtime-permit_fell>200) $fatal(1,"the clock of the converter ran %0.0f ns without START_TEST",$realtime-permit_fell);
`ifndef GATE
        // The clock follows a request, a frame or the stream, and stops when
        // the request goes: within a microsecond
        if (clock_asked!==1'b1&&$realtime-ask_fell>1000)
            $fatal(1,"the clock of the converter ran %0.0f ns with nothing asking for it",$realtime-ask_fell);
`endif
        tx_index=tx_index+1;
        if (vector_on) vec_count=vec_count+1;
        for (integer i=0;i<8;i++) adc_code[i]<=#((ADC_DELAY-65*i)/1000.0) conv_pipeline[3][i];
        for (integer i=3;i>0;i--) conv_pipeline[i]<=conv_pipeline[i-1];
        conv_pipeline[0]<=vector_on?(vec_count<SAMPLES_N?codes[vec_count]:8'h80):ref_data[tx_index];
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
`ifndef GATE
    // A pair is counted by the producer in the clock its Q goes into the buffer,
    // never before: the count is held against the commits, clock by clock, the
    // clock standing still included. Counted a clock sooner, a stop of the clock
    // of the converter in between would hand the port a pair whose Q is not there.
    // The names are those of the RTL: a netlist has others
    integer q_commits=0;
    always @(posedge dut.wr_clk) begin
        if (!dut.producer.over&&dut.producer.written!==q_commits)
            $fatal(1,"the producer counts %0d pairs, %0d of them have their Q in the buffer",dut.producer.written,q_commits);
        if (dut.producer.over) q_commits<=0;
        else if (dut.producer.q_out) q_commits<=q_commits+1;
    end
`endif
    always @(*) clock_asked=dut.want||(dut.stream_on&&dut.stream_go);
    always @(negedge clock_asked) ask_fell=$realtime;
    always @(negedge permit) permit_fell=$realtime;
    // Where a stream of the codes of the bench begins: the clock of the
    // converter at its first valid sample, for the model to start there
    always @(posedge dut.sample_valid) if (!vector_on) $display("stream: the first valid sample came with clock %0d of the converter",tx_index);

    // In the build directory: the path of a plusarg does not survive cmd.exe
    localparam TRACE="trace.txt";
    integer trace;

    // The master. When MISO moves, against the falling edge before it, CS_N
    // or SCK: the earliest and the latest move over the run.
    real HALF_NS=125,SETUP_NS=19,HOLD_NS=18,MOSI_VALID_NS=59;
    integer GAP_NS=4800;
    realtime fell_at=0,last_move=-1e9;
    real early=1e6,late=0,d;
    integer moves=0;
    always @(negedge SPI_CS_N) fell_at=$realtime;
    always @(negedge SPI_SCK) fell_at=$realtime;
    // The window of the host at the sampling edge that is coming, watched by
    // event from SETUP_NS before it to HOLD_NS after it, both ends included,
    // with half a time step of tolerance. A move in it fails the run, and so
    // does X or Z. How long MISO had been stable when the window opened, and
    // how long it stayed so after it closed, the least over the run.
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

    localparam MAX_BYTES=4102;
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
`ifdef DEBUG_STREAM
            $display("SAMPLE %0t byte %0d bit %0d = %b (rx_miso now %02x)",$realtime,j,bits,SPI_MISO,{rx_miso[6:0],SPI_MISO});
`endif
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
            #GAP_NS;
            $fdisplay(trace,text);transactions++;
        end
    endtask

    // A transaction cut short: `whole` bytes and `last_bits` bits of one more,
    // 0 to 8. With 8 the eighth rising edge has come and CS_N goes high while
    // SCK is still high: no falling edge ends that byte.
    task automatic transaction_cut(input integer whole,input integer last_bits);
        reg [7:0] part_mosi=0,part_miso=0;
        begin
            length_now=whole;
            @(posedge CLK27);#(PHASE_NS*(transactions%8));
            SPI_CS_N=0;#500;text="";
            for (j=0;j<whole;j=j+1) begin
                for (bits=7;bits>=0;bits=bits-1) bit_of_master(mosi[j][bits]);
                miso[j]=rx_miso;
                text={text,$sformatf("%02x:%02x",rx_mosi,rx_miso)};
                if (j<whole-1) text={text," "};
            end
            if (last_bits>0) begin
                j=whole;
                for (bits=7;bits>7-last_bits;bits=bits-1) begin
                    bit_of_master(mosi[j][bits]);
                    part_mosi={part_mosi[6:0],SPI_MOSI};part_miso={part_miso[6:0],rx_miso[0]};
                end
                miso[j]=rx_miso;
                text={text,$sformatf(" |%0d %02x:%02x",last_bits,part_mosi<<(8-last_bits),part_miso<<(8-last_bits))};
            end
            if (last_bits==8) begin
                SPI_CS_N=1;#200;SPI_SCK=0;
            end else begin
                SPI_SCK=0;SPI_CS_N=1;
            end
            #200;if (SPI_MISO!==0)$fatal(1,"MISO driven while CS_N is high");
            #GAP_NS;
            $fdisplay(trace,text);transactions++;
        end
    endtask

    // ---- the commands of the frame port, as in si3_tb.sv ----
    task nop;
        begin
            for (integer i=0;i<7;i++) mosi[i]=8'h00;
            transaction(7);
        end
    endtask
    task capture;
        begin mosi[0]=8'h02;transaction(1);end
    endtask
    task cancel;
        begin mosi[0]=8'h03;transaction(1);end
    endtask
    task read(input integer addr,input integer len);
        begin
            mosi[0]=8'h01;mosi[1]=addr[15:8];mosi[2]=addr[7:0];mosi[3]=len[15:8];mosi[4]=len[7:0];
            for (integer i=5;i<len+6;i++) mosi[i]=8'h00;
            transaction(len+6);
        end
    endtask
    integer checks_frame=0,errors_frame=0,first_error=-1;
    task check_bytes(input integer addr,input integer len,input integer base);
        begin
            for (integer i=0;i<len;i++) begin
                checks_frame++;
                if (miso[6+i]!==ref_data[base+addr+i]) begin errors_frame++;if (first_error<0) first_error=addr+i;end
            end
        end
    endtask
    task check_header(input integer addr);
        begin
            if (miso[0][7]!==1'b0||miso[0][6]!==1'b0||miso[0][4]!==1'b1||miso[2]!==VERSION
                ||miso[3]*256+miso[4]!==addr||miso[5]!==8'h00)
                $fatal(1,"the header of the read of %0d: status %02x version %02x address %02x%02x flags %02x",addr,miso[0],miso[2],miso[3],miso[4],miso[5]);
        end
    endtask
    integer anchor=-1,first_index=-1,polls=0;
    task whole_frame(input integer count);
        begin
            nop();
            anchor=tx_index;
            capture();
            polls=0;nop();
            while (miso[0][4]!==1'b1) begin
                polls++;
                if (polls>3000) $fatal(1,"no whole frame: status %02x after %0d edges of the converter",miso[0],tx_index);
                nop();
            end
            if (miso[0]!==8'h30||miso[3]!==VERSION||miso[4]!==count[7:0]||miso[5]!==8'd16)
                $fatal(1,"the whole frame %0d: status %02x, version %02x, count %0d, kbytes %0d",count,miso[0],miso[3],miso[4],miso[5]);
        end
    endtask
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
    task read_frame(input integer base);
        begin
            for (integer c=0;c<4;c++) begin
                read(c*CHUNK_BYTES,CHUNK_BYTES);
                check_header(c*CHUNK_BYTES);
                check_bytes(c*CHUNK_BYTES,CHUNK_BYTES,base);
            end
        end
    endtask
    task read_frame_ends(input integer base);
        begin
            read(0,64);check_header(0);check_bytes(0,64,base);
            for (integer c=1;c<4;c++) begin
                read(c*CHUNK_BYTES-16,32);check_header(c*CHUNK_BYTES-16);check_bytes(c*CHUNK_BYTES-16,32,base);
            end
            read(FRAME_BYTES-64,64);check_header(FRAME_BYTES-64);check_bytes(FRAME_BYTES-64,64,base);
        end
    endtask

    // ---- the commands of the stream ----
    integer s_flags=0,s_stops=0;
    integer s_written=0,s_consumed=0,s_dropped=0;
    integer r_status=0,r_seq=0,r_valid=0;
    integer checks_stream=0,errors_stream=0;
    task check_that(input integer want,input integer got,input string where);
        begin
            checks_stream++;
            if (want!==got) begin
                errors_stream++;
                $display("stream: FAIL: %0s: got %0d (%08x), want %0d (%08x)",where,got,got,want,want);
            end
        end
    endtask
    task caps;
        begin
            mosi[0]=8'h04;for (integer i=1;i<16;i++) mosi[i]=8'h00;
            transaction(16);
        end
    endtask
    task stream_start(input integer mode);
        begin
            mosi[0]=8'h05;mosi[1]=mode[7:0];mosi[2]=8'h00;mosi[3]=8'h00;
            transaction(4);
        end
    endtask
    task stream_stop;
        begin
            mosi[0]=8'h12;mosi[1]=8'h00;mosi[2]=8'h00;
            transaction(3);
        end
    endtask
    task status;
        begin
            mosi[0]=8'h11;for (integer i=1;i<17;i++) mosi[i]=8'h00;
            transaction(17);
            s_flags=miso[1];s_written={miso[2],miso[3],miso[4],miso[5]};s_dropped={miso[6],miso[7],miso[8],miso[9]};
            s_consumed={miso[10],miso[11],miso[12],miso[13]};s_stops={miso[14],miso[15]};
        end
    endtask
    // ask for `ask` pairs: the reply is in r_status, r_seq, r_valid and miso
    task read_now(input integer ask);
        begin
            mosi[0]=8'h10;mosi[1]=ask[15:8];mosi[2]=ask[7:0];
            for (integer i=3;i<7+2*ask;i++) mosi[i]=8'h00;
            transaction(7+2*ask);
            r_status=miso[0];r_seq={miso[1],miso[2],miso[3],miso[4]};r_valid={miso[5],miso[6]};
        end
    endtask
    task wait_ready(input integer polls_max);
        begin
            for (integer k=0;k<polls_max;k++) begin
                status();
                if (s_flags[1]) return;
            end
            $fatal(1,"the session did not start: flags %02x after %0d polls",s_flags,polls_max);
        end
    endtask

    // ---- the host as a reader: what it was given, and what it makes of it ----
    // The number every batch has to begin with, and what was seen in all
    integer next_seq=0,delivered=0,gaps=0,gap_pairs=0,first_gap_seq=-1,content_errors=0,batches=0,empty_batches=0;
    // In the incrementing sources a pair says its number in its two bytes
    reg check_content=0;
    integer dump_file=0;
    integer BATCH=128;
    // The reader stops by itself on an empty batch with `stop_when_empty`
    reg stop_when_empty=0;
    reg reader_run=0,reader_busy=0;
    // The pause the reader is to take: it reads the status, then stands off
    // for `pause_left_us`, then reads on
    real pause_left_us=0;                       // a pause may be a fraction of a microsecond
    integer level_at_pause=-1;
    integer written_at_pause=0,consumed_at_pause=0;
    realtime t_pause_begin=0,t_pause_end=0;
    // A measurement over the batches
    realtime measure_from=0,measure_to=0;
    integer measure_bytes=0,measure_batches=0,measure_polls=0;
    reg measuring=0;
    integer polls_each=0;
    // The host slowed down on purpose: a sleep after every batch; and how
    // many batches a drain has read, to know one that does not end
    integer slow_us=0;
    integer drain_batches=0;

    function integer pair_i_of(input integer number);
        pair_i_of=(number*2)&255;
    endfunction
    function integer pair_q_of(input integer number);
        pair_q_of=(number*2+1)&255;
    endfunction

    // What one batch says, checked against what came before: the zeros after
    // its pairs, the first number against the one expected, and the bytes
    // against the numbers when the source says them in the data. With
    // `chk_commit` it counts and writes the pairs away; a check that only
    // looks changes nothing. What comes back: the faults in its low bits, bit
    // 8 a number that jumped.
    integer chk_ask=0,chk_seq=0,chk_valid=0,chk_commit=0;
    reg [7:0] chk_data[0:511];
    function integer verify_batch();
        integer bad,k,jump;
        begin
            bad=0;jump=0;
            if (chk_valid>chk_ask) bad=bad+1;
            for (k=2*chk_valid;k<2*chk_ask;k++) if (chk_data[k]!==8'h00) bad=bad+1;
            // An empty batch carries no number: the port gives 0 when the block
            // of the pair to come is not written yet, so it has no tag
            if (chk_valid!=0&&chk_seq!==next_seq) begin
                if (chk_seq<next_seq) bad=bad+1;      // a number that went back: a pair twice
                else jump=1;
            end
            if (chk_commit&&chk_valid==0) empty_batches++;
            for (k=0;k<chk_valid;k++) begin
                if (check_content&&(chk_data[2*k]!==pair_i_of(chk_seq+k)||chk_data[2*k+1]!==pair_q_of(chk_seq+k)))
                    bad=bad+1;
                if (chk_commit&&dump_file) $fdisplay(dump_file,"%0d %0d %0d",chk_seq+k,chk_data[2*k],chk_data[2*k+1]);
            end
            if (chk_commit) begin
                if (jump) begin
                    gaps++;gap_pairs+=chk_seq-next_seq;
                    if (first_gap_seq<0) first_gap_seq=next_seq;
                end
                if (bad) content_errors++;
                next_seq=chk_seq+chk_valid;delivered+=chk_valid;batches++;
            end
            verify_batch=bad|(jump<<8);
        end
    endfunction
    task copy_to_chk(input integer ask);
        begin
            for (integer i=0;i<2*ask;i++) chk_data[i]=miso[7+i];
            chk_ask=ask;chk_seq={miso[1],miso[2],miso[3],miso[4]};chk_valid={miso[5],miso[6]};
        end
    endtask
    // ask, read, and take the batch as the host does
    task read_check(input integer ask);
        integer bad;
        begin
            read_now(ask);
            copy_to_chk(ask);chk_commit=1;
            bad=verify_batch();
            if (bad!=0) $fatal(1,"the batch of %0d pairs from number %0d does not hold together: %0d (hex %03x)",r_valid,r_seq,bad,bad);
        end
    endtask

    task read_batch(input integer ask);
        integer bad;
        begin
            if (polls_each) begin status();measure_polls++;end
            read_now(ask);
            copy_to_chk(ask);chk_commit=1;
            bad=verify_batch();
            // A number that jumped is a gap after pairs that were dropped, not
            // a fault of the batch: conserve says whether one was due
            if ((bad&255)!=0) $fatal(1,"batch %0d: %0d pairs from number %0d does not hold together: %03x",batches,r_valid,r_seq,bad);
            if (measuring) begin
                if (measure_batches==0) measure_from=$realtime-GAP_NS-200;
                else measure_bytes+=2*r_valid;
                measure_batches++;measure_to=$realtime-GAP_NS-200;
            end
            if (stop_when_empty) begin
                drain_batches++;
                // The buffer holds 64 blocks, and a reader at 4 MHz is a seventh faster than the
                // I/Q mode: a full one takes some five hundred batches. A source the line cannot
                // keep up with fills it again as fast: one that does not end says so
                if (r_valid==0) reader_run=0;
                else if (drain_batches>1200) begin
                    status();
                    $fatal(1,"the drain does not end after %0d batches: written %0d, consumed %0d, dropped %0d, the stream %s",
                           drain_batches,s_written,s_consumed,s_dropped,dut.stream_on?"on":"off");
                end
            end
            if (slow_us) #(slow_us*1000.0);
        end
    endtask

    // The reader: while it is told to read, a batch after a batch. When a
    // pause is asked for it takes the status first, so that the level of the
    // buffer when the pause began is known.
    initial forever begin
        @(posedge reader_run);
        reader_busy=1;
        while (reader_run) begin
            if (pause_left_us>0) begin
                status();level_at_pause=s_written-s_consumed;
                written_at_pause=s_written;consumed_at_pause=s_consumed;
                reader_run=0;
                t_pause_begin=$realtime;
                #(pause_left_us*1000.0);
                pause_left_us=0;
                t_pause_end=$realtime;
                reader_run=1;
            end else read_batch(BATCH);
        end
        reader_busy=0;
    end
    task reader_off;
        begin
            reader_run=0;
            wait (reader_busy===1'b0);
        end
    endtask
    task host_reset;
        begin
            next_seq=0;delivered=0;gaps=0;gap_pairs=0;first_gap_seq=-1;content_errors=0;batches=0;empty_batches=0;
            level_at_pause=-1;
        end
    endtask
    task drain;
        begin
            drain_batches=0;stop_when_empty=1;reader_run=1;
            #1;
            wait (reader_busy===1'b0);
            stop_when_empty=0;
        end
    endtask
    // The clock of the converter until the stream has written one pair more, then off
    // again: the clock a pulse at a time, and the count of the port in between.
    // The clock comes back at a cost: about twenty-two clocks of the converter,
    // behind the synchronizers, the start of the capture and its warm-up, before
    // the first sample; and with no sample the accumulator of the mode of the
    // bench stands at zero, so a pair is due at the 48th sample and is in the
    // buffer four clocks later. A pair that opens a block writes its tag first,
    // 32 clocks. So 88 clocks of the converter see a pair into the buffer and
    // never a second, which would be due at the 95th sample; the pair that opens
    // a block wants 112, which leave the second unmade as well. Should the first
    // pulse end with the pair not counted (a byte of it put out for the buffer
    // and not in it yet), 48 clocks more bring that one and can make no other
    task one_pair;
        integer w0,guard;
        begin
            status();w0=s_written;guard=0;
            while (s_written<=w0&&guard<8) begin
                if (guard==0) begin if (s_written%128==0) begin permit=1;#2800;permit=0;end
                                else begin permit=1;#2200;permit=0;end end
                else begin permit=1;#1200;permit=0;end
                #500;status();guard++;
            end
            if (s_written!=w0+1) $fatal(1,"the clock a pulse at a time wrote %0d pairs, not one (the port says %0d, the session had %0d)",s_written-w0,s_written,w0);
        end
    endtask
    // The clock of the converter for a pulse that lets the stream fill a little
    // of the buffer: the mode as fast as the buffer takes them makes about
    // twenty pairs in it
    task little_stream;
        begin
            permit=1;#2200;permit=0;#500;wait_ready(50);
        end
    endtask
    // After the buffer was read empty: every pair written was given once, in
    // order, and what was dropped is the difference of what was made
    task conserve(input string where);
        begin
            status();
            check_that(s_written,s_consumed,{where,": the buffer is not empty"});
            check_that(s_written,delivered,{where,": pairs written and pairs delivered"});
            if (s_dropped==0) begin
                check_that(0,gaps,{where,": gaps with nothing dropped"});
                check_that(s_written,next_seq,{where,": the numbers ran on"});
            end else begin
                // with drops the reader saw each one up to the last pair given
                check_that(1,(next_seq<=s_written+s_dropped)?1:0,{where,": more numbers than pairs made"});
                check_that(1,(gaps==0||gap_pairs<=s_dropped)?1:0,{where,": more seen lost than dropped"});
            end
            if (check_content) check_that(0,content_errors,{where,": bytes that are not their number"});
        end
    endtask

    // ---- the configuration ----
    string SCENARIO="protocol",HOST="ps";
    integer CFG_MODE=2,CFG_PREROLL_US=1000,CFG_POST_US=0,CFG_DRAIN_US=0,CFG_BATCHES=2000;
    real CFG_PAUSE_US=0;
    real pauses[0:63];
    integer pause_count=0;
    task read_config;
        integer f,n,rvalue;
        real rreal;
        string line,key,value;
        begin
            f=$fopen("stream_cfg.txt","r");
            if (f==0) $fatal(1,"no stream_cfg.txt in the working directory");
            while (!$feof(f)) begin
                line="";n=$fgets(line,f);
                if (n>0&&$sscanf(line,"%s %s",key,value)==2) begin
                    rvalue=0;
                    if (key=="scenario") SCENARIO=value;
                    else if (key=="host") HOST=value;
                    else if (key=="half_ns") begin $sscanf(value,"%f",rreal);HALF_NS=rreal;end
                    else if (key=="gap_ns") begin $sscanf(value,"%d",rvalue);GAP_NS=rvalue;end
                    else if (key=="mode") begin $sscanf(value,"%d",rvalue);CFG_MODE=rvalue;end
                    else if (key=="pause_us") begin $sscanf(value,"%f",rreal);CFG_PAUSE_US=rreal;end
                    else if (key=="preroll_us") begin $sscanf(value,"%d",rvalue);CFG_PREROLL_US=rvalue;end
                    else if (key=="post_us") begin $sscanf(value,"%d",rvalue);CFG_POST_US=rvalue;end
                    else if (key=="drain_us") begin $sscanf(value,"%d",rvalue);CFG_DRAIN_US=rvalue;end
                    else if (key=="batches") begin $sscanf(value,"%d",rvalue);CFG_BATCHES=rvalue;end
                    else if (key=="batch") begin $sscanf(value,"%d",rvalue);BATCH=rvalue;end
                    else if (key=="polls") begin $sscanf(value,"%d",rvalue);polls_each=rvalue;end
                    else if (key=="slow_us") begin $sscanf(value,"%d",rvalue);slow_us=rvalue;end
                    else if (key=="samples") begin $sscanf(value,"%d",rvalue);SAMPLES_N=rvalue;end
                    else if (key=="dump") begin $sscanf(value,"%d",rvalue);DUMP=rvalue;end
                    else if (key=="steps") begin $sscanf(value,"%d",rvalue);STEPS=rvalue;end
                    else $fatal(1,"stream_cfg.txt: no such name as %0s",key);
                end
            end
            $fclose(f);
            if (HOST=="ideal") begin SETUP_NS=0;HOLD_NS=0;MOSI_VALID_NS=0;end
            else if (HOST!="ps") $fatal(1,"host ps or ideal, not %0s",HOST);
            if (MOSI_VALID_NS>=HALF_NS) $fatal(1,"MOSI would not be valid at the rising edge of SCK: the master of the PS does not run at a half period of %0f ns",HALF_NS);
            pause_count=0;
            f=$fopen("pauses.txt","r");
            if (f!=0) begin
                while (!$feof(f)&&pause_count<64) begin
                    line="";n=$fgets(line,f);
                    if (n>0&&$sscanf(line,"%f",rreal)==1) begin pauses[pause_count]=rreal;pause_count++;end
                end
                $fclose(f);
            end
        end
    endtask

    // ---- the scenarios ----
    integer cases=0,cfg_i,cfg_n,bad;
    integer saved[0:4096];
    realtime t0=0,t1=0;
    string name,vector;
    realtime t_pause_us=0,t_vector_done=0;
    integer delivered_at_end=0,stop_at=0,stop_len=0,written_at_stop=0,dropped_at_stop=0;
    // the stop of the clock of a case of the model, for its own thread
    integer stop_at_now=0,stop_len_now=0;
    integer seq0=0,c0=0,k0=0;
    integer pause_level[0:63];
    integer pause_seen[0:63];
    integer pause_written[0:63],pause_consumed[0:63];
    realtime pause_len[0:63];

    // One case of the model: the converter makes its codes from the first
    // clock of the stream, the host reads while they come, and the clock stops
    // in the middle of the case with `stop_clocks` clocks before sample `stop_at`.
    // The stop is a thread of its own from the START: getting the session ready
    // and the host reset take tens of microseconds, and a stop waited for after
    // them came where they ended, not where it was asked
    task run_iq_case(input string cname,input string vname,input integer stop_first,input integer stop_clocks);
        begin
            for (integer i=0;i<SAMPLES;i++) codes[i]=8'h80;
            $readmemh({"iq_in_",vname,".hex"},codes);
            vec_count=0;
            permit=1;#2000;
            stream_start(1);check_that(1,miso[2],{cname,": START in the I/Q mode"});
            stop_at_now=stop_first;stop_len_now=stop_clocks;
            if (stop_clocks>0) fork
                begin
                    wait (vec_count>=stop_at_now);
                    permit=0;
                    #(stop_len_now*25.0);
                    permit=1;
                end
            join_none
            wait_ready(50);
            check_content=0;host_reset();
            dump_file=$fopen({"iq_rtl_",cname,".txt"},"w");
            reader_run=1;
            // one sample past the vector ends the last window, and the writer wants
            // a few clocks of the converter after the pair to put it in the
            // buffer; six more samples could not end another window
            wait (vec_count>=SAMPLES_N+7);
            permit=0;
            // the batch on its way ends; one master on the bus at a time
            reader_off;
            t_vector_done=$realtime;delivered_at_end=delivered;
            stream_stop();check_that(8'h5a,miso[1],{cname,": STOP"});
            drain();conserve(cname);
            $fclose(dump_file);dump_file=0;
            $display("stream: iq case %0s: %0d pairs, %0d of them read while the vector was still coming, %0d dropped, %0d gaps",cname,delivered,delivered_at_end,s_dropped,gaps);
            cases++;
        end
    endtask

    task run_protocol;
        integer k,w1;
        begin
            // 1. Nothing is on: the capability probe, and the frame port as it was
            caps();
            check_that(8'h43,miso[1],"CAPS: 'C'");check_that(8'h41,miso[2],"CAPS: 'A'");check_that(8'h50,miso[3],"CAPS: 'P'");check_that(8'h53,miso[4],"CAPS: 'S'");
            check_that(3,miso[5],"CAPS: version 3");check_that(7,miso[6],"CAPS: the modes");check_that(16,miso[7],"CAPS: 16 kbytes");
            check_that(128,miso[8],"CAPS: 128 pairs a block");check_that(3,miso[9],"CAPS: the rate, 211875");check_that(8'h3b,miso[10],"CAPS: the rate, 211875 is 033ba3");check_that(8'ha3,miso[11],"CAPS: the rate");
            for (k=12;k<16;k++) check_that(0,miso[k],"CAPS: then zero");
            nop();
            check_that(8'h20,miso[0],"NOP: the status");check_that(8'h50,miso[1],"NOP: 'P'");check_that(8'h4d,miso[2],"NOP: 'M'");check_that(VERSION,miso[3],"NOP: version 2");
            check_that(0,miso[4],"NOP: no frame yet");check_that(16,miso[5],"NOP: 16 kbytes");check_that(0,miso[6],"NOP: then zero");
            // A command of neither protocol: the status, then zeros
            mosi[0]=8'h13;for (k=1;k<6;k++) mosi[k]=8'h00;
            transaction(6);
            check_that(8'h20,miso[0],"no such command: the status");
            for (k=1;k<6;k++) check_that(0,miso[k],"no such command: then zero");
            // 2. START refused: no such mode, and no mode byte at all
            stream_start(0);check_that(0,miso[2],"START 0: not echo'd");check_that(8'h5a,miso[1],"START 0: the marker");
            stream_start(4);check_that(0,miso[2],"START 4: not echo'd");
            mosi[0]=8'h05;transaction(1);
            status();check_that(0,s_flags[0],"flags: the stream is still off");check_that(0,s_flags[4],"flags: no overrun");
            // 3. START taken with no permission for the clock: the session does not start
            stream_start(1);check_that(1,miso[2],"START 1: echo'd");
            status();check_that(1,s_flags[0],"flags: on");check_that(0,s_flags[1],"flags: not ready");check_that(0,s_flags[2],"flags: no clock");
            check_that(0,s_written,"no clock: nothing written");
            read_now(8);check_that(0,r_valid,"no session: no pairs");check_that(0,r_seq,"no session: number 0");
            for (k=1;k<7+2*8;k++) check_that(0,miso[k],"no session: zeros after the status");
            // 4. The session starts with the clock of the converter, and the first pair is
            //    number 0. The mode of the bench at 1695000 bytes a second from here to
            //    step 7: its pairs say their number in their bytes. The clock comes from
            //    the bench a pulse at a time (one_pair), so that the buffer holds what a
            //    step wants it to hold. With the source running on, a reader never finds
            //    the buffer empty, whatever its speed: what it takes out is made again
            //    while it reads
            stream_start(2);check_that(2,miso[2],"START 2 over: the mode echo'd");
            one_pair;wait_ready(50);
            status();check_that(1,s_flags[1],"flags: the session began");check_that(1,s_written,"one pulse of the clock: one pair");
            check_content=1;host_reset();
            read_check(8);check_that(0,r_seq,"the first pair is number 0");
            check_that(1,r_valid,"the first read: the one pair there");
            // 5. A transaction cut after the I of a pair, and inside its Q: the pair stays.
            //    The clock is off: one pair is in the buffer and no other comes
            one_pair;seq0=next_seq;c0=s_consumed;      // the number of the pair to come
            status();check_that(c0+1,s_written,"one pair more, and nothing read");
            mosi[0]=8'h10;mosi[1]=8'h00;mosi[2]=8'd1;for (k=3;k<9;k++) mosi[k]=8'h00;
            transaction_cut(8,0);
            check_that(seq0,{miso[1],miso[2],miso[3],miso[4]},"cut after the I: the number of the pair to come");
            check_that(1,{miso[5],miso[6]},"cut after the I: one pair there");
            check_that(pair_i_of(seq0),miso[7],"cut after the I: its I on the line");
            status();check_that(c0,s_consumed,"cut after the I: nothing consumed");
            mosi[0]=8'h10;mosi[1]=8'h00;mosi[2]=8'd1;for (k=3;k<9;k++) mosi[k]=8'h00;
            transaction_cut(8,3);
            check_that(seq0,{miso[1],miso[2],miso[3],miso[4]},"cut inside the Q: the same pair");
            status();check_that(c0,s_consumed,"cut inside the Q: nothing consumed");
            // the whole pair after the two cuts
            read_check(1);check_that(seq0,r_seq,"after the cuts: the same pair, whole");
            // a cut after the eighth rising edge of a Q: the pair is the host's
            one_pair;seq0=next_seq;
            status();c0=s_consumed;
            mosi[0]=8'h10;mosi[1]=8'h00;mosi[2]=8'd1;for (k=3;k<9;k++) mosi[k]=8'h00;
            transaction_cut(9,8);
            check_that(seq0,{miso[1],miso[2],miso[3],miso[4]},"cut after the eighth rising edge of the Q: the number");
            check_that(pair_q_of(seq0),miso[8],"cut after the eighth rising edge of the Q: its Q on the line");
            next_seq=seq0+1;delivered++;batches++;        // the host takes it: the byte was clocked out
            status();check_that(c0+1,s_consumed,"cut after the eighth rising edge of the Q: consumed");
            read_now(1);check_that(0,r_valid,"after it: nothing more, the clock being off");
            // 6. An empty read, and a retry: nothing is there with the clock off; the
            //    clock comes for one pair, and the read after that has it. An empty
            //    batch says no number, or that of the pair to come: it means nothing
            read_now(4);check_that(0,r_valid,"empty: no pairs");check_that(1,(r_seq==0||r_seq==next_seq)?1:0,"empty: no number, or the one of the pair to come");
            for (k=5;k<7+2*4;k++) check_that(0,miso[k],"empty: no count, and no bytes after the status");
            one_pair;
            read_check(4);check_that(1,r_valid,"the retry: the one pair that came");
            read_now(4);check_that(0,r_valid,"and then empty again");
            // 7. STOP keeps what is there; a START over starts the buffer over,
            //    here in the mode as fast as the buffer takes
            one_pair;one_pair;
            stream_stop();check_that(8'h5a,miso[1],"STOP: the marker");check_that(0,miso[2],"STOP: then zero");
            #50000;
            status();w1=s_written;check_that(1,s_flags[0],"STOP: still on");check_that(0,s_flags[2],"STOP: no clock");
            #50000;
            status();check_that(w1,s_written,"STOP: nothing more is written");
            drain();check_that(w1,delivered,"STOP: what was there was read");
            stream_start(3);check_that(3,miso[2],"START over: the mode echo'd");
            little_stream;
            status();check_that(0,s_dropped,"START over: nothing dropped");
            check_that(0,s_flags[4],"START over in the mode as fast as the buffer takes: no overrun said");
            check_content=1;host_reset();
            read_check(4);check_that(0,r_seq,"START over: the first pair is number 0");
            if (r_valid>0) begin check_that(pair_i_of(0),miso[7],"START over: pair 0, its I");check_that(pair_q_of(0),miso[8],"START over: pair 0, its Q");end
            stream_stop();check_that(8'h5a,miso[1],"STOP: the marker");
            drain();conserve("START over in the mode as fast as the buffer takes");
            if (STEPS>=8) begin
            // 8. The clock stops with the permission in the middle of a stream of the I/Q
            //    mode, the host reading as the pairs come; and it comes back
            stream_start(1);check_that(1,miso[2],"START 1 over: the mode echo'd");
            permit=1;#2000;
            wait_ready(50);
            check_content=0;host_reset();reader_run=1;
            #1000000;
            reader_off;                 // one master on the bus at a time
            // the beat turns only every 102 us: the flag of the clock follows the session
            for (k=0;k<20&& !s_flags[2];k++) begin #100000;status();end
            status();check_that(1,s_flags[2],"flags: the clock runs");check_that(0,s_flags[4],"flags: no overrun in the I/Q mode");
            delivered_at_end=delivered;  // read while the clock ran
            reader_run=1;
            #500000;
            permit=0;
            reader_off;
            #3000000;
            status();check_that(1,s_flags[1],"clock stopped: the session holds");check_that(0,s_flags[2],"clock stopped: no clock");
            written_at_stop=s_written;
            drain();check_that(s_written,delivered,"clock stopped: what was written is read");
            permit=1;
            #2000000;
            status();check_that(1,s_flags[2],"clock back: it runs");check_that(1,s_stops,"clock back: one stop counted");
            reader_run=1;
            #1000000;
            reader_off;
            stream_stop();check_that(8'h5a,miso[1],"STOP: the marker");
            drain();conserve("clock stopped");
            $display("stream: clock stopped in a stream of the I/Q mode: %0d of %0d pairs were read while the clock ran, up to number %0d; the rest after it stopped",
                     delivered_at_end,written_at_stop,next_seq);
            // 9. A frame captured while the stream runs: the frame is the stream
            //    of the bench, and the continuous path loses nothing
            stream_start(1);check_that(1,miso[2],"START 1 over: the mode echo'd");
            wait_ready(50);
            check_content=0;host_reset();
            #300000;
            whole_frame(1);
            read(0,8);check_header(0);find_start;
            t0=$realtime;read_frame(first_index);t1=$realtime;
            if (errors_frame!=0) $fatal(1,"the frame taken while the stream ran: %0d of %0d bytes differ, the first at %0d",errors_frame,checks_frame,first_error);
            stream_stop();check_that(8'h5a,miso[1],"STOP: the marker");
            drain();conserve("frame during the stream");
            $display("stream: a frame captured while the stream ran: %0d bytes against the stream of the bench, none differs, read in %0.0f ns; the continuous path gave %0d pairs with %0d dropped and %0d gaps",
                     checks_frame,t1-t0,delivered,s_dropped,gaps);
            // 10. The frame port alone again
            whole_frame(2);
            read(0,8);check_header(0);find_start;
            read_frame_ends(first_index);
            if (errors_frame!=0) $fatal(1,"the frame with the stream stopped: %0d bytes differ",errors_frame);
            capture();read(0,8);
            if (miso[0][7]!==1'b1||miso[5]!==8'h02) $fatal(1,"a frame being written: status %02x flags %02x",miso[0],miso[5]);
            cancel();#2000;
            nop();
            if (miso[0]!==8'h20) $fatal(1,"after CANCEL: status %02x",miso[0]);
            permit=0;#2000;
            $display("stream: protocol: the capability probe, the frame commands, START refused and taken, a session begun with the clock, cuts, an empty read and a retry, STOP and a START over, a stop of the clock in a stream and a frame in a stream: %0d checks",checks_stream);
            end else begin
            // the seven steps alone, for a netlist: the stream left off, the clock with it
            stream_stop();check_that(8'h5a,miso[1],"STOP: the marker");
            permit=0;#2000;
            $display("stream: protocol: the capability probe, the frame commands, START refused and taken, cuts, a retry, STOP and a START over: %0d checks",checks_stream);
            end
        end
    endtask

    task run_negative;
        begin
            // A real batch to begin with, read while the stream runs
            permit=1;#2000;
            stream_start(2);check_that(2,miso[2],"START 2: the mode echo'd");
            wait_ready(50);
            check_content=1;host_reset();
            #200000;
            read_check(32);
            if (r_valid<4) $fatal(1,"the negative test wants four pairs at least: %0d",r_valid);
            for (integer i=0;i<7+64;i++) saved[i]=miso[i];
            check_that(0,content_errors,"the good batch: no fault seen");
            k0=next_seq;          // what the host expects after the good batch
            // (a) a byte wrong: the Q of the third pair
            for (integer i=0;i<7+64;i++) miso[i]=saved[i];
            miso[7+5]=saved[7+5]^8'h01;
            copy_to_chk(32);chk_commit=0;next_seq={saved[1],saved[2],saved[3],saved[4]};
            bad=verify_batch();
            check_that(1,(bad!=0)?1:0,"a byte wrong is seen");
            // (b) a pair missing: the batch begins one number further on
            for (integer i=0;i<7+64;i++) miso[i]=saved[i];
            miso[4]=saved[4]+1;
            copy_to_chk(32);chk_commit=0;next_seq={saved[1],saved[2],saved[3],saved[4]};
            bad=verify_batch();
            check_that(1,bad>>8,"a pair missing is seen");
            // (c) the good batch again: nothing is seen
            for (integer i=0;i<7+64;i++) miso[i]=saved[i];
            copy_to_chk(32);chk_commit=0;next_seq={saved[1],saved[2],saved[3],saved[4]};
            check_that(0,verify_batch(),"the good batch once more: nothing seen");
            // (d) the host slowed down until the buffer overflows: the counts say it
            next_seq=k0;          // the three looks changed nothing
            read_check(32);
            slow_us=1000;
            reader_run=1;
            #60000000;
            reader_off;
            slow_us=0;
            stream_stop();check_that(8'h5a,miso[1],"STOP: the marker");
            drain();conserve("slowed host");
            check_that(1,(s_dropped>0)?1:0,"slowed host: pairs were dropped");
            check_that(1,(gaps>0)?1:0,"slowed host: the gaps were seen");
            check_that(1,(gap_pairs<=s_dropped)?1:0,"slowed host: no more seen lost than dropped");
            $display("stream: slowed host: made %0d pairs, wrote %0d, dropped %0d, %0d gaps of %0d pairs seen, the first after number %0d",
                     s_written+s_dropped,s_written,s_dropped,gaps,gap_pairs,first_gap_seq);
            permit=0;
            $display("stream: negative: a byte wrong and a pair missing are seen, a good batch is not; a host slowed to overflow is reported: %0d checks",checks_stream);
        end
    endtask

    initial begin
        realtime t_start;
        // One time step of this simulation
        t_start=$realtime;#1step;time_step=$realtime-t_start;
        read_config();
        trace=$fopen(TRACE,"w");
        // A stream of the I/Q of the codes of the bench, not of a case of the
        // model: its pairs go to a file too, for the model over a long stream
        if (SCENARIO!="iq"&&DUMP&&CFG_MODE==1) dump_file=$fopen("iq_rtl_stream.txt","w");
        // The MMCM locks, the design runs: the port says so with RUNNING
        wait (dut.startup[2]===1'b1);
        #1000;
        $display("stream: scenario %0s, SCK half period %0f ns, host %0s (MISO set up %0f ns before the sampling edge, held %0f ns after it; MOSI valid %0f ns after the falling edge), CS_N high %0d ns between transactions",
                 SCENARIO,HALF_NS,HOST,SETUP_NS,HOLD_NS,MOSI_VALID_NS,GAP_NS+200);

        if (SCENARIO=="iq") begin
            // 1. The pairs of the model through the whole path, read while the stream runs
            vector_on=1;permit=1;#2000;
            cfg_i=$fopen("iq_cases.txt","r");
            if (cfg_i==0) $fatal(1,"no iq_cases.txt in the working directory: tools/si3_iq_model.py vectors writes it");
            while (!$feof(cfg_i)) begin
                name="";cfg_n=$fgets(name,cfg_i);
                if (cfg_n>1) run_iq_case(name.substr(0,name.len()-2),name.substr(0,name.len()-2),0,0);
            end
            $fclose(cfg_i);
            cfg_i=$fopen("iq_stops.txt","r");
            if (cfg_i!=0) begin
                while (!$feof(cfg_i)) begin
                    name="";stop_at=0;stop_len=0;
                    if ($fscanf(cfg_i,"%s %d %d\n",name,stop_at,stop_len)==3) run_iq_case({name,"_stop"},name,stop_at,stop_len);
                end
                $fclose(cfg_i);
            end
            permit=0;vector_on=0;
            $display("stream: iq: %0d cases of the model through the pins of the converter and the SPI, %0d checks",cases,checks_stream);
        end else if (SCENARIO=="protocol") begin
            run_protocol();
        end else if (SCENARIO=="negative") begin
            run_negative();
        end else if (SCENARIO=="overflow") begin
            // 2. The host away while the buffer fills and overflows, then draining
            permit=1;#2000;
            stream_start(CFG_MODE);check_that(CFG_MODE,miso[2],"START: the mode echo'd");
            wait_ready(50);
            #(CFG_PREROLL_US*1000.0);
            stream_stop();check_that(8'h5a,miso[1],"STOP: the marker");
            status();written_at_stop=s_written;dropped_at_stop=s_dropped;
            check_content=(CFG_MODE!=1);host_reset();drain();conserve("overflow");
            $display("stream: overflow: mode %0d, nobody reading for %0d us: made %0d pairs, wrote %0d, dropped %0d; then %0d delivered in %0d batches, the number after them %0d, %0d gaps of %0d pairs seen, the first after number %0d",
                     CFG_MODE,CFG_PREROLL_US,written_at_stop+dropped_at_stop,written_at_stop,dropped_at_stop,delivered,batches,next_seq,gaps,gap_pairs,first_gap_seq);
        end else if (SCENARIO=="pause") begin
            // 3. The host away for a time while the stream runs on
            permit=1;#2000;
            stream_start(CFG_MODE);check_that(CFG_MODE,miso[2],"START: the mode echo'd");
            wait_ready(50);
            check_content=(CFG_MODE!=1);host_reset();
            reader_run=1;
            #(CFG_PREROLL_US*1000.0);
            k0=(pause_count>0)?pause_count:1;
            for (cfg_i=0;cfg_i<k0;cfg_i++) begin
                level_at_pause=-1;
                pause_left_us=(pause_count>0)?pauses[cfg_i]:CFG_PAUSE_US;
                wait (level_at_pause>=0);
                pause_level[cfg_i]=level_at_pause;pause_seen[cfg_i]=gaps;
                pause_written[cfg_i]=written_at_pause;pause_consumed[cfg_i]=consumed_at_pause;
                wait (pause_left_us==0);
                pause_len[cfg_i]=t_pause_end-t_pause_begin;
                if (cfg_i==0) t_pause_us=pause_len[0];
                // what the buffer held when the host went away, and for how long
                $display("stream: pause %0d: %0.3f us away; the level of the buffer when it began %0d pairs, %0d written and %0d consumed since the session began; %0d gaps seen up to then",
                         cfg_i,pause_len[cfg_i]/1000.0,pause_level[cfg_i],pause_written[cfg_i],pause_consumed[cfg_i],gaps);
                if (CFG_POST_US>0||cfg_i+1<k0) #(CFG_DRAIN_US*1000.0);
            end
            reader_off;
            stream_stop();check_that(8'h5a,miso[1],"STOP: the marker");
            drain();conserve("pause");
            $display("stream: pause: mode %0d, %0d pause(s), the first %0.3f us long; the level of the buffer when each began, in pairs: %0d for the first; made %0d pairs, written %0d, delivered %0d, dropped %0d, %0d gaps of %0d pairs, the first after number %0d",
                     CFG_MODE,k0,t_pause_us/1000.0,pause_level[0],s_written+s_dropped,s_written,delivered,s_dropped,gaps,gap_pairs,first_gap_seq);
        end else if (SCENARIO=="throughput"||SCENARIO=="rate") begin
            // 4. The source faster than the line, the host reading without a stop
            permit=1;#2000;
            stream_start(CFG_MODE);check_that(CFG_MODE,miso[2],"START: the mode echo'd");
            wait_ready(50);
            check_content=(CFG_MODE!=1);host_reset();
            measuring=1;measure_batches=0;
            reader_run=1;
            if (SCENARIO=="throughput") wait (measure_batches>=CFG_BATCHES);
            else #(CFG_PREROLL_US*1000.0);
            reader_off;
            measuring=0;
            stream_stop();check_that(8'h5a,miso[1],"STOP: the marker");
            drain();conserve(SCENARIO);
            $display("stream: %0s: mode %0d, %0d batches between the first and the last of %0d, %0d payload bytes in %0.0f ns at the pins of the host: %0.3f bytes a second of pairs, %0.0f bytes a second on the line; %0d STATUS polls; %0d pairs made, %0d dropped",
                     SCENARIO,CFG_MODE,measure_batches-1,measure_batches,measure_bytes,measure_to-measure_from,measure_bytes*1e9/(measure_to-measure_from),
                     (measure_batches-1)*(7+2*BATCH)*1e9/(measure_to-measure_from),measure_polls,s_written+s_dropped,s_dropped);
        end else if (SCENARIO=="wrap") begin
            // 5. Two turns round the buffer with the host keeping up: every pair once, in order
            CFG_MODE=1;              // the I/Q of the stream of the bench: its file when DUMP
            permit=1;#2000;
            stream_start(1);check_that(1,miso[2],"START: the mode echo'd");
            wait_ready(50);
            check_content=0;host_reset();
            reader_run=1;
            #(CFG_PREROLL_US*1000.0);
            reader_off;
            stream_stop();check_that(8'h5a,miso[1],"STOP: the marker");
            drain();conserve("wrap");
            $display("stream: wrap: %0d pairs delivered in %0d batches over %0d turns of the buffer of %0d pairs, %0d dropped, %0d gaps",delivered,batches,s_written/8192,8192,s_dropped,gaps);
        end else $fatal(1,"no such scenario as %0s",SCENARIO);

        $fclose(trace);
        if (dump_file) begin $fclose(dump_file);dump_file=0;end
        $display("MISO moves %0d times, %0.1f .. %0.1f ns after the falling edge before it, CS_N or SCK",moves,early,late);
        $display("host window: %0d sampling edges, half period %0.1f ns, MISO stable from %0f ns before to %0f ns after each, for %0.1f ns at the least; MOSI valid %0.0f ns after the falling edge",
                 edges,HALF_NS,SETUP_NS,HOLD_NS,quiet,MOSI_VALID_NS);
        $display("window monitor: %0d sampling edges watched by event, the two ends of the window included; %0d moves of MISO, %0d in a window; one time step %0.4f ns",
                 edges,moves,window_moves,time_step);
        $display("window margins: setup side %0.3f ns to spare at the least, MISO moved %0.3f ns before its sampling edge, byte %0d bit %0d of transaction %0d; hold side %0.3f ns to spare at the least, MISO moved %0.3f ns after its sampling edge, byte %0d bit %0d of transaction %0d",
                 quiet,quiet+SETUP_NS,quiet_j,quiet_bits,quiet_transactions,hold,hold+HOLD_NS,hold_j,hold_bits,hold_transactions);
        $display("stream: %0s, %0d transactions, %0d stream checks, %0d frame checks, %0d differ; trace in %0s",
                 (errors_stream==0&&errors_frame==0)?"PASS":"FAIL",transactions,checks_stream,checks_frame,errors_stream+errors_frame,TRACE);
        $finish;
    end
`ifdef DEBUG_STREAM
    // With DEBUG_STREAM the bench prints what is on the line, for a run that
    // fails: every move of the output register of the port, the read side of
    // the buffer at the end of the bytes of a READ and while a word is on its
    // way, and the count of the producer on its way through the port. From
    // the time DEBUG_FROM on, in the units of the bench (ps here), and
    // DEBUG_LINES lines of each at the most.
    `ifndef DEBUG_FROM
        `define DEBUG_FROM 0
    `endif
    `ifndef DEBUG_LINES
        `define DEBUG_LINES 60
    `endif
    always @(dut.frame_port.miso_bit) $display("MISO %0t -> %b own %b bit %b owns %b | stream shifted %08x, frame shifted %08x",
        $realtime,dut.frame_port.miso_bit,dut.stream_own,dut.stream_bit,dut.stream_port.owns,dut.stream_port.shifted,dut.frame_port.shifted);
    integer rshown=0;
    always @(posedge dut.fast) if (rshown<`DEBUG_LINES&&$realtime>=`DEBUG_FROM&&
        (dut.stream_port.byte_end===1'b1&&dut.stream_port.bidx>4'd5||dut.stream_port.fetch!==0)) begin
        rshown++;
        $display("READ %0t bidx %0d | rd_addr %0d rd_data %03x fetch %0d line %02x | valid %04x limit %0d served %0d sending %b next_data %b consumed %0d ahead %0d avail %0d | mem %03x %03x %03x %03x",
            $realtime,dut.stream_port.bidx,dut.stream_port.rd_addr,dut.stream_rd_data,dut.stream_port.fetch,dut.stream_port.line_byte,
            dut.stream_port.valid,dut.stream_port.limit,dut.stream_port.served,dut.stream_port.sending,dut.stream_port.next_data,
            dut.stream_port.consumed,dut.stream_port.ahead,dut.stream_port.avail,dut.buffer.memory[0],dut.buffer.memory[1],
            dut.buffer.memory[2],dut.buffer.memory[3]);
    end
    integer gray_shown=0;
    always @(posedge dut.fast) if (gray_shown<`DEBUG_LINES&&$realtime>=`DEBUG_FROM&&
        (dut.written_gray!==dut.stream_port.written_sync||dut.producer.written!==dut.stream_port.written)) begin
        gray_shown++;
        $display("GRAY %0t written %0d gray %08x | meta %08x sync %08x | decoded %0d",
            $realtime,dut.producer.written,dut.written_gray,dut.stream_port.written_meta,dut.stream_port.written_sync,dut.stream_port.written);
    end
`endif
    initial begin #500000000;$fatal(1,"timeout after %0d transactions, %0d edges of the converter",transactions,tx_index);end
endmodule
