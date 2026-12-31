#!/bin/bash
set -e
cd "$(dirname "$0")/..";source code/env.sh
function rails {
  local cpu=$1 node=$2 tag=$3 pitch=$4 plating=$5 contact=$6 phase=$7
  shift 7
  for rail in "$@"; do
    if numactl --physcpubind="$cpu" --membind="$node" python3 -Bu code/sheetdc.py "$tag" "$rail" "$pitch" "$plating" "$contact" "$phase" >"log/sheet-$tag-$rail.log" 2>&1; then echo "ok $tag $rail";else echo "failed $tag $rail";fi
  done
}
nets='VBUS SYS_5V CORE_1V0 AUX_1V8 IO_3V3 NRF_3V3 AFE_5V'
rails 1 0 coarse .05 .02 .095 .5 $nets &
rails 3 0 medium .025 .02 .095 .5 $nets &
rails 23 1 fine .016 .02 .095 .5 $nets &
rails 6 0 shift .025 .02 .095 .13 $nets &
rails 25 1 g50 .05 .02 .095 .5 GND &
rails 28 1 contact .025 .02 .065 .5 $nets &
wait;echo complete
