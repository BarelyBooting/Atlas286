# SPDX-License-Identifier: MIT
"""The HT22 chipset body (src/chipset/ht22) and its ops, under Unicorn, on a model written from the Headland data sheet.
python tests/test_ht22.py [board ...]   (default: every board whose profile names the ht22 body)   Exit 0 all PASS, 1 any FAIL, 2 could not run.
Evidence label U: a model, not iron, and the ONLY evidence there is: no emulator has this chipset and no board has run this code. Model and firmware come from the
same book, so this cannot show that the book is right.

THE MODEL ("HT22 386SX/286 Single Chip", Headland Technology, 751-0080-01 Rev. 1, 9/91): index 1EDh / data 1EFh, CR0-CR6 (p. 75 to 81), all 0 at power-on but the identification in
CR4; the bank layouts (p. 74); row and column pins (p. 73), a fitted part ignores the pins it does not have; no board memory while CR3 = 0, and none from CR3 up (p. 71, 79); none while CR2
bits 7-6 are not set (p. 78); EMS through 1EEh and 1ECh, word access, two sets of 32 pages at 40000-9FFFF and C0000-DFFFF (p. 83 to 87); shadow of E0000 and F0000 only with EMS on
(p. 76, 89); CR0 bit 2 = 0 shows the DRAM of A0000-FFFFF at 100000-15FFFF (p. 76, 89); port 92h bit 1 ORed with the keyboard controller's A20, bit 0 a latch that resets the CPU when
it goes to 1 (p. 31, 65).
ASSUMED, the book does not say: registers survive a CPU reset; the banks follow each other in order from address 0 (S11 runs another order); with bit 2 = 0 and more than 1 MB the moved
memory hides what is there; the map registers hold rubbish at power-on; a reset with A20 closed hangs; an empty bank reads FFh or, in some runs, the last word on the bus.
NOT MODELLED: refresh, timing, page mode, parity, CAS sharing, sleep, DMA.

T0 the model's own tables: every address bit of a bank or a pair on exactly one pin or bank select
S1 every layout of p. 74 and a few other fits: layout, CR0-CR6, base and extended size, every KB a cell of its own, A20 closed at the end
S2 0588h and 058Ah-058Dh are the same after the sizing as before it   S3 warm start and a start without 40:72 after a program left EMS, shadow, sleep mode and a low CR3 on
S4 resume (CMOS 0Fh = 0Ah): no register written, index as it was, all RAM unchanged   S5 another chip or none: nothing written   S6 no RAM: POST halts at F3h
S7 a port 92h reset   S8 kbc_a20 closes A20 that 92h opened, and opens it   S9 cpu_reset_post with A20 closed   S10 the sizing alone on 192 populations
S11 a chip that puts the larger parts first: 512 KB, POST completes; the sizing alone on every mixed layout of p. 74 in both orders: 512 KB when bank 0 is not at address 0, else the full layout   S12 the POST line   S13 a board without the chip and with RAM of its own: nothing written, POST completes
RED (scratch copies): R1 no CS_SIZE; R2 no CS_QUIET; R3 no CS_EARLY; R4 no CS_A20_PRE; R5 no CS_RESET_PRE; R6 no identification in CS_EARLY, R6b none in ht22_id; R7 CR2 left; R8 CR3 left; R9 no other word on the bus;
R10 no MA9 question; R11 the notes not carried; R12 map registers not cleared; R13 a layout in use is measured again; R14 no check of the low cell; R15 CR0 bit 2 left 0; R16 quiet on a
resume; R17 index not put back by CS_EARLY, R17b by ht22_id; R18 16 MB ends at 00h; R19 sleep left on; R20 no MA10 question; R21 CS_EARLY writes on every pass."""
import sys, os, re, json, mmap, ctypes, shutil, tempfile, subprocess, pathlib, collections, itertools
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from harness import *

tally = collections.Counter()
TRAP, KB = 0x5000, 1024
S, M, L = 512, 2048, 8192                         # a bank of 256K, 1M, 4M parts, in KB
# the table on p. 74, typed from the page a second time: (CR1 bit 6, CR6 bit 0, CR0 bits 7 6 5): parts in banks 1 to 4
PAGE74 = {'00000': (S,), '00001': (S, S), '00010': (S, S, S), '00011': (S,) * 4, '00100': (M,), '00101': (M, M), '00110': (M, M, M), '00111': (M,) * 4, '01000': (L,), '01001': (L, L),
          '01101': (M, L), '01110': (M, L, L), '10010': (S, S, M), '10011': (S, S, M, M), '10110': (M, M, S), '10111': (M, M, S, S), '11010': (S, S, L), '11011': (S, S, L, L),
          '11110': (M, M, L), '11111': (M, M, L, L)}
LAY = {int(k, 2): v for k, v in PAGE74.items()}
def end(total): return 0x08 if total == 512 else 0x16 if total == 1024 else 0xFE if total >= 16384 else total // 64
def sizes(code):                 # base and extended KB that POST must report for a layout
    t = sum(LAY[code])
    return (511, 0) if t == 512 else (639, (end(t) - 16) * 64)
MORE = [((M, 0, 0, M), 0x04), ((S, 0, S), 0x00), ((M, S), 0x04), ((S, L), 0x00), ((L, L, L, L), 0x09), ((L, M, S), 0x08), ((S, M, M, M), 0x00)]       # other fits: the largest layout with exactly these parts


