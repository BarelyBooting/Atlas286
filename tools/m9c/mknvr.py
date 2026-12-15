#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""Copy an NVR image and set CMOS extended memory (30h/31h, KB) and the 10h-2Dh checksum (2Eh/2Fh): python tools/m9c/mknvr.py IN OUT EXT_KB"""
import sys
b = bytearray(open(sys.argv[1], 'rb').read()); kb = int(sys.argv[3])
b[0x30], b[0x31] = kb & 255, kb >> 8
b[0x17], b[0x18] = kb & 255, kb >> 8          # INT 15h/88h copy
s = sum(b[0x10:0x2E]); b[0x2E], b[0x2F] = s >> 8 & 255, s & 255
open(sys.argv[2], 'wb').write(b)
