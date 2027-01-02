# SPDX-License-Identifier: MIT
"""The boards whose chipset is set by board straps (src/chipset/strapped), under Unicorn, each on a model of its data sheet's memory table.
python tests/test_strapped.py [board ...]   (default: every board whose profile names the strapped body)   Exit 0 all PASS, 1 any FAIL, 2 could not run.
Evidence label U: a model, not iron. Model and firmware come from the same books, so this cannot show that a book is right.

THE MODEL: the straps give the memory, by the tables cited in STRAPS; an address without RAM reads FFh. The CPU starts at FFFFF0 and the ROM answers there only with
A20 open: a CPU reset with A20 closed stops the machine (INFERRED from the forced-low A20, src/chipset/strapped/ops.inc; no book says it). The RAM and registers
survive a CPU reset. NOT MODELLED: refresh, timing, parity, address wrap with A20 closed, the GC103's registers (only that nobody touches them).
tests/test_vl82c200.py uses the same model with port 92h added.

S1 cold start with every strap code: base and extended size, the POST line, A20 closed at the end   S2 no RAM: POST halts at F3h
S3 warm start: chipset_init does not run   S4 resume (CMOS 0Fh = 0Ah): the program is reached, all RAM unchanged   S5 cpu_reset_post with A20 closed
S6 the boards' images differ in the POST line and the balance bytes only. In every run: no chipset register port (CHIP) read or written.
RED (scratch copies): R1 a write to a chipset port; R2 no CS_RESET_PRE; R3 a RAM write before the resume; R4 another memory size taken for the right one."""
import sys, os, re, json, mmap, ctypes, shutil, tempfile, subprocess, pathlib, collections
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from harness import *

tally = collections.Counter()
TRAP, KB = 0x5000, 1024
CHIP = {0x22, 0x23, 0x92, 0x9F, 0x1EC, 0x1ED, 0x1EE, 0x1EF}      # register ports of these chipsets, of their peripheral chip and of port A: AT-standard code uses none
STRAPS = {   # board -> {strap code: (KB from 0, KB from 1 MB)}
    'cs8220-untested': {0: (256, 0), 1: (512, 0), 2: (640, 0), 3: (512, 512)},                                    # C&T Table 3, p. 39; code = SEL1, SEL0
    'gc10x-untested': {0: (256, 0), 1: (512, 0), 2: (640, 0), 3: (640, 384), 4: (512, 0), 5: (640, 0), 6: (640, 1408), 7: (640, 3456)},      # G-2 p. 9, 21; RSEL2-0
    'gc103-untested': {1: (512, 0), 2: (640, 384), 3: (640, 896), 4: (640, 1408), 5: (640, 1408), 6: (640, 3456)},   # Headland p. 6: 1-4 banks of 256K; 5, 6: 1, 2 banks of 1M.
                                                  # DERIVED: the book gives banks and "0-640K and 1 Meg and above" (p. 2), no table; the 384 KB is relocated (p. 7)
    'um82c230-untested': {0: (512, 0), 1: (640, 0), 2: (640, 384), 3: (640, 1408), 7: (640, 3456)},               # UMC p. 6-102; MS2-0. The split is DERIVED: 384 KB remapped (overview)
    'poach-untested': {0: (256, 0), 1: (512, 0), 2: (640, 0), 3: (512, 512), 4: (640, 384), 5: (640, 3456), 6: (640, 14336)},   # NOT from the book: the board decides (Intel p. 4-680, 4-681: up to 16 MB). Common AT layouts, to show that the size is measured
    'fe3400-untested': {0: (256, 0), 1: (512, 0), 2: (640, 0), 3: (512, 512), 4: (640, 384), 5: (640, 3456), 6: (640, 14336)},   # NOT from the sheets: the board decides (Faraday FE3000A p. 1: 256K and 1M RAM chips). Common AT layouts, to show that the size is measured
    'vlsi-100-untested': {0: (512, 0), 1: (640, 0), 2: (640, 384), 3: (640, 1408), 4: (640, 3456)},               # VLSI Figure 1, p. 4-55; RAMSEL2-0
}


