# SPDX-License-Identifier: MIT
"""M15 entry guards, extended for L0 (docs/M15-L0-CONTRACT.md).  python tests/test_m15_entries.py
Review M-1 (docs\\M15-SCOPE-ADVERSARIAL-REVIEW-2026-10-13.md, scope worktree): the old guard (tools\\serial\\rs232-suite.py R03) only rejected FF FF, so it PASSed on the burned M14
image while E6F2, E739, E82E and E987 held bytes of other code.  This test judges every fixed historical BIOS offset of the BUILT image of both boards by its bytes.
Inventory: tools/fixedmap.py parses src/core/entries.asm (ENTRY / TABLE / IRET_AT / DEVIATION lines) and checks it against the L0 contract inventory (CONTRACT, both directions).
  ENTRY      byte E9 and a rel16 target equal to the handler's address from the symbol map; an optional label must sit at the address (E05B: `reset_entry`, a near JMP to `entry`, the POST body below E05B)
  TABLE      the label's address in the symbol map equals the address
  IRET       byte CFh
  BLOCK      0.95 (D434): a declared block in a gap: its label at the address, `name_end` at or before the limit; or no such label and FFh (a board without it)
  DEVIATION  FFh at the address and the 15 bytes after it (Atlas has nothing there; the matrix records what a caller gets)
  RESET      FFF0: EA 5B E0 00 F0 (far JMP F000:E05B, src/core/reset.asm)
  REGION     from E05B to FFFF every non-FFh byte lies inside an inventory item (ENTRY 3 bytes, IRET 1, TABLE up to the next item, BLOCK up to its name_end, FFF0-FFFF) or is a lane-balance pad
             (pb686: FFEC/FFED, tools/relcheck.py LANE_PADS); every symbol there sits at an inventory address or inside a block that is there
There is no declared-absent list any more (L0 placed or recorded every address; a deviation is a source line, not an absence in a test).
Service identity (L0-R5): INT 15h C0h returns ES:BX = F000:E6F5 (Unicorn, after POST); the default INT 1Eh store, the fd_init "still the default" compare and the INT 1Dh store
name F000:EFC7 / EFC7 / F0A4 (immediates read from the image).
RED fixtures (each must FAIL exactly where named, against the same judge):
  R1/R2   the burned M14 pb686 image (db6be01, handlers from ITS listing.txt) and the M14 86box-neat image beside it; R2b the pre-L0 tree (b022cb1) built from a git export
  R3..R13 byte or symbol mutations of the candidate; R9 empty population; R14/R15 the -DBUG_L0_GROW / -DBUG_L0_BIGPOST builds must FAIL with the L0 build error (both boards);
  R16 -DBUG_L0_CFG_STALE (INT 15h C0h hands out a stale copy) must fail R5; R03 driven both ways (tools/serial/rs232-suite.py --r03-parsed): the four M14 bench boots of
  2026-10-12 (where the old R03 said PASS) FAIL, a session made from the L0 image's bytes PASSes, the same with --rom-image PASSes and a one-byte-different image FAILs.
A fixture whose file is missing is COULD-NOT-RUN (a third state, never a pass) and the exit status is 2."""
import sys, os, re, json, pathlib, subprocess, collections, tempfile, tarfile, io, shutil
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
import toolpaths, fixedmap, relcheck
HIST = [0xE2C3, 0xE401, 0xE6F2, 0xE6F5, 0xE729, 0xE739, 0xE82E, 0xE987, 0xEC59, 0xEF57, 0xEFC7, 0xEFD2, 0xF045, 0xF065, 0xF0A4, 0xF841, 0xF84D, 0xF859, 0xFA6E, 0xFE6E, 0xFEA5, 0xFEF3, 0xFF53, 0xFF54, 0xFFF0]  # the plan's V1 list
RESET, POSTENT, REGION = fixedmap.RESET, 0xE05B, -2
M14_PB = pathlib.Path(r'<repo>\build\pb686')
M14_NEAT = pathlib.Path(r'<repo>\build\86box-neat')
M14_WHY = []      # D248 item 3: why the burned M14 fixture could not be rebuilt, when it could not
M14_COMMIT, M14_DATE, M14_CRC = 'db6be01', '2026-10-12', 0xEF4F10D2      # the burned M14 FULL pb686 image (docs/CANDIDATE-PACKAGE-M14-2026-10-11.md line 23: ROM CRC-32 EF4F10D2)


