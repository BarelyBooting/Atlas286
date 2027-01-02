#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""Runs the NEAT chipset code of the built image on a register and DRAM model written for this test (unicorn).

  python tests/test_neat.py [path of a repository tree]     exit 0 all PASS, 1 any FAIL, 2 could not run

The model is made from the two data books (R0 = 1987, R2 = 1988). It is not a NEAT and not an emulator of one. Passing here shows that the code does
what its author meant on the author's reading of the books. Every case runs the image that tools/build.py makes from a copy of the repo. The fault
section changes one thing in neat.asm in such a copy, builds it, and expects the named case to fail.
"""
import os, pathlib, re, shutil, subprocess, sys, tempfile
try:
    import unicorn
    from unicorn import *
    from unicorn.x86_const import *
except ImportError:
    print("COULD-NOT-RUN unicorn is not installed"); sys.exit(2)
ROOT = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parent.parent)
WORDS = {64: 1 << 16, 256: 1 << 18, 1024: 1 << 20}          # part size in Kbit -> words in a bank


class Image:
    """A build of a copy of the tree, with label offsets from the listing."""
    def __init__(self, edits=(), defs=""):
        self.dir = pathlib.Path(tempfile.mkdtemp(prefix="neat"))
        for d in ("src", "boards", "tools"):
            shutil.copytree(ROOT / d, self.dir / d)
        self.edits, self.src = edits, {}
        for n in ("neat.asm", "ops.inc"):
            f = self.dir / "src/chipset/neat" / n
            self.src[n] = f.read_text()
        for a, b in edits:
            hit = [n for n in self.src if a in self.src[n]]
            assert len(hit) == 1 and self.src[hit[0]].count(a) == 1, "FAULT TEXT not found once: %r" % a
            self.src[hit[0]] = self.src[hit[0]].replace(a, b)
        for n, t in self.src.items(): (self.dir / "src/chipset/neat" / n).write_text(t)
        p = subprocess.run([sys.executable, "tools/build.py", "boards/86box-neat"], cwd=self.dir, capture_output=True, text=True,
                           env=dict(os.environ, ATLAS_NASM_DEFS=defs))
        assert p.returncode == 0, p.stdout + p.stderr
        self.rom = (self.dir / "build/86box-neat" / ("AMIC206.BIN" if not defs else max((x.name for x in (self.dir / "build/86box-neat").glob("*.BIN"))))).read_bytes()
        self.lab, want = {}, []
        for l in open(self.dir / "build/86box-neat/listing.txt", encoding="utf8", errors="replace"):
            m = re.match(r"\s*\d+ ([0-9A-F]{8}) ", l)
            if m:
                for w in want: self.lab.setdefault(w, int(m[1], 16))
                want = []
            m = re.search(r"> (\w+):", l)
            if m and not re.search(r"> \s", l): want.append(m[1])
        shutil.rmtree(self.dir, ignore_errors=True)


class Board:
    """chips: part size in banks 0-3 (0 = empty). ed: 'R0' or 'R2' (power-on values, what relocation moves), or
    'R0+': as R0, but everything from 80000h to FFFFFh moves (no book says so; it is the one case where only the compare with 80000h helps). mux: how the address is multiplexed."""
    def __init__(self, img, chips=(256, 256, 0, 0), ed="R2", mux="hi", kind="neat", isa_mid=False, isa_ext=False, regs=None, a20=None, rel_any=False, flat=0):
        """a20: "and" = bit 1 of 6Fh holds A20 low, 0 leaves it to the 8042; "or" = 0 passes A20 always, 1 leaves it to the 8042; "bit" = the 8042 has no say.
        rel_any: relocation acts at every size, not only 1 MB. flat: this many KB of RAM whatever the bank registers say."""
        self.a20m, self.rel_any, self.flat = a20 or ("or" if ed == "R2" else "and"), rel_any, flat
        self.img, self.chips, self.ed, self.mux, self.kind, self.isa_mid, self.isa_ext = img, chips, ed, mux, kind, isa_mid, isa_ext
        # power-on values, both editions (p. 30, 31, 47-52); R2 differs in 6Ch bit 4 and 6Fh bits 1 and 4
        self.r = {0x60: 0, 0x61: 0x45, 0x62: 0x3C, 0x64: 0x20, 0x65: 0x0E, 0x66: 0, 0x67: 0, 0x68: 0, 0x69: 0, 0x6A: 0x80, 0x6B: 0x6B,
                  0x6C: 0x10 if ed == "R2" else 0, 0x6D: 0, 0x6E: 0, 0x6F: 0x12 if ed == "R2" else 0}
        self.r.update(regs or {})
        self.idx, self.idx_ok, self.log, self.idxs = 0, False, [], []
        self.pic, self.kq, self.stop80 = [], [], None                  # kq: bytes waiting in the 8042
        self.gate, self.kcmd, self.reset = 1, 0, False
        self.cm, self.ci = bytearray(128), 0
        self.cells, self.isa, self.bus, self.bad = {}, {}, 0xFFFF, []
        self.text = ""
        u = self.u = Uc(UC_ARCH_X86, UC_MODE_16)
        u.mem_map(0xF0000, 0x10000); u.mem_write(0xF0000, img.rom)
        u.mmio_map(0, 0xF0000, self.rd, 0, self.wr, 0)
        u.mmio_map(0x100000, 0xF00000, self.rd, 1 << 20, self.wr, 1 << 20)
        u.hook_add(UC_HOOK_INSN, self.pin, None, 1, 0, UC_X86_INS_IN)
        u.hook_add(UC_HOOK_INSN, self.pout, None, 1, 0, UC_X86_INS_OUT)

    # ---- DRAM -------------------------------------------------------------------------------------------------------------------
    def local(self, a):
        """physical address -> (pair type, bank, offset in the bank) or None"""
        b01, b23, cfg = self.r[0x6A], self.r[0x6C], self.r[0x6B]
        sz = {0: 0, 1: 0, 2: 0x80000, 3: 0x200000}
        t0, t1 = b01 >> 6, b23 >> 6
        two0, two1 = b01 >> 5 & 1, b23 >> 5 & 1
        s = [0x80000, 0x20000 if two0 else 0] if t0 == 1 else [sz[t0], sz[t0] * two0]
        s += [sz[t1], sz[t1] * two1]
        low = max(s[0] + s[1], 0x100000) if s[2] else s[0] + s[1]     # Table 2.1 row 10: banks 2/3 start at 1 MB
        total = low + s[2] + s[3]
        if 0x80000 <= a < 0xA0000 and not self.r[0x66] & 0x80: return None
        if 0xA0000 <= a < 0x100000: return None                       # the video and ROM space is the bus: shadow use is checked by register
        if a >= 0x100000 and total == 0x100000:
            if not cfg & 0x40: return None
            a -= 0x60000 if self.ed == "R2" else 0x80000              # p. 50: R2 moves A0000h up, R0's text moves 80000h up
            if a >= (0xA0000 if self.ed == "R0" else 0x100000): return None
        if a >= 0x100000 and total > 0x100000 and self.rel_any and cfg & 0x40: a -= 0x60000
        if a >= total: return None
        if cfg & 0x80:                                                # page/interleaved mode: 1 KB blocks (256K parts) or 2 KB (1M) of a pair in turn
            for p, t, base in ((0, t0, 0), (2, t1, low)):
                if s[p] and s[p] == s[p + 1] and base <= a < base + 2 * s[p]:
                    g, o = (11 if t == 3 else 10), a - base
                    return t, p + (o >> g & 1), (o >> g + 1) << g | o & (1 << g) - 1
        types = [t0, 1.5 if t0 == 1 else t0, t1, t1]
        for i in (0, 1):
            if a < s[i]: return types[i], i, a
            a -= s[i]
            if i == 0: first = s[0]
        a -= low - s[0] - s[1]
        if a < 0: return None
        for i in (2, 3):
            if a < s[i]: return types[i], i, a
            a -= s[i]
        return None

    def cell(self, a):
        if self.flat:
            if 0x80000 <= a < 0xA0000 and not self.r[0x66] & 0x80 or 0xA0000 <= a < 0x100000: return None
            if a >= 0x100000 and self.r[0x6B] & 0x40 and (self.rel_any or self.flat == 1024): a -= 0x60000
            elif a >= 0x100000 and self.flat == 1024: return None
            return ("flat", a) if a < self.flat * 1024 else None
        loc = self.local(a)
        if not loc: return None
        t, bank, off = loc
        if not self.chips[bank]: return "float"
        w, n = off >> 1, {3: 10, 2: 9, 1: 9, 1.5: 8}[t]
        if self.mux == "hi":                                           # the added address bits go on the added pin: A17/A18 on MA8, A19/A20 on MA9
            col = w & 0xFF | (w >> 16 & 1) << 8 | (w >> 18 & 1) << 9
            row = w >> 8 & 0xFF | (w >> 17 & 1) << 8 | (w >> 19 & 1) << 9
        else:                                                          # the column is the low n bits: RAM moves when the type changes
            col, row = w & (1 << n) - 1, w >> n
        pins = {64: 8, 256: 9, 1024: 10}[self.chips[bank]]
        return bank, row & (1 << pins) - 1, col & (1 << pins) - 1

    def a20(self, a):
        hold, gate = bool(self.r[0x6F] & 2), bool(self.gate)
        if self.kind != "neat": up = gate
        else: up = {"and": gate and not hold, "or": gate or not hold, "bit": not hold}[self.a20m]
        return a if up else a & ~0x100000

    def word(self, a, v=None, mask=0xFFFF):
        a = self.a20(a) & ~1
        if 0xF0000 <= a < 0x100000: return self.img.rom[a - 0xF0000] | self.img.rom[a - 0xEFFFF] << 8
        c = self.cell(a) if self.kind == "neat" else ("d", a) if a < 0xA0000 else None
        if c is None:
            if (self.isa_mid and 0x80000 <= a < 0xA0000) or (self.isa_ext and 0x100000 <= a < 0x180000): c = ("isa", a)
            elif v is None: return 0xFFFF
            else: return
        if v is None:
            if c != "float": self.bus = self.cells.get(c, 0x6DB6)
            return self.bus                                            # an empty bank reads as the last word on the bus: the worst case
        if c != "float": self.cells[c] = self.cells.get(c, 0x6DB6) & ~mask | v & mask
        self.bus = v

    def rd(self, u, off, size, base):
        a, v = off + base, 0
        for i in range(size): v |= (self.word(a + i) >> 8 * ((a + i) & 1) & 0xFF) << 8 * i
        return v

    def wr(self, u, off, size, val, base):
        a = off + base
        if size == 2 and not a & 1: return self.word(a, val)
        for i in range(size):
            s = 8 * ((a + i) & 1); self.word(a + i, (val >> 8 * i & 0xFF) << s, 0xFF << s)

    # ---- ports ------------------------------------------------------------------------------------------------------------------
    def pin(self, u, p, size, _):
        if p == 0x23:
            if self.kind == "float": return 0xFF
            if self.kind == "zero": return 0
            if self.kind == "const20": return 0x20
            if self.kind == "echo": return self.idx
            if self.kind == "ataliased": return 0x00                   # the image of port 21h: an interrupt mask of 0, the hardest value
            if not self.idx_ok: self.bad.append("data read without an index")
            self.idx_ok = False
            return self.r.get(self.idx, 0xFF)
        if p == 0x64: return 0x05 if self.kq else 0x04
        if p == 0x60 and self.kq: return self.kq.pop(0)
        if p == 0x71: return self.cm[self.ci]
        return 0xFF

    def pout(self, u, p, size, v, _):
        if p == 0x22:
            self.idx, self.idx_ok = v, True; self.idxs.append(v)
            if self.kind == "ataliased": self.pic.append(v)
        elif p == 0x23:
            self.log.append((self.idx, v))
            if self.kind != "neat": return
            if not self.idx_ok: self.bad.append("data write without an index")
            self.idx_ok = False
            if self.idx == 0x65 and v & 1: self.bad.append("BIOS ROM switched off")
            if self.idx in (0x67, 0x68, 0x69) and self.r[0x65] & 1: self.bad.append("shadow RAM changed while it is the BIOS")
            if self.idx in self.r and self.idx != 0x64: self.r[self.idx] = v
        elif p == 0x64:
            if v == 0xFE: self.reset = True; u.emu_stop()
            self.kcmd = v
            if v in (0xAA, 0xAB): self.kq = [0x55 if v == 0xAA else 0]
        elif p == 0x60 and self.kcmd == 0xD1: self.gate = v >> 1 & 1; self.kcmd = 0
        elif p == 0x80 and v == self.stop80: u.emu_stop()
        elif p == 0xE9: self.text += chr(v)
        elif p == 0x70: self.ci = v & 0x7F
        elif p == 0x71: self.cm[self.ci] = v

    # ---- running ----------------------------------------------------------------------------------------------------------------
    REGS = dict(ax=UC_X86_REG_AX, bx=UC_X86_REG_BX, cx=UC_X86_REG_CX, dx=UC_X86_REG_DX, si=UC_X86_REG_SI, di=UC_X86_REG_DI, bp=UC_X86_REG_BP,
                ds=UC_X86_REG_DS, es=UC_X86_REG_ES, ss=UC_X86_REG_SS, sp=UC_X86_REG_SP)
    SET = dict(ax=0x1122, bx=0x0433, cx=0x5566, dx=0x7788, si=0x99AA, di=0xBBCC, bp=0xDDEE, ds=0x1234, es=0x4321, ss=0x30, sp=0x100)

    def call(self, label, limit=60_000_000, noret=False):
        """near call of a label with known registers. Returns the registers that changed."""
        u = self.u
        u.reg_write(UC_X86_REG_CR0, 0x10)                              # real mode, as after a CPU reset
        for k, v in self.SET.items(): u.reg_write(self.REGS[k], v)
        self.poke = {0x588: 0x0002, 0x58A: 0xABCD, 0x58C: 0x5AFE}
        if not noret:
            for a, v in self.poke.items(): self.word(a, v)
        u.reg_write(UC_X86_REG_CS, 0xF000); u.reg_write(UC_X86_REG_EFLAGS, 2)
        ret = 0xFFF0
        self.word(0x3FE, ret); u.reg_write(UC_X86_REG_SP, 0xFE)
        u.emu_start(0xF0000 + self.img.lab[label], 0xF0000 + ret, count=limit)
        if noret: return []
        out = [k for k in self.SET if u.reg_read(self.REGS[k]) != self.SET[k]]
        if u.reg_read(UC_X86_REG_EIP) & 0xFFFF != ret: out.append("no return")
        if u.reg_read(UC_X86_REG_EFLAGS) & 0x600: out.append("IF or DF set")
        out += ["[%03Xh]" % a for a, v in self.poke.items() if self.word(a) != v]
        return out

    def cold(self):
        """what POST does on a cold start: CS_QUIET, chipset_init, CS_SIZE, ext_probe up to the CPU reset. Returns (base KB, extended KB)."""
        ch = self.call("chipset_init") + self.call("chipset_init") + self.call("neat_size")
        assert not ch, "changed: %s" % ch
        self.call("ext_probe", noret=True)
        assert self.reset, "ext_probe did not end in the CPU reset"
        ext = self.cm[0x30] | self.cm[0x31] << 8
        # conventional RAM, counted from outside: every 16 KB a different word, then read back
        for i in range(40): self.word(i << 14, 0x4000 + i)
        n = 0
        while n < 40 and self.word(n << 14) == 0x4000 + n: n += 1
        return n * 16, ext



RESULT, CASES = [], []
def case(f): CASES.append(f); return f

@case
def neat_present(img):
    for ed in ("R0", "R2"):
        b = Board(img, ed=ed); before = dict(b.r)
        assert not (c := b.call("chipset_init")), c
        want = dict(before)                                           # each edition powers up with the 8042 in charge
        assert b.r == want, "%s: registers %s" % (ed, {hex(k): (hex(before[k]), hex(b.r[k])) for k in b.r if b.r[k] != want[k]})
        assert [i for i, _ in b.log] == [0x65, 0x6B, 0x67, 0x68, 0x69], b.log
        assert not b.bad, b.bad

@case
def neat_absent(img):
    for kind in ("float", "zero", "const20", "echo", "ataliased"):
        b = Board(img, kind=kind)
        for f in ("chipset_init", "neat_size"):
            assert not (c := b.call(f)), (kind, f, c)
        assert not b.log, "%s: written after the check: %s" % (kind, b.log)
        assert all(0x60 <= i <= 0x67 for i in b.pic), "ataliased: special mask mode command %s" % b.pic

@case
def called_twice(img):
    for chips in ((256, 256, 0, 0), (1024, 1024, 0, 0)):
        b = Board(img, chips=chips, mux="low"); b.cold(); first, mem = dict(b.r), dict(b.cells)
        for _ in range(2):
            assert not (c := b.call("chipset_init")), c
        assert b.r == first, "registers moved"
        diff = [k for k, v in b.cells.items() if mem.get(k) != v]
        own = {b.cell(x) for x in range(0x3C0, 0x400, 2)} | {b.cell(x) for x in b.poke}        # the call's own stack and marks
        assert set(diff) <= own, "RAM changed outside the call's stack: %s" % diff[:4]
        assert not (c := b.call("neat_size")), c                      # a second cold start without power-off
        assert b.cold()[1] == {256: 384, 1024: 3072}[chips[0]], "the second cold start reports another size"
        assert b.r == first, "the second cold start left another layout"  # after ext_probe: neat_size switches relocation off, neat_ext on again

@case
def report_line(img):
    for kind, want in (("neat", "Chipset: C&T NEAT, 82C212 revision 1\r\n"), ("float", "Chipset: no NEAT found, chipset registers left alone\r\n")):
        b = Board(img, kind=kind); b.u.mem_write(0xF0000 + img.lab["putc"], b"\xE6\xE9\xC3")      # putc: out E9h, al / ret
        b.call("neat_report"); assert b.text == want, b.text

@case
def left_by_software(img):
    """A warm start after a program used shadow RAM (BIOS included), EMS and the chipset's A20 hold."""
    b = Board(img, regs={0x65: 0xF1, 0x67: 0xFF, 0x68: 0xFF, 0x69: 0xFF, 0x6A: 0xA0, 0x6B: 0xF9, 0x6F: 0x36})
    assert not (c := b.call("chipset_init")), c
    assert not b.bad, b.bad
    assert (b.r[0x65], b.r[0x67], b.r[0x68], b.r[0x69]) == (0x0E, 0, 0, 0)
    assert b.r[0x6B] == 0xE9 and b.r[0x6F] == 0x36 and b.r[0x6A] == 0xA0

