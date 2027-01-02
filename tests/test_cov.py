# SPDX-License-Identifier: MIT
"""M17 T2-2 (D121, plan Datum RESEARCH/ATLAS286-TEST-PRACTICE-CHANGES-2026-10-21.md): execution coverage of the F000 ROM under Unicorn.  Evidence label U.

    python tests/test_cov.py                       the S0 suite: the hook and the entry-list checks below, both boards, each driven RED
    python tests/test_cov.py --s0 [--workers N]    the coverage REPORT: every S0 suite (tools/m16_test.py premerge) with ATLAS_COV set, merged and mapped to
                                                   symbols.map, written to results/coverage/<commit>.md.  Long (about 2.5x a premerge); premerge-only, never fast.
    python tests/test_cov.py --s0 --workers 1 --max-seconds 100   a PARTIAL S0 (the suites recorded at <= 100 s); the report says so
    python tests/test_cov.py --report DIR [--note TEXT]         merge an existing ATLAS_COV directory into the report (no run)
    python tests/test_cov.py --candidate-keys                   print the candidate image key per board (C6 runs it in a scratch clone)

The report is NOT a gate (D121 T2-2: the unreached error-path list is a ticket list until it is triaged).  This suite's own checks are ordinary checks:
  C1  population: entries.asm declares ENTRY lines, and every ENTRY handler but the POST body has a vector in vec_table (src/core/svc.asm VEC lines)
  C2  the hook records POST: the reset stub E05B and `entry` are among the executed blocks, and the block count is not trivial         RED: no hook attached
  C3  every INT handler of the F000 entry list runs when its INT is issued through the IVT POST left (one call per handler)        RED: one vector re-pointed at dummy_int
  C4  every fixed stub F000:xxxx of the list runs when called far (PUSHF + CALL FAR), and lands in its handler                    RED: the highest stub's JMP re-aimed at dummy_int
  C5  the report generator maps the scenario: one entry row per ENTRY line, a headline, and no handler marked NO after C3/C4         RED: a block set with the handlers removed
  C6  the report's candidate is the image the S0 suites built: in a scratch clone with an uncommitted tools/ file, candidates() gives, per board, the image
      a premerge working copy (a clone at tools/treesnap.py's snapshot) builds                RED: that clone's own build (stamp `<commit>+`) differs from it
      (2026-10-22: the c7f0345 report built its candidate in the live, dirty tree, matched no coverage file and had no headline)
Every expectation is derived from the built image, its symbol map and the source lines; none is typed.  Exit 1 on a FAIL (or a RED not caught), 2 on COULD-NOT-RUN only."""
import sys, os, re, json, time, pathlib, subprocess, collections, tempfile, shutil
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests')); sys.path.insert(0, str(ROOT / 'tools'))
from harness import *
from memmodel import B1M, cmos_b1
import cov, fixedmap

BOARDS = ('pb686', '86box-neat')
tally = collections.Counter()
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:400])
def red(name, failed, msg=''):
    """a RED fixture must make the named check fail"""
    tally['PASS' if failed else 'FAIL'] += 1
    print('PASS RED' if failed else 'FAIL RED NOT CAUGHT', name, '|', str(msg)[:400])
def cnr(name, why):
    tally['CNR'] += 1
    print('COULD-NOT-RUN', name, '|', why)


def vec_of_handlers(text=None):
    """handler -> INT number from the VEC lines of src (vec_table)"""
    if text is None: text = '\n'.join(p.read_text(errors='replace') for p in sorted((ROOT / 'src').rglob('*.asm')))
    return {h: int(n, 16) for n, h in re.findall(r'(?m)^\s*VEC\s+0x([0-9A-Fa-f]+)\s*,\s*(\w+)', text)}


ARGS = {0x10: dict(ax=0x0F00), 0x13: dict(ax=0x0100), 0x14: dict(ax=0x0300), 0x15: dict(ax=0xC000), 0x16: dict(ax=0x0100), 0x17: dict(ax=0x0200), 0x1A: dict(ax=0x0000)}
LIMIT = {0x19: 400_000}


