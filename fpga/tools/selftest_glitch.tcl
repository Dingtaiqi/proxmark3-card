# The directed cases of the window monitor of fpga/sim/selftest_tb.sv, for
# selftest_sim.tcl and selftest_gate.tcl: which cases there are and how the
# log of a simulation is judged. fpga/sim/selftest_glitch.sv puts the pulse on
# MISO and prints "glitch: MISO forced ..." when it does.
# A case of the caught list has its pulse in the window of the host, the two
# ends included, or X there. xsim ends with 0 on a $fatal too, so the words
# count: the simulation has to stop without a PASS and with the words of the
# monitor, at the bit the pulse went to. A pulse exactly on an end of the
# window may be met by one of the five reads of the data first, they read at
# the ends: their words are taken too, at the same bit.
# A case of the outside list has its pulse one time step before the window
# opens or one behind its close: the simulation has to pass, the monitor has
# to have counted no move in a window, and the pulse has to be in the log.
set glitch_caught {between first boundary last hold tick unknown to_open just_open from_close just_close}
set glitch_outside {before after}

proc glitch_valid {name} {
    global glitch_caught glitch_outside
    return [expr {$name in $glitch_caught || $name in $glitch_outside}]
}

proc glitch_define {name} {
    return "GLITCH_[string toupper $name]"
}

proc glitch_usage {} {
    global glitch_caught glitch_outside
    return "none|[join [concat $glitch_caught $glitch_outside] |]"
}

# The verdict of one log: {CAUGHT words} or {OUTSIDE words}; an error says
# what was wrong instead
proc glitch_judge {name text} {
    global glitch_caught
    set fatal {}
    set how {}
    foreach line [split $text "\n"] {
        if {[string match "*MISO is X or Z inside the window of the host, * from the sampling edge of byte *" $line]
                || [string match "*MISO moves inside the window of the host, * from the sampling edge of byte *" $line]} {
            set fatal $line
            set how monitor
        } elseif {[string match "*MISO moves inside the window of the host, *: byte *" $line]} {
            set fatal $line
            set how reads
        }
    }
    if {![regexp {glitch: MISO forced to .* at (-?[0-9.]+) ns against the sampling edge of byte (\d+) bit (\d+) of transaction (\d+)} $text -> ga gb gbt gt]} {
        error "glitch $name: the pulse never went onto MISO"
    }
    set words [string range $fatal [string first "MISO" $fatal] end]
    if {$name in $glitch_caught} {
        if {[string match "*selftest_tb: PASS*" $text]} {
            error "glitch $name: the window monitor let the pulse pass"
        }
        if {$fatal eq ""} {
            error "glitch $name: the simulation stopped without the words of the monitor or of the reads"
        }
        set wanted [expr {$name eq "unknown" ? "MISO is X or Z inside the window" : "MISO moves inside the window of the host"}]
        if {![string match "*$wanted*" $fatal]} {
            error "glitch $name: said something else: $words"
        }
        if {$how eq "monitor"} {
            regexp {(-?[0-9.]+) ns from the sampling edge of byte (\d+) bit (\d+) of transaction (\d+)} $fatal -> fa fb fbt ft
            if {"$gb $gbt $gt" ne "$fb $fbt $ft"} {
                error "glitch $name: the pulse and the report of the monitor are not at one bit"
            }
        } else {
            regexp {: byte (\d+) bit (\d+)} $fatal -> fb fbt
            if {"$gb $gbt" ne "$fb $fbt"} {
                error "glitch $name: the pulse and the report of the reads are not at one bit"
            }
        }
        return [list CAUGHT "$words, by the $how"]
    }
    if {![string match "*selftest_tb: PASS*" $text] || $fatal ne ""} {
        error "glitch $name: the simulation did not pass, or a move was counted: $words"
    }
    set monitor {}
    set placed {}
    foreach line [split $text "\n"] {
        if {[string match "window monitor*" $line]} {
            set monitor $line
        }
        if {$placed eq "" && [string match "glitch: MISO forced*" $line]} {
            set placed [string range $line [string first "forced" $line] end]
        }
    }
    if {![string match "*, 0 in a window; *" $monitor] || $placed eq ""} {
        error "glitch $name: the monitor counted what it should not: $monitor"
    }
    return [list OUTSIDE "the pulse was $placed; the monitor saw[lindex [split $monitor ";"] 1]"]
}
