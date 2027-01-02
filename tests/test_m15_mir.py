# SPDX-License-Identifier: MIT
"""M15 MIR: serial mirror dropout marker (switch M15_NO_MIR; M15Q-14 YES, D79; contract docs/M15-GROUP-CONTRACTS-2026-10-13.md section 14, edge cases 65, 67, 68, 69;
A4 wait row W33).  Unicorn (U) + the M11 UART model (tests/test_m11_serial.py), extended here by DX with a transmitter that stops taking characters: the line-status
register reports THR-empty (bit 5) clear for the next `stall` reads (None = for ever).  Nothing here ran on iron.

Usage: python tests/test_m15_mir.py [pb686|86box-neat|both] [R1 ... R6]     (default: both boards, every row)
  R1 MI-R1 (edge 67) COM1 found by POST, then its transmitter never empties: the flag (MIR_DRP) is set when ser_post_end runs, and POST reaches INT 19h  RED BUG_M15_MIR_NOFLAG
  R2 MI-R1 (edge 67) the same stall, but the line recovers before the monitor window: the monitor's `bda` list shows the dropout row with 01        RED BUG_M15_MIR_NOROW
  R3 MI-R2 COM1 healthy: the POST text arrives on COM1, the flag is clear at ser_post_end, and `bda` shows the row with 00                          RED BUG_M15_MIR_EARLY
  R4 MI-R3 (edge 68) ledger: MIR_DRP is a priv.inc field in the POST scratch zone, overlaps no other field, and tests/test_m9d.py F2a knows it;
     in-memory RED fixtures (the flag moved over KBR_IF, and out of the zone) must be caught.  Dynamic half: on the R1 stall the private block at
     ser_post_end differs from the -DM15_NO_MIR build's in exactly one byte, MIR_DRP                                                       RED BUG_M15_MIR_SPILL
  R5 MI-R4 (edge 69) bounded per-character time: with THR-empty never set, each transmit attempt polls at most W33's count (derived from the ser_tx
     bytes: xor cx,cx / loop = 65,536) and POST makes at most ONE timed-out attempt before INT 19h                                          RED BUG_M15_MIR_RETRY
  R6 (edge 65) COM1 absent: 40:00 = 0, no transmit attempt times out, the flag stays clear, POST reaches INT 19h                          regression (both builds)
Every RED row runs on the FULL build (must PASS), on its own BUG_ build and (where the row is about the marker) on -DM15_NO_MIR (each must be CAUGHT: the same
assertion FAILs).  Regression rows run on FULL and -DM15_NO_MIR and must PASS on both.  A build that cannot be built is COULD-NOT-RUN, never PASS.
Exit 1 on any FAIL, NOT CAUGHT or COULD-NOT-RUN."""
import sys, re, ast, collections, pathlib
sys.path.insert(0, 'tests')
from harness import *
import test_m11_serial as S
import priv

ROOT = pathlib.Path(__file__).resolve().parent.parent
BOARDS = ('pb686', '86box-neat')
args = sys.argv[1:]
boards = [a for a in args if a in BOARDS] or list(BOARDS)
rows = [a for a in args if a[:1] == 'R'] or ['R%d' % i for i in range(1, 7)]
tally = collections.Counter()
FIELD = 'MIR_DRP'
REFUSE = ('REFUSE', 'MIR_DRP is not a field of src/core/priv.inc: the row has no subject (an empty population is a refusal)')
HS = b'ATLAS!'

_B = {}
def B(defs, board):
    k = (tuple(defs), board)
    if k not in _B:
        try: _B[k] = build(tuple(defs), board=board)
        except SystemExit as e: _B[k] = None; print('     build of', board, defs, 'failed:', str(e)[-300:])
    return _B[k]

def flag_off():
    """offset of the flag in the private block, parsed from priv.inc (None: the field does not exist)"""
    return priv.P.get(FIELD)


