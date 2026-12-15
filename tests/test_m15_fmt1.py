# SPDX-License-Identifier: MIT
"""M15 FMT1: AH=05h FORMAT honours the active INT 1Eh table (switch M15_NO_FMT1; D97, M15 reopened; contract docs/M15-GROUP-CONTRACTS-2026-10-13.md section 26).
Unicorn (U) + the FDC model of tests/test_m15_fdstate.py (FX, itself the strict RF model of tests/test_floppy_m9f.py), executed up to its rows, so there is ONE model.
The INT 1Eh table is the public PC/AT diskette parameter table: byte 3 = N, byte 5 = read/write gap, byte 7 = format gap, byte 8 = fill.  Nothing here ran on iron.

Usage: python tests/test_m15_fmt1.py [pb686|86box-neat|both] [FM-R1 ... FM-R5]     (default: both boards, every row)
  FM-R1 a caller table with N = 3: the FDC receives N = 3 in FORMAT TRACK and the DMA count is AL x 4; N = 7 passes through (recorded decision)  RED -DM15_NO_FMT1
  FM-R2 a caller table with a non-standard format gap and fill byte: both reach the FDC; a gap of 0 passes through (recorded decision)         RED -DM15_NO_FMT1, BUG_M15_FMT1_GAP5
  FM-R3 regression: the whole port trace of the FORMAT call (FDC command bytes, DMA set-up, DOR) equals the -DM15_NO_FMT1 build's exactly, for every
        medium of the build's fd_cand/fd_media, with 0:78 = the AH=18h ES:DI (rom18) or a RAM copy of it (ram18, as DOS FORMAT does)   RED BUG_M15_FMT1_GAP5
        and with 0:78 left at the POST default (default; the ROM-table rule)    RED BUG_M15_FMT1_ROMTBL, where the default is not the medium's table
  FM-R4 SH3-FD-1 rules with a table N = 3: an ID list (AL x 4 bytes) crossing 64 KiB is refused (09h) before ANY FDC command or DMA write
        (RED BUG_M15_FMT1_PRE, -DM15_NO_FMT1); the list ending exactly on 64 KiB is accepted with DMA count AL x 4 - 1 and the table N (RED -DM15_NO_FMT1).
        The contract's knob "preflight with N = 2" is not a RED: FORMAT TRACK moves 4 bytes per sector for every N, so no size the preflight checks depends on N.
  FM-R5 0:78 repointed between two calls, then the table changed in place: each call uses the table current at its own time                   RED -DM15_NO_FMT1
Every RED row runs on the FULL build (must PASS) and on each RED build (must be CAUGHT: the same assertion FAILs).  A RED build that cannot be built is
COULD-NOT-RUN, never PASS.  Exit 1 on any FAIL, NOT CAUGHT or COULD-NOT-RUN."""
import sys, os, collections
sys.path.insert(0, 'tests')
_argv_fm = list(sys.argv); sys.argv = [sys.argv[0]]
_src = open('tests/test_m15_fdstate.py', encoding='utf-8').read().split('# ---------------------------------------------------------------------------------------------------- the rows')[0]
exec(compile(_src, 'test_m15_fdstate.py[model]', 'exec'))
sys.argv = _argv_fm               # the exec'd head keeps its own _argv: this file's name differs so it is not overwritten
from unicorn.x86_const import UC_X86_REG_ES, UC_X86_REG_DI

args = sys.argv[1:]
boards = [a for a in args if a in BOARDS] or list(BOARDS)
rows = [a for a in args if a.startswith('FM-R')] or ['FM-R%d' % i for i in range(1, 6)]
tally = collections.Counter()
DMA_PORTS = (0x0A, 0x0B, 0x0C, 0x04, 0x05, 0x81)
TBL = 0x0800                    # caller tables live at 0000:0800 (free RAM below the 0000:0600 ID lists' use and the 7C00h buffer)
B64 = 0x30000                   # a 64 KiB page line

