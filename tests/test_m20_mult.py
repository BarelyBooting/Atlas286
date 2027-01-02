# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Tony Atkins
"""0.96 block mode: SET MULTIPLE MODE (C6h), READ MULTIPLE (C4h), WRITE MULTIPLE (C5h) for runs of two or more sectors (switch M20_NO_MULT = the code of before).
Modelled drive (tests/ata_model.py), PB686 image. Every row compares the caller's view (status, count, buffer, disk) with the -DM20_NO_MULT build on the same drive.
Rows that start with O, G, H, P and M: Setup's "Fast disk transfers", CMOS 3Ch bit 5 (set = Off). The byte also holds the COM1 rate (bits 2-0) and, on a board that
runs MFM disks, bits 7-6: the rows change each and look at the others, and ask every reader of the byte for the rate with the other bits set.
Evidence label U: it says nothing about the speed or the manners of a real drive."""
import sys, struct
from concurrent.futures import ProcessPoolExecutor
sys.path[:0] = [__file__.replace('\\', '/').rsplit('/', 1)[0], __file__.replace('\\', '/').rsplit('/', 2)[0] + '/tools']
from test_m12_storage import build, disk, MultiIde, Machine, cmos_default, fix_sums
from ata_model import AtaDev, AtaIde
import test_setup as TS
import test_mfm as MF
import test_m11_serial as SER
import test_m14_e1 as E1
from setupnav import SetupNav
from screen import Screen, setup_any

BUF = 0x20000
IMG = {}                                                # defs -> (image, symbols), built once by the parent: two builds at a time meet in build/pb686
OFF = 0x20                                              # CMOS 3Ch bit 5: no block mode
LABEL, RATE = 'Fast disk transfers', 'Serial POST mirror (COM1 8N1)'
MFMB = '86box-neat'                                     # a board that runs MFM disks: IMG[MFMB] = its image


def take(images):
    IMG.update(images)


class Late(MultiIde):
    """a drive that still shows DRQ on the first status read after the last word of a write"""
    late = False

    def wr(self, port, val, size):
        d = self._ata()
        din = port == 0x1F0 and d is not None and d.state == 'din'
        super().wr(port, val, size)
        if din and d.state == 'idle':
            self.late = True

    def rd(self, port, size):
        v = super().rd(port, size)
        if self.late and port in (0x3F6, 0x1F7) and not v & 0x80:
            self.late = False
            self.log.append(('late-drq', 0))
            return v | 0x08
        return v


def boot(defs, mk, slave=None, badw=(), cls=MultiIde, x3c=0):
    img, syms = IMG[defs]
    c = cmos_default()
    c[0x39] = c[0x3D] = 0
    c[0x3C] = x3c
    fix_sums(c)
    ide = cls(mk(), badw)
    ide.dev[1] = slave
    m = Machine(img, syms, c, ram_kb=2048)
    m.ide = ide
    m.add_card(0x3D4)
    m.boot(0xF0000 + syms['post_setup_hook'], max_insn=40_000_000)
    return m, ide


def call(m, ide, op, lba, n, dl=0x80, es=0x2000, bx=0):
    n0 = len(ide.log)
    m.uc.mem_write(0x600, struct.pack('<BBHHHQ', 0x10, 0, n, bx, es, lba))
    if op == 'w':
        m.uc.mem_write(es * 16 + bx, bytes((i * 7 + (i >> 9) * 3 + 11) & 255 for i in range(n * 512)))
    else:
        m.uc.mem_write(BUF - 0x200, b'\xEE' * 0x10400)
    r = m.int(0x13, ax={'r': 0x4200, 'w': 0x4300}[op], dx=dl, ds=0, si=0x600, max_insn=80_000_000)
    d = ide.dev[dl & 1]
    log = ide.log[n0:]
    return dict(ah=r['ax'] >> 8, cf=r['fl'] & 1, word=int.from_bytes(m.mem(0x602, 2), 'little'), buf=m.mem(BUF - 0x200, 0x10400),
                media=b''.join(bytes(d.media[s * 512:(s + 1) * 512]) for s in range(max(0, lba - 2), lba + n + 2)),
                cmds=[(x[2], x[4]) for x in log if x[0] == 'ata-cmd'], drq=[x[3] for x in log if x[0] == 'ata-drq'], stray=sum(x[0] == 'data-while-busy' for x in log))


