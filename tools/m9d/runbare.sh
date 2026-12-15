#!/bin/bash
# SPDX-License-Identifier: MIT
# M9d: boot 86Box with NO hard disk (the POST screen stays visible) and a given CMOS image; screenshot to build/m9d/<label>.png. 86Box-only evidence.
# usage: [ATLAS_ROOT=...] runbare.sh <machine> <label> <memKB> <seconds> <nvr file, relative to the repo or absolute> [extra args for run-86box.ps1]
R=${ATLAS_ROOT:-/d/Development/Atlas286-universal}
MAIN=/d/Development/Atlas286-universal
m=$1; l=$2; mem=$3; sec=$4; nvr=$5; shift 5
cd $MAIN
mkdir -p build/m9d
cd $R
powershell -ExecutionPolicy Bypass -File tools/run-86box.ps1 -Seconds $sec -Machine $m -Mem $mem -Nvr "$(cygpath -w $MAIN/$nvr)" "$@" 2>&1 | tail -1
cp $R/build/86box-neat/run/shot.png $MAIN/build/m9d/$l.png
