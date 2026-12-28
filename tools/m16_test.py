# SPDX-License-Identifier: MIT
"""M16 test loop (D112 exit 3): three levels, nothing more.  Tools only; it changes no source and no suite.

    python tools/m16_test.py fast [--since REV] [--list]     the suites that the changed files can reach, plus the cheap guards
    python tools/m16_test.py premerge [--workers N] [--list] every S0 suite in parallel, each in its own working copy, plus the extra jobs below
    python tools/m16_test.py closure                         prints the commands of the one full qualification (runs nothing)

Exit codes (fast and premerge): 0 every job PASS | 1 some FAIL | 2 no FAIL but some COULD-NOT-RUN or INHERITED row (or an empty population) | 3 usage / nothing to run.
A suite is classified the way tools/smoke.py classifies an S0 row: PASS lines, FAIL lines, COULD-NOT-RUN lines and the exit code; a timeout is FAIL;
a suite that dies on import or cannot find the assembler is COULD-NOT-RUN; a suite that exits 0 with no PASS line is COULD-NOT-RUN (empty population).
D120 (3), 2026-10-21: FAIL lines at exit 0 score PASS only when tools/smoke-baseline.json records exactly that many deliberate (RED-build) FAIL lines for the suite;
any other number is FAIL.  A line starting `could-not-run` / `COULD NOT RUN` in any case is a COULD-NOT-RUN line.
Inherited rows (tools/m16_inherited.json; D120 (4)): a row whose status AND whose FAIL / COULD-NOT-RUN lines are all among the lines recorded for it is INHERITED;
a new line in an inherited suite makes it a real FAIL / COULD-NOT-RUN.  INHERITED rows give exit 2, never 0; the summary says whether the closure condition holds
(exit 0, or exit 2 with every COULD-NOT-RUN and every non-PASS row inherited).  The same rule applies in fast and in premerge.
Extra jobs (D120 (4)-(6)), derived from the tree, never typed:
  board variants   a suite that takes its board from an environment variable (a `*_BOARD` name in its text or the prelude it exec's) runs once more per other board
                   in boards/*/board.json, with that variable set
  RED builds       a suite whose docstring takes `-DBUG_*` runs once per BUG_ switch named there or in the docs/*.md it names (only switches still in src/);
                   a RED run must print PASS lines, FAIL lines and exit non-zero; a RED build that passes is FAIL (RED-MISSED)
  tests/c1_red.py  the C1 RED matrix (premerge only: over the fast ceiling)
  e1diag86         tools/e1/e1diag86.py, the E1DIAG functional REDs in 86Box pb286 (premerge only; D250 item 11; its own limit, E1DIAG86_TIMEOUT)
  self-tests       tools/m16_test_selftest.py and `tools/smoke.py --selftest`: always in premerge; in fast when a loop or smoke file changed
  floor            `tools/floorcheck.py --build` (RT2 floor on the pb686 FULL image since D143 T-01: G, the largest FFh run below E05B, must be >= 3,072, else FAIL; D80's 8,192 and 12,288 figures are ADVISORY lines and never fail): always in premerge; in fast when src/ boards/ or the build tools changed
  lint             tools/lint_bda.py: a scan of zero files is a refusal (COULD-NOT-RUN), never CLEAN
Isolation (premerge): each worker has its own clone (git clone --shared, sparse without results/) checked out at tools/treesnap.py's snapshot of this tree (HEAD when
clean, else a commit object of the uncommitted changes, staged or not, and untracked files; D120 (2)), a junction to this tree's results/ (read only), and its own TEMP.
The suites derive their root from their own file, so build/ is private to the worker.
Heavy suites (HEAVY below) take the mkdir lock M16_HEAVY_LOCK (default: atlas286-heavy.lock in the temp folder) one at a time, unless M16_HEAVY_LOCK_HELD=1 (the caller holds it for the whole run).
"""
import argparse, ast, concurrent.futures as cf, json, os, pathlib, re, shutil, stat, subprocess, sys, tempfile, threading, time, warnings

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import treesnap  # noqa: E402
import relcheck  # noqa: E402  (D248: the one stamp-width helper)
PY = sys.executable
LOCK = pathlib.Path(os.environ.get('M16_HEAVY_LOCK', os.path.join(tempfile.gettempdir(), 'atlas286-heavy.lock')))
WORK = pathlib.Path(os.environ.get('M16_WORK', os.path.join(tempfile.gettempdir(), 'atlas286-m16', 'dw')))
RUN_START = None     # M17-H1: {commit, tree, dirty} of the snapshot a run tests, set by run_suites before anything runs
# per-run work roots: see claim_root(); every run lives under <parent of WORK>/run-<stamp>-<pid>/{dw,wt}
TIMINGS = ROOT / 'tools' / 'm16_timings.json'
BASELINE = ROOT / 'tools' / 'smoke-baseline.json'
HEAVY = {'test_m12_storage', 'test_m12_storage2', 'test_m11b', 'test_m14_memsoak'}      # the lane rule's heavy list; premerge adds nothing silently, the doc lists the measured long ones
LONG = {'test_m15_a1', 'test_m15_b3', 'test_m16_bench', 'test_m17_beep'}      # 2026-10-26 (the owner's AR-25, D194): test_m17_a20chk left LONG; alone on a quiet machine it takes 117-130 s before and after the tripwire (docs/M18-AR22-A20CHK-2026-10-25.md), and every suite has run since the tripwire with no good-build trip but test_m13_tierb's, fixed in 744a3e6
# LONG as it stood 2026-10-25 (kept): {'test_m15_a1', 'test_m15_b3', 'test_m16_bench', 'test_m17_beep', 'test_m17_a20chk'}      # not on the lane rule's heavy list, but measured over 900 s alone (2026-10-20; test_m16_bench 1375 s, 2026-10-22), or near it under load (test_m17_beep 2026-10-25: 579 s alone, 805 s in a fast run, timed out at 900 s in the next; test_m17_a20chk 2026-10-25: 170 s at 1f8ca17 and 894 s at 97eb3c5, run side by side, same 59 PASS 0 FAIL, after the IS-15 commit 089b73e moved svc.asm by 28 bytes; it adds code only in int71, which no row executes: an emulator-level slowdown of this suite's aliased-memory model, cause NOT FOUND): long timeout, no lock
PASS, FAIL, CNR = 'PASS', 'FAIL', 'COULD-NOT-RUN'
DEFAULT_TIMEOUT = 900
HEAVY_TIMEOUT = 3600
E1DIAG86_TIMEOUT = 4 * 3600      # D250 item 11: tools/e1/e1diag86.py, whose nine VARIANTS caps sum to 11,100 s (2026-10-30) before its pb686 builds
GUARDS = ('test_m16_arch', 'test_m16_identity')                     # built by other lanes: detected by file existence only
# fast level (D113, 2026-10-20): a gate, not a net.  premerge is the net.
FAST_CEILING = 90          # s: a suite measured longer than this never runs in fast; it is listed as premerge-only
FAST_BUDGET = 1000         # s of summed suite time for an ordinary change (about 4 min on 4 workers) ...
FAST_BUDGET_CORE = 2000    # ... and for a core change (src/core/*.asm, src/include/*): about 8 min on 4 workers
CORE_RE = re.compile(r'^src/(core/[^/]+\.asm|include/.*)$')
FAST_GUARDS = ('test_m14_cpu286', 'test_m16_matrix', 'test_spdx', 'test_romlint')   # cheap global guards, always run (lint_bda, test_m16_arch and identity --fast are added separately)
INHERITED = ROOT / 'tools' / 'm16_inherited.json'
INH = 'INHERITED'
# D181 (the owner's AR-16): files that deliberately have no suite in this tree, each with its recorded reason.  fast prints them as INFO, not as the
# "matches no suite" WARNING; a file not listed here still warns.  An entry must name an existing file (m16_test_selftest S37).
NO_SUITE = {}
# 2026-10-25 (D195, D197): tools/provenance_check.py, tools/provenance_allow.json, tools/r10/r10scan.py and tools/c1/fontcheck.py read vendor BIOS
# material, so they left this tree for the private side; test_c1_font lost its rows F7-F9 with them.  Their gate: docs/1.0RC-GATES.md gate 8.
# Superseded entries (2026-10-23, D181): the two provenance files, "its suites ... stay on branch tools/provenance (f2b9a6f, ef8a954)".
# the loop's own self-tests and the floor guard: the changed paths that select them in fast (premerge runs them always)
SELF_MAP = (
    ('m16_test_selftest', re.compile(r'^tools/(m16_test(_selftest)?\.py|m16-fixtures/.*|m16_inherited\.json|m16_timings\.json|treesnap\.py)$')),
    ('smoke --selftest', re.compile(r'^tools/(smoke[^/]*|smoke-fixtures/.*|run-86box\.ps1)$')),
    ('floorcheck --build', re.compile(r'^(src/.*|boards/.*|tools/(floorcheck|build|mkhelp|relcheck)\.py)$')),
)