def m14_dirs():
    """(pb686 build dir, 86box-neat build dir, temp dir to remove or None).  The M14 smoke worktree's build/ when it is still there; else (2026-10-25: that
    worktree was retired by the CUSTODIAN hand-off, its evidence archived) both boards rebuilt from a shared clone checked out at M14_COMMIT with
    ATLAS_BUILD_DATE = M14_DATE, accepted only if the pb686 COMBINED image has the burned CRC-32 (MEASURED 2026-10-25: EF4F10D2); a mismatch leaves the
    missing paths, so R1/R2 report COULD-NOT-RUN, never a pass."""
    import zlib
    if (M14_PB / 'listing.txt').is_file() and (M14_NEAT / 'listing.txt').is_file():
        return M14_PB, M14_NEAT, None
    tmp = pathlib.Path(tempfile.mkdtemp(prefix='m14re'))
    c = tmp / 'tree'
    r = subprocess.run(['git', '-c', 'gc.auto=0', 'clone', '-q', '--shared', '--no-checkout', str(ROOT), str(c)], capture_output=True, text=True)
    if r.returncode:
        return M14_PB, M14_NEAT, tmp
    # D248 item 3 (the owner's AR-66, 2026-10-30): db6be01's build.py has no width guard, so core.abbrev 7 gives 7 characters only while no other object in the
    # repository (the clone shares ROOT's objects) starts with the same 7.  Checked first, before the checkout (which a colliding object also breaks):
    # a collision is COULD-NOT-RUN with the objects named, never a FAIL.
    objs = subprocess.run(['git', '-C', str(c), 'rev-parse', '--disambiguate=' + M14_COMMIT[:7]], capture_output=True, text=True).stdout.split()
    if len(objs) != 1:
        kinds = ['%s (%s)' % (o, subprocess.run(['git', '-C', str(c), 'cat-file', '-t', o], capture_output=True, text=True).stdout.strip()) for o in objs]
        M14_WHY.append("the 7-character prefix %s names %d objects in the repository: %s; db6be01's own build.py would stamp more than 7 characters" % (M14_COMMIT[:7], len(objs), ', '.join(kinds) or 'none'))
        return M14_PB, M14_NEAT, tmp
    r = subprocess.run(['git', '-c', 'gc.auto=0', '-C', str(c), 'checkout', '-q', '--detach', M14_COMMIT], capture_output=True, text=True)
    if r.returncode == 0:   # D246 (2026-10-29): that commit's tools/build.py stamps `git rev-parse --short HEAD` at git's automatic width, which grew to 8 characters
        r = subprocess.run(['git', '-C', str(c), 'config', 'core.abbrev', '7'], capture_output=True, text=True)   # when the repository passed 16,384 objects; the burned image was stamped with 7
    if r.returncode:
        return M14_PB, M14_NEAT, tmp
    env = dict(os.environ, ATLAS_BUILD_DATE=M14_DATE); env.pop('ATLAS_NASM_DEFS', None); env.pop('MKBUILD_BUG', None)
    for b in ('pb686', '86box-neat'):
        subprocess.run([sys.executable, str(c / 'tools' / 'build.py'), 'boards/' + b], cwd=c, env=env, capture_output=True, text=True)
    pb = c / 'build' / 'pb686'
    f = pb / 'ATLAS286-PB686-CANDIDATE-NOT-BURNED-COMBINED.BIN'
    if not f.is_file() or (zlib.crc32(f.read_bytes()) & 0xFFFFFFFF) != M14_CRC:
        return M14_PB, M14_NEAT, tmp
    return pb, c / 'build' / '86box-neat', tmp
M14_BOOTS = pathlib.Path(r'<repo>\results\pb686-iron-2026-10-12\host\bench-20261012-115703')
PRE_L0 = 'b022cb1'
# what an M14-layout image must fail under the L0 contract: every address L0 changes, plus the region rule (POST code sits in E05B-EA62)
EXPECT_OLD_LAYOUT = [0xE05B, 0xE2C3, 0xE401, 0xE6F2, 0xE6F5, 0xE729, 0xE739, 0xE82E, 0xE987, 0xEFC7, 0xF0A4, 0xFA6E, 0xFF53, 0xFF54, REGION]


def symbols_of(text):
    s = collections.defaultdict(set)
    for line in text.splitlines():
        m = re.match(r'\s*([0-9A-Fa-f]+)\s+([0-9A-Fa-f]+)\s+(\S+)\s*$', line)
        if m: s[m.group(3)].add(int(m.group(1), 16))
    return s


