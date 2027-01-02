# SPDX-License-Identifier: MIT
"""Shared Unicorn model for the B-series tests (B1 RAM test, B3 error table, B4 warm boot, B2 parity): a PC/AT board with the 8042 system flag, A20 by aliasing, port 61h with a latch,
poisoned RAM (invalid parity until written) and injectable faults (stuck cells, open address lines, aliased windows). Evidence label U: a model of the CPU and of RAM, no timing, not iron."""
import sys, os, re, pathlib; sys.path.insert(0, 'tests')
from harness import *
from priv import P, PH, PRIV_PHYS, PRIV_KB, BASE_KB
board = os.environ.get('B1_BOARD', 'pb686')
def rd(m, a, n=2): return int.from_bytes(m.mem(a, n), 'little')
from screen import Screen, CLEAR, LOG
def screen(m): return Screen.read(m)      # (char, attr) cells; see tests/screen.py: .has(needle, attr) / .lacks(needle); a text-only read is an explicit opt-out
POISON = bytes(((a * 7) % 251) + 1 for a in range(0x100000 + 0x400000))      # no zero byte: a location still holding it was never written
SEG_BASE_END = PRIV_KB * 1024                                               # the private block starts here
SAMPLE_OK = lambda off: (off % 128) < 16                                    # inside the Quick sample (first 8 words of each 64-word group)

# M15 B5-EXT (finding PARCLN-1): WIDE61[0] = True makes IN 61h read bits 0-3 back as last written, as on the AT. OPT-IN, default off: with it on by default every B1M
# suite passed except tests/test_m14_e1.py, whose report texts pin the old reading ('NMI: 61h=40 re-armed=00'; the AT reading is 61h=44 re-armed=04, since POST leaves
# the parity check off). Changing those pinned texts belongs to E1's owner, so the shared default stays as it was; test_m15_b5 turns it on (env MEMMODEL_WIDE61=1 does too).
WIDE61 = [os.environ.get('MEMMODEL_WIDE61') == '1']


