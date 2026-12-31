"""Isolate the pre-existing synthetic SPI self-test window monitor. No FPGA top, ADC, analog control, or RF logic is instantiated."""
from pathlib import Path
import hashlib,json,shutil
o=Path(__file__).resolve().parents[1];repo=o.parents[2]/'proxmark3-card'
tb=repo/'fpga/sim/selftest_tb.sv';rtl=repo/'fpga/rtl/selftest_port.sv'
t=tb.read_text(encoding='utf-8-sig')
t='''\x60timescale 1ns/1ps
// Simulation-only standalone fixture. Does not verify the board top or any analog state.
'''+t[t.index('module selftest_tb;'):]
t=t[:t.index('    reg CLK27=')]+'''    reg CLK27=0,fast=0,run=0;
    wire SPI_MISO;
    reg SPI_SCK=0,SPI_MOSI=0,SPI_CS_N=1;
    always #(FAST_NS/2) fast=~fast;
    initial begin repeat (32) @(negedge fast); run=1; end
    selftest_port dut(.fast(fast),.running(run),.sck(SPI_SCK),.mosi(SPI_MOSI),.cs_n(SPI_CS_N),.miso(SPI_MISO));
'''+t[t.index('    always #18.436578'):]
t=t[:t.index('    // The CFG board:')]+t[t.index('    // In the build directory:'):]
t=t.replace('dut.startup[2]','run').replace('dut.fast','fast').replace('dut.selftest.','dut.').replace('#1step','#0.001')
t=t.replace("""void'($fscanf(debug_file,"%d",debug_no));""",'''if ($fscanf(debug_file,"%d",debug_no)!=1) $fatal(1,"bad debug number");''')
t=t.replace('selftest_tb: PASS','isolated synthetic selftest_port: PASS')
assert all(s not in t for s in ('adc27_top','lf_carrier','ADC_CLOCK','TX_HF','AFE_PERMIT','dut.startup'))
data=o/'input'
(data/'unit_monitor.sv').write_text(t,encoding='utf8',newline='\n')
shutil.copyfile(rtl,data/rtl.name)
# Public register identity and deterministic RAM BIST only. No external stream.
cmds=[]
for n in range(8):cmds.append(bytes(7))
cmds.append(bytes([2]))
for n in range(8):cmds.append(bytes(7))
cmds.append(bytes([1,0,0,0,16])+bytes(17))
cmds.append(bytes([1,0,0,0,16])+bytes(17))
(data/'unit_stimulus.txt').write_text(''.join(x.hex(' ')+'\n' for x in cmds),newline='\n')
hashes={f.name:hashlib.sha256(f.read_bytes()).hexdigest()for f in [tb,rtl,data/'unit_monitor.sv',data/'unit_stimulus.txt']}
(o/'logs/reference_rtl.json').write_text(json.dumps(hashes,indent=2))
