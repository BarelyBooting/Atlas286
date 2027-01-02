# SPDX-License-Identifier: MIT
"""M12 / D46: first-class release build (tools/build.py --release), manifest, tools/verify-build.py.   Evidence label: U (tool-level; no CPU model needed, no emulator).
Usage: python tests/test_m12_release.py

Every build here runs in a throw-away CLONE of this worktree AS IT IS ON DISK (a release refuses a dirty tree, so it cannot be tested in a working tree that is
being edited).  D120 (2), 2026-10-21: the clone is checked out at tools/treesnap.py's snapshot of the working tree (HEAD itself when clean), so uncommitted edits
are built and tested; before, it built HEAD and only printed a NOTE.  Nothing in the real build/ is touched.

D426 (2026-12-26): a release goes to build/<board>/release/ under names without RELEASE, version or commit, and its banner is "Atlas 286 BIOS v0.91" alone.

Groups (D52 adds N: the file names and the name/stamp/manifest identities; each guard has a RED partner: MKBUILD_BUG=<name> in tools/build.py switches that one guard/step off, and the broken artifact must then exist AND be refused by
the NEXT layer -- the independent verifier -- or the guard's refusal disappears):
  P  positive: development and release builds both verify; release names/stamp/CMOS/help/manifest are what D46 says; dev names and stamp are unchanged
  D  dirty tree (src, tests/untracked)  RED MKBUILD_BUG=dirty (+consistency: the post-build guard would also catch the + in the stamp)
  F  forbidden defines / test env       RED MKBUILD_BUG=defs (+consistency)
  C  consistency: release stamp + development defaults (devdefs), assembler-only (nasmdev), help-only (helpdev), no marker (stampmark)
     RED consistency (guard off: image produced, verifier refuses), manifestmark (manifest step), manifestmode (manifest lies)
  V  verifier on tampered copies of a good release: marker, def_rel byte, help text, file names, manifest mode, sha256, dev-as-release, empty dir; the untouched copy passes (control)"""
import sys, os, json, re, shutil, subprocess, tempfile, pathlib, hashlib
from cmos_defaults import tables as cmos_tables      # M17 FPS-1: the def_rel needle of V is derived from cmos.asm

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = sys.executable
# 0.96: the ROM monitor is a build option, and only its help states a default that differs between a development and a release build.  A release takes no define, so the
# rows about that text build one under the test knob MKBUILD_BUG=defs
MONENV = {'ATLAS_NASM_DEFS': '-DATLAS_MONITOR'}
res = {}
def ck(name, ok, detail=''):
    res[name] = (bool(ok), detail)

def run(cmd, cwd, env_extra=None, drop=()):
    env = {k: v for k, v in os.environ.items() if k not in ('ATLAS_NASM_DEFS', 'MKBUILD_BUG', 'MKBUILD_TESTMODE', 'ATLAS_HELP_FILE', 'MKHELP_BUG') and k not in drop}
    env.update(env_extra or {})
    env['PYTHONIOENCODING'] = 'utf-8'
    r = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, encoding='utf-8', errors='replace')
    return r.returncode, r.stdout + r.stderr

def build(clone, board, release=False, **env):
    if env.get('MKBUILD_BUG') and release: env = dict(env, MKBUILD_TESTMODE='1')      # F3 (M12-RELFIX): a release build accepts the MKBUILD_BUG test knob only under the explicit, recorded test mode
    return run([PY, 'tools/build.py', 'boards/' + board] + (['--release'] if release else []), clone, env)

def verify(clone, target):
    """M12-RELFIX: the RED artefacts here are built under MKBUILD_TESTMODE (files TESTONLY-..., manifest records test_knobs) and the verifier refuses every such artefact outright.
    These checks exist to show the verifier's OTHER layers refuse the broken artefact, so when the ONLY problem lines are the test-only record, the result is reported as exit 0
    (as if the other layers had passed): a vacuous refusal can never satisfy a RED2 check.  tests/test_m12_relfix.py drives the test-only refusal itself, unfiltered."""
    rc, out = run([PY, 'tools/verify-build.py', str(target)], clone)
    if rc == 1:
        probs = [l for l in out.splitlines() if l.startswith('  - ')]
        if probs and all('test-only artefact' in l for l in probs): return 0, out
    return rc, out

def files(clone, board, pat):
    """names matching pat in build/<board>; a pattern naming RELEASE means the release folder build/<board>/release (test-mode TESTONLY- files go there too)"""
    b = clone / 'build' / board
    if 'RELEASE' in pat: b, pat = b / 'release', re.sub(r'\*?RELEASE-?', '', pat)
    return sorted(p.name for p in b.glob(pat) if p.is_file())

