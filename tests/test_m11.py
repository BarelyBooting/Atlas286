# SPDX-License-Identifier: MIT
"""M11: Setup help (D31), the leave dialog (D32), the default floppy (D33), the CMOS-reset notice and the refusals of tools/mkhelp.py
(ser_probe and the monitor's `sum` are in tests/test_m11_serial.py).  Unicorn (U) plus the generator run on fixtures.  Usage: python tests/test_m11.py   (builds good + RED variants itself)
Every guard here has a RED partner that is DRIVEN in the same run and must fail it (a build switch -DBUG_*, or MKHELP_BUG=<check> for the generator).
Lines that start with PASS are counted; `PASS RED ...` means a deliberately broken variant failed the guard, as required."""
import sys, os, subprocess, tempfile, pathlib, re
sys.path.insert(0, 'tests'); sys.path.insert(0, 'tools')
from harness import *
from screen import Screen, setup_any, setup_attrs, setup_table
import test_setup as TS
from test_setup import UP, DN, LF, RT, TAB, ENT, ESC, F10, KY, SAVE, DISCARD, setup_machine, run, screen_row
import mkhelp
from setupnav import SetupNav
NAV = SetupNav('pb686')                       # pages, items and fixed rows, from setup.asm
ST, HP = NAV.STATUS, NAV.HELP


def on_board(board):
    """0.95: the Exit page is the last one, and a board with the Chipset page has one more before it"""
    global EXIT, LOAD
    EXIT = SetupNav(board).page('Exit')
    LOAD = [TAB] * EXIT + [DN, DN, ENT]        # Exit page, Restore all defaults: the question


on_board('pb686')
Q = int(re.search(r'(?m)^\.sa: +mov di, (\d+) \* 160 \+ 18 \* 2', (pathlib.Path(__file__).resolve().parent.parent / 'src/setup/setup.asm').read_text(encoding='utf-8')).group(1)); C0, C1, C2 = Q + 2, Q + 3, Q + 4      # the leave dialog's box: its question and its three choices
from priv import P, PRIV_PHYS, m19_basemem, m19_seed

ROOT = pathlib.Path(__file__).resolve().parent.parent
SETUP = ROOT / 'src/setup/setup.asm'
HELP = ROOT / 'src/setup/help.txt'
S_SC, S_D = 0x1F00, 0x2000                                 # keys 's' and 'd' (scan code in AH): the dialog must ignore them (arrows, Enter, Esc only)


# ------------------------------------------------------------------------------------------------------------------------------------------------
def expected(board):
    """what help.txt says for this board, resolved by the generator's own module from the live Setup tables: (items [(page,row,label,[l1,l2])], strings {id: text})"""
    st = mkhelp.read_setup(SETUP, board)
    r = mkhelp.resolve(HELP.read_bytes().decode('utf-8'), st, board, ROOT)
    items = [(p, rw, lab.strip(), r['chosen']['%d.%d' % (p, rw)]['text']) for p, rw, lab, _ in mkhelp.item_list(st)]
    return items, {k: v['text'][0] for k, v in r['schosen'].items()}, st


def rows(m, mono=False):
    raw = bytes(m.uc.mem_read(0xB0000 if mono else 0xB8000, 4000))
    scr = Screen(raw)
    txt = lambda r, a=4, b=79: scr.row_text(r, setup_any(mono))[a:b].rstrip()      # characters AND attribute (Setup's own attributes, derived from setup.asm)
    attr = lambda r, c: raw[r * 160 + c * 2 + 1]
    return txt, attr


def nav(img, syms, base, keys, mode=3, prep=None):
    m = setup_machine(img, syms, bytearray(base), keys, mode)
    if prep:
        prep(m)
    m.call('setup_main')
    ip = m.uc.reg_read(UC_X86_REG_EIP)
    return m, ('save-reset' if m.reset_req else 'return' if ip == m.stub else 'waiting-for-key')


