set -eu
cd "$(dirname "$0")/..";source code/env.sh
function sweep {
  local core=$1 node=$2 tag=$3 pitch=$4 plating=$5 contact=$6 phase=$7
  shift 7
  for rail in "$@"; do
    if numactl --physcpubind="$core" --membind="$node" python3 -Bu code/dc_direct.py "$tag" "$rail" "$pitch" "$plating" "$contact" "$phase" >"log/direct-$tag-$rail.log" 2>&1;then echo "ok $tag $rail";else echo "failed $tag $rail";fi
  done
}
sweep 5 0 medium .025 .02 .095 .5 IO_3V3 VBUS SYS_5V &
sweep 8 0 contact .025 .02 .065 .5 IO_3V3 &
sweep 9 0 shift .025 .02 .095 .13 IO_3V3 &
sweep 22 1 fine .016 .02 .095 .5 VBUS SYS_5V IO_3V3 &
sweep 34 1 gd50 .05 .02 .095 .5 GND &
sweep 35 1 barrel15 .025 .015 .095 .5 SYS_5V VBUS CORE_1V0 AUX_1V8 IO_3V3 &
sweep 36 1 barrel25 .025 .025 .095 .5 SYS_5V VBUS CORE_1V0 AUX_1V8 IO_3V3 &
wait
echo done
