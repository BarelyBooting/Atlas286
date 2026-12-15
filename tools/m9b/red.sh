#!/bin/bash
# SPDX-License-Identifier: MIT
# 86Box RED runs (86Box-only evidence): a BIOS built with a deliberate bug must FAIL the matching check. Restores clean builds at the end.
cd /d/Development/Atlas286-universal
python tools/m9b/mkimg.py >/dev/null
for d in BUG_287_NO_EOI BUG_A20_LEFT_ON BUG_A20_NO_HANDSHAKE; do
  ATLAS_NASM_DEFS="-D$d" python tools/build.py boards/pb686 | tail -1
  tools/m9b/run1.sh pb286 red-$d 2048 25 m9b-test.img -Fpu 287 >/dev/null
done
python tools/build.py boards/86box-neat | tail -1
python tools/build.py boards/pb686 | tail -1
echo REDDONE
