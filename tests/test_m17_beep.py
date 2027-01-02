# SPDX-License-Identifier: MIT
"""M17 B2-16 (D151, D154-1 section B; switch M17_NO_POSTBEEP): one short beep at the end of a successful POST, on by default, a Setup option turns it off.
Evidence label U: models of the CPU, RAM, the port-write log (tests/test_m14_g2.py G2M) and a BDA tick model made here; nothing here ran on iron or in 86Box.
    python tests/test_m17_beep.py        (from the worktree root; builds pb686 and 86box-neat, then the REDs)

The design (D154 section B): the call sits at the single INT 19h hand-off of POST (after the last POST line and any keyboard-prompt beep, before the NMI and
DMA hand-off writes), cold and warm alike; a halted POST never reaches it.  896 Hz (PIT count 0533h, the divisor c1_beep uses), about 250 ms timed by the BDA tick
(5 ticks), with a bound of 65,536 passes of an unmoved tick so a dead IRQ 0 cannot hang it.  CMOS 3Bh bit 1, 1 = beep Off (existing CMOS, 3Bh = 01h, beeps).
The beep never writes a port-61h value that enables the RAM parity or I/O channel check (bits 2 and 3 stay set), so it is not a second "arming" site (test_m15_b5 B5d2).

How the checks read the build: the OUT log without CMOS-index writes (port 70h) of this build is compared with the log of the -DM17_NO_POSTBEEP build of the same
board (the M16 behaviour): the beep case is that log with exactly one inserted block [OUT 43h B6h, 42h 33h, 42h 05h, 61h on, 61h off]; the silent case is that log
unchanged.  Nothing is typed from the source except the divisor and the tick count the design names.

Rows (each on pb686 and 86box-neat):
  BP0  precondition: cold POST reached INT 19h
  BP1  cold, CMOS 3Bh = 00h: the log is the base log plus the one block, and the block sits after the last port-80h / CRTC / COM1 write of the base log (after the last POST
       line) and before the DMA-mask write of the hand-off
  BP2  the block: PIT mode B6h, count 0533h, speaker-on then speaker-off, every 61h write of the block keeps bits 2 and 3 set (no check enabled), off leaves bits 0-1 clear
  BP3  bench CMOS (3Bh = 01h, NUM LOCK only; no re-init) beeps; the byte is not rewritten
  BP4  3Bh bit 1 = 1 (02h, 03h): silent, the log equals the base log
  BP5  3Bh = 02h / 03h: NUM LOCK follows bit 0 only (40:17 bit 5 clear / set): cmos.asm tests the bit, not the byte
  BP6  warm start (0:472 = 1234h after a cold run): the block again
  BP7  halted POST (the 8042 self-test is never answered, checkpoint F2): the log equals the base log, INT 19h not reached. M18 IS-17 (D210), 2026-10-26:
       superseded "8042 self-test answers 01h"; a wrong answer now warns and POST goes on
  BP8  IRQ 0 dead (the BDA tick never moves): the speaker is off again, INT 19h reached, tick reads in the beep window within the bound
  BP9  IRQ 0 alive (a tick model: each read of 40:6C inside the window returns one more): the window spans exactly 5 ticks
  BS1  Setup: NUM LOCK save keeps 3Bh bit 1 (02h -> On gives 03h; 03h -> Off gives 02h)
  BS2  Setup lists "Beep after POST" in Advanced next to the other 3Bh/3Dh options; Right/Left toggle bit 1 only; the shown value follows (bit set = Off)
REDs (each build must FAIL the rows named):
  M17_NO_POSTBEEP        BP1 BP2 BP3 BP6 BP8 BP9 BS1 BS2     (the M16 configuration: no beep, no Setup item, NUM LOCK mask FFh)
  BUG_M17_BEEP_ALWAYS    BP4        (the CMOS bit is ignored)
  BUG_M17_BEEP_NOBOUND   BP8        (no bound on the tick wait)
  BUG_M17_BEEP_NORESTORE BP2        (the speaker is left on)
  BUG_M17_BEEP_ENABLE    BP2        (the block writes 61h with the check enables clear)
  BUG_M17_BEEP_EARLY     BP1        (the call before the Setup window, not at the hand-off)
  BUG_M17_BEEP_SHORT     BP9        (one tick, not five)
  BUG_M17_BEEP_NUMFF     BS1        (Setup's NUM LOCK keeps mask FFh)
Exit 1 on a FAIL or a RED not caught; 2 on COULD-NOT-RUN only."""
import sys, os, pathlib, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / 'tests')); sys.path.insert(0, str(ROOT / 'tools'))
_argv = sys.argv; sys.argv = [_argv[0]]
import test_m14_g2 as G2
import test_setup as TS
from harness import *
sys.argv = _argv

