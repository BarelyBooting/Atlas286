# SPDX-License-Identifier: MIT
"""M15 B2: slave DMA channels 5 to 7 (switch M15_NO_B2; M15Q-10 YES, D79, overriding D77 (e); contract docs/M15-GROUP-CONTRACTS-2026-10-13.md section 13 and
plan section 5 edge cases 45-49, records branch). Unicorn (evidence U: a model of the CPU and an I/O-trace write trap on every OUT). NOT 86Box, NOT iron.
The 8237 mode registers are write-only (class DU): the written sequence is the evidence; no readback is modelled or needed.

Usage: python tests/test_m15_b2.py [pb686|86box-neat|both] [R1 ... R8]     (default: both boards, every row)

THE CONTRACT (own words there): POST programs each slave channel 5, 6 and 7 to single-transfer mode and leaves them masked, and leaves channel 4 in cascade, unmasked.
The master's writes and their order are unchanged. The mode-byte encoding is the one Atlas already uses for the master (no chip document is read, M15Q-35).
L0 (post.asm, POST 06h) writes the slave's channel 4 cascade byte and nothing for 5-7 (their masks are set only by the slave master clear).

THE MODEL: every OUT from the reset vector to post_setup_hook (symbol map, -DSYMMAP) is logged in order. The two 8237s are replayed from that log: a master clear
(0Dh / DAh) sets all four masks and empties the command register; a mode write (0Bh / D6h) lands on the channel its bits 1-0 select; single mask (0Ah / D4h), all-mask
(0Fh / DEh) and command (08h / D0h) as written. Nothing is typed that the live build can tell us:
  - the cascade channel is the slave selector that L0's own trace (-DM15_NO_B2) programs with mode bits 7-6 = 11; the slave population is the other three selectors
    (an empty population, or no cascade write in L0, is a refusal: FAIL, never PASS);
  - the expected mode byte of slave selector k is the master's mode byte for selector k, as L0's own trace writes it after its last master clear, with only the
    selector bits taken from k (the contract's "encoding Atlas already uses for the master").

Rows (GREEN on the FULL build; the build(s) that must make the same assertion FAIL):
  R1 / R2 / R3  channel 5 / 6 / 7: written after the last slave clear with the master-derived byte, and ends with it (edge case 46)   BUG_M15_B2_NO5 / NO6 / NO7, M15_NO_B2
  R4  every slave mode write after the last slave clear lands on a distinct channel and carries that channel's byte (cascade for ch4); none missing (edge case 47)
                                                                                                                                    BUG_M15_B2_SEL, M15_NO_B2
  R5  channel 4: last mode is cascade and it ends unmasked (edge case 45)                                                             BUG_DMA_CASCADE (tests/test_m12_pic.py)
  R6  master writes (ports 00h-0Fh and the page registers 81h-8Fh) equal in value and order to the B2-off build's (edge case 48)    BUG_M15_B2_MASTER
  R7  slave command register written after the last slave clear and the controller ends enabled (bit 2 clear) (edge case 49)       BUG_DMA_CMD (tests/test_m12_pic.py)
  R8  slave masks at post_setup_hook: channel 4 clear, channels 5-7 set                                                             BUG_M15_B2_UNMASK
Every RED row runs on FULL (must PASS) and on each named RED build (must FAIL: CAUGHT). A build that cannot be built, or a POST that does not reach post_setup_hook,
is COULD-NOT-RUN, never PASS. Exit 1 on any FAIL, NOT CAUGHT or COULD-NOT-RUN."""
import sys, collections
sys.path.insert(0, 'tests')
from harness import *

BOARDS = ('pb686', '86box-neat')
args = sys.argv[1:]
boards = [a for a in args if a in BOARDS] or list(BOARDS)
rows = [a for a in args if a[:1] == 'R'] or ['R%d' % i for i in range(1, 9)]
tally = collections.Counter()

L0 = ('-DM15_NO_B2',)
MASTER_PORTS = set(range(0x00, 0x10)) | set(range(0x81, 0x90))            # the master 8237 and the DMA page registers (80h, the POST code port, is not one)
CTL = {'m': dict(clear=0x0D, cmd=0x08, mode=0x0B, smask=0x0A, amask=0x0F), 's': dict(clear=0xDA, cmd=0xD0, mode=0xD6, smask=0xD4, amask=0xDE)}


