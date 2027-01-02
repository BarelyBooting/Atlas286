# SPDX-License-Identifier: MIT
"""M15 UXP2: the second UI/UX text pass (switch M15_NO_UXP2; D98; contracts section 27; findings UX-S-01..12 and UX-P-01..06 of the read-only ROM review).
Unicorn (evidence U), NOT 86Box, NOT iron.

Usage: python tests/test_m15_uxp2.py [pb686|86box-neat] [X1 ... X5]     (default: both boards, every row)

Rows (GREEN on the FULL build; a build that must make the same assertion FAIL = CAUGHT; 'OFF' = -DM15_NO_UXP2, the group off):
  X1  the findings, text by text (CHANGES below: the review's verbatim old and new texts, the specification of this group): in the FULL image every new text
      is present and every old text occurs fewer times than in OFF; in the OFF image every old text is present and no new text is.  OFF caught.
  X2  derived, never typed: every `label: db` pair of an `%ifdef M15_NO_UXP2` block in src, and every help.inc line mkhelp emits differently with the switch,
      obeys the X1 rule; and the help lines that differ are exactly the help rows of CHANGES (no change outside the table, none missing).  An empty
      population is a refusal.
  X3  UX-P-01 by behaviour (POST to the Setup hook): (a) pb686, standard CMOS valid and only the Atlas range 38h-3Dh invalid (CMOS_ST bit 2, ATLAS_FOREIGN_CMOS):
      the CMOS line reads `CMOS settings valid; Atlas options invalid, defaults loaded. Check Setup.` (AR-96 D281; `CMOS checksum OK; ...` before); (b) a valid CMOS: the line is exactly `CMOS settings valid` (M18.1 relabel, AR-85 D266; `CMOS checksum OK` before);
      (c) 86box-neat (no ATLAS_FOREIGN_CMOS): the same CMOS takes the checksum-bad path as before, and the image holds no UX-P-01 text and no s_cmos_at.
      BUG_M15_UXP2_P01 (the reset path prints the old OK line) and OFF caught on (a).
  X4  F-UXP-1 for this group: in every M15_NO_UXP2 block a label's FULL definition FOLLOWS its group-off one (driven both ways on a copy with one block reversed);
      docs/POST-CODES.md equals what tools/b3/gen_postcodes.py generates from the FULL source, every text of it is in the FULL image, and a table generated
      from the OFF branch is caught by the same check.
  X5  mkhelp follows M15_NO_UXP2: the FULL help.inc carries the new help texts and none of the old, the OFF one the reverse; every help line fits HELP_LINE_MAX.
      MKHELP_BUG=uxp2 (the switch ignored) caught.
A build that cannot be built, or a run that does not reach its end point, is COULD-NOT-RUN, never PASS. Exit 1 on any FAIL, NOT CAUGHT or COULD-NOT-RUN."""
import sys, os, re, subprocess, tempfile, pathlib, collections
sys.path.insert(0, 'tests'); sys.path.insert(0, 'tools'); sys.path.insert(0, 'tools/b3')
from harness import *
import mkhelp
from unicorn import UC_HOOK_CODE
from unicorn.x86_const import UC_X86_REG_AX
from screen import Screen, CLEAR, LOG
from priv import P, PRIV_PHYS

ROOT = pathlib.Path(__file__).resolve().parent.parent
BOARDS = ('pb686', '86box-neat')
args = sys.argv[1:]
boards = [a for a in args if a in BOARDS] or list(BOARDS)
rows = [a for a in args if re.fullmatch(r'X\d+', a)] or ['X1', 'X2', 'X3', 'X4', 'X5']
OFF = ('-DM15_NO_UXP2',)
SW = 'M15_NO_UXP2'
tally = collections.Counter()
_B = {}

