# SPDX-License-Identifier: MIT
"""0.95 head settle (switch M19_NO_SETTLESKIP): INT 13h waits for head settle only when the head may have moved, and always before a write or a format.
Unicorn + the strict RF controller model of tests/test_floppy_m9f.py (executed up to its section A, so there is ONE model), with a disk-change line added.
Nothing here ran on iron; no time in this suite is a measurement.

A "settle wait" below is a call of fd_delay made for fd_settle from inside fd_seek (tail jump: the return address on the stack is in fd_seek); the number
with it is the tick count asked for. The recalibrate's own wait is counted apart.

  S0  a read after a read of the same cylinder waits for nothing: the next sector, the other head, a verify, and a read that spans both heads
  S1  another cylinder: one wait, with the INT 1Eh table's head-settle time (15 ms: 2 ticks; a table with 100 ms: 3 ticks)      RED BUG_M19_SKIP_CYL
  S2  a write and a format always wait, on the same cylinder too; the read after a write does not; the read after a format does  RED BUG_M19_SKIP_WRITE
  S3  after a transfer that ended in error: wait                                                                                RED BUG_M19_SKIP_USED
  S4  after the motor time-out switched the motor off: wait                                                                     RED BUG_M19_SKIP_MOTOR
  S5  after a recalibrate with no reset and no motor start (a program wrote FFh to 40:94): wait, besides the recalibrate's own  RED BUG_M19_SKIP_RECAL
  S6  after a controller reset (AH=00h): wait                                  two guards hold it: RED with BOTH BUG_M19_SKIP_MOTOR and _RECAL
  S7  after a disk change (AH=06h): wait                                       two guards hold it: RED with BOTH BUG_M19_SKIP_USED and _RECAL
  S8  after a transfer on the other drive: wait. S8b the same with both motor bits set, so that no motor starts                 RED BUG_M19_SKIP_DRIVE
  S9  a program moved the head behind the BIOS: a write to the BIOS's cylinder waits and the data lands                         RED BUG_M19_SKIP_WRITE
  S10 after the BIOS lost the head position (40:94 = FFh, AH=00h), a read of another cylinder than 0 lands on that cylinder     RED BUG_M19_SEEK_CX
  A0  the older behaviour (-DM19_NO_SETTLESKIP) waits on every transfer: S0 fails on it

Usage: python tests/test_floppy_settle.py [-D...]   With a define, only the main rows run, on that build (a -DBUG_M19_SKIP_* build must FAIL).
Exit 1 on any FAIL or a RED not caught; 2 on a COULD-NOT-RUN."""
import sys, os, re, subprocess, pathlib; sys.path.insert(0, 'tests')
ARGS = tuple(sys.argv[1:]); sys.argv = sys.argv[:1]
_src = open('tests/test_floppy_m9f.py', encoding='utf-8').read().split('# ======================= A.')[0]
exec(compile(_src, 'test_floppy_m9f.py[model]', 'exec'))
from unicorn.x86_const import UC_X86_REG_CX, UC_X86_REG_SS, UC_X86_REG_SP


