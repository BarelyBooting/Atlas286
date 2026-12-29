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
    def __init__(self, image, mono=False, bad=False, redirect=False, disk=True, at='post_setup_hook', spoil=None, ide=None):
        self.img, self.syms = image
        c = cmos_default(); c[0x10] = 0x44; c[0x3D] = 0x41
        if redirect: c[0x3D] |= 2                   # console redirection (src/core/serial.asm, ser_init)
        fix_sums(c)
        if bad: c[0x2F] ^= 0x55
        self.u = S.Uart(0x3F8, '16550')
        self.m = m = M(self.img, self.syms, c, ram_kb=640, uarts=[self.u]); self.c = c
        m.add_card(0x3B4 if mono else 0x3D4)
        if disk: m.ide = ide or AtaIde(AtaDev(4096))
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
    r = Run(im, **kw); r.keys(keys); r.go('mon_window'); return r.com()


def com1(im, plain, kw, keys=''):
    a, b = com_of(im, kw, keys), com_of(plain, kw, keys)
    i = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    return a == b and len(a) > 200, 'equal, %d bytes' % len(a) if a == b else '%d and %d bytes, first difference at %d: %r / %r' % (len(a), len(b), i, a[max(0, i - 20):i + 30], b[max(0, i - 20):i + 30])


# ---- the report -----------------------------------------------------------------------------------------------------------------------------------
def value(s, label, mono):
    """(text, attributes) of the value beside `label`; None when the label is not there in the label colour"""
    at = s.where(label, {LABEL[mono]})
    if at is None: return None
    r, c = at; c = 17 if c < 40 else 57
    cells = [s.cell(r, x) for x in range(c, 40 if c == 17 and s.cell(r, 40)[0] != ' ' and s.cell(r, 39)[0] == ' ' and s.attr(r, 40) == LABEL[mono] else 80)]
    t = ''.join(x for x, _ in cells)
    return ' '.join(t.split()), {a for x, a in cells if x not in ' \0'}


def report(r):
    """what the report says against what COM1 was told and what the BIOS data area holds"""
    s, m, mono = r.screen(), r.m, int(r.mono); com = r.com().decode('latin1'); w = lambda a: int.from_bytes(m.mem(a, 2), 'little')
    one = lambda pat: (re.findall(pat, com) or ['?'])[-1]
    cap = lambda t: t[:1].upper() + t[1:]
    want = {'Base memory': one(r'Conventional memory: (\d+ KB)'), 'Extended memory': one(r'Extended memory \(sized\): (\d+ KB)'), 'Memory test': one(r'Memory test \(Quick\): (\d+ KB OK)') + ' (quick)',
            'Chipset': cap(one(r'Chipset: ([^\r]+)')), 'CMOS settings': cap(one(r'CMOS settings (\w+)')),
            'Serial ports': ' '.join('%X' % w(0x400 + 2 * i) for i in range(4) if w(0x400 + 2 * i)) or 'None',
            'Parallel ports': ' '.join('%X' % w(0x408 + 2 * i) for i in range(3) if w(0x408 + 2 * i)) or 'None', 'Boot order': 'C: then A:'}
    bad = [(k, 'shown, though there is none') for k in ('Hard disk 1', 'CD/Zip master', 'CD/Zip slave') if not s.lacks(k)]
    if s.cell(s.where('Boot order', {LABEL[mono]})[0] + 1, 0)[0] != '\xc4': bad.append('no rule under the last row')
    for k, v in want.items():
        g = value(s, k, mono)
        if g is None or g[0] != v or g[1] != {VALUE[mono]}: bad.append((k, v, g))
    hd = value(s, 'Hard disk 0', mono)
    if hd is None or hd[0] != one(r'Hard disk 0: ([^\r]+)') + ' ATA DISK MODEL': bad.append(('Hard disk 0', hd))
    bad += grid(s, mono)
    return not bad, bad or '%d values' % (len(want) + 1)


LABELS = ('Atlas 286 BIOS', 'Processor', 'Coprocessor', 'Chipset', 'Base memory', 'Extended memory', 'Memory test', 'Floppy A', 'Floppy B', 'Hard disk 0')
LAST = ('Serial ports', 'Parallel ports', 'Boot order', 'CMOS settings')


