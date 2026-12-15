# SPDX-License-Identifier: MIT
"""M15 tooling F-SMOKE-1 (test-artifact identity): python tests/test_m15_smokeimg.py   (desk test: no 86Box, no build, no hardware)
tools/smoke.py used to pick PB686 images with sorted(glob('ATLAS286-PB686-CANDIDATE-NOT-BURNED-*.BIN')) and then the first name containing COMBINED, so a leftover
'...COMBINED-FALLBACK-M15-NO-A1.BIN' (sorts before '...COMBINED.BIN') was booted for a FULL smoke. smoke.select_images() now names the files exactly and checks the manifest.
Driven both ways on a temp dir that holds the FULL set, a planted fallback set beside it, and manifests written here (derived from the bytes, not typed):
  GOOD   the FULL names are chosen with the fallback beside them; a requested -DM15_NO_A1 build chooses ITS fallback names with the FULL set beside it; path + sha256 recorded
  OLD    the old glob + first-COMBINED rule picks the fallback on the same directory (the miss this closes)
  RED    missing image; only a fallback present; missing manifest; image changed under its manifest; manifest lists other files; manifest defs differ from the requested; manifest names a test knob"""
import sys, json, hashlib, pathlib, tempfile, importlib.util
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
spec = importlib.util.spec_from_file_location('smoke', ROOT / 'tools' / 'smoke.py'); smoke = importlib.util.module_from_spec(spec); spec.loader.exec_module(smoke)
import relcheck
tally = {'PASS': 0, 'FAIL': 0}
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:300])

CFGS = {b: json.loads((ROOT / 'boards' / b / 'board.json').read_text()) for b in ('pb686', '86box-neat')}      # the real board files: the names are derived, never typed
def plant(d, cfg, bdefs, tag, manifest=True, **man_over):
    """write the image set a build with `bdefs` would write (bytes derived from `tag`) and its manifest; returns {name: bytes}"""
    names = [relcheck.output_name(n, bdefs) for n in [cfg['output']] + ([cfg['even_name'], cfg['odd_name']] if cfg.get('split_even_odd') else [])]
    data = {n: hashlib.sha256((tag + n).encode()).digest() * 8 for n in names}
    for n, x in data.items(): (d / n).write_bytes(x)
    if manifest:
        man = {'schema': 1, 'defs': list(bdefs), 'files': [{'name': n, 'size': len(x), 'sha256': hashlib.sha256(x).hexdigest()} for n, x in data.items()]}
        man.update(man_over)
        (d / (pathlib.Path(relcheck.output_name(cfg['output'], bdefs)).stem + '.manifest.json')).write_text(json.dumps(man), encoding='utf-8')
    return data
def fresh():
    return pathlib.Path(tempfile.mkdtemp(prefix='smokeimg-'))

pb = CFGS['pb686']
FB = ['-DM15_NO_A1']
# ---- GOOD: FULL chosen with a fallback set planted beside it
d = fresh(); full = plant(d, pb, [], 'full'); fb = plant(d, pb, FB, 'fb')
files, imgs, probs = smoke.select_images(pb, d, [])
check('GOOD FULL smoke: refusal list empty and exactly the FULL names chosen (combined + even + odd)', probs == [] and sorted(f.name for f in files) == sorted(full) and len(files) == 3, (probs, [f.name for f in files]))
check('GOOD no FALLBACK name is chosen for a FULL smoke, though one sits beside the FULL set', not any('FALLBACK' in f.name for f in files) and any('FALLBACK' in p.name for p in d.iterdir()), [f.name for f in files])
check('GOOD path and sha256 are recorded for each chosen image and equal the file bytes', sorted(imgs) == sorted(full) and all(imgs[n]['sha256'] == hashlib.sha256(full[n]).hexdigest() and pathlib.Path(imgs[n]['path']).read_bytes() == full[n] for n in imgs), imgs)
old = sorted(d.glob('ATLAS286-PB686-CANDIDATE-NOT-BURNED-*.BIN')); old_comb = [f for f in old if 'COMBINED' in f.name]
check('OLD the superseded glob + first-COMBINED rule picks the FALLBACK on this very directory (the miss)', 'FALLBACK' in old_comb[0].name, old_comb[0].name)
files2, imgs2, probs2 = smoke.select_images(pb, d, FB)
check('GOOD a requested -DM15_NO_A1 build chooses ITS fallback names, never the FULL set beside it', probs2 == [] and sorted(f.name for f in files2) == sorted(fb) and all('FALLBACK' in f.name for f in files2), (probs2, [f.name for f in files2]))
dn = fresh(); neat = CFGS['86box-neat']; nfull = plant(dn, neat, [], 'n')
fn, _, pn = smoke.select_images(neat, dn, [])
check('GOOD the single-image board (86box-neat) is chosen by its exact name too', pn == [] and [f.name for f in fn] == list(nfull), (pn, [f.name for f in fn]))

# ---- RED: each must REFUSE (non-empty problems, no files returned)
def red(name, d, cfg, defs, want):
    files, imgs, probs = smoke.select_images(cfg, d, defs)
    check('RED ' + name, files == [] and any(want in p for p in probs), probs)
d = fresh(); full = plant(d, pb, [], 'full'); odd = [n for n in full if 'ODD' in n][0]; (d / odd).unlink()
red('missing image (the ODD half deleted) is refused', d, pb, [], 'missing')
d = fresh(); plant(d, pb, FB, 'fb')
red('only a fallback present: a FULL smoke is refused, the fallback is not substituted', d, pb, [], 'missing')
d = fresh(); full = plant(d, pb, [], 'full'); next(iter(d.glob('*.manifest.json'))).unlink()
red('manifest missing beside the image is refused', d, pb, [], 'manifest')
d = fresh(); full = plant(d, pb, [], 'full'); n0 = sorted(full)[0]; (d / n0).write_bytes(full[n0][:-1] + bytes([full[n0][-1] ^ 1]))
red('image changed under its manifest (sha256 mismatch) is refused', d, pb, [], 'differ from the manifest')
d = fresh(); full = plant(d, pb, [], 'full'); m = next(iter(d.glob('*.manifest.json'))); j = json.loads(m.read_text()); j['files'].pop(); m.write_text(json.dumps(j))
red('manifest that does not list all the expected images is refused', d, pb, [], 'manifest lists')
d = fresh(); plant(d, pb, [], 'full', defs=['-DBUG_SMOKE_DEAD09'])
red('manifest naming a test define the run did not ask for is refused', d, pb, [], 'defs')
d = fresh(); plant(d, pb, [], 'full', test_knobs=['stampmark'])
red('manifest naming a test knob is refused', d, pb, [], 'test knobs')
d = fresh(); plant(d, pb, [], 'full')
red('a FULL manifest does not satisfy a RED smoke that asked for -DNO_F1_KEYPAD (defines must match)', d, pb, ['-DNO_F1_KEYPAD'], 'defs')   # names of a non-M15_NO define are unchanged, so the FULL set is found and the manifest defs decide
src = (ROOT / 'tools' / 'smoke.py').read_text()
check('smoke.py no longer globs for the PB686 images and records images in report.json', "glob('ATLAS286-PB686" not in src and "select_images(cfg" in src and "'images': {m:" in src, '')
print('RESULT %d PASS %d FAIL' % (tally['PASS'], tally['FAIL']))
sys.exit(1 if tally['FAIL'] else 0)
