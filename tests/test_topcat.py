# SPDX-License-Identifier: MIT
"""The TOPCAT chipset body (src/chipset/topcat) and the ops it needs in shared code, under Unicorn, on a model written from the VLSI data manual.
python tests/test_topcat.py [board ...]   (default: every board whose profile names the topcat body)   Exit 0 all PASS, 1 any FAIL, 2 could not run.
Evidence label U: a model, not iron, and the ONLY evidence there is: no emulator has this chipset with a 286 and no board has run this code. Model and firmware come
from the same book, so this cannot show that the book is right. No refresh, no timing, no page mode, no parity; an empty socket drops writes and reads FFh or, in one run,
the last word on the bus.

THE MODEL (VLSI TOPCAT data manual, October 1990, VL82C320): index ECh / data EDh (4-39); FBh / F9h unlock and lock (4-33), locked at power-on here with the index on
another register (the book does not say), both as the manual has it (no access) and as the later separate data sheet has it (index and reads work, writes do not);
RAMMAP 03h and its maps (Table 1, 4-13); RAMMOV 04h (Table 2, 4-14); RAMSET 05h bits 1-0, interleave on address bit 1 or 10 (4-15); row and column pins by Tables 4-6 and
their notes (4-16 to 4-18), and a fitted part ignores the pins it does not have; maps 1Eh and 1Fh show the 384 KB above 640 KB at the top (4-13); SLTPTR 02h (4-25);
the backfill window (4-26, 4-28); 16h bits 5-4, 512-640 KB to the slots (4-41); port 92h bit 1 and EEh ORed with the keyboard controller's A20 (4-31); port 92h bit 0 a
latch ORed with the controller's reset (4-32); a CPU reset with A20 closed hangs (4-32); configuration survives a CPU reset (4-35).
Interleave on bit 1 is decoded below 640 KB only.

T0 the model's own tables: in every map and interleave each address bit of a region is used exactly once
S1 populations: map, bank order, SLTPTR, base and extended size, one sizing run, EMS and shadow off, every address of the map a cell of its own, A20 closed at the end
S2 0588h and 058Ah-058Dh are the same after the sizing run as before it, and so are the registers and the stack
S3 warm start after a program left EMS, backfill, shadow RAM, the slot window and a low SLTPTR on: off, map unchanged; the same without 40:72: map in use is kept
S4 resume (CMOS 0Fh = 0Ah): nothing written to the chip, all RAM unchanged     S5 another version number: no register written
S6 no RAM: POST halts at F3h   S7 a program's port 92h reset   S8 kbc_a20 closes A20 that 92h opened, and opens it   S9 cpu_reset_post with A20 closed
S10 the sizing alone on every population with something in socket 0 (192), against the best map found by a search in Python
RED (scratch copies): R1 no CS_SIZE; R2 sizing inside chipset_init; R3 MA9 asked on a row bit; R4 no part test; R5 the notes not carried; R6 no CS_QUIET;
R7 no CS_EARLY; R8 no CS_A20_PRE; R9 no CS_RESET_PRE; R10 interleave left on bit 1; R11 no other word on the bus before the read-back; R12 no unlock; R13 the stack
not carried to another socket; R14 a map in use is measured again; R15 RAMMOV never used to look into the other sockets.
NOT DRIVEN: page mode off during the sizing and the access after it; the model has no page mode, so nothing here shows that they are needed or enough."""
import sys, os, re, json, mmap, ctypes, shutil, tempfile, subprocess, pathlib, collections, itertools
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from harness import *

tally = collections.Counter()
TRAP = 0x5000
KB = 1024
S, M, L = 512, 2048, 8192                         # a bank of 256K, 1M, 4M parts, in KB
MAPS = {0: (S,), 1: (S, S), 2: (S, S, S), 3: (S,) * 4, 4: (M,), 5: (S, M), 6: (S, S, M), 7: (M, M), 8: (M, M, S), 9: (S, S, M, M), 0x0A: (M,) * 3, 0x0B: (M,) * 4, 0x0C: (L,),
        0x0D: (S, L), 0x0E: (S, S, L), 0x0F: (M, L), 0x10: (M, M, L), 0x11: (L, L), 0x12: (L, L, S), 0x13: (S, S, L, L), 0x14: (L, L, M), 0x15: (M, M, L, L), 0x16: (L,) * 3,
        0x17: (L,) * 4, 0x1E: (M,), 0x1F: (S, S)}                                                                                     # Table 1
