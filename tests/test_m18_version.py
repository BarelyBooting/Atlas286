# SPDX-License-Identifier: MIT
"""M18 VERSION, a fixed-width 5-character field (D164 item 3, D228 item 5): python tests/test_m18_version.py

D164 item 3: "VERSION becomes a fixed-width 5-character field, padded, from M18 on ("M18  ", later "1.0rc"), so the identity guard's version allowance works at
1.0rc."  The identity references made before it (m15ref "M15", the M17 tag "M17") have a 3-character field, so tools/m16_identity.py builds its candidates at the
reference's width: ATLAS_IDENTITY_REFVER, honoured by tools/build.py only beside ATLAS_NASMENV_TESTMODE=1 (D132: that mode is tools/m16_identity.py's alone, and
tools/verify-build.py refuses any release built in it).  Every build runs in a private clone of the tree; nothing here edits this tree.

  V1  tools/build.py VERSION is "0.9r7": 5 characters (rc7, 2026-12-26; was "0.9r6", before that "0.9r5", before that "0.9r4", before that "0.9r3", before that "0.9r2", before that "0.9r1", before that "M18  "), the text then spaces, the text not empty
  V2  RED: a VERSION of 3 characters, of 6, and one with a leading space, each set in a clone, are refused by tools/build.py before anything is written
  V3  a release build of the clone: the banner reads "Atlas 286 (universal) 0.9r7 (", tools/relcheck.py stamp_of gives the version "0.9r7", every file name
      starts RELEASE-0.9r7-<commit>-, and tools/verify-build.py says VERIFIED (exit 0)
  V4  RED: ATLAS_IDENTITY_REFVER without ATLAS_NASMENV_TESTMODE=1 is refused (development build)
  V5  with ATLAS_NASMENV_TESTMODE=1, NASMENV and ATLAS_IDENTITY_REFVER=M15 a development build carries the 3-character "M18"; RED: a reference field of 2
      characters ("M1") is refused; RED: a release built that way is refused by tools/verify-build.py (exit 1)
  V6  RED: the M17 configuration built WITHOUT the reference's width (refver None, so the 5-character field shifts the layout) is COULD-NOT-BUILD in
      tools/m16_identity.py compare_variant, never DIFFERENT (a RED cannot pass on a shifted layout); with the width it is IDENTICAL (control)
  V7  D231 item 1: ATLAS_IDENTITY_REFVER is also honoured beside ATLAS_STAMP_PLAIN=1 (the byte-compare suites test_m15_a1, test_m15_b3 and switchmatrix
      ident): a development build with ATLAS_IDENTITY_REFVER=M15 carries the 3-character "M18"; RED: tools/verify-build.py refuses that build (exit 1,
      naming ATLAS_STAMP_PLAIN); RED: a release built that way is refused too (by tools/build.py or by tools/verify-build.py).  V4 stays: the knob alone is refused.
  V8' D248 item 1 (the owner's AR-66, 2026-10-30): the commit stamp is the first 7 characters of the full hash (tools/relcheck.py head7), whatever git's
      abbreviation says.  Fixture: a root commit over the empty tree with a fixed author, committer, date and message, so its hash (95cca76e...) is the
      same in any repository, made in a clone on an orphan branch with the index emptied (the source tree stays in place), with no global or system git
      config and no hooks; and the blob "D247 fixture blob 361584904", whose hash (95cca7645...) shares the first 7 characters (found by
      <private scratch folder>, 361,584,904 trials).  Control: before the blob, only the commit has that prefix (else COULD-NOT-RUN, the
      objects named) and --short=7 gives 7.  With the blob, --short=7 gives 8, and a development build still stamps 95cca76 in the banner and the
      manifest and tools/verify-build.py accepts it.  RED: the clone's build.py put back to D246's --short=7 stamps 95cca76e and V8' fails (since D249
      the build's own final verify refuses it; until D249 the build wrote it).
  V8'' D249 (the owner's AR-67, 2026-10-30): with verify-build's width check also removed in the clone, the build writes a consistent 8-character set that the
      weakened verifier accepts; RED: tools/verify-build.py with the check restored refuses it (exit 1, naming the stamp).
      Superseded (D247, 2026-10-29, removed by D248 on the owner's word): V8, a RED that tools/build.py REFUSED the ambiguous prefix.
Exit 1 on a FAIL or RED-MISSED; exit 2 if it could not run (the whole suite, or a row: V8' on a prefix collision)."""
import sys, os, re, json, pathlib, shutil, subprocess, tempfile, stat, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import m16_identity as m
import relcheck
import treesnap