def base_cmos():
    base = cmos_default()
    base[0x08] = 0x01; base[0x39] = 2; fix_sums(base)
    return base


# ------------------------------------------------------------------------------------------------------------------------------------------------
def help_and_dialog(img, syms, board):
    on_board(board)
    res = {}
    base = base_cmos()
    items, strs, st = expected(board)
    # H1: every item of every page, selected by keys, shows ITS two lines of help.txt on the two help rows, inside columns 4-78
    bad, n = [], 0
    for p, rw, lab, want in items:
        m, out = nav(img, syms, base, [TAB] * p + [DN] * rw)
        txt, attr = rows(m)
        raw = bytes(m.uc.mem_read(0xB8000, 4000))
        got = [txt(HP), txt(HP + 1)]
        edge = [Screen(raw).row_text(r, setup_any()) for r in (HP, HP + 1)]
        okedge = all(e[0:4].strip() == '' and e[79] == ' ' for e in edge)
        n += 1
        if got != [w.rstrip() for w in want] or not okedge or out != 'waiting-for-key':
            bad.append((p, rw, lab, got, want, okedge))
    res['H1 [%s] all %d Setup items (derived from the field tables) show their own two help lines on the help rows, columns 4-78 only' % (board, n)] = (
        not bad and n == len(items) and n > 0, '%d items, mismatches: %s' % (n, str(bad[:2])[:300]))
    # H2: the tab bar has no item selected: M11b (Q8) row 20 carries the one-line bar help (hs_bar), row 21 stays blank (was: both rows blank)
    m, out = nav(img, syms, base, [UP])
    txt, attr = rows(m)
    res['H2 [%s] focus on the tab bar: the first help row is the bar help from help.txt, the second is blank (M11b Q8)' % board] = (txt(HP) == strs['bar'] and txt(HP + 1) == '', repr((txt(HP), txt(HP + 1))))

    # D: the leave dialog
    cm = lambda: bytearray(base)
    def dlg(keys, mono=False):
        c = cm()
        m, out = nav(img, syms, c, keys)
        txt, attr = rows(m)
        return m, out, txt, attr, c
    m, out, txt, attr, c = dlg([RT, ESC])
    opts = [strs['do_save'], strs['do_disc'], strs['do_ret']]
    ch = lambda r: txt(r, 18, 64)
    shown = [ch(C0), ch(C1), ch(C2)]
    plain = [o.rstrip() for o in opts]
    chosen_ok = shown == ['  ' + plain[0].strip(), '  ' + plain[1].strip(), '> ' + plain[2].strip()]
    attrs = (attr(C0, 20), attr(C1, 20), attr(C2, 20)); box, pick = setup_table()[4:]
    res['D1 [%s] Esc after an edit asks (nothing written yet): a box with the question and the three choices, Return to Setup marked > and highlighted, its help and the keys below' % board] = (
        out == 'waiting-for-key' and not m.cmos_writes and txt(Q, 18, 64) == strs['dq_dirty'] and chosen_ok and attrs == (box, box, pick) and txt(HP) == strs['dh_ret'] and 'Choose' in txt(NAV.KEYS) and 'Esc Back to Setup' in txt(NAV.KEYS),
        f'{out} writes={len(m.cmos_writes)} question={txt(Q, 18, 64)[:30]!r} rows={shown!r} attrs={attrs} keys={txt(NAV.KEYS)[:20]!r}')
    m, out, txt, attr, c = dlg([ESC])
    res['D2 [%s] Esc with no edit leaves at once (returns, writes nothing)' % board] = (out == 'return' and not m.cmos_writes and bytes(c) == bytes(base), f'{out} writes={len(m.cmos_writes)}')
    m, out, txt, attr, c = dlg([F10])
    res['D3 [%s] F10 with no edit opens the same dialog, "Nothing was changed" variant, Return to Setup marked' % board] = (
        out == 'waiting-for-key' and not m.cmos_writes and txt(Q, 18, 64) == strs['dq_clean'] and ch(C2)[0] == '>' and ch(C0)[0] == ' ', f'{out} {txt(Q, 18, 64)[:40]!r}')
    marks = {}
    for name, keys in (('up', [UP]), ('up2', [UP, UP]), ('up3', [UP, UP, UP]), ('dn', [DN]), ('dn2', [DN, DN]), ('dn3', [DN, DN, DN])):
        m, out, txt, attr, c = dlg([RT, ESC] + keys)
        marks[name] = [r for r in (C0, C1, C2) if txt(r, 18, 64)[:1] == '>']
    res['D4 [%s] Up/Down move the mark and wrap (from the third: Up 2, 1, 3; Down 1, 2, 3)' % board] = (
        marks == {'up': [C1], 'up2': [C0], 'up3': [C2], 'dn': [C0], 'dn2': [C1], 'dn3': [C2]}, str(marks))
    r4 = {}
    for name, keys in (('enter', [ENT]), ('esc', [ESC])):
        m, out, txt, attr, c = dlg([RT, ESC] + keys)
        r4[name] = (out, len(m.cmos_writes), txt(ST)[:21], txt(4, 4, 16), txt(4, 38, 40), txt(Q, 4, 38).strip() == dict((r, l) for l, r in NAV.labels(0))[Q].strip())
    ok = all(v == ('waiting-for-key', 0, '* Changes not saved y', 'Date (month/', '02', True) for v in r4.values())
    res['D5 [%s] Return to Setup (Enter on it, or Esc in the dialog): back on the page, the edit is still there and still marked, nothing written' % board] = (ok, str(r4))
    m, out, txt, attr, c = dlg([RT, ESC, F10, KY, S_SC, S_D, TAB])
    res['D6 [%s] inside the dialog only arrows, Enter and Esc act: F10, y, s, d, Tab are ignored' % board] = (
        out == 'waiting-for-key' and not m.cmos_writes and txt(Q, 18, 64) == strs['dq_dirty'] and txt(C2, 18, 64)[0] == '>', f'{out} writes={len(m.cmos_writes)} {txt(Q, 18, 64)[:20]!r}')
    c = cm()
    m, out = run(img, syms, c, [RT, ESC, UP, UP, ENT])
    c2 = bytearray(base)
    m2, out2 = run(img, syms, c2, [RT, ESC, UP, ENT])
    res['D7 [%s] Save changes and reboot writes CMOS (month 02, checksums valid) and resets; Exit discarding changes returns and writes nothing' % board] = (
        out == 'save-reset' and c[0x08] == 0x02 and sums_ok(c) and out2 == 'return' and not m2.cmos_writes and bytes(c2) == bytes(base), f'{out} 08h={c[0x08]:02X} sums={sums_ok(c)} / {out2} writes={len(m2.cmos_writes)}')
    r8 = {}
    for name, keys in (('save row, no edit', [TAB] * EXIT + [ENT]), ('discard row, edited', [RT] + [TAB] * EXIT + [DN, ENT]), ('discard row, no edit', [TAB] * EXIT + [DN, ENT])):
        m, out, txt, attr, c = dlg(keys)
        r8[name] = (out, len(m.cmos_writes), txt(Q, 18, 64).strip('\0 ')[:15])      # after a plain return: what was on the screen before (here nothing)
    res['D8 [%s] the Exit-page rows behave like F10 and Esc: Save asks, Discard asks after an edit and leaves at once without one' % board] = (
        r8 == {'save row, no edit': ('waiting-for-key', 0, 'Save and reboot'), 'discard row, edited': ('waiting-for-key', 0, 'Leave Setup? Yo'), 'discard row, no edit': ('return', 0, '')}, str(r8))
    # L: Load defaults prompt shows what will happen (rows 20-22) and the board's own third line
    m, out, txt, attr, c = dlg(LOAD)
    res['L1 [%s] the Load defaults question: a box asks and says what happens (help.txt ask, ld1-ld3)' % board] = (
        [txt(Q + r, 4, 77) for r in range(5)] == [strs['ask'], '', strs['ld1'], strs['ld2'], strs['ld3']] and attr(Q, 5) == setup_table()[4], f'{txt(Q, 4, 77)[:30]!r} {txt(Q + 4, 4, 77)[:40]!r}')
    # E: edited state strings from help.txt
    m, out, txt, attr, c = dlg([RT])
    res['L2 [%s] after an edit row 18 says F10 or Esc ASKS (not "throws them away")' % board] = (txt(ST) == strs['dirty'] and 'throws' not in txt(ST), repr(txt(ST)))
    m, out, txt, attr, c = dlg(LOAD + [KY])
    res['L3 [%s] after Y: "Defaults loaded, not saved yet" and the dirty mark' % board] = (txt(ST) == strs['loaded'], repr(txt(ST)))
    return res


