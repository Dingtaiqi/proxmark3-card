 `timescale 1ns/1ps
module lf_tb;
    reg clk=0, permit=0, req=0;reg [5:0] cfg=0;
    wire ack,ready,active,tx,en;wire [1:0] addr;
    lf_carrier #(.POWER_CYCLES(32),.GUARD_CYCLES(24)) dut(clk,permit,req,cfg,ack,ready,active,tx,addr,en,,);
    always #18.436578 clk=~clk;
    task ticks(input integer n);repeat(n) @(negedge clk);endtask
    task issue(input [5:0] word);cfg=word;req=~req;ticks(5);if(ack!=req)$fatal(1,"mailbox");endtask
    integer k,j,i,edges,hi,last,first,final_edge; real f,d;
    real freqs[5];real duties[4];
    initial begin
        freqs[0]=125000;freqs[1]=134000;freqs[2]=250000;freqs[3]=375000;freqs[4]=500000;
        duties[0]=0.125;duties[1]=0.1875;duties[2]=0.25;duties[3]=0.5;
        permit=1;issue(32);ticks(40);if(active||!ready)$fatal(1,"cold-start command replayed");
        for(k=0;k<5;k=k+1) for(j=0;j<4;j=j+1) begin
            issue(32+j*8+k);if(active || en)$fatal(1,"hot switching");
            ticks(20);if(active)$fatal(1,"discharge");ticks(20);if(active)$fatal(1,"settling");
            ticks(10);if(!active || en!=(k<4) || addr!=k%4)$fatal(1,"wrong branch");
            hi=0;edges=0;last=0;first=-1;final_edge=-1;
            for(i=0;i<40000;i=i+1) begin
                ticks(1);if(tx)hi=hi+1;
                if(tx&&!last)begin if(edges==0)first=i;final_edge=i;edges=edges+1;end
                last=tx;
            end
            // Discard the first apparent edge when sampling begins mid-pulse.
            f=27120000.0*(edges-1)/(final_edge-first);d=hi/40000.0;
            if(f<freqs[k]*0.998 || f>freqs[k]*1.002 || d<duties[j]-0.004 || d>duties[j]+0.004)$fatal(1,"carrier %f duty %f",f,d);
            $display("LF %0d %0d %0.3f Hz duty %0.5f",k,j,f,d);
        end
        permit=0;#1;if(active||tx)$fatal(1,"permit did not mute immediately");
        ticks(5);permit=1;ticks(90);if(active||en)$fatal(1,"re-armed without command");
        issue(32+7);ticks(60);if(active||en)$fatal(1,"invalid band");
        issue(32);ticks(65);if(!active)$fatal(1,"valid re-arm");
        issue(0);ticks(50);if(active||en)$fatal(1,"stop");
        $display("PASS LF20");$finish;
    end
endmodule
