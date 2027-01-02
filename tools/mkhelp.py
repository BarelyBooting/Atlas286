#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""M11 / D31: generate the Setup help tables (build/<board>/help.inc) from the plain text file src/setup/help.txt.

    python tools/mkhelp.py [--board NAME] [--help src/setup/help.txt] [--setup src/setup/setup.asm] [--out FILE]

The Setup field tables in src/setup/setup.asm are the ONLY list of items: the page/row numbers, the labels and how many items there are are all
read from them here, never typed.  src/setup/help.txt is the ONLY text: two lines per item and one line per Setup string, written by hand.

help.txt format (plain ASCII; a line starting with '#' is a comment, blank lines are ignored):
    @ <page>.<row> | <label>                 one item: header, then EXACTLY two text lines.  <label> must equal the label in setup.asm
                                             (compared with leading spaces stripped); it is a check, not a lookup, so a reordered table cannot
                                             silently show the wrong help.
    @ <page>.<row> | <label> | board=a,b     the same item for the named boards only (boards/<name>): exactly one record must apply to a board
    ... | uxp=on   or   ... | uxp=off        M15 UXP: the record applies only to a build with the UXP group (uxp=on: no -DM15_NO_UXP in ATLAS_NASM_DEFS)
                                             or only to one without it (uxp=off); a record for the other state is not checked against this build's
                                             source and not emitted. Combines with board= in either order. The Setup labels and the hs_ references are
                                             read from the M15_NO_UXP branch the build assembles (tools/uxpbranch.py).
    ... | uxp2=on  or   ... | uxp2=off       M15 UXP2 (D98): the same for the UXP2 group (-DM15_NO_UXP2); combines with uxp= and board= in any order.
    ... | fps1=on  or   ... | fps1=off       M17 FPS-1 (D154): the same for -DM17_NO_FPS1, read from ATLAS_NASM_DEFS AND NASMENV (the M16 configuration of
                                             tools/m16_identity.py reaches NASM through NASMENV), so the switch rebuilds the old help bytes; combines with the others.
    ... | fd06=on  or   ... | fd06=off       M18 FD-06: the same for -DM18_NO_FD06 (the "Primary IDE channel" row), ATLAS_NASM_DEFS and NASMENV as beep=.
    ... | relabel=on  or  ... | relabel=off  M18.1 relabel (AR-79 D262): the same for -DM18_NO_RELABEL (relabel=off: the M18 labels), ATLAS_NASM_DEFS and NASMENV as fd06=.
    ... | timing=on  or   ... | timing=off   0.95: the same for the wait states on the Chipset page (ATLAS_TIMING in the board's profile.inc, -DM19_NO_TIMING).
    $ <id>                                   one Setup string (status line, dialog, legend ...), then EXACTLY one text line.  <id> must be used by
    $ <id> | board=a,b                       setup.asm as hs_<id>, and every hs_<id> setup.asm uses must be defined.
    = "<phrase>"                             a phrase that many texts repeat. The ROM holds it once (hp_<n>) and a text names it by the byte 80h + n, which vstr in
                                             setup.asm expands; the screen shows the same text.
    {NAME} in a text line is replaced by a fact derived from the source (PRIV_KB, DEF_FLOPPY_A, DEF_FLOPPY_B, DEF_BOOT, DEF_SERIAL, DEF_MON, RTC_RESET);
    the length limit is applied AFTER the replacement.

REFUSES (exit 1, nothing written): an item of a Setup page with no record; a record for an item that does not exist; a duplicate record;
a duplicate or unknown string id; a label that differs; a text line longer than HELP_LINE_MAX; a character outside ASCII 32-126 (anywhere in the file);
trailing spaces; an empty or missing text line; a wrong number of text lines; an unknown {TOKEN}.
MKHELP_BUG=<name[,name]> (tests only) switches one check off so the tests can show that the refusal fixtures really catch a defect:
    maxlen, ascii, dup, unknown, missing, empty, label, lines, trailing, token, uxp (the M15_NO_UXP switch is ignored: every build reads as the FULL one),
    uxp2 (the same for M15_NO_UXP2)."""
import argparse, os, pathlib, re, sys, functools

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import uxpbranch
CHIP_ROOM = {False: 265, True: 139}      # 0.95: bytes of help text the block shadow_b (src/core/entries.asm) has room for, without and with the wait states
HELP_LINE_MAX = 75          # THE one constant: columns 3-77 of the Setup screen (docs/M10-setup-ux-review.md section 3). Emitted into help.inc as HELP_LINE_MAX.
BUGS = set(filter(None, os.environ.get('MKHELP_BUG', '').split(',')))


class Refused(Exception):
    pass


def active(name):
    return name not in BUGS


def uxp_off():
    """M15 UXP: this build leaves the UXP group out (-DM15_NO_UXP in ATLAS_NASM_DEFS, the variable tools/build.py hands to NASM)"""
    return active('uxp') and uxpbranch.uxp_off(os.environ.get('ATLAS_NASM_DEFS', ''))


def fps1_off():
    """M17 FPS-1 (D154): this build has -DM17_NO_FPS1, in ATLAS_NASM_DEFS or in NASMENV (both reach NASM)"""
    return uxpbranch.fps1_off(os.environ.get('ATLAS_NASM_DEFS', '').split() + os.environ.get('NASMENV', '').split())


def uxp2_off():
    """M15 UXP2 (D98): this build leaves the UXP2 group out (-DM15_NO_UXP2 in ATLAS_NASM_DEFS)"""
    return active('uxp2') and uxpbranch.uxp2_off(os.environ.get('ATLAS_NASM_DEFS', ''))


def nasmenv_opts():
    """the options NASM itself reads from NASMENV on every run (NASM: split at spaces; a first character that is not '-' is the separator instead).
    The M16 configuration of tools/m16_identity.py and the mutants of tools/mutscore.py hand their -D switches to NASM this way, not in ATLAS_NASM_DEFS."""
    v = os.environ.get('NASMENV', '')
    if not v:
        return []
    if v[0] != '-':
        return [x for x in v[1:].split(v[0]) if x]
    return v.split()


def beep_off():
    """M17 B2-16: this build leaves the "Beep after POST" Setup item out (-DM17_NO_POSTBEEP in ATLAS_NASM_DEFS or in NASMENV: whichever way NASM sees the switch, the help text follows it)"""
    return uxpbranch.beep_off(os.environ.get('ATLAS_NASM_DEFS', '').split() + nasmenv_opts())


def relabel_off():
    """M18.1 relabel (AR-79 D262): this build keeps the M18 Setup labels (-DM18_NO_RELABEL in ATLAS_NASM_DEFS or in NASMENV)"""
    return uxpbranch.relabel_off(os.environ.get('ATLAS_NASM_DEFS', '').split() + nasmenv_opts())


def abswap_off():
    """M19 A:/B: swap: this build leaves the "Swap floppy drives" Setup item out (-DM19_NO_ABSWAP in ATLAS_NASM_DEFS or in NASMENV)"""
    return uxpbranch.abswap_off(os.environ.get('ATLAS_NASM_DEFS', '').split() + nasmenv_opts())


def v095():
    """v0.95: the changes this build has (uxpbranch.V095_NEEDS), whichever way NASM gets its switches"""
    return uxpbranch.v095_on(os.environ.get('ATLAS_NASM_DEFS', '').split() + nasmenv_opts())


def fd06_off():
    """M18 FD-06: this build leaves the "Primary IDE channel" Setup item out (-DM18_NO_FD06 in ATLAS_NASM_DEFS or in NASMENV)"""
    return uxpbranch.fd06_off(os.environ.get('ATLAS_NASM_DEFS', '').split() + nasmenv_opts())


# ---- the source: Setup tables ------------------------------------------------------------------------------------------------------------------
def db_text(body):
    """the text of a `db 'abc', 39, 'def', 0` operand list (numbers are bytes; the final 0 is dropped)"""
    out, i = [], 0
    while i < len(body):
        c = body[i]
        if c == "'":
            j = body.index("'", i + 1)
            out.append(body[i + 1:j])
            i = j + 1
        elif c == ';':
            break
        elif c.isdigit():
            m = re.match(r'\d+', body[i:])
            n = int(m.group(0))
            if n:
                out.append(chr(n))
            i += len(m.group(0))
        else:
            i += 1
    return ''.join(out)


def speed_ctl(board, root=ROOT):
    """0.94: the board has a CPU speed line (boards/<board>/profile.inc defines ATLAS_SPEED_CTL): only such a board has the "CPU speed" row"""
    p = pathlib.Path(root) / 'boards' / board / 'profile.inc'
    return p.exists() and re.search(r'^\s*%define\s+ATLAS_SPEED_CTL\b', p.read_text(encoding='utf-8'), re.M) is not None


def atapi_on(board, root=ROOT):
    """0.96: the board has the CD-ROM and Zip code (ATLAS_ATAPI in its profile.inc): only such a board has the two "Boot from" rows"""
    p = pathlib.Path(root) / 'boards' / board / 'profile.inc'
    return p.exists() and re.search(r'^\s*%define\s+ATLAS_ATAPI\b', p.read_text(encoding='utf-8'), re.M) is not None


def timing_on(board, root=ROOT):
    """0.95: the Chipset page has the wait states and the bus clock (ATLAS_TIMING in the board's profile.inc, and no -DM19_NO_TIMING)"""
    p = pathlib.Path(root) / 'boards' / board / 'profile.inc'
    return shadow_on(board, root) and '-DM19_NO_TIMING' not in os.environ.get('ATLAS_NASM_DEFS', '').split() + nasmenv_opts() and \
        re.search(r'^\s*%define\s+ATLAS_TIMING\b', p.read_text(encoding='utf-8'), re.M) is not None


def shadow_on(board, root=ROOT):
    """0.95: the board has the Chipset page (its profile.inc defines ATLAS_SHADOW, and this build has no -DM19_NO_SHADOW)"""
    p = pathlib.Path(root) / 'boards' / board / 'profile.inc'
    return '-DM19_NO_SHADOW' not in os.environ.get('ATLAS_NASM_DEFS', '').split() + nasmenv_opts() and p.exists() and \
        re.search(r'^\s*%define\s+ATLAS_SHADOW\b', p.read_text(encoding='utf-8'), re.M) is not None


def mfmset_off(board, root=ROOT):
    """0.95: this build has no "MFM hard disks" row. The conditions are read from src/core/priv.inc, the %ifdef / %ifndef nest around %define MFMSET_ON"""
    m = re.search(r'^%ifdef ATLAS_OWN_CMOS\s*\n(?:(?!^%endif).*\n)*?%define MFMSET_ON\b', (ROOT / 'src/core/priv.inc').read_text(encoding='utf-8'), re.M)
    if not m:
        raise Refused('src/core/priv.inc: the conditions of MFMSET_ON were not found')
    defs = {d[2:].split('=')[0] for d in os.environ.get('ATLAS_NASM_DEFS', '').split() + nasmenv_opts() if d.startswith('-D')}
    p = pathlib.Path(root) / 'boards' / board / 'profile.inc'
    if p.exists():
        defs |= set(re.findall(r'^\s*%define\s+(\w+)', p.read_text(encoding='utf-8'), re.M))
    return not all((name in defs) == (kind == 'ifdef') for kind, name in re.findall(r'^%(ifdef|ifndef)\s+(\w+)', m.group(0), re.M))


def read_setup(path, board='pb686'):
    """-> dict(pages=[(label, [FLD,...])], labels={u_x: text}, enums={name: [labels]}, text=<source>)"""
    text = uxpbranch.assembled_text(pathlib.Path(path).read_text(encoding='utf-8'), uxp_off(), uxp2_off(), beep_off(), fps1_off(), fd06_off(), relabel_off(), abswap_off(), not speed_ctl(board), mfmset_off(board), v095(), not shadow_on(board), not timing_on(board), not atapi_on(board))     # M15 UXP, UXP2, M17 B2-16, FPS-1, M18 FD-06: only what this build assembles
    lines = text.splitlines()
    labels = {}
    for ln in lines:
        m = re.match(r'^(u_\w+):\s*db\s+(.*)$', ln) or re.match(r"^\s+USTR\s+(u_\w+)\s*,\s*('[^']*')", ln)
        if m:
            labels[m.group(1)] = db_text(m.group(2))
    pages = []
    for ln in lines:
        m = re.match(r'^(?:pages:)?\s+dw\s+(u_\w+)\s*,\s*(\d+|N_\w+)\s*,\s*(f_\w+)\s*(?:;.*)?$', ln) or re.match(r'^pages:\s+dw\s+(u_\w+)\s*,\s*(\d+|N_\w+)\s*,\s*(f_\w+)\s*(?:;.*)?$', ln)
        if m:
            pages.append((m.group(1), int(m.group(2)) if m.group(2).isdigit() else None, m.group(3)))      # N_x: counted by NASM from the table itself
    if not pages:
        raise Refused('no `pages:` table found in ' + str(path))
    tables = {}
    for _, _, tname in pages:
        idx = [i for i, ln in enumerate(lines) if re.match(r'^' + tname + r':', ln)]
        if len(idx) != 1:
            raise Refused('field table %s: %d definitions' % (tname, len(idx)))
        rows, i = [], idx[0]
        while i < len(lines):
            ln = lines[i]
            m = re.match(r'^(?:\w+:)?\s+FLD\s+(.*?)\s*(?:;.*)?$', ln)
            if i != idx[0] and re.match(r'^\w+:', ln):
                break                                   # the next table starts
            if m:
                rows.append([a.strip() for a in m.group(1).split(',')])
            elif re.match(r'^\s*%\s*(if|ifdef|ifndef|elif|else|endif)', ln):
                raise Refused('field table %s: a conditional inside the table is not supported by mkhelp (line %d)' % (tname, i + 1))
            elif not ln.strip():
                pass                                    # M17 B2-16: a left-out conditional row leaves an empty line inside the table
            elif i != idx[0]:
                break
            i += 1
        tables[tname] = rows
    out = []
    for pl, cnt, tname in pages:
        if cnt is not None and cnt != len(tables[tname]):
            raise Refused('pages table says %s has %d rows, the table has %d FLD rows' % (tname, cnt, len(tables[tname])))
        out.append((pl, tables[tname]))
    enums = {}
    for m in re.finditer(r'^(en_\w+):\s*db\s+\d+\s*\n\s+dw\s+(.*?)\s*$', text, re.M):
        enums[m.group(1)] = [a.strip() for a in m.group(2).split(',')]
    return dict(pages=out, labels=labels, enums=enums, text=text)


def item_list(setup):
    """-> [(page, row, label_text, FLD args)] in on-screen order"""
    items = []
    for p, (pl, rows) in enumerate(setup['pages']):
        above = None
        for r, fld in enumerate(rows):
            lab = above if fld[0] == '0' else setup['labels'].get(fld[0])      # 0: one more field on the line above (the day and year of a date)
            if lab is None:
                raise Refused('FLD label %s has no `%s: db` line' % (fld[0], fld[0]))
            items.append((p, r, lab, fld))
            above = lab
    return items


# ---- facts from the source (the {TOKENS}) ------------------------------------------------------------------------------------------------------
def is_release():
    """M11b (D37): a RELEASE_BUILD image (ATLAS_NASM_DEFS carries -DRELEASE_BUILD, the same variable tools/build.py hands to NASM) has the release defaults of cmos.asm `def_rel`."""
    return '-DRELEASE_BUILD' in os.environ.get('ATLAS_NASM_DEFS', '').split()


def def_table(cmos_text, name='def_tab'):
    m = re.search(r'^' + name + r':\s*db\s+(.*)$', cmos_text, re.M)
    if not m:
        raise Refused(name + ' not found in cmos.asm')
    vals = [int(v.strip(), 0) for v in m.group(1).split(';')[0].split(',')]
    d, i = {}, 0
    while vals[i] != 0xFF:
        d[vals[i]] = vals[i + 1]
        i += 2
    return d


def enum_default(setup, deftab, label_name):
    fld = [f for _, rows in setup['pages'] for f in rows if f[0] == label_name][0]
    reg, mask, en = int(fld[2], 0), 0x07 if fld[3] == 'SMIR_M' else int(fld[3], 0), fld[5]     # SMIR_M: 0.95, 07h or FFh by board; the default value is the same
    shift = (mask & -mask).bit_length() - 1
    v = (deftab.get(reg, 0) & mask) >> shift
    return setup['labels'][setup['enums'][en][v]]


def facts(setup, root):
    cmos = (root / 'src/core/cmos.asm').read_text(encoding='utf-8')
    priv = (root / 'src/core/priv.inc').read_text(encoding='utf-8')
    dt = def_table(cmos)
    if is_release():
        dt.update(def_table(cmos, 'def_rel'))      # M11b (D37): the entries only a release build has (ROM monitor Off)
    f = {}
    f['PRIV_KB'] = re.search(r'^PRIV_KB\s+equ\s+(\d+)', priv, re.M).group(1)
    f['DEF_FLOPPY_A'] = enum_default(setup, dt, 'u_fa')
    f['DEF_FLOPPY_B'] = enum_default(setup, dt, 'u_fb')
    f['DEF_BOOT'] = enum_default(setup, dt, 'u_boot')
    ser = enum_default(setup, dt, 'u_smir')
    f['DEF_SERIAL'] = ser if ser == 'Off' else 'On at ' + ser
    if any(fld[0] == 'u_smon' for _, rows in setup['pages'] for fld in rows):      # 0.96: the row is there only with -DATLAS_MONITOR
        f['DEF_MON'] = enum_default(setup, dt, 'u_smon')
    # the clock after "RTC lost power": the `mov byte [es:SHB + n], v` lines between `jz .nortc` and `.nortc:` in cmos_post
    blk = cmos.split('jz .nortc', 1)[1].split('.nortc:', 1)[0]
    r = {int(a): int(b, 0) for a, b in re.findall(r'mov byte \[es:SHB \+ (\d+)\],\s*(0x[0-9A-Fa-f]+|\d+)', blk)}
    cent = dt[0x32]
    bcd = lambda v: '%02X' % v
    f['RTC_RESET'] = '%s%s-%s-%s %s:%s:%s' % (bcd(cent), bcd(r[9]), bcd(r[8]), bcd(r[7]), bcd(r[4]), bcd(r[2]), bcd(r[0]))
    # M14 A15: the hard-disk help follows the image: CHS-only disks are served unless the build leaves A15 out (-DM14_NO_A15, the M13 text)
    no15 = '-DM14_NO_A15' in os.environ.get('ATLAS_NASM_DEFS', '').split()
    # M18 D225 (AR-46 item 3): "IDE" in user-visible text; -DM18_NO_IDEW keeps the M17 "ATA" words
    ide = 'ATA' if '-DM18_NO_IDEW' in os.environ.get('ATLAS_NASM_DEFS', '').split() + nasmenv_opts() else 'IDE'      # either way NASM sees it (the M16 configuration uses NASMENV)
    f['HD0_RULE'] = 'No %s LBA: shown as unsupported, never given to DOS or boot.' % ide if no15 else \
        'No %s LBA: CHS mode. Unsupported: shown, never given to DOS.' % ide
    f['HD_MODE1'] = 'Atlas disk I/O requires %s LBA support.' % ide if no15 else 'LBA28 when the disk reports %s LBA, else CHS with its own geometry' % ide
    f['HD_MODE2'] = 'CHS-only IDE disks are not currently supported. Read-only.' if no15 else \
        '(halved past 1024 cylinders). Read-only, fixed by the disk.'
    f['HD1_RULE'] = 'No %s LBA: unsupported.' % ide if no15 else 'No %s LBA: CHS mode.' % ide
    # M15 A1: the PB686 CPU speed row is an editable field (CMOS 34h bit 0) unless the build leaves the speed group out (-DM15_NO_A1, the M14 read-only text)
    noa1 = '-DM15_NO_A1' in os.environ.get('ATLAS_NASM_DEFS', '').split()
    f['SPD_LD3'] = "Only Atlas's own CMOS bytes change. The board's disk-type bytes stay." if noa1 else "Only Atlas's own CMOS bytes and CPU speed (Fast) change. Disk types stay."
    f['SPD_H1'] = "This BIOS does not set the CPU speed. The board's own speed is kept." if noa1 else ('Choose 12 MHz (Fast) or 8 MHz (Slow). Used at every start-up, cold or warm.' if 'POSTWORDS_ON' in v095() else
                                                                                                        'Choose Fast (12 MHz) or Slow (8 MHz). Used at every start-up, cold or warm.')
    # M15 UXP2 (UX-S-06): the chord is spelled Ctrl-Alt-..., as POST and the monitor write Ctrl-Alt-Del; -DM15_NO_UXP2 keeps the old spelling
    f['SPD_H2'] = 'Read-only. There is nothing to change here.' if noa1 else ('Saved with F10. Ctrl+Alt+keypad minus switches it until the next start-up.' if uxp2_off() else
                                                                             'Saved with F10. Ctrl-Alt-keypad minus switches it until the next start-up.')
    return f


# ---- help.txt ----------------------------------------------------------------------------------------------------------------------------------
def parse_help(text, where='help.txt'):
    """-> list of dict(kind '@' or '$', key, label, boards, lines, lineno)"""
    if active('ascii'):
        for n, ln in enumerate(text.split('\n'), 1):
            for ch in ln.rstrip('\r'):
                if not 32 <= ord(ch) <= 126:
                    raise Refused('%s:%d: character U+%04X outside ASCII 32-126' % (where, n, ord(ch)))
    recs, cur = [], None
    for n, raw in enumerate(text.split('\n'), 1):
        ln = raw.rstrip('\r')
        if not ln.strip() or ln.startswith('#'):
            continue
        if ln.startswith('= "'):
            if not re.fullmatch(r'= "[^"\']{2,}"( \| (has|not)=(%s))?' % '|'.join(tuple(uxpbranch.V095_NEEDS) + uxpbranch.OPT_IN), ln):
                raise Refused('%s:%d: bad phrase (want `= "<two or more characters, no quotes>"`)' % (where, n))
            cur = None
            continue
        if ln[0] in '@$' and (len(ln) == 1 or ln[1] == ' '):
            parts = [p.strip() for p in ln[1:].split('|')]
            boards, uxp, uxp2, beep, fps1, fd06, relabel, abswap, timing, mfm, atapi = (None,) * 11
            has = {}
            while parts and re.fullmatch(r'(has|not)=(%s)' % '|'.join(tuple(uxpbranch.V095_NEEDS) + uxpbranch.OPT_IN), parts[-1]):      # v0.95: `| has=BBOOT_ON` / `| not=BBOOT_ON`, last on the line
                k, _, v = parts.pop().partition('=')
                has[v] = k == 'has'
            while parts and (parts[-1].startswith('board=') or parts[-1].startswith('uxp=') or parts[-1].startswith('uxp2=') or parts[-1].startswith('beep=') or parts[-1].startswith('fps1=')
                             or parts[-1].startswith('fd06=') or parts[-1].startswith('relabel=') or parts[-1].startswith('abswap=') or parts[-1].startswith('timing=') or parts[-1].startswith('mfm=') or parts[-1].startswith('atapi=')):
                q = parts.pop()
                if q.startswith('board='):
                    boards = set(q[6:].split(','))
                elif q in ('uxp=on', 'uxp=off'):
                    uxp = q[4:]
                elif q in ('uxp2=on', 'uxp2=off'):
                    uxp2 = q[5:]
                elif q in ('beep=on', 'beep=off'):
                    beep = q[5:]
                elif q in ('fps1=on', 'fps1=off'):
                    fps1 = q[5:]
                elif q in ('timing=on', 'timing=off'):
                    timing = q[7:]
                elif q in ('fd06=on', 'fd06=off'):
                    fd06 = q[5:]
                elif q in ('relabel=on', 'relabel=off'):
                    relabel = q[8:]
                elif q in ('abswap=on', 'abswap=off'):
                    abswap = q[7:]
                elif q in ('mfm=on', 'mfm=off'):
                    mfm = q[4:]
                elif q in ('atapi=on', 'atapi=off'):
                    atapi = q[6:]
                else:
                    raise Refused('%s:%d: bad qualifier `%s` (want uxp=on, uxp=off, uxp2=on, uxp2=off, beep=on, beep=off, fps1=on or fps1=off)' % (where, n, q))
            if ln[0] == '@':
                if len(parts) != 2 or not re.fullmatch(r'(\d+|C)\.(\d+|\*)', parts[0]):
                    raise Refused('%s:%d: bad item header (want `@ <page>.<row> | <label>`)' % (where, n))
                cur = dict(atapi=atapi, mfm=mfm, kind='@', key=parts[0], label=parts[1], boards=boards, uxp=uxp, uxp2=uxp2, beep=beep, fps1=fps1, fd06=fd06, relabel=relabel, abswap=abswap, timing=timing, has=has, lines=[], lineno=n)
            else:
                if len(parts) != 1 or not re.fullmatch(r'[a-z][a-z0-9_]*', parts[0]):
                    raise Refused('%s:%d: bad string header (want `$ <id>`, lower case letters, digits, _)' % (where, n))
                cur = dict(atapi=atapi, mfm=mfm, kind='$', key=parts[0], label=None, boards=boards, uxp=uxp, uxp2=uxp2, beep=beep, fps1=fps1, fd06=fd06, relabel=relabel, abswap=abswap, timing=timing, has=has, lines=[], lineno=n)
            recs.append(cur)
        else:
            if cur is None:
                raise Refused('%s:%d: text before the first record' % (where, n))
            cur['lines'].append((n, ln))
    return recs


def phrases(text, every=False):
    """the `= "<phrase>"` lines of help.txt, in order: phrase n is the byte 80h + n in a packed text. A `| has=NAME` / `| not=NAME` phrase of a build that does
    not have it keeps its number and is empty (every=True: all of them, for reading any build's image)"""
    have = v095()
    found = re.findall(r'^= "(.*?)"(?: \| (has|not)=(\w+))?\r?$', text, re.M)
    p = [t if every or not k or (n in have) == (k == 'has') else '' for t, k, n in found]
    some = [t for t in p if t]
    if len(p) > 128 or len(set(some)) != len(some):
        raise Refused('%d phrases, %d different: at most 128, each once' % (len(some), len(set(some))))
    return p


ARROWS = {'\\u': '\x18', '\\d': '\x19', '\\l': '\x1b', '\\r': '\x1a'}      # in a USTR text: an arrow of the PC character set


def arrows(t):
    return re.sub(r'\\[udlr]', lambda m: ARROWS[m[0]], t)


def ustrings(setup, root=ROOT):
    """0.94: the `USTR name, 'text'` lines of setup.asm (as this build assembles it) and of the POST screen: texts drawn by vstr, so they can be packed too"""
    p = pathlib.Path(root) / 'src/core/postscr.asm'
    src = setup['text'] + '\n' + (uxpbranch.assembled_text(p.read_text(encoding='utf-8'), False, v095=v095()) if p.exists() else '')      # 0.95: the POST screen's words as this build has them
    return dict(re.findall(r"^\s+USTR\s+(\w+)\s*,\s*'([^']*)'", src, re.M))


def pack(t, ph, self_=None):
    """t in the fewest bytes: characters, and phrase n as 80h + n (self_: the text of the phrase being packed itself, which may not stand for itself)"""
    use = _starts(tuple(ph))
    best = [None] * len(t) + [(0, None, 0)]             # from the end: (bytes, phrase, length) of the shortest way to write t[i:]
    for i in range(len(t) - 1, -1, -1):
        b = (best[i + 1][0] + 1, None, 1)
        for p, n in use.get(t[i:i + 2], ()):
            if p != self_ and t.startswith(p, i) and best[i + len(p)][0] + 1 < b[0]:
                b = (best[i + len(p)][0] + 1, n, len(p))
        best[i] = b
    out, i = '', 0
    while i < len(t):
        _, n, k = best[i]
        out += t[i] if n is None else chr(0x80 + n)
        i += k
    return out


@functools.lru_cache(maxsize=8)
def _starts(ph):
    d = {}
    for n, p in enumerate(ph):
        if not p:                                       # a phrase this build does not have: its number is taken, nothing is packed with it
            continue
        if len(p) < 2:
            raise Refused('phrase %r: at least two characters' % p)
        d.setdefault(p[:2], []).append((p, n))
    return d


def phrase_table(ph):
    """what the ROM holds of the phrases: each one packed too (a phrase may hold shorter ones), behind its length"""
    return [pack(p, ph, p) for p in ph]


def expand(data, text=None):
    """bytes of an image or of a packed text -> the same with every phrase written out, for tests that look for a help text in a ROM. A code byte that happens to be 80h + n
    is replaced too, so the result is for searching only, not for offsets."""
    ph = phrases((ROOT / 'src/setup/help.txt').read_text(encoding='utf-8') if text is None else text, every=True)
    return re.sub(rb'[\x80-\xff]', lambda m: ph[m[0][0] - 0x80].encode() if m[0][0] - 0x80 < len(ph) else m[0], data)


def substitute(line, fl, where):
    def rep(m):
        if m.group(1) not in fl:
            if active('token'):
                raise Refused('%s: unknown token {%s} (known: %s)' % (where, m.group(1), ', '.join(sorted(fl))))
            return m.group(0)
        return fl[m.group(1)]
    return re.sub(r'\{(\w+)\}', rep, line)


def applies(rec, board):
    return rec['boards'] is None or board in rec['boards']


def resolve(help_text, setup, board, root=ROOT, where='help.txt'):
    """all the checks; -> dict(chosen={'p.r': record}, schosen={id: record}, keys, refs, items, fl) for ONE board (record['text'] = the lines after {TOKEN} replacement).  Raises Refused."""
    recs = parse_help(help_text, where)
    state = 'off' if uxp_off() else 'on'
    state2 = 'off' if uxp2_off() else 'on'
    state3 = 'off' if beep_off() else 'on'
    state4 = 'off' if fps1_off() else 'on'
    state5 = 'off' if fd06_off() else 'on'
    state6 = 'off' if relabel_off() else 'on'
    state7 = 'off' if abswap_off() else 'on'
    state8 = 'off' if mfmset_off(board) else 'on'
    recs = [r for r in recs if r.get('uxp') in (None, state) and r.get('uxp2') in (None, state2) and r.get('beep') in (None, state3) and r.get('fps1') in (None, state4)
            and r.get('timing') in (None, 'on' if timing_on(board, root) else 'off') and r.get('fd06') in (None, state5) and r.get('relabel') in (None, state6) and r.get('abswap') in (None, state7) and r.get('mfm') in (None, state8) and r.get('atapi') in (None, 'on' if atapi_on(board, root) else 'off') and all((n in v095()) == w for n, w in r.get('has', {}).items())]          # M15 UXP, UXP2, M17 B2-16, FPS-1: a record for the other switch state belongs to the other build
    items = item_list(setup)
    fl = facts(setup, root)
    keys = {'%d.%d' % (p, r): (lab, fld) for p, r, lab, fld in items}
    chp = [p for p, (lab, _) in enumerate(setup['pages']) if lab == 'u_pc']
    for rec in recs:                                # 0.95: the page number counts the pages every board has; C is the Chipset page, which stands before Exit where there is one
        if rec['kind'] == '@':
            pg, row = rec['key'].split('.')
            rec['key'] = ('%d.%s' % (chp[0], row) if chp else None) if pg == 'C' else '%d.%s' % (int(pg) + bool(chp and int(pg) >= chp[0]), row)
    recs = [r for r in recs if r['key'] is not None]
    refs = sorted(set(re.findall(r'\bhs_([a-z][a-z0-9_]*)\b', setup['text'])))
    for rec in recs:                                # `<page>.*`: the row is the item of that page with this label
        if rec['kind'] == '@' and rec['key'].endswith('.*'):
            hit = [k for k, (lab, _) in keys.items() if k.startswith(rec['key'][:-1]) and lab.strip() == rec['label']]
            if len(hit) == 1:
                rec['key'] = hit[0]
            elif not applies(rec, board):
                rec['key'] = None                   # another board's row
    recs = [r for r in recs if r['key'] is not None]
    # per-record checks (every record, for every board: a record for another board must be sound too)
    for rec in recs:
        w = '%s:%d' % (where, rec['lineno'])
        need = 2 if rec['kind'] == '@' else 1
        have = len(rec['lines'])
        if have < need and active('empty'):
            raise Refused('%s: %s %s has an empty or missing text line (needs %d, has %d)' % (w, rec['kind'], rec['key'], need, have))
        if have > need and active('lines'):
            raise Refused('%s: %s %s has %d text lines, exactly %d are allowed' % (w, rec['kind'], rec['key'], have, need))
        rec['lines'] = (rec['lines'] + [(rec['lineno'], '')] * need)[:need]      # only reachable with a check switched off by MKHELP_BUG
        for n, ln in rec['lines']:
            if active('trailing') and ln != ln.rstrip():
                raise Refused('%s:%d: trailing spaces' % (where, n))
        if rec['kind'] == '@':
            if rec['key'] not in keys and active('unknown'):
                raise Refused('%s: unknown item %s (Setup has %d items: pages x rows come from setup.asm)' % (w, rec['key'], len(keys)))
            if rec['key'] in keys and active('label') and rec['label'].strip() != keys[rec['key']][0].strip():
                raise Refused('%s: item %s is `%s` in setup.asm, the record says `%s`' % (w, rec['key'], keys[rec['key']][0].strip(), rec['label']))
        else:
            if rec['key'] not in refs and active('unknown'):
                raise Refused('%s: string id `%s` is not used by setup.asm (hs_%s)' % (w, rec['key'], rec['key']))
        rec['text'] = [substitute(ln, fl, '%s:%d' % (where, n)) for n, ln in rec['lines']]
        for (n, _), t in zip(rec['lines'], rec['text']):
            if len(t) > HELP_LINE_MAX and active('maxlen'):
                raise Refused('%s:%d: line is %d characters, the limit is %d: %r' % (where, n, len(t), HELP_LINE_MAX, t))
    # per board: exactly one record for every item and every referenced string
    chosen, schosen = {}, {}
    for rec in recs:
        if not applies(rec, board):
            continue
        d = chosen if rec['kind'] == '@' else schosen
        if rec['key'] in d and active('dup'):
            raise Refused('%s:%d: duplicate record %s %s (first at line %d)' % (where, rec['lineno'], rec['kind'], rec['key'], d[rec['key']]['lineno']))
        d.setdefault(rec['key'], rec)
    if active('missing'):
        for k, (lab, _) in keys.items():
            if k not in chosen:
                raise Refused('Setup item %s `%s` has no help record for board %s' % (k, lab.strip(), board))
        for s in refs:
            if s not in schosen:
                raise Refused('setup.asm uses hs_%s but help.txt defines no `$ %s` for board %s' % (s, s, board))
    return dict(chosen=chosen, schosen=schosen, keys=keys, refs=refs, items=items, fl=fl)


def build(help_text, setup, board, root=ROOT, where='help.txt'):
    """-> (inc source text, stats).  Raises Refused."""
    r = resolve(help_text, setup, board, root, where)
    chosen, schosen, keys, refs, items = r['chosen'], r['schosen'], r['keys'], r['refs'], r['items']
    # emit
    out = ['; GENERATED by tools/mkhelp.py from src/setup/help.txt and the field tables of src/setup/setup.asm, board %s, on every build: do not edit, do not commit (build/ is not tracked).' % board]
    out.append('HELP_LINE_MAX equ %d' % HELP_LINE_MAX)
    out.append('HELP_ITEMS equ %d' % len(keys))
    bases, n = [], 0
    for _, rows in setup['pages']:
        bases.append(n)
        n += len(rows)
    out.append('help_base: db ' + ', '.join(str(b) for b in bases) + '   ; index of the first item of each page')
    order = ['%d.%d' % (p, r) for p, r, _, _ in items]
    out.append('help_idx: dw ' + ', '.join('hl_%s' % k.replace('.', '_') for k in order if k in chosen))

    ph = phrases(help_text)

    def db(t, end=True, self_=None):
        parts, cur = [], ''
        t = pack(t, ph, self_)
        for ch in t:
            if ch == "'" or not ' ' <= ch <= '~':
                if cur:
                    parts.append("'%s'" % cur)
                    cur = ''
                parts.append(str(ord(ch)))
            else:
                cur += ch
        if cur:
            parts.append("'%s'" % cur)
        if not end:
            return ', '.join(parts)
        parts.append('0')
        return 'db ' + ', '.join(parts)
    chp = next((str(p) for p, (lab, _) in enumerate(setup['pages']) if lab == 'u_pc'), None)
    line2, both = {}, {}
    gap, room = [], CHIP_ROOM[timing_on(board, root)]
    for k in order:
        if k in chosen:
            r = chosen[k]
            if shadow_on(board, root) and tuple(r['text']) in both:         # 0.95: the same two lines as an item before it: the same bytes
                out.append('hl_%s equ %s' % (k.replace('.', '_'), both[tuple(r['text'])]))
                continue
            both[tuple(r['text'])] = 'hl_%s' % k.replace('.', '_')
            size, lab2 = [len(pack(t, ph, None)) + 1 for t in r['text']], 'hm_%s' % k.replace('.', '_')
            again = shadow_on(board, root) and size[1] > 3 and line2.get(r['text'][1])      # 0.95: the ROMs with the Chipset page keep a repeated second line once
            line2.setdefault(r['text'][1], lab2)
            two = ['hl_%s: %s' % (k.replace('.', '_'), db(r['text'][0])), '       db 1\n       dw %s' % again if again else '%s: %s' % (lab2, db(r['text'][1]))]
            size = size[0] + (3 if again else size[1])
            if k.split('.')[0] == chp and size <= room:     # 0.95: what fits of the Chipset page's texts goes into its block (src/core/entries.asm shadow_b)
                gap += two
                room -= size
            else:
                out += two
    for s in refs:
        if s in schosen:
            out.append('hs_%s: %s' % (s, db(schosen[s]['text'][0])))
    if ph:
        out.append('hp_tab:')
        out += ['        db %d, %s' % (len(q), db(p, False, p)) if q else '        db 0' for p, q in zip(ph, phrase_table(ph))]
        us = ustrings(setup, root)
        out[1:1] = ['%ifdef HELP_DEFS'] + [x for n, t in us.items() for x in ("%%define UT_%s '%s'" % (n, t), '%%define UP_%s %s' % (n, db(arrows(t), False)))] + ['%macro HELP_CHIPSET 0'] + gap + ['%endmacro', '%else']
        out.append('%endif')
    stats = dict(items=len(keys), strings=len(refs), longest=max([len(t) for r in list(chosen.values()) + list(schosen.values()) for t in r['text']] or [0]))
    return '\n'.join(out) + '\n', stats


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--board', default='pb686')
    ap.add_argument('--help-file', default=str(ROOT / 'src/setup/help.txt'))
    ap.add_argument('--setup', default=str(ROOT / 'src/setup/setup.asm'))
    ap.add_argument('--out', default=None)
    ap.add_argument('--root', default=str(ROOT))
    a = ap.parse_args(argv)
    try:
        text = pathlib.Path(a.help_file).read_bytes().decode('utf-8')
        src, st = build(text, read_setup(a.setup, a.board), a.board, pathlib.Path(a.root), pathlib.Path(a.help_file).name)
    except Refused as e:
        print('mkhelp REFUSED: %s' % e)
        return 1
    except UnicodeDecodeError as e:
        print('mkhelp REFUSED: %s is not ASCII/UTF-8 text: %s' % (a.help_file, e))
        return 1
    out = pathlib.Path(a.out) if a.out else ROOT / 'build' / a.board / 'help.inc'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(src, encoding='ascii', errors='replace' if not active('ascii') else 'strict', newline='\n')   # strict: the ASCII check in parse_help is what keeps anything else out
    print('mkhelp OK: %d items, %d strings, longest line %d of %d -> %s' % (st['items'], st['strings'], st['longest'], HELP_LINE_MAX, out))
    return 0


if __name__ == '__main__':
    sys.exit(main())
