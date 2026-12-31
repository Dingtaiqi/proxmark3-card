#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
source code/env.sh
# Each worker uses physical cores on a single NUMA node.
function one_job {
  local node=$1 ids=$2
  shift 2
  echo "start $1 $(date -u +%FT%TZ)"
  numactl --physcpubind="$ids" --membind="$node" python3 -Bu code/coupon.py "$@" >"log/$1.log" 2>&1
  echo "end $1 $(date -u +%FT%TZ)"
}
one_job 0 11-14 pdev30 device .03 4.2 A 2 0 4 40000 &
one_job 0 15-18 pconA30 connector .03 4.2 A 2 0 4 45000 &
one_job 0 19-21 pfeed25 feed .025 4.2 0.8 2 0 3 60000 &
one_job 1 33-36 pdevRev device .04 4.2 A 2 1 4 35000 &
one_job 1 37-40 pconB30 connector .03 4.2 B 2 0 4 45000 &
one_job 1 41-43 pfeedBare feed .025 4.2 off 2 0 3 40000 &
wait
echo batch-complete

