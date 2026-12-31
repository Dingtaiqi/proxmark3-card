# The design of PM3-Card-SI3 placed and routed, with its reports, the netlist
# for the simulator and a bitstream. From anywhere:
#   vivado -mode batch -source fpga/si3/tools/si3_build.tcl -tclargs DEST [GUARD]
# DEST receives the reports, design.dcp, post.v with its two SDF files, and
# si3_stream.bit, the design with the continuous receive path (si3_frame.bit
# was the frame port alone). GUARD is the guard of the board budget in percent
# the eight lines are constrained with, 13 by default (tools/si3_budget.tcl);
# it is also written into DEST as text. The design ends with an error when a
# setup or a hold slack is negative at that guard.
set base [file dirname [file normalize [info script]]]
set dest [file normalize [lindex $argv 0]]
set guard [expr {[llength $argv] > 1 ? [lindex $argv 1] : 13}]
file mkdir $dest
set_param general.maxThreads 2
create_project -in_memory -part xc7s15ftgb196-1
read_verilog -sv [glob [file join $base .. rtl *.sv]]
source [file join $base si3_budget.tcl]
si3_budget_xdc $guard [file join $dest budget.xdc]
read_xdc [file join $base .. si3.xdc]
read_xdc [file join $dest budget.xdc]
set f [open [file join $dest budget.txt] w]
puts $f "board budget of the bench, reports/硬件改版/PM3-Card-SI3-R9-采样验证/R9A-STA-13/board-budget.json, guard $guard percent, rounded outwards to a picosecond"
foreach line [si3_budget_text $guard] {puts $f $line}
close $f
synth_design -top si3_top -part xc7s15ftgb196-1 -flatten_hierarchy rebuilt

# The clock of the port: the output of the MMCM
set fast [get_clocks -of_objects [get_pins mm/CLKOUT0]]
if {[llength $fast]!=1} {error "no clock of the port"}
# The request of the port into the 80 MHz domain, the permission of the control
# into the returned clock, the completion of a frame and the three lines of the
# SPI into the port: every one through its own two or three registers, the
# first of which is timed as a false path. si3.xdc sets four pairs of the
# clocks as false paths; the pair of the returned clock and the clock of the
# port it leaves to this script, a crossing at a time, because a false path of
# the clocks would be over the bound of the Gray buses below. The continuous
# path adds the request of its clock (the stream is on and going) into the 80
# MHz domain, the request of a frame into the returned clock, the six lines of
# the port into the producer, its completion into the port and its beat and
# its overrun there
foreach prefix {frame_port/sck_sync frame_port/mosi_sync frame_port/cs_sync capture/want_sync capture/enable_sync capture/complete_sync capture/ready_sync
                capture/clock_sync capture/frame_sync
                producer/on_sync producer/go_sync producer/epoch_sync producer/mode_iq_sync producer/mode_inc_sync producer/mode_max_sync
                stream_port/beat_meta stream_port/overrun_meta} {
    set first [get_pins -quiet -hier -filter "NAME =~ ${prefix}_reg?0?/D || NAME =~ ${prefix}_reg/D"]
    if {[llength $first]!=1} {error "missing synchronizer $prefix $first"}
    set_false_path -to $first
}
# The four counts of the producer on their way to the port, and the blocks the
# port freed on theirs to the producer: Gray code, one bit changing at a time,
# each bit through two registers of its own. The second registers hold one
# count or the one before it, never a mix, only if the bits of a bus arrive
# within a clock of the port: every one of these paths is bounded to less than
# its period, 4.609 ns. They are timed, not false: the place of the registers
# is what makes the bound, and gray-*.rpt says whether the router kept it
array set gray {written {producer/written_gray_reg* stream_port/written_meta_reg*}
                dropped {producer/dropped_gray_reg* stream_port/dropped_meta_reg*}
                stops   {producer/stops_gray_reg* stream_port/stops_meta_reg*}
                session {producer/session_gray_reg* stream_port/session_meta_reg*}
                freed   {stream_port/freed_gray_reg* producer/freed_meta_reg*}}
