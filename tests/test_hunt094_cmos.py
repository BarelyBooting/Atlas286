# SPDX-License-Identifier: MIT
"""CMOS and clock faults fixed for version 0.94 (2026-12-28).  Unicorn: the CMOS chip is a MODEL; nothing here ran on a board or in 86Box.  Boards pb686, 86box-neat
and ibm5170 (ATLAS_BOARDS=a,b takes others, 'all' every board of boards/).  A main line FAILs on the code before the fix; the -CTLn lines hold on both.

  H94-DEADC  A CMOS chip that does not keep shutdown byte 0Fh = 0Ah: POST comes back from protected mode through a CPU reset and needs it, so it restarted for
             ever (checkpoint 04h after the memory sizing, 0Ah in the RAM test).  POST must reach INT 19h with no further reset, for a chip that reads FFh
             (a), one that reads 00h (b), and one that keeps its old contents, a saved extended size too, but takes no write (c, the RAM test's loop, on the
             ibm5170 as well).  CTL1: a working chip: the extended memory is still sized (1024 KB), in protected mode.
             (a and b were right on ibm5170 before, so there they are controls.)
  H94-CENT   CMOS 32h = 19h with a year 00-79 becomes 20h at POST, in BCD (a, c, d) and binary (b) mode; INT 1Ah AH=04h (e) and Setup's date row (f) then say
             2026.  CTL1: 1980 and 1999 stay.  CTL2: 20h and 21h stay.  CTL3: a year that is no year (BCD 1Fh, 85 or 160 in binary) changes nothing.
             CTL4: INT 1Ah AH=05h sets 1999 and 2026 and the next POST keeps them.  CTL5: Setup, year edited from 1998 to 1999: 1999, kept.

Usage: python tests/test_hunt094_cmos.py [-DNAME ...] [ID ...]    exit 1 on a FAIL, else 2 on a COULD-NOT-RUN
       python tests/test_hunt094_cmos.py --red                    each fix taken out by its switch: its main lines must FAIL and its controls PASS"""
import sys, os, pathlib, subprocess, traceback
ROOT = pathlib.Path(__file__).resolve().parent.parent
os.chdir(ROOT); sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'tools')]
from harness import *
from screen import Screen
import test_setup as TS
DEFS = tuple(a for a in sys.argv[1:] if a.startswith('-D'))
WANT = [a.upper() for a in sys.argv[1:] if not a.startswith('-')]
BOARDS = os.environ.get('ATLAS_BOARDS', 'pb686,86box-neat,ibm5170').split(',')
if BOARDS == ['all']:
    BOARDS = sorted(p.parent.name for p in (ROOT / 'boards').glob('*/profile.inc'))
T = {'PASS': 0, 'FAIL': 0, 'COULD-NOT-RUN': 0}
RED = (('M19_NO_DEADCMOS', 'H94-DEADC'), ('M19_NO_CENT20', 'H94-CENT'))


def say(kind, name, msg=''):
    T[kind] += 1
    print(kind, name, '|', msg, flush=True)


def check(name, ok, msg=''):
    say('PASS' if ok else 'FAIL', name, msg)


if '--red' in sys.argv[1:]:
    import m17cfg
    pop = m17cfg.switch_population(ROOT, 'M19_NO_')
    for sw, tid in RED:
        if sw not in pop:
            say('COULD-NOT-RUN', 'RED ' + sw, 'the switch is in no file of src/ or boards/'); continue
        p = subprocess.run([sys.executable, str(pathlib.Path(__file__).resolve()), '-D' + sw, tid], capture_output=True, text=True)
        ls = [l.split()[:2] for l in p.stdout.splitlines() if l.startswith(('PASS ', 'FAIL ', 'COULD-NOT-RUN '))]
        main, ctl = [l for l in ls if '-CTL' not in l[1]], [l for l in ls if '-CTL' in l[1]]
        if not main or any(l[0] == 'COULD-NOT-RUN' for l in ls):
            say('COULD-NOT-RUN', 'RED ' + sw, p.stdout[-300:] + p.stderr[-300:])
        else:
            check('RED ' + sw, all(l[0] == 'FAIL' for l in main) and all(l[0] == 'PASS' for l in ctl), ' '.join('%s=%s' % (l[1], l[0]) for l in ls))
    print('RESULT test_hunt094_cmos --red: %(PASS)d caught, %(FAIL)d missed, %(COULD-NOT-RUN)d could not run' % T)
    sys.exit(1 if T['FAIL'] else 2 if T['COULD-NOT-RUN'] else 0)


