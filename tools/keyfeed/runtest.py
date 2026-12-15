#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""Build a KEYFEED test image, run it in 86Box (tools/run-86box.ps1), keep the screenshot and pull files back off the disk.
  python tools/keyfeed/runtest.py LABEL MACHINE SECONDS SCRIPT.key [--base IMG] [--mem KB] [--run CMD]... [--put D=H]... [--flat ...]
                                  [--get C:PATH]... [--floppy IMG]
Outputs: results/keyfeed/LABEL.png (screen at the end), results/keyfeed/LABEL-KEYFEED.LOG, results/keyfeed/LABEL-<name> for each --get.
MACHINE is ami286 or pb286.  The run image is results/keyfeed/work/LABEL.img (git-ignored)."""
import sys, subprocess, pathlib, shutil

here = pathlib.Path(__file__).resolve().parent
root = here.parent.parent
res = root / 'results' / 'keyfeed'
work = res / 'work'

def main():
    a = sys.argv[1:]
    label, machine, secs, script = a[:4]
    base = root / 'results' / 'm9c' / 'work' / 'base-dos622.img'
    mem = None; gets = []; mk = []; floppy = None
    i = 4
    while i < len(a):
        if a[i] == '--base': base = pathlib.Path(a[i + 1]); i += 2
        elif a[i] == '--mem': mem = a[i + 1]; i += 2
        elif a[i] == '--get': gets.append(a[i + 1]); i += 2
        elif a[i] == '--floppy': floppy = a[i + 1]; i += 2
        elif a[i] == '--noload': mk.append('--noload'); i += 1
        elif a[i] in ('--run', '--put'): mk += [a[i], a[i + 1]]; i += 2
        elif a[i] == '--flat':
            mk.append('--flat'); i += 1
            while i < len(a) and not a[i].startswith('--'): mk.append(a[i]); i += 1
        else: raise SystemExit('bad arg ' + a[i])
    work.mkdir(parents=True, exist_ok=True)
    img = work / (label + '.img')
    subprocess.check_call([sys.executable, str(here / 'mkdisk.py'), str(img), str(base), script] + mk)
    if mem is None: mem = '2048' if machine == 'pb286' else '4096'
    cmd = ['powershell', '-ExecutionPolicy', 'Bypass', '-File', str(root / 'tools' / 'run-86box.ps1'),
           '-Seconds', secs, '-Machine', machine, '-Mem', mem,
           '-Nvr', str(root / 'build' / 'm8' / 'def-nofd.nvr'), '-Disk', str(img)]
    if floppy: cmd += ['-Floppy', floppy]
    run = root / 'build' / '86box-neat' / 'run'
    for attempt in range(40):      # the emulator lock is shared with other agents: retry while it is held
        rc = subprocess.call(cmd)
        if rc != 2 and (run / 'shot.png').exists(): break
        print('no run (emulator lock busy or emulator did not start), retry', attempt + 1)
    run = root / 'build' / '86box-neat' / 'run'
    shutil.copyfile(run / 'shot.png', res / (label + '.png'))
    shutil.copyfile(run / 'disk.img', work / (label + '-after.img'))
    for g in ['KEYFEED.LOG'] + gets:
        g = g.replace('C:', '').lstrip('\\/')
        outn = res / (label + '-' + g.replace('/', '_').replace('\\', '_'))
        subprocess.call([sys.executable, str(root / 'tools' / 'fatput.py'), 'get', str(work / (label + '-after.img')), g.replace('\\', '/'), str(outn)])
    print('done', label)

main()
