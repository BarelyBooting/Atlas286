# SPDX-License-Identifier: MIT
"""F-5170-FLOOR / F-5170-BUSHOLD (2026-12-21): a base-locate board (ibm5170) with fewer than 256 KB of base RAM must stop early, with its own checkpoint,
before anything unsafe; and memory that is not there must not be sized as memory.
    python tests/test_m20_floor.py [-D...]      exit 0 all PASS, 1 a FAIL (or a RED not caught), 2 COULD-NOT-RUN only

Evidence kind of every row: INJECTED FAULT in the CPU model (tests/m20fault.py: Unicorn; RAM absent, aliased or bus-held above a chosen size; ROM
read-only).  NOT 86Box, NOT a 5170.  No real 5170 or clone that decodes its base RAM modulo less than 256 KB, or that holds the bus above the top, is on record.

WHAT HAPPENED BEFORE (rows S*, on the -DBUG_M20_NO_FLOOR build, which is the POST of before): below 256 KB, POST ran the extended-memory probe (CMOS 30h,
31h and 0Fh written, protected mode, a CPU reset), built the IVT and BDA, filled the memory it had measured and scanned for option ROMs before it looked at
the size.  No private block is made that small, so every block access resolved to the 1 KB of zeros in ROM.  MEASURED here (S1): the option-ROM scan then
never runs the video ROM at C000h (it runs once at 256 KB), while the RAM-SM text is still written into B800h by the built-in INT 10h.  So a display adapter
that needs its own ROM run (EGA, VGA) stays dark and only checkpoint F7h and the beeps are left; an adapter that needs none (MDA, CGA) would show the text.
That fits the black screen the emulator lane reported, IF its machine had an EGA/VGA card: that part is theirs to confirm, not shown here.
NOT MEASURED: the serial mirror.  The model has no UART.  By reading only: the mirror's on-flag (SER_MIR) lives in the private block, so with no block
it reads 0 and nothing is sent to COM1.

ROWS
  G0  the board builds M19_BASEMEM (else COULD-NOT-RUN)
  S1  old POST, 128 KB open, ROM read-only: halts at F7h after the 0Ah checkpoint; every block access resolved to the ROM zero block; the video option ROM
      was never run (control: the same image at 256 KB runs it once)
  S2  the same run: before that halt CMOS was written (which registers), protected mode was entered and left by a CPU reset, and memory was filled
  F1  64 / 128 / 192 KB x open / alias / hold, and exactly 255 KB (the last KB open bus, or failing the probe): the checkpoints are exactly 01 02 03 F6,
      POST stops in post_fatal with the RAM-LO beep code, INT 19h is not reached
  F2  the same runs: not one CMOS write; no write to the ROM; every memory write before the halt is a probe word at a KB start, POST's stack, or the two
      words POST parks at 0:058A/058C; and every probed word holds again what it held (a warm start loses nothing)
  F4  STATED EXCEPTION to "no CMOS write": with 0Fh non-zero at reset (a chip with no battery reads FFh) the reset code writes 0Fh = 00h before the floor
      check. That is the shutdown-byte dispatch every board shares: it runs first on every CPU reset, before any RAM is touched, because a reset can be a
      return from protected mode with live memory, which must be recognised before POST probes anything; it consumes the code so that a later reset is not
      read as this one. The row shows it is the only CMOS write and that no setting register is touched
  F3  controls: 256, 512 and 640 KB open, and 256 / 512 KB decoded modulo their own size: INT 19h reached, reported top - 1, block in the last KB, no F6/F7
  H1  bus hold above the top (kind 'hold'), 256 and 512 KB: sized as 256 / 512 KB, boots, block in the last KB of real RAM
  P1  ALIAS128FIX cannot be told apart in the default build: at 64 / 128 / 192 KB aliased, the default image and the -DM19_NO_ALIAS128FIX image give the
      same checkpoints, the same (empty) CMOS write list and the same memory.  The floor stops POST before priv_create, so the guard is defensive
      hardening behind it.  tests/test_m19_alias128.py shows the guard working where it can be reached (the floor compiled out)
  R1  RED -DBUG_M20_NO_FLOOR: the F rows fail (F7h, CMOS written)
  R2  RED -DBUG_M20_NO_BUSDRIVE: the H rows fail (a held bus is sized as 640 KB; POST halts at RAM-SM after filling memory that is not there)
"""
import sys, os, collections, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
os.chdir(ROOT)
sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'tools')]
os.environ.pop('ATLAS_NASM_DEFS', None)
from m20fault import *
from priv import m19_basemem