MOV = ['3210', '3021', '3120', '3012', '3102', '2301', '2103', '2013', '1320', '1230', '1023', '0321', '0231', '0213', '0132', '0123']      # Table 2: sockets 3 2 1 0
SOCK = [[3 - t.index(str(l)) for l in range(4)] for t in MOV]                                                                          # logical bank -> socket
# fitted sockets 0-3 -> map, RAMMOV, SLTPTR, base KB (40:13), extended KB
POP = [((S,), 0x00, 0, 0x08, 511, 0), ((S, S), 0x1F, 0, 0x16, 639, 384), ((S,) * 3, 0x02, 0, 0x18, 639, 512), ((S,) * 4, 0x03, 0, 0x20, 639, 1024), ((M,), 0x1E, 0, 0x26, 639, 1408),
       ((S, M), 0x05, 0, 0x28, 639, 1536), ((S, S, M), 0x06, 0, 0x30, 639, 2048), ((M, M), 0x07, 0, 0x40, 639, 3072), ((M, M, S), 0x08, 0, 0x48, 639, 3584),
       ((S, S, M, M), 0x09, 0, 0x50, 639, 4096), ((M,) * 3, 0x0A, 0, 0x60, 639, 5120), ((M,) * 4, 0x0B, 0, 0x80, 639, 7168), ((L,), 0x0C, 0, 0x80, 639, 7168),
       ((S, L), 0x0D, 0, 0x88, 639, 7680), ((S, S, L), 0x0E, 0, 0x90, 639, 8192), ((M, L), 0x0F, 0, 0xA0, 639, 9216), ((M, M, L), 0x10, 0, 0xC0, 639, 11264),
       ((L, L), 0x11, 0, 0xFF, 639, 0x3B80), ((L,) * 4, 0x11, 0, 0xFF, 639, 0x3B80),
       ((M, S), 0x05, 5, 0x28, 639, 1536), ((M, S, S), 0x06, 3, 0x30, 639, 2048), ((L, M), 0x0F, 5, 0xA0, 639, 9216), ((S, 0, S), 0x1F, 1, 0x16, 639, 384), ((S, 0, 0, M), 0x05, 8, 0x28, 639, 1536)]


def build(board, rel=None, *edits):
    """a scratch copy of the tree, one file edited (each edit exactly as many matches as it says, 1 by default), built with a symbol map: image, symbols"""
    d = pathlib.Path(tempfile.mkdtemp(prefix='topcat-'))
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


def pins(part, ways, word, m):
    """Tables 4-6: (select bits, column bits MA0-MA10, row bits MA0-MA10) as CPU address bit numbers; the pins the table leaves empty by its notes"""
    row = [18, 17, 16, 15, 14, 13, 12]
    sel = {1: [], 2: [1] if word else [10], 4: [1, 2] if word else [10, 11]}[ways]
    c = [3, 4, 5, 6, 7, 8, 9] + ([10, 11 if ways == 4 else 2] if word and ways > 1 else [1, 2])
    if part == S:
        return sel, c + [11 if m in (9, 0x13) else 10, 12 if m == 0x13 else 11], row + {1: [11, 10], 2: [11, 19], 4: [20, 19]}[ways] + [20 if m in (5, 6) else 21, 22 if m in (0x0D, 0x0E) else 23]
    if part == M:
        return sel, c + [{1: 10, 2: 11, 4: 12}[ways], 12 if m == 0x15 else 11], (row[:6] + [22] if ways == 4 else row) + {1: [11, 19, 20], 2: [20, 19, 21], 4: [20, 19, 21]}[ways] + [22 if m in (0x0F, 0x10) else 23]
    return sel, c + {1: [10, 11], 2: [11, 12], 4: [12, 13]}[ways], {1: row + [20, 19, 21, 22], 2: row[:6] + [22, 20, 19, 21, 23], 4: row[:5] + [24, 22, 20, 19, 21, 23]}[ways]


def regions(m, ramset):
    """map code -> [(size, first logical bank, ways, word?, part)] in address order"""
    b = MAPS.get(m, ())
    wa, wb = not ramset & 2, not ramset & 1
    if len(b) == 4 and len(set(b)) == 1 and wa == wb:
        return [(4 * b[0] * KB, 0, 4, wa, b[0])]
    out = []
    for p, w in ((0, wa), (2, wb)):
        q = b[p:p + 2]
        if len(q) == 2 and q[0] == q[1]:
            out.append((2 * q[0] * KB, p, 2, w, q[0]))
        else:
            out += [(k * KB, p + i, 1, w, k) for i, k in enumerate(q)]
    return out


