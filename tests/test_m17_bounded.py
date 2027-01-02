# SPDX-License-Identifier: MIT
"""M17 B1-11 (SAFEHW SH-3 lineage, D88): every timeout and poll loop is bounded. Under Unicorn (evidence U, a model; nothing here ran on iron).
Usage: python tests/test_m17_bounded.py   (builds pb686 and 86box-neat, then the REDs; `PASS RED ...` = that build failed the named checks, as it must)
Inventory: docs/M17-B1-11-LOOP-INVENTORY.md (63 rows; the six UNBOUNDED ones; this suite covers the five that are fixed).

HOW A HANG IS SEEN. tests/harness.py has no wall clock: every routine runs under an instruction budget (Machine.call(max_insn=N), the way tests/test_m13_tierb.py T4
sees a dead-timer hang). A routine "returned" when the CPU stands on the harness return stub afterwards; a routine that is still looping stands anywhere else.
The harness delivers no IRQ 0: the BDA tick 40:6C stays where POST left it unless a model moves it. That IS the dead-timer fault. Each site below is run with the
tick frozen (the fault) and with a model that moves it (the control: the wait must still last as long as it is meant to).

sites (inventory rows), each on pb686 and 86box-neat:
  D1  post_setup_hook (row 50), the "Press DEL" window: frozen tick -> returns (no key, no Setup)           control C1: live tick, the window lasts >= 27 ticks and returns
  D2  mon_window (row 48), the COM1 break-in window: frozen tick -> returns, nothing sent                  control C2: live tick, lasts >= its budget (5 ticks quick POST)
  D3  mgetc_t (row 49), a monitor byte with a 36-tick timeout: frozen tick -> returns CF = 1               control C3: live tick, CF = 1 after >= 36 ticks; a byte waiting -> CF = 0 and the byte
  D4  fd_spin (row 33), the floppy spin-up wait: frozen tick -> returns                                    control C4: live tick, returns only after the motor has run its ticks
  D5  atapi_cmd .phase (row 41), a device that keeps DRQ set with byte count 0 -> returns CF = 1, AH = 80h
  D6  atapi_cmd .phase, a device that keeps offering 1-word blocks for ever -> returns CF = 1, AH = 80h    control C5: a real 32-sector READ(10) (32 phases) completes, data intact
  D0  the detector: a routine known to be bounded (rtc_uip with a stuck RTC) returns under the same budget
REDs (each must FAIL the checks named; the controls must keep passing):
  -DM17_NO_BOUNDED          the M16 code: D1-D6 fail (the routine is still looping when the budget ends)
  -DBUG_M17_BOUNDED_TINY    the bounds are there but far too small (8 passes; 4 DRQ phases; fd_spin gives up after one delay): C1-C5 fail, so a control is not decoration
"""
import sys, collections
sys.path.insert(0, 'tests')
from harness import *
from priv import PH
import test_m11_serial as S
from atapi_model import Ide, Dev

tally = collections.Counter()
# Instruction budgets (Unicorn runs 0.5-2 M instructions a second with the port hooks). Each is about 2-3x what the FIXED code needs to finish its worst case
# (65,536 stalled passes of 20-45 instructions; 2 x 65,536 passes of 6 for fd_delay; 4096 DRQ phases of about 25), so a hang is a budget spent, not a slow pass.
# BUDGET_DEL is 14 M since 0.95: with IRQ 0 dead the Del window needs 9 to 12 M on pb686; the planted hang still runs out of it.
BUDGET_DEL, BUDGET_MON, BUDGET_GETC, BUDGET_SPIN, BUDGET_ATAPI = 14_000_000, 5_000_000, 2_500_000, 3_000_000, 3_000_000
RESULTS = {}                                    # check id -> bool, filled while a build is judged
def check(cid, name, ok, msg=''):
    RESULTS[cid] = bool(ok)
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', cid, name, '|', msg)
    return bool(ok)

def at_stub(m):
    return (m.uc.reg_read(UC_X86_REG_CS) << 4) + m.uc.reg_read(UC_X86_REG_EIP) == 0xF0000 + m.stub

def tick(m):
    return int.from_bytes(m.mem(0x46C, 2), 'little')

def regs(m, **kw):
    names = dict(ax=UC_X86_REG_AX, bx=UC_X86_REG_BX, cx=UC_X86_REG_CX, dx=UC_X86_REG_DX, si=UC_X86_REG_SI, di=UC_X86_REG_DI, ds=UC_X86_REG_DS, es=UC_X86_REG_ES, bp=UC_X86_REG_BP)
    for k, v in kw.items():
        m.uc.reg_write(names[k], v)

