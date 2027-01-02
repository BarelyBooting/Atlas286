# SPDX-License-Identifier: MIT
"""The HT12 chipset body (src/chipset/ht12) and its ops, under Unicorn, on a model written from the Headland data sheet.
python tests/test_ht12.py [board ...]   (default: every board whose profile names the ht12 body)   Exit 0 all PASS, 1 any FAIL, 2 could not run.
Evidence label U: a model, not iron, and the ONLY evidence there is: no emulator has this chipset and no board has run this code. Model and firmware come from the
same book, so this cannot show that the book is right.

THE MODEL ("HT12 Single 286 AT Chip", Headland Technology, footer 8-90, Preliminary): index 1EDh / data 1EFh, both read/write (p. 9); 10h from the straps at power-on, bits
2-0 the RAM table (p. 10); 12h, 13h shadow selects (p. 11, 12); 14h bits 1 shadow, 2 relocation, 3 40000-9FFFF, bits 5-0 = 001001b at power-on, 7-6 not given, so
both values are run (p. 13); 17h identification (p. 14); 18h top of extended memory (p. 15); 19h EMS (p. 16); port 92h, bit 0 a latch that resets the CPU when it goes to 1 (p. 17).
ASSUMED, the book does not say: configuration survives a CPU reset; a reset with A20 closed hangs; the two A20 gates are ORed; an address without RAM reads FFh; 18h names the last 64 KB of extended memory;
the relocated 384 KB starts at 100000h; an EMS page covers a shadowed block. NOT MODELLED: refresh, timing, parity, writes into C0000-FFFFF, and what an EMS page holds
(it reads FFh).

S1 cold start with each strap code: sizes, straps untouched, 14h bits 7-6 cleared and nothing else changed   S2 the same with program settings left on, 40:72 absent
S3 warm start: EMS, shadow RAM, the 256-640 KB window and 18h back to power-on, the video ROM runs, chipset_init does not run
S4 resume (CMOS 0Fh = 0Ah): no configuration register written, the index register as it was, all RAM unchanged   S5 another chip or none: nothing written
S6 strap codes 0 and 7: POST halts at F3h   S7 port 92h works again after a reset through it   S8 kbc_a20 closes A20 that 92h opened, and opens it   S9 the POST line
S10 cpu_reset_post with A20 closed gives a clean reset, and writes nothing without an HT12
Every data write is watched in every run: only after a read of the same register, and only the bits listed in MAY.
RED (scratch copies): R1 no CS_QUIET; R2 shadow enable left; R3 EMS left; R4 256-640 KB left off; R5 18h left; R6 block selects left; R7 no CS_EARLY; R8 no CS_A20_PRE;
R9 no identification; R10 write without reading; R11 chipset_init on a warm start; R12 quiet on a resume; R13 14h bits 7-6 left; R14 index not put back; R15 straps rewritten; R16 no CS_RESET_PRE."""
import sys, os, re, json, mmap, ctypes, shutil, tempfile, subprocess, pathlib, collections
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from harness import *

tally = collections.Counter()
TRAP, KB = 0x5000, 1024
TOTAL = {0: 0, 1: 512, 2: 640, 3: 1024, 4: 2560, 5: 2048, 6: 4096, 7: 0}                 # p. 10, KB; 7 is reserved: taken as no RAM
SIZES = {1: (511, 0), 2: (639, 0), 3: (639, 0), 4: (639, 1536), 5: (639, 1024), 6: (639, 3072)}      # strap code -> 40:13, extended KB
MAY = {0x12: 0xFF, 0x13: 0xFF, 0x14: 0xCA, 0x18: 0x3F, 0x19: 0x80}                       # register -> bits Atlas may change


def build(board, rel=None, *edits):
    """a scratch copy of the tree, one file edited (each edit matches exactly once), built with a symbol map: image, symbols"""
    d = pathlib.Path(tempfile.mkdtemp(prefix='ht12-'))
    try:
        for s in ('src', 'boards', 'tools'):
            shutil.copytree(ROOT / s, d / s, ignore=shutil.ignore_patterns('__pycache__'))
        for a, b in edits:
            t, n = re.subn(a, b, (d / rel).read_text(), flags=re.M)
            assert n == 1, 'the edit of %s matched %d times' % (rel, n)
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


