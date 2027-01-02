# SPDX-License-Identifier: MIT
"""M17 century (review s7, commit f01beaf; D123 2026-10-22: this suite owns the century RED, which test_m11b carried until then).  Unicorn (U): a model of the
CPU, RAM and the CMOS/RTC; not 86Box, not iron.
    python tests/test_m17_century.py

The century byte (CMOS 32h) belongs to the clock.  Load defaults and the bad-checksum POST keep a real century (19h, 20h, 21h); anything else gets the default
20h; the lost-power path resets the date to 2026-01-01 and the century to 20h.  Before M17 the defaults reset 32h to 20h while the screen said the clock was kept.
2026-12-28: the 19h rows have the year 99: since M19_NO_CENT20 POST takes 19h with a year 00-79 for a clock left behind (tests/test_hunt094_cmos.py).
The fixture is test_m11b's foreign-CMOS fixture (every byte non-default, valid sums) with 32h = 19h, so a reset to 20h is visible.

Rows, on both boards (pb686 = foreign CMOS, 86box-neat):
  K1  Load defaults + save keeps 32h = 19h               K2  POST with a bad standard checksum keeps 32h = 19h
  K2b the same on the default CMOS (test_post's fixture; was test_post P2b until D124): 3Ah cleared, 32h = 19h kept, both sums valid
  K3  Load defaults keeps each real century 19h/20h/21h  K4  Load defaults writes 20h for a 32h that is not a century (00h, 1Ah, 22h, FFh)
  K5  POST after RTC lost power (blank NVR, 19h left in 32h): year 09h = 26h and 32h = 20h
REDs, built here (both boards; each must FAIL K1, K2 and K2b, which is what shows the comparison can see a reset to 20h):
  BUG_M17_CENTURY  the pre-M17 behaviour: the century is reset to 20h with the other defaults
  M17_NO_CENTURY   the M16 configuration of the century change (tools/m17_changes.json): the same old behaviour, through the fallback switch
Exit 1 on a FAIL or a RED not caught; 2 on COULD-NOT-RUN only."""
import sys, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests')); sys.path.insert(0, str(ROOT / 'tools'))
from harness import *
import test_m11b as M11
from test_setup import TAB, DN, ENT, KY, SAVE, run
from setupnav import SetupNav

BOARDS = ('pb686', '86box-neat')
CENT = 0x32
REDS = ('BUG_M17_CENTURY', 'M17_NO_CENTURY')


def fixture(cent):
    c = M11.foreign_fixture(); c[CENT] = cent; c[9] = 0x99 if cent == 0x19 else c[9]; fix_sums(c)
    return c


def after_ld(img, syms, board, cent):
    c = fixture(cent)
    keys = SetupNav(board).checked_keys('Restore all defaults', img, syms, c)
    run(img, syms, c, keys + [ENT, KY] + SAVE)                                    # Load defaults (answered y), then save: test_m11b's 'ld' path
    return list(c)


def after_post(img, syms, c):
    m = Machine(img, syms, c, ram_kb=640); cs, ip = m.boot(0xF0000 + syms['post_setup_hook'])
    return list(c), (cs, ip) == (0xF000, syms['post_setup_hook'])


def checks(img, syms, board):
    """-> {row: (ok, detail)}"""
    r = {}
    ld = after_ld(img, syms, board, 0x19)
    bad = fixture(0x19); bad[0x2F] ^= 0xFF                                        # bad standard checksum, RTC valid
    post, reached = after_post(img, syms, bad)
    r['K1 [%s] Load defaults + save keeps the century 19h' % board] = (ld[CENT] == 0x19, '32h=%02X' % ld[CENT])
    r['K2 [%s] POST with a bad standard checksum keeps the century 19h' % board] = (reached and post[CENT] == 0x19, '32h=%02X reached=%s' % (post[CENT], reached))
    kept = {v: after_ld(img, syms, board, v)[CENT] for v in (0x19, 0x20, 0x21)}
    c19 = cmos_default(); c19[0x3A] = 1; c19[CENT] = 0x19; c19[9] = 0x99; fix_sums(c19); c19[0x10] ^= 0x44      # a corrupted byte, the stored sum left: the defaults load
    p19, reached = after_post(img, syms, c19)
    r['K2b [%s] default CMOS, bad checksum, RTC valid, century 19h: defaults loaded (3Ah cleared), 32h = 19h kept, sums valid' % board] = (
        reached and p19[0x3A] == 0 and p19[CENT] == 0x19 and sums_ok(bytearray(p19)), '32h=%02X 3Ah=%d reached=%s' % (p19[CENT], p19[0x3A], reached))
    r['K3 [%s] Load defaults keeps each real century 19h/20h/21h' % board] = (all(kept[v] == v for v in kept), {'%02X' % k: '%02X' % v for k, v in kept.items()})
    dflt = {v: after_ld(img, syms, board, v)[CENT] for v in (0x00, 0x1A, 0x22, 0xFF)}
    r['K4 [%s] Load defaults writes 20h for a 32h that is not a century (00h, 1Ah, 22h, FFh)' % board] = (all(v == 0x20 for v in dflt.values()), {'%02X' % k: '%02X' % v for k, v in dflt.items()})
    lp = bytearray(128); lp[CENT] = 0x19                                          # blank NVR: 0Dh bit 7 clear = RTC lost power
    lpa, reached = after_post(img, syms, lp)
    r['K5 [%s] RTC lost power with 19h left in 32h: the reset date is 2026 (09h = 26h, 32h = 20h)' % board] = (
        reached and lpa[0x09] == 0x26 and lpa[CENT] == 0x20, 'yr=%02X%02X reached=%s' % (lpa[CENT], lpa[0x09], reached))
    return r


def main():
    fails = 0; missed = 0
    for board in BOARDS:
        img, syms = build(('-DATLAS_EXT_PROBE',), board=board)
        for k, (ok, d) in checks(img, syms, board).items():
            print('PASS' if ok else 'FAIL', k, '|', d); fails += not ok
        for sw in REDS:
            img, syms = build(('-DATLAS_EXT_PROBE', '-D' + sw), board=board)
            rr = checks(img, syms, board)
            hit = [k.split(' ')[0] for k, (ok, _) in rr.items() if not ok]
            caught = 'K1' in hit and 'K2' in hit and 'K2b' in hit
            print('PASS RED' if caught else 'FAIL RED', '-D%s [%s] (the century reset to 20h with the defaults: the pre-M17 behaviour)' % (sw, board),
                  ('caught by ' if caught else 'NOT CAUGHT, failed only ') + ','.join(hit), '|', {k.split(' ')[0]: d for k, (ok, d) in rr.items() if not ok})
            missed += not caught
    print('SUMMARY test_m17_century: %d FAIL, %d RED not caught' % (fails, missed))
    return 1 if fails or missed else 0


if __name__ == '__main__':
    sys.exit(main())
