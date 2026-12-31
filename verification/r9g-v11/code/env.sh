base="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PATH="$base/tools/usr/bin:$base/tools/bin:$PATH"
libs="$base/tools/usr/lib/x86_64-linux-gnu"
export LD_LIBRARY_PATH="$libs:$libs/blas:$libs/lapack:$libs/openblas-pthread:$base/tools/usr/lib:$base/tools/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export PYTHONPATH="$base/tools/python:$base/tools/usr/lib/python3/dist-packages:$base/tools/usr/lib/python3/dist-packages/CSXCAD"
export SPICE_LIB_DIR="$base/tools/usr/share/ngspice"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export LC_ALL=C.UTF-8 MPLBACKEND=Agg MPLCONFIGDIR="$base/work/mpl"

