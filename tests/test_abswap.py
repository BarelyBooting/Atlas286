# SPDX-License-Identifier: MIT
"""Setup "Swap floppy drives" (switch M19_NO_ABSWAP): with CMOS 3Bh bit 3 set and both floppy drives set in Setup, drive A: (00h) is the drive on the second select
line and B: (01h) the one on the first. Unicorn with a model of a controller and TWO drives (evidence U: not 86Box, not iron).
    python tests/test_abswap.py [--no-reds]

The model is FP of tests/test_m17_fps1.py (two drives with a head, a TRK0 sensor and a change latch each, selected by the DOR; ST0 and ST3 carry the unit number)
with a disk in each drive, the data commands and the 8237 added. A data command finds a disk only when its drive field, the DOR select and the motor bit agree.
"first" / "second" below = the drive on select line 0 / 1.

On pb686 and ibm5170 (whose private block is found at run time), first = 1.44 MB (4), second = 1.2 MB (2) unless said otherwise:
  A1  swap on: AH=08h gives type 2 for DL=0 and 4 for DL=1, INT 1Eh is the 1.2 MB table, 40:8F has A: in its low half; AH=15h says 2 for both, INT 11h two drives
  A2  swap on: a read of DL=0 returns the second drive's data and touches nothing else (select, motor, every command); A3 a read of DL=1 the first's
  A4  swap off: a read of DL=0 is the first drive's, DL=1 the second's, FD_SWAP = 0
  A5  swap on but ignored: only A: set, only B: set, a type Setup does not know
  A6  swap on: 40:3F names the second drive after a read of DL=0 and INT 08h switches that motor off, its select kept
  A7  swap on, disk changed in the second drive: AH=16h says 06h for DL=0 and 00h for DL=1; a read of DL=0 says 06h once, then gives the new disk's data
  A8  swap on: AH=18h + AH=05h on DL=0 format a track of the second drive as 1.2 MB, verified; the first drive's track is as it was
  A9  full POST, step test on, swap on: both drives pass and every other line of the screen is the one of the same POST with the swap off
  A10 INT 19h: swap on boots the second drive's disk with DL=0, off the first's; again after a warm restart
  A11 a 360 KB drive second, swap on: the step test runs it as A: (0-8) and the other as B: (0-10)
  A12 a bad standard checksum: the defaults, swap off; a bad Atlas checksum: swap off too; the drive types and the sums afterwards as without the swap
  A13 both motors running (two motors, M19_NO_TWOMOTOR), swap on and off: a read, a write and a verify on one drive, right after the other was used, never
      select, step, read or write the other. A4 and A8 stop the motors first, because a motor bit left on would count as a touch; this row is the case they leave out
Setup (pb686):
  P1  every page is the -DM19_NO_ABSWAP build's but for the swap's own three rows and (v0.95) the help of "Boot order" and the Setup password, and nothing is drawn over the status line
  P2  the three rows are on the Drives page, and not there without the swap; P3 the bar and Tab go round four pages
  P4  the row is Off; Right turns it On, the rows of A: and B: then show the exchanged types; F10 saves 3Bh bit 3 and nothing else, sums good
  P5  the same rows with one drive set: not exchanged, as the driver does; P6 Load defaults turns it Off
  P7  the help of every row of every page reads as in help.txt, though it is packed in the ROM
REDs: -DM19_NO_ABSWAP; -DBUG_ABSWAP_UNIT (the step test compares the FDC's unit number with the drive number: the first version of this change); the image with
the two-drive rule taken out of fd_swapt; the image with one row too many on the Advanced page; two phrase pointers exchanged;
-DBUG_M19_MOTOR_SEL (with both motors on, the DOR selects the other drive: A13 fails and A4, A8 hold)."""
import sys, pathlib, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests'))
from harness import *
from priv import PH
import mkhelp
from screen import Screen, setup_any
from setupnav import SetupNav
REDS = '--no-reds' not in sys.argv
F = dict(__file__=str(ROOT / 'tests/test_m17_fps1.py'), __name__='fps1_model')
_argv, sys.argv = sys.argv, sys.argv[:1]
exec(compile((ROOT / 'tests/test_m17_fps1.py').read_text(encoding='utf-8').split('\nIM = {}')[0], 'test_m17_fps1.py[model]', 'exec'), F)
sys.argv = _argv
FP, Drive = F['FP'], F['Drive']
tally = collections.Counter()


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:420])


