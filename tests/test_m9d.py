# SPDX-License-Identifier: MIT
"""M9d under Unicorn: the fixes for the first PB686 iron session (findings F1-F5, results/pb686-iron-2026-10-06/README.md) and the new boot-up floppy seek (N1).
Usage: python tests/test_m9d.py [-DBUG_...]   (a RED build must FAIL the named checks; see docs/M9d.md for the table)   M9D_BOARD=86box-neat for the NEAT image (default pb686).
Logic only: models of a parity-carrying RAM bank, an 8042, an RTC (CMOS registers), a 765 FDC and a 16550; no timing, not iron, not a real VGA BIOS."""
import sys, os, re, subprocess, tempfile, pathlib, datetime; sys.path.insert(0, 'tests')
from harness import *
from setupnav import SetupNav
from priv import P, PH, PRIV_PHYS, PRIV_KB
from screen import Screen, CLEAR, LOG, setup_any
defs = tuple(a for a in sys.argv[1:] if a.startswith('-D'))
board = os.environ.get('M9D_BOARD', 'pb686')
img, syms = build(defs, board=board)
ROOT = pathlib.Path(__file__).resolve().parent.parent
end = 0xF0000 + syms['post_setup_hook']
fin = 0xF0000 + syms['int19']
tally = {'PASS': 0, 'FAIL': 0}
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', msg)
def asm(src, org=0x5000):
    d = tempfile.mkdtemp()
    p = pathlib.Path(d) / 's.asm'; p.write_text(f'bits 16\ncpu 286\norg {org:#x}\n' + src)
    subprocess.run([NASM, '-f', 'bin', '-o', d + '/s.bin', str(p)], check=True)
    return (pathlib.Path(d) / 's.bin').read_bytes()
def rd(m, a, n=2): return int.from_bytes(m.mem(a, n), 'little')
def wr(m, a, v, n=2): m.uc.mem_write(a, int(v).to_bytes(n, 'little'))
def R(m, r): return m.uc.reg_read(r)
def screen(m): return Screen.read(m)      # (char, attr) cells, tests/screen.py

# a poison pattern with no zero byte: a location still holding it was never written (parity-invalid RAM)
POISON = bytes(((a * 7) % 251) + 1 for a in range(0x100000 + 0x400000))
# rc1: a second pattern that differs from POISON at every address (the offset 100 is not 0 mod 251). A byte POST wrote with a non-zero value
# (stack, saved vectors) can equal the poison at its own address by chance, so the same ROM moved by 3 bytes can fail a single-pattern count.
# A byte that was NEVER written holds the poison of whichever pattern the run used, so it is unwritten only if it still holds the poison in BOTH runs.
POISON_ALT = bytes(((a * 7 + 100) % 251) + 1 for a in range(0x100000 + 0x400000))

class M9(Machine):
    """A20 by aliasing (as test_m9a), the 8042 system flag kept across resets, port 61h with an I/O channel check latch, and RAM whose parity is invalid until written
    (poison): a read of an unwritten extended location latches IOCHK (61h bit 6) when the check is enabled, and is FATAL when NMI is also unmasked (what halted HIMEM on iron)."""
    def __init__(self, *a, ram_kb=3072, sysflag=False, poison=False, **k):
        self.pw, self.p61w, self.latch, self.nmi_masked = [], 0, False, True
        self.events = []                 # (addr, nmi masked, IOCHK enabled) for every read of an unwritten extended location
        self.imr = {0x21: 0xFF, 0xA1: 0xFF}
        self.ext_end = 0
        super().__init__(*a, ram_kb=ram_kb, **k)
        if sysflag: self.kbc_status |= 4
        if ram_kb > 1024:
            self.ext_end = 0x100000 + (ram_kb - 1024) * 1024
            self.uc.hook_add(UC_HOOK_MEM_READ, self._alias, None, 0x100000, 0x10FFEF)
        if poison:
            self.uc.mem_write(0, POISON[:0xA0000])
            if ram_kb > 1024:
                top = self.ext_end
                self.uc.mem_write(0x100000, POISON[0x100000:top])
                self.uc.hook_add(UC_HOOK_MEM_READ, self._par, None, 0x100000, top - 1)
    def _alias(self, uc, access, addr, size, value, ud):
        if not self.a20:
            uc.mem_write(addr, bytes(uc.mem_read(addr - 0x100000, size)))
    def _par(self, uc, access, addr, size, value, ud):
        if bytes(uc.mem_read(addr, size)) == POISON[addr:addr + size]:
            self.events.append((addr, self.nmi_masked, bool(self.p61w & 8)))
            if not self.p61w & 8: self.latch = True
    def _in(self, uc, port, size, ud):
        if port == 0x61: return (0x40 if self.latch else 0) | self.rfbit()   # D245 item 1 (the owner's AR-63): the refresh toggle inside hw_chk's loop (harness rfbit), as test_f1/test_m9e (D243 item 2)
        if port in self.imr: return self.imr[port]
        if port == 0x71 and (self.cidx & 0x7F) == 0x0C:
            v = self.cmos[0x0C]; self.cmos[0x0C] = 0; return v
        return super()._in(uc, port, size, ud)
    def _out(self, uc, port, size, val, ud):
        self.pw.append((port, val & 255))
        if port == 0x61:
            self.p61w = val & 255
            if val & 8: self.latch = False
        if port == 0x70: self.nmi_masked = bool(val & 0x80)
        if port in self.imr: self.imr[port] = val & 255
        super()._out(uc, port, size, val, ud)
    def w(self, ports):
        ports = (ports,) if isinstance(ports, int) else ports
        return [v for p, v in self.pw if p in ports]
    def fatal(self): return [e for e in self.events if not e[1] and e[2]]

def mk(cmos=None, **kw):
    m = M9(img, syms, cmos if cmos is not None else cmos_default(), **kw)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))        # the break-in window is M7's
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))   # run on through the end of POST to INT 19h
    m.snap = None                                                      # M9d2: the private block as it is just before POST zeroes its scratch (a code hook: Unicorn ignores a late 'until')
    a = 0xF0000 + syms['post_scratch_clear']
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: setattr(m, 'snap', bytes(uc.mem_read(PRIV_PHYS, 0x400))), None, a, a)
    return m
def post(until=fin, cmos=None, cards=(0x3D4,), **kw):
    m = mk(cmos, **kw)
    for c in cards: m.add_card(c)
    cs, ip = m.boot(until, max_insn=12_000_000, max_resets=6)
    m.at = (cs << 4) + ip
    return m
def post_alt(**kw):
    """The same POST run with the second poison pattern (the model reads the module global at run time)."""
    global POISON
    keep = POISON
    POISON = POISON_ALT
    try:
        return post(**kw)
    finally:
        POISON = keep
def count_both(c1, c2, a):
    """c1 / c2: the same range read after the run with POISON / POISON_ALT. Counts the bytes that still hold the poison in both runs."""
    p1 = POISON[a:a + len(c1)]; p2 = POISON_ALT[a:a + len(c1)]
    return sum(1 for x, y, u, v in zip(c1, c2, p1, p2) if x == u and y == v)
def unwritten_both(m1, m2, a, n):
    cnt = 0
    for off in range(0, n, 4096):
        k = min(4096, n - off)
        cnt += count_both(m1.mem(a + off, k), m2.mem(a + off, k), a + off)
    return cnt
