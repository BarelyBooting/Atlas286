# SPDX-License-Identifier: MIT
"""M15 PARCLN: parity restore after an INT 15h 87h latch (switch M15_NO_PARCLN; M15Q-14 YES, D79; contract docs/M15-GROUP-CONTRACTS-2026-10-13.md section 9, records branch).
Unicorn (evidence U: a model of the CPU, RAM with A20 by aliasing, the 8042 of tests/test_m13_kbc.py KM, and port 61h as the AT describes it, below).
NOT 86Box, NOT iron. A latch during a move cannot be induced on iron (class DC): the model is the only place the cleanup is driven.

Usage: python tests/test_m15_parcln.py [pb686|86box-neat|both] [R1 ... R5]     (default: both boards, every row)

THE CONTRACT (own words there): after an INT 15h 87h move that saw a parity or I/O-check latch, Atlas clears the latch and leaves port 61h bits 2 and 3 (the two check
enables, written 1 = check OFF) exactly as they were before the move; it never arms a check the user or Setup turned off. The latch is still reported (AH = 01h, CF = 1).
L0 (at.asm pm87 .par) writes `or 0Ch` then `and 0F3h`: both checks end ARMED whatever they were.

THE MODEL (P61 below, active only for the 87h call; POST runs on the unchanged B1M port): IN 61h returns the enable/speaker bits last written (bits 0-3) with bit 7 = the
parity latch and bit 6 = the I/O-channel-check latch; an OUT with bit 2 set clears the parity latch, with bit 3 set the I/O-check latch. A latch is injected when pm87 (the
protected-mode half of 87h, address from the symbol map) starts, i.e. during the move. The enables "before the move" are written into the model before the call.
Addresses come from the symbol map (-DSYMMAP); NMI_FLG from src/core/priv.inc (tests/priv.py); nothing is typed.

Rows (GREEN on the FULL build; the build(s) that must make the same assertion FAIL):
  R1 PC-R1 enables (partly or wholly) off before the move, a latch during it: bits 2 and 3 as found after, latch cleared, AH = 01h CF = 1, speaker bits 0-1 kept       M15_NO_PARCLN
  R2 PC-R2 both enables on before, a latch during it: both on after (regression of what L0 already does), latch cleared, AH = 01h CF = 1                               BUG_M15_PARCLN_KEEPOFF
  R3 PC-R3 no latch: the call makes no OUT 61h at all; AH = 00h CF = 0; bits 2 and 3 as found                                                                          BUG_M15_PARCLN_ALWAYS
  R4 PC-R4 B5 invariant with the new writer: (a) with both checks off (POST's pre-arm state) and a latch, no OUT 61h of the call clears bit 2 or bit 3, even for one
     write (the cleanup never arms a check)                                                                                                                             M15_NO_PARCLN
     (b) on the cold POST of the same build the cleanup site (pm87.par) never runs before POST's own arming write (regression; tests/test_m15_b5.py is the full B5 row)
  R5 order (prior-art note trap 4): with NMI_FLG = 1 the latch clear (last OUT 61h) comes before the NMI unmask (port 70h written with bit 7 clear)   regression
Every RED row runs on FULL (must PASS) and on each named RED build (must FAIL: CAUGHT). A build that cannot be built is COULD-NOT-RUN, never PASS.
Exit 1 on any FAIL, NOT CAUGHT or COULD-NOT-RUN."""
import sys, os, collections
sys.path.insert(0, 'tests')
from harness import *
from priv import P, PH
import test_m13_kbc as K13            # the 8042 model KM (importing runs no test: its main is guarded)

BOARDS = ('pb686', '86box-neat')
args = sys.argv[1:]
boards = [a for a in args if a in BOARDS] or list(BOARDS)
rows = [a for a in args if a[:1] == 'R'] or ['R%d' % i for i in range(1, 6)]
tally = collections.Counter()
def rd(m, a, n=2): return int.from_bytes(m.mem(a, n), 'little')
def R(m, r): return m.uc.reg_read(r)

_B = {}
def B(defs, board):
    k = (tuple(defs), board)
    if k not in _B:
        try: _B[k] = build(tuple(defs), board=board)
        except SystemExit as e: _B[k] = None; print('     build of', board, defs, 'failed:', str(e)[-300:])
    return _B[k]

PAR, IOC = 0x80, 0x40                 # the latch bits of an IN 61h
class P61(K13.KM):
    def __init__(s, img, syms, cmos, **k):
        s.real61, s.l61, s.inject, s.injected, s.w61 = False, 0, 0, False, []
        s.post61, s.par_runs = [], []
        super().__init__(img, syms, cmos, **k)
        uc = s.uc
        a = 0xF0000 + syms['pm87']
        def at_pm87(uc_, addr, size, ud):
            if s.real61 and s.inject: s.l61 |= s.inject; s.injected = True
        uc.hook_add(UC_HOOK_CODE, at_pm87, None, a, a)
        a = 0xF0000 + syms['pm87.par']
        uc.hook_add(UC_HOOK_CODE, lambda uc_, addr, size, ud: s.par_runs.append(len(s.post61)), None, a, a)
    def _in(s, uc, port, size, ud):
        if port == 0x61 and s.real61: return (s.p61w & 0x0F) | s.l61
        return super()._in(uc, port, size, ud)
    def _out(s, uc, port, size, val, ud):
        if port == 0x61:
            (s.w61 if s.real61 else s.post61).append(val & 255)
            if s.real61:
                if val & 4: s.l61 &= ~PAR
                if val & 8: s.l61 &= ~IOC
        super()._out(uc, port, size, val, ud)