class DX(S.M11):
    """the M11 machine; COM1's LSR reports THR-empty clear for the next `stall` reads (None: never empty).  Counts every transmit attempt (ser_tx entry), its
    LSR polls, and every timed-out attempt (ser_tx.f); stops the CPU after `cap` timed-out attempts so a RED that retries cannot run for hours"""
    def __init__(s, img, sy, *a, stall=0, cap=4, **k):
        s.stall, s.cap = stall, cap
        s.attempts, s.polls_now, s.max_polls, s.timeouts, s.capped, s.in_tx = 0, 0, 0, 0, False, False
        s.at_end = None
        super().__init__(img, sy, *a, **k)
        s.uc.hook_add(UC_HOOK_CODE, s._tx_in, None, 0xF0000 + sy['ser_tx'], 0xF0000 + sy['ser_tx'])
        s.uc.hook_add(UC_HOOK_CODE, s._tx_to, None, 0xF0000 + sy['ser_tx.f'], 0xF0000 + sy['ser_tx.f'])
        s.uc.hook_add(UC_HOOK_CODE, s._tx_out, None, 0xF0000 + sy['ser_tx.x'], 0xF0000 + sy['ser_tx.x'])
        s.uc.hook_add(UC_HOOK_CODE, s._end, None, 0xF0000 + sy['ser_post_end'], 0xF0000 + sy['ser_post_end'])
    def _tx_in(s, uc, a, sz, ud):
        s.attempts += 1; s.polls_now = 0; s.in_tx = True
    def _tx_out(s, uc, a, sz, ud):
        s.in_tx = False
    def _tx_to(s, uc, a, sz, ud):
        s.timeouts += 1
        if s.timeouts >= s.cap: s.capped = True; uc.emu_stop()
    def _end(s, uc, a, sz, ud):
        s.at_end = s.mem(priv.PRIV_PHYS, 0x400)
    def _in(s, uc, port, size, ud):
        u, r = s._find(port)
        if u is not None and u.base == 0x3F8 and r == 5 and u.present():
            if s.in_tx: s.polls_now += 1; s.max_polls = max(s.max_polls, s.polls_now)
            v = super()._in(uc, port, size, ud)
            if s.stall is None: return v & ~0x60
            if s.stall > 0: s.stall -= 1; return v & ~0x60
            return v
        return super()._in(uc, port, size, ud)


def post(board, defs, kind='16550', stall=0, cap=4):
    """POST to INT 19h (Setup hook patched to RET, so no Del window; the monitor window runs).  -> machine, or None when the build is missing"""
    b = B(defs, board)
    if b is None: return None
    img, sy = b
    us = [S.Uart(0x3F8, kind)]
    m = DX(img, sy, cmos_default(), ram_kb=640, uarts=us, stall=stall, cap=cap)
    m.extra.append((0xF0000 + sy['post_setup_hook'], bytes([0xC3])))
    m.u, m.sy = us[0], sy
    m.end = m.boot(0xF0000 + sy['int19'], max_insn=60_000_000)
    return m

def at_hook(board, defs, stall):
    """POST to the Setup hook (just before the monitor window); then the host sends the handshake, `bda` and `boot`; mon_window runs.  -> (machine, monitor text)"""
    b = B(('-DATLAS_MONITOR',) + tuple(defs), board)      # 0.96: `bda` is a monitor command
    if b is None: return None
    img, sy = b
    us = [S.Uart(0x3F8, '16550')]
    m = DX(img, sy, cmos_default(), ram_kb=640, uarts=us, stall=stall)
    m.u, m.sy = us[0], sy
    m.boot(0xF0000 + sy['post_setup_hook'], max_insn=60_000_000)
    mirrored = bytes(m.u.tx)
    m.u.tx.clear(); m.u.rx[:] = list(HS + b'bda\rboot\r')
    try: m.call('mon_window', max_insn=40_000_000)
    except Exception as e: print('     ERR', e)
    return m, mirrored, bytes(m.u.tx).decode('latin1')