# The specification: (finding, boards or None for both, kind, old, new).  kind 'str' = an assembled string (bytes up to and including its NUL);
# 'help' = one help line as mkhelp emits it (after {TOKEN} replacement), NUL-terminated in the image.  old None = a text the FULL build adds.
CHANGES = [
    ('UX-S-01', None, 'str', b'POST\0', b'Memory test\0'),
    ('UX-S-02', None, 'str', b'LBA28 (fixed)\0', b'LBA28\0'),
    ('UX-S-03', None, 'str', b' unsupported: not served\0', b' unsupported, not used\0'),
    ('UX-S-04', None, 'help', 'No output with an EGA/VGA card ROM. Setup cannot be used over COM1.', 'With an EGA/VGA card no text is copied. Setup cannot be used over COM1.'),
    ('UX-S-05', None, 'help', 'Warm restarts skip the test. Thorough also waits longer for the monitor.', 'Warm starts skip the test. Thorough also waits longer for the ROM monitor.'),
    ('UX-S-06', None, 'help', 'Read-only. F10 measures it again; Ctrl+Alt+Del does not.', 'Read-only. F10 measures it again; Ctrl-Alt-Del does not.'),
    ('UX-S-06', ('pb686',), 'help', 'Saved with F10. Ctrl+Alt+keypad minus switches it until the next start-up.', 'Saved with F10. Ctrl-Alt-keypad minus switches it until the next start-up.'),
    ('UX-S-07', None, 'help', 'Armed only after a clean memory test at a cold start. Used after reboot.', 'Armed only after a clean cold-start memory test. Used after the reboot.'),
    ('UX-S-08', None, 'help', 'Nothing is saved until F10. Esc asks before anything is thrown away.', 'Nothing is saved until F10. Any key but Y keeps the settings as they are.'),
    ('UX-S-09', None, 'help', 'Choose the year, 00 to 99. The century never changes, even at 99 to 00.', 'Choose the year. Only the last two digits change; the century stays.'),
    ('UX-S-10', None, 'help', 'Set the floppy drives and boot order, then F10. Every start? Check battery.', 'Set the drives and boot order, then F10. If this recurs, check the battery.'),
    ('UX-S-11', None, 'help', 'Asks first if anything was changed. Start-up uses the saved settings.', 'Asks first if anything was changed. The boot goes on with saved settings.'),
    # v0.95 (BBOOT_ON): the finding's words stand in the first line now, and the second one tells what `B: then C:` does; both lines differ from the switch-off record
    ('UX-S-12', None, 'help', 'Each is tried in turn; one that will not boot passes on. C: only: no A:.', 'Choose the disks to boot from. Each is tried in turn until one boots.'),
    ('UX-S-12', None, 'help', 'Choose the disks to boot from, in order: C: then A:, A: then C:, C: only.', 'B: then C: starts drive B: as A:, and A: is B: until the next restart.'),
    ('UX-P-01', ('pb686',), 'str', None, b'CMOS settings valid; Atlas options invalid, defaults loaded. Check Setup.\r\n\0'),      # AR-96 (D281): s_cmos_at
    ('UX-P-02', None, 'str', b'8042 system flag: NOT held (warm resumes for DOS programs will cold-boot)\r\n\0', b'8042 system flag: NOT held (286 programs that reset the CPU will reboot)\r\n\0'),
    ('UX-P-03', None, 'str', b': IDENTIFY word 0 bit 15 set (packet device), not a fixed disk\r\n\0', b': packet (ATAPI) device, not a fixed disk\r\n\0'),
    ('UX-P-04', None, 'str', b'h did not finish in time (POST watchdog): skipped\r\n\0', b'h did not finish in time (POST watchdog): stopped\r\n\0'),
    # 0.95 (M19_NO_LOWMEM, 045bf27): both boards take 256 to 640 KB, so the halt no longer says "not 640 KB"; the finding's order (the halt, then the remedy) stays
    ('UX-P-05', None, 'str', b'Base memory is not 640 KB: check the RAM. System halted.\r\n\0', b'Memory fault at the top of base memory: system halted. Check the RAM.\r\n\0'),
    ('UX-P-06', None, 'str', b'CMOS check failed: defaults restored\r\n\0', b'CMOS check failed: defaults restored. See Setup.\r\n\0'),
    ('UX-P-06', None, 'str', b'RTC lost power - defaults loaded, clock reset\r\n\0', b'RTC lost power - defaults loaded, clock reset. Check Setup.\r\n\0'),
]
# 0.96: CHANGES is the table of a -DATLAS_MONITOR build. The released ROMs have no monitor and no console redirection: UX-S-04 has no row there, UX-S-05 is shorter.
MON = ('-DATLAS_MONITOR',)
SHIPPED = {'UX-S-04': None, 'UX-S-05': ('Warm restarts skip the test.', 'Warm starts skip the test.')}


