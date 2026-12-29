# SPDX-License-Identifier: MIT
"""D121 T1-2: tools/romlint.py, the image-level 286 opcode lint, driven both ways.  python tests/test_romlint.py
L1      the release image of every board (boards/*/board.json, derived) built from this tree's HEAD (or, if src/ boards/ tools/ tests/ have uncommitted
        changes, the release-defaults fixture of the working tree, said in the output) is PASS: no non-286 byte outside the allowlisted data ranges
L2      the judge on bytes: 66h/67h/64h/65h prefixes, 0F xx outside 0F 00..06, the 386 0F 00 / 0F 01 forms and the 387-only FPU encodings are flagged;
        the 286 set (0F 00..06 with LOADALL, PUSHA, ENTER, BOUND, ARPL, shifts by an immediate, FPU 287 forms) is not
RED 1   a copy of the tree with `db 66h` after the first `ret` of src/core (a cold path) builds and romlint FAILs, naming the 66h prefix on a data line
RED 2   the same with `db 0Fh,0B6h,0C0h` (MOVZX ax, al) FAILs, naming MOVZX
RED 5   a real MOVZX instruction put right behind each data table of the 0.94 screens (allowlisted as data) FAILs, naming each table
RED 3   an empty image set refuses (COULD-NOT-RUN, exit 2): a tree with no boards, judge([]), and an image whose every range is excluded (zero code bytes)
L3      the allowlist cannot hide code or rot: an entry naming a code symbol FAILs, an entry matching no symbol FAILs, an entry without a reason refuses;
        a map that does not describe the image (symbols past its end, a listing of other bytes) refuses; an unmapped head is WARN, never counted as scanned
V1      --variants takes its population from the tree's tools/m*_identity.py (development + one fallback per switch), so an M17 tree lints its own set
H1/H2   tools/hooks/post_edit_lint.py: an .md file returns 0 at once; an .asm edit with `db 66h` in a copy of the tree returns 2 with the lint on stderr
A missing NASM or Capstone is COULD-NOT-RUN (exit 2), never a pass."""
import json, pathlib, re, shutil, subprocess, sys, tempfile, time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import romlint, toolpaths

fails = cnr = 0
def check(name, ok, msg=''):
    global fails
    fails += not ok
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:600])

def could_not_run(name, why):
    global cnr
    cnr += 1
    print('COULD-NOT-RUN', name, '|', why)

try:
    import capstone  # noqa: F401
except ImportError:
    could_not_run('romlint', 'Capstone is not installed (requirements.txt pins capstone==5.0.9)'); sys.exit(2)
if not pathlib.Path(toolpaths.nasm()).is_file():
    could_not_run('romlint', 'NASM not found at %s' % toolpaths.nasm()); sys.exit(2)

t0 = time.time()
WORK = pathlib.Path(tempfile.mkdtemp(prefix='trl-'))
BOARDS = romlint.boards_of(ROOT)
ALLOW = romlint.load_allow(ROOT / 'tools' / 'romlint-allow.json')


def run(root, boards=None, working=False):
    lines = []
    rc, res = romlint.run(root, boards, working=working, log=lines.append, work=WORK / ('w%d' % len(list(WORK.iterdir()))))
    return rc, res, '\n'.join(lines)


def cold_ret():
    """(file, line index) of the first `ret` line under src/core (sorted), the cold-path injection point"""
    for f in sorted((ROOT / 'src' / 'core').glob('*.asm')):
        ls = f.read_text(encoding='latin1').split('\n')
        for i, l in enumerate(ls):
            if re.match(r'^\s+ret\s*(;.*)?$', l): return f.relative_to(ROOT), i
    return None, None


def mutant(name, text):
    """a copy of src/ boards/ tools/ with `text` inserted after the cold `ret` -> (tree, file, line)"""
    rel, i = cold_ret()
    t = WORK / name
    for d in romlint.COPY_DIRS: shutil.copytree(ROOT / d, t / d, ignore=shutil.ignore_patterns('__pycache__', 'build'))
    ls = (t / rel).read_text(encoding='latin1').split('\n')
    ls.insert(i + 1, '        ' + text + '          ; romlint RED (tests/test_romlint.py)')
    (t / rel).write_bytes('\n'.join(ls).encode('latin1'))
    return t, rel, i + 2


