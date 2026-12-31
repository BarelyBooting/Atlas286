# SPDX-License-Identifier: MIT
"""M18 items whose RED runs in 86Box (evidence E: an emulator, not iron), each with its M18_NO_* switch as the RED (D178).
Private VMs (tools/serial/vm86.stage), COM1 on a named pipe, each VM killed by its own PID.  The development image of the tree, built by tools/build.py.

  IS03  bench IS-03 (the owner's AR-6, D171): an option ROM that waits on INT 16h AH=00h during its init (tests/fixtures/m18/kbdrom.asm, loaded as the ROM of an
        86Box XTIDE-AT card at C800) injects a key through the 8042 (D2h) and must receive it and return: COM1 shows "KTEST GOT 1C0D" and POST goes on without
        the option-ROM watchdog line.  RED: -DM18_NO_IS03 (the M17 scan: IRQ 1 masked, keyboard interface off) fails: "KTEST WAIT" and the watchdog stops the ROM.

  FD01  the owner's AR-4 (D169), scoped by AR-14 (D179): an ATA disk that reports LBA but whose own geometry (IDENTIFY words 1, 3, 6) has at most 1024
        cylinders and 16 heads keeps that geometry for INT 13h CHS callers.  86Box disk 1024 cylinders x 8 heads x 32 sectors (86Box reports LBA for
        cylinders >= 1024); the boot sector (tests/fixtures/m18/geomboot.asm) writes INT 13h AH=08h's answer to COM1.  Wanted, derived from the
        geometry: CX = maximum cylinder 1023 and 32 sectors, DH = 7, CF = 0.  RED: -DM18_NO_FD01 (the frozen R-ATLAS-4 derivation) answers otherwise.

  FD13  D182 (AR-17, amending D177) and D224 item 3: a disk on the SECONDARY IDE channel (86Box hdc_1 = ide_isa_2ch, channel 1:0; 170h-177h/376h,
        IRQ 15) is found by POST: COM1 says "Hard disk 0: <n> MB".  RED: -DM18_NO_FD13 (the M17 code never looks there) says "Hard disk 0: none".
        Controls: the RED image finds the same disk on the primary channel (0:0), so the RED fails on the channel and not on a broken image; with the
        single-channel controller (hdc_1 = ide_isa) the FULL image finds nothing on 1:0, so the S1 result comes from the dual-channel key.  ami286 only
        (86box-neat, the board of docs/M18-FD13-86BOX-RIG.md, whose manual rig tools/benchkit/run86_fd13.sh this row automates).

Usage: python tests/test_m18_86box.py [ami286|pb286]     exit 1 on a FAIL or a RED not caught, 2 if 86Box could not run."""
import sys, os, re, pathlib, subprocess, time, importlib.util, tempfile, shutil, json, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools' / 'serial')); sys.path.insert(0, str(ROOT / 'tools'))
import vm86, toolpaths, relcheck

MACHINES = [a for a in sys.argv[1:] if a in ('ami286', 'pb286')] or ['ami286', 'pb286']
BOARD = {'ami286': '86box-neat', 'pb286': 'pb686'}
tally = collections.Counter()
WORK = pathlib.Path(tempfile.mkdtemp(prefix='m18vm', dir=os.environ.get('M16_WORK') or None))


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', ' / '.join(str(msg).splitlines())[:300])


def red(name, ok, msg=''):
    tally['RED-CAUGHT' if ok else 'RED-MISSED'] += 1
    print('PASS RED' if ok else 'FAIL RED', name, '|', ' / '.join(str(msg).splitlines())[:300])


def cnr(why):
    print('COULD-NOT-RUN', why); shutil.rmtree(WORK, ignore_errors=True); sys.exit(2)


if not pathlib.Path(vm86.EMU).is_file(): cnr('86Box not found at %s' % vm86.EMU)

_img = {}
def image(board, defs):
    k = (board, defs)
    if k in _img: return _img[k]
    env = dict(os.environ); env.pop('ATLAS_NASM_DEFS', None)
    if defs: env['ATLAS_NASM_DEFS'] = ' '.join(defs)
    r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'build.py'), 'boards/' + board], cwd=ROOT, env=env, capture_output=True, text=True)
    if r.returncode: cnr('build %s %s failed: %s' % (board, defs, (r.stdout + r.stderr)[-300:]))
    cfg = json.loads((ROOT / 'boards' / board / 'board.json').read_text())
    src = ROOT / 'build' / cfg['name'] / relcheck.output_name(cfg['output'], tuple(defs))
    dst = WORK / ('%s-%d.bin' % (board, len(_img))); shutil.copy(src, dst)
    _img[k] = str(dst)
    return _img[k]


