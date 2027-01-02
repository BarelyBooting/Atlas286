# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Tony Atkins
"""0.96 built-in video (switch M20_NO_VIDEO = the code of before): text scroll, clear, teletype and write string (src/core/int10c1.asm).

SAME rows: every call of a group is run on the new build and on the -DM20_NO_VIDEO build from the same screen and BDA. Compared after each call: A0000h-BFFFFh, the
BDA (400h-4FFh), every register and the flags returned, both 6845s (32 registers and the index) and, in order, every access to video memory, every OUT and every
IN of a status port. For AH=13h the writes to 3D4h/3D5h/3B4h/3B5h are left out of the order (the new code moves the cursor once, after the last character); the 6845
end state is still compared. The order with 3D8h and the retrace reads included is what says that the CGA snow handling is the old one.
CEIL rows: instructions per call (a REP counts once) stay at or under the figure measured for 0.96; the old build must be over it (that is their RED).  The
console redirection check of the teletype (5 instructions a character, gone without -DATLAS_MONITOR) is taken off the count, so one ceiling serves both.
IFOFF rows: the longest stretch with interrupts off is no longer than on the old build.
RED rows: a deliberately broken build (-DBUG_M20V_*, or -DNO_C1_SNOW) that the named group must catch.

Modelled hardware (Unicorn): the 6845 is a register file, the status bit toggles on every read. Nothing here ran on a card. Evidence label U.
Usage: python tests/test_m20_video.py          exit 1 on a FAIL or a RED not caught, 2 on a could-not-run.
       python tests/test_m20_video.py --table  also prints, per call, instructions and an ESTIMATE of 80286 clocks, old and new (needs capstone)."""
import sys, random, hashlib
from concurrent.futures import ProcessPoolExecutor
sys.path[:0] = [__file__.replace('\\', '/').rsplit('/', 1)[0]]
from harness import (build, cmos_default, fix_sums, Machine, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_X86_REG_AX, UC_X86_REG_BX, UC_X86_REG_CX,
                     UC_X86_REG_DX, UC_X86_REG_SI, UC_X86_REG_DI, UC_X86_REG_BP, UC_X86_REG_ES, UC_X86_REG_DS, UC_X86_REG_SS, UC_X86_REG_SP, UC_X86_REG_CS, UC_X86_REG_EFLAGS)

OLD = ('-DM20_NO_VIDEO',)
REGS = (UC_X86_REG_AX, UC_X86_REG_BX, UC_X86_REG_CX, UC_X86_REG_DX, UC_X86_REG_SI, UC_X86_REG_DI, UC_X86_REG_BP, UC_X86_REG_ES, UC_X86_REG_DS, UC_X86_REG_SS,
        UC_X86_REG_SP, UC_X86_REG_EFLAGS)
STRING = 0x20000                        # AH=13h: ES:BP = 2000:0000
IMG = {}                                # (board, defs) -> (image, symbols), built once by the parent: two builds of one tree collide in build/


def take(images):
    IMG.update(images)


class VM(Machine):
    """harness machine: the status ports 3DAh/3BAh toggle bit 0 on every read; .ev is the ordered log of port writes, status reads and video memory accesses"""
    def __init__(s, *a, **k):
        s.rt, s.ev = 0, []
        super().__init__(*a, **k)

    def _in(s, uc, port, size, ud):
        if port in (0x3DA, 0x3BA):
            s.rt ^= 1
            s.ev.append(('i', port))
            return s.rt
        return super()._in(uc, port, size, ud)

    def _out(s, uc, port, size, val, ud):
        s.ev.append(('o', port, size, val & (0xFFFF if size == 2 else 0xFF)))
        return super()._out(uc, port, size, val, ud)


def boot(board, defs, mono=False, log=True):
    img, syms = IMG[(board, defs)]
    c = cmos_default()
    if mono:
        c[0x14] = 0x30
        fix_sums(c)
    m = VM(img, syms, c, ram_kb=640)
    m.add_card(0x3B4 if mono else 0x3D4)
    m.boot(0xF0000 + syms['post_setup_hook'], max_insn=40_000_000)
    if log:
        m.uc.hook_add(UC_HOOK_MEM_WRITE, lambda u, t, a, n, v, d: m.ev.append(('w', a, n, v & (0xFF if n == 1 else 0xFFFF))), None, 0xA0000, 0xBFFFF)
        m.uc.hook_add(UC_HOOK_MEM_READ, lambda u, t, a, n, v, d: m.ev.append(('r', a, n)), None, 0xA0000, 0xBFFFF)
    return m


