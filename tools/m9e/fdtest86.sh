#!/bin/bash
# SPDX-License-Identifier: MIT
# M9e F8: run FDTEST.COM (the direct INT 13h exerciser) against a blank floppy in 86Box. 86Box-only evidence.
# usage: fdtest86.sh <machine> <label> <seconds> <drive A|B> <image under build/m9e> [FDTEST options, e.g. "/N" or "/M"]   (M9f: options)
cd /d/Development/Atlas286-universal
m=$1; l=$2; sec=$3; drv=$4; img=$5; opt=$6
T=build/m9e
B='<repo>\build'
nvr='<repo>\build\m6\a144.nvr'
fl=(-Floppy "$B\\m9e\\$img")
if [ "$drv" = B ]; then nvr='<repo>\build\m6\a144b12.nvr'; fl=(-Floppy2 "$B\\m9e\\$img"); fi
printf 'Y' > $T/YES.TXT
python tools/m9c/mkhd.py $T/$l.hd.img build/m9b/him/rig-himem.img --text "CONFIG.SYS=FILES=30|BUFFERS=10" --text "AUTOEXEC.BAT=@ECHO OFF|FDTEST $drv $opt < C:\\YES.TXT > C:\\FDOUT.TXT|ECHO done > C:\\DONE.TXT" --put "FDTEST.COM=build/benchkit/CF/FDTEST.COM" --put "YES.TXT=$T/YES.TXT" | tail -1
powershell -ExecutionPolicy Bypass -File tools/run-86box.ps1 -Seconds $sec -Machine $m -Mem 4096 -Nvr "$nvr" -Disk "$(cygpath -w $PWD/$T/$l.hd.img)" "${fl[@]}" 2>&1 | head -2
cp build/86box-neat/run/shot.png $T/$l.png
python tools/fatput.py get build/86box-neat/run/disk.img FDTEST.LOG $T/$l.FDTEST.LOG 2>&1 | tail -1
tr -d '\r' < $T/$l.FDTEST.LOG | head -80