def build(board, rel=None, *edits):
    """a scratch copy of the tree, one file edited (each edit exactly as many matches as it says, 1 by default), built with a symbol map: image, symbols"""
    d = pathlib.Path(tempfile.mkdtemp(prefix='ht22-'))
    try:
        for s in ('src', 'boards', 'tools'):
            shutil.copytree(ROOT / s, d / s, ignore=shutil.ignore_patterns('__pycache__'))
        for a, b, *want in edits:
            t, n = re.subn(a, b, (d / rel).read_text(), flags=re.M)
            assert n == (want or [1])[0], 'the edit of %s matched %d times' % (rel, n)
            (d / rel).write_text(t)
        env = dict(os.environ, ATLAS_NASM_DEFS='-DSYMMAP -DATLAS_EXT_PROBE', ATLAS_BUILD_DATE='2026-12-24')
        r = subprocess.run([sys.executable, str(d / 'tools/build.py'), 'boards/' + board], cwd=d, env=env, capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError((r.stdout + r.stderr)[-400:])
        cfg = json.loads((d / 'boards' / board / 'board.json').read_text())
        out = d / 'build' / cfg['name']
        syms = {m.group(2): int(m.group(1), 16) for m in re.finditer(r'^\s*[0-9A-Fa-f]+\s+([0-9A-Fa-f]+)\s+(\S+)\s*$', (out / 'symbols.map').read_text(), re.M)}
        return (out / cfg['output']).read_bytes(), syms
    finally:
        shutil.rmtree(d, ignore_errors=True)


def check(name, ok, msg='', cnr=False):
    st = 'COULD-NOT-RUN' if cnr else ('PASS' if ok else 'FAIL')
    tally[st] += 1
    print(st, name, '|', msg, flush=True)


# ---- the DRAM, p. 73. A pin carries an address bit by number; 'B' = BK0, the lower bank bit, on a row pin when two banks are interleaved
BITS, PINS = {S: 19, M: 21, L: 23}, {S: 9, M: 10, L: 11}
CAS = {S: [1, 2, 3, 4, 5, 6, 7, 8, 9, 19, 21], M: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 21], L: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]}
RAS = {(S, 0): [10, 11, 12, 13, 14, 15, 16, 17, 18, 20, 22], (S, 1): ['B', 11, 12, 13, 14, 15, 16, 17, 18, 20, 22],
       (M, 0): [19, 11, 12, 13, 14, 15, 16, 17, 18, 20, 22], (M, 1): [19, 'B', 12, 13, 14, 15, 16, 17, 18, 20, 22],
       (L, 0): [19, 21, 12, 13, 14, 15, 16, 17, 18, 20, 22], (L, 1): [19, 21, 'B', 13, 14, 15, 16, 17, 18, 20, 22]}
RASA = {S: 10, M: 11, L: 12}                      # the address bit that selects the bank of an interleaved pair


class Decoder:
    """layout code and fitted parts -> bank and byte in it, for a linear DRAM address or for an EMS page"""
    def __init__(self, code, fitted, order=False):
        b = LAY.get(code, ())
        groups = []
        for p in (0, 2):
            q = b[p:p + 2]
            groups += [(p, 1, q[0])] if len(q) == 2 and q[0] == q[1] else [(p + i, 0, k) for i, k in enumerate(q)]
        self.banks = [(g, i, k) for g, i, k in groups for _ in range(1 + i)]       # EMS: by bank number
        if order:                                 # S11: the larger parts at address 0
            groups.sort(key=lambda g: g[2] if order == 'small' else -g[2])
        self.r, base, self.fitted = [], 0, fitted
        for g, i, k in groups:
            n = (k << i) * KB
            self.r.append((base, base + n, g, i, k))
            base += n
        self.total = base

    def pins(self, g, i, k, a, bk):               # a = address within the bank without its bank bit; bk = BK0
        bank = g + ((a >> RASA[k] & 1) if i else 0)
        f = self.fitted[bank]
        if not f:
            return None
        v = 0
        for p in RAS[k, i][:PINS[f]] + CAS[k][9:PINS[f]]:
            v = v << 1 | (bk if p == 'B' else a >> p & 1)
        return bank, v << 10 | a & 0x3FF

    def linear(self, a):
        for lo, hi, g, i, k in self.r:
            if lo <= a < hi:
                a -= lo
                return self.pins(g, i, k, a & (1 << BITS[k]) - 1, a >> BITS[k] & 1)
        return None

    def ems(self, reg, off):                      # map register (p. 87): bits 4-0 A18-14, 6-5 A20-19, 8-7 bank, 11-10 A22-21
        n = reg >> 7 & 3
        if n >= len(self.banks):
            return None
        g, i, k = self.banks[n]
        return self.pins(g, i, k, off | (reg & 0x7F) << 14 | (reg >> 10 & 3) << 21, n & 1)


