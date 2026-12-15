#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""D121 T1-4: the mutation scoreboard.  Every BUG_* and NO_* switch in src/ and boards/ is built as a RED image and handed to the Unicorn (S0) suites that claim it.
Tooling only: it changes no source, no suite and no board.  Unicorn only (deterministic); no 86Box, no hardware.

    python tools/mutscore.py --list                        the switch population, where each lives, and which suites claim it (runs nothing)
    python tools/mutscore.py                               score every switch not yet scored at this commit (resumable; UNSCORED ones are retried)
    python tools/mutscore.py --only BUG_A,NO_B [--jobs N]  score these switches only (--jobs above 1 only with --no-slot, on a quiet machine)
    python tools/mutscore.py --all-suites                  run every claiming suite even after a kill (default: cheapest first, stop at the first kill; recorded)
    python tools/mutscore.py --control-noop BUG_MUTSCORE_NOOP --s0-set test_m4,test_post
                                                           a switch that exists nowhere (the no-op control: it must land SURVIVED); --s0-set narrows the fallback set (recorded)

The population (derived, never typed):  every word matching (BUG|NO)_[A-Z0-9_]*[A-Z0-9] in a file under src/ or boards/, the same as
    grep -rhoE "\\b(BUG|NO)_[A-Z0-9_]*[A-Z0-9]\\b" src boards | sort -u
M15_NO_* / M14_NO_* fallback switches are not in it (they are fallbacks, scored by the smoke matrix, not mutants).  A name that no %ifdef / %ifndef / %elifdef / %elifndef /
%isdef() tests is kept and flagged directive=false: it is a dead switch candidate.

How a RED is applied.  The switch goes in NASMENV ("-D<switch> -MD <trace>"), which NASM 3.02 reads on every invocation, so every image the suite assembles is the mutant,
whatever the suite does with its command line.  (tools/smoke.py --red appends -D<switch> to each suite's argv instead; 59 of the 108 suites at 64656e4 (before tests/test_mutscore.py,
which builds nothing) never read their argv, so a define given that way is silently dropped for them: `grep -LE "argvdefs|sys\\.argv" tests/test_*.py | wc -l`.)  The -MD trace proves NASM saw NASMENV: a suite
run that assembled under the mutant leaves the trace file; a run that left none did not assemble under it.
Release-capable suites (D134, the owner, 2026-10-23: "Fix mutscore so it does not set NASMENV for any execution that may build or verify a release image"): a suite whose
text names tools/build.py and --release, or a tool that runs it so (release_capable(), printed and recorded per run), gets NO NASMENV, FULL or mutant, and no run ever
gets ATLAS_NASMENV_TESTMODE.  Its mutant is a source change instead: `%define <switch>` at the top of every board top, committed in mutscore's own working copy with
the base commit's dates (inject_mutant), so a release built there is an ordinary clean release of that source; the run counts as applied when the define is still in
place at the end (applied_ok).  For every switch such a suite judges, the boards are built both ways, each stamped <base>+ on one pinned date (tools/build.py
stamps the commit hash, so the committed mutant itself cannot be byte-compared), and the two must give the same images, else UNSCORED.  A suite the rule
misses meets the D124-F1 refusal under NASMENV: COULD-NOT-RUN flagged RELEASE-UNDER-NASMENV, never a kill.
Deliberate FAIL lines (D134): a suite's RED-build FAIL lines at exit 0 count as premerge counts them, from tools/smoke-baseline.json (expected_fail_counts()).
Which suites run (tier, recorded per switch):
    name       the suites (tests/test_*.py, plus the tests/ helpers they import) whose text names the switch as a whole word
    contract   plus the suites docs/matrix/contract.json lists for every row whose sources cite the switch's file
    s0         neither: the full S0 set (every tests/test_*.py except FALLBACK_EXCLUDE), or --s0-set if given
Before any mutant, every needed suite runs once on FULL (the baseline, same NASMENV with no define).  A suite whose FULL run left no NASM trace assembles nothing and cannot
judge a BIOS mutant: it is dropped from every switch (listed as static).  A suite whose FULL run did not PASS cannot judge either: its rows leave the switch UNSCORED.
Classes (classify(), driven both ways by tests/test_mutscore.py):
    BUILD-FAIL     the RED image did not build on some board (the suites are not run)
    KILLED         at least one judging suite prints its own FAIL verdict under the mutant (PASS on FULL, the mutant applied).  Only an assertion FAIL kills
                   (the owner, 2026-10-21): a timeout, a crash (a traceback or an exit with no FAIL line), COULD-NOT-RUN, a refused lock is not a kill (suite_verdict())
    SURVIVED       every judging suite ran under the mutant and PASSed; carries a SUGGESTED cause only (dead switch / test gap / possibly-equivalent-for-the-owner).
                   Claude never marks a mutant equivalent: that label is the owner's (D121 R5).
    UNSCORED       anything else: no judging suite, a suite TIMEOUT / CRASH / COULD-NOT-RUN, a FULL baseline that did not PASS, a run with no NASM trace.  Never counted
                   as SURVIVED or KILLED; listed under "rerun" (on a quiet machine) and retried by the next invocation at the same commit.