class B1M(Machine):
    """A20 by aliasing, the 8042 system flag, 61h with an IOCHK latch, poisoned RAM (invalid parity until written), injectable faults."""
    def __init__(self, img, syms, cmos, ram_kb=1280, poison=True, **k):
        self.p61w, self.latch, self.pw = 0, False, []
        self.p80, self.ev, self.a20_mode, self.p61_in, self.p61log = [], [], 'normal', None, []     # port-80h trace, speaker / delay events (B3), A20 gate model, forced value for IN 61h (B2/B3)
        self.imr = {0x21: 0xFF, 0xA1: 0xFF}
        self.events = []                 # (addr, NMI masked, IOCHK enabled) for every read of an unwritten extended location (D155 A / S1e, 2026-10-24: was addr only)
        super().__init__(img, syms, cmos, ram_kb=ram_kb, **k)
        self.ext_end = 0x100000 + max(0, ram_kb - 1024) * 1024
        mapped = ((ram_kb - 1024) * 1024 + 0xFFFFF) // 0x100000 * 0x100000 if ram_kb > 1024 else 0
        if ram_kb > 1024 and self.ext_end < 0x100000 + mapped:
            self.uc.mem_unmap(self.ext_end, 0x100000 + mapped - self.ext_end)       # the harness maps whole megabytes: cut the board down to the size asked for (open bus above it)
        if ram_kb > 1024:
            self.uc.hook_add(UC_HOOK_MEM_READ, self._alias, None, 0x100000, 0x10FFEF)
        if poison:
            self.uc.mem_write(0, POISON[:BASE_KB * 1024])
            if ram_kb > 1024:
                self.uc.mem_write(0x100000, POISON[0x100000:self.ext_end])
                self.uc.hook_add(UC_HOOK_MEM_READ, self._par, None, 0x100000, self.ext_end - 1)
    def _alias(self, uc, access, addr, size, value, ud):
        if not self.a20:
            uc.mem_write(addr, bytes(uc.mem_read(addr - 0x100000, size)))
    def _par(self, uc, access, addr, size, value, ud):
        if bytes(uc.mem_read(addr, size)) == POISON[addr:addr + size]:
            last70 = next((v for p, v in reversed(self.pw) if p == 0x70), None)      # NMI mask from the port-70h writes _out keeps (no write yet: not masked)
            self.events.append((addr, last70 is not None and bool(last70 & 0x80), not self.p61w & 8))
            if not self.p61w & 8: self.latch = True
    def _in(self, uc, port, size, ud):
        # M15 B5-EXT (finding PARCLN-1): with WIDE61 on, bits 0-3 read back as last written (speaker gate/data, parity and I/O check enables), as on the AT; read as 0
        # (the default), a writer that restores the enables from a read (PARCLN's pm87 .par, B3's B3_SPK) looks like it ARMS both checks.
        if port == 0x61: return (self.p61_in if self.p61_in is not None else ((self.p61w & 0x0F if WIDE61[0] else 0) | (0x40 if self.latch else 0))) | self.rfbit()   # M18 (D238): bit 4, the refresh toggle (harness.Machine.rfbit)
        if port in self.imr: return self.imr[port]
        if port == 0x71 and (self.cidx & 0x7F) == 0x0C:
            v = self.cmos[0x0C]; self.cmos[0x0C] = 0; return v
        return super()._in(uc, port, size, ud)
    def _out(self, uc, port, size, val, ud):
        self.pw.append((port, val & 255))
        if port == 0x80: self.p80.append(val & 255)
        if port == 0x61: self.ev.append(('s', val & 3)); self.p61log.append((len(self.p80), val & 255))
        if port == 0x60 and self.kbd_cmd == 0xD1 and self.a20_mode != 'normal':
            self.kbd_cmd = None; self.out_written.append(val & 255)
            self.a20 = (self.a20_mode == 'stuck')
            return
        if port == 0x61:
            self.p61w = val & 255
            if val & 8: self.latch = False
        if port in self.imr: self.imr[port] = val & 255
        super()._out(uc, port, size, val, ud)
    # ---- fault models (a read hook rewrites the cell before the read completes: the cell "reads wrong")
    def stuck(self, addr, set=0, clr=0):
        def h(uc, access, a, size, value, ud):
            w = int.from_bytes(uc.mem_read(addr, 2), 'little'); n = (w | set) & ~clr & 0xFFFF
            if n != w: uc.mem_write(addr, n.to_bytes(2, 'little'))
        self.uc.hook_add(UC_HOOK_MEM_READ, h, None, addr, addr + 1)
    def addr_line(self, lo, hi, bit):
        """address line `bit` is open on READS in [lo, hi): a read of an address with the bit set returns the cell with the bit clear (writes still land)."""
        def h(uc, access, a, size, value, ud):
            if a & (1 << bit):
                uc.mem_write(a, bytes(uc.mem_read(a & ~(1 << bit), size)))
        self.uc.hook_add(UC_HOOK_MEM_READ, h, None, lo, hi - 1)
    def window_alias(self, a_lo, b_lo, size):
        """windows [a_lo, a_lo+size) and [b_lo, b_lo+size) decode the SAME cells (a stuck window-select line): every write to either is mirrored into the other."""
        def h(uc, access, a, sz, value, ud):
            other = a - a_lo + b_lo if a_lo <= a < a_lo + size else a - b_lo + a_lo
            uc.mem_write(other, (value & ((1 << (8 * sz)) - 1)).to_bytes(sz, 'little'))
        self.uc.hook_add(UC_HOOK_MEM_WRITE, h, None, a_lo, a_lo + size - 1)
        self.uc.hook_add(UC_HOOK_MEM_WRITE, h, None, b_lo, b_lo + size - 1)

def cmos_b1(thorough=False, parity=False):
    c = cmos_default(checksum=False)
    c[0x3A] = 1 if thorough else 0
    c[0x3D] = 0x80 if parity else 0
    fix_sums(c)
    return c

def run(defs=(), ram_kb=1280, thorough=False, faults=(), warm=False, poison=True, max_insn=80_000_000, hook=None, until=None):
    """Cold POST to INT 19h on a B1M. `faults` = callables taking the machine (inject before the run). Returns (m, image syms, reached INT 19h)."""
    img, syms = build(tuple(defs), board=board)
    fin = 0xF0000 + syms['int19']
    m = B1M(img, syms, cmos_b1(thorough), ram_kb=ram_kb, poison=poison)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    m.snap = None
    a = 0xF0000 + syms['post_scratch_clear']
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: setattr(m, 'snap', bytes(uc.mem_read(PRIV_PHYS, 0x400))), None, a, a)
    m.add_card(0x3D4)
    for f in faults: f(m)
    if hook: hook(m, syms)
    cs, ip = m.boot(until or fin, max_insn=max_insn, max_resets=40)
    m.at = (cs << 4) + ip
    m.syms = syms
    return m, syms, m.at == fin

def verdict(m):
    s = m.snap if m.snap else m.mem(PRIV_PHYS, 0x400)
    ent = []
    for i in range(min(s[P['MT_BADN']], 4)):
        o = P['MT_FAIL'] + 6 * i
        ent.append((s[o + 2] << 16 | int.from_bytes(s[o:o + 2], 'little'), s[o + 3], int.from_bytes(s[o + 4:o + 6], 'little')))   # (phys, kind, mask)
    return dict(stat=s[P['MT_STAT']], mode=s[P['MT_MODE']], kb=int.from_bytes(s[P['MT_KB']:P['MT_KB'] + 2], 'little'), n=s[P['MT_BADN']], ent=ent)

