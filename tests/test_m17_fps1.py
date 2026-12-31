# SPDX-License-Identifier: MIT
"""M17 FPS-1 phase 1 (switch M17_NO_FPS1; directive D152, 2026-10-24): the cold-boot floppy step test of POST.
Unicorn (evidence U: a MODEL of a floppy controller and of drives with a physical head; NOT 86Box, NOT iron).
    python tests/test_m17_fps1.py [pb686|86box-neat] [--no-reds]

The design is the engineering specification FPS-1, kept byte-identical at
    <private ledger folder>
sections 1.2 (design H), 1.3 (variations), 5-8 (recalibrate retries, IRQ6 attribution by ST0, data rate first, settle and reversal, bounded waits,
head left at 0, BDA state, warm boot and option Off, type 0 never stepped) and 9 (the POST lines, the owner's wording via D152), AS AMENDED by D153
(the owner, 2026-10-24, <private ledger folder>; where they differ D153 wins):
A1 a fresh ST3 after every settle; A2 success = IC 00b, SE 1, EC 0, US = drive, PCN = cylinder commanded (SE 1 with IC 01b is a failure); A3 data
rate through 3F7h only, never 3F4h; A4 Atlas's own reset, then SENSE INTERRUPT STATUS up to four times, stop at the first 80h; A5 the BDA cylinder
is 0 only after a predicate-meeting completion, else recal-needed; A6 on exit SPECIFY and data rate back to the normal values; A7 WRONG_DRIVE wording.

THE MODEL (class FP below), on a virtual clock that advances one BDA tick (54.925 ms) per pass through the loop tops of fd_delay and fd_wait:
  * a drive has a PHYSICAL head position, an inner stop, a TRK0 sensor that is a function of that position (healthy: cylinder 0 only; stuck on; stuck
    off; asserting at k and below), step-out ignored while TRK0 is true at the outer stop (TEAC FD-235HF, spec 2), a STEP line that can be broken, a
    DIR line that can be stuck, pulses that can be lost, a disk-change latch (set at power-on, cleared by a step with a disk in), and counts every
    step pulse that reaches its cable;
  * the drive select lines come from the DOR (select bits gated by that drive's motor bit), as on the AT adapter;
  * the controller: SPECIFY (SRT), the data rate from CCR 3F7h / DSR 3F4h, SRT scaling with the rate (82077 class) or not (plain 765 clone),
    a recalibrate pulse limit (77 / 79 / 255), SEEK and RECALIBRATE completing after n x SRT with an interrupt status (ST0, PCN) queued and IRQ 6,
    SENSE INTERRUPT STATUS popping that queue (80h when empty), SENSE DRIVE STATUS (ST3 with TRK0 of the selected drive), reset polling statuses
    (plain 765: one; 82077: four, optionally the fourth 400 ms late with its own IRQ), and a log of every command (CONFIGURE included).
Times are judged WORST CASE: an interval between two events counted in ticks is (ticks - 1) x 54.925 ms (the first tick edge can come at once).
One refinement since 0.95 (M19 FPSFAST), used by U20 for the settle only: a step command written before any further tick after a fd_delay ended starts
just after a tick edge (1 ms is allowed for the instructions between), so k further fd_delay edges before the ST3 are at least k x 54.925 - 1 ms after
the COMMAND, of which the step itself takes n x SRT. Where that does not hold, or the wait has no such edge, the rule above stands alone.

ROWS (U = the spec's 11.1 unit rows; GREEN on the full build; the fallback -DM17_NO_FPS1 must FAIL every row marked [D] (discriminating); rows
marked [H] hold on the fallback too and are driven the other way by a negative-control fixture or a BUG_M17_FPS1_* mutant:
NOSETTLE (U20), IC01 (A2), DSR (A3); FPSFAST_ALL of 0.95 (U20, U21)):
  U1  healthy 80-track, 3 ms, head at 0: PASS_RANGE(10), exactly 20 step pulses, head at 0, BDA 40:90 media unknown, 40:94 = 0          [D]
  U2  healthy 40-track type 1: PASS_RANGE(8), 16 pulses                                                                                  [D]
  U3  instant-step emulator, 256 cylinders: PASS_RANGE                                                                                   [D]
  U4  TRK0 stuck true: STUCK_TRUE, no "passed"                                                                                           [D]
  U5  TRK0 stuck false: NO_TRK0 after exactly 2 recalibrates, pulses <= 2 x the part's limit                                             [D]
  U6  STEP line broken: STUCK_TRUE                                                                                                       [D]
  U7  DIR stuck out: STUCK_TRUE                                                                                                          [D]
  U8  DIR stuck in, head at 20: NO_TRK0; U8b the same with the head at 0: LATE_TRK0 (a recalibrate from 0 issues no pulse)          [D]
  U9  early TRK0 by 2: PASS_RANGE and the line says "Alignment not checked" (the honest limit)                                           [D]
      the D3 half (READ ID at cylinder 0 says C = 2) is PHASE 2: printed DEFERRED, never counted as a pass
  U10 one of the 10 outward pulses lost: EARLY_TRK0(1)                                                                                   [D]
  U11 head at cylinder 79, 77-pulse controller: first recalibrate EC, second SE, PASS                                                    [D]
  U12 emulator left at cylinder 255, runtime recalibrate (fd_recal after INT 13h AH=00h): succeeds within 4 recalibrates (spec 5.4)      [D]
  U13 82077, four polling statuses, the fourth 400 ms late: discarded by content, PASS                                                   [D]
  U14 plain 765, a single reset status: PASS, no CONFIGURE sent                                                                          [D]
  U15 no IRQ 6 ever: TIMEOUT line within a bound, the call returns                                                                       [D]
  U16 warm boot (WARM_FLG): zero step pulses, no FDC command, 40:94/95 = FFh (recal needed)                                              [D]
  U17 CMOS type 0 for B: B is never selected and no command names B                                                                      [H, control: B configured]
  U18 change line, disk in, cold boot: line cleared by the test, 40:90 media unknown                                                     [H, control: no disk]
      the third half (the first INT 13h read re-establishes the media) is PHASE 2 / not modelled here: DEFERRED
  U19 a CCR write precedes every SPECIFY, and a CCR write of 250 kbps every RECALIBRATE and SEEK of the test; SRT >= 12 ms (82077)       [D]
  U20 >= 25 ms between the last outward pulse and the first inward one; >= 20 ms between the last pulse and every ST3                    [H, mutant]
  U21 0.95: two tick edges after the recalibrate and after the long step out, one after each single step down: 20 fewer for two drives  [H, mutant]
  F1-F4 the other failure classes: STUCK_FALSE_AT_0, LATE_TRK0, WRONG_DRIVE (attribution by ST0 drive bits), the head left at 0 after a failure  [D]
  V1-V3 variations: option Off (no pulse, no FDC access, no line: D154 I4), unknown CMOS type ("type unknown, not tested"), no "seek OK"      [D]
      (V1 is [H, control: option On] since 2026-10-24: the M16 code was silent with the option Off too, so it holds on the fallback)
  V4  CMOS defaults: 3Dh bit 6 set (the step test On, D154 I2) with the monitor bit as before; V4b the release image: 3Dh = 41h             [D]
  A1  a fresh SENSE DRIVE STATUS after every settle: N + 2 per passing drive (after the recalibrate, at N, at each step-down cylinder)  [D]
  A2  completions with SE = 1 and IC = 01b (abnormal termination, EC clear) on the recalibrate, and on the SEEK N: never a pass     [H, D153 RED; mutant IC01]
  A3  nothing is ever written to 3F4h                                                                                       [H, mutant DSR]
  A6  on exit: a CCR write of drive A's normal rate, then SPECIFY with the fd_dpt bytes of drive A's type, no step command after them      [D]
  W1  the expected strings equal the spec section 9 table, character for character (COULD-NOT-RUN when the spec file is not reachable)
  W1  (since Fable review 2 section 5, D154) against the section 9 table of docs/FPS-1-SPEC.md, which carries the current texts; W1b
      WRONG_DRIVE against D153 A7; W1c every expected line at most 79 characters; L1 every line the fixtures printed at most 79
  H1  Setup item 1.9: the new label and help lines in the image, the old ones not                                                         [D]
  W2  failure lines go through the B3 table: a POSTERR line on the COM1 mirror, the screen line unchanged                                [D]
Exit 1 on a FAIL or a RED not caught; 2 if only COULD-NOT-RUN."""
import sys, re, pathlib, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests'))
from harness import *
import mkhelp
from priv import PH
from unicorn import UC_HOOK_CODE
from unicorn.x86_const import UC_X86_REG_AL, UC_X86_REG_EBX, UC_X86_REG_DS, UC_X86_REG_EFLAGS

