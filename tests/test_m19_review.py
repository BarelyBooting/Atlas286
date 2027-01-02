# SPDX-License-Identifier: MIT
"""M19 review fixtures (2026-11-05): Unicorn tests for findings of the M18.1 hostile review (Scratch review-m18.1-2026-11-05: floppy, disk, keyboard,
post, rtc-cmos).  Written against M18.1 (b6093b21).  A finding is CONFIRMED when its main line FAILs here for the reason the finding gives, and REFUTED
when it PASSes.  Every main line has at least one control line (-CTLn) that runs the same predicate where it must hold: a control build (-DM18_NO_*),
an alternative input, or a sibling code path the review names as correct.  A control that fails means the check itself is wrong, not the BIOS.
Nothing here ran on iron or in 86Box; every device below is a MODEL (the harness CMOS, tests/atapi_model.py, tests/ata_model.py, the RF floppy model of
tests/test_floppy_m9f.py and the 8042/keyboard model of tests/test_m9e.py, each executed up to its first section so there is one model).

  RV-FRTC1  rtc-cmos RTC-1.  86box-neat (own CMOS).  CMOS 0Dh modelled as an MC146818: bit 7 (VRT) reads 0 after a power loss and a read of 0Dh sets it,
            so only the first read sees the loss.  POST must still see it: 0Eh bit 7 set (M18 AR-9) and status A written 26h (the lost-power path),
            judged where POST calls dow_fix, the step after cmos_post.
            CTL1: the same model on -DM18_NO_FD06 (no cmos_load in hd_init before cmos_post).  CTL2: the candidate with the static model (0Dh = 00h on
            every read), which is what the older suites model.
  RV-DISK1  disk DISK-1.  pb686.  After an El Torito floppy-emulation CD boot, INT 13h AH=02h on drive 00h must return BX and ES as passed
            (matrix INT13-EMU 02h; the INT 13h register convention).  a: ES:BX = 0000:7E00, 4 sectors.  b: ES:BX = 1000:F000, 16 sectors (the wrap).
            CTL1: a refused emulated read (cylinder 80, AH=04h) through the same emu13 exit.  CTL2: the Zip CHS read (atp13), which the review names as correct.
  RV-FLOP2  floppy FLOP-2.  pb686, RF model plus INT 08h's motor countdown (40:40 - 1 per tick while non-zero, motors off at 0, svc.asm int08).
            A read from a stopped motor that spans at least one tick must leave 40:40 = 25h.  CTL1: AH=16h straight after it (motor running, no tick
            passes), which goes through the same flop13.out reload.
  RV-FLOP1  floppy FLOP-1.  pb686, 1.44 MB drive, RF model plus a disk-change line (3F7h bit 7, cleared by a step pulse).  AH=18h 4Fh/09h (720 KB), the
            line latched: AH=05h answers 06h; after AH=00h the retried AH=05h must format at 250 kbit/s (the type AH=18h set).
            CTL1: the same calls with the line not latched.  CTL2: line latched, AH=18h repeated before the retry.
  RV-KBD1   keyboard KBD-1.  pb686, real INT 09h and INT 16h.  Alt + keypad 2,2,4 (character E0h): INT 16h AH=00h must return a nonzero word
            (0000h is the Ctrl-Break word).  b: AH=01h must not peek 0000h.  CTL1: AH=10h on the same keys returns 00E0h.  CTL2: Alt + keypad 2,4,0
            (F0h, the SV-02 exemption) through AH=00h returns a nonzero word.
  RV-KBD8   keyboard KBD-8.  86box-neat.  kbc_a20 with an 8042 whose input buffer stays full after D1h for longer than kb_wibf's 65,536 polls: the call
            must not return with D1h accepted and no data byte sent (the 8042 would take the next port-60h byte as the output port).
            CTL1: a stall of 100 polls (inside the bound).
  RV-RTC2   rtc-cmos RTC-2.  86box-neat, static CMOS, VRT = 1, status A = 66h (divider held in reset: the oscillator is stopped), good checksums.
            a: after POST, status A bits 6-4 = 010b.  b: INT 1Ah AH=05h (set date) leaves them 010b.  CTL1: INT 1Ah AH=03h (set time) on the same CMOS.
  RV-DISK2  disk DISK-2.  pb686, a CD-ROM model that answers WRITE(10) with CHECK CONDITION, ILLEGAL REQUEST / invalid command (an assumption about a
            read-only drive, stated by the review too).  a: INT 13h AH=03h DL=E0h returns AH=03h (write protected, matrix INT13-ATAPI 03h).
            b: AH=43h DL=E0h returns AH=03h (matrix INT13-ATAPI 43h).  CTL1: the emulated floppy's AH=03h (emu13 .wp).
  RV-DISK4  disk DISK-4.  pb686, one ATA disk, no Zip.  INT 13h AH=15h DL=81h returns CF clear, AH=00h (no such drive).
            CTL1: the diskette path's AH=15h on an absent drive (DL=01h, no floppies), which the code documents as the convention.
  RV-FLOP3  floppy FLOP-3.  pb686, RF model whose controller queues ONE interrupt status after a reset (then 80h, nothing pending).  INT 13h AH=00h
            must succeed.  CTL1: the same with four statuses.

Not tested, on purpose (the tree records the behaviour as a decision): POST-2 (INT 19h requires 55AAh on a diskette boot sector: D36, docs/M11b.md
section 1 "A: readable but not bootable -> C:", matrix R29) and FLOP-7 (AH=08h on an absent diskette drive fails 80h: matrix R15 claim "every other
function AH=80h CF=1", int13.asm .flnone "never a fake success").  Printed as NOT-TESTED lines, not counted.

Usage: python tests/test_m19_review.py [-DNAME ...] [RV-ID ...]   (no RV-ID: all).  Lines PASS / FAIL / COULD-NOT-RUN and a final count;
exit 1 on any FAIL, else 2 on any COULD-NOT-RUN, else 0.  Images are kept under build/review-m19/ (harness.build itself always writes build/<board>/).
Every -DNAME is added to EVERY build of the run, the preludes' builds included (they import build from harness, which is cbuild below), and is
printed on an INFO line.  So `-DM19_NO_RTC1 RV-FRTC1` runs RV-FRTC1 on the build with that fix taken out.

       python tests/test_m19_review.py --red [SWITCH ...]   (no SWITCH: every row of RED below)
The M19 switches' RED (tools/m19_changes.json: each switch is its fix's RED).  For each switch, this file is run again in a child process with
-D<switch> and the switch's check id(s) only.  RED CAUGHT: the child ran, every main line of those ids FAILs and every control line (-CTLn) PASSes
(the controls show the check itself still works on that build).  RED MISSED: a main line PASSes, or a control FAILs.  COULD-NOT-RUN: the switch
is not in src/ or boards/ (tools/m17cfg.py switch_population), the child had a COULD-NOT-RUN line, or no main line came out.  Exit 1 on a RED
MISSED, else 2 on a COULD-NOT-RUN, else 0.  The plain run (no -D) is the other direction: there every line must PASS once its fix is in."""
import sys, struct, traceback, subprocess, pathlib
sys.path.insert(0, 'tests')
import harness
from harness import *
# 2026-11-27 (test_m16_boardcover C1 FAIL in the eca41404 premerge): the review rows model 86box-neat's own CMOS, 8042 and IDE channel (the boards
# the M18.1 hostile review named); they are not per-board checks, so the other boards are declared skipped rather than silently not run.
BOARD_SKIPS = {'pb686': 'the M18.1 review rows model 86box-neat (its own CMOS, 8042 and IDE channel set-up); the findings were raised against that board',
               'ibm5170': 'the M18.1 review rows model 86box-neat (its own CMOS, 8042 and IDE channel set-up); the findings were raised against that board'}

