# SPDX-License-Identifier: MIT
"""M14 group G4 (floppy timing): B1 SPECIFY per drive type, B2 media rate written before every step, B3 at least 4 ms between a motor start and the first step.
Unicorn + the strict RF model of tests/test_floppy_m9f.py (executed here up to its section A, as test_floppy_m9g.py does), extended by a port timeline:
every write to 3F2h / 3F5h / 3F7h with the model's virtual tick (the clock moves only inside fd_delay / fd_wait passes, one BDA tick per pass).
Every property is driven both ways: the default build must meet it; the same source built with -DM14_NO_G4 (the M13 behaviour) must FAIL it (a RED line passes
when the check sees the failure).  Nothing here ran on iron.  Run it against the M13 source too (no M14_NO_G4 symbol there): the properties fail the same way.
Usage: python tests/test_m14_g4.py     exit 1 on any FAIL."""
import sys, os, re, subprocess, pathlib; sys.path.insert(0, 'tests')
_src = open('tests/test_floppy_m9f.py', encoding='utf-8').read().split('# ======================= A.')[0]
exec(compile(_src, 'test_floppy_m9f.py[model]', 'exec'))
RED = lambda n, cond, msg='': check('RED ' + n, cond, msg)
BLANK = b'\x00' * 512
NOG4 = ('-DM14_NO_G4',)

class RG(RF):
    """RF + a timeline of the FDC-related port writes and a disk-change line that reads set `chg` times. SENSE DRIVE STATUS (04h) answers as in test_m14_g3.py
    (TRK0 only at cylinder 0): G3's POST seek (A12, fs_trk0) sends it, and RF alone would answer it as an invalid command and leave a stale result byte behind."""
    LEN = dict(RF.LEN); LEN.update({0x04: 2})
    def run(s, c):
        if c[0] == 0x04: s.res = [0x28 | (c[1] & 7) | (0x10 if s.pos == 0 else 0)]; return
        super().run(c)
    def __init__(s, *a, **k):
        s.tl = []; s.chg = 0; s.dor0 = 0
        super().__init__(*a, **k)
    def mark(s): s.tl.clear(); s.dor0 = s.dor                  # a fresh window: the DOR as it stands is the "previous" value of the first write
    def _in(s, uc, port, size, ud):
        if port == 0x3F7 and s.chg > 0:
            s.chg -= 1; return 0x80
        return super()._in(uc, port, size, ud)
    def _out(s, uc, port, size, val, ud):
        if port in (0x3F2, 0x3F5, 0x3F7): s.tl.append((s.tick(), port, val))
        prev, mt = s.dor, s.motor_t
        super()._out(uc, port, size, val, ud)
        if port == 0x3F2:                                        # RF only knows drive A's motor bit: any motor bit newly set restarts the spin-up clock, a running one keeps it
            if (val & 0xF0) & ~(prev & 0xF0): s.motor_t = s.tick()
            elif val & 0xF0: s.motor_t = mt
            else: s.motor_t = None

def mk(cmos10, variant=None, seek_at_boot=False, spt=18, drate=0, **kw):
    """cmos10 = the whole CMOS 10h byte (A high nibble, B low). The BIOS built with `variant` defines."""
    global syms
    c = cmos_default(); c[0x10] = cmos10
    if seek_at_boot: c[0x3D] |= 0x40
    fix_sums(c)
    kw.setdefault('spin_ms', None); kw.setdefault('settle_ms', None)
    keep = syms
    try:
        image, sy = (vbuild(variant) if variant is not None else (img, syms))
        syms = sy
        m = RG(image, sy, c, ram_kb=640, **kw)
        if seek_at_boot: m.add_card(0x3D4)
        m.boot(0xF0000 + sy['post_setup_hook'])
        m.preformat(spt=spt, rate=drate, boot=BLANK)
    finally:
        syms = keep
    m.mark()
    return m, sy
def rd(m, dl=0, cx=1):
    t0 = m.tick(); r = m.int(0x13, ax=0x0201, cx=cx, dx=dl, bx=0x7C00, es=0, max_insn=40_000_000)
    return r['ax'] >> 8, t0

def cmds(tl):
    """FDC commands from the timeline: dicts op, args, i (event index of the first byte), end (of the last byte), t (tick of the first byte)."""
    out = []; cur = None
    for i, (t, port, val) in enumerate(tl):
        if port == 0x3F2:
            if not val & 4: cur = None
        elif port == 0x3F5:
            if cur is None: cur = dict(op=val, args=[], i=i, t=t)
            else: cur['args'].append(val)
            if 1 + len(cur['args']) == RF.LEN.get(cur['op'], 1): cur['end'] = i; out.append(cur); cur = None
    return out
