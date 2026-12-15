# SPDX-License-Identifier: MIT
"""M4 under Unicorn: built-in INT 10h (CGA and MDA on a BDA + VRAM + 6845 model) and the option-ROM scan (checksum guard).
Usage: python tests/test_m4.py [-DBUG_NOSCANSUM]   (the RED build must make R2 fail)"""
import sys; sys.path.insert(0, 'tests')
from harness import *
from screen import Screen
TXT_ATTR = 0x07      # INT 10h text mode-set clear attribute; V1/V9/V10/M3 assert the 20h,07h blank pair themselves
img, syms = build(tuple(sys.argv[1:]))
end = 0xF0000 + syms['post_setup_hook']
fails = 0
def check(name, ok, msg=''):
    global fails
    fails += not ok
    print('PASS' if ok else 'FAIL', name, '|', msg)

good = cmos_default()
def boot(cards=(), extra=(), kb=640):
    m = Machine(img, syms, bytearray(good), ram_kb=kb)
    for c in cards: m.add_card(c)
    m.extra = list(extra)
    m.boot(end)
    return m

def rom(blocks, body, bad=False):
    r = bytearray(blocks * 512)
    r[0:3] = bytes([0x55, 0xAA, blocks])
    r[3:3 + len(body)] = body
    r[-1] = 0
    r[-1] = (-sum(r)) & 255
    if bad: r[-1] ^= 0x5A
    return bytes(r)
def marker(val):                       # init: xor ax,ax ; mov ds,ax ; mov word [5E0h], val ; retf
    return bytes([0x31, 0xC0, 0x8E, 0xD8, 0xC7, 0x06, 0xE0, 0x05, val & 255, val >> 8, 0xCB])
def rd(m, a): return int.from_bytes(m.mem(a, 2), 'little')

# ---- option ROM scan
m = boot(extra=[(0xC8000, rom(4, marker(0x600D))), (0xD0000, rom(4, marker(0xBAD1), bad=True)), (0xD4000, bytes(2048))])
check('R1 good ROM at C8000 initialised', rd(m, 0x5E0) == 0x600D or rd(m, 0x5E0) == 0xBAD1 and False, f'marker={rd(m, 0x5E0):04X}')
m = boot(extra=[(0xD0000, rom(4, marker(0xBAD1), bad=True))])
check('R2 bad-checksum ROM at D0000 NOT initialised (RED: -DBUG_NOSCANSUM must fail this)', rd(m, 0x5E0) != 0xBAD1, f'marker={rd(m, 0x5E0):04X}')
m = boot(extra=[(0xD0000, rom(4, marker(0xBAD1), bad=True)), (0xD0800, rom(4, marker(0x600D)))])
check('R3 bad ROM skipped, next 2 KB step still scanned', rd(m, 0x5E0) == 0x600D, f'marker={rd(m, 0x5E0):04X}')
m = boot(extra=[(0xDF800, rom(4, marker(0x7777)))])
check('R4 ROM in the last 2 KB step (DF800) initialised, scan ends cleanly', rd(m, 0x5E0) == 0x7777, f'marker={rd(m, 0x5E0):04X}')

# ---- INT 10h on a CGA model
def screen(m, base=0xB8000, rows=25):
    return Screen.read(m, base, rows).rows_text(TXT_ATTR)      # characters AND attribute: a glyph drawn with another attribute reads as NUL
def tty(m, s):
    for ch in s: m.int(0x10, ax=0x0E00 | ord(ch), bx=7)
m = boot(cards=(0x3D4,))
def bda(o, n=2): return int.from_bytes(m.mem(0x400 + o, n), 'little')
check('V1 CGA detected: BDA mode 3, 80 cols, CRTC 3D4, equipment video bits 10', bda(0x49, 1) == 3 and bda(0x4A) == 80 and bda(0x63) == 0x3D4 and (bda(0x10) >> 4 & 3) == 2,
      f'mode={bda(0x49,1)} cols={bda(0x4A)} port={bda(0x63):X} eq={bda(0x10):04X}')
check('V2 BDA: page size 1000h, offset 0, page 0, shape 0607, mode reg 29h', bda(0x4C) == 0x1000 and bda(0x4E) == 0 and bda(0x62, 1) == 0 and bda(0x60) == 0x0607 and bda(0x65, 1) == 0x29,
      f'4C={bda(0x4C):X} 60={bda(0x60):04X} 65={bda(0x65,1):02X}')
