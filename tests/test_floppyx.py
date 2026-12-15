# SPDX-License-Identifier: MIT
"""Cross-machine floppy kit: tools/benchkit/floppyx.py (PC side) and the pattern shared with FDTEST.COM.  Image files only: no hardware, no real drive is opened.
Sections: A pattern, B host mkimage/check (GREEN, then RED: one flipped byte in track 37 head 1), C safety refusals (each driven), D write to an image + read-back,
E RawDev (the Win32 layer a real drive uses) on a temp file, F asm/Python agreement: FDTEST's `fillpat` run in Unicorn vs track_bytes, with a RED (one patched byte in the asm).
Run: python tests/test_floppyx.py   (exit 1 on any FAIL)"""
import sys, os, re, subprocess, pathlib, tempfile, hashlib
sys.path.insert(0, 'tools/benchkit')
import floppyx as fx
fails = 0
def check(name, ok, msg=''):
    global fails
    fails += not ok
    print('PASS' if ok else 'FAIL', name, '|', msg)
def run(argv, **kw):
    lines = []; rc = fx.main(argv, out=lines.append, **kw); return rc, '\n'.join(lines)
tmp = pathlib.Path(tempfile.mkdtemp(prefix='floppyx_')); img = tmp / 'pat.img'

# ---- A. pattern: hand-computed values, independent of track_bytes' formula
t = fx.track_bytes(0, 0); check('A1 track 0/0: byte 0 = 0, byte 1 = 7, byte 255 = 255*7 mod 256 = 249, byte 256 = 1 (i shr 8), byte 9215 = (255*7 + 35) mod 256',
    (t[0], t[1], t[255], t[256], t[9215]) == (0, 7, 249, 1, (255 * 7 + 35) & 255) and len(t) == 9216, str((t[0], t[1], t[255], t[256], t[9215])))
t = fx.track_bytes(37, 1); check('A2 track 37/1: byte 0 = 37*31 + 17 = 1164 mod 256 = 140', t[0] == (37 * 31 + 17) & 255 == 140, str(t[0]))
check('A3 image size and order: 1,474,560 bytes; track index cyl*2+head at offset t*9216', len(fx.pattern_image()) == 1474560 and fx.pattern_image()[(37 * 2 + 1) * 9216] == 140)

# ---- B. host: mkimage, check GREEN, then RED
rc, o = run(['mkimage', str(img)]); check('B1 mkimage writes a 1,474,560-byte file', rc == 0 and img.stat().st_size == 1474560, o)
rc, o = run(['check', str(img)]); check('B2 GREEN: check of the pattern image: 160 of 160 tracks identical, exit 0', rc == 0 and '160 of 160 tracks identical' in o, o.splitlines()[-1])
bad = bytearray(img.read_bytes()); off = (37 * 2 + 1) * 9216 + 1234; bad[off] ^= 0x5A; badimg = tmp / 'bad.img'; badimg.write_bytes(bad)
rc, o = run(['check', str(badimg)])
dl = [l for l in o.splitlines() if l.startswith('DIFF')]
check('B3 RED: one byte flipped in track 37 head 1 -> exactly that track reported, first offset 0x04D2 (= 1234), 1 byte, 159 of 160, exit 1',
      rc == 1 and len(dl) == 1 and 'cyl 37 head 1' in dl[0] and '1 bytes differ' in dl[0] and '0x04D2' in dl[0] and f'disk offset {off}' in dl[0] and '159 of 160 tracks identical' in o, dl[0] if dl else o[-300:])
short = tmp / 'short.img'; short.write_bytes(img.read_bytes()[:100 * 9216])
rc, o = run(['check', str(short)]); check('B4 truncated image: no crash, tracks past the end are READ ERROR, 100 of 160 identical, exit 1', rc == 1 and '100 of 160 tracks identical' in o and o.count('READ ERROR') == 60, o.splitlines()[-1])
d2 = tmp / 'dump.img'; rc, o = run(['dump', str(img), str(d2)]); check('B5 dump of an image reproduces it byte for byte', rc == 0 and d2.read_bytes() == img.read_bytes(), o)
o720 = tmp / 'p720.img'; run(['mkimage', str(o720), '--size', '737280']); rc, o = run(['check', str(o720), '--size', '737280'])
check('B6 720 KB image (spt 9) with --size 737280: 160 of 160 identical; the same file checked as 1.44 MB is NOT', rc == 0 and '160 of 160' in o and run(['check', str(o720)])[0] == 1)

