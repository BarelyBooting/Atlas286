# SPDX-License-Identifier: MIT
"""tools/ci_suites.py: the declared COULD-NOT-RUN case, driven both ways.  python tests/test_ci_suites.py
Small stand-in suites are written to a scratch folder and run for real through the tool; nothing is built.  Exit 0 all PASS, 1 any FAIL.
G1 the declared case alone: exit 0, still shown as COULD-NOT-RUN, not counted as a PASS   G2 a plain pass: exit 0
R1 a real failure beside the declared case: exit 1   R2 the same case with no declaration: exit 2   R3 a second case that could not run: exit 2
R4 another case in its place: exit 2   R5 exit code 1 with no FAIL line: exit 2   R6 no PASS line: exit 2   R7 a suite that is missing: exit 2
R8 nothing but declared cases: exit 2   R9 a crash before the declared line: exit 1   R10 a declaration with no text is refused
P1 recorded planted FAIL lines: exit 0, and the runner and the log say so   P2 one FAIL line more: exit 1, no such claim   P3 a planted fault not caught: exit 1
L1 the lists of this repository: the declared texts are printed by the suites they name"""
import collections, contextlib, io, pathlib, sys, tempfile
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import ci_suites as c

tally = collections.Counter()
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:300])


OK, DOC, BAD = "print('PASS a')\n", "print('COULD-NOT-RUN D1 [design document] not here')\n", "print('FA' + 'IL b')\n"
SUITES = {'t_ok': OK, 't_doc': OK + DOC + 'raise SystemExit(2)', 't_fail': OK + DOC + BAD + 'raise SystemExit(1)',
          't_two': OK + DOC + "print('COULD-NOT-RUN E2 no tool')\nraise SystemExit(2)", 't_other': OK + "print('COULD-NOT-RUN E2 no tool')\nraise SystemExit(2)",
          't_planted': OK + BAD, 't_extra': OK + BAD + BAD, 't_missed': OK + BAD + 'raise SystemExit(1)',
          't_rc1': OK + DOC + 'raise SystemExit(1)', 't_nopass': DOC + 'raise SystemExit(2)', 't_crash': OK + "raise RuntimeError('x')"}
D = ' cnr: D1 [design document]'
with tempfile.TemporaryDirectory(prefix='cis') as t:
    t = pathlib.Path(t)
    (t / 'tests').mkdir()
    for n, s in SUITES.items(): (t / 'tests' / (n + '.py')).write_text(s)
    c.ROOT = t
    def run(*lines):
        (t / 'list.txt').write_text('[shard 1]\n' + '\n'.join(lines) + '\n')
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out): rc = c.main([str(t / 'list.txt'), '--shard', '1', '--log-dir', str(t / 'logs'), '--timeout', '60'])
        except SystemExit as e: rc = e.code
        return rc, out.getvalue()
    rc, out = run('t_ok', 't_doc' + D)
    check('G1 the declared case alone', rc == 0 and '1 PASS, 0 FAIL, 1 COULD-NOT-RUN (1 of them declared' in out and out.splitlines()[1].startswith('COULD-NOT-RUN'), (rc, out.splitlines()[-1]))
    rc, out = run('t_ok' + D)
    check('G2 a plain pass, declaration unused', rc == 0 and '1 PASS' in out, rc)
    for tag, want, lines in (('R1 a real failure', 1, ('t_ok', 't_fail' + D)), ('R2 no declaration', 2, ('t_ok', 't_doc')), ('R3 a second case that could not run', 2, ('t_ok', 't_two' + D)),
                             ('R4 another case', 2, ('t_ok', 't_other' + D)), ('R5 exit 1 without a FAIL line', 2, ('t_ok', 't_rc1' + D)), ('R6 no PASS line', 2, ('t_ok', 't_nopass' + D)),
                             ('R7 a missing suite', 2, ('t_ok', 't_gone' + D)), ('R8 only declared cases', 2, ('t_doc' + D,)), ('R9 a crash', 1, ('t_ok', 't_crash' + D))):
        rc, out = run(*lines)
        check(tag, rc == want, 'exit %s, %s' % (rc, out.splitlines()[-1]))
    c.m.load_expected_fail = lambda: {n: 1 for n in ('t_planted', 't_extra', 't_missed')}
    rc, out = run('t_planted')
    log = (t / 'logs' / 't_planted.log').read_text()
    check('P1 recorded planted FAIL line: passes and says caught', rc == 0 and '1 ' + c.m.PLANTED in out and log.startswith('NOTE 1 ' + c.m.PLANTED) and '\nFAIL b' in log, (rc, out))
    for tag, n in (('P2 one FAIL line more than recorded', 't_extra'), ('P3 a planted fault not caught (suite exits 1)', 't_missed')):
        rc, out = run(n)
        log = (t / 'logs' / (n + '.log')).read_text()
        check(tag, rc == 1 and out.startswith('FAIL') and 'planted faults, caught' not in out + log, (rc, out))
    rc, _ = run('t_doc cnr:')
    check('R10 an empty declaration is refused', isinstance(rc, str), rc)
decl = [(n, text) for f in ('ci-suites.txt', 'ci-suites-extended.txt') for n, text in c.read_list(ROOT / '.github' / f, None) if text]
check('L1 each declared text is in the suite it names', decl and all('COULD-NOT-RUN ' + x in (ROOT / 'tests' / (n + '.py')).read_text(encoding='utf-8') for n, x in decl), decl)
print('PASS %d FAIL %d' % (tally['PASS'], tally['FAIL']))
sys.exit(1 if tally['FAIL'] else 0)