WIDTH = {S: 9, M: 10, L: 11}
class Decoder:
    """(map, RAMMOV, RAMSET, fitted) -> socket and byte offset in it for an address of the unmoved linear map"""
    def __init__(self, m, mov, ramset, fitted):
        self.r, base = [], 0
        for size, bank, ways, word, part in regions(m, ramset):
            sel, col, row = pins(part, ways, word, m)
            socks = []
            for i in range(ways):
                k = SOCK[mov & 15][bank + i]
                f = fitted[k] if k < len(fitted) else 0
                n = WIDTH.get(f, 0)
                socks.append((k, row[:n] + col[9:n]) if f else None)
            self.r.append((base, base + size, sel, col[7:9], socks))
            base += size
        self.total = base
        self.word = any(sel and sel[0] == 1 for _, _, sel, _, _ in self.r)

    def __call__(self, a):
        for lo, hi, sel, c78, socks in self.r:
            if lo <= a < hi:
                i = 0
                for n, b in enumerate(sel):
                    i |= (a >> b & 1) << n
                s = socks[i]
                if s is None:
                    return None
                v = 0
                for b in s[1]:
                    v = v << 1 | a >> b & 1
                return s[0], v << 10 | a & 0x3F9 | (a >> c78[0] & 1) << 1 | (a >> c78[1] & 1) << 2
        return None


