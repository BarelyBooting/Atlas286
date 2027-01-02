# SPDX-License-Identifier: MIT
"""M9c2 under Unicorn: the probe boot-loop breaker. The extended-memory probe writes a magic + complement to 0000:0580 just before its 8042 reset;
the power-on guard (8042 system flag clear) accepts CMOS 0Fh = 0Ah ONLY together with that magic. Two 8042 models: one KEEPS the system flag across the
CPU reset (PB686 hoped-for behaviour), one DROPS it (the feared U2 case). POST entries are counted (Machine.resets, the first entry included).
Usage: python tests/test_m9c2.py [-DBUG_NO_PROBE_MAGIC | -DBUG_MAGIC_NOT_CLEARED]   M9C2_BOARD=86box-neat for the NEAT image (default pb686).
Logic only: a model of the 8042 flag and the UART, not a real 8042, not iron."""
import sys, os; sys.path.insert(0, 'tests')
from harness import *
from priv import P, PH
from screen import Screen, CLEAR, LOG, setup_any
defs = tuple(a for a in sys.argv[1:] if a.startswith('-D'))
board = os.environ.get('M9C2_BOARD', 'pb686')
img, syms = build(defs, board=board)
end = 0xF0000 + syms['post_setup_hook']
tally = {'PASS': 0, 'FAIL': 0}
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', msg)

class Uart:
    def __init__(self, base):
        self.base = base; self.tx = bytearray(); self.r = {1: 0, 2: 0, 3: 0, 4: 0, 7: 0}; self.dll = self.dlm = 0
class M(Machine):
    def __init__(self, *a, drop=False, sysflag=False, uart=None, **k):
        self.drop, self.uart = drop, uart
        super().__init__(*a, **k)
        if sysflag: self.kbc_status |= 4
    def reset(self):
        super().reset()
        if self.drop: self.kbc_status &= ~4          # the 8042 loses its system flag over the CPU reset
    def _in(self, uc, port, size, ud):
        u = self.uart
        if u and u.base <= port < u.base + 8:
            r = port - u.base
            if r == 0: return u.dll if u.r[3] & 0x80 else 0
            if r == 1: return u.dlm if u.r[3] & 0x80 else u.r[1]
            if r == 5: return 0x60
            if r == 6: return 0xB0
            return u.r.get(r, 0)
        return super()._in(uc, port, size, ud)
    def _out(self, uc, port, size, val, ud):
        u = self.uart
        if u and u.base <= port < u.base + 8:
            r = port - u.base; val &= 255
            if r == 0:
                if u.r[3] & 0x80: u.dll = val
                else: u.tx.append(val)
            elif r == 1 and u.r[3] & 0x80: u.dlm = val
            elif r in u.r: u.r[r] = val
            return
        super()._out(uc, port, size, val, ud)

MAGIC = [0x5C02, 0xA7A1, (~0x5C02) & 0xFFFF, (~0xA7A1) & 0xFFFF]
TRAP = 0x5000
def rd(m, a, n=2): return int.from_bytes(m.mem(a, n), 'little')
def wr(m, a, v, n=2): m.uc.mem_write(a, int(v).to_bytes(n, 'little'))
def screen(m): return Screen.read(m)      # (char, attr) cells, tests/screen.py
def boot(drop, sysflag=False, code=0, magic=None, until=end, trap=False):
    c = cmos_default(); c[0x0F] = code
    u = Uart(0x3F8)
    m = M(img, syms, c, ram_kb=4096, drop=drop, sysflag=sysflag, uart=u)
    m.add_card(0x3D4)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))      # no timer in the model
    if magic is not None:
        for i, v in enumerate(magic): wr(m, 0x580 + 2 * i, v)
    if trap:
        wr(m, 0x467, TRAP); wr(m, 0x469, 0); m.uc.mem_write(TRAP, b'\xEB\xFE')
    cs, ip = m.boot(until, max_insn=6_000_000, max_resets=6)
    m.at = (cs << 4) + ip
    m.u = u
    return m
B1S = 3     # B1 (RAM test): one extra CPU reset per 1 MB session of extended memory; the machine here has 3 MB, so POST is entered 2 + 3 times
HELD = (b'8042' if '-DM18_NO_KBCW' in defs else b'Keyboard controller') + b' system flag: held'      # D228 item 11: "keyboard controller" in the healthy-POST line
NOT = b'8042 system flag: NOT held (warm resumes for DOS programs will cold-boot)' if '-DM15_NO_UXP2' in defs else       b'8042 system flag: NOT held (286 programs that reset the CPU will reboot)'      # M15 UXP2 UX-P-02 (D98, CC-T): the text follows the switch
def magic_gone(m): return rd(m, 0x580, 8) == 0