def build(board, rel=None, *edits):
    """a scratch copy of the tree, one file edited (each edit matches exactly once), built with a symbol map: image, symbols"""
    d = pathlib.Path(tempfile.mkdtemp(prefix='strap-'))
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
        img = (out / cfg['output']).read_bytes()
        ev, od = (out / cfg['even_name']).read_bytes(), (out / cfg['odd_name']).read_bytes()
        assert len(img) == 65536 and len(ev) == len(od) == 32768 and img[0::2] == ev and img[1::2] == od, 'the pair does not re-form the image'  # screen-textonly: a ROM image's chip split, not a screen
        return img, syms
    finally:
        shutil.rmtree(d, ignore_errors=True)


def build_all(bd, jobs):
    B = {}
    with ThreadPoolExecutor(3) as ex:
        fut = {k: ex.submit(build, bd, *v) for k, v in jobs.items()}
        for k, f in fut.items():
            try:
                B[k] = f.result()
            except Exception as e:
                check('%s build %s' % (bd, k), False, str(e)[:300], cnr=True)
    return B if len(B) == len(jobs) else None


def check(name, ok, msg='', cnr=False):
    st = 'COULD-NOT-RUN' if cnr else ('PASS' if ok else 'FAIL')
    tally[st] += 1
    print(st, name, '|', msg, flush=True)


def finish():
    print('PASS %d FAIL %d COULD-NOT-RUN %d' % (tally['PASS'], tally['FAIL'], tally['COULD-NOT-RUN']))
    sys.exit(1 if tally['FAIL'] else (2 if tally['COULD-NOT-RUN'] or not tally['PASS'] else 0))


class Strapped(Machine):
    """size = (KB from 0, KB from 1 MB). p92 None: no port 92h (reads FFh, an open bus); else the VL82C202's port A"""
    def __init__(self, b, size, p92=None, code=0, sysflag=False, ram=()):
        img, syms = b
        c = cmos_default(); c[0x0F] = code
        self.p92, self.touched, self.w92, self.inits, self.vga, self.hang, self.r92 = p92, [], [], 0, 0, None, 0
        super().__init__(img, syms, c, ram_kb=1024)
        low, ext = size[0] * KB, size[1] * KB
        self.buf = mmap.mmap(-1, 0x100000 + max(ext, 0x10000))
        ptr = ctypes.addressof(ctypes.c_char.from_buffer(self.buf))
        self.uc.mem_unmap(0, 0xA0000)
        if low:
            self.uc.mem_map_ptr(0, low, UC_PROT_ALL, ptr)
        if low < 0xA0000:
            self.uc.mmio_map(low, 0xA0000 - low, lambda uc, a, size, ud: (1 << 8 * size) - 1, None, lambda *a: None, None)
        if ext:
            self.uc.mem_map_ptr(0x100000, ext, UC_PROT_ALL, ptr + 0x100000)
        if sysflag:
            self.kbc_status |= 4
        self.add_card(0x3D4)
        if 'mon_window' in syms: self.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')          # no timer in the model
        a = 0xF0000 + syms['chipset_init']
        self.uc.hook_add(UC_HOOK_CODE, self._ini, None, a, a)
        for a, v in ram:
            self.buf[a:a + len(v)] = v

    def _ini(self, *a): self.inits += 1
    def a20on(self): return self.a20 or bool((self.p92 or 0) & 2)

    def fake_vga(self):          # 512 bytes; its init says so at port E0h (nothing else in the model uses it)
        rom = bytearray(512)
        rom[0:9] = bytes([0x55, 0xAA, 1, 0x50, 0xE6, 0xE0, 0x58, 0xCB, 0])
        rom[511] = -sum(rom) & 255
        self.uc.mem_write(0xC0000, bytes(rom))

    def pulse(self, latch=False):                # a CPU reset is asked for; latch: SWRST was already high, so it does not rise
        if latch:
            self.hang = 'the reset line is already high'
        elif not self.a20on():
            self.hang = 'reset with A20 closed'
        else:
            self.reset_req = True
        self.uc.emu_stop()

    def _in(self, uc, port, size, ud):
        if port == 0x92 and self.p92 is not None:
            self.r92 += 1
            return self.p92
        if port in CHIP:
            self.touched.append('in %X' % port)
            return 0xFF
        return super()._in(uc, port, size, ud)

    def _out(self, uc, port, size, val, ud):
        val &= 255
        if port == 0x92 and self.p92 is not None:
            old, self.p92 = self.p92, val & 3
            self.w92.append((old, val))
            if val & 1 and not old & 1:
                self.pulse()
        elif port in CHIP:
            self.touched.append('out %X' % port)
        elif port == 0x64 and val == 0xFE:
            self.pulse(bool((self.p92 or 0) & 1))
        elif port == 0xE0:
            self.vga += 1
        else:
            super()._out(uc, port, size, val, ud)


