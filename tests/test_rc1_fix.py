# SPDX-License-Identifier: MIT
"""rc1 fix tests (2026-12-13): the two findings of the independent review of e6d124ba (<private scratch folder>) and the carried-over
M18.1 review items that reproduce.  Unicorn only: every device is a MODEL (tests/ata_model.py, tests/atapi_model.py, the CMOS of tests/harness.py);
nothing here ran on iron or in 86Box.  Board pb686 (M9E_BOARD names another board).

  RC1-R1   INT 13h fixed disk and ATAPI into a buffer in the HMA (ES = FFFFh, A20 open, 2 MB of RAM).  The data must land at the physical address
           ES:BX names (100000h and up), or the call must fail with AH=09h (data crosses a 64 KB offset wrap) and write nothing.  The vector table and the
           BDA are never written by the transfer.  Controls: a buffer at 2000:0000, one that crosses a physical 64 KB boundary (1000:FE00, two sectors).
  RC1-R2   INT 15h AH=88h with an IRQ 8 taken between the index write and the data read: the answer must still be the CMOS 30h/31h value.  An IRQ is
           delivered only where the CPU would (IF = 1 at that point).  Control: the same IRQ at the first instruction of the handler's body
           (before the index write) and an undisturbed call.
Usage: python tests/test_rc1_fix.py [-DM19_NO_HMA] [-DM19_NO_CMOS88] [--base=KB] [ID ...]   Lines PASS / FAIL; exit 1 on any FAIL.  With a -D switch the fix is
taken out and the main lines must FAIL while the control lines still PASS (tools/m19_changes.json, RED).

Boards.  M9E_BOARD selects the board for EVERY image this suite builds, the ones inside the preludes of tests/test_m8.py and tests/test_floppy_m9f.py
included (those two name pb686 themselves; until 2026-12-21 the floppy, emulated-floppy and RC1-F4 rows therefore ran the pb686 image whatever M9E_BOARD
said).  What a board supports is read from its profile, never from its name:
  ATLAS_ATAPI defined (pb686, 86box-neat)   every row as written above.
  ATLAS_ATAPI not defined (ibm5170)         the board has no ATAPI driver, no El Torito and no Zip mapping, so the CD, Zip and emulated-floppy rows cannot
           succeed there.  Each of those rows is run with the SAME device model, CMOS bytes, buffer address and call, and must show NON-EXPOSURE instead:
           the call fails with CF set (AH=01h for a drive number that does not exist, AH=80h for diskette 00h with no drive), nothing of the medium is
           found anywhere in memory, the caller's buffer and packet are unchanged, the call touches no IDE port, and no packet command (A0h, A1h, 08h)
           ever reached the device, POST included.  RC1-NX adds the board-level rows: no drive advertised, no CD boot, and no instruction of
           src/storage/atapi.inc or eltorito.inc executed in any of those machines (the two modules ARE assembled into such an image: src/core/rom.asm
           includes them for every board; what the profile removes is every call site).
           RED for these rows: RC1_PRETEND_NO_ATAPI=1 makes the suite treat a board that HAS the driver as if it had none, so on pb686 every NOT EXPOSED
           and RC1-NX row must FAIL (a test-only knob: it changes what is expected, never what is built).
           The fixed-disk, diskette, RC1-D7, RC1-I15, RC1-F4 and RC1-R2 rows run unchanged.  Nothing is skipped and no row passes without a measurement.
--base=KB (256..640 in 64 KB steps; default 640): base memory, modelled as tests/test_m19_5170mem.py does (the RAM from KB to 640 KB is unmapped: open
bus), in EVERY machine of the run.  Only for a board whose profile has the base-memory locator (priv.m19_basemem); refused (COULD-NOT-RUN, exit 2) elsewhere.
RC1-BASE then checks that POST reports that size."""
import sys, os, re, struct, pathlib
sys.path.insert(0, 'tests')
sys.path.insert(0, 'tools')
DEFS = tuple(a for a in sys.argv[1:] if a.startswith('-D'))
WANT = [a.upper() for a in sys.argv[1:] if not a.startswith('-')]
_base = [a for a in sys.argv[1:] if a.startswith('--base=')]
_other = [a for a in sys.argv[1:] if a.startswith('-') and not a.startswith('-D') and not a.startswith('--base=')]
if _other or len(_base) > 1 or (_base and not re.fullmatch(r'--base=(256|320|384|448|512|576|640)', _base[0])):
    print('COULD-NOT-RUN unknown or malformed option(s): %s' % ' '.join(_other + _base)); sys.exit(2)
BASE_KB = int(_base[0][7:]) if _base else 640
os.environ.setdefault('M9E_BOARD', 'pb686')
BOARD = os.environ['M9E_BOARD']
import harness as H
from priv import m19_basemem
BASEMEM = m19_basemem(BOARD, DEFS)
if BASE_KB != 640 and not BASEMEM:
    print('COULD-NOT-RUN --base=%d: board %s (defs %s) has no base-memory locator, its base memory is 640 KB only' % (BASE_KB, BOARD, ' '.join(DEFS))); sys.exit(2)
if BASE_KB != 640:
    _machine_init = H.Machine.__init__

    def _init_base(self, *a, **k):
        _machine_init(self, *a, **k)
        self.uc.mem_unmap(BASE_KB * 1024, 0xA0000 - BASE_KB * 1024)       # base RAM ends at BASE_KB: the rest of 0-9FFFFh is open bus
    H.Machine.__init__ = _init_base      # the class itself, so the machines of the preludes (KM, RF, test_m8's) get it too


def profile_has(cap):
    """True when boards/<BOARD>/profile.inc defines `cap` on a line that is not a comment, or DEFS give it"""
    t = pathlib.Path('boards', BOARD, 'profile.inc').read_text(errors='replace')
    return bool(re.search(r'^\s*%%define\s+%s\b' % cap, t, re.M)) or ('-D' + cap) in DEFS


ATAPI = profile_has('ATLAS_ATAPI')
PRETEND = os.environ.get('RC1_PRETEND_NO_ATAPI') == '1'      # RED knob (module text)
if PRETEND:
    ATAPI = False
FORCED = []                               # (board the callee asked for, board built) of every build made through a prelude
_build = H.build


def _build_board(defs=(), out=None, board=None, **k):
    FORCED.append((board, BOARD))
    return _build(defs, board=BOARD, **k)


