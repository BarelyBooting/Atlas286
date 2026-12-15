# SPDX-License-Identifier: MIT
"""M15 tooling task 5 (D80: the symbols.map skew; D70 class 1: tools and tests, no ROM source).  python tests/test_m15_symmap.py
FINDING (MEASURED, see docs/M15-TOOLING.md section 5): build/<board>/symbols.map is written by the assembler's `[map symbols ...]` directive ONLY in a -DSYMMAP build, at a fixed path, and tools/build.py
never refreshed or removed it.  Every later build WITHOUT -DSYMMAP (a plain candidate, a fallback, a release) left the old file behind next to its own, different listing.txt and image.  The test suites
build RED variants with -DSYMMAP -DATLAS_EXT_PROBE -DBUG_*, so the map that survived into the M14 smoke tree described a RED variant, not the burned image.  The map's own format is fine: both columns
(Real, Virtual) are equal for every symbol and every value is an offset into F000, so `4B94` (nmi_scan, low half) and `EA63` (chipset_init, high half) are the same kind of number.
FIX (tools/build.py): a build without -DSYMMAP removes build/<board>/symbols.map as it commits, so a map on disk always belongs to the last build and that build was a -DSYMMAP one; a reader of a
missing map gets could-not-run, never wrong addresses.
Checks, both ways, on the live pb686 board (builds are run one after another here, in this tree):
  M1 SYMMAP build: the map exists and agrees with the SAME build's listing.txt (every symbol the two share; at least 100 shared: an empty comparison is a refusal)
  M2 SYMMAP -DM15_NO_A1 build then a PLAIN build: the map must NOT survive (RED on the unfixed build.py: it survives and disagrees with the listing on hundreds of symbols)
  M5/M6 (M15 tools11) a good SYMMAP build, then a FAILING plain / SYMMAP build: no listing.txt or symbols.map is left; RED with MKBUILD_BUG=stalegen both survive and the check FAILs
  M3 the cross-check function itself fails on a deliberately stale map (the M2 situation reconstructed by copying a map of one build next to the listing of another)
  M4 a plain build leaves no map and a following SYMMAP build writes a fresh one that agrees again
"""
import sys, os, re, shutil, subprocess, pathlib, tempfile, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests')); sys.path.insert(0, str(ROOT / 'tools'))
import test_m15_entries as E
BD = ROOT / 'build' / 'pb686'
tally = collections.Counter()
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:300])

def build(defs, bug=None):
    env = dict(os.environ, ATLAS_BUILD_DATE='2026-03-04')
    env.pop('ATLAS_NASM_DEFS', None); env.pop('MKBUILD_BUG', None)
    if defs: env['ATLAS_NASM_DEFS'] = defs
    if bug: env['MKBUILD_BUG'] = bug
    r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'build.py'), 'boards/pb686'], env=env, capture_output=True, text=True, cwd=ROOT)
    return r.returncode == 0, r.stdout[-200:] + r.stderr[-200:]

def map_symbols(path):
    t = pathlib.Path(path).read_text(errors='replace')
    if '---- Section .text' not in t: return {}
    out = {}
    for l in t.split('---- Section .text')[1].splitlines():
        m = re.match(r'\s*([0-9A-F]+)\s+([0-9A-F]+)\s+(\S+)$', l)
        if m: out[m.group(3)] = (int(m.group(1), 16), int(m.group(2), 16))
    return out

def cross(map_path, lst_path):
    """-> (symbols compared, symbols whose map address is not an address of that label in the listing, real!=virtual count)"""
    ms = map_symbols(map_path)
    L = E.symbols_from_listing(pathlib.Path(lst_path).read_text(encoding='latin1'), list(ms))
    shared = [n for n in ms if n in L]
    return len(shared), sum(1 for n in shared if ms[n][1] not in L[n]), sum(1 for v in ms.values() if v[0] != v[1])

MAP, LST = BD / 'symbols.map', BD / 'listing.txt'
ok, o = build('-DSYMMAP'); check('M1 SYMMAP build succeeds', ok, o)
n, bad, rv = cross(MAP, LST)
check('M1 map agrees with the same build\'s listing (%d shared symbols, %d disagree) and Real == Virtual everywhere (%d differ)' % (n, bad, rv), n >= 100 and bad == 0 and rv == 0, (n, bad, rv))
ok, o = build('-DSYMMAP -DM15_NO_A1'); check('M2 SYMMAP -DM15_NO_A1 build succeeds', ok, o)
saved = tempfile.mkdtemp(prefix='symmap-'); shutil.copy(MAP, saved + '/fallback.map')
ok, o = build(''); check('M2 plain build succeeds', ok, o)
if MAP.exists():
    n, bad, rv = cross(MAP, LST)
    check('M2 after a plain build a map must not survive: it exists and disagrees with the listing on %d of %d shared symbols' % (bad, n), False, (n, bad))
else:
    check('M2 after a plain build no stale symbols.map is left behind', True)
# M3: the cross-check must fail on a stale map (reconstructed by hand, independent of what build.py does)
stale = pathlib.Path(saved) / 'fallback.map'
n, bad, rv = cross(stale, LST)
check('M3 the cross-check FAILS on a map of one build beside the listing of another (%d of %d shared symbols disagree)' % (bad, n), n >= 100 and bad > 0, (n, bad))
# M4: SYMMAP again gives a fresh, agreeing map
ok, o = build('-DSYMMAP'); check('M4 SYMMAP build succeeds', ok, o)
n, bad, rv = cross(MAP, LST)
check('M4 a fresh SYMMAP build agrees again (%d shared, %d disagree)' % (n, bad), n >= 100 and bad == 0, (n, bad))
shutil.rmtree(saved, ignore_errors=True)
# M5-M7 (M15 tools11, stale generated artefacts): after a FAILED build no listing.txt or symbols.map may remain: neither the previous good build's nor the failed build's own.
# Each starts from a good SYMMAP build (map + listing present, so a survivor is observable); the failure is MKBUILD_BUG=inject_asm (NASM ran, the build then fails).
# RED: the same with MKBUILD_BUG=stalegen (build.py's removal off) must leave the files behind, so the check below is what sees them.
def leftover():
    return [p.name for p in (LST, MAP) if p.exists()]
for tag, defs, why in (('M5', '', 'a failing plain build after a good SYMMAP build'), ('M6', '-DSYMMAP', 'a failing SYMMAP build (its own NASM run wrote a map) after a good SYMMAP build')):
    for bug, want in (('inject_asm', []), ('inject_asm,stalegen', ['listing.txt', 'symbols.map'])):
        ok0, o0 = build('-DSYMMAP'); pre = leftover()
        ok1, o1 = build(defs, bug); post = leftover()
        red = 'stalegen' in bug
        check('%s%s %s (%s): the build fails (exit non-zero), previous state %s, left behind %s' % (tag, ' RED' if red else '', why, bug, pre, post),
              ok0 and pre == ['listing.txt', 'symbols.map'] and not ok1 and post == want, o1)
        if not red:
            check('%s the stale-artefact check (leftover() == []) PASSES with the fix on' % tag, leftover() == [], leftover())
        else:
            check('%s RED the stale-artefact check FAILS with the fix off (MKBUILD_BUG=stalegen): stale %s survive' % (tag, post), leftover() != [], leftover())
build('')      # leave the plain FULL build (and no map), as the other suites do
print('PASS %(PASS)d FAIL %(FAIL)d' % tally)
sys.exit(1 if tally['FAIL'] else 0)
