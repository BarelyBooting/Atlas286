# SPDX-License-Identifier: MIT
"""M18 AR-9 (gap audit SV-24, the owner's ruling D174): CMOS 0Eh, the AT diagnostic status byte.  Unicorn; a modelled 128-byte CMOS (the harness's).
On an own-CMOS board (ATLAS_OWN_CMOS: 86box-neat) POST sets 0Eh bit 7 = the RTC lost power and bit 6 = the CMOS checksum was bad, and leaves bits 5-0
as they are.  On the PB686 (ATLAS_FOREIGN_CMOS, D38/C22) 0Eh is never written.  No board but 86box-neat defines ATLAS_OWN_CMOS (boards/*/profile.inc).
Nothing here ran on iron.

  C1  86box-neat, the RTC valid-RAM bit (0Dh bit 7) clear at power-on: after POST CMOS 0Eh bit 7 is set.               RED -DM18_NO_AR9 fails.
  C2  86box-neat, a bad standard checksum (2Fh wrong), RTC powered: after POST 0Eh bit 6 is set, bit 7 clear.          RED -DM18_NO_AR9 fails.
  C3  86box-neat, a healthy CMOS whose 0Eh holds E5h (stale bits 7-6 from an earlier boot, bits 5-0 = 25h): after POST 0Eh = 25h
      (bits 7-6 clear, bits 5-0 untouched).                                                                              RED -DM18_NO_AR9 fails.
  C4  86box-neat, the CMOS a lost-power POST left, then Setup: Load defaults + save: 0Eh bits 7-6 are still what POST set (80h).
                                                                                                                         RED -DM18_NO_AR9 fails.
  C5  pb686, both builds (a guard, not a RED): no OUT 71h ever goes to register 0Eh during POST (valid CMOS, bad checksum, RTC lost power)
      or a Setup save (Load defaults + save, a floppy edit + save), and 0Eh holds the board BIOS's value at the end.
      Control: the existing RED fixture -DBUG_M15_U_FULLCOMMIT (a commit that writes 0Eh) must fail it.

Usage: python tests/test_m18_cmos.py [C1 C2 C3 C4 C5]     exit 1 on a FAIL or a RED not caught."""
import sys, collections
sys.path.insert(0, 'tests')
from harness import *
import test_setup as TS
from setupnav import SetupNav

GROUPS = [a for a in sys.argv[1:] if a in ('C1', 'C2', 'C3', 'C4', 'C5')] or ['C1', 'C2', 'C3', 'C4', 'C5']
tally = collections.Counter()
NO = ('-DM18_NO_AR9',)


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', ' / '.join(str(msg).splitlines())[:300])


def red(name, ok, msg=''):
    tally['RED-CAUGHT' if ok else 'RED-MISSED'] += 1
    print('PASS RED' if ok else 'FAIL RED', name, '|', ' / '.join(str(msg).splitlines())[:300])


_cache = {}
def B(board, defs):
    k = (board, defs)
    if k not in _cache: _cache[k] = build(defs, board=board)
    return _cache[k]


def fixture(e=0x25):
    c = cmos_default()
    c[0x0E] = e
    fix_sums(c)                         # 0Eh is outside both checksums; kept for clarity
    return c


def post(board, defs, c):
    img, syms = B(board, defs)
    m = Machine(img, syms, c, ram_kb=640); m.add_card(0x3D4)
    a = 0xF0000 + syms['post_setup_hook']
    cs, ip = m.boot(a, max_insn=40_000_000)
    return m, (cs << 4) + ip == a


def setup(board, defs, c, keys):
    img, syms = B(board, defs)
    m = TS.setup_machine(img, syms, c, keys)
    m.call('setup_main', max_insn=40_000_000)
    return m


def ld_keys(board, defs):               # the Exit page's place differs by board (86box-neat has a Chipset page before it)
    img, syms = B(board, defs)
    return SetupNav(board).checked_keys('Restore all defaults', img, syms, fixture()) + [TS.ENT, TS.KY] + TS.SAVE


FLOPPY = SetupNav().keys('Floppy A: drive type') + [TS.RT] + TS.SAVE      # the Standard page: the same keys on both boards


def c1(defs):
    c = fixture(); c[0x0D] = 0x00
    m, r = post('86box-neat', defs, c)
    return r and bool(m.cmos[0x0E] & 0x80), f'reached={r} 0Eh={m.cmos[0x0E]:02X}'


