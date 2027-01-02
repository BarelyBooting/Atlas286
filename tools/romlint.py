#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""romlint (D121 T1-2): an image-level 286 opcode lint.  It reads the built 64 KiB image and the symbols.map of the same bytes, disassembles the
mapped ranges with Capstone (16-bit mode) and flags anything a 286 cannot execute.  The source-level `cpu 286` guard (tests/test_m14_cpu286.py)
cannot see hand-coded bytes (`db 66h`, `db 0Fh,0B6h`) or a macro accident; this looks at the bytes that ship.

    python tools/romlint.py [--board B ...] [--working] [--dev | --variants] [--jobs N] [--root DIR] [--allow FILE] [--keep]
    python tools/romlint.py --image IMG --map MAP --listing LST [--image ... --map ... --listing ...] [--board-name B] [--allow FILE]

What is linted.  The boards are every boards/<b>/board.json of the tree (derived, never typed).  Each board is built in a private copy, never in the
tree's own build/ directory:
  clean tree (git status of src/ boards/ tools/ tests/ is empty), the default: a sparse clone at HEAD builds `tools/build.py --release` (the release
      image itself), then the same clone builds ATLAS_NASM_DEFS="-DRELEASE_BUILD -DSYMMAP" with ATLAS_STAMP_PLAIN=1 for the map, dated with the release
      image's own date (its stamp, checked against its BIOS date at F000:FFF5; 2026-10-23: a fixture took the wall clock, so on any day after the commit
      one BIOS-date byte differed and the lint refused).  The map is used only if the
      two images are the same length and differ only inside the release stamp text and at most 4 balance bytes (no byte moved), else COULD-NOT-RUN.
  --working, or a dirty tree: a copy of the working tree's src/ boards/ tools/ builds the -DRELEASE_BUILD -DSYMMAP fixture (release defaults; a release
      build refuses a dirty tree) and that image is linted with its own map.  The output says which image was linted.
  --dev also lints the development build (-DSYMMAP only) of every board; --variants lints every variant the tree's own identity checker derives
      (tools/m*_identity.py derive_variants: development and one fallback per switch, the population `m16_identity.py` compares), so an M17 tree is
      linted by its own population, never a typed list.  --jobs N builds N boards at once (default 1).
What is flagged (FAIL):
  prefix   an operand-size, address-size, FS or GS prefix (66h, 67h, 64h, 65h) on any instruction
  0F xx    any 0F-prefixed opcode outside 0F 00 .. 0F 06 (the 286 set; 0F 05 is LOADALL), named by class where known (near Jcc, SETcc, MOVZX, MOVSX,
           SHLD/SHRD, BT*, BSF/BSR, MOV CR/DR/TR, PUSH/POP FS/GS, LSS/LFS/LGS, IMUL r,r/m, the 0F table of bench/lib/scan386.py), and the 0F 00 / 0F 01
           encodings that are not 286 (0F 00 /6 /7; 0F 01 /5 /7; 0F 01 /0../3 with a register operand)
  387      an FPU encoding the 287 does not have (FUCOM/FUCOMP/FUCOMPP, FPREM1, FSIN, FCOS, FSINCOS)