Output: results/mutscore/<commit>.json (written after every switch: an interrupted run resumes; a switch already KILLED, SURVIVED or BUILD-FAIL at the same commit is skipped unless --rescore)
and results/mutscore/<commit>.md.  <commit> carries -dirty when src/ boards/ tests/ or tools/ has uncommitted changes.
Isolation: each job has its own clone (tools/m16_test.make_workdir) under --work, its own TEMP and build/.  Heavy suites take the mkdir lock M16_HEAVY_LOCK (default: atlas286-heavy.lock in the temp folder)
(60 s polls, up to 30 min; not obtained = that run is COULD-NOT-RUN).  Run slots (estate CPU cap, 2026-10-21): before any build or suite the tool takes ONE slot
M16_SLOTS/s1..s4 (default: atlas286-m16/slots in the temp folder) (mkdir; 30 s polls, up to 30 min) and holds it for the whole invocation; MUTSCORE_SLOT_HELD=1 = the caller holds one.  Inside a slot --jobs is 1.
Exit: 0 done, 1 refused / usage, 2 some switch UNSCORED (or no slot)."""
import argparse, concurrent.futures as cf, datetime, hashlib, json, os, pathlib, re, shutil, subprocess, sys, threading, time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import relcheck      # D248: the one stamp-width helper
OUT = ROOT / 'results' / 'mutscore'
LOCK = pathlib.Path(os.environ.get('M16_HEAVY_LOCK', os.path.join(__import__('tempfile').gettempdir(), 'atlas286-heavy.lock')))
HEAVY = {'test_m12_storage', 'test_m12_storage2', 'test_m11b'}
FALLBACK_EXCLUDE = {'test_m16_identity': 'byte identity against a frozen record: it fails for any changed byte and says nothing about behaviour',
                    'test_mutscore': 'this tool\'s own selftest (fake suite results, no image)'}
PASS, FAIL, CNR, TIMEOUT, CRASH = 'PASS', 'FAIL', 'COULD-NOT-RUN', 'TIMEOUT', 'CRASH'
KILLED, SURVIVED, BUILDFAIL, UNSCORED = 'KILLED', 'SURVIVED', 'BUILD-FAIL', 'UNSCORED'
SCORED = (KILLED, SURVIVED, BUILDFAIL)
SLOTS = pathlib.Path(os.environ.get('M16_SLOTS', os.path.join(__import__('tempfile').gettempdir(), 'atlas286-m16', 'slots')))
NAME_RE = re.compile(r'(?<![A-Za-z0-9_])(?:BUG|NO)_[A-Z0-9_]*[A-Z0-9](?![A-Za-z0-9_])')
DIRECTIVE_RE = re.compile(r'(?im)^\s*%(?:ifn?def|elifn?def)\s+((?:BUG|NO)_[A-Z0-9_]*[A-Z0-9])\b|%isn?def\(\s*((?:BUG|NO)_[A-Z0-9_]*[A-Z0-9])\s*\)')
ENUM_CMD = 'grep -rhoE "\\b(BUG|NO)_[A-Z0-9_]*[A-Z0-9]\\b" src boards | sort -u'
TEXT_SUFFIX = {'.asm', '.inc', '.mac', '.json', '.txt', '.py', '.md', ''}


def git(*a, cwd=ROOT):
    r = subprocess.run(['git', *a], cwd=cwd, capture_output=True, text=True, encoding='utf-8', errors='replace')
    return r.stdout.strip() if r.returncode == 0 else ''


def commit_id(root=ROOT):
    c = relcheck.head7(root) or 'nogit'
    return c + ('-dirty' if git('status', '--porcelain', '--', 'src', 'boards', 'tests', 'tools', cwd=root) else '')


# ------------------------------------------------------------------------------------------------ population and claims (pure functions of the tree)
def enumerate_switches(root=ROOT):
    """-> {name: {'files': [rel paths], 'directive': bool}} over every text file under src/ and boards/"""
    root = pathlib.Path(root); out = {}
    for top in ('src', 'boards'):
        for p in sorted((root / top).rglob('*')) if (root / top).is_dir() else []:
            if not p.is_file() or p.suffix.lower() not in TEXT_SUFFIX: continue
            t = p.read_text(encoding='utf-8', errors='replace')
            rel = p.relative_to(root).as_posix()
            for n in set(NAME_RE.findall(t)):
                out.setdefault(n, {'files': [], 'directive': False})['files'].append(rel)
            for m in DIRECTIVE_RE.finditer(t):
                n = m.group(1) or m.group(2)
                out.setdefault(n, {'files': [rel], 'directive': False})['directive'] = True
    for v in out.values(): v['files'] = sorted(set(v['files']))
    return dict(sorted(out.items()))


def suite_texts(root=ROOT):
    """-> {stem: text of tests/test_<x>.py plus the tests/ helper modules it imports (one level)}"""
    root = pathlib.Path(root); td = root / 'tests'; out = {}
    for p in sorted(td.glob('test_*.py')):
        t = p.read_text(encoding='utf-8', errors='replace')
        extra = []
        for m in set(re.findall(r'(?m)^\s*(?:import|from)\s+([A-Za-z_]\w*)', t)):
            h = td / (m + '.py')
            if h.is_file() and not m.startswith('test_'): extra.append(h.read_text(encoding='utf-8', errors='replace'))
        out[p.stem] = '\n'.join([t] + extra)
    return out


NASMENV_MARKERS = ('Release build refused: NASMENV is set', 'built with NASMENV')     # tools/build.py's D124-F1 refusal, tools/verify-build.py's NASMENV_REFUSAL


RELEASE_ARG = re.compile(r'''[\[,]\s*['"]--release['"]''')      # '--release' as an element of an argument list: the tool passes it, not just names it


def release_tools(root=ROOT):
    """-> {basename of each tools/*.py, tools/*/*.py (not build.py) that names tools/build.py and passes '--release' in an argument list}: a suite that names one
    may build a release through it.  A tool that only mentions --release in prose or a help string (smoke.py, relcheck.py, this file) is not one."""
    root = pathlib.Path(root); out = set()
    for p in sorted((root / 'tools').glob('*.py')) + sorted((root / 'tools').glob('*/*.py')):
        if p.name == 'build.py': continue
        t = p.read_text(encoding='utf-8', errors='replace')
        if 'build.py' in t and RELEASE_ARG.search(t): out.add(p.name)
    return out


def release_capable(texts, root=ROOT):
    """D134 (the owner, 2026-10-23): "Fix mutscore so it does not set NASMENV for any execution that may build or verify a release image."
    -> {suite stems that may build a release}: the suite's text (with the tests/ helpers it imports, suite_texts) names tools/build.py and --release, or names a
    release tool (release_tools).  These runs get no NASMENV; their mutant is a committed source change (inject_mutant).  A suite this rule misses still cannot
    score: under NASMENV its release is refused (D124-F1) and the run is COULD-NOT-RUN flagged RELEASE-UNDER-NASMENV (contaminated), never a kill."""
    rt = release_tools(root)
    return {s for s, t in texts.items() if ('build.py' in t and '--release' in t) or any(x in t for x in rt)}


def contaminated(out):
    """True = the run met the D124-F1 refusal: a release build or a release verification saw NASMENV (NASMENV_MARKERS)"""
    return any(m in out for m in NASMENV_MARKERS)


def board_tops(root):
    """-> sorted 'top' of every boards/*/board.json: the files tools/build.py assembles"""
    root = pathlib.Path(root)
    return sorted(json.loads(p.read_text(encoding='utf-8'))['top'] for p in sorted((root / 'boards').glob('*/board.json')))


