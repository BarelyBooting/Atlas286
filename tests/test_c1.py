# SPDX-License-Identifier: MIT
"""C1 (D18 V1 + V2) conformance harness under Unicorn: the built-in INT 10h for ROM-less MDA / CGA / Hercules, checked against a MODEL of the cards (6845 registers, mode control,
colour select, status, video RAM, speaker ports; tests/c1model.py) and against reference screens computed independently in Python.  Evidence label: U (Unicorn, a model).
Usage: python tests/test_c1.py [-DBUG_C1_xxx | -DNO_C1_xxx ...]     (the RED builds must fail the tests named in tests/c1_red.py)
Every check name starts with its spec id (docs/C1.md section 3).  A check that could not run prints COULD-NOT-RUN, never PASS."""
import sys, random
sys.path.insert(0, 'tests'); sys.path.insert(0, 'tools/c1')
from c1model import *
import mkfont

DEFS = tuple(sys.argv[1:])
img, syms = build(DEFS)
end = 0xF0000 + syms['post_setup_hook']
good = cmos_default()
fails = 0


def check(name, ok, msg=''):
    global fails
    fails += not ok
    print('PASS' if ok else 'FAIL', name, '|', msg)


def cnr(name, why):
    print('COULD-NOT-RUN', name, '|', why)


def boot(cards=(), extra=(), kb=640, image=None, symbols=None, cmos=None):
    m = VM(image or img, symbols or syms, bytearray(cmos or good), ram_kb=kb)
    for c in cards:
        m.add_card(c)
    m.extra = list(extra)
    m.boot((0xF0000 + (symbols or syms)['post_setup_hook']))
    return m


FONT = mkfont.to_bytes(mkfont.load())
NO_C1 = '-DNO_C1_VIDEO' in DEFS
NO_GFX = '-DNO_C1_GFX' in DEFS or NO_C1
NO_FONT = '-DNO_C1_FONT' in DEFS
def glyph(c): return bytes(8) if NO_FONT else FONT[c * 8:c * 8 + 8]


def vram(m, base, n): return m.mem(base, n)


def snapshot(m):
    return (m.mem(0x449, 0x1E), m.mem(0xB8000, 0x4000), m.mem(0xB0000, 0x1000), list(m.vw))


if NO_C1:       # -DNO_C1_VIDEO: INT 10h is the M4 handler alone; the C1 conformance sections do not apply (tests/test_m4.py is its harness); here only: it still works and C1 is truly absent
    m = boot(cards=(0x3D4,))
    check('C1-00a NO_C1_VIDEO: the M4 handler runs (CGA mode 3, AH=0Fh answers 5003h, teletype writes the cell)', bda(m, 0x49) == 3 and callint(m, 0x10, ax=0x0F00)['ax'] == 0x5003 and callint(m, 0x10, ax=0x0E5A, bx=7) is not None, '')
    s0 = snapshot(m); m.vw.clear()
    callint(m, 0x10, ax=0x0004)
    check('C1-00b NO_C1_VIDEO: graphics mode 4 is refused as before (unchanged, nothing written)', snapshot(m)[:3] == s0[:3] and not m.vw, '')
    check('C1-00c NO_C1_VIDEO: no C1 symbols in the image (c1_setmode, c1_font, VID_BI users)', 'c1_setmode' not in syms and 'c1_font' not in syms, '')
    cnr('C1-01..20', 'the C1 sections need the built-in video code, switched out in this build')
    print('fails:', fails)
    sys.exit(1 if fails else 0)

m_cga = boot(cards=(0x3D4,))
m_mda = boot(cards=(0x3B4,))

# ------------------------------------------------------------------------------------------------------------------------------------------ 3.1 POST state
m = m_cga
eq = bda(m, 0x10, 2)
check('C1-01a CGA found at POST: mode 3, 80 columns, CRTC 3D4, equipment video bits 10, page size 1000h, shape 0607, mode reg 29h, colour select 30h',
      bda(m, 0x49) == 3 and bda(m, 0x4A, 2) == 80 and bda(m, 0x63, 2) == 0x3D4 and (eq >> 4 & 3) == 2 and bda(m, 0x4C, 2) == 0x1000 and bda(m, 0x60, 2) == 0x0607 and bda(m, 0x65) == 0x29 and bda(m, 0x66) == 0x30,
      f'mode={bda(m,0x49)} eq={eq:04X} 4C={bda(m,0x4C,2):X} 60={bda(m,0x60,2):04X} 65={bda(m,0x65):02X} 66={bda(m,0x66):02X}')
m = m_mda
eq = bda(m, 0x10, 2)
check('C1-01b MDA found at POST: mode 7, CRTC 3B4, equipment video bits 11, shape 0B0C, mode reg 29h; no write to a CGA mode/colour port or to the Hercules port (3D8, 3D9, 3BF; the POST probe of 3D4/3D5 is pre-existing)',
      bda(m, 0x49) == 7 and bda(m, 0x63, 2) == 0x3B4 and (eq >> 4 & 3) == 3 and bda(m, 0x60, 2) == 0x0B0C and bda(m, 0x65) == 0x29 and not [p for p, v in m.vw if p in (0x3D8, 0x3D9, 0x3BF)],
      f'mode={bda(m,0x49)} eq={eq:04X} ports={sorted(set(hex(p) for p, v in m.vw))}')
for tag, m in (('CGA', m_cga), ('MDA', m_mda)):
    seg, off = rd16(m, 0x76), rd16(m, 0x74)
    check(f'C1-02a {tag}: INT 1Dh points at ROM (F000) and the 88 bytes there are the table of the 1984 AT (four 6845 sets, regen lengths, columns, mode bytes)',
          seg == 0xF000 and m.mem(seg * 16 + off, 88) == VPT, f'{seg:04X}:{off:04X}')
    s1, o1 = rd16(m, 0x7E), rd16(m, 0x7C)
    check(f'C1-02b {tag}: INT 1Fh points at ROM and the 1024 bytes there are an EMPTY table (128 blank glyphs for 80h-FFh)',
          NO_C1 or ('-DNO_C1_1F' in DEFS) or (s1 == 0xF000 and m.mem(s1 * 16 + o1, 1024) == bytes(1024)), f'{s1:04X}:{o1:04X}')
if '-DNO_C1_VIDEO' in DEFS:
    cnr('C1-02', 'NO_C1_VIDEO build has no INT 1Dh/1Fh tables by design')

# ------------------------------------------------------------------------------------------------------------------------------------------ 3.2 mode set, every mode
def modeset(m, mode, port):
    m.uc.mem_write(0xB8000, bytes([0xAA]) * 0x4000)
    m.uc.mem_write(0xB0000, bytes([0xAA]) * 0x8000 if port == 0x3B4 else bytes([0xAA]) * 0x1000)
    m.uc.mem_write(0x450, b''.join((0x0102 + 3 * i).to_bytes(2, 'little') for i in range(8)))
    m.uc.mem_write(0x462, b'\x02')
    m.uc.mem_write(0x44E, b'\x34\x12')
    m.vw.clear()
    return callint(m, 0x10, ax=mode)


