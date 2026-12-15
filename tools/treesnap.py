# SPDX-License-Identifier: MIT
"""The working tree as a commit (D120 (2), 2026-10-21): the tools that build "this tree" in a clean clone (tools/m16_identity.py, tests/test_m16_identity.py,
tests/test_m12_release.py, tests/test_m12_relfix.py, the premerge working copies of tools/m16_test.py) build snapshot(repo), never plain HEAD, so an uncommitted
edit is built, not skipped.

    python tools/treesnap.py [repo]      prints the sha and whether the tree was dirty

snapshot(repo) -> (sha, dirty).  A clean tree gives HEAD itself.  A dirty tree (tracked changes, staged or not, deletions, and untracked files that .gitignore
does not exclude; results/ is left out: it is data, and the premerge copies reach it through a junction) gives a new commit object whose parent is HEAD, made
with a PRIVATE index file.  It is the `git stash create` idea without its gap (stash create leaves untracked files out).  The real index, the stash list,
HEAD and every ref are untouched; the commit is reachable from no ref, so a later `git gc` may prune it.  Its author and committer dates are HEAD's, so a build of
it carries HEAD's stamp date (a release takes the commit date).  A clone made with `git clone --shared` (or a local clone, which copies the object store)
can check it out by sha."""
import os, pathlib, shutil, subprocess, sys, tempfile

EXCLUDE = ('results',)


def _git(repo, *a, env=None):
    r = subprocess.run(['git', '-c', 'gc.auto=0', *a], cwd=str(repo), capture_output=True, text=True, encoding='utf-8', errors='replace', env=env)
    if r.returncode:
        raise RuntimeError('git %s in %s: %s' % (' '.join(a), repo, (r.stdout + r.stderr).strip()[-300:]))
    return r.stdout.strip()


def dirty(repo):
    spec = ['--', '.'] + [':(exclude)%s' % e for e in EXCLUDE]
    return bool(_git(repo, 'status', '--porcelain', '--untracked-files=all', *spec))


def snapshot(repo):
    repo = pathlib.Path(repo).resolve()
    top = pathlib.Path(_git(repo, 'rev-parse', '--show-toplevel'))
    head = _git(top, 'rev-parse', 'HEAD')
    if not dirty(top):
        return head, False
    real = pathlib.Path(_git(top, 'rev-parse', '--git-path', 'index'))
    if not real.is_absolute():
        real = top / real
    d = tempfile.mkdtemp(prefix='treesnap')
    try:
        idx = pathlib.Path(d) / 'index'
        if real.is_file():
            shutil.copy2(real, idx)              # a copy keeps the stat cache: only changed files are hashed again
        env = dict(os.environ, GIT_INDEX_FILE=str(idx))
        if not real.is_file():
            _git(top, 'read-tree', head, env=env)
        _git(top, 'add', '-A', '--', ':/', *[':(exclude,top)%s' % e for e in EXCLUDE], env=env)
        for e in EXCLUDE:                        # results/ as in HEAD, whatever the real index has staged there
            if _git(top, 'ls-tree', head, '--', e):
                _git(top, 'reset', '-q', head, '--', e, env=env)
        tree = _git(top, 'write-tree', env=env)
        if tree == _git(top, 'rev-parse', head + '^{tree}'):
            return head, False                   # only stat noise (line endings, mode): nothing to build that HEAD does not have
        when = _git(top, 'show', '-s', '--format=%ad|%cd', '--date=raw', head).split('|')
        cenv = dict(os.environ, GIT_AUTHOR_NAME='treesnap', GIT_AUTHOR_EMAIL='treesnap@localhost', GIT_COMMITTER_NAME='treesnap', GIT_COMMITTER_EMAIL='treesnap@localhost',
                    GIT_AUTHOR_DATE=when[0], GIT_COMMITTER_DATE=when[1])
        sha = _git(top, 'commit-tree', tree, '-p', head, '-m', 'treesnap: working tree of %s on %s (uncommitted changes; on no ref)' % (top, head[:7]), env=cenv)
        return sha, True
    finally:
        shutil.rmtree(d, ignore_errors=True)


if __name__ == '__main__':
    sha, was = snapshot(sys.argv[1] if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parent.parent)
    print('%s %s' % (sha, 'dirty: a snapshot commit of the working tree' if was else 'clean: HEAD'))