def setvec(m, seg, off): m.uc.mem_write(0x78, off.to_bytes(2, 'little') + seg.to_bytes(2, 'little'))
def ah18(m, cyl, spt, drv=0):
    """AH=18h as DOS FORMAT calls it -> (AH, CF, ES, DI): the table of the medium"""
    r = m.int(0x13, ax=0x1800, cx=((cyl - 1) & 0xFF) << 8 | spt, dx=drv, max_insn=60_000_000)
    return r['ax'] >> 8, r['fl'] & 1, m.uc.reg_read(UC_X86_REG_ES), m.uc.reg_read(UC_X86_REG_DI)
def table_of(m, es, di): return bytearray(m.mem((es << 4) + di, 11))
def install(m, t, at=TBL):
    m.uc.mem_write(at, bytes(t)); setvec(m, 0, at)
def idlist(c, h, n, N, lin, m):
    m.uc.mem_write(lin, b''.join(bytes([c, h, r, N]) for r in range(1, n + 1)))
def fmt(m, n, c, h, es, bx):
    """one AH=05h; -> (AH, CF, port trace of the call, last FORMAT log entry or None)"""
    k = len(m.log); m.trace.clear(); m.tracing = True
    r = m.int(0x13, ax=0x0500 | n, cx=c << 8 | 1, dx=h << 8, bx=bx, es=es, max_insn=60_000_000)
    m.tracing = False
    f = [x for x in m.log[k:] if x[0] == 'format']
    return r['ax'] >> 8, r['fl'] & 1, list(m.trace), (f[-1] if f else None)
def dma_count(tr):
    """the 8237 count the call programmed (two writes to port 05h after a flip-flop clear), or None"""
    v = [val for p, val in tr if p == 0x05]
    return (v[-2] | v[-1] << 8) if len(v) >= 2 else None
def block4d(tr):
    """the FORMAT TRACK block as sent to 3F5h: the FIRST 4Dh of the call and the 5 bytes after it (no byte before it can be 4Dh: SPECIFY, SEEK to a cylinder below 77, SENSE)"""
    d = [v for p, v in tr if p == 0x3F5]
    i = next((j for j, v in enumerate(d) if v == 0x4D), None)
    return d[i:i + 6] if i is not None else None
def ready(board, defs, dt=4):
    """a machine with drive A of type dt, media set for its first medium through AH=18h, one clean FORMAT done (FDC initialised); -> (m, table bytes) or None"""
    m = mk(board, defs, dt=dt)
    if m is None: return None
    a, cf, es, di = ah18(m, 80, 18)
    if cf: return False, f'REFUSAL: AH=18h for 1.44 MB answered {a:02X}'
    t = table_of(m, es, di); setvec(m, es, di)
    idlist(0, 0, 18, 2, 0x600, m)
    a, cf, tr, f = fmt(m, 18, 0, 0, 0, 0x600)
    if cf: return False, f'REFUSAL: the clean FORMAT of C0 H0 answered {a:02X}'
    return m, t

# ---------------------------------------------------------------------------------------------------- the rows: each returns (ok, evidence) or None (could not run)
def r1(board, defs, N):
    x = ready(board, defs)
    if x is None or x[0] is False: return x
    m, t = x
    t[3] = N; install(m, t)
    n = 8                                                      # 8 x 1024-byte sectors fit a 500 kbps track (8 x (1024 + 62 + gap) + 146 < 12,500)
    idlist(2, 0, n, N, 0x600, m)
    a, cf, tr, f = fmt(m, n, 2, 0, 0, 0x600)
    blk = block4d(tr); cnt = dma_count(tr)
    ok = blk is not None and blk[2] == N and f is not None and f[4] == N and cnt == 4 * n - 1 and f[11] == 4 * n
    if N <= 3: ok = ok and a == 0 and cf == 0 and m.trk[(2, 0)]['ids'][:1] == [(2, 0, 1, N)]
    return ok, f'table N={N}: AH={a:02X} CF={cf}; FORMAT block {[hex(v) for v in blk] if blk else None}; DMA count {cnt} (AL x 4 - 1 = {4 * n - 1}); model N={f[4] if f else None}'
