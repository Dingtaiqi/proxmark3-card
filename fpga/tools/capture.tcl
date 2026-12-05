# Vivado Hardware Manager, single XC7S15 in the JTAG chain.
proc adc27_hex {s} {
    set h [string map {_ ""} [string trim $s]]
    regsub -nocase {^0x} $h "" h
    if {![regexp {^[a-fA-F0-9]+$} $h]} {error "Unexpected JTAG response '$s'"}
    return [expr 0x$h]
}
proc adc27_xfer {value} {
    set result [adc27_hex [scan_dr_hw_jtag -tdi $value 128]]
    if {($result >> 112)!=0xad27 || (($result >> 108)&15)!=1} {error "ADC27 USER1 identity/version mismatch"}
    return $result
}
proc adc27_open {} {
    # In a fresh console select the correct cable first. Close a normal target after programming.
    set target [current_hw_target]
    if {$target eq ""} {error "Select the card's JTAG target first"}
    set_property PARAM.FREQUENCY 6000000 $target
    open_hw_target -jtag_mode on $target
    run_state_hw_jtag RESET
    scan_ir_hw_jtag -tdi 09 6
    set id [adc27_hex [scan_dr_hw_jtag -tdi 00000000 32]]
    if {($id & 0x0fffffff)!=0x03620093} {error [format "Expected single XC7S15; IDCODE %08x" $id]}
    scan_ir_hw_jtag -tdi 02 6
    adc27_xfer 0
    return [adc27_xfer 0]
}
proc adc27_command {mode profile} {
    if {$mode ni {0 1 2} || ![regexp {^[a-fA-F0-9]{10}$} $profile]} {error "Invalid mode or 40-bit tap profile"}
    set taps [expr 0x$profile]
    for {set b 0} {$b<8} {incr b} {if {(($taps>>(5*$b))&31)>23} {error "Tap outside physical window"}}
    adc27_xfer 0
    set old [adc27_xfer 0];set rq [expr {($old>>107)&1}]
    if {!(($old>>106)&1) || (($old>>104)&3)!=(3*$rq)} {error "Clock not locked or previous capture pending"}
    if {$mode!=2 && !(($old>>96)&1)} {error "Analog permit low: verify TP13 and arm the nRF ADC window"}
    set want [expr {1-$rq}]
    adc27_xfer [format "a1%019x%x%s" 0 $mode $profile]
    set deadline [expr {[clock milliseconds]+2500}]
    while {[clock milliseconds]<$deadline} {
        set s [adc27_xfer 0]
        if {(($s>>107)&1)==$want && (($s>>104)&3)==3*$want} {
            if {!(($s>>106)&1) || ($mode!=2 && (($s>>97)&1))} {error "Clock or analog power was lost during acquisition"}
            return
        }
        after 2
    }
    error "ADC capture handshake timed out"
}
proc adc27_record {mode profile file} {
    if {$mode ni {full tag}} {error "Choose full or tag"}
    if {[file exists $file] || [file exists "$file.partial"]} {error "Output already exists; choose a new name"}
    adc27_command [expr {$mode eq "tag"}] $profile
    adc27_command 2 $profile
    adc27_xfer a2000000000000000000000000000000
    set out [open "$file.partial" {WRONLY CREAT EXCL}]
    try {
        puts $out "index,launch,word,raw"
        for {set i 0} {$i<512} {incr i} {
            set s [adc27_xfer 0]
            if {(($s>>80)&0x1ff)!=$i} {error "Unexpected RAM address $i"}
            # Split 64-bit formatting so leading zeros and the MSB survive on all supported Tcl builds.
            puts $out [format "%d,%d,%02x,%08x%08x" $i [expr {($s>>72)&1}] [expr {($s>>64)&255}] [expr {($s>>32)&0xffffffff}] [expr {$s&0xffffffff}]]
        }
    } finally {close $out}
    file rename "$file.partial" $file
    return $file
}
