# SPDX-License-Identifier: MIT
"""M6b floppy, Unicorn with a FAKE FDC (logic-only, no real controller timing): data-rate selection via 3F7, media detection order,
BDA 40:8B/40:90 state, double-stepping of 360 KB media in a 1.2 MB drive, EOT/GPL per format, AH=08 CHS + INT 1Eh table per drive
type, AH=05 format parameters, perpendicular mode for the 2.88 drive.  RED: -DBUG_NODS (no double-stepping) fails the 360K-in-1.2M case.  RED: -DBUG_INITWIPE (M9e F8: the first controller reset forgets a
media type set by AH=17h/18h) fails F3 on 720 KB in 1.44 and 360 KB in 1.2 (claimed here 2026-10-22, D122 item 5; before, no suite claimed it)."""
import sys; sys.path.insert(0, 'tests')
from harness import *
fails = 0
def check(name, ok, msg=''):
    global fails
    fails += not ok
    print('PASS' if ok else 'FAIL', name, '|', msg)
img, syms = build(tuple(sys.argv[1:]), board='pb686')

class FM(Machine):                       # a 765 look-alike: enough to answer RESET, SENSE, RECAL, SEEK, READ ID, READ, FORMAT, PERP
    LEN = {0x03: 3, 0x07: 2, 0x08: 1, 0x0F: 3, 0x4A: 2, 0x46: 9, 0x45: 9, 0x4D: 6, 0x12: 2, 0x10: 1}   # M14 (A13): VERSION; this look-alike is an enhanced part (90h), so the type 5 rows below still see PERPENDICULAR MODE
    def __init__(s, *a, **k):
        s.rate = 0; s.cmd = []; s.res = []; s.pos = 0; s.log = []; s.perp = []; s.m3f2 = 0
        s.media = None                   # (rate, double_step_media, spt)
        super().__init__(*a, **k)
        for sym in ('fd_delay', 'fd_wait'):
            s.uc.hook_add(UC_HOOK_CODE, s._tick, None, 0xF0000 + syms[sym], 0xF0000 + syms[sym] + 24)
    def _tick(s, uc, a, sz, ud):         # no PIT in Unicorn: advance the BDA tick count while the BIOS waits
        uc.mem_write(0x46C, ((int.from_bytes(uc.mem_read(0x46C, 2), 'little') + 1) & 0xFFFF).to_bytes(2, 'little'))
    def irq(s): s.uc.mem_write(0x43E, bytes([s.mem(0x43E, 1)[0] | 0x80]))
    def _in(s, uc, port, size, ud):
        if port == 0x3F4: return 0xD0 if s.res else 0x80
        if port == 0x3F5: return s.res.pop(0) if s.res else 0
        if port == 0x3F7: return 0
        return super()._in(uc, port, size, ud)
    def _out(s, uc, port, size, val, ud):
        if port == 0x3F2:
            if val & 4 and not s.m3f2 & 4: s.irq()
            s.m3f2 = val
        elif port == 0x3F7: s.rate = val & 3; s.log.append(('rate', val & 3))
        elif port == 0x3F5:
            s.cmd.append(val)
            if len(s.cmd) == 1 and val not in s.LEN: s.res = [0x80]; s.cmd = []
            elif len(s.cmd) == s.LEN.get(s.cmd[0]): s.run(); s.cmd = []
        else: super()._out(uc, port, size, val, ud)
    def run(s):
        c = s.cmd; op = c[0]
        if op == 0x08: s.res = [0x20, s.pos]
        elif op == 0x07: s.pos = 0; s.irq()
        elif op == 0x0F: s.pos = c[2]; s.log.append(('seek', c[2])); s.irq()
        elif op == 0x12: s.perp.append(c[1])
        elif op == 0x10: s.res = [0x90]
        elif op in (0x4A, 0x46, 0x45, 0x4D):
            ok = s.media is not None and s.media[0] == s.rate
            if op == 0x4A: s.log.append(('readid', s.rate, ok))
            elif op == 0x4D:
                s.log.append(('format', s.rate, s.pos, c[1] >> 2 & 1, c[2], c[3], c[4], c[5]))
                cap = {0: 12500, 1: 6250, 2: 6250, 3: 25000}[s.rate]          # bytes one revolution holds: 500/300/250 kbit/s at 300/360/300 rpm, 1 Mbit/s at 300 rpm
                need = c[3] * (574 + c[4]) + 146                              # per sector: ID field 22 + GAP2 22 + data field 530 + GAP3; index gap + IAM 146
                if need > cap: ok = False; s.fit = (need, cap)         # M9g: a 1.44 MB track with gap 6Ch needs 12,422 of 12,500 bytes: fits one revolution; 6Ch is the gap in ~96-97 % of 506 surveyed BIOS images (inspiration-survey.md), so the 1 % drive-speed margin M9e demanded is dropped. A real FDC stops when the index pulse comes back before the last sector is written
            else: s.log.append(('rw', s.rate, s.pos, c[1] >> 2 & 1, c[4], c[6], c[7]))   # phys cyl, head, R, EOT, GPL
            s.res = [0 if ok else 0x40, 0 if ok else (0x10 if op == 0x4D else 4), 0, 0, 0, 1, 2]; s.irq()

