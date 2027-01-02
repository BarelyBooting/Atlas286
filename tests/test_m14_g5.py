# SPDX-License-Identifier: MIT
"""M14 group G5 (services), Unicorn (evidence U: a model of the CPU, RAM and the devices; not iron, not 86Box).
Items: A4 (ATA Error register to AT status), A17 (INT 14h send), A18 (INT 14h/17h tick timeouts), A19 (kb_beep keeps IF), A20 (INT 1Ah atomicity),
A21 (watchdog abort resume), A22 (option-ROM length 80h and above), A23 (INT 15h 86h bound + the "bound fired" bit).

    python tests/test_m14_g5.py                 good build: every check must PASS; then the same checks on a -DM14_NO_G5 build (the M13 behaviour), which must FAIL the
                                                  ones listed in RED_EXPECT. Exit 0 only if both hold.
    python tests/test_m14_g5.py --only A4,A17   run a subset
    python tests/test_m14_g5.py --defs=-DX      one build with the given switches, print PASS/FAIL per check, no verdict (used to run the suite against the M13 source tree)

External authority tag (brief 4.7 T7) beside every check: [ATA-8] the ATA command set, [IBM-AT] the IBM AT technical reference, [8250] the 8250/16550 datasheet,
[SPEC-ide] / [SPEC-services] / [SPEC-romscan] the prior-art spec of this name (own words), [ATLAS] Atlas's own design (no external authority)."""
import sys, re, pathlib, subprocess, tempfile, collections
sys.path.insert(0, 'tests'); sys.path.insert(0, 'tools/m9e')
from harness import *
from memmodel import B1M, cmos_b1
from priv import P, PH, PRIV_SEG
from screen import Screen, CLEAR, LOG, WARN
from ata_model import AtaDev, AtaIde

ROOT = pathlib.Path(__file__).resolve().parent.parent
RES = {}


def ck(name, ok, msg=''):
    RES[name] = (bool(ok), msg)


def rd(m, a, n=2):
    return int.from_bytes(m.mem(a, n), 'little')


def pv(m, name, n=1):
    return rd(m, PH(name), n)


def pvx(m, name, n=1):
    """pv for a field that exists only in the M14 private block: 0 when the source has no such field (the M13 tree), so a check on it fails for the right reason"""
    return rd(m, PH(name), n) if name in P else 0


def text(m):
    return '\n'.join(Screen.read(m).rows_text(LOG))


def asm(src):
    d = tempfile.mkdtemp()
    p = pathlib.Path(d) / 's.asm'
    p.write_text('bits 16\ncpu 286\norg 0\n' + src)
    subprocess.run([NASM, '-f', 'bin', '-o', d + '/s.bin', str(p)], check=True)
    return (pathlib.Path(d) / 's.bin').read_bytes()


def get_build(defs, board='pb686'):
    img, syms = build(tuple(defs), board=board)
    return dict(img=img, syms=syms, board=board, defs=tuple(defs))


# ======================================================================================================================================================
# A4: the ATA Error register to the AT status codes  [ATA-8 error register bits; SPEC-ide A4; the precedence is Atlas's own pick, pinned here]
# ======================================================================================================================================================
class FaultIde(AtaIde):
    """AtaIde whose data commands (20h read, 30h write, 40h verify) at `fault_lba` end with a chosen Status and Error register."""
    fault_lba = None
    fault = (0x51, 0x04)
    err_only = False

    def _cmd(self, d, cmd):
        super()._cmd(d, cmd)
        if cmd in (0x20, 0x30, 0x40) and self.fault_lba is not None and self.data_cmds[-1][2] == self.fault_lba:
            if self.err_only:                                  # only the Error register is set, the command itself succeeds
                d.regs[1] = self.fault[1]
                return
            d.status, d.regs[1], d.state, d.pend, d.out = self.fault[0], self.fault[1], 'idle', None, bytearray()


def a4_disk():
    b = bytearray(8192 * 512)
    b[510:512] = b'\x55\xAA'
    return AtaDev(8192, lba=True, model='A4 MODEL', serial='A400001', content=bytes(b))


def a4(B):
    img, syms = B['img'], B['syms']
    ide = FaultIde(a4_disk())
    c = cmos_default()
    m = Machine(img, syms, c, ram_kb=640)
    m.ide = ide
    m.add_card(0x3D4)
    m.boot(0xF0000 + syms['post_setup_hook'], max_insn=20_000_000)
    ide.fault_lba = 1                                          # CHS (0, 0, 2)

    def call(fn, status, err):
        ide.fault = (status, err)
        r = m.int(0x13, ax=fn << 8 | 1, bx=0, cx=2, dx=0x80, es=0x0200, max_insn=6_000_000)
        return r['ax'] >> 8, bool(r['fl'] & 1)
    DRDY_DSC_ERR, NODRDY_ERR, NODRDY_DF_ERR, DRDY_DF_ERR = 0x51, 0x01, 0x31, 0x71
    single = {0x40: 0x10, 0x80: 0x0A, 0x01: 0x02, 0x02: 0x40, 0x10: 0x04, 0x20: 0x20, 0x08: 0x20}
    got = {e: call(2, DRDY_DSC_ERR, e) for e in single}
    ck('A4-1 [ATA-8] a read that ends ERR with one Error-register bit set: UNC 40h gives 10h, BBK 80h 0Ah, AMNF 01h 02h, TK0NF 02h 40h, IDNF 10h 04h, bits 5 and 3 (no AT code) 20h, CF set',
       all(got[e] == (single[e], True) for e in single), ' '.join('%02X->%02X' % (e, got[e][0]) for e in single))
    two = {0xC0: 0x0A, 0x50: 0x10, 0x14: 0x04, 0x03: 0x40, 0x44: 0x10, 0x09: 0x02, 0x60: 0x10, 0x90: 0x0A}
    got2 = {e: call(2, DRDY_DSC_ERR, e)[0] for e in two}
    ck('A4-2 [ATLAS] precedence is highest bit first, pinned by two-bit cases: BBK+UNC 0Ah, UNC+IDNF 10h, IDNF+ABRT 04h, TK0NF+AMNF 40h, UNC+ABRT 10h, an unmapped bit never beats a mapped one',
       got2 == two, ' '.join('%02X->%02X' % (e, got2[e]) for e in two))
    abrt = {'DRDY set, no DF': (DRDY_DSC_ERR, 0x01), 'DRDY clear': (NODRDY_ERR, 0xAA), 'DF set, DRDY set': (DRDY_DF_ERR, 0xCC),
            'DRDY clear AND DF set': (NODRDY_DF_ERR, 0xAA)}
    got3 = {k: call(2, s, 0x04)[0] for k, (s, w) in abrt.items()}
    ck('A4-3 [SPEC-ide A4, dec 3] an Error-register ABRT on a READ: DRDY clear gives AAh, else DF gives CCh, else 01h; DRDY clear with DF also set gives AAh (DRDY is tested first)',
       all(got3[k] == abrt[k][1] for k in abrt), str({k: '%02X' % v for k, v in got3.items()}))
    gw = {k: call(3, s, 0x04)[0] for k, (s, w) in abrt.items()}
    ck('A4-4 [SPEC-ide A4, dec 3] the same four ABRT cases on a WRITE (AH=03h)', all(gw[k] == abrt[k][1] for k in abrt), str({k: '%02X' % v for k, v in gw.items()}))
    gv = {k: call(4, s, 0x04)[0] for k, (s, w) in abrt.items()}
    ck('A4-5 [SPEC-ide A4, dec 3] and on a verify (AH=04h, the M3A_RSN_ABORT path)', all(gv[k] == abrt[k][1] for k in abrt), str({k: '%02X' % v for k, v in gv.items()}))
    # an Error register that holds 01h with ERR CLEAR is not an error (the power-up value; an ATA test rig read it wrongly): the read succeeds
    ide.err_only = True
    r = call(2, 0x50, 0x01)
    ide.err_only = False
    ck('A4-6 [ATA-8] an Error register of 01h with ERR clear is not an error: the read returns AH=00h, CF clear', r == (0, False), str(r))
    # existing behaviour that must survive: IDNF (a range error is refused before any command) and a clean read
    ide.fault_lba = None
    r = m.int(0x13, ax=0x0201, bx=0, cx=2, dx=0x80, es=0x0200, max_insn=6_000_000)
    ck('A4-7 [ATLAS] a clean read still returns 00h', r['ax'] >> 8 == 0 and not r['fl'] & 1, 'ah=%02X' % (r['ax'] >> 8))
    r = m.int(0x13, ax=0x0201, bx=0, cx=0x03FF, dx=0x1F80, es=0x0200, max_insn=6_000_000)      # cylinder 3FFh, head 1Fh: past the geometry, refused before any command
    ck('A4-8 [ATLAS] a CHS outside the geometry is still refused with 04h (D64)', r['ax'] >> 8 == 0x04 and r['fl'] & 1, 'ah=%02X' % (r['ax'] >> 8))