PY = sys.executable
B = 'pb686'
tally = collections.Counter()
VRX = re.compile(r'^VERSION = "([^"]*)"', re.M)


def good(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:400])


def cnr(name, why):
    tally['COULD-NOT-RUN'] += 1
    print('COULD-NOT-RUN', name, '|', why)


def red(name, ok, msg=''):
    tally['RED-CAUGHT' if ok else 'RED-MISSED'] += 1
    print('PASS RED' if ok else 'FAIL RED', name, '|', str(msg)[:400])


def rm(f, p, e):
    os.chmod(p, stat.S_IWRITE); f(p)


def env(**kw):
    e = dict(os.environ)
    for k in set(relcheck.test_knobs()) | {'ATLAS_NASM_DEFS', 'MKBUILD_BUG', 'MKBUILD_TESTMODE', 'NASMENV', 'ATLAS_NASMENV_TESTMODE', 'ATLAS_IDENTITY_REFVER', 'ATLAS_BUILD_DATE'}:
        e.pop(k, None)
    e.update(kw)
    return e


def build(c, release=False, **kw):
    r = subprocess.run([PY, 'tools/build.py', 'boards/' + B] + (['--release'] if release else []), cwd=c, capture_output=True, text=True, env=env(**kw), timeout=600)
    return r.returncode, r.stdout + r.stderr


def set_version(c, ver, commit=True):
    bp = c / 'tools' / 'build.py'
    t = bp.read_text(encoding='utf-8')
    bp.write_text(VRX.sub('VERSION = "%s"' % ver, t, count=1), encoding='utf-8', newline='')
    if commit:
        subprocess.run(['git', '-c', 'gc.auto=0', '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-am', 'version %r' % ver], cwd=c, check=True, capture_output=True)


def combined(c):
    bdir = c / 'build' / B
    mans = sorted(bdir.glob('*.manifest.json'))
    man = json.loads(mans[-1].read_text())
    comb = [f['name'] for f in man['files'] if f.get('role') == 'combined']
    return man, (bdir / comb[0]).read_bytes(), sorted(f['name'] for f in man['files'])


def verify(c):
    bdir = c / 'build' / B
    mans = sorted(bdir.glob('RELEASE-*.manifest.json')) or sorted(bdir.glob('*.manifest.json'))
    r = subprocess.run([PY, 'tools/verify-build.py', str(mans[-1])], cwd=c, capture_output=True, text=True, timeout=300)
    return r.returncode, r.stdout + r.stderr


