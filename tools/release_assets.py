#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""Release asset check: the files of a release are exactly the files of the released boards.

    python tools/release_assets.py --dist DIR [--build build] [--list .github/release-boards.txt]
    python tools/release_assets.py --released | --unreleased        (print the board names, one per line; for a workflow loop)

The released boards are the names in .github/release-boards.txt. For each of them build/<board>/release/ must hold exactly one *.manifest.json (made by
`tools/build.py boards/<board> --release`), whose board is that board and whose mode is release. DIR must then hold, and hold only:
  - that manifest and every file it lists, each with the size and SHA-256 the manifest records;
  - at most one source archive ATLAS286-SOURCE.tar and at most one SHA256SUMS.
Anything else in DIR is a FAIL, and it is named for what it is when that can be told: a manifest whose board is not released, or a file whose SHA-256 is a
file of an unreleased board's build under build/. A missing or altered file of a released board is a FAIL. SHA256SUMS, when present, must list every other
file of DIR and nothing else, with the right hashes.
Exit 0 the set is exact | 1 it is not | 2 could not run (no list, an empty list, a listed board that is not in the tree, no release manifest for a listed
board, no DIR): never a pass. It reads files and prints; it publishes nothing and authorises nothing."""
import argparse, hashlib, json, pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
LIST = '.github/release-boards.txt'
SRC_TAR = re.compile(r'ATLAS286-SOURCE\.tar', re.I)


class Refused(Exception):
    pass


def tree_boards(root):
    d = pathlib.Path(root) / 'boards'
    return sorted(p.name for p in d.iterdir() if (p / 'board.json').is_file()) if d.is_dir() else []


def released(root, list_path=None):
    """the board names of the list, in file order; refuses a missing or empty list, a name twice, and a name that is not a board of the tree"""
    p = pathlib.Path(list_path) if list_path else pathlib.Path(root) / LIST
    if not p.is_file():
        raise Refused('no released-board list at %s' % p)
    names = [l.split('#', 1)[0].strip() for l in p.read_text(encoding='utf-8').splitlines()]
    names = [n for n in names if n]
    if not names:
        raise Refused('%s names no board (an empty population is a refusal)' % p)
    if len(set(names)) != len(names):
        raise Refused('%s names a board twice' % p)
    have = tree_boards(root)
    bad = [n for n in names if n not in have]
    if bad:
        raise Refused('%s names %s, not a board of this tree (boards: %s)' % (p, ', '.join(bad), ', '.join(have) or 'none'))
    return names


def sha(p):
    return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()


def release_manifest(build, root, board):
    cfg = json.loads((pathlib.Path(root) / 'boards' / board / 'board.json').read_text())
    bdir = pathlib.Path(build) / cfg['name'] / 'release'
    mans = sorted(bdir.glob('*.manifest.json'))
    if len(mans) != 1:
        raise Refused('%d *.manifest.json in %s, exactly 1 expected (run tools/build.py boards/%s --release)' % (len(mans), bdir, board))
    man = json.loads(mans[0].read_text())
    if man.get('board') != board or man.get('mode') != 'release':
        raise Refused('%s is board %r mode %r, not a release manifest of %s' % (mans[0], man.get('board'), man.get('mode'), board))
    return bdir, mans[0], man


def check(dist, build, root=ROOT, list_path=None, log=print):
    """-> exit code"""
    dist, build, root = pathlib.Path(dist), pathlib.Path(build), pathlib.Path(root)
    rel = released(root, list_path)
    if not dist.is_dir():
        raise Refused('no directory %s' % dist)
    present = {p.name: p for p in dist.iterdir()}
    fails, want = [], {}
    for b in rel:
        bdir, mp, man = release_manifest(build, root, b)
        want[mp.name] = (b, 'manifest', sha(mp))
        for f in man['files']:
            want[f['name']] = (b, f.get('role'), f['sha256'])
    foreign = {}      # sha256 -> (board, name) of every file under build/ of a board that is not released
    for b in tree_boards(root):
        if b in rel:
            continue
        cfg = json.loads((root / 'boards' / b / 'board.json').read_text())
        bdir = build / cfg['name']
        if bdir.is_dir():
            for p in sorted(bdir.iterdir()) + (sorted((bdir / 'release').iterdir()) if (bdir / 'release').is_dir() else []):
                if p.is_file() and p.suffix.upper() in ('.BIN', '.JSON'):
                    foreign[sha(p)] = (b, p.name)
    for name, (b, role, h) in sorted(want.items()):
        p = present.get(name)
        if p is None or not p.is_file():
            fails.append('FAIL missing: %s (%s, %s) is not in %s' % (name, b, role, dist))
        elif sha(p) != h:
            fails.append('FAIL altered: %s (%s, %s) does not have the SHA-256 its build recorded' % (name, b, role))
        else:
            log('OK   %-12s %-9s %s  %s' % (b, role, h, name))
    extras = sorted(n for n in present if n not in want)
    tars = [n for n in extras if SRC_TAR.fullmatch(n)]
    for n in extras:
        p = present[n]
        if n == 'SHA256SUMS' or (n in tars and len(tars) == 1):
            log('OK   %-12s %-9s %s  %s' % ('-', 'checksums' if n == 'SHA256SUMS' else 'source', sha(p) if p.is_file() else '?', n))
            continue
        what = 'unexpected file'
        if not p.is_file():
            what = 'not a file'
        elif n in tars:
            what = 'more than one source archive'
        else:
            h = sha(p)
            if h in foreign:
                what = 'a file of the UNRELEASED board %s (its build has it as %s)' % foreign[h]
            elif n.endswith('.json'):
                try:
                    bd = json.loads(p.read_text()).get('board')
                except (ValueError, AttributeError, UnicodeDecodeError):
                    bd = None
                if bd is not None and bd not in rel:
                    what = 'a manifest of the UNRELEASED board %s' % bd
        fails.append('FAIL not a release asset: %s: %s' % (n, what))
    sums = present.get('SHA256SUMS')
    if sums is not None and sums.is_file():
        listed = {}
        for line in sums.read_text(encoding='utf-8', errors='replace').splitlines():
            mm = re.fullmatch(r'([0-9a-f]{64}) [ *](.+)', line.strip())
            if mm:
                listed[mm.group(2)] = mm.group(1)
            elif line.strip():
                fails.append('FAIL SHA256SUMS: a line that is not "<sha256>  <name>": %r' % line[:80])
        others = {n for n in present if n != 'SHA256SUMS'}
        for n in sorted(others - set(listed)):
            fails.append('FAIL SHA256SUMS does not list %s' % n)
        for n in sorted(set(listed) - others):
            fails.append('FAIL SHA256SUMS lists %s, which is not in %s' % (n, dist))
        for n in sorted(others & set(listed)):
            if present[n].is_file() and sha(present[n]) != listed[n]:
                fails.append('FAIL SHA256SUMS has the wrong hash for %s' % n)
    for f in fails:
        log(f)
    unrel = [b for b in tree_boards(root) if b not in rel]
    if fails:
        log('RESULT: NOT EXACT, %d problem(s). Released boards: %s. Boards in the tree that are not released: %s' % (len(fails), ', '.join(rel), ', '.join(unrel) or 'none'))
        return 1
    log('RESULT: EXACT, %d files of the released boards %s and nothing of any other board (not released: %s)' % (len(want), ', '.join(rel), ', '.join(unrel) or 'none'))
    return 0


def workflow_boards(text):
    """the boards a workflow text builds as a release and the boards whose build files it copies: ({boards built --release}, {boards copied from build/})"""
    built = set(re.findall(r'tools/build\.py\s+boards/([A-Za-z0-9._-]+)\s+--release', text))
    copied = set(re.findall(r'\bcp\b[^\n]*?build/([A-Za-z0-9._-]+)/', text))
    return built, copied


def main(argv=None):
    ap = argparse.ArgumentParser(description='release asset check: exactly the released boards')
    ap.add_argument('--dist')
    ap.add_argument('--build', default=str(ROOT / 'build'))
    ap.add_argument('--list', default=None)
    ap.add_argument('--root', default=str(ROOT))
    ap.add_argument('--released', action='store_true')
    ap.add_argument('--unreleased', action='store_true')
    a = ap.parse_args(argv)
    try:
        if a.released or a.unreleased:
            rel = released(a.root, a.list)
            print('\n'.join(rel if a.released else [b for b in tree_boards(a.root) if b not in rel]))
            return 0
        if not a.dist:
            print('COULD NOT RUN: --dist DIR is required')
            return 2
        return check(a.dist, a.build, a.root, a.list)
    except (Refused, OSError, ValueError, KeyError) as e:
        print('COULD NOT RUN: %s' % e)
        return 2


if __name__ == '__main__':
    sys.exit(main())
