#!/bin/bash
# SPDX-License-Identifier: MIT
# usage: run1.sh <machine> <label> <memKB> [seconds] [-Type keys]  -> build/m9a/shot-<label>.png (86Box-only evidence)
cd /d/Development/Atlas286-universal/build/m9a
m=$1; l=$2; mem=$3; sec=${4:-60}; shift 4
powershell -ExecutionPolicy Bypass -File ../../tools/run-86box.ps1 -Seconds $sec -Machine $m -Mem $mem -Nvr "<repo>\build\m8\def-fd144.nvr" -Floppy "<repo>\build\m9a\m9a-test.img" -FloppyType 35_2hd "$@" 2>&1 | tail -2
cp ../86box-neat/run/shot.png shot-$l.png