try:
    # ---- L1: the live release images
    rc, res, out = run(ROOT)
    print(out)
    check('L1 every board\'s release image lints PASS (%d boards from boards/*/board.json: %s; %d code bytes scanned)' % (len(BOARDS), ', '.join(BOARDS), sum(r['scanned'] for r in res)),
          rc == 0 and len(res) == len(BOARDS) and BOARDS and all(r['status'] == 'PASS' for r in res), 'exit %d' % rc)
    check('L1b the population is real: at least 2 boards, every image scanned more than 16 KiB of code in more than 500 ranges and excluded some data',
          len(res) >= 2 and all(r['scanned'] > 16384 and r['ranges'] > 500 and r['excluded'] > 0 for r in res), [(r['board'], r['scanned'], r['ranges'], r['excluded']) for r in res])
    check('L1c the image linted is named: the release image of HEAD on a clean tree, else the working tree\'s release-defaults fixture with a NOTE',
          (': release image ' in out or ' release image ' in out.split('NOTE')[0]) != ('NOTE the tree has uncommitted changes' in out), out.splitlines()[:2])

    # ---- D0-D2 (2026-10-23, the owner): the comparison build takes the candidate's own BIOS date.  A scratch clone whose HEAD is dated OLD_DATE: its release
    # image carries OLD_DATE, while a fixture build (the map and listing) took the wall clock, so on any day after the commit L1 refused
    # ("5 listed bytes differ"; the coverage run at 49dc7cf crossed midnight)
    OLD_DATE = '2026-01-15'
    def old_dated(name, text=None):
        """a clone of HEAD with one more commit dated OLD_DATE (empty, or `text` inserted after the cold `ret`) -> (tree, file, line)"""
        t = WORK / name
        g = lambda *a, **k: subprocess.run(['git', '-c', 'gc.auto=0', *a], cwd=str(k.get('cwd', t)), capture_output=True, text=True, check=True, env=k.get('env'))
        g('clone', '-q', '-s', str(ROOT), str(t), cwd=WORK)
        g('checkout', '-q', '--detach', g('rev-parse', 'HEAD', cwd=ROOT).stdout.strip())
        rel_, ln_ = None, None
        if text:
            rel_, i_ = cold_ret()
            ls = (t / rel_).read_text(encoding='latin1').split('\n')
            ls.insert(i_ + 1, '        ' + text + '          ; romlint RED (tests/test_romlint.py)')
            (t / rel_).write_bytes('\n'.join(ls).encode('latin1')); ln_ = i_ + 2
            g('add', '-A', '--', 'src')
        env = dict(__import__('os').environ, GIT_AUTHOR_NAME='test', GIT_AUTHOR_EMAIL='test@localhost', GIT_COMMITTER_NAME='test', GIT_COMMITTER_EMAIL='test@localhost',
                   GIT_AUTHOR_DATE=OLD_DATE + 'T12:00:00', GIT_COMMITTER_DATE=OLD_DATE + 'T12:00:00')
        g('commit', '-q', '--allow-empty', '-m', 'test_romlint D0-D2: a commit dated %s' % OLD_DATE, env=env)
        return t, rel_, ln_
    BIOSDATE = range(0xFFF5, 0xFFFD)        # F000:FFF5 MM/DD/YY in the last 64 KiB
    # D0 stands in for the old wall-clock fixture with a pinned date (2026-10-25: today's 10/25/26 shares the 5 with 01/15/26, and 86box-neat then
    # differed in only 4 bytes, so D0 failed by the calendar).  WALL_DATE differs from OLD_DATE in every MM and DD digit, checked here, not assumed.
    # 2026-10-25 (M18): with 2026-12-28 the 4 MM/DD bytes were the only certain mismatch; the fifth was the checksum byte, which differs only by chance,
    # and after the M18 FL-02 byte change it came out equal on 86box-neat (4 bytes: D0 FAILED, fast run 15:52).  A stand-in in another year differs in the
    # last YY digit too: 5 date bytes, past the 4-byte allowance whatever the checksum does.  [Superseded 2026-10-25: WALL_DATE = '2026-12-28']
    WALL_DATE = '2027-12-28'
    check('D0w the pinned stand-in for the wall clock differs from %s in every MM and DD digit and in the last YY digit' % OLD_DATE,
          all(a != c for a, c in zip(WALL_DATE[5:7] + WALL_DATE[8:10] + WALL_DATE[3], OLD_DATE[5:7] + OLD_DATE[8:10] + OLD_DATE[3])), (WALL_DATE, OLD_DATE))
    ot, _, _ = old_dated('old')
    cross = {}
    for b in BOARDS:                         # D0: the two builds as romlint made them before the fix (the fixture with no date given)
        rimg, _, _, _ = romlint._build(ot, b, release=True)
        _, _, flst, _ = romlint._build(ot, b, ('-DRELEASE_BUILD', '-DSYMMAP'), plain=True, date=WALL_DATE)
        _, vals = romlint.read_listing(flst, len(rimg))
        bad0 = romlint.listing_mismatch(rimg, vals)
        base = len(rimg) - 0x10000
        cross[b] = (bytes(rimg[base + 0xFFF5:base + 0xFFFD]), bad0, [a for a in bad0 if a - base in BIOSDATE])
    want = OLD_DATE[5:7] + '/' + OLD_DATE[8:10] + '/' + OLD_DATE[2:4]
    check('D0 old behaviour: in a clone whose HEAD is dated %s the release image carries %s, and a fixture built without a date pin lists other BIOS-date bytes, '
          'taking the listing past romlint\'s 4-byte allowance on every board' % (OLD_DATE, want),
          all(d == want.encode() and len(bad) > 4 and dd and len(bad) - len(dd) <= 4 for d, bad, dd in cross.values()),
          {b: (d, len(bad), ['%05X' % a for a in dd]) for b, (d, bad, dd) in cross.items()})
    rc, res, out = run(ot)
    check('D1 fixed behaviour: the same clone lints PASS on every board (the comparison build takes the candidate\'s embedded date %s)' % OLD_DATE,
          rc == 0 and len(res) == len(BOARDS) and all(r['status'] == 'PASS' for r in res), 'exit %d %s' % (rc, out[-400:]))
    if cold_ret()[0] is None:
        could_not_run('D2', 'no `ret` line under src/core: no cold path to inject into')
    else:
        b = BOARDS[0]
        mt, mrel, ln = old_dated('old-66', 'db 66h')
        rc, res, out = run(mt, [b])
        hits = [h for r in res for h in r['hits']]
        ours = [h for h in hits if 'operand-size prefix 66h' in h['cls'] and 'data line of the listing' in h['cls']]
        check('D2 the date normalisation does not weaken the lint: the same old-dated history with `db 66h` after the cold `ret` (%s:%d), board %s: '
              'the release image is linted and FAILs (exit 1) naming the 66h prefix on a data line' % (mrel.as_posix(), ln, b),
              rc == 1 and len(ours) == 1 and ' release image ' in out, 'exit %d, hits %s' % (rc, [(h['off'], h['sym'], h['cls'][:40]) for h in hits][:4] or out[-400:]))

    # ---- V1: --variants follows the tree's own identity population (derived, not built here: the full run is `romlint.py --variants`)
    try:
        vs = romlint.tree_variants(ROOT, BOARDS[0])
        check('V1 --variants derives %d non-release variants of %s from the tree\'s identity checker: the development build and at least one fallback switch' % (len(vs), BOARDS[0]),
              any(l == 'development build' and not d for l, d in vs) and any(d for l, d in vs), vs[:3])
    except romlint.Refused as e:
        could_not_run('V1', str(e))

    # ---- L2: the judge on bytes
    bad = {'66 B8 00 00 00 00': 'operand-size', '67 8B 00': 'address-size', '64 8B 07': 'FS prefix', '65 8B 07': 'GS prefix', '0F B6 C0': 'MOVZX', '0F BE C0': 'MOVSX',
           '0F A4 C2 04': 'SHLD', '0F AC C2 04': 'SHLD/SHRD', '0F A3 C2': 'BT', '0F BA E0 03': 'BT', '0F 20 C0': 'MOV CR', '0F 22 C0': 'MOV CR', '0F 21 C0': 'MOV CR',
           '0F 94 C0': 'SETcc', '0F 85 00 00': 'near Jcc', '0F A0': 'FS/GS', '0F A9': 'FS/GS', '0F B2 07': 'LSS', '0F AF C3': 'IMUL', '0F BC C3': 'BSF', '0F 07': 'not a 286',
           '0F 09': 'not a 286', '0F 01 3F': '0F 01 /7', '0F 01 C1': '0F 01 /0', '0F 00 F0': '0F 00 /6', 'DA E9': 'FUCOMPP', 'D9 FE': 'FSIN', 'D9 FB': 'FSINCOS', 'DD E1': 'FUCOM',
           'F3 66 A5': 'operand-size'}
    good = ['0F 00 C0', '0F 00 D8', '0F 01 16 00 00', '0F 01 1E 00 00', '0F 01 E0', '0F 01 F0', '0F 02 C3', '0F 03 C3', '0F 05', '0F 06', '60', '61', 'C8 04 00 00',
            '62 07', '63 C3', 'C1 E0 04', '6A 05', '69 C0 34 12', 'D9 FA', 'DE F9', 'DB E3', 'F3 A5', '2E 8B 07', '26 A4']
    miss = [k for k, v in bad.items() if not (romlint.classify(bytes.fromhex(k)) or '').count(v)]
    false = [k for k in good if romlint.classify(bytes.fromhex(k))]
    check('L2a every 386+ form in the table (%d) is flagged with its class' % len(bad), not miss, miss)
    check('L2b no 286/287 instruction (%d, including LOADALL 0F 05 and the 0F 00/0F 01 system forms) is flagged' % len(good), not false, false)

    # ---- RED 5: the 0.94 screen tables are excluded as data; a 386 instruction right behind one of them is not
    T = {'src/setup/setup.asm': ('ub_t', 'at_col', 'at_mono', 'ask_t', 'ask_0'),
         'src/core/postscr.asm': ('ps_acol', 'ps_amon', 'ps_tab', 'ps_tab2', 'ps_lines', 'ps_hints')}
    t5 = WORK / 'red5'
    for d in romlint.COPY_DIRS: shutil.copytree(ROOT / d, t5 / d, ignore=shutil.ignore_patterns('__pycache__', 'build'))
    for f, names in T.items():
        ls = (t5 / f).read_bytes().decode('latin1').replace('\r\n', '\n').split('\n')
        for n in names:
            at = [k for k, l in enumerate(ls) if re.match(n + r':', l)]
            k = at[0] + 1
            while re.match(r'\s*(%|;|PSL |db |dw )|\s+\S.*\bd[bw]\b', ls[k]): k += 1          # to the end of the table's own lines
            ls[k:k] = ['        cpu 386', '        movzx ax, al', '        cpu 286']
        (t5 / f).write_bytes('\n'.join(ls).encode('latin1'))
    rc, res, out = run(t5, ['86box-neat'], working=True)
    got = {h['sym'].split('+')[0] for r in res for h in r['hits'] if 'MOVZX' in h['cls'] and 'data line' not in h['cls']}
    every = {n for v in T.values() for n in v}
    check('RED 5 a MOVZX right behind each of the %d data tables of the 0.94 screens is still caught, each by its table\'s name' % len(every), rc == 1 and got == every,
          'exit %d, missed %s, extra %s %s' % (rc, sorted(every - got), sorted(got - every), '' if res else out[-300:]))

    # ---- RED 1 / RED 2: built mutants of the tree
    rel, i = cold_ret()
    if rel is None:
        could_not_run('RED1/RED2', 'no `ret` line under src/core: no cold path to inject into')
    else:
        for tag, text, want in (('RED1', 'db 66h', 'operand-size prefix 66h'), ('RED2', 'db 0Fh,0B6h,0C0h', 'MOVZX')):
            mt, mrel, ln = mutant(tag.lower(), text)
            b = BOARDS[0]
            rc, res, out = run(mt, [b], working=True)
            hits = [h for r in res for h in r['hits']]
            ours = [h for h in hits if want in h['cls'] and 'data line of the listing' in h['cls']]
            check('%s `%s` after the cold `ret` at %s:%d, board %s: romlint exit 1 and the hit names %s on a data line' % (tag, text, mrel.as_posix(), ln, b, want),
                  rc == 1 and len(ours) == 1, 'exit %d, hits %s' % (rc, [(h['off'], h['sym'], h['cls'][:40]) for h in hits][:4] or out[-400:]))

    # ---- RED 3: empty sets refuse
    empty = WORK / 'empty'; (empty / 'boards').mkdir(parents=True)
    rc, res, out = run(empty, working=True)
    check('RED3a a tree with no board.json under boards/ is COULD-NOT-RUN (exit 2), not a pass', rc == 2 and 'empty image set' in out, 'exit %d %s' % (rc, out[-200:]))
    rc, res = romlint.judge([], ALLOW, log=lambda *_: None)
    check('RED3b judge() of an empty image list is COULD-NOT-RUN (exit 2)', rc == 2 and not res, rc)
    syms = [(0, 's_all')]
    lst = '     1 00000000 6667686970         s_all: db "fghip"\n'
    rc, res = romlint.judge([('x', 'all data', b'fghip', syms, lst)], [dict(board='*', match='s_all', reason='test')], log=lambda *_: None)
    check('RED3c an image whose every byte is excluded as data (zero code bytes scanned) is COULD-NOT-RUN (exit 2)', rc == 2, rc)
    rc, _ = romlint.judge([('x', 'all data', b'fghip', syms, lst)], [], log=lambda *_: None)
    check('RED3d the same image with no allowlist is FAIL (the bytes 66h/67h/68h... are linted as code)', rc == 1, rc)

    # ---- L3: the allowlist and the map cannot be wrong silently
    code = b'\x90\x90\xC3' + b'fgh\x00'
    lst = '     1 00000000 9090C3             c_one: nop\n     2 00000003 66676800           s_x: db "fgh", 0\n'
    syms = [(0, 'c_one'), (3, 's_x')]
    lines = []
    rc, res = romlint.judge([('x', 'code', code, syms, lst)], [dict(board='*', match='c_one', reason='wrong on purpose'), dict(board='*', match='s_x', reason='string')], log=lines.append)
    check('L3a an allowlist entry that names a code symbol is FAIL (the listing has an instruction there)', rc == 1 and any('not data' in p for r in res for p in r['problems']), lines)
    rc, res = romlint.judge([('x', 'code', code, syms, lst)], [dict(board='*', match='s_x', reason='string'), dict(board='*', match='gone_\\w+', reason='old')], log=lines.append)
    check('L3b an allowlist entry that matches no symbol is FAIL (stale)', rc == 1 and any('stale' in p for r in res for p in r['problems']), rc)
    rc, res = romlint.judge([('x', 'code', code, syms, lst)], [dict(board='*', match='s_x', reason='string')], log=lines.append)
    check('L3c the same image with a correct allowlist is PASS (3 code bytes, 4 data bytes excluded)', rc == 0 and res[0]['scanned'] == 3 and res[0]['excluded'] == 4, res and res[0])
    bad_allow = WORK / 'allow.json'; bad_allow.write_text(json.dumps({'entries': [{'board': '*', 'match': 's_x', 'reason': ' '}]}))
    try: romlint.load_allow(bad_allow); ok = False
    except romlint.Refused: ok = True
    check('L3d an allowlist entry without a reason is refused', ok)
    rc, _ = romlint.judge([('x', 'code', code, [(0, 'c_one'), (9, 'past_end')], lst)], [], log=lambda *_: None)
    check('L3e a map with a symbol past the end of the image is COULD-NOT-RUN (the map is not of these bytes)', rc == 2, rc)
    other = '     1 00000000 C3C3C3C3C3C3C3     c_one: ret\n'
    rc, _ = romlint.judge([('x', 'code', code, syms, other)], [], log=lambda *_: None)
    check('L3f a listing of other bytes is COULD-NOT-RUN', rc == 2, rc)
    rc, res = romlint.judge([('x', 'code', b'\x66\x66' + code, [(2, 'c_one'), (5, 's_x')], None)], [], log=lambda *_: None)
    check('L3g bytes below the first symbol are an unmapped gap: WARN, not scanned (the 66h there is not judged, and not counted)',
          rc == 1 and res[0]['gap'] == 2 and res[0]['warns'] and all(int(h['off'], 16) >= 2 for h in res[0]['hits']), res and res[0]['warns'])

    # ---- L3h/L3i (M18, 2026-10-25): a balance byte the build writes after the assembler lies in the listing's FFh fill. Its value follows every other byte, so a
    # change elsewhere can make it read 65h (GS prefix): the fast run of 2026-10-25 14:52 failed D1 on "FFED int05_ent+99 65 FF (undecodable) GS prefix 65h", a pb686
    # lane pad (tools/relcheck.balance_lanes).  A byte that differs from a DATA line of the listing is linted as its listed value and reported as a WARN; one that
    # differs from a CODE line is still linted as the image has it.
    fill = b'\x90\x90\xC3' + b'\x65' + b'\xFF' * 7
    lst_d = '     1 00000000 9090C3             c_one: nop\n     2 00000003 FFFFFFFFFFFFFFFF   times 8 db 0xFF\n'
    rc, res = romlint.judge([('x', 'pad', fill, [(0, 'c_one')], lst_d)], [], log=lambda *_: None)
    check('L3h a balance byte (65h in the listing\'s FFh fill, a data line) is not a hit: PASS, with a WARN naming it', rc == 0 and res and any('balance' in w and '0003' in w for w in res[0]['warns']), res and (res[0]['hits'], res[0]['warns']))
    lst_c = '     1 00000000 9090C3             c_one: nop\n     2 00000003 FFFFFFFFFFFFFFFF   jmp far [bx]\n'
    rc, res = romlint.judge([('x', 'pad', fill, [(0, 'c_one')], lst_c)], [], log=lambda *_: None)
    check('L3i the same byte where the listing has an instruction is linted as the image has it: FAIL naming 65h', rc == 1 and res and any('65' in h['bytes'] for h in res[0]['hits']), res and res[0]['hits'])

    # ---- H1/H2: the PostToolUse hook
    hook = ROOT / 'tools' / 'hooks' / 'post_edit_lint.py'
    def hook_run(tree, path):
        t = time.time()
        r = subprocess.run([sys.executable, str(tree / 'tools' / 'hooks' / 'post_edit_lint.py')], input=json.dumps({'hook_event_name': 'PostToolUse', 'tool_name': 'Edit',
                           'tool_input': {'file_path': str(path)}, 'cwd': str(tree)}), capture_output=True, text=True)
        return r.returncode, r.stderr, time.time() - t
    rc, err, dt = hook_run(ROOT, ROOT / 'README.md')
    check('H1 the hook on an .md edit exits 0 at once (%.2f s)' % dt, rc == 0 and dt < 5 and not err, err[-300:])
    if rel is not None:
        mt, mrel, ln = mutant('hook', 'db 66h')
        rc, err, dt = hook_run(mt, mt / mrel)
        check('H2 the hook on an .asm edit with `db 66h` (copy of the tree, %s:%d) exits 2 with the lint on stderr (%.1f s)' % (mrel.as_posix(), ln, dt),
              rc == 2 and 'operand-size prefix 66h' in err and 'FAIL' in err, 'exit %d %s' % (rc, err[-400:]))
finally:
    shutil.rmtree(WORK, ignore_errors=True)
print('test_romlint: %.1f s' % (time.time() - t0))
sys.exit(1 if fails else (2 if cnr else 0))
