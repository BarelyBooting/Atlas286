#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run bench-host.py end to end against a private 86Box VM (E evidence) (own code).  Reuses tools/serial/vm86.py (stage) unchanged.

  python tools/bench/run86.py --disk IMG --rom COMBINED.BIN --run-dir build/benchkit/e-run1 [--machine pb286] [--fixtures] [--max-resets 6] [-- extra bench-host args]

One VM at a time, in its own directory, killed by its own PID only.  86Box exposes COM1 as a named pipe; bench-host connects to it exactly as it would to COM6.
E-ONLY STAND-IN FOR THE HUMAN: when bench-host prints "HARD HANG: power-cycle/reset now" this script waits 20 s, kills ITS OWN 86Box, copies the guest disk (the card
state: markers, logs) aside and starts a new VM on that disk with the same pipe name; bench-host runs with --pipe-reconnect.  That is what a person pressing Reset does on
the bench (the disk keeps its state, the machine starts from POST).  Every reset is logged to resets.log.
Afterwards the disk image is read back (read only) and \\RESULTS is extracted for bench-host --verify-card.  86Box has no real UART timing, no real 8042 and no physical
keyboard: it is not iron evidence.
"""
import argparse, os, pathlib, shutil, subprocess, sys, threading, time

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / 'tools' / 'serial'))
import vm86


def start_vm(machine, rom, vm, pipe, disk, nvr, mem, fpu='none'):
    vm86.stage(machine, rom, vm, pipe, mem=mem, pipe_mode=1, disk=disk, nvr=nvr if nvr and os.path.exists(nvr) else None)
    if fpu != 'none':
        cfg = vm / '86box.cfg'
        t = cfg.read_text()
        for sep in (chr(13) + chr(10), chr(10)):
            if '[Machine]' + sep in t:
                cfg.write_text(t.replace('[Machine]' + sep, '[Machine]' + sep + 'fpu_type = ' + fpu + sep, 1)); break
    # M12 S1GEOM: the hard-disk geometry (one place: tools/hdgeom.json) is set by vm86.stage from the disk size; the M12 ROM (D43) fails a CHS-only ATA disk closed, and 86Box reports LBA only for heads > 16 or cylinders >= 1024.
    return subprocess.Popen([vm86.EMU, '-P', str(vm), '-R', str(vm / 'roms'), '-N', '-L', str(vm / '86box.log')])


def main():
    argv = sys.argv[1:]
    rest = []
    if '--' in argv:
        i = argv.index('--'); argv, rest = argv[:i], argv[i + 1:]
    ap = argparse.ArgumentParser()
    ap.add_argument('--disk', required=True)
    ap.add_argument('--rom', required=True)
    ap.add_argument('--run-dir', required=True)
    ap.add_argument('--machine', default='pb286')
    ap.add_argument('--nvr', default=str(ROOT / 'build' / 'benchkit' / 'def-nofd.nvr'))
    ap.add_argument('--fixtures', action='store_true')
    ap.add_argument('--mem', type=int, default=None)
    ap.add_argument('--max-resets', type=int, default=6)
    ap.add_argument('--fpu', default='none', help='none or 287: fpu_type of the VM')
    o = ap.parse_args(argv)
    run = pathlib.Path(o.run_dir); run.mkdir(parents=True, exist_ok=True)
    vm = run / 'vm'
    pipe = 'm12-bench-%d' % os.getpid()
    p = start_vm(o.machine, o.rom, vm, pipe, o.disk, o.nvr, o.mem, o.fpu)
    print('86Box pid', p.pid, 'vm', vm, 'pipe', pipe, flush=True)
    cmd = [sys.executable, '-u', str(ROOT / 'tools' / 'bench' / 'bench-host.py'), '--port', 'pipe:' + pipe, '--out', str(run / 'bench'), '--rom-image', o.rom,
           '--target', '86box-' + o.machine, '--pipe-reconnect'] + (['--fixtures'] if o.fixtures else []) + rest
    print(' '.join(cmd), flush=True)
    host = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    hang = threading.Event()
    def pump():
        for ln in host.stdout:
            print(ln.rstrip(), flush=True)
            if 'HARD HANG' in ln:
                hang.set()
    th = threading.Thread(target=pump, daemon=True); th.start()
    resets = 0
    log = open(run / 'resets.log', 'a')
    try:
        while host.poll() is None:
            if hang.wait(1.0):
                hang.clear()
                if resets >= o.max_resets:
                    print('run86: max resets reached, leaving the hang to the host timeout', flush=True)
                    continue
                resets += 1
                time.sleep(20)
                msg = 'reset %d: killing own 86Box pid %d and starting it again on the same disk (E stand-in for the human reset) at %s' % (resets, p.pid, time.strftime('%H:%M:%S'))
                print('run86:', msg, flush=True); log.write(msg + '\n'); log.flush()
                p.kill(); p.wait()
                time.sleep(2)
                keep = run / ('disk-after-reset%d.img' % resets)
                shutil.copy(vm / 'disk.img', keep)
                p = start_vm(o.machine, o.rom, vm, pipe, str(keep), o.nvr, o.mem, o.fpu)
        rc = host.returncode
    finally:
        if p.poll() is None:
            p.kill()
        time.sleep(2)
    out = run / 'card-RESULTS'
    ex = subprocess.run([sys.executable, str(ROOT / 'tools' / 'benchkit' / 'extract_tree.py'), str(vm / 'disk.img'), str(out), 'RESULTS'], capture_output=True, text=True)
    print(ex.stdout.strip(), ex.stderr.strip()[-300:])
    sys.exit(rc)


if __name__ == '__main__':
    main()
