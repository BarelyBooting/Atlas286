#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""Build the M9b 86Box test floppy (raw 1.44 MB, own boot code tools/m9b/boot.asm): python tools/m9b/mkimg.py [NEAT] -> build/m9b/m9b-test.img"""
import subprocess, pathlib, sys
root = pathlib.Path(__file__).resolve().parent.parent.parent
out = root / "build" / "m9b"; out.mkdir(parents=True, exist_ok=True)
defs = ["-DNEAT"] if "NEAT" in sys.argv[1:] else []
name = "m9b-test-neat.img" if defs else "m9b-test.img"
subprocess.run([r"C:\Program Files\NASM\nasm.exe", *defs, "-f", "bin", "-o", str(out / "boot.bin"), "-l", str(out / "boot.lst"), str(root / "tools/m9b/boot.asm")], check=True)
b = (out / "boot.bin").read_bytes()
assert b[510:512] == b"\x55\xaa" and len(b) <= 9 * 512, len(b)
(out / name).write_bytes(b + bytes(1474560 - len(b)))
print(name, "stage 2 bytes:", len(b) - 512)
