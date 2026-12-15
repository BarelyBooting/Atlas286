# SPDX-License-Identifier: MIT
"""M15 OROMCLN: option-ROM scan state (switch M15_NO_OROMCLN; M15Q-14 YES, D79; contract docs/M15-GROUP-CONTRACTS-2026-10-13.md section 11 and plan section 5 edge cases
57-64, records branch). Unicorn (evidence U: a model of the CPU, of RAM (tests/memmodel.B1M, 640 KB) and of the two 8259 mask registers). NOT 86Box, NOT iron.

Usage: python tests/test_m15_oromcln.py [pb686|86box-neat|both] [R1a ... R6b]     (default: both boards, every row)

THE CONTRACT (own words there): the scan keeps its own state where an option ROM cannot overwrite it, and leaves the interrupt controllers in a defined state when it
ends. Before control passes to an option ROM Atlas leaves a clean contractual state; Atlas makes NO claim about what the ROM does afterwards. What these rows check is
only Atlas's side: its own scan state survives whatever the ROM wrote, and the state Atlas re-establishes after the ROM returns.

THE MODEL. tests/test_m12_d59.M (B1M, poisoned 640 KB, event hooks; B1M keeps the two mask registers and IN 21h / A1h reads them back, so fpu_unmask's
read-modify-write sees the real slave mask) plus a snapshot (masks, IF, phase) at every entry to scan_end, and a log of every write the BIOS (CS = F000) makes in
0:0400-0:0FFF and in the private block. Nothing is typed that the live build can tell us:
  - THE OLD SCAN STATE (the population) is derived from the group-off build (-DM15_NO_OROMCLN) running one ROM that takes one timer tick (INT 08h): the watchdog count
    is the word wd_int08 writes, the scan cursor the word the scan loop head (symbol entry.scan) writes, the phase end the word POST writes between a
    scan_begin and the next loop head (scan_begin's own writes excluded). Pushes (a write within 16 bytes of SS:SP) are not state. Exactly one word each, or the row is a refusal (FAIL, never PASS). The hostile ROMs below write THESE addresses.
  - the private-block fields and the POST scratch zone come from src/core/priv.inc (tests/priv.py); the routine ranges from the symbol map (-DSYMMAP).
  - POST's master mask is the one in force when phase 1's scan_begin is entered.

Rows (GREEN on the FULL build; the build(s) that must make the same assertion FAIL):
  R1a a ROM writes FFF0h into the old watchdog count, then takes one tick: it is NOT abandoned (it finishes; OPT_WD = 0)        M15_NO_OROMCLN
  R1b a ROM writes its own segment into the old phase end: the scan still reaches the ROM at D000                               M15_NO_OROMCLN
  R1c a video ROM's INT 10h handler writes D000h into the old scan cursor while POST prints between the phases: phase 2 still
      starts where phase 1 stopped (the ROM at C800 runs)                                                                        M15_NO_OROMCLN
  R2a ROMs in both phases unmask every IRQ on both 8259s: the slave mask is FFh at the end of each phase (edge case 64)          M15_NO_OROMCLN, BUG_M15_OROMCLN_NOSLAVE
  R2b ... and at INT 19h the slave mask is FFh but IRQ9 (the INT 71h redirect, D145) and IRQ13, open only when 40:10 bit 1 says a 287 answered (fpu_unmask)   M15_NO_OROMCLN, BUG_M15_OROMCLN_NOSLAVE, M17_NO_IRQ2CASCADE
      (M17 B1-04, D143 T-04, D145, D146: fixture invalidated by an intentional contract change; semantic assertion retained; no acceptance threshold relaxed. The M16 expectation was FFh / DFh.)
  R2c ... and the master mask at the end of each phase is POST's (edge cases 62, 64; regression row: already holds)              BUG_M15_OROMCLN_NOMASTER
  R3  D59-ROM (edge case 60): a ROM at C800 lowers 40:13 by 1 KB: POST reaches INT 19h, never F7h, 40:13 = INT 12h = the lowered
      value (regression row: already holds under D59; tests/test_m12_d59.py R1 is the original)                                  BUG_D59_INSIST
  R4  ledger (edge case 63): the scan state lives in priv.inc fields of the POST scratch zone, and no BIOS write lands on the old
      words from the first scan_begin to INT 19h (base_init's zero fill before the scan is not scan state)   M15_NO_OROMCLN
  R5a zero-length ROM (length byte 0, its 64 KB sum made 0) in phase 1 at C000: never called, the scan steps 2 KB (C080 runs)     BUG_M15_OROMCLN_ZLEN
  R5b the same in phase 2 at C800 (C880 runs) (edge case 57; regression rows: already hold)                                      BUG_M15_OROMCLN_ZLEN
  R6a IF = 0 at the end of every phase, after ROMs that return with IF = 1 (edge case 61; regression row)                         BUG_M15_OROMCLN_NOCLI
  R6b a ROM that returns with IF = 0 (CLI): the next ROM is still entered with IF = 1 (edge case 61; regression row)              BUG_M15_OROMCLN_NOSTI
Edge cases 58 (length past the scan end) and 59 (bad checksum) are covered elsewhere and not repeated: tests/test_m14_g5.py A22-3 (BUG_G5_NOREFUSE), tests/test_m12_d59.py
O3 (BUG_D59_RESCAN, a video ROM past C800), tests/test_m4.py R2 (BUG_NOSCANSUM) and A22-5 (bad checksum, 2 KB step).
NOT TESTED (documented, not fixed, contract C1.8-D): a ROM that runs CLI and hangs, or masks IRQ0 and hangs, is never abandoned: the watchdog counts IRQ0 ticks.
INFO (not a gate): the same reserving ROM in the VIDEO window (phase 1) still halts F7h (docs/M12-d59.md section 6 question 1, the owner's; outside D59 and this contract).
Every row runs on FULL (must PASS) and on each named RED build (must FAIL: CAUGHT). A build that cannot be built, or a POST that does not reach its stop point where
the row needs it, is reported; a missing population is a refusal (FAIL). Exit 1 on any FAIL, NOT CAUGHT or COULD-NOT-RUN."""
import sys, bisect, collections
sys.path.insert(0, 'tests')
from harness import *
import test_m12_d59 as D59
import priv

