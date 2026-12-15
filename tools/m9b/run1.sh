#!/bin/bash
# SPDX-License-Identifier: MIT
# usage: [NVR=<128-byte cmos image>] run1.sh <machine> <label> <memKB> <seconds> <image> [extra run-86box.ps1 args...] -> build/m9b/shot-<label>.png (86Box-only evidence)
cd "$(dirname "$0")/../../build/m9b"   # the tree this script lives in
m=$1; l=$2; mem=$3; sec=$4; img=$5; shift 5
B="$(cygpath -w "$PWD/..")"
N="${NVR:-$B\\m8\\def-fd144.nvr}"
powershell -ExecutionPolicy Bypass -File ../../tools/run-86box.ps1 -Seconds $sec -Machine $m -Mem $mem -Nvr "$N" -Floppy "$B\m9b\\$img" -FloppyType 35_2hd "$@" 2>&1 | head -6
cp ../86box-neat/run/shot.png shot-$l.png
