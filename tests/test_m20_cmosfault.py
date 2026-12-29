# SPDX-License-Identifier: MIT
"""F-5170-HOMEDIRECT / F-5170-CMOSVFY (2026-12-21): a base-locate board (ibm5170) with good RAM must reach INT 19h and Setup whatever its CMOS does, the
private block must sit where the sized memory says, and neither POST nor Setup may suggest that settings were kept when a read-back shows they were not.
    python tests/test_m20_cmosfault.py [-D...]      exit 0 all PASS, 1 a FAIL (or a RED not caught), 2 COULD-NOT-RUN only

Evidence kind of every row: INJECTED FAULT in the CPU model (tests/m20fault.py: Unicorn, a modelled CMOS chip with injectable faults, ROM read-only).
NOT 86Box, NOT a 5170.  A modelled stuck bit says nothing about how a real MC146818 with a dead battery behaves; it says what this firmware does IF a cell
does not return what was written.

THE FAULT THIS WAS WRITTEN FOR.  POST wrote the code of the sized top into CMOS 3Bh bits 6-4 (top_put), read it BACK from CMOS (priv_home) and used the
read-back to find the private block.  A cell that returned another code (or 0) sent the locator to the wrong KB, the block was "not found", and a board
with good RAM halted with the RAM-SM message (checkpoint F7h).  Rows marked [was F7] are the cells that halted before the fix; the RED row R1 builds the
old read-back (-DBUG_M20_HOME_CMOS) and must fail them again.

THREE SITUATIONS, kept apart (they are different faults with different answers):
  (a) BLANK   CMOS holds nothing at power-on (all 00h, all FFh, or noise; the valid-RAM bit 0Dh.7 clear for the blank fills) but the chip works.
  (b) STUCK   a write does not read back: bits 4, 5, 6 of 3Bh stuck at 0 or at 1, one at a time and all three; register 3Bh taking no write; the whole
              chip taking no write; no chip answering at all (every read FFh, or 00h).
  (c) LOST    the chip works while powered and forgets between power cycles (no battery): boot, save in Setup, power off, CMOS blank again.

ROWS
  G0  the board builds M19_BASEMEM (else COULD-NOT-RUN: the suite is about the base-memory locator)
  C*  controls: healthy CMOS as an earlier boot left it, 256 / 512 / 640 KB: boots, block right, "valid" line, no CMOS-W line
  A*  (a) x 256 / 512 / 640 KB x fill: boots, block right, the checksum or RTC notice on screen, and the NEXT boot from the same chip says valid
  B*  (b) the matrix: 256 / 512 / 640 KB x CMOS before (valid, blank 00h, noise) x every fault: boots, block right, and the CMOS-W line (checkpoint DFh) is on
      screen exactly when a register in 10h-3Fh does not hold POST's last write to it, or 3Bh bits 6-4 are not the code of this board's top (decided by the
      model: last value written against the cell); and the Atlas range checksum is right for what the chip holds, so the next boot does not load defaults
  D*  dead chip (no write taken / floating FFh / reads 00h): the extended-memory probe is skipped instead of resetting for ever; boots with 0 KB extended
  L*  (c): Del, edit, F10 save, restart with working CMOS: the edit is in CMOS, the restart says valid, three more cold starts keep it; then power off
      with no battery: the next boot says so (checksum / RTC line) and still boots.  Discard (Esc) writes nothing.  F10 at the Del prompt opens the boot menu.
  V*  a save that does not hold (floppy type register 10h stuck): Setup does NOT restart silently: the "NOT saved" text is on screen and the machine waits
      for a key; after the key it restarts and POST shows the CMOS-W line
  V3  the centre case under the original fault (3Bh bits 6-4 stuck, the rest of the chip working, blank at power-on, no disk): Del, edit, F10 Save, restart:
      the edit is kept and the next cold start says valid
  M*  real bad RAM is still found while CMOS misbehaves: a failing cell inside base memory still halts with the RAM test's fatal code; a board whose 256 KB
      are not all there still halts before any CMOS write
  R*  RED, only without -D: each fix compiled out must fail its rows (BUG_M20_HOME_CMOS, BUG_M20_VFY_BLIND, BUG_M20_SAVE_BLIND, BUG_M20_PROBE_NOCHK,
      BUG_M20_TOPPUT_BLIND)
For every B row the line records: reported conventional size (40:13), the KB holding the block header, the RAM top, the RAM home byte.
"""
import sys, os, collections, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
os.chdir(ROOT)
sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'tools')]
os.environ.pop('ATLAS_NASM_DEFS', None)
from m20fault import *
from priv import m19_basemem
from setupnav import SetupNav
import mkhelp