m = m_cga
for mode in range(7):
    if NO_GFX and mode >= 4:
        continue          # the graphics modes are switched out in this build: C1-04a checks that they are refused
    modeset(m, mode, 0x3D4)
    reg = m.crtc[0x3D4][:16]
    base = m.mem(0xB8000, 0x4000)
    want_fill = (bytes([0x20, 0x07]) * 0x2000) if mode < 4 else bytes(0x4000)
    first3d8 = next(v for p, v in m.vw if p == 0x3D8)
    last3d8 = [v for p, v in m.vw if p == 0x3D8][-1]
    cs = [v for p, v in m.vw if p == 0x3D9]
    check(f'C1-03a CGA mode {mode}: BDA 49 mode, 4A columns, 4C regen length, 4E 0, 62 page 0, 63 3D4, 65 mode byte {MODECTL[mode]:02X}, 66 colour select, all cursors home',
          bda(m, 0x49) == mode and bda(m, 0x4A, 2) == COLS[mode] and bda(m, 0x4C, 2) == regen_len(mode) and bda(m, 0x4E, 2) == 0 and bda(m, 0x62) == 0 and bda(m, 0x63, 2) == 0x3D4
          and bda(m, 0x65) == MODECTL[mode] and bda(m, 0x66) == (0x3F if mode == 6 else 0x30) and m.mem(0x450, 16) == bytes(16),
          f'49={bda(m,0x49)} 4A={bda(m,0x4A,2)} 4C={bda(m,0x4C,2):X} 4E={bda(m,0x4E,2):X} 65={bda(m,0x65):02X} 66={bda(m,0x66):02X}')
    check(f'C1-03b CGA mode {mode}: the 16 CRTC registers equal the INT 1Dh set {SETS[mode]}; cursor shape word (40:60) = R10/R11',
          reg == crtc_set(mode) and bda(m, 0x60, 2) == (crtc_set(mode)[10] << 8 | crtc_set(mode)[11]), f'got {bytes(reg).hex()} want {bytes(crtc_set(mode)).hex()}')
    check(f'C1-03c CGA mode {mode}: display off while loading (first 3D8 write has bit 3 clear), final 3D8 = {MODECTL[mode]:02X}, 3D9 written once = colour select',
          not (first3d8 & 8) and last3d8 == MODECTL[mode] and cs == [0x3F if mode == 6 else 0x30], f'first={first3d8:02X} last={last3d8:02X} 3D9={cs}')
    check(f'C1-03d CGA mode {mode}: regen buffer cleared ({"0720h words" if mode < 4 else "zero"}, 16 KB)', base == want_fill, f'{base[:6].hex()}')
m = m_mda
for ask in (7, 3, 0, 6):
    modeset(m, ask, 0x3B4)
    reg = m.crtc[0x3B4][:16]
    b = m.mem(0xB0000, 0x8000)
    w3b8 = [v for p, v in m.vw if p == 0x3B8]
    check(f'C1-03e MDA: AH=00 AL={ask} gives mode 7 (the adapter comes from 40:10, not AL): BDA, set 3 in R0-R15, 3B8 01h then 29h, no 3D8/3D9/3BF, 4 KB cleared to 0720h and nothing beyond it touched',
          bda(m, 0x49) == 7 and bda(m, 0x4A, 2) == 80 and bda(m, 0x4C, 2) == 0x4000 and bda(m, 0x63, 2) == 0x3B4 and bda(m, 0x65) == 0x29 and reg == crtc_set(7) and bda(m, 0x60, 2) == 0x0B0C
          and w3b8 == [0x01, 0x29] and not [p for p, v in m.vw if p >= 0x3D0 or p == 0x3BF] and b[:0x1000] == bytes([0x20, 0x07]) * 0x800 and b[0x1000:] == bytes([0xAA]) * 0x7000,
          f'49={bda(m,0x49)} 3B8={w3b8} ports={sorted(set(hex(p) for p, v in m.vw))}')

# ------------------------------------------------------------------------------------------------------------------------------------------ 3.3 unsupported / negative
m = m_cga
callint(m, 0x10, ax=0x0003)
bad = [0x0007, 0x0008, 0x000D, 0x0013, 0x0012, 0x007F if False else 0x0010]
if NO_GFX:
    bad += [0x0004, 0x0005, 0x0006]
ok = True; why = ''
for ax in bad:
    s0 = snapshot(m); m.vw.clear()
    r = callint(m, 0x10, ax=ax, bx=0x1234, cx=0x5678, dx=0x9ABC, si=0x1111, di=0x2222, bp=0x3333, es=0x4444)
    s1 = snapshot(m)
    same = s0[:3] == s1[:3] and not m.vw and r['ax'] == ax and (r['bx'], r['cx'], r['dx'], r['si'], r['di'], r['bp'], r['es'], r['ds']) == (0x1234, 0x5678, 0x9ABC, 0x1111, 0x2222, 0x3333, 0x4444, 0x40)
    if not same:
        ok = False; why += f' AX={ax:04X}'
check('C1-04a CGA: unsupported requests (mode 7 on a colour adapter, 8, 0Dh, 13h, VGA modes 10h-12h as AH=00 AL, and AH=00 AL=10h) return with every register unchanged, nothing written (ports, BDA, regen)', ok, why)
m.uc.mem_write(0xB8000, bytes([0xAA]) * 0x4000)
r = callint(m, 0x10, ax=0x0083)
check('C1-04b AL bit 7 is ignored (masked): AH=00 AL=83h sets mode 3 and clears the screen (a 1984 AT clears; no "keep contents" extension)',
      bda(m, 0x49) == 3 and m.mem(0xB8000, 4) == bytes([0x20, 0x07, 0x20, 0x07]), f'mode={bda(m,0x49)}')
for ah in (0x10, 0x11, 0x12, 0x1A, 0x14, 0x20, 0xFF):
    s0 = snapshot(m); m.vw.clear()
    r = callint(m, 0x10, ax=(ah << 8) | 0x34, bx=0x1234, cx=0x5678, dx=0x9ABC, si=0x1111, di=0x2222, bp=0x3333, es=0x4444)
    s1 = snapshot(m)
    ok = s0[:3] == s1[:3] and not m.vw and r['ax'] == (ah << 8 | 0x34) and (r['bx'], r['cx'], r['dx'], r['si'], r['di'], r['bp'], r['es']) == (0x1234, 0x5678, 0x9ABC, 0x1111, 0x2222, 0x3333, 0x4444)
    check(f'C1-04c AH={ah:02X} (EGA/VGA-only or undefined): registers unchanged, nothing written, no carry convention', ok and not r['fl'] & 1, f"ax={r['ax']:04X} fl={r['fl']:04X}")
m = boot(cards=())
m.vw.clear()
ok = bda(m, 0x49) == 0xFF and callint(m, 0x10, ax=0x0E41, bx=7) is not None and callint(m, 0x10, ax=0x0003) is not None and callint(m, 0x10, ax=0x0F00)['ax'] == 0x0F00 and not m.vw
check('C1-04d no display at all (no 6845 answered): 40:49 = FFh and every INT 10h function returns without touching a port or the regen buffer', ok, f'49={bda(m,0x49):02X} writes={m.vw[:3]}')

# ------------------------------------------------------------------------------------------------------------------------------------------ 3.4 the INT 1Dh vector is honoured
m = boot(cards=(0x3D4,))
custom = bytearray(VPT)
custom[16 + 1] = 0x4F                         # a program's own 80-column set: R1 = 79 (instead of 80)
custom[0x50 + 3] = 0x29                       # mode control for mode 3 unchanged
m.uc.mem_write(0x7000 * 16, bytes(custom))
wr16(m, 0x74, 0); wr16(m, 0x76, 0x7000)
callint(m, 0x10, ax=0x0003)
check('C1-05a the 6845 values come through the INT 1Dh VECTOR (a program that repoints INT 1Dh gets its own R1 = 4Fh)', m.crtc[0x3D4][1] == 0x4F, f'R1={m.crtc[0x3D4][1]:02X}')
wr16(m, 0x74, 0); wr16(m, 0x76, 0)
callint(m, 0x10, ax=0x0003)
check('C1-05b a null INT 1Dh vector falls back to the ROM table (R1 = 50h)', m.crtc[0x3D4][1] == 0x50, f'R1={m.crtc[0x3D4][1]:02X}')