FORMATS = {4: (0, 18, 80), 2: (0, 15, 80), 1: (2, 9, 40), 3: (2, 9, 80)}      # drive type -> its disk: 3F7h rate, sectors per track, cylinders


def sector(tag, c, h, r):
    return (bytes([tag, c, h, r]) * 128)[:510] + b'\x55\xAA'


def drive(typ, tag):
    rate, spt, cyls = FORMATS[typ]
    d = Drive(cyls=cyls)
    d.rate, d.trk = rate, {(c, h): {r: sector(tag, c, h, r) for r in range(1, spt + 1)} for c in range(3) for h in range(2)}
    return d


class Two(FP):
    LEN = {**FP.LEN, 0x4A: 2, 0x46: 9, 0x45: 9, 0x4D: 6}

    def __init__(s, *a, **k):
        s.ff, s.addr, s.cnt, s.page, s.used = 0, 0, 0, 0, []         # used: (command, drive field, DOR) of every command with a drive field
        super().__init__(*a, **k)

    def _out(s, uc, port, size, val, ud):
        if port == 0x0C: s.ff = 0
        elif port in (0x04, 0x05):
            k = 'addr' if port == 4 else 'cnt'; v = getattr(s, k)
            setattr(s, k, v & 0xFF | val << 8 if s.ff else v & 0xFF00 | val); s.ff ^= 1
        elif port == 0x81: s.page = val
        super()._out(uc, port, size, val, ud)

    def run(s, c):
        op = c[0]
        if op in (0x04, 0x07, 0x0F, 0x4A, 0x46, 0x45, 0x4D): s.used.append((op, c[1] & 3, s.dor))
        if op not in (0x4A, 0x46, 0x45, 0x4D): return super().run(c)
        us, h, d = c[1] & 3, c[1] >> 2 & 1, s.sel()
        drv = s.drives[d] if d is not None and d == us else None
        st0, bad = c[1] & 7, lambda st1: [0x40 | c[1] & 7, st1, 0, 0, 0, 0, 2]
        t = drv.trk.get((drv.phys, h)) if drv and drv.disk and drv.rate == s.ccr else None
        lin = s.page << 16 | s.addr
        if drv is None or not drv.disk: s.res = bad(0x01)
        elif op == 0x4D:
            ids = [bytes(s.mem(lin + 4 * i, 4)) for i in range(c[3])]
            drv.rate = s.ccr; drv.trk[(drv.phys, h)] = {i[2]: bytes([c[5]]) * 512 for i in ids}; drv.fmt = (c[3], c[4])
            s.res = [st0, 0, 0, 0, 0, 0, 2]
        elif not t: s.res = bad(0x01)
        elif op == 0x4A: s.res = [st0, 0, 0, drv.phys, h, min(t), 2]
        else:
            n = (s.cnt + 1) // 512
            if c[2] != drv.phys or any(r not in t for r in range(c[4], c[4] + n)): s.res = bad(0x04)
            else:
                for i in range(n):
                    if op == 0x46: s.uc.mem_write(lin + 512 * i, t[c[4] + i])
                    else: t[c[4] + i] = bytes(s.mem(lin + 512 * i, 512))
                s.res = [st0, 0, 0, c[2], h, c[4] + n - 1, 2]
        s.irq()

    def touched(s):
        """the select lines used since clear(): by motor-on DOR writes (select bits, motor bits) and by the commands' drive fields"""
        dor = [e[2] for e in s.ev if e[0] == 'dor' and e[2] & 0xF0]
        return {v & 3 for v in dor} | {b for v in dor for b in range(4) if v & 0x10 << b} | {u for _, u, _ in s.used} | {v & 3 for _, _, v in s.used}

    def clear(s): s.ev.clear(); s.used.clear()


