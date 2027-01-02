# SPDX-License-Identifier: MIT
"""The SCAMP chipset body (src/chipset/scamp) and the ops it needs in shared code, under Unicorn, on a model written from the VLSI data book, not from an emulator.
python tests/test_scamp.py [board ...]   (default: every board whose profile names the scamp body)   Exit 0 all PASS, 1 any FAIL, 2 could not run.
Evidence label U: a model, not iron. No refresh, no timing, no parity; an empty bank drops writes and reads FFh or, in
one run, the last word on the bus.

THE MODEL (VL82C310/VL82C311/VL82C311L data book, January 1992): index ECh / data EDh (p. 58); FBh / F9h unlock and lock the writes to E8h-EFh (p. 60), locked at
power-on here with the index on another register (the book does not say); RAMMAP 03h (p. 23) and its maps (Tables 1-3, pp. 19, 20); each 1 KB of address space goes to a bank, row pins and high column
pins by Tables 5-7 (pp. 21, 22), and a fitted part ignores the pins it does not have; Table 7's interleaved column names A12 twice and A22 nowhere, so both
readings are run; the 384 KB remap (p. 27); SLTPTR 02h (pp. 25, 26); the backfill window (pp. 31, 33); port 92h bit 1 and EEh ORed with the keyboard controller's
A20 (p. 58); port 92h bit 0 a latch ORed with the controller's reset (p. 59); a CPU reset with A20 closed hangs (p. 59); configuration survives a CPU reset (p. 63).

S1 every population (Table 7 both ways): map, end of on-board memory, base and extended size, one sizing run, EMS and shadow off, no RAMMAP write after it, A20 closed at the end
S2 0588h and 058Ah-058Dh are the same after the sizing run as before it     S3 warm start after a program left EMS, backfill and shadow RAM on: off, map unchanged
S4 resume (CMOS 0Fh = 0Ah): nothing written to the chip, all RAM unchanged  S5 not a SCAMP: no register written; a strapped map 1010/1011: left alone
S6 no bank at all: POST halts at F3h   S7 a program's port 92h reset: POST's own resets and the 87h return still work   S8 kbc_a20 closes A20 that 92h opened, and opens it
S9 cpu_reset_post (Setup's save) with A20 closed reaches the reset vector
RED (scratch copies): R1 no CS_SIZE; R2 sizing inside chipset_init; R3 bank 0 asked on a row bit in place of MA9; R4 no part test; R5 the notes
not carried; R6 no CS_QUIET; R7 no CS_EARLY; R8 no CS_A20_PRE; R9 no CS_RESET_PRE; R10 no A22/A23 check for
16 MB, under the other reading of Table 7; R11 no other word on the bus before the read-back; R12 no unlock."""
import sys, os, re, json, mmap, ctypes, shutil, tempfile, subprocess, pathlib, collections
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from harness import *

tally = collections.Counter()
TRAP = 0x5000
KB = 1024
S, M, L = 512, 2048, 8192                         # a bank of 256K, 1M, 4M parts, in KB
MAPS = {0: (S,), 1: (S, S), 2: (S, S, S), 3: (S,) * 4, 4: (M,), 5: (M, M), 6: (M,) * 3, 7: (M,) * 4, 8: (L,), 9: (L, L), 10: (0, 0, L), 11: (0, 0, L, L),
        12: (S, S, M), 13: (S, S, M, M), 14: (M, M, L)}                                                                              # Tables 1, 2
# fitted banks -> RAMMAP bits 4-0, SLTPTR, base KB (40:13), extended KB
POP = [((S,), 0x00, 0x08, 511, 0), ((S, S), 0x11, 0x16, 639, 384), ((S,) * 3, 0x02, 0x18, 639, 512), ((S,) * 4, 0x13, 0x26, 639, 1408), ((M,), 0x14, 0x26, 639, 1408),
       ((M, M), 0x15, 0x46, 639, 3456), ((M,) * 3, 0x06, 0x60, 639, 5120), ((M,) * 4, 0x07, 0x80, 639, 7168), ((L,), 0x08, 0x80, 639, 7168),
       ((L, L), 0x09, 0xFF, 639, 0x3B80), ((S, S, M), 0x1C, 0x36, 639, 2432), ((S, S, M, M), 0x0D, 0x50, 639, 4096), ((M, M, L), 0x0E, 0xC0, 639, 11264),
       ((M, S), 0x14, 0x26, 639, 1408), ((S, 0, S), 0x00, 0x08, 511, 0), ((L, M), 0x08, 0x80, 639, 7168), ((M, M, S), 0x15, 0x46, 639, 3456)]


