#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""Make the M8 El Torito test ISOs (own content only, D2): python tools/m8/mkiso.py -> build/m8/m8-noemu.iso, m8-flop.iso.
No-emulation image = tools/m8/boot.asm (2048 bytes, 4 virtual sectors); floppy emulation = a 1.44 MB image whose sector 0 is
the same code (+55AA) and whose virtual sector 35 (C0 H1 S18) carries the tag 'M8 SEC35'.
Layout: 16 PVD, 17 BRVD, 18 boot catalog, 20 boot image."""
import struct, subprocess, pathlib
root = pathlib.Path(__file__).resolve().parent.parent.parent
out = root / "build" / "m8"; out.mkdir(parents=True, exist_ok=True)
subprocess.run([r"C:\Program Files\NASM\nasm.exe", "-f", "bin", "-o", str(out / "boot.bin"), str(root / "tools/m8/boot.asm")], check=True)
code = (out / "boot.bin").read_bytes()
assert len(code) == 2048 and code[510:512] == b"\x55\xaa"


def iso(media, image, count):
    nsec = 20 + (len(image) + 2047) // 2048 + 1
    d = bytearray(nsec * 2048)
    p = 16 * 2048
    d[p:p + 8] = b"\x01CD001\x01\x00"                      # a plausible PVD (volume id, sizes, root directory record)
    d[p + 40:p + 72] = b"ATLAS_M8".ljust(32)
    d[p + 80:p + 88] = struct.pack("<I", nsec) + struct.pack(">I", nsec)
    d[p + 120:p + 124] = struct.pack("<H", 1) + struct.pack(">H", 1)
    d[p + 128:p + 132] = struct.pack("<H", 2048) + struct.pack(">H", 2048)
    d[p + 156] = 34
    d[p + 881] = 1
    d[p + 2048 - 2048:p + 2048 - 2048] = b""
    d[17 * 2048:17 * 2048 + 7] = b"\x00CD001\x01"
    d[17 * 2048 + 7:17 * 2048 + 30] = b"EL TORITO SPECIFICATION"
    d[17 * 2048 + 0x47:17 * 2048 + 0x4B] = struct.pack("<I", 18)
    d[17 * 2048 + 2048 - 0:17 * 2048 + 2048] = b""
    v = bytearray(32)
    v[0] = 1
    v[4:12] = b"ATLAS M8"
    v[30], v[31] = 0x55, 0xAA
    v[28:30] = struct.pack("<H", (-sum(struct.unpack("<16H", bytes(v)))) & 0xFFFF)
    e = bytearray(32)
    e[0], e[1] = 0x88, media
    e[6:8] = struct.pack("<H", count)
    e[8:12] = struct.pack("<I", 20)
    c = 18 * 2048
    d[c:c + 32] = v
    d[c + 32:c + 64] = e
    d[20 * 2048:20 * 2048 + len(image)] = image
    d[19 * 2048:19 * 2048 + 16] = b"ATLAS M8 FILLER."
    return bytes(d)


flop = bytearray(2880 * 512)
flop[:2048] = code
flop[35 * 512:35 * 512 + 8] = b"M8 SEC35"
(out / "m8-noemu.iso").write_bytes(iso(0, code, 4))
(out / "m8-flop.iso").write_bytes(iso(2, bytes(flop), 1))
print("OK", [(f.name, f.stat().st_size) for f in sorted(out.glob("*.iso"))])
