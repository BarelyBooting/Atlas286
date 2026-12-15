#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""A3 smoke suite: read the TEXT of an 86Box screenshot (tools/run-86box.ps1 -> build/86box-neat/run/shot.png) without OCR software.
Self-calibrating since 2026-10-25 (D202, the owner's AR-32): the glyph shapes are learned from a CALIBRATION screenshot, the screen of a test-only Atlas build
(-DCAL_SCREEN, src/core/post.asm cal_screen) that shows the characters 01h-FEh in a fixed layout (CAL_ROWS): row 2, columns 0-47 = 20h-4Fh; row 3,
columns 0-46 = 50h-7Eh; row 4, columns 0-30 = 01h-1Fh; row 5, columns 0-79 = 7Fh-CEh; row 6, columns 0-47 = CFh-FEh; every other cell blank, no cursor.
00h and FFh are left out (they draw blank).  Widened 2026-10-31 (D268) so the box-drawing and arrow cells of a DOS full-screen program (MS-DOS EDIT, the
s1/edit rows) can be read.  Superseded 2026-10-31: the layout was rows 2-3 only (20h-7Eh), and every cell outside it came out '?'.  Nothing is read from any ROM file and no glyph is typed here: the shapes 86Box draws come from
its video BIOS, a test payload, and are only observed on its output.  They are learned per text-mode cell size and kept in memory only, never written.
  - A calibration screen that does not show exactly that layout (shifted, a missing or repeated glyph, a non-blank cell elsewhere) is REFUSED.
    For the codes outside 21h-7Eh two things are allowed and recorded instead: a code whose cell draws no foreground (a full block is one colour in the
    first 8 columns) is a blank code (at most MAX_EXT_BLANK of them, else REFUSED), and two such codes that draw the same mask (an inverse glyph and its
    plain twin, read by the cell's majority colour) are both AMBIGUOUS and decode as '?'.  An outside code that draws a 21h-7Eh shape is REFUSED.
  - A cell whose shape was not seen in calibration decodes as '?', never as the nearest shape.
  - read_text() without a calibration raises CalibrationMissing: a judge must never read text it was not calibrated for.
Where the calibration comes from: calibrate(png) explicitly, or the screenshot named by $ATLAS_CAL_PNG (tools/calscreen.py makes one).
Superseded 2026-10-25: the module loaded the IBM VGA BIOS font from 86Box's ROM set (roms/video/vga/ibm_vga.bin) and located it by two glyph patterns typed
here; both are gone (D201, D202).
Also: graphics_signature() for the Windows 3.x Program Manager (colour signature, a heuristic: documented as such, never the only evidence of a row).
Usage: python tools/smoke_screen.py <shot.png> [--cal CAL.png] [--grep REGEX]   prints the 25 text rows (or exits 1 when --grep finds nothing)."""
import sys, re, os, hashlib
import numpy as np
from PIL import Image

CELL_VGA = (9, 16)            # (width, height) of one text cell in 86Box's 720x400 VGA text mode; the first 8 columns carry the glyph
DEFAULT_ORIGIN = (3, 73)      # where run-86box.ps1's window puts the 720x400 text area in shot.png (a calibration screen must sit exactly there)
CAL_ROWS = {2: (0x20, 0x4F), 3: (0x50, 0x7E), 4: (0x01, 0x1F), 5: (0x7F, 0xCE), 6: (0xCF, 0xFE)}   # the -DCAL_SCREEN layout: row -> (first, last code), from column 0
CORE = range(0x21, 0x7F)      # the printable ASCII shapes: every one must be present and distinct
MAX_EXT_BLANK = 4             # outside codes allowed to draw blank (D268)
# The Unicode spelling of CP437's graphics for 01h-1Fh and 7Fh (80h-FEh come from Python's cp437 codec); a spelling, not a glyph shape.
_LOW = '☺☻♥♦♣♠•◘○◙♂♀♪♫☼►◄↕‼¶§▬↨↑↓→←∟↔▲▼'


def char(code):
    """the text a decoded code reads as: ASCII for 20h-7Eh, CP437's Unicode spelling otherwise"""
    if 0x20 <= code <= 0x7E:
        return chr(code)
    if code == 0x7F:
        return '⌂'
    if code < 0x20:
        return _LOW[code - 1]
    return bytes([code]).decode('cp437')


class CalibrationRefused(Exception):
    pass


class CalibrationMissing(Exception):
    pass


class Calibration:
    def __init__(self, cell, origin, shapes, source):
        self.cell, self.origin, self.source = cell, origin, source
        self.shapes = shapes                    # bytes(mask) -> code (None for an ambiguous shape), codes 01h-FEh except 20h (the blank cell)
        self.blank_codes, self.ambiguous = [], []
        self.F = np.array([np.frombuffer(k, dtype=np.uint8) for k in shapes], dtype=np.int32)
        self.codes = list(shapes.values())


_CAL = {}                     # cell size -> Calibration (in memory only)


def _grid(arr, x0, y0, cell, rows=25, cols=80):
    cw, chh = cell
    h, w = rows * chh, cols * cw
    if x0 < 0 or y0 < 0 or y0 + h > arr.shape[0] or x0 + w > arr.shape[1]:
        return None
    return arr[y0:y0 + h, x0:x0 + w].reshape(rows, chh, cols, cw, 3).transpose(0, 2, 1, 3, 4)


def _fgmask(cell):
    """cell (h, w, 3): foreground mask of the first 8 columns = pixels that differ from the cell's most common colour (the background)."""
    flat = cell[:, :8].reshape(-1, 3)
    vals, counts = np.unique(flat, axis=0, return_counts=True)
    bg = vals[counts.argmax()]
    return (np.abs(flat.astype(int) - bg.astype(int)).sum(axis=1) > 60).reshape(cell.shape[0], 8), len(vals)


def calibrate(png, cell=CELL_VGA, origin=DEFAULT_ORIGIN):
    """learn the glyph shapes from a -DCAL_SCREEN screenshot; REFUSES (CalibrationRefused) anything but the exact layout. Returns the Calibration and keeps it for this cell size."""
    arr = np.asarray(Image.open(png).convert("RGB"))
    g = _grid(arr, origin[0], origin[1], cell)
    if g is None:
        raise CalibrationRefused('%s: the 80x25 text area does not fit at %s' % (png, origin))
    want = {}
    for r, (a, b) in CAL_ROWS.items():
        for k in range(a, b + 1):
            want[(r, k - a)] = k
    shapes, bad, blanks, amb, ambig = {}, [], [], {}, []
    for r in range(25):
        for c in range(80):
            m, nv = _fgmask(g[r, c])
            code = want.get((r, c))
            blank = nv < 2 or not m.any()
            if code is None or code == 0x20:
                if not blank:
                    bad.append('cell %d,%d should be blank' % (r, c))
                continue
            if blank:
                if code in CORE:
                    bad.append('cell %d,%d should hold %02Xh' % (r, c, code))
                else:
                    blanks.append(code)
                continue
            k = bytes(m.astype(np.uint8).reshape(-1))
            if k in shapes or k in amb:
                other = shapes.get(k, amb.get(k))
                if code in CORE or other in CORE:
                    bad.append('%02Xh draws the same shape as %02Xh' % (code, other))
                else:                                   # two outside codes, one mask: neither can be read
                    amb[k] = other; shapes.pop(k, None); ambig += [x for x in (other, code) if x not in ambig]
                continue
            shapes[k] = code
        if len(bad) > 8:
            break
    if len(blanks) > MAX_EXT_BLANK:
        bad.append('%d outside codes draw blank (%s), more than %d' % (len(blanks), ' '.join('%02Xh' % x for x in blanks), MAX_EXT_BLANK))
    core = sum(1 for v in shapes.values() if v in CORE)
    if bad or core != len(CORE):
        raise CalibrationRefused('%s is not the -DCAL_SCREEN layout at %s: %s' % (png, origin, '; '.join(bad[:6]) or '%d of %d ASCII shapes' % (core, len(CORE))))
    for k in amb:
        shapes[k] = None
    cal = Calibration(cell, origin, shapes, '%s sha256 %s' % (png, hashlib.sha256(open(png, 'rb').read()).hexdigest()[:16]))
    cal.blank_codes, cal.ambiguous = blanks, sorted(ambig)
    _CAL[cell] = cal
    return cal


def calibration(cell=CELL_VGA):
    if cell not in _CAL and os.environ.get('ATLAS_CAL_PNG'):
        calibrate(os.environ['ATLAS_CAL_PNG'], cell)
    if cell not in _CAL:
        raise CalibrationMissing('no calibration for cell %dx%d: call calibrate(png) or set ATLAS_CAL_PNG (tools/calscreen.py)' % cell)
    return _CAL[cell]


def _decode(cal, m):
    d = np.abs(cal.F - m.reshape(-1).astype(np.int32)).sum(axis=1)
    k = int(d.argmin())
    return cal.codes[k] if d[k] == 0 else None          # exact only: an unseen shape is unknown, never the nearest


def _exact_cells(cal, g, rows):
    ex = 0
    for r in range(rows):
        for c in range(g.shape[1]):
            m, nv = _fgmask(g[r, c])
            if nv >= 2 and m.any() and _decode(cal, m) is not None:
                ex += 1
    return ex


def find_origin(arr, cal):
    """the pixel offset of the 80x25 text area: the one where the most cells equal a calibrated shape exactly (searched, not typed)."""
    best = (-1, None)
    for y0 in range(40, 130):
        for x0 in range(0, 14):
            g = _grid(arr, x0, y0, cal.cell, rows=3)
            if g is None:
                continue
            sc = _exact_cells(cal, g, 3)
            if sc > best[0]:
                best = (sc, (x0, y0))
    return best


def read_text(png, origin=None, rows=25, cols=80, search=True, cal=None):
    """-> (list of row strings, number of unmatched non-blank cells, origin, exact-cell count). A cell not seen in calibration comes out '?'."""
    cal = cal or calibration()
    arr = np.asarray(Image.open(png).convert("RGB"))
    if origin is None:
        g0 = _grid(arr, DEFAULT_ORIGIN[0], DEFAULT_ORIGIN[1], cal.cell, rows=4, cols=cols)
        if g0 is not None and _exact_cells(cal, g0, 4) >= 20:
            origin = DEFAULT_ORIGIN
    if origin is None and not search:
        return None, None, None, 0
    if origin is None:
        sc, origin = find_origin(arr, cal)
        if origin is None or sc < 3:
            return None, None, None, 0
    g = _grid(arr, origin[0], origin[1], cal.cell, rows, cols)
    if g is None:                               # the searched origin fits the first rows but not the whole text area
        return None, None, None, 0
    out, unk, exact = [], 0, 0
    for r in range(rows):
        line = []
        for c in range(cols):
            m, nv = _fgmask(g[r, c])
            if nv < 2 or not m.any():
                line.append(" "); continue
            k = _decode(cal, m)
            if k is None:
                line.append("?"); unk += 1
            else:
                line.append(char(k)); exact += 1
        out.append("".join(line).rstrip())
    return out, unk, origin, exact


def is_blank(png):
    """True when the window's client area (below the toolbar) is all near-black: the machine drew nothing."""
    arr = np.asarray(Image.open(png).convert("RGB"))
    return int(arr[DEFAULT_ORIGIN[1]:-30, 2:-2].max()) < 40


def is_program_manager(png):
    """True when the screenshot looks like Windows 3.x Program Manager: much silver and white, some navy title bar. A colour heuristic (could-not-prove: it cannot read the window title), so the Windows row also needs the DOS prompt to be absent."""
    g = graphics_signature(png)
    return g["silver"] > 0.25 and g["white"] > 0.15 and g["navy"] > 0.01, g


def graphics_signature(png):
    """Windows 3.x Program Manager colour signature: a large silver (C0C0C0-ish) client area, a dark blue title bar (000080-ish), white menu bar. Heuristic: returns the three fractions of the 640x480 client area."""
    arr = np.asarray(Image.open(png).convert("RGB")).astype(int)
    h, w, _ = arr.shape
    def frac(pred): return float(pred.sum()) / (h * w)
    silver = (abs(arr[:, :, 0] - 194) < 14) & (abs(arr[:, :, 1] - 198) < 14) & (abs(arr[:, :, 2] - 202) < 14)
    navy = (arr[:, :, 0] < 40) & (arr[:, :, 1] < 40) & (abs(arr[:, :, 2] - 170) < 30)
    white = (arr[:, :, 0] > 235) & (arr[:, :, 1] > 235) & (arr[:, :, 2] > 235)
    return {"silver": frac(silver), "navy": frac(navy), "white": frac(white)}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    png = sys.argv[1]
    if "--cal" in sys.argv:
        calibrate(sys.argv[sys.argv.index("--cal") + 1])
    try:
        rows, unk, origin, exact = read_text(png)
    except (CalibrationMissing, CalibrationRefused) as e:
        print("CALIBRATION:", e); sys.exit(2)
    if rows is None:
        print("NO-TEXT (no 80x25 text area found)"); sys.exit(2)
    if "--grep" in sys.argv:
        pat = re.compile(sys.argv[sys.argv.index("--grep") + 1])
        hit = [r for r in rows if pat.search(r)]
        print("\n".join(hit)); sys.exit(0 if hit else 1)
    print("\n".join(rows)); print(f"[origin {origin} unmatched {unk} exact {exact}]")
