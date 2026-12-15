# SPDX-License-Identifier: MIT
"""M15 tooling task 2 (D80 / recommendations A.2; D70 class 1: tools and tests, no ROM source).  python tests/test_m15_plain.py
ATLAS_STAMP_PLAIN=1 makes a fallback build whose banner names no switch (a tests-only knob).  Guard under test:
  G-MAN  the build manifest records EVERY test-only knob that is set (field `test_env`: MKBUILD_BUG and ATLAS_STAMP_PLAIN, any mode, not only MKBUILD_TESTMODE)
  G-VER  tools/verify-build.py refuses an image whose manifest records ATLAS_STAMP_PLAIN (exit 1), AND an image whose banner omits the define names its own manifest lists
         (the signature of a plain image, so a manifest that lost `test_env` is still caught: a second, differently shaped detection)
  G-NOTE tools/burnnote.py (the burn-note generator) refuses the same images with exit 1 and writes no note
Fixtures, each driven both ways (good must pass, bad must be refused):
  F-FULL     FULL build, no knob                 good: no test_env key ; verify exit 0 ; note written
  F-FALLBACK -DM15_NO_A1 -DM15_NO_B3, no knob    good: banner names NO_A1 NO_B3 ; verify exit 0 (fixture) ; note written
  F-PLAIN    the same fallback with ATLAS_STAMP_PLAIN=1   bad: test_env records it ; verify exit 1 ; note refused
  F-PLAIN-NM F-PLAIN with `test_env` deleted from the manifest (old manifest shape)   bad: still refused (banner/defs signature)
  F-BUG      FULL with MKBUILD_BUG=datelit (no test mode)   bad-record: test_env records MKBUILD_BUG
Exit 1 on any failed good check or missed RED."""
import sys, os, json, pathlib, subprocess, shutil, tempfile, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
BD = ROOT / 'build' / 'pb686'
D0 = '2026-03-04'
tally = collections.Counter()
def good(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:300])
def red(name, ok, msg=''):
    tally['RED-CAUGHT' if ok else 'RED-MISSED'] += 1
    print('PASS RED' if ok else 'FAIL RED', name, '|', str(msg)[:300])

def build(defs=(), env=None):
    e = dict(os.environ)
    for k in ('ATLAS_NASM_DEFS', 'ATLAS_BUILD_DATE', 'MKBUILD_BUG', 'ATLAS_STAMP_PLAIN', 'MKBUILD_TESTMODE'): e.pop(k, None)
    e['ATLAS_BUILD_DATE'] = D0
    if defs: e['ATLAS_NASM_DEFS'] = ' '.join(defs)
    e.update(env or {})
    for p in set(BD.glob('*.manifest.json')) | set(BD.glob('*FALLBACK*')):
        p.unlink(missing_ok=True)
    r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'build.py'), 'boards/pb686'], env=e, capture_output=True, text=True, cwd=ROOT)
    ms = sorted(BD.glob('*.manifest.json'))
    return r.returncode, r.stdout + r.stderr, ms

def stage(manifest, drop_test_env=False):
    """copy a manifest and the files it lists into a fresh directory (so a later build cannot disturb it); optionally delete test_env"""
    m = json.loads(manifest.read_text())
    d = pathlib.Path(tempfile.mkdtemp(prefix='plain-'))
    for f in m['files']:
        shutil.copy(manifest.parent / f['name'], d / f['name'])
    if drop_test_env:
        m.pop('test_env', None)
    (d / manifest.name).write_text(json.dumps(m))
    return d, d / manifest.name, m

