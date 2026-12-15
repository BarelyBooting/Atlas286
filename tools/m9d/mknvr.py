#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""M9d: copy a 128-byte NVR image, OR bits into CMOS bytes, and refresh both Atlas checksums (10h-2Dh -> 2Eh/2Fh, 38h-3Dh -> 3Eh/3Fh, high byte first).
usage: python tools/m9d/mknvr.py IN OUT REG=HEXVALUE ...     (each REG=VALUE is OR-ed into the byte; REG and VALUE in hex), e.g.  3D=40  (Floppy seek at boot On)
Also  REG:=VALUE  replaces the byte."""
import sys
b = bytearray(open(sys.argv[1], 'rb').read())
for a in sys.argv[3:]:
    if ':=' in a:
        r, v = a.split(':=')
        b[int(r, 16)] = int(v, 16)
    else:
        r, v = a.split('=')
        b[int(r, 16)] |= int(v, 16)
s = sum(b[0x10:0x2E]); b[0x2E], b[0x2F] = s >> 8 & 255, s & 255
s = sum(b[0x38:0x3E]); b[0x3E], b[0x3F] = s >> 8 & 255, s & 255
open(sys.argv[2], 'wb').write(b)
print('wrote', sys.argv[2])
