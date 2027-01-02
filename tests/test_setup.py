# SPDX-License-Identifier: MIT
"""M3 Setup logic under Unicorn: scripted keys through the REAL int16 (BDA ring), CMOS emulated, 8042 reset caught.
Usage: python tests/test_setup.py            (builds good + RED variants itself)"""
import sys; sys.path.insert(0, 'tests')
from harness import *
from screen import Screen, setup_any, setup_attrs, setup_table
from setupnav import SetupNav
NAV = SetupNav('86box-neat')                   # the board harness.build uses by default: pages, items and rows from src/setup/setup.asm
A_N, A_S, A_T = setup_attrs()                 # Setup's own colour attributes (normal, selected, title), parsed from src/setup/setup.asm
M_N, M_S, M_T = setup_attrs(True)             # and the monochrome ones

UP, DN, LF, RT, TAB, ENT, ESC, F10 = 0x4800, 0x5000, 0x4B00, 0x4D00, 0x0F09, 0x1C0D, 0x011B, 0x4400
KY, KN = 0x1579, 0x316E                                   # M10: 'y', 'n' (answers to the Load defaults prompt)
SAVE = [F10, UP, UP, ENT]                                 # M11 (D32): F10 opens the leave dialog with 'Return to Setup' highlighted; Up, Up reaches 'Save changes and reboot', Enter takes it
DISCARD = [ESC, UP, ENT]                                  # M11: Esc after an edit opens the dialog; Up reaches 'Exit discarding changes', Enter takes it
RTC_REGS = {0, 2, 4, 6, 7, 8, 9, 0x0B}


def s1_writes_ok(writes, has_runa, a_before):
    """Which CMOS registers may a Setup save write? (2026-11-26, D350 item 1.)  The clock registers (RTC_REGS), 0Eh, 10h-3Fh, never 0Fh.
    Status A (0Ah): since F-RTC-2 (8942cc08, M19_NO_RTC2; rtc_runa in src/core/cmos.asm) the save starts a stopped divider, so an image that has
    rtc_runa writes 0Ah exactly once, 26h, when the fixture's divider bits 6-4 are not 010b, and never otherwise; an image without rtc_runa never
    writes it.  Until this date S1 allowed no write to 0Ah at all, so it failed on every image after 8942cc08 (first seen 2026-11-19).
    -> (ok, text)"""
    regs = {r for r, _ in writes}
    a = [v for r, v in writes if r == 0x0A]
    want_a = [0x26] if has_runa and (a_before >> 4) & 7 != 2 else []
    other = sorted((regs - RTC_REGS - {0x0A}) - ({0x0E} | set(range(0x10, 0x40))))
    ok = not other and 0x0F not in regs and a == want_a
    return ok, 'outside the set %s, 0Ah writes %s (want %s)' % ([hex(r) for r in other], ['%02X' % v for v in a], ['%02X' % v for v in want_a])