def flag_at_end(m):
    o = flag_off()
    if o is None: return None
    return None if m.at_end is None else m.at_end[o]

def row_value(text):
    """the value the monitor's `bda` list gives for the mirror-dropout row, or None when there is no such row"""
    mm = re.search(r'mirror dropout[^\r\n=]*= ([0-9A-Fa-f]{2})\r?\n', text)
    return None if mm is None else int(mm.group(1), 16)

# ---------------------------------------------------------------------------------------------------- the rows: each returns (ok, evidence) or None (could not run)
def r1(board, defs):
    if flag_off() is None: return REFUSE
    m = post(board, defs, stall=None)
    if m is None: return None
    f = flag_at_end(m); com1 = S.com1(m)
    ok = com1 == 0x3F8 and m.end == (0xF000, m.sy['int19']) and f == 1 and m.timeouts == 1
    return ok, f'COM1={com1:X} end={m.end[0]:04X}:{m.end[1]:04X} (int19 {m.sy["int19"]:04X}) flag at ser_post_end={f} timed-out attempts={m.timeouts} attempts={m.attempts}'

def r2(board, defs):
    if flag_off() is None: return REFUSE
    x = at_hook(board, defs, stall=70_000)
    if x is None: return None
    m, mir, t = x
    v = row_value(t); f = m.mem(priv.PRIV_PHYS + flag_off(), 1)[0]
    ok = v == 1 and f == 1 and m.timeouts == 1 and 'booting' in t
    return ok, f'stall 70000 LSR reads: timed-out attempts={m.timeouts}, flag={f}, monitor row={v}, monitor text {len(t)} chars, row line={re.findall(r"[^\n]*mirror[^\n]*", t)}'

def r3(board, defs):
    if flag_off() is None: return REFUSE
    m = post(board, defs, stall=0)
    if m is None: return None
    f = flag_at_end(m)
    ok = f == 0 and m.timeouts == 0 and len(m.u.tx) > 200 and m.end == (0xF000, m.sy['int19'])
    return ok, f'healthy COM1: {len(m.u.tx)} bytes mirrored, timed-out attempts={m.timeouts}, flag at ser_post_end={f}'

def r3_mon(board, defs):
    if flag_off() is None: return REFUSE
    x = at_hook(board, defs, stall=0)
    if x is None: return None
    m, mir, t = x
    v = row_value(t)
    return (v == 0 and len(mir) > 200 and 'booting' in t), f'healthy COM1: {len(mir)} bytes mirrored before the window, monitor row={v}'

SCR_RE = re.compile(r'^SCRATCH = (\{.*?\})', re.M)
# 2026-10-22: test_m9d's SIZES is derived from priv.inc since 5ea1ef7 (D120), not a typed literal, so it is no longer read with literal_eval.
# Take test_m9d's own EQU_RE and field_sizes() from its AST and run them on priv.inc: the same derivation F2a uses, not a copy of it.
def m9d_sizes(t):
    keep = [n for n in ast.parse(t).body if (isinstance(n, ast.FunctionDef) and n.name == 'field_sizes')
            or (isinstance(n, ast.Assign) and [getattr(x, 'id', None) for x in n.targets] == ['EQU_RE'])]
    if len(keep) != 2: raise SystemExit('test_m9d.py: EQU_RE and field_sizes() not found (%d of 2); R4 cannot size the fields' % len(keep))
    ns = {'re': re}
    exec(compile(ast.Module(body=keep, type_ignores=[]), 'test_m9d.py', 'exec'), ns)
    return {n: s for n, (o, s, g) in ns['field_sizes']((ROOT / 'src/core/priv.inc').read_text()).items()}