def r2(board, defs, gap, fill):
    x = ready(board, defs)
    if x is None or x[0] is False: return x
    m, t = x
    t[7] = gap; t[8] = fill; t[5] = gap ^ 0x5A                  # byte 5 (the read/write gap) differs from byte 7, so a read of the wrong byte is seen
    install(m, t)
    idlist(3, 1, 18, 2, 0x600, m)
    a, cf, tr, f = fmt(m, 18, 3, 1, 0, 0x600)
    blk = block4d(tr)
    ok = blk is not None and blk[4] == gap and blk[5] == fill and f is not None and f[6] == gap and f[7] == fill
    return ok, f'table gap {gap:02X} fill {fill:02X} (byte 5 = {t[5]:02X}): AH={a:02X} CF={cf}; FORMAT block {[hex(v) for v in blk] if blk else None}'
def media_population(board, defs):
    """(drive type, fd_media index, spt, cylinders) for every candidate medium of every drive type, read from THIS build's fd_cand and fd_media"""
    b = B(defs, board)
    if b is None: return None
    image, sy = b
    out = []
    for dt in range(1, 6):
        for k in range(4):
            mi = image[sy['fd_cand'] + 4 * dt + k]
            if mi == 0xFF: break
            row = image[sy['fd_media'] + 6 * mi: sy['fd_media'] + 6 * mi + 6]
            out.append((dt, mi, row[1], row[2], row[0]))
    return out
def r3_one(board, defs, dt, mi, spt, cyls, rate, how):
    """how: 'rom18' 0:78 = the ES:DI AH=18h returned; 'ram18' a RAM copy of it (DOS FORMAT builds its own copy, inspiration-floppy.md 2); 'default' 0:78 left as POST set it"""
    m = mk(board, defs, dt=dt, fmt=False)
    if m is None: return None
    m.preformat(spt=spt, rate=rate)
    post = bytes(m.mem(0x78, 4))
    a, cf, es, di = ah18(m, cyls, spt)
    st = m.mem(0x490, 1)[0]
    # M18 FL-07 (D176), 2026-10-26: 40:90 bits 2-0 = the IBM state of medium mi when the build has FL-07 (fd_ibmst); superseded (M15-M17): st & 7 != mi
    if cf or st & 7 != ((7, 7, 5, 4, 3, 7)[mi] if 'fd_ibmst' in m.sy else mi): return ('REFUSAL', f'AH=18h CX={((cyls - 1) & 0xFF) << 8 | spt:04X} on type {dt}: AH={a:02X} CF={cf} state {st:02X} (medium {mi} wanted)')
    if how == 'rom18': setvec(m, es, di)
    elif how == 'ram18': install(m, table_of(m, es, di))
    else: m.uc.mem_write(0x78, post)
    act = table_of(m, int.from_bytes(m.mem(0x7A, 2), 'little'), int.from_bytes(m.mem(0x78, 2), 'little'))
    c = min(5, cyls - 1)
    idlist(c, 1, spt, 2, 0x600, m)
    a, cf, tr, f = fmt(m, spt, c, 1, 0, 0x600)
    return (a, cf, tr, act, table_of(m, es, di))