foreach name [lsort [array names gray]] {
    lassign $gray($name) from to
    set sources [get_cells -quiet -hier -filter "NAME =~ $from"]
    set targets [get_cells -quiet -hier -filter "NAME =~ $to"]
    if {[llength $sources]==0 || [llength $sources]!=[llength $targets]} {error "the Gray bus $name: [llength $sources] give, [llength $targets] take"}
    set_max_delay -datapath_only 4.0 -from $sources -to $targets
}
# Between those two clocks nothing is timed but the buses: a crossing added
# without its false path or its bound would be timed against a period the two
# clocks have no common multiple of in a thousand cycles
set returned [get_clocks returned]
set bus_bits 0
foreach name [array names gray] {
    lassign $gray($name) from to
    set bus_bits [expr {$bus_bits + [llength [get_cells -quiet -hier -filter "NAME =~ $from"]]}]
}
set timed [llength [get_timing_paths -quiet -from $returned -to $fast -delay_type max -max_paths 1000]]
set timed_back [llength [get_timing_paths -quiet -from $fast -to $returned -delay_type max -max_paths 1000]]
if {$timed + $timed_back != $bus_bits} {
    error "between the returned clock and the clock of the port $timed paths one way and $timed_back the other are timed, the Gray buses are $bus_bits: a crossing is neither a false path nor bounded"
}
# MISO leaves from an IOB register of the fast clock. The path is bounded; its
# place inside the SCK period is a matter of the design, watched by the bench.
set_max_delay 20 -from $fast -to [get_ports SPI_MISO]
set_clock_uncertainty -hold 0.20 $fast