class Topcat(Machine):
    def __init__(self, b, fitted, version=0xE0, regs=(), code=0, sysflag=False, p92=0, ram=(), floating=False, lock='manual', start=True):
        self.regs = {0: version, 1: 0xFF, 2: 0xFF, 3: 0xE0, 4: 0xF0, 5: 0x3C, 6: 0, 7: 0xFF, 8: 0xB7, 9: 0xFF, 0x0A: 0xB7, 0x13: 1, 0x14: 6}      # Table 15, 4-43
        self.regs.update({r: 0 for r in (*range(0x0B, 0x13), 0x16)})
        self.regs.update(regs)
        self.fitted = tuple(fitted) + (0,) * (4 - len(fitted))
        self.idx, self.lock, self.locked, self.p92, self.eidx, self.floating, self.last = 0x10, lock, True, p92, 0, floating, 0xFFFF
        self.pages = [[0, 0] for _ in range(64)]
        self.chip = [bytearray(k * KB) for k in self.fitted]
        self.wr, self.sized, self.inits, self.stray, self.hang, self.notes = [], [], 0, [], None, []
        img, syms = b
        self.buf = mmap.mmap(-1, 0x1000000)
        self.ptr = ctypes.addressof(ctypes.c_char.from_buffer(self.buf))
        self.tr, self.on, self.win, self.dirty = {}, set(), True, True
        c = cmos_default(); c[0x0F] = code
        super().__init__(img, syms, c, ram_kb=1024)
        self.uc.mem_unmap(0, 0xA0000)
        self.uc.mmio_map(0, 0xA0000, self._mrd, None, self._mwr, None)
        if sysflag:
            self.kbc_status |= 4
        self.add_card(0x3D4)
        if 'mon_window' in syms: self.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')          # no timer in the model
        for s, f in (('chipset_init', self._ini), ('topcat_size', self._siz), ('topcat_size.x', self._end)):
            self.uc.hook_add(UC_HOOK_CODE, f, None, 0xF0000 + syms[s], 0xF0000 + syms[s])
        self.redecode()
        for a, v in ram:
            self.poke(a, v)
        self.settle()

    def _ini(self, *a): self.inits += 1
    def _siz(self, *a): self.sized.append(self.resets); self.notes.append(self.note())
    def _end(self, *a): self.notes.append(self.note())
    def note(self): return self.peek(0x588, 1) + self.peek(0x58A, 4)

    def ems(self): return self.regs[0x0B] & 0xC0 == 0xC0 and self.regs[2] >= 0x0A and self.dec.total >= 0x100000 and self.regs[3] & 0x1F < 0x1E

    def phys(self, a):           # CPU address -> address in the unmoved linear map, or None: slot bus or ROM
        p, t, m = self.regs[2], self.dec.total, self.regs[3] & 0x1F
        end = 0x1000000 if p >= 0xFE else (0x10 if 0x0A <= p < 0x10 else p) << 16
        w = self.regs[0x16] >> 4 & 3
        if a >= end or 0xA0000 <= a < 0x100000 or a >= 0xFE0000 or (w & 2 and not self.regs[0x0B] & 0x40 and (0x90000 if w == 2 else 0x80000) <= a < 0xA0000):
            return None
        if a < t:
            return a
        return a - t + 0xA0000 if m in (0x1E, 0x1F) and a < t + 0x60000 else None

    def cellat(self, a):         # CPU address -> (chip, byte) or None
        if 0x40000 <= a < 0xA0000 and self.ems():
            n = 0x0C + (a - 0x40000) // 0x4000
            self.stray.append(a)
            a = ((self.pages[n][1] & 7) << 8 | self.pages[n][0]) << 14 | a & 0x3FFF
        else:
            a = self.phys(a)
        c = None if a is None else self.dec(a)
        return c and (self.chip[c[0]], c[1])

    def peek(self, a, n):
        if not self.win:
            return bytes(self.uc.mem_read(a, n))
        return bytes(c[0][c[1]] if c else 0xFF for c in map(self.cellat, range(a, a + n)))

    def poke(self, a, v):
        for i, x in enumerate(v):
            c = self.cellat(a + i)
            if c:
                c[0][c[1]] = x

    def snap(self):              # the CPU's view goes back into the chips; a copy of the chips
        for a, c in self.tr.items():
            self.chip[c[0]][c[1]:c[1] + KB] = self.buf[a:a + KB]
        return [bytes(c) for c in self.chip]

    def redecode(self):          # a map, socket, interleave or window register changed: every access is decoded on its own until settle()
        for a, c in self.tr.items():
            self.chip[c[0]][c[1]:c[1] + KB] = self.buf[a:a + KB]
        self.tr = {}
        for a in self.on:
            self.uc.mem_unmap(a, 0x10000)
        self.on = set()
        if not self.win:
            self.uc.mem_unmap(0, 0xA0000)
            self.uc.mmio_map(0, 0xA0000, self._mrd, None, self._mwr, None)
        self.win, self.dirty = True, True
        self.dec = Decoder(self.regs[3] & 0x1F, self.regs[4], self.regs[5], self.fitted)

    def settle(self):            # the program is done with the chip (it used another port): direct RAM where that is possible
        if not self.dirty:
            return
        self.dirty = False
        if self.dec.word:
            return
        new = {}
        for a in [*range(0, 0xA0000, KB), *range(0x100000, 0x1000000, KB)]:
            p = self.phys(a)
            c = None if p is None else self.dec(p)
            if c:
                new[a] = c
        if not self.ems() and all(a in new for a in range(0, 0xA0000, KB)) and len(set(new.values())) == len(new):
            self.win = False
            self.uc.mem_unmap(0, 0xA0000)
            self.uc.mem_map_ptr(0, 0xA0000, UC_PROT_ALL, self.ptr)
        else:                     # below 640 KB every access stays decoded; above 1 MB aliases of a wrong map are not modelled: unmapped
            new = {a: c for a, c in new.items() if a >= 0x100000} if len(set(new.values())) == len(new) else {}
        for a, c in new.items():
            self.buf[a:a + KB] = self.chip[c[0]][c[1]:c[1] + KB]
        self.tr, self.on = new, {a & ~0xFFFF for a in new if a >= 0x100000}
        for a in self.on:
            for q in range(a, a + 0x10000, 0x1000):              # pages opened as a floating bus by an earlier access
                try:
                    self.uc.mem_unmap(q, 0x1000)
                except UcError:
                    pass
            self.uc.mem_map_ptr(a, 0x10000, UC_PROT_ALL, self.ptr + a)

    def _mrd(self, uc, a, size, ud):
        v = 0
        for i in range(size):
            c = self.cellat(a + i)
            v |= (c[0][c[1]] if c else (self.last >> 8 * i & 255 if self.floating else 0xFF)) << 8 * i
        self.last = v
        return v

    def _mwr(self, uc, a, size, val, ud):
        self.last = val
        for i in range(size):
            c = self.cellat(a + i)
            if c:
                c[0][c[1]] = val >> 8 * i & 255

    def a20on(self): return self.a20 or bool(self.p92 & 2)

    def _in(self, uc, port, size, ud):
        if port in (0xEC, 0xED):
            if self.locked and self.lock == 'manual':
                return 0xFF
            return self.idx if port == 0xEC else self.regs.get(self.idx, 0xFF)
        self.settle()
        if port == 0x92:
            return self.p92 | 0xFC
        if port in (0xEE, 0xEF) and not self.locked:
            if port == 0xEE:
                self.p92 |= 2
            else:
                self.pulse()
            return 0xFF
        return super()._in(uc, port, size, ud)

    def pulse(self):
        if not self.a20on():
            self.hang = 'reset with A20 closed'
        elif self.p92 & 1:
            self.hang = 'reset while the port 92h latch is set'
        else:
            self.reset_req = True
        self.uc.emu_stop()

    def _out(self, uc, port, size, val, ud):
        val &= 255
        if port == 0xFB:
            self.locked = False
        elif port == 0xF9:
            self.locked = True
        elif 0xE8 <= port <= 0xEF and self.locked and not (self.lock == 'sheet' and port in (0xE8, 0xEC)):
            self.wr.append(('locked', port, self.resets))
        elif port == 0xEC:
            self.idx = val
        elif port == 0xED:
            self.wr.append((self.idx, val, self.resets))
            if 2 <= self.idx <= 0x16:
                val |= {3: 0x60, 4: 0xF0, 5: 0x10, 7: 0x20, 8: 4, 9: 0x20, 0x0A: 4}.get(self.idx, 0)      # bits that read 1 (Table 14, 4-42)
                old, self.regs[self.idx] = self.regs.get(self.idx), val
                if self.idx in (2, 3, 4, 5, 0x0B, 0x16) and old != val:
                    self.redecode()
        elif port == 0xE8:
            self.eidx = val & 63
        elif port in (0xEA, 0xEB):
            self.pages[self.eidx][port - 0xEA] = val
        else:
            self.settle()
            if port == 0x92:
                old, self.p92 = self.p92, val & 3
                if val & 1 and not old & 1:
                    self.p92 &= ~1
                    self.pulse()
                    self.p92 |= 1
            elif port == 0x64 and val == 0xFE:
                self.pulse()
            else:
                super()._out(uc, port, size, val, ud)