def call(m, sym, budget, **kw):
    """run `sym` for at most `budget` instructions; -> (returned, AX, CF)"""
    regs(m, **kw)
    try:
        m.call(sym, max_insn=budget)
    except UcError as e:
        print('ERR', sym, e)
        return False, 0, 0
    return at_stub(m), m.uc.reg_read(UC_X86_REG_AX), m.uc.reg_read(UC_X86_REG_EFLAGS) & 1

class Ticker:
    """moves the BDA tick (40:6C) by one every `every` reads of it: a living IRQ 0 as far as the polling loops can tell"""
    def __init__(self, m, every):
        self.m, self.n, self.every = m, 0, every
        m.uc.hook_add(UC_HOOK_MEM_READ, self.hook, None, 0x46C, 0x46D)
    def hook(self, uc, access, addr, size, value, ud):
        if addr != 0x46C:
            return
        self.n += 1
        if self.n % self.every == 0:
            uc.mem_write(0x46C, ((tick(self.m) + 1) & 0xFFFF).to_bytes(2, 'little'))

class KeyTick(Machine):
    """the plain machine plus a tick that moves once per 100 INT 16h calls (the Del window polls INT 16h AH=1 each pass)"""
    keys = 0
    def _intr(self, uc, intno, ud):
        if intno == 0x16:
            self.keys += 1
            if self.keys % 100 == 0:
                uc.mem_write(0x46C, ((tick(self) + 1) & 0xFFFF).to_bytes(2, 'little'))
        super()._intr(uc, intno, ud)

class FrozenUart(S.M11):
    """the M11 UART model without its tick: LSR reads as 'transmitter empty, no data' and nothing ever moves 40:6C"""
    def _in(self, uc, port, size, ud):
        u, r = self._find(port)
        if u is not None and r == 5 and not u.rx:
            return 0x60
        return super()._in(uc, port, size, ud)

def floppy_cmos():
    c = cmos_default(); c[0x10] = 0x40; fix_sums(c)     # drive A: 1.44 MB
    return c

def booted(img, syms, cls=Machine, cmos=None, **kw):
    m = cls(img, syms, cmos if cmos is not None else cmos_default(), ram_kb=640, **kw)
    m.add_card(0x3D4)
    m.boot(0xF0000 + syms['post_setup_hook'], max_insn=40_000_000)
    m.syms = syms
    return m

def uart_boot(img, syms, cls, rx=b''):
    u = S.Uart(0x3F8, '8250')
    m = cls(img, syms, cmos_default(), ram_kb=640, uarts=[u])
    m.add_card(0x3D4)
    m.boot(0xF0000 + syms['post_setup_hook'], max_insn=40_000_000)
    u.tx.clear(); u.rx[:] = list(rx)
    return m, u

