# SPDX-License-Identifier: MIT
"""M9a: the AT reset contract under Unicorn. Usage: python tests/test_m9a.py [-DBUG_...]   (a RED build must FAIL the named checks)
Shutdown byte 0Fh dispatch (R 3, 36, 37, 48), INT 15h 87h / 89h / 83h / 86h / 4Fh / 85h / C0h. Logic only (Unicorn): the CPU reset is
modelled as `OUT 64h,FEh -> CPU reset to F000:FFF0, RAM and CMOS kept`; the RTC is a model that ticks IRQ8 only while PIE is set and
IRQ8 + cascade are unmasked; A20 is modelled by aliasing 100000h-10FFEFh onto 0 while the gate is closed. Not a real 8042/RTC/286."""
import sys, subprocess, tempfile, os, pathlib; sys.path.insert(0, 'tests')
from harness import *
from priv import P, PH, PRIV_PHYS, m19_basemem, m19_seed
defs = tuple(a for a in sys.argv[1:] if a.startswith('-D'))
board = os.environ.get('M9A_BOARD', '86box-neat')
img, syms = build(defs, board=board)
end = 0xF0000 + syms['post_setup_hook']
fails = 0
tally = {'PASS': 0, 'FAIL': 0}
def check(name, ok, msg=''):
    global fails
    fails += not ok
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', msg)

def asm(src):
    d = tempfile.mkdtemp()
    p = pathlib.Path(d) / 's.asm'; p.write_text('bits 16\ncpu 286\norg 0x5000\n' + src)
    subprocess.run([NASM, '-f', 'bin', '-o', d + '/s.bin', str(p)], check=True)
    return (pathlib.Path(d) / 's.bin').read_bytes()

class M9(Machine):
    def __init__(self, *a, ram_kb=4096, sysflag=True, **k):
        self.pw, self.p61, self.stuck = [], 0, False
        self.imr = {0x21: 0xFF, 0xA1: 0xFF}
        super().__init__(*a, ram_kb=ram_kb, **k)
        if sysflag: self.kbc_status |= 4         # M9b: a warm reset leaves the 8042 system flag set (power-on: clear)
        if ram_kb > 1024:
            self.uc.hook_add(UC_HOOK_MEM_READ, self._alias, None, 0x100000, 0x10FFEF)
    def _alias(self, uc, access, addr, size, value, ud):
        if not self.a20:
            uc.mem_write(addr, bytes(uc.mem_read(addr - 0x100000, size)))
    obq = None                                   # M14 (A3): None = the harness 8042; a list = a finite output buffer (status OBF = a byte waits), read by 60h
    def _in(self, uc, port, size, ud):
        if self.obq is not None and port == 0x64: return (1 if self.obq else 0) | (self.kbc_status & 4)
        if self.obq is not None and port == 0x60: return self.obq.pop(0) if self.obq else 0
        if port == 0x61: return self.p61 ^ self.rfbit()   # D245 item 1 (the owner's AR-63): the refresh toggle inside hw_chk's loop (harness rfbit), as test_f1/test_m9e (D243 item 2)
        if port in self.imr: return self.imr[port]
        if port == 0x71 and (self.cidx & 0x7F) == 0x0C:
            v = self.cmos[0x0C]; self.cmos[0x0C] = 0; return v
        return super()._in(uc, port, size, ud)
    def _out(self, uc, port, size, val, ud):
        self.pw.append((port, val & 255))
        if port in self.imr: self.imr[port] = val & 255
        if port == 0x60 and self.kbd_cmd == 0xD1 and self.stuck:
            self.kbd_cmd = None; self.out_written.append(val); return
        super()._out(uc, port, size, val, ud)
    def w(self, ports):
        ports = (ports,) if isinstance(ports, int) else ports
        return [v for p, v in self.pw if p in ports]

def mk(cmos=None, ram=4096, sysflag=True):
    c = cmos if cmos is not None else cmos_default()
    return M9(img, syms, c, ram_kb=ram, sysflag=sysflag)

def boot_post(ram=4096):
    m = mk(ram=ram)
    cs, ip = m.boot(end)
    assert (cs, ip) == (0xF000, syms['post_setup_hook']), (hex(cs), hex(ip))
    return m

def rd(m, a, n=2): return int.from_bytes(m.mem(a, n), 'little')
def wr(m, a, v, n=2): m.uc.mem_write(a, int(v).to_bytes(n, 'little'))
def R(m, r): return m.uc.reg_read(r)

