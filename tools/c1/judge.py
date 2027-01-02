#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""C1: judge the 86Box rows of tools/c1/e2e.py that CAN be judged by a script, with the same criteria as the smoke suite rows (tools/smoke.py), and list the rows that are judged by LOOKING at the
screenshot (CGA/MDA screens are not readable by tools/smoke_screen.py, which knows the VGA font only).   python tools/c1/judge.py
Output: one line per row: PASS / FAIL / COULD-NOT-RUN / LOOK (a person must look at results/c1/<name>.png; the text in docs/C1.md says what was seen).  Never a green for a missing file."""
import pathlib, re, sys
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
R = ROOT / 'results' / 'c1'
rows = []


def rd(n):
    p = R / n
    return p.read_text(errors='replace') if p.exists() else None


def counts(txt, pat):
    m = re.search(pat, txt or '')
    return tuple(int(x) for x in m.groups()) if m else None


names = sorted({p.name.split('-ATLTEST')[0] for p in R.glob('*-ATLTEST.LOG')} | {p.name.split('-F1TEST')[0] for p in R.glob('*-F1TEST.LOG')})
for n in names:
    if n.endswith('modetests'):
        continue
    himem = n.endswith('himem')
    t = rd(f'{n}-ATLTEST.LOG')
    if t is not None:
        c = counts(t, r'RESULT: (\d+) PASS, (\d+) FAIL, (\d+) SKIP')
        vga = n.startswith('vga-')
        want = (9, 0, 9) if himem else (17, 0, 1) if vga else (16, 0, 2)       # 18 rows. These VMs have no math chip: T6 is a SKIP. A CGA/MDA machine has no VGA BIOS: T13 (INT 10h AX=1A00h) is a SKIP by design, never a pass
        why = '' if vga else ' (the SKIPs are T6 and T13, "no VGA BIOS: CGA, MDA or EGA": %s)' % ('confirmed in the log' if 'SKIP  T13' in (t or '') else 'NOT T13: look')
        rows.append((f'{n} ATLTEST', 'PASS' if c == want and (vga or 'SKIP  T13' in t) and 'END OF RUN' in t else 'FAIL', (f'{c} (expected {want})' + why) if c else 'no RESULT line'))
    t = rd(f'{n}-F1TEST.LOG')
    if t is not None:
        c = counts(t, r'F1TEST: (\d+) PASS, (\d+) FAIL; SKIP count (\d+)')
        rows.append((f'{n} F1TEST', 'PASS' if c == (40, 0, 0) else 'FAIL', f'{c} (baseline (40, 0, 0))'))
for n in sorted(p.name.split('-ATLTEST')[0] for p in R.glob('*modetests-ATLTEST.LOG')):
    c = counts(rd(f'{n}-ATLTEST.LOG'), r'RESULT: (\d+) PASS, (\d+) FAIL, (\d+) SKIP')
    want = (13, 0, 5) if n.startswith('vga-') else (12, 0, 6)
    rows.append((f'{n} ATLTEST /R', 'PASS' if c == want and 'END OF RUN' in rd(f'{n}-ATLTEST.LOG') else 'FAIL', f'{c} (/R skips the 3 CPU-reset tests and T17, which judges their resumes, and T6 has no math chip; expected {want}; without a VGA BIOS T13 is a SKIP)'))
    c = counts(rd(f'{n}-F1TEST.LOG'), r'F1TEST: (\d+) PASS, (\d+) FAIL; SKIP count (\d+)')
    rows.append((f'{n} F1TEST', 'PASS' if c == (40, 0, 0) else 'FAIL', f'{c}'))
import smoke_screen as ss
for n in sorted(p.stem for p in R.glob('vga-*-edit.png')):
    rr, unk, origin, exact = ss.read_text(R / f'{n}.png', search=False)
    ok = rr is not None and any('Welcome to the MS-DOS Editor' in l for l in rr)
    rows.append((n, 'PASS' if ok else 'FAIL', 'EDIT shows its welcome dialog' if ok else 'welcome dialog not on screen (unreadable cells: %s)' % unk))
for n in sorted(p.stem for p in R.glob('vga-*-mem.png')):
    j = '\n'.join(filter(None, (rd(f'{n}-MEM.TXT'), rd(f'{n}-MEMC.TXT'))))
    hma = 'MS-DOS is resident in the high memory area' in j
    m = re.search(r'Conventional\s+(\d+)K', j)
    conv = int(m.group(1)) if m else 0
    rows.append((n, 'PASS' if hma and 600 <= conv <= 639 else 'FAIL', f'HMA={hma} conventional={conv}K'))
for n in sorted(p.stem for p in R.glob('vga-*-wins.png')):
    pm, sig = ss.is_program_manager(R / f'{n}.png')
    boxes = len(re.findall(r'DOSBOX\s+\d', rd(f'{n}-DBOX.LOG') or ''))
    rows.append((n, 'PASS' if pm and boxes == 3 else 'FAIL', f'Program Manager signature={pm}, DOS boxes logged={boxes}'))
for n in sorted(p.stem for p in R.glob('vga-*-boot.png')):
    r1, u1, o1, e1 = ss.read_text(R / f'{n}-post.png', search=False)       # the early shot (6 s): the POST banner is still on screen
    r2, u2, o2, e2 = ss.read_text(R / f'{n}.png', search=False)            # the final shot: DOS has run VER and DIR
    j1, j2 = '\n'.join(r1 or []), '\n'.join(r2 or [])
    ok = r1 is not None and r2 is not None and 'Atlas 286 BIOS v' in j1 and 'Starting MS-DOS' in j1 and 'MS-DOS Version 6.22' in j2 and ('C:' + chr(92) + '>') in j2
    rows.append((n, 'PASS' if ok else 'FAIL', 'POST banner with the C1 stamp and "Starting MS-DOS" (early shot), DOS version line and the C: prompt (final shot)' if ok else 'missing on screen'))
w = max(len(r[0]) for r in rows) if rows else 10
for n, st, info in rows:
    print(f'{st:14} {n:{w}} {info}')
look = sorted(p.stem for p in R.glob('*.png') if p.stem.startswith(('cga-', 'mda-', 'herc-', 'pb-', 'dual', 'setup-')) and not p.stem.endswith(('tests', 'atltest', 'f1test')))
print('\nLOOK (judged by eye, see docs/C1.md):', ' '.join(look))
sys.exit(1 if any(r[1] == 'FAIL' for r in rows) else 0)