class Trace(Machine):
    """Machine + a write trap: every OUT (port, byte) in order."""
    def __init__(s, *a, **k):
        s.log = []
        super().__init__(*a, **k)
    def _out(s, uc, port, size, val, ud):
        s.log.append((port, val & 255))
        super()._out(uc, port, size, val, ud)


_T = {}
def trace(board, defs):
    """the OUT log of one POST to post_setup_hook, or None (build failed / POST did not get there)"""
    k = (board, tuple(defs))
    if k not in _T:
        try:
            img, syms = build(tuple(defs), board=board)
        except SystemExit as e:
            print('     build of', board, defs, 'failed:', str(e)[-300:]); _T[k] = None; return None
        m = Trace(img, syms, cmos_default())
        fin = 0xF0000 + syms['post_setup_hook']
        cs, ip = m.boot(fin)
        if (cs << 4) + ip != fin:
            print('     POST of', board, defs, 'did not reach post_setup_hook'); _T[k] = None
        else:
            _T[k] = m.log
    return _T[k]


def replay(log, c):
    """one controller's state from the log: masks, command, modes, and the mode / command writes after its last master clear"""
    p = CTL[c]
    st = dict(mask=0xF, cmd=None, mode=[None] * 4, after=[], cmd_after=[], clears=0)
    for port, v in log:
        if port == p['clear']:
            st.update(mask=0xF, cmd=None, after=[], cmd_after=[]); st['clears'] += 1
        elif port == p['mode']:
            st['mode'][v & 3] = v; st['after'].append(v)
        elif port == p['smask']:
            st['mask'] = (st['mask'] | 1 << (v & 3)) if v & 4 else st['mask'] & ~(1 << (v & 3))
        elif port == p['amask']:
            st['mask'] = v & 0xF
        elif port == p['cmd']:
            st['cmd'] = v; st['cmd_after'].append(v)
    return st


_POP = {}
def population(board):
    """(cascade selector, {slave selector k: expected mode byte}) from L0's own trace, or a refusal string"""
    if board in _POP: return _POP[board]
    log = trace(board, L0)
    if log is None: _POP[board] = None; return None
    s, m = replay(log, 's'), replay(log, 'm')
    casc = sorted({v & 3 for v in s['after'] if v >> 6 == 3})
    mbyte = {v & 3: v for v in m['after']}                     # the master's encoding, selector -> byte (last write wins, as on the chip)
    if len(casc) != 1:
        r = 'refusal: L0 writes %d cascade selectors on the slave (want exactly 1): %s' % (len(casc), [hex(v) for v in s['after']])
    else:
        pop = {k: (mbyte[k] & 0xFC) | k for k in range(4) if k != casc[0] and k in mbyte}
        r = (casc[0], pop) if len(pop) == 3 else 'refusal: slave population %s (master encoding %s)' % (pop, {k: hex(v) for k, v in mbyte.items()})
    _POP[board] = r
    return r


def hx(seq): return '[' + ' '.join('%02X' % v for v in seq) + ']'
def ev(s): return 'slave modes after last clear %s, end modes %s, mask %X, cmd %s, clears %d' % (
    hx(s['after']), ['%02X' % v if v is not None else '--' for v in s['mode']], s['mask'], hx(s['cmd_after']), s['clears'])


# ---------------------------------------------------------------------------------------------------- the rows: each returns (ok, evidence) or None (could not run)
def with_state(board, defs):
    pop = population(board)
    if pop is None: return None, None, None
    log = trace(board, defs)
    if log is None: return None, None, None
    return pop, log, replay(log, 's')

def r_chan(board, defs, k):
    """R1-R3: slave selector k (channel 4 + k) written after the last slave clear with the master-derived byte, and ends with it"""
    pop, log, s = with_state(board, defs)
    if pop is None: return None
    if isinstance(pop, str): return False, pop
    casc, want = pop
    w = want[k]
    ok = w in s['after'] and s['mode'][k] == w
    return ok, 'channel %d want %02X (master selector %d byte, selector %d); %s' % (4 + k, w, k, k, ev(s))