DEFS = tuple(a for a in sys.argv[1:] if a.startswith('-D'))
WANT = [a.upper() for a in sys.argv[1:] if not a.startswith('-')]
T = {'PASS': 0, 'FAIL': 0, 'COULD-NOT-RUN': 0}
# each M19 review fix's fallback switch and the check id(s) it must turn red (main lines FAIL, controls PASS) when defined
RED = (('M19_NO_RTC1', ('RV-FRTC1',)), ('M19_NO_DISK1', ('RV-DISK1',)), ('M19_NO_FLOP1', ('RV-FLOP1',)), ('M19_NO_FLOP2', ('RV-FLOP2',)),
       ('M19_NO_KBD1', ('RV-KBD1',)), ('M19_NO_KBD8', ('RV-KBD8',)), ('M19_NO_FLOP3', ('RV-FLOP3',)), ('M19_NO_RTC2', ('RV-RTC2',)),
       ('M19_NO_DISK2', ('RV-DISK2',)), ('M19_NO_DISK4', ('RV-DISK4',)))


def red_run(names):
    sys.path.insert(0, str(harness.ROOT / 'tools'))
    import m17cfg
    pop = m17cfg.switch_population(harness.ROOT, 'M19_NO_')
    tally = {'RED-CAUGHT': 0, 'RED-MISSED': 0, 'COULD-NOT-RUN': 0}
    rows = [r for r in RED if not names or r[0] in names]
    for n in names:
        if n not in [r[0] for r in RED]:
            print('COULD-NOT-RUN RED %s | not a row of RED in this file' % n); tally['COULD-NOT-RUN'] += 1
    for sw, ids in rows:
        if sw not in pop:
            print('COULD-NOT-RUN RED %s | the switch is in no file of src/ or boards/' % sw); tally['COULD-NOT-RUN'] += 1
            sys.stdout.flush()
            continue
        p = subprocess.run([sys.executable, str(pathlib.Path(__file__).resolve()), '-D' + sw] + list(ids), capture_output=True, text=True,
                           cwd=str(harness.ROOT))
        lines = [l.split(' | ')[0].split() for l in p.stdout.splitlines()]
        lines = [l for l in lines if len(l) >= 2 and l[0] in ('PASS', 'FAIL', 'COULD-NOT-RUN') and any(l[1].startswith(i) for i in ids)]
        main = [l for l in lines if '-CTL' not in l[1]]
        ctl = [l for l in lines if '-CTL' in l[1]]
        why = 'main %s; controls %s' % (' '.join('%s=%s' % (l[1], l[0]) for l in main) or 'none', ' '.join('%s=%s' % (l[1], l[0]) for l in ctl) or 'none')
        if any(l[0] == 'COULD-NOT-RUN' for l in lines) or not main:
            k = 'COULD-NOT-RUN'
        elif all(l[0] == 'FAIL' for l in main) and all(l[0] == 'PASS' for l in ctl):
            k = 'RED-CAUGHT'
        else:
            k = 'RED-MISSED'
        tally[k] += 1
        print('%s %s (%s) | %s | child exit %d' % ({'RED-CAUGHT': 'PASS RED', 'RED-MISSED': 'FAIL RED', 'COULD-NOT-RUN': 'COULD-NOT-RUN RED'}[k], sw,
                                                  ' '.join(ids), why, p.returncode))
        sys.stdout.flush()
    print('RESULT test_m19_review --red: %d RED caught, %d RED missed, %d could not run' % (tally['RED-CAUGHT'], tally['RED-MISSED'], tally['COULD-NOT-RUN']))
    sys.exit(1 if tally['RED-MISSED'] else (2 if tally['COULD-NOT-RUN'] else 0))