STEP = (0x07, 0x0F)
def step_report(tl):
    """per step command: (drive, the rate written before it with nothing but SPECIFY bytes between, or None; True if the order is rate, SPECIFY, step).
    M18 FL-14 (D176, gap audit FL-14; docs/FPS-1-SPEC.md: "Write the data rate before SPECIFY and before every seek"): fixture invalidated by an intentional
    contract change; semantic assertion retained; no acceptance threshold relaxed. Until M18 the order was SPECIFY, rate, step and the rate had to be the
    event right before the step; the rate before every step is still required, and a SPECIFY may now sit between them. [Superseded 2026-10-25, M18:
    "per step command: (drive, rate written right before it or None, True if SPECIFY, rate, step is the exact order)"]"""
    cs = cmds(tl); spec = set(); r = []
    for c in cs:
        if c['op'] == 3: spec.update(range(c['i'], c['end'] + 1))
    for c in cs:
        if c['op'] not in STEP: continue
        k = c['i'] - 1; crossed = False
        while k >= 0 and k in spec: k -= 1; crossed = True
        rate = tl[k][2] if k >= 0 and tl[k][1] == 0x3F7 else None
        r.append((c['args'][0] & 3, rate, rate is not None and crossed))
    return r
def specify_before_transfer(tl):
    """the SPECIFY bytes [SRT/HUT, HLT/ND] in force at each data transfer command (read 46h, write 45h, format 4Dh)"""
    spec = None; out = []
    for c in cmds(tl):
        if c['op'] == 3: spec = c['args']
        elif c['op'] in (0x46, 0x45, 0x4D): out.append(spec)
    return out
def start_to_step(m):
    """for every motor start (a DOR write that sets a motor bit that was clear) the ticks to the first step command before the next start; None = no step followed"""
    tl = m.tl; cs = [c for c in cmds(tl) if c['op'] in STEP]; starts = []; prev = m.dor0
    for i, (t, port, val) in enumerate(tl):
        if port == 0x3F2:
            if (val & 0xF0) & ~(prev & 0xF0) & 0xF0: starts.append((i, t))
            prev = val
    out = []
    for k, (i, t) in enumerate(starts):
        nxt = starts[k + 1][0] if k + 1 < len(starts) else 1 << 30
        s = [c for c in cs if i < c['i'] < nxt]
        out.append(s[0]['t'] - t if s else None)
    return out
ms_of = lambda d: max(0, d - 1) * TICK_MS            # the model's worst case: the first tick edge may come at once

# ---------------- scenarios: each returns (ok, detail)
def sc_b1_brief(variant):                            # the brief's RED: A 1.2 MB, B 1.44 MB, read B: AFh before the transfer
    m, _ = mk(0x24, variant); ah, _ = rd(m, 1); sp = specify_before_transfer(m.tl)
    return ah == 0 and sp and sp[-1] == [0xAF, 2], f'AH={ah:02X} SPECIFY at the transfer {sp}'
def sc_b1_pair(variant):                             # A 1.44 MB, B 1.2 MB: read B, A, B gives DFh, AFh, DFh
    m, _ = mk(0x42, variant); got = []
    for dl in (1, 0, 1):
        m.mark(); ah, _ = rd(m, dl); sp = specify_before_transfer(m.tl); got.append((ah, sp[-1] if sp else None))
    return got == [(0, [0xDF, 2]), (0, [0xAF, 2]), (0, [0xDF, 2])], f'(AH, SPECIFY) per read B, A, B: {[(a, lst(s) if s else s) for a, s in got]}'
def lst(l): return [hex(x) for x in l]
def sc_b1_288(variant):                              # a 2.88 MB drive behind a 5.25-inch drive A is never given the 5.25-inch value
    m, _ = mk(0x25, variant); ah, _ = rd(m, 1); sp = specify_before_transfer(m.tl)
    return ah == 0 and sp and sp[-1] == [0xAF, 2], f'AH={ah:02X} SPECIFY {sp}'
def sc_b1_reset(variant):                            # after an AH=00h reset (which sends drive A's table) the next read of B still gets B's value
    m, _ = mk(0x42, variant); rd(m, 0); m.mark(); m.int(0x13, ax=0, dx=0); ah, _ = rd(m, 1); sp = specify_before_transfer(m.tl)
    return ah == 0 and sp and sp[-1] == [0xDF, 2], f'AH={ah:02X} SPECIFY {sp}'
def sc_b1_order(variant):                            # every step: 3F7, then SPECIFY, then the step command (cold read of A, then B); M18 FL-14, was SPECIFY then 3F7
    m, _ = mk(0x42, variant); rd(m, 0); rd(m, 1, cx=3 << 8 | 1); r = step_report(m.tl)
    return len(r) >= 3 and all(x[2] for x in r), f'{len(r)} steps, in order: {[x[2] for x in r]}'
