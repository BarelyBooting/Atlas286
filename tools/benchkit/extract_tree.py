#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""Extract a directory tree (default WINDOWS) from a raw FAT12/16 hard-disk image into a host folder, with tools/fatput.py (read only).
  python tools/benchkit/extract_tree.py IMAGE OUTDIR [DIR]
The image is the owner's own media, derived; the output is never committed (build\\ is git-ignored)."""
import sys, struct, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import fatput

def walk(fat, cl, out, rel, tally):
    d = fat.dirbytes(cl)
    for i in range(0, len(d), 32):
        if d[i] == 0: break
        if d[i] == 0xE5 or d[i + 11] == 0x0F or d[i + 11] & 8: continue
        name = d[i:i + 8].decode('latin1').rstrip()
        ext = d[i + 8:i + 11].decode('latin1').rstrip()
        if name in ('.', '..'): continue
        full = name + ('.' + ext if ext else '')
        c, sz = struct.unpack_from('<H', d, i + 26)[0], struct.unpack_from('<I', d, i + 28)[0]
        if d[i + 11] & 16:
            (out / full).mkdir(exist_ok=True)
            walk(fat, c, out / full, rel + full + '/', tally)
        else:
            data = b''.join(fat.cread(x) for x in fat.chain(c))[:sz] if sz else b''
            assert len(data) == sz, rel + full
            (out / full).write_bytes(data)
            tally[0] += 1; tally[1] += sz

def main():
    img, out = sys.argv[1], pathlib.Path(sys.argv[2])
    top = sys.argv[3] if len(sys.argv) > 3 else 'WINDOWS'
    keep = sys.argv; sys.argv = ['fatput', 'ls']
    fat = fatput.Fat(img); sys.argv = keep
    cl, n = fat.walk(top); i, d = fat.find(cl, n)
    assert i is not None, 'no such directory ' + top
    out.mkdir(parents=True, exist_ok=True)
    tally = [0, 0]
    walk(fat, struct.unpack_from('<H', d, i + 26)[0], out, top + '/', tally)
    print(f'extracted {tally[0]} files, {tally[1]} bytes from {top} into {out}')
main()
