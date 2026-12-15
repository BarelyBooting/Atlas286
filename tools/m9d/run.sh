#!/bin/bash
# SPDX-License-Identifier: MIT
# M9d: boot a DOS 6.22 test disk (a COPY of build/m9b/him/rig-himem.img plus what you add) in 86Box and pull a screenshot and files out. 86Box-only evidence.
# usage: [ATLAS_ROOT=<tree whose tools/run-86box.ps1 and build/ images are used>] run.sh <machine pb286|ami286> <label> <memKB> <seconds> <config.sys lines, | separated> <autoexec.bat lines, | separated> [--put DEST=HOSTFILE]... [--get NAME]... [-- extra args for run-86box.ps1]
# Result: build/m9d/<label>.png, build/m9d/<label>.img (the disk after the run), files fetched with --get as build/m9d/<label>.<NAME>
R=${ATLAS_ROOT:-$(cd "$(dirname "$0")/../.." && pwd)}   # default: the tree this script lives in
MAIN=$(cd "$(dirname "$0")/../.." && pwd)
cd $MAIN
m=$1; l=$2; mem=$3; sec=$4; cfg=$5; auto=$6; shift 6
T=build/m9d
mkdir -p $T
puts=(); gets=(); extra=()
while [ $# -gt 0 ]; do
  case "$1" in
    --put) puts+=(--put "$2"); shift 2;;
    --get) gets+=("$2"); shift 2;;
    --) shift; extra=("$@"); break;;
    *) shift;;
  esac
done
if [ -n "$IMG" ]; then cp "$IMG" $T/$l.img; else python tools/m9c/mkhd.py $T/$l.img ${BASE:-build/m9b/him/rig-himem.img} --text "CONFIG.SYS=$cfg" --text "AUTOEXEC.BAT=$auto" "${puts[@]}" | tail -1; fi   # IMG=<ready-made stage image> skips the build
B="$(cygpath -w "$MAIN")\build"
cd $R
powershell -ExecutionPolicy Bypass -File tools/run-86box.ps1 -Seconds $sec -Machine $m -Mem $mem -Nvr "${NVR:-$B\m8\def-nofd.nvr}" -Disk "$(cygpath -w $MAIN/$T/$l.img)" "${extra[@]}" 2>&1 | head -2
cp $R/build/86box-neat/run/shot.png $MAIN/$T/$l.png
cd $MAIN
for n in "${gets[@]}"; do python tools/fatput.py get $R/build/86box-neat/run/disk.img $n $T/$l.$n 2>&1 | tail -1; done
cp $R/build/86box-neat/run/disk.img $T/$l.after.img