# ======================================================================================================================================================
# A17 / A18: INT 14h send and receive, INT 14h and INT 17h time-outs in BDA ticks
# ======================================================================================================================================================
from test_m11_serial import M11, Uart

DAY = 0x1800B0


class SM(M11):
    """M11 (UART + POST) with a LIVE mode: status reads of COM1 (LSR 3FD, MSR 3FE) and of LPT1 (379) come from functions of the elapsed ticks, and the BDA tick count
    advances by one every `k` such reads (IRQ0 model; k = 0 stops it), rolling over to 0 with 40:70 set at 1800B0h like INT 08h does."""
    live = False
    k = 200
    reads = 0
    ticks_done = 0

    def tick(self):
        self.reads += 1
        if self.k and self.reads % self.k == 0:
            t = rd(self, 0x46C, 4) + 1
            if t >= DAY:
                t = 0
                self.uc.mem_write(0x470, b'\x01')
            self.uc.mem_write(0x46C, t.to_bytes(4, 'little'))
            self.ticks_done += 1

    inlog = None

    def _in(self, uc, port, size, ud):
        if self.live and self.inlog is not None:
            self.inlog.append(port)
        if self.live and port in (0x3FD, 0x3FE, 0x379):
            self.tick()
            return {0x3FD: self.lsr, 0x3FE: self.msr, 0x379: self.lpt}[port](self.ticks_done)
        return super()._in(uc, port, size, ud)

    def _out(self, uc, port, size, val, ud):
        if self.live and port == 0x378:
            self.lpt_out.append(val & 255)
            return
        super()._out(uc, port, size, val, ud)


def sboot(B, u=None):
    u = u or Uart(0x3F8, '16550')
    m = SM(B['img'], B['syms'], cmos_default(), ram_kb=640, uarts=[u])
    m.boot(0xF0000 + B['syms']['post_setup_hook'])
    m.u = u
    m.lpt_out = []
    m.lsr = lambda t: 0x60
    m.msr = lambda t: 0xB0
    m.lpt = lambda t: 0xDF
    m.live = True
    return m


def returned(m):
    return (m.uc.reg_read(UC_X86_REG_EIP) & 0xFFFF) == m.stub


def call14(m, ah, al=0, dx=0, k=200, t0=0, units=None, max_insn=60_000_000):
    """INT 14h; returns (AH, AL, elapsed ticks, status-port reads, returned?)"""
    m.k = k
    m.reads = 0
    m.ticks_done = 0
    m.uc.mem_write(0x46C, t0.to_bytes(4, 'little'))
    m.uc.mem_write(0x470, b'\x00')
    if units is not None:
        m.uc.mem_write(0x47C + dx, bytes([units]))
    r = m.int(0x14, ax=ah << 8 | al, dx=dx, max_insn=max_insn)
    return r['ax'] >> 8, r['ax'] & 255, m.ticks_done, m.reads, returned(m)


def a17(B):
    m = sboot(B)
    u = m.u
    # success path on a correctly wired port
    r = call14(m, 1, 0x41, units=1)
    ck('A17-1 [IBM-AT] send 41h on a wired port: AL = 41h (not the line status), AH = LSR with bit 7 clear, the byte went out, DTR+RTS are up',
       r[1] == 0x41 and r[0] == 0x60 and bytes(u.tx[-1:]) == b'A' and u.r[4] == 3, 'ah=%02X al=%02X tx=%r mcr=%d' % (r[0], r[1], bytes(u.tx[-1:]), u.r[4]))
    # CTS low (DSR up): bounded, AL kept, AH bit 7 set
    m.msr = lambda t: 0xA0
    u.tx.clear()
    r = call14(m, 1, 0x41, units=1)
    ck('A17-2 [IBM-AT] CTS low: the send times out within about 1 s (16..20 ticks), AL still 41h, AH bit 7 set, nothing written',
       r[4] and r[1] == 0x41 and r[0] & 0x80 and 16 <= r[2] <= 20 and not u.tx, 'ah=%02X al=%02X ticks=%d tx=%r' % (r[0], r[1], r[2], bytes(u.tx)))
    # THR never empties: AH = the LSR read | 80h
    m.msr = lambda t: 0xB0
    m.lsr = lambda t: 0x00
    r = call14(m, 1, 0x41, units=1)
    ck('A17-3 [IBM-AT] THR never empties: AL = 41h, AH = last LSR | 80h', r[4] and r[1] == 0x41 and r[0] == 0x80 and 16 <= r[2] <= 20, 'ah=%02X al=%02X ticks=%d' % (r[0], r[1], r[2]))
    # each wait gets its own full budget: DSR+CTS arrive at tick 15, THRE 15 ticks later (30 > 18 in total) and the send still succeeds
    m.msr = lambda t: 0xB0 if t >= 15 else 0x20
    m.lsr = lambda t: 0x60 if t >= 30 else 0x00
    u.tx.clear()
    r = call14(m, 1, 0x42, units=1)
    ck('A17-4 [IBM-AT] each wait has its own full budget: DSR+CTS at tick 15 and THRE at tick 30 (more than one budget in total) still sends', r[4] and r[1] == 0x42 and not r[0] & 0x80 and bytes(u.tx) == b'B',
       'ah=%02X al=%02X ticks=%d tx=%r' % (r[0], r[1], r[2], bytes(u.tx)))
    # nothing is lowered on exit, on success or on a timeout
    m.msr = lambda t: 0xB0
    m.lsr = lambda t: 0x60
    call14(m, 1, 0x43, units=1)
    ok_s = u.r[4] == 3
    m.msr = lambda t: 0x00
    call14(m, 1, 0x43, units=1)
    ck('A17-5 [IBM-AT] DTR and RTS are not lowered on exit (MCR stays 03h after a success and after a timeout)', ok_s and u.r[4] == 3, 'mcr after success ok=%s, after timeout %d' % (ok_s, u.r[4]))
    # receive: RTS dropped, AH masked to the error bits, timeout AH bit 7 and AL = 0
    m.msr = lambda t: 0xB0
    m.lsr = lambda t: 0x61 | 0x0C
    u.rx[:] = [0x5A]
    r = call14(m, 2, units=1)
    ck('A17-6 [IBM-AT] receive: RTS dropped (MCR = 01h), AL = the byte, AH = LSR masked to 1Eh', r[1] == 0x5A and r[0] == 0x0C and u.r[4] == 1, 'ah=%02X al=%02X mcr=%d' % (r[0], r[1], u.r[4]))
    m.lsr = lambda t: 0x60
    u.rx[:] = []
    r = call14(m, 2, units=1)
    ck('A17-7 [IBM-AT] receive with no data: times out in about 1 s, AH bit 7 set, AL = 0', r[4] and r[1] == 0 and r[0] & 0x80 and 16 <= r[2] <= 20, 'ah=%02X al=%02X ticks=%d' % (r[0], r[1], r[2]))
    # status (AH=3) is untouched
    m.lsr = lambda t: 0x60
    r = call14(m, 3)
    ck('A17-8 [IBM-AT] AH=03h still returns AX = LSR : MSR', r[0] == 0x60 and r[1] == 0xB0, 'ax=%02X%02X' % (r[0], r[1]))


