`timescale 1ns/1ps
// si3_iq_dsp by itself in the simulator, against tools/si3_iq_model.py, which
// wrote what the working directory holds: iq_cases.txt, a case a line;
// iq_in_<case>.hex, the codes of a case, one a line; iq_stops.txt, a case, the
// first sample and the length of a stop of the clock, a line. Every pair the
// design outputs is written to iq_rtl_<case>.txt, `number I Q sample` a line:
// the pair's number, its two bytes as they leave, and the sample at the input
// when the pair came, for the model to take the latency from. With a stop the
// file is iq_rtl_<case>_stop.txt. The model compares; this bench looks for X.
// The clock is the returned clock of the board, 25 ns. The codes come a clock
// apart, set at the falling edge as the capture front hands them over, with a
// clock without a valid sample before the first and after the last: the sample
// after a window is what ends it, so the last window of the vector is output.
module si3_iq_tb;
    localparam WARM=24,EXTRA=1,SAMPLES=64000;
    reg rclock=0;
    always #12.5 rclock=~rclock;
    reg sample_valid=0;
    reg [7:0] code=0;
    wire pair_valid;
    wire signed [7:0] i_pair,q_pair;
    si3_iq_dsp dsp(.rclock(rclock),.sample_valid(sample_valid),.code(code),
                   .pair_valid(pair_valid),.i_pair(i_pair),.q_pair(q_pair));

    reg [7:0] codes[0:SAMPLES-1];
    integer sample_now=-1;      // the sample at the input, -1 none
    integer pairs=0;
    integer out_file=0;
    // What the design outputs, read a clock after it put it there
    always @(posedge rclock) if (pair_valid===1'b1) begin
        if ($isunknown(i_pair[7])||$isunknown(q_pair[7]))
            $fatal(1,"pair %0d is X or Z: I %b Q %b",pairs,i_pair,q_pair);
        $fdisplay(out_file,"%0d %0d %0d %0d",pairs,i_pair+(i_pair<0?256:0),q_pair+(q_pair<0?256:0),sample_now);
        pairs++;
    end

    task run_case(input string name,input integer stop_at,input integer stop_len,input string out_name);
        integer n;
        begin
            for (n=0;n<SAMPLES;n++) codes[n]=8'h80;
            $readmemh({"iq_in_",name,".hex"},codes);
            out_file=$fopen(out_name,"w");
            pairs=0;
            @(negedge rclock);sample_valid=0;code=8'h80;sample_now=-1;
            repeat (WARM) @(negedge rclock);
            for (n=0;n<SAMPLES;n++) begin
                if (n==stop_at) begin
                    @(negedge rclock);sample_valid=0;code=8'h80;sample_now=-1;
                    repeat (stop_len) @(negedge rclock);
                end
                code=codes[n];sample_valid=1;sample_now=n;
                @(negedge rclock);
            end
            // the samples after the vector are counted on, so that the last pair's latency reads right
            for (n=SAMPLES;n<SAMPLES+EXTRA;n++) begin code=8'h80;sample_valid=1;sample_now=n;@(negedge rclock);end
            sample_valid=0;code=8'h80;sample_now=-1;
            repeat (4) @(negedge rclock);
            $fclose(out_file);out_file=0;
            $display("case %-10s %0d pairs%0s",name,pairs,stop_len>0?$sformatf(", the clock stopped %0d clocks before sample %0d",stop_len,stop_at):"");
        end
    endtask

    // The oscillator over a whole turn, before any sample: the phase is put on
    // the wires by force and the mixer is read, 1024 phases, `phase c s` a line
    // in iq_wave_rtl.txt, each as it leaves: an unsigned byte
    task wave;
        integer k,file;
        begin
            file=$fopen("iq_wave_rtl.txt","w");
            sample_valid=0;
            for (k=0;k<1024;k++) begin
                force dsp.u=k[9:0];
                #1;
                $fdisplay(file,"%0d %0d %0d",k,dsp.c+(dsp.c<0?256:0),dsp.s+(dsp.s<0?256:0));
                release dsp.u;
            end
            $fclose(file);
        end
    endtask

    initial begin
        integer f,n,stop_at,stop_len,cases=0;
        string name;
        wave();
        f=$fopen("iq_cases.txt","r");
        if (f==0) $fatal(1,"no iq_cases.txt in the working directory: tools/si3_iq_model.py vectors writes it");
        while (!$feof(f)) begin
            name="";n=$fscanf(f,"%s\n",name);
            if (n==1&&name.len()>0) begin run_case(name,0,0,{"iq_rtl_",name,".txt"});cases++;end
        end
        $fclose(f);
        f=$fopen("iq_stops.txt","r");
        if (f!=0) begin
            while (!$feof(f)) begin
                name="";stop_at=0;stop_len=0;
                n=$fscanf(f,"%s %d %d\n",name,stop_at,stop_len);
                if (n==3&&name.len()>0) begin
                    run_case(name,stop_at,stop_len,{"iq_rtl_",name,"_stop.txt"});cases++;
                end
            end
            $fclose(f);
        end
        $display("si3_iq_tb: PASS, %0d cases, %0d samples each, one code a clock of 25 ns",cases,SAMPLES);
        $finish;
    end
    initial begin #300000000;$fatal(1,"timeout");end
endmodule
