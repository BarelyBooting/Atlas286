# SPDX-License-Identifier: MIT
"""M15 SMOKEFIX (evidence tooling on c8c96c1; no ROM build input): python tools/smoke_stagetest.py (also run by: python tools/smoke.py --selftest)   (desk test: no 86Box is started, no build, no hardware)
The defect (smoke lane, 2026-10-16): tools/run-86box.ps1 staged FIXED names, so 'smoke.py --red M15_NO_X' selected the fallback files but 86Box booted the FULL image
(S1 banner rows showed FULL; the staged AMIC206.BIN hashed to FULL 933fbdcc..., not NO-UXP f4ca9318...): every non-banner row would have PASSed while measuring FULL.
Driven both ways:
  A  the rig (tools/run-86box.ps1 -StageOnly, run on a COPY of the rig in a temp tree): stages EXACTLY the given files, records their sha256; REFUSES (exit 3, emulator never
     started) a staged hash that differs from the selection (FULL staged while a fallback is selected; the PB686 halves swapped), a missing file, a wrong file count
     A10: -StockPb is REFUSED (exit 3) and stages nothing (D197, D201); RED A10r: with the refusal removed in a copy of tools/stagerom.ps1 it is not (D250 item 10)
  B  smoke.staged_guard (the real protection, a second measurement made by smoke itself after every row): FULL staged under a fallback selection FAILS, flagged
     STAGED-HASH-MISMATCH; one PB686 half wrong FAILS; a missing staged file FAILS; no selection FAILS; the matching set passes and the hashes are recorded
  C  frozen-image mode (smoke.py --image-dir ... --manifest ...): every frozen variant of the live freeze verifies and its banner comes from the image (stamp text), never HEAD;
     a mismatched sha256 list, an altered image, an unlisted extra image, defines not named by --red, a missing --manifest, a missing board each REFUSE (exit 3)
  D  boot_misses: the FULL banner on screen while a fallback is expected FAILS; no banner expected FAILS; the right banner passes
  E  smoke.bash hands the rig the selection (ATLAS_ROM_FILES / ATLAS_ROM_SHA256) and drops an inherited ATLAS_ROOT
The frozen population is read from <private work folder> (ATLAS_FREEZE overrides); if it is absent those rows are COULD-NOT-RUN, never a pass."""
import os, sys, json, glob, hashlib, pathlib, shutil, subprocess, tempfile, importlib.util, types
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
spec = importlib.util.spec_from_file_location('smoke', ROOT / 'tools' / 'smoke.py'); smoke = importlib.util.module_from_spec(spec); spec.loader.exec_module(smoke)
tally = {'PASS': 0, 'FAIL': 0, 'COULD-NOT-RUN': 0}
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:300])
def cnr(name, why):
    tally['COULD-NOT-RUN'] += 1
    print('COULD-NOT-RUN', name, '|', why)
H = lambda b: hashlib.sha256(b).hexdigest()
TMP = pathlib.Path(tempfile.mkdtemp(prefix='smokestage-'))
FREEZE = pathlib.Path(os.environ.get('ATLAS_FREEZE') or '<set ATLAS_FREEZE: the frozen image set is not published>')
LIST = FREEZE / '_sha256-a.txt'
HAVE_FREEZE = LIST.is_file() and (FREEZE / 'a').is_dir()
CFG = {b: json.loads((ROOT / 'boards' / b / 'board.json').read_text()) for b in ('pb686', '86box-neat')}

# fixture images: the live frozen FULL and a fallback when present (the real case), else bytes derived here
def img(n, tag): return hashlib.sha256((tag + n).encode()).digest() * 2048
if HAVE_FREEZE:
    fb_dirs = sorted(d for d in (FREEZE / 'a').glob('M15-NO*-86box-neat'))
    FULL_NEAT = (FREEZE / 'a' / 'M15-FULL-86box-neat-dev' / 'AMIC206.BIN').read_bytes()
    FB_NEAT = next(fb_dirs[0].glob('*.BIN')).read_bytes() if fb_dirs else img('fb', 'n')
else:
    FULL_NEAT, FB_NEAT = img('full', 'n'), img('fb', 'n')

