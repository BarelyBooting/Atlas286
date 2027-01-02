# SPDX-License-Identifier: MIT
"""The 0.94 screens: the POST report, the boot menu's box, the marked lines, Setup's pages (src/core/postscr.asm, src/setup/setup.asm).
    python tests/test_m20_ui.py [--board=86box-neat]     exit 0 all PASS, 1 a FAIL (or a RED not caught)
Evidence label U (the CPU model, tests/harness.py; a CGA or MDA text memory, no picture). NOT 86Box, NOT a real card: CGA snow cannot be seen here.
Each rule has a build that breaks it (-DBUG_M20_*), and the same check must then fail. The reference for COM1 is this tree built with -DM20_NO_UI, the
plain 0.93 log."""
import sys, os, re, json, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
os.chdir(ROOT)
sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'tools')]
os.environ.pop('ATLAS_NASM_DEFS', None)
from harness import *
from unicorn import UC_HOOK_CODE, UcError
from unicorn.x86_const import *
import test_m11_serial as S
from ata_model import AtaDev, AtaIde
from atapi_model import Dev
from screen import Screen, STOP
from priv import P, PRIV_PHYS
import mkhelp

BOARD = next((a[8:] for a in sys.argv if a.startswith('--board=')), '86box-neat')
VALUE, LABEL, WARN = {0: 0x0F, 1: 0x0F}, {0: 0x0B, 1: 0x07}, {0: 0x0E, 1: 0x0F}          # colour, monochrome
KEY = dict(F=0x4400, D=0x5000, U=0x4800, E=0x1C0D, X=0x011B, L=0x5300, **{str(n): (n + 1) << 8 | 0x30 + n for n in range(1, 5)})
rows = []


def row(name, ok, note=''):
    rows.append(ok); print('%s %s%s' % ('PASS' if ok else 'FAIL', name, ' | ' + str(note) if note else ''), flush=True)


def red(name, ok, note=''):
    row('RED ' + name + ' is caught', not ok, note)


class M(S.M11):
    p61 = None                                      # what port 61h answers, when a test says so (an NMI's cause)
    def _in(self, uc, port, size, ud): return self.p61 if port == 0x61 and self.p61 is not None else super()._in(uc, port, size, ud)