MUTANT_TAG = '; mutscore source mutant (D134): not a source change of record'
DIRTY_MARK = 'boards/.mutscore-compare'     # untracked: makes tools/build.py stamp <base>+ for the NASMENV comparison build, as the uncommitted source define does
COMPARE_DATE = '2026-10-23'                 # ATLAS_BUILD_DATE for both comparison builds, so the stamp's date cannot differ between them


def inject_mutant(wd, define, commit=True):
    """The source mechanism (D134): put `%define <define>` (what -D<define> means to NASM) at the top of every board top in the working copy wd and commit it there,
    with the base commit's dates, so the tree is clean and a release build of it is an ordinary release of that source.  -> {'base', 'mutant', 'define', 'tops'}
    commit=False leaves the define uncommitted (mutant None): the comparison build of build_boards(mode='source'), stamped <base>+ like its NASMENV twin."""
    wd = pathlib.Path(wd)
    base = git('rev-parse', 'HEAD', cwd=wd)
    if not base: raise RuntimeError('inject_mutant: %s is not a git working copy' % wd)
    tops = board_tops(wd)
    for p in tops:
        f = wd / p; f.write_bytes(('%%define %s   %s\n' % (define, MUTANT_TAG)).encode('ascii') + f.read_bytes())
    if not commit: return {'base': base, 'mutant': None, 'define': define, 'tops': tops}
    ad, cd = git('log', '-1', '--format=%aI', cwd=wd), git('log', '-1', '--format=%cI', cwd=wd)
    e = dict(os.environ, GIT_AUTHOR_DATE=ad, GIT_COMMITTER_DATE=cd)
    r = subprocess.run(['git', '-c', 'gc.auto=0', '-c', 'user.name=mutscore', '-c', 'user.email=mutscore@localhost', 'commit', '-q', '-m', 'mutscore source mutant %s (D134)' % define, '--', *tops],
                       cwd=wd, env=e, capture_output=True, text=True)
    mutant = git('rev-parse', 'HEAD', cwd=wd)
    if r.returncode or mutant == base or git('status', '--porcelain', '--', 'src', 'boards', 'tools', 'tests', cwd=wd):
        raise RuntimeError('inject_mutant: the mutant commit failed in %s: %s' % (wd, (r.stdout + r.stderr).strip()[:200]))
    return {'base': base, 'mutant': mutant, 'define': define, 'tops': tops}


def applied_ok(wd, info):
    """True = the working copy is still at the mutant commit and every top still starts with its define: the harness-side proof that the run saw the mutant
    (a release-capable run has no NASM trace)"""
    wd = pathlib.Path(wd)
    if git('rev-parse', 'HEAD', cwd=wd) != info['mutant']: return False
    for p in info['tops']:
        try: first = (wd / p).read_text(encoding='utf-8', errors='replace').splitlines()[0]
        except (OSError, IndexError): return False
        if first.split(';')[0].split() != ['%define', info['define']]: return False
    return True


def restore_mutant(wd, info):
    """back to the base commit, the tree clean; anything else is a refusal (the next run must not inherit a mutant).
    The working copy is a sparse clone whose results/ is a junction to the source tree's results/ (tools/m16_test.make_workdir).  ANY checkout that moves HEAD
    there, forced or not, re-applies the sparse rule and deletes the source tree's tracked results/ files through the junction (2026-10-23, tests/test_mutscore.py).
    So: the tops alone are checked out from base by path; then, only if HEAD must move (a committed mutant), the junction is unlinked (os.rmdir removes a
    junction, never its target, as tools/m16_test.rmtree does), HEAD goes back with an ordinary detached checkout, and the junction is made again.
    No branch moves and no ref is written by hand; the commit left behind is mutscore's own mutant, in its own throwaway clone."""
    wd = pathlib.Path(wd)
    (wd / DIRTY_MARK).unlink(missing_ok=True)
    if info['tops']: subprocess.run(['git', '-c', 'gc.auto=0', 'checkout', '-q', info['base'], '--', *info['tops']], cwd=wd, capture_output=True)
    if info.get('mutant'):
        junc = wd / 'results'; target = None
        if os.path.lexists(junc) and junc.resolve() != junc.absolute():       # a junction (or link): note where it points, then unlink it alone
            target = junc.resolve(); os.rmdir(junc)
        try: subprocess.run(['git', '-c', 'gc.auto=0', 'checkout', '-q', '--detach', info['base']], cwd=wd, capture_output=True)
        finally:
            if target is not None and not os.path.lexists(junc):
                subprocess.run(['cmd', '/c', 'mklink', '/J', str(junc), str(target)], capture_output=True, check=True)
    if git('rev-parse', 'HEAD', cwd=wd) != info['base'] or git('status', '--porcelain', '--', 'src', 'boards', 'tools', 'tests', cwd=wd):
        raise RuntimeError('restore_mutant: %s is not back at %s with a clean tree' % (wd, info['base']))


