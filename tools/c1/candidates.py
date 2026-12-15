#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""C1: print the candidate table for docs/C1.md from build/pb686: file, size, sha256 prefix (16), plain 16-bit byte sum, stamp in the image, free ROM (FFh runs of 512+ bytes, the F1 definition)."""
import glob, hashlib, pathlib, re, subprocess
root = pathlib.Path(__file__).resolve().parent.parent.parent
import sys; sys.path.insert(0, str(root / 'tools')); import relcheck      # D248: the one stamp-width helper
print('| file | bytes | sha256 (first 16) | plain 16-bit byte sum |')
print('|---|---|---|---|')
for f in sorted(glob.glob(str(root / 'build' / 'pb686' / '*.BIN'))):
    b = open(f, 'rb').read()
    print(f'| `{pathlib.Path(f).name}` | {len(b)} | `{hashlib.sha256(b).hexdigest()[:16]}` | `{sum(b) & 0xFFFF:04X}` |')
c = open(glob.glob(str(root / 'build' / 'pb686' / '*COMBINED.BIN'))[0], 'rb').read()
i = c.find(b'Atlas 286 (universal)')
print('\nstamp:', c[i:i + 48].split(b'\0')[0].decode('latin1').strip())
runs = [len(m.group()) for m in re.finditer(rb'\xff{512,}', c)]
print('free ROM (FFh runs of 512+ bytes):', sum(runs), 'in', len(runs), 'runs', runs)
print('HEAD:', relcheck.head7(root), '; tree clean for src/boards/tools:', not subprocess.run(['git', 'status', '--porcelain', '--', 'src', 'boards', 'tools'], cwd=root, capture_output=True, text=True).stdout.strip())
