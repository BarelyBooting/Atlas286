# SPDX-License-Identifier: MIT
"""Atlas 0.95: MFM hard disks on a WD1003-class controller (src/storage/mfm.inc), on the controller model of tests/wd1003_model.py. Unicorn, 86box-neat and
ibm5170. The model is a reading of the manuals, so a pass here says that the driver and that reading agree; nothing here ran on a real controller.

Every machine ends with the model's list of violations (Wd1003.bad): it must be empty in every row that does not say otherwise.

  B  POST: a type set by hand makes the disk 80h, INT 19h boots it; without a type, with a bad CMOS sum, with an IDE disk there, with the primary channel off,
     with a card's ROM on INT 13h, no head moves and nothing is written; slow drives, Esc, no track 0; the CMOS type bytes stay as entered
     a partition table that proves another geometry changes nothing (src/storage/partgeo.inc is for disks with LBA)
  R  reads, writes, verify, long transfers, seeks and the small calls, across tracks and cylinders, against the model's own contents
  E  each fault of the model -> its INT 13h status and the number of sectors done
  F  AH=05h: only a whole, valid table on a track of this drive reaches the controller; an IDE disk still refuses
  S  the Setup panel: what each key does to the type bytes and to the screen, only F10 saves, and POST boots from what it saved
  RED rows: each build with one thing taken out must fail the row that covers it.

Usage: python tests/test_mfm.py [86box-neat|ibm5170] [--no-red]     exit 1 on a FAIL or a RED not caught."""
import sys, collections
sys.path.insert(0, 'tests')
from harness import *
from ata_model import AtaDev, AtaIde
from priv import PH
from screen import Screen, setup_any
from setupnav import SetupNav
from wd1003_model import Wd1003, Drive, pat, ecc

BOARDS = [a for a in sys.argv[1:] if a in ('86box-neat', 'ibm5170')] or ['86box-neat', 'ibm5170']
tally = collections.Counter()
AH = lambda r: r['ax'] >> 8 & 255
AL = lambda r: r['ax'] & 255
CF = lambda r: r['fl'] & 1
BUF = 0x20000
BOOT = b'\xFA\xEB\xFE' + bytes(507) + b'\x55\xAA'
fill = lambda c, h, s: BOOT if (c, h, s) == (0, 0, 1) else pat(c, h, s)


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:300]); sys.stdout.flush()


def red(name, bad, msg=''):
    tally['RED-CAUGHT' if bad else 'RED-MISSED'] += 1
    print('PASS RED' if bad else 'FAIL RED', name, '|', str(msg)[:300]); sys.stdout.flush()


def cmos(*types, user=(), off=False):
    """types = (unit 0, unit 1), 0 = Auto; user = {unit: (cylinders, heads, precompensation, sectors)}"""
    c = cmos_default(checksum=False)
    user = dict(user)
    for u, t in enumerate(types):
        if not t: continue
        c[0x3C] |= 0x80 >> u
        n = t if t < 15 else 15
        c[0x12] |= n << (0 if u else 4)
        if n == 15: c[0x19 + u] = t
        if u in user:
            cy, h, p, s = user[u]
            c[0x1B + 9 * u:0x24 + 9 * u] = bytes([cy & 255, cy >> 8, h, p & 255, p >> 8, 8 if h > 8 else 0, 0, 0, s])
    if off: c[0x3B] |= 4
    fix_sums(c)
    return c


_img = {}
def mach(board, ide, c, defs=(), until='int19', roms=(), esc=False):
    if (board, defs) not in _img: _img[board, defs] = build(defs, board=board)
    img, syms = _img[board, defs]
    m = Machine(img, syms, c, ram_kb=640)
    for s in [s for s in ('mon_window', 'post_setup_hook') if s in syms]: m.uc.mem_write(0xF0000 + syms[s], b'\xC3')
    m.add_card(0x3D4)
    m.ide, m.extra = ide, list(roms)

    def skip(uc, a, size, ud):          # the reads of a pass that can only see "not yet" are counted, not run
        cx = uc.reg_read(UC_X86_REG_CX)
        w = m.ide
        if isinstance(w, Wd1003) and cx > 8 and (w.stuck or w.drv is None or w.t + cx < w.drv.ready_at):
            uc.reg_write(UC_X86_REG_CX, 4); w.t += cx - 4
    for s in ('mf_w.i', 'm3a_ata_wait.inner'):
        if s in syms: m.uc.hook_add(UC_HOOK_CODE, skip, None, 0xF0000 + syms[s], 0xF0000 + syms[s])
    if esc and 'mt_esc' in syms:
        def key(uc, a, size, ud):
            if isinstance(m.ide, Wd1003) and any(x[0] == 'cmd' for x in m.ide.log) or m.ide.t > 5000:
                uc.mem_write(0x41E, b'\x1B\x01'); uc.mem_write(0x41A, b'\x1E\x00\x20\x00')
        a = 0xF0000 + syms['mt_esc']; m.uc.hook_add(UC_HOOK_CODE, key, None, a, a)
    m.at = m.boot(0x7C00 if until == 'boot' else 0xF0000 + syms[until], max_insn=400_000_000)
    m.text = bytes(m.post_com or b'').decode('latin-1')
    m.scr = '\n'.join(Screen.read(m).rows_noattr('the drive name in the report; its colours are the report code, unchanged'))
    return m


def i13(m, ah, al=0, c=0, h=0, s=1, u=0, bx=0, es=BUF >> 4, n=200_000_000):
    return m.int(0x13, ax=ah << 8 | al, bx=bx, cx=(c & 255) << 8 | (c >> 8 & 3) << 6 | s, dx=h << 8 | 0x80 | u, es=es, max_insn=n)