IM = {}


def image(board, defs=()):
    if (board, defs) not in IM: IM[board, defs] = build(defs, board=board)
    return IM[board, defs]


def cmos(c10, swap, step=False, boot=0):
    c = cmos_default(); c[0x10] = c10; c[0x3B] = 0x08 if swap else 0; c[0x3D] = 0x41 if step else 0x01; c[0x39] = boot
    fix_sums(c)
    return c


def types_of(c10): return [t if t in FORMATS else 4 for t in (c10 >> 4, c10 & 15)]


def post(im, c, stop='post_setup_hook', drives=None):
    """a cold POST to `stop`"""
    img, syms = im
    m = Two(img, syms, c, ram_kb=640, drives=drives or [drive(t, 0xA1 + i) for i, t in enumerate(types_of(c[0x10]))])
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')
    if stop != 'post_setup_hook': m.uc.mem_write(0xF0000 + syms['post_setup_hook'], b'\xC3')
    again(m, stop)
    return m


def again(m, stop):
    m.scr.clear(); m.uc.ctl_flush_tb()                                # a block translated by a run that went past `stop` would run past it again
    cs, ip = m.boot(0xF0000 + m.syms[stop], max_insn=60_000_000)
    assert (cs, ip) == (0xF000, m.syms[stop]), 'POST stopped at %X:%X, screen %r' % (cs, ip, m.screen()[-200:])
    m.clear()


def read(m, dl, c=0, h=0, r=1):
    m.uc.mem_write(0x7C00, bytes(512)); m.clear()
    ah = m.int(0x13, ax=0x0201, cx=c << 8 | r, dx=h << 8 | dl, bx=0x7C00, es=0, max_insn=20_000_000)['ax'] >> 8
    return ah, m.mem(0x7C00, 512)


def settled_read(m, dl, **k):
    """a first read meets the change latch of a cold start (06h), as DOS does: once more"""
    a = read(m, dl, **k)
    return read(m, dl, **k) if a[0] == 6 else a


def motors_off(m):
    """the INT 08h time-out: since M19_NO_TWOMOTOR a motor stays on when the other drive is used, and touched() counts motor bits"""
    m.uc.mem_write(0x440, b'\x01'); m.int(0x08); m.clear()


def both_motors(im):
    """A13: (ok, detail).  The other drive is read first, so its motor runs and it is the one selected when the measured accesses start."""
    out, ok = [], True
    for sw in (True, False):
        m = post(im, cmos(0x42, sw)); settled_read(m, 0); settled_read(m, 1)
        for dl in (0, 1):
            phys = dl ^ sw
            settled_read(m, dl ^ 1)
            other = {k: dict(v) for k, v in m.drives[phys ^ 1].trk.items()}
            ah, d = read(m, dl, c=1, r=3)                               # read() clears the record: from here on it holds this drive's accesses only
            new = bytes([0x30 + dl + 2 * sw]) * 512
            m.uc.mem_write(0x7C00, new)
            w = m.int(0x13, ax=0x0301, cx=2 << 8 | 5, dx=1 << 8 | dl, bx=0x7C00, es=0, max_insn=20_000_000)['ax'] >> 8
            v = m.int(0x13, ax=0x0401, cx=2 << 8 | 5, dx=1 << 8 | dl, bx=0, es=0x1000, max_insn=20_000_000)['ax'] >> 8
            dors = [e[2] for e in m.ev if e[0] == 'dor']
            ops = {op for op, _, _ in m.used}
            selected = {x & 3 for x in dors} | {x & 3 for _, _, x in m.used}
            units = {u for _, u, _ in m.used}
            good = ((ah, w, v) == (0, 0, 0) and d == sector(0xA1 + phys, 1, 0, 3) and m.drives[phys].trk[(2, 1)][5] == new and m.drives[phys ^ 1].trk == other
                    and bool(dors) and all(x & 0x30 == 0x30 for x in dors) and {0x46, 0x45} <= ops and ops & {0x07, 0x0F} and selected == {phys} and units == {phys})
            ok &= bool(good)
            out.append(f'swap {int(sw)} DL={dl}: AH {ah:02X}/{w:02X}/{v:02X}, selected {sorted(selected)}, command units {sorted(units)}, DOR {sorted({hex(x) for x in dors})}')
    return ok, '; '.join(out)


