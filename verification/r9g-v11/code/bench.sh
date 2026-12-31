set -eu
cd "$(dirname "$0")/.."; source code/env.sh
function test_case {
  echo "running $1"
  numactl --physcpubind="$2" "$3" python3 -u code/cavity.py "$1" "$4" "$5" "$6" >"log/$1.log" 2>&1
  grep -E 'RESULT|Speed:|FDTD simulation size|Total simulation time' "log/$1.log" |tail -3
}
test_case cavity1 0-3 --membind=0 1 4600 4
test_case cavity05 0-7 --membind=0 .5 9200 8
test_case test8 0-7 --membind=0 .25 1200 8
test_case test22a 0-21 --membind=0 .25 1200 22
test_case test22b 22-43 --membind=1 .25 1200 22
test_case test44 0-43 --interleave=0,1 .25 1200 44
echo done