_ARGV = sys.argv
sys.argv = [_ARGV[0]] + list(DEFS)       # test_m9e reads its -D defines from argv (and its board from M9E_BOARD)
_src = open('tests/test_m9e.py', encoding='utf-8').read().split('# ====================================================================== P:')[0]
NS = {'__name__': 'prelude', '__file__': str(pathlib.Path('tests/test_m9e.py').resolve())}
exec(compile(_src, 'test_m9e.py[prelude]', 'exec'), NS)
sys.argv = _ARGV
img, syms = NS['img'], NS['syms']
from harness import Machine, cmos_default, fix_sums
from ata_model import AtaDev, AtaIde
from atapi_model import Dev
import test_m12_storage as S
from test_m14_a16 import cd_image
from unicorn.x86_const import *
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UC_PROT_WRITE

T = {'PASS': 0, 'FAIL': 0}
ATAPI_EVENTS = ('PACKET', 'IDENTIFY PACKET', 'pkt', 'reset', 'hang', 'blk', 'write', 'eject')       # tests/atapi_model.py: what only a packet-device driver causes
IDE_PORTS = set(range(0x1F0, 0x1F8)) | {0x3F6} | set(range(0x170, 0x178)) | {0x376}


def atapi_ranges():
    """[(start, end, file)] image offsets of src/storage/atapi.inc and eltorito.inc, from their top-level labels and the map: start = the lowest label of the
    file, end = the next symbol that is not the file's.  Refuses (AssertionError) when a foreign symbol lies inside, so the range is the module and nothing else."""
    out = []
    for f in ('atapi.inc', 'eltorito.inc'):
        labs = set(re.findall(r'(?m)^([A-Za-z_]\w*):', pathlib.Path('src/storage', f).read_text(errors='replace')))
        a = [v for k, v in syms.items() if k.split('.')[0] in labs]
        assert labs and a, 'no label of src/storage/%s is in the image' % f
        lo, hi = min(a), max(a)
        assert not [k for k, v in syms.items() if lo <= v <= hi and k.split('.')[0] not in labs], 'a foreign symbol lies inside src/storage/%s' % f
        out.append((lo, min(v for k, v in syms.items() if v > hi and k.split('.')[0] not in labs), f))
    return out


AEXEC = {'n': 0, 'first': None, 'machines': 0}      # instructions executed inside the ATAPI / El Torito modules, over every RecM of the run


class RecM(Machine):
    """the harness machine with a record of every port access (direction, port, value) made while .rec is set; on a board without ATLAS_ATAPI it also
    counts every instruction executed inside the ATAPI and El Torito modules (AEXEC), from reset on"""
    rec, io = False, ()

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        if not ATAPI:
            AEXEC['machines'] += 1

            def hk(u, addr, size, d):
                AEXEC['n'] += 1
                if AEXEC['first'] is None:
                    AEXEC['first'] = addr
            for lo, hi, _f in atapi_ranges():
                self.uc.hook_add(UC_HOOK_CODE, hk, None, 0xF0000 + lo, 0xF0000 + hi - 1)

    def _in(self, uc, port, size, ud):
        v = super()._in(uc, port, size, ud)
        if self.rec:
            self.io.append(('in', port, v))
        return v

    def _out(self, uc, port, size, val, ud):
        if self.rec:
            self.io.append(('out', port, val))
        return super()._out(uc, port, size, val, ud)

    def call13(self, **k):
        """INT 13h with the port record on -> (registers, [IDE port accesses], sorted set of every port touched)"""
        self.io, self.rec = [], True
        try:
            r = self.int(0x13, **k)
        finally:
            self.rec = False
        return r, [x for x in self.io if x[1] in IDE_PORTS], sorted({x[1] for x in self.io})


def check(name, ok, msg=''):
    T['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', msg)


def post(ide, cd=0, ram_kb=2048):
    c = cmos_default(); c[0x39] = 0; c[0x3D] = (cd & 3) << 2; fix_sums(c)
    m = RecM(img, syms, c, ram_kb=ram_kb)
    m.ide = ide
    m.add_card(0x3D4)
    m.boot(0xF0000 + syms['post_setup_hook'], max_insn=40_000_000)
    return m


A20_MIRROR = {}


def close_a20(m):
    """model address bit 20 shut: the first 64 KB are mirrored at 100000h (a write to 0000h-FFFFh also lands at 100000h-10FFFFh), as FFFF:0010 wraps to
    0000:0000 on a 286 with the gate closed.  Unicorn forms seg*16+off with no 20-bit wrap, so this is the only way to show a20_test a shut gate."""
    m.uc.mem_write(0x100000, bytes(m.mem(0, 0x10000)))

    def wr(u, access, addr, size, val, d):
        u.mem_write(addr + 0x100000, (val & ((1 << (8 * size)) - 1)).to_bytes(size, 'little'))
    m.uc.hook_add(UC_HOOK_MEM_WRITE, wr, None, 0, 0xFFFF)


def prelude(path, marker):
    src = open(path, encoding='utf-8').read()
    assert marker in src
    ns = {'__name__': 'prelude', '__file__': str(pathlib.Path(path).resolve())}
    argv = sys.argv
    sys.argv = [argv[0]] + list(DEFS)
    n0 = len(FORCED)
    H.build = _build_board               # the prelude's `from harness import *` takes this: its image is the board under test, whatever board it names
    try:
        exec(compile(src.split(marker)[0], path + '[prelude]', 'exec'), ns)
    finally:
        sys.argv = argv
        H.build = _build
    assert len(FORCED) > n0, 'the prelude of %s built no image through harness.build' % path
    return ns


def anywhere(m, want, n, bs):
    lo = BASE_KB * 1024                  # below 640 KB of base memory the range lo-9FFFFh is unmapped: it holds nothing (FFh keeps the offsets)
    mem = m.mem(0, lo) + b'\xFF' * (0xA0000 - lo) + m.mem(0xA0000, 0x120000 - 0xA0000)
    return [mem.find(want[bs * i:bs * i + bs]) for i in range(n)]


