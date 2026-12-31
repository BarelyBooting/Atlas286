# SPDX-License-Identifier: MIT
"""Guard for D63 item 2 (the F1 lesson): every screen assertion in the test suite checks character AND attribute.
Two parts, no ROM, no emulator (evidence label U, pure Python):
  H  the shared reader tests/screen.py, driven in BOTH directions with fixtures that have F1's defect shape (model text written with attribute 00 among 1Fh cells:
     the characters are right, the attribute is wrong) -> has / row_text / wrong_attr must catch it; the unbroken twin must pass; the implicit text-only paths
     (`in`, indexing, iteration, a missing or short reason) must raise.
  G  the static guard: no test file may read video memory as text only (a `[0::2]` / `[::2]` slice, a `.text_noattr(` / `.bytes_noattr(` / `.rows_noattr(` call)
     without the explicit opt-out: a `# screen-textonly: <reason>` marker on the same line (raw slices) or a literal reason string of >= 12 characters (helper calls).
     RED fixtures: files that must be flagged, and their marked twins that must not.
Usage: python tests/test_screen_asserts.py
Population (derived, printed): the files scanned, the raw-slice lines, the opt-out calls and their reasons."""
import sys, re, pathlib, tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import screen as S

ROOT = pathlib.Path(__file__).resolve().parent.parent
fails = []


def check(name, ok, why=''):
    print(('PASS ' if ok else 'FAIL ') + name + ((' [' + why + ']') if why and not ok else ''))
    if not ok: fails.append(name)


def cells(rows, default_attr=0x1F):
    """build an 80x25 screen from {(row, col): (text, attr)}"""
    raw = bytearray(b' \x1f' * (80 * 25)); raw[1::2] = bytes([default_attr]) * (80 * 25)
    for (r, c), (txt, at) in rows.items():
        for i, ch in enumerate(txt):
            raw[(r * 80 + c + i) * 2] = ord(ch); raw[(r * 80 + c + i) * 2 + 1] = at
    return S.Screen(raw)


# ------------------------------------------------------------------------------------------------ H: the reader
MODEL = 'Hard disk 0: ATLAS TEST DISK'
good = cells({(5, 3): (MODEL, 0x1F)})
f1 = cells({(5, 3): (MODEL, 0x00)})                       # F1's shape: right characters, attribute 00 beside 1F cells
part = cells({(5, 3): (MODEL[:10], 0x1F), (5, 13): (MODEL[10:], 0x00)})
check('H1 twin: the good screen has the text with the clear attribute (CLEAR = the screen\'s blank-cell attribute 1Fh)', good.has(MODEL, S.CLEAR))
check('H2 RED: the F1-shaped screen (model text attribute 00 among 1Fh cells) fails has(...)', not f1.has(MODEL, S.CLEAR) and f1.wrong_attr(MODEL, S.CLEAR))
check('H3 RED: a text whose LAST characters have the wrong attribute fails has(...)', not part.has(MODEL, S.CLEAR))
check('H4 the characters alone are right on the F1 screen: a text-only check would have PASSED it (that is the defect)', f1.lacks(MODEL) is False)
check('H5 row_text: the F1-shaped row reads as NUL where the attribute is wrong (so a text comparison fails), the good row reads whole',
      f1.row_text(5, S.CLEAR)[3:3 + len(MODEL)] != MODEL and good.row_text(5, S.CLEAR)[3:3 + len(MODEL)] == MODEL)
check('H6 has() accepts an explicit attribute and a set; a different attribute fails', good.has(MODEL, 0x1F) and good.has(MODEL, {0x1F, 0x30}) and not good.has(MODEL, 0x30))
check('H7 same_cells compares attributes too: the F1 screen differs from the good screen although the characters are identical', not good.same_cells(f1) and good.same_cells(cells({(5, 3): (MODEL, 0x1F)})))
for nm, fn in (('`in`', lambda: 'x' in good), ('indexing', lambda: good[0]), ('iteration', lambda: list(good))):
    try: fn(); ok = False
    except TypeError: ok = True
    check('H8 RED: %s on a Screen raises (there is no implicit text-only path)' % nm, ok)
for nm, fn in (('no reason', lambda: good.text_noattr('')), ('short reason', lambda: good.text_noattr('because')), ('rows no reason', lambda: good.rows_noattr(' '))):
    try: fn(); ok = False
    except ValueError: ok = True
    check('H9 RED: a text-only read with %s is refused' % nm, ok)
n0 = len(S.OPT_OUTS); t = good.text_noattr('failure-detail text only, not an assertion')
check('H10 twin: a text-only read with a real reason works and is recorded in OPT_OUTS', len(S.OPT_OUTS) == n0 + 1 and MODEL in t)
mono = S.setup_attrs(True); colour = S.setup_attrs()
check('H11 setup_attrs is derived from src/setup/setup.asm (colour %r, mono %r), three distinct values each, colour != mono' % (colour, mono), len(set(colour)) == 3 and len(set(mono)) == 3 and colour != mono)
setup_row = cells({(4, 4): ('Boot order', colour[0]), (5, 4): ('Date', colour[1])}, default_attr=colour[0])
check('H12 setup_any row_text: a Setup row with one of Setup\'s attributes reads whole', setup_row.row_text(4, S.setup_any())[4:14] == 'Boot order' and setup_row.row_text(5, S.setup_any())[4:8] == 'Date')
bad_row = cells({(4, 4): ('Boot order', 0x00)}, default_attr=colour[0])
check('H13 RED: the same row with attribute 00 does NOT read as "Boot order" (Setup attributes: %s)' % sorted(S.setup_any()), bad_row.row_text(4, S.setup_any())[4:14] != 'Boot order')