def build(board, rel=None, *edits):
    """a scratch copy of the tree, one file edited (each edit exactly one match), built with a symbol map: image, symbols"""
    d = pathlib.Path(tempfile.mkdtemp(prefix='scamp-'))
    try:
        for s in ('src', 'boards', 'tools'):
            shutil.copytree(ROOT / s, d / s, ignore=shutil.ignore_patterns('__pycache__'))
        for a, b in edits:
            t, n = re.subn(a, b, (d / rel).read_text(), flags=re.M)
            assert n == 1, 'the edit of %s matched %d times' % (rel, n)
            (d / rel).write_text(t)
        env = dict(os.environ, ATLAS_NASM_DEFS='-DSYMMAP -DATLAS_EXT_PROBE', ATLAS_BUILD_DATE='2026-12-23')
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


def pins(a, part, inter, t7):
    """1 KB block of address a -> (bank of the pair or None, MA0-MA10 of the row, MA9 and MA10 of the column), Tables 5-7; a pin the table leaves empty is None"""
    b = lambda n: a >> n & 1
    row = [b(n) for n in (18, 17, 16, 15, 14, 13, 12)]
    if part == S:
        return (b(10) if inter else None), row + [b(11), b(19 if inter else 10), None, None], [None, None]
    if part == M:
        return (b(10) if inter else None), row + [b(20 if inter else 11), b(19), b(21 if inter else 20), None], [b(11 if inter else 10), None]
    if inter:
        row, top = (row, b(22)) if t7 else (row[:6] + [b(22)], b(12))
        return b(10), row + [b(20), b(19), b(21), b(23)], [b(11), top]
    return None, row + [b(20), b(19), b(21), b(22)], [b(10), b(11)]


def cell(a, m, fitted, t7):
    """address in the unmoved linear map m -> (bank, KB block in the fitted part), or None where nothing answers"""
    banks, base = MAPS.get(m & 15, ()), 0
    for p in (0, 2):
        pair = [k for k in banks[p:p + 2] if k]
        size = sum(pair) * KB
        if a < base + size:
            inter = len(pair) == 2
            sel, row, col = pins(a, pair[0], inter, t7)
            i = p + (sel or 0)
            real = fitted[i] if i < len(fitted) else 0
            if not real:
                return None
            n = {S: (9, 0), M: (10, 1), L: (11, 2)}[real]
            v = 0
            for x in row[:n[0]] + col[:n[1]]:
                v = v << 1 | (x or 0)              # a pin the table leaves empty is taken as 0
            return i, v
        base += size
    return None