defs = tuple(a for a in sys.argv[1:] if a.startswith('-D'))
BOARD = os.environ.get('M20_BOARD', 'ibm5170')
SIZES = (256, 512, 640)
tally = collections.Counter()


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('%s %s | %s' % ('PASS' if ok else 'FAIL', name, str(msg)[:900]), flush=True)


def ctext(img, syms, name):
    """the text of message `name` as the image holds it (up to CR or NUL), or None when the image has no such message"""
    if name not in syms:
        return None
    a = syms[name]
    e = a
    while img[e] not in (0, 13):
        e += 1
    return mkhelp.expand(bytes(img[a:e])).decode('latin1')      # Setup's texts are packed


def st(bits, one):
    return lambda m: m.stuck_cmos(0x3B, set=bits if one else 0, clr=0 if one else bits)


BITFAULTS = [('bit 4 stuck 0', (st(0x10, 0),)), ('bit 5 stuck 0', (st(0x20, 0),)), ('bit 6 stuck 0', (st(0x40, 0),)), ('bits 6-4 stuck 0', (st(0x70, 0),)),
             ('bit 4 stuck 1', (st(0x10, 1),)), ('bit 5 stuck 1', (st(0x20, 1),)), ('bit 6 stuck 1', (st(0x40, 1),)), ('bits 6-4 stuck 1', (st(0x70, 1),)),
             ('3Bh takes no write', (lambda m: setattr(m, 'c_drop', {0x3B}),))]
CHIPFAULTS = [('chip takes no write', (lambda m: setattr(m, 'c_drop', True),)), ('no chip: reads FFh', (lambda m: setattr(m, 'c_float', 0xFF),)),
              ('no chip: reads 00h', (lambda m: setattr(m, 'c_float', 0x00),))]
NO10 = (lambda m: setattr(m, 'c_drop', {0x10}),)
BEFORE = [('valid', lambda top: cmos_valid(top)), ('blank 00h', lambda top: cmos_blank(0x00)), ('noise', lambda top: cmos_junk(3))]