# ------------------------------------------------------------------------------------------------ G: the static guard
SLICE = re.compile(r'\[\s*0?\s*::\s*2\s*\]')
MARK = re.compile(r'#\s*screen-textonly:\s*(\S.{11,})')
NOATTR = re.compile(r'\.(?:text|bytes|rows)_noattr\(\s*(?:(?P<q>[\'"])(?P<r>.*?)(?P=q))?')
# ROM-image even/odd chip splits are not screens: the files that do them, with the reason (they never mention video memory; checked below)
ROM_SPLIT_FILES = {'test_m12_release.py': 'splits a combined ROM image into its even (U41) and odd (U40) chip files',
                   'test_m14_t6r.py': 'splits a combined ROM image into its even (U41) and odd (U40) chip files, and sums the lanes of a PB686 image',
                   'test_m16_bench.py': 'splits a forged ROM image into the even (U41) and odd (U40) files of a fake burn folder (D120 bench lane, added 2026-10-22)',
                   'test_newboard_identity.py': 'checks that the even and odd files of a built ROM re-form the combined image',
                   'test_romsplit.py': 'feeds tools/romsplit.py ROM images and checks which bytes go to which chip file'}


def scan_text(src, name):
    """-> list of (line number, why) violations in one source text"""
    out = []
    for n, line in enumerate(src.splitlines(), 1):
        code = line.split('#', 1)[0] if '# screen-textonly' in line else line
        if SLICE.search(code) and not MARK.search(line):
            out.append((n, 'raw [0::2] slice (text-only video read?) without a `# screen-textonly: <reason>` marker'))
        for m in NOATTR.finditer(line):
            if not (m.group('r') and len(m.group('r').strip()) >= 12):
                out.append((n, '*_noattr( call without a literal reason of >= 12 characters'))
    return out


def scan_dir(d, skip=()):
    res = {}
    for f in sorted(pathlib.Path(d).glob('*.py')):
        if f.name in skip: continue
        v = scan_text(f.read_text(encoding='utf-8', errors='replace'), f.name)
        if f.name in ROM_SPLIT_FILES and not re.search(r'0xB[08]000|Screen', f.read_text(encoding='utf-8', errors='replace')):
            v = []      # a ROM chip split in a file that never touches video memory
        if v: res[f.name] = v
    return res


tests_dir = ROOT / 'tests'
files = sorted(p.name for p in tests_dir.glob('*.py') if p.name not in ('screen.py', 'test_screen_asserts.py'))
real = scan_dir(tests_dir, skip=('screen.py', 'test_screen_asserts.py'))
check('G1 population: %d test files scanned (derived by glob), none empty' % len(files), len(files) > 0)
check('G2 no test file reads video memory as text only without the explicit opt-out%s' % ('' if not real else ': ' + str(real)), not real, str(real))
n_raw = sum(len(SLICE.findall(l)) for f in files for l in (tests_dir / f).read_text(encoding='utf-8', errors='replace').splitlines())
n_marked = sum(1 for f in files for l in (tests_dir / f).read_text(encoding='utf-8', errors='replace').splitlines() if MARK.search(l))
n_calls = sum(len(NOATTR.findall(l)) for f in files for l in (tests_dir / f).read_text(encoding='utf-8', errors='replace').splitlines())
print('INFO  raw [0::2]/[::2] slices in tests/: %d (of which ROM chip splits: files %s); `# screen-textonly:` markers: %d; *_noattr( calls: %d' % (n_raw, sorted(ROM_SPLIT_FILES), n_marked, n_calls))

with tempfile.TemporaryDirectory() as td:
    td = pathlib.Path(td)
    cases = {
        'red_slice.py': ("x = bytes(m.mem(0xB8000, 4000)[0::2])\n", True),
        'red_slice2.py': ("row = bytes(m.uc.mem_read(0xB8000 + r * 160, 160))[::2].decode()\n", True),
        'red_short_reason.py': ("x = bytes(m.mem(0xB8000, 4000)[0::2])  # screen-textonly: short\n", True),
        'red_noattr_noreason.py': ("t = scr.text_noattr(why)\n", True),
        'red_noattr_short.py': ("t = scr.text_noattr('because')\n", True),
        'ok_marked.py': ("x = bytes(m.mem(0xB8000, 4000)[0::2])  # screen-textonly: the model's own text, no attribute contract here\n", False),
        'ok_noattr.py': ("t = scr.text_noattr('failure-detail text only, not an assertion')\n", False),
        'ok_helper.py': ("assert Screen.read(m).has('Boot order', CLEAR)\n", False),
    }
    for nm, (src, want_flag) in cases.items():
        (td / nm).write_text(src)
    got = scan_dir(td)
    for nm, (src, want_flag) in cases.items():
        check('G3 %s %s' % (('RED fixture ' if want_flag else 'twin fixture '), nm), (nm in got) == want_flag, 'flagged=%s' % (nm in got))

# the reasons actually used (derived from the source): printed, not asserted
reasons = []
for f in files:
    for n, l in enumerate((tests_dir / f).read_text(encoding='utf-8', errors='replace').splitlines(), 1):
        for m in NOATTR.finditer(l):
            if m.group('r'): reasons.append((f, n, m.group('r')))
        mk = MARK.search(l)
        if mk: reasons.append((f, n, mk.group(1)))
for f, n, r in reasons: print('INFO  opt-out %s:%d: %s' % (f, n, r))

print('\ntest_screen_asserts: %d FAIL' % len(fails))
sys.exit(1 if fails else 0)