# ---------------------------------------------------------------------------------------------------- A: the rig, -StageOnly on a copy in a temp tree
PS = shutil.which('powershell')
def rig_tree():
    t = pathlib.Path(tempfile.mkdtemp(prefix='rig-', dir=TMP))
    (t / 'tools').mkdir(); (t / 'roms' / 'video').mkdir(parents=True); (t / 'roms' / 'video' / 'dummy.bin').write_bytes(b'v')
    for f in ('run-86box.ps1', 'stagerom.ps1'): shutil.copy(ROOT / 'tools' / f, t / 'tools' / f)
    for b in CFG: (t / 'boards' / b).mkdir(parents=True); shutil.copy(ROOT / 'boards' / b / 'board.json', t / 'boards' / b / 'board.json')
    return t
def rig(t, args, env_extra=None):
    env = {k: v for k, v in os.environ.items() if k not in ('ATLAS_ROM_FILES', 'ATLAS_ROM_SHA256')}
    env.update(ATLAS_86BOX=str(t / 'no-such-86Box.exe'), ATLAS_86BOX_ROMS=str(t / 'roms'), **(env_extra or {}))      # an emulator that cannot start, even if a guard were missing
    r = subprocess.run([PS, '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(t / 'tools' / 'run-86box.ps1'), '-StageOnly', *args], capture_output=True, text=True, env=env, timeout=120)
    run = t / 'build' / '86box-neat' / 'run'
    sj = run / 'staged.json'
    return r.returncode, r.stdout + r.stderr, run, (json.loads(sj.read_text(encoding='utf-8-sig')) if sj.is_file() else None)
if not PS:
    cnr('A the rig', 'no powershell on PATH')
else:
    t = rig_tree(); src = t / 'sel'; src.mkdir()
    (src / 'FULL.BIN').write_bytes(FULL_NEAT); (src / 'FB.BIN').write_bytes(FB_NEAT)
    rc, out, run, sj = rig(t, ['-Machine', 'ami286'], {'ATLAS_ROM_FILES': str(src / 'FB.BIN'), 'ATLAS_ROM_SHA256': H(FB_NEAT)})
    st = run / 'roms' / 'machines' / 'ami286' / 'AMIC206.BIN'
    check('A1 GOOD (env ATLAS_ROM_FILES/SHA256) the rig stages EXACTLY the selected fallback as AMIC206.BIN, exit 0, staged.json records its sha256 and a match',
          rc == 0 and st.is_file() and st.read_bytes() == FB_NEAT and sj and sj['files'][0]['sha256'] == H(FB_NEAT) and sj['files'][0]['match'] is True and sj['source'] == 'explicit', (rc, out.strip()[-200:]))
    rc, out, run, sj = rig(t, ['-Machine', 'ami286', '-RomFiles', str(src / 'FULL.BIN'), '-RomSha256', H(FB_NEAT)])
    txt = (run / 'run.txt').read_text(errors='replace') if (run / 'run.txt').is_file() else ''
    check('A2 RED a FULL file staged while the fallback is selected: the rig REFUSES (exit 3, run.txt REFUSED STAGED-HASH-MISMATCH) before any emulator start',
          rc == 3 and txt.startswith('REFUSED') and 'STAGED-HASH-MISMATCH' in txt and 'pid=' not in txt, (rc, txt[:200]))
    pb = CFG['pb686']; d = t / 'build' / 'pb686'; d.mkdir(parents=True)
    full = {pb['even_name']: img('e', 'F'), pb['odd_name']: img('o', 'F')}
    import relcheck
    fb = {relcheck.output_name(pb['even_name'], ['-DM15_NO_UXP']): img('e', 'B'), relcheck.output_name(pb['odd_name'], ['-DM15_NO_UXP']): img('o', 'B')}
    for n, x in {**full, **fb}.items(): (d / n).write_bytes(x)
    fe, fo = list(fb)
    rc, out, run, sj = rig(t, ['-Machine', 'pb286', '-RomFiles', f'{d / fe};{d / fo}', '-RomSha256', f'{H(fb[fe])};{H(fb[fo])}'])
    m = run / 'roms' / 'machines' / 'pb286'
    check('A3 GOOD pb286: the selected fallback even half -> LB_V332P.BIN and odd half -> HB_V332P.BIN, with the FULL halves beside them in the same directory',
          rc == 0 and (m / 'LB_V332P.BIN').read_bytes() == fb[fe] and (m / 'HB_V332P.BIN').read_bytes() == fb[fo], (rc, out.strip()[-200:]))
    rc, out, run, sj = rig(t, ['-Machine', 'pb286', '-RomFiles', f'{d / fo};{d / fe}', '-RomSha256', f'{H(fb[fe])};{H(fb[fo])}'])
    check('A4 RED pb286 halves passed in the wrong order: REFUSED (exit 3)', rc == 3 and 'STAGED-HASH-MISMATCH' in out, (rc, out.strip()[-200:]))
    rc, out, run, sj = rig(t, ['-Machine', 'pb286'])
    check('A5 legacy caller (no selection): the EXACT board.json FULL names are staged, never a fallback beside them; source recorded as legacy-exact-name',
          rc == 0 and (m / 'LB_V332P.BIN').read_bytes() == full[pb['even_name']] and (m / 'HB_V332P.BIN').read_bytes() == full[pb['odd_name']] and sj['source'] == 'legacy-exact-name', (rc, out.strip()[-200:]))
    rc, out, run, sj = rig(t, ['-Machine', 'ami286', '-RomFiles', str(src / 'NOPE.BIN')])
    check('A6 RED a selected file that does not exist: REFUSED (exit 3)', rc == 3 and 'does not exist' in out, (rc, out.strip()[-160:]))
    rc, out, run, sj = rig(t, ['-Machine', 'pb286', '-RomFiles', str(d / fe)])
    check('A7 RED pb286 given one file for two halves: REFUSED (exit 3)', rc == 3 and 'stages 2 file(s)' in out, (rc, out.strip()[-160:]))
    # D250 item 10 (the owner's AR-69): the -StockPb refusal (D197, D201: an Atlas tool never stages or runs a vendor BIOS) driven both ways.  No vendor bytes
    # anywhere: the rig copy holds only the fake Atlas halves above, and the refused run must stage nothing at all.
    rc, out, run, sj = rig(t, ['-Machine', 'pb286', '-StockPb'])
    txt = (run / 'run.txt').read_text(errors='replace') if (run / 'run.txt').is_file() else ''
    check('A10 -StockPb: REFUSED (exit 3, run.txt REFUSED naming the vendor-BIOS rule D197) before any emulator start, nothing staged',
          rc == 3 and txt.startswith('REFUSED') and 'vendor BIOS' in txt and 'D197' in txt and 'pid=' not in txt and not (run / 'roms' / 'machines' / 'pb286' / 'LB_V332P.BIN').exists(),
          (rc, txt[:200]))
    t2 = rig_tree(); shutil.copytree(d, t2 / 'build' / 'pb686')
    sp = t2 / 'tools' / 'stagerom.ps1'; s0 = sp.read_text(encoding='utf-8')
    n = s0.count('if ($StockPb) {')
    sp.write_text(s0.replace('if ($StockPb) {', 'if ($false) {'), encoding='utf-8', newline='')
    rc, out, run, sj = rig(t2, ['-Machine', 'pb286', '-StockPb'])
    check('A10r RED the -StockPb refusal removed (stagerom.ps1, a copy): the same call is no longer refused (exit 0, files staged), so the refusal is what refuses',
          n == 1 and rc == 0 and (run / 'roms' / 'machines' / 'pb286' / 'LB_V332P.BIN').is_file(), (n, rc, out.strip()[-200:]))
for f in ('tools/run-86box.ps1', 'tools/c1/run-86box-c1.ps1'):
    s = (ROOT / f).read_text(errors='replace')
    check(f'A8 {f}: no glob staging left (no Get-Item ...\\*U41/U40) and it uses tools/stagerom.ps1', '*U41-LOW-EVEN' not in s and '*U40-HIGH-ODD' not in s and 'Invoke-AtlasRomStage' in s, '')
s = (ROOT / 'tools' / 'e1' / 'e1lib.py').read_text(errors='replace')
check('A9 tools/e1/e1lib.py stages by exact board.json names, not a glob', "glob('*U41" not in s and "glob('*U40" not in s and "bj['even_name']" in s, '')

# ---------------------------------------------------------------------------------------------------- B: smoke.staged_guard
def ctx_with(stage):
    c = types.SimpleNamespace(built={m: {'stage': s} for m, s in stage.items()})
    return c
def run_dir(files, runtxt='pid=1 exited=False'):
    r = pathlib.Path(tempfile.mkdtemp(prefix='run-', dir=TMP))
    for (m, n), x in files.items(): (r / 'roms' / 'machines' / m).mkdir(parents=True, exist_ok=True); (r / 'roms' / 'machines' / m / n).write_bytes(x)
    (r / 'run.txt').write_text(runtxt)
    return r
sel_fb = {'ami286': [{'name': 'AMIC206-FALLBACK-M15-NO-X.BIN', 'path': 'x', 'sha256': H(FB_NEAT)}]}
row = smoke.Row('s1/boot/ami-hd', 's1')
ok = smoke.staged_guard(ctx_with(sel_fb), row, 'ami286', run_dir({('ami286', 'AMIC206.BIN'): FULL_NEAT}))
check('B1 RED the defect itself: FULL staged while the fallback is selected -> FAIL flagged STAGED-HASH-MISMATCH (never PASS), both hashes in the evidence',
      ok is False and row.status == smoke.FAIL and 'STAGED-HASH-MISMATCH' in row.flags and row.info['staged']['AMIC206.BIN']['sha256'] == H(FULL_NEAT), row.detail)
row = smoke.Row('s1/boot/ami-hd', 's1')
ok = smoke.staged_guard(ctx_with(sel_fb), row, 'ami286', run_dir({('ami286', 'AMIC206.BIN'): FB_NEAT}))
check('B2 GOOD the selected fallback staged -> guard passes, row untouched, staged sha256 recorded', ok is True and row.status == smoke.NOTRUN and row.info['staged']['AMIC206.BIN']['sha256'] == H(FB_NEAT), row.info.get('staged'))
e, o, fo_ = img('e', 'B'), img('o', 'B'), img('o', 'F')
sel_pb = {'pb286': [{'name': 'E', 'path': 'e', 'sha256': H(e)}, {'name': 'O', 'path': 'o', 'sha256': H(o)}]}
row = smoke.Row('s1/boot/pb-hd', 's1')
ok = smoke.staged_guard(ctx_with(sel_pb), row, 'pb286', run_dir({('pb286', 'LB_V332P.BIN'): e, ('pb286', 'HB_V332P.BIN'): fo_}))
check('B3 RED pb286: even half right, odd half FULL -> FAIL', ok is False and row.status == smoke.FAIL and 'HB_V332P.BIN' in row.detail, row.detail)
row = smoke.Row('s1/boot/pb-hd', 's1')
ok = smoke.staged_guard(ctx_with(sel_pb), row, 'pb286', run_dir({('pb286', 'LB_V332P.BIN'): e, ('pb286', 'HB_V332P.BIN'): o}))
check('B4 GOOD pb286 both halves match -> passes', ok is True, row.info.get('staged'))
row = smoke.Row('s1/boot/ami-hd', 's1')
ok = smoke.staged_guard(ctx_with(sel_fb), row, 'ami286', run_dir({}))
check('B5 RED nothing staged (file missing) -> FAIL', ok is False and row.status == smoke.FAIL and 'MISSING' in row.detail, row.detail)
row = smoke.Row('s1/boot/ami-hd', 's1')
ok = smoke.staged_guard(ctx_with({}), row, 'ami286', run_dir({('ami286', 'AMIC206.BIN'): FB_NEAT}))
check('B6 RED no selected image to compare with -> FAIL (an absent comparison is never a pass)', ok is False and row.status == smoke.FAIL, row.detail)
row = smoke.Row('s1/boot/ami-hd', 's1')
ok = smoke.staged_guard(ctx_with(sel_fb), row, 'ami286', run_dir({('ami286', 'AMIC206.BIN'): FB_NEAT}, 'REFUSED: STAGED-HASH-MISMATCH: x'))
check('B7 RED the rig reported a refusal -> FAIL', ok is False and row.status == smoke.FAIL and 'refused' in row.detail, row.detail)

# ---------------------------------------------------------------------------------------------------- C: frozen-image mode through the real CLI (S1 build rows only: no emulator)
def cli(args, tag):
    out = TMP / ('cli-' + tag)
    r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'smoke.py'), '--only', r'^s1/build/', '--out-dir', str(out), *args], cwd=ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace')
    rep = None
    for p in out.glob('*/report.json'): rep = json.loads(p.read_text(encoding='utf-8'))
    rows = {x['id']: x for x in rep['rows']} if rep else {}
    return r.returncode, r.stdout + r.stderr, rows
