# SPDX-License-Identifier: MIT
"""C1: a Unicorn model of the MDA / CGA / Hercules CARD side (6845 registers, mode control 3x8, colour select 3D9, status 3x8A, video RAM, the PC speaker ports)
on top of tests/harness.py's Machine, plus the REFERENCE models the conformance tests compare against.  The reference models are written from the public CGA/MDA
programming facts only (docs/research/answers-video-2026-10-06) and share no code with src/core/int10c1.asm.  Nothing from a vendor BIOS is used."""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from harness import *
from unicorn import *
from unicorn.x86_const import *

VPORTS = {0x3B4, 0x3B5, 0x3B8, 0x3B9, 0x3BA, 0x3BF, 0x3D4, 0x3D5, 0x3D8, 0x3D9, 0x3DA, 0x3DB, 0x3DC, 0x3DF}


class VM(Machine):
    """Machine + card behaviour.  vw = every write to a video port, in order.  risky = writes to the CGA text regen buffer while the display was enabled and no
    horizontal-retrace status had been read since the previous such write (what shows as snow on a real CGA).  badw = BIOS writes to 40:A1-FF / 40:84-8A while watching."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.vw, self.spk = [], []
        self.stat, self.stuck = 0, None
        self.retrace_ok, self.risky, self.tvw, self.status_reads = False, 0, 0, 0
        self.modectl = {0x3B8: 0, 0x3D8: 0}
        self.watch, self.badw = False, []
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self._vramw, None, 0xB8000, 0xBBFFF)
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self._bdaw, None, 0x4A1, 0x4FF)
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self._bdaw, None, 0x484, 0x48A)

    def _vramw(self, uc, access, addr, size, value, ud):
        mc = self.modectl[0x3D8]
        if 0x3D4 in self.cards and (mc & 8) and not (mc & 2):       # CGA text mode with the display enabled
            self.tvw += 1
            if not self.retrace_ok:
                self.risky += 1
            self.retrace_ok = False

    def _bdaw(self, uc, access, addr, size, value, ud):
        if self.watch:
            self.badw.append(addr)

    def _in(self, uc, port, size, ud):
        if port in (0x3DA, 0x3BA):
            self.status_reads += 1
            self.stat ^= 1
            v = self.stat if self.stuck is None else self.stuck
            if port == 0x3DA and (v & 1):
                self.retrace_ok = True
            return v
        return super()._in(uc, port, size, ud)

    def _out(self, uc, port, size, val, ud):
        if port in VPORTS:
            self.vw.append((port, val & 255))
            if port in self.modectl:
                self.modectl[port] = val & 255
        if port in (0x61, 0x42, 0x43):
            self.spk.append((port, val & 255))
        return super()._out(uc, port, size, val, ud)


def wr16(m, a, v):
    m.uc.mem_write(a, (v & 0xFFFF).to_bytes(2, 'little'))


def rd16(m, a):
    return int.from_bytes(m.mem(a, 2), 'little')


def bda(m, off, n=1):
    return int.from_bytes(m.mem(0x400 + off, n), 'little')


REGS = (('ax', UC_X86_REG_AX), ('bx', UC_X86_REG_BX), ('cx', UC_X86_REG_CX), ('dx', UC_X86_REG_DX), ('si', UC_X86_REG_SI), ('di', UC_X86_REG_DI),
        ('bp', UC_X86_REG_BP), ('sp', UC_X86_REG_SP), ('ds', UC_X86_REG_DS), ('es', UC_X86_REG_ES), ('ss', UC_X86_REG_SS))


def callint(m, n, ax=0, bx=0, cx=0, dx=0, si=0, di=0, bp=0, es=0, ds=0x40, max_insn=4_000_000, watch=True):
    """INT n through the real-mode IVT (as POST left it); returns every register after the IRET, and the flags."""
    uc, stub = m.uc, m.stub
    for (nm, r), v in zip(REGS, (ax, bx, cx, dx, si, di, bp, 0x100 - 6, ds, es, 0x30)):
        uc.reg_write(r, v)
    uc.mem_write(0x300 + 0x100 - 6, stub.to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little') + (0x0002).to_bytes(2, 'little'))
    off, seg = int.from_bytes(uc.mem_read(n * 4, 2), 'little'), int.from_bytes(uc.mem_read(n * 4 + 2, 2), 'little')
    uc.reg_write(UC_X86_REG_CS, seg)
    m.watch = watch
    try:
        uc.emu_start((seg << 4) + off, 0xF0000 + stub, 0, max_insn)
    finally:
        m.watch = False
    r = {nm: uc.reg_read(rr) for nm, rr in REGS}
    r['fl'] = uc.reg_read(UC_X86_REG_EFLAGS)
    return r


def rom(blocks, body, bad=False):
    r = bytearray(blocks * 512)
    r[0:3] = bytes([0x55, 0xAA, blocks])
    r[3:3 + len(body)] = body
    r[-1] = 0
    r[-1] = (-sum(r)) & 255
    if bad:
        r[-1] ^= 0x5A
    return bytes(r)


# A video option ROM that CLAIMS the display: its init (at +3) points INT 10h at an IRET inside itself and sets BDA mode 3 / 80 columns / port 3D4 / rows 24
# (what a VGA BIOS leaves), then returns.  Its INT 10h handler is a bare IRET.
_CODE = bytes([0x31, 0xC0, 0x8E, 0xD8,                                   # xor ax,ax ; mov ds,ax
               0xC7, 0x06, 0x40, 0x00, 0x40, 0x00,                       # mov word [40h], 0040h   (INT 10h offset)
               0xC7, 0x06, 0x42, 0x00, 0x00, 0xC0,                       # mov word [42h], C000h
               0xB8, 0x40, 0x00, 0x8E, 0xD8,                             # mov ax,40h ; mov ds,ax
               0xC6, 0x06, 0x49, 0x00, 0x03,                             # mov byte [49h], 3
               0xC7, 0x06, 0x4A, 0x00, 0x50, 0x00,                       # mov word [4Ah], 80
               0xC7, 0x06, 0x63, 0x00, 0xD4, 0x03,                       # mov word [63h], 3D4h
               0xC6, 0x06, 0x84, 0x00, 0x18,                             # mov byte [84h], 24
               0xCB])                                                    # retf
assert 3 + len(_CODE) <= 0x40
CLAIM = _CODE + bytes(0x40 - 3 - len(_CODE)) + bytes([0xCF])            # the INT 10h handler (a bare iret) sits at +0040h


def claim_rom():
    body = CLAIM
    r = bytearray(2048)
    r[0:3] = bytes([0x55, 0xAA, 4])
    r[3:3 + len(body)] = body
    r[-1] = 0
    r[-1] = (-sum(r)) & 255
    return bytes(r)


# ---------------------------------------------------------------------------------------------------------------------------------------------------------
# reference tables, typed here from docs/research/answers-video-2026-10-06/SYNTHESIS.md and answer-B (NOT read from the ROM)
VPT = bytes([
    0x38, 0x28, 0x2D, 0x0A, 0x1F, 0x06, 0x19, 0x1C, 0x02, 0x07, 0x06, 0x07, 0, 0, 0, 0,        # modes 0,1
    0x71, 0x50, 0x5A, 0x0A, 0x1F, 0x06, 0x19, 0x1C, 0x02, 0x07, 0x06, 0x07, 0, 0, 0, 0,        # modes 2,3
    0x38, 0x28, 0x2D, 0x0A, 0x7F, 0x06, 0x64, 0x70, 0x02, 0x01, 0x06, 0x07, 0, 0, 0, 0,        # modes 4,5,6
    0x61, 0x50, 0x52, 0x0F, 0x19, 0x06, 0x19, 0x19, 0x02, 0x0D, 0x0B, 0x0C, 0, 0, 0, 0,        # mode 7
    0x00, 0x08, 0x00, 0x10, 0x00, 0x40, 0x00, 0x40,                                            # regen lengths 0800h 1000h 4000h 4000h
    40, 40, 80, 80, 40, 40, 80, 80,                                                            # columns
    0x2C, 0x28, 0x2D, 0x29, 0x2A, 0x2E, 0x1E, 0x29])                                           # mode control bytes
assert len(VPT) == 88, len(VPT)
SETS = {0: 0, 1: 0, 2: 1, 3: 1, 4: 2, 5: 2, 6: 2, 7: 3}
MODECTL = [0x2C, 0x28, 0x2D, 0x29, 0x2A, 0x2E, 0x1E, 0x29]
COLS = [40, 40, 80, 80, 40, 40, 80, 80]


def crtc_set(mode):
    return list(VPT[SETS[mode] * 16:SETS[mode] * 16 + 16])


def regen_len(mode):
    return int.from_bytes(VPT[0x40 + (mode >> 1) * 2:0x42 + (mode >> 1) * 2], 'little')


class Text:
    """reference text screen: pages of (char, attr)"""

    def __init__(self, cols, pages=1, rows=25):
        self.cols, self.rows = cols, rows
        self.cells = [[[0x20, 0x07] for _ in range(cols * rows)] for _ in range(pages)]

    def put(self, page, r, c, ch=None, at=None):
        cell = self.cells[page][r * self.cols + c]
        if ch is not None:
            cell[0] = ch
        if at is not None:
            cell[1] = at

    def scroll(self, page, up, n, attr, r1, c1, r2, c2):
        r2, c2 = min(r2, self.rows - 1), min(c2, self.cols - 1)
        if r1 > r2 or c1 > c2:
            return
        h = r2 - r1 + 1
        if n == 0 or n >= h:
            n = h
        cells = self.cells[page]
        rows = list(range(r1, r2 + 1))
        src = [[cells[r * self.cols + c][:] for c in range(c1, c2 + 1)] for r in rows]
        blank = [[0x20, attr] for _ in range(c1, c2 + 1)]
        out = (src[n:] + [blank[:] for _ in range(n)]) if up else ([blank[:] for _ in range(n)] + src[:h - n])
        for r, line in zip(rows, out):
            for k, c in enumerate(range(c1, c2 + 1)):
                cells[r * self.cols + c] = [line[k][0], line[k][1]]

    def bytes(self, page, size):
        b = bytearray(size)
        for i, (ch, at) in enumerate(self.cells[page]):
            if i * 2 + 1 < size:
                b[i * 2], b[i * 2 + 1] = ch, at
        return bytes(b)


class Gfx:
    """reference CGA graphics screen as a pixel array: mode 4/5 = 320x200, 2 bits; mode 6 = 640x200, 1 bit"""

    def __init__(self, mode):
        self.mode = mode
        self.w = 640 if mode == 6 else 320
        self.bpp = 1 if mode == 6 else 2
        self.px = [[0] * self.w for _ in range(200)]

    def colmask(self):
        return (1 << self.bpp) - 1

    def pixel(self, x, y, color, xor=False):
        if not (0 <= x < self.w and 0 <= y < 200):
            return
        v = color & self.colmask()
        self.px[y][x] = (self.px[y][x] ^ v) if xor else v

    def glyph(self, row, col, g, color, xor=False):
        for k in range(8):
            for b in range(8):
                on = g[k] >> (7 - b) & 1
                x, y = col * 8 + b, row * 8 + k
                if self.mode == 6:
                    v = (1 if on and (color & 1) else 0)
                else:
                    v = (color & 3) if on else 0
                if xor:
                    self.px[y][x] ^= v
                else:
                    self.px[y][x] = v

    def scroll(self, up, n, r1, c1, r2, c2):
        r2 = min(r2, 24)
        cpc = 8
        c2 = min(c2, (self.w // 8) - 1)
        if r1 > r2 or c1 > c2:
            return
        h = r2 - r1 + 1
        if n == 0 or n >= h:
            n = h
        y1, y2, x1, x2 = r1 * 8, r2 * 8 + 7, c1 * 8, c2 * 8 + 7
        rows = [self.px[y][x1:x2 + 1][:] for y in range(y1, y2 + 1)]
        k = n * 8
        blank = [[0] * (x2 - x1 + 1) for _ in range(k)]
        out = (rows[k:] + blank) if up else (blank + rows[:len(rows) - k])
        for y, line in zip(range(y1, y2 + 1), out):
            self.px[y][x1:x2 + 1] = line

    def to_bytes(self):
        b = bytearray(0x4000)
        for y in range(200):
            base = (y & 1) * 0x2000 + (y >> 1) * 80
            for x in range(self.w):
                v = self.px[y][x]
                if not v:
                    continue
                if self.bpp == 2:
                    b[base + x // 4] |= v << ((3 - (x & 3)) * 2)
                else:
                    b[base + x // 8] |= v << (7 - (x & 7))
        return bytes(b)