def run(b, size, until=None, **k):
    m = Strapped(b, size, **k)
    before = bytes(m.buf)
    end = until or 0xF0000 + b[1]['post_setup_hook']
    cs, ip = m.boot(end, max_insn=200_000_000, max_resets=60)
    m.done = (cs << 4) + ip == end and not m.hang
    m.size = int.from_bytes(m.buf[0x413:0x415], 'little'), m.cmos[0x30] | m.cmos[0x31] << 8
    m.same = before == bytes(m.buf)
    m.text = re.sub(' +', ' ', bytes(m.uc.mem_read(0xB8000, 4000))[::2].decode('latin-1'))  # screen-textonly: POST report and notice texts only; no colour is asserted here
    return m


def say(m): return 'done=%s hang=%s post=%02X base=%d ext=%d vga=%d chipset_init=%d resets=%d a20=%d 92h=%s written=%s chipset ports=%s' % (
    m.done, m.hang, getattr(m, 'last_post', 0), *m.size, m.vga, m.inits, m.resets, m.a20on(), m.p92, m.w92[:4], m.touched[:4])


def cold(m, size): return m.done and m.size == (size[0] - 1, size[1]) and m.vga == 1 and m.inits >= 1 and not m.a20on() and not m.touched
def warmed(m, size): return m.done and m.size[0] == size[0] - 1 and m.vga == 1 and m.inits == 0 and m.resets == 1 and not m.a20on() and not m.touched


PLAIN = [(0x472, b'\x34\x12')]
BIG = (640, 384)
def resume(b, **k):
    pat = bytes((i * 7 + (i >> 8)) & 255 for i in range(0x90000 - 0x6000))
    return run(b, BIG, until=TRAP, code=0x0A, sysflag=True, ram=[(0x6000, pat), (0x467, TRAP.to_bytes(2, 'little') + b'\0\0'), (TRAP, b'\xEB\xFE')], **k)
def resumed(m): return m.done and m.same and m.resets == 1 and not m.touched and not m.w92


def save(b, **k):                # Setup's save resets the CPU with A20 closed, as POST left it
    m = run(b, BIG, **k)
    m.a20, m.reset_req = False, False
    m.call('cpu_reset_post', max_insn=5_000_000)
    return m


def boards_of(body):
    return sorted(p.parent.name for p in (ROOT / 'boards').glob('*/profile.inc') if re.search(r'^%%define ATLAS_CHIPSET_BODY "src/chipset/%s/' % body, p.read_text(), re.M))


