#!/bin/bash
# SPDX-License-Identifier: MIT
# M9e F8: run one FORMAT / write / read-back / compare scenario in 86Box (86Box-only evidence). Media of the owner's are COPIES under build/m9e, never committed.
# usage: fmt86.sh <machine ami286|pb286> <label> <seconds> <drive A|B> <blank image under build/m9e (a 144|720|120|360 .img)> <FORMAT switches, e.g. "/F:720" or "">
# builds a DOS 6.22 test disk whose AUTOEXEC.BAT runs: FORMAT x: /U /AUTOTEST, CHKDSK, copy a 20 KB and a 264 KB file to the new disk and back, FCMP both, DIR; log C:\FMT.LOG
# result: build/m9e/<label>.png, <label>.FMT.LOG, <label>.floppy.img (the floppy after the run). Drive B needs the NVR with B = 1.2 MB (build/m6/a144b12.nvr, A = 1.44 MB).
cd "$(dirname "$0")/../.."   # the tree this script lives in (a worktree runs its own ROM, images and run directory)
m=$1; l=$2; sec=$3; drv=$4; img=$5; sw=$6
T=build/m9e
B="$(cygpath -w "$PWD")\build"
auto="@ECHO OFF|ECHO ---- FORMAT $drv: $sw > C:\\FMT.LOG|${FMTCMD:-FORMAT $drv: /U /AUTOTEST $sw} >> C:\\FMT.LOG|IF ERRORLEVEL 1 ECHO FORMAT-ERRORLEVEL-NONZERO >> C:\\FMT.LOG|CHKDSK $drv: >> C:\\FMT.LOG|COPY C:\\ATLTEST.COM $drv:\\T1.COM >> C:\\FMT.LOG|COPY C:\\T2SRC.EXE $drv:\\T2.EXE >> C:\\FMT.LOG|COPY $drv:\\T1.COM C:\\T1.COM >> C:\\FMT.LOG|COPY $drv:\\T2.EXE C:\\T2.EXE >> C:\\FMT.LOG|FCMP C:\\ATLTEST.COM C:\\T1.COM >> C:\\FMT.LOG|FCMP C:\\T2SRC.EXE C:\\T2.EXE >> C:\\FMT.LOG|DIR $drv: >> C:\\FMT.LOG|ECHO ---- END >> C:\\FMT.LOG"
nvr="$B\m6\a144.nvr"
fl=(-Floppy "$B\\m9e\\$(basename $img)")
if [ "$drv" = B ]; then nvr="$B\m6\a144b12.nvr"; fl=(-Floppy2 "$B\\m9e\\$(basename $img)"); fi
# the 264 KB second file: generated here (seeded, the same bytes every run), so the round trip needs no file of the rig image (2026-12-15)
rm -f $T/T2SRC.EXE; python -c "import random,sys; open(sys.argv[1],'wb').write(random.Random(286).randbytes(264712))" $T/T2SRC.EXE || exit 3
python tools/m9c/mkhd.py $T/$l.hd.img build/m9b/him/rig-himem.img --text "CONFIG.SYS=FILES=30|BUFFERS=10" --text "AUTOEXEC.BAT=$auto" --put "FORMAT.COM=$T/FORMAT.COM" --put "RESP.TXT=$T/RESP.TXT" --put "CHKDSK.EXE=$T/CHKDSK.EXE" --put "FCMP.COM=$T/FCMP.COM" --put "ATLTEST.COM=tools/benchkit/ATLTEST.COM" --put "T2SRC.EXE=$T/T2SRC.EXE" | tail -1
# a 144 NVR already has A = 1.44 MB; drive B tests use a144b12
powershell -ExecutionPolicy Bypass -File tools/run-86box.ps1 -Seconds $sec -Machine $m -Mem 4096 -Nvr "$nvr" -Disk "$(cygpath -w $PWD/$T/$l.hd.img)" "${fl[@]}" 2>&1 | head -2
cp build/86box-neat/run/shot.png $T/$l.png
python tools/fatput.py get build/86box-neat/run/disk.img FMT.LOG $T/$l.FMT.LOG 2>&1 | tail -1
if [ "$drv" = B ]; then cp build/86box-neat/run/fd1.img $T/$l.floppy.img; else cp build/86box-neat/run/fd0.img $T/$l.floppy.img; fi
cat $T/$l.FMT.LOG | tr -d '\r' | grep -v '^$' | head -60