class HT22(Machine):
    def __init__(self, b, fitted, chip=0x10, regs=(), index=0, code=0, sysflag=False, p92=0, ram=(), maps=None, floating=False, order=False, ext=0):
        self.regs = {0: 0, 1: 0, 2: 0, 3: 0, 4: chip or 0, 5: 0, 6: 0}
        self.regs.update(regs)
        self.first = dict(self.regs)
        self.there, self.idx, self.p92, self.mar, self.floating, self.last, self.order = chip is not None, index, p92, 0, floating, 0xFFFF, order
        self.maps = [(n * 0x351 + 0x2A5) & 0xFFF for n in range(64)] if maps is None else list(maps)          # rubbish
        self.fitted = tuple(fitted) + (0,) * (4 - len(fitted))
        self.chips = [bytearray(k * KB) for k in self.fitted]
        self.wr, self.rd, self.bad, self.sized, self.notes, self.stray, self.hang, self.vga, self.rom = [], None, [], [], [], 0, None, 0, None
        img, syms = b
        self.syms = syms
        self.buf = mmap.mmap(-1, 0x1000000)
        self.ptr = ctypes.addressof(ctypes.c_char.from_buffer(self.buf))
        self.tr, self.on, self.win, self.dirty = {}, set(), True, True
        c = cmos_default(); c[0x0F], c[0x30], c[0x31] = code, ext & 255, ext >> 8
        super().__init__(img, syms, c, ram_kb=1024)
        self.uc.mem_unmap(0, 0xA0000)
        self.uc.mmio_map(0, 0xA0000, self._mrd, None, self._mwr, None)
        if sysflag:
            self.kbc_status |= 4
        self.add_card(0x3D4)
        if 'mon_window' in syms: self.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')          # no timer in the model
        for s, f in (('ht22_size', self._siz), ('ht22_size.x', self._end)):
            self.uc.hook_add(UC_HOOK_CODE, f, None, 0xF0000 + syms[s], 0xF0000 + syms[s])
        self.redecode()
        for a, v in ram:
            self.poke(a, v)
        self.settle()

    def _siz(self, *a): self.sized.append(self.resets); self.notes.append(self.note())
    def _end(self, *a): self.notes.append(self.note())
    def note(self): return self.peek(0x588, 1) + self.peek(0x58A, 4)

    def code(self): return self.regs[1] >> 6 & 1 and 16 | self.regs[6] << 3 & 8 | self.regs[0] >> 5 or self.regs[6] << 3 & 8 | self.regs[0] >> 5

    def page(self, a):           # the map register that applies to an address, or None
        if not self.regs[0] & 2 or not (0x40000 <= a < 0xA0000 or 0xC0000 <= a < 0xE0000):
            return None
        n = (a - 0x40000 >> 14) if a < 0xA0000 else 24 + (a - 0xC0000 >> 14)          # p. 86
        r = self.maps[n + 32 * (self.regs[0] & 1)]
        return r if r & 0x200 else None

    def cellat(self, a):         # CPU address -> (bank, byte) or None: slot bus, ROM or an empty bank
        r = self.regs
        if r[2] & 0xC0 != 0xC0 or not self.there or r[4] >> 4 != 1:
            return None
        m = self.page(a)
        if m is not None:
            self.stray += 1
            return self.dec.ems(m, a & 0x3FFF)
        if a >> 16 >= r[3] or 0xA0000 <= a < 0x100000 or a >= 0xFE0000:
            return None
        if not r[0] & 4 and 0x100000 <= a < 0x160000:
            a -= 0x60000
        return self.dec.linear(a)

    def peek(self, a, n):
        if not self.win:
            return bytes(self.uc.mem_read(a, n))
        s, v = self.stray, bytes(self.chips[c[0]][c[1]] if c else 0xFF for c in map(self.cellat, range(a, a + n)))
        self.stray = s
        return v

    def poke(self, a, v):
        for i, x in enumerate(v):
            c = self.cellat(a + i)
            if c:
                self.chips[c[0]][c[1]] = x

    def back(self):              # the CPU's view goes back into the chips
        for a, c in self.tr.items():
            self.chips[c[0]][c[1]:c[1] + KB] = self.buf[a:a + KB]

    def snap(self):
        self.back()
        return [bytes(c) for c in self.chips]

    def redecode(self):          # a register changed: every access is decoded on its own until settle()
        self.back()
        self.tr = {}
        for a in self.on:
            self.uc.mem_unmap(a, 0x10000)
        self.on = set()
        if not self.win:
            self.uc.mem_unmap(0, 0xA0000)
            self.uc.mmio_map(0, 0xA0000, self._mrd, None, self._mwr, None)
        self.win, self.dirty = True, True
        self.dec = Decoder(self.code(), self.fitted, self.order)

    def settle(self):            # the program used another port: direct RAM where that is possible
        if not self.dirty:
            return
        self.dirty = False
        self.view()
        if self.regs[0] & 2 and any(x & 0x200 for x in self.maps):
            low = {}
        else:
            low = {a: c for a in range(0, 0xA0000, KB) if (c := self.cellat(a))}
        new = {a: c for a in range(0x100000, 0x1000000, KB) if (c := self.cellat(a))}
        whole = len(low) == 0xA0000 // KB and len(set(low.values())) == len(low)
        if whole:
            self.win = False
            self.uc.mem_unmap(0, 0xA0000)
            self.uc.mem_map_ptr(0, 0xA0000, UC_PROT_ALL, self.ptr)
            new.update(low)
        if len(set(new.values())) != len(new):                            # aliases of a wrong layout above 1 MB are not modelled: unmapped
            new = low if whole else {}
        for a, c in new.items():
            self.buf[a:a + KB] = self.chips[c[0]][c[1]:c[1] + KB]
        self.tr, self.on = new, {a & ~0xFFFF for a in new if a >= 0x100000}
        for a in self.on:
            for q in range(a, a + 0x10000, 0x1000):              # pages opened as a floating bus by an earlier access
                try:
                    self.uc.mem_unmap(q, 0x1000)
                except UcError:
                    pass
            self.uc.mem_map_ptr(a, 0x10000, UC_PROT_ALL, self.ptr + a)

    def view(self):              # what the CPU reads at C0000-FFFFF, by 16 KB blocks: EMS page (FFh here), shadow RAM, ROM
        if self.rom is None:
            return
        for n in range(16):
            sh = self.regs[0] & 2 and self.regs[0] & (0x10 if n >= 12 else 8 if n >= 8 else 0)
            v = b'\xFF' * 0x4000 if self.page(0xC0000 + n * 0x4000) is not None else (self.shadow if sh else self.rom)[n * 0x4000:n * 0x4000 + 0x4000]
            if v != self.seen[n]:
                self.uc.mem_write(0xC0000 + n * 0x4000, v)
                self.seen[n] = v

    def fake_vga(self):          # 512 bytes; its init says so at port E0h (nothing else in the model uses it)
        rom = bytearray(512)
        rom[0:9] = bytes([0x55, 0xAA, 1, 0x50, 0xE6, 0xE0, 0x58, 0xCB, 0])
        rom[511] = -sum(rom) & 255
        self.uc.mem_write(0xC0000, bytes(rom))

    def reset(self):
        super().reset()
        if self.rom is None:     # boot() has made its last change to the ROMs
            self.rom = bytes(self.uc.mem_read(0xC0000, 0x40000))
            s = bytearray(b'\xFF' * 0x30000 + self.rom[0x30000:])
            s[0x30000 + self.romfix] ^= 1                                # shadow RAM: the same BIOS but for one unused byte
            self.shadow, self.seen = bytes(s), [self.rom[i:i + 0x4000] for i in range(0, 0x40000, 0x4000)]
            self.view()

    def _mrd(self, uc, a, size, ud):
        v = 0
        for i in range(size):
            c = self.cellat(a + i)
            v |= (self.chips[c[0]][c[1]] if c else (self.last >> 8 * i & 255 if self.floating else 0xFF)) << 8 * i
        self.last = v
        return v

    def _mwr(self, uc, a, size, val, ud):
        self.last = val
        for i in range(size):
            c = self.cellat(a + i)
            if c:
                self.chips[c[0]][c[1]] = val >> 8 * i & 255

    # ---- ports
    def a20on(self): return self.a20 or bool(self.p92 & 2)

    def _in(self, uc, port, size, ud):
        if 0x1EC <= port <= 0x1EF:
            if not self.there:
                return 0xFFFF if size == 2 else 0xFF
            if port == 0x1EF:
                self.rd = self.idx
                return self.regs.get(self.idx & 7, 0xFF)
            return {0x1EC: self.maps[self.mar & 63], 0x1ED: self.idx, 0x1EE: self.mar}[port]
        self.settle()
        if port == 0x92:
            return self.p92
        return super()._in(uc, port, size, ud)

    def pulse(self):
        if self.a20on():
            self.reset_req = True
        else:
            self.hang = 'reset with A20 closed'
        self.uc.emu_stop()

    def _out(self, uc, port, size, val, ud):
        if port == 0x1ED:
            self.rd = None
            if val & 0xF8 and val != 0xFF:
                self.bad.append('index %02X' % val)
            if self.there:
                self.idx = val & 255
        elif port == 0x1EF:
            i, val = self.idx & 7, val & 255
            old = self.regs.get(i, 0xFF)
            self.wr.append((i, old, val, self.resets))
            if (self.rd != self.idx and i not in (2, 3)) or i == 4 or i == 7:
                self.bad.append('CR%d: %02X to %02X%s' % (i, old, val, '' if self.rd == self.idx else ' unread'))
            if self.there and i < 7:
                if i == 0 and val & 2 and not old & 2 and any(x & 0x200 for x in self.maps):
                    self.bad.append('EMS on before its registers are set (p. 76)')
                self.regs[i] = val & 15 | old & 0xF0 if i == 4 else val
                if old != val:
                    self.redecode()
        elif port == 0x1EE:
            self.mar = val & 255
            self.wr.append(('MAR', None, val, self.resets))
        elif port == 0x1EC:
            self.wr.append(('MR', self.maps[self.mar & 63], val, self.resets))
            if size != 2:
                self.bad.append('map register written as a byte (p. 83)')
            if self.there:
                self.maps[self.mar & 63] = val & 0xFFF
                if self.regs[0] & 2:
                    self.redecode()
        else:
            self.settle()
            val &= 255 if size == 1 else 0xFFFF
            if port == 0x92:
                old, self.p92 = self.p92, val & 3
                if val & 1 and not old & 1:
                    self.pulse()
            elif port == 0x64 and val == 0xFE:
                self.pulse()
            elif port == 0xE0:
                self.vga += 1
            else:
                super()._out(uc, port, size, val, ud)


