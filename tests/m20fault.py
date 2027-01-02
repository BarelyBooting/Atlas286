# SPDX-License-Identifier: MIT
"""Shared fault machine for the tests/test_m20_*.py suites (2026-12-21): a board with base memory below 640 KB, a CMOS/RTC chip that can fail, and a ROM that
is really read-only.  Evidence kind: INJECTED FAULT in the project's CPU model (Unicorn: a model of the CPU, RAM and ports; no timing).  NOT 86Box, NOT hardware.

What this adds to tests/memmodel.py B1M (poisoned RAM, 8042, A20, port 61h, port-80h trace):

  base memory   kind 'open'   base_kb of RAM, nothing decoded from there to A0000h: reads FFh, writes dropped
                kind 'alias'  base_kb of RAM decoded modulo base_kb all the way to A0000h (a decoder that ignores the upper address lines)
                kind 'hold'   base_kb of RAM; above it the data bus keeps the last value any memory write drove on it (16-bit bus: the last word,
                              or the last byte on both lanes after a byte write), so a word written there reads straight back: the worst case of a
                              bus that floats with no pull-up.  Instruction fetches do not disturb the bus in this model (on a 286 they usually would).
  ROM           F0000h-FFFFFh is mapped read-only after the harness patches (rom_ro=True): a write is dropped, as on a real EPROM.  tests/harness.py maps it
                writable, which lets the 1 KB zero block in ROM (priv_null) work like RAM; a build that leans on that passes there and fails on a machine.
  CMOS faults   stuck(reg, set=, clr=)   bits of one register read stuck at 1 / 0, whatever is written (the cell itself is forced, so later reads agree)
                c_float = value          no chip answers: every read of port 71h gives `value` (FFh: floating bus), every write is dropped
                c_drop = set of regs, or True for all: writes dropped, the old content stays (a chip that does not take writes)
                wipe(pattern)            power lost with no battery: every register gets `pattern` (callable index -> byte), 0Dh bit 7 (VRT) cleared
  log           cmos_io: ('r' | 'w', register, value as seen / as written) for every access; rom_writes: guest addresses of dropped ROM writes
"""
import ctypes, sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from harness import *
from memmodel import B1M, cmos_b1, POISON
from screen import Screen

LOW = 0xA0000
SIG = bytes([0x41, 0x54, 0x4C, 0x50]) + bytes(b ^ 0xFF for b in (0x41, 0x54, 0x4C, 0x50))     # 'ATLP' and its complement, as priv_create writes them