def clean_release(clone, board):
    shutil.rmtree(clone / 'build' / board / 'release', ignore_errors=True)

def man(clone, board, mode):
    ms = sorted((clone / 'build' / board / ('release' if mode == 'release' else '')).glob('*.manifest.json'))
    return ms[0] if ms else None


def clone_tree(clone):
    """D120 (2): a throw-away clone of this worktree checked out at the snapshot of its working tree (tools/treesnap.py; HEAD when clean).  -> (sha, dirty)"""
    sys.path.insert(0, str(ROOT / 'tools'))
    import treesnap
    sha, dirty = treesnap.snapshot(ROOT)
    print('INFO building %s %s' % (sha[:7], '(a snapshot of the working tree: uncommitted changes included)' if dirty else '(HEAD, clean tree)'))
    g = ['git', '-c', 'gc.auto=0']
    subprocess.run(g + ['clone', '-q', '--no-hardlinks', str(ROOT), str(clone)], check=True, capture_output=True)
    if subprocess.run(g + ['cat-file', '-e', sha + '^{commit}'], cwd=clone, capture_output=True).returncode:
        subprocess.run(g + ['fetch', '-q', str(ROOT), sha], cwd=clone, check=True, capture_output=True)
    subprocess.run(g + ['checkout', '-q', '--detach', sha], cwd=clone, check=True, capture_output=True)
    subprocess.run(['git', 'config', 'core.autocrlf', 'true'], cwd=clone)
    return sha, dirty


def main():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix='m12rel-'))
    clone = tmp / 'repo'
    clone_tree(clone)
    try:
        run_all(clone)
        date_group(clone)
    except Exception:
        import traceback; traceback.print_exc(); res['EXC test crashed'] = (False, '')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    bad = [k for k, (ok, _) in res.items() if not ok]
    for k, (ok, d) in res.items():
        print('%s %s%s' % ('PASS' if ok else 'FAIL', k, '' if ok or not d else '  [' + str(d)[:300].replace('\n', ' | ') + ']'))
    print('%d checks, %d FAIL' % (len(res), len(bad)))
    return 1 if bad else 0


