# SPDX-License-Identifier: MIT
"""D121 T1-4 selftest of tools/mutscore.py: python tests/test_mutscore.py
Drives the scoreboard's own judgement both ways with FAKE suite results (no image is built, no suite is run): each class (KILLED, SURVIVED, BUILD-FAIL,
UNSCORED) must come out of the case built for it, and each honesty rule must be the thing that decides it: under a MUTSCORE_BUG RED knob that switches
the rule off, the same case must come out wrong, and the check must notice.  Also checks the population and claim derivation on a fake tree in TEMP.
Exit 1 on a failed check or an uncaught RED."""
import os, sys, pathlib, tempfile, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import mutscore as M

tally = collections.Counter()
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:200])

B_OK = {'86box-neat': {'rc': 0, 'sha256': 'aa', 'full_sha256': 'a0'}, 'pb686': {'rc': 0, 'sha256': 'bb', 'full_sha256': 'b0'}}
B_SAME = {'86box-neat': {'rc': 0, 'sha256': 'a0', 'full_sha256': 'a0'}, 'pb686': {'rc': 0, 'sha256': 'b0', 'full_sha256': 'b0'}}
B_BAD = {'86box-neat': {'rc': 0, 'sha256': 'aa', 'full_sha256': 'a0'}, 'pb686': {'rc': 1, 'sha256': None, 'full_sha256': 'b0', 'detail': 'nasm: error'}}
BASE = {'t_a': {'status': 'PASS', 'assembles': True}, 't_b': {'status': 'PASS', 'assembles': True},
        't_static': {'status': 'PASS', 'assembles': False}, 't_red': {'status': 'FAIL', 'assembles': True}}
def run(s, st, applied=True, **kw):      # a fake suite result shaped like the runner's (status from tools/m16_test.classify, metrics, timed_out)
    r = {'suite': s, 'status': st, 'applied': applied, 'detail': 'fake', 'timed_out': False, 'metrics': {'failed': 1 if st == 'FAIL' else 0, 'rc': 1 if st == 'FAIL' else 0}}
    r.update(kw); return r
# The owner's rule (2026-10-21): only a test's own FAIL verdict kills.  A timeout or a crash is reported by the suite runner as status FAIL with no FAIL line of the suite's own
# (tools/m16_test.classify: 'timeout after N s', 'exit N before any PASS line'); under a RED build each must land UNSCORED, never KILLED.
TIMEOUT = run('t_b', 'FAIL', detail='timeout after 900 s', timed_out=True, metrics={'failed': 0, 'rc': -999})
CRASH = run('t_b', 'FAIL', detail='exit 1 before any PASS line: Traceback (most recent call last): UcError', metrics={'failed': 0, 'rc': 1})

