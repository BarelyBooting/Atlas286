#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""harness probe: python tools/e1/probe.py [ami286|pb286]  -> boots the base DOS image, KEYFEED types VER and MEM (8042 hardware mode), prints the screen text."""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import e1lib as L

m = sys.argv[1] if len(sys.argv) > 1 else 'ami286'
var = 'clean-ami' if m == 'ami286' else 'clean-pb'
img = L.WORK / 'images' / f'probe-{m}.img'
img.parent.mkdir(parents=True, exist_ok=True)
L.mkdisk(img, L.WORK / 'base-dos.img', L.ROOT / 'tools' / 'e1' / 'scripts' / 'probe.key')
r = L.run_vm(f'probe-{m}', m, var, img, 120, shots=[40])
print(r['ended'], r['seconds'], [str(s) for s in r['shots']])
g = L.pull(r)
s = L.keyfeed_summary(g['KEYFEED.LOG'])
print(s['ok'], s['fails'], s['end'], s['done'])
print(s['text'])
print(L.screen_text(r['final']))