def symbols_from_listing(text, names):
    """label addresses from a NASM listing.  A label line (`  1578   <1> int19:`) carries no address; its address is the one on the next line that has one (`  722 00004A18 FB  <1> int17:  sti`
    carries both).  A label line in a block the assembler skipped (e.g. `%ifdef NO_C1_VIDEO / int10: / %else`) also has no address: such a label is dropped when an unmatched %else / %elif / %endif
    comes before the next addressed line (the nesting is tracked from the label on).  Used for the burned M14 pb686 image, whose symbols.map belongs to a different
    (-DSYMMAP -DATLAS_EXT_PROBE) build and is WRONG for it (MEASURED by test_m15_entries before L0)."""
    s = collections.defaultdict(set)
    want = set(names)
    pend, depth = [], 0
    mpend, mcall = [], {}      # M15 L0: labels the TABLE / ENTRY macros define (`%2:` / `%3:` in the listing), named by the macro call line just above
    for line in text.splitlines():
        m = re.match(r'\s*\d+\s+(?:([0-9A-F]{8})\s+(?:[0-9A-F]+\s+)?)?(?:<\d+>\s*)?([A-Za-z_][A-Za-z0-9_]*):', line)
        a = re.match(r'\s*\d+\s+([0-9A-F]{8})\s', line)
        body = re.sub(r'^\s*\d+\s+(?:[0-9A-F]{8}\s+(?:[0-9A-F]+\s+)?)?(?:<\d+>)?\s*', '', line)
        mc = re.match(r'(TABLE|ENTRY|BLOCK)\s+0x[0-9A-Fa-f]+\s*,\s*(\w+)(?:\s*,\s*(\w+))?', body)
        if mc: mcall = {'%2': mc.group(2) if mc.group(1) == 'TABLE' else None, '%3': mc.group(3)}
        ml = re.match(r'(%[23]):', body)
        if ml and mcall.get(ml.group(1)) in want: mpend.append(mcall[ml.group(1)])
        if a and mpend:
            for n in mpend: s[n].add(int(a.group(1), 16) & 0xFFFF)
            mpend = []
        if a and pend:
            for n in pend: s[n].add(int(a.group(1), 16) & 0xFFFF)
            pend = []
        if pend:
            if re.match(r'%if', body): depth += 1
            elif re.match(r'%(else|elif)', body):
                if depth == 0: pend = []
            elif re.match(r'%endif', body):
                if depth == 0: pend = []
                else: depth -= 1
        if m and m.group(2) in want:
            if m.group(1): s[m.group(2)].add(int(m.group(1), 16) & 0xFFFF)
            else: pend.append(m.group(2)); depth = 0
    return s


def wanted_names(inv):
    return {d[k] for d in inv.values() for k in ('name', 'label') if d.get(k)}


def judge(img, syms, inv, pads=(), region_syms=True):
    """-> (fails {offset: reason}, states {offset: 'PASS ...'}).  inv: tools/fixedmap.inventory() of the source the image was built from (or the L0 contract's, for old images)"""
    fails, states = {}, {}
    if len(img) != 0x10000: return {-1: 'image is %d bytes, not 65536' % len(img)}, states
    if not inv: return {-1: 'REFUSED: no inventory lines parsed from entries.asm (an empty population is a refusal, not a pass)'}, states

    def sym(n):
        v = syms.get(n, set())
        return next(iter(v)) if len(v) == 1 else None
    blk = {a for a, d in inv.items() if d['kind'] == 'BLOCK'}
    for a in sorted(set(HIST) | {POSTENT} | blk):
        if a == RESET:
            b = img[a:a + 5]
            if b == bytes([0xEA]) + POSTENT.to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little'): states[a] = 'PASS reset EA F000:E05B'
            else: fails[a] = 'reset vector is not EA F000:E05B (bytes %s)' % b.hex()
            continue
        d = inv.get(a)
        if d is None: fails[a] = 'offset is not classified in entries.asm (bytes %s)' % img[a:a + 5].hex(); continue
        k, b = d['kind'], img[a:a + 5]
        if k == 'ENTRY':
            t = sym(d['name'])
            if t is None: fails[a] = 'handler symbol %s missing or ambiguous in the symbol map' % d['name']
            elif b[0] != 0xE9: fails[a] = 'no E9 (bytes %s)' % b.hex()
            elif (a + 3 + int.from_bytes(b[1:3], 'little')) & 0xFFFF != t: fails[a] = 'E9 to %04X but handler %s is %04X' % ((a + 3 + int.from_bytes(b[1:3], 'little')) & 0xFFFF, d['name'], t)
            elif d['label'] and sym(d['label']) != a: fails[a] = 'label %s is at %s, not here' % (d['label'], syms.get(d['label']))
            else: states[a] = 'PASS entry %s%s' % (d['name'], ' (label %s)' % d['label'] if d['label'] else '')
        elif k == 'TABLE':
            t = sym(d['name'])
            if t != a: fails[a] = 'table %s is at %s, not here (bytes here %s)' % (d['name'], '%04X' % t if t is not None else 'missing', b.hex())
            else: states[a] = 'PASS table %s' % d['name']
        elif k == 'IRET':
            if b[0] != 0xCF: fails[a] = 'not CF (IRET): bytes %s' % b.hex()
            else: states[a] = 'PASS IRET'
        elif k == 'BLOCK':
            t, e = sym(d['name']), sym(d['name'] + '_end')
            if t is None and e is None:
                if img[a:a + 16] != b'\xff' * 16: fails[a] = 'no block %s in this build, but the address is not in FFh fill (bytes %s)' % (d['name'], img[a:a + 8].hex())
                else: states[a] = 'PASS no block %s in this build (FFh)' % d['name']
            elif t != a or e is None or not a < e <= d.get('limit', 0): fails[a] = 'block %s is %s to %s, declared %04X, limit %04X' % (d['name'], t, e, a, d.get('limit', 0))
            else: states[a] = 'PASS block %s, %d of %d bytes' % (d['name'], e - a, d['limit'] - a)
        elif k == 'DEVIATION':
            own = [e['name'] for s, e in inv.items() if e['kind'] == 'BLOCK' and s < a < e.get('limit', 0) and sym(e['name']) == s and a < (sym(e['name'] + '_end') or 0) <= e['limit']]
            if own: states[a] = 'PASS deviation, inside the declared block %s (D434)' % own[0]          # 0.95: a recorded IBM address where Atlas has no table; the gap was offered with it
            elif img[a:a + 16] != b'\xff' * 16: fails[a] = 'deviation address is not in FFh fill (bytes %s)' % img[a:a + 8].hex()
            else: states[a] = 'PASS deviation (FFh): %s' % (d['reason'] or '')[:60]
        else: fails[a] = 'unknown kind %s' % k
    # ---- the region rule
    items = sorted(a for a, d in inv.items() if d['kind'] != 'DEVIATION' and a >= POSTENT)
    span = {}
    for i, a in enumerate(items):
        k = inv[a]['kind']
        if k == 'BLOCK': span[a] = (sym(inv[a]['name'] + '_end') or a) - a if a in states else 0; continue
        span[a] = 3 if k == 'ENTRY' else 1 if k == 'IRET' else ((items[i + 1] if i + 1 < len(items) else RESET) - a)
    ok = bytearray(0x10000)
    for a, n in span.items(): ok[a:a + n] = b'\x01' * n
    ok[RESET:0x10000] = b'\x01' * 16
    for p in pads: ok[p] = 1
    bad = [o for o in range(POSTENT, 0x10000) if img[o] != 0xFF and not ok[o]]
    badsym = sorted('%s@%04X' % (n, v) for n, vs in syms.items() for v in vs if POSTENT <= v < 0x10000 and v not in inv and not any(a <= v <= a + span[a] for a in blk if span[a])) if region_syms else []
    if bad or badsym:
        fails[REGION] = '%d non-FFh bytes of E05B-FFFF outside every item (first %s)%s' % (len(bad), ' '.join('%04X' % o for o in bad[:6]), '; symbols off the inventory: ' + ' '.join(badsym[:6]) if badsym else '')
    else: states[REGION] = 'PASS region E05B-FFFF holds only inventory items and FFh'
    return fails, states


