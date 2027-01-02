# SPDX-License-Identifier: MIT
"""M18.1 relabel (AR-79 D262; wording AR-85 D266 and AR-96 D281; glyphs AR-85 item 1 D266 and AR-88 D267): every string and glyph under -DM18_NO_RELABEL, checked
from the built bytes.  Static: each image or DOS program is built and its bytes read; no emulator.  Evidence label: U (script).
The population is derived from the source: every `%ifdef M18_NO_RELABEL` block (old line, %else, new line, %endif) in src/ and in the DOS program
sources under tools/, and the `%alt M18_NO_RELABEL` section of src/core/font/font8x8.txt.  An empty population is a refusal.  The derived pairs
must equal the wording the owner ruled (RULED below, AR-85 item 2), so a source edit that drifts from the ruling fails here.
  R1  the derived pairs are the ruled ones (AR-85: 30 entries; AR-96 adds s_hd, s_cmsz4, s_kbrnr, s_cmos_at and (its follow-up) s_nokbd; the BDA labels and the FDC table entry
      have no symbol of their own)
  H1  [board] the Setup strings help.txt gives as `$ <id> | relabel=on` / `relabel=off` pairs (AR-96: hs_ask): the new text with its terminator in the
      default image and the old one absent; the reverse with the switch; each check REDs on the other image
  R2  [board] default build: at each symbol the new text with its terminator; every old text WITH its terminator is absent from the whole image
  R3  [board] -DM18_NO_RELABEL build: at each symbol the old text; the new text with its terminator is absent (the RED image: R2 must fail on it)
  R4  [board] the same two checks with -DM15_NO_UXP, where s_optbig1 has its own bytes (by default it is `equ s_optwd1`)
  D1-D3 the same for the DOS programs (ATLTEST, F1TEST, FDTEST, E1SWEEP, KEYFEED), each assembled from its source with and without the switch
  G1  [board] the font at F000:FA6E: each of the ten redrawn glyphs equals the sheet's main glyph by default and the sheet's alternate with the switch;
      every other glyph is the same in both builds.  2Bh 54h 55h 5Eh: shapes forced by the 5-wide grid, reviewed to B, no RED (AR-88): listed, not REDed.
  RED each check is driven both ways: the default check run on the -DM18_NO_RELABEL bytes, and the fallback check on the default bytes, must FAIL.
Usage: python tests/test_m18_relabel.py [pb686|86box-neat]     exit 1 on a FAIL or a RED not caught, 2 on a refusal (empty population, could-not-run)."""
import sys, re, pathlib, subprocess, tempfile, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests'))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tools' / 'c1'))
import toolpaths
import mkhelp
import mkfont