SIZES = [   # banks, conventional KB, extended KB: Table 2.1 (p. 46) rows 2-14
    ((256, 0, 0, 0), 512, 0), ((1024, 0, 0, 0), 640, 1024), ((256, 64, 0, 0), 640, 0), ((256, 256, 0, 0), 640, 384), ((1024, 1024, 0, 0), 640, 3072),
    ((256, 256, 256, 0), 640, 512), ((256, 256, 1024, 0), 640, 2048), ((256, 64, 256, 256), 640, 1024), ((256, 256, 256, 256), 640, 1024),
    ((256, 64, 1024, 1024), 640, 4096), ((256, 256, 1024, 1024), 640, 4096), ((1024, 1024, 1024, 0), 640, 5120), ((1024, 1024, 1024, 1024), 640, 7168)]

@case
def sizes(img):
    for mux in ("hi", "low"):
        for chips, base, ext in SIZES:
            b = Board(img, chips=chips, mux=mux); got = b.cold()
            assert got == (base, ext), "%s mux %s: %s, wanted %s (6A=%02X 6B=%02X 6C=%02X)" % (chips, mux, got, (base, ext), b.r[0x6A], b.r[0x6B], b.r[0x6C])
            assert not b.bad, b.bad
            assert not {i for i, _ in b.log} & {0x60, 0x61, 0x62}, "82C211 written"
            res = {0x66: 0x7F, 0x6A: 0x1F, 0x6C: 0x1F, 0x6F: 0x19}
            p = Board(img, chips=chips).r
            assert all(b.r[i] & m == p[i] & m for i, m in res.items()), "reserved bits changed"

