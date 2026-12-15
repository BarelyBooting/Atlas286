#!/bin/bash
# SPDX-License-Identifier: MIT
# usage: run1.sh <machine> <img> <cmos> <fdtype> <label>
cd /d/Development/Atlas286-universal/build/m6b
powershell -ExecutionPolicy Bypass -File ../../tools/run-86box.ps1 -Seconds 28 -Machine $1 -Floppy "$PWD/$2" -Nvr "$PWD/$3" -FloppyType $4 2>&1 | tail -2
cp ../86box-neat/run/shot.png shots-$5.png