def a18(B):
    m = sboot(B)
    m.lsr = lambda t: 0x00                              # THR never empties: the port is held busy
    r = call14(m, 1, 0x41, units=2)
    ck('A18-1 [SPEC-services A18, dec 22] 40:7C = 2 and a busy port: the call returns after 36 ticks +- 2 (the unit is about 1 s = 18 ticks; M13 counts passes, so its time follows the CPU)',
       r[4] and 34 <= r[2] <= 38, 'ticks=%d reads=%d' % (r[2], r[3]))
    r = call14(m, 1, 0x41, units=1, t0=DAY - 3)
    ck('A18-2 [SPEC-services A18] the wait starts 3 ticks before the midnight rollover (40:70 set, count back to 0): still 18 ticks +- 2, elapsed taken modulo the day',
       r[4] and 16 <= r[2] <= 20 and m.mem(0x470, 1)[0] == 1, 'ticks=%d' % r[2])
    r = call14(m, 1, 0x41, units=1, k=0)
    ck('A18-3 [SPEC-services A18] IRQ0 stopped (no tick ever arrives): the pass-count cap ends the wait, the call returns (a few times the classic pass count, no hang)',
       r[4] and r[0] & 0x80 and 65536 < r[3] <= 12 * 65536 + 16, 'returned=%s reads=%d' % (r[4], r[3]))
    r = call14(m, 1, 0x41, units=0)
    ck('A18-4 [SPEC-services A18] a count of 0 means no wait (not 256): the call returns after at most a few status reads and no tick', r[4] and r[0] & 0x80 and r[3] <= 4 and r[2] == 0,
       'reads=%d ticks=%d' % (r[3], r[2]))
    # printer: INT 17h, LPT1 at 378h, busy line low
    m.uc.mem_write(0x408, (0x378).to_bytes(2, 'little'))
    m.lpt = lambda t: 0x5F                                # busy (bit 7 low)

    def call17(units, t0=0, k=200):
        m.k = k
        m.reads = 0
        m.inlog = []
        m.ticks_done = 0
        m.uc.mem_write(0x46C, t0.to_bytes(4, 'little'))
        m.uc.mem_write(0x470, b'\x00')
        m.uc.mem_write(0x478, bytes([units]))
        r = m.int(0x17, ax=0x0041, dx=0, max_insn=60_000_000)
        return r['ax'] >> 8, m.ticks_done, m.reads, returned(m)
    r = call17(2)
    # busy printer status 5Fh -> (and F8, xor 48) 17h-style bits 10h|01h... the whole AH is checked: 0x5F -> 0x58 ^ 0x48 = 0x10, plus the time-out bit = 0x11
    ck('A18-5 [SPEC-services A18] INT 17h, printer held busy (status 5Fh), 40:78 = 2: AH = 11h (the printer status read from the PRINTER port, plus the time-out bit) after 36 ticks +- 2 per character, '
       'and no port outside 378h-37Ah is read', r[3] and r[0] == 0x11 and 34 <= r[1] <= 38 and all(p in (0x378, 0x379, 0x37A) for p in m.inlog),
       'ah=%02X ticks=%d stray reads=%s' % (r[0], r[1], sorted({hex(p) for p in m.inlog if p not in (0x378, 0x379, 0x37A)})))
    r = call17(1, t0=DAY - 3)
    ck('A18-6 [SPEC-services A18] INT 17h across the midnight rollover: 18 ticks +- 2', r[3] and r[0] & 1 and 16 <= r[1] <= 20, 'ticks=%d' % r[1])
    r = call17(0)
    ck('A18-7 [SPEC-services A18] INT 17h with a count of 0: no wait (not 256)', r[3] and r[0] & 1 and r[2] <= 4 and r[1] == 0, 'reads=%d ticks=%d' % (r[2], r[1]))
    m.lpt = lambda t: 0xDF
    m.lpt_out.clear()
    r = call17(1)
    ck('A18-8 [IBM-AT] INT 17h with a ready printer still prints the character (GREEN guard)', r[3] and not r[0] & 1 and m.lpt_out == [0x41], 'ah=%02X out=%r' % (r[0], m.lpt_out))


# ======================================================================================================================================================
# A19: kb_beep no longer holds IF=0
# ======================================================================================================================================================
class KM(Machine):
    """Machine that logs writes to the speaker path (61h, PIT 42h/43h)."""
    def _out(self, uc, port, size, val, ud):
        if port in (0x61, 0x42, 0x43):
            self.spk.append((port, val & 255))
        super()._out(uc, port, size, val, ud)


def kboot(B):
    m = KM(B['img'], B['syms'], cmos_default(), ram_kb=640)
    m.spk = []
    m.add_card(0x3D4)
    m.boot(0xF0000 + B['syms']['post_setup_hook'], max_insn=20_000_000)
    return m


