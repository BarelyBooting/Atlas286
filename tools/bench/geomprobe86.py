#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Which 86Box hard-disk geometry makes the M12 ROM (D43: ATA disk without LBA fails closed) accept the test disk?  (E, own code; one private VM, own PID only.)

  python tools/bench/geomprobe86.py --rom COMBINED.BIN --disk IMG --geom "63, 16, 1024" [--pad-mb 528]

Stages the VM like tools/serial/vm86.py, replaces hdd_01_parameters, optionally pads the COPY of the image with zeros up to --pad-mb, reads the POST mirror from COM1 and prints the
'ATA master' / 'Fixed disk 0' lines.  Nothing is booted from the disk: only POST text is read.
"""
import argparse, importlib.util, os, pathlib, re, shutil, subprocess, sys, time

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / 'tools' / 'serial'))
import vm86


def apply_geom(cfg_text, geom):
    """86box.cfg text with hdd_01_parameters replaced by `geom` when one is given; with no --geom the geometry vm86.stage took from tools/hdgeom.json stays"""
    if not geom: return cfg_text
    return re.sub(r'hdd_01_parameters = [^\r\n]*', 'hdd_01_parameters = %s, 0, ide' % geom, cfg_text)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--rom', required=True)
    ap.add_argument('--disk', required=True)
    ap.add_argument('--geom', default=None, help='spt, heads, cylinders to PROBE; default: the geometry vm86.stage takes from tools/hdgeom.json')
    ap.add_argument('--pad-mb', type=int, default=0)
    ap.add_argument('--seconds', type=int, default=25)
    ap.add_argument('--dir', default=str(ROOT / 'build' / 'benchkit' / 'geomprobe'))
    o = ap.parse_args()
    d = pathlib.Path(o.dir); d.mkdir(parents=True, exist_ok=True)
    img = d / 'disk.img'
    shutil.copy(o.disk, img)
    if o.pad_mb:
        with open(img, 'r+b') as f:
            f.truncate(o.pad_mb * 1024 * 1024)
    pipe = 'geom-%d' % os.getpid()
    vm = d / 'vm'
    nvr = ROOT / 'build' / 'benchkit' / 'def-nofd.nvr'
    vm86.stage('pb286', o.rom, vm, pipe, pipe_mode=1, disk=str(img), nvr=str(nvr) if nvr.exists() else None)
    cfg = vm / '86box.cfg'
    t = cfg.read_text()
    t = apply_geom(t, o.geom)
    cfg.write_text(t)
    p = subprocess.Popen([vm86.EMU, '-P', str(vm), '-R', str(vm / 'roms'), '-N', '-L', str(vm / '86box.log')])
    got = b''
    try:
        spec = importlib.util.spec_from_file_location('rs232_suite', str(ROOT / 'tools' / 'serial' / 'rs232-suite.py'))
        m = importlib.util.module_from_spec(spec); sys.modules['rs232_suite'] = m; spec.loader.exec_module(m)
        ep = m.PipeEndpoint(pipe, m.RealClock(), 60)
        t_end = time.time() + o.seconds
        while time.time() < t_end:
            got += ep.read(0.5)
            if b'Starting' in got or b'No bootable' in got:
                time.sleep(1); got += ep.read(0.5); break
    finally:
        p.kill()
    txt = got.decode('latin1', 'replace')
    for ln in txt.replace('\r', '').split('\n'):
        if 'ATA' in ln or 'IDE' in ln or 'Fixed disk' in ln or 'Starting' in ln or 'No bootable' in ln:
            print(ln)


if __name__ == '__main__':
    main()
