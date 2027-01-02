# SPDX-License-Identifier: MIT
"""M12 (D46): everything that is DERIVED FROM IMAGE BYTES about a build, shared by tools/build.py (the post-build consistency guard)
and tools/verify-build.py (the independent verifier).  Nothing here trusts a manifest, a file name or the build environment.

derive(image_bytes, board, root) -> dict:
    stamp       the one banner string in the image and its parts (version, commit, tokens) and the BIOS date at F000:FFF5.  D426: a release reads
                'Atlas 286 BIOS v0.91', a test build 'Atlas 286 BIOS v0.95-test (b322c5d)' with its switches inside the brackets ('... v0.94 test b322c5d' before 0.95); releases before 0.91 'Atlas 286 (universal) ...'
    cmos_rel    the def_rel table found in the image (after def_tab + def_drv, both taken from src/core/cmos.asm)
    rel_sites   how many `mov si, def_rel` instructions (BE lo hi, then `call def_apply`) in the image point at that table (0 = the release defaults are never applied)
    monitor     'On' / 'Off': 3Dh bit 0 after def_tab (+ def_rel when it is applied) -- what Load defaults / POST defaults produce
    help        'On' / 'Off': which of the two possible help texts (tools/mkhelp.py, development / release) the image contains COMPLETELY;
                'n/a' when the help states no ROM monitor default (0.96: every image built without -DATLAS_MONITOR).  'monitor' stays the CMOS default byte either way
Raises Refused for anything it cannot derive unambiguously (no banner, two banners, a table not found, help text matching neither or both)."""
import hashlib, os, pathlib, re, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import mkhelp

BANNER = re.compile(rb'Atlas 286 BIOS v(\d+\.\d+)(?:(?: test |-test (?P<paren>\())([0-9a-z]{4,}\+?)((?: [A-Za-z0-9_]+)*)(?(paren)\)))?(?=\r\n\0)')      # D426; 0.95: "v0.95-test (commit)"
BANNER_OLD = re.compile(rb'Atlas 286 \(universal\) (\S+ *) \((\d{4}-\d\d-\d\d) ([0-9a-z]{4,}\+?)((?: [A-Za-z0-9_]+)*)\)')      # D228 item 5: the version is the whole VERSION field, padding included ("M18  ")
BANNER_ANY = re.compile(rb'Atlas 286 (?:BIOS v\d[^\r\0]*|\(universal\) [^)\0]*\))')      # the bytes of either form, for tools that only have to find or mask the banner
RELEASE_MARK = 'RELEASE'          # what stamp_of reports for a release build made by `build.py --release` (before 0.91 it was a word in the banner)
FIXTURE_REL_MARK = 'release'       # the legacy token of a fixture build made with ATLAS_NASM_DEFS=-DRELEASE_BUILD (tests); NOT a release
SUM_MOD = 256
STAMP_PREFIXES = ('NO_', 'BUG_', 'M15_', 'E1DIAG')   # D232: -DE1DIAG, the E1 diagnostic test build, is named in the banner too.  M15 STAMP (review M-5, m-10): a define with one of these prefixes is NAMED in the banner (M9g/A3: NO_ and BUG_; M15: every M15_ define, so M15_NO_* fallbacks and M15_* fixtures too)
BANNER_MAX = 79                    # the POST screen is 80 wide: a banner line of 80 or more wraps


class Refused(Exception):
    pass


STAMP_WIDTH = 7      # D248 (the owner's AR-66, 2026-10-30): the commit stamp is the first 7 characters of the full hash, in every build, name and comparison


def head7(root=None, rev='HEAD'):
    """The commit stamp of rev in the repository at root (default: this tree): the first STAMP_WIDTH characters of the full hash (git rev-parse rev^{commit}).
    D248: never git's abbreviation.  `--short` grows with the object count (8 characters at 16,384 objects, D246) and `--short=7` grows when any other
    object shares the prefix (D247); either moves every string after the banner.  The ^{commit} peel is what tells a commit from a blob of the same
    prefix, here and in tools/verify-build.py.  Returns '' when git names no commit (no repository, no such rev)."""
    r = subprocess.run(['git', 'rev-parse', '--verify', '--quiet', str(rev) + '^{commit}'], cwd=str(root or ROOT), capture_output=True, text=True)
    h = r.stdout.strip()
    return h[:STAMP_WIDTH] if r.returncode == 0 and re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', h) else ''