def ledger_problems(P, sizes, scratch):
    """MIR_DRP against the priv.inc fields: in the POST scratch zone (live from priv_create to post_scratch_clear, i.e. through the monitor window), one byte,
    overlapping no other field; and declared POST scratch in test_m9d F2a.  -> list of problems"""
    out = []
    if FIELD not in P: return ['%s is not a field of src/core/priv.inc' % FIELD]
    o = P[FIELD]; w = sizes.get(FIELD, 1)
    if not (P['PS_LO'] <= o and o + w - 1 <= P['PS_HI']): out.append('%s %03Xh outside the POST scratch zone %03Xh-%03Xh' % (FIELD, o, P['PS_LO'], P['PS_HI']))
    for k, v in P.items():
        if k == FIELD or k.startswith(('PRIV_', 'PS_', 'TRC_')): continue
        kw = sizes.get(k, 1)
        if v <= o + w - 1 and o <= v + kw - 1: out.append('%s %03Xh overlaps %s %03Xh-%03Xh' % (FIELD, o, k, v, v + kw - 1))
    if FIELD not in scratch: out.append('%s is not in the POST-scratch set of tests/test_m9d.py F2a' % FIELD)
    return out

def r4_static():
    t = (ROOT / 'tests/test_m9d.py').read_text(encoding='utf-8')
    sizes = m9d_sizes(t); scratch = ast.literal_eval(SCR_RE.search(t).group(1))
    P = {k: v for k, v in priv.P.items()}
    n = len([k for k in P if not k.startswith(('PRIV_', 'PS_', 'TRC_'))])
    pr = ledger_problems(P, sizes, scratch)
    line('ledger', 'R4 MI-R3 %s in priv.inc: POST scratch, no overlap, known to F2a (%d priv.inc fields, %d sized)' % (FIELD, n, len(sizes)), (not pr and n > 30, pr or 'offset %03Xh' % P[FIELD]))
    if FIELD not in P:
        for nm in ('over KBR_IF', 'out of the zone'): red('ledger', 'R4 MI-R3 RED fixture: %s %s' % (FIELD, nm), None)
        return
    q = dict(P); q[FIELD] = P['KBR_IF'] + 1
    pr = ledger_problems(q, sizes, scratch)
    red('ledger', 'R4 MI-R3 RED fixture: %s moved over the KBR_IF word (%03Xh)' % (FIELD, q[FIELD]), (not any('overlaps KBR_IF' in p for p in pr), pr))
    q = dict(P); q[FIELD] = P['PS_HI'] + 1
    pr = ledger_problems(q, sizes, scratch)
    red('ledger', 'R4 MI-R3 RED fixture: %s moved out of the POST scratch zone (%03Xh)' % (FIELD, q[FIELD]), (not any('outside the POST scratch' in p for p in pr), pr))

def r4_dyn(board, defs):
    if flag_off() is None: return REFUSE
    ref = post(board, ('-DM15_NO_MIR',), stall=None); m = post(board, defs, stall=None)
    if ref is None or m is None: return None
    if ref.at_end is None or m.at_end is None: return False, 'ser_post_end never reached'
    d = [i for i in range(0x400) if ref.at_end[i] != m.at_end[i]]
    return d == [flag_off()], f'private-block offsets that differ from the -DM15_NO_MIR build at ser_post_end: {["%03Xh" % i for i in d]} (expected only {FIELD} {flag_off():03X}h)'

def w33_bound(img, sy):
    """W33 from the ser_tx bytes: `xor cx, cx` just before the poll label and a `loop` back to it -> 65,536 passes; None when the shape is not found"""
    w = sy['ser_tx.w']
    if bytes(img[w - 2:w]) != b'\x31\xc9': return None
    blk = bytes(img[w:w + 12])
    for i in range(len(blk) - 1):
        if blk[i] == 0xE2 and (w + i + 2 + ((blk[i + 1] ^ 0x80) - 0x80)) == w: return 65536
    return None

