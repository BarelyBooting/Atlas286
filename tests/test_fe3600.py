# SPDX-License-Identifier: MIT
"""The FE3600 chipset body (src/chipset/fe3600) and its ops, under Unicorn, on a model written from the Western Digital manual.
python tests/test_fe3600.py [board ...]   (default: every board whose profile names the fe3600 body)   Exit 0 all PASS, 1 any FAIL, 2 could not run.
Evidence label U: a model, not iron, and the ONLY evidence there is: no emulator has this chipset and no board has run this code. Model and firmware come from the
same book, so this cannot show that the book is right.

THE MODEL ("FE3600 Chip Set, Preliminary Technical Manual", WD1879 6-88): 4-bit registers at FFF01-FFFFE, opened by eight writes to FFF00, closed by a read of FFFFF
(p. 5.4, 5.5); while open, no ROM byte is readable or runs there. Version register FFF01: turns over at every read (p. 5.6). ROM mapping FFF51 and write protection FFF53, FFF55
(p. 5.15, 5.16); bank 0 upper and middle splits FFF5A-FFF61 (p. 5.17, 5.18); EMS boundary FFF76, FFF77 (p. 5.27); power-on values from the same pages. The memory map is
the power-on one, bank 1 at 0 and bank 0 at 512 KB (p. 5.17, 5.19); banks can be left out. The ROM answers at FF0000-FFFFFF, not at FEFFF0 (p. 5.15).
ASSUMED, the book does not say: a CPU reset keeps the FE3021 registers; bits 7-4 read as Ah; a split over ROM hides the ROM; a reset with A20 closed fetches from FEFFF0.
NOT MODELLED: EMS (its switch has no address in the book), refresh, timing, parity, bank moves. Accesses outside the ROM during the eight writes are watched in P1 only.

S1 cold start with the banks fitted: sizes, nothing written   S2 with program settings left on, 40:72 absent   S3 warm start: the same, chipset_init does not run
S4 resume (CMOS 0Fh = 0Ah): the registers are not even opened, all RAM unchanged   S5 no chip or another version: nothing changed   S6 the count is broken off 3 times, or always
S7 cpu_reset_post with A20 closed   S8 started at F000:E05B with the registers open: closed again   S9 the POST lines   P1 fe_unlock alone, every memory access watched
Watched in every run: each register write against MAY, IF = 0 and no port access while the registers are open, every write to FFF00 puts back the byte that is there, no write to 63h, 72h, 73h.
RED (scratch copies): R1 no CS_QUIET; R2 upper split left; R3 middle split left; R4 write protection left; R5 ROM mapping left; R6 registers left open; R7 version not checked;
R8 no CS_RESET_PRE; R9 a push between the eight writes; R10 one try; R11 quiet on a resume; R12 chipset_init on a warm start; R13 seven writes; R14 no EMS line;
R15 an upper split above 1 MB taken away; R16 another byte written to FFF00; R17 interrupts on; R18 port 63h written; R19 a bank window written; R20 no turning-bit check."""
import sys, os, re, json, shutil, tempfile, subprocess, pathlib, collections
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from harness import *

tally = collections.Counter()
TRAP, KB, REG = 0x5000, 1024, 0xFFF00
RESET = {0x06: 0, 0x10: 0, 0x50: 0, 0x51: 0, 0x53: 0, 0x55: 15, 0x57: 8, 0x59: 8, 0x5A: 0, 0x5B: 0, 0x5C: 15, 0x5D: 15, 0x5E: 0, 0x5F: 0, 0x60: 15, 0x61: 15,
         0x62: 0, 0x63: 6, 0x64: 0, 0x65: 0, 0x66: 0, 0x67: 0, 0x68: 15, 0x69: 15, 0x70: 0, 0x71: 0, 0x72: 0, 0x73: 0, 0x75: 0, 0x76: 15, 0x77: 15, 0x78: 0, 0x79: 0}
