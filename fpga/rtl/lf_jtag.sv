// USER2. Host writes 0x4c46_00xx. Bits 5, 4:3 and 2:0 are enable, level and frequency.
module lf_jtag(input wire tck,sel,cap,shift,update,tdi,ack,ready,active,permit,
               output wire tdo,output reg request=0,output reg [5:0] settings=0);
    reg [31:0] dr=0;
    (* ASYNC_REG="TRUE" *) reg [2:0] ack_s=0, ready_s=0, active_s=0, permit_s=0;
    assign tdo=dr[0];
    always @(posedge tck) begin
        ack_s<={ack_s[1:0],ack};ready_s<={ready_s[1:0],ready};
        active_s<={active_s[1:0],active};permit_s<={permit_s[1:0],permit};
        if (sel && cap)
            dr<={16'h4c52,5'd0,permit_s[2],ready_s[2],active_s[2],ack_s[2],request,settings};
        else if (sel && shift) dr<={tdi,dr[31:1]};
        if (sel && update && dr[31:6]=={16'h4c46,10'd0} && ack_s[2]==request) begin
            settings<=dr[5:0];request<=~request;
        end
    end
endmodule
