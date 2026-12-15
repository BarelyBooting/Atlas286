#!/bin/bash
# SPDX-License-Identifier: MIT
# F1 E evidence with an INDEPENDENT injector: KEYFEED.COM (branch tool/keyfeed, binary read from its worktree, never modified) sends the keys of keyfeed-f1.key in MODE HW; KEYLOG.COM writes what INT 16h AH=10h returned.
# usage: runkeyfeed.sh <machine pb286|ami286> <label> <memKB> <seconds>   -> build/benchkit/test/<label>.TXT (the words) and .png; prints PASS/FAIL against the expected list
cd /d/Development/Atlas286-universal
m=$1; l=$2; mem=$3; sec=$4
T=build/benchkit/test; mkdir -p $T
KF=${KEYFEED_COM:-/d/Development/Atlas286-universal/tools/keyfeed/KEYFEED.COM}   # 2026-10-25: was the retired keyfeed worktree's copy; the tracked binary of the main checkout now
printf '@ECHO OFF\r\nPATH C:\;C:\DOS\r\nKEYFEED C:\KEYFEED.KEY\r\nKEYLOG 20\r\n' > $T/kf-auto.bat
printf 'DEVICE=C:\HIMEM.SYS\r\nDOS=HIGH\r\nFILES=30\r\nBUFFERS=10\r\nSTACKS=9,256\r\n' > $T/kf-config.sys
python tools/m9c/mkhd.py $T/$l.img build/m9b/him/rig-himem.img --put "AUTOEXEC.BAT=$T/kf-auto.bat" --put "CONFIG.SYS=$T/kf-config.sys" --put "KEYFEED.COM=$KF" --put "KEYFEED.KEY=tools/benchkit/keyfeed-f1.key" --put "KEYLOG.COM=tools/benchkit/KEYLOG.COM" | tail -1
B='<repo>\build'
powershell -ExecutionPolicy Bypass -File tools/run-86box.ps1 -Seconds $sec -Machine $m -Mem $mem -Nvr "$B\m8\def-nofd.nvr" -Disk "$(cygpath -w $PWD/$T/$l.img)" 2>&1 | head -2
cp build/86box-neat/run/shot.png $T/$l.png
python tools/fatput.py get build/86box-neat/run/disk.img KEYLOG.TXT $T/$l.TXT 2>&1 | tail -1
python tools/fatput.py get build/86box-neat/run/disk.img KEYFEED.LOG $T/$l.KEYFEED.LOG 2>&1 | tail -1
cat $T/$l.TXT
want='48E0 50E0 4BE0 4DE0 47E0 4FE0 49E0 51E0 52E0 53E0 3B00 5600 6200 7100 2100 2D18 1E61 3062 1C0D 011B'
got=$(tr -d '\r\n' < $T/$l.TXT | sed 's/ *$//')
if [ "$got" = "$want" ]; then echo "PASS keyfeed-f1 $m: 20 words as expected"; else echo "FAIL keyfeed-f1 $m: got [$got] want [$want]"; fi
