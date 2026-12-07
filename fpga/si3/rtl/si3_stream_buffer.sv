`timescale 1ns/1ps
// The buffer of the continuous receive path of PM3-Card-SI3: 16384 words of
// 9 bits, a block RAM with two ports, written one word a clock in the clock of
// the returned latch clock and read one word a clock in the clock of the port.
// Nothing else crosses between the two clocks here.
//   * the eight low bits of a word are a byte on the wire: the I and the Q of
//     a pair, in that order, two words a pair;
//   * the ninth bit is a tag. The buffer is 64 blocks of 256 bytes, 128 pairs.
//     The first 32 bytes of a block carry, in their ninth bits, the number of
//     the pair the block begins with, counted by the producer over everything
//     it made, written and dropped alike; the ninth bit of the other bytes is
//     0. So the number travels with the data and crosses no clock domain.
// A block is written from its first pair, the tag first; a pair is in the
// buffer once its Q is written, which is what the producer counts. The port
// reads the tag of a block before its first byte goes out, see
// si3_stream_port.sv.
module si3_stream_buffer(
    input wire wr_clk,wr_en,input wire [13:0] wr_addr,input wire [8:0] wr_data,
    input wire rd_clk,input wire [13:0] rd_addr,output reg [8:0] rd_data);
    (* ram_style="block" *) reg [8:0] memory [0:16383];
    always @(posedge wr_clk) if (wr_en) memory[wr_addr]<=wr_data;
    always @(posedge rd_clk) rd_data<=memory[rd_addr];
endmodule