def git(*a, cwd=ROOT, check=False):
    r = subprocess.run(['git', '-c', 'gc.auto=0', *a], cwd=cwd, capture_output=True, text=True, encoding='utf-8', errors='replace')
    if check and r.returncode: raise RuntimeError('git %s: %s' % (' '.join(a), r.stderr.strip()))
    return r


def rmtree(p):
    p = pathlib.Path(p)
    if not os.path.lexists(p): return
    junc = p / 'results'
    if os.path.lexists(junc) and not junc.is_symlink():
        try: os.rmdir(junc)          # a junction: rmdir removes the link and never touches the target
        except OSError: pass
    def onerr(fn, path, exc):
        os.chmod(path, stat.S_IWRITE); fn(path)
    shutil.rmtree(p, onerror=onerr)


# ------------------------------------------------------------------------------------------------ jobs: suites and the derived extras
def discover(tests_dir=None):
    d = pathlib.Path(tests_dir) if tests_dir else ROOT / 'tests'
    return sorted(d.glob('test_*.py'))


def job(path, name=None, args=(), env=None, kind='suite', stem=None, of=None, fast=True, timeout=None):
    """one thing the runner runs: kind suite (classify), red (a suite on a RED build: must FAIL), lint, tool (exit 0 PASS / 1 FAIL / 2 COULD-NOT-RUN).
    stem: the timing / heavy / baseline key; of: the suite whose selection in fast brings this job along; fast False: premerge only;
    timeout: this job's own limit in seconds, for a job whose own caps exceed HEAVY_TIMEOUT (D250 item 11: tools/e1/e1diag86.py)."""
    path = pathlib.Path(path)
    return dict(path=path, name=name or path.stem, args=tuple(args), env=dict(env or {}), kind=kind, stem=stem or path.stem, of=of or stem or path.stem, fast=fast,
                timeout=timeout)


def as_job(x):
    if isinstance(x, dict): return x
    p = pathlib.Path(x)
    return job(p, kind='lint' if p.name == 'lint_bda.py' else 'suite')


def boards(root=ROOT):
    return sorted(p.name for p in (root / 'boards').iterdir() if (p / 'board.json').is_file()) if (root / 'boards').is_dir() else []


def _text(p):
    try: return pathlib.Path(p).read_text(encoding='utf-8', errors='replace')
    except OSError: return ''


def _parse(text):
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')          # a suite's own invalid escape is its business, not a line in this tool's output
        return ast.parse(text)


def _docstring(text):
    try: return ast.get_docstring(_parse(text)) or ''
    except (SyntaxError, ValueError): return ''


def _code(text):
    """the text after the module docstring"""
    try: b = _parse(text).body
    except (SyntaxError, ValueError): return text
    if b and isinstance(b[0], ast.Expr) and isinstance(getattr(b[0], 'value', None), ast.Constant) and isinstance(b[0].value.value, str):
        return '\n'.join(text.splitlines()[b[0].end_lineno:])
    return text


def board_vars(path):
    """-> (sorted variable names, default board or None) for a suite that takes its board from an environment variable: a `*_BOARD` name in the suite's text or
    in the prelude it exec's (open('tests/test_x.py') ... exec).  The default is the literal of os.environ.get / setdefault(NAME, 'board') in those texts or in
    tests/memmodel.py when the suite imports it."""
    t = _text(path)
    pre = [ROOT / m for m in re.findall(r"open\('(tests/test_\w+\.py)'", t) if 'exec(' in t]
    texts = [t] + [_text(p) for p in pre]
    names = sorted({n for x in texts for n in re.findall(r'\b([A-Z][A-Z0-9]*_BOARD)\b', x)} - {'ATLAS_BOARD'})
    if not names: return [], None
    look = texts + ([_text(ROOT / 'tests' / 'memmodel.py')] if re.search(r'(?m)^\s*(from|import)\s+memmodel\b', t) else [])
    defaults = {m.group(1) for x in look for n in names for m in re.finditer(r"environ(?:\.get|\.setdefault)\(\s*'%s'\s*,\s*'([\w-]+)'" % n, x)}
    return names, (defaults.pop() if len(defaults) == 1 else None)


def board_jobs(suites):
    out, bs = [], boards()
    for s in suites:
        names, dflt = board_vars(s)
        for b in bs:
            if names and b != dflt:
                out.append(job(s, '%s [%s=%s]' % (s.stem, names[0] if len(names) == 1 else '+'.join(names), b), env={n: b for n in names}, stem=s.stem))
    return out


_live = {}
def live_switches():
    if 'x' not in _live:
        t = '\n'.join(_text(f) for d in ('src', 'boards') for f in (ROOT / d).rglob('*') if f.suffix.lower() in ('.asm', '.inc'))
        _live['x'] = set(BUG_RE.findall(t))
    return _live['x']


BUG_RE = re.compile(r'(?:(?<=-D)|\b)(BUG_[A-Z0-9_]*[A-Z0-9])\b')
DFORM_RE = re.compile(r'-D(BUG_[A-Z0-9_]*[A-Z0-9])\b')