MAY = {0x51: 13, 0x53: 15, 0x55: 15, 0x5A: 15, 0x5B: 14, 0x5C: 15, 0x5D: 14, 0x5E: 15, 0x5F: 12, 0x60: 15, 0x61: 12}      # register -> bits Atlas may change
FIRST = lambda t: (t * 15, 15 - t * 15)                                                  # the initial version, read twice, starting with T = t (p. 5.6)


def build(board, rel=None, *edits):
    """a scratch copy of the tree, one file edited (each edit matches exactly once), built with a symbol map: image, symbols"""
    d = pathlib.Path(tempfile.mkdtemp(prefix='fe3600-'))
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


class FE3600(Machine):
    def __init__(self, b, chip=FIRST(0), banks=(0, 1), regs=(), code=0, sysflag=False, ram=(), abort=0, isopen=False):
        self.chip, self.regs, self.abort = chip, dict(RESET), abort        # chip: what FFF01 gives at odd and even reads; None = no FE3021
        self.regs.update(regs)
        self.first, self.open, self.count, self.turn = dict(self.regs), False, 0, 0
        self.unlocks, self.wr, self.bad, self.inits, self.vga, self.rom, self.hang = 0, [], [], 0, 0, None, None
        self.isopen, self.n0 = isopen, 0                                  # n0: writes to FFF00
        img, syms = b
        c = cmos_default(); c[0x0F] = code
        super().__init__(img, syms, c, ram_kb=1024)
        if sysflag:
            self.kbc_status |= 4
        self.add_card(0x3D4)
        self.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')          # no timer in the model
        a = 0xF0000 + syms['chipset_init']
        self.uc.hook_add(UC_HOOK_CODE, self._ini, None, a, a)
        for n, lo, size in ((1, 0, 0x80000), (0, 0x80000, 0x20000)):
            if n not in banks:
                self.uc.mem_unmap(lo, size)
                self.uc.mmio_map(lo, size, lambda uc, a, size, ud: (1 << 8 * size) - 1, None, lambda *a: None, None)
        for a, v in ram:
            self.uc.mem_write(a, v)
        self.uc.hook_add(UC_HOOK_MEM_READ, self._mrd, None, REG, 0xFFFFF)
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self._mwr, None, REG, 0xFFFFF)
        self.banks = banks

    def _ini(self, *a): self.inits += 1

    # ---- the register window
    def ver(self): return 0xA0 | self.chip[self.turn & 1]

    def page(self):              # what FFF00-FFFFF reads as
        if not self.open:
            return self.seen[15][-256:]
        p = bytearray(b'\xA5' * 256)                                     # nothing the book lists: junk
        for r, v in self.regs.items():
            p[r] = 0xA0 | v
        p[1], p[0], p[255] = self.ver(), self.seen[15][-256], self.seen[15][-1]
        return bytes(p)

    def show(self): self.uc.mem_write(REG, self.page())

    def _mrd(self, uc, acc, a, size, val, ud):
        if not self.open:
            return
        if a <= 0xFFFFF < a + size:
            self.open, self.count = False, 0
            self.show()
        elif a == REG + 1:
            uc.mem_write(a, bytes([self.ver()]))
            self.turn += 1
        if self.open and uc.reg_read(UC_X86_REG_EFLAGS) & 0x200:
            self.bad.append('IF = 1 while open')

    def _mwr(self, uc, acc, a, size, val, ud):
        r, val = a - REG, val & 255
        if size != 1:
            self.bad.append('a %d-byte write at %05X' % (size, a))
        if r == 0:
            self.n0 += 1
            if val != uc.mem_read(a, 1)[0]:
                self.bad.append('FFF00 = %02X' % val)
            if self.open or self.chip is None:
                return
            self.count += 1
            if self.abort and self.count == 5:                           # something else on the bus starts the count again
                self.abort, self.count = self.abort - 1, 0
            if self.count == 8:
                self.open, self.unlocks = True, self.unlocks + 1
                self.show()
        elif self.open:
            old = self.regs.get(r)
            self.wr.append((r, old, val & 15))
            if old is None or (old ^ val) & 15 & ~MAY.get(r, 0):
                self.bad.append('FFF%02X: %s to %X' % (r, old, val & 15))
            self.regs[r] = val & 15
            self.view()
        else:
            self.bad.append('a write to ROM at %05X' % a)

    # ---- C0000-FFFFF, by 16 KB blocks, and write protection
    def view(self):
        g = self.regs
        up, lo = (g[0x5A] << 4 | g[0x5B] & 14) >> 1, (g[0x5C] << 4 | g[0x5D] & 14) >> 1          # 128 KB steps
        mu, ml = (g[0x5E] << 4 | g[0x5F] & 12) >> 2, (g[0x60] << 4 | g[0x61] & 12) >> 2          # 16 KB steps
        for n in range(16):
            k = 48 + n
            o = n * 0x4000
            v = (self.shadow if lo <= k >> 3 <= up or n < 8 and ml <= k <= mu else self.rom)[o:o + 0x4000]
            if v is not None and n < {0: 0, 1: 1, 2: 2}.get(g[0x51] >> 2, 0):                    # video ROM taken from F8000 (p. 5.15)
                v = self.rom[0x38000 + o:0x3C000 + o]
            if v != self.seen[n]:
                self.uc.mem_write(0xC0000 + o, v)
                self.seen[n] = v
        self.show()

    def protect(self):           # not from inside a memory hook (Unicorn crashes): at the next port access, and before a start
        g = self.regs
        prot = g[0x55] <= 9 and g[0x53] >= 8 and 0 in self.banks
        for s in (8, 9):
            on = prot and g[0x55] <= s <= g[0x53]
            if on != self.prot[s - 8]:
                self.uc.mem_protect(s << 16, 0x10000, UC_PROT_READ | UC_PROT_EXEC if on else UC_PROT_ALL)
                self.prot[s - 8] = on

    def fake_vga(self):          # 512 bytes; its init says so at port E0h (nothing else in the model uses it)
        rom = bytearray(512)
        rom[0:9] = bytes([0x55, 0xAA, 1, 0x50, 0xE6, 0xE0, 0x58, 0xCB, 0])
        rom[511] = -sum(rom) & 255
        self.uc.mem_write(0xC0000, bytes(rom))

    def reset(self):
        if self.rom is None:     # boot() has made its last change to the ROMs
            self.rom = bytes(self.uc.mem_read(0xC0000, 0x40000))
            s = bytearray(b'\xFF' * 0x30000 + self.rom[0x30000:])
            s[0x30000 + self.romfix] ^= 1                                # RAM copy: the same BIOS but for one unused byte, no video ROM
            self.shadow, self.seen, self.prot = bytes(s), [self.rom[i:i + 0x4000] for i in range(0, 0x40000, 0x4000)], [False, False]
            self.open = self.isopen
            self.view()
            self.protect()
        super().reset()

    # ---- ports
    def idle(self):              # Atlas goes on with POST only when it has closed what it opened
        if self.open and self.unlocks:
            self.bad.append('port access while open')

    def _in(self, uc, port, size, ud):
        self.protect()
        self.idle()
        return super()._in(uc, port, size, ud)

    def _out(self, uc, port, size, val, ud):
        self.protect()
        self.idle()
        if port in (0x63, 0x72, 0x73):
            self.bad.append('port %02X = %02X' % (port, val & 255))
        elif port == 0xE0:
            self.vga += 1
        elif port == 0x64 and val & 255 == 0xFE and not self.a20:
            self.hang = 'reset with A20 closed'
            uc.emu_stop()
        else:
            super()._out(uc, port, size, val, ud)


