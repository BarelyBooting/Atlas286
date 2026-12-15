#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""Stage and run a PRIVATE 86Box VM with the guest COM1 on a Windows named pipe, for tools/serial/rs232-suite.py.

  python tools/serial/vm86.py ami286 [--rom PATH] [--seconds N] [--name DIR] -- <rs232-suite args>

Own VM directory under build/serial-vm-MACHINE (never the run dir other tools use). The ROM image is COPIED first, so a concurrent rebuild
cannot change it. 86Box only: no real UART, no baud-rate timing (the pipe is not rate limited), no parity model. The VM is killed by its own PID only.
"""
import os, sys, time, subprocess, shutil, argparse, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import hdgeom
import toolpaths
EMU = toolpaths.emu86()      # M14 T8: ATLAS_86BOX / ATLAS_86BOX_ROMS override the defaults
BS = chr(92)
PIPEPFX = BS * 2 + '.' + BS + 'pipe' + BS
ROMS = toolpaths.roms86()

DISK_CFG = """
[Storage controllers]
hdc = ide_isa

[Hard disks]
hdd_01_fn = disk.img
hdd_01_ide_channel = 0:0
hdd_01_parameters = {geom}, 0, ide
hdd_01_speed = 1997_5400rpm
"""


def stage(machine, rom, vm, pipe, mem=None, pipe_mode=1, disk=None, nvr=None):
    if vm.exists():      # M15: folders here can carry the Windows read-only attribute (WinError 5 on rmdir; the K2 rehearsal's VOID fault run): clear it and retry
        def _ro(func, path, exc):
            if not isinstance(exc, PermissionError): raise exc
            os.chmod(path, 0o600); func(path)
        shutil.rmtree(vm, onexc=_ro) if sys.version_info >= (3, 12) else shutil.rmtree(vm, onerror=lambda f, q, ei: _ro(f, q, ei[1]))
    for d in ('roms/video', 'nvr', 'roms/machines/' + machine):
        (vm / d).mkdir(parents=True, exist_ok=True)
    shutil.copytree(ROMS + r'\video', vm / 'roms' / 'video', dirs_exist_ok=True)
    if machine == 'pb286':
        img = pathlib.Path(rom).read_bytes()
        assert len(img) == 65536, 'pb286 wants the 64 KB combined image'
        (vm / 'roms/machines/pb286/LB_V332P.BIN').write_bytes(img[0::2])      # U41 low/even
        (vm / 'roms/machines/pb286/HB_V332P.BIN').write_bytes(img[1::2])      # U40 high/odd
        mem = mem or 2048
    else:
        shutil.copy(rom, vm / 'roms/machines/ami286/AMIC206.BIN')
        mem = mem or 640
    cfg = f"""[General]
confirm_exit = 0
confirm_reset = 0
confirm_save = 0
language = system
vid_renderer = qt_software

[Machine]
machine = {machine}
mem_size = {mem}
cpu_use_dynarec = 0
time_sync = disabled

[Video]
gfxcard = vga

[Input devices]
keyboard_type = keyboard_at
mouse_type = none

[Sound]
sndcard = none

[Network]
net_01_link = 0

[Ports (COM & LPT)]
serial1_enabled = 1
serial1_device = pipe

[Named Pipe (COM) #1]
mode = {pipe_mode}
path = {PIPEPFX}{pipe}
"""
    if disk:
        shutil.copy(disk, vm / 'disk.img')
        cfg += DISK_CFG.format(geom=hdgeom.geom_for_file(disk))
    if nvr:
        shutil.copy(nvr, vm / 'nvr' / (machine + '.nvr'))
    (vm / '86box.cfg').write_text(cfg, encoding='ascii')

def main():
    argv = sys.argv[1:]
    rest = []
    if '--' in argv:
        i = argv.index('--'); argv, rest = argv[:i], argv[i + 1:]
    a = argparse.ArgumentParser()
    a.add_argument('machine', choices=['ami286', 'pb286'])
    a.add_argument('--rom', required=True, help='ami286: AMIC206.BIN (64 KB); pb286: the COMBINED 64 KB image')
    a.add_argument('--pipe', default=None)
    a.add_argument('--pipe-mode', type=int, default=1)
    a.add_argument('--vm', default=None)
    a.add_argument('--disk', default=None, help='raw DOS disk image (geometry from tools/hdgeom.json), COPIED into the VM dir')
    a.add_argument('--nvr', default=str(ROOT / 'build' / 'm8' / 'def-nofd.nvr'), help='128-byte CMOS image staged as nvr/<machine>.nvr (a fresh VM otherwise logs "CMOS checksum bad")')
    a.add_argument('--hold', type=float, default=0, help='only start the VM and keep it this many seconds (no suite)')
    o = a.parse_args(argv)
    pipe = o.pipe or 'atlas-serial-%s-%d' % (o.machine, os.getpid())
    vm = pathlib.Path(o.vm) if o.vm else ROOT / 'build' / ('serial-vm-' + o.machine)
    stage(o.machine, o.rom, vm, pipe, pipe_mode=o.pipe_mode, disk=o.disk, nvr=o.nvr if os.path.exists(o.nvr) else None)
    p = subprocess.Popen([EMU, '-P', str(vm), '-R', str(vm / 'roms'), '-N', '-L', str(vm / '86box.log')])
    print('86Box pid', p.pid, 'vm', vm, 'pipe', pipe, flush=True)
    rc = 2
    try:
        if o.hold:
            time.sleep(o.hold)
            print('pipes now:', [x for x in os.listdir(PIPEPFX) if 'atlas' in x.lower()])
            return
        cmd = [sys.executable, str(ROOT / 'tools' / 'serial' / 'rs232-suite.py'), '--port', 'pipe:' + pipe] + rest
        rc = subprocess.call(cmd)
    finally:
        if p.poll() is None:
            p.kill()
    sys.exit(rc)

if __name__ == '__main__':
    main()
