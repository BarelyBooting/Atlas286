# SPDX-License-Identifier: MIT
"""F-SER-1 (D293 item 2, D298): a POST check failure reported through hw_fail (src/core/hwchk.asm) must reach COM1 as its POSTERR line followed by ONE
text line, "POST check: <name> failed ...".  Found on iron 2026-11-02 (the CMOS size mismatch, M18 campaign g4) and in 86Box: COM1 got three lines,
"POST check: ", then the POSTERR line, then "<name> failed, carrying on", because hw_fail printed its prefix before post_say sent the serial line.
Evidence E (86Box, not iron).  Private VMs (tools/serial/vm86.stage), COM1 on a named pipe, each VM killed by its own PID, one VM at a time.

Trigger: the CMOS memory-size check (row DDh CMOSSZ, cmos_szchk), the one hw_fail path 86Box reaches on demand.  The VM's CMOS is the def-nofd image
(tools/m8/mknvr.py: harness.cmos_default, floppy 00h) with 17h/18h = 15360 KB and both checksums fixed; neither machine has that much extended RAM
(ami286 640 KB: 0 KB extended; pb286 2048 KB), so the stored size never equals the size found.

  S1  [machine] COM1 has the line "POSTERR DD N CMOSSZ" (the trigger fired; without it nothing below means anything)
  S2  [machine] the line right after it is the whole text line: "POST check: <name> failed (CMOS 15360 KB, found <n> KB), carrying on" (or ", continuing"),
      and no COM1 line is a fragment of it (a line that is only "POST check:" or that starts with "<name> failed")
  RED [machine] -DM18_NO_FSER1 (the M18 order: prefix, serial line, message): COM1 has the POSTERR line AND a line that is only "POST check:"
Usage: python tests/test_m18_fser1.py [ami286|pb286]     exit 1 on a FAIL or a RED not caught, 2 if 86Box or a build could not run."""
import sys, os, re, pathlib, subprocess, time, importlib.util, tempfile, shutil, json, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools' / 'serial')); sys.path.insert(0, str(ROOT / 'tools')); sys.path.insert(0, str(ROOT / 'tests'))
import vm86, relcheck
from harness import cmos_default, fix_sums

MACHINES = [a for a in sys.argv[1:] if a in ('ami286', 'pb286')] or ['ami286', 'pb286']
BOARD = {'ami286': '86box-neat', 'pb286': 'pb686'}
STORED_KB = 15360
SW = 'M18_NO_FSER1'
tally = collections.Counter()
WORK = pathlib.Path(tempfile.mkdtemp(prefix='fser1', dir=os.environ.get('M16_WORK') or None))


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', ' / '.join(str(msg).splitlines())[:400])


def red(name, ok, msg=''):
    tally['RED-CAUGHT' if ok else 'RED-MISSED'] += 1
    print('PASS RED' if ok else 'FAIL RED', name, '|', ' / '.join(str(msg).splitlines())[:400])


def cnr(why):
    print('COULD-NOT-RUN', why); shutil.rmtree(WORK, ignore_errors=True); sys.exit(2)


if not pathlib.Path(vm86.EMU).is_file(): cnr('86Box not found at %s' % vm86.EMU)

_img = {}
def image(board, defs):
    k = (board, defs)
    if k in _img: return _img[k]
    env = dict(os.environ); env.pop('ATLAS_NASM_DEFS', None); env.pop('NASMENV', None)
    if defs: env['ATLAS_NASM_DEFS'] = ' '.join(defs)
    r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'build.py'), 'boards/' + board], cwd=ROOT, env=env, capture_output=True, text=True)
    if r.returncode: cnr('build %s %s failed: %s' % (board, defs, (r.stdout + r.stderr)[-300:]))
    cfg = json.loads((ROOT / 'boards' / board / 'board.json').read_text())
    src = ROOT / 'build' / cfg['name'] / relcheck.output_name(cfg['output'], tuple(defs))
    dst = WORK / ('%s-%d.bin' % (board, len(_img))); shutil.copy(src, dst)
    _img[k] = str(dst)
    return _img[k]