SPEC = pathlib.Path(r'<private ledger folder>')
D153 = pathlib.Path(r'<private ledger folder>')
BOARDS = ('pb686', '86box-neat')
args = sys.argv[1:]
board = next((a for a in args if a in BOARDS), 'pb686')
REDS = '--no-reds' not in args
TICK_MS = 54.925
tally = collections.Counter()
def out(kind, name, msg=''):
    tally[kind] += 1
    print(kind, name, '|', msg)
def check(name, ok, msg=''): out('PASS' if ok else 'FAIL', name, msg)

# ---- the spec's section 9 strings, as this suite expects them (W1 compares them with the spec file). B stands for the drive letter, 10 for N, c for the cylinder.
MSG = {
# D144/D146 (Fable review 2 section 5, D154): fixture invalidated by an intentional contract change; semantic assertion retained; no acceptance threshold relaxed.
# PASS_RANGE and NO_TRK0: the Fable review 2 section 5b texts (every POST line at most 79 characters); the spec's own texts were 81 and 85.
    'PASS_RANGE':       'Floppy B: step test passed, TRK0 at cyl 0 only, 0-10. Alignment not checked.',
    'NO_TRK0':          'Floppy B: FAILED - no track 0 signal (absent, unpowered, cable or select fault)',
    'STUCK_TRUE':       'Floppy B: FAILED - track 0 signal stuck on (or head not stepping)',
    'STUCK_FALSE_AT_0': 'Floppy B: FAILED - track 0 signal not held at cyl 0',
    'EARLY_TRK0(c)':    'Floppy B: FAILED - track 0 seen at cyl c (lost step or sensor fault)',
    'LATE_TRK0':        'Floppy B: FAILED - track 0 not seen at cyl 0 (missed step or sensor fault)',
    'WRONG_DRIVE':      'Floppy B: FAILED - unexpected FDC unit in completion',     # D153 A7 (the spec table said "another drive answered")
    'TIMEOUT':          'Floppy controller: FAILED - no response to seek',
    'SKIP_SETUP':       'Floppy B: not tested (Setup)',
    'SKIP_TYPE':        'Floppy B: type unknown, not tested',
}
def line(code, drive=0, n=10, c=None):
    t = MSG[code]
    if code == 'PASS_RANGE': t = t.replace(', 0-10.', f', 0-{n}.')
    if c is not None: t = t.replace('at cyl c ', f'at cyl {c} ')
    return t.replace('Floppy B:', f'Floppy {"AB"[drive]}:')

# ============================================================================== the model
class Drive:
    def __init__(s, cyls=80, phys=0, trk0='healthy', k=0, step_broken=False, dir_stuck=None, lose=None, disk=True, stop=None, st3_dead=False):
        s.cyls, s.phys, s.trk0_mode, s.k = cyls, phys, trk0, k
        s.stop = (cyls + 1) if stop is None else stop     # inner crash stop (FD-235HF: ignores step-in from 81)
        s.step_broken, s.dir_stuck, s.lose, s.disk, s.st3_dead = step_broken, dir_stuck, lose, disk, st3_dead
        s.pulses = []                                     # (ms, 'in'/'out' as commanded, lost?)
        s.chg = True                                      # disk-change latch: set at power-on
    def trk0(s):
        m = s.trk0_mode
        if m == 'stuck_on': return True
        if m == 'stuck_off': return False
        if m == 'early': return s.phys <= s.k
        return s.phys == 0
    def pulse(s, ms, d):
        lost = bool(s.lose and s.lose(s, d))
        s.pulses.append((ms, d, lost))
        if s.disk: s.chg = False                          # a step pulse with a disk clamped clears the latch (spec 8)
        if lost or s.step_broken: return
        d = s.dir_stuck or d
        if d == 'out':
            if s.trk0(): return                           # step-out ignored while TRACK 00 is true (FD-235HF, spec 2)
            s.phys = max(0, s.phys - 1)
        else:
            s.phys = min(s.stop, s.phys + 1)

