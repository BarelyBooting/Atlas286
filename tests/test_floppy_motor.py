# SPDX-License-Identifier: MIT
"""0.95 two motors (switch M19_NO_TWOMOTOR): selecting a drive leaves the other drive's running motor on; the INT 08h time-out stops both.
Unicorn + the RF controller model of tests/test_floppy_m9f.py (executed up to its section A), with one motor per drive. The model refuses a command whose
drive's motor has not run long enough (writes 900 ms, reads 550 ms, worst-case tick counting). Nothing here ran on iron; no time here is a measurement.

  T1  A, B, A, B writes: each motor is started once, both bits are on, the data lands                                RED M19_NO_TWOMOTOR
  T2  going back to a drive whose motor still runs waits for no spin-up (under 8 ticks; a spin-up read wait is 13)   RED M19_NO_TWOMOTOR
  T3  the second drive's first write, while the first motor runs, waits its own spin-up and succeeds                 RED BUG_M19_MOTOR_SEEN
  T4  the motor time-out stops both motors                                                                           RED BUG_M19_MOTOR_TMO
  T5  using one drive only never starts the other's motor                                                            RED BUG_M19_MOTOR_BOTH
  T6  after the time-out, and after AH=00h, the next write starts the motor again, waits, and succeeds
  T7  with A: and B: swapped (CMOS 3Bh bit 3): every select has its own motor bit on, both stay on, data lands      RED M19_NO_TWOMOTOR
  T8  POST's step test over both drives runs with both motors, and the countdown it leaves stops both                RED BUG_M19_MOTOR_TMO
  T9  after a failed read, after a controller that never answers, and after AH=00h, both motors end up off           RED BUG_M19_MOTOR_TMO
  T10 a warm start with both motors running: they are switched off at the next tick, and both drives work again      RED BUG_M19_MOTOR_WARM

Usage: python tests/test_floppy_motor.py [-D...]   With a define, only the main rows run, on that build.
Exit 1 on any FAIL or a RED not caught; 2 on a COULD-NOT-RUN."""
import sys, os, re, subprocess, pathlib; sys.path.insert(0, 'tests')
ARGS = tuple(sys.argv[1:]); sys.argv = sys.argv[:1]
_src = open('tests/test_floppy_m9f.py', encoding='utf-8').read().split('# ======================= A.')[0]
exec(compile(_src, 'test_floppy_m9f.py[model]', 'exec'))


class TM(RF):
    LEN = {**RF.LEN, 0x04: 2}

    def __init__(s, *a, **k):
        s.mt = [None, None]; s.starts = [0, 0]; s.dors = []; s.head = [0, 0]; s.unit = 0; s.st3 = [0, 0]
        super().__init__(*a, **k)

    def run(s, c):
        op = c[0]
        if op == 0x08: s.res = [0x20 | s.unit, s.head[s.unit]]; return
        if op == 0x04:                               # SENSE DRIVE STATUS: ready, two sides, TRK0 at cylinder 0
            d = c[1] & 1; s.st3[d] += 1
            s.res = [0x28 | (0x10 if s.head[d] == 0 else 0) | c[1] & 7]; return
        if op in (0x07, 0x0F): s.unit = c[1] & 1
        if op != 0x03: s.pos = s.head[c[1] & 1]
        super().run(c)
        if op in (0x07, 0x0F): s.head[c[1] & 1] = s.pos

    def _out(s, uc, port, size, val, ud):
        super()._out(uc, port, size, val, ud)
        if port == 0x3F2:
            s.dors.append(val)
            for d in (0, 1):
                if not val & 0x10 << d: s.mt[d] = None
                elif s.mt[d] is None: s.mt[d] = s.tick(); s.starts[d] += 1

    def xfer(s, op, c):
        s.motor_t = s.mt[c[1] & 1]                  # readiness is the addressed drive's motor
        super().xfer(op, c)


def mk(defs, swap=False):
    global syms
    image, sy = vbuild(ARGS + tuple(defs))
    c = cmos_default(); c[0x10] = 0x44
    if swap: c[0x3B] = 0x08
    fix_sums(c)
    keep = syms; syms = sy
    try:
        m = TM(image, sy, c, ram_kb=640, spin_ms=None, spin_w=900, spin_r=550, settle_ms=15)
        m.boot(0xF0000 + sy['post_setup_hook'])
    finally:
        syms = keep
    m.preformat()
    for dl in (0, 1):                               # first use of each drive (media probe), then both motors off
        off(m)                                      # one drive at a time: the set-up must not depend on what a planted fault breaks
        st = io(m, 2, dl)
        assert st == 0, f'set-up read of drive {dl}: status {st:02X}'
    off(m)
    m.uc.mem_write(0x46C, (5000).to_bytes(2, 'little'))      # far from every old motor stamp
    m.starts = [0, 0]; m.dors = []
    return m


