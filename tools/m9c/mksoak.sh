#!/bin/bash
# SPDX-License-Identifier: MIT
# usage: mksoak.sh <out.img> <base.img> <FasterModeSwitch 0|1> -> stage image: DOSX/KRNL286 start, WIN.INI run= WINVER + six DOS-box batch files that log to C:\SOAK.LOG
cd /d/Development/Atlas286-universal
out=$1; base=$2; fms=$3; W=results/m9c/work
A='@ECHO OFF|SET windir=C:\WINDOWS|PATH=C:\WINDOWS;C:\|SET TEMP=C:\WINDOWS\TEMP|CD \WINDOWS|DEL C:\SOAK.LOG|C:\WINDOWS\SYSTEM\DOSX.EXE KRNL286'
args=(); for i in 1 2 3 4 5 6; do args+=(--put "S$i.BAT=$W/S$i.BAT"); done
python tools/m9c/mkhd.py "$out" "$base" --text "AUTOEXEC.BAT=$A" --text "CONFIG.SYS=DEVICE=C:\HIMEM.SYS|DOS=HIGH|FILES=30|BUFFERS=10" --put SHUTCNT.COM=$W/SHUTCNT.COM "${args[@]}" | tail -1
python tools/m9c/mkwinini.py "$out" WIN.INI windows run 'winver.exe C:\S1.BAT C:\S2.BAT C:\S3.BAT C:\S4.BAT C:\S5.BAT C:\S6.BAT'
python tools/m9c/mkwinini.py "$out" SYSTEM.INI standard FasterModeSwitch $fms