def run(b, fitted, until=None, **k):
    m = Topcat(b, fitted, **k)
    before = m.snap()
    end = until or 0xF0000 + b[1]['post_setup_hook']
    cs, ip = m.boot(end, max_insn=120_000_000, max_resets=40)
    m.done = (cs << 4) + ip == end and not m.hang
    m.base = int.from_bytes(m.peek(0x413, 2), 'little')
    m.ext = m.cmos[0x30] | m.cmos[0x31] << 8
    m.same = before == m.snap()
    m.quiet = not any(m.regs[r] for r in range(0x0B, 0x13)) and not m.regs[0x16] & 0x30
    m.maps = [(i, v, r) for i, v, r in m.wr if i in (3, 4)]
    m.got = m.regs[3] & 0x1F, m.regs[4] & 15, m.regs[2], m.base, m.ext
    return m


def own(m):                      # every KB the CPU can reach on the board is a cell of its own, and nothing below the end is missing
    top = 0x100000 + m.ext * KB if m.ext else (m.base + 1) * KB
    c = [m.phys(a) for a in range(0, top, KB) if not 0xA0000 <= a < 0x100000]
    d = [None if a is None else m.dec(a) for a in c]
    return None not in d and len(set(d)) == len(d)


def say(m): return 'a20=%d done=%s hang=%s post=%02X map=%02X order=%d end=%02X base=%d ext=%d sized=%s last map write in pass %s chipset_init=%d resets=%d quiet=%s stray=%d ramset=%02X notes=%s' % (
    m.a20on(), m.done, m.hang, getattr(m, 'last_post', 0), *m.got, m.sized, m.maps[-1][2] if m.maps else None, m.inits, m.resets, m.quiet, len(m.stray), m.regs[5], [n.hex() for n in m.notes])


def good(m, p):
    return m.done and m.got == p[1:] and m.quiet and m.sized == [1] and all(r == 1 for *_, r in m.maps) and not m.stray and not m.a20on() and m.regs[5] == 0x3F and own(m)


def resume(b, fitted=(M,), regs=None, **k):
    pat = bytes((i * 7 + (i >> 8)) & 255 for i in range(0x70000 - 0x6000))
    return run(b, fitted, until=TRAP, regs=regs or {3: 0xFE, 5: 0x3F, 2: 0x26}, code=0x0A, sysflag=True, ram=[(0x6000, pat), (0x467, TRAP.to_bytes(2, 'little') + b'\0\0'), (TRAP, b'\xEB\xFE')], **k)


LEFT = {2: 0x26, 3: 0xE7, 5: 0x3F, 0x0B: 0xCF, 0x0C: 0xFF, 0x0D: 0xFF, 0x11: 0xAA, 0x12: 0xAA}      # what a program may leave on: EMS, backfill, shadow RAM, SLTPTR lowered
SLOT = {2: 0x05, 3: 0xE7, 5: 0x3F, 0x16: 0xB0}                                                     # SLTPTR at 320 KB, 512-640 KB to the slots
PLAIN = [(0x472, b'\x34\x12')]
def warm(b, regs=LEFT, **k): return run(b, (M, M), sysflag=True, regs=regs, **k)
def kept(m): return m.done and m.quiet and not m.maps and not m.stray and m.got[:4] == (7, 0, 0x40, 639) and own(m)