def stepped_int(m, vec, chunk=16, irq0_every=1500, max_total=3_000_000, ax=0, bx=0, cx=0, dx=0, caller_if=False, irq_after=()):
    """Run INT `vec` from the IVT in chunks of `chunk` instructions. Measures the longest run of instructions with IF=0 (at chunk resolution) and delivers a modelled
    IRQ0 (INT 08h through the IVT) every `irq0_every` instructions, or once after each instruction count in `irq_after`, but only while IF=1, as an 8259 does.
    caller_if puts IF=1 in the flags of the interrupt frame. Returns a dict: best (longest IF=0 span), ticks (BDA ticks gained), ok (returned), total, ax/bx/cx/dx,
    fl (flags at the return stub), ticks_during (ticks gained before the handler's first IF=0 span began)."""
    uc = m.uc
    stub = m.stub
    for r, v in ((UC_X86_REG_AX, ax), (UC_X86_REG_BX, bx), (UC_X86_REG_CX, cx), (UC_X86_REG_DX, dx), (UC_X86_REG_DS, 0x40), (UC_X86_REG_SS, 0x30), (UC_X86_REG_SP, 0x100 - 6),
                 (UC_X86_REG_EFLAGS, 0x2), (UC_X86_REG_SI, 0), (UC_X86_REG_DI, 0), (UC_X86_REG_BP, 0)):
        uc.reg_write(r, v)
    fl0 = 0x0202 if caller_if else 0x0002
    uc.mem_write(0x300 + 0x100 - 6, stub.to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little') + fl0.to_bytes(2, 'little'))
    off, seg = rd(m, vec * 4), rd(m, vec * 4 + 2)
    uc.reg_write(UC_X86_REG_CS, seg)
    t0 = rd(m, 0x46C)
    pc = (seg << 4) + off
    total = span = best = 0
    pending = False
    ret = 0xF0000 + stub
    irq_after = set(irq_after)
    while total < max_total:
        uc.emu_start(pc, ret, 0, chunk)
        cs, ip = uc.reg_read(UC_X86_REG_CS), uc.reg_read(UC_X86_REG_EIP) & 0xFFFF
        pc = (cs << 4) + ip
        total += chunk
        if pc == ret:
            break
        fl = uc.reg_read(UC_X86_REG_EFLAGS)
        if fl & 0x200:
            span = 0
        else:
            span += chunk
            best = max(best, span)
        if (irq0_every and total % irq0_every < chunk) or total in irq_after:
            pending = True
        if pending and fl & 0x200:
            pending = False
            sp = (uc.reg_read(UC_X86_REG_SP) - 6) & 0xFFFF
            ss = uc.reg_read(UC_X86_REG_SS)
            uc.mem_write((ss << 4) + sp, ip.to_bytes(2, 'little') + cs.to_bytes(2, 'little') + (fl & 0xFFFF).to_bytes(2, 'little'))
            uc.reg_write(UC_X86_REG_SP, sp)
            uc.reg_write(UC_X86_REG_EFLAGS, fl & ~0x300)
            s8, o8 = rd(m, 8 * 4 + 2), rd(m, 8 * 4)
            uc.reg_write(UC_X86_REG_CS, s8)
            pc = (s8 << 4) + o8
    g = lambda r: uc.reg_read(r)
    return dict(best=best, ticks=(rd(m, 0x46C) - t0) & 0xFFFF, ok=pc == ret, total=total, ax=g(UC_X86_REG_AX), bx=g(UC_X86_REG_BX), cx=g(UC_X86_REG_CX), dx=g(UC_X86_REG_DX),
                fl=g(UC_X86_REG_EFLAGS))


def a19(B):
    m = kboot(B)
    # buffer full: head = 20h, tail = 1Eh (the next slot of the tail is the head)
    def full():
        m.uc.mem_write(0x41A, (0x20).to_bytes(2, 'little'))
        m.uc.mem_write(0x41C, (0x1E).to_bytes(2, 'little'))
    full()
    m.spk.clear()
    m.scan_q = [0x1E]                                     # 'a' make
    r9 = stepped_int(m, 9)
    best, ticks, ok, total = r9['best'], r9['ticks'], r9['ok'], r9['total']
    lim = 400                                             # instructions; at 2 us per instruction (a slow 286) about 0.8 ms
    ck('A19-1 [SPEC-services A19, dec 17] key buffer full, one scancode: the longest span with IF=0 stays under 1 ms (under %d instructions here; M13: the whole tone, about 27 ms)' % lim,
       ok and best < lim, 'longest IF=0 span %d instructions, returned=%s, total %d' % (best, ok, total))
    ck('A19-2 [SPEC-services A19, dec 17] the BDA tick count (40:6C) advances while the tone sounds (IRQ0 is serviced during the beep, about 13 ticks in the model; at least 8 required, so one pending tick delivered at the very end does not count)', ok and ticks >= 8, 'ticks gained %d (the tone is about 20,000 instructions, one modelled IRQ0 per 1,500)' % ticks)
    sp = m.spk
    on = [v for p, v in sp if p == 0x61]
    ck('A19-3 [ATLAS] the tone still sounds for a full buffer: PIT 2 programmed (B6h), port 61h bits 0-1 set, then the original value written back',
       (0x43, 0xB6) in sp and len(on) >= 2 and on[0] & 3 == 3 and on[-1] & 3 == 0, 'writes %s' % ['%02X:%02X' % x for x in sp])
    full()
    m.spk.clear()
    m.scan_q = [0x30, 0x1E]
    b2 = stepped_int(m, 9)
    b3 = stepped_int(m, 9)
    b2, b3 = (b2['best'], b2['ticks'], b2['ok']), (b3['best'], b3['ticks'], b3['ok'])
    ck('A19-4 [ATLAS] a second overflow right after the first does not hang or leave the speaker on (both calls return, port 61h bits 0-1 end clear)',
       b2[2] and b3[2] and ([v for p, v in m.spk if p == 0x61] or [0])[-1] & 3 == 0, 'returned %s %s, last 61h %s' % (b2[2], b3[2], [v for p, v in m.spk if p == 0x61][-1:]))
    m.uc.mem_write(0x41A, (0x1E).to_bytes(2, 'little'))
    m.uc.mem_write(0x41C, (0x1E).to_bytes(2, 'little'))
    m.spk.clear()
    m.scan_q = [0x1E]
    b4 = stepped_int(m, 9)
    b4 = (b4['best'], b4['ticks'], b4['ok'])
    ck('A19-5 [ATLAS] GREEN guard: with room in the buffer there is no tone at all (no write to port 61h)', b4[2] and not [1 for p, v in m.spk if p == 0x61], 'writes %s' % m.spk)


# ======================================================================================================================================================
# A20: INT 1Ah atomicity
# ======================================================================================================================================================
T0_TIME = {0: 0x59, 2: 0x59, 4: 0x10, 7: 0x31, 8: 0x12, 9: 0x26, 0x32: 0x20}      # 2026-12-31 10:59:59 (BCD, 24 h)
T1_TIME = {0: 0x00, 2: 0x00, 4: 0x11, 7: 0x01, 8: 0x01, 9: 0x27, 0x32: 0x20}      # 2027-01-01 11:00:00, the next second


class RM(Machine):
    """Machine with a scripted RTC: register 0Ah (UIP) reads busy for the first `uip_busy` reads (None = always busy), the time/date registers come from `t`, and after
    `update_after` data reads of those registers the clock 'updates' (t becomes t1) although UIP read clear: the torn-read model."""
    uip_busy = 0
    uip_reads = 0
    update_after = None
    rr = 0

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.t, self.t1 = dict(T1_TIME), dict(T1_TIME)

    def _in(self, uc, port, size, ud):
        if port == 0x71:
            idx = self.cidx & 0x7F
            if idx == 0x0A:
                self.uip_reads += 1
                busy = self.uip_busy is None or self.uip_reads <= self.uip_busy
                return 0xA6 if busy else 0x26
            if idx == 0x0B:
                return 0x02
            if idx in self.t:
                v = self.t[idx]
                self.rr += 1
                if self.update_after is not None and self.rr == self.update_after:
                    self.t = dict(self.t1)
                return v
        return super()._in(uc, port, size, ud)


def rboot(B):
    m = RM(B['img'], B['syms'], cmos_default(), ram_kb=640)
    m.add_card(0x3D4)
    m.boot(0xF0000 + B['syms']['post_setup_hook'], max_insn=20_000_000)
    return m


def rtc_setup(m, t0=None, t1=None, update_after=None, uip_busy=0):
    m.t, m.t1 = dict(t0 or T1_TIME), dict(t1 or T1_TIME)
    m.update_after, m.uip_busy, m.uip_reads, m.rr = update_after, uip_busy, 0, 0


def a20(B):
    m = rboot(B)
    # AH=00h: an IRQ0 may arrive after any instruction of the handler; the (high, low) pair read must never be torn
    m.uc.mem_write(0x46C, (0xFFFF).to_bytes(2, 'little') + (5).to_bytes(2, 'little'))
    torn = []
    for k in range(1, 40):
        m.uc.mem_write(0x46C, (0xFFFF).to_bytes(2, 'little') + (5).to_bytes(2, 'little'))
        m.uc.mem_write(0x470, b'\x00')
        r = stepped_int(m, 0x1A, chunk=1, irq0_every=0, irq_after=(k,), caller_if=True)
        if not r['ok'] or (r['cx'], r['dx']) not in ((5, 0xFFFF), (6, 0)):
            torn.append((k, r['cx'], r['dx']))
    ck('A20-1 [SPEC-services A20, dec 18] AH=00h under CLI: an IRQ0 after ANY instruction of the call (tested for every position) never tears the tick pair (a one-hour jump); M13 tears it',
       not torn, 'torn at %s' % torn[:4])
    rtc_setup(m, T0_TIME, T1_TIME, update_after=1)
    r = stepped_int(m, 0x1A, ax=0x0200, caller_if=True)
    ck('A20-2 [SPEC-services A20, dec 18] AH=02h with the clock updating while UIP reads clear (after the first register read): the double read detects it and the result is the consistent 11:00:00 '
       '(a single read gives 10:00:00, an hour back)', r['ok'] and not r['fl'] & 1 and (r['cx'], r['dx'] >> 8) == (0x1100, 0), 'cx=%04X dx=%04X cf=%d' % (r['cx'], r['dx'], r['fl'] & 1))
    rtc_setup(m, T0_TIME, T1_TIME, update_after=2)
    r = stepped_int(m, 0x1A, ax=0x0400, caller_if=True)
    ck('A20-3 [SPEC-services A20, dec 18] AH=04h torn the same way (after the year register): 2027-01-01, not 2026-01-01', r['ok'] and not r['fl'] & 1 and (r['cx'], r['dx']) == (0x2027, 0x0101),
       'cx=%04X dx=%04X' % (r['cx'], r['dx']))
    rtc_setup(m, T1_TIME, T1_TIME, uip_busy=None)
    r = stepped_int(m, 0x1A, ax=0x0200, caller_if=True, chunk=64, max_total=6_000_000)
    ck('A20-4 [SPEC-services A20, dec 18] a UIP that never clears: the call returns (bounded, about 4,096 tries) with CF = 1', r['ok'] and r['fl'] & 1, 'returned=%s cf=%d total=%d' % (r['ok'], r['fl'] & 1, r['total']))
    rtc_setup(m, T1_TIME, T1_TIME)
    ro = [stepped_int(m, 0x1A, ax=a, caller_if=c) for a in (0x0200, 0x0400) for c in (False, True)]
    ck('A20-5 [SPEC-services A20, dec 18] the caller\'s IF is what AH=02h/04h return with: IF=0 in, IF=0 out (M13 leaves IF=1); IF=1 in, IF=1 out',
       all(x['ok'] for x in ro) and [bool(x['fl'] & 0x200) for x in ro] == [False, True, False, True], 'IF at exit %s' % [bool(x['fl'] & 0x200) for x in ro])
    rtc_setup(m, T1_TIME, T1_TIME, uip_busy=300)
    r = stepped_int(m, 0x1A, ax=0x0200, caller_if=True, chunk=1, irq0_every=500, max_total=400_000)
    ck('A20-6 [SPEC-services A20, dec 18] CLI starts at the UIP-clear sighting, not at entry: while UIP is busy the caller\'s IF is restored between tries (IRQ0 is serviced during the poll), '
       'and the result is still right', r['ok'] and r['ticks'] >= 10 and (r['cx'], r['dx'] >> 8) == (0x1100, 0), 'ticks during the call %d (at least 10 required: one tick delivered after the poll would not count), cx=%04X' % (r['ticks'], r['cx']))
    rtc_setup(m, T1_TIME, T1_TIME)
    r = stepped_int(m, 0x1A, ax=0x0200, caller_if=True, chunk=4)
    ck('A20-7 [SPEC-services A20, dec 18] the CLI window of an AH=02h read is short (the two captures, well under the 244 us UIP guard at 2 us per instruction): longest IF=0 span under 900 instructions',
       r['ok'] and 0 < r['best'] < 900, 'longest IF=0 span %d instructions' % r['best'])
    m.uc.mem_write(0x46C, (0x1234).to_bytes(2, 'little') + (0).to_bytes(2, 'little'))
    m.uc.mem_write(0x470, b'')
    r = stepped_int(m, 0x1A, ax=0x0000, caller_if=True, irq0_every=0)
    ck('A20-8 [ATLAS] GREEN guard: AH=00h on a quiet clock returns CX:DX = the BDA count, AL = the old midnight flag, and clears the flag',
       r['ok'] and (r['cx'], r['dx'], r['ax'] & 255) == (0, 0x1234, 1) and m.mem(0x470, 1)[0] == 0, 'cx:dx=%04X:%04X al=%02X' % (r['cx'], r['dx'], r['ax'] & 255))


# ======================================================================================================================================================
# A21 / A22: option-ROM watchdog resume and length byte 80h and above
# ======================================================================================================================================================
import test_m12_d59 as D59


def marker_rom(n, blocks=1, pre=''):
    """a valid option ROM whose init counts itself in the byte 0:04F0+n"""
    return D59.rom('''
        push ds
        xor ax, ax
        mov ds, ax
%s
        inc byte [0x4F0 + %d]
        pop ds
        retf
''' % (pre, n), blocks=blocks)


def with_inner(outer, inner, at):
    b = bytearray(outer)
    b[at:at + len(inner)] = inner
    b[-1] = 0
    b[-1] = (-sum(b)) & 255
    return bytes(b)


def boot_roms(B, roms, until='int19'):
    m = D59.M(B)
    m.extra = list(roms)
    cs, ip = m.boot(0xF0000 + B['syms'][until], max_insn=150_000_000, max_resets=40)
    m.reached = (cs << 4) + ip == 0xF0000 + B['syms'][until]
    return m


def ctr(m, n):
    return m.mem(0x4F0 + n, 1)[0]


def hung_boot(B, roms, max_s=120):
    """POST with the given ROMs under a virtual clock (IRQ0 every 54.9 ms of virtual time), as D59's G1: a ROM that never returns is abandoned after ~30 s"""
    import atiemu, atirun
    T = dict(cpu_mhz=12.0, rom_us=0.0, io_us=0.0, vram_us=0.0, clocks=6, rom_clocks=3000, max_s=max_s)
    ports = atiemu.NullPorts()
    m = atiemu.make_machine(Machine, B['img'], B['syms'], cmos_default(), ports, D59.RETROM)
    if 'mon_window' in B['syms']: m.uc.mem_write(0xF0000 + B['syms']['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + B['syms']['post_setup_hook'], bytes([0xC3]))
    m.add_card(0x3D4)
    m.extra = list(roms)
    st = {}

    def late_cost(uc, a, sz, ud):
        st['t'] += 250.0
    m.uc.hook_add(UC_HOOK_CODE, late_cost, None, 0xC8000, 0xDFFFF)
    for a, b in m.extra:
        m.uc.mem_write(a, b)
    at = atirun.timed_boot(m, ports, st, B['syms'], 0xF0000 + B['syms']['int19'], T)
    m.reached = at == (0xF000, B['syms']['int19'])
    m.vt = st['t'] / 1e6
    return m


def a21(B):
    inner = marker_rom(1)                                                     # a complete valid image hidden inside the hung ROM, at CA00
    hung_body = D59.asm('db 0x55, 0xAA, 32\n        sti\n.h:     jmp .h\n')
    hung16 = with_inner(hung_body.ljust(32 * 512, b'\0'), inner, 0x2000)      # 16 KB at C800; CA00 = offset 2000h
    real = marker_rom(2)                                                      # the real ROM at D000
    m = hung_boot(B, [(0xC8000, hung16), (0xD0000, real)])
    wd, sg = pv(m, 'OPT_WD'), pv(m, 'OPT_SEG', 2)
    ck('A21-1 [SPEC-romscan A21] G1b (BUG_WD_RESUME_2K): a hung 16 KB ROM at C800 with a valid image hidden inside at CA00 and a real ROM at D000: the watchdog abort resumes at C800 + 16 KB = CC00, '
       'so CA00 does not run and D000 does (M13 steps 2 KB from the start and runs CA00)', m.reached and ctr(m, 1) == 0 and ctr(m, 2) == 1 and wd == 1 and sg == 0xC800,
       'reached=%s hidden(CA00)=%d real(D000)=%d OPT_WD=%d OPT_SEG=%04X virtual %.1f s' % (m.reached, ctr(m, 1), ctr(m, 2), wd, sg, m.vt))
    zero = D59.asm('db 0x55, 0xAA, 32\n        xor ax, ax\n        mov ds, ax\n        mov word [0x5F2], 0\n        sti\n.h:     jmp .h\n')
    hung16z = with_inner(zero.ljust(32 * 512, b'\0'), inner, 0x2000)
    m = hung_boot(B, [(0xC8000, hung16z), (0xD0000, real)])
    wd, sg = pv(m, 'OPT_WD'), pv(m, 'OPT_SEG', 2)
    ck('A21-2 [SPEC-romscan A21] G1c: the same, the hung ROM first zeroes 0:05F2 (the scan state a ROM can overwrite): the resume point and OPT_SEG come from the private block, '
       'D000 still runs, CA00 does not (M13 resumes at segment 0 and walks into the hung ROM again)', m.reached and ctr(m, 1) == 0 and ctr(m, 2) == 1 and wd == 1 and sg == 0xC800,
       'reached=%s hidden=%d real=%d OPT_WD=%d OPT_SEG=%04X virtual %.1f s' % (m.reached, ctr(m, 1), ctr(m, 2), wd, sg, m.vt))
    # a hung ROM that sets DF=1 first: the abort must pass through the scan's cli/cld, so the next ROM's checksum (a forward string loop) still runs with DF=0
    # a hung ROM that sets DF=1 first: the abort must pass through the scan's cli/cld, so the next ROM is called with DF=0
    std_body = D59.asm('db 0x55, 0xAA, 32\n        std\n        sti\n.h:     jmp .h\n')
    dfrom = marker_rom(2, pre='        pushf\n        pop ax\n        mov [0x4F8], ax')            # the next ROM stores the flags word it was called with
    m = hung_boot(B, [(0xC8000, std_body.ljust(32 * 512, b'\0')), (0xD0000, dfrom)])
    wd, fl = pv(m, 'OPT_WD'), m.mem(0x4F8, 2)
    fl = fl[0] | fl[1] << 8
    ck('A21-4 [SPEC-romscan A21] the abort and a normal return share one path: a ROM that sets DF=1 and hangs is aborted and the scan goes on with DF=0, so the next ROM (D000) is called with DF clear '
       '(38b04b2 jumped past the cld)', m.reached and ctr(m, 2) == 1 and wd == 1 and not fl & 0x400,
       'reached=%s real(D000)=%d OPT_WD=%d flags=%04X DF=%d virtual %.1f s' % (m.reached, ctr(m, 2), wd, fl, fl >> 10 & 1, m.vt))
    # GREEN: a normal return from a 3 KB ROM resumes at C900 (3 KB rounded up to 4 KB); an image hidden at C880 inside it does not run
    small = with_inner(marker_rom(3, blocks=6), marker_rom(4), 0x800)         # 3 KB at C800, a hidden image at C880 (offset 800h)
    m = boot_roms(B, [(0xC8000, small), (0xC9000, marker_rom(5))])
    ck('A21-3 [SPEC-romscan A21] GREEN: a normal return from a 3 KB ROM resumes at the next 2 KB boundary after its length (C900), not inside it: the hidden image at C880 does not run, a ROM at C900 does',
       m.reached and ctr(m, 3) == 1 and ctr(m, 4) == 0 and ctr(m, 5) == 1, 'reached=%s own=%d hidden=%d next=%d' % (m.reached, ctr(m, 3), ctr(m, 4), ctr(m, 5)))


def a22(B):
    # (a) 80h at C800 with a correct 64 KB sum
    m = boot_roms(B, [(0xC8000, marker_rom(3, blocks=128))])
    ck('A22-1 [SPEC-romscan A22, dec 23] (a) an 80h (64 KB) ROM at C800 with a correct 64 KB sum runs (M13 skips it: its 16-bit span is 0)', m.reached and ctr(m, 3) == 1, 'reached=%s ran=%d' % (m.reached, ctr(m, 3)))
    # (b) 81h: the first 512 bytes (and the first 64 KB) sum to zero, the 66,048 bytes do not
    b = bytearray(D59.asm('db 0x55, 0xAA, 0x81\n        push ds\n        xor ax, ax\n        mov ds, ax\n        inc byte [0x4F0 + 3]\n        pop ds\n        retf\n').ljust(129 * 512, b'\0'))
    b[511] = 0
    b[511] = (-sum(b[:512])) & 255
    b[66000] = 1
    assert sum(b[:512]) & 255 == 0 and sum(b[:65536]) & 255 == 0 and sum(b) & 255 != 0
    m = boot_roms(B, [(0xC8000, bytes(b))])
    ck('A22-2 [SPEC-romscan A22, dec 23] (b) an 81h ROM whose first 512 bytes (and first 64 KB) sum to zero but whose 66,048 bytes do not is refused by the checksum (M13 sums 512 bytes and runs it)',
       m.reached and ctr(m, 3) == 0, 'reached=%s ran=%d' % (m.reached, ctr(m, 3)))
    # (c) FFh at DC00: refused with the POST line, then a good ROM at DC80 runs
    hdr = bytearray(512)
    hdr[0:3] = bytes([0x55, 0xAA, 0xFF])
    m = boot_roms(B, [(0xDC000, bytes(hdr)), (0xDC800, marker_rom(4))])
    t = text(m)
    ck('A22-3 [SPEC-romscan A22, dec 23] (c) an FFh ROM at DC00 (it would end at FBE00, past E0000) is refused with a POST line naming DC00, then a good ROM at DC80 runs',
       m.reached and ctr(m, 4) == 1 and 'Add-in card ROM at DC00h is longer than the option ROM area allows: skipped' in t and Screen.read(m).has('Add-in card ROM at DC00h', WARN) and pvx(m, 'OPT_BIG') == 1 and pvx(m, 'OPT_BSEG', 2) == 0xDC00,
       'reached=%s ran=%d line=%s OPT_BIG=%d' % (m.reached, ctr(m, 4), 'DC00h' in t, pvx(m, 'OPT_BIG')))
    # (d) a good 80h ROM at C800 (with a valid image hidden inside it at CC00), then a ROM at D800 (= C800 + 64 KB)
    big = with_inner(marker_rom(3, blocks=128), marker_rom(5), 0x4000)
    m = boot_roms(B, [(0xC8000, big), (0xD8000, marker_rom(4))])
    ck('A22-4 [SPEC-romscan A22, dec 23] (d) after a good 80h ROM at C800 the scan resumes at D800: the ROM there runs, the image hidden inside the 64 KB at CC00 does not',
       m.reached and ctr(m, 3) == 1 and ctr(m, 4) == 1 and ctr(m, 5) == 0, 'reached=%s big=%d next=%d hidden=%d' % (m.reached, ctr(m, 3), ctr(m, 4), ctr(m, 5)))
    # GREEN: an ordinary 8 KB ROM below 80h still runs and a bad checksum is still skipped with a 2 KB step
    bad = bytearray(marker_rom(3))
    bad[-1] ^= 0x55
    m = boot_roms(B, [(0xC8000, bytes(bad)), (0xC8800, marker_rom(4))])
    ck('A22-5 [SPEC-romscan A22] GREEN: a ROM with a bad checksum is skipped with a 2 KB step (the ROM at C880 runs, the bad one does not)', m.reached and ctr(m, 3) == 0 and ctr(m, 4) == 1,
       'reached=%s bad=%d next=%d' % (m.reached, ctr(m, 3), ctr(m, 4)))


# ======================================================================================================================================================
# A23: INT 15h 86h wait bound and the private "bound fired" bit
# ======================================================================================================================================================
def run15(m, ax, cx=0, dx=0, es=0, bx=0, irq8_works=True, max_events=20000, max_insn=3_000_000):
    """INT 15h through the IVT, single-stepped. Virtual time: a HLT with IF=1 sleeps until the next interrupt: IRQ0 every 54,925 us (vector 08h) and, only if
    `irq8_works` and the RTC periodic enable (register B bit 6) is on, IRQ8 every 976.5625 us (vector 70h, status register C bit 6 set). Returns a dict."""
    uc = m.uc
    stub = m.stub
    for r, v in ((UC_X86_REG_AX, ax), (UC_X86_REG_BX, bx), (UC_X86_REG_CX, cx), (UC_X86_REG_DX, dx), (UC_X86_REG_DS, 0x40), (UC_X86_REG_ES, es), (UC_X86_REG_SS, 0x30),
                 (UC_X86_REG_SP, 0x100 - 6), (UC_X86_REG_EFLAGS, 0x2), (UC_X86_REG_SI, 0), (UC_X86_REG_DI, 0), (UC_X86_REG_BP, 0)):
        uc.reg_write(r, v)
    uc.mem_write(0x300 + 0x100 - 6, stub.to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little') + (0x0202).to_bytes(2, 'little'))
    off, seg = rd(m, 0x15 * 4), rd(m, 0x15 * 4 + 2)
    uc.reg_write(UC_X86_REG_CS, seg)
    pc = (seg << 4) + off
    ret = 0xF0000 + stub
    t0 = rd(m, 0x46C)
    t = 0.0
    n0, n8 = 54925.0, 976.5625
    ev0 = ev8 = n = 0
    total = 0
    while n < max_events and total < max_insn:
        uc.emu_start(pc, ret, 0, 1)
        total += 1
        cs, ip = uc.reg_read(UC_X86_REG_CS), uc.reg_read(UC_X86_REG_EIP) & 0xFFFF
        pc = (cs << 4) + ip
        if pc == ret:
            break
        if bytes(uc.mem_read(pc, 1)) == b'\xf4' and uc.reg_read(UC_X86_REG_EFLAGS) & 0x200:
            n += 1
            per_on = bool(m.cmos[0x0B] & 0x40) and irq8_works
            if per_on and n8 < n0:
                t, vec = n8, 0x70
                n8 += 976.5625
                m.cmos[0x0C] = 0x40
                ev8 += 1
            else:
                t, vec = n0, 0x08
                n0 += 54925.0
                ev0 += 1
            if not per_on:
                n8 = max(n8, t + 976.5625)
            fl = uc.reg_read(UC_X86_REG_EFLAGS)
            ip = (ip + 1) & 0xFFFF
            sp = (uc.reg_read(UC_X86_REG_SP) - 6) & 0xFFFF
            ss = uc.reg_read(UC_X86_REG_SS)
            uc.mem_write((ss << 4) + sp, ip.to_bytes(2, 'little') + cs.to_bytes(2, 'little') + (fl & 0xFFFF).to_bytes(2, 'little'))
            uc.reg_write(UC_X86_REG_SP, sp)
            uc.reg_write(UC_X86_REG_EFLAGS, fl & ~0x300)
            sg, of = rd(m, vec * 4 + 2), rd(m, vec * 4)
            uc.reg_write(UC_X86_REG_CS, sg)
            pc = (sg << 4) + of
    fl = uc.reg_read(UC_X86_REG_EFLAGS)
    return dict(ok=pc == ret, cf=fl & 1, ah=uc.reg_read(UC_X86_REG_EAX) >> 8 & 255, ticks=(rd(m, 0x46C) - t0) & 0xFFFF, us=t, ev0=ev0, ev8=ev8, flag=m.mem(0x4A0, 1)[0],
                bnd=pvx(m, 'RTC_BND'), per=bool(m.cmos[0x0B] & 0x40))


def a23(B):
    m = Machine(B['img'], B['syms'], cmos_default(), ram_kb=640)
    m.add_card(0x3D4)
    m.boot(0xF0000 + B['syms']['post_setup_hook'], max_insn=20_000_000)
    req = 1_000_000                                       # one second
    r = run15(m, 0x8600, cx=req >> 16, dx=req & 0xFFFF, irq8_works=False)
    ck('A23-1 [SPEC-services A23, dec 21] a one-second 86h wait with IRQ8 never delivered: the call returns (M13 sleeps for ever) after about 22 ticks (ceil(1 s / 54.925 ms) + 3), CF = 0, '
       'the flag is cleared, the periodic interrupt is off and the private bound-fired bit (RTC_BND bit 0) is SET',
       r['ok'] and not r['cf'] and 20 <= r['ticks'] <= 24 and r['flag'] == 0 and not r['per'] and r['bnd'] & 1, 'returned=%s cf=%d ticks=%d flag=%d periodic=%s bnd=%02X' % (r['ok'], r['cf'], r['ticks'], r['flag'], r['per'], r['bnd']))
    r = run15(m, 0x8600, cx=req >> 16, dx=req & 0xFFFF, irq8_works=True)
    ck('A23-2 [SPEC-services A23, dec 21] the same wait with IRQ8 working: it ends on the count before the bound (about 1 s, 18..20 ticks), CF = 0, and the bound-fired bit is CLEAR '
       '(it was set by the previous wait: cleared at the start of this one)', r['ok'] and not r['cf'] and 17 <= r['ticks'] <= 20 and r['ev8'] > 900 and not r['bnd'] & 1 and r['flag'] == 0 and not r['per'],
       'returned=%s ticks=%d irq8 events=%d bnd=%02X' % (r['ok'], r['ticks'], r['ev8'], r['bnd']))
    r = run15(m, 0x8600, cx=0x0100 >> 0, dx=0, irq8_works=False, max_events=60_000)
    ck('A23-3 [SPEC-services A23] a long request (16,777,216 us = about 305 ticks) is bounded in ticks, not cut short: IRQ8 dead, the bound fires after ceil(N / 54.925 ms) + 3 ticks (308..310)',
       r['ok'] and 306 <= r['ticks'] <= 311 and r['bnd'] & 1, 'ticks=%d bnd=%02X' % (r['ticks'], r['bnd']))
    # 83h: not bounded (set returns at once, arms, and stays armed; no tick count ends it)
    m.uc.mem_write(0x500, b'\x00')
    bnd0 = pvx(m, 'RTC_BND')
    r = run15(m, 0x8300, cx=0, dx=50_000, es=0, bx=0x500, irq8_works=False)
    for _ in range(40):
        m.int(0x08, max_insn=200_000)
    still = m.mem(0x4A0, 1)[0] & 1
    ck('A23-4 [SPEC-services A23, dec 21] 83h is NOT bounded: after the call returns and 40 more timer ticks with no IRQ8 the event is still armed (RTC_FLG bit 0) and the user flag is still 0',
       r['ok'] and not r['cf'] and still == 1 and m.mem(0x500, 1)[0] == 0 and pvx(m, 'RTC_BND') == bnd0, 'flag=%02X user=%02X' % (m.mem(0x4A0, 1)[0], m.mem(0x500, 1)[0]))
    r = run15(m, 0x8600, cx=0, dx=1000, irq8_works=True)
    ck('A23-5 [ATLAS] GREEN: while an 83h event is armed a new 86h answers busy (CF = 1, AH = 80h) and does not touch the armed event', r['ok'] and r['cf'] and r['ah'] == 0x80, 'cf=%d ah=%02X' % (r['cf'], r['ah']))
    run15(m, 0x8301, irq8_works=True)                     # cancel
    ck('A23-6 [ATLAS] GREEN: 83h AL=1 cancels the event (RTC_FLG clear, periodic interrupt off)', m.mem(0x4A0, 1)[0] == 0 and not m.cmos[0x0B] & 0x40, 'flag=%02X B=%02X' % (m.mem(0x4A0, 1)[0], m.cmos[0x0B]))


SECTIONS = collections.OrderedDict([
    ('A4', (a4, ['A4-1', 'A4-2', 'A4-3', 'A4-4', 'A4-5'])),
    ('A17', (a17, ['A17-1', 'A17-2', 'A17-3', 'A17-4', 'A17-6', 'A17-7'])),
    ('A18', (a18, ['A18-1', 'A18-2', 'A18-4', 'A18-5', 'A18-6', 'A18-7'])),
    ('A19', (a19, ['A19-1', 'A19-2'])),
    ('A20', (a20, ['A20-1', 'A20-2', 'A20-3', 'A20-4', 'A20-5'])),
    ('A21', (a21, ['A21-1', 'A21-2', 'A21-4'])),
    ('A22', (a22, ['A22-1', 'A22-2', 'A22-3', 'A22-4'])),
    ('A23', (a23, ['A23-1', 'A23-2', 'A23-3'])),
])
# for each section, the checks the -DM14_NO_G5 build (= M13 behaviour) must FAIL (the RED partners)
RED_EXPECT = {name: v[1] for name, v in SECTIONS.items()}
# guard fixtures: a build with ONE deliberate defect (the switch is in the ROM source, off by default) must fail the named checks of its section
FIXTURES = [
    ('-DBUG_G5_LOWFIRST', 'A4', ['A4-2']),                    # Error-register scan lowest bit first
    ('-DBUG_G5_DF_FIRST', 'A4', ['A4-3', 'A4-4', 'A4-5']),    # DF tested before DRDY on ABRT
    ('-DBUG_G5_MCR_CLEAR', 'A17', ['A17-5']),                 # DTR/RTS lowered on exit
    ('-DBUG_G5_NOWRAP', 'A18', ['A18-2', 'A18-6']),           # no midnight adjustment of the elapsed ticks
    ('-DBUG_G5_NOCAP', 'A18', ['A18-3']),                     # no pass-count cap
    ('-DBUG_G5_BEEP_STI_LATE', 'A19', ['A19-1', 'A19-2']),    # STI only after the tone
    ('-DBUG_G5_RTC_SINGLE', 'A20', ['A20-2', 'A20-3']),       # no second RTC capture
    ('-DBUG_G5_RTC_CLI_ENTRY', 'A20', ['A20-6']),             # interrupts off from entry, through the UIP poll
    ('-DBUG_WD_RESUME_2K', 'A21', ['A21-1', 'A21-2']),        # the M13 resume (2 KB past the start, from 0:05F2)
    ('-DBUG_G5_SUM16', 'A22', ['A22-2']),                     # the checksum stops at 64 KB
    ('-DBUG_G5_NOREFUSE', 'A22', ['A22-3']),                  # no refusal of a span that passes E0000
    ('-DBUG_G5_NOBNDSET', 'A23', ['A23-1']),                  # the bound ends the wait but sets no bit
    ('-DBUG_G5_BND_NOCLEAR', 'A23', ['A23-2']),               # the bit is not cleared at the start of a wait
]


def run(defs, only=None):
    RES.clear()
    B = get_build(defs)
    for name, (fn, _) in SECTIONS.items():
        if only and name not in only:
            continue
        try:
            fn(B)
        except Exception as e:                                  # a section that cannot run is reported as such, never as a pass
            import traceback
            traceback.print_exc()
            RES[name + '-ERROR'] = (False, 'section raised %r' % e)
    return dict(RES)


def show(r):
    for k, (ok, msg) in r.items():
        print('PASS' if ok else 'FAIL', k, '|', msg)
    print('  %d PASS %d FAIL' % (sum(1 for v in r.values() if v[0]), sum(1 for v in r.values() if not v[0])))


if __name__ == '__main__':
    only = None
    defs = None
    for a in sys.argv[1:]:
        if a.startswith('--only='):
            only = a[7:].split(',')
        if a.startswith('--defs='):
            defs = tuple(x for x in a[7:].split(' ') if x)
    if defs is not None:
        print('--- one build, defs', defs)
        show(run(defs, only))
        sys.exit(0)
    print('--- good build')
    g = run((), only)
    show(g)
    print('--- -DM14_NO_G5 build (the M13 behaviour): the RED partners must FAIL')
    o = run(('-DM14_NO_G5',), only)
    show(o)
    bad = False
    for sec, names in RED_EXPECT.items():
        if only and sec not in only:
            continue
        for n in names:
            hit = [k for k in o if k.startswith(n + ' ') or k == n]
            fired = bool(hit) and not o[hit[0]][0]
            print('PASS RED' if fired else 'FAIL RED', n, 'fails on the M13 behaviour' if fired else 'DID NOT FAIL on the M13 behaviour')
            bad |= not fired
    for flag, sec, names in FIXTURES:
        if only and sec not in only:
            continue
        f = run((flag,), [sec])
        for n in names:
            hit = [k for k in f if k.startswith(n + ' ') or k == n]
            fired = bool(hit) and not f[hit[0]][0]
            print('PASS RED' if fired else 'FAIL RED', flag, n, 'fails' if fired else 'DID NOT FAIL')
            bad |= not fired
    gf = sum(1 for v in g.values() if not v[0])
    print('SUMMARY good %d PASS %d FAIL; NO_G5 %d PASS %d FAIL; %s' % (len(g) - gf, gf, sum(1 for v in o.values() if v[0]), sum(1 for v in o.values() if not v[0]),
                                                                  'OK' if not gf and not bad else 'FAILED'))
    sys.exit(0 if not gf and not bad else 1)
