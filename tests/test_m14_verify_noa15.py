# SPDX-License-Identifier: MIT
"""M14 FIX3-4: tools/verify-build.py derives the expected help text for the build's own switches (the manifest's `defs`), as tools/build.py and mkhelp.py do.
Before: the verifier tried only the two A15 texts (development / release) and refused the -DM14_NO_A15 image, which carries the M13 wording by design.
Checks (tool level, no CPU model): V1 the NOA15 image verifies; V2 the normal development image still verifies; V3 the NOA15 manifest pointed at the A15 image
(A15 wording swapped in) is refused for the help text; V4 the A15 manifest pointed at the NOA15 image is refused for the help text (the other direction).
Usage: python tests/test_m14_verify_noa15.py   (builds boards/pb686 three times into build/pb686; leaves the normal build in place)"""
import json, os, pathlib, shutil, subprocess, sys, tempfile, time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import importlib.util
spec = importlib.util.spec_from_file_location('verify_build', ROOT / 'tools' / 'verify-build.py')
vb = importlib.util.module_from_spec(spec); spec.loader.exec_module(vb)

fails = 0


def check(name, ok, msg=''):
    global fails
    fails += not ok
    print('PASS' if ok else 'FAIL', name, '|', msg)


def build(defs, dest):
    env = dict(os.environ)
    env.pop('ATLAS_NASM_DEFS', None)
    if defs:
        env['ATLAS_NASM_DEFS'] = ' '.join(defs)
    t0 = time.time()
    r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'build.py'), 'boards/pb686'], cwd=ROOT, env=env, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(r.stdout + r.stderr)
    # M18: build/pb686 is shared with other suites (fallback and release builds leave their own manifests there), so copy only
    # the manifest this build wrote and the files it names; a stale manifest beside it made verify_target refuse the directory.
    src = ROOT / 'build' / 'pb686'
    fresh = [p for p in src.glob('*.manifest.json') if p.stat().st_mtime >= t0 - 2]
    assert len(fresh) == 1, fresh
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    shutil.copy2(fresh[0], dest)
    for f in json.loads(fresh[0].read_text())['files']:
        shutil.copy2(src / f['name'], dest)
    return dest


def man(d):
    # M15 STAMP: a fallback build writes its own -FALLBACK- named files into build/pb686 and nothing cleans them,
    # so the directory may hold older fallback manifests beside the plain one this test copied; only the plain one counts.
    ms = sorted(p for p in d.glob('*.manifest.json') if '-FALLBACK-' not in p.name)
    assert len(ms) == 1, ms
    return ms[0]


def verify(d):
    code, out = vb.verify_target(str(d), str(ROOT))
    return code, '\n'.join(out)


tmp = pathlib.Path(tempfile.mkdtemp(prefix='noa15-'))
try:
    a15 = build([], tmp / 'a15')
    noa = build(['-DM14_NO_A15'], tmp / 'noa15')
    build([], tmp / 'restore')                         # leave the ordinary build in build/pb686
    c, o = verify(noa)
    check('V1 the -DM14_NO_A15 image (M13 help wording) verifies', c == 0 and 'VERIFIED' in o, 'code=%d %s' % (c, o.splitlines()[-1] if o else ''))
    c, o = verify(a15)
    check('V2 the ordinary development image (A15 wording) still verifies', c == 0 and 'VERIFIED' in o, 'code=%d %s' % (c, o.splitlines()[-1] if o else ''))
    # V3: the A15-wording image under the NOA15 manifest's switches -> the help text must not match
    sw = tmp / 'swapped'
    shutil.copytree(a15, sw)
    mp = man(sw)
    m = json.loads(mp.read_text())
    m['defs'] = ['-DM14_NO_A15']
    mp.write_text(json.dumps(m, indent=2))
    c, o = verify(sw)
    check('V3 NOA15 manifest + an image carrying the A15 wording is refused for the help text', c == 1 and 'help text' in o, 'code=%d %s' % (c, ' / '.join(l.strip() for l in o.splitlines()[-2:])))
    # V4: the other direction: the NOA15 image under a manifest that claims no switches
    sw2 = tmp / 'swapped2'
    shutil.copytree(noa, sw2)
    mp = man(sw2)
    m = json.loads(mp.read_text())
    m['defs'] = []
    mp.write_text(json.dumps(m, indent=2))
    c, o = verify(sw2)
    check('V4 an A15 manifest (no switches) + an image carrying the M13 wording is refused for the help text', c == 1 and 'help text' in o, 'code=%d %s' % (c, ' / '.join(l.strip() for l in o.splitlines()[-2:])))
finally:
    shutil.rmtree(tmp, ignore_errors=True)
sys.exit(1 if fails else 0)