WORK = pathlib.Path(tempfile.mkdtemp(prefix='m18v', dir=os.environ.get('M16_WORK') or tempfile.gettempdir()))
try:
    snap, was_dirty = treesnap.snapshot(ROOT)
    print('INFO tree under test: %s (%s)' % (snap[:7], 'working tree snapshot' if was_dirty else 'HEAD, clean tree'))
    ver = VRX.findall((ROOT / 'tools' / 'build.py').read_text(encoding='utf-8'))
    good('V1 tools/build.py has one VERSION, "0.9r7": 5 characters, the text then spaces', ver == ['0.9r7'] and len(ver[0]) == 5 and ver[0] == ver[0].rstrip().ljust(5) and ver[0].strip() != '', ver)

    for bad in ('M18', '0.9r7 ', ' 0.9r'):
        c, _ = m.make_base(ROOT, snap, WORK, 'v2_%d' % len(bad) + ('s' if bad.startswith(' ') else ''))
        set_version(c, bad, commit=False)
        rc, out = build(c)
        red('V2 VERSION %r (%d characters) is refused by tools/build.py, nothing written' % (bad, len(bad)), rc != 0 and '-character' in out and not (c / 'build' / B).is_dir(), (rc, out.strip()[-200:]))

    c, _ = m.make_base(ROOT, snap, WORK, 'v3')
    rc, out = build(c, release=True)
    if rc:
        good('V3 the release build of the clone succeeds', False, out[-300:])
    else:
        man, img, names = combined(c)
        st = relcheck.stamp_of(img)
        head = relcheck.head7(c)
        good('V3 the release banner reads "Atlas 286 (universal) 0.9r7 (" and stamp_of gives "0.9r7"', b'Atlas 286 (universal) 0.9r7 (' in img and st['version'] == '0.9r7' and man.get('version') == '0.9r7', (st['version'], man.get('version')))
        good('V3 every release file name starts RELEASE-0.9r7-%s-' % head, names and all(n.startswith('RELEASE-0.9r7-%s-' % head) for n in names), names)
        vr, vo = verify(c)
        good('V3 tools/verify-build.py says VERIFIED for that release (exit 0)', vr == 0 and 'VERIFIED' in vo, (vr, vo.strip()[-200:]))

    c, _ = m.make_base(ROOT, snap, WORK, 'v4')
    rc, out = build(c, ATLAS_IDENTITY_REFVER='M15')
    red('V4 ATLAS_IDENTITY_REFVER without ATLAS_NASMENV_TESTMODE=1 is refused', rc != 0 and 'ATLAS_IDENTITY_REFVER' in out, (rc, out.strip()[-200:]))

    c, _ = m.make_base(ROOT, snap, WORK, 'v5')
    tm = dict(ATLAS_NASMENV_TESTMODE='1', NASMENV='-DM18_ZZ_UNUSED')
    rc, out = build(c, ATLAS_IDENTITY_REFVER='M15', **tm)
    if rc:
        good('V5 a development build at the reference width M15 succeeds', False, out[-300:])
    else:
        _, img, _ = combined(c)
        good('V5 with ATLAS_IDENTITY_REFVER=M15 (identity test mode) the banner carries the 3-character "M18"', b'Atlas 286 (universal) M18 (' in img and relcheck.stamp_of(img)['version'] == 'M18', relcheck.stamp_of(img)['version'])
    c, _ = m.make_base(ROOT, snap, WORK, 'v5b')
    rc, out = build(c, ATLAS_IDENTITY_REFVER='M1', **tm)
    red('V5 a reference field of 2 characters ("M1") is refused: "M18" does not fit', rc != 0 and 'does not fit' in out, (rc, out.strip()[-200:]))
    c, _ = m.make_base(ROOT, snap, WORK, 'v5c')
    rc, out = build(c, release=True, ATLAS_IDENTITY_REFVER='M15', **tm)
    vr, vo = verify(c) if rc == 0 else (None, out)
    red('V5 a release built at the reference width in identity test mode is refused by tools/verify-build.py (exit 1)', rc == 0 and vr == 1, (rc, vr, vo.strip()[-200:]))
    c, _ = m.make_base(ROOT, snap, WORK, 'v7')
    rc, out = build(c, ATLAS_IDENTITY_REFVER='M15', ATLAS_STAMP_PLAIN='1')
    if rc:
        good('V7 a development build with ATLAS_STAMP_PLAIN=1 at the reference width M15 succeeds', False, out[-300:])
    else:
        _, img, _ = combined(c)
        good('V7 with ATLAS_STAMP_PLAIN=1 and ATLAS_IDENTITY_REFVER=M15 the banner carries the 3-character "M18"', b'Atlas 286 (universal) M18 (' in img and relcheck.stamp_of(img)['version'] == 'M18', relcheck.stamp_of(img)['version'])
        vr, vo = verify(c)
        red('V7 tools/verify-build.py refuses that STAMP_PLAIN + REFVER build (exit 1, names ATLAS_STAMP_PLAIN)', vr == 1 and 'ATLAS_STAMP_PLAIN' in vo, (vr, vo.strip()[-200:]))
    c, _ = m.make_base(ROOT, snap, WORK, 'v7r')
    rc, out = build(c, release=True, ATLAS_IDENTITY_REFVER='M15', ATLAS_STAMP_PLAIN='1')
    vr, vo = verify(c) if rc == 0 else (None, out)
    red('V7 a release built with ATLAS_STAMP_PLAIN=1 at the reference width is refused (tools/build.py, or tools/verify-build.py exit 1)', rc != 0 or vr == 1, (rc, vr, vo.strip()[-200:]))

    # V8' (D248 item 1, the owner's AR-66, 2026-10-30; replaces D247's refusal RED V8, removed on his explicit word): the stamp is the first 7 characters of the
    # full hash even where git's --short=7 answers 8.  The fixture commit and blob are fixed values and their hashes are asserted, so a change in how git
    # forms either object FAILs here instead of leaving a RED that tests nothing.  One clone; the fixture commit is made with no global or system config
    # and no hooks (D248 item 2), so nothing outside the test can change its bytes.
    V8_COMMIT, V8_BLOB, V8_N = '95cca76e26a6c616e727cefc7761de3c374a864b', '95cca764567880e59733b13ffd580ac1a20481c1', 361584904
    iso = WORK / 'v8-gitconfig'
    iso.write_text('')
    v8env = dict(os.environ, GIT_CONFIG_GLOBAL=str(iso), GIT_CONFIG_NOSYSTEM='1',
                 GIT_AUTHOR_NAME='Atlas 286 fixture', GIT_AUTHOR_EMAIL='fixture@atlas286.invalid', GIT_AUTHOR_DATE='1761696000 +0000',
                 GIT_COMMITTER_NAME='Atlas 286 fixture', GIT_COMMITTER_EMAIL='fixture@atlas286.invalid', GIT_COMMITTER_DATE='1761696000 +0000')
    c, _ = m.make_base(ROOT, snap, WORK, 'v8')
    g = lambda *a, **kw: subprocess.run(['git', '-c', 'gc.auto=0', '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=' + str(WORK / 'v8-nohooks'), *a],
                                        cwd=c, capture_output=True, text=True, env=v8env, **kw)
    g('checkout', '-q', '--orphan', 'd248')      # the source tree stays in place; the index is emptied and the root commit is made over the empty tree
    g('read-tree', '--empty')
    g('commit', '-q', '--no-verify', '--allow-empty', '-m', 'D247 fixture: a commit whose 7-character prefix a blob shares')
    full = g('rev-parse', 'HEAD').stdout.strip()
    good("V8' fixture: the root commit over the empty tree hashes to %s" % V8_COMMIT[:12], full == V8_COMMIT, full)
    objs = g('rev-parse', '--disambiguate=' + V8_COMMIT[:7]).stdout.split()      # D248 item 3: the prefix is checked before the blob is written
    if full != V8_COMMIT:
        pass      # FAILed above; the rows below would test another prefix
    elif objs != [V8_COMMIT]:
        cnr("V8' control", "the prefix %s already names %d objects in the repository before the fixture blob is written (the clone shares ROOT's objects): %s"
            % (V8_COMMIT[:7], len(objs), ', '.join('%s (%s)' % (o, g('cat-file', '-t', o).stdout.strip()) for o in objs)))
    else:
        good("V8' control: before the blob only the fixture commit has the prefix %s, and git rev-parse --short=7 HEAD gives 7 characters" % V8_COMMIT[:7],
             g('rev-parse', '--short=7', 'HEAD').stdout.strip() == V8_COMMIT[:7])
        bh = subprocess.run(['git', 'hash-object', '-w', '--stdin'], cwd=c, capture_output=True, env=v8env, input=b'D247 fixture blob %d\n' % V8_N).stdout.decode().strip()   # bytes: text mode would pipe CRLF and hash other content
        short = g('rev-parse', '--short=7', 'HEAD').stdout.strip()
        good("V8' fixture: the blob hashes to %s and git rev-parse --short=7 HEAD now gives 8 characters" % V8_BLOB[:12], bh == V8_BLOB and short == V8_COMMIT[:8], (bh, short))

        def v8_build():
            rc, out = build(c)
            if rc:
                return rc, None, None, None, out
            man, img, _ = combined(c)
            vr, vo = verify(c)
            return rc, relcheck.stamp_of(img)['commit'].rstrip('+'), man.get('commit'), vr, vo
        rc, st, mc, vr, vo = v8_build()
        good("V8' with the blob written, the build stamps exactly 7 characters (%s) in the banner and the manifest, and tools/verify-build.py accepts it (exit 0)" % V8_COMMIT[:7],
             rc == 0 and st == mc == V8_COMMIT[:7] and vr == 0, (rc, st, mc, vr, vo.strip()[-200:]))
        bp = c / 'tools' / 'build.py'
        bt = bp.read_text(encoding='utf-8')
        n = bt.count('_head = relcheck.head7(root) or "nogit"')
        bp.write_text(bt.replace('_head = relcheck.head7(root) or "nogit"', '_head = _git("rev-parse", "--short=7", "HEAD") or "nogit"'), encoding='utf-8', newline='')
        rc, st, mc, vr, vo = v8_build() if n == 1 else (None, None, None, None, 'the stamp line was not found once in tools/build.py (%d times)' % n)
        red("V8' RED: with the fixed-width code removed (the clone's build.py back to D246's --short=7), V8' fails: since D249 the build's own final verify refuses the stamp %s" % V8_COMMIT[:8],
            n == 1 and rc != 0 and ("its commit '%s" % V8_COMMIT[:8]) in str(vo) and 'not exactly 7 hex' in str(vo), (n, rc, st, mc, vr, str(vo).strip()[-300:]))
        # D249 (the owner's AR-67, 2026-10-30): tools/verify-build.py refuses a stamp whose commit is not exactly 7 hex characters.  To build the consistent 8-character
        # manifest it must refuse, the clone's verify-build (which the build's final verify loads) has the width check removed; it then judges the set with it restored.
        vp = c / 'tools' / 'verify-build.py'
        vt = vp.read_text(encoding='utf-8')
        WCHK = "if sc != 'nogit' and not re.fullmatch(r'[0-9a-f]{%d}' % relcheck.STAMP_WIDTH, sc):"
        nv = vt.count(WCHK)
        vp.write_text(vt.replace(WCHK, 'if False:'), encoding='utf-8', newline='')
        rc, st, mc, vr, vo = v8_build() if n == nv == 1 else (None, None, None, None, 'the width check was not found once in tools/verify-build.py (%d times)' % nv)
        good("V8'' D249 fixture: with both the fixed width and verify-build's width check removed, the build writes a consistent 8-character set (stamp and manifest %s) and the weakened verify-build accepts it (exit 0)" % V8_COMMIT[:8],
             n == nv == 1 and rc == 0 and st == mc == V8_COMMIT[:8] and vr == 0, (n, nv, rc, st, mc, vr, str(vo).strip()[-200:]))
        vp.write_text(vt, encoding='utf-8', newline='')
        vr, vo = verify(c) if rc == 0 else (None, 'no 8-character set was built')
        red("V8'' D249 RED: tools/verify-build.py, its width check restored, refuses that 8-character set (exit 1, naming the stamp %s)" % V8_COMMIT[:8],
            vr == 1 and ("its commit '%s" % V8_COMMIT[:8]) in vo and 'not exactly 7 hex' in vo and 'VERIFIED' not in vo, (vr, vo.strip()[-300:]))
    base6, _ = m.make_base(ROOT, snap, WORK, 'v6')
    rows6 = {r['id']: r for r in m.load_reference(m.M17_REF)['variants']}
    for rv, want in ((None, 'COULD-NOT-BUILD'), ('auto', 'IDENTICAL')):
        vs = [v for v in m.derive_variants(base6, fast=True, boards=[B], config='m17', refver=rv) if v['mode'] == 'development']
        res = m.build_all(base6, vs, WORK, 1)
        verdict, det = m.compare_variant(rows6[vs[0]['id']], res[vs[0]['id']], m.M17_REF)
        (red if rv is None else good)("V6 %s M17 configuration built %s the reference's VERSION width: %s" % (vs[0]['id'], 'without' if rv is None else 'with', want),
                                      verdict == want and (rv is not None or 'width' in det), (verdict, det[:160]))
except m.Refused as e:
    print('COULD-NOT-RUN', e)
    sys.exit(2)
finally:
    shutil.rmtree(WORK, onerror=rm)

print(dict(tally))
if tally['FAIL'] or tally['RED-MISSED']:
    sys.exit(1)
sys.exit(2 if tally['COULD-NOT-RUN'] else 0)