BOARDS = ('pb686', '86box-neat')
args = sys.argv[1:]
boards = [a for a in args if a in BOARDS] or list(BOARDS)
ALL = ['R1a', 'R1b', 'R1c', 'R2a', 'R2b', 'R2c', 'R3', 'R4', 'R5a', 'R5b', 'R6a', 'R6b']
rows = [a for a in args if a in ALL] or ALL
tally = collections.Counter()
L0 = ('-DM15_NO_OROMCLN',)


def ctr(m, n): return m.mem(0x4F0 + n, 1)[0]
def rd(m, a, n=2): return int.from_bytes(m.mem(a, n), 'little')


class OM(D59.M):
    """D59.M + a snapshot (B1M's two 8259 mask registers, IF, phase) at every scan_begin / scan_end, and the BIOS's own WRITES to low memory and the private block
    (a read hook on page 0 stops Unicorn 2 in this harness, MEASURED 2026-10-15: so the phase end is found by its write, not by the loop head's read)."""
    def __init__(s, B, **kw):
        s.ends, s.begins, s.acc, s.armed = [], [], [], False
        super().__init__(B, **kw)
        sy = B['syms']
        glob = sorted(v for k, v in sy.items() if v < 0x10000 and '.' not in k)
        lab = sorted(v for k, v in sy.items() if v < 0x10000)
        s.rng = {}
        for n in ('wd_int08', 'entry.scan', 'scan_begin'):
            a = sy[n]
            L = lab if '.' in n else glob                              # a routine runs to the next global label; the loop head to the next label of any kind
            s.rng[n] = (a, L[bisect.bisect_right(L, a)])
        for n, lst in (('scan_end', s.ends), ('scan_begin', s.begins)):
            a = 0xF0000 + sy[n]
            s.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud, lst=lst, n=n: s._snap(lst, n), None, a, a)
        a = 0xF0000 + sy['entry.scan']
        s.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: setattr(s, 'armed', False), None, a, a)
        for lo, hi in ((0x400, 0xFFF), (priv.PRIV_PHYS, priv.PRIV_PHYS + 0x3FF)):
            s.uc.hook_add(UC_HOOK_MEM_WRITE, s._acc, None, lo, hi)
    @property
    def pic(s): return s.imr
    def _snap(s, lst, n):
        lst.append(dict(master=s.imr[0x21], slave=s.imr[0xA1], IF=bool(s.uc.reg_read(UC_X86_REG_EFLAGS) & 0x200), phase=s.mem(priv.PH('OPT_RUN'), 1)[0]))
        if n == 'scan_begin':
            s.armed = True                                           # from here to the first scan-loop head: the phase end is written
            if not hasattr(s, 'first'): s.first = len(s.acc)         # where the scans start in the write log
    def _acc(s, uc, access, a, size, value, ud):
        if uc.reg_read(UC_X86_REG_CS) != 0xF000: return
        sp = (uc.reg_read(UC_X86_REG_SS) << 4) + uc.reg_read(UC_X86_REG_SP)
        if abs(a - sp) < 16: return                                  # a push / call frame, not state
        s.acc.append(('e' if s.armed else 'w', a, size, uc.reg_read(UC_X86_REG_EIP) & 0xFFFF))