def contract_suites(root=ROOT):
    """-> {source file: set of suite stems} from docs/matrix/contract.json (rows' sources -> rows' tests)"""
    p = pathlib.Path(root) / 'docs' / 'matrix' / 'contract.json'
    try: rows = json.loads(p.read_text(encoding='utf-8'))['rows']
    except Exception: return {}
    out = {}
    for r in rows:
        tests = {pathlib.PurePosixPath(t.split(':')[0]).stem for t in r.get('tests', []) if t.startswith('tests/')}
        for s in r.get('sources', []):
            out.setdefault(s.split(':')[0], set()).update(tests)
    return out


def claims_for(name, info, texts, contract):
    """-> {'name': [suites naming it], 'contract': [suites the contract cites for its files]}"""
    rx = re.compile(r'(?:(?<![A-Za-z0-9_])|(?<=-D))' + re.escape(name) + r'(?![A-Za-z0-9_])')      # a whole word, or a -D<name> argument
    by_name = sorted(s for s, t in texts.items() if name in t and rx.search(t))
    by_contract = sorted({s for f in info.get('files', []) for s in contract.get(f, ()) if s in texts} - set(by_name))
    return {'name': by_name, 'contract': by_contract}


def plan(claims, s0_set):
    """-> (tier, ordered suite list) for one switch"""
    if claims['name'] or claims['contract']:
        return ('name' if not claims['contract'] else ('contract' if not claims['name'] else 'name+contract')), sorted(set(claims['name']) | set(claims['contract']))
    return 's0', sorted(s0_set)


# ------------------------------------------------------------------------------------------------ classification (pure; tests/test_mutscore.py drives it both ways)
def expected_fail_counts():
    """{suite stem: deliberate RED-build FAIL lines at exit 0}: tools/m16_test.load_expected_fail, the one reader of tools/smoke-baseline.json, so mutscore counts a
    suite's expected FAIL lines exactly as premerge does (D134 fix 1).  An empty or unreadable baseline is a refusal: it would score every RED-printing suite FAIL."""
    import m16_test
    exp = m16_test.load_expected_fail()
    if not exp: sys.exit('REFUSED: no deliberate-FAIL counts from %s (tools/m16_test.load_expected_fail): an empty population is a refusal' % m16_test.BASELINE)
    return exp


def suite_verdict(out, rc, timed_out, timeout, expect_fail=0):
    """raw suite output -> (PASS | FAIL | TIMEOUT | CRASH | COULD-NOT-RUN, detail, metrics).  FAIL means the suite printed its own FAIL verdict (a ^FAIL line);
    a FAIL from tools/m16_test.classify with no FAIL line (an exit before any PASS, a traceback, a non-zero exit) is a CRASH, and a timeout is TIMEOUT whatever it printed.
    expect_fail (D134 fix 1): the suite's deliberate FAIL lines from expected_fail_counts(); exactly that many at exit 0 is PASS, any other number is FAIL."""
    import m16_test
    st, d, m = m16_test.classify(out, rc, timed_out, timeout, expect_fail)
    if timed_out: return TIMEOUT, d, m
    if st == FAIL and not m.get('failed'): return CRASH, d + ('; traceback' if 'Traceback (most recent call last)' in out else ''), m
    return st, d, m


def is_kill(r):
    """a run that is the suite's own FAIL verdict: status FAIL, at least one FAIL line, no timeout (fake results in the old runner shape are judged the same way)"""
    return r.get('status') == FAIL and (r.get('metrics') or {}).get('failed', 1) >= 1 and not r.get('timed_out')


