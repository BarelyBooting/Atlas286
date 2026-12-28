# SPDX-License-Identifier: MIT
"""M16 K0a architecture guards (D112 exit 2; design <private work folder> section 5).  python tests/test_m16_arch.py
Reads src/ boards/ tests/safehw-ledger.json; the REDs run on scratch copies, never on the tree.  Exit 0 all PASS, 1 any FAIL, 2 could not run.

(a) No board names in core.  Scope: every src file outside src/chipset/ (boards/ is outside src).  Comments are stripped (safehw_scan.strip_comment) and string
    literals blanked, so text such as the NEAT POST strings in post.asm (data, kept in core: an M17 finding) is not a board-name conditional.
    A-DEFINE  `ATLAS_PB686` / `ATLAS_NEAT` anywhere in code.
    A-IDENT   an identifier containing a board or chipset name.  The names are DERIVED: board dir names and their parts, chipset dir names and their
              letter prefix, board.json emulator_machine (today pb686, 86box-neat, 86box, neat, tact82000, tact, ami286, pb286; printed on every run).
    A-FLAG    (a2) every ATLAS_* name tested by %if* anywhere in src is %define'd in at least one boards/*/profile.inc, or %define'd in src (a derived macro),
              or is one that tools/build.py writes into build/version.inc (the build's own names: version, commit, date, banner form), read from that statement
              of build.py, and only while src includes that file.  The set comes from the profiles; no profile at all is a refusal, and so is an included
              version.inc with no names found for it.
    A-COND    (D120 (7), 2026-10-21) a board conditional the two rules above cannot see, on the raw %if*/%elif* line (comment stripped, string literals KEPT):
              a board or chipset name anywhere on it, string literals included (`%ifidni __BOARD__, "pb686"`); in any form other than %ifdef/%ifndef (and
              their %elif forms), a name containing BOARD or CHIPSET (`%if BOARD_ID = 2`, `%if ATLAS_BOARD_ID = 2` with the define in a profile); in
              %ifidn/%ifidni, a profile value define whose value differs between boards (`%ifidn ATLAS_CHIPSET_BODY, "..."`).  A presence test of a flag
              (%ifdef ATLAS_SPEED_CTL) is the capability form and stays allowed; so is rom.asm's `%ifndef ATLAS_CHIPSET_BODY` refusal.
    Allowlist: the four src/setup/help.txt `board=` records (HELP_ALLOW).  They are data: tools/mkhelp.py picks the record for the board it is given, no
    code path tests a board name.  Mapping them to a capability (cap=ATLAS_SPEED_CTL) is an M17 candidate (design 7.3).  A fifth record FAILs, a missing one is STALE.
(b) No chipset port I/O outside src/chipset/.
    UNION   every port an in/out in src/chipset/** uses (literal, or the `mov dx, imm` within 8 lines before it), derived per chipset dir (today 22h/23h, neat only).
    OWN(b)  the ports of the one chipset dir board b's include tree uses (derived from safehw_scan.Scan.files).
    B-A     an in/out to a UNION port whose text is not in src/chipset/ (Ins.deffile: a macro's body counts where it is DEFINED, not where it is invoked).
    B-B     a board's build touches a port in UNION - OWN(b).  Load-bearing: on the PB686 22h/23h are partial decodes of the PIC (audit 5.4).
    B-C     refusals: UNION empty while a chipset dir has code; a board with zero or two chipset dirs; a UNION port that is an AT-standard port; a chipset port
            the text scan cannot resolve.
    B-D     an in/out whose DX the walk cannot resolve, outside src/chipset/, in a routine that is neither in the SAFEHW ledger's unresolved_dx_emitters
            (OUT) nor in IN_UNRESOLVED_PINNED (IN; measured 2026-10-19, the ledger list covers OUT only).  A new routine FAILs; it is never added automatically.
    B-TEXT  a second, differently shaped check: a per-file text scan of every non-chipset src file for in/out with a UNION literal port, or a `mov dx, <UNION>`
            within 8 lines before an `in`/`out` on dx.
REDs (each on a scratch copy): A1-A3 of the design plus A4 (a fifth help.txt board= record), A5 (an allowlisted record removed: stale) and the control;
A6-A9 (D120 (7): the four board conditionals the C test review planted on 0d85915 and A-IDENT/A-FLAG passed); B1-B4 of the design plus B5 (rule D) and
B6 (an AT-standard chipset port); B7 (D120 (7)): the B-C refusal for an empty UNION while a chipset dir has code, driven through real source text (every
in/out line removed from the scratch copy's src/chipset/, not a stub); and the SH-4 PROFILE RED (a 22h write in src/chipset/tact82000/ passes (b) by
design; the SAFEHW ledger compare catches it)."""
import sys, re, ast, json, shutil, pathlib, tempfile, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
import safehw_scan as S

