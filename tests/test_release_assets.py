# SPDX-License-Identifier: MIT
"""Release asset check, driven both ways: python tests/test_release_assets.py

tools/release_assets.py holds the files of a release to exactly the boards named in .github/release-boards.txt. Here a private clone of HEAD builds every
board of the tree as a release (tools/build.py --release, tools/verify-build.py), a dist folder is collected for the released boards the way
.github/workflows/release.yml collects it, and the checker is run on it and on named fixtures of it:
  G   dist as collected: exit 0
  R1  leak: the release files and manifest of a board that is NOT released copied in (what one more `cp build/<board>/release/*` line would do): exit 1,
      the board named
  R2  leak-renamed: only that board's combined image, under another name: exit 1, the board still named (by content)
  R3  missing: one image of a released board removed: exit 1
  R4  altered: one byte of a released image changed: exit 1
  R5  stale-sums: an unlisted extra file, and a wrong hash in SHA256SUMS: exit 1
  R6  the list: an empty list, and a list naming a board that is not in the tree: exit 2 (could not run, never a pass)
  C   control: the R1 dist passes when the list given names that board too, so R1 fails because of the list and nothing else
  W   .github/workflows/release.yml builds as a release, and copies from build/, exactly the listed boards; RED: the same text with one more board
      in the build step, and with one more board in the copy step, is caught. CI: .github/workflows/ci.yml builds every board of the tree.
When every board of the tree is released, R1, R2 and C run on a list without the last board, so the leak check is always driven.
Nothing here publishes or reads a published release: it checks files on disk. Exit 1 on a FAIL or RED-MISSED; exit 2 if it could not run."""
import sys, os, json, hashlib, pathlib, subprocess, tempfile, collections, shutil
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import m16_identity as m
import release_assets as ra

tally = collections.Counter()


def good(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:500], flush=True)


def red(name, ok, msg=''):
    tally['RED-CAUGHT' if ok else 'RED-MISSED'] += 1
    print('PASS RED' if ok else 'FAIL RED', name, '|', str(msg)[:500], flush=True)


def tool(clone, *args):
    if '--list' not in args:      # this tree's list (the clone is HEAD's)
        args = args + ('--list', ROOT / ra.LIST)
    r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'release_assets.py'), '--root', str(clone), '--build', str(clone / 'build'), *[str(a) for a in args]], capture_output=True, text=True, cwd=str(ROOT))
    return r.returncode, r.stdout + r.stderr


def tail(out, n=3):
    return ' / '.join(out.strip().splitlines()[-n:])


def write_sums(d):
    names = sorted(p.name for p in d.iterdir() if p.name != 'SHA256SUMS')
    (d / 'SHA256SUMS').write_text(''.join('%s  %s\n' % (hashlib.sha256((d / n).read_bytes()).hexdigest(), n) for n in names), newline='\n')


def copy_dist(src, name):
    d = work / name
    shutil.copytree(src, d)
    return d


try:
    rel = ra.released(ROOT)
except ra.Refused as e:
    print('COULD-NOT-RUN', e); sys.exit(2)
boards = ra.tree_boards(ROOT)
unrel = [b for b in boards if b not in rel]
if not pathlib.Path(m.toolpaths.nasm()).is_file():
    print('COULD-NOT-RUN NASM not found at %s' % m.toolpaths.nasm()); sys.exit(2)