def classify(builds, runs, baseline, directive=True, tier='name'):
    """builds: {board: {'rc': int, 'sha256': str|None, 'full_sha256': str|None, 'detail': str}}
    runs: [{'suite', 'status', 'applied': bool, 'detail'}] (the mutant's runs; may be empty when a build failed)
    baseline: {suite: {'status', 'assembles': bool}} (the FULL runs)
    -> dict(cls, detail, suggestion, judged, static, killers)"""
    bug = set(filter(None, os.environ.get('MUTSCORE_BUG', '').split(',')))       # RED knobs, tests/test_mutscore.py only
    bad = sorted(b for b, x in builds.items() if x.get('rc') != 0)
    if not builds:
        return dict(cls=UNSCORED, detail='no board was built (nothing to judge)', suggestion='', judged=[], static=[], killers=[])
    if bad:
        return dict(cls=BUILDFAIL, detail='the RED image did not build on ' + ', '.join('%s (%s)' % (b, builds[b].get('detail', '')[:120]) for b in bad),
                    suggestion=('SUGGESTION ONLY: a suite names it, so it may be a build-refusal RED whose expected result is this failure (check that suite first); else fix or remove it'
                                if 'name' in tier else 'fix or remove the switch (D121 T1-4)'), judged=[], static=[], killers=[])
    split = sorted(b for b, x in builds.items() if ('source_sha256' in x or 'nasmenv_cmp_sha256' in x) and (not x.get('source_sha256') or x.get('source_sha256') != x.get('nasmenv_cmp_sha256')))
    if split and 'mechanisms_agree' not in bug:
        return dict(cls=UNSCORED, detail='the source mechanism and NASMENV build different images on ' + ', '.join(split) + ' (D134): a release-capable suite would judge another mutant',
                    suggestion='', judged=[], static=[], killers=[])
    static = sorted(r['suite'] for r in runs if not baseline.get(r['suite'], {}).get('assembles', True))
    judged = [r for r in runs if r['suite'] not in static]
    def base(r): return baseline.get(r['suite'], {}).get('status')
    killers = sorted(r['suite'] for r in judged if (is_kill(r) or (r['status'] == FAIL and 'harness_kills' in bug)) and base(r) == PASS and (r.get('applied') or 'unapplied_kills' in bug))
    if killers:
        return dict(cls=KILLED, detail='FAIL under the mutant (PASS on FULL): ' + ', '.join(killers), suggestion='', judged=[r['suite'] for r in judged], static=static, killers=killers)
    if not judged:
        return dict(cls=UNSCORED, detail='no suite that assembles the BIOS judged it (%d run, %d static): an empty population is a refusal' % (len(runs), len(static)),
                    suggestion='', judged=[], static=static, killers=[])
    why = []
    for r in judged:
        if base(r) != PASS: why.append('%s: FULL baseline %s' % (r['suite'], base(r) or 'missing'))
        elif r['status'] != PASS and not (r['status'] == CNR and 'cnr_survives' in bug):
            why.append('%s: %s%s (%s)' % (r['suite'], 'TIMEOUT' if r.get('timed_out') and r['status'] == FAIL else r['status'],
                                          ' without a FAIL line of its own' if r['status'] == FAIL and not is_kill(r) else '', r.get('detail', '')[:80]))
        elif not r.get('applied') and 'noapply_survives' not in bug: why.append('%s: no NASM trace, the mutant was not assembled' % r['suite'])
    if why:
        return dict(cls=UNSCORED, detail='; '.join(why), suggestion='', judged=[r['suite'] for r in judged], static=static, killers=[])
    full_same = all(x.get('sha256') and x.get('sha256') == x.get('full_sha256') for x in builds.values())
    if not directive: s = 'dead switch: no %ifdef/%ifndef/%elifdef/%isdef tests the name'
    elif full_same: s = 'dead switch: the RED image is byte-identical to FULL on every board'
    elif tier == 's0': s = 'test gap: no suite names it and the S0 set passed'
    else: s = 'test gap, or possibly-equivalent-for-the-owner: the claiming suites all passed'
    return dict(cls=SURVIVED, detail='%d judging suite(s) PASS under the mutant' % len(judged), suggestion='SUGGESTION ONLY (equivalence is the owner\'s call, R5): ' + s,
                judged=[r['suite'] for r in judged], static=static, killers=[])


# ------------------------------------------------------------------------------------------------ running
class HeavyLock:
    def __init__(self): self.mu = threading.Lock()
    def acquire(self, poll=60, limit=1800):
        self.mu.acquire(); t0 = time.time()
        while True:
            try: os.mkdir(LOCK); return True
            except FileExistsError:
                if time.time() - t0 >= limit: self.mu.release(); return False
                time.sleep(poll)
    def release(self):
        try: os.rmdir(LOCK)
        except OSError: pass
        self.mu.release()


def load_timings():
    try: return json.loads((ROOT / 'tools' / 'm16_timings.json').read_text())
    except Exception: return {}


