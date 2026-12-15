#!/bin/bash
# SPDX-License-Identifier: MIT
# usage: run86.sh <machine pb286|ami286> <label> <memKB> <seconds> <himem 0|1> [ATLTEST args]
# Builds a DOS 6.22 test disk (copy of build/m9b/him/rig-himem.img, which already holds the expanded HIMEM.SYS) whose AUTOEXEC.BAT runs ATLTEST, boots it in 86Box,
# and pulls ATLTEST.LOG and a screenshot out: build/benchkit/test/<label>.LOG / .png  (86Box-only evidence; nothing of the owner's media is committed)
cd "$(dirname "$0")/../.."   # the tree this script lives in (a worktree runs its own ROM, images and run directory)
m=$1; l=$2; mem=$3; sec=$4; him=$5; shift 5
T=build/benchkit/test
mkdir -p $T
cfg='FILES=30|BUFFERS=10|STACKS=9,256'
[ "$him" = 1 ] && cfg='DEVICE=C:\HIMEM.SYS|DOS=HIGH|FILES=30|BUFFERS=10|STACKS=9,256'
python tools/m9c/mkhd.py $T/$l.img build/m9b/him/rig-himem.img --text "AUTOEXEC.BAT=ATLTEST $*" --text "CONFIG.SYS=$cfg" --put "ATLTEST.COM=tools/benchkit/ATLTEST.COM" | tail -1
B="$(cygpath -w "$PWD")\build"
powershell -ExecutionPolicy Bypass -File tools/run-86box.ps1 -Seconds $sec -Machine $m -Mem $mem -Nvr "$B\m8\def-nofd.nvr" -Disk "$(cygpath -w $PWD/$T/$l.img)" 2>&1 | head -2
cp build/86box-neat/run/shot.png $T/$l.png
python tools/fatput.py get build/86box-neat/run/disk.img ATLTEST.LOG $T/$l.LOG 2>&1 | tail -1
cat $T/$l.LOG