class HT12(Machine):
    def __init__(self, b, strap=3, chip=0x10, regs=(), index=0x10, p92=0, code=0, sysflag=False, ram=(), echo=False):
        self.regs = {0x10: 0x50 | strap, 0x12: 0, 0x13: 0, 0x14: 0x09, 0x15: 0, 0x16: 0, 0x17: chip, 0x18: 0x3F, 0x19: 0, 0x20: 0, 0x21: 0, 0x22: 0, 0x23: 0}
        self.regs.update(regs)
        self.first = dict(self.regs)
        self.there, self.idx, self.p92 = chip is not None, index, p92      # chip None: nothing answers at 1EDh/1EFh
        self.echo, self.bus = echo, 0xFF                                    # echo: nothing answers, and a read gives the last byte written to any port
        self.wr, self.bad, self.rd, self.inits, self.vga, self.rom = [], [], None, 0, 0, None
        self.hang = None
        img, syms = b
        c = cmos_default(); c[0x0F] = code
        super().__init__(img, syms, c, ram_kb=1024)
        self.buf = mmap.mmap(-1, 0x400000)
        self.ptr = ctypes.addressof(ctypes.c_char.from_buffer(self.buf))
        self.uc.mem_unmap(0, 0xA0000)
        self.low = self.ext = 0
        if sysflag:
            self.kbc_status |= 4
        self.add_card(0x3D4)
        if 'mon_window' in syms: self.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')          # no timer in the model
        a = 0xF0000 + syms['chipset_init']
        self.uc.hook_add(UC_HOOK_CODE, self._ini, None, a, a)
        self.remap(True)
        for a, v in ram:
            self.buf[a:a + len(v)] = v

    def _ini(self, *a): self.inits += 1

    # ---- the memory map
    def shadowed(self):
        return self.regs[0x12] | self.regs[0x13] << 8

    def want(self):              # (end of RAM below 640 KB, end of extended memory), bytes
        r, t = self.regs, TOTAL[self.regs[0x10] & 7] * KB
        low = min(t, 0xA0000 if r[0x14] & 8 else 0x40000)
        ext = t if t > 0x100000 else 0x100000
        if r[0x10] & 7 == 3 and r[0x14] & 4:                            # relocation, the table on p. 6
            seg = tuple(bool(self.shadowed() >> 4 * i & 15) for i in range(4))
            ext += 0x40000 if seg == (True, False, False, True) else 0x20000 + 0x10000 * (seg.index(True) if any(seg) else 4)
        elif r[0x18] & 0x3F != 0x3F:
            ext = min(ext, max(0x100000, ((r[0x18] & 0x3F) + 1) << 16))
        return low, ext

    def remap(self, first=False):
        low, ext = self.want()
        if first or low != self.low:
            if not first:
                self.uc.mem_unmap(0, 0xA0000)
            if low:
                self.uc.mem_map_ptr(0, low, UC_PROT_ALL, self.ptr)
            if low < 0xA0000:
                self.uc.mmio_map(low, 0xA0000 - low, lambda uc, a, size, ud: (1 << 8 * size) - 1, None, lambda *a: None, None)
        if first or ext != self.ext:
            for lo, hi, _ in list(self.uc.mem_regions()):               # the old extended RAM and any open-bus page an access left there
                if 0x100000 <= lo < 0x400000:
                    self.uc.mem_unmap(lo, hi - lo + 1)
            if ext > 0x100000:
                self.uc.mem_map_ptr(0x100000, ext - 0x100000, UC_PROT_ALL, self.ptr + 0x100000)
        self.low, self.ext = low, ext

    def view(self):              # what the CPU reads at C0000-FFFFF, by 16 KB blocks
        if self.rom is None:
            return
        r, start = self.regs, (self.regs[0x19] >> 4 & 7)
        ems = {start + n for n in range(4) if r[0x19] & 0x80 and r[0x19] >> n & 1}
        for n in range(16):
            sh = r[0x14] & 2 and self.shadowed() >> n & 1
            v = b'\xFF' * 0x4000 if n in ems else (self.shadow if sh else self.rom)[n * 0x4000:n * 0x4000 + 0x4000]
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
            s[0x30000 + self.romfix] ^= 1                                # shadow RAM: the same BIOS but for one unused byte, no video ROM
            self.shadow, self.seen = bytes(s), [self.rom[i:i + 0x4000] for i in range(0, 0x40000, 0x4000)]
            self.view()

    # ---- ports
    def a20on(self): return self.a20 or bool(self.p92 & 2)

    def _in(self, uc, port, size, ud):
        if port in (0x1ED, 0x1EF) and not self.there:
            return self.bus if self.echo else 0xFF
        if port == 0x1ED:
            return self.idx
        if port == 0x1EF:
            self.rd = self.idx
            return self.regs.get(self.idx, 0xFF)
        if port == 0x92:
            return self.p92
        return super()._in(uc, port, size, ud)

    def _out(self, uc, port, size, val, ud):
        val &= 255
        self.bus = val
        if port == 0x1ED:
            self.rd = None
            if self.there:
                self.idx = val
        elif port == 0x1EF:
            old = self.regs.get(self.idx, 0xFF)
            self.wr.append((self.idx, old, val, self.resets))
            if self.rd != self.idx or (old ^ val) & ~MAY.get(self.idx, 0):
                self.bad.append('%02X: %02X to %02X%s' % (self.idx, old, val, '' if self.rd == self.idx else ' unread'))
            if self.there and self.idx in self.regs and self.idx not in (0x15, 0x16, 0x17):
                self.regs[self.idx] = val
                self.remap()
                self.view()
        elif port == 0x92:
            self.wr.append(('92h', self.p92, val, self.resets))
            old, self.p92 = self.p92, val & 3
            if val & 1 and not old & 1:
                self.reset_req = True
                self.fetch()
                uc.emu_stop()
        elif port == 0xE0:
            self.vga += 1
        else:
            super()._out(uc, port, size, val, ud)
            if port == 0x64 and self.reset_req:
                self.fetch()

    def fetch(self):             # a CPU reset: the first fetch, at FFFFF0, must find the ROM
        if not self.a20on():
            self.hang = 'reset with A20 closed'


