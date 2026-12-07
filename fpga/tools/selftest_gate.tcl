# The netlist of build.tcl, placed and routed, in the simulator with its
# delays, from the root of the repository:
#   vivado -mode batch -source fpga/tools/selftest_gate.tcl -tclargs NETLIST_DIR WORK_DIR STIMULUS TRACE [slow|fast] [4m|8m] [GLITCH ...]
# NETLIST_DIR holds post.v, the slow.sdf / fast.sdf and the reports of
# build.tcl. The testbench is the one of the RTL simulation with GATE defined:
# it reads the pins and the start-up counter, the other names of the source
# are gone.
# The transactions of STIMULUS (pm3_spi_trace stimulate) run at 4 MHz, the
# rate of the first board, or at 8 MHz, the most the nRF SPIM does:
# fpga/sim/selftest_tb.sv writes TRACE for pm3_spi_trace check and watches the
# window the SPIM of the nRF52840 leaves MISO at every sampling edge.
# One column of the SDF file is annotated: MAX of the slow corner, the latest
# MISO, and MIN of the fast corner, the earliest.
# The timing checks of the cell models report their violations in xsim.log.
# At the first stage of a synchronizer that is what an asynchronous input
# does, they are added up by instance; anywhere else a violation fails the
# test.
# The GLITCH arguments are the directed cases of the window monitor of the
# testbench (tools/selftest_glitch.tcl), one simulation each in this session:
# fpga/sim/selftest_glitch.sv, a second top level, puts one pulse on MISO,
# and the log is judged by that file. A caught pulse ends its simulation
# without a trace; an outside one leaves TRACE_GLITCH for pm3_spi_trace
# check. Without GLITCH there is no pulse and the run has to pass.
set base [file dirname [file normalize [info script]]]
source [file join $base selftest_glitch.tcl]
set netlist [file normalize [lindex $argv 0]]
set dest [file normalize [lindex $argv 1]]
set stimulus [file normalize [lindex $argv 2]]
set trace [file normalize [lindex $argv 3]]
set corner [expr {[llength $argv] > 4 ? [lindex $argv 4] : "slow"}]
set rate [expr {[llength $argv] > 5 ? [lindex $argv 5] : "4m"}]
if {$corner ni {slow fast} || $rate ni {4m 8m}} {
    error "corner slow|fast and rate 4m|8m, not $corner $rate"
}
set glitches {}
if {[llength $argv] > 5} {
    set glitches [lrange $argv 6 end]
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

if {![file exists [file join $netlist post.v]] || ![file exists [file join $netlist $corner.sdf]]} {
    error "no post.v and $corner.sdf in $netlist, run build.tcl first"
}
file mkdir $dest
set old [pwd]
cd $dest
# Some of the cells the implementation adds carry a slash in their name, the
# two delay flops of an enable gating for one. XSim 2025.2 leaves the delays
# of the pins of such an instance out and still reports success, so in the
# simulation their outputs move a clock network too early: the first run of
# the netlist failed the timing checks below on the enable of the buffer for
# that reason. The copies of the netlist and of the SDF in the build
# directory give these instances a name without a slash, the same in both.
proc read_text {path} {
    # byte for byte: the line ends stay what they are
    set handle [open $path r]
    fconfigure $handle -translation binary -encoding iso8859-1
    set text [read $handle]
    close $handle
    return $text
}
proc write_text {path text} {
    set handle [open $path w]
    fconfigure $handle -translation binary -encoding iso8859-1
    puts -nonewline $handle $text
    close $handle
}
set sdf_text [read_text [file join $netlist $corner.sdf]]
set netlist_text [read_text [file join $netlist post.v]]
proc identifier {char} {
    return [expr {[string is alnum -strict $char] || $char eq "_" || $char eq "\\" || $char eq "\$"}]
}
# A text with every whole `from` replaced by `to`, and how many there were:
# a slash, a bracket or a blank ends a name in the SDF
proc replaced {text from to} {
    set count 0
    set result {}
    set start 0
    while {[set at [string first $from $text $start]] >= 0} {
        set end [expr {$at + [string length $from]}]
        if {![identifier [string index $text [expr {$at - 1}]]] && ![identifier [string index $text $end]]} {
            append result [string range $text $start [expr {$at - 1}]]$to
            set start $end
            incr count
        } else {
            # part of a longer name: it stays
            append result [string range $text $start $at]
            set start [expr {$at + 1}]
        }
    }
    return [list $count $result[string range $text $start end]]
}
# A text with every escaped identifier `\name` that a blank ends and the port
# list of an instance follows, replaced by `to`, as the netlist has one, and
# how many there were. A net of the same spelling is left alone.
proc unescaped {text name to} {
    set count 0
    set result {}
    set start 0
    set head "\\$name"
    while {[set at [string first $head $text $start]] >= 0} {
        set end [expr {$at + [string length $head]}]
        set after [string index $text $end]
        if {$after eq "" || [string is space $after]} {
            for {set look $end} {[string is space [set next [string index $text $look]]]} {incr look} {}
            if {$next ne "("} {
                # not an instance: it stays
                append result [string range $text $start $at]
                set start [expr {$at + 1}]
                continue
            }
            append result [string range $text $start [expr {$at - 1}]]$to
            set start $end
            incr count
        } else {
            # the name of a net that starts the same way: it stays
            append result [string range $text $start $at]
            set start [expr {$at + 1}]
        }
    }
    return [list $count $result[string range $text $start end]]
}
set marked [string map {\\/ \x01} $sdf_text]
# An escaped slash divides nothing, so it is marked: every name of the SDF
# with a slash in it is the part of a token between the slashes of the
# hierarchy
set segments {}
foreach token [regexp -all -inline {[^()\s"]*\x01[^()\s"]*} $marked] {
    foreach segment [split $token /] {
        if {[string first \x01 $segment] >= 0 && $segment ni $segments} {
            lappend segments $segment
        }
    }
}
set original $netlist_text
set odd 0
foreach segment $segments {
    # the name as the netlist has it: the brackets escaped in the SDF only
    set plain [string map [list \x01 / {\[} {[} {\]} {]}] $segment]
    # a plain identifier: no slash and no bracket in it
    set new [string map [list / _ {[} _ {]} ""] $plain]
    # A name with more than the usual characters in it gets a plain one
    if {![regexp {^[A-Za-z_][A-Za-z0-9_$]*$} $new]} {
        set new cell_[incr odd]
    }
    # The new name is not to be one the netlist had from the start
    while {[lindex [replaced $original $new _] 0] > 0} {
        set new ${new}_r
    }
    lassign [replaced $marked $segment $new] count marked
    lassign [unescaped $netlist_text $plain $new] found netlist_text
    if {$count == 0 || $found == 0} {
        error "the SDF has the instance $plain $count times and the netlist $found: not one implementation"
    }
    puts "instance $plain is $new in the copies of the netlist and of the $corner.sdf"
}
if {[string first \x01 $marked] >= 0} {
    error "a name with a slash is left in the SDF" ;# every one of them was a segment above
}
write_text [file join $dest post.v] $netlist_text
write_text [file join $dest $corner.sdf] $marked

proc run_tool {log args} {
    # The output goes to a log in the build directory, the verdict is read there
    set handle [open $log w]
    set result [catch {exec -- {*}$args << "" 2>@ $handle} message]
    close $handle
    if {$result != 0} {
        error "[lindex $args 0] failed: $message, see $log"
    }
}

# The first stages of the synchronizers, the destinations of the CDC report
# of build.tcl: 1-bit ones by their index, multi-bit ones over their range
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
proc first_stage {scope first} {
    set name [regsub -all {\\} [regsub {^/selftest_tb/dut/} $scope ""] ""]
    foreach stage $first {
        if {$name eq $stage} {
            return 1
        }
        if {[regexp {^(.*)\[(\d+):(\d+)\]$} $stage -> base low high] && [regexp {^(.*)\[(\d+)\]$} $name -> nbase index]
                && $base eq $nbase && $index >= $low && $index <= $high} {
            return 1
        }
    }
    return 0
}

# glbl first: the global set/reset of a configuration starts every register at
# its INIT. The netlist carries a copy of it behind `ifndef GLBL.
# The netlist is written for timing simulation and hands its cells the
# parameters of the timing models (XON of a flip-flop), which the precompiled
# unisims_ver does not have, and its file has timing checks for them: the
# models of its cells are compiled from the UNISIM sources into unisims_time,
# XIL_TIMING included, the MMCM among them.
set models {}
foreach cell {BSCANE2 BUFG CARRY4 FDCE FDPE FDRE FDSE IBUF LUT1 LUT2 LUT3 LUT4 LUT5 LUT6 MMCME2_ADV MUXF7 OBUF ODDR PULLDOWN RAMB18E1 RAMB36E1 SRL16E} {
    lappend models [file join $::env(XILINX_VIVADO) data verilog src unisims $cell.v]
}
run_tool xvlog_models.log [file join $bin xvlog.bat] -sv -d XIL_TIMING -work unisims_time {*}$models
# unisims_time before unisims_ver, which stays for what the list misses.
# The delays are annotated here, one column of the file. xelab.bat is reached
# through cmd.exe, which cuts an argument at its "=": the annotation travels
# in a command file.
set column [expr {$corner eq "slow" ? "MAX" : "MIN"}]
set switch [expr {$corner eq "slow" ? "-sdfmax" : "-sdfmin"}]
set args [open [file join $dest xelab.args] w]
puts $args "$switch /selftest_tb/dut=[file join $dest $corner.sdf]"
close $args
# xsim.bat cuts too: the testbench takes fixed names in the build directory
if {[file normalize $stimulus] ne [file join $dest stimulus.txt]} {
    file copy -force $stimulus [file join $dest stimulus.txt]
}

foreach glitch $glitches {
    set sources [list [file join $::env(XILINX_VIVADO) data verilog src glbl.v] \
                     [file join $dest post.v] [file join $fpga sim selftest_tb.sv]]
    set defines [list -d GATE]
    set tops [list work.selftest_tb]
    set snapshot selftest_gate
    if {$rate eq "4m"} {
        lappend defines -d RATE_4M
    }
    if {$glitch ne "none"} {
        lappend sources [file join $fpga sim selftest_glitch.sv]
        lappend defines -d [glitch_define $glitch]
        lappend tops work.selftest_glitch
        set snapshot selftest_gate_$glitch
    }
    run_tool xvlog.log [file join $bin xvlog.bat] -sv {*}$defines {*}$sources
    run_tool xelab.log [file join $bin xelab.bat] -L unisims_time -L unisims_ver {*}$tops work.glbl -s $snapshot -timescale 1ns/1ps -f xelab.args
    # xsim ends with 0 on a $fatal too: what it printed is read below
    run_tool xsim.log [file join $bin xsim.bat] $snapshot -runall
    # The log of the case by its name, over the common one of the session
    file copy -force [file join $dest xsim.log] [file join $dest xsim_$snapshot.log]
    set log [open [file join $dest xsim.log] r]
    set text [read $log]
    close $log

    # What MISO does against the edges of the master, from the testbench
    foreach line [split $text "\n"] {
        if {[string match "MISO moves*" $line] || [string match "host window*" $line] || [string match "window monitor*" $line]
                || [string match "window margins*" $line] || [string match "glitch: MISO forced*" $line]} {puts $line}
    }
    # The timing checks of the cell models: a violation anywhere but at the
    # first stage of a synchronizer fails the case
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
        puts "timing check violated $violations($scope) times at $scope"
        if {![first_stage $scope $first]} {
            lappend elsewhere $scope
        }
    }
    if {[llength $elsewhere] > 0} {
        error "timing violations outside the first stages of the synchronizers: $elsewhere, see [file join $dest xsim.log]"
    }
    puts "timing checks of the cell models: $total violations, every one at the first stage of a synchronizer"
    if {$glitch eq "none"} {
        if {![string match "*selftest_tb: PASS*" $text]} {
            error "the simulation did not pass, see [file join $dest xsim.log]"
        }
        file copy -force [file join $dest trace.txt] $trace
        puts "selftest simulation of the netlist, $corner corner with the $column column of its SDF, $rate: PASS, trace in $trace"
        continue
    }
    lassign [glitch_judge $glitch $text] verdict words
    if {$verdict eq "OUTSIDE"} {
        # The data is as without the pulse: the trace goes to the host check
        file copy -force [file join $dest trace.txt] "[file rootname $trace]_$glitch[file extension $trace]"
    }
    puts "selftest simulation of the netlist, $corner corner with the $column column of its SDF, $rate, glitch $glitch: $verdict, $words"
}
cd $old
