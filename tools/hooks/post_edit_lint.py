#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""Claude Code PostToolUse hook (D121 T1-3): after an Edit/Write/MultiEdit of an .asm or .inc file under src/ or boards/, assemble the affected board(s) from
the working tree and run tools/romlint.py on the image.  Reads the hook JSON on stdin (tool_input.file_path).

    exit 0  not an .asm/.inc file under src/ or boards/ of an Atlas tree (returns at once, nothing imported), or romlint PASS
    exit 2  romlint FAIL, or the board does not assemble: the report goes to stderr, which Claude Code shows to Claude
    exit 1  romlint could not run for another reason (no NASM, no Capstone): a notice on stderr, not fed back as an error

The tree is the one that holds the edited file (the nearest parent with tools/romlint.py and boards/), so one script serves every worktree.
A file under boards/<b>/ lints board <b>; a file under src/ lints every board.  The build runs in a private copy (romlint --working); the tree's build/ is
not touched."""
import json, sys


def main(stdin_text):
    try:
        data = json.loads(stdin_text or '{}')
    except ValueError:
        return 0
    ti = data.get('tool_input') or {}
    path = ti.get('file_path') or ti.get('path') or ''
    if not path.lower().endswith(('.asm', '.inc')):
        return 0
    import pathlib
    p = pathlib.Path(path)
    if not p.is_absolute() and data.get('cwd'):
        p = pathlib.Path(data['cwd']) / p
    p = p.resolve()
    root = next((d for d in p.parents if (d / 'tools' / 'romlint.py').is_file() and (d / 'boards').is_dir()), None)
    if root is None:
        return 0
    rel = p.relative_to(root).parts
    if not rel or rel[0] not in ('src', 'boards'):
        return 0
    sys.path.insert(0, str(root / 'tools'))
    import romlint
    boards = [rel[1]] if rel[0] == 'boards' and len(rel) > 2 and rel[1] in romlint.boards_of(root) else None
    lines = []
    rc, _ = romlint.run(root, boards, working=True, log=lines.append)
    if rc == 0:
        return 0
    head = 'romlint (PostToolUse, %s): %s' % (p.relative_to(root).as_posix(), {1: 'FAIL: non-286 bytes in the image', 2: 'COULD-NOT-RUN'}.get(rc, rc))
    sys.stderr.write(head + '\n' + '\n'.join(l for l in lines if not l.startswith('NOTE ')) + '\n')
    if rc == 1 or any('build ' in l and 'failed' in l for l in lines):
        return 2
    return 1


if __name__ == '__main__':
    sys.exit(main(sys.stdin.read()))
