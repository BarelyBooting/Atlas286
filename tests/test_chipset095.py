#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""Setup's Chipset page (version 0.95): shadow RAM, wait states and the bus clock.  Unicorn, whole POSTs and Setup runs on a MODEL of the registers of three chipsets,
made from their data books: nothing here ran on a board, and no model knows real timing.  What it can show is what Atlas does when a setting gives wrong data or stops
the machine, because the model is told at which setting that happens.

  CH-OFF    a board where nothing was set: no write to the timing registers, the BIOS stays in ROM (all three boards)
  CH-SH     shadow RAM: the system and the video BIOS run from RAM, protected; a bad cell, no RAM, a protection that does not work, a stop in the switch, a shared last block
  CH-TM     (86box-neat) a good setting is tried and kept; wrong data from base memory, extended memory and ROM, a cell that loses its data, and a stop all end in Auto
            and say so; a CMOS that is not sound and values the book does not have count as Auto; a restart begins with the chip's own values
  CH-DSK    (86box-neat) a fixed disk whose card is too slow for a setting: wrong data or an error ends in a restart at Auto, before Setup and the boot
  CH-KEY    INS held at power-on: nothing is used and nothing is cleared
  CH-SETUP  the page: the rows, a change, a save, a save without a change, the defaults

Usage: python tests/test_chipset095.py [-DNAME ...] [ID ...]    exit 1 on a FAIL, else 2 on a COULD-NOT-RUN;  ATLAS_BOARDS=a,b
       python tests/test_chipset095.py --red                    each guard taken out: the case named beside it must FAIL"""
import sys, os, pathlib, subprocess, traceback, threading
ROOT = pathlib.Path(__file__).resolve().parent.parent
os.chdir(ROOT); sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'tools')]
from harness import *
from setupnav import SetupNav
import test_setup as TS
from ata_model import AtaDev, AtaIde
DEFS = tuple(a for a in sys.argv[1:] if a.startswith('-D'))
WANT = [a.upper() for a in sys.argv[1:] if not a.startswith('-')]
BOARDS = os.environ.get('ATLAS_BOARDS', '86box-neat,86box-scat,86box-scamp').split(',')
T = {'PASS': 0, 'FAIL': 0, 'COULD-NOT-RUN': 0}
LIMIT = int(os.environ.get('ATLAS_START_LIMIT', 300))                # seconds one start may take
NEW, TRY, GOOD = 0xA5, 0xC3, 0x96                                   # src/core/priv.inc TM_*
RED = (('BUG_SH_NOMARK', 'CH-SH', 'CH-SHe'), ('BUG_SH_TAIL', 'CH-SH', 'CH-SHg'), ('BUG_SH_NOWP', 'CH-SH', 'CH-SHd'), ('BUG_SH_NOCMP', 'CH-SH', 'CH-SHb'),
       ('BUG_TM_NOMARK', 'CH-TM', 'CH-TMf'), ('BUG_TM_NOBACK', 'CH-TM', 'CH-TMb'), ('BUG_TM_NOHOLD', 'CH-TM', 'CH-TMe'), ('BUG_TM_NOQUIET', 'CH-TM', 'CH-TMi'),
       ('BUG_TM_NODISK', 'CH-DSK', 'CH-DSKb'), ('BUG_TM_NOKEY', 'CH-KEY', 'CH-KEYa'), ('M19_NO_TIMING', 'CH-TM', 'CH-TMa'), ('M19_NO_SHADOW', 'CH-SH', 'CH-SHa'))


def say(kind, name, msg=''):
    T[kind] += 1
    print(kind, name, '|', msg, flush=True)


def check(name, ok, msg=''):
    say('PASS' if ok else 'FAIL', name, msg)


if '--red' in sys.argv[1:]:
    for sw, tid, line in RED:
        p = subprocess.run([sys.executable, str(pathlib.Path(__file__).resolve()), '-D' + sw, tid], capture_output=True, text=True, env=dict(os.environ, ATLAS_BOARDS='86box-neat'))
        ls = [l.split()[:2] for l in p.stdout.splitlines() if l.startswith(('PASS ', 'FAIL ', 'COULD-NOT-RUN '))]
        hit = [l for l in ls if l[1].split('[')[0] == line]
        if not hit or any(l[0] == 'COULD-NOT-RUN' for l in ls):
            say('COULD-NOT-RUN', 'RED ' + sw, p.stdout[-300:] + p.stderr[-300:])
        else:
            check('RED ' + sw, any(l[0] == 'FAIL' for l in hit), '%s; all: %s' % (line, ' '.join('%s=%s' % (l[1], l[0]) for l in ls)))
    print('RESULT test_chipset095 --red: %(PASS)d caught, %(FAIL)d missed, %(COULD-NOT-RUN)d could not run' % T)
    sys.exit(1 if T['FAIL'] else 2 if T['COULD-NOT-RUN'] else 0)


# ---- the chips: power-on values, and what a register file does to C0000h, C4000h and F0000h-FFFFFh: (ROM or bus answers, RAM answers, RAM takes writes)
def neat(r):
    f = (not r[0x65] & 1, r[0x65] & 1 and r[0x69] >> 4 == 15, not r[0x65] & 0x10)
    return [(not r[0x68] >> i & 1, r[0x68] >> i & 1, not r[0x65] & 0x80) for i in (0, 1)] + [f]


def scat(r):
    return [(not r[0x4B] >> i & 1, r[0x4B] >> i & 1, not r[0x49] & 1) for i in (0, 1)] + [(r[0x48] >> 6 == 3, r[0x48] >> 6 == 0 and r[0x4C] >> 4 == 15, r[0x49] >> 6 == 0)]


def scamp(r):
    two = lambda v: (v == 0, v >= 2, v == 3)
    return [two(r[0x0F] >> 2 * i & 3) for i in (0, 1)] + [two(r[0x11] >> 4 & 3 if r[0x11] >> 4 & 3 == r[0x11] >> 6 else 0)]


CHIP = {
    '86box-neat': (0x22, 0x23, neat, {0x60: 0, 0x61: 0x45, 0x62: 0x3C, 0x64: 0x20, 0x65: 0x0E, 0x66: 0, 0x67: 0, 0x68: 0, 0x69: 0, 0x6A: 0x80, 0x6B: 0x6B, 0x6C: 0x10,
                                     0x6D: 0, 0x6E: 0, 0x6F: 0x12}),          # NEAT data book p. 30, 31, 47-52
    '86box-scat': (0x22, 0x23, scat, {0x40: 0x01, 0x48: 0xC0, 0x49: 0, 0x4A: 0, 0x4B: 0, 0x4C: 0, 0x4D: 0x11, 0x4E: 0, 0x4F: 0}),       # SCAT data book p. 65-76
    '86box-scamp': (0xEC, 0xED, scamp, {0x00: 0xD6, 0x02: 0xFF, 0x03: 0x80, 0x05: 0x10, 0x0B: 0x20, 0x0C: 0, 0x0E: 0, 0x0F: 0, 0x10: 0, 0x11: 0})}      # SCAMP p. 23-29


class Board(Machine):
    """harness.Machine with the chip's registers, the RAM behind C0000h-C7FFFh and F0000h-FFFFFh, and the faults it is told to have"""
    BL = ((0xC0000, 0x4000), (0xC4000, 0x4000), (0xF0000, 0x10000))

    def __init__(s, im, b, c, ram_kb=2048, regs=None, fault=None, leak=None, romslow=None, stop=None, cell=None, noram=False, nowp=False, stopf0=False):
        super().__init__(im[0], im[1], c, ram_kb=ram_kb)
        s.ix, s.da, s.dec = CHIP[b][:3]; s.r = dict(CHIP[b][3])
        s.r.update(regs or {})
        s.cur, s.log, s.hung = 0, [], None
        s.bad, s.leak, s.romslow, s.stop, s.badcell, s.noram, s.nowp, s.stopf0 = fault, leak, romslow, stop, cell, noram, nowp, stopf0
        s.ram = [bytearray(b'\x6D' * n) for _, n in s.BL]
        s.rom, s.st, s.flip = [None] * 3, [(True, False, True)] * 3, False
        s.ins = False
        if s.bad:                                                   # bad = (condition on the registers, address): a read there gives a wrong bit while the condition holds
            s.uc.hook_add(UC_HOOK_MEM_READ, s._rdbad, None, s.bad[1], s.bad[1] + 1)
        if s.leak and 'mt_afull.nh' in s.syms:                      # leak = (condition, segment base): a cell of that window loses a bit while only the refresh keeps it
            a = 0xF0000 + s.syms['mt_afull.nh'] - 6                 # the jump over the wait: once per window
            s.uc.hook_add(UC_HOOK_CODE, s._leak, None, a, a)
        if 'chip_key.l' in s.syms:
            a = 0xF0000 + s.syms['chip_key.l']
            s.uc.hook_add(UC_HOOK_CODE, s._key, None, a, a)

    def _rdbad(s, uc, access, addr, size, value, ud):
        if s.bad[0](s.r):
            uc.mem_write(s.bad[1], bytes([uc.mem_read(s.bad[1], 1)[0] ^ 1]))

    def _leak(s, uc, addr, size, ud):
        if s.leak[0](s.r) and uc.reg_read(UC_X86_REG_BX) & 2 and uc.reg_read(UC_X86_REG_ES) << 4 == s.leak[1]:
            uc.mem_write(s.leak[1] + 0x1234, bytes([uc.mem_read(s.leak[1] + 0x1234, 1)[0] ^ 0x10]))

    def _key(s, uc, addr, size, ud):
        if s.ins:
            uc.mem_write(0x418, bytes([uc.mem_read(0x418, 1)[0] | 0x80]))

    def _in(s, uc, port, size, ud):
        if port == s.da: return s.r.get(s.cur, 0xFF)
        return super()._in(uc, port, size, ud)

    def _out(s, uc, port, size, val, ud):
        if port == s.ix: s.cur = val; return
        if port != s.da: return super()._out(uc, port, size, val, ud)
        s.log.append((s.cur, val, uc.reg_read(UC_X86_REG_CS)))
        if s.da == 0x23 and s.cur == 0x4D: val = val & 0xF0 | 0x0B      # SCAT: this model has no EMS window, by which Atlas measures the banks (tests/test_scat.py does that); it keeps a layout with RAM behind C0000h (p. 74)
        if s.cur in s.r: s.r[s.cur] = val
        if s.stop and s.stop(s.r): s.hung = 'register %02Xh = %02Xh' % (s.cur, val); uc.emu_stop(); return
        s.map()

    def map(s):
        uc = s.uc
        if s.romslow:                                              # romslow(regs) true: one byte of the ROM reads wrong
            f = bool(s.romslow(s.r)) and s.st[2][0]
            if f != s.flip:
                s.flip = f; a = 0xF0000 + s.romfix; uc.mem_write(a, bytes([uc.mem_read(a, 1)[0] ^ 4]))
        for i, new in enumerate(s.dec(s.r)):
            at, n = s.BL[i]; old = s.st[i]
            if s.noram and new[1]: new = (False, False, True)
            if s.nowp: new = (new[0], new[1], True)
            new = tuple(map(bool, new))
            if new == old: continue
            now = bytes(uc.mem_read(at, n))
            if old[0]: s.rom[i] = now
            elif old[1]: s.ram[i][:] = now
            uc.mem_write(at, s.rom[i] if new[0] else bytes(s.ram[i]) if new[1] else b'\xFF' * n)
            uc.mem_protect(at, n, UC_PROT_ALL if new[1] and new[2] else UC_PROT_READ | UC_PROT_EXEC)
            uc.ctl_remove_cache(at, at + n)
            s.st[i] = new
            if i == 2 and new[1] and s.stopf0: s.hung = 'the ROM went away'; uc.emu_stop()
        if s.badcell is not None and s.st[2][1] and s.st[2][2]:    # badcell: this offset of the RAM behind the BIOS keeps nothing
            if not getattr(s, 'bch', None):
                a = 0xF0000 + s.badcell
                s.bch = uc.hook_add(UC_HOOK_MEM_READ, lambda u, ac, ad, sz, v, d: s.st[2][1] and u.mem_write(a, b'\x00'), None, a, a + 1)