U = 'UNSCORED'
CASES = [   # name, builds, runs, directive, tier, expected class, RED knob that must change the answer (or None), class expected under the knob
    ('one FAIL kills (positive control)', B_OK, [run('t_a', 'PASS'), run('t_b', 'FAIL')], True, 'name', 'KILLED', None, None),
    ('all PASS survives', B_OK, [run('t_a', 'PASS'), run('t_b', 'PASS')], True, 'name', 'SURVIVED', None, None),
    ('build failure', B_BAD, [], True, 'name', 'BUILD-FAIL', None, None),
    ('a timeout under the RED is UNSCORED, not KILLED', B_OK, [run('t_a', 'PASS'), TIMEOUT], True, 'name', U, 'harness_kills', 'KILLED'),
    ('a crash under the RED is UNSCORED, not KILLED', B_OK, [run('t_a', 'PASS'), CRASH], True, 'name', U, 'harness_kills', 'KILLED'),
    ('a real FAIL still kills beside a timeout', B_OK, [TIMEOUT, run('t_a', 'FAIL')], True, 'name', 'KILLED', None, None),
    ('suite COULD-NOT-RUN is not a pass', B_OK, [run('t_a', 'PASS'), run('t_b', 'COULD-NOT-RUN')], True, 'name', U, 'cnr_survives', 'SURVIVED'),
    ('no NASM trace is not a pass', B_OK, [run('t_a', 'PASS'), run('t_b', 'PASS', applied=False)], True, 'name', U, 'noapply_survives', 'SURVIVED'),
    ('FAIL without the mutant applied is not a kill', B_OK, [run('t_a', 'FAIL', applied=False)], True, 'name', U, 'unapplied_kills', 'KILLED'),
    ('FAIL of a suite already failing on FULL is not a kill', B_OK, [run('t_red', 'FAIL')], True, 'name', U, None, None),
    ('only static suites: empty population', B_OK, [run('t_static', 'PASS', applied=False)], True, 'name', U, None, None),
    ('no runs at all: empty population', B_OK, [], True, 's0', U, None, None),
    ('no boards built', {}, [], True, 'name', U, None, None),
    ('D134: source and NASMENV comparison builds differ -> UNSCORED, whatever the runs say', {'pb686': {'rc': 0, 'sha256': 'bb', 'full_sha256': 'b0', 'source_sha256': 'cc', 'nasmenv_cmp_sha256': 'dd'}},
     [run('t_a', 'FAIL')], True, 'name', U, 'mechanisms_agree', 'KILLED'),
    ('D134: a comparison build that failed (no image) is not agreement -> UNSCORED', {'pb686': {'rc': 0, 'sha256': 'bb', 'full_sha256': 'b0', 'source_sha256': None, 'nasmenv_cmp_sha256': None}},
     [run('t_a', 'FAIL')], True, 'name', U, None, None),
    ('D134: the comparison builds agree (the scored image may differ from them by its stamp) -> scored as usual',
     {'pb686': {'rc': 0, 'sha256': 'bb', 'full_sha256': 'b0', 'source_sha256': 'cc', 'nasmenv_cmp_sha256': 'cc'}}, [run('t_a', 'FAIL')], True, 'name', 'KILLED', None, None),
    ('static suite dropped, judged one passes', B_OK, [run('t_static', 'PASS', applied=False), run('t_a', 'PASS')], True, 'name', 'SURVIVED', None, None),
]
for name, b, r, d, tier, want, knob, want_red in CASES:
    os.environ.pop('MUTSCORE_BUG', None)
    c = M.classify(b, r, BASE, d, tier)
    check('classify: ' + name, c['cls'] == want, '%s (%s)' % (c['cls'], c['detail']))
    if knob:
        os.environ['MUTSCORE_BUG'] = knob
        c2 = M.classify(b, r, BASE, d, tier)
        os.environ.pop('MUTSCORE_BUG', None)
        caught = c2['cls'] == want_red and c2['cls'] != want
        tally['RED-CAUGHT' if caught else 'RED-MISSED'] += 1
        print('PASS RED' if caught else 'FAIL RED', 'MUTSCORE_BUG=%s turns "%s" into %s (the rule decides it)' % (knob, name, c2['cls']))

# the runner's mapping of raw suite output (status from tools/m16_test.classify) to a scoring verdict
sv = getattr(M, 'suite_verdict', None)
check('suite_verdict exists (raw output -> PASS / FAIL / TIMEOUT / CRASH / COULD-NOT-RUN)', sv is not None)
if sv:
    for label, out, rc, to, want in (('assertion FAIL', 'PASS a\nFAIL b | wrong\n', 1, False, 'FAIL'), ('timeout with an earlier FAIL line', 'PASS a\nFAIL b\n', -999, True, 'TIMEOUT'),
                                     ('traceback, no FAIL line', 'PASS a\nTraceback (most recent call last):\n  KeyError: 1\n', 1, False, 'CRASH'),
                                     ('dies before any PASS', 'Traceback (most recent call last):\nSystemExit: nasm error\n', 1, False, 'CRASH'),
                                     ('clean pass', 'PASS a\nPASS b\n', 0, False, 'PASS'), ('could-not-run line', 'PASS a\nCOULD-NOT-RUN no tool\n', 0, False, 'COULD-NOT-RUN')):
        got = sv(out, rc, to, 900)[0]
        check('suite_verdict: %s -> %s' % (label, want), got == want, got)