class Chip(Machine):
    reads, deaf, idx = None, False, 0          # every read gives this value; writes are not taken

    def _in(s, uc, port, size, ud):
        v = super()._in(uc, port, size, ud)
        return s.reads if port == 0x71 and s.reads is not None else v

    def _out(s, uc, port, size, val, ud):
        if port == 0x71 and s.deaf:
            return
        super()._out(uc, port, size, val, ud)


def post(im, c, until='int19', ram_kb=2048, reads=None, deaf=False):
    img, syms = im
    m = Chip(img, syms, c, ram_kb=ram_kb)
    m.reads, m.deaf = reads, deaf
    m.add_card(0x3D4)
    if until == 'int19':
        for h in [h for h in ('mon_window', 'post_setup_hook') if h in syms]:
            m.uc.mem_write(0xF0000 + syms[h], b'\xC3')
    end = m.boot(0xF0000 + syms[until], max_insn=60_000_000, max_resets=6)
    m.there = end == (0xF000, syms[until])
    return m


def t_deadc(b, im):
    def cm(ext):
        c = cmos_default(); c[0x30], c[0x31] = ext & 255, ext >> 8; fix_sums(c)
        return c
    show = lambda m: 'INT 19h reached %s, CPU resets %d, last checkpoint %02X' % (m.there, m.resets, m.last_post)
    m = post(im, cm(0))
    good = m.resets
    check('H94-DEADC-CTL1[%s] a working chip: INT 19h, extended memory sized' % b, m.there and good > 1 and m.cmos[0x30] | m.cmos[0x31] << 8 == 1024, show(m) + ', 30h/31h = %d KB' % (m.cmos[0x30] | m.cmos[0x31] << 8))
    vfy = '%define ATLAS_CMOS_VERIFY' in (ROOT / 'boards' / b / 'profile.inc').read_text(encoding='utf-8')
    for t, what, ext, k in (('a', 'every read FFh', 0, dict(reads=0xFF, deaf=True)), ('b', 'every read 00h', 0, dict(reads=0, deaf=True)), ('c', 'old contents kept (1024 KB extended saved), no write taken', 1024, dict(deaf=True))):
        m = post(im, cm(ext), **k)
        txt = '\n'.join(Screen.read(m).rows_noattr('POST notice texts only'))
        notice = t == 'c' or 'CMOS check failed' in txt or 'RTC lost power' in txt
        check('H94-DEADC%s[%s] %s: INT 19h, the CMOS notice' % (('-CTL2' if vfy and t != 'c' else '') + t, b, what), m.there and m.resets < good and notice, show(m) + ', notice %s' % notice)