class SK(RF):
    def __init__(s, image, sy, *a, **k):
        s.chg = False; s.waits = []
        super().__init__(image, sy, *a, **k)
        s.lo = {n: sy[n] for n in ('fd_seek', 'fd_clrchg', 'fd_recal', 'fd_delay')}
        assert s.lo['fd_recal'] < s.lo['fd_seek'] < s.lo['fd_clrchg'], s.lo
        s.uc.hook_add(UC_HOOK_CODE, s._delay, None, 0xF0000 + s.lo['fd_delay'], 0xF0000 + s.lo['fd_delay'])

    def _delay(s, uc, a, sz, ud):
        sp = uc.reg_read(UC_X86_REG_SS) * 16 + uc.reg_read(UC_X86_REG_SP)
        ret = int.from_bytes(s.mem(sp, 2), 'little')
        for who, lo, hi in (('recal', 'fd_recal', 'fd_seek'), ('seek', 'fd_seek', 'fd_clrchg')):
            if s.lo[lo] <= ret < s.lo[hi]:
                s.waits.append((who, uc.reg_read(UC_X86_REG_CX)))

    def _in(s, uc, port, size, ud):
        if port == 0x3F7: return 0x80 if s.chg else 0
        return super()._in(uc, port, size, ud)

    def _out(s, uc, port, size, val, ud):
        was, since = s.dor, s.motor_t
        super()._out(uc, port, size, val, ud)
        if port == 0x3F2:                        # the m9f model follows drive A's motor bit only; here the SELECTED drive's bit counts
            drv = val & 1; bit = 0x10 << drv
            if not val & bit: s.motor_t = None
            elif was & bit and was & 1 == drv and since is not None: s.motor_t = since
            else: s.motor_t = s.tick()

    def run(s, c):
        if c[0] in (0x07, 0x0F): s.chg = False
        super().run(c)


def mk(defs, settle_ms=None):
    global syms
    image, sy = vbuild(ARGS + tuple(defs))
    c = cmos_default(); c[0x10] = 0x44; fix_sums(c)
    keep = syms; syms = sy
    try:
        m = SK(image, sy, c, ram_kb=640, spin_ms=None, settle_ms=settle_ms)
        m.boot(0xF0000 + sy['post_setup_hook'])
    finally:
        syms = keep
    m.preformat()
    for (cyl, head), t in m.trk.items():
        for r in t['data']: t['data'][r] = bytearray(pat(cyl, head, r))
    for dl in (1, 0):                            # first use of each drive: the media probe (with its own seek and wait) happens here, not inside a row
        st = op(m, 2, dl=dl)[0]
        assert st == 0, f'set-up read of drive {dl}: status {st:02X}'
    return m


def pat(cyl, head, r):
    return bytes((cyl * 3 + head * 101 + r * 7 + i) & 255 for i in range(512))


def op(m, ah, cyl=0, head=0, sec=1, n=1, dl=0, buf=0x7C00):
    """one INT 13h -> (status, the settle waits fd_seek asked for, all the waits)"""
    m.waits = []
    r = m.int(0x13, ax=ah << 8 | n, cx=cyl << 8 | sec, dx=head << 8 | dl, bx=buf, es=0, max_insn=60_000_000)
    return r['ax'] >> 8, [t for w, t in m.waits if w == 'seek'], list(m.waits)


def rd(m, **k): return op(m, 2, **k)[:2]
def wr(m, data, **k):
    m.uc.mem_write(k.get('buf', 0x7C00), data)
    return op(m, 3, **k)[:2]


# ---------------------------------------------------------------- the rows: each returns (ok, message)
def s0(defs):
    m = mk(defs)
    first = rd(m, cyl=5)
    got = [rd(m, cyl=5, sec=2), rd(m, cyl=5, head=1), rd(m, cyl=5), op(m, 4, cyl=5, n=18)[:2], rd(m, cyl=5, n=36, buf=0x1000)]
    data = bytes(m.mem(0x1000, 36 * 512)) == b''.join(pat(5, h, r) for h in (0, 1) for r in range(1, 19))
    ok = first == (0, [2]) and got == [(0, [])] * 5 and data
    return ok, f'first read (status, seek waits)={first}; next sector, other head, back, verify, 36 sectors over both heads={got}; data equal={data}'


def s1(defs):
    m = mk(defs)
    a = rd(m, cyl=5); b = rd(m, cyl=6); c = rd(m, cyl=6); d = rd(m, cyl=5)
    tbl = bytearray(m.mem(0xF0000 + m.syms['fd_dpt'] + 11 * 4, 11)); tbl[9] = 100
    m.uc.mem_write(0x600, bytes(tbl)); m.uc.mem_write(0x78, (0x600).to_bytes(2, 'little') + bytes(2))
    e = rd(m, cyl=9); f = rd(m, cyl=9)
    ok = a == (0, [2]) and b == (0, [2]) and c == (0, []) and d == (0, [2]) and e == (0, [3]) and f == (0, [])
    return ok, f'5={a} 6={b} 6={c} 5={d}; table with 100 ms: 9={e} 9={f}'


