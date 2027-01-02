# SPDX-License-Identifier: MIT
"""POPF on early 80286 steppings.  python tests/test_popf.py [-DM19_NO_POPF] [board ...]   (default: pb686 ibm5170)
Exit 0 all PASS, 1 any FAIL.  With -DM19_NO_POPF the old POPF is back and the P, I and F rows must FAIL (tools/m19_changes.json, RED);
-DBUG_POPF_PMIRET puts the IRET into the protected-mode window and P1, P2 must FAIL.
Evidence label U: a CPU model.  Nothing here ran on a board.

Intel, "80286 (B-2/B-3) Information Sheet", 21 November 1984, item 4: a POPF executed while interrupts are off may let a pending interrupt in, even when
the flags it loads have IF = 0.  So a POPF is safe only when IF is 1 before it, or 1 in the word it loads.
THE MODEL: an interrupt is always pending.  Every POPF the ROM executes with IF = 0 before it and in the word it loads is a FAIL, by routine.  In protected
mode every POPF is one (IF is off in all of Atlas's windows), and so is every IRET: ext_probe's window runs with F000h still in CS, which IRET would load
as a selector.

C1 control: a POPF by hand is caught with IF = 0, and is not with IF = 1 before it or in the word
P1 the whole POST, a cold start up to INT 19h   P2 the same after a warm start   W the POSTs above wrote CMOS inside a protected-mode window, 0Fh included
I1 INT 19h up to the first disk read, called with IF = 0 and with IF = 1
F1 POPF_I (the macro that replaces POPF) gives every flag back, for a caller with IF = 1 and with IF = 0, and leaves SP right
S1 source: the only POPF left in a release are the ones listed in LEFT, each with its reason"""
import sys, re
sys.path.insert(0, 'tests'); sys.path.insert(0, 'tools')
from harness import *
from priv import PH

DEFS = tuple(a for a in sys.argv[1:] if a.startswith('-D'))
BOARDS = [a for a in sys.argv[1:] if not a.startswith('-')] or ['pb686', 'ibm5170']
# (file, routine): why it may stay
LEFT = {('src/core/priv.inc', 'POPF_I'): 'the fallback build (-DM19_NO_POPF)',
        ('src/core/e1diag.asm', '*'): 'a diagnostic build, never a release',
        ('src/storage/ata.inc', 'ata_pch'): 'the SAFEHW scan knows this routine by its exact instructions; an interrupt let in here comes before the port is touched'}
tally = collections.Counter()


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:400], flush=True)


class Popf(Machine):
    def watch(self):
        self.bad, self.pmw = collections.Counter(), []
        rom = bytes(self.uc.mem_read(0xF0000, 0x10000))
        for op, fn in ((0x9D, self._popf), (0xCF, self._iret)):
            for o in range(0x10000):                              # a byte of data or the middle of an instruction is never executed, so its hook never runs
                if rom[o] == op: self.uc.hook_add(UC_HOOK_CODE, fn, None, 0xF0000 + o, 0xF0000 + o)
    def where(self, a):
        return max((v, k) for k, v in self.syms.items() if v <= a - 0xF0000 and '.' not in k)[1]
    def pm(self): return self.uc.reg_read(UC_X86_REG_CR0) & 1
    def _popf(self, uc, a, sz, ud):
        r = self.where(a)
        if self.pm(): self.bad['POPF in protected mode: ' + r] += 1; return
        sp = (uc.reg_read(UC_X86_REG_SS) << 4) + (uc.reg_read(UC_X86_REG_SP) & 0xFFFF)
        new = int.from_bytes(uc.mem_read(sp, 2), 'little')
        if not (uc.reg_read(UC_X86_REG_EFLAGS) | new) & 0x200 and r not in KNOWN: self.bad[r] += 1
    def _iret(self, uc, a, sz, ud):
        if self.pm(): self.bad['IRET in protected mode: ' + self.where(a)] += 1
    def _out(self, uc, port, size, val, ud):
        if port == 0x71 and self.pm(): self.pmw.append(self.cidx & 0x7F)
        return super()._out(uc, port, size, val, ud)


KNOWN = {r for (f, r) in LEFT if r != '*'}
def top(c): return ', '.join('%s x%d' % x for x in c.most_common(12)) or 'none'


def by_hand(m, n, fl, code):
    """run a few bytes placed in free ROM space of the model (place n) with FLAGS = fl -> FLAGS after, SP right"""
    at = m.stub - 0x100 + 8 * n
    m.uc.mem_write(0xF0000 + at, code)
    m.syms['by_hand'] = at
    m.uc.reg_write(UC_X86_REG_EFLAGS, fl)
    m.call('by_hand')
    del m.syms['by_hand']
    return m.uc.reg_read(UC_X86_REG_EFLAGS) & 0xFFF, m.uc.reg_read(UC_X86_REG_SP) == 0x100


