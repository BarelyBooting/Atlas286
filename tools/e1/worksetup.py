#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""E1: create what the ladder needs in the work directory (WORK, default <private work folder>, nothing of it is committed):
   config-bare.sys / config-nohigh.sys (our own two-line CONFIG.SYS files), empty.bin, def-nofd.nvr (the 128-byte CMOS image with no floppy, from an Atlas build tree) and
   base-dos.img (the owner's bootable MS-DOS 6.22 hard-disk image with HIMEM.SYS, from an Atlas build tree; the Windows installs and runs are made on COPIES of it).
   python tools/e1/worksetup.py            (run-ladder.py calls ensure() itself and reports COULD-NOT-RUN when a source is missing)"""
import sys, shutil, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import e1lib as L

CANDIDATES = {
    'def-nofd.nvr': [L.ROOT / 'build' / 'm8' / 'def-nofd.nvr', pathlib.Path(r'<repo>\build\m8\def-nofd.nvr')],
    'base-dos.img': [L.ROOT / 'build' / 'm9b' / 'him' / 'rig-himem.img', pathlib.Path(r'<repo>\build\m9b\him\rig-himem.img')],
}
TEXT = {
    'config-bare.sys': 'FILES=30\r\nBUFFERS=10\r\n',                                                   # no HIMEM: Windows 1.04 / 2.03
    'config-nohigh.sys': 'DEVICE=C:\\HIMEM.SYS\r\nFILES=30\r\nBUFFERS=10\r\nSTACKS=9,256\r\n',          # HIMEM but DOS=HIGH off: Windows/286 2.11 wants the HMA free
}

def ensure():
    """-> list of problems (empty = ready)"""
    L.WORK.mkdir(parents=True, exist_ok=True)
    bad = []
    for n, t in TEXT.items():
        if not (L.WORK / n).exists(): (L.WORK / n).write_bytes(t.encode('ascii'))
    if not (L.WORK / 'empty.bin').exists(): (L.WORK / 'empty.bin').write_bytes(b'')
    for n, srcs in CANDIDATES.items():
        if (L.WORK / n).exists(): continue
        src = next((s for s in srcs if s.exists()), None)
        if src is None: bad.append(f'{n}: none of {[str(s) for s in srcs]} exists (build the M8 / M9b rigs first, or copy the file into {L.WORK})')
        else: shutil.copyfile(src, L.WORK / n)
    return bad

if __name__ == '__main__':
    b = ensure()
    print('work directory ready:' if not b else 'COULD-NOT-RUN:', *b, sep='\n  ')
    sys.exit(1 if b else 0)
