# The design of PM3-Card-SI3 in the simulator that comes with Vivado:
#   vivado -mode batch -source fpga/si3/tools/si3_sim.tcl -tclargs DEST RATE [full|short] [nominal|slow|fast] [rtl | NETLIST_DIR CORNER]
# DEST is the build directory: Vivado starts there, the testbench writes
# trace.txt there, and it holds the logs.
#   RATE      4m, the rate of the first board, or 8m, the most the nRF SPIM does
#   full      every byte of a frame is read; short reads the ends of a frame and
#             the neighbourhoods of the boundaries of its chunks, for the netlist,
#             which runs slowly
#   nominal   the delays of the board of the bench, or slow or fast, the two
#             cases of its stimulus.json
#   rtl       the sources; or NETLIST_DIR, the output of tools/si3_build.tcl,
#             with its delays from the MAX column of its slow.sdf or the MIN
#             column of its fast.sdf at CORNER slow or fast
# The testbench is fpga/si3/sim/si3_tb.sv. The lines it prints about the frames,
# the clock of the converter and the window of the host are echoed here; the run
# fails unless the testbench says PASS. With the netlist the timing checks of the
# cell models are read as well: a violation anywhere but at the first stage of a
# synchronizer fails the run (the machinery of fpga/tools/selftest_gate.tcl).
set base [file dirname [file normalize [info script]]]
set si3 [file normalize [file join $base ..]]
set dest [file normalize [lindex $argv 0]]
set rate [lindex $argv 1]
set amount [expr {[llength $argv] > 2 ? [lindex $argv 2] : "full"}]
set delays [expr {[llength $argv] > 3 ? [lindex $argv 3] : "nominal"}]
set netlist [expr {[llength $argv] > 4 ? [lindex $argv 4] : "rtl"}]
set corner [expr {[llength $argv] > 5 ? [lindex $argv 5] : "slow"}]
if {$rate ni {4m 8m} || $amount ni {full short} || $delays ni {nominal slow fast} || $corner ni {slow fast}} {
    error "rate 4m|8m, full|short, nominal|slow|fast and a corner slow|fast, not $rate $amount $delays $corner"
}
if {$netlist ne "rtl" && (![file exists [file join $netlist post.v]] || ![file exists [file join $netlist $corner.sdf]])} {
    error "no post.v and $corner.sdf in $netlist, run tools/si3_build.tcl first"
}
file mkdir $dest
set old [pwd]
cd $dest
set bin [file join $::env(XILINX_VIVADO) bin]

proc run_tool {log args} {
    # The output goes to a log in the build directory, the verdict is read there
    set handle [open $log w]
    set result [catch {exec -- {*}$args << "" 2>@ $handle} message]
    close $handle
    if {$result != 0} {
        error "[lindex $args 0] failed: $message, see $log"
    }
}

set defines {}
if {$rate eq "4m"} {
    lappend defines -d RATE_4M
}
if {$amount eq "short"} {
    lappend defines -d SHORT
}
if {$delays eq "slow"} {
    lappend defines -d CORNER_SLOW
}
if {$delays eq "fast"} {
    lappend defines -d CORNER_FAST
}

