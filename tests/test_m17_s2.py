# SPDX-License-Identifier: MIT
"""M17 S2 (D122 item 7, D126, D128 2026-10-22): a release build turns Off a ROM monitor that a development build left On, and only when it can prove a development
build wrote the Atlas range.  Unicorn (U): a model of the CPU, RAM and the CMOS/RTC; not 86Box, not iron.
    python tests/test_m17_s2.py

The marker (D128) is the signature byte 38h: a save by a release build writes A2h, a save by a development build A3h, and both builds accept both as a valid Atlas
range.  Proof is A3h with a valid 38h-3Dh checksum (3Eh/3Fh), nothing less.  A release POST that finds the proof with the monitor On (3Dh bit 0 clear) sets that one
bit (Off), its save writes A2h and both sums, every other byte stays, and CMOS_ST bit 3 records it (Setup reads bits 0-2 only).  No marker: nothing is touched.  CMOS
written before S2 has no marker (every build wrote A2h), so the bench PB686 keeps its monitor On until it is set Off once by hand (D128).
The fixture is test_m11b's foreign-CMOS fixture (every byte non-default, valid sums; 3Dh = 5Ah: the monitor On, other 3Dh bits set) with 3Ah = 0, Quick: a
Thorough RAM test does not reach the Setup hook in the instruction budget.  M8 alone sets 3Ah = 1 and reads MT_MODE wherever the budget leaves POST.

Rows, on both boards (pb686 = foreign CMOS, 86box-neat), R = a release build (-DRELEASE_BUILD), D = a development build:
  M1  R: A3h + valid sums + monitor On -> 3Dh = 5Bh, 38h = A2h, CMOS_ST = 08h (the range was accepted: no reset bit)
  M1c R: the same run: both checksums valid afterwards (the repair)
  M2  R: the same run against M3's (A2h, otherwise the same CMOS): 0Eh and 10h-7Fh differ only in 3Dh bit 0 and the sum 3Eh/3Fh (everything else kept)
  M3  R: A2h (no marker; the bench PB686's case) + monitor On -> untouched: 3Dh = 5Ah, CMOS_ST bit 3 clear
  M4  R: A3h + monitor already Off (5Bh) -> 3Dh = 5Bh, CMOS_ST bit 3 clear (nothing to turn Off)
  M5  R: A3h + monitor On + a bad 38h-3Dh checksum -> not proof: CMOS_ST bit 3 clear (the range is reset as before: pb686 bit 2, 86box-neat bit 0)
  M6  D: POST on a valid A2h CMOS -> 38h = A3h, sums valid, 3Dh = 5Ah, CMOS_ST = 0
  M7  D: POST on a valid A3h CMOS -> accepted: CMOS_ST = 0, 39h-3Dh kept (01 00 01 02 5A)
  M8  D: with 3Ah = 1 the RAM test runs Thorough when 38h = A3h (MT_MODE = 1)
  M9  D: Load defaults + save writes 38h = A3h;  R: the same writes A2h
  M10 D: test_m11b's ownership rows O1-O5 on this configuration (pb686: no path changes a byte Atlas does not own; both: the sums as the bytes now are).  O6, the
      frozen comparison with the pre-M11b image, is left out: S2 changes the owned byte 38h by design.  test_m11b runs O1-O6 on the M16 configuration of S2.
  M11 test_setup N6 on this configuration: pure navigation then F10 leaves every CMOS byte identical and writes no RTC register, on the CMOS the build itself
      saves (D: 38h = A3h, R: A2h).  test_setup runs N6 (on an A2h CMOS) and S3 on the M16 configuration of S2.
REDs, built here as both kinds (each must FAIL the rows named; the union of the two kinds' failures counts):
  M17_NO_S2MARK        the M16 configuration (tools/m17_changes.json): A3h is not a valid range -> M1, M6
  BUG_M17_S2_NOPROOF   the release turns the monitor Off without the marker -> M3
  BUG_M17_S2_WIDE      the release writes all of 3Dh, not bit 0 -> M2
  BUG_M17_S2_NOSUM     the release sets the bit in CMOS after the save, the sums not repaired -> M1c
  BUG_M17_S2_DEVSIG    the development build writes A2h -> M6, M9
  BUG_M17_S2_MTSIG     the RAM test accepts only A2h -> M8
Exit 1 on a FAIL or a RED not caught; 2 on COULD-NOT-RUN only."""
import sys, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests')); sys.path.insert(0, str(ROOT / 'tools'))
from harness import *
from priv import P, PH
import test_m11b as M11
from test_setup import UP, DN, LF, RT, TAB, ENT, KY, SAVE, RTC_REGS, run
from setupnav import SetupNav

