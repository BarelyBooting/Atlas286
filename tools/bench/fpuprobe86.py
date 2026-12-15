#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Diagnosis (E): which instruction of FPUID's presence test stops 86Box when the VM has no 287 / a 287?  Own code; one private VM at a time.

  python tools/bench/fpuprobe86.py --rom COMBINED.BIN [--fpu none|287] [--seconds 90]

Boots a tiny DOS disk whose AUTOEXEC runs FPUPROBE.COM (tools/benchkit/fpuprobe.asm), which announces every step on COM1; this script reads the named pipe and prints
what arrived.  The last letter before silence is the instruction that did not return.
"""
import argparse, os, pathlib, shutil, subprocess, sys, time

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tools' / 'serial'))
import vm86, fatput

BASE = pathlib.Path(os.environ.get('E1_WORK', os.path.join(__import__('tempfile').gettempdir(), 'atlas286-e1-work'))) / 'base-dos.img'      # the E1 work directory (tools/e1/e1lib.py WORK), D197
NASM = r'C:\Program Files\NASM\nasm.exe'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--rom', required=True)
    ap.add_argument('--fpu', default='none')
    ap.add_argument('--seconds', type=int, default=90)
    ap.add_argument('--marked-fpuid', action='store_true', help='probe the real FPUID source, instrumented by tools/bench/fpuid_marked.py')
    ap.add_argument('--variant-k', action='store_true', help='with --marked-fpuid: read the status byte into a register before testing it')
    ap.add_argument('--quiet', action='store_true')
    ap.add_argument('--dosout', action='store_true', help='assemble with -DDOSOUT (banner through INT 21h before FNINIT, like FPUID)')
    ap.add_argument('--machine', default='pb286')
    ap.add_argument('--dir', default=str(ROOT / 'build' / 'benchkit' / 'fpuprobe'))
    o = ap.parse_args()
    d = pathlib.Path(o.dir) / o.fpu
    d.mkdir(parents=True, exist_ok=True)
    com = d / 'FPUPROBE.COM'
    nv = subprocess.run([NASM, '-v'], capture_output=True, text=True).stdout.strip().splitlines()[0]   # full path only; anything but 3.02 is a stop
    print('assembler:', NASM, '->', nv)
    if 'version 3.02' not in nv:
        raise SystemExit('RULING NEEDED: ' + NASM + ' is not NASM 3.02: ' + nv)
    src = ROOT / 'tools' / 'benchkit' / 'fpuprobe.asm'
    if o.marked_fpuid:
        src = d / 'fpuid_marked.asm'
        subprocess.run([sys.executable, str(ROOT / 'tools' / 'bench' / 'fpuid_marked.py'), str(src)] + (['k'] if o.variant_k else []), check=True)
    subprocess.run([NASM, '-f', 'bin'] + (['-DDOSOUT'] if o.dosout else []) + ['-o', str(com), str(src)], check=True)
    img = d / 'disk.img'
    shutil.copy(BASE, img)
    sys.argv = ['fatput', 'put']
    fat = fatput.Fat(str(img))
    fat.put('FPUPROBE.COM', com.read_bytes())
    fat.put('AUTOEXEC.BAT', b'@ECHO OFF\r\nFPUPROBE\r\n')
    fat.put('CONFIG.SYS', b'FILES=20\r\n')
    pipe = 'fpuprobe-%d' % os.getpid()
    vm = d / 'vm'
    nvr = ROOT / 'build' / 'benchkit' / 'def-nofd.nvr'
    vm86.stage(o.machine, o.rom, vm, pipe, pipe_mode=1, disk=str(img), nvr=str(nvr) if nvr.exists() else None)
    if o.fpu != 'none':
        cfg = vm / '86box.cfg'
        t = cfg.read_text().replace('[Machine]\n', '[Machine]\nfpu_type = %s\n' % o.fpu, 1).replace('[Machine]\r\n', '[Machine]\r\nfpu_type = %s\r\n' % o.fpu, 1)
        cfg.write_text(t)
    p = subprocess.Popen([vm86.EMU, '-P', str(vm), '-R', str(vm / 'roms'), '-N', '-L', str(vm / '86box.log')])
    got = b''
    try:
        sys.argv = ['x']
        spec = __import__('importlib.util').util.spec_from_file_location('rs232_suite', str(ROOT / 'tools' / 'serial' / 'rs232-suite.py'))
        m = __import__('importlib.util').util.module_from_spec(spec); sys.modules['rs232_suite'] = m; spec.loader.exec_module(m)
        clk = m.RealClock()
        ep = m.PipeEndpoint(pipe, clk, 60)
        t_end = time.time() + o.seconds
        t0 = time.time()
        while time.time() < t_end:
            chunk = ep.read(0.5)
            if chunk and not o.quiet:
                print('%.1fs %r' % (time.time() - t0, chunk))
            got += chunk
            if got.endswith(b'.') or (o.marked_fpuid and got.endswith(b'j')):
                break
    finally:
        try:
            sys.path.insert(0, str(ROOT / 'tools' / 'e1'))
            import e1lib
            h = e1lib.find_window(p.pid)
            if h:
                e1lib.park(h); time.sleep(1)
                png = d / 'stall.png'
                e1lib.shot(h, str(png))
                print('screenshot:', png)
                print(e1lib.screen_text(png))
        except Exception as e:
            print('no screenshot:', e)
        p.kill()
    txt = got.decode('latin1', 'replace')
    i = txt.rfind('a')
    probe = txt[i:] if i >= 0 else ''
    if o.marked_fpuid:
        print('FPUID stages (a entry, b banner, c fninit, d settle, e fnstsw, f tested, g present, h NONE, i flushed, j exit): ' + probe)
        return
    print('fpu=%s  probe stream: %r' % (o.fpu, probe))
    print('last step reached:', probe[-1:] if probe else 'none (never started)', '(a start, m msw, b fninit, c settle, d fnstsw, e fnstcw, . done)')


if __name__ == '__main__':
    main()
