#!/usr/bin/env bash
# Leave-one-strategy-out runs for every system, then discovery with all seeds.
# CPU only. The AG seams are cached per held-out strategy, so seedonly and ag
# share one set of chains. Usage: bash run_discovery.sh [chains] [iters]
set -e
cd "$(dirname "$0")"
export PYTHONIOENCODING=utf-8
C=${1:-4}
I=${2:-120}
for h in s_stem_es phron verbal_si verbal_tos lengthening; do
  python discover.py --system ag --heldout $h --chains $C --iters $I
  python discover.py --system seedonly --heldout $h --chains $C --iters $I
  python discover.py --system noag --heldout $h
  python discover.py --system ag --cascade --heldout $h --chains $C --iters $I
done
python discover.py --system ag --heldout none --chains $C --iters $I
python discover.py --system noag --heldout none
python summarise_discovery.py