_R3 = {}
def r3(board, defs, case, how):
    dt, mi, spt, cyls, rate = case
    k = (board, case, how)
    if k not in _R3: _R3[k] = r3_one(board, ('-DM15_NO_FMT1',), *case, how)
    ref = _R3[k]; got = r3_one(board, defs, *case, how)
    if ref is None or got is None: return None
    if ref[0] == 'REFUSAL': return False, ref[1]
    if got[0] == 'REFUSAL': return False, got[1]
    ok = got[:3] == ref[:3] and ref[1] == 0
    differs = tuple(got[3][i] for i in (3, 7, 8)) != tuple(got[4][i] for i in (3, 7, 8))
    return ok, f'{how}: type {dt} medium {mi} ({spt} spt, {cyls} cyl): AH={got[0]:02X}/{ref[0]:02X} (this/-DM15_NO_FMT1); FORMAT block {[hex(v) for v in (block4d(got[2]) or [])]} vs {[hex(v) for v in (block4d(ref[2]) or [])]}; '               f'DMA count {dma_count(got[2])} vs {dma_count(ref[2])}; whole trace equal={got[2] == ref[2]} ({len(got[2])} port writes); active table N/gap/fill {got[3][3]:02X}/{got[3][7]:02X}/{got[3][8]:02X}'               f'{" (differs from the medium table: a ROMTBL subject)" if differs else ""}', differs
def r4(board, defs, case):
    x = ready(board, defs)
    if x is None or x[0] is False: return x
    m, t = x
    t[3] = 3; install(m, t)
    n = 8
    lin = B64 - 2 * n if case == 'cross' else B64 - 4 * n       # crossing: half the 32-byte list below the line; exact: the list's last byte is FFFFh of the page below
    idlist(4, 0, n, 3, lin, m)
    a, cf, tr, f = fmt(m, n, 4, 0, lin >> 4, lin & 0xF)
    fdc = [v for p, v in tr if p == 0x3F5]; dma = [(p, v) for p, v in tr if p in DMA_PORTS]
    if case == 'cross':
        ok = cf == 1 and a == 0x09 and not fdc and not dma and f is None
        return ok, f'ID list {lin:05X}h-{lin + 4 * n - 1:05X}h crosses {B64:05X}h: AH={a:02X} CF={cf}; FDC bytes before the refusal {[hex(v) for v in fdc]}; DMA writes {len(dma)}'
    blk = block4d(tr); cnt = dma_count(tr)
    ok = cf == 0 and a == 0 and blk is not None and blk[2] == 3 and cnt == 4 * n - 1
    return ok, f'ID list {lin:05X}h-{lin + 4 * n - 1:05X}h ends on the page line: AH={a:02X} CF={cf}; FORMAT block {[hex(v) for v in blk] if blk else None}; DMA count {cnt}'
def r5(board, defs):
    x = ready(board, defs)
    if x is None or x[0] is False: return x
    m, t = x
    t1 = bytearray(t); t1[3] = 2; t1[7] = 0x50; t1[8] = 0xF6
    t2 = bytearray(t); t2[3] = 3; t2[7] = 0x3A; t2[8] = 0x00
    m.uc.mem_write(0x0900, bytes(t2)); install(m, t1)
    got = []
    for c, N, step in ((6, 2, 'first table'), (7, 3, '0:78 repointed'), (8, 2, 'same pointer, table bytes changed in place')):
        if step == '0:78 repointed': setvec(m, 0, 0x0900)
        if step.startswith('same'):
            t3 = bytearray(t2); t3[3] = 2; t3[7] = 0x2C; t3[8] = 0x5A; m.uc.mem_write(0x0900, bytes(t3))
        cur = m.mem(int.from_bytes(m.mem(0x7A, 2), 'little') * 16 + int.from_bytes(m.mem(0x78, 2), 'little'), 11)
        idlist(c, 0, 8, cur[3], 0x600, m)
        a, cf, tr, f = fmt(m, 8, c, 0, 0, 0x600)
        blk = block4d(tr)
        got.append((step, a, cf, (cur[3], cur[7], cur[8]), tuple(blk[i] for i in (2, 4, 5)) if blk else None))
    ok = all(g[3] == g[4] and g[1] == 0 for g in got)
    return ok, '; '.join(f'{s}: AH={a:02X} table N/gap/fill {tuple(hex(v) for v in w)} sent {tuple(hex(v) for v in s4) if s4 else None}' for s, a, cf, w, s4 in got)