class FM(B1M):
    def __init__(self, img, syms, cmos, base_kb, kind='open', rom_ro=True, patch=('mon_window', 'post_setup_hook'), stops=('post_fatal', 'int19')):
        super().__init__(img, syms, cmos, ram_kb=1024)
        uc = self.uc
        self.base_kb, self.kind, self.size = base_kb, kind, base_kb * 1024
        self.buf = None
        self.c_and, self.c_or, self.c_float, self.c_drop = {}, {}, None, set()
        self.cmos_io, self.rom_writes = [], []
        self.bus = 0xFFFF
        if kind == 'alias':
            uc.mem_unmap(0, LOW)
            self.buf = ctypes.create_string_buffer(POISON[:self.size], self.size)
            for base in range(0, LOW, self.size):
                uc.mem_map_ptr(base, min(self.size, LOW - base), UC_PROT_ALL, ctypes.addressof(self.buf))
        elif kind == 'open':
            if self.size < LOW:
                uc.mem_unmap(self.size, LOW - self.size)
        elif kind == 'hold':
            if self.size < LOW:
                uc.hook_add(UC_HOOK_MEM_WRITE, self._drive, None, 0, 0xFFFFF)
                uc.hook_add(UC_HOOK_MEM_READ, self._held, None, self.size, LOW - 1)
        else:
            raise ValueError(kind)
        for n in patch:
            if n == 'mon_window' and n not in syms: continue      # 0.96: the window is only in a -DATLAS_MONITOR image
            uc.mem_write(0xF0000 + syms[n], bytes([0xC3]))
        if 'post_setup_hook' in patch and 'ps_fin' in syms:       # 0.94: the DEL window is still left out, but not the last values of the report it draws first (call ps_fin; ret)
            uc.mem_write(0xF0000 + syms['post_setup_hook'], b'\xE8' + ((syms['ps_fin'] - syms['post_setup_hook'] - 3) & 0xFFFF).to_bytes(2, 'little') + b'\xC3')
        self.add_card(0x3D4)
        self.hit, self.order = set(), []
        for n in stops:
            a = 0xF0000 + syms[n]
            uc.hook_add(UC_HOOK_CODE, self._stop, n, a, a)
        self.rom_ro = rom_ro
        if rom_ro:
            uc.hook_add(UC_HOOK_MEM_WRITE_PROT, self._romw)

    # ---- memory
    def cell(self, a):
        return a % self.size if self.kind == 'alias' else a

    def _drive(self, uc, access, addr, size, value, ud):
        v = value & 0xFFFF
        self.bus = v if size >= 2 else (v & 0xFF) * 0x0101
        return True

    def _held(self, uc, access, addr, size, value, ud):
        uc.mem_write(addr, self.bus.to_bytes(2, 'little')[:size] if size <= 2 else self.bus.to_bytes(2, 'little') * (size // 2))

    def _romw(self, uc, access, addr, size, value, ud):
        if 0xF0000 <= addr <= 0xFFFFF:
            self.rom_writes.append(addr)
        return True

    def _stop(self, uc, addr, sz, name):
        self.hit.add(name); self.order.append(name)
        uc.emu_stop()

    # ---- CMOS
    vrt_sets = True

    def stuck_cmos(self, reg, set=0, clr=0):
        self.c_or[reg] = self.c_or.get(reg, 0) | set
        self.c_and[reg] = self.c_and.get(reg, 0xFF) & ~clr & 0xFF
        self._force(reg)

    def _force(self, reg):
        self.cmos[reg] = (self.cmos[reg] | self.c_or.get(reg, 0)) & self.c_and.get(reg, 0xFF)

    def wipe(self, pattern=lambda i: 0):
        for i in range(0x0E, 0x80):
            self.cmos[i] = pattern(i) & 0xFF
        self.cmos[0x0D] &= 0x7F
        for r in list(self.c_or) + list(self.c_and):
            self._force(r)

    def _in(self, uc, port, size, ud):
        if port == 0x71:
            r = self.cidx & 0x7F
            v = self.c_float if self.c_float is not None else super()._in(uc, port, size, ud)
            self.cmos_io.append(('r', r, v))
            if r == 0x0D and self.c_float is None and self.vrt_sets:
                self.cmos[0x0D] |= 0x80          # MC146818 register D: VRT reads 0 once after power was lost and is set by that read
            return v
        return super()._in(uc, port, size, ud)

    def _out(self, uc, port, size, val, ud):
        if port == 0x71:
            r = self.cidx & 0x7F
            self.cmos_io.append(('w', r, val & 255))
            old = self.cmos[r]
            super()._out(uc, port, size, val, ud)
            if self.c_float is not None or self.c_drop is True or r in (self.c_drop or ()):
                self.cmos[r] = old
            elif r in self.c_or or r in self.c_and:
                self._force(r)
            return
        return super()._out(uc, port, size, val, ud)

    # ---- running
    def boot(self, until, **k):
        r = None
        if self.rom_ro:
            # the harness's own ROM patches (the RETs above, the checksum fix-up byte) go in through the API first; then the ROM is read-only for the CPU
            self.fake_vga()
            if self.romsum:
                rom = bytes(self.uc.mem_read(0xF0000, 0x10000))
                s = sum(rom) & 255
                if s:
                    self.uc.mem_write(0xF0000 + self.romfix, bytes([(rom[self.romfix] - s) & 255]))
            self.uc.mem_protect(0xF0000, 0x10000, UC_PROT_READ | UC_PROT_EXEC)
        return super().boot(until, **k)

    def headers(self):
        """KB numbers below A0000h whose first 8 bytes are the block header, read through the decoder (an alias shows the same cells at several addresses:
        only the lowest is reported, with the count of images)"""
        out = []
        seen = set()
        for kb in range(0, LOW // 1024):
            a = kb * 1024
            if self.kind in ('open', 'hold') and a >= self.size:
                break
            c = self.cell(a)
            if c in seen:
                continue
            seen.add(c)
            if bytes(self.uc.mem_read(a, 8)) == SIG:
                out.append(kb)
        return out

    def text(self):
        s = Screen.read(self)
        # 0.94: valid settings are said in the report ("CMOS settings    Valid"); the line COM1 gets for it stands in here for the suites that look for its text
        said = 'CMOS settings valid' if s.report('CMOS settings') == 'Valid' else ''
        return s.text_noattr('the m20 fault rows look for POST message texts; attributes are covered by test_b3 and test_m18_strings') + said


def run(img, syms, base_kb, cmos, kind='open', faults=(), max_insn=80_000_000, max_resets=12, until='int19', **k):
    """one POST from the reset vector to INT 19h (or post_fatal).  -> (machine, result dict)"""
    m = FM(img, syms, cmos, base_kb, kind, **k)
    for f in faults:
        f(m)
    return m, go(m, syms, max_insn=max_insn, max_resets=max_resets, until=until)


def go(m, syms, max_insn=80_000_000, max_resets=12, until='int19'):
    err = None
    m.hit.clear(); del m.order[:]
    n80 = len(m.p80)
    try:
        m.boot(0xF0000 + syms[until], max_insn=max_insn, max_resets=max_resets)
    except Exception as e:                            # an unmodelled stop is reported, never a pass
        err = repr(e)[:120]
    if getattr(m, 'err', None) and err is None and m.trip:
        err = m.trip
    uc = m.uc
    cs, ip = uc.reg_read(UC_X86_REG_CS), uc.reg_read(UC_X86_REG_EIP)
    if err is None and (cs << 4) + ip == 0xF0000 + syms[until]:
        m.hit.add(until)
    rd = lambda a: int.from_bytes(bytes(uc.mem_read(a, 2)), 'little')
    hdr = m.headers()
    b413 = rd(0x413)
    return dict(end='%04X:%04X' % (cs, ip), err=err, hit=sorted(m.hit), p80=['%02X' % v for v in m.p80[n80:]], b413=b413, b40e=rd(0x40E),
                home=bytes(uc.mem_read(0x412, 1))[0], hdr=hdr, c3b=m.cmos[0x3B], c1516=m.cmos[0x15] | m.cmos[0x16] << 8,
                booted=('int19' in m.hit and 'post_fatal' not in m.hit and err is None),
                fatal=('post_fatal' in m.hit and 'int19' not in m.hit and err is None))


def block_ok(m, r, top):
    """the private block of a board whose usable top is `top` KB: reported size top - 1 (40:13), exactly one header in base RAM and it is the KB at 40:13
    (so the block starts where the reported memory ends: nothing INT 12h hands out overlaps it), the block ends at or below the RAM, the RAM home names it,
    no EBDA word.  -> (ok, text)"""
    want = top - 1
    ok = (r['b413'] == want and r['hdr'] == [want] and (want + 1) * 1024 <= m.size and r['home'] & 0xFE == ((top - 192) // 64) << 4 and r['b40e'] == 0)      # bit 0 is the redirection hint (priv.inc): CMOS noise can set it, as it can CON_RED
    return ok, '40:13=%d block header at KB %s (want %d) RAM top %d KB home %02X 40:0E=%04X' % (r['b413'], r['hdr'], want, m.size // 1024, r['home'], r['b40e'])


def cmos_valid(top=None, thorough=False):
    """a CMOS as a healthy earlier boot of this firmware left it: both checksums right, the Atlas range signed, and (top given) the top-of-memory code in 3Bh"""
    c = cmos_b1(thorough)
    if top is not None:
        c[0x3B] = (c[0x3B] & 0x8F) | (((top - 192) // 64) << 4)
    fix_sums(c)
    return c


def cmos_blank(fill=0x00):
    """power applied to a chip that held nothing: every byte `fill`, the valid-RAM-and-time bit (0Dh bit 7) clear"""
    c = bytearray([fill]) * 128
    c[0x0D] = fill & 0x7F
    return c


def cmos_junk(seed=1):
    """a chip holding noise: every byte from a fixed pseudo-random sequence (no checksum can be right by design of the test: checked by the caller), VRT set"""
    x = seed * 2654435761 & 0xFFFFFFFF
    c = bytearray(128)
    for i in range(128):
        x = (x * 1103515245 + 12345) & 0x7FFFFFFF
        c[i] = (x >> 16) & 0xFF
    c[0x0D] = 0x80
    c[0x0A] = 0x26
    c[0x0B] = 0x02
    return c