def stamp_tokens(defs):
    """the banner tokens for a list of nasm defines (`-DM15_NO_A1`, ...), in the order given.  A define whose name starts with STAMP_PREFIXES is named; `=value` and other
    punctuation become `_` (the banner regex takes [A-Za-z0-9_]).  `M15_NO_x` is written `NO_x` (the M15_ is implied; it keeps three switches inside 79 columns and NO_ is
    already a recognised switch prefix).  Two defines that give one token are a refusal (an ambiguous banner is not a banner)."""
    toks = []
    for d in defs:
        if not d.startswith('-D'): continue
        n = re.sub(r'[^A-Za-z0-9_]', '_', d[2:])
        if not n.startswith(STAMP_PREFIXES): continue
        if n.startswith('M15_NO_'): n = n[4:]
        if n in toks: raise Refused('two defines give the same banner token %s (%s)' % (n, ' '.join(defs)))
        toks.append(n)
    return toks


def switch_population(root=None):
    """M15 tools11: the M15_NO_* switch names of a tree, from a grep of its src/ and boards/ .asm/.inc files (never a typed list); sorted"""
    root = pathlib.Path(root) if root else ROOT
    names = set()
    for sub in ('src', 'boards'):
        for p in (root / sub).rglob('*'):
            if p.suffix.lower() in ('.asm', '.inc'):
                names.update(re.findall(r'\bM15_NO_[A-Z0-9_]+\b', p.read_text(encoding='utf-8', errors='replace')))
    return sorted(names)


def fallback_tag(defs, population=None):
    """'' for a build with no -DM15_NO_* define; else the identity of a FALLBACK build: every stamped define, sorted, as a file-name part (`M15-NO-A1-B3`, with BUG_ / other M15_
    defines of a RED-on-a-fallback appended), so two different fallbacks never share a file name.  Order of the defines does not matter.
    M15 tools11 (TOOL-PATH-1): the explicit list grows with every switch and pushed a fallback build past the Windows path limit.  When every M15_NO_ define is in the tree's
    switch population (switch_population(), or `population`), the complement form is used if it is SHORTER: `M15-NO-ALL` (every switch) or `M15-NO-ALL-BUT-A1-B3` (all but
    those).  Unique within a tree: the complement of a set is unique, and an explicit tag never starts M15-NO-ALL (a group named ALL forces the explicit form).  A define outside
    the population (a typo, a fixture switch) always gets the explicit form.  Singles and short sets keep their old names."""
    names = sorted(re.sub(r'[^A-Za-z0-9_]', '_', d[2:]) for d in defs if d.startswith('-D'))
    if not any(n.startswith('M15_NO_') for n in names): return ''
    no = [n[len('M15_NO_'):] for n in names if n.startswith('M15_NO_')]
    rest = [n for n in names if n.startswith(STAMP_PREFIXES) and not n.startswith('M15_NO_')]
    tag = '-'.join(['M15-NO'] + [x.replace('_', '-') for x in no])
    pop = [p[len('M15_NO_'):] for p in (switch_population() if population is None else population)]
    if set(no) <= set(pop) and not any(p == 'ALL' or p.startswith('ALL_') for p in pop):
        but = sorted(set(pop) - set(no))
        alt = '-'.join(['M15-NO-ALL'] + (['BUT'] + [x.replace('_', '-') for x in but] if but else []))
        if len(alt) < len(tag): tag = alt
    return '-'.join([tag] + [x.replace('_', '-') for x in rest])


def output_name(name, defs, population=None):
    """the file name a build with these defines writes for the board output `name` (board.json): unchanged for a FULL build and for any build without a -DM15_NO_* define;
    `<stem>-FALLBACK-<tag><suffix>` for a fallback (so a fallback can never overwrite, or be mistaken for, the FULL image)."""
    t = fallback_tag(defs, population)
    if not t: return name
    q = pathlib.PurePosixPath(name)
    return '%s-FALLBACK-%s%s' % (q.stem, t, q.suffix) if q.suffix else '%s-FALLBACK-%s' % (name, t)


