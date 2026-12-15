# SPDX-License-Identifier: MIT
"""tools/freezeset.py, the FREEZE image-set list derived from the tree (M15 UXP2 verify, brought into M18 by D177 AR-12; given a suite by D181 AR-16).
python tests/test_freezeset.py      Exit 1 on a FAIL or a RED not caught.

  F1  the live tree is listed (exit 0): every board with a board.json is in it, and every "after L0" group of tools/matrix/switchmap.json; the counts add up
      (sets per board = 2 + groups; image files = sum of sets x files per set)
  F2  --check with the derived group list is EQUAL (exit 0); RED: one group dropped from the typed list is reported missing (exit 1), one invented group extra
  F3  --check-boards the same, both ways
  F4  RED: in a private copy, a switch the map names removed from the source, and a source switch with no map group, are each REFUSED (exit 2), and named
Subjects are derived from the live tree, never typed.  Tools only: it builds nothing."""
import sys, json, pathlib, shutil, subprocess, tempfile, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
TOOL = ROOT / 'tools' / 'freezeset.py'
tally = collections.Counter()


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', ' / '.join(str(msg).splitlines())[:300])


def red(name, ok, msg=''):
    tally['RED-CAUGHT' if ok else 'RED-MISSED'] += 1
    print('PASS RED' if ok else 'FAIL RED', name, '|', ' / '.join(str(msg).splitlines())[:300])


def run(*a, root=ROOT):
    r = subprocess.run([sys.executable, str(TOOL), '--root', str(root), *a], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


rc, out = run('--json')
if rc != 0:
    print('COULD-NOT-RUN freezeset refused or failed on the live tree:', out.strip()[-300:]); sys.exit(2)
d = json.loads(out)
boards = sorted(p.parent.name for p in (ROOT / 'boards').glob('*/board.json'))
smap = json.loads((ROOT / 'tools' / 'matrix' / 'switchmap.json').read_text(encoding='utf-8'))
groups = [g['group'] for g in smap['groups'] if g.get('baseline') == 'after L0']
if not boards or not groups:
    print('COULD-NOT-RUN empty population: boards %r, groups %r' % (boards, groups)); sys.exit(2)
check('F1 the live tree is listed: boards %s, %d "after L0" groups' % (' '.join(boards), len(groups)),
      sorted(b['board'] for b in d['boards']) == boards and d['groups'] == groups, (d['boards'], d['groups']))
check('F1 the counts add up: %d sets, %d image files' % (d['total_sets'], d['total_images']),
      all(v == 2 + len(groups) for v in d['sets_per_board'].values()) and d['total_sets'] == len(boards) * (2 + len(groups))
      and d['total_images'] == sum(s['files'] for s in d['sets']), (d['sets_per_board'], d['total_sets'], d['total_images']))
rc, out = run('--check', ' '.join(groups))
check('F2 --check with the derived group list: EQUAL, exit 0', rc == 0 and 'CHECK groups: EQUAL' in out, out.strip()[-200:])
rc, out = run('--check', ' '.join(groups[1:]))
red('F2 --check with %s dropped: exit 1, reported missing' % groups[0], rc == 1 and groups[0] in out and 'missing' in out, out.strip()[-200:])
rc, out = run('--check', ' '.join(groups + ['ZZQX']))
red('F2 --check with an invented group ZZQX: exit 1, reported extra', rc == 1 and 'ZZQX' in out, out.strip()[-200:])
rc, out = run('--check-boards', ' '.join(boards))
check('F3 --check-boards with the derived board list: EQUAL, exit 0', rc == 0 and 'CHECK boards: EQUAL' in out, out.strip()[-200:])
rc, out = run('--check-boards', ' '.join(boards[1:]))
red('F3 --check-boards with %s dropped: exit 1' % boards[0], rc == 1 and boards[0] in out, out.strip()[-200:])

tmp = pathlib.Path(tempfile.mkdtemp(prefix='frzset'))
try:
    def copy(name):
        c = tmp / name
        for sub in ('src', 'boards'):
            shutil.copytree(ROOT / sub, c / sub)
        (c / 'tools' / 'matrix').mkdir(parents=True)
        for f in ('tools/relcheck.py', 'tools/toolpaths.py', 'tools/matrix/switchmap.json'):
            if (ROOT / f).is_file(): shutil.copy2(ROOT / f, c / f)
        return c
    victim = next(g for g in smap['groups'] if g.get('baseline') == 'after L0')
    c1 = copy('f4a')
    for f in list((c1 / 'src').rglob('*')) + list((c1 / 'boards').rglob('*')):
        if f.suffix.lower() in ('.asm', '.inc'):
            t = f.read_bytes()
            if victim['switch'].encode() in t: f.write_bytes(t.replace(victim['switch'].encode(), b'M15_XX_RENAMED'))
    rc, out = run(root=c1)
    red('F4 the map switch %s removed from the source (renamed in a copy): REFUSED, exit 2, named' % victim['switch'],
        rc == 2 and 'REFUSED' in out and victim['switch'] in out, out.strip()[-250:])
    c2 = copy('f4b')
    f2 = c2 / 'src' / 'core' / 'post.asm'
    f2.write_bytes(f2.read_bytes() + b'\r\n%ifdef M15_NO_ZZQX\r\n        nop\r\n%endif\r\n')
    rc, out = run(root=c2)
    red('F4 a source switch M15_NO_ZZQX with no map group: REFUSED, exit 2, named', rc == 2 and 'M15_NO_ZZQX' in out, out.strip()[-250:])
    c0 = copy('f4c')
    rc, out = run(root=c0)
    check('F4 control: the unmodified copy is listed, exit 0', rc == 0, out.strip()[-200:])
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print(dict(tally))
sys.exit(1 if tally['FAIL'] or tally['RED-MISSED'] else 0)
