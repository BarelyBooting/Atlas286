#!/bin/bash
# SPDX-License-Identifier: MIT
# M12 S1GEOM (E, 86Box only): which 86Box hard-disk geometry makes the ROM in THIS tree see a disk WITH ATA LBA?
# usage: tools/s1geom-probe.sh <machine pb286|ami286> <disk image> "<spt, heads, cylinders>" [<spt, heads, cylinders> ...]
# Boots the image under each geometry for 25 s and prints the POST lines about the disk. LBA reported = "Hard disk 0: <n> MB" (M18.1; "Fixed disk 0:" before);
# NOT reported (D43 refuses it) = "ATA master: unsupported, ATA LBA unavailable" and "Hard disk 0: none".  Needs build\pb686 / build\86box-neat built by tools/build.py.
# One VM at a time (tools/run-86box.ps1 takes the shared emulator lock).  Re-run this after an 86Box upgrade: tests/test_s1_geometry.py rests on its result.
cd "$(dirname "$0")/.."
m=$1; img=$(cygpath -w "$2"); shift 2
OUT=build/s1geom-probe; mkdir -p $OUT
for g in "$@"; do
  l=$m-$(echo "$g" | tr -d ' ,' )
  echo "### $m geometry $g"
  powershell -ExecutionPolicy Bypass -File tools/run-86box.ps1 -Seconds 25 -Machine $m -Mem 2048 -Geom "$g" -Nvr "$(cygpath -w "$PWD/build/m8/def-nofd.nvr")" -Disk "$img" 2>&1 | head -1
  cp build/86box-neat/run/shot.png $OUT/$l.png
  PYTHONIOENCODING=utf-8 python - "$OUT/$l.png" <<'EOF'
import sys; sys.path.insert(0, 'tools')
import smoke_screen as ss
rows, unk, o, ex = ss.read_text(sys.argv[1], search=False)
for r in rows or []:
    if r.startswith(('ATA ', 'IDE ', 'Fixed disk', 'Hard disk', 'Starting MS-DOS')): print('  ' + r.rstrip())
EOF
done
