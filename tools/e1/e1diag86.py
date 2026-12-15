#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""The E1 diagnostic test build (-DE1DIAG, src/core/e1diag.asm, D232) in 86Box pb286, both ways: python tools/e1/e1diag86.py [--out DIR] [--only NAME]

For each variant: build boards/pb686 with its defines (this tree's build/pb686, a fixture: tools/build.py refuses any define in a release), copy the
COMBINED image, stage a private VM with tools/serial/vm86.py stage() (COM1 on a named pipe that 86Box serves), read COM1 as the pipe's client until the
variant's stop line appears or its time is up, kill the VM by its PID. The COM1 text goes to <out>/<name>.log.
  normal            -DE1DIAG                     T1 two PASS lines; one whole cycle (to the SUM T5b d=2 line) with no MISMATCH, NMI or LATCH line after T1,
                                                 and T5b not EARLY on every loop (early < it for each variant)
  red-corrupt       -DE1DIAG -DBUG_E1D_CORRUPT   a MISMATCH line with T=3 R=B
  red-alias         -DE1DIAG -DBUG_E1D_ALIAS     a MISMATCH line with T=2 and el=A or el=S
  red-noa20         -DE1DIAG -DBUG_E1D_NOA20     a MISMATCH line with T=5 and el=O (the write at FFFF:FC10 wrapped to 0000:FC00)
  red-noa20b        -DE1DIAG -DBUG_E1D_NOA20B    T5b without the open (D233): every loop of every variant EARLY (early = it on all three SUM T5b lines)
  banks             -DE1DIAG -DE1D_BANKS         the D233 follow-up build, waits cut to 18/36/54 ticks: 12 T4K lines (2 patterns x 3 waits x 2 banks), each with
                                                 no NMI and no offset, and one whole cycle with no MISMATCH, NMI or LATCH line after T1
  red-fakepar       ... -DBUG_E1D_FAKEPAR        the same with a parity NMI injected at offset 7Ch of every block of bank 1: each bank=1 T4K line says
                                                 nmi-in-loop=512 other=0 and offset 07C:512 only; each bank=0 line says none
  (the last three also take -DE1D_A20N=1000, so T5 and T5b run 1,000 loops each)
  D235 (AR-54): normal, banks and red-fakepar also need the TT line (counters 0-2 against the RTC) and the TC2 line (counter 2's gate and output, 1,000 runs)
  to end PASS, and red-fakepar a T4K-MAP line "off=07C blocks: 200-3FF" for each bank 1 pass and none for bank 0.
  red-c2gate        -DE1DIAG -DBUG_E1D_C2GATE    counter 2's gate never opened: the TT line FAILs with c2 out/s 0, and TC2 FAILs with C=1000
  red-c2stuck       -DE1DIAG -DBUG_E1D_C2STUCK   bit 3 of counter 2's count always read 0: TC2 FAILs with stuck-bits=08
86Box has no parity or IOCHK model: an NMI or latch path is not exercised here beyond T1's injected one. Exit 0 every variant as expected, 1 otherwise,
2 could not run."""
import argparse, os, pathlib, re, shutil, subprocess, sys, threading, time
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tools' / 'serial'))
import vm86

VARIANTS = [
    ('normal', ['-DE1DIAG'], 2700, rb'E1D [0-9:]+ c=1 SUM T5b d=2'),
    ('red-corrupt', ['-DE1DIAG', '-DBUG_E1D_CORRUPT'], 600, rb'MISMATCH T=3 R=B'),
    ('red-alias', ['-DE1DIAG', '-DBUG_E1D_ALIAS'], 600, rb'MISMATCH T=2 R=. pat=[0-9A-F]{4} el=[AS]'),
    ('red-noa20', ['-DE1DIAG', '-DBUG_E1D_NOA20'], 1500, rb'MISMATCH T=5 R=X pat=[0-9A-F]{4} el=O'),
    ('red-noa20b', ['-DE1DIAG', '-DBUG_E1D_NOA20B', '-DE1D_A20N=1000'], 1500, rb'E1D [0-9:]+ c=1 SUM T5b d=2'),
    ('banks', ['-DE1DIAG', '-DE1D_BANKS', '-DE1D_KW1=18', '-DE1D_KW2=36', '-DE1D_KW3=54', '-DE1D_A20N=1000'], 1500, rb'E1D [0-9:]+ c=1 SUM T5b d=2'),
    ('red-fakepar', ['-DE1DIAG', '-DE1D_BANKS', '-DBUG_E1D_FAKEPAR', '-DE1D_KW1=18', '-DE1D_KW2=36', '-DE1D_KW3=54', '-DE1D_A20N=1000'], 1500,
     rb'E1D [0-9:]+ c=1 SUM T5b d=2'),
]
VARIANTS += [
    ('red-c2gate', ['-DE1DIAG', '-DBUG_E1D_C2GATE'], 600, rb'E1D [0-9:]+ c=1 TC2 1000 runs'),
    ('red-c2stuck', ['-DE1DIAG', '-DBUG_E1D_C2STUCK'], 600, rb'E1D [0-9:]+ c=1 TC2 1000 runs'),
]
K_NONE = 'nmi-in-loop=0 other=0 offsets(byte:count): none'
K_FAKE = 'nmi-in-loop=512 other=0 offsets(byte:count): 07C:512'


def build(defs):
    env = dict(os.environ, ATLAS_NASM_DEFS=' '.join(defs))
    r = subprocess.run([sys.executable, 'tools/build.py', 'boards/pb686'], cwd=ROOT, env=env, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit('COULD-NOT-RUN: build %s failed: %s' % (' '.join(defs), (r.stdout + r.stderr)[-300:]))
    return (ROOT / 'build' / 'pb686' / 'ATLAS286-PB686-CANDIDATE-NOT-BURNED-COMBINED.BIN').read_bytes()


def run(name, img, secs, stop, out):
    work = pathlib.Path(out) / ('vm-' + name)
    work.mkdir(parents=True, exist_ok=True)
    rom = work / 'combined.bin'
    rom.write_bytes(img)
    pipe = 'atlas-e1diag-%s-%d' % (name, os.getpid())
    vm = work / 'vm'
    vm86.stage('pb286', str(rom), vm, pipe, mem=2048, pipe_mode=1, nvr=str(ROOT / 'build' / 'm8' / 'def-nofd.nvr'))
    p = subprocess.Popen([vm86.EMU, '-P', str(vm), '-R', str(vm / 'roms'), '-N', '-L', str(vm / '86box.log')])
    got = bytearray()
    path = vm86.PIPEPFX + pipe
    f = None
    t_end = time.time() + secs
    try:
        while f is None and time.time() < t_end:
            try:
                f = open(path, 'r+b', buffering=0)
            except OSError:
                time.sleep(0.5)
        if f is None:
            return None, 'the pipe never opened'
        def rd():
            try:
                while True:
                    b = f.read(1)
                    if not b:
                        break
                    got.extend(b)
            except OSError:
                pass
        th = threading.Thread(target=rd, daemon=True)
        th.start()
        while time.time() < t_end:
            time.sleep(2)
            if re.search(stop, bytes(got)):
                time.sleep(3)
                break
    finally:
        if p.poll() is None:
            p.kill()
        try:
            f and f.close()
        except OSError:
            pass
    (pathlib.Path(out) / (name + '.log')).write_bytes(bytes(got))
    return bytes(got), ''


def t5b(lines):
    """-> {variant: (it, early)} from the SUM T5b lines"""
    out = {}
    for l in lines:
        m = re.search(r'SUM T5b d=(\d) it=(\d+) early=(\d+)', l)
        if m:
            out[int(m.group(1))] = (int(m.group(2)), int(m.group(3)))
    return out


def judge(name, text, stop):
    lines = text.decode('latin-1').replace('\r', '').split('\n')
    if name in ('normal', 'banks', 'red-fakepar'):
        t1 = [l for l in lines if ' T1 ' in l and l.rstrip().endswith('PASS')]
        cyc = [i for i, l in enumerate(lines) if re.search(stop.decode(), l)]
        if len(t1) != 2 or not cyc:
            return False, 'T1 PASS lines %d, a whole cycle %s' % (len(t1), bool(cyc))
        first = lines[:cyc[0] + 1]
        tt = [l.rstrip() for l in first if ' TT 60 RTC s:' in l]
        tc = [l.rstrip() for l in first if ' TC2 1000 runs' in l]
        if len(tt) != 1 or len(tc) != 1 or not tt[0].endswith('PASS') or not tc[0].endswith('PASS'):
            return False, 'TT %s | TC2 %s' % (tt[:1], tc[:1])
        e = t5b(first)
        if sorted(e) != [0, 1, 2] or any(it == 0 or ea == it for it, ea in e.values()):
            return False, 'T5b SUM (it, early) %s' % e
        bad = [l for l in first if re.search(r'MISMATCH|LATCH|NMI 61h', l) and 'T=1' not in l]
        if name == 'normal':
            return not bad, 'T5b (it, early) %s; first cycle clean: %s' % (e, bad[:3] or 'yes')
        k = [l.rstrip() for l in first if ' T4K bank=' in l]
        b0 = [l for l in k if ' T4K bank=0 ' in l]
        b1 = [l for l in k if ' T4K bank=1 ' in l]
        if len(b0) != 6 or len(b1) != 6:
            return False, 'T4K lines bank 0: %d, bank 1: %d (6 each)' % (len(b0), len(b1))
        if name == 'banks':
            bad += [l for l in k if not l.endswith(K_NONE)]
            return not bad, '12 T4K lines, T5b (it, early) %s; clean: %s' % (e, bad[:3] or 'yes')
        ok0 = all(l.endswith(K_NONE) for l in b0)
        ok1 = all(l.endswith(K_FAKE) for l in b1)
        m0 = [l.rstrip() for l in first if ' T4K-MAP bank=0 ' in l]
        m1 = [l.rstrip() for l in first if ' T4K-MAP bank=1 ' in l]
        okm = not m0 and len(m1) == 6 and all(l.endswith(' off=07C blocks: 200-3FF') for l in m1)
        return ok0 and ok1 and okm, 'bank 0 lines all none: %s; bank 1 lines all 07C:512: %s; map bank 0 none, bank 1 6 x 200-3FF: %s; e.g. %s' % (
            ok0, ok1, okm, (m1 or b1)[0][-60:])
    if name in ('red-c2gate', 'red-c2stuck'):
        tt = [l.rstrip() for l in lines if ' TT 60 RTC s:' in l]
        tc = [l.rstrip() for l in lines if ' TC2 1000 runs' in l]
        if len(tt) != 1 or len(tc) != 1:
            return False, 'TT %s | TC2 %s' % (tt[:1], tc[:1])
        if name == 'red-c2gate':
            ok = tt[0].endswith('FAIL') and 'least=0 most=0 seconds' in tt[0] and ' C=1000 ' in tc[0] and tc[0].endswith('FAIL')
        else:
            ok = 'stuck-bits=08' in tc[0] and tc[0].endswith('FAIL') and tt[0].endswith('PASS')
        return ok, '%s | %s' % (tt[0][-90:], tc[0][-110:])
    if name == 'red-noa20b':
        e = t5b(lines)
        ok = sorted(e) == [0, 1, 2] and all(it > 0 and ea == it for it, ea in e.values())
        return ok, 'T5b SUM (it, early) %s' % e
    hit = [l for l in lines if re.search(stop.decode(), l)]
    return bool(hit), (hit[0][:160] if hit else 'no %s line' % stop.decode())


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--out', default=os.path.join(__import__('tempfile').gettempdir(), 'atlas286-e1diag-86box'))
    ap.add_argument('--only', action='append')
    a = ap.parse_args()
    pathlib.Path(a.out).mkdir(parents=True, exist_ok=True)
    nvr = ROOT / 'build' / 'm8' / 'def-nofd.nvr'      # D250 item 11: a derived input (tools/m8/mknvr.py), made here when absent: the premerge starts each job with an empty build/
    if not nvr.is_file():
        subprocess.run([sys.executable, str(ROOT / 'tools' / 'm8' / 'mknvr.py')], capture_output=True, text=True)
    if not nvr.is_file():
        print('COULD-NOT-RUN all          %s is missing and tools/m8/mknvr.py did not make it' % nvr); sys.exit(2)
    rc = 0
    for name, defs, secs, stop in VARIANTS:
        if a.only and name not in a.only:
            continue
        img = build(defs)
        text, why = run(name, img, secs, stop, a.out)
        if text is None:
            print('COULD-NOT-RUN %-12s %s' % (name, why)); rc = max(rc, 2); continue
        ok, det = judge(name, text, stop)
        print('%s %-12s %s | %s' % ('PASS' if ok else 'FAIL', name, ' '.join(defs), det), flush=True)
        if not ok:
            rc = 1
    sys.exit(rc)


if __name__ == '__main__':
    main()