class FP(Machine):
    LEN = {0x03: 3, 0x04: 2, 0x07: 2, 0x08: 1, 0x0F: 3, 0x10: 1, 0x13: 4, 0x12: 2}
    def __init__(s, image, sy, cmos, ctl='82077', drives=None, limit=None, no_irq=False, wrong_status=False, abnormal=None, **k):
        s.ctl = ctl                                       # '82077' (4 polling statuses), '82077late' (the 4th 400 ms late), '765' (one status, SRT not scaled)
        s.limit = limit or (77 if ctl == '765' else 79)
        s.drives = drives or [Drive(), Drive()]
        s.no_irq, s.wrong_status, s.abnormal = no_irq, wrong_status, abnormal     # abnormal: (op, last command byte or None): that completion ends SE 1, IC 01b, EC 0
        s.dor = 0; s.ccr = 0; s.srt = 0x0; s.cmd = []; s.res = []; s.ist = []; s.pcn = [0, 0, 0, 0]
        s.vt = 0; s.ev = []; s.sched = []; s.irqs = 0; s.cmds = []; s.steps = []      # steps: dict per SEEK/RECAL
        s.scr = []; s.ser = []
        s.edges = 0; s.edge_vt = None                    # fd_delay loop passes (tick edges a delay saw), and the tick the last one was
        super().__init__(image, sy, cmos, **k)
        for sym, op in (('fd_delay', b'\xa1\x6c\x00'), ('fd_wait', b'\xf6\x06\x3e\x00\x80')):
            lo = sy[sym]; blk = bytes(image[lo:lo + 32]); a0 = lo + (blk.find(op) if sym == 'fd_wait' else blk.find(op, blk.find(op) + 1))
            assert bytes(image[a0:a0 + len(op)]) == op, sym
            if sym == 'fd_wait': s.wait_top = a0
            s.uc.hook_add(UC_HOOK_CODE, s._tick, None, 0xF0000 + a0, 0xF0000 + a0)
        s.uc.hook_add(UC_HOOK_CODE, lambda uc, a, z, u: s.scr.append(uc.reg_read(UC_X86_REG_AL)), None, 0xF0000 + sy['putc'], 0xF0000 + sy['putc'])
        s.uc.hook_add(UC_HOOK_CODE, lambda uc, a, z, u: s.ser.append(uc.reg_read(UC_X86_REG_AL)), None, 0xF0000 + sy['post_mirror'], 0xF0000 + sy['post_mirror'])
    # ---- clock
    def ms(s): return s.vt * TICK_MS
    def _tick(s, uc, a, sz, ud):
        if a - 0xF0000 == s.wait_top and s.mem(0x43E, 1)[0] & 0x80: return
        s.vt += 1
        if a - 0xF0000 != s.wait_top: s.edges += 1; s.edge_vt = s.vt
        uc.mem_write(0x46C, ((int.from_bytes(s.mem(0x46C, 2), 'little') + 1) & 0xFFFF).to_bytes(2, 'little'))
        s._due()
    def _due(s):
        now = s.ms()
        for e in sorted([e for e in s.sched if e[0] <= now], key=lambda e: e[0]):
            s.sched.remove(e); e[1]()
    def at(s, ms, fn):
        s.sched.append((ms, fn)); s._due()
    def irq(s):
        if s.no_irq: return
        s.irqs += 1
        s.uc.mem_write(0x43E, bytes([s.mem(0x43E, 1)[0] | 0x80]))
    def post(s, st0, pcn, tag):
        s.ist.append((st0, pcn)); s.ev.append(('status', s.vt, st0, pcn, tag)); s.irq()
    # ---- selection
    def sel(s):
        d = s.dor & 3
        if d < len(s.drives) and s.dor & (0x10 << d) and s.dor & 4: return d
        return None
    def srt_ms(s):
        n = 16 - (s.srt >> 4)
        if s.ctl == '765': return n * 1.0
        return n * {0: 1.0, 1: 1.6, 2: 2.0, 3: 0.5}[s.ccr & 3]
    # ---- ports
    def _in(s, uc, port, size, ud):
        if port == 0x3F4: return 0xD0 if s.res else 0x80
        if port == 0x3F5: return s.res.pop(0) if s.res else 0
        if port == 0x3F7:
            d = s.sel(); return 0x80 if d is not None and s.drives[d].chg else 0
        return super()._in(uc, port, size, ud)
    def _out(s, uc, port, size, val, ud):
        if port == 0x3F2:
            s.ev.append(('dor', s.vt, val))
            if not val & 4: s.cmd, s.res, s.ist = [], [], []; s.pcn = [0, 0, 0, 0]
            elif not s.dor & 4: s._polling()
            s.dor = val
        elif port == 0x3F7: s.ccr = val & 3; s.ev.append(('ccr', s.vt, val))
        elif port == 0x3F4: s.ev.append(('w3f4', s.vt, val))     # D153 A3: on the AT 3F4h is the main status register; a write is recorded, no effect
        elif port == 0x3F5:
            s.cmd.append(val)
            if len(s.cmd) == 1 and val not in s.LEN: s.res = [0x80]; s.cmd = []; s.cmds.append((s.vt, (val,), 'invalid'))
            elif len(s.cmd) == s.LEN.get(s.cmd[0]): c = tuple(s.cmd); s.cmd = []; s.cmds.append((s.vt, c, None)); s.ev.append(('cmd', s.vt, c)); s.run(c)
        else: super()._out(uc, port, size, val, ud)
    def _polling(s):
        t = s.ms()
        if s.ctl == '765':
            s.post(0xC0, 0, 'poll')
        elif s.ctl == '82077late':
            for d in range(3): s.ist.append((0xC0 | d, 0))
            s.ev.append(('status', s.vt, 0xC0, 0, 'poll x3')); s.irq()
            s.at(t + 400, lambda: s.post(0xC3, 0, 'poll late'))
        else:
            for d in range(4): s.ist.append((0xC0 | d, 0))
            s.ev.append(('status', s.vt, 0xC0, 0, 'poll x4')); s.irq()
    def run(s, c):
        op = c[0]
        if op == 0x03: s.srt = c[1] & 0xF0
        elif op == 0x08:
            s.res = list(s.ist.pop(0)) if s.ist else [0x80]
            if s.res[0] == 0x80: s.res = [0x80]
        elif op == 0x04:
            us = c[1] & 3; d = s.sel()
            t0 = d is not None and s.drives[d].trk0() and not s.drives[d].st3_dead
            s.res = [0x20 | (0x10 if t0 else 0) | (c[1] & 7)]
            s.ev.append(('st3', s.vt, us, t0, s.edges))
        elif op == 0x10: s.res = [0x90 if s.ctl != '765' else 0x80]
        elif op in (0x07, 0x0F): s.step(c)
    def step(s, c):
        op, us = c[0], c[1] & 3; d = s.sel(); drv = s.drives[d] if d is not None else None
        t0 = s.ms(); srt = s.srt_ms(); rec = dict(op=op, us=us, tick=s.vt, rate=s.ccr, srt=srt, n=0, dirs=[], drive=d, edges=s.edges, aligned=s.edge_vt == s.vt)
        s.steps.append(rec)
        if s.wrong_status:                                # a stale status of the OTHER drive, Seek End set, arrives first (spec 1.2 WRONG_DRIVE)
            s.wrong_status = False; s.post(0x20 | (us ^ 1), 0, 'other drive')
        if op == 0x0F:
            tgt = c[2]; n = abs(tgt - s.pcn[us]); dr = 'in' if tgt > s.pcn[us] else 'out'
            for i in range(n):
                if drv: drv.pulse(t0 + i * srt, dr)
                rec['dirs'].append(dr)
            rec['n'] = n; s.pcn[us] = tgt
            st0 = 0x20 | (c[1] & 7)
        else:
            n = 0; ok = False
            while n < s.limit:
                if drv is not None and drv.trk0(): ok = True; break
                if drv: drv.pulse(t0 + n * srt, 'out')
                rec['dirs'].append('out'); n += 1
            if not ok and drv is not None and drv.trk0(): ok = True
            rec['n'] = n; s.pcn[us] = 0
            st0 = (0x20 if ok else 0x70) | us
        if s.abnormal and s.abnormal[0] == op and (s.abnormal[1] is None or s.abnormal[1] == c[-1]): st0 = 0x60 | us
        fin = lambda st0=st0, p=s.pcn[us], rec=rec: (rec.__setitem__('done', s.vt), s.post(st0, p, 'seek' if op == 0x0F else 'recal'))
        s.at(t0 + n * srt, fin)
    # ---- views
    def screen(s): return bytes(s.scr).decode('latin1')
    def serial(s): return bytes(s.ser).decode('latin1')
    def flines(s): return [l for l in s.screen().split('\r\n') if l.startswith('Floppy')]
    def pulses(s, d=None): return sum(len(x.pulses) for i, x in enumerate(s.drives) if d is None or i == d)
    def recals(s, us=None): return [r for r in s.steps if r['op'] == 0x07 and (us is None or r['us'] == us)]