def chs(n, heads=4, spt=17): return n // (heads * spt), n // spt % heads, n % spt + 1
def lba(c, h, s, heads=4, spt=17): return (c * heads + h) * spt + s - 1
def with_alt(f):
    """the same row on a card that also gives its status at 3F6h (Wd1003.ALT); the other rows run on one that has nothing to read there, like IBM's"""
    def g(board, defs=()):
        Wd1003.ALT = True
        try: return f(board, defs)
        finally: Wd1003.ALT = False
    g.__name__ = f.__name__ + '_alt'
    return g


ST225 = lambda **k: Drive(615, 4, 17, fill=fill, **k)


def one(board, defs=(), typ=2, drive=None, card='wa2', **k):
    ctl = Wd1003(drive or ST225(), None, card=card)
    return mach(board, ctl, cmos(typ), defs, **k), ctl


# ------------------------------------------------------------------------------------------------------------------------------------------------------- B
def tag(m, n=0x41):
    """the last byte of the INT 41h / 46h table: the type of an MFM disk, 0 for every other (MFMFMT.COM asks for it)"""
    v = m.mem(n * 4, 4); return m.mem((v[2] | v[3] << 8) * 16 + (v[0] | v[1] << 8) + 15, 1)[0]


def b_boot(board, defs=()):
    m, w = one(board, defs, until='boot')
    return m.at == (0, 0x7C00) and tag(m) == 2 and m.mem(0x7C00, 512) == BOOT and m.uc.reg_read(UC_X86_REG_DX) & 255 == 0x80 and m.mem(0x475, 1) == b'\1' and not w.bad \
        and not w.cmds(0x30, 0x32, 0x50) and '20 MB  Type 2, 615/4/17' in m.scr, (m.at, m.mem(0x475, 1), w.bad[:3], [l for l in m.text.splitlines() if 'isk' in l])


def b_none(board, defs=()):
    out = []
    for nm, c in (('no type', cmos(0)), ('bad sum', cmos(2)), ('bad 38h sum', cmos(2)), ('type 15', cmos(15)), ('type 30', cmos(30))):
        if nm == 'bad sum': c[0x2F] ^= 1
        if nm == 'bad 38h sum': c[0x3F] ^= 1
        w = Wd1003(ST225()); m = mach(board, w, c, defs)
        if w.touched() or w.bad or m.mem(0x475, 1) != b'\0' or w.cmds(0x91, 0x10, 0x20, 0x30, 0x40, 0x41, 0x50, 0x70): out.append((nm, w.cmds()[:4], w.bad[:2], m.mem(0x475, 1)))
        elif nm == 'no type' and 'drive 0: if it is an MFM drive, set its type in Setup' not in m.text or max((len(l) for l in m.text.splitlines() if 'MFM' in l), default=0) > 79: out.append((nm, 'not said'))
        elif nm == 'no type' and 'drive 1' in m.text: out.append((nm, 'speaks of a drive that is not there'))
    return not out, out


def b_ide(board, defs=()):
    ide = AtaIde(master=AtaDev(8192, model='IDE DISK MODEL')); m = mach(board, ide, cmos(2), defs)
    r = i13(m, 2, 1, 0, 0, 2)
    f = i13(m, 5, 1)
    return m.mem(0x475, 1) == b'\1' and tag(m) == 0 and AH(r) == 0 and m.mem(BUF, 512) == bytes(AtaDev.pat(1)) and 'Type 2' not in m.scr and AH(f) == 0x0C, (AH(r), AH(f), m.mem(0x475, 1))


def b_off(board, defs=()):
    w = Wd1003(ST225()); m = mach(board, w, cmos(2, off=True), defs)
    return not w.log and m.mem(0x475, 1) == b'\0', w.log[:4]


def b_rom(board, defs=()):
    """a card's ROM that runs before hd_init and takes INT 13h: Atlas's driver leaves the drive alone"""
    r = bytearray(512); r[0:3] = b'\x55\xAA\1'
    r[3:20] = bytes([0x1E, 0x31, 0xC0, 0x8E, 0xD8, 0xC7, 0x06, 0x4C, 0, 0x20, 0, 0x8C, 0x0E, 0x4E, 0, 0x1F, 0xCB])
    r[0x20] = 0xCF; r[511] = -sum(r) & 255
    w = Wd1003(ST225()); m = mach(board, w, cmos(2), defs, roms=[(0xC4000, bytes(r))])
    v = m.mem(0x4C, 4)
    return v[2:] == b'\x00\xC4' and not w.touched() and not w.bad and m.mem(0x475, 1) == b'\0', (v, w.log[:4])


def b_spin(board, defs=()):
    m, w = one(board, defs, drive=ST225(ready_at=150_000), until='boot')
    return m.at == (0, 0x7C00) and not w.bad and ': waiting, Esc skips it' in m.text, (m.at, w.t, w.bad[:3])


def b_dead(board, defs=()):
    a, w = one(board, defs, drive=ST225(ready_at=1 << 60))
    b, x = one(board, defs, drive=ST225(ready_at=1 << 60), esc=True)
    d = ST225(); d.no_track0 = True
    n, y = one(board, defs, drive=d)
    ok = all(q.mem(0x475, 1) == b'\0' and not z.bad for q, z in ((a, w), (b, x), (n, y)))
    return ok and 'not ready' in a.text and 'not ready' in b.text and x.t < w.t / 4 and 'track 0 not found' in n.text, (w.t, x.t, w.bad[:2], y.bad[:2], y.cmds()[:6])