def run(b, until=None, **k):
    m = HT12(b, **k)
    before = bytes(m.buf)
    end = until or 0xF0000 + b[1]['post_setup_hook']
    cs, ip = m.boot(end, max_insn=120_000_000, max_resets=40)
    m.done = (cs << 4) + ip == end and not m.hang
    m.size = int.from_bytes(m.buf[0x413:0x415], 'little'), m.cmos[0x30] | m.cmos[0x31] << 8
    m.same = before == bytes(m.buf)
    m.text = bytes(m.uc.mem_read(0xB8000, 4000))[::2].decode('latin-1')  # screen-textonly: POST report and notice texts only; no colour is asserted here
    return m


def say(m): return 'done=%s hang=%s post=%02X base=%d ext=%d vga=%d chipset_init=%d resets=%d a20=%d 92h=%d index=%02X writes=%s bad=%s 10=%02X 12=%02X 13=%02X 14=%02X 18=%02X 19=%02X' % (
    m.done, m.hang, getattr(m, 'last_post', 0), *m.size, m.vga, m.inits, m.resets, m.a20on(), m.p92, m.idx,
    ['%s:%02X>%02X' % (w[0] if isinstance(w[0], str) else '%02X' % w[0], w[1], w[2]) for w in m.wr][:8], m.bad, *(m.regs[r] for r in (0x10, 0x12, 0x13, 0x14, 0x18, 0x19)))


def quiet(m):                    # the power-on state of everything a program may have changed; every other bit as it was found
    f, r = m.first, m.regs
    exp = dict(f)
    exp.update({0x12: 0, 0x13: 0, 0x14: f[0x14] & 0xFD | 8, 0x18: f[0x18] | 0x3F, 0x19: f[0x19] & 0x7F})
    if m.inits:
        exp[0x14] &= 0x3F
    return r == exp and not m.bad and bytes(m.uc.mem_read(0xC0000, 0x40000)) == m.rom


def gate(m):                     # what is left of the writes without port 92h's gate, opened for each of POST's own CPU resets and closed again; anything else there fails
    g = [w[1:3] for w in m.wr if w[0] == '92h']
    return [w[:3] for w in m.wr if w[0] != '92h'] if g == [(0, 2), (2, 0)] * (m.resets - 1) else 'port 92h: %s' % g


