# SPDX-License-Identifier: MIT
"""M18 memory items of the 1.0rc gap audit (D176 Tier 1c), each with its M18_NO_* switch as its RED (D178).  Unicorn, both boards, tests/memmodel.py B1M.
Nothing here ran on iron.

  IS13  bench IS-13: the extended-memory probe does not count an address alias.  A machine whose 2 MB of extended RAM also answers at 3 MB (the same
        RAM mapped twice, as a mis-set bank switch does) is sized 2048 KB BY THE PROBE (CMOS 30h/31h as the probe leaves them, read at the first
        instruction of memtest_post), not 4096; plain 2 MB and 4 MB machines are sized 2048 and 4096 KB (controls).  The cold RAM test that follows
        catches the mirror on its own and shortens the size (printed, not judged); the probe is what a warm POST keeps.  RED: -DM18_NO_IS13 (M17: no
        alias check) has the probe size the aliased machine 4096 KB.

  UX08  gap audit UX-08 (D176, AR-11): Esc skips the memory count; no other key is lost (lead, 2026-10-26).  An 8042 model of its own here (KbM):
        64h bit 0 is set only while a byte waits; the keyboard holds its bytes while the interface is off (command byte bit 4, ADh/AEh), as an AT
        keyboard does with its clock inhibited.  IRQ 1 is modelled where a hook asks for it (KbM.irq: interface on, command byte bit 0, master bit 1
        clear, IF = 1 -> INT 09h): at mt_esc (standing for "any time IF = 1 in the test"), in a phase-2 option ROM and in the Setup window.
        3 MB board (10 base windows, 32 extended windows in two 1 MB sessions); a key is pressed when the RAM test starts window N (hook on mt_win).
        U1  Esc during the base windows (Quick): the test stops after window 3; POST reaches INT 19h with the same 40:13, CMOS 30h/31h and INT 15h 88h as
            a full run, every base window tag cleared and extended memory byte for byte as the full run left it, verdict 3 (MT_SAFE 0), the line
            "Memory test (Quick): 192 KB, skipped".  RED: -DM18_NO_UX08 (M17: the keyboard stays off, the count runs to the end).
        U2  the same with Esc during the first extended session (window 13): the look is between sessions, so the test stops after window 26 (the first
            session done), the second session never runs.  RED.
        U3  the same in Thorough mode, Esc at window 2.  RED.
        U4  control, no key: all 42 windows, verdict 1, "KB OK" (both builds).
        U5  another key during the count ('A' make and break at window 3, Esc's break code 81h alone at window 20): never taken as Esc, the count runs to
            the end (both builds).
        U6  the bound: in the Esc runs of both builds no IRQ 0 is ever raised (the harness has no timer: INT 08h runs 0 times) and POST still reaches
            INT 19h, so nothing in the look waits on the tick.
        U7  GUARD (both builds): Del pressed during the count, with a phase-2 option ROM that peeks for a hotkey (INT 16h AH=01h, interrupts on): the
            Setup window opens (D12), as in M17.
        U8  GUARD (both builds): 'A' pressed during the count, the same ROM: the Setup window finds 'a' (1E61h) waiting in the BDA ring, where the ROM saw it.
        U9  the same two keys with NO phase-2 option ROM (stated difference, both outcomes checked): in M17 (-DM18_NO_UX08) the key waits in the
            keyboard until IS-03's 45h, sits in the 8042 buffer with IRQ 1 masked and is drained before kbr_post: Del does not open Setup and 'a' is
            lost; with UX-08, INT 09h took it during the count: Del opens Setup and 'a' is in the ring at the Setup window.

Usage: python tests/test_m18_mem.py [pb686|86box-neat] [IS13|UX08]     exit 1 on a FAIL or a RED not caught."""
import sys, ctypes, collections
sys.path.insert(0, 'tests')
from harness import *
from memmodel import B1M, cmos_b1
from screen import Screen, CLEAR, LOG
from priv import P, PRIV_PHYS, PRIV_KB