def b_cmos(board, defs=()):
    out = []
    for c, d in ((cmos(2), (ST225(), None)), (cmos(0, 13), (None, Drive(306, 8, 17))), (cmos(20, 47, user={1: (900, 5, 300, 17)}), (Drive(733, 5, 17), Drive(900, 5, 17)))):
        c0 = bytes(c); w = Wd1003(*d); m = mach(board, w, c, defs)
        keep = [i for u in (0, 1) if c0[0x3C] & 0x80 >> u for i in (0x19 + u, *range(0x1B + 9 * u, 0x24 + 9 * u))]
        nib = (0xF0 if c0[0x3C] & 0x80 else 0) | (0x0F if c0[0x3C] & 0x40 else 0)
        got = bytes(m.cmos)
        if any(got[i] != c0[i] for i in keep) or (got[0x12] ^ c0[0x12]) & nib or (got[0x3C] ^ c0[0x3C]) & 0xC0 or not sums_ok(got): out.append((c0[0x12:0x2D].hex(), got[0x12:0x2D].hex()))
    return not out, out


def b_two(board, defs=()):
    w = Wd1003(ST225(), Drive(1024, 9, 17)); m = mach(board, w, cmos(2, 47, user={1: (1024, 9, 0xFFFF, 17)}), defs)
    a, r1 = i13(m, 2, 3, 100, 2, 16), m.mem(BUF, 1536)
    b, r2 = i13(m, 2, 3, 1020, 8, 16, u=1), m.mem(BUF, 1536)
    p = i13(m, 8, u=1)
    return m.mem(0x475, 1) == b'\2' and AH(a) == AH(b) == 0 and r1 == b''.join(pat(*chs(lba(100, 2, 16) + i)) for i in range(3)) \
        and r2 == b''.join(pat(*chs(lba(1020, 8, 16, 9) + i, 9)) for i in range(3)) and p['dx'] == 0x0802 and p['cx'] == 0xFED1 and not w.bad, (AH(a), AH(b), hex(p['cx']), hex(p['dx']), w.bad[:3])


def b_step(board, defs=()):
    """a drive with a step buffer runs at 35 us; one without shows at POST that it loses steps and gets 3.5 ms, and then every read is right the first time"""
    out = []
    for buf, code in ((True, 0x10), (False, 0x17)):
        m, w = one(board, defs, drive=ST225(buffered=buf)); w.log.clear()
        for c in (400, 3, 610, 611): 
            r = i13(m, 2, 1, c, 1, 5)
            if AH(r) or m.mem(BUF, 512) != pat(c, 1, 5): out.append((buf, c, hex(AH(r))))
        if [x for x in w.log if x[0] == 'lost']: out.append((buf, 'lost steps'))
        w.log.clear(); i13(m, 0x11)
        if [x[2] for x in w.cmds(0x10)] != [code]: out.append((buf, w.cmds()))
        out += w.bad[:2]
    return not out, out


def b_wah(board, defs=()):
    m, w = one(board, defs, card='wah'); r = i13(m, 2, 1, 300, 1, 5)
    return AH(r) == 0 and m.mem(BUF, 512) == pat(300, 1, 5) and not w.bad, (hex(AH(r)), w.bad[:3])


class Trace:
    """every port access of a channel model, with its value"""
    def __init__(self, ide): self.ide, self.log = ide, []
    def rd(self, p, s): v = self.ide.rd(p, s); self.log.append(('r', p, s, v)); return v
    def wr(self, p, v, s): self.log.append(('w', p, s, v)); return self.ide.wr(p, v, s)
    def __getattr__(self, a): return getattr(self.__dict__['ide'], a)


def b_auto(board, defs=()):
    """types on Auto: IDE disks see the same accesses, give the same answers and leave the same CMOS and screen as in the build without MFM"""
    out = []
    for nm, mk in (('LBA', lambda: AtaIde(master=AtaDev(8192))), ('CHS only', lambda: AtaIde(master=AtaDev(8160, lba=False, chs=(120, 4, 17)))),
                   ('two', lambda: AtaIde(master=AtaDev(8192), slave=AtaDev(4096))), ('none', lambda: AtaIde()), ('stuck', lambda: AtaIde(master=AtaDev(8192, stuck_busy=True)))):
        res = []
        for d in (tuple(defs), ('-DM19_NO_MFM',)):
            t = Trace(mk()); m = mach(board, t, cmos(0), d); n = len(t.log)
            r = [i13(m, f, 1, c, 0, s, u=u, n=20_000_000) for u in (0, 1) for f, c, s in ((2, 1, 2), (3, 1, 3), (4, 0, 1), (5, 0, 1), (8, 0, 1), (9, 0, 1), (0x0A, 0, 1), (0x0B, 0, 1), (0x0C, 1, 1), (0x0D, 0, 1), (0, 0, 1),
                                                                                (0x10, 0, 1), (0x11, 0, 1), (0x14, 0, 1), (0x15, 0, 1), (0x41, 0, 1), (2, 0, 1))]
            res.append(([(x['ax'], x['cx'], x['dx'], x['fl'] & 1) for x in r], bytes(m.cmos[0x10:0x40]), m.mem(0xB8000, 4000), m.mem(0x475, 1), t.log[:n], t.log[n:]))
        if nm == 'none' and not defs:          # nothing at 3F6h: one look at 1F7h for a controller without an alternate status, and nothing else
            p = [i for i, x in enumerate(res[0][4]) if x not in res[1][4]]; n = len(res[0][4]) - len(res[1][4]); l = res[0][4]
            k = next((i for i, (x, y) in enumerate(zip(l, res[1][4])) if x != y), len(res[1][4]))
            if n != 1 or l[k][:2] != ('r', 0x1F7): out.append(('none', 'more than one read of 1F7h', n, l[k:k + 3]))
            del l[k]
        for what, a, b in zip(('INT 13h', 'CMOS', 'screen', '40:75', 'ports in POST', 'ports in INT 13h'), *res):
            if what == 'screen': a, b = (bytes(x) for x in (a, b)); a, b = a[320:], b[320:]     # whole cells, character and attribute, from row 2: rows 0-1 carry the build's name
            if a != b: out.append((nm, what, len(a), len(b), next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), 'length')))
        if nm == 'LBA' and not res[0][4]: out.append('no port access at all: nothing was compared')
    return not out, out


