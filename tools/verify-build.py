#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""M12 (D46): independent verifier of a finished build.

    python tools/verify-build.py <manifest.json | build dir> [--root REPO | --root=REPO]

Exit contract (callers such as the bench kit rely on it): 0 VERIFIED (every manifest found verifies); 1 REFUSED (any refusal, no manifest found: an empty population is a
refusal, not a pass; nonexistent --root); 2 COULD-NOT-RUN (usage error, unknown argument, or a check that could not run, e.g. git unavailable for the commit/date re-check of a
release: never a silent skip; a refusal outranks a could-not-run).  Importable: verify_target(path, root=None) -> (code, [output lines]).
Nothing is trusted: the stamp, the CMOS default byte (def_tab + def_rel tables and the `mov si, def_rel` sites) and the help text are RE-DERIVED from the image
bytes (tools/relcheck.py) and compared with the mode the manifest claims, with the file names, and with the manifest's own numbers.  The stamp's commit must be exactly 7 hex
characters (D249), or `nogit` in a build that is not a release.
A release must have: a banner with the version and nothing else, clean tree, no switches, release CMOS defaults applied (ROM monitor Off), help text stating Off,
file names without version or commit (D426), and a manifest that says release and names the full commit, which must exist here.  The banner of a release does not
name its commit, so the manifest is the only record of it: rebuild from that commit to prove it.  A development build must have none of these.  A fixture build (ATLAS_NASM_DEFS) is
only checked for self-consistency of the files and is reported as FIXTURE, never as a deliverable.
This verifies; it does not authorise burning or releasing anything."""
import json, pathlib, re, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import relcheck


NASMENV_REFUSAL = 'built with NASMENV'      # D132: the one problem line tools/build.py's own final verify filters for an exempted release (every other layer still judges it)

def sum_problems(b):
    """M14 (T6R): the whole-image property every board has: the byte sum is 0 mod 256 (recomputed here, independently of tools/build.py)"""
    return ['whole image byte sum is %d mod 256, not 0' % (sum(b) % 256)] if sum(b) % 256 else []


def pb686_problems(b):
    """M14 (T6R): every property tools/build.py's PB686 lane balance claims, recomputed from the bytes with no shared code: whole image, the two linear halves (the POST sums 8000h-FFFFh),
    the even and the odd lane (the two chips), and each lane per half (the four quadrants).  A corruption that keeps the whole-image sum but moves bytes between quadrants fails here."""
    p = sum_problems(b)
    if len(b) != 0x10000: return p + ['image is %d bytes, a PB686 lane image is 65536' % len(b)]
    for nm, part in (('low half 0000-7FFF', b[:0x8000]), ('high half 8000-FFFF', b[0x8000:]), ('even lane (U41)', b[0::2]), ('odd lane (U40)', b[1::2])):
        if sum(part) % 256: p.append('%s byte sum is %d mod 256, not 0' % (nm, sum(part) % 256))
    for lo in (0, 0x8000):
        for lane in (0, 1):
            q = b[lo + lane:lo + 0x8000:2]
            if sum(q) % 256: p.append('%s lane, half %04X-%04X byte sum is %d mod 256, not 0' % ('odd' if lane else 'even', lo, lo + 0x7FFF, sum(q) % 256))
    return p


def verify(mpath, root, cnr=None):
    """-> list of problems (empty = verified); checks that could not run are appended to the list `cnr` when given"""
    p = []
    cnr = [] if cnr is None else cnr
    try:
        m = json.loads(pathlib.Path(mpath).read_text())
    except Exception as e:
        return ['manifest unreadable: %s' % e]
    for k in ('schema', 'mode', 'board', 'version', 'stamp', 'commit', 'clean', 'defs', 'files', 'monitor_default', 'help_default'):
        if k not in m:
            p.append('manifest lacks "%s"' % k)
    if p:
        return p
    mode = m['mode']
    if mode not in ('development', 'release', 'fixture'):
        return ['unknown mode %r' % mode]
    d = pathlib.Path(mpath).parent
    names = [f['name'] for f in m['files']]
    imgs = {}
    for f in m['files']:
        fp = d / f['name']
        if not fp.is_file():
            p.append('file %s listed in the manifest does not exist' % f['name']); continue
        b = fp.read_bytes()
        imgs[f['role']] = b
        if len(b) != f['size']: p.append('%s: size %d != manifest %d' % (f['name'], len(b), f['size']))
        if '%04X' % relcheck.sum16(b) != f['sum16']: p.append('%s: 16-bit sum %04X != manifest %s' % (f['name'], relcheck.sum16(b), f['sum16']))
        if relcheck.sha256(b) != f['sha256']: p.append('%s: sha256 differs from the manifest' % f['name'])
    if 'combined' not in imgs:
        return p + ['no combined image listed or present']
    comb = imgs['combined']
    p += sum_problems(comb)
    bj = pathlib.Path(root) / 'boards' / str(m['board']) / 'board.json'
    balance, bj_err = None, None
    try:
        balance = json.loads(bj.read_text()).get('balance')
    except Exception as e:
        bj_err = e
    chips = 'even' in imgs and 'odd' in imgs       # a build that split the image into the two chip files is a lane-balanced build whatever the board file says (or if the board file is not there)
    if balance == 'lanes' or chips:
        p += [x for x in pb686_problems(comb) if x not in p]      # M14 (T6R): the PB686 sums are recomputed, not read from the manifest
    elif bj_err is not None:
        cnr.append('board config %s unreadable (%s) and no chip files listed: the lane sums could not be checked' % (bj, bj_err))
    if 'even' in imgs and 'odd' in imgs:
        re_ = bytearray(len(comb)); re_[0::2] = imgs['even']; re_[1::2] = imgs['odd']
        if bytes(re_) != comb: p.append('even/odd halves do not re-form the combined image')
    try:
        dd = relcheck.derive(comb, m['board'], root, m.get('defs') or [])
    except relcheck.Refused as e:
        return p + ['cannot derive from the image bytes: %s' % e]
    p += relcheck.image_problems(dd, mode)
    st = dd['stamp']
    if st['text'] != m['stamp']: p.append('stamp in the image %r != manifest stamp %r' % (st['text'], m['stamp']))
    if m.get('date') != st['date']: p.append('manifest date %s != stamp date %s' % (m.get('date'), st['date']))
    if m.get('bios_date') != dd['bios_date']: p.append('manifest BIOS date %s != image F000:FFF5 %r' % (m.get('bios_date'), dd['bios_date']))
    if mode == 'release':      # F4: a release names a real commit that exists in the repo it is verified against; the date re-check never silently skips
        import subprocess
        if not re.fullmatch(r'[0-9a-f]{7,}', str(m['commit'])):
            p.append('release manifest commit %r is not a git commit (`nogit` marks a build made outside git: never a release)' % m['commit'])
        else:
            try:
                g = subprocess.run(['git', 'show', '-s', '--format=%cs', (m.get('commit_full') or m['commit']) + '^{commit}'], cwd=root, capture_output=True, text=True)
                top = subprocess.run(['git', 'rev-parse', '--git-dir'], cwd=root, capture_output=True, text=True)
            except (OSError, subprocess.SubprocessError) as e:
                g = top = None; cnr.append('git is unavailable (%s): the release commit/date re-check could not run' % e)
            if top is not None and top.returncode != 0:
                cnr.append('root %s is not a git repository: the release commit/date re-check could not run' % root)
            elif g is not None and g.returncode != 0:
                p.append('release commit %s is not present in the repository at %s (a release must be verifiable against its own commit)' % (m['commit'], root))
            elif g is not None and m.get('date_source') == 'commit' and g.stdout.strip() != m.get('date'):
                p.append('manifest says the date comes from the commit but commit %s is dated %s, not %s' % (m['commit'], g.stdout.strip(), m.get('date')))
    if mode == 'release' and m.get('date_source') not in ('commit', 'ATLAS_BUILD_DATE'): p.append('release date source is %r: a release takes its date from the commit or ATLAS_BUILD_DATE, never the clock' % m.get('date_source'))
    full = str(m.get('commit_full') or '')
    if mode == 'release' and (not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', full) or full[:relcheck.STAMP_WIDTH] != m['commit']): p.append('release manifest: the full commit %r does not go with %r' % (full, m['commit']))
    if (st['commit'] or mode != 'release') and st['commit'].rstrip('+') != m['commit']: p.append('commit in the stamp %s != manifest %s' % (st['commit'], m['commit']))
    sc = st['commit'].rstrip('+')      # D249 (the owner's AR-67, 2026-10-30): the stamp's commit is exactly the first 7 characters of the full hash (D248), so any other width is refused here too; `nogit` is the development marker, refused for a release above
    if (sc or mode != 'release') and sc != 'nogit' and not re.fullmatch(r'[0-9a-f]{%d}' % relcheck.STAMP_WIDTH, sc):
        p.append('stamp %r: its commit %r is %d characters, not exactly %d hex characters (the first %d of the full hash, D248)' % (st['text'], st['commit'], len(sc), relcheck.STAMP_WIDTH, relcheck.STAMP_WIDTH))
    if st['version'] != m['version']: p.append('version in the stamp %s != manifest %s' % (st['version'], m['version']))
    if dd['monitor'] != m['monitor_default']: p.append('ROM monitor default from the image CMOS tables is %s, manifest says %s' % (dd['monitor'], m['monitor_default']))
    if dd['help'] != m['help_default']: p.append('help text in the image states %s, manifest says %s' % (dd['help'], m['help_default']))
    # M15 tooling (D80): ATLAS_STAMP_PLAIN is a tests-only knob that strips the define names from the banner; an image built with it is never burnable.  Two independent detections:
    # (1) the manifest records every test-only knob that was set (test_env); (2) the banner must name every switch the manifest's own defines imply (a manifest that lost test_env is still caught)
    if 'ATLAS_STAMP_PLAIN' in (m.get('test_env') or {}):
        p.append('built with the tests-only knob ATLAS_STAMP_PLAIN (manifest test_env): its banner names no switch, so the image cannot be told from another build: never burnable')
    try:
        want = relcheck.stamp_tokens(m.get('defs') or [])
    except relcheck.Refused as e:
        want = []; p.append('manifest defines are ambiguous: %s' % e)
    miss = [t for t in want if t not in st['tokens']]
    if miss:
        p.append('banner omits the define names the manifest lists (%s missing from %r): the signature of an ATLAS_STAMP_PLAIN image, or a manifest that does not describe this image' % (' '.join(miss), st['text']))
    if m.get('nasmenv') or m.get('nasmenv_testmode'):      # D124-F1 / D132: an artefact built under NASMENV (the mutscore / m16_identity exemption) is never a release
        p.append(NASMENV_REFUSAL + ' %r under ATLAS_NASMENV_TESTMODE (manifest nasmenv): NASM read options outside the pinned build inputs: never a release (D124-F1)' % m.get('nasmenv'))
    testart = bool(m.get('test_knobs'))
    if testart: p.append('test-only artefact: the manifest records test-only knobs %s (MKBUILD_TESTMODE build, a fixture): never a release' % m['test_knobs'])      # a test-mode build (fixture): judged by the release rules under its own TESTONLY- names, and refused as a deliverable
    p += relcheck.name_problems(names + [pathlib.Path(mpath).name], mode, st, m['commit'], prefix=relcheck.TEST_PREFIX if testart else None)      # D52: name / stamp / manifest identities, both directions
    if mode == 'release':
        if m['clean'] is not True: p.append('release manifest says the tree was not clean')
        if m['defs']: p.append('release manifest lists defines %s' % m['defs'])
    elif mode == 'development':
        if m['defs']: p.append('development manifest lists defines %s' % m['defs'])
        for n in names:
            if 'RELEASE' in n.upper(): p.append('development file name %s says RELEASE' % n)
    return p


USAGE = 'usage: python tools/verify-build.py <manifest.json | build dir> [--root REPO | --root=REPO]'
EXIT_CONTRACT = ('Exit: 0 VERIFIED (every manifest found verifies); 1 REFUSED (a manifest failed a check, nothing found, or --root is not an Atlas tree); '
                 '2 COULD-NOT-RUN (usage error, or a check that could not run, for example git unavailable for a release). A refusal outranks a could-not-run. '
                 'This verifies; it does not authorise a burn or a release.')


def wants_help(argv):
    """UX-T-09: -h / --help anywhere except as the path after --root"""
    skip = False
    for x in argv:
        if skip: skip = False; continue
        if x == '--root': skip = True; continue
        if x in ('-h', '--help'): return True
    return False


def parse_args(argv):
    """-> (target, root) or raises ValueError; both `--root PATH` and `--root=PATH`, any slash style; unknown arguments are an error"""
    root, pos, i = None, [], 0
    while i < len(argv):
        x = argv[i]
        if x == '--root':
            if i + 1 >= len(argv): raise ValueError('--root needs a path')
            root = argv[i + 1]; i += 2; continue
        if x.startswith('--root='):
            root = x[len('--root='):]
        elif x.startswith('-') and x != '-':
            raise ValueError('unknown argument %s' % x)
        else:
            pos.append(x)
        i += 1
    if len(pos) != 1: raise ValueError('expected exactly one manifest or directory, got %d' % len(pos))
    return pos[0], root


def verify_target(target, root=None):
    """-> (exit code 0/1/2, [output lines]); the importable form of the command line"""
    out, root = [], (relcheck.ROOT if root in (None, '') else pathlib.Path(root))
    if not root.is_dir():
        return 1, ['REFUSED: --root %s does not exist or is not a directory' % root, 'RESULT: REFUSED (nothing was verified)']
    miss = [f for f in ('src/core/cmos.asm', 'src/setup/help.txt', 'src/setup/setup.asm') if not (root / f).is_file()]
    if miss:       # the image is re-derived against the sources of the tree it is verified in (tools/relcheck.py): a root that is not an Atlas tree cannot verify anything
        return 1, ['REFUSED: --root %s is not an Atlas 286 source tree (missing %s)' % (root, ', '.join(miss)), 'RESULT: REFUSED (nothing was verified)']
    out.append('root: %s' % root)
    t = pathlib.Path(target)
    if not t.exists():
        return 1, out + ['REFUSED: %s does not exist' % t, 'RESULT: REFUSED (nothing was verified)']
    ms = sorted(t.glob('*.manifest.json')) + sorted((t / 'release').glob('*.manifest.json')) if t.is_dir() else [t]
    if not ms:
        return 1, out + ['REFUSED: no *.manifest.json in %s (an empty population is a refusal, not a pass)' % t, 'RESULT: REFUSED (no manifest found)']
    bad = cnr_any = 0
    for mp in ms:
        cnr = []
        pr = verify(mp, root, cnr)
        try:
            mode = json.loads(mp.read_text()).get('mode')
        except Exception:
            mode = '?'
        if pr:
            bad += 1
            out.append('REFUSED %s (claims %s):' % (mp.name, mode)); out += ['  - ' + x for x in pr]
        if cnr:
            cnr_any += 1
            out.append('COULD-NOT-RUN %s (claims %s):' % (mp.name, mode)); out += ['  - ' + x for x in cnr]
        if not pr and not cnr:
            out.append('VERIFIED %s: %s%s' % (mp.name, str(mode).upper(), ' (self-consistent only. This is a variant, not the default M15 candidate. Burn it only when the authorised request explicitly names this variant and its expected SHA-256)' if mode == 'fixture' else ''))
    n = len(ms)
    if bad: out.append('RESULT: REFUSED (%d of %d manifest%s refused)' % (bad, n, '' if n == 1 else 's'))
    elif cnr_any: out.append('RESULT: COULD-NOT-RUN (%d of %d manifest%s had a check that could not run)' % (cnr_any, n, '' if n == 1 else 's'))
    else: out.append('RESULT: VERIFIED (%d manifest%s)' % (n, '' if n == 1 else 's'))
    return (1 if bad else 2 if cnr_any else 0), out


def main(argv):
    if wants_help(argv):
        print(USAGE); print(EXIT_CONTRACT); return 0
    try:
        target, root = parse_args(argv)
    except ValueError as e:
        print(e); print(USAGE); return 2
    code, lines = verify_target(target, root)
    print(chr(10).join(lines))
    return code


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