def run(tool, *a):
    r = subprocess.run([sys.executable, str(ROOT / 'tools' / tool), *a, '--root', str(ROOT)], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr

def note(path):
    return run('burnnote.py', str(path))

dirs = []
try:
    # F-FULL
    rc, out, ms = build()
    good('F-FULL builds', rc == 0 and len(ms) == 1, out[-200:])
    import re
    good('UX-T-21 F-FULL the success line carries the mode: OK (development) <path> ...', re.search(r'^OK [(]development[)] ', out, re.M) is not None, out[-250:])
    d, mp, m = stage(ms[0]); dirs.append(d)
    good('F-FULL manifest records no test knob: no test_env key', 'test_env' not in m, m.get('test_env', 'absent'))
    v = run('verify-build.py', str(mp))
    good('F-FULL verify-build exit 0', v[0] == 0, v[1][-200:])
    vl = v[1].strip().splitlines()
    good('UX-T-10 F-FULL the last line is the overall result: RESULT: VERIFIED (1 manifest)', vl[-1] == 'RESULT: VERIFIED (1 manifest)', vl[-1:])
    good('UX-T-11 F-FULL a candidate-shaped VERIFIED line has no fixture wording', vl[-2].startswith('VERIFIED ') and 'FIXTURE' not in vl[-2], vl[-2:])
    nrc, nout = note(mp)
    good('F-FULL burn note written (exit 0, names the file and commit)', nrc == 0 and m['files'][0]['name'] in nout and m['commit'] in nout, nout[-250:])
    good('UX-T-12 F-FULL burn note has no fixture WARNING line', nrc == 0 and 'WARNING' not in nout, nout[:300])
    # F-FALLBACK
    rc, out, ms = build(['-DM15_NO_A1', '-DM15_NO_B3'])
    good('F-FALLBACK builds', rc == 0 and len(ms) == 1, out[-200:])
    good('UX-T-21 F-FALLBACK the success line says fixture and names the defines: OK (fixture, defines -DM15_NO_A1 -DM15_NO_B3: not a candidate) <path> ...',
         re.search(r'^OK [(]fixture, defines -DM15_NO_A1 -DM15_NO_B3: not a candidate[)] ', out, re.M) is not None, out[-250:])
    d, mp, m = stage(ms[0]); dirs.append(d)
    good('F-FALLBACK banner names NO_A1 NO_B3 and no test_env', 'NO_A1 NO_B3' in m['stamp'] and 'test_env' not in m, (m['stamp'], m.get('test_env', 'absent')))
    v = run('verify-build.py', str(mp))
    good('F-FALLBACK verify-build exit 0', v[0] == 0, v[1][-200:])
    vl = v[1].strip().splitlines()
    good('UX-T-11 F-FALLBACK VERIFIED stays the first word and says FIXTURE, self-consistent only, not a candidate',
         v[0] == 0 and any(l.startswith('VERIFIED ') and ': FIXTURE (self-consistent only. This is a variant, not the default M15 candidate. Burn it only when the authorised request explicitly names this variant and its expected SHA-256)' in l for l in vl), vl)
    good('UX-T-10 F-FALLBACK the last line is RESULT: VERIFIED (1 manifest)', vl[-1] == 'RESULT: VERIFIED (1 manifest)', vl[-1:])
    n = note(mp)
    good('F-FALLBACK burn note written (fallbacks are burnable, D79)', n[0] == 0, n[1][-250:])
    nl_ = n[1].splitlines()
    good('UX-T-12 F-FALLBACK burn note: line 1 is the BURN NOTE, line 2 a WARNING naming the defines; the note is still written (not refused)',
         n[0] == 0 and nl_[0].startswith('BURN NOTE') and nl_[1].startswith('WARNING: fixture build (defines: -DM15_NO_A1 -DM15_NO_B3)') and 'check the burn request names exactly this variant' in nl_[1], nl_[:3])
    # F-PLAIN
    rc, out, ms = build(['-DM15_NO_A1', '-DM15_NO_B3'], {'ATLAS_STAMP_PLAIN': '1'})
    good('F-PLAIN builds (the knob still works for the byte-identity compares)', rc == 0 and len(ms) == 1, out[-200:])
    d, mp, m = stage(ms[0]); dirs.append(d)
    good('F-PLAIN banner names no switch (so the knob really took effect)', 'NO_A1' not in m['stamp'], m['stamp'])
    red('F-PLAIN manifest records ATLAS_STAMP_PLAIN in test_env', 'ATLAS_STAMP_PLAIN' in (m.get('test_env') or {}), m.get('test_env', 'MISSING'))
    vrc, vout = run('verify-build.py', str(mp))
    red('F-PLAIN verify-build refuses (exit 1, names the knob)', vrc == 1 and 'ATLAS_STAMP_PLAIN' in vout, '%d %s' % (vrc, vout[-250:]))
    red('UX-T-10 F-PLAIN the last line is RESULT: REFUSED (1 of 1 manifest refused), with no VERIFIED anywhere', vout.strip().splitlines()[-1] == 'RESULT: REFUSED (1 of 1 manifest refused)' and 'VERIFIED' not in vout, vout[-200:])
    nrc, nout = note(mp)
    red('F-PLAIN burn note refuses (exit 1, no note text)', nrc == 1 and 'ATLAS_STAMP_PLAIN' in nout and 'BURN NOTE' not in nout, '%d %s' % (nrc, nout[-250:]))
    # F-PLAIN-NM: the manifest lost test_env
    d2, mp2, m2 = stage(ms[0], drop_test_env=True); dirs.append(d2)
    good('F-PLAIN-NM really has no test_env', 'test_env' not in m2)
    vrc, vout = run('verify-build.py', str(mp2))
    red('F-PLAIN-NM verify-build still refuses (banner omits the defines the manifest lists)', vrc == 1 and 'banner' in vout, '%d %s' % (vrc, vout[-250:]))
    nrc, nout = note(mp2)
    red('F-PLAIN-NM burn note still refuses', nrc == 1 and 'BURN NOTE' not in nout, '%d %s' % (nrc, nout[-250:]))
    # F-BUG
    rc, out, ms = build((), {'MKBUILD_BUG': 'datelit,consistency'})
    good('F-BUG builds', rc == 0 and len(ms) == 1, out[-200:])
    m = json.loads(ms[0].read_text())
    red('F-BUG manifest records MKBUILD_BUG (outside test mode too)', (m.get('test_env') or {}).get('MKBUILD_BUG') == 'datelit,consistency', m.get('test_env', 'MISSING'))
    frc, fout, fms = build(['-Z'])
    red('UX-T-19 a NASM failure (ATLAS_NASM_DEFS=-Z) ends with a BUILD FAILED line naming the mode and the exit code, keeps the exit code, and writes no manifest',
        frc != 0 and re.search(r'^BUILD FAILED [(]fixture[)]: NASM exited %d; the first error is above; no image was written$' % frc, fout.strip().splitlines()[-1]) is not None and not fms, '%d %s' % (frc, fout[-250:]))
    ur = subprocess.run([sys.executable, str(ROOT / 'tools' / 'build.py'), 'boards/pb686', '--help'], capture_output=True, text=True, cwd=ROOT)
    boards = sorted(p.name for p in (ROOT / 'boards').iterdir() if (p / 'board.json').is_file())
    good('UX-T-20 build.py --help: exit 0, usage, every board directory that has a board.json (derived), the two modes and the output folder',
         ur.returncode == 0 and 'usage: python tools/build.py boards/<name> [--release]' in ur.stdout and all(b in ur.stdout for b in boards) and len(boards) >= 2 and '--release' in ur.stdout and 'build/<name>/' in ur.stdout, (ur.returncode, ur.stdout))
    for nm in ('pb686', 'boards/nosuchboard'):
        ur = subprocess.run([sys.executable, str(ROOT / 'tools' / 'build.py'), nm], capture_output=True, text=True, cwd=ROOT)
        red('UX-T-20 build.py %s (not a board directory): exit 1, BUILD REFUSED naming the missing board.json and every board, no traceback' % nm,
            ur.returncode == 1 and 'BUILD REFUSED' in ur.stderr and 'has no board.json' in ur.stderr and all(b in ur.stderr for b in boards) and 'Traceback' not in ur.stderr, (ur.returncode, ur.stderr[-300:]))
    ur = subprocess.run([sys.executable, str(ROOT / 'tools' / 'build.py'), 'boards/pb686', '--bogus'], capture_output=True, text=True, cwd=ROOT)
    red('UX-T-20 build.py with an unknown flag is still a usage error (exit 1, usage on stderr), not a help request', ur.returncode == 1 and 'usage: python tools/build.py' in ur.stderr, (ur.returncode, ur.stderr[-200:]))
    # a tool run on a population of zero is a refusal, not a pass
    e = pathlib.Path(tempfile.mkdtemp(prefix='plain-empty-')); dirs.append(e)
    en = note(e)
    red('burn note on an empty directory refuses (exit 1)', en[0] == 1, en)
    ev = run('verify-build.py', str(e))
    red('UX-T-10 verify-build on an empty directory: exit 1 and the last line is RESULT: REFUSED', ev[0] == 1 and ev[1].strip().splitlines()[-1].startswith('RESULT: REFUSED') and 'VERIFIED' not in ev[1], ev)
    for flag in ('-h', '--help'):
        hr = subprocess.run([sys.executable, str(ROOT / 'tools' / 'verify-build.py'), flag], capture_output=True, text=True)
        good('UX-T-09 verify-build %s: exit 0, usage and the exit contract, no "unknown argument"' % flag,
             hr.returncode == 0 and 'usage:' in hr.stdout and 'Exit: 0 VERIFIED' in hr.stdout and '1 REFUSED' in hr.stdout and '2 COULD-NOT-RUN' in hr.stdout and 'unknown argument' not in hr.stdout, (hr.returncode, hr.stdout[-300:]))
    br = subprocess.run([sys.executable, str(ROOT / 'tools' / 'verify-build.py'), '--bogus'], capture_output=True, text=True)
    red('UX-T-09 a bad argument is still a usage error (exit 2), not a help request', br.returncode == 2 and 'unknown argument' in br.stdout and 'usage:' in br.stdout, (br.returncode, br.stdout))
finally:
    for d in dirs:
        shutil.rmtree(d, ignore_errors=True)
    build()      # leave a plain FULL build, as the other suites do
print('PASS %(PASS)d FAIL %(FAIL)d RED-CAUGHT %(RED-CAUGHT)d RED-MISSED %(RED-MISSED)d' % tally)
sys.exit(1 if tally['FAIL'] or tally['RED-MISSED'] else 0)
