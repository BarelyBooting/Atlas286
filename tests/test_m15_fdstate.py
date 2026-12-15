# SPDX-License-Identifier: MIT
"""M15 FDSTATE: floppy state (switch M15_NO_FDSTATE; M15Q-09 YES, D79; contract docs/M15-GROUP-CONTRACTS-2026-10-13.md section 7, edge cases 28-36).
Unicorn (U) + the strict RF controller model of tests/test_floppy_m9f.py (executed up to its section A, so there is ONE model), extended here by FX with what the
uPD765A / 8272A datasheets say and the RF model leaves out: the four post-reset SENSE INTERRUPT statuses (ST0 = C0h + unit, then PCN), VERSION (90h), the
disk-change line (3F7 bit 7, cleared by a step), and fault injection (a malformed post-reset status, no IRQ after a reset release, no IRQ after a SEEK, a data
byte the controller does not take: RQM stays clear until fd_out gives up).  Nothing here ran on iron.

Usage: python tests/test_m15_fdstate.py [pb686|86box-neat|both] [R1 ... R9]     (default: both boards, every row)
  R1 FD-R1 (edge 28) one malformed post-reset status (PCN never comes): AH=00h fails 20h, FD_INIT = 0                         RED BUG_M15_FDS_SENSE
     [2026-11-05, M19 F-FLOP-3: R1 also held the "invalid command" kind (status i answered 80h: AH=00h had to fail 20h). That pinned the M15 FDSTATE
     rule 1 that FPS-1 (D153 A4) had already relaxed for POST, and F-FLOP-3 makes INT 13h's reset accept what POST's does, so those four fixtures
     moved to R11 with the opposite expectation. The "short" kind stays here, with its REDs.]
  R11 F-FLOP-3 a post-reset status that answers 80h ("invalid command": nothing pending) ends the drain as a SUCCESS, at INT 13h as at POST:
      AH=00h CF=0, FD_INIT = 1 (statuses 0 to i-1 well formed, status i = 80h, i = 0..3)                             RED M19_NO_FLOP3 only
      (BUG_M15_FDS_SENSE and M15_NO_FDSTATE accept the 80h too, so they are no RED for this row)
  R2 FD-R2 (edge 29) the reset's SPECIFY loses a byte: AH=00h fails; no IRQ after the reset release: AH=00h fails (regression)  RED BUG_M15_FDS_BLOCK
  R3 FD-R3 (edge 30) a SEEK that never interrupts, then at once a read of the cached cylinder: the read recalibrates first      RED BUG_M15_FDS_SEEK
  R4 FD-R4 (edge 35) a recovery reset that fails (READ hang; media-probe hang) leaves FD_INIT = 0; the next call resets again  RED BUG_M15_FDS_INIT
  R5 FD-R5 (edge 34) each byte but the last of every command block refused in turn: no later byte of that block is sent       RED BUG_M15_FDS_BLOCK
  R6 FD-R6 (C2.1, edge 36) 40:90 survives AH=00h and a mid-request reset; FORMAT after AH=17h + AH=00h uses the set media     RED BUG_M15_FDS_WIPE
  R7 FD-R7 (edge 31) a disk change seen on a retry (with and without AH=00h between) restarts media determination           regression (both builds)
  R8 FD-R8 (edge 32) a 360 KB disk in a 1.2 MB drive is found and read                                                        regression (both builds)
  R9 FD-R9 (edge 33) drive absent: no CMOS type -> no port touched; a configured drive with nothing turning -> 80h, the next read on a present disk works
  R10 F-FDS-1 fd_clrchg: the seek to 1 succeeds, the recalibrate back fails (interrupt lost, head on 0): 40:94 = FFh, and a FORMAT of
      cylinder 1 that follows lands on physical cylinder 1 (with the cache left at 1 it would format cylinder 0)       RED BUG_M15_FDS_RECAL
Every RED row runs on the FULL build (must PASS), on its own BUG_ build and on -DM15_NO_FDSTATE (each must be CAUGHT: the same assertion FAILs).
A RED build that cannot be built is COULD-NOT-RUN, never PASS.  Exit 1 on any FAIL, NOT CAUGHT or COULD-NOT-RUN."""
import sys, os, collections
sys.path.insert(0, 'tests')
_argv = sys.argv; sys.argv = sys.argv[:1]
_src = open('tests/test_floppy_m9f.py', encoding='utf-8').read().split('# ======================= A.')[0]
exec(compile(_src, 'test_floppy_m9f.py[model]', 'exec'))
sys.argv = _argv
from priv import PH