def cold(m, strap): return m.done and m.size == SIZES[strap] and quiet(m) and m.vga == 1 and m.inits >= 1 and not m.a20on()
def warmed(m): return m.done and m.size[0] == 639 and quiet(m) and m.vga == 1 and m.inits == 0 and m.resets == 1 and not m.a20on()


PLAIN = [(0x472, b'\x34\x12')]
EMS = {0x19: 0x8F, 0x18: 0x8F, 0x20: 0x80, 0x21: 0x81, 0x22: 0x82, 0x23: 0x83}           # all four pages, from C0000; extended memory ends at 1 MB; a reserved bit of 18h set
SHADOW = {0x12: 0xFF, 0x13: 0xFF, 0x14: 0x3B}                                            # C0000-FFFFF; parity off and the 64 KB BIOS window are not Atlas's to change
SELECT = {0x12: 0x03, 0x13: 0xF0}                                                        # selected, not enabled: writes go to RAM
WINDOW = {0x14: 0x05}                                                                    # 40000-9FFFF off, relocation on
ALL = {**EMS, **SHADOW, 0x14: 0x33}
def warm(b, regs, **k): return run(b, strap=6, sysflag=True, regs=regs, ram=PLAIN, **k)


def resume(b, **k):
    pat = bytes((i * 7 + (i >> 8)) & 255 for i in range(0x34000 - 0x6000))
    return run(b, until=TRAP, strap=6, regs=ALL, index=0x21, code=0x0A, sysflag=True, ram=[(0x6000, pat), (0x467, TRAP.to_bytes(2, 'little') + b'\0\0'), (TRAP, b'\xEB\xFE')], **k)
def resumed(m): return m.done and m.same and m.regs == m.first and m.idx == 0x21 and not [w for w in m.wr if w[0] != '92h']


def again(b):                    # started by a port 92h reset; then a program resets the CPU the same way, without clearing bit 0 itself
    m = run(b, p92=1, sysflag=True)
    m.reset_req = False
    m.latch = m.p92
    m._out(m.uc, 0x92, 1, m.p92 | 1, None)
    return m


def a20(b, al, kbc):
    m = run(b)
    m.a20, m.p92, m.wr = kbc, 2, []
    m.uc.reg_write(UC_X86_REG_AX, al)
    m.uc.reg_write(UC_X86_REG_DX, 0xBEEF)
    m.idx = 0x22
    m.call('kbc_a20', max_insn=5_000_000)
    m.held = m.uc.reg_read(UC_X86_REG_DX) == 0xBEEF and m.idx == 0x22
    return m


def save(b, chip=0x10):          # what Setup's save and the monitor's restart do, with both A20 gates closed
    m = run(b, chip=chip)
    m.a20, m.p92, m.reset_req, m.wr, m.idx = False, 0, False, [], 0x22
    m.call('cpu_reset_post', max_insn=2_000_000)
    return m