def run_all(clone):
    B = 'pb686'
    ver = re.search(r'VERSION = "([^"]+)"', (clone / 'tools/build.py').read_text()).group(1)
    sys.path.insert(0, str(ROOT / 'tools')); import relcheck; sh = relcheck.head7(clone)      # D248: the one stamp-width helper
    # ---------------------------------------------------------------- P positive
    rc, out = build(clone, B)
    dm = man(clone, B, 'development')
    d = json.loads(dm.read_text()) if dm else {}
    ck('P1 development build exits 0 and writes a manifest', rc == 0 and dm is not None, out[-200:])
    ck('P2 development build verifies', verify(clone, dm)[0] == 0 if dm else False, verify(clone, dm)[1] if dm else '')
    ck('P3 development file names are the unchanged CANDIDATE-NOT-BURNED names',
       files(clone, B, '*.BIN') == ['ATLAS286-PB686-CANDIDATE-NOT-BURNED-COMBINED.BIN', 'ATLAS286-PB686-CANDIDATE-NOT-BURNED-U40-HIGH-ODD.BIN', 'ATLAS286-PB686-CANDIDATE-NOT-BURNED-U41-LOW-EVEN.BIN'], files(clone, B, '*.BIN'))
    ck('P4 development stamp is "v<version> test <commit>"; monitor default On (the CMOS byte), help n/a (no monitor in the image)',
       d.get('stamp') == 'v%s-test (%s)' % (ver, sh) and d.get('mode') == 'development' and d.get('monitor_default') == 'On' and d.get('help_default') == 'n/a', d.get('stamp'))
    ck('P5 manifest numbers are re-computed here from the files (sizes, plain 16-bit sum, sha256) and the clean flag, defs, board are right',
       d and all(f['size'] == (clone / 'build' / B / f['name']).stat().st_size and f['sum16'] == '%04X' % (sum((clone / 'build' / B / f['name']).read_bytes()) & 0xFFFF)
                 and f['sha256'] == hashlib.sha256((clone / 'build' / B / f['name']).read_bytes()).hexdigest() for f in d['files']) and d['clean'] is True and d['defs'] == [] and d['board'] == B and len(d['files']) == 3,
       d.get('files'))
    dev_bytes = (clone / 'build' / B / 'ATLAS286-PB686-CANDIDATE-NOT-BURNED-COMBINED.BIN').read_bytes()
    rc, out = build(clone, B, release=True)
    rm = man(clone, B, 'release')
    r = json.loads(rm.read_text()) if rm else {}
    ck('P6 release build (clean tree) exits 0 and writes a release manifest', rc == 0 and rm is not None, out[-300:])
    ck('P7 release build verifies', verify(clone, rm)[0] == 0 if rm else False, verify(clone, rm)[1] if rm else '')
    ck('P8 release file names (D426): exactly ATLAS286-PB686-{COMBINED,U41-LOW-EVEN,U40-HIGH-ODD}.BIN + manifest, no version, commit, RELEASE or CANDIDATE/NOT-BURNED',
       rm is not None and sorted(f['name'] for f in r['files']) == sorted(('ATLAS286-PB686-COMBINED.BIN', 'ATLAS286-PB686-U41-LOW-EVEN.BIN', 'ATLAS286-PB686-U40-HIGH-ODD.BIN')) and rm.name == 'ATLAS286-PB686-COMBINED.manifest.json',
       [f['name'] for f in r.get('files', [])])
    ck('P9 release stamp is the version alone, the image says so, the manifest has the full commit, mode release, monitor Off, help n/a, clean',
       r.get('stamp') == 'v' + ver and b'Atlas 286 BIOS v%s\r\n' % ver.encode() in (rm.parent / 'ATLAS286-PB686-COMBINED.BIN').read_bytes() and r.get('commit') == sh and str(r.get('commit_full')).startswith(sh) and len(str(r.get('commit_full'))) == 40 and r.get('mode') == 'release' and r.get('monitor_default') == 'Off' and r.get('help_default') == 'n/a' and r.get('clean') is True and r.get('defs') == [], r.get('stamp'))
    ck('P10 the development images are untouched by a release build (same bytes) and still verify',
       (clone / 'build' / B / 'ATLAS286-PB686-CANDIDATE-NOT-BURNED-COMBINED.BIN').read_bytes() == dev_bytes and verify(clone, dm)[0] == 0)
    ck('P11 the directory form verifies both manifests', verify(clone, clone / 'build' / B)[0] == 0, verify(clone, clone / 'build' / B)[1])
    ck('P12 a release banner is at most 79 characters (the POST screen is 80 wide)', rm is not None and len('Atlas 286 BIOS ' + r['stamp']) <= 79, len('Atlas 286 BIOS ' + r.get('stamp', '')))
    rc, out = build(clone, '86box-neat', release=True)
    m2 = man(clone, '86box-neat', 'release')
    ck('P13 the other board (86box-neat) builds and verifies as release, file ATLAS286-NEAT-UNTESTED.BIN', rc == 0 and m2 is not None and verify(clone, m2)[0] == 0 and files(clone, '86box-neat', 'RELEASE-*.BIN') == ['ATLAS286-NEAT-UNTESTED.BIN'], out[-300:])
    clean_release(clone, '86box-neat')
    good = tmp_copy(clone, B)       # a pristine release set for the V group
    clean_release(clone, B)

    # ---------------------------------------------------------------- D dirty tree
    mf = clone / 'src/core/cmos.asm'
    orig = mf.read_bytes()
    mf.write_bytes(orig + b'\n; dirty\n')
    rc, out = build(clone, B, release=True)
    ck('D1 dirty src: release exits non-zero, says why, writes no release file or manifest',
       rc != 0 and 'uncommitted' in out and not files(clone, B, '*RELEASE*'), out[-200:])
    rc, out = build(clone, B, release=True, MKBUILD_BUG='dirty,manifestmark,consistency')
    rm = man(clone, B, 'release')
    ck('D1-RED MKBUILD_BUG=dirty: the dirty release IS produced (so D1 is that guard), stamp shows the +, manifest says clean=false', rc == 0 and rm is not None and '+' in json.loads(rm.read_text())['commit'] + json.loads(rm.read_text())['stamp'] and json.loads(rm.read_text())['clean'] is False, out[-300:])
    rcv, outv = verify(clone, rm) if rm else (0, 'no manifest')
    ck('D1-RED2 ... and the verifier refuses that artifact (stamp dirty / clean=false)', rcv != 0, outv)
    clean_release(clone, B)
    rc, out = build(clone, B)            # development build of a dirty tree is allowed (today's behaviour): the stamp has + and the manifest says clean=false
    dd = json.loads(man(clone, B, 'development').read_text())
    ck('D2 a development build of a dirty tree is still allowed; stamp has "+", manifest clean=false', rc == 0 and dd['clean'] is False and '+' in dd['stamp'], dd.get('stamp'))
    mf.write_bytes(orig)
    ck('D3 working copy restored (clean again)', subprocess.run(['git', 'status', '--porcelain', '--', 'src', 'boards', 'tools', 'tests'], cwd=clone, capture_output=True, text=True).stdout.strip() == '')
    (clone / 'tests' / 'untracked_probe.py').write_text('# probe\n')
    rc, out = build(clone, B, release=True)
    ck('D4 an untracked file under tests/ also refuses a release', rc != 0 and 'uncommitted' in out and not files(clone, B, '*RELEASE*'), out[-200:])
    rc, out = build(clone, B, release=True, MKBUILD_BUG='dirty,manifestmark,consistency')
    ck('D4-RED MKBUILD_BUG=dirty: that release is built', rc == 0 and files(clone, B, '*RELEASE*.BIN') != [], out[-200:])
    (clone / 'tests' / 'untracked_probe.py').unlink()
    clean_release(clone, B)

    # ---------------------------------------------------------------- F forbidden defines / test env
    for nm, env, expect in (('ATLAS_NASM_DEFS=-DBUG_REL_NODEF', {'ATLAS_NASM_DEFS': '-DBUG_REL_NODEF'}, 'BUG_REL_NODEF'),
                            ('ATLAS_NASM_DEFS=-DNO_G_SPIN', {'ATLAS_NASM_DEFS': '-DNO_G_SPIN'}, 'NO_G_SPIN'),
                            ('ATLAS_NASM_DEFS=-DSYMMAP -DATLAS_EXT_PROBE (test-only)', {'ATLAS_NASM_DEFS': '-DSYMMAP -DATLAS_EXT_PROBE'}, 'SYMMAP'),
                            ('ATLAS_NASM_DEFS=-DRELEASE_BUILD (the legacy switch is not --release)', {'ATLAS_NASM_DEFS': '-DRELEASE_BUILD'}, 'RELEASE_BUILD'),
                            ('ATLAS_HELP_FILE set (test-only)', {'ATLAS_HELP_FILE': str(clone / 'src/setup/help.txt')}, 'ATLAS_HELP_FILE'),
                            ('MKHELP_BUG set (test-only)', {'MKHELP_BUG': 'maxlen'}, 'MKHELP_BUG')):
        rc, out = build(clone, B, release=True, **env)
        ck('F %s: release refused, nothing written' % nm, rc != 0 and expect in out and not files(clone, B, '*RELEASE*'), out[-250:])
    rc, out = build(clone, B, release=True, MKBUILD_BUG='defs,manifestmark,consistency', ATLAS_NASM_DEFS='-DNO_G_SPIN')
    rm = man(clone, B, 'release')
    ck('F-RED MKBUILD_BUG=defs: a release with -DNO_G_SPIN IS produced (so F is that guard), stamp names NO_G_SPIN', rc == 0 and rm is not None and 'NO_G_SPIN' in json.loads(rm.read_text())['stamp'], out[-300:])
    rcv, outv = verify(clone, rm) if rm else (0, 'no manifest')
    ck('F-RED2 ... and the verifier refuses it (switch in a release stamp)', rcv != 0 and 'switches' in outv, outv)
    clean_release(clone, B)

    # ---------------------------------------------------------------- C consistency / manifest
    cases = [('devdefs', 'release stamp but development defaults (the footgun itself)'), ('nasmdev', 'assembler without RELEASE_BUILD, help says Off'),
             ('helpdev', 'help generator without RELEASE, CMOS Off, help says On'), ('stampmark', 'release build with a test stamp')]
    rc, out = build(clone, B, release=True, MKBUILD_BUG='defs', **MONENV)
    ck('C-H0 control for helpdev: a release with the monitor (test knob) passes the consistency guard', rc == 0 and man(clone, B, 'release') is not None, out[-300:])
    goodm = tmp_copy(clone, B)       # for the V group: a release set whose help states the monitor default
    clean_release(clone, B)
    for bug, what in cases:
        pre, env = ('defs,', MONENV) if bug == 'helpdev' else ('', {})
        rc, out = build(clone, B, release=True, MKBUILD_BUG=pre + bug, **env)
        ck('C %s (%s): release build refused by the consistency guard, no release file left' % (bug, what), rc != 0 and 'REFUSED' in out and not files(clone, B, '*RELEASE*'), out[-300:])
        rc, out = build(clone, B, release=True, MKBUILD_BUG=pre + bug + ',consistency,manifestmark', **env)
        rm = man(clone, B, 'release')
        ck('C-RED %s,consistency,manifestmark: the broken release IS produced (so C is that guard)' % bug, rc == 0 and rm is not None, out[-300:])
        rcv, outv = verify(clone, rm) if rm else (0, 'no manifest')
        ck('C-RED2 %s: the verifier refuses that artifact (second layer)' % bug, rcv != 0, outv)
        clean_release(clone, B)
    rc, out = build(clone, B, release=True, MKBUILD_BUG='stampmark,consistency')
    ck('C-M the release MANIFEST step alone refuses a test stamp (consistency guard off)', rc != 0 and "is a test build's" in out and not files(clone, B, '*RELEASE*'), out[-300:])
    rc, out = build(clone, B, release=True, MKBUILD_BUG='stampmark,consistency,manifestmark')
    ck('C-M-RED manifestmark too: the manifest is written (so C-M is that check)', rc == 0 and man(clone, B, 'release') is not None, out[-200:])
    clean_release(clone, B)
    rc, out = build(clone, B, release=True, MKBUILD_BUG='manifestmode')
    rm = man(clone, B, 'release')
    rcv, outv = verify(clone, rm) if rm else (0, 'no manifest')
    ck('C-L a manifest that lies about the mode (says development for a RELEASE image): verifier refuses', rc == 0 and rm is not None and rcv != 0, outv)
    clean_release(clone, B)

    # ---------------------------------------------------------------- N names (D426)
    for nm, env in (('development build', {}), ('fixture build (-DSYMMAP)', {'ATLAS_NASM_DEFS': '-DSYMMAP'}),
                    ('fixture build with a hand-supplied -DRELEASE_BUILD', {'ATLAS_NASM_DEFS': '-DRELEASE_BUILD'}),
                    ('fixture build with ATLAS_HELP_FILE', {'ATLAS_HELP_FILE': str(clone / 'src/setup/help.txt')})):
        for bd in ('pb686', '86box-neat'):
            rc, out = build(clone, bd, **env)
            ck('N1 %s [%s]: builds, and writes nothing to build/%s/release' % (nm, bd, bd), rc == 0 and not files(clone, bd, '*RELEASE*'), files(clone, bd, '*RELEASE*'))
    for bug, what, expect in (('oldname', 'release files still named CANDIDATE-NOT-BURNED', 'CANDIDATE/NOT-BURNED'),
                              ('namecommit', 'file names in the RELEASE-<version>-<commit>- form from before 0.91', 'begins RELEASE-'),
                              ('manifestcommit', 'manifest commit differs from the build', 'manifest commit')):
        rc, out = build(clone, B, release=True, MKBUILD_BUG=bug)
        ck('N3 %s (%s): release build refused, nothing left' % (bug, what), rc != 0 and 'REFUSED' in out and expect in out and not files(clone, B, '*RELEASE*'), out[-300:])
        rc, out = build(clone, B, release=True, MKBUILD_BUG=bug + ',consistency')
        ms = [man(clone, B, 'release')] if man(clone, B, 'release') else []
        ck('N3-RED %s,consistency: the mismatched release IS written (so N3 is that guard)' % bug, rc == 0 and ms, out[-300:])
        rcv, outv = verify(clone, ms[0]) if ms else (0, 'no manifest')
        ck('N3-RED2 %s: the verifier refuses it' % bug, rcv != 0 and expect in outv, outv)
        clean_release(clone, B)

    # ---------------------------------------------------------------- V verifier on tampered copies
    mp = good / [p for p in os.listdir(good) if p.endswith('.manifest.json')][0]
    ck('V0 control: the untouched release copy verifies', verify(clone, mp)[0] == 0, verify(clone, mp)[1])
    comb = [f['name'] for f in json.loads(mp.read_text())['files'] if f['role'] == 'combined'][0]
    def tamper(label, fn, expect, mode_edit=None, rename=None, base=None):
        base = base or good
        mpath = base / [p for p in os.listdir(base) if p.endswith('.manifest.json')][0]
        t = tmp_copy(base, None, base)
        m = json.loads((t / mpath.name).read_text())
        comb = [f['name'] for f in m['files'] if f['role'] == 'combined'][0]
        b = bytearray((t / comb).read_bytes())
        fn(b, m)
        # keep every number consistent so ONLY the derived checks can catch it: rebalance one pad byte, rewrite halves, sizes, sums, hashes
        b[0] = 0
        b[0] = (-sum(b)) & 0xFF
        (t / comb).write_bytes(bytes(b))
        ev = [f for f in m['files'] if f['role'] == 'even'][0]['name']; od = [f for f in m['files'] if f['role'] == 'odd'][0]['name']
        (t / ev).write_bytes(bytes(b[0::2])); (t / od).write_bytes(bytes(b[1::2]))
        for f in m['files']:
            x = (t / f['name']).read_bytes(); f['size'] = len(x); f['sum16'] = '%04X' % (sum(x) & 0xFFFF); f['sha256'] = hashlib.sha256(x).hexdigest()
        (t / mpath.name).write_text(json.dumps(m))
        rc, out = verify(clone, t / mpath.name)
        ck('V %s: verifier refuses (numbers kept consistent so only the derived check can catch it)' % label, rc != 0 and expect in out, out[-300:])
    def no_marker(b, m): i = bytes(b).index(b'Atlas 286 BIOS v'); b[i:i + 5] = b'Atlaz'
    def lose_rel(b, m):
        # 2026-10-24 (M17 FPS-1, D154 I2): def_rel became 3Dh = 41h (monitor Off + step test On), so the typed needle ... 3D 01 FF no longer exists.  The needle is now
        # def_drv + def_rel exactly as cmos.asm assembles them for a release (the clone builds with RELEASE_BUILD and no other define), and the tamper clears only the
        # ROM monitor bit (Setup's u_smon mask on 3Dh), which is what zeroing the old 01h did: the release stamp with the development monitor default.
        t = cmos_tables(['-DRELEASE_BUILD'], text=(clone / 'src/core/cmos.asm').read_text(encoding='utf-8'))
        flat = lambda pairs: [x for p in pairs for x in p] + [0xFF]
        (reg, val), = t['def_rel']
        mon = int(re.search(r'^\s*FLD u_smon,\s*\w+,\s*0x3D,\s*(0x[0-9A-Fa-f]+)', (clone / 'src/setup/setup.asm').read_text(encoding='utf-8'), re.M).group(1), 16)
        assert reg == 0x3D and val & mon, 'def_rel %r does not set the monitor bit %02Xh of 3Dh' % (t['def_rel'], mon)
        needle = bytes(flat(t['def_drv']) + flat(t['def_rel']))
        i = bytes(b).index(needle); b[i + len(needle) - 2] = val & ~mon & 0xFF
    def help_on(b, m):
        import mkhelp; ph = mkhelp.phrases((clone / 'src/setup/help.txt').read_text(encoding='utf-8'))      # the image holds the text packed
        old, new = (mkhelp.pack(s, ph).encode('latin1') for s in ('Needs COM1. Default: Off.', 'Needs COM1. Default: On. '))
        i = bytes(b).index(old); b[i:i + len(old)] = new
    def set_dev_mode(b, m): m['mode'] = 'development'
    tamper('banner damaged', no_marker, 'banner')
    tamper('def_rel entry zeroed (release stamp, development CMOS default)', lose_rel, 'ROM monitor')
    mpm = goodm / [p for p in os.listdir(goodm) if p.endswith('.manifest.json')][0]
    # a release manifest that lists a define is refused outright, so the control is: those refusal lines and nothing else
    probs = [l for l in verify(clone, mpm)[1].splitlines() if l.startswith('  - ')]
    ck('V0m control: the untouched copy of the release with the monitor is refused only for being a test build with a define', bool(probs) and all('test-only artefact' in l or 'release manifest lists defines' in l for l in probs), probs)
    tamper('help text changed to On', help_on, 'help text', base=goodm)
    t = tmp_copy(good, None, good)
    m = json.loads((t / mp.name).read_text()); m['mode'] = 'development'; (t / mp.name).write_text(json.dumps(m))
    rc, out = verify(clone, t / mp.name)
    ck('V manifest mode edited to development on a release image: verifier refuses', rc != 0, out[-200:])
    def renamed(label, newname, expect, edit_commit=None):
        t = tmp_copy(good, None, good)
        m = json.loads((t / mp.name).read_text())
        for f in list(t.iterdir()):
            if f.suffix == '.BIN': f.rename(f.with_name(newname(f.name)))
        for f in m['files']: f['name'] = newname(f['name'])
        if edit_commit: m['commit'] = edit_commit
        (t / newname(mp.name)).write_text(json.dumps(m))
        if newname(mp.name) != mp.name: (t / mp.name).unlink()
        rc, out = verify(clone, t / newname(mp.name))
        ck('V D52 %s: verifier refuses' % label, rc != 0 and expect in out, out[-300:])
    renamed('stamp+manifest say release but the files are named CANDIDATE-NOT-BURNED', lambda n: n.replace('PB686-', 'PB686-CANDIDATE-NOT-BURNED-'), 'CANDIDATE/NOT-BURNED')
    renamed('files named in the form from before 0.91', lambda n: 'RELEASE-%s-%s-' % (ver, sh) + n, 'begins RELEASE-')
    renamed('the version in the file names', lambda n: n.replace('PB686-', 'PB686-' + ver + '-'), 'carries the version')
    renamed('manifest commit differs from the full commit', lambda n: n, 'full commit', edit_commit='0000000')
    t = tmp_copy(good, None, good)
    b = bytearray((t / comb).read_bytes()); b[0x1234] ^= 0xFF; (t / comb).write_bytes(bytes(b))
    rc, out = verify(clone, t / mp.name)
    ck('V one image byte changed, manifest untouched: verifier refuses (sha256)', rc != 0 and 'sha256' in out, out[-200:])
    t = tmp_copy(clone / 'build' / B, None, clone / 'build' / B)      # the DEVELOPMENT set, manifest edited to claim release
    dmn = [p for p in os.listdir(t) if p.endswith('.manifest.json')][0]
    m = json.loads((t / dmn).read_text()); m['mode'] = 'release'; (t / dmn).write_text(json.dumps(m))
    rc, out = verify(clone, t / dmn)
    ck('V a development image packaged as release (manifest edited to mode=release): verifier refuses', rc != 0 and 'CANDIDATE/NOT-BURNED' in out, out[-300:])
    empty = tmp_copy(good, None, good) / 'none'; empty.mkdir()
    rc, out = verify(clone, empty)
    ck('V a directory with no manifest is a refusal, not a pass', rc != 0 and 'no *.manifest.json' in out, out)

