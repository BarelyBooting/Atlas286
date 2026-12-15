# SPDX-License-Identifier: MIT
"""M15 STOR: storage vectors (switch M15_NO_STOR; M15Q-14 YES, D79; contract docs/M15-GROUP-CONTRACTS-2026-10-13.md section 12, records branch; chart G03 and 7F-RT).
Unicorn (evidence U) + the strict RF diskette-controller model of tests/test_floppy_m9f.py (executed up to its section A, so there is ONE model) + the ATA channel model
of tests/ata_model.py. NOT 86Box, NOT iron: the contract's class is DI and its iron observation is the owner's bench step, not this file.

Usage: python tests/test_m15_stor.py [pb686|86box-neat|both] [R1 R2 R3 R4 R5 R5r R6]     (default: both boards, every row)

THE CONTRACT (own words there): after POST installs the combined disk handler, INT 40h holds the diskette handler that INT 13h had before; INT 13h with DL below 80h
reaches the diskette path; a fixed-disk reset that also resets the diskette keeps doing so; an option ROM that hooks INT 13h later finds INT 40h already valid.
7F-RT: at run time an ATA status of 7Fh counts as absent, as hd_chreset already treats it at POST.

Nothing is typed that the live build can tell us: handlers and entry points come from the symbol map (-DSYMMAP); the IRET default is `dummy_int`; the expected
"absent" answer of R6 is what the SAME call returns on the SAME build when the channel floats at FFh (and at 00h), measured beside it; the sector a diskette read must
return is a pattern written into the model's track (never compared with a constant).

Rows (GREEN on the FULL build; the builds that must make the same assertion FAIL):
  R1  ST-R1 at the end of POST INT 40h is F000:int40 (the diskette entry), not the IRET default                          M15_NO_STOR
  R2  ST-R2 INT 40h called directly: AH=02h DL=00h reads the sector, AH=0 CF=0, interrupts ON in every fd_wait (a hardware
      INT enters with IF clear); and INT 40h with DL=80h is not the fixed disk (CF set, no ATA command)                   M15_NO_STOR, BUG_M15_STOR_NOSTI
  R3  ST-R3 (regression) INT 13h AH=02h DL=00h reads the sector through the diskette path                                   BUG_M15_STOR_R3 (on FULL and on L0 it PASSes)
  R4  ST-R4 a model option ROM at C800 (phase 2 of the scan) saves INT 13h, records the INT 40h it finds at its init, and
      sends DL<80h to INT 40h: INT 40h was already the diskette entry at its init, and a read through it works end to end  M15_NO_STOR
  R5  ST-R5 INFO line, NOT a gate (contract section 12 CURRENT correction, 2026-10-15, coordinator: option (b); finding STOR-1, a 1.0
      candidate). The contract's literal premise was "a fixed-disk reset that also resets the diskette keeps doing so"; Atlas has never
      reset the diskette on a fixed-disk reset. The line prints what INT 13h AH=00h DL=80h writes to 3F2h, 3F5h and 3F7h (MEASURED on
      L0 and FULL: nothing) and whether a DOR reset pulse occurred; it never counts as PASS or FAIL.                        (no RED)
  R5r ST-R5 (regression as the coordinator scoped it) INT 13h AH=00h DL=80h on this build does to the FDC exactly what L0
      does, and resets the fixed disk (SRST pulse, AH=0, CF=0)                                                             BUG_NORESET (tests/test_m12_storage.py)
  R6  ST-R6 7F-RT: POST with a disk present, then the channel reads 7Fh: AH=10h (test ready) and AH=02h (read) DL=80h give
      the answer the FFh-floating channel gives, and no ATA command is written                                              M15_NO_STOR
Every RED row runs on FULL (must PASS) and on each named RED build (must FAIL: CAUGHT). A build that cannot be built, or a POST that does not reach the point the
row needs, is COULD-NOT-RUN, never PASS. So is a row whose precondition refuses (no fixed disk found, the model ROM not run, FFh/00h controls not "absent"):
since 2026-10-21 (D120) a refusal on a RED build is COULD-NOT-RUN, not CAUGHT, and an R1/R4 RED is CAUGHT only on a measured wrong vector or read, never because
int40 is missing from the RED build's symbol map. Exit 1 on any FAIL or NOT CAUGHT, else 2 on any COULD-NOT-RUN; INFO lines never affect the exit code.
(Superseded 2026-10-21: "Exit 1 on any FAIL, NOT CAUGHT or COULD-NOT-RUN".)
ST-R5 scope: contract section 12 CURRENT correction, 2026-10-15, coordinator (option (b): ST-R5 is INFO; ST-R5r is the regression row)."""
import sys, os, collections, tempfile, pathlib, subprocess
sys.path.insert(0, 'tests')
_argv = sys.argv; sys.argv = sys.argv[:1]
_src = open('tests/test_floppy_m9f.py', encoding='utf-8').read().split('# ======================= A.')[0]
exec(compile(_src, 'test_floppy_m9f.py[model]', 'exec'))
sys.argv = _argv
from ata_model import AtaDev, AtaIde