SAME = ('ah', 'cf', 'word', 'buf', 'media')


def lba(mult=16, **kw):
    return lambda: disk(4096, 3, mult=mult, **kw)


def chsd():
    return AtaDev(980 * 170, lba=False, chs=(980, 10, 17), model='CHS 980', serial='', sparse=True, strict6=True, strict_drq=True, mult=8)


def blocks(n, b):
    return [min(b, n - i) for i in range(0, n, b)]


def c6(ide):
    return [(x[1], x[4]) for x in ide.log if x[0] == 'ata-cmd' and x[2] == 0xC6]


def setup(board, x3c, keys):
    """Setup on `board` with CMOS 3Ch = x3c and `keys` pressed -> the machine, how it ended, the CMOS before and after"""
    c = cmos_default()
    c[0x3C] = x3c
    fix_sums(c)
    c0 = bytes(c)
    m, out = TS.run(*IMG[board], c, keys)
    return m, out, c0, c


def moved(c0, c):                                       # the settings a save changed: (register, bits). 2Eh, 2Fh, 3Eh, 3Fh are the checksums, 38h names the build that saved
    return {(i, c0[i] ^ c[i]) for i in range(0x10, 0x40) if c0[i] != c[i] and i not in (0x2E, 0x2F, 0x38, 0x3E, 0x3F)}


def com1(img, syms, x3c):
    """the COM1 rate, the mirror flag and what POST sent, with CMOS 3Ch = x3c"""
    c = cmos_default()
    c[0x3C], c[0x3D] = x3c, 0x41
    fix_sums(c)
    u = SER.Uart(0x3F8)
    m = SER.M11(img, syms, c, ram_kb=640, uarts=[u])
    m.add_card(0x3D4)
    m.boot(0xF0000 + syms['post_setup_hook'], max_insn=80_000_000)
    return u.dll | u.dlm << 8, len(u.tx) > 200