@case
def relocation_r0(img):
    """R0 p. 50 taken literally: 100000h is the RAM of 80000h. It must be reported as absent, with 640 KB intact."""
    for ed in ("R0", "R0+"):
        got = Board(img, ed=ed).cold()
        assert got == (640, 0), "%s: %s" % (ed, got)

@case
def memory_cards(img):
    b = Board(img, chips=(256, 0, 0, 0), isa_mid=True); got = b.cold()
    assert got == (640, 0), "512 KB board with a card at 80000h: %s" % (got,)
    b = Board(img, chips=(256, 256, 0, 0), isa_ext=True); got = b.cold()
    assert got == (640, 512), "card at 1 MB: %s" % (got,)

PORT_LABELS = ("chipset_init", "neat_quiet", "neat_size", "neat_ext")

def boot(b):
    """From POST's reset entry to checkpoint 05h, or to the CPU reset that ends ext_probe. Returns how often each chipset routine was entered."""
    n, u = dict.fromkeys(PORT_LABELS, 0), b.u
    at = {0xF0000 + b.img.lab[k]: k for k in n}
    assert len(at) == len(n), "two of the labels are one address"
    def hit(u, a, size, _):
        if a in at: n[at[a]] += 1
    hooks = [u.hook_add(UC_HOOK_CODE, hit, None, a, a) for a in at]
    b.stop80, b.reset, b.kq = 0x05, False, []
    u.reg_write(UC_X86_REG_CR0, 0x10)
    for r in ("ds", "es", "ss"): u.reg_write(b.REGS[r], 0)
    u.reg_write(UC_X86_REG_CS, 0xF000); u.reg_write(UC_X86_REG_EFLAGS, 2)
    u.emu_start(0xF0000 + b.img.lab["entry"], 0xFFFFE, count=60_000_000)
    for h in hooks: u.hook_del(h)
    b.stop80 = None
    return n