BOARDS = ('pb686', '86box-neat')
ROWS_ALL = ('R1', 'R2', 'R3', 'R4', 'R5', 'R5r', 'R6')
args = sys.argv[1:]
boards = [a for a in args if a in BOARDS] or list(BOARDS)
rows = [a for a in args if a in ROWS_ALL] or list(ROWS_ALL)
tally = collections.Counter()
L0 = ('-DM15_NO_STOR',)
BUF = 0x7000                       # a free RAM buffer (0000:7000) for diskette reads; below the 7C00 boot sector and above POST's 1000h stack

_B = {}
def B(defs, board):
    k = (tuple(defs), board)
    if k not in _B:
        try: _B[k] = build(tuple(defs), board=board)
        except SystemExit as e: _B[k] = None; print('     build of', board, defs, 'failed:', str(e)[-300:])
    return _B[k]


class SM(RF):
    """RF + an ATA channel + logs: every FDC write (3F2h/3F5h/3F7h), every ATA write (1F0h-1F7h, 3F6h), IF at every fd_wait entry."""
    def __init__(s, image, sy, *a, **k):
        s.fdc = []; s.ataw = []; s.ifs = []
        super().__init__(image, sy, *a, **k)
        s.uc.hook_add(UC_HOOK_CODE, s._fdw, None, 0xF0000 + sy['fd_wait'], 0xF0000 + sy['fd_wait'])
    def _fdw(s, uc, a, sz, ud):
        s.ifs.append(bool(uc.reg_read(UC_X86_REG_EFLAGS) & 0x200))
    def _out(s, uc, port, size, val, ud):
        if port in (0x3F2, 0x3F5, 0x3F7): s.fdc.append((port, val & 255))
        if 0x1F0 <= port <= 0x1F7 or port == 0x3F6: s.ataw.append((port, val & 255))
        super()._out(uc, port, size, val, ud)
    def intr(s, n, ax, cx=0, dx=0, bx=BUF, es=0):
        """INT n as hardware delivers it: IF clear on entry (the harness's own IRET frame carries IF clear too). Returns (AH, CF)."""
        s.uc.reg_write(UC_X86_REG_EFLAGS, 0x0002)
        r = s.int(n, ax=ax, cx=cx, dx=dx, bx=bx, es=es, max_insn=60_000_000)
        return r['ax'] >> 8, r['fl'] & 1


def mk(board, defs, rom=None, until='post_setup_hook'):
    """FULL machine for a row: drive A: 1.44 MB (CMOS 10h type 4) with a formatted disk, an ATA master disk; booted to `until`; or None (could not run)"""
    global syms
    b = B(defs, board)
    if b is None: return None
    image, sy = b
    c = cmos_default(); c[0x10] = 4 << 4; fix_sums(c)
    keep = syms; syms = sy
    try:
        m = SM(image, sy, c, ram_kb=640, spin_ms=None, settle_ms=None)
        m.ide = AtaIde(AtaDev(8192))
        m.add_card(0x3D4)
        if rom is not None: m.extra.append((0xC8000, rom))
        fin = 0xF0000 + sy[until]
        cs, ip = m.boot(fin)
    finally:
        syms = keep
    if (cs << 4) + ip != fin:
        print('     POST of', board, defs, 'did not reach', until); return None
    m.sy = sy
    m.preformat()
    return m

def vec(m, n): return int.from_bytes(m.mem(4 * n + 2, 2), 'little'), int.from_bytes(m.mem(4 * n, 2), 'little')
def vs(v): return '%04X:%04X' % v
def mark(m):
    """a pattern in cylinder 0, head 0, sector 1 of the model disk (seeded by nothing the BIOS can know)"""
    pat = bytes((i * 29 + 0x5A) & 255 for i in range(512))
    m.trk[(0, 0)]['data'][1][:] = pat
    m.uc.mem_write(BUF, bytes(512))
    return pat
def rd_ok(m, pat): return m.mem(BUF, 512) == pat