def defaults_and_notice(img, syms, board):
    on_board(board)
    res = {}
    base = base_cmos()
    items, strs, st = expected(board)
    en = [st['labels'][l].strip() for l in st['enums']['en_flop']]
    # F: D33
    c = bytearray(base)
    m, out = run(img, syms, c, LOAD + [KY] + SAVE)
    a, b = c[0x10] >> 4, c[0x10] & 15
    res['F1 [%s] Load defaults + save: drive A: = 1.44 MB, drive B: = None (D33), checksums valid' % board] = (
        out == 'save-reset' and en[a] == '1.44 MB' and en[b] == 'None' and sums_ok(c), f'{out} 10h={c[0x10]:02X} A={en[a] if a < len(en) else a} B={en[b] if b < len(en) else b}')
    # help line 2 of item 0.6 names the type that the defaults really produce (the stale-refusal guard: text and def_tab cannot drift apart)
    line2 = [w for p, rw, lab, w in items if lab == 'Floppy A: drive type'][0][1]
    res['F2 [%s] the help of "Floppy A: drive type" states the default that Load defaults really produced (%s)' % (board, en[a] if a < len(en) else '?')] = (('Default: ' + en[a]) in line2, repr(line2))
    # POST path (first boot / bad checksum): defaults come from the same table
    for name, mk, bit in (('bad checksum', lambda: cmos_default(checksum=False), 1), ('RTC lost power', lambda: (lambda x: (x.__setitem__(0x0D, 0), x)[1])(cmos_default()), 2)):
        c = mk()
        mm = Machine(img, syms, c, ram_kb=640)
        mm.boot(0xF0000 + syms['post_setup_hook'])
        flag = mm.mem(PRIV_PHYS + P['CMOS_ST'], 1)[0]
        a2 = c[0x10] >> 4
        res['F3 [%s] POST with %s: defaults give drive A: 1.44 MB / B: None, and POST leaves the flag Setup reads (CMOS_ST bit %d)' % (board, name, bit.bit_length() - 1)] = (
            en[a2] == '1.44 MB' and en[c[0x10] & 15] == 'None' and flag & bit == bit, f'10h={c[0x10]:02X} CMOS_ST={flag:02X}')
    c = cmos_default()
    mm = Machine(img, syms, c, ram_kb=640)
    mm.boot(0xF0000 + syms['post_setup_hook'])
    flag_ok = mm.mem(PRIV_PHYS + P['CMOS_ST'], 1)[0]
    res['F4 [%s] POST with a valid CMOS leaves CMOS_ST = 0' % board] = (flag_ok == 0, f'CMOS_ST={flag_ok:02X}')
    if board == 'pb686':
        c = cmos_default(); c[0x3F] ^= 0xFF                              # standard range valid, Atlas range 38h-3Dh fails its checksum
        mm = Machine(img, syms, c, ram_kb=640)
        mm.boot(0xF0000 + syms['post_setup_hook'])
        res['F5 [pb686] only the Atlas range invalid: reset silently by POST, flag bit 2 set for Setup'] = (mm.mem(PRIV_PHYS + P['CMOS_ST'], 1)[0] & 7 == 4, f'CMOS_ST={mm.mem(PRIV_PHYS + P["CMOS_ST"], 1)[0]:02X}')
    # N: Setup shows the notice
    for bit, key in ((1, 'cb'), (2, 'cr'), (4, 'ca')):
        def prep(m, bit=bit):
            if m19_basemem(board): m19_seed(m, PRIV_PHYS >> 4)               # v0.95: the block is found by its code and header, so plant it whole, as POST leaves it
            m.uc.mem_write(PRIV_PHYS + P['CMOS_ST'], bytes([bit]))
        outs = []
        for keys in ([], [DN], [RT]):
            m, out = nav(img, syms, base, keys, prep=prep)
            txt, attr = rows(m)
            outs.append((txt(ST), txt(HP), txt(HP + 1)))
        want0 = (strs[key + '1'], strs[key + '2'], strs[key + '3'])
        item0 = [w for p, rw, lab, w in items if (p, rw) == (0, 0)][0]
        item1 = [w for p, rw, lab, w in items if (p, rw) == (0, 1)][0]
        ok = (outs[0] == want0 and outs[1] == (strs[key + '1'], item1[0], item1[1]) and outs[2][0] == strs['dirty'])
        res['N1 [%s] CMOS_ST=%d: Setup says so on the status row (the help rows carry the rest for the first key only; an edit takes the status row over)' % (board, bit)] = (ok, f'{outs[0][0][:30]!r} {outs[1][1][:20]!r} {outs[2][0][:20]!r}')
    return res


