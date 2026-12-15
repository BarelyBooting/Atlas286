#!/bin/bash
# SPDX-License-Identifier: MIT
# usage: mkstage.sh <out.img> <base.img> <autoexec text, | = newline> [config.sys text] [more mkhd args...] -> a stage image (copy of base + new AUTOEXEC.BAT/CONFIG.SYS)
cd /d/Development/Atlas286-universal
out=$1; base=$2; ae=$3; cfg=${4:-'DEVICE=C:\HIMEM.SYS|DOS=HIGH|FILES=30|BUFFERS=10|STACKS=9,256'}; shift 4 2>/dev/null || shift $#
python tools/m9c/mkhd.py "$out" "$base" --text "AUTOEXEC.BAT=$ae" --text "CONFIG.SYS=$cfg" "$@" | tail -1