BOARDS = ('pb686', '86box-neat')
BASE = ('-DATLAS_EXT_PROBE', '-DATLAS_MONITOR')      # 0.96: turning a monitor Off is part of a build that has the monitor; without one nothing acts on 3Dh bit 0
REL = ('-DRELEASE_BUILD',)
KEPT = [0x0E] + list(range(0x10, 0x80))       # the bytes M2 compares (00h-0Dh are the clock and its status)
REDS = (('M17_NO_S2MARK', ('M1', 'M6'), 'the M16 configuration: A3h is not a valid Atlas range'),
        ('BUG_M17_S2_NOPROOF', ('M3',), 'the monitor turned Off without the marker'),
        ('BUG_M17_S2_WIDE', ('M2',), 'all of 3Dh written, not bit 0'),
        ('BUG_M17_S2_NOSUM', ('M1c',), 'the bit set in CMOS after the save: the sums not repaired'),
        ('BUG_M17_S2_DEVSIG', ('M6', 'M9'), 'the development build writes A2h'),
        ('BUG_M17_S2_MTSIG', ('M8',), 'the RAM test accepts only A2h'))


def fixture(sig, mon_d=0x5A, bad_atlas=False, thorough=0):
    c = M11.foreign_fixture(); c[0x38] = sig; c[0x3A] = thorough; c[0x3D] = mon_d; fix_sums(c)
    if bad_atlas:
        c[0x3F] ^= 0xFF
    return c


def post(img, syms, c):
    """-> (CMOS afterwards, CMOS_ST, MT_MODE, reached the Setup hook)"""
    m = Machine(img, syms, c, ram_kb=640); cs, ip = m.boot(0xF0000 + syms['post_setup_hook'])
    return bytearray(c), m.mem(PH('CMOS_ST'), 1)[0], m.mem(PH('MT_MODE'), 1)[0], (cs, ip) == (0xF000, syms['post_setup_hook'])


def ld_save(img, syms, board):
    c = fixture(0xA2)
    keys = SetupNav(board).checked_keys('Restore all defaults', img, syms, c)
    run(img, syms, c, keys + [ENT, KY] + SAVE)                                   # Load defaults (answered y), then save: test_m11b's 'ld' path
    return bytearray(c)


def rel_rows(img, syms, board):
    r = {}
    a, st, _mt, ok = post(img, syms, fixture(0xA3))
    r['M1 [%s] R: A3h + valid sums + monitor On: 3Dh = 5Bh, 38h = A2h, CMOS_ST = 08h' % board] = (
        ok and a[0x3D] == 0x5B and a[0x38] == 0xA2 and st == 0x08, '3Dh=%02X 38h=%02X CMOS_ST=%02X reached=%s' % (a[0x3D], a[0x38], st, ok))
    r['M1c [%s] R: the same run: both checksums valid afterwards' % board] = (ok and sums_ok(a), 'sums_ok=%s 3E/3F=%02X%02X' % (sums_ok(a), a[0x3E], a[0x3F]))
    b, st3, _mt, ok3 = post(img, syms, fixture(0xA2))
    diff = [x for x in KEPT if a[x] != b[x]]
    r['M2 [%s] R: against M3 (A2h): 0Eh, 10h-7Fh differ only in 3Dh bit 0 and 3Eh/3Fh' % board] = (
        ok and ok3 and set(diff) <= {0x3D, 0x3E, 0x3F} and a[0x3D] ^ b[0x3D] in (0, 1), 'differ: %s' % ' '.join('%02Xh:%02X/%02X' % (x, a[x], b[x]) for x in diff))
    r['M3 [%s] R: A2h (no marker) + monitor On: untouched, 3Dh = 5Ah, CMOS_ST bit 3 clear' % board] = (
        ok3 and b[0x3D] == 0x5A and not st3 & 8, '3Dh=%02X CMOS_ST=%02X reached=%s' % (b[0x3D], st3, ok3))
    c, st, _mt, ok = post(img, syms, fixture(0xA3, mon_d=0x5B))
    r['M4 [%s] R: A3h + monitor already Off: 3Dh = 5Bh, CMOS_ST bit 3 clear' % board] = (ok and c[0x3D] == 0x5B and not st & 8, '3Dh=%02X CMOS_ST=%02X' % (c[0x3D], st))
    d, st, _mt, ok = post(img, syms, fixture(0xA3, bad_atlas=True))
    reset = 4 if board == 'pb686' else 1
    r['M5 [%s] R: A3h + monitor On + bad 38h-3Dh sum: not proof, CMOS_ST bit 3 clear, the range reset as before (bit %d)' % (board, reset.bit_length() - 1)] = (
        ok and not st & 8 and st & reset == reset, 'CMOS_ST=%02X' % st)
    e = ld_save(img, syms, board)
    r['M9 [%s] R: Load defaults + save writes 38h = A2h' % board] = (e[0x38] == 0xA2 and sums_ok(e), '38h=%02X sums=%s' % (e[0x38], sums_ok(e)))
    r.update(nav_row(img, syms, board, 'R', 0xA2))
    return r