# M15 tools11 (TOOL-PATH-1): the Windows path limit.  This machine has LongPathsEnabled, so Python writes paths over 260 characters, but NASM (and 86Box, programmer
# software, Explorer) are not long-path aware: NASM failed with 'unable to open output file'.  tools/build.py holds every path it opens or creates to MAX_PATH BEFORE any
# tool runs.  MAX_PATH is 260 including the terminating NUL; CreateDirectory leaves room for an 8.3 name (248 including NUL).
PATH_MAX_FILE = 259
PATH_MAX_DIR = 247
STAGE_FMT = '.stage-%010d'      # fixed width (any 32-bit process id), so the path budget does not depend on the pid


def map_paths(root, cfg, src_root=None):
    """the symbol map file(s) the board's top file names in its `[map ... <path>]` directive (relative to the tree root, where NASM runs), rooted at `root`"""
    top = pathlib.Path(src_root or root) / cfg['top']
    if not top.is_file(): return []
    return [root / m for m in re.findall(r'\[map\s+\w+\s+(\S+?)\]', top.read_text(encoding='utf-8', errors='replace'))]


def build_paths(root, cfg, names, listing, src_root=None, stage=None, release=False):
    """every path tools/build.py opens or creates for board `cfg` with output file names `names` ([combined] or [combined, even, odd]) and listing name `listing`,
    rooted at `root` (the tree being built; may be a PureWindowsPath that does not exist).  The sources are the files under src/ and boards/ of `src_root` (default `root`),
    re-rooted at `root`.  Returns (dirs, files)."""
    src_root = pathlib.Path(src_root or root)
    gen_dir = root / 'build' / cfg['name']
    out_dir = gen_dir / 'release' if release else gen_dir
    st = out_dir / (stage or STAGE_FMT % 0)
    man = pathlib.PurePath(names[0]).stem + '.manifest.json'
    files = [d / n for d in (st, out_dir) for n in list(names) + [man]] + [st / listing, gen_dir / listing]
    files += [gen_dir / 'help.inc', root / 'build' / 'version.inc', root / 'build' / 'font8x8.inc']
    files += map_paths(root, cfg, src_root)
    for sub in ('src', 'boards'):
        for p in (src_root / sub).rglob('*'):
            if p.is_file():
                files.append(root / p.relative_to(src_root))
    return [root / 'build', gen_dir, out_dir, st], files


def path_problems(dirs, files):
    """one line per path over the limit, longest first; [] when every path fits"""
    p = [(len(str(f)), 'file path is %d characters, Windows MAX_PATH allows %d: %s' % (len(str(f)), PATH_MAX_FILE, f)) for f in files if len(str(f)) > PATH_MAX_FILE]
    p += [(len(str(d)), 'directory path is %d characters, Windows allows %d for a directory: %s' % (len(str(d)), PATH_MAX_DIR, d)) for d in dirs if len(str(d)) > PATH_MAX_DIR]
    return [m for n, m in sorted(p, key=lambda x: -x[0])]


def manifest_missing(manifest):
    """every file a build manifest lists must sit beside it with the listed size and sha256: [] when so, else one line per problem"""
    manifest = pathlib.Path(manifest)
    try:
        m = __import__('json').loads(manifest.read_text())
    except (OSError, ValueError) as e:
        return ['manifest %s unreadable: %s' % (manifest, e)]
    if not m.get('files'):
        return ['manifest %s lists no files' % manifest]
    out = []
    for f in m['files']:
        p = manifest.parent / f['name']
        if not p.is_file():
            out.append('%s: listed in %s, not present' % (f['name'], manifest.name)); continue
        b = p.read_bytes()
        if len(b) != f.get('size') or sha256(b) != f.get('sha256'):
            out.append('%s: size/sha256 %d/%s, the manifest says %s/%s' % (f['name'], len(b), sha256(b)[:12], f.get('size'), str(f.get('sha256'))[:12]))
    return out


LANE_PADS = ((0x7FFC, range(0, 0x8000, 2)), (0x7FFD, range(1, 0x8000, 2)), (0xFFEC, range(0x8000, 0x10000, 2)), (0xFFED, range(0x8001, 0x10000, 2)))


