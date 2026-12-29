# SPDX-License-Identifier: MIT
"""F-5170-EXTHOLD / F-5170-RSTA20 (2026-12-28): the first megabyte above 1 MB on a board that has no RAM there, or only some (ibm5170: a 5170 with no memory
card), and the CPU reset that Setup's save takes with A20 closed.
    python tests/test_m21_extbus.py [-D...]      exit 0 all PASS, 1 a FAIL (or a RED not caught), 2 COULD-NOT-RUN only

Evidence kind of every row: INJECTED FAULT in the CPU model (tests/m20fault.py on Unicorn).  NOT 86Box, NOT a 5170: nobody has measured what a 5170's data bus
reads where no card answers.  The bus modelled here keeps the last word that memory traffic put on it, the same worst case as tests/test_m20_floor.py H1 uses
below 640 KB.  Two forms: 'rw' (reads and writes both leave their word) and 'w' (writes only).  Instruction fetches do not disturb it in the model; on a 286
they usually would.  86Box reads FFh there (row C), so it cannot show any of this.

ROWS
  G0  the board builds M19_BASEMEM (else COULD-NOT-RUN)
  C   control, bus reads FFh:           512 KB, no card: 0 KB extended, no FEh, "A20 gate: keyboard controller ok"
  A   bus keeps its last word (rw, w):  the same machine, the same result
  B   the same buses, a 512 KB card at 1 MB: exactly 512 KB extended, no FEh
  S   control: an A20 gate that really never opens is still reported (FEh, "WILL NOT OPEN"), whatever the bus does
  T   cpu_reset_post (what Setup's save jumps to) called with A20 closed: the gate is open when the reset is asked for, so the first fetch is at FFFFF0h
      and not at EFFFF0h, where no record says a 5170 has ROM; and POST closes the gate again on the way up
  R1  RED -DM19_NO_EXTHOLD: rows A and B fail (FEh and "WILL NOT OPEN" on a good gate; about 15 MB counted that is not there)
  R2  RED -DM19_NO_RSTA20: row T fails (reset with A20 closed)
"""
import sys, os, collections, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
os.chdir(ROOT)
sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'tools')]
os.environ.pop('ATLAS_NASM_DEFS', None)
from m20fault import *
from priv import m19_basemem

defs = tuple(a for a in sys.argv[1:] if a.startswith('-D'))
BOARD = 'ibm5170'
NO_HOLD, NO_RST = '-DM19_NO_EXTHOLD', '-DM19_NO_RSTA20'
tally = collections.Counter()


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('%s %s | %s' % ('PASS' if ok else 'FAIL', name, str(msg)[:600]), flush=True)


class Bus(FM):
    """base_kb of base RAM and ext_kb at 1 MB; everything else below FE0000h has no RAM. bus: 'ff', 'rw' or 'w' (see the module text)."""
    def __init__(self, img, syms, base_kb, ext_kb, bus):
        super().__init__(img, syms, cmos_valid(base_kb), base_kb, 'open')
        self.mode, self.ext_end, self.pulses = bus, 0x100000 + ext_kb * 1024, []
        uc = self.uc
        uc.mem_map(0x100000, 0xF00000)
        uc.mem_write(0xFF0000, img)
        # the stack and the option ROM's return frame are left out of the read hook: Unicorn 2.1.4 mishandles RETF under a read hook on its stack
        for a, b in ((0, 0x2FF), (0x500, 0x7FF), (0x10000, self.size - 1), (0x100000, 0xFFFFFF)):
            uc.hook_add(UC_HOOK_MEM_READ, self._rd, None, a, b)
        uc.hook_add(UC_HOOK_MEM_WRITE, self._wr, None, 0, 0xFFFFFF)

    def _put(self, a, size, v):
        if size >= 2:
            self.bus = v & 0xFFFF
        else:
            self.bus = self.bus & 0xFF | (v & 0xFF) << 8 if a & 1 else self.bus & 0xFF00 | v & 0xFF

    def _wr(self, uc, access, a, size, v, ud):
        if a >= 0x100000 and not self.a20:
            uc.mem_write(a - 0x100000, (v & 0xFFFF).to_bytes(2, 'little')[:size])
        self._put(a, size, v)
        return True

    def _rd(self, uc, access, a, size, v, ud):
        if a >= 0x100000 and not self.a20:
            uc.mem_write(a, bytes(uc.mem_read(a - 0x100000, size)))
        elif self.ext_end <= a < 0xFF0000:
            w = 0xFFFF if self.mode == 'ff' else self.bus
            uc.mem_write(a, w.to_bytes(2, 'little')[a & 1 if size == 1 else 0:][:size])
        if self.mode == 'rw':
            self._put(a, size, int.from_bytes(uc.mem_read(a, size), 'little'))

    def _out(self, uc, port, size, val, ud):
        if port == 0x64 and val & 255 == 0xFE:
            self.pulses.append(self.a20)
        return super()._out(uc, port, size, val, ud)