def io(m, ah, dl, cyl=2, sec=1, data=None):
    if data is not None: m.uc.mem_write(0x7C00, data)
    r = m.int(0x13, ax=ah << 8 | 1, cx=cyl << 8 | sec, dx=dl, bx=0x7C00, es=0, max_insn=60_000_000)
    return r['ax'] >> 8


def off(m):
    m.uc.mem_write(0x440, bytes([1])); m.int(0x08, max_insn=200_000)


def motors(m):
    return (m.dors[-1] >> 4 & 3 if m.dors else None, m.mem(0x43F, 1)[0] & 3)


def pat(v): return bytes([v]) * 512


def abab(m):
    got = []
    for i, dl in enumerate((0, 1, 0, 1)):
        st = io(m, 3, dl, sec=i + 1, data=pat(0x40 + i))
        got.append((st, bytes(m.trk[(2, 0)]['data'][i + 1]) == pat(0x40 + i)))
    return got


def t1(defs):
    m = mk(defs)
    got = abab(m)
    ok = got == [(0, True)] * 4 and m.starts == [1, 1] and motors(m) == (3, 3)
    return ok, f'(status, landed)={got}, motor starts A,B={m.starts}, (DOR motors, 40:3F motors)={motors(m)}'


def t2(defs):
    m = mk(defs)
    io(m, 2, 0); io(m, 2, 1)
    t0 = m.tick(); st = io(m, 2, 0, sec=2); a = (m.tick() - t0) & 0xFFFF
    t0 = m.tick(); st2 = io(m, 2, 1, sec=2); b = (m.tick() - t0) & 0xFFFF
    return (st, st2) == (0, 0) and a < 8 and b < 8, f'back to A: status {st}, {a} ticks; back to B: status {st2}, {b} ticks'


def t3(defs):
    m = mk(defs)
    a = io(m, 3, 0, data=pat(0x11))
    t0 = m.tick(); b = io(m, 3, 1, sec=2, data=pat(0x22)); n = (m.tick() - t0) & 0xFFFF
    landed = bytes(m.trk[(2, 0)]['data'][2]) == pat(0x22)
    return a == 0 and b == 0 and landed and n >= 20, f'write A {a}; then write B {b}, {n} ticks, landed {landed}'


def t4(defs):
    m = mk(defs)
    io(m, 2, 0); io(m, 2, 1)
    before = motors(m); off(m); after = motors(m)
    return before == (3, 3) and after == (0, 0), f'(DOR, 40:3F) motors before {before}, after the time-out {after}'


def t5(defs):
    seen = []
    for dl in (0, 1):
        m = mk(defs)
        st = [io(m, 3, dl, data=pat(1)), io(m, 2, dl, sec=2), io(m, 0, dl), io(m, 2, dl, sec=3)]
        other = 0x10 << (1 - dl)
        seen.append((st, m.starts[1 - dl], any(v & other for v in m.dors)))
    return seen == [([0, 0, 0, 0], 0, False)] * 2, f'per drive (statuses, other motor starts, other motor bit ever written): {seen}'


def t6(defs):
    m = mk(defs)
    io(m, 2, 0); io(m, 2, 1); off(m)
    a = io(m, 3, 1, data=pat(0x33)); n1 = m.starts[1]
    io(m, 0, 0); gone = motors(m)
    t0 = m.tick(); b = io(m, 3, 1, sec=2, data=pat(0x44)); n = (m.tick() - t0) & 0xFFFF
    ok = a == 0 and n1 == 2 and gone == (0, 0) and b == 0 and m.starts[1] == 3 and n >= 20
    return ok, f'write after time-out {a} (B starts {n1}); after AH=00h motors {gone}; write {b}, {n} ticks, B starts {m.starts[1]}'


def t7(defs):
    m = mk(defs, swap=True)
    flag = m.mem(PH('FD_SWAP'), 1)[0]
    got = abab(m)
    own = all(v & 0x10 << (v & 1) for v in m.dors if v & 0x30)
    ok = flag == 1 and got == [(0, True)] * 4 and m.starts == [1, 1] and motors(m) == (3, 3) and own
    return ok, f'FD_SWAP {flag}, (status, landed)={got}, starts={m.starts}, motors {motors(m)}, each select with its own motor bit {own}'


def ticks(m, n=40):
    for _ in range(n): m.int(0x08, max_insn=200_000)