class SlowCard(AtaIde):
    """a fixed disk that reads wrong, or with an error, while when(chip registers) holds; m = the Board it is in"""
    def __init__(s, when, err):
        d = bytearray(2048 * 512); d[:512] = bytes((i * 3 + 7) & 255 for i in range(510)) + b'\x55\xAA'
        super().__init__(AtaDev(2048, content=bytes(d))); s.when, s.err, s.m = when, err, None

    def _more(s, d):
        d.bad = {0} if s.err and s.when(s.m.r) else set()
        first = d.pend and d.pend[1] > 0
        super()._more(d)
        if first and not s.err and s.when(s.m.r) and d.out: d.out[100] ^= 1


def cm(t1=0, t2=0, state=None, sh=0, mark=0, ext=1024, k=NEW):
    c = cmos_default()
    c[0x3A] |= sh; c[0x35] = mark; c[0x36], c[0x37] = t1, t2
    c[0x34] = ((t1 + t2 & 255) ^ k if t1 + t2 else 0) if state is None else state
    c[0x30], c[0x31] = ext & 255, ext >> 8
    fix_sums(c)
    return c


def post(im, b, c, ins=False, vga=None, ide=None, **k):
    m = Board(im, b, c, **k)
    if ide: ide.m, m.ide = m, ide
    m.ins = ins
    m.add_card(0x3D4)
    for h in [h for h in ('mon_window', 'post_setup_hook') if h in im[1]]:
        m.uc.mem_write(0xF0000 + im[1][h], b'\xC3')
    if vga:
        m.fake_vga = lambda: m.uc.mem_write(0xC0000, vga)
    at = {}
    if 'hd_init' in im[1]:                                          # the registers when the first disk is touched
        a = 0xF0000 + im[1]['hd_init']
        m.uc.hook_add(UC_HOOK_CODE, lambda *x: at.setdefault('r', dict(m.r)), None, a, a)
    if ide and 'tm_disk' in im[1]:                                  # what was read before the disk check is not its own (part_geo reads the partition table in POST)
        a = 0xF0000 + im[1]['tm_disk']
        m.uc.hook_add(UC_HOOK_CODE, lambda *x: at.setdefault('n', len(ide.data_cmds)), None, a, a)
    done, m.late = threading.Event(), ''                            # a planted fault can leave the CPU in damaged code for an hour; the limit is a failure, never a pass
    def limit():
        if done.wait(LIMIT): return
        m.late = 'no end after %d s' % LIMIT
        while not done.wait(1): m.uc.emu_stop()                     # again each second: the harness starts the CPU anew after a reset
    t = threading.Thread(target=limit, daemon=True); t.start()
    try: end = m.boot(0xF0000 + im[1]['int19'], max_insn=600_000_000, max_resets=30)
    finally: done.set(); t.join()
    m.there, m.disk, m.text = end == (0xF000, im[1]['int19']) and not m.hung and not m.late, at.get('r', {}), bytes(getattr(m, 'post_com', None) or getattr(m, 'com', None) or b'').decode('latin-1')
    m.state, m.own = c[0x34], ide.data_cmds[at['n']:] if ide and 'n' in at else []
    return m


