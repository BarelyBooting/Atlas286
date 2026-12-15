#!/bin/bash
# SPDX-License-Identifier: MIT
# usage: run1.sh <machine> <label> <memKB> <seconds> <hd.img> [extra run-86box.ps1 args...] -> results/m9c/shot-<label>.png ; the finished disk copy stays at build/86box-neat/run/disk.img until the next run (86Box-only evidence)
cd /d/Development/Atlas286-universal
m=$1; l=$2; mem=$3; sec=$4; img=$5; shift 5
B='<repo>\build'
powershell -ExecutionPolicy Bypass -File tools/run-86box.ps1 -Seconds $sec -Machine $m -Mem $mem -Nvr "$B\m8\def-nofd.nvr" -Disk "$(cygpath -w $PWD/$img)" "$@" 2>&1 | head -3
cp build/86box-neat/run/shot.png results/m9c/shot-$l.png