IM = {}
SEEN = []          # every "Floppy" line the full build printed in any fixture (L1)
def image(defs=()):
    if defs not in IM: IM[defs] = build(tuple(defs), board=board)
    return IM[defs]

def fixture(defs=(), c10=0x44, opt=True, warm=False, run=True, **kw):
    img, sy = image(defs)
    c = cmos_default(); c[0x10] = c10; fix_sums(c)
    m = FP(img, sy, c, ram_kb=640, **kw)
    m.boot(0xF0000 + sy['post_setup_hook'])
    m.boot_screen = m.screen(); m.boot_pulses = m.pulses(); m.boot_cmds = list(m.cmds)
    m.scr.clear(); m.ser.clear(); m.ev.clear(); m.cmds.clear(); m.steps.clear()
    for x in m.drives: x.pulses.clear()
    if opt: m.cmos[0x3D] |= 0x40
    if warm: m.uc.mem_write(PH('WARM_FLG'), b'\x04')
    m.t_start = m.vt
    if run: m.call('fd_boot_seek', max_insn=40_000_000)
    if run and not defs: SEEN.extend(m.flines())
    return m

# ============================================================================== the rows
ROWS = []
def row(name, kind='D'):
    def deco(fn): ROWS.append((name, kind, fn)); return fn
    return deco

def lines_are(m, want): return m.flines() == want
def bda(m): return m.mem(0x490, 2), m.mem(0x494, 2)

@row('U1 healthy 80-track (3 ms, head at 0): PASS_RANGE(10), exactly 20 pulses, head at 0, 40:90 media unknown, 40:94 = 0')
def u1(defs):
    m = fixture(defs, c10=0x40)
    med, cyl = bda(m)
    ok = lines_are(m, [line('PASS_RANGE')]) and m.pulses(0) == 20 and m.drives[0].phys == 0 and m.pcn[0] == 0 and med[0] == 0 and cyl[0] == 0
    return ok, f'lines={m.flines()} pulses={m.pulses(0)} phys={m.drives[0].phys} 40:90={med.hex()} 40:94={cyl.hex()}'

@row('U2 healthy 40-track type 1: PASS_RANGE(8), 16 pulses')
def u2(defs):
    m = fixture(defs, c10=0x10, drives=[Drive(cyls=40), Drive(cyls=40)])
    return lines_are(m, [line('PASS_RANGE', n=8)]) and m.pulses(0) == 16, f'lines={m.flines()} pulses={m.pulses(0)}'

@row('U3 instant-step emulator (256 cylinders, SRT 0): PASS_RANGE on both drives')
def u3(defs):
    m = fixture(defs, drives=[Drive(cyls=256, stop=255), Drive(cyls=256, stop=255)])
    m2 = m
    return lines_are(m, [line('PASS_RANGE', 0), line('PASS_RANGE', 1)]), f'lines={m2.flines()}'
# instant stepping: the drive model has no minimum step time at all, so nothing timing-dependent can fail it

@row('U4 TRK0 stuck true: STUCK_TRUE, no "passed"')
def u4(defs):
    m = fixture(defs, c10=0x40, drives=[Drive(trk0='stuck_on'), Drive()])
    return lines_are(m, [line('STUCK_TRUE')]) and 'passed' not in m.screen(), f'lines={m.flines()}'

@row('U5 TRK0 stuck false: NO_TRK0 after exactly 2 recalibrates, pulses <= 2 x the 79-pulse limit')
def u5(defs):
    m = fixture(defs, c10=0x40, drives=[Drive(trk0='stuck_off'), Drive()])
    n = len(m.recals(0))
    return lines_are(m, [line('NO_TRK0')]) and n == 2 and m.pulses(0) <= 2 * m.limit, f'lines={m.flines()} recalibrates={n} pulses={m.pulses(0)}'

@row('U6 STEP line broken: STUCK_TRUE')
def u6(defs):
    m = fixture(defs, c10=0x40, drives=[Drive(step_broken=True), Drive()])
    return lines_are(m, [line('STUCK_TRUE')]), f'lines={m.flines()}'

@row('U7 DIR stuck "out": STUCK_TRUE')
def u7(defs):
    m = fixture(defs, c10=0x40, drives=[Drive(dir_stuck='out'), Drive()])
    return lines_are(m, [line('STUCK_TRUE')]), f'lines={m.flines()}'

@row('U8 DIR stuck "in", head at cylinder 20 (a recalibrate from 0 issues no pulse, spec 5.2, so the spec\'s NO_TRK0 needs the head off 0): NO_TRK0')
def u8(defs):
    m = fixture(defs, c10=0x40, drives=[Drive(dir_stuck='in', phys=20), Drive()])
    return lines_are(m, [line('NO_TRK0')]), f'lines={m.flines()} phys={m.drives[0].phys}'

@row('U8b DIR stuck "in", head at cylinder 0: the recalibrate passes without a pulse, the step-down cannot reach TRK0: LATE_TRK0 (a FAILED line, never a pass)')
def u8b(defs):
    m = fixture(defs, c10=0x40, drives=[Drive(dir_stuck='in'), Drive()])
    return lines_are(m, [line('LATE_TRK0')]), f'lines={m.flines()} phys={m.drives[0].phys}'

