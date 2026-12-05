 `timescale 1ns/1ps
module lf_bus_tb;
 reg clk=0,tck=0,sel=1,cap=0,sh=0,upd=0,tdi=0,permit=1;
 always #18.436578 clk=~clk;
 wire req,ack,ready,active,tx,en,rs,es,tdo; wire [1:0] addr;wire [5:0] cfg;
 lf_jtag bus(tck,sel,cap,sh,upd,tdi,ack,rs,es,permit,tdo,req,cfg);
 lf_carrier #(.POWER_CYCLES(12),.GUARD_CYCLES(12)) carrier(clk,permit,req,cfg,ack,ready,active,tx,addr,en,rs,es);
 reg [31:0] rd;
 task tick;begin #40;tck=1;#40;tck=0; end endtask
 task scan(input [31:0] v);integer i;begin
  cap=1;tick();cap=0;sh=1;
  for(i=0;i<32;i=i+1)begin tdi=v[i];rd[i]=tdo;tick();end
  sh=0;upd=1;tick();upd=0;tick();
  if(rd[31:16]!==16'h4c52)$fatal(1,"USER2 ID");
 end endtask
 initial begin
  #1000;scan(0);scan(32'h4c46003b);#2000;scan(0);scan(0);
  if(rd[10:8]!=7 || rd[7]!=rd[6] || !active || !en || addr!=3)$fatal(1,"375 kHz enable %h",rd);
  scan(32'h4c46003c);#2500;scan(0);scan(0);
  if(!active || en || cfg[2:0]!=4)$fatal(1,"500 kHz enable");
  scan(32'h4c460000);#1000;scan(0);scan(0);
  if(active || en || rd[8])$fatal(1,"STOP");
  $display("PASS LF USER2 mailbox");$finish;
 end
endmodule