def changes(mon):
    if mon: return CHANGES
    return [c if c[0] not in SHIPPED else c[:3] + SHIPPED[c[0]] for c in CHANGES if c[0] not in SHIPPED or SHIPPED[c[0]]]


P01_NEW = 'CMOS settings valid; Atlas options invalid, defaults loaded. Check Setup.'      # AR-96 (D281); 'CMOS checksum OK; ...' before


def B(defs, board):
    k = (tuple(defs), board)
    if k not in _B:
        try:
            _B[k] = build(tuple(defs), board=board)
        except SystemExit as e:
            print('     BUILD FAILED', board, defs, str(e)[-300:]); _B[k] = None
    return _B[k]


def as_bytes(kind, t):
    if t is None: return None
    return t.encode('latin1') + b'\0' if kind == 'help' else t


def judge(name, ob, nb, F, O):
    """the X1/X2 rule for one pair; -> [problems]"""
    bad = []
    if nb is not None:
        if not F.count(nb): bad.append('%s: new text not in FULL' % name)
        if O.count(nb): bad.append('%s: new text in OFF x%d' % (name, O.count(nb)))
    if ob is not None:
        if not O.count(ob): bad.append('%s: old text not in OFF' % name)
        if not F.count(ob) < O.count(ob): bad.append('%s: old text in FULL x%d, in OFF x%d' % (name, F.count(ob), O.count(ob)))
    return bad


# ---------------------------------------------------------------- X1: the findings
def x1(board, full_defs, off_defs):
    bf, bo = B(full_defs, board), B(off_defs, board)
    if bf is None or bo is None: return None
    F, O = mkhelp.expand(bf[0]), mkhelp.expand(bo[0])       # the help texts are packed in the image
    mine = [c for c in changes('-DATLAS_MONITOR' in full_defs) if c[1] is None or board in c[1]]
    if not mine: return False, 'REFUSED: no change applies to %s (empty population)' % board
    bad = []
    for fid, _, kind, old, new in mine:
        bad += judge(fid, as_bytes(kind, old), as_bytes(kind, new), F, O)
    return not bad, '%d texts: %s' % (len(mine), '; '.join(bad[:6]) or 'every new text in FULL and not in OFF, every old text in OFF and fewer times in FULL')


# ---------------------------------------------------------------- X2: derived from the source and from mkhelp
def db_bytes(body):
    """the bytes of a `db` operand list of quoted strings and numbers; None if it names a symbol (a build-time token)"""
    out, i = bytearray(), 0
    while i < len(body):
        c = body[i]
        if c in '\'"':
            j = body.index(c, i + 1)
            out += body[i + 1:j].encode('latin1'); i = j + 1
        elif c == ';':
            break
        elif c.isdigit():
            m = re.match(r'0x[0-9A-Fa-f]+|\d+', body[i:])
            out.append(int(m.group(0), 0) & 255); i += len(m.group(0))
        elif c.isalpha() or c == '_':
            return None
        else:
            i += 1
    return bytes(out) or None