def s2(defs):
    m = mk(defs, settle_ms=15)
    one, two = bytes([0x5A]) * 512, bytes([0xA5]) * 512
    a = rd(m, cyl=5); b = wr(m, one, cyl=5, sec=3); c = wr(m, two, cyl=5, sec=4); d = rd(m, cyl=5, sec=3); d_ok = bytes(m.mem(0x7C00, 512)) == one
    m.uc.mem_write(0x600, b''.join(bytes([5, 1, i, 2]) for i in range(1, 19)))
    e = op(m, 5, cyl=5, head=1, n=18, buf=0x600)[:2]; f = rd(m, cyl=5, head=1)
    g = op(m, 5, cyl=5, head=1, n=18, buf=0x600)[:2]
    ok = a == (0, [2]) and b == (0, [2]) and c == (0, [2]) and d == (0, []) and d_ok and e == (0, [2]) and f == (0, [2]) and g == (0, [2])
    return ok, f'read={a} write={b} write={c} read={d} (data {d_ok}); format={e} read={f} format={g}'


def s3(defs):
    m = mk(defs)
    a = rd(m, cyl=5)
    t = m.trk[(5, 0)]; t['ids'] = [x for x in t['ids'] if x[2] != 9]
    b = rd(m, cyl=5, sec=9); c = rd(m, cyl=5); d = rd(m, cyl=5)
    ok = a == (0, [2]) and b[0] == 4 and b[1] == [] and c == (0, [2]) and d == (0, [])
    return ok, f'good read={a}; a sector with no ID={b}; next read={c} (must wait); then={d}'


def s4(defs):
    m = mk(defs)
    a = rd(m, cyl=5); b = rd(m, cyl=5)
    m.uc.mem_write(0x440, bytes([1])); m.int(0x08, max_insn=200_000)
    off = m.mem(0x43F, 1)[0] & 3
    c = rd(m, cyl=5); d = rd(m, cyl=5)
    ok = a == (0, [2]) and b == (0, []) and off == 0 and c == (0, [2]) and d == (0, [])
    return ok, f'{a} {b}; after the motor time-out (motor bits {off}) read={c} then={d}'


def s5(defs):
    m = mk(defs)
    a = rd(m); b = rd(m)
    m.uc.mem_write(0x494, b'\xff')
    st, seek, every = op(m, 2)
    d = rd(m)
    ok = a[0] == 0 and b == (0, []) and st == 0 and ('recal', 2) in every and seek == [2] and d == (0, [])
    return ok, f'cylinder 0: {a} {b}; 40:94 = FFh then read: status {st}, waits {every}; then={d}'


def s6(defs):
    m = mk(defs)
    a = rd(m); b = rd(m)
    r = op(m, 0)[0]
    c = rd(m); d = rd(m)
    ok = a[0] == 0 and b == (0, []) and r == 0 and c == (0, [2]) and d == (0, [])
    return ok, f'cylinder 0: {a} {b}; AH=00h {r}; read={c} then={d}'


def s7(defs):
    m = mk(defs)
    a = rd(m); b = rd(m)
    m.chg = True
    e = rd(m); c = rd(m); d = rd(m)
    ok = a[0] == 0 and b == (0, []) and e[0] == 6 and c == (0, [2, 2]) and d == (0, [])   # two waits: the new media probe and the transfer
    return ok, f'cylinder 0: {a} {b}; disk changed: status {e[0]}; read={c} then={d}'


def s8(defs):
    m = mk(defs)
    b0 = rd(m, cyl=3, dl=1); a0 = rd(m, cyl=3); a1 = rd(m, cyl=3)
    b1 = rd(m, cyl=3, dl=1); a2 = rd(m, cyl=3)
    ok = b0[0] == 0 and a0[0] == 0 and a1 == (0, []) and b1 == (0, [2]) and a2 == (0, [2])
    return ok, f'B={b0} A={a0} A={a1} B={b1} A={a2}'