def unwritten(m, a, n):
    cnt = 0
    for off in range(0, n, 4096):
        k = min(4096, n - off)
        cur = m.mem(a + off, k); pz = POISON[a + off:a + off + k]
        cnt += k if cur == pz else sum(1 for x, y in zip(cur, pz) if x == y)
    return cnt

def go(m, n, until=None, ip=None, cs=0xF000, flags=2, max_insn=4_000_000, **regs):
    """INT n through the IVT with a fake frame; follows CPU resets (87h returns through a shutdown)."""
    uc = m.uc
    if ip is None:
        ip = m.stub          # M12: never a fixed F000:8000 (now ROM code); harness.free_stub
    if until is None:
        until = 0xF0000 + ip
    for r, v in (('ax', 0), ('bx', 0), ('cx', 0), ('dx', 0), ('si', 0), ('di', 0), ('bp', 0), ('es', 0), ('ds', 0x40)):
        regs.setdefault(r, v)
    for r, k in (('ax', UC_X86_REG_AX), ('bx', UC_X86_REG_BX), ('cx', UC_X86_REG_CX), ('dx', UC_X86_REG_DX), ('si', UC_X86_REG_SI),
                 ('di', UC_X86_REG_DI), ('bp', UC_X86_REG_BP), ('es', UC_X86_REG_ES), ('ds', UC_X86_REG_DS)):
        uc.reg_write(k, regs[r])
    uc.reg_write(UC_X86_REG_SS, 0x30); uc.reg_write(UC_X86_REG_SP, 0xFA)
    uc.mem_write(0x3FA, ip.to_bytes(2, 'little') + cs.to_bytes(2, 'little') + flags.to_bytes(2, 'little'))
    off, seg = rd(m, n * 4), rd(m, n * 4 + 2)
    uc.reg_write(UC_X86_REG_CS, seg)
    m.reset_req = False
    pc = (seg << 4) + off
    while True:
        uc.emu_start(pc, until, 0, max_insn)
        if m.reset_req:
            m.reset(); pc = 0xFFFF0; m.reset_req = False; continue
        break
    return {k: R(m, v) for k, v in (('ax', UC_X86_REG_AX), ('bx', UC_X86_REG_BX), ('cx', UC_X86_REG_CX), ('dx', UC_X86_REG_DX), ('fl', UC_X86_REG_EFLAGS))}

# ============================================================================== F1: RAM parity initialised at a cold POST
RAMKB = 3072                              # 1 MB + 2 MB of extended memory (the PB686 with the 2 MB RAMBANK)
m = post(poison=True, ram_kb=RAMKB)
ext = m.cmos[0x30] | m.cmos[0x31] << 8
def runs(m, a, n, minrun=8):
    cur = m.mem(a, n); best = c = 0
    for i in range(n):
        c = c + 1 if cur[i] == POISON[a + i] else 0
        best = max(best, c)
    return best
mA = post_alt(poison=True, ram_kb=RAMKB)
base_un = unwritten_both(m, mA, 0x500, 0xA0000 - 0x500)   # rc1: both patterns (a non-zero byte POST wrote can equal one pattern's poison by chance)
low_run = runs(m, 0, 0x500)                         # IVT/BDA hold non-zero values that can equal the poison by chance: look for runs, not single bytes
ext_un = unwritten(m, 0x100000, 0x200000)
check('F1a cold POST sizes 2048 KB extended memory and reaches INT 19h', m.at == fin and ext == 2048, f'at={m.at:X} ext={ext}')
check('F1b EVERY byte of the 2 MB of extended memory was written once (no byte still holds the power-on junk, i.e. no invalid parity left)', ext_un == 0, f'unwritten ext bytes: {ext_un}')
check('F1c EVERY byte of base memory is valid too: 0:0500 to 640 KB all written (zeros), and the IVT/BDA/stack below it has no unwritten run of 8 bytes', base_un == 0 and low_run < 8, f'unwritten above the BDA: {base_un}, longest unwritten run below: {low_run}')
check('F1d no read of an unwritten extended location happened with NMI unmasked and IOCHK enabled (the halt of the iron session); the probe\'s own reads were masked',
      not m.fatal() and m.nmi_masked is False, f'fatal={m.fatal()[:3]} probe reads (masked)={len(m.events)}')
txt = screen(m)
check('F1e the POST report says 2048 KB of extended memory (0.94: the line "Extended memory initialised" is for COM1 only)', txt.report('Extended memory') == '2048 KB', txt.report('Extended memory'))
# the HIMEM-shaped check, a different shape from the bitmap: INT 15h 87h reads every 64 KB chunk of extended memory (the BIOS checks the IOCHK latch after the move: AH=01)
def desc(limit, base, acc): return limit.to_bytes(2, 'little') + (base & 0xFFFF).to_bytes(2, 'little') + bytes([(base >> 16) & 255, acc, 0, 0])
bad = []
for chunk in range(32):
    t = bytes(16) + desc(0xFFFF, 0x100000 + chunk * 0x10000, 0x93) + desc(0xFFFF, 0x20000, 0x93) + bytes(16)
    m.uc.mem_write(0x9000, t + bytes(0x30 - len(t)))
    m.latch = False
    r = go(m, 0x15, ax=0x8700, cx=0x8000, si=0x9000)
    if r['ax'] >> 8 != 0 or r['fl'] & 1: bad.append((chunk, r['ax'] >> 8))
check('F1f INT 15h 87h moves all 32 chunks of the 2 MB out without an I/O channel check (AH=0, CF clear each time)', not bad, f'failing chunks (chunk, AH): {bad[:6]}')
# warm start: nothing is initialised again (memory content survives Ctrl-Alt-Del)
m.uc.mem_write(0x180000, b'KEEP' * 4); m.uc.mem_write(0x30000, b'BASE' * 4)
wr(m, 0x472, 0x1234); m.kbc_status |= 4; m.events.clear()
m.uc.mem_write(0xB8000, bytes(4000))
cs, ip = m.boot(fin, max_insn=12_000_000, max_resets=6)
warm_seen = m.snap[P['WARM_FLG']]                  # M9d2: the warm flag is POST scratch, zeroed just before INT 19h: read it just before
check('F1g warm POST (40:72 = 1234h, 8042 flag set): extended and base memory keep their contents, no "initialised" line, no probe',
      m.mem(0x180000, 16) == b'KEEP' * 4 and m.mem(0x30000, 16) == b'BASE' * 4 and screen(m).lacks(b'initialised') and warm_seen == 4, f'ext={m.mem(0x180000, 4)} base={m.mem(0x30000, 4)} warm={warm_seen}')
# a smaller bank and no extended memory at all
m1 = post(poison=True, ram_kb=2048)
check('F1h 1 MB of extended memory (ram_kb 2048): all of it written', unwritten(m1, 0x100000, 0x100000) == 0 and not m1.fatal(), f'unwritten={unwritten(m1, 0x100000, 0x100000)}')
m0 = post(poison=True, ram_kb=640)
m0A = post_alt(poison=True, ram_kb=640)
check('F1i no extended memory: POST completes, nothing to initialise, no "initialised" line, base valid', m0.at == fin and screen(m0).lacks(b'initialised') and unwritten_both(m0, m0A, 0x500, 0xA0000 - 0x500) == 0, f'at={m0.at:X} base_un={unwritten_both(m0, m0A, 0x500, 0xA0000 - 0x500)}')
# rc1 controls for the two-pattern count (synthetic buffers, so they say nothing about the ROM): it must still see a byte that was never written, and must not count a chance match
_a = 0x1000
_c1 = bytearray(POISON[_a:_a + 64]); _c2 = bytearray(POISON_ALT[_a:_a + 64])
for _i in range(64):
    if _i not in (10, 20): _c1[_i] = 0; _c2[_i] = 0
