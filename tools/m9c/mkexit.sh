#!/bin/bash
# SPDX-License-Identifier: MIT
# usage: mkexit.sh <out.img> <base.img> <FasterModeSwitch 0|1|-> [extra WIN.INI run= programs] -> stage: DOSX/KRNL286 start (WIN.COM bypass, see docs/M9c.md), WIN.INI run= EXITWIN.EXE (ends Windows by itself), then SHUTCNT writes C:\CNT.TXT
cd /d/Development/Atlas286-universal
out=$1; base=$2; fms=$3; W=results/m9c/work
A='@ECHO OFF|SET windir=C:\WINDOWS|PATH=C:\WINDOWS;C:\|SET TEMP=C:\WINDOWS\TEMP|CD \WINDOWS|DEL C:\CNT.TXT|C:\WINDOWS\SYSTEM\DOSX.EXE KRNL286|C:\SHUTCNT.COM>C:\CNT.TXT|ECHO BACK IN DOS'
python tools/m9c/mkhd.py "$out" "$base" --text "AUTOEXEC.BAT=$A" --text "CONFIG.SYS=DEVICE=C:\HIMEM.SYS|DOS=HIGH|FILES=30|BUFFERS=10" --put SHUTCNT.COM=$W/SHUTCNT.COM --put EXITWIN.EXE=$W/EXITWIN.EXE | tail -1
python tools/m9c/mkwinini.py "$out" WIN.INI windows run 'C:\EXITWIN.EXE' 2>/dev/null
[ "$fms" != "-" ] && python tools/m9c/mkwinini.py "$out" SYSTEM.INI standard FasterModeSwitch $fms 2>/dev/null
exit 0
