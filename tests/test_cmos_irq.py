# SPDX-License-Identifier: MIT
"""CMOS accesses with interrupts on (issue 12).  python tests/test_cmos_irq.py [-DM19_NO_CMOSIF] [board ...]   (default: pb686 ibm5170)
Exit 0 all PASS, 1 any FAIL.  With -DM19_NO_CMOSIF the fix is taken out and the U, B and M rows must FAIL (tools/m19_changes.json, RED).
Evidence label U: a CPU model.  Nothing here ran on a board.

THE MODEL: the worst interrupt at the worst moment.  Whenever the ROM reads or writes port 71h while the CPU would take an interrupt (IF = 1), one is taken
just before it, and it leaves the CMOS index at 0Dh, as Atlas's own INT 70h handler does (row C1 runs that handler).  Port 71h then answers for, or changes,
register 0Dh.  With IF = 0 nothing happens.

C1 the real INT 70h handler leaves index 0Dh   C2 the model does hurt a read made with interrupts on (index and data by hand)
U1 cmos_rd, every register, IF = 1 and 0: the right value, IF and CF = 0 and all other registers as before   U2 cmos_wr, 10h-3Fh, the same
B1 INT 19h called with interrupts on, for each boot order: CMOS 39h reaches BOOT_ORD (and 3Dh BOOT_EXT on a board with ATAPI)
M1 the monitor's "cmos set" changes the register it was given and no other
A1 INT 1Ah AH=02h-05h, INT 15h AH=88h and AH=83h   A2 INT 1Ah AH=06h and 07h (v0.95)   P1 the whole POST, up to INT 19h: no access to port 71h with interrupts on"""
import sys, re
sys.path.insert(0, 'tests'); sys.path.insert(0, 'tools')
from harness import *
from priv import PH

DEFS = tuple(a for a in sys.argv[1:] if a.startswith('-D'))
BOARDS = [a for a in sys.argv[1:] if not a.startswith('-')] or ['pb686', 'ibm5170']
tally = collections.Counter()


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:300], flush=True)


class Irq(Machine):
    armed = False
    def _hit(self):
        uc = self.uc
        if self.armed and uc.reg_read(UC_X86_REG_EFLAGS) & 0x200:
            ip = uc.reg_read(UC_X86_REG_EIP)
            near = max((v, k) for k, v in self.syms.items() if v <= ip and '.' not in k)
            self.hits.append('%s, register %02X' % (near[1], self.cidx))
            self.cidx = 0x0D
    def _in(self, uc, port, size, ud):
        if port == 0x71: self._hit()
        return super()._in(uc, port, size, ud)
    def _out(self, uc, port, size, val, ud):
        if port == 0x71: self._hit()
        return super()._out(uc, port, size, val, ud)


def booted(B, cmos=None):
    m = Irq(*B, cmos or cmos_default(), ram_kb=1024)
    m.hits, m.armed = [], True
    m.add_card(0x3D4)
    if 'mon_window' in B[1]: m.uc.mem_write(0xF0000 + B[1]['mon_window'], b'\xC3')          # no timer in the model
    end = 0xF0000 + B[1]['int19']
    cs, ip = m.boot(end, max_insn=80_000_000)
    m.done = (cs << 4) + ip == end
    m.post_hits, m.hits = m.hits, []
    return m


REGS = dict(bx=UC_X86_REG_BX, cx=UC_X86_REG_CX, dx=UC_X86_REG_DX, si=UC_X86_REG_SI, di=UC_X86_REG_DI, bp=UC_X86_REG_BP)
def near(m, sym, ax, iflag, max_insn=200_000):
    """a near call with IF as asked; -> AX, FLAGS, the other registers unchanged"""
    m.uc.reg_write(UC_X86_REG_EFLAGS, 0x202 if iflag else 2)
    m.uc.reg_write(UC_X86_REG_AX, ax)
    for i, r in enumerate(REGS.values()): m.uc.reg_write(r, 0x1111 * (i + 1))
    m.call(sym, max_insn=max_insn)
    same = all(m.uc.reg_read(r) == 0x1111 * (i + 1) for i, r in enumerate(REGS.values())) and m.uc.reg_read(UC_X86_REG_SP) == 0x100
    return m.uc.reg_read(UC_X86_REG_AX), m.uc.reg_read(UC_X86_REG_EFLAGS), same