BOARDS = [a for a in sys.argv[1:] if a in ('pb686', '86box-neat')] or ['pb686', '86box-neat']
ITEMS = [a for a in sys.argv[1:] if a in ('IS13', 'UX08')] or ['IS13', 'UX08']
tally = collections.Counter()
MB = 0x100000


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', ' / '.join(str(msg).splitlines())[:300])


def red(name, ok, msg=''):
    tally['RED-CAUGHT' if ok else 'RED-MISSED'] += 1
    print('PASS RED' if ok else 'FAIL RED', name, '|', ' / '.join(str(msg).splitlines())[:300])


class Ext(B1M):
    """B1M with extended RAM given as (base, host buffer) pairs; the same buffer at two bases is an alias"""
    def __init__(s, img, syms, cmos, maps):
        super().__init__(img, syms, cmos, ram_kb=1024, poison=False)
        s.bufs = []
        for base, buf in maps:
            s.uc.mem_map_ptr(base, len(buf), UC_PROT_ALL, ctypes.addressof(buf))
            s.bufs.append(buf)


_cache = {}
def size_kb(board, defs, layout):
    k = (board, defs)
    if k not in _cache: _cache[k] = build(defs, board=board)
    img, syms = _cache[k]
    if layout == 'alias':
        b = ctypes.create_string_buffer(2 * MB); maps = [(MB, b), (3 * MB, b)]
    elif layout == '2mb':
        maps = [(MB, ctypes.create_string_buffer(2 * MB))]
    else:
        maps = [(MB, ctypes.create_string_buffer(4 * MB))]
    m = Ext(img, syms, cmos_b1(), maps)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], b'\xC3')
    m.add_card(0x3D4)
    probe = []
    mt = 0xF0000 + syms['memtest_post']
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: probe.append(m.cmos[0x30] | m.cmos[0x31] << 8) if not probe else None, None, mt, mt)
    a = 0xF0000 + syms['int19']
    cs, ip = m.boot(a, max_insn=200_000_000, max_resets=40)
    return ((cs << 4) + ip == a), (probe[0] if probe else None), m.cmos[0x30] | m.cmos[0x31] << 8


def sc_is13(board, defs):
    got = {lay: size_kb(board, defs, lay) for lay in ('alias', '2mb', '4mb')}
    ok = all(r for r, _, _ in got.values()) and got['alias'][1] == 2048 and got['2mb'][1] == 2048 and got['4mb'][1] == 4096
    return ok, '; '.join('%s: reached %s, probe %s KB, after the RAM test %d KB' % (lay, r, p, kb) for lay, (r, p, kb) in got.items())


for board in (BOARDS if 'IS13' in ITEMS else ()):
    ok, msg = sc_is13(board, ())
    check(f'IS13 [{board}] 2 MB answering again at 3 MB is sized 2048 KB, not 4096; plain 2 MB and 4 MB are 2048 and 4096 KB (bench IS-13)', ok, msg)
    ok, msg = sc_is13(board, ('-DM18_NO_IS13',))
    red(f'IS13 [{board}] -- fails with -DM18_NO_IS13 (M17: no alias check, the mirror counted)', not ok, msg)