def suite(im):
    img, syms = im
    res = {}
    has = 'fd_swapt' in syms
    m = post(im, cmos(0x42, True))
    t = [m.int(0x13, ax=0x0800, dx=d)['bx'] & 255 for d in (0, 1)]
    k = [m.int(0x13, ax=0x1500, dx=d)['ax'] >> 8 for d in (0, 1)]
    e1 = int.from_bytes(m.mem(0x78, 2), 'little') - syms['fd_dpt']; eq = m.int(0x11)['ax']; b8f = m.mem(0x48F, 1)[0]
    m2 = post(im, cmos(0x24, False)); ref8f = m2.mem(0x48F, 1)[0]      # the same two drives cabled the other way round, no swap: what DOS must see
    res['A1'] = (t == [2, 4] and k == [2, 2] and e1 == 22 and eq & 0xC1 == 0x41 and b8f == ref8f, f'AH=08h types {t}, AH=15h {k}, INT 1Eh row {e1 / 11}, INT 11h {eq:04X}, 40:8F {b8f:02X} (cabled that way {ref8f:02X})')
    for n, dl, phys in (('A2', 0, 1), ('A3', 1, 0)):
        ah, d = settled_read(m, dl, c=1, h=1, r=7)
        res[n] = (ah == 0 and d == sector(0xA1 + phys, 1, 1, 7) and bool(m.used) and m.touched() == {phys}, f'AH={ah:02X} first bytes {d[:4].hex()}, select lines touched {m.touched()}')
        if dl == 0:
            b3f = m.mem(0x43F, 1)[0]; m.uc.mem_write(0x440, b'\x01'); m.clear(); m.int(0x08)
            off = [e[2] for e in m.ev if e[0] == 'dor']
            res['A6'] = (b3f == 0x12 and off == [0x0D] and m.mem(0x43F, 1)[0] & 0x0F == 0, f'40:3F {b3f:02X}, INT 08h wrote the DOR {[hex(v) for v in off]}')
    m = post(im, cmos(0x42, False)); r = []
    for dl in (0, 1):
        motors_off(m); ah, d = settled_read(m, dl); r.append((ah, d == sector(0xA1 + dl, 0, 0, 1), m.touched() == {dl}))
    flag = m.mem(PH('FD_SWAP'), 1)[0] if board_fixed(syms) else 0
    res['A4'] = (r == [(0, True, True)] * 2 and flag == 0, f'(AH, own data, own select line) {r}, FD_SWAP {flag}')
    r = {}
    for c10, dl, typ in ((0x40, 0, 4), (0x04, 1, 4), (0x47, 0, 4)):
        m = post(im, cmos(c10, True)); ah, d = settled_read(m, dl)
        r[f'{c10:02X}'] = (m.int(0x13, ax=0x0800, dx=dl)['bx'] & 255 == typ, ah, d == sector(0xA1 + dl, 0, 0, 1), m.int(0x13, ax=0x1500, dx=dl ^ 1)['ax'] >> 8)
    res['A5'] = (all(v == (True, 0, True, 0) for v in r.values()), f'10h: (type kept, AH, its own data, the other drive absent) {r}')
    m = post(im, cmos(0x42, True)); settled_read(m, 0); settled_read(m, 1)
    new = drive(2, 0xEE); m.drives[1].trk, m.drives[1].chg = new.trk, True
    c1 = m.int(0x13, ax=0x1600, dx=1, max_insn=20_000_000)['ax'] >> 8
    c0 = m.int(0x13, ax=0x1600, dx=0, max_insn=20_000_000)['ax'] >> 8
    m.drives[1].chg = True
    r = [read(m, 0), read(m, 0)]
    res['A7'] = (c1 == 0 and c0 == 6 and r[0][0] == 6 and r[1] == (0, sector(0xEE, 0, 0, 1)), f'AH=16h: DL=1 {c1:02X}, DL=0 {c0:02X}; reads of DL=0 {[x[0] for x in r]}')
    m = post(im, cmos(0x42, True)); settled_read(m, 0); settled_read(m, 1)
    keep = {k: dict(v) for k, v in m.drives[0].trk.items()}
    motors_off(m)
    s18 = m.int(0x13, ax=0x1800, cx=79 << 8 | 15, dx=0)['ax'] >> 8
    m.uc.mem_write(0x600, b''.join(bytes([2, 0, i, 2]) for i in range(1, 16))); m.clear()
    f = m.int(0x13, ax=0x050F, cx=2 << 8 | 1, dx=0, bx=0x600, es=0, max_insn=20_000_000)['ax'] >> 8
    v = m.int(0x13, ax=0x040F, cx=2 << 8 | 1, dx=0, bx=0, es=0x1000, max_insn=20_000_000)['ax'] >> 8
    res['A8'] = ((s18, f, v) == (0, 0, 0) and getattr(m.drives[1], 'fmt', None) == (15, 0x54) and m.drives[0].trk == keep and m.touched() == {1},
                 f'AH=18h {s18:02X}, 05h {f:02X}, 04h {v:02X}; second drive formatted with (sectors, gap) {getattr(m.drives[1], "fmt", None)}, first unchanged {m.drives[0].trk == keep}')
    scr = {}
    for sw in (True, False):
        m = post(im, cmos(0x42, sw, step=True), 'int19'); scr[sw] = m.screen()
    fl = [l for l in scr[True].split('\r\n') if l.startswith('Floppy')]
    res['A9'] = (len(fl) == 2 and all('step test passed' in l for l in fl) and scr[True] == scr[False] and 'checksum' not in scr[True].lower(), f'{fl}; the whole screen equal to the swap-off POST: {scr[True] == scr[False]}')
    r = []
    for sw in (True, False):
        m = post(im, cmos(0x42, sw, boot=1), 'int19')
        for _ in range(2):
            m.uc.mem_write(0x7C00, bytes(512))
            m.uc.emu_start(0xF0000 + syms['int19'], 0x7C00, 0, 80_000_000)
            at = (m.uc.reg_read(UC_X86_REG_CS) << 4) + m.uc.reg_read(UC_X86_REG_EIP)
            r.append((at == 0x7C00, m.uc.reg_read(UC_X86_REG_DX) & 255, m.mem(0x7C00, 1)[0]))
            m.uc.mem_write(0x472, b'\x34\x12'); again(m, 'int19')      # Ctrl-Alt-Del
            r[-1] += (m.mem(PH('MT_STAT'), 1)[0] == 3,) if board_fixed(syms) else ()
    x = (True,) if board_fixed(syms) else ()
    res['A10'] = (r == [(True, 0, 0xA2) + x] * 2 + [(True, 0, 0xA1) + x] * 2, f'(started, DL, whose boot sector, the next POST is warm): swap on {r[:2]}, off {r[2:]}')
    m = post(im, cmos(0x41, True, step=True), 'int19')
    fl = [l for l in m.screen().split('\r\n') if l.startswith('Floppy')]
    res['A11'] = (len(fl) == 2 and fl[0].startswith('Floppy A: step test passed') and '0-8.' in fl[0] and fl[1].startswith('Floppy B: step test passed') and '0-10.' in fl[1]
                  and [len(d.pulses) for d in m.drives] == [20, 16], f'{fl}, step pulses at the first and second drive {[len(d.pulses) for d in m.drives]}')
    r = {}
    for which, reg in (('standard', 0x2F), ('Atlas', 0x3F)):
        for sw in (True, False):
            c = cmos(0x42, sw); c[reg] ^= 1
            m = post(im, c); ah, d = settled_read(m, 0)
            r[which, sw] = (m.cmos[0x3B] & 8, m.cmos[0x10], sums_ok(m.cmos), d[0])
    res['A12'] = (all(v[0] == 0 and v[2] and v[3] == 0xA1 for v in r.values()) and all(r[w, True] == r[w, False] for w in ('standard', 'Atlas')), f'(checksum, swap was on): (3Bh bit 3, 10h, sums good, whose data DL=0 reads) {r}')
    return res


