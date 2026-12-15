#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""M15 FREEZE image-set list, derived from the tree (D99 section 3: every candidate and fallback count is derived, never typed).

    python tools/freezeset.py [--root DIR] [--json]          the boards, the fallback groups, the image sets and the image files a FREEZE builds, with the counts
    python tools/freezeset.py --check "FMT1 UXP ..."          exit 1 if a typed group list differs from the derived one (missing or extra groups named)
    python tools/freezeset.py --check-boards "pb686 ..."      the same for a typed board list

Sources (nothing typed here):
  boards     every boards/<name>/ with a board.json; files per set = 1, or 3 when board.json sets split_even_odd (COMBINED, even, odd)
  groups     tools/matrix/switchmap.json `groups` whose baseline is "after L0" (A1 and B3 are "in L0": part of the L0 baseline, no fallback);
             each group's switch must be in relcheck.switch_population (a grep of src/ and boards/), and every switch of the population must be a map group,
             else the list is REFUSED (exit 2): a map that does not describe the source cannot give a set list
  sets       per board: FULL development, FULL release (--release), and one fallback per group (-DM15_NO_<group>)
Exit 0 listed (and --check equal); 1 --check differs; 2 refused (map and source disagree, no boards, no groups: an empty population is a refusal, not a pass).
Tools only: it builds nothing and changes no ROM byte."""
import sys, json, pathlib, argparse

ROOT = pathlib.Path(__file__).resolve().parent.parent


def derive(root):
    root = pathlib.Path(root)
    sys.path.insert(0, str(root / 'tools'))
    import relcheck
    why = []
    boards = []
    for p in sorted((root / 'boards').iterdir()) if (root / 'boards').is_dir() else []:
        if (p / 'board.json').is_file():
            cfg = json.loads((p / 'board.json').read_text())
            boards.append(dict(board=p.name, files_per_set=3 if cfg.get('split_even_odd') else 1))
    smap = json.loads((root / 'tools' / 'matrix' / 'switchmap.json').read_text(encoding='utf-8'))
    pop = set(relcheck.switch_population(root))
    mapped = {g['switch'] for g in smap['groups']}
    groups = [g['group'] for g in smap['groups'] if g.get('baseline') == 'after L0']
    for g in smap['groups']:
        if g['switch'] not in pop: why.append('map group %s: switch %s is not in the source' % (g['group'], g['switch']))
    for s in sorted(pop - mapped): why.append('source switch %s has no map group' % s)
    if not boards: why.append('no boards/<name>/board.json')
    if not groups: why.append('no "after L0" group in the switch map')
    sets = []
    for b in boards:
        sets += [dict(board=b['board'], set='M15-FULL-%s-dev' % b['board'], defs=[], release=False, files=b['files_per_set']),
                 dict(board=b['board'], set='M15-FULL-%s-release' % b['board'], defs=[], release=True, files=b['files_per_set'])]
        sets += [dict(board=b['board'], set='M15-NO%s-%s' % (g, b['board']), defs=['-DM15_NO_' + g], release=False, files=b['files_per_set']) for g in groups]
    return dict(boards=boards, groups=groups, sets=sets, switch_population=len(pop), map_groups=len(smap['groups']),
                sets_per_board={b['board']: sum(1 for s in sets if s['board'] == b['board']) for b in boards},
                total_sets=len(sets), total_images=sum(s['files'] for s in sets)), why


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0], epilog='Exit: 0 listed (and --check equal); 1 a --check list differs; 2 refused.')
    ap.add_argument('--root', default=str(ROOT))
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--check', help='a typed fallback group list (space separated) to compare with the derived one')
    ap.add_argument('--check-boards', help='a typed board list (space separated) to compare with the derived one')
    a = ap.parse_args(argv)
    r, why = derive(a.root)
    if why:
        print('FREEZESET REFUSED: ' + '; '.join(why)); return 2
    if a.json:
        print(json.dumps(r, indent=1))
    else:
        print('boards (%d): %s' % (len(r['boards']), ', '.join('%s (%d file(s) per set)' % (b['board'], b['files_per_set']) for b in r['boards'])))
        print('fallback groups (%d, switchmap "after L0"; switch population %d, map groups %d): %s' % (len(r['groups']), r['switch_population'], r['map_groups'], ' '.join(r['groups'])))
        print('image sets per board: %s (FULL dev, FULL release, %d fallbacks); total sets %d; total image files %d'
              % (', '.join('%s %d' % kv for kv in r['sets_per_board'].items()), len(r['groups']), r['total_sets'], r['total_images']))
    rc = 0
    for name, typed, derived in (('groups', a.check, r['groups']), ('boards', a.check_boards, [b['board'] for b in r['boards']])):
        if typed is None: continue
        t, d = set(typed.split()), set(derived)
        if t == d:
            print('CHECK %s: EQUAL (%d)' % (name, len(d)))
        else:
            print('CHECK %s: DIFFERS: missing from the typed list %s; extra in it %s' % (name, sorted(d - t) or 'none', sorted(t - d) or 'none')); rc = 1
    return rc


if __name__ == '__main__':
    sys.exit(main())
