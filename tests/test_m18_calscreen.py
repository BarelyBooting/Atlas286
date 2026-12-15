# SPDX-License-Identifier: MIT
"""M18 AR-32 (D202): the self-calibrating screenshot reader (tools/smoke_screen.py) and the test-only calibration screen (-DCAL_SCREEN), both ways.
The glyphs here are SYNTHETIC (a pattern derived from each code by sha256): no font of anyone's is drawn or read.  Nothing here ran on iron or in 86Box.
  K1  a synthetic calibration screen in the exact layout is accepted: 253 shapes (01h-FEh except 20h and 00h/FFh; D268 widened it from 94, 21h-7Eh).
  K2  a screen drawn with the same shapes decodes exactly.
  K3  RED: the layout shifted one cell right, one row down, a repeated shape, or an extra non-blank cell is REFUSED (CalibrationRefused).
  K4  RED: a shape absent from calibration, and a shape one pixel off a calibrated one, decode as '?' (unknown), never as the nearest.
  K5  without a calibration read_text raises CalibrationMissing; the callers turn that into COULD-NOT-RUN (smoke.screen) or let it through
      (tools/e1/stage.gfx_shots, tools/e1/e1lib.screen_text) instead of counting or reading anything; a refused calibration FAILs the smoke row.
  K6  the reader opens no ROM: no ibm_vga / roms86 / typed glyph bytes in tools/smoke_screen.py.
  K9  (D268) RED: the old two-row layout (20h-7Eh only) is REFUSED; an outside code that draws an ASCII shape is REFUSED; more than MAX_EXT_BLANK blank
      outside codes is REFUSED; up to MAX_EXT_BLANK are accepted and listed; two outside codes with one mask are both ambiguous and read '?'.
  K10 (D268) box-drawing and arrow cells read as their CP437 characters (C4h as U+2500, 1Bh as U+2190); before D268 they read '?'.
  K11 (AR-91) RED: an unknown cell never counts as a match. A banner expecting DCh, on a screen whose DCh cell the reader cannot tell from DFh
      (ambiguous, '?'), is read by smoke.screen (not COULD-NOT-RUN) and FAILS smoke.boot_misses (the s1/boot assertion); without the cell it PASSes.
  K7  the CAL_SCREEN build (Unicorn, 86box-neat): video memory holds CAL_ROWS from column 0 (rows 2-6, 01h-FEh), every other cell blank,
      the cursor is off (CRTC start register bit 5 set by INT 10h AH=01h CX=2000h), and the CPU halts in cal_screen.
  K8  the switch never reaches a release: tools/build.py --release with -DCAL_SCREEN is REFUSED and writes nothing; a plain build has no cal_screen
      symbol and a -DCAL_SCREEN build has it.
Usage: python tests/test_m18_calscreen.py     exit 1 on a FAIL."""
import sys, os, io, re, hashlib, pathlib, tempfile, subprocess, contextlib
import numpy as np
from PIL import Image
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests')); sys.path.insert(0, str(ROOT / 'tools')); sys.path.insert(0, str(ROOT / 'tools' / 'e1'))
import smoke_screen as S

fails = 0


def check(name, ok, msg=''):
    global fails
    fails += not ok
    print('PASS' if ok else 'FAIL', name, '|', ' / '.join(str(msg).splitlines())[:300])


CW, CH = S.CELL_VGA
OX, OY = S.DEFAULT_ORIGIN
FG, BG = (170, 170, 170), (0, 0, 0)


def glyph(code):
    """a 16x8 synthetic shape for `code`: distinct per code, never blank"""
    h = hashlib.sha256(b'atlas-synthetic-glyph-%d' % code).digest()
    bits = np.unpackbits(np.frombuffer(h[:16], dtype=np.uint8)).reshape(16, 8)
    bits[0, 0] = 1
    return bits