# M16 K0a ruling (design 2026-10-19, brief): the help.txt board= records stay as data in M16.  (record header, board) pairs.
HELP_ALLOW = {('@ 1.3', 'pb686'), ('@ 1.3', '86box-neat'), ('$ ld3', 'pb686'), ('$ ld3', '86box-neat'),
              ('@ 1.3', 'ibm5170'), ('$ ld3', 'ibm5170'),
              ('@ 1.3', '86box-scat'), ('$ ld3', '86box-scat'),
              ('@ 1.3', '86box-scamp'), ('$ ld3', '86box-scamp'),
              ('@ 1.3', 'topcat-untested'), ('$ ld3', 'topcat-untested'),
              ('@ 1.3', 'ht12-untested'), ('$ ld3', 'ht12-untested'),
              ('@ 1.3', 'fe3600-untested'), ('$ ld3', 'fe3600-untested'),
              ('@ 1.3', 'cs8220-untested'), ('$ ld3', 'cs8220-untested'),
              ('@ 1.3', 'gc10x-untested'), ('$ ld3', 'gc10x-untested'),
              ('@ 1.3', 'gc103-untested'), ('$ ld3', 'gc103-untested'),
              ('@ 1.3', 'um82c230-untested'), ('$ ld3', 'um82c230-untested'),
              ('@ 1.3', 'vlsi-100-untested'), ('$ ld3', 'vlsi-100-untested'),
              ('@ 1.3', 'vlsi-200-untested'), ('$ ld3', 'vlsi-200-untested'),
              ('@ 1.3', 'ht22-untested'), ('$ ld3', 'ht22-untested'),
              ('@ 1.3', 'suntac-e8-untested'), ('$ ld3', 'suntac-e8-untested'),
              ('@ 1.3', 'suntac-98-untested'), ('$ ld3', 'suntac-98-untested'),
              ('@ 1.3', 'poach-untested'), ('$ ld3', 'poach-untested'),
              ('@ 1.3', 'fe3400-untested'), ('$ ld3', 'fe3400-untested')}      # M19 (2026-11-04): the ibm5170's own copies of the two 86box-neat no-speed records (same text)
# Routines whose `in ..., dx` has a DX the walk cannot resolve (measured 2026-10-19 on 55de91f, both boards; the SAFEHW ledger list covers OUT only).
# c_ib / c_iw are the ROM monitor's port-read commands: they read ANY port the user names, chipset ports included (finding for M17, not a K0a change).
IN_UNRESOLVED_PINNED = {
    'atapi_cmd': 'ATAPI status at the unit base (argument)', 'prn_st': 'LPT status at the BDA base', 'ser_pump': 'UART at the BDA base',
    'tk_poll': 'monitor console UART', 'mon_window': 'monitor console UART', 'mgetc': 'monitor console UART', 'mgetc_t': 'monitor console UART',
    'c_ib': 'ROM monitor port-read command (any port)', 'c_iw': 'ROM monitor port-read command (any port)'}
# AT-standard system ports (IBM PC AT Technical Reference, system I/O address map): a chipset port must not be one of these.
AT_STANDARD = (set(range(0x00, 0x10)) | {0x20, 0x21} | set(range(0x40, 0x44)) | {0x60, 0x61, 0x64, 0x70, 0x71} | set(range(0x80, 0x90)) | {0xA0, 0xA1}
               | set(range(0xC0, 0xE0)) | {0xF0, 0xF1} | set(range(0x1F0, 0x1F8)) | set(range(0x170, 0x178)) | set(range(0x3F0, 0x3F8)) | {0x376, 0x377}
               | set(range(0x278, 0x280)) | set(range(0x378, 0x380)) | set(range(0x3BC, 0x3C0)) | set(range(0x2F8, 0x300)) | set(range(0x3F8, 0x400))
               | set(range(0x3B0, 0x3BC)) | set(range(0x3C0, 0x3E0)))