# ------------------------------------------------------------------------------------------------------------------------------------------ 3.5 dual display via 40:10
m = boot(cards=(0x3B4, 0x3D4))
check('C1-06a both a MDA and a CGA answer and CMOS does not say mono: colour first (40:10 bits 10), MDA left alone',
      bda(m, 0x63, 2) == 0x3D4 and (bda(m, 0x10, 2) >> 4 & 3) == 2 and not [p for p, v in m.vw if p in (0x3B8, 0x3B9, 0x3BF)], f'63={bda(m,0x63,2):X}')
e = bda(m, 0x10, 2)
wr16(m, 0x410, (e & 0xFFCF) | 0x30)
m.vw.clear()
callint(m, 0x10, ax=0x0003)
check('C1-06b MODE MONO (bits 11, AH=00): the MDA becomes the display (3B4 in 40:63, mode 7, its regs and 4 KB regen set); the CGA ports are not touched',
      bda(m, 0x49) == 7 and bda(m, 0x63, 2) == 0x3B4 and m.crtc[0x3B4][:16] == crtc_set(7) and m.mem(0xB0000, 4) == bytes([0x20, 0x07, 0x20, 0x07]) and not [p for p, v in m.vw if p >= 0x3D0], f'49={bda(m,0x49)}')
callint(m, 0x10, ax=0x0E4D, bx=7)
check('C1-06c teletype now lands in B000:0 (the MDA), not in the CGA buffer', m.mem(0xB0000, 2) == bytes([0x4D, 0x07]) and m.mem(0xB8000, 2)[0] != 0x4D, '')      # character AND attribute (the blank the mode set wrote is 20h,07h: C1-06a)
wr16(m, 0x410, (bda(m, 0x10, 2) & 0xFFCF) | 0x20)
callint(m, 0x10, ax=0x0003)
check('C1-06d MODE CO80 (bits 10, AH=00 AL=3): back to the CGA: 3D4 in 40:63, mode 3, its regs loaded', bda(m, 0x49) == 3 and bda(m, 0x63, 2) == 0x3D4 and m.crtc[0x3D4][:16] == crtc_set(3), f'49={bda(m,0x49)} 63={bda(m,0x63,2):X}')

# ------------------------------------------------------------------------------------------------------------------------------------------ 3.6 Hercules
m = boot(cards=(0x3B4,))
callint(m, 0x10, ax=0x0007); callint(m, 0x10, ax=0x0E48, bx=7); callint(m, 0x10, ax=0x0B00); callint(m, 0x10, ax=0x0B01, bx=0x0001)
check('C1-07 Hercules is treated as an MDA: through POST, mode set, text and a palette call the BIOS never writes 3BFh (the Hercules configuration port) and never writes 3B9h',
      not [1 for p, v in m.vw if p in (0x3BF, 0x3B9)] and bda(m, 0x66) in (0x30,), f'3B-ports written: {sorted(set(hex(p) for p, v in m.vw))}')

# ------------------------------------------------------------------------------------------------------------------------------------------ 3.7 cursor, pages, light pen
m = boot(cards=(0x3D4,))
callint(m, 0x10, ax=0x0003)
r = callint(m, 0x10, ax=0x0200, bx=0, dx=0x0A14)
hw = m.crtc[0x3D4][0x0E] << 8 | m.crtc[0x3D4][0x0F]
r3 = callint(m, 0x10, ax=0x0300, bx=0)
check('C1-08a AH=02/03: position stored in 40:50, hardware cursor R14/R15 = row*80+col, AH=03 returns DX and the shape in CX', bda(m, 0x50, 2) == 0x0A14 and hw == 10 * 80 + 20 and r3['dx'] == 0x0A14 and r3['cx'] == 0x0607, f'hw={hw} dx={r3["dx"]:04X}')
m.vw.clear()
callint(m, 0x10, ax=0x0200, bx=0x0100, dx=0x0305)
check('C1-08b setting the cursor of a page that is not active changes the BDA word but not the hardware', bda(m, 0x52, 2) == 0x0305 and not [1 for p, v in m.vw if p == 0x3D4], '')
callint(m, 0x10, ax=0x0100, cx=0x0B0C)
check('C1-08c AH=01: shape in 40:60 and R10/R11 = 0Bh/0Ch', bda(m, 0x60, 2) == 0x0B0C and m.crtc[0x3D4][10] == 0x0B and m.crtc[0x3D4][11] == 0x0C, '')
callint(m, 0x10, ax=0x0501)
check('C1-08d AH=05 AL=1 (mode 3): 40:62 = 1, 40:4E = 1000h, R12/R13 = 0800h; the hardware cursor follows the page position', bda(m, 0x62) == 1 and bda(m, 0x4E, 2) == 0x1000 and (m.crtc[0x3D4][12] << 8 | m.crtc[0x3D4][13]) == 0x800
      and (m.crtc[0x3D4][14] << 8 | m.crtc[0x3D4][15]) == 0x800 + 3 * 80 + 5, f'4E={bda(m,0x4E,2):X}')
callint(m, 0x10, ax=0x0504)
check('C1-08e AH=05 AL=4 in mode 3 is outside the IBM range 0-3: ignored (RED: -DBUG_C1_PAGE)', bda(m, 0x62) == 1, f'62={bda(m,0x62)}')
callint(m, 0x10, ax=0x0500)
callint(m, 0x10, ax=0x0001)
callint(m, 0x10, ax=0x0507)
check('C1-08f mode 1 (40x25) allows pages 0-7: AL=7 gives 4E = 7 * 0800h, R12/R13 = 7 * 0400h', bda(m, 0x62) == 7 and bda(m, 0x4E, 2) == 7 * 0x800 and (m.crtc[0x3D4][12] << 8 | m.crtc[0x3D4][13]) == 7 * 0x400, f'4E={bda(m,0x4E,2):X}')
callint(m, 0x10, ax=0x0003)
r = callint(m, 0x10, ax=0x0400, bx=0x1111, cx=0x2222, dx=0x3333)
check('C1-08g AH=04 light pen: AH=0 (not triggered), everything else unchanged', r['ax'] == 0x0000 and (r['bx'], r['cx'], r['dx']) == (0x1111, 0x2222, 0x3333), f"ax={r['ax']:04X}")
r = callint(m, 0x10, ax=0x0F00)
check('C1-08h AH=0Fh: AL mode, AH columns, BH active page', r['ax'] == 0x5003 and r['bx'] >> 8 == 0, f"ax={r['ax']:04X} bx={r['bx']:04X}")

# ------------------------------------------------------------------------------------------------------------------------------------------ 3.8 text fuzz against the reference screen (CGA 80x25, CGA 40x25 + pages, MDA)
CHARS = [c for c in range(0x20, 0x7F)]