BOARDS = [a for a in sys.argv[1:] if a in ('pb686', '86box-neat')] or ['pb686', '86box-neat']
SW = 'M18_NO_RELABEL'
FONT_AT = 0xFA6E
FORCED = (0x2B, 0x54, 0x55, 0x5E)       # AR-88 (D267): first draft kept, identical to M18; reviewed to B, shapes forced by the 5-wide grid, no RED
DOS = ['tools/benchkit/atltest.asm', 'tools/benchkit/f1test.asm', 'tools/benchkit/fdtest.asm', 'tools/e1/e1sweep.asm', 'tools/keyfeed/keyfeed.asm']
# AR-85 item 2 (D266): the ruled wording, old -> new, by symbol (the BDA labels by their BDA offset, the FDC table entry by table and bit).
RULED = {
    's_hd0': ('Fixed disk 0: ', 'Hard disk 0: '), 's_cdbt': ('Booting from CD...', 'Starting the CD boot image'),
    's_cmos_ok': ('CMOS checksum OK', 'CMOS settings valid'), 's_mtk2': ('address line', 'an address bit does not reach memory'),
    's_mtk4': ('test aborted', 'test stopped by a key'), 's_pcont': (', continuing', ', carrying on'), 's_kbrcr': (', continuing', ', carrying on'),
    's_romcs': ('ROM checksum', 'BIOS image checksum'), 's_cmsz': ('memory size', 'extended RAM count'),
    'BDA 40:10h': ('equipment = ', 'equip flags = '), 'BDA 40:49h': ('video mode = ', 'display mode = '), 'BDA 40:75h': ('hard disks = ', 'disk count = '),
    's_bmt': ('Boot menu (this boot only)', 'One-time boot: choose a device'), 'u_fa': ('Floppy drive A:', 'Floppy A: drive type'),
    'u_fb': ('Floppy drive B:', 'Floppy B: drive type'), 'u_mode': ('  Access mode', '  Translation'), 'u_defl': ('Load defaults', 'Restore all defaults'),
    's_optwd1': ('Option ROM at ', 'Add-in card ROM at '), 's_optbig1': ('Option ROM at ', 'Add-in card ROM at '), 's_base': ('Base memory: ', 'Conventional memory: '),
    's_dos': ('DOS version ', 'DOS release '), 'n_287': ('T6 80287 coprocessor', 'T6 math coprocessor'), 'n_lpt': ('T7 parallel ports', 'T7 printer ports'),
    's_eqser': ('  serial ports: ', '  COM ports: '), 's_nohd': (' (no hard disk)', ' (no disk at 80h)'), 't_st2 02h': ('Bad Cylinder', 'bad track (cyl FFh)'),
    'm_bs4': (' sectors/track ', ' sectors per track '), 'm_bs5': (' signature bytes ', ' boot marker (1FEh) '), 's_at': ('h at block ', 'h in block '),
    'm_read': ('cannot read ', 'Read error: '),
    # AR-96 (D281)
    's_hd': ('Fixed disk ', 'Hard disk '), 's_cmsz4': (' KB), continuing', ' KB), carrying on'),
    's_kbrnr': ('Keyboard: no answer to reset, continuing', 'Keyboard: no answer to reset, carrying on'),
    's_cmos_at': ('CMOS checksum OK; Atlas options invalid, defaults loaded. Check Setup.', 'CMOS settings valid; Atlas options invalid, defaults loaded. Check Setup.'),
    's_nokbd': ('Keyboard: no answer (not connected, or not responding): continuing', 'Keyboard: no answer (not connected, or not responding): carrying on'),      # D281 follow-up
}
RULED_HELP = {'ask': ('Load defaults? Date and time are kept. Y = yes, other key = no', 'Restore all defaults? Date and time are kept. Y = yes, other key = no')}      # AR-96 (D281)
tally = collections.Counter()


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:600])


def red(name, caught, msg=''):
    tally['RED-CAUGHT' if caught else 'RED-NOT-CAUGHT'] += 1
    print('PASS RED' if caught else 'FAIL RED NOT CAUGHT', name, '|', str(msg)[:600])


def refuse(why):
    print('REFUSED |', why)
    print(dict(tally))
    sys.exit(2)


# ---- the population, from the source --------------------------------------------------------------------------------------------------------
def operands(s):
    """the operands of a db / BD line, split at commas outside quotes (a comment ends the list)"""
    out, cur, q = [], '', False
    for ch in s:
        if ch == "'":
            q = not q
        if ch == ';' and not q:
            break
        if ch == ',' and not q:
            out.append(cur.strip()); cur = ''
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def op_bytes(ops):
    b = bytearray()
    for o in ops:
        if o.startswith("'"):
            b += o[1:-1].encode('latin1')
        else:
            b.append(int(o, 0))
    return bytes(b)


PACKED = set()                                           # the symbols whose bytes are packed in the image: compared unpacked


def entry(line):
    """-> (key, the bytes the line assembles, the quoted text) for a relabelled line"""
    m = re.match(r"^\s*BD\s+(.*)$", line)
    if m:
        ops = operands(m.group(1))
        w, a = int(ops[0], 0), int(ops[1], 0)
        txt = ops[2][1:-1]
        return 'BDA 40:%02Xh' % a, bytes([w, a & 0xFF, a >> 8]) + txt.encode('latin1') + b'\0', txt
    m = re.match(r"^\s+USTR\s+(\w+),\s+'([^']*)'\s*$", line)      # 0.94: a Setup text, packed by tools/mkhelp.py
    if m:
        PACKED.add(m.group(1))
        return m.group(1), m.group(2).encode('latin1') + b'\0', m.group(2)
    m = re.match(r"^(\w+):?\s+db\s+(.*)$", line) or re.match(r"^(\s+)db\s+(.*)$", line)
    ops = operands(m.group(2))
    txt = ''.join(o[1:-1] for o in ops if o.startswith("'"))
    key = m.group(1).strip()
    if not key:                                          # an unlabelled table entry: the FDC status table, keyed by the label above it and its bit
        key = 't_st2 %02Xh' % int(ops[0], 0)
    return key, op_bytes(ops), txt