class Runner:
    def __init__(self, a):
        import m16_test
        self.m16 = m16_test
        self.a = a
        self.work = pathlib.Path(a.work)
        self.tim = load_timings()
        self.hl = HeavyLock()
        self.boards = sorted(p.name for p in (ROOT / 'boards').iterdir() if (p / 'board.json').is_file())
        self.expect = expected_fail_counts()
        self.release = release_capable(suite_texts(ROOT), ROOT)

    def env(self, slot, define, release=False):
        """release=False: NASMENV carries -D<define> and the -MD trace.  release=True (a release-capable suite, D134): no NASMENV at all; the define, if any, is
        in the working copy's source (inject_mutant).  No run ever gets ATLAS_NASMENV_TESTMODE: mutscore does not use the D132 exemption (D134)."""
        tmp = self.work / 't' / ('k%d' % slot); tmp.mkdir(parents=True, exist_ok=True)
        trace = tmp / 'nasm-trace.d'
        e = dict(os.environ, PYTHONIOENCODING='utf-8', TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp))
        for k in ('ATLAS_NASM_DEFS', 'MKBUILD_BUG', 'MUTSCORE_BUG', 'NASMENV', 'ATLAS_NASMENV_TESTMODE'): e.pop(k, None)
        if not release: e['NASMENV'] = ('-D%s ' % define if define else '') + '-MD ' + trace.as_posix()
        return e, trace

    def build_boards(self, wd, slot, define, mode='nasmenv'):
        """development builds of every board under the mutant.  mode 'nasmenv': the scored build (clean tree, NASMENV -D).  The comparison pair (D134), both stamped
        <base>+ on COMPARE_DATE so only the define's effect can differ: 'source' = the define written at the tops, uncommitted, no NASMENV; 'nasmenv-dirty' = NASMENV -D
        with the untracked DIRTY_MARK.  score() requires the pair to match for every switch a release-capable suite judges (tools/build.py stamps the commit hash,
        so a committed mutant can never be byte-compared with the base's NASMENV build)."""
        out = {}
        info = None
        if mode == 'source' and define: info = inject_mutant(wd, define, commit=False)
        elif mode != 'nasmenv':
            info = {'base': git('rev-parse', 'HEAD', cwd=wd), 'mutant': None, 'define': define, 'tops': []}
            (wd / DIRTY_MARK).write_text('mutscore comparison build (D134)\n', encoding='ascii')
        try:
            for b in self.boards:
                e, _ = self.env(slot, define, release=(mode == 'source'))
                if mode != 'nasmenv': e['ATLAS_BUILD_DATE'] = COMPARE_DATE
                shutil.rmtree(wd / 'build', ignore_errors=True)
                r = subprocess.run([sys.executable, str(wd / 'tools' / 'build.py'), 'boards/' + b], cwd=wd, env=e, capture_output=True, text=True, encoding='utf-8', errors='replace')
                cfg = json.loads((wd / 'boards' / b / 'board.json').read_text())
                img = wd / 'build' / cfg['name'] / cfg['output']
                out[b] = {'rc': r.returncode, 'sha256': hashlib.sha256(img.read_bytes()).hexdigest() if r.returncode == 0 and img.is_file() else None,
                          'detail': (r.stdout + r.stderr).strip().splitlines()[-1][:200] if (r.stdout + r.stderr).strip() else ''}
            shutil.rmtree(wd / 'build', ignore_errors=True)
        finally:
            if info: restore_mutant(wd, info)
        return out

    def run_suite(self, wd, slot, suite, define):
        est = self.tim.get(suite, {}).get('seconds', 600 if suite in HEAVY else 60)
        timeout = self.a.timeout or max(3600 if (suite in HEAVY or est > 900) else 900, int(4 * est))
        rel = suite in self.release
        held = False; info = None
        if suite in HEAVY:
            if not self.hl.acquire(): return dict(suite=suite, status=CNR, applied=False, detail='heavy lock %s not obtained within 30 min' % LOCK, seconds=0.0, metrics={})
            held = True
        try:
            if rel and define:
                try: info = inject_mutant(wd, define)
                except RuntimeError as x: return dict(suite=suite, status=CNR, applied=False, detail=str(x)[:200], seconds=0.0, metrics={}, timed_out=False, mechanism='source', contaminated=False)
            e, trace = self.env(slot, define, release=rel)
            trace.unlink(missing_ok=True)
            shutil.rmtree(wd / 'build', ignore_errors=True)
            t0 = time.time(); to = False
            try:
                r = subprocess.run([sys.executable, str(wd / 'tests' / (suite + '.py'))], cwd=wd, env=e, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout)
                out, rc = r.stdout + r.stderr, r.returncode
            except subprocess.TimeoutExpired as x:
                to, rc = True, -999
                out = x.stdout.decode('utf-8', 'replace') if isinstance(x.stdout, bytes) else (x.stdout or '')
            st, d, m = suite_verdict(out, rc, to, timeout, self.expect.get(suite, 0))
            # applied: an ordinary run left the NASM trace; a release-capable mutant run still had its committed define in place when the suite ended (applied_ok).
            # A release-capable FULL run has neither: it runs tools/build.py by the rule that selected it (release_capable), so it is taken to assemble the BIOS.
            applied = (applied_ok(wd, info) if info else True) if rel else trace.is_file()
            cont = (not rel) and contaminated(out)
            if cont: st, d = CNR, 'RELEASE-UNDER-NASMENV (D134): the run met the D124-F1 refusal; release_capable() misses this suite. ' + d
            logd = self.work / 'logs' / (define or 'FULL'); logd.mkdir(parents=True, exist_ok=True)
            (logd / (suite + '.log')).write_text(out, encoding='utf-8')
            return dict(suite=suite, status=st, applied=applied, detail=d, seconds=round(time.time() - t0, 1), metrics=m, timed_out=to,
                        mechanism='source' if rel else 'NASMENV', contaminated=cont)
        finally:
            try:
                if info: restore_mutant(wd, info)
            finally:
                if held: self.hl.release()


def load_doc(path):
    try: return json.loads(path.read_text(encoding='utf-8'))
    except Exception: return None


def all_pass_cell(v):
    """D122 item 12 (D131): "survived with all applicable tests PASS", derived from the runs, not from the class.  yes (n/n) = every claimed suite that assembles
    the BIOS ran under the mutant (NASM trace) and PASSed, and none was left unrun; anything else is no, with the counts."""
    static = set(v.get('static') or [])
    judged = [r for r in v.get('runs') or [] if r.get('suite') not in static]
    ok = sum(1 for r in judged if r.get('status') == PASS and r.get('applied'))
    ran = {r.get('suite') for r in v.get('runs') or []}
    unrun = sorted(set(v.get('claimed') or []) - ran - static)
    if judged and ok == len(judged) and not unrun: return 'yes (%d/%d)' % (ok, len(judged))
    return 'no (%d/%d PASS%s)' % (ok, len(judged), ('; not run: ' + ' '.join(unrun)) if unrun else '')


def write_md(doc, path):
    rows = doc['switches']
    cnt = {}
    for v in rows.values(): cnt[v['cls']] = cnt.get(v['cls'], 0) + 1
    allp = {n: all_pass_cell(v) for n, v in rows.items()}
    surv_all = sorted(n for n, v in rows.items() if v['cls'] == SURVIVED and allp[n].startswith('yes'))
    incons = sorted(n for n, v in rows.items() if v['cls'] == SURVIVED and not allp[n].startswith('yes'))
    L = ['# Mutation scoreboard, commit %s' % doc['commit'], '',
         'Generated by `python tools/mutscore.py` (D121 T1-4) on %s. Unicorn (S0) only. Population: %d switches (`%s`); scored here: %d.' % (doc['updated'][:10], doc['population'], ENUM_CMD, len(rows)), '',
         'Counts: ' + ', '.join('%s %d' % (k, cnt[k]) for k in sorted(cnt)) + '. UNSCORED is never a pass and never a kill: only a suite\'s own FAIL verdict kills; a timeout, crash or could-not-run leaves the switch UNSCORED.', '',
         'Survived with all applicable tests PASS: %d%s' % (len(surv_all), (' (' + ', '.join(surv_all) + ')') if surv_all else ''), '',
         ('INCONSISTENT (SURVIVED, but the runs do not all PASS; not counted above): ' + ', '.join(incons)) if incons else 'INCONSISTENT rows: none', '',
         'Rerun on a quiet machine (UNSCORED): ' + (', '.join(sorted(n for n, v in rows.items() if v['cls'] == UNSCORED)) or 'none'), '',
         'A SURVIVED row carries a suggested cause only. Whether a mutant is equivalent is the owner\'s call (D121 R5); this table never says so.', '',
         'Run config: ' + json.dumps(doc.get('config', {})), '',
         '| switch | file(s) | tier | suites run | class | survived with all applicable tests PASS | detail | suggestion | s |', '|---|---|---|---|---|---|---|---|---|']
    for n, v in sorted(rows.items()):
        L.append('| %s | %s | %s | %d | %s | %s | %s | %s | %.0f |' % (n, ', '.join(v.get('files', []))[:60] or '(none: control)', v.get('tier', ''), len(v.get('runs', [])), v['cls'],
                                                              allp[n] if v['cls'] != SURVIVED or allp[n].startswith('yes') else allp[n] + ' INCONSISTENT',
                                                              v.get('detail', '').replace('|', '/')[:160], v.get('suggestion', '').replace('SUGGESTION ONLY (equivalence is the owner\'s call, R5): ', '')[:90], v.get('seconds', 0)))
    path.write_text('\n'.join(L) + '\n', encoding='utf-8')