# D134 fix 1 (the owner, 2026-10-23): a suite's deliberate RED-build FAIL lines at exit 0 are counted the way premerge counts them, from tools/smoke-baseline.json through
# tools/m16_test.load_expected_fail (the one reader of that file).  The ec9b45d FULL baseline scored 13 such suites FAIL (test_m13_iochk: its 3 expected lines).
import m16_test
if sv:
    two = 'PASS a\nFAIL I1 [RED BUG_X] caught\nFAIL I2 [RED BUG_X] caught\nRESULT good builds 0 FAIL\n'
    for label, out, rc, exp, want in (('only the expected deliberate FAIL lines at exit 0 -> PASS', two, 0, 2, 'PASS'),
                                      ('one FAIL line more than expected -> FAIL', two + 'FAIL G1 good build wrong\n', 0, 2, 'FAIL'),
                                      ('one FAIL line fewer than expected -> FAIL', 'PASS a\nFAIL I1 [RED BUG_X] caught\n', 0, 2, 'FAIL'),
                                      ('expected FAIL lines, but exit 1 -> FAIL', two, 1, 2, 'FAIL'),
                                      ('FAIL lines with none expected -> FAIL (unchanged)', two, 0, 0, 'FAIL')):
        try: got = sv(out, rc, False, 900, exp)[0]
        except TypeError as x: got = 'no expect_fail argument (%s)' % x
        check('suite_verdict D134: %s' % label, got == want, got)
ef = getattr(M, 'expected_fail_counts', None)
check('expected_fail_counts exists (the deliberate-FAIL counts mutscore applies)', ef is not None)
if ef:
    live = m16_test.load_expected_fail()
    check('expected_fail_counts is tools/m16_test.load_expected_fail, the one reader of tools/smoke-baseline.json (same answer)', ef() == live and len(live) > 0, (len(ef()), len(live)))
    nz = sorted(k for k, v in live.items() if v)
    check('the live baseline holds suites with deliberate FAIL lines (else this check proves nothing)', len(nz) > 0, nz[:5])
    saved = m16_test.BASELINE
    with tempfile.TemporaryDirectory() as td:
        m16_test.BASELINE = pathlib.Path(td) / 'absent.json'
        try: r = ef(); refused = False
        except SystemExit as x: refused, r = True, x
        m16_test.BASELINE = saved
        check('expected_fail_counts RED: an unreadable or empty baseline is a refusal, never "0 expected everywhere"', refused, r)

# suggestions: a suggestion only, never the word "equivalent" on its own as a verdict
c = M.classify(B_SAME, [run('t_a', 'PASS')], BASE, True, 'name')
check('suggestion: identical image -> dead switch', c['cls'] == 'SURVIVED' and 'byte-identical' in c['suggestion'], c['suggestion'])
c = M.classify(B_OK, [run('t_a', 'PASS')], BASE, False, 'name')
check('suggestion: no directive -> dead switch', 'no %ifdef' in c['suggestion'], c['suggestion'])
c = M.classify(B_OK, [run('t_a', 'PASS')], BASE, True, 's0')
check('suggestion: unclaimed -> test gap', 'test gap' in c['suggestion'] and 'no suite names it' in c['suggestion'], c['suggestion'])
c = M.classify(B_OK, [run('t_a', 'PASS')], BASE, True, 'name')
check('suggestion is labelled a suggestion and leaves equivalence to the owner', c['suggestion'].startswith('SUGGESTION ONLY') and "the owner's call" in c['suggestion'] and 'possibly-equivalent-for-the-owner' in c['suggestion'], c['suggestion'])
check('BUILD-FAIL of a switch a suite names points at a possible build-refusal RED', 'build-refusal' in M.classify(B_BAD, [], BASE, True, 'name+contract')['suggestion'] and 'build-refusal' not in M.classify(B_BAD, [], BASE, True, 'contract')['suggestion'])
check('KILLED / BUILD-FAIL carry no equivalence suggestion', 'equivalent' not in M.classify(B_OK, [run('t_a', 'FAIL')], BASE)['suggestion'] + M.classify(B_BAD, [], BASE)['suggestion'])