def post(B, rom_c0=None, extra=(), until='int19', runaway=None):
    m = OM(B, rom_c0=rom_c0)
    m.extra = list(extra)
    if runaway is not None:                                         # a ROM init entered more than 3 times is a scan that does not advance: stop, the row FAILs
        m.nrun = 0
        def ent(uc, a, sz, ud):
            m.nrun += 1
            if m.nrun > 3: uc.emu_stop()
        m.uc.hook_add(UC_HOOK_CODE, ent, None, runaway, runaway)
    cs, ip = m.boot(0xF0000 + B['syms'][until], max_insn=150_000_000, max_resets=40)
    m.reached = (cs << 4) + ip == 0xF0000 + B['syms'][until]
    m.last = getattr(m, 'last_post', 0)
    return m


_B = {}
def get(board, defs):
    k = (board, tuple(defs))
    if k not in _B:
        try:
            _B[k] = D59.get_build(tuple(defs), board)
        except SystemExit as e:
            print('     build of', board, defs, 'failed:', str(e)[-300:]); _B[k] = None
    return _B[k]


def marker(n, pre=''):
    """a valid 512-byte option ROM whose init counts itself in the byte 0:04F0+n"""
    return D59.rom('        push ds\n        xor ax, ax\n        mov ds, ax\n%s\n        inc byte [0x4F0 + %d]\n        pop ds\n        retf\n' % (pre, n), blocks=1)

TICK = D59.rom('        int 8\n        retf\n', blocks=1)                 # one timer tick while a ROM init runs (the watchdog counts it)


# ---------------------------------------------------------------------------------------------------- the population: where a build keeps the scan state
def scan_state(m):
    """{'wd': set, 'cur': set, 'end': set} of word addresses, from a POST log (see the module text)"""
    out = dict(wd=set(), cur=set(), end=set())
    for k, a, size, ip in m.acc:
        if size != 2: continue
        lo, hi = m.rng['wd_int08']
        if lo <= ip < hi: out['wd'].add(a)
        lo, hi = m.rng['entry.scan']
        if lo <= ip < hi: out['cur'].add(a)
        lo, hi = m.rng['scan_begin']
        if k == 'e' and not lo <= ip < hi: out['end'].add(a)
    return out

_POP = {}
def population(board, defs):
    """the scan-state words of a build, or a refusal string, or None (could not run)"""
    k = (board, tuple(defs))
    if k in _POP: return _POP[k]
    B = get(board, defs)
    if B is None: _POP[k] = None; return None
    m = post(B, extra=[(0xC8000, TICK)])
    st = scan_state(m)
    if not m.reached: r = 'refusal: the population POST (%s %s) did not reach INT 19h' % (board, defs or 'FULL')
    elif any(len(v) != 1 for v in st.values()): r = 'refusal: want exactly one word each, got %s' % {n: sorted(hex(a) for a in v) for n, v in st.items()}
    else: r = {n: next(iter(v)) for n, v in st.items()}
    _POP[k] = r
    return r