def row(name, defs):
    """-> (ok, message)"""
    k, *a = name.split('-')
    if k == 'S':                                        # what is asked for at POST: word 47 -> the block size
        w47, want = int(a[0]), int(a[1])
        m, ide = boot(defs, lba(w47))
        got = c6(ide)
        return got == ([(0, want)] if want > 1 else []), f'C6h {got}'
    if k in ('R', 'W'):                                 # n sectors on a drive with blocks of b
        n, b = int(a[0]), int(a[1])
        op = k.lower()
        mk = chsd if a[2:] == ['chs'] else lba(b)
        m, ide = boot(defs, mk)
        x = call(m, ide, op, 100, n)
        m, ide = boot(('-DM20_NO_MULT',), mk)
        y = call(m, ide, op, 100, n)
        cmd = {'r': 0xC4, 'w': 0xC5}[op] if n > 1 else {'r': 0x20, 'w': 0x30}[op]
        ok = x['ah'] == 0 and all(x[i] == y[i] for i in SAME) and x['cmds'] == [(cmd, n)] and not x['stray']
        if op == 'r':
            ok = ok and x['drq'] == blocks(n, b if n > 1 else 1)
        return ok, f'ah={x["ah"]:02X} cmds={x["cmds"][:4]} drq={x["drq"][:4]} stray={x["stray"]} same={[i for i in SAME if x[i] != y[i]]}'
    if k == 'E':                                        # a bad sector at 100 + s in a run of n
        op, n, s, drq = a[0], int(a[1]), int(a[2]), a[3:] == ['drq']
        mk = lba(16, **(dict(bad={100 + s}, unc_drq=drq) if op == 'r' else {}))
        bw = {100 + s} if op == 'w' else ()
        x, y = (call(*boot(d, mk, badw=bw), op, 100, n) for d in (defs, ('-DM20_NO_MULT',)))
        for z in (x, y):                                # a block is taken without a look at the status between its sectors, so what lies in the sectors the call
            z['buf'] = z['buf'][:0x200 + 512 * s] + z['buf'][0x200 + 512 * n:]      # does NOT report as done may differ: compare those it does, and the memory around
        return x['cf'] and x['word'] == s and all(x[i] == y[i] for i in SAME), f'ah={x["ah"]:02X}/{y["ah"]:02X} done={x["word"]}/{y["word"]} differs={[i for i in SAME if x[i] != y[i]]}'
    if k == 'X':                                        # another program gave the drive blocks of b; Atlas still thinks 16
        op, n, b = a[0], int(a[1]), int(a[2])
        m, ide = boot(defs, lba(16))
        ide.dev[0].mult = b
        x = call(m, ide, op, 100, n)
        z = call(m, ide, 'r', 100, n)
        m2, ide2 = boot(('-DM20_NO_MULT',), lba(16))
        y = call(m2, ide2, op, 100, n)
        return x['ah'] == 0 and all(x[i] == y[i] for i in SAME) and z['ah'] == 0 and z['cmds'] == [(0xC4, n)] and z['buf'][0x200:0x200 + n * 512] == y['media'][1024:1024 + n * 512], \
            f'ah={x["ah"]:02X} differs={[i for i in SAME if x[i] != y[i]]} then {z["ah"]:02X} {z["cmds"][:3]}'
    if k == 'Q':                                        # DRQ one status read too long after a write without the block command: the data is there, the call succeeds
        n, b = int(a[0]), int(a[1])
        m, ide = boot(defs, lba(b), cls=Late)
        x = call(m, ide, 'w', 100, n)
        late = sum(e[0] == 'late-drq' for e in ide.log)
        m, ide = boot(('-DM20_NO_MULT',), lba(b), cls=Late)
        y = call(m, ide, 'w', 100, n)
        return late == 1 and x['ah'] == 0 and all(x[i] == y[i] for i in SAME) and x['cmds'] == [(0x30, n)], f'ah={x["ah"]:02X}/{y["ah"]:02X} late={late} cmds={x["cmds"][:4]}'
    if k == 'N':                                        # C6h refused
        m, ide = boot(defs, lba(16, refuse_mult=True))
        x = call(m, ide, 'r', 100, 20)
        return x['ah'] == 0 and x['cmds'] == [(0x20, 20)], f'ah={x["ah"]:02X} {x["cmds"][:3]}'
    if k == 'Z':                                        # after INT 13h AH=a the setting is back, on both units
        ah = int(a[0], 16)
        m, ide = boot(defs, lba(16), slave=disk(4096, 5, mult=8))
        r = m.int(0x13, ax=ah << 8, dx=0x80, max_insn=80_000_000)
        s = [d.mult for d in ide.dev]
        x, y = call(m, ide, 'r', 100, 20, 0x80), call(m, ide, 'r', 100, 20, 0x81)
        return r['ax'] >> 8 == 0 and s == [16, 8] and x['ah'] == y['ah'] == 0 and x['cmds'] == y['cmds'] == [(0xC4, 20)] and x['drq'] == [16, 4] and y['drq'] == [8, 8, 4], \
            f'ah={r["ax"] >> 8:02X} mult={s} {x["cmds"][:2]} {x["drq"]} {y["cmds"][:2]} {y["drq"]}'
    if k == 'O':                                        # Off: no C6h, 20h / 30h, the same data as the build without block mode
        op, n, mk = a[0], int(a[1]), chsd if a[2:] == ['chs'] else lba(16)
        m, ide = boot(defs, mk, x3c=OFF)
        if a[2:] == ['left']:                           # a drive that is in multiple mode all the same (a warm restart, another program)
            ide.dev[0].mult = 16
        x = call(m, ide, op, 100, n)
        y = call(*boot(('-DM20_NO_MULT',), mk), op, 100, n)
        return x['ah'] == 0 and all(x[i] == y[i] for i in SAME) and x['cmds'] == [({'r': 0x20, 'w': 0x30}[op], n)] and not c6(ide) and not x['stray'], \
            f'ah={x["ah"]:02X} C6h {c6(ide)} {x["cmds"][:3]} differs={[i for i in SAME if x[i] != y[i]]}'
    if k == 'OE':                                       # Off, a bad sector: the redo sends no C6h either
        m, ide = boot(defs, lba(16, bad={121}), x3c=OFF)
        x, y = call(m, ide, 'r', 100, 40), call(*boot(('-DM20_NO_MULT',), lba(16, bad={121})), 'r', 100, 40)
        return x['cf'] and x['word'] == 21 and all(x[i] == y[i] for i in SAME) and x['cmds'] == y['cmds'] and not c6(ide), f'done={x["word"]} C6h {c6(ide)} {x["cmds"][:3]}'
    if k == 'OZ':                                       # Off, INT 13h AH=a, both units
        m, ide = boot(defs, lba(16), slave=disk(4096, 5, mult=8), x3c=OFF)
        r = m.int(0x13, ax=int(a[0], 16) << 8, dx=0x80, max_insn=80_000_000)
        z = [call(m, ide, o, 100, 20, d) for d in (0x80, 0x81) for o in 'rw']
        return r['ax'] >> 8 == 0 and not c6(ide) and [(x['ah'], x['cmds']) for x in z] == [(0, [(0x20, 20)]), (0, [(0x30, 20)])] * 2, f'ah={r["ax"] >> 8:02X} C6h {c6(ide)} {[x["cmds"][:2] for x in z]}'
    if k == 'OA':                                       # Auto with the other bits of the byte set: block mode as ever
        m, ide = boot(defs, lba(16), x3c=int(a[0], 16))
        x = call(m, ide, 'r', 100, 40)
        return c6(ide) == [(0, 16)] and x['ah'] == 0 and x['cmds'] == [(0xC4, 40)], f'C6h {c6(ide)} {x["cmds"][:3]}'
    board = {'pb': (), 'mfm': MFMB}.get(a[0])
    img = IMG[defs if board == () else board]
    if k == 'G':                                        # POST's reader of the rate (ser_init), at each rate with the other bits set
        bits = int(a[1], 16)
        got = [(com1(*img, v), com1(*img, v | bits)) for v in range(6)]
        return all(p == q for p, q in got) and [p for p, _ in got] == [(d, v < 5) for v, d in enumerate((12, 6, 3, 2, 1, 12))], got
    if k == 'H':                                        # the halt's reader (nmi_report): the same bytes at the same rate; rate 5 = nothing at all
        bits = int(a[1], 16)
        got = [[(b'%c' % b, d, l) for b, d, l in E1.run(*img, rate=v).tx] for r5 in (0, 2, 5) for v in (r5, r5 | bits)]
        return got[0] == got[1] and got[2] == got[3] and got[0] and {x[1] for x in got[2]} == {3} and not got[4] and not got[5], [(len(x), {y[1] for y in x}) for x in got]
    nav = SetupNav('pb686' if board == () else board)
    if k in ('P', 'M') and not any(LABEL == i[2].strip() for i in nav.items):
        return False, 'Setup has no such row'
    if k == 'P':                                        # the row: Auto with the bit clear, Right sets that bit and no other, Right again clears it
        out = []
        for v in (0, 3, 5) + ((0xC4, 0x85) if board != () else ()):
            for x in (v, v | OFF):
                m, how, c0, c = setup(board, x, nav.keys(LABEL))
                if nav.value(Screen.read(m), LABEL, setup_any()) != ('Off' if x & OFF else 'Auto'): out.append((hex(x), 'shown as', nav.value(Screen.read(m), LABEL, setup_any())))
                m, how, c0, c = setup(board, x, nav.keys(LABEL) + [TS.RT] + TS.SAVE)
                if how != 'save-reset' or moved(c0, c) != {(0x3C, OFF)} or not TS.sums_ok(c): out.append((hex(x), how, moved(c0, c)))
        return not out, out
    if k == 'M':                                        # the other rows of the byte leave bit 5 alone, and show what they showed
        out = []
        for hi in (0, 0xC0) if board != () else (0,):
            for v in range(6):
                m, how, c0, c = setup(board, hi | OFF | v, nav.keys(RATE) + [TS.RT] + TS.SAVE)
                if how != 'save-reset' or c[0x3C] != hi | OFF | (v + 1) % 6: out.append((hex(c0[0x3C]), how, hex(c[0x3C])))
                m = setup(board, hi | OFF | v, nav.keys(RATE))[0]
                if nav.value(Screen.read(m), RATE, setup_any()) != ('9600', '19200', '38400', '57600', '115200', 'Off')[v]: out.append((v, nav.value(Screen.read(m), RATE, setup_any())))
        if board != ():
            MF._img[board, ()] = img
            c = MF.cmos(0)
            c[0x3C] |= OFF | 5
            fix_sums(c)
            MF.panel(board, c, [MF.RT, MF.RT] + MF.SAVE)
            if c[0x3C] != 0x80 | OFF | 5 or c[0x12] != 0x20: out.append(('the MFM panel', hex(c[0x3C]), hex(c[0x12])))
        return not out, out
    if k == 'V':                                        # the page as Setup draws it
        m, how, _, _ = setup(board, 0, nav.keys(LABEL))
        s = Screen.read(m)
        print('\n'.join(s.row_text(r, setup_any()).rstrip() for r in range(25)), flush=True)
        return True, how
    raise KeyError(name)