def run(b, until=None, entry=0xFFFF0, **k):
    m = FE3600(b, **k)
    before = bytes(m.uc.mem_read(0, 0x80000)) if 1 in m.banks else b''
    end = until or 0xF0000 + b[1]['post_setup_hook']
    if entry != 0xFFFF0:         # a jump, not a CPU reset: the first instruction is not at the reset vector
        go = m.uc.emu_start
        def start(begin, *a):
            m.uc.reg_write(UC_X86_REG_EIP, begin - 0xF0000)
            return go(begin, *a)
        m.uc.emu_start = lambda begin, *a: start(entry if m.resets == 1 else begin, *a)
    cs, ip = m.boot(end, max_insn=120_000_000, max_resets=40)
    m.done = (cs << 4) + ip == end and not m.hang
    m.size = int.from_bytes(m.uc.mem_read(0x413, 2), 'little') if 1 in m.banks else 0, m.cmos[0x30] | m.cmos[0x31] << 8
    m.same = not before or before == bytes(m.uc.mem_read(0, 0x80000))
    m.text = bytes(m.uc.mem_read(0xB8000, 4000))[::2].decode('latin-1')
    return m


def say(m): return 'done=%s hang=%s post=%02X base=%d ext=%d vga=%d chipset_init=%d resets=%d a20=%d open=%s opened=%d writes=%s bad=%s' % (
    m.done, m.hang, getattr(m, 'last_post', 0), *m.size, m.vga, m.inits, m.resets, m.a20, m.open, m.unlocks, ['%02X:%s>%X' % w for w in m.wr][:12], m.bad[:4])


