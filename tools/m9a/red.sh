#!/bin/bash
# SPDX-License-Identifier: MIT
# 86Box RED runs: a BIOS built with a deliberate bug must FAIL the matching 86Box check. Restores the clean build at the end.
# M14 (2026-10-11, A3): BUG_REINIT_PIC_ON_05 now lives on the M13 path only, so it gets -DM14_NO_G2 beside it. boot.asm's 05h trips now move the
# bases to 20h/28h first and require all-masked on return, own masks restored and IRQ0 on vector 08h: -DM14_NO_G2 alone is their RED (0/5 trips).
cd /d/Development/Atlas286-universal
for d in BUG_EOI_ON_0A BUG_REINIT_PIC_ON_05 BUG_87_NO_A20_RESTORE; do
  ATLAS_NASM_DEFS="-D$d$( [ $d = BUG_REINIT_PIC_ON_05 ] && echo ' -DM14_NO_G2' )" python tools/build.py boards/pb686 | tail -1
  tools/m9a/run1.sh pb286 red-$d 2048 40
done
python tools/build.py boards/86box-neat | tail -1
python tools/build.py boards/pb686 | tail -1
echo REDDONE
