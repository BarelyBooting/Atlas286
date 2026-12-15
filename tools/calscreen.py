#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""Make the calibration screenshot for tools/smoke_screen.py (D202, the owner's AR-32).
   python tools/calscreen.py OUT.png [--seconds 12]
Builds a TEST-ONLY 86box-neat image with -DCAL_SCREEN in a scratch export of this tree (the tree's own build/ is not touched), runs it in 86Box with
tools/run-86box.ps1 of that export (VGA, the same window as every smoke run), and copies the screenshot to OUT.png.  Then checks it with
smoke_screen.calibrate(): a screenshot that is not the exact calibration layout is refused (exit 1) and OUT.png is removed.
The screenshot is 86Box's rendering of a payload's font: keep it OUTSIDE the tree (build/ or scratch); smoke_screen learns from it in memory only.
Use it as:  set ATLAS_CAL_PNG=<OUT.png>   for smoke.py, tools/c1/judge.py and the E1 screen checks.  86Box missing: COULD-NOT-RUN (exit 2)."""
import os, pathlib, shutil, subprocess, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import toolpaths, smoke_screen


def main(argv):
    if not argv or argv[0].startswith('-'):
        print(__doc__); return 2
    out = pathlib.Path(argv[0]).resolve()
    secs = int(argv[argv.index('--seconds') + 1]) if '--seconds' in argv else 12
    if ROOT in out.parents and 'build' not in out.relative_to(ROOT).parts[:1]:
        print('REFUSED: %s is inside the tree outside build/; the calibration screenshot stays out of the tree' % out); return 1
    emu = pathlib.Path(toolpaths.emu86()) if hasattr(toolpaths, 'emu86') else None
    if emu is None or not emu.is_file():
        print('COULD-NOT-RUN: 86Box not found (%s)' % emu); return 2
    tmp = pathlib.Path(tempfile.mkdtemp(prefix='calscr'))
    try:
        subprocess.run('git archive HEAD | tar -x -C "%s"' % tmp.as_posix(), shell=True, cwd=ROOT, check=True)
        for sub in ('src', 'boards', 'tools'):          # the working tree's sources, as land.py's G measurement does
            shutil.rmtree(tmp / sub, ignore_errors=True)
            shutil.copytree(ROOT / sub, tmp / sub, ignore=shutil.ignore_patterns('__pycache__'))
        env = dict(os.environ, ATLAS_NASM_DEFS='-DCAL_SCREEN')
        r = subprocess.run([sys.executable, 'tools/build.py', 'boards/86box-neat'], cwd=tmp, env=env, capture_output=True, text=True)
        if r.returncode:
            print('FAIL: the -DCAL_SCREEN build failed:', (r.stdout + r.stderr)[-400:]); return 1
        img = tmp / 'build' / '86box-neat' / 'AMIC206.BIN'
        r = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(tmp / 'tools' / 'run-86box.ps1'),
                            '-Seconds', str(secs), '-RomFiles', str(img)], cwd=tmp, capture_output=True, text=True)
        shot = tmp / 'build' / '86box-neat' / 'run' / 'shot.png'
        if not shot.is_file():
            print('COULD-NOT-RUN: no screenshot (%s)' % (r.stdout + r.stderr)[-300:]); return 2
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(shot, out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    try:
        cal = smoke_screen.calibrate(str(out))
    except smoke_screen.CalibrationRefused as e:
        out.unlink()
        print('FAIL: the screenshot is not the calibration layout:', e); return 1
    hx = lambda L: ' '.join('%02Xh' % x for x in L) or 'none'
    print('OK: %s is a calibration screen (%d readable shapes, cell %dx%d, origin %s; blank codes: %s; ambiguous: %s)'
          % (out, sum(v is not None for v in cal.shapes.values()), cal.cell[0], cal.cell[1], cal.origin, hx(cal.blank_codes), hx(cal.ambiguous)))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
