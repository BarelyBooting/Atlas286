# SPDX-License-Identifier: MIT
"""M3 POST CMOS + extended-memory probe under Unicorn (both directions on the checksum guard)."""
import sys; sys.path.insert(0, 'tests')
from harness import *
img, syms = build(('-DM17_NO_S2MARK',))      # M17 S2 (D128): after a development save 38h is A3h, an M17 expectation that tests/test_m17_s2.py owns; this suite keeps the M16 configuration of S2 (D124)
end = 0xF0000 + syms['post_setup_hook']
fails = 0
def check(name, ok, msg=''):
    global fails
    fails += not ok
    print('PASS' if ok else 'FAIL', name, '|', msg)

def boot(cmos, kb):
    m = Machine(img, syms, cmos, ram_kb=kb)
    cs, ip = m.boot(end)
    return m, (cs, ip) == (0xF000, syms['post_setup_hook'])

good = cmos_default(); good[0x3A] = 1; fix_sums(good)           # 3Ah=1 is a user setting defaults would clear
m, reached = boot(bytearray(good), 640)
check('P1 valid checksum: user setting kept, sums valid', reached and m.cmos[0x3A] == 1 and sums_ok(m.cmos), f'3Ah={m.cmos[0x3A]}')
bad = bytearray(good); bad[0x10] ^= 0x44                           # corrupt a byte, leave the stored sum
m, reached = boot(bad, 640)
check('P2 bad checksum: defaults loaded (3Ah cleared, 38h=A2, 12h/19h set), sums valid',
      reached and m.cmos[0x3A] == 0 and m.cmos[0x38] == 0xA2 and m.cmos[0x32] == 0x20 and sums_ok(m.cmos), f'3Ah={m.cmos[0x3A]}')
# P2b (a 19h century kept through the bad-checksum defaults) is M17's: tests/test_m17_century.py K2b (D124, contract ownership).  P2c and P3b stay: they
# hold in the M16 configuration too (measured with -DM17_NO_CENTURY, 2026-10-22).
c1a = bytearray(good); c1a[0x32] = 0x1A; fix_sums(c1a); c1a[0x10] ^= 0x44
m, reached = boot(c1a, 640)
check('P2c bad checksum, century 1Ah (not a century): the default 20h is written', reached and m.cmos[0x32] == 0x20 and sums_ok(m.cmos), f'32h={m.cmos[0x32]:02X}')
m, reached = boot(bytearray(128), 640)                             # blank NVR: 0Dh bit 7 clear = RTC lost power
check('P3 RTC power-fail: defaults + clock reset', reached and m.cmos[0x09] == 0x26 and sums_ok(m.cmos), f'yr={m.cmos[9]:02X}')
lp = bytearray(128); lp[0x32] = 0x19                               # lost power with a stale 19h left in 32h: the reset date is 2026, so the century is 20h
m, reached = boot(lp, 640)
check('P3b RTC power-fail with 19h left in 32h: the clock reset date is 2026 (09h = 26h, 32h = 20h)', reached and m.cmos[0x09] == 0x26 and m.cmos[0x32] == 0x20 and sums_ok(m.cmos), f'yr={m.cmos[0x32]:02X}{m.cmos[9]:02X}')
for kb, want in ((640, 0), (2048, 1024), (4096, 3072)):
    m, reached = boot(bytearray(good), kb)
    ext = m.cmos[0x31] << 8 | m.cmos[0x30]
    e17 = m.cmos[0x18] << 8 | m.cmos[0x17]
    check(f'P4 ext sizing, {kb} KB machine', reached and ext == want and e17 == want and m.cmos[0x15] | m.cmos[0x16] << 8 == 639 and m.resets == 2 + want // 1024,
          f'30h/31h={ext} 17h/18h={e17} base={m.cmos[0x15] | m.cmos[0x16] << 8} resets={m.resets}')
sys.exit(1 if fails else 0)
