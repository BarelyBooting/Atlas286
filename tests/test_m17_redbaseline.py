# SPDX-License-Identifier: MIT
"""D155 item E (the owner, 2026-10-24): baseline bookkeeping.  A suite that exits 0 with FAIL lines scores PASS in tools/m16_test.py only when tools/smoke-baseline.json
records that many deliberate (RED-build) FAIL lines for it (D120 (3)).  Evidence label: U (tool level: reads files, runs no suite, no emulator).
    python tests/test_m17_redbaseline.py        (a desk test, a few seconds)
The rule (exact since the coordinator's change of 2026-10-24): every RED registers the FAIL lines it produces in m16_test.RED_LINES ({suite: {switch or value define: lines}});
for every suite the sum must EQUAL the baseline's failed count (above or below fails), and:
  R1  the suite has at least one live RED (derived below, or a named RED_LINES key that the suite's text contains).  A baseline RED line with no registry RED fails.
  R2  a RED_LINES key naming something the suite does not contain is stale: fail.
  R3  the suite file exists.
The registry of a suite = the RED switches the suite takes or builds, derived and never typed:
  - quoted in its code, `'-DBUG_X'` / `'M17_NO_X'` (a build the suite makes itself), and
  - written `-DNAME` in its docstring (a command-line RED), which is what tools/m16_test.py red_switches() reads (its RED_NOT_FOR rows are removed),
  kept only while the switch is live: a BUG_ name in src/ or boards/, an M<n>_NO_ name in src/ or boards/ or in tools/m17_changes.json.
A bare name in prose is not a registered RED (the D122 rule of red_switches).
Driven both ways on fixtures (R-F1..R-F14): a baseline line with no registry RED must FAIL, a correct one must PASS.  The live check at the end runs the same function on
this tree and prints one FAIL line per flagged suite.
"""
import sys, re, json, pathlib, tempfile, shutil
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import m16_test as M

SW_RE = r'(?:BUG_[A-Z0-9_]*[A-Z0-9]|M\d+_NO_[A-Z0-9_]*[A-Z0-9])'
QUOTED = re.compile(r'''['"](?:-D)?(%s)['"]''' % SW_RE)
DFORM = re.compile(r'-D(%s)\b' % SW_RE)

tally = {'PASS': 0, 'FAIL': 0}
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:300])


def live_set(root):
    """switches that exist: BUG_ and M<n>_NO_ names in src/ and boards/, plus the M17 registry"""
    t = '\n'.join(M._text(f) for d in ('src', 'boards') for f in (root / d).rglob('*') if f.suffix.lower() in ('.asm', '.inc'))
    live = set(re.findall(r'\b(%s)\b' % SW_RE, t))
    try: live |= {s['switch'] for s in json.loads((root / 'tools' / 'm17_changes.json').read_text(encoding='utf-8'))['switches']}
    except (OSError, ValueError, KeyError): pass
    return live


def registry_reds(path, live, not_for=()):
    """-> sorted live RED switches of a suite file"""
    text = M._text(path)
    names = set(DFORM.findall(M._docstring(text))) | set(QUOTED.findall(M._code(text)))
    return sorted(n for n in names if n in live and (pathlib.Path(path).stem, n) not in not_for)


def judge(rows, tests_dir, live, not_for=(), red_lines=None):
    """-> (n_suites_judged, [(suite, reason)]).  Judged: every s0 row with failed > 0 and every suite in red_lines.
    Exact (D155 E): sum(red_lines[suite].values()) == the baseline's failed, in both directions."""
    red_lines = red_lines or {}
    bad, n = [], 0
    stems = {k[3:] for k, v in rows.items() if k.startswith('s0/') and isinstance(v, dict) and v.get('failed')} | set(red_lines)
    for stem in sorted(stems):
        base = (rows.get('s0/' + stem) or {}).get('failed') or 0
        reg = red_lines.get(stem, {}); tot = sum(reg.values()); n += 1
        f = pathlib.Path(tests_dir) / (stem + '.py')
        if not f.is_file(): bad.append((stem, 'baseline records %d RED line(s), registry %d, but the suite file does not exist' % (base, tot))); continue
        text = M._text(f)
        named = {k for k in reg if k != '*'}
        stale = sorted(k for k in named if k not in text)
        reds = sorted(set(registry_reds(f, live, not_for)) | (named - set(stale)))
        if base != tot: bad.append((stem, 'baseline records %d RED line(s), the registry sums to %d (%s)' % (base, tot, ', '.join('%s=%d' % kv for kv in sorted(reg.items())) or 'no entry')))
        elif stale: bad.append((stem, 'registry names %s, which the suite does not contain' % ', '.join(stale)))
        elif base and not reds: bad.append((stem, 'baseline records %d RED line(s) but the suite registers no RED' % base))
    return n, bad