@row('U9 early TRK0 by 2 (sensor asserts at physical 2 and below; the drive powered on there): PASS_RANGE, and the line says "Alignment not checked"')
def u9(defs):
    m = fixture(defs, c10=0x40, drives=[Drive(trk0='early', k=2, phys=2), Drive()])
    return lines_are(m, [line('PASS_RANGE')]) and m.flines()[0].endswith('Alignment not checked.'), f'lines={m.flines()}'

@row('U10 one of the 10 outward pulses lost: EARLY_TRK0(1)')
def u10(defs):
    st = {'n': 0}
    def lose(drv, d):
        if d != 'in': return False
        st['n'] += 1; return st['n'] == 4
    m = fixture(defs, c10=0x40, drives=[Drive(lose=lose), Drive()])
    return lines_are(m, [line('EARLY_TRK0(c)', c=1)]), f'lines={m.flines()}'

@row('U11 head at cylinder 79, 77-pulse controller: first recalibrate EC, second SE, PASS')
def u11(defs):
    m = fixture(defs, c10=0x40, limit=77, drives=[Drive(phys=79), Drive()])
    r = m.recals(0)
    sts = [e for e in m.ev if e[0] == 'status' and e[4] == 'recal']
    first_ec = len(sts) >= 2 and sts[0][2] & 0xF0 == 0x70 and sts[1][2] & 0xF0 == 0x20
    return lines_are(m, [line('PASS_RANGE')]) and first_ec, f'lines={m.flines()} recal statuses={[hex(e[2]) for e in sts]} pulses per recal={[x["n"] for x in r]}'

@row('U12 emulator left at cylinder 255, runtime: after INT 13h AH=00h, fd_recal brings the head to 0 within 4 recalibrates (77-pulse part)')
def u12(defs):
    m = fixture(defs, c10=0x40, opt=False, drives=[Drive(cyls=256, stop=255), Drive()], limit=77)
    m.int(0x13, ax=0x0000, dx=0, max_insn=20_000_000)
    m.drives[0].phys = 255; m.steps.clear()
    uc = m.uc; uc.reg_write(UC_X86_REG_DS, 0x40); uc.reg_write(UC_X86_REG_EBX, 0)
    m.call('fd_motor', max_insn=5_000_000)
    uc.reg_write(UC_X86_REG_DS, 0x40); uc.reg_write(UC_X86_REG_EBX, 0)
    m.call('fd_recal', max_insn=20_000_000)
    cf = uc.reg_read(UC_X86_REG_EFLAGS) & 1
    return cf == 0 and m.drives[0].phys == 0 and len(m.recals(0)) <= 4, f'CF={cf} phys={m.drives[0].phys} recalibrates={len(m.recals(0))}'

@row('U13 82077, four polling statuses, the fourth 400 ms late: the late IC=11 status is discarded by its content, PASS on both drives')
def u13(defs):
    m = fixture(defs, ctl='82077late')
    late = [e for e in m.ev if e[0] == 'status' and e[4] == 'poll late']
    return lines_are(m, [line('PASS_RANGE', 0), line('PASS_RANGE', 1)]) and len(late) == 1, f'lines={m.flines()} late statuses={len(late)}'

@row('U14 plain 765, a single reset status: PASS, no CONFIGURE (13h) sent')
def u14(defs):
    m = fixture(defs, c10=0x40, ctl='765')
    conf = [c for t, c, x in m.cmds if c[0] == 0x13]
    return lines_are(m, [line('PASS_RANGE')]) and not conf, f'lines={m.flines()} CONFIGURE={len(conf)}'

@row('U15 no IRQ 6 ever: the controller line, within 6 s of virtual time, and fd_boot_seek returns')
def u15(defs):
    m = fixture(defs, no_irq=True)
    el = (m.vt - m.t_start) * TICK_MS
    return lines_are(m, [line('TIMEOUT')]) and el <= 6000, f'lines={m.flines()} elapsed={el:.0f} ms'

@row('U16 warm boot (WARM_FLG = 04h), option On: zero step pulses, no FDC command, 40:94/95 = FFh FFh (recalibrate on first use)')
def u16(defs):
    m = fixture(defs, warm=True)
    _, cyl = bda(m)
    return m.pulses() == 0 and not m.cmds and cyl == b'\xff\xff', f'pulses={m.pulses()} commands={len(m.cmds)} 40:94={cyl.hex()} lines={m.flines()}'

def b_touched(m):
    return [e for e in m.ev if e[0] == 'dor' and e[2] & 3 == 1 and e[2] & 0x20] + [c for t, c, x in m.cmds if len(c) > 1 and c[0] in (0x04, 0x07, 0x0F) and c[1] & 3 == 1]
@row('U17 CMOS type 0 for B: B is never selected (DOR) and no command names B', 'H')
def u17(defs):
    m = fixture(defs, c10=0x40)
    return not b_touched(m) and m.pulses(1) == 0, f'B activity={b_touched(m)[:3]} B pulses={m.pulses(1)}'
def u17_control(defs):
    m = fixture(defs, c10=0x44)
    return bool(b_touched(m)), f'B configured: the judge sees {len(b_touched(m))} B selections/commands'

@row('U18 change line, disk in, cold boot: the latch is cleared by the test and 40:90 stays "media unknown"', 'H')
def u18(defs):
    m = fixture(defs, c10=0x40)
    med, _ = bda(m)
    return m.drives[0].chg is False and med[0] == 0, f'latch={m.drives[0].chg} 40:90={med.hex()}'
def u18_control(defs):
    m = fixture(defs, c10=0x40, drives=[Drive(disk=False), Drive()])
    return m.drives[0].chg is True, f'no disk: the latch stays set ({m.drives[0].chg}); the judge can see an uncleared latch'

@row('U19 a CCR write precedes every SPECIFY, a CCR write of 250 kbps (02h) every RECALIBRATE and SEEK of the test; every step at SRT >= 12 ms (82077 scaling)')
def u19(defs):
    m = fixture(defs)
    bad = []; last_rate = None; nspec = 0
    for e in m.ev:
        if e[0] == 'ccr': last_rate = e[2]
        if e[0] == 'cmd' and e[2][0] in (0x03, 0x07, 0x0F):
            op = e[2][0]
            if op == 0x03: nspec += 1
            if last_rate is None or (op != 0x03 and last_rate != 2): bad.append((hex(op), last_rate))
            last_rate = None
    slow = [r['srt'] for r in m.steps if r['n'] and r['srt'] < 12]
    return not bad and nspec >= 2 and not slow and bool(m.steps), f'violations={bad[:4]} SPECIFY={nspec} steps below 12 ms={slow[:3]} lines={m.flines()}'