def board_fixed(syms): return 'priv_loc' not in syms                   # the private block at its fixed address


# ---- Setup
UP, DN, LF, RT, TAB, ENT, F10, KY = 0x4800, 0x5000, 0x4B00, 0x4D00, 0x0F09, 0x1C0D, 0x4400, 0x1579
SAVE = [F10, UP, UP, ENT]                                              # as tests/test_setup.py: the leave dialog, then "Save changes and reboot"
SETUP_DEFS = ('-DATLAS_EXT_PROBE', '-DM17_NO_S2MARK')                  # its good build


def setup_run(im, c, keys):
    m = Machine(im[0], im[1], c); uc = m.uc
    uc.mem_write(0x9100, b'\xCF'); uc.mem_write(0x40, (0x9100).to_bytes(4, 'little'))
    for n, s in ((0x16, 'int16'), (0x15, 'int15')): uc.mem_write(n * 4, im[1][s].to_bytes(2, 'little') + b'\x00\xF0')
    bda = bytearray(0x100); bda[0x49] = 3
    for off, v in ((0x1A, 0x100), (0x80, 0x100), (0x82, 0x160)): bda[off:off + 2] = v.to_bytes(2, 'little')
    uc.mem_write(0x400, bytes(bda))
    for i, k in enumerate(keys): uc.mem_write(0x500 + 2 * i, k.to_bytes(2, 'little'))
    uc.mem_write(0x41C, (0x100 + 2 * len(keys)).to_bytes(2, 'little'))
    m.call('setup_main')
    scr = Screen.read(m)
    return m, [scr.row_text(r, setup_any()) for r in range(25)]