# The eight lines of the converter as the bench signed them off at 13 percent:
# the checkpoint reports/硬件改版/PM3-Card-SI3-R8-时钟工作区/guard14-perlane/40MSps
# (board-budget.json names it its baseline), judged at 13 percent in
# PM3-Card-SI3-R9-采样验证/R9A-STA-13. The capture registers sit where it has
# them, each lane on its flip-flop, and the route of every line is its route,
# taken from the checkpoint. The window the board budget leaves is two
# nanoseconds wide at the pins, and the clock of the capture reaches the
# registers 0.4 ns behind a line at the fast corner and 1.6 ns behind at the
# slow one: whether a line is met depends on its route falling in a band a
# quarter of a nanosecond wide, at both corners. Left to itself the router
# misses it: two runs without these seats and routes came out 0.18 to 0.34 ns
# short at the slow corner on two to four lanes.
array set capture_seat {
    0 {SLICE_X36Y27 SLICEL.AFF} 1 {SLICE_X36Y27 SLICEL.BFF}
    2 {SLICE_X36Y31 SLICEL.AFF} 3 {SLICE_X36Y32 SLICEL.AFF}
    4 {SLICE_X39Y21 SLICEL.AFF} 5 {SLICE_X39Y21 SLICEL.BFF}
    6 {SLICE_X39Y17 SLICEL.AFF} 7 {SLICE_X39Y13 SLICEL.AFF}
}
array set capture_pad {0 IOB_X1Y27 1 IOB_X1Y28 2 IOB_X1Y31 3 IOB_X1Y32 4 IOB_X1Y21 5 IOB_X1Y19 6 IOB_X1Y17 7 IOB_X1Y13}
array set capture_route {
    0 {IOB_IBUF1 RIOI_I1 RIOI_IDELAY1_IDATAIN RIOI_IDELAY1_DATAOUT RIOI_ILOGIC1_DDLY IOI_ILOGIC1_O IOI_LOGIC_OUTS18_0 INT_INTERFACE_LOGIC_OUTS18 NR1BEG0 LV0 EE4BEG0 SR1BEG_S0 BYP_ALT1 BYP_L1 CLBLL_LL_AX}
    1 {IOB_IBUF0 RIOI_I0 RIOI_IDELAY0_IDATAIN RIOI_IDELAY0_DATAOUT RIOI_ILOGIC0_DDLY IOI_ILOGIC0_O IOI_LOGIC_OUTS18_1 INT_INTERFACE_LOGIC_OUTS18 SS6BEG0 NW6BEG1 NW2BEG1 BYP_ALT4 BYP_L4 CLBLL_LL_BX}
    2 {IOB_IBUF1 RIOI_I1 RIOI_IDELAY1_IDATAIN RIOI_IDELAY1_DATAOUT RIOI_ILOGIC1_DDLY IOI_ILOGIC1_O IOI_LOGIC_OUTS18_0 INT_INTERFACE_LOGIC_OUTS18 NE6BEG0 WW2BEG3 SS2BEG3 SL1BEG3 SR1BEG_S0 BYP_ALT1 BYP_L1 CLBLL_LL_AX}
    3 {IOB_IBUF0 RIOI_I0 RIOI_IDELAY0_IDATAIN RIOI_IDELAY0_DATAOUT RIOI_ILOGIC0_DDLY IOI_ILOGIC0_O IOI_LOGIC_OUTS18_1 INT_INTERFACE_LOGIC_OUTS18 NR1BEG0 LV0 <1>EE4BEG0 SR1BEG_S0 BYP_ALT1 BYP_L1 CLBLL_LL_AX}
    4 {IOB_IBUF1 RIOI_I1 RIOI_IDELAY1_IDATAIN RIOI_IDELAY1_DATAOUT RIOI_ILOGIC1_DDLY IOI_ILOGIC1_O IOI_LOGIC_OUTS18_0 INT_INTERFACE_LOGIC_OUTS18 SW6BEG0 NL1BEG0 NR1BEG0 NN2BEG0 BYP_ALT0 BYP0 CLBLM_L_AX}
    5 {IOB_IBUF1 RIOI_I1 RIOI_IDELAY1_IDATAIN RIOI_IDELAY1_DATAOUT RIOI_ILOGIC1_DDLY IOI_ILOGIC1_O IOI_LOGIC_OUTS18_0 INT_INTERFACE_LOGIC_OUTS18 NR1BEG0 NN2BEG0 WW2BEG3 FAN_ALT3 FAN_BOUNCE3 BYP_ALT5 BYP5 CLBLM_L_BX}
    6 {IOB_IBUF1 RIOI_I1 RIOI_IDELAY1_IDATAIN RIOI_IDELAY1_DATAOUT RIOI_ILOGIC1_DDLY IOI_ILOGIC1_O IOI_LOGIC_OUTS18_0 INT_INTERFACE_LOGIC_OUTS18 WW2BEG0 FAN_ALT2 FAN_BOUNCE2 BYP_ALT0 BYP0 CLBLM_L_AX}
    7 {IOB_IBUF1 RIOI_I1 RIOI_IDELAY1_IDATAIN RIOI_IDELAY1_DATAOUT RIOI_ILOGIC1_DDLY IOI_ILOGIC1_O IOI_LOGIC_OUTS18_0 INT_INTERFACE_LOGIC_OUTS18 NE2BEG0 WR1BEG1 SW2BEG0 BYP_ALT0 BYP0 CLBLM_L_AX}
}
# The line of a lane crosses the boundary of the capture block: its segments
# together are the net, the buffer of the pad sits on the first of them
proc capture_line {lane} {
    set cell [get_cells -quiet "capture/sampled_reg\[$lane\]"]
    if {[llength $cell]!=1} {error "no capture register for lane $lane: $cell"}
    return [get_nets -segments -of [get_pins -of $cell -filter {REF_PIN_NAME == D}]]
}
foreach lane [lsort -integer [array names capture_seat]] {
    set cell [get_cells -quiet "capture/sampled_reg\[$lane\]"]
    lassign $capture_seat($lane) slice flop
    set_property LOC $slice $cell
    set_property BEL $flop $cell
}
# The flow of the bench: a plain place and route
opt_design
place_design
route_design
# The routes of the eight lines are put on by hand after the router ran and
# fixed: set before it they are only a hint it does not take. Whatever they
# take from other nets is routed again around them, then the eight are checked
# node by node and written down as the design has them.
foreach lane [lsort -integer [array names capture_seat]] {
    set nets [capture_line $lane]
    set pad [get_cells -of $nets -filter {REF_NAME == IBUF}]
    if {[llength $nets] < 1 || [llength $pad]!=1 || [get_property LOC $pad] ne $capture_pad($lane)} {
        error "lane $lane does not run from $capture_pad($lane) to its register: $pad $nets"
    }
    set_property ROUTE $capture_route($lane) [lindex $nets 0]
    set_property IS_ROUTE_FIXED 1 [lindex $nets 0]
}
route_design
# The continuous receive path runs in the clock of the port, 216.96 MHz, and
# has paths of two or three lookup tables behind registers that sit the length
# of the port apart. After the router, with the eight lines fixed where they
# were put, the optimiser of the physics of the design has its pass: it moves
# logic nearer its register and replicates what many look at
phys_opt_design
# The property reads back as a braced string: its nodes are its words, the
# braces are not
proc route_nodes {route} {
    set bare [string map [list "{" "" "}" ""] $route]
    return [regexp -all -inline {\S+} $bare]
}
set f [open [file join $dest capture_routes.txt] w]
foreach lane [lsort -integer [array names capture_seat]] {
    set nets [capture_line $lane]
    set route [get_property ROUTE [lindex $nets 0]]
    if {[route_nodes $route] ne [route_nodes $capture_route($lane)]} {
        error "the route of ADC_D[$lane] is not the one of the bench: $route"
    }
    puts $f "ADC_D[$lane] $capture_seat($lane): $route"
}
close $f