# population and claims on a fake tree
with tempfile.TemporaryDirectory() as td:
    t = pathlib.Path(td)
    (t / 'src' / 'core').mkdir(parents=True); (t / 'boards' / 'x').mkdir(parents=True); (t / 'tests').mkdir(); (t / 'docs' / 'matrix').mkdir(parents=True)
    (t / 'src' / 'core' / 'a.asm').write_text('%ifdef BUG_ONE\n nop\n%endif\n%ifndef NO_TWO\n%endif\n; BUG_ONE_MORE is only in a comment\n; NO_G_* is a placeholder\n%if %isdef(BUG_FOUR)\n%endif\n; M15_NO_A1 is a fallback\n')
    (t / 'boards' / 'x' / 'board.inc').write_text('%elifdef BUG_THREE\n')
    (t / 'tests' / 'test_p.py').write_text('# builds BUG_ONE\nimport helper\n')
    (t / 'tests' / 'helper.py').write_text('X = "NO_TWO"\n')
    (t / 'tests' / 'test_q.py').write_text('# BUG_ONE_MORE\n')
    (t / 'docs' / 'matrix' / 'contract.json').write_text('{"rows": [{"sources": ["boards/x/board.inc:foo"], "tests": ["tests/test_q.py:Z"]}]}')
    sw = M.enumerate_switches(t)
    check('population: BUG_ and NO_ names, M15_NO_ and the NO_G_ placeholder left out', sorted(sw) == ['BUG_FOUR', 'BUG_ONE', 'BUG_ONE_MORE', 'BUG_THREE', 'NO_TWO'], sorted(sw))
    check('population: directive flag', sw['BUG_ONE']['directive'] and sw['NO_TWO']['directive'] and sw['BUG_THREE']['directive'] and sw['BUG_FOUR']['directive'] and not sw['BUG_ONE_MORE']['directive'], {k: v['directive'] for k, v in sw.items()})
    tx = M.suite_texts(t); ct = M.contract_suites(t)
    c1 = M.claims_for('BUG_ONE', sw['BUG_ONE'], tx, ct)
    check('claims: whole-word or -D<name> match (BUG_ONE is not claimed by a suite naming BUG_ONE_MORE)', c1 == {'name': ['test_p'], 'contract': []}, c1)
    c2 = M.claims_for('NO_TWO', sw['NO_TWO'], tx, ct)
    check('claims: a tests/ helper the suite imports counts', c2['name'] == ['test_p'], c2)
    c3 = M.claims_for('BUG_THREE', sw['BUG_THREE'], tx, ct)
    check('claims: contract.json row citing the switch file', c3 == {'name': [], 'contract': ['test_q']}, c3)
    c4 = M.claims_for('BUG_FOUR', sw['BUG_FOUR'], tx, ct)
    check('plan: an unclaimed switch falls back to the S0 set', M.plan(c4, ['test_p', 'test_q']) == ('s0', ['test_p', 'test_q']), M.plan(c4, ['test_p', 'test_q']))
    check('plan: a claimed switch runs its claimers only', M.plan(c1, ['test_p', 'test_q']) == ('name', ['test_p']), M.plan(c1, ['test_p', 'test_q']))

