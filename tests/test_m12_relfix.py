# SPDX-License-Identifier: MIT
"""M12-RELFIX: the release-contract defects F3 (test knobs in a release), F4 (`nogit` / unknown commit / silent git skip), F5 (verify-build --root), F6 (the build
is actually checked: smoke s1/candidate runs verify-build; exit-code contract for the bench kit).   Evidence label: U (tool level; no CPU model, no emulator).
Usage: python tests/test_m12_relfix.py       (builds in a throw-away CLONE of the working tree: tools/treesnap.py, D120 (2); HEAD when clean)

Every group has a positive and a RED partner; a RED here is a deliberately weakened guard or a fixture that must make the new check fail:
  F3  every derived test knob (relcheck.test_knobs(), derived from the sources) refuses a release;  RED: MKBUILD_TESTMODE=1 + MKBUILD_BUG lets the artefact through the builder,
      its manifest records the knob and the verifier refuses it;  weakened verifier (test_knobs check removed) accepts it
  F4  non-git tree: release refused; RED nogit artefact is refused by the verifier; weakened verifier (nogit/commit checks removed) says VERIFIED;
      commit absent from the repo verified against: refused (exit 1); git unavailable: exit 2 COULD-NOT-RUN, never a silent VERIFIED
  F5  --root PATH / --root=PATH, both slash styles; nonexistent root refused (exit 1); unknown argument exit 2; the root used is printed;  RED: weakened parser / guard
  T   D52 namespace: test-mode artefacts are TESTONLY-<ver>-<commit>-..., never RELEASE-; every derived knob combination leaves no RELEASE- file; RED: testname (broken naming path) caught by the builder
      guards and, with them off, refused by the verifier; hand renames in both directions refused
  F6  smoke row_candidate fails on a refused manifest and passes on a good one;  RED: row_candidate with the verify call removed passes the tampered build;  verify_target() exit contract"""
import sys, os, json, re, shutil, subprocess, tempfile, pathlib, hashlib
HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_m12_release as R

ROOT = R.ROOT
PY = sys.executable
res = {}
def ck(name, ok, detail=''):
    res[name] = (bool(ok), detail)

def vraw(cwd, args, env_extra=None, script='tools/verify-build.py'):
    return R.run([PY, script] + [str(a) for a in args], cwd, env_extra)

def knobs_of(clone):
    r = subprocess.run([PY, '-c', 'import sys,json;sys.path.insert(0,"tools");import relcheck;print(json.dumps(relcheck.test_knobs()))'], cwd=clone, capture_output=True, text=True)
    return json.loads(r.stdout)

def weaken(clone, dst, edits):
    """copy clone/tools to dst/tools with text edits {file: [(old, new)]}; every `old` must exist (a weakening that matched nothing is a broken fixture)"""
    shutil.copytree(clone / 'tools', dst / 'tools')
    if not (dst / 'boards').exists(): shutil.copytree(clone / 'boards', dst / 'boards')      # 0.94: tools/mkhelp.py reads the board's profile.inc (which Setup rows it has)
    if not (dst / 'src').exists(): shutil.copytree(clone / 'src', dst / 'src')      # 0.95: and src/core/priv.inc beside itself, whatever --root says (which builds have the MFM row)
    for f, pairs in edits.items():
        p = dst / 'tools' / f; t = p.read_text(encoding='utf-8')
        for old, new in pairs:
            assert old in t, 'fixture does not match %s: %r' % (f, old)
            t = t.replace(old, new)
        p.write_text(t, encoding='utf-8')

def main():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix='m12fix-'))
    clone = tmp / 'repo'
    R.clone_tree(clone)
    try:
        body(clone, tmp)
    except Exception:
        import traceback; traceback.print_exc(); res['EXC test crashed'] = (False, '')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    bad = [k for k, (ok, _) in res.items() if not ok]
    for k, (ok, d) in res.items():
        print('%s %s%s' % ('PASS' if ok else 'FAIL', k, '' if ok or not d else '  [' + str(d)[:300].replace('\n', ' | ') + ']'))
    print('%d checks, %d FAIL' % (len(res), len(bad)))
    return 1 if bad else 0