def pb686_defaults_overwrite(img, syms, board):
    on_board(board)
    """M11b (D38) CHANGED the claim: on the PB686 Load defaults + save no longer touches the disk-type bytes the stock Phoenix BIOS keeps (12h, 19h-2Dh), nor 30h/31h/33h-37h (M11 pinned the opposite: it overwrote 12h and 19h-2Dh).  The full per-byte table is tests/test_m11b.py."""
    res = {}
    c = cmos_default()
    for r in list(range(0x11, 0x2E)) + [0x30, 0x31] + list(range(0x33, 0x38)):
        c[r] = (0x55 ^ r) | 1 if r not in (0x12, 0x19) else 0x5A
    c[0x14] = 0x41
    c[0x30], c[0x31] = 0x00, 0x08                                       # 2048 KB measured: cmos_measured keeps a sane value
    fix_sums(c)
    before = bytes(c)
    m, out = run(img, syms, c, LOAD + [KY] + SAVE)
    types = [0x12] + list(range(0x19, 0x2E))
    changed = [r for r in types if c[r] != before[r]]
    kept = [r for r in [0x30, 0x31] + list(range(0x33, 0x38)) if c[r] == before[r]]
    res['C1 [pb686] Load defaults + save KEEPS the stock BIOS disk type bytes (12h, 19h-2Dh) and 30h/31h/33h-37h unchanged (M11b D38; M11 expected them overwritten)'] = (
        out == 'save-reset' and changed == [] and c[0x12] == before[0x12] and c[0x19] == before[0x19] and len(kept) == 2 + 5,
        f'{out} changed={len(changed)}/{len(types)} 12h={c[0x12]:02X} 19h={c[0x19]:02X} kept={len(kept)}/7')
    return res