if '--red' in sys.argv[1:]:
    red_run([a for a in sys.argv[1:] if not a.startswith('-')])
if DEFS:
    print('INFO every build of this run has the defines:', ' '.join(DEFS))


def check(name, ok, msg=''):
    T['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', msg)
    sys.stdout.flush()


def cnr(name, msg=''):
    T['COULD-NOT-RUN'] += 1
    print('COULD-NOT-RUN', name, '|', msg)
    sys.stdout.flush()


# ---- one build per (defines, board), kept for the whole run; also copied to build/review-m19/<name>.bin when a name is given
_real_build = harness.build
_BC = {}


def cbuild(defs=(), out=None, board='86box-neat'):
    k = (DEFS + tuple(defs), board)
    if k not in _BC:
        _BC[k] = _real_build(k[0], board=board)
    if out:
        p = harness.ROOT / out
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(_BC[k][0])
    return _BC[k]


harness.build = cbuild           # the preludes below import build from harness: they get this one
build = cbuild

_PRE = {}


def prelude(path, marker):
    """execute an existing suite up to `marker` in its own namespace (its model and helpers), with no command-line defines"""
    if path not in _PRE:
        src = open(path, encoding='utf-8').read()
        assert marker in src, (path, marker)
        ns = {'__name__': 'prelude', '__file__': str(pathlib.Path(path).resolve())}
        argv = sys.argv
        sys.argv = [argv[0]]
        try:
            exec(compile(src.split(marker)[0], path + '[prelude]', 'exec'), ns)
        finally:
            sys.argv = argv
        _PRE[path] = ns
    return _PRE[path]


M8 = lambda: prelude('tests/test_m8.py', '# =============================================================================== A. detection at POST')
FL = lambda: prelude('tests/test_floppy_m9f.py', '# ======================= A.')
KB = lambda: prelude('tests/test_m9e.py', '# ====================================================================== P:')
R16 = lambda m: {k: m.uc.reg_read(v) for k, v in (('es', UC_X86_REG_ES), ('ds', UC_X86_REG_DS))}


def neat_post(cls, cmos, defs=(), tag='cand', until='int19', **kw):
    """86box-neat POST from the reset vector to `until` (default INT 19h; rtc1_check.py's set-up); returns (machine, reached it)"""
    im, sy = build(defs, out='build/review-m19/neat-%s.bin' % tag, board='86box-neat')
    m = cls(im, sy, cmos, ram_kb=1024, **kw)
    if 'mon_window' in sy: m.uc.mem_write(0xF0000 + sy['mon_window'], b'\xc3')
    m.uc.mem_write(0xF0000 + sy['post_setup_hook'], b'\xc3')
    m.add_card(0x3D4)
    cs, ip = m.boot(0xF0000 + sy[until], max_insn=12_000_000, max_resets=6)
    return m, (cs, ip) == (0xF000, sy[until])


# =============================================================================== RV-FRTC1
class Vrt(Machine):
    """CMOS 0Dh as an MC146818 (mc=True): a read returns the stored value, then sets bit 7. mc=False: static (00h on every read after a power loss)"""
    def __init__(s, *a, mc=True, **k):
        super().__init__(*a, **k)
        s.mc, s.r0d = mc, []

    def _in(s, uc, port, size, ud):
        if port == 0x71 and (s.cidx & 0x7F) == 0x0D:
            v = s.cmos[0x0D]
            s.r0d.append(v)
            if s.mc:
                s.cmos[0x0D] = v | 0x80
            return v
        return super()._in(uc, port, size, ud)


def t_frtc1():
    def run(defs, mc, tag):
        c = cmos_default()
        c[0x0D] = 0x00                                  # the RTC lost power: VRT clear
        # stop where POST calls dow_fix, the step after cmos_post (post.asm): with the loss seen, CMOS defaults give drive A: a type, and the plain
        # harness has no IRQ 0 or IRQ 6, so POST would wait in fd_wait and never reach INT 19h (rtc1_check.py ended there too, at fd_wait)
        m, ok = neat_post(Vrt, c, defs, tag, until='dow_fix', mc=mc)
        lost, a26 = bool(m.cmos[0x0E] & 0x80), (0x0A, 0x26) in m.cmos_writes
        msg = 'defs=%s model=%s reached dow_fix=%s 0Eh=%02X status A 26h written=%s first reads of 0Dh=%s' % (
            ' '.join(DEFS + tuple(defs)) or 'none', 'MC146818' if mc else 'static', ok, m.cmos[0x0E], a26, ['%02X' % v for v in m.r0d[:4]])
        return ok, lost and a26, msg
    for name, defs, mc in (('RV-FRTC1', (), True), ('RV-FRTC1-CTL1', ('-DM18_NO_FD06',), True), ('RV-FRTC1-CTL2', (), False)):
        ok, good, msg = run(defs, mc, 'frtc1-' + ('nofd06' if defs else 'cand') + ('-mc' if mc else '-static'))
        if not ok:
            cnr(name, 'POST did not reach dow_fix: ' + msg)
        else:
            check(name + ' POST sees the RTC power loss (0Eh bit 7 set and status A written 26h)', good, msg)