def t8(defs):
    global syms
    image, sy = vbuild(ARGS + tuple(defs))
    c = cmos_default(); c[0x10] = 0x44; c[0x3D] |= 0x40; fix_sums(c)        # 3Dh bit 6: the floppy step test at cold boot
    keep = syms; syms = sy
    try:
        m = TM(image, sy, c, ram_kb=640, spin_ms=None, settle_ms=15)
        m.boot(0xF0000 + sy['post_setup_hook'], max_insn=60_000_000)
    finally:
        syms = keep
    together = any(v & 0x30 == 0x30 for v in m.dors); tested = min(m.st3)
    ticks(m, 300)
    after = motors(m)
    return tested >= 5 and together and after == (0, 0), f'ST3 reads per drive {m.st3}, both motor bits on during POST {together}, after the countdown (DOR, 40:3F) {after}'


def both(m):
    a = io(m, 2, 0); b = io(m, 2, 1, sec=2)
    return (a, b) == (0, 0) and motors(m) == (3, 3)


def t9(defs):
    m = mk(defs); got = []
    on = both(m)
    t = m.trk[(2, 0)]; t['ids'] = [x for x in t['ids'] if x[2] != 9]
    st = io(m, 2, 1, sec=9); ticks(m); got.append(('failed read', on, st, motors(m)))
    on = both(m)
    m.dead = True; st = io(m, 2, 0, sec=3); m.dead = False; ticks(m); got.append(('dead controller', on, st, motors(m)))
    on = both(m)
    st = io(m, 0, 0); now = motors(m); ticks(m); got.append(('AH=00h', on, st, now, motors(m)))
    ok = got[0][1] and got[0][2] == 4 and got[0][3] == (0, 0) and got[1][1] and got[1][2] == 0x80 and got[1][3] == (0, 0) and got[2][1] and got[2][2:] == (0, (0, 0), (0, 0))
    return ok, f'(case, both on before, status, motors after) {got}'


def t10(defs):
    m = mk(defs)
    on = both(m)
    m.uc.mem_write(0x472, (0x1234).to_bytes(2, 'little'))
    m.boot(0xF0000 + m.syms['post_setup_hook'])
    left = motors(m); ticks(m, 2); after = motors(m)
    ticks(m)
    a = io(m, 3, 0, sec=4, data=pat(0x61)); b = io(m, 3, 1, sec=5, data=pat(0x62))
    landed = bytes(m.trk[(2, 0)]['data'][4]) == pat(0x61) and bytes(m.trk[(2, 0)]['data'][5]) == pat(0x62)
    ok = on and after == (0, 0) and (a, b) == (0, 0) and landed
    return ok, f'both on before {on}; after the warm start (DOR, 40:3F) {left}, two ticks later {after}; writes {a} {b}, landed {landed}'


ROWS = {
    'T1': ('A, B, A, B writes: one motor start each, both motors on, data lands', t1),
    'T2': ('going back to a drive whose motor still runs waits for no spin-up', t2),
    'T3': ('the second drive waits its own spin-up before its first write', t3),
    'T4': ('the motor time-out stops both motors', t4),
    'T5': ('one drive in use never starts the other motor', t5),
    'T6': ('after the time-out and after AH=00h the next write waits for spin-up and succeeds', t6),
    'T7': ('with A: and B: swapped: each select has its motor bit, both stay on', t7),
    'T8': ("POST's step test over both drives leaves a countdown that stops both", t8),
    'T9': ('after a failed read, a dead controller and AH=00h both motors end up off', t9),
    'T10': ('a warm start with both motors running switches them off, and both drives work again', t10),
}
for k, (name, fn) in ROWS.items():
    ok, msg = fn(())
    check(f'{k} {name}', ok, msg)

if not ARGS:
    for k, d in (('T1', '-DM19_NO_TWOMOTOR'), ('T2', '-DM19_NO_TWOMOTOR'), ('T3', '-DBUG_M19_MOTOR_SEEN'), ('T4', '-DBUG_M19_MOTOR_TMO'),
                 ('T5', '-DBUG_M19_MOTOR_BOTH'), ('T7', '-DM19_NO_TWOMOTOR'), ('T8', '-DBUG_M19_MOTOR_TMO'), ('T9', '-DBUG_M19_MOTOR_TMO'),
                 ('T10', '-DBUG_M19_MOTOR_WARM')):
        ok, msg = ROWS[k][1]((d,))
        check(f'RED {k} fails with {d}', not ok, msg)
    build((), board='pb686')
sys.exit(1 if fails else (2 if cnr_n else 0))
