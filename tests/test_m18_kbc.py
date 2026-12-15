# SPDX-License-Identifier: MIT
"""M18 IS-17 (the owner's AR-36, D210): the 8042 self-test (AAh) at POST.  Unicorn, both boards; an 8042 model of its own here whose output-buffer-full bit
(64h bit 0) is set only while a byte waits, and whose answer to AAh can come late (after a given number of status reads).  Nothing here ran on iron.

  K1  a wrong self-test value (01h, twice): POST goes on to the Setup hook, and the screen and COM1 say "8042 self-test (AAh): 01, continuing".
      RED: -DM18_NO_IS17 (M17: the fatal F2) fails.
  K2  no answer at all within the wait: still the fatal F2 (B3): POST stops, the last checkpoint is F2h.  Holds in both builds (not a RED).
  K3  a slow 8042: 55h comes 150,000 status reads after AAh (the M17 code gives up after 2 x 65,536 plus a 10,000-read settle): POST goes on, no warning
      line.  RED: -DM18_NO_IS17 fails (F2).
  K4  control: 55h at once: POST goes on, no warning line (both builds).

Usage: python tests/test_m18_kbc.py [pb686|86box-neat]     exit 1 on a FAIL or a RED not caught."""
import sys, collections
sys.path.insert(0, 'tests')
from harness import *
from screen import Screen, CLEAR

BOARDS = [a for a in sys.argv[1:] if a in ('pb686', '86box-neat')] or ['pb686', '86box-neat']
tally = collections.Counter()
WARN = 'Keyboard controller self-test returned 01, carrying on'    # wording D225 (AR-46 item 3), the ending AR-85 (D266); before: '... 01, continuing', and before D225 '8042 self-test (AAh): 01, continuing'
WPRE = WARN.split(' returned')[0]      # the line's fixed start, for the no-warning rows


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', ' / '.join(str(msg).splitlines())[:300])


def red(name, ok, msg=''):
    tally['RED-CAUGHT' if ok else 'RED-MISSED'] += 1
    print('PASS RED' if ok else 'FAIL RED', name, '|', ' / '.join(str(msg).splitlines())[:300])


class ST(Machine):
    """answer: the byte the 8042 gives to AAh (None = never answers); delay: status reads before it appears. Every other 8042 behaviour is the harness's."""
    answer, delay = 0x55, 0
    def __init__(s, *a, **k):
        s.pend = None; s.reads = 0; s.p80s = []; s.in_selftest = False; s.last60 = 0x00
        super().__init__(*a, **k)
        s.selftest = None                  # the harness's own immediate answer is off: this model answers AAh
    def _in(s, uc, port, size, ud):
        if port == 0x64:
            if s.pend is not None:
                s.reads += 1
                if s.reads >= s.pend[0]:
                    s.scan_q.append(s.pend[1]); s.pend = None
            return (s.kbc_status & ~1) | (1 if s.scan_q else 0)
        if port == 0x60 and s.in_selftest and not s.scan_q:
            return s.last60                # nothing waiting: a real 8042 gives its previous byte again, never a fresh 55h
        v = super()._in(uc, port, size, ud)
        if port == 0x60: s.last60 = v
        return v
    def _out(s, uc, port, size, val, ud):
        if port == 0x64 and (val & 0xFF) == 0xAB:
            s.in_selftest = False          # the self-test window is over (the interface test follows it)
        if port == 0x64 and (val & 0xFF) == 0xAA:
            s.in_selftest = True
            if s.answer is not None:
                s.pend, s.reads = (s.delay, s.answer), 0
                if s.delay == 0: s.scan_q.append(s.answer); s.pend = None
            return
        if port == 0x80: s.p80s.append(val & 0xFF)
        return super()._out(uc, port, size, val, ud)


_cache = {}
def run(board, defs, answer, delay):
    k = (board, defs)
    if k not in _cache: _cache[k] = build(defs, board=board)
    img, syms = _cache[k]
    ST.answer, ST.delay = answer, delay
    m = ST(img, syms, cmos_default(), ram_kb=640)
    m.add_card(0x3D4)
    a = 0xF0000 + syms['post_setup_hook']
    cs, ip = m.boot(a, max_insn=60_000_000)
    reached = (cs << 4) + ip == a
    scr = Screen.read(m)
    return reached, m.p80s[-1:] , scr


def k_wrong(board, defs):
    r, last, scr = run(board, defs, 0x01, 0)
    ok = r and scr.has(WARN, CLEAR)
    return ok, f'reached={r} last POST={[hex(x) for x in last]} warning line={scr.has(WARN, CLEAR)}'


def k_none(board, defs):
    r, last, scr = run(board, defs, None, 0)
    return (not r) and last == [0xF2], f'reached={r} last POST={[hex(x) for x in last]}'


def k_slow(board, defs):
    r, last, scr = run(board, defs, 0x55, 150_000)
    return r and not scr.has(WPRE, CLEAR), f'reached={r} last POST={[hex(x) for x in last]} warning line={scr.has(WPRE, CLEAR)}'


def k_fast(board, defs):
    r, last, scr = run(board, defs, 0x55, 0)
    return r and not scr.has(WPRE, CLEAR), f'reached={r} warning line={scr.has(WPRE, CLEAR)}'


for board in BOARDS:
    ok, msg = k_wrong(board, ())
    check(f'K1 [{board}] a wrong self-test value (01h): POST goes on and says "{WARN}" (AR-36)', ok, msg)
    ok, msg = k_wrong(board, ('-DM18_NO_IS17',))
    red(f'K1 [{board}] -- fails with -DM18_NO_IS17 (M17: the fatal F2)', not ok, msg)
    for defs in ((), ('-DM18_NO_IS17',)):
        ok, msg = k_none(board, defs)
        check(f'K2 [{board} {" ".join(defs) or "default"}] no answer within the wait: still the fatal F2 (B3, AR-36)', ok, msg)
    ok, msg = k_slow(board, ())
    check(f'K3 [{board}] a slow 8042 (55h after 150,000 status reads): POST goes on, no warning (AR-36)', ok, msg)
    ok, msg = k_slow(board, ('-DM18_NO_IS17',))
    red(f'K3 [{board}] -- fails with -DM18_NO_IS17 (M17 gives up after 2 x 65,536 reads: F2)', not ok, msg)
    for defs in ((), ('-DM18_NO_IS17',)):
        ok, msg = k_fast(board, defs)
        check(f'K4 [{board} {" ".join(defs) or "default"}] control: 55h at once, POST goes on, no warning', ok, msg)

print(dict(tally))
sys.exit(1 if tally['FAIL'] or tally['RED-MISSED'] else 0)