class Scamp(Machine):
    def __init__(self, b, fitted, version=0xD6, strap=0x80, code=0, sysflag=False, t7=0, regs=(), p92=0, ram=(), floating=False, bit7=0x80):
        self.regs = {0: version, 2: 0xFF, 3: strap, 0x0B: 0x20, 0x0C: 0, 0x0E: 0, 0x0F: 0, 0x10: 0, 0x11: 0}
        self.regs.update(regs)
        self.idx, self.fitted, self.t7, self.locked, self.p92, self.eidx = 0x10, fitted, t7, bool(bit7), p92, 0
        self.pages = [[0, 0] for _ in range(64)]
        self.chip = [bytearray(k * KB) for k in fitted]
        self.wr, self.sized, self.inits, self.stray, self.hang, self.notes, self.last, self.floating, self.bit7 = [], [], 0, [], None, [], 0xFFFF, floating, bit7
        img, syms = b
        self.buf = mmap.mmap(-1, 0x1000000)          # the CPU's view of on-board memory; the chips are the truth when the map changes
        self.ptr = ctypes.addressof(ctypes.c_char.from_buffer(self.buf))
        self.tr, self.on, self.dead, self.win = {}, set(), set(), False
        c = cmos_default(); c[0x0F] = code
        super().__init__(img, syms, c, ram_kb=1024)
        self.uc.mem_unmap(0, 0xA0000)
        if sysflag:
            self.kbc_status |= 4
        self.add_card(0x3D4)
        if 'mon_window' in syms: self.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')          # no timer in the model
        for s, f in (('chipset_init', self._ini), ('scamp_size', self._siz), ('scamp_size.x', self._end)):
            self.uc.hook_add(UC_HOOK_CODE, f, None, 0xF0000 + syms[s], 0xF0000 + syms[s])
        self.remap()
        for a, v in ram:
            self.uc.mem_write(a, v)

    def _ini(self, *a): self.inits += 1
    def note(self): return bytes(self.uc.mem_read(0x588, 1)) + bytes(self.uc.mem_read(0x58A, 4))
    def _siz(self, *a): self.sized.append(self.resets); self.notes.append(self.note())
    def _end(self, *a): self.notes.append(self.note())

    def total(self): return sum(MAPS.get(self.regs[3] & 15, ())) * KB
    def ems(self): return self.regs[0x0B] & 0xC0 == 0xC0 and self.regs[2] >= 0x0A and self.total() >= 0x100000 and not (self.total() == 0x100000 and self.regs[3] & 0x10)

    def phys(self, a):           # CPU address -> address in the unmoved linear map, or None: slot bus
        t, p = self.total(), self.regs[2]
        end = 0x1000000 if p >= 0xFE else (0x10 if 0x0A <= p < 0x10 else p) << 16
        moved = self.regs[3] & 0x10 and t in (0x100000, 0x200000, 0x300000, 0x400000)
        if a >= end or 0xA0000 <= a < 0x100000 or a >= 0xFE0000:
            return None
        if a < t:
            return a
        return a - t + 0xA0000 if moved and a < t + 0x60000 else None

    def remap(self):
        for a, c in self.tr.items():                  # back into the chips
            if c:
                self.chip[c[0]][c[1] * KB:c[1] * KB + KB] = self.buf[a:a + KB]
        new = {}
        # a part that is not the one the map means, an empty bank, or the EMS window: every access below 640 KB is decoded on its own
        win = self.ems() or any(k and (self.fitted[i] if i < len(self.fitted) else 0) != k for i, k in enumerate(MAPS.get(self.regs[3] & 15, ())))
        for a in [*range(0, 0 if win else 0xA0000, KB), *range(0x100000, 0x1000000, KB)]:
            p = self.phys(a)
            if p is not None:
                new[a] = cell(p, self.regs[3], self.fitted, self.t7)
        for a, c in new.items():
            self.buf[a:a + KB] = self.chip[c[0]][c[1] * KB:c[1] * KB + KB] if c else b'\xFF' * KB
        on = {a & ~0xFFFF for a, c in new.items() if c}          # empty banks and the slot bus: not mapped as RAM
        dead = {a for a in range(0, 0 if win else 0xA0000, 0x10000) if a not in on}
        for a in self.on - on:
            self.uc.mem_unmap(a, 0x10000)
        if self.win:
            self.uc.mem_unmap(0, 0xA0000)
        for a in self.dead - dead:
            self.uc.mem_unmap(a, 0x10000)
        for a in on - self.on:
            if a >= 0x100000:
                for q in range(a, a + 0x10000, 0x1000):          # pages opened as a floating bus by an earlier access
                    try:
                        self.uc.mem_unmap(q, 0x1000)
                    except UcError:
                        pass
            self.uc.mem_map_ptr(a, 0x10000, UC_PROT_ALL, self.ptr + a)
        if win:
            self.uc.mmio_map(0, 0xA0000, self._mrd, None, self._mwr, None)
        for a in dead - self.dead:
            self.uc.mem_map(a, 0x10000, UC_PROT_READ)
            self.uc.mem_write(a, b'\xFF' * 0x10000)
        self.tr, self.on, self.win, self.dead = new, on, win, dead

    def _wcell(self, a):         # CPU address below 640 KB -> the chip and the byte in it, or None
        if a >= 0x40000 and self.ems():
            n = 0x0C + (a - 0x40000) // 0x4000
            lo, hi = self.pages[n]
            if n != 0x0C:
                self.stray.append(a)
            a = ((hi & 3) << 8 | lo) << 14 | a & 0x3FFF
        else:
            a = self.phys(a)
        c = None if a is None else cell(a, self.regs[3], self.fitted, self.t7)
        return c and (self.chip[c[0]], c[1] * KB + (a & 1023))

    def _mrd(self, uc, a, size, ud):
        v = 0
        for i in range(size):
            c = self._wcell(a + i)
            v |= (c[0][c[1]] if c else (self.last >> 8 * i & 255 if self.floating else 0xFF)) << 8 * i
        self.last = v
        return v

    def _mwr(self, uc, a, size, val, ud):
        self.last = val
        for i in range(size):
            c = self._wcell(a + i)
            if c:
                c[0][c[1]] = val >> 8 * i & 255

    def a20on(self): return self.a20 or bool(self.p92 & 2)

    def _in(self, uc, port, size, ud):
        if port == 0xED:
            v = self.regs.get(self.idx, 0)
            return v | {3: self.bit7, 0x0B: 0x20}.get(self.idx, 0)
        if port == 0x92:
            return self.p92
        if port == 0xEE:
            self.p92 |= 2
            return 0xFF
        if port == 0xEF:
            self.pulse()
            return 0xFF
        return super()._in(uc, port, size, ud)

    def pulse(self):
        if not self.a20on():
            self.hang = 'reset with A20 closed'
            self.uc.emu_stop()
        elif self.p92 & 1:
            self.hang = 'reset while the port 92h latch is set'
            self.uc.emu_stop()
        else:
            self.reset_req = True
            self.uc.emu_stop()

    def _out(self, uc, port, size, val, ud):
        val &= 255
        if port == 0xFB:
            self.locked = False
        elif port == 0xF9:
            self.locked = True
        elif 0xE8 <= port <= 0xED and self.locked:
            self.wr.append(('locked', port, self.resets))
        elif port == 0xEC:
            self.idx = val
        elif port == 0xED:
            self.wr.append((self.idx, val, self.resets))
            if self.idx:
                old = self.regs.get(self.idx, 0)
                self.regs[self.idx] = val
                if self.idx in (2, 3, 0x0B) and old != val:
                    self.remap()
        elif port == 0xE8:
            self.eidx = val & 63
        elif port in (0xEA, 0xEB):
            self.pages[self.eidx][port - 0xEA] = val
        elif port == 0x92:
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
    m = Scamp(b, fitted, **k)
    low = lambda: bytes(m.uc.mem_read(0, 0xA0000)) if not m.win else b''.join(bytes(c) for c in m.chip)
    before = low()
    end = until or 0xF0000 + b[1]['post_setup_hook']
    cs, ip = m.boot(end, max_insn=120_000_000, max_resets=40)
    m.done = (cs << 4) + ip == end and not m.hang
    m.same = before == low()
    m.base = int.from_bytes(m.uc.mem_read(0x413, 2), 'little')
    m.ext = m.cmos[0x30] | m.cmos[0x31] << 8
    m.quiet = m.regs[0x0B] & 0xDF == 0 and not any(m.regs[r] for r in (0x0C, 0x0E, 0x0F, 0x10, 0x11))
    m.maps = [(v, r) for i, v, r in m.wr if i == 3]
    return m