def setup_machine(img, syms, cmos, keys, mode=3):
    m = Machine(img, syms, cmos)
    uc = m.uc
    uc.mem_write(0x9100, bytes([0xCF]))                       # IRET stub for INT 10h
    m.int10 = []                                              # M10: AX of every INT 10h Setup issues (mode set at entry, restore at exit)
    def int10(u, a, sz, ud):
        ax = u.reg_read(UC_X86_REG_AX); m.int10.append(ax)
        if ax < 0x100: u.mem_write(0x449, bytes([ax & 0x7F]))  # a mode set: the BDA names the new mode, as the real call does
    uc.hook_add(UC_HOOK_CODE, int10, begin=0x9100, end=0x9100)
    uc.mem_write(0x10 * 4, (0x9100).to_bytes(2, 'little') + (0).to_bytes(2, 'little'))
    uc.mem_write(0x16 * 4, syms['int16'].to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little'))
    uc.mem_write(0x15 * 4, syms['int15'].to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little'))   # M15 OSH: INT 16h's key wait calls INT 15h 9002h; POST would point INT 15h at int15
    bda = bytearray(0x100)
    bda[0x49] = mode
    ring = 0x1E if len(keys) <= 15 else 0x100                  # M11: the leave dialog needs more keys than the 16-slot ring of the BDA holds: use a larger ring at 40:0100 (the pointers 40:80/82 say where it is)
    end = 0x3E if len(keys) <= 15 else 0x100 + 2 * 48
    for off, v in ((0x1A, ring), (0x80, ring), (0x82, end)):
        bda[off:off + 2] = v.to_bytes(2, 'little')
    assert len(keys) <= (end - ring) // 2 - 1
    uc.mem_write(0x400, bytes(bda))
    for i, k in enumerate(keys):
        uc.mem_write(0x400 + ring + 2 * i, k.to_bytes(2, 'little'))
    uc.mem_write(0x41C, (ring + 2 * len(keys)).to_bytes(2, 'little'))
    return m


def run(img, syms, cmos, keys, mode=3):
    m = setup_machine(img, syms, cmos, keys, mode)
    m.call('setup_main')
    ip = m.uc.reg_read(UC_X86_REG_EIP)
    outcome = 'save-reset' if m.reset_req else 'return' if ip == m.stub else 'waiting-for-key'
    return m, outcome


def screen_row(m, row):
    # characters AND attribute: a non-blank cell that does not carry one of Setup's own attributes (src/setup/setup.asm V_AN/V_AS/V_AT) reads as NUL (M12, D63 item 2)
    return Screen.read(m).row_text(row, setup_any())


ROW4 = tuple(NAV.labels(i)[0][0].ljust(11)[:11] for i in range(len(NAV.pages)))     # row 4 of every page
ASK = NAV.keys('Restore all defaults') + [ENT]             # up to the question
FA = NAV.keys('Floppy A: drive type')


def scenarios(img, syms):
    global NP
    NP = (syms['f_std'] - syms['pages']) // 6     # the page count, from the built pages table (6 bytes an entry, f_std follows it), never typed
    res = {}
    base = cmos_default()
    base[0x08] = 0x01; base[0x39] = 2; fix_sums(base)

    # S0 navigation: Tab shows the Advanced page; Down moves the highlight (attribute 30h on the selected row)
    m, out = run(img, syms, bytearray(base), [TAB, DN])
    ok = out == 'waiting-for-key' and 'Boot order' in screen_row(m, 4) and 'Standard' in screen_row(m, 2)
    sel_row = [r for r in range(4, 8) if m.uc.mem_read(0xB8000 + r * 160 + 9, 1)[0] == A_S]
    res['S0 navigation (Tab page, Down highlight)'] = (ok and sel_row == [5], f'{out} rows={sel_row} {screen_row(m,4)[:30]!r}')

    # S1 edit + save: month +1, floppy A -> 360 KB, Advanced boot order +1, F10
    keys = [RT] + FA + [RT, TAB, LF] + SAVE               # boot order 2 -> Left -> 1
    c = bytearray(base)
    m, out = run(img, syms, c, keys)
    wok, wwhy = s1_writes_ok(m.cmos_writes, 'rtc_runa' in syms, base[0x0A])
    ok = out == 'save-reset' and c[0x10] == 0x10 and c[0x39] == 1 and c[0x08] == 0x02 and sums_ok(c) and wok
    res['S1 edit+save writes CMOS, RTC, checksums valid'] = (ok, f'{out} 10h={c[0x10]:02X} 39h={c[0x39]} 08h={c[0x08]:02X} sums_ok={sums_ok(c)} writes: {wwhy}')

    # S1b (2026-11-26, D350 item 1, D352 item 3): the same save with status A already running (26h): no write to 0Ah at all, on any image
    c = bytearray(base); c[0x0A] = 0x26; fix_sums(c)
    m, out = run(img, syms, c, keys)
    wok, wwhy = s1_writes_ok(m.cmos_writes, 'rtc_runa' in syms, 0x26)
    res['S1b the same save with the RTC divider running (0Ah = 26h): status A is not written'] = (out == 'save-reset' and wok and 0x0A not in {r for r, _ in m.cmos_writes}, f'{out} writes: {wwhy}')

    # S2 Esc discards: same edits, then Esc: no CMOS write at all, CMOS bytes unchanged
    c = bytearray(base); before = bytes(c)
    m, out = run(img, syms, c, [RT] + FA + [RT, TAB, LF] + DISCARD)
    res['S2 Esc writes nothing'] = (out == 'return' and not m.cmos_writes and bytes(c) == before,
                                    f'{out} writes={len(m.cmos_writes)} unchanged={bytes(c) == before}')

    # S3 load defaults then save: boot order back to 0, checksums valid
    c = bytearray(base)
    m, out = run(img, syms, c, ASK + [KY] + SAVE)
    res['S3 Load defaults (Y at the prompt) + F10'] = (out == 'save-reset' and c[0x39] == 0 and c[0x38] == 0xA2 and sums_ok(c),
                                     f'{out} 39h={c[0x39]} sums_ok={sums_ok(c)}')

    # S4 monochrome: BDA video mode 7 -> draws at B000:0 with attribute 70h (selected) / 07h (normal)
    m = setup_machine(img, syms, bytearray(base), FA)
    ra = NAV.row('Floppy A: drive type')
    m.uc.mem_write(0x449, bytes([7]))
    m.call('setup_main')
    raw = bytes(m.uc.mem_read(0xB0000, 4000))
    rowa = raw[ra * 160:(ra + 1) * 160]
    sel = rowa[9] == M_S and raw[4 * 160 + 9] == M_N and raw[2 * 160 + 1] == M_N and raw[1] == M_S
    res['S4 monochrome attributes at B000:0'] = (sel and Screen.read(m, 0xB0000).row_text(ra, setup_any(True))[4:12] == 'Floppy A', f'attr sel={rowa[9]:02X} normal={raw[4*160+9]:02X}')
    # ---- M10: tab-bar focus. What a user sees is read off the screen (tab text and attribute, highlighted row, status, legend), not from Setup's variables.
    def view(m, mono=False):
        raw = bytes(m.uc.mem_read(0xB0000 if mono else 0xB8000, 4000))
        scr = Screen(raw)
        txt = lambda r, a=0, b=80: scr.row_text(r, setup_any(mono))[a:b]      # characters AND attribute (Setup's own attributes, derived from setup.asm)
        attr = lambda r, c: raw[r * 160 + c * 2 + 1]
        at = [txt(2).index(n) for n in NAV.pages]
        tabs = [(txt(2, c - 1, c + len(n) + 1), attr(2, c)) for c, n in zip(at, NAV.pages)]
        odd = [i for i in range(NP) if all(tabs[i][1] != tabs[j][1] for j in range(NP) if j != i)]   # current page = the tab drawn differently from all the others
        sel_attr = M_S if mono else A_S
        # M15 UXP (UX-20, CC-S): the current page is bracketed in both focus zones, so the bar focus is read from the tab attribute (reverse video), not from '['
        return dict(bar=any(a == sel_attr for t, a in tabs), page=odd[0] if len(odd) == 1 else None, tabs=tabs,
                    sel=[r for r in range(4, 18) if attr(r, 4) == sel_attr], legend=txt(NAV.KEYS).strip(), scr=scr,
                    row4=txt(4, 4, 15), status=txt(NAV.STATUS).strip(), help=txt(NAV.HELP).strip(), help2=txt(NAV.HELP + 1).strip())

    def nav(keys, mode=3, mono=False):
        m = setup_machine(img, syms, bytearray(base), keys, mode)
        if mono:
            m.uc.mem_write(0x449, bytes([7]))
        m.call('setup_main')
        ip = m.uc.reg_read(UC_X86_REG_EIP)
        return m, ('save-reset' if m.reset_req else 'return' if ip == m.stub else 'waiting-for-key'), view(m, mono)

    m, out, v = nav([UP])
    res['N1 Up from the first row: the tab bar has the focus (Standard, [brackets], reverse video), no row highlighted, legend switches'] = (
        out == 'waiting-for-key' and v['bar'] and v['page'] == 0 and v['tabs'][0][0].startswith('[Standard]') and v['tabs'][0][1] == A_S
        and v['sel'] == [] and 'Into the page' in v['legend'], f"{out} {v['tabs']} sel={v['sel']} legend={v['legend'][:30]!r}")

    pg = {}
    for name, keys in (('a', [UP, RT]), ('b', [UP, RT, RT]), ('c', [UP] + [RT] * NP), ('d', [UP, LF]), ('e', [UP] + [LF] * 14)):
        m, out, v = nav(keys)
        pg[name] = (v['bar'], v['page'], v['row4'][:11])
    want = {'a': (True, 1, ROW4[1]), 'b': (True, 2, ROW4[2]), 'c': (True, 0, ROW4[0]), 'd': (True, NP - 1, ROW4[NP - 1]), 'e': (True, -14 % NP, ROW4[-14 % NP])}
    res['N2 Left/Right on the bar switch page and wrap both ways (Right x1 Advanced, x2 Drives, x%d Standard; Left x1 the last page; Left x14 = page %d; %d pages)' % (NP, -14 % NP, NP)] = (
        pg == want, str(pg))

    ret = {}
    for name, keys in (('down', [UP, RT, DN]), ('enter', [UP, RT, ENT]), ('downdown', [UP, RT, DN, DN])):
        m, out, v = nav(keys)
        ret[name] = (v['bar'], v['page'], v['sel'])
    res['N3 Down or Enter returns focus into the page (Advanced, first row highlighted); one more Down moves to the second row'] = (
        ret == {'down': (False, 1, [4]), 'enter': (False, 1, [4]), 'downdown': (False, 1, [5])}, str(ret))

    tb = {}
    for name, keys in (('body', [TAB]), ('bar', [UP, TAB]), ('wrap', [TAB] * NP), ('barwrap', [UP] + [TAB] * NP)):
        m, out, v = nav(keys)
        tb[name] = (v['bar'], v['page'])
    res['N4 Tab still works as the secondary way: next page from the body and from the bar (focus unchanged), wraps after the last page (%d pages)' % NP] = (
        tb == {'body': (False, 1), 'bar': (True, 1), 'wrap': (False, 0), 'barwrap': (True, 0)}, str(tb))

    m, out, v = nav([UP, UP, UP])
    res['N5 Up on the bar does nothing (no wrap to the last row)'] = (out == 'waiting-for-key' and v['bar'] and v['page'] == 0 and v['sel'] == [], f"{out} {v['bar']} {v['page']} {v['sel']}")

    c = bytearray(base); before = bytes(c)
    m, out = run(img, syms, c, [RT, UP, RT] + DISCARD)     # edit month, move to the bar, change page, Esc (asks, M11), discard
    c2 = bytearray(base)
    m2, out2 = run(img, syms, c2, [UP, RT, LF, LF, ESC, UP, ENT])         # no edit: Esc leaves at once (M11); the two keys behind it are for the BUG_BAREDIT build, where the bar edited the row and Esc asks
    res['N5b Esc from the bar (with and without an edit made earlier) discards: returns, writes nothing'] = (
        out == 'return' and not m.cmos_writes and bytes(c) == before and out2 == 'return' and not m2.cmos_writes and bytes(c2) == bytes(base),
        f'{out}/{out2} writes={len(m.cmos_writes)}/{len(m2.cmos_writes)}')

    c = bytearray(base)
    m, out = run(img, syms, c, [UP, RT, RT, LF, DN, DN, UP, UP, UP, TAB, UP, LF, ENT, DN] + SAVE)   # a lap round the bar, the rows and the bar again, then F10
    regs = {r for r, _ in m.cmos_writes}
    res['N6 pure navigation then F10: every CMOS byte identical to the start (checksums included), no RTC register written, reset requested'] = (
        out == 'save-reset' and bytes(c) == bytes(base) and not (regs & RTC_REGS) and bool(regs), f'{out} identical={bytes(c) == bytes(base)} rtc_regs={sorted(regs & RTC_REGS)} writes={len(m.cmos_writes)}')

    m, out, v = nav([DN] * len(NAV.labels('Standard')))      # the last Down wraps to the first item
    m2, out2, v2 = nav([TAB] * NAV.page('Exit') + [DN] * len(NAV.labels('Exit')))     # Exit page: the last Down wraps to the first row (four rows since v0.95)
    res['N7 Down from the last row wraps to the first (M9g behaviour kept)'] = (v['sel'] == [4] and v2['sel'] == [4] and not v['bar'], f"{v['sel']} {v2['sel']}")

    m, out, v = nav([UP], mono=True)
    m3, out3, v3 = nav(FA, mono=True)
    ok = (v['bar'] and v['tabs'][0][0].startswith('[Standard]') and v['tabs'][0][1] == M_S and v['sel'] == []
          and (not v3['bar']) and v3['tabs'][0][1] == M_T and v3['tabs'][0][0].startswith('[Standard]') and v3['sel'] == [NAV.row('Floppy A: drive type')])      # M15 UXP (UX-20): bracketed in the body zone too
    res['N8 monochrome (mode 7): bar focus = reverse video 70h + [brackets]; body focus = bright 0Fh [tab] and one reverse row 70h; no colour needed'] = (
        ok, f"bar={v['tabs'][0]} body={v3['tabs'][0]} rows={v['sel']}/{v3['sel']}")

    # Load defaults asks first; Esc cancels the question (it must not leave Setup), n and Enter cancel, y loads
    r = {}
    for name, keys in (('esc', ASK + [ESC] + SAVE), ('n', ASK + [KN] + SAVE), ('enter', ASK + [ENT] + SAVE)):
        c = bytearray(base)
        m, out = run(img, syms, c, keys)
        r[name] = (out, c[0x39])
    m, out, v = nav(ASK)
    asking = out == 'waiting-for-key' and v['scr'].has('Restore all defaults?', setup_table()[4]) and v['legend'].startswith('Y Restore') and v['row4'][:11] == 'Save change'
    res['N9 Load defaults asks Y/N first: Esc, n and Enter cancel (Esc does NOT leave Setup; F10 afterwards saves the untouched boot order 2)'] = (
        asking and r == {'esc': ('save-reset', 2), 'n': ('save-reset', 2), 'enter': ('save-reset', 2)}, f'{r} asking={asking} keys={v["legend"][:30]!r}')

    m0, o0, v0 = nav([])
    m1, o1, v1 = nav([RT])
    m2, o2, v2 = nav(ASK + [KY])
    m3, o3, v3 = nav(ASK + [KY, DN])
    m4, o4, v4 = nav([UP, RT])
    res['N10 status row 18: blank at start; "* Changes not saved" after an edit; "Defaults loaded" after Y (gone after the next key, the edit mark stays); bar navigation alone sets nothing'] = (
        v0['status'] == '' and v1['status'].startswith('* Changes not saved') and v2['status'].startswith('Defaults loaded') and v3['status'].startswith('* Changes not saved') and v4['status'] == '',
        f"{v0['status'][:10]!r} {v1['status'][:25]!r} {v2['status'][:25]!r} {v3['status'][:25]!r} {v4['status'][:10]!r}")

    m, out, v = nav([])
    m2, out2, v2 = nav([UP])
    res['N11 the last row names the keys that work now: Select and Change on an item, Page and Into the page on the tab bar, Enter Run on the Exit page; the help rows carry the help of the selected item, or of the tab bar'] = (
        'Select' in v['legend'] and 'Change' in v['legend'] and 'Page' in v2['legend'] and 'Into the page' in v2['legend'] and 'Enter Run' in nav([TAB] * NAV.page('Exit'))[2]['legend']
        and all('F10 Save and reboot' in x['legend'] and 'Esc Leave' in x['legend'] for x in (v, v2))
        and v['help'].startswith('Choose the month') and v2['help'] == 'Left/Right select a page. Enter or Down moves into the page.' and v2['help2'] == '', f"{v['legend'][:30]!r} / {v2['legend'][:30]!r} help={v['help'][:30]!r} / {v2['help'][:30]!r}")
    # 0.94: a date or time is one line of three fields: the line is highlighted, and the field that the keys change stands out in it, in colour and without
    N, S_, T_, V_ = setup_table()[:4]; r = {}
    for mono in (False, True):
        tb = setup_table(mono)
        for name, i, col in (('month', 0, 0), ('day', 1, 3), ('year', 2, 6), ('second', 5, 6)):
            _, _, v = nav([DN] * i, mono=mono); s = v['scr']; ln = 4 + i // 3
            cells = [s.attr(ln, c) for c in range(NAV.VCOL, NAV.VCOL + (10 if i < 3 else 8))]; w = 4 if name == 'year' else 2
            r[name, mono] = s.attr(ln, 4) == tb[1] and cells[col:col + w] == [tb[3]] * w and set(cells[:col] + cells[col + w:]) == {tb[1]} and tb[1] != tb[3]
    res['N14 the date and the time: the line is highlighted and exactly the selected field is not, in colour and monochrome'] = (len(r) == 8 and all(r.values()), str({k: v for k, v in r.items() if not v}))

    # 40-column / graphics mode: Setup asks INT 10h for mode 3 (the layout is 80x25) and gives the old mode back at exit
    r = {}
    for md in (1, 3, 7, 0x0D):
        m, out = run(img, syms, bytearray(base), [ESC], mode=md)
        r[md] = [hex(x) for x in m.int10]
    res['N12 BDA mode 1 (40x25) or 0Dh (graphics): INT 10h AX=0003 first, the original mode back at Esc; modes 3 and 7 are left alone: the screen Setup found is put back, and one call sets its cursor (0.94)'] = (
        r == {1: ['0x3', '0x1'], 3: ['0x103'], 7: ['0x107'], 0x0D: ['0x3', '0xd']}, str(r))
    # Date editing keeps the day inside the month (M10): the day's wrap point is the month's length, a new month/year pulls the day back
    def date(y, mo, d, cent, keys):
        c = bytearray(base); c[0x09], c[0x08], c[0x07], c[0x32] = y, mo, d, cent; fix_sums(c)
        m, out = run(img, syms, c, keys)
        return (out, c[0x32], c[0x09], c[0x08], c[0x07])
    r = {
        'jan31 +month, 2024 leap': date(0x24, 0x01, 0x31, 0x20, [RT] + SAVE),
        'jan31 +month, 2023': date(0x23, 0x01, 0x31, 0x20, [RT] + SAVE),
        'jan31 +month, 2000 (4 | 2000)': date(0x00, 0x01, 0x31, 0x20, [RT] + SAVE),
        'jan31 +month, 2100 (not leap)': date(0x00, 0x01, 0x31, 0x21, [RT] + SAVE),
        'jul31 -month': date(0x23, 0x07, 0x31, 0x20, [LF] + SAVE),
        'jul31 +month (Aug has 31)': date(0x23, 0x07, 0x31, 0x20, [RT] + SAVE),
        'feb28 2023 +day wraps to 1': date(0x23, 0x02, 0x28, 0x20, [DN, RT] + SAVE),
        'feb01 2023 -day wraps to 28': date(0x23, 0x02, 0x01, 0x20, [DN, LF] + SAVE),
        'feb29 2024 +year': date(0x24, 0x02, 0x29, 0x20, [DN, DN, RT] + SAVE),
        'apr30 +day wraps to 1': date(0x23, 0x04, 0x30, 0x20, [DN, RT] + SAVE),
    }
    want = {
        'jan31 +month, 2024 leap': ('save-reset', 0x20, 0x24, 0x02, 0x29),
        'jan31 +month, 2023': ('save-reset', 0x20, 0x23, 0x02, 0x28),
        'jan31 +month, 2000 (4 | 2000)': ('save-reset', 0x20, 0x00, 0x02, 0x29),
        'jan31 +month, 2100 (not leap)': ('save-reset', 0x21, 0x00, 0x02, 0x28),
        'jul31 -month': ('save-reset', 0x20, 0x23, 0x06, 0x30),
        'jul31 +month (Aug has 31)': ('save-reset', 0x20, 0x23, 0x08, 0x31),
        'feb28 2023 +day wraps to 1': ('save-reset', 0x20, 0x23, 0x02, 0x01),
        'feb01 2023 -day wraps to 28': ('save-reset', 0x20, 0x23, 0x02, 0x28),
        'feb29 2024 +year': ('save-reset', 0x20, 0x25, 0x02, 0x28),
        'apr30 +day wraps to 1': ('save-reset', 0x20, 0x23, 0x04, 0x01),
    }
    bad = {k: (hex(v[4]), hex(want[k][4])) for k, v in r.items() if v != want[k]}
    res['N13 date editing: the day never exceeds the month (leap years incl. 2000/2100), day wraps at the month length, month/year edits pull the day back'] = (not bad, f'{len(r)} cases, mismatches (got, want day): {bad}')
    return res


if __name__ == '__main__':
    S2_M16 = ('-DM17_NO_S2MARK',)      # M17 S2 (D128): after a development save 38h is A3h, an M17 expectation that tests/test_m17_s2.py owns; this suite keeps the M16 configuration of S2 (D124) (S3, N6)
    good = build(('-DATLAS_EXT_PROBE',) + S2_M16)
    # the S1 register rule driven both ways on synthetic write lists (D350 item 1: a guard that has never failed is not one)
    rule = [('SR1 26h once on a stopped divider, rtc_runa image: allowed', s1_writes_ok([(0x0A, 0x26), (8, 2), (0x10, 0x10)], True, 0x00)[0]),
            ('SR2 no 0Ah write on a stopped divider, rtc_runa image: refused', not s1_writes_ok([(8, 2)], True, 0x00)[0]),
            ('SR3 a value other than 26h in 0Ah: refused', not s1_writes_ok([(0x0A, 0x20)], True, 0x00)[0]),
            ('SR4 0Ah written twice: refused', not s1_writes_ok([(0x0A, 0x26), (0x0A, 0x26)], True, 0x00)[0]),
            ('SR5 0Ah written with the divider already running: refused', not s1_writes_ok([(0x0A, 0x26)], True, 0x26)[0]),
            ('SR6 0Ah written by an image without rtc_runa: refused', not s1_writes_ok([(0x0A, 0x26)], False, 0x00)[0]),
            ('SR7 status C (0Ch) written: refused', not s1_writes_ok([(0x0C, 0)], True, 0x26)[0]),
            ('SR8 0Fh (shutdown byte) written: refused', not s1_writes_ok([(0x0F, 0)], True, 0x26)[0]),
            ('SR9 a register at or above 40h: refused', not s1_writes_ok([(0x40, 0)], True, 0x26)[0])]
    for k, ok in rule:
        print('PASS' if ok else 'FAIL', k)
    rule_rc = 0 if all(ok for _, ok in rule) else 1
    # the image without F-RTC-2 (M19_NO_RTC2): S1 must hold with no write to 0Ah (the other branch of the rule, on a real image)
    print('--- build -DM19_NO_RTC2 (S1 and S1b only)')
    r0 = scenarios(*build(('-DATLAS_EXT_PROBE', '-DM19_NO_RTC2') + S2_M16))
    for k in [x for x in r0 if x.startswith('S1')]:
        print('PASS' if r0[k][0] else 'FAIL', k, '[M19_NO_RTC2] |', r0[k][1]); rule_rc |= 0 if r0[k][0] else 1
    print('--- good build')
    r = scenarios(*good)
    for k, (ok, msg) in r.items():
        print('PASS' if ok else 'FAIL', k, '|', msg)
    rc = rule_rc | (0 if all(ok for ok, _ in r.values()) else 1)
    for flag, want in (('-DBUG_NOSUM', ('S1',)), ('-DBUG_ESCWRITE', ('S2', 'N5b')), ('-DBUG_NOBAR', ('N1', 'N3')), ('-DBUG_NOWRAP', ('N2',)),
                       ('-DBUG_NORETURN', ('N3',)), ('-DBUG_BARNOTAB', ('N4',)), ('-DBUG_BAREDIT', ('N6',)), ('-DBUG_DNSTOP', ('N7',)),
                       ('-DBUG_NOFOCUSMARK', ('N1', 'N8')), ('-DBUG_NOCONFIRM', ('N9',)), ('-DBUG_NODIRTY', ('N10',)), ('-DBUG_LEGENDSAME', ('N11',)),
                       ('-DBUG_NOFORCE80', ('N12',)), ('-DBUG_NODIM', ('N13',))):
        print('--- RED build', flag)
        rr = scenarios(*build((flag,) + S2_M16))
        for k, (ok, msg) in rr.items():
            print('PASS' if ok else 'FAIL', k, '|', msg)
        miss = [w for w in want if rr[[x for x in rr if x.startswith(w + ' ')][0]][0]]
        print('RED', flag, 'caught ' + ','.join(want) if not miss else 'NOT CAUGHT ' + ','.join(miss))
        rc |= 0 if not miss else 2
    sys.exit(rc)