class Run:
    """one cold POST up to the DEL window, then whatever the test types"""
    def __init__(self, image, mono=False, bad=False, redirect=False, disk=True, at='post_setup_hook', spoil=None, ide=None, ncom=1, thorough=False, cpu286=False, warm=False, esc=False, stuck=None, ram=640, fast=False):
        self.img, self.syms = image
        c = cmos_default(); c[0x10] = 0x44; c[0x3D] = 0x41
        if redirect: c[0x3D] |= 2                   # console redirection (src/core/serial.asm, ser_init)
        if thorough: c[0x3A] |= 1
        if fast: c[0x34] = 1                        # the saved CPU speed (PB686)
        fix_sums(c)
        if bad: c[0x2F] ^= 0x55
        self.u = S.Uart(0x3F8, '16550')
        self.m = m = M(self.img, self.syms, c, ram_kb=ram, uarts=[self.u] + [S.Uart(b, '16550') for b in (0x2F8, 0x3E8, 0x2E8)[:ncom - 1]]); self.c = c
        m.add_card(0x3B4 if mono else 0x3D4)
        if cpu286:                                  # the CPU model lets FLAGS bits 14-12 be set, as a 386 does: cleared at pv_cpu's test, as a 286 reads
            at_ = self.img.index(b'\xf6\xc4\x70', self.syms['pv_cpu']) + 0xF0000
            m.uc.hook_add(UC_HOOK_CODE, lambda u, a, s, d: u.reg_write(UC_X86_REG_AH, u.reg_read(UC_X86_REG_AH) & 0x8F), None, at_, at_)
        if disk: m.ide = ide or AtaIde(AtaDev(4096))
        if warm:                                    # Ctrl-Alt-Del: 40:72 = 1234h and the 8042 system flag
            m.uc.mem_write(0x472, b'\x34\x12'); m.kbc_status |= 4
        if esc:                                     # Esc seen at the third window of the memory test: a count is on the screen by then
            seen = [0]
            def press(u, a, s, d):
                seen[0] += 1
                if seen[0] == 3: u.mem_write(PRIV_PHYS + P['MT_ESC'], b'\x01')
            m.uc.hook_add(UC_HOOK_CODE, press, None, self.lin('mt_esc'), self.lin('mt_esc'))
        if stuck is not None:                       # one bit of the word at `stuck` reads 1 whatever was written
            def bad_cell(u, *x): u.mem_write(stuck, (int.from_bytes(u.mem_read(stuck, 2), 'little') | 8).to_bytes(2, 'little'))
            m.uc.hook_add(UC_HOOK_MEM_READ, bad_cell, None, stuck, stuck + 1)
        if spoil: m.uc.hook_add(UC_HOOK_CODE, lambda uc, a, s, d: spoil(self), None, self.lin('memtest_post'), self.lin('memtest_post'))
        self.mono = mono
        m.boot(self.lin(at), max_insn=80_000_000)
        err = getattr(m, 'err', None)
        assert err is None and self.ip() == self.syms[at], 'POST did not reach %s: %r at %04X' % (at, err, self.ip())
        assert priv(self)[equ('CON_RED')] == redirect, 'console redirection is not as asked for'

    def lin(self, n): return 0xF0000 + self.syms[n]
    def ip(self): return self.m.uc.reg_read(UC_X86_REG_EIP)
    def screen(self): return Screen.read(self.m, 0xB0000 if self.mono else 0xB8000)
    def raw(self): return bytes(self.m.mem(0xB0000 if self.mono else 0xB8000, 4000))
    def com(self): return bytes(self.u.tx)

    def keys(self, s):
        m = self.m; rd = lambda a: int.from_bytes(m.mem(a, 2), 'little'); t, b, e = rd(0x41C), rd(0x480), rd(0x482)
        for k in s:
            m.uc.mem_write(0x400 + t, KEY[k].to_bytes(2, 'little')); t += 2
            if t >= e: t = b
        m.uc.mem_write(0x41C, t.to_bytes(2, 'little'))

    def go(self, until, stop=None, hits=1, insn=60_000_000):
        """on from here to `until`, or to the `hits`-th time `stop` is reached; -> True when it got there"""
        uc, n = self.m.uc, [0]; h = None
        if stop:
            def f(u, a, s, d):
                n[0] += 1
                if n[0] >= hits: u.emu_stop()
            h = uc.hook_add(UC_HOOK_CODE, f, None, self.lin(stop), self.lin(stop))
        try: uc.emu_start((uc.reg_read(UC_X86_REG_CS) << 4) + self.ip(), self.lin(until) if isinstance(until, str) else until, 0, insn)
        finally:
            if h is not None: uc.hook_del(h)
        return n[0] >= hits if stop else self.ip() == self.syms[until]


SRC = {f: (ROOT / f).read_text(encoding='utf-8') for f in ('src/core/postscr.asm', 'src/core/serial.asm', 'src/setup/setup.asm')}
_B = {}


def image(*defs):
    if defs not in _B: _B[defs] = build(defs, board=BOARD)
    return _B[defs]


def lines(b): return [x for x in b.decode('latin1').replace('\r', '\n').split('\n') if x.strip()]


# ---- COM1 -----------------------------------------------------------------------------------------------------------------------------------------
CASES = {'colour': {}, 'monochrome': dict(mono=True), 'settings lost': dict(bad=True), 'no disk': dict(disk=False), 'console redirection': dict(redirect=True)}


def com_of(im, kw, keys=''):
    r = Run(im, **kw); r.keys(keys); r.go('a20_final'); return r.com()


def com1(im, plain, kw, keys=''):
    a, b = com_of(im, kw, keys), com_of(plain, kw, keys)
    i = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    return a == b and len(a) > 200, 'equal, %d bytes' % len(a) if a == b else '%d and %d bytes, first difference at %d: %r / %r' % (len(a), len(b), i, a[max(0, i - 20):i + 30], b[max(0, i - 20):i + 30])


# ---- the report -----------------------------------------------------------------------------------------------------------------------------------
def value(s, label, mono):
    """(text, attributes) of the value beside `label`; None when the label is not there in the label colour"""
    at = s.where(label, {LABEL[mono]})
    if at is None: return None
    r, c = at; c = 18 if c < 40 else 58
    cells = [s.cell(r, x) for x in range(c, 40 if c == 18 and s.cell(r, 40)[0] != ' ' and s.cell(r, 39)[0] == ' ' and s.attr(r, 40) == LABEL[mono] else 80)]
    t = ''.join(x for x, _ in cells)
    return ' '.join(t.split()), {a for x, a in cells if x not in ' \0'}


