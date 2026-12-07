`timescale 1ns/1ps
// The digital self-test of adc27_top in the simulator. The transactions of a
// stimulus file (tests/host pm3_spi_trace stimulate) go over the SPI pins,
// every byte on MOSI and on MISO is written to a trace file for the host
// side to check byte by byte (pm3_spi_trace check).
// The master is the SPIM of the nRF52840 (PS v1.1, 6.25.7.1):
//   * 8 MHz is the most it does (tSPIM,CSCK 125 ns); with RATE_4M defined the
//     pins run at the 4 MHz of the first board;
//   * MOSI is valid up to 59 ns after the falling edge of SCK (tSPIM,VMO), so
//     it changes there: at 8 MHz that is 3.5 ns before the rising edge;
//   * MISO has to be stable from 19 ns before the rising edge (tSPIM,SUMI)
//     until 18 ns after it (tSPIM,HMI). The window of the host, from 19 ns
//     before the edge to 18 ns after it with both ends included, is watched
//     by event: a move of MISO in it fails the run, and so does X or Z there,
//     at every sampling edge, the first bit, byte boundaries and the last bit
//     before CS_N rises included. A move exactly on an end has nothing to
//     spare and fails as well; one time step outside it is outside. The data
//     itself is read at the edge, as the master does, and at four more points
//     of the window, its two ends among them: the five have to agree;
//   * SCK is asynchronous to the fast clock of the FPGA. Every transaction
//     starts a fixed time after a rising edge of CLK27 plus a phase that
//     moves by an eighth of the fast period per transaction, the fast clock
//     being that of CLK27: eight phases, the same in every run.
// The transmitters stay off throughout, AFE_PERMIT is never raised.
// With GATE defined the same bench drives the netlist of build.tcl with its
// delays (tools/selftest_gate.tcl): the internals it prints are then gone,
// the start-up counter and the pins stay.
// fpga/sim/selftest_glitch.sv is a second top level for the directed cases
// of the window monitor: it puts one pulse on MISO, the case by a define.
module selftest_tb;
`ifdef RATE_4M
    parameter real HALF_NS=125; // 4 MHz, the first board
`else
    parameter real HALF_NS=62.5; // 8 MHz, the most the nRF SPIM does
`endif
    // nRF52840 PS v1.1, 6.25.7.1
    parameter real MOSI_VALID_NS=59; // tSPIM,VMO, SCK up to 8 MHz
    localparam real SETUP_NS=19;     // tSPIM,SUMI, MISO to the sampling edge
    localparam real HOLD_NS=18;      // tSPIM,HMI, the sampling edge to MISO
    // The fast clock of the FPGA, 216.96 MHz: SCK moves against it
    localparam real FAST_NS=1000.0/216.96;
    localparam real PHASE_NS=FAST_NS/8;
    reg CLK27=0,AFE_PERMIT=0;
    reg [7:0] ADC_D=0;
    wire ADC_CLOCK,SPI_MISO,TX_HF,TX_LF,TXOE1_N,TXOE2_N,TXOE3_N,TXOE4_N,LF_TUNE_EN,LF_TUNE_A0,LF_TUNE_A1;
    reg SPI_SCK=0,SPI_MOSI=0,SPI_CS_N=1;
    adc27_top dut(CLK27,AFE_PERMIT,ADC_D,ADC_CLOCK,SPI_SCK,SPI_MOSI,SPI_CS_N,SPI_MISO,
                  TX_HF,TX_LF,TXOE1_N,TXOE2_N,TXOE3_N,TXOE4_N,LF_TUNE_EN,LF_TUNE_A0,LF_TUNE_A1);
    always #18.436578 CLK27=~CLK27;
    // When MISO moves, against the falling edge before it, CS_N or SCK, at
    // the pins: the earliest and the latest move over the run. The first bit
    // of a transaction is 0 and moves nothing. For the netlist with its
    // delays; in the RTL they are only so many fast clocks.
    realtime fell_at=0,last_move=-1e9;
    real early=1e6,late=0,d;
    integer moves=0;
    always @(negedge SPI_CS_N) fell_at=$realtime;
    always @(negedge SPI_SCK) fell_at=$realtime;
    always @(SPI_MISO) if (!SPI_CS_N) begin
        d=$realtime-fell_at;
        moves++;
        last_move=$realtime;
        if (d<early) early=d;
        if (d>late) late=d;
    end
    // How long MISO had been stable when the window opened, the least over
    // the run, and at which bit
    real quiet=1e9;
    integer quiet_j=0,quiet_bits=0,quiet_transactions=0;
    integer edges=0,first_edges=0,boundary_edges=0,last_edges=0,length_now=0;
    // The CFG board: P3 P4 P5 N4 are TXOE*_N, high turns the driver off
    always @(posedge CLK27) if (TXOE1_N!==1||TXOE2_N!==1||TXOE3_N!==1||TXOE4_N!==1) $fatal(1,"a transmitter output is enabled");
    // Nothing of the analog side moves without the permit: the carrier, the ADC clock