if {$netlist eq "rtl"} {
    set sources [list {*}[glob -directory [file join $si3 rtl] *.sv] [file join $si3 sim si3_tb.sv] \
                     [file join $::env(XILINX_VIVADO) data verilog src glbl.v]]
    # unisims_ver: the models of BUFG, BUFR, IBUF and MMCME2_BASE of the design
    run_tool xvlog.log [file join $bin xvlog.bat] -sv {*}$defines {*}$sources
    run_tool xelab.log [file join $bin xelab.bat] -L unisims_ver work.si3_tb work.glbl -s si3_sim -timescale 1ns/1ps
    set kind "the RTL"
} else {
    source [file join $base netlist_names.tcl]
    # The copies of the netlist and of the SDF in the build directory, with the
    # names XSim 2025.2 can annotate
    netlist_names $netlist $dest $corner

    # The first stages of the synchronizers, the destinations of the CDC report
    # of si3_build.tcl: 1-bit ones by their index, multi-bit ones over their range
    set first {}
    if {[file exists [file join $netlist cdc.rpt]]} {
        set report [open [file join $netlist cdc.rpt] r]
        foreach line [split [read $report] "\n"] {
            if {[regexp {synchronized with ASYNC_REG property\s+\d+\s+\S+\s+.*?\s+(\S+)/D\s*$} $line -> destination]} {
                lappend first $destination
            }
        }
        close $report
    }
    # glbl first: the global set/reset of a configuration starts every register
    # at its INIT. The netlist hands its cells the parameters of the timing
    # models, so the models are compiled from the UNISIM sources into
    # unisims_time, XIL_TIMING included, the MMCM among them.
    set models {}
    foreach cell {BUFG BUFR CARRY4 FDCE FDPE FDRE FDSE IBUF LUT1 LUT2 LUT3 LUT4 LUT5 LUT6 MMCME2_ADV MUXF7 OBUF PULLDOWN RAMB18E1 RAMB36E1 SRL16E} {
        lappend models [file join $::env(XILINX_VIVADO) data verilog src unisims $cell.v]
    }
    run_tool xvlog_models.log [file join $bin xvlog.bat] -sv -d XIL_TIMING -work unisims_time {*}$models
    # The delays are annotated here, one column of the file. xelab.bat is reached
    # through cmd.exe, which cuts an argument at its "=": it travels in a command file.
    set switch [expr {$corner eq "slow" ? "-sdfmax" : "-sdfmin"}]
    set args [open [file join $dest xelab.args] w]
    puts $args "$switch /si3_tb/dut=[file join $dest $corner.sdf]"
    close $args
    set sources [list [file join $::env(XILINX_VIVADO) data verilog src glbl.v] [file join $dest post.v] [file join $si3 sim si3_tb.sv]]
    run_tool xvlog.log [file join $bin xvlog.bat] -sv -d GATE {*}$defines {*}$sources
    run_tool xelab.log [file join $bin xelab.bat] -L unisims_time -L unisims_ver work.si3_tb work.glbl -s si3_sim -timescale 1ns/1ps -f xelab.args
    set column [expr {$corner eq "slow" ? "MAX" : "MIN"}]
    set kind "the netlist, $corner corner with the $column column of its SDF"
}
# xsim ends with 0 on a $fatal too: what it printed is read below
run_tool xsim.log [file join $bin xsim.bat] si3_sim -runall
set log [open [file join $dest xsim.log] r]
set text [read $log]
close $log

if {$netlist ne "rtl"} {
    # The timing checks of the cell models: a violation anywhere but at the
    # first stage of a synchronizer fails the run
    unset -nocomplain violations
    array set violations {}
    set total 0
    foreach line [split $text "\n"] {
        if {[regexp {Timing violation in scope (\S+) } $line -> scope]} {
            set total [expr {$total + 1}]
            set violations($scope) [expr {[info exists violations($scope)] ? $violations($scope) + 1 : 1}]
        }
    }
    set elsewhere {}
    foreach scope [lsort [array names violations]] {
        if {![first_stage $scope $first]} {
            lappend elsewhere $scope
        }
    }
    if {[llength $elsewhere] > 0} {
        foreach line [split $text "\n"] {
            if {[string match "frame *" $line] || [string match "si3_tb*" $line]} {puts $line}
        }
        error "timing violations outside the first stages of the synchronizers: $elsewhere, see [file join $dest xsim.log]"
    }
    puts "timing checks of the cell models: $total violations, every one at the first stage of a synchronizer"
}
foreach line [split $text "\n"] {
    if {[string match "frame *" $line] || [string match "the first frame*" $line] || [string match "ADC clock*" $line]
            || [string match "capture:*" $line] || [string match "MISO moves*" $line] || [string match "host window*" $line]
            || [string match "window monitor*" $line] || [string match "window margins*" $line] || [string match "readout:*" $line]} {
        puts $line
    }
}
if {![string match "*si3_tb: PASS*" $text]} {
    foreach line [split $text "\n"] {
        if {[string match "*Fatal*" $line] || [string match "*Error*" $line]} {puts $line}
    }
    error "the simulation did not pass, see [file join $dest xsim.log]"
}
puts "si3 simulation, $kind, the $delays delays of the board, $rate, $amount: PASS, trace in [file join $dest trace.txt]"
cd $old
exit