BOARDS = ('pb686', '86box-neat')
args = sys.argv[1:]
boards = [a for a in args if a in BOARDS] or list(BOARDS)
rows = [a for a in args if a[:1] == 'R'] or ['R%d' % i for i in range(1, 12)]
tally = collections.Counter()

_B = {}
def B(defs, board):
    k = (tuple(defs), board)
    if k not in _B:
        try: _B[k] = build(tuple(defs), board=board)
        except SystemExit as e: _B[k] = None; print('     build of', board, defs, 'failed:', str(e)[-300:])
    return _B[k]

class FX(RF):
    LEN = {**RF.LEN, 0x10: 1}
    def __init__(s, image, sy, *a, **k):
        s.rst = 0; s.bad_sense = None; s.noirq_reset = False; s.seek_noirq = 0; s.recal_noirq = 0; s.ver = 0x90; s.chg = False
        s.refuse_n = None; s.refusing = False; s.refused_at = None; s.nw = 0; s.wlog = []; s.calls = []; s.cur = None
        super().__init__(image, sy, *a, **k)
        lo = sy['fd_out']; blk = bytes(image[lo:lo + 48]); off = blk.find(b'\xe2\xf7\xf9\xc3')      # fd_out: loop .w / stc / ret (the timeout exit), FOUND not assumed
        assert off >= 0, 'fd_out timeout exit not found'
        s.uc.hook_add(UC_HOOK_CODE, s._giveup, None, 0xF0000 + lo + off + 2, 0xF0000 + lo + off + 2)
    def _giveup(s, uc, a, sz, ud):
        if s.refusing: s.refusing = False
    def _in(s, uc, port, size, ud):
        if port == 0x3F4:
            if s.refusing: return 0x10
            if s.refuse_n is not None and s.refused_at is None and s.nw == s.refuse_n and not s.res:      # a poll for the NEXT write (no result byte is pending)
                s.refusing = True; s.refused_at = len(s.cur) if s.cur is not None else 0; return 0x10
        if port == 0x3F7: return 0x80 if s.chg else 0
        return super()._in(uc, port, size, ud)
    def _out(s, uc, port, size, val, ud):
        if port == 0x3F5:
            s.wlog.append((s.nw, s.cmd[0] if s.cmd else val, len(s.cmd), s.LEN.get(s.cmd[0] if s.cmd else val), val)); s.nw += 1
        if s.cur is not None and port in (0x3F2, 0x3F5): s.cur.append((port, val))
        rel = port == 0x3F2 and val & 4 and not s.dor & 4
        super()._out(uc, port, size, val, ud)
        if rel:
            s.rst = 4
            if s.noirq_reset: s.uc.mem_write(0x43E, bytes([s.mem(0x43E, 1)[0] & 0x7F]))
    def run(s, c):
        op = c[0]
        if op == 0x08 and s.rst:
            i = 4 - s.rst; s.rst -= 1
            if s.bad_sense and s.bad_sense[0] == i: s.res = [0xC0 | i] if s.bad_sense[1] == 'short' else [0x80]
            else: s.res = [0xC0 | i, 0]
            return
        if op == 0x10: s.res = [s.ver]; return
        if op in (0x07, 0x0F): s.rst = 0; s.chg = False
        if op == 0x0F and s.seek_noirq:
            s.seek_noirq -= 1; s.pos = c[2]; s.step_t = s.tick(); s.log.append(('seek-noirq', c[2])); return
        if op == 0x07 and s.recal_noirq:                    # the head DOES reach track 0, but the interrupt is lost: the BIOS sees a failed recalibrate
            s.recal_noirq -= 1; super().run(c); s.uc.mem_write(0x43E, bytes([s.mem(0x43E, 1)[0] & 0x7F])); s.log.append(('recal-noirq', s.pos)); return
        super().run(c)
    def call(s, ax, cx=1, dx=0, bx=0x7C00, es=0):
        s.cur = []; r = s.int(0x13, ax=ax, cx=cx, dx=dx, bx=bx, es=es, max_insn=60_000_000); s.calls.append(s.cur); s.cur = None
        return r['ax'] >> 8, r['fl'] & 1