def grid(s, mono):
    """[] when every label starts in column 0 or 40, every value in 17 or 57, and one blank row parts the groups"""
    L = {k: s.where(k, {LABEL[mono]}) for k in LABELS[1:] + LAST}; bad = [(k, p) for k, p in L.items() if p is None or p[1] not in (0, 40)]
    if bad: return bad
    text = lambda r, a, b: ''.join(s.cell(r, c)[0] for c in range(a, b))
    bad = [(k, 'value column', text(r, c, c + 40)) for k, (r, c) in L.items() if text(r, c + len(k), c + 17).strip() or text(r, c + 17, c + 18) == ' ']
    used = sorted({r for r, _ in L.values()}); extra = used[-1] - used[0] - 10         # rows of more drives
    want = [0, 1, 3, 4, 6, 7, 9 + extra, 10 + extra]
    return bad + ([] if [r - used[0] for r in used] == want and all(not text(used[0] + r, 0, 80).strip() for r in (2, 5, 8 + extra)) else [('the groups', used)])


def stays(im, ide, extra):
    """the names are drawn once: where they are when the memory test starts is where they are at the end; a drive in `extra` ((label, value) ...) gets a row under hard disk 0;
    the last group is not there before the drives are known"""
    was = []; r = Run(im, ide=ide, at='mon_window', spoil=lambda r: was.append(r.screen())); s = r.screen(); any_ = set(range(256))
    at = [{k: x.where(k, any_) for k in LABELS} for x in (was[0], s)]; n = at[0]['Hard disk 0'][0] + 1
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
    r = Run(im); ok = r.go('mon_window'); s = r.screen()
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
    r.go('mon_window'); uc.hook_del(h)
    return last[0]                              # POST sets the tick count from the clock again after the window


# ---- the boot menu --------------------------------------------------------------------------------------------------------------------------------
def pick(im, keys):
    """what the menu chose (BOOT_SEL), and the screen before and after it"""
    r = Run(im); r.keys('F'); ok = r.go('mon_window', 'mn_sel'); up = r.screen(); before = None
    r.keys(keys); done = r.go('mon_window')
    return ok and done, sel(r), up, r


def sel(r):
    return priv(r)[equ('BOOT_SEL')]


def equ(n):
    return int(re.search(r'^%s\s+equ\s+(\w+)' % n, (ROOT / 'src/core/priv.inc').read_text(encoding='utf-8'), re.M).group(1), 0)


def priv(r):
    return bytes(r.m.mem(639 * 1024, 0x400))         # PRIV_KB (src/core/priv.inc)


def menu_back(im):
    """Esc: the screen is the one from before the menu, but for the hint that Shift holds it and the cursor's line"""
    a = Run(im); a.go('mon_window'); ok, _, up, b = pick(im, 'X')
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
    bad = {b: v[1] for b, v in B.items() if not v[1] or not name_ok(*v) or len('ROM for ' + v[1]) > 45}
    row('every board: the title says what the ROM is for, and "untested" exactly where board.json does', len(B) > 0 and not bad, bad or '%d boards' % len(B))
    some = next(v for v in B.values() if v[0].startswith('UNTESTED'))
    red('a board that hides that it is untested', name_ok(some[0], some[1].replace(' (untested)', '')))


def halted(im, ax):
    """an NMI with port 61h saying AX, on a full screen: the text, what to try under it, both whole on the last rows"""
    r = Run(im, at='mon_window'); m = r.m; uc = m.uc; n = len(r.com())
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


# every setting v0.93 had: (CMOS register, its bits); the clock fields are whole registers. A setting may move to another page, never go
SET93 = {(0x10, 0xF0), (0x10, 0x0F), (0x39, 0xFF), (0x3A, 0xFF), (0x3B, 1), (0x3B, 2), (0x3B, 4), (0x3B, 8), (0x3C, 0xFF), (0x3D, 1), (0x3D, 2), (0x3D, 0x0C),
         (0x3D, 0x30), (0x3D, 0x40), (0x3D, 0x80)} | {(r, 'clock') for r in (8, 7, 9, 4, 2, 0)}


def settings(im):
    """the field tables as they are in the ROM -> what is missing of SET93, the names of the pages, two items on one line"""
    img, syms = im
    w = lambda a: img[a] | img[a + 1] << 8
    got, names, twice, p = set(), [], [], syms['pages']
    for n in range(4):
        t, cnt, f = (w(p + n * 6 + k) for k in (0, 2, 4)); lines = []
        names.append(mkhelp.expand(bytes(img[t:img.index(0, t)])).decode())
        for i in range(cnt):
            kind, reg, mask, place = img[f + i * 8 + 2:f + i * 8 + 6]
            if kind < 2: got.add((reg, 'clock' if kind else mask))
            if w(f + i * 8): lines.append(place & 15)
        if lines != sorted(set(lines)): twice.append(names[-1])
    return SET93 - got, names, twice


