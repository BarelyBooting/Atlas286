# SPDX-License-Identifier: MIT
"""New-board identity: python tests/test_newboard_identity.py [--release]

A board added after the M15/M17 reference sets (tools/new_boards.json) is judged against its OWN pin: the commit of its first VERIFIED build, or the newest
commit listed under 'declared' (a later change to its bytes, declared with its reason and ruling). Existing boards stay judged by tools/m16_identity.py.
  (i)   tools/new_boards.json parses (tools/m16_identity.new_boards), lists at least one board, and each listed board exists in this tree and at its pin
  (ii)  each listed board, development build (--release: release too), of HEAD (a clean clone) is IDENTICAL to the build of its pin outside the stamp mask
        (tools/m16_identity.diff_offsets); uncommitted src/boards/tools changes are COULD-NOT-RUN (a dirty stamp is one byte wider and shifts later strings)
  (iii) RED: the same compare on a copy of HEAD with one byte of the board's ROM code changed (the first `mov al, 0xNN` at %if depth 0 of src/core/post.asm,
        found, never typed) is DIFFERENT
  (iv)  m16_identity.judge_variant / no_baseline_boards: a listed board with NO row in the reference set, that built, is NO BASELINE; RED: the same board
        when its build failed is COULD-NOT-BUILD; an unlisted board missing from the set, a listed board the set DOES contain with one variant missing,
        and a listed board with a real difference all stay DIFFERENT; a listed board that is not in the tree is DIFFERENT
  (v)   two INDEPENDENT clean builds: two separate fresh clones of HEAD (git clone --no-hardlinks, nothing shared), `tools/build.py boards/<b> --release`
        and `tools/verify-build.py` in each: every file of the two manifests (combined, even, odd) has the same name, size and sha256.
        RED: the same compare with one byte changed in a COPY of the second clone's files reports a difference
  (vi)  the ROM pair: the even and odd files of each clean build, interleaved, are the combined image, byte for byte, and each is half its size; the
        combined image split again gives the two files.  RED: the pair swapped, and one byte changed in a copy of the odd file, do not re-form it;
        m16_identity.artifact_problems names a missing odd file
The end-to-end verdicts and exit codes of tools/m16_identity.py (NO BASELINE, missing board, missing variant, build error, one byte) are driven by
tests/test_identity_nobaseline.py.
Evidence: NASM builds only. Exit 1 on a FAIL or RED-MISSED; exit 2 if it could not run."""
import sys, os, re, json, hashlib, pathlib, subprocess, tempfile, collections, shutil
ROOT = pathlib.Path(__file__).resolve().parent.parent
# This gate judges the boards listed in tools/new_boards.json (ibm5170) against
# their own pins; the boards of the reference sets are judged by tools/m16_identity.py through test_m16_identity / test_m17_identity.
BOARD_SKIPS = {
    'pb686': 'in the M15/M17 reference sets, so its identity is judged by tools/m16_identity.py (test_m16_identity, test_m17_identity), not by a new-board pin',
    '86box-neat': 'in the M15/M17 reference sets, so its identity is judged by tools/m16_identity.py (test_m16_identity, test_m17_identity), not by a new-board pin',
}
sys.path.insert(0, str(ROOT / 'tools'))
import m16_identity as m

REL = '--release' in sys.argv[1:]
tally = collections.Counter()


def good(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:900])


def red(name, ok, msg=''):
    tally['RED-CAUGHT' if ok else 'RED-MISSED'] += 1
    print('PASS RED' if ok else 'FAIL RED', name, '|', str(msg)[:900])


def cnr(why):
    print('COULD-NOT-RUN', why); sys.exit(2)


