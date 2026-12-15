#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""128-byte CMOS images for the M8 86Box runs (Atlas CMOS map: 10h floppy types, 39h order, 3Dh bits 3-2 CD, 5-4 Zip).
python tools/m8/mknvr.py -> build/m8/*.nvr"""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent.parent / "tests"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from harness import cmos_default, fix_sums
out = pathlib.Path(__file__).resolve().parent.parent.parent / "build" / "m8"; out.mkdir(parents=True, exist_ok=True)
for name, fl, b3d in (("cd1-nofd", 0x00, 0x04), ("cd1-fd144", 0x40, 0x04), ("cdlast-nofd", 0x00, 0x08), ("zip1-nofd", 0x00, 0x10), ("def-nofd", 0x00, 0x00),
                      ("def-fd144", 0x40, 0x00), ("cd1zip1-nofd", 0x00, 0x14)):
    c = cmos_default(checksum=False)
    c[0x10], c[0x3D] = fl, b3d
    fix_sums(c)
    (out / f"{name}.nvr").write_bytes(bytes(c))
import nvrdate      # D121 T1-6b: the one deliberately invalid fixture (month and day 00, bad checksum, status D bit 7 clear); the normal ones are stamped with 1990-01-01 12:00:00 when run-86box.ps1 stages them
(out / "def-nofd-INVALID-DATE-AND-CHECKSUM.nvr").write_bytes(nvrdate.invalid((out / "def-nofd.nvr").read_bytes()))
print(sorted(p.name for p in out.glob("*.nvr")))