def report(r):
    """what the report says against what COM1 was told and what the BIOS data area holds"""
    s, m, mono = r.screen(), r.m, int(r.mono); com = r.com().decode('latin1'); w = lambda a: int.from_bytes(m.mem(a, 2), 'little')
    one = lambda pat: (re.findall(pat, com) or ['?'])[-1]
    cap = lambda t: t[:1].upper() + t[1:]
    want = {'Base memory': one(r'Conventional memory: (\d+ KB)'), 'Extended memory': one(r'Extended memory \(sized\): (\d+ KB)'), 'Quick memory test': one(r'Memory test \(Quick\): (\d+ KB OK)'),
            'Chipset': cap(one(r'Chipset: ([^\r]+)')), 'CMOS settings': cap(one(r'CMOS settings (\w+)')),
            'Serial ports': ' '.join('%Xh' % w(0x400 + 2 * i) for i in range(4) if w(0x400 + 2 * i)) or 'None',
            'Parallel ports': ' '.join('%Xh' % w(0x408 + 2 * i) for i in range(3) if w(0x408 + 2 * i)) or 'None', 'Boot order': 'C: then A:'}
    bad = [(k, 'shown, though there is none') for k in ('Hard disk 1', 'CD/Zip master', 'CD/Zip slave') if not s.lacks(k)]
    if s.cell(s.where('Boot order', {LABEL[mono]})[0] + 1, 0)[0] != '\xc4': bad.append('no rule under the last row')
    for k, v in want.items():
        g = value(s, k, mono)
        if g is None or g[0] != v or g[1] != {VALUE[mono]}: bad.append((k, v, g))
    hd = value(s, 'Hard disk 0', mono)
    if hd is None or hd[0] != one(r'Hard disk 0: ([^\r]+)').replace(',', '') + ' ATA DISK MODEL': bad.append(('Hard disk 0', hd))
    bad += grid(s, mono)
    return not bad, bad or '%d values' % (len(want) + 1)


LABELS = ('Atlas 286 BIOS', 'Processor', 'Math coprocessor', 'Chipset', 'Base memory', 'Extended memory', 'Quick memory test', 'Floppy A', 'Floppy B', 'Hard disk 0')
LAST = ('Serial ports', 'Parallel ports', 'Boot order', 'CMOS settings')


def grid(s, mono):
    """[] when every label starts in column 0 or 40, every value in 18 or 58, and one blank row parts the groups"""
    L = {k: s.where(k, {LABEL[mono]}) for k in LABELS[1:] + LAST}; bad = [(k, p) for k, p in L.items() if p is None or p[1] not in (0, 40)]
    if bad: return bad
    text = lambda r, a, b: ''.join(s.cell(r, c)[0] for c in range(a, b))
    bad = [(k, 'value column', text(r, c, c + 40)) for k, (r, c) in L.items() if text(r, c + len(k), c + 18).strip() or text(r, c + 18, c + 19) == ' ']
    used = sorted({r for r, _ in L.values()}); extra = used[-1] - used[0] - 10         # rows of more drives
    want = [0, 1, 3, 4, 6, 7, 9 + extra, 10 + extra]
    return bad + ([] if [r - used[0] for r in used] == want and all(not text(used[0] + r, 0, 80).strip() for r in (2, 5, 8 + extra)) else [('the groups', used)])


def stays(im, ide, extra):
    """the names are drawn once: where they are when the memory test starts is where they are at the end; a drive in `extra` ((label, value) ...) gets a row under hard disk 0;
    the last group is not there before the drives are known"""
    was = []; r = Run(im, ide=ide, at='a20_final', spoil=lambda r: was.append(r.screen())); s = r.screen(); any_ = set(range(256))
    at = [{k: x.where('Memory test' if x is was[0] and k == 'Quick memory test' else k, any_) for k in LABELS} for x in (was[0], s)]      # 0.95: the memory label names the test once it runs
    n = at[0]['Hard disk 0'][0] + 1
    more = [' '.join(''.join(s.cell(n + i, c)[0] for c in range(80)).split()) for i in range(len(extra) + 1)]
    ok = None not in at[0].values() and at[0] == at[1] and all(m.startswith(k) and v in m for m, (k, v) in zip(more, extra)) and more[-1] == '' and all(was[0].lacks(k) for k in LAST) and not grid(s, 0)
    return ok, 'the same %d rows, then %s' % (len(LABELS), more[:-1]) if ok else ([(k, at[0][k], at[1][k]) for k in LABELS if at[0][k] != at[1][k]], more)


def hidden():
    """the POST strings the report keeps off the screen, from the table in the source"""
    return sorted(re.findall(r'^ +PSL (\w+), PS_NONE', re.sub(r'%ifdef BUG_.*?%endif', '', SRC['src/core/postscr.asm'], flags=re.S), re.M))