tally = collections.Counter()
RES = {}
QUIET = [False]
def row(name, ok, msg=''):
    ok = bool(ok)
    RES[name] = ok
    if QUIET[0]: return ok
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:300])
    return ok

TICKS = 5                  # the design: about 250 ms = five BDA ticks of 54.9 ms
DIV = 0x0533               # 896 Hz, the divisor c1_beep uses
TICK_LO, TICK_HI = 0x46C, 0x46E

class BM(G2.G2M):
    """G2M + the beep window: from the speaker-on write to the speaker-off write, reads of 40:6C are counted; tick='fast' makes each read return one more"""
    def __init__(s, *a, tick='dead', **k):
        s.tick, s.win, s.reads, s.tvals, s.wins, s.ons = tick, False, 0, [], [], 0
        super().__init__(*a, **k)
        s.uc.hook_add(UC_HOOK_MEM_READ, s._rd_tick, None, TICK_LO, TICK_HI - 1)
    def _rd_tick(s, uc, access, addr, size, value, ud):
        if not s.win: return
        s.reads += 1
        if s.tick == 'fast':
            w = (int.from_bytes(uc.mem_read(TICK_LO, 2), 'little') + 1) & 0xFFFF
            uc.mem_write(TICK_LO, w.to_bytes(2, 'little'))
        s.tvals.append(int.from_bytes(uc.mem_read(TICK_LO, 2), 'little'))
    def _out(s, uc, port, size, val, ud):
        val &= 255
        if port == 0x61:
            if val & 3 == 3 and not s.win:
                s.win, s.reads, s.tvals = True, 0, []; s.ons += 1
            elif val & 3 == 0 and s.win:
                s.win = False; s.wins.append((s.reads, list(s.tvals)))
        super()._out(uc, port, size, val, ud)

def post(B, cmos=None, tick='dead', selftest=None, warm=False, max_insn=60_000_000, silent=False):
    img, syms = B
    c = cmos if cmos is not None else cmos_default()
    m = BM(img, syms, c, tick=tick, kbc=None, sysflag=False, ram_kb=1024)
    if selftest is not None: m.selftest = selftest
    if silent: m.kbc_status = 0x00              # M18 IS-17: the 8042 never sets output-buffer-full, so the self-test is never answered (F2)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    m.add_card(0x3D4)
    fin = 0xF0000 + syms['int19']
    cs, ip = m.boot(fin, max_insn=max_insn)
    m.reached = (cs << 4) + ip == fin
    if warm and m.reached:
        m.pw.clear(); m.wins.clear(); m.ons = 0; m.win = False
        G2.wr(m, 0x472, 0x1234)
        m.kbc_status |= 4
        m.uc.mem_write(0xB8000, bytes(4000))
        cs, ip = m.boot(fin, max_insn=max_insn, max_resets=40)
        m.reached = (cs << 4) + ip == fin
    return m

def flt(m): return [(p, v) for p, v in m.pw if p != 0x70]      # CMOS index writes differ (the option is read); they carry no state of the beep

def cm(b3b=None):
    c = cmos_default()
    if b3b is not None: c[0x3B] = b3b
    fix_sums(c)
    return c

def block_at(g, base):
    """-> (p, block) if g is base with one block inserted at p, else (None, why)"""
    p = 0
    while p < min(len(g), len(base)) and g[p] == base[p]: p += 1
    n = len(g) - len(base)
    if n <= 0: return None, f'len {len(g)} vs base {len(base)}'
    if g[p + n:] != base[p:]: return None, f'tail differs after the block at {p} (n={n})'
    return p, g[p:p + n]

cache = {}
def B(defs, board):
    k = (tuple(defs), board)
    if k not in cache: cache[k] = build(tuple(defs), board=board)
    return cache[k]

POSTLINE_PORTS = (0x80, 0x3D4, 0x3D5, 0x3F8)

