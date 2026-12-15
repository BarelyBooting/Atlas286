# SPDX-License-Identifier: MIT
"""Self-test of tools/m16_test.py: the runner must say FAIL, COULD-NOT-RUN and REFUSED, and exit codes must follow.  python tools/m16_test_selftest.py
Each case runs the real tool on a fixture directory under tools/m16-fixtures/ (never under tests/).  No emulator, no build, a few seconds."""
import json, pathlib, subprocess, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
TOOL = ROOT / 'tools' / 'm16_test.py'
FX = ROOT / 'tools' / 'm16-fixtures'
fails = 0
ncases = 0


def run(d, *extra):
    out = pathlib.Path(tempfile.mkdtemp(prefix='m16st'))
    r = subprocess.run([sys.executable, str(TOOL), 'premerge', '--serial', '--tests-dir', str(d), '--out', str(out), *extra], capture_output=True, text=True)
    try: res = {x['name']: x['status'] for x in json.loads((out / 'results.json').read_text())['results']}
    except Exception: res = {}
    return r.returncode, res, r.stdout


def case(name, ok, info=''):
    global fails, ncases
    ncases += 1
    print(('PASS ' if ok else 'FAIL ') + name + ('' if ok else '  ' + str(info)))
    fails += 0 if ok else 1


rc, res, o = run(FX / 'green'); case('S1 passing suite: PASS, exit 0', rc == 0 and res == {'test_fx_pass': 'PASS'}, (rc, res))
rc, res, o = run(FX / 'red-fail'); case('S2 RED failing suite: FAIL, exit 1', rc == 1 and res == {'test_fx_fail': 'FAIL'}, (rc, res))
rc, res, o = run(FX / 'red-cnr')
case('S3 RED suites that cannot start / say COULD-NOT-RUN: COULD-NOT-RUN (not PASS), exit 2', rc == 2 and res == {'test_fx_cannot_start': 'COULD-NOT-RUN', 'test_fx_cnr_line': 'COULD-NOT-RUN'}, (rc, res))
rc, res, o = run(FX / 'red-empty'); case('S4 RED suite with zero PASS lines: COULD-NOT-RUN, exit 2', rc == 2 and res == {'test_fx_empty': 'COULD-NOT-RUN'}, (rc, res))
rc, res, o = run(FX / 'does-not-exist'); case('S5 empty population: refused, exit 3', rc == 3, (rc, res))
rc, res, o = run(FX / 'mixed'); case('S6 mixed FAIL + COULD-NOT-RUN: counted apart, exit 1 (FAIL beats COULD-NOT-RUN)', rc == 1 and sorted(res.values()) == ['COULD-NOT-RUN', 'FAIL'], (rc, res))

# ---- fast level (D113): ceiling, premerge-only listing, unmatched warning, inherited rows, concurrent runs
import importlib.util, os, time
spec = importlib.util.spec_from_file_location('m16_test_mod', TOOL); M = importlib.util.module_from_spec(spec); spec.loader.exec_module(M)
fxs = sorted((FX / 'fast').glob('test_*.py')); tim = {'test_fx_slow': {'seconds': 200.0, 'status': 'PASS'}, 'test_fx_quick': {'seconds': 3.0, 'status': 'PASS'}}
sel, excl, notes, _ = M.fast_select(['src/core/post.asm'], fxs, tim=tim)
case('S7 RED fixture mapping to a 200 s suite: excluded and listed with its reason, the quick one kept', 'test_fx_slow' not in sel and 'test_fx_quick' in sel and any(n == 'test_fx_slow' and 'ceiling' in w for n, w in excl), (sel, excl))
sel, excl, notes, _ = M.fast_select(['src/core/post.asm'], fxs, ceiling=0, tim=tim)
case('S8 control: ceiling off keeps the slow fixture (so S7 is the ceiling, not the matcher)', 'test_fx_slow' in sel, (sel, excl))
real = M.discover(); rt = M.load_timings()
for f in ('src/core/post.asm', 'src/core/priv.inc', 'src/storage/ata.inc', 'src/setup/setup.asm'):
    sel, excl, notes, _ = M.fast_select([f], real)
    over = [n for n in sel if rt.get(n, {}).get('seconds', 0) > M.FAST_CEILING or n in M.HEAVY]
    full, _n = M.suites_for([f], real); lost = {n for n in full if rt.get(n, {}).get('seconds', 0) > M.FAST_CEILING or n in M.HEAVY}
    case('S9 live population, %s: no selected suite over the ceiling; every matched slow suite is listed' % f, sel and not over and lost <= {n for n, _w in excl}, (over, lost - {n for n, _w in excl}))
