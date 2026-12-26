# SPDX-License-Identifier: MIT
"""M15 STAMP (review M-5 and m-10; D70 class 1: tools and tests, no ROM source).  python tests/test_m15_stamp.py
tools/build.py now (1) names every -DM15_NO_* (written NO_x), -DBUG_* and every other -DM15_* define in the banner, (2) writes a fallback build (any -DM15_NO_*) under its own file names
`<stem>-FALLBACK-M15-NO-<groups><suffix>`, never the FULL names, (3) gives a fallback the FULL build's date (its manifest for the same commit, else the commit date; ATLAS_BUILD_DATE wins), (4) runs the
consistency guard on a fallback even in fixture mode, and (5) refuses a banner of 80 or more characters in EVERY mode.  (Corrected 2026-10-21: tools/build.py has carried `VERSION = "M15"` since the M15 release; superseded text: "The `VERSION = "M15"` stamp commit itself comes at
phase 8 and is not done here.")
Every check is driven both ways: the good build must pass the checker, and a build made with an MKBUILD_BUG=<name> switch (a deliberately wrong step, listed in tools/build.py) must make the checker
FAIL.  Builds go to build\\pb686\\ of this tree (fast, about 0.3 s each); the FULL image is rebuilt first with a pinned date.  Exit 1 on a failed good check or an uncaught RED."""
import sys, os, json, pathlib, subprocess, hashlib, time, collections, datetime
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import relcheck
BOARD = 'pb686'
CFG = json.loads((ROOT / 'boards' / BOARD / 'board.json').read_text())
BD = ROOT / 'build' / CFG['name']
FULL_NAME = CFG['output']
D0 = '2026-03-04'            # the FULL build's pinned date (never today, never the commit date, so a fallback that takes either is caught)
tally = collections.Counter()
def good(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', (str(msg)[:400] if (not ok or len(str(msg)) < 100) else '(detail omitted on PASS)'))
def red(name, problems, needle=''):
    ok = bool(problems) and any(needle in p for p in problems)
    tally['RED-CAUGHT' if ok else 'RED-MISSED'] += 1
    print('PASS RED' if ok else 'FAIL RED', name, '|', (problems[0] if problems else 'NO PROBLEM REPORTED')[:300])

def build(defs=(), env=None, bug=''):
    """run tools/build.py boards/pb686; -> dict(rc, out, files={name: bytes} of every file the build wrote (mtime after the start), manifest=dict or None, banner=dict or None)"""
    e = dict(os.environ)
    for k in ('ATLAS_NASM_DEFS', 'ATLAS_BUILD_DATE', 'MKBUILD_BUG', 'ATLAS_STAMP_PLAIN'): e.pop(k, None)
    if defs: e['ATLAS_NASM_DEFS'] = ' '.join(defs)
    if bug: e['MKBUILD_BUG'] = bug
    e.update(env or {})
    t0 = time.time_ns()
    r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'build.py'), 'boards/' + BOARD], env=e, capture_output=True, text=True, cwd=ROOT)
    files = {p.name: p.read_bytes() for p in BD.glob('*.BIN') if p.stat().st_mtime_ns >= t0}
    man = None
    for p in BD.glob('*.manifest.json'):
        if p.stat().st_mtime_ns >= t0: man = json.loads(p.read_text())
    img = next((b for n, b in files.items() if 'COMBINED' in n), None)
    banner = relcheck.stamp_of(img) if img else None
    return dict(rc=r.returncode, out=r.stdout + r.stderr, files=files, manifest=man, banner=banner, defs=tuple(defs))
def clean_fallbacks():
    for p in BD.glob('*FALLBACK*'): p.unlink()

# ---- the checkers (pure functions over build results; each is driven good and bad below)
def named_problems(b, want_tokens):
    """the banner names exactly the expected switches"""
    got = b['banner']['tokens'] if b['banner'] else None
    return [] if got == want_tokens else ['banner tokens %s, wanted %s' % (got, want_tokens)]
def distinct_problems(builds):
    """no two builds share a file name or a banner"""
    p, names, banners = [], collections.defaultdict(list), collections.defaultdict(list)
    for tag, b in builds:
        for n in b['files']: names[n].append(tag)
        if b['banner']: banners[b['banner']['text']].append(tag)
    p += ['file name %s written by both %s' % (n, ' and '.join(t)) for n, t in names.items() if len(t) > 1]
    p += ['banner %r shared by %s' % (n, ' and '.join(t)) for n, t in banners.items() if len(t) > 1]
    return p