def blocks(path):
    lines = (ROOT / path).read_text(encoding='latin1').splitlines()
    out = []
    for i, l in enumerate(lines):
        if re.match(r'^\s*%ifdef\s+' + SW + r'\b', l):
            if not (lines[i + 2].strip().startswith('%else') and lines[i + 4].strip().startswith('%endif')):
                refuse('%s:%d: a %s block that is not `old / %%else / new / %%endif`' % (path, i + 1, SW))
            ko, bo, to = entry(lines[i + 1])
            kn, bn, tn = entry(lines[i + 3])
            if ko != kn:
                refuse('%s:%d: the two arms define different symbols (%s, %s)' % (path, i + 1, ko, kn))
            out.append(dict(key=ko, old=bo, new=bn, old_txt=to.rstrip('$'), new_txt=tn.rstrip('$'), where='%s:%d' % (path, i + 2)))
    return out


ROMSRC = sorted(str(p.relative_to(ROOT)).replace(chr(92), '/') for p in (ROOT / 'src').rglob('*') if p.suffix in ('.asm', '.inc') and SW in p.read_text(encoding='latin1'))
ROM = [e for f in ROMSRC for e in blocks(f)]
ALLSRC = sorted(str(p.relative_to(ROOT)).replace(chr(92), '/') for p in (ROOT / 'src').rglob('*') if p.suffix in ('.asm', '.inc'))
DOSE = {f: blocks(f) for f in DOS}
if not ROM or not all(DOSE.values()):
    refuse('empty population: ROM %d entries, DOS %s' % (len(ROM), {f: len(v) for f, v in DOSE.items()}))
got = {e['key']: (e['old_txt'], e['new_txt']) for e in ROM + [e for v in DOSE.values() for e in v]}


def help_pairs(path='src/setup/help.txt'):
    """{id: (old, new)} for every Setup string that help.txt gives as a `$ <id> | relabel=off` / `relabel=on` pair (the text line follows the header)"""
    L = (ROOT / path).read_text(encoding='latin1').splitlines()
    out = {}
    for i, l in enumerate(L):
        m = re.match(r'^\$ ([a-z][a-z0-9_]*) \| relabel=(on|off)$', l)
        if m:
            out.setdefault(m.group(1), [None, None])[m.group(2) == 'on'] = L[i + 1]
    if any(None in v for v in out.values()):
        refuse('help.txt: a relabel=on/off pair with one half missing: %s' % out)
    return {k: tuple(v) for k, v in out.items()}


HELP = help_pairs()
if not HELP:
    refuse('empty population: no relabel=on/off Setup string in help.txt')
check('R1h the help.txt relabel pairs are exactly the ruled ones (AR-96: %s)' % ' '.join(sorted(RULED_HELP)), HELP == RULED_HELP, {k: (HELP.get(k), RULED_HELP.get(k)) for k in set(HELP) | set(RULED_HELP)})


def help_side(img, want):
    other = 1 - want
    img = mkhelp.expand(img)            # the help texts are packed in the image
    bad = [('%s: %s text missing' % (k, 'new' if want else 'old')) for k, v in HELP.items() if (v[want].encode('latin1') + b'\0') not in img]
    bad += [('%s: %s text present' % (k, 'old' if want else 'new')) for k, v in HELP.items() if (v[other].encode('latin1') + b'\0') in img]
    return not bad, '; '.join(bad) or '%d help string(s)' % len(HELP)