def red_switches(path):
    """BUG_ switches a suite offers as command-line RED builds (its docstring takes `-DBUG_X`): those its docstring names, plus, when the docstring says
    `[-DBUG_...]`, those of docs/<suite>.md (the milestone table: tests/test_m9a.py -> docs/M9a.md); kept only while still in src/ or boards/ and not built by the
    suite itself (a quoted switch in its code is an in-suite RED).  -> (live, retired)"""
    text = _text(path); doc = _docstring(text)
    if '-DBUG_' not in doc: return [], []
    # D122 (2026-10-22): only a switch the docstring TAKES, written `-DBUG_X`, is a claim. A bare BUG_X is prose: test_m17_small's "NOT REPEATED HERE
    # (... BUG_M15_OROMCLN_ZLEN ...)" names the switches another suite owns, and the old rule (every BUG_ name) made two RED-MISSED rows of them.
    # Measured on m16 and m17: the change removes exactly those two and no other switch.
    names = set(DFORM_RE.findall(doc))
    want = path.stem[5:].lower() + '.md'
    for d in (ROOT / 'docs').glob('*.md') if '-DBUG_...' in doc and (ROOT / 'docs').is_dir() else []:      # `[-DBUG_...]`: the switches are in the milestone's table
        if d.name.lower() == want: names |= set(BUG_RE.findall(_text(d)))
    code = '\n'.join(l for l in _code(text).splitlines() if 'if False' not in l)      # a line under `if False` builds nothing (test_m5.py:56)
    names -= set(re.findall(r'''['"](?:-D)?(BUG_[A-Z0-9_]*[A-Z0-9])['"]''', code))      # a quoted switch in the code is a build the suite makes itself
    live = live_switches()
    return sorted(names & live), sorted(names - live)


# Derived RED rows that are not REDs of that suite: a stale row of the milestone table, measured 2026-10-21 (each passed every check on both boards).  premerge
# --list prints them; an entry the derivation no longer produces is printed as stale.  Each is a finding in the D120 loop report, not a silent skip.
RED_NOT_FOR = {
    ('test_m9a', 'BUG_REINIT_PIC_ON_05'): 'docs/M9a.md:42 predates M14 A3 (D69 item 2): re-initialising both 8259s at code 05h is now required (R1b reversed); '
                                          'the switch is test_m14_g2\'s RED with -DM14_NO_G2.  62/62 PASS on both boards',
    ('test_m9e', 'BUG_INITWIPE'): 'docs/M9e.md:37 ties it to check F3 of the M9e floppy fix, which is tests/test_floppy_m6b.py F3, not tests/test_m9e.py; test_floppy_m6b claims and kills it (D122 item 5, 2026-10-22: F3 fails on 720 KB in 1.44 and 360 KB in 1.2).  test_m9e: 28/28 PASS on both boards',
    ('test_m9e', 'BUG_NO_TO_RESET'): 'docs/M9e.md:37 ties it to check F4 (a fake FDC that hangs in FORMAT TRACK), not in tests/test_m9e.py; test_m15_safehw_dyn builds it itself.  28/28 PASS on both boards',
}


# D155 E (2026-10-24): the FAIL lines each deliberate RED produces inside its suite's own run; tests/test_m17_redbaseline.py requires the sum per suite to equal
# tools/smoke-baseline.json's `failed` for the row, in both directions.  A key is a RED switch, or a value define written as it is passed (`M14_E1_FIX=0` for
# -DM14_E1_FIX=0): a named entry, never a pattern.  Key '*' = the suite's total where the per-RED split was not counted.  Counted from a run of the suite
# (command: python tests/<suite>.py | grep -c '^FAIL'): test_m17_bounded, test_m17_dmamask (split by the RED tag in each FAIL line) and test_m14_e1 (premerge
# log 20261024-113633).  The other totals are the baseline's frozen counts, not re-counted here (the premerge log agrees for all but test_m12_ivt, 16 vs 13).
RED_LINES = {
    'test_m11': {'*': 22},
    'test_m11_serial': {'*': 7},
    'test_m11b': {'*': 33},
    'test_m12_crc': {'*': 12},
    'test_m12_d59': {'*': 23},      # 2026-10-26: 27 until FD-18 (51bd6ff): its D1 rows now pass inside the BUG_D59_HD_LATE and BUG_D59_ONESCAN builds (both REDs still caught)
    'test_m12_ivt': {'*': 13},
    'test_m12_ivt_timer': {'*': 4},
    'test_m13_iochk': {'BUG_NO_P61_CLEAR': 3, 'BUG_M18_HWCHK_LATE61': 1},      # D240 item 3 (2026-10-28): LATE61 fails I3 only; was {'*': 3}
    'test_m13_kbc': {'*': 6},
    'test_m13_tierb': {'*': 5},
    'test_m14_e1': {'M14_E1_FIX=0': 6},
    'test_m14_g2': {'*': 58},      # 2026-10-25, M18 SV-12 (D172): A3's RED rows now -DM18_NO_SV12 and -DM14_NO_G2 (was 57, 2026-10-24, lane fix-pm628-g2, after the B1-15 A6 rewrite 454569a): python tests/test_m14_g2.py | grep -c '^FAIL'
    'test_m14_g5': {'*': 36},      # 2026-12-28: 37 until the issue 12 fix: cmos_rd turns interrupts off itself, so A20-7 (a bounded IF = 0 span) now passes in the -DM14_NO_G5 build; its named REDs are all still caught
    'test_m17_beep': {'M17_NO_POSTBEEP': 16, 'BUG_M17_BEEP_ALWAYS': 12, 'BUG_M17_BEEP_EARLY': 12, 'BUG_M17_BEEP_ENABLE': 12, 'BUG_M17_BEEP_NOBOUND': 16, 'BUG_M17_BEEP_NORESTORE': 16, 'BUG_M17_BEEP_NUMFF': 14, 'BUG_M17_BEEP_SHORT': 14},      # B2-16, counted on d63e4ad; NORESTORE 12 -> 16 on f6d3e72 (2026-10-28: the harness reads 61h bits 0-1 back, so it also fails BP8/BP9)
    'test_m17_bounded': {'M17_NO_BOUNDED': 12, 'BUG_M17_BOUNDED_TINY': 10},      # 6 + 5 per board, two boards
    'test_m17_dmamask': {'M17_NO_DMAMASK': 8, 'BUG_M17_DMA_ONE': 8, 'BUG_M17_DMA_SLAVE': 2, 'BUG_M17_DMA_NO04': 2, 'BUG_M17_DMA_PIC': 2},
    'test_setup': {'*': 29},
}


def red_jobs(suites):
    """one job per command-line RED; a suite with its own RED driver (tests/<x>_red.py for tests/test_<x>.py, e.g. tests/c1_red.py) is left to that driver"""
    out = []
    for s in suites:
        if (s.parent / (s.stem[5:] + '_red.py')).is_file(): continue
        for n in red_switches(s)[0]:
            if (s.stem, n) in RED_NOT_FOR: continue
            out.append(job(s, '%s -D%s' % (s.stem, n), args=('-D' + n,), kind='red', stem=s.stem))
    return out


def self_jobs():
    out = []
    if (ROOT / 'tools' / 'm16_test_selftest.py').is_file(): out.append(job(ROOT / 'tools' / 'm16_test_selftest.py', 'm16_test_selftest'))
    if (ROOT / 'tools' / 'smoke.py').is_file(): out.append(job(ROOT / 'tools' / 'smoke.py', 'smoke --selftest', args=('--selftest',), kind='tool', stem='smoke_selftest'))
    if (ROOT / 'tools' / 'floorcheck.py').is_file(): out.append(job(ROOT / 'tools' / 'floorcheck.py', 'floorcheck --build', args=('--build',), kind='tool', stem='floorcheck'))
    return out