def booted(B, cmos, warm):
    m = Popf(*B, cmos, ram_kb=2048)
    m.add_card(0x3D4)
    if 'mon_window' in B[1]: m.uc.mem_write(0xF0000 + B[1]['mon_window'], b'\xC3')          # no timer in the model
    if warm: m.uc.mem_write(0x472, b'\x34\x12')
    m.watch()
    end = 0xF0000 + B[1]['int19']
    cs, ip = m.boot(end, max_insn=200_000_000)
    m.done = (cs << 4) + ip == end
    return m


def board(bd):
    B = build(DEFS, board=bd)
    syms = B[1]
    windows = []
    for tag, warm in (('P1 cold', False), ('P2 warm', True)):
        m = booted(B, cmos_default(), warm)
        windows += m.pmw
        check('%s %s: POST up to INT 19h' % (tag, bd), m.done and not m.bad, top(m.bad) if m.done else 'POST did not get to INT 19h: %s; %s' % (getattr(m, 'err', None), top(m.bad)))
    check('W %s: CMOS writes inside protected mode were seen' % bd, {0x30, 0x31, 0x0F} <= set(windows), ['%02X' % r for r in windows])
    if not m.done: return                                          # no machine to go on with; P1 or P2 has failed

    m.bad.clear()
    got = []
    for i, (fl, word) in enumerate(((2, 2), (0x202, 2), (2, 0x202))):             # push word / popf / cli / ret; each at its own place (the emulator keeps translated code)
        at = m.stub - 0x20 + 8 * i
        m.uc.mem_write(0xF0000 + at, bytes([0x68, word & 255, word >> 8, 0x9D, 0xFA, 0xC3]))
        h = m.uc.hook_add(UC_HOOK_CODE, m._popf, None, 0xF0000 + at + 3, 0xF0000 + at + 3)
        m.syms['by_hand'] = at; m.uc.reg_write(UC_X86_REG_EFLAGS, fl); m.bad.clear(); m.call('by_hand')
        got.append(sum(m.bad.values())); m.uc.hook_del(h)
    m.syms.pop('by_hand', None)
    check('C1 %s: control' % bd, got == [1, 0, 0], 'caught with IF before/loaded 0/0, 1/0, 0/1: %s' % got)

    m.bad.clear()
    end, ok = 0xF0000 + syms['int19.rd1'], True
    for iflag in (0, 1):
        m.uc.reg_write(UC_X86_REG_EFLAGS, 0x202 if iflag else 2); m.uc.reg_write(UC_X86_REG_CS, 0xF000)
        m.uc.emu_start(0xF0000 + syms['int19'], end, 0, 2_000_000)
        ok &= m.uc.reg_read(UC_X86_REG_EIP) == syms['int19.rd1']
    check('I1 %s: INT 19h to the first disk read' % bd, ok and not m.bad, top(m.bad))

    if 'popf_i' not in syms:
        check('F1 %s: POPF_I gives the flags back' % bd, False, 'this build has no popf_i')
    else:
        bad = []
        for i, fl in enumerate((2, 0x202, 0x8D7, 0xAD7, 0x246, 0x403)):
            # push word fl / push cs / call popf_i / ret
            code = bytes([0x68, fl & 255, fl >> 8, 0x0E, 0xE8]); d = (syms['popf_i'] - (m.stub - 0x100 + 8 * i + 7)) & 0xFFFF
            r, sp = by_hand(m, i, 2, code + d.to_bytes(2, 'little') + b'\xC3')
            if r != fl or not sp: bad.append('%03X gave %03X, SP %s' % (fl, r, sp))
        check('F1 %s: POPF_I gives the flags back' % bd, not bad, bad or 'six patterns')


def source():
    left, new = collections.Counter(), []
    for f in sorted((ROOT / 'src').rglob('*')):
        if f.suffix not in ('.asm', '.inc'): continue
        rel, r = f.relative_to(ROOT).as_posix(), ''
        for n, line in enumerate(f.read_text(encoding='utf-8', errors='replace').splitlines(), 1):
            t = line.split(';')[0]
            k = re.match(r'(?:%macro\s+)?([A-Za-z_]\w*)\s*(?::|\s\d+(?:\+)?\s*$)', t)
            if k: r = k.group(1)
            if re.search(r'\bpopf\b', t):
                key = (rel, r) if (rel, r) in LEFT else (rel, '*')
                if key in LEFT: left[key] += 1
                else: new.append('%s:%d (%s)' % (rel, n, r))
    check('S1 source: every POPF left is a listed one', not new and set(left) == set(LEFT), new or (dict(left) if set(left) == set(LEFT) else 'listed but gone: %s' % (set(LEFT) - set(left))))


if __name__ == '__main__':
    source()
    for bd in BOARDS: board(bd)
    print('PASS %d FAIL %d' % (tally['PASS'], tally['FAIL']))
    sys.exit(1 if tally['FAIL'] or not tally['PASS'] else 0)
