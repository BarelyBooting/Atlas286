#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""E1 helper (own code): make a blank, non-bootable FAT12 floppy image of a standard size with a volume label, optionally fill it with host files.
   python tools/e1/mkflat.py OUT.img 1200|720|360|1440|2880 LABEL [DEST=HOSTFILE ...]
Used only to build local test media in the git-ignored work directory (e.g. one big floppy that holds the files of a multi-disk install); nothing here is committed with vendor content."""
import sys, struct, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
# name: total sectors, spt, spc, root entries, fat sectors, media
G = {'360': (720, 9, 2, 112, 2, 0xFD), '1200': (2400, 15, 1, 224, 7, 0xF9), '720': (1440, 9, 2, 112, 3, 0xF9), '1440': (2880, 18, 1, 224, 9, 0xF0), '2880': (5760, 36, 2, 240, 9, 0xF0)}

def make(path, kind, label):
    tot, spt, spc, rootent, fat, media = G[kind]
    img = bytearray(tot * 512)
    b = bytearray(512)
    b[0:3] = b'\xEB\x3C\x90'; b[3:11] = b'MSDOS3.3'
    b[0x0B:0x1C] = struct.pack('<HBHBHHBHHH', 512, spc, 1, 2, rootent, tot, media, fat, spt, 2)
    b[0x1E:0x20] = b'\xCD\x19'          # INT 19h, nothing else: not bootable on purpose
    b[510:512] = b'\x55\xAA'
    img[0:512] = b
    for f in (0, 1):
        o = (1 + f * fat) * 512
        img[o:o + 3] = bytes([media, 0xFF, 0xFF])
    root = (1 + 2 * fat) * 512
    img[root:root + 11] = label.upper().ljust(11).encode('ascii')[:11]
    img[root + 11] = 0x08
    pathlib.Path(path).write_bytes(img)

def fill(path, files):
    """files: dict DEST -> bytes (DEST may contain / for sub-directories, which must be created by the caller first)"""
    keep = sys.argv; sys.argv = ['fatput', 'put']
    import fatput
    fat = fatput.Fat(path)
    for dest, data in files.items(): fat.put(dest, data)
    sys.argv = keep

if __name__ == '__main__':
    out, kind, label = sys.argv[1:4]
    extra = [a.split('=', 1) for a in sys.argv[4:]]
    make(out, kind, label)
    if extra: fill(out, {d: pathlib.Path(h).read_bytes() for d, h in extra})