def s8b(defs):
    m = mk(defs)
    b0 = rd(m, cyl=3, dl=1); a0 = rd(m, cyl=3); a1 = rd(m, cyl=3)
    m.uc.mem_write(0x43F, bytes([m.mem(0x43F, 1)[0] | 3]))     # a program that leaves both motor bits set: fd_motor then starts nothing for B
    b1 = rd(m, cyl=3, dl=1); b2 = rd(m, cyl=3, dl=1)
    ok = a0[0] == 0 and a1 == (0, []) and b1 == (0, [2]) and b2 == (0, [])
    return ok, f'B={b0} A={a0} A={a1}; both motor bits set; B={b1} B={b2}'


def s9(defs):
    m = mk(defs, settle_ms=15)
    one = bytes([0x3C]) * 512
    a = rd(m, cyl=5)
    m.pos = 10                                   # a direct-FDC seek by a program; 40:94 still says 5
    b = wr(m, one, cyl=5, sec=2)
    landed = bytes(m.trk[(5, 0)]['data'][2]) == one
    ok = a[0] == 0 and b == (0, [2]) and m.pos == 5 and landed
    return ok, f'read={a}; head moved to 10; write={b}, head {m.pos}, data on the disk={landed}'


def s10(defs):
    m = mk(defs)
    got = []
    for lose in (lambda: m.uc.mem_write(0x494, b'\xff'), lambda: op(m, 0), lambda: None):
        lose()
        m.pos = 0 if not got else m.pos
        r = rd(m, cyl=7 + len(got), sec=2)
        got.append((r[0], m.pos, bytes(m.mem(0x7C00, 512)) == pat(7 + len(got), 0, 2)))
    ok = got == [(0, 7, True), (0, 8, True), (0, 9, True)]
    return ok, f'(status, head, data right) for cylinders 7, 8, 9: {got}'


ROWS = {
    'S0': ('a read of the cylinder the last transfer left the head on waits for nothing (next sector, other head, verify, 36 sectors)', s0),
    'S1': ('another cylinder waits, with the INT 1Eh table head-settle time', s1),
    'S2': ('a write and a format always wait; a read after a write does not; a read after a format does', s2),
    'S3': ('a read after a failed transfer waits', s3),
    'S4': ('a read after the motor time-out waits', s4),
    'S5': ('a read after a recalibrate alone waits', s5),
    'S6': ('a read after a controller reset waits', s6),
    'S7': ('a read after a disk change waits', s7),
    'S8': ('a read after the other drive was used waits', s8),
    'S8b': ('the same when both motor bits are set and no motor starts', s8b),
    'S9': ('a write after a program moved the head waits, and lands', s9),
    'S10': ('a read after the head position was lost goes to the cylinder asked for', s10),
}
for k, (name, fn) in ROWS.items():
    ok, msg = fn(())
    check(f'{k} {name}', ok, msg)

if not ARGS:
    B = '-DBUG_M19_SKIP_'
    for k, defs in (('S0', ('-DM19_NO_SETTLESKIP',)), ('S1', (B + 'CYL',)), ('S2', (B + 'WRITE',)), ('S3', (B + 'USED',)), ('S4', (B + 'MOTOR',)),
                    ('S5', (B + 'RECAL',)), ('S6', (B + 'MOTOR', B + 'RECAL')), ('S7', (B + 'USED', B + 'RECAL')), ('S8b', (B + 'DRIVE',)),
                    ('S9', (B + 'WRITE',)), ('S10', ('-DBUG_M19_SEEK_CX',))):
        ok, msg = ROWS[k][1](defs)
        check(f'RED {k} fails with {" ".join(defs)}', not ok, msg)
    build((), board='pb686')                                     # leave the full pb686 test image last (vbuild convention)
sys.exit(1 if fails else (2 if cnr_n else 0))