# D122 item 12 / D131 (2026-10-23): the report column "survived with all applicable tests PASS", derived from the runs themselves, not from the class
ap = getattr(M, 'all_pass_cell', None)
check('all_pass_cell exists (the "survived with all applicable tests PASS" column)', ap is not None)
if ap:
    sv_row = {'cls': 'SURVIVED', 'claimed': ['t_a', 't_b', 't_static'], 'static': ['t_static'], 'not_run_after_kill': [], 'runs': [run('t_a', 'PASS'), run('t_b', 'PASS'), run('t_static', 'PASS', applied=False)]}
    check('all_pass_cell: every judging suite ran under the mutant and PASSed -> yes (2/2)', ap(sv_row) == 'yes (2/2)', ap(sv_row))
    kl_row = {'cls': 'KILLED', 'claimed': ['t_a', 't_b', 't_c'], 'static': [], 'not_run_after_kill': ['t_c'], 'runs': [run('t_a', 'PASS'), run('t_b', 'FAIL')]}
    check('all_pass_cell: a killed mutant -> no, with the counts', ap(kl_row).startswith('no (1/2 PASS'), ap(kl_row))
    miss = dict(sv_row, claimed=['t_a', 't_b', 't_static', 't_never'])
    check('all_pass_cell RED: a claimed suite that never ran is not "all applicable" -> no', ap(miss).startswith('no') and 't_never' in ap(miss), ap(miss))
    una = dict(sv_row, runs=[run('t_a', 'PASS'), run('t_b', 'PASS', applied=False)])
    check('all_pass_cell RED: a PASS without the mutant applied is not counted -> no', ap(una).startswith('no'), ap(una))
    cnr = dict(sv_row, cls='UNSCORED', runs=[run('t_a', 'PASS'), run('t_b', 'COULD-NOT-RUN')])
    check('all_pass_cell RED: COULD-NOT-RUN is not a pass -> no', ap(cnr).startswith('no'), ap(cnr))
    with tempfile.TemporaryDirectory() as td:
        doc = {'commit': 'x', 'updated': '2026-10-23T00:00:00', 'population': 3, 'config': {}, 'switches': {'BUG_S': dict(sv_row, files=['a.asm'], tier='name', detail='', suggestion='', seconds=1),
               'BUG_K': dict(kl_row, files=['a.asm'], tier='name', detail='', suggestion='', seconds=1), 'BUG_BAD': dict(una, files=['a.asm'], tier='name', detail='', suggestion='', seconds=1)}}
        pth = pathlib.Path(td) / 'x.md'; M.write_md(doc, pth); md = pth.read_text(encoding='utf-8')
        check('write_md: the table has the column "survived with all applicable tests PASS"', '| survived with all applicable tests PASS |' in md, md[:200])
        check('write_md: a count line names how many survived with all applicable tests PASS', 'Survived with all applicable tests PASS: 1' in md, [l for l in md.splitlines() if l.startswith('Survived')])
        check('write_md RED: a SURVIVED row whose runs do not all PASS is flagged INCONSISTENT, never counted', 'INCONSISTENT' in md and 'BUG_BAD' in md.split('INCONSISTENT')[1][:200], [l for l in md.splitlines() if 'INCONSISTENT' in l][:2])