# ---------------------------------------------------------------------------------------------------------------------------------------------------------- UX08
ESC, RAM = 0x01, 3072
BASE_KB = PRIV_KB - 4                                   # 0:1000 up to the private block
NBASE = -(-(PRIV_KB * 64 - 0x100) // 0x1000)            # 64 KB base windows (the last one short)
NWIN = NBASE + (RAM - 1024) // 64


class KbM(B1M):
    """B1M + an 8042 whose output buffer holds a byte only while one waits (64h bit 0), and a keyboard that holds its bytes while the interface is off
    (command byte bit 4, ADh/AEh) and sends the next one once the buffer is empty.  The keyboard ACKs every command (FFh: FAh AAh; F2h: FAh ABh 83h).
    inject = {window number: bytes the keyboard sends from the start of that window}."""
    inject = {}
    def __init__(s, img, syms, cmos, **k):
        s.q, s.held, s.off, s.expect, s.sysflag, s.port, s.last = [], [], False, None, False, 0x49, 0
        s.win, s.phase, s.reads, s.n08, s.irq1, s.n09 = 0, 'pre', [], 0, False, 0
        super().__init__(img, syms, cmos, **k)
    def _in(s, uc, port, size, ud):
        if port == 0x64:
            if not s.q and s.held and not s.off: s.q.append(s.held.pop(0))
            return (1 if s.q else 0) | (4 if s.sysflag else 0)
        if port == 0x60:
            if s.q: s.last = s.q.pop(0)
            s.reads.append((s.phase, s.last))
            return s.last
        return super()._in(uc, port, size, ud)
    def irq(s, uc):
        """IRQ 1 as the AT raises it: with the interface on, the keyboard sends its next byte once the buffer is empty; the interrupt is taken when the
        command byte enables it, the master does not mask it and IF = 1 (checked only where a hook calls this: the option ROM, the Setup window)"""
        if not s.q and s.held and not s.off: s.q.append(s.held.pop(0))
        if s.q and s.irq1 and not s.imr[0x21] & 2 and uc.reg_read(UC_X86_REG_EFLAGS) & 0x200:
            s.n09 += 1
            s._intr(uc, 9, None)
    def _out(s, uc, port, size, val, ud):
        val &= 255
        if port == 0x64:
            s.pw.append((port, val)); s.expect = None
            if val == 0xAA: s.q.append(0x55)
            elif val == 0xAB: s.q.append(0x00)
            elif val == 0x60: s.expect = 'cmd'
            elif val == 0xAD: s.off = True
            elif val == 0xAE: s.off = False
            elif val == 0xD0: s.q.append(s.port)
            elif val == 0xD1: s.expect = 'out'
            elif val == 0xFE: s.reset_req = True; uc.emu_stop()
            return
        if port == 0x60:
            s.pw.append((port, val))
            if s.expect == 'cmd': s.off = bool(val & 0x10); s.sysflag = bool(val & 4); s.irq1 = bool(val & 1)
            elif s.expect == 'out':
                s.port = val; s.a20 = bool(val & 2)
                if not val & 1: s.reset_req = True; uc.emu_stop()
            elif val == 0xFF: s.held += [0xFA, 0xAA]
            elif val == 0xF2: s.held += [0xFA, 0xAB, 0x83]
            else: s.held.append(0xFA)
            s.expect = None
            return
        super()._out(uc, port, size, val, ud)


_ucache = {}
# A phase-2 option ROM at C8000 that peeks for a hotkey (INT 16h AH=01h, 256 times, interrupts on) and leaves whatever it sees in the buffer
PEEKROM = bytearray(512)
PEEKROM[0:15] = bytes([0x55, 0xAA, 1, 0xFB, 0xB9, 0x00, 0x01, 0xB4, 0x01, 0xCD, 0x16, 0xE2, 0xFA, 0xFA, 0xCB])
PEEKROM[511] = (-sum(PEEKROM)) & 255


def bda_keys(m):
    h, t = int.from_bytes(m.mem(0x41A, 2), 'little'), int.from_bytes(m.mem(0x41C, 2), 'little')
    out = []
    while h != t and len(out) < 16:
        out.append('%04X' % int.from_bytes(m.mem(0x400 + h, 2), 'little'))
        h = h + 2 if h + 2 < 0x3E else 0x1E
    return out


def ux_run(board, defs, inject, thorough=False, setup=False, rom=False):
    k = (board, defs)
    if k not in _ucache: _ucache[k] = build(defs, board=board)
    img, syms = _ucache[k]
    KbM.inject = inject
    m = KbM(img, syms, cmos_b1(thorough), ram_kb=RAM)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')
    if not setup: m.uc.mem_write(0xF0000 + syms['post_setup_hook'], b'\xC3')
    m.add_card(0x3D4)
    m.snap = None
    m.setup, m.buf = False, None
    if setup:                                      # the Setup window runs (Del = Setup, D12); reaching setup_main ends the run
        a = 0xF0000 + syms['setup_main']
        m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: (setattr(m, 'setup', True), uc.emu_stop()), None, a, a)
        a = 0xF0000 + syms['post_setup_hook']
        m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: setattr(m, 'buf', bda_keys(m)) if m.buf is None else None, None, a, a)
        m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: m.irq(uc), None, a, 0xF0000 + syms['u_del'] - 1)
    if rom:
        m.extra.append((0xC8000, bytes(PEEKROM)))
        m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: m.irq(uc), None, 0xC8003, 0xC800E)
    if 'mt_esc' in syms:                         # UX-08: IRQ 1 delivered at the look (IF = 1 there and through the real-mode parts of the test)
        a = 0xF0000 + syms['mt_esc']
        m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: m.irq(uc), None, a, a)
    def at(sym, f):
        a = 0xF0000 + syms[sym]
        m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: f(), None, a, a)
    def win():
        m.win += 1
        m.held += list(m.inject.get(m.win, ()))
    at('mt_win', win)
    at('memtest_post', lambda: setattr(m, 'phase', 'memtest'))
    at('hd_init', lambda: setattr(m, 'phase', 'post'))
    at('int08', lambda: setattr(m, 'n08', m.n08 + 1))
    at('post_scratch_clear', lambda: setattr(m, 'snap', bytes(m.uc.mem_read(PRIV_PHYS, 0x400))))
    a = 0xF0000 + syms['int19']
    cs, ip = m.boot(a, max_insn=300_000_000, max_resets=40)
    m.reached = (cs << 4) + ip == a
    m.left = bda_keys(m)
    s = m.snap or bytes(0x400)
    m.stat, m.kb, m.safe = s[P['MT_STAT']], int.from_bytes(s[P['MT_KB']:P['MT_KB'] + 2], 'little'), s[P['MT_SAFE']]
    m.k13 = int.from_bytes(m.mem(0x413, 2), 'little')
    m.c30 = m.cmos[0x30] | m.cmos[0x31] << 8
    m.tags = [int.from_bytes(m.mem(0x1000 + 0x10000 * i, 2), 'little') for i in range(NBASE)]
    m.ext = m.mem(MB, (RAM - 1024) * 1024)
    m.scr = Screen.read(m)
    m.r88 = m.int(0x15, ax=0x8800)['ax'] if m.reached else None
    m.after = (list(m.q), list(m.held))
    return m