def quiet(m, keep=()):           # the power-on state of everything a program may have changed; every other bit as it was found
    exp = {r: v & ~MAY.get(r, 0) | RESET.get(r, 0) & MAY.get(r, 0) for r, v in m.first.items()}
    exp.update({r: m.first[r] for r in keep})
    return m.regs == exp and not m.bad and not m.open and bytes(m.uc.mem_read(0xC0000, 0x40000)) == m.rom


def cold(m, base=639, **k): return m.done and m.size == (base, 0) and quiet(m, **k) and m.vga == 1 and m.inits >= 1 and not m.a20
def warmed(m, **k): return m.done and m.size[0] == 639 and quiet(m, **k) and m.vga == 1 and m.inits == 0 and m.resets == 1 and not m.a20


PLAIN = [(0x472, b'\x34\x12')]
SPLIT = (0x5A, 0x5B, 0x5C, 0x5D)
UPPER = {0x5A: 0, 0x5B: 14, 0x5C: 0, 0x5D: 14}                          # RAM at E0000-FFFFF
MIDDLE = {0x5E: 13, 0x5F: 12, 0x60: 12, 0x61: 0}                        # RAM at C0000-DFFFF
PROTECT = {0x53: 15, 0x55: 8}                                           # 80000-FFFFF
MAPPED = {0x51: 4}                                                      # the video ROM at C0000 is taken from F8000
EXT = {0x5A: 1, 0x5B: 4, 0x5C: 1, 0x5D: 0}                              # bank 0 also at 100000-15FFFF
ALL = {**UPPER, **MIDDLE, **PROTECT, **MAPPED}
def warm(b, regs, **k): return run(b, sysflag=True, regs=regs, ram=PLAIN, **k)


def resume(b, **k):
    pat = bytes((i * 7 + (i >> 8)) & 255 for i in range(0x34000 - 0x6000))
    return run(b, until=TRAP, regs=ALL, code=0x0A, sysflag=True, ram=[(0x6000, pat), (0x467, TRAP.to_bytes(2, 'little') + b'\0\0'), (TRAP, b'\xEB\xFE')], **k)
def resumed(m): return m.done and m.same and m.regs == m.first and not m.unlocks and not m.wr and not m.bad


def save(b):
    m = run(b)
    m.a20, m.reset_req = False, False
    m.call('cpu_reset_post', max_insn=5_000_000)
    return m