# D134 fix 2 (the owner, 2026-10-23): "Fix mutscore so it does not set NASMENV for any execution that may build or verify a release image."  A suite that runs
# tools/build.py with --release (its text or a tests/ helper it imports names both) is release-capable: its FULL and mutant runs get no NASMENV and no
# ATLAS_NASMENV_TESTMODE, and a mutant reaches it as a committed source change (a %define at the top of every board's top file, in mutscore's own working copy).
import subprocess, types, shutil
rc_f = getattr(M, 'release_capable', None)
check('release_capable exists (the suites that may build a release, derived from their text)', rc_f is not None)
if rc_f:
    live_rc = rc_f(M.suite_texts(), ROOT)
    check('release_capable on the live tree is not empty (an empty population is a refusal)', len(live_rc) > 0, sorted(live_rc))
    # the three suites the ec9b45d FULL baseline lost to NASMENV contamination (D134 evidence, 2026-10-23), pinned as a regression: each must be in the set
    pinned = {'test_m12_release', 'test_m12_relfix', 'test_m14_t6r'}
    # RC1 (2026-12-14): a pinned suite that is not in this tree (test_m14_t6r is private: it needs private history) cannot be judged; the rest still must hold
    present = {s for s in pinned if (ROOT / 'tests' / (s + '.py')).exists()}
    if present != pinned: print('INFO not in this tree, not judged: %s' % sorted(pinned - present))
    check('release_capable holds the suites (of the 3 refused under NASMENV in the ec9b45d baseline) that this tree has: %s' % sorted(present), present and present <= live_rc, sorted(live_rc))
    txt = M.suite_texts()
    rtools = M.release_tools(ROOT)
    check('release_tools on the live tree: tools that run tools/build.py --release themselves (tools/m16_identity.py, tools/romlint.py on 2026-10-23), never build.py itself',
          {'m16_identity.py', 'romlint.py'} <= rtools and 'build.py' not in rtools, sorted(rtools))
    check('release_tools RED on the live tree: tools that only name build.py and --release in prose (smoke.py, relcheck.py, mutscore.py) are not release tools',
          not ({'smoke.py', 'relcheck.py', 'mutscore.py'} & rtools), sorted(rtools))
    check('every release-capable suite names tools/build.py and --release, or a release tool (the rule, checked on the live set)',
          all(('build.py' in txt[s] and '--release' in txt[s]) or any(x in txt[s] for x in rtools) for s in live_rc), '')
    check('release_capable takes the suites that run a release tool (test_romlint, test_m17_identity)', {'test_romlint', 'test_m17_identity'} <= live_rc, sorted(live_rc))
    with tempfile.TemporaryDirectory() as td:
        t = pathlib.Path(td); (t / 'tests').mkdir(); (t / 'tools').mkdir()
        (t / 'tools' / 'build.py').write_text("# --release\n"); (t / 'tools' / 'relmaker.py').write_text("subprocess.run([PY, 'tools/build.py', '--release'])\n")
        (t / 'tools' / 'devmaker.py').write_text("subprocess.run([PY, 'tools/build.py'])\n")
        (t / 'tools' / 'talker.py').write_text("'''run python tools/build.py --release by hand'''\nif '--release' in text: pass\n")
        (t / 'tests' / 'test_r3.py').write_text("subprocess.run([PY, 'tools/relmaker.py'])\n"); (t / 'tests' / 'test_dev2.py').write_text("subprocess.run([PY, 'tools/devmaker.py'])\n")
        (t / 'tests' / 'test_talk.py').write_text("subprocess.run([PY, 'tools/talker.py'])\n")
        (t / 'tests' / 'test_r1.py').write_text("subprocess.run([PY, 'tools/build.py', '--release', 'boards/x'])\n")
        (t / 'tests' / 'test_r2.py').write_text('import relhelp\n'); (t / 'tests' / 'relhelp.py').write_text("ARGS = ['tools/build.py', '--release']\n")
        (t / 'tests' / 'test_dev.py').write_text("subprocess.run([PY, 'tools/build.py', 'boards/x'])\n")
        (t / 'tests' / 'test_txt.py').write_text("# mentions --release in prose only and runs nothing\n")
        got = rc_f(M.suite_texts(t), t)
        check('release_capable: direct, through an imported helper, through a release tool; a dev-only build, a dev tool, a prose-only tool or a prose mention is not',
              got == {'test_r1', 'test_r2', 'test_r3'}, sorted(got))
mk = getattr(M, 'contaminated', None)
check('contaminated exists (a run that hit the D124-F1 refusal under NASMENV)', mk is not None)
if mk:
    bsrc = (ROOT / 'tools' / 'build.py').read_text(encoding='utf-8'); vsrc = (ROOT / 'tools' / 'verify-build.py').read_text(encoding='utf-8')
    check('the markers are the live refusal texts of tools/build.py and tools/verify-build.py (no drift)', all(x in bsrc or x in vsrc for x in M.NASMENV_MARKERS) and any(x in bsrc for x in M.NASMENV_MARKERS) and any(x in vsrc for x in M.NASMENV_MARKERS), M.NASMENV_MARKERS)
    check('contaminated: build.py refusal text -> True', mk('BUILD REFUSED (release):\n  - Release build refused: NASMENV is set (\'-MD x\'): NASM reads it'), '')
    check("contaminated: verify-build's refusal -> True", mk("REFUSED RELEASE-M15-x.manifest.json (claims release):\n  - built with NASMENV '-MD x' under ATLAS_NASMENV_TESTMODE"), '')
    check('contaminated RED: an ordinary FAIL is not contamination', not mk('PASS a\nFAIL b | wrong\n'), '')