def balance_lanes(img, legacy=False):
    """PB686 ("lanes" balance, moved here from tools/build.py in M13 so a test can drive it): POST sums linear 8000h-FFFFh (PB686-HARDWARE 6.5) and the
    original sums to 0 every other way too, so every quadrant (low/high half x even/odd lane) is made to sum to 0 by one pad byte. Free space = runs of
    64+ FFh bytes and the two bytes boards/pb686/board.asm reserves at offsets 0 and 1. The usual pad (7FFC/7FFD/FFECh/FFEDh) is used only if it lies IN free
    space, else the highest free byte of the same quadrant. M13: M12 tested only "the pad byte is FFh", so a CODE byte FFh at a pad address was overwritten
    (found when a RED build's Setup crashed: `xor di, di` = 31 FFh at 7FFCh/7FFDh). legacy=True is that M12 predicate (RED fixture for tests only).
    Changes img in place; returns [(usual pad, pad used)]."""
    free = bytearray(len(img))
    for m in re.finditer(rb'\xff{64,}', bytes(img)):
        free[m.start():m.end()] = b'\x01' * (m.end() - m.start())
    if img[0] == 0xFF and img[1] == 0xFF:
        free[0] = free[1] = 1
    if bytes(img[0xFFD9:0xFFF0]) == b'\xff' * 23:   # 0.95: closed to every block (tools/fixedmap.py GAPS), so FFECh/FFEDh stay reserved although the run is short
        free[0xFFEC] = free[0xFFED] = 1
    used = []
    for pad, quad in LANE_PADS:
        want = pad
        in_use = (img[pad] != 0xFF) if legacy else not free[pad]
        if in_use:
            alt = [i for i in reversed(quad) if free[i]]
            if not alt:       # M14 (T6R): explicit refusals, not `assert` (python -O strips asserts)
                raise Refused("no free pad byte in the quadrant of %04X" % pad)
            pad = alt[0]
        if img[pad] != 0xFF:
            raise Refused("pad byte %04X not in free space" % pad)
        img[pad] = 0
        img[pad] = (-sum(img[i] for i in quad)) & 0xFF
        used.append((want, pad))
    return used


def sha256(b):
    return hashlib.sha256(b).hexdigest()


def sum16(b):
    return sum(b) & 0xFFFF


def stamp_of(img):
    new, old = list(BANNER.finditer(img)), list(BANNER_OLD.finditer(img))
    if len(new) + len(old) != 1:
        raise Refused('the image holds %d "Atlas 286 ..." banner strings, exactly 1 is required' % (len(new) + len(old)))
    if new:
        m = new[0]
        bd = re.fullmatch(rb'(\d\d)/(\d\d)/(\d\d)', bytes(img[-11:-3]))
        if not bd: raise Refused('no MM/DD/YY BIOS date at F000:FFF5: %r' % bytes(img[-11:-3]))
        mm, dd, yy = (x.decode() for x in bd.groups())
        c = (m.group(3) or b'').decode()
        return dict(text=m.group(0).decode()[len('Atlas 286 BIOS '):], version=m.group(1).decode(), date='%s%s-%s-%s' % ('19' if yy >= '80' else '20', yy, mm, dd),
                    commit=c, dirty=c.endswith('+'), tokens=(m.group(4) or b'').decode().split() if c else [RELEASE_MARK], banner_len=len(m.group(0)))
    m = old[0]
    toks = m.group(4).decode().split()
    return dict(text=m.group(0).decode()[len('Atlas 286 (universal) '):], version=m.group(1).decode(), date=m.group(2).decode(),
                commit=m.group(3).decode(), dirty=m.group(3).decode().endswith('+'), tokens=toks, banner_len=len(m.group(0)))


def _source_tables(root):
    cmos = (pathlib.Path(root) / 'src/core/cmos.asm').read_text(encoding='utf-8')
    def tabs(name):
        out = []
        for m in re.finditer(r'^' + name + r':\s*db\s+(.*)$', cmos, re.M):
            out.append(bytes(int(v.strip(), 0) for v in m.group(1).split(';')[0].split(',')))
        if not out:
            raise Refused(name + ' not found in src/core/cmos.asm')
        return out
    return tabs('def_tab'), tabs('def_drv')


