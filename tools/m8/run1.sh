#!/bin/bash
# SPDX-License-Identifier: MIT
# usage: run1.sh <machine> <label> <nvr> [extra run-86box.ps1 args...]   -> build/m8/shot-<label>.png (86Box-only evidence)
cd "$(dirname "$0")/../../build/m8"   # the tree this script lives in
m=$1; l=$2; n=$3; shift 3
powershell -ExecutionPolicy Bypass -File ../../tools/run-86box.ps1 -Seconds 30 -Machine $m -Nvr "$PWD/$n" "$@" 2>&1 | tail -2
cp ../86box-neat/run/shot.png shot-$l.png
grep -i "cdrom\|zip\|ide" ../86box-neat/run/86box.log | head -5