IO = ('in', 'out', 'insb', 'insw', 'outsb', 'outsw')
tally = collections.Counter()


def check(name, ok, msg='', cnr=False):
    st = 'COULD-NOT-RUN' if cnr else ('PASS' if ok else 'FAIL')
    tally[st] += 1
    print(st, name, '|', str(msg)[:600])
    return st == 'PASS'


def code_of(line):
    """the line with its comment stripped and its string literals blanked"""
    return re.sub(r"'[^']*'|\"[^\"]*\"|`[^`]*`", "''", S.strip_comment(line))


def lit(op):
    op = re.sub(r'^(byte|word)\s+', '', op.strip(), flags=re.I)
    m = re.fullmatch(r'0[xX]([0-9A-Fa-f]+)|([0-9][0-9A-Fa-f]*)[hH]|([0-9]+)', op)
    if not m:
        return None
    return int(m.group(1), 16) if m.group(1) else (int(m.group(2), 16) if m.group(2) else int(m.group(3)))


def boards(root):
    return sorted(p.name for p in (root / 'boards').iterdir() if (p / 'board.json').is_file())


def chipset_dirs(root):
    return sorted(p.name for p in (root / 'src' / 'chipset').iterdir() if p.is_dir()) if (root / 'src' / 'chipset').is_dir() else []


def in_chipset(rel):
    return rel.replace('\\', '/').startswith('src/chipset/')


def board_tokens(root):
    t = set()
    for b in boards(root):
        t.add(b.lower())
        t |= {p.lower() for p in re.split(r'[-_]', b) if len(p) >= 4 and re.search(r'[A-Za-z]', p)}
        em = json.loads((root / 'boards' / b / 'board.json').read_text()).get('emulator_machine')
        if em:
            t.add(em.lower())
    for c in chipset_dirs(root):
        t.add(c.lower())
        m = re.match(r'[a-z]+', c.lower())
        if m and len(m.group(0)) >= 4:
            t.add(m.group(0))
    return sorted(t)


def src_files(root, chipset=False):
    out = []
    for f in sorted((root / 'src').rglob('*')):
        if f.is_file():
            rel = f.relative_to(root).as_posix()
            if in_chipset(rel) == chipset:
                out.append((rel, f))
    return out


# ------------------------------------------------------------------------------------------------ (a)
def build_defs(root):
    """the names tools/build.py writes into build/version.inc: every %define in the one statement that writes that file"""
    t = ast.parse((root / 'tools' / 'build.py').read_text(encoding='utf-8'))
    names = set()
    for s in ast.walk(t):
        if isinstance(s, ast.Expr) and isinstance(s.value, ast.Call) and getattr(s.value.func, 'attr', '') == 'write_text':
            strs = [c.value for c in ast.walk(s) if isinstance(c, ast.Constant) and isinstance(c.value, str)]
            if 'version.inc' in strs:
                names |= {x for v in strs for x in re.findall(r'%define\s+(\w+)', v)}
    return names


