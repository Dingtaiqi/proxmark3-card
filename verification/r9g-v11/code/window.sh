#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
source code/env.sh
node="$1"; shift
if [ "$node" = 0 ];then ids=0-21;else ids=22-43;fi
tag="$1"
exec numactl --physcpubind="$ids" --membind="$node" python3 -Bu code/coupon.py "$@" >"log/$tag.log" 2>&1