def _pairs(tab):
    d, i = {}, 0
    while i + 1 < len(tab) and tab[i] != 0xFF:
        d[tab[i]] = tab[i + 1]
        i += 2
    return d


DEF_APPLY_SPAN = 32         # bytes before def_tab in which `call def_apply` lands (def_apply, 20 bytes, sits directly before def_tab in src/core/cmos.asm)


def cmos_defaults(img, root):
    """-> (def_tab dict, def_rel dict, offset of def_rel, number of `mov si, def_rel` sites, monitor state)"""
    tabs, drvs = _source_tables(root)
    hits = []
    for t in tabs:
        for d in drvs:
            pat = t + d
            i = img.find(pat)
            while i >= 0:
                hits.append((i, len(pat), t))
                i = img.find(pat, i + 1)
    hits = [h for h in hits if not any(o is not h and o[0] <= h[0] and o[0] + o[1] >= h[0] + h[1] and o[1] > h[1] for o in hits)]   # the RED def_tab is a suffix of the real one
    if len(hits) != 1:
        raise Refused('def_tab+def_drv (from src/core/cmos.asm) found %d times in the image, exactly 1 is required' % len(hits))
    i, n, t = hits[0]
    off = i + n                                   # def_rel follows def_drv directly (src/core/cmos.asm)
    j = img.index(b'\xff', off)
    rel = _pairs(img[off:j + 1])
    # A site is `mov si, def_rel` directly followed by `call def_apply` (src/core/cmos.asm), and def_apply sits just before def_tab (DEF_APPLY_SPAN).
    # 2026-10-27: the bare 3-byte pattern BE lo hi also matched across instructions (the M15_NO_PARCLN 86box-neat build after UX-08: `mov si, BE33h`
    # then `call` gave BE E8 63) and refused a good fixture. Superseded: sites = len(re.findall(re.escape(b'\xbe' + off.to_bytes(2, 'little')), img))
    sites = 0
    for m_ in re.finditer(re.escape(b'\xbe' + off.to_bytes(2, 'little') + b'\xe8'), img):
        k = m_.end()
        tgt = (k + 2 + int.from_bytes(img[k:k + 2], 'little')) & 0xFFFF
        if i - DEF_APPLY_SPAN <= tgt < i:
            sites += 1
    base = _pairs(t)
    eff = dict(base)
    if sites:
        eff.update(rel)
    return base, rel, off, sites, ('Off' if eff.get(0x3D, 0) & 1 else 'On')


def help_default(img, board, root, defs=None):
    """which release state's complete help text the image contains -> 'On' / 'Off' (the ROM monitor default the help states), 'n/a' when it states none.
    defs = the build's own -D switches (the manifest's `defs`; None = the ATLAS_NASM_DEFS of this process, as at build time): the help text depends on some of them
    (M14: -DM14_NO_A15 keeps the M13 wording), so each of the two candidate texts is derived with them, as tools/build.py and mkhelp.py do."""
    root = pathlib.Path(root)
    text = (root / 'src/setup/help.txt').read_bytes().decode('utf-8')
    old = os.environ.get('ATLAS_NASM_DEFS')
    extra = [d for d in (old.split() if (defs is None and old) else list(defs or [])) if d != '-DRELEASE_BUILD']
    found = {}
    try:
        for rel in (False, True):
            os.environ['ATLAS_NASM_DEFS'] = ' '.join((['-DRELEASE_BUILD'] if rel else []) + extra)
            # M15 matrix (UXP-VERIFY-1): setup.asm is read UNDER the build's defines (mkhelp.read_setup takes the M15_NO_UXP branch from ATLAS_NASM_DEFS).  It was read before
            # they were set, so tools/verify-build.py, run in a clean environment, read the FULL Setup labels against the uxp=off help records and crashed on every NO_UXP fallback.
            try:
                setup = mkhelp.read_setup(str(root / 'src/setup/setup.asm'), board)
                r = mkhelp.resolve(text, setup, board, root)
            except mkhelp.Refused as e:          # a refusal of the help derivation is a refusal of the image identity, never a traceback
                raise Refused('help text derivation: %s' % e)
            lines = [t for rec in list(r['chosen'].values()) + list(r['schosen'].values()) for t in rec['text']]
            ph = mkhelp.phrases(text)           # the image holds each text with its repeated phrases packed, and the phrases themselves
            ok = all(img.count(t.encode('latin1')) >= 1 for t in [mkhelp.pack(t, ph) + '\0' for t in lines] + [chr(len(p)) + p for p in mkhelp.phrase_table(ph)])
            found[rel] = (ok, r['fl'].get('DEF_MON'))
    finally:
        if old is None:
            os.environ.pop('ATLAS_NASM_DEFS', None)
        else:
            os.environ['ATLAS_NASM_DEFS'] = old
    good = [v[1] for v in found.values() if v[0]]
    if good == [None, None]:      # 0.96: no ROM monitor in the image, so no help text states a default and the two possible texts are the same
        return 'n/a'
    if len(good) != 1:
        raise Refused('the help text in the image matches %d of the 2 possible texts (development / release), exactly 1 is required' % len(good))
    return good[0] or 'n/a'