def sw_blocks(text, sw=SW):
    """-> [(off_lines, full_lines, first line no)] for every %ifdef/%ifndef <sw> block (nested %if blocks inside are kept as lines)"""
    lines, out, i = text.splitlines(), [], 0
    while i < len(lines):
        m = re.match(r'^\s*%(ifdef|ifndef)\s+' + sw + r'\b', lines[i])
        if not m:
            i += 1; continue
        start, depth, cur, a, b = i, 0, 0, [], []
        i += 1
        while i < len(lines):
            ln = lines[i]
            if re.match(r'^\s*%if', ln): depth += 1
            elif re.match(r'^\s*%endif', ln):
                if depth == 0: break
                depth -= 1
            elif re.match(r'^\s*%else', ln) and depth == 0:
                cur = 1; i += 1; continue
            (a if cur == 0 else b).append((i + 1, ln))
            i += 1
        off, full = (a, b) if m.group(1) == 'ifdef' else (b, a)
        out.append((off, full, start + 1))
        i += 1
    return out


def defs_in(lines):
    d = {}
    for n, ln in lines:
        m = re.match(r'^([A-Za-z_]\w*):\s*db\s+(.*)$', ln)
        if m: d[m.group(1)] = (n, db_bytes(m.group(2)))
    return d


def src_texts():
    return {p: p.read_text(encoding='utf-8') for p in sorted((ROOT / 'src').rglob('*')) if p.suffix in ('.asm', '.inc')}


def mkhelp_out(board, defs, bug=''):
    env = dict(os.environ, ATLAS_NASM_DEFS=' '.join(defs))
    env.pop('MKHELP_BUG', None)
    if bug: env['MKHELP_BUG'] = bug
    with tempfile.TemporaryDirectory() as d:
        r = subprocess.run([sys.executable, str(ROOT / 'tools/mkhelp.py'), '--board', board, '--out', d + '/h.inc'], env=env, capture_output=True, text=True)
        if r.returncode: return None
        return pathlib.Path(d + '/h.inc').read_text()


def help_lines(inc):
    """every text line of a help.inc (hl_ first lines, hm_ second lines since 0.95, hs_ strings, unlabelled continuations), as bytes with its NUL"""
    return [mkhelp.expand(db_bytes(m.group(1))) for m in re.finditer(r'^(?:h[lms]_\w+:)?\s+db\s+(.*)$', inc or '', re.M) if db_bytes(m.group(1))]


def x2(board, mon=()):
    bf, bo = B(mon, board), B(OFF + mon, board)
    if bf is None or bo is None: return None
    F, O = mkhelp.expand(bf[0]), mkhelp.expand(bo[0])       # the help texts are packed in the image
    pairs = []
    for p, t in src_texts().items():
        for off, full, ln in sw_blocks(t):
            o, f = defs_in(off), defs_in(full)
            for lab in sorted(set(o) | set(f)):
                ob, fb = o.get(lab, (0, None))[1], f.get(lab, (0, None))[1]
                if ob is None and fb is None: continue
                pairs.append(('%s:%d %s' % (p.relative_to(ROOT).as_posix(), ln, lab), ob, fb))
    hf, ho = mkhelp_out(board, mon), mkhelp_out(board, OFF + mon)
    if hf is None or ho is None: return False, 'mkhelp refused (FULL %s, OFF %s)' % (hf is not None, ho is not None)
    lf, lo = collections.Counter(help_lines(hf)), collections.Counter(help_lines(ho))
    gone, came = sorted(set(lo) - set(lf)), sorted(set(lf) - set(lo))
    want_old = {as_bytes('help', c[3]) for c in changes(mon) if c[2] == 'help' and (c[1] is None or board in c[1])}
    want_new = {as_bytes('help', c[4]) for c in changes(mon) if c[2] == 'help' and (c[1] is None or board in c[1])}
    # The four Setup settings of 0.96 stand on this group (tools/uxpbranch.py SET97_ON), so their help lines go with it. They are read from a build without
    # only those settings, never typed here, and each one has to be gone with the group off.
    hs = mkhelp_out(board, ('-DM20_NO_SET97',) + tuple(mon))
    if hs is None: return False, 'mkhelp refused -DM20_NO_SET97'
    dependent = set(lf) - set(help_lines(hs))
    if not dependent: return False, 'REFUSED: no help line goes with M20_NO_SET97 (empty population)'
    want_new |= dependent
    if not pairs and not gone and not came:
        return False, 'REFUSED: no %s string pair in src and no help text that differs with the switch (empty population)' % SW
    bad = []
    assembled = 0
    for name, ob, fb in pairs:
        here = (fb is not None and (fb in F or fb in O)) or (ob is not None and (ob in F or ob in O))
        if not here: continue                      # a block for the other board (ATLAS_FOREIGN_CMOS ...)
        assembled += 1
        bad += judge(name, ob, fb, F, O)
    for t in gone: bad += judge('help.inc old %r' % t[:30], t, None, F, O)
    for t in came: bad += judge('help.inc new %r' % t[:30], None, t, F, O)
    if set(gone) != want_old or set(came) != want_new:
        bad.append('help lines that differ with the switch are not the table: extra old %s, missing old %s, extra new %s, missing new %s' % (
            [x[:25] for x in set(gone) - want_old], [x[:25] for x in want_old - set(gone)], [x[:25] for x in set(came) - want_new], [x[:25] for x in want_new - set(came)]))
    return not bad, '%d source pairs (%d assembled here), %d help lines changed: %s' % (len(pairs), assembled, len(came), '; '.join(bad[:6]) or 'all obey the rule; the help changes are exactly the table')