sel, excl, notes, _ = M.fast_select(['src/zzz/qxqxzq.bin'], real)
case('S10 unmapped path: warned, no change-specific suite (guards only), never everything', notes == ['src/zzz/qxqxzq.bin'] and not sel, (notes, len(sel)))
# S37: the live NO_SUITE has been empty since D195/D197 (2026-10-25: the files it listed left the tree); an empty population is a refusal, not a pass,
# so the mechanism is driven on a synthetic entry, a real tools file that warns today, both ways: warned when unlisted, not warned when listed.
_live = dict(M.NO_SUITE)
# 2026-11-03: the synthetic entry is derived from the live tree (the first tracked tools/*.py that warns today); it was tools/m8/mkzip.py until a suite's text
# (test_m18_fser1) came to name tools/m8/ and the pinned file stopped warning.  No such file is a refusal (the case fails), never a pass.
_cand = [f for f in M.git('ls-files', 'tools').stdout.split() if f.endswith('.py') and not any(rx.match(f) for _n, rx in M.SELF_MAP)]
_syn = next((f for f in _cand if M.fast_select([f], real)[2] == [f]), None)
_pop = _live or ({_syn: 'synthetic S37 entry: a real file with no suite, listed only inside this self-test (the live NO_SUITE is empty)'} if _syn else {})
_s0, _e0, notes0, _ = M.fast_select(sorted(_pop), real) if not _live else ([], [], sorted(_pop), None)
M.NO_SUITE = _pop
try:
    sel, excl, notes, _ = M.fast_select(sorted(M.NO_SUITE) + ['tools/zzz_qxqxzq.json'], real)
finally:
    M.NO_SUITE = _live
case('S37 NO_SUITE (D181): every listed path exists and carries a reason, is not warned; an unlisted tools file still is (synthetic entry while the live list is empty)',
     bool(_pop) and all((M.ROOT / f).is_file() and len(w) > 20 for f, w in _pop.items()) and notes == ['tools/zzz_qxqxzq.json'] and notes0 == sorted(_pop),
     (notes, notes0, sorted(_pop), 'live' if _live else 'synthetic'))
rows = {'test_fx_fail': {'status': 'FAIL', 'reason': 'x', 'lines': ['FAIL old one']}, 'test_fx_cnr': {'status': 'COULD-NOT-RUN', 'reason': 'y', 'lines': ['COULD-NOT-RUN E1 missing']}}
mk = lambda n, st, lines=None: dict(name=n, status=st, detail='d', seconds=1.0, lines=lines if lines is not None else {'FAIL': ['FAIL old one'], 'COULD-NOT-RUN': ['COULD-NOT-RUN E1 missing']}.get(st, []))
od = pathlib.Path(tempfile.mkdtemp(prefix='m16st'))
def summ(res, inh=rows):
    rc = M.summarise(res, 1, 'fast', od, inherited=inh)
    return rc, json.loads((od / 'results.json').read_text())