def guard_a(root):
    F = []
    toks = board_tokens(root)
    if not toks:
        return [('A-REFUSE', 'no board or chipset names derived: an empty population is a refusal')], {}
    help_seen = set()
    for rel, f in src_files(root):
        text = f.read_text(errors='replace').splitlines()
        if f.suffix.lower() in ('.asm', '.inc'):
            for n, l in enumerate(text, 1):
                c = code_of(l)
                if re.search(r'\bATLAS_(PB686|NEAT)\b', c):
                    F.append(('A-DEFINE', '%s:%d: %s' % (rel, n, c.strip())))
                for idt in re.findall(r'[A-Za-z_.$?@][\w.$#@~?]*', c):
                    hit = [t for t in toks if t in idt.lower()]
                    if hit:
                        F.append(('A-IDENT', '%s:%d: identifier %s contains board/chipset name %s' % (rel, n, idt, hit)))
        else:
            for n, l in enumerate(text, 1):
                if l.lstrip().startswith('#'):
                    continue                                  # help.txt comment lines
                hit = [t for t in toks if re.search(r'(?<![\w-])%s(?![\w-])' % re.escape(t), l.lower())]
                if not hit:
                    continue
                m = re.match(r'^([@$]\s*\S+)\s*\|.*\bboard=([\w-]+)\s*$', l.strip())
                key = (re.sub(r'\s+', ' ', m.group(1)), m.group(2)) if m else None
                if key in HELP_ALLOW and rel == 'src/setup/help.txt':
                    help_seen.add(key)
                else:
                    F.append(('A-TEXT', '%s:%d: board/chipset name %s in a data line that is not an allowlisted record: %s' % (rel, n, hit, l.strip()[:80])))
    for k in sorted(HELP_ALLOW - help_seen):
        F.append(('A-STALE', 'allowlisted help.txt record %s board=%s is no longer there: remove it from HELP_ALLOW' % k))
    # (a2) flags
    prof_defs = set()
    profs = sorted((root / 'boards').glob('*/profile.inc'))
    for p in profs:
        for l in p.read_text(errors='replace').splitlines():
            m = re.match(r'^\s*%define\s+(\w+)', S.strip_comment(l))
            if m:
                prof_defs.add(m.group(1))
    if not prof_defs:
        F.append(('A-REFUSE', 'no %define in any boards/*/profile.inc: the flag set is empty, a refusal'))
    src_defs, tested, vinc = set(), collections.defaultdict(list), False
    for rel, f in src_files(root) + src_files(root, chipset=True):
        if f.suffix.lower() not in ('.asm', '.inc'):
            continue
        for n, l in enumerate(f.read_text(errors='replace').splitlines(), 1):
            c = S.strip_comment(l)
            vinc = vinc or bool(re.match(r'^\s*%include\s+"build/version\.inc"', c))
            m = re.match(r'^\s*%(?:x?define|assign)\s+(\w+)', c)
            if m:
                src_defs.add(m.group(1))
            m = re.match(r'^\s*%(?:el)?ifn?(?:def)?\b(.*)$', c)
            if m:
                for nm in re.findall(r'\bATLAS_\w+', m.group(1)):
                    tested[nm].append('%s:%d' % (rel, n))
    bdefs = build_defs(root) if vinc else set()
    if vinc and not bdefs:
        F.append(('A-REFUSE', 'src includes build/version.inc, but no %define was found in the statement of tools/build.py that writes it'))
    for nm in sorted(tested):
        if nm not in prof_defs and nm not in src_defs and nm not in bdefs:
            F.append(('A-FLAG', '%s is tested (%s) but no board profile defines it, it is not a derived macro and tools/build.py does not write it into version.inc' % (nm, ', '.join(tested[nm][:3]))))
    # (a3) A-COND: board conditionals in string or numeric form (D120 (7))
    vals = collections.defaultdict(dict)
    for p in profs:
        for l in p.read_text(errors='replace').splitlines():
            m = re.match(r'^\s*%define\s+(\w+)\s+(\S.*)$', S.strip_comment(l).rstrip())
            if m:
                vals[m.group(1)][p.parent.name] = m.group(2).strip()
    nb = len(profs)
    differs = {n for n, v in vals.items() if len(set(v.values())) > 1 or len(v) < nb}
    for rel, f in src_files(root):
        if f.suffix.lower() not in ('.asm', '.inc'):
            continue
        for n, l in enumerate(f.read_text(errors='replace').splitlines(), 1):
            c = S.strip_comment(l)
            m = re.match(r'^\s*%(?:el)?if(\w*)\b(.*)$', c)
            if not m:
                continue
            form, rest = m.group(1).lower(), m.group(2)
            why = [t for t in toks if re.search(r'(?<![a-z0-9])%s(?![a-z0-9])' % re.escape(t), rest.lower())]
            names = re.findall(r'[A-Za-z_][\w]*', re.sub(r"'[^']*'|\"[^\"]*\"", ' ', rest))
            if form not in ('def', 'ndef'):
                why += [x for x in names if re.search('BOARD|CHIPSET', x, re.I)]
            if form.lstrip('n').startswith('idn'):
                why += [x for x in names if x in differs]
            if why:
                F.append(('A-COND', '%s:%d: board conditional (%s): %s' % (rel, n, ', '.join(sorted(set(why))), c.strip())))
    return F, dict(tokens=toks, profiles=[p.relative_to(root).as_posix() for p in profs], flags_tested=len(tested), profile_defines=len(prof_defs))