# ---------------------------------------------------------------- X3: UX-P-01 by behaviour
def cmos_line(board, defs, atlas_bad):
    """POST to the Setup hook; -> (the screen line that starts 'CMOS checksum' or a CMOS notice, CMOS_ST) or None"""
    b = B(defs, board)
    if b is None: return None
    img, syms = b
    c = cmos_default()
    if atlas_bad: c[0x3F] ^= 0xFF                 # the standard range stays valid; the Atlas range 38h-3Dh fails its own checksum
    m = Machine(img, syms, c, ram_kb=640)
    m.add_card(0x3D4)                             # the built-in CGA draws the POST text (as tests/test_b3.py scen)
    com, ma = bytearray(), 0xF0000 + syms['post_mirror']
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: com.append(uc.reg_read(UC_X86_REG_AX) & 255), None, ma, ma)      # every POST character, as COM1 gets it
    end = m.boot(0xF0000 + syms['post_setup_hook'])
    if end != (0xF000, syms['post_setup_hook']): return None
    st = m.mem(PRIV_PHYS + P['CMOS_ST'], 1)[0]
    if 'ps_fin' in syms: m.call('ps_fin')         # 0.94: the report says whether the settings are valid, just before the DEL window
    s = Screen.read(m)
    pos = s.where('CMOS settings valid', LOG) or s.where('CMOS checksum', LOG) or s.where('CMOS check failed', LOG)      # D384: the checksum-bad line's own wording      # M18.1 relabel: the valid-CMOS line is s_cmos_ok's new text
    ser = [l for l in com.decode('latin1').split('\r\n') if l.startswith(('CMOS checksum', 'CMOS check failed', 'CMOS settings valid'))]
    return (s.row_text(pos[0], LOG).rstrip() if pos else 'report: %s' % s.report('CMOS settings')), st, img, syms, ser


def x3(board, defs):
    a, b = cmos_line(board, defs, True), cmos_line(board, defs, False)
    if a is None or b is None: return None
    res = {'b': (b[0] in ('CMOS settings valid', 'report: Valid') and b[4] == ['CMOS settings valid'] and b[1] & 7 == 0, 'valid CMOS: screen %r, POST text %r, CMOS_ST=%02X' % (b[0], b[4], b[1]))}
    if board == 'pb686':
        res['a'] = (a[1] & 7 == 4 and a[0] == P01_NEW and a[4] == [P01_NEW], 'Atlas range invalid: CMOS_ST=%02X (bit 2 = the fixture is the reset path), screen %r, POST text %r' % (a[1], a[0], a[4]))
    else:
        img, syms = a[2], a[3]
        res['c'] = (a[1] & 7 == 1 and a[0] is not None and a[0].startswith('CMOS check failed: defaults restored') and 's_cmos_at' not in syms and P01_NEW.encode() not in img,
                    'same CMOS: CMOS_ST=%02X, line %r, s_cmos_at %s, UX-P-01 text in image %s' % (a[1], a[0], 's_cmos_at' in syms, P01_NEW.encode() in img))
    return res


