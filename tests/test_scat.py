# SPDX-License-Identifier: MIT
"""The SCAT chipset body (src/chipset/scat) under Unicorn, on a model of the 82C235's DRAM layouts written from its data book, not from an emulator.
python tests/test_scat.py [board ...]   (default: every board whose profile names the scat body)   Exit 0 all PASS, 1 any FAIL, 2 could not run.
Evidence label U: a model, not iron. No refresh, no timing, no parity; an empty bank reads FFh and drops writes (a bus that keeps its last value is not modelled).

THE MODEL (C&T 82C235 data book, revision 1.1): index 22h / data 23h (p. 63); 4Dh bits 3-0 = the bank layout (p. 74); a cell is the bank's address modulo the
fitted part's size, because small parts have no MA9 (512 KB bank) or no MA9 and MA8 (128 KB bank) pin (Table 1.5, p. 40); EMS pages 0-23 at 40000h-9FFFFh, page
registers 208h-20Ah (pp. 41, 42), on with 4Fh bits 7 and 6 (p. 76); 4Eh bit 5 sends 40000h-9FFFFh to the I/O channel (p. 75). Shadow RAM and write
protection are registers only: the ROM stays readable in the model whatever they say. The book does not say which 384 KB of bank 1 layout 0011 shows above 1 MB; the model takes
A0000h-FFFFFh of the linear map. A20 is open when the keyboard controller's gate OR port 92h bit 1 is set; the book says only that the two are "combined internally" (p. 38), so
one run takes AND instead. With A20 closed 100000h-10FFFFh shows 0-FFFFh; higher addresses do not wrap in the model. The registers keep their values through a CPU reset (NOT stated by the book; the INFO row shows the other case).

S1 every population: the layout chosen, base and extended size, one sizing run, the chip left with EMS, shadow and write protection off
S2 after the sizing run nothing writes 4Dh, though chipset_init runs again on POST's own resumes
S3 warm start (40:72 = 1234h): no sizing, 4Dh unchanged, also after a program left EMS, shadow RAM and write protection on, or 40000h-9FFFFh off: all off again;
   after a program opened A20 through port 92h (p. 78): closed again, addresses at 1 MB wrap, no A20 fault reported, bit 0 (CPU reset) never written as 1
   S4 resume (CMOS 0Fh = 0Ah): no sizing, 4Dh and all RAM unchanged
S5 another chip family in 40h bits 7-4, or no chip (FFh): no configuration register is written, 4Dh or any other, and none of 208h-20Ah and 92h
S6 no bank at all: POST halts at F3h (RAM-NO)
RED (planted in scratch copies): R1 no CS_SIZE; R2 sizing inside chipset_init (runs on resumes, a program's RAM is written); R3 the part-size test reduced to
neighbouring pages (every part looks big); R4 the family test removed;
R5 no CS_QUIET; R6 the EMS page registers left enabled; R7 chipset_init without the family test; R8 port 92h left alone."""
import sys, os, re, json, mmap, ctypes, shutil, tempfile, subprocess, pathlib, collections
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from harness import *

tally = collections.Counter()
TRAP = 0x5000
KB = 1024
LAYOUT = {1: (512,), 2: (512, 128), 3: (512, 512), 4: (512, 512), 5: (512,) * 3, 6: (512,) * 4, 8: (2048,), 9: (2048,) * 2, 10: (2048,) * 3, 11: (2048,) * 4}      # p. 74
# fitted banks -> layout, base KB (40:13), extended KB
POP = [((512,), 1, 511, 0), ((512, 128), 2, 639, 0), ((512, 512), 3, 639, 384), ((512,) * 3, 5, 639, 512), ((512,) * 4, 6, 639, 1024), ((2048,), 8, 639, 1024),
       ((2048,) * 2, 9, 639, 3072), ((2048,) * 3, 10, 639, 5120), ((2048,) * 4, 11, 639, 7168), ((2048, 512), 8, 639, 1024), ((512, 0, 512), 1, 511, 0),
       ((512, 512, 0, 512), 3, 639, 384)]
PAGE = 0x4000


