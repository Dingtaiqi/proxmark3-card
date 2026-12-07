# The netlist of tools/si3_build.tcl and one column of its SDF, copied into a
# build directory under names XSim 2025.2 can annotate. It is the machinery of
# fpga/tools/selftest_gate.tcl, with the testbench of SI3; it is kept apart so
# that the script of the record of SI2 does not change.
#   netlist_names NETLIST_DIR DEST CORNER      writes DEST/post.v and DEST/CORNER.sdf
#   first_stage SCOPE FIRST                    whether a scope is the first stage of a synchronizer
# Some of the cells the implementation adds carry a slash in their name, the
# two delay flops of an enable gating for one. XSim 2025.2 leaves the delays
# of the pins of such an instance out and still reports success, so in the
# simulation their outputs move a clock network too early. The copies of the
# netlist and of the SDF in the build directory give these instances a name
# without a slash, the same in both.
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
        if {![identifier [string index $text [expr {$at - 1}]] && ![identifier [string index $text $end]]} {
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
proc netlist_names {netlist dest corner} {
    set sdf_text [read_text [file join $netlist $corner.sdf]]
    set netlist_text [read_text [file join $netlist post.v]]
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
    }
    if {[string first \x01 $marked] >= 0} {
        error "a name with a slash is left in the SDF" ;# every one of them was a segment above
    }
    write_text [file join $dest post.v] $netlist_text
    write_text [file join $dest $corner.sdf] $marked
}
proc first_stage {scope first} {
    set name [regsub -all {\\} [regsub {^/si3_tb/dut/} $scope ""] ""]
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