Ranges.  The map's .text symbols (every global and local label) cut the image into ranges, symbol to next symbol, the last to the image end.  Each range is
swept linearly from its first byte; a byte Capstone cannot decode is skipped and counted (a 386 form is always decodable, so it cannot hide there).
Excluded as data only: a range whose symbol the allowlist names (tools/romlint-allow.json: board, match = a regex that must match the whole symbol name,
reason).  Every entry needs a reason and must match at least one symbol (else FAIL, a stale entry;
an entry with "needs": SYMBOL is for an optional part and is passed over in an image without that symbol), and every byte of an excluded range must come from a data
line of the build's own listing (db/dw/dd/dq/dt, times ... dX, incbin): an excluded range that holds one instruction byte is a FAIL, so the allowlist cannot
hide code.  A data directive inside a range that is not excluded is linted like code: that is the hand-coded `db 66h` case.  The listing is checked against
the image first (every listed byte equals the image byte, outside the stamp and balance bytes), else COULD-NOT-RUN.
Bytes below the first mapped symbol are an unmapped gap: WARN with the byte count, never a pass of those bytes.
Refusals (COULD-NOT-RUN, exit 2): no boards / no images, a build that fails, a map that is missing or has no .text symbol, a symbol outside the image, Capstone
missing, zero code bytes scanned.  Exit 0 PASS, 1 FAIL, 2 COULD-NOT-RUN (the codes of the other suites)."""
import argparse, concurrent.futures, json, os, pathlib, re, shutil, subprocess, sys, tempfile, time
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import relcheck

ROOT = pathlib.Path(__file__).resolve().parent.parent
ALLOW = ROOT / 'tools' / 'romlint-allow.json'
PASS, FAIL, CNR = 'PASS', 'FAIL', 'COULD-NOT-RUN'
BAD_PREFIX = {0x66: 'operand-size prefix 66h', 0x67: 'address-size prefix 67h', 0x64: 'FS prefix 64h', 0x65: 'GS prefix 65h'}
PREFIXES = {0xF0, 0xF2, 0xF3, 0x2E, 0x36, 0x3E, 0x26, 0x64, 0x65, 0x66, 0x67}
OK_0F = range(0x00, 0x07)          # 0F 00 .. 0F 06: SLDT/STR/LLDT/LTR/VERR/VERW, SGDT/SIDT/LGDT/LIDT/SMSW/LMSW, LAR, LSL, (04), LOADALL, CLTS
OPS_0F = {}                        # second byte -> class name (the table of bench/lib/scan386.py, plus the rest of the 0F map as 'not 286')
for b in range(0x80, 0x90): OPS_0F[b] = 'near Jcc rel16 (0F 8x)'
for b in range(0x90, 0xA0): OPS_0F[b] = 'SETcc'
for b in (0xA0, 0xA1, 0xA8, 0xA9): OPS_0F[b] = 'PUSH/POP FS/GS'
for b in (0xA3, 0xAB, 0xB3, 0xBB, 0xBA): OPS_0F[b] = 'BT/BTS/BTR/BTC'
for b in (0xA4, 0xA5, 0xAC, 0xAD): OPS_0F[b] = 'SHLD/SHRD'
OPS_0F[0xAF] = 'IMUL r,r/m'
for b in (0xB2, 0xB4, 0xB5): OPS_0F[b] = 'LSS/LFS/LGS'
for b in (0xB6, 0xB7): OPS_0F[b] = 'MOVZX'
for b in (0xBE, 0xBF): OPS_0F[b] = 'MOVSX'
for b in (0xBC, 0xBD): OPS_0F[b] = 'BSF/BSR'
for b in range(0x20, 0x27): OPS_0F[b] = 'MOV CR/DR/TR'
FPU387 = {(0xDA, 0xE9): 'FUCOMPP', (0xD9, 0xF5): 'FPREM1', (0xD9, 0xFE): 'FSIN', (0xD9, 0xFF): 'FCOS', (0xD9, 0xFB): 'FSINCOS'}
FPU387.update({(0xDD, b): 'FUCOM' for b in range(0xE0, 0xE8)})
FPU387.update({(0xDD, b): 'FUCOMP' for b in range(0xE8, 0xF0)})
MAP_SEC = re.compile(r'^---- Section (\S+) ', re.M)
MAP_ROW = re.compile(r'^\s*([0-9A-Fa-f]+)\s+([0-9A-Fa-f]+)\s+(\S+)\s*$')
COPY_DIRS = ('src', 'boards', 'tools')
BUILD_TIMEOUT = 600


class Refused(Exception):
    pass


# ------------------------------------------------------------------------------------------------ the judge (pure: bytes in, findings out)
def classify(ins):
    """-> class string if the instruction bytes `ins` are not 286, else None"""
    i = 0
    while i < len(ins) and ins[i] in PREFIXES:
        if ins[i] in BAD_PREFIX: return BAD_PREFIX[ins[i]]
        i += 1
    if i >= len(ins): return None
    op = ins[i]
    if op == 0x0F:
        if i + 1 >= len(ins): return '0F with no second byte'
        b2 = ins[i + 1]
        if b2 not in OK_0F: return '0F %02X: %s' % (b2, OPS_0F.get(b2, 'not a 286 opcode'))
        if b2 in (0x00, 0x01) and i + 2 < len(ins):
            m = ins[i + 2]; reg = (m >> 3) & 7; mod = m >> 6
            if b2 == 0x00 and reg >= 6: return '0F 00 /%d: not a 286 opcode' % reg
            if b2 == 0x01 and (reg in (5, 7) or (reg <= 3 and mod == 3)): return '0F 01 /%d%s: not a 286 opcode' % (reg, ' (register form)' if mod == 3 else '')
        return None
    if i + 1 < len(ins) and (op, ins[i + 1]) in FPU387: return '387-only FPU: ' + FPU387[(op, ins[i + 1])]
    return None


def read_map(text):
    """symbols.map text -> sorted [(addr, name)] of the .text section (the Real column)"""
    secs = list(MAP_SEC.finditer(text))
    out = []
    for k, m in enumerate(secs):
        if m.group(1) != '.text': continue
        body = text[m.end():secs[k + 1].start() if k + 1 < len(secs) else len(text)]
        for line in body.splitlines():
            r = MAP_ROW.match(line)
            if r: out.append((int(r.group(1), 16), r.group(3)))
    return sorted(out)


LST_ROW = re.compile(r'^\s*(\d+) ([0-9A-F]{8}) ([0-9A-F\[\]()]*(?:<rep [0-9A-F]+h>)?)(-?)\s*(?:<\d+>)?(.*)$')
DATA_WORDS = {'db', 'dw', 'dd', 'dq', 'dt', 'do', 'dy', 'dz', 'incbin'}
UNKNOWN, CODE, DATA = 0, 1, 2


def _line_kind(src):
    """CODE or DATA for the source text of a listing line that emitted bytes"""
    t = src.split(';', 1)[0].strip()
    t = re.sub(r'^[A-Za-z_.?@$][\w.?@$#~]*:\s*', '', t)          # a label with a colon
    w = t.split()
    if not w: return DATA
    if w[0].lower() == 'times': return DATA if any(x.lower() in DATA_WORDS for x in w[1:]) else CODE
    if w[0].lower() in DATA_WORDS: return DATA
    if len(w) > 1 and w[1].lower() in DATA_WORDS | {'times'}: return DATA     # a label without a colon (`name db ...`)
    return CODE


def read_listing(text, size):
    """NASM listing text -> (kinds bytearray of `size`: UNKNOWN / CODE / DATA per image offset, {offset: listed byte value})"""
    kinds, vals = bytearray(size), {}
    kind = CODE
    for line in text.splitlines():
        m = LST_ROW.match(line)
        if not m or not m.group(3): continue
        addr, field, src = int(m.group(2), 16), m.group(3), m.group(5)
        if src.strip():          # a line with no source text continues the previous line's bytes (NASM ends that line with '-')
            kind = _line_kind(src)
        rep = re.match(r'^([0-9A-F]*)<rep ([0-9A-F]+)h>$', field)
        if rep:
            b = bytes.fromhex(rep.group(1)) * int(rep.group(2), 16)
        else:
            b = bytes.fromhex(re.sub(r'[\[\]()]', '', field))
        for i, v in enumerate(b):
            if addr + i < size:
                kinds[addr + i] = kind; vals[addr + i] = v
    return kinds, vals


def listing_mismatch(img, vals):
    """offsets where the listing's byte differs from the image, outside the stamp text (a -DSYMMAP fixture's listing beside the release image)"""
    m = relcheck.BANNER_ANY.search(bytes(img))
    span = range(m.start(), m.end()) if m else range(0)
    return [o for o, v in vals.items() if img[o] != v and o not in span]


def load_allow(path):
    """-> list of entries; a missing file is an empty list, a malformed one (or an entry without a reason) is a refusal"""
    p = pathlib.Path(path)
    if not p.is_file(): return []
    try: data = json.loads(p.read_text(encoding='utf-8'))
    except ValueError as e: raise Refused('allowlist %s is not JSON: %s' % (p, e))
    ents = data.get('entries') if isinstance(data, dict) else None
    if not isinstance(ents, list): raise Refused('allowlist %s has no "entries" list' % p)
    for e in ents:
        if not (isinstance(e, dict) and e.get('match') and e.get('board') and str(e.get('reason', '')).strip()):
            raise Refused('allowlist %s: entry %r needs board, match and a reason' % (p, e))
        try: re.compile(e['match'])
        except re.error as x: raise Refused('allowlist %s: entry %r: bad regex: %s' % (p, e['match'], x))
    return ents


def lint_image(img, syms, board='?', allow=(), listing=None):
    """-> dict(status, hits, warns, problems, scanned, excluded, gap, undecodable, ranges).  `syms` = read_map() of the map of THESE bytes,
    `listing` = the listing text of the same build (required when the allowlist excludes anything)."""
    from capstone import Cs, CS_ARCH_X86, CS_MODE_16
    res = dict(board=board, hits=[], warns=[], problems=[], scanned=0, excluded=0, gap=0, undecodable=0, ranges=0, excluded_syms=0)
    if not img: raise Refused('%s: empty image' % board)
    if not syms: raise Refused('%s: the map has no .text symbol' % board)
    out = [(a, n) for a, n in syms if a >= len(img)]
    if out: raise Refused('%s: %d map symbols lie outside the %d-byte image (first %s at %X): the map does not describe these bytes' % (board, len(out), len(img), out[0][1], out[0][0]))
    kinds = None
    if listing is not None:
        kinds, vals = read_listing(listing, len(img))
        if len(vals) < len(img) // 4: raise Refused('%s: the listing describes only %d of %d image bytes' % (board, len(vals), len(img)))
        bad = listing_mismatch(img, vals)
        if len(bad) > 4: raise Refused('%s: the listing does not describe these bytes (%d listed bytes differ, first %04X)' % (board, len(bad), bad[0]))
        # M18 (2026-10-25, tests/test_romlint.py L3h/L3i): a byte the build changed after the assembler (a balance pad, tools/relcheck.balance_lanes) on a DATA
        # line of the listing is linted as its listed value: its own value follows every other byte (a pb686 lane pad at FFEDh read 65h, the GS prefix, in D1's
        # date-pinned clone). Named in a WARN. A changed byte on a CODE line is still linted as the image has it.
        bal = [o for o in bad if kinds[o] == DATA]
        if bal:
            img = bytearray(img)
            for o in bal:
                res['warns'].append('balance byte %04X (%02Xh in the image, %02Xh on a data line of the listing): linted as listed' % (o, img[o], vals[o]))
                img[o] = vals[o]
            img = bytes(img)
    starts = sorted({a for a, _ in syms})
    label = {}
    for a, n in syms: label.setdefault(a, n)
    ends = {a: (starts[k + 1] if k + 1 < len(starts) else len(img)) for k, a in enumerate(starts)}
    excl = {}          # symbol address -> end of the data run excluded from it
    for e in allow:
        if e['board'] not in ('*', board): continue
        if e.get('needs') and not any(n == e['needs'] for _, n in syms): continue      # 0.96: a table of an optional part (the monitor), absent from this image
        hit = sorted({a for a, n in syms if re.fullmatch(e['match'], n)})
        if not hit: res['problems'].append('allowlist entry %s %r matches no symbol in the map (stale entry)' % (e['board'], e['match'])); continue
        if kinds is None: raise Refused('%s: the allowlist excludes ranges but no listing was given to prove they are data' % board)
        for a in hit:
            if kinds[a] != DATA:
                res['problems'].append('allowlist entry %r names %s (%04X), but the listing has an instruction there: not data' % (e['match'], label[a], a)); continue
            o = a
            while o < ends[a] and kinds[o] == DATA: o += 1
            excl[a] = o      # only the data lines from the symbol on are excluded; anything after them up to the next symbol is linted
    res['excluded_syms'] = len(excl)
    if starts[0] > 0:
        res['gap'] = starts[0]
        res['warns'].append('unmapped gap 0000-%04X (%d bytes) before the first symbol %s: not scanned' % (starts[0] - 1, starts[0], label[starts[0]]))
    md = Cs(CS_ARCH_X86, CS_MODE_16)
    for a in starts:
        end, pos = ends[a], a
        if a in excl:
            res['excluded'] += excl[a] - a; pos = excl[a]
            if pos >= end: continue
        res['ranges'] += 1
        while pos < end:
            # the last instruction may run past the next symbol (a lone `db 66h` before a label prefixes the instruction after it), so Capstone sees up to 15 more bytes
            for (addr, size, mn, op) in md.disasm_lite(bytes(img[pos:min(end + 15, len(img))]), pos):
                if addr >= end: break
                ins = bytes(img[addr:addr + size])
                c = classify(ins)
                if c:
                    if kinds is not None and kinds[addr] == DATA: c += ' (a data line of the listing, in a range that is not excluded: hand-coded bytes?)'
                    res['hits'].append(dict(off='%04X' % addr, sym='%s+%X' % (label[a], addr - a), bytes=ins.hex(' ').upper(), asm=(mn + ' ' + op).strip(), cls=c))
                res['scanned'] += size
                pos = addr + size
            if pos < end:      # Capstone stopped at a byte it cannot decode: judge the byte alone (a 386 prefix or 0F pair is a hit even here), skip it, count it, sweep on
                c = classify(bytes(img[pos:pos + 2])) if img[pos] in BAD_PREFIX or img[pos] == 0x0F else None
                if c: res['hits'].append(dict(off='%04X' % pos, sym='%s+%X' % (label[a], pos - a), bytes=bytes(img[pos:pos + 2]).hex(' ').upper(), asm='(undecodable)', cls=c))
                res['undecodable'] += 1; pos += 1
    if res['scanned'] == 0: raise Refused('%s: zero code bytes scanned' % board)
    res['status'] = FAIL if (res['hits'] or res['problems']) else PASS
    return res


# ------------------------------------------------------------------------------------------------ builds (private copies, never the tree's build/)
def boards_of(root):
    d = pathlib.Path(root) / 'boards'
    return sorted(p.name for p in d.iterdir() if (p / 'board.json').is_file()) if d.is_dir() else []


def _git(root, *a):
    r = subprocess.run(['git', *a], cwd=str(root), capture_output=True, text=True)
    return r.returncode, (r.stdout if r.returncode == 0 else r.stdout + r.stderr).strip()


def tree_dirty(root):
    rc, out = _git(root, 'status', '--porcelain', '--', 'src', 'boards', 'tools', 'tests')
    return True if rc else bool(out)


def _env(defs, plain=False):
    e = dict(os.environ)
    for k in [k for k in e if k.startswith(('ATLAS_', 'MK')) and k not in ('ATLAS_NASM', 'ATLAS_86BOX')]:      # no define, test knob or date pin of the caller leaks into the build
        e.pop(k)
    if defs: e['ATLAS_NASM_DEFS'] = ' '.join(defs)
    if plain: e['ATLAS_STAMP_PLAIN'] = '1'
    return e


def candidate_date(img):
    """-> 'YYYY-MM-DD', the date the image itself carries at F000:FFF5 of its last 64 KiB; a banner from before 0.91 also names a date, and the two must agree.
    2026-10-23 (the owner): the comparison build takes the candidate's own date, never the wall clock; whether that date is right is the release checks' job."""
    try: st = relcheck.stamp_of(bytes(img))
    except relcheck.Refused as e: raise Refused('the candidate image has no stamp date (%s)' % e)
    bios = bytes(img[-11:-3]); y, mo, d = st['date'].split('-')
    if bios != ('%s/%s/%s' % (mo, d, y[2:])).encode(): raise Refused('the candidate image stamp date %s and its BIOS date %r disagree' % (st['date'], bios))
    return st['date']


def _build(tree, board, defs=(), release=False, plain=False, date=None):
    """-> (combined image bytes, map text or None, listing text, file name); raises Refused on a failed build.  date: ATLAS_BUILD_DATE for this build only"""
    cmd = [sys.executable, str(pathlib.Path(tree) / 'tools' / 'build.py'), 'boards/' + board] + (['--release'] if release else [])
    env = _env(defs, plain)
    if date: env['ATLAS_BUILD_DATE'] = date
    try:
        r = subprocess.run(cmd, cwd=str(tree), capture_output=True, text=True, env=env, timeout=BUILD_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise Refused('%s: build timed out after %d s' % (board, BUILD_TIMEOUT))
    if r.returncode:
        raise Refused('%s: build %s failed (exit %d):\n%s' % (board, ' '.join(cmd[2:] + list(defs)), r.returncode, (r.stdout + r.stderr).strip()[-1500:]))
    cfg = json.loads((pathlib.Path(tree) / 'boards' / board / 'board.json').read_text())
    gdir = pathlib.Path(tree) / 'build' / cfg['name']
    bdir = gdir / 'release' if release else gdir
    mans = sorted(bdir.glob('*.manifest.json'), key=lambda p: p.stat().st_mtime)
    if not mans: raise Refused('%s: the build wrote no manifest' % board)
    man = json.loads(mans[-1].read_text())
    comb = [f['name'] for f in man.get('files', []) if f.get('role') == 'combined']
    if len(comb) != 1: raise Refused('%s: the manifest lists %d combined images' % (board, len(comb)))
    mp, lst = gdir / 'symbols.map', gdir / ('listing-release.txt' if release else 'listing.txt')
    if not lst.is_file(): raise Refused('%s: the build wrote no %s' % (board, lst.name))
    return (bdir / comb[0]).read_bytes(), (mp.read_text(errors='replace') if mp.is_file() else None), lst.read_text(errors='replace'), comb[0]


def same_layout(rel, fix):
    """None if the -DSYMMAP fixture `fix` has the release image's layout (same length; differences only inside the release stamp text and in at most
    4 other bytes, the balance), else the reason"""
    if len(rel) != len(fix): return 'the images are %d and %d bytes' % (len(rel), len(fix))
    m = relcheck.BANNER_ANY.search(bytes(rel))
    span = range(m.start(), m.end()) if m else range(0)
    other = [i for i in range(len(rel)) if rel[i] != fix[i] and i not in span]
    if len(other) > 4: return '%d bytes differ outside the stamp (first %04X): the map would not describe the release bytes' % (len(other), other[0])
    return None


def _sparse_clone(src, work, name):
    """a sparse clone of src at its HEAD (src/ boards/ tools/ tests/ only) -> path"""
    rc, sha = _git(src, 'rev-parse', 'HEAD')
    if rc: raise Refused('git rev-parse HEAD failed in %s: %s' % (src, sha))
    dst = pathlib.Path(work) / name
    for args in ((work, 'clone', '-q', '-s', '-n', str(pathlib.Path(src).resolve()), str(dst)), (dst, 'sparse-checkout', 'set', *COPY_DIRS, 'tests'),
                 (dst, 'checkout', '-q', '--detach', sha)):
        rc, out = _git(args[0], '-c', 'gc.auto=0', *args[1:])
        if rc: raise Refused('git %s failed: %s' % (args[1], out[-300:]))
    return dst


def _copy_tree(src, work, name):
    dst = pathlib.Path(work) / name
    for d in COPY_DIRS:
        shutil.copytree(pathlib.Path(src) / d, dst / d, ignore=shutil.ignore_patterns('__pycache__', 'build'))
    return dst


def tree_variants(root, board):
    """the non-release variants of `board` that the tree's own identity checker derives (tools/m*_identity.py, derive_variants: development and one fallback
    per switch found in src/ and boards/), as [(label, defs)].  The newest-named checker is used, so an M17 tree with its own checker is followed."""
    import importlib.util
    ids = sorted(pathlib.Path(root, 'tools').glob('m*_identity.py'))
    if not ids: raise Refused('--variants: no tools/m*_identity.py in %s to derive the variants from' % root)
    sp = importlib.util.spec_from_file_location('romlint_identity_%d' % os.getpid(), str(ids[-1]))
    mod = importlib.util.module_from_spec(sp); sp.loader.exec_module(mod)
    try: vs = mod.derive_variants(root, boards=[board])
    except Exception as e: raise Refused('--variants: %s derive_variants failed: %s' % (ids[-1].name, e))
    return [(v['label'] if v['mode'] != 'development' else 'development build', tuple(v['defs'])) for v in vs if v['mode'] != 'release']


def build_board(root, board, work, working, extra):
    """-> list of (label, img, syms, listing) for one board, built in its own private tree.  extra = [(label, defs)] built after the release image, each with -DSYMMAP"""
    out = []
    builds = [(what + (' of the working tree' if working else ''), tuple(defs) + ('-DSYMMAP',)) for what, defs in extra]
    if working:
        t = _copy_tree(root, work, board + '-w')
        builds.insert(0, ('release-defaults fixture of the working tree', ('-DRELEASE_BUILD', '-DSYMMAP')))
    else:
        t = _sparse_clone(root, work, board + '-c')
        rel, _, _, rname = _build(t, board, release=True)
        fix, mp, lst, _ = _build(t, board, ('-DRELEASE_BUILD', '-DSYMMAP'), plain=True, date=candidate_date(rel))     # the release image's own date (tests/test_romlint.py D0-D2)
        if mp is None: raise Refused('%s: the -DSYMMAP build wrote no symbols.map' % board)
        why = same_layout(rel, fix)
        if why: raise Refused('%s: the -DSYMMAP map does not describe the release image: %s' % (board, why))
        out.append(('%s release image %s' % (board, rname), rel, read_map(mp), lst))
    for what, defs in builds:
        img, mp, lst, name = _build(t, board, defs)
        if mp is None: raise Refused('%s: the -DSYMMAP build wrote no symbols.map' % board)
        out.append(('%s %s (%s)' % (board, what, name), img, read_map(mp), lst))
    return out


# ------------------------------------------------------------------------------------------------ report
def report(label, res, log=print):
    log('%s %s: %d code bytes scanned in %d ranges, %d excluded as data (allowlist), %d undecodable, %d unmapped' % (
        res['status'], label, res['scanned'], res['ranges'], res['excluded'], res['undecodable'], res['gap']))
    for h in res['hits'][:40]:
        log('  FAIL %s %-28s %-20s %-28s %s' % (h['off'], h['sym'], h['bytes'], h['asm'], h['cls']))
    if len(res['hits']) > 40: log('  ... %d more hits' % (len(res['hits']) - 40))
    for p in res['problems']: log('  FAIL ' + p)
    for w in res['warns']: log('  WARN ' + w)


def run(root, boards=None, working=False, dev=False, allow_path=None, keep=False, log=print, work=None, variants=False, jobs=1):
    """-> (exit code, [results]).  Builds and lints every board of `root` (or `boards`): the release image, plus the development build (dev) or every
    variant the tree's identity checker derives (variants).  `jobs` boards build at once (default 1: the estate's run slots cap the CPU)."""
    root = pathlib.Path(root)
    try:
        import capstone  # noqa: F401
    except ImportError:
        log('%s: Capstone is not installed (pip install capstone==5.0.9, requirements.txt)' % CNR); return 2, []
    all_b = boards_of(root)
    sel = list(boards) if boards else all_b
    bad = [b for b in sel if b not in all_b]
    if bad: log('%s: no board %s in %s (boards: %s)' % (CNR, ', '.join(bad), root / 'boards', ', '.join(all_b) or 'none')); return 2, []
    if not sel: log('%s: no boards with a board.json under %s: an empty image set is a refusal, not a pass' % (CNR, root / 'boards')); return 2, []
    try: allow = load_allow(allow_path or (root / 'tools' / 'romlint-allow.json'))
    except Refused as e: log('%s: %s' % (CNR, e)); return 2, []
    if not working and tree_dirty(root):
        working = True
        log('NOTE the tree has uncommitted changes in src/ boards/ tools/ tests/ (or is not a git tree): a release build would refuse, so the release-defaults fixture of the working tree is linted')
    try: extra = {b: (tree_variants(root, b) if variants else ([('development build', ())] if dev else [])) for b in sel}
    except Refused as e: log('%s: %s' % (CNR, e)); return 2, []
    work = pathlib.Path(work or tempfile.mkdtemp(prefix='romlint-'))
    work.mkdir(parents=True, exist_ok=True)
    images, refusals = [], []
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(jobs, len(sel)))) as ex:
            futs = {ex.submit(build_board, root, b, work, working, extra[b]): b for b in sel}
            for f in concurrent.futures.as_completed(futs):
                try: images += [(futs[f],) + x for x in f.result()]
                except (Refused, OSError, ValueError, KeyError) as e: refusals.append('%s: %s' % (futs[f], e))
    finally:
        if not keep: shutil.rmtree(work, ignore_errors=True)
    return judge(sorted(images, key=lambda x: x[1]), allow, refusals, log)


def judge(images, allow, refusals=(), log=print):
    """images = [(board, label, img, syms, listing text or None)] -> (exit code, results)"""
    results = []
    refusals = list(refusals)
    if not images and not refusals: refusals.append('no images: an empty image set is a refusal, not a pass')
    for board, label, img, syms, lst in images:
        try:
            res = lint_image(img, syms, board, allow, lst)
        except Refused as e:
            refusals.append(str(e)); continue
        results.append(res); report(label, res, log)
    for r in refusals: log('%s %s' % (CNR, r))
    if any(r['status'] == FAIL for r in results):
        log('romlint: FAIL (%d of %d images have non-286 bytes or allowlist problems%s)' % (sum(r['status'] == FAIL for r in results), len(images), ', %d could not run' % len(refusals) if refusals else ''))
        return 1, results
    if refusals or not results:
        log('romlint: %s (%s)' % (CNR, refusals[-1] if refusals else 'nothing linted')); return 2, results
    log('romlint: PASS (%d images, %d code bytes scanned, %d unmapped bytes WARN)' % (len(results), sum(r['scanned'] for r in results), sum(r['gap'] for r in results)))
    return 0, results


def main(argv=None):
    ap = argparse.ArgumentParser(description='image-level 286 opcode lint (D121 T1-2)')
    ap.add_argument('--board', action='append', help='lint only this board (repeatable); default every boards/<b>/board.json')
    ap.add_argument('--working', action='store_true', help='lint the working tree (release-defaults fixture), not the release image of HEAD')
    ap.add_argument('--dev', action='store_true', help='also lint the development build')
    ap.add_argument('--variants', action='store_true', help="also lint every variant the tree's own tools/m*_identity.py derives (development + one fallback per switch)")
    ap.add_argument('--jobs', type=int, default=1, help='boards built at once (default 1)')
    ap.add_argument('--root', default=str(ROOT), help='the tree to lint (default this one)')
    ap.add_argument('--allow', help='allowlist file (default <root>/tools/romlint-allow.json)')
    ap.add_argument('--image', action='append', default=[], help='lint this image file (with --map, in pairs) instead of building')
    ap.add_argument('--map', action='append', default=[], help='the symbols.map of the --image of the same position')
    ap.add_argument('--listing', action='append', default=[], help='the listing of the --image of the same position')
    ap.add_argument('--board-name', default='*', help='board name for allowlist matching of --image files')
    ap.add_argument('--keep', action='store_true', help='keep the private build trees')
    ap.add_argument('--work', help='work directory for the private trees (default a new temp dir)')
    a = ap.parse_args(argv)
    t0 = time.time()
    if a.image or a.map or a.listing:
        if not (len(a.image) == len(a.map) == len(a.listing)):
            print('%s: --image, --map and --listing come in threes (%d images, %d maps, %d listings)' % (CNR, len(a.image), len(a.map), len(a.listing))); return 2
        try:
            allow = load_allow(a.allow or (pathlib.Path(a.root) / 'tools' / 'romlint-allow.json'))
            imgs = [(a.board_name, i, pathlib.Path(i).read_bytes(), read_map(pathlib.Path(m).read_text(errors='replace')), pathlib.Path(l).read_text(errors='replace'))
                    for i, m, l in zip(a.image, a.map, a.listing)]
        except (Refused, OSError) as e:
            print('%s: %s' % (CNR, e)); return 2
        rc, _ = judge(imgs, allow)
    else:
        rc, _ = run(a.root, a.board, a.working, a.dev, a.allow, a.keep, work=a.work, variants=a.variants, jobs=a.jobs)
    print('romlint: %.1f s' % (time.time() - t0))
    return rc


if __name__ == '__main__':
    sys.exit(main())