work = pathlib.Path(tempfile.mkdtemp(prefix='rela', dir=os.environ.get('M16_WORK') or None))
try:
    hsha = m._git(ROOT, 'rev-parse', '--verify', 'HEAD^{commit}')
    clone = work / 'clone'
    m._git(work, 'clone', '-q', '--no-hardlinks', '-n', str(ROOT), str(clone))
    m._git(clone, 'checkout', '-q', '--detach', hsha)
    names = {}
    for b in boards:
        r = subprocess.run([sys.executable, str(clone / 'tools' / 'build.py'), 'boards/' + b, '--release'], cwd=str(clone), capture_output=True, text=True, env=m._env([]), timeout=m.BUILD_TIMEOUT)
        cfg = json.loads((clone / 'boards' / b / 'board.json').read_text())
        v = subprocess.run([sys.executable, str(clone / 'tools' / 'verify-build.py'), 'build/' + cfg['name']], cwd=str(clone), capture_output=True, text=True, env=m._env([]), timeout=m.BUILD_TIMEOUT) if not r.returncode else None
        if r.returncode or v.returncode:
            print('COULD-NOT-RUN the release build of %s at HEAD %s failed or did not verify: %s' % (b, hsha[:7], ((r.stdout + r.stderr) if r.returncode else (v.stdout + v.stderr)).strip()[-300:])); sys.exit(2)
        names[b] = cfg['name']
    print('INFO HEAD %s: release builds made and VERIFIED in a private clone for %s; released: %s; not released: %s' % (hsha[:7], ', '.join(boards), ', '.join(rel), ', '.join(unrel) or 'none'))

    def collect(d, bs):
        d.mkdir()
        for b in bs:      # as release.yml: cp build/<b>/release/*.BIN build/<b>/release/*.manifest.json dist/
            for p in sorted((clone / 'build' / names[b] / 'release').glob('*')):
                if p.name.endswith('.BIN') or p.name.endswith('.manifest.json'):
                    shutil.copy2(p, d / p.name)
        m._git(clone, 'archive', '--format=tar', '--prefix=atlas286-src/', '-o', str(d / 'ATLAS286-SOURCE.tar'), 'HEAD')
        write_sums(d)
        return d

    dist = collect(work / 'dist', rel)
    code, out = tool(clone, '--dist', dist)
    nfiles = len([p for p in dist.iterdir()])
    good('G fixture dist-as-collected (%d files for %s): exit 0, EXACT' % (nfiles, ', '.join(rel)), code == 0 and 'RESULT: EXACT' in out, 'exit %d %s' % (code, tail(out, 1)))

    # the leak fixtures need a board that is not released. When every board of the tree is, the last of the list stands in: these fixtures then use a list and a
    # dist without it (2026-12-27, the NEAT board was the last unreleased one)
    U, frel = (unrel[0], rel) if unrel else (rel[-1], rel[:-1])
    flist = work / 'list-fixture.txt'
    flist.write_text('\n'.join(frel) + '\n')
    fdist = dist if unrel else collect(work / 'dist-fixture', frel)
    if not unrel:
        code, out = tool(clone, '--dist', fdist, '--list', flist)
        good('G2 every board is released: a list and a dist without %s: exit 0, EXACT' % U, code == 0 and 'RESULT: EXACT' in out, 'exit %d %s' % (code, tail(out, 1)))
    ufiles = sorted(p for p in (clone / 'build' / names[U] / 'release').glob('*') if p.name.endswith('.BIN') or p.name.endswith('.manifest.json'))
    d = copy_dist(fdist, 'dist-leak')
    for p in ufiles:
        shutil.copy2(p, d / p.name)
    write_sums(d)
    code, out = tool(clone, '--dist', d, '--list', flist)
    red('R1 fixture leak (the %d release files of %s copied in, checksums regenerated): exit 1, every one named as a file of the UNRELEASED board' % (len(ufiles), U),
        code == 1 and out.count('UNRELEASED board %s' % U) == len(ufiles), 'exit %d %s' % (code, tail(out, 2)))
    lst = work / 'list-with-unreleased.txt'
    lst.write_text('\n'.join(frel + [U]) + '\n')
    code, out = tool(clone, '--dist', d, '--list', lst)
    good('C control: the same dist is EXACT when the list given names %s too (the list is what R1 failed on)' % U, code == 0 and 'RESULT: EXACT' in out, 'exit %d %s' % (code, tail(out, 1)))
    d = copy_dist(fdist, 'dist-leak-renamed')
    comb = max((p for p in ufiles if p.suffix == '.BIN'), key=lambda p: p.stat().st_size)      # the board's whole image: COMBINED.BIN of a pair, or the one file of a single-ROM board
    shutil.copy2(comb, d / 'EXTRA-IMAGE.BIN')
    write_sums(d)
    code, out = tool(clone, '--dist', d, '--list', flist)
    red('R2 fixture leak-renamed (%s\'s combined image as EXTRA-IMAGE.BIN): exit 1, named by its content' % U, code == 1 and ('UNRELEASED board %s' % U) in out, 'exit %d %s' % (code, tail(out, 2)))

    victim = sorted(p.name for p in dist.iterdir() if p.name.endswith('.BIN'))[-1]
    d = copy_dist(dist, 'dist-missing')
    (d / victim).unlink()
    write_sums(d)
    code, out = tool(clone, '--dist', d)
    red('R3 fixture missing (%s removed): exit 1' % victim, code == 1 and 'FAIL missing: ' + victim in out, 'exit %d %s' % (code, tail(out, 2)))

    d = copy_dist(dist, 'dist-altered')
    b = bytearray((d / victim).read_bytes()); b[len(b) // 2] ^= 0x01; (d / victim).write_bytes(bytes(b))
    write_sums(d)
    code, out = tool(clone, '--dist', d)
    red('R4 fixture altered (one byte of %s): exit 1' % victim, code == 1 and 'FAIL altered: ' + victim in out, 'exit %d %s' % (code, tail(out, 2)))

    d = copy_dist(dist, 'dist-extra')
    (d / 'NOTES.txt').write_text('an extra file\n')
    code, out = tool(clone, '--dist', d)
    red('R5 fixture stale-sums (an extra file nothing lists): exit 1, as an unexpected file and as missing from SHA256SUMS', code == 1 and 'not a release asset: NOTES.txt' in out and 'SHA256SUMS does not list NOTES.txt' in out,
        'exit %d %s' % (code, tail(out, 3)))
    d = copy_dist(dist, 'dist-badsum')
    s = (d / 'SHA256SUMS').read_text().splitlines()
    s[0] = ('0' if s[0][0] != '0' else '1') + s[0][1:]
    (d / 'SHA256SUMS').write_text('\n'.join(s) + '\n', newline='\n')
    code, out = tool(clone, '--dist', d)
    red('R5 fixture stale-sums (one wrong hash in SHA256SUMS): exit 1', code == 1 and 'SHA256SUMS has the wrong hash' in out, 'exit %d %s' % (code, tail(out, 2)))

    empty = work / 'list-empty.txt'; empty.write_text('# nothing\n')
    code, out = tool(clone, '--dist', dist, '--list', empty)
    red('R6 fixture empty list: exit 2, could not run', code == 2 and 'COULD NOT RUN' in out, 'exit %d %s' % (code, tail(out, 1)))
    ghost = work / 'list-ghost.txt'; ghost.write_text('\n'.join(rel + ['no-such-board']) + '\n')
    code, out = tool(clone, '--dist', dist, '--list', ghost)
    red('R6 fixture a list naming a board that is not in the tree: exit 2, could not run', code == 2 and 'no-such-board' in out, 'exit %d %s' % (code, tail(out, 1)))

    # W: the workflows against the list (text only)
    wf = (ROOT / '.github' / 'workflows' / 'release.yml').read_text(encoding='utf-8')
    built, copied = ra.workflow_boards(wf)
    good('W release.yml builds --release exactly the listed boards and copies build files of exactly the listed boards', built == set(rel) == copied, 'built %s copied %s listed %s' % (sorted(built), sorted(copied), rel))
    extra = unrel[0] if unrel else 'another-board'
    line_b = next(l for l in wf.splitlines() if 'tools/build.py' in l and '--release' in l)
    line_c = next(l for l in wf.splitlines() if l.strip().startswith('cp build/'))
    import re
    b2, c2 = ra.workflow_boards(wf.replace(line_b, line_b + '\n' + re.sub(r'boards/[A-Za-z0-9._-]+', 'boards/' + extra, line_b), 1))
    red('W the same workflow text with one more board (%s) in the build step is caught' % extra, b2 == set(rel) | {extra} and c2 == set(rel), sorted(b2))
    b3, c3 = ra.workflow_boards(wf.replace(line_c, line_c + '\n' + re.sub(r'build/[A-Za-z0-9._-]+/', 'build/%s/' % extra, line_c), 1))
    red('W the same workflow text with one more board (%s) in the copy step is caught' % extra, c3 == set(rel) | {extra} and b3 == set(rel), sorted(c3))
    ci = (ROOT / '.github' / 'workflows' / 'ci.yml').read_text(encoding='utf-8')
    cb, _ = ra.workflow_boards(ci)
    loop = 'release_assets.py --unreleased' in ci
    good('W ci.yml builds every board of the tree as a release build (the released ones by name, the rest through `release_assets.py --unreleased`)',
         set(rel) <= cb and (loop or cb >= set(boards)), 'named in ci.yml: %s; loop over the unreleased boards: %s; tree: %s' % (sorted(cb), loop, boards))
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