def nasm(asm):
    out = WORK / (pathlib.Path(asm).stem + '.bin')
    r = subprocess.run([toolpaths.nasm(), '-f', 'bin', str(asm), '-o', str(out)], capture_output=True, text=True)
    if r.returncode: cnr('nasm %s: %s' % (asm, r.stderr[-200:]))
    return out


_suite = None
def endpoint(pipe):
    global _suite
    if _suite is None:
        spec = importlib.util.spec_from_file_location('rs232_suite', str(ROOT / 'tools' / 'serial' / 'rs232-suite.py'))
        _suite = importlib.util.module_from_spec(spec); sys.modules['rs232_suite'] = _suite; spec.loader.exec_module(_suite)
    return _suite.PipeEndpoint(pipe, _suite.RealClock(), 60)


def run_vm(machine, rom, name, extra_cfg='', files=(), secs=90, done=lambda t: False):
    """stage a VM, add `extra_cfg` and `files` [(relative path in the VM dir, bytes)], run it until done(text) or secs; -> COM1 text"""
    vm = WORK / name; pipe = 'atlas-m18-%s-%d' % (name, os.getpid())
    nvr = ROOT / 'build' / 'm8' / 'def-nofd.nvr'
    vm86.stage(machine, rom, vm, pipe, pipe_mode=1, nvr=str(nvr) if nvr.exists() else None)
    for rel, b in files:
        p = vm / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(b)
    if extra_cfg:
        (vm / '86box.cfg').write_text((vm / '86box.cfg').read_text() + extra_cfg, encoding='ascii')
    p = subprocess.Popen([vm86.EMU, '-P', str(vm), '-R', str(vm / 'roms'), '-N', '-L', str(vm / '86box.log')])
    got = b''
    try:
        ep = endpoint(pipe)
        t_end = time.time() + secs
        while time.time() < t_end:
            got += ep.read(0.5)
            t = got.decode('latin1', 'replace')
            if done(t) or 'No bootable' in t or '[DEL] Enter' in t and 'Starting' in t: break
    finally:
        p.kill()
    return got.decode('latin1', 'replace').replace('\r', '')


# ---------------------------------------------------------------- IS03
KROM = None
def sc_is03(machine, defs):
    global KROM
    if KROM is None:
        b = bytearray(nasm(ROOT / 'tests' / 'fixtures' / 'm18' / 'kbdrom.asm').read_bytes()); b[-1] = (-sum(b[:-1])) & 255; KROM = bytes(b)
    t = run_vm(machine, image(BOARD[machine], defs), 'is03-%s-%d' % (machine, len(defs)), extra_cfg='\n[Storage controllers]\nhdc = xtide_at\n',
               files=[('roms/hdd/xtide/ide_at.bin', KROM)], done=lambda t: 'KTEST GOT' in t and '[DEL] Enter' in t)
    got = [l for l in t.split('\n') if 'KTEST' in l]
    ok = any(l.strip() == 'KTEST GOT 1C0D' for l in got) and 'OPT-WD' not in t
    return ok, f'{got}; watchdog line {"OPT-WD" in t}'


for machine in MACHINES:
    ok, msg = sc_is03(machine, ())
    check(f'IS03 [{machine}] an option ROM waiting on INT 16h AH=00h at init gets its injected key (KTEST GOT 1C0D) and POST goes on (bench IS-03)', ok, msg)
    ok, msg = sc_is03(machine, ('-DM18_NO_IS03',))
    red(f'IS03 [{machine}] -- fails with -DM18_NO_IS03 (the M17 scan: IRQ 1 masked, keyboard interface off; the watchdog stops the ROM)', not ok, msg)


