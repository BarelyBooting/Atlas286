#!/bin/bash
# SPDX-License-Identifier: MIT
# usage: run86.sh <label> <memKB> <vm-seconds> <himem 0|1> <MEMSOAK.COM path> [MEMSOAK args...]
# Builds a DOS 6.22 test disk (copy of build/m9b/him/rig-himem.img) whose AUTOEXEC.BAT runs MEMSOAK with the arguments and records its ERRORLEVEL, boots the
# ami286 (86box-neat image, 86Box NEAT board; MEMSOAK_MACHINE overrides) machine in 86Box (tools/run-86box.ps1, the same rig as tools/benchkit/run86.sh) and pulls MSR.TXT and EL.TXT out: build/memsoak/<label>.MSR / .EL / .png
# (86Box-only evidence).  Takes <private work folder> while 86Box runs (refuses if it exists) and releases it afterwards.  (2026-10-25: it was
# <repo>\86box.lock, inside a worktree the CUSTODIAN hand-off retired; the lock now sits beside the runner's heavy.lock.)
# D231 item 5: Git's /usr/bin first on PATH.  Started from PowerShell (the premerge), bash inherits a Windows PATH without it: date, rm, cp, cat, mkdir and
# cygpath were missing, the guest's files never came back, and the lock this script writes was never removed (every later run then refused at once).
[ "$MEMSOAK_BUG" = nopath ] || export PATH="/usr/bin:$PATH"      # MEMSOAK_BUG=nopath: RED fixture for tests/test_m14_memsoak.py P1
for c in dirname date rm cp cat mkdir cygpath python powershell; do
  command -v $c >/dev/null 2>&1 || { echo "COULD-NOT-RUN: $c not found on PATH (preflight, before the lock is taken)"; exit 2; }
done
[ -n "$MEMSOAK_PREFLIGHT_ONLY" ] && { echo "memsoak run86 preflight ok"; exit 0; }
cd "$(dirname "$0")/../.."   # the tree this script lives in
l=$1; mem=$2; sec=$3; him=$4; com=$5; shift 5
LOCK=${MEMSOAK_LOCK:-${TMPDIR:-/tmp}/atlas286-memsoak-86box.lock}
T=build/memsoak
mkdir -p $T
cfg='FILES=30|BUFFERS=10|STACKS=9,256'
[ "$him" = 1 ] && cfg='DEVICE=C:\HIMEM.SYS|DOS=HIGH|FILES=30|BUFFERS=10|STACKS=9,256'
bat="@ECHO OFF|MEMSOAK $* C:\MSR.TXT|IF ERRORLEVEL 9 GOTO E9|IF ERRORLEVEL 5 GOTO EX|IF ERRORLEVEL 4 GOTO E4|IF ERRORLEVEL 3 GOTO E3|IF ERRORLEVEL 2 GOTO E2|IF ERRORLEVEL 1 GOTO E1|ECHO EL=0>C:\EL.TXT|GOTO DONE|:E1|ECHO EL=1>C:\EL.TXT|GOTO DONE|:E2|ECHO EL=2>C:\EL.TXT|GOTO DONE|:E3|ECHO EL=3>C:\EL.TXT|GOTO DONE|:E4|ECHO EL=4>C:\EL.TXT|GOTO DONE|:EX|ECHO EL=5-8>C:\EL.TXT|GOTO DONE|:E9|ECHO EL=9>C:\EL.TXT|:DONE|ECHO DONE>C:\DONE.TXT"   # no redirection on an IF line: DOS applies it (truncating the file) even when the condition is false
python tools/m9c/mkhd.py $T/$l.img build/m9b/him/rig-himem.img --text "AUTOEXEC.BAT=$bat" --text "CONFIG.SYS=$cfg" --put "MEMSOAK.COM=$com" ${MEMSOAK_PRESEED:+--text "MSR.TXT=PRESEED LINE|"} | tail -1
if [ -e "$LOCK" ]; then echo "COULD-NOT-RUN: $LOCK exists (another 86Box session)"; exit 2; fi
echo "memsoak run86 $l $(date -Is)" > "$LOCK"
trap 'rm -f "$LOCK"' EXIT
python tools/m9c/mknvr.py build/m8/def-nofd.nvr $T/$l.nvr $((mem - 1024)) | tail -1   # CMOS extended memory = VM memory - 1 MB, so INT 15h AH=88h reports it
powershell -ExecutionPolicy Bypass -File tools/run-86box.ps1 -Seconds $sec -Machine ${MEMSOAK_MACHINE:-ami286} -Mem $mem -Nvr "$(cygpath -w $PWD/$T/$l.nvr)" -Disk "$(cygpath -w $PWD/$T/$l.img)" 2>&1 | head -2
cp build/86box-neat/run/shot.png $T/$l.png
rm -f $T/$l.MSR $T/$l.EL $T/$l.DONE
python tools/fatput.py get build/86box-neat/run/disk.img MSR.TXT $T/$l.MSR 2>&1 | tail -1
python tools/fatput.py get build/86box-neat/run/disk.img EL.TXT $T/$l.EL 2>&1 | tail -1
python tools/fatput.py get build/86box-neat/run/disk.img DONE.TXT $T/$l.DONE 2>&1 | tail -1
echo "--- MSR"; cat $T/$l.MSR 2>/dev/null; echo "--- EL"; cat $T/$l.EL 2>/dev/null