def date_problems(fb, want):
    got = fb['banner']['date'] if fb['banner'] else None
    return [] if got == want else ['fallback banner date %s, the FULL build date is %s' % (got, want)]

# ---- ST0: the pure naming and token functions
T = relcheck.stamp_tokens
good('ST0a tokens: NO_, BUG_ and every M15_ define are named, M15_NO_x is written NO_x, other defines are not (-DSYMMAP, -DATLAS_EXT_PROBE, -DM14_E1_FIX=0)',
     T(['-DSYMMAP', '-DM15_NO_A1', '-DBUG_M15_B3_NOARM', '-DM15_SPD_UNBOUNDED', '-DNO_G_SPIN', '-DATLAS_EXT_PROBE', '-DM14_E1_FIX=0']) == ['NO_A1', 'BUG_M15_B3_NOARM', 'M15_SPD_UNBOUNDED', 'NO_G_SPIN'], T(['-DM15_NO_A1', '-DBUG_M15_B3_NOARM']))
try: relcheck.stamp_tokens(['-DM15_NO_A1', '-DNO_A1']); dup = False
except relcheck.Refused: dup = True
good('ST0b two defines that would give one banner token (-DM15_NO_A1 and -DNO_A1) are refused', dup)
OUT = relcheck.output_name
good('ST0c file names: FULL unchanged; a fallback gets -FALLBACK-<tag>; the define order does not matter; two different fallbacks differ; a RED on a fallback differs from the plain fallback',
     OUT(FULL_NAME, ['-DSYMMAP']) == FULL_NAME and OUT(FULL_NAME, ['-DBUG_X']) == FULL_NAME
     and OUT(FULL_NAME, ['-DM15_NO_A1', '-DM15_NO_B3']) == OUT(FULL_NAME, ['-DM15_NO_B3', '-DM15_NO_A1']) != FULL_NAME
     and len({OUT(FULL_NAME, d) for d in ([], ['-DM15_NO_A1'], ['-DM15_NO_B3'], ['-DM15_NO_A1', '-DM15_NO_B3'], ['-DM15_NO_A1', '-DM15_NO_B3', '-DBUG_KBC_NOCARRY'])}) == 5,
     OUT(FULL_NAME, ['-DM15_NO_A1', '-DM15_NO_B3', '-DBUG_KBC_NOCARRY']))

# ---- ST1: FULL, then three fallbacks, built for real
clean_fallbacks()
full = build(env={'ATLAS_BUILD_DATE': D0})
good('ST1a FULL build (pinned %s) succeeds, banner names no switch, writes the unchanged FULL file names' % D0, full['rc'] == 0 and not named_problems(full, []) and FULL_NAME in full['files'] and full['banner']['date'] == D0, full['out'][-200:])
full_hash = hashlib.sha256(full['files'][FULL_NAME]).hexdigest()
A = build(['-DM15_NO_A1']); B = build(['-DM15_NO_B3']); C = build(['-DM15_NO_A1', '-DM15_NO_B3'])
good('ST1b the three fallbacks build and each banner names its dropped groups (NO_A1 / NO_B3 / NO_A1 NO_B3; tokens read back from the image bytes: relcheck.stamp_of)',
     all(x['rc'] == 0 for x in (A, B, C)) and not named_problems(A, ['NO_A1']) and not named_problems(B, ['NO_B3']) and not named_problems(C, ['NO_A1', 'NO_B3']), [x['banner']['text'] if x['banner'] else x['out'][-120:] for x in (A, B, C)])
good('ST1c every fallback file (combined, even, odd, manifest) carries -FALLBACK-<tag>, none carries a FULL name, and the FULL image is byte-identical after the fallbacks were built (sha256 %s)' % full_hash[:12],
     all(n.count('-FALLBACK-M15-NO-') == 1 for x in (A, B, C) for n in x['files']) and all(len(x['files']) == 3 for x in (A, B, C))
     and hashlib.sha256((BD / FULL_NAME).read_bytes()).hexdigest() == full_hash and all(m.count('FALLBACK') == 1 for x in (A, B, C) for m in [f['name'] for f in x['manifest']['files']]),
     sorted(C['files']))