def run(drive_type, media, ah=0x0201, **kw):
    c = cmos_default(); c[0x10] = drive_type << 4; fix_sums(c)
    m = FM(img, syms, c, ram_kb=640); m.media = media
    m.boot(0xF0000 + syms['post_setup_hook'])
    m.log.clear()
    r = m.int(0x13, ax=ah, cx=kw.get('cx', 3 << 8 | 1), dx=kw.get('dx', 0), bx=kw.get('bx', 0x7C00), es=0)
    return m, r

# M18 FL-07 (D176), 2026-10-26: 40:90 bits 2-0 hold the IBM state of the medium, not the fd_media index, when the build has FL-07 (fd_ibmst).
IBMST = (7, 7, 5, 4, 3, 7)
def st90(sy, idx): return IBMST[idx] if 'fd_ibmst' in sy else idx
# name, drive type, media (rate, dbl, spt), expected 3F7 order of READ ID, final rate, EOT, GPL, physical cyl for logical cyl 3, 40:90 low bits (fd_media index;
# M18 FL-07: its IBM state through st90)
CASES = [('1.44 MB in 1.44 drive', 4, (0, 0, 18), [0], 0, 18, 0x1B, 3, 0),
         ('720 KB in 1.44 drive', 4, (2, 0, 9), [0, 2], 2, 9, 0x2A, 3, 1),
         ('1.2 MB in 1.2 drive', 2, (0, 0, 15), [0], 0, 15, 0x1B, 3, 2),
         ('360 KB in 1.2 drive (double step)', 2, (1, 1, 9), [0, 1], 1, 9, 0x23, 6, 3),
         ('360 KB in 360 drive', 1, (2, 0, 9), [2], 2, 9, 0x2A, 3, 4),
         ('720 KB in 720 drive', 3, (2, 0, 9), [2], 2, 9, 0x2A, 3, 1),
         ('2.88 MB in 2.88 drive', 5, (3, 0, 36), [3], 3, 36, 0x1B, 3, 5),
         ('1.44 MB in 2.88 drive', 5, (0, 0, 18), [3, 0], 0, 18, 0x1B, 3, 0)]
for n, (name, dt, media, order, rate, eot, gpl, phys, idx) in enumerate(CASES, 1):
    m, r = run(dt, media)
    ids = [x[1] for x in m.log if x[0] == 'readid']
    rw = [x for x in m.log if x[0] == 'rw']
    st = m.mem(0x490, 1)[0]
    ok = (r['ax'] >> 8 == 0 and not r['fl'] & 1 and ids == order and len(rw) == 1 and rw[0][1] == rate and rw[0][2] == phys
          and rw[0][5] == eot and rw[0][6] == gpl and m.mem(0x48B, 1)[0] == rate << 6 and st & 0x17 == 0x10 | st90(syms, idx) and st >> 6 == rate)   # superseded (M6-M17): st & 0x17 == 0x10 | idx
    check(f'R{n} {name}: READ ID order {order}, rate {rate}, EOT {eot}, GPL {gpl:02X}, phys cyl {phys}, 40:8B/40:90', ok,
          f"ax={r['ax']:04X} ids={ids} rw={rw} 8B={m.mem(0x48B,1)[0]:02X} 90={st:02X}")
    if dt == 5:
        want = 0x83 if media[0] == 3 else 0x80
        check(f'R{n}b perpendicular mode byte {want:02X} sent for the 2.88 drive', m.perp and m.perp[-1] == want, str(m.perp))
# AH=08 and the INT 1Eh table per drive type
for dt, cyl, spt, tbl in ((1, 39, 9, (9, 0x2A, 0x50)), (2, 79, 15, (15, 0x1B, 0x54)), (3, 79, 9, (9, 0x2A, 0x50)), (4, 79, 18, (18, 0x1B, 0x6C)), (5, 79, 36, (36, 0x1B, 0x54))):
    c = cmos_default(); c[0x10] = dt << 4; fix_sums(c)
    m = FM(img, syms, c, ram_kb=640); m.boot(0xF0000 + syms['post_setup_hook'])
    r = m.int(0x13, ax=0x0800, dx=0)
    uc = m.uc
    es_di = (uc.reg_read(UC_X86_REG_ES) << 4) + uc.reg_read(UC_X86_REG_DI)
    t = m.mem(es_di, 11); iv = int.from_bytes(m.mem(0x78, 2), 'little')
    check(f'P{dt} AH=08 drive type {dt}: BL={dt}, CH={cyl}, CL={spt}, table EOT/GAP/format-gap {tbl}, INT 1Eh = same table',
          r['bx'] & 255 == dt and r['cx'] == cyl << 8 | spt and (t[4], t[5], t[7]) == tbl and (0xF0000 + iv) == es_di, f"{r['bx']:04X} {r['cx']:04X} {t.hex()}")