def dev_rows(img, syms, board):
    r = {}
    a, st, _mt, ok = post(img, syms, fixture(0xA2))
    r['M6 [%s] D: POST on a valid A2h CMOS: 38h = A3h, sums valid, 3Dh = 5Ah, CMOS_ST = 0' % board] = (
        ok and a[0x38] == 0xA3 and sums_ok(a) and a[0x3D] == 0x5A and st == 0, '38h=%02X sums=%s 3Dh=%02X CMOS_ST=%02X' % (a[0x38], sums_ok(a), a[0x3D], st))
    b, st, _mt, ok = post(img, syms, fixture(0xA3))
    r['M7 [%s] D: POST on a valid A3h CMOS: accepted, CMOS_ST = 0, 39h-3Dh kept' % board] = (
        ok and st == 0 and bytes(b[0x39:0x3E]) == bytes((1, 0, 1, 2, 0x5A)), 'CMOS_ST=%02X 39h-3Dh=%s' % (st, b[0x39:0x3E].hex(' ')))
    _c, _st, mt, _ok = post(img, syms, fixture(0xA3, thorough=1))
    r['M8 [%s] D: with 3Ah = 1 the RAM test runs Thorough when 38h = A3h (MT_MODE = 1)' % board] = (mt == 1, 'MT_MODE=%d' % mt)
    e = ld_save(img, syms, board)
    r['M9 [%s] D: Load defaults + save writes 38h = A3h' % board] = (e[0x38] == 0xA3 and sums_ok(e), '38h=%02X sums=%s' % (e[0x38], sums_ok(e)))
    own, _aft = M11.ownership_checks(img, syms, board, None)
    own = {k: v for k, v in own.items() if not k.startswith('O6')}
    r['M10 [%s] D: test_m11b O1-O5 (ownership, sums) hold on this configuration (%d rows)' % (board, len(own))] = (
        bool(own) and all(ok for ok, _ in own.values()), '; '.join('%s: %s' % (k.split(' ')[0], d) for k, (ok, d) in own.items() if not ok) or 'all hold')
    r.update(nav_row(img, syms, board, 'D', 0xA3))
    return r


def nav_row(img, syms, board, kind, sig):
    base = cmos_default(); base[0x08] = 0x01; base[0x39] = 2; base[0x38] = sig; fix_sums(base)          # test_setup's N6 fixture, with this build's own signature
    c = bytearray(base)
    m, out = run(img, syms, c, [UP, RT, RT, LF, DN, DN, UP, UP, UP, TAB, UP, LF, ENT, DN] + SAVE)      # N6's lap round the bar and the rows, then F10
    regs = {x for x, _ in m.cmos_writes}
    return {'M11 [%s] %s: pure navigation then F10 on a %02Xh CMOS: every byte identical, no RTC register written' % (board, kind, sig): (
        out == 'save-reset' and bytes(c) == bytes(base) and not (regs & RTC_REGS) and bool(regs), '%s identical=%s rtc_regs=%s' % (out, bytes(c) == bytes(base), sorted(regs & RTC_REGS)))}


def rows(defs, board):
    img, syms = build(BASE + REL + defs, board=board)
    r = rel_rows(img, syms, board)
    img, syms = build(BASE + defs, board=board)
    r.update(dev_rows(img, syms, board))
    return r


def main():
    fails = 0; missed = 0
    for board in BOARDS:
        for k, (ok, d) in rows((), board).items():
            print('PASS' if ok else 'FAIL', k, '|', d); fails += not ok
        for sw, need, why in REDS:
            rr = rows(('-D' + sw,), board)
            hit = sorted({k.split(' ')[0] for k, (ok, _) in rr.items() if not ok})
            caught = all(n in hit for n in need)
            print('PASS RED' if caught else 'FAIL RED', '-D%s [%s] (%s): must fail %s;' % (sw, board, why, ','.join(need)),
                  ('caught, failed ' if caught else 'NOT CAUGHT, failed only ') + (','.join(hit) or 'nothing'))
            missed += not caught
    print('SUMMARY test_m17_s2: %d FAIL, %d RED not caught' % (fails, missed))
    return 1 if fails or missed else 0


if __name__ == '__main__':
    sys.exit(main())
