# SPDX-License-Identifier: MIT
"""tools/ci_suites.py: the declared COULD-NOT-RUN case, driven both ways.  python tests/test_ci_suites.py
Small stand-in suites are written to a scratch folder and run for real through the tool; nothing is built.  Exit 0 all PASS, 1 any FAIL.
G1 the declared case alone: exit 0, still shown as COULD-NOT-RUN, not counted as a PASS   G2 a plain pass: exit 0
R1 a real failure beside the declared case: exit 1   R2 the same case with no declaration: exit 2   R3 a second case that could not run: exit 2
R4 another case in its place: exit 2   R5 exit code 1 with no FAIL line: exit 2   R6 no PASS line: exit 2   R7 a suite that is missing: exit 2
R8 nothing but declared cases: exit 2   R9 a crash before the declared line: exit 1   R10 a declaration with no text is refused
P1 recorded planted FAIL lines: exit 0, and the runner and the log say so   P2 one FAIL line more: exit 1, no such claim   P3 a planted fault not caught: exit 1
L1 the lists of this repository: the declared texts are printed by the suites they name   G3 words after a suite's name reach it as arguments
S1 the lists of this repository hold every board of test_m15_imgmatrix exactly once (the suite itself says which boards each listed entry runs)
S2 a planted gap fails it   S3 a planted overlap fails it   S4 a part that does not exist fails it   S5 the suite not listed at all fails it
S6 arguments on a suite that is not run in parts are refused"""
import collections, contextlib, io, pathlib, subprocess, sys, tempfile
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
          't_args': "import sys\nprint('PASS a' if sys.argv[1:] == ['--part', '2/2'] else 'FA' + 'IL %s' % sys.argv[1:])\n",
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
    rc, out = run('t_args --part 2/2', 't_ok')
    check('G3 words after the name reach the suite', rc == 0 and 't_args --part 2/2' in out and (t / 'logs' / 't_args_part_2-2.log').is_file(), (rc, out))
    rc, _ = run('t_doc cnr:')
    check('R10 an empty declaration is refused', isinstance(rc, str), rc)
decl = [(n, text) for f in ('ci-suites.txt', 'ci-suites-extended.txt') for n, text in c.read_list(ROOT / '.github' / f, None) if text]
check('L1 each declared text is in the suite it names', decl and all('COULD-NOT-RUN ' + x in (ROOT / 'tests' / (n + '.py')).read_text(encoding='utf-8') for n, x in decl), decl)

# a suite that runs its boards in parts: the listed parts together must hold every board of the tree exactly once
SPLIT = 'test_m15_imgmatrix'
LIVE = sorted(p.parent.name for p in (ROOT / 'boards').glob('*/board.json'))
seen = {}
def boards_of(args):
    """the boards the suite says it runs with these arguments; nothing is built"""
    if args not in seen:
        r = subprocess.run([sys.executable, str(ROOT / 'tests' / (SPLIT + '.py')), *args, '--list-boards'], capture_output=True, text=True, timeout=120)
        got = [l.split()[1:] for l in r.stdout.splitlines() if l.startswith('BOARDS ')]
        seen[args] = got[0] if r.returncode == 0 and len(got) == 1 else None
    return seen[args]
def cover(entries):
    """-> what is wrong with the list entries (name and arguments); empty = every board exactly once"""
    wrong, count = [], collections.Counter()
    for e in entries:
        name, *args = e.split()
        if name != SPLIT:
            if args: wrong.append('%s: arguments on a suite that is not run in parts' % e)
            continue
        b = boards_of(tuple(args))
        if b is None: wrong.append('%s: the suite refuses it' % e)
        else: count.update(b)
    if not LIVE: wrong.append('no boards')
    if [b for b in LIVE if not count[b]]: wrong.append('not run: %s' % ' '.join(b for b in LIVE if not count[b]))
    if [b for b in count if count[b] > 1]: wrong.append('run more than once: %s' % ' '.join(sorted(b for b in count if count[b] > 1)))
    if set(count) - set(LIVE): wrong.append('no such board: %s' % ' '.join(sorted(set(count) - set(LIVE))))
    return wrong
listed = [n for f in ('ci-suites.txt', 'ci-suites-extended.txt') for n, _ in c.read_list(ROOT / '.github' / f, None)]
mine = [e for e in listed if e.split()[0] == SPLIT]
check('S1 the listed entries of %s hold all %d boards exactly once' % (SPLIT, len(LIVE)), mine and not cover(listed), cover(listed) or '; '.join(mine))
rest = [e for e in listed if e.split()[0] != SPLIT]
one, two = SPLIT + ' --part 1/2', SPLIT + ' --part 2/2'
for tag, entries, want in (('S2 a planted gap: part 2 of 2 left out', [one], 'not run: '), ('S3 a planted overlap: part 2 of 2 twice', [one, two, two], 'run more than once: '),
                           ('S4 a part that does not exist', [one, two, SPLIT + ' --part 3/2'], 'the suite refuses it'), ('S5 the suite not listed at all', [], 'not run: '),
                           ('S6 arguments on a suite that is not split', [one, two, 'test_spdx --part 1/2'], 'not run in parts')):
    got = cover(rest + entries)
    check(tag, len(got) == 1 and want in got[0], got)
print('PASS %d FAIL %d' % (tally['PASS'], tally['FAIL']))
sys.exit(1 if tally['FAIL'] else 0)