report_timing_summary -report_unconstrained -file $dest/summary.rpt
report_timing -from [get_ports {ADC_D[*]}] -delay_type max -max_paths 8 -nworst 1 -path_type full_clock_expanded -file $dest/setup.rpt
report_timing -from [get_ports {ADC_D[*]}] -delay_type min -max_paths 8 -nworst 1 -path_type full_clock_expanded -file $dest/hold.rpt
report_timing -rise_to [get_ports ADC_CLOCK] -delay_type min_max -max_paths 4 -path_type full_clock_expanded -file $dest/forward-rise.rpt
report_timing -fall_to [get_ports ADC_CLOCK] -delay_type min_max -max_paths 4 -path_type full_clock_expanded -file $dest/forward-fall.rpt
report_timing -to [get_ports SPI_MISO] -delay_type min_max -max_paths 4 -path_type full_clock_expanded -file $dest/miso.rpt
# The paths of the Gray buses, one bus a section, each its slowest path: the
# bound is the 4.0 ns of the constraint, and it is a fault of this script, not
# of the design, if the clock groups made them false paths instead
set gray_worst ""
foreach name [lsort [array names gray]] {
    lassign $gray($name) from to
    set probe [get_timing_paths -quiet -from [get_cells -hier -filter "NAME =~ $from"] -to [get_cells -hier -filter "NAME =~ $to"] -delay_type max -max_paths 1]
    set slack [expr {[llength $probe]==1 ? [get_property SLACK $probe] : "none"}]
    # A path not timed says inf: a clock group or a false path is over the bound
    if {![string is double -strict $slack]} {error "the paths of the Gray bus $name are not timed against the bound ($slack): it is not in force"}
    lappend gray_worst "$name $slack"
    report_timing -from [get_cells -hier -filter "NAME =~ $from"] -to [get_cells -hier -filter "NAME =~ $to"] -delay_type min_max -max_paths 2 -file $dest/gray-$name.rpt
}
report_timing -delay_type min -max_paths 8 -file $dest/global-hold.rpt
report_timing -delay_type max -max_paths 8 -file $dest/global-setup.rpt
report_cdc -details -file $dest/cdc.rpt
report_clock_interaction -file $dest/clock-interaction.rpt
report_exceptions -coverage -file $dest/exceptions.rpt
report_pulse_width -file $dest/pulse.rpt
report_clocks -file $dest/clocks.rpt
report_drc -file $dest/drc.rpt
report_route_status -file $dest/route.rpt
report_utilization -file $dest/util.rpt
report_power -file $dest/power.rpt

# The numbers of the run, one a line
set setup [get_property SLACK [get_timing_paths -delay_type max -max_paths 1]]
set hold [get_property SLACK [get_timing_paths -delay_type min -max_paths 1]]
set lines_setup [get_property SLACK [get_timing_paths -delay_type max -from [get_ports {ADC_D[*]}] -max_paths 1]]
set lines_hold [get_property SLACK [get_timing_paths -delay_type min -from [get_ports {ADC_D[*]}] -max_paths 1]]
set port_flops [get_cells -hier -filter {(NAME =~ frame_port/* || NAME =~ stream_port/*) && REF_NAME =~ FD*}]
if {[llength $port_flops] < 100} {error "the registers of the port are not found: [llength $port_flops]"}
set port_setup [get_property SLACK [get_timing_paths -delay_type max -to $port_flops -max_paths 1]]
set port_hold [get_property SLACK [get_timing_paths -delay_type min -to $port_flops -max_paths 1]]
set f [open [file join $dest verdict.txt] w]
puts $f "tool Vivado [version]"
puts $f "part [get_property PART [current_design]]"
puts $f "guard_percent $guard"
puts $f "returned_period_ns [get_property PERIOD [get_clocks returned]]"
puts $f "reference80_period_ns [get_property PERIOD [get_clocks reference80]]"
puts $f "port_period_ns [get_property PERIOD $fast]"
puts $f "setup_wns_ns $setup"
puts $f "hold_whs_ns $hold"
puts $f "lines_setup_slack_ns $lines_setup"
puts $f "lines_hold_slack_ns $lines_hold"
puts $f "port_flops [llength $port_flops]"
puts $f "port_setup_worst_ns $port_setup"
puts $f "port_hold_worst_ns $port_hold"
puts $f "gray_bus_slack_ns $gray_worst"
close $f
# The severities of the CDC report, counted from its rows of detail
set f [open $dest/cdc.rpt r]
set text [read $f]
close $f
set f [open [file join $dest verdict.txt] a]
foreach severity {Critical Warning Info} {
    puts $f "cdc_[string tolower $severity]_rows [regexp -all -line "^CDC-\[0-9\]+ +$severity" $text]"
}
close $f
write_checkpoint -force $dest/design.dcp
write_verilog -force -mode timesim -sdf_anno false $dest/post.v
foreach c {slow fast} {write_sdf -force -process_corner $c $dest/$c.sdf}
set_property BITSTREAM.GENERAL.COMPRESS TRUE [current_design]
write_bitstream -force $dest/si3_stream.bit
if {$setup < 0 || $hold < 0} {error "Timing budget failed at $guard percent: setup $setup, hold $hold"}
exit