CHIPSETS = {'pb686': 'TI TACT82000', 'ibm5170': 'none (discrete board)'}        # the boards whose chipset cannot be read: what each was built for


def fixed_chipsets():
    """the Chipset line of every board that prints a fixed text: "discrete board" only where the board has no chipset"""
    got = {}
    for f in sorted((ROOT / 'boards').glob('*/profile.inc')):
        t = f.read_text(encoding='utf-8')
        if re.search(r'src/chipset/(discrete|tact82000)/', t):
            m = re.search(r'Chipset: ([^\r]+)\r', bytes(build((), board=f.parent.name)[0]).decode('latin1')); got[f.parent.name] = m and m.group(1)
    return got


def main():
    im, plain = image(), image('-DM20_NO_UI')
    for n, kw in CASES.items():
        row('COM1 gets the 0.93 text, byte for byte: %s' % n, *com1(im, plain, kw))
    row('COM1 gets the 0.93 text, byte for byte: boot menu, Esc', *com1(im, plain, {}, 'FX'))
    row('COM1 gets the 0.93 text, byte for byte: boot menu, 2', *com1(im, plain, {}, 'F2'))
    red('BUG_M20_HUSH (lines in the report skip COM1)', *com1(image('-DBUG_M20_HUSH'), plain, {}))
    for mono in (False, True):
        r = Run(im, mono=mono, at='mon_window'); row('the report says what POST found, %s' % ('monochrome' if mono else 'colour'), *report(r))
        r = Run(im, mono=mono, bad=True, at='mon_window'); row('a warning is under the report and marked, %s' % ('monochrome' if mono else 'colour'), *warned(r))
    two, cd = (lambda: AtaIde(AtaDev(4096), AtaDev(8192))), (lambda: AtaIde(AtaDev(4096), Dev('cd', bytes(2048 * 40), 'ATLAS CD MODEL')))
    row('no row of the report moves while POST runs: one disk', *stays(im, None, ()))
    row('no row of the report moves while POST runs: two disks', *stays(im, two(), (('Hard disk 1', 'MB'),)))
    row('no row of the report moves while POST runs: a disk and a CD drive', *stays(im, cd(), (('CD/Zip slave', 'ATLAS CD MODEL'),)))
    red('BUG_M20_JUMP (a row goes at the end of POST)', *stays(image('-DBUG_M20_JUMP'), None, ()))
    red('BUG_M20_HIDE (a warning taken off the screen)', *warned(Run(image('-DBUG_M20_HIDE'), bad=True, at='mon_window')))
    row('only these lines are kept for COM1: each says a check passed or a disk is absent, or what the report shows itself', hidden() == ['s_a20ok', 's_cmos_ok', 's_extinit', 's_flt', 's_hd0', 's_kbrok', 's_sfheld', 's_spdfast', 's_spdlost', 's_spdslow'], hidden())
    row('screen cleared in the middle of POST: plain lines from there on', *wiped(im))
    red('BUG_M20_NOLOOK (values land on a cleared screen)', *wiped(image('-DBUG_M20_NOLOOK')))
    row('the report is still there when the boot starts', *lingers(im))
    n = held(im); row('a Shift key holds the screen, 60 seconds at most', 1080 <= n <= 1140, '%d ticks' % n)
    n = held(image('-DBUG_M20_HOLDCAP')); red('BUG_M20_HOLDCAP (no end to it)', 1080 <= n <= 1140, '%d ticks' % n)
    a = {k: pick(im, k)[:2] for k in ('1', '2', 'E', 'DE', 'UE', 'DDE', 'X')}
    row('menu: Enter takes the marked one, Down and Up go round, Esc takes none', all(v[0] for v in a.values()) and a['E'] == a['1'] and a['DE'] == a['UE'] == a['2'] and a['DDE'] == a['1'] and a['1'] != a['2']
        and a['X'][1] == 0, a)
    b = {k: pick(image('-DBUG_M20_MNPICK'), k)[:2] for k in ('2', 'DE')}
    red('BUG_M20_MNPICK (Enter always boots the first)', b['DE'] == b['2'], b)
    row('menu: the screen is put back', *menu_back(im))
    red('BUG_M20_NOREST (the box stays)', *menu_back(image('-DBUG_M20_NOREST')))
    lost, names, twice = settings(im)
    row('Setup has every setting 0.93 had, one item to a line', not lost and not twice, (lost, twice))
    row('Exit is the last page', names == ['Standard', 'Advanced', 'Drives', 'Exit'], names)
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
