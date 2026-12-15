#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Build an 86Box hard-disk image of the M12 staging card (own code; E = 86Box evidence only).  The physical card is never touched.

  python tools/bench/mk86image.py OUT.img --base BASE.img [--card build/benchkit/M12-CARD] [--selftest-fixtures]

BASE is an existing DOS 6.22 + Windows 3.1 installed image of this project (the E1 work images, e.g. w31-ami286-installed.img); it is COPIED, never modified.
Overlaid on it: the staging folder (AUTOEXEC.BAT, CONFIG.SYS, RUNALL.BAT, TOOLS\\, the .COM programs ...), plus \\DOS\\ with DEBUG, CHKDSK, EDIT, QBASIC (from the
MS-DOS 6.22 Enhanced Tools disks under <retail media folder>, read only, copied into the image only) and HIMEM.SYS/MEM.EXE (from the base).
The vendor benchmarks (\\BENCH\\...) and Fractint are not on this image: the steps that need them become COULD-NOT-RUN, which is the point of testing that path.
--selftest-fixtures pre-creates \\RESULTS\\RUN\\OSELFT so the card runs the four fixture steps (interrupt-once, always-interrupted, FAIL log, missing log).
"""
import argparse, pathlib, shutil, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
MEDIA = pathlib.Path(__import__('os').environ.get('ATLAS_DOS622_MEDIA', r'<set ATLAS_DOS622_MEDIA: retail MS-DOS 6.22 disks are not distributed>'))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('out')
    ap.add_argument('--base', required=True)
    ap.add_argument('--card', default=str(ROOT / 'build' / 'benchkit' / 'M12-CARD'))
    ap.add_argument('--selftest-fixtures', action='store_true')
    ap.add_argument('--options', default='', help='extra RUNALL option files to pre-create: SHOW, FD')
    a = ap.parse_args(argv)
    import fatput
    shutil.copyfile(a.base, a.out)
    sys.argv = ['fatput', 'put']
    fat = fatput.Fat(a.out)

    def put(dest, data):
        parts = [p for p in dest.replace('\\', '/').split('/') if p]
        for k in range(1, len(parts)):
            fat.mkdir('/'.join(parts[:k]))
        fat.put('/'.join(parts), data)

    # DOS tools from the Enhanced Tools disk 1 (read only)
    sys.argv = ['fatput', 'ls']
    d1 = fatput.Fat(str(MEDIA / 'Disk1.img'))
    sys.argv = ['fatput', 'put']
    for n in ('DEBUG.EXE', 'CHKDSK.EXE', 'EDIT.COM', 'QBASIC.EXE'):
        put('DOS/' + n, d1.get(n))
    for n in ('HIMEM.SYS', 'MEM.EXE'):
        put('DOS/' + n, fat.get(n))
    card = pathlib.Path(a.card)
    n = 0
    for f in sorted(card.rglob('*')):
        if f.is_file():
            put(str(f.relative_to(card)).replace('\\', '/'), f.read_bytes()); n += 1
    pre = []
    if a.selftest_fixtures: pre.append('OSELFT')
    pre += [('O' + o) for o in a.options.split(',') if o]
    for p in pre:
        put('RESULTS/RUN/' + p, b'\r\n')
    print('built %s: %d card files, %d pre-created option files' % (a.out, n, len(pre)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