def old(board):
    """the group-off build's scan-state words (the addresses a hostile ROM overwrites)"""
    return population(board, L0)


# ---------------------------------------------------------------------------------------------------- the rows: each returns (ok, evidence) or None (could not run)
def need(board, defs):
    """(build, old population) or a short-circuit result"""
    B, p = get(board, defs), old(board)
    if B is None or p is None: return None, None
    return B, p

def r1a(board, defs):
    B, p = need(board, defs)
    if B is None: return None
    if isinstance(p, str): return False, p
    rom = D59.rom('        push ds\n        xor ax, ax\n        mov ds, ax\n        mov word [0x%X], 0xFFF0\n        int 8\n        inc byte [0x4F1]\n        pop ds\n        retf\n' % p['wd'], blocks=1)
    m = post(B, extra=[(0xC8000, rom), (0xD0000, marker(2))])
    wd = m.mem(priv.PH('OPT_WD'), 1)[0]
    return (m.reached and ctr(m, 1) == 1 and ctr(m, 2) == 1 and wd == 0,
            'ROM writes FFF0h at 0:%04X (old watchdog count) then INT 08h: reached=%s finished=%d next(D000)=%d OPT_WD=%d' % (p['wd'], m.reached, ctr(m, 1), ctr(m, 2), wd))

def r1b(board, defs):
    B, p = need(board, defs)
    if B is None: return None
    if isinstance(p, str): return False, p
    rom = D59.rom('        push ds\n        xor ax, ax\n        mov ds, ax\n        mov [0x%X], cs\n        inc byte [0x4F1]\n        pop ds\n        retf\n' % p['end'], blocks=1)
    m = post(B, extra=[(0xC8000, rom), (0xD0000, marker(2))])
    return (m.reached and ctr(m, 1) == 1 and ctr(m, 2) == 1,
            'ROM at C800 writes C800h at 0:%04X (old phase end): reached=%s C800=%d D000=%d' % (p['end'], m.reached, ctr(m, 1), ctr(m, 2)))

def r1c(board, defs):
    B, p = need(board, defs)
    if B is None: return None
    if isinstance(p, str): return False, p
    vid = D59.rom('''
        push ds
        xor ax, ax
        mov ds, ax
        mov word [0x40], h10
        mov [0x42], cs
        inc byte [0x4F1]
        pop ds
        retf
h10:    push ds
        push ax
        xor ax, ax
        mov ds, ax
        mov word [0x%X], 0xD000
        pop ax
        pop ds
        iret
''' % p['cur'], blocks=4)
    m = post(B, rom_c0=vid, extra=[(0xC8000, marker(2)), (0xD0000, marker(3))])
    return (m.reached and ctr(m, 1) == 1 and ctr(m, 2) == 1 and ctr(m, 3) == 1,
            'video ROM at C000 whose INT 10h writes D000h at 0:%04X (old scan cursor): reached=%s C000=%d C800=%d D000=%d' % (p['cur'], m.reached, ctr(m, 1), ctr(m, 2), ctr(m, 3)))

UNMASK = '        mov al, 0\n        out 0xA1, al\n        out 0x21, al\n'
def r2_post(board, defs):
    B = get(board, defs)
    if B is None: return None, None
    m = post(B, rom_c0=marker(1, UNMASK), extra=[(0xC8000, marker(2, UNMASK))])
    return B, m

def ends(m): return ' '.join('ph%d M=%02X S=%02X IF=%d' % (e['phase'], e['master'], e['slave'], e['IF']) for e in m.ends)

def r2a(board, defs):
    B, m = r2_post(board, defs)
    if B is None: return None
    ok = m.reached and ctr(m, 1) == 1 and ctr(m, 2) == 1 and len(m.ends) == 2 and all(e['slave'] == 0xFF for e in m.ends)
    return ok, 'ROMs at C000 and C800 write 00h to both masks: reached=%s ran %d,%d; at scan_end: %s' % (m.reached, ctr(m, 1), ctr(m, 2), ends(m))