def int10(m, ax, bx=0, cx=0, dx=0, si=0, di=0, bp=0, es=0x2000, df=0):
    uc = m.uc
    fl = 0x0202 | (0x400 if df else 0)
    for r, v in zip(REGS[:-1], (ax, bx, cx, dx, si, di, bp, es, 0x40, 0x30, 0x100 - 6)):
        uc.reg_write(r, v)
    uc.reg_write(UC_X86_REG_EFLAGS, fl)
    uc.mem_write(0x300 + 0x100 - 6, m.stub.to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little') + fl.to_bytes(2, 'little'))
    off, seg = int.from_bytes(uc.mem_read(0x40, 2), 'little'), int.from_bytes(uc.mem_read(0x42, 2), 'little')
    uc.reg_write(UC_X86_REG_CS, seg)
    uc.emu_start((seg << 4) + off, 0xF0000 + m.stub, 0, 8_000_000)
    if uc.reg_read(UC_X86_REG_CS) != 0xF000 or uc.reg_read(UC_X86_REG_SP) != 0x100:
        raise RuntimeError('INT 10h AX=%04X did not return (CS %04X SP %04X) %s' % (ax, uc.reg_read(UC_X86_REG_CS), uc.reg_read(UC_X86_REG_SP), m.trip or ''))


def state(m, ax):
    ev = m.ev
    if ax >> 8 == 0x13:
        ev = [e for e in ev if not (e[0] == 'o' and e[1] in (0x3B4, 0x3B5, 0x3D4, 0x3D5))]
    crtc = tuple((b, tuple(m.crtc[b]), m.cidx6845[b]) for b in sorted(m.crtc))
    return dict(mem=hashlib.sha1(bytes(m.uc.mem_read(0xA0000, 0x20000))).digest(), bda=bytes(m.uc.mem_read(0x400, 0x100)),
                regs=tuple(m.uc.reg_read(r) for r in REGS), crtc=crtc, order=hashlib.sha1(repr(ev).encode()).digest())


# ---- the cases: a case is (what the BDA cursors and page are set to, the registers); everything comes from the group's seed -----------------------------------------
COLS = (40, 40, 80, 80, 40, 40, 80, 80)


def case(ax, bx=0, cx=0, dx=0, cur=None, page=None, bp=0, df=0, si=0x1234, di=0x5678, text=None):
    return dict(ax=ax, bx=bx, cx=cx, dx=dx, cur=cur, page=page, bp=bp, df=df, si=si, di=di, text=text)


def windows(cols):
    return [(0, 0, 24, cols - 1), (0, 0, 0, cols - 1), (24, 0, 24, cols - 1), (0, 0, 24, 0), (0, cols - 1, 24, cols - 1), (0, 0, 24, cols // 2 - 1), (5, 3, 14, cols - 4),
            (3, 0, 20, cols - 2), (7, 7, 7, 7), (0, 0, 255, 255), (10, 1, 30, cols - 1), (9, 0, 8, cols - 1), (2, 9, 20, 3), (0, 1, 24, cols - 1)]


def g_scroll(rng, mode):
    cols = COLS[mode]
    for r1, c1, r2, c2 in windows(cols):
        h = min(r2, 24) - r1 + 1
        for ah in (6, 7):
            for n in sorted({0, 1, 2, max(h - 1, 0) & 255, h & 255, (h + 1) & 255, 255}):
                yield case(ah << 8 | n, bx=rng.randrange(256) << 8, cx=r1 << 8 | c1, dx=r2 << 8 | c2, df=rng.randrange(2))
    for _ in range(120):
        r1, c1 = rng.randrange(26), rng.randrange(cols + 2)
        yield case(rng.choice((6, 7)) << 8 | rng.choice((1, 1, 2, 3, rng.randrange(256))), bx=rng.randrange(65536), cx=r1 << 8 | c1,
                   dx=min(r1 + rng.randrange(25), 255) << 8 | min(c1 + rng.randrange(cols), 255), df=rng.randrange(2))


def cursor(rng, cols):
    return rng.choice((0, 1, 12, 23, 24, 24, rng.randrange(25))), rng.choice((0, 1, cols - 2, cols - 1, rng.randrange(cols)))


def g_tty(rng, mode):
    cols = COLS[mode]
    for ch in (0x41, 0x00, 0xFF, 0x80, 0x08, 0x0A, 0x0D, 0x20):
        for pos in ((0, 0), (0, cols - 1), (12, 5), (24, 0), (24, cols - 1), (23, cols - 1), (30, 5), (5, cols + 10)):
            yield case(0x0E00 | ch, bx=rng.choice((0x0007, 0x0083, 0x00FF)), cur=pos, df=rng.randrange(2))
    yield case(0x0E07, bx=7, cur=(3, 3))
    for _ in range(250):
        yield case(0x0E00 | rng.choice((8, 10, 13, rng.randrange(8, 256), rng.randrange(32, 128))), bx=rng.randrange(65536), cur=cursor(rng, cols), df=rng.randrange(2))


def g_write(rng, mode):
    cols = COLS[mode]
    for al in range(4):
        for n in (0, 1, 2, cols - 1, cols, cols + 3, 3 * cols):
            for pos in ((0, 0), (11, cols - 3), (24, cols - 1), (24, 0)):
                t = bytes(rng.choice((10, 13, 8, rng.randrange(32, 128), rng.randrange(32, 128), rng.randrange(128, 256))) for _ in range(2 * n + 1))
                yield case(0x1300 | al, bx=rng.randrange(256), cx=n, dx=pos[0] << 8 | pos[1], cur=cursor(rng, cols), df=rng.randrange(2), text=t)
    yield case(0x1301, bx=7, cx=3, dx=0x0202, cur=(1, 1), text=b'a\x07b')
    yield case(0x1300, bx=7, cx=0, dx=0x1810, cur=(4, 4), text=b'')
    yield case(0x1304, bx=7, cx=5, dx=0x0101, cur=(4, 4), text=b'xxxxx')
    yield case(0x1301, bx=7, cx=8, dx=0x1E50, cur=(4, 4), text=b'offscren')
    for pg in (1, 2, 9):                                # a page that is not shown: no cursor write at all
        for al in (0, 1):
            yield case(0x1300 | al, bx=pg << 8 | 0x1E, cx=7, dx=0x0305, cur=(6, 6), text=b'page it')


def g_pages(rng, mode):
    cols = COLS[mode]
    npg = 1 if mode == 7 else 8 if mode < 2 else 4
    for pg in list(range(npg)) + [npg, 7, 8, 200]:
        yield case(0x0500 | pg, df=rng.randrange(2))
        for _ in range(6):
            p = rng.choice((pg, pg, rng.randrange(8), rng.randrange(256))) & 255
            pos = cursor(rng, cols)
            yield case(0x0200, bx=p << 8, dx=pos[0] << 8 | pos[1])
            yield case(0x0941, bx=p << 8 | 0x1E, cx=rng.choice((1, 5, 100, 65535)))
            yield case(0x0A42, bx=p << 8, cx=rng.choice((1, 5, 100, 65535)))
            yield case(0x0800, bx=p << 8)
            yield case(0x0E43, bx=7, cur=(24, cols - 1))
            yield case(0x0E0A, bx=7, cur=(24, 0))
            yield case(0x1303, bx=p << 8, cx=4, dx=0x1800 | cols - 2, text=b'a\x1eb\x2fc\x3fd\x4f')
            yield case(0x0601, bx=0x0700, cx=0x0101, dx=0x1010)


def g_random(rng, mode):
    cols = COLS[mode]
    ahs = (0, 1, 2, 2, 3, 4, 5, 6, 6, 7, 8, 9, 9, 10, 11, 12, 13, 14, 14, 14, 14, 15, 0x10, 0x13, 0x13, 0x1A, 0x55)
    for _ in range(500):
        ah = rng.choice(ahs)
        al, bx, cx, dx, t = rng.randrange(256), rng.randrange(65536), rng.randrange(65536), rng.randrange(65536), None
        if ah == 0:
            al = rng.choice((mode, mode, mode, mode | 0x80, 8, 0x13))
        elif ah in (2, 0x13):
            dx = rng.randrange(27) << 8 | rng.randrange(cols + 3)
        if ah in (6, 7):
            r, c = rng.randrange(25), rng.randrange(cols)
            al, cx, dx = rng.choice((0, 1, 3, al)), r << 8 | c, min(r + rng.randrange(25), 24) << 8 | min(c + rng.randrange(cols), cols - 1)
        elif ah in (9, 10):
            cx = rng.choice((0, 1, 2, 80, rng.randrange(300)))
        elif ah in (12, 13):
            cx, dx = rng.randrange(700), rng.randrange(210)
        elif ah == 14:
            al = rng.choice((8, 10, 13, rng.randrange(8, 256), rng.randrange(32, 128), rng.randrange(32, 128)))
        elif ah == 5:
            al = rng.randrange(10)
        elif ah == 0x13:
            al, cx = rng.randrange(5), rng.choice((0, 1, 10, rng.randrange(120)))
            t = bytes(rng.choice((10, 13, 8, rng.randrange(8, 256), rng.randrange(32, 128))) for _ in range(2 * cx + 1)).replace(b'\x07', b' ')
        yield case(ah << 8 | al, bx=bx, cx=cx, dx=dx, df=rng.randrange(2), bp=0, text=t, si=rng.randrange(65536), di=rng.randrange(65536),
                   cur=cursor(rng, cols) if rng.randrange(3) == 0 else None)


GROUPS = dict(scroll=g_scroll, tty=g_tty, write=g_write, pages=g_pages, random=g_random)


def run_group(board, defs, group, mode):
    """-> [(label, state)] for every case of the group, one machine, state carried from case to case"""
    rng = random.Random('%s/%d' % (group, mode))
    mono = mode == 7
    m = boot(board, defs, mono)
    int10(m, mode)
    out = []
    base = 0xB0000 if mono else 0xB8000
    for i, c in enumerate(GROUPS[group](rng, mode)):
        noise = random.Random(i * 8 + mode).randbytes(0x1000 if mono else 0x4000)
        m.uc.mem_write(base, noise)
        if c['cur'] is not None:
            m.uc.mem_write(0x450, bytes((c['cur'][1], c['cur'][0])) * 8)
        if c['text'] is not None:
            m.uc.mem_write(STRING, c['text'] + bytes(4))
        for b in m.crtc:                                    # a cursor the call does not write stays visibly stale
            m.crtc[b][0x0E], m.crtc[b][0x0F], m.cidx6845[b] = 0x5A, 0xA5, 3
        m.ev.clear()
        int10(m, c['ax'], c['bx'], c['cx'], c['dx'], c['si'], c['di'], c['bp'], 0x2000, c['df'])
        out.append(('#%d AX=%04X BX=%04X CX=%04X DX=%04X DF=%d' % (i, c['ax'], c['bx'], c['cx'], c['dx'], c['df']), state(m, c['ax'])))
    return out


# ---- instruction counts ------------------------------------------------------------------------------------------------------------------------------------------
# name, registers, cursor before (None: leave it), ceiling (None: not an improved call)
CALLS = [
    ('02h set cursor', dict(ax=0x0200, dx=0x0A14), None, 129),
    ('03h get cursor', dict(ax=0x0300), None, None),
    ('06h scroll 1 line, full', dict(ax=0x0601, bx=0x0700, dx=0x184F), None, 370),
    ('07h scroll 1 line down, full', dict(ax=0x0701, bx=0x0700, dx=0x184F), None, 378),
    ('06h clear, full window', dict(ax=0x0600, bx=0x0700, dx=0x184F), None, 309),
    ('06h scroll 1, window 10x40', dict(ax=0x0601, bx=0x0700, cx=0x0514, dx=0x0E3B), None, 280),
    ('06h clear, window 10x40', dict(ax=0x0600, bx=0x0700, cx=0x0514, dx=0x0E3B), None, 234),
    ('08h read', dict(ax=0x0800), (10, 20), None),
    ('09h write 1', dict(ax=0x0941, bx=7, cx=1), (10, 20), None),
    ('09h write 80', dict(ax=0x0941, bx=7, cx=80), (10, 0), None),
    ('0Ah write 80', dict(ax=0x0A41, cx=80), (10, 0), None),
    ('0Eh plain char', dict(ax=0x0E41, bx=7), (10, 20), 235),
    ('0Eh CR', dict(ax=0x0E0D, bx=7), (10, 20), 159),
    ('0Eh LF', dict(ax=0x0E0A, bx=7), (10, 20), 157),
    ('0Eh LF with scroll', dict(ax=0x0E0A, bx=7), (24, 20), 531),
    ('0Eh char, wrap + scroll', dict(ax=0x0E41, bx=7), (24, 79), 615),
    ('13h 40 chars, cursor moves', dict(ax=0x1301, bx=7, cx=40, dx=0x0A00), None, 5280),
    ('00h mode 3', dict(ax=0x0003), None, None),
]

# 80286 clocks, real mode, no wait states, the prefetch queue full (Intel 80286 Programmer's Reference Manual figures, by instruction class); a taken jump, call or
# return adds 2 for the next instruction. An ESTIMATE: no bus waits, no refresh, and video memory and ports on an 8-bit card are slower than this.


def clocks(mn, ops, taken, cx):
    parts = [p.strip() for p in ops.split(',')] if ops else []
    mem, dmem = '[' in ops, bool(parts) and '[' in parts[0]
    imm = len(parts) == 2 and parts[1][:1].isdigit()
    sreg = ('cs', 'ds', 'es', 'ss')
    if mn.startswith('rep'):
        return 5 + {'stosw': 3, 'stosb': 3, 'movsw': 4, 'movsb': 4, 'cmpsw': 9}[mn.split()[-1]] * cx
    if mn == 'mov':
        if parts[0] in sreg:
            return 5 if mem else 2
        if parts[1] in sreg:
            return 3 if mem else 2
        return 3 if dmem else 5 if mem else 2
    if mn == 'push':
        return 5 if mem else 3
    fixed = dict(pop=5, pushaw=17, popaw=19, pushf=3, popf=5, sti=2, cli=3, cld=2, stc=2, clc=2, cmc=2, nop=3, stosb=3, stosw=3, movsb=5, movsw=5, lodsb=5,
                 lodsw=5, lea=3, lds=7, les=7, cbw=2, out=3, iret=19)
    fixed['in'] = 5
    if mn in fixed:
        return fixed[mn]
    if mn in ('add', 'sub', 'and', 'or', 'xor', 'adc', 'sbb'):
        return 7 if mem else 3 if imm else 2
    if mn == 'cmp':
        return (6 if imm else 7) if dmem else 6 if mem else 3 if imm else 2
    if mn == 'test':
        return 6 if mem else 3 if imm else 2
    if mn in ('inc', 'dec', 'neg', 'not'):
        return 7 if mem else 2
    if mn in ('shl', 'shr', 'sar', 'rol', 'ror', 'rcl', 'rcr'):
        n = parts[1] if len(parts) > 1 else '1'
        return (7 if mem else 2) if n == '1' else (8 if mem else 5) + (4 if n == 'cl' else int(n, 0))
    if mn in ('mul', 'imul'):
        byte = 'byte' in ops or ops in ('al', 'bl', 'cl', 'dl', 'ah', 'bh', 'ch', 'dh')
        return (16 if mem else 13) if byte else (24 if mem else 21)
    if mn == 'xchg':
        return 5 if mem else 3
    if mn in ('jmp', 'call'):
        return (13 if mem else 9)
    if mn == 'ljmp':
        return 13
    if mn == 'ret':
        return 13
    if mn == 'retf':
        return 17
    if mn.startswith('loop') or mn == 'jcxz':
        return 10 if taken else 4
    if mn[0] == 'j':
        return 9 if taken else 3
    raise KeyError(mn + ' ' + ops)


def run_count(board, defs, with_clocks=False):
    """-> {name: (instructions, longest stretch with IF off, estimated clocks or 0)}"""
    md = None
    if with_clocks:
        from capstone import Cs, CS_ARCH_X86, CS_MODE_16
        md = Cs(CS_ARCH_X86, CS_MODE_16)
    m = boot(board, defs, log=False)
    st = {}
    red = m.syms.get('con_red')
    red = None if red is None else 0xF0000 + red

    def code(uc, a, size, ud):
        if a == 0xF0000 + m.stub:
            return
        off = not uc.reg_read(UC_X86_REG_EFLAGS) & 0x200
        st['run'] = st['run'] + 1 if off else 0
        st['off'] = max(st['off'], st['run'])
        rep = bytes(uc.mem_read(a, 1))[0] in (0xF2, 0xF3)
        if rep and st['last'] == a:
            return
        st['last'] = a
        st['n'] += 1
        st['red'] += a == red
        if md:
            st['trace'].append((a, size, bytes(uc.mem_read(a, min(size, 15) or 1)), uc.reg_read(UC_X86_REG_CX)))
    m.uc.hook_add(UC_HOOK_CODE, code, None, 0xF0000, 0xFFFFF)
    m.uc.mem_write(STRING, b'ABCDEFGHIJ' * 30)
    out = {}
    for name, regs, cur, ceil in CALLS:
        m.uc.mem_write(0xB8000, random.Random(1).randbytes(0x4000))
        if cur:
            m.uc.mem_write(0x450, bytes((cur[1], cur[0])))
        st.update(n=0, red=0, run=0, off=0, last=None, trace=[])
        int10(m, **regs)                                    # entered with IF on, as INT leaves the pushed flags; the handler's own CLIs are what counts
        clk = 0
        if md:
            clk = 25                                        # the INT instruction
            tr = st['trace']
            for i, (a, size, raw, cx) in enumerate(tr):
                ins = next(md.disasm(raw, a))
                clk += clocks(ins.mnemonic, ins.op_str, i + 1 < len(tr) and tr[i + 1][0] != a + ins.size, cx)
        out[name] = (st['n'] - 5 * st['red'], st['off'], clk)          # CALL, TEST, JZ, RET, JE of CON_RED_Q
    return out


# ---- the table of rows -------------------------------------------------------------------------------------------------------------------------------------------
SAME = [('86box-neat', g, mode, ()) for g, mode in (
    [('scroll', m) for m in (0, 1, 2, 3, 4, 5, 6, 7)] + [('tty', m) for m in (1, 3, 4, 6, 7)] + [('write', m) for m in (1, 3, 5, 7)]
    + [('pages', m) for m in (0, 3, 7)] + [('random', m) for m in (0, 2, 3, 4, 6, 7)])]
SAME += [('pb686', 'scroll', 3, ()), ('pb686', 'tty', 3, ()), ('pb686', 'write', 3, ())]
SAME += [('86box-neat', 'tty', 4, ('-DM19_NO_VID1',)), ('86box-neat', 'write', 3, ('-DM19_NO_VID1',))]
REDS = [('-DBUG_M20V_PAGE', 'pages', 3), ('-DBUG_M20V_PAGE', 'pages', 0), ('-DBUG_M20V_DOWN', 'scroll', 3), ('-DBUG_M20V_GAP', 'scroll', 3),
        ('-DBUG_M20V_CUR0', 'write', 3), ('-DBUG_M20V_NOCUR', 'write', 3), ('-DBUG_M20V_TTYXOR', 'tty', 4), ('-DNO_C1_SNOW', 'scroll', 3)]
CLI_RED = '-DBUG_M20V_CLI'
COUNT_BOARDS = ('86box-neat', 'pb686')


def job(j):
    try:
        if j[0] == 'count':
            return j, run_count(j[1], j[2], j[3]), None
        return j, run_group(j[1], j[2], j[3], j[4]), None
    except Exception as e:                              # a harness fault is not a verdict about the BIOS
        return j, None, repr(e)[:300]


def compare(a, b):
    """-> (number of differing cases, first one)"""
    bad = [(la, [k for k in x if x[k] != y[k]]) for (la, x), (lb, y) in zip(a, b) if x != y]
    if len(a) != len(b):
        bad.append(('case count %d/%d' % (len(a), len(b)), []))
    return len(bad), '%s differs in %s' % bad[0] if bad else ''


def main():
    table = '--table' in sys.argv
    need = {(b, d) for b, g, mode, d in SAME} | {(b, d + OLD) for b, g, mode, d in SAME} | {('86box-neat', (f,)) for f, g, mode in REDS} | {('86box-neat', (CLI_RED,))}
    need |= {(b, d) for b in COUNT_BOARDS for d in ((), OLD)}
    for b, d in sorted(need):
        IMG[(b, d)] = build(d, board=b)
    jobs = [('group', b, d, g, mode) for b, g, mode, d in SAME]
    jobs += [('group', b, d + OLD, g, mode) for b, g, mode, d in SAME]
    jobs += [('group', '86box-neat', (f,), g, mode) for f, g, mode in REDS]
    jobs += [('count', b, d, table) for b in COUNT_BOARDS for d in ((), OLD)] + [('count', '86box-neat', (CLI_RED,), False)]
    with ProcessPoolExecutor(4, initializer=take, initargs=(IMG,)) as ex:
        res = {j: (r, e) for j, r, e in ex.map(job, jobs)}
    n = dict(rows=0, bad=0, cnr=0)

    def line(word, *a):
        n['rows'] += 1
        n['bad'] += word.startswith('FAIL')
        n['cnr'] += word == 'COULD-NOT-RUN'
        print(word, *a, flush=True)

    def got(j):
        r, e = res[j]
        if e:
            line('COULD-NOT-RUN', j, '|', e)
        return r

    for b, g, mode, d in SAME:
        x, y = got(('group', b, d, g, mode)), got(('group', b, d + OLD, g, mode))
        if x is None or y is None:
            continue
        k, first = compare(x, y)
        line('PASS' if not k and x else 'FAIL', 'SAME [%s] %s mode %d %s| %d calls, %d differ %s' % (b, g, mode, ' '.join(d) + ' ' if d else '', len(x), k, first))
    for f, g, mode in REDS:
        x, y = got(('group', '86box-neat', (f,), g, mode)), got(('group', '86box-neat', OLD, g, mode))
        if x is None or y is None:
            continue
        k, first = compare(x, y)
        line('PASS RED' if k else 'FAIL RED not caught', '%s by %s mode %d | %d of %d calls differ %s' % (f, g, mode, k, len(x), first))
    for b in COUNT_BOARDS:
        new, old = got(('count', b, (), table)), got(('count', b, OLD, table))
        if new is None or old is None:
            continue
        for name, regs, cur, ceil in CALLS:
            if ceil is not None:
                line('PASS' if new[name][0] <= ceil else 'FAIL', 'CEIL [%s] %s | %d instructions, ceiling %d' % (b, name, new[name][0], ceil))
                line('PASS RED' if old[name][0] > ceil else 'FAIL RED not caught', 'CEIL [%s] %s -DM20_NO_VIDEO | %d instructions' % (b, name, old[name][0]))
        worse = ['%s %d>%d' % (k, new[k][1], old[k][1]) for k in new if new[k][1] > old[k][1]]
        line('PASS' if not worse else 'FAIL', 'IFOFF [%s] longest stretch with interrupts off, new against old | %s' % (b, worse or 'no call longer; most %d' % max(v[1] for v in new.values())))
        if table:
            print('\n[%s] per call: instructions and ESTIMATED 80286 clocks (no wait states), old -> new' % b)
            for name, *_ in CALLS:
                print('  %-30s %6d -> %-6d instructions   %7d -> %-7d clocks' % (name, old[name][0], new[name][0], old[name][2], new[name][2]))
    cli, old = got(('count', '86box-neat', (CLI_RED,), False)), got(('count', '86box-neat', OLD, table))
    if cli is not None and old is not None:
        worse = [k for k in cli if cli[k][1] > old[k][1]]
        line('PASS RED' if worse else 'FAIL RED not caught', '-DBUG_M20V_CLI by IFOFF | %s' % worse[:4])
    print('SUMMARY rows=%d failing=%d could_not_run=%d' % (n['rows'], n['bad'], n['cnr']))
    sys.exit(1 if n['bad'] else 2 if n['cnr'] else 0)


if __name__ == '__main__':
    main()