def soft_int(m, n, ax, iflag, **regs):
    """INT n from a caller with IF as asked, run to its return"""
    uc = m.uc
    ret = m.stub
    uc.reg_write(UC_X86_REG_SS, 0x30); uc.reg_write(UC_X86_REG_SP, 0x100 - 6)
    uc.mem_write(0x400 - 6, ret.to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little') + (0x202 if iflag else 2).to_bytes(2, 'little'))
    uc.reg_write(UC_X86_REG_AX, ax)
    for k, v in regs.items(): uc.reg_write(REGS[k], v)
    off, seg = (int.from_bytes(m.uc.mem_read(n * 4 + i, 2), 'little') for i in (0, 2))
    uc.reg_write(UC_X86_REG_EFLAGS, 2); uc.reg_write(UC_X86_REG_CS, seg)
    uc.emu_start((seg << 4) + off, 0xF0000 + ret, 0, 3_000_000)
    return {k: uc.reg_read(r) for k, r in dict(REGS, ax=UC_X86_REG_AX, fl=UC_X86_REG_EFLAGS, ip=UC_X86_REG_EIP).items()}


EQU = {k: int(v, 16) for k, v in re.findall(r'^(MB_\w+)\s+equ\s+0x([0-9A-Fa-f]+)', (ROOT / 'src/core/serial.asm').read_text(errors='replace'), re.M)}
def monitor(m, line):
    """one monitor command as mon_run gives it out: words split by mtok, then the command itself, interrupts on, nothing printed"""
    for s in ('mputs', 'mputc'): m.uc.mem_write(0xF0000 + m.syms[s], b'\xC3')
    m.uc.reg_write(UC_X86_REG_DS, 0); m.uc.reg_write(UC_X86_REG_ES, 0)
    m.uc.mem_write(EQU['MB_BUF'], line + b'\0')
    m.call('mtok')
    m.uc.reg_write(UC_X86_REG_EFLAGS, 0x202)
    m.call('c_cmos')


def board(bd):
    B = build(DEFS, board=bd)
    syms = B[1]
    prof = (ROOT / 'boards' / bd / 'profile.inc').read_text(errors='replace')
    atapi = bool(re.search(r'^\s*%define\s+ATLAS_ATAPI\b', prof, re.M))
    m = booted(B)
    check('P1 %s: POST reads and writes CMOS with interrupts off only' % bd, m.done and not m.post_hits, m.post_hits[:6] or 'done=%s' % m.done)

    m.cmos[0x0C] = 0xC0
    m.uc.mem_write(PH('NMI_FLG'), b'\x01')                        # POST is over
    m.cidx = 0x39
    r = soft_int(m, 0x70, 0, True)
    check('C1 %s: the INT 70h handler leaves the CMOS index at 0Dh' % bd, m.cidx == 0x0D and r['ip'] == m.stub, 'index %02X' % m.cidx)
    m.cmos[0x39] = 0x01; m.cmos[0x0D] = 0x80
    code = m.stub - 6                                              # free ROM space, copy in memory only: mov al,39h / out 70h / in 71h
    m.uc.mem_write(0xF0000 + code, bytes.fromhex('B039E670E471'))
    m.syms['by_hand'] = code
    ax, _, _ = near(m, 'by_hand', 0, True); bx, _, _ = near(m, 'by_hand', 0, False)
    check('C2 %s: the model gives register 0Dh to an unprotected read with IF = 1, not with IF = 0' % bd, ax & 255 == 0x80 and bx & 255 == 1, 'IF=1 %02X, IF=0 %02X' % (ax & 255, bx & 255))
    del m.syms['by_hand']
    m.uc.mem_write(0xF0000 + code, b'\xFF' * 6)

    pat = {r: (r * 5 + 0x23) & 0x7F for r in range(0x10, 0x40)}
    for iflag in (1, 0):
        bad = []
        for r, v in pat.items():
            m.cmos[r] = v
            ax, fl, same = near(m, 'cmos_rd', r, iflag)
            if ax & 255 != v or bool(fl & 0x200) != bool(iflag) or fl & 1 or not same: bad.append('%02X: %02X for %02X, flags %04X' % (r, ax & 255, v, fl))
        check('U1 %s: cmos_rd, caller IF = %d' % (bd, iflag), not bad, bad[:3] or '%d registers' % len(pat))
        bad = []
        for r, v in pat.items():
            old = bytes(m.cmos)
            ax, fl, same = near(m, 'cmos_wr', (v ^ 0x55) << 8 | r, iflag)
            want = bytearray(old); want[r] = v ^ 0x55
            if m.cmos != want or bool(fl & 0x200) != bool(iflag) or fl & 1 or not same: bad.append('%02X: %02X, 0Dh = %02X, flags %04X' % (r, m.cmos[r], m.cmos[0x0D], fl))
            m.cmos[:] = old
        check('U2 %s: cmos_wr, caller IF = %d' % (bd, iflag), not bad, bad[:3] or '%d registers' % len(pat))

    m.hits = []
    end = 0xF0000 + syms['int19.rd1']                              # the first disk read: both settings have been read
    got = []
    for order in (0, 1, 2):
        m.cmos[0x39], m.cmos[0x3D] = order, 0x40 | order
        m.uc.mem_write(PH('BOOT_ORD'), b'\xEE'); m.uc.mem_write(PH('BOOT_SEL'), b'\0')
        m.uc.reg_write(UC_X86_REG_EFLAGS, 0x202)
        m.uc.reg_write(UC_X86_REG_CS, 0xF000)
        m.uc.emu_start(0xF0000 + syms['int19'], end, 0, 2_000_000)
        got.append((order, m.mem(PH('BOOT_ORD'), 1)[0]) + ((0x40 | order, m.mem(PH('BOOT_EXT'), 1)[0]) if atapi else ()))
    check('B1 %s: INT 19h takes the boot settings that are in CMOS' % bd, all(g[0] == g[1] and (len(g) == 2 or g[2] == g[3]) for g in got), '(39h, BOOT_ORD%s) %s; taken with IF = 1: %s' % (', 3Dh, BOOT_EXT' if atapi else '', got, m.hits[:4] or 'none'))

    m = booted(build(tuple(DEFS) + ('-DATLAS_MONITOR',), board=bd))          # 0.96: the monitor's `cmos set` is a build option
    m.hits = []
    old = bytes(m.cmos)
    monitor(m, b'cmos set 2d 5a')
    want = bytearray(old); want[0x2D] = 0x5A
    check('M1 %s: the monitor changes the CMOS register it was given and no other' % bd, m.cmos == want, 'changed: %s; taken with IF = 1: %s' % (['%02X=%02X' % (i, b) for i, (a, b) in enumerate(zip(old, m.cmos)) if a != b], m.hits[:4] or 'none'))

    m = booted(B)
    m.cmos[4], m.cmos[2], m.cmos[0], m.cmos[9], m.cmos[8], m.cmos[7], m.cmos[0x32] = 0x12, 0x34, 0x56, 0x26, 0x12, 0x27, 0x20
    m.cmos[0x30], m.cmos[0x31], m.hits = 0x00, 0x04, []
    t, d, e = soft_int(m, 0x1A, 0x0200, True), soft_int(m, 0x1A, 0x0400, True), soft_int(m, 0x15, 0x8800, True)
    ok = (t['cx'], t['dx'] >> 8, d['cx'], d['dx'], e['ax']) == (0x1234, 0x56, 0x2026, 0x1227, 0x0400)
    soft_int(m, 0x1A, 0x0300, True, cx=0x0102, dx=0x0300); soft_int(m, 0x1A, 0x0500, True, cx=0x2027, dx=0x0104)
    ok &= [m.cmos[i] for i in (4, 2, 0, 0x32, 9, 8, 7)] == [1, 2, 3, 0x20, 0x27, 1, 4]
    soft_int(m, 0x15, 0x8300, True, cx=1, dx=0, bx=0x500); soft_int(m, 0x15, 0x8301, True)      # start a wait, cancel it: rtc_arm, rtc_off
    check('A1 %s: INT 1Ah AH=02h-05h, INT 15h AH=88h and AH=83h' % bd, ok and not m.hits, m.hits[:4] or 'values as set')
    m.hits, m.cmos[0x0B] = [], 0x02
    r = soft_int(m, 0x1A, 0x0600, True, cx=0x0708, dx=0x0900)
    on = (r['fl'] & 1, m.cmos[5], m.cmos[3], m.cmos[1], m.cmos[0x0B])
    s = soft_int(m, 0x1A, 0x0700, True)
    check('A2 %s: INT 1Ah AH=06h and 07h reach the alarm registers and status B with interrupts off' % bd,
          on == (0, 7, 8, 9, 0x22) and not s['fl'] & 1 and m.cmos[0x0B] == 0x02 and not m.hits, m.hits[:4] or 'set %s, B after 07h %02X' % (on, m.cmos[0x0B]))


if __name__ == '__main__':
    for bd in BOARDS: board(bd)
    print('PASS %d FAIL %d' % (tally['PASS'], tally['FAIL']))
    sys.exit(1 if tally['FAIL'] or not tally['PASS'] else 0)