# ------------------------------------------------------------------------------------------------ (b)
def chipset_ports(root):
    """{chipset dir: set of ports}, problems.  Text scan of each chipset dir's .asm/.inc."""
    ports, P, code = {}, [], {}
    for c in chipset_dirs(root):
        ps, has_code = set(), False
        for f in sorted((root / 'src' / 'chipset' / c).rglob('*')):
            if f.suffix.lower() not in ('.asm', '.inc'):
                continue
            rel = f.relative_to(root).as_posix()
            lines = [code_of(l) for l in f.read_text(errors='replace').splitlines()]
            for n, c_ in enumerate(lines):
                body = re.sub(r'^\s*\.?[A-Za-z_][\w$#@~?.]*\s*:(?!:)', '', c_).strip()
                if not body or body.startswith('%'):
                    continue
                parts = body.split(None, 1)
                mn = parts[0].lower()
                if mn != 'ret':
                    has_code = True
                if mn not in IO:
                    continue
                ops = [o.strip() for o in parts[1].split(',')] if len(parts) > 1 else []
                pop = 'dx' if mn in ('insb', 'insw', 'outsb', 'outsw') else (ops[1] if mn == 'in' and len(ops) > 1 else (ops[0] if ops else ''))
                if pop.lower() == 'dx':
                    v = None
                    for k in range(n - 1, max(-1, n - 9), -1):
                        m = re.match(r'^\s*(?:\.?\w+:)?\s*mov\s+dx\s*,\s*(.+)$', lines[k], re.I)
                        if m:
                            v = lit(m.group(1))
                            break
                else:
                    v = lit(pop)
                if v is None:
                    P.append(('B-C', 'chipset port not resolvable by the text scan at %s:%d: %s' % (rel, n + 1, body)))
                else:
                    ps.add(v)
        ports[c], code[c] = ps, has_code
    return ports, code, P


def scan_port(sc, i, x):
    if x.mn in ('in', 'out'):
        pop = x.ops[1] if x.mn == 'in' and len(x.ops) > 1 else (x.ops[0] if x.ops else '')
    else:
        pop = 'dx'
    if pop.lower() == 'dx':
        k, p, _ = sc.back_reg(i, 'dx')
        return p
    return sc.imm(pop)


def guard_b(root, ledger_path=None):
    F, info = [], {}
    ports, has_code, P = chipset_ports(root)
    F += P
    union = set().union(*ports.values()) if ports else set()
    info['union'] = sorted('%Xh' % p for p in union)
    info['per_chipset'] = {c: sorted('%Xh' % p for p in v) for c, v in ports.items()}
    if not union and any(has_code.values()):
        F.append(('B-C', 'UNION is empty while chipset dir(s) %s have code: the rule would be vacuous' % sorted(c for c, v in has_code.items() if v)))
    if not ports:
        F.append(('B-C', 'no chipset dir under src/chipset: refusal'))
    if union & AT_STANDARD:
        F.append(('B-C', 'chipset port(s) %s are AT-standard ports: refusal' % sorted('%Xh' % p for p in union & AT_STANDARD)))
    L = json.loads((ledger_path or root / 'tests' / 'safehw-ledger.json').read_text())
    un_out = set(L['unresolved_dx_emitters']['routines'])
    bs = boards(root)
    if not bs:
        F.append(('B-C', 'no board: refusal'))
    info['own'], info['checked'] = {}, {}
    for b in bs:
        sc = S.Scan(root, 'boards/%s/board.asm' % b)
        errs = [e for e in sc.errors if not e.startswith('include not found: build/')]
        if errs:
            F.append(('B-C', '[%s] scanner errors: %s' % (b, errs[:3])))
        chips = sorted({f.split('/')[2] for f in sc.files if in_chipset(f) and f.count('/') >= 3})
        if len(chips) != 1:
            F.append(('B-C', '[%s] the include tree uses %d chipset dirs %s, exactly one is required' % (b, len(chips), chips)))
        own = ports.get(chips[0], set()) if len(chips) == 1 else set()
        info['own'][b] = sorted('%Xh' % p for p in own)
        n = 0
        for i, x in enumerate(sc.ins):
            if x.kind != 'ins' or x.mn not in IO:
                continue
            n += 1
            p = scan_port(sc, i, x)
            where = '%s:%d%s' % (x.deffile, x.no, (' via ' + x.via) if x.via else '')
            if p is None:
                if not in_chipset(x.deffile):
                    allowed = un_out if x.mn.startswith('out') else (un_out | set(IN_UNRESOLVED_PINNED))
                    if x.routine not in allowed:
                        F.append(('B-D', '[%s] %s with a DX the walk cannot resolve in %s (%s), a routine not pinned' % (b, x.mn, x.routine, where)))
                continue
            if p in union and not in_chipset(x.deffile):
                F.append(('B-A', '[%s] %s port %Xh (a chipset port) outside src/chipset/: %s in %s' % (b, x.mn, p, where, x.routine)))
            if p in union - own:
                F.append(('B-B', '[%s] %s port %Xh belongs to another chipset (this board owns %s): %s in %s' % (b, x.mn, p, sorted('%Xh' % q for q in own), where, x.routine)))
        info['checked'][b] = n
        if not n:
            F.append(('B-C', '[%s] no in/out found: an empty population is a refusal' % b))
    # second, differently shaped: text scan of every non-chipset src file
    for rel, f in src_files(root):
        if f.suffix.lower() not in ('.asm', '.inc'):
            continue
        lines = [code_of(l) for l in f.read_text(errors='replace').splitlines()]
        for n, c_ in enumerate(lines):
            body = re.sub(r'^\s*\.?[A-Za-z_][\w$#@~?.]*\s*:(?!:)', '', c_).strip()
            parts = body.split(None, 1)
            if not parts or parts[0].lower() not in ('in', 'out'):
                continue
            ops = [o.strip() for o in parts[1].split(',')] if len(parts) > 1 else []
            pop = ops[1] if parts[0].lower() == 'in' and len(ops) > 1 else (ops[0] if ops else '')
            if pop.lower() != 'dx':
                if lit(pop) in union:
                    F.append(('B-TEXT', '%s:%d: %s' % (rel, n + 1, body)))
                continue
            for k in range(n - 1, max(-1, n - 9), -1):
                m = re.match(r'^\s*(?:\.?\w+:)?\s*mov\s+dx\s*,\s*(.+)$', lines[k], re.I)
                if m:
                    if lit(m.group(1)) in union:
                        F.append(('B-TEXT', '%s:%d: %s after mov dx, %s (line %d)' % (rel, n + 1, body, m.group(1), k + 1)))
                    break
    return F, info