ROWS = ['S-0-0', 'S-1-1', 'S-2-2', 'S-8-8', 'S-16-16', 'S-12-8', 'S-32-16', 'S-128-16',
        'R-1-16', 'R-2-16', 'R-16-16', 'R-17-16', 'R-127-16', 'R-127-2', 'R-20-8-chs', 'W-1-16', 'W-2-16', 'W-16-16', 'W-17-16', 'W-127-16', 'W-127-2', 'W-20-8-chs',
        'E-r-40-0', 'E-r-40-15', 'E-r-40-16', 'E-r-40-21', 'E-r-40-39', 'E-r-40-16-drq', 'E-r-40-21-drq', 'E-w-40-0', 'E-w-40-16', 'E-w-40-21', 'E-w-40-39',
        'X-r-40-8', 'X-r-40-2', 'X-r-16-8', 'X-w-40-8', 'X-w-16-8', 'X-r-40-0', 'X-w-40-0', 'Q-1-16', 'Q-1-0', 'Q-8-0', 'N', 'Z-0', 'Z-D', 'Z-14',
        'O-r-1', 'O-r-2', 'O-r-17', 'O-r-127', 'O-w-1', 'O-w-2', 'O-w-17', 'O-w-127', 'O-r-20-chs', 'O-w-20-chs', 'O-r-40-left', 'O-w-40-left', 'OE', 'OZ-0', 'OZ-D', 'OZ-14',
        'OA-05', 'OA-C5', 'G-pb-20', 'G-mfm-20', 'G-mfm-E0', 'H-pb-20', 'H-mfm-20', 'H-mfm-A0', 'P-pb', 'P-mfm', 'M-pb', 'M-mfm']