# T: cold power-on, flag-DROPPING 8042: boots through the probe ONCE, says NOT held, no loop
m = boot(drop=True)
ext = m.cmos[0x30] | m.cmos[0x31] << 8
check('T1 drop-flag 8042: POST entered exactly twice (cold + probe resume), reaches the Setup hook, ext 3072 KB, CMOS 0Fh consumed',
      m.at == end and m.resets == 2 + B1S and ext == 3072 and m.cmos[0x0F] == 0, f'resets={m.resets} at={m.at:X} ext={ext} 0F={m.cmos[0x0F]:02X}')
check('T1b ...BDA 40:AF = 2, screen shows the "NOT held (...)" line and not the held line, COM1 mirror has the same line',
      rd(m, PH('SYSF_REC'), 1) == 2 and screen(m).has(NOT, LOG) and NOT in m.u.tx and HELD + b'\r' not in m.u.tx, f'AF={rd(m, PH('SYSF_REC'), 1)}')
check('T1c ...magic cleared after the resume', magic_gone(m), f'{rd(m, 0x580, 8):016X}')
# T: keep-flag 8042
m = boot(drop=False)
check('T2 keep-flag 8042: POST entered exactly twice, reaches the Setup hook, ext 3072 KB',
      m.at == end and m.resets == 2 + B1S and m.cmos[0x30] | m.cmos[0x31] << 8 == 3072, f'resets={m.resets} at={m.at:X}')
txt = screen(m)
check('T2b ...BDA 40:AF = 1, COM1 says "8042 system flag: held"; the screen (0.94) names only a fault, and does not',
      rd(m, PH('SYSF_REC'), 1) == 1 and txt.lacks(b'NOT held') and HELD in m.u.tx and b'NOT held' not in m.u.tx, f'AF={rd(m, PH('SYSF_REC'), 1)}')
check('T2c ...magic cleared after the resume', magic_gone(m), f'{rd(m, 0x580, 8):016X}')

# S: stale 0Ah at power-on (flag clear), either 8042 model, must be a NORMAL POST (the M9b guard keeps its meaning)
for drop in (False, True):
    m = boot(drop=drop, code=0x0A, trap=True)
    check(f'S1 power-on, stale 0Ah, NO magic ({"drop" if drop else "keep"} model): nothing executed through 40:67, normal POST, probe once (2 entries), 0Fh cleared',
          m.at == end and m.resets == 2 + B1S and m.cmos[0x0F] == 0, f'at={m.at:X} resets={m.resets} 0F={m.cmos[0x0F]:02X}')
for i in range(4):
    bad = list(MAGIC); bad[i] ^= 0x0100                 # one word wrong
    m = boot(drop=True, code=0x0A, magic=bad, trap=True)
    check(f'S2 power-on, stale 0Ah, magic with word {i} one bit wrong: normal POST, 2 entries, the bad magic is wiped',
          m.at == end and m.resets == 2 + B1S and m.cmos[0x0F] == 0 and magic_gone(m), f'at={m.at:X} resets={m.resets} magic={rd(m, 0x580, 8):016X}')
for code in (0x00, 0x05, 0x09, 0x06):
    m = boot(drop=True, code=code, magic=MAGIC, trap=True)
    check(f'S3 power-on, valid magic but CMOS 0Fh = {code:02X}h (not 0Ah): normal POST, 2 entries, nothing at 40:67',
          m.at == end and m.resets == 2 + B1S and m.cmos[0x0F] == 0, f'at={m.at:X} resets={m.resets}')
# D: the dispatch itself, one entry each
m = boot(drop=True, code=0x0A, magic=MAGIC, trap=True, until=TRAP)
check('D1 flag clear + 0Ah + valid magic = our resume: dispatched through 40:67, magic wiped, record "NOT held" (2), 0Fh consumed',
      m.at == TRAP and m.resets == 1 and magic_gone(m) and rd(m, 0x588, 1) == 2 and m.cmos[0x0F] == 0, f'at={m.at:X} rec={rd(m, 0x588, 1)}')
m = boot(drop=False, sysflag=True, code=0x0A, magic=MAGIC, trap=True, until=TRAP)
check('D2 flag SET + 0Ah + valid magic: dispatched, magic wiped, record "held" (1)',
      m.at == TRAP and magic_gone(m) and rd(m, 0x588, 1) == 1, f'at={m.at:X} rec={rd(m, 0x588, 1)}')
m = boot(drop=False, sysflag=True, code=0x0A, magic=None, trap=True, until=TRAP)
check('D3 flag SET + 0Ah, no magic (a DOS program\'s own warm resume): dispatched through 40:67, record untouched (0)',
      m.at == TRAP and rd(m, 0x588, 1) == 0, f'at={m.at:X} rec={rd(m, 0x588, 1)}')
m = boot(drop=False, sysflag=True, code=0x00, magic=MAGIC, until=end)
check('D4 normal POST (flag set, 0Fh = 0, 40:72 not 1234h) with a lingering magic: wiped', magic_gone(m), f'{rd(m, 0x580, 8):016X}')
print(f'{tally["PASS"]} passed, {tally["FAIL"]} failed (board {board}, defs {defs})')
sys.exit(1 if tally['FAIL'] else 0)