def warned(r):
    s = r.screen(); t = 'CMOS check failed: defaults restored. See Setup.'
    return s.where(t, {WARN[int(r.mono)]}) is not None, s.where(t, set(range(256)))


def wiped(im):
    """a video card's or an add-in card's ROM clears the screen in the middle of POST: the later lines come as plain lines, from the top"""
    def spoil(r):
        r.m.uc.mem_write(0xB8000, b'\x20\x07' * 2000); r.m.uc.mem_write(0x450, b'\0\0')
    r = Run(im, spoil=spoil); s = r.screen(); rs = s.rows_noattr('the lines of a plain log carry the attribute of the cleared screen')
    got = [x.rstrip() for x in rs if x.strip()]
    tail = [x for x in lines(r.com()) if x.startswith('Memory test')][-1]
    return got[:1] == [tail] and 'CMOS settings valid' in got, got[:4]


def lingers(im):
    r = Run(im); ok = r.go('a20_final'); s = r.screen()
    return ok and s.where('Atlas 286 BIOS', {0x1F}) == (0, 0) and s.where('Processor', {0x0B}) is not None and s.lacks('Shift holds'), s.where('Atlas 286 BIOS', set(range(256)))


def held(im):
    """Shift down for ever: how many ticks the DEL window lasts"""
    r = Run(im); uc = r.m.uc; rd = lambda: int.from_bytes(r.m.mem(0x46C, 2), 'little')
    uc.mem_write(0x417, b'\x02'); a = rd(); n = [0]; last = [0]
    def f(u, *x):
        n[0] += 1; last[0] = (rd() - a) & 0xFFFF
        if n[0] % 4 == 0: u.mem_write(0x46C, ((rd() + 5) & 0xFFFF).to_bytes(2, 'little'))
        if (rd() - a) & 0xFFFF > 3000: u.emu_stop()
    h = uc.hook_add(UC_HOOK_CODE, f, None, r.lin('rtc_poll'), r.lin('rtc_poll'))
    r.go('a20_final'); uc.hook_del(h)
    return last[0]                              # POST sets the tick count from the clock again after the window


# ---- the boot menu --------------------------------------------------------------------------------------------------------------------------------
def pick(im, keys):
    """what the menu chose (BOOT_SEL), and the screen before and after it"""
    r = Run(im); r.keys('F'); ok = r.go('a20_final', 'mn_sel'); up = r.screen(); before = None
    r.keys(keys); done = r.go('a20_final')
    return ok and done, sel(r), up, r


def sel(r):
    return priv(r)[equ('BOOT_SEL')]


def equ(n):
    return int(re.search(r'^%s\s+equ\s+(\w+)' % n, (ROOT / 'src/core/priv.inc').read_text(encoding='utf-8'), re.M).group(1), 0)


def priv(r):
    return bytes(r.m.mem(639 * 1024, 0x400))         # PRIV_KB (src/core/priv.inc)


def menu_back(im):
    """Esc: the screen is the one from before the menu, but for the hint that Shift holds it and the cursor's line"""
    a = Run(im); a.go('a20_final'); ok, _, up, b = pick(im, 'X')
    same = a.raw()[:16 * 160] == b.raw()[:16 * 160]
    return ok and same and up.where('One-time boot: choose a device', {0x70}) is not None, 'same %s' % same


# ---- Setup ----------------------------------------------------------------------------------------------------------------------------------------


# ---- what the ROM says of itself, and the lines under a halt ------------------------------------------------------------------------------------
def name_ok(note, name):
    """the title names what the ROM is for; a board no one has run it on says so"""
    if note.startswith('For the emulator only'): return name.endswith('86Box only') and 'untested' not in name
    never = note.startswith('UNTESTED') or 'never run on a physical' in note
    return name.endswith('(untested)') == never and '86Box' not in name


def boards():
    B = {}
    for f in sorted((ROOT / 'boards').glob('*/board.json')):
        m = re.findall(r"^%define ATLAS_BOARD '([^']+)'", (f.parent / 'profile.inc').read_text(encoding='utf-8'), re.M)
        B[f.parent.name] = (json.loads(f.read_text(encoding='utf-8'))['note'], m[0] if len(m) == 1 else '')
    bad = {b: v[1] for b, v in B.items() if not v[1] or not name_ok(*v) or len(v[1]) > 37}
    row('every board: the title says what the ROM is for, and "untested" exactly where board.json does', len(B) > 0 and not bad, bad or '%d boards' % len(B))
    some = next(v for v in B.values() if v[0].startswith('UNTESTED'))
    red('a board that hides that it is untested', name_ok(some[0], some[1].replace(' (untested)', '')))


