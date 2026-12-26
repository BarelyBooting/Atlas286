# SPDX-License-Identifier: MIT
"""D232 (AR-52): the E1 diagnostic test build (-DE1DIAG, src/core/e1diag.asm) can never pass as a release: python tests/test_m18_e1diag.py
  E1  tools/build.py --release with -DE1DIAG is REFUSED and writes nothing.
  E2  a -DE1DIAG build is a fixture: its banner names E1DIAG, tools/relcheck.py classify() says 'switches' (not 'release' or 'development'), and the image holds the
      diagnostic's own start text.  Control: a build with no define has neither.
  E3  RED: that fixture's manifest edited to claim mode "release" is REFUSED by tools/verify-build.py (exit 1).
  E4  without the define the image is the one this tree builds anyway: the diagnostic adds bytes only under -DE1DIAG (no e1diag text in the plain image).
Builds run in a private export of HEAD (git archive), never in this tree's build/.  Exit 1 on a FAIL, 2 if it could not run.
The tests themselves are run in 86Box by tools/e1/e1diag86.py (normal, and the three REDs) and on iron by the bench script; this suite pins the release side."""
import io, json, os, pathlib, shutil, subprocess, sys, tarfile, tempfile
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import relcheck

fails = 0
def check(name, ok, msg=''):
    global fails
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:300])
    fails += 0 if ok else 1

def export():
    d = pathlib.Path(tempfile.mkdtemp(prefix='m18e1d-'))
    tar = subprocess.run(['git', 'archive', 'HEAD'], cwd=ROOT, capture_output=True, check=True).stdout
    tarfile.open(fileobj=io.BytesIO(tar)).extractall(d, filter='data')
    for p in ('build/m8',):
        if (ROOT / p).is_dir():
            shutil.copytree(ROOT / p, d / p, dirs_exist_ok=True)
    return d

def build(d, defs, release=False):
    env = dict(os.environ)
    for k in ('ATLAS_NASM_DEFS', 'MKBUILD_BUG', 'ATLAS_STAMP_PLAIN', 'MKBUILD_TESTMODE', 'NASMENV', 'ATLAS_NASMENV_TESTMODE', 'ATLAS_IDENTITY_REFVER'):
        env.pop(k, None)
    if defs:
        env['ATLAS_NASM_DEFS'] = ' '.join(defs)
    r = subprocess.run([sys.executable, 'tools/build.py', 'boards/pb686'] + (['--release'] if release else []), cwd=d, env=env, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr

def combined(d):
    bd = d / 'build' / 'pb686'
    man = sorted(bd.glob('*COMBINED.manifest.json'))
    if not man:
        return None, None, None
    m = json.loads(man[-1].read_text())
    name = next(f['name'] for f in m['files'] if f.get('role') == 'combined')
    return man[-1], m, (bd / name).read_bytes()

try:
    d1 = export()
    rc, out = build(d1, ['-DE1DIAG'], release=True)
    wrote = (d1 / 'build' / 'pb686').is_dir() and any((d1 / 'build' / 'pb686').rglob('*.BIN'))
    check('E1 --release with -DE1DIAG is refused, nothing written', rc != 0 and 'RELEASE REFUSED' in out and not wrote, (rc, out.strip()[-160:]))

    d2 = export()
    rc, out = build(d2, ['-DE1DIAG'])
    mp, man, img = combined(d2)
    if rc or img is None:
        check('E2 the -DE1DIAG fixture builds', False, out[-300:])
    else:
        st = relcheck.stamp_of(img)
        kind = relcheck.classify({'stamp': st})
        check('E2 the -DE1DIAG banner names E1DIAG, classify() = switches, the diagnostic text is in the image, the manifest says fixture',
              'E1DIAG' in st['tokens'] and kind == 'switches' and b'E1DIAG TEST BUILD' in img and man.get('mode') == 'fixture', (st['text'], kind, man.get('mode')))
        man2 = dict(man, mode='release')
        mp.write_text(json.dumps(man2, indent=1))
        r = subprocess.run([sys.executable, 'tools/verify-build.py', str(mp)], cwd=d2, capture_output=True, text=True)
        check('E3 RED: that manifest edited to claim "release" is refused by verify-build (exit 1)', r.returncode == 1 and 'REFUSED' in (r.stdout + r.stderr), (r.returncode, (r.stdout + r.stderr).strip()[-200:]))

    d3 = export()
    rc, out = build(d3, [])
    _, man, img = combined(d3)
    if rc or img is None:
        check('E4 the plain build', False, out[-300:])
    else:
        st = relcheck.stamp_of(img)
        check('E4 control: the plain build has no E1DIAG token, no diagnostic text, and classify() is not switches',
              'E1DIAG' not in st['tokens'] and b'E1DIAG TEST BUILD' not in img and relcheck.classify({'stamp': st}) != 'switches', (st['text'],))
except subprocess.CalledProcessError as e:
    print('COULD-NOT-RUN', e)
    sys.exit(2)
print('fails:', fails)
sys.exit(1 if fails else 0)