inj, rst, tops = getattr(M, 'inject_mutant', None), getattr(M, 'restore_mutant', None), getattr(M, 'board_tops', None)
check('inject_mutant / restore_mutant / board_tops exist (the source mechanism)', inj is not None and rst is not None and tops is not None)
if inj and rst and tops:
    with tempfile.TemporaryDirectory() as td:
        t = pathlib.Path(td)
        def g(*a): return subprocess.run(['git', '-c', 'gc.auto=0', *a], cwd=t, capture_output=True, text=True).stdout.strip()
        for b in ('x', 'y'):
            (t / 'boards' / b).mkdir(parents=True); (t / 'boards' / b / 'board.json').write_text('{"top": "boards/%s/top.asm"}' % b); (t / 'boards' / b / 'top.asm').write_text('        bits 16\n')
        (t / 'boards' / 'notaboard').mkdir()
        g('init', '-q'); g('add', '-A'); g('-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-m', 'base')
        base = g('rev-parse', 'HEAD'); bdate = g('log', '-1', '--format=%cI')
        check('board_tops: every board.json top, nothing else', tops(t) == ['boards/x/top.asm', 'boards/y/top.asm'], tops(t))
        info = inj(t, 'BUG_ONE')
        check('inject_mutant: every top starts with the define, committed, the tree clean (a release build there is an ordinary clean release)',
              all((t / p).read_text().splitlines()[0].split(';')[0].split() == ['%define', 'BUG_ONE'] for p in tops(t)) and g('status', '--porcelain') == '' and g('rev-parse', 'HEAD') != base, g('status', '--porcelain'))
        check('inject_mutant: the mutant commit keeps the base commit date (a release stamps the commit date)', g('log', '-1', '--format=%cI') == bdate, (g('log', '-1', '--format=%cI'), bdate))
        check('inject_mutant: reports base and mutant commits; applied_ok says yes while it is in place', info.get('base') == base and info.get('mutant') == g('rev-parse', 'HEAD') and M.applied_ok(t, info), info)
        (t / 'boards' / 'x' / 'top.asm').write_text('        bits 16\n')
        check('applied_ok RED: a top that lost the define is not applied', not M.applied_ok(t, info), '')
        g('checkout', '-q', '--', '.')
        rst(t, info)
        check('restore_mutant: back at the base commit, tops as they were, tree clean', g('rev-parse', 'HEAD') == base and (t / 'boards' / 'x' / 'top.asm').read_text() == '        bits 16\n' and g('status', '--porcelain') == '', g('rev-parse', 'HEAD'))
def renv(R, define, release):      # the runner's environment; before D134 there was no release form, so a release-capable suite got the ordinary one
    try: return R.env(0, define, release=True)[0] if release else R.env(0, define)[0]
    except TypeError: return R.env(0, define)[0]
# The real layout (tools/m16_test.make_workdir): mutscore's working copy is a sparse clone ('!/results/') whose results/ is a JUNCTION to the source tree's results/.
# A forced whole-tree checkout there re-applies the sparse rule and deletes the source tree's tracked results/ files through the junction (found 2026-10-23: the
# first two live runs of tests/mutscore_live.py emptied the scratch clone's results/).  inject_mutant + restore_mutant must leave them all in place.
if inj and rst and tops:
    with tempfile.TemporaryDirectory() as td:
        t = pathlib.Path(td); src = t / 'src'; wd = t / 'wd'
        def g(*a, cwd=src): return subprocess.run(['git', '-c', 'gc.auto=0', *a], cwd=cwd, capture_output=True, text=True).stdout.strip()
        (src / 'boards' / 'x').mkdir(parents=True); (src / 'results' / 'r').mkdir(parents=True)
        (src / 'boards' / 'x' / 'board.json').write_text('{"top": "boards/x/top.asm"}'); (src / 'boards' / 'x' / 'top.asm').write_text('        bits 16\n')
        for i in range(3): (src / 'results' / 'r' / ('keep%d.txt' % i)).write_text('evidence %d\n' % i)
        g('init', '-q'); g('add', '-A'); g('-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-m', 'base')
        sys.path.insert(0, str(ROOT / 'tools')); import m16_test as MT
        saved_root = MT.ROOT; MT.ROOT = src
        try: MT.make_workdir(wd, rev=g('rev-parse', 'HEAD'))
        finally: MT.ROOT = saved_root
        junction = (wd / 'results' / 'r' / 'keep0.txt').is_file()
        check('sparse layout: the working copy\'s results/ is a junction to the source tree\'s (the precondition of the next check)', junction, sorted(p.name for p in (wd / 'results').glob('*/*')) if (wd / 'results').exists() else 'no results/')
        if junction:
            for mode in (True, False):
                info = inj(wd, 'BUG_ONE', commit=mode) if mode is False else inj(wd, 'BUG_ONE')
                rst(wd, info)
            left = sorted(p.name for p in (src / 'results' / 'r').glob('*'))
            check('restore_mutant RED: after a committed and an uncommitted mutant, every file of the source tree\'s results/ is still there', left == ['keep0.txt', 'keep1.txt', 'keep2.txt'], left)
            check('restore_mutant: the working copy\'s results/ junction is back and still reaches the source tree\'s files', (wd / 'results' / 'r' / 'keep2.txt').is_file(),
                  sorted(p.name for p in (wd / 'results').glob('*/*')) if (wd / 'results').exists() else 'no results/')
            check('restore_mutant: the working copy is back at base, clean', g('rev-parse', 'HEAD', cwd=wd) == g('rev-parse', 'HEAD') and not g('status', '--porcelain', '--', 'boards', cwd=wd), g('status', '--porcelain', cwd=wd))
        MT.rmtree(wd)