def show(m):
    ls = [l.strip() for l in m.text.replace('\r', '\n').split('\n') if 'hipset timing' in l or 'hadow RAM' in l or 'INS:' in l]
    return 'INT 19h %s%s, 34h/36h/37h %02X %02X %02X, %s' % (m.there, ', stopped: ' + (m.hung or m.late) if m.hung or m.late else '', m.cmos[0x34], m.cmos[0x36], m.cmos[0x37], ls or 'no line')


def t_off(b, im):
    m = post(im, b, cm())
    tm = [x for x in m.log if x[0] in (0x60, 0x61, 0x62)] if b == '86box-neat' else []
    check('CH-OFFa[%s] nothing set: the BIOS in ROM, no line, no write to 60h-62h' % b, m.there and m.st[2][0] and m.st[0][0] and not tm and 'hadow RAM' not in m.text and 'hipset timing' not in m.text, show(m) + ' %s' % tm)


def rom(n, tail=b'\xFF', at=0x8000):
    r = bytearray([0x55, 0xAA, n, 0xCB]) + bytearray(i * 7 & 255 for i in range(n * 512 - 4))
    r[-1] = -sum(r[:-1]) & 255
    return bytes(r) + tail * (at - len(r))


def t_sh(b, im):
    m = post(im, b, cm(sh=0x80))
    img = m.rom[2] or b''
    back = m.uc.mem_read(0xF0000, 0x10000)
    check('CH-SHa[%s] the system BIOS from RAM: every byte, protected, the switch marked and cleared' % b,
          m.there and m.st[2] == (False, True, False) and bytes(back) == bytes(img) and m.cmos[0x35] == 0 and (0x35, 0xC5) in m.cmos_writes and 'system BIOS on' in m.text, show(m) + ' %s' % (m.st[2],))
    r = m.int(0x12) if m.there else {'ax': 0}
    check('CH-SHa2[%s] INT 12h answers from there' % b, r['ax'] & 0xFFFF >= 600, 'AX=%d' % (r['ax'] & 0xFFFF))
    for t, what, k in (('b', 'a cell behind the BIOS is bad', dict(cell=0x4321)), ('c', 'no RAM answers there', dict(noram=True)), ('d', 'the protection does not hold', dict(nowp=True))):
        m = post(im, b, cm(sh=0x80), **k)
        check('CH-SH%s[%s] %s: ROM again, the start goes on and says so' % (t, b, what), m.there and m.st[2][0] and 'BIOS failed' in m.text and m.cmos[0x35] == 0, show(m) + ' %s' % (m.st[2],))
    c = cm(sh=0x80)
    m1 = post(im, b, c, stopf0=True)
    m = post(im, b, c)
    check('CH-SHe[%s] the machine stops in the switch: the next start stays on ROM and says so' % b, bool(m1.hung) and m.there and m.st[2][0] and 'the last start failed' in m.text, show(m1) + ' // ' + show(m))
    for t, what, v, want in (('f', 'a video BIOS of 24 KB', rom(48), (True, True)), ('f2', 'of 16 KB: only its own block', rom(32), (True, False)),
                             ('g', 'of 24 KB with something else behind it: left alone', rom(48, b'\x12'), (False, False)), ('h', 'of 40 KB: left alone', rom(80, at=0xA000), (False, False))):
        m = post(im, b, cm(sh=0x40), vga=v)
        got = tuple(x[1] and not x[2] for x in m.st[:2])
        same = bytes(m.uc.mem_read(0xC0000, 0x8000)) == (v + b'\xFF' * 0x8000)[:0x8000]
        check('CH-SH%s[%s] %s' % (t, b, what), m.there and got == want and same and m.st[2][0] and ('video BIOS on' in m.text) == want[0], show(m) + ' %s same=%s' % (got, same))
    for t, what, sh, lines in (('n', 'the video BIOS alone', 0x40, []), ('n2', 'both', 0xC0, ['Shadow RAM: system BIOS on'])):
        m = post(im, b, cm(sh=sh), vga=b'\xFF' * 0x8000)      # nothing there (the harness puts a small ROM there otherwise)
        got = [l.strip() for l in m.text.replace('\r', '\n').split('\n') if 'hadow RAM' in l]
        check('CH-SH%s[%s] %s wanted, but the card has no ROM: nothing is called a failure' % (t, b, what), m.there and got == lines and m.st[0][0] and m.st[2][1] == (sh == 0xC0) and m.cmos[0x35] == 0, show(m))
    m = post(im, b, cm(sh=0x40), vga=rom(48), nowp=True)
    check('CH-SHv[%s] a video BIOS whose copy does not hold: ROM again, and that is a failure' % b, m.there and m.st[0][0] and 'Shadow RAM: video BIOS failed' in m.text, show(m))
    m = post(im, b, cm(sh=0xC0), vga=rom(48))
    check('CH-SHi[%s] both' % b, m.there and m.st[2][1] and m.st[0][1] and 'system BIOS on, video BIOS on' in m.text, show(m))