def base(c10=0x42):
    c = cmos_default(); c[0x08] = 1; c[0x10] = c10; fix_sums(c)
    return c


NAV = SetupNav('pb686')
SWAP = ('Swap floppy drives', 'Drive A: after the reboot', 'Drive B: after the reboot')      # the rows of this change, on the Drives page
DRV, ON = [TAB] * NAV.page('Drives'), NAV.keys(SWAP[0])


def value(row): return row[38:78].strip()


def setup_suite(im, ref):
    res = {}
    diffs, st = [], []
    for keys in ([], [TAB], DRV, [TAB] * 3, [UP, RT], [UP, RT, RT, RT], [TAB, DN, DN]):
        a, b = setup_run(im, base(), keys)[1], setup_run(ref, base(), keys)[1]
        new = {NAV.row(x) for x in SWAP} if keys == DRV else set()     # the swap's own rows
        if keys == [TAB]: new = {NAV.HELP, NAV.HELP + 1}               # v0.95: "Boot order" is selected, and its help names B:, which needs the swap's code (BBOOT_ON)
        if NAV.row('Setup password') == 8 and '[Exit]' in a[2]: new = {8}      # v0.95: the password needs BBOOT_ON too
        diffs += [(r, a[r].strip()[:40], b[r].strip()[:40]) for r in range(2, 25) if a[r] != b[r] and r not in new]
        st.append(a[NAV.STATUS].strip())
    res['P1'] = (not diffs and st == [''] * len(st), f'rows that differ (row, this build, without the swap) {diffs[:2]}; status line {st}')
    a, b = (setup_run(x, base(), DRV)[1] for x in (im, ref))
    res['P2'] = (all(x in '\n'.join(a) and x not in '\n'.join(b) for x in SWAP) and '[Drives]' in a[2], f'{[a[NAV.row(x)][4:30].strip() for x in SWAP]}')
    got = [setup_run(im, base(), k)[1][4][4:36].strip() for k in ([UP, RT, RT, RT], [UP, RT, RT, RT, RT], [UP, LF], [TAB] * 3, [TAB] * 4)]
    res['P3'] = (got == [NAV.labels(p)[0][0] for p in (3, 0, 3, 3, 0)] and len(NAV.pages) == 4, str(got))
    c = base(); c[0x3B] = 0x03; fix_sums(c); before = bytes(c)
    a, b = setup_run(im, c, ON)[1], setup_run(im, c, ON + [RT])[1]
    m, _ = setup_run(im, c, ON + [RT] + SAVE)
    other = [i for i in range(0x10, 0x40) if c[i] != before[i] and i not in (0x3B, 0x3E, 0x3F)]
    v = [[value(x[NAV.row(n)]) for n in SWAP] for x in (a, b)]
    res['P4'] = (v == [['Off', '1.44 MB', '1.2 MB'], ['On', '1.2 MB', '1.44 MB']] and a[NAV.HELP][4:].startswith('On: drive B:') and m.reset_req and c[0x3B] == 0x0B and not other and sums_ok(c),
                 f'its rows {v[0]}, after Right {v[1]}, help {a[NAV.HELP][4:30]!r}, saved 3Bh {c[0x3B]:02X}, other bytes changed {other}, sums {sums_ok(c)}')
    v = {}
    for c10 in (0x40, 0x02):
        x = setup_run(im, base(c10), ON + [RT])[1]; v[f'{c10:02X}'] = [value(x[NAV.row(n)]) for n in SWAP]
    res['P5'] = (v == {'40': ['On', '1.44 MB', 'None'], '02': ['On', 'None', '1.2 MB']}, str(v))
    c = base(); c[0x3B] = 0x08; fix_sums(c)
    m, _ = setup_run(im, c, SetupNav().keys('Restore all defaults') + [ENT, KY] + SAVE)
    res['P6'] = (m.reset_req and c[0x3B] & 8 == 0 and sums_ok(c), f'3Bh after Load defaults and save {c[0x3B]:02X}')
    return res


