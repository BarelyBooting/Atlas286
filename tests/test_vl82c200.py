# SPDX-License-Identifier: MIT
"""The VLSI VL82C200 series body (src/chipset/vl82c200) and its ops, under Unicorn, on a model written from the VLSI data manual (VL82C201, VL82C202).
python tests/test_vl82c200.py [board ...]   (default: every board whose profile names the vl82c200 body)   Exit 0 all PASS, 1 any FAIL, 2 could not run.
Evidence label U: a model, not iron, and the ONLY evidence there is: no emulator has this chipset and no board has run this code. Model and firmware come from the
same book, so this cannot show that the book is right.

THE MODEL is tests/test_strapped.py's, with the memory of Figure 1 (p. 4-120) and port A, 92h: bits 0 and 1, bits 7-2 read low, cleared on reset (p. 4-118) but not on a CPU reset
(RESET comes from POWERGOOD, p. 4-94, 4-115: the split is INFERRED); A20 passes when either gate is open (p. 4-115); the CPU is reset when SWRST, bit 0 OR the keyboard
controller's line, goes from low to high (p. 4-94, 4-116), so a set bit 0 hides the keyboard controller's reset. The fallback, a CPU shutdown, is not modelled: it also
resets the CPU (p. 4-94), so on the chip a hidden pulse costs Atlas a delay; a program that has no such fallback hangs. The shadow registers at 9Fh (p. 4-119): eight
writes in a row unlock them, the ninth is the read enable register, the tenth the write protect register; any I/O read or a write elsewhere starts the count again. Bit
n is the 64 KB block at (0Ah + n)0000h. They survive a CPU reset, as 92h. Read enable bit 2 hides the video ROM behind RAM (zeros here). NOT MODELLED: the other blocks.

S1 cold start with every strap code: sizes, 92h not written   S2 no RAM: F3h   S3 warm start, plain and with 92h = 1, 2, 3 left by a program
S4 resume (CMOS 0Fh = 0Ah), plain and after a port 92h reset: bit 0 cleared, bit 1 kept, RAM unchanged   S5 cpu_reset_post with A20 closed
S9 warm start with shadow RAM left on: both registers 0, the video ROM is found   S10 a resume and a cold start: 9Fh not written / left at 0
S6 after a port 92h reset, both ways of resetting the CPU work again   S7 kbc_a20 closes A20 that 92h opened, and opens it   S8 no port 92h (FFh): never written
RED (scratch copies): R1 no CS_EARLY; R2 no CS_A20_PRE; R3 no CS_RESET_PRE; R4 bit 1 dropped at the start; R5 no test for FFh; R6 bit 0 set on a close;
R7 no CS_QUIET; R8 nine writes to 9Fh; R9 an I/O read between them; R10 no test for FFh before 9Fh."""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import test_strapped
from test_strapped import *


class V202(Strapped):
    def __init__(self, *a, shadow=(0, 0), **k):
        self.rer, self.wpr = shadow
        self.n9f, self.w9f = 0, 0
        super().__init__(*a, **k)
    def _in(self, uc, port, size, ud):
        self.n9f = 0
        return super()._in(uc, port, size, ud)
    def _out(self, uc, port, size, val, ud):
        if port != 0x9F or self.p92 is None:
            self.n9f = 0
            return super()._out(uc, port, size, val, ud)
        self.w9f += 1; self.n9f += 1
        if self.n9f == 9:
            self.rer = val & 0x3F
            self.fake_vga()
        elif self.n9f == 10:
            self.wpr, self.n9f = val & 0x3F, 0
    def fake_vga(self):
        super().fake_vga()
        if self.rer & 4:
            self.uc.mem_write(0xC0000, bytes(512))
test_strapped.Strapped = V202         # run() and what is built on it use this model