def sc_b2_chg(variant):                              # AH=16h on B (720 KB, first candidate 250 kbps) right after a 500 kbps read on A: the new rate before each step
    m, _ = mk(0x43, variant); rd(m, 0); m.mark(); m.chg = 1; ah = m.int(0x13, ax=0x1600, dx=1)['ax'] >> 8; r = step_report(m.tl)
    return ah == 6 and len(r) >= 2 and all(x[1] == 2 for x in r), f'AH={ah:02X} steps (drive, rate written right before): {[(x[0], x[1]) for x in r]}'
def sc_b2_fs(variant):                               # POST floppy step test (CMOS 3Dh bit 6): A 1.44 MB and B 720 KB, every step at 250 kbps (2) with the rate right before it
    # D144/D146 (M17 FPS-1 spec 1.2 RATE_POST, D153 A3; Fable review 1 I-b, D154): fixture invalidated by an intentional contract change; semantic assertion retained; no acceptance threshold relaxed.
    # The POST step test runs every step at 250 kbps (value 2) on both drives; "the rate written right before every step" is unchanged.
    m, _ = mk(0x43, variant, seek_at_boot=True); m.call('fd_boot_seek', max_insn=3_000_000); r = step_report(m.tl)
    want = {0: 2, 1: 2}
    return len(r) >= 8 and all(x[1] == want[x[0]] for x in r), f'{len(r)} steps (drive, rate): {[(x[0], x[1]) for x in r]}'
def sc_b3_cold(variant):                             # cold read of A: motor start to the first step
    m, _ = mk(0x44, variant); ah, _ = rd(m, 0); g = start_to_step(m)
    return ah == 0 and g and all(d is not None and ms_of(d) >= 4 for d in g), f'AH={ah:02X} ticks from motor start to first step {g}'
def sc_b3_chg(variant):                              # AH=16h change-line path, drive B's motor starts after A's
    m, _ = mk(0x44, variant); rd(m, 0); m.mark(); m.chg = 1; ah = m.int(0x13, ax=0x1600, dx=1)['ax'] >> 8; g = start_to_step(m)
    return ah == 6 and g and all(d is not None and ms_of(d) >= 4 for d in g), f'AH={ah:02X} ticks {g}'
def sc_b3_fs(variant):                               # fs_one at POST, both drives (recalibrate straight after the reset)
    m, _ = mk(0x44, variant, seek_at_boot=True); m.call('fd_boot_seek', max_insn=3_000_000); g = start_to_step(m)
    return len(g) >= 2 and all(d is not None and ms_of(d) >= 4 for d in g), f'ticks {g}'
def sc_b3_switch(variant):                           # drive switch is a motor start: read A, then read B
    m, _ = mk(0x42, variant); rd(m, 0); m.mark(); ah, _ = rd(m, 1, cx=2 << 8 | 1); g = start_to_step(m)
    return ah == 0 and g and all(d is not None and ms_of(d) >= 4 for d in g), f'AH={ah:02X} ticks {g}'
def sc_b3_warm(variant):                             # NEGATIVE: the motor already runs, a step is needed (other cylinder): no pause before it
    m, _ = mk(0x44, variant); rd(m, 0); m.mark(); ah, t0 = rd(m, 0, cx=2 << 8 | 1)
    st = [c for c in cmds(m.tl) if c['op'] in STEP]; starts = start_to_step(m)
    d = st[0]['t'] - t0 if st else None
    return ah == 0 and not starts and d is not None and ms_of(d) < 4, f'AH={ah:02X} motor starts {starts} ticks call entry to first step {d}'

SC = [('B1a brief: A 1.2 / B 1.44, read B -> AFh', sc_b1_brief), ('B1b A 1.44 / B 1.2, read B, A, B -> DFh, AFh, DFh', sc_b1_pair),
      ('B1c 2.88 MB behind a 5.25-inch A gets AFh, not the 5.25-inch value', sc_b1_288), ('B1d re-sent after an AH=00h reset', sc_b1_reset),
      ('B1e order rate, SPECIFY, step on every step (M18 FL-14; was SPECIFY, rate, step)', sc_b1_order), ('B2a AH=16h: the drive\'s rate before each step, whatever the last drive used', sc_b2_chg),
      ('B2b POST step test (M17 FPS-1): each step preceded by the 250 kbps rate, both drives', sc_b2_fs), ('B3a cold read: >= 4 ms from motor start to first step', sc_b3_cold),
      ('B3b AH=16h path: >= 4 ms', sc_b3_chg), ('B3c fs_one (POST seek) both drives: >= 4 ms', sc_b3_fs), ('B3d drive switch is a motor start: >= 4 ms', sc_b3_switch)]