def run(b, fitted, until=None, **k):
    m = HT22(b, fitted, **k)
    before = m.snap()
    stop = until or 0xF0000 + b[1]['post_setup_hook']
    cs, ip = m.boot(stop, max_insn=120_000_000, max_resets=40)
    m.done = (cs << 4) + ip == stop and not m.hang
    m.size = int.from_bytes(m.peek(0x413, 2), 'little'), m.cmos[0x30] | m.cmos[0x31] << 8
    m.text = bytes(m.uc.mem_read(0xB8000, 4000))[::2].decode('latin-1')  # screen-textonly: POST report and notice texts only; no colour is asserted here
    m.same = before == m.snap()
    return m


def own(m):                      # every KB that POST reports is a cell of its own
    c = [m.cellat(a) for a in range(0, 0x100000 + m.size[1] * KB if m.size[1] else (m.size[0] + 1) * KB, KB) if not 0xA0000 <= a < 0x100000]
    return None not in c and len(set(c)) == len(c)


def say(m): return 'done=%s hang=%s post=%02X layout=%02X base=%d ext=%d CR=%s sized=%s vga=%d resets=%d a20=%d 92h=%d index=%02X stray=%d maps=%d bad=%s notes=%s' % (
    m.done, m.hang, getattr(m, 'last_post', 0), m.code(), *m.size, ' '.join('%02X' % m.regs[i] for i in range(7)), m.sized, m.vga, m.resets, m.a20on(), m.p92, m.idx, m.stray,
    sum(x != 0 for x in m.maps), m.bad[:4], [n.hex() for n in m.notes])


