# SPDX-License-Identifier: MIT
"""C1: the RED matrix.  For every guard of the conformance harness (tests/test_c1.py) there is a build switch that BREAKS exactly the behaviour that guard protects; this driver builds
each broken image, runs the harness on it and requires that (a) the harness exits non-zero and (b) every test id named below FAILED (a different test failing instead does not count).
It also runs the GREEN control (no switch) first: a red matrix is only meaningful next to a green control.  The -DNO_C1_* rows check that each SWITCH builds and that the harness still
passes in its reduced form (the tests that need the removed piece print COULD-NOT-RUN, never PASS).
Usage: python tests/c1_red.py [switch ...]        (default: all rows)     Exit 0 only if every row behaves as stated."""
import subprocess, sys, re, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
RED = [  # switch, the check ids that must FAIL
    ('BUG_C1_NOXOR', ['C1-13']),
    ('BUG_C1_PIXKEEP', ['C1-13']),
    ('BUG_C1_BANK', ['C1-13']),
    ('BUG_C1_SCROLLFILL', ['C1-13']),
    ('BUG_C1_GLYPH_BYTE_ORDER', ['C1-13', 'C1-14a']),
    ('BUG_C1_FONT_ALIAS', ['C1-15a']),
    ('BUG_C1_PAGE', ['C1-08e']),
    ('BUG_C1_FORCE_INIT', ['C1-19a']),
    ('BUG_C1_AL7', ['C1-04a']),
    ('BUG_C1_3BF', ['C1-03e', 'C1-07']),
    ('BUG_C1_PRESERVE', ['C1-18']),
    ('BUG_C1_CRTC', ['C1-02a', 'C1-03b']),
    ('BUG_C1_NO66', ['C1-12a']),
    ('BUG_C1_VPT_NOVEC', ['C1-05a']),
    ('BUG_C1_CLRMDA', ['C1-03e']),
    ('BUG_C1_NOMASK7', ['C1-04b']),
    ('BUG_C1_TTYATTR', ['C1-09']),
    ('BUG_C1_NOEQ', ['C1-01b']),
    ('BUG_C1_SNOW40', ['C1-10d']),
]
SWITCHES = [('NO_C1_VIDEO', []), ('NO_C1_GFX', []), ('NO_C1_FONT', []), ('NO_C1_SNOW', ['C1-11a']), ('NO_C1_BELL', []), ('NO_C1_1F', [])]      # reduced builds: the harness must pass except the listed ids, which MUST fail (the feature is gone)


def run(switch):
    args = [sys.executable, str(ROOT / 'tests' / 'test_c1.py')] + ([f'-D{switch}'] if switch else [])
    r = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, env=dict(__import__('os').environ, PYTHONIOENCODING='utf-8'))
    out = r.stdout
    fails = [l.split()[1] for l in out.splitlines() if l.startswith('FAIL ')]
    return r.returncode, fails, out.count('\nPASS') + out.startswith('PASS'), out.count('COULD-NOT-RUN'), r.stderr[-300:]


def main(argv):
    rows = [x for x in RED if not argv or x[0] in argv]
    bad = 0
    if not argv:
        rc, fails, npass, ncnr, err = run(None)
        ok = rc == 0 and not fails
        bad += not ok
        print(f'{"PASS" if ok else "FAIL"} GREEN control: exit {rc}, {npass} PASS, {len(fails)} FAIL, {ncnr} COULD-NOT-RUN {err.strip()}')
    for sw, want in rows:
        rc, fails, npass, ncnr, err = run(sw)
        hit = [w for w in want if any(f == w or f.startswith(w) for f in fails)]
        miss = [w for w in want if w not in hit]
        ok = rc != 0 and not miss
        bad += not ok
        print(f'{"PASS" if ok else "FAIL"} RED -D{sw}: harness exit {rc}; expected to fail {want}; failed ids {sorted(set(fails))[:8]}{" MISSING " + str(miss) if miss else ""} {err.strip()}')
    if not argv:
        for sw, expect in SWITCHES:
            rc, fails, npass, ncnr, err = run(sw)
            ok = (rc == 0 and not fails) if not expect else (rc != 0 and sorted(set(fails)) == sorted(expect))
            bad += not ok
            print(f'{"PASS" if ok else "FAIL"} SWITCH -D{sw}: builds, harness exit {rc}, {npass} PASS, {len(fails)} FAIL {sorted(set(fails))[:6]} (expected FAIL ids: {expect or "none"}), {ncnr} COULD-NOT-RUN {err.strip()}')
    print(f'\nred matrix: {bad} row(s) misbehaved')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
