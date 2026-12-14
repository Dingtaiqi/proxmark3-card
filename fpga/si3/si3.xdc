# PM3-Card-SI3 (R9B): the pins of U5, XC7S15-1FTGB196C, and the clocks.
# Every ball is from the authoritative netlist of the board,
# reports/硬件改版/PM3-Card-SI3-R9B-辅助电源/R9B-AUX-precision-native/schematic-netlist.json;
# the clocks and the eight lines of the converter follow the bench,
# reports/硬件改版/PM3-Card-SI3-R8-时钟工作区/guard10/40MSps/timing40.xdc.
# LVCMOS33 everywhere: the banks 0, 14 and 34 sit on IO_3V3, as CFGBVS and M0 to M2.

set_property -dict {PACKAGE_PIN G11 IOSTANDARD LVCMOS33} [get_ports {CLK27}]
# X1, SWOFCVXXE8-27.120000, the crystal of the nRF path. The periods are the
# ones of the bench to the picosecond the tool keeps: 36.873156 ns becomes 36.873.
create_clock -name crystal -period 36.873 [get_ports {CLK27}]
# X4, KC3225K80.0000C1GE00, the 80 MHz oscillator of the sampling path, behind R91
set_property -dict {PACKAGE_PIN H11 IOSTANDARD LVCMOS33} [get_ports {ADC_REF40}]
create_clock -name reference80 -period 12.499 [get_ports {ADC_REF40}]
# The clock of the latch U3 back through U23 and R84: the frame is written with it
set_property -dict {PACKAGE_PIN H2 IOSTANDARD LVCMOS33} [get_ports {ADC_RETURN}]
create_clock -name returned -period 24.999 [get_ports {ADC_RETURN}]
# The clock the FPGA makes for the converter U2 and the latch U3, behind R76
set_property -dict {PACKAGE_PIN D4 IOSTANDARD LVCMOS33} [get_ports {ADC_CLOCK}]
# The eight lines of the latch U3, SN74LVC574APWR, behind R68 to R75: bit 1 of the
# converter is the most significant, ADC_D7 at L1
set_property -dict {PACKAGE_PIN C1 IOSTANDARD LVCMOS33} [get_ports {ADC_D[0]}]
set_property -dict {PACKAGE_PIN D1 IOSTANDARD LVCMOS33} [get_ports {ADC_D[1]}]
set_property -dict {PACKAGE_PIN F1 IOSTANDARD LVCMOS33} [get_ports {ADC_D[2]}]
set_property -dict {PACKAGE_PIN G1 IOSTANDARD LVCMOS33} [get_ports {ADC_D[3]}]
set_property -dict {PACKAGE_PIN H1 IOSTANDARD LVCMOS33} [get_ports {ADC_D[4]}]
set_property -dict {PACKAGE_PIN J1 IOSTANDARD LVCMOS33} [get_ports {ADC_D[5]}]
set_property -dict {PACKAGE_PIN K3 IOSTANDARD LVCMOS33} [get_ports {ADC_D[6]}]
set_property -dict {PACKAGE_PIN L1 IOSTANDARD LVCMOS33} [get_ports {ADC_D[7]}]
# Where the lines may move against the returned clock, by lane: tools/si3_budget.tcl
# sets them from the board budget of the bench, at the guard it is given
set_clock_uncertainty -setup 0.25 [get_clocks returned]
set_clock_uncertainty -hold 0.15 [get_clocks returned]
# The permission of the write side is cleared by the control without a clock
# of its own, as in the bench
set_false_path -to [get_pins -hier -filter {NAME =~ *start_sync_reg*/CLR}]

# SAM_DIN in the netlist: P1.00 of the nRF behind R78, which pulls it down. The
# bench calls it START_TEST and gives it a pull-down of the FPGA as well.
set_property -dict {PACKAGE_PIN D13 IOSTANDARD LVCMOS33 PULLDOWN TRUE} [get_ports {START_TEST}]
set_false_path -from [get_ports {START_TEST}] -to [get_pins -hier -filter {NAME =~ *enable_sync_reg[0]/D}]