def halted(im, ax):
    """an NMI with port 61h saying AX, on a full screen: the text, what to try under it, both whole on the last rows"""
    r = Run(im, at='a20_final'); m = r.m; uc = m.uc; n = len(r.com())
    uc.mem_write(0xB8000, b'.\x07' * 2000); uc.mem_write(0x450, bytes([0, 24])); m.p61 = ax
    uc.reg_write(UC_X86_REG_SS, 0x30); uc.reg_write(UC_X86_REG_SP, 0xE0); uc.reg_write(UC_X86_REG_CS, 0xF000)
    uc.emu_start(r.lin('nmi_int'), r.lin('post_fatal'), 0, 3_000_000)
    return r, r.ip() == r.syms['post_fatal'], r.com()[n:]


def halts():
    H = dict(parity=(0x80, 'Parity error in RAM', 'Switch off, reseat the memory'), iochk=(0x40, 'I/O channel check', 'Switch off, then take out the cards'))
    for k, (ax, what, hint) in H.items():
        r, stop, com = halted(image(), ax); s = r.screen(); a, b = s.where(what, {STOP}), s.where(hint, {0x0F})
        old = halted(image('-DM20_NO_UI'), ax)[2]
        row('halt (%s): what happened in the halt colour, what to try on the next line, on a screen that was full; COM1 as in 0.93' % k,
            stop and a is not None and b == (a[0] + 1, 0) and com == old and what.encode() in com and hint.encode() not in com, (stop, a, b, com[-40:]))


# every setting v0.93 had: (CMOS register, its bits); the clock fields are whole registers. A setting may move to another page, never go.
# v0.95: 39h and 3Ah are masked (0-3, 0-1): their other bits are the Setup password's
SET93 = {(0x10, 0xF0), (0x10, 0x0F), (0x39, 3), (0x3A, 1), (0x3B, 1), (0x3B, 2), (0x3B, 4), (0x3B, 8), (0x3C, 0xFF), (0x3D, 1), (0x3D, 2), (0x3D, 0x0C),
         (0x3D, 0x30), (0x3D, 0x40), (0x3D, 0x80)} | {(r, 'clock') for r in (8, 7, 9, 4, 2, 0)}
GONE96 = {(0x3D, 1), (0x3D, 2)}      # 0.96, the owner's decision: the ROM monitor and console redirection rows are in a -DATLAS_MONITOR image only

CDZIP = {(0x3D, 0x0C), (0x3D, 0x30)}      # 0.96: CD-ROM and Zip: on the boards with that code (ATLAS_ATAPI) only


def cdzip(board):
    """the Drives page of `board` as drawn: the two "Boot from" rows exactly where the board has the code, no gap under "Primary IDE channel"; a save keeps their bits"""
    import test_setup as TS
    from setupnav import SetupNav
    from screen import setup_any
    nav = SetupNav(board); c = cmos_default(); c[0x3D] |= 0x18; fix_sums(c); want = c[0x3D]      # CD-ROM Last, Zip First
    m, _ = TS.run(*build((), board=board), c, nav.keys('Fast disk transfers') + [TS.RT] + TS.SAVE); saved = m.reset_req and c[0x3C] == 0x20 and c[0x3D] == want and TS.sums_ok(c)
    s = Screen.read(TS.run(*build((), board=board), c, nav.keys('Fast disk transfers'))[0]); t = [s.row_text(r, setup_any()).strip() for r in range(4, 18)]
    n = [i for i, x in enumerate(t) if x.startswith('Primary IDE channel')][0]; below = [x for x in t[n:] if x]
    return [x.split('  ')[0] + ':' + x.split()[-1] for x in below if x.startswith('Boot from')], t[n:n + len(below)] == below and below[-3 - ('mf_tables' in build((), board=board)[1])].startswith('Fast disk transfers'), saved, below