class Refused(str):
    """a row whose precondition did not hold on this build (2026-10-21, D120): COULD-NOT-RUN with the reason, never PASS and never CAUGHT.
    Until then a refusal came back as (False, 'refusal...') and red() scored it CAUGHT."""

def handler(sy):
    """the diskette entry INT 40h must hold: F000:int40 (symbol map); None when the build has no such entry"""
    return (0xF000, sy['int40']) if 'int40' in sy else None


# ---------------------------------------------------------------------------------------------------- the rows: each returns (ok, evidence) or None (could not run)
def r1(board, defs):
    m = mk(board, defs)
    if m is None: return None
    sy = m.sy; want = handler(sy); got = vec(m, 0x40); dflt = (0xF000, sy['dummy_int'])
    ok = want is not None and got == want and got != dflt
    if not ok and not (got == dflt or (want is not None and got != want)):     # D120: a catch must rest on a measured wrong vector, not on int40 missing from the map
        return Refused('no int40 in the symbol map and INT 40h %s is not the IRET default %s: nothing measured wrong' % (vs(got), vs(dflt)))
    return ok, 'INT 40h %s; want %s (int40); IRET default %s; INT 13h %s (int13 %04X)' % (vs(got), vs(want) if want else 'no int40 in the symbol map', vs(dflt), vs(vec(m, 0x13)), sy['int13'])

def r2(board, defs):
    m = mk(board, defs)
    if m is None: return None
    pat = mark(m); m.ifs.clear()
    ah, cf = m.intr(0x40, ax=0x0201, cx=0x0001, dx=0x0000)
    data = rd_ok(m, pat); ifs = list(m.ifs)
    n0 = len(m.ataw)
    ah2, cf2 = m.intr(0x40, ax=0x0201, cx=0x0001, dx=0x0080)
    ata = m.ataw[n0:]
    ok = ah == 0 and cf == 0 and data and bool(ifs) and all(ifs) and cf2 == 1 and not any(p == 0x1F7 for p, v in ata)
    return ok, ('INT 40h AH=02h DL=00h: AH=%02X CF=%d data %s, fd_wait entries %d with IF %s; INT 40h AH=02h DL=80h: AH=%02X CF=%d, ATA writes %d (command %s)'
                % (ah, cf, 'equal' if data else 'NOT read', len(ifs), ''.join('1' if f else '0' for f in ifs) or '-', ah2, cf2, len(ata), [hex(v) for p, v in ata if p == 0x1F7]))

def r3(board, defs):
    m = mk(board, defs)
    if m is None: return None
    pat = mark(m)
    n0 = len(m.fdc)
    ah, cf = m.intr(0x13, ax=0x0201, cx=0x0001, dx=0x0000)
    data = rd_ok(m, pat)
    return (ah == 0 and cf == 0 and data and len(m.fdc) > n0), 'INT 13h AH=02h DL=00h: AH=%02X CF=%d data %s, FDC writes %d' % (ah, cf, 'equal' if data else 'NOT read', len(m.fdc) - n0)

_ROM = {}
def model_rom():
    """an option ROM (4 x 512 bytes at C800): init saves INT 13h and the INT 40h it finds, hooks INT 13h; the hook sends DL < 80h to INT 40h and counts them"""
    if 'r' in _ROM: return _ROM['r']
    src = '''bits 16
cpu 286
org 0
        db 0x55, 0xAA, 4
        jmp short init
        times 16 - ($ - $$) db 0
old13:  dd 0
seen40: dd 0
fwd:    dw 0
init:   push ds
        push ax
        xor ax, ax
        mov ds, ax
        mov ax, [0x4C]
        mov [cs:old13], ax
        mov ax, [0x4E]
        mov [cs:old13 + 2], ax
        mov ax, [0x100]
        mov [cs:seen40], ax
        mov ax, [0x102]
        mov [cs:seen40 + 2], ax
        mov word [0x4C], h13
        mov [0x4E], cs
        pop ax
        pop ds
        retf
h13:    cmp dl, 0x80
        jae .hd
        inc word [cs:fwd]
        int 0x40
        retf 2
.hd:    jmp far [cs:old13]
        times 0x800 - ($ - $$) db 0
'''
    d = tempfile.mkdtemp()
    p = pathlib.Path(d) / 'r.asm'; p.write_text(src)
    subprocess.run([NASM, '-f', 'bin', '-o', str(pathlib.Path(d) / 'r.bin'), str(p)], check=True)
    r = bytearray((pathlib.Path(d) / 'r.bin').read_bytes())
    r[-1] = 0; r[-1] = (-sum(r)) & 255
    _ROM['r'] = bytes(r)
    return _ROM['r']