rc, j = summ([mk('test_fx_fail', 'FAIL'), mk('test_fx_cnr', 'COULD-NOT-RUN'), mk('test_a', 'PASS')]); c = j['counts']
case('S11 inherited FAIL / COULD-NOT-RUN rows on their recorded lines: own count, exit 2 (never 0), closure condition met (D120 (4))', rc == 2 and c['INHERITED'] == 2 and c['FAIL'] == 0 and c['COULD-NOT-RUN'] == 0 and j['closure_condition'] is True, (rc, c, j['closure_condition']))
rc, j = summ([mk('test_fx_fail', 'COULD-NOT-RUN'), mk('test_a', 'PASS')])
case('S12 RED inherited FAIL row now COULD-NOT-RUN (status differs): a real result, exit 2, closure condition NOT met', rc == 2 and j['closure_condition'] is False, (rc, j['closure_condition']))
rc, j = summ([mk('test_new', 'FAIL')])
case('S13 RED a FAIL not on the inherited list: exit 1', rc == 1, rc)
rc, j = summ([mk('test_fx_fail', 'FAIL', ['FAIL old one', 'FAIL brand new'])])
case('S16 RED an inherited FAIL suite with a NEW failing line: FAIL, exit 1 (D120 (4): rows match on lines, not status)', rc == 1 and j['counts']['FAIL'] == 1 and j['counts']['INHERITED'] == 0, (rc, j['counts']))
rc, j = summ([mk('test_fx_cnr', 'COULD-NOT-RUN', ['COULD-NOT-RUN E1 missing', 'COULD-NOT-RUN E9 another'])])
case('S17 RED an inherited COULD-NOT-RUN suite with a new COULD-NOT-RUN line: a real COULD-NOT-RUN, closure condition NOT met', rc == 2 and j['counts']['COULD-NOT-RUN'] == 1 and j['closure_condition'] is False, (rc, j['counts']))
rc, j = summ([mk('test_a', 'PASS')], inh={})
case('S18 control: all PASS, no inherited row: exit 0, closure condition met', rc == 0 and j['closure_condition'] is True, rc)
# M17-H1 (found 2026-10-23): results.json named the tree at the END of a premerge (5 commits had landed meanwhile), not the snapshot the copies were made of
M.RUN_START = dict(commit='feedbee', tree='0123456789abcdef0123456789abcdef01234567', dirty=True)
rc, j = summ([mk('test_a', 'PASS')], inh={})
case('S35 RED M17-H1: results.json names the snapshot taken when the run started (commit, tree, dirty), not the tree at summary time, and says so',
     (j.get('commit'), j.get('tree'), j.get('dirty'), j.get('snapshot_at')) == ('feedbee', '0123456789abcdef0123456789abcdef01234567', True, 'start'),
     (j.get('commit'), j.get('tree'), j.get('dirty'), j.get('snapshot_at')))
M.RUN_START = None
rc, j = summ([mk('test_a', 'PASS')], inh={})
case('S36 with no recorded start (a direct summarise call), the tree is read at summary time and labelled so', j.get('snapshot_at') == 'end' and j.get('tree'), (j.get('snapshot_at'), j.get('tree')))
# classify (D120 (3)), synthetic output
st = M.classify('PASS a\nFAIL b\n', 0, False, 1)[0]
case('S19 RED FAIL lines at exit 0 with no baseline row: FAIL, not PASS', st == 'FAIL', st)
st = M.classify('PASS a\nFAIL deliberate RED line\n', 0, False, 1, expect_fail=1)[0]
case('S20 control: FAIL lines at exit 0 equal to the baseline\'s deliberate count: PASS', st == 'PASS', st)
st = M.classify('PASS a\nFAIL x\nFAIL y\n', 0, False, 1, expect_fail=1)[0]
case('S21 RED one more FAIL line than the baseline records, exit 0: FAIL', st == 'FAIL', st)
for txt in ('could-not-run RED old help.txt: git show failed', 'Could-Not-Run x', 'COULD NOT RUN: no reference manifest'):
    st = M.classify('PASS a\n' + txt + '\n', 0, False, 1)[0]
    case('S22 RED %r with exit 0: COULD-NOT-RUN, not PASS' % txt[:20], st == 'COULD-NOT-RUN', st)
