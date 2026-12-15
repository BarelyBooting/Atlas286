# SPDX-License-Identifier: MIT
"""M5b: INT 41h/46h fixed-disk tables, floppy 'no drive' answers. Usage: python tests/test_m5b.py [-DBUG_NOHDTAB]  (RED: that build leaves INT 41h at 0000:0000); also -DBUG_FLOPCLR (AH=80h, CF clear) and -DBUG_FLOPSET (AH=0, CF set), both must fail"""
import sys; sys.path.insert(0, 'tests')
from harness import *
from priv import P, PH, PRIV_SEG
fails = 0
def check(name, ok, msg=''):
    global fails
    fails += not ok
    print('PASS' if ok else 'FAIL', name, '|', msg)
img, syms = build(tuple(sys.argv[1:]), board='pb686')
c = cmos_default(); c[0x14] = 0x41; fix_sums(c)          # CMOS equipment byte claims a floppy
m = Machine(img, syms, c, ram_kb=640)
m.boot(0xF0000 + syms['post_setup_hook'])
v = lambda n: (int.from_bytes(m.mem(n * 4, 2), 'little'), int.from_bytes(m.mem(n * 4 + 2, 2), 'little'))
check('H1 POST sets INT 41h and INT 46h (no disk present)', v(0x41)[1] == PRIV_SEG and v(0x41)[0] == P['T41'] and v(0x46)[1] == 0xF000 and v(0x41)[0] != v(0x46)[0], f'41h={v(0x41)} 46h={v(0x46)}')   # M9d: INT 46h = a table of zeros in ROM, INT 41h in the BDA private range
# geometry 1000 cyl, 12 heads, 33 spt (>8 heads); fill the scratch the way hd_init does, then rebuild the tables
for cyl, hds, spt in ((1000, 12, 33), (500, 4, 17)):
    m.uc.mem_write(PH('G_CYL'), cyl.to_bytes(2, 'little') + hds.to_bytes(2, 'little') + bytes([spt]))
    m.call('hd_tables')
    off, seg = v(0x41)
    t = m.mem((seg << 4) + off, 16)
    ok = (t[0] | t[1] << 8) == cyl and t[2] == hds and (t[5] | t[6] << 8) == 0xFFFF and bool(t[8] & 8) == (hds > 8) and (t[12] | t[13] << 8) == cyl and t[14] == spt
    check(f'H2 INT 41h table {cyl}/{hds}/{spt}', ok and seg == PRIV_SEG, t.hex())
off, seg = v(0x46)
check('H3 INT 46h table (no drive 1) is all zero', m.mem((seg << 4) + off, 16) == bytes(16), m.mem((seg << 4) + off, 16).hex())
r = m.int(0x13, ax=0x1500, dx=0)
check('F1 INT 13h AH=15h DL=0: AH=0 (no such drive), CF clear', r['ax'] >> 8 == 0 and not r['fl'] & 1, f"{r['ax']:04X} fl={r['fl']:X}")
for ah in (0x00, 0x02, 0x08):
    r = m.int(0x13, ax=ah << 8 | 1, dx=0x0001, cx=1, bx=0x7C00)
    check(f'F2 INT 13h AH={ah:02X} DL=1: fails with AH=80h, CF set', r['ax'] >> 8 == 0x80 and bool(r['fl'] & 1), f"{r['ax']:04X} fl={r['fl']:X}")
check('F3 equipment word has no floppy bits although CMOS 14h says so', int.from_bytes(m.mem(0x410, 2), 'little') & 0xC1 == 0, hex(int.from_bytes(m.mem(0x410, 2), 'little')))
sys.exit(1 if fails else 0)