n_all = len(ROM) + sum(len(v) for v in DOSE.values())
check('R1 the %d source pairs (ROM %d in %s; DOS %d) are exactly the ruled wording (AR-85 item 2, %d entries); population: grep -n "%%ifdef %s" src tools/benchkit tools/e1 tools/keyfeed'
      % (n_all, len(ROM), ', '.join(ROMSRC), n_all - len(ROM), len(RULED), SW), got == RULED and n_all == len(RULED),
      'differs: %s' % {k: (got.get(k), RULED.get(k)) for k in set(got) | set(RULED) if got.get(k) != RULED.get(k)})


# ---- the checks (each returns (ok, message); the same function is the GREEN on one image and the RED on the other) ------------------------------
def at(img, syms, e, which, base=0):
    """True/False when the entry's `which` bytes are at its symbol; None when the image has no own bytes for the symbol"""
    want = e[which]
    if e['key'].startswith('BDA '):
        t = syms.get('bda_tab')
        if t is None:
            return None
        i = img.find(want, t - base)
        return 0 <= i - (t - base) < 1024
    if e['key'].startswith('t_st2 '):
        t = syms.get('t_st2')
        i = img.find(want, t - base)
        return 0 <= i - (t - base) < 256
    a = syms.get(e['key'])
    if a is None:
        return None
    if e['key'] == 's_optbig1' and a == syms.get('s_optwd1'):
        return None                                      # `s_optbig1 equ s_optwd1`: no bytes of its own in this build (checked with -DM15_NO_UXP)
    if e['key'] in PACKED:
        return mkhelp.expand(img[a - base:img.index(0, a - base) + 1]) == want
    return img[a - base:a - base + len(want)] == want


def kept_strings(paths, extra_lines=()):
    """every `db` string of these sources (outside the relabel blocks) and of extra_lines (a generated include): the strings the relabel does NOT
    touch.  Some end with an old text (s_kbren '... no acknowledge, continuing' under M15_NO_UXP, kept on purpose by the D281 follow-up, fdtest m_geo2 'h, sectors/track '), so an
    occurrence of an old text that is the tail of one of these is that kept string, not the relabelled one.  Derived from the source, never typed."""
    out = set()
    for path in paths:
        lines = (ROOT / path).read_text(encoding='latin1').splitlines()
        skip = set()
        for i, l in enumerate(lines):
            if re.match(r'^\s*%ifdef\s+' + SW + r'\b', l):
                skip.update((i + 1, i + 3))
        for i, l in enumerate(lines):
            if i not in skip:
                out |= _db_of(l)
    for l in extra_lines:
        out |= _db_of(l)
    return out


def _db_of(l):
    m = re.match(r"^(?:\w+:?)?\s+db\s+(.*)$", l)
    if not m or "'" not in m.group(1):
        return set()
    try:
        return {op_bytes(operands(m.group(1)))}
    except ValueError:                                   # an operand that is an expression (a macro, a label): not a plain string
        return set()


def inside_kept(img, i, tail, kept):
    end = i + len(tail)
    return any(len(k) > len(tail) and k.endswith(tail) and img[end - len(k):end] == k for k in kept)


def side(img, syms, entries, want, base=0, kept=()):
    """want='new': every symbol holds its new bytes and no old bytes (with terminator) are anywhere; want='old': the reverse.
    An occurrence that is the tail of a kept string (kept_strings) is that string and is not counted."""
    other = 'old' if want == 'new' else 'new'
    bad, skipped = [], []
    for e in entries:
        r = at(img, syms, e, want, base)
        if r is None:
            skipped.append(e['key']); continue
        if not r:
            bad.append('%s: not %s at its symbol' % (e['key'], want))
    for e in entries:
        tail = e[other] if not e['key'].startswith(('BDA ', 't_st2 ')) else e[other][3:] if e['key'].startswith('BDA ') else e[other][1:]
        if e['key'] == 's_bmt':
            tail = e[other][2:]
        im = mkhelp.expand(img) if e['key'] in PACKED else img
        hits = [m.start() for m in re.finditer(re.escape(tail), im) if not inside_kept(im, m.start(), tail, kept)]
        if hits:
            bad.append('%s: %s text %r found at %s' % (e['key'], other, tail, ' '.join('%04Xh' % h for h in hits[:4])))
    return not bad, ('%d checked, %d without own bytes in this build %s; ' % (len(entries) - len(skipped), len(skipped), skipped) + '; '.join(bad[:8]))