check('F1j RED the two-pattern count sees a byte that holds the poison in BOTH runs (a byte POST never wrote)', count_both(bytes(_c1), bytes(_c2), _a) == 2, f'counted={count_both(bytes(_c1), bytes(_c2), _a)} (2 planted)')
_c2b = bytearray(_c2); _c2b[10] = 0x55; _c2b[20] = 0x55
check('F1k a byte that equals the first pattern only (written non-zero, equal by chance) is not counted', count_both(bytes(_c1), bytes(_c2b), _a) == 0, f'counted={count_both(bytes(_c1), bytes(_c2b), _a)}')
_c1c = bytearray(_c1); _c1c[10] = 0x66; _c1c[20] = 0x66
check('F1l a byte that equals the second pattern only is not counted either', count_both(bytes(_c1c), bytes(_c2), _a) == 0, f'counted={count_both(bytes(_c1c), bytes(_c2), _a)}')

# ============================================================================== F2: the BDA (private scratch moved off the standard fields) + the IBM entry points
src = (ROOT / 'src/core/priv.inc').read_text()
# 2026-10-21 (D120): field sizes are DERIVED from the comment of each `NAME equ 0x..` line in priv.inc. Until then they came from a typed SIZES table that left out
# HD_UNIT (2), HD_ST (2), T46 (16) and HD_MOD0/HD_MOD1 (40), so a field planted inside HD_MOD0 (at C0h) was not seen as an overlap (MEASURED by the test review).
EQU_RE = re.compile(r'^([A-Z][A-Z0-9_]*)\s+equ\s+0x([0-9A-Fa-f]+)[ \t]*(?:;(.*))?$', re.M)
def field_sizes(text):
    """name -> (offset, size in bytes, group header or None), from the comment of each equ line:
    'two words' 4; an inclusive hex range starting at the field's own offset ('dword (10-13)', 'B0-D7:', 'word (56-57)') its length; 'two bytes' 2; 'dword' 4;
    'word' at the start of the comment or after a tag ('M14 (A22): word ...') 2; 'N bytes' N; else 1.
    A range that covers later fields is a group (G_CYL 14-1D: cyl, heads, spt, total lo, hi) only when those fields have no comment of their own and fill the range
    as consecutive words; anything else inside a range is an overlap."""
    rows = [(m.group(1), int(m.group(2), 16), (m.group(3) or '').strip()) for m in EQU_RE.finditer(text)]
    out = {}
    for name, off, c in rows:
        size = 1
        rng = next(((int(a, 16), int(b, 16)) for a, b in re.findall(r'\b([0-9A-F]{2,3})-([0-9A-F]{2,3})\b', c) if int(a, 16) == off), None)
        if re.search(r'(?i)\btwo words\b', c): size = 4
        elif rng and rng[1] >= rng[0]: size = rng[1] - rng[0] + 1
        elif re.search(r'(?i)\btwo bytes\b', c): size = 2
        elif re.search(r'(?i)\bdword\b', c): size = 4
        elif re.match(r'(?i)(?:[^:;]*\):\s*)?word\b', c): size = 2
        elif re.search(r'\b(\d+) bytes\b', c): size = int(re.search(r'\b(\d+) bytes\b', c).group(1))
        out[name] = [off, size, None, c]
    for name, (off, size, _, c) in list(out.items()):
        members = sorted((o, n) for n, (o, s, g, cc) in out.items() if n != name and off < o < off + size and not cc)
        if members and [o for o, n in members] == list(range(off + 2, off + size, 2)):
            for o, n in members: out[n][1], out[n][2] = 2, name
    return {n: (o, s, g) for n, (o, s, g, c) in out.items()}
def overlaps(fs, skip=('PRIV_', 'PS_', 'TRC_')):
    """pairs (a, b): field b starts inside field a (b is not a member of group a)"""
    f = {n: v for n, v in fs.items() if not n.startswith(skip)}
    return sorted((a, b) for a, (oa, sa, ga) in f.items() for b, (ob, sb, gb) in f.items() if a != b and oa <= ob < oa + sa and gb != a and not (oa == ob and a > b))
FS = field_sizes(src)
SIZES = {n: s for n, (o, s, g) in FS.items()}
SCRATCH = {'KB_POST', 'CHIP_F', 'OPT_CUR', 'OPT_NXT', 'WARM_FLG', 'SER_MIR', 'FPU_FLG', 'I13_FLG', 'MT_CUR', 'MT_LEFT', 'MT_WRD', 'MT_WIN', 'MT_I', 'MT_XT', 'MT_XL', 'MT_XB', 'CMOS_ST', 'HD_BO', 'HD_BW', 'HD_FLT', 'KBR_IF', 'MIR_DRP', 'OPT_WDC', 'OPT_SCS', 'OPT_END', 'KBC_STW', 'MT_ESC', 'RTC_PEND'}   # M15 KBR: KBR_IF, POST scratch word; M15 MIR: MIR_DRP, POST scratch byte; M15 OROMCLN: the scan state, three POST scratch words; M18 IS-17 (D210): KBC_STW, POST scratch word; M18 UX-08: MT_ESC, POST scratch byte; M18 D242: RTC_PEND, POST scratch byte
fields = sorted((v, k) for k, v in P.items() if not k.startswith(('PRIV_', 'PS_', 'TRC_')))
overl = overlaps(FS)
inside = [k for v, k in fields if not ((P['PS_LO'] <= v and v + SIZES.get(k, 1) - 1 <= P['PS_HI']) if k in SCRATCH else ((0x10 <= v and v + SIZES.get(k, 1) - 1 < 0x100) or (0x140 <= v and v + SIZES.get(k, 1) - 1 < 0x200)))]   # M14: runtime zone extended to 140-1FF
check('F2a priv.inc (M9d2): no two private fields overlap; runtime fields lie in 10h-FFh of the private block, POST scratch in 100h-13Fh; every field is in the block (none in the BDA: the block is above 40:13, nothing is addressed at 40:xx)',
      not overl and not inside and len(fields) > 30 and PRIV_PHYS >= 639 * 1024 and PRIV_PHYS + 0x400 <= 640 * 1024, f'overlaps={overl} outside={inside} fields={len(fields)} block={PRIV_PHYS:X}')
# M18 FD-13 (D177, D222), 2026-10-27: HD_ST has one byte per ATA unit 0-3 (150-153) in a build with the item (two at 3Eh with -DM18_NO_FD13); superseded value (M12-M18 FD-12): 'HD_ST': 2
_known = {'HD_UNIT': 2, 'HD_ST': 4, 'T41': 16, 'T46': 16, 'HD_MOD0': 40, 'HD_MOD1': 40, 'MT_FAIL': 24, 'FD_MST': 4, 'ZIP_TOT': 4, 'G_CYL': 10, 'G_TOTHI': 2}
check('F2a2 the derived sizes read the priv.inc comments as written (spot values, each from its own comment: HD_MOD0 "B0-D7", FD_MST "two words", T46 "90-9F", G_CYL "14-1D" a group of five words)',
      all(SIZES.get(k) == v for k, v in _known.items()) and FS['G_HDS'][2] == 'G_CYL', {k: SIZES.get(k) for k in _known})