# Figure 1, p. 4-120: (RAMSEL2-0, SHDWRAMMAP) -> (KB from 0, KB from 1 MB). 000 and 100 are test mode (p. 4-119)
FIG1 = {(1, 0): (512, 0), (2, 0): (640, 384), (2, 1): (640, 0), (3, 0): (640, 1408), (3, 1): (640, 1024), (5, 0): (640, 1408), (5, 1): (640, 1024),
        (6, 0): (640, 3456), (6, 1): (640, 3072), (7, 0): (640, 7552), (7, 1): (640, 7168)}
def shut(m): return (m.rer, m.wpr) == (0, 0)
def shd(m): return 'read enable %02X, write protect %02X, %d writes to 9Fh; %s' % (m.rer, m.wpr, m.w9f, say(m))
def clean(m): return not m.touched and not any(w & 1 or w & 0xFC for _, w in m.w92)


def again(b, how):               # POST started by a program's port 92h reset; then a CPU reset, by port 92h or by the keyboard controller
    m = run(b, BIG, p92=1, sysflag=True)
    m.first = m.hang
    m.latch, m.reset_req, m.a20 = m.p92 & 1, False, True
    m._out(m.uc, *((0x92, 1, m.p92 | 1) if how == '92h' else (0x64, 1, 0xFE)), None)
    return m


def a20(b, al, kbc):
    m = run(b, BIG, p92=0)
    m.a20, m.p92, m.w92 = kbc, 2, []
    m.uc.reg_write(UC_X86_REG_AX, al)
    m.call('kbc_a20', max_insn=5_000_000)
    return m