def not_held(m):
    """registers 10h-3Fh whose cell does not hold the last value the firmware wrote to it (a floating chip: does not READ as it)"""
    last = {}
    for k, r, v in m.cmos_io:
        if k == 'w':
            last[r] = v
    seen = (lambda r: m.c_float) if m.c_float is not None else (lambda r: m.cmos[r])
    bad = set(r for r, v in last.items() if 0x10 <= r <= 0x3F and seen(r) != v)
    if (seen(0x3B) & 0x70) != ((m.base_kb - 192) // 64) << 4:      # the code POST's top_put sent this boot is not what the chip gives back
        bad.add(0x3B)
    return sorted(bad)


def boot_row(tag, img, syms, top, cmos, faults, what, T, expect_warn=None, extra=None):
    m, r = run(img, syms, top, cmos, faults=faults)
    okb, btxt = block_ok(m, r, top)
    scr = m.text()
    nh = not_held(m)
    warn = T['nv'] is not None and T['nv'] in scr
    want_warn = bool(nh) if expect_warn is None else expect_warn
    code_df = 'DF' in r['p80']
    ok = r['booted'] and okb and warn == want_warn and code_df == want_warn and not m.rom_writes and 'F7' not in r['p80'] and 'F6' not in r['p80']
    if extra:
        e_ok, e_txt = extra(m, r, scr)
        ok = ok and e_ok
    else:
        e_txt = ''
    check('%s %d KB, %s: reaches INT 19h; reported %d KB; block in the last KB of RAM, nothing else there; CMOS-W line %s' % (tag, top, what, top - 1, 'shown' if want_warn else 'not shown'), ok,
          'end %s err %s %s | not held %s | CMOS-W on screen %s, DFh %s | 3Bh=%02X | last checkpoints %s | ROM writes %d %s'
          % (r['end'], r['err'], btxt, ['%02X' % x for x in nh], warn, code_df, r['c3b'], ' '.join(r['p80'][-3:]), len(m.rom_writes), e_txt))
    return m, r, ok


# ---- Setup through the real POST: the Del prompt takes a key from the BDA ring, the modelled 8042 reset restarts POST
DEL, DN, RT, UP, ENT, ESC, F10 = 0x5300, 0x5000, 0x4D00, 0x4800, 0x1C0D, 0x011B, 0x4400
SAVE = [F10, UP, UP, ENT]          # the leave dialog: Up, Up reaches "Save changes and reboot" (tests/test_setup.py SAVE)
DISCARD = [ESC, UP, ENT]


class KM(FM):
    """FM that types: each time POST reaches the Del prompt (post_setup_hook) the next batch of keys is put into the BDA key ring"""
    def __init__(self, img, syms, cmos, base_kb, batches, **k):
        super().__init__(img, syms, cmos, base_kb, patch=('mon_window',), **k)
        self.batches = list(batches)
        self.prompts = 0
        a = 0xF0000 + syms['post_setup_hook']
        self.uc.hook_add(UC_HOOK_CODE, self._prompt, None, a, a)

    def keys(self, ks):
        uc = self.uc
        assert len(ks) <= 15
        for i, kk in enumerate(ks):
            uc.mem_write(0x41E + 2 * i, kk.to_bytes(2, 'little'))
        uc.mem_write(0x41A, (0x1E).to_bytes(2, 'little'))
        uc.mem_write(0x41C, (0x1E + 2 * len(ks)).to_bytes(2, 'little'))

    def _prompt(self, uc, addr, size, ud):
        self.prompts += 1
        if self.batches:
            self.keys(self.batches.pop(0))

    def cont(self, until, max_insn, max_resets=8):
        """go on from where the CPU stands (a key was typed), following 8042 reset pulses as boot() does"""
        uc = self.uc
        pc = (uc.reg_read(UC_X86_REG_CS) << 4) + uc.reg_read(UC_X86_REG_EIP)
        n = 0
        while True:
            self.reset_req = False
            uc.emu_start(pc, until, 0, max_insn)
            if not self.reset_req or n >= max_resets:
                break
            n += 1
            self.reset(); pc = 0xFFFF0
        return uc.reg_read(UC_X86_REG_CS), uc.reg_read(UC_X86_REG_EIP)


def keyrun(img, syms, top, cmos, batches, faults=(), max_insn=120_000_000):
    m = KM(img, syms, cmos, top, batches)
    for f in faults:
        f(m)
    r = go(m, syms, max_insn=max_insn, max_resets=10)
    return m, r


def main():
    if not m19_basemem(BOARD, defs):
        print('COULD-NOT-RUN G0 board %s (defs %s) does not build M19_BASEMEM: there is no base-memory locator to test. Not a pass.' % (BOARD, defs or 'none'))
        return 2
    img, syms = build(defs, board=BOARD)
    T = dict(nv=ctext(img, syms, 's_cmos_nv'), ns=ctext(img, syms, 's_cmos_ns'), ok=ctext(img, syms, 's_cmos_ok'), bad=ctext(img, syms, 's_cmos_bad'),
             rtc=ctext(img, syms, 's_rtc_bad'))
    print('INFO board %s defs %s; evidence kind INJECTED FAULT (CPU model); messages read from the image: CMOS-W %r, save %r' % (BOARD, defs or 'none', T['nv'], T['ns']))
    check('G0 %s builds M19_BASEMEM and the image carries the CMOS read-back messages (s_cmos_nv, s_cmos_ns) and cmos_vfy' % BOARD,
          T['nv'] is not None and T['ns'] is not None and 'cmos_vfy' in syms, 'present: %s' % sorted(n for n in ('s_cmos_nv', 's_cmos_ns', 'cmos_vfy', 'base_floor') if n in syms))

    # ---------------------------------------------------------------- C: controls
    for top in SIZES:
        boot_row('C1', img, syms, top, cmos_valid(top), (), 'healthy CMOS left by an earlier boot (control)', T,
                 extra=lambda m, r, scr: (T['ok'] in scr and r['c1516'] == top - 1 and (r['c3b'] >> 4) & 7 == (top - 192) // 64, 'valid line %s, CMOS 15h/16h=%d' % (T['ok'] in scr, r['c1516'])))

    # ---------------------------------------------------------------- A: blank at power-on, working chip
    for top in SIZES:
        for nm, mk in (('all 00h, VRT clear', lambda: cmos_blank(0x00)), ('all FFh, VRT clear', lambda: cmos_blank(0xFF)), ('noise, VRT set', lambda: cmos_junk(3))):
            c = mk()
            m, r, ok = boot_row('A1', img, syms, top, c, (), '(a) CMOS blank at power-on (%s), chip working' % nm, T,
                                extra=lambda m, r, scr: ((T['bad'] in scr or T['rtc'] in scr) and T['ok'] not in scr and sums_ok(m.cmos),
                                                         'notice on screen %s, sums valid after POST %s' % (T['bad'] in scr or T['rtc'] in scr, sums_ok(m.cmos))))
            boot_row('A2', img, syms, top, m.cmos, (), '(a) the next cold start from that chip (%s before)' % nm, T,
                     extra=lambda m, r, scr: (T['ok'] in scr and T['bad'] not in scr and T['rtc'] not in scr, 'valid line %s' % (T['ok'] in scr)))

    # ---------------------------------------------------------------- B: a write that does not read back, 3Bh
    for top in SIZES:
        for bn, bmk in BEFORE:
            for fn, fl in BITFAULTS:
                m, r, ok = boot_row('B1', img, syms, top, bmk(top), fl, '(b) CMOS %s before, 3Bh %s' % (bn, fn), T,
                                    extra=lambda m, r, scr, lim=(bn == 'noise' and 'no write' in fn): (sums_ok(m.cmos) != lim, 'both checksums right for what the chip holds: %s%s'
                                                                  % (sums_ok(m.cmos), ' (KNOWN LIMIT: 3Bh holds noise in its other bits and takes no write, so no sum can be made to fit; defaults every boot, CMOS-W shown)' if lim else '')))
                if bn == 'valid':
                    boot_row('B2', img, syms, top, m.cmos, fl, '(b) the next cold start, the same fault (3Bh %s): settings are still valid, no defaults loaded' % fn, T,
                             extra=lambda m, r, scr: (T['ok'] in scr and T['bad'] not in scr, 'valid line %s, checksum-failed line %s' % (T['ok'] in scr, T['bad'] in scr)))

        boot_row('B3', img, syms, top, cmos_blank(0x00), NO10, '(b) CMOS blank before, register 10h (floppy types) takes no write', T, expect_warn=True)

    # ---------------------------------------------------------------- D: the whole chip
    for top in SIZES:
        for bn, bmk in BEFORE[:2]:
            for fn, fl in CHIPFAULTS:
                boot_row('D1', img, syms, top, bmk(top), fl, '(b) CMOS %s before, %s' % (bn, fn), T, expect_warn=True,
                         extra=lambda m, r, scr: (m.resets <= 2, 'CPU resets %d (the probe is skipped: no reset loop)' % m.resets))

    # ---------------------------------------------------------------- L: Setup with a working chip, then power lost
    for top in SIZES:
        c = cmos_blank(0x00)
        m, r = keyrun(img, syms, top, c, [[DEL] + SetupNav().keys('Floppy A: drive type') + [RT] + SAVE])
        scr = m.text()
        wrote10 = [v for k, rg, v in m.cmos_io if k == 'w' and rg == 0x10]
        okb, btxt = block_ok(m, r, top)
        saved = bool(wrote10) and c[0x10] == wrote10[-1] and len(set(wrote10)) > 1
        check('L1 %d KB, (a) blank CMOS, working chip, no disk: Del at the prompt, floppy A changed, F10 Save: Setup restarts the machine, the second POST says valid and reaches INT 19h; '
              'CMOS 10h holds the edit, both checksums right' % top,
              r['booted'] and okb and saved and sums_ok(c) and m.resets == 4 and m.prompts == 2 and T['ok'] in scr and T['ns'] not in scr and T['nv'] not in scr,
              'end %s err %s %s | 10h writes %s now %02X | prompts %d resets %d | valid line %s | sums %s' % (r['end'], r['err'], btxt, ['%02X' % v for v in wrote10], c[0x10], m.prompts, m.resets, T['ok'] in scr, sums_ok(c)))
        keep = bytes(c[0x10:0x40])
        good = True; why = []
        for i in range(3):
            m2, r2 = run(img, syms, top, c)
            s2 = m2.text()
            g = r2['booted'] and block_ok(m2, r2, top)[0] and bytes(c[0x10:0x40]) == keep and T['ok'] in s2
            good &= g; why.append('%s/%s' % (r2['end'], T['ok'] in s2))
        check('L2 %d KB: three more cold starts (fresh machines, the same chip): each reaches INT 19h, says valid, CMOS 10h-3Fh unchanged' % top, good, why)
        # power off with no battery: everything gone
        for i in range(0x0E, 0x80): c[i] = 0
        c[0x0D] &= 0x7F
        m3, r3, ok3 = boot_row('L3', img, syms, top, c, (), '(c) the saved settings lost between power cycles (chip blank again)', T,
                               extra=lambda m, r, scr: ((T['bad'] in scr or T['rtc'] in scr) and T['ok'] not in scr, 'notice on screen %s' % (T['bad'] in scr or T['rtc'] in scr)))
        # discard
        c = cmos_valid(top); before = bytes(c[0x0E:0x40])
        m, r = keyrun(img, syms, top, c, [[DEL] + SetupNav().keys('Floppy A: drive type') + [RT] + DISCARD])
        setup_w = [x for x in m.cmos_io if x[0] == 'w' and x[1] == 0x10]
        check('L4 %d KB: Del, the same edit, Esc and "Exit discarding changes": POST goes on to INT 19h in the same run (no restart) and CMOS 10h is as before' % top,
              r['booted'] and m.prompts == 1 and m.resets == 2 and c[0x10] == before[2], 'end %s err %s prompts %d resets %d 10h=%02X (before %02X)' % (r['end'], r['err'], m.prompts, m.resets, c[0x10], before[2]))
        # the F10 boot menu at the prompt
        c = cmos_valid(top)
        m, r = keyrun(img, syms, top, c, [[F10, ESC]])
        scr = m.text()
        bm = ctext(img, {'x': syms['s_bmt'] + 2}, 'x') if 's_bmt' in syms else None      # the title text after its leading CR LF
        c0 = cmos_valid(top)
        run(img, syms, top, c0)
        check('L5 %d KB: F10 at the Del prompt opens the boot menu (its title is on screen), Esc takes the normal order: INT 19h reached in the same POST, CMOS 10h-3Fh as a boot without the key leaves it' % top,
              r['booted'] and bool(bm) and bm in scr and m.resets == 2 and bytes(c[0x10:0x40]) == bytes(c0[0x10:0x40]),
              'end %s err %s title %r on screen %s resets %d CMOS same %s' % (r['end'], r['err'], bm, bool(bm) and bm in scr, m.resets, bytes(c[0x10:0x40]) == bytes(c0[0x10:0x40])))

    # ---------------------------------------------------------------- V: a save that does not hold
    for top in SIZES:
        c = cmos_valid(top)
        old10 = c[0x10]
        m = KM(img, syms, c, top, [[DEL] + SetupNav().keys('Floppy A: drive type') + [RT] + SAVE])
        m.c_drop = {0x10}                               # the floppy-type register takes no write: the edit cannot be kept
        r = go(m, syms, max_insn=40_000_000, max_resets=10)
        scr = m.text()
        waited = (not r['booted']) and m.resets == 2 and r['err'] is None            # still in the first POST (power-on + the probe's own reset): no restart happened
        said = T['ns'] is not None and T['ns'] in scr
        check('V1 %d KB: F10 Save when CMOS 10h does not take the write: Setup does NOT restart on its own; the NOT-saved text is on screen and the machine waits for a key' % top,
              waited and said, 'end %s err %s resets %d prompts %d | NOT-saved text on screen %s | 10h=%02X (was %02X)' % (r['end'], r['err'], m.resets, m.prompts, said, c[0x10], old10))
        m.keys([ENT])
        try:
            m.cont(0xF0000 + syms['int19'], 120_000_000)
            err = None
        except Exception as e:
            err = repr(e)[:100]
        cs, ip = m.uc.reg_read(UC_X86_REG_CS), m.uc.reg_read(UC_X86_REG_EIP)
        scr = m.text()
        at19 = (cs << 4) + ip == 0xF0000 + syms['int19']
        check('V2 %d KB: after the key the machine restarts; that POST shows the CMOS-W line and still reaches INT 19h with the old floppy type in CMOS' % top,
              err is None and at19 and m.resets == 4 and T['nv'] is not None and T['nv'] in scr and c[0x10] == old10,
              'end %04X:%04X err %s resets %d CMOS-W %s 10h=%02X' % (cs, ip, err, m.resets, T['nv'] is not None and T['nv'] in scr, c[0x10]))

    # the centre case under the original fault: the locator bits do not hold, everything else does
    for top in SIZES:
        for fn, fl in (BITFAULTS[3], BITFAULTS[7]):
            c = cmos_blank(0x00)
            m = KM(img, syms, c, top, [[DEL] + SetupNav().keys('Floppy A: drive type') + [RT] + SAVE])
            for f in fl:
                f(m)
            r = go(m, syms, max_insn=120_000_000, max_resets=10)
            scr = m.text()
            wrote10 = [v for k, rg, v in m.cmos_io if k == 'w' and rg == 0x10]
            okb, btxt = block_ok(m, r, top)
            kept = len(set(wrote10)) > 1 and c[0x10] == wrote10[-1]
            m2, r2 = run(img, syms, top, c, faults=fl)
            s2 = m2.text()
            check('V3 %d KB, blank CMOS, 3Bh %s, no disk: Del, floppy A changed, F10 Save: no NOT-saved text (the edit did read back), the machine restarts and reaches INT 19h; '
                  'CMOS 10h holds the edit; the next cold start says valid and keeps it' % (top, fn),
                  r['booted'] and okb and kept and m.prompts == 2 and m.resets == 4 and T['ns'] not in scr and sums_ok(c)
                  and r2['booted'] and block_ok(m2, r2, top)[0] and T['ok'] in s2 and c[0x10] == wrote10[-1],
                  'end %s err %s %s | 10h writes %s now %02X | prompts %d resets %d | next boot: end %s valid line %s CMOS-W line %s'
                  % (r['end'], r['err'], btxt, ['%02X' % v for v in wrote10], c[0x10], m.prompts, m.resets, r2['end'], T['ok'] in s2, T['nv'] in s2))

    # ---------------------------------------------------------------- M: real bad RAM is still found with a faulty CMOS
    for top in (512, 640):
        for fn, fl in (('3Bh bits 6-4 stuck 0', (st(0x70, 0),)), ('3Bh bit 5 stuck 1', (st(0x20, 1),))):
            bad = 0x20186                                # the cell tests/test_b3.py uses: inside the Quick sample of the RAM test, not at a KB start
            m, r = run(img, syms, top, cmos_valid(top), faults=fl + (lambda mm: mm.stuck(bad, clr=0x0080),))
            check('M1 %d KB, CMOS %s, a stuck data bit at %05Xh: the RAM test still halts (a fatal RAM checkpoint F0h-F5h last), INT 19h not reached' % (top, fn, bad),
                  r['fatal'] and r['p80'][-1:] and r['p80'][-1] in ('F0', 'F1', 'F2', 'F3', 'F4', 'F5') and r['err'] is None, 'end %s err %s hit %s checkpoints %s' % (r['end'], r['err'], r['hit'], ' '.join(r['p80'][-4:])))
    for kb, kind in ((192, 'open'), (128, 'alias')):
        for fn, fl in (('3Bh bits 6-4 stuck 1 (reads back as a 640 KB top)', (st(0x70, 1),)),):
            c = cmos_valid(640)
            m, r = run(img, syms, kb, c, kind=kind, faults=fl)
            w = [(rg, v) for k, rg, v in m.cmos_io if k == 'w']
            check('M2 %d KB (%s), CMOS %s: halts with the RAM-LO checkpoint F6h as the last one, INT 19h not reached, no CMOS write at all, no block header anywhere' % (kb, kind, fn),
                  r['fatal'] and r['p80'][-1:] == ['F6'] and not w and not r['hdr'], 'end %s err %s checkpoints %s | CMOS writes %s | headers %s' % (r['end'], r['err'], ' '.join(r['p80']), w[:4], r['hdr']))

    # ---------------------------------------------------------------- R: each fix compiled out
    if not defs:
        i2, s2 = build(('-DBUG_M20_HOME_CMOS',), board=BOARD)
        halted = []; n = 0
        for top in SIZES:
            for fn, fl in BITFAULTS[:8]:
                n += 1
                m, r = run(i2, s2, top, cmos_valid(top), faults=fl)
                if r['fatal'] and 'F7' in r['p80']:
                    halted.append('%d/%s' % (top, fn))
        check('R1 RED -DBUG_M20_HOME_CMOS (the home read back from CMOS, as before the fix): good-RAM boards halt at F7h in some B cells (valid CMOS before, the eight bit faults x three sizes)',
              len(halted) >= 3 and len(halted) < n, '%d of %d cells halt [was F7]: %s' % (len(halted), n, ', '.join(halted)))
        i2, s2 = build(('-DBUG_M20_VFY_BLIND',), board=BOARD)
        m, r = run(i2, s2, 512, cmos_blank(0x00), faults=NO10)
        check('R2 RED -DBUG_M20_VFY_BLIND (the read-back compared with itself): the B3 cell at 512 KB: no CMOS-W line although 10h does not hold the write',
              r['booted'] and bool(not_held(m)) and T['nv'] not in m.text() and 'DF' not in r['p80'], 'not held %s CMOS-W %s' % (not_held(m), T['nv'] in m.text()))
        i2, s2 = build(('-DBUG_M20_SAVE_BLIND',), board=BOARD)
        c = cmos_valid(512)
        m = KM(i2, s2, c, 512, [[DEL] + SetupNav().keys('Floppy A: drive type') + [RT] + SAVE]); m.c_drop = {0x10}
        r = go(m, s2, max_insn=120_000_000, max_resets=10)
        check('R3 RED -DBUG_M20_SAVE_BLIND (the save restarts without the read-back): the same failed save restarts by itself (4 resets, INT 19h reached, no key asked for)',
              r['booted'] and m.resets == 4, 'end %s resets %d' % (r['end'], m.resets))
        i2, s2 = build(('-DBUG_M20_PROBE_NOCHK',), board=BOARD)
        m, r = run(i2, s2, 512, cmos_valid(512), faults=CHIPFAULTS[1][1], max_resets=6)
        check('R4 RED -DBUG_M20_PROBE_NOCHK (the probe trusts the shutdown byte): no chip answering: POST never gets past the extended-memory probe (reset after reset at checkpoint 04h)',
              not r['booted'] and m.resets > 5 and r['p80'][-1:] == ['04'], 'end %s resets %d last checkpoint %s' % (r['end'], m.resets, r['p80'][-1:]))
        i2, s2 = build(('-DBUG_M20_TOPPUT_BLIND',), board=BOARD)
        m, r = run(i2, s2, 512, cmos_valid(512), faults=(st(0x10, 0),))
        m2, r2 = run(i2, s2, 512, m.cmos, faults=(st(0x10, 0),))
        check('R5 RED -DBUG_M20_TOPPUT_BLIND (the range sum made for the value sent): 512 KB, 3Bh bit 4 stuck 0: the range sum is wrong for what the chip holds and the next boot loads the defaults',
              r['booted'] and r2['booted'] and T['bad'] in m2.text(), 'sums after boot 1 %s; boot 2 checksum-failed line %s' % (sums_ok(m.cmos), T['bad'] in m2.text()))
        build(defs, board=BOARD)                       # leave the board's build directory as the main build made it
    else:
        print('NOT-RUN R1-R4 (RED rows): only without -D. Not counted.')
    print('%d passed, %d failed, 0 could not run (board %s, defs %s)' % (tally['PASS'], tally['FAIL'], BOARD, defs or 'none'))
    return 1 if tally['FAIL'] else 0


if __name__ == '__main__':
    sys.exit(main())