def body(clone, tmp):
    B = 'pb686'
    rc, out = R.build(clone, B, release=True)
    ck('P0 positive: a clean-tree release builds with no knob set', rc == 0 and R.man(clone, B, 'release') is not None, out[-200:])
    ck('UX-T-21 the release success line carries the mode: OK (release) <path> ...', re.search(r'^OK [(]release[)] ', out, re.M) is not None, out[-250:])
    good = R.tmp_copy(clone, B)
    gm = [p for p in good.iterdir() if p.name.endswith('.manifest.json')][0]
    R.clean_release(clone, B)

    # ------------------------------------------------------------ F3
    kn = knobs_of(clone)
    ck('F3-0 the knob list is derived from the sources and covers MKBUILD_BUG, MKHELP_BUG, ATLAS_HELP_FILE (population not empty)', kn and {'MKBUILD_BUG', 'MKHELP_BUG', 'ATLAS_HELP_FILE'} <= set(kn), kn)
    for k in kn:
        val = {'MKBUILD_BUG': 'dirty', 'MKHELP_BUG': 'maxlen', 'ATLAS_HELP_FILE': str(clone / 'src/setup/help.txt')}.get(k, '1')
        rc, out = R.run([PY, 'tools/build.py', 'boards/' + B, '--release'], clone, {k: val, 'ATLAS_BUILD_DATE': '2026-10-09'})
        ck('F3 %s set: a release refuses, names the variable, writes nothing' % k, rc != 0 and k in out and not R.files(clone, B, '*RELEASE*'), out[-250:])
    rc, out = R.run([PY, 'tools/build.py', 'boards/' + B, '--release'], clone, {'MKBUILD_TESTMODE': '1'})
    ck('F3 MKBUILD_TESTMODE=1 alone (no knob) is refused too', rc != 0 and 'MKBUILD_TESTMODE' in out and not R.files(clone, B, '*RELEASE*'), out[-200:])
    rc, out = R.run([PY, 'tools/build.py', 'boards/' + B, '--release'], clone, {'MKBUILD_BUG': 'noop', 'MKBUILD_TESTMODE': '1', 'MKHELP_BUG': 'maxlen'})
    ck('F3 test mode does not open the other knobs: MKHELP_BUG still refuses a release', rc != 0 and 'MKHELP_BUG' in out and not R.files(clone, B, '*RELEASE*'), out[-200:])
    rc, out = R.run([PY, 'tools/build.py', 'boards/' + B, '--release'], clone, {'MKBUILD_BUG': 'consistency,stampmark,manifestmark', 'MKBUILD_TESTMODE': '1'})
    rm = R.man(clone, B, 'release')
    mj = json.loads(rm.read_text()) if rm else {}
    ck('F3-RED test mode: the builder accepts the knob (so the refusal above is that guard); the manifest RECORDS test_knobs', rc == 0 and rm is not None and mj.get('test_knobs') == ['consistency', 'manifestmark', 'stampmark'], (mj.get('test_knobs'), out[-200:]))
    rcv, outv = vraw(clone, [rm]) if rm else (0, 'no manifest')
    ck('F3-RED2 ... and the verifier refuses that artefact because of test_knobs', rcv == 1 and 'test-only knobs' in outv, outv)
    d = json.loads(rm.read_text()); d['test_knobs'] = []; rm.write_text(json.dumps(d))
    rcv2, outv2 = vraw(clone, [rm])
    ck('F3-RED3 same artefact with the test_knobs record removed is still refused by the OTHER layers (the TESTONLY- names fail the release name rule) -- the record is not the sole barrier', rcv2 == 1 and 'test-only' not in outv2, outv2)
    R.clean_release(clone, B)
    wk = tmp / 'weak_f3'; weaken(clone, wk, {'verify-build.py': [("if testart: p.append(", "if False: p.append(")]})
    rc, out = R.run([PY, 'tools/build.py', 'boards/' + B, '--release'], clone, {'MKBUILD_BUG': 'noop', 'MKBUILD_TESTMODE': '1'})      # an unknown knob name changes nothing: the artefact is correct except for the test-mode record
    rm = R.man(clone, B, 'release')
    if rm:
        r_ok = vraw(clone, [rm])
        r_weak = vraw(clone, [rm, '--root', clone], script=str(wk / 'tools/verify-build.py'))
        ck('F3-RED4 weakened verifier (test_knobs check removed) accepts a test-mode release whose only defect is the record; the real verifier refuses it', r_ok[0] == 1 and 'test-only knobs' in r_ok[1] and r_weak[0] == 0 and 'VERIFIED' in r_weak[1], (r_ok, r_weak))
    else:
        ck('F3-RED4 weakened verifier accepts a test-mode release', False, out[-300:])
    R.clean_release(clone, B)

    namespace_group(clone, tmp, B, good)

    # ------------------------------------------------------------ F4
    nog = tmp / 'nogit'
    shutil.copytree(clone, nog, ignore=shutil.ignore_patterns('.git', 'build'))
    (nog / 'build').mkdir()
    shutil.copy2(clone / 'build' / 'version.inc', nog / 'build' / 'version.inc') if (clone / 'build' / 'version.inc').exists() else None
    rc, out = R.run([PY, 'tools/build.py', 'boards/' + B, '--release'], nog, {'ATLAS_BUILD_DATE': '2026-10-09'})
    ck('F4 release in a tree without git: refused, nothing written', rc != 0 and 'no git commit' in out and not R.files(nog, B, 'RELEASE*'), out[-200:])
    rc, out = R.run([PY, 'tools/build.py', 'boards/' + B], nog, {})
    dm = R.man(nog, B, 'development')
    ck('F4 a DEVELOPMENT build without git still works and says nogit (dev builds may)', rc == 0 and dm is not None and json.loads(dm.read_text())['commit'] == 'nogit', out[-200:])
    rc, out = R.run([PY, 'tools/build.py', 'boards/' + B, '--release'], nog, {'MKBUILD_BUG': 'dirty,consistency,manifestmark', 'MKBUILD_TESTMODE': '1', 'ATLAS_BUILD_DATE': '2026-10-09'})
    nm = R.man(nog, B, 'release')
    ck('F4-RED the builder with the guards off writes TESTONLY-<ver>-nogit-... (the F3 artefact exists)', rc == 0 and nm is not None and 'nogit' in nm.name, out[-300:])
    if nm:
        rcv, outv = vraw(clone, [nm])
        ck('F4-RED2 ... and the verifier refuses it for `nogit` (name, commit)', rcv == 1 and 'nogit' in outv and 'not a git commit' in outv and 'VERIFIED' not in outv, outv)
        wk = tmp / 'weak_f4'
        weaken(clone, wk, {'relcheck.py': [("if st['commit'] and not re.fullmatch(r'[0-9a-f]{7,}', st['commit']):", "if False:"), ("re.match(r'^' + prefix + r'-([^-]+)-([0-9a-f]{7,})-', n)", "re.match(r'^' + prefix + r'-([^-]+)-([0-9a-f]{7,}|nogit)-', n)")],
                           'verify-build.py': [("if testart: p.append(", "if False: p.append("), ("if not re.fullmatch(r'[0-9a-f]{7,}', str(m['commit'])):", "if False:"), ("elif g is not None and g.returncode != 0:", "elif False:"), ("if mode == 'release' and (not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', full)", "if False and (not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', full)")]})
        rw = vraw(clone, [nm, '--root', clone], script=str(wk / 'tools/verify-build.py'))
        ck('F4-RED3 weakened verifier (nogit accepted, absent commit ignored, as before the fix) says VERIFIED for the nogit release: the new checks are what refuses', rw[0] == 0 and 'VERIFIED' in rw[1], rw)
    # commit absent from the repo verified against
    other = tmp / 'other'      # an Atlas source tree in ANOTHER git repo: the release commit is not in it
    shutil.copytree(clone, other, ignore=shutil.ignore_patterns('.git', 'build'))
    subprocess.run(['git', 'init', '-q'], cwd=other, check=True); subprocess.run(['git', 'add', '-A'], cwd=other, check=True, capture_output=True)
    subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-m', 'x'], cwd=other, check=True)
    rc0, o0 = vraw(clone, [gm])
    ck('F4 control: the good release verifies against the repo that built it (exit 0)', rc0 == 0 and 'VERIFIED' in o0, o0)
    rc1, o1 = vraw(clone, [gm, '--root', other])
    ck('F4 a release whose commit is not in the repo it is verified against is refused (exit 1)', rc1 == 1 and 'not present in the repository' in o1, o1)
    empty_path = tmp / 'nopath'; empty_path.mkdir()
    rc2, o2 = vraw(clone, [gm], {'PATH': str(empty_path)})
    ck('F4 git unavailable: COULD-NOT-RUN exit 2, never VERIFIED and never exit 0', rc2 == 2 and 'COULD-NOT-RUN' in o2 and 'VERIFIED' not in o2, o2)
    ck('UX-T-10 git unavailable: the last line is RESULT: COULD-NOT-RUN (1 of 1 manifest had a check that could not run)', o2.strip().splitlines()[-1] == 'RESULT: COULD-NOT-RUN (1 of 1 manifest had a check that could not run)', o2)
    plain = tmp / 'plain'; shutil.copytree(clone, plain, ignore=shutil.ignore_patterns('.git', 'build'))
    rc3, o3 = vraw(clone, [gm, '--root', plain])
    ck('F4 root that is not a git repository: COULD-NOT-RUN exit 2', rc3 == 2 and 'COULD-NOT-RUN' in o3, o3)
    # the dev set of the clone does not need git for its commit (dev may be nogit); a development manifest still verifies
    rc, out = R.build(clone, B)
    rcd, od = vraw(clone, [R.man(clone, B, 'development')], {'PATH': str(empty_path)})
    ck('F4 a development manifest still verifies without git (the commit re-check is for releases)', rcd == 0, od)

    # ------------------------------------------------------------ F5
    forms = [('--root PATH (backslashes)', ['--root', str(clone)]), ('--root=PATH (backslashes)', ['--root=' + str(clone)]),
             ('--root PATH (forward slashes)', ['--root', str(clone).replace('\\', '/')]), ('--root=PATH (forward slashes)', ['--root=' + str(clone).replace('\\', '/')]),
             ('--root first, target last', ['--root=' + str(clone)])]
    for nm_, a in forms:
        args = ([*a, gm] if 'first' in nm_ else [gm, *a])
        rc, o = vraw(clone, args)
        ck('F5 %s: accepted, VERIFIED, and prints the root used' % nm_, rc == 0 and 'VERIFIED' in o and 'root: ' in o and pathlib.Path(o.split('root: ')[1].splitlines()[0].strip()).resolve() == clone.resolve(), o)
    for nm_, a in (('--root NONEXISTENT', ['--root', str(tmp / 'nope')]), ('--root=NONEXISTENT', ['--root=' + str(tmp / 'nope')]), ('--root=/nonexistent/repo', ['--root=/nonexistent/repo'])):
        rc, o = vraw(clone, [gm, *a])
        ck('F5 %s: refused (exit 1), not VERIFIED' % nm_, rc == 1 and 'REFUSED' in o and 'VERIFIED' not in o, o)
    rc, o = vraw(clone, [gm, '--root', tmp])
    ck('F5 --root that exists but is not an Atlas tree: refused (exit 1), no traceback', rc == 1 and 'not an Atlas 286 source tree' in o and 'Traceback' not in o, o)
    for nm_, a in (('--bogus', [gm, '--bogus']), ('--root with no path', [gm, '--root']), ('two targets', [gm, gm]), ('--rootx=PATH', [gm, '--rootx=' + str(clone)]), ('no target', [])):
        rc, o = vraw(clone, a)
        ck('F5 unknown/bad argument (%s): exit 2, usage, never ignored' % nm_, rc == 2 and 'usage' in o and 'VERIFIED' not in o, o)
    wk = tmp / 'weak_f5'
    weaken(clone, wk, {'verify-build.py': [("root = x[len('--root='):]", "pass"), ("if not root.is_dir():", "if False:"), ("elif x.startswith('-') and x != '-':", "elif False:")]})
    rc, o = vraw(clone, [R.man(clone, B, 'development'), '--root=/nonexistent/repo'], script=str(wk / 'tools/verify-build.py'))
    ck('F5-RED weakened parser (the pre-fix behaviour): --root=/nonexistent/repo is silently ignored and VERIFIED -- the check above discriminates', rc == 0 and 'VERIFIED' in o, o)
    rc, o = vraw(clone, [gm, '--bogus'], script=str(wk / 'tools/verify-build.py'))
    ck('F5-RED2 weakened parser: an unknown argument is swallowed as a second positional only if it is not an option; with the option check removed it is a positional (exit 2 by count)', rc == 2, o)

    # ------------------------------------------------------------ F6
    rc, out = R.build(clone, '86box-neat')
    ck('F6-0 both boards built as development in the clone', rc == 0 and R.build(clone, B)[0] == 0)
    script = r'''
import sys, json, importlib.util, pathlib
root = pathlib.Path(sys.argv[1]); sys.path.insert(0, str(root / "tools"))
sp = importlib.util.spec_from_file_location("smoke", root / "tools" / "smoke.py"); sm = importlib.util.module_from_spec(sp); sys.modules["smoke"] = sm; sp.loader.exec_module(sm)
if len(sys.argv) > 2 and sys.argv[2] == "weak": sm.verify_build_mod = lambda: type("V", (), {"verify_target": staticmethod(lambda *a, **k: (0, []))})
built = {}
for m, glob_dir, pat in (("ami286", "86box-neat", "AMIC206.BIN"), ("pb286", "pb686", "ATLAS286-PB686-CANDIDATE-NOT-BURNED-*.BIN")):
    files = sorted((root / "build" / glob_dir).glob(pat))
    mm = sm.BANNER.search(files[0].read_bytes())
    built[m] = {"banner": mm.group(0).decode() if mm else None, "files": files}
ctx = type("C", (), {"built": built, "defs": [], "a": type("A", (), {"image_dir": [], "manifest": None})()})()   # UXP2: row_candidate reads ctx.a.image_dir since 9040afa (a normal, not frozen-image, run)
row = sm.Row("s1/candidate", "S1")
sm.row_candidate(ctx, row)
print(json.dumps({"status": row.status, "detail": row.detail, "vb": row.info.get("verify_build")}))
'''
    sp = tmp / 'cand.py'; sp.write_text(script)
    def cand(*extra):
        rc, o = R.run([PY, str(sp), str(clone), *extra], clone)
        try: return json.loads(o.strip().splitlines()[-1])
        except Exception: return {'status': 'ERR', 'detail': o[-300:], 'vb': None}
    c = cand()
    ck('F6a s1/candidate on the good build: PASS, and it ran verify-build on both boards (exit 0 recorded, manifests derived from the files)', c['status'] == 'PASS' and c['vb'] and all(v['exit'] == 0 for v in c['vb'].values()) and set(c['vb']) == {'ami286', 'pb286'}, c)
    mp = R.man(clone, B, 'development'); orig = mp.read_text()
    d = json.loads(orig); d['files'][0]['sha256'] = '0' * 64; mp.write_text(json.dumps(d))
    c = cand()
    ck('F6a-RED a manifest that no longer matches its image (sha256) makes s1/candidate FAIL via verify-build, all other candidate checks being fine', c['status'] == 'FAIL' and 'verify-build exit 1' in c['detail'], c)
    c = cand('weak')
    ck('F6a-RED2 with the verify call removed (the pre-fix row) the same tampered build PASSES: the verify call is what fails it', c['status'] == 'PASS', c)
    mp.write_text(orig)
    # the hand-renamed dev image: copy a dev image as RELEASE-, with a manifest that says release
    t = R.tmp_copy(clone / 'build' / B, None)
    dmn = [p for p in t.iterdir() if p.name.endswith('.manifest.json')][0]
    for p in list(t.iterdir()):
        if p.suffix == '.BIN': p.rename(p.with_name('RELEASE-%s' % p.name))
    d = json.loads(dmn.read_text()); d['mode'] = 'release'
    for f in d['files']: f['name'] = 'RELEASE-' + f['name']
    (t / ('RELEASE-' + dmn.name)).write_text(json.dumps(d)); dmn.unlink()
    rc, o = vraw(clone, [t])
    ck('F6b a dev image copied and renamed RELEASE- by hand is REFUSED by `python tools/verify-build.py <dir>` (exit 1)', rc == 1 and 'REFUSED' in o, o)
    rc, o = vraw(clone, [good])
    ck('F6b exit contract 0: the untouched release directory verifies', rc == 0, o)
    ck('F6b exit contract 2: git unavailable (see F4) and usage errors (see F5); 1: refusals (above)', res.get('F4 git unavailable: COULD-NOT-RUN exit 2, never VERIFIED and never exit 0', (False,))[0] and res.get('F5 unknown/bad argument (--bogus): exit 2, usage, never ignored', (False,))[0])
    r = subprocess.run([PY, '-c', 'import sys,importlib.util as u;s=u.spec_from_file_location("vb","tools/verify-build.py");m=u.module_from_spec(s);s.loader.exec_module(m);c,l=m.verify_target(sys.argv[1]);print(c)', str(good)], cwd=clone, capture_output=True, text=True)
    ck('F6b the importable verify_target(path) returns (0, lines) for the good set (the benchkit call)', r.stdout.strip() == '0', r.stdout + r.stderr)

