# SPDX-License-Identifier: MIT
"""Identity checker, NO BASELINE and strict exits: python tests/test_identity_nobaseline.py [--full]

Drives tools/m16_identity.py itself (the command line, its exit code and its printed rows) against named fixtures. Nothing here needs a reference set from
outside the repository: the reference is made by the tool from HEAD for the boards that tools/new_boards.json does NOT list (--make-reference --config
default), so the boards it lists have no row in it, as with a historical set. Every fixture tree is a private clone with one committed change; this tree is
never edited.

  G  unmodified           HEAD against that reference: exit 0; every variant of an existing board IDENTICAL; every variant of a listed new board NO BASELINE,
                          in its own tally, not in "N of M identical"
  R1 one-byte             one byte of shared ROM code changed: the existing boards are DIFFERENT, exit 1 (the new board's own byte is caught by
                          tests/test_newboard_identity.py (iii))
  R2 missing-board        an existing board removed from the tree: its reference variants are DIFFERENT, exit 1
  R3 ref-missing-variant  the reference has the board but not one of its variants: that variant is DIFFERENT, exit 1
  R4 tree-missing-variant a reference variant the tree does not produce is DIFFERENT (m16_identity.missing_rows; end to end with --full); control: RETIRED
                          only when tools/m16_retired.json lists it
  R5 ref-missing-image    a reference image deleted: refused before anything is built, exit 2
  R6 build-drops-odd      a build that loses its odd ROM file: COULD-NOT-BUILD on every split board, the new board included (never NO BASELINE), exit 2
  R7 build-error-new      the new board does not assemble: COULD-NOT-BUILD, never NO BASELINE, exit 2
  R8 build-error-old      an existing board does not assemble: COULD-NOT-BUILD, exit 2
  R9 unlisted-board       tools/new_boards.json removed: the board missing from the reference is DIFFERENT, exit 1
  R10 only-no-baseline    --board <new board> alone: nothing was compared, exit 2 (NO BASELINE is not a pass)
  R11 listed-in-reference a reference that DOES contain the listed board, one of its variants missing: that variant is DIFFERENT, the other is compared, exit 1
  R12 listed-not-in-tree  the listed board removed from the tree but still listed: DIFFERENT, exit 1
  R13 retired-bogus       a retired name that is neither in the reference nor in the retired list of the reference's own commit: refused, exit 2.
                          G is the green side of that rule (the reference made from HEAD has no row for the switches HEAD already lists as retired);
                          control: without the rule the same reference is refused (m16_identity.check_retired), which is what a public clone saw before
Lines PASS / FAIL, PASS RED / FAIL RED. Exit 1 on a FAIL or RED-MISSED; exit 2 if it could not run. Evidence: NASM builds only."""
import sys, os, re, json, pathlib, subprocess, tempfile, collections, shutil, stat
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import m16_identity as m

FULL = '--full' in sys.argv[1:]
JOBS = os.environ.get('IDNB_JOBS', '4')
tally = collections.Counter()


def good(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:600], flush=True)


def red(name, ok, msg=''):
    tally['RED-CAUGHT' if ok else 'RED-MISSED'] += 1
    print('PASS RED' if ok else 'FAIL RED', name, '|', str(msg)[:600], flush=True)


def cnr(why):
    print('COULD-NOT-RUN', why); sys.exit(2)


def tool(*args):
    """run this tree's tools/m16_identity.py -> (exit code, {variant id: verdict}, stdout)"""
    e = dict(os.environ)
    for k in ('M16_IDENTITY_REF', 'M17_IDENTITY_REF', 'M16_KEEP'):
        e.pop(k, None)
    r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'm16_identity.py'), '--jobs', JOBS, '--work', str(work), *[str(a) for a in args]], capture_output=True, text=True, env=e, cwd=str(ROOT))
    rows = {}
    for line in r.stdout.splitlines():
        mm = re.match(r'(IDENTICAL|DIFFERENT|COULD-NOT-BUILD|NO BASELINE|RETIRED)\s+(\S+:\S+)\s', line)
        if mm:
            rows[mm.group(2)] = mm.group(1)
    return r.returncode, rows, r.stdout + r.stderr


def tail(out):
    return ' / '.join(l for l in out.strip().splitlines()[-3:])