def want(m, code):               # CR0-CR6 as POST must leave them: layout, end, bit 2, one wait state; everything else as it was found
    t, f = sum(LAY[code]), m.first
    r = {0: (code & 7) << 5 | (4 if t > 1024 else 0), 1: f[1] & 0xBF | code << 2 & 0x40, 2: f[2] if f[3] else 0xCC, 3: end(t), 4: f[4], 5: f[5] & 0x7F, 6: f[6] & 0xFE | code >> 3 & 1}
    return m.regs == r and not any(m.maps) and not m.bad


def good(m, code):
    return m.done and m.code() == code and want(m, code) and m.size == sizes(code) and own(m) and m.vga == 1 and not m.a20on() and bytes(m.uc.mem_read(0xC0000, 0x40000)) == m.rom


PLAIN = [(0x472, b'\x34\x12')]
RUN = {0: 0xA4, 2: 0xCC, 3: 0x40, 4: 0x10}                                # 1M 1M in use, 4 MB
USED = [(n * 5 & 0x1F | 0x200) for n in range(64)]                        # every page mapped somewhere in the first 512 KB
LEFT = {**RUN, 0: 0xBF, 3: 0x10, 5: 0xA2}                                 # EMS, both shadows, the other map set, memory above 1 MB kept for EMS, sleep mode, CAS sharing (not Atlas's)
LOW = {**RUN, 3: 0x05}                                                    # board memory ends at 320 KB
def warm(b, regs=LEFT, maps=USED, **k): return run(b, (M, M), sysflag=True, regs=regs, maps=maps, ram=PLAIN, ext=3072, **k)          # extended memory in CMOS, from the cold start before: a warm start does not size it again
def warmed(m): return good(m, 5) and not m.sized and m.resets == 1


def resume(b, **k):
    pat = bytes((i * 7 + (i >> 8)) & 255 for i in range(0x34000 - 0x6000))
    a = dict(regs=LEFT, maps=USED, index=5, code=0x0A, sysflag=True)
    a.update(k)
    return run(b, (M, M), until=TRAP, ram=[(0x6000, pat), (0x467, TRAP.to_bytes(2, 'little') + b'\0\0'), (TRAP, b'\xEB\xFE')], **a)
def resumed(m, index=5): return m.done and m.same and m.regs == m.first and not m.wr and m.maps == USED and m.idx == index


def again(b):                    # started by a port 92h reset; then a program resets the CPU the same way, without clearing bit 0 itself
    m = resume(b, p92=3)
    m.reset_req, m.latch = False, m.p92
    m._out(m.uc, 0x92, 1, m.p92 | 1, None)
    return m


def a20(b, al, kbc):
    m = run(b, (S, S))
    m.settle()
    m.a20, m.p92, m.wr, m.idx = kbc, 2, [], 6
    m.uc.reg_write(UC_X86_REG_AX, al)
    m.uc.reg_write(UC_X86_REG_DX, 0xBEEF)
    m.call('kbc_a20', max_insn=5_000_000)
    m.held = m.uc.reg_read(UC_X86_REG_DX) == 0xBEEF and m.idx == 6 and not m.wr
    return m


def save(b):
    m = run(b, (S, S))
    m.settle()
    m.a20, m.p92, m.reset_req = False, 0, False
    m.call('cpu_reset_post', max_insn=2_000_000)
    return m


REGS = [UC_X86_REG_AX, UC_X86_REG_BX, UC_X86_REG_CX, UC_X86_REG_DX, UC_X86_REG_SI, UC_X86_REG_DI, UC_X86_REG_BP, UC_X86_REG_DS, UC_X86_REG_ES]
def size_only(b, fitted, **k):   # ht22_size as POST calls it: what it chose, and whether registers, stack and notes came through
    m = HT22(b, fitted, regs={2: 0xCC, 3: 8}, maps=[0] * 64, **k)
    m.poke(0x500, bytes(range(256))); m.poke(0x380, bytes(range(100, 120)))
    val = [0x1111 * (i + 1) for i in range(len(REGS))]
    for r, v in zip(REGS, val):
        m.uc.reg_write(r, v)
    m.err = []
    try:
        m.call('ht22_size', max_insn=400_000)
    except UcError as e:
        m.err.append(str(e))
    m.held = not m.err and [m.uc.reg_read(r) for r in REGS] == val and m.uc.reg_read(UC_X86_REG_SP) == 0x100 and m.peek(0x580, 16) == bytes(range(128, 144)) and m.peek(0x380, 20) == bytes(range(100, 120))
    return m


