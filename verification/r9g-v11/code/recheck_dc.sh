#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
source code/env.sh
function sweep {
  local core=$1 node=$2 tag=$3 pitch=$4 plating=$5 contact=$6 phase=$7
  shift 7
  for rail in "$@"; do
    if numactl --physcpubind="$core" --membind="$node" python3 -Bu code/dc_direct.py "$tag" "$rail" "$pitch" "$plating" "$contact" "$phase" >"log/recheck-$tag-$rail.log" 2>&1;then echo "ok $tag $rail";else echo "failed $tag $rail";fi
  done
}
nets='VBUS SYS_5V CORE_1V0 AUX_1V8 IO_3V3 AFE_5V NRF_3V3'
sweep 1 0 mid .025 .02 .095 .5 $nets &
sweep 2 0 shifted .025 .02 .095 .13 $nets &
sweep 3 0 contact .025 .02 .065 .5 $nets &
sweep 4 0 fine .016 .02 .095 .5 $nets &
sweep 7 0 dense .010 .02 .095 .5 $nets &
sweep 5 0 b15 .025 .015 .095 .5 $nets &
sweep 8 0 b25 .025 .025 .095 .5 $nets &
sweep 35 1 g50 .05 .02 .095 .5 GND &
sweep 42 1 g25 .025 .02 .095 .5 GND &
wait;echo dc-finished