@row('A1 a fresh SENSE DRIVE STATUS after every settle: N + 2 per passing drive (after the recalibrate, at N, at each step-down cylinder)')
def a1(defs):
    m = fixture(defs, c10=0x41, drives=[Drive(), Drive(cyls=40)])
    n = [len([e for e in m.ev if e[0] == 'st3' and e[2] == d]) for d in (0, 1)]
    return lines_are(m, [line('PASS_RANGE', 0), line('PASS_RANGE', 1, n=8)]) and n == [12, 10], f'ST3 per drive={n} lines={m.flines()}'

@row('A2a every recalibrate completion SE 1, IC 01b, EC 0 (abnormal termination): no pass, NO_TRK0 after the two tries (D153 A2 RED)', 'H')
def a2a(defs):
    m = fixture(defs, c10=0x40, abnormal=(0x07, None))
    return 'passed' not in m.screen() and 'seek OK' not in m.screen() and lines_are(m, [line('NO_TRK0')]), f'lines={m.flines()}'
def a2a_any(defs):
    m = fixture(defs, c10=0x40, abnormal=(0x07, None))
    return 'passed' not in m.screen() and 'seek OK' not in m.screen(), f'lines={m.flines()}'

@row('A2b the SEEK to N completes SE 1, IC 01b, EC 0: no pass, one FAILED line (D153 A2 RED)', 'H')
def a2b(defs):
    m = fixture(defs, c10=0x40, abnormal=(0x0F, 10))
    l = m.flines()
    return len(l) == 1 and 'FAILED' in l[0] and 'passed' not in l[0] and 'OK' not in l[0], f'lines={l}'

@row('A3 nothing is written to port 3F4h (the AT main status register) during the cold test of two drives', 'H')
def a3(defs):
    m = fixture(defs)
    w = [e for e in m.ev if e[0] == 'w3f4']
    return not w and bool(m.steps), f'3F4h writes={w[:3]}'

@row("A6 on exit: CCR = drive A's normal rate, then SPECIFY with the fd_dpt bytes of drive A's type, no step command after them")
def a6(defs):
    res = []
    for c10, dt in ((0x44, 4), (0x22, 2)):
        m = fixture(defs, c10=c10)
        img, sy = image(defs)
        dpt = tuple(img[sy['fd_dpt'] + 11 * dt: sy['fd_dpt'] + 11 * dt + 2])
        cand = img[sy['fd_cand'] + 4 * dt]; rate = img[sy['fd_media'] + 6 * cand]
        evs = [e for e in m.ev if e[0] in ('ccr', 'cmd')]
        si = max((i for i, e in enumerate(evs) if e[0] == 'cmd' and e[2][0] == 0x03), default=None)
        ok = (si is not None and tuple(evs[si][2][1:]) == dpt and any(e[0] == 'ccr' and e[2] == rate for e in evs[max(0, si - 3):si])
              and not any(e[0] == 'cmd' and e[2][0] in (0x07, 0x0F) for e in evs[si:]) and m.ccr == rate)
        res.append((dt, ok, evs[si][2] if si is not None else None, bytes(dpt).hex(), rate, m.ccr))
    return all(r[1] for r in res), f'(type, ok, last SPECIFY, fd_dpt bytes, normal rate, CCR at the end)={res}'

EDGE_SLACK_MS = 1.0
def edges_per_st3(m, us):
    """for each ST3 of one drive: the tick edges a delay saw since the step command before it"""
    out = []
    for e in m.ev:
        if e[0] != 'st3' or e[2] != us: continue
        prev = [r for r in m.steps if r['us'] == us and 'done' in r and r['done'] <= e[1]]
        if prev: out.append(e[4] - prev[-1]['edges'])
    return out
def u20_measure(m):
    worst_settle, worst_rev, n_st3, n_rev = None, None, 0, 0
    steps = [r for r in m.steps if 'done' in r]
    for e in m.ev:
        if e[0] != 'st3': continue
        prev = [r for r in steps if r['us'] == e[2] and r['done'] <= e[1]]
        if not prev: continue
        last = prev[-1]
        n_st3 += 1; v = max(0, e[1] - last['done'] - 1) * TICK_MS
        k = e[4] - last['edges']                        # 0.95: see the module text (the refinement of the worst-case rule)
        if last['aligned'] and k >= 1: v = max(v, k * TICK_MS - EDGE_SLACK_MS - last['n'] * last['srt'])
        worst_settle = v if worst_settle is None else min(worst_settle, v)
    for a, b in zip(steps, steps[1:]):
        if a['us'] == b['us'] and a['dirs'] and b['dirs'] and a['dirs'][-1] != b['dirs'][0]:
            n_rev += 1; v = max(0, b['tick'] - a['done'] - 1) * TICK_MS
            worst_rev = v if worst_rev is None else min(worst_rev, v)
    return worst_settle, worst_rev, n_st3, n_rev
@row('U20 worst case >= 25 ms from the last outward pulse to the first inward one, >= 20 ms from the last pulse to every ST3', 'H')
def u20(defs):
    m = fixture(defs)
    s, r, n3, nr = u20_measure(m)
    return n3 >= 2 and nr >= 1 and s is not None and s >= 20 and r is not None and r >= 25, f'ST3 reads={n3} worst settle={s} ms; reversals={nr} worst reversal={r} ms'

@row('U21 0.95: two tick edges after the recalibrate and after the step out to N, one after each step down: 20 ticks saved on two 80-track drives', 'H')
def u21(defs):
    m = fixture(defs); old = fixture(defs + ('-DM19_NO_FPSFAST',))
    got = [edges_per_st3(m, d) for d in (0, 1)]
    saved = old.edges - m.edges
    want = [2, 2] + [1] * 10
    return got == [want, want] and saved == 20 and m.flines() == old.flines(), f'edges per ST3={got} saved={saved} lines={m.flines()}'

@row('F1 recalibrate says Seek End but SENSE DRIVE STATUS never shows TRK0: STUCK_FALSE_AT_0')
def f1(defs):
    m = fixture(defs, c10=0x40, drives=[Drive(st3_dead=True), Drive()])
    return lines_are(m, [line('STUCK_FALSE_AT_0')]), f'lines={m.flines()}'

@row('F2 one inward-going pulse of the step-down lost: LATE_TRK0')
def f2(defs):
    st = {'n': 0}
    def lose(drv, d):
        if d != 'out': return False
        st['n'] += 1; return st['n'] == 5
    m = fixture(defs, c10=0x40, drives=[Drive(lose=lose), Drive()])
    return lines_are(m, [line('LATE_TRK0')]), f'lines={m.flines()}'

@row('F3 a Seek End status of the OTHER drive arrives first: WRONG_DRIVE (attribution by ST0 drive bits)')
def f3(defs):
    m = fixture(defs, c10=0x40, wrong_status=True)
    return lines_are(m, [line('WRONG_DRIVE')]), f'lines={m.flines()}'