REDV = {sc_b2_fs: NOG4 + ('-DM17_NO_FPS1',)}       # D144/D146: the M13 reference of the POST step needs -DM17_NO_FPS1 too since FPS-1 (its step test writes the rate itself)
for name, f in SC:
    ok, msg = f(None); check(name, ok, msg)
    v = REDV.get(f, NOG4)
    ok2, msg2 = f(v); RED(name + ' -- fails with ' + ' '.join(v) + ' (the M13 behaviour)', not ok2, msg2)

# ---- M18 FL-14 (D176, bench FL-14): the AR-13 switch restores the old order, and B1e must fail with it (D178)
def xfer_order(tl):
    """per data transfer or format command (46h, 45h, 4Dh): True when the last 3F7 write before it comes before the last SPECIFY before it (rate, then SPECIFY)"""
    out = []; cs = cmds(tl)
    for c in cs:
        if c['op'] not in (0x46, 0x45, 0x4D): continue
        sp = [x['i'] for x in cs if x['op'] == 3 and x['i'] < c['i']]
        rt = [k for k in range(c['i']) if tl[k][1] == 0x3F7]
        out.append(bool(sp and rt and rt[-1] < sp[-1]))
    return out
def sc_b1_xorder(variant):                           # M18 FL-14: every read (A, then B) and a FORMAT on A: the rate written before that operation's SPECIFY
    m, _ = mk(0x42, variant); rd(m, 0); rd(m, 1)
    m.int(0x13, ax=0x0501, cx=0x0001, dx=0x0000, es=0, bx=0x7000); r = xfer_order(m.tl)
    return len(r) >= 3 and all(r), f'{len(r)} operations, rate before SPECIFY: {r}'
ok, msg = sc_b1_xorder(None); check('B1f M18 FL-14: every read and FORMAT writes the data rate before its SPECIFY (docs/FPS-1-SPEC.md rule)', ok, msg)
ok, msg = sc_b1_xorder(('-DM18_NO_FL14',)); RED('B1f -- fails with -DM18_NO_FL14 (the M17 order: SPECIFY, then the rate)', not ok, msg)
ok, msg = sc_b1_order(('-DM18_NO_FL14',)); RED('B1e -- fails with -DM18_NO_FL14 (the M17 order SPECIFY, rate, step)', not ok, msg)
ok, msg = sc_b2_chg(('-DM18_NO_FL14',)); check('B2a also holds with -DM18_NO_FL14 (the rate before every step was already met)', ok, msg)

# ---- B3 negative test: both directions. The default meets it; a build that pauses on every call (BUG_G4_PAUSE_ALWAYS) fails it.
ok, msg = sc_b3_warm(None); check('B3e NEGATIVE motor already on: no pause before the step', ok, msg)
ok, msg = sc_b3_warm(('-DBUG_G4_PAUSE_ALWAYS',)); RED('B3e NEGATIVE -DBUG_G4_PAUSE_ALWAYS (pauses even when the motor is on) fails it', not ok, msg)
ok, msg = sc_b3_warm(NOG4); check('B3e NEGATIVE the M13 build also meets it (it never pauses)', ok, msg)

# ---- B1 GREEN guard: a 3.5-inch drive is never given the 5.25-inch SRT (DFh), whatever drive A is; a build that sends DFh to it fails.
def sc_b1_guard(variant):
    bad = []
    for cm, dl, want in ((0x44, 0, 0xAF), (0x42, 0, 0xAF), (0x24, 1, 0xAF), (0x43, 1, 0xAF), (0x34, 1, 0xAF), (0x25, 1, 0xAF)):
        m, _ = mk(cm, variant, **({'spt': 9, 'drate': 2} if cm == 0x43 else {})); ah, _ = rd(m, dl); sp = specify_before_transfer(m.tl)
        if not (ah == 0 and sp and sp[-1][0] == want): bad.append((hex(cm), dl, sp[-1] if sp else None))
    return not bad, f'3.5-inch drives not at AFh: {bad}'
ok, msg = sc_b1_guard(None); check('B1 guard: 3.5-inch drives (CMOS 44, 42 A; 24, 43, 34, 25 B) get AFh at the transfer', ok, msg)
ok, msg = sc_b1_guard(('-DNO_G_SPEC',)); RED('B1 guard: -DNO_G_SPEC (DFh for every type) fails the guard', not ok, msg)

print(f'{fails} failures')
sys.exit(1 if fails else 0)
