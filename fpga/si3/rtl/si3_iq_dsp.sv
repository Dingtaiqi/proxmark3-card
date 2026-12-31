`timescale 1ns/1ps
// The mixer and decimator of the continuous receive path of PM3-Card-SI3: a
// sample of 8 bits a clock of the returned clock in, an I/Q pair of two bytes
// 339 times in 64000 samples out. The numbers are tools/si3_iq_model.py's,
// which writes them down once and makes the test vectors; this is the same
// design in gates. One filter only: the mean of the products over the window,
// a boxcar of 188 or 189 samples, 4.72 us, the window of the 64 clocks of the
// 13.56 MHz reader upstream (fpga/common/hi_reader.v).
//   code        unsigned, 0 to 255, the centre at 128: x = code - 128. An
//               assumption about the converter, to be read off the first board.
//   oscillator  a phase accumulator of 32 bits, +90999620 a sample from 0 at
//               the first valid sample: 847500.0004 Hz. The top ten bits u are
//               the phase the table sees.
//   mixer       c = cosv(u), s = sinv(u), integers -127 to 127 from one table
//               of 256 entries read by quadrant (rtl/si3_iq_table.sv): the
//               cosine of (u + 0.5) / 1024 turns, and the same cosine a quarter
//               turn back for the sine. I accumulates x*c, Q accumulates -x*s.
//               A tone at the oscillator and phase phi gives I = A cos phi and
//               Q = A sin phi; a tone delta above it turns by +delta a second.
//   decimator   a phase accumulator of 339 a sample, modulo 64000. The sample
//               that makes it carry ends a window; the pair is that window's.
//   output      round(sum * 2 / (127 * length)), -128 to 127, saturated. The
//               scale is 1405 for 188 samples and 1398 for 189: a half goes up.
// The pipeline is a clock for the products, a clock for the sum and the scale,
// and a clock for the pair: a pair is `pair_valid` two clocks after the clock
// of the sample that ended its window. A clock without a valid sample, the
// warm-up after a start or the clock stopping with the permission, clears
// everything synchronously: the window in progress is dropped, and the first
// valid sample after it starts a window at phase 0. The last window of a run
// is not output: it would need the sample after it to end it.
module si3_iq_dsp(
    input wire rclock,sample_valid,input wire [7:0] code,
    output reg pair_valid=0,output reg signed [7:0] i_pair=0,q_pair=0);
    localparam [31:0] FTW=32'd90999620;
    localparam [15:0] DEC_STEP=16'd339,DEC_PERIOD=16'd64000;
    // The scale does not fit eleven bits signed: 1405 would read -643
    localparam signed [11:0] SCALE_188=12'sd1405,SCALE_189=12'sd1398;

    // The code about the centre: its top bit is the sign, the rest the size
    wire signed [8:0] x={~code[7],~code[7],code[6:0]};

    // The oscillator and the table, by quadrant: an odd quadrant reads the
    // table backwards, and the sign is the exclusive or of the quadrant's bits
    reg [31:0] phase=0;
    wire [9:0] u=phase[31:22];
    wire [9:0] u_back={u[9:8]+2'd3,u[7:0]};     // a quarter turn back: (u - 256) mod 1024
    wire [7:0] magnitude_c,magnitude_s;
    si3_iq_table cosine(.index(u[8]?~u[7:0]:u[7:0]),.magnitude(magnitude_c));
    si3_iq_table sine(.index(u_back[8]?~u_back[7:0]:u_back[7:0]),.magnitude(magnitude_s));
    wire signed [7:0] c=(u[9]^u[8])?-magnitude_c:magnitude_c;
    wire signed [7:0] s=(u_back[9]^u_back[8])?-magnitude_s:magnitude_s;

    // The products, one clock after their sample
    (* use_dsp="yes" *) reg signed [15:0] product_i=0,product_q=0;
    // The window: its sums, its length, and the accumulator that ends it. A
    // sample's product joins the sum one clock after the sample, so the sum
    // is one sample behind the accumulator unless both are held together.
    reg signed [22:0] acc_i=0,acc_q=0;
    reg [7:0] length=0;
    reg [15:0] dec=0;
    reg follow=0;                  // a product is waiting to be added
    wire signed [22:0] sum_i=acc_i+product_i,sum_q=acc_q+product_q;
    wire [16:0] dec_next=dec+DEC_STEP;
    wire carry=dec_next>=DEC_PERIOD;
    wire [7:0] window_length=length+8'd1;   // if this sample ends the window
    // (a space before a question mark: a digit and a question mark together read as a number with a z)
    wire signed [11:0] scale=window_length==8'd189 ? SCALE_189 : SCALE_188;
    wire signed [34:0] scaled_i=sum_i*scale,scaled_q=sum_q*scale;
    function [7:0] sat8(input signed [9:0] value);
        sat8=value < -10'sd128 ? -8'sd128 : value > 10'sd127 ? 8'sd127 : value[7:0];
    endfunction

    always @(posedge rclock) begin
        if (!sample_valid) begin
            phase<=0;dec<=0;acc_i<=0;acc_q<=0;length<=0;follow<=0;
            pair_valid<=0;i_pair<=0;q_pair<=0;
        end else begin
            phase<=phase+FTW;
            // Q is the negative of the sine product: the sample against e^(-j w t)
            product_i<=x*c;product_q<=-(x*s);
            if (follow) begin
                // the sample that carries ends the window: the sums go out and start over
                acc_i<=carry?23'sd0:sum_i;acc_q<=carry?23'sd0:sum_q;
                dec<=carry?dec_next-DEC_PERIOD:dec_next[15:0];
                length<=carry?8'd0:length+8'd1;
                pair_valid<=carry;
                if (carry) begin
                    i_pair<=sat8((scaled_i+35'sd8388608)>>>24);
                    q_pair<=sat8((scaled_q+35'sd8388608)>>>24);
                end
            end else pair_valid<=0;
            follow<=1;
        end
    end
endmodule
