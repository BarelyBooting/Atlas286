# SPDX-License-Identifier: MIT
"""Faults found for version 0.94 by running the disk code against a reference (2026-12-28), each kept here as a test.  Unicorn: every device is a MODEL;
nothing here ran on a board or in 86Box.  A main line FAILs on the code before the fix; the -CTLn lines hold on both.  Board pb686 (the code is shared).

  H94-ATAWT  A disk that is slow to answer (a motor that stood still, a sector it retries) gets the same time at every CPU speed: 7 s of BSY is waited for at
             6 and at 25 MHz, on a read and after the last sector of a write.  CTL1: a disk that never answers still ends in 80h, within 60 s of model time.
             CTL2: the same with a PIT that stands still.  Model time: one status poll is 0.6 us of bus time plus 19 CPU clocks; the PIT follows it (mode 3).
  H94-ALATP  A failed INT 13h AH=02h/03h on the Zip, and AH=02h on a CD-ROM's emulated floppy, returns AL = the sectors done, as the ATA disks do; it was
             the number asked for.  CTL1: a good read returns the number asked for.  CTL2: AH=04h keeps its AL.

Usage: python tests/test_hunt094.py [-DNAME ...] [ID ...]         exit 1 on a FAIL, else 2 on a COULD-NOT-RUN
       python tests/test_hunt094.py --red [SWITCH ...]            each fix taken out by its switch: its main lines must FAIL and its controls PASS"""
import sys, pathlib, subprocess, traceback
sys.path.insert(0, 'tests')
ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFS = tuple(a for a in sys.argv[1:] if a.startswith('-D'))
WANT = [a.upper() for a in sys.argv[1:] if not a.startswith('-')]
T = {'PASS': 0, 'FAIL': 0, 'COULD-NOT-RUN': 0}
RED = (('M19_NO_ATAWT', ('H94-ATAWT',)), ('M19_NO_ALATP', ('H94-ALATP',)))


def red_run(names):
    sys.path.insert(0, str(ROOT / 'tools'))
    import m17cfg
    pop = m17cfg.switch_population(ROOT, 'M19_NO_')
    n = {'caught': 0, 'missed': 0, 'cnr': 0}
    for s in names:
        if s not in [r[0] for r in RED]:
            print('COULD-NOT-RUN RED %s | not a row of RED in this file' % s); n['cnr'] += 1
    for sw, ids in RED:
        if names and sw not in names:
            continue
        if sw not in pop:
            print('COULD-NOT-RUN RED %s | the switch is in no file of src/ or boards/' % sw); n['cnr'] += 1
            continue
        p = subprocess.run([sys.executable, str(pathlib.Path(__file__).resolve()), '-D' + sw] + list(ids), capture_output=True, text=True, cwd=str(ROOT))
        ls = [l.split()[:2] for l in p.stdout.splitlines() if l.startswith(('PASS ', 'FAIL ', 'COULD-NOT-RUN '))]
        main, ctl = [l for l in ls if '-CTL' not in l[1]], [l for l in ls if '-CTL' in l[1]]
        k = 'cnr' if not main or any(l[0] == 'COULD-NOT-RUN' for l in ls) else 'caught' if all(l[0] == 'FAIL' for l in main) and all(l[0] == 'PASS' for l in ctl) else 'missed'
        n[k] += 1
        print('%s RED %s | %s' % ({'caught': 'PASS', 'missed': 'FAIL', 'cnr': 'COULD-NOT-RUN'}[k], sw, ' '.join('%s=%s' % (l[1], l[0]) for l in ls)))
        sys.stdout.flush()
    print('RESULT test_hunt094 --red: %(caught)d caught, %(missed)d missed, %(cnr)d could not run' % n)
    sys.exit(1 if n['missed'] else 2 if n['cnr'] else 0)


if '--red' in sys.argv[1:]:
    red_run([a for a in sys.argv[1:] if not a.startswith('-')])


def check(name, ok, msg=''):
    T['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', msg)
    sys.stdout.flush()


def cnr(name, msg=''):
    T['COULD-NOT-RUN'] += 1
    print('COULD-NOT-RUN', name, '|', msg)
    sys.stdout.flush()