def date_group(clone):
    B = 'pb686'
    def bios(path): return path.read_bytes()[0xFFF5:0xFFFD].decode()
    def mdate(path):
        y, mo, d_ = json.loads(path.with_suffix('.manifest.json').read_text())['date'].split('-'); return '%s/%s/%s' % (mo, d_, y[2:])
    for bd, f in ((B, 'ATLAS286-PB686-CANDIDATE-NOT-BURNED-COMBINED.BIN'), ('86box-neat', 'AMIC206.BIN')):
        rc, out = build(clone, bd)
        p = clone / 'build' / bd / f
        ck('G1 development build [%s]: the BIOS date at F000:FFF5 equals the manifest date as MM/DD/YY, is not the old literal, and the image byte sum is 0' % bd,
           rc == 0 and bios(p) == mdate(p) and sum(p.read_bytes()) % 256 == 0 and verify(clone, clone / 'build' / bd)[0] == 0, (bios(p), out[-200:]))
    rc, out = build(clone, B, ATLAS_BUILD_DATE='2025-12-31')
    ck('G2 development build with ATLAS_BUILD_DATE=2025-12-31: stamp, F000:FFF5 and manifest say 12/31/25 / 2025-12-31', rc == 0 and bios(clone / 'build' / B / 'ATLAS286-PB686-CANDIDATE-NOT-BURNED-COMBINED.BIN') == '12/31/25'
       and json.loads(man(clone, B, 'development').read_text())['date'] == '2025-12-31', out[-200:])
    rc, out = build(clone, B, ATLAS_BUILD_DATE='2026-13-40')
    ck('G3 an impossible ATLAS_BUILD_DATE is refused', rc != 0 and 'not YYYY-MM-DD' in out, out[-200:])
    # an old commit date, so that "today" and "the commit date" differ
    env = dict(os.environ, GIT_COMMITTER_DATE='2024-03-05T12:00:00', GIT_AUTHOR_DATE='2024-03-05T12:00:00')
    subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', 'dated'], cwd=clone, env=env, check=True)
    def rel(**e):
        clean_release(clone, B)
        rc, out = build(clone, B, release=True, **e)
        return rc, out, man(clone, B, 'release')
    def snapshot():
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((clone / 'build' / B / 'release').glob('*')) if p.is_file()}
    rc, out, mp = rel()
    m = json.loads(mp.read_text()) if mp else {}
    comb = [p for p in (clone / 'build' / B / 'release').glob('*COMBINED.BIN')]
    ck('G4 release takes the COMMIT date (2024-03-05, not today): stamp, F000:FFF5 = 03/05/24, manifest date/bios_date/date_source, verifies',
       rc == 0 and m.get('date') == '2024-03-05' and m.get('bios_date') == '03/05/24' and m.get('date_source') == 'commit' and comb and bios(comb[0]) == '03/05/24' and verify(clone, mp)[0] == 0, (m.get('date'), out[-200:]))
    s1 = snapshot()
    rc, out, mp = rel()
    s2 = snapshot()
    ck('G5 two release builds of the same commit are byte-identical (every file and the manifest, sha256)', rc == 0 and s1 and s1 == s2 and len(s1) == 4, (s1, s2))
    rc, out, mp = rel(ATLAS_BUILD_DATE='2025-12-31')
    m = json.loads(mp.read_text()) if mp else {}
    ck('G6 release with ATLAS_BUILD_DATE=2025-12-31: that date is used and recorded (date_source ATLAS_BUILD_DATE), differs from G5, verifies',
       rc == 0 and m.get('date') == '2025-12-31' and m.get('bios_date') == '12/31/25' and m.get('date_source') == 'ATLAS_BUILD_DATE' and snapshot() != s1 and verify(clone, mp)[0] == 0, out[-200:])
    for bug, expect in (('walldate', 'not the commit date'), ('datelit', 'BIOS date')):
        rc, out, mp = rel(MKBUILD_BUG=bug)
        ck('G7 %s: the release build is refused and leaves no release file' % bug, rc != 0 and expect in out and not files(clone, B, '*RELEASE*'), out[-300:])
        rc, out, mp = rel(MKBUILD_BUG=bug + ',consistency')
        ck('G7-RED %s,consistency: that release IS written (so G7 is that guard)' % bug, rc == 0 and mp is not None, out[-200:])
        rcv, outv = verify(clone, mp) if mp else (0, 'no manifest')
        ck('G7-RED2 %s: the verifier refuses it' % bug, rcv != 0 and ('manifest date' if bug == 'datelit' else expect.split()[0]) in outv, outv)      # D426: the image's one date is FFF5; the verifier sets it against the manifest
    # verifier: FFF5 altered in an otherwise consistent set (numbers recomputed), and manifest date edited
    rc, out, mp = rel()
    t = tmp_copy(clone, B)
    mm = json.loads((t / mp.name).read_text())
    cn = [f['name'] for f in mm['files'] if f['role'] == 'combined'][0]
    b = bytearray((t / cn).read_bytes()); b[0xFFF5:0xFFFD] = b'10/04/26'; b[0] = 0; b[0] = (-sum(b)) & 0xFF
    (t / cn).write_bytes(bytes(b))
    for f in mm['files']:
        if f['role'] == 'even': (t / f['name']).write_bytes(bytes(b[0::2]))
        if f['role'] == 'odd': (t / f['name']).write_bytes(bytes(b[1::2]))
        x = (t / f['name']).read_bytes(); f['size'] = len(x); f['sum16'] = '%04X' % (sum(x) & 0xFFFF); f['sha256'] = hashlib.sha256(x).hexdigest()
    (t / mp.name).write_text(json.dumps(mm))
    rcv, outv = verify(clone, t / mp.name)
    ck('G8 verifier: F000:FFF5 reverted to the typed literal 10/04/26 in an otherwise consistent release (numbers recomputed): refused', rcv != 0 and 'F000:FFF5' in outv, outv)
    t = tmp_copy(clone, B)
    mm = json.loads((t / mp.name).read_text()); mm['date'] = '2024-03-06'; (t / mp.name).write_text(json.dumps(mm))
    rcv, outv = verify(clone, t / mp.name)
    ck('G9 verifier: manifest date differs from the stamp date: refused', rcv != 0 and 'manifest date' in outv, outv)

def tmp_copy(src, board, base=None):
    """copy the release set of build/<board> (or the directory src when board is None) into a fresh directory; the dev set when asked for the whole directory"""
    s = (src / 'build' / board / 'release') if board else pathlib.Path(src)
    dst = pathlib.Path(tempfile.mkdtemp(prefix='m12set-', dir=str(pathlib.Path(tempfile.gettempdir()))))
    for p in s.iterdir():
        if p.is_file() and (p.suffix in ('.BIN', '.json')):
            shutil.copy2(p, dst / p.name)
    return dst

if __name__ == '__main__':
    sys.exit(main())