`ifdef GATE
    // The netlist has no names to look at: TXOE2_N and TXOE3_N follow the carrier
    always @(posedge CLK27) if (TX_LF!==0||TXOE2_N!==1||TXOE3_N!==1||ADC_CLOCK!==0) $fatal(1,"the analog side moved without a permit");
`else
    always @(posedge CLK27) if (dut.permit_sync!==0||dut.lfon!==0||ADC_CLOCK!==0) $fatal(1,"the analog side moved without a permit");
`endif

    // In the build directory: the path of a plusarg does not survive cmd.exe
    localparam STIMULUS="stimulus.txt",TRACE="trace.txt";
    integer stimulus,trace,debug_file,debug_no=-1,bytes,j,bits,transactions=0;
    // The longest transaction: the header and twice the buffer, an outside request
    localparam MOSI_BYTES=8197;
    reg [7:0] mosi[0:MOSI_BYTES-1],rx_mosi,rx_miso;
    string text;

    // The window of the host at the sampling edge that is coming, watched by
    // event. It runs from SETUP_NS before the edge to HOLD_NS after it, both
    // ends included: the five reads of the data take the value at the ends.
    // Both are fixed at the falling edge before, so where an event of MISO
    // falls does not depend on the order the simulator takes within a time
    // step. A move in the window fails the run, and so does X or Z: the five
    // reads can miss a pulse that gives the level back between two of them,
    // this one cannot. One time step is the precision the simulation runs
    // with, measured below; half of it is the tolerance of the comparisons,
    // an event one time step behind an end is outside.
    realtime edge_at=0,window_from=-1e9,window_until=-1e9,time_step=0;
    integer window_moves=0;
    // The edge whose window closed last, and the first move of MISO after it
    integer edge_j=0,edge_bits=0,edge_transactions=0;
    bit hold_pending=0;
    real hold=1e9;
    integer hold_j=0,hold_bits=0,hold_transactions=0;
    reg before_move=0;
    always @(SPI_MISO) begin
        if ($realtime>=window_from-time_step/2 && $realtime<=window_until+time_step/2) begin
            window_moves++;
            if ($isunknown(SPI_MISO))
                $fatal(1,"MISO is X or Z inside the window of the host, %0.3f ns from the sampling edge of byte %0d bit %0d of transaction %0d: %b to %b",
                       $realtime-edge_at,j,bits,transactions,before_move,SPI_MISO);
            $fatal(1,"MISO moves inside the window of the host, %0.3f ns from the sampling edge of byte %0d bit %0d of transaction %0d: %b to %b",
                   $realtime-edge_at,j,bits,transactions,before_move,SPI_MISO);
        end
        if (hold_pending && $realtime>window_until+time_step/2) begin
            hold_pending=0;
            if ($realtime-window_until<hold) begin
                hold=$realtime-window_until;
                hold_j=edge_j;hold_bits=edge_bits;hold_transactions=edge_transactions;
            end
        end
        before_move=SPI_MISO;
    end

    // One line of the stimulus: hex bytes separated by blanks, the count back
    // in bytes, -1 at the end of the file. Character by character: a line of
    // 4096 data bytes is longer than what the simulator reads at once. 10 is
    // the line feed, 13 and 9 the carriage return and the tab.
    task read_line(output integer count);
        integer c,digit,high;
        reg have;
        begin
            count=0;have=0;
            c=$fgetc(stimulus);
            while (c!=-1&&c!=10) begin
                if (c==32||c==13||c==9) ;
                else begin
                    if (c>=48&&c<=57) digit=c-48;
                    else if (c>=97&&c<=102) digit=c-97+10;
                    else if (c>=65&&c<=70) digit=c-65+10;
                    else begin $fatal(1,"not a hex digit in the stimulus");digit=0;end
                    if (!have) begin high=digit;have=1;end
                    else begin
                        if (count>=MOSI_BYTES)$fatal(1,"a line of the stimulus is longer than %0d bytes",MOSI_BYTES);
                        mosi[count]={high[3:0],digit[3:0]};count++;have=0;end
                end
                c=$fgetc(stimulus);
            end
            if (c==-1&&count==0) count=-1;
        end
    endtask

    // One bit, as the master sees it. Mode 0: MOSI changes after the falling
    // edge and is read by the slave at the rising one, MISO the other way
    // round. The bit starts at the falling edge: MOSI is valid MOSI_VALID_NS
    // after it, the window of the host opens SETUP_NS before the rising edge
    // and closes HOLD_NS after it. MISO is read at five points of the window
    // and watched by event over all of it, the two ends included.
    task bit_of_master(input mosi_bit);
        reg seen,first;
        begin
            SPI_SCK=0; // the falling edge
            // The ends of the window at the sampling edge that is coming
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
            // The edge the hold side is measured from, and which kind of bit
            edge_j=j;edge_bits=bits;edge_transactions=transactions;hold_pending=1;
            edges++;
            if (bits==7&&j==0) first_edges++;
            else if (bits==7) boundary_edges++;
            if (bits==0&&j==length_now-1) last_edges++;
            rx_miso={rx_miso[6:0],SPI_MISO};rx_mosi={rx_mosi[6:0],SPI_MOSI};
            if (SPI_MISO!==first) $fatal(1,"MISO moves inside the window of the host, at its sampling edge: byte %0d bit %0d",j,bits);
            // debug.txt in the build directory, a transaction number: its internals go to the console
`ifndef GATE
            if (transactions==debug_no)
                $display("%0t rise byte %0d bit %0d miso %b | shifted %08x held %08x",$time,j,bits,SPI_MISO,dut.selftest.shifted,dut.selftest.held);