def ux_desc(m):
    return (f'reached={m.reached} windows={m.win} stat={m.stat} KB={m.kb} safe={m.safe} 40:13={m.k13} CMOS30/31={m.c30} 88h={m.r88} '
            f'tags={m.tags} ext non-zero bytes={sum(1 for b in m.ext if b)} INT08 runs={m.n08} 60h reads in the test={[hex(v) for p, v in m.reads if p == "memtest"][:8]}')


_full = {}
def full_run(board, thorough):
    if (board, thorough) not in _full: _full[(board, thorough)] = ux_run(board, (), {}, thorough)
    return _full[(board, thorough)]


def u_skip(board, defs, at_win, thorough, kb, stop):
    f = full_run(board, thorough)
    m = ux_run(board, defs, {at_win: [ESC, ESC | 0x80]}, thorough)
    line = 'Skipped at %d KB' % m.kb; shown = m.scr.report('Thorough test' if thorough else 'Quick memory test')      # wording D225 (AR-46 item 3); before: 'Memory test (Quick|Thorough): <n> KB, skipped'. 0.95: the label says which test
    ok = (m.reached and m.win == stop and m.kb == kb and m.stat == 3 and m.safe == 0 and (m.k13, m.c30, m.r88) == (f.k13, f.c30, f.r88)
          and f.reached and f.win == NWIN and not any(m.tags) and m.ext == f.ext and shown == line and m.left == [])
    return ok, ux_desc(m) + f' | full run: 40:13={f.k13} CMOS30/31={f.c30} 88h={f.r88} windows={f.win} | {line!r} in the report: {shown!r}', m