def absent(kind, tag, m, ide, r, touched, ports, want, n, bs, lin, fill, ah, extra_ok=True, extra=''):
    """the NON-EXPOSURE verdict of one CD / Zip / emulated-floppy row on a board without ATLAS_ATAPI (see the module text)"""
    got_ah, cf = r['ax'] >> 8, r['fl'] & 1
    found = anywhere(m, want, n, bs)
    kept = fill is None or bytes(m.mem(lin, len(fill))) == fill
    pk = [e for e in ide.log if e[0] in ATAPI_EVENTS]
    ok = (got_ah, cf) == (ah, 1) and all(x < 0 for x in found) and kept and not touched and not pk and extra_ok
    check('RC1-R1 %s %s: NOT EXPOSED on %s (no ATLAS_ATAPI): AH=%02Xh CF=1, nothing of the medium in memory, the buffer unchanged, no IDE port touched by the call, no packet command ever sent'
          % (kind, tag, BOARD, ah), ok,
          'AX=%04X CF=%d found at %s buffer %s IDE accesses in the call %d, ports touched %s, packet events %s, channel log since reset %s %s' % (
              r['ax'], cf, ['%06X' % x if x >= 0 else 'none' for x in found[:3]], 'unchanged' if kept else 'CHANGED' if fill is not None else 'not prefilled (gate shut)',
              len(touched), ['%Xh' % p for p in ports], pk[:3], [e[0] if e[0] != 'ata-cmd' else 'ata-cmd %02Xh' % e[2] for e in ide.log][:8], extra))


def judge(tag, r, found, lin, n, expect, extra=''):
    """expect 'ok': AH=0 CF=0 and sector 0 at lin; 'refuse': AH=09h CF=1 AL=0 and no sector found anywhere below 1.1 MB"""
    ah, cf, al = r['ax'] >> 8, r['fl'] & 1, r['ax'] & 255
    fs = ['%06X' % x if x >= 0 else 'none' for x in found]
    if expect == 'ok':
        check('RC1-R1 ' + tag + ': data at physical %06X, AH=00' % lin, ah == 0 and cf == 0 and found[0] == lin, 'AH=%02X CF=%d found at %s %s' % (ah, cf, fs[:3], extra))
    else:
        check('RC1-R1 ' + tag + ': refused AH=09h CF AL=0, nothing written', (ah, cf, al) == (9, 1, 0) and all(x < 0 for x in found),
              'AX=%04X CF=%d found at %s %s' % (r['ax'], cf, fs[:3], extra))


def hd_case(tag, es, bx, n, expect, fn=2, closed=False):
    m = post(AtaIde(S.disk(8192, 1)))
    if closed:
        close_a20(m)
    m.uc.mem_write(0x7C00, bytes(0x400))        # v0.95: POST reads the disk's first sector here for its geometry (part_geo); only what THIS call moves may be found
    if closed:
        m.uc.mem_write(0x107C00, bytes(0x400))    # and the copy under the alias close_a20 made of it
    lin = (es << 4) + bx
    want = bytes(m.ide.dev[0].media[0:512 * n])
    if fn == 3:
        want = b'\x5A' * (512 * n)
        m.uc.mem_write(lin, want)
        if closed:
            m.uc.mem_write(lin - 0x100000, want)          # the same bytes under the alias
        before = bytes(m.ide.dev[0].media)
    elif not closed:
        m.uc.mem_write(lin, b'\xC3' * (512 * n))
    try:
        r = m.int(0x13, ax=fn << 8 | n, bx=bx, cx=0x0001, dx=0x0080, es=es, max_insn=20_000_000)
    except Exception as e:
        check('RC1-R1 HD ' + tag, False, 'the call did not return: %s' % e)
        return
    if fn == 2:
        judge('HD ' + tag, r, anywhere(m, want, n, 512), lin, n, expect)
        if expect == 'ok':                      # judge() places the first sector only: every byte of the request must be there
            got = bytes(m.mem(lin, 512 * n))
            check('RC1-R1 HD %s: all %d bytes are in the buffer' % (tag, 512 * n), got == want,
                  'first wrong byte at offset %s' % next((i for i in range(len(want)) if got[i] != want[i]), None))
    else:
        after = bytes(m.ide.dev[0].media)
        wrote = after[0:512 * n] == want
        if expect == 'ok':
            check('RC1-R1 HD %s (AH=03h write): the disk gets the buffer at physical %06X' % (tag, lin), r['ax'] >> 8 == 0 and wrote, 'AX=%04X written=%s' % (r['ax'], wrote))
        else:
            check('RC1-R1 HD %s (AH=03h write): refused AH=09h CF AL=0, the disk is unchanged' % tag, (r['ax'] >> 8, r['fl'] & 1, r['ax'] & 255) == (9, 1, 0) and after == before, 'AX=%04X' % r['ax'])


def cd_case(tag, es, bx, cnt, lba, expect, closed=False):
    ide = AtaIde(Dev('cd', cd_image(), 'ATLAS CD MODEL'))
    m = post(ide, cd=1)
    if closed:
        close_a20(m)
    lin = (es << 4) + bx
    if not closed:
        m.uc.mem_write(lin, b'\xC3' * (2048 * cnt))
    m.uc.mem_write(0x0520, struct.pack('<BBHHHQ', 0x10, 0, cnt, bx, es, lba))
    if not ATAPI:
        # the same CD, CMOS 3Dh, packet and buffer on a board with no ATAPI driver: drive E0h does not exist
        pkt0 = bytes(m.mem(0x0520, 16))
        try:
            r, touched, ports = m.call13(ax=0x4200, dx=0xE0, ds=0, si=0x0520, max_insn=60_000_000)
        except Exception as e:
            check('RC1-R1 CD ' + tag, False, 'the call did not return: %s' % e)
            return
        want = bytes(ide.dev[0].media[2048 * lba:2048 * (lba + cnt)])
        pkt1 = bytes(m.mem(0x0520, 16))
        absent('CD', tag, m, ide, r, touched, ports, want, cnt, 2048, lin, None if closed else b'\xC3' * (2048 * cnt), 0x01)
        if expect != 'ok':      # the supported board must zero the EDD count word when it refuses; here the BIOS must not write the caller's packet at all
            check('RC1-R1 CD %s: NOT EXPOSED on %s: the caller\'s packet is not written (the count word still reads %d)' % (tag, BOARD, cnt), pkt1 == pkt0,
                  'packet before %s after %s' % (pkt0.hex(), pkt1.hex()))
        return
    try:
        r = m.int(0x13, ax=0x4200, dx=0xE0, ds=0, si=0x0520, max_insn=60_000_000)
    except Exception as e:
        check('RC1-R1 CD ' + tag, False, 'the call did not return: %s' % e)
        return
    want = bytes(ide.dev[0].media[2048 * lba:2048 * (lba + cnt)])
    count = struct.unpack('<H', m.mem(0x0522, 2))[0]
    judge('CD ' + tag, r, anywhere(m, want, cnt, 2048), lin, cnt, expect, 'count word %d' % count)
    if expect != 'ok':
        check('RC1-R1 CD %s: the EDD count word reads 0 (nothing transferred)' % tag, count == 0, 'count word %d' % count)


