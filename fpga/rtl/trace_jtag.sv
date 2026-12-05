`timescale 1ns/1ps
// Xilinx USER1, 128 bits, least significant bit first. Address increments at CAPTURE.
module trace_jtag(input wire tck,select,capture,shift,update,tdi,locked,accepted,finished,permit,bad_capture,
    input wire [72:0] read_data,output wire tdo,output reg [8:0] read_addr=0,
    output reg request=0,output reg [41:0] settings=0);
    reg [127:0] dr=0;
    reg [8:0] returned_addr=0;
    (* ASYNC_REG="TRUE" *) reg [2:0] ready_s=0,ack_s=0,done_s=0,permit_s=0,bad_s=0;
    assign tdo=dr[0];
    always @(posedge tck) begin
        returned_addr<=read_addr;permit_s<={permit_s[1:0],permit};bad_s<={bad_s[1:0],bad_capture};
        ready_s<={ready_s[1:0],locked};ack_s<={ack_s[1:0],accepted};done_s<={done_s[1:0],finished};
        if (select && capture) begin
            dr<={16'had27,4'h1,request,ready_s[2],done_s[2],ack_s[2],6'd0,bad_s[2],permit_s[2],7'h00,returned_addr,7'h00,read_data};
            read_addr<=read_addr+1'b1;
        end else if (select && shift) dr<={tdi,dr[127:1]};
        if (select && update) case (dr[127:120])
            8'ha1: if (ready_s[2] && request==done_s[2] && request==ack_s[2]) begin
                settings<=dr[41:0];request<=~request;
            end
            8'ha2: read_addr<=dr[8:0];
            default: ;
        endcase
    end
endmodule