def r2b(board, defs):
    B, m = r2_post(board, defs)
    if B is None: return None
    fpu = bool(rd(m, 0x410) & 2)
    want = 0xFF & ~0x02 & ~(0x20 if fpu else 0)       # D145: IRQ9 always open, IRQ13 with a 287: FDh / DDh (was FFh / DFh)
    return (m.reached and m.pic[0xA1] == want,
            'at INT 19h slave mask %02X, want %02X (40:10 bit 1 = %d: IRQ9 open, IRQ13 %s); reached=%s' % (m.pic[0xA1], want, fpu, 'open' if fpu else 'masked', m.reached))

def r2c(board, defs):
    B, m = r2_post(board, defs)
    if B is None: return None
    if not m.begins: return False, 'refusal: no scan_begin seen'
    want = m.begins[0]['master']
    return (m.reached and len(m.ends) == 2 and all(e['master'] == want for e in m.ends),
            'POST master mask before the scan %02X; at scan_end: %s; reached=%s' % (want, ends(m), m.reached))

def r3(board, defs):
    B = get(board, defs)
    if B is None: return None
    m = post(B, extra=[(0xC8000, D59.RESERVE)])
    kb = rd(m, 0x413)
    i12 = None
    if m.reached:
        try: i12 = m.int(0x12)['ax']
        except UcError as e: print('ERR', e)
    want = priv.PRIV_KB - 1
    return (m.reached and m.last != 0xF7 and kb == want and i12 == want,
            'ROM at C800 lowers 40:13: reached=%s last POST code %02X 40:13=%d INT 12h=%s want %d' % (m.reached, m.last, kb, i12, want))

def r4(board, defs):
    B = get(board, defs)
    p, q = old(board), population(board, defs)
    if B is None or p is None or q is None: return None
    if isinstance(p, str): return False, 'group-off ' + p
    if isinstance(q, str): return False, q
    fields = {priv.PRIV_PHYS + v: n for n, v in priv.P.items() if not n.startswith(('PRIV_', 'TRC_', 'PS_')) and priv.P['PS_LO'] <= v <= priv.P['PS_HI']}
    named = {k: fields.get(a) for k, a in q.items()}
    m = post(B, extra=[(0xC8000, TICK)])
    oldw = {a + i for a in p.values() for i in (0, 1)}
    hits = sorted({(hex(a), hex(ip)) for k, a, size, ip in m.acc[getattr(m, 'first', 0):] if any(a + i in oldw for i in range(size))})
    ok = m.reached and all(named.values()) and not hits
    return ok, 'scan state of this build: %s -> POST-scratch fields %s; BIOS writes to the old words %s: %s' % (
        {k: hex(a) for k, a in q.items()}, named, sorted(hex(a) for a in p.values()), hits[:4] or 'none')

def zlen(n):
    """a 2 KB block with length byte 0 whose bytes sum to 0 (so a 64 KB sum over it and over valid ROMs is 0 too); its init counts in 0:04F0+n"""
    b = bytearray(D59.asm('db 0x55, 0xAA, 0\n        push ds\n        xor ax, ax\n        mov ds, ax\n        inc byte [0x4F0 + %d]\n        pop ds\n        retf\n' % n).ljust(2048, b'\0'))
    b[-1] = 0; b[-1] = (-sum(b)) & 255
    return bytes(b)

def r5(board, defs, seg):
    B = get(board, defs)
    if B is None: return None
    base = seg << 4
    if seg == 0xC000:
        m = post(B, rom_c0=zlen(1), extra=[(base + 0x800, marker(2))], runaway=base + 3)
    else:
        m = post(B, extra=[(base, zlen(1)), (base + 0x800, marker(2))], runaway=base + 3)
    return (m.reached and ctr(m, 1) == 0 and ctr(m, 2) == 1,
            'zero-length ROM at %04X (its 64 KB sum is 0), ROM at %04X: reached=%s zero-length init entered %d, next ran %d' % (seg, seg + 0x80, m.reached, getattr(m, 'nrun', 0), ctr(m, 2)))