def nvr():
    c = cmos_default(checksum=False)
    c[0x10], c[0x3D] = 0x00, 0x00                   # as tools/m8/mknvr.py def-nofd
    c[0x17], c[0x18] = STORED_KB & 255, STORED_KB >> 8
    fix_sums(c)
    p = WORK / 'szbad.nvr'
    p.write_bytes(bytes(c))
    return p


_suite = None
def endpoint(pipe):
    global _suite
    if _suite is None:
        spec = importlib.util.spec_from_file_location('rs232_suite', str(ROOT / 'tools' / 'serial' / 'rs232-suite.py'))
        _suite = importlib.util.module_from_spec(spec); sys.modules['rs232_suite'] = _suite; spec.loader.exec_module(_suite)
    return _suite.PipeEndpoint(pipe, _suite.RealClock(), 60)


def run_vm(machine, rom, name, secs=120):
    """stage a VM with the size-mismatch CMOS, run it until POST offers the Del window (or secs); -> COM1 text, CR removed"""
    vm = WORK / name; pipe = 'atlas-fser1-%s-%d' % (name, os.getpid())
    vm86.stage(machine, rom, vm, pipe, pipe_mode=1, nvr=str(nvr()))
    p = subprocess.Popen([vm86.EMU, '-P', str(vm), '-R', str(vm / 'roms'), '-N', '-L', str(vm / '86box.log')])
    got = b''
    try:
        ep = endpoint(pipe)
        t_end = time.time() + secs
        while time.time() < t_end:
            got += ep.read(0.5)
            t = got.decode('latin1', 'replace')
            if '[DEL] Enter' in t or 'No bootable' in t or 'Starting' in t: break
    finally:
        p.kill()
        p.wait(30)
    return got.decode('latin1', 'replace').replace(chr(13), '')


POSTERR = 'POSTERR DD N CMOSSZ'
WHOLE = re.compile(r'^POST check: (.+) failed \(CMOS %d KB, found \d+ KB\), (carrying on|continuing)$' % STORED_KB)


def judge(text):
    """-> (posterr seen, the line after it is the whole text line and no fragment line exists, a bare 'POST check:' line exists, detail)"""
    lines = [l.rstrip() for l in text.split('\n')]
    idx = [i for i, l in enumerate(lines) if l.strip() == POSTERR]
    nxt = lines[idx[0] + 1] if idx and idx[0] + 1 < len(lines) else None
    m = WHOLE.match(nxt or '')
    bare = any(l.strip() == 'POST check:' for l in lines)
    frag = bool(m) and any(l.startswith(m.group(1) + ' failed') for l in lines)
    ctx = lines[max(0, (idx[0] if idx else 0) - 2):(idx[0] if idx else 0) + 3]
    return bool(idx), bool(m) and not bare and not frag, bare, 'POSTERR lines=%d; around it: %r' % (len(idx), ctx)


for machine in MACHINES:
    t = run_vm(machine, image(BOARD[machine], ()), 'def-%s' % machine)
    seen, whole, bare, d = judge(t)
    check('S1 [%s] CMOS 17h/18h = %d KB: COM1 has "%s" (the hw_fail path fired)' % (machine, STORED_KB, POSTERR), seen, d)
    check('S2 [%s] COM1: the POSTERR line, then "POST check: <name> failed (CMOS %d KB, found n KB), carrying on" as ONE line, no fragment of it (F-SER-1)' % (machine, STORED_KB), seen and whole, d)
    t = run_vm(machine, image(BOARD[machine], ('-D' + SW,)), 'red-%s' % machine)
    seen, whole, bare, d = judge(t)
    red('RED [%s] -D%s (prefix, serial line, message): COM1 has the POSTERR line and a bare "POST check:" line; S2 must fail' % (machine, SW), seen and bare and not whole, d)

shutil.rmtree(WORK, ignore_errors=True)
print(dict(tally))
sys.exit(1 if tally['FAIL'] or tally['RED-MISSED'] else 0)