def help_rows(im, defs, rows=None):
    """the help texts are packed, phrases inside phrases: on every row of every page the two help rows must read as help.txt has them. defs = the options
    `im` was built with: the rows and their texts are those of that build (0.96: -DM17_NO_S2MARK takes the four new rows out). rows = labels that must be there"""
    n, bad = 0, []
    was = os.environ.get('ATLAS_NASM_DEFS')
    os.environ['ATLAS_NASM_DEFS'] = ' '.join(defs)
    try:
        st = mkhelp.read_setup(ROOT / 'src/setup/setup.asm', 'pb686')
        want = mkhelp.resolve((ROOT / 'src/setup/help.txt').read_text(encoding='utf-8'), st, 'pb686', ROOT)['chosen']
    finally:
        if was is None: del os.environ['ATLAS_NASM_DEFS']
        else: os.environ['ATLAS_NASM_DEFS'] = was
    gone = [x for x in rows or () if x not in {lab.strip() for _, _, lab, _ in mkhelp.item_list(st)}]
    if gone: return {'P7': (False, f'rows that should be in this build are not: {gone}')}
    for p, i, _, _ in mkhelp.item_list(st):
        a, b = [r[4:79].rstrip() for r in setup_run(im, base(), [TAB] * p + [DN] * i)[1][NAV.HELP:NAV.HELP + 2]], want['%d.%d' % (p, i)]['text']
        n += 1
        if a != b: bad.append((p, i, [(x, y) for x, y in zip(a, b) if x != y]))
    return {'P7': (n > 0 and not bad, f'{n} rows, {len(bad)} differ {bad[:1]}')}


