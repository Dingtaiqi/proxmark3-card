`timescale 1ns/1ps
// A block contains samples taken at fast-clock phases 0..7, phase 0 in bits [7:0].
// The ODDR launches a clock rising edge at phase 0 of each enabled conversion.
module adc_capture (
    input wire fast, running, permit, input wire [7:0] adc_d,
    input wire request, input wire [41:0] settings,
    output reg accepted=0, finished=0, bad_capture=0, output wire drive_high,
    output reg [7:0] sample=0, output reg sample_valid=0,
    input wire read_clock, input wire [8:0] read_addr, output reg [72:0] read_data
);
    reg [2:0] phase=0;
    reg [4:0] cadence=0;
    reg [1:0] mode=2; // 0 continuous, 1 tagged calibration, 2 clock off
    reg launch=0, previous_launch=0, busy=0;
    reg [8:0] address=0, write_addr=0;
    reg [72:0] write_data=0;
    reg queued=0;
    // Stage a complete record before enabling block RAM, leaving three fast-clock
    // intervals for data/address setup and five before the next record can change.
    reg [3:0] settling=0;
    reg [39:0] taps=0;
    (* ASYNC_REG="TRUE" *) reg [4:0] request_sync=0;
    (* ASYNC_REG="TRUE" *) reg [41:0] config_meta=0, config_stable=0;
    (* IOB="TRUE" *) reg [7:0] pad_sample;
    (* SHREG_EXTRACT="NO" *) reg [7:0] resolved;
    reg [63:0] history=0;
    reg [7:0] recent=0, older=0, oldest=0;
    wire [7:0] chosen, word_aligned;
    for(genvar b=0;b<8;b=b+1) begin : lane
        wire [4:0] tap=taps[5*b+:5];
        wire [7:0] window;
        for(genvar q=0;q<8;q=q+1) assign window[q]=history[8*q+b];
        assign chosen[b]=window[tap[2:0]];
        assign word_aligned[b]=tap[4]?recent[b]:(tap[3]?older[b]:oldest[b]);
    end
    // At phase 2, history ends with the preceding period's phase 7.
    // For raw period k, word_aligned represents the launch in period k-3.
    (* ram_style="block" *) reg [72:0] trace[0:511];
    always @(posedge read_clock) read_data <= trace[read_addr];
    always @(posedge fast) begin
        pad_sample <= adc_d;
        resolved <= pad_sample;
        history <= {resolved,history[63:8]};
        request_sync <= {request_sync[3:0],request};
        config_meta<=settings; config_stable<=config_meta;
        if (phase==2 && busy && settling==0 && permit) begin
            write_data<={previous_launch,word_aligned,history};
            write_addr<=address;
        end
        if (phase==5 && queued) trace[write_addr]<=write_data;
    end
    assign drive_high = running && launch && !phase[2];
    always @(posedge fast) begin
        sample_valid<=0;
        if (!running) begin
            phase<=0;cadence<=0;launch<=0;previous_launch<=0;
            mode<=2;accepted<=0;finished<=0;busy<=0;settling<=0;bad_capture<=0;queued<=0;
        end else begin
            phase<=phase+1'b1;
            if (phase==5 && queued) begin
                queued<=0;
                if (&write_addr) finished<=accepted;
            end
            if (phase==7) begin
                previous_launch<=launch;
                // An isolated calibration launch is surrounded by three omitted
                // clocks on either side. Every 32nd block also contains a long full-rate burst.
                launch<= permit && (mode==0 || (mode==1 && (cadence<24 || cadence==27 || cadence==31)));
                cadence<=cadence+1'b1;
            end
            if (phase==2) begin
                oldest<=older; older<=recent; recent<=chosen;
                sample<=word_aligned;
                sample_valid<=permit && mode==0 && settling==0;
                if (request_sync[4]!=accepted && !busy) begin
                    accepted<=request_sync[4]; taps<=config_stable[39:0];mode<=config_stable[41:40];
                    address<=0;settling<=12;
                    if (config_stable[41]) finished<=request_sync[4];
                    else if (!permit) begin mode<=2;bad_capture<=1;finished<=request_sync[4];end
                    else begin busy<=1;bad_capture<=0;end
                end else if (!permit && mode!=2) begin
                    mode<=2;
                    if (busy) begin bad_capture<=1;finished<=accepted;busy<=0;end
                end else if (settling!=0) settling<=settling-1'b1;
                else if (busy) begin
                    address<=address+1'b1;
                    queued<=1;
                    if (&address) busy<=0;
                end
            end
        end
    end
endmodule
