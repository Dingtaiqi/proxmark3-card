set -eu
source code/prepare.sh
for mode in 4 8;do
  opt=""
  if [ "$mode" = 4 ];then opt="-DRATE_4M"; fi
  dir="$D/progs/test$mode"
  mkdir -p "$dir"
  cp "$D/input/unit_stimulus.txt" "$dir/stimulus.txt"
  (
  cd "$dir"
  iverilog -B "$IVLROOT" -g2012 -Wall -s selftest_tb $opt -o test.vvp "$D/input/selftest_port.sv" "$D/input/unit_monitor.sv" >"$D/logs/iv$mode.log" 2>&1
  timeout 35 vvp -M "$IVLROOT" test.vvp >"$D/logs/run$mode.log" 2>&1
  cp trace.txt "$D/results/trace$mode.txt"
  )
  head -6 "$D/logs/run$mode.log"
done