defs = tuple(a for a in sys.argv[1:] if a.startswith('-D'))
BOARD = os.environ.get('M20_BOARD', 'ibm5170')
NO_FLOOR, NO_DRIVE, FIX_OFF = '-DBUG_M20_NO_FLOOR', '-DBUG_M20_NO_BUSDRIVE', '-DM19_NO_ALIAS128FIX'
tally = collections.Counter()


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('%s %s | %s' % ('PASS' if ok else 'FAIL', name, str(msg)[:900]), flush=True)


class WM(FM):
    """FM that records every RAM write below A0000h (guest address, size, CS:IP) and what the first word of every KB held before the run"""
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.w = []
        self.vrom = 0
        self.pds = set()
        self._rets = set()
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self._rec, None, 0, LOW - 1)
        self.uc.hook_add(UC_HOOK_CODE, self._vr, None, 0xC0003, 0xC0003)          # the entry of the video option ROM the harness installs (fake_vga)
        self._pd = 0xF0000 + self.syms['priv_ds']
        self.uc.hook_add(UC_HOOK_CODE, self._blk, None, 0xF0000, 0xFFFFF)

    def _rec(self, uc, access, addr, size, value, ud):
        self.w.append((addr, size, (uc.reg_read(UC_X86_REG_CS) << 4) + uc.reg_read(UC_X86_REG_EIP)))
        return True

    def _vr(self, uc, addr, size, ud):
        self.vrom += 1

    def _blk(self, uc, addr, size, ud):
        """the segment every priv_ds call returned (DS at its return address)"""
        if addr == self._pd:
            sp = (uc.reg_read(UC_X86_REG_SS) << 4) + uc.reg_read(UC_X86_REG_SP)
            self._rets.add(0xF0000 + int.from_bytes(uc.mem_read(sp, 2), 'little'))
        elif addr in self._rets:
            self.pds.add(uc.reg_read(UC_X86_REG_DS))

    def firsts(self):
        return {kb: bytes(self.uc.mem_read(kb * 1024, 2)) for kb in range(self.size // 1024) if kb not in self.model_kb}

    model_kb = ()          # KBs whose content the fault model itself rewrites (not the firmware)


def edge_open(m):
    """the KB at 255 KB reads FFh (open bus: Unicorn maps whole 4 KB pages, so the page is there and a read hook makes the KB read as nothing)"""
    def h(uc, access, a, size, value, ud):
        uc.mem_write(a, b'\xFF' * size)
    m.uc.hook_add(UC_HOOK_MEM_READ, h, None, 255 * 1024, 256 * 1024 - 1)
    m.model_kb = (255,)


def wrun(img, syms, kb, kind='open', faults=(), cmos=None, max_insn=80_000_000, **k):
    m = WM(img, syms, cmos if cmos is not None else cmos_valid(640), kb, kind, **k)
    for f in faults:
        f(m)
    before = m.firsts()
    r = go(m, syms, max_insn=max_insn, max_resets=8)
    return m, r, before


def beep_of(img, syms, code):
    t, e = syms['postcond_tab'], syms['postcond_end']
    for o in range(t, e, 12):
        if img[o] == code:
            return img[o + 2]
    return None


def floor_row(img, syms, kb, kind, faults, what, quiet=False):
    m, r, before = wrun(img, syms, kb, kind, faults)
    beep = beep_of(img, syms, 0xF6)
    f1 = r['fatal'] and r['p80'] == ['01', '02', '03', 'F6'] and beep is not None
    cw = [(rg, v) for k_, rg, v in m.cmos_io if k_ == 'w']
    ss_lo, ss_hi = 0x300, 0x400                       # POST's first stack, 0030:0100 down (src/core/post.asm .ramok)
    odd = [(a, sz, ip) for a, sz, ip in m.w if not (m.cell(a) % 1024 == 0 and sz == 2) and not ss_lo <= m.cell(a) < ss_hi and not 0x580 <= m.cell(a) < 0x590]
    after = m.firsts()
    moved = [kbn for kbn in before if before[kbn] != after[kbn]]
    f2 = not cw and not m.rom_writes and not odd and not moved and not r['hdr']
    if not quiet:
        check('F1 %s: checkpoints exactly 01 02 03 F6, POST stops in post_fatal (the image has an F6h row, beep code %s), INT 19h not reached' % (what, '%02Xh' % beep if beep is not None else 'MISSING'), f1,
              'end %s err %s hit %s checkpoints %s' % (r['end'], r['err'], r['hit'], ' '.join(r['p80'])))
        check('F2 %s: no CMOS write, no ROM write, only probe words / the stack 0030:0000-00FF / POST\'s parked words 0:0580-058F written (%d writes), every probed word as it was, no block header' % (what, len(m.w)), f2,
              'CMOS writes %s | ROM writes %d | other writes %s | KB firsts changed %s | headers %s' % (cw[:6], len(m.rom_writes), ['%05X/%d@%05X' % x for x in odd[:5]], moved[:6], r['hdr']))
    return f1, f2, m, r


SMALL = [(kb, kind, (), '%d KB %s' % (kb, {'open': 'open bus above', 'alias': 'decoded modulo its size', 'hold': 'bus held above'}[kind]))
         for kb in (64, 128, 192) for kind in ('open', 'alias', 'hold')]
SMALL += [(256, 'open', (edge_open,), '255 KB (256 KB whose last KB reads as open bus)'),
          (256, 'open', (lambda m: m.stuck(255 * 1024, set=1),), '255 KB (256 KB whose last KB fails the probe: bit 0 of 3FC00h stuck at 1)')]


def main():
    if not m19_basemem(BOARD, defs):
        print('COULD-NOT-RUN G0 board %s (defs %s) does not build M19_BASEMEM: no 256 KB floor to test. Not a pass.' % (BOARD, defs or 'none'))
        return 2
    img, syms = build(defs, board=BOARD)
    print('INFO board %s defs %s; evidence kind INJECTED FAULT (CPU model)' % (BOARD, defs or 'none'))
    check('G0 %s builds M19_BASEMEM and the image has the floor check (base_floor, or base_early on a packed board) and a postcond_tab row for F6h' % BOARD, ('base_floor' in syms or 'base_early' in syms) and beep_of(img, syms, 0xF6) is not None,
          'base_floor %s, base_early %s, F6 beeps %s' % ('base_floor' in syms, 'base_early' in syms, beep_of(img, syms, 0xF6)))

    # ---------------------------------------------------------------- S: what the old POST did below 256 KB
    io, so = build(defs + (NO_FLOOR,), board=BOARD)
    m, r, _ = wrun(io, so, 128, 'open')
    mc, rc, _ = wrun(io, so, 256, 'open', cmos=cmos_valid(256))
    nullseg = 0xF000 + (so['priv_null'] >> 4)
    small = ctext(io, so, 's_small')
    check('S1 old POST (%s), 128 KB open, ROM read-only: halts at F7h (after 0Ah); every block access resolved to the ROM zero block (%04Xh); the video option ROM was never run '
          '(control, the same image at 256 KB: run once, INT 19h reached)' % (NO_FLOOR, nullseg),
          r['fatal'] and r['p80'][-1:] == ['F7'] and '0A' in r['p80'] and m.pds == {nullseg} and m.vrom == 0 and rc['booted'] and mc.vrom == 1,
          'end %s err %s checkpoints %s | segments priv_ds returned %s | video ROM entries %d (control %d, control end %s) | halt text in B800h memory: %s'
          % (r['end'], r['err'], ' '.join(r['p80']), sorted('%04X' % x for x in m.pds), m.vrom, mc.vrom, rc['end'], small in m.text()))
    cw = sorted({rg for k_, rg, v in m.cmos_io if k_ == 'w'})
    big = len({a for a, sz, ip in m.w if a >= 0x1000})
    check('S2 the same run: before the halt CMOS was written, the CPU was reset once more (the extended-memory probe) and memory above 0:1000 was written (the fill)',
          bool(cw) and big > 1000 and m.resets == 2, 'CMOS registers written %s | %d distinct RAM addresses above 01000h written | CPU resets %d'
          % (['%02X' % x for x in cw], big, m.resets))

    # ---------------------------------------------------------------- F: the floor
    for kb, kind, fl, what in SMALL:
        floor_row(img, syms, kb, kind, fl, what)
    for kb, kind in ((256, 'open'), (512, 'open'), (640, 'open'), (256, 'alias'), (512, 'alias')):
        m, r = run(img, syms, kb, cmos_valid(kb), kind=kind)
        okb, btxt = block_ok(m, r, kb)
        check('F3 control %d KB %s: INT 19h reached, reported %d KB, block in the last KB, no F6/F7' % (kb, kind, kb - 1),
              r['booted'] and okb and 'F6' not in r['p80'] and 'F7' not in r['p80'], 'end %s err %s %s' % (r['end'], r['err'], btxt))

    # the one CMOS write that comes before the floor: the reset code consumes a non-zero shutdown byte (shared code, src/core/at.asm shut_dispatch)
    for kb in (64, 128):
        c = cmos_blank(0xFF)
        m, r, _ = wrun(img, syms, kb, 'open', cmos=c)
        cw = [(rg, v) for k_, rg, v in m.cmos_io if k_ == 'w']
        check('F4 %d KB open, CMOS all FFh at power-on (no battery; 0Fh = FFh reads as a shutdown code): the halt is still 01 02 03 F6, and the ONLY CMOS write is 0Fh = 00h '
              '(the reset code consuming the shutdown byte, before any RAM is used); nothing in 10h-3Fh is written' % kb,
              r['fatal'] and r['p80'][-1:] == ['F6'] and cw == [(0x0F, 0x00)], 'checkpoints %s | CMOS writes %s' % (' '.join(r['p80']), ['%02X=%02X' % x for x in cw]))

    # ---------------------------------------------------------------- H: bus hold above the top
    for kb in (256, 512):
        m, r = run(img, syms, kb, cmos_valid(kb), kind='hold')
        okb, btxt = block_ok(m, r, kb)
        check('H1 %d KB, the bus keeps the last written word above the top: sized as %d KB, INT 19h reached, block in the last KB of real RAM' % (kb, kb),
              r['booted'] and okb, 'end %s err %s %s checkpoints %s' % (r['end'], r['err'], btxt, ' '.join(r['p80'][-3:])))

    # ---------------------------------------------------------------- P: ALIAS128FIX behind the floor
    if FIX_OFF not in defs:
        ix, sx = build(defs + (FIX_OFF,), board=BOARD)
        same = True; why = []
        for kb in (64, 128, 192):
            a, ra, _ = wrun(img, syms, kb, 'alias')
            b, rb, _ = wrun(ix, sx, kb, 'alias')
            wa = [(x[0], x[1]) for x in a.w]; wb = [(x[0], x[1]) for x in b.w]
            eq = (ra['p80'] == rb['p80'] and [x for x in a.cmos_io if x[0] == 'w'] == [x for x in b.cmos_io if x[0] == 'w'] and wa == wb
                  and bytes(a.buf.raw) == bytes(b.buf.raw) and ra['fatal'] and rb['fatal'])
            same &= eq; why.append('%d KB: %s, checkpoints %s / %s, %d / %d RAM writes' % (kb, 'same' if eq else 'DIFFERENT', ' '.join(ra['p80']), ' '.join(rb['p80']), len(wa), len(wb)))
        check('P1 PROVISIONAL-MARKER: at 64 / 128 / 192 KB aliased the default image and the %s image cannot be told apart (same checkpoints, CMOS writes, RAM writes and memory): '
              'the floor stops POST before the guard' % FIX_OFF, same, '; '.join(why))

    # ---------------------------------------------------------------- R
    if not defs:
        bad = 0; n = 0
        for kb, kind, fl, what in SMALL:
            n += 1
            f1, f2, m, r = floor_row(io, so, kb, kind, fl, what, quiet=True)
            if not f1 and not f2:
                bad += 1
        check('R1 RED %s (no floor check): F1 and F2 both fail in every small-memory cell' % NO_FLOOR, bad == n, '%d of %d cells fail both' % (bad, n))
        i2, s2 = build((NO_DRIVE,), board=BOARD)
        res = []
        for kb in (256, 512):
            m, r = run(i2, s2, kb, cmos_valid(kb), kind='hold')
            res.append((kb, r['booted'], r['b413'], r['p80'][-1:]))
        check('R2 RED %s (the word read straight back): a held bus above 256 / 512 KB is taken for RAM; POST does not boot at the real size' % NO_DRIVE,
              all(not b for kb, b, s, p in res), ['%d KB: booted %s, 40:13=%d, last checkpoint %s' % x for x in res])
        build(defs, board=BOARD)
    else:
        print('NOT-RUN R1 R2 (RED rows): only without -D. Not counted.')
    print('%d passed, %d failed, 0 could not run (board %s, defs %s)' % (tally['PASS'], tally['FAIL'], BOARD, defs or 'none'))
    return 1 if tally['FAIL'] else 0


def ctext(img, syms, name):
    if name not in syms:
        return None
    a = syms[name]; e = a
    while img[e] not in (0, 13):
        e += 1
    return img[a:e].decode('latin1')


if __name__ == '__main__':
    sys.exit(main())