good('ST1d (good direction of the distinctness checker) FULL, A, B and C share no file name and no banner', not distinct_problems([('FULL', full), ('A', A), ('B', B), ('C', C)]), distinct_problems([('FULL', full), ('A', A), ('B', B), ('C', C)]))
good('ST1e a fallback built with NO ATLAS_BUILD_DATE takes the FULL build date %s (source recorded as full-manifest); an explicit ATLAS_BUILD_DATE still wins' % D0,
     not date_problems(A, D0) and A['manifest']['date_source'] == 'full-manifest' and build(['-DM15_NO_A1'], env={'ATLAS_BUILD_DATE': '2026-05-06'})['banner']['date'] == '2026-05-06', A['manifest']['date_source'])
# ---- ST2 REDs: each wrong step is a build made with MKBUILD_BUG, and the checker must fail on it
red('ST2a RED fbtokens: two fallbacks whose banners omit the dropped group share one banner', distinct_problems([('A', build(['-DM15_NO_A1'], bug='fbtokens')), ('B', build(['-DM15_NO_B3'], bug='fbtokens'))]), 'banner')
rb = build(['-DM15_NO_A1'], bug='fbtokens')
red('ST2b RED fbtokens: the banner of that fallback does not name NO_A1', named_problems(rb, ['NO_A1']), 'banner tokens')
r1 = build(['-DM15_NO_A1'], bug='fbname'); r2 = build(['-DM15_NO_B3'], bug='fbname')
red('ST2c RED fbname: two fallbacks written under the FULL file names share a name (and so overwrite the FULL image)', distinct_problems([('A', r1), ('B', r2)]), 'file name')
good('ST2c-ctl control for ST2c: that RED really did write the FULL names (so the checker was not looking at nothing)', FULL_NAME in r1['files'] and FULL_NAME in r2['files'], sorted(r1['files']))
rd = build(['-DM15_NO_A1'], bug='fbdate')
red('ST2d RED fbdate: a fallback that takes today instead of the FULL date %s' % D0, date_problems(rd, D0), 'FULL build date')
clean_fallbacks()
# ---- ST3: the consistency guard on a fixture-mode fallback.  MKBUILD_BUG=datelit makes the BIOS date at F000:FFF5 keep a typed literal, inconsistent with the stamp date D0
g_bad = build(['-DM15_NO_A1'], env={'ATLAS_BUILD_DATE': D0}, bug='datelit')
good('ST3a the guard REFUSES a fallback whose BIOS date disagrees with its stamp (exit code %d, no fallback file written: %s)' % (g_bad['rc'], sorted(g_bad['files'])), g_bad['rc'] != 0 and not g_bad['files'] and 'BIOS date' in g_bad['out'], g_bad['out'][-250:])
g_off = build(['-DM15_NO_A1'], env={'ATLAS_BUILD_DATE': D0}, bug='datelit,fbguard')
good('ST3b the SAME build with the guard switched off (fbguard = the pre-STAMP behaviour: a fixture fallback skipped the guard) is accepted: the guard is what stops ST3a', g_off['rc'] == 0 and bool(g_off['files']), g_off['out'][-200:])
clean_fallbacks()
g_fix = build(['-DBUG_M15_B3_NOARM'], env={'ATLAS_BUILD_DATE': D0}, bug='datelit')
good('ST3c control: a non-fallback fixture (-DBUG_M15_B3_NOARM, not a fallback) is still not put under the guard (unchanged behaviour, so the guard was extended to fallbacks only)', g_fix['rc'] == 0, g_fix['out'][-200:])
# ---- ST4: the 79-column banner check in every mode
LONG = ['-DNO_G_SPIN', '-DM15_NO_A1', '-DM15_NO_B3', '-DBUG_M15_B3_NOARM', '-DBUG_M15_B3_SWAP']
b_long = build(LONG, env={'ATLAS_BUILD_DATE': D0})
good('ST4a a fixture build whose banner would be over 79 characters is refused (exit %d: %s)' % (b_long['rc'], b_long['out'].strip()[:90]), b_long['rc'] != 0 and 'allows 79' in b_long['out'] and not b_long['files'], b_long['out'][-250:])
b_long2 = build(LONG, env={'ATLAS_BUILD_DATE': D0}, bug='banner79')
good('ST4b the same build with the check off (banner79) is accepted, and its banner really is over 79 characters: the check is what stops it', b_long2['rc'] == 0 and b_long2['banner'] and b_long2['banner']['banner_len'] > 79, b_long2['banner']['banner_len'] if b_long2['banner'] else b_long2['out'][-200:])
clean_fallbacks()
real = ['-DM15_NO_A1', '-DM15_NO_B3', '-DBUG_KBC_NOCARRY']        # the longest fallback the A1 / B3 suites build (the N2 RED)
b_real = build(real, env={'ATLAS_BUILD_DATE': D0})
good('ST4c the longest fallback in use today (%s) still fits: banner %d characters' % (' '.join(real), b_real['banner']['banner_len'] if b_real['banner'] else -1), b_real['rc'] == 0 and b_real['banner']['banner_len'] <= 79, b_real['out'][-200:])
clean_fallbacks()
# ---- ST5: ATLAS_STAMP_PLAIN (tests only): the byte-identity compares build a fallback whose banner names no switch; its FILE name is still distinct
pl = build(['-DM15_NO_A1', '-DM15_NO_B3'], env={'ATLAS_BUILD_DATE': D0, 'ATLAS_STAMP_PLAIN': '1'})
good('ST5 ATLAS_STAMP_PLAIN=1: banner tokens empty (so the image can equal an unstamped baseline), file name still -FALLBACK- (never the FULL name), manifest mode fixture',
     pl['rc'] == 0 and pl['banner']['tokens'] == [] and FULL_NAME not in pl['files'] and all('FALLBACK' in n for n in pl['files']) and pl['manifest']['mode'] == 'fixture', pl['out'][-200:])
