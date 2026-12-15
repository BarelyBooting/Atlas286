#!/bin/bash
# SPDX-License-Identifier: MIT
# A4: KEYFEED (branch tool/keyfeed, binary read from its worktree, never modified) in 86Box, two delivery paths, to show which one reaches INT 16h THROUGH INT 09h. 86Box-only evidence.
# usage: runa4.sh <machine pb286|ami286> <label> <memKB> <seconds> <kind: words-hw | words-buf | cad-hw | cad-buf>
#   words-*: KEYFEED sends the keys of tools/benchkit/a4/a4-<mode>.key, KEYLOG.COM writes the INT 16h AH=10h words      -> build/benchkit/test/<label>.TXT
#   cad-*:   KEYFEED sends Ctrl-Alt-Del; first boot sets C:\CAD.FLG, after a reset the flag exists and CAD.TXT = RESET-SEEN; else KEYLOG gives up (60 s) and CAD.TXT = NORESET -> build/benchkit/test/<label>.CAD.TXT
cd "$(dirname "$0")/../.."   # the tree this script lives in (a worktree runs its own ROM, images and run directory)
m=$1; l=$2; mem=$3; sec=$4; kind=$5
T=build/benchkit/test; mkdir -p $T
KF=${KEYFEED_COM:-tools/keyfeed/KEYFEED.COM}   # 2026-10-25: was the retired keyfeed worktree's copy; now this tree's tracked binary (tool/keyfeed merged)
[ -f "$KF" ] || { echo "COULD-NOT-RUN: KEYFEED.COM not found at $KF"; exit 2; }
mode=${kind#*-}
case $kind in
  words-hw)  key=tools/benchkit/a4/a4-hw.key; auto='@ECHO OFF\r\nPATH C:\;C:\DOS\r\nKEYFEED C:\A4.KEY\r\nKEYLOG 24\r\n';;
  words-buf) key=tools/benchkit/a4/a4-buf.key; auto='@ECHO OFF\r\nPATH C:\;C:\DOS\r\nKEYFEED C:\A4.KEY\r\nKEYLOG 3\r\n';;
  cad-hw|cad-buf) key=tools/benchkit/a4/a4-cad-$mode.key; auto='@ECHO OFF\r\nPATH C:\;C:\DOS\r\nIF EXIST C:\CAD.FLG GOTO AFTER\r\nECHO 1 > C:\CAD.FLG\r\nKEYFEED C:\A4.KEY\r\nKEYLOG 1\r\nECHO NORESET > C:\CAD.TXT\r\nGOTO END\r\n:AFTER\r\nECHO RESET-SEEN > C:\CAD.TXT\r\n:END\r\n';;
  *) echo "bad kind $kind"; exit 2;;
esac
printf "$auto" > $T/$l-auto.bat
printf 'DEVICE=C:\HIMEM.SYS\r\nDOS=HIGH\r\nFILES=30\r\nBUFFERS=10\r\nSTACKS=9,256\r\n' > $T/$l-config.sys
python tools/m9c/mkhd.py $T/$l.img build/m9b/him/rig-himem.img --put "AUTOEXEC.BAT=$T/$l-auto.bat" --put "CONFIG.SYS=$T/$l-config.sys" --put "KEYFEED.COM=$KF" --put "A4.KEY=$key" --put "KEYLOG.COM=tools/benchkit/KEYLOG.COM" | tail -1
B="$(cygpath -w "$PWD")\build"
powershell -ExecutionPolicy Bypass -File tools/run-86box.ps1 -Seconds $sec -Machine $m -Mem $mem -Nvr "$B\m8\def-nofd.nvr" -Disk "$(cygpath -w $PWD/$T/$l.img)" 2>&1 | head -2
cp build/86box-neat/run/shot.png $T/$l.png
case $kind in
  words-*) python tools/fatput.py get build/86box-neat/run/disk.img KEYLOG.TXT $T/$l.TXT 2>&1 | tail -1; python tools/fatput.py get build/86box-neat/run/disk.img KEYFEED.LOG $T/$l.KEYFEED.LOG 2>&1 | tail -1; cat $T/$l.TXT;;
  cad-*)   python tools/fatput.py get build/86box-neat/run/disk.img CAD.TXT $T/$l.CAD.TXT 2>&1 | tail -1; cat $T/$l.CAD.TXT;;
esac