def zip_case(tag, es, bx, n, expect, closed=False):
    zi = S.zip_image()
    ide = AtaIde(Dev('zip', zi))
    c = cmos_default(); c[0x39] = 0; c[0x3D] = (1 << 4); fix_sums(c)
    m = RecM(img, syms, c, ram_kb=2048)
    m.ide = ide
    m.add_card(0x3D4)
    m.boot(0xF0000 + syms['post_setup_hook'], max_insn=40_000_000)
    if closed:
        close_a20(m)
    lin = (es << 4) + bx
    if not closed:
        m.uc.mem_write(lin, b'\xC3' * (512 * n))
    if not ATAPI:
        # the same Zip model and CMOS 3Dh on a board with no ATAPI driver: the Zip is not mapped as fixed disk 80h, and there is no ATA disk, so 80h does not exist
        try:
            r, touched, ports = m.call13(ax=0x0200 | n, bx=bx, cx=0x0002, dx=0x0080, es=es, max_insn=20_000_000)
        except Exception as e:
            check('RC1-R1 Zip ' + tag, False, 'the call did not return: %s' % e)
            return
        n75 = m.mem(0x475, 1)[0]
        absent('Zip CHS', tag, m, ide, r, touched, ports, bytes(zi[512:512 + 512 * n]), n, 512, lin, None if closed else b'\xC3' * (512 * n), 0x01,
               extra_ok=n75 == 0, extra='40:75 (fixed disks) = %d' % n75)
        return
    try:
        r = m.int(0x13, ax=0x0200 | n, bx=bx, cx=0x0002, dx=0x0080, es=es, max_insn=20_000_000)
    except Exception as e:
        check('RC1-R1 Zip ' + tag, False, 'the call did not return: %s' % e)
        return
    judge('Zip CHS ' + tag, r, anywhere(m, bytes(zi[512:512 + 512 * n]), n, 512), lin, n, expect)


def verify_case():
    m = post(AtaIde(S.disk(8192, 1)))
    r = m.int(0x13, ax=0x0401, bx=0xFFFF, cx=0x0001, dx=0x0080, es=0xFFFF, max_insn=20_000_000)
    check('RC1-R1 HD verify (AH=04h) with ES:BX = FFFF:FFFF (no buffer is used): AH=00', (r['ax'] >> 8, r['fl'] & 1) == (0, 0), 'AX=%04X CF=%d' % (r['ax'], r['fl'] & 1))


def floppy_case(tag, es, bx, expect, closed=False):
    F = prelude('tests/test_floppy_m9f.py', '# ======================= A.')
    c = cmos_default(); c[0x10] = 4 << 4; fix_sums(c)
    m = F['RF'](F['img'], F['syms'], c, ram_kb=2048, spin_ms=None, settle_ms=None)
    m.boot(0xF0000 + F['syms']['post_setup_hook'])
    m.preformat()
    pat = bytes((i * 7 + 3) & 255 for i in range(512))
    m.trk[(0, 0)]['data'][1][:] = pat
    for ah, cx in ((0, 0), (0x16, 0), (0x18, 79 << 8 | 18)):
        m.int(0x13, ax=ah << 8, cx=cx, dx=0)
    if closed:
        close_a20(m)
    lin = (es << 4) + bx
    if not closed:
        m.uc.mem_write(lin, bytes(512))
    r = m.int(0x13, ax=0x0201, cx=0x0001, dx=0x0000, bx=bx, es=es, max_insn=20_000_000)
    judge('floppy ' + tag, r, anywhere(m, pat, 1, 512), lin, 1, expect)


def emu_case(tag, es, bx, n, expect, closed=False):
    E = prelude('tests/test_m8.py', '# =============================================================================== A. detection at POST')
    iso = E['eltorito_iso'](2)
    if not ATAPI:
        # the same El Torito CD and CMOS 3Dh on a board with no ATAPI driver: there is no floppy emulation, so drive 00h is the real diskette drive, and CMOS 10h
        # says there is none ("no drive", AH=80h, never a fake success).  NX4 shows that INT 19h does not boot the CD.
        ide = E['Ide'](E['Dev']('cd', iso))
        m = post(ide, cd=1)
        if closed:
            close_a20(m)
        lin = (es << 4) + bx
        want = b''.join(bytes(iso[20 * 2048 + s * 512:20 * 2048 + s * 512 + 512]) for s in range(1, 1 + n))
        if not closed:
            m.uc.mem_write(lin, b'\xC3' * (512 * n))
        try:
            r, touched, ports = m.call13(ax=0x0200 | n, bx=bx, cx=0x0002, dx=0x0000, es=es, max_insn=20_000_000)
        except Exception as e:
            check('RC1-R1 emulated floppy ' + tag, False, 'the call did not return: %s' % e)
            return
        absent('emulated floppy', tag, m, ide, r, touched, ports, want, n, 512, lin, None if closed else b'\xC3' * (512 * n), 0x80,
               extra_ok=m.cmos[0x10] == 0, extra='CMOS 10h = %02Xh' % m.cmos[0x10])
        return
    m = E['bootm'](E['Ide'](E['Dev']('cd', iso)), cd=1, ram=2048)
    if not E['run19'](m) or E['bda'](m, 'EM_ACT') != 1:
        check('RC1-R1 emulated floppy ' + tag, False, 'could not run: the floppy-emulation CD boot did not happen')
        return
    if closed:
        close_a20(m)
    lin = (es << 4) + bx
    want = b''.join(bytes(iso[20 * 2048 + s * 512:20 * 2048 + s * 512 + 512]) for s in range(1, 1 + n))
    if not closed:
        m.uc.mem_write(lin, b'\xC3' * (512 * n))
    try:
        r = m.int(0x13, ax=0x0200 | n, bx=bx, cx=0x0002, dx=0x0000, es=es, max_insn=20_000_000)
    except Exception as e:
        check('RC1-R1 emulated floppy ' + tag, False, 'the call did not return: %s' % e)
        return
    found = anywhere(m, want, n, 512)
    if expect == 'ok':
        ok = (r['ax'] >> 8, r['fl'] & 1) == (0, 0) and found == [lin + 512 * i for i in range(n)] and r['bx'] == bx
        check('RC1-R1 emulated floppy %s: every sector at its physical address, AH=00, BX as passed' % tag, ok,
              'AX=%04X found at %s' % (r['ax'], ['%06X' % x if x >= 0 else 'none' for x in found[:4]]))
    else:
        judge('emulated floppy ' + tag, r, found, lin, n, 'refuse')