# ------------------------------------------------------------------------------------------------------------------------------------------------------- R
def r_all(board, defs=()):
    m, w = one(board, defs); out = []
    def ok(n, c, msg=''):
        if not c: out.append((n, msg))
    first = lba(10, 3, 15); w.log.clear()
    r = i13(m, 2, 40, 10, 3, 15, bx=0x123)
    ok('read 40', AH(r) == 0 and AL(r) == 40 and not CF(r) and m.mem(BUF + 0x123, 40 * 512) == b''.join(pat(*chs(first + i)) for i in range(40)) and len(w.cmds(0x20)) == 1, (hex(r['ax']), w.cmds()))
    d = bytes((i * 37 + 11 + (i >> 8)) & 255 for i in range(40 * 512)); m.uc.mem_write(BUF + 0x300, d)
    r = i13(m, 3, 40, 10, 3, 15, bx=0x300)
    ok('write 40', AH(r) == 0 and AL(r) == 40 and b''.join(w.d[0].sec(*chs(first + i)).data for i in range(40)) == d and len([x for x in w.log if x[0] == 'write']) == 40, hex(r['ax']))
    ok('precompensation', w.wr1 == 75, w.wr1)
    r = i13(m, 2, 128, 200, 0, 1); ok('read 128', AH(r) == 0 and AL(r) == 128 and m.mem(BUF, 65536) == b''.join(pat(*chs(lba(200, 0, 1) + i)) for i in range(128)), hex(r['ax']))
    w.log.clear()
    for n, a in (('0 sectors', (2, 0)), ('129', (2, 129))): r = i13(m, *a); ok(n, CF(r) and AH(r) in (1, 9) and not w.cmds(), hex(r['ax']))
    r = i13(m, 2, 128, bx=1); ok('128 at an odd offset', AH(r) == 9 and not w.cmds(), hex(r['ax']))
    for a in ((615, 0, 1), (0, 4, 1), (0, 0, 18), (0, 0, 0)):
        for f in (2, 3, 4, 0x0A, 0x0B): r = i13(m, f, 1, *a); ok('range %s %02X' % (a, f), CF(r) and AH(r) == 4 and not w.cmds(), hex(r['ax']))
    r = i13(m, 3, 2, 614, 3, 17); ok('past the end', CF(r) and AH(r) == 4 and not w.cmds(), hex(r['ax']))
    r = i13(m, 2, 1, 614, 3, 17); ok('last sector', AH(r) == 0 and m.mem(BUF, 512) == pat(614, 3, 17), hex(r['ax']))
    r = i13(m, 4, 128, 5, 0, 1); ok('verify', AH(r) == 0 and len(w.cmds(0x40)) == 1, hex(r['ax']))
    r = i13(m, 0x0A, 3, 7, 1, 16); want = b''.join(pat(*chs(lba(7, 1, 16) + i)) + ecc(pat(*chs(lba(7, 1, 16) + i))) for i in range(3))
    ok('read long', AH(r) == 0 and m.mem(BUF, 1548) == want, hex(r['ax']))
    m.uc.mem_write(BUF, b'\x01' + bytes(511) + ecc(bytes(512))); r = i13(m, 0x0B, 1, 8, 1, 1); q = i13(m, 2, 1, 8, 1, 1, bx=0x800)
    ok('write long with one wrong bit, read back corrected', AH(r) == 0 and AH(q) == 0x11 and CF(q) and m.mem(BUF + 0x800, 512) == bytes(512), (hex(r['ax']), hex(q['ax'])))
    for f in (0x0C, 0x10, 0x11, 0x0D, 0x00, 0x14, 0x0C): r = i13(m, f, 1, 612, 1, 1); ok('AH=%02X' % f, AH(r) == 0 and not CF(r), hex(r['ax']))
    m.uc.mem_write(PH('HD_CUR'), b'\0'); r = i13(m, 0x14); ok('AH=14h puts HD_CUR back', AH(r) == 0 and m.mem(PH('HD_CUR'), 1) == b'\0', m.mem(PH('HD_CUR'), 1)); r = i13(m, 0x0C, 1, 612, 1, 1)
    ok('seek went there', w.d[0].pos == 612, w.d[0].pos)
    r = i13(m, 0x0C, 0, 615); ok('seek too far', AH(r) == 0x40 and CF(r), hex(r['ax']))
    r = i13(m, 8); ok('params', AH(r) == 0 and r['cx'] == 0x6591 and r['dx'] == 0x0301, (hex(r['cx']), hex(r['dx'])))
    r = i13(m, 0x15); ok('type', AH(r) == 3 and (r['cx'] << 16 | r['dx']) == 614 * 68, (r['cx'], r['dx']))
    v = m.mem(0x41 * 4, 4); a = int.from_bytes(v[2:], 'little') * 16 + int.from_bytes(v[:2], 'little'); t = m.mem(a, 16)
    ok('INT 41h', t[:3] == b'\x67\x02\x04' and t[5:7] == b'\x2C\x01' and t[14] == 17, t.hex())
    for f in (6, 7, 0x0E, 0x12, 0x41, 0x42, 0x48): r = i13(m, f, 1); ok('AH=%02X refused' % f, CF(r) and AH(r) == 1, hex(r['ax']))
    m.uc.mem_write(a, b'\x2C\x01'); r = i13(m, 9); q = i13(m, 8); x = i13(m, 2, 1, 300, 0, 1)
    ok('AH=09h takes the table', AH(r) == 0 and q['cx'] == 0x2A51 and AH(x) == 4, (hex(r['ax']), hex(q['cx']), hex(x['ax'])))
    ok('no violation', not w.bad, w.bad[:4])
    return not out, out[:4]


