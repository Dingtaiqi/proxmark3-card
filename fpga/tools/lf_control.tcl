# Source after capture.tcl, with the single Spartan-7 JTAG target already open.
proc lf_status {} {
    scan_ir_hw_jtag -tdi 03 6
    set s [adc27_hex [scan_dr_hw_jtag -tdi 00000000 32]]
    if {($s >> 16)!=0x4c52} {error "SI2 USER2 identity mismatch"}
    return $s
}
proc lf_set {khz level} {
    set i [lsearch -exact {125 134 250 375 500} $khz]
    if {$i<0 || $level ni {0 1 2 3 4}} {error "Use 125/134/250/375/500 kHz and level 0..4. Zero stops RF."}
    set old [lf_status];set old [lf_status]
    if {((($old>>6)^($old>>7))&1)!=0} {error "LF command pending"}
    if {$level && (($old>>9)&3)!=3} {error "Wait for LF startup and arm the nRF analog permit"}
    set cmd [expr {$level ? 32+(($level-1)<<3)+$i : 0}]
    scan_dr_hw_jtag -tdi [format %08x [expr {0x4c460000+$cmd}]] 32
    set want [expr {1-(($old>>6)&1)}];set end [expr {[clock milliseconds]+250}]
    while {[clock milliseconds]<$end} {
        set s [lf_status]
        if {(($s>>6)&3)==3*$want && (($s>>8)&1)==($level!=0) && ($s&63)==$cmd} {
            scan_ir_hw_jtag -tdi 02 6
            return
        }
        after 2
    }
    error "LF command timeout (check analog permit)"
}