# (iv) first: no build needed
nbt = {'ibm5170': {'pin': '0000000', 'decision': 'own baseline'}}
BUILT = dict(status='built', img=b'\x00' * 16, mask=dict(ranges=[], balance=[], version=[], version_value=None))
FAILED = dict(status='could-not-build', why='build.py exit 1: fixture')
V = lambda b, l='development': dict(id='%s:%s' % (b, l), board=b, label=l, mode=l, defs=[])
none = m.no_baseline_boards(nbt, {'pb686', '86box-neat'})
both = m.no_baseline_boards(nbt, {'pb686', '86box-neat', 'ibm5170'})
good('(iv) a listed board with no row in the reference set has no baseline; one the set contains has', none == {'ibm5170'} and both == set(), (none, both))
got = m.judge_variant(V('ibm5170'), None, BUILT, '.', none, nbt)
good('(iv) a listed board absent from the reference set, built: NO BASELINE (not IDENTICAL, not DIFFERENT)', got[0] == m.NO_BASELINE == 'NO BASELINE', got)
got = m.judge_variant(V('ibm5170'), None, FAILED, '.', none, nbt)
red('(iv) the same board when its build failed is COULD-NOT-BUILD, never NO BASELINE', got[0] == 'COULD-NOT-BUILD', got)
got = m.judge_variant(V('pb686'), None, BUILT, '.', none, nbt)
red('(iv) an unlisted board missing from the reference set stays DIFFERENT', got[0] == 'DIFFERENT', got)
got = m.judge_variant(V('ibm5170', 'release'), None, BUILT, '.', both, nbt)
red('(iv) a listed board the reference set DOES contain, one variant missing from it: DIFFERENT (a missing variant is not a new board)', got[0] == 'DIFFERENT', got)
got = m.listed_but_absent(nbt, {'pb686', '86box-neat'}, None)
red('(iv) a listed board that is not in the tree is DIFFERENT', [g[1] for g in got] == ['DIFFERENT'], got)
got = m.listed_but_absent(nbt, {'pb686', '86box-neat', 'ibm5170'}, None) + m.listed_but_absent(nbt, {'pb686'}, ['pb686'])
good('(iv) control: a listed board that is in the tree, or that --board left out, adds no row', got == [], got)

# (i)
try:
    nb = m.new_boards(ROOT)
except m.Refused as e:
    cnr('tools/new_boards.json refused: %s' % e)