def mk(board, defs, dt=4, dtb=0, fmt=True, **kw):
    global syms
    b = B(defs, board)
    if b is None: return None
    image, sy = b
    c = cmos_default(); c[0x10] = dt << 4 | dtb; fix_sums(c)
    keep = syms; syms = sy
    try:
        m = FX(image, sy, c, ram_kb=640, spin_ms=None, settle_ms=None, **kw)
        m.boot(0xF0000 + sy['post_setup_hook'])
    finally:
        syms = keep
    m.sy = sy
    if fmt: m.preformat()
    return m
def fdinit(m): return m.mem(PH('FD_INIT'), 1)[0]
def mark(m, c, h=0, r=1, byte=None):
    m.trk[(c, h)]['data'][r][:] = bytes([byte if byte is not None else (0x41 + c) & 255]) * 512

# ---------------------------------------------------------------------------------------------------- the rows: each returns (ok, evidence)
def r1(board, defs, kind, i):
    m = mk(board, defs)
    if m is None: return None
    m.bad_sense = (i, kind); ah, cf = m.call(0x0000)
    return (cf == 1 and ah == 0x20 and fdinit(m) == 0), f'post-reset status {i} {kind}: AH={ah:02X} CF={cf} FD_INIT={fdinit(m)}'
def r11(board, defs, i):
    m = mk(board, defs)
    if m is None: return None
    m.bad_sense = (i, 'invalid'); ah, cf = m.call(0x0000)
    return (cf == 0 and ah == 0 and fdinit(m) == 1), f'post-reset status {i} answers 80h ({i} well-formed status(es) before it): AH={ah:02X} CF={cf} FD_INIT={fdinit(m)}'
def r1_control(board, defs):
    m = mk(board, defs)
    if m is None: return None
    ah, cf = m.call(0x0000)
    return (cf == 0 and ah == 0 and fdinit(m) == 1), f'four well-formed statuses (C0h..C3h): AH={ah:02X} CF={cf} FD_INIT={fdinit(m)}'
def first_block(m, op):
    """FDC data-write index of the first byte of the first block with this opcode (m.wlog[i][0] == i)"""
    return next(((idx, ln) for idx, o, pos, ln, val in m.wlog if o == op and pos == 0), None)
def r2(board, defs):
    m = mk(board, defs)
    if m is None: return None
    m.call(0x0000); blk = first_block(m, 0x03)
    if blk is None: return False, 'REFUSAL: no SPECIFY in a clean AH=00h'
    m = mk(board, defs); m.refuse_n = blk[0] + 1; ah, cf = m.call(0x0000)        # the SPECIFY's second byte (step rate / unload) is not taken
    return (cf == 1 and ah == 0x20 and fdinit(m) == 0), f'SPECIFY byte 2 refused inside the reset: AH={ah:02X} CF={cf} FD_INIT={fdinit(m)}'
def r2_noirq(board, defs):
    m = mk(board, defs)
    if m is None: return None
    m.noirq_reset = True; ah, cf = m.call(0x0000)
    return (cf == 1 and ah == 0x20 and fdinit(m) == 0), f'no IRQ 6 after the reset release: AH={ah:02X} CF={cf} FD_INIT={fdinit(m)}'
def r3(board, defs):
    m = mk(board, defs)
    if m is None: return None
    mark(m, 0); mark(m, 5)
    a1, _ = m.call(0x0201, cx=0x0001)                          # cylinder 0 read: media established, cylinder cache 0
    m.seek_noirq = 1
    a2, _ = m.call(0x0201, cx=0x0501)                          # the SEEK to 5 moves the head and never interrupts
    m.uc.mem_write(0x7C00, bytes(512))
    a3, c3 = m.call(0x0201, cx=0x0001)                         # at once: cylinder 0 again, no AH=00h between
    recal = (0x3F5, 0x07) in m.calls[-1]
    data = m.mem(0x7C00, 1)[0]
    return (a1 == 0 and a2 != 0 and a3 == 0 and recal and data == 0x41), f'reads AH={a1:02X},{a2:02X},{a3:02X}; third call recalibrates={recal}; byte read={data:02X} (cyl 0 = 41h)'