def r4(board, defs):
    pop, log, s = with_state(board, defs)
    if pop is None: return None
    if isinstance(pop, str): return False, pop
    casc, want = pop
    sel = [v & 3 for v in s['after']]
    good = all((v >> 6 == 3) if (v & 3) == casc else (v == want[v & 3]) for v in s['after'])
    ok = good and sorted(sel) == [0, 1, 2, 3]
    return ok, 'want one write per selector: cascade on %d, %s; %s' % (casc, {k: '%02X' % v for k, v in want.items()}, ev(s))

def r5(board, defs):
    pop, log, s = with_state(board, defs)
    if pop is None: return None
    if isinstance(pop, str): return False, pop
    casc = pop[0]
    v = s['mode'][casc]
    ok = v is not None and v >> 6 == 3 and not s['mask'] & (1 << casc)
    return ok, 'cascade selector %d (from L0): %s' % (casc, ev(s))

def r6(board, defs):
    ref, log = trace(board, L0), trace(board, defs)
    if ref is None or log is None: return None
    a = [(p, v) for p, v in ref if p in MASTER_PORTS]
    b = [(p, v) for p, v in log if p in MASTER_PORTS]
    if not a: return False, 'refusal: L0 trace has no master DMA write'
    i = next((j for j in range(min(len(a), len(b))) if a[j] != b[j]), None if len(a) == len(b) else min(len(a), len(b)))
    d = '' if i is None else '; first difference at #%d: L0 %s, this build %s' % (i, a[i] if i < len(a) else None, b[i] if i < len(b) else None)
    return a == b, '%d master writes in L0, %d in this build%s' % (len(a), len(b), d)

def r7(board, defs):
    pop, log, s = with_state(board, defs)
    if pop is None: return None
    ok = s['clears'] >= 1 and bool(s['cmd_after']) and s['cmd'] is not None and not s['cmd'] & 4
    return ok, ev(s)

def r8(board, defs):
    pop, log, s = with_state(board, defs)
    if pop is None: return None
    if isinstance(pop, str): return False, pop
    casc = pop[0]
    want = 0xF & ~(1 << casc)
    return s['mask'] == want, 'want mask %X (cascade selector %d clear, the population set); %s' % (want, casc, ev(s))

ROWS = {
    'R1': ('R1 channel 5 single mode, master encoding, after the last clear', lambda b, d: r_chan(b, d, 1), ('BUG_M15_B2_NO5', 'M15_NO_B2')),
    'R2': ('R2 channel 6 single mode, master encoding, after the last clear', lambda b, d: r_chan(b, d, 2), ('BUG_M15_B2_NO6', 'M15_NO_B2')),
    'R3': ('R3 channel 7 single mode, master encoding, after the last clear', lambda b, d: r_chan(b, d, 3), ('BUG_M15_B2_NO7', 'M15_NO_B2')),
    'R4': ('R4 one mode write per slave channel, each with its own selector and byte', r4, ('BUG_M15_B2_SEL', 'M15_NO_B2')),
    'R5': ('R5 channel 4 cascade and unmasked', r5, ('BUG_DMA_CASCADE',)),
    'R6': ('R6 master DMA writes equal to the B2-off build in value and order', r6, ('BUG_M15_B2_MASTER',)),
    'R7': ('R7 slave controller enabled (command bit 2 clear) after the last clear', r7, ('BUG_DMA_CMD',)),
    'R8': ('R8 slave masks: channel 4 clear, 5-7 set', r8, ('BUG_M15_B2_UNMASK',)),
}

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
            name, fn, reds = ROWS[row]
            line(board + ' FULL', name, fn(board, ()))
            for d in reds:
                red(board + ' ' + d, name, fn(board, ('-D' + d,)))
    print('TALLY', dict(tally))
    build((), board='pb686')                                        # leave the FULL pb686 test image last (vbuild convention)
    sys.exit(1 if tally['FAIL'] or tally['NOT CAUGHT'] or tally['COULD-NOT-RUN'] else 0)