if not nb: cnr('no tools/new_boards.json (an empty population is a refusal)')
work = pathlib.Path(tempfile.mkdtemp(prefix='nbid', dir=os.environ.get('M16_WORK') or None))
try:
    head, hsha = m.make_base(ROOT, 'HEAD', work, 'head')
    dirty = m._git(ROOT, 'status', '--porcelain', '--', 'src', 'boards', 'tools').strip()
    if dirty:
        print('COULD-NOT-RUN uncommitted changes under src/boards/tools are not in this gate (it builds HEAD %s): %s' % (hsha[:8], ' / '.join(dirty.splitlines())[:300])); tally['COULD-NOT-RUN'] += 1
    modes = ['development'] + (['release'] if REL else [])
    idx = [0]

    def bv(tree, board, mode):
        idx[0] += 1
        return m.build_variant(tree, dict(id='%s:%s' % (board, mode), board=board, label=mode, mode=mode, defs=[], cfg=[], refver=None), work, idx[0])

    for board, e in sorted(nb.items()):
        pin = m.pin_of(e)
        decl = e.get('declared') or []
        for line in m.declared_lines(nb, {board}):          # a declared change is printed by every run, never silent
            print(line)
        # (i-d) each declaration: a commit of this repository, after the pin it replaces, an ancestor of HEAD, and one that changes the board's source
        prev = e['pin']
        for d in decl:
            def anc(a, b):
                return subprocess.run(['git', 'merge-base', '--is-ancestor', a, b], cwd=ROOT, capture_output=True).returncode == 0
            touched = m._git(ROOT, 'diff', '--name-only', prev, d['commit'], '--', 'src', 'boards/' + board).split() if anc(prev, d['commit']) else []
            last = m._git(ROOT, 'log', '-1', '--format=%h', '--abbrev=7', d['commit'], '--', 'src', 'boards/' + board).strip() if anc(prev, d['commit']) else '?'
            good('(i-d) %s: declared commit %s comes after %s, is in HEAD, changes src/ or boards/%s since then, and is itself the last commit up to there that does' % (board, d['commit'], prev, board),
                 anc(prev, d['commit']) and anc(d['commit'], 'HEAD') and bool(touched) and d['commit'].startswith(last),
                 '%d file(s) under src/ and boards/%s differ between %s and %s; last such commit %s' % (len(touched), board, prev, d['commit'], last))
            prev = d['commit']
        try:
            base, psha = m.make_base(ROOT, pin, work, 'pin-' + board)
        except m.Refused as x:
            good('(i) %s: its pin %s is a commit of this repository' % (board, pin), False, x); continue
        ok_i = (head / 'boards' / board / 'board.json').is_file() and (base / 'boards' / board / 'board.json').is_file()
        good('(i) %s: listed, pinned at %s (%s), present in HEAD and at the pin' % (board, pin, e['decision'][:60]), ok_i, '')
        if not ok_i: continue
        for md in modes:
            r = bv(base, board, md)
            c = bv(head, board, md)
            if r['status'] != 'built' or c['status'] != 'built':
                print('COULD-NOT-RUN (ii) %s %s: pin %s / HEAD %s' % (board, md, r.get('why', 'built'), c.get('why', 'built'))); tally['COULD-NOT-RUN'] += 1; continue
            d = m.diff_offsets(r['img'], r['mask'], c['img'], c['mask'])
            good('(ii) %s %s of HEAD is IDENTICAL to its pin %s%s' % (board, md, pin, ' (DECLARED CHANGE %d of %d; first pin %s)' % (len(decl), len(decl), e['pin']) if decl else ''),
                 not d, '%d bytes differ, first at %s' % (len(d), ['%05X' % x for x in d[:6]]) if d else 'identical outside the stamp mask')
        # (ii-u) RED, fixture "declaration-removed": the same compare with the newest declaration taken away, which is what an UNDECLARED change of
        # these bytes looks like.  It must be DIFFERENT; a declaration that changes nothing is refused here.
        if decl:
            before = decl[-2]['commit'] if len(decl) > 1 else e['pin']
            try:
                ob, _ = m.make_base(ROOT, before, work, 'undecl-' + board)
                r = bv(ob, board, 'development'); c = bv(head, board, 'development')
                d = m.diff_offsets(r['img'], r['mask'], c['img'], c['mask']) if r['status'] == 'built' and c['status'] == 'built' else None
            except m.Refused as x:
                d = None
            red('(ii-u) %s fixture declaration-removed: without its newest declaration (%s) HEAD is compared with %s and is DIFFERENT' % (board, decl[-1]['commit'], before),
                bool(d), '%s bytes differ' % (len(d) if d is not None else 'could not build'))
        # (iii) RED: one byte of ROM code changed in a copy of HEAD
        mut = work / ('mut-' + board)
        shutil.copytree(head, mut, ignore=m.COPY_IGNORE)
        post = mut / 'src' / 'core' / 'post.asm'
        txt = post.read_bytes().decode('utf-8')
        depth, at = 0, None
        for mm in re.finditer(r'(?m)^(\s*%(if\w*|endif)\b.*|\s+mov al, 0x([0-9A-Fa-f]{2})\b.*)$', txt):
            if mm.group(2):
                depth += -1 if mm.group(2) == 'endif' else 1
            elif depth == 0 and at is None:
                at = mm
        if at is None:
            red('(iii) %s: a one-byte change to ROM code is DIFFERENT' % board, False, 'no `mov al, 0xNN` at depth 0 in post.asm: could not plant'); continue
        v = int(at.group(3), 16); nv = '0x%02X' % (v ^ 0x01)
        line = at.group(0); newline = line.replace('0x' + at.group(3), nv, 1)
        post.write_bytes((txt[:at.start()] + newline + txt[at.end():]).encode('utf-8'))
        # committed in the copy: an uncommitted change would stamp the build 'commit+', one byte wider, and the shifted strings would be 'caught' without the plant
        m._git(mut, '-c', 'user.name=red', '-c', 'user.email=red@example.invalid', '-c', 'gc.auto=0', 'commit', '-q', '-am', 'RED: one byte of post.asm')
        r = bv(base, board, 'development'); c = bv(mut, board, 'development')
        d = m.diff_offsets(r['img'], r['mask'], c['img'], c['mask']) if r['status'] == 'built' and c['status'] == 'built' else None
        red('(iii) %s: one byte of ROM code changed (%s -> %s) makes the development build DIFFERENT from the pin %s (fixture one-byte: an undeclared change)' % (board, line.strip()[:40], nv, pin), bool(d), '%s bytes differ' % (len(d) if d is not None else 'could not build'))

        # (v) two independent clean builds, (vi) the ROM pair
        def clean_build(tag):
            """a fresh clone of HEAD sharing nothing with this tree or the other clone -> (build dir, release manifest, {role: bytes}) or a reason string"""
            c = work / ('clean%s-%s' % (tag, board))
            m._git(work, 'clone', '-q', '--no-hardlinks', '-n', str(ROOT), str(c))
            m._git(c, 'checkout', '-q', '--detach', hsha)
            if m._git(c, 'status', '--porcelain'):
                return 'the fresh clone is not clean'
            r = subprocess.run([sys.executable, str(c / 'tools' / 'build.py'), 'boards/' + board, '--release'], cwd=str(c), capture_output=True, text=True, env=m._env([]), timeout=m.BUILD_TIMEOUT)
            if r.returncode:
                return 'build.py exit %d: %s' % (r.returncode, (r.stdout + r.stderr).strip()[-200:])
            cfgb = json.loads((c / 'boards' / board / 'board.json').read_text())
            bdir = c / 'build' / cfgb['name'] / 'release'
            r = subprocess.run([sys.executable, str(c / 'tools' / 'verify-build.py'), str(bdir)], cwd=str(c), capture_output=True, text=True, env=m._env([]), timeout=m.BUILD_TIMEOUT)
            if r.returncode or 'RESULT: VERIFIED' not in r.stdout:
                return 'verify-build.py exit %d: %s' % (r.returncode, (r.stdout + r.stderr).strip()[-200:])
            mans = sorted(bdir.glob('*.manifest.json'))
            if len(mans) != 1:
                return '%d release manifests' % len(mans)
            man = json.loads(mans[0].read_text())
            bad = m.artifact_problems(bdir, man, cfgb)
            if bad:
                return 'artifact: ' + '; '.join(bad)
            return bdir, man, cfgb

        def rows_of(bdir, man):
            return [(f['role'], f['name'], f['size'], hashlib.sha256((bdir / f['name']).read_bytes()).hexdigest()) for f in man['files']]

        A, B = clean_build('A'), clean_build('B')
        if isinstance(A, str) or isinstance(B, str):
            print('COULD-NOT-RUN (v)(vi) %s: clean build A: %s / B: %s' % (board, A if isinstance(A, str) else 'built', B if isinstance(B, str) else 'built')); tally['COULD-NOT-RUN'] += 1
            continue
        ra, rb = rows_of(A[0], A[1]), rows_of(B[0], B[1])
        roles = sorted(r[0] for r in ra)
        want_roles = ['combined', 'even', 'odd'] if A[2].get('split_even_odd') else ['combined']
        good('(v) %s: two independent clean release builds of %s (separate fresh clones, each VERIFIED) give the same files: %s' % (board, hsha[:7], ' '.join(want_roles)),
             roles == want_roles and ra == rb, ' / '.join('%s %s sha256 %s' % (r[0], r[1], r[3]) for r in ra) if ra == rb else (ra, rb))
        cp = work / ('copyB-' + board)
        shutil.copytree(B[0], cp)
        victim = cp / [f['name'] for f in B[1]['files'] if f['role'] == want_roles[-1]][0]
        vb = bytearray(victim.read_bytes()); vb[len(vb) // 2] ^= 0x01; victim.write_bytes(bytes(vb))
        red('(v) %s: the same compare with one byte changed in a copy of build B (%s) reports a difference' % (board, victim.name), ra != rows_of(cp, B[1]), '')
        if not A[2].get('split_even_odd'):
            print('NOT-APPLICABLE (vi) %s: board.json has no split_even_odd, so there is no ROM pair. Not run, not counted as a PASS.' % board)
            continue
        for tag, (bdir, man, cfgb) in (('A', A), ('B', B)):
            f = {x['role']: (bdir / x['name']).read_bytes() for x in man['files']}
            comb, ev, od = f['combined'], f['even'], f['odd']
            good('(vi) %s clean build %s: even + odd interleaved are the combined image exactly (%d + %d -> %d bytes, image_bytes %d); the combined image split again gives both files'
                 % (board, tag, len(ev), len(od), len(comb), cfgb['image_bytes']),
                 len(comb) == cfgb['image_bytes'] and len(ev) == len(od) == len(comb) // 2 and m.interleave(ev, od) == comb and comb[0::2] == ev and comb[1::2] == od,
                 'combined sha256 %s' % hashlib.sha256(comb).hexdigest())
        red('(vi) %s: the pair swapped (odd first) does not re-form the image' % board, m.interleave(od, ev) != comb, '')
        ob = bytearray(od); ob[0x1234 % len(ob)] ^= 0x01
        red('(vi) %s: one byte changed in a copy of the odd file does not re-form the image' % board, m.interleave(ev, bytes(ob)) != comb, '')
        red('(vi) %s: files of different lengths do not interleave at all' % board, m.interleave(ev, od[:-1]) is None, '')
        cp2 = work / ('copyA-' + board)
        shutil.copytree(A[0], cp2)
        oddn = [x['name'] for x in A[1]['files'] if x['role'] == 'odd'][0]
        (cp2 / oddn).unlink()
        bad = m.artifact_problems(cp2, A[1], A[2])
        red('(vi) %s: a build directory with the odd file missing is refused by artifact_problems' % board, any('missing' in b for b in bad), bad[:2])
        (cp2 / oddn).write_bytes(bytes(ob))
        bad = m.artifact_problems(cp2, A[1], A[2])
        red('(vi) %s: a build directory whose odd file has one byte changed is refused by artifact_problems' % board, bool(bad), bad[:2])
finally:
    if not os.environ.get('M16_KEEP'):
        m._rmtree(work)

print('%d passed, %d failed, %d RED caught, %d RED missed, %d could not run' % (tally['PASS'], tally['FAIL'], tally['RED-CAUGHT'], tally['RED-MISSED'], tally['COULD-NOT-RUN']))
sys.exit(1 if tally['FAIL'] or tally['RED-MISSED'] else (2 if tally['COULD-NOT-RUN'] else 0))