def post(b, ext_kb, bus, shut=False, limit=80_000_000):
    m = Bus(*b, 512, ext_kb, bus)
    if shut:
        m.a20_mode = 'shut'                      # every A20 command is taken and the gate stays closed
    com, a = bytearray(), 0xF0000 + b[1]['post_mirror']       # every character POST prints, as COM1 gets it: since 0.94 the A20 line is not on the screen
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, *_: com.append(uc.reg_read(UC_X86_REG_AX) & 255), None, a, a)
    r = go(m, b[1], max_insn=limit)
    t = ' '.join((m.text() + ' ' + com.decode('latin1')).split())
    ext = m.cmos[0x30] | m.cmos[0x31] << 8
    r.update(ext=ext, fe='FE' in r['p80'], ok='A20 gate: keyboard controller ok' in t, wont='WILL NOT OPEN' in t)
    return m, r


def say(r): return 'booted=%s extended=%d KB FEh=%s ok line=%s "WILL NOT OPEN"=%s end=%s %s' % (r['booted'], r['ext'], r['fe'], r['ok'], r['wont'], r['end'], r['err'] or '')
def right(r, ext): return r['booted'] and r['ext'] == ext and not r['fe'] and r['ok'] and not r['wont']


def reset_row(b):
    m, r = post(b, 0, 'ff')
    if not r['booted']:
        return None, 'POST did not finish: ' + say(r)
    n = len(m.pulses)
    m.a20, m.reset_req = False, False
    m.call('cpu_reset_post', max_insn=5_000_000)
    got = m.pulses[n:]
    r2 = go(m, b[1])
    return got[:1] == [True] and r2['booted'] and not m.a20, 'A20 at the reset: %s; POST after it booted=%s, A20 at the end %s' % (got, r2['booted'], m.a20)


def main():
    b = build(defs, board=BOARD)
    if not m19_basemem(BOARD):
        print('COULD-NOT-RUN G0 %s does not build M19_BASEMEM' % BOARD); return 2
    check('G0 %s builds M19_BASEMEM' % BOARD, True)
    _, r = post(b, 0, 'ff'); check('C  no card, bus reads FFh', right(r, 0), say(r))
    for bus in ('rw', 'w'):
        _, r = post(b, 0, bus); check('A  no card, bus keeps its last word (%s)' % bus, right(r, 0), say(r))
        _, r = post(b, 512, bus); check('B  512 KB card, bus keeps its last word above it (%s)' % bus, right(r, 512), say(r))
    for bus in ('ff', 'rw', 'w'):
        _, r = post(b, 0, bus, shut=True)
        check('S  a gate that never opens is reported (%s)' % bus, r['booted'] and r['fe'] and r['wont'] and r['ext'] == 0, say(r))
    ok, why = reset_row(b); check('T  Setup\'s save resets the CPU with A20 open', ok, why)
    if defs:
        return 1 if tally['FAIL'] else 0
    red = build((NO_HOLD,), board=BOARD)
    _, r = post(red, 0, 'rw'); check('RED R1 A(rw)', r['booted'] and r['fe'] and r['wont'], say(r))
    _, r = post(red, 512, 'rw', limit=15_000_000); check('RED R1 B(rw)', r['ext'] > 512, say(r))
    _, r = post(red, 0, 'w', limit=15_000_000); check('RED R1 A(w)', r['ext'] > 0, say(r))
    ok, why = reset_row(build((NO_RST,), board=BOARD)); check('RED R2 T', ok is False, why)
    return 1 if tally['FAIL'] else 0


if __name__ == '__main__':
    rc = main()
    print('tally: %s' % dict(tally))
    sys.exit(rc)