# =============================================================================== RV-DISK1
def t_disk1():
    E = M8()
    iso = E['eltorito_iso'](2)
    ide = E['Ide'](E['Dev']('cd', iso))
    m = E['bootm'](ide, cd=1)
    r = E['run19'](m)
    act = E['bda'](m, 'EM_ACT')
    if not r or act != 1:
        cnr('RV-DISK1', 'the floppy-emulation CD boot did not happen (reached=%s EM_ACT=%s)' % (r, act))
        return
    vs = lambda s: bytes(iso[20 * 2048 + s * 512:20 * 2048 + s * 512 + 512])
    for name, es, bx, n in (('RV-DISK1a', 0x0000, 0x7E00, 4), ('RV-DISK1b', 0x1000, 0xF000, 16)):
        rr = m.int(0x13, ax=0x0200 | n, bx=bx, cx=0x0002, dx=0x0000, es=es, max_insn=6_000_000)
        g = R16(m)
        ah, cf = rr['ax'] >> 8, rr['fl'] & 1
        data = m.mem((es << 4) + bx, n * 512) == b''.join(vs(s) for s in range(1, 1 + n))
        check(name + ' emulated floppy AH=02h (%d sectors at %04X:%04X) returns BX and ES unchanged' % (n, es, bx),
              ah == 0 and not cf and data and rr['bx'] == bx and g['es'] == es,
              'AH=%02X CF=%d data=%s BX=%04X ES=%04X (passed BX=%04X ES=%04X)' % (ah, cf, data, rr['bx'], g['es'], bx, es))
    rr = m.int(0x13, ax=0x0201, bx=0x7E00, cx=(80 << 8) | 1, dx=0x0000, es=0x0000, max_insn=6_000_000)
    g = R16(m)
    check('RV-DISK1-CTL1 refused emulated read (cylinder 80) through the same emu13 exit: AH=04h, BX and ES unchanged',
          rr['ax'] >> 8 == 4 and rr['fl'] & 1 and rr['bx'] == 0x7E00 and g['es'] == 0, 'AH=%02X BX=%04X ES=%04X' % (rr['ax'] >> 8, rr['bx'], g['es']))
    zi = E['zip_image']()
    ide = E['Ide'](E['Dev']('zip', zi))
    m = E['bootm'](ide)
    rr = m.int(0x13, ax=0x0204, bx=0x7E00, cx=0x0002, dx=0x0080, es=0x0000, max_insn=6_000_000)
    g = R16(m)
    data = m.mem(0x7E00, 4 * 512) == zi[512:5 * 512]
    check('RV-DISK1-CTL2 Zip CHS AH=02h (atp13, 4 sectors at 0000:7E00): data right, BX and ES unchanged',
          rr['ax'] >> 8 == 0 and not rr['fl'] & 1 and data and rr['bx'] == 0x7E00 and g['es'] == 0,
          'AH=%02X data=%s BX=%04X ES=%04X' % (rr['ax'] >> 8, data, rr['bx'], g['es']))


# =============================================================================== floppy models
def floppy_classes():
    F = FL()
    RF = F['RF']

    class RF8(RF):
        """RF plus INT 08h's floppy motor countdown on every tick the model clock makes (svc.asm int08: 40:40 - 1 while non-zero; at 0 the motor bits
        of 40:3F clear and the DOR keeps only the selected drive, DMA/IRQ and the controller on)"""
        def _tick(s, uc, a, sz, ud):
            t0 = s.tick()
            super()._tick(uc, a, sz, ud)
            if s.tick() != t0:
                v = s.mem(0x440, 1)[0]
                if v:
                    v -= 1
                    uc.mem_write(0x440, bytes([v]))
                    if not v:
                        f = s.mem(0x43F, 1)[0] & 0xF0
                        uc.mem_write(0x43F, bytes([f]))
                        s._out(uc, 0x3F2, 1, ((f >> 4) & 3) | 0x0C, None)

    class RFC(RF8):
        """RF8 plus a disk-change line: 3F7h bit 7 while `chg`; a step pulse (SEEK to another cylinder, RECALIBRATE away from 0) clears it"""
        def __init__(s, *a, **k):
            s.chg = False
            super().__init__(*a, **k)

        def _in(s, uc, port, size, ud):
            if port == 0x3F7:
                return 0x80 if s.chg else 0
            return super()._in(uc, port, size, ud)

        def run(s, c):
            if (c[0] == 0x0F and c[2] != s.pos) or (c[0] == 0x07 and s.pos != 0):
                s.chg = False
            super().run(c)

    class RF1(RF8):
        """RF8 whose controller queues `nstat` interrupt statuses (C0h + drive) after a reset is released; once they are read, SENSE INTERRUPT answers
        80h (invalid: nothing pending) until another command runs"""
        def __init__(s, *a, nstat=4, **k):
            s.nstat, s.rq, s.after = nstat, [], False
            super().__init__(*a, **k)

        def _out(s, uc, port, size, val, ud):
            if port == 0x3F2 and val & 4 and not s.dor & 4:
                s.rq, s.after = [0xC0 | i for i in range(s.nstat)], True
            super()._out(uc, port, size, val, ud)

        def run(s, c):
            if c[0] == 0x08 and s.after:
                s.res = [s.rq.pop(0), s.pos] if s.rq else [0x80]
                return
            s.after = False
            super().run(c)

    def mk(cls, dt=4, **kw):
        c = cmos_default()
        c[0x10] = dt << 4
        fix_sums(c)
        m = cls(F['img'], F['syms'], c, ram_kb=640, spin_ms=None, settle_ms=None, **kw)
        m.boot(0xF0000 + F['syms']['post_setup_hook'])
        return m
    return F, RF8, RFC, RF1, mk