# ------------------------------------------------------------------------------------------------ scratch copies and REDs
def scratch(mutations=()):
    d = pathlib.Path(tempfile.mkdtemp(prefix='m16arch-'))
    for sub in ('src', 'boards', 'tools'):
        shutil.copytree(ROOT / sub, d / sub, ignore=shutil.ignore_patterns('__pycache__'))
    (d / 'tests').mkdir()
    shutil.copy2(ROOT / 'tests' / 'safehw-ledger.json', d / 'tests' / 'safehw-ledger.json')
    for rel, old, new in mutations:
        if callable(old):              # a transform over every file under rel: old(text) -> new text
            for p in sorted((d / rel).rglob('*')):
                if p.suffix.lower() in ('.asm', '.inc'):
                    p.write_text(old(p.read_text(errors='replace')))
            continue
        p = d / rel
        t = p.read_text()
        if old is None:
            t += new
        else:
            assert t.count(old) == 1, 'RED anchor not unique/absent in %s: %r' % (rel, old)
            t = t.replace(old, new)
        p.write_text(t)
    return d


def codes(F): return sorted({c for c, _ in F})


def red(name, guard, mutations, expect):
    d = scratch(mutations)
    try:
        F, _ = guard(d)
    finally:
        shutil.rmtree(d, ignore_errors=True)
    got = codes(F)
    hit = [c for c in got if c in expect]
    check('RED %s: caught by %s' % (name, ','.join(hit) or 'NOTHING (the guard is blind to this)'), bool(hit), [m for c, m in F if c in hit][:2] or got)


def control(name, guard, mutations, codes_=None):
    """the planted text must NOT be caught by the rules in codes_ (None: by any rule)"""
    d = scratch(mutations)
    try:
        F, _ = guard(d)
    finally:
        shutil.rmtree(d, ignore_errors=True)
    hit = [f for f in F if codes_ is None or f[0] in codes_]
    other = sorted({c for c, _ in F} - {c for c, _ in hit})
    check('CONTROL %s: not caught by %s%s' % (name, ','.join(codes_) if codes_ else 'any rule', (' (caught only by %s, as expected)' % ','.join(other)) if other else ''), not hit, hit[:3] or [m for c, m in F][:1])