RAM0, ROM = (lambda r: not r[0x6B] & 0x20), (lambda n: lambda r: r[0x6B] & 3 <= n)
DEF = lambda r: (r.get(0x62), r.get(0x6B, 0) & 0x23) == (0x3C, 0x23)


def t_tm(b, im):
    if b != '86box-neat': return
    c = cm(0x35, 0x23)                                             # bus clock 01, 8-bit 4, 16-bit 0; RAM 0, ROM 0
    m = post(im, b, c)
    check('CH-TMa[%s] settings the board can do: in force before the first disk, thoroughly tested, kept' % b,
          m.there and m.disk.get(0x62) == 0x3C ^ 0x35 and m.disk[0x6B] & 0x23 == 0 and c[0x34] == (0x58 ^ GOOD) and 'timing: changed' in m.text and 'horough' in m.text, show(m) + ' 62h=%02X 6Bh=%02X' % (m.r[0x62], m.r[0x6B]))
    m = post(im, b, c, regs=m.r)
    check('CH-TMa2[%s] the next start: in force, the usual memory test' % b, m.there and m.disk.get(0x62) == 0x3C ^ 0x35 and c[0x34] == (0x58 ^ GOOD) and 'horough' not in m.text, show(m))
    for t, what, k in (('b', 'base memory is too slow for 0 wait states', dict(fault=(RAM0, 0x54320))), ('c', 'extended memory is', dict(fault=(RAM0, 0x123450))),
                       ('d', 'the ROM is too slow', dict(romslow=ROM(0))), ('e', 'a cell loses its data in 0.1 s', dict(leak=(RAM0, 0x51000)))):
        c = cm(0, 0x23)
        m = post(im, b, c, **k)
        check('CH-TM%s[%s] %s: Auto before the first disk, the settings cleared, a line, no memory lost' % (t, b, what),
              m.there and DEF(m.disk) and (c[0x34], c[0x36], c[0x37]) == (0, 0, 0) and 'errors' in m.text and c[0x30] | c[0x31] << 8 == 1024, show(m) + ' ext %d' % (c[0x30] | c[0x31] << 8))
        k = {n: v for n, v in k.items() if n != 'leak'}
        c = cm(0x10, 0)
        m = post(im, b, c, **k)
        check('CH-TM%s-CTL[%s] the same board with another setting changed: kept' % (t, b), m.there and c[0x34] == 0x10 ^ GOOD and m.disk.get(0x62) == 0x2C, show(m))
    c = cm(0x02, 0)
    m1 = post(im, b, c, stop=lambda r: r[0x62] & 3 == 2)
    st = c[0x34]
    m = post(im, b, c)
    check('CH-TMf[%s] no crystal for the bus clock, the machine stops: the next start is Auto and says so' % b,
          bool(m1.hung) and st == 0x02 ^ TRY and m.there and DEF(m.disk) and (c[0x34], c[0x36]) == (0, 0) and 'the last start failed' in m.text, show(m1) + ' // ' + show(m))
    c = cm(0x04, 0x20); c[0x3E] ^= 1
    m = post(im, b, c)
    check('CH-TMg[%s] a CMOS that is not sound: Auto, and the defaults clear the settings' % b, m.there and DEF(m.disk) and (c[0x34], c[0x36], c[0x37]) == (0, 0, 0), show(m))
    for n, (t1, t2, s) in enumerate(((3, 0, None), (0x40, 0, None), (0, 0x04, None), (0x04, 0x20, 0x11), (0xFF, 0xFF, 0xFF))):
        c = cm(t1, t2, s)
        m = post(im, b, c)
        check('CH-TMh%d[%s] 36h/37h/34h = %02X %02X %02X, not of ours: Auto' % (n, b, t1, t2, 0 if s is None else s), m.there and DEF(m.disk) and DEF(m.r) and c[0x36] | c[0x37] == 0, show(m))
    c = cm(0, 0, 0x11)                                             # Auto was saved after a setting; the registers still have it
    m = post(im, b, c, regs={0x62: 0x09, 0x6B: 0x48})
    check('CH-TMi[%s] a restart after Auto was saved: the chip\'s own values again, first of all' % b, m.there and DEF(m.r) and c[0x34] == 0, show(m) + ' 62h=%02X 6Bh=%02X' % (m.r[0x62], m.r[0x6B]))
    c = cm(0, 0x20)
    m = post(im, b, c, fault=(lambda r: True, 0x123450))
    check('CH-TMj[%s] extended memory bad at any setting: Auto, and then the usual report and the smaller size' % b, m.there and c[0x37] == 0 and 'errors' in m.text and c[0x30] | c[0x31] << 8 < 1024, show(m) + ' ext %d' % (c[0x30] | c[0x31] << 8))