# ------------------------------------------------------------------------------------------------------------------------------------------------
# ------------------------------------------------------------------------------------------------------------------------------------------------
def mkhelp_fixtures():
    """The refusals of tools/mkhelp.py, driven on fixtures (copies of the real help.txt / setup.asm with ONE defect each).  Returns {name: (ok, msg)}."""
    res = {}
    real = HELP.read_bytes().decode('utf-8')     # as the working tree has it (CRLF under core.autocrlf=true, LF elsewhere): G0 must accept it either way
    good = real.replace('\r\n', '\n')    # the fixtures edit / append LINES: start from LF text (a CR before an appended space trips the ASCII check, not the trailing-space check)
    tmp = pathlib.Path(tempfile.mkdtemp(prefix='mkhelp-'))

    def go(name, text, board='pb686', setup=None, bug=None):
        h = tmp / (name + '.txt'); h.write_bytes(text.encode('utf-8'))
        out = tmp / (name + '.inc')
        env = dict(os.environ); env.pop('MKHELP_BUG', None)
        if bug: env['MKHELP_BUG'] = bug
        r = subprocess.run([sys.executable, str(ROOT / 'tools/mkhelp.py'), '--board', board, '--help-file', str(h), '--setup', str(setup or SETUP), '--out', str(out)], capture_output=True, text=True, env=env)
        return r.returncode, r.stdout + r.stderr, out.exists()

    rc, msg, wrote = go('good', real)
    rc2, msg2, wrote2 = go('good-neat', real, board='86box-neat')
    res['G0 the real help.txt is accepted for both boards (the baseline every fixture below departs from by ONE defect)'] = (rc == 0 and wrote and rc2 == 0 and wrote2, msg.strip()[:90] + ' / ' + msg2.strip()[:40])

    lines = good.split('\n')
    def idx(prefix):
        return [i for i, l in enumerate(lines) if l.startswith(prefix)]
    def mutate(f):
        L = list(lines); f(L); return '\n'.join(L)
    i05 = idx('@ 0.5 |')[0]
    i03 = idx('@ 0.3 |')[0]
    i00 = idx('@ 0.0 |')[0]
    cpu = idx('@ 1.* | CPU speed | board=pb686')[0]
    ask = idx('$ ask')[0]
    longest = 'x' * 76
    fix = {}
    fix['missing'] = ('an item of a Setup page has no record', mutate(lambda L: [L.pop(i05) for _ in range(3)]), 'has no help record', 'missing', 'pb686', None)
    fix['dup'] = ('a duplicate item record', good + '@ 0.1 | Date (month/day/year)\nCopy one.\nCopy two.\n', 'duplicate record', 'dup', 'pb686', None)
    fix['dupstr'] = ('a duplicate string id', good + '$ ask\nAnother ask.\n', 'duplicate record', 'dup', 'pb686', None)
    npg = len(mkhelp.read_setup(SETUP)['pages'])     # the page past the last, derived; was a typed '@ 3.0', which the Drives page made real
    fix['unknown'] = ('a record for an item that does not exist', good + '@ %d.0 | Nothing\nOne.\nTwo.\n' % npg, 'unknown item', 'unknown', 'pb686', None)
    fix['unknown2'] = ('a record for a row past the end of a page', good + '@ 0.14 | Nothing\nOne.\nTwo.\n', 'unknown item', 'unknown', 'pb686', None)
    fix['unkstr'] = ('a string id that setup.asm never uses', good + '$ nosuchstring\nText.\n', 'not used by setup.asm', 'unknown', 'pb686', None)
    fix['maxlen'] = ('a line of 76 characters (limit %d)' % mkhelp.HELP_LINE_MAX, mutate(lambda L: L.__setitem__(i00 + 1, longest)), 'the limit is', 'maxlen', 'pb686', None)
    fix['maxlen_tok'] = ('a line that is 75 characters only before {RTC_RESET} is replaced by a longer text (limit applies after the replacement)', mutate(lambda L: L.__setitem__(i00 + 1, 'y' * (mkhelp.HELP_LINE_MAX - len('{RTC_RESET}')) + '{RTC_RESET}')), 'the limit is', 'maxlen', 'pb686', None)
    fix['ascii'] = ('a character outside ASCII (e-acute)', mutate(lambda L: L.__setitem__(i00 + 1, 'Café au lait')), 'outside ASCII', 'ascii', 'pb686', None)
    fix['ascii_ctl'] = ('a tab character', mutate(lambda L: L.__setitem__(i00 + 1, 'Tab\there')), 'outside ASCII', 'ascii', 'pb686', None)
    fix['empty'] = ('a record with only one text line (the second is empty)', mutate(lambda L: L.pop(i05 + 2)), 'empty or missing', 'empty', 'pb686', None)
    fix['empty0'] = ('a record with no text at all', mutate(lambda L: [L.pop(i05 + 1) for _ in range(2)]), 'empty or missing', 'empty', 'pb686', None)
    fix['lines3'] = ('a record with three text lines', mutate(lambda L: L.insert(i05 + 3, 'A third line.')), 'text lines', 'lines', 'pb686', None)
    fix['label'] = ('two records exchanged (key and label disagree): the page shows the wrong help', mutate(lambda L: (L.__setitem__(i00, '@ 0.3 | Date (month/day/year)'), L.__setitem__(i03, '@ 0.0 | Time (24-hour clock)'))), 'in setup.asm', 'label', 'pb686', None)
    fix['trailing'] = ('trailing spaces', mutate(lambda L: L.__setitem__(i00 + 1, L[i00 + 1] + '  ')), 'trailing', 'trailing', 'pb686', None)
    fix['token'] = ('an unknown {TOKEN}', mutate(lambda L: L.__setitem__(i00 + 1, 'Value {NOPE} here.')), 'unknown token', 'token', 'pb686', None)
    fix['missstr'] = ('a string setup.asm uses has no record', mutate(lambda L: [L.pop(ask) for _ in range(2)]), 'defines no', 'missing', 'pb686', None)
    fix['board'] = ('the pb686 record of CPU speed removed: refused for pb686', mutate(lambda L: [L.pop(cpu) for _ in range(3)]), 'has no help record', 'missing', 'pb686', None)
    for key, (what, text, needle, bug, board, setup) in fix.items():
        rc, msg, wrote = go(key, text, board=board, setup=setup)
        ok = rc == 1 and needle in msg and not wrote
        rc_b, msg_b, wrote_b = go(key + '-red', text, board=board, setup=setup, bug=bug)
        red = rc_b == 0 and wrote_b                                          # with THAT check switched off the same fixture is accepted: the fixture reaches exactly this check
        res['R-%s mkhelp refuses: %s' % (key, what)] = (ok, f'rc={rc} wrote={wrote} {msg.strip()[:110]!r}')
        res['RED-%s MKHELP_BUG=%s accepts it (so the refusal above is that check, not a side effect)' % (key, bug)] = (red, f'rc={rc_b} wrote={wrote_b}')
    rc, msg, wrote = go('board-neat', fix['board'][1], board='86box-neat')
    res['R-board2 the same text is accepted for the other board (records are per board: 86box-neat has its own CPU speed record)'] = (rc == 0 and wrote, msg.strip()[:80])
    # the item list comes from the Setup table: add a field to the table and the unchanged help.txt is refused
    st = SETUP.read_text(encoding='utf-8')
    st2 = re.sub(r'(        FLD u_defl, 3, 0, 0, )3, 2\n', r'\g<1>3, 2\n        FLD u_fsk, 3, 0, 0, 4, 7\n', st)
    assert st2 != st, 'the last field of the Exit page is not where this fixture looks for it'
    sp = tmp / 'setup-extra-field.asm'; sp.write_bytes(st2.encode('utf-8'))
    rc, msg, wrote = go('newfield', good, setup=sp)
    res['R-newfield a new Setup field (the table, not help.txt, lists the items) without help text stops the build'] = (rc == 1 and 'has no help record' in msg and '3.3' in msg and not wrote, msg.strip()[:120])
    rc, msg, wrote = go('newfield-red', good, setup=sp, bug='missing')
    res['RED-newfield MKHELP_BUG=missing accepts it'] = (rc == 0 and wrote, f'rc={rc}')
    return res


