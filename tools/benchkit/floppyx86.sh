#!/bin/bash
# SPDX-License-Identifier: MIT
# Cross-machine floppy kit: run FDTEST.COM /V or /W against a floppy IMAGE in 86Box (pb286 = our build\pb686 BIOS).  86Box-only evidence; the image given is COPIED, never modified.
# usage: floppyx86.sh <label> <seconds> <"/V"|"/W"> <floppy image> [machine pb286|ami286]
# outputs under build/floppyx: <label>.hd.img  <label>.FDTEST.LOG  <label>.FDOUT.TXT  <label>.floppy.img (the floppy as 86Box left it)  <label>.png
cd /d/Development/Atlas286-universal
l=$1; sec=$2; opt=$3; fimg=$4; m=${5:-pb286}
T=build/floppyx
mkdir -p $T
printf 'Y' > $T/YES.TXT
python tools/m9c/mkhd.py $T/$l.hd.img build/m9b/him/rig-himem.img --text "CONFIG.SYS=FILES=30|BUFFERS=10" --text "AUTOEXEC.BAT=@ECHO OFF|FDTEST A $opt < C:\\YES.TXT > C:\\FDOUT.TXT|ECHO done > C:\\DONE.TXT" --put "FDTEST.COM=build/benchkit/CF/FDTEST.COM" --put "YES.TXT=$T/YES.TXT" | tail -1
powershell -ExecutionPolicy Bypass -File tools/run-86box.ps1 -Seconds $sec -Machine $m -Mem 4096 -Nvr "<repo>\\build\\m6\\a144.nvr" -Disk "$(cygpath -w $PWD/$T/$l.hd.img)" -Floppy "$(cygpath -w $PWD/$fimg)" 2>&1 | head -2
cp build/86box-neat/run/shot.png $T/$l.png
cp build/86box-neat/run/fd0.img $T/$l.floppy.img
python tools/fatput.py get build/86box-neat/run/disk.img FDTEST.LOG $T/$l.FDTEST.LOG 2>&1 | tail -1
python tools/fatput.py get build/86box-neat/run/disk.img FDOUT.TXT $T/$l.FDOUT.TXT 2>&1 | tail -1
python tools/fatput.py ls build/86box-neat/run/disk.img 2>&1 | grep -i -E "DONE|FDOUT|FDTEST" | head
