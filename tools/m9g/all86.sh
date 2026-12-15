#!/bin/bash
# SPDX-License-Identifier: MIT
# M9g: the whole 86Box matrix (copy of tools/m9e/all86.sh, M9g labels, longer FORMAT waits for the 15 ms settle and 1 s spin-up), sequential (one emulator at a time). 86Box-only evidence. Output: build/m9g/all86.log, shots/logs under build/m9e and build/m9d (copied to results/m9e by hand).
cd /d/Development/Atlas286-universal
export PYTHONIOENCODING=utf-8
L=build/m9g/all86.log
: > $L
say() { echo "[$(date +%H:%M:%S)] $*" | tee -a $L; }
kill86() { powershell -Command "Get-Process 86Box -ErrorAction SilentlyContinue | Stop-Process -Force" > /dev/null 2>&1; }
kill86
python tools/build.py boards/pb686 | tail -1 | tee -a $L
python tools/build.py boards/86box-neat | tail -1 | tee -a $L
say "PHASE 1: eight boot rows"
bash tools/m9c/regress.sh >> $L 2>&1
say "PHASE 2: stage rows (HIMEM+DOS=HIGH+MEM, EDIT, Fractint, WIN /S)"
for spec in "ami286 4096" "pb286 2048"; do
  set -- $spec; m=$1; mem=$2; sfx=ami; [ $m = pb286 ] && sfx=pb
  for row in mem:90 edit:60 fract:150 wbox:200; do
    n=${row%%:*}; s=${row##*:}
    say "stage $n on $m"
    IMG=build/m9d/m9d2-$n-$sfx.img bash tools/m9d/run.sh $m m9g-$n-$m $mem $s x x >> $L 2>&1
    kill86
  done
done
say "PHASE 3: ATLTEST"
for spec in "ami286 4096" "pb286 2048"; do
  set -- $spec; m=$1; mem=$2
  bash tools/benchkit/run86.sh $m m9g-atl-$m-plain $mem 150 0 >> $L 2>&1
  bash tools/benchkit/run86.sh $m m9g-atl-$m-himem $mem 150 1 >> $L 2>&1
done
say "PHASE 4: FORMAT matrix"
for m in pb286 ami286; do
  bash tools/m9e/fmt86.sh $m gx-$m-A144 420 A blank144.img "" > build/m9e/gx-$m-A144.out 2>&1
  bash tools/m9e/fmt86.sh $m gx-$m-A720 320 A blank720.img "/F:720" > build/m9e/gx-$m-A720.out 2>&1
  bash tools/m9e/fmt86.sh $m gx-$m-B120 420 B blank120.img "/F:1200" > build/m9e/gx-$m-B120.out 2>&1
  bash tools/m9e/fmt86.sh $m gx-$m-B360 320 B blank360.img "/F:360" > build/m9e/gx-$m-B360.out 2>&1
done
say "ALL DONE"
echo done > build/m9g/all86.done