def font_check(img, glyphs, want):
    fb = img[FONT_AT:FONT_AT + 1024]
    exp = mkfont.to_bytes(glyphs)
    bad = ['%02X' % c for c in range(128) if fb[c * 8:c * 8 + 8] != exp[c * 8:c * 8 + 8]]
    return not bad, '%s font: glyphs that differ from the sheet: %s' % (want, bad)


# ---- ROM -------------------------------------------------------------------------------------------------------------------------------------
from harness import build
MON = ('-DATLAS_MONITOR',)      # 0.96: some relabelled words are the monitor's (bda names, its load line): every image of this block has the monitor
g_main, g_alts = mkfont.load_all()
if SW not in g_alts:
    refuse('the font sheet has no %%alt %s section' % SW)
ALT = sorted(g_alts[SW])
g_old = mkfont.with_alts(g_main, g_alts, {SW})
for c in FORCED:
    if c in ALT:
        refuse('%02Xh is one of the four AR-88 forced glyphs but has an alternate' % c)
print('INFO glyphs redrawn under -D%s (from the sheet): %s; kept by AR-88, reviewed to B, shapes forced by the 5-wide grid, no RED: %s'
      % (SW, ' '.join('%02Xh' % c for c in ALT), ' '.join('%02Xh' % c for c in FORCED)))
for board in BOARDS:
    new, syms = build(MON, board=board)
    hinc = ROOT / 'build' / board / 'help.inc'          # the generated Setup help strings are in the image too
    kept = kept_strings(ALLSRC, hinc.read_text(encoding='latin1').splitlines() if hinc.exists() else ())
    old, osyms = build(MON + ('-D' + SW,), board=board)
    for nm, a, s in (('new', new, syms), ('old', old, osyms)):
        if len(a) != 0x10000:
            refuse('%s image is %d bytes' % (nm, len(a)))
    ok, msg = side(new, syms, ROM, 'new', kept=kept)
    check(f'R2 [{board}] default: each ROM symbol holds the new text, and no old text (with its terminator) is in the image', ok, msg)
    ok, msg = side(old, osyms, ROM, 'old', kept=kept)
    check(f'R3 [{board}] -D{SW}: each ROM symbol holds the old text, and no new text (with its terminator) is in the image', ok, msg)
    ok, msg = side(old, osyms, ROM, 'new', kept=kept)
    red(f'R2 [{board}] -- the default check FAILS on the -D{SW} image', not ok, msg)
    ok, msg = side(new, syms, ROM, 'old', kept=kept)
    red(f'R3 [{board}] -- the fallback check FAILS on the default image', not ok, msg)
    unew, usyms = build(MON + ('-DM15_NO_UXP',), board=board)
    uold, uosyms = build(MON + ('-DM15_NO_UXP', '-D' + SW), board=board)
    own = usyms.get('s_optbig1') != usyms.get('s_optwd1')
    ok, msg = side(unew, usyms, ROM, 'new', kept=kept)
    check(f'R4 [{board}] -DM15_NO_UXP: the new text everywhere, s_optbig1 with bytes of its own ({own})', ok and own, msg)
    ok, msg = side(uold, uosyms, ROM, 'old', kept=kept)
    check(f'R4 [{board}] -DM15_NO_UXP -D{SW}: the old text everywhere', ok, msg)
    sub = [e for e in ROM if e['key'] == 's_optbig1']
    ok, msg = side(uold, uosyms, sub, 'new', kept=kept)
    red(f'R4 [{board}] -- the s_optbig1 check alone FAILS on the -DM15_NO_UXP -D{SW} image', not ok, msg)
    ok, msg = help_side(new, 1)
    check(f'H1 [{board}] default: the Setup strings hold the AR-96 text (hs_ask), the old text is absent', ok, msg)
    ok, msg = help_side(old, 0)
    check(f'H1 [{board}] -D{SW}: the Setup strings hold the M18 text, the new text is absent', ok, msg)
    ok, msg = help_side(old, 1)
    red(f'H1 [{board}] -- the default help check FAILS on the -D{SW} image', not ok, msg)
    ok, msg = help_side(new, 0)
    red(f'H1 [{board}] -- the fallback help check FAILS on the default image', not ok, msg)
    # glyphs
    ok, msg = font_check(new, g_main, 'default')
    check(f'G1 [{board}] default: the 1024 font bytes at F000:FA6E are the sheet\'s main glyphs (the ten redrawn ones among them)', ok, msg)
    ok, msg = font_check(old, g_old, '-D' + SW)
    check(f'G1 [{board}] -D{SW}: the font bytes are the sheet\'s alternates at {len(ALT)} codes and the main glyphs elsewhere', ok, msg)
    diff = ['%02X' % c for c in range(128) if new[FONT_AT + c * 8:FONT_AT + c * 8 + 8] != old[FONT_AT + c * 8:FONT_AT + c * 8 + 8]]
    check(f'G1 [{board}] the two builds differ at exactly the alternate codes', diff == ['%02X' % c for c in ALT], diff)
    ok, msg = font_check(old, g_main, 'default')
    red(f'G1 [{board}] -- the default font check FAILS on the -D{SW} image', not ok, msg)
    ok, msg = font_check(new, g_old, '-D' + SW)
    red(f'G1 [{board}] -- the fallback font check FAILS on the default image', not ok, msg)
    same = all(new[FONT_AT + c * 8:FONT_AT + c * 8 + 8] == old[FONT_AT + c * 8:FONT_AT + c * 8 + 8] for c in FORCED)
    check(f'G1 [{board}] 2Bh 54h 55h 5Eh are the same in both builds (AR-88: reviewed to B, forced by the 5-wide grid, no RED)', same, '')


