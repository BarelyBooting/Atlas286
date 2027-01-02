# SPDX-License-Identifier: MIT
"""M14 E1 under Unicorn (evidence U): an IOCHK NMI after POST leaves a record on COM1 and on screen before the halt.
Usage: python tests/test_m14_e1.py   (builds pb686 and 86box-neat with the default M14_E1_FIX=1, then pb686 with -DM14_E1_FIX=0 = the M13 handler;
`PASS RED ...` = the M13 handler failed the named check, as it must)

THE IRON RECORD (results/pb686-iron-2026-10-11, finding E1; docs/M14-E1.md): M13 halted with FBh (NMI-IO) during the unattended run. The bench host saw
ten minutes of silence on COM1: the POST mirror is off once POST is over, so post_say's POSTERR line is not sent at run time, and the screen said only
"I/O channel check ... system halted". Nothing recorded WHEN it happened, WHAT code was running, or whether the card still held the line.
THE FIX (src/core/m9b.asm nmi_report, behind M14_E1_FIX): before the condition text, one line "NMI: 61h=xx re-armed=yy at ssss:oooo tick hhhhllll" on screen
and on COM1 (mirror switched back on at the CMOS 3Ch rate, UART set to that rate 8N1; 3Ch = 5 = mirror off: screen only); the POSTERR line follows; the halt
policy is unchanged. Atlas's own design: no external authority fixes this line (T7 tag: "Atlas design; port 61h bits per the IBM AT convention").

THE MODEL: tests/test_m13_iochk.NM (B1M + an NMI line: 61h bit 6 latch, NMI delivered when port 70h is written with bit 7 clear while the latch is set and
61h bit 3 is clear) plus a 16550-like UART at 3F8h (scratch and LCR echo, LSR always 60h, THR bytes recorded with the divisor and LCR in force) and an
optional "held" IOCHK line (re-latches whenever 61h is written with bit 3 clear). Not a real chipset: no timing, no real IOCHK source.

checks (each on pb686 and 86box-neat; the M13 handler, -DM14_E1_FIX=0, must FAIL E1-E5 and E7; E6 is a control that both pass):
  E1 one event (pulse): COM1 gets "NMI: 61h=40 re-armed=00 at 0000:<ip> tick <ticks>" and then "POSTERR FB F NMI-IO", in that order
  E2 the line still held: COM1 and the screen say re-armed=40
  E3 the screen shows the detail line and the halt text
  E4 a program left COM1 at divisor 1 and LCR 1Ah: every byte of the report goes out at the CMOS rate (divisor 12, LCR 03h)
  E5 mirror off in Setup (CMOS 3Ch = 5): the detail line is on screen, NOTHING is written to COM1 after POST
  E6 control: the halt is kept: checkpoint FBh and the machine reaches post_fatal (beeps, halt)
  E7 no COM1 (40:00 = 0): no UART access after POST, the detail line is on screen, post_fatal reached
"""
import sys, collections
sys.path.insert(0, 'tests')
from harness import *
from memmodel import B1M, cmos_b1
from screen import Screen, LOG
from test_m13_iochk import NM, PROG, asm

tally = collections.Counter()
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', msg)

COM1 = 0x3F8
TICKS = 0x000AE7CB                                  # a tick count of the size the iron run had (boot 06 monitor: 40:6C = 000AE60C)

class EM(NM):
    """NM + a UART at 3F8h + an optional held IOCHK line. The FBh checkpoint does NOT stop the run (the text after it is what is checked)."""
    def __init__(self, *a, **k):
        self.uart = dict(ier=0, lcr=0, mcr=0, scr=0, dll=0, dlm=0)
        self.tx, self.uart_io, self.line, self.com_present = [], 0, False, True
        super().__init__(*a, **k)
    def _in(self, uc, port, size, ud):
        if COM1 <= port <= COM1 + 7 and self.com_present:
            self.uart_io += 1
            r, u = port - COM1, self.uart
            if r == 0: return u['dll'] if u['lcr'] & 0x80 else 0
            if r == 1: return u['dlm'] if u['lcr'] & 0x80 else u['ier']
            return {2: 0x01, 3: u['lcr'], 4: u['mcr'], 5: 0x60, 6: 0xB0, 7: u['scr']}[r]
        return super()._in(uc, port, size, ud)
    def _out(self, uc, port, size, val, ud):
        val &= 255
        if COM1 <= port <= COM1 + 7 and self.com_present:
            self.uart_io += 1
            r, u = port - COM1, self.uart
            if r == 0:
                if u['lcr'] & 0x80: u['dll'] = val
                else: self.tx.append((val, u['dlm'] << 8 | u['dll'], u['lcr']))
            elif r == 1:
                if u['lcr'] & 0x80: u['dlm'] = val
                else: u['ier'] = val
            elif r in (3, 4, 7): u[{3: 'lcr', 4: 'mcr', 7: 'scr'}[r]] = val
            return
        B1M._out(self, uc, port, size, val, ud)
        if port == 0x70 and not val & 0x80 and self.latch and not self.p61w & 8:
            self.nmi_pending = True
        if port == 0x61 and self.line and not val & 8:
            self.latch = True                              # the card still holds IOCHK: the latch sets again as soon as the check is enabled

    def text(self):
        return bytes(b for b, _, _ in self.tx).decode('latin-1')

TRIGGER = asm('''
        mov al, 0x0D            ; after POST: an ordinary CMOS access with NMI on (what nmi_rest does)
        out 0x70, al
        nop
        nop
        hlt
''')