# the build cache and the floppy models of tests/test_m19_review.py (it reads the -D defines from argv, as this file does)
_src = (ROOT / 'tests/test_m19_review.py').read_text(encoding='utf-8')
assert _src.count('\nTESTS = (') == 1
_argv, sys.argv = sys.argv, [sys.argv[0]] + list(DEFS)
RV = {'__name__': 'prelude', '__file__': str(ROOT / 'tests/test_m19_review.py')}
exec(compile(_src.split('\nTESTS = (')[0], 'test_m19_review.py[prelude]', 'exec'), RV)
sys.argv = _argv
import harness
from harness import *
from ata_model import AtaDev, AtaIde
from priv import PH
build = RV['build']
AH = lambda r: r['ax'] >> 8 & 255
CF = lambda r: r['fl'] & 1


# =============================================================================== the disk's time
class Slow(AtaDev):
    """a disk that is BSY for `sleep` model microseconds after the command, or after the last sector of a write"""
    sleep, when, until = 0, 0x20, 0


class SlowIde(AtaIde):
    us, now = 1.0, 0.0                               # model time of one status poll; the clock

    def rd(self, port, size):
        if port in (0x1F7, 0x3F6):
            self.now += self.us
            d = self.dev[0]
            if self.now < d.until:
                self.polls += 1
                return 0x80
        return super().rd(port, size)

    def wr(self, port, val, size):
        d = self.dev[0]
        super().wr(port, val, size)
        if port == 0x1F7 and val == d.when == 0x20 or port == 0x1F0 and d.when == 0x30 and d.state == 'idle':
            d.until = self.now + d.sleep


class Pit(Machine):
    """channel 0 in mode 3 with a count of 65536, read by counter latch, on the disk model's clock"""
    dead_pit, half = False, 0

    def _out(s, uc, port, size, val, ud):
        if port == 0x43 and val == 0 and s.ide is not None:
            s.half, s.lat = 1, 0x1234 if s.dead_pit else (65536 - int(s.ide.now * 1.193182) * 2) & 0xFFFE
        super()._out(uc, port, size, val, ud)

    def _in(s, uc, port, size, ud):
        if port == 0x40 and s.half:
            s.half += 1
            v = s.lat >> (8 * (s.half - 2)) & 255
            if s.half == 3: s.half = 0
            return v
        return super()._in(uc, port, size, ud)


def t_atawt():
    img, syms = build((), board='pb686')
    ide = SlowIde(Slow(8192))
    m = Pit(img, syms, cmos_default(), ram_kb=640)
    m.ide = ide
    m.add_card(0x3D4)
    m.boot(0xF0000 + syms['post_setup_hook'])
    d, wait = ide.dev[0], 0xF0000 + syms['m3a_ata_wait.inner']

    def skip(uc, a, s, u):                       # the polls of a pass that can only read BSY are counted, not run: their time and number stay the same
        cx = uc.reg_read(UC_X86_REG_CX)
        if cx in (0x800, 0xFFFF) and ide.now + cx * ide.us < d.until:
            uc.reg_write(UC_X86_REG_CX, 4)
            ide.now += (cx - 4) * ide.us
    m.uc.hook_add(UC_HOOK_CODE, skip, None, wait, wait)

    def call(ah, mhz, sleep, when):
        ide.us, d.sleep, d.when, d.until, t0 = 0.6 + 19 / mhz, sleep, when, 0, ide.now
        r = m.int(0x13, ax=ah << 8 | 1, bx=0, cx=2, dx=0x80, es=0x2000, max_insn=2_000_000_000)
        d.until, d.sleep = 0, 0
        return r, (ide.now - t0) / 1e6
    r, _ = call(2, 12, 0, 0x20)
    if AH(r):
        cnr('H94-ATAWT', 'the disk does not read: AH=%02X' % AH(r)); return
    msg = lambda r, t: 'AH=%02X CF=%d after %.1f s' % (AH(r), CF(r), t)
    r, t = call(2, 25, 7e6, 0x20)
    check('H94-ATAWTa a read from a disk that is busy for 7 s, 25 MHz: the data, no time-out', not AH(r) and not CF(r) and m.mem(0x20000, 512) == bytes(d.media[512:1024]), msg(r, t))
    m.uc.mem_write(0x20000, b'\xA5' * 512)
    r, t = call(3, 25, 7e6, 0x30)
    check('H94-ATAWTb a write whose last sector keeps the disk busy for 7 s, 25 MHz: success', not AH(r) and not CF(r) and d.media[512:1024] == b'\xA5' * 512, msg(r, t))
    r, t = call(2, 25, 1.5e6, 0x20)
    check('H94-ATAWT-CTL3 busy for 1.5 s: the data', not AH(r) and not CF(r), msg(r, t))
    r, t = call(2, 6, 7e6, 0x20)
    check('H94-ATAWTc the read of a, 6 MHz', not AH(r) and not CF(r) and m.mem(0x20000, 512) == bytes(d.media[512:1024]), msg(r, t))
    for tag, mhz, dead in (('CTL1a 25 MHz', 25, False), ('CTL1b 6 MHz', 6, False), ('CTL2 25 MHz, the PIT stands still', 25, True)):
        m.dead_pit = dead
        r, t = call(2, mhz, 1e12, 0x20)
        check('H94-ATAWT-%s a disk that never answers: 80h, within 60 s' % tag, AH(r) == 0x80 and CF(r) and t < 60, msg(r, t))