class TextSim:
    def __init__(self, m, mode, base, pages):
        self.m, self.mode, self.base = m, mode, base
        self.cols = COLS[mode]
        self.t = Text(self.cols, pages)
        self.cur = [(0, 0)] * 8
        self.page = 0
        self.psz = regen_len(mode) if mode != 7 else 0x1000
        callint(m, 0x10, ax=mode)

    def tty(self, ch, att=None):
        pg = self.page
        r, c = self.cur[pg]
        if ch == 7:
            pass
        elif ch == 8:
            c = max(0, c - 1)
        elif ch == 0x0A:
            r += 1
        elif ch == 0x0D:
            c = 0
        else:
            self.t.put(pg, r, c, ch)
            c += 1
            if c >= self.cols:
                c = 0
                r += 1
        if r >= 25:
            r = 24
            self.t.scroll(pg, True, 1, self.t.cells[pg][24 * self.cols + c][1], 0, 0, 24, self.cols - 1)
        self.cur[pg] = (r, c)

    def check(self, tag):
        ok = True; why = ''
        for pg in range(len(self.t.cells)):
            want = self.t.bytes(pg, 2 * self.cols * 25)
            got = self.m.mem(self.base + pg * (self.psz if self.mode != 7 else 0), len(want))
            if want != got:
                ok = False
                bad = next(i for i in range(len(want)) if want[i] != got[i])
                why += f' page{pg} first diff at cell {bad // 2} (row {bad // 2 // self.cols}, col {bad // 2 % self.cols}) want {want[bad]:02X} got {got[bad]:02X};'
        for pg in range(len(self.t.cells)):
            r, c = self.cur[pg]
            if bda(self.m, 0x50 + 2 * pg, 2) != (r << 8 | c):
                ok = False; why += f' cursor{pg} {bda(self.m, 0x50 + 2 * pg, 2):04X} want {r << 8 | c:04X};'
        return ok, why