def run(img, syms, held=False, rate=0, com=True, uart_mess=False):
    c = cmos_b1(False)
    c[0x3C] = rate
    fix_sums(c)
    m = EM(img, syms, c, latch0=False, ram_kb=640)
    m.com_present = com
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    m.add_card(0x3D4)
    fin = 0xF0000 + syms['int19']
    cs, ip = m.boot(fin, max_insn=150_000_000, max_resets=40)
    m.reached = (cs << 4) + ip == fin
    m.tx.clear(); m.uart_io = 0; m.p80.clear()
    if uart_mess:                                         # what a program may leave behind: 115200 (divisor 1), 7 bits, even parity
        m.uart.update(dll=1, dlm=0, lcr=0x1A)
    m.uc.mem_write(0x46C, TICKS.to_bytes(4, 'little'))
    m.latch, m.line = True, held                          # a NEW I/O channel check after POST, with the check armed by nmi_enable
    m.uc.mem_write(PROG, TRIGGER)
    for r, v in ((UC_X86_REG_SS, 0x30), (UC_X86_REG_SP, 0x100), (UC_X86_REG_CS, 0), (UC_X86_REG_DS, 0), (UC_X86_REG_EFLAGS, 2)):
        m.uc.reg_write(r, v)
    stop = 0xF0000 + syms['post_fatal']
    try: m.uc.emu_start(PROG, stop, 0, 20_000_000)
    except UcError as e: print('ERR', e)
    m.at = m.uc.reg_read(UC_X86_REG_CS) * 16 + m.uc.reg_read(UC_X86_REG_EIP)
    m.fatal = m.at == stop
    m.scr = Screen.read(m)
    return m

def detail(m, rearm):
    ip = (m.nmis[0] - 0) & 0xFFFF if m.nmis else 0
    return 'NMI: 61h=40 re-armed=%02X at 0000:%04X tick %08X' % (rearm, ip, TICKS)

def run_checks(img, syms, tag):
    out = {}
    m = run(img, syms)
    d = detail(m, 0x00); t = m.text()
    i, j = t.find(d), t.find('POSTERR FB F NMI-IO')
    out['E1'] = m.reached and len(m.nmis) == 1 and i >= 0 and j > i
    check(f'E1 [{tag}] runtime IOCHK, one event: COM1 gets "{d}" then "POSTERR FB F NMI-IO"', out['E1'], f'reached={m.reached} NMIs={[hex(a) for a in m.nmis]} COM1 after POST={t!r}')
    out['E3'] = m.scr.has(d, LOG) and m.scr.has('I/O channel check (IOCHK) - system halted. Power off; check cards and RAM.', LOG)      # M15 UXP (UX-10, CC-T): the full text
    check(f'E3 [{tag}] the screen shows the detail line and the halt text', out['E3'], f'detail on screen={m.scr.has(d, LOG)}')
    out['E6'] = m.fatal and m.p80[-1:] == [0xFB]
    check(f'E6 [{tag}] control: the halt is kept (checkpoint FBh, post_fatal reached)', out['E6'], f'at={m.at:05X} p80={[hex(x) for x in m.p80]}')
    m = run(img, syms, held=True)
    d = detail(m, 0x40); t = m.text()
    out['E2'] = d in t and m.scr.has(d, LOG)
    check(f'E2 [{tag}] the IOCHK line still held: COM1 and screen say re-armed=40 ("{d}")', out['E2'], f'COM1={t!r}')
    m = run(img, syms, uart_mess=True)
    d = detail(m, 0x00)
    bad = [(hex(b), dv, hex(l)) for b, dv, l in m.tx if (dv, l) != (12, 0x03)]
    out['E4'] = d in m.text() and not bad
    check(f'E4 [{tag}] COM1 left at divisor 1 / LCR 1Ah by a program: the report goes out at divisor 12, 8N1', out['E4'], f'{len(m.tx)} bytes, wrong-rate bytes {bad[:4]}')
    m = run(img, syms, rate=5)
    d = detail(m, 0x00)
    out['E5'] = m.scr.has(d, LOG) and not m.tx and m.fatal
    check(f'E5 [{tag}] mirror off (CMOS 3Ch = 5): detail line on screen, nothing written to COM1 after POST', out['E5'], f'screen={m.scr.has(d, LOG)} COM1 bytes={len(m.tx)}')
    m = run(img, syms, com=False)
    d = detail(m, 0x00)
    out['E7'] = m.scr.has(d, LOG) and m.uart_io == 0 and m.fatal
    check(f'E7 [{tag}] no COM1: no UART access after POST, detail line on screen, post_fatal reached', out['E7'], f'screen={m.scr.has(d, LOG)} uart accesses={m.uart_io} fatal={m.fatal}')
    return out

if __name__ == '__main__':
    for board in ('pb686', '86box-neat'):
        img, syms = build((), board=board)
        run_checks(img, syms, board)
    good_fails = tally['FAIL']
    img, syms = build(('-DM14_E1_FIX=0',), board='pb686')
    r = run_checks(img, syms, 'RED M14_E1_FIX=0')
    missed = []
    for n in ('E1', 'E2', 'E3', 'E4', 'E5', 'E7'):
        c = not r[n]
        print('PASS RED' if c else 'FAIL RED', '-DM14_E1_FIX=0', ('caught by ' if c else 'NOT CAUGHT by ') + n)
        if not c: missed.append(n)
    ctl = r['E6']
    print('PASS' if ctl else 'FAIL', 'control E6 holds on the M13 handler too (the fix does not change the halt)')
    print(f"RESULT good builds {good_fails} FAIL; REDs missed: {missed or 'none'}; control on M13 handler: {'held' if ctl else 'BROKEN'}")
    sys.exit(1 if good_fails or missed or not ctl else 0)