def r_big(board, defs=()):
    m, w = one(board, defs, typ=9, drive=Drive(900, 15, 17)); out = []
    for c, h, s in ((0, 7, 17), (5, 8, 1), (899, 14, 17), (450, 12, 3)):
        r = i13(m, 2, 1, c, h, s)
        if AH(r) or m.mem(BUF, 512) != pat(c, h, s): out.append((c, h, s, hex(r['ax'])))
    return not out and not w.bad, (out, w.bad[:3])


# ------------------------------------------------------------------------------------------------------------------------------------------------------- E
def e_all(board, defs=()):
    out = []
    def go(nm, fault, f, want, done=None, card='wa2', again=0):
        m, w = one(board, defs, card=card); d = w.d[0]; w.log.clear()
        x = fault(w, d, d.sec(20, 1, 6))
        r = i13(m, f, 5, 20, 1, 4)
        if AH(r) != want or bool(CF(r)) != bool(want) or done is not None and AL(r) != done or m.mem(0x474, 1)[0] != want: out.append((nm, hex(r['ax']), 'want %02X %s' % (want, done)))
        if x: x()
        r = i13(m, 0); r = i13(m, 2, 1, 30, 0, 1)
        if AH(r) != again: out.append((nm, 'then a reset and a read', hex(r['ax'])))
        if w.bad: out.append((nm, w.bad[:2]))
    def st(**k): return lambda w, d, s: [setattr(s, a, b) for a, b in k.items()] and None
    bad = lambda w, d, s: setattr(s, 'ecc', bytes(4))
    def flip(w, d, s): s.data = bytes([s.data[0] ^ 1]) + s.data[1:]
    go('ID lost', st(id_ok=False), 2, 0x04, 2); go('no data mark', st(dam=False), 2, 0x02, 2); go('bad block', st(flag=True), 2, 0x0A, 2)
    go('data ECC', bad, 2, 0x10, 2); go('corrected', flip, 2, 0x11, 5); go('verify ECC', bad, 4, 0x10); go('verify corrected', flip, 4, 0x11)
    go('write, ID lost', st(id_ok=False), 3, 0x04, 2)
    def dev(a, v, back=None):
        def f(w, d, s):
            old = getattr(d, a); setattr(d, a, v)
            return lambda: setattr(d, a, old if back is None else back)
        return f
    go('no index', dev('no_index', True), 2, 0x04, 0); go('not ready', dev('ready_at', 1 << 60), 2, 0xAA, 0)
    go('write fault on', dev('wf', True), 3, 0xCC, 0); go('write fault in a write', lambda w, d, s: (setattr(d, 'wf_on_write', 'plain'), lambda: setattr(d, 'wf', False))[1], 3, 0xCC, 0)
    go('latched write fault, cleared by the reset', dev('wf_on_write', 'latched', False), 3, 0xCC, 0)
    go('stuck busy', lambda w, d, s: (setattr(w, 'stuck', True), lambda: setattr(w, 'stuck', False))[1], 2, 0x80, 0)
    go('WAH: write fault in a write', lambda w, d, s: (setattr(d, 'wf_on_write', 'plain'), lambda: setattr(d, 'wf', False))[1], 3, 0xCC, 0, 'wah')
    m, w = one(board, defs); w.d[0].no_track0 = True; r = i13(m, 0x11)
    if AH(r) != 0x40: out.append(('Restore, no track 0', hex(r['ax'])))
    return not out, out[:5]


# ------------------------------------------------------------------------------------------------------------------------------------------------------- F
def table(spt=17, bad=()): 
    order = [1 + i * 6 % 17 for i in range(17)]
    return b''.join(bytes([0x80 if s in bad else 0, s]) for s in order).ljust(512, b'\0')


def f_fmt(board, defs=()):
    w = Wd1003(ST225(), Drive(900, 15, 17), allow_format=True); m = mach(board, w, cmos(2, 9), defs); out = []
    if w.cmds(0x50): out.append('POST formatted')
    w.log.clear()
    for nm, t in (('flag 20h', b'\x20' + table()[1:]), ('sector 0', table()[:1] + b'\0' + table()[2:]), ('sector 18', table()[:33] + b'\x12' + table()[34:])):
        m.uc.mem_write(BUF, t); r = i13(m, 5, 1, 50, 1)
        if not CF(r) or w.cmds(): out.append((nm, hex(r['ax'])))
    m.uc.mem_write(BUF, table(bad=(3,)))
    for a in ((615, 0), (0, 4)):
        r = i13(m, 5, 1, *a)
        if not CF(r) or w.cmds(): out.append((a, hex(r['ax'])))
    seq = [(0, 50, 1), (0, 51, 0), (1, 700, 7), (1, 700, 8), (1, 701, 9), (0, 52, 1)]
    for u, c, h in seq:
        r = i13(m, 5, 1, c, h, u=u)
        if AH(r): out.append((u, c, h, hex(r['ax'])))
    if [(x[1], x[2], x[3]) for x in w.log if x[0] == 'format'] != seq: out.append([x[:5] for x in w.log if x[0] == 'format'])
    if {x[2] for x in w.cmds(0x70)} - {0x77}: out.append('a Format after a fast seek')
    a, b = i13(m, 2, 1, 50, 1, 2), m.mem(BUF, 512); c = i13(m, 2, 1, 50, 1, 3); e = i13(m, 2, 1, 50, 2, 3, bx=0x200)
    if AH(a) or b != bytes(512) or AH(c) != 0x0A or AH(e) or m.mem(BUF + 0x200, 512) != pat(50, 2, 3): out.append((hex(a['ax']), hex(c['ax']), hex(e['ax'])))
    return not out and not w.bad, (out[:4], w.bad[:3])



