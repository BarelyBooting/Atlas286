#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""Build an 86Box HD image that runs KEYFEED at boot (own code, uses tools/m9c/mkhd.py and tools/fatput.py).
  python tools/keyfeed/mkdisk.py OUT BASE SCRIPT.key [--run "CMD line"]... [--put DEST=HOST]... [--flat DIR IMG...]
OUT   new image (a copy of BASE; BASE is never modified)
BASE  a bootable DOS 6.22 HD image (FAT16, MBR), e.g. results/m9c/work/base-dos622.img
Puts KEYFEED.COM (assembled here if missing/older than the .asm) and the script (as C:\\KEYFEED.KEY) on C:, writes
CONFIG.SYS and an AUTOEXEC.BAT:  PATH, KEYFEED C:\\KEYFEED.KEY, then each --run line.
--put / --flat are passed to mkhd.py unchanged (e.g. EDIT.COM, QBASIC.EXE, or a --flat C:\\WSRC of floppy images)."""
import sys, subprocess, pathlib, tempfile, os

here = pathlib.Path(__file__).resolve().parent
root = here.parent.parent
nasm = r'C:\Program Files\NASM\nasm.exe'

def main():
    a = sys.argv[1:]
    if len(a) < 3:
        print(__doc__); sys.exit(2)
    out, base, script = a[:3]
    runs, passthru = [], []
    noload = False
    i = 3
    while i < len(a):
        if a[i] == '--run':
            runs.append(a[i + 1]); i += 2
        elif a[i] == '--noload':
            noload = True; i += 1
        else:
            passthru.append(a[i]); i += 1
    com, asm = here / 'KEYFEED.COM', here / 'keyfeed.asm'
    if not com.exists() or com.stat().st_mtime < asm.stat().st_mtime:
        subprocess.check_call([nasm, '-f', 'bin', '-o', str(com), str(asm)])
    ae = ['@ECHO OFF', 'PATH C:\\;C:\\DOS'] + ([] if noload else ['KEYFEED C:\\KEYFEED.KEY']) + runs
    cfg = ['DEVICE=C:\\HIMEM.SYS', 'DOS=HIGH', 'FILES=30', 'BUFFERS=10', 'STACKS=9,256']
    with tempfile.TemporaryDirectory() as td:
        pa, pc = pathlib.Path(td, 'AUTOEXEC.BAT'), pathlib.Path(td, 'CONFIG.SYS')
        pa.write_bytes(('\r\n'.join(ae) + '\r\n').encode('ascii'))
        pc.write_bytes(('\r\n'.join(cfg) + '\r\n').encode('ascii'))
        cmd = [sys.executable, str(root / 'tools' / 'm9c' / 'mkhd.py'), out, base,
               '--put', f'AUTOEXEC.BAT={pa}', '--put', f'CONFIG.SYS={pc}',
               '--put', f'KEYFEED.COM={com}', '--put', f'KEYFEED.KEY={script}'] + passthru
        subprocess.check_call(cmd)

main()