def main():
    Fa, ia = guard_a(ROOT)
    check('(a) no board names in core: derived names %s; profiles %s; %d ATLAS_* flags tested, %d profile defines; help.txt records allowlisted %d' % (
        ia.get('tokens'), ia.get('profiles'), ia.get('flags_tested', 0), ia.get('profile_defines', 0), len(HELP_ALLOW)), not Fa, Fa[:5])
    Fb, ib = guard_b(ROOT)
    check('(b) no chipset port I/O outside src/chipset: UNION %s (per chipset %s), OWN %s, in/out checked per board %s' % (
        ib.get('union'), ib.get('per_chipset'), ib.get('own'), ib.get('checked')), not Fb, Fb[:5])
    A1 = '\n%ifdef ATLAS_NEAT\n        nop\n%endif\n'
    red('A1 `%ifdef ATLAS_NEAT` appended to src/core/post.asm', guard_a, [('src/core/post.asm', None, A1)], ('A-DEFINE', 'A-IDENT'))
    red('A2 a label `neat_fix:` in src/core/svc.asm', guard_a, [('src/core/svc.asm', None, '\nneat_fix:\n        ret\n')], ('A-IDENT',))
    red('A3 `%ifdef ATLAS_SPEEDCTL` (a typo of ATLAS_SPEED_CTL) in src/core/post.asm', guard_a, [('src/core/post.asm', None, '\n%ifdef ATLAS_SPEEDCTL\n        nop\n%endif\n')], ('A-FLAG',))
    red('A10 `%ifdef ATLAS_NASM`: a name build.py uses, but does not write into version.inc', guard_a, [('src/core/post.asm', None, '\n%ifdef ATLAS_NASM\n        nop\n%endif\n')], ('A-FLAG',))
    red('A11 build.py no longer writes ATLAS_OLD_BANNER, and post.asm still tests it', guard_a, [('tools/build.py', '"%define ATLAS_OLD_BANNER\\n" + ', '')], ('A-FLAG',))
    red('A12 build.py writes no name at all into version.inc (refusal)', guard_a, [('tools/build.py', '"version.inc").write_text(', '"version.txt").write_text(')], ('A-REFUSE',))
    red('A4 a fifth help.txt board= record', guard_a, [('src/setup/help.txt', None, '\n$ zz9 | board=pb686\nText.\n')], ('A-TEXT',))
    red('A5 an allowlisted help.txt record removed (the allowlist must not go stale)', guard_a, [('src/setup/help.txt', '$ ld3 | board=pb686\n', '$ ld3\n')], ('A-STALE',))
    # A6-A9 (D120 (7)): the four board conditionals of the C test review (0d85915), none caught before A-COND
    def cond(text): return ('src/core/post.asm', None, '\n%s\n        nop\n%%endif\n' % text)
    red('A6 `%ifidni __BOARD__, "pb686"` (a board name inside a string literal)', guard_a, [cond('%ifidni __BOARD__, "pb686"')], ('A-COND',))
    red('A7 `%if BOARD_ID = 2` (a numeric board test)', guard_a, [cond('%if BOARD_ID = 2')], ('A-COND',))
    red('A8 `%if ATLAS_BOARD_ID = 2` with ATLAS_BOARD_ID defined in both profiles (A-FLAG is satisfied)', guard_a,
        [cond('%if ATLAS_BOARD_ID = 2'), (PB_PROFILE, None, '\n%define ATLAS_BOARD_ID 2\n'), ('boards/86box-neat/profile.inc', None, '\n%define ATLAS_BOARD_ID 1\n')], ('A-COND',))
    red('A9 `%ifidn ATLAS_CHIPSET_BODY, "src/chipset/neat/neat.asm"` (a profile path compared as text)', guard_a, [cond('%ifidn ATLAS_CHIPSET_BODY, "src/chipset/neat/neat.asm"')], ('A-COND',))
    control('A6-A9 capability form `%ifdef ATLAS_SPEED_CTL` in src/core/post.asm (presence of a flag is allowed)', guard_a, [cond('%ifdef ATLAS_SPEED_CTL')], ('A-COND',))
    # the board-name rules exempt src/chipset/ (chipset code may name its board).  (a2) is not scoped: ATLAS_NEAT is defined nowhere since K0a step 7,
    # so an %ifdef of it is a dead test wherever it sits, and A-FLAG is expected to report it.
    control('A1 text placed in src/chipset/neat/ops.inc (the board-name scope is not vacuous)', guard_a, [('src/chipset/neat/ops.inc', None, A1)], ('A-DEFINE', 'A-IDENT', 'A-TEXT'))
    red('B1 `out 0x22, al` appended to src/core/m9b.asm', guard_b, [('src/core/m9b.asm', None, '\nred_b1:\n        out 0x22, al\n        ret\n')], ('B-A', 'B-B', 'B-TEXT'))
    red('B2 `mov dx, 0x23` / `in al, dx` in src/core/cmos.asm (DX back-walk)', guard_b, [('src/core/cmos.asm', None, '\nred_b2:\n        mov dx, 0x23\n        in al, dx\n        ret\n')], ('B-A', 'B-B'))
    red('B3 a macro with `out 0x22, al` defined in src/core/svc.asm and invoked from src/core/post.asm (deffile)', guard_b,
        [('src/core/svc.asm', None, '\n%macro RED_B3 0\n        out 0x22, al\n%endmacro\n'), ('src/core/post.asm', None, '\nred_b3:\n        RED_B3\n        ret\n')], ('B-A',))
    red('B4 boards/pb686 also includes the NEAT ops and invokes NEAT (two chipset dirs)', guard_b,
        [(PB_PROFILE, None, '\n%include "src/chipset/neat/ops.inc"\n        NEAT 0x6F, 0x00\n')], ('B-C',))
    red('B5 a new routine reads a port through a DX the walk cannot resolve (rule D)', guard_b, [('src/core/svc.asm', None, '\nred_b5:\n        mov dx, bx\n        in al, dx\n        ret\n')], ('B-D',))
    red('B6 a chipset dir uses an AT-standard port (20h, the PIC) (refusal)', guard_b, [('src/chipset/neat/neat.asm', None, '\nred_b6:\n        out 0x20, al\n        ret\n')], ('B-C',))
    # B7 (D120 (7)): the empty-UNION refusal through real source text: every in/out line removed from the scratch copy's src/chipset/ (the chipset dirs keep code)
    def no_io(t): return ''.join(l for l in t.splitlines(True) if not re.match(r'^\s*(?:\.?[A-Za-z_][\w$#@~?.]*\s*:)?\s*(in|out|insb|insw|outsb|outsw)\b', code_of(l), re.I))
    d = scratch([('src/chipset', no_io, None)])
    try:
        n_io = sum(len(chipset_ports(d)[0][c]) for c in chipset_dirs(d))
        Fb7, ib7 = guard_b(d)
    finally:
        shutil.rmtree(d, ignore_errors=True)
    hit = [m for c, m in Fb7 if c == 'B-C' and 'UNION is empty' in m]
    check('RED B7 every in/out removed from src/chipset/ (real text, %d chipset port(s) left): caught by B-C "UNION is empty"' % n_io, n_io == 0 and bool(hit), hit[:1] or codes(Fb7))
    # SH-4: a 22h write inside the TACT chipset dir passes (b) by design (it is chipset code); the SAFEHW PROFILE ledger compare must catch it
    plant = [('src/chipset/tact82000/tact82000.asm', 'chipset_init:\n        ret', 'chipset_init:\n        mov al, 0x6F\n        out 0x22, al\n        ret')]
    d = scratch(plant)
    try:
        Fb2, _ = guard_b(d)
        import test_m15_safehw_static as SH
        r = SH.full_run(d, with_build=False)
        got = codes(r['findings'])
    finally:
        shutil.rmtree(d, ignore_errors=True)
    check('SH-4 RED a 22h write planted in src/chipset/tact82000/: (b) passes it by design (%s), the SAFEHW ledger compare catches it (%s)' % (
        codes(Fb2) or 'no finding', ','.join(c for c in got if c in ('PROFILE', 'BOARD-LEAK')) or 'NOTHING'), not Fb2 and 'PROFILE' in got, [m for c, m in r['findings'] if c == 'PROFILE'][:1])
    print('PASS %(PASS)d FAIL %(FAIL)d COULD-NOT-RUN %(COULD-NOT-RUN)d' % {k: tally[k] for k in ('PASS', 'FAIL', 'COULD-NOT-RUN')})
    sys.exit(1 if tally['FAIL'] else (2 if tally['COULD-NOT-RUN'] else 0))


PB_PROFILE = 'boards/pb686/profile.inc'

if __name__ == '__main__':
    main()