def mk(board, defs):
    b = B(defs, board)
    if b is None: return None
    img, syms = b
    c = K13.cmos_b1(False)
    m = P61(img, syms, c, port=0x49, ram_kb=2048)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    m.add_card(0x3D4)
    m.syms = syms
    return m

def post(m, max_insn=150_000_000):
    fin = 0xF0000 + m.syms['int19']
    cs, ip = m.boot(fin, max_insn=max_insn, max_resets=40)
    m.reached = (cs << 4) + ip == fin
    return m

_P = {}
def posted(board, defs):
    """one cold POST per build, reused by the INT 15h rows (each row sets the state it needs)"""
    k = (board, tuple(defs))
    if k not in _P:
        m = mk(board, defs)
        _P[k] = None if m is None else post(m)
        if _P[k] is not None and not _P[k].reached: print('     POST of', board, defs, 'did not reach INT 19h'); _P[k] = None
    m = _P[k]
    if m is not None:
        m.ibf = False; m.p61_in = None; m.latch = False
        m.real61, m.l61, m.inject, m.injected, m.w61 = False, 0, 0, False, []
    return m

RET = 0x5200
def desc(limit, base, acc): return limit.to_bytes(2, 'little') + (base & 0xFFFF).to_bytes(2, 'little') + bytes([(base >> 16) & 255, acc, 0, 0])
def go87(m, before, inject, flags=0x202, words=16):
    """INT 15h 87h with port 61h bits 0-3 = `before` and the latch bits `inject` set when pm87 starts. Follows the CPU reset of the 09h return. Returns a dict."""
    TB = 0x9000
    t = bytes(16) + desc(words * 2 - 1, 0x20000, 0x93) + desc(words * 2 - 1, 0x110000, 0x93) + bytes(16)
    m.uc.mem_write(TB, t + bytes(0x30 - len(t)))
    m.uc.mem_write(0x20000, bytes((i * 5 + 3) & 255 for i in range(words * 2))); m.uc.mem_write(0x110000, bytes(words * 2))
    m.uc.mem_write(RET, b'\xF4')
    m.a20 = False
    m.p61w, m.l61, m.inject, m.injected, m.w61, m.real61 = before, 0, inject, False, [], True
    n_pw = len(m.pw)
    uc = m.uc
    for r, v in ((UC_X86_REG_AX, 0x8700), (UC_X86_REG_CX, words), (UC_X86_REG_ES, 0), (UC_X86_REG_SI, TB), (UC_X86_REG_DS, 0x40), (UC_X86_REG_SS, 0x30), (UC_X86_REG_SP, 0xFA), (UC_X86_REG_CS, 0xF000)):
        uc.reg_write(r, v)
    uc.mem_write(0x3FA, RET.to_bytes(2, 'little') + (0).to_bytes(2, 'little') + flags.to_bytes(2, 'little'))
    uc.reg_write(UC_X86_REG_EFLAGS, 2)
    pc = 0xF0000 + rd(m, 0x15 * 4); n = 0
    try:
        while n < 4:
            m.reset_req = False
            uc.emu_start(pc, RET, 0, 6_000_000)
            if m.reset_req:
                m.reset(); pc = 0xFFFF0; n += 1
                continue
            break
    finally:
        m.real61 = False
    cs, ip, fl, ax = R(m, UC_X86_REG_CS), R(m, UC_X86_REG_EIP), R(m, UC_X86_REG_EFLAGS), R(m, UC_X86_REG_AX)
    return dict(back=(cs << 4) + ip == RET, resets=n, ah=ax >> 8, cf=fl & 1, after=m.p61w, latch=m.l61, w61=list(m.w61), injected=m.injected,
                moved=m.mem(0x110000, words * 2) == m.mem(0x20000, words * 2), pw=m.pw[n_pw:])
def name61(v): return '%02X (parity %s, IOCHK %s)' % (v, 'off' if v & 4 else 'on', 'off' if v & 8 else 'on')
def ev(r, before): return (f'before {name61(before)} -> after {name61(r["after"])}; OUT 61h {[hex(v) for v in r["w61"]]}; latch left {r["latch"]:02X}; '
                           f'AH={r["ah"]:02X} CF={r["cf"]} back={r["back"]} resets={r["resets"]} injected={r["injected"]}')

# ---------------------------------------------------------------------------------------------------- the rows: each returns (ok, evidence) or None (could not run)
def r_latch(board, defs, before, inject):
    """R1 / R2: a latch during the move: the enables as found, the latch cleared, AH = 01h CF = 1"""
    m = posted(board, defs)
    if m is None: return None
    r = go87(m, before, inject)
    ok = (r['back'] and r['injected'] and r['ah'] == 1 and r['cf'] == 1 and (r['after'] & 0x0F) == (before & 0x0F) and r['latch'] == 0 and r['moved'])
    return ok, ev(r, before)