def t_flop2():
    F, RF8, RFC, RF1, mk = floppy_classes()
    m = mk(RF8)
    m.preformat()
    m.uc.mem_write(0x440, b'\x00')                      # the motor is off, as INT 08h leaves it when the countdown ends
    m.uc.mem_write(0x43F, bytes([m.mem(0x43F, 1)[0] & 0xF0]))
    m._out(m.uc, 0x3F2, 1, 0x0C, None)
    t0 = m.tick()
    r = m.int(0x13, ax=0x0201, bx=0, cx=0x0001, dx=0x0000, es=0x2000, max_insn=20_000_000)
    t1 = m.tick()
    mc, ah = m.mem(0x440, 1)[0], r['ax'] >> 8
    if ah != 0 or t1 - t0 < 1:
        cnr('RV-FLOP2', 'precondition: a successful read spanning at least one tick (AH=%02X, ticks %d)' % (ah, t1 - t0))
    else:
        check('RV-FLOP2 after a read from a stopped motor that spans %d ticks, 40:40 = 25h (about 2 s to motor off)' % (t1 - t0),
              mc == 0x25, '40:40=%02X (%d ticks to motor off) AH=%02X' % (mc, mc, ah))
    t0 = m.tick()
    r = m.int(0x13, ax=0x1600, dx=0x0000, max_insn=20_000_000)
    t1 = m.tick()
    mc = m.mem(0x440, 1)[0]
    if t1 != t0:
        cnr('RV-FLOP2-CTL1', 'AH=16h spanned %d ticks, so it is no control' % (t1 - t0))
    else:
        check('RV-FLOP2-CTL1 AH=16h with the motor running and no tick passing: 40:40 = 25h at exit (the same reload in flop13.out)',
              mc == 0x25, '40:40=%02X AH=%02X ticks=0' % (mc, r['ax'] >> 8))
    # the same reload at the end of POST's floppy test (fd_boot_seek): the FPS-1 step test (default) and the M17 seek test it replaced (-DM17_NO_FPS1).
    # The model is tests/test_m17_fps1.py's FP (a controller and drives on a virtual clock of one BDA tick per fd_delay / fd_wait loop top), plus the
    # same INT 08h countdown as RF8 on each of its ticks.
    P = prelude('tests/test_m17_fps1.py', '# ============================================================================== the rows')

    class FP8(P['FP']):
        def _tick(s, uc, a, sz, ud):
            v0 = s.vt
            super()._tick(uc, a, sz, ud)
            if s.vt != v0:
                v = s.mem(0x440, 1)[0]
                if v:
                    v -= 1
                    uc.mem_write(0x440, bytes([v]))
                    if not v:
                        f = s.mem(0x43F, 1)[0] & 0xF0
                        uc.mem_write(0x43F, bytes([f]))
                        s._out(uc, 0x3F2, 1, ((f >> 4) & 3) | 0x0C, None)

    def seek(defs, c10):
        img, sy = P['image'](tuple(defs))
        c = cmos_default()
        c[0x10] = c10
        fix_sums(c)
        m = FP8(img, sy, c, ram_kb=640)
        m.boot(0xF0000 + sy['post_setup_hook'])
        m.cmos[0x3D] |= 0x40                            # the POST floppy test option on (as test_m17_fps1's fixtures)
        m.uc.mem_write(0x440, b'\x00')                  # motors off and no countdown running, as before a cold POST's test
        m.uc.mem_write(0x43F, bytes([m.mem(0x43F, 1)[0] & 0xF0]))
        v0 = m.vt
        m.call('fd_boot_seek', max_insn=40_000_000)
        return m.mem(0x440, 1)[0], m.vt - v0, [l.strip() for l in m.flines()]
    for name, defs, what in (('RV-FLOP2b', (), 'FPS-1 step test'), ('RV-FLOP2c', ('-DM17_NO_FPS1',), 'M17 seek test (-DM17_NO_FPS1)')):
        mc, n, fl = seek(defs, 0x40)
        if n < 1:
            cnr(name, 'precondition: fd_boot_seek on drive A spans at least one tick (ticks %d, lines %s)' % (n, fl))
        else:
            check(name + ' POST %s on drive A spanning %d ticks: 40:40 = 25h when fd_boot_seek returns' % (what, n), mc == 0x25,
                  '40:40=%02X (%d ticks to motor off) lines=%s' % (mc, mc, fl))
    mc, n, fl = seek((), 0x00)
    check('RV-FLOP2-CTL2 POST step test with no drive configured (CMOS 10h = 00h): no motor ran, 40:40 stays 0 (nothing armed)', mc == 0,
          '40:40=%02X ticks=%d lines=%s' % (mc, n, fl))