ROM_OLD13, ROM_SEEN40, ROM_FWD = 16, 20, 24          # the data offsets of model_rom (fixed by its `times 16` pad)

def r4(board, defs):
    rom = model_rom()
    m = mk(board, defs, rom=rom)
    if m is None: return None
    sy = m.sy; want = handler(sy)
    seg13 = vec(m, 0x13)
    rd4 = lambda o: (int.from_bytes(m.mem(0xC8000 + o + 2, 2), 'little'), int.from_bytes(m.mem(0xC8000 + o, 2), 'little'))
    if seg13[0] != 0xC800:
        return Refused('the model ROM did not hook INT 13h (INT 13h %s): the scan did not run it' % vs(seg13))
    seen, old13 = rd4(ROM_SEEN40), rd4(ROM_OLD13)
    pat = mark(m)
    ah, cf = m.intr(0x13, ax=0x0201, cx=0x0001, dx=0x0000)
    data = rd_ok(m, pat); fwd = int.from_bytes(m.mem(0xC8000 + ROM_FWD, 2), 'little')
    ok = want is not None and seen == want and old13 == (0xF000, sy['int13']) and ah == 0 and cf == 0 and data and fwd == 1
    dflt = (0xF000, sy['dummy_int'])
    bad = seen == dflt or (want is not None and seen != want) or old13 != (0xF000, sy['int13']) or ah != 0 or cf != 0 or not data or fwd != 1
    if not ok and not bad:                                                      # D120: as R1, no catch from a missing int40 alone
        return Refused('no int40 in the symbol map, and the ROM saw INT 40h %s (not the IRET default) and the read through it worked: nothing measured wrong' % vs(seen))
    return ok, ('INT 40h at the ROM\'s init %s (want %s); saved INT 13h %s (int13 %04X); INT 13h AH=02h DL=00h through the hook: AH=%02X CF=%d data %s, forwarded %d'
                % (vs(seen), vs(want) if want else 'no int40', vs(old13), sy['int13'], ah, cf, 'equal' if data else 'NOT read', fwd))

def dor_pulse(w):
    """a DOR reset pulse in an FDC write log: a 3F2h write with bit 2 clear followed later by one with bit 2 set"""
    dor = [v for p, v in w if p == 0x3F2]
    return any(not a & 4 and any(b & 4 for b in dor[i + 1:]) for i, a in enumerate(dor))
def srst_pulse(w):
    ctl = [v for p, v in w if p == 0x3F6]
    return any(a & 4 and any(not b & 4 for b in ctl[i + 1:]) for i, a in enumerate(ctl))

def reset80(board, defs):
    m = mk(board, defs)
    if m is None: return None
    f0, a0 = len(m.fdc), len(m.ataw)
    ah, cf = m.intr(0x13, ax=0x0000, dx=0x0080)
    return ah, cf, m.fdc[f0:], m.ataw[a0:]

def r5(board, defs):
    r = reset80(board, defs)
    if r is None: return None
    ah, cf, fdc, ata = r
    return dor_pulse(fdc), ('contract premise (superseded by the section 12 CURRENT correction, 2026-10-15): the fixed-disk reset also resets the diskette; '
                            'observed INT 13h AH=00h DL=80h: AH=%02X CF=%d, writes to 3F2h/3F5h/3F7h %s, DOR reset pulse %s (finding STOR-1)' % (
        ah, cf, [(hex(p), hex(v)) for p, v in fdc][:8] or 'none', 'yes' if dor_pulse(fdc) else 'no'))

def r5r(board, defs):
    r, ref = reset80(board, defs), reset80(board, L0)
    if r is None or ref is None: return None
    ah, cf, fdc, ata = r
    ok = ah == 0 and cf == 0 and fdc == ref[2] and srst_pulse(ata)
    return ok, 'INT 13h AH=00h DL=80h: AH=%02X CF=%d, SRST pulse %s; FDC writes %d, L0 %d, equal %s' % (ah, cf, 'yes' if srst_pulse(ata) else 'no', len(fdc), len(ref[2]), fdc == ref[2])

def float_call(board, defs, value, ax):
    """POST with the disk present, then the channel floats at `value` (every read of 1F1h-1F7h/3F6h): one INT 13h DL=80h call -> (AH, CF, ATA command writes)"""
    m = mk(board, defs)
    if m is None: return None
    if m.mem(0x475, 1)[0] < 1: return Refused('POST found no fixed disk (40:75 = %d)' % m.mem(0x475, 1)[0])
    m.ide.float_value = value
    a0 = len(m.ataw)
    ah, cf = m.intr(0x13, ax=ax, cx=0x0001, dx=0x0080)
    return ah, cf, [v for p, v in m.ataw[a0:] if p == 0x1F7]