# AH=05 format: 1.44 drive, 18 sectors, cyl 5 head 1; the 4-byte list goes to DMA length 72 (checked via the command bytes)
m, r = run(4, (0, 0, 18), ah=0x0512, cx=5 << 8 | 1, dx=0x0100, bx=0x600)
f = [x for x in m.log if x[0] == 'format']
check('F1 AH=05 format track (1.44, cyl 5, head 1): command 4Dh, N=2, 18 sectors, GPL 6Ch (M9g: back from the M9e 54h, survey consensus), filler F6h, rate 500k, CF clear', r['ax'] >> 8 == 0 and not r['fl'] & 1 and f == [('format', 0, 5, 1, 2, 18, 0x6C, 0xF6)], f"{r['ax']:04X} {f}")
m, r = run(2, (1, 1, 9), ah=0x0201)
r = m.int(0x13, ax=0x1700 | 2, dx=0)             # AH=17 AL=2: 360K in a 1.2M drive
m.log.clear()
r = m.int(0x13, ax=0x0509, cx=7 << 8 | 1, dx=0, bx=0x600, es=0)
f = [x for x in m.log if x[0] == 'format']
check('F2 AH=05 format of 360K media in a 1.2M drive double-steps (cyl 7 -> physical 14), GPL 50h, 9 sectors', r['ax'] >> 8 == 0 and f == [('format', 1, 14, 0, 2, 9, 0x50, 0xF6)], f"{r['ax']:04X} {f}")
# M9e F8: every media the BIOS can format must FIT one revolution (fake FDC capacity rule above): the gap in the table is what the iron 1.44 MB FORMAT choked on
for name, dt, setup, rate, spt in (('1.44 MB in 1.44', 4, (0x1800, 79 << 8 | 18), 0, 18), ('720 KB in 1.44', 4, (0x1800, 79 << 8 | 9), 2, 9), ('1.2 MB in 1.2', 2, (0x1800, 79 << 8 | 15), 0, 15),
                                   ('360 KB in 1.2', 2, (0x1702, 0), 1, 9), ('360 KB in 360', 1, (0x1801, 39 << 8 | 9), 2, 9), ('2.88 MB in 2.88', 5, (0x1800, 79 << 8 | 36), 3, 36)):
    c = cmos_default(); c[0x10] = dt << 4; fix_sums(c)
    m = FM(img, syms, c, ram_kb=640); m.media = (rate, 0, spt); m.boot(0xF0000 + syms['post_setup_hook'])
    m.int(0x13, ax=setup[0] if setup[0] != 0x1702 else 0x1702, cx=setup[1], dx=0)
    m.log.clear(); m.fit = None
    r = m.int(0x13, ax=0x0500 | spt, cx=3 << 8 | 1, dx=0, bx=0x600, es=0)
    f = [x for x in m.log if x[0] == 'format']
    check(f'F3 {name}: AH=05 format track fits one revolution (gap {f[0][6]:02X}h, {f[0][5]} sectors)' if f else f'F3 {name}: format reached the FDC', r['ax'] >> 8 == 0 and f and m.fit is None, f"ax={r['ax']:04X} fit(need,cap)={m.fit} {f}")


# M9e F8: a command that never finishes (FDC hung in FORMAT TRACK) must not leave the controller dead: the timeout answer 80h is followed by a controller reset, and the next call works
class FH(FM):
    hang = False
    def run(s):
        if s.hang and s.cmd[0] == 0x4D: s.log.append(('hang',)); return
        super().run()
    def _out(s, uc, port, size, val, ud):
        if port == 0x3F2: s.log.append(('dor', val))
        super()._out(uc, port, size, val, ud)
c = cmos_default(); c[0x10] = 4 << 4; fix_sums(c)
m = FH(img, syms, c, ram_kb=640); m.media = (0, 0, 18); m.boot(0xF0000 + syms['post_setup_hook'])
m.int(0x13, ax=0x0201, cx=1, dx=0, bx=0x7C00, es=0)           # first use (FDC reset happens here)
m.hang = True; m.log.clear()
r = m.int(0x13, ax=0x0512, cx=2 << 8 | 1, dx=0, bx=0x600, es=0, max_insn=20_000_000)
dors = [x[1] for x in m.log if x[0] == 'dor']
last_hang = max(i for i, x in enumerate(m.log) if x[0] == 'hang')
tail_dor = [x[1] for x in m.log[last_hang:] if x[0] == 'dor']
check('F4 FORMAT TRACK that never completes: AH=80h (timeout) and the controller is reset afterwards (DOR 00h then 0Ch)', r['ax'] >> 8 == 0x80 and r['fl'] & 1 and 0 in tail_dor and tail_dor[tail_dor.index(0):][1:2] == [0x0C], f"ax={r['ax']:04X} dor after hang={[hex(x) for x in tail_dor]}")
m.hang = False; m.log.clear()
r = m.int(0x13, ax=0x0201, cx=1, dx=0, bx=0x7C00, es=0)
check('F5 the next read after that works (AH=00)', r['ax'] >> 8 == 0 and not r['fl'] & 1, f"ax={r['ax']:04X}")

sys.exit(1 if fails else 0)