def main():
    boards = sys.argv[1:] or boards_of('vl82c200')
    if not boards:
        check('population: a board with the vl82c200 body', False, 'none', cnr=True)
    ops, post = 'src/chipset/vl82c200/ops.inc', 'src/core/post.asm'
    gone = lambda op: (r'^        %s\b[^\n]*\n' % op, '')
    for bd in boards:
        B = build_all(bd, dict(shipped=(), r1=(post, gone('CS_EARLY')), r2=('src/core/m9b.asm', gone('CS_A20_PRE')), r3=('src/core/at.asm', gone('CS_RESET_PRE')),
                               r4=(ops, (r'^        and al, 0xFE$', '        and al, 0xFC')), r5=(ops, (r'^        je %%x\n(        test al, 1)$', r'        nop\n\1')),
                               r6=(ops, (r'^        and al, 0xFC$', '        and al, 0xFC\n        or al, 1')),
                               r7=(post, gone('CS_QUIET')), r8=(ops, (r'^        mov cx, 10$', '        mov cx, 9')),
                               r9=(ops, (r'^(        out 0x9F, al)$', r'\1\n        in al, 0x61\n        xor al, al')),
                               r10=(ops, (r'^        je %%x\n(        push cx)$', r'        nop\n\1'))))
        if not B:
            continue
        s = B['shipped']
        for (st, sh), size in FIG1.items():
            m = run(s, size, p92=0)
            check('S1 %s: RAMSEL %d, shadow strap %d gives %d KB base, %d KB extended; 92h not written' % (bd, st, sh, *size),
                  cold(m, size) and not m.w92 and 'VLSI VL82C200 series (untested)' in m.text, say(m))
        m = run(s, (0, 0), p92=0)
        check('S2 %s: no RAM: POST halts at F3h' % bd, not m.done and getattr(m, 'last_post', 0) == 0xF3 and clean(m), say(m))
        for v in range(4):
            m = run(s, BIG, p92=v, sysflag=True, ram=PLAIN)
            check('S3 %s: warm start with 92h = %d' % (bd, v), warmed(m, BIG) and clean(m) and m.p92 == 0, say(m))
            m = resume(s, p92=v)
            check('S4 %s: resume 0Ah with 92h = %d: bit 0 cleared, bit 1 kept, all RAM unchanged' % (bd, v), m.done and m.same and clean(m) and m.p92 == v & 2 and len(m.w92) == (v & 1), say(m))
        m = save(s, p92=0)
        check('S5 %s: cpu_reset_post with A20 closed gives a clean reset' % bd, m.reset_req and not m.hang, say(m))
        for sh in ((0x3F, 0x3F), (0x33, 0x30), (0x04, 0x04), (0, 0)):      # all; the book's own example; the video ROM alone; none
            m = run(s, BIG, p92=0, sysflag=True, ram=PLAIN, shadow=sh)
            check('S9 %s: warm start with shadow registers %02X, %02X: both 0 afterwards, video ROM found' % (bd, *sh), warmed(m, BIG) and clean(m) and shut(m), shd(m))
        m = resume(s, p92=0, shadow=(0x33, 0x30))
        check('S10 %s: a resume keeps the shadow RAM of the program' % bd, m.done and m.same and clean(m) and (m.rer, m.wpr, m.w9f) == (0x33, 0x30, 0), shd(m))
        m = run(s, BIG, p92=0)
        check('S10 %s: cold start: shadow registers 0' % bd, cold(m, BIG) and shut(m) and m.w9f == 10, shd(m))
        for how in ('92h', '8042'):
            m = again(s, how)
            check('S6 %s: after a port 92h reset POST completes and a reset by %s works' % (bd, how), m.done and m.latch == 0 and m.reset_req, say(m))
        m = a20(s, 0, True)
        check('S7 %s: kbc_a20 closes A20 that port 92h held open' % bd, not m.a20on() and clean(m), say(m))
        m = a20(s, 2, False)
        check('S7 %s: kbc_a20 opens A20 through the keyboard controller, port 92h not written' % bd, m.a20 and not m.w92, say(m))
        m = run(s, BIG)          # p92 None: open bus, every touch is recorded
        check('S8 %s: nothing at port 92h (FFh): POST completes, no write' % bd, m.done and m.size == (639, 384) and 'in 92' in m.touched and not [t for t in m.touched if t != 'in 92'], say(m))

        m = again(B['r1'], '8042'); check('RED R1 %s: no CS_EARLY, the keyboard controller cannot reset the CPU' % bd, m.first == 'the reset line is already high' and not m.reset_req, say(m))
        m = a20(B['r2'], 0, True); check('RED R2 %s: no CS_A20_PRE, A20 stays open' % bd, m.a20on(), say(m))
        m = save(B['r3'], p92=0); check('RED R3 %s: no CS_RESET_PRE, the reset does not come' % bd, m.hang == 'reset with A20 closed', say(m))
        m = resume(B['r4'], p92=3); check('RED R4 %s: a program\'s A20 dropped on a resume is seen' % bd, m.done and m.p92 != 2, say(m))
        m = run(B['r5'], BIG); check('RED R5 %s: without the FFh test an empty port is written' % bd, 'out 92' in m.touched, say(m))
        m = a20(B['r6'], 0, True); check('RED R6 %s: bit 0 set on a close is seen' % bd, not clean(m), say(m))
        warm = lambda k: run(B[k], BIG, p92=0, sysflag=True, ram=PLAIN, shadow=(0x3F, 0x3F))
        m = warm('r7'); check('RED R7 %s: no CS_QUIET, shadow RAM stays on and hides the video ROM' % bd, not warmed(m, BIG) and m.vga == 0 and m.rer == 0x3F, shd(m))
        m = warm('r8'); check('RED R8 %s: nine writes leave the write protection' % bd, m.rer == 0 and m.wpr == 0x3F, shd(m))
        m = warm('r9'); check('RED R9 %s: a read between the writes, the registers stay locked' % bd, m.rer == 0x3F and m.wpr == 0x3F and m.w9f == 10, shd(m))
        m = run(B['r10'], BIG); check('RED R10 %s: without the FFh test 9Fh is written on a board without the chip' % bd, 'out 9F' in m.touched, say(m))
    finish()


if __name__ == '__main__':
    main()
