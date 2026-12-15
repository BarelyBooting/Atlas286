# SPDX-License-Identifier: MIT
"""M18 video items of the 1.0rc gap audit (D176 Tier 1c), each with its M18_NO_* switch as its RED (D178).  Unicorn, both boards.  Nothing here ran on iron.

  IS09a  bench IS-09: when the first option ROM of phase 1 (the C000 video ROMs) is called, INT 1Dh already points at the built-in video parameter table
         (F000:c1_vpt_tab), as the IBM AT POST leaves it.  RED: -DM18_NO_IS09 (M17: still the IRET default then) fails.
  IS09b  bench IS-09: with an EGA/VGA-shaped ROM at C000 (it keeps INT 10h and moves Atlas's to INT 42h), a MODE MONO call chained through INT 42h (40:10
         bits 4-5 = 11, AX = 0007h) with 40:63 left at 3D4h programs the MDA's 6845 (3B4h/3B5h), sets 40:63 = 3B4h and writes nothing to 3D4h/3D5h.
         RED: -DM18_NO_IS09 (M17: the CRTC from 40:63) programs 3D4h.

Usage: python tests/test_m18_video.py [pb686|86box-neat]     exit 1 on a FAIL or a RED not caught."""
import sys, os, subprocess, tempfile, pathlib, collections
sys.path.insert(0, 'tests')
from harness import *

BOARDS = [a for a in sys.argv[1:] if a in ('pb686', '86box-neat')] or ['pb686', '86box-neat']
tally = collections.Counter()


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', ' / '.join(str(msg).splitlines())[:300])


def red(name, ok, msg=''):
    tally['RED-CAUGHT' if ok else 'RED-MISSED'] += 1
    print('PASS RED' if ok else 'FAIL RED', name, '|', ' / '.join(str(msg).splitlines())[:300])


VROM_SRC = '''org 0
        db 0x55, 0xAA, 4
        push ds
        xor ax, ax
        mov ds, ax
        mov ax, [0x40]
        mov [0x108], ax
        mov ax, [0x42]
        mov [0x10A], ax
        mov word [0x40], h10
        mov [0x42], cs
        pop ds
        retf
h10:    iret
        times 2047 - ($ - $$) db 0
        db 0
'''


def vrom():
    d = pathlib.Path(tempfile.mkdtemp())
    (d / 'v.asm').write_text(VROM_SRC)
    subprocess.run([NASM, '-f', 'bin', str(d / 'v.asm'), '-o', str(d / 'v.bin')], check=True, capture_output=True)
    b = bytearray((d / 'v.bin').read_bytes())
    b[-1] = (-sum(b[:-1])) & 255
    return bytes(b)


class CM(Machine):
    """harness machine with a log of every OUT to the two 6845 index/data pairs"""
    def __init__(s, *a, **k):
        s.crtc_out = []
        super().__init__(*a, **k)
    def _out(s, uc, port, size, val, ud):
        if port in (0x3B4, 0x3B5, 0x3D4, 0x3D5): s.crtc_out.append((port, val & 0xFF))
        return super()._out(uc, port, size, val, ud)


_cache = {}
def img_of(board, defs):
    k = (board, defs)
    if k not in _cache: _cache[k] = build(defs, board=board)
    return _cache[k]


def sc_is09a(board, defs):
    img, syms = img_of(board, defs)
    m = CM(img, syms, cmos_default(), ram_kb=640)
    m.add_card(0x3D4)
    seen = []
    a = 0xF0000 + syms['scan_begin']
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: seen.append(bytes(m.mem(0x1D * 4, 4))) if not seen else None, None, a, a)
    m.boot(0xF0000 + syms['post_setup_hook'], max_insn=40_000_000)
    want = syms['c1_vpt_tab'].to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little')
    got = seen[0] if seen else None
    return got == want, 'INT 1Dh at the first scan_begin: %s (want F000:%04X)' % ('%04X:%04X' % (int.from_bytes(got[2:], 'little'), int.from_bytes(got[:2], 'little')) if got else 'never reached', syms['c1_vpt_tab'])


def sc_is09b(board, defs):
    img, syms = img_of(board, defs)
    m = CM(img, syms, cmos_default(), ram_kb=640)
    m.add_card(0x3D4); m.add_card(0x3B4)
    m.extra.append((0xC0000, vrom()))
    m.boot(0xF0000 + syms['post_setup_hook'], max_insn=40_000_000)
    v42 = (int.from_bytes(m.mem(0x10A, 2), 'little'), int.from_bytes(m.mem(0x108, 2), 'little'))
    v10 = int.from_bytes(m.mem(0x42, 2), 'little')
    eq = int.from_bytes(m.mem(0x410, 2), 'little')
    m.uc.mem_write(0x410, ((eq & ~0x30) | 0x30).to_bytes(2, 'little'))       # MODE MONO: the equipment word says monochrome
    m.uc.mem_write(0x463, (0x3D4).to_bytes(2, 'little'))                      # as a VGA BIOS leaves it
    m.crtc_out.clear()
    m.int(0x42, ax=0x0007, max_insn=2_000_000)
    p63 = int.from_bytes(m.mem(0x463, 2), 'little')
    mono = [p for p, _ in m.crtc_out if p in (0x3B4, 0x3B5)]
    col = [p for p, _ in m.crtc_out if p in (0x3D4, 0x3D5)]
    ok = v10 == 0xC000 and v42[0] == 0xF000 and p63 == 0x3B4 and mono and not col
    return ok, 'INT 10h seg %04X, INT 42h %04X:%04X; after INT 42h AX=0007h: 40:63=%04X, writes to 3B4h/3B5h %d, to 3D4h/3D5h %d' % (v10, v42[0], v42[1], p63, len(mono), len(col))


for board in BOARDS:
    for item, fn, what in (('IS09a', sc_is09a, 'INT 1Dh is the built-in video parameter table before the C000 video ROM is called'),
                           ('IS09b', sc_is09b, 'under an EGA/VGA-shaped ROM, MODE MONO chained through INT 42h programs the MDA (3B4h), not 3D4h')):
        ok, msg = fn(board, ())
        check(f'{item} [{board}] {what} (bench IS-09)', ok, msg)
        ok, msg = fn(board, ('-DM18_NO_IS09',))
        red(f'{item} [{board}] -- fails with -DM18_NO_IS09 (M17)', not ok, msg)

print(dict(tally))
sys.exit(1 if tally['FAIL'] or tally['RED-MISSED'] else 0)
