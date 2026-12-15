#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""C1: the 86Box rows for the built-in video (evidence label E: an emulator, not iron).  One scenario = one VM (its own directory under build/c1/vm-<name>, own emulator lock),
a DOS 6.22 hard-disk image built on a COPY (tools/m9c/mkhd.py; nothing of the owner's media enters the repository: MODE.CO_ and QBASIC.EXE are read from
<retail media folder> at run time and live only under build/c1/), the board image of THIS worktree, and a screenshot + logs copied to results/c1/<name>.*
   python tools/c1/e2e.py [--list] [--only REGEX] [--jobs N]
Inputs read from the MAIN worktree, never written: build/m9b/him/rig-himem.img (DOS 6.22 + HIMEM + MEM), EXPAND.EXE, build/m8/def-nofd.nvr.
Pass / fail of a row is NOT decided here: the screenshots and logs are looked at (docs/C1.md lists what was seen); the script only reports ran / could-not-run."""
import argparse, concurrent.futures, os, pathlib, re, shutil, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
MAIN = pathlib.Path(r'<repo>')
RETRO = pathlib.Path(os.environ.get('ATLAS_DOS622_MEDIA', r'<set ATLAS_DOS622_MEDIA: retail MS-DOS 6.22 disks are not distributed>'))
BASE = MAIN / 'build/m9b/him/rig-himem.img'
EXPAND = MAIN / 'build/m9b/him/EXPAND.EXE'
NVR = MAIN / 'build/m8/def-nofd.nvr'
OUT = ROOT / 'results' / 'c1'
BUILD = ROOT / 'build' / 'c1'
HDR = ['@ECHO OFF', 'PROMPT $P$G', 'EXPAND MODE.CO_ MODE.COM > NUL']

BAS = {
    'GFX1.BAS': 'SCREEN 1\r\nCOLOR 0, 1\r\nCLS\r\nLINE (0, 0)-(319, 199), 1, B\r\nLINE (10, 10)-(309, 189), 2, B\r\nCIRCLE (160, 100), 70, 3\r\nPAINT (160, 100), 2, 3\r\nLOCATE 2, 12: PRINT "CGA SCREEN 1 320x200"\r\nLOCATE 24, 2: PRINT "ATLAS286 C1 QBASIC TEST"\r\nSLEEP 600\r\n',
    'GFX2.BAS': 'SCREEN 2\r\nCLS\r\nLINE (0, 0)-(639, 199), 1, B\r\nLINE (10, 10)-(629, 189), 1, B\r\nCIRCLE (320, 100), 80, 1\r\nLOCATE 2, 28: PRINT "CGA SCREEN 2 640x200"\r\nLOCATE 24, 2: PRINT "ATLAS286 C1 QBASIC TEST"\r\nSLEEP 600\r\n',
    'DUMP.SCR': 'd 40:10 L2\r\nd 40:49 L1E\r\nd 40:60 L8\r\nd B000:0 L40\r\nd B800:0 L40\r\nq\r\n',
    'TXT0.BAS': 'SCREEN 0\r\nCOLOR 14, 1\r\nCLS\r\nPRINT "ATLAS286 C1 TEXT TEST: QBASIC SCREEN 0"\r\nFOR i = 1 TO 15\r\nCOLOR i, 1 + (i MOD 7)\r\nPRINT "colour"; i; " ABCDEFGHIJKLMNOPQRSTUVWXYZ abcdefghijklmnopqrstuvwxyz 0123456789"\r\nNEXT\r\nCOLOR 7, 0\r\nSLEEP 600\r\n',
}


def aut(*lines):
    return HDR + list(lines)


# name, machine, video, autoexec, seconds, preshot, files to fetch from the disk after the run, board build variant (None = default image)
SCEN = [
    ('cga-co80',  'ami286', 'cga', aut('MODE CO80', 'ECHO C1 E2E: MODE CO80 (CGA, mode 3)', 'VER', 'DIR \\ /W'), 70, 7, [], None),
    ('cga-bw80',  'ami286', 'cga', aut('MODE BW80', 'ECHO C1 E2E: MODE BW80 (CGA, mode 2)', 'VER', 'DIR \\ /W'), 70, 0, [], None),
    ('cga-co40',  'ami286', 'cga', aut('MODE CO40', 'ECHO C1 E2E: MODE CO40 (CGA, mode 1)', 'VER', 'DIR \\ /W'), 70, 0, [], None),
    ('cga-qb1',   'ami286', 'cga', aut('QBASIC /RUN GFX1.BAS'), 110, 0, [], None),
    ('cga-qb2',   'ami286', 'cga', aut('QBASIC /RUN GFX2.BAS'), 110, 0, [], None),
    ('cga-qb0',   'ami286', 'cga', aut('QBASIC /RUN TXT0.BAS'), 110, 0, [], None),
    ('cga-modetests', 'ami286', 'cga', aut('MODE CO80', 'ATLTEST /R', 'F1TEST', 'DIR *.LOG'), 200, 0, ['ATLTEST.LOG', 'F1TEST.LOG'], None),
    ('mda-mono',  'ami286', 'mda', aut('MODE MONO', 'ECHO C1 E2E: MODE MONO (MDA, mode 7)', 'VER', 'DIR \\ /W'), 70, 7, [], None),
    ('mda-qb0',   'ami286', 'mda', aut('QBASIC /RUN TXT0.BAS'), 110, 0, [], None),
    ('mda-modetests', 'ami286', 'mda', aut('MODE MONO', 'ATLTEST /R', 'F1TEST', 'DIR *.LOG'), 200, 0, ['ATLTEST.LOG', 'F1TEST.LOG'], None),
    ('herc-mono', 'ami286', 'hercules', aut('MODE MONO', 'ECHO C1 E2E: MODE MONO on a Hercules card treated as an MDA', 'VER', 'DIR \\ /W'), 70, 7, [], None),
    ('pb-cga',    'pb286',  'cga', aut('MODE CO80', 'ECHO C1 E2E: PB686 image (pb286 machine) with a CGA card', 'VER', 'DIR \\ /W'), 80, 8, [], None),
    ('pb-mda',    'pb286',  'mda', aut('MODE MONO', 'ECHO C1 E2E: PB686 image (pb286 machine) with an MDA card', 'VER', 'DIR \\ /W'), 80, 8, [], None),
    ('pb-cga-modetests', 'pb286', 'cga', aut('MODE CO80', 'ATLTEST /R', 'F1TEST', 'DIR *.LOG'), 220, 0, ['ATLTEST.LOG', 'F1TEST.LOG'], None),
    ('pb-mda-modetests', 'pb286', 'mda', aut('MODE MONO', 'ATLTEST /R', 'F1TEST', 'DIR *.LOG'), 220, 0, ['ATLTEST.LOG', 'F1TEST.LOG'], None),
    ('cga-atltest', 'ami286', 'cga', ['ATLTEST'], 150, 0, ['ATLTEST.LOG'], None),   # the smoke row's own recipe: AUTOEXEC = ATLTEST, 150 s, no /R (the CPU-reset tests run)
    ('cga-f1test', 'ami286', 'cga', ['F1TEST'], 60, 0, ['F1TEST.LOG'], None),
    ('mda-atltest', 'ami286', 'mda', ['ATLTEST'], 150, 0, ['ATLTEST.LOG'], None),   # the smoke row's own recipe: AUTOEXEC = ATLTEST, 150 s, no /R (the CPU-reset tests run)
    ('mda-f1test', 'ami286', 'mda', ['F1TEST'], 60, 0, ['F1TEST.LOG'], None),
    ('pb-cga-atltest', 'pb286', 'cga', ['ATLTEST'], 150, 0, ['ATLTEST.LOG'], None),   # the smoke row's own recipe: AUTOEXEC = ATLTEST, 150 s, no /R (the CPU-reset tests run)
    ('pb-cga-f1test', 'pb286', 'cga', ['F1TEST'], 60, 0, ['F1TEST.LOG'], None),
    ('pb-mda-atltest', 'pb286', 'mda', ['ATLTEST'], 150, 0, ['ATLTEST.LOG'], None),   # the smoke row's own recipe: AUTOEXEC = ATLTEST, 150 s, no /R (the CPU-reset tests run)
    ('pb-mda-f1test', 'pb286', 'mda', ['F1TEST'], 60, 0, ['F1TEST.LOG'], None),
    ('vga-ami-atltest', 'ami286', 'vga', ['ATLTEST'], 150, 0, ['ATLTEST.LOG'], None),   # the smoke row's own recipe: AUTOEXEC = ATLTEST, 150 s, no /R (the CPU-reset tests run)
    ('vga-ami-f1test', 'ami286', 'vga', ['F1TEST'], 60, 0, ['F1TEST.LOG'], None),
    ('vga-pb-atltest', 'pb286', 'vga', ['ATLTEST'], 150, 0, ['ATLTEST.LOG'], None),   # the smoke row's own recipe: AUTOEXEC = ATLTEST, 150 s, no /R (the CPU-reset tests run)
    ('vga-pb-f1test', 'pb286', 'vga', ['F1TEST'], 60, 0, ['F1TEST.LOG'], None),
    ('vga-ami-atltest-himem', 'ami286', 'vga', ['CONFIG=DEVICE=C:\\HIMEM.SYS|DOS=HIGH|FILES=30|BUFFERS=10|STACKS=9,256', 'ATLTEST'], 150, 0, ['ATLTEST.LOG'], None),
    ('vga-ami-f1test-himem', 'ami286', 'vga', ['CONFIG=DEVICE=C:\\HIMEM.SYS|DOS=HIGH|FILES=30|BUFFERS=10|STACKS=9,256', 'F1TEST'], 60, 0, ['F1TEST.LOG'], None),
    ('vga-ami-mem', 'ami286', 'vga', [], 90, 0, ['MEM.TXT', 'MEMC.TXT'], 'img=build/m9d/m9d2-mem-ami.img'),
    ('vga-ami-edit', 'ami286', 'vga', [], 60, 0, [], 'img=build/m9d/m9d2-edit-ami.img'),
    ('vga-ami-wins', 'ami286', 'vga', [], 200, 0, ['DBOX.LOG'], 'img=build/m9d/m9d2-wbox-ami.img'),
    ('vga-pb-atltest-himem', 'pb286', 'vga', ['CONFIG=DEVICE=C:\\HIMEM.SYS|DOS=HIGH|FILES=30|BUFFERS=10|STACKS=9,256', 'ATLTEST'], 150, 0, ['ATLTEST.LOG'], None),
    ('vga-pb-f1test-himem', 'pb286', 'vga', ['CONFIG=DEVICE=C:\\HIMEM.SYS|DOS=HIGH|FILES=30|BUFFERS=10|STACKS=9,256', 'F1TEST'], 60, 0, ['F1TEST.LOG'], None),
    ('vga-pb-mem', 'pb286', 'vga', [], 90, 0, ['MEM.TXT', 'MEMC.TXT'], 'img=build/m9d/m9d2-mem-pb.img'),
    ('vga-pb-edit', 'pb286', 'vga', [], 60, 0, [], 'img=build/m9d/m9d2-edit-pb.img'),
    ('vga-pb-wins', 'pb286', 'vga', [], 200, 0, ['DBOX.LOG'], 'img=build/m9d/m9d2-wbox-pb.img'),
    # dual display: a CGA primary and an MDA secondary (86Box gfxcard_2): MODE MONO must make the MDA the display (40:63 = 3B4, text in B000:0), MODE CO80 must bring the CGA back
    ('dual', 'ami286', 'cga', aut('MODE MONO', 'ECHO C1 DUAL: MONO LINE', 'DEBUG < DUMP.SCR > D1.TXT', 'MODE CO80', 'ECHO C1 DUAL: COLOUR LINE', 'DEBUG < DUMP.SCR > D2.TXT', 'DIR D*.TXT'), 90, 0, ['D1.TXT', 'D2.TXT'], 'video2=mda'),
    # the regression rows: the same two machines with the VGA card (the 86Box ATI-class VGA ROM owns INT 10h); the same DOS content
    ('vga-ami-modetests', 'ami286', 'vga', aut('ATLTEST /R', 'F1TEST', 'DIR *.LOG'), 200, 0, ['ATLTEST.LOG', 'F1TEST.LOG'], None),
    ('vga-pb-modetests',  'pb286',  'vga', aut('ATLTEST /R', 'F1TEST', 'DIR *.LOG'), 220, 0, ['ATLTEST.LOG', 'F1TEST.LOG'], None),
    ('vga-ami-boot',  'ami286', 'vga', aut('VER', 'DIR \\ /W'), 60, 6, [], None),
    ('vga-pb-boot',   'pb286',  'vga', aut('VER', 'DIR \\ /W'), 70, 6, [], None),
    ('vga-ami-qb1',   'ami286', 'vga', aut('QBASIC /RUN GFX1.BAS'), 110, 0, [], None),
]


def ps(args, timeout):
    return subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(ROOT / 'tools/c1/run-86box-c1.ps1')] + args, capture_output=True, text=True, timeout=timeout)


def prepare_media():
    BUILD.mkdir(parents=True, exist_ok=True)
    med = BUILD / 'media'
    med.mkdir(exist_ok=True)
    need = []
    for src, name in ((RETRO / 'Disk2.img', 'MODE.CO_'), (RETRO / 'Disk1.img', 'QBASIC.EXE'), (RETRO / 'Disk1.img', 'DEBUG.EXE')):
        dst = med / name
        if not dst.exists():
            if not src.exists():
                return None, f'could-not-run: {src} missing'
            r = subprocess.run([sys.executable, str(ROOT / 'tools/fatput.py'), 'get', str(src), name, str(dst)], capture_output=True, text=True)
            if r.returncode or not dst.exists():
                return None, f'could-not-run: cannot extract {name}: {r.stderr[-200:]}'
    for n, t in BAS.items():
        (med / n).write_bytes(t.encode('ascii'))
    for n in ('ATLTEST.COM', 'F1TEST.COM'):
        if not (BUILD / n).exists():
            return None, f'could-not-run: build/c1/{n} missing (nasm -f bin tools/benchkit/*.asm)'
    for p in (BASE, EXPAND, NVR):
        if not p.exists():
            return None, f'could-not-run: {p} missing'
    return med, ''


def run_one(sc, med):
    name, machine, video, auto, secs, pre, gets, variant = sc
    variant = variant or ''
    disk = BUILD / f'{name}.img'
    cfgsys = 'FILES=30|BUFFERS=10|STACKS=9,256'
    for a_ in list(auto):
        if a_.startswith('CONFIG='):
            cfgsys = a_[7:]
            auto = [x for x in auto if x != a_]
    if variant.startswith('img='):                      # a ready-made stage image of the main tree (read only: copied)
        src = MAIN / variant[4:]
        if not src.exists():
            return name, 'COULD-NOT-RUN', f'{src} missing'
        shutil.copyfile(src, disk)
    else:
        r = subprocess.run([sys.executable, str(ROOT / 'tools/m9c/mkhd.py'), str(disk), str(BASE),
                            '--text', 'AUTOEXEC.BAT=' + '|'.join(auto), '--text', 'CONFIG.SYS=' + cfgsys,
                            '--put', f'MODE.CO_={med / "MODE.CO_"}', '--put', f'EXPAND.EXE={EXPAND}', '--put', f'QBASIC.EXE={med / "QBASIC.EXE"}', '--put', f'DEBUG.EXE={med / "DEBUG.EXE"}',
                            '--put', f'ATLTEST.COM={BUILD / "ATLTEST.COM"}', '--put', f'F1TEST.COM={BUILD / "F1TEST.COM"}'] +
                           sum([['--put', f'{n}={med / n}'] for n in BAS], []), capture_output=True, text=True)
        if r.returncode:
            return name, 'COULD-NOT-RUN', 'mkhd: ' + r.stderr[-200:]
    args = ['-Name', name, '-Video', video, '-Machine', machine, '-Mem', '2048' if machine == 'pb286' else '4096', '-Disk', str(disk), '-Nvr', str(NVR), '-Seconds', str(secs)]
    if pre:
        args += ['-PreShot', str(pre)]
    if machine == 'ami286':
        args += ['-Rom', 'AMIC206.BIN']
    if variant.startswith('video2='):
        args += ['-Video2', variant[7:]]
    try:
        p = ps(args, secs + 400)
    except subprocess.TimeoutExpired:
        return name, 'COULD-NOT-RUN', 'timeout'
    vm = BUILD / f'vm-{name}'
    OUT.mkdir(parents=True, exist_ok=True)
    got = []
    for f, dst in (('shot.png', f'{name}.png'), ('shot0.png', f'{name}-post.png')):
        if (vm / f).exists():
            shutil.copyfile(vm / f, OUT / dst)
            got.append(dst)
    for g in gets:
        rr = subprocess.run([sys.executable, str(ROOT / 'tools/fatput.py'), 'get', str(vm / 'disk.img'), g, str(OUT / f'{name}-{g}')], capture_output=True, text=True)
        if (OUT / f'{name}-{g}').exists():
            got.append(f'{name}-{g}')
    if not (vm / 'shot.png').exists():
        return name, 'COULD-NOT-RUN', 'no screenshot: ' + (p.stdout + p.stderr)[-300:]
    shutil.copyfile(vm / '86box.cfg', OUT / f'{name}-86box.cfg')
    return name, 'RAN', ' '.join(got)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--list', action='store_true')
    ap.add_argument('--only', default='')
    ap.add_argument('--jobs', type=int, default=3)
    a = ap.parse_args()
    rows = [s for s in SCEN if re.search(a.only, s[0])]
    if a.list:
        for s in rows:
            print(s[0], s[1], s[2], s[4])
        print(f'# {len(rows)} scenarios')
        return 0
    med, why = prepare_media()
    if med is None:
        print('COULD-NOT-RUN', why)
        return 2
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as ex:
        for name, st, info in ex.map(lambda s: run_one(s, med), rows):
            print(f'{st:14} {name:16} {info}', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