def c2(defs):
    c = fixture(); c[0x2F] ^= 0xFF
    m, r = post('86box-neat', defs, c)
    return r and m.cmos[0x0E] & 0xC0 == 0x40, f'reached={r} 0Eh={m.cmos[0x0E]:02X}'


def c3(defs):
    c = fixture(0xE5)
    m, r = post('86box-neat', defs, c)
    return r and m.cmos[0x0E] == 0x25, f'reached={r} 0Eh={m.cmos[0x0E]:02X} (want 25h)'


def c4(defs):
    c = fixture(); c[0x0D] = 0x00
    m, r = post('86box-neat', defs, c)
    after_post = m.cmos[0x0E]
    c = bytearray(m.cmos); c[0x0D] |= 0x80          # the next read of 0Dh sees the valid-RAM bit again
    m2 = setup('86box-neat', defs, c, ld_keys('86box-neat', defs))
    w = [v for i, v in m2.cmos_writes if i == 0x0E]
    return r and after_post & 0xC0 == 0x80 and m2.cmos[0x0E] & 0xC0 == 0x80 and bool(w), \
        f'reached={r} 0Eh after POST={after_post:02X}, after Load defaults + save={m2.cmos[0x0E]:02X} (writes to 0Eh: {["%02X" % v for v in w]})'


def c5(defs):
    E = 0x5B
    seen, det = [], []
    for name, arg in (('POST valid', None), ('POST bad checksum', 'bad'), ('POST RTC lost power', 'lost')):
        c = fixture(E)
        if arg == 'bad': c[0x2F] ^= 0xFF
        if arg == 'lost': c[0x0D] = 0x00
        m, r = post('pb686', defs, c)
        w = [v for i, v in m.cmos_writes if i == 0x0E]
        seen.append(r and not w and m.cmos[0x0E] == E and len(m.cmos_writes) > 0)
        det.append(f'{name}: reached={r} writes={len(m.cmos_writes)} to 0Eh={["%02X" % v for v in w]} 0Eh={m.cmos[0x0E]:02X}')
    for name, keys in (('Setup Load defaults + save', ld_keys('pb686', defs)), ('Setup floppy edit + save', FLOPPY)):
        c = fixture(E)
        m = setup('pb686', defs, c, keys)
        w = [v for i, v in m.cmos_writes if i == 0x0E]
        seen.append(not w and m.cmos[0x0E] == E and len(m.cmos_writes) > 0 and m.reset_req)
        det.append(f'{name}: saved={m.reset_req} writes={len(m.cmos_writes)} to 0Eh={["%02X" % v for v in w]} 0Eh={m.cmos[0x0E]:02X}')
    return all(seen), '; '.join(det)


ROWS = (('C1', c1, '86box-neat: the RTC lost power (0Dh bit 7 clear): after POST 0Eh bit 7 is set (D174)'),
        ('C2', c2, '86box-neat: a bad CMOS checksum: after POST 0Eh bit 6 set, bit 7 clear (D174)'),
        ('C3', c3, '86box-neat: a healthy CMOS with 0Eh = E5h: after POST 0Eh = 25h, bits 7-6 clear and bits 5-0 untouched (D174)'),
        ('C4', c4, '86box-neat: after a lost-power POST, Setup Load defaults + save keeps 0Eh bits 7-6 = 10b'))
for g, fn, desc in ROWS:
    if g not in GROUPS: continue
    ok, msg = fn(())
    check(f'{g} {desc}', ok, msg)
    ok, msg = fn(NO)
    red(f'{g} -- fails with -DM18_NO_AR9 (M17: 0Eh not set from the status; Load defaults zeroes it)', not ok, msg)
if 'C5' in GROUPS:
    for defs in ((), NO):
        ok, msg = c5(defs)
        check(f'C5 [pb686 {" ".join(defs) or "default"}] guard D38/C22: no OUT 71h to register 0Eh in POST (valid, bad checksum, lost power) or a Setup save; 0Eh kept', ok, msg)
    ok, msg = c5(('-DBUG_M15_U_FULLCOMMIT',))
    red('C5 -- control: the guard fails on the pb686 RED fixture -DBUG_M15_U_FULLCOMMIT (the pre-C2.2 commit writes 0Eh from the shadow)', not ok, msg)

print(dict(tally))
sys.exit(1 if tally['FAIL'] or tally['RED-MISSED'] else 0)