# ---- C. safety: every refusal driven; drive_info is a fake for the removable cases, real GetDriveType (read-only, no disk opened) only for C:
def fake(table):
    calls = []
    def f(letter): calls.append(letter); return table.get(letter, (3, None, 'x'))
    f.calls = calls; return f
g = fake({'A': (2, 1474560, r'\Device\Floppy0'), 'B': (2, 737280, r'\Device\Floppy1'), 'E': (2, 15728640, r'\Device\HarddiskVolume9'), 'F': (3, 1474560, 'x'), 'G': (5, 1474560, 'x'), 'H': (2, None, 'x'), 'I': (2, 1228800, 'x')})
for name, argv, why in (('C: (system drive)', ['check', 'C:'], 'never touched'), ('D:', ['check', 'D:'], 'never touched'), ('c: lowercase with backslash', ['dump', 'c:\\', str(tmp / 'x.img')], 'never touched'),
                        ('fixed disk F:', ['check', 'F:'], 'DriveType is 3'), ('CD-ROM G:', ['check', 'G:'], 'DriveType is 5'), ('removable USB stick E: (15 MB)', ['check', 'E:'], 'reported disk size is 15728640'),
                        ('removable 720 KB drive B: without --size', ['check', 'B:'], 'reported disk size is 737280'), ('removable, no disk H:', ['check', 'H:'], 'does not report'),
                        ('device path', ['check', r'\\.\PhysicalDrive0'], 'device paths are refused'), ('--size 5000', ['check', 'A:', '--size', '5000'], 'only overrides')):
    g.calls.clear(); rc, o = run(argv, drive_info=g)
    check(f'C {name}: refused (exit 2, "{why}")', rc == 2 and 'REFUSED' in o and why in o, o)
check('C-ordering: C: and D: are refused BEFORE the drive is even queried (drive_info never called)', not [c for c in g.calls if c in 'CD'])
rc, o = run(['write', 'A:', str(img)], drive_info=g); check('C write without --yes: refused, but only after printing the device that would be touched', rc == 2 and 'TARGET (WILL BE OVERWRITTEN' in o and '--yes' in o and r'\Device\Floppy0' in o, o)
rc, o = run(['write', 'F:', str(img), '--yes'], drive_info=g); check('C write --yes to a fixed disk: refused', rc == 2 and 'DriveType is 3' in o, o)
rc, o = run(['write', 'I:', str(img), '--yes', '--size', '1228800'], drive_info=g); check('C write of a 1.44 MB image to a 1.2 MB drive with --size 1228800: refused on image size', rc == 2 and 'image is 1474560 bytes' in o, o)
# the drive-letter paths must never open anything when refused: replace the openers with a tripwire
trip = []
orig = (fx.RawDev, fx.FileIO); fx.RawDev = lambda *a, **k: trip.append(a) or (_ for _ in ()).throw(AssertionError('opened')); fx.FileIO = fx.RawDev
for argv in (['check', 'C:'], ['write', 'D:', str(img), '--yes'], ['dump', 'F:', str(tmp / 'y.img')], ['check', 'E:']): run(argv, drive_info=g)
fx.RawDev, fx.FileIO = orig; check('C no device or file was opened by any refused command (tripwire)', not trip, str(trip))
rc, o = run(['check', 'C:']); check('C real Windows: `check C:` (real GetDriveType, nothing opened) is refused', rc == 2 and 'REFUSED' in o, o)
rc, o = run(['write', 'C:', str(img), '--yes']); check('C real Windows: `write C: img --yes` is refused', rc == 2 and 'REFUSED' in o, o)
ok_sz = fx.authorize('A:', None, False, g); check('C accepted: A: removable 1,474,560 -> kind drive, description names the NT device', ok_sz[0] == 'drive' and r'\Device\Floppy0' in ok_sz[2], ok_sz[2])
ok_sz = fx.authorize('B:', 737280, False, g); check('C accepted: B: removable 737,280 with --size 737280', ok_sz[0] == 'drive' and ok_sz[1] == 737280)

