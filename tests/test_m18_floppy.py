# SPDX-License-Identifier: MIT
"""M18 floppy items of the 1.0rc gap audit (D176 Tier 1), each with its M18_NO_* switch as the RED (D178).
Unicorn + the strict RF model of tests/test_floppy_m9f.py (executed up to its section A, as tests/test_m14_g4.py does).  Nothing here ran on iron.

  FL15  bench FL-15: a transfer seeks even when BDA 40:94 already holds the cylinder.  The head is moved behind the BIOS's back (a direct-FDC seek by a
        program); the next INT 13h read of the BIOS's cylinder must send SEEK and read the right track.  RED: -DM18_NO_FL15 (the M17 skip on 40:94) fails.
  FL02  bench FL-02 (the measured 4 B fix): INT 13h AH=08h on a floppy drive returns AL = 00h, whatever AL the caller passed (DOS and the RBIL form expect 0).
        RED: -DM18_NO_FL02 (the M17 answer leaves the caller's AL) fails.
  FL09  bench FL-09: on 80-track media (1.44 MB) cylinders 80-83 are usable (FDFORMAT 1.72 MB / 820 KB disks): FORMAT and read of cylinder 82 succeed;
        cylinder 84 is still refused (AH = 04h for a read).  RED: -DM18_NO_FL09 (the M17 clamp at the nominal 80) fails.

  FL10  bench FL-10: when the INT 08h motor timeout ends after a read of drive B, the DOR write switches the motors off but keeps drive B selected
        (0Dh: select 1, DMA/IRQ on, controller on), 40:3F motor bits clear and its select bits (4-5) = 1; drive A gives 0Ch.  RED: -DM18_NO_FL10
        (the M17 fixed 0Ch, select lost) fails on drive B.

  FL01  bench FL-01: READ/WRITE/VERIFY take N, GPL and DTL from the INT 1Eh table as it is at each call, and EOT = max(the table's EOT, the last sector
        the run reaches); FORMAT takes N, the format gap and fill (M15 FMT1) and the caller's sector count. Scenarios (a) DMF in a 1.44 MB drive,
        (c) EOT 9 left by DOS, (d) 1024-byte sectors, (e) a 1.72 MB track; both boards.  RED: -DM18_NO_FL01 (the M17 fixed N=2, the medium's EOT and
        gap, DTL FFh, and the medium's sector count as the limit) fails each.  A control row: with INT 1Eh at Atlas's own table the port writes equal
        those of the -DM18_NO_FL01 build for every standard medium.

  FL07  bench FL-07: BDA 40:90/91 hold the IBM media state (bits 7-6 rate, 5 double step, 4 established, 2-0 state); INT 13h takes a caller's
        established byte on entry (DOS 3.3 DRIVPARM /I writes 93h before each call) and writes the IBM form back on exit; 40:8B keeps the last rate,
        40:8F the drive bits of both drives (POST).  Rows: 93h before reads of a 720 KB disk in a 1.44 MB drive; the state after a read of each
        standard medium; a control with nothing written (port writes as the -DM18_NO_FL07 build); both boards.  RED: -DM18_NO_FL07 (the M17 fd_media
        index in bits 2-0, 40:8F never set) fails the first two.

Usage: python tests/test_m18_floppy.py     exit 1 on a FAIL or a RED not caught."""
import sys, os, re, subprocess, pathlib; sys.path.insert(0, 'tests')
_src = open('tests/test_floppy_m9f.py', encoding='utf-8').read().split('# ======================= A.')[0]
exec(compile(_src, 'test_floppy_m9f.py[model]', 'exec'))
RED = lambda n, cond, msg='': check('RED ' + n, cond, msg)
BLANK = b'\x00' * 512


