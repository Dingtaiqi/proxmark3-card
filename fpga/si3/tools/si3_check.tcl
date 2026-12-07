# Static timing of the placed and routed design of PM3-Card-SI3, at the guards
# of the board budget asked for:
#   vivado -mode batch -source fpga/si3/tools/si3_check.tcl -tclargs DESIGN.dcp DEST GUARD [GUARD ...]
# DESIGN.dcp is the checkpoint of tools/si3_build.tcl, DEST receives a folder
# a guard with the reports, and sta.txt: the numbers of every guard, a line each.
# For a guard the eight lines of the converter get the window of its lane in
# the board budget, widened by the guard (tools/si3_budget.tcl); everything
# else is as the build left it. 0 is the budget as it was measured, 13 the
# nominal sign-off of the bench, 10 and 20 the stress conditions beside it;
# the bench keeps the reports R9A-STA-10, -13, -14 and -20, and judged the
# same way. The script judges nothing beyond the slacks: a guard passes where
# the setup and the hold of the lines, and the WNS and the WHS of the design,
# are 0 or more and no internal endpoint is unconstrained.
set base [file dirname [file normalize [info script]]]
set design [file normalize [lindex $argv 0]]
set dest [file normalize [lindex $argv 1]]
set guards [lrange $argv 2 end]
if {[llength $guards] == 0} {
    error "name the checkpoint, a directory and at least one guard"
}
source [file join $base si3_budget.tcl]
open_checkpoint $design
file mkdir $dest
set f [open [file join $dest sta.txt] w]
puts $f "tool Vivado [version]"
puts $f "design $design"
foreach clock {crystal reference80 returned} {
    puts $f "clock $clock period [get_property PERIOD [get_clocks $clock]] ns, waveform [get_property WAVEFORM [get_clocks $clock]]"
}
set fast [get_clocks -of_objects [get_pins mm/CLKOUT0]]
puts $f "clock of the port [get_property NAME $fast] period [get_property PERIOD $fast] ns"
puts $f "uncertainty on the returned clock: setup 0.25 ns, hold 0.15 ns; on reference80 and the port: hold 0.20 ns"
puts $f "the eight lines are taken at the falling edge of the returned clock, at [expr {[get_property PERIOD [get_clocks returned]] / 2}] ns after its rising edge"

foreach guard $guards {
    si3_input_delays $guard
    set dir [file join $dest guard_$guard]
    file mkdir $dir
    report_timing -from [get_ports {ADC_D[*]}] -delay_type max -max_paths 8 -nworst 1 -path_type full_clock_expanded -file $dir/setup.rpt
    report_timing -from [get_ports {ADC_D[*]}] -delay_type min -max_paths 8 -nworst 1 -path_type full_clock_expanded -file $dir/hold.rpt
    report_timing -delay_type min -max_paths 8 -file $dir/global-hold.rpt
    report_timing -delay_type max -max_paths 8 -file $dir/global-setup.rpt
    report_timing -rise_to [get_ports ADC_CLOCK] -delay_type min_max -max_paths 4 -path_type full_clock_expanded -file $dir/forward-rise.rpt
    report_timing -fall_to [get_ports ADC_CLOCK] -delay_type min_max -max_paths 4 -path_type full_clock_expanded -file $dir/forward-fall.rpt
    report_timing_summary -report_unconstrained -file $dir/summary.rpt
    # The same checks with the names of the ports and pins they are about
    check_timing -verbose -file $dir/check_timing.txt
    report_clock_interaction -file $dir/clock-interaction.rpt
    set b [open [file join $dest budget.txt] a]
    puts $b "guard $guard percent"
    foreach line [si3_budget_text $guard] {puts $b $line}
    close $b

    # Every lane at both corners: the numbers a failure is read from
    foreach corner {slow fast} {
        set line "guard $guard, $corner corner:"
        foreach lane {0 1 2 3 4 5 6 7} {
            set s [get_timing_paths -corner $corner -delay_type max -from [get_ports "ADC_D\[$lane\]"] -max_paths 1]
            set h [get_timing_paths -corner $corner -delay_type min -from [get_ports "ADC_D\[$lane\]"] -max_paths 1]
            append line " ADC_D\[$lane\] setup [get_property SLACK $s], hold [get_property SLACK $h];"
        }
        puts $f $line
    }
    # The worst path of the lines at its end, and of the design
    set setup [get_timing_paths -delay_type max -from [get_ports {ADC_D[*]}] -max_paths 1]
    set hold [get_timing_paths -delay_type min -from [get_ports {ADC_D[*]}] -max_paths 1]
    set wns [get_property SLACK [get_timing_paths -delay_type max -max_paths 1]]
    set whs [get_property SLACK [get_timing_paths -delay_type min -max_paths 1]]
    set worst [lindex $setup 0]
    set worst_hold [lindex $hold 0]
    puts $f "guard $guard: the lines setup [get_property SLACK $worst] ns, [get_property STARTPOINT_PIN $worst] to [get_property ENDPOINT_PIN $worst], data path [get_property DATAPATH_DELAY $worst] ns; hold [get_property SLACK $worst_hold] ns, [get_property STARTPOINT_PIN $worst_hold] to [get_property ENDPOINT_PIN $worst_hold], data path [get_property DATAPATH_DELAY $worst_hold] ns; the design WNS $wns ns, WHS $whs ns"
    foreach corner {slow fast} {
        set p [get_timing_paths -corner $corner -delay_type max -max_paths 1]
        set q [get_timing_paths -corner $corner -delay_type min -max_paths 1]
        puts $f "guard $guard, $corner corner: the design WNS [get_property SLACK $p] ns, [get_property STARTPOINT_PIN $p] to [get_property ENDPOINT_PIN $p]; WHS [get_property SLACK $q] ns, [get_property STARTPOINT_PIN $q] to [get_property ENDPOINT_PIN $q]"
    }
    # What is not constrained, from the check_timing of the summary; its first
    # table is the list, its second the details of the same checks
    catch {array unset seen}
    array set seen {}
    set internal -1
    set summary [open $dir/summary.rpt r]
    foreach line [split [read $summary] "\n"] {
        if {[regexp {^(\d+)\. checking (\w+) \((\d+)\)} $line -> number check count]} {
            if {![info exists seen($number)]} {
                set seen($number) 1
                puts $f "guard $guard: check_timing $check $count"
                if {$check eq "unconstrained_internal_endpoints"} {set internal $count}
            }
        }
    }
    close $summary
    set passes [expr {$wns >= 0 && $whs >= 0 && [get_property SLACK $worst] >= 0 && [get_property SLACK $worst_hold] >= 0 && $internal == 0}]
    puts $f "guard $guard: [expr {$passes ? "the slacks are met" : "A SLACK IS NEGATIVE"}]"
}
close $f
set f [open [file join $dest sta.txt] r]
puts -nonewline [read $f]
close $f
exit