def probe(b, **k):               # fe_unlock alone after a POST; every data access outside the ROM while the count runs starts it again
    m = run(b, **k)
    m.unlocks, m.out, m.n0 = 0, 0, 0
    def other(uc, acc, a, size, val, ud):
        if 0 < m.count < 8:
            m.out, m.count = m.out + 1, 0
    m.uc.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, other, None, 0, 0xEFFFF)
    m.uc.reg_write(UC_X86_REG_BX, 0x1234); m.uc.reg_write(UC_X86_REG_CX, 0x5678); m.uc.reg_write(UC_X86_REG_EFLAGS, 2)
    m.count = 0
    m.call('fe_unlock')
    m.al = m.uc.reg_read(UC_X86_REG_AX) & 255
    m.held = m.uc.reg_read(UC_X86_REG_BX) == 0x1234 and m.uc.reg_read(UC_X86_REG_CX) == 0x5678 and m.uc.reg_read(UC_X86_REG_SP) == 0x100
    return m


def main():
    boards = sys.argv[1:] or sorted(p.parent.name for p in (ROOT / 'boards').glob('*/profile.inc') if re.search(r'^%define ATLAS_CHIPSET_BODY "src/chipset/fe3600/', p.read_text(), re.M))
    if not boards:
        check('population: a board with the fe3600 body', False, 'none', cnr=True)
    for bd in boards:
        body, ops, post = 'src/chipset/fe3600/fe3600.asm', 'src/chipset/fe3600/ops.inc', 'src/core/post.asm'
        gone = lambda op: (r'^        %s\b[^\n]*\n' % op, '')
        off = lambda r: (r'^(fe_qt:|\.mid:)?( *)db %s, 0x\w\w, 0x\w\w' % r, r'\1\2db %s, 0xFF, 0x00' % r)
        jobs = dict(shipped=(), r1=(post, gone('CS_QUIET')), r2=(body, *map(off, ('0x5A', '0x5B', '0x5C', '0x5D'))), r3=(body, *map(off, ('0x5E', '0x5F', '0x60', '0x61'))),
                    r4=(body, *map(off, ('0x53', '0x55'))), r5=(body, off('0x51')), r6=(body, (r'^\.x:     FE_LOCK[^\n]*', '.x:')),
                    r7=(body, (r'^        jne \.o\n', ''), (r'^        jnz \.o\n', '')), r8=('src/core/at.asm', gone('CS_RESET_PRE')),
                    r9=(body, (r'^(%rep 8\n)', r'\1        push ax\n        pop ax\n')), r10=(body, (r'^        mov cx, 4$', '        mov cx, 1')),
                    r11=(ops, (r'^(%macro CS_EARLY 0\n)', r'\1        mov sp, 0x4000\n        call fe_quiet\n')), r12=(body, (r'^fe_quiet:\n', 'fe_quiet:\n        call chipset_init\n')),
                    r13=(body, (r'^%rep 8$', '%rep 7')), r14=(body, (r'^        cmp dx, 0x0E0F', '        cmp dx, dx')),
                    r15=(body, (r'^        mov si, fe_qt\.mid\n', '')), r16=(body, (r'^\.t:     mov al, \[cs:bx\]', '.t:     mov al, 0x55')),
                    r17=(body, (r'^        cli\n', '        sti\n')), r18=(body, (r'^(chipset_init:\n)', r'\1        mov al, 4\n        out 0x63, al\n')),
                    r19=(body, (r'^(fe_qt:)', r'\1  db 0x5F, 0xFF, 0x00\n        db 0x57, 0xF0, 0x04\n        ')), r20=(body, (r'^        jnz \.y$', '        jmp short .y'), (r'^        jne \.o$', ''), (r'^        jnz \.o$', '')))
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
        lo, hi = s[1]['fe_unlock'], s[1]['s_fe']
        check('S0 %s: the code that opens the registers is not among them' % bd, lo < hi < 0xFF00, '%04X-%04X' % (lo, hi))
        for t in (0, 1):
            m = run(s, chip=FIRST(t))
            check('S1 %s: banks 0 and 1 give 639 KB; a chip in its power-on state is found and not written (T = %d first)' % (bd, t), cold(m) and not m.wr and m.unlocks and 'Western Digital FE3600' in m.text, say(m))
        m = run(s, banks=(1,))
        check('S1 %s: bank 1 alone gives 511 KB' % bd, cold(m, 511) and not m.wr, say(m))
        m = run(s, banks=(0,))
        check('S1 %s: bank 0 alone: no RAM at 0, POST halts at F3h' % bd, not m.done and getattr(m, 'last_post', 0) == 0xF3 and not m.bad, say(m))
        for nm, regs in (('RAM at E0000-FFFFF', UPPER), ('RAM at C0000-DFFFF', MIDDLE), ('write protection', PROTECT), ('video ROM mapping', MAPPED), ('all of it', ALL)):
            m = run(s, sysflag=True, regs=regs)
            check('S2 %s: %s left on, 40:72 absent: off, all memory found' % (bd, nm), cold(m) and m.wr, say(m))
            m = warm(s, regs)
            check('S3 %s: warm start with %s left on: off, video ROM runs, chipset_init does not' % (bd, nm), warmed(m) and m.wr, say(m))
        m = warm(s, {})
        check('S3 %s: warm start with nothing left on: no register written' % bd, warmed(m) and not m.wr, say(m))
        m = warm(s, EXT)
        check('S3 %s: bank 0 also above 1 MB: that split is left alone' % bd, warmed(m, keep=SPLIT) and not m.wr, say(m))
        m = resume(s)
        check('S4 %s: resume 0Ah reaches the program, registers not opened, all RAM unchanged' % bd, resumed(m), say(m))
        for nm, chip, line in (('no chip', None, 'no FE3600 found'), ('a version register that stands still', (15, 15), 'no FE3600 found'), ('another version', (2, 13), 'unknown FE3021 version'),
                               ('a version where only bit 0 turns', (0, 1), 'unknown FE3021 version')):
            m = run(s, chip=chip, regs=MIDDLE if chip else {}, sysflag=True)
            check('S5 %s: %s: nothing written, closed again, POST says so' % (bd, nm), m.done and not m.wr and not m.bad and not m.open and line in m.text, say(m))
        m = warm(s, ALL, abort=3)
        check('S6 %s: the count broken off 3 times: the fourth try opens' % bd, warmed(m) and m.wr, say(m))
        m = run(s, abort=1000)
        check('S6 %s: always broken off: nothing written, POST completes' % bd, m.done and not m.wr and not m.bad and 'no FE3600 found' in m.text, say(m))
        m = save(s)
        check('S7 %s: cpu_reset_post with A20 closed gives a clean reset' % bd, m.reset_req and not m.hang, say(m))
        m = run(s, entry=0xFE05B, isopen=True, sysflag=True, ram=PLAIN)
        check('S8 %s: started at F000:E05B with the registers open: closed again, ROM checksum good' % bd, warmed(m) and not re.search(r'(?i)checksum', m.text), say(m))
        m = warm(s, {0x76: 0, 0x77: 0})
        check('S9 %s: EMS boundary not at its power-on value: POST says to switch off, writes nothing' % bd, m.done and not m.wr and 'EMS memory may still be on' in m.text, say(m))
        m = warm(s, {})
        check('S9 %s: no EMS line otherwise' % bd, m.done and 'EMS memory' not in m.text and '(untested)' in m.text, say(m))
        m = probe(s)
        check('P1 %s: fe_unlock opens at the first try, no access outside the ROM during the count, BX, CX and SP kept' % bd, m.al == 1 and m.n0 == 8 and not m.out and m.open and m.held, 'al=%d writes=%d out=%d held=%s %s' % (m.al, m.n0, m.out, m.held, say(m)))

        m = warm(B['r1'], MIDDLE); check('RED R1 %s: no CS_QUIET, RAM hides the video ROM' % bd, not warmed(m) and m.vga == 0, say(m))
        m = warm(B['r1'], PROTECT); check('RED R1 %s: no CS_QUIET, write-protected memory is missing' % bd, not warmed(m) and m.size[0] != 639, say(m))
        m = warm(B['r2'], UPPER); check('RED R2 %s: RAM left at E0000-FFFFF' % bd, not warmed(m) and m.regs[0x5B] == 14, say(m))
        m = warm(B['r3'], MIDDLE); check('RED R3 %s: RAM left at C0000-DFFFF' % bd, not warmed(m) and m.vga == 0, say(m))
        m = warm(B['r4'], PROTECT); check('RED R4 %s: write protection left' % bd, not warmed(m) and m.size[0] != 639, say(m))
        m = warm(B['r5'], MAPPED); check('RED R5 %s: ROM mapping left, the video ROM is gone' % bd, not warmed(m) and m.vga == 0, say(m))
        m = warm(B['r6'], {}); check('RED R6 %s: registers left open after CS_QUIET are seen' % bd, not warmed(m) and any('while open' in x for x in m.bad), say(m))
        m = run(B['r7'], chip=(2, 13), regs=MIDDLE, sysflag=True); check('RED R7 %s: without the version check another version is written' % bd, bool(m.wr), say(m))
        m = save(B['r8']); check('RED R8 %s: no CS_RESET_PRE, the reset does not come' % bd, bool(m.hang), say(m))
        m = probe(B['r9']); check('RED R9 %s: a stack access between the writes, the registers do not open' % bd, m.out > 0 and m.al == 0 and not m.unlocks, 'al=%d out=%d' % (m.al, m.out))
        m = warm(B['r10'], ALL, abort=3); check('RED R10 %s: one try only is not enough' % bd, not warmed(m) and not m.wr, say(m))
        m = resume(B['r11']); check('RED R11 %s: settings switched off under a resuming program are seen' % bd, not resumed(m) and bool(m.wr), say(m))
        m = warm(B['r12'], {}); check('RED R12 %s: chipset_init on a warm start is seen' % bd, not warmed(m) and m.inits > 0, say(m))
        m = probe(B['r13']); check('RED R13 %s: seven writes do not open at the first try' % bd, m.n0 > 8, 'al=%d writes=%d' % (m.al, m.n0))
        m = warm(B['r14'], {0x76: 0, 0x77: 0}); check('RED R14 %s: the EMS line is missing' % bd, m.done and 'EMS memory' not in m.text, say(m))
        m = warm(B['r15'], EXT); check('RED R15 %s: a split above 1 MB taken away is seen' % bd, not warmed(m, keep=SPLIT) and m.regs[0x5A] == 0, say(m))
        m = run(B['r16']); check('RED R16 %s: another byte written to FFF00 is seen' % bd, any(x.startswith('FFF00') for x in m.bad), say(m))
        m = run(B['r17']); check('RED R17 %s: interrupts on while the registers are open are seen' % bd, any('IF = 1' in x for x in m.bad), say(m))
        m = run(B['r18']); check('RED R18 %s: a write to port 63h is seen' % bd, any(x.startswith('port 63') for x in m.bad), say(m))
        m = warm(B['r19'], UPPER); check('RED R19 %s: a write to a bank window is seen' % bd, any(x.startswith('FFF57') for x in m.bad), say(m))
        m = run(B['r20'], chip=None); check('RED R20 %s: without the turning bit a board with no FE3600 is written' % bd, bool(m.bad), say(m))
    print('PASS %d FAIL %d COULD-NOT-RUN %d' % (tally['PASS'], tally['FAIL'], tally['COULD-NOT-RUN']))
    sys.exit(1 if tally['FAIL'] else (2 if tally['COULD-NOT-RUN'] or not tally['PASS'] else 0))


if __name__ == '__main__':
    main()
