#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""Make the M8 Zip 100 test image (own content): python tools/m8/mkzip.py -> build/m8/m8-zip100.img (196608 sectors, 96 x 64 x 32)
and m8-nonboot.iso (64 KB of zeros: an ISO with no El Torito records)."""
import subprocess, pathlib
root = pathlib.Path(__file__).resolve().parent.parent.parent
out = root / "build" / "m8"; out.mkdir(parents=True, exist_ok=True)
subprocess.run([r"C:\Program Files\NASM\nasm.exe", "-f", "bin", "-o", str(out / "zboot.bin"), str(root / "tools/m8/zboot.asm")], check=True)
z = bytearray(196608 * 512)
b = (out / "zboot.bin").read_bytes()
assert len(b) == 512 and b[510:512] == b"\x55\xaa"
z[:512] = b
z[1 * 512:1 * 512 + 8] = b"ZIPLBA01"
z[2048 * 512:2048 * 512 + 8] = b"ZIPCHS10"
(out / "m8-zip100.img").write_bytes(z)
(out / "m8-nonboot.iso").write_bytes(bytes(65536))
print("OK", (out / "m8-zip100.img").stat().st_size)