def r4(board, defs, site):
    m = mk(board, defs)
    if m is None: return None
    if site == 'read':
        a1, _ = m.call(0x0201)
        m.dead = True; m.noirq_reset = True
        a2, _ = m.call(0x0201)                                 # READ never ends -> recovery fd_reset, whose release raises no IRQ
    else:
        a1, _ = m.call(0x0000)                                 # controller initialised, no media established yet
        m.dead = True; m.noirq_reset = True
        a2, _ = m.call(0x0201)                                 # media probe READ ID never ends -> recovery fd_reset fails
    fi = fdinit(m)
    m.dead = False; m.noirq_reset = False
    a3, _ = m.call(0x0201)
    reset = any(p == 0x3F2 and not v & 4 for p, v in m.calls[-1])
    return (a1 == 0 and a2 != 0 and fi == 0 and reset and a3 == 0), f'{site}: AH={a1:02X},{a2:02X},{a3:02X}; FD_INIT after the failed recovery={fi}; next call resets the FDC={reset}'
SCEN = ((0x0201, 0x0501, 0, 0x7C00), (0x0512, 0x0601, 0, 0x0600))    # READ cyl 5 (cold: reset, VERSION, probe, seek, READ), FORMAT cyl 6 (FORMAT, READ ID)
def scen(m, stop_at_fail=False):
    m.uc.mem_write(0x600, b''.join(bytes([6, 0, i, 2]) for i in range(1, 19)))
    out = []
    for ax, cx, dx, bx in SCEN:
        out.append(m.call(ax, cx=cx, dx=dx, bx=bx))
    return out
def r5_targets(board, defs=()):
    """every byte but the last of: the first block of each multi-byte opcode, and the last READ ID (fd_fmtid), in a clean run of THIS build:
    (opcode, occurrence, write index, byte position, the byte that follows it)"""
    m = mk(board, defs, dt=5)
    if m is None: return None
    res = scen(m)
    if any(cf for _, cf in res): return [('REFUSAL', 'clean scenario failed: %r' % res)]
    seen = collections.Counter(); t = []
    for idx, op, pos, ln, val in m.wlog:
        if pos != 0 or ln is None or ln < 2: continue
        seen[op] += 1
        last4a = op == 0x4A and idx == max(i for i, o, q, l, v in m.wlog if o == 0x4A and q == 0)     # the READ ID after the FORMAT (fd_fmtid)
        if seen[op] > 1 and not last4a: continue
        for p in range(ln - 1): t.append((op, seen[op], idx + p, p, m.wlog[idx + p + 1][4]))
    return t
_T = {}
def r5(board, defs, tgt):
    op, nth, _, p, _ = tgt
    k = (board, tuple(defs))
    if k not in _T: _T[k] = r5_targets(board, defs)
    if _T[k] is None: return None
    own = [x for x in _T[k] if x[:2] == (op, nth) and x[3] == p]           # the same byte of the same block, located in this build's own clean trace
    if not own: return False, f'{op:02X}#{nth} byte {p + 1}: not in the clean trace of this build'
    n, nxt = own[0][2], own[0][4]
    m = mk(board, defs, dt=5)
    if m is None: return None
    m.refuse_n = n
    m.uc.mem_write(0x600, b''.join(bytes([6, 0, i, 2]) for i in range(1, 19)))
    for ax, cx, dx, bx in SCEN:
        nw0 = m.nw; ah, cf = m.call(ax, cx=cx, dx=dx, bx=bx)
        if m.refused_at is not None:
            cur = m.calls[-1]; k = m.refused_at; later = []
            for port, v in cur[k:]:
                if port == 0x3F2: break
                if port == 0x3F5: later.append(v)
            if op == 0x12: ok = later[:1] != [nxt]             # PERPENDICULAR MODE: its caller goes on to a new command (fd_perp's CF is not used)
            else: ok = later == [] and cf == 1
            return ok, f'{op:02X}#{nth} byte {p + 1} refused: AH={ah:02X} CF={cf}; FDC data writes after it, before any DOR write: {[hex(x) for x in later]}'
    return False, f'{op:02X}#{nth} byte {p + 1}: the refusal never armed (write {n} not reached)'