`endif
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
                for (bits=7;bits>=0;bits=bits-1) begin
                    bit_of_master(mosi[j][bits]);
                end
                text={text,$sformatf("%02x:%02x",rx_mosi,rx_miso)};if (j<length-1) text={text," "};
            end
            // The last falling edge, and CS_N high with it, as the master does
            SPI_SCK=0;SPI_CS_N=1;
            // MISO reads low again once the port is not selected
            #200;if (SPI_MISO!==0)$fatal(1,"MISO driven while CS_N is high");
            #4800; // with the 200 ns: a burst of the source takes under 5 us
            $fdisplay(trace,text);transactions++;
        end
    endtask

    initial begin
        realtime t0;

        if (MOSI_VALID_NS>=HALF_NS) $fatal(1,"MOSI would not be valid at the rising edge of SCK");
        // One time step of this simulation
        t0=$realtime;#1step;time_step=$realtime-t0;
        debug_file=$fopen("debug.txt","r");
        if (debug_file!=0) begin
            void'($fscanf(debug_file,"%d",debug_no));
            $fclose(debug_file);
        end
        stimulus=$fopen(STIMULUS,"r");
        if (stimulus==0)$fatal(1,"no stimulus file %0s",STIMULUS);
        trace=$fopen(TRACE,"w");
        // The MMCM locks, the design runs: the port says so with RUNNING
        wait (dut.startup[2]===1'b1);
        #1000;
        read_line(bytes);
        while (bytes>=0) begin
            if (bytes>0) transaction(bytes);
            read_line(bytes);
        end
        $fclose(stimulus);$fclose(trace);
        $display("selftest_tb: PASS, %0d transactions, %0s",transactions,TRACE);
        $display("MISO moves %0d times, %0.1f .. %0.1f ns after the falling edge before it, CS_N or SCK", moves, early, late);
        $display("host window: %0d sampling edges, half period %0.1f ns, MISO stable from 19 ns before to 18 ns after each, for %0.1f ns at the least; MOSI valid %0.0f ns after the falling edge",
                 edges, HALF_NS, quiet, MOSI_VALID_NS);
        $display("window monitor: %0d sampling edges watched by event, the two ends of the window included, %0d first bits, %0d byte boundaries, %0d last bits, %0d others; %0d moves of MISO, %0d in a window; one time step %0.4f ns",
                 edges, first_edges, boundary_edges, last_edges, edges-first_edges-boundary_edges-last_edges, moves, window_moves, time_step);
        $display("window margins: setup side %0.3f ns to spare at the least, MISO moved %0.3f ns before its sampling edge, byte %0d bit %0d of transaction %0d; hold side %0.3f ns to spare at the least, MISO moved %0.3f ns after its sampling edge, byte %0d bit %0d of transaction %0d",
                 quiet, quiet+SETUP_NS, quiet_j, quiet_bits, quiet_transactions, hold, hold+HOLD_NS, hold_j, hold_bits, hold_transactions);
        $finish;
    end
`ifndef GATE
    // The clock edges of the port inside that transaction, before they take effect
    always @(posedge dut.fast) begin
        if (transactions==debug_no && (dut.selftest.go || dut.selftest.sck_rise))
            $display("%0t %s rx_bits %0d bytes_in %0d served %0d more %b in_w %0d raddr %0d shifted %08x held %08x addr %04x byte %02x outside %b in_buffer %b",$time,
                     dut.selftest.go?"end ":"rise",dut.selftest.rx_bits,dut.selftest.bytes_in,dut.selftest.served,dut.selftest.more,
                     dut.selftest.byte_in_word,dut.selftest.read_addr,dut.selftest.shifted,dut.selftest.held,
                     dut.selftest.addr,dut.selftest.rx_byte,dut.selftest.request_outside,dut.selftest.in_buffer);
    end
`endif

    // No lock, no test
    initial begin #1000000;if (dut.startup[2]!==1'b1)$fatal(1,"the clock did not lock in 1 ms");end
endmodule
