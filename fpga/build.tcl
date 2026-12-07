set base [file dirname [file normalize [info script]]]
set dest [file normalize [lindex $argv 0]]
file mkdir $dest
set_param general.maxThreads 2
create_project -in_memory -part xc7s15ftgb196-1
read_verilog -sv [glob [file join $base rtl *.sv]]
read_xdc [file join $base pins.xdc]
synth_design -top adc27_top -part xc7s15ftgb196-1 -flatten_hierarchy rebuilt
create_clock -name jtag_tck -period 80 [get_pins scan/TCK]
set pads [get_cells -hier -filter {NAME =~ *pad_sample_reg* && REF_NAME == FDRE}]
if {[llength $pads]!=8} {error "Missing ADC input registers: $pads"}
set_max_delay -datapath_only 2.80 -from [get_ports {ADC_D[*]}] -to $pads
# The stable bundled data crosses only when a three-stage request has arrived.
set cfg [get_cells -hier -filter {NAME =~ port/settings_reg* && REF_NAME == FDRE}]
set destcfg [get_cells -hier -filter {NAME =~ *adc/config_meta_reg* && REF_NAME =~ FD*}]
if {[llength $cfg]!=42 || [llength $destcfg]!=42} {error "Bundled settings width mismatch"}
set_max_delay -datapath_only 7.0 -from $cfg -to $destcfg
create_generated_clock -name adc_continuous -source [get_pins forward/C] -divide_by 8 [get_ports ADC_CLOCK]
foreach prefix {adc/request_sync port/ack_s port/done_s port/ready_s port/permit_s port/bad_s} {
    set first [get_pins -quiet -hier -filter "NAME =~ ${prefix}_reg?0?/D"]
    if {[llength $first]!=1} {error "missing synchronizer $prefix $first"}
    set_false_path -to $first
}
set_false_path -from [get_ports AFE_PERMIT] -to [get_pins -hier -filter {NAME =~ permit_sync_reg?0?/D}]
create_clock -name lf_jtag -period 80 [get_pins lfscan/TCK]
foreach prefix {carrier/rq carrier/ok lfport/ack_s lfport/ready_s lfport/active_s lfport/permit_s} {
    set first [get_pins -quiet -hier -filter "NAME =~ ${prefix}_reg?0?/D"]
    if {[llength $first]!=1} {error "missing LF synchronizer $prefix $first"}
    set_false_path -to $first
}
set cfg_lf [get_cells -hier -filter {NAME =~ *lfport/settings_reg* && REF_NAME == FDRE}]
set meta_lf [get_cells -hier -filter {NAME =~ *carrier/command_meta_reg* && REF_NAME == FDRE}]
if {[llength $cfg_lf]!=6 || [llength $meta_lf]!=6} {error "LF command bus width changed"}
set_max_delay -datapath_only 12 -from $cfg_lf -to $meta_lf
set fast [get_clocks -of_objects [get_pins mm/CLKOUT0]]
if {[llength $fast]!=1} {error "no sampling clock"}
# The SPI read-out of the self-test: the inputs only reach synchronizers of the
# fast clock, nothing is clocked by SCK. SCK is 8 MHz at most (nRF SPIM), half
# a period is 62.5 ns against 14 ns of detection and launch.
set_false_path -from [get_ports {SPI_SCK SPI_MOSI SPI_CS_N}]
# MISO leaves from an IOB register of the fast clock. The path is bounded; its
# place inside the SCK period is a matter of the design, not timed here.
set_max_delay 20 -from $fast -to [get_ports SPI_MISO]
set_clock_uncertainty -setup 1.05 $fast
opt_design
place_design -directive Explore
phys_opt_design -directive AggressiveExplore
route_design -directive Explore
phys_opt_design -directive AggressiveExplore
set_clock_uncertainty -setup 0.0 $fast
report_timing_summary -report_unconstrained -file $dest/timing.rpt
report_timing -from [get_ports {ADC_D[*]}] -to $pads -max_paths 8 -nworst 1 -file $dest/pad.rpt
report_timing -from $pads -max_paths 8 -nworst 1 -file $dest/resolution.rpt
report_pulse_width -file $dest/pulse.rpt
report_cdc -details -file $dest/cdc.rpt
report_drc -file $dest/drc.rpt
report_route_status -file $dest/route.rpt
report_utilization -file $dest/util.rpt
report_clock_utilization -file $dest/clocks.rpt
set f [open $dest/sites.txt w]; foreach a $pads {puts $f "$a [get_property LOC $a] [get_property BEL $a]"};close $f
set_property BITSTREAM.GENERAL.COMPRESS TRUE [current_design]
write_checkpoint -force $dest/route.dcp
write_verilog -force -mode timesim -sdf_anno false $dest/post.v
foreach c {slow fast} {write_sdf -force -process_corner $c $dest/$c.sdf}
write_bitstream -force $dest/adc27.bit