tally = collections.Counter()
def good(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:500])


def fmt(k): return 'REGION' if k == REGION else 'IMAGE' if k < 0 else '%04X' % k


def red(name, fails, want):
    got = sorted(fails)
    ok = got == sorted(want)
    tally['RED-CAUGHT' if ok else 'RED-MISSED'] += 1
    print('PASS RED' if ok else 'FAIL RED', name, '| fails at', ' '.join(fmt(k) for k in got) or 'NONE', '| wanted', ' '.join(fmt(w) for w in sorted(want)))
    for k in got[:4]: print('       ', fmt(k), fails[k][:160])


def cnr(name, why):
    tally['COULD-NOT-RUN'] += 1
    print('COULD-NOT-RUN', name, '|', why)


def cfg_of(board, root=ROOT): return json.loads((root / 'boards' / board / 'board.json').read_text())


def pads_of(board, root=ROOT):
    return tuple(p for p, q in relcheck.LANE_PADS if p >= 0x8000) if cfg_of(board, root).get('balance') == 'lanes' else ()


def run_build(board, defs='', root=ROOT):
    env = dict(os.environ, ATLAS_BUILD_DATE='2026-10-12')
    for k in ('ATLAS_NASM_DEFS', 'MKBUILD_BUG', 'ATLAS_STAMP_PLAIN'): env.pop(k, None)
    if defs: env['ATLAS_NASM_DEFS'] = defs
    return subprocess.run([sys.executable, str(root / 'tools' / 'build.py'), 'boards/' + board], env=env, capture_output=True, text=True, cwd=root)


def build_board(board, root=ROOT):
    nasm = toolpaths.nasm()
    if not pathlib.Path(nasm).is_file(): return None, 'NASM not found at %s' % nasm
    cfg = cfg_of(board, root)
    out = {}
    for tag, defs in (('plain', ''), ('symmap', '-DSYMMAP')):
        r = run_build(board, defs, root)
        if r.returncode: return None, 'build %s %s failed: %s' % (board, tag, (r.stdout + r.stderr)[-300:])
        out[tag] = (root / 'build' / cfg['name'] / cfg['output']).read_bytes()
    syms = symbols_of((root / 'build' / cfg['name'] / 'symbols.map').read_text())
    return (out['plain'], out['symmap'], syms), ''


def imm_after(img, pat):
    """every imm16 that follows the byte pattern pat in the image"""
    return [int.from_bytes(img[m.end():m.end() + 2], 'little') for m in re.finditer(re.escape(pat), img)]