def a20(b, al, kbc):
    m = run(b, (M,))
    m.settle()
    m.a20, m.p92 = kbc, 2
    m.uc.reg_write(UC_X86_REG_AX, al)
    m.call('kbc_a20', max_insn=5_000_000)
    return m


def save(b):
    m = run(b, (M,))
    m.settle()
    m.a20, m.p92, m.reset_req = False, 0, False
    m.call('cpu_reset_post', max_insn=2_000_000)
    return m


def move(b):                     # a program leaves protected mode by a port 92h reset with shutdown code 0Ah, then calls INT 15h AH=87h, which ends in cpu_reset with A20 open
    m = resume(b, p92=1)
    m.settle()
    m.latch, m.reset_req, m.a20 = m.p92 & 1, False, True
    m.call('cpu_reset', max_insn=2_000_000)
    return m


REGS = [UC_X86_REG_AX, UC_X86_REG_BX, UC_X86_REG_CX, UC_X86_REG_DX, UC_X86_REG_SI, UC_X86_REG_DI, UC_X86_REG_BP, UC_X86_REG_DS, UC_X86_REG_ES]
def size_only(b, fitted, **k):   # topcat_size as POST calls it: what it chose, and whether registers, stack and notes came through
    m = Topcat(b, fitted, **k)
    m.locked = False
    m.poke(0x500, bytes(range(256))); m.poke(0x380, bytes(range(100, 120)))
    val = [0x1111 * (i + 1) for i in range(len(REGS))]
    for r, v in zip(REGS, val):
        m.uc.reg_write(r, v)
    m.stub_seen = []
    try:
        m.call('topcat_size', max_insn=400_000)
    except UcError as e:
        m.stub_seen.append(str(e))
    m.held = not m.stub_seen and [m.uc.reg_read(r) for r in REGS] == val and m.uc.reg_read(UC_X86_REG_SP) == 0x100 and m.peek(0x580, 16) == bytes(range(128, 144)) and m.peek(0x380, 20) == bytes(range(100, 120))
    return m


def best(fitted):                # the most memory a listed map and a RAMMOV code give with exactly the fitted parts, no more than 16 MB
    top = 0
    for c, need in MAPS.items():
        if sum(need) <= 16384 and any(all(fitted[s[l]] == k for l, k in enumerate(need)) for s in SOCK):
            top = max(top, sum(need) + (384 if c >= 0x1E else 0))
    return top