def by(rows, board):
    return sorted(v for k, v in rows.items() if k.split(':')[0] == board)


def fixture(name, edit, msg):
    """a private clone of HEAD with `edit(path)` applied and committed -> its path"""
    c = work / ('fx-' + name)
    m._git(work, 'clone', '-q', '--no-hardlinks', '-n', str(ROOT), str(c))
    m._git(c, 'checkout', '-q', '--detach', hsha)
    edit(c)
    m._git(c, 'add', '-A')
    m._git(c, '-c', 'user.name=fixture', '-c', 'user.email=fixture@example.invalid', '-c', 'gc.auto=0', 'commit', '-q', '-m', 'FIXTURE %s: %s' % (name, msg))
    return c


def ref_copy(src, name, edit):
    """a copy of reference set `src` with `edit(manifest dict, path)` applied to it"""
    d = work / ('ref-' + name)
    shutil.copytree(src, d)
    mp = d / 'manifest.json'
    man = json.loads(mp.read_text())
    edit(man, d)
    mp.write_text(json.dumps(man, indent=1) + '\n')
    return d


def one_byte(c):
    post = c / 'src' / 'core' / 'post.asm'
    txt = post.read_bytes().decode('utf-8')
    depth, at = 0, None
    for mm in re.finditer(r'(?m)^(\s*%(if\w*|endif)\b.*|\s+mov al, 0x([0-9A-Fa-f]{2})\b.*)$', txt):
        if mm.group(2):
            depth += -1 if mm.group(2) == 'endif' else 1
        elif depth == 0 and at is None:
            at = mm
    if at is None:
        raise m.Refused('no `mov al, 0xNN` at %if depth 0 in post.asm: could not plant')
    new = at.group(0).replace('0x' + at.group(3), '0x%02X' % (int(at.group(3), 16) ^ 1), 1)
    post.write_bytes((txt[:at.start()] + new + txt[at.end():]).encode('utf-8'))


def append(rel, text):
    def f(c):
        p = c / rel
        p.write_bytes(p.read_bytes() + text.encode('utf-8'))
    return f


def remove(rel):
    def f(c):
        p = c / rel
        m._rmtree(p) if p.is_dir() else p.unlink()
    return f


try:
    nb = m.new_boards(ROOT)
except m.Refused as e:
    cnr('tools/new_boards.json refused: %s' % e)
if not nb:
    cnr('no tools/new_boards.json: there is no new board to report (an empty population is a refusal)')
if not pathlib.Path(m.toolpaths.nasm()).is_file():
    cnr('NASM not found at %s' % m.toolpaths.nasm())