def count_check(board):
    res = {}
    st = mkhelp.read_setup(SETUP, board)['text']        # with this board's rows only
    n_fld = len([l for l in st.split('\n') if re.match(r'^(\w+:)?\s+FLD\s', l)])
    inc = (ROOT / 'build' / board / 'help.inc').read_text()
    m = re.search(r'HELP_ITEMS equ (\d+)', inc)
    n_idx = len(re.findall(r'^hl_\d+_\d+(?::| equ )', inc, re.M))
    res['G1 [%s] item count: FLD rows in setup.asm = HELP_ITEMS in the generated include = hl_ records in it (%d)' % (board, n_fld)] = (m is not None and int(m.group(1)) == n_fld == n_idx and n_fld > 0, f'FLD={n_fld} HELP_ITEMS={m.group(1) if m else None} hl={n_idx}')
    return res


# ------------------------------------------------------------------------------------------------------------------------------------------------
def show(r, want_fail=()):
    for k, (ok, msg) in r.items():
        print('PASS' if ok else 'FAIL', k, '|', msg)


def red(flag, board, checks, runner):
    """drive a RED build: every check in `checks` (a name prefix) must FAIL on it"""
    rr = runner(*build((flag,), board=board), board)
    miss = []
    for k, (ok, msg) in rr.items():
        print('PASS' if ok else 'FAIL', k, '|', msg)
    for w in checks:
        hit = [v for k, v in rr.items() if k.startswith(w + ' ')]
        if not hit or hit[0][0]:
            miss.append(w)
    print('PASS RED' if not miss else 'FAIL RED', flag, ('caught ' if not miss else 'NOT CAUGHT ') + ','.join(checks if not miss else miss))
    return not miss