def suite(B, board):
    img, syms = B
    tag = '[%s]' % board
    # ---- D0 the detector
    m = booted(img, syms)
    m.uc.mem_write(0x46C, b'\0\0')
    r, ax, cf = call(m, 'rtc_uip', 3_000_000, ds=0x40)
    check('D0', '%s detector: rtc_uip (65,536 polls, bounded) returns under the budget used below' % tag, r, 'returned=%s' % r)

    # ---- D1 / C1 the Del window
    m = booted(img, syms)
    t0 = tick(m)
    r, ax, cf = call(m, 'post_setup_hook', BUDGET_DEL)
    check('D1', '%s post_setup_hook with IRQ 0 dead (tick frozen at %04X), no key: the Del window ends and POST goes on' % (tag, t0), r and tick(m) == t0, 'returned=%s tick=%04X' % (r, tick(m)))
    m = booted(img, syms, KeyTick)
    t0 = tick(m)
    r, ax, cf = call(m, 'post_setup_hook', BUDGET_DEL)
    dt = (tick(m) - t0) & 0xFFFF
    check('C1', '%s post_setup_hook with a living tick: the window lasts at least 27 ticks (the "about 1.5 s" of the source) and then returns' % tag, r and 27 <= dt <= 29, 'returned=%s ticks elapsed=%d' % (r, dt))

    # ---- D2 / C2 the monitor break-in window
    m, u = uart_boot(img, syms, FrozenUart)
    t0 = tick(m)
    r, ax, cf = call(m, 'mon_window', BUDGET_MON)
    check('D2', '%s mon_window with IRQ 0 dead and a silent COM1: the break-in window ends, nothing is sent' % tag, r and tick(m) == t0 and not u.tx, 'returned=%s sent=%d bytes' % (r, len(u.tx)))
    m, u = uart_boot(img, syms, S.M11)
    t0 = tick(m)
    r, ax, cf = call(m, 'mon_window', BUDGET_MON)
    dt = (tick(m) - t0) & 0xFFFF
    want = 5 if m.cmos[0x3A] == 0 else 18
    check('C2', '%s mon_window with a living tick: the window lasts its %d ticks (CMOS 3Ah = %02X) and returns' % (tag, want, m.cmos[0x3A]), r and want <= dt <= want + 2, 'returned=%s ticks elapsed=%d' % (r, dt))

    # ---- D3 / C3 mgetc_t
    m, u = uart_boot(img, syms, FrozenUart)
    t0 = tick(m)
    r, ax, cf = call(m, 'mgetc_t', BUDGET_GETC, ds=0)
    check('D3', '%s mgetc_t with IRQ 0 dead and nothing received: the 2 s wait ends as a timeout (CF = 1)' % tag, r and cf == 1, 'returned=%s CF=%d' % (r, cf))
    m, u = uart_boot(img, syms, S.M11)
    t0 = tick(m)
    r, ax, cf = call(m, 'mgetc_t', BUDGET_GETC, ds=0)
    dt = (tick(m) - t0) & 0xFFFF
    m2, u2 = uart_boot(img, syms, S.M11, rx=b'Q')
    r2, ax2, cf2 = call(m2, 'mgetc_t', BUDGET_GETC, ds=0)
    check('C3', '%s mgetc_t with a living tick: CF = 1 after at least 36 ticks; with a byte waiting: CF = 0 and AL = the byte' % tag,
          r and cf == 1 and dt >= 36 and r2 and cf2 == 0 and ax2 & 255 == ord('Q'), 'timeout: returned=%s CF=%d ticks=%d; byte: returned=%s CF=%d AL=%02X' % (r, cf, dt, r2, cf2, ax2 & 255))

    # ---- D4 / C4 fd_spin
    FD_MST = PH('FD_MST')
    m = booted(img, syms, cmos=floppy_cmos())
    m.uc.mem_write(FD_MST, m.mem(0x46C, 2))                 # drive A's motor started "now"
    t0 = tick(m)
    r, ax, cf = call(m, 'fd_spin', BUDGET_SPIN, ds=0x40, bx=0, ax=8)
    check('D4', '%s fd_spin (write class, 1.0 s) with IRQ 0 dead: the spin-up wait ends instead of waiting for a tick that never comes' % tag, r and tick(m) == t0, 'returned=%s tick=%04X' % (r, tick(m)))
    m = booted(img, syms, cmos=floppy_cmos())
    m.uc.mem_write(FD_MST, m.mem(0x46C, 2))
    Ticker(m, 200)
    t0 = tick(m)
    r, ax, cf = call(m, 'fd_spin', BUDGET_SPIN, ds=0x40, bx=0, ax=8)
    dt = (tick(m) - t0) & 0xFFFF
    check('C4', '%s fd_spin with a living tick: it returns only once the motor has run 1.0 s (8 x 125 ms = at least 19 ticks of 54.925 ms)' % tag, r and dt >= 19, 'returned=%s ticks elapsed=%d' % (r, dt))

    # ---- D5 / D6 / C5 atapi_cmd
    def atapi_run(ide, packet, cx, budget, es=0x1000):
        m = Machine(img, syms, cmos_default(), ram_kb=640)
        m.ide = ide
        m.add_card(0x3D4)
        m.boot(0xF0000 + syms['post_setup_hook'], max_insn=40_000_000)
        m.syms = syms
        m.uc.mem_write(0x300 + 0x80, packet)               # the packet in the stack segment (the harness call() uses SS = 30h)
        r, ax, cf = call(m, 'atapi_cmd', budget, ds=0x40, es=es, di=0, dx=0, cx=cx, si=0x80)
        return m, r, ax, cf
    media = bytes((i * 7 + 3) & 255 for i in range(64 * 2048))
    class ZeroCount(Ide):
        def _exec(self):                                   # a device that took the packet and then shows DRQ with byte count 0 for ever
            self.log.append(('pkt', bytes(self.pk)[0], bytes(self.pk)))
            self.status, self.state, self.seccnt, self.bcl, self.bch, self.out = 0x58, 'dout', 2, 0, 0, bytearray()
    class Endless(Ide):
        def _exec(self):                                   # ... or keeps offering a block of one word, for ever
            self.log.append(('pkt', bytes(self.pk)[0], bytes(self.pk)))
            self.status, self.state, self.seccnt, self.bcl, self.bch, self.out = 0x58, 'dout', 2, 2, 0, bytearray()
            self.blk_left = 2
        def _block(self):
            self.out = bytearray(b'\xAA\x55' * 1)
            self.blk_left, self.bcl, self.bch, self.status, self.state = 2, 2, 0, 0x58, 'dout'
    tur = bytes(12)                                        # TEST UNIT READY
    ide = ZeroCount(master=Dev('cd', media), busy_reads=0)
    m, r, ax, cf = atapi_run(ide, tur, 0, BUDGET_ATAPI)
    d5 = r and cf == 1 and ax >> 8 == 0x80
    check('D5', '%s atapi_cmd against a device that keeps DRQ set with byte count 0: the command fails with timeout (CF = 1, AH = 80h), it does not loop' % tag, d5, 'returned=%s CF=%d AH=%02X' % (r, cf, ax >> 8))
    ide = Endless(master=Dev('cd', media), busy_reads=0)
    m, r, ax, cf = atapi_run(ide, tur, 0, BUDGET_ATAPI)
    d6 = r and cf == 1 and ax >> 8 == 0x80
    check('D6', '%s atapi_cmd against a device that offers 1-word blocks for ever: the command fails with timeout (CF = 1, AH = 80h)' % tag, d6, 'returned=%s CF=%d AH=%02X' % (r, cf, ax >> 8))
    ide = Ide(master=Dev('cd', media, maxblk=2048))
    n = 32
    rd = bytes([0x28, 0, 0, 0, 0, 2, 0, 0, n, 0, 0, 0])      # READ(10), LBA 2, 32 sectors: 32 DRQ phases of 2048 bytes
    m, r, ax, cf = atapi_run(ide, rd, 0xFFFF, 12_000_000)
    got = m.mem(0x10000, 0xFFFF)
    check('C5', '%s atapi_cmd, a real 32-sector READ(10) in 32 DRQ phases: completes (CF = 0) with the data intact; the phase bound is not in its way' % tag,
          r and cf == 0 and got == media[2 * 2048:2 * 2048 + 0xFFFF], 'returned=%s CF=%d data ok=%s' % (r, cf, got == media[2 * 2048:2 * 2048 + 0xFFFF]))