# ------------------------------------------------------------------------------------------------------------------------------------------------------- S
UP, DN, LF, RT, ESC, ENT, F10 = 0x4800, 0x5000, 0x4B00, 0x4D00, 0x011B, 0x1C0D, 0x4400
SAVE = [ESC, F10, UP, UP, ENT]
num = lambda s: [0x0200 | ord(x) for x in str(s)]


def panel(board, c, keys, defs=()):
    """Setup with the MFM panel open and `keys` pressed -> the machine, the six lines of each disk's column, all rows"""
    if (board, defs) not in _img: _img[board, defs] = build(defs, board=board)
    img, syms = _img[board, defs]
    keys = SetupNav(board).keys('MFM hard disks') + [ENT] + list(keys)
    m = Machine(img, syms, c); uc = m.uc
    uc.mem_write(0x9100, b'\xCF'); uc.mem_write(0x40, (0x9100).to_bytes(4, 'little'))
    for n, s in ((0x16, 'int16'), (0x15, 'int15')): uc.mem_write(n * 4, syms[s].to_bytes(2, 'little') + b'\x00\xF0')
    bda = bytearray(0x100); bda[0x49] = 3
    for off, v in ((0x1A, 0x100), (0x80, 0x100), (0x82, 0x160)): bda[off:off + 2] = v.to_bytes(2, 'little')
    uc.mem_write(0x400, bytes(bda))
    assert len(keys) < 48, 'the keyboard buffer of this row is full'
    for i, k in enumerate(keys): uc.mem_write(0x500 + 2 * i, k.to_bytes(2, 'little'))
    uc.mem_write(0x41C, (0x100 + 2 * len(keys)).to_bytes(2, 'little'))
    m.call('setup_main')
    scr = Screen.read(m); rows = [scr.row_text(r, setup_any()) for r in range(25)]
    return m, [[rows[r][a:a + 14].strip() for r in range(8, 14)] for a in (36, 56)], rows


def s_panel(board, defs=()):
    out = []
    AUTO = ['Auto', '-', '-', '-', '-', '']
    T2 = ['2', '615', '4', '17', '300', '20 MB']
    def scr(nm, c, keys, a, b=AUTO):
        _, g, rows = panel(board, c, keys, defs)
        if g != [a, b]: out.append((nm, g))
        return rows
    rows = scr('opened', cmos(0), [], AUTO)
    if not (rows[7][36:42] == 'Disk 0' and rows[7][56:62] == 'Disk 1' and [rows[r][4:9] for r in range(8, 14)] == ['Type ', 'Cylin', 'Heads', 'Secto', 'Write', 'Capac'] and 'Esc Back' in rows[24]): out.append(('words', rows[6:15], rows[20:25]))
    scr('type 2', cmos(0), [RT, RT], T2)
    scr('type 2 of disk 1', cmos(0), [DN] * 5 + [RT, RT], AUTO, T2)
    scr('back to Auto', cmos(2), [LF, LF], AUTO)
    scr('14 -> 16', cmos(14), [RT], ['16', '612', '4', '17', '0', '20 MB'])
    scr('16 -> 14', cmos(16), [LF], ['14', '733', '7', '17', 'None', '42 MB'])
    scr('23 -> User', cmos(23), [RT], ['User', '615', '4', '17', '300', '20 MB'])
    scr('a numbered type is fixed', cmos(2), [DN, RT] + num(9) + [DN] + num(9) + [DN, LF, DN, RT], T2)
    scr('digits on Type', cmos(2), num(23), T2)
    scr('typed', cmos(0), [LF, DN] + num(900) + [DN] + num(5) + [DN] + num(26) + [DN, LF], ['User', '900', '5', '26', '299', '57 MB'])
    scr('limits', cmos(0), [LF, DN] + num(1025) + [DN] + num(17) + [DN] + num(0) + [DN] + num(1024), ['User', '5', '7', '1', '4', '0 MB'])
    scr('round', cmos(0), [LF, DN] + num(1) + [LF, DN] + num(1) + [LF, DN] + num(63) + [RT, DN] + num(0) + [LF], ['User', '1024', '16', '1', 'None', '8 MB'])
    return not out, out


def s_save(board, defs=()):
    out = []
    ok = lambda c, c0: sums_ok(c) and not [i for i in range(0x10, 0x40) if c[i] != c0[i] and i not in (0x12, 0x19, 0x1A, *range(0x1B, 0x2D), 0x2E, 0x2F, 0x38, 0x3C, 0x3E, 0x3F)]     # 38h: the mark every save of Setup sets
    for nm, keys, want in (('type 2', [RT, RT], cmos(2)), ('two', [LF, DN] + num(900) + [DN] + num(5) + [DN, DN, DN] + [LF, LF], cmos(47, 23, user={0: (900, 5, 300, 17)}))):
        c = cmos(0); c0 = bytes(c); m, _, _ = panel(board, c, keys + SAVE, defs)
        if not m.reset_req or not ok(c, c0) or any(c[i] != want[i] for i in (0x12, 0x19, 0x1A, 0x3C, *range(0x1B, 0x24))): out.append((nm, m.reset_req, c[0x12:0x2D].hex(), hex(c[0x3C])))
        w = Wd1003(Drive(900, 5, 17, fill=fill) if nm == 'two' else ST225(), Drive(want[0x1A] and 733, 8, 17, fill=fill) if nm == 'two' else None)
        p = mach(board, w, c, defs)
        if p.mem(0x475, 1) != (b'\2' if nm == 'two' else b'\1') or w.bad: out.append((nm, 'POST', p.mem(0x475, 1), w.bad[:2]))
    for u in (0, 1):                    # only the bits of this disk move, and nothing is saved without F10
        c = cmos(16, 20); c[0x3C] |= 5; fix_sums(c); c0 = bytes(c); m, _, _ = panel(board, c, [DN] * 5 * u + [RT] * 7, defs)
        if bytes(c[0x10:0x40]) != c0[0x10:0x40]: out.append((u, 'saved without F10'))
        c = cmos(16, 20); c[0x3C] |= 5; fix_sums(c); panel(board, c, [DN] * 5 * u + [LF] * (15 if u == 0 else 4) + SAVE, defs)
        w = ((5, 0xF0 & 0 | 0x0F, 0, 20) if u == 0 else (0xC5, 0xFF, 16, 16)); g = (c[0x3C], c[0x12], c[0x19], c[0x1A])
        if g != ((0x45,) + w[1:] if u == 0 else w): out.append((u, [hex(x) for x in g]))
    return not out, out