def extra_jobs(suites):
    """the derived extras of premerge, in a fixed order"""
    c1 = [job(ROOT / 'tests' / 'c1_red.py', 'c1_red', of='test_c1', fast=False)] if (ROOT / 'tests' / 'c1_red.py').is_file() else []
    # D250 item 11 (the owner's AR-69): the E1DIAG functional REDs (86Box pb286, tools/e1/e1diag86.py: exit 0 every variant as expected, 1 otherwise, 2 could not
    # run) join the gate, premerge only.  Its nine variants' own caps sum to 11,100 s (2026-10-30: the third field of each VARIANTS row in that file, counted
    # and summed with re.findall), plus a pb686 build per variant, so it gets E1DIAG86_TIMEOUT, not HEAVY_TIMEOUT.
    e1 = [job(ROOT / 'tools' / 'e1' / 'e1diag86.py', 'e1diag86', kind='tool', stem='e1diag86', of='test_m18_e1diag', fast=False, timeout=E1DIAG86_TIMEOUT)] \
        if (ROOT / 'tools' / 'e1' / 'e1diag86.py').is_file() else []
    return board_jobs(suites) + red_jobs(suites) + c1 + e1 + self_jobs()


def load_timings():
    try: return json.loads(TIMINGS.read_text())
    except Exception: return {}


def load_expected_fail():
    """{suite stem: number of deliberate FAIL lines at exit 0} from the smoke baseline (s0/<stem>.failed)"""
    try: rows = json.loads(BASELINE.read_text(encoding='utf-8'))['rows']
    except Exception: return {}
    return {k[3:]: v.get('failed', 0) for k, v in rows.items() if k.startswith('s0/') and isinstance(v, dict)}


CNR_LINE = re.compile(r'(?im)^could[- ]not[- ]run\b.*$')
PROBLEM_LINE = re.compile(r'(?i)^(FAIL|could[- ]not[- ]run)\b')


def problem_lines(out):
    """the FAIL and COULD-NOT-RUN lines of an output, whitespace collapsed: what an inherited row is matched on"""
    return [' '.join(l.split()) for l in out.splitlines() if PROBLEM_LINE.match(l)]


PLANTED = 'FAIL line(s) are planted faults, caught (not failures)'


def classify(out, rc, timed_out, timeout, expect_fail=0):
    npass = len(re.findall(r'(?m)^PASS', out)); nfail = len(re.findall(r'(?m)^FAIL', out))
    cnr = CNR_LINE.findall(out)
    last = ' '.join(out.strip().splitlines()[-1:])[:140]
    m = dict(passed=npass, failed=nfail, cnr=len(cnr), rc=rc)
    if timed_out: return FAIL, 'timeout after %d s' % timeout, m
    if npass == 0 and re.search(r'ModuleNotFoundError|No module named|nasm.*(not found|cannot find)|FileNotFoundError', out):
        return CNR, 'could not start: ' + last, m
    if nfail and rc != 0: return FAIL, 'exit %d, %d FAIL lines' % (rc, nfail), m
    if nfail != (expect_fail or 0):
        return FAIL, 'exit %d with %d FAIL line(s); tools/smoke-baseline.json records %d deliberate RED line(s) for this suite' % (rc, nfail, expect_fail or 0), m
    # past the two checks above, any FAIL line is one of the recorded deliberate ones: say so, unless the suite did not end well
    note = '; %d %s' % (nfail, PLANTED) if nfail and rc == 0 and npass else ''
    if note: m['planted'] = nfail
    if cnr: return CNR, '%d COULD-NOT-RUN line(s): %s%s' % (len(cnr), cnr[0][:100], note), m
    if npass == 0:
        if rc != 0: return FAIL, 'exit %d before any PASS line: %s' % (rc, last), m
        return CNR, 'rc 0 and zero PASS lines (empty population is not a pass)', m
    if rc != 0: return FAIL, 'exit %d' % rc, m
    return PASS, '%d PASS%s' % (npass, note), m


def classify_red(out, rc, timed_out, timeout, sw):
    """a suite run on a RED build: caught = its checks ran and printed FAIL lines, and it exited non-zero (a crash after FAIL lines still counts: the
    checks saw the bug); no PASS and no FAIL line at all is a build or start failure, not a caught RED"""
    st, d, m = classify(out, rc, timed_out, timeout)
    if st == CNR: return CNR, 'RED %s could not run: %s' % (sw, d), m
    if timed_out: return FAIL, 'RED %s: %s' % (sw, d), m
    if m['failed'] and rc != 0: return PASS, 'RED %s caught: exit %d, %d FAIL line(s)' % (sw, rc, m['failed']), m
    if not m['passed'] and not m['failed']: return FAIL, 'RED %s did not run its checks (exit %d, no PASS or FAIL line: a broken build is not a caught RED): %s' % (sw, rc, d), m
    return FAIL, 'RED-MISSED: the build with %s %s' % (sw, 'passed every check (exit 0)' if rc == 0 and not m['failed'] else 'gave exit %d with %d FAIL line(s)' % (rc, m['failed'])), m


def classify_tool(out, rc, timed_out, timeout, name):
    m = dict(passed=len(re.findall(r'(?m)^PASS', out)), failed=len(re.findall(r'(?m)^FAIL', out)), rc=rc)
    last = ' '.join(out.strip().splitlines()[-1:])[:140]
    if timed_out: return FAIL, 'timeout after %d s' % timeout, m
    if name.startswith('smoke --selftest') and rc == 0 and 'SELFTEST PASS' not in out: return CNR, 'exit 0 without the SELFTEST PASS line: ' + last, m
    return {0: PASS, 1: FAIL, 2: CNR}.get(rc, FAIL), 'exit %d: %s' % (rc, last), m


def classify_lint(out, rc):
    m = re.search(r'(\d+) violation\(s\) in (\d+) path\(s\)', out)
    if not m: return (CNR if rc else FAIL), 'no violation-count line: ' + out.strip()[-100:], {'rc': rc}
    v, n = int(m.group(1)), int(m.group(2))
    f = re.search(r'scanned (\d+) file\(s\)', out)
    if n == 0: return CNR, 'lint scanned zero paths', {'rc': rc}
    if not f or int(f.group(1)) == 0: return CNR, 'lint scanned %s file(s): an empty population is not CLEAN' % (f.group(1) if f else 'an unknown number of'), {'rc': rc}
    return (PASS if v == 0 and rc == 0 else FAIL), '%d violation(s) in %d path(s), %s file(s)' % (v, n, f.group(1)), {'violations': v, 'paths': n, 'files': int(f.group(1)), 'rc': rc}


# ------------------------------------------------------------------------------------------------ heavy lock
class HeavyLock:
    def __init__(self): self.mu = threading.Lock()
    def acquire(self, wait_s=1200):
        self.mu.acquire()
        if os.environ.get('M16_HEAVY_LOCK_HELD') == '1': return True
        t0 = time.time()
        while True:
            try: os.mkdir(LOCK); return True
            except FileExistsError:
                if time.time() - t0 > wait_s: self.mu.release(); return False
                time.sleep(5)
    def release(self):
        if os.environ.get('M16_HEAVY_LOCK_HELD') != '1':
            try: os.rmdir(LOCK)
            except OSError: pass
        self.mu.release()


