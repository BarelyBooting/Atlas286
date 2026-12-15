#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""Make M6b test floppy images (FAT12 layout + tools/m6b/boot.asm test boot sector) under build/m6b/ : python tools/mkfloppy.py
Each sector at the test points carries an 8-byte tag 'C<cyl>H<h>S<sec>' (hex); the root directory holds ATLAS6B.TXT."""
import struct, subprocess, pathlib, sys
root = pathlib.Path(__file__).resolve().parent.parent
NASM = r"C:\Program Files\NASM\nasm.exe"
out = root / "build" / "m6b"; out.mkdir(parents=True, exist_ok=True)
# name: total sectors, spt, cylinders, media, sectors/cluster, root entries, fat sectors
SIZES = {"360": (720, 9, 40, 0xFD, 2, 112, 2), "1200": (2400, 15, 80, 0xF9, 1, 224, 7), "720": (1440, 9, 80, 0xF9, 2, 112, 3),
         "1440": (2880, 18, 80, 0xF0, 1, 224, 9), "2880": (5760, 36, 80, 0xF0, 2, 240, 9)}
subprocess.run([NASM, "-f", "bin", "-o", str(out / "boot.bin"), str(root / "tools/m6b/boot.asm")], check=True)
boot = (out / "boot.bin").read_bytes(); assert len(boot) == 1536
for name, (tot, spt, cyl, media, spc, rootent, fat) in SIZES.items():
    img = bytearray(tot * 512)
    b = bytearray(boot)
    S2 = 0x200
    b[3:3 + 8] = b"ATLAS6B "
    b[0x0B:0x1C] = struct.pack("<HBHBHHBHHH", 512, spc, 3, 2, rootent, tot, media, fat, spt, 2)
    def chs(lba): return lba // (2 * spt), lba // spt % 2, lba % spt + 1
    rlba = 3 + 2 * fat
    pts = [(1, 0, 1), (1, 1, spt), (cyl - 1, 0, 1), (cyl - 1, 1, spt)]
    tests = []
    for c, h, s in pts:
        lba = (c * 2 + h) * spt + s - 1
        tag = f"C{c:02X}H{h}S{s:02X}".encode(); assert len(tag) == 8
        img[lba * 512:lba * 512 + 8] = tag
        tests.append((c, h, s, tag))
    rc = chs(rlba)
    tests.append((*rc, b"ATLAS6B "))
    for f in (0, 1):
        o = (3 + f * fat) * 512
        img[o:o + 3] = bytes([media, 0xFF, 0xFF])
    img[rlba * 512:rlba * 512 + 32] = b"ATLAS6B TXT" + bytes([0x20]) + bytes(10) + struct.pack("<HHHI", 0, 0, 0, 0)
    label = f"{name} KB".encode().ljust(11)[:11] + b" "
    b[S2:S2 + 12] = (f"M6b {name}K".encode()).ljust(11)[:11] + b"\0"
    b[S2 + 12] = len(tests); b[S2 + 13] = cyl - 1; b[S2 + 14] = spt
    for i, (c, h, s, tag) in enumerate(tests):
        b[S2 + 15 + 11 * i:S2 + 15 + 11 * i + 11] = bytes([c, h, s]) + tag
    img[:1536] = b
    (out / f"m6b-{name}.img").write_bytes(img)
    print(f"m6b-{name}.img {len(img)} bytes, tests {[(c, h, s) for c, h, s, _ in tests]}")