ALL = ('D0', 'D1', 'C1', 'D2', 'C2', 'D3', 'C3', 'D4', 'C4', 'D5', 'D6', 'C5')
def run_red(defs, board, must_fail, label):
    global RESULTS
    saved = (collections.Counter(tally), RESULTS)
    RESULTS = {}
    print('---- RED build %s on %s' % (defs, board))
    suite(build(('-DATLAS_MONITOR',) + tuple(defs), board=board), board)
    res = RESULTS
    tally.clear(); tally.update(saved[0]); RESULTS = saved[1]
    miss = [c for c in must_fail if res.get(c, False)]
    print('PASS RED' if not miss else 'FAIL RED', label, board, 'caught %s' % ','.join(c for c in must_fail if not res.get(c, False)) + ('' if not miss else ' | NOT CAUGHT: %s' % ','.join(miss)))
    return not miss

if __name__ == '__main__':
    boards = ('pb686', '86box-neat')
    for b in boards:
        print('---- good build', b)
        suite(build(('-DATLAS_MONITOR',), board=b), b)      # 0.96: D2-D3 are the monitor's waits, a build option
    good_fails = tally['FAIL']
    missed = []
    for b in boards:
        if not run_red(('-DM17_NO_BOUNDED',), b, ('D1', 'D2', 'D3', 'D4', 'D5', 'D6'), '-DM17_NO_BOUNDED'): missed.append(('M17_NO_BOUNDED', b))
        if not run_red(('-DBUG_M17_BOUNDED_TINY',), b, ('C1', 'C2', 'C3', 'C4', 'C5'), '-DBUG_M17_BOUNDED_TINY'): missed.append(('TINY', b))
    print('RESULT good builds: %d PASS, %d FAIL; REDs missed: %s' % (tally['PASS'], good_fails, missed or 'none'))
    sys.exit(1 if good_fails or missed else 0)