def build(board, rel=None, edit=None):
    """a scratch copy of the tree, one file edited (exactly one match), built with a symbol map: image, symbols"""
    d = pathlib.Path(tempfile.mkdtemp(prefix='scat-'))
    try:
        for s in ('src', 'boards', 'tools'):
            shutil.copytree(ROOT / s, d / s, ignore=shutil.ignore_patterns('__pycache__'))
        if rel:
            t, n = re.subn(edit[0], edit[1], (d / rel).read_text(), flags=re.M)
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


class Scat(Machine):
    def __init__(self, b, fitted, version=1, cfg=0x11, code=0, sysflag=False, volatile=False, regs=(), pages=None, p92=0, gate='or'):
        self.p92, self.gate, self.w92, self.posts, self.a20 = p92, gate, [], [], False
        self.regs = {0x40: version, 0x48: 0xC0, 0x4D: cfg}
        self.regs.update(regs)
        self.idx, self.fitted, self.volatile = 0, fitted, volatile
        self.pages, self.pidx = [list(p) for p in pages or [(0, 0)] * 32], 0
        self.buf = [mmap.mmap(-1, max(k, 4) * KB) for k in fitted]
        self.ptr = [ctypes.addressof(ctypes.c_char.from_buffer(x)) for x in self.buf]
        self.map, self.w4d, self.wcfg, self.sized, self.inits = {}, [], [], [], 0
        c = cmos_default(); c[0x0F] = code
        img, syms = b
        super().__init__(img, syms, c, ram_kb=1024)
        self.uc.mem_unmap(0, 0xA0000)
        if sysflag:
            self.kbc_status |= 4
        self.add_card(0x3D4)
        if 'mon_window' in syms: self.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')          # no timer in the model
        for s, f in (('chipset_init', self._ini), ('scat_size', self._siz)):
            self.uc.hook_add(UC_HOOK_CODE, f, None, 0xF0000 + syms[s], 0xF0000 + syms[s])
        self.remap()

    def _ini(self, *a): self.inits += 1
    def _siz(self, *a): self.sized.append(self.resets)

    def a20on(self): return self.a20 or bool(self.p92 & 2) if self.gate == 'or' else self.a20 and bool(self.p92 & 2)

    def cell(self, a):          # local-bus address -> host pointer, 0 for an empty bank, or None when no bank of the layout covers it (the cycle goes to the I/O channel)
        base = 0
        for i, k in enumerate(LAYOUT.get(self.regs[0x4D] & 15, ())):
            if a < base + k * KB:
                real = self.fitted[i] if i < len(self.fitted) else 0
                return self.ptr[i] + (a - base) % (real * KB) if real else 0
            base += k * KB
        return None

    def remap(self):
        new = {}
        ems = self.regs.get(0x4F, 0) & 0x80
        for i in range(0xA0000 // PAGE):
            lo, hi = self.pages[i - 16] if i >= 16 else (0, 0)
            new[i * PAGE] = self.cell(((hi & 3) << 8 | lo) * PAGE if ems and hi & 0x80 else i * PAGE)
            if i >= 16 and self.regs.get(0x4E, 0) & 0x20:
                new[i * PAGE] = None
        cfg = self.regs[0x4D] & 15
        for a in range(0x100000, 0x800000, 0x10000):
            t = self.cell(a - 0x60000 if a < 0x160000 else 1 << 30) if cfg == 3 else None if cfg == 4 else self.cell(a)
            if t is not None:
                new[a] = t
        new.setdefault(0x100000, None)
        if not self.a20on():
            new[0x100000] = new[0]          # 0-FFFFh is one piece of bank 0: EMS windows start at 40000h
        for a in set(self.map) | set(new):
            n = PAGE if a < 0x100000 else 0x10000
            p = new.setdefault(a, 0) or 0          # 0: nothing answers there
            new[a] = p
            if self.map.get(a) == p:
                continue
            if a in self.map:
                self.uc.mem_unmap(a, n)
            if p:
                self.uc.mem_map_ptr(a, n, UC_PROT_ALL, p)
            else:          # not mem_map_ptr: Unicorn lets a write through to a read-only host buffer (seen 2026-12-23), and the empty bank became RAM
                self.uc.mem_map(a, n, UC_PROT_READ)
                self.uc.mem_write(a, b'\xFF' * n)
        self.map = new

    def reset(self):
        super().reset()
        if self.volatile and self.resets > 1:
            self.regs.update({0x4D: 0x11, 0x4F: 0})
            self.remap()

    def _in(self, uc, port, size, ud):
        if port == 0x92:
            return self.p92
        if port == 0x23:
            return self.regs.get(self.idx, 0xFF if self.regs[0x40] == 0xFF else 0)
        return super()._in(uc, port, size, ud)

    def _out(self, uc, port, size, val, ud):
        val &= 255
        was = self.a20on()
        if port == 0x92:
            self.w92.append(val)
            self.p92 = val
        elif port == 0x22:
            self.idx = val
        elif port == 0x23:
            self.wcfg.append((self.idx, val))
            if self.idx == 0x4D:
                self.w4d.append((val, self.resets))
            if self.idx != 0x40:
                self.regs[self.idx] = val
            if self.idx in (0x4D, 0x4E, 0x4F):
                self.remap()
        elif 0x208 <= port <= 0x20A and self.regs[0x40] & 0xF0:
            self.wcfg.append((port, val))
        elif 0x208 <= port <= 0x20A and self.regs.get(0x4F, 0) & 0x41 == 0x40:
            if port == 0x20A:
                self.pidx = val & 31
            else:
                self.pages[self.pidx][port - 0x208] = val
                self.remap()
        else:
            if port == 0x80:
                self.posts.append(val)
            super()._out(uc, port, size, val, ud)
        if self.a20on() != was:
            self.remap()


def run(b, fitted, until=None, ram=(), **k):
    m = Scat(b, fitted, **k)
    for a, v in ram:
        m.uc.mem_write(a, v)
    m.before = [bytes(x) for x in m.buf]
    end = until or 0xF0000 + b[1]['post_setup_hook']
    cs, ip = m.boot(end, max_insn=60_000_000, max_resets=16)
    m.done = (cs << 4) + ip == end
    m.same = m.before == [bytes(x) for x in m.buf]
    m.base = int.from_bytes(m.mem(0x413, 2), 'little')
    m.ext = m.cmos[0x30] | m.cmos[0x31] << 8
    m.quiet = m.regs.get(0x4F) == 0 and not any(m.regs.get(r) for r in (0x49, 0x4A, 0x4B, 0x4C, 0x4E)) and m.regs[0x48] == 0xC0 and not any(h & 0x80 for _, h in m.pages)
    m.uc.mem_write(0x7000, b'\x5A\xA5')
    m.wrap = m.mem(0x107000, 2) == b'\x5A\xA5'
    spots = [a + 0x800 for a in range(0x10000, 0xA0000, PAGE)]          # is 64 KB to 640 KB after POST one cell per address?
    m.real = False
    if m.done and m.base == 639:
        for i, a in enumerate(spots):
            try:
                m.uc.mem_write(a, bytes((i, ~i & 255)))
            except UcError:
                pass
        m.real = all(m.mem(a, 2) == bytes((i, ~i & 255)) for i, a in enumerate(spots))
    return m


def say(m): return 'done=%s post=%02X 4Dh=%02X writes=%s base=%d ext=%d sized=%s chipset_init=%d resets=%d quiet=%s same=%s real=%s a20=%d wrap=%s 92h=%02X writes=%s a20fault=%s' % (
    m.done, getattr(m, 'last_post', 0), m.regs[0x4D], ['%02X@%d' % w for w in m.w4d], m.base, m.ext, m.sized, m.inits, m.resets, m.quiet, m.same, m.real, m.a20on(), m.wrap, m.p92, m.w92, ['%02X' % p for p in m.posts if p in (0xFE, 0xE1, 0xE2)])


def good(m, layout, base, ext):
    return m.done and m.regs[0x4D] == 0x10 | layout and (m.base, m.ext) == (base, ext) and m.quiet and m.sized == [1]


def resume(b, **k):
    pat = bytes((i * 7 + (i >> 8)) & 255 for i in range(0x90000 - 0x6000))
    return run(b, (512, 512), until=TRAP, cfg=0x13, code=0x0A, sysflag=True, ram=[(0x6000, pat), (0x467, TRAP.to_bytes(2, 'little') + b'\0\0'), (TRAP, b'\xEB\xFE')], **k)


# what a program may leave on: every EMS window on one page of the memory above 640 KB, shadow RAM over the ROM area, write protected, no ROM select
LEFT = {0x48: 0x00, 0x49: 0xF0, 0x4A: 0x01, 0x4B: 0x0F, 0x4C: 0xFF, 0x4F: 0xC0}
def warm(b, regs=LEFT, ram=((0x472, b'\x34\x12'),), **k): return run(b, (512, 512), cfg=0x13, sysflag=True, regs=regs, pages=[(0x28, 0x80)] * 32, ram=ram, **k)
def shut(m): return not m.a20on() and m.wrap and not set(m.posts) & {0xFE, 0xE1, 0xE2} and not any(v & 1 for v in m.w92)          # FEh, E1h, E2h: A20-NO, A20-ST, A20-TO
def clean(m): return m.done and m.quiet and not m.sized and not m.w4d and m.base == 639 and m.real


def main():
    boards = sys.argv[1:] or sorted(p.parent.name for p in (ROOT / 'boards').glob('*/profile.inc') if re.search(r'^%define ATLAS_CHIPSET_BODY "src/chipset/scat/', p.read_text(), re.M))
    if not boards:
        check('population: a board with the scat body', False, 'none', cnr=True)
    for bd in boards:
        body = 'src/chipset/scat/scat.asm'
        jobs = dict(shipped=(), r1=('src/core/post.asm', (r'^        CS_SIZE\b[^\n]*\n', '')), r2=(body, (r'^chipset_init:\n', 'chipset_init:\n        call scat_size\n')),
                    r3=(body, (r'mov cx, 0x20$', 'mov cx, 1')), r4=(body, (r'^        jnz \.x\n', '')),
                    r5=('src/core/post.asm', (r'^        CS_QUIET\b[^\n]*\n', '')), r6=(body, (r'^        loop scat_quiet\.p\n', '')),
                    r7=(body, (r'^        jnz \.no\n', '')), r8=(body, (r'^        out 0x92, al\n', '')))
        with ThreadPoolExecutor(3) as ex:
            fut = {k: ex.submit(build, bd, *v) for k, v in jobs.items()}
            B = {}
            for k, f in fut.items():
                try:
                    B[k] = f.result()
                except Exception as e:
                    check('%s build %s' % (bd, k), False, str(e)[:300], cnr=True)
        if len(B) != len(jobs):
            continue
        s = B['shipped']
        for fit, lay, base, ext in POP:
            m = run(s, fit)
            check('S1 %s: banks %s KB give layout %d' % (bd, '+'.join(map(str, fit)), lay), good(m, lay, base, ext), say(m))
            check('S2 %s: banks %s KB: 4Dh written only by the sizing run, chipset_init ran again after a reset' % (bd, '+'.join(map(str, fit))),
                  bool(m.w4d) and all(r == 1 for _, r in m.w4d) and m.inits > 1 and m.resets > 1, say(m))
        m = run(s, (512, 512), cfg=0x13, sysflag=True, ram=[(0x472, b'\x34\x12')])
        check('S3 %s: warm start, no sizing, 4Dh unchanged' % bd, m.done and not m.sized and not m.w4d and m.base == 639, say(m))
        m = run(s, (512, 512), cfg=0x13, sysflag=True)
        check('S3 %s: control, the same start without 40:72 sizes' % bd, good(m, 3, 639, 384), say(m))
        m = warm(s)
        check('S3 %s: warm start after EMS, shadow RAM and write protection were left on: all off, no sizing' % bd, clean(m), say(m))
        m = warm(s, regs={**LEFT, 0x4F: 0xC1})
        check('S3 %s: the same with the EMS ports at 218h' % bd, clean(m), say(m))
        m = warm(s, regs={0x4E: 0x20})
        check('S3 %s: warm start after 40000h-9FFFFh was switched off: on again' % bd, clean(m), say(m))
        for p92 in (2, 3):          # 3: the program also reset the CPU that way; the chip keeps bit 0 (p. 78)
            m = warm(s, p92=p92)
            check('S3 %s: warm start after a program opened A20 through port 92h (%02Xh): closed again' % (bd, p92), clean(m) and shut(m), say(m))
        m = warm(s, regs={})
        check('S3 %s: control, port 92h not used: A20 closed, 92h not written' % bd, clean(m) and shut(m) and not m.w92, say(m))
        m = run(s, (512, 512), p92=2, gate='and')
        check('S3 %s: if the chip took A20 = 8042 AND 92h bit 1: 92h not written, A20 still opens and closes' % bd, good(m, 3, 639, 384) and shut(m) and not m.w92, say(m))
        m = warm(s, ram=())
        check('S3 %s: control, EMS and shadow RAM left on and no 40:72 sizes' % bd, good(m, 3, 639, 384), say(m))
        m = resume(s)
        check('S4 %s: resume 0Ah reaches the program, no sizing, 4Dh and all RAM unchanged' % bd, m.done and m.same and not m.w4d and not m.sized, say(m))
        m = resume(s, p92=2)
        check('S4 %s: the same with A20 open through port 92h: left open, 92h not written' % bd, m.done and m.same and m.a20on() and not m.w92, say(m))
        for v in (0x13, 0xFF):
            m = run(s, (512, 512), version=v, p92=2)
            check('S5 %s: 40h = %02Xh: no configuration register written, POST completes on the power-on layout' % (bd, v), m.done and not m.wcfg and not m.w92 and m.inits > 1 and m.base == 511, '%s wcfg=%s' % (say(m), m.wcfg[:4]))
            m = run(B['r7'], (512, 512), version=v)
            check('RED R7 %s: 40h = %02Xh: without its family test chipset_init programs another chip' % (bd, v), bool(m.wcfg) and not m.w4d, '%s wcfg=%s' % (say(m), m.wcfg[:4]))
        m = run(s, ())
        check('S6 %s: no RAM, POST halts at F3h' % bd, not m.done and getattr(m, 'last_post', 0) == 0xF3, say(m))
        m = run(B['r1'], (512, 512))
        check('RED R1 %s: no CS_SIZE, 1 MB is seen as 512 KB' % bd, not good(m, 3, 639, 384) and m.base == 511, say(m))
        m = run(B['r2'], (512, 512))
        check('RED R2 %s: sizing inside chipset_init runs on resumes' % bd, len(m.sized) > 1 and any(r > 1 for _, r in m.w4d), say(m))
        m = run(B['r3'], (512, 512))
        check('RED R3 %s: without the A19/A20 test 512 KB banks are taken for 2 MB banks' % bd, not good(m, 3, 639, 384) and m.regs[0x4D] & 8, say(m))
        m = run(B['r4'], (512, 512), version=0x13)
        check('RED R4 %s: without the family test another chip is programmed' % bd, bool(m.w4d), say(m))
        m = warm(B['r5'])
        check('RED R5 %s: no CS_QUIET, a warm start sees the wrong RAM' % bd, m.done and not m.quiet and not m.real, say(m))
        m = warm(B['r6'])
        check('RED R6 %s: EMS page registers left enabled' % bd, not clean(m), say(m))
        m = warm(B['r8'], p92=2)
        check('RED R8 %s: port 92h left alone, A20 stays open and POST reports it (E1h)' % bd, m.done and m.a20on() and not m.wrap and 0xE1 in m.posts, say(m))
        m = run(s, (512, 512), volatile=True)
        print('INFO %s: if a CPU reset put 4Dh back to its power-on value (the data book does not say):' % bd, say(m))
    print('PASS %d FAIL %d COULD-NOT-RUN %d' % (tally['PASS'], tally['FAIL'], tally['COULD-NOT-RUN']))
    sys.exit(1 if tally['FAIL'] else (2 if tally['COULD-NOT-RUN'] or not tally['PASS'] else 0))


if __name__ == '__main__':
    main()