# ---------------------------------------------------------------- FD01
GEOM = (32, 8, 1024)      # (sectors, heads, cylinders) of the 86Box disk: LBA reported (cylinders >= 1024), own geometry inside the FD-01 limits
def sc_fd01(machine, defs):
    spt, hds, cyl = GEOM
    bs = nasm(ROOT / 'tests' / 'fixtures' / 'm18' / 'geomboot.asm').read_bytes()
    name = 'fd01-%s-%d' % (machine, len(defs))
    disk = WORK / (name + '.img')
    with open(disk, 'wb') as f:
        f.write(bs); f.truncate(spt * hds * cyl * 512)
    t = run_vm(machine, image(BOARD[machine], defs), name, extra_cfg=vm86.DISK_CFG.format(geom='%d, %d, %d' % GEOM),
               files=[('disk.img', disk.read_bytes())], done=lambda t: 'GEOM' in t and 'CF=' in t[t.index('GEOM'):] and t.rstrip()[-1:] in '01')
    line = next((l.strip() for l in t.split('\n') if l.startswith('GEOM')), None)
    want_cx = ((cyl - 1) & 0xFF) << 8 | ((cyl - 1) >> 8 & 3) << 6 | spt
    want = 'CX=%04X' % want_cx
    ok = line is not None and want in line and ('DX=%02X' % (hds - 1)) in line and line.endswith('CF=0')
    return ok, f'{line!r} (want {want}, DH={hds - 1:02X}, CF=0)'


for machine in MACHINES:
    ok, msg = sc_fd01(machine, ())
    check(f'FD01 [{machine}] an LBA disk with its own geometry inside 1024 cylinders / 16 heads keeps it for CHS (AH=08h: 1024 x 8 x 32) (AR-4, D169/D179)', ok, msg)
    ok, msg = sc_fd01(machine, ('-DM18_NO_FD01',))
    red(f'FD01 [{machine}] -- fails with -DM18_NO_FD01 (the frozen R-ATLAS-4 derivation)', not ok, msg)

# ---------------------------------------------------------------- FD13
import hdgeom
FD13_SIZE = 64 * 1024 * 1024      # any size: the row asks only whether POST finds the disk on the secondary channel
def sc_fd13(machine, defs, hdc, channel):
    """-> the 'Hard disk 0:' POST line on COM1 (or None) for a blank disk of FD13_SIZE on `channel` of controller `hdc`"""
    spt, hds, cyl = hdgeom.geom_tuple(FD13_SIZE)      # the rig rule (tests/test_s1_geometry.py G1c): a rig geometry comes from tools/hdgeom; FD13 needs no particular one
    name = 'fd13-%s-%d-%s-%s' % (machine, len(defs), hdc, channel.replace(':', ''))
    disk = WORK / (name + '.img')
    with open(disk, 'wb') as f:
        f.truncate(spt * hds * cyl * 512)
    cfg = ('\n[Storage controllers]\nhdc_1 = %s\n\n[Hard disks]\nhdd_01_fn = disk.img\nhdd_01_ide_channel = %s\nhdd_01_parameters = %d, %d, %d, 0, ide\n'
           'hdd_01_speed = 1997_5400rpm\n' % (hdc, channel, spt, hds, cyl))
    t = run_vm(machine, image(BOARD[machine], defs), name, extra_cfg=cfg, files=[('disk.img', disk.read_bytes())],
               done=lambda t: re.search(r'Hard disk 0: [^\r\n]*\r?\n', t) is not None)
    return next((l.strip() for l in t.split('\n') if l.startswith('Hard disk 0:')), None)


FOUND = re.compile(r'^Hard disk 0: \d+ MB$')
if 'ami286' in MACHINES:
    line = sc_fd13('ami286', (), 'ide_isa_2ch', '1:0')
    check('FD13 [ami286] a disk on the secondary channel (ide_isa_2ch, 1:0) is found by POST: "Hard disk 0: <n> MB"', bool(line and FOUND.match(line)), repr(line))
    line = sc_fd13('ami286', ('-DM18_NO_FD13',), 'ide_isa_2ch', '1:0')
    red('FD13 [ami286] -- fails with -DM18_NO_FD13 (the M17 code never looks at the secondary channel): "Hard disk 0: none"', line == 'Hard disk 0: none', repr(line))
    line = sc_fd13('ami286', ('-DM18_NO_FD13',), 'ide_isa_2ch', '0:0')
    check('FD13 [ami286] control: the -DM18_NO_FD13 image finds the same disk on the primary channel (0:0)', bool(line and FOUND.match(line)), repr(line))
    line = sc_fd13('ami286', (), 'ide_isa', '1:0')
    check('FD13 [ami286] key control: with the single-channel controller (ide_isa) a disk on 1:0 is not there: "Hard disk 0: none"', line == 'Hard disk 0: none', repr(line))

shutil.rmtree(WORK, ignore_errors=True)
print(dict(tally))
sys.exit(1 if tally['FAIL'] or tally['RED-MISSED'] else 0)