def service_checks(board, img, syms):
    """L0-R5 static half: the stores and the compare that hand out the fixed tables (immediates read from the image)"""
    res = {}
    for nm, pat, want in (('INT 1Eh default store  mov word [es:0078h], imm', b'\x26\xc7\x06\x78\x00', 0xEFC7),
                          ('fd_init still-default compare  cmp word [es:0078h], imm', b'\x26\x81\x3e\x78\x00', 0xEFC7),
                          ('INT 1Dh store  mov word [es:0074h], imm', b'\x26\xc7\x06\x74\x00', 0xF0A4)):
        v = imm_after(img, pat)
        res[nm] = bool(v) and all(x == want for x in v)
        good('R5s %s %s: every immediate is %04X (%s)' % (board, nm, want, ' '.join('%04X' % x for x in v) or 'NONE FOUND'), res[nm])
    return res


def c0_check(board, defs=()):
    """L0-R5 dynamic half: POST in Unicorn, then INT 15h AX=C000h -> (es, bx, ok) or None if the emulation could not run"""
    try:
        import harness
        from unicorn.x86_const import UC_X86_REG_ES
    except Exception as e:
        return None, 'harness / unicorn not importable: %s' % e
    try:
        img, syms = harness.build(defs, board=board)
        m = harness.Machine(img, syms, harness.cmos_default(), ram_kb=640)
        cs, ip = m.boot(0xF0000 + syms['post_setup_hook'])
        if (cs, ip) != (0xF000, syms['post_setup_hook']): return None, 'POST did not reach post_setup_hook (%04X:%04X)' % (cs, ip)
        r = m.int(0x15, ax=0xC000)
        es = m.uc.reg_read(UC_X86_REG_ES)
        t = m.mem((es << 4) + r['bx'], 10)
        return (es, r['bx'], t), ''
    except SystemExit as e:
        return None, 'build failed: %s' % str(e)[-300:]
    except Exception as e:
        return None, 'emulation error: %r' % e


def export_tree(rev):
    d = tempfile.mkdtemp(prefix='l0e-')
    tar = subprocess.run(['git', 'archive', rev], cwd=str(ROOT), capture_output=True, check=True).stdout
    tarfile.open(fileobj=io.BytesIO(tar)).extractall(d)
    return pathlib.Path(d)


def r03_cli(parsed, image=None):
    cmd = [sys.executable, str(ROOT / 'tools' / 'serial' / 'rs232-suite.py'), '--r03-parsed', str(parsed)] + (['--rom-image', str(image)] if image else [])
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    return r.returncode, (r.stdout + r.stderr).strip()