def settings(im):
    """the field tables as they are in the ROM -> what is missing of SET93, the names of the pages, two items on one line"""
    img, syms = im
    w = lambda a: img[a] | img[a + 1] << 8
    got, names, twice, p = set(), [], [], syms['pages']
    for n in range(len(mkhelp.read_setup(ROOT / 'src/setup/setup.asm', BOARD)['pages'])):
        t, cnt, f = (w(p + n * 6 + k) for k in (0, 2, 4)); lines = []
        names.append(mkhelp.expand(bytes(img[t:img.index(0, t)])).decode())
        for i in range(cnt):
            kind, reg, mask, place = img[f + i * 8 + 2:f + i * 8 + 6]
            if kind < 2: got.add((reg, 'clock' if kind else mask))
            if (reg, mask) == (0x3A, 1): got.add((0x3A, 0xFF))              # 0.95: the memory test is bit 0; bits 7 and 6 are the shadow RAM settings
            if w(f + i * 8): lines.append(place & 15)
        if lines != sorted(set(lines)): twice.append(names[-1])
    if 'mf_tables' in syms or 'en_blk' in syms: got = {(r, 0xFF if (r, k) == (0x3C, 0x07) else k) for r, k in got}      # 0.95, 0.96: bits 7-5 of 3Ch are disk settings, so the field is narrower there
    expect = SET93 - (set() if 'con_red' in syms else GONE96) - (set() if mkhelp.atapi_on(BOARD) else CDZIP)
    return (expect - got) | (got & (SET93 - expect)), names, twice      # missing, or there although the build has no monitor


CHIPSETS = {'pb686': 'TI TACT82000', 'ibm5170': 'none (discrete board)'}        # the boards whose chipset cannot be read: what each was built for


def fixed_chipsets():
    """the Chipset line of every board that prints a fixed text: "discrete board" only where the board has no chipset"""
    got = {}
    for f in sorted((ROOT / 'boards').glob('*/profile.inc')):
        t = f.read_text(encoding='utf-8')
        if re.search(r'src/chipset/(discrete|tact82000)/', t):
            m = re.search(r'Chipset: ([^\r]+)\r', bytes(build((), board=f.parent.name)[0]).decode('latin1')); got[f.parent.name] = m and m.group(1)
    return got


def words(im, mono):
    """0.95, the words of the start screen: (ok, what is wrong). A CHS disk, so that its line has the comma COM1 keeps; two and four serial ports; the Thorough test"""
    y, w_ = (0x0F, 0x07) if mono else (0x0E, 0x0F)                 # the key line: a key, a word
    chs = lambda: AtaIde(AtaDev(615 * 4 * 17, lba=False, chs=(615, 4, 17), model='CHS DISK', sparse=True))
    r = Run(im, mono=mono, at='a20_final', ide=chs(), ncom=2); s = r.screen(); com = r.com().decode('latin1'); bad = []
    row_ = lambda s, n: ''.join(s.cell(n, c)[0] for c in range(80))
    name = re.findall(r"^%define ATLAS_BOARD '([^']+)'", (ROOT / 'boards' / BOARD / 'profile.inc').read_text(encoding='utf-8'), re.M)[0]
    top = row_(s, 0)
    if not re.fullmatch(r'Atlas 286 BIOS v\d+\.\d+-test \([0-9a-f]{7}\+?[^)]*\) +' + re.escape(name), top.rstrip()): bad.append(('title', top))
    if s.where('Math coprocessor', {LABEL[int(mono)]}) is None: bad.append('no "Math coprocessor"')
    hd = [row_(s, n) for n in range(25) if row_(s, n).startswith('Hard disk 0')]
    if not (hd and re.search(r' MB  CHS  CHS DISK', hd[0]) and ' MB, CHS\r' in com): bad.append(('disk line', hd, ' MB, CHS\r' in com))
    ser = lambda s: [row_(s, n)[:40].rstrip() for n in range(25) if row_(s, n).startswith('Serial ports')]
    if ser(s) != ['Serial ports      3F8h  2F8h']: bad.append(('two ports', ser(s)))
    four = ser(Run(im, mono=mono, at='a20_final', ncom=4).screen())
    if four != ['Serial ports      3F8h 2F8h 3E8h 2E8h']: bad.append(('four ports', four))
    k = s.where('[DEL] Enter Setup      [F10] Boot Menu', {y, w_})
    if k is None: bad.append(('key line', [row_(s, n) for n in range(25) if 'DEL' in row_(s, n)]))
    else:
        got = [s.attr(k[0], c) for c in range(38)]
        want = [y] * 5 + [w_] * 18 + [y] * 5 + [w_] * 10
        if got != want: bad.append(('key colours', got))
    t = Run(im, mono=mono, at='a20_final', thorough=True).screen()
    q = [s.where('Quick memory test', {LABEL[int(mono)]}), t.where('Thorough test', {LABEL[int(mono)]})]
    if None in q or not t.lacks('Quick memory') or not s.lacks('(quick)') or not t.lacks('(thorough)'): bad.append(('memory label', q))
    return not bad, bad or 'title, processor group, disk, ports, key line, memory label'