# ------------------------------------------------------------------------------------------------ isolated working copy
def make_workdir(wd, rev=None):
    """A clone of this repository at rev (default: tools/treesnap.py's snapshot of this tree: HEAD, or a commit of the uncommitted changes).  results/ is a junction
    to this tree's results/.  D120 (2): before, the clone was HEAD with `ls-files -m -o` copied in, which lost staged changes."""
    wd = pathlib.Path(wd); rmtree(wd); wd.parent.mkdir(parents=True, exist_ok=True)
    rev = rev or treesnap.snapshot(ROOT)[0]
    git('clone', '--shared', '--no-checkout', '-q', str(ROOT), str(wd), check=True)
    git('config', 'core.sparseCheckout', 'true', cwd=wd)
    (wd / '.git' / 'info').mkdir(exist_ok=True)
    (wd / '.git' / 'info' / 'sparse-checkout').write_text('/*\n!/results/\n')
    git('checkout', '-q', '--detach', rev, cwd=wd, check=True)
    if (ROOT / 'results').is_dir():
        subprocess.run(['cmd', '/c', 'mklink', '/J', str(wd / 'results'), str(ROOT / 'results')], capture_output=True, check=True)
    return wd


def run_one(root, path, timeout, tmp=None, defs=(), env_extra=None, kind='suite', name='', expect_fail=0):
    """Run one job with cwd = root; returns dict(status, detail, seconds, metrics, lines, log)."""
    env = dict(os.environ, PYTHONIOENCODING='utf-8'); env.pop('ATLAS_NASM_DEFS', None)
    env.pop('M16_RUN_ROOT', None)      # 2026-10-22: a run root is this run's alone; a suite that starts its own run (m16_test_selftest S14) must claim its own
    env.update(env_extra or {})
    if tmp: env['TEMP'] = env['TMP'] = env['TMPDIR'] = str(tmp)
    t = time.time(); to = False
    try:
        pr = subprocess.Popen([PY, str(path), *defs], cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8', errors='replace', env=env)
    except OSError as e:
        return dict(status=CNR, detail='cannot start: %s' % e, seconds=0.0, metrics={}, lines=['cannot start'], log='')
    try:
        so, se = pr.communicate(timeout=timeout)
        out, rc = so + se, pr.returncode
    except subprocess.TimeoutExpired:
        # 2026-10-22: killing the python child alone left test_m16_bench's bash/fake_opd grandchildren running, holding the worker copy open,
        # and the run then died in cleanup before its summary. Kill the whole tree.
        to = True; rc = -999
        kill_tree(pr)
        try: so, se = pr.communicate(timeout=60)
        except subprocess.TimeoutExpired: so, se = '', ''
        out = (so or '') + (se or '')
    sec = time.time() - t
    if kind == 'lint' or pathlib.Path(path).name == 'lint_bda.py': st, d, m = classify_lint(out, rc)
    elif kind == 'red': st, d, m = classify_red(out, rc, to, timeout, ' '.join(defs))
    elif kind == 'tool': st, d, m = classify_tool(out, rc, to, timeout, name)
    else: st, d, m = classify(out, rc, to, timeout, expect_fail)
    norm = out
    for s in {str(root), str(root).replace('\\', '/'), str(pathlib.Path(root).resolve())}:
        norm = norm.replace(s, '<tree>')
    lines = problem_lines(norm) if st != PASS else []
    return dict(status=st, detail=d, seconds=round(sec, 1), metrics=m, lines=lines or ([d] if st != PASS else []), log=out)


def kill_tree(pr):
    """kill a child and every process under it (taskkill /T on Windows)"""
    if os.name == 'nt':
        subprocess.run(['taskkill', '/T', '/F', '/PID', str(pr.pid)], capture_output=True)
    try: pr.kill()
    except OSError: pass


# ------------------------------------------------------------------------------------------------ the runner
def pid_alive(pid):
    try:
        r = subprocess.run(['tasklist', '/FI', 'PID eq %d' % pid, '/NH'], capture_output=True, text=True) if os.name == 'nt' else None
        return (str(pid) in r.stdout) if r else (os.kill(pid, 0) is None)
    except Exception: return False


def claim_root():
    """A work root of this run alone: <parent of WORK>/run-<stamp>-<pid>, with a run.lock holding our pid.  A root whose run.lock names a live pid is refused.
    Nothing outside the root is ever deleted (2026-10-20: a shared fixed path let a second run wipe a premerge in flight)."""
    root = pathlib.Path(os.environ['M16_RUN_ROOT']) if os.environ.get('M16_RUN_ROOT') else WORK.parent / ('run-%s-%d' % (time.strftime('%Y%m%d-%H%M%S'), os.getpid()))
    lk = root / 'run.lock'
    if lk.is_file():
        try: other = int(lk.read_text().strip())
        except Exception: other = 0
        if other and other != os.getpid() and pid_alive(other): raise SystemExit('refused: work root %s is held by live pid %d' % (root, other))
    root.mkdir(parents=True, exist_ok=True); lk.write_text(str(os.getpid()))
    return root


def run_suites(paths, workers, isolate, out_dir, defs=(), timeout=None, label='run', heavy_serial=True, timeout_scale=1.0):
    """paths: suite paths or job dicts.  Returns (list of result dicts in input order, wall seconds)."""
    jobs = [as_job(p) for p in paths]
    out_dir = pathlib.Path(out_dir); (out_dir / 'logs').mkdir(parents=True, exist_ok=True)
    tim = load_timings(); exp = load_expected_fail()
    def heavy(j): return j['stem'] in HEAVY
    def est(j): return tim.get(j['name'], tim.get(j['stem'], {})).get('seconds', 30 if not heavy(j) else 600)
    pending = sorted(range(len(jobs)), key=lambda i: -est(jobs[i]))      # longest first: the best packing for a fixed worker count
    results = [None] * len(jobs)
    state = threading.Lock(); hl = HeavyLock(); free = []
    workers = max(1, min(workers, len(jobs)))
    WORK_, TMPROOT_ = (None, None)
    t0 = time.time()
    global RUN_START                 # M17-H1 (2026-10-23): fixed once, before anything runs; summarise() reports this, not the tree at the end
    snap, was_dirty = treesnap.snapshot(ROOT)
    RUN_START = dict(commit=relcheck.head7(ROOT), tree=snap, dirty=was_dirty)
    if isolate:
        RUN_ROOT = claim_root()      # unique per run; this run deletes only what is under it
        WORK_, TMPROOT_ = RUN_ROOT / 'dw', RUN_ROOT / 'wt'
        for i in range(workers): (TMPROOT_ / ('k%d' % i)).mkdir(parents=True, exist_ok=True)
        print('[%s] preparing %d working copies of %s (%s) under %s ...' % (label, workers, snap[:7], 'working-tree snapshot' if was_dirty else 'HEAD', WORK_), flush=True)
        with cf.ThreadPoolExecutor(workers) as ex:
            dirs = list(ex.map(lambda i: make_workdir(WORK_ / ('k%d' % i), snap), range(workers)))
        free = list(dirs); print('[%s] copies ready in %.0f s' % (label, time.time() - t0), flush=True)
    t1 = time.time()
    def worker(slot):
        wd = free[slot] if isolate else ROOT
        while True:
            with state:
                i = pending.pop(0) if pending else None
            if i is None: return
            j = jobs[i]; p = j['path']; name = j['name']; h = heavy(j)
            h_lock = h and heavy_serial        # heavy_serial False = the caller holds the lock for the whole run and heavy suites share the workers
            if h_lock and not hl.acquire():
                r = dict(status=CNR, detail='heavy lock not obtained within 20 min', seconds=0.0, metrics={}, lines=['heavy lock not obtained'], log='')
            else:
                try:
                    # a job inside this tree is run from the worker's copy; a fixture elsewhere runs where it is
                    try: rp = wd / p.resolve().relative_to(ROOT)
                    except ValueError: rp = p
                    if isolate: shutil.rmtree(wd / 'build', ignore_errors=True)      # build/ is private to the worker but not to the suites that run in it one after another: each starts from an empty one (test_m14_verify_noa15 failed once on a manifest an earlier suite had left)
                    plain = j['kind'] == 'suite' and not j['args'] and not j['env']
                    r = run_one(wd, rp, int(timeout_scale * (timeout or j.get('timeout') or max(HEAVY_TIMEOUT if (h or j['stem'] in LONG) else DEFAULT_TIMEOUT, int(4 * est(j))))), tmp=(TMPROOT_ / wd.name) if isolate else None,
                                defs=tuple(defs) + j['args'], env_extra=j['env'], kind=j['kind'], name=name, expect_fail=exp.get(j['stem'], 0) if plain else 0)
                finally:
                    if h_lock: hl.release()
            r['name'] = name; r['heavy'] = h
            (out_dir / 'logs' / (re.sub(r'[^\w.=+-]+', '_', name) + '.log')).write_text(r.pop('log'), encoding='utf-8')
            results[i] = r
            print('  %-13s %-26s %6.1f s  %s' % (r['status'], name, r['seconds'], r['detail'][:90]), flush=True)
    try:
        with cf.ThreadPoolExecutor(workers) as ex:
            for f in [ex.submit(worker, k) for k in range(workers)]: f.result()
    finally:
        if isolate:
            for d in free:
                try: rmtree(d)
                except OSError as e:      # the results are in; a copy still held open is reported, not fatal (2026-10-22)
                    print('[%s] NOTE: could not remove worker copy %s: %s; left for a later clean' % (label, d, e), flush=True)
            shutil.rmtree(TMPROOT_, ignore_errors=True)
            shutil.rmtree(RUN_ROOT, ignore_errors=True)
    return results, time.time() - t1


def load_inherited():
    try: return {r['suite']: r for r in json.loads(INHERITED.read_text(encoding='utf-8'))['suites']}
    except Exception: return {}


def summarise(results, wall, mode, out_dir, extra=None, inherited=None):
    """inherited: {suite: {status, reason, lines}}.  A row is INHERITED when its status equals the recorded status AND each of its FAIL / COULD-NOT-RUN lines is one
    of the recorded lines (D120 (4)); a new line, or another status, is a real result.  Exit: 1 any FAIL; 2 any COULD-NOT-RUN or INHERITED row; 0 all PASS.
    The closure condition (D120 (4)) holds on exit 0, or on exit 2 when every non-PASS row is INHERITED."""
    inherited = inherited or {}
    def inh(r):
        row = inherited.get(r['name']) if r else None
        return bool(row) and r['status'] != PASS and row['status'] == r['status'] and set(r.get('lines') or ['?']) <= set(row.get('lines', []))
    c = {s: sum(1 for r in results if r and r['status'] == s and not inh(r)) for s in (PASS, FAIL, CNR)}
    c[INH] = sum(1 for r in results if inh(r))
    serial = sum(r['seconds'] for r in results if r)
    if RUN_START:                    # M17-H1: what the run tested is the snapshot taken when its copies were made (run_suites), not the tree now
        st = dict(RUN_START, snapshot_at='start')
    else:
        snap = treesnap.snapshot(ROOT)
        st = dict(commit=relcheck.head7(ROOT), tree=snap[0], dirty=snap[1], snapshot_at='end')
    doc = dict(mode=mode, commit=st['commit'], dirty=st['dirty'], tree=st['tree'], snapshot_at=st['snapshot_at'],
               wall_s=round(wall, 1), sum_of_suite_s=round(serial, 1), counts=c, results=results, **(extra or {}))
    code = 1 if c[FAIL] else (2 if (c[CNR] or c[INH]) else 0)
    closure = code == 0 or (code == 2 and not c[CNR])
    doc.update(exit=code, closure_condition=closure)
    pathlib.Path(out_dir, 'results.json').write_text(json.dumps(doc, indent=1), encoding='utf-8')
    print('\n==== %s: PASS %d | FAIL %d | COULD-NOT-RUN %d | INHERITED %d   wall %.0f s (sum of suite times %.0f s)   results: %s' % (mode, c[PASS], c[FAIL], c[CNR], c[INH], wall, serial, pathlib.Path(out_dir, 'results.json')))
    for r in results:
        if r and r['status'] != PASS:
            if inh(r): print('  %-13s %s (%s): %s' % (INH, r['name'], r['status'], inherited[r['name']]['reason']))
            else:
                print('  %-13s %s: %s' % (r['status'], r['name'], r['detail']))
                row = inherited.get(r['name'])
                if row and row['status'] == r['status']:
                    print('                inherited row does not cover: %s' % ' | '.join(sorted(set(r.get('lines') or []) - set(row.get('lines', []))))[:400])
    for r in results:
        if r and r['status'] == PASS and r['name'] in inherited:
            print('  STALE-INHERITED %s now PASS: remove its row from tools/m16_inherited.json' % r['name'])
    print('closure condition (D120 (4): exit 0, or exit 2 with every COULD-NOT-RUN inherited): %s' % ('MET' if closure else 'NOT MET'))
    return code


def new_out(a, tag):
    d = pathlib.Path(a.out) if a.out else pathlib.Path(tempfile.gettempdir()) / 'm16_test' / (time.strftime('%Y%m%d-%H%M%S') + '-' + tag)
    d.mkdir(parents=True, exist_ok=True); return d


# ------------------------------------------------------------------------------------------------ fast: the changed-area map
def changed_files(since):
    names = set()
    for args in (['diff', '--name-only', since], ['ls-files', '-o', '--exclude-standard']):
        names |= set(filter(None, git(*args).stdout.splitlines()))
    return sorted(n for n in names if (ROOT / n).exists() or n.startswith(('src/', 'tools/', 'tests/', 'boards/')))


_cache = {}
def suite_info(p):
    if p not in _cache:
        t = pathlib.Path(p).read_text(encoding='utf-8', errors='replace')
        _cache[p] = (t.replace(chr(92) * 2, '/').replace(chr(92), '/'), tool_imports(t), t)
    return _cache[p]


def tool_imports(text):
    """tools/ modules and tests/ helpers a suite imports (the import names, resolved to files that exist)."""
    mods = set(re.findall(r'(?m)^\s*(?:import|from)\s+([A-Za-z_][\w]*)', text)) | set(re.findall(r"spec_from_file_location\([^,]+,\s*[^)]*?['\"/]([\w\-]+)\.py", text))
    out = set()
    for m in mods:
        for d in ('tools', 'tests'):
            if (ROOT / d / (m + '.py')).is_file(): out.add('%s/%s.py' % (d, m))
    return out


def suites_for(changed, suites, stem_match=True):
    """-> (set of suite stems, notes).  A suite is chosen when its text names the changed file (path, basename, or an enclosing directory of two or more
    components) or imports the changed tools module.  A changed file that selects no suite and no self-test is listed in notes (the global guards still run)."""
    chosen, notes = set(), []
    for f in changed:
        hit = set()
        if re.fullmatch(r'tests/test_[\w]+\.py', f):
            hit.add(pathlib.Path(f).stem)
        base = pathlib.PurePosixPath(f).name; parts = f.split('/'); stem = pathlib.PurePosixPath(f).stem if f.startswith(('src/', 'boards/')) else ''
        dirs = ['/'.join(parts[:k]) + '/' for k in range(2, len(parts))]
        for s in suites:
            t2, imps, raw = suite_info(s)
            if f in t2 or base in t2 or any(d in t2 for d in dirs) or (f.endswith('.py') and f in imps) or \
               (f.startswith('boards/') and ('boards/' + parts[1]) in t2) or (stem_match and len(stem) >= 4 and re.search(r'(?<![\w])' + re.escape(stem) + r'(?![\w])', raw, re.I)):
                hit.add(s.stem)
        if not hit and f not in NO_SUITE and not f.startswith(('docs/', 'results/', 'kb/')) and not f.endswith('.md') and not any(rx.match(f) for _n, rx in SELF_MAP if not _n.startswith('floor')):
            notes.append(f)
        chosen |= hit
    return chosen, notes


def cheap_default(suites, k=6):
    tim = load_timings()
    cand = [s.stem for s in suites if s.stem not in HEAVY and s.stem in tim and tim[s.stem]['status'] == PASS and not s.stem.startswith('test_m16_')]
    return set(sorted(cand, key=lambda n: tim[n]['seconds'])[:k]) if cand else {'test_spdx'}


def fast_select(ch, suites, heavy_ok=False, ceiling=FAST_CEILING, budget=None, tim=None):
    """-> (selected stems, excluded [(stem, reason)], unmatched files, build-sanity stems).  Pure function of the change list, the suite texts and the timings."""
    tim = load_timings() if tim is None else tim
    def t(n): return tim.get(n, {}).get('seconds')
    def cost(n): return t(n) if t(n) is not None else 30
    sel, notes = suites_for(ch, suites)
    direct, _ = suites_for(ch, suites, stem_match=False)
    code = [f for f in ch if not f.startswith(('docs/', 'results/', 'kb/')) and not f.endswith('.md') and not any(rx.match(f) for n, rx in SELF_MAP if not n.startswith('floor'))]
    sanity = cheap_default(suites) if any(f.startswith(('src/', 'boards/', 'tools/')) for f in ch) and len(notes) < len(code) else set()
    sel |= sanity
    sel -= set(GUARDS) | set(FAST_GUARDS)
    excl = []
    for n in sorted(sel):
        if n in HEAVY and not heavy_ok: excl.append((n, 'heavy suite, needs the lock (%s s)' % (t(n) or '?')))
        elif ceiling and n not in HEAVY and t(n) is not None and t(n) > ceiling: excl.append((n, '%.0f s > %d s ceiling' % (t(n), ceiling)))
    sel -= {n for n, _ in excl}
    if budget is None: budget = FAST_BUDGET_CORE if any(CORE_RE.match(f) for f in ch) else FAST_BUDGET
    if ceiling:      # time budget: drop the stem-only (weakest) matches first, longest first, then direct matches, longest first
        total = sum(cost(n) for n in sel)
        for n in sorted(sel - sanity, key=lambda n: (n in direct, -cost(n), n)):
            if total <= budget: break
            total -= cost(n); sel.discard(n)
            excl.append((n, '%.0f s; over the %d s budget (%s match)' % (cost(n), budget, 'direct' if n in direct else 'stem-only')))
    return sel, excl, notes, sanity


def fast_extras(ch, sel, suites, ceiling=FAST_CEILING, budget=None, tim=None):
    """the derived extras a fast run adds for the chosen suites (board variants, RED builds, c1_red) and the changed paths (self-tests, floor), within the ceiling and
    what is left of the budget.  -> (jobs, excluded [(name, reason)])"""
    tim = load_timings() if tim is None else tim
    def cost(j): return tim.get(j['name'], tim.get(j['stem'], {})).get('seconds', 30)
    if budget is None: budget = FAST_BUDGET_CORE if any(CORE_RE.match(f) for f in ch) else FAST_BUDGET
    left = budget - sum(tim.get(n, {}).get('seconds', 30) for n in sel)
    selfs = {j['name'] for j in self_jobs()}
    picked = [j for j in extra_jobs(suites) if j['of'] in sel and j['name'] not in selfs]
    picked += [j for j in self_jobs() if any(rx.match(f) for n, rx in SELF_MAP if n == j['name'] for f in ch)]
    out, excl = [], []
    for j in picked:
        if not j['fast']: excl.append((j['name'], 'premerge only (%s)' % j['path'].name))
        elif ceiling and cost(j) > ceiling: excl.append((j['name'], '%.0f s > %d s ceiling' % (cost(j), ceiling)))
        elif ceiling and cost(j) > left: excl.append((j['name'], '%.0f s; over the %d s budget' % (cost(j), budget)))
        else: out.append(j); left -= cost(j)
    return out, excl


def cmd_fast(a):
    suites = discover(); by = {s.stem: s for s in suites}
    ch = sorted(a.files.split(',')) if a.files else changed_files(a.since)
    sel, excl, notes, sanity = fast_select(ch, suites, a.heavy, a.ceiling, a.budget)
    xj, xexcl = fast_extras(ch, sel, suites, a.ceiling, a.budget)
    inh = load_inherited()
    paths = [by[n] for n in sorted(sel) if n in by]
    print('[fast] changed since %s: %d file(s); %d change-specific suite(s) and %d derived job(s) selected (ceiling %s s)' % (a.since, len(ch), len(sel), len(xj), a.ceiling or 'off'))
    for f in notes: print('[fast] WARNING: %s matches no suite: only the global guards cover it. Run premerge before merging.' % f)
    for f in ch:
        if f in NO_SUITE: print('[fast] INFO: %s has no suite on purpose: %s' % (f, NO_SUITE[f]))
    for n, why in excl + xexcl: print('[fast] premerge-only: %s, %s' % (n, why))
    glist = [ROOT / 'tools' / 'lint_bda.py'] + [by[n] for n in FAST_GUARDS + GUARDS[:1] if n in by]
    for g in FAST_GUARDS + GUARDS[:1]:
        if g not in by: print('[fast] guard tests/%s.py: not present' % g)
    jobs = [as_job(p) for p in glist if p.is_file()] + [as_job(p) for p in paths if p not in glist] + xj
    extra = []
    ident = ROOT / 'tests' / 'test_m16_identity.py'
    if ident.is_file(): extra.append(ident)
    else: print('[fast] tests/test_m16_identity.py: not present yet')
    if a.list:
        print('\n'.join([j['name'] for j in jobs] + [p.stem for p in extra])); return 0
    if not jobs and not extra:
        print('[fast] nothing to run'); return 0
    out = new_out(a, 'fast'); res = []; wall = 0.0
    if jobs:
        res, wall = run_suites(jobs, a.workers, a.workers > 1, out, label='fast')
    for p in extra:     # the identity checker in its fast form: it builds this tree's working-tree snapshot (D120 (2)), so an uncommitted src edit is seen
        t0 = time.time(); r = run_one(ROOT, p, DEFAULT_TIMEOUT, defs=('--fast',)); r['name'] = p.stem + ' --fast'; r['heavy'] = False; r.pop('log'); res.append(r); wall += time.time() - t0
        print('  %-13s %-26s %6.1f s  %s' % (r['status'], r['name'], r['seconds'], r['detail'][:90]))
    return summarise(res, wall, 'fast', out, dict(since=a.since, changed=ch, premerge_only=[dict(suite=n, reason=w) for n, w in excl + xexcl], unmatched=notes), inherited=inh)


def cmd_premerge(a):
    suites = discover(a.tests_dir)
    if a.only: suites = [s for s in suites if s.stem in set(a.only.split(','))]
    if not suites:
        print('REFUSED: no test_*.py found: an empty population is a refusal, not a pass'); return 3
    jobs = [as_job(s) for s in suites]
    if not a.tests_dir:
        jobs += [j for j in extra_jobs(suites) if not a.only or j['of'] in set(a.only.split(','))]
        if not a.only and (ROOT / 'tools' / 'lint_bda.py').is_file(): jobs.append(as_job(ROOT / 'tools' / 'lint_bda.py'))
    if a.list:
        print('\n'.join(j['name'] for j in jobs))
        derived = set()
        for s in suites:
            live, gone = red_switches(s)
            derived |= {(s.stem, n) for n in live}
            if gone: print('# %s: RED switch(es) named in its docstring or docs but no longer in src/ (not run): %s' % (s.stem, ' '.join(gone)))
        for k, why in sorted(RED_NOT_FOR.items()):
            print('# %s -D%s: %s: %s' % (k[0], k[1], 'not run, not a RED of this suite' if k in derived else 'STALE entry of RED_NOT_FOR (no longer derived): remove it', why))
        print('# %d job(s): %d suite(s), %d derived' % (len(jobs), len(suites), len(jobs) - len(suites))); return 0
    out = new_out(a, 'premerge'); workers = a.workers
    for g in GUARDS:
        if not a.tests_dir and not (ROOT / 'tests' / (g + '.py')).is_file(): print('[premerge] tests/%s.py: not present yet' % g)
    # Heavy suites: with --serial or --heavy-serial each takes the lock alone.  Default (parallel): premerge holds the lock for the whole run, once, and the heavy
    # suites (pure Unicorn, one process each, private copies) run on separate workers.  This is the one deviation from "one heavy suite at a time" and it is in the report.
    held = False
    if not a.serial and not a.heavy_serial and any(j['stem'] in HEAVY for j in jobs) and os.environ.get('M16_HEAVY_LOCK_HELD') != '1':
        t0 = time.time()
        while True:
            try: os.mkdir(LOCK); held = True; break
            except FileExistsError:
                if time.time() - t0 > 1200: print('COULD-NOT-RUN: heavy lock %s not obtained within 20 min' % LOCK); return 2
                time.sleep(5)
    try:
        res, wall = run_suites(jobs, workers, not a.serial, out, label='premerge', timeout=a.timeout, heavy_serial=bool(a.serial or a.heavy_serial), timeout_scale=a.timeout_scale)
    finally:
        if held:
            try: os.rmdir(LOCK)
            except OSError: pass
    if a.record_timings:
        old = load_timings(); old.update({r['name']: dict(seconds=r['seconds'], status=r['status']) for r in res})
        TIMINGS.write_text(json.dumps(dict(sorted(old.items())), indent=1) + '\n'); print('timings written to', TIMINGS)
    base = {}
    try: base = json.loads(BASELINE.read_text())['rows']
    except Exception: pass
    diffs = []
    for r in res:
        b = base.get('s0/' + r['name'], {}).get('metrics') or base.get('s0/' + r['name'], {})
        m = r['metrics']
        if r['status'] == PASS and 'passed' in b and (b.get('passed'), b.get('failed')) != (m.get('passed'), m.get('failed')):
            diffs.append('%s: baseline %s/%s, now %s/%s (advisory; the smoke baseline is the gate)' % (r['name'], b.get('passed'), b.get('failed'), m.get('passed'), m.get('failed')))
    if diffs: print('\ncount differences against tools/smoke-baseline.json (advisory):\n  ' + '\n  '.join(diffs))
    return summarise(res, wall, 'premerge' + (' (serial, in place)' if a.serial else ''), out, dict(workers=workers, count_diffs=diffs, timeout_scale=a.timeout_scale), inherited=None if a.tests_dir else load_inherited())


def cmd_closure(a):
    r = str(ROOT).replace('\\', '/')
    print('M16 closure: the one full qualification.  Run on a CLEAN tree at the commit being closed, holding the heavy lock for the whole of it (mkdir %s).' % LOCK)
    print('  1. python %s/tools/m16_test.py premerge                       # every S0 suite + board variants + RED builds + c1_red + self-tests + floor + lint;' % r)
    print('                                                                   # exit 0, or exit 2 with "closure condition ... MET" (every COULD-NOT-RUN inherited, D120 (4))')
    print('  2. python %s/tools/smoke.py                                   # S0 + S1 (86Box matrix, about 98 min); GREEN against tools/smoke-baseline.json' % r)
    print('  3. python %s/tools/m16_identity.py --jobs 4                   # identity checker, FULL form: every variant, "N of N identical"' % r)
    print('  4. python %s/tests/test_m16_arch.py                           # architecture guards (when present)' % r)
    print('Nothing here authorises a burn, a tag or a push.')
    return 0


def main(argv=None):
    sys.stdout.reconfigure(line_buffering=True)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest='cmd', required=True)
    f = sp.add_parser('fast'); f.add_argument('--since', default='HEAD'); f.add_argument('--list', action='store_true'); f.add_argument('--files', help='comma list of changed paths instead of git (testing, or a hand-picked area)'); f.add_argument('--heavy', action='store_true', help='also run heavy suites the changed files reach'); f.add_argument('--ceiling', type=int, default=FAST_CEILING, help='per-suite seconds above which a suite is premerge-only (0 = no ceiling, no budget)'); f.add_argument('--budget', type=int, help='summed suite seconds allowed (default %d, core %d)' % (FAST_BUDGET, FAST_BUDGET_CORE))
    f.add_argument('--workers', type=int, default=max(1, min(4, (os.cpu_count() or 2) - 1))); f.add_argument('--out')
    p = sp.add_parser('premerge'); p.add_argument('--workers', type=int, default=max(1, min(4, (os.cpu_count() or 2) - 1)))      # the owner 2026-10-21 (D121): about four concurrent test runs
    p.add_argument('--serial', action='store_true', help='one at a time in this tree (the measurement baseline; build/ is shared, so only with --workers 1)')
    p.add_argument('--heavy-serial', action='store_true', help='heavy suites one at a time (the lane rule taken literally); default: they overlap on separate workers while this run holds the lock')
    p.add_argument('--tests-dir', help='run the suites of this directory instead of tests/ (fixtures; no derived jobs, no inherited rows)'); p.add_argument('--only', help='comma list of suite stems (their derived jobs come with them)')
    p.add_argument('--list', action='store_true', help='print the job population and exit')
    p.add_argument('--timeout', type=int); p.add_argument('--record-timings', action='store_true'); p.add_argument('--out')
    p.add_argument('--timeout-scale', type=float, default=1.0, help='multiply every suite timeout (tests/test_cov.py --s0: suites run up to about 6x slower under the coverage hook); recorded in results.json')
    sp.add_parser('closure')
    a = ap.parse_args(argv)
    if a.cmd == 'premerge' and a.serial: a.workers = 1
    return dict(fast=cmd_fast, premerge=cmd_premerge, closure=cmd_closure)[a.cmd](a)


if __name__ == '__main__':
    sys.exit(main())
