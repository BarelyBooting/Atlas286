#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""C1 / D18 V2, D74: the documentation pictures of the Atlas 8x8 font, generated from the font source and nothing else.
   python tools/c1/fontsheet.py            write docs/FONT-SHEET-8x8.png (all 128 glyphs, 00h-7Fh) and docs/FONT-SAMPLE-8x8.png (a text sample)
   python tools/c1/fontsheet.py --check    regenerate in memory and compare byte for byte with the committed pictures: PASS, or FAIL and exit 1
   --src <file>                            read another font source (used to drive --check RED with a changed glyph)
Every pixel, the hex labels included, is drawn with the Atlas font itself: no other font is used, so the pictures carry nothing of anyone else's.
The PNG writer is the few lines below (zlib only, fixed settings), so the bytes depend only on the source and this file, never on an image library's version."""
import pathlib, struct, sys, zlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import mkfont

ROOT = mkfont.ROOT
SHEET = ROOT / 'docs' / 'FONT-SHEET-8x8.png'
SAMPLE = ROOT / 'docs' / 'FONT-SAMPLE-8x8.png'
BG, GRID, INK, LABEL, TEXT = (12, 12, 16), (45, 45, 55), (120, 230, 140), (150, 150, 165), (200, 200, 200)
SAMPLE_LINES = ['Atlas 286 (universal) 8x8 font, 00h-7Fh',
                'The quick brown fox jumps over the lazy dog.',
                'THE QUICK BROWN FOX: 0123456789 !?@#$%&*()[]{}<>']


def png(w, h, px):
    """px: list of h rows, each a list of w (r, g, b) -> PNG bytes (8-bit RGB, filter 0, zlib level 9)"""
    raw = b''.join(b'\x00' + bytes(c for p in row for c in p) for row in px)
    def chunk(t, d): return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw, 9)) + chunk(b'IEND', b''))


class Canvas:
    def __init__(self, w, h, bg):
        self.w, self.h, self.px = w, h, [[bg] * w for _ in range(h)]

    def rect(self, x0, y0, x1, y1, c):  # filled, inclusive
        for y in range(max(y0, 0), min(y1, self.h - 1) + 1):
            self.px[y][max(x0, 0):min(x1, self.w - 1) + 1] = [c] * (min(x1, self.w - 1) + 1 - max(x0, 0))

    def frame(self, x0, y0, x1, y1, c):
        self.rect(x0, y0, x1, y0, c); self.rect(x0, y1, x1, y1, c); self.rect(x0, y0, x0, y1, c); self.rect(x1, y0, x1, y1, c)

    def glyph(self, rows, x0, y0, s, c):
        for y, r in enumerate(rows):
            for x, b in enumerate(r):
                if b == '#':
                    self.rect(x0 + x * s, y0 + y * s, x0 + x * s + s - 1, y0 + y * s + s - 1, c)

    def text(self, glyphs, t, x0, y0, s, c):
        for i, ch in enumerate(t):
            self.glyph(glyphs[ord(ch)][2], x0 + i * 8 * s, y0, s, c)


def sheet(glyphs):
    S, PAD, LS = 6, 6, 2                    # glyph scale, gap, label scale
    cw, ch = 8 * S + 2 * PAD, 8 * S + 2 * PAD + 8 * LS + 4
    cv = Canvas(16 * cw + 20, 8 * ch + 20, BG)
    for code, name, rows in glyphs:
        x0, y0 = 10 + (code % 16) * cw + PAD, 10 + (code // 16) * ch + PAD
        cv.frame(x0 - 1, y0 - 1, x0 + 8 * S, y0 + 8 * S, GRID)
        cv.glyph(rows, x0, y0, S, INK)
        cv.text(glyphs, '%02X' % code, x0, y0 + 8 * S + 4, LS, LABEL)
    return png(cv.w, cv.h, cv.px)


def sample(glyphs):
    S = 3
    cv = Canvas(max(map(len, SAMPLE_LINES)) * 8 * S + 24, len(SAMPLE_LINES) * 10 * S + 24, (0, 0, 0))
    for i, t in enumerate(SAMPLE_LINES):
        cv.text(glyphs, t, 12, 12 + i * 10 * S, S, TEXT)
    return png(cv.w, cv.h, cv.px)


def main(argv):
    src = pathlib.Path(argv[argv.index('--src') + 1]) if '--src' in argv else mkfont.SRC
    try:
        g = mkfont.load(src)
    except ValueError as e:
        sys.exit(f'FONT SOURCE INVALID: {e}')
    want = {SHEET: sheet(g), SAMPLE: sample(g)}
    if '--check' in argv:
        bad = 0
        for p, b in want.items():
            have = p.read_bytes() if p.exists() else None
            ok = have == b
            bad += not ok
            print('%s %s%s' % ('PASS' if ok else 'FAIL', p.relative_to(ROOT).as_posix(),
                               '' if ok else (' (absent)' if have is None else ' (differs from the font source: run python tools/c1/fontsheet.py)')))
        return 1 if bad else 0
    for p, b in want.items():
        p.write_bytes(b)
        print(f'{p.relative_to(ROOT).as_posix()}: {len(b)} bytes')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
