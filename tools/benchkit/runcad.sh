#!/bin/bash
# SPDX-License-Identifier: MIT
# F1 E evidence: Ctrl-Alt-Del injected through the 8042 (F1TEST /C) resets the machine through the BIOS's INT 09h chord. AUTOEXEC.BAT: first boot sets C:\CAD.FLG and runs F1TEST /C; after the reset the flag exists
# and CAD.TXT gets "RESET-SEEN"; if no reset happened CAD.TXT gets "NORESET". usage: runcad.sh <machine> <label> <memKB> <seconds>   -> build/benchkit/test/<label>.CAD.TXT, .png
cd "$(dirname "$0")/../.."   # the tree this script lives in (a worktree runs its own ROM, images and run directory)
m=$1; l=$2; mem=$3; sec=$4
T=build/benchkit/test; mkdir -p $T
printf '@ECHO OFF\r\nIF EXIST C:\CAD.FLG GOTO AFTER\r\nECHO 1 > C:\CAD.FLG\r\nF1TEST /C\r\nECHO NORESET > C:\CAD.TXT\r\nGOTO END\r\n:AFTER\r\nECHO RESET-SEEN > C:\CAD.TXT\r\n:END\r\n' > $T/cad-auto.bat
printf 'DEVICE=C:\HIMEM.SYS\r\nDOS=HIGH\r\nFILES=30\r\nBUFFERS=10\r\nSTACKS=9,256\r\n' > $T/kf-config.sys
python tools/m9c/mkhd.py $T/$l.img build/m9b/him/rig-himem.img --put "AUTOEXEC.BAT=$T/cad-auto.bat" --put "CONFIG.SYS=$T/kf-config.sys" --put "F1TEST.COM=tools/benchkit/F1TEST.COM" | tail -1
B="$(cygpath -w "$PWD")\build"
powershell -ExecutionPolicy Bypass -File tools/run-86box.ps1 -Seconds $sec -Machine $m -Mem $mem -Nvr "$B\m8\def-nofd.nvr" -Disk "$(cygpath -w $PWD/$T/$l.img)" 2>&1 | head -2
cp build/86box-neat/run/shot.png $T/$l.png
python tools/fatput.py get build/86box-neat/run/disk.img CAD.TXT $T/$l.CAD.TXT 2>&1 | tail -1
cat $T/$l.CAD.TXT