# =============================================================================== the count a failed transfer returns
def t_alatp():
    E = RV['M8']()
    dev = E['Dev']('zip', E['zip_image']())
    m = E['bootm'](E['Ide'](dev))
    dl = m.mem(PH('ZIP_DRV'), 1)[0]
    go = lambda ah, n, cx=1, dl=dl: m.int(0x13, ax=ah << 8 | n, bx=0, cx=cx, dx=dl, es=0x2000, max_insn=20_000_000)
    show = lambda r: 'AH=%02X CF=%d AL=%02X' % (AH(r), CF(r), r['ax'] & 255)
    r = go(2, 40)
    if AH(r):
        cnr('H94-ALATP', 'the Zip does not read: ' + show(r)); return
    check('H94-ALATP-CTL1 Zip: 40 good sectors: AL = 40', not CF(r) and r['ax'] & 255 == 40, show(r))
    dev.bad = {35}
    r = go(2, 40)
    good = m.mem(0x20000, 32 * 512) == bytes(dev.media[:32 * 512])
    check('H94-ALATPa Zip: 40 sectors, the 36th bad: AL = the 32 that arrived', AH(r) and CF(r) and r['ax'] & 255 == 32 and good, show(r))
    r = go(4, 40)
    check('H94-ALATP-CTL2 Zip: AH=04h over it fails, AL kept', AH(r) and CF(r) and r['ax'] & 255 == 40, show(r))
    r = go(3, 4, cx=33)
    check('H94-ALATPb Zip: AH=03h to sector 33 of a 32-sector track: 04h, AL = 0', AH(r) == 4 and CF(r) and not r['ax'] & 255, show(r))
    media, dev.media = dev.media, None
    r = go(2, 5)
    check('H94-ALATPc Zip: no disk in the drive: an error, AL = 0', AH(r) and CF(r) and not r['ax'] & 255, show(r))
    dev = E['Dev']('cd', E['eltorito_iso'](2))
    m = E['bootm'](E['Ide'](dev), cd=1)
    if not E['run19'](m):
        cnr('H94-ALATPd', 'the CD did not boot'); return
    dev.bad = {20 + 2}                           # the emulated floppy starts at CD sector 20: its sectors 8-11
    r = m.int(0x13, ax=0x020A, bx=0, cx=1, dx=0, es=0x2000, max_insn=20_000_000)
    check('H94-ALATPd emulated floppy: 10 sectors, the 9th bad: AL = 8', AH(r) and CF(r) and r['ax'] & 255 == 8, show(r))
    r = m.int(0x13, ax=0x0203, bx=0, cx=(80 << 8) | 1, dx=0, es=0x2000, max_insn=20_000_000)
    check('H94-ALATPe emulated floppy: cylinder 80: 04h, AL = 0', AH(r) == 4 and CF(r) and not r['ax'] & 255, show(r))


TESTS = (('H94-ATAWT', t_atawt), ('H94-ALATP', t_alatp))
for w in WANT:
    if w not in [t[0] for t in TESTS]:
        cnr(w, 'no such row')
for tid, fn in TESTS:
    if WANT and tid not in WANT:
        continue
    try:
        fn()
    except Exception:                            # a test that crashed did not run: never a pass
        cnr(tid, 'exception: ' + ' / '.join(traceback.format_exc().strip().splitlines()[-3:]))
print('RESULT test_hunt094: %d PASS, %d FAIL, %d COULD-NOT-RUN' % (T['PASS'], T['FAIL'], T['COULD-NOT-RUN']))
sys.exit(1 if T['FAIL'] else (2 if T['COULD-NOT-RUN'] else 0))