def t_dsk(b, im):
    if b != '86box-neat': return
    fast = lambda r: r[0x62] & 3 == 1
    rd0 = lambda m: [x for x in m.own if x[1] == 0x20 and x[2] == 0]
    wr = lambda m: [x for x in m.ide.data_cmds if x[1] == 0x30]
    c = cm(1, 0)
    m = post(im, b, c, ide=SlowCard(lambda r: False, False))
    check('CH-DSKa[%s] a disk that keeps up: read twice, never written, the setting is kept and in force again' % b,
          m.there and len(rd0(m)) == 2 and not wr(m) and c[0x34] == 1 ^ GOOD and m.r[0x62] & 3 == 1 and not any(m.uc.mem_read(0x10000, 0x400)), show(m) + ' %s' % m.ide.data_cmds)
    for t, what, err in (('b', 'reads wrong data', False), ('c', 'answers with an error', True)):
        c = cm(1, 0)
        m = post(im, b, c, ide=SlowCard(fast, err))
        check('CH-DSK%s[%s] at the changed bus speed the disk %s: restarted at Auto, the setting cleared, a line, nothing written' % (t, b, what),
              m.there and DEF(m.r) and (c[0x34], c[0x36], c[0x37]) == (0, 0, 0) and 'the last start failed' in m.text and not wr(m), show(m) + ' %s' % m.ide.data_cmds)
    c = cm(0x10, 0)
    m = post(im, b, c, ide=SlowCard(fast, False))
    check('CH-DSKd[%s] the same disk, another card setting: kept' % b, m.there and len(rd0(m)) == 2 and c[0x34] == 0x10 ^ GOOD, show(m))
    c = cm(0, 0x20)
    m = post(im, b, c, ide=SlowCard(fast, False))
    check('CH-DSKe[%s] only the RAM setting changed: the check does not read the disk' % b, m.there and not rd0(m) and c[0x34] == 0x20 ^ GOOD, show(m))