def r6(board, defs, case):
    if case == 'fmt':
        m = mk(board, defs, dt=2, fmt=False)
        if m is None: return None
        s1 = m.call(0x1702, dx=0)                              # AH=17h AL=2: 360 KB disk in a 1.2 MB drive
        s2 = m.call(0x0000)
        m.uc.mem_write(0x600, b''.join(bytes([1, 0, i, 2]) for i in range(1, 10)))
        s3 = m.call(0x0509, cx=0x0101, bx=0x0600)
        f = [x for x in m.log if x[0] == 'format']
        m.uc.mem_write(0x10000, bytes(range(256)) * 2); s4 = m.call(0x0301, cx=0x0101, bx=0, es=0x1000)
        m.uc.mem_write(0x20000, bytes(512)); s5 = m.call(0x0201, cx=0x0101, bx=0, es=0x2000)
        same = m.mem(0x20000, 512) == bytes(range(256)) * 2
        ok = f and f[-1][1] == 1 and f[-1][2] == 2 and s3 == (0, 0) and s5 == (0, 0) and same
        return ok, f'AH=17h {s1}, AH=00h {s2}, FORMAT cyl 1 {s3} at rate {f[-1][1] if f else None} (300k = 1) physical cyl {f[-1][2] if f else None} (double step = 2); write {s4} read {s5} same={same}'
    m = mk(board, defs)
    if m is None: return None
    a1 = m.call(0x0201); v = m.mem(0x490, 1)[0]
    if case == 'ah0':
        a2 = m.call(0x0000)
    else:
        m.dead = True; a2 = m.call(0x0201); m.dead = False     # READ never ends: the recovery reset inside the call (it succeeds)
    w = m.mem(0x490, 1)[0]
    a3 = m.call(0x0201); probe = (0x3F5, 0x4A) in m.calls[-1]
    return (v & 0x10 and w == v and not probe and a3 == (0, 0)), f'{case}: 40:90 {v:02X} -> {w:02X} after the reset ({a2}); next read {a3} re-probed media={probe}'
# M18 FL-07 (D176), 2026-10-26: 40:90 bits 2-0 hold the IBM state of the medium, not the fd_media index, when the build has FL-07 (fd_ibmst).
IBMST = (7, 7, 5, 4, 3, 7)
def st90(sy, idx): return IBMST[idx] if 'fd_ibmst' in sy else idx
def r7(board, defs, with_reset):
    m = mk(board, defs)
    if m is None: return None
    a1 = m.call(0x0201); v1 = m.mem(0x490, 1)[0]
    m.trk.clear(); m.preformat(spt=9, rate=2); m.chg = True              # swap: a 720 KB disk
    a2 = m.call(0x0201)
    a0 = m.call(0x0000) if with_reset else None
    a3 = m.call(0x0201); v3 = m.mem(0x490, 1)[0]
    return (a1 == (0, 0) and a2[0] == 6 and a3 == (0, 0) and v1 & 7 == st90(m.sy, 0) and v3 & 0x17 == 0x10 | st90(m.sy, 1)), f'reads {a1} {a2} {"AH=00h " + str(a0) + " " if with_reset else ""}{a3}; 40:90 {v1:02X} -> {v3:02X} (720 KB = index 1; IBM state 7 with M18 FL-07)'   # M18 FL-07, 2026-10-26: superseded (M15-M17): v1 & 7 == 0 and v3 & 0x17 == 0x11