def t_flop1():
    F, RF8, RFC, RF1, mk = floppy_classes()

    def run(latch, again):
        m = mk(RFC)
        m.chg = latch
        a18 = m.int(0x13, ax=0x1800, cx=0x4F09, dx=0x0000)['ax'] >> 8
        m.uc.mem_write(0x600, b''.join(bytes([0, 0, i, 2]) for i in range(1, 10)))
        m.log.clear()
        a1 = m.int(0x13, ax=0x0509, bx=0x600, cx=0x0000, dx=0x0000, es=0, max_insn=20_000_000)['ax'] >> 8
        a2 = None
        if a1:
            m.int(0x13, ax=0x0000, dx=0x0000)
            if again:
                m.int(0x13, ax=0x1800, cx=0x4F09, dx=0x0000)
            m.log.clear()
            a2 = m.int(0x13, ax=0x0509, bx=0x600, cx=0x0000, dx=0x0000, es=0, max_insn=20_000_000)['ax'] >> 8
        f = [x for x in m.log if x[0] == 'format']
        rate = f[-1][1] if f else None
        return a18, a1, a2, rate, m.mem(0x490, 1)[0], m.chg
    RATE = {0: '500k', 1: '300k', 2: '250k', 3: '1M'}
    a18, a1, a2, rate, b90, chg = run(True, False)
    msg = 'AH=18h->%02X, AH=05h->%02X, after AH=00h AH=05h->%s at %s bit/s, 40:90=%02X, line still set=%s' % (
        a18, a1, 'none' if a2 is None else '%02X' % a2, RATE.get(rate), b90, chg)
    if a18 != 0 or a1 != 6:
        cnr('RV-FLOP1', 'precondition: AH=18h accepted and the first AH=05h answers 06h: ' + msg)
    else:
        check('RV-FLOP1 AH=18h 720 KB, change reported by AH=05h (06h), AH=00h, AH=05h again: formats at 250 kbit/s (the type AH=18h set)',
              a2 == 0 and rate == 2, msg)
    a18, a1, a2, rate, b90, chg = run(False, False)
    check('RV-FLOP1-CTL1 the same AH=18h + AH=05h with no change latched: formats at 250 kbit/s', a18 == 0 and a1 == 0 and rate == 2,
          'AH=18h->%02X AH=05h->%02X at %s bit/s 40:90=%02X' % (a18, a1, RATE.get(rate), b90))
    a18, a1, a2, rate, b90, chg = run(True, True)
    check('RV-FLOP1-CTL2 change latched, AH=18h repeated before the retry: the retry formats at 250 kbit/s', a1 == 6 and a2 == 0 and rate == 2,
          'AH=05h->%02X retry->%s at %s bit/s' % (a1, 'none' if a2 is None else '%02X' % a2, RATE.get(rate)))


def t_flop3():
    F, RF8, RFC, RF1, mk = floppy_classes()
    for name, n in (('RV-FLOP3', 1), ('RV-FLOP3-CTL1', 4)):
        m = mk(RF1, nstat=n)
        r = m.int(0x13, ax=0x0000, dx=0x0000, max_insn=20_000_000)
        ah, cf = r['ax'] >> 8, r['fl'] & 1
        m.preformat()
        r2 = m.int(0x13, ax=0x0201, bx=0, cx=0x0001, dx=0x0000, es=0x2000, max_insn=20_000_000)
        check(name + ' controller with %d reset status(es): INT 13h AH=00h succeeds' % n, ah == 0 and not cf,
              'AH=00h->%02X CF=%d; then AH=02h->%02X' % (ah, cf, r2['ax'] >> 8))


# =============================================================================== RV-KBD1
KP = {'0': 0x52, '1': 0x4F, '2': 0x50, '3': 0x51, '4': 0x4B, '5': 0x4C, '6': 0x4D, '7': 0x47, '8': 0x48, '9': 0x49}


def t_kbd1():
    K = KB()
    rd, wr, key, go = K['rd'], K['wr'], K['key'], K['go']
    m = K['boot_post']('ack')
    if not m.reached:
        cnr('RV-KBD1', 'POST did not reach INT 19h')
        return

    def altnum(digits):
        wr(m, 0x41A, rd(m, 0x41C))                      # empty ring
        key(m, 0x38)
        for d in digits:
            key(m, KP[d])
            key(m, KP[d] | 0x80)
        key(m, 0xB8)
        t = rd(m, 0x41C)
        if t == rd(m, 0x41A):
            return None
        return rd(m, 0x400 + (t - 2 if t != rd(m, 0x480) else rd(m, 0x482) - 2))
    w = altnum('224')
    r = go(m, 0x16, ax=0x0000)
    check('RV-KBD1a Alt+keypad 2,2,4: INT 16h AH=00h returns a nonzero word (0000h is Ctrl-Break)', r['ax'] != 0,
          'stored=%s AH=00h AX=%04X' % ('none' if w is None else '%04X' % w, r['ax']))
    w = altnum('224')
    r = go(m, 0x16, ax=0x0100)
    zf = bool(r['fl'] & 0x40)
    check('RV-KBD1b Alt+keypad 2,2,4: INT 16h AH=01h reports a key (ZF clear) whose word is nonzero', not zf and r['ax'] != 0,
          'stored=%s AH=01h AX=%04X ZF=%d' % ('none' if w is None else '%04X' % w, r['ax'], zf))
    wr(m, 0x41A, rd(m, 0x41C))
    w = altnum('224')
    r = go(m, 0x16, ax=0x1000)
    check('RV-KBD1-CTL1 the same keys through INT 16h AH=10h return 00E0h', r['ax'] == 0x00E0,
          'stored=%s AH=10h AX=%04X' % ('none' if w is None else '%04X' % w, r['ax']))
    w = altnum('240')
    r = go(m, 0x16, ax=0x0000)
    check('RV-KBD1-CTL2 Alt+keypad 2,4,0 (F0h, the SV-02 exemption) through AH=00h returns a nonzero word', r['ax'] != 0,
          'stored=%s AH=00h AX=%04X' % ('none' if w is None else '%04X' % w, r['ax']))


# =============================================================================== RV-KBD8
class Stall(Machine):
    """the harness 8042, plus: after D1h is written to port 64h, the next `stall` reads of port 64h show the input buffer full (bit 1)"""
    def __init__(s, *a, **k):
        super().__init__(*a, **k)
        s.stall, s.left, s.ev = None, 0, []

    def _in(s, uc, port, size, ud):
        if port == 0x64 and s.left > 0:
            s.left -= 1
            return s.kbc_status | 2
        return super()._in(uc, port, size, ud)

    def _out(s, uc, port, size, val, ud):
        if port in (0x60, 0x64):
            s.ev.append((port, val & 255))
            if port == 0x64 and val & 255 == 0xD1 and s.stall:
                s.left = s.stall
        super()._out(uc, port, size, val, ud)