def main(argv=None):
    sys.stdout.reconfigure(line_buffering=True)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--list', action='store_true'); ap.add_argument('--only', help='comma list of switch names')
    ap.add_argument('--control-noop', action='append', default=[], help='a switch name that exists nowhere (the no-op control)')
    ap.add_argument('--s0-set', help='comma list of suite stems replacing the full S0 fallback set (recorded in the output)')
    ap.add_argument('--jobs', type=int, default=1); ap.add_argument('--no-slot', action='store_true', help='take no run slot (a quiet machine only); needed for --jobs above 1'); ap.add_argument('--work', default='<build cache folder>')
    ap.add_argument('--timeout', type=int); ap.add_argument('--rescore', action='store_true'); ap.add_argument('--all-suites', action='store_true', help='run every claiming suite even after a kill (default: stop at the first kill, cheapest suite first)'); ap.add_argument('--out', default=str(OUT))
    a = ap.parse_args(argv)
    sw = enumerate_switches()
    texts = suite_texts(); contract = contract_suites()
    s0 = sorted(set(a.s0_set.split(',')) if a.s0_set else (set(texts) - set(FALLBACK_EXCLUDE)))
    if a.s0_set and not set(s0) <= set(texts): print('REFUSED: --s0-set names unknown suites: %s' % sorted(set(s0) - set(texts))); return 1
    for n in a.control_noop:
        if n in sw or n in ''.join(texts.values()): print('REFUSED: control %s is named in src/, boards/ or a suite: not a no-op control' % n); return 1
    pop = dict(sw); pop.update({n: {'files': [], 'directive': True, 'control': True} for n in a.control_noop})
    sel = list(pop) if not a.only else [n for n in a.only.split(',') if n]
    sel += [n for n in a.control_noop if n not in sel]
    unknown = [n for n in sel if n not in pop]
    if unknown: print('REFUSED: not in the population: %s' % unknown); return 1
    if not sel: print('REFUSED: empty population'); return 1
    plans = {n: plan(claims_for(n, pop[n], texts, contract), s0) for n in sel}
    if a.list:
        tiers = {}
        for n in sel:
            t, s = plans[n]; tiers[t] = tiers.get(t, 0) + 1
            print('%-34s %-9s dir=%-5s %-13s %d suites: %s' % (n, ', '.join(pop[n]['files'])[:40], pop[n]['directive'], t, len(s), ' '.join(s)[:120]))
        print('\n%d switches (population %d: %s); tiers %s' % (len(sel), len(sw), ENUM_CMD, tiers))
        return 0
    commit = commit_id(); outd = pathlib.Path(a.out); outd.mkdir(parents=True, exist_ok=True)
    jpath = outd / (commit + '.json')
    cfg = {'s0_set': a.s0_set or 'full', 'stop_at_first_kill': not a.all_suites, 'fallback_exclude': sorted(FALLBACK_EXCLUDE), 'mechanism': 'NASMENV -D<switch> -MD <trace>; release-capable suites: no NASMENV, a committed %define at every board top (D134)',
           'expected_fail': 'tools/smoke-baseline.json via tools/m16_test.load_expected_fail (D134 fix 1)'}
    doc = load_doc(jpath) or {}
    if doc and doc.get('config') != cfg:
        print('REFUSED: %s was scored with config %s, not %s (use --out for another directory)' % (jpath, doc.get('config'), cfg)); return 1
    doc.setdefault('switches', {}); doc.setdefault('baseline', {}); doc.setdefault('full_sha256', {})
    doc.update(commit=commit, config=cfg, population=len(sw), enumerate_command=ENUM_CMD, tool='tools/mutscore.py', unicorn_only=True,
               note='SURVIVED rows carry a suggested cause only; whether a mutant is equivalent is the owner\'s call (D121 R5).')
    if a.jobs > 1 and not a.no_slot: print('REFUSED: --jobs %d inside a run slot (the slot rule is one run per slot; --no-slot on a quiet machine)' % a.jobs); return 1
    todo = [n for n in sel if a.rescore or doc['switches'].get(n, {}).get('cls') not in SCORED]
    print('[mutscore] commit %s: %d selected, %d already scored, %d to score; jobs %d; work %s' % (commit, len(sel), len(sel) - len(todo), len(todo), a.jobs, a.work))
    if not todo: write_md(doc, outd / (commit + '.md')); return 0
    slot = None
    if not a.no_slot and os.environ.get('MUTSCORE_SLOT_HELD') != '1':
        slot = take_slot()
        if not slot: print('COULD-NOT-RUN: no run slot free under %s within 30 min' % SLOTS); return 2
        print('[mutscore] holding run slot %s' % slot)
    try: return score(a, doc, todo, plans, pop, jpath, outd, commit, sel)
    finally:
        if slot:
            try: os.rmdir(slot)
            except OSError: pass