if True:
    with tempfile.TemporaryDirectory() as td:
        R = M.Runner(types.SimpleNamespace(work=td, timeout=None))
        en = renv(R, 'BUG_ONE', False); er = renv(R, 'BUG_ONE', True); ef0 = renv(R, None, True)
        check('env, ordinary suite: NASMENV carries the define and the trace', '-DBUG_ONE' in en.get('NASMENV', '') and '-MD' in en.get('NASMENV', ''), en.get('NASMENV'))
        check('env D134: no run gets ATLAS_NASMENV_TESTMODE (mutscore never uses the D132 exemption)', all('ATLAS_NASMENV_TESTMODE' not in x for x in (en, er, ef0)), '')
        check('env D134: a release-capable run, mutant or FULL, has no NASMENV at all', 'NASMENV' not in er and 'NASMENV' not in ef0, (er.get('NASMENV'), ef0.get('NASMENV')))
    # D132 stays fully effective (D134): with the environment mutscore gives an ordinary suite, a real release build refuses; with the release-capable one it builds,
    # and its manifest carries no NASMENV record.  A clean shared clone of HEAD, ATLAS_BUILD_DATE pinned.
    with tempfile.TemporaryDirectory() as td:
        cl = pathlib.Path(td) / 'c'
        subprocess.run(['git', '-c', 'gc.auto=0', 'clone', '-q', '--shared', str(ROOT), str(cl)], check=True, capture_output=True)
        R = M.Runner(types.SimpleNamespace(work=str(pathlib.Path(td) / 'w'), timeout=None))
        def rel(e):
            e = dict(e, ATLAS_BUILD_DATE='2026-10-23')
            r = subprocess.run([sys.executable, 'tools/build.py', '--release', 'boards/86box-neat'], cwd=cl, env=e, capture_output=True, text=True, encoding='utf-8', errors='replace')
            mans = sorted((cl / 'build').rglob('RELEASE-*.manifest.json')) if (cl / 'build').is_dir() else []
            return r.returncode, r.stdout + r.stderr, mans
        rc1, o1, m1 = rel(renv(R, None, False))
        check('D132 under mutscore RED: the ordinary-suite environment (NASMENV set) makes a real --release refuse, no manifest written', rc1 != 0 and 'NASMENV is set' in o1 and not m1, o1[-200:])
        shutil.rmtree(cl / 'build', ignore_errors=True)
        rc2, o2, m2 = rel(renv(R, None, True))
        check('D134: the release-capable environment builds a real release whose manifest names no NASMENV', rc2 == 0 and m2 and all('nasmenv' not in p.read_text(encoding='utf-8') for p in m2), o2[-200:])
print('mutscore selftest: %d PASS, %d FAIL, %d RED caught, %d RED missed' % (tally['PASS'], tally['FAIL'], tally['RED-CAUGHT'], tally['RED-MISSED']))
sys.exit(1 if tally['FAIL'] or tally['RED-MISSED'] else 0)