def red(name, r, fail, hold):
    ok = all(not r[k][0] for k in fail) and all(r[k][0] for k in hold)
    tally['RED-CAUGHT' if ok else 'RED-MISSED'] += 1
    print('PASS RED' if ok else 'FAIL RED', name, ': fail', ' '.join(fail), '; hold', ' '.join(hold), '|', '; '.join(f'{k} {"holds" if r[k][0] else "fails"}: {r[k][1][:150]}' for k in fail + (() if ok else hold)))


def patched(im, at, old, new):
    img, syms = bytearray(im[0]), im[1]
    assert img[at:at + len(old)] == old, img[at:at + 8].hex()
    img[at:at + len(new)] = new
    return bytes(img), syms


for board in ('pb686', 'ibm5170'):
    for k, v in suite(image(board)).items(): check(f'{k} [{board}]', *v)
    check(f'A13 [{board}]', *both_motors(image(board)))
ref = image('pb686', SETUP_DEFS + ('-DM19_NO_ABSWAP',))
good = image('pb686', SETUP_DEFS)
for k, v in setup_suite(good, ref).items(): check(k, *v)
for k, v in help_rows(good, SETUP_DEFS).items(): check(k, *v)
SET97 = ('Keyboard repeat', 'Pause on the start-up report', 'Drive write cache', 'Boot sector write warning')
for k, v in help_rows(image('pb686'), (), SET97).items(): check(k + ' [as shipped, with the four rows of 0.96]', *v)
if REDS:
    red('-DM19_NO_ABSWAP', suite(image('pb686', ('-DM19_NO_ABSWAP',))), ('A1', 'A2', 'A3', 'A6', 'A7', 'A8', 'A10', 'A11'), ('A4', 'A5', 'A9', 'A12'))
    bad = image('pb686', ('-DBUG_M19_MOTOR_SEL',))
    red('-DBUG_M19_MOTOR_SEL', dict(suite(bad), A13=both_motors(bad)), ('A13',), ('A4', 'A8'))
    red('-DBUG_ABSWAP_UNIT', suite(image('pb686', ('-DBUG_ABSWAP_UNIT',))), ('A9', 'A11'), ('A1', 'A2', 'A3', 'A10'))
    im = image('pb686'); at = im[1]['fd_swapt']; im1 = im
    for _ in range(2):                                                 # both `jae .n` become NOPs: any types are exchanged
        at = im1[0].index(b'\x73', at); im1 = patched(im1, at, b'\x73', b'\x90\x90')
    red('the two-drive rule out of fd_swapt', suite(im1), ('A5',), ('A2', 'A4'))
    red('-DM19_NO_ABSWAP', setup_suite(ref, ref), ('P2', 'P4', 'P5'), ('P1', 'P3'))
    at = good[1]['pages'] + 8                                          # the Advanced entry: dw label, rows, table; the Drives rows follow the Advanced ones
    n = good[0][at]
    red('one row too many on the Advanced page', setup_suite(patched(good, at, bytes([n]), bytes([n + 1])), ref), ('P1',), ('P2', 'P4'))
    at = good[1]['pages'] + 12; two = good[0][at:at + 12]
    red('the Drives and Exit pages exchanged', setup_suite(patched(good, at, two, two[6:] + two[:6]), ref), ('P3',), ())
    # hp_tab: the phrases one behind the other, each behind its length; the first is a very common pair of characters
    at = good[1]['hp_tab'] + 1; old = good[0][at:at + 1]
    assert good[0][at - 1] < 0x80 and 0x61 <= old[0] <= 0x7A, good[0][at - 1:at + 4].hex()
    red('one letter of the first phrase changed', help_rows(patched(good, at, old, b'#'), SETUP_DEFS), ('P7',), ())
print('%d passed, %d failed, %d RED caught, %d RED missed' % (tally['PASS'], tally['FAIL'], tally['RED-CAUGHT'], tally['RED-MISSED']))
sys.exit(1 if tally['FAIL'] or tally['RED-MISSED'] else 0)
