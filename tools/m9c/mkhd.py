#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""M9c: assemble a test hard-disk image on a COPY of a base image (never an original, nothing here is committed).
  python tools/m9c/mkhd.py OUT BASE [--flat DIR IMG...] [--put DEST=HOSTFILE ...] [--text DEST=TEXT ...]
--flat DIR IMG...  copy every file of the floppy images (root directories) into C:\\DIR (names that appear twice are reported; the first wins)
--put / --text     put one host file / literal text (use | for a line break) at DEST (directories are created)
Uses tools/fatput.py (our own FAT12/FAT16 tool)."""
import sys, shutil, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import fatput

def dirs_of(fat, path):
    parts = [p for p in path.replace('\\', '/').split('/') if p][:-1]
    for k in range(1, len(parts) + 1): fat.mkdir('/'.join(parts[:k]))

def list_root(img):
    keep = sys.argv; sys.argv = ['fatput', 'ls']          # read-only open of the original
    fat = fatput.Fat(img); sys.argv = keep
    d = fat.dirbytes(0); out = []
    for i in range(0, len(d), 32):
        if d[i] == 0: break
        if d[i] == 0xE5 or d[i + 11] in (0x0F,) or d[i + 11] & 8 or d[i + 11] & 16: continue
        n = d[i:i + 8].decode('latin1').rstrip() + ('.' + d[i + 8:i + 11].decode('latin1').rstrip() if d[i + 8:i + 11].strip() else '')
        out.append(n)
    return fat, out

def main():
    a = sys.argv[1:]
    out, base = a[0], a[1]
    shutil.copyfile(base, out)
    sys.argv = ['fatput', 'put']           # the Fat class opens the file r+b when argv[1] is put
    fat = fatput.Fat(out)
    i = 2; seen = {}
    while i < len(a):
        if a[i] == '--flat':
            dest = a[i + 1]; i += 2
            fat.mkdir(dest)
            while i < len(a) and not a[i].startswith('--'):
                src, names = list_root(a[i])
                for n in names:
                    data = src.get(n)
                    if n in seen:
                        print('DUPLICATE', n, 'in', a[i], '(kept the one from', seen[n] + ')'); continue
                    seen[n] = a[i]
                    fat.put(dest + '/' + n, data)
                i += 1
        elif a[i] == '--put':
            d, h = a[i + 1].split('=', 1); i += 2
            dirs_of(fat, d); fat.put(d, pathlib.Path(h).read_bytes())
        elif a[i] == '--text':
            d, t = a[i + 1].split('=', 1); i += 2
            dirs_of(fat, d); fat.put(d, (t.replace('|', '\r\n') + '\r\n').encode('latin1'))
        else:
            i += 1
    print('built', out, 'files from floppies:', len(seen))

main()
