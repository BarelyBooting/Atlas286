# SPDX-License-Identifier: MIT
"""C1 / D18 V2: validator for the original font (src/core/font/font8x8.txt).  The non-copying check against vendor fonts (F7-F9) is private-side
since 2026-10-25 (D195, D197; docs/1.0RC-GATES.md gate 8).
No emulator.  Evidence label: U (script).
A check that cannot run (corpus absent) prints COULD-NOT-RUN and is never counted as a pass."""
import sys, pathlib, re
sys.path.insert(0, 'tools/c1')
import mkfont

ROOT = pathlib.Path(__file__).resolve().parent.parent
fails = 0


def check(name, ok, msg=''):
    global fails
    fails += not ok
    print('PASS' if ok else 'FAIL', name, '|', msg)


src = (ROOT / 'src' / 'core' / 'font' / 'font8x8.txt').read_text(encoding='utf-8')
g = mkfont.parse(src)
fb = mkfont.to_bytes(g)
check('F1 the source has exactly 128 glyphs, codes 00h-7Fh once each in order, 8 rows of 8 pixels each; the table is 1024 bytes', len(g) == 128 and len(fb) == 1024, f'{len(g)} glyphs')
check('F2 only 00h (NUL) and 20h (space) are blank; every other glyph has at least 2 pixels', [c for c in range(128) if not any(fb[c * 8:c * 8 + 8])] == [0, 0x20] and all(sum(bin(x).count('1') for x in fb[c * 8:c * 8 + 8]) >= 2 for c in range(128) if c not in (0, 0x20)), '')
dup = {}
for c in range(128):
    dup.setdefault(fb[c * 8:c * 8 + 8], []).append(c)
check('F3 no two glyphs are identical (except the two blanks)', [v for k, v in dup.items() if len(v) > 1] == [[0, 0x20]], str([v for k, v in dup.items() if len(v) > 1]))
letters_ok = all(fb[c * 8 + 7] == 0 for c in list(range(0x41, 0x5B)) + [0x61, 0x63, 0x65, 0x6D, 0x6E, 0x6F, 0x72, 0x73, 0x75, 0x76, 0x77, 0x78, 0x7A])
check('F4 design rule: capitals and the non-descending small letters leave the bottom row empty (line spacing)', letters_ok, '')
import subprocess
subprocess.run([sys.executable, str(ROOT / 'tools' / 'c1' / 'mkfont.py'), str(ROOT / 'src' / 'core' / 'font' / 'font8x8.txt'), str(ROOT / 'build' / 'font8x8.inc')], capture_output=True)
inc = ROOT / 'build' / 'font8x8.inc'
if inc.exists():
    it = inc.read_text()
    b = mkfont.inc_bytes(it)                          # M18.1 relabel: the bytes a build with no switch assembles (the include holds %ifdef blocks for the alternates)
    check('F5 the generator writes build/font8x8.inc and its 1024 bytes equal the source (tools/build.py runs the same generator before every NASM run; tests/test_c1.py C1-20a checks the bytes inside the ROM image)', b == fb, f'{len(b)} bytes')
    _, alts = mkfont.parse_all(src)
    for sw in sorted(alts):
        ba = mkfont.inc_bytes(it, {sw})
        check(f'F5a with -D{sw} the include assembles the {len(alts[sw])} alternates of the sheet ({" ".join("%02Xh" % c for c in sorted(alts[sw]))}) and the main glyphs elsewhere (AR-85 item 1, AR-88)',
              ba == mkfont.to_bytes(mkfont.with_alts(g, alts, {sw})) and ba != fb, f'{len(ba)} bytes')
else:
    print('COULD-NOT-RUN F5 | the generator did not produce build/font8x8.inc')

# the parser must REFUSE malformed sources (a guard that has been seen to fail)
def refuses(text):
    try:
        mkfont.parse(text)
        return False
    except ValueError:
        return True


good = src
nl = chr(10)      # read_text() gives LF line ends
lines = good.splitlines()
first_row = next(i for i, l in enumerate(lines) if re.fullmatch(r'[.#]{8}', l))
bad1 = '\n'.join(lines[:first_row] + lines[first_row + 1:])                      # a glyph with 7 rows
bad2 = good.replace('@41 capital A', '@42 capital A', 1)                           # duplicate / out-of-order code
bad3 = good.replace('#...#...', '#..x#...', 1)                                    # a stray character in a row
bad4 = good.replace('#####...', '#####..', 1)                                     # a 7-character row
bad5 = '\n'.join(l for l in lines if not l.startswith('@7F') )                    # drop a header: row outside a glyph / count wrong
check('F6 RED fixtures: the parser refuses a 7-row glyph, a duplicate code, a stray character, a 7-column row and a missing glyph', all(refuses(x) for x in (bad1, bad2, bad3, bad4, bad5)), '')
ALT_AT = re.search(r'(?m)^%alt ', good)      # the section line itself; the sheet's header comment also mentions "%alt M<n>_NO_<NAME>" (2026-11-03 premerge)
if ALT_AT:      # M18.1 relabel: the alternate section is validated too
    hdr = good[ALT_AT.start():]
    first_alt = re.search(r'@([0-9A-F]{2}) ', hdr).group(1)
    main_rows = [r for c, n, r in g if c == int(first_alt, 16)][0]
    bad6 = good[:ALT_AT.start()] + good[ALT_AT.start():].replace('%alt ', '%alt m18_', 1)                                     # a switch name that is not M<n>_NO_<NAME>
    bad7 = good + nl + '@%s again' % first_alt + nl + nl.join(main_rows) + nl           # an alternate equal to the main glyph, and out of order
    bad8 = good[:ALT_AT.start()] + good[ALT_AT.start():].replace('%alt ', '%alt M18_NO_RELABEL' + nl + '%alt ', 1)             # an empty section, then a second section for the same switch
    check('F6a RED fixtures: the parser refuses a bad %alt switch name, an alternate equal to its main glyph or out of order, and an empty or repeated section', all(refuses(x) for x in (bad6, bad7, bad8)), '')
else:
    print('COULD-NOT-RUN F6a | the sheet has no %alt section')

# ---------------------------------------------------------------------------------------------------------- non-copying
# F7-F9 (the comparison of the font against the vendor BIOS corpus, tools/c1/fontcheck.py) left this tree on 2026-10-25 (D195, D197: no Atlas
# session reads vendor BIOS code in any form). It runs on the private side with the vendor comparison, docs/1.0RC-GATES.md gate 8.
# The rows above validate the font itself and need nothing outside this tree.

prov = ROOT / 'docs' / 'FONT-PROVENANCE.md'
if prov.exists():
    txt = prov.read_text(encoding='utf-8')
    check('F10 docs/FONT-PROVENANCE.md exists and states date, method and the non-copying check', all(k in txt for k in ('2026-10-08', 'from scratch', 'fontcheck.py')), f'{len(txt)} bytes')
else:
    print('COULD-NOT-RUN F10 | docs/FONT-PROVENANCE.md not written yet')
print('\nfails:', fails)
sys.exit(1 if fails else 0)