def rows_post(defs, board, tag, base_logs):
    Bg = B(defs, board)
    m = post(Bg, cm(0x00))
    row(f'BP0 [{tag}] precondition: cold POST reached INT 19h', m.reached, f'reached={m.reached}')
    g = flt(m); base = base_logs['cold']
    p, blk = block_at(g, base)
    ok1 = p is not None and len(blk) == 5
    last_line = max((i for i, (pt, v) in enumerate(base) if pt in POSTLINE_PORTS), default=-1)
    dma = next((i for i, (pt, v) in enumerate(base) if pt == 0x0F and i > last_line), None)
    row(f'BP1 [{tag}] cold, 3Bh = 00h: the base log plus one 5-write block, after the last POST-line write (index {last_line}) and before the DMA-mask write ({dma})',
        ok1 and last_line < p <= (dma if dma is not None else 10**9), f'p={p} {blk if p is None else len(blk)}')
    if ok1:
        (p43, v43), (p42a, v42a), (p42b, v42b), (pon, von), (poff, voff) = blk
        row(f'BP2 [{tag}] block: OUT 43h B6h, 42h {DIV & 255:02X}h {DIV >> 8:02X}h, speaker on (bits 0-1 set), then off (bits 0-1 clear); bits 2 and 3 of both 61h writes stay set',
            (p43, v43, p42a, v42a, p42b, v42b) == (0x43, 0xB6, 0x42, DIV & 255, 0x42, DIV >> 8) and pon == 0x61 == poff and von & 3 == 3 and voff & 3 == 0 and von & 0x0C == 0x0C and voff & 0x0C == 0x0C,
            f'{[(hex(a), hex(b)) for a, b in blk]}')
    else:
        row(f'BP2 [{tag}] block shape', False, f'no block: {blk}')
    # bench CMOS: 3Bh = 01h
    c = cm(0x01); m1 = post(Bg, c)
    p1, b1 = block_at(flt(m1), base_logs['b01'])
    row(f'BP3 [{tag}] bench CMOS (3Bh = 01h, no re-init) beeps and 3Bh is still 01h', m1.reached and p1 is not None and len(b1) == 5 and c[0x3B] == 0x01 and m1.cmos[0x3B] == 0x01, f'p={p1} 3Bh={m1.cmos[0x3B]:02X}')
    # bit 1 = Off
    for v in (0x02, 0x03):
        c = cm(v); m2 = post(Bg, c)
        row(f'BP4 [{tag}] 3Bh = {v:02X}h (beep Off): silent, the log equals the base log; NUM LOCK follows bit 0 only (BP5)', m2.reached and flt(m2) == base_logs[f'b{v:02X}'] and m2.ons == base_logs[f'ons{v:02X}'],
            f'reached={m2.reached} len={len(flt(m2))} base={len(base_logs[f"b{v:02X}"])} on-writes {m2.ons}')
        num = G2.rd(m2, 0x417, 1) & 0x20
        row(f'BP5 [{tag}] 3Bh = {v:02X}h: 40:17 bit 5 (NUM LOCK) = {"set" if v & 1 else "clear"}', m2.reached and bool(num) == bool(v & 1), f'40:17 = {G2.rd(m2, 0x417, 1):02X}')
    # warm
    mw = post(Bg, cm(0x00), warm=True)
    pw_, bw = block_at(flt(mw), base_logs['warm'])
    row(f'BP6 [{tag}] warm start (0:472 = 1234h): the block again', mw.reached and pw_ is not None and len(bw) == 5, f'reached={mw.reached} p={pw_}')
    # halted
    mh = post(Bg, cm(0x00), silent=True, max_insn=20_000_000)
    row(f'BP7 [{tag}] halted POST (8042 self-test never answered, F2): the log equals the base log, INT 19h not reached', (not mh.reached) and flt(mh) == base_logs['halt'], f'reached={mh.reached} len={len(flt(mh))} base={len(base_logs["halt"])}')
    # tick dead / alive
    md = m
    w = md.wins[0] if md.wins else None
    row(f'BP8 [{tag}] IRQ 0 dead (tick never moves): the beep ends, INT 19h reached; tick reads in the window {w[0] if w else None} (bound 65,536 passes + the entry read)',
        md.reached and w is not None and 0 < w[0] <= 65536 + 8 and len(set(w[1])) == 1, f'reached={md.reached} window={None if not w else (w[0], len(set(w[1])))}')
    mf = post(Bg, cm(0x00), tick='fast')
    wf = mf.wins[0] if mf.wins else None
    row(f'BP9 [{tag}] IRQ 0 alive (tick model): the window spans exactly {TICKS} ticks (first to last read) and ends by itself',
        mf.reached and wf is not None and wf[1] and wf[1][-1] - wf[1][0] == TICKS, f'window={None if not wf else (wf[0], wf[1][:1], wf[1][-1:])}')

def base_logs_for(board):
    Bb = B(('-DM17_NO_POSTBEEP',), board)
    out = {}
    out['cold'] = flt(post(Bb, cm(0x00)))
    for v in (0x01, 0x02, 0x03):
        mm = post(Bb, cm(v)); out[f'b{v:02X}'] = flt(mm); out[f'ons{v:02X}'] = mm.ons
    out['warm'] = flt(post(Bb, cm(0x00), warm=True))
    out['halt'] = flt(post(Bb, cm(0x00), silent=True, max_insn=20_000_000))
    return out