def best(fitted):                # the most memory a listed layout gives with exactly the fitted parts
    return max((sum(b) for b in LAY.values() if all(fitted[i] == k for i, k in enumerate(b))), default=512)


def main():
    bad = []
    for k in (S, M, L):
        for i in (0, 1):
            p = CAS[k][:PINS[k]] + RAS[k, i][:PINS[k]] + ([RASA[k]] if i else [])
            if sorted(map(str, p)) != sorted(map(str, [*range(1, BITS[k]), *(['B'] if i else [])])):
                bad.append((k, i, p))
    for c, b in LAY.items():
        d = Decoder(c, b + (0,) * (4 - len(b)))
        cells = {d.linear(a) for a in range(0, d.total, KB)}
        if d.total != sum(b) * KB or None in cells or len(cells) != sum(b):
            bad.append(hex(c))
    check('T0 the model: every address bit on exactly one pin or bank select, every KB of the 20 layouts a cell of its own', not bad and len(LAY) == 20, str(bad))
    boards = sys.argv[1:] or sorted(p.parent.name for p in (ROOT / 'boards').glob('*/profile.inc') if re.search(r'^%define ATLAS_CHIPSET_BODY "src/chipset/ht22/', p.read_text(), re.M))
    if not boards:
        check('population: a board with the ht22 body', False, 'none', cnr=True)
    for bd in boards:
        body, ops, post = 'src/chipset/ht22/ht22.asm', 'src/chipset/ht22/ops.inc', 'src/core/post.asm'
        gone = lambda op: (r'^        %s\b[^\n]*\n' % op, '')
        jobs = dict(shipped=(), r1=(post, gone('CS_SIZE')), r2=(post, gone('CS_QUIET')), r3=(post, gone('CS_EARLY')), r4=('src/core/m9b.asm', gone('CS_A20_PRE')), r5=('src/core/at.asm', gone('CS_RESET_PRE')),
                    r6=(ops, (r'^(        cmp al, 0x10\n)        jne %%k\n', r'\1')), r6b=(body, (r'^\.n:     mov al, ah\n', '.n:     cmp al, al\n        mov al, ah\n')), r7=(ops, (r'^        mov dx, 0x1EF\n        out dx, al\n        cmp al, 0xCC\n', '        mov dx, 0x1EF\n        cmp al, 0xCC\n        je %%s\n        out dx, al\n%%s:\n        cmp al, 0xCC\n')), r8=(ops, (r'^        mov ax, 0x0803$', '        mov ax, 0x0003')),
                    r9=(body, (r'^        mov word \[bx \+ 0x1000\], 0x0FF0\n', '')), r10=(body, (r'^        jne \.a                  ; no MA9[^\n]*\n', '')),
                    r11=(body, (r'^        pop word \[es:bx\]\n', '        pop ax\n')), r12=(body, (r'^        loop \.m\n', '')), r13=(body, (r'^        test al, al\n        jnz \.x\n        mov es, ax[^\n]*\n', '        xor ax, ax\n        mov es, ax\n')),
                    r14=(body, (r'^\.got:   je \.ok$', '.got:   jmp .ok')), r15=(body, (r'^        mov bh, 0x04\n', '        mov bh, 0\n')),
                    r16=(ops, (r'^(        test al, al\n)        jnz %%k\n', r'\1        jz %%z\n        mov dx, 0x1ED\n        mov al, 0\n        out dx, al\n        mov dx, 0x1EF\n        in al, dx\n        and al, 0xE4\n        out dx, al\n        jmp %%k\n%%z:\n')),
                    r17=(ops, (r'^(        mov al, bl\n)        out dx, al\n', r'\1')), r17b=(body, (r'^(\.n:     mov al, ah\n        mov dx, 0x1ED\n)        out dx, al\n', r'\1')), r18=(body, (r', 0xFE       ;', ', 0x00       ;', 4)), r19=(body, (r'^        mov bl, 0x7F ', '        mov bl, 0xFF ')),
                    r20=(body, (r'^        jne \.a                  ; no MA10[^\n]*\n', '')), r21=(ops, (r'^        jnz %%k\n', '')))
        B = {}
        with ThreadPoolExecutor(3) as ex:
            fut = {k: ex.submit(build, bd, *v) for k, v in jobs.items()}
            for k, f in fut.items():
                try:
                    B[k] = f.result()
                except Exception as e:
                    check('%s build %s' % (bd, k), False, str(e)[:300], cnr=True)
        if len(B) != len(jobs):
            continue
        s = B['shipped']
        for fit, code in [(v, k) for k, v in LAY.items()] + MORE:
            m = run(s, fit)
            nm = '%s: banks of %s KB' % (bd, '+'.join(map(str, fit)))
            check('S1 %s give layout %02X, %d KB base, %d KB extended' % (nm, code, *sizes(code)), good(m, code) and m.sized == [1], say(m))
            check('S2 %s: 0588h and 058Ah-058Dh survive the sizing' % nm, len(m.notes) == 2 and m.notes[0] == m.notes[1], say(m))
        for fit, code in (((S,), 0), ((S, S), 1), ((M, 0, M), 4)):
            m = run(s, fit, floating=True)
            check('S1 %s: %s KB, an empty bank gives back the last word on the bus: not taken for RAM' % (bd, '+'.join(map(str, fit))), good(m, code), say(m))
        m = run(s, (S, S), chip=0x1F)
        check('S1 %s: the low bits of CR4 are settings, not the identification, and stay' % bd, good(m, 1), say(m))
        for nm, regs in (('EMS, shadow RAM, sleep mode and memory held back', LEFT), ('board memory ending at 320 KB', LOW)):
            m = warm(s, regs)
            check('S3 %s: warm start with %s: off, no sizing, layout unchanged' % (bd, nm), warmed(m), say(m))
            m = run(s, (M, M), sysflag=True, regs=regs, maps=USED)
            check('S3 %s: the same without 40:72: layout kept, extended memory found again' % bd, good(m, 5) and m.sized == [1] and not [w for w in m.wr if w[0] in (1, 6)], say(m))
        m = resume(s)
        check('S4 %s: resume 0Ah reaches the program, no register written, index as it was, all RAM unchanged' % bd, resumed(m), say(m))
        for chip in (0x00, 0x20, 0xF0, 0xFF, None):
            m = run(s, (S, S), chip=chip, p92=2)
            check('S5 %s: identification %s: no control or map register written' % (bd, 'absent' if chip is None else '%02Xh' % chip), not m.wr and not m.bad and m.idx == 0, say(m))
        m = run(s, ())
        check('S6 %s: no RAM: POST halts at F3h' % bd, not m.done and getattr(m, 'last_post', 0) == 0xF3 and not m.bad, say(m))
        m = again(s)
        check('S7 %s: a resume after a port 92h reset: bit 0 cleared, bit 1 kept; the next one works' % bd, resumed(m) and m.latch == 2 and m.reset_req, 'latch=%d %s' % (m.latch, say(m)))
        m = run(s, (M,), p92=3, sysflag=True)
        check('S7 %s: a normal POST after one closes A20 at both gates' % bd, good(m, 4), say(m))
        m = a20(s, 0, True)
        check('S8 %s: kbc_a20 closes A20 that port 92h held open, DX and the index kept' % bd, not m.a20on() and m.held, '92h=%d kbc=%s held=%s' % (m.p92, m.a20, m.held))
        m = a20(s, 2, False)
        check('S8 %s: kbc_a20 opens A20' % bd, m.a20 and m.held, '92h=%d kbc=%s held=%s' % (m.p92, m.a20, m.held))
        m = save(s)
        check('S9 %s: cpu_reset_post with A20 closed gives a clean reset' % bd, m.reset_req and not m.hang, 'hang=%s' % m.hang)
        wrong, lost = [], []
        fits = list(itertools.product((S, M, L), (0, S, M, L), (0, S, M, L), (0, S, M, L)))
        for fit in fits:
            m = size_only(s, fit)
            if sum(LAY.get(m.code(), ())) != best(fit) or any(fit[i] != k for i, k in enumerate(LAY.get(m.code(), ()))) and m.code() or m.bad:
                wrong.append((fit, hex(m.code()), best(fit), m.bad[:2]))
            if not m.held:
                lost.append((fit, m.err))
        check('S10 %s: %d populations: the layout is the largest one the parts can serve' % (bd, len(fits)), len(fits) == 192 and not wrong, '%d wrong %s' % (len(wrong), wrong[:4]))
        check('S10 %s: %d populations: registers, stack and 0580h-058Fh come through' % (bd, len(fits)), not lost, '%d lost %s' % (len(lost), lost[:4]))
        for fit in ((S, S, M), (M, L)):
            m = run(s, fit, order=True)
            check('S11 %s: %s KB on a chip that puts the larger parts first: back to 512 KB, POST completes' % (bd, '+'.join(map(str, fit))), good(m, 0), say(m))
        mixed, wrong = [(c, b) for c, b in LAY.items() if len(set(b)) > 1], []
        for (c, b), order in itertools.product(mixed, ('large', 'small')):
            m = size_only(s, b, order=order)
            moved = b[0] != (max if order == 'large' else min)(b)
            if m.code() != (0 if moved else c) or m.regs[3] != end(sum(LAY[m.code()])) or m.bad or not m.held:
                wrong.append((hex(c), order, hex(m.code()), m.regs[3], m.held, m.bad[:2]))
        check('S11 %s: %d mixed layouts, larger or smaller parts first: 512 KB when bank 0 is not at address 0, else the full layout' % (bd, len(mixed)), len(mixed) == 10 and not wrong, str(wrong[:4]))
        m = run(s, (M,))
        check('S12 %s: the POST line' % bd, bool(re.search(r'Chipset +HT22 \(untested\), layout 04\s', m.text)), repr(re.sub(' +', ' ', m.text))[:500])
        m = run(s, (S, S), chip=None, regs={2: 0xC0})
        check('S12 %s: without the chip and without RAM no report, F3h (the line for another board: S13)' % bd, getattr(m, 'last_post', 0) == 0xF3, say(m))
        m = other(s)
        check('S13 %s: a board without an HT22 and with RAM of its own: nothing written, POST completes and says so' % bd, m.done and not m.wr and 'No HT22 found' in m.text and m.size[0] == 639, say(m))

        m = run(B['r1'], (S, S)); check('RED R1 %s: no CS_SIZE' % bd, not good(m, 1) and m.size[0] == 511, say(m))
        m = warm(B['r2']); check('RED R2 %s: no CS_QUIET, EMS stays on through a warm start and hides RAM' % bd, not warmed(m) and m.regs[0] & 2 and m.stray, say(m))
        m = warm(B['r2'], LOW); check('RED R2 %s: no CS_QUIET, memory above 320 KB is missing' % bd, not warmed(m) and m.size[0] != 639, say(m))
        m = run(B['r3'], (S, S)); check('RED R3 %s: no CS_EARLY, there is no memory at all' % bd, not m.done and getattr(m, 'last_post', 0) == 0xF3, say(m))
        m = again(B['r3']); check('RED R3 %s: no CS_EARLY, the second port 92h reset does not come' % bd, m.latch == 3 and not m.reset_req, 'latch=%d' % m.latch)
        m = a20(B['r4'], 0, True); check('RED R4 %s: no CS_A20_PRE, A20 stays open' % bd, m.a20on(), '92h=%d' % m.p92)
        m = save(B['r5']); check('RED R5 %s: no CS_RESET_PRE, the reset hangs' % bd, bool(m.hang), 'hang=%s' % m.hang)
        m = run(B['r6'], (S, S), chip=0x20); check('RED R6 %s: without the identification in CS_EARLY another chip is written' % bd, bool(m.wr), say(m))
        m = other(B['r6b']); check('RED R6b %s: without the one in ht22_id a board of another kind is written' % bd, bool(m.wr), say(m))
        m = run(B['r7'], (S, S)); check('RED R7 %s: CR2 bits 7-6 left' % bd, not m.done and getattr(m, 'last_post', 0) == 0xF3, say(m))
        m = run(B['r8'], (S, S)); check('RED R8 %s: CR3 left at 0' % bd, not m.done and getattr(m, 'last_post', 0) == 0xF3, say(m))
        m = run(B['r9'], (S,), floating=True); check('RED R9 %s: without the other word on the bus an empty bank looks fitted' % bd, not good(m, 0) and m.code() != 0, say(m))
        m = size_only(B['r10'], (S,)); check('RED R10 %s: without the MA9 question 256K parts are taken for 1M parts' % bd, m.code() == 4, 'layout=%02X' % m.code())
        m = size_only(B['r11'], (S, S)); check('RED R11 %s: notes not carried' % bd, not m.held, str(m.err))
        m = run(B['r12'], (S, S)); check('RED R12 %s: EMS switched on over rubbish in the map registers is seen' % bd, any('EMS on before' in x for x in m.bad), say(m))
        m = run(B['r13'], (M, M), sysflag=True, regs=RUN, maps=[0] * 64); check('RED R13 %s: a layout in use measured again is seen' % bd, bool([w for w in m.wr if w[0] in (1, 6)]), say(m))
        try:
            m = run(B['r14'], (S, S, M), order=True); r14 = (not good(m, 0), say(m))
        except (UcError, RuntimeError) as e:
            r14 = (True, 'ran away: %s' % e)
        check('RED R14 %s: without the check of the low cell the other order loses the stack' % bd, *r14)
        kept = [hex(c) for c, b in mixed for m in [size_only(B['r14'], b, order='large')] if b[0] != max(b) and m.code() == 0 and m.held]
        check('RED R14 %s: the same on every mixed layout that moves bank 0' % bd, not kept, str(kept))
        m = run(B['r15'], (M,)); check('RED R15 %s: CR0 bit 2 left 0 on a 2 MB board is seen' % bd, not good(m, 4) and not m.regs[0] & 4, say(m))
        m = resume(B['r16']); check('RED R16 %s: EMS switched off under a resuming program is seen' % bd, not resumed(m) and not m.regs[0] & 2, say(m))
        m = resume(B['r17']); check('RED R17 %s: the index register is not put back' % bd, m.idx != 5 or not resumed(m), say(m))
        m = a20(B['r17b'], 0, True); check('RED R17b %s: the same in kbc_a20' % bd, not m.held, 'index=%02X' % m.idx)
        m = run(B['r18'], (L, L)); check('RED R18 %s: 16 MB written as 00h switches all memory off' % bd, not good(m, 9), say(m))
        m = warm(B['r19']); check('RED R19 %s: sleep mode left on' % bd, not warmed(m) and m.regs[5] & 0x80, say(m))
        m = size_only(B['r20'], (M,)); check('RED R20 %s: without the MA10 question 1M parts are taken for 4M parts' % bd, m.code() == 8, 'layout=%02X' % m.code())
        m = resume(B['r21']); check('RED R21 %s: CS_EARLY writing on a resume is seen' % bd, not resumed(m) and m.regs[3] == 8, say(m))
    print('PASS %d FAIL %d COULD-NOT-RUN %d' % (tally['PASS'], tally['FAIL'], tally['COULD-NOT-RUN']))
    sys.exit(1 if tally['FAIL'] else (2 if tally['COULD-NOT-RUN'] or not tally['PASS'] else 0))


class Other(HT22):               # a board without the chip: 640 KB of plain RAM, ports 1ECh-1EFh empty
    def cellat(self, a): return (1, a) if a < 0xA0000 else None
def other(b):
    global HT22
    keep, HT22 = HT22, Other
    try:
        return run(b, (S, M), chip=None)
    finally:
        HT22 = keep


if __name__ == '__main__':
    main()
