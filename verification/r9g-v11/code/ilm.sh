#!/bin/bash
set -eu
cd "$(dirname "$0")/.."; source code/env.sh
function job {
 local cpu="$1" node="$2"
 shift 2
 local tag=$1
 if numactl --physcpubind="$cpu" --membind="$node" python3 -Bu code/control3d.py "$@" >"log/ilm$tag.log" 2>&1; then echo "ok $tag";else echo "error $tag";fi
}
job 8 0 40 .04 4.2 2.5 ground 0 0 &
job 9 0 30 .03 4.2 2.5 ground 0 0 &
job 10 0 25 .025 4.2 2.5 ground 0 0 &
job 11 0 shifted .025 4.2 2.5 ground .5 0 &
job 34 1 20 .020 4.2 2.5 ground 0 0 &
job 35 1 16 .016 4.2 2.5 ground 0 0 &
job 36 1 mask .025 4.2 2.5 ground 0 1 &
job 37 1 outer .025 4.2 3.2 open 0 0 &
wait
job 8 0 low .02 4.05 2.5 ground 0 0 &
job 9 0 high .02 4.55 2.5 ground 0 0 &
job 34 1 14 .014 4.2 2.5 ground 0 0 &
job 37 1 16b .016 4.2 2.5 ground .5 0 &
wait
echo complete