# ---------------------------------------------------------------- X4: the order rule and POST-CODES
def order_violations(texts):
    bad = []
    for p, t in texts.items():
        for off, full, ln0 in sw_blocks(t):
            o = defs_in(off)
            for lab, (n, _) in defs_in(full).items():
                if lab in o and n < o[lab][0]:
                    bad.append('%s:%d %s (FULL definition at line %d before the group-off one at %d)' % (p.name, ln0, lab, n, o[lab][0]))
    return bad


def reversed_copy(texts):
    for p, t in texts.items():
        lines = t.splitlines()
        for off, full, ln0 in sw_blocks(t):
            if set(defs_in(off)) & set(defs_in(full)):
                last = max(n for n, _ in off + full)
                new = ['%ifndef ' + SW] + [l for _, l in full] + ['%else'] + [l for _, l in off]
                c = dict(texts); c[p] = '\n'.join(lines[:ln0 - 1] + new + lines[last:]) + '\n'
                return c, '%s:%d' % (p.name, ln0)
    return None, None


def doc_texts(table):
    return [m.group(1) for m in re.finditer(r'^\|[^|]*\|[^|]*\|[^|]*\|[^|]*\| `([^`]*)` \|', table, re.M)]


def x4(board):
    texts = src_texts()
    bad = order_violations(texts)
    rc, where = reversed_copy(texts)
    caught = rc is not None and len(order_violations(rc)) > len(bad)
    a = (not bad and caught, 'violations %s; a copy with the block at %s reversed: %s' % (bad[:3] or 'none', where, 'CAUGHT' if caught else 'NOT CAUGHT (or no block with a pair: empty population)'))
    bf = B((), board)
    if bf is None: return None
    import gen_postcodes as G
    t1, t2 = G.current_blocks((ROOT / 'docs/POST-CODES.md').read_text(encoding='utf-8'))
    g1, g2 = G.generate()
    miss = [t for t in doc_texts(t1) if '<' not in t and t.encode('latin1') not in bf[0]]
    try:
        g_off = G.render_conditions(G.conditions(), G.labels(no_uxp2=True))
        miss_off = [t for t in doc_texts(g_off) if '<' not in t and t.encode('latin1') not in bf[0]]
        red, red_ok = ('a table from the OFF branch: %d texts not in the FULL image (CAUGHT)' % len(miss_off), True) if miss_off else ('a table from the OFF branch: nothing missing (NOT CAUGHT)', False)
    except TypeError as e:
        red, red_ok = 'gen_postcodes has no UXP2 switch (labels(no_uxp2=...)): %s' % e, False
    b = ((t1, t2) == (g1, g2) and not miss and red_ok and len(doc_texts(t1)) > 0,
         'doc == generated: %s; %d doc texts, missing from the FULL image: %s; %s' % ((t1, t2) == (g1, g2), len(doc_texts(t1)), miss[:3] or 'none', red))
    return {'a': a, 'b': b}


# ---------------------------------------------------------------- X5: mkhelp
def x5(board, bug='', mon=()):
    import mkhelp
    full, off = mkhelp_out(board, mon), mkhelp_out(board, OFF + mon, bug)
    if full is None or off is None: return False, 'mkhelp refused (FULL %s, OFF %s)' % (full is not None, off is not None)
    lf, lo = help_lines(full), help_lines(off)
    mine = [c for c in changes(mon) if c[2] == 'help' and (c[1] is None or board in c[1])]
    if not mine: return False, 'REFUSED: no help change for %s (empty population)' % board
    bad = []
    for fid, _, _, old, new in mine:
        o, n = as_bytes('help', old), as_bytes('help', new)
        if n not in lf or o in lf: bad.append('%s FULL: new %s, old %s' % (fid, n in lf, o in lf))
        if o not in lo or n in lo: bad.append('%s OFF: old %s, new %s' % (fid, o in lo, n in lo))
    longest = max(len(t) - 1 for t in lf + lo)
    if longest > mkhelp.HELP_LINE_MAX: bad.append('a help line is %d characters (limit %d)' % (longest, mkhelp.HELP_LINE_MAX))
    return not bad, '%d help changes, longest line %d of %d: %s' % (len(mine), longest, mkhelp.HELP_LINE_MAX, '; '.join(bad[:6]) or 'FULL has every new text, OFF every old one')


