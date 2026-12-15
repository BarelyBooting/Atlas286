#!/bin/bash
# SPDX-License-Identifier: MIT
# M8 86Box matrix (86Box-only evidence). usage: tools/m8/all.sh   ->  build/m8/shot-<label>.png ; needs: mkiso.py, mkzip.py, mknvr.py run first
cd /d/Development/Atlas286-universal
D='<repo>\build'
R=tools/m8/run1.sh
# label machine nvr args...
run() { echo "== $1"; $R "$2" "$1" "$3" "${@:4}" | head -1; }
run ami-noemu    ami286 cd1-nofd.nvr   -Cd "$D\\m8\\m8-noemu.iso" -CdChannel 0:0
run ami-flop     ami286 cd1-fd144.nvr  -Cd "$D\\m8\\m8-flop.iso" -CdChannel 0:0 -Floppy "$D\\m6b\\m6b-1440.img" -FloppyType 35_2hd
run pb-noemu     pb286  cd1-nofd.nvr   -Mem 2048 -Cd "$D\\m8\\m8-noemu.iso" -CdChannel 0:0
run pb-flop      pb286  cd1-fd144.nvr  -Mem 2048 -Cd "$D\\m8\\m8-flop.iso" -CdChannel 0:0 -Floppy "$D\\m6b\\m6b-1440.img" -FloppyType 35_2hd
run ami-zip      ami286 zip1-nofd.nvr  -Zip "$D\\m8\\m8-zip100.img" -ZipChannel 0:0
run pb-zip       pb286  zip1-nofd.nvr  -Mem 2048 -Zip "$D\\m8\\m8-zip100.img" -ZipChannel 0:0
run ami-hd       ami286 def-nofd.nvr   -Disk "$D\\m6\\rig-c.img"
run pb-hd        pb286  def-nofd.nvr   -Mem 2048 -Disk "$D\\m6\\rig-c.img"
run ami-hdcd-def ami286 def-nofd.nvr   -Disk "$D\\m6\\rig-c.img" -Cd "$D\\m8\\m8-noemu.iso" -CdChannel 0:1
run pb-hdcd-def  pb286  def-nofd.nvr   -Mem 2048 -Disk "$D\\m6\\rig-c.img" -Cd "$D\\m8\\m8-noemu.iso" -CdChannel 0:1
run ami-hdcd-first ami286 cd1-nofd.nvr -Disk "$D\\m6\\rig-c.img" -Cd "$D\\m8\\m8-noemu.iso" -CdChannel 0:1
run pb-hdcd-first  pb286  cd1-nofd.nvr -Mem 2048 -Disk "$D\\m6\\rig-c.img" -Cd "$D\\m8\\m8-noemu.iso" -CdChannel 0:1
run ami-hdcd-nonboot ami286 cd1-nofd.nvr -Disk "$D\\m6\\rig-c.img" -Cd "$D\\m8\\m8-nonboot.iso" -CdChannel 0:1
run pb-hdcd-nonboot  pb286  cd1-nofd.nvr -Mem 2048 -Disk "$D\\m6\\rig-c.img" -Cd "$D\\m8\\m8-nonboot.iso" -CdChannel 0:1
run ami-hdzip-first ami286 zip1-nofd.nvr -Disk "$D\\m6\\rig-c.img" -Zip "$D\\m8\\m8-zip100.img" -ZipChannel 0:1
run pb-hdzip-first  pb286  zip1-nofd.nvr -Mem 2048 -Disk "$D\\m6\\rig-c.img" -Zip "$D\\m8\\m8-zip100.img" -ZipChannel 0:1
run ami-hdzip-def   ami286 def-nofd.nvr -Disk "$D\\m6\\rig-c.img" -Zip "$D\\m8\\m8-zip100.img" -ZipChannel 0:1
run ami-cdzip       ami286 cd1zip1-nofd.nvr -Cd "$D\\m8\\m8-noemu.iso" -CdChannel 0:0 -Zip "$D\\m8\\m8-zip100.img" -ZipChannel 0:1
run ami-cdlast      ami286 cdlast-nofd.nvr -Cd "$D\\m8\\m8-noemu.iso" -CdChannel 0:0
echo ALLDONE
