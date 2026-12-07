`timescale 1ns/1ps
// One frame of the capture of PM3-Card-SI3 (R9B): 16384 bytes, written in
// the clock of the returned latch clock and read in the clock of the port.
// A block RAM with two ports, nothing else crosses between the two: the
// frame is read only when it is frozen, see si3_frame_capture.sv and
// si3_frame_port.sv.
module si3_frame_store #(parameter ADDR_BITS=14)(
    input wire wr_clk,wr_en,input wire [ADDR_BITS-1:0] wr_addr,input wire [7:0] wr_data,
    input wire rd_clk,input wire [ADDR_BITS-1:0] rd_addr,output reg [7:0] rd_data);
    (* ram_style="block" *) reg [7:0] memory [0:(1<<ADDR_BITS)-1];
    always @(posedge wr_clk) if (wr_en) memory[wr_addr]<=wr_data;
    always @(posedge rd_clk) rd_data<=memory[rd_addr];
endmodule
