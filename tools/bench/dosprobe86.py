#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run a small DOS batch in a private 86Box VM and bring the disk back (E, own code): for settling questions about COMMAND.COM 6.22 behaviour before a batch is trusted.

  python tools/bench/dosprobe86.py --rom COMBINED.BIN --batch T.BAT [--put DEST=HOSTFILE ...] [--mkdir DIR ...] [--seconds 40] --out DIR

AUTOEXEC.BAT on the base DOS image calls \\T.BAT; after --seconds the VM (own PID only) is killed and the root of the image is extracted to --out (read only).
"""
import argparse, os, pathlib, shutil, subprocess, sys, time

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tools' / 'serial'))
import vm86, fatput

BASE = pathlib.Path(os.environ.get('E1_WORK', os.path.join(__import__('tempfile').gettempdir(), 'atlas286-e1-work'))) / 'base-dos.img'      # the E1 work directory (tools/e1/e1lib.py WORK), D197
MEDIA = pathlib.Path(os.environ.get('ATLAS_DOS622_MEDIA', r'<set ATLAS_DOS622_MEDIA: retail MS-DOS 6.22 disks are not distributed>'))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--rom', required=True)
    ap.add_argument('--batch', required=True)
    ap.add_argument('--put', action='append', default=[])
    ap.add_argument('--mkdir', action='append', default=[])
    ap.add_argument('--seconds', type=int, default=40)
    ap.add_argument('--out', required=True)
    ap.add_argument('--machine', default='pb286')
    ap.add_argument('--fpu', default='none', help='none or 287: fpu_type in the VM [Machine] section')
    o = ap.parse_args()
    out = pathlib.Path(o.out); out.mkdir(parents=True, exist_ok=True)
    img = out / 'disk.img'
    shutil.copy(BASE, img)
    sys.argv = ['fatput', 'put']
    fat = fatput.Fat(str(img))
    for d in o.mkdir:
        parts = [p for p in d.replace('\\', '/').split('/') if p]
        for k in range(1, len(parts) + 1):
            fat.mkdir('/'.join(parts[:k]))
    for item in o.put:
        dest, host = item.split('=', 1)
        parts = [p for p in dest.replace('\\', '/').split('/') if p]
        for k in range(1, len(parts)):
            fat.mkdir('/'.join(parts[:k]))
        fat.put('/'.join(parts), pathlib.Path(host).read_bytes())
    sys.argv = ['fatput', 'ls']
    d1 = fatput.Fat(str(MEDIA / 'Disk1.img'))
    sys.argv = ['fatput', 'put']
    for n in ('DEBUG.EXE', 'CHKDSK.EXE'):
        fat.put(n, d1.get(n))
    fat.put('T.BAT', pathlib.Path(o.batch).read_bytes())
    fat.put('AUTOEXEC.BAT', b'@ECHO OFF\r\nPATH \\\r\nCALL \\T.BAT\r\n')
    fat.put('CONFIG.SYS', b'FILES=20\r\n')
    vm = out / 'vm'
    nvr = ROOT / 'build' / 'benchkit' / 'def-nofd.nvr'
    vm86.stage(o.machine, o.rom, vm, 'dosprobe-%d' % os.getpid(), pipe_mode=1, disk=str(img), nvr=str(nvr) if nvr.exists() else None)
    if o.fpu != 'none':
        cfg = vm / '86box.cfg'
        t = cfg.read_text()
        for nl in ('\r\n', '\n'):
            if '[Machine]' + nl in t:
                t = t.replace('[Machine]' + nl, '[Machine]' + nl + 'fpu_type = ' + o.fpu + nl, 1)
                break
        cfg.write_text(t)
    p = subprocess.Popen([vm86.EMU, '-P', str(vm), '-R', str(vm / 'roms'), '-N', '-L', str(vm / '86box.log')])
    try:
        time.sleep(o.seconds)
    finally:
        p.kill()
    time.sleep(2)
    res = out / 'files'
    subprocess.run([sys.executable, str(ROOT / 'tools' / 'benchkit' / 'extract_tree.py'), str(vm / 'disk.img'), str(res), 'D1'], capture_output=True)
    sys.argv = ['fatput', 'ls']
    r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'fatput.py'), 'ls', str(vm / 'disk.img'), 'D1'], capture_output=True, text=True)
    print('D1 files:', [x.split()[0] for x in r.stdout.splitlines() if x.strip()][2:])
    for f in ('OUT.TXT',):
        sys.argv = ['fatput', 'ls']
        fat2 = fatput.Fat(str(vm / 'disk.img'))
        try:
            (out / f).write_bytes(fat2.get(f))
            print('--- %s' % f)
            print((out / f).read_bytes().decode('latin1'))
        except Exception as e:
            print('no %s: %s' % (f, e))


if __name__ == '__main__':
    main()