REDS = (('-DM20_NO_MULT', ('S-16-16', 'R-16-16', 'W-16-16')), ('-DBUG_MULT_NORESET', ('Z-0', 'Z-D')), ('-DBUG_MULT_NOENDCHK', ('X-r-16-8',)), ('-DBUG_MULT_NORESEND', ('X-r-40-0', 'X-w-40-0')),
        ('-DBUG_BLKSET_IGNORED', ('O-r-17', 'O-w-17', 'OZ-0')), ('-DBUG_RATE_NOMASK', ('G-pb-20',)), ('-DBUG_RATE_NOMASK_NMI', ('H-pb-20',)))


def job(j):
    name, defs = j
    try:
        ok, msg = row(name, defs)
    except Exception as e:                              # a harness fault is not a verdict about the BIOS
        return name, defs, None, repr(e)[:200]
    return name, defs, bool(ok), msg


def main():
    for d in [()] + [(f,) for f, _ in REDS]:
        IMG[d] = build(d, board='pb686')
    IMG[MFMB] = build((), board=MFMB)
    jobs = [(r, ()) for r in ROWS] + [(r, (f,)) for f, rs in REDS for r in rs]
    bad = cnr = 0
    with ProcessPoolExecutor(4, initializer=take, initargs=(IMG,)) as ex:
        for name, defs, ok, msg in ex.map(job, jobs):
            if ok is None:
                word, cnr = 'COULD-NOT-RUN', cnr + 1
            elif defs:
                word = 'FAIL RED not caught' if ok else 'PASS RED caught'
                bad += ok
            else:
                word = 'PASS' if ok else 'FAIL'
                bad += not ok
            print(word, *defs, name, '|', msg, flush=True)
    print('SUMMARY rows=%d failing=%d could_not_run=%d' % (len(jobs), bad, cnr))
    sys.exit(1 if bad else 2 if cnr else 0)


if __name__ == '__main__':
    if sys.argv[1:] == ['--show']:                      # the Drives page as text, on both kinds of board
        IMG[()], IMG[MFMB] = build((), board='pb686'), build((), board=MFMB)
        row('V-pb', ()), row('V-mfm', ())
        sys.exit(0)
    main()