def labels(s, mono):
    """the whole label of every row of the finished report, left and right, from under the subtitle to the rule"""
    text = lambda r, a: ''.join(s.cell(r, c)[0] for c in range(a, a + 18)).rstrip()
    out = []
    for r in range(3, 25):
        if s.cell(r, 0)[0] == '\xc4': return out
        out.append((text(r, 0), text(r, 40) if s.attr(r, 40) == LABEL[int(mono)] else ''))
    return out                                  # no rule: the list cannot match


# every way the memory row can end: (how the run is made, its label, what its value must hold)
PATHS = {'quick': (dict(), 'Quick memory test', r'\d+ KB OK'), 'thorough': (dict(thorough=True), 'Thorough test', r'\d+ KB OK'),
         'warm start': (dict(warm=True), 'Memory test', 'Not run on a warm start'), 'skipped': (dict(esc=True), 'Quick memory test', r'Skipped at \d+ KB'),
         'skipped, thorough': (dict(esc=True, thorough=True), 'Thorough test', r'Skipped at \d+ KB'),
         'failed': (dict(ram=2048, stuck=0x110000 + 5 * 128 + 4), 'Quick memory test', 'FAULT')}


def whole_labels(im, mono, path):
    kw, mem, val = PATHS[path]
    s = Run(im, mono=mono, at='a20_final', **kw).screen()
    want = [('Processor', 'Math coprocessor'), ('Chipset', ''), ('', ''), ('Base memory', 'Extended memory'), (mem, ''), ('', ''), ('Floppy A', 'Floppy B'),
            ('Hard disk 0', ''), ('', ''), ('Serial ports', 'Parallel ports'), ('Boot order', 'CMOS settings')]
    got = labels(s, mono)
    text = [''.join(s.cell(3 + n, c)[0] for c in range(18, 80)).rstrip() for n, w in enumerate(got) if w[0] == mem]
    ok = got == want and len(text) == 1 and re.search(val, text[0]) is not None
    return ok, '"%s", %s' % (mem, text[0]) if ok else ([(n + 3, g, w) for n, (g, w) in enumerate(zip(got, want)) if g != w], text, len(got))