def r8(board, defs):
    m = mk(board, defs, dt=2, fmt=False)
    if m is None: return None
    for c in range(40):
        for h in range(2): m.trk[(2 * c, h)] = dict(ids=[(c, h, r, 2) for r in range(1, 10)], rate=1, data={r: bytearray([c]) * 512 for r in range(1, 10)})
    a = m.call(0x0201, cx=0x0301, bx=0, es=0x2000); v = m.mem(0x490, 1)[0]; d = m.mem(0x20000, 1)[0]
    return (a == (0, 0) and v & 0x17 == 0x10 | st90(m.sy, 3) and d == 3), f'read cyl 3: {a}; 40:90 {v:02X} (360K-in-1.2M = index 3; IBM state 4 with M18 FL-07); byte {d:02X} (= 03)'   # M18 FL-07, 2026-10-26: superseded (M15-M17): v & 0x17 == 0x13
def r9(board, defs, case):
    if case == 'nocmos':
        m = mk(board, defs, dt=4, dtb=0)
        if m is None: return None
        n0 = m.nw; a = m.call(0x0201, dx=0x0001)
        return (a[1] == 1 and m.nw == n0 and not any(p == 0x3F2 for p, v in m.calls[-1])), f'drive B with CMOS type 0: {a}, FDC writes {m.nw - n0}'
    m = mk(board, defs)
    if m is None: return None
    m.dead = True; a1 = m.call(0x0201); m.dead = False
    a2 = m.call(0x0201)
    return (a1 == (0x80, 1) and a2 == (0, 0)), f'nothing turning: {a1}; the next read with a disk: {a2}'

def r10(board, defs):
    m = mk(board, defs)
    if m is None: return None
    mark(m, 0); mark(m, 1)
    a1 = m.call(0x0201)                                        # cylinder 0 read: media established, cylinder cache 0
    m.chg = True; m.recal_noirq = 1                            # a disk change; fd_clrchg's recalibrate loses its interrupt (the head is on track 0; a time-out ends fd_recal at once, no 2nd try)
    a2 = m.call(0x1600)                                        # AH=16h: fd_clrchg = seek to 1 (succeeds), then the recalibrate fails
    c94 = m.mem(0x494, 1)[0]
    a3 = m.call(0x1800, cx=79 << 8 | 18)                       # media set again (no I/O), then FORMAT cylinder 1 head 0: it must land on physical cylinder 1
    m.uc.mem_write(0x600, b''.join(bytes([1, 0, i, 2]) for i in range(1, 19)))
    a4 = m.call(0x0512, cx=0x0101, bx=0x0600)
    f = [x for x in m.log if x[0] == 'format']
    t0 = m.trk[(0, 0)]; keep0 = t0['ids'][:1] == [(0, 0, 1, 2)] and bytes(t0['data'].get(1, b''))[:1] == b'\x41'
    pos = f[-1][2] if f else None
    return (a1 == (0, 0) and a2[0] == 6 and c94 == 0xFF and a4 == (0, 0) and pos == 1 and keep0), \
        f'read {a1}; AH=16h {a2} with the recalibrate failing -> 40:94={c94:02X} (FFh = unknown); AH=18h {a3}; FORMAT C1 H0 {a4} on physical cylinder {pos}; cylinder 0 head 0 intact={keep0}'

RED_OF = {'R1': 'BUG_M15_FDS_SENSE', 'R2': 'BUG_M15_FDS_BLOCK', 'R3': 'BUG_M15_FDS_SEEK', 'R4': 'BUG_M15_FDS_INIT', 'R5': 'BUG_M15_FDS_BLOCK', 'R6': 'BUG_M15_FDS_WIPE', 'R10': 'BUG_M15_FDS_RECAL'}
RED_BUILDS = {'R11': (('-DM19_NO_FLOP3',),)}     # a row whose RED is not its BUG_ build plus M15_NO_FDSTATE
def cases(row, board):
    if row == 'R1': return [('R1 ' + k + str(i), (lambda b, d, k=k, i=i: r1(b, d, k, i))) for k in ('short',) for i in range(4)]
    if row == 'R11': return [('R11 invalid' + str(i), (lambda b, d, i=i: r11(b, d, i))) for i in range(4)]
    if row == 'R2': return [('R2 SPECIFY byte refused', r2)]
    if row == 'R3': return [('R3 seek timeout then read', r3)]
    if row == 'R4': return [('R4 ' + s, (lambda b, d, s=s: r4(b, d, s))) for s in ('read', 'probe')]
    if row == 'R5': return [('R5 %02X#%d byte %d' % (t[0], t[1], t[3] + 1), (lambda b, d, t=t: r5(b, d, t))) if t[0] != 'REFUSAL' else ('R5 REFUSAL', lambda b, d, t=t: (False, t[1])) for t in (r5_targets(board) or [('REFUSAL', 'no command block found')])]
    if row == 'R6': return [('R6 ' + c, (lambda b, d, c=c: r6(b, d, c))) for c in ('ah0', 'midreq', 'fmt')]
    if row == 'R10': return [('R10 fd_clrchg: failed recalibrate after the seek to 1', r10)]
    return []