def fdirs(tag):
    sfx = '-dev' if tag == 'FULL' else ''
    return [str(FREEZE / 'a' / f'M15-{tag}-pb686{sfx}'), str(FREEZE / 'a' / f'M15-{tag}-86box-neat{sfx}')]
if not HAVE_FREEZE:
    cnr('C frozen-image mode on the live freeze', f'{LIST} not found')
else:
    tags = sorted({p.name[len('M15-'):-len('-pb686')] for p in (FREEZE / 'a').glob('M15-NO*-pb686')})
    check('C0 the live freeze has a non-empty fallback population (derived, not typed)', len(tags) > 0, tags)
    bad = []
    for tg in tags:
        man = json.loads(next((FREEZE / 'a' / f'M15-{tg}-pb686').glob('*.manifest.json')).read_text())
        red = ','.join(x[2:] for x in man['defs'])
        rc, out, rows = cli(['--red', red, '--manifest', str(LIST), *sum([['--image-dir', x] for x in fdirs(tg)], [])], tg)
        ok = rc == 2 and all(rows.get(f's1/build/{m}', {}).get('status') == 'PASS' for m in ('ami286', 'pb286'))
        bn = {m: rows.get(f's1/build/{m}', {}).get('info', {}).get('banner') for m in ('ami286', 'pb286')}
        lst = smoke.read_sha256_list(LIST)
        stg = {m: rows.get(f's1/build/{m}', {}).get('info', {}).get('stage', []) for m in ('ami286', 'pb286')}
        same = all(lst.get(pathlib.Path(s['path']).parent.name + '/' + s['name']) == s['sha256'] for m in stg for s in stg[m]) and all(stg.values())
        if not (ok and same and all(b and b.endswith(man['stamp'] + ')') or (b and b.endswith(man['stamp'])) for b in bn.values()) and all(red.replace('M15_', '') in b for b in bn.values())):
            bad.append((tg, rc, bn, out.strip()[-200:]))
    check(f'C1 GOOD every frozen fallback variant ({len(tags)}) verifies against the list, is not rebuilt, and its banner is read from the image (its stamp, e.g. "c8c96c1 NO_UXP"); staged hashes equal the list', not bad, bad[:2])
    rc, out, rows = cli(['--manifest', str(LIST), *sum([['--image-dir', x] for x in fdirs('FULL')], [])], 'full')
    bn = rows.get('s1/build/ami286', {}).get('info', {}).get('banner') or ''
    check('C2 GOOD FULL works the same way (--image-dir M15-FULL-<board>-dev): verified, banner from the image has no switch', rc == 2 and all(rows[f's1/build/{m}']['status'] == 'PASS' for m in ('ami286', 'pb286')) and bn.endswith('c8c96c1)'), (rc, bn))
    # RED: a mismatched sha256 list (one hash of the selected variant altered)
    tg = tags[0]; red = ','.join(x[2:] for x in json.loads(next((FREEZE / 'a' / f'M15-{tg}-pb686').glob('*.manifest.json')).read_text())['defs'])
    lines = LIST.read_text().splitlines(); i = next(k for k, l in enumerate(lines) if f'M15-{tg}-86box-neat/' in l)
    h0 = lines[i][:64]; lines[i] = ('0' if h0[0] != '0' else '1') + lines[i][1:]
    bad_list = TMP / 'bad-list.txt'; bad_list.write_text('\n'.join(lines) + '\n')
    rc, out, rows = cli(['--red', red, '--manifest', str(bad_list), *sum([['--image-dir', x] for x in fdirs(tg)], [])], 'badlist')
    check('C3 RED a mismatched sha256 list is REFUSED (exit 3) for that board, and nothing boots', rc == 3 and rows['s1/build/ami286']['status'] == 'REFUSED' and 'not the frozen one' in rows['s1/build/ami286']['detail'], (rc, rows.get('s1/build/ami286', {}).get('detail', '')[:200]))
    # RED: an altered image under the true list (temp copy keeps the directory name)
    cp = TMP / 'alt' / f'M15-{tg}-86box-neat'; shutil.copytree(FREEZE / 'a' / f'M15-{tg}-86box-neat', cp)
    b = next(cp.glob('*.BIN')); x = bytearray(b.read_bytes()); x[100] ^= 1; b.write_bytes(bytes(x))
    rc, out, rows = cli(['--red', red, '--manifest', str(LIST), '--image-dir', fdirs(tg)[0], '--image-dir', str(cp)], 'alt')
    check('C4 RED an image altered after the freeze is REFUSED (exit 3)', rc == 3 and rows['s1/build/ami286']['status'] == 'REFUSED', (rc, rows.get('s1/build/ami286', {}).get('detail', '')[:200]))
    cp2 = TMP / 'extra' / f'M15-{tg}-86box-neat'; shutil.copytree(FREEZE / 'a' / f'M15-{tg}-86box-neat', cp2); (cp2 / 'AMIC206.BIN').write_bytes(FULL_NEAT)
    rc, out, rows = cli(['--red', red, '--manifest', str(LIST), '--image-dir', fdirs(tg)[0], '--image-dir', str(cp2)], 'extra')
    check('C5 RED a FULL AMIC206.BIN planted beside the frozen fallback (not in the list for that directory) is REFUSED', rc == 3 and 'images on disk' in rows['s1/build/ami286']['detail'], (rc, rows.get('s1/build/ami286', {}).get('detail', '')[:200]))
    rc, out, rows = cli(['--manifest', str(LIST), *sum([['--image-dir', x] for x in fdirs(tg)], [])], 'nored')
    check('C6 RED fallback images without the matching --red are REFUSED (defines are named, never inferred)', rc == 3 and all(rows[f's1/build/{m}']['status'] == 'REFUSED' for m in ('ami286', 'pb286')), (rc, rows.get('s1/build/pb286', {}).get('detail', '')[:200]))
    rc, out, rows = cli(['--red', red, *sum([['--image-dir', x] for x in fdirs(tg)], [])], 'noman')
    check('C7 RED --image-dir without --manifest is REFUSED (exit 3) before any row', rc == 3 and 'go together' in out, (rc, out.strip()[-160:]))
    rc, out, rows = cli(['--red', red, '--manifest', str(LIST), '--image-dir', fdirs(tg)[0]], 'oneboard')
    check('C8 RED only one board given: the other board is REFUSED', rc == 3 and rows['s1/build/ami286']['status'] == 'REFUSED' and rows['s1/build/pb286']['status'] == 'PASS', (rc, rows.get('s1/build/ami286', {}).get('detail', '')[:160]))