def screen(cells, extra=None):
    """cells: {(row, col): code or a 16x8 array}; returns a PNG path of a 740x500 picture with the text area at the default origin"""
    a = np.zeros((500, 740, 3), dtype=np.uint8)
    for (r, c), v in cells.items():
        g = glyph(v) if isinstance(v, int) else v
        y, x = OY + r * CH, OX + c * CW
        a[y:y + 16, x:x + 8][g.astype(bool)] = FG
    f = tempfile.NamedTemporaryFile(suffix='.png', delete=False); f.close()
    Image.fromarray(a).save(f.name)
    return f.name


def cal_cells(dc=0, dr=0):
    out = {}
    for r, (a, b) in S.CAL_ROWS.items():
        for k in range(a, b + 1):
            if k != 0x20:
                out[(r + dr, k - a + dc)] = k
    return out


def refused(png):
    try:
        S.calibrate(png); return False, 'accepted'
    except S.CalibrationRefused as e:
        return True, str(e)[:120]


tmp = []
good = screen(cal_cells()); tmp.append(good)
try:
    cal = S.calibrate(good); ok, msg = len(cal.shapes) == 253 and not cal.blank_codes and not cal.ambiguous, '%d shapes' % len(cal.shapes)
except S.CalibrationRefused as e:
    cal, ok, msg = None, False, e
check('K1 a synthetic calibration screen in the exact layout is accepted (253 shapes)', ok, msg)

text = 'Atlas 286 (universal) C:\\> dir /w ~!@#'
t = screen({(5, i): ord(ch) for i, ch in enumerate(text) if ch != ' '}); tmp.append(t)
rows, unk, origin, exact = S.read_text(t, cal=cal, origin=S.DEFAULT_ORIGIN)
check('K2 a screen drawn with the calibrated shapes decodes exactly', rows is not None and rows[5] == text and unk == 0, (rows[5] if rows else None, unk))

for label, cells in (('shifted one cell right', cal_cells(dc=1)), ('shifted one row down', cal_cells(dr=1)),
                     ('a repeated shape (41h drawn as 42h)', {**cal_cells(), (2, 0x41 - 0x20): 0x42}),
                     ('an extra non-blank cell', {**cal_cells(), (10, 10): 0x41})):
    p = screen(cells); tmp.append(p)
    r, why = refused(p)
    check('K3 RED: a calibration screen %s is REFUSED' % label, r, why)
S.calibrate(good)                                   # back to the good calibration

odd = glyph(0x41).copy(); odd[8, 3] ^= 1
p = screen({(4, 0): glyph(0x1C4), (4, 1): odd, (4, 2): 0x41}); tmp.append(p)       # 1C4h: a synthetic shape no code has (C4h is calibrated since D268)
rows, unk, origin, exact = S.read_text(p, cal=cal, origin=S.DEFAULT_ORIGIN)
check("K4 RED: an uncalibrated shape and a one-pixel-off 'A' decode as '?', a true 'A' as 'A'", rows is not None and rows[4].startswith('??A') and unk == 2, (rows[4][:4] if rows else None, unk))

old = screen({k: v for k, v in cal_cells().items() if k[0] in (2, 3)}); tmp.append(old)
r9a, why9a = refused(old)
r9b, why9b = refused(screen({**cal_cells(), (6, 0xE0 - 0xCF): 0x41}))
bl = cal_cells()
for code in (0xDB, 0xB1, 0x08, 0x0A):
    bl.pop([k for k, v in bl.items() if v == code][0])
p9c = screen(bl); tmp.append(p9c)
c9c = S.calibrate(p9c); ok9c = sorted(c9c.blank_codes) == [0x08, 0x0A, 0xB1, 0xDB]
bl5 = dict(bl); bl5.pop([k for k, v in bl5.items() if v == 0xB0][0])
r9d, why9d = refused(screen(bl5))
am = {**cal_cells(), (6, 0xD0 - 0xCF): 0xCF}                     # D0h drawn with CFh's shape
p9e = screen(am); tmp.append(p9e)
c9e = S.calibrate(p9e)
rows9, unk9, _, _ = S.read_text(screen({(10, 0): 0xCF, (10, 1): 0x41}), cal=c9e, origin=S.DEFAULT_ORIGIN)
ok9e = c9e.ambiguous == [0xCF, 0xD0] and rows9[10] == '?A' and unk9 == 1
check('K9 RED: the old 20h-7Eh layout, an outside code drawing an ASCII shape and 5 blank outside codes are REFUSED; 4 blanks are listed; a shared mask is ambiguous',
      r9a and r9b and ok9c and r9d and ok9e, (why9a[:60], why9b[:60], c9c.blank_codes, why9d[:60], c9e.ambiguous, rows9[10] if rows9 else None, unk9))