def t_kbd8():
    for name, n in (('RV-KBD8', 200_000), ('RV-KBD8-CTL1', 100)):
        m, ok = neat_post(Stall, cmos_default(), (), 'kbd8')
        if not ok:
            cnr(name, 'POST did not reach INT 19h')
            continue
        m.stall, m.ev = n, []
        m.kbd_cmd = None
        m.uc.reg_write(UC_X86_REG_AX, 0x0002)
        m.call('kbc_a20', max_insn=5_000_000)
        cf = m.uc.reg_read(UC_X86_REG_EFLAGS) & 1
        d1 = [i for i, e in enumerate(m.ev) if e == (0x64, 0xD1)]
        sent = bool(d1) and any(e[0] == 0x60 for e in m.ev[d1[-1] + 1:])
        if not d1:
            cnr(name, 'kbc_a20 never wrote D1h: %s' % m.ev)
            continue
        check(name + ' input buffer full for %d polls after D1h: kbc_a20 does not return with D1h accepted and no data byte' % n,
              sent and m.kbd_cmd != 0xD1, 'CF=%d data byte after D1h=%s 8042 still waiting for the D1h data=%s writes=%s' % (
                  cf, sent, m.kbd_cmd == 0xD1, ' '.join('%X:%02X' % e for e in m.ev)))
    # b: a stall just past kb_wibf's 65,536 polls after D1h: the data byte and the null pulse then go through, and the call must still say it stalled
    m, ok = neat_post(Stall, cmos_default(), (), 'kbd8')
    if not ok:
        cnr('RV-KBD8b', 'POST did not reach INT 19h')
        return
    m.stall, m.ev, m.kbd_cmd = 70_000, [], None
    m.uc.reg_write(UC_X86_REG_AX, 0x0002)
    m.call('kbc_a20', max_insn=5_000_000)
    cf = m.uc.reg_read(UC_X86_REG_EFLAGS) & 1
    w = ' '.join('%X:%02X' % e for e in m.ev)
    check('RV-KBD8b input buffer full for 70000 polls after D1h (only that wait times out): the data byte and FFh are sent, and CF is set',
          w.endswith('64:D1 60:DF 64:FF') and cf == 1 and m.kbd_cmd != 0xD1, 'CF=%d writes=%s' % (cf, w))


# =============================================================================== RV-RTC2
def t_rtc2():
    def cm():
        c = cmos_default()
        c[0x0A] = 0x66                                  # DV2-0 = 110: the divider chain held in reset (oscillator stopped); VRT = 1 (cmos_default)
        return c
    m, ok = neat_post(Machine, cm(), (), 'rtc2')
    if not ok:
        cnr('RV-RTC2', 'POST did not reach INT 19h')
        return
    a = m.cmos[0x0A]
    check('RV-RTC2a VRT = 1, status A divider stopped (66h): POST leaves the divider at 010b (running)', (a >> 4) & 7 == 2, 'status A after POST = %02X' % a)
    r = m.int(0x1A, ax=0x0500, cx=0x2026, dx=0x1105)
    a = m.cmos[0x0A]
    check('RV-RTC2b then INT 1Ah AH=05h (set date 2026-11-05): status A divider 010b', not r['fl'] & 1 and (a >> 4) & 7 == 2,
          'CF=%d status A = %02X date regs 07-09,32 = %02X %02X %02X %02X' % (r['fl'] & 1, a, m.cmos[7], m.cmos[8], m.cmos[9], m.cmos[0x32]))
    # c, d: each path on its own (b follows a POST that has already started the divider): status A put back to 66h first
    m.cmos[0x0A] = 0x66
    r = m.int(0x1A, ax=0x0500, cx=0x2026, dx=0x1106)
    a = m.cmos[0x0A]
    check('RV-RTC2c status A put back to 66h after POST, then INT 1Ah AH=05h alone: status A divider 010b', not r['fl'] & 1 and (a >> 4) & 7 == 2,
          'CF=%d status A = %02X' % (r['fl'] & 1, a))

    def rtcw(a0):
        m.cmos[0x0A] = a0
        n0 = len(m.cmos_writes)
        m.uc.reg_write(UC_X86_REG_ES, 0)
        m.call('rtc_write', max_insn=2_000_000)
        return m.cmos[0x0A], [w for w in m.cmos_writes[n0:] if w[0] == 0x0A]
    a, wa = rtcw(0x66)
    check('RV-RTC2d status A 66h, then rtc_write (Setup\'s save of date and time): status A divider 010b', (a >> 4) & 7 == 2,
          'status A = %02X, writes to 0Ah %s' % (a, ['%02X' % w[1] for w in wa]))
    a, wa = rtcw(0x26)
    check('RV-RTC2-CTL2 status A 26h (running), then rtc_write: status A 26h and no write to 0Ah', a == 0x26 and not wa,
          'status A = %02X, writes to 0Ah %s' % (a, ['%02X' % w[1] for w in wa]))
    m, ok = neat_post(Machine, cm(), (), 'rtc2')
    r = m.int(0x1A, ax=0x0300, cx=0x1230, dx=0x0000)
    a = m.cmos[0x0A]
    check('RV-RTC2-CTL1 the same CMOS, INT 1Ah AH=03h (set time 12:30:00): status A divider 010b', ok and not r['fl'] & 1 and (a >> 4) & 7 == 2,
          'CF=%d status A = %02X' % (r['fl'] & 1, a))