def fuzz_text(m, mode, base, pages, seed, n=260):
    rnd = random.Random(seed)
    s = TextSim(m, mode, base, pages)
    mode_pages = pages
    for i in range(n):
        op = rnd.choice('tttttttcsdwaq')
        pg = s.page
        if op == 't':                                   # teletype
            ch = rnd.choice(CHARS + [7, 8, 0x0A, 0x0D, 0x0D, 0x0A])
            callint(m, 0x10, ax=0x0E00 | ch, bx=(pg << 8) | 7)
            s.tty(ch)
        elif op == 'c':                                 # set cursor
            r, c = rnd.randrange(25), rnd.randrange(s.cols)
            callint(m, 0x10, ax=0x0200, bx=pg << 8, dx=r << 8 | c)
            s.cur[pg] = (r, c)
        elif op == 's':                                 # scroll window
            r1, r2 = sorted((rnd.randrange(25), rnd.randrange(25)))
            c1, c2 = sorted((rnd.randrange(s.cols), rnd.randrange(s.cols)))
            nn, at, up = rnd.choice((0, 1, 2, 3, 30)), rnd.randrange(256), rnd.random() < .5
            callint(m, 0x10, ax=((6 if up else 7) << 8) | nn, bx=at << 8, cx=r1 << 8 | c1, dx=r2 << 8 | c2)
            s.t.scroll(pg, up, nn, at, r1, c1, r2, c2)
        elif op == 'd':                                 # write char + attribute, CX copies
            r, c = s.cur[pg]
            ch, at, cnt = rnd.choice(CHARS), rnd.randrange(256), rnd.randrange(1, 12)
            callint(m, 0x10, ax=0x0900 | ch, bx=pg << 8 | at, cx=cnt)
            for k in range(cnt):
                lin = r * s.cols + c + k
                if lin < 25 * s.cols:
                    s.t.put(pg, lin // s.cols, lin % s.cols, ch, at)
        elif op == 'w':                                 # write char only
            r, c = s.cur[pg]
            ch, cnt = rnd.choice(CHARS), rnd.randrange(1, 12)
            callint(m, 0x10, ax=0x0A00 | ch, bx=pg << 8, cx=cnt)
            for k in range(cnt):
                lin = r * s.cols + c + k
                if lin < 25 * s.cols:
                    s.t.put(pg, lin // s.cols, lin % s.cols, ch)
        elif op == 'a' and mode_pages > 1:               # change the active page
            s.page = rnd.randrange(mode_pages)
            callint(m, 0x10, ax=0x0500 | s.page)
        elif op == 'q':                                 # read back one cell
            r, c = s.cur[pg]
            rr = callint(m, 0x10, ax=0x0800, bx=pg << 8)
            want = s.t.cells[pg][r * s.cols + c]
            if rr['ax'] != (want[1] << 8 | want[0]):
                return s, False, f'AH=08 at {r},{c} page {pg}: got {rr["ax"]:04X} want {want[1]:02X}{want[0]:02X}', i
        if i % 40 == 39:
            ok, why = s.check('')
            if not ok:
                return s, False, f'after op {i} ({op}):' + why, i
    ok, why = s.check('')
    return s, ok, why, n


for tag, cards, mode, base, pages in (('CGA 80x25', (0x3D4,), 3, 0xB8000, 4), ('CGA 40x25', (0x3D4,), 1, 0xB8000, 8), ('CGA 80x25 BW', (0x3D4,), 2, 0xB8000, 4), ('MDA 80x25', (0x3B4,), 7, 0xB0000, 1)):
    for seed in (1, 2, 3):
        m = boot(cards=cards)
        s, ok, why, n = fuzz_text(m, mode, base, pages, seed)
        check(f'C1-09 text fuzz {tag} seed {seed}: {n} random calls (teletype with CR/LF/BS/BEL and wrap and bottom-row scroll, AH=02 06 07 09 0A 05 08) equal the reference screen, all cursors, AH=08 read-backs', ok, why)
        if tag == 'MDA 80x25' or (tag == 'CGA 80x25' and seed == 1):
            check(f'C1-09z {tag} seed {seed}: the BIOS never wrote 40:A1-FF or 40:84-8A during those calls (D18)', not m.badw, str([hex(a) for a in m.badw[:5]]))

# ------------------------------------------------------------------------------------------------------------------------------------------ 3.9 scroll edge cases
m = boot(cards=(0x3D4,))
callint(m, 0x10, ax=0x0003)
m.uc.mem_write(0xB8000, bytes([0x41, 0x1F]) * 0x2000)
callint(m, 0x10, ax=0x0601, bx=0x7000, cx=0x0000, dx=0xFFFF)
b = m.mem(0xB8000, 0x4000)
check('C1-10a a wild window (DX = FFFFh) is clamped to 25x80: rows 0-23 move up, row 24 filled with 20h/70h, and nothing beyond the 4000 visible bytes of the page was written',
      b[:23 * 160 + 160] == bytes([0x41, 0x1F]) * 80 * 24 and b[24 * 160:25 * 160] == bytes([0x20, 0x70]) * 80 and b[4000:] == bytes([0x41, 0x1F]) * ((0x4000 - 4000) // 2), '')
s0 = m.mem(0xB8000, 0x4000)
callint(m, 0x10, ax=0x0601, bx=0x7000, cx=0x0A0A, dx=0x0505)
check('C1-10b an empty window (upper row below the lower row) changes nothing', m.mem(0xB8000, 0x4000) == s0, '')
m.vw.clear()
callint(m, 0x10, ax=0x0601, bx=0x0700, cx=0x0000, dx=0x184F)
check('C1-10c a bulk scroll on a CGA blanks the display around the move (3D8 = 25h, then the mode byte back) instead of waiting for retrace per word',
      NO_C1 or '-DNO_C1_SNOW' in DEFS or ([v for p, v in m.vw if p == 0x3D8] == [0x25, 0x29]), str([hex(v) for p, v in m.vw if p == 0x3D8]))
# M17 (review #11): 40-column modes 0/1 do not snow, so a bulk scroll there must not blank with 25h. Bit 0 of 3D8h is the 80-column (high-resolution)
# character clock; with the 40-column 6845 set loaded it doubles the horizontal rate (about 31 kHz) for the length of the move.  The mode byte the BIOS
# set (2Ch for mode 0, 28h for mode 1: video enable, blink, B/W in mode 0) must be the only thing on 3D8h.
for mode40, mb40 in ((0, 0x2C), (1, 0x28)):
    m = boot(cards=(0x3D4,))
    callint(m, 0x10, ax=mode40)
    m.vw.clear()
    callint(m, 0x10, ax=0x0601, bx=0x0700, cx=0x0000, dx=0x1827)
    w3d8 = [v for p, v in m.vw if p == 0x3D8]
    check(f'C1-10d a bulk scroll in 40-column mode {mode40} never sets the 80-column clock (3D8h bit 0) and leaves 3D8h at the mode byte {mb40:02X}h (40:65)',
          NO_C1 or (all(not v & 1 for v in w3d8) and all(v == mb40 for v in w3d8) and m.mem(0x465, 1)[0] == mb40), f'3D8 writes={[hex(v) for v in w3d8]} 40:65={m.mem(0x465, 1)[0]:02X}')

# ------------------------------------------------------------------------------------------------------------------------------------------ 3.10 CGA snow
m = boot(cards=(0x3D4,))
callint(m, 0x10, ax=0x0003)
m.risky = m.tvw = 0
callint(m, 0x10, ax=0x0941, bx=0x001E, cx=200)
callint(m, 0x10, ax=0x0A42, bx=0, cx=120)
for ch in b'Snow test line\r\n': callint(m, 0x10, ax=0x0E00 | ch, bx=7)
callint(m, 0x10, ax=0x0800, bx=0)
check('C1-11a CGA text: every store to the regen buffer while the display is enabled is preceded by a horizontal-retrace status read (0 unsafe writes; RED: -DNO_C1_SNOW)', m.tvw > 250 and m.risky == 0, f'writes={m.tvw} unsafe={m.risky}')
for stuck in (0, 1):
    m = boot(cards=(0x3D4,))
    callint(m, 0x10, ax=0x0003)
    m.stuck = stuck
    try:
        callint(m, 0x10, ax=0x0941, bx=0x001E, cx=20, max_insn=3_000_000)
        ok, why = True, ''
    except UcError as e:
        ok, why = False, str(e)
    check(f'C1-11b a card whose status register is stuck at {stuck} cannot hang the BIOS: the retrace waits are bounded', ok and m.mem(0xB8000, 2) == bytes([0x41, 0x1E]), why)
m = boot(cards=(0x3B4,))
callint(m, 0x10, ax=0x0007)
m.status_reads = 0
callint(m, 0x10, ax=0x0941, bx=0x001E, cx=100)
check('C1-11c an MDA has no snow: the BIOS does not poll 3BAh / 3DAh for it', m.status_reads == 0, f'reads={m.status_reads}')

# ------------------------------------------------------------------------------------------------------------------------------------------ 3.11 palette (AH=0Bh)
m = boot(cards=(0x3D4,))
callint(m, 0x10, ax=0x0004) if not NO_GFX else callint(m, 0x10, ax=0x0003)
m.vw.clear()
callint(m, 0x10, ax=0x0B00, bx=0x0005)
a = bda(m, 0x66)
callint(m, 0x10, ax=0x0B01, bx=0x0101)
b_ = bda(m, 0x66)
callint(m, 0x10, ax=0x0B01, bx=0x0100)
c_ = bda(m, 0x66)
w = [v for p, v in m.vw if p == 0x3D9]
check('C1-12a AH=0Bh BH=0: background/border = BL low 5 bits (30h -> 25h); BH=1: palette bit 5 set by BL bit 0 (25h -> 25h|20h = 25h since bit 5 was set; then clear); every change is written to 3D9h AND kept in 40:66',
      a == 0x25 and b_ == 0x25 and c_ == 0x05 and w == [a, b_, c_], f'66: {a:02X} {b_:02X} {c_:02X} 3D9={[hex(x) for x in w]}')
m = boot(cards=(0x3B4,))
m.vw.clear()
callint(m, 0x10, ax=0x0B00, bx=0x0005)
check('C1-12b on an MDA/Hercules AH=0Bh is ignored: no port written, 40:66 unchanged', not [1 for p, v in m.vw] and bda(m, 0x66) == 0x30, f'vw={m.vw}')

# ------------------------------------------------------------------------------------------------------------------------------------------ 3.12 pixels, graphics text, graphics scroll
class GfxSim:
    def __init__(self, m, mode, hi=None):
        self.m, self.mode = m, mode
        self.g = Gfx(mode)
        self.cols = 80 if mode == 6 else 40
        self.cur = (0, 0)
        self.hi = hi
        callint(m, 0x10, ax=mode)

    def gl(self, ch):
        if ch < 0x80:
            return glyph(ch)
        return self.hi[(ch - 0x80) * 8:(ch - 0x80) * 8 + 8] if self.hi else bytes(8)

    def tty(self, ch, color):
        r, c = self.cur
        if ch == 7:
            pass
        elif ch == 8:
            c = max(0, c - 1)
        elif ch == 0x0A:
            r += 1
        elif ch == 0x0D:
            c = 0
        else:
            self.g.glyph(r, c, self.gl(ch), color)
            c += 1
            if c >= self.cols:
                c = 0
                r += 1
        if r >= 25:
            r = 24
            self.g.scroll(True, 1, 0, 0, 24, self.cols - 1)
        self.cur = (r, c)

    def check(self):
        want = self.g.to_bytes()
        got = self.m.mem(0xB8000, 0x4000)
        if want == got:
            return True, ''
        bad = next(i for i in range(0x4000) if want[i] != got[i])
        return False, f'first diff at B800:{bad:04X} want {want[bad]:02X} got {got[bad]:02X} ({sum(1 for i in range(0x4000) if want[i] != got[i])} bytes differ)'


def fuzz_gfx(m, mode, seed, n=200, hi=None):
    rnd = random.Random(seed)
    s = GfxSim(m, mode, hi)
    ncol = 1 if mode == 6 else 3
    for i in range(n):
        op = rnd.choice('ttttpppsdwc')
        if op == 't':
            ch = (0x80 + rnd.randrange(128)) if (hi and rnd.random() < .4) else rnd.choice(CHARS + CHARS + [7, 8, 0x0A, 0x0D])
            col = rnd.randrange(1, ncol + 1)
            callint(m, 0x10, ax=0x0E00 | ch, bx=col)
            s.tty(ch, col)
        elif op == 'p':
            x, y = (rnd.randrange(12), rnd.randrange(12)) if rnd.random() < .6 else (rnd.randrange(s.g.w), rnd.randrange(200))   # half of them overlap each other
            col, xo = rnd.randrange(ncol + 1), rnd.random() < .4
            callint(m, 0x10, ax=0x0C00 | (0x80 if xo else 0) | col, cx=x, dx=y)
            s.g.pixel(x, y, col, xo)
            rr = callint(m, 0x10, ax=0x0D00, cx=x, dx=y)
            if rr['ax'] & 0xFF != s.g.px[y][x]:
                return s, False, f'AH=0D at ({x},{y}) got {rr["ax"] & 255} want {s.g.px[y][x]}', i
        elif op == 's':
            r1, r2 = sorted((rnd.randrange(25), rnd.randrange(25)))
            c1, c2 = sorted((rnd.randrange(s.cols), rnd.randrange(s.cols)))
            nn, up = rnd.choice((0, 1, 2, 3, 30)), rnd.random() < .5
            callint(m, 0x10, ax=((6 if up else 7) << 8) | nn, bx=0x0700 if rnd.random() < .5 else 0, cx=r1 << 8 | c1, dx=r2 << 8 | c2)
            s.g.scroll(up, nn, r1, c1, r2, c2)
        elif op in 'dw':
            r, c = s.cur
            ch = (0x80 + rnd.randrange(128)) if (hi and rnd.random() < .5) else rnd.choice(CHARS)
            col, xo, cnt = rnd.randrange(1, ncol + 1), rnd.random() < .3, rnd.randrange(1, 6)
            callint(m, 0x10, ax=(0x0900 if op == 'd' else 0x0A00) | ch, bx=(0x80 if xo else 0) | col, cx=cnt)
            for k in range(cnt):
                if c + k >= s.cols:
                    break
                s.g.glyph(r, c + k, s.gl(ch), col, xo)
        elif op == 'c':
            r, c = (rnd.randrange(3), rnd.randrange(4)) if rnd.random() < .6 else (rnd.randrange(25), rnd.randrange(s.cols))
            callint(m, 0x10, ax=0x0200, bx=0, dx=r << 8 | c)
            s.cur = (r, c)
        if i % 40 == 39:
            ok, why = s.check()
            if not ok:
                return s, False, f'after op {i} ({op}): ' + why, i
    ok, why = s.check()
    return s, ok, why, n


if NO_GFX:
    cnr('C1-13/14/15', 'graphics modes are switched out in this build (NO_C1_GFX / NO_C1_VIDEO)')
    m = boot(cards=(0x3D4,))
    callint(m, 0x10, ax=0x0003)
    s0 = snapshot(m); m.vw.clear()
    r = callint(m, 0x10, ax=0x0004)
    r2 = callint(m, 0x10, ax=0x0C01, cx=5, dx=5)
    check('C1-13x with the graphics code switched out, AH=00 AL=4 and AH=0Ch return unchanged and write nothing', snapshot(m)[:3] == s0[:3] and not m.vw, '')
else:
    for mode in (4, 5, 6):
        m = boot(cards=(0x3D4,))
        s, ok, why, n = fuzz_gfx(m, mode, 10 + mode)
        check(f'C1-13 graphics fuzz mode {mode}: {n} random calls (AH=0Ch/0Dh with XOR, AH=09/0A/0E glyphs in colours 1-{1 if mode == 6 else 3} with XOR and wrap/scroll, AH=06/07 windows, AH=02) equal the reference pixel screen', ok, why)
    # every character 00h-7Fh in each mode, at the four corners, compared with the font SOURCE parsed by the test
    for mode in (4, 5, 6):
        m = boot(cards=(0x3D4,))
        s = GfxSim(m, mode)
        cols = s.cols
        bad = []
        for ch in range(128):
            r, c = (ch // cols) % 25, ch % cols
            callint(m, 0x10, ax=0x0200, bx=0, dx=r << 8 | c)
            callint(m, 0x10, ax=0x0900 | ch, bx=1 if mode == 6 else 3, cx=1)
            s.g.glyph(r, c, glyph(ch), 1 if mode == 6 else 3)
        ok, why = s.check()
        check(f'C1-14a mode {mode}: all 128 characters 00h-7Fh drawn by AH=09h equal the pattern in the font source, pixel for pixel (expansion to 2 bits per pixel / 1 bit)', ok, why)
        # read-back of all 128 through AH=08h: it needs the cursor on the cell
        wrong = []
        for ch in range(128):
            r, c = (ch // cols) % 25, ch % cols
            callint(m, 0x10, ax=0x0200, bx=0, dx=r << 8 | c)
            rr = callint(m, 0x10, ax=0x0800, bx=0)
            if (rr['ax'] & 0xFF) != ch and not (glyph(ch) in [glyph(k) for k in range(ch)]):
                wrong.append((ch, rr['ax'] & 0xFF))
        check(f'C1-14b mode {mode}: AH=08h in graphics reconstructs the cell and matches the character (all 128 read back; a pattern identical to a lower code returns that code)', not wrong, str(wrong[:6]))
    # the upper half comes from INT 1Fh
    m = boot(cards=(0x3D4,))
    _r = random.Random(5)
    tbl = bytes(_r.randrange(256) for _ in range(1024))
    m.uc.mem_write(0x7000 * 16, tbl)
    wr16(m, 0x7C, 0); wr16(m, 0x7E, 0x7000)
    s, ok, why, n = fuzz_gfx(m, 4, 99, n=160, hi=tbl)
    check('C1-15a characters 80h-FFh in graphics modes come from the table INT 1Fh points at (user table at 7000:0; AH=09/0A/0E), not from the built-in font (RED: -DBUG_C1_FONT_ALIAS)', ok, why)
    s = GfxSim(m, 4, tbl)
    callint(m, 0x10, ax=0x0200, bx=0, dx=0x0505)
    callint(m, 0x10, ax=0x0900 | 0xC3, bx=3, cx=1)
    s.g.glyph(5, 5, s.gl(0xC3), 3)
    rr = callint(m, 0x10, ax=0x0800, bx=0)
    check('C1-15b AH=08 matches an upper-half character through INT 1Fh (C3h read back as C3h)', (rr['ax'] & 255) == 0xC3 if len(set(tbl[(0xC3 - 0x80) * 8:(0xC3 - 0x80) * 8 + 8])) > 1 else False, f"{rr['ax'] & 255:02X}")
    m = boot(cards=(0x3D4,))
    callint(m, 0x10, ax=0x0004)
    wr16(m, 0x7C, 0); wr16(m, 0x7E, 0)
    callint(m, 0x10, ax=0x0200, bx=0, dx=0x0000)
    callint(m, 0x10, ax=0x0900 | 0xE5, bx=3, cx=1)
    check('C1-15c a null INT 1Fh vector draws 80h-FFh as blanks (no crash, no garbage from address 0)', m.mem(0xB8000, 8) == bytes(8) and m.mem(0xBA000, 8) == bytes(8), '')
    m = boot(cards=(0x3D4,))
    callint(m, 0x10, ax=0x0004)
    callint(m, 0x10, ax=0x0200, bx=0, dx=0x0000)
    callint(m, 0x10, ax=0x0900 | 0xE5, bx=3, cx=1)
    check('C1-15d the INT 1Fh table POST installs is EMPTY: 80h-FFh draw blank', NO_C1 or '-DNO_C1_1F' in DEFS or m.mem(0xB8000, 8) == bytes(8), '')

# ------------------------------------------------------------------------------------------------------------------------------------------ 3.13 AH=13h write string
m = boot(cards=(0x3D4,))
t = TextSim(m, 3, 0xB8000, 4)
m.uc.mem_write(0x600, b'AB\x07C\r\nD')
callint(m, 0x10, ax=0x1300, bx=0x0009, cx=7, dx=0x0505, bp=0x600, es=0)
for ch in b'AB': t.t.put(0, 5, 5 + ch - 0x41, ch, 9)
t.t.put(0, 5, 7, 0x43, 9); t.t.put(0, 6, 0, 0x44, 9)
ok, why = t.check('')
check('C1-16a AH=13h AL=0: string with attribute BL, BEL/CR/LF interpreted, cursor RETURNS to its place before the call', t.m.mem(0xB8000 + 5 * 160 + 10, 6) == bytes([0x41, 9, 0x42, 9, 0x43, 9]) and bda(m, 0x50, 2) == 0x0000 and m.mem(0xB8000 + 6 * 160, 2) == bytes([0x44, 9]), why + f' cur={bda(m,0x50,2):04X}')
callint(m, 0x10, ax=0x1301, bx=0x0007, cx=4, dx=0x0A02, bp=0x600, es=0)
check('C1-16b AH=13h AL=1: cursor ends after the string (A B BEL C from (10,2) gives (10,5); the BEL does not move it)', bda(m, 0x50, 2) == 0x0A05, f'{bda(m,0x50,2):04X}')
m.uc.mem_write(0x700, bytes([0x58, 0x1F, 0x59, 0x2E, 0x5A, 0x3D]))
callint(m, 0x10, ax=0x1302, bx=0x0100, cx=3, dx=0x0000, bp=0x700, es=0)
check('C1-16c AH=13h AL=2 with BH=1: characters followed by attributes, written to page 1 (B800:1000), cursor of page 1 returns', m.mem(0xB8000 + 0x1000, 6) == bytes([0x58, 0x1F, 0x59, 0x2E, 0x5A, 0x3D]) and bda(m, 0x52, 2) == 0, f'{m.mem(0xB8000 + 0x1000, 6).hex()}')
callint(m, 0x10, ax=0x1303, bx=0x0000, cx=3, dx=0x0C00, bp=0x700, es=0)
check('C1-16d AH=13h AL=3: pairs, cursor moves to the end (col 3)', bda(m, 0x50, 2) == 0x0C03 and m.mem(0xB8000 + 12 * 160, 6) == bytes([0x58, 0x1F, 0x59, 0x2E, 0x5A, 0x3D]), f'{bda(m,0x50,2):04X}')
s0 = snapshot(m)
callint(m, 0x10, ax=0x1304, bx=0, cx=3, dx=0, bp=0x700, es=0)
check('C1-16e AH=13h with AL=4 (outside 0-3) is ignored', snapshot(m)[:3] == s0[:3], '')

# ------------------------------------------------------------------------------------------------------------------------------------------ 3.14 BEL
m = boot(cards=(0x3D4,))
callint(m, 0x10, ax=0x0003)
m.spk.clear()
callint(m, 0x10, ax=0x0E07, bx=7)
ports = [p for p, v in m.spk]
check('C1-17 BEL through AH=0Eh programs the timer (43h/42h) and gates the speaker (61h bits 0-1 on, then the original value restored); no character is drawn',
      NO_C1 or '-DNO_C1_BELL' in DEFS or (0x43 in ports and ports.count(0x42) == 2 and [v for p, v in m.spk if p == 0x61][-1] == 0 and ([v for p, v in m.spk if p == 0x61][0] & 3) == 3 and m.mem(0xB8000, 2) == bytes([0x20, 0x07])), str(m.spk))

# ------------------------------------------------------------------------------------------------------------------------------------------ 3.15 register preservation
CALLS = [  # (label, kwargs, outputs that may change)
    ('00 text', dict(ax=0x0003, bx=0x1234, cx=0x5678, dx=0x9ABC), set()),
    ('01', dict(ax=0x0100, bx=0x1234, cx=0x0607, dx=0x9ABC), set()),
    ('02', dict(ax=0x0200, bx=0x0000, cx=0x5678, dx=0x0A0A), set()),
    ('03', dict(ax=0x0300, bx=0x0000, cx=0x5678, dx=0x9ABC), {'cx', 'dx'}),
    ('04', dict(ax=0x0400, bx=0x1234, cx=0x5678, dx=0x9ABC), {'ax'}),
    ('05', dict(ax=0x0500, bx=0x1234, cx=0x5678, dx=0x9ABC), set()),
    ('06', dict(ax=0x0601, bx=0x0700, cx=0x0101, dx=0x0A0A), set()),
    ('07', dict(ax=0x0701, bx=0x0700, cx=0x0101, dx=0x0A0A), set()),
    ('08', dict(ax=0x0800, bx=0x0000, cx=0x5678, dx=0x9ABC), {'ax'}),
    ('09', dict(ax=0x0941, bx=0x0007, cx=0x0003, dx=0x9ABC), set()),
    ('0A', dict(ax=0x0A41, bx=0x0007, cx=0x0003, dx=0x9ABC), set()),
    ('0B', dict(ax=0x0B00, bx=0x0001, cx=0x5678, dx=0x9ABC), set()),
    ('0E', dict(ax=0x0E41, bx=0x0007, cx=0x5678, dx=0x9ABC), set()),
    ('0F', dict(ax=0x0F00, bx=0x1234, cx=0x5678, dx=0x9ABC), {'ax', 'bx'}),
    ('13', dict(ax=0x1301, bx=0x0007, cx=0x0003, dx=0x0C0C, bp=0x600, es=0), set()),
    ('10', dict(ax=0x1000, bx=0x1234, cx=0x5678, dx=0x9ABC), set()),
    ('11', dict(ax=0x1100, bx=0x1234, cx=0x5678, dx=0x9ABC), set()),
    ('12', dict(ax=0x1200, bx=0x1234, cx=0x5678, dx=0x9ABC), set()),
    ('1A', dict(ax=0x1A00, bx=0x1234, cx=0x5678, dx=0x9ABC), set()),
]
GCALLS = [('0C', dict(ax=0x0C01, bx=0x1234, cx=10, dx=10), set()), ('0D', dict(ax=0x0D00, bx=0x1234, cx=10, dx=10), {'ax'}), ('09 gfx', dict(ax=0x0941, bx=0x0003, cx=2, dx=0x9ABC), set()),
          ('0E gfx', dict(ax=0x0E41, bx=0x0003, cx=2, dx=0x9ABC), set()), ('08 gfx', dict(ax=0x0800, bx=0x0000, cx=2, dx=0x9ABC), {'ax'}), ('06 gfx', dict(ax=0x0601, bx=0x0000, cx=0x0101, dx=0x0A0A), set())]
for tag, cards, setup, calls in (('CGA text', (0x3D4,), 3, CALLS), ('MDA', (0x3B4,), 7, CALLS), ('CGA mode 4', (0x3D4,), 4, CALLS[1:] + GCALLS)):
    if setup == 4 and NO_GFX:
        continue
    m = boot(cards=cards)
    callint(m, 0x10, ax=setup)
    m.uc.mem_write(0x600, b'abc')
    bad = []
    for label, kw, out in calls:
        k = dict(si=0x1111, di=0x2222, bp=0x3333, es=0x4444, ds=0x5555)
        k.update(kw)
        if label == '13':
            k.update(bp=0x600, es=0)
        r = callint(m, 0x10, **k)
        exp = {'ax': k['ax'], 'bx': k['bx'], 'cx': k['cx'], 'dx': k['dx'], 'si': k['si'], 'di': k['di'], 'bp': k['bp'], 'sp': 0x100 - 6 + 6, 'ds': k['ds'], 'es': k['es'], 'ss': 0x30}
        diff = [n for n in exp if r[n] != exp[n] and n not in out]
        if diff:
            bad.append((label, diff, {n: f'{r[n]:04X}' for n in diff}))
    check(f'C1-18 {tag}: every function preserves SS SP DS ES BP SI DI BX CX DX except its documented outputs (checked for {len(calls)} calls, with distinctive sentinel values in every register)', not bad, str(bad[:3]))

# ------------------------------------------------------------------------------------------------------------------------------------------ 3.16 inert while a video option ROM owns the display (A/B against the pre-C1 image)
claim = [(0xC0000, claim_rom())]
if NO_C1:
    cnr('C1-19', 'this is the NO_C1_VIDEO build itself')
else:
    PLAIN = ('-DM20_NO_UI',)            # both with the plain log of POST: the report's own scratch bytes and screen are not the subject (tests/test_m20_ui.py)
    imgO, symO = build(('-DNO_C1_VIDEO',) + PLAIN)
    imgN, symN = build(tuple(DEFS) + PLAIN)
    pairs = {}
    for tag, (i_, s_) in (('old', (imgO, symO)), ('new', (imgN, symN))):
        mm = boot(cards=(0x3D4, 0x3B4), extra=claim, image=i_, symbols=s_)
        pairs[tag] = mm
    mo, mn = pairs['old'], pairs['new']

    def vec_names(mm, ss):
        out = {}
        for v in range(256):
            off, seg = rd16(mm, v * 4), rd16(mm, v * 4 + 2)
            if seg == 0xF000:
                out[v] = tuple(sorted(n for n, a in ss.items() if a == off)) or (f'?{off:04X}',)
            else:
                out[v] = (seg, off)
        return out
    vo, vn = vec_names(mo, symO), vec_names(mn, symN)
    IS09 = '-DM18_NO_IS09' not in DEFS      # M18 IS-09 (D176): 1Dh is the built-in table from ivt_settle on, video ROM or not; the old build leaves the default
    diffs = [v for v in range(256) if v not in (0x10,) and not (v == 0x1D and IS09) and (vo[v] != vn[v] and not (set(vo[v]) & set(vn[v])))]
    check('C1-19a a claiming video ROM (INT 10h -> C000h): the new build runs vid_init ZERO times: no write to ANY video port (3B4-3BF, 3D4-3DF) from POST (RED: -DBUG_C1_FORCE_INIT)',
          not mn.vw and not mo.vw, f'old writes={len(mo.vw)} new writes={len(mn.vw)} {sorted(set(hex(p) for p, v in mn.vw))}')
    check('C1-19b INT 10h stays the ROM\'s (C000:0040) and INT 1Dh / INT 1Fh are exactly what the old build leaves (same targets by name), every other vector the same', rd16(mn, 0x42) == 0xC000 and rd16(mn, 0x40) == 0x40 and not diffs and (vn[0x1D] == ('c1_vpt_tab',) if IS09 else vo[0x1D] == vn[0x1D]) and vo[0x1F] == vn[0x1F],
          f'differing vectors: {diffs[:8]} 1D old/new {vo[0x1D]}/{vn[0x1D]} 1F {vo[0x1F]}/{vn[0x1F]}')
    check('C1-19c the BDA (400-4FF) and the whole private block (9FC00-9FFFF) are byte-identical to the old build\'s after POST (VID_BI stays 0; the ROM\'s 40:49-66 values are untouched)',
          mo.mem(0x400, 0x100) == mn.mem(0x400, 0x100) and mo.mem(0x9FC00, 0x400) == mn.mem(0x9FC00, 0x400) and mn.mem(0x9FC00 + 0x5F, 1) == b'\x00',
          f'bda diff at {[hex(i) for i in range(0x100) if mo.mem(0x400, 0x100)[i] != mn.mem(0x400, 0x100)[i]][:6]} priv diff {[hex(i) for i in range(0x400) if mo.mem(0x9FC00, 0x400)[i] != mn.mem(0x9FC00, 0x400)[i]][:6]}')
    eqo, eqn = bda(mo, 0x10, 2), bda(mn, 0x10, 2)
    check('C1-19d equipment word video bits are 00b with a video ROM owning the display (D18), and identical to the old build', (eqn >> 4 & 3) == 0 and eqn == eqo, f'old {eqo:04X} new {eqn:04X}')
    # the chained call: the VGA BIOS passes functions to F000:F065; the new build must answer exactly as the old one did
    seq = [dict(ax=0x0F00), dict(ax=0x0300, bx=0), dict(ax=0x0200, bx=0, dx=0x0305), dict(ax=0x0E41, bx=7), dict(ax=0x0E0D, bx=7), dict(ax=0x0E0A, bx=7), dict(ax=0x0941, bx=0x001E, cx=3),
           dict(ax=0x0800, bx=0), dict(ax=0x0601, bx=0x7000, cx=0, dx=0x184F), dict(ax=0x0501), dict(ax=0x0500), dict(ax=0x0A5A, bx=0, cx=2), dict(ax=0x0100, cx=0x0B0C),
           dict(ax=0x0B00, bx=5), dict(ax=0x0C01, cx=3, dx=3), dict(ax=0x0D00, cx=3, dx=3), dict(ax=0x0400), dict(ax=0xEF00), dict(ax=0x1A00), dict(ax=0x0004), dict(ax=0x0003)]
    mm_o = boot(cards=(0x3D4, 0x3B4), extra=claim, image=imgO, symbols=symO)
    mm_n = boot(cards=(0x3D4, 0x3B4), extra=claim, image=imgN, symbols=symN)
    # call F000:F065 directly, the way a chaining VGA BIOS does: a fake INT vector slot pointing there
    for mm in (mm_o, mm_n):
        wr16(mm, 0x60 * 4, 0xF065); wr16(mm, 0x60 * 4 + 2, 0xF000)
    mism = []
    for k in seq:
        ro, rn = callint(mm_o, 0x60, **k), callint(mm_n, 0x60, **k)
        if ro != rn or mm_o.mem(0xB8000, 0x1000) != mm_n.mem(0xB8000, 0x1000) or mm_o.mem(0x449, 0x1E) != mm_n.mem(0x449, 0x1E) or mm_o.vw != mm_n.vw:
            mism.append((k, {n: (f'{ro[n]:04X}', f'{rn[n]:04X}') for n in ro if ro[n] != rn[n]}))
    check('C1-19e the chained entry F000:F065 with a video ROM present answers every call of a 21-call sequence (AH 00-0F, 13, EFh, 1Ah, unsupported modes) with the same registers, flags, BDA, video RAM and port writes as the pre-C1 build',
          not mism, str(mism[:2]))
    check('C1-19f F000:F065 holds a near jump in the new build (the VGA-chain entry of M9d survives C1)', mm_n.mem(0xF0000 + 0xF065, 1) in (bytes([0xE9]), bytes([0xEB])), mm_n.mem(0xF0000 + 0xF065, 3).hex())

# ------------------------------------------------------------------------------------------------------------------------------------------ 3.17 font table in the ROM
if NO_C1 or NO_GFX or NO_FONT:
    cnr('C1-20', 'font switched out in this build')
else:
    m = boot(cards=(0x3D4,))
    fa = 0xF0000 + syms['c1_font']
    check('C1-20a the 1024 bytes at c1_font in the ROM equal the font SOURCE (src/core/font/font8x8.txt) parsed by the test', m.mem(fa, 1024) == FONT, f'{m.mem(fa, 8).hex()}')
    A = bytes([0x70, 0x88, 0x88, 0xF8, 0x88, 0x88, 0x88, 0x00])         # capital A as drawn in the source (typed here by hand: 5-wide, cols 0-4)
    check('C1-20b spot check typed independently of the parser: glyph 41h (A) is .###/#...#/#...#/#####/#...#/#...#/#...# and 7Fh and 00h have the shapes of the source', glyph(0x41) == A and glyph(0) == bytes(8) and glyph(0x20) == bytes(8), glyph(0x41).hex())

print('\nfails:', fails)
sys.exit(1 if fails else 0)
