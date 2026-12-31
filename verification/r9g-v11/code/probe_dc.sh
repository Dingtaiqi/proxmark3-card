set -eu
cd "$(dirname "$0")/..";source code/env.sh
function run {
 local id=$1;shift
 numactl --physcpubind=$id --membind=0 python3 -Bu code/dc_direct.py "$@" >"log/testpoint-$1.log" 2>&1
 echo "ok $1"
}
run 12 g25 GND .025 .02 .095 .5 &
run 14 g50 GND .05 .02 .095 .5 &
run 15 mid AUX_1V8 .025 .02 .095 .5
run 15 dense AUX_1V8 .01 .02 .095 .5
run 15 fine AUX_1V8 .016 .02 .095 .5
run 15 contact AUX_1V8 .025 .02 .065 .5
run 15 b15 AUX_1V8 .025 .015 .095 .5
run 15 b25 AUX_1V8 .025 .025 .095 .5
run 15 shifted AUX_1V8 .025 .02 .095 .13
wait
echo finished