# F2a REDs (D120): fields planted into a copy of priv.inc must be found as overlaps; the first is the mutant the old typed SIZES table missed
for _what, _line in (('inside HD_MOD0 (C0h), with a comment', 'XX_MUT    equ 0xC0              ; planted\n'),
                     ('inside HD_MOD0 (C0h), with no comment (must not pass as a group member)', 'XX_MUT    equ 0xC0\n'),
                     ('inside T46 (94h)', 'XX_MUT    equ 0x94              ; planted\n'),
                     ('inside ZIP_TOT (11h), the control the old table did catch', 'XX_MUT    equ 0x11              ; planted\n')):
    _ov = overlaps(field_sizes(src.replace('\nPS_LO ', '\n' + _line + 'PS_LO ', 1)))
    check('F2a RED a field planted ' + _what + ' is an overlap', any('XX_MUT' in p for p in _ov), _ov)
def vga_rom():
    # a fake video BIOS init: fills the standard BDA fields a VGA BIOS owns, AFTER POST zeroed the BDA and before the rest of POST runs
    code = asm("""
        db 0x55, 0xAA, 1
        push ds
        mov ax, 0x40
        mov ds, ax
        mov cx, 7
        mov si, 0xA1
.a:     mov byte [si], 0x5A
        inc si
        loop .a
        mov word [0xA8], 0x05C6
        mov word [0xAA], 0xC000
        mov cx, 8
        mov si, 0x98
.b:     mov byte [si], 0x77
        inc si
        loop .b
        mov word [0xCE], 0x4433
        mov cx, 16
        mov si, 0xF0
.c:     mov byte [si], 0x99
        inc si
        loop .c
        pop ds
        retf
""", org=0)
    rom = bytearray(512); rom[:len(code)] = code; rom[511] = (-sum(rom)) & 255
    return bytes(rom)
class MV(M9):
    def fake_vga(self): self.uc.mem_write(0xC0000, vga_rom())
mv = MV(img, syms, cmos_default(), ram_kb=RAMKB)
if 'mon_window' in syms: mv.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
mv.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
mv.add_card(0x3D4)
cs, ip = mv.boot(fin, max_insn=12_000_000, max_resets=6)
b = mv.mem(0x400, 0x100)
stdok = (b[0xA1:0xA8] == bytes([0x5A]) * 7 and b[0xA8:0xAC] == bytes([0xC6, 0x05, 0x00, 0xC0]) and b[0x98:0xA0] == bytes([0x77]) * 8 and b[0xCE:0xD0] == bytes([0x33, 0x44]) and b[0xF0:0x100] == bytes([0x99]) * 16)
check('F2b a video BIOS fills 40:A1-A7, 40:A8 (Save Pointer Table), 40:98-9F, 40:CE and the ICA 40:F0-FF during POST: after the WHOLE of POST (to INT 19h) every one of them is exactly as the video BIOS left it',
      (cs, ip) == (0xF000, syms['int19']) and stdok, f'A1-A7={b[0xA1:0xA8].hex()} A8={b[0xA8:0xAC].hex()} 98={b[0x98:0xA0].hex()} CE={b[0xCE:0xD0].hex()} F0={b[0xF0:0x100].hex()}')
# the same after the services ran: a hard disk read, the floppy, INT 1Ah, INT 15h, INT 11h/12h, INT 10h (ours, CGA)
for ax, dx in ((0x0201, 0x0080), (0x0800, 0x0080), (0x1500, 0x0000)): go(mv, 0x13, ax=ax, cx=1, dx=dx, bx=0x9000, es=0)
for n, ax in ((0x1A, 0x0000), (0x1A, 0x0200), (0x1A, 0x0400), (0x15, 0xC000), (0x15, 0x8800), (0x11, 0), (0x12, 0), (0x10, 0x0E41), (0x10, 0x0601), (0x16, 0x0100)): go(mv, n, ax=ax)
b = mv.mem(0x400, 0x100)
stdok = (b[0xA1:0xA8] == bytes([0x5A]) * 7 and b[0xA8:0xAC] == bytes([0xC6, 0x05, 0x00, 0xC0]) and b[0x98:0xA0] == bytes([0x77]) * 8 and b[0xCE:0xD0] == bytes([0x33, 0x44]) and b[0xF0:0x100] == bytes([0x99]) * 16)
check('F2c ...and still intact after INT 13h (read, params, type), INT 1Ah, INT 15h, INT 11h/12h, INT 10h (scroll, teletype) and INT 16h calls', stdok, f'A8={b[0xA8:0xAC].hex()} F0={b[0xF0:0x100].hex()} CE={b[0xCE:0xD0].hex()}')
check('F2d INT 12h and 40:13 are one number (M9d2: the sized 640 KB minus the 1 KB private block = PRIV_KB), 40:0E (EBDA segment) stays 0',
      go(mv, 0x12)['ax'] == rd(mv, 0x413) == PRIV_KB and rd(mv, 0x40E) == 0, f'12h={go(mv, 0x12)["ax"]} 40:13={rd(mv, 0x413)} 40:0E={rd(mv, 0x40E)}')
# the IBM entry points
ent = [(int(a, 16), h) for a, h in re.findall(r'ENTRY\s+0x([0-9A-F]+),\s+(\w+)', (ROOT / 'src/core/entries.asm').read_text())]
have = [(a, h) for a, h in ent if img[a] == 0xE9]
tgt_ok = all(((a + 3 + int.from_bytes(img[a + 1:a + 3], 'little')) & 0xFFFF) == syms[h] for a, h in have)
check('F2e entries.asm: every entry the build emitted is a near JMP to its handler; F000:F065 (VIDEO_IO, what a VGA BIOS chains to) is among them, as are 13h, 15h, 1Ah, 08h',
      tgt_ok and 0xF065 in [a for a, _ in have] and {0xEC59, 0xF859, 0xFE6E, 0xFEA5, 0xF841, 0xF84D} <= {a for a, _ in have}, f'emitted={[hex(a) for a, _ in have]} of {len(ent)} listed')
# the entry points work as interrupt handlers: PUSHF + CALL FAR F000:xxxx (how a video BIOS chains) returns with the right answer and a balanced stack
FC_AT = [0x5000]
def far_call(m, addr, **regs):
    prog = asm("""
        pushf
        call 0xF000:%#x
        mov [0x9100], ax
        mov [0x9102], bx
        mov [0x9104], sp
        nop
""" % addr, org=FC_AT[0])
    at = FC_AT[0]; FC_AT[0] += 0x100                  # a new address each time: Unicorn caches translated blocks
    m.uc.mem_write(at, prog)
    for r, v in (('ax', 0), ('bx', 0), ('cx', 0), ('dx', 0), ('si', 0), ('di', 0), ('bp', 0), ('es', 0), ('ds', 0)):
        m.uc.reg_write({'ax': UC_X86_REG_AX, 'bx': UC_X86_REG_BX, 'cx': UC_X86_REG_CX, 'dx': UC_X86_REG_DX, 'si': UC_X86_REG_SI, 'di': UC_X86_REG_DI, 'bp': UC_X86_REG_BP, 'es': UC_X86_REG_ES, 'ds': UC_X86_REG_DS}[r], regs.get(r, v))
    m.uc.reg_write(UC_X86_REG_SS, 0x30); m.uc.reg_write(UC_X86_REG_SP, 0x100); m.uc.reg_write(UC_X86_REG_CS, 0)
    m.uc.reg_write(UC_X86_REG_EFLAGS, 2)
    m.uc.mem_write(0x9100, bytes(8))
    try: m.uc.emu_start(at, at + len(prog), 0, 100_000)
    except UcError as e: return None
    return rd(m, 0x9100), rd(m, 0x9102), rd(m, 0x9104)
