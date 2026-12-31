# The continuous receive path of PM3-Card-SI3 in the simulator that comes with
# Vivado:
#   vivado -mode batch -source fpga/si3/tools/si3_stream_sim.tcl -tclargs DEST [rtl | NETLIST_DIR CORNER]
# DEST is the build directory: Vivado starts there, and what the bench reads
# and writes is there, stream_cfg.txt (tools/si3_stream_run.py writes it),
# iq_cases.txt and iq_in_*.hex of the model (tools/si3_iq_model.py vectors),
# trace.txt and iq_rtl_*.txt of the bench. With a netlist, the output of
# tools/si3_build.tcl, the delays are the MAX column of its slow.sdf or the
# MIN column of its fast.sdf, at the corner slow or fast.
# The testbench is fpga/si3/sim/si3_stream_tb.sv. The lines it prints about the
# stream and the window of the host are echoed here; the run fails unless the
# bench says PASS and never FAIL. With the netlist the timing checks of the
# cell models are read as well: a violation anywhere but at the first stage of
# a synchronizer fails the run (the machinery of fpga/tools/selftest_gate.tcl).
# The RTL is fpga/si3/rtl, unless SI3_RTL names another directory: a copy
# changed on purpose, to see that the bench sees the change (si3_stream_run.py).
set base [file dirname [file normalize [info script]]]
set si3 [file normalize [file join $base ..]]
set dest [file normalize [lindex $argv 0]]
set netlist [expr {[llength $argv] > 1 ? [lindex $argv 1] : "rtl"}]
set corner [expr {[llength $argv] > 2 ? [lindex $argv 2] : "slow"}]
if {$corner ni {slow fast}} {error "a corner slow|fast, not $corner"}
if {$netlist ne "rtl" && (![file exists [file join $netlist post.v]] || ![file exists [file join $netlist $corner.sdf]])} {
    error "no post.v and $corner.sdf in $netlist, run tools/si3_build.tcl first"
}
if {![file exists [file join $dest stream_cfg.txt]]} {
    error "no stream_cfg.txt in $dest: tools/si3_stream_run.py writes it"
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

if {$netlist eq "rtl"} {
    set rtl [expr {[info exists ::env(SI3_RTL)] ? $::env(SI3_RTL) : [file join $si3 rtl]}]
    set sources [list {*}[glob -directory $rtl *.sv] [file join $si3 sim si3_stream_tb.sv] \
                     [file join $::env(XILINX_VIVADO) data verilog src glbl.v]]
    # unisims_ver: the models of BUFG, BUFR, IBUF and MMCME2_BASE of the design
    run_tool xvlog.log [file join $bin xvlog.bat] -sv {*}$sources
    run_tool xelab.log [file join $bin xelab.bat] -L unisims_ver work.si3_stream_tb work.glbl -s si3_stream_sim -timescale 1ns/1ps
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
    foreach cell {BUFG BUFR CARRY4 FDCE FDPE FDRE FDSE IBUF LUT1 LUT2 LUT3 LUT4 LUT5 LUT6 MMCME2_ADV MUXF7 OBUF PULLDOWN RAMB18E1 RAMB36E1 SRL16E DSP48E1} {
        lappend models [file join $::env(XILINX_VIVADO) data verilog src unisims $cell.v]
    }
    run_tool xvlog_models.log [file join $bin xvlog.bat] -sv -d XIL_TIMING -work unisims_time {*}$models
    # The delays are annotated here, one column of the file. xelab.bat is reached
    # through cmd.exe, which cuts an argument at its "=": it travels in a command file.
    set switch [expr {$corner eq "slow" ? "-sdfmax" : "-sdfmin"}]
    set args [open [file join $dest xelab.args] w]
    puts $args "$switch /si3_stream_tb/dut=[file join $dest $corner.sdf]"
    close $args
    set sources [list [file join $::env(XILINX_VIVADO) data verilog src glbl.v] [file join $dest post.v] [file join $si3 sim si3_stream_tb.sv]]
    run_tool xvlog.log [file join $bin xvlog.bat] -sv -d GATE {*}$sources
    run_tool xelab.log [file join $bin xelab.bat] -L unisims_time -L unisims_ver work.si3_stream_tb work.glbl -s si3_stream_sim -timescale 1ns/1ps -f xelab.args
    set column [expr {$corner eq "slow" ? "MAX" : "MIN"}]
    set kind "the netlist, $corner corner with the $column column of its SDF"
}
# xsim ends with 0 on a $fatal too: what it printed is read below
run_tool xsim.log [file join $bin xsim.bat] si3_stream_sim -runall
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
            if {[string match "stream:*" $line]} {puts $line}
        }
        error "timing violations outside the first stages of the synchronizers: $elsewhere, see [file join $dest xsim.log]"
    }
    puts "timing checks of the cell models: $total violations, every one at the first stage of a synchronizer"
}
foreach line [split $text "\n"] {
    if {[string match "stream:*" $line] || [string match "MISO moves*" $line] || [string match "host window*" $line]
        || [string match "window monitor*" $line] || [string match "window margins*" $line]} {
        puts $line
    }
}
if {![string match "*stream: PASS,*" $text] || [string match "*stream: FAIL*" $text]} {
    foreach line [split $text "\n"] {
        if {[string match "*Fatal*" $line] || [string match "*Error*" $line]} {puts $line}
    }
    error "the simulation did not pass, see [file join $dest xsim.log]"
}
puts "si3 stream simulation, $kind: PASS, trace in [file join $dest trace.txt]"
cd $old
exit