# ---------------------------------------------------------------------------------------------- fixtures: the check driven both ways
tmp = pathlib.Path(tempfile.mkdtemp(prefix='redbaseline-'))
try:
    live = {'BUG_FIX_A', 'BUG_FIX_B', 'M17_NO_FIX'}
    def suite(name, doc, code=''):
        (tmp / (name + '.py')).write_text('"""%s"""\n%s\n' % (doc, code), encoding='utf-8')
    suite('test_f_ok', 'builds one RED', "build('-DBUG_FIX_A')")
    suite('test_f_none', 'no RED at all, only prose mentioning BUG_FIX_A', "print('PASS')")
    suite('test_f_two', 'two REDs: -DBUG_FIX_A and -DM17_NO_FIX')
    suite('test_f_dead', 'a RED that no longer exists in src', "build('-DBUG_GONE')")
    suite('test_f_clean', 'no baseline FAIL lines, has a RED that prints PASS RED', "build('-DBUG_FIX_B')")
    R = lambda **kw: {'s0/' + k: {'passed': 5, 'failed': v, 'rc': 0, 'cnr': 0} for k, v in kw.items()}
    ok4 = {'test_f_ok': {'BUG_FIX_A': 4}}
    n, bad = judge(R(test_f_ok=4), tmp, live, red_lines=ok4)
    check('R-F1 baseline 4 = registry 4 (equal): must PASS', n == 1 and not bad, bad)
    n, bad = judge(R(test_f_ok=5), tmp, live, red_lines=ok4)
    check('R-F2 baseline 5 above the registry sum 4: must FAIL', [s for s, _ in bad] == ['test_f_ok'], bad)
    n, bad = judge(R(test_f_ok=3), tmp, live, red_lines=ok4)
    check('R-F3 baseline 3 below the registry sum 4: must FAIL', [s for s, _ in bad] == ['test_f_ok'], bad)
    n, bad = judge(R(test_f_none=2), tmp, live)
    check('R-F4 a baseline RED line with no registry entry (prose naming only): must FAIL', [s for s, _ in bad] == ['test_f_none'], bad)
    n, bad = judge(R(test_f_none=2), tmp, live, red_lines={'test_f_none': {'*': 2}})
    check('R-F5 equal sums but the suite registers no RED at all: must FAIL', [s for s, _ in bad] == ['test_f_none'], bad)
    n, bad = judge(R(test_f_two=3), tmp, live, red_lines={'test_f_two': {'BUG_FIX_A': 2, 'M17_NO_FIX': 1}})
    check('R-F6 two REDs, 2 + 1 = baseline 3: must PASS', not bad, bad)
    n, bad = judge(R(test_f_dead=3), tmp, live, red_lines={'test_f_dead': {'*': 3}})
    check('R-F7 equal sums, the only RED is not live in src/: must FAIL', [s for s, _ in bad] == ['test_f_dead'], bad)
    n, bad = judge(R(test_f_gone=3), tmp, live, red_lines={'test_f_gone': {'*': 3}})
    check('R-F8 a baseline row whose suite file is missing: must FAIL', [s for s, _ in bad] == ['test_f_gone'], bad)
    n, bad = judge(R(test_f_clean=0), tmp, live)
    check('R-F9 failed 0 and no registry entry (a RED that prints PASS RED): must PASS, 0 judged', n == 0 and not bad, (n, bad))
    n, bad = judge(R(test_f_clean=0), tmp, live, red_lines={'test_f_clean': {'BUG_FIX_B': 2}})
    check('R-F10 registry sums 2 but the baseline has no RED line: must FAIL', [s for s, _ in bad] == ['test_f_clean'], bad)
    n, bad = judge(R(test_f_ok=4), tmp, live, red_lines={'test_f_ok': {'BUG_NOT_IN_SUITE': 4}})
    check('R-F11 a named entry the suite does not contain: must FAIL (stale)', [s for s, _ in bad] == ['test_f_ok'], bad)
    suite('test_f_val', 'value define RED', "build('-DFIX_X=0')")
    n, bad = judge(R(test_f_val=6), tmp, live, red_lines={'test_f_val': {'FIX_X=0': 6}})
    check('R-F12 a value-define RED named explicitly with its lines: must PASS', not bad, bad)
    n, bad = judge(R(test_f_ok=4, test_f_none=2), tmp, live, red_lines=ok4)
    check('R-F13 a mixed baseline: only the bad suite is named', [s for s, _ in bad] == ['test_f_none'], bad)
    n, bad = judge(R(test_f_ok=4), tmp, live, not_for={('test_f_ok', 'BUG_FIX_A')}, red_lines={'test_f_ok': {'*': 4}})
    check('R-F14 a RED listed in RED_NOT_FOR does not count as registered: must FAIL', [s for s, _ in bad] == ['test_f_ok'], bad)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

# ---------------------------------------------------------------------------------------------- the live tree
try: rows = json.loads(M.BASELINE.read_text(encoding='utf-8'))['rows']
except (OSError, ValueError, KeyError) as e: rows = None; print('COULD-NOT-RUN baseline unreadable:', e)
if rows is not None:
    live = live_set(ROOT)
    n, bad = judge(rows, ROOT / 'tests', live, M.RED_NOT_FOR, M.RED_LINES)
    if not live or n == 0: print('COULD-NOT-RUN empty population (live switches %d, baseline rows with RED lines %d)' % (len(live), n))
    for stem in ('test_m17_bounded', 'test_m17_dmamask'):          # the two that the premerge on 52acb2a flagged
        r = rows.get('s0/' + stem)
        check('R-L %s has a baseline row recording its deliberate RED lines' % stem, bool(r and r.get('failed')), r)
    for s, why in bad: check('R-L %s' % s, False, why)
    for k, v in sorted(rows.items()):
        if k.startswith('s0/') and isinstance(v, dict) and v.get('failed') and k[3:] not in {s for s, _ in bad}:
            check('R-L %s: %d baseline RED line(s), %d registered RED(s)' % (k[3:], v['failed'], len(registry_reds(ROOT / 'tests' / (k[3:] + '.py'), live, M.RED_NOT_FOR))), True)

print('RESULT %d PASS, %d FAIL' % (tally['PASS'], tally['FAIL']))
sys.exit(1 if tally['FAIL'] else 0)