class Rec:
    """a per-call block log next to the coverage sink (cov_attach): which blocks ONE call executed"""
    def __init__(self, m):
        self.cur = []
        m.uc.hook_add(UC_HOOK_BLOCK, lambda uc, a, sz, ud: self.cur.append(a - 0xF0000), None, 0xF0000, 0xFFFFF)


def posted(board, defs=(), hook=True):
    img, syms = build(tuple(defs), board=board)
    m = B1M(img, syms, cmos_b1(), ram_kb=1280)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], b'\xC3')
    m.add_card(0x3D4)
    sink = {}
    d = cov_attach(m, img, sink) if hook else {'blocks': set()}
    rec = Rec(m)
    cs, ip = m.boot(0xF0000 + syms['int19'], max_insn=150_000_000, max_resets=40)
    m.reached = (cs, ip) == (0xF000, syms['int19'])
    return m, img, syms, d, rec


def far_call(m, addr, ax=0, max_insn=2_000_000):
    """PUSHF + CALL FAR F000:addr (the way a VGA BIOS chains to F065): an IRET frame back to the harness stub"""
    uc = m.uc
    for r, v in ((UC_X86_REG_AX, ax), (UC_X86_REG_BX, 0), (UC_X86_REG_CX, 0), (UC_X86_REG_DX, 0), (UC_X86_REG_ES, 0), (UC_X86_REG_DS, 0x40),
                 (UC_X86_REG_SS, 0x30), (UC_X86_REG_SP, 0x100 - 6), (UC_X86_REG_SI, 0), (UC_X86_REG_DI, 0)):
        uc.reg_write(r, v)
    uc.mem_write(0x300 + 0x100 - 6, m.stub.to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little') + (0x0002).to_bytes(2, 'little'))
    uc.reg_write(UC_X86_REG_CS, 0xF000)
    uc.emu_start(0xF0000 + addr, 0xF0000 + m.stub, 0, max_insn)


def issue(m, rec, n, how, addr=None):
    """one INT n (through the IVT) or one far call to the fixed stub; -> the F000 offsets of the blocks it ran"""
    rec.cur = []
    if n == 0x09: m.scan_q = [0x9E]                       # IRQ1 with a break code waiting (harmless: no key enters the buffer)
    try:
        if how == 'ivt': m.int(n, max_insn=LIMIT.get(n, 2_000_000), **ARGS.get(n, {}))
        else: far_call(m, addr, max_insn=LIMIT.get(n, 2_000_000), **ARGS.get(n, {}))
    except UcError as e:
        pass                                              # a handler that ends in a fault still ran; the check is about entry, not the result
    return set(rec.cur)


def c2_ok(blocks, syms):
    return 0xE05B in cov.starts(blocks) and syms['entry'] in cov.covered(blocks) and len(blocks) > 300


def entry_list(inv):
    return [(a, d['name']) for a, d in sorted(inv.items()) if d['kind'] == 'ENTRY']


def c3_rows(m, syms, rec, ents, vec):
    """-> {handler: ran?} for INT n through the IVT (19h last: it does not return)"""
    out = {}
    for a, h in sorted(ents, key=lambda t: (vec.get(t[1]) == 0x19, t[0])):
        if h == 'entry': continue
        ran = issue(m, rec, vec[h], 'ivt')
        out[h] = syms[h] in ran
    return out


def c4_rows(m, syms, rec, ents, vec, img):
    """-> {addr: (stub ran, handler ran)} for a far call to each fixed stub (19h last)"""
    out = {}
    for a, h in sorted(ents, key=lambda t: (vec.get(t[1]) == 0x19, t[0])):
        if h == 'entry': continue
        ran = issue(m, rec, vec[h], 'far', a)
        out[a] = (a in ran and img[a] == 0xE9, syms[h] in ran)
    return out


def suite():
    inv, prob = fixedmap.inventory()
    ents = entry_list(inv)
    vec = vec_of_handlers()
    miss = [h for _, h in ents if h != 'entry' and h not in vec]
    check('C1 population: %d ENTRY lines in src/core/entries.asm, %d VEC lines in src; every ENTRY handler but the POST body has a vector' % (len(ents), len(vec)),
          len(ents) >= 10 and not miss and not prob, 'missing: %s %s' % (miss, prob))
    e0, _ = fixedmap.inventory('; nothing here\n')
    red('C1-R empty entries.asm text: the population check refuses (empty population is a refusal)', not (len(entry_list(e0)) >= 10), '%d ENTRY lines' % len(entry_list(e0)))
    if not ents or miss: return
    for board in BOARDS:
        t0 = time.time()
        try:
            m, img, syms, d, rec = posted(board)
        except SystemExit as e:
            cnr('C2-C5 %s' % board, 'build failed: %s' % str(e)[-200:]); continue
        if not m.reached:
            cnr('C2-C5 %s' % board, 'POST did not reach INT 19h'); continue
        ok2 = c2_ok(d['blocks'], syms)
        check('C2 %s the hook records POST: %d distinct blocks; reset stub E05B and `entry` executed' % (board, len(d['blocks'])), ok2, '')
        r3 = c3_rows(m, syms, rec, ents, vec)
        bad3 = [h for h, ok in r3.items() if not ok]
        check('C3 %s every INT handler of the F000 entry list runs when its INT goes through the IVT POST left (%d handlers)' % (board, len(r3)), r3 and not bad3, 'not run: %s' % bad3)
        r4 = c4_rows(m, syms, rec, ents, vec, img)
        bad4 = ['%04X' % a for a, (s, h) in r4.items() if not (s and h)]
        check('C4 %s every fixed stub F000:xxxx runs on a far call and lands in its handler (%d stubs)' % (board, len(r4)), r4 and not bad4, 'failed: %s' % bad4)
        A = cov.analyse(img, cov.map_text(board), d['blocks'], inv)
        md = cov.report_md('selftest', time.strftime('%Y-%m-%d'), 'tests/test_cov.py', {board: (A, 'self', ['test_cov'])}, ['this suite\'s own scenario'])
        rows5 = [l for l in md.splitlines() if l.startswith('| F000:')]
        check('C5 %s the report maps the scenario: %d entry rows for %d ENTRY lines, no handler NO, headline present' % (board, len(rows5), len(ents)),
              len(rows5) == len(ents) and not any('**NO**' in l for l in rows5) and '## Headline' in md, cov.headline(board, A))
        print('INFO C5 %s %s (this scenario only; the S0 numbers are in results/coverage/)' % (board, cov.headline(board, A)))
        # ---- RED fixtures (first board only: the checks are board-independent code)
        if board == BOARDS[0]:
            m0, _i0, s0_, d0, _r0 = posted(board, hook=False)
            red('C2-R %s POST with no coverage hook attached: C2 fails on the empty block set' % board, not c2_ok(d0['blocks'], s0_), 'blocks=%d' % len(d0['blocks']))
            handlers = {syms[h] for _, h in ents}
            A5 = cov.analyse(img, cov.map_text(board), {b for b in d['blocks'] if not any(b[0] <= x < b[0] + b[1] for x in handlers)}, inv)
            md5 = cov.report_md('red', '-', '-', {board: (A5, 'red', [])}, [])
            red('C5-R %s blocks with the handlers removed: the report marks handlers NO' % board, any('**NO**' in l for l in md5.splitlines() if l.startswith('| F000:')), '')
            victim = min((h for _, h in ents if h != 'entry'), key=lambda h: vec[h])        # derived: the handler with the lowest INT number
            m2, img2, syms2, d2, rec2 = posted(board)
            n = vec[victim]
            m2.uc.mem_write(n * 4, syms2['dummy_int'].to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little'))
            r3r = c3_rows(m2, syms2, rec2, ents, vec)
            red('C3-R %s INT %02Xh re-pointed at dummy_int after POST: C3 names %s and only it' % (board, n, victim), [h for h, ok in r3r.items() if not ok] == [victim],
                'not run: %s' % [h for h, ok in r3r.items() if not ok])
            sa = max(a for a, h in ents if h != 'entry')                                  # derived: the highest fixed stub; its JMP re-aimed at dummy_int (a copy of the image in the emulator)
            rel = (syms2['dummy_int'] - (sa + 3)) & 0xFFFF
            m2.uc.mem_write(0xF0000 + sa, bytes([0xE9]) + rel.to_bytes(2, 'little'))
            r4r = c4_rows(m2, syms2, rec2, ents, vec, img2)
            badr = [a for a, (s, h) in r4r.items() if not (s and h)]
            red('C4-R %s the stub at F000:%04X re-aimed at dummy_int: C4 names that stub and only it' % (board, sa), badr == [sa], 'failed: %s' % ['%04X' % a for a in badr])
        print('INFO %s %.1f s' % (board, time.time() - t0))
    c6()


def _git_in(d, *a): return subprocess.run(['git', '-c', 'gc.auto=0', *a], cwd=str(d), capture_output=True, text=True, check=True).stdout.strip()

def _keys_built_in(d):
    """-> {board: key} of the no-define builds in the tree d, built the way a suite builds (tests/harness.py build)"""
    env = {k: v for k, v in os.environ.items() if k not in ('ATLAS_COV', 'ATLAS_NASM_DEFS', 'STUBTRACE')}
    code = ('import sys, hashlib; sys.path[:0] = ["tests", "tools"]; import harness\n'
            'for b in sys.argv[1:]: print("KEY", b, hashlib.sha1(bytes(harness.build((), board=b)[0])).hexdigest()[:16])')
    r = subprocess.run([sys.executable, '-c', code, *BOARDS], cwd=str(d), capture_output=True, text=True, env=env)
    return {l.split()[1]: l.split()[2] for l in r.stdout.splitlines() if l.startswith('KEY ')}

def c6():
    import treesnap
    base = pathlib.Path(tempfile.mkdtemp(prefix='cov-c6-'))
    try:
        a, b = base / 'a', base / 'b'
        _git_in(base, 'clone', '--shared', '-q', str(ROOT), str(a))
        _git_in(a, 'checkout', '-q', '--detach', treesnap.snapshot(ROOT)[0])   # this tree as it stands (an uncommitted test_cov.py edit is what is judged)
        (a / 'tools' / '_c6_uncommitted.txt').write_text('C6: an uncommitted file under tools/ makes the tree dirty for tools/build.py and tools/treesnap.py\n')
        snap, was = treesnap.snapshot(a)
        _git_in(base, 'clone', '--shared', '--no-checkout', '-q', str(a), str(b))
        _git_in(b, 'checkout', '-q', '--detach', snap)                       # what tools/m16_test.py make_workdir does for a premerge working copy
        env = {k: v for k, v in os.environ.items() if k not in ('ATLAS_COV', 'ATLAS_NASM_DEFS', 'STUBTRACE')}
        r = subprocess.run([sys.executable, str(a / 'tests' / 'test_cov.py'), '--candidate-keys'], cwd=str(a), capture_output=True, text=True, env=env)
        cand = {l.split()[1]: l.split()[2] for l in r.stdout.splitlines() if l.startswith('CANDIDATE ')}
        suites = _keys_built_in(b)
        own = _keys_built_in(a)
        if not was or len(suites) != len(BOARDS) or len(own) != len(BOARDS):
            cnr('C6', 'scratch clone not dirty (%s) or a build failed: suites %s own %s %s' % (was, suites, own, (r.stdout + r.stderr)[-200:])); return
        check('C6 the report candidate is the image a premerge working copy builds (dirty tree, snapshot %s)' % snap[:7], cand == suites, 'candidate %s suites %s' % (cand, suites))
        red('C6-R the dirty tree\'s own build (the c7f0345 report candidate) is not that image', all(own[x] != suites[x] for x in BOARDS), 'own %s suites %s' % (own, suites))
    finally:
        shutil.rmtree(base, ignore_errors=True)


# ------------------------------------------------------------------------------------------------ the S0 report
LOCK = pathlib.Path(os.environ.get('M16_HEAVY_LOCK', os.path.join(__import__('tempfile').gettempdir(), 'atlas286-heavy.lock')))

def git(*a): return subprocess.run(['git', *a], cwd=str(ROOT), capture_output=True, text=True).stdout.strip()


def candidates():
    """-> ({board: (image, symbols.map text, key)}, snapshot sha): the no-define image of each board, the one the S0 suites ran (key = the first 16 hex of its
    sha1, as in cov.load).  Built in a clone at tools/treesnap.py's snapshot of this tree, as a premerge working copy (tools/m16_test.py make_workdir) builds it:
    the stamp names the commit it was built from, plus `+` when src/, boards/ or tools/ is dirty, so on a dirty tree a build here is not the suites' image (C6;
    2026-10-22: the c7f0345 report built it here and had no headline).  A clean tree's snapshot is HEAD, and the same image."""
    import hashlib, treesnap, relcheck
    snap, _was = treesnap.snapshot(ROOT)
    base = pathlib.Path(tempfile.mkdtemp(prefix='cov-cand-'))
    try:
        wd = base / 'wd'
        _git_in(base, 'clone', '--shared', '--no-checkout', '-q', str(ROOT), str(wd))
        _git_in(wd, 'config', 'core.sparseCheckout', 'true')
        (wd / '.git' / 'info').mkdir(exist_ok=True)
        (wd / '.git' / 'info' / 'sparse-checkout').write_text('/*\n!/results/\n')
        _git_in(wd, 'checkout', '-q', '--detach', snap)
        keys = _keys_built_in(wd)
        out = {}
        for board in BOARDS:
            if board not in keys: raise SystemExit('candidates: the %s build in the snapshot clone failed' % board)
            cfg = json.loads((wd / 'boards' / board / 'board.json').read_text())
            img = (wd / 'build' / cfg['name'] / relcheck.output_name(cfg['output'], ())).read_bytes()
            assert hashlib.sha1(img).hexdigest()[:16] == keys[board]
            out[board] = (img, (wd / 'build' / cfg['name'] / 'symbols.map').read_text(), keys[board])
        return out, snap
    finally:
        shutil.rmtree(base, ignore_errors=True)


def write_report(covdir, scope_extra=(), cmd='python tests/test_cov.py --report'):
    agg, who, nfiles = cov.load(covdir)
    inv, _ = fixedmap.inventory()
    import relcheck; commit = relcheck.head7(ROOT)      # D248: the one stamp-width helper
    dirty = bool(git('status', '--porcelain', '--untracked-files=no'))
    per, other = {}, []
    cand, snap = candidates()
    for board in BOARDS:
        img, mtext, key = cand[board]
        if key not in agg: print('COULD-NOT-RUN report %s: no coverage file holds the candidate image %s' % (board, key)); continue
        suites = [s for s in who[key] if s != 'test_cov']
        blocks = set()
        for p in sorted(pathlib.Path(covdir).glob('*.json')):
            if p.stem.rsplit('-', 1)[0] == 'test_cov': continue      # the coverage suite's own far calls would mark every stub; S0 numbers exclude it
            doc = json.loads(p.read_text())
            if key in doc: blocks.update(tuple(b) for b in doc[key]['blocks'])
        per[board] = (cov.analyse(img, mtext, blocks, inv), key, suites)
    for k, v in agg.items():
        if not any(k == per[b][1] for b in per): other.append('%s (%s %s): %d blocks' % (k, v['board'], ' '.join(v['defs']) or 'no defs', len(v['blocks'])))
    scope = ['Commit `%s`%s; %d coverage files read from `%s`.' % (commit, ' (tree DIRTY)' if dirty else '', nfiles, covdir),
             'Candidate images built in a clone at the tools/treesnap.py snapshot `%s`, as the premerge working copies build them: %s.' % (snap[:7], ', '.join('%s %s' % (b, cand[b][2]) for b in BOARDS))] + list(scope_extra) + \
            ['%d other images (RED and fallback builds, counted apart): %s' % (len(other), '; '.join(other[:12]) + (' ...' if len(other) > 12 else ''))]
    md = cov.report_md(commit, time.strftime('%Y-%m-%d'), cmd, per, scope)
    out = ROOT / 'results' / 'coverage' / ('%s.md' % commit)
    out.parent.mkdir(parents=True, exist_ok=True); out.write_text(md, encoding='utf-8')
    for b, (A, key, s) in per.items(): print('INFO', cov.headline(b, A))
    print('report written:', out)
    return out


COV_TIMEOUT_SCALE = 3      # suites ran up to 5.7x slower under the hook (c7f0345 coverage run against the 872ac25 premerge, 4 workers each); the runner's timeout is
                           # max(900 s, 4x the recorded time), 3600 s or more for heavy and long suites, so 3x that leaves every suite of that run at least 3x headroom

def s0(workers, max_s=None):
    """max_s: only the suites whose recorded time (tools/m16_timings.json) is at most max_s seconds, plus suites with no record (a cheaper, PARTIAL S0; the report says so)"""
    only = None
    if max_s is not None:
        tim = json.loads((ROOT / 'tools' / 'm16_timings.json').read_text())
        only = sorted(p.stem for p in (ROOT / 'tests').glob('test_*.py') if p.stem != 'test_cov' and tim.get(p.stem, {}).get('seconds', 0) <= max_s)
    heavy = only is None or any(s in ('test_m12_storage', 'test_m12_storage2', 'test_m11b') for s in only)
    base = pathlib.Path(os.environ.get('ATLAS_COV_WORK') or tempfile.mkdtemp(prefix='cov-s0-'))
    covdir, outdir = base / 'cov', base / 'premerge'
    for p in (covdir, outdir): p.mkdir(parents=True, exist_ok=True)
    held = False
    if heavy and os.environ.get('M16_HEAVY_LOCK_HELD') != '1':
        t0 = time.time()
        while True:                                       # bounded: 60 s polls, 30 min
            try: os.mkdir(LOCK); held = True; break
            except FileExistsError:
                if time.time() - t0 > 1800: print('COULD-NOT-RUN --s0: heavy lock %s not obtained within 30 min' % LOCK); return 2
                time.sleep(60)
    env = dict(os.environ, ATLAS_COV=str(covdir), M16_HEAVY_LOCK_HELD='1')
    env.setdefault('M16_RUN_ROOT', str(base / 'run'))
    t = time.time()
    try:
        r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'm16_test.py'), 'premerge', '--workers', str(workers), '--out', str(outdir), '--timeout-scale', str(COV_TIMEOUT_SCALE)] +
                           (['--only', ','.join(only)] if only else []), cwd=str(ROOT), env=env)
    finally:
        if held:
            try: os.rmdir(LOCK)
            except OSError: pass
    wall = time.time() - t
    try: res = json.loads((outdir / 'results.json').read_text()); counts = res['counts']
    except Exception: counts = {}
    part = [] if only is None else ['**PARTIAL S0**: only the %d suites recorded at <= %d s in tools/m16_timings.json (%s). The long suites (storage, A1, B3, switch matrix, ...) are NOT in these numbers.' % (len(only), max_s, ', '.join(only))]
    write_report(covdir, ['S0 run: `tools/m16_test.py premerge --workers %d --timeout-scale %s` with ATLAS_COV set, exit %d, wall %.0f s, counts %s (a suite slower under the hook can still time out; its blocks up to then are lost).' % (workers, COV_TIMEOUT_SCALE, r.returncode, wall, counts)] + part,
                 cmd='python tests/test_cov.py --s0 --workers %d%s' % (workers, '' if max_s is None else ' --max-seconds %d' % max_s))
    return 0


if __name__ == '__main__':
    sys.stdout.reconfigure(line_buffering=True)
    a = sys.argv[1:]
    if a[:1] == ['--s0']:
        w = int(a[a.index('--workers') + 1]) if '--workers' in a else max(1, min(8, (os.cpu_count() or 2) - 1))
        ms = int(a[a.index('--max-seconds') + 1]) if '--max-seconds' in a else None
        sys.exit(s0(w, ms))
    if a[:1] == ['--candidate-keys']:
        for b, (_i, _m, k) in candidates()[0].items(): print('CANDIDATE', b, k)
        sys.exit(0)
    if a[:1] == ['--report']:
        note = [a[a.index('--note') + 1]] if '--note' in a else []
        write_report(a[1], note, cmd='python tests/test_cov.py --report ' + ' '.join(a[1:2] + (['--note', '"..."'] if note else []))); sys.exit(0)
    t = time.time()
    suite()
    print('\n==== test_cov: %d PASS, %d FAIL, %d COULD-NOT-RUN  (%.0f s)' % (tally['PASS'], tally['FAIL'], tally['CNR'], time.time() - t))
    sys.exit(1 if tally['FAIL'] else (2 if tally['CNR'] else 0))