S.calibrate(good)
p10 = screen({(7, 0): 0xC4, (7, 1): 0xC4, (7, 2): 0x1B, (7, 3): 0xB3, (7, 4): 0x41}); tmp.append(p10)
rows10, unk10, _, _ = S.read_text(p10, cal=S.calibration(), origin=S.DEFAULT_ORIGIN)
check('K10 box-drawing and arrow cells read as CP437 text (C4h C4h 1Bh B3h 41h)', rows10 is not None and rows10[7] == '──←│A' and unk10 == 0,
      (ascii(rows10[7]) if rows10 else None, unk10))

saved, env = dict(S._CAL), os.environ.pop('ATLAS_CAL_PNG', None)
S._CAL.clear()
try:
    S.read_text(t); r5 = False
except S.CalibrationMissing:
    r5 = True
import smoke, stage, e1lib


class Row:
    def __init__(self): self.status = self.why = None
    def set(self, st, why): self.status, self.why = st, why


row = Row()
smoke.fresh = lambda png, t0: True
smoke.screen(pathlib.Path(t), 0, row)
cnr = row.status == smoke.CNR
d = pathlib.Path(tempfile.mkdtemp()); (d / 'x-t00001.png').write_bytes(pathlib.Path(t).read_bytes())
try:
    stage.gfx_shots(d, 'x'); g_raises = False
except S.CalibrationMissing:
    g_raises = True
try:
    e1lib.screen_text(t); e_raises = False
except S.CalibrationMissing:
    e_raises = True
os.environ['ATLAS_CAL_PNG'] = screen(cal_cells(dc=1)); tmp.append(os.environ['ATLAS_CAL_PNG'])
row2 = Row(); smoke.screen(pathlib.Path(t), 0, row2)
os.environ.pop('ATLAS_CAL_PNG')
if env is not None: os.environ['ATLAS_CAL_PNG'] = env
S._CAL.update(saved)
check('K5 no calibration: read_text raises; smoke.screen is COULD-NOT-RUN; gfx_shots and screen_text raise; a refused calibration FAILs the smoke row',
      r5 and cnr and g_raises and e_raises and row2.status == smoke.FAIL, (r5, row.status, g_raises, e_raises, row2.status))

# K11 (AR-91): an unknown cell never counts as a match. DCh and DFh share one mask (ambiguous); a boot screen whose expected banner holds DCh is
# read through smoke.screen (the freeze rows' reader) and judged by smoke.boot_misses (the s1/boot assertion): the row must FAIL, not skip.
am11 = {**cal_cells(), (6, 0xDF - 0xCF): 0xDC}                 # DFh drawn with DCh's shape
p11c = screen(am11); tmp.append(p11c)
c11 = S.calibrate(p11c)
ban = 'Atlas 286 X' + S.char(0xDC) + 'Y'
cells11 = {(0, i): ord(ch) for i, ch in enumerate('Atlas 286 X') if ch != ' '}
cells11[(0, 11)] = 0xDC; cells11[(0, 12)] = ord('Y')
for i, ch in enumerate('Starting MS-DOS...'):
    if ch != ' ': cells11[(2, i)] = ord(ch)
for i, ch in enumerate('C:\\>'):
    cells11[(4, i)] = ord(ch)
p11 = screen(cells11); tmp.append(p11)
class RowI(Row):                                              # smoke.screen records the unmatched count in row.info on a read
    def __init__(self): super().__init__(); self.info = {}