# The SPI of the nRF: H13 SCK, B13 MOSI, B14 MISO, C11 CS_N (R9 pulls it up), bank 14.
set_property -dict {PACKAGE_PIN H13 IOSTANDARD LVCMOS33} [get_ports {SPI_SCK}]
set_property -dict {PACKAGE_PIN B13 IOSTANDARD LVCMOS33} [get_ports {SPI_MOSI}]
set_property -dict {PACKAGE_PIN B14 IOSTANDARD LVCMOS33} [get_ports {SPI_MISO}]
set_property -dict {PACKAGE_PIN C11 IOSTANDARD LVCMOS33} [get_ports {SPI_CS_N}]
# SCK is 8 MHz at most (nRF SPIM); the inputs only reach synchronizers of the fast
# clock, nothing is clocked by SCK
set_false_path -from [get_ports {SPI_SCK SPI_MOSI SPI_CS_N}]

# The transmitters: high on a TXOE_N turns the driver off. Here they are constants.
set_property -dict {PACKAGE_PIN P2 IOSTANDARD LVCMOS33} [get_ports {TX_HF}]
set_property -dict {PACKAGE_PIN N1 IOSTANDARD LVCMOS33} [get_ports {TX_LF}]
set_property -dict {PACKAGE_PIN P3 IOSTANDARD LVCMOS33} [get_ports {TXOE_N[0]}]
set_property -dict {PACKAGE_PIN P4 IOSTANDARD LVCMOS33} [get_ports {TXOE_N[1]}]
set_property -dict {PACKAGE_PIN P5 IOSTANDARD LVCMOS33} [get_ports {TXOE_N[2]}]
set_property -dict {PACKAGE_PIN N4 IOSTANDARD LVCMOS33} [get_ports {TXOE_N[3]}]
# The tuning switch of the LF path, U19: ENA behind R77 to ground, SA0 and SA1
set_property -dict {PACKAGE_PIN G4 IOSTANDARD LVCMOS33} [get_ports {LF_TUNE_EN}]
set_property -dict {PACKAGE_PIN K4 IOSTANDARD LVCMOS33} [get_ports {LF_TUNE_A0}]
set_property -dict {PACKAGE_PIN M10 IOSTANDARD LVCMOS33} [get_ports {LF_TUNE_A1}]
set_false_path -to [get_ports {TX_HF TX_LF TXOE_N[*] LF_TUNE_EN LF_TUNE_A0 LF_TUNE_A1}]

set_property CFGBVS VCCO [current_design]
set_property CONFIG_VOLTAGE 3.3 [current_design]
set_property BITSTREAM.CONFIG.UNUSEDPIN PULLNONE [current_design]
set_property SLEW SLOW [all_outputs]
set_property DRIVE 8 [all_outputs]
# The clock of the converter leaves fast, as in the bench
set_property SLEW FAST [get_ports {ADC_CLOCK}]

# The three clocks have nothing to do with one another; what crosses between
# them goes through the synchronizers tools/si3_build.tcl names. Four pairs of
# them are false paths of the clocks. The fifth, the returned clock and the
# clock of the port, is not: a false path is over every bound, and the Gray
# buses of the continuous receive path between those two are bounded there
# (4 ns). Every other crossing of that pair is a false path of its own by the
# first register of its synchronizer, named in the same script
set_false_path -from [get_clocks -include_generated_clocks crystal] -to [get_clocks reference80]
set_false_path -from [get_clocks reference80] -to [get_clocks -include_generated_clocks crystal]
set_false_path -from [get_clocks returned] -to [get_clocks reference80]
set_false_path -from [get_clocks reference80] -to [get_clocks returned]
# Extra margin on the internal reference and on the port, as in the bench
set_clock_uncertainty -hold 0.20 [get_clocks {reference80}]