m.int(0x10, ax=0x0003)      # POST banner is on screen: AH=00 mode 3 clears it
tty(m, 'Hello\r\nWorld')
sc = screen(m)
check('V3 TTY text, CR/LF', sc[0].startswith('Hello') and sc[1].startswith('World'), repr(sc[:2]))
r = m.int(0x10, ax=0x0300, bx=0)
check('V4 AH=03 cursor (row 1, col 5)', r['dx'] == 0x0105 and r['cx'] == 0x0607, f"dx={r['dx']:04X} cx={r['cx']:04X}")
m.int(0x10, ax=0x0200, bx=0, dx=0x0A14)
r = m.int(0x10, ax=0x0300, bx=0)
hw = m.crtc[0x3D4][0x0E] << 8 | m.crtc[0x3D4][0x0F]
check('V5 AH=02 set cursor; hardware regs 0Eh/0Fh follow', r['dx'] == 0x0A14 and hw == 10 * 80 + 20, f"dx={r['dx']:04X} hw={hw:X}")
m.int(0x10, ax=0x0200, bx=0, dx=0x1800)
tty(m, 'LAST\n')
sc = screen(m)
check('V6 TTY LF on the bottom row scrolls the screen up one line', sc[23].startswith('LAST') and sc[24].strip() == '' and sc[0].startswith('World'), repr((sc[0][:6], sc[23][:6])))
m.int(0x10, ax=0x0200, bx=0, dx=0x0000)
m.int(0x10, ax=0x0941, bx=0x001E, cx=3)
c = m.mem(0xB8000, 6)
check('V7 AH=09 writes 3 chars attr 1Eh, cursor unmoved', c == bytes([0x41, 0x1E] * 3) and m.int(0x10, ax=0x0300)['dx'] == 0, c.hex())
r = m.int(0x10, ax=0x0800, bx=0)
check('V8 AH=08 reads char+attr', r['ax'] == 0x1E41, f"ax={r['ax']:04X}")
m.int(0x10, ax=0x0200, bx=0, dx=0x0100)
tty(m, 'ROW1')
m.int(0x10, ax=0x0601, bx=0x7000, cx=0x0000, dx=0x0A0A)
row10 = m.mem(0xB8000 + 10 * 160, 4)
check('V9 AH=06 window scroll up 1: row 10 blanked with attr 70h, row 0 now old row 1 (ROW1)', row10 == bytes([0x20, 0x70, 0x20, 0x70]) and screen(m)[0].startswith('ROW1'), row10.hex() + ' ' + repr(screen(m)[0][:5]))
m.int(0x10, ax=0x0701, bx=0x0700, cx=0x0000, dx=0x0A0A)
check('V10 AH=07 scroll down: row 0 blank attr 07, row 1 holds ROW1', m.mem(0xB8000, 2) == bytes([0x20, 0x07]) and screen(m)[1].startswith('ROW1'), repr(screen(m)[:2]))
m.int(0x10, ax=0x0600, bx=0x0700, cx=0, dx=0x184F)
check('V11 AH=06 AL=0 clears the whole window', all(row.strip() == '' for row in screen(m)))
m.int(0x10, ax=0x0501)
check('V12 AH=05 page 1: BDA 62h=1, 4Eh=1000h, CRTC start = 0800h', bda(0x62, 1) == 1 and bda(0x4E) == 0x1000 and (m.crtc[0x3D4][0x0C] << 8 | m.crtc[0x3D4][0x0D]) == 0x800, f'{bda(0x4E):X}')
m.int(0x10, ax=0x0500)
m.uc.mem_write(0x600, b'AB\x07C')
m.int(0x10, ax=0x1301, bx=0x0009, cx=4, dx=0x0505, bp=0x600, es=0)
got = m.mem(0xB8000 + 5 * 160 + 10, 6)
check('V13 AH=13 string attr 09 (BEL ignored), cursor ends col 8', got == bytes([0x41, 9, 0x42, 9, 0x43, 9]) and m.int(0x10, ax=0x0300)['dx'] == 0x0508, got.hex())
r = m.int(0x10, ax=0x0F00)
check('V14 AH=0F: mode 3, 80 cols, page 0', r['ax'] == 0x5003 and (r['bx'] >> 8) == 0, f"ax={r['ax']:04X}")
m.int(0x10, ax=0x0200, bx=0, dx=0x004E)
tty(m, 'xyz')
check('V15 TTY wraps at column 80 to the next row', m.int(0x10, ax=0x0300)['dx'] == 0x0101, f"{m.int(0x10, ax=0x0300)['dx']:04X}")

# ---- MDA model
m = boot(cards=(0x3B4,))
M1_LEN = 0x800 if '-DNO_C1_VIDEO' in sys.argv[1:] else 0x4000      # C1: the regen length comes from the 1984 AT table (INT 1Dh +40h, mode 7 = index 3 = 4000h); the M4 handler had 800h, which has no source
check('M1 MDA detected: mode 7, 3B4, page size from the INT 1Dh table (C1; 800h in the M4 handler), shape 0B0C, equipment video bits 11', bda(0x49, 1) == 7 and bda(0x63) == 0x3B4 and bda(0x4C) == M1_LEN and bda(0x60) == 0x0B0C and (bda(0x10) >> 4 & 3) == 3,
      f'mode={bda(0x49,1)} eq={bda(0x10):04X}')
m.int(0x10, ax=0x0007)
tty(m, 'MONO')
check('M2 TTY writes to B000:0', m.mem(0xB0000, 8) == b'M\x07O\x07N\x07O\x07', m.mem(0xB0000, 8).hex())
m.int(0x10, ax=0x0003)
check('M3 AH=00 mode 3 on MDA stays mode 7 and clears', bda(0x49, 1) == 7 and m.mem(0xB0000, 2) == bytes([0x20, 0x07]))
m = boot()
check('N1 no card: BDA mode FFh, INT 10h returns, POST continues', int.from_bytes(m.mem(0x449, 1), 'little') == 0xFF and m.int(0x10, ax=0x0E41, bx=7) is not None)
sys.exit(1 if fails else 0)