row11 = RowI(); txt11 = smoke.screen(pathlib.Path(p11), 0, row11)
miss11 = smoke.boot_misses(txt11, ban, 'dos') if txt11 is not None else None
st11 = smoke.FAIL if miss11 else smoke.PASS
cells11b = dict(cells11); cells11b.pop((0, 11)); cells11b.pop((0, 12))
row11b = RowI(); txt11b = smoke.screen(pathlib.Path(screen(cells11b)), 0, row11b)
ctl2 = smoke.boot_misses(txt11b, 'Atlas 286 X', 'dos') if txt11b is not None else None
check('K11 RED (AR-91): an expected DCh cell that the reader returns unknown FAILS the s1/boot assertion (read, not skipped); the same screen without the DCh cell PASSes',
      txt11 is not None and row11.status is None and txt11[0].startswith('Atlas 286 X?Y') and st11 == smoke.FAIL and miss11[0].startswith('banner')
      and c11.ambiguous == [0xDC, 0xDF] and ctl2 == [],
      ascii((txt11[0] if txt11 else None, row11.status, miss11, c11.ambiguous, ctl2)))
S.calibrate(good)

src = (ROOT / 'tools' / 'smoke_screen.py').read_text(encoding='utf-8')
code = '\n'.join(l for l in src.splitlines() if not l.lstrip().startswith('#'))
code = re.sub(r'"""[\s\S]*?"""', '', code)
check('K6 the reader opens no ROM and types no glyph bytes (no ibm_vga, roms86, fromhex in its code)', not re.search(r'ibm_vga|roms86|fromhex|toolpaths', code), '')

from harness import build, Machine, cmos_default
img, syms = build(('-DCAL_SCREEN',), board='86box-neat')
m = Machine(img, syms, cmos_default(), ram_kb=640)
m.add_card(0x3D4)
hl = [k for k in syms if k.startswith('cal_screen') and k.endswith('.hl')]
m.boot(0xF0000 + syms[hl[0]] if hl else 0xFFFFF, max_insn=40_000_000)
ip = (m.uc.reg_read(__import__('unicorn').x86_const.UC_X86_REG_CS) << 4) + m.uc.reg_read(__import__('unicorn').x86_const.UC_X86_REG_EIP)
vram = bytes(m.uc.mem_read(0xB8000, 4000))
ch = [vram[i * 2] for i in range(2000)]
want = [0x20] * 2000
for r, (a, b) in S.CAL_ROWS.items():
    for k in range(a, b + 1):
        want[r * 80 + k - a] = k
blank_ok = all((ch[i] in (0, 0x20)) == (want[i] == 0x20) for i in range(2000)) and all(ch[i] == want[i] for i in range(2000) if want[i] != 0x20)
cur = m.crtc.get(0x3D4, {})
cur_off = bool(cur[0x0A] & 0x20) if isinstance(cur, (dict, list)) and len(cur) > 0x0A else None
check('K7 the CAL_SCREEN build: rows 2-6 hold CAL_ROWS (01h-FEh) from column 0, every other cell blank, cursor off, CPU at cal_screen.hl',
      blank_ok and cur_off is not False and hl and ip == 0xF0000 + syms[hl[0]], ('cells ok' if blank_ok else 'cells wrong', 'cursor off' if cur_off else cur_off, hl, hex(ip)))

env = dict(os.environ, ATLAS_NASM_DEFS='-DCAL_SCREEN', ATLAS_BUILD_DATE='2026-10-25')
r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'build.py'), 'boards/86box-neat', '--release'], cwd=ROOT, env=env, capture_output=True, text=True)
img2, syms2 = build((), board='86box-neat')
check('K8 --release with -DCAL_SCREEN is REFUSED (nothing written); a plain build has no cal_screen, the CAL build has it',
      r.returncode != 0 and 'RELEASE REFUSED' in (r.stdout + r.stderr) and not any(k.startswith('cal_screen') for k in syms2) and 'cal_screen' in syms,
      (r.returncode, (r.stdout + r.stderr).strip()[-120:]))

for p in tmp:
    try: os.unlink(p)
    except OSError: pass
print('fails:', fails)
sys.exit(1 if fails else 0)