if 'UX08' in ITEMS:
    for board in BOARDS:
        bound = []
        for name, win, th, kb, stop in (('U1', 3, False, 3 * 64, 3), ('U2', NBASE + 3, False, BASE_KB + 1024, NBASE + 16), ('U3', 2, True, 2 * 64, 2)):
            ok, msg, m = u_skip(board, (), win, th, kb, stop)
            check(f'{name} [{board}] Esc at window {win} ({"Thorough" if th else "Quick"}): the test stops after window {stop}; POST reaches INT 19h with the full run\'s '
                  f'40:13, CMOS 30h/31h and INT 15h 88h, tags cleared, extended memory as the full run left it, verdict 3, "Memory test skipped at <n> KB", Esc not left in the ring (UX-08)', ok, msg)
            bound.append(m)
            ok, msg, _ = u_skip(board, ('-DM18_NO_UX08',), win, th, kb, stop)
            red(f'{name} [{board}] -- fails with -DM18_NO_UX08 (M17: the keyboard is off through the count, it runs to the end)', not ok, msg)
        for defs in ((), ('-DM18_NO_UX08',)):
            m = full_run(board, False) if not defs else ux_run(board, defs, {})
            ok = (m.reached and m.win == NWIN and m.stat == 1 and m.safe == 1 and m.kb == BASE_KB + RAM - 1024
                  and (m.scr.has('Memory test (Quick): %d KB OK' % m.kb, LOG) or m.scr.report('Quick memory test') == '%d KB OK' % m.kb) and m.scr.lacks('skip'))
            check(f'U4 [{board} {" ".join(defs) or "default"}] control, no key: all {NWIN} windows, verdict 1, "KB OK", no "skipped"', ok, ux_desc(m))
            m = ux_run(board, defs, {3: [0x1E, 0x9E], 20: [ESC | 0x80]})
            ok = m.reached and m.win == NWIN and m.stat == 1 and m.kb == BASE_KB + RAM - 1024 and m.scr.lacks('skipped')
            check(f'U5 [{board} {" ".join(defs) or "default"}] another key during the count (A make/break at window 3, Esc break 81h alone at window 20): '
                  f'not taken as Esc, the count runs to the end', ok, ux_desc(m))
            if defs: bound.append(ux_run(board, defs, {3: [ESC, ESC | 0x80]}))
        DEL, LET = [0x53, 0xD3], [0x1E, 0x9E]
        for defs in ((), ('-DM18_NO_UX08',)):
            tag = " ".join(defs) or "default"
            m = ux_run(board, defs, {3: DEL}, setup=True, rom=True)
            check(f'U7 [{board} {tag}] GUARD: Del pressed during the count, a phase-2 ROM peeking for a hotkey: the Setup window opens (D12), as in M17', m.setup,
                  f'Setup opened={m.setup} ring at the Setup window={m.buf} INT 09h runs={m.n09} windows={m.win}')
            m = ux_run(board, defs, {3: LET}, setup=True, rom=True)
            check(f'U8 [{board} {tag}] GUARD: \'A\' pressed during the count, the same ROM: the Setup window finds 1E61h waiting in the BDA ring, as in M17',
                  m.buf == ['1E61'] and not m.setup and m.win == NWIN, f'ring at the Setup window={m.buf} Setup opened={m.setup} windows={m.win}')
            md = ux_run(board, defs, {3: DEL}, setup=True)
            ml = ux_run(board, defs, {3: LET}, setup=True)
            want = (False, []) if defs else (True, ['1E61'])
            check(f'U9 [{board} {tag}] no phase-2 ROM: Del opens Setup {want[0]}, ring at the Setup window after \'A\' {want[1]} '
                  f'({"M17: the key is drained before kbr_post" if defs else "UX-08: INT 09h took it during the count"}; the stated difference)',
                  (md.setup, ml.buf) == want, f'Del: Setup opened={md.setup} ring={md.buf}; A: ring at the Setup window={ml.buf} windows={ml.win}')
        ok = all(m.reached and m.n08 == 0 for m in bound)
        check(f'U6 [{board}] the bound: IRQ 0 never raised (INT 08h runs 0 times) in the Esc runs of both builds, and POST reaches INT 19h', ok,
              '; '.join(f'reached={m.reached} INT08={m.n08}' for m in bound))

print(dict(tally))
sys.exit(1 if tally['FAIL'] or tally['RED-MISSED'] else 0)