def say(m): return 'a20=%d ' % m.a20on() + 'done=%s hang=%s post=%02X map=%02X end=%02X base=%d ext=%d sized=%s last map write in pass %s chipset_init=%d resets=%d quiet=%s stray=%d notes=%s' % (
    m.done, m.hang, getattr(m, 'last_post', 0), m.regs[3], m.regs[2], m.base, m.ext, m.sized, m.maps[-1][1] if m.maps else None, m.inits, m.resets, m.quiet, len(m.stray),
    [n.hex() for n in m.notes])


def good(m, p):
    return m.done and (m.regs[3] & 0x1F, m.regs[2], m.base, m.ext) == p[1:] and m.quiet and m.sized == [1] and all(r == 1 for _, r in m.maps) and not m.stray and not m.a20on()


def resume(b, **k):
    pat = bytes((i * 7 + (i >> 8)) & 255 for i in range(0x90000 - 0x6000))
    return run(b, (M,), until=TRAP, strap=0x94, code=0x0A, sysflag=True, ram=[(0x6000, pat), (0x467, TRAP.to_bytes(2, 'little') + b'\0\0'), (TRAP, b'\xEB\xFE')], **k)


LEFT = {2: 0x26, 3: 0x84, 0x0B: 0xE0, 0x0E: 0x55, 0x11: 0xA0}      # what a program may leave on: EMS, backfill, shadow RAM
def warm(b, **k): return run(b, (M,), strap=0x84, sysflag=True, regs=LEFT, **k)
PLAIN = [(0x472, b'\x34\x12')]