# ---- DOS programs ----------------------------------------------------------------------------------------------------------------------------
def dos_build(src, defs, tmp):
    out = tmp / (pathlib.Path(src).stem + ('-old' if defs else '-new') + '.com')
    lst = out.with_suffix('.lst')
    r = subprocess.run([toolpaths.nasm(), '-f', 'bin', *defs, '-o', str(out), '-l', str(lst), pathlib.Path(src).name], cwd=str(ROOT / pathlib.Path(src).parent),
                       capture_output=True, text=True)
    if r.returncode:
        refuse('nasm %s %s: %s' % (src, defs, (r.stdout + r.stderr)[-300:]))
    syms = {}
    for l in lst.read_text(encoding='latin1').splitlines():
        m = re.match(r'^\s*\d+\s+([0-9A-F]{8})\s+[0-9A-F]+-?\s+(?:<\d+>\s+)?(\w+):?\s+db\b', l)
        if m and m.group(2) not in syms:
            syms[m.group(2)] = int(m.group(1), 16)
    return out.read_bytes(), syms


tmp = pathlib.Path(tempfile.mkdtemp(prefix='relabel-'))
for src, entries in DOSE.items():
    nm = pathlib.Path(src).stem.upper()
    new, syms = dos_build(src, [], tmp)
    dkept = kept_strings([src])
    old, osyms = dos_build(src, ['-D' + SW], tmp)
    ok, msg = side(new, syms, entries, 'new', kept=dkept)
    check(f'D1 {nm} default: each symbol holds the new text, no old text (with its terminator) in the program', ok, msg)
    ok, msg = side(old, osyms, entries, 'old', kept=dkept)
    check(f'D2 {nm} -D{SW}: each symbol holds the old text, no new text in the program', ok, msg)
    ok, msg = side(old, osyms, entries, 'new', kept=dkept)
    red(f'D1 {nm} -- the default check FAILS on the -D{SW} program', not ok, msg)
    ok, msg = side(new, syms, entries, 'old', kept=dkept)
    red(f'D2 {nm} -- the fallback check FAILS on the default program', not ok, msg)

print(dict(tally))
sys.exit(1 if tally['FAIL'] or tally['RED-NOT-CAUGHT'] else 0)
