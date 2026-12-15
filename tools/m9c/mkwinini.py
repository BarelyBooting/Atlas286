#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""M9c: edit WIN.INI / SYSTEM.INI keys inside a stage image copy: python tools/m9c/mkwinini.py IMG FILE SECTION KEY VALUE  (FILE = WIN.INI or SYSTEM.INI in C:\WINDOWS; adds the key or section if missing)"""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
img, f, sec, key, val = sys.argv[1:6]
sys.argv = ['fatput', 'put']
import fatput
fat = fatput.Fat(img)
text = fat.get('WINDOWS/' + f).decode('latin1').replace('\r\n', '\n').split('\n')
out, insec, done = [], False, False
for ln in text:
    s = ln.strip()
    if s.startswith('['):
        if insec and not done: out.append(f'{key}={val}'); done = True
        insec = s.lower() == f'[{sec.lower()}]'
    elif insec and s.lower().startswith(key.lower() + '='):
        ln = f'{key}={val}'; done = True
    out.append(ln)
if not done:
    if not insec: out += [f'[{sec}]']
    out.append(f'{key}={val}')
fat.put('WINDOWS/' + f, ('\r\n'.join(l for l in out).rstrip('\r\n') + '\r\n').encode('latin1'))