if __name__ == '__main__':
    etext = (ROOT / 'src/core/entries.asm').read_text()
    inv, iprob = fixedmap.inventory(etext)
    cprob = fixedmap.contract_problems(inv)
    good('E0 inventory derived from entries.asm (%d lines: %s) matches the L0 contract (%d addresses) in both directions, and the contract covers the plan V1 list plus E05B'
         % (len(inv), ' '.join('%s %d' % (k, sum(1 for d in inv.values() if d['kind'] == k)) for k in ('ENTRY', 'TABLE', 'IRET', 'DEVIATION')), len(fixedmap.CONTRACT)),
         not iprob and not cprob and set(fixedmap.CONTRACT) | {RESET} == set(HIST) | {POSTENT}, '; '.join(iprob + cprob)[:500])
    cinv = {a: dict(kind=k, name=n, label='reset_entry' if a == POSTENT else None, reason='(contract)') for a, (k, n) in fixedmap.CONTRACT.items()}   # the contract's own inventory, for images built before L0
    imgs = {}
    for board in ('pb686', '86box-neat'):
        res, why = build_board(board)
        if res is None: cnr('E1 %s built image' % board, why); continue
        plain, symmap, syms = res
        good('E1 %s: the -DSYMMAP image is byte-identical to the plain development image (so the symbol map describes the image judged)' % board, plain == symmap, 'plain=%d symmap=%d bytes' % (len(plain), len(symmap)))
        fails, states = judge(plain, syms, inv, pads_of(board))
        NADDR = set(HIST) | {POSTENT} | set(fixedmap.BLOCKS)
        npass = sum(1 for v in states.values() if v.startswith('PASS'))
        good('E2 %s built image: every inventory address and the region rule PASS (%d PASS, %d FAIL of %d)' % (board, npass, len(fails), len(NADDR) + 1), not fails, {fmt(k): v for k, v in fails.items()})
        for a in sorted(NADDR) + [REGION]: print('       %s %s %s' % (board, fmt(a), states.get(a) or 'FAIL ' + fails.get(a, '')))
        lp = ROOT / 'build' / cfg_of(board)['name'] / 'listing.txt'
        if lp.is_file():
            names = wanted_names({a: d for a, d in inv.items() if d['kind'] != 'BLOCK' or syms.get(d['name'])})
            lst = symbols_from_listing(lp.read_text(errors='replace'), names)
            dis = sorted(n for n in lst if syms.get(n) != lst[n])
            good('E4 %s: inventory symbol addresses from the symbol map equal those from the build own listing.txt (a second, differently shaped measurement; %d of %d symbols)' % (board, len(lst), len(names)), not dis and len(lst) == len(names), 'disagree: %s; missing: %s' % (dis, sorted(names - set(lst))))
        else: cnr('E4 %s listing cross-check' % board, 'no %s' % lp)
        service_checks(board, plain, syms)
        imgs[board] = (plain, syms)
    # ---- L0-R5 dynamic: INT 15h C0h after POST, both boards
    for board in ('pb686', '86box-neat'):
        r, why = c0_check(board)
        if r is None: cnr('R5d %s INT 15h C0h' % board, why); continue
        es, bx, t = r
        good('R5d %s: INT 15h AX=C000h after POST returns ES:BX = F000:E6F5 and the table there starts 08 00 FC (got %04X:%04X %s)' % (board, es, bx, t.hex()), (es, bx) == (0xF000, 0xE6F5) and t[:3] == b'\x08\x00\xfc')
    # ---- the burned M14 images and the pre-L0 tree as RED fixtures: judged by the L0 CONTRACT inventory, handlers from each image's own listing / symbol map
    m14_pb, m14_neat, m14_tmp = m14_dirs()
    for tag, d, f, pads in (('R1 burned M14 pb686 (db6be01)', m14_pb, 'ATLAS286-PB686-CANDIDATE-NOT-BURNED-COMBINED.BIN', pads_of('pb686')), ('R2 M14 86box-neat (AMIC206.BIN)', m14_neat, 'AMIC206.BIN', ())):
        if not (d / f).is_file() or not (d / 'listing.txt').is_file(): cnr(tag, 'missing %s or its listing.txt%s' % (d / f, ''.join('; ' + w for w in M14_WHY))); continue
        lst = symbols_from_listing((d / 'listing.txt').read_text(errors='replace'), wanted_names(cinv))
        red(tag + ': must FAIL at every address L0 changes and at the region rule', judge((d / f).read_bytes(), lst, cinv, pads, region_syms=False)[0], EXPECT_OLD_LAYOUT)
    if m14_tmp: shutil.rmtree(m14_tmp, True)
    try:
        t = export_tree(PRE_L0)
        r = run_build('pb686', '-DSYMMAP', t)
        if r.returncode: cnr('R2b pre-L0 tree %s' % PRE_L0, 'build failed: %s' % (r.stdout + r.stderr)[-200:])
        else:
            cf = cfg_of('pb686', t)
            oimg = (t / 'build' / cf['name'] / cf['output']).read_bytes(); osyms = symbols_of((t / 'build' / cf['name'] / 'symbols.map').read_text())
            red('R2b the pre-L0 tree (%s, A1 and B3 in, M14 layout) built from a git export: same failures' % PRE_L0, judge(oimg, osyms, cinv, pads_of('pb686'))[0], EXPECT_OLD_LAYOUT)
        shutil.rmtree(t, True)
    except Exception as e: cnr('R2b pre-L0 tree %s' % PRE_L0, repr(e))
    # ---- mutations of the candidate (pb686), each against the same judge
    if 'pb686' in imgs:
        img, syms = imgs['pb686']; P = pads_of('pb686')
        def mut(at, v):
            b = bytearray(img); b[at:at + len(v)] = v
            return bytes(b)
        red('R3 FFh fill at F065 (the M9d hang; the old R03 caught this one)', judge(mut(0xF065, b'\xff\xff\xff'), syms, inv, P)[0], [0xF065])
        t16 = (int.from_bytes(img[0xEC5A:0xEC5C], 'little') + 1) & 0xFFFF
        red('R4 EC59 E9 target one byte off', judge(mut(0xEC5A, t16.to_bytes(2, 'little')), syms, inv, P)[0], [0xEC59])
        red('R5 E739 holds `03 30 FF` (R03 accepted this kind)', judge(mut(0xE739, bytes([0x03, 0x30, 0xFF])), syms, inv, P)[0], [0xE739])
        red('R6 FFF0 reset vector with a wrong target', judge(mut(0xFFF1, b'\x5c\xe0'), syms, inv, P)[0], [0xFFF0])
        red('R7 an unclassified offset: E2C3 dropped from the inventory', judge(img, syms, {a: d for a, d in inv.items() if a != 0xE2C3}, P)[0], [0xE2C3, REGION])
        s2 = dict(syms); s2['cfg_table'] = {0x1234}
        red('R8 TABLE label not at its address (cfg_table elsewhere)', judge(img, s2, inv, P)[0], [0xE6F5])
        red('R9 empty inventory is a refusal', judge(img, syms, {}, P)[0], [-1])
        # D144/D146 (M17 B2-04, D143 T-08, D154-2 4a): fixture invalidated by an intentional contract change; semantic assertion retained; no acceptance threshold relaxed.
        # FF54 is now ENTRY int05 (a 3-byte near JMP over FF54-FF56), so the mutation's third byte at FF55 lands inside an item and no longer shows as stray code (REGION);
        # FF53 and FF54 are still both named. Under the M16 form (FF54 an IRET) FF55 is outside every item and REGION is still wanted, as before.
        red('R10 FF53 back to a 3-byte near JMP (FF54 mid-instruction, the pre-L0 bytes)', judge(mut(0xFF53, b'\xe9\x06\xe9'), syms, inv, P)[0],
            [0xFF53, 0xFF54] + ([] if inv.get(0xFF54, {}).get('kind') == 'ENTRY' else [REGION]))
        red('R11 a deviation address holding code (90h at E401)', judge(mut(0xE401, b'\x90'), syms, inv, P)[0], [0xE401, REGION])
        red('R12 one code byte in the fixed region outside every item (90h at E100)', judge(mut(0xE100, b'\x90'), syms, inv, P)[0], [REGION])
        s3 = dict(syms); s3['stray'] = {0xE100}
        red('R13 a symbol in the fixed region off the inventory', judge(img, s3, inv, P)[0], [REGION])
        # ---- R03 (tools/serial/rs232-suite.py), driven both ways
        boots = sorted(M14_BOOTS.glob('suite-boot*/*/parsed.json')) if M14_BOOTS.is_dir() else []
        if not boots: cnr('R03-red M14 bench boots', 'no parsed.json under %s' % M14_BOOTS)
        for p in boots:
            old = [c for c in json.loads(p.read_text()).get('checks', []) if c.get('id') == 'R03']
            rc, out = r03_cli(p)
            want = all(('%04X' % a) in out for a in (0xE6F2, 0xE739, 0xE82E, 0xE987, 0xFF53))
            c = rc == 1 and out.startswith('R03 FAIL') and want
            tally['RED-CAUGHT' if c else 'RED-MISSED'] += 1
            print('PASS RED' if c else 'FAIL RED', 'R03 on the M14 bench boot %s (the old R03 said %s): must FAIL at E6F2 E739 E82E E987 FF53' % (p.parent.parent.name, old[0]['status'] if old else '?'), '| exit', rc, '|', out[:300])
        tmp = pathlib.Path(tempfile.mkdtemp(prefix='l0r03-'))
        sess = {'monitor': {'stub_%04x' % a: {'id': 'stub_%04x' % a, 'ok': True, 'data_hex': img[a:a + 3].hex()} for a in fixedmap.r03_stubs(inv)}}
        (tmp / 'parsed.json').write_text(json.dumps(sess)); (tmp / 'img.bin').write_bytes(img); (tmp / 'bad.bin').write_bytes(mut(0xE6F3, bytes([img[0xE6F3] ^ 1])))
        rc, out = r03_cli(tmp / 'parsed.json'); good('R03g a session made from the L0 pb686 image bytes PASSes the tightened R03', rc == 0 and out.startswith('R03 PASS'), out[:300])
        rc, out = r03_cli(tmp / 'parsed.json', tmp / 'img.bin'); good('R03g the same with --rom-image (dumps equal the image) PASSes', rc == 0 and out.startswith('R03 PASS'), out[:300])
        rc, out = r03_cli(tmp / 'parsed.json', tmp / 'bad.bin'); c = rc == 1 and 'E6F2' in out
        tally['RED-CAUGHT' if c else 'RED-MISSED'] += 1; print('PASS RED' if c else 'FAIL RED', 'R03 with an image one byte different at E6F3 FAILs', '| exit', rc, '|', out[:200])
        del sess['monitor']['stub_e6f2']; (tmp / 'parsed.json').write_text(json.dumps(sess))
        rc, out = r03_cli(tmp / 'parsed.json'); good('R03c a session with one stub dump missing is COULD-NOT-RUN (exit 2), never PASS', rc == 2 and out.startswith('R03 COULD-NOT-RUN'), out[:200])
        shutil.rmtree(tmp, True)
    # ---- 0.95 (D434): declared blocks, on the board that has them
    if '86box-neat' in imgs:
        img, syms = imgs['86box-neat']
        good('B0 the blocks of entries.asm are in this image (an empty population is no proof): %s' % ' '.join('%04X %s' % (a, n) for a, (_, n) in sorted(fixedmap.BLOCKS.items())),
             fixedmap.BLOCKS and all(syms.get(n) == {a} for a, (_, n) in fixedmap.BLOCKS.items()))
        for a, (lim, n) in sorted(fixedmap.BLOCKS.items()):
            e = next(iter(syms[n + '_end']))
            dev = [d for d, x in inv.items() if x['kind'] == 'DEVIATION' and a < d < e]         # no longer covered when the block is not what it says
            if e < lim: red('R17 %s: one byte just behind the block' % n, judge(img[:e] + b'\x90' + img[e + 1:], syms, inv)[0], [REGION])
            red('R18 %s: its label elsewhere' % n, judge(img, dict(syms, **{n: {a + 1}}), inv)[0], [a, REGION] + dev)
            red('R19 %s: its end past the limit' % n, judge(img, dict(syms, **{n + '_end': {lim + 1}}), inv)[0], [a, REGION] + dev)
            red('R20 %s: not declared' % n, judge(img, syms, {k: d for k, d in inv.items() if k != a})[0], ([a] if a in HIST else []) + [REGION] + dev)
        # R21: every gap may belong to a block here, so one is emptied: a block that covers no recorded address, its bytes FFh, not declared, no label
        for a, (lim, n) in sorted(fixedmap.BLOCKS.items()):
            if a not in HIST and not any(d != a and a <= d < lim for d in inv): break
        else: a = None
        good('R21 needs a block that covers no recorded address', a is not None, a and '%04X %s' % (a, n))
        if a is not None:
            e = next(iter(syms[n + '_end']))
            img1 = img[:a] + b'\xff' * (e - a) + img[e:]; inv1 = {k: d for k, d in inv.items() if k != a}; syms1 = {k: v for k, v in syms.items() if k not in (n, n + '_end') and not any(a <= x < e for x in v)}
            f1 = judge(img1, syms1, inv1)[0]
            good('R21 the image with %s empty and not declared is clean' % n, not f1, f1)
            red('R21 a byte in a gap with no block (90h at %04X)' % (a + 8), judge(img1[:a + 8] + b'\x90' + img1[a + 9:], syms1, inv1)[0], [REGION])
        _, p = fixedmap.inventory((ROOT / 'src/core/entries.asm').read_text() + '\n        BLOCK 0xFFE0, 0xFFF0, nosuch\n')
        good('R22 a block outside the offered gaps is refused', len(p) == 1 and 'FFE0' in p[0], p)
        # R24/R25: the block after FF57h ends below FFD9h; FFD9h-FFEFh stays closed
        _, p = fixedmap.inventory((ROOT / 'src/core/entries.asm').read_text().replace('BLOCK 0xFF57, 0xFFD9,', 'BLOCK 0xFF57, 0xFFDA,'))
        good('R24 a block that reaches FFD9h is refused', len(p) == 1 and 'FF57-FFDA' in p[0], p)
        r = run_build('86box-neat', '-DBUG_ALARM_GROW'); out = r.stdout + r.stderr
        good('R24b a block one byte too long stops the build', r.returncode != 0 and 'GAP: the block alarm_rtc ' in out, (re.findall('.*GAP:.*', out) or [out[-160:]])[0])
        e = next(iter(syms['alarm_rtc_end']))
        for at in (max(e, 0xFFD0), 0xFFD8):
            red('R25 a byte no block declares (90h at %04X, inside FF57h-FFD8h)' % at, judge(img[:at] + b'\x90' + img[at + 1:], syms, inv)[0], [REGION])
        red('R25b a byte in the closed area (90h at FFD9)', judge(img[:0xFFD9] + b'\x90' + img[0xFFDA:], syms, inv)[0], [REGION])
        r = run_build('86box-neat', '-DBUG_GAP_GROW'); out = r.stdout + r.stderr
        good('R23 a block one byte too long stops the build, both blocks of the fixture', r.returncode != 0 and all('GAP: the block %s ' % n in out for n in ('hd_types', 'part_geo')), (re.findall('.*GAP:.*', out) or [out[-160:]])[:2])
        r = run_build('86box-neat', '-DBUG_SH_GROW'); out = r.stdout + r.stderr
        good('R23b a block one byte too long stops the build', r.returncode != 0 and 'GAP: the block shadow_a' in out, (re.findall('.*GAP:.*', out) or [out[-160:]])[0])
        run_build('86box-neat')
    # ---- L0-R5 RED: the stale configuration table
    r, why = c0_check('86box-neat', ('-DBUG_L0_CFG_STALE',))
    if r is None: cnr('R16 -DBUG_L0_CFG_STALE', why)
    else:
        c = (r[0], r[1]) != (0xF000, 0xE6F5)
        tally['RED-CAUGHT' if c else 'RED-MISSED'] += 1
        print('PASS RED' if c else 'FAIL RED', 'R16 -DBUG_L0_CFG_STALE: INT 15h C0h hands out a copy that is not F000:E6F5 (got %04X:%04X)' % (r[0], r[1]))
    # ---- L0-R1: the build error, both boards (these builds fail and remove the final-named images, so the plain images are rebuilt afterwards)
    for board in ('pb686', '86box-neat'):
        for d, what in (('-DBUG_L0_GROW', 'one byte after bauddiv, before E739'), ('-DBUG_L0_BIGPOST', 'the POST body grown past E05B')):
            r = run_build(board, d)
            out = r.stdout + r.stderr
            c = r.returncode != 0 and 'L0:' in out
            tally['RED-CAUGHT' if c else 'RED-MISSED'] += 1
            print('PASS RED' if c else 'FAIL RED', 'R14/R15 %s %s (%s): the build must FAIL with the L0 error' % (board, d, what), '| exit', r.returncode, '|', (re.findall(r'.*L0:.*', out) or [out[-160:]])[0][:200])
        run_build(board)
    print('PASS %d FAIL %d RED-CAUGHT %d RED-MISSED %d COULD-NOT-RUN %d' % (tally['PASS'], tally['FAIL'], tally['RED-CAUGHT'], tally['RED-MISSED'], tally['COULD-NOT-RUN']))
    sys.exit(1 if tally['FAIL'] or tally['RED-MISSED'] else (2 if tally['COULD-NOT-RUN'] else 0))
