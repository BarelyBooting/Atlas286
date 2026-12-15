#!/bin/bash
# SPDX-License-Identifier: MIT
# M9a 86Box matrix (86Box-only evidence): own test floppy on both machines, a RED, and the M8 regression rows (DOS boot from the HD, CD boot).
cd /d/Development/Atlas286-universal
python tools/build.py boards/86box-neat | tail -1; python tools/build.py boards/pb686 | tail -1
python tools/m9a/mkimg.py
tools/m9a/run1.sh pb286 pb-2m 2048 40
tools/m9a/run1.sh ami286 ami-4m 4096 40
ATLAS_NASM_DEFS="-DBUG_EOI_ON_0A" python tools/build.py boards/pb686 | tail -1
tools/m9a/run1.sh pb286 red-BUG_EOI_ON_0A 2048 40
python tools/build.py boards/pb686 | tail -1
D='<repo>\build'
R=tools/m8/run1.sh
run() { echo "== $1"; $R "$2" "m9a-$1" "$3" "${@:4}" | head -1; }
run ami-hd       ami286 def-nofd.nvr   -Disk "$D\m6\rig-c.img"
run pb-hd        pb286  def-nofd.nvr   -Mem 2048 -Disk "$D\m6\rig-c.img"
run ami-hdcd-def ami286 def-nofd.nvr   -Disk "$D\m6\rig-c.img" -Cd "$D\m8\m8-noemu.iso" -CdChannel 0:1
run pb-hdcd-def  pb286  def-nofd.nvr   -Mem 2048 -Disk "$D\m6\rig-c.img" -Cd "$D\m8\m8-noemu.iso" -CdChannel 0:1
run ami-hdcd-first ami286 cd1-nofd.nvr -Disk "$D\m6\rig-c.img" -Cd "$D\m8\m8-noemu.iso" -CdChannel 0:1
run pb-hdcd-first  pb286  cd1-nofd.nvr -Mem 2048 -Disk "$D\m6\rig-c.img" -Cd "$D\m8\m8-noemu.iso" -CdChannel 0:1
run ami-flop     ami286 cd1-fd144.nvr  -Cd "$D\m8\m8-flop.iso" -CdChannel 0:0 -Floppy "$D\m6b\m6b-1440.img" -FloppyType 35_2hd
run pb-flop      pb286  cd1-fd144.nvr  -Mem 2048 -Cd "$D\m8\m8-flop.iso" -CdChannel 0:0 -Floppy "$D\m6b\m6b-1440.img" -FloppyType 35_2hd
echo ALLDONE