RED3 = {'rom18': ('-DBUG_M15_FMT1_GAP5',), 'ram18': ('-DBUG_M15_FMT1_GAP5',), 'default': ('-DBUG_M15_FMT1_ROMTBL',)}
RED_OF = {'FM-R1': ('-DM15_NO_FMT1',), 'FM-R2': ('-DM15_NO_FMT1', '-DBUG_M15_FMT1_GAP5'), 'FM-R3': ('-DBUG_M15_FMT1_GAP5',),
          'FM-R4': ('-DBUG_M15_FMT1_PRE', '-DM15_NO_FMT1'), 'FM-R5': ('-DM15_NO_FMT1',)}
def cases(row, board):
    if row == 'FM-R1': return [('FM-R1 table N=%d' % N, (lambda b, d, N=N: r1(b, d, N))) for N in (3, 7)]
    if row == 'FM-R2': return [('FM-R2 table gap %02X fill %02X' % gf, (lambda b, d, gf=gf: r2(b, d, *gf))) for gf in ((0x3C, 0xE5), (0x00, 0x6D))]
    if row == 'FM-R3':
        pop = media_population(board, ())
        if not pop: return [('FM-R3 REFUSAL', lambda b, d: (False, 'empty media population (fd_cand/fd_media read nothing)'))]
        return [('FM-R3 %s type %d medium %d' % ((h,) + c[:2]), (lambda b, d, c=c, h=h: r3(b, d, c, h)), RED3[h]) for h in ('rom18', 'ram18', 'default') for c in pop]
    if row == 'FM-R4': return [('FM-R4 cross', (lambda b, d: r4(b, d, 'cross'))),                       # the refusal half: both REDs
                               ('FM-R4 exact', (lambda b, d: r4(b, d, 'exact')), ('-DM15_NO_FMT1',))]       # the accepted half of the same boundary (BUG_M15_FMT1_PRE accepts it too: not its RED)
    if row == 'FM-R5': return [('FM-R5 table current at each call', r5)]
    return []

def line(tag, name, res):
    if res is None: tally['COULD-NOT-RUN'] += 1; print('COULD-NOT-RUN', tag, name); return
    ok, ev = res[:2]
    print(('PASS' if ok else 'FAIL'), tag, name, '|', ev); tally['PASS' if ok else 'FAIL'] += 1
def red(tag, name, res):
    if res is None: tally['COULD-NOT-RUN'] += 1; print('COULD-NOT-RUN', tag, name); return
    ok, ev = res[:2]
    print(('CAUGHT' if not ok else 'NOT CAUGHT'), tag, name, '|', ev); tally['CAUGHT' if not ok else 'NOT CAUGHT'] += 1

for board in boards:
    for row in rows:
        cs = cases(row, board)
        print(f'---- {board} {row}: {len(cs)} case(s){" (media from fd_cand/fd_media of the FULL build; 3 ways of installing the table)" if row == "FM-R3" else ""}')
        subjects = 0
        for name, fn, *own in cs:
            g = fn(board, ())
            line(board + ' FULL', name, g)
            for d in (own[0] if own else RED_OF[row]):
                if d == '-DBUG_M15_FMT1_ROMTBL' and not (g and len(g) > 2 and g[2]):
                    print('     (the POST default IS this medium table: a regression row, not a ROMTBL RED)', board, name); continue
                subjects += d == '-DBUG_M15_FMT1_ROMTBL'
                red(board + ' ' + d[2:], name, fn(board, (d,)))
        if row == 'FM-R3':
            line(board + ' FULL', 'FM-R3 the ROMTBL RED population is not empty (a POST default that is not the medium table)', (subjects > 0, f'{subjects} default-table case(s) differ from the medium table'))
print('TALLY', dict(tally))
build((), board='pb686')                                        # leave the FULL pb686 test image last (vbuild convention)
sys.exit(1 if tally['FAIL'] or tally['NOT CAUGHT'] or tally['COULD-NOT-RUN'] else 0)
