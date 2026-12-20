# SPDX-License-Identifier: MIT
"""New-board identity: python tests/test_newboard_identity.py [--release]

A board added after the M15/M17 reference sets (tools/new_boards.json) is judged against its OWN pin: the commit of its first VERIFIED build, or the newest
commit listed under 'declared' (a later change to its bytes, declared with its reason and ruling). Existing boards stay judged by tools/m16_identity.py.
  (i)   tools/new_boards.json parses (tools/m16_identity.new_boards), lists at least one board, and each listed board exists in this tree and at its pin
  (ii)  each listed board, development build (--release: release too), of HEAD (a clean clone) is IDENTICAL to the build of its pin outside the stamp mask
        (tools/m16_identity.diff_offsets); uncommitted src/boards/tools changes are COULD-NOT-RUN (a dirty stamp is one byte wider and shifts later strings)
  (iii) RED: the same compare on a copy of HEAD with one byte of the board's ROM code changed (the first `mov al, 0xNN` at %if depth 0 of src/core/post.asm,
        found, never typed) is DIFFERENT
  (iv)  m16_identity.new_board_rows: a listed board's "not in the reference set" row becomes NEW-BOARD; RED: an unlisted board's row and a listed board's
        real difference both stay DIFFERENT
Evidence: NASM builds only. Exit 1 on a FAIL or RED-MISSED; exit 2 if it could not run."""
import sys, os, re, pathlib, tempfile, collections, shutil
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
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:400])


def red(name, ok, msg=''):
    tally['RED-CAUGHT' if ok else 'RED-MISSED'] += 1
    print('PASS RED' if ok else 'FAIL RED', name, '|', str(msg)[:400])


def cnr(why):
    print('COULD-NOT-RUN', why); sys.exit(2)


# (iv) first: no build needed
nbt = {'ibm5170': {'pin': '0000000', 'decision': 'own baseline'}}
rows = [('ibm5170:development', 'DIFFERENT', m.NOT_IN_REF), ('pb686:development', 'DIFFERENT', m.NOT_IN_REF), ('ibm5170:release', 'DIFFERENT', '12 byte(s) differ')]
got = m.new_board_rows(rows, nbt, lambda vid: vid.split(':')[0])
good('(iv) a listed board missing from the reference set is NEW-BOARD, not DIFFERENT', got[0][1] == 'NEW-BOARD', got[0])
red('(iv) an unlisted board missing from the reference set stays DIFFERENT', got[1][1] == 'DIFFERENT', got[1])
red('(iv) a listed board with a real difference stays DIFFERENT', got[2][1] == 'DIFFERENT', got[2])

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
        pin = ([d['commit'] for d in e.get('declared') or [] if d.get('commit')] or [e['pin']])[-1]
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
            good('(ii) %s %s of HEAD is IDENTICAL to its pin %s' % (board, md, pin), not d, '%d bytes differ, first at %s' % (len(d), ['%05X' % x for x in d[:6]]) if d else 'identical outside the stamp mask')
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
        red('(iii) %s: one byte of ROM code changed (%s -> %s) makes the development build DIFFERENT from the pin' % (board, line.strip()[:40], nv), bool(d), '%s bytes differ' % (len(d) if d is not None else 'could not build'))
finally:
    if not os.environ.get('M16_KEEP'):
        m._rmtree(work)

print('%d passed, %d failed, %d RED caught, %d RED missed, %d could not run' % (tally['PASS'], tally['FAIL'], tally['RED-CAUGHT'], tally['RED-MISSED'], tally['COULD-NOT-RUN']))
sys.exit(1 if tally['FAIL'] or tally['RED-MISSED'] else (2 if tally['COULD-NOT-RUN'] else 0))
