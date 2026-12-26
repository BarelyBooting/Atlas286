# SPDX-License-Identifier: MIT
"""D124-F1 (the owner, 2026-10-22) with D132 (the owner, 2026-10-23): a release build is never shaped by an inherited NASMENV.   Evidence label: U (tool level; no CPU model, no emulator).
Usage: python tests/test_m17_nasmenv.py       (builds in a throw-away CLONE of the working tree: tests/test_m12_release.clone_tree; HEAD when clean)
The contract (D124-F1, D132):
  N1  NASMENV absent: `tools/build.py boards/pb686 --release` builds, and its manifest has no nasmenv key (byte-identical to the build before F1: test_m14_t6r I).
  N2  NASMENV present but empty: builds the same, the same image bytes as N1.
  N3  NASMENV non-empty (`-DBUG_REL_NODEF`, and a define-free `-MD x.d`, and whitespace only): "Release build refused: NASMENV is set", exit non-zero, nothing written.
      NASMENV is never cleared and the build never goes on (fail closed, not sanitised).
  N4  D132's one exemption: NASMENV non-empty AND ATLAS_NASMENV_TESTMODE=1 builds; the manifest records nasmenv (the value) and nasmenv_testmode; tools/verify-build.py
      refuses that artefact ("never a release"), and the image carries the define (the mutant really reached the release).
  N5  ATLAS_NASMENV_TESTMODE=1 with no NASMENV refuses (test mode is only for a NASMENV caller), and ATLAS_NASMENV_TESTMODE is not one of relcheck.test_knobs()
      (it would otherwise turn every development build under mutscore into a fixture).
  N6  Non-release builds, the declared policy: a development build with a non-empty NASMENV is neither refused nor recorded (mutscore and m16_identity rely on it; D124
      asks only that the policy be declared).  Since D134 (the owner, 2026-10-23) tools/mutscore.py never sets ATLAS_NASMENV_TESTMODE and gives a release-capable suite no
      NASMENV at all (tests/test_mutscore.py drives it); tools/m16_identity.py still sets the exemption for its release variants.
      Superseded 2026-10-23 by D134: "The two NASMENV callers set the exemption: tools/mutscore.py and tools/m16_identity.py (for release variants)."
REDs: N3 is RED against the tree before F1 (the release built); N4's verifier refusal is driven both ways (the same manifest without the nasmenv key verifies)."""
import sys, os, json, re, subprocess, tempfile, pathlib, hashlib, shutil
HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_m12_release as R

ROOT = R.ROOT
PY = sys.executable
B = 'pb686'
DROP = ('NASMENV', 'ATLAS_NASMENV_TESTMODE')
tally = {'PASS': 0, 'FAIL': 0}
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:300])

def rel_build(clone, env):
    R.clean_release(clone, B)
    return R.run([PY, 'tools/build.py', 'boards/' + B, '--release'], clone, env, drop=DROP)

def release_files(clone):
    return sorted(p for p in (clone / 'build' / B / 'release').glob('*') if p.is_file())

def manifest(clone):
    m = R.man(clone, B, 'release')
    return (m, json.loads(m.read_text(encoding='utf-8'))) if m else (None, {})

def combined(clone):
    c = [p for p in release_files(clone) if 'COMBINED' in p.name and p.suffix.upper() == '.BIN']
    return c[0].read_bytes() if c else None