# ---- D. write to an image target + read-back verify (same code path as a drive except the opener)
tgt = tmp / 'target.img'
rc, o = run(['write', str(tgt), str(img)]); check('D1 image write without --yes refused', rc == 2 and not tgt.exists(), o)
rc, o = run(['write', str(tgt), str(img), '--yes']); check('D2 image write --yes: done, read-back 160 of 160 identical, target == source', rc == 0 and '160 of 160 tracks identical' in o and tgt.read_bytes() == img.read_bytes(), o.splitlines()[-1])
# D4 (M13, iron 2026-10-10: "ERROR: [Errno 21] flush failed: Windows error 21" ended the write and the read-back never ran): a flush failure is reported AND the read-back still runs
class FlushFail:
    def __init__(self, inner): self.inner = inner
    def write_at(self, off, data): return self.inner.write_at(off, data)
    def read_at(self, off, n): return self.inner.read_at(off, n)
    def flush(self): raise OSError(21, 'flush failed: Windows error 21')
    def close(self): self.inner.close()
def flush_case(orig_open):
    def op(kind, path, write=False):
        io = orig_open(kind, path, write); return FlushFail(io) if write else io
    return op
tgt4 = tmp / 'flushfail.img'; orig_open = fx.open_target; fx.open_target = flush_case(orig_open)
try: rc4, o4 = run(['write', str(tgt4), str(img), '--yes'])
finally: fx.open_target = orig_open
check('D4 a flush that fails after all 160 tracks (fake: OSError 21, the iron message) is reported, the read-back STILL runs (160 of 160 here) and the exit is 1, not a silent skip and not 0',
      rc4 == 1 and 'FLUSH FAILED' in o4 and 'read-back verify: 160 of 160 tracks identical' in o4 and 'exit 1 whatever the read-back says' in o4, o4.splitlines()[-2:])
tgt.write_bytes(b'\0' * 1000); rc, o = run(['write', str(tgt), str(img), '--yes']); check('D3 existing target of the wrong size is not overwritten', rc == 2 and tgt.stat().st_size == 1000, o)

# ---- E. the Win32 raw layer on an ordinary file (a drive uses the same class; here no lock/dismount)
if os.name == 'nt':
    rd = fx.RawDev(str(img)); rd2 = None
    try:
        a = rd.read_at(9216 * 3, 9216); check('E1 RawDev (NO_BUFFERING, aligned buffer) reads track 3 of the image', a == fx.track_bytes(1, 1), '')
        try: rd.read_at(1474560, 512); e = 'no error'
        except OSError as ex: e = 'OSError'
        check('E2 RawDev read past the end raises OSError (becomes a READ ERROR line, not a crash)', e == 'OSError', e)
    finally: rd.close()
    cp = tmp / 'rawcopy.img'; cp.write_bytes(bytes(1474560)); w = fx.RawDev(str(cp), write=True)
    try: fx.do_write(w, None, img.read_bytes(), 1474560, lambda s: None)
    finally: w.close()
    check('E3 RawDev write of the whole image then flush: file identical to the source', cp.read_bytes() == img.read_bytes())
else:
    print('COULD-NOT-RUN E (not Windows)')

