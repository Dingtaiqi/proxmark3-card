module lf_carrier #(
    parameter integer POWER_CYCLES=27120000,  // 1 s from FPGA configuration
    parameter integer GUARD_CYCLES=271200     // 10 ms quiet on either side of bank selection
)(
    input wire clk, permit, request, input wire [5:0] settings,
    output reg ack=0, output wire ready, active, tx,
    output reg [1:0] bank_addr=0, output reg bank_en=0, output reg ready_status=0,emit_status=0
);
    (* ASYNC_REG="TRUE" *) reg [2:0] rq=0, ok=0;
    (* ASYNC_REG="TRUE" *) reg [5:0] command_meta=0, command=0;
    reg [$clog2(POWER_CYCLES+1)-1:0] boot=0;
    reg [$clog2(GUARD_CYCLES+1)-1:0] guard=0;
    localparam IDLE=0, DISCHARGE=1, SETTLE=2, EMIT=3;
    reg [1:0] state=IDLE, level=0;
    reg [2:0] freq=0;
    reg [23:0] phase=0, increment=0;
    reg pulse=0;
    assign ready=(boot==POWER_CYCLES);
    assign active=permit && ok[2] && ready && state==EMIT;
    assign tx=active && pulse;
    function [23:0] step(input [2:0] band);
        case(band)
            0: step=77329; 1: step=82896; 2: step=154657;
            3: step=231986; 4: step=309314; default: step=0;
        endcase
    endfunction
    function [3:0] width(input [1:0] code);
        case(code)
            0: width=2; 1: width=3; 2: width=4; default: width=8;
        endcase
    endfunction
    always @(posedge clk) begin
        ready_status<=ready; emit_status<=state==EMIT && ok[2] && ready;
        rq<={rq[1:0],request}; ok<={ok[1:0],permit};
        command_meta<=settings; command<=command_meta;
        if (!ready) boot<=boot+1'b1;
        if (!ok[2] || !ready) begin
            ack<=rq[2]; state<=IDLE; bank_en<=0; pulse<=0; phase<=0;
        end else if (rq[2]!=ack) begin
            ack<=rq[2]; bank_en<=0; pulse<=0; phase<=0;
            if (command[5] && command[2:0]<5) begin
                level<=command[4:3];freq<=command[2:0];increment<=step(command[2:0]);
                guard<=GUARD_CYCLES-1;state<=DISCHARGE;
            end else state<=IDLE;
        end else case (state)
            DISCHARGE: if (guard==0) begin
                bank_addr<=freq[1:0];bank_en<=(freq<4);
                guard<=GUARD_CYCLES-1;state<=SETTLE;
            end else guard<=guard-1'b1;
            SETTLE: if (guard==0) begin state<=EMIT; phase<=0; pulse<=0; end
                    else guard<=guard-1'b1;
            EMIT: begin phase<=phase+increment; pulse<=(phase[23:20]<width(level)); end
            default: begin pulse<=0; phase<=0; end
        endcase
    end
endmodule
