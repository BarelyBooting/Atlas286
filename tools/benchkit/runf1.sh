#!/bin/bash
# SPDX-License-Identifier: MIT
# F1: run F1TEST.COM (keys injected through the 8042 into the real INT 09h) in 86Box and pull F1TEST.LOG + a screenshot out: build/benchkit/test/<label>.LOG / .png  (86Box-only evidence)
# usage: runf1.sh <machine pb286|ami286> <label> <memKB> <seconds> [himem 0|1] [rom-dir-note]
cd "$(dirname "$0")/../.."   # the tree this script lives in (a worktree runs its own ROM, images and run directory)
m=$1; l=$2; mem=$3; sec=$4; him=${5:-0}
T=build/benchkit/test
mkdir -p $T
cfg='FILES=30|BUFFERS=10|STACKS=9,256'
[ "$him" = 1 ] && cfg='DEVICE=C:\HIMEM.SYS|DOS=HIGH|FILES=30|BUFFERS=10|STACKS=9,256'
python tools/m9c/mkhd.py $T/$l.img build/m9b/him/rig-himem.img --text "AUTOEXEC.BAT=F1TEST" --text "CONFIG.SYS=$cfg" --put "F1TEST.COM=tools/benchkit/F1TEST.COM" | tail -1
B="$(cygpath -w "$PWD")\build"
powershell -ExecutionPolicy Bypass -File tools/run-86box.ps1 -Seconds $sec -Machine $m -Mem $mem -Nvr "$B\m8\def-nofd.nvr" -Disk "$(cygpath -w $PWD/$T/$l.img)" 2>&1 | head -2
cp build/86box-neat/run/shot.png $T/$l.png
python tools/fatput.py get build/86box-neat/run/disk.img F1TEST.LOG $T/$l.LOG 2>&1 | tail -1
cat $T/$l.LOG