def namespace_group(clone, tmp, B, good):
    """D426: a test-mode build (a fixture) goes to build/<board>/release/ as TESTONLY-<version>-<commit>-..., never under the release names; every knob combination, derived from the sources, is built and none may leave a release name."""
    ver = re.search(r'VERSION = "([^"]+)"', (clone / 'tools/build.py').read_text()).group(1).rstrip()      # D228 item 5: file names take the text without the field's padding
    sys.path.insert(0, str(ROOT / 'tools')); import relcheck; sh = relcheck.head7(clone)      # D248: the one stamp-width helper
    src = lambda f, rx: sorted(set(re.findall(rx, (clone / 'tools' / f).read_text(encoding='utf-8'))))
    bugs = src('build.py', r'_bug\("([a-z]+)"\)'); hbugs = src('mkhelp.py', r"active\('([a-z_]+)'\)")
    ck('T0 knob populations derived from the sources are non-empty (MKBUILD_BUG %d names, MKHELP_BUG %d names)' % (len(bugs), len(hbugs)), len(bugs) > 10 and len(hbugs) > 5 and 'testname' in bugs, (bugs, hbugs))
    rdir = clone / 'build' / B / 'release'
    def release_named(): return [n for n in R.files(clone, B, '*RELEASE*') if not n.startswith('TESTONLY-')]
    def wipe(): R.clean_release(clone, B)
    rc, out = R.run([PY, 'tools/build.py', 'boards/' + B, '--release'], clone, {'MKBUILD_BUG': 'noop', 'MKBUILD_TESTMODE': '1'})
    names = sorted(p.name for p in rdir.glob('TESTONLY-*'))
    pre = 'TESTONLY-%s-%s-' % (ver, sh)
    ck('T1 a test-mode build writes exactly TESTONLY-<version>-<commit>-ATLAS286-PB686-{COMBINED,U41-LOW-EVEN,U40-HIGH-ODD}.BIN + manifest, and no release name',
       rc == 0 and names == sorted(pre + x for x in ('ATLAS286-PB686-COMBINED.BIN', 'ATLAS286-PB686-COMBINED.manifest.json', 'ATLAS286-PB686-U40-HIGH-ODD.BIN', 'ATLAS286-PB686-U41-LOW-EVEN.BIN')) and not release_named(), (names, out[-200:]))
    tm = [x for x in rdir.glob('TESTONLY-*.manifest.json')][0]
    rcv, outv = vraw(clone, [tm])
    ck('T2 the verifier takes the manifest (not the name) and refuses a test-mode artefact as a test-only fixture, never a deliverable', rcv == 1 and 'test-only artefact' in outv and 'VERIFIED' not in outv, outv)
    tdir = tmp / 'tdir'; tdir.mkdir()
    for q in rdir.glob('TESTONLY-*'): shutil.copy2(q, tdir / q.name)
    # every knob combination: no release name may ever result
    wipe(); bad = []
    combos = [('MKBUILD_BUG', b) for b in bugs] + [('MKHELP_BUG', b) for b in hbugs] + [('ATLAS_HELP_FILE', str(clone / 'src/setup/help.txt'))] + [('ATLAS_NASM_DEFS', d) for d in ('-DSYMMAP', '-DBUG_REL_NODEF', '-DNO_G_SPIN', '-DRELEASE_BUILD', '-DSYMMAP -DATLAS_EXT_PROBE')]
    n = 0
    for k, v in combos:
        for label, rel in (('dev', False), ('release', True), ('release+testmode+define/consistency guards off', True)):
            env = {k: v}
            if label.startswith('release+'):
                env['MKBUILD_TESTMODE'] = '1'
                env['MKBUILD_BUG'] = (v + ',defs,consistency') if k == 'MKBUILD_BUG' else 'defs,consistency'
            elif label == 'release' and k == 'MKBUILD_BUG':
                env['MKBUILD_TESTMODE'] = '1'
            rc, out = R.run([PY, 'tools/build.py', 'boards/' + B] + (['--release'] if rel else []), clone, env); n += 1
            rn = release_named()
            if rn: bad.append((k, v, label, rn))
            wipe()
    ck('T3 %d knob/mode combinations (every MKBUILD_BUG and MKHELP_BUG name, ATLAS_HELP_FILE, ATLAS_NASM_DEFS values incl. hand-supplied -DRELEASE_BUILD; dev, release, release in test mode with the define/consistency guards off) leave NO release name' % n, n > 60 and not bad, bad)
    # RED: a test-mode build whose naming path is broken (testname takes the release names) is caught by the builder and by the verifier
    rc, out = R.run([PY, 'tools/build.py', 'boards/' + B, '--release'], clone, {'MKBUILD_BUG': 'testname', 'MKBUILD_TESTMODE': '1'})
    ck('T4 broken builder path testname (a test-mode build under the release names): refused by the namespace guard, nothing written', rc != 0 and 'reserved' in out and not R.files(clone, B, '*RELEASE*'), out[-300:])
    rc, out = R.run([PY, 'tools/build.py', 'boards/' + B, '--release'], clone, {'MKBUILD_BUG': 'testname,namespace', 'MKBUILD_TESTMODE': '1'})
    ck('T4b testname,namespace (namespace guard off): the post-build name check (relcheck.name_problems) still refuses it, nothing left', rc != 0 and 'does not start TESTONLY-' in out and not R.files(clone, B, '*RELEASE*'), out[-300:])
    rc, out = R.run([PY, 'tools/build.py', 'boards/' + B, '--release'], clone, {'MKBUILD_BUG': 'testname,namespace,consistency', 'MKBUILD_TESTMODE': '1'})
    ms = sorted(rdir.glob('*.manifest.json'))
    ck('T4-RED testname,namespace,consistency: the test-mode build IS written under the release names (so T4 and T4b are those guards)', rc == 0 and ms and release_named(), out[-250:])
    rcv, outv = vraw(clone, [ms[0]]) if ms else (0, 'no manifest')
    ck('T4-RED2 ... and the verifier refuses it (test-only artefact AND the name)', rcv == 1 and 'test-only artefact' in outv and 'does not start TESTONLY-' in outv, outv)
    wipe()
    # the other direction: TESTONLY- on a genuine release or a development manifest; the release names hand-applied to a test artefact
    def renamed_set(src_dir, fn, edit):
        t = R.tmp_copy(src_dir, None)
        mp_ = [q for q in t.iterdir() if q.name.endswith('.manifest.json')][0]
        m = json.loads(mp_.read_text()); edit(m)
        for q in list(t.iterdir()):
            if q.suffix == '.BIN': q.rename(q.with_name(fn(q.name)))
        for f in m['files']: f['name'] = fn(f['name'])
        (t / fn(mp_.name)).write_text(json.dumps(m))
        if fn(mp_.name) != mp_.name: mp_.unlink()
        return t / fn(mp_.name)
    mgood = [q for q in good.iterdir() if q.name.endswith('.manifest.json')][0]
    mk = renamed_set(good, lambda n: pre + n, lambda m: None)
    rc, o = vraw(clone, [mk])
    ck('T5 a genuine release set renamed TESTONLY- by hand (manifest says release, no test_knobs): refused', rc == 1 and 'TESTONLY' in o, o)
    mt = renamed_set(tdir, lambda n: n.replace(pre, ''), lambda m: None)
    rc, o = vraw(clone, [mt])
    ck('T6 a test-mode artefact given the release names by hand (test_knobs kept): refused (test-only AND the name)', rc == 1 and 'test-only artefact' in o and 'does not start TESTONLY-' in o, o)
    md = renamed_set(tdir, lambda n: n, lambda m: m.update(mode='development', test_knobs=[]))
    rc, o = vraw(clone, [md])
    ck('T7 TESTONLY- names on a development manifest: refused (namespace reserved for test mode)', rc == 1 and 'reserved for test-mode' in o, o)
    rc, o = vraw(clone, [mgood])
    ck('T8 control: the genuine release set still verifies', rc == 0, o)

if __name__ == '__main__':
    sys.exit(main())