# ---------------------------------------------------------------- the rows
def line(tag, name, res):
    if res is None: tally['COULD-NOT-RUN'] += 1; print('COULD-NOT-RUN', tag, name); return
    ok, ev = res
    print('PASS' if ok else 'FAIL', tag, name, '|', ev); tally['PASS' if ok else 'FAIL'] += 1


def red(tag, name, res):
    if res is None: tally['COULD-NOT-RUN'] += 1; print('COULD-NOT-RUN', tag, name); return
    ok, ev = res
    print('CAUGHT' if not ok else 'NOT CAUGHT', tag, name, '|', ev); tally['CAUGHT' if not ok else 'NOT CAUGHT'] += 1


def sub(r, k):
    return None if r is None else r[k]


for board in boards:
    if 'X1' in rows:
        for mon, tag in (((), ''), (MON, ' MONITOR')):
            line(board + ' FULL' + tag, 'X1 the findings: every new text in FULL and not in OFF, every old text in OFF and fewer times in FULL', x1(board, mon, OFF + mon))
            red(board + ' OFF as FULL' + tag, 'X1', x1(board, OFF + mon, OFF + mon))
    if 'X2' in rows:
        for mon, tag in (((), ''), (MON, ' MONITOR')):
            line(board + ' FULL' + tag, 'X2 derived: every M15_NO_UXP2 string pair and every help line mkhelp changes obeys the X1 rule; the help changes are exactly the table', x2(board, mon))
    if 'X3' in rows:
        f, o, r = x3(board, ()), x3(board, OFF), x3(board, ('-DBUG_M15_UXP2_P01',))
        line(board + ' FULL', 'X3b a valid CMOS: the line is exactly "CMOS settings valid"', sub(f, 'b'))
        if board == 'pb686':
            line(board + ' FULL', 'X3a UX-P-01: only the Atlas range reset (CMOS_ST bit 2): "%s"' % P01_NEW, sub(f, 'a'))
            red(board + ' M15_NO_UXP2', 'X3a', sub(o, 'a'))
            red(board + ' BUG_M15_UXP2_P01', 'X3a', sub(r, 'a'))
            line(board + ' BUG_M15_UXP2_P01', 'X3b (the RED leaves the valid-CMOS path alone)', sub(r, 'b'))
        else:
            line(board + ' FULL', 'X3c no ATLAS_FOREIGN_CMOS: the same CMOS takes the checksum-bad path, no UX-P-01 text or s_cmos_at in the image', sub(f, 'c'))
    if 'X4' in rows:
        r = x4(board)
        line(board, 'X4a in every M15_NO_UXP2 block the FULL definition follows the group-off one; a reversed block is reported', sub(r, 'a'))
        line(board + ' FULL', 'X4b docs/POST-CODES.md is regenerated from the FULL source, its texts are in the FULL image; an OFF-branch table is caught', sub(r, 'b'))
    if 'X5' in rows:
        for mon, tag in (((), ''), (MON, ' MONITOR')):
            line(board + tag, 'X5 mkhelp follows M15_NO_UXP2', x5(board, mon=mon))
            red(board + ' MKHELP_BUG=uxp2' + tag, 'X5', x5(board, 'uxp2', mon))
    _B.clear()
print('TALLY', dict(tally))
build((), board='pb686')                                        # leave the FULL pb686 test image last (vbuild convention)
sys.exit(1 if tally['FAIL'] or tally['NOT CAUGHT'] or tally['COULD-NOT-RUN'] else 0)