st = M.classify('PASS a\nINFO  could-not-run in U: iron only\n', 0, False, 1)[0]
case('S23 control: an INFO line that mentions could-not-run mid-line is not a COULD-NOT-RUN line', st == 'PASS', st)
st = M.classify_red('PASS a\nPASS b\n', 0, False, 1, '-DBUG_X')
case('S24 RED a RED build that passes every check: FAIL (RED-MISSED)', st[0] == 'FAIL' and 'RED-MISSED' in st[1], st[:2])
st = M.classify_red('PASS a\nFAIL b\n', 1, False, 1, '-DBUG_X')
case('S25 control: a RED build that prints FAIL and exits 1: PASS (caught)', st[0] == 'PASS', st[:2])
st = M.classify_red('Traceback: assembler error\n', 1, False, 1, '-DBUG_X')
case('S26 RED a RED build that never ran its checks (no PASS line): FAIL, a broken build is not a caught RED', st[0] == 'FAIL', st[:2])
# lint on zero files is a refusal (D120 (6))
lint = subprocess.run([sys.executable, str(ROOT / 'tools' / 'lint_bda.py'), str(od / 'none1'), str(od / 'none2')], capture_output=True, text=True)
st = M.classify_lint(lint.stdout, lint.returncode)
case('S27 RED lint_bda on two paths holding no file: COULD-NOT-RUN (exit %d), never CLEAN' % lint.returncode, st[0] == 'COULD-NOT-RUN' and lint.returncode == 2 and ': CLEAN' not in lint.stdout, (st[:2], lint.stdout[-120:]))
# fast selects the loop's own self-tests and the floor row (D120 (4), (6))
for f, want in (('tools/m16_test.py', 'm16_test_selftest'), ('tools/m16_inherited.json', 'm16_test_selftest'), ('tools/smoke.py', 'smoke --selftest'), ('src/core/post.asm', 'floorcheck --build')):
    sel, excl, notes, _ = M.fast_select([f], real)
    xj, xe = M.fast_extras([f], sel, real, ceiling=0)
    case('S28 fast --files %s selects %s' % (f, want), want in [j['name'] for j in xj] and f not in notes, ([j['name'] for j in xj], notes))
# derived populations (D120 (5)): board variants and RED builds come from the tree, never typed; empty is a refusal
bj = M.board_jobs(real); rj = M.red_jobs(real); bs = M.boards()
case('S29 board variants derived: %d job(s) over boards %s, each with its variable set to a board that is not the suite default' % (len(bj), bs),
     len(bs) >= 2 and bj and all(set(j['env'].values()) <= set(bs) and len(set(j['env'].values())) == 1 for j in bj), [j['name'] for j in bj][:3])