@case
def boot_paths(img):
    """The real POST entry: a cold start, the resume after ext_probe's CPU reset, then a warm start."""
    for chips, ext in (((256, 256, 0, 0), 384), ((1024, 1024, 0, 0), 3072)):
        b = Board(img, chips=chips); b.word(0x472, 0)
        cold = boot(b); assert b.reset, "cold: no CPU reset"
        open20 = b.a20(0x100000)
        resume = boot(b); assert not b.reset, "resume: a second CPU reset"
        size = b.cm[0x30] | b.cm[0x31] << 8
        b.word(0x472, 0x1234); regs = dict(b.r)
        warm = boot(b); assert not b.reset, "warm: a CPU reset"
        assert warm["chipset_init"] == 0, "a warm start runs chipset_init"
        assert warm == dict(chipset_init=0, neat_quiet=1, neat_size=0, neat_ext=0), "warm: %s" % warm
        assert cold == dict(chipset_init=1, neat_quiet=2, neat_size=1, neat_ext=int(ext == 384)), "cold: %s" % cold
        assert resume == dict(chipset_init=1, neat_quiet=1, neat_size=0, neat_ext=0), "resume: %s" % resume
        assert open20, "CPU reset with A20 closed"
        assert size == ext, "extended memory %d" % size
        assert b.r == regs, "warm: registers moved"