@row('F4 after EARLY_TRK0 and after STUCK_TRUE the head is recalibrated once more (logical 0) and 40:94 = FFh (recalibrate on first use)')
def f4(defs):
    st = {'n': 0}
    def lose(drv, d):
        if d != 'in': return False
        st['n'] += 1; return st['n'] == 4
    m = fixture(defs, c10=0x40, drives=[Drive(lose=lose), Drive()])
    m2 = fixture(defs, c10=0x40, drives=[Drive(trk0='stuck_on'), Drive()])
    ok = all(x.steps and x.steps[-1]['op'] == 0x07 and x.pcn[0] == 0 and bda(x)[1][0] == 0xFF for x in (m, m2)) and m.drives[0].phys == 0
    return ok and lines_are(m, [line('EARLY_TRK0(c)', c=1)]), f'last commands {[hex(x.steps[-1]["op"]) for x in (m, m2) if x.steps]} 40:94={[bda(x)[1].hex() for x in (m, m2)]} phys={m.drives[0].phys}'

# D144/D146 (Fable review 1 I-b I4, D154-delegated deviation from spec 1.3/9 SKIP_SETUP): fixture invalidated by an intentional contract change; semantic
# assertion retained; no acceptance threshold relaxed. Option Off: no FDC access AND no line (test_m9d N1d, unchanged, says the same).
# 2026-10-24 (wave-3 test run): V1 holds on -DM17_NO_FPS1 (the M16 POST seek was silent with the option Off as well; the RED of 3d8f64e was against the
# pre-I4 FPS-1 code, which printed SKIP_SETUP), so V1 is an [H] row driven the other way by v1_control: the same judge with the option On sees activity.
@row('V1 option Off: no step pulse, no FDC command, no "Floppy" line (D154 I4)', 'H')
def v1(defs):
    m = fixture(defs, opt=False)
    return m.pulses() == 0 and not m.cmds and m.flines() == [], f'pulses={m.pulses()} commands={len(m.cmds)} lines={m.flines()}'
def v1_control(defs):
    m = fixture(defs, opt=True)
    return m.pulses() > 0 and bool(m.cmds) and m.flines() != [], f'option On: the judge sees pulses={m.pulses()} commands={len(m.cmds)} lines={len(m.flines())}'

@row('V4 CMOS defaults (def_tab in the image, tools/relcheck.py): 3Dh bit 6 set (the step test On, Fable review 1 I-b I2), bit 0 clear (the ROM monitor On in a development build)')
def v4(defs):
    import relcheck
    img, _ = image(defs)
    base, rel, off, sites, mon = relcheck.cmos_defaults(bytes(img), ROOT)
    v = base.get(0x3D, 0)
    return v & 0x40 == 0x40 and v & 1 == 0 and mon == 'On', f'def_tab 3Dh={v:02X} monitor={mon}'
def v4_release():
    """the release image (built here with --release, NASMENV and ATLAS_NASM_DEFS removed): 3Dh = 41h after def_tab + def_rel (step test On, monitor Off)"""
    import subprocess, os, glob, relcheck
    env = {k: v for k, v in os.environ.items() if k not in ('NASMENV', 'ATLAS_NASM_DEFS')}
    r = subprocess.run([sys.executable, str(ROOT / 'tools/build.py'), 'boards/' + board, '--release'], env=env, capture_output=True, text=True)
    if r.returncode:
        out('COULD-NOT-RUN', 'V4b release image CMOS default 3Dh', (r.stdout + r.stderr).strip().splitlines()[-1][:200]); return
    name = 'COMBINED' if board == 'pb686' else 'AMIC206'
    f = max((p for p in glob.glob(str(ROOT / 'build' / board / 'release' / '*.BIN')) if name in p), key=os.path.getmtime)
    base, rel, off, sites, mon = relcheck.cmos_defaults(open(f, 'rb').read(), ROOT)
    eff = dict(base); eff.update(rel if sites else {})
    check('V4b release image: 3Dh = 41h after def_tab + def_rel (the step test On, the ROM monitor Off)', eff.get(0x3D) == 0x41 and mon == 'Off', f'{pathlib.Path(f).name}: 3Dh={eff.get(0x3D)} monitor={mon} def_rel sites={sites}')

@row('V2 unknown CMOS type for B (7): "type unknown, not tested", B never selected; A tested')
def v2(defs):
    m = fixture(defs, c10=0x47)
    return lines_are(m, [line('PASS_RANGE', 0), line('SKIP_TYPE', 1)]) and not b_touched(m), f'lines={m.flines()} B activity={len(b_touched(m))}'

def help_seek_ok():
    """the Setup help lines of src/setup/help.txt that say "seek OK" (record 1.9, a D31/D100-gated text this lane does not change): derived, not typed"""
    return [l.encode() for l in (ROOT / 'src/setup/help.txt').read_text(encoding='utf-8').splitlines() if 'seek OK' in l and not l.startswith(('#', '@', '$'))]
@row('V3 no "seek OK" in the image outside the Setup help text of record 1.9 (left for the owner\'s wording), and each new POST string once')
def v3(defs):
    img, _ = image(defs)
    rest = mkhelp.expand(bytes(img))         # the help texts are packed in the image
    for h in help_seek_ok(): rest = rest.replace(h, b'')
    # the record 1.9 help lines (H1 checks they are present) hold ". Alignment not checked." too; they are Setup help text, not a POST string (2026-10-24)
    for h in HELP_NEW: rest = rest.replace(h, b'')
    img = rest
    frags = [b'step test passed, TRK0 at cyl 0 only, 0-', b'. Alignment not checked.', b'FAILED - no track 0 signal (absent, unpowered, cable or select fault)',
             b'FAILED - track 0 signal stuck on (or head not stepping)', b'FAILED - track 0 signal not held at cyl 0', b'FAILED - track 0 seen at cyl ',
             b' (lost step or sensor fault)', b'FAILED - track 0 not seen at cyl 0 (missed step or sensor fault)', b'FAILED - unexpected FDC unit in completion',
             b'controller: FAILED - no response to seek', b'type unknown, not tested']
    cnt = {f: img.count(f) for f in frags}
    return b'seek OK' not in img and all(v == 1 for v in cnt.values()), f'"seek OK" present={b"seek OK" in img}; missing/duplicated={[f.decode() for f, v in cnt.items() if v != 1][:3]}'