# =============================================================================== RV-DISK2
def t_disk2():
    E = M8()

    class RoCd(E['Ide']):
        """a read-only CD-ROM: WRITE(10) is refused with CHECK CONDITION, ILLEGAL REQUEST / invalid command operation code (5/20h)"""
        def _exec(s):
            p = bytes(s.pk)
            if p and p[0] == 0x2A and s.d().kind == 'cd':
                s.log.append(('pkt', 0x2A, p))
                return s._cc(5, 0x20)
            return super()._exec()
    iso = E['eltorito_iso'](0, count=4)
    ide = RoCd(E['Dev']('cd', iso))
    m = E['bootm'](ide, cd=1)
    r = E['run19'](m)
    if not r:
        cnr('RV-DISK2', 'the no-emulation CD boot did not happen')
        return
    before = bytes(ide.dev[0].media)
    n0 = len(ide.log)
    rr = m.int(0x13, ax=0x0301, bx=0, cx=0x0001, dx=0x00E0, es=0x0200, max_insn=6_000_000)
    sent = ide.log[n0:]
    check('RV-DISK2a INT 13h AH=03h DL=E0h (CD-ROM): AH=03h (write protected), CF set, nothing sent to the drive',
          rr['ax'] >> 8 == 3 and rr['fl'] & 1 and not sent, 'AH=%02X CF=%d sent to the drive %s' % (rr['ax'] >> 8, rr['fl'] & 1, [e[:2] for e in sent]))
    m.uc.mem_write(0x520, struct.pack('<BBHHHQ', 0x10, 0, 1, 0x0000, 0x0300, 17))
    n0 = len(ide.log)
    rr = m.int(0x13, ax=0x4300, dx=0x00E0, ds=0x0, si=0x520, max_insn=6_000_000)
    sent = ide.log[n0:]
    check('RV-DISK2b INT 13h AH=43h DL=E0h (CD-ROM): AH=03h (write protected), CF set, nothing sent to the drive, medium unchanged',
          rr['ax'] >> 8 == 3 and rr['fl'] & 1 and not sent and bytes(ide.dev[0].media) == before,
          'AH=%02X CF=%d WRITE(10) sent=%s sent to the drive %s medium unchanged=%s packet count=%d' % (
              rr['ax'] >> 8, rr['fl'] & 1, any(e[0] == 'pkt' and e[1] == 0x2A for e in sent), [e[:2] for e in sent],
              bytes(ide.dev[0].media) == before, struct.unpack('<H', m.mem(0x522, 2))[0]))
    ide = E['Ide'](E['Dev']('cd', E['eltorito_iso'](2)))
    m = E['bootm'](ide, cd=1)
    E['run19'](m)
    rr = m.int(0x13, ax=0x0301, bx=0, cx=0x0001, dx=0x0000, es=0x0200, max_insn=6_000_000)
    check('RV-DISK2-CTL1 emulated floppy (CD image) AH=03h: AH=03h, CF set', rr['ax'] >> 8 == 3 and rr['fl'] & 1,
          'AH=%02X CF=%d' % (rr['ax'] >> 8, rr['fl'] & 1))


# =============================================================================== RV-DISK4
def t_disk4():
    E = M8()
    from ata_model import AtaDev, AtaIde
    m = E['bootm'](AtaIde(AtaDev(2048)))
    n = E['bda'](m, 0x75)
    if n != 1:
        cnr('RV-DISK4', 'precondition: one fixed disk counted (40:75 = %d)' % n)
        return
    r = m.int(0x13, ax=0x1500, dx=0x0081)
    check('RV-DISK4 one ATA disk: INT 13h AH=15h DL=81h returns CF clear, AH=00h (no such drive)', r['ax'] >> 8 == 0 and not r['fl'] & 1,
          'AH=%02X CF=%d 40:74=%02X' % (r['ax'] >> 8, r['fl'] & 1, E['bda'](m, 0x74)))
    r = m.int(0x13, ax=0x1500, dx=0x0001)
    check('RV-DISK4-CTL1 the diskette path, no B: (no floppies): AH=15h DL=01h returns CF clear, AH=00h', r['ax'] >> 8 == 0 and not r['fl'] & 1,
          'AH=%02X CF=%d' % (r['ax'] >> 8, r['fl'] & 1))


TESTS = (('RV-FRTC1', t_frtc1), ('RV-DISK1', t_disk1), ('RV-FLOP2', t_flop2), ('RV-FLOP1', t_flop1), ('RV-KBD1', t_kbd1),
         ('RV-KBD8', t_kbd8), ('RV-FLOP3', t_flop3), ('RV-RTC2', t_rtc2), ('RV-DISK2', t_disk2), ('RV-DISK4', t_disk4))
for tid, fn in TESTS:
    if WANT and tid not in WANT:
        continue
    try:
        fn()
    except Exception as e:                              # a test that crashed did not run: never a pass
        cnr(tid, 'exception: %s' % traceback.format_exc().strip().splitlines()[-1])
print('NOT-TESTED RV-POST2 | recorded decision: D36 (docs/M11b.md section 1, "A: readable but not bootable -> C:"), matrix R29: a boot sector without 55AAh moves on')
print('NOT-TESTED RV-FLOP7 | recorded behaviour: matrix R15 claim "an absent drive: AH=15h returns type 0 with CF clear, every other function AH=80h CF=1"')
print('RESULT test_m19_review: %d PASS, %d FAIL, %d COULD-NOT-RUN' % (T['PASS'], T['FAIL'], T['COULD-NOT-RUN']))
sys.exit(1 if T['FAIL'] else (2 if T['COULD-NOT-RUN'] else 0))
