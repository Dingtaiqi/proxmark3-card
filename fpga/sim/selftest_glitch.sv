`timescale 1ns/1ps
// A directed pulse on MISO of the testbench, for the window monitor of
// selftest_tb.sv. A second top level that changes nothing in the testbench:
// at one bit of one transaction of the stimulus it forces MISO off its level
// for a time and lets it go. The pulse is placed against the sampling edge of
// that bit; the case is a define at compile time (tools/selftest_sim.tcl,
// tools/selftest_gate.tcl). The transaction is the first of the stimulus with
// five bytes or more, its status read. The bits are counted as the testbench
// counts them, 7 down to 0 in every byte. The first bit of a transaction has
// no falling edge of its own, SCK is low before CS_N falls: that one is met
// 500 ns after CS_N, where the testbench starts it.
//   GLITCH_BETWEEN     byte 2 bit 3: from 14.5 to 12.5 ns before the edge, between two of the five reads of the data
//   GLITCH_FIRST       byte 0 bit 7, the first bit of the transaction: the same
//   GLITCH_BOUNDARY    byte 1 bit 7, the first bit behind a byte boundary: the same
//   GLITCH_LAST        the last byte, bit 0, the last bit before CS_N rises: the same
//   GLITCH_HOLD        byte 2 bit 3: from 3 to 5 ns after the edge, between the read at the edge and the next one
//   GLITCH_TICK        byte 2 bit 3: one time step wide, 14.5 ns before the edge
//   GLITCH_UNKNOWN     byte 2 bit 3: X from 14.5 to 12.5 ns before the edge
//   GLITCH_TO_OPEN     byte 2 bit 3: a pulse that ends exactly when the window opens, 19 ns before the edge
//   GLITCH_JUST_OPEN   byte 2 bit 3: one that ends one time step after the window opened
//   GLITCH_FROM_CLOSE  byte 2 bit 3: one that starts exactly when the window closes, 18 ns after the edge
//   GLITCH_JUST_CLOSE  byte 2 bit 3: one that starts one time step before the window closes
//   GLITCH_BEFORE      byte 2 bit 3: one that ends one time step before the window opens: outside
//   GLITCH_AFTER       byte 2 bit 3: one that starts one time step after the window closed: outside
// The window has both ends included: the four cases around its ends place an
// event on an end, one time step inside it and one time step outside.
// A pulse that gives the level back leaves the data as it was: the trace of
// the run is the same, only the window monitor can tell it was there.
module selftest_glitch;
`ifdef RATE_4M
    parameter real HALF_NS=125; // 4 MHz, the first board
`else
    parameter real HALF_NS=62.5; // 8 MHz, the most the nRF SPIM does
`endif
    localparam real SETUP_NS=19; // tSPIM,SUMI
    localparam real HOLD_NS=18;  // tSPIM,HMI
    localparam real PULSE_NS=2;
    real time_step=0,at=0,width=PULSE_NS;
    integer target_byte=2,target_bit=3,target_transaction=-1;
    bit unknown=0;
    // The bytes of every line of the stimulus, and where the master is
    integer stimulus,lengths[0:1023],count=0,transaction_no=-1,byte_no=0,bit_no=7,c,digits,i;
    bit done=0,armed=0,first_edge=1;

    initial begin
        realtime t0;

        // One time step of this simulation, as the testbench measures it
        t0=$realtime;#1step;time_step=$realtime-t0;
        // The length of every transaction of the stimulus, for the one that
        // carries the pulse and for its last byte
        stimulus=$fopen("stimulus.txt","r");
        if (stimulus==0)$fatal(1,"selftest_glitch: no stimulus file in the build directory");
        digits=0;
        c=$fgetc(stimulus);
        while (c!=-1) begin
            if (c==10) begin
                if (digits!=0) begin
                    if (count>1023)$fatal(1,"selftest_glitch: more than 1024 transactions in the stimulus");
                    lengths[count]=digits/2;count++;
                end
                digits=0;
            end else if ((c>=48&&c<=57)||(c>=97&&c<=102)||(c>=65&&c<=70)) digits++;
            c=$fgetc(stimulus);
        end
        if (digits!=0) begin
            lengths[count]=digits/2;count++;
        end
        $fclose(stimulus);