clean_fallbacks()
# ---- ST6: release still refuses what it refused (a define in a release build)
rr = subprocess.run([sys.executable, str(ROOT / 'tools' / 'build.py'), 'boards/' + BOARD, '--release'], env=dict(os.environ, ATLAS_NASM_DEFS='-DM15_NO_A1'), capture_output=True, text=True, cwd=ROOT)
good('ST6 --release with -DM15_NO_A1 is refused (a release takes no defines), nothing written', rr.returncode != 0 and 'define -DM15_NO_A1' in (rr.stdout + rr.stderr), (rr.stdout + rr.stderr)[-200:])
# ---- ST7 (M18, gap audit SV-19, bench SV-19 to SV-21, D176): the BIOS date at F000:FFF5 is never 01/10/84, the original IBM AT date (MS-DOS installs an INT 13h patch for it)
def fff5(b): return (next((v for n, v in b['files'].items() if 'COMBINED' in n), b'') or b'')[0xFFF5:0xFFFD]
ibm = build(env={'ATLAS_BUILD_DATE': '1984-01-10'})
good('ST7a ATLAS_BUILD_DATE=1984-01-10 (BIOS date 01/10/84, the IBM AT original) is refused, nothing written (exit %d: %s)' % (ibm['rc'], ibm['out'].strip()[-90:]), ibm['rc'] != 0 and '01/10/84' in ibm['out'] and not ibm['files'], ibm['out'][-250:])
nxt = build(env={'ATLAS_BUILD_DATE': '1984-01-11'})
good('ST7b control: 1984-01-11 is accepted and F000:FFF5 reads 01/11/84 (the refusal is of the one date, not of 1984)', nxt['rc'] == 0 and fff5(nxt) == b'01/11/84', (fff5(nxt), nxt['out'][-200:]))
ibm2 = build(env={'ATLAS_BUILD_DATE': '1984-01-10'}, bug='ibmdate')
good('ST7c the same build with the check off (ibmdate) is accepted and F000:FFF5 really is 01/10/84: the check is what stops it', ibm2['rc'] == 0 and fff5(ibm2) == b'01/10/84', (fff5(ibm2), ibm2['out'][-200:]))
# leave the build directory as a plain FULL build of today (no pinned date in what a later suite finds)
build()
print('PASS %(PASS)d FAIL %(FAIL)d RED-CAUGHT %(RED-CAUGHT)d RED-MISSED %(RED-MISSED)d' % tally)
sys.exit(1 if tally['FAIL'] or tally['RED-MISSED'] else 0)