@case
def project_rules(img):
    """Ports, data names (s_; sh_ = the shadow RAM lists of ops.inc, 0.95) and the switch that removes a20_wopen."""
    src = [re.sub(r";.*", "", l) for t in img.src.values() for l in t.splitlines()]
    ports = {p for l in src for p in re.findall(r"\b(?:out\s+(\w+)\s*,|in\s+\w+\s*,\s*(\w+))", l) for p in p if p}
    assert ports == {"0x22", "0x23"}, "ports used directly: %s" % sorted(ports)
    names = [m[1] for l in src if (m := re.match(r"\s*(\w+):?\s+d[bwd]\s", l))]
    assert names and all(x.startswith(("s_", "sh_")) for x in names), "data labels: %s" % names
    try: alt = Image(img.edits, defs="-DM17_NO_A20CHK")
    except AssertionError as e: raise AssertionError("-DM17_NO_A20CHK: " + " ".join(str(e).split())[-300:])
    assert Board(alt).cold() == (640, 384), "sizes with -DM17_NO_A20CHK"

def moves(b):
    """Does the 8042 alone open and close A20? Uses the image's own kbc_a20."""
    got = []
    for al in (2, 0, 2, 0):
        b.SET = dict(b.SET, ax=al); b.call("kbc_a20"); got.append(b.a20(0x100000) != 0)
    b.SET = Board.SET
    return got == [True, False, True, False]