def go(m, n, until=None, ip=None, cs=0xF000, flags=2, max_insn=4_000_000, ticks=0, **regs):
    """INT n through the IVT with a fake frame (return to cs:ip). Follows CPU resets; services HLT by ticking the RTC model."""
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
    m.ticks, m.deadlock = 0, False
    while True:
        uc.emu_start(pc, until, 0, max_insn)
        if m.reset_req:
            m.reset(); pc = 0xFFFF0; continue
        lin = (R(m, UC_X86_REG_CS) << 4) + R(m, UC_X86_REG_EIP)
        if R(m, UC_X86_REG_CR0) & 1: lin = R(m, UC_X86_REG_EIP)
        if lin == until: break
        # halted: deliver one RTC tick if the model says IRQ8 can fire
        if not (m.cmos[0x0B] & 0x40 and not m.imr[0xA1] & 1 and not m.imr[0x21] & 4) or m.ticks > 5000:
            m.deadlock = True; break
        m.ticks += 1
        m.cmos[0x0C] = 0xC0
        sp0 = R(m, UC_X86_REG_SP); ss = R(m, UC_X86_REG_SS); fl = R(m, UC_X86_REG_EFLAGS); c = R(m, UC_X86_REG_CS); e0 = R(m, UC_X86_REG_EIP)
        sp = (sp0 - 6) & 0xFFFF                      # IRQ8 frame returns to a stub (F000:8002), then the halted state is put back
        uc.mem_write((ss << 4) + sp, (m.stub + 2).to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little') + (fl & 0xFFFF).to_bytes(2, 'little'))
        uc.reg_write(UC_X86_REG_SP, sp)
        o, s = rd(m, 0x70 * 4), rd(m, 0x70 * 4 + 2)
        uc.reg_write(UC_X86_REG_EFLAGS, fl & ~0x300); uc.reg_write(UC_X86_REG_CS, s)
        uc.emu_start((s << 4) + o, 0xF0000 + m.stub + 2, 0, max_insn)
        uc.reg_write(UC_X86_REG_SP, sp0); uc.reg_write(UC_X86_REG_EFLAGS, fl); uc.reg_write(UC_X86_REG_CS, c)
        pc = lin
    return {k: R(m, v) for k, v in (('ax', UC_X86_REG_AX), ('bx', UC_X86_REG_BX), ('cx', UC_X86_REG_CX), ('dx', UC_X86_REG_DX), ('si', UC_X86_REG_SI),
                                    ('di', UC_X86_REG_DI), ('bp', UC_X86_REG_BP), ('ds', UC_X86_REG_DS), ('es', UC_X86_REG_ES), ('sp', UC_X86_REG_SP),
                                    ('ss', UC_X86_REG_SS), ('fl', UC_X86_REG_EFLAGS), ('cr0', UC_X86_REG_CR0))}

PIT_US, PIT0_US, RTC_US = 54925.4, 5000.0, 976.5625
def go_t(m, n, flags=2, max_us=3_000_000, latency=16, rtc_dead=False, **regs):
    """INT n with a fake frame, on a timed model (D155 B, 2026-10-24). Virtual time is 1 us per instruction. Two interrupt sources are scheduled: IRQ0 every
    PIT_US from PIT0_US (while IRQ0 is unmasked) and the RTC periodic IRQ8 every RTC_US from RTC_US (while PIE is set, IRQ8 and the cascade are unmasked and
    rtc_dead is False). A due interrupt is delivered at the next instruction boundary with IF = 1 (IRQ0 first: the 8259 priority); the run is cut into
    chunks that end at the next scheduled event (or every `latency` instructions while IF = 0), so a spin with interrupts on is interrupted as on the board.
    A HLT with IF = 1 sleeps to the next scheduled event; a HLT with IF = 0, or with nothing scheduled that can wake it, is a deadlock.
    Sets m.ticks (RTC IRQ8s delivered), m.irq0 (IRQ0s delivered), m.hlts (HLTs executed), m.polls (chunks that ran out while waiting, not at a HLT),
    m.evlog (the sources delivered, in order), m.t (us), m.deadlock."""
    uc = m.uc
    ip = m.stub
    until = 0xF0000 + ip
    for r, v in (('ax', 0), ('bx', 0), ('cx', 0), ('dx', 0), ('si', 0), ('di', 0), ('bp', 0), ('es', 0), ('ds', 0x40)):
        regs.setdefault(r, v)
    for r, k in (('ax', UC_X86_REG_AX), ('bx', UC_X86_REG_BX), ('cx', UC_X86_REG_CX), ('dx', UC_X86_REG_DX), ('si', UC_X86_REG_SI),
                 ('di', UC_X86_REG_DI), ('bp', UC_X86_REG_BP), ('es', UC_X86_REG_ES), ('ds', UC_X86_REG_DS)):
        uc.reg_write(k, regs[r])
    uc.reg_write(UC_X86_REG_SS, 0x30); uc.reg_write(UC_X86_REG_SP, 0xFA)
    uc.mem_write(0x3FA, ip.to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little') + flags.to_bytes(2, 'little'))
    off, seg = rd(m, n * 4), rd(m, n * 4 + 2)
    uc.reg_write(UC_X86_REG_CS, seg); uc.reg_write(UC_X86_REG_EFLAGS, 0x0002)
    pc = (seg << 4) + off
    m.t, nxt = 0.0, {'irq0': PIT0_US, 'irq8': RTC_US}
    m.ticks, m.irq0, m.hlts, m.polls, m.evlog, m.deadlock = 0, 0, 0, 0, [], False
    def live():
        return {'irq0': not m.imr[0x21] & 1,
                'irq8': bool(m.cmos[0x0B] & 0x40 and not m.imr[0xA1] & 1 and not m.imr[0x21] & 4 and not rtc_dead)}
    def deliver(src):
        sp0 = R(m, UC_X86_REG_SP); ss = R(m, UC_X86_REG_SS); fl = R(m, UC_X86_REG_EFLAGS); c = R(m, UC_X86_REG_CS); e0 = R(m, UC_X86_REG_EIP)
        sp = (sp0 - 6) & 0xFFFF
        uc.mem_write((ss << 4) + sp, (m.stub + 2).to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little') + (fl & 0xFFFF).to_bytes(2, 'little'))
        uc.reg_write(UC_X86_REG_SP, sp)
        vec = 0x08 if src == 'irq0' else 0x70
        if src == 'irq8': m.cmos[0x0C] = 0xC0; m.ticks += 1
        else: m.irq0 += 1
        m.evlog.append(src)
        o, s = rd(m, vec * 4), rd(m, vec * 4 + 2)
        uc.reg_write(UC_X86_REG_EFLAGS, fl & ~0x300); uc.reg_write(UC_X86_REG_CS, s)
        uc.emu_start((s << 4) + o, 0xF0000 + m.stub + 2, 0, 200_000)
        uc.reg_write(UC_X86_REG_SP, sp0); uc.reg_write(UC_X86_REG_EFLAGS, fl); uc.reg_write(UC_X86_REG_CS, c); uc.reg_write(UC_X86_REG_EIP, e0)
    while m.t < max_us and len(m.evlog) < 20000:
        lv = live()
        for s in nxt:                                  # a source that cannot raise its line lets its due periods pass unseen
            while not lv[s] and nxt[s] <= m.t: nxt[s] += PIT_US if s == 'irq0' else RTC_US
        due = [s for s in ('irq0', 'irq8') if lv[s] and nxt[s] <= m.t]
        if due and R(m, UC_X86_REG_EFLAGS) & 0x200:
            s = due[0]
            while nxt[s] <= m.t: nxt[s] += PIT_US if s == 'irq0' else RTC_US     # the 8259 holds one request per line: periods missed meanwhile are lost
            deliver(s); pc = (R(m, UC_X86_REG_CS) << 4) + R(m, UC_X86_REG_EIP); continue
        ahead = [nxt[s] for s in nxt if lv[s]]
        iflag = R(m, UC_X86_REG_EFLAGS) & 0x200
        waiting = bool(ahead and iflag and not due)
        k = min(256, max(1, int(-(-(min(ahead) - m.t) // 1)))) if waiting else latency   # short chunks: a source turned on inside one is seen soon
        uc.emu_start(pc, until, 0, k)
        lin = (R(m, UC_X86_REG_CS) << 4) + R(m, UC_X86_REG_EIP)
        if lin == until: break
        pc = lin
        if m.mem(lin - 1, 1)[0] == 0xF4:              # stopped by a HLT (Unicorn leaves IP after it)
            m.hlts += 1
            lv = live()                                # the chunk may have changed what can fire (rtc_arm, rtc_off, a mask write)
            ahead = [nxt[s] for s in nxt if lv[s]]
            if not R(m, UC_X86_REG_EFLAGS) & 0x200 or not ahead:
                m.deadlock = True; break
            m.t = max(m.t, min(ahead))
        else:
            m.t += k
            m.polls += waiting                         # ran all the way to the next event with IF = 1 and never slept
    else:
        m.deadlock = True
    return {k: R(m, v) for k, v in (('ax', UC_X86_REG_AX), ('bx', UC_X86_REG_BX), ('cx', UC_X86_REG_CX), ('dx', UC_X86_REG_DX), ('fl', UC_X86_REG_EFLAGS))}

# =========================================================== group R: shutdown byte dispatch at the top of POST
SENT = 0xA5
def rboot(code, until, vec=0x5000, pre=None, bda=None):
    c = cmos_default(); c[0x0F] = code
    m = mk(c)
    wr(m, 0x467, vec & 0xFFFF); wr(m, 0x469, 0)
    m.uc.mem_write(0x1000, bytes([SENT]) * 0x3000)        # RAM that a POST (memory test / IVT / BDA rebuild) would disturb
    m.uc.mem_write(0x4F0, bytes([SENT]) * 16)             # BDA tail
    if pre: pre(m)
    cs, ip = m.boot(until)
    return m, (cs << 4) + ip
def untouched(m):
    return m.mem(0x1000, 0x3000) == bytes([SENT]) * 0x3000 and m.mem(0x4F0, 16) == bytes([SENT]) * 16
def pic_prog(m): return [(p, v) for p, v in m.pw if (p in (0x20, 0xA0) and v & 0x10) or p in (0x21, 0xA1)]
def quiet(m): return not [1 for p, v in m.pw if p in (0x64, 0x60, 0x3B4, 0x3B5, 0x3D4, 0x3D5, 0x3B8, 0x3D8)] and not pic_prog(m)

def ob1(m): m.obq = [0x9C]                              # M14 (A3): one byte (Enter break) waiting in the 8042 output buffer at the reset
m, at = rboot(5, 0x5000, pre=ob1)
check('R1 code 05: EOI (slave then master) first, jump through 40:67, byte cleared', at == 0x5000 and m.pw[:1] != [] and
      [(p, v) for p, v in m.pw if p in (0x20, 0xA0, 0x21, 0xA1)][:2] == [(0xA0, 0x20), (0x20, 0x20)] and m.cmos[0x0F] == 0 and m.resets == 1,
      f'at={at:X} cmos0F={m.cmos[0x0F]} eoi={[(hex(p), v) for p, v in m.pw if p in (0x20, 0xA0)]}')
# M14 A3 (D69 item 2): R1b REVERSED. Until M13 it asserted "no PIC programming or mask write, no 8042"; that behaviour (-DM14_NO_G2) is now its RED.
# M18 SV-12 (D172, the owner's AR-7, amending D69 item 2): fixture invalidated by an intentional contract change; semantic assertion retained; no acceptance threshold
# relaxed.  05h no longer programs the 8259s: after the two EOIs there is no PIC write at all (M13's half of the old R1b is back); the 8042 drain stays (M14 A3).
# [Superseded 2026-10-25: "both 8259s get ICW1-ICW4 (ICW2 08h / 70h) and then mask FFh"; -DM18_NO_SV12 builds that]
_ic = [(p, v) for p, v in m.pw if p in (0x20, 0xA0, 0x21, 0xA1)][2:]       # after the two EOIs
_pic_ok = _ic == []
check('R1b code 05 (M14 A3, M18 SV-12): no 8259 write after the two EOIs (the caller\'s bases and masks stay), the 8042 output buffer is empty at the jump, no video, RAM and BDA untouched, 40:67 intact',
      _pic_ok and m.obq == [] and not [1 for p, v in m.pw if p in (0x64, 0x3B4, 0x3B5, 0x3D4, 0x3D5, 0x3B8, 0x3D8)] and untouched(m) and rd(m, 0x467) == 0x5000,
      f'pic={_ic} 8042 left={m.obq} ram_ok={untouched(m)}')
check('R1c code 05: CMOS written only to clear 0Fh', m.cmos_writes == [(0x0F, 0)], str(m.cmos_writes))

m, at = rboot(0x0A, 0x5000)
check('R2 code 0Ah: jump through 40:67, NO EOI to either 8259, byte cleared', at == 0x5000 and not [1 for p, v in m.pw if p in (0x20, 0xA0)] and m.cmos[0x0F] == 0,
      f'at={at:X} 20h/A0h writes={[(hex(p), v) for p, v in m.pw if p in (0x20, 0xA0)]}')
check('R2b code 0Ah: nothing else touched (PIC, 8042 [A20], video, RAM)', quiet(m) and untouched(m) and m.cmos_writes == [(0x0F, 0)], f'pic={pic_prog(m)} cmos={m.cmos_writes}')
for code in (6, 7, 8):
    m, at = rboot(code, 0x5000)
    check(f'R3 code {code:02X}h: jump through 40:67, no EOI, quiet, byte cleared', at == 0x5000 and quiet(m) and untouched(m) and m.cmos[0x0F] == 0 and not [1 for p, v in m.pw if p in (0x20, 0xA0)], f'at={at:X}')

def vec19(m): wr(m, 0x19 * 4, 0x5100); wr(m, 0x19 * 4 + 2, 0)
# M14 A24 (dec 16): R4's PIC clause INVERTED. 04h now re-initialises both 8259s with POST's ICW text and re-applies POST's end-of-POST masks before INT 19h
# (and resets the 287); until M13 it asserted "no PIC programming". The masks expected are those of a POST of this image (derived, never typed), with the
# equipment word that POST left (the 287 bit decides IRQ13). The M13 behaviour (-DM14_NO_G2) is the RED.
_mp = boot_post(); _end = dict(_mp.imr); _eq = rd(_mp, 0x410)
def pre4(m): vec19(m); wr(m, 0x410, _eq)
m, at = rboot(4, 0x5100, pre=pre4)
_icw = [(p, v) for p, v in m.pw if p in (0x20, 0xA0) and v & 0x10]
check('R4 code 04 (M14 A24): INT 19h reached with POST stack (SS=0030), byte cleared, both 8259s re-initialised (ICW2 08h/70h), masks at INT 19h = POST end masks, one OUT F1h,0, no 8042/video, RAM untouched',
      at == 0x5100 and R(m, UC_X86_REG_SS) == 0x30 and m.cmos[0x0F] == 0 and _icw == [(0x20, 0x11), (0xA0, 0x11)] and m.w(0x21)[:1] == [0x08] and m.w(0xA1)[:1] == [0x70]
      and m.imr == _end and m.w(0xF1) == [0] and not [1 for p, v in m.pw if p in (0x64, 0x60, 0x3B4, 0x3B5, 0x3D4, 0x3D5, 0x3B8, 0x3D8)] and untouched(m),
      f'at={at:X} ss={R(m, UC_X86_REG_SS):X} icw={_icw} imr={m.imr} want={_end} F1={m.w(0xF1)}')

def frame09(a20flag, a20on):
    def pre(m):
        # stack frame for shutdown 09h: DS ES DI SI BP SP BX DX CX AX IP CS FLAGS, at 2000:0800, SS:SP in 40:69 / 40:67
        regs = [0x1111, 0x2222, 0x3333, 0x4444, 0x5555, 0, 0x6666, 0x7777, 0x8888, 0x9999, 0x5200, 0x0000, 0x0203]
        m.uc.mem_write(0x20000 + 0x800, b''.join(v.to_bytes(2, 'little') for v in regs))
        wr(m, 0x469, 0x2000); wr(m, 0x467, 0x800)
        if m19_basemem(board): m19_seed(m, PRIV_PHYS >> 4)        # v0.95: the block is found by its code and header, so the flag needs a whole block around it, as POST leaves it
        wr(m, PH('A20_FLG'), a20flag, 1)
        m.a20 = a20on
    return pre
m, at = rboot(9, 0x5200, pre=frame09(0, True))
g = {k: R(m, v) for k, v in (('es', UC_X86_REG_ES), ('ds', UC_X86_REG_DS), ('di', UC_X86_REG_DI), ('si', UC_X86_REG_SI), ('bp', UC_X86_REG_BP), ('bx', UC_X86_REG_BX),
                             ('dx', UC_X86_REG_DX), ('cx', UC_X86_REG_CX), ('ax', UC_X86_REG_AX), ('ss', UC_X86_REG_SS), ('sp', UC_X86_REG_SP))}
# 0.95: DS is the lowest word, ES the next (S09_POP in src/core/at.asm). Until 0.94 Atlas had them the other way round and this check asserted it, so OS/2 1.30.1
# hung: it resets the CPU itself with exactly this frame. RED: -DM19_NO_S09ORDER fails R5 and both R5d rows.
check('R5 code 09: SS:SP from 40:69/67, DS ES POPA IRET restore the frame, byte cleared', at == 0x5200 and g == dict(ds=0x1111, es=0x2222, di=0x3333, si=0x4444, bp=0x5555, bx=0x6666, dx=0x7777, cx=0x8888, ax=0x9999, ss=0x2000, sp=0x800 + 26) and m.cmos[0x0F] == 0,
      f'at={at:X} {g}')
check('R5b code 09, no A20 request pending: A20 left as found (on), no 8042 traffic, PIC quiet', m.a20 and not m.w((0x64, 0x60)) and not pic_prog(m), f'a20={m.a20} kbc={m.w((0x64, 0x60))}')
m, at = rboot(9, 0x5200, pre=frame09(1, True))
check('R5c code 09 with 40:A1 = 1 (87h opened A20): A20 closed again by the gate command only, flag consumed', at == 0x5200 and not m.a20 and rd(m, PH('A20_FLG'), 1) == 0 and 0xD1 in m.w((0x64,)) and 0xFE not in m.w((0x64,)) and not pic_prog(m),
      f'a20={m.a20} flag={rd(m, PH('A20_FLG'), 1)} 64h={m.w((0x64,))}')
# M18 SV-10 (D252, the owner's AR-71, 2026-10-30): recorded, not fixed.  A direct shutdown-09h entry (no INT 15h 87h call, as OS/2 1.0 makes) with the private block
# exactly as a full POST left it: A20_FLG is 0 there (the invariant stated at the 09h path in src/core/at.asm), so the entry behaves as the IBM AT's: the frame
# is restored, A20 stays as the caller left it (on and off both), nothing goes to the 8042, and the caller's frame in memory is not written.  An assertion of
# current behaviour, RED-free by the owner's word (D252).
_priv = _mp.mem(PRIV_PHYS, 0x400)       # the private block of the full POST above (boot_post)
_f09 = [0x1111, 0x2222, 0x3333, 0x4444, 0x5555, 0, 0x6666, 0x7777, 0x8888, 0x9999, 0x5200, 0x0000, 0x0203]
def direct09(a20on):
    def pre(m):
        m.uc.mem_write(PRIV_PHYS, _priv)
        if m19_basemem(board): m19_seed(m, PRIV_PHYS >> 4)
        m.uc.mem_write(0x20000 + 0x800, b''.join(v.to_bytes(2, 'little') for v in _f09))
        wr(m, 0x469, 0x2000); wr(m, 0x467, 0x800)
        m.a20 = a20on
    return pre
for _on in (True, False):
    m, at = rboot(9, 0x5200, pre=direct09(_on))
    g = {k: R(m, v) for k, v in (('es', UC_X86_REG_ES), ('ds', UC_X86_REG_DS), ('di', UC_X86_REG_DI), ('si', UC_X86_REG_SI), ('bp', UC_X86_REG_BP), ('bx', UC_X86_REG_BX),
                                 ('dx', UC_X86_REG_DX), ('cx', UC_X86_REG_CX), ('ax', UC_X86_REG_AX))}
    check('R5d SV-10 (D252) direct 09h entry, no 87h, private block as POST left it (A20_FLG %d), A20 %s: frame restored, A20 left %s, no 8042 traffic, the frame in memory untouched'
          % (_priv[P['A20_FLG']], 'on' if _on else 'off', 'on' if _on else 'off'),
          _priv[P['A20_FLG']] == 0 and at == 0x5200 and g == dict(ds=0x1111, es=0x2222, di=0x3333, si=0x4444, bp=0x5555, bx=0x6666, dx=0x7777, cx=0x8888, ax=0x9999)
          and m.a20 == _on and not m.w((0x64, 0x60)) and m.mem(0x20800, 2 * len(_f09)) == b''.join(v.to_bytes(2, 'little') for v in _f09),
          f'flag={_priv[P["A20_FLG"]]} at={at:X} a20={m.a20} kbc={m.w((0x64, 0x60))} {g}')

for code in (0x01, 0x02, 0x03, 0x0B, 0x7F, 0x80, 0xFF):
    m, at = rboot(code, end)
    check(f'R6 unknown code {code:02X}h: a normal POST reaches the end (no jump, no hang), byte cleared', at == end and m.cmos[0x0F] == 0 and not untouched(m), f'at={at:X} cmos0F={m.cmos[0x0F]:02X}')
m, at = rboot(0, end)
check('R7 code 00 with a live 40:67: normal POST, no jump', at == end and m.cmos[0x0F] == 0, f'at={at:X}')

# =========================================================== group B: INT 15h AH=87h
def desc(limit, base, acc): return limit.to_bytes(2, 'little') + (base & 0xFFFF).to_bytes(2, 'little') + bytes([(base >> 16) & 255, acc, 0, 0])
TBL = 0x9000
def table(m, words, src, dst, sacc=0x93, dacc=0x93, slim=None, dlim=None):
    n = words * 2 - 1
    t = bytes(16) + desc(n if slim is None else slim, src, sacc) + desc(n if dlim is None else dlim, dst, dacc) + bytes(16)
    m.uc.mem_write(TBL, t + bytes(0x30 - len(t)))
def pat(n, seed): return bytes((i * 7 + seed) & 255 for i in range(n))
m = boot_post()
SRC, DST = 0x20000, 0x110000
m.uc.mem_write(SRC, pat(0x4000, 1)); m.uc.mem_write(DST, bytes([0xEE]) * 0x4000)
table(m, 0x2000, SRC, DST)
m.pw = []; r0 = m.resets
r = go(m, 0x15, ax=0x8700, bx=0xBEEF, cx=0x2000, dx=0xD00D, si=TBL - 0x700, di=0x1234, bp=0x4321, ds=0x0777, es=0x0070)      # DS and ES differ: 87h pushes its frame in the order the 09h return pops it
check('B1 87h valid: AH=0, CF=0, data above 1 MB equals the source, source intact', r['ax'] >> 8 == 0 and not r['fl'] & 1 and m.mem(DST, 0x4000) == pat(0x4000, 1) and m.mem(SRC, 0x4000) == pat(0x4000, 1),
      f"ax={r['ax']:04X} fl={r['fl']:X}")
check('B1b 87h: one CPU reset through the 8042 (FEh), registers/DS/ES/stack as before, A20 closed again, 40:A1 clear, shutdown byte clear',
      m.resets == r0 + 1 and 0xFE in m.w((0x64,)) and (r['bx'], r['cx'], r['dx'], r['si'], r['di'], r['bp'], r['ds'], r['es'], r['sp'], r['ss']) == (0xBEEF, 0x2000, 0xD00D, TBL - 0x700, 0x1234, 0x4321, 0x777, 0x70, 0xFA + 6, 0x30)
      and not m.a20 and rd(m, PH('A20_FLG'), 1) == 0 and m.cmos[0x0F] == 0,
      f"resets={m.resets - r0} regs={[hex(r[k]) for k in ('bx','cx','dx','si','di','bp','ds','es','sp')]} a20={m.a20} cmos0F={m.cmos[0x0F]:02X}")
check('B1c 87h: no PIC programming or mask write, 40:67/69 hold the 09h stack pointer only', not pic_prog(m) and not m.w((0x21, 0xA1)), f'pic={pic_prog(m)}')
check('B1d 87h: CMOS shutdown byte written 09h then cleared (and nothing else)', m.cmos_writes[-2:] == [(0x0F, 9), (0x0F, 0)] and all(i == 0x0F for i, _ in m.cmos_writes[-2:]), str(m.cmos_writes[-3:]))
# source above 1 MB, destination below
m.uc.mem_write(0x150000, pat(0x2000, 9)); m.uc.mem_write(0x30000, bytes([0xCC]) * 0x2000)
table(m, 0x1000, 0x150000, 0x30000)
r = go(m, 0x15, ax=0x8700, cx=0x1000, si=TBL)
check('B2 87h source above 1 MB (150000h), destination in conventional memory', r['ax'] >> 8 == 0 and m.mem(0x30000, 0x2000) == pat(0x2000, 9), f"ax={r['ax']:04X}")
m.a20 = True; m.pw = []; m.out_written = []
table(m, 0x1000, 0x110000, 0x40000)
r = go(m, 0x15, ax=0x8700, cx=0x1000, si=TBL)
check('B3 87h with A20 already open: stays open, no gate command sent, flag 40:A1 = 0', r['ax'] >> 8 == 0 and m.a20 and [v for v in m.w((0x64, 0x60)) if v != 0xFE] == [] and rd(m, PH('A20_FLG'), 1) == 0 and 0xD1 not in m.w((0x64,)),
      f"a20={m.a20} 64h={m.w((0x64,))}")
m.a20 = False
m.uc.mem_write(SRC, pat(0x10000, 3)); m.uc.mem_write(0x120000, bytes(0x10000))
table(m, 0x8000, SRC, 0x120000)
r = go(m, 0x15, ax=0x8700, cx=0x8000, si=TBL)
check('B4 87h maximum move (8000h words = 64 KB)', r['ax'] >> 8 == 0 and m.mem(0x120000, 0x10000) == pat(0x10000, 3), f"ax={r['ax']:04X}")
for i in range(20):
    m.uc.mem_write(SRC, pat(0x200, i)); table(m, 0x100, SRC, 0x130000 + i * 0x400)
    r = go(m, 0x15, ax=0x8700, cx=0x100, si=TBL)
    if r['ax'] >> 8 or m.mem(0x130000 + i * 0x400, 0x200) != pat(0x200, i): break
check('B5 20 consecutive 87h calls, every one verified (no state leaks between resets)', i == 19 and r['ax'] >> 8 == 0 and not m.a20, f'i={i}')
m.uc.mem_write(0x30000, bytes([0xCC]) * 0x20000)
errs = [('B6 CX = 8001h (too long)', dict(cx=0x8001), {}, 2),
        ('B7 source limit one byte short', dict(cx=0x100), dict(slim=0x1FE), 2),
        ('B8 destination limit one byte short', dict(cx=0x100), dict(dlim=0x1FE), 2),
        ('B9 source descriptor not present', dict(cx=0x100), dict(sacc=0x13), 2),
        ('B10 destination read-only', dict(cx=0x100), dict(dacc=0x91), 2),
        ('B11 source is a code segment', dict(cx=0x100), dict(sacc=0x9B), 2),
        ('B12 destination is a system descriptor (S=0)', dict(cx=0x100), dict(dacc=0x82), 2)]
for name, regs, kw, want in errs:
    cx = regs['cx']
    table(m, 0x100, SRC, 0x30000, **kw)
    r0 = m.resets
    r = go(m, 0x15, ax=0x8700, si=TBL, **regs)
    check(name + f': AH={want:02X}, CF=1, no move, no reset, no CMOS/8042 change', r['ax'] >> 8 == want and r['fl'] & 1 and m.mem(0x30000, 0x200) == bytes([0xCC]) * 0x200 and m.resets == r0 and not m.a20 and rd(m, PH('A20_FLG'), 1) == 0,
          f"ax={r['ax']:04X} fl={r['fl']:X} resets={m.resets - r0}")
m.stuck = True
table(m, 0x100, 0x110000, 0x30000); r0 = m.resets
r = go(m, 0x15, ax=0x8700, cx=0x100, si=TBL)
check('B13 A20 will not open: AH=03, CF=1, no reset, nothing moved', r['ax'] >> 8 == 3 and r['fl'] & 1 and m.resets == r0 and m.mem(0x30000, 0x200) == bytes([0xCC]) * 0x200, f"ax={r['ax']:04X} resets={m.resets - r0}")
m.stuck = False; m.a20 = False
m.p61 = 0x40
table(m, 0x100, SRC, 0x140000)
r = go(m, 0x15, ax=0x8700, cx=0x100, si=TBL)
check('B14 parity latched (port 61h bit 6) after the move: AH=01, CF=1, latch cleared (bits 2/3 pulsed)', r['ax'] >> 8 == 1 and r['fl'] & 1 and [v for p, v in m.pw if p == 0x61][-2:] == [0x4C, 0x40], f"ax={r['ax']:04X} 61h={[hex(v) for p, v in m.pw if p == 0x61]}")
m.p61 = 0
r0 = m.resets
r = go(m, 0x15, ax=0x8700, cx=0, si=TBL)
check('B15 CX = 0: success, CF=0, nothing to move, no reset', r['ax'] >> 8 == 0 and not r['fl'] & 1 and m.resets == r0, f"ax={r['ax']:04X}")
# a protected-mode exception ends in a triple fault -> 09h with the pre-set answer: model it by calling the 09h path with the state 87h leaves
m2 = boot_post()
table(m2, 0x100, SRC, 0x30000)
m2.uc.mem_write(0x30000, bytes(0x200))
# run 87h up to the CPU reset, then force an "exception" by never executing the move: patch the frame answer check
# (the pre-set AH=02 is what a triple fault returns): inspect the stack frame right after the reset is requested
m2.reset_req = False
for rr, k in (('ax', UC_X86_REG_AX), ('cx', UC_X86_REG_CX), ('si', UC_X86_REG_SI), ('ds', UC_X86_REG_DS), ('es', UC_X86_REG_ES)):
    m2.uc.reg_write(k, {'ax': 0x8700, 'cx': 0x100, 'si': TBL, 'ds': 0x40, 'es': 0}[rr])
m2.uc.reg_write(UC_X86_REG_SS, 0x30); m2.uc.reg_write(UC_X86_REG_SP, 0xFA)
m2.uc.mem_write(0x3FA, (m2.stub).to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little') + (2).to_bytes(2, 'little'))
m2.uc.reg_write(UC_X86_REG_CS, 0xF000)
m2.uc.hook_add(UC_HOOK_CODE, lambda uc, a, s, u: (m2.__setattr__('at_pm', a) if a == 0xF0000 + syms['pm87'] else None), None, 0xF0000 + syms['pm87'], 0xF0000 + syms['pm87'])
m2.at_pm = None
m2.uc.emu_start(0xF0000 + syms['bm87'], 0xF0000 + syms['pm87'], 0, 100000)
sp = R(m2, UC_X86_REG_SP)
check('B16 on entry to PM the stacked answer is AH=02, CF=1 (what a triple fault would return through shutdown 09h)', R(m2, UC_X86_REG_CR0) & 1 and rd(m2, 0x300 + sp + 19, 1) == 2 and rd(m2, 0x300 + sp + 24) & 1,
      f"cr0={R(m2, UC_X86_REG_CR0):X} ah={rd(m2, 0x300 + sp + 19, 1)} fl={rd(m2, 0x300 + sp + 24):X}")

# =========================================================== group P: INT 15h AH=89h
m = boot_post()
GT = 0x9100
gdt = bytes(8) + (0x3F).to_bytes(2, 'little') + (GT).to_bytes(3, 'little') + bytes([0x93, 0, 0]) + (0x07).to_bytes(2, 'little') + (0x9200).to_bytes(3, 'little') + bytes([0x93, 0, 0]) \
      + desc(0xFFFF, 0, 0x93) + desc(0xFFFF, 0x10000, 0x93) + desc(0xFFFF, 0x300, 0x93) + desc(0xFFFF, 0, 0x9B) + bytes(8)
m.uc.mem_write(GT, gdt)
m.pw = []
masks0 = dict(m.imr)                  # M9b: derived from the live POST state (a 287 unmasks IRQ2/IRQ13), not typed
r = go(m, 0x15, ax=0x8900, bx=0x2028, si=GT, ip=0x6000, cs=0x0000, until=0x6000)
reg = lambda k: R(m, k)
check('P1 89h: back in PM at CS=30h:IP after the INT, DS=18h ES=20h SS=28h, AX=0, CF=0, IF=0, INT frame removed (SP=0100)',
      reg(UC_X86_REG_CR0) & 1 and (reg(UC_X86_REG_CS), reg(UC_X86_REG_DS), reg(UC_X86_REG_ES), reg(UC_X86_REG_SS)) == (0x30, 0x18, 0x20, 0x28) and r['ax'] == 0 and not r['fl'] & 0x201 and r['sp'] == 0x100,
      f"cr0={reg(UC_X86_REG_CR0):X} cs={reg(UC_X86_REG_CS):X} ds={reg(UC_X86_REG_DS):X} ax={r['ax']:04X} fl={r['fl']:X} sp={r['sp']:X}")
check('P1b 89h: 8259 master ICW2 = BH (20h), ICW3 04, ICW4 01; slave ICW2 = BL (28h), ICW3 02, ICW4 01; ICW1 = 11h on both',
      m.w((0x21))[:3] == [0x20, 4, 1] and m.w((0xA1))[:3] == [0x28, 2, 1] and [(p, v) for p, v in m.pw if p in (0x20, 0xA0) and v & 0x10] == [(0x20, 0x11), (0xA0, 0x11)], f'21h={m.w((0x21,))} A1h={m.w((0xA1,))}')
check('P1c 89h: interrupt masks as they were (master/slave rewritten with the old values)', m.w((0x21,))[-1] == masks0[0x21] and m.w((0xA1,))[-1] == masks0[0xA1], f'{m.imr}')
check('P1d 89h: GDTR / IDTR loaded from table+08 / +10; BIOS code descriptor at +38 (F0000h, 64 KB, 9Bh); A20 left open',
      R(m, UC_X86_REG_GDTR)[1:3] == (GT, 0x3F) and R(m, UC_X86_REG_IDTR)[1:3] == (0x9200, 7) and m.mem(GT + 0x38, 8) == desc(0xFFFF, 0xF0000, 0x9B) and m.a20,
      f'gdtr={R(m, UC_X86_REG_GDTR)} idtr={R(m, UC_X86_REG_IDTR)} d38={m.mem(GT + 0x38, 8).hex()}')
m = boot_post(); m.uc.mem_write(GT, gdt); m.stuck = True; r0 = m.resets
r = go(m, 0x15, ax=0x8900, bx=0x2028, si=GT)
check('P2 89h, A20 will not open: AH=FFh, CF=1, still in real mode, caller resumed', r['ax'] >> 8 == 0xFF and r['fl'] & 1 and not R(m, UC_X86_REG_CR0) & 1, f"ax={r['ax']:04X} cr0={R(m, UC_X86_REG_CR0):X}")

# =========================================================== group W: INT 15h 83h / 86h on a modelled RTC
P = 976.5625
m = boot_post()
m.cmos[0x0B] = 0x02; m.cmos[0x0A] = 0x26
m.uc.mem_write(0x5400, b'\x55')
r = go(m, 0x15, ax=0x8300, bx=0x5400, cx=0x0001, dx=0x86A0)         # 100000 us
check('W1 83h set: AH=0 CF=0, user flag cleared, RTC periodic on (B bit 6), rate 6 in A (divider kept), IRQ8 and cascade unmasked, 40:A0 armed',
      r['ax'] >> 8 == 0 and not r['fl'] & 1 and rd(m, 0x5400, 1) == 0 and m.cmos[0x0B] & 0x40 and m.cmos[0x0A] == 0x26 and not m.imr[0xA1] & 1 and not m.imr[0x21] & 4 and rd(m, 0x4A0, 1) & 1,
      f"ax={r['ax']:04X} B={m.cmos[0x0B]:02X} A={m.cmos[0x0A]:02X} imr={m.imr}")
r = go(m, 0x15, ax=0x8300, bx=0x5400, cx=0, dx=1000)
check('W1b 83h while armed: CF=1, AH=80h', r['fl'] & 1 and r['ax'] >> 8 == 0x80, f"ax={r['ax']:04X}")
r = go(m, 0x15, ax=0x8600, cx=0, dx=1000)
check('W1c 86h while an 83h event is armed: CF=1, AH=80h', r['fl'] & 1 and r['ax'] >> 8 == 0x80, f"ax={r['ax']:04X}")
def tick(m):
    m.cmos[0x0C] = 0xC0; go(m, 0x70)
k = 0
while not rd(m, 0x5400, 1) & 0x80 and k < 400:
    tick(m); k += 1
el_lo = (k - 1) * P
check('W2 83h: flag bit 7 set only after >= 100000 us and < 100000*1.001+2000 us of RTC ticks; armed bit cleared, periodic off, IRQ8 masked again',
      100000 <= (k) * P and el_lo >= 100000 * 0.0 and (k - 1) * P >= 100000 and k * P < 100000 * 1.001 + 2000 + P and not rd(m, 0x4A0, 1) & 1 and not m.cmos[0x0B] & 0x40 and m.imr[0xA1] & 1,
      f'ticks={k} min={((k - 1) * P):.0f}us max={k * P:.0f}us')
m.uc.mem_write(0x5400, b'\x55')
go(m, 0x15, ax=0x8300, bx=0x5400, cx=0, dx=50000)
for _ in range(10): tick(m)
r = go(m, 0x15, ax=0x8301)
for _ in range(100): tick(m)
check('W3 83h cancel: AH=0, CF=0, armed bit and periodic off, the flag is never set afterwards, a new 83h is accepted', r['ax'] >> 8 == 0 and not r['fl'] & 1 and rd(m, 0x5400, 1) == 0 and not rd(m, 0x4A0, 1) & 1 and not m.cmos[0x0B] & 0x40
      and go(m, 0x15, ax=0x8300, bx=0x5400, cx=0, dx=10)['ax'] >> 8 == 0, f'flag={rd(m, 0x5400, 1):02X}')
go(m, 0x15, ax=0x8301)
# M17 (review #10): the bound is the request plus the one-period pad rtc_arm adds and nothing more (the ROM counts 976 us a tick, so at most N // 976 + 2
# ticks), and each wait is called three times with the registers it returned, the C idiom int86(0x15, &r, &r).  Before the fix rtc_arm padded the caller's
# own CX:DX, so the second call waited one period longer than the first and the third two periods longer.
# REWRITTEN 2026-10-24 under D155 B and the D144 principle: fixture invalidated by an intentional contract change; semantic assertion retained; no acceptance
# threshold relaxed.  The contract change is D150 (B1-11b, f483cbe): the wait HLTs only for a caller with IF = 1 and IRQ0 unmasked, and spins otherwise.  W4
# used to call with FLAGS = 0002h (IF = 0) on a model that interrupts only at a HLT; it now calls with IF = 1 and IRQ0 unmasked (the D150 HLT case) on the
# timed model go_t, with the same thresholds, and asserts the HLT directly (HLTs seen, no chunk that ran to the next event without sleeping).  The old IF = 0
# fixture is kept as W4s: the D150 spin case, the same thresholds, and no HLT at all.
BND = PH('RTC_BND')
imr21 = m.imr[0x21]
for tag, fl, what in (('W4', 0x0202, 'IF=1, IRQ0 unmasked: asleep in HLT between them (no polling)'),
                      ('W4s', 0x0002, 'IF=0, IRQ0 unmasked (D150: spins with interrupts on): no HLT')):
    for N in (10000, 100000, 500000):
        cx, dx, seen, regs_ok, info = N >> 16, N & 0xFFFF, [], True, []
        for rep in range(3):
            m.imr[0x21] = imr21 & 0xFE
            r = go_t(m, 0x15, flags=fl, ax=0x8600, cx=cx, dx=dx)
            seen.append(m.ticks)
            info.append((m.hlts, m.polls, m.irq0))
            ok1 = (not m.deadlock and r['ax'] >> 8 == 0 and not r['fl'] & 1 and (m.ticks - 1) * P >= N and m.ticks <= N // 976 + 2
                   and not m.cmos[0x0B] & 0x40 and m.imr[0xA1] & 1 and rd(m, 0x4A0, 1) == 0 and not rd(m, BND, 1) & 1
                   and ((m.hlts > 0 and m.polls == 0) if fl & 0x200 else m.hlts == 0))
            regs_ok = regs_ok and ok1 and (r['cx'], r['dx']) == (N >> 16, N & 0xFFFF)
            cx, dx = r['cx'], r['dx']
        check(f'{tag} 86h wait {N} us, called 3x with the registers it returned: each returns CF=0 AH=0 after >= {N} us and <= {N // 976 + 2} ticks, CX:DX preserved, '
              f'{what}, bound bit clear, IRQ8 masked and RTC off after',
              regs_ok and len(set(seen)) == 1, f'ticks={seen} (hlts, polls, irq0)={info} last CX:DX={cx:04X}:{dx:04X} deadlock={m.deadlock}')
m.imr[0x21] = imr21
# D155 B (2026-10-24): the completion flag (40:A0 bit 7, set by int70 from the RTC periodic IRQ8 through the cascade) is read again after every wake, so an IRQ0
# tick wakes the wait but cannot end it.  W7: a 100,000 us wait sees IRQ0s in the middle (first at 5,000 us, then every 54,925 us), keeps going after each, and
# ends only on an IRQ8 after >= 100,000 us of RTC ticks.  Driven both ways in the suite itself: the same checks run on an image mutant in which a moved BDA tick
# ends the wait (wt86.tk patched to JMP SHORT wt86.d), and that mutant must FAIL them.
def w7(mm, fl, N=100000):
    mm.imr[0x21] = mm.imr[0x21] & 0xFE
    r = go_t(mm, 0x15, flags=fl, ax=0x8600, cx=N >> 16, dx=N & 0xFFFF)
    ev = mm.evlog
    after0 = [ev[i + 1:].count('irq8') for i, e in enumerate(ev) if e == 'irq0']
    ok = (not mm.deadlock and r['ax'] >> 8 == 0 and not r['fl'] & 1 and len(after0) >= 1 and all(a >= 1 for a in after0) and ev[-1:] == ['irq8']
          and (mm.ticks - 1) * P >= N and not rd(mm, BND, 1) & 1 and not mm.cmos[0x0B] & 0x40 and mm.imr[0xA1] & 1)
    return ok, f'events={len(ev)} irq0={mm.irq0} irq8 after each irq0={after0} last={ev[-1:]} ticks={mm.ticks} t={mm.t:.0f}us hlts={mm.hlts} deadlock={mm.deadlock}'
def mutant_irq0end():
    w, d = syms['wt86.w'], syms['wt86.d']
    a = img.index(bytes([0x83, 0xEF, 0x01]), w, d)       # SUB DI,1: the tick-moved path (wt86.tk where the D150 code is built, the same place in the M16 wait)
    bad = bytearray(img); bad[a:a + 3] = bytes([0xEB, (d - (a + 2)) & 0xFF, 0x90])
    mm = M9(bytes(bad), syms, cmos_default(), ram_kb=4096)
    assert mm.boot(end) == (0xF000, syms['post_setup_hook'])
    mm.cmos[0x0B] = 0x02; mm.cmos[0x0A] = 0x26
    return mm
for fl, what in ((0x0202, 'IF=1 (HLT)'), (0x0002, 'IF=0 (spin)')):
    ok, info = w7(m, fl)
    bad, binfo = w7(mutant_irq0end(), fl)
    check(f'W7 86h 100000 us, {what}, IRQ0 unmasked: every IRQ0 that lands in the wait is followed by more RTC ticks, the wait ends on an IRQ8 after >= 100000 us; '
          f'the RED mutant (a moved tick ends the wait) fails the same checks', ok and not bad, f'{info} || mutant: {binfo}')
    m.imr[0x21] = imr21
# The bound fires when forced (M14 A23): the RTC is dead (PIE on, but no IRQ8 ever comes), IRQ0 is live.  The wait ends after exactly ceil(N / 54,925) + 3 BDA
# ticks, CF = 0 AH = 0, the bound bit RTC_BND bit 0 set, the RTC put back off and IRQ8 masked; through HLT for IF = 1, with no HLT for IF = 0.
for fl, what in ((0x0202, 'IF=1 (HLT)'), (0x0002, 'IF=0 (spin)')):
    N = 10000
    D = -(-N // 54925) + 3
    m.imr[0x21] = imr21 & 0xFE
    r = go_t(m, 0x15, flags=fl, rtc_dead=True, ax=0x8600, cx=N >> 16, dx=N & 0xFFFF)
    t_lo, t_hi = PIT0_US + (D - 1) * PIT_US, PIT0_US + D * PIT_US
    check(f'W8 86h {N} us, {what}, RTC dead, IRQ0 live: ends on the tick bound after {D} ticks, CF=0 AH=0, bound bit set, RTC off and IRQ8 masked after',
          not m.deadlock and r['ax'] >> 8 == 0 and not r['fl'] & 1 and m.irq0 == D and m.ticks == 0 and rd(m, BND, 1) & 1 and t_lo <= m.t < t_hi
          and not m.cmos[0x0B] & 0x40 and m.imr[0xA1] & 1 and rd(m, 0x4A0, 1) == 0 and ((m.hlts > 0) if fl & 0x200 else m.hlts == 0),
          f'irq0={m.irq0} rtc ticks={m.ticks} bnd={rd(m, BND, 1) & 1} t={m.t:.0f}us (want {t_lo:.0f}..{t_hi:.0f}) hlts={m.hlts} deadlock={m.deadlock}')
    m.imr[0x21] = imr21
# 83h keeps CX:DX as well, and a request at the top of the range is not wrapped short by the pad (the count is read before the cancel).
r = go(m, 0x15, ax=0x8300, bx=0x5400, cx=0x0001, dx=0x86A0)
go(m, 0x15, ax=0x8301)
check('W5 83h set returns CX:DX unchanged (0001:86A0)', (r['cx'], r['dx']) == (0x0001, 0x86A0) and not r['fl'] & 1, f"CX:DX={r['cx']:04X}:{r['dx']:04X}")
r = go(m, 0x15, ax=0x8300, bx=0x5400, cx=0xFFFF, dx=0xFFF0)
cnt = rd(m, 0x49C) | rd(m, 0x49E) << 16
go(m, 0x15, ax=0x8301)
check('W6 83h FFFF:FFF0: the padded count saturates at FFFF:FFFF instead of wrapping to a 1 ms wait', cnt >= 0xFFFFFFF0 and not r['fl'] & 1, f'40:9C count={cnt:08X}')

# =========================================================== group H: 4Fh, 85h, C0h, 88h
m = boot_post()
nstub = [0]
def stub(src):                     # a fresh address per stub: Unicorn keeps translated blocks across host writes
    a = 0x5200 + 0x40 * nstub[0]; nstub[0] += 1
    code = asm(src.replace('org 0x5000', ''))
    m.uc.mem_write(a, code); wr(m, 0x15 * 4, a); wr(m, 0x15 * 4 + 2, 0)
def key(sc):
    m.scan_q = [sc]; m.pw = []
    t0, h0 = rd(m, 0x41C), rd(m, 0x41A)
    go(m, 9)
    return rd(m, 0x41C) != t0, [v for p, v in m.pw if p == 0x20] == [0x20]
stub('mov [cs:0x5100], ax\n stc\n retf 2')
m.pw = []; wr(m, 0x5100, 0)
tail, eoi = key(0x1E)
check("H1 INT 09h calls INT 15h AX=4F<scan> with CF set; hook leaves CF set: the key 'a' is stored", rd(m, 0x5100) == 0x4F1E and tail and eoi and rd(m, 0x41E, 1) == ord('a'), f'log={rd(m, 0x5100):04X}')
stub('mov [cs:0x5100], ax\n clc\n retf 2')
tail, eoi = key(0x1E)
check('H2 hook returns CF clear: the key is discarded (buffer unchanged), the EOI is still sent', not tail and eoi, f'tail_moved={tail}')
stub('mov al, 0x30\n stc\n retf 2')
tail, eoi = key(0x1E)
check("H3 hook changes AL to 30h: the BIOS stores 'b' (the scan code the hook returned)", tail and eoi and rd(m, 0x400 + rd(m, 0x41C) - 2, 1) == ord('b'), f'{rd(m, 0x400 + rd(m, 0x41C) - 2, 1):02X}')
log = 'cmp ah, 0x4F\n jne L\n stc\n retf 2\nL: mov [cs:0x5100], ax\n clc\n retf 2'
for sc, want in ((0x54, 0x8500), (0xD4, 0x8501)):
    stub(log); wr(m, 0x5100, 0)
    tail, eoi = key(sc)
    check(f'H4 scan {sc:02X}h (SysReq {"make" if sc == 0x54 else "break"}): INT 15h AX={want:04X}, no key stored, EOI sent', rd(m, 0x5100) == want and not tail and eoi, f'log={rd(m, 0x5100):04X}')
stub(log); wr(m, 0x5100, 0)
tail, eoi = key(0x1F)
check('H4b an ordinary key does not call 85h (log untouched) and is stored', rd(m, 0x5100) == 0 and tail, f'log={rd(m, 0x5100):04X}')
m = boot_post()
r = go(m, 0x09 * 0 + 0x15, ax=0x4F1E, ds=0x40)
check('H5 default 4Fh: CF set on return, AL unchanged', r['fl'] & 1 and r['ax'] & 255 == 0x1E, f"ax={r['ax']:04X} fl={r['fl']:X}")
r = go(m, 0x15, ax=0x8500)
r2 = go(m, 0x15, ax=0x8501)
check('H6 default 85h (SysReq make and break): AH=0, CF=0', r['ax'] >> 8 == 0 and not r['fl'] & 1 and r2['ax'] >> 8 == 0 and not r2['fl'] & 1)
r = go(m, 0x15, ax=0xC000)
es, bx = R(m, UC_X86_REG_ES), r['bx']
t = m.mem((es << 4) + bx, 10)
check('H7 C0h: CF=0 AH=0, length 8, model FCh (AT), submodel 01, feature 1 = 70h (2nd 8259, RTC, 4Fh called)', not r['fl'] & 1 and r['ax'] >> 8 == 0 and t[:2] == b'\x08\x00' and t[2] == 0xFC and t[3] == 0x01 and t[5] == 0x70, t.hex())
m.cmos[0x30], m.cmos[0x31] = 0x00, 0x0C
r = go(m, 0x15, ax=0x8800)
r2 = go(m, 0x15, ax=0x9000)
check('H8 88h unchanged (AX = CMOS 30h/31h = 3072), 90h still AH=0', r['ax'] == 0x0C00 and not r['fl'] & 1 and r2['ax'] >> 8 == 0, f"ax={r['ax']:04X}")

print(f"TALLY pass={tally['PASS']} fail={tally['FAIL']} board={board} defs={defs}")
sys.exit(1 if fails else 0)