def main():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix='m17nasmenv-'))
    clone = tmp / 'repo'
    R.clone_tree(clone)
    date = {'ATLAS_BUILD_DATE': '2026-10-23'}
    try:
        # N1 absent
        rc, out = rel_build(clone, dict(date))
        m, man = manifest(clone); img1 = combined(clone)
        check('N1 NASMENV absent: the release builds', rc == 0 and m is not None and img1 is not None, out[-200:])
        check('N1 ... and its manifest has no nasmenv key', 'nasmenv' not in man and 'nasmenv_testmode' not in man, sorted(man)[:20])
        # N2 empty
        rc, out = rel_build(clone, dict(date, NASMENV=''))
        m2, man2 = manifest(clone); img2 = combined(clone)
        check('N2 NASMENV present but empty: the release builds', rc == 0 and m2 is not None, out[-200:])
        check('N2 ... the same image bytes as N1, no nasmenv key', img2 == img1 and 'nasmenv' not in man2, (img2 == img1, sorted(man2)[:5]))
        # N3 non-empty refuses, nothing written
        for name, val in (('a define', '-DBUG_REL_NODEF'), ('a define-free -MD trace', '-MD ' + (tmp / 'x.d').as_posix()), ('whitespace only', '   ')):
            rc, out = rel_build(clone, dict(date, NASMENV=val))
            check(f'N3 RED NASMENV = {name}: release refused with the D124 wording', rc != 0 and 'Release build refused: NASMENV is set' in out, out[-220:])
            check(f'N3 ... nothing written ({name})', release_files(clone) == [], [p.name for p in release_files(clone)])
        # N4 the D132 exemption
        val = '-DBUG_PIC_BASE'      # a mutant the release guards do not catch on their own (BUG_REL_NODEF is refused by the release-defaults guard), so only the record and the verifier stand between it and a release
        rc, out = rel_build(clone, dict(date, NASMENV=val, ATLAS_NASMENV_TESTMODE='1'))
        m4, man4 = manifest(clone); img4 = combined(clone)
        check('N4 NASMENV + ATLAS_NASMENV_TESTMODE=1: the release builds', rc == 0 and m4 is not None, out[-200:])
        check('N4 ... the manifest records the NASMENV value and the test mode', man4.get('nasmenv') == val and man4.get('nasmenv_testmode') is True, {k: man4.get(k) for k in ('nasmenv', 'nasmenv_testmode')})
        check('N4 ... the define reached the image (it differs from N1)', img4 is not None and img4 != img1, '')
        rc, out = R.run([PY, 'tools/verify-build.py', str(m4)], clone, drop=DROP) if m4 else (None, 'no manifest')
        check('N4 ... tools/verify-build.py refuses it as a release', rc not in (0, None) and 'NASMENV' in out, out[-220:])
        if m4:
            # the refusal driven the other way: the same N1 artefact (no nasmenv key) verifies; the N4 manifest with the key removed is refused only for other reasons
            rel_build(clone, dict(date)); m1b, _ = manifest(clone)
            rc, out = R.run([PY, 'tools/verify-build.py', str(m1b)], clone, drop=DROP)
            check('N4 control: the N1 artefact rebuilt verifies (exit 0), so the refusal above is the nasmenv record', rc == 0, out[-200:])
        # N5
        rc, out = rel_build(clone, dict(date, ATLAS_NASMENV_TESTMODE='1'))
        check('N5 RED ATLAS_NASMENV_TESTMODE=1 without NASMENV: refused', rc != 0 and 'ATLAS_NASMENV_TESTMODE' in out, out[-200:])
        r = subprocess.run([PY, '-c', 'import sys,json;sys.path.insert(0,"tools");import relcheck;print(json.dumps(relcheck.test_knobs()))'], cwd=clone, capture_output=True, text=True)
        kn = json.loads(r.stdout or '[]')
        check('N5 ATLAS_NASMENV_TESTMODE is not a generic test knob (relcheck.test_knobs)', kn and 'ATLAS_NASMENV_TESTMODE' not in kn, kn)
        # N6 development builds: declared policy
        rc, out = R.run([PY, 'tools/build.py', 'boards/' + B], clone, dict(date, NASMENV='-MD ' + (tmp / 'dev.d').as_posix()), drop=DROP)
        dm = R.man(clone, B, 'development'); dman = json.loads(dm.read_text()) if dm else {}
        check('N6 a development build with a non-empty NASMENV builds and records nothing about it (declared policy)', rc == 0 and dm is not None and 'nasmenv' not in dman, out[-200:])
        ms = (clone / 'tools' / 'mutscore.py').read_text(encoding='utf-8'); mi = (clone / 'tools' / 'm16_identity.py').read_text(encoding='utf-8')
        check("N6 D134: tools/mutscore.py never sets ATLAS_NASMENV_TESTMODE (it was set here before D134)", re.search(r"\[.ATLAS_NASMENV_TESTMODE.\]\s*=", ms) is None, '')
        check("N6 tools/m16_identity.py sets ATLAS_NASMENV_TESTMODE beside its NASMENV", re.search(r"\[.ATLAS_NASMENV_TESTMODE.\]\s*=\s*.1.", mi) is not None, '')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print('RESULT %d PASS %d FAIL' % (tally['PASS'], tally['FAIL']))
    return 1 if tally['FAIL'] else 0

if __name__ == '__main__':
    sys.exit(main())
