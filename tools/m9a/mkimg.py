#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""Build the M9a 86Box test floppy (raw 1.44 MB, own boot code tools/m9a/boot.asm): python tools/m9a/mkimg.py -> build/m9a/m9a-test.img"""
import subprocess, pathlib
root = pathlib.Path(__file__).resolve().parent.parent.parent
out = root / "build" / "m9a"; out.mkdir(parents=True, exist_ok=True)
subprocess.run([r"C:\Program Files\NASM\nasm.exe", "-f", "bin", "-o", str(out / "boot.bin"), "-l", str(out / "boot.lst"), str(root / "tools/m9a/boot.asm")], check=True)
b = (out / "boot.bin").read_bytes()
assert b[510:512] == b"\x55\xaa" and len(b) <= 17 * 512, len(b)
(out / "m9a-test.img").write_bytes(b + bytes(1474560 - len(b)))
print("stage 2 bytes:", len(b) - 512)