def main():
    boards = sys.argv[1:] or boards_of('strapped')
    if not boards:
        check('population: a board with the strapped body', False, 'none', cnr=True)
    body, ops = 'src/chipset/strapped/strapped.asm', 'src/chipset/strapped/ops.inc'
    images, titled = {}, {}
    for bd in boards:
        if bd not in STRAPS:
            check('%s: a strap table for this board' % bd, False, 'none in STRAPS', cnr=True)
            continue
        B = build_all(bd, dict(shipped=(), one=('boards/%s/profile.inc' % bd, (r"^%define ATLAS_BOARD '[^']*'", "%define ATLAS_BOARD 'one title'")), r1=(body, (r'^chipset_init:\n', 'chipset_init:\n        mov dx, 0x1EF\n        mov al, 0x60\n        out dx, al\n')),
                               r2=('src/core/at.asm', (r'^        CS_RESET_PRE\b[^\n]*\n', '')),
                               r3=(ops, (r'^(%macro CS_EARLY 0\n)', r'\1        xor ax, ax\n        mov ds, ax\n        mov [0x7000], ax\n'))))
        if not B:
            continue
        s = B['shipped']; images[bd] = B['one']      # S6 compares the ROMs under one title: the report's title names the board (0.94), and names of different lengths move what follows
        titled[bd] = s
        name = re.search(r"^%define ATLAS_CHIPSET_NAME '([^']+)'", (ROOT / 'boards' / bd / 'profile.inc').read_text(), re.M).group(1)
        for st, size in STRAPS[bd].items():
            m = run(s, size)
            check('S1 %s: strapping %d gives %d KB base, %d KB extended, and the POST line' % (bd, st, *size), cold(m, size) and 'Chipset %s (untested), set by board straps' % name in m.text, say(m))
        m = run(s, (0, 0))
        check('S2 %s: no RAM: POST halts at F3h' % bd, not m.done and getattr(m, 'last_post', 0) == 0xF3 and not m.touched, say(m))
        for size in sorted({min(STRAPS[bd].values()), max(STRAPS[bd].values())}):
            m = run(s, size, sysflag=True, ram=PLAIN)
            check('S3 %s: warm start with %d + %d KB' % (bd, *size), warmed(m, size), say(m))
        m = resume(s)
        check('S4 %s: resume 0Ah reaches the program, all RAM unchanged' % bd, resumed(m), say(m))
        m = save(s)
        check('S5 %s: cpu_reset_post with A20 closed gives a clean reset' % bd, m.reset_req and not m.hang, say(m))

        m = run(B['r1'], BIG); check('RED R1 %s: a write to a chipset port is seen' % bd, not cold(m, BIG) and 'out 1EF' in m.touched, say(m))
        m = save(B['r2']); check('RED R2 %s: no CS_RESET_PRE, the reset does not come' % bd, m.hang == 'reset with A20 closed', say(m))
        m = resume(B['r3']); check('RED R3 %s: a RAM write before the resume is seen' % bd, not resumed(m) and m.done and not m.same, say(m))
        m = run(s, (512, 0)); check('RED R4 %s: another memory size is not taken for 640 + 384 KB' % bd, m.done and not cold(m, BIG), say(m))
    if len(images) > 1:
        import relcheck
        ref = sorted(images)[0]
        pads = {0, 1} | {p for p, _ in relcheck.LANE_PADS}
        for bd in sorted(images)[1:]:
            (a, sa), (b, sb) = images[ref], images[bd]
            at = sa['s_strap']
            line = {i for i in range(at, at + 80)}
            other = [i for i in range(65536) if a[i] != b[i] and i not in line | pads]
            check('S6 %s and %s: the same bytes but for the POST line and the balance bytes, under one title' % (ref, bd), at == sb['s_strap'] and not other and a != b, '%d other bytes differ: %s' % (len(other), ['%04X' % i for i in other[:8]]))
            (a, _), (b, _) = titled[ref], titled[bd]
            check('RED S6 %s and %s: with their own titles the compare sees a difference' % (ref, bd), any(a[i] != b[i] and i not in line | pads for i in range(65536)))
    finish()


if __name__ == '__main__':
    main()