def derive(img, board, root=ROOT, defs=None):
    st = stamp_of(img)
    base, rel, off, sites, mon = cmos_defaults(img, root)
    bd = img[0xFFF5:0xFFF5 + 8].decode('latin-1')
    return dict(bios_date=bd, stamp=st, cmos_base=base, cmos_rel=rel, rel_offset=off, rel_sites=sites, monitor=mon, help=help_default(img, board, root, defs))


def classify(d):
    """what the image BYTES say it is: 'release' (stamp RELEASE), 'fixture-release' (legacy lowercase token), 'switches' (BUG_/NO_ in the stamp), 'development'"""
    t = d['stamp']['tokens']
    if RELEASE_MARK in t:
        return 'release'
    if FIXTURE_REL_MARK in t:
        return 'fixture-release'
    if any(x.startswith(STAMP_PREFIXES) for x in t):
        return 'switches'
    return 'development'


def image_problems(d, expect_mode):
    """consistency of ONE image against the mode it claims; -> list of problem strings (empty = consistent).  expect_mode: development / release / fixture"""
    p, st = [], d['stamp']
    kind = classify(d)
    release_defaults = d['rel_sites'] > 0
    want = '%s/%s/%s' % (st['date'][5:7], st['date'][8:10], st['date'][2:4])
    if d['bios_date'] != want:
        p.append('BIOS date at F000:FFF5 is %r but the stamp date %s gives %r' % (d['bios_date'], st['date'], want))
    if d['help'] != 'n/a' and d['monitor'] != d['help']:
        p.append('help text states ROM monitor default %s but the CMOS defaults in the image give %s' % (d['help'], d['monitor']))
    if expect_mode == 'release':
        if kind != 'release':
            p.append('stamp %r has no %s marker' % (st['text'], RELEASE_MARK))
        if not release_defaults:
            p.append('release image never applies def_rel (0 `mov si, def_rel` sites): development CMOS defaults')
        if d['monitor'] != 'Off':
            p.append('release image ROM monitor default is %s, D37 requires Off' % d['monitor'])
        if st['dirty']:
            p.append('stamp marks a dirty tree (%s)' % st['commit'])
        if st['commit'] and not re.fullmatch(r'[0-9a-f]{7,}', st['commit']):
            p.append('release stamp commit %r is not a git commit (a release names the commit it was built from; `nogit` is a development-build string only)' % st['commit'])
        if any(x.startswith(STAMP_PREFIXES) for x in st['tokens']) or len(st['tokens']) != 1:
            p.append('stamp has switches/extra tokens: %s' % st['tokens'])
    elif expect_mode == 'development':
        if kind != 'development':
            p.append('development image stamp %r says %s' % (st['text'], kind))
        if release_defaults:
            p.append('development image applies def_rel (release defaults)')
        if d['monitor'] != 'On':
            p.append('development image ROM monitor default is %s, D37 requires On' % d['monitor'])
        if d['rel_sites'] == 0 and d['cmos_rel']:
            p.append('development image carries a non-empty def_rel table %r' % (d['cmos_rel'],))
    else:   # fixture: not a deliverable; only internal consistency (a lowercase `release` token <=> release defaults applied)
        if (kind == 'fixture-release') != release_defaults:
            p.append('fixture stamp token and def_rel use disagree (token=%s, sites=%d)' % (kind, release_defaults))
        if kind == 'release':
            p.append('a fixture must not carry the %s marker' % RELEASE_MARK)
    return p