@case
def a20_gate(img):
    """"or" is how 86Box 6.0 looked on 2026-12-26: with bit 1 = 0 the 8042 cannot close A20."""
    for m in ("or", "and"):
        for bit in (0x12, 0x10):                                       # whatever a program left in the bit
            for chips in ((256, 256, 0, 0), (1024, 0, 0, 0), (256, 64, 0, 0)):
                b = Board(img, chips=chips, a20=m, regs={0x6F: bit})
                assert not (c := b.call("chipset_init")), c
                shut = b.a20(0x100000) == 0
                assert moves(b), "a20 %s, 6Fh found as %02X: the 8042 does not open and close it (6Fh=%02X)" % (m, bit, b.r[0x6F])
                assert shut, "%s: A20 left open" % m
                assert b.r[0x6F] & 0xFD == 0x10, "other bits of 6Fh changed"
    b = Board(img, a20="bit", regs={0x6F: 0x12}); b.call("chipset_init")   # the 8042 has no say: no hang, memory above 1 MB stays reachable
    assert not b.r[0x6F] & 2

@case
def reset_opens_a20(img):
    for m in ("and", "or"):
        b = Board(img, a20=m, regs={0x6F: 0x10}); b.call("chipset_init"); b.gate = 0
        b.call("cpu_reset_post", noret=True)
        assert b.reset and b.a20(0x100000), "a20 %s: CPU reset with A20 closed" % m