case('S30 RED builds derived: %d job(s), every switch still in src/ or boards/' % len(rj), rj and all(j['args'][0][2:] in M.live_switches() for j in rj), [j['name'] for j in rj][:3])
fxd = pathlib.Path(tempfile.mkdtemp(prefix='m16st')); fx = fxd / 'test_fxboard.py'
fx.write_text('"""fixture.  Usage: python tests/test_fxboard.py [-DBUG_ZZ_NOT_IN_SRC]   ZZ_BOARD=x for another board"""\nimport os\nboard = os.environ.get(\'ZZ_BOARD\', %r)\n' % bs[0], encoding='utf-8')
names, dflt = M.board_vars(fx)
case('S31 a fixture suite reading ZZ_BOARD (default %s) gets one variant per other board' % bs[0], names == ['ZZ_BOARD'] and dflt == bs[0] and [j['env'] for j in M.board_jobs([fx])] == [{'ZZ_BOARD': b} for b in bs if b != bs[0]], (names, dflt))
case('S32 RED a docstring RED switch that is not in src/ is listed as retired, not run', M.red_switches(fx) == ([], ['BUG_ZZ_NOT_IN_SRC']), M.red_switches(fx))
# D122: a switch named in prose (no -D) is not a claim; the -D forms are (test_m17_small's "NOT REPEATED HERE" made two false RED rows on m17)
lv = sorted(M.live_switches()); a_sw, b_sw, c_sw = lv[0], lv[1], lv[2]
fx2 = fxd / 'test_fxprose.py'
fx2.write_text('"""fixture.\n  RED R1: -D%s\nNOT REPEATED HERE (already in the tree, with their own REDs): tests/test_other.py R5 (%s)."""\n' % (a_sw, b_sw), encoding='utf-8')
case('S32b a live switch named only in prose (%s, "not repeated here") gets no RED job; the -D one (%s) does' % (b_sw, a_sw), M.red_switches(fx2) == ([a_sw], []), M.red_switches(fx2))
fx3 = fxd / 'test_fxusage.py'
fx3.write_text('"""fixture.  Usage: python tests/test_fxusage.py [-D%s | -D%s]"""\n' % (b_sw, c_sw), encoding='utf-8')
case('S32c the usage form [-DBUG_A | -DBUG_B] still derives both (%s, %s)' % (b_sw, c_sw), M.red_switches(fx3) == (sorted([b_sw, c_sw]), []), M.red_switches(fx3))
def two(tag):
    o = pathlib.Path(tempfile.mkdtemp(prefix='m16st'))
    return subprocess.Popen([sys.executable, str(TOOL), 'premerge', '--workers', '2', '--tests-dir', str(FX / 'green'), '--out', str(o)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True), o
(pa, oa), (pb, ob) = two('a'), two('b')
ra, rb = pa.communicate(timeout=300), pb.communicate(timeout=300)
case('S14 two concurrent runs: both finish PASS, neither deleted the other work dir', pa.returncode == 0 and pb.returncode == 0, (pa.returncode, pb.returncode, ra[0][-300:], rb[0][-300:]))
rr = pathlib.Path(tempfile.mkdtemp(prefix='m16st')); (rr / 'run.lock').write_text(str(os.getpid()))
r = subprocess.run([sys.executable, str(TOOL), 'premerge', '--workers', '2', '--tests-dir', str(FX / 'green'), '--out', str(oa)], capture_output=True, text=True, env=dict(os.environ, M16_RUN_ROOT=str(rr)))
case('S15 RED work root held by a live pid: refused, and the root is left alone', r.returncode != 0 and 'refused' in (r.stdout + r.stderr) and (rr / 'run.lock').is_file(), (r.returncode, r.stdout[-200:], r.stderr[-200:]))
# 2026-10-22: under tests/test_cov.py --s0 (which sets M16_RUN_ROOT for its premerge) S14's two nested runs inherited that root and both were refused: a run root
# belongs to the one run that claimed it, so the suites it starts must not see it
rr2 = pathlib.Path(tempfile.mkdtemp(prefix='m16st')) / 'root'; o33 = pathlib.Path(tempfile.mkdtemp(prefix='m16st'))
r = subprocess.run([sys.executable, str(TOOL), 'premerge', '--workers', '1', '--tests-dir', str(FX / 'envleak'), '--out', str(o33)], capture_output=True, text=True, env=dict(os.environ, M16_RUN_ROOT=str(rr2)))
try: st33 = {x['name']: x['status'] for x in json.loads((o33 / 'results.json').read_text())['results']}
except Exception: st33 = {}
case('S33 a run started with M16_RUN_ROOT set uses that root, and the suites it starts do not inherit it', r.returncode == 0 and st33 == {'test_fx_envleak': 'PASS'} and str(rr2 / 'dw') in r.stdout, (r.returncode, st33, r.stdout[-300:]))      # the run removes its root at the end; its 'preparing ... under' line names it
# the timeout scale (tests/test_cov.py --s0: suites run several times slower under the coverage hook, and a timeout is FAIL)
rc, res, o = run(FX / 'slow', '--timeout', '2')
case('S34 RED a 4 s suite under --timeout 2: FAIL (timeout), exit 1', rc == 1 and res == {'test_fx_slow': 'FAIL'} and 'timeout after 2 s' in o, (rc, res, o[-200:]))
o34 = pathlib.Path(tempfile.mkdtemp(prefix='m16st'))
r = subprocess.run([sys.executable, str(TOOL), 'premerge', '--serial', '--tests-dir', str(FX / 'slow'), '--out', str(o34), '--timeout', '2', '--timeout-scale', '3'], capture_output=True, text=True)
try: d34 = json.loads((o34 / 'results.json').read_text())
except Exception: d34 = {}
case('S34b the same suite under --timeout 2 --timeout-scale 3 (6 s): PASS, exit 0, and results.json records timeout_scale 3', r.returncode == 0 and {x['name']: x['status'] for x in d34.get('results', [])} == {'test_fx_slow': 'PASS'} and d34.get('timeout_scale') == 3,
     (r.returncode, d34.get('timeout_scale'), (r.stdout + r.stderr)[-200:]))
print('SELFTEST %s: %d case(s), %d failed' % ('PASS' if not fails else 'FAIL', ncases, fails))
sys.exit(1 if fails else 0)