def main():
    im, plain = image(), image('-DM20_NO_UI')
    have = {p.parent.name: mkhelp.atapi_on(p.parent.name) for p in sorted((ROOT / 'boards').glob('*/profile.inc'))}
    for b in ('pb686', '86box-neat', 'ibm5170', '86box-scat'):
        rows_, tight, saved, below = cdzip(b)
        row('CD-ROM and Zip rows [%s]: %s, no gap in the page, their bits kept by a save' % (b, 'there' if have[b] else 'not there, the board has no such code'),
            rows_ == (['Boot from CD-ROM (ATAPI):Last', 'Boot from Zip (ATAPI):First'] if have[b] else []) and tight and saved, (tight, saved, below))
    row('boards of both kinds exist', set(have.values()) == {True, False}, have)
    for n, kw in CASES.items():
        opt = ('-DATLAS_MONITOR',) if kw.get('redirect') else ()      # 0.96: console redirection is in a build with the monitor option only
        row('COM1 gets the 0.93 text, byte for byte: %s' % n, *com1(image(*opt), image('-DM20_NO_UI', *opt), kw))
    row('COM1 gets the 0.93 text, byte for byte: boot menu, Esc', *com1(im, plain, {}, 'FX'))
    row('COM1 gets the 0.93 text, byte for byte: boot menu, 2', *com1(im, plain, {}, 'F2'))
    red('BUG_M20_HUSH (lines in the report skip COM1)', *com1(image('-DBUG_M20_HUSH'), plain, {}))
    for mono in (False, True):
        r = Run(im, mono=mono, at='a20_final'); row('the report says what POST found, %s' % ('monochrome' if mono else 'colour'), *report(r))
        r = Run(im, mono=mono, bad=True, at='a20_final'); row('a warning is under the report and marked, %s' % ('monochrome' if mono else 'colour'), *warned(r))
    two, cd = (lambda: AtaIde(AtaDev(4096), AtaDev(8192))), (lambda: AtaIde(AtaDev(4096), Dev('cd', bytes(2048 * 40), 'ATLAS CD MODEL')))
    row('no row of the report moves while POST runs: one disk', *stays(im, None, ()))
    row('no row of the report moves while POST runs: two disks', *stays(im, two(), (('Hard disk 1', 'MB'),)))
    row('no row of the report moves while POST runs: a disk and a CD drive', *stays(im, cd(), (('CD/Zip slave', 'ATLAS CD MODEL'),)))
    red('BUG_M20_JUMP (a row goes at the end of POST)', *stays(image('-DBUG_M20_JUMP'), None, ()))
    red('BUG_M20_HIDE (a warning taken off the screen)', *warned(Run(image('-DBUG_M20_HIDE'), bad=True, at='a20_final')))
    row('only these lines are kept for COM1: each says a check passed or a disk is absent, or what the report shows itself', hidden() == ['s_a20ok', 's_cmos_ok', 's_extinit', 's_flt', 's_hd0', 's_kbrok', 's_sfheld', 's_spdfast', 's_spdlost', 's_spdslow'], hidden())
    row('screen cleared in the middle of POST: plain lines from there on', *wiped(im))
    red('BUG_M20_NOLOOK (values land on a cleared screen)', *wiped(image('-DBUG_M20_NOLOOK')))
    row('the report is still there when the boot starts', *lingers(im))
    n = held(im); row('a Shift key holds the screen, 60 seconds at most', 1080 <= n <= 1140, '%d ticks' % n)
    n = held(image('-DBUG_M20_HOLDCAP')); red('BUG_M20_HOLDCAP (no end to it)', 1080 <= n <= 1140, '%d ticks' % n)
    a = {k: pick(im, k)[:2] for k in ('1', '2', '3', 'E', 'DE', 'UE', 'DDE', 'DDDE', 'X')}      # v0.95: three lines, A:, B:, C:
    row('menu: Enter takes the marked one, Down and Up go round, Esc takes none', all(v[0] for v in a.values()) and a['E'] == a['DDDE'] == a['1'] and a['DE'] == a['2'] and a['DDE'] == a['UE'] == a['3'] and len({a[k][1] for k in '123'}) == 3
        and a['X'][1] == 0, a)
    b = {k: pick(image('-DBUG_M20_MNPICK'), k)[:2] for k in ('2', 'DE')}
    red('BUG_M20_MNPICK (Enter always boots the first)', b['DE'] == b['2'], b)
    row('menu: the screen is put back', *menu_back(im))
    red('BUG_M20_NOREST (the box stays)', *menu_back(image('-DBUG_M20_NOREST')))
    for mono in (False, True):
        row('the words of the start screen, %s' % ('monochrome' if mono else 'colour'), *words(im, mono))
    for mono in (False, True):
        for path in PATHS:
            row('every label on the finished screen is whole: %s, %s' % (path, 'monochrome' if mono else 'colour'), *whole_labels(image(), mono, path))
    red('BUG_M20_RELABEL (the last pass writes "Memory test" over the longer label)', *whole_labels(image('-DBUG_M20_RELABEL'), False, 'quick'))
    red('M19_NO_POSTWORDS (the 0.94 words)', *words(image('-DM19_NO_POSTWORDS'), False))
    sp = build((), board='pb686')
    for fast, said, want in ((True, 'fast (12 MHz', '80286 12 MHz (Fast)'), (False, 'slow (8 MHz', '80286 8 MHz (Slow)')):
        r = Run(sp, at='a20_final', cpu286=True, fast=fast); g = value(r.screen(), 'Processor', 0)
        row('pb686: the processor line reads the speed first: %s' % want, g is not None and g[0] == want and said.encode() in r.com(), (g, [x for x in lines(r.com()) if x.startswith('CPU speed')]))
    lost, names, twice = settings(im)
    row('Setup has every setting 0.93 had, the two monitor rows aside, one item to a line', not lost and not twice, (lost, twice))
    lost = settings(image('-DATLAS_MONITOR'))[0]; row('with -DATLAS_MONITOR Setup has all of them', not lost, lost)
    row('Exit is the last page', names[:3] == ['Standard', 'Advanced', 'Drives'] and names[-1] == 'Exit' and names[3:-1] in ([], ['Chipset']), names)
    lost = settings(image('-DM18_NO_FD06'))[0]; red('M18_NO_FD06 (a setting left out)', not lost, lost)
    boards()
    got = fixed_chipsets(); row('a chipset nothing can read: the ROM names what it was built for', got == CHIPSETS, got)
    old = re.search(rb'Chipset: ([^\r]+)\r', bytes(build(('-DBUG_M20_NOCHIP',), board='pb686')[0])).group(1).decode(); red('BUG_M20_NOCHIP (the PB686 called a discrete board)', dict(got, pb686=old) == CHIPSETS, old)
    halts()
    image()
    print('%d passed, %d failed, 0 could not run' % (sum(rows), len(rows) - sum(rows)))
    return 0 if all(rows) else 1


if __name__ == '__main__':
    sys.exit(main())