# ----------------------------------------------------------------------------------------------------------------------------- Setup
def setup_rows(defs, board, tag):
    img, syms = B(defs, board)
    base = cmos_default(); base[0x08] = 0x01; base[0x39] = 2
    def go(b3b, keys):
        c = bytearray(base); c[0x3B] = b3b; fix_sums(c)
        m, out = TS.run(img, syms, c, keys)
        return c, out, m
    NUM = [TS.TAB, TS.DN, TS.DN]
    c, out, _ = go(0x02, NUM + [TS.RT] + TS.SAVE)
    c2, out2, _ = go(0x03, NUM + [TS.LF] + TS.SAVE)
    row(f'BS1 [{tag}] Setup NUM LOCK save keeps 3Bh bit 1: 02h + Right -> 03h, 03h + Left -> 02h, checksums valid',
        out == out2 == 'save-reset' and c[0x3B] == 0x03 and c2[0x3B] == 0x02 and sums_ok(c) and sums_ok(c2), f'{out} {c[0x3B]:02X} {out2} {c2[0x3B]:02X}')
    # the item: find its row from the screen, not by index
    c, out, m = go(0x01, [TS.TAB])
    rows = [r for r in range(4, 18) if 'Beep after POST' in TS.screen_row(m, r)]
    n = (rows[0] - 4) if rows else None
    val = lambda mm: (TS.screen_row(mm, rows[0])[38:42].strip() if rows else None)
    if n is None:
        row(f'BS2 [{tag}] Setup Advanced lists "Beep after POST"', False, 'no such row')
        return
    c, out, m = go(0x01, [TS.TAB] + [TS.DN] * n)
    shown_on = val(m)
    c1, out1, m1 = go(0x01, [TS.TAB] + [TS.DN] * n + [TS.RT])
    shown_off = val(m1)
    c3, out3, _ = go(0x01, [TS.TAB] + [TS.DN] * n + [TS.RT] + TS.SAVE)
    c4, out4, _ = go(0x03, [TS.TAB] + [TS.DN] * n + [TS.LF] + TS.SAVE)
    row(f'BS2 [{tag}] "Beep after POST" row {n} shows On at 3Bh = 01h, Off after Right (bit set = Off); saving gives 03h (bit 0 kept); from 03h Left saves 01h',
        shown_on == 'On' and shown_off == 'Off' and out3 == out4 == 'save-reset' and c3[0x3B] == 0x03 and c4[0x3B] == 0x01 and sums_ok(c3) and sums_ok(c4),
        f'shown {shown_on!r}/{shown_off!r} saves {c3[0x3B]:02X}/{c4[0x3B]:02X} {out3}/{out4}')

BOARDS = ('pb686', '86box-neat')
REDS = ((('-DM17_NO_POSTBEEP',), ('BP1', 'BP2', 'BP3', 'BP6', 'BP8', 'BP9', 'BS1', 'BS2'), 'the M16 configuration'),
        (('-DBUG_M17_BEEP_ALWAYS',), ('BP4',), 'the CMOS bit ignored'),
        (('-DBUG_M17_BEEP_NOBOUND',), ('BP8',), 'no bound on the tick wait'),
        (('-DBUG_M17_BEEP_NORESTORE',), ('BP2',), 'the speaker left on'),
        (('-DBUG_M17_BEEP_ENABLE',), ('BP2',), 'check enables cleared by the 61h writes'),
        (('-DBUG_M17_BEEP_EARLY',), ('BP1',), 'the call before the Setup window'),
        (('-DBUG_M17_BEEP_SHORT',), ('BP9',), 'one tick, not five'),
        (('-DBUG_M17_BEEP_NUMFF',), ('BS1',), 'Setup NUM LOCK mask FFh'))

if __name__ == '__main__':
    S2 = ('-DM17_NO_S2MARK',)
    base_logs = {bd: base_logs_for(bd) for bd in BOARDS}
    for bd in BOARDS:
        rows_post((), bd, f'good {bd}', base_logs[bd])
        setup_rows(S2, bd, f'good {bd}')
    good_fails = tally['FAIL']
    missed = []
    for defs, names, why in REDS:
        res = {}
        for bd in BOARDS:
            RES.clear()
            rows_post(defs, bd, f'RED {bd} {defs[0][2:]}', base_logs[bd])
            setup_rows(defs + S2, bd, f'RED {bd} {defs[0][2:]}')
            res[bd] = dict(RES)
        for n in names:
            for bd, r in res.items():
                hit = [k for k, v in r.items() if k.startswith(n + ' ') and not v]
                print('PASS RED' if hit else 'FAIL RED', ' '.join(defs), bd, ('caught by ' if hit else 'NOT CAUGHT by ') + n, '|', why)
                if not hit: missed.append(f'{" ".join(defs)}/{bd}:{n}')
    # the RED runs print their own FAIL lines: they are not good-build failures (good_fails is taken before them)
    for bd in BOARDS: build((), board=bd)
    print(f"RESULT good builds {good_fails} FAIL; REDs missed: {missed or 'none'}")
    sys.exit(1 if good_fails or missed else 0)