def t_key(b, im):
    c = cm(0x04, 0x20, sh=0x80) if b == '86box-neat' else cm(sh=0x80)
    s = c[0x34]
    m = post(im, b, c, ins=True)
    check('CH-KEYa[%s] INS held: ROM, the chip\'s own values, a line; the settings are still in the CMOS' % b,
          m.there and m.st[2][0] and 'INS:' in m.text and c[0x3A] & 0x80 and (b != '86box-neat' or DEF(m.disk) and (c[0x34], c[0x36], c[0x37]) == (s, 4, 0x20)), show(m))
    m = post(im, b, c)
    check('CH-KEYb[%s] not held: they are used' % b, m.there and m.st[2][1] and 'INS:' not in m.text, show(m))


def t_setup(b, im):
    nav = SetupNav(b)
    labs = [l.strip() for l, _ in nav.labels('Chipset')]
    want = 9 if b == '86box-neat' else 5
    check('CH-SETUPa[%s] the page has its rows' % b, len(labs) == want, str(labs))
    c = cm()
    m, out = TS.run(im[0], im[1], c, nav.keys('System BIOS in shadow RAM') + [TS.RT] + TS.SAVE)
    check('CH-SETUPb[%s] shadow RAM switched on and saved' % b, out == 'save-reset' and c[0x3A] & 0xC0 == 0x80 and c[0x35] == 0 and sums_ok(c), '%s 3Ah=%02X' % (out, c[0x3A]))
    if b != '86box-neat': return
    c = cm()
    m, out = TS.run(im[0], im[1], c, nav.keys('Wait states: RAM') + [TS.RT] + TS.SAVE)
    check('CH-SETUPc[%s] RAM 0 wait states: 37h bit 5, a new trial' % b, out == 'save-reset' and (c[0x36], c[0x37], c[0x34]) == (0, 0x20, 0x20 ^ NEW), '%s %02X %02X %02X' % (out, c[0x36], c[0x37], c[0x34]))
    c = cm(0, 0x20, k=GOOD)
    m, out = TS.run(im[0], im[1], c, TS.SAVE)
    check('CH-SETUPd[%s] saved without a change: no new trial' % b, out == 'save-reset' and c[0x34] == 0x20 ^ GOOD, '%s 34h=%02X' % (out, c[0x34]))
    c = cm(0, 0x20, k=GOOD)
    m, out = TS.run(im[0], im[1], c, nav.keys('Card bus speed') + [TS.RT] + TS.SAVE)
    check('CH-SETUPe[%s] another one changed: a new trial of both' % b, (c[0x36], c[0x37], c[0x34]) == (1, 0x20, 0x21 ^ NEW), '%s %02X %02X %02X' % (out, c[0x36], c[0x37], c[0x34]))
    c = cm(0, 0x20, k=GOOD)
    m, out = TS.run(im[0], im[1], c, TS.ASK + [0x1579] + TS.SAVE)
    check('CH-SETUPf[%s] Load defaults and save: Auto, and the next start still knows that the registers need their own values' % b, (c[0x36], c[0x37]) == (0, 0) and c[0x34] != 0, '%s %02X %02X %02X' % (out, c[0x36], c[0x37], c[0x34]))


if __name__ == '__main__':
    for b in BOARDS:
        im = None
        for tid, fn in (('CH-OFF', t_off), ('CH-SH', t_sh), ('CH-TM', t_tm), ('CH-DSK', t_dsk), ('CH-KEY', t_key), ('CH-SETUP', t_setup)):
            if WANT and tid not in WANT: continue
            try:
                im = im or build(DEFS, board=b)
                fn(b, im)
            except Exception:                                      # a test that crashed did not run: never a pass
                say('COULD-NOT-RUN', '%s[%s]' % (tid, b), 'exception: ' + ' / '.join(traceback.format_exc().strip().splitlines()[-3:]))
    print('RESULT test_chipset095: %(PASS)d PASS, %(FAIL)d FAIL, %(COULD-NOT-RUN)d COULD-NOT-RUN' % T)
    sys.exit(1 if T['FAIL'] else 2 if T['COULD-NOT-RUN'] or not T['PASS'] else 0)
