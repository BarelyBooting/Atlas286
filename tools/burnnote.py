#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""M15 tooling (D80): the burn-note generator.  python tools/burnnote.py <manifest.json | build dir holding exactly one manifest> [--root REPO]

Prints the identity block a human needs to word a burn request (full paths, commit, sizes, sums, stamp) for ONE finished build, but only for a build that
tools/verify-build.py VERIFIES.  It refuses (exit 1, no note text) anything verify-build refuses, in particular an image built with the tests-only knob ATLAS_STAMP_PLAIN
(or MKBUILD_BUG, or any recorded test_env knob), and a population that is not exactly one manifest.  Exit 0 note written; 1 refused; 2 could-not-run (usage, or a
verify-build check that could not run).  It never burns, never drives a programmer and does not authorise a burn: the words for that are the owner's (D69, D80 B.1)."""
import json, pathlib, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import importlib.util
_spec = importlib.util.spec_from_file_location('verify_build', pathlib.Path(__file__).resolve().parent / 'verify-build.py')
vb = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(vb)


def note(target, root=None):
    """-> (exit code, [lines])"""
    t = pathlib.Path(target)
    ms = sorted(t.glob('*.manifest.json')) if t.is_dir() else [t]
    if len(ms) != 1:
        return 1, ['REFUSED: %d manifests found in %s; a burn note covers exactly one build (an empty population is a refusal, not a pass)' % (len(ms), t)]
    code, lines = vb.verify_target(ms[0], root)
    if code:
        return code, ['REFUSED: verify-build did not verify this build, so no burn note is written.'] + lines
    m = json.loads(ms[0].read_text())
    knobs = sorted((m.get('test_env') or {}))
    if knobs:       # belt and braces: verify-build only names ATLAS_STAMP_PLAIN; any other recorded test knob is not burnable either
        return 1, ['REFUSED: the manifest records test-only knobs %s; such an image is never burnable' % ' '.join(knobs)]
    d = ms[0].parent.resolve()
    out = ['BURN NOTE (identity only; NOT an authorisation to burn)', 'mode: %s   board: %s   version: %s   commit: %s   stamp: %s' % (m['mode'], m['board'], m['version'], m['commit'], m['stamp']),
           'defines: %s' % (' '.join(m['defs']) or '(none)')]
    if m['mode'] == 'fixture':      # UX-T-12: a fixture is also the mode of every legitimate M15_NO_* fallback build, so the note is still written; the maintainer decides what is burned
        out.insert(1, 'WARNING: fixture build (defines: %s). This is a variant image; check the burn request names exactly this variant.' % (' '.join(m['defs']) or 'none'))
    for f in m['files']:
        out.append('%-8s %s   %d bytes   sum16 %s   sha256 %s' % (f['role'], d / f['name'], f['size'], f['sum16'], f['sha256']))
    out.append('verify-build: VERIFIED')
    return 0, out


def main(argv):
    root, args = None, []
    it = iter(argv)
    for a in it:
        if a == '--root': root = next(it, None)
        elif a.startswith('--root='): root = a[7:]
        else: args.append(a)
    if len(args) != 1 or (root is None and '--root' in argv):
        print('usage: python tools/burnnote.py <manifest.json | build dir> [--root REPO]'); return 2
    code, lines = note(args[0], root)
    print('\n'.join(lines))
    return code


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
