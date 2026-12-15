#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""Install a Windows version onto a copy of the base DOS disk, driven by KEYFEED (8042 hardware mode), in 86Box.
   python tools/e1/install.py w30 [ami286|pb286]        -> <private work folder> (the installed disk, NOT committed)
Each install is itself a ladder row (the Setup program exercises the same BIOS paths as the OS: INT 13h, INT 16h, timers, and for 3.x the mode switches).
Sources are copied flat into C:\\WSRC of the run image only; nothing of the media is written anywhere else."""
import sys, pathlib, json, time, subprocess
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import e1lib as L
from media import SPEC

def main():
    osid = sys.argv[1]; m = sys.argv[2] if len(sys.argv) > 2 else 'ami286'
    sp = dict(SPEC[osid])
    if len(sys.argv) > 3: sp['install_script'] = sys.argv[3]; sp['probe'] = True
    var = 'clean-ami' if m == 'ami286' else 'clean-pb'
    img = L.WORK / 'images' / f'{osid}-{m}.img'
    img.parent.mkdir(parents=True, exist_ok=True)
    L.mkdisk(img, L.WORK / 'base-dos.img', L.ROOT / 'tools' / 'e1' / 'scripts' / sp['install_script'],
             runs=sp['install_run'], flats=sp['flats'] if 'flats' in sp else [('WSRC', sp['disks'])], puts=sp.get('install_puts', []), noload=sp.get('noload', False))
    cfg = {}
    if sp.get('super_floppy'):      # Windows 1.04: all disks merged on one 2.88 MB floppy in drive A: (CMOS A = 2.88), see mksuper.py
        sup = L.WORK / 'w104-super.img'
        subprocess.run([sys.executable, str(pathlib.Path(__file__).parent / 'mksuper.py'), str(sup), '2880', 'SETUP'] + [str(x) for x in sp['srcs']], check=True, capture_output=True)
        b = bytearray((L.WORK / 'def-nofd.nvr').read_bytes()); b[0x10] = 0x50; s_ = sum(b[0x10:0x2E]); b[0x2E], b[0x2F] = s_ >> 8 & 255, s_ & 255
        (L.WORK / 'fd288.nvr').write_bytes(b)
        cfg = dict(floppy=str(sup), floppy_type='35_2ed', nvr=L.WORK / 'fd288.nvr')
    label = f'inst-{osid}-{m}' + ('-probe' if sp.get('probe') else '')
    t = time.time()
    r = L.run_vm(label, m, var, img, sp.get('install_secs', 2400), shots=sp.get('install_shots', [60, 300, 600, 900]), minrun=60, mem=sp.get('mem', {}).get(m), **cfg)
    g = L.pull(r, 'E1DONE.TXT')
    s = L.keyfeed_summary(g['KEYFEED.LOG'])
    if sp.get('noload'): s['done'] = g['E1DONE.TXT'] is not None
    # the installed disk is the run's disk.img (86Box wrote Setup's work into it)
    final = L.WORK / 'images' / (f'{osid}-{m}-installed.img' if not sp.get('probe') else f'{osid}-{m}-probe.img')
    import shutil; shutil.copyfile(r['disk'], final)
    res = dict(label=label, ended=r['ended'], seconds=r['seconds'], keyfeed_end=s['end'], waits_ok=s['ok'], waits_fail=s['fails'], done=s['done'], installed=str(final))
    (r['out'] / 'result.json').write_text(json.dumps(res, indent=1))
    print(json.dumps(res))

main()