`ifdef GLITCH_BETWEEN
        at=-14.5;
`endif
`ifdef GLITCH_FIRST
        target_byte=0;target_bit=7;at=-14.5;
`endif
`ifdef GLITCH_BOUNDARY
        target_byte=1;target_bit=7;at=-14.5;
`endif
`ifdef GLITCH_LAST
        target_byte=-1;target_bit=0;at=-14.5;
`endif
`ifdef GLITCH_HOLD
        at=3;
`endif
`ifdef GLITCH_TICK
        at=-14.5;width=time_step;
`endif
`ifdef GLITCH_UNKNOWN
        at=-14.5;unknown=1;
`endif
`ifdef GLITCH_TO_OPEN
        at=-SETUP_NS-PULSE_NS;
`endif
`ifdef GLITCH_JUST_OPEN
        at=-SETUP_NS+time_step-PULSE_NS;
`endif
`ifdef GLITCH_FROM_CLOSE
        at=HOLD_NS;
`endif
`ifdef GLITCH_JUST_CLOSE
        at=HOLD_NS-time_step;
`endif
`ifdef GLITCH_BEFORE
        at=-SETUP_NS-time_step-PULSE_NS;
`endif
`ifdef GLITCH_AFTER
        at=HOLD_NS+time_step;
`endif
        for (i=0;i<count;i=i+1) begin
            if (target_transaction<0&&lengths[i]>=5) target_transaction=i;
        end
        if (target_transaction<0)$fatal(1,"selftest_glitch: no transaction of five bytes or more in the stimulus");
        if (target_byte<0) target_byte=lengths[target_transaction]-1;
        $display("selftest_glitch: one time step %0.4f ns; the pulse goes to byte %0d bit %0d of transaction %0d, %0d bytes long: from %0.3f to %0.3f ns against the sampling edge",
                 time_step,target_byte,target_bit,target_transaction,lengths[target_transaction],at,at+width);
    end

    // The pulse, half a period and its own place from now
    task put_pulse(input integer pulse_byte,input integer pulse_bit);
        begin
            #(HALF_NS+at);
            $display("glitch: MISO forced to %s at %0.3f ns against the sampling edge of byte %0d bit %0d of transaction %0d, for %0.3f ns",
                     unknown?"X":"the other level",at,pulse_byte,pulse_bit,transaction_no,width);
            if (unknown) force selftest_tb.SPI_MISO=1'bx;
            else force selftest_tb.SPI_MISO=~selftest_tb.SPI_MISO;
            #width;
            release selftest_tb.SPI_MISO;
            $display("glitch: released at %0.3f ns against the sampling edge, MISO reads %b again",at+width,selftest_tb.SPI_MISO);
        end
    endtask

    // A transaction starts with CS_N low and its first bit half a period
    // behind the 500 ns the master waits: that bit has no falling edge, SCK
    // is low already
    always @(negedge selftest_tb.SPI_CS_N) begin
        transaction_no++;byte_no=0;bit_no=6;first_edge=1;
        armed=!done && transaction_no==target_transaction;
        if (armed && target_byte==0 && target_bit==7) begin
            armed=0;done=1;
            #500;
            put_pulse(0,7);
        end
    end

    // Every other bit starts at a falling edge: the second to the eighth of
    // the first byte, then all eight of every byte
    always @(negedge selftest_tb.SPI_SCK) if (!selftest_tb.SPI_CS_N) begin
        if (!first_edge) begin
            if (bit_no==0) begin bit_no=7;byte_no++;end else bit_no--;
        end
        first_edge=0;
        if (armed && byte_no==target_byte && bit_no==target_bit) begin
            armed=0;done=1;
            put_pulse(byte_no,bit_no);
        end
    end
endmodule