def r3(board, defs, before):
    m = posted(board, defs)
    if m is None: return None
    r = go87(m, before, 0)
    ok = r['back'] and r['ah'] == 0 and r['cf'] == 0 and not r['w61'] and (r['after'] & 0x0F) == (before & 0x0F) and r['moved']
    return ok, ev(r, before)
def r4a(board, defs, inject):
    m = posted(board, defs)
    if m is None: return None
    before = 0x0C
    r = go87(m, before, inject)
    arming = [v for v in r['w61'] if v & 0x0C != 0x0C]
    ok = r['back'] and r['injected'] and r['ah'] == 1 and bool(r['w61']) and not arming
    return ok, ev(r, before) + f'; writes that enable a check: {[hex(v) for v in arming]}'
def r4b(board, defs):
    m = posted(board, defs)
    if m is None: return None
    arm = next((i for i, v in enumerate(m.post61) if v & 0x0C != 0x0C), None)
    early = [i for i in m.par_runs if arm is None or i <= arm]
    ok = arm is not None and not early
    return ok, f'POST: {len(m.post61)} OUT 61h, first arming write #{arm} ({hex(m.post61[arm]) if arm is not None else None}); pm87.par runs before it: {len(early)}'
def r5(board, defs):
    m = posted(board, defs)
    if m is None: return None
    m.uc.mem_write(PH('NMI_FLG'), bytes([1]))
    r = go87(m, 0x04, IOC)
    i61 = [i for i, (p, v) in enumerate(r['pw']) if p == 0x61]
    un = [i for i, (p, v) in enumerate(r['pw']) if p == 0x70 and not v & 0x80]
    ok = r['back'] and r['ah'] == 1 and bool(i61) and bool(un) and i61[-1] < un[-1] and not [i for i in un if i61[0] < i < i61[-1]]
    return ok, ev(r, 0x04) + f'; last OUT 61h at #{i61[-1] if i61 else None}, NMI unmask writes at {un}'

RED_OF = {'R1': ('M15_NO_PARCLN',), 'R2': ('BUG_M15_PARCLN_KEEPOFF',), 'R3': ('BUG_M15_PARCLN_ALWAYS',), 'R4': ('M15_NO_PARCLN',)}
def cases(row):
    if row == 'R1': return [('R1 enables before %s, latch %02X during the move' % (name61(b), l), (lambda bd, d, b=b, l=l: r_latch(bd, d, b, l)))
                            for b, l in ((0x04, IOC), (0x08, PAR), (0x07, IOC), (0x0C, PAR | IOC))]
    if row == 'R2': return [('R2 enables before %s, latch %02X during the move' % (name61(b), l), (lambda bd, d, b=b, l=l: r_latch(bd, d, b, l)))
                            for b, l in ((0x00, IOC), (0x00, PAR), (0x03, PAR | IOC))]
    if row == 'R3': return [('R3 no latch, enables before %s' % name61(b), (lambda bd, d, b=b: r3(bd, d, b))) for b in (0x00, 0x0C)]
    if row == 'R4': return [('R4a both checks off, latch %02X: the call never enables a check' % l, (lambda bd, d, l=l: r4a(bd, d, l))) for l in (IOC, PAR)]
    return []
REG = {'R4': [('R4b cold POST: pm87.par never runs before POST\'s own arming write', r4b)],
       'R5': [('R5 latch clear before the NMI unmask (NMI_FLG = 1)', r5)]}

def line(tag, name, res):
    if res is None: tally['COULD-NOT-RUN'] += 1; print('COULD-NOT-RUN', tag, name); return
    ok, e = res
    print(('PASS' if ok else 'FAIL'), tag, name, '|', e); tally['PASS' if ok else 'FAIL'] += 1
def red(tag, name, res):
    if res is None: tally['COULD-NOT-RUN'] += 1; print('COULD-NOT-RUN', tag, name); return
    ok, e = res
    print(('CAUGHT' if not ok else 'NOT CAUGHT'), tag, name, '|', e); tally['CAUGHT' if not ok else 'NOT CAUGHT'] += 1

if __name__ == '__main__':
    for board in boards:
        for row in rows:
            for name, fn in REG.get(row, []):
                for defs, tag in (((), board + ' FULL'), (('-DM15_NO_PARCLN',), board + ' NO_PARCLN')):
                    line(tag, name, fn(board, defs))
            for name, fn in cases(row):
                line(board + ' FULL', name, fn(board, ()))
                for d in RED_OF[row]:
                    red(board + ' ' + d, name, fn(board, ('-D' + d,)))
    print('TALLY', dict(tally))
    build((), board='pb686')                                        # leave the FULL pb686 test image last (vbuild convention)
    sys.exit(1 if tally['FAIL'] or tally['NOT CAUGHT'] or tally['COULD-NOT-RUN'] else 0)