def r6a(board, defs):
    B = get(board, defs)
    if B is None: return None
    m = post(B, extra=[(0xC8000, marker(2))])
    return (m.reached and len(m.ends) == 2 and not any(e['IF'] for e in m.ends), 'at scan_end: %s; reached=%s' % (ends(m), m.reached))

def r6b(board, defs):
    B = get(board, defs)
    if B is None: return None
    cl = D59.rom('        push ds\n        xor ax, ax\n        mov ds, ax\n        inc byte [0x4F1]\n        pop ds\n        cli\n        retf\n', blocks=1)
    m = post(B, extra=[(0xC8000, cl), (0xD0000, marker(2, '        pushf\n        pop ax\n        mov [0x4F8], ax'))])
    fl = rd(m, 0x4F8)
    return (m.reached and ctr(m, 1) == 1 and ctr(m, 2) == 1 and fl & 0x200,
            'ROM at C800 returns with IF=0; ROM at D000 entered with flags %04X (IF=%d); reached=%s' % (fl, fl >> 9 & 1, m.reached))

ROWS = {
    'R1a': ('R1a old watchdog count overwritten by a ROM: the ROM is not abandoned', r1a, ('M15_NO_OROMCLN',)),
    'R1b': ('R1b old phase end overwritten by a ROM: the scan reaches D000', r1b, ('M15_NO_OROMCLN',)),
    'R1c': ('R1c old scan cursor overwritten between the phases: phase 2 starts where phase 1 stopped', r1c, ('M15_NO_OROMCLN',)),
    'R2a': ('R2a slave mask FFh at the end of each phase', r2a, ('M15_NO_OROMCLN', 'BUG_M15_OROMCLN_NOSLAVE')),
    'R2b': ('R2b slave mask at INT 19h: FFh, IRQ9 open, IRQ13 per 40:10 bit 1 [fixture invalidated by an intentional contract change; semantic assertion retained; no acceptance threshold relaxed]', r2b, ('M15_NO_OROMCLN', 'BUG_M15_OROMCLN_NOSLAVE', 'M17_NO_IRQ2CASCADE')),
    'R2c': ('R2c master mask at the end of each phase = POST\'s', r2c, ('BUG_M15_OROMCLN_NOMASTER',)),
    'R3':  ('R3 D59-ROM: a C800 ROM lowering 40:13 never halts F7h', r3, ('BUG_D59_INSIST',)),
    'R4':  ('R4 scan state in POST-scratch fields, old words never written', r4, ('M15_NO_OROMCLN',)),
    'R5a': ('R5a zero-length ROM in phase 1: skipped, 2 KB step', lambda b, d: r5(b, d, 0xC000), ('BUG_M15_OROMCLN_ZLEN',)),
    'R5b': ('R5b zero-length ROM in phase 2: skipped, 2 KB step', lambda b, d: r5(b, d, 0xC800), ('BUG_M15_OROMCLN_ZLEN',)),
    'R6a': ('R6a IF = 0 at the end of every phase', r6a, ('BUG_M15_OROMCLN_NOCLI',)),
    'R6b': ('R6b a ROM that returns with IF = 0: the next ROM is entered with IF = 1', r6b, ('BUG_M15_OROMCLN_NOSTI',)),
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
        B = get(board, ())
        if B is not None:
            mv = post(B, rom_c0=D59.RESERVE)
            print('INFO %s I1 the same reserving ROM in the VIDEO window (phase 1): reached INT 19h = %s, last POST code %02X, 40:13 = %d (outside D59 and this contract: '
                  'docs/M12-d59.md section 6 question 1)' % (board, mv.reached, mv.last, rd(mv, 0x413)))
    print('TALLY', dict(tally))
    build((), board='pb686')                                        # leave the FULL pb686 test image last (vbuild convention)
    sys.exit(1 if tally['FAIL'] or tally['NOT CAUGHT'] or tally['COULD-NOT-RUN'] else 0)