@case
def relocation_any_size(img):
    """As 86Box 6.0 looked on 2026-12-26: relocation acts above 1 MB too. The 384 KB must not be reported."""
    for chips, ext in (((256, 256, 0, 0), 384), ((1024, 0, 0, 0), 1024), ((1024, 1024, 0, 0), 3072), ((256,) * 4, 1024)):
        got = Board(img, chips=chips, rel_any=True).cold(); assert got == (640, ext), "%s: %s, wanted %d" % (chips, got, ext)
    for kb, base, ext in ((512, 512, 0), (640, 640, 0), (1024, 640, 384), (2048, 640, 1024), (4096, 640, 3072)):
        got = Board(img, flat=kb, rel_any=True).cold(); assert got == (base, ext), "flat %d KB: %s, wanted %s" % (kb, got, (base, ext))
    for f, kb, ext in ((0xA0, 1024, 384), (0xC0, 2048, 1024), (0xE0, 4096, 3072)):      # bank registers preset at power-on
        got = Board(img, flat=kb, rel_any=True, regs={0x6A: f}).cold(); assert got == (640, ext), "preset %02X: %s" % (f, got)

FAULTS = [
    ("a warm start runs chipset_init, as in 8ef1140", "boot_paths", [("        call neat_quiet\n", "        call chipset_init\n")]),
    ("a20_wopen is called again", "project_rules", [("        call neat_open          ;", "        call a20_wopen          ;")]),
    ("port 64h is used directly", "project_rules", [("        mov al, 2\n        call kbc_a20\n%endmacro", "        mov al, 0xFE\n        out 0x64, al\n%endmacro")]),
    ("a data label without s_", "project_rules", [("        mov si, s_neat_no\n", "        mov si, neat_no\n"), ("s_neat_no:  db", "neat_no:  db")]),
    ("6Fh bit 1 is simply cleared", "a20_gate", [("        call neat_gate\n        jnc .x\n        mov al, NEAT_MISC\n        call neat_rd\n        mov ah, al\n        xor ah, 2", "        mov al, NEAT_MISC\n        call neat_rd\n        mov ah, al\n        and ah, 0xFD\n        mov al, NEAT_MISC\n        call neat_wr\n        jmp .x\n        xor ah, 2")]),
    ("relocation is left on for kept layouts", "relocation_any_size", [(".kept:  ; Relocation", ".kept:  jmp short .k2\n        ; Relocation"), ("        ; Then only make sure", ".k2:    ; Then only make sure")]),
    ("the identity check always says yes", "neat_absent", [("        test al, 0x9F\n        jnz .no", "        test al, 0x9F\n        jmp .yes")]),
    ("the second identity check is missing", "neat_absent", [("        jnz .no\n        mov al, 0x61 ", "        jnz .no\n        jmp .yes\n        mov al, 0x61 ")]),
    ("AX is not kept by chipset_init", "neat_present", [(".x:     pop ax\n        ret\n\n; neat_a20:", ".x:     pop dx\n        ret\n\n; neat_a20:")]),
    ("shadow RAM goes before the ROM is on", "left_by_software", [("        mov ax, 0x0E00 | NEAT_ROM\n", "        mov ax, NEAT_SHE\n        call neat_wr\n        mov ax, 0x0E00 | NEAT_ROM\n")]),
    ("chipset_init touches the relocation bit", "called_twice", [("        and ah, 0xEF\n", "        and ah, 0xAF\n")]),
    ("bank 1 is not looked for", "sizes", [("        or bl, 1\n", "        or bl, 0\n")]),
    ("bank 3 is taken for granted", "sizes", [("        test bl, 8\n        jz .s4\n", "")]),
    ("low RAM is not carried to the new layout", "sizes", [("        rep movsw\n", "        nop\n")]),
    ("80000h is not compared after relocation", "relocation_r0", [("        call neat_pair\n        jnc .yes\n", "        jmp .yes\n")]),
]