def mk(cmos10, variant=None, spt=18, drate=0, **kw):
    """cmos10 = the whole CMOS 10h byte (A high nibble, B low). The BIOS built with `variant` defines (None = the default build)."""
    global syms
    c = cmos_default(); c[0x10] = cmos10
    fix_sums(c)
    kw.setdefault('spin_ms', None); kw.setdefault('settle_ms', None)
    keep = syms
    try:
        image, sy = (vbuild(variant) if variant is not None else (img, syms))
        syms = sy
        m = RF(image, sy, c, ram_kb=640, **kw)
        m.boot(0xF0000 + sy['post_setup_hook'])
        m.preformat(spt=spt, rate=drate, boot=BLANK)
    finally:
        syms = keep
    return m, sy


def rd(m, dl=0, cyl=0, head=0, sec=1, n=1):
    r = m.int(0x13, ax=0x0200 | n, cx=cyl << 8 | sec, dx=head << 8 | dl, bx=0x7C00, es=0, max_insn=40_000_000)
    return r['ax'] >> 8, r


# ---------------------------------------------------------------- FL15
def sc_fl15(variant):
    m, _ = mk(0x40, variant)
    ah1, _ = rd(m, 0, cyl=5)
    bda1 = m.mem(0x494, 1)[0]
    m.pos = 10                                   # a program moved the head with a direct FDC SEEK; the BIOS's 40:94 still says 5
    n0 = len(m.log)
    ah2, _ = rd(m, 0, cyl=5)
    seeks = [e for e in m.log[n0:] if e[0] == 'seek']
    return ah1 == 0 and bda1 == 5 and ah2 == 0 and seeks and seeks[-1][1] == 5 and m.pos == 5, \
        f'first read AH={ah1:02X} 40:94={bda1}; head moved to 10; second read AH={ah2:02X} seeks {seeks} head now {m.pos}'


ok, msg = sc_fl15(None)
check('FL15 a read of the cylinder 40:94 holds still sends SEEK, so a head moved behind the BIOS is put back (bench FL-15)', ok, msg)
ok, msg = sc_fl15(('-DM18_NO_FL15',))
RED('FL15 -- fails with -DM18_NO_FL15 (the M17 skip: no SEEK when 40:94 equals the target, the read meets the wrong track)', not ok, msg)

# ---------------------------------------------------------------- FL02
def sc_fl02(variant):
    m, _ = mk(0x40, variant)
    out = []
    for al in (0x5A, 0xFF):
        r = m.int(0x13, ax=0x0800 | al, dx=0, max_insn=4_000_000)
        out.append((r['ax'] >> 8, r['ax'] & 0xFF, r['flags'] & 1 if 'flags' in r else None, r['bx'] & 0xFF))
    return all(ah == 0 and al == 0 and bl == 4 for ah, al, cf, bl in out), f'(AH, AL, CF, BL) for caller AL 5Ah, FFh: {out}'


ok, msg = sc_fl02(None)
check('FL02 AH=08h on drive A (1.44 MB): AH = 00h, AL = 00h, BL = 4, for a caller AL of 5Ah and of FFh (bench FL-02)', ok, msg)
ok, msg = sc_fl02(('-DM18_NO_FL02',))
RED('FL02 -- fails with -DM18_NO_FL02 (the M17 answer: the caller AL comes back)', not ok, msg)

# ---------------------------------------------------------------- FL09
def fmt(m, cyl, head=0, spt=18):
    m.uc.mem_write(0x600, b''.join(bytes([cyl, head, r, 2]) for r in range(1, spt + 1)))
    r = m.int(0x13, ax=0x0500 | spt, cx=cyl << 8 | 1, dx=head << 8, bx=0x600, es=0, max_insn=40_000_000)
    return r['ax'] >> 8


def sc_fl09(variant):
    m, _ = mk(0x40, variant)
    rd(m, 0)                                     # the medium is established (1.44 MB) before the FORMAT
    for c in (80, 81, 82, 83):
        m.trk.setdefault((c, 0), None); m.trk.pop((c, 0), None)
    f82 = fmt(m, 82)
    r82, _ = rd(m, 0, cyl=82)
    r84, _ = rd(m, 0, cyl=84)
    return f82 == 0 and r82 == 0 and r84 != 0, f'FORMAT cyl 82 AH={f82:02X}, read cyl 82 AH={r82:02X}, read cyl 84 AH={r84:02X} (must not be 0)'