def r5(board, defs):
    b = B(defs, board)
    if b is None: return None
    n = w33_bound(*b)
    if n is None: return False, 'W33 shape (xor cx,cx ... loop .w) not found in ser_tx: refusal'
    m = post(board, defs, stall=None, cap=3)
    if m is None: return None
    ok = m.timeouts <= 1 and m.max_polls <= n and not m.capped and m.end == (0xF000, m.sy['int19'])
    return ok, f'THR never empty: timed-out attempts={m.timeouts}{" (capped: CPU stopped)" if m.capped else ""}, most LSR polls in one attempt={m.max_polls} (bound {n}), end={m.end[0]:04X}:{m.end[1]:04X}'

def r6(board, defs):
    m = post(board, defs, kind='void00')
    if m is None: return None
    o = flag_off(); f = None if o is None or m.at_end is None else m.at_end[o]
    ok = S.com1(m) == 0 and m.timeouts == 0 and m.end == (0xF000, m.sy['int19']) and f in (0, None)
    return ok, f'COM1={S.com1(m):X} timed-out attempts={m.timeouts} flag={f} end={m.end[0]:04X}:{m.end[1]:04X}'

def line(tag, name, res):
    if res is None: tally['COULD-NOT-RUN'] += 1; print('COULD-NOT-RUN', tag, name); return
    ok, ev = res
    if ok == 'REFUSE': ok = False
    print(('PASS' if ok else 'FAIL'), tag, name, '|', str(ev)[:400]); tally['PASS' if ok else 'FAIL'] += 1
def red(tag, name, res):
    if res is None or res[0] == 'REFUSE': tally['COULD-NOT-RUN'] += 1; print('COULD-NOT-RUN', tag, name, '|', '' if res is None else res[1]); return
    ok, ev = res
    print(('CAUGHT' if not ok else 'NOT CAUGHT'), tag, name, '|', str(ev)[:400]); tally['CAUGHT' if not ok else 'NOT CAUGHT'] += 1

NO = '-DM15_NO_MIR'
RED_ROWS = {   # row -> (name, function, RED builds)
    'R1': [('R1 MI-R1 COM1 stops taking characters: flag set, POST continues', r1, ('-DBUG_M15_MIR_NOFLAG', NO))],
    'R2': [('R2 MI-R1 the monitor shows the dropout', r2, ('-DBUG_M15_MIR_NOROW', NO))],
    'R3': [('R3 MI-R2 COM1 healthy: flag clear', r3, ('-DBUG_M15_MIR_EARLY',))],
    'R4': [('R4 MI-R3 dynamic: the marker store writes exactly MIR_DRP', r4_dyn, ('-DBUG_M15_MIR_SPILL',))],
    'R5': [('R5 MI-R4 bounded per-character time', r5, ('-DBUG_M15_MIR_RETRY',))],
}
FULL_ONLY = {'R3': [('R3 MI-R2 COM1 healthy: the monitor row shows 00', r3_mon)]}
REG = {'R3': [('R3 MI-R2 COM1 healthy: flag clear (regression on the fallback too)', r3)], 'R5': [('R5 MI-R4 bounded per-character time (regression on the fallback)', r5)],
       'R6': [('R6 edge 65 COM1 absent', r6)]}

if 'R4' in rows: r4_static()
for board in boards:
    for row in rows:
        for name, fn in FULL_ONLY.get(row, []):
            line(board + ' FULL', name, fn(board, ()))
        for name, fn in REG.get(row, []):
            if row == 'R6': line(board + ' FULL', name, fn(board, ()))
            line(board + ' NO_MIR', name, fn(board, (NO,)))
        for name, fn, reds in RED_ROWS.get(row, []):
            line(board + ' FULL', name, fn(board, ()))
            for d in reds:
                red(board + ' ' + d[2:], name, fn(board, (d,)))
print('TALLY', dict(tally))
build((), board='pb686')                                        # leave the FULL pb686 test image last (vbuild convention)
sys.exit(1 if tally['FAIL'] or tally['NOT CAUGHT'] or tally['COULD-NOT-RUN'] else 0)
