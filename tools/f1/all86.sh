#!/bin/bash
# SPDX-License-Identifier: MIT
# F1: the 86Box matrix, sequential (one emulator at a time), 86Box-only evidence. Output: build/f1/all86.log, shots/logs under build/m8, build/m9d, build/benchkit/test (copied to results/f1 by hand).
# Rows: eight boot rows, HIMEM + DOS=HIGH + MEM, EDIT, WIN /S, ATLTEST (plain, HIMEM), F1TEST (keys injected through the 8042), KEYFEED + KEYLOG (an independent injector), both machines.
cd /d/Development/Atlas286-universal
export PYTHONIOENCODING=utf-8
mkdir -p build/f1
L=build/f1/all86.log
: > $L
say() { echo "[$(date +%H:%M:%S)] $*" | tee -a $L; }
kill86() { powershell -Command "Get-Process 86Box -ErrorAction SilentlyContinue | Stop-Process -Force" > /dev/null 2>&1; }
kill86
python tools/build.py boards/pb686 | tail -1 | tee -a $L
python tools/build.py boards/86box-neat | tail -1 | tee -a $L
say "PHASE 1: eight boot rows"
bash tools/f1/regress.sh >> $L 2>&1
say "PHASE 2: stage rows (HIMEM+DOS=HIGH+MEM, EDIT, WIN /S)"
for spec in "ami286 4096" "pb286 2048"; do
  set -- $spec; m=$1; mem=$2; sfx=ami; [ $m = pb286 ] && sfx=pb
  for row in mem:90 edit:60 wbox:200; do
    n=${row%%:*}; s=${row##*:}
    say "stage $n on $m"
    IMG=build/m9d/m9d2-$n-$sfx.img bash tools/m9d/run.sh $m f1-$n-$m $mem $s x x >> $L 2>&1
    kill86
  done
done
say "PHASE 3: ATLTEST"
for spec in "ami286 4096" "pb286 2048"; do
  set -- $spec; m=$1; mem=$2
  bash tools/benchkit/run86.sh $m f1-atl-$m-plain $mem 150 0 >> $L 2>&1
  bash tools/benchkit/run86.sh $m f1-atl-$m-himem $mem 150 1 >> $L 2>&1
done
say "PHASE 4: F1TEST (8042 injection)"
for spec in "ami286 4096" "pb286 2048"; do
  set -- $spec; m=$1; mem=$2
  bash tools/benchkit/runf1.sh $m f1-f1test-$m $mem 55 0 >> $L 2>&1
  bash tools/benchkit/runf1.sh $m f1-f1test-$m-himem $mem 55 1 >> $L 2>&1
done
say "PHASE 5: KEYFEED + KEYLOG"
for spec in "ami286 4096" "pb286 2048"; do
  set -- $spec; m=$1; mem=$2
  bash tools/benchkit/runkeyfeed.sh $m f1-kf-$m $mem 45 >> $L 2>&1
done
say "ALL DONE"
echo done > build/f1/all86.done