def s_old(board, defs=()):
    """the type number an IBM BIOS left in CMOS: POST keeps it and does not use it; Right on Auto starts there; only F10 makes it the type. On the ibm5170 only"""
    out, on = [], board == 'ibm5170'
    def old(b12, b19=0, b1a=0): c = cmos(0); c[0x12], c[0x19], c[0x1A] = b12, b19, b1a; fix_sums(c); return c
    for b, want in (((0x2F, 0, 20), (0x2F, 0, 20)), ((0xF0, 47, 0), (0, 0, 0)), ((0xF1, 15, 0), (1, 0, 0)), ((0xF0, 24, 0), (0, 0, 0))):
        w = Wd1003(ST225(), Drive(733, 5, 17)); m = mach(board, w, old(*b), defs); g = tuple(m.cmos[i] for i in (0x12, 0x19, 0x1A))
        if g != (want if on else (0, 0, 0)) or m.cmos[0x3C] & 0xC0 or not sums_ok(m.cmos) or w.touched() or w.bad or m.mem(0x475, 1) != b'\0': out.append((b, [hex(x) for x in g], w.cmds()[:3]))
    m = mach(board, AtaIde(master=AtaDev(8192)), old(0x20), defs)
    if m.cmos[0x12] != 0xF0 or m.cmos[0x19] != 47: out.append(('an IDE disk is there', hex(m.cmos[0x12])))
    for nm, keys, a, b in (('Right', [RT], '2', 'Auto'), ('Right, disk 1', [DN] * 5 + [RT], 'Auto', '20'), ('Left', [LF], 'User', 'Auto'), ('Right twice', [RT, RT], '3', 'Auto')):
        c = old(0x2F, 0, 20); c0 = bytes(c); _, g, _ = panel(board, c, keys, defs)
        if not on: a, b = (x if x in ('Auto', 'User') else str(len([k for k in keys if k == RT])) for x in (a, b))
        if (g[0][0], g[1][0]) != (a, b) or bytes(c[0x10:0x40]) != c0[0x10:0x40]: out.append((nm, g[0][0], g[1][0]))
    c = old(0x2F, 0, 20); panel(board, c, [RT] + SAVE, defs)
    if on and ((c[0x12], c[0x1A]) != (0x2F, 20) or c[0x3C] & 0xC0 != 0x80 or not sums_ok(c)): out.append(('saved', hex(c[0x12]), hex(c[0x3C])))
    return not out, out


def b_port(board, defs=()):
    """the status port: no read of 3F6h counts on a card that has nothing there, and no interrupt request is left behind (a program that sets 3F6h bit 1 to 0 would get it). Both
    cards see the same commands. An IDE disk without a type is not asked at 1F7h for that: B12"""
    out, seen = [], []
    for alt in (False, True):
        w = Wd1003(ST225(), Drive(733, 5, 17), alt=alt, allow_format=True); m = mach(board, w, cmos(2, 12), defs); left = [('POST', w.irq)] if w.irq else []
        for u in (0, 1):
            for f, c, s, bx in ((2, 1, 2, 0), (3, 1, 3, 0), (4, 0, 1, 0), (0x0A, 5, 1, 0), (0x0C, 9, 1, 0), (0x0D, 0, 1, 0), (0x10, 0, 1, 0), (0x11, 0, 1, 0), (0x14, 0, 1, 0), (2, 0, 1, 0)):
                r = i13(m, f, 1, c, 0, s, u=u, bx=bx)
                if CF(r): out.append((alt, u, hex(f), hex(r['ax'])))
                if w.irq: left.append((u, hex(f)))
        if left: out.append((alt, 'interrupt left', left[:4]))
        if w.bad: out.append((alt, w.bad[:3]))
        seen.append((w.log, m.mem(0x475, 1)))
    if seen[0] != seen[1] or seen[0][1] != b'\2': out.append(('the two cards differ', seen[0][1], seen[1][1], len(seen[0][0]), len(seen[1][0])))
    return not out, out