def run_r1():
    # the buffer below 1 MB (controls), including a run across a physical 64 KB boundary and a segment-offset wrap
    hd_case('control 2000:0000 x2', 0x2000, 0x0000, 2, 'ok')
    hd_case('control 1000:FE00 x2 (physical 64 KB boundary crossed)', 0x1000, 0xFE00, 2, 'ok')
    hd_case('control F000:FE00 x2 (offset wrap, ends at 100000h exactly)', 0xF000, 0xFE00, 2, 'ok')
    # the HMA with the gate open
    hd_case('FFFF:0010 x1', 0xFFFF, 0x0010, 1, 'ok')
    hd_case('FFFF:1000 x2', 0xFFFF, 0x1000, 2, 'ok')
    hd_case('FFF0:0000 x2 (second sector at 100100h)', 0xFFF0, 0x0000, 2, 'ok')
    hd_case('FFFF:FE00 x1 (the last sector of the window)', 0xFFFF, 0xFE00, 1, 'ok')
    hd_case('FFFF:0010 x1', 0xFFFF, 0x0010, 1, 'ok', fn=3)
    verify_case()
    # cannot be honoured: past FFFF:FFFF, and the HMA with the gate shut
    hd_case('FFFF:FF00 x1 (the sector passes FFFF:FFFF)', 0xFFFF, 0xFF00, 1, 'refuse')
    hd_case('FFFF:FE00 x2 (the second sector passes FFFF:FFFF; nothing of the first is written either)', 0xFFFF, 0xFE00, 2, 'refuse')
    hd_case('FFFF:FF00 x1', 0xFFFF, 0xFF00, 1, 'refuse', fn=3)
    hd_case('FFFF:0010 x1, address bit 20 shut', 0xFFFF, 0x0010, 1, 'refuse', closed=True)
    hd_case('FFF0:0000 x2, address bit 20 shut (the second sector reaches 100100h)', 0xFFF0, 0x0000, 2, 'refuse', closed=True)
    hd_case('FFFF:0510 x1, address bit 20 shut (aliases 0000:0500, free RAM)', 0xFFFF, 0x0510, 1, 'refuse', fn=3, closed=True)
    hd_case('control 2000:0000 x2, address bit 20 shut (a low buffer is fine)', 0x2000, 0x0000, 2, 'ok', closed=True)
    # ATAPI / CD
    cd_case('control 2000:0000 x2', 0x2000, 0, 2, 3, 'ok')
    cd_case('FFFF:0010 x1', 0xFFFF, 0x0010, 1, 3, 'ok')
    cd_case('FFFF:0010 x16 (two 16 KB chunks)', 0xFFFF, 0x0010, 16, 3, 'ok')
    cd_case('FFFF:FE00 x2 (the second sector passes FFFF:FFFF)', 0xFFFF, 0xFE00, 2, 3, 'refuse')
    cd_case('FFFF:C000 x16 (the second chunk passes FFFF:FFFF; the first is not written either)', 0xFFFF, 0xC000, 16, 3, 'refuse')
    cd_case('FFFF:0010 x1, address bit 20 shut', 0xFFFF, 0x0010, 1, 3, 'refuse', closed=True)
    zip_case('control 2000:0000 x4', 0x2000, 0, 4, 'ok')
    zip_case('FFFF:0010 x4', 0xFFFF, 0x0010, 4, 'ok')
    zip_case('FFFF:FF00 x4 (passes FFFF:FFFF)', 0xFFFF, 0xFF00, 4, 'refuse')
    zip_case('FFFF:0010 x4, address bit 20 shut', 0xFFFF, 0x0010, 4, 'refuse', closed=True)
    # the emulated floppy of an El Torito boot, and the real diskette
    emu_case('control 0000:7E00 x4', 0x0000, 0x7E00, 4, 'ok')
    emu_case('control F800:FE00 x4 (offset wrap, ends below 100000h)', 0xF800, 0xFE00, 4, 'ok')
    emu_case('FFFF:0010 x4', 0xFFFF, 0x0010, 4, 'ok')
    emu_case('FF00:F000 x4 (the third sector reaches 100000h through an ES step)', 0xFF00, 0xF000, 4, 'ok')
    emu_case('FFFF:FE00 x4 (passes FFFF:FFFF)', 0xFFFF, 0xFE00, 4, 'refuse')
    emu_case('FFFF:0010 x4, address bit 20 shut', 0xFFFF, 0x0010, 4, 'refuse', closed=True)
    floppy_case('control 2000:0123', 0x2000, 0x0123, 'ok')
    floppy_case('FFFF:0010', 0xFFFF, 0x0010, 'ok')
    floppy_case('FFFF:0010, address bit 20 shut', 0xFFFF, 0x0010, 'refuse', closed=True)


