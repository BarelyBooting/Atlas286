#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""C1: contact sheet of the 86Box screenshots in results/c1 (labels burned in).  python tools/c1/montage.py OUT.png name1 name2 ...  (names without .png), 2 columns, each scaled to 50%."""
import sys, pathlib
from PIL import Image, ImageDraw
d = pathlib.Path(__file__).resolve().parent.parent.parent / 'results' / 'c1'
out, names = sys.argv[1], sys.argv[2:]
ims = [(n, Image.open(d / f'{n}.png').convert('RGB')) for n in names]
w, h = 360, 280
cols = 2
sheet = Image.new('RGB', (w * cols, (h + 14) * ((len(ims) + cols - 1) // cols)), (40, 40, 40))
dr = ImageDraw.Draw(sheet)
for i, (n, im) in enumerate(ims):
    im = im.resize((w, int(im.height * w / im.width)))
    x, y = (i % cols) * w, (i // cols) * (h + 14)
    sheet.paste(im.crop((0, 0, w, h)), (x, y + 14))
    dr.text((x + 3, y + 1), n, fill=(255, 255, 0))
sheet.save(out)
print(out, sheet.size)