def t_cent(b, im):
    img, syms = im

    def cm(cent, year, sb=2):
        c = cmos_default(); c[7], c[8], c[9], c[0x0A], c[0x0B], c[0x32] = 5, 5, year, 0x26, sb, cent; fix_sums(c)
        return c

    def boot(c):
        m = post(im, c, 'post_setup_hook', 640)
        if not m.there:
            raise RuntimeError('POST did not reach the Setup prompt')
        return m
    for t, cent, year, sb, want, what in (
            ('a', 0x19, 0x26, 2, 0x20, '19h, year 26: 20h'), ('b', 0x19, 26, 6, 0x20, '19h, year 26 in binary mode: 20h'), ('c', 0x19, 0x00, 2, 0x20, '19h, year 00: 20h'),
            ('d', 0x19, 0x79, 2, 0x20, '19h, year 79: 20h'), ('g', 0x19, 79, 6, 0x20, '19h, year 79 in binary mode: 20h'),
            ('-CTL1a', 0x19, 0x80, 2, 0x19, '1980 stays'), ('-CTL1b', 0x19, 0x99, 2, 0x19, '1999 stays'), ('-CTL1c', 0x19, 80, 6, 0x19, '1980 in binary mode stays'), ('-CTL1d', 0x19, 99, 6, 0x19, '1999 in binary mode stays'),
            ('-CTL2a', 0x20, 0x26, 2, 0x20, '2026 stays'), ('-CTL2b', 0x21, 0x05, 2, 0x21, '2105 stays'),
            ('-CTL3a', 0x19, 0x1F, 2, 0x19, 'year 1Fh in BCD mode is no year: 32h left alone'), ('-CTL3b', 0x19, 160, 6, 0x19, 'year 160 in binary mode is no year: 32h left alone')):
        c = cm(cent, year, sb)
        boot(c)
        check('H94-CENT%s[%s] CMOS 32h = %s' % (t, b, what), c[0x32] == want and c[9] == year, '32h=%02X year=%02X' % (c[0x32], c[9]))
    c = cm(0x19, 0x26)
    m = boot(c)
    r = m.int(0x1A, ax=0x0400)
    check('H94-CENTe[%s] INT 1Ah AH=04h after that POST: 2026-05-05' % b, r['cx'] == 0x2026 and r['dx'] == 0x0505, 'CX=%04X DX=%04X' % (r['cx'], r['dx']))
    row = lambda c, keys: (lambda m: next((TS.screen_row(m, i) for i in range(25) if 'Date (month/day/year)' in TS.screen_row(m, i)), '(no row)'))(TS.run(img, syms, c, keys)[0])
    y = row(c, [])
    check('H94-CENTf[%s] Setup after that POST: the year row says 2026' % b, '2026' in y, y.strip())
    for n, cx in enumerate((0x1999, 0x2026)):
        c = cm(0x20, 0x01)
        m = boot(c)
        r = m.int(0x1A, ax=0x0500, cx=cx, dx=0x1231)
        c2 = c if m.cmos is c else m.cmos
        m = boot(c2)
        r2 = m.int(0x1A, ax=0x0400)
        y = row(c2, [])
        check('H94-CENT-CTL4%s[%s] INT 1Ah AH=05h sets %04X; after a restart INT 1Ah AH=04h and Setup say so' % ('ab'[n], b, cx), not r['fl'] & 1 and r2['cx'] == cx and r2['dx'] == 0x1231 and '%04X' % cx in y,
              'CX=%04X DX=%04X, Setup %s' % (r2['cx'], r2['dx'], y.strip()))
    c = cm(0x19, 0x98)
    _, out = TS.run(img, syms, c, [TS.DN, TS.DN, TS.RT] + TS.SAVE)
    boot(c)
    check('H94-CENT-CTL5[%s] Setup: year 1998 + 1, saved, restarted: 1999' % b, out == 'save-reset' and (c[0x32], c[9]) == (0x19, 0x99), '%s %02X%02X' % (out, c[0x32], c[9]))


for b in BOARDS:
    im = None
    for tid, fn in (('H94-DEADC', t_deadc), ('H94-CENT', t_cent)):
        if WANT and tid not in WANT:
            continue
        try:
            im = im or build(DEFS, board=b)
            fn(b, im)
        except Exception:                          # a test that crashed did not run: never a pass
            say('COULD-NOT-RUN', '%s[%s]' % (tid, b), 'exception: ' + ' / '.join(traceback.format_exc().strip().splitlines()[-3:]))
print('RESULT test_hunt094_cmos: %(PASS)d PASS, %(FAIL)d FAIL, %(COULD-NOT-RUN)d COULD-NOT-RUN' % T)
sys.exit(1 if T['FAIL'] else 2 if T['COULD-NOT-RUN'] or not T['PASS'] else 0)