if __name__ == '__main__':
    failed = False
    print('--- mkhelp.py on fixtures (the generator is the guard; each fixture has a MKHELP_BUG partner)')
    r = mkhelp_fixtures(); show(r); failed |= not all(ok for ok, _ in r.values())
    for board in ('86box-neat', 'pb686'):
        print('--- good build', board)
        img, syms = build(('-DATLAS_EXT_PROBE',), board=board)
        r = {}
        for fn in (help_and_dialog, defaults_and_notice):
            r.update(fn(img, syms, board))
        r.update(count_check(board))
        if board == 'pb686':
            r.update(pb686_defaults_overwrite(img, syms, board))
        show(r)
        failed |= not all(ok for ok, _ in r.values())
    print('--- RED builds: each broken variant must fail the named guard')
    def full(img, syms, board):
        r = {}
        for fn in (help_and_dialog, defaults_and_notice):
            r.update(fn(img, syms, board))
        return r
    caught = True
    caught &= red('-DBUG_NODIALOG', '86box-neat', ('D1', 'D3', 'D7', 'D8'), full)
    caught &= red('-DBUG_HELPOFF1', '86box-neat', ('H1',), full)
    caught &= red('-DBUG_NODEF144', '86box-neat', ('F1', 'F2', 'F3'), full)
    caught &= red('-DBUG_NOCSTFLAG', 'pb686', ('F3', 'F5'), full)
    caught &= red('-DBUG_NOCSTSHOW', 'pb686', ('N1',), full)
    def full_pb(img, syms, board):
        r = full(img, syms, board)
        r.update(pb686_defaults_overwrite(img, syms, board))
        return r
    caught &= red('-DBUG_FOREIGN_OVERWRITE', 'pb686', ('C1',), full_pb)      # M11b: the pre-D38 behaviour (Load defaults overwrites the Phoenix disk-type bytes) fails C1
    sys.exit(0 if (not failed and caught) else 1)