def run_r2():
    m = NS['boot_post']()
    uc = m.uc
    go, rd = NS['go'], NS['rd']
    m.cmos[0x30], m.cmos[0x31] = 0x00, 0x04
    m.cmos[0x0D] = 0x80
    base = 0xF0000 + syms['int15.m88']
    code = bytes(uc.mem_read(base, 40))
    i_out, i_in = code.index(b'\xE6\x70'), code.index(b'\xE4\x71')
    r = go(m, 0x15, ax=0x8800, flags=0x202)
    check('RC1-R2 control: undisturbed AH=88h', r['ax'] == 0x0400 and not r['fl'] & 1, 'AX=%04X CF=%d' % (r['ax'], r['fl'] & 1))

    def inject(at, label, expect_if):
        stop = {'hit': False}

        def hk(u, a, s, d):
            if not stop['hit']:
                stop['hit'] = True
                u.emu_stop()
        h = uc.hook_add(UC_HOOK_CODE, hk, None, at, at)
        m.cmos[0x0C] = 0xC0                     # a periodic interrupt is pending
        go(m, 0x15, ax=0x8800, flags=0x202)
        uc.hook_del(h)
        fl = uc.reg_read(UC_X86_REG_EFLAGS)
        ifl = (fl >> 9) & 1
        if ifl:                                  # the CPU would take IRQ 8 here: run the real INT 70h handler, back to the interrupted instruction
            sp = (uc.reg_read(UC_X86_REG_SP) - 6) & 0xFFFF
            ss = uc.reg_read(UC_X86_REG_SS)
            uc.mem_write((ss << 4) + sp, (at - 0xF0000).to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little') + (fl & 0xFFFF).to_bytes(2, 'little'))
            uc.reg_write(UC_X86_REG_SP, sp)
            off, seg = rd(m, 0x70 * 4), rd(m, 0x70 * 4 + 2)
            uc.reg_write(UC_X86_REG_EFLAGS, fl & ~0x200)
            uc.reg_write(UC_X86_REG_CS, seg)
            uc.emu_start((seg << 4) + off, at, 0, 100000)
        uc.emu_start(at, 0xF0000 + m.stub, 0, 100000)
        ax = uc.reg_read(UC_X86_REG_AX)
        return stop['hit'], ifl, ax, uc.reg_read(UC_X86_REG_EFLAGS) & 1

    hit, ifl, ax, cf = inject(base + i_out, 'before OUT', 0)
    check('RC1-R2 control: IRQ 8 (if the CPU takes it) before the index write', hit and ax == 0x0400 and not cf, 'IF=%d AX=%04X CF=%d' % (ifl, ax, cf))
    hit, ifl, ax, cf = inject(base + i_in, 'between OUT and IN', 1)
    check('RC1-R2 IRQ 8 (if the CPU takes it) between OUT 70h and IN 71h: AH=88h still AX=0400h', hit and ax == 0x0400 and not cf,
          'IF at the IN=%d (IRQ taken: %s) AX=%04X CF=%d' % (ifl, 'yes' if ifl else 'held by CLI', ax, cf))



def run_d7():
    """DISK-7 (review-m18.1): AH=02h/03h refused with 09h before any command must return AL = 0 (sectors done), as the out-of-geometry refusal does"""
    m = post(AtaIde(S.disk(8192, 1)), ram_kb=640)
    for fn, tag in ((2, 'read'), (3, 'write')):
        r = m.int(0x13, ax=fn << 8 | 0x80, bx=0x0001, cx=0x0001, dx=0x0080, es=0x1000, max_insn=20_000_000)
        check('RC1-D7 %s 128 sectors at an odd offset: AH=09h CF, AL=0' % tag, (r['ax'] >> 8, r['fl'] & 1, r['ax'] & 255) == (9, 1, 0), 'AX=%04X CF=%d' % (r['ax'], r['fl'] & 1))
        r = m.int(0x13, ax=fn << 8 | 0x81, bx=0x0000, cx=0x0001, dx=0x0080, es=0x1000, max_insn=20_000_000)
        check('RC1-D7 %s 129 sectors: AH=09h CF, AL=0' % tag, (r['ax'] >> 8, r['fl'] & 1, r['ax'] & 255) == (9, 1, 0), 'AX=%04X CF=%d' % (r['ax'], r['fl'] & 1))
    r = m.int(0x13, ax=0x0201, bx=0x0000, cx=0xFFC1, dx=0x0080, es=0x1000, max_insn=20_000_000)
    check('RC1-D7 control: a cylinder outside the geometry (the sibling refusal): AH=04h CF, AL=0', (r['ax'] >> 8, r['fl'] & 1, r['ax'] & 255) == (4, 1, 0),
          'AX=%04X CF=%d' % (r['ax'], r['fl'] & 1))
    r = m.int(0x13, ax=0x0201, bx=0x0000, cx=0x0001, dx=0x0080, es=0x1000, max_insn=20_000_000)
    check('RC1-D7 control: a good one-sector read: AH=00h, AL=1', (r['ax'], r['fl'] & 1) == (1, 0), 'AX=%04X CF=%d' % (r['ax'], r['fl'] & 1))


def run_i15():
    """I15-1 (review-m18.1): INT 15h AH=86h called with IF=1 from inside the IRQ 0 handler (IRQ 0 in service in the master 8259: it blocks every request
    of equal or lower priority, the RTC's IRQ 8 and the tick included) must not sleep in HLT.  Model: the 8259 in-service register as the CPU sees it
    through OCW3 (0Bh to port 20h selects ISR, 0Ah selects IRR); the test KM model has only the mask registers.  A HLT reached with IRQ0 in service is a
    hang on a real 8259.  Controls: IRQ 0 not in service (the HLT path must still be taken: the test sees HLTs), and IF=0 with IRQ 0 in service (spins)."""
    from capstone import Cs, CS_ARCH_X86, CS_MODE_16
    KM = NS['KM']
    o_in, o_out = KM._in, KM._out

    def n_in(self, uc, port, size, ud):
        if port == 0x20 and getattr(self, 'ocw3', 0x0A) == 0x0B:
            return self.isr
        return o_in(self, uc, port, size, ud)

    def n_out(self, uc, port, size, val, ud):
        if port == 0x20 and (val & 0x18) == 0x08:
            self.ocw3 = val & 0x0B
        return o_out(self, uc, port, size, val, ud)
    KM._in, KM._out = n_in, n_out
    try:
        a = syms['wt86']
        e = min(v for k, v in syms.items() if v > a and not k.startswith('wt86.'))
        hl = [i.address for i in Cs(CS_ARCH_X86, CS_MODE_16).disasm(bytes(img[a:e]), a) if i.mnemonic == 'hlt']
        for tag, isr, fl, want_hlt in (('control: IRQ 0 not in service, IF=1 (the HLT path)', 0, 0x202, True),
                                       ('control: IRQ 0 in service, IF=0 (spins)', 1, 0x002, False),
                                       ('IRQ 0 in service, IF=1: no HLT, the call returns', 1, 0x202, False)):
            m = NS['boot_post']()
            m.isr, m.ocw3 = isr, 0x0A
            m.imr[0x21] &= 0xFE                    # IRQ 0 unmasked, as the guard in wt86 reads it
            seen = {'hlt': False}

            def hk(u, ad, sz, d):
                seen['hlt'] = True
                u.emu_stop()
            hs = [m.uc.hook_add(UC_HOOK_CODE, hk, None, 0xF0000 + x, 0xF0000 + x) for x in hl]
            NS['go'](m, 0x15, ax=0x8600, cx=0, dx=1000, flags=fl, max_insn=12_000_000)
            for h in hs:
                m.uc.hook_del(h)
            pc = (m.uc.reg_read(UC_X86_REG_CS) << 4) + (m.uc.reg_read(UC_X86_REG_EIP) & 0xFFFF)
            back = pc == 0xF0000 + m.stub
            ok = (seen['hlt'] == want_hlt) and (back or want_hlt)
            check('RC1-I15 ' + tag, ok, 'HLT reached=%s returned=%s' % (seen['hlt'], back))
    finally:
        KM._in, KM._out = o_in, o_out


def run_f4():
    """FLOP-4 (review-m18.1): fd_dma programs 8237 channel 2 (flip-flop clear, address and count byte pairs) with interrupts on.  An ISR that clears the
    flip-flop (port 0Ch: every DMA driver's first step) between the two address bytes puts the high byte into the low byte and the transfer goes to the
    wrong place.  Model: the RF floppy controller of tests/test_floppy_m9f.py (its 8237 flip-flop), run up to its section A.  The ISR is applied where
    the CPU would take it (IF = 1 at the instruction after the first address byte), as its net effect on the flip-flop (port 0Ch; the writes after it
    leave the flip-flop clear again).  Control: the same ISR before fd_dma's own clear (harmless on both builds)."""
    from capstone import Cs, CS_ARCH_X86, CS_MODE_16
    ns = prelude('tests/test_floppy_m9f.py', '# ======================= A.')
    fimg, fsyms = ns['img'], ns['syms']
    a = fsyms['fd_dma']
    ins = list(Cs(CS_ARCH_X86, CS_MODE_16).disasm(bytes(fimg[a:a + 120]), a))
    o0a = next(i for i in ins if i.mnemonic == 'out' and i.op_str.startswith('0xa,'))
    outs4 = [k for k, i in enumerate(ins) if i.mnemonic == 'out' and i.op_str.startswith('4,')]
    after_lo = ins[outs4[0] + 1].address
    pat = bytes((i * 7 + 3) & 255 for i in range(512))
    for tag, at, expect in (('control: the ISR before fd_dma clears the flip-flop itself', o0a.address, 'ok'),
                            ('the ISR between the address low and high byte', after_lo, 'ok')):
        m = ns['mkm'](spin_ms=None, settle_ms=None)
        m.preformat()
        m.trk[(0, 0)]['data'][1][:] = pat
        for ah, cx in ((0, 0), (0x16, 0), (0x18, 79 << 8 | 18)):
            m.int(0x13, ax=ah << 8, cx=cx, dx=0)
        hit = {'n': 0, 'if': 0}

        def hk(u, ad, sz, d):
            if (u.reg_read(UC_X86_REG_EFLAGS) >> 9) & 1:
                hit['if'] += 1
                m.dma['ff'] = 0                  # the ISR's clear-flip-flop (and its four byte writes) as the flip-flop sees them
            hit['n'] += 1
        h = m.uc.hook_add(UC_HOOK_CODE, hk, None, 0xF0000 + at, 0xF0000 + at)
        m.uc.mem_write(0x20123, bytes(512))
        r = m.int(0x13, ax=0x0201, cx=0x0001, dx=0x0000, bx=0x0123, es=0x2000, max_insn=20_000_000)
        m.uc.hook_del(h)
        got = bytes(m.mem(0x20123, 512)) == pat
        check('RC1-F4 ' + tag + ': AH=0, the sector at 2000:0123', (r['ax'] >> 8) == 0 and got,
              'AH=%02X data ok=%s (ISR point reached %d, with IF=1 %d times)' % (r['ax'] >> 8, got, hit['n'], hit['if']))


def run_base():
    """RC1-BASE: the base memory this run models is the base memory POST found (only on a board with the base-memory locator)"""
    m = post(AtaIde(S.disk(8192, 1)))
    b413 = struct.unpack('<H', m.mem(0x413, 2))[0]
    r = m.int(0x12)
    # the harness gives open bus as read-only pages of FFh, mapped when first touched: so "not RAM" is "no writable region", read from the emulator's own map
    ram_above = [(lo, hi) for lo, hi, perms in m.uc.mem_regions() if perms & UC_PROT_WRITE and lo < 0xA0000 and hi >= BASE_KB * 1024]
    hole = bool(ram_above) if BASE_KB < 640 else False
    check('RC1-BASE %s with %d KB of base memory: 40:13 and INT 12h report %d (the top 1 KB is the private block)%s' % (BOARD, BASE_KB, BASE_KB - 1, '' if BASE_KB == 640 else '; no writable memory from there to 640 KB'),
          b413 == BASE_KB - 1 and r['ax'] == BASE_KB - 1 and not hole, '40:13=%d INT 12h AX=%d writable regions reaching above the base: %s' % (b413, r['ax'], ['%05X-%05X' % x for x in ram_above]))


def run_nx():
    """RC1-NX: what a board without ATLAS_ATAPI advertises.  Device models as in the rows above; every call is made with the port record on."""
    def probe(m, tag, **k):
        r, touched, ports = m.call13(**k)
        return r, touched, '%s AX=%04X BX=%04X CX=%04X DX=%04X CF=%d IDE accesses %d' % (tag, r['ax'], r['bx'], r['cx'], r['dx'], r['fl'] & 1, len(touched))

    for kind, mk in (('CD-ROM', lambda: (AtaIde(Dev('cd', cd_image(), 'ATLAS CD MODEL')), 1 << 2)), ('Zip', lambda: (AtaIde(Dev('zip', S.zip_image())), 1 << 4))):
        ide, c3d = mk()
        c = cmos_default(); c[0x39] = 0; c[0x3D] = c3d; fix_sums(c)
        m = RecM(img, syms, c, ram_kb=2048); m.ide = ide; m.add_card(0x3D4)
        m.boot(0xF0000 + syms['post_setup_hook'], max_insn=40_000_000)
        pk = [e for e in ide.log if e[0] in ATAPI_EVENTS]
        n75 = m.mem(0x475, 1)[0]
        check('RC1-NX2 %s on the channel, CMOS 3Dh asking for it: POST sends no packet command and counts no fixed disk (40:75 = 0)' % kind, not pk and n75 == 0,
              '40:75=%d packet events %s, channel log %s' % (n75, pk[:3], [e[0] if e[0] != 'ata-cmd' else 'ata-cmd %02Xh' % e[2] for e in ide.log][:10]))
        res = []
        for dl in (0x80, 0xE0):
            r, t1, s1 = probe(m, 'AH=08h DL=%02Xh' % dl, ax=0x0800, dx=dl)
            ok1 = (r['fl'] & 1) == 1 or (r['dx'] & 255) == 0                      # no drive parameters: CF, or a drive count of 0
            r, t2, s2 = probe(m, 'AH=15h DL=%02Xh' % dl, ax=0x1500, dx=dl)
            ok2 = (r['fl'] & 1) == 1 or (r['ax'] >> 8) == 0                       # CF, or type 0 = no such drive (never 1/2/3 = a drive is there)
            r, t3, s3 = probe(m, 'AH=41h DL=%02Xh' % dl, ax=0x4100, bx=0x55AA, dx=dl)
            ok3 = (r['fl'] & 1) == 1 and r['bx'] != 0xAA55                        # no INT 13h extensions answered for it
            res.append((dl, ok1 and ok2 and ok3 and not (t1 or t2 or t3), ' / '.join((s1, s2, s3))))
        for dl, ok, s in res:
            check('RC1-NX3 %s on the channel: drive %02Xh is not advertised (AH=08h, AH=15h, AH=41h) and asking touches no IDE port' % (kind, dl), ok and not [e for e in ide.log if e[0] in ATAPI_EVENTS], s)
        if kind == 'CD-ROM':
            r, t4, s4 = probe(m, 'AH=4Bh AL=01h DL=E0h', ax=0x4B01, dx=0xE0, ds=0, si=0x0520)
            # reported, not counted: a board WITH the driver answers CF=1 here as well while no emulation is active, so this line cannot be driven red
            print('INFO RC1-NX3 CD-ROM on the channel: the El Torito status call (AH=4Bh AL=01h): %s (not a check: it has no RED)' % s4)

    # NX4: INT 19h with nothing but a bootable El Torito CD
    E = prelude('tests/test_m8.py', '# =============================================================================== A. detection at POST')
    iso = E['eltorito_iso'](2)
    ide = E['Ide'](E['Dev']('cd', iso))
    m = post(ide, cd=1)
    boot = bytes(iso[20 * 2048:20 * 2048 + 512])
    seen = {'7c00': False}

    def hk(u, a, s, d):
        seen['7c00'] = True
        u.emu_stop()
    h = m.uc.hook_add(UC_HOOK_CODE, hk, None, 0x7C00, 0x7C00)
    m.io, m.rec = [], True
    try:
        m.int(0x19, max_insn=6_000_000)
        how = 'returned'
    except Exception as e:
        how = 'stopped: %s' % str(e)[:60]
    m.rec = False
    m.uc.hook_del(h)
    pk = [e for e in ide.log if e[0] in ATAPI_EVENTS]
    at7c = bytes(m.mem(0x7C00, 512))
    check('RC1-NX4 INT 19h with only a bootable El Torito CD (CMOS 3Dh: CD first): no packet command, the CD boot image is not at 0000:7C00 and 0000:7C00 is never executed',
          not pk and at7c != boot and not seen['7c00'] and all(x < 0 for x in anywhere(m, boot, 1, 512)),
          'INT 19h %s within 6,000,000 instructions; packet events %s; channel log %s' % (how, pk[:3], [e[0] for e in ide.log][:8]))


def run_nx_exec():
    """RC1-NX5, last: nothing in this run executed the ATAPI / El Torito modules; control: the counter does count"""
    rg = atapi_ranges()
    size = sum(hi - lo for lo, hi, _ in rg)
    n, first, machines = AEXEC['n'], AEXEC['first'], AEXEC['machines']
    check('RC1-NX5 %s: no instruction of the ATAPI / El Torito modules (%s; %d bytes assembled into the image, no call site in this profile) was executed in any of the %d machines of this run, from reset on'
          % (BOARD, ', '.join('%s %05X-%05X' % (f, lo, hi - 1) for lo, hi, f in rg), size, machines), n == 0 and machines > 0,
          '%d instruction(s) executed there%s' % (n, '' if first is None else ', the first at %05X' % first))
    m = post(AtaIde(S.disk(8192, 1)))
    before = AEXEC['n']
    try:
        m.uc.reg_write(UC_X86_REG_CS, 0xF000)
        m.uc.emu_start(0xF0000 + rg[0][0], 0, 0, 1)      # one instruction at the first byte of atapi.inc, run on purpose
    except Exception:
        pass
    check('RC1-NX5 control: the counter counts (one instruction run on purpose at %05X is seen)' % rg[0][0], AEXEC['n'] == before + 1, 'counted %d' % (AEXEC['n'] - before))


if (not WANT or 'RC1-BASE' in WANT) and BASEMEM:
    run_base()
if (not WANT or 'RC1-NX' in WANT) and not ATAPI:
    run_nx()
if not WANT or 'RC1-F4' in WANT:
    run_f4()
if not WANT or 'RC1-I15' in WANT:
    run_i15()
if not WANT or 'RC1-D7' in WANT:
    run_d7()
if not WANT or 'RC1-R1' in WANT:
    run_r1()
if not WANT or 'RC1-R2' in WANT:
    run_r2()
if FORCED and BOARD != 'pb686':
    print('INFO board %s: %d prelude image(s) built for %s where the prelude names %s' % (BOARD, len(FORCED), BOARD, sorted({str(a) for a, _ in FORCED})))
if BASE_KB != 640 or BASEMEM:
    print('INFO base memory %d KB in every machine of this run (board %s)' % (BASE_KB, BOARD))
if not WANT and not ATAPI:
    run_nx_exec()
if PRETEND:
    print('INFO RC1_PRETEND_NO_ATAPI=1: RED run, board %s is treated as if it had no ATAPI driver; the NOT EXPOSED and RC1-NX rows are expected to FAIL' % BOARD)
print('%d PASS, %d FAIL' % (T['PASS'], T['FAIL']))
sys.exit(1 if T['FAIL'] else 0)
