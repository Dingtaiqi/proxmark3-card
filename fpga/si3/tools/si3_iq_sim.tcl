# The mixer and decimator of PM3-Card-SI3 by itself in the simulator that comes
# with Vivado:
#   vivado -mode batch -source fpga/si3/tools/si3_iq_sim.tcl -tclargs DEST
# DEST is the build directory and holds what the model wrote first:
#   python -I -B fpga/si3/tools/si3_iq_model.py vectors DEST
# The testbench is fpga/si3/sim/si3_iq_tb.sv. What it prints about the cases is
# echoed here; the run fails unless it says PASS. The pairs it wrote are
# compared with the model afterwards, by a line that does not belong to Vivado:
#   python -I -B fpga/si3/tools/si3_iq_model.py check DEST
set base [file dirname [file normalize [info script]]]
set si3 [file normalize [file join $base ..]]
set dest [file normalize [lindex $argv 0]]
if {![file exists [file join $dest iq_cases.txt]]} {
    error "no vectors in $dest: python -I -B tools/si3_iq_model.py vectors $dest writes them"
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

# The RTL is fpga/si3/rtl, unless SI3_RTL names another directory: a copy
# changed on purpose, for tools/si3_stream_run.py mutants
set rtl [expr {[info exists ::env(SI3_RTL)] ? $::env(SI3_RTL) : [file join $si3 rtl]}]
set sources [list [file join $rtl si3_iq_dsp.sv] [file join $rtl si3_iq_table.sv] [file join $si3 sim si3_iq_tb.sv]]
run_tool xvlog.log [file join $bin xvlog.bat] -sv {*}$sources
run_tool xelab.log [file join $bin xelab.bat] work.si3_iq_tb -s si3_iq_sim -timescale 1ns/1ps
# xsim ends with 0 on a $fatal too: what it printed is read below
run_tool xsim.log [file join $bin xsim.bat] si3_iq_sim -runall
set log [open [file join $dest xsim.log] r]
set text [read $log]
close $log
foreach line [split $text "\n"] {
    if {[string match "case *" $line] || [string match "si3_iq_tb*" $line]} {puts $line}
}
if {![string match "*si3_iq_tb: PASS*" $text]} {
    foreach line [split $text "\n"] {
        if {[string match "*Fatal*" $line] || [string match "*Error*" $line]} {puts $line}
    }
    error "the simulation did not pass, see [file join $dest xsim.log]"
}
puts "si3 I/Q simulation: PASS, the pairs are in [file join $dest iq_rtl_*.txt] for the model to check"
cd $old
exit