def take_slot(poll=30, limit=1800):
    t0 = time.time()
    while True:
        for k in range(1, 5):
            p = SLOTS / ('s%d' % k)
            try: SLOTS.mkdir(parents=True, exist_ok=True); os.mkdir(p); return p
            except FileExistsError: pass
        if time.time() - t0 >= limit: return None
        time.sleep(poll)


def score(a, doc, todo, plans, pop, jpath, outd, commit, sel):
    R = Runner(a); mu = threading.Lock()
    def save():
        doc['updated'] = datetime.datetime.now().isoformat(timespec='seconds')
        doc['rerun'] = sorted(n for n, v in doc['switches'].items() if v['cls'] == UNSCORED)
        jpath.write_text(json.dumps(doc, indent=1, sort_keys=True), encoding='utf-8'); write_md(doc, outd / (commit + '.md'))
    jobs = max(1, min(a.jobs, len(todo)))
    t0 = time.time()
    with cf.ThreadPoolExecutor(jobs) as ex:
        wds = list(ex.map(lambda i: R.m16.make_workdir(R.work / 'dw' / ('k%d' % i)), range(jobs)))
    print('[mutscore] %d working copies ready in %.0f s' % (jobs, time.time() - t0))
    try:
        # phase 1: FULL images and the FULL baseline of every suite needed
        if not doc['full_sha256']:
            fb = R.build_boards(wds[0], 0, None)
            if any(x['rc'] for x in fb.values()): print('REFUSED: the FULL build fails: %s' % fb); return 1
            doc['full_sha256'] = {b: x['sha256'] for b, x in fb.items()}
        doc['release_capable'] = sorted(R.release)
        print('[mutscore] release-capable suites (D134: no NASMENV, source mutants): %d: %s' % (len(R.release), ' '.join(sorted(R.release))))
        need = sorted({s for n in todo for s in plans[n][1]} - set(doc['baseline']))
        q = list(need)
        def base_worker(k):
            while True:
                with mu:
                    if not q: return
                    s = q.pop(0)
                r = R.run_suite(wds[k], k, s, None)
                with mu:
                    doc['baseline'][s] = dict(status=r['status'], assembles=r['applied'], detail=r['detail'], seconds=r['seconds'])
                    save()
                print('  FULL %-13s %-28s %6.1f s  assembles=%s  %s' % (r['status'], s, r['seconds'], r['applied'], r['detail'][:70]))
        if need:
            print('[mutscore] FULL baseline: %d suite(s)' % len(need))
            with cf.ThreadPoolExecutor(jobs) as ex:
                for f in [ex.submit(base_worker, k) for k in range(jobs)]: f.result()
        # phase 2: the mutants
        q2 = list(todo)
        def sw_worker(k):
            while True:
                with mu:
                    if not q2: return
                    n = q2.pop(0)
                ts = time.time(); tier, suites = plans[n]
                builds = R.build_boards(wds[k], k, n)
                for b in builds: builds[b]['full_sha256'] = doc['full_sha256'].get(b)
                if any(s in R.release for s in suites) and not any(x['rc'] for x in builds.values()):      # D134: the source mutant must be this mutant
                    for b, x in R.build_boards(wds[k], k, n, mode='source').items(): builds[b]['source_sha256'] = x['sha256']
                    for b, x in R.build_boards(wds[k], k, n, mode='nasmenv-dirty').items(): builds[b]['nasmenv_cmp_sha256'] = x['sha256']
                runs = []
                notrun = []
                if not any(x['rc'] for x in builds.values()):
                    order = sorted(suites, key=lambda s: (doc['baseline'].get(s, {}).get('seconds', 60), s))     # cheapest first (FULL baseline seconds)
                    for i, s in enumerate(order):
                        if not doc['baseline'].get(s, {}).get('assembles', True):
                            runs.append(dict(suite=s, status='SKIPPED-STATIC', applied=False, detail='assembles nothing on FULL', seconds=0.0)); continue
                        r = R.run_suite(wds[k], k, s, n); runs.append(r)
                        if not a.all_suites and r['status'] == FAIL and r['applied'] and doc['baseline'].get(s, {}).get('status') == PASS:
                            notrun = order[i + 1:]; break
                c = classify(builds, runs, doc['baseline'], pop[n]['directive'], tier)
                if notrun: c['detail'] += ' (stopped at the first kill; not run: %d suite(s))' % len(notrun)
                rec = dict(files=pop[n]['files'], directive=pop[n]['directive'], control=bool(pop[n].get('control')), tier=tier, builds=builds, runs=runs, claimed=suites, not_run_after_kill=notrun,
                           seconds=round(time.time() - ts, 1), **c)
                with mu:
                    doc['switches'][n] = rec; save()
                print('[mutscore] %-34s %-13s %6.0f s  %s' % (n, c['cls'], rec['seconds'], c['detail'][:90]))
        with cf.ThreadPoolExecutor(jobs) as ex:
            for f in [ex.submit(sw_worker, k) for k in range(jobs)]: f.result()
    finally:
        for d in wds: R.m16.rmtree(d)
        shutil.rmtree(R.work / 't', ignore_errors=True)
    save()
    print('[mutscore] wrote %s and %s in %.0f s' % (jpath, outd / (commit + '.md'), time.time() - t0))
    return 2 if any(doc['switches'][n]['cls'] == UNSCORED for n in sel) else 0


if __name__ == '__main__':
    sys.exit(main())