@row('W2 a failure line goes through the B3 table: the COM1 mirror carries POSTERR then the text, the screen line is the plain text')
def w2(defs):
    m = fixture(defs, c10=0x40, drives=[Drive(trk0='stuck_off'), Drive()])
    ser = m.serial()
    return lines_are(m, [line('NO_TRK0')]) and re.search(r'POSTERR [0-9A-F]{2} N FD-\w{3}', ser) is not None and line('NO_TRK0').split(': ', 1)[1] in ser, f'serial={ser[-160:]!r}'

HELP_NEW = (b'Floppy step test at cold boot', b'On: at a cold start, step each drive out and back to track 0, checking',
            b'track 0 at each step; show the result. Alignment not checked. Off: no test.')
@row('H1 Setup item 1.9: the label "Floppy step test at cold boot" and the two help lines of Fable review 2 section 5a are in the image, the old "print seek OK" line is not')
def h1(defs):
    img, _ = image(defs)
    img = mkhelp.expand(bytes(img))
    have = [h in img for h in HELP_NEW]
    return all(have) and b'print seek OK or FAILED' not in img and b'Floppy seek at boot' not in img, f'new label/lines present={have} old help present={b"print seek OK or FAILED" in img}'

# ============================================================================== W1: the strings against the spec file
DOC = ROOT / 'docs' / 'FPS-1-SPEC.md'      # the in-tree spec: its section 9 table carries the current texts (D153 A7, Fable review 2 section 5b), dated
def w1():
    if not DOC.exists():       # private-only record in the public tree: report it, never crash (the functional rows below still run)
        out('COULD-NOT-RUN', 'W1 the expected strings against the section 9 table of docs/FPS-1-SPEC.md', f'{DOC} is not in this tree (private record): not a pass, not a fail')
        over = {k: len(line(k, n=10, c=9)) for k in MSG if len(line(k, n=10, c=9)) > 79}
        check('W1c every expected POST line is at most 79 characters (N = 10, c = 9; Fable review 2 section 5)', not over, f'longest={max(len(line(k, n=10, c=9)) for k in MSG)} over={over}')
        return
    t = DOC.read_text(encoding='utf-8')
    sec = t.split('## 9. POST messages and result taxonomy', 1)[1].split('\n## 10.', 1)[0]
    rows = dict(re.findall(r'^\| (\w+(?:\(c\))?) \| [^|]+\| (?:silent, or )?`([^`]+)` \|', sec, re.M))
    if D153.exists():
        d = re.search(r'WRONG_DRIVE becomes "([^"]+)"', ' '.join(D153.read_text(encoding='utf-8').split()))
        check('W1b WRONG_DRIVE equals the D153 A7 text', d is not None and d.group(1) == MSG['WRONG_DRIVE'], d.group(1) if d else 'not found in D153')
    else:
        out('COULD-NOT-RUN', 'W1b WRONG_DRIVE against the D153 A7 text', f'{D153} not reachable')
    bad = [k for k, v in MSG.items() if rows.get(k) != v]
    check('W1 the expected strings equal the section 9 table of docs/FPS-1-SPEC.md, character for character (WRONG_DRIVE also equals the D153 A7 text)', not bad, f'{len(MSG)} strings; differ: {[(k, rows.get(k)) for k in bad]}')
    over = {k: len(line(k, n=10, c=9)) for k in MSG if len(line(k, n=10, c=9)) > 79}
    check('W1c every expected POST line is at most 79 characters (N = 10, c = 9; Fable review 2 section 5)', not over, f'longest={max(len(line(k, n=10, c=9)) for k in MSG)} over={over}')

# ============================================================================== run
print(f'board {board}')
sys.path.insert(0, str(ROOT / 'tools'))
w1()
for name, kind, fn in ROWS:
    ok, msg = fn(())
    check(name, ok, msg)
check('L1 every "Floppy" line printed in the fixtures above is at most 79 characters', bool(SEEN) and max(map(len, SEEN)) <= 79, f'{len(SEEN)} lines, longest {max(map(len, SEEN)) if SEEN else None}: {max(SEEN, key=len) if SEEN else None!r}')
for name, fn in (('V1 control: with the option On the same judge sees pulses, commands and a line', v1_control), ('U17 control: with B configured the same judge sees B activity', u17_control),('U18 control: with no disk the same judge sees the latch still set', u18_control)):
    ok, msg = fn(())
    check(name, ok, msg)
v4_release()       # last of the image rows: it overwrites build/<board> with the release image (the rows above hold their images in memory)
out('DEFERRED', 'U9 D3 half (READ ID at cylinder 0 returns C = 2, MEDIA_T0_BAD(2))', 'phase 2: Setup diagnostic D3, not built in this lane; NOT a pass')
out('DEFERRED', 'U18 third half (the first INT 13h read re-establishes the media)', 'phase 2 / not modelled by this suite; NOT a pass')
if REDS:
    NO = ('-DM17_NO_FPS1',)
    for name, kind, fn in ROWS:
        if kind != 'D': continue
        ok, msg = fn(NO)
        check('RED ' + name.split(' ')[0] + ' fails on -DM17_NO_FPS1 (the M16 POST seek)', not ok, msg)
    MUT = {'U20': ('-DBUG_M17_FPS1_NOSETTLE', 'no settle delay before ST3'), 'A2a': ('-DBUG_M17_FPS1_IC01', 'IC ignored in the success predicate'),
           'A2b': ('-DBUG_M17_FPS1_IC01', 'IC ignored in the success predicate'), 'A3': ('-DBUG_M17_FPS1_DSR', 'the rate also written to 3F4h')}
    for name, kind, fn in ROWS:
        rid = name.split(' ')[0]
        if kind == 'H' and rid in MUT:
            ok, msg = fn((MUT[rid][0],))
            check(f'RED {rid} fails on the {MUT[rid][0][2:]} mutant ({MUT[rid][1]})', not ok, msg)
        for r_, define, why in (('U20', '-DBUG_M19_FPSFAST_ALL', 'one tick after the recalibrate and after the long step out too'),
                                ('U21', '-DBUG_M19_FPSFAST_ALL', 'one tick after the recalibrate and after the long step out too'),
                                ('U21', '-DM19_NO_FPSFAST', 'two ticks at every cylinder, as before 0.95')):
            if kind == 'H' and rid == r_:
                ok, msg = fn((define,))
                check(f'RED {rid} fails on the {define[2:]} build ({why})', not ok, msg)
        if kind == 'H':
            ok, msg = fn(NO)
            out('INFO', name.split(' ')[0] + ' on -DM17_NO_FPS1 (holds on the fallback: the M16 code met it too)', f'{"holds" if ok else "does not hold"}: {msg}')
print(f'{tally["PASS"]} passed, {tally["FAIL"]} failed, {tally["COULD-NOT-RUN"]} could not run, {tally["DEFERRED"]} deferred (board {board})')
sys.exit(1 if tally['FAIL'] else 2 if tally['COULD-NOT-RUN'] else 0)