REG = {'R1': [('R1 control: well-formed reset', r1_control)], 'R2': [('R2 no IRQ after reset release', r2_noirq)],
       'R7': [('R7 change on retry', lambda b, d: r7(b, d, False)), ('R7 change on retry, AH=00h between', lambda b, d: r7(b, d, True))],
       'R8': [('R8 360K in 1.2M', r8)], 'R9': [('R9 no CMOS type', lambda b, d: r9(b, d, 'nocmos')), ('R9 nothing turning', lambda b, d: r9(b, d, 'dead'))]}

def line(tag, name, res):
    if res is None: tally['COULD-NOT-RUN'] += 1; print('COULD-NOT-RUN', tag, name); return
    ok, ev = res
    print(('PASS' if ok else 'FAIL'), tag, name, '|', ev); tally['PASS' if ok else 'FAIL'] += 1
def red(tag, name, res):
    if res is None: tally['COULD-NOT-RUN'] += 1; print('COULD-NOT-RUN', tag, name); return
    ok, ev = res
    print(('CAUGHT' if not ok else 'NOT CAUGHT'), tag, name, '|', ev); tally['CAUGHT' if not ok else 'NOT CAUGHT'] += 1

def r5_row(board):
    caught = {}
    for name, fn in cases('R5', board):
        line(board + ' FULL', name, fn(board, ()))
        got = {}
        for defs in (('-DBUG_M15_FDS_BLOCK',), ('-DM15_NO_FDSTATE',)):
            got[defs[0]] = fn(board, defs)
        if any(v is None for v in got.values()): tally['COULD-NOT-RUN'] += 1; print('COULD-NOT-RUN', board, name, 'RED builds'); continue
        c = [not v[0] for v in got.values()]
        if c[0] != c[1]: tally['FAIL'] += 1; print('FAIL', board, name, '| BUG_M15_FDS_BLOCK and M15_NO_FDSTATE disagree:', got); continue
        if c[0]: tally['CAUGHT'] += 2; print('CAUGHT', board, 'BUG_M15_FDS_BLOCK + M15_NO_FDSTATE', name, '|', got['-DM15_NO_FDSTATE'][1])
        else: print('     (L0 also stops here: a regression row, not a RED)', board, name)
        caught[name] = c[0]
    n = sum(caught.values())
    line(board + ' FULL', 'R5 at least one block that L0 continues after a refused byte (the RED population is not empty)', (n > 0, f'{n} of {len(caught)} targets are REDs'))

for board in boards:
    for row in rows:
        if row == 'R5': r5_row(board); continue
        for name, fn in REG.get(row, []):
            for defs, tag in (((), board + ' FULL'), (('-DM15_NO_FDSTATE',), board + ' NO_FDSTATE')):
                line(tag, name, fn(board, defs))
        for name, fn in cases(row, board):
            line(board + ' FULL', name, fn(board, ()))
            for defs in RED_BUILDS.get(row, (('-D' + RED_OF.get(row, ''),), ('-DM15_NO_FDSTATE',))):
                red(board + ' ' + defs[0][2:], name, fn(board, defs))
print('TALLY', dict(tally))
build((), board='pb686')                                        # leave the FULL pb686 test image last (vbuild convention)
sys.exit(1 if tally['FAIL'] or tally['NOT CAUGHT'] or tally['COULD-NOT-RUN'] else 0)