ok, msg = sc_fl09(None)
check('FL09 1.44 MB media: FORMAT and read of cylinder 82 succeed, cylinder 84 is still refused (bench FL-09)', ok, msg)
ok, msg = sc_fl09(('-DM18_NO_FL09',))
RED('FL09 -- fails with -DM18_NO_FL09 (the M17 clamp: cylinder 80 and above refused)', not ok, msg)


# ---------------------------------------------------------------- FL10
class RF2(RF):
    """the one-drive model, with drive B served by the same media: a DOR write selecting B with B's motor on (21h-bit pattern) reaches the model as drive A's
    (motor bit 10h), so the read completes; the trace keeps the value the BIOS wrote"""
    def _out(s, uc, port, size, val, ud):
        if port == 0x3F2 and val & 0x20 and (val & 3) == 1:
            if s.tracing: s.trace.append((port, val))
            t, s.tracing = s.tracing, False
            try:
                return super()._out(uc, port, size, (val & ~0x23) | 0x10, ud)
            finally:
                s.tracing = t
        return super()._out(uc, port, size, val, ud)


def mk2(cmos10, variant):
    c = cmos_default(); c[0x10] = cmos10
    fix_sums(c)
    image, sy = (vbuild(variant) if variant is not None else (img, syms))
    m = RF2(image, sy, c, ram_kb=640, spin_ms=None, settle_ms=None)
    m.boot(0xF0000 + sy['post_setup_hook'])
    m.preformat(spt=18, rate=0, boot=BLANK)
    return m, sy


def sc_fl10(variant):
    out = []
    for dl in (0, 1):
        m, _ = mk2(0x44, variant)                    # A: and B: both 1.44 MB
        ah, _ = rd(m, dl, cyl=0)
        m.tracing = True; m.trace.clear()
        for _ in range(0x30):                        # more INT 08h ticks than the 25h motor timeout
            m.int(0x08, max_insn=200_000)
        dor = [v for p, v in m.trace if p == 0x3F2]
        b3f = m.mem(0x43F, 1)[0]
        out.append((dl, ah, dor, b3f))
    ok = all(ah == 0 and dor == [0x0C | dl] and b3f & 0x0F == 0 and (b3f >> 4) & 3 == dl for dl, ah, dor, b3f in out)
    return ok, '; '.join('drive %d: read AH=%02X, DOR writes at the timeout %s, 40:3F=%02X' % (dl, ah, [hex(v) for v in dor], b3f) for dl, ah, dor, b3f in out)


ok, msg = sc_fl10(None)
check('FL10 the INT 08h motor timeout switches the motors off and keeps the selected drive (drive B: DOR 0Dh; drive A: 0Ch; 40:3F select kept) (bench FL-10)', ok, msg)
ok, msg = sc_fl10(('-DM18_NO_FL10',))
RED('FL10 -- fails with -DM18_NO_FL10 (the M17 fixed DOR 0Ch: drive B deselected)', not ok, msg)


# ---------------------------------------------------------------- FL01
# These rows run on both boards (the rows above are pb686 only, as they were written).
BOARDS = ('pb686', '86box-neat')
_BB = {}
def bbuild(board, defs):
    if (board, defs) not in _BB: _BB[(board, defs)] = build(defs, board=board)
    return _BB[(board, defs)]