def a20(b, al, kbc):
    m = run(b, (M,))
    m.a20, m.p92 = kbc, 2
    m.uc.reg_write(UC_X86_REG_AX, al)
    m.call('kbc_a20', max_insn=5_000_000)
    return m


def save(b):
    m = run(b, (M,))
    m.a20, m.p92, m.reset_req = False, 0, False
    m.call('cpu_reset_post', max_insn=2_000_000)
    return m


def move(b):                     # a program leaves protected mode by a port 92h reset with shutdown code 0Ah, then calls INT 15h AH=87h, which ends in cpu_reset with A20 open
    m = resume(b, p92=1)
    m.latch, m.reset_req, m.a20 = m.p92 & 1, False, True
    m.call('cpu_reset', max_insn=2_000_000)
    return m


def main():
    boards = sys.argv[1:] or sorted(p.parent.name for p in (ROOT / 'boards').glob('*/profile.inc') if re.search(r'^%define ATLAS_CHIPSET_BODY "src/chipset/scamp/', p.read_text(), re.M))
    if not boards:
        check('population: a board with the scamp body', False, 'none', cnr=True)
    for bd in boards:
        body, post = 'src/chipset/scamp/scamp.asm', 'src/core/post.asm'
        gone = lambda op: (r'^        %s\b[^\n]*\n' % op, '')
        jobs = dict(shipped=(), r1=(post, gone('CS_SIZE')), r2=(body, (r'^chipset_init:\n', 'chipset_init:\n        call scamp_size\n')),
                    r3=(body, (r'(SCAMP_BANK 0x08, 0x2000, )0x0400', r'\g<1>0x1000')), r4=(body, (r'^        call scamp_id\n        jne \.x\n        SCAMP_RD', '        SCAMP_RD')),
                    r5=(body, (r'^        pop word \[bx\]\n', '        pop ax\n')), r6=(post, gone('CS_QUIET')), r7=(post, gone('CS_EARLY')), r8=('src/core/m9b.asm', gone('CS_A20_PRE')),
                    r9=('src/core/at.asm', gone('CS_RESET_PRE')), r10=(body, (r'^        cmp al, 0x0F\n        jne \.pick\n', '        jmp .pick\n')),
                    r12=(body, (r'^        out 0xFB, al\n', '')),
                    r11=(body, (r'^        mov word \[di \+ 0x4000\], 0xA5CE\n', '')))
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
            for t7 in (0, 1) if L in p[0] or M in p[0] else (0,):
                m = run(s, p[0], t7=t7)
                nm = '%s: banks %s KB%s' % (bd, '+'.join(map(str, p[0])), ', Table 7 read the other way' if t7 else '')
                check('S1 %s give map %02X' % (nm, p[1]), good(m, p) and m.inits > 1 and m.resets > 1, say(m))
                check('S2 %s: 0588h and 058Ah-058Dh survive the sizing run' % nm, len(m.notes) == 2 and m.notes[0] == m.notes[1], say(m))
        m = run(s, (S, S), floating=True)
        check('S1 %s: an empty bank that gives back the last word on the bus is not taken for RAM' % bd, good(m, P[(S, S)]), say(m))
        m = run(s, (S, S), strap=0, bit7=0)
        check('S1 %s: RAMMAP bit 7 reads 0 at power-on (86Box, which has no lock; not the chip): the map is written back once, first of all, then as ever' % bd, good(m, P[(S, S)]) and m.wr[0] == (3, 0x80, 1), say(m))
        m = warm(s, ram=PLAIN)
        check('S3 %s: warm start after EMS and shadow were left on: off, no sizing, map unchanged' % bd, m.done and m.quiet and not m.sized and not m.maps and not m.stray and m.base == 639, say(m))
        m = warm(s)
        check('S3 %s: control, the same start without 40:72 sizes' % bd, good(m, P[(M,)]), say(m))
        m = resume(s)
        check('S4 %s: resume 0Ah reaches the program, chip not written, all RAM unchanged' % bd, m.done and m.same and not [w for w in m.wr if w[0] != 'locked'] and not m.sized, say(m))
        for v in (0xE1, 0xFF):
            m = run(s, (S, S), version=v)
            check('S5 %s: version %02Xh: no register written, POST completes on the power-on map' % (bd, v), m.done and not [w for w in m.wr if w[0] not in ('locked',)] and m.base == 511, say(m))
        m = run(s, (0, 0, L), strap=0x8A)
        check('S5 %s: strapped map 1010 is left alone' % bd, m.done and not m.maps and m.regs[3] == 0x8A and m.base == 639, say(m))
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
        m = run(B['r2'], (S, S)); check('RED R2 %s: sizing inside chipset_init runs on resumes' % bd, not good(m, two) and len(m.sized) > 1, say(m))
        m = run(B['r3'], (S,)); check('RED R3 %s: without the MA9 test a 512 KB bank is taken for a bigger one' % bd, not good(m, P[(S,)]) and m.regs[3] & 15 in (4, 8), say(m))
        m = run(B['r4'], (S, S), version=0xE1); check('RED R4 %s: without the part test another chip is programmed' % bd, bool(m.maps), say(m))
        m = run(B['r5'], (S, S)); check('RED R5 %s: notes not carried' % bd, len(m.notes) == 2 and m.notes[0] != m.notes[1], say(m))
        m = warm(B['r6'], ram=PLAIN); check('RED R6 %s: no CS_QUIET, EMS stays on through a warm start and hides RAM' % bd, not m.quiet and m.base != 639, say(m))
        m = move(B['r7']); check('RED R7 %s: no CS_EARLY, the latch blocks the 87h return' % bd, bool(m.hang), 'latch=%d hang=%s' % (m.latch, m.hang))
        m = a20(B['r8'], 0, True); check('RED R8 %s: no CS_A20_PRE, A20 stays open' % bd, m.a20on(), '92h=%02X' % m.p92)
        m = run(B['r8'], (M,)); check('RED R8 %s: no CS_A20_PRE, POST ends with A20 open' % bd, m.done and m.a20on() and not good(m, P[(M,)]), say(m))
        m = save(B['r9']); check('RED R9 %s: no CS_RESET_PRE, the reset hangs' % bd, bool(m.hang), 'hang=%s' % m.hang)
        m = run(B['r11'], (S, S), floating=True); check('RED R11 %s: without the other word on the bus an empty bank looks fitted' % bd, not good(m, P[(S, S)]), say(m))
        m = run(B['r12'], (S, S)); check('RED R12 %s: without the unlock a locked chip is not recognised' % bd, not good(m, P[(S, S)]) and not m.maps, say(m))
        r = [run(B['r10'], (L, M), t7=t) for t in (0, 1)]
        check('RED R10 %s: without the A22/A23 check one reading of Table 7 takes a 1M part in bank 1 for a 4M part' % bd, any(m.regs[3] & 15 == 9 for m in r), ' / '.join(map(say, r)))
    print('PASS %d FAIL %d COULD-NOT-RUN %d' % (tally['PASS'], tally['FAIL'], tally['COULD-NOT-RUN']))
    sys.exit(1 if tally['FAIL'] else (2 if tally['COULD-NOT-RUN'] or not tally['PASS'] else 0))


if __name__ == '__main__':
    main()