def main():
    boards = sys.argv[1:] or sorted(p.parent.name for p in (ROOT / 'boards').glob('*/profile.inc') if re.search(r'^%define ATLAS_CHIPSET_BODY "src/chipset/ht12/', p.read_text(), re.M))
    if not boards:
        check('population: a board with the ht12 body', False, 'none', cnr=True)
    for bd in boards:
        body, ops, post = 'src/chipset/ht12/ht12.asm', 'src/chipset/ht12/ops.inc', 'src/core/post.asm'
        gone = lambda op: (r'^        %s\b[^\n]*\n' % op, '')
        step = lambda reg, bx: (r'^(        )mov al, %s(\n        call ht12_rmw\n)' % reg, r'\1mov bx, %s\n        mov al, %s\2' % (bx, reg))
        jobs = dict(shipped=(), r1=(post, gone('CS_QUIET')), r2=(body, (r'^        mov bx, 0x08FD', '        mov bx, 0x08FF')), r3=(body, (r'^        mov bx, 0x007F', '        mov bx, 0x00FF')),
                    r4=(body, (r'^        mov bx, 0x08FD', '        mov bx, 0x00FD')), r5=(body, (r'^        mov bx, 0x3FFF', '        mov bx, 0x00FF')),
                    r6=(body, (r'^        xor bx, bx [^\n]*', '        mov bx, 0x00FF')), r7=(post, gone('CS_EARLY')), r8=('src/core/m9b.asm', gone('CS_A20_PRE')), r16=('src/core/at.asm', gone('CS_RESET_PRE')),
                    r9=(ops, (r'^        cmp ah, 0x10$', '        cmp ah, ah')), r10=(body, (r'^(ht12_rmw:\n(?:.*\n){3})        in al, dx\n', r'\1        mov al, 0xFF\n')),
                    r11=(body, (r'^ht12_quiet:\n', 'ht12_quiet:\n        call chipset_init\n')),
                    r12=(ops, (r'^(%macro CS_EARLY 0\n)', r'\1        mov dx, 0x1ED\n        mov al, 0x19\n        out dx, al\n        mov dx, 0x1EF\n        in al, dx\n        and al, 0x7F\n        out dx, al\n')),
                    r13=(body, (r'^        mov bx, 0x003F', '        mov bx, 0x00FF')), r14=(ops, (r'^(        xchg al, ah\n        mov dx, 0x1ED\n)        out dx, al\n', r'\1')),
                    r15=(body, (r'^(        mov bx, 0x003F\n)', '        mov bx, 0x06F8\n        mov al, 0x10\n        call ht12_rmw\n\\1')))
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
        for st in SIZES:
            m = run(s, strap=st)
            check('S1 %s: strap code %d gives %d KB base, %d KB extended; a chip in its power-on state is not written' % (bd, st, *SIZES[st]), cold(m, st) and gate(m) == [], say(m))
        for hi in (0x40, 0x80, 0xC0):
            m = run(s, regs={0x14: 0x09 | hi})
            check('S1 %s: 14h powers up as %02X: bits 7-6 cleared, once, nothing else' % (bd, 0x09 | hi), cold(m, 3) and gate(m) == [(0x14, 0x09 | hi, 0x09)], say(m))
        m = run(s, chip=0x13)
        check('S1 %s: a later revision (13h) is the same part' % bd, cold(m, 3) and 'Headland HT12' in m.text, say(m))
        for nm, regs in (('EMS', EMS), ('shadow RAM', SHADOW), ('block selects', SELECT), ('the 256-640 KB window', WINDOW), ('all of it', ALL)):
            m = run(s, strap=6, sysflag=True, regs=regs)
            check('S2 %s: %s left on, 40:72 absent: off, all memory found' % (bd, nm), cold(m, 6), say(m))
            m = warm(s, regs)
            check('S3 %s: warm start with %s left on: off, video ROM runs, chipset_init does not' % (bd, nm), warmed(m), say(m))
        m = warm(s, {})
        check('S3 %s: warm start with nothing left on: no register written' % bd, warmed(m) and not m.wr, say(m))
        m = resume(s)
        check('S4 %s: resume 0Ah reaches the program, no configuration register written, index as it was, all RAM unchanged' % bd, resumed(m) and not m.wr, say(m))
        m = resume(s, p92=3)
        check('S4 %s: the same after a port 92h reset with A20 open there: bit 0 cleared, bit 1 kept' % bd, resumed(m) and m.p92 == 2, say(m))
        for chip in (0x00, 0x20, 0xF0, 0xFF, None):
            m = run(s, chip=chip, regs={0x14: 0xC9}, p92=2)
            check('S5 %s: identification %s: nothing written, POST completes and says so' % (bd, 'absent' if chip is None else '%02Xh' % chip), m.done and not m.wr and 'No HT12 found' in m.text, say(m))
        m = run(s, chip=None, echo=True)
        check('S5 %s: no HT12, and the bus gives back the last byte written (17h, the index asked for): nothing written' % bd, m.done and not m.wr and 'No HT12 found' in m.text, say(m))
        for st in (0, 7):
            m = run(s, strap=st)
            check('S6 %s: strap code %d, no RAM: POST halts at F3h' % (bd, st), not m.done and getattr(m, 'last_post', 0) == 0xF3 and not m.bad, say(m))
        m = again(s)
        check('S7 %s: port 92h resets the CPU again after a reset through it' % bd, m.done and m.latch == 0 and m.reset_req, 'latch=%d %s' % (m.latch, say(m)))
        m = a20(s, 0, True)
        check('S8 %s: kbc_a20 closes A20 that port 92h held open, DX and the index kept' % bd, not m.a20on() and m.held, '92h=%d kbc=%s held=%s' % (m.p92, m.a20, m.held))
        m = a20(s, 2, False)
        check('S8 %s: kbc_a20 opens A20 through the keyboard controller, port 92h not written' % bd, m.a20 and not m.wr and m.held, '92h=%d kbc=%s' % (m.p92, m.a20))
        m = save(s)
        check('S10 %s: cpu_reset_post with A20 closed gives a clean reset, through port 92h bit 1 only' % bd, m.reset_req and not m.hang and m.idx == 0x22 and [w[:3] for w in m.wr] == [('92h', 0, 2)], say(m))
        m = save(s, chip=None)
        check('S10 %s: without an HT12 port 92h is not written' % bd, not m.wr, say(m))
        m = run(s, strap=5)
        check('S9 %s: the POST line' % bd, 'Headland HT12 (untested), ID 10, RAM setting 05' in m.text, repr(re.sub(' +', ' ', m.text))[:500])

        m = warm(B['r1'], EMS); check('RED R1 %s: no CS_QUIET, an EMS page hides the video ROM' % bd, not warmed(m) and m.vga == 0, say(m))
        m = warm(B['r1'], WINDOW); check('RED R1 %s: no CS_QUIET, memory above 256 KB is missing' % bd, not warmed(m) and m.size[0] != 639, say(m))
        m = warm(B['r2'], {0x14: 0x0B}); check('RED R2 %s: shadow enable left on' % bd, not warmed(m) and m.regs[0x14] & 2, say(m))
        m = warm(B['r3'], EMS); check('RED R3 %s: EMS left on' % bd, not warmed(m) and m.vga == 0, say(m))
        m = warm(B['r4'], WINDOW); check('RED R4 %s: 40000-9FFFF left off' % bd, not warmed(m) and m.size[0] != 639, say(m))
        m = run(B['r5'], strap=6, sysflag=True, regs=EMS); check('RED R5 %s: 18h left, extended memory is short' % bd, not cold(m, 6) and m.size[1] < 3072, say(m))
        m = warm(B['r6'], SELECT); check('RED R6 %s: blocks still selected' % bd, not warmed(m) and m.regs[0x12] == 3 and m.regs[0x13] == 0xF0, say(m))
        m = resume(B['r7'], p92=3); check('RED R7 %s: no CS_EARLY, a program resumed after a port 92h reset finds bit 0 still set: its next one would not come' % bd, resumed(m) and m.p92 == 3, say(m))
        m = a20(B['r8'], 0, True); check('RED R8 %s: no CS_A20_PRE, A20 stays open' % bd, m.a20on(), '92h=%d kbc=%s' % (m.p92, m.a20))
        m = save(B['r16']); check('RED R16 %s: no CS_RESET_PRE, the reset hangs' % bd, bool(m.hang), 'hang=%s' % m.hang)
        m = run(B['r9'], chip=0x20, regs={0x14: 0xC9}); check('RED R9 %s: without the identification another chip is written' % bd, any(w[0] == 0x14 for w in m.wr), say(m))
        m = run(B['r10'], strap=6); check('RED R10 %s: a write without a read is seen' % bd, any('unread' in x for x in m.bad), say(m))
        m = warm(B['r11'], {}); check('RED R11 %s: chipset_init on a warm start is seen' % bd, not warmed(m) and m.inits > 0, say(m))
        m = resume(B['r12']); check('RED R12 %s: EMS switched off under a resuming program is seen' % bd, not resumed(m) and m.regs[0x19] == 0x0F, say(m))
        m = run(B['r13'], regs={0x14: 0xC9}); check('RED R13 %s: 14h bits 7-6 left' % bd, not cold(m, 3) and m.regs[0x14] == 0xC9, say(m))
        m = resume(B['r14']); check('RED R14 %s: the index register is not put back' % bd, not resumed(m) and m.idx == 0x17, say(m))
        m = run(B['r15'], strap=3); check('RED R15 %s: rewritten straps are seen' % bd, not cold(m, 3) and any(x.startswith('10:') for x in m.bad), say(m))
    print('PASS %d FAIL %d COULD-NOT-RUN %d' % (tally['PASS'], tally['FAIL'], tally['COULD-NOT-RUN']))
    sys.exit(1 if tally['FAIL'] else (2 if tally['COULD-NOT-RUN'] or not tally['PASS'] else 0))


if __name__ == '__main__':
    main()
