# SPDX-License-Identifier: MIT
"""M6 floppy: the parts that need no FDC (types from CMOS 10h, params/type/set-media, equipment word, INT 1Eh, no-drive answers).
The FDC path itself (reset/read/write/verify/media detect) is exercised only in 86Box (docs/M6.md). RED: -DBUG_FDSWAP (A/B nibbles swapped)."""
import sys; sys.path.insert(0, 'tests')
from harness import *
fails = 0
def check(name, ok, msg=''):
    global fails
    fails += not ok
    print('PASS' if ok else 'FAIL', name, '|', msg)
img, syms = build(tuple(sys.argv[1:]), board='pb686')
def machine(c10):
    c = cmos_default(); c[0x10] = c10; fix_sums(c)
    m = Machine(img, syms, c, ram_kb=640)
    m.boot(0xF0000 + syms['post_setup_hook'])
    return m
m = machine(0x42)                                    # A: 1.44 MB, B: 1.2 MB (what the PB686 keeps in its CMOS)
r = m.int(0x13, ax=0x0800, dx=0x0000)
check('D1 AH=08 drive A: type 4, 80 cyl, 18 spt, 2 heads, 2 drives, CF clear',
      r['ax'] >> 8 == 0 and r['bx'] & 255 == 4 and r['cx'] == (79 << 8 | 18) and r['dx'] == 0x0102 and not r['fl'] & 1, f"{r['ax']:04X} {r['bx']:04X} {r['cx']:04X} {r['dx']:04X} fl={r['fl']:X}")
r = m.int(0x13, ax=0x0800, dx=0x0001)
check('D2 AH=08 drive B: type 2, 80 cyl, 15 spt', r['bx'] & 255 == 2 and r['cx'] == (79 << 8 | 15) and r['dx'] & 255 == 2, f"{r['bx']:04X} {r['cx']:04X} {r['dx']:04X}")
r = m.int(0x13, ax=0x1500, dx=0x0000)
check('D3 AH=15 type with change line (AH=2), CF clear', r['ax'] >> 8 == 2 and not r['fl'] & 1, f"{r['ax']:04X}")
r = m.int(0x13, ax=0x1704, dx=0x0000)
check('D4 AH=17 set DASD type 4 on a 1.44 drive: ok, media established', r['ax'] >> 8 == 0 and not r['fl'] & 1 and m.mem(0x490, 1)[0] & 0x10, f"{r['ax']:04X} 40:90={m.mem(0x490,1)[0]:02X}")
r = m.int(0x13, ax=0x1801, dx=0x0000)
r = m.int(0x13, ax=0x1800, cx=(79 << 8 | 18), dx=0x0000)
check('D5 AH=18 set media 80/18 on a 1.44 drive: ok; 80/15 (1.2 MB) refused with AH=0Ch CF set',
      r['ax'] >> 8 == 0 and not r['fl'] & 1 and m.int(0x13, ax=0x1800, cx=(79 << 8 | 15), dx=0)['ax'] >> 8 == 0x0C, f"{r['ax']:04X}")
check('D6 equipment word: 2 floppies (bit 0, bits 7-6 = 01)', int.from_bytes(m.mem(0x410, 2), 'little') & 0xC1 == 0x41, hex(int.from_bytes(m.mem(0x410, 2), 'little')))
check('D7 INT 1Eh points into the ROM table', int.from_bytes(m.mem(0x78, 2), 'little') != 0 and int.from_bytes(m.mem(0x7A, 2), 'little') == 0xF000, m.mem(0x78, 4).hex())
m = machine(0x00)
r = m.int(0x13, ax=0x0800, dx=0x0000)
check('D8 CMOS 10h = 0: no drive, AH=08 fails with AH=80h CF set, equipment word has no floppy', r['ax'] >> 8 == 0x80 and r['fl'] & 1 and int.from_bytes(m.mem(0x410, 2), 'little') & 0xC1 == 0, f"{r['ax']:04X}")
m = machine(0x04)                                    # only B present
r = m.int(0x13, ax=0x0800, dx=0x0000)
check('D9 only B present: drive A answers no-drive, B answers', r['ax'] >> 8 == 0x80 and m.int(0x13, ax=0x0800, dx=0x0001)['bx'] & 255 == 4, f"{r['ax']:04X}")
sys.exit(1 if fails else 0)
