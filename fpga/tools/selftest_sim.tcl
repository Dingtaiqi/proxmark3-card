# Simulation of the digital self-test with the simulator that comes with Vivado,
# from the root of the repository:
#   vivado -mode batch -source fpga/tools/selftest_sim.tcl -tclargs BUILD_DIR STIMULUS TRACE [4m|8m] [GLITCH ...]
# The transactions of STIMULUS (pm3_spi_trace stimulate) run on adc27_top at
# the rate of the first board, 4 MHz, or at 8 MHz, the most the nRF SPIM
# does; fpga/sim/selftest_tb.sv writes TRACE for pm3_spi_trace check and
# watches the window the SPIM of the nRF52840 leaves MISO at every sampling
# edge.
# The GLITCH arguments are the directed cases of the window monitor of the
# testbench (tools/selftest_glitch.tcl), one simulation each in this session:
# fpga/sim/selftest_glitch.sv, a second top level, puts one pulse on MISO,
# and the log is judged by that file. A caught pulse ends its simulation
# without a trace; an outside one leaves TRACE_GLITCH for pm3_spi_trace
# check. Without GLITCH there is no pulse and the run has to pass.
set base [file dirname [file normalize [info script]]]
source [file join $base selftest_glitch.tcl]
set dest [file normalize [lindex $argv 0]]
set stimulus [file normalize [lindex $argv 1]]
set trace [file normalize [lindex $argv 2]]
set rate [expr {[llength $argv] > 3 ? [lindex $argv 3] : "4m"}]
if {$rate ni {4m 8m}} {
    error "rate 4m|8m, not $rate"
}
set glitches {}
if {[llength $argv] > 4} {
    set glitches [lrange $argv 4 end]
}
foreach glitch $glitches {
    if {![glitch_valid $glitch]} {
        error "glitch [glitch_usage], not $glitch"
    }
}
if {[llength $glitches] == 0} {
    set glitches {none}
}
set fpga [file normalize [file join $base ..]]
set bin [file join $::env(XILINX_VIVADO) bin]

file mkdir $dest
set old [pwd]
cd $dest
proc run_tool {log args} {
    # The output goes to a log in the build directory, the verdict is read there
    set handle [open $log w]
    set result [catch {exec -- {*}$args << "" 2>@ $handle} message]
    close $handle
    if {$result != 0} {
        error "[lindex $args 0] failed: $message, see $log"
    }
}

# The paths go through cmd.exe to reach xsim.bat, which cuts an argument at
# its "=": the testbench takes fixed names in the build directory instead.
file copy -force $stimulus [file join $dest stimulus.txt]
foreach glitch $glitches {
    # glbl: the model of the MMCM waits for the global set/reset of a configuration
    set sources [list {*}[glob -directory [file join $fpga rtl] *.sv] [file join $fpga sim selftest_tb.sv] \
                     [file join $::env(XILINX_VIVADO) data verilog src glbl.v]]
    set defines {}
    set tops [list work.selftest_tb]
    set snapshot selftest_sim
    if {$rate eq "4m"} {
        set defines [list -d RATE_4M]
    }
    if {$glitch ne "none"} {
        lappend sources [file join $fpga sim selftest_glitch.sv]
        lappend defines -d [glitch_define $glitch]
        lappend tops work.selftest_glitch
        set snapshot selftest_sim_$glitch
    }
    run_tool xvlog.log [file join $bin xvlog.bat] -sv {*}$defines {*}$sources
    # unisims_ver: the models of BUFG, MMCME2_BASE, ODDR and BSCANE2 of the top
    run_tool xelab.log [file join $bin xelab.bat] -L unisims_ver {*}$tops work.glbl -s $snapshot -timescale 1ns/1ps
    # xsim ends with 0 on a $fatal too: what it printed is read below
    run_tool xsim.log [file join $bin xsim.bat] $snapshot -runall
    # The log of the case by its name, over the common one of the session
    file copy -force [file join $dest xsim.log] [file join $dest xsim_$snapshot.log]
    set log [open [file join $dest xsim.log] r]
    set text [read $log]
    close $log
    foreach line [split $text "\n"] {
        if {[string match "MISO moves*" $line] || [string match "host window*" $line] || [string match "window monitor*" $line]
                || [string match "window margins*" $line] || [string match "glitch: MISO forced*" $line]} {puts $line}
    }
    if {$glitch eq "none"} {
        if {![string match "*selftest_tb: PASS*" $text]} {
            error "the simulation did not pass, see [file join $dest xsim.log]"
        }
        file copy -force [file join $dest trace.txt] $trace
        puts "selftest simulation, $rate: PASS, trace in $trace"
        continue
    }
    lassign [glitch_judge $glitch $text] verdict words
    if {$verdict eq "OUTSIDE"} {
        # The data is as without the pulse: the trace goes to the host check
        file copy -force [file join $dest trace.txt] "[file rootname $trace]_$glitch[file extension $trace]"
    }
    puts "selftest simulation, $rate, glitch $glitch: $verdict, $words"
}
cd $old