def b_part(board, defs=()):
    """a partition table and boot sector that prove 5 heads (as test_fdboot095's disk()): the type's geometry stays, and POST gives the controller the same commands"""
    H, S, C, out = 5, 17, 400, []
    def at(n): return bytes([n // S % H, n % S + 1 | n // (H * S) >> 2 & 0xC0, n // (H * S) & 255])
    size = C * H * S - S
    mbr = b'\xFA\xEB\xFE' + bytes(443) + b'\x80' + at(S) + b'\x06' + at(S + size - 1) + S.to_bytes(4, 'little') + size.to_bytes(4, 'little') + bytes(48) + b'\x55\xAA'
    b = bytearray(b'BOOT' + bytes(506) + b'\x55\xAA'); b[0x18:0x20] = S.to_bytes(2, 'little') + H.to_bytes(2, 'little') + S.to_bytes(4, 'little')
    f = lambda c, h, s: mbr if (c, h, s) == (0, 0, 1) else bytes(b) if (c, h, s) == chs(S) else pat(c, h, s)
    plain = one(board)[1]; m, w = one(board, defs, drive=Drive(615, 4, 17, fill=f)); r = i13(m, 8); v = m.mem(0x104, 4); t = m.mem((v[2] | v[3] << 8) * 16 + (v[0] | v[1] << 8), 16)
    if w.cmds() != plain.cmds() or w.bad: out.append(('commands', w.cmds()[:6], w.bad[:2]))
    if CF(r) or r['dx'] >> 8 != 3 or r['cx'] & 63 != 17 or t[2] != 4 or t[14] != 17 or t[15] != 2: out.append((hex(r['cx']), hex(r['dx']), t.hex()))
    return not out, out


def stops(board, d, where):
    """this build must stop, and at this line of the source"""
    import os, subprocess
    r = subprocess.run([sys.executable, 'tools/build.py', 'boards/' + board], env=dict(os.environ, ATLAS_NASM_DEFS='-D' + d), capture_output=True, text=True); o = r.stdout + r.stderr
    e = [l for l in o.splitlines() if 'error' in l]
    red('%s stops the build [%s]' % (d, board), r.returncode != 0 and any(where in l for l in e) and any('TIMES value -1 is negative' in l for l in e), e[:2] or o[-200:])


def f_busy(board, defs=()):
    """after 50h a controller shows busy and DRQ together: until it has the table (86Box), or only for a moment (then the table must wait); one that never asks for it times out"""
    out = []
    for q in ('stay', 3000):
        w = Wd1003(ST225(), None, allow_format=True, fmt88=q); m = mach(board, w, cmos(2), defs); w.log.clear(); m.uc.mem_write(BUF, table())
        for c, h in ((50, 1), (0, 0)):
            r = i13(m, 5, 1, c, h); s = i13(m, 2, 1, c, h, 2, bx=0x400)
            if AH(r) or AH(s) or m.mem(BUF + 0x400, 512) != bytes(512): out.append((q, c, h, hex(r['ax']), hex(s['ax'])))
        if [(x[2], x[3]) for x in w.log if x[0] == 'format'] != [(50, 1), (0, 0)] or w.bad: out.append((q, w.bad[:2], len(w.bad)))
    w = Wd1003(ST225(), None, allow_format=True, fmt88='never'); m = mach(board, w, cmos(2), defs); w.log.clear(); m.uc.mem_write(BUF, table())       # busy for ever and no DRQ: 80h, no table sent
    a = w.t; r = i13(m, 5, 1, 50, 1); n = w.t - a; s = i13(m, 2, 1, 50, 1, 2)
    if AH(r) != 0x80 or [x for x in w.log if x[0] == 'format'] or w.bad or n < 100000 or AH(s): out.append(('no DRQ', hex(r['ax']), hex(s['ax']), n, w.bad[:2]))
    return not out, out


def every(board, defs=()):
    r = [(f.__name__,) + with_alt(f)(board, defs) for f in (b_boot, b_none, b_rom, b_spin, r_all, e_all, f_fmt)]
    return all(x[1] for x in r), [x for x in r if not x[1]]


ROWS = [('B1 type 2 set by hand: disk 80h, its sector boots', b_boot), ('B2 no usable type: no head moves, nothing written', b_none), ('B3 an IDE disk with a type set: the disk itself counts', b_ide),
        ('B4 primary channel None: not one access', b_off), ('B5 a card ROM has INT 13h: hands off', b_rom), ('B6 a drive that takes its time', b_spin), ('B7 never ready, Esc, no track 0', b_dead),
        ('B8 the types in CMOS stay as entered', b_cmos), ('B9 two drives, one with 9 heads', b_two), ('B10 step rate', b_step), ('B11 WD1006-WAH status', b_wah), ('B12 Auto: IDE disks exactly as without MFM', b_auto),
        ('B14 the status is read at 1F7h', b_port), ('B15 = B1, B2, B5, B6, R1, E1, F1 on a card with an alternate status', lambda *a: every(*a)),
        ('B13 a partition table that proves other heads', b_part),
        ('R1 every call', r_all), ('R2 15 heads', r_big), ('E1 every fault', e_all), ('F1 AH=05h', f_fmt), ('F2 busy and DRQ together after a Format command', f_busy),
        ('S1 the panel', s_panel), ('S2 what the panel saves', s_save), ('S3 the old type of an IBM AT', s_old)]
REDS = [('BUG_MFM_ALTST', b_boot), ('BUG_MFM_ALTST', b_none), ('BUG_MFM_ALTST', b_port), ('BUG_MFM_HOLD', b_auto), ('M19_NO_MFM', b_boot), ('M19_NO_MFM', b_cmos), ('M19_NO_HDTYPES', b_boot), ('M19_NO_MFMFMT', f_fmt), ('BUG_MFM_GUESS', b_none), ('BUG_MFM_MEAS', b_cmos), ('BUG_MFM_NOTRY', b_step), ('BUG_MFM_PRE', r_all), ('BUG_SMALL_MFMCUR', r_all),
        ('BUG_MFM_HS3', r_big), ('BUG_MFM_FMTFAST', f_fmt), ('BUG_MFM_FMTBSY', f_busy), ('BUG_MFM_PGEO', b_part), ('M19_NO_MFMSET', s_panel), ('M19_NO_MFMSET', s_save)]

if __name__ == '__main__':
    for b in BOARDS:
        for n, f in ROWS: check('%s [%s]' % (n, b), *f(b))
        if '--no-red' in sys.argv: continue
        for d, f in REDS + ([('M19_NO_OLDTYPE', s_old)] if b == 'ibm5170' else []):
            ok, msg = f(b, ('-D' + d,)); red('%s fails %s [%s]' % (d, f.__name__, b), not ok, msg)
        stops(b, 'BUG_LBX_ORDER', 'int13.asm'); stops(b, 'BUG_PRIV_TWICE', 'priv.inc')
    print('RESULT test_mfm:', ' '.join('%s=%d' % x for x in sorted(tally.items())))
    sys.exit(1 if tally['FAIL'] or tally['RED-MISSED'] or not tally['PASS'] else 0)