# ---- F. asm vs Python: FDTEST's fillpat executed in Unicorn
from unicorn import *
from unicorn.x86_const import *
sys.path.insert(0, 'tools')
import toolpaths
NASM = toolpaths.nasm()      # M14 T8: ATLAS_NASM overrides the default
src = pathlib.Path('tools/benchkit/fdtest.asm'); com = tmp / 'FDTEST.COM'; lst = tmp / 'fdtest.lst'
subprocess.run([NASM, '-f', 'bin', str(src), '-o', str(com), '-l', str(lst)], check=True)
labels = {}
lines = lst.read_text(encoding='latin1').splitlines()
for n in ('fillpat', 'segA', 'cyl', 'head', 'spt'):          # a label sits at the start of the source column: <addr> <bytes> NAME[:] ...
    for l in lines:
        m = re.match(r'\s*\d+\s+([0-9A-F]{8})\s+(?:[0-9A-F]+\s+)?' + n + r'(?::|\s)', l)
        if m: labels[n] = int(m.group(1), 16); break
need = ('fillpat', 'segA', 'cyl', 'head', 'spt')
check('F0 label addresses found in the NASM listing (' + ', '.join(f'{n}={labels.get(n, -1):04X}' for n in need) + ')', all(n in labels for n in need))
def run_fillpat(code, cyl, head, spt):
    """CS=DS=1000h, code at 1000:0100 (listing addresses are file offsets, so + 0x100); segA = 3000h; call fillpat, return the bytes it stored at 3000:0000"""
    uc = Uc(UC_ARCH_X86, UC_MODE_16); uc.mem_map(0, 0x100000)
    uc.mem_write(0x10100, code)
    uc.mem_write(0x10100 + labels['cyl'], bytes([cyl])); uc.mem_write(0x10100 + labels['head'], bytes([head])); uc.mem_write(0x10100 + labels['spt'], bytes([spt]))
    uc.mem_write(0x10100 + labels['segA'], (0x3000).to_bytes(2, 'little'))
    for r, v in ((UC_X86_REG_CS, 0x1000), (UC_X86_REG_DS, 0x1000), (UC_X86_REG_ES, 0x1000), (UC_X86_REG_SS, 0x1000), (UC_X86_REG_SP, 0xFFF0)): uc.reg_write(r, v)
    uc.mem_write(0x1FFF0, (0).to_bytes(2, 'little'))                  # return address 1000:0000 = the stop address
    uc.emu_start(0x10100 + labels['fillpat'], 0x10000, 0, 2_000_000)
    return bytes(uc.mem_read(0x30000, spt * 512))
code = com.read_bytes()
allsame = True; first_bad = None
for t in range(160):
    c, h = divmod(t, 2)
    if run_fillpat(code, c, h, 18) != fx.track_bytes(c, h, 18): allsame = False; first_bad = first_bad or (c, h)
check('F1 asm fillpat == Python track_bytes for ALL 160 tracks of a 1.44 MB disk (18 spt)', allsame, f'first difference {first_bad}')
ok = all(run_fillpat(code, c, h, s) == fx.track_bytes(c, h, s) for s in (9, 15) for c, h in ((0, 0), (0, 1), (79, 0), (79, 1), (37, 1)))
check('F2 same for 720 KB (9 spt) and 1.2 MB (15 spt) at cylinders 0, 37, 79', ok)
# RED: change the multiplier 7 -> 8 in fillpat (mov dl,7 = B2 07) and the comparison must fail
i = code.index(bytes([0xB2, 0x07, 0xF6, 0xE2])); mut = bytearray(code); mut[i + 1] = 8
check('F3 RED: asm patched (mov dl,7 -> mov dl,8) disagrees with Python on track 0/0 (the agreement test can fail)', run_fillpat(bytes(mut), 0, 0, 18) != fx.track_bytes(0, 0, 18))
mut = bytearray(code); j = code.index(bytes([0xB4, 31]), labels['fillpat']); mut[j + 1] = 30        # mov ah,31 -> 30 (cyl multiplier); searched from fillpat on: a label address such as 1FB4h contains B4 1F too (M9g found this when FDTEST's text moved)
check('F4 RED: cylinder multiplier 31 -> 30 disagrees on track 5/1', run_fillpat(bytes(mut), 5, 1, 18) != fx.track_bytes(5, 1, 18))

print('floppyx tests:', 'FAIL' if fails else 'all PASS', f'({fails} failed)')
sys.exit(1 if fails else 0)