# ---------------------------------------------------------------------------------------------------- D: the banner a boot row expects
FB_B = 'Atlas 286 (universal) M15 (2026-10-15 c8c96c1 NO_UXP)'; FULL_B = 'Atlas 286 (universal) M15 (2026-10-15 c8c96c1)'
scr = lambda b: [b, '', 'Starting MS-DOS...', '', 'C:\\>']
check('D1 RED the FULL banner on screen while the fallback is expected -> FAIL (banner missing)', any('banner' in x for x in smoke.boot_misses(scr(FULL_B), FB_B, 'dos')), smoke.boot_misses(scr(FULL_B), FB_B, 'dos'))
check('D2 RED a fallback banner on screen while FULL is expected -> FAIL', any('banner' in x for x in smoke.boot_misses(scr(FB_B), FULL_B, 'dos')), '')
check('D3 RED no expected banner (None) never matches', any('banner' in x for x in smoke.boot_misses(scr(FB_B), None, 'dos')), '')
check('D4 GOOD the expected fallback banner and the DOS prompt -> nothing missing', smoke.boot_misses(scr(FB_B), FB_B, 'dos') == [], smoke.boot_misses(scr(FB_B), FB_B, 'dos'))

# ---------------------------------------------------------------------------------------------------- E: smoke.bash passes the selection to the rig
bsh = smoke.find_bash()
if not bsh:
    cnr('E smoke.bash env', 'no Git bash')