work = pathlib.Path(tempfile.mkdtemp(prefix='idnb', dir=os.environ.get('M16_WORK') or None))
try:
    hsha = m._git(ROOT, 'rev-parse', '--verify', 'HEAD^{commit}')
    dirty = m._git(ROOT, 'status', '--porcelain', '--', 'src', 'boards', 'tools').strip()
    if dirty:      # the tool under test is this tree's file, the trees it builds are clones of HEAD: with uncommitted changes the two are not one revision
        print('COULD-NOT-RUN uncommitted changes under src/boards/tools: this suite builds clones of HEAD %s with this tree\'s tool: %s' % (hsha[:8], ' / '.join(dirty.splitlines())[:300]))
        sys.exit(2)
    tree_boards = sorted(p.name for p in (ROOT / 'boards').iterdir() if (p / 'board.json').is_file())
    new = sorted(b for b in nb if b in tree_boards)
    old = sorted(b for b in tree_boards if b not in nb)
    if not new or not old:
        cnr('needs at least one listed new board in the tree and one existing board: new %s, existing %s' % (new, old))
    NB, OB = new[0], old[0]
    sel_old = [x for b in old for x in ('--board', b)]

    # the reference: made by the tool from HEAD, existing boards only
    ref0 = work / 'ref0'
    code, _, out = tool('--make-reference', '--fast', '--config', 'default', '--src', ROOT, '--rev', 'HEAD', '--out', ref0, *sel_old)
    if code:
        cnr('could not make the reference set from HEAD (exit %d): %s' % (code, tail(out)))
    man0 = json.loads((ref0 / 'manifest.json').read_text())
    ref_boards = sorted({r['board'] for r in man0['variants']})
    good('reference set made from HEAD %s by the tool: %d variants of the existing boards %s, no row for %s' % (hsha[:7], len(man0['variants']), ' '.join(old), ' '.join(new)),
         ref_boards == old and len(man0['variants']) == 2 * len(old), ref_boards)
    CMP = ('--fast', '--config', 'default', '--rev', 'HEAD')

    # G
    code, rows, out = tool(*CMP, '--src', ROOT, '--ref', ref0)
    n_ident = sum(1 for v in rows.values() if v == 'IDENTICAL')
    n_nb = sum(1 for v in rows.values() if v == 'NO BASELINE')
    ok = code == 0 and all(by(rows, b) == ['IDENTICAL'] * 2 for b in old) and all(by(rows, b) == ['NO BASELINE'] * 2 for b in new) and len(rows) == 2 * len(tree_boards)
    good('G fixture unmodified: exit 0; %d existing-board variants IDENTICAL; %d new-board variants NO BASELINE' % (2 * len(old), 2 * len(new)), ok, 'exit %d %s' % (code, tail(out)))
    good('G the summary counts only compared variants as identical (%d of %d) and gives NO BASELINE its own line (%d)' % (n_ident, n_ident, n_nb),
         ('%d of %d identical' % (2 * len(old), 2 * len(old))) in out and ('%d variant(s) NO BASELINE' % (2 * len(new))) in out, tail(out))

    # R1
    code, rows, out = tool(*CMP, '--src', fixture('one-byte', one_byte, 'one byte of src/core/post.asm'), '--ref', ref0)
    red('R1 fixture one-byte: exit 1, every existing-board variant DIFFERENT', code == 1 and all(by(rows, b) == ['DIFFERENT'] * 2 for b in old), 'exit %d %s' % (code, tail(out)))

    # R2
    code, rows, out = tool(*CMP, '--src', fixture('missing-board', remove('boards/' + OB), 'boards/%s removed' % OB), '--ref', ref0)
    red('R2 fixture missing-board (%s removed from the tree): exit 1, its reference variants DIFFERENT' % OB, code == 1 and by(rows, OB) == ['DIFFERENT'] * 2 and 'in the reference set but not in the current tree' in out,
        'exit %d %s' % (code, tail(out)))

    # R3
    def drop(vid):
        def f(man, d):
            n = len(man['variants'])
            man['variants'] = [r for r in man['variants'] if r['id'] != vid]
            assert len(man['variants']) == n - 1
        return f
    code, rows, out = tool(*CMP, '--src', ROOT, '--ref', ref_copy(ref0, 'missing-variant', drop(OB + ':release')))
    red('R3 fixture ref-missing-variant (%s:release not in a reference that has %s): exit 1, that variant DIFFERENT, not NO BASELINE' % (OB, OB),
        code == 1 and rows.get(OB + ':release') == 'DIFFERENT' and rows.get(OB + ':development') == 'IDENTICAL', 'exit %d %s' % (code, tail(out)))

    # R4 (function level; end to end under --full)
    extra = dict(man0['variants'][0], id=OB + ':M15_NO_FIXTUREONLY', label='M15_NO_FIXTUREONLY', mode='fallback', board=OB)
    rws = {r['id']: r for r in man0['variants'] + [extra]}
    sel = {r['id'] for r in man0['variants']}
    got = m.missing_rows(rws, sel, set(), False, None)
    red('R4 tree-missing-variant: a reference variant the tree does not produce is DIFFERENT (missing_rows)', [g[1] for g in got] == ['DIFFERENT'], got)
    got = m.missing_rows(rws, sel, {'M15_NO_FIXTUREONLY'}, False, None)
    good('R4 control: the same row is RETIRED only when the retired list names its switch', [g[1] for g in got] == ['RETIRED'], got)

    # R5
    def lose(man, d):
        p = d / man['variants'][0]['file']
        os.chmod(p, stat.S_IWRITE); p.unlink()
    code, rows, out = tool(*CMP, '--src', ROOT, '--ref', ref_copy(ref0, 'missing-image', lose))
    red('R5 fixture ref-missing-image: exit 2, refused before any build', code == 2 and not rows and 'reference set damaged' in out, 'exit %d %s' % (code, tail(out)))

    # R6
    drop_odd = "\nimport atexit as _fx_atexit, glob as _fx_glob, os as _fx_os\n_fx_atexit.register(lambda: [_fx_os.remove(p) for p in _fx_glob.glob('build/**/*ODD*.BIN', recursive=True)])\n"
    split = [b for b in tree_boards if json.loads((ROOT / 'boards' / b / 'board.json').read_text()).get('split_even_odd')]
    code, rows, out = tool(*CMP, '--src', fixture('build-drops-odd', append('tools/build.py', drop_odd), 'the build loses its odd ROM file'), '--ref', ref0)
    red('R6 fixture build-drops-odd: exit 2; every split board (%s) COULD-NOT-BUILD, the new board included; no NO BASELINE row for it' % ' '.join(split),
        code == 2 and bool(split) and all(by(rows, b) == ['COULD-NOT-BUILD'] * 2 for b in split) and 'listed in the manifest but missing' in out, 'exit %d %s' % (code, tail(out)))

    # R7, R8
    junk = '\n        this is not assembly\n'
    code, rows, out = tool(*CMP, '--src', fixture('build-error-new', append('boards/%s/board.asm' % NB, junk), 'boards/%s does not assemble' % NB), '--ref', ref0)
    red('R7 fixture build-error-new (%s does not assemble): exit 2, its variants COULD-NOT-BUILD, never NO BASELINE; the existing boards still IDENTICAL' % NB,
        code == 2 and by(rows, NB) == ['COULD-NOT-BUILD'] * 2 and all(by(rows, b) == ['IDENTICAL'] * 2 for b in old), 'exit %d %s' % (code, tail(out)))
    code, rows, out = tool(*CMP, '--src', fixture('build-error-old', append('boards/%s/board.asm' % OB, junk), 'boards/%s does not assemble' % OB), '--ref', ref0)
    red('R8 fixture build-error-old (%s does not assemble): exit 2, its variants COULD-NOT-BUILD' % OB, code == 2 and by(rows, OB) == ['COULD-NOT-BUILD'] * 2, 'exit %d %s' % (code, tail(out)))

    # R9
    code, rows, out = tool(*CMP, '--src', fixture('unlisted-board', remove(m.NEW_BOARDS), 'tools/new_boards.json removed'), '--ref', ref0)
    red('R9 fixture unlisted-board (%s not listed): exit 1, its variants DIFFERENT' % NB, code == 1 and by(rows, NB) == ['DIFFERENT'] * 2, 'exit %d %s' % (code, tail(out)))

    # R10
    code, rows, out = tool(*CMP, '--src', ROOT, '--ref', ref0, '--board', NB)
    red('R10 fixture only-no-baseline (--board %s): exit 2, nothing compared is not a pass' % NB, code == 2 and by(rows, NB) == ['NO BASELINE'] * 2 and 'no variant was compared' in out, 'exit %d %s' % (code, tail(out)))

    # R11
    ref1 = work / 'ref1'
    code, _, out = tool('--make-reference', '--fast', '--config', 'default', '--src', ROOT, '--rev', 'HEAD', '--out', ref1)
    if code:
        print('COULD-NOT-RUN R11: could not make the all-boards reference (exit %d): %s' % (code, tail(out))); tally['COULD-NOT-RUN'] += 1
    else:
        code, rows, out = tool(*CMP, '--src', ROOT, '--ref', ref_copy(ref1, 'listed-in-reference', drop(NB + ':release')))
        red('R11 fixture listed-in-reference (the reference has %s:development but not %s:release): exit 1, release DIFFERENT, development compared and IDENTICAL' % (NB, NB),
            code == 1 and rows.get(NB + ':release') == 'DIFFERENT' and rows.get(NB + ':development') == 'IDENTICAL', 'exit %d %s' % (code, tail(out)))

    # R12
    code, rows, out = tool(*CMP, '--src', fixture('listed-not-in-tree', remove('boards/' + NB), 'boards/%s removed, still listed' % NB), '--ref', ref0)
    red('R12 fixture listed-not-in-tree (%s listed, not in the tree): exit 1, DIFFERENT' % NB, code == 1 and rows.get(NB + ':*') == 'DIFFERENT' and all(by(rows, b) == ['IDENTICAL'] * 2 for b in old),
        'exit %d %s' % (code, tail(out)))

    # R13
    ret = m.load_retired(ROOT)
    if not ret['switches']:
        print('NOT-APPLICABLE R13: tools/m16_retired.json lists no switch in this tree. Not run, not counted as a PASS.')
    else:
        def bogus(c):
            p = c / m.RETIRED_FILE
            d = json.loads(p.read_text()); d['switches'].append('NO_F1_FIXTUREBOGUS'); p.write_text(json.dumps(d, indent=1) + '\n')
        code, rows, out = tool(*CMP, '--src', fixture('retired-bogus', bogus, 'a retired name nothing knows'), '--ref', ref0)
        red('R13 fixture retired-bogus: exit 2, refused (the name is not in the reference and not in the retired list at the reference\'s commit)',
            code == 2 and not rows and 'NO_F1_FIXTUREBOGUS' in out and 'no variant in the reference set' in out, 'exit %d %s' % (code, tail(out)))
        labels = {r['label'] for r in man0['variants'] if r['mode'] == 'fallback'}
        present = [n for names in m.switch_names(ROOT).values() for n in names]
        try:
            m.check_retired(ret, present, labels); refused = None
        except m.Refused as e:
            refused = str(e)
        red('R13 control: without the retired-at-the-reference\'s-commit rule this reference is refused (the refusal a public-made reference met before)', bool(refused), refused)
        try:
            line = m.check_retired(ret, present, labels | m.retired_at(ROOT, man0['commit']))
        except m.Refused as e:
            line = None
        good('R13 green side (as in G): with the rule, the %d switch(es) HEAD already lists as retired are accepted' % len(ret['switches']), bool(line), line)

    if FULL:
        reff = work / 'reff'
        code, _, out = tool('--make-reference', '--config', 'default', '--src', ROOT, '--rev', 'HEAD', '--out', reff, *sel_old)
        if code:
            print('COULD-NOT-RUN --full: could not make the full reference (exit %d): %s' % (code, tail(out))); tally['COULD-NOT-RUN'] += 1
        else:
            manf = json.loads((reff / 'manifest.json').read_text())
            code, rows, out = tool('--config', 'default', '--rev', 'HEAD', '--src', ROOT, '--ref', reff)
            ni = sum(1 for v in rows.values() if v == 'IDENTICAL'); nn = sum(1 for v in rows.values() if v == 'NO BASELINE')
            good('G --full: every variant (development, release, each fallback switch): exit 0, %d IDENTICAL = the %d reference variants, %d NO BASELINE' % (ni, len(manf['variants']), nn),
                 code == 0 and ni == len(manf['variants']) and nn > 0 and set(rows.values()) == {'IDENTICAL', 'NO BASELINE'}, 'exit %d %s' % (code, tail(out)))

            def add(man, d):
                man['variants'].append(dict(next(r for r in man['variants'] if r['mode'] == 'fallback' and r['board'] == OB), id=OB + ':M15_NO_FIXTUREONLY', label='M15_NO_FIXTUREONLY'))
            code, rows, out = tool('--config', 'default', '--rev', 'HEAD', '--src', ROOT, '--ref', ref_copy(reff, 'extra-variant', add))
            red('R4 --full fixture tree-missing-variant (the reference has %s:M15_NO_FIXTUREONLY, the tree does not): exit 1, that row DIFFERENT, every other row as in G' % OB,
                code == 1 and rows.get(OB + ':M15_NO_FIXTUREONLY') == 'DIFFERENT' and sum(1 for v in rows.values() if v == 'DIFFERENT') == 1, 'exit %d %s' % (code, tail(out)))
except m.Refused as e:
    print('COULD-NOT-RUN', e); tally['COULD-NOT-RUN'] += 1
finally:
    if not os.environ.get('M16_KEEP'):
        try:
            m._rmtree(work)
        except OSError:
            pass

print('%d passed, %d failed, %d RED caught, %d RED missed, %d could not run' % (tally['PASS'], tally['FAIL'], tally['RED-CAUGHT'], tally['RED-MISSED'], tally['COULD-NOT-RUN']))
sys.exit(1 if tally['FAIL'] or tally['RED-MISSED'] else (2 if tally['COULD-NOT-RUN'] else 0))