def r6(board, defs):
    ev, ok = [], True
    for ax, nm in ((0x1000, 'AH=10h'), (0x0201, 'AH=02h')):
        got = float_call(board, defs, 0x7F, ax)
        ffr, z0 = float_call(board, defs, 0xFF, ax), float_call(board, defs, 0x00, ax)
        if None in (got, ffr, z0): return None
        for x in (got, ffr, z0):
            if isinstance(x, Refused): return x
        if not (ffr[1] == 1 and not ffr[2] and z0[:2] == ffr[:2] and not z0[2]):
            return Refused('the FFh / 00h controls are not an "absent" answer on this build: FFh %s, 00h %s' % (ffr, z0))
        this = got[:2] == ffr[:2] and not got[2]
        ok = ok and this
        ev.append('%s: 7Fh AH=%02X CF=%d cmds %s | FFh AH=%02X CF=%d | 00h AH=%02X CF=%d' % (nm, got[0], got[1], [hex(v) for v in got[2]], ffr[0], ffr[1], z0[0], z0[1]))
    return ok, '; '.join(ev)

ROWS = {
    'R1': ('ST-R1 INT 40h = the diskette entry at the end of POST', r1, ('M15_NO_STOR',)),
    'R2': ('ST-R2 INT 40h called directly: diskette read works, IF on in fd_wait, DL=80h is not the fixed disk', r2, ('M15_NO_STOR', 'BUG_M15_STOR_NOSTI')),
    'R3': ('ST-R3 (regression) INT 13h DL<80h reaches the diskette path', r3, ('BUG_M15_STOR_R3',)),
    'R4': ('ST-R4 a model option ROM finds INT 40h valid at its init and reads A: through it', r4, ('M15_NO_STOR',)),
    'R5': ('ST-R5 (INFO, not a gate) the contract\'s literal reset clause, as observed', r5, ()),
    'R5r': ('ST-R5r (regression) the fixed-disk reset is unchanged by STOR and still resets the disk', r5r, ('BUG_NORESET',)),
    'R6': ('ST-R6 7F-RT: 7Fh at run time is absent, as FFh is', r6, ('M15_NO_STOR',)),
}

def line(tag, name, res):
    if res is None: tally['COULD-NOT-RUN'] += 1; print('COULD-NOT-RUN', tag, name); return
    if isinstance(res, Refused): tally['COULD-NOT-RUN'] += 1; print('COULD-NOT-RUN', tag, name, '| refused:', res); return
    ok, e = res
    print(('PASS' if ok else 'FAIL'), tag, name, '|', e); tally['PASS' if ok else 'FAIL'] += 1
def red(tag, name, res):
    if res is None: tally['COULD-NOT-RUN'] += 1; print('COULD-NOT-RUN', tag, name); return
    if isinstance(res, Refused): tally['COULD-NOT-RUN'] += 1; print('COULD-NOT-RUN', tag, name, '| refused:', res); return
    ok, e = res
    print(('CAUGHT' if not ok else 'NOT CAUGHT'), tag, name, '|', e); tally['CAUGHT' if not ok else 'NOT CAUGHT'] += 1

if __name__ == '__main__':
    for board in boards:
        for row in rows:
            name, fn, reds = ROWS[row]
            if row == 'R5':                                         # INFO only (section 12 CURRENT correction, 2026-10-15): never PASS or FAIL
                for tag, d in (('FULL', ()), ('L0 (-DM15_NO_STOR)', L0)):
                    res = fn(board, d)
                    if res is None: tally['COULD-NOT-RUN'] += 1; print('COULD-NOT-RUN', board, tag, name); continue
                    tally['INFO'] += 1; print('INFO', board, tag, name, '|', res[1])
                continue
            line(board + ' FULL', name, fn(board, ()))
            if row == 'R3' or row == 'R5r':
                line(board + ' L0 (-DM15_NO_STOR)', name + ' [regression: also on L0]', fn(board, L0))
            for d in reds:
                red(board + ' ' + d, name, fn(board, ('-D' + d,)))
    print('TALLY', dict(tally))
    build((), board='pb686')                                        # leave the FULL pb686 test image last (vbuild convention)
    sys.exit(1 if tally['FAIL'] or tally['NOT CAUGHT'] else (2 if tally['COULD-NOT-RUN'] else 0))      # 2026-10-21 (D120): a COULD-NOT-RUN alone exits 2 (it was 1)