class RFN(RF):
    """the strict model, with READ/WRITE of sectors of any size code (128 << N bytes); the transfer and format commands sent are kept in s.cmds"""
    def run(s, c):
        if c[0] in (0x45, 0x46, 0x4D): s.cmds.append(tuple(c))
        return super().run(c)
    def xfer(s, op, c):
        if op not in (0x45, 0x46) or c[5] == 2: return super().xfer(op, c)
        hd, drv = c[1] >> 2 & 1, c[1] & 3
        C, H, R, N, EOT = c[2], c[3], c[4], c[5], c[6]
        size = 128 << N; d = s.dma; lin = d['page'] << 16 | d['addr']; avail = d['cnt'] + 1; st0 = hd << 2 | drv
        t = s.trk.get((s.pos, hd))
        nsec = max(1, min(EOT - R + 1, avail // size))
        if t is None or t['rate'] != s.rate or avail < size or any((C, H, r, N) not in t['ids'] for r in range(R, R + nsec)):
            s.res = [0x40 | st0, 0x04, 0, C, H, R, N]; s.irq(); return
        for i, r in enumerate(range(R, R + nsec)):
            if op == 0x45: t['data'][r] = bytearray(s.mem(lin + size * i, size))
            else: s.uc.mem_write(lin + size * i, bytes(t['data'].get(r, bytes(size))))
        d['addr'] = (d['addr'] + size * nsec) & 0xFFFF; d['cnt'] = (d['cnt'] - size * nsec) & 0xFFFF
        s.res = [st0, 0, 0, C, H, R + nsec - 1, N]; s.irq()


def mkb(board, defs, cmos10=0x40, spt=18, rate=0):
    global syms
    c = cmos_default(); c[0x10] = cmos10; fix_sums(c)
    keep = syms
    try:
        image, syms = bbuild(board, defs)
        m = RFN(image, syms, c, ram_kb=640, spin_ms=None, settle_ms=None)
        m.cmds = []
        m.boot(0xF0000 + syms['post_setup_hook'])
        m.preformat(spt=spt, rate=rate, boot=BLANK)
    finally:
        syms = keep
    return m


DPT144 = bytes([0xAF, 0x02, 0x25, 0x02, 18, 0x1B, 0xFF, 0x6C, 0xF6, 0x0F, 0x08])
def caller_table(m, **f):
    """a RAM copy of the 1.44 MB table at 0:0522 (where DOS keeps its own) with bytes changed by offset (b3 N, b4 EOT, b5 GPL, b6 DTL, b7 format gap,
    b8 fill), and INT 1Eh pointed at it"""
    t = bytearray(DPT144)
    for k, v in f.items(): t[int(k[1:])] = v
    m.uc.mem_write(0x522, bytes(t)); m.uc.mem_write(0x78, b'\x22\x05\x00\x00')


def rdx(m, cyl, head, sec, n, buf=0x10000):
    r = m.int(0x13, ax=0x0200 | n, cx=cyl << 8 | sec, dx=head << 8, bx=buf & 0xF, es=buf >> 4, max_insn=40_000_000)
    return r['ax'] >> 8


def pat(seed, size): return bytes((i * 7 + seed * 13 + (i >> 8)) & 255 for i in range(size))


def sc_fl01_dmf(board, defs):
    """(a) DMF media (21 x 512 per track) in a drive typed 1.44 MB, detected as 1.44 MB; DOS's table says EOT 21. A read of sectors 19-21 of C1 H1"""
    m = mkb(board, defs, spt=21)
    rdx(m, 0, 0, 1, 1)
    for r in (19, 20, 21): m.trk[(1, 1)]['data'][r] = bytearray(pat(r, 512))
    caller_table(m, b4=21)
    ah = rdx(m, 1, 1, 19, 3)
    same = bytes(m.mem(0x10000, 1536)) == pat(19, 512) + pat(20, 512) + pat(21, 512)
    return ah == 0 and same, f'read C1 H1 S19-21 AH={ah:02X} data {"matches" if same else "differs"}; last command C,H,R,N,EOT,GPL,DTL {[c[2:9] for c in m.cmds[-1:]]}'


def sc_fl01_eot9(board, defs):
    """(c) 1.44 MB media, DOS left EOT 9 in its table (here also a read gap 1Ch and DTL FEh): a direct read of sector 18, then of sectors 10-18 with the gap
    changed to 1Dh between the calls. The FDC gets EOT 18 (max of the table's 9 and the last sector reached), N, GPL and DTL from the table as it is at each call"""
    m = mkb(board, defs)
    rdx(m, 0, 0, 1, 1)
    m.trk[(4, 0)]['data'][18] = bytearray(pat(18, 512))
    caller_table(m, b4=9, b5=0x1C, b6=0xFE)
    n0 = len(m.cmds)
    a1 = rdx(m, 4, 0, 18, 1)
    s1 = bytes(m.mem(0x10000, 512)) == pat(18, 512)
    caller_table(m, b4=9, b5=0x1D, b6=0xFE)
    a2 = rdx(m, 4, 0, 10, 9)
    got = [c[5:9] for c in m.cmds[n0:]]
    want = [(2, 18, 0x1C, 0xFE), (2, 18, 0x1D, 0xFE)]
    return a1 == 0 and s1 and a2 == 0 and got == want, f'sector 18 AH={a1:02X} data {"ok" if s1 else "bad"}; sectors 10-18 AH={a2:02X}; (N, EOT, GPL, DTL) sent {got} want {want}'


def sc_fl01_n3(board, defs):
    """(d) a caller patches the size code to 3: a read of two 1024-byte sectors (C2 H0 S5-6; that track holds nine 1024-byte sectors)"""
    m = mkb(board, defs)
    rdx(m, 0, 0, 1, 1)
    m.trk[(2, 0)] = dict(ids=[(2, 0, r, 3) for r in range(1, 10)], rate=0, data={r: bytearray(pat(r, 1024)) for r in range(1, 10)})
    caller_table(m, b3=3, b4=9)
    m.uc.mem_write(0x10000, bytes(2048))
    ah = rdx(m, 2, 0, 5, 2)
    same = bytes(m.mem(0x10000, 2048)) == pat(5, 1024) + pat(6, 1024)
    return ah == 0 and same, f'read C2 H0 S5-6 (N=3) AH={ah:02X} data {"matches" if same else "differs"}; last command {[c[2:9] for c in m.cmds[-1:]]}'


def sc_fl01_172(board, defs):
    """(e) a 1.72 MB track: 21 sectors formatted on C3 H0 of a 1.44 MB disk (an FDFORMAT style table: EOT 21, format gap 0Ch), written, then sectors 19-21
    read back with DOS's EOT 9 left in the table"""
    m = mkb(board, defs)
    rdx(m, 0, 0, 1, 1)
    caller_table(m, b4=21, b7=0x0C)
    m.uc.mem_write(0x600, b''.join(bytes([3, 0, r, 2]) for r in range(1, 22)))
    f = m.int(0x13, ax=0x0515, cx=3 << 8 | 1, dx=0, bx=0x600, es=0, max_insn=40_000_000)['ax'] >> 8
    data = b''.join(pat(r, 512) for r in range(1, 22))
    m.uc.mem_write(0x20000, data)
    w = m.int(0x13, ax=0x0315, cx=3 << 8 | 1, dx=0, bx=0, es=0x2000, max_insn=40_000_000)['ax'] >> 8
    caller_table(m, b4=9)
    m.uc.mem_write(0x10000, bytes(1536))
    r = rdx(m, 3, 0, 19, 3)
    same = bytes(m.mem(0x10000, 1536)) == data[18 * 512:]
    return f == 0 and w == 0 and r == 0 and same, f'FORMAT 21 AH={f:02X}, WRITE 1-21 AH={w:02X}, read 19-21 (table EOT 9) AH={r:02X} data {"matches" if same else "differs"}'


MEDIA = (('1.44 MB', 0x40, 18, 0, 79), ('720 KB in a 1.44 MB drive', 0x40, 9, 2, 79), ('1.2 MB', 0x20, 15, 0, 79), ('360 KB in a 1.2 MB drive', 0x20, 9, 1, 39),
         ('360 KB', 0x10, 9, 2, 39), ('720 KB', 0x30, 9, 2, 79))
def own_trace(board, defs, cm, spt, rate, maxc, setm):
    """INT 1Eh at Atlas's own table (POST's, or the AH=18h answer): AH of, and every traced port write during, a FORMAT, WRITE, READ and VERIFY of C1 H1
    and a read across two tracks (C2 H0, the last two sectors of head 0 and the first two of head 1)"""
    m = mkb(board, defs, cmos10=cm, spt=spt, rate=rate)
    if (cm, maxc) == (0x20, 39):                     # 360 KB in a 1.2 MB drive: logical cylinder c sits on physical 2c (double step)
        m.trk = {(2 * c, h): dict(ids=[(c, h, r, 2) for r in range(1, spt + 1)], rate=rate, data={r: bytearray(512) for r in range(1, spt + 1)})
                 for c in range(40) for h in range(2)}
    rdx(m, 0, 0, 1, 1)
    if setm:
        r = m.int(0x13, ax=0x1800, cx=maxc << 8 | spt, dx=0, max_insn=4_000_000)
        if r['ax'] >> 8: return ['AH=18h', r['ax'] >> 8], [], []
        m.uc.mem_write(0x78, m.uc.reg_read(UC_X86_REG_DI).to_bytes(2, 'little') + m.uc.reg_read(UC_X86_REG_ES).to_bytes(2, 'little'))
    m.tracing = True; m.trace.clear(); n0 = len(m.cmds)
    m.uc.mem_write(0x600, b''.join(bytes([1, 1, r, 2]) for r in range(1, spt + 1)))
    out = [m.int(0x13, ax=0x0500 | spt, cx=1 << 8 | 1, dx=0x100, bx=0x600, es=0, max_insn=40_000_000)['ax'] >> 8]
    for ah in (3, 2, 4):
        out.append(m.int(0x13, ax=ah << 8 | spt, cx=1 << 8 | 1, dx=0x100, bx=0, es=0x2000, max_insn=40_000_000)['ax'] >> 8)
    out.append(rdx(m, 2, 0, spt - 1, 4))
    return out, list(m.trace), m.cmds[n0:]


def sc_fl01_own(board):
    bad = []; n = 0
    for name, cm, spt, rate, maxc in MEDIA:
        for setm in (False, True):
            a = own_trace(board, (), cm, spt, rate, maxc, setm)
            b = own_trace(board, ('-DM18_NO_FL01',), cm, spt, rate, maxc, setm)
            n += 1
            if a[0] != b[0] or a[1] != b[1] or any(a[0]) or not a[1]:
                bad.append((name, 'AH=18h table' if setm else 'POST table', a[0], b[0], len(a[1]), len(b[1])))
    return not bad, f'{n} medium x table cases: port writes identical, every call AH=00' if not bad else f'differ: {bad}'


for board in BOARDS:
    for nm, fn, red_why in (
            ('(a) DMF media (21 sectors) in a 1.44 MB drive, DOS table EOT 21: sectors 19-21 read', sc_fl01_dmf,
             'M17 refuses a sector past the detected 18: AH=04h'),
            ('(c) DOS left EOT 9: direct reads of sector 18 and 10-18 on 1.44 MB work, EOT sent 18, GPL and DTL from the table as it is at each call',
             sc_fl01_eot9, 'M17 sends GPL 1Bh and DTL FFh whatever the table says'),
            ('(d) size code patched to 3: two 1024-byte sectors read', sc_fl01_n3, 'M17 sends N=2 and a 512-byte DMA count'),
            ('(e) 1.72 MB track: FORMAT of 21 sectors, WRITE, read back of 19-21 with EOT 9', sc_fl01_172, 'M17 refuses AL=21 on 18-sector media: AH=01h')):
        ok, msg = fn(board, ())
        check(f'FL01 [{board}] {nm} (bench FL-01)', ok, msg)
        ok, msg = fn(board, ('-DM18_NO_FL01',))
        RED(f'FL01 [{board}] -- fails with -DM18_NO_FL01 ({red_why})', not ok, msg)
    ok, msg = sc_fl01_own(board)
    check(f"FL01 [{board}] INT 1Eh at Atlas's own table (POST's or AH=18h's): the same port writes as -DM18_NO_FL01 for every standard medium "
          f"(FORMAT, WRITE, READ, VERIFY, a two-track read)", ok, msg)

# ---------------------------------------------------------------- FL07
class RF7(RFN):
    """RFN, also keeping every command opcode sent with the data rate at that moment in s.ops"""
    def run(s, c):
        s.ops.append((c[0], s.rate))
        return super().run(c)


IBM90 = {'1.44 MB': 0x17, '720 KB in a 1.44 MB drive': 0x97, '1.2 MB': 0x15, '360 KB in a 1.2 MB drive': 0x74, '360 KB': 0x93, '720 KB': 0x97}
IBM8F = {0x40: 0x07, 0x20: 0x07, 0x10: 0x04, 0x30: 0x05, 0x41: 0x47, 0x24: 0x77, 0x13: 0x54}


def mk7(board, defs, cm, spt, rate, maxc=79):
    global syms
    c = cmos_default(); c[0x10] = cm; fix_sums(c)
    keep = syms
    try:
        image, syms = bbuild(board, defs)
        m = RF7(image, syms, c, ram_kb=640, spin_ms=None, settle_ms=None)
        m.cmds = []; m.ops = []
        m.boot(0xF0000 + syms['post_setup_hook'])
        m.preformat(spt=spt, rate=rate, boot=BLANK)
    finally:
        syms = keep
    if (cm & 0xF0, maxc) == (0x20, 39):              # 360 KB in a 1.2 MB drive: logical cylinder c sits on physical 2c (double step)
        m.trk = {(2 * c, h): dict(ids=[(c, h, r, 2) for r in range(1, spt + 1)], rate=rate, data={r: bytearray(512) for r in range(1, spt + 1)})
                 for c in range(40) for h in range(2)}
    return m


def sc_fl07_drivparm(board, defs):
    """DOS 3.3 DRIVPARM /I on a 720 KB disk in a 1.44 MB drive: 93h written to 40:90 before each INT 13h. The read must run at 250 kbit/s on the
    caller's state (no READ ID probe) and 40:90 must hold a valid IBM state afterwards (established, 250 kbit/s, state 3 or 7)"""
    m = mk7(board, defs, 0x40, 9, 2)
    m.trk[(5, 1)]['data'][9] = bytearray(pat(9, 512))
    out = []
    for cyl, head, sec in ((0, 0, 1), (5, 1, 9)):
        m.uc.mem_write(0x490, b'\x93')
        n0 = len(m.ops)
        ah = rdx(m, cyl, head, sec, 1)
        ops = m.ops[n0:]
        out.append((ah, [hex(o) for o, r in ops if o == 0x4A], [r for o, r in ops if o == 0x46], m.mem(0x490, 1)[0]))
    same = bytes(m.mem(0x10000, 512)) == pat(9, 512)
    ok = same and all(ah == 0 and not rid and rates == [2] and b90 in (0x93, 0x97) for ah, rid, rates, b90 in out)
    return ok, '; '.join(f'read AH={ah:02X} READ IDs {rid} READ DATA rates {rates} 40:90 after={b90:02X}' for ah, rid, rates, b90 in out) + \
        f'; data {"matches" if same else "differs"}'


def sc_fl07_state(board, defs):
    """after a normal first read of each standard medium: 40:90 the IBM state, 40:8B bits 7-6 the rate, 40:8F the drive bits of both drives"""
    bad = []
    for name, cm, spt, rate, maxc in MEDIA:
        m = mk7(board, defs, cm, spt, rate, maxc)
        ah = rdx(m, 0, 0, 1, 1)
        b90, b8b, b8f = m.mem(0x490, 1)[0], m.mem(0x48B, 1)[0], m.mem(0x48F, 1)[0]
        if ah or b90 != IBM90[name] or b8b & 0xC0 != rate << 6 or b8f != IBM8F[cm]:
            bad.append(f'{name}: AH={ah:02X} 40:90={b90:02X} (want {IBM90[name]:02X}) 40:8B={b8b:02X} 40:8F={b8f:02X} (want {IBM8F[cm]:02X})')
    for cm in (0x41, 0x24, 0x13):                    # two drives: 40:8F carries drive B in the high nibble
        m = mk7(board, defs, cm, 18, 0)
        if m.mem(0x48F, 1)[0] != IBM8F[cm]: bad.append(f'CMOS 10h={cm:02X}: 40:8F={m.mem(0x48F, 1)[0]:02X} want {IBM8F[cm]:02X}')
    return not bad, f'{len(MEDIA)} media and 3 drive pairs as wanted' if not bad else '; '.join(bad)


def fl07_trace(board, defs, cm, spt, rate, maxc):
    m = mk7(board, defs, cm, spt, rate, maxc)
    m.tracing = True; m.trace.clear()
    out = [rdx(m, 0, 0, 1, 1), rdx(m, 1, 1, 2, 3), m.int(0x13, ax=0x0000, dx=0, max_insn=4_000_000)['ax'] >> 8, rdx(m, maxc, 0, spt, 1)]
    return out, list(m.trace), m.ops


def sc_fl07_ctl(board):
    bad = []; n = 0
    for name, cm, spt, rate, maxc in MEDIA:
        a = fl07_trace(board, (), cm, spt, rate, maxc)
        b = fl07_trace(board, ('-DM18_NO_FL07',), cm, spt, rate, maxc)
        n += 1
        if a != b or any(a[0]) or not a[1]: bad.append((name, a[0], b[0], len(a[1]), len(b[1])))
        for setm in (False, True):
            a = own_trace(board, (), cm, spt, rate, maxc, setm)
            b = own_trace(board, ('-DM18_NO_FL07',), cm, spt, rate, maxc, setm)
            n += 1
            if a[0] != b[0] or a[1] != b[1] or any(a[0]) or not a[1]:
                bad.append((name, 'AH=18h table' if setm else 'POST table', a[0], b[0], len(a[1]), len(b[1])))
    return not bad, f'{n} cases: port writes and commands identical, every call AH=00' if not bad else f'differ: {bad}'


for board in BOARDS:
    ok, msg = sc_fl07_drivparm(board, ())
    check(f'FL07 [{board}] DRIVPARM /I: 93h in 40:90 before each read of a 720 KB disk in a 1.44 MB drive: 250 kbit/s, no probe, 40:90 a valid IBM state after (bench FL-07)', ok, msg)
    ok, msg = sc_fl07_drivparm(board, ('-DM18_NO_FL07',))
    RED(f'FL07 [{board}] -- fails with -DM18_NO_FL07 (M17 reads 93h as its own index 3: 360 KB in 1.2 MB, 300 kbit/s, double step)', not ok, msg)
    ok, msg = sc_fl07_state(board, ())
    check(f'FL07 [{board}] after a read of each standard medium 40:90 holds the IBM state, 40:8B the rate, 40:8F both drives\' bits', ok, msg)
    ok, msg = sc_fl07_state(board, ('-DM18_NO_FL07',))
    RED(f'FL07 [{board}] -- fails with -DM18_NO_FL07 (M17 keeps its fd_media index in 40:90 bits 2-0 and never sets 40:8F)', not ok, msg)
    ok, msg = sc_fl07_ctl(board)
    check(f'FL07 [{board}] control, nothing written to 40:90: the same port writes and FDC commands as -DM18_NO_FL07 for every standard medium '
          f'(detection, reads, AH=00h, the last cylinder; FORMAT, WRITE, READ, VERIFY with POST\'s and AH=18h\'s table)', ok, msg)

print(f'{fails} failures')
sys.exit(1 if fails else 0)