def main():
    bad = []
    for c, r in itertools.product(MAPS, range(4)):
        for size, _, ways, word, part in regions(c, r):
            sel, col, row = pins(part, ways, word, c)
            n = WIDTH[part]
            if sorted(sel + col[:n] + row[:n]) != list(range(1, size.bit_length() - 1)):
                bad.append((hex(c), r, ways, word, part))
    check('T0 the model: every address bit of a region on exactly one pin or bank select, all maps and interleaves', not bad, str(bad))
    boards = sys.argv[1:] or sorted(p.parent.name for p in (ROOT / 'boards').glob('*/profile.inc') if re.search(r'^%define ATLAS_CHIPSET_BODY "src/chipset/topcat/', p.read_text(), re.M))
    if not boards:
        check('population: a board with the topcat body', False, 'none', cnr=True)
    for bd in boards:
        body, post = 'src/chipset/topcat/topcat.asm', 'src/core/post.asm'
        gone = lambda op: (r'^        %s\b[^\n]*\n' % op, '')
        jobs = dict(shipped=(), r1=(post, gone('CS_SIZE')), r2=(body, (r'^chipset_init:\n', 'chipset_init:\n        call topcat_size\n')), r3=(body, (r'\[0x2400\]', '[0x3000]', 2)),
                    r4=(body, (r'^        call topcat_id\n        jne \.x\n        TOPCAT_RD 0x04', '        call topcat_id\n        TOPCAT_RD 0x04')), r5=(body, (r'^        pop word \[bx\]\n', '        pop ax\n')),
                    r6=(post, gone('CS_QUIET')), r7=(post, gone('CS_EARLY')), r8=('src/core/m9b.asm', gone('CS_A20_PRE')), r9=('src/core/at.asm', gone('CS_RESET_PRE')),
                    r10=(body, (r'^        or al, 0x03 [^\n]*\n', ''), (r'^        or al, 0x13\n', '')),
                    r11=(body, (r'^        mov word \[0x6000\], 0xA5CE\n', '')), r12=(body, (r'^        out 0xFB, al\n', '')), r13=(body, (r'^        mov \[si\], di\n', '')),
                    r14=(body, (r'^        test al, 0x0F\n        jnz \.x\n', ''), (r'^        test al, 0x1F\n        jnz \.x\n', '')), r15=(body, (r'^        mov al, 0xF0 \| \(%1\)', '        mov al, 0xF0')))
        B = {}
        with ThreadPoolExecutor(2) as ex:
            fut = {k: ex.submit(build, bd, *v) for k, v in jobs.items()}
            for k, f in fut.items():
                try:
                    B[k] = f.result()
                except Exception as e:
                    check('%s build %s' % (bd, k), False, str(e)[:300], cnr=True)
        if len(B) != len(jobs):
            continue
        s = B['shipped']
        P = {p[0]: p for p in POP}
        for p in POP:
            m = run(s, p[0])
            nm = '%s: sockets %s KB' % (bd, '+'.join(map(str, p[0])))
            check('S1 %s give map %02X, order %d' % (nm, p[1], p[2]), good(m, p) and m.inits > 1 and m.resets > 1, say(m))
            check('S2 %s: 0588h and 058Ah-058Dh survive the sizing run' % nm, len(m.notes) == 2 and m.notes[0] == m.notes[1], say(m))
        m = run(s, (S, S), floating=True)
        check('S1 %s: an empty socket that gives back the last word on the bus is not taken for RAM' % bd, good(m, P[(S, S)]), say(m))
        m = run(s, (S, S), lock='sheet')
        check('S1 %s: locked as the separate data sheet describes it' % bd, good(m, P[(S, S)]), say(m))
        m = run(s, (S, S), version=0xE1)
        check('S1 %s: a later revision (E1h) is the same part' % bd, good(m, P[(S, S)]), say(m))
        wrong, lost = [], []
        for fit in itertools.product((S, M, L), (0, S, M, L), (0, S, M, L), (0, S, M, L)):
            m = size_only(s, fit)
            c = m.regs[3] & 0x1F
            have = sum(MAPS.get(c, ())) + (384 if c >= 0x1E else 0)
            fits = all(m.fitted[SOCK[m.regs[4] & 15][l]] == k for l, k in enumerate(MAPS.get(c, ())))
            if have != best(fit) or not fits:
                wrong.append((fit, hex(c), m.regs[4] & 15, best(fit)))
            if not m.held:
                lost.append(fit)
        check('S10 %s: 192 populations: the map is the largest one the sockets can serve' % bd, not wrong, '%d wrong %s' % (len(wrong), wrong[:4]))
        check('S10 %s: 192 populations: registers, stack and 0580h-058Fh come through' % bd, not lost, '%d lost %s' % (len(lost), lost[:4]))
        m = warm(s, ram=PLAIN)
        check('S3 %s: warm start after EMS and shadow were left on: off, no sizing, map unchanged' % bd, kept(m) and not m.sized, say(m))
        m = warm(s, regs=SLOT, ram=PLAIN)
        check('S3 %s: warm start after memory was given to the slots: back on the board' % bd, kept(m) and m.regs[0x16] == 0x80 and not m.sized, say(m))
        m = warm(s)
        check('S3 %s: the same start without 40:72: the map in use is kept, extended memory found again' % bd, kept(m) and m.ext == 3072 and m.sized == [1], say(m))
        m = run(s, (M, S), sysflag=True, regs={3: 0xE5, 4: 0xF5, 5: 0x3F, 2: 0x28})
        check('S3 %s: the same with the banks in another order' % bd, m.done and not m.maps and m.got == P[(M, S)][1:], say(m))
        for fit, regs in (((M,), None), ((S,), {2: 0x08, 5: 0x3F})):
            m = resume(s, fit, regs)
            check('S4 %s: resume 0Ah with %d KB reaches the program, chip not written, all RAM unchanged' % (bd, fit[0]), m.done and m.same and not [w for w in m.wr if w[0] != 'locked'] and not m.sized, say(m))
        for v in (0xF2, 0xD6, 0xFF):
            m = run(s, (S, S), version=v)
            check('S5 %s: version %02Xh: no register written, POST completes on the power-on map' % (bd, v), m.done and not [w for w in m.wr if w[0] != 'locked'] and m.base == 511, say(m))
        m = run(s, ())
        check('S6 %s: no RAM, POST halts at F3h' % bd, not m.done and getattr(m, 'last_post', 0) == 0xF3, say(m))
        for p92 in (1, 3):
            m = run(s, (M,), p92=p92, sysflag=True)
            check('S7 %s: started by a port 92h reset (92h = %02X)' % (bd, p92), good(m, P[(M,)]), say(m))
        m = move(s)
        check('S7 %s: after a port 92h reset and a resume 0Ah the 87h return still resets the CPU' % bd, m.done and m.reset_req and not m.hang, 'latch=%d hang=%s' % (m.latch, m.hang))
        m = a20(s, 0, True)
        check('S8 %s: kbc_a20 closes A20 that port 92h held open' % bd, not m.a20on(), '92h=%02X kbc=%s' % (m.p92, m.a20))
        m = a20(s, 2, False)
        check('S8 %s: kbc_a20 opens A20' % bd, m.a20 and m.a20on(), '92h=%02X kbc=%s' % (m.p92, m.a20))
        m = save(s)
        check('S9 %s: cpu_reset_post with A20 closed gives a clean reset' % bd, m.reset_req and not m.hang, 'hang=%s' % m.hang)
        two = P[(S, S)]
        m = run(B['r1'], (S, S)); check('RED R1 %s: no CS_SIZE' % bd, not good(m, two), say(m))
        m = resume(B['r2'], (S,), {2: 0x08, 5: 0x3F}); n = run(B['r2'], (S,)); check('RED R2 %s: sizing inside chipset_init runs again after POST\'s own resets' % bd, len(n.sized) > 1 and not good(n, P[(S,)]), say(n))
        m = run(B['r3'], (S,)); check('RED R3 %s: without the MA9 test a 512 KB bank is taken for a bigger one' % bd, not good(m, P[(S,)]) and m.got[0] in (0x1E, 0x0C), say(m))
        m = run(B['r4'], (S, S), version=0xF2); check('RED R4 %s: without the part test another chip is programmed' % bd, bool(m.maps), say(m))
        m = run(B['r5'], (S, S)); check('RED R5 %s: notes not carried' % bd, len(m.notes) == 2 and m.notes[0] != m.notes[1], say(m))
        m = warm(B['r6'], ram=PLAIN); check('RED R6 %s: no CS_QUIET, EMS stays on through a warm start and hides RAM' % bd, not m.quiet and not kept(m) and bool(m.stray), say(m))
        m = warm(B['r6'], regs=SLOT, ram=PLAIN); check('RED R6 %s: no CS_QUIET, memory stays with the slots' % bd, not kept(m) and m.base != 639, say(m))
        m = move(B['r7']); check('RED R7 %s: no CS_EARLY, the latch blocks the 87h return' % bd, bool(m.hang), 'latch=%d hang=%s' % (m.latch, m.hang))
        m = a20(B['r8'], 0, True); check('RED R8 %s: no CS_A20_PRE, A20 stays open' % bd, m.a20on(), '92h=%02X' % m.p92)
        m = save(B['r9']); check('RED R9 %s: no CS_RESET_PRE, the reset hangs' % bd, bool(m.hang), 'hang=%s' % m.hang)
        m = size_only(B['r10'], (S, S)); check('RED R10 %s: interleave left on bit 1, the stack is torn apart' % bd, not m.held, '%s' % m.stub_seen)
        m = run(B['r11'], (S, S), floating=True); check('RED R11 %s: without the other word on the bus an empty socket looks fitted' % bd, not good(m, two), say(m))
        m = run(B['r12'], (S, S)); check('RED R12 %s: without the unlock a locked chip is not recognised' % bd, not good(m, two) and not m.maps, say(m))
        m = size_only(B['r13'], (M, S)); check('RED R13 %s: the stack stays behind in socket 0' % bd, not m.held, '%s' % m.stub_seen)
        m = size_only(B['r14'], (M, S), regs={3: 0xE5, 4: 0xF5, 5: 0x3F, 2: 0x28}); check('RED R14 %s: a map in use is measured again and the stack is lost' % bd, not m.held, '%s' % m.stub_seen)
        m = run(B['r15'], (S, 0, S)); check('RED R15 %s: every socket asked is socket 0' % bd, not good(m, P[(S, 0, S)]), say(m))
    print('PASS %d FAIL %d COULD-NOT-RUN %d' % (tally['PASS'], tally['FAIL'], tally['COULD-NOT-RUN']))
    sys.exit(1 if tally['FAIL'] else (2 if tally['COULD-NOT-RUN'] or not tally['PASS'] else 0))


if __name__ == '__main__':
    main()