mc = post(ram_kb=RAMKB)
r12 = far_call(mc, 0xF841); r11 = far_call(mc, 0xF84D); r10 = far_call(mc, 0xF065, ax=0x0F00); r1a = far_call(mc, 0xFE6E, ax=0x0000)
check('F2f CALL FAR F000:F841 (INT 12h) returns PRIV_KB, F84D (INT 11h) the equipment word, F065 (INT 10h AH=0Fh) the video mode 3 in AL, FE6E (INT 1Ah AH=0) CF/ticks: stack balanced (SP 100h)',
      r12 is not None and r12[0] == PRIV_KB and r11 is not None and r11[0] == rd(mc, 0x410) and r10 is not None and r10[0] & 0xFF == 3 and r1a is not None and r12[2] == 0x100 and r10[2] == 0x100,
      f'12h={r12} 11h={r11} 10h={r10} 1Ah={r1a}')

# ============================================================================== F3: the DOS clock (ticks from the RTC at POST, INT 1Ah AH=03h/05h, day of week)
def bcd(n): return (n // 10) << 4 | n % 10
def cmos_rtc(h, mi, s, y=2026, mo=10, d=6, dow=3, b=0x02, binary=False, hour_raw=None):
    c = cmos_default(); c[0x0B] = b; c[0x0A] = 0x26
    f = (lambda v: v) if binary else bcd
    c[0x00], c[0x02], c[0x04] = f(s), f(mi), f(h) if hour_raw is None else hour_raw
    c[0x06], c[0x07], c[0x08], c[0x09], c[0x32] = dow, f(d), f(mo), f(y % 100), bcd(y // 100)
    return c
def ticks(m): return rd(m, 0x46C, 4) - m.nticks      # D239 item 3 (a timing pin): less exactly the ticks the harness IRQ 0 model added in hw_chk's tick check (tests/harness.py)
def want(h, mi, s): return ((h * 3600 + mi * 60 + s) * 19663) // 1080
for (h, mi, s) in ((15, 59, 54), (0, 0, 0), (23, 59, 59), (12, 0, 17), (6, 30, 0)):
    m = post(until=end, cmos=cmos_rtc(h, mi, s), ram_kb=640)
    check(f'F3a POST sets the BDA tick count from the RTC time {h:02}:{mi:02}:{s:02} (BCD, 24 h): {want(h, mi, s)}, midnight flag clear', ticks(m) == want(h, mi, s) and rd(m, 0x470, 1) == 0, f'ticks={ticks(m)} want={want(h, mi, s)}')
m = post(until=end, cmos=cmos_rtc(15, 4, 5, b=0x04, binary=True, hour_raw=0x80 | 3), ram_kb=640)
check('F3b RTC in binary + 12 h mode (03:04:05 PM): ticks for 15:04:05', ticks(m) == want(15, 4, 5), f'ticks={ticks(m)} want={want(15, 4, 5)}')
c = cmos_rtc(1, 1, 1)
for r in (0, 2, 4): c[r] = 0xFF
m = post(until=end, cmos=c, ram_kb=640)
check('F3c an RTC that reads FFh (unset): POST completes, ticks start at midnight', m.at == end and ticks(m) == 0, f'at={m.at:X} ticks={ticks(m)}')
md = post(until=end, cmos=cmos_rtc(15, 59, 54), ram_kb=640)
r = go(md, 0x1A, ax=0x0000)
check('F3d INT 1Ah AH=00h hands DOS that tick count (CX:DX) and clears the midnight flag', (r['cx'] << 16 | r['dx']) == want(15, 59, 54) + md.nticks and not r['fl'] & 1, f"cx:dx={r['cx']:04X}:{r['dx']:04X}")
# INT 1Ah AH=03h (set time) and 05h (set date)
def int1a(c, ax, cx, dx):
    m = post(until=end, cmos=c, ram_kb=640)
    m.cmos_writes.clear()
    r = go(m, 0x1A, ax=ax, cx=cx, dx=dx)
    return m, r
m, r = int1a(cmos_rtc(1, 2, 3), 0x0300, 0x1234, 0x5601)
w = m.cmos_writes
check('F3e INT 1Ah AH=03h writes 12:34:56 and DST (BCD, 24 h): regs 04h/02h/00h, status B bit 0 = DST, SET (bit 7) released, CF clear',
      not r['fl'] & 1 and m.cmos[4] == 0x12 and m.cmos[2] == 0x34 and m.cmos[0] == 0x56 and m.cmos[0x0B] == 0x03, f"fl={r['fl']:X} regs={m.cmos[4]:02X} {m.cmos[2]:02X} {m.cmos[0]:02X} B={m.cmos[0x0B]:02X}")
check('F3f ...SET (status B bit 7) is raised BEFORE the first time register write and dropped after the last (the RTC update cycle is held)',
      w and w[0] == (0x0B, 0x82) and w[-1][0] == 0x0B and not w[-1][1] & 0x80 and [i for i, (rg, v) in enumerate(w) if rg in (0, 2, 4)] and max(i for i, (rg, v) in enumerate(w) if rg in (0, 2, 4)) < len(w) - 1, str(w))
m, r = int1a(cmos_rtc(1, 2, 3, b=0x06, binary=True), 0x0300, 0x1234, 0x5600)
check('F3g binary mode (DM=1): the BCD time 12:34:56 is stored as 12/34/56 binary', m.cmos[4] == 12 and m.cmos[2] == 34 and m.cmos[0] == 56 and m.cmos[0x0B] & 0x80 == 0, f'{m.cmos[4]} {m.cmos[2]} {m.cmos[0]}')
m, r = int1a(cmos_rtc(1, 2, 3, b=0x00), 0x0300, 0x1534, 0x5600)
check('F3h 12-hour mode: 15:34:56 is stored as 03:34 PM (hour 83h in BCD)', m.cmos[4] == 0x83 and m.cmos[2] == 0x34 and m.cmos[0] == 0x56, f'{m.cmos[4]:02X}')
for name, cx, dx in (('hour 24', 0x2400, 0x0000), ('minute 60', 0x1260, 0x0000), ('second 60', 0x1200, 0x6000), ('digit A in BCD', 0x1A00, 0x0000)):
    m, r = int1a(cmos_rtc(1, 2, 3), 0x0300, cx, dx)
    check(f'F3i bad time ({name}): CF set, the RTC is not touched', r['fl'] & 1 and not [x for x in m.cmos_writes if x[0] in (0, 2, 4)] and m.cmos[4] == 1, f"fl={r['fl']:X} writes={m.cmos_writes}")
def dow_ref(y, mo, d): return datetime.date(y, mo, d).isoweekday() % 7 + 1
m, r = int1a(cmos_rtc(1, 2, 3, dow=7), 0x0500, 0x2026, 0x1006)
check('F3j INT 1Ah AH=05h writes the date 2026-10-06: regs 09h/08h/07h = 26/10/06, century 32h = 20, and the day of week (06h) = Tuesday (3), SET released',
      not r['fl'] & 1 and (m.cmos[9], m.cmos[8], m.cmos[7], m.cmos[0x32], m.cmos[6]) == (0x26, 0x10, 0x06, 0x20, 3) and not m.cmos[0x0B] & 0x80, f"{m.cmos[9]:02X} {m.cmos[8]:02X} {m.cmos[7]:02X} {m.cmos[0x32]:02X} dow={m.cmos[6]}")
bad = []
F3K_DATES = ((2000, 2, 29), (1999, 12, 31), (2024, 3, 1), (2001, 1, 1), (1980, 1, 1), (2038, 1, 19), (2099, 12, 31), (2100, 3, 1), (2026, 2, 28), (2025, 7, 4), (2020, 1, 31))
for (y, mo, d) in F3K_DATES:          # 2026-10-21 (D120): the `y // 100 > 21` skip never fired (no date past 2199) and is gone; the count below is len(), not a typed 10
    m, r = int1a(cmos_rtc(1, 2, 3, dow=7), 0x0500, bcd(y // 100) << 8 | bcd(y % 100), bcd(mo) << 8 | bcd(d))
    if m.cmos[6] != dow_ref(y, mo, d): bad.append((y, mo, d, m.cmos[6], dow_ref(y, mo, d)))
check(f'F3k the day of week computed for {len(F3K_DATES)} dates (leap day, year ends, 1980, 2038, 2099, 2100) equals Python\'s calendar', not bad, str(bad))
m, r = int1a(cmos_rtc(1, 2, 3), 0x0500, 0x2026, 0x1332)
check('F3l bad date (month 13): CF set, nothing written', r['fl'] & 1 and not [x for x in m.cmos_writes if x[0] in (6, 7, 8, 9, 0x32)], f"fl={r['fl']:X}")
m = post(until=end, cmos=cmos_rtc(1, 2, 3, dow=0x51), ram_kb=640)
check('F3m POST corrects a wrong CMOS day of week (06h was 51h) to 3 for 2026-10-06; a right one is left alone (no write to 06h)', m.cmos[6] == 3 and (6, 3) in m.cmos_writes, f'06h={m.cmos[6]:02X}')
m = post(until=end, cmos=cmos_rtc(1, 2, 3, dow=3), ram_kb=640)
check('F3n ...and a correct day of week is not rewritten', not [x for x in m.cmos_writes if x[0] == 6], str([x for x in m.cmos_writes if x[0] == 6]))
m, r = int1a(cmos_rtc(1, 2, 3), 0x0600, 0, 0)
go(m, 0x1A, ax=0x0700)                # the call above set an alarm already: a second one would be CF=1
r = go(m, 0x1A, ax=0x0600, cx=0x0405, dx=0x0600)
on = (r['fl'] & 1, m.cmos[5], m.cmos[3], m.cmos[1], m.cmos[0x0B] & 0x20)
r = go(m, 0x1A, ax=0x0700)
check('F3o INT 1Ah AH=06h sets the alarm (regs 05h/03h/01h, AIE) and 07h clears AIE, both CF=0 (v0.95; until then documented CF=1 stubs)',
      on == (0, 4, 5, 6, 0x20) and not r['fl'] & 1 and not m.cmos[0x0B] & 0x20, f'{on} B={m.cmos[0x0B]:02X}')
# M19 (AR-110 item 2, D301, 2026-11-03): INT 1Ah AH=04h hands back a century byte that is not packed BCD as 20h, as it already did for 00h and FFh.
# The population is every value of CMOS 32h; the B-c9 iron row (2026-11-03) saw 2Ah handed back unchanged.
def cent_want(v): return v if v and v >> 4 <= 9 and v & 15 <= 9 else 0x20
mc = post(until=end, cmos=cmos_rtc(1, 2, 3), ram_kb=640)
got = {}
for v in range(256):
    mc.cmos[0x32] = v
    got[v] = go(mc, 0x1A, ax=0x0400)['cx'] >> 8
bcd_vals = [v for v in range(256) if cent_want(v) == v]
non_bcd = [v for v in range(256) if v not in bcd_vals and v not in (0x00, 0xFF)]
check(f'F3p INT 1Ah AH=04h returns each of the {len(bcd_vals)} packed-BCD centuries 01h-99h unchanged in CH',
      bcd_vals and all(got[v] == v for v in bcd_vals), str([f'{v:02X}->{got[v]:02X}' for v in bcd_vals if got[v] != v][:12]))
check('F3q ...and 20h for 00h and FFh', got[0x00] == 0x20 and got[0xFF] == 0x20, f'{got[0x00]:02X} {got[0xFF]:02X}')
check(f'F3r ...and 20h for each of the {len(non_bcd)} other bytes that are not packed BCD (2Ah, 1Fh, A0h ...)',
      non_bcd and all(got[v] == 0x20 for v in non_bcd), str([f'{v:02X}->{got[v]:02X}' for v in non_bcd if got[v] != 0x20][:12]))

# ============================================================================== F5: INT 11h initial video, monitor help, Setup layout
def vga_bios_rom():
    code = asm("""
        db 0x55, 0xAA, 1
        xor ax, ax
        mov es, ax
        mov word [es:0x40], 0x20
        mov word [es:0x42], 0xC000
        retf
        times 0x20 - ($ - $$) db 0x90
        iret
""", org=0)
    rom = bytearray(512); rom[:len(code)] = code; rom[511] = (-sum(rom)) & 255
    return bytes(rom)
class MR(M9):
    def fake_vga(self): self.uc.mem_write(0xC0000, vga_bios_rom())
mr = MR(img, syms, cmos_default(), ram_kb=640)
if 'mon_window' in syms: mr.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
mr.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
mr.boot(fin, max_insn=12_000_000)
eq = rd(mr, 0x410)
check('F5a INT 11h with a video option ROM (EGA/VGA) owning INT 10h: initial-video bits 5-4 = 00 (IBM convention), not the CMOS "colour 80x25" guess', (eq >> 4 & 3) == 0 and go(mr, 0x11)['ax'] == eq, f'11h={eq:04X}')
mcga = post(until=end, cards=(0x3D4,), ram_kb=640); mmda = post(until=end, cards=(0x3B4,), ram_kb=640)
check('F5b built-in CGA keeps 10, built-in MDA 11 (unchanged since M9b)', (rd(mcga, 0x410) >> 4 & 3) == 2 and (rd(mmda, 0x410) >> 4 & 3) == 3, f'cga={rd(mcga, 0x410):04X} mda={rd(mmda, 0x410):04X}')

# monitor help: a 16550 model (as test_m7) on COM1
class Uart:
    def __init__(self, base): self.base, self.rx, self.tx, self.r, self.dll, self.dlm, self.fcr = base, [], bytearray(), {1: 0, 2: 0, 3: 0, 4: 0, 7: 0}, 0, 0, 0
class MU(M9):
    def __init__(self, *a, uart=None, **k):
        self.u, self.polls = uart, 0
        super().__init__(*a, **k)
    def _in(self, uc, port, size, ud):
        u = self.u
        if u and u.base <= port < u.base + 8:
            r = port - u.base
            if r == 0: return u.dll if u.r[3] & 0x80 else (u.rx.pop(0) if u.rx else 0)
            if r == 1: return u.dlm if u.r[3] & 0x80 else u.r[1]
            if r == 2: return 0xC1 if u.fcr & 1 else 0x01
            if r == 5:
                if not u.rx:
                    self.polls += 1
                    if self.polls % 40 == 0:
                        t = rd(self, 0x46C); wr(self, 0x46C, (t + 1) & 0xFFFF)
                return 0x60 | (1 if u.rx else 0)
            if r == 6: return 0xB0
            return u.r.get(r, 0)
        return super()._in(uc, port, size, ud)
    def _out(self, uc, port, size, val, ud):
        u = self.u
        if u and u.base <= port < u.base + 8:
            r = port - u.base; val &= 255
            if r == 0:
                if u.r[3] & 0x80: u.dll = val
                else: u.tx.append(val)
            elif r == 1 and u.r[3] & 0x80: u.dlm = val
            elif r == 2: u.fcr = val
            elif r in u.r: u.r[r] = val
            return
        super()._out(uc, port, size, val, ud)
mimg, msyms = build(defs + ('-DATLAS_MONITOR',), board=board)      # 0.96: the monitor is a build option; F5c-F5f use it, the other rows the shipped form
def monitor(rx):
    u = Uart(0x3F8)
    m = MU(mimg, msyms, cmos_default(), ram_kb=640, uart=u)
    m.uc.mem_write(0xF0000 + msyms['post_setup_hook'], bytes([0xC3]))
    m.add_card(0x3D4)
    m.boot(0xF0000 + msyms['post_setup_hook'])
    u.tx.clear(); u.rx[:] = list(rx); m.polls = 0
    try: m.call('mon_window', max_insn=8_000_000)
    except UcError: pass
    return bytes(u.tx).decode('latin1')
cmds = []
a = msyms['mon_cmds']
while mimg[a] != 0:
    n = a
    while mimg[n] != 0: n += 1
    cmds.append(mimg[a:n].decode()); a = n + 3
t = monitor(b'ATLAS!' + b'help\r' + b'boot\r')
lines = [l for l in t.replace('\r', '').split('\n')]
hl = [l for l in lines if l and not l.startswith('Atlas monitor') and not l.startswith('Serial monitor') and not l.startswith('>')]
words = set(re.findall(r'[a-z?]+', ' '.join(hl[:20])))
missing = [c for c in cmds if c not in words and not any(c in l.split() for l in hl)]
check('F5c monitor "help" prints one line per command and every command of the live command table is named in it', not missing and len([l for l in hl if len(l) > 12]) >= 14 and max(len(l) for l in hl) <= 79, f'commands={cmds} missing={missing} lines={len(hl)} longest={max(len(l) for l in hl)}')
t = monitor(b'ATLAS!' + b'!help\r' + b'boot\r')                          # the iron session: the tail of a repeated handshake in front of the first command
check('F5d "!help" (a leftover handshake "!" in front of the first command, as on iron) is still help, not "? (help)"', 'db seg:off' in t and '? (help)' not in t, t[-200:].replace('\r\n', ' | '))
t = monitor(b'ATLAS!' + b'ATLAS!help\r' + b'boot\r')
check('F5e "ATLAS!help" (a whole second handshake in front) is help too', 'db seg:off' in t and '? (help)' not in t, '')
t = monitor(b'ATLAS!' + b'LOAD\r' + b'boot\r')
check('F5f a command that starts with a handshake letter ("LOAD" upper case) is NOT eaten by the strip', 'ERR' in t or 'usage' in t, t[-120:].replace('\r\n', ' | '))

# Setup: no label runs into its value column, colour and mono; the new Floppy seek field
import test_setup as TS
def rows(mono, keys):
    c = cmos_default(); c[0x39] = 2; fix_sums(c)
    m = TS.setup_machine(img, syms, c, keys)
    if mono: m.uc.mem_write(0x449, bytes([7]))
    m.call('setup_main')
    base = 0xB0000 if mono else 0xB8000
    return Screen.read(m, base).rows_text(setup_any(mono))      # characters AND attribute (Setup's own attributes, from setup.asm)
NAV = SetupNav(board); FSK = NAV.row('Floppy step test at cold boot')
bad = []
for mono in (False, True):
    for page, name in enumerate(NAV.pages):
        rs = rows(mono, [TS.TAB] * page)
        for r in sorted({r for _, r in NAV.labels(page)}):
            row = rs[r]
            if name != 'Exit' and not (row[35:38] == '   ' and row[38] != ' ' and row[4:35].strip()): bad.append((mono, page, r, row[:60]))
            if name == 'Exit' and not row[4:76].strip(): bad.append((mono, page, r, row[:60]))
check('F5g Setup: on every row of every page (colour and mono) the label ends before column 35 and the value starts at column 38 (a long label used to touch it)', not bad, str(bad[:4]))
sys.path.insert(0, 'tools')
import mkhelp                                # M11: the expected help text comes from src/setup/help.txt through the generator's own parser
HELP_BOOT1 = mkhelp.resolve((ROOT / 'src/setup/help.txt').read_text(encoding='utf-8'), mkhelp.read_setup(ROOT / 'src/setup/setup.asm'), board, ROOT)['chosen']['%d.0' % NAV.page('Drives')]['text'][0]
rs = rows(False, [TS.TAB] * NAV.page('Drives'))
# D144/D146 (Fable review 2 section 5, D154): fixture invalidated by an intentional contract change; semantic assertion retained; no acceptance threshold relaxed.
check('F5h the Drives page of Setup lists "Floppy step test at cold boot" (M17 FPS-1 label, was "Floppy seek at boot") with value Off; the help line (row 20 since M10, was 22) is, since M11 (D31), line 1 of the help text of the selected row (the first of the page), no longer the TBD placeholder', 'Floppy step test at cold boot' in rs[FSK] and rs[FSK][38:41] == 'Off' and rs[NAV.HELP][4:79].rstrip() == HELP_BOOT1, f'{rs[FSK][:50]!r} help={rs[NAV.HELP][:60]!r}')
c = cmos_default(); fix_sums(c)
m, outc = TS.run(img, syms, c, NAV.keys('Floppy step test at cold boot') + [TS.RT] + TS.SAVE)
check('F5i Setup: Floppy step test at cold boot > Right, F10: CMOS 3Dh bit 6 set, both Atlas checksums valid, other bits of 3Dh untouched', outc == 'save-reset' and c[0x3D] == 0x40 and sums_ok(c), f'{outc} 3Dh={c[0x3D]:02X} sums={sums_ok(c)}')

# ============================================================================== N1: floppy seek at boot (a fake 765)
class FM(M9):
    LEN = {0x03: 3, 0x07: 2, 0x08: 1, 0x0F: 3, 0x12: 2, 0x04: 2}      # M14 (A12): SENSE DRIVE STATUS
    def __init__(s, *a, scen='ok', **k):
        s.scen, s.cmd, s.res, s.pos, s.log, s.m3f2 = scen, [], [], 0, [], 0
        super().__init__(*a, **k)
        for sym in ('fd_delay', 'fd_wait'):
            s.uc.hook_add(UC_HOOK_CODE, s._tick, None, 0xF0000 + syms[sym], 0xF0000 + syms[sym] + 24)
    def _tick(s, uc, a, sz, ud): uc.mem_write(0x46C, ((int.from_bytes(uc.mem_read(0x46C, 2), 'little') + 1) & 0xFFFF).to_bytes(2, 'little'))
    def irq(s): s.uc.mem_write(0x43E, bytes([s.mem(0x43E, 1)[0] | 0x80]))
    def _in(s, uc, port, size, ud):
        if port == 0x3F4: return 0xD0 if s.res else 0x80
        if port == 0x3F5: return s.res.pop(0) if s.res else 0
        if port == 0x3F7: return 0
        return super()._in(uc, port, size, ud)
    def _out(s, uc, port, size, val, ud):
        if port == 0x3F2:
            if val & 4 and not s.m3f2 & 4: s.irq()
            s.m3f2 = val
        elif port == 0x3F5:
            s.cmd.append(val)
            if len(s.cmd) == 1 and val not in s.LEN: s.res = [0x80]; s.cmd = []
            elif len(s.cmd) == s.LEN.get(s.cmd[0]): s.run(); s.cmd = []
        elif port in (0x3F7,): pass
        else: super()._out(uc, port, size, val, ud)
    def run(s):
        c = s.cmd; op = c[0]
        if op == 0x08:
            s.res = [s.st0, s.pos] if s.st0 is not None else [0x20 | (s.cur & 3), s.pos]
        elif op == 0x07:
            s.cur = c[1] & 3; s.log.append(('recal', s.cur, s.motor(s.cur)))
            s.pos = 0
            s.st0 = {'ok': None, 'notready': 0x68, 'track0': 0x70, 'timeout': None}[s.scen]
            if not s.motor(s.cur): s.st0 = 0x70          # a drive whose motor is off never finds track 0 (equipment check)
            if s.scen != 'timeout': s.irq()
        elif op == 0x04:      # M14 (A12): ST3 with TRK0 (bit 4) only at cylinder 0, like a healthy drive
            s.res = [0x28 | (c[1] & 7) | (0x10 if s.pos == 0 else 0)]; s.log.append(('trk0', c[1] & 3, s.pos, s.pos == 0))
        elif op == 0x0F:
            s.cur = c[1] & 3; s.pos = c[2]; s.log.append(('seek', s.cur, c[2], s.motor(s.cur))); s.st0 = None
            if not s.motor(s.cur): s.st0 = 0x70
            if s.scen != 'timeout': s.irq()
    st0 = None; cur = 0
    def motor(s, d): return bool(s.m3f2 >> (4 + d) & 1)
def fs(scen, c10, seek_on=True):
    c = cmos_default(); c[0x10] = c10
    if seek_on: c[0x3D] |= 0x40
    fix_sums(c)
    m = FM(img, syms, c, ram_kb=640, scen=scen)
    m.add_card(0x3D4)
    m.boot(0xF0000 + syms['post_setup_hook'])
    m.log.clear(); m.uc.mem_write(0xB8000, bytes(4000))
    m.call('fd_boot_seek', max_insn=3_000_000)
    return m, screen(m)
m, t = fs('ok', 0x44)
# D144/D146 (M17 FPS-1, D152/D153; Fable review 1 I-b, D154): fixture invalidated by an intentional contract change; semantic assertion retained; no acceptance threshold relaxed.
check('N1a option On, 1.44 MB in A: and B:, pass: the spec section 9 PASS_RANGE line for each, and no "seek OK"', t.has(b'Floppy A: step test passed, TRK0 at cyl 0 only, 0-10. Alignment not checked.', LOG) and t.has(b'Floppy B: step test passed, TRK0 at cyl 0 only, 0-10. Alignment not checked.', LOG) and t.lacks(b'seek OK'), t.bytes_noattr('failure-detail text only, not an assertion')[:200].replace(b'\x00', b' ').decode('latin1').strip())
# D144/D146 (M17 FPS-1, D152/D153; Fable review 1 I-b, D154): fixture invalidated by an intentional contract change; semantic assertion retained; no acceptance threshold relaxed.
def seq(d, start): return [('recal', d, True), ('trk0', d, 0, True), ('seek', d, start, True), ('trk0', d, start, False)] + [x for c in range(start - 1, -1, -1) for x in (('seek', d, c, True), ('trk0', d, c, c == 0))]   # FPS-1 (D153 A1): a fresh ST3 after the recalibrate and at N too
exp = seq(0, 10) + seq(1, 10)
check('N1b the command sequence per drive (M14 A12, M17 FPS-1): recalibrate, SENSE DRIVE STATUS, seek out to cylinder 10, SENSE DRIVE STATUS, step down to 0 with SENSE DRIVE STATUS at each (80-track type), each with the motor of that drive ON (the FDC reset at the first use switches every motor off: the motor is started after it)', [e for e in m.log] == exp, str(m.log))
m, t = fs('ok', 0x10)
# D144/D146 (M17 FPS-1, D152/D153; Fable review 1 I-b, D154): fixture invalidated by an intentional contract change; semantic assertion retained; no acceptance threshold relaxed.
check('N1c a 360 KB (40-track) drive (M14 A12): the step-down starts at cylinder 8 and ends at 0, the PASS_RANGE line says 0-8; drive B (none) is not touched', t.has(b'Floppy A: step test passed, TRK0 at cyl 0 only, 0-8. Alignment not checked.', LOG) and t.lacks(b'Floppy B') and m.log == seq(0, 8), str(m.log))
m, t = fs('ok', 0x44, seek_on=False)
check('N1d option Off (the default): no line, no FDC command at all', t.lacks(b'Floppy') and m.log == [] and not [1 for p, v in m.pw if p in (0x3F2, 0x3F5)], f'log={m.log} text={t.bytes_noattr('failure-detail text only, not an assertion')[:40]!r}')
m, t = fs('notready', 0x40)
# D144/D146 (M17 FPS-1, D152/D153; Fable review 1 I-b, D154): fixture invalidated by an intentional contract change; semantic assertion retained; no acceptance threshold relaxed.
check('N1e FDC says NOT READY on the recalibrate (no drive): the NO_TRK0 failure ("drive absent, ..."; FPS-1 has no separate not-ready line), boot goes on', t.has(b'Floppy A: FAILED - no track 0 signal (absent, unpowered, cable or select fault)', LOG) and t.lacks(b'passed'), t.bytes_noattr('failure-detail text only, not an assertion')[:120].replace(b'\x00', b' ').decode('latin1').strip())
m, t = fs('track0', 0x40)
# D144/D146 (M17 FPS-1, D152/D153; Fable review 1 I-b, D154): fixture invalidated by an intentional contract change; semantic assertion retained; no acceptance threshold relaxed.
check('N1f recalibrate ends with the equipment-check bit and no NOT READY (track 0 never found): the NO_TRK0 failure', t.has(b'Floppy A: FAILED - no track 0 signal (absent, unpowered, cable or select fault)', LOG) and t.lacks(b'passed'), t.bytes_noattr('failure-detail text only, not an assertion')[:120].replace(b'\x00', b' ').decode('latin1').strip())
m, t = fs('timeout', 0x40)
# D144/D146 (M17 FPS-1, D152/D153; Fable review 1 I-b, D154): fixture invalidated by an intentional contract change; semantic assertion retained; no acceptance threshold relaxed.
check('N1g the controller never raises its interrupt: bounded, the TIMEOUT line "Floppy controller: FAILED - no response to seek" (and the call returned)', t.has(b'Floppy controller: FAILED - no response to seek', LOG) and t.lacks(b'passed'), t.bytes_noattr('failure-detail text only, not an assertion')[:120].replace(b'\x00', b' ').decode('latin1').strip())

print(f'{tally["PASS"]} passed, {tally["FAIL"]} failed (board {board}, defs {defs})')
sys.exit(1 if tally['FAIL'] else 0)
