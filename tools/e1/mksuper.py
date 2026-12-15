#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""E1 helper (own code): merge the files of several floppy images (root directory and one level of sub-directories) into ONE blank floppy image (mkflat.py), so an installer that identifies
its disks by files (Windows 1.04: SETUP.LBL / BUILD.LBL / ...) finds every "disk" in the single drive that 86Box can offer.   Output goes to the git-ignored work directory; the media are only read.
   python tools/e1/mksuper.py OUT.img KIND LABEL IMG1 IMG2 ...      (KIND 2880 | 1440 ...)"""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import mkflat, fatput

def entries(fat, cl):
    d = fat.dirbytes(cl); out = []
    for i in range(0, len(d), 32):
        e = d[i:i + 32]
        if e[0] == 0: break
        if e[0] == 0xE5 or e[11] == 0x0F or e[11] & 8: continue
        n = e[:8].decode('latin1').rstrip() + ('.' + e[8:11].decode('latin1').rstrip() if e[8:11].strip() else '')
        if n in ('.', '..'): continue
        out.append((n, bool(e[11] & 16), int.from_bytes(e[26:28], 'little')))
    return out

def main():
    out, kind, label, *imgs = sys.argv[1:]
    mkflat.make(out, kind, label)
    files, dirs, seen = {}, [], {}
    for im in imgs:
        keep = sys.argv; sys.argv = ['fatput', 'ls']
        fat = fatput.Fat(im); sys.argv = keep
        for n, isdir, cl in entries(fat, 0):
            if isdir:
                dirs.append(n)
                for n2, d2, c2 in entries(fat, cl):
                    if not d2: files[n + '/' + n2] = fat.get(n + '/' + n2)
            else:
                if n in files: print('duplicate name, first kept:', n, 'from', im); continue
                files[n] = fat.get(n)
    keep = sys.argv; sys.argv = ['fatput', 'put']
    f = fatput.Fat(out)
    for dd in sorted(set(dirs)): f.mkdir(dd)
    for n, data in files.items(): f.put(n, data)
    sys.argv = keep
    print(len(files), 'files,', sum(len(v) for v in files.values()), 'bytes ->', out)

main()