def run(f, img):
    try: f(img); return None
    except AssertionError as e: return str(e) or "assertion"
    except UcError as e: return "unicorn: %s" % e

def one(job):
    """(case name, None) runs the case on the good image, (case name, k) on an image with fault k planted -> (name, k, message or None)"""
    c, k = job; f = next(f for f in CASES if f.__name__ == c)
    return c, k, run(f, Image(FAULTS[k][2] if k is not None else ()))

if __name__ == "__main__":
    from concurrent.futures import ProcessPoolExecutor
    print("unicorn", unicorn.__version__, "| repo", ROOT)
    bad = 0; jobs = [(f.__name__, None) for f in CASES] + [(c, k) for k, (_, c, _) in enumerate(FAULTS)]; good = {}
    with ProcessPoolExecutor(min(4, os.cpu_count() or 1)) as ex:
        for c, k, m in ex.map(one, jobs):
            if k is None:
                good[c] = m is None; bad += m is not None; print("%s %s%s" % ("FAIL" if m else "PASS", c, ": " + m if m else ""), flush=True)
            else:                                                       # a fault proves nothing when its case fails without it
                ok = m is not None and good[c]; bad += not ok; print("%s RED %s [%s]: %s" % ("PASS" if ok else "FAIL", FAULTS[k][0], c, (m or "NOT CAUGHT")[:110]), flush=True)
    print("RESULT %d cases, %d planted faults, %d bad" % (len(CASES), len(FAULTS), bad)); sys.exit(1 if bad else 0)