TEST_PREFIX = 'TESTONLY'      # D52: a test-mode build (MKBUILD_TESTMODE=1, a fixture) names its files TESTONLY-<version>-<commit>-...


def test_knobs(tools_dir=None):
    """F3: the test-only environment variables, DERIVED from the build-chain sources (tools/build.py, tools/mkhelp.py): every name they read through
    os.environ that is MK*_BUG or ATLAS_*, minus ATLAS_BUILD_DATE (a legitimate pin, recorded in the manifest), ATLAS_NASM_DEFS (refused separately, define by define) and
    ATLAS_NASMENV_TESTMODE (D132: refused and recorded by name in tools/build.py)."""
    d = pathlib.Path(tools_dir) if tools_dir else pathlib.Path(__file__).resolve().parent
    names = set()
    for f in ('build.py', 'mkhelp.py'):
        t = (d / f).read_text(encoding='utf-8')
        names |= set(re.findall(r"""environ(?:\.get)?[(\[]\s*['"]((?:MK\w*_BUG)|(?:ATLAS_\w+))['"]""", t))
    return sorted(names - {'ATLAS_BUILD_DATE', 'ATLAS_NASM_DEFS', 'ATLAS_NASMENV_TESTMODE', 'ATLAS_IDENTITY_REFVER'})      # ATLAS_IDENTITY_REFVER (D228 item 5): refused by name in tools/build.py outside ATLAS_NASMENV_TESTMODE, whose releases tools/verify-build.py refuses      # ATLAS_NASMENV_TESTMODE (D132): handled by name in tools/build.py; as a generic knob it would turn every development build under mutscore into a fixture


RELEASE_NAMES = {'AMIC206.BIN': 'ATLAS286-NEAT-UNTESTED.BIN'}      # 86box-neat: a development build keeps the name 86Box loads (the rigs use it); a release says what the file is


def release_name(n):
    """D426: the file name of a release: the board or role name without CANDIDATE-NOT-BURNED.  No version, no commit: it is the same in every release"""
    if n in RELEASE_NAMES: return RELEASE_NAMES[n]
    return n.replace('CANDIDATE-NOT-BURNED-', '').replace('CANDIDATE-NOT-BURNED', '')


def name_problems(names, mode, stamp, manifest_commit, prefix=None):
    """D426: a release file name carries no version, commit or RELEASE word (the manifest does), and no CANDIDATE/NOT-BURNED.
    A test-mode artefact (prefix TESTONLY, still judged by the release rules, but it is a fixture): names start TESTONLY-<version>-<commit>-.
    Anything else: no name may begin RELEASE- (the form before 0.91) or TESTONLY-."""
    p = []
    for n in names:
        if mode == 'release' and prefix:
            m = re.match(r'^' + prefix + r'-([^-]+)-([0-9a-f]{7,})-', n)
            if not m:
                p.append('test-mode file name %s does not start %s-<version>-<commit>-' % (n, prefix)); continue
            if m.group(1) != stamp['version'].rstrip(): p.append('%s: version in the name %s != stamp %s' % (n, m.group(1), stamp['version']))
            if m.group(2) != manifest_commit: p.append('%s: commit in the name %s != manifest commit %s' % (n, m.group(2), manifest_commit))
            n = n[m.end():]      # the rest is judged as a release name
        if n.startswith('RELEASE-'): p.append('%s file name %s begins RELEASE-, the form from before 0.91' % (mode, n))
        if n.startswith(TEST_PREFIX + '-'): p.append('%s file name %s begins %s-, a namespace reserved for test-mode builds' % (mode, n, TEST_PREFIX))
        if mode == 'release':
            if re.search(r'CANDIDATE|NOT-BURNED', n): p.append('release file name %s says CANDIDATE/NOT-BURNED' % n)
            if stamp['version'].rstrip() in n or manifest_commit in n: p.append('release file name %s carries the version or the commit' % n)
    return p