else:
    sc = TMP / 'env.sh'; sc.write_text('echo "FILES=$ATLAS_ROM_FILES"; echo "SHA=$ATLAS_ROM_SHA256"; echo "ROOT=${ATLAS_ROOT:-unset}"\n')
    c = types.SimpleNamespace(bash=bsh, built={'pb286': {'stage': [{'name': 'E', 'path': 'C:/x/E.BIN', 'sha256': 'aa'}, {'name': 'O', 'path': 'C:/x/O.BIN', 'sha256': 'bb'}]}}, run_dir=TMP / 'erun')
    c.log_path = lambda name: smoke.Ctx.log_path(c, name)
    os.environ['ATLAS_ROOT'] = 'C:/some/other/tree'
    rc, out = smoke.bash(c, smoke.Row('s1/x', 's1'), [sc.as_posix(), 'pb286'], 60)
    os.environ.pop('ATLAS_ROOT', None)
    check('E1 smoke.bash hands the rig EXACTLY the selection (even;odd and their sha256) and drops an inherited ATLAS_ROOT', 'FILES=C:/x/E.BIN;C:/x/O.BIN' in out and 'SHA=aa;bb' in out and 'ROOT=unset' in out, out.strip())
shutil.rmtree(TMP, ignore_errors=True)
print('RESULT %d PASS %d FAIL %d COULD-NOT-RUN' % (tally['PASS'], tally['FAIL'], tally['COULD-NOT-RUN']))
sys.exit(1 if tally['FAIL'] else 0)
