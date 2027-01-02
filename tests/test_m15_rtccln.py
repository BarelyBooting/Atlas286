# SPDX-License-Identifier: MIT
"""M15 RTCCLN: RTC and PIC state around INT 15h 83h/86h (switch M15_NO_RTCCLN; contract docs/M15-GROUP-CONTRACTS-2026-10-13.md section 10, records branch;
edge cases 37-44 of plan section 5 and the three carried from report 7.4).
Unicorn (evidence U: a model of the CPU, RAM, an MC146818-class RTC and two 8259s, below). NOT 86Box, NOT iron. Class DI: the iron row (a bench tool that writes
RTC Registers A/B) is the owner's at the bench; nothing here writes a real RTC.

Usage: python tests/test_m15_rtccln.py [pb686|86box-neat|both] [R1 ... R18]     (default: both boards, every row)

THE CONTRACT (own words there): Atlas preserves caller-owned RTC and PIC state across its RTC waits. When rtc_arm starts an Atlas wait it records, in the private
block, Register A's rate bits, Register B's PIE bit, the slave IRQ8 mask bit and the master IRQ2 mask bit as found; when the wait ends or is cancelled, rtc_off restores
exactly those four, and only if an Atlas wait set them: a cancel with no Atlas wait active changes nothing, and int70 never clears a PIE Atlas did not set. The busy
answer (CF = 1, AH = 80h) and the NMI restore (nmi_rest) stay.

THE MODEL (RT below): the RTC keeps Registers A-D in the CMOS array of tests/harness.py (A bit 7 UIP reads 0 and is read-only; C is cleared by a read and read-only;
D reads 00h during POST, so POST programs Registers A and B as on a chip that lost power, and 80h afterwards). A periodic flag (C bit 6, and bit 7 when PIE is on) is raised every period of the rate in A bits 3-0; after any write to Register A the first flag
comes `phase` us later (worst case early: 10 us), then one period apart. IRQ8 reaches the CPU when C bit 6 and B bit 6 are set, slave IMR bit 0 and master IMR
bit 2 are clear and IF = 1. IRQ0 is raised every 54,925 us (master IMR bit 0). Each 8259 has ICW1-4 sequencing and an IMR that reads back what was written
(OCW1); no ISR priority is modelled (handlers run with IF = 0). Virtual time: 1 us per instruction; a HLT with IF = 1 sleeps to the next deliverable event; a
HLT with IF = 0 is a hang. One instruction after STI is not interruptible. The callers' frames and the idle loop live in RAM at 0:7000.
Addresses come from the symbol map (-DSYMMAP); the private record and NMI_FLG from src/core/priv.inc (tests/priv.py); the base caller state is what POST left in
the model (read back, never typed). Nothing else is typed.

Rows (GREEN on the FULL build; the build(s) that must make the same assertion FAIL = CAUGHT):
  R1  RT-R1 caller PIE on before (86h on IRQ8, 86h ending on its tick bound, 83h to expiry, 83h cancelled): A, B and both IMRs as found after    M15_NO_RTCCLN
  R2  RT-R2 IRQ8 unmasked before: unmasked after (same four paths)                                                                               M15_NO_RTCCLN
  R3  RT-R3 IRQ8 masked before: masked after (regression: L0 masks it)                                                                         BUG_M15_RTCCLN_UNMASK8
  R4  RT-R4 rate not 6 before (3, 0Ah, 0Fh, 0): the same rate after                                                                              M15_NO_RTCCLN
  R5  RT-R5 master IRQ2 (the cascade bit) masked before: masked after                                                                          M15_NO_RTCCLN
  R6  RT-R6 a wait already active: 83h and 86h answer busy (CF = 1, AH = 80h) with no RTC/PIC write; the active wait still ends and restores     BUG_M15_RTCCLN_NOBUSY
  R7  RT-R7 cancel with no wait active: no write to ports 20h/21h/70h/71h/A0h/A1h at all; and an IRQ8 the caller enabled, taken by int70 with no
      wait active: no RTC or IMR write, PIE still on                                                                                             M15_NO_RTCCLN
  R8  RT-R8 an IRQ8 raised inside the cancel window (desk model; also the expiry race, case 43): the cancel wins, the user flag stays clear,
      the caller's state is as found, and int70 then writes nothing                                                                              M15_NO_RTCCLN
  R9  RT-R9 NMI (NMI_FLG = 1): every OUT 71h is made with the index's bit 7 set, and the last OUT 70h of the call has bit 7 clear (nmi_rest)
      (83h set, 83h cancel of an active wait, 86h ending on its bound) (regression)                                                             BUG_M15_RTCCLN_NONMI
  R10 RT-R10 zero or very short 86h wait (0, 1, 500, 1900 us): ends on IRQ8 no sooner than the request and one full period, state as found     BUG_M15_RTCCLN_NOPAD, M15_NO_RTCCLN
  R11 RT-R11 a second wait while Atlas still owns the state (the caller abandoned an 83h by clearing 40:A0 bit 0): the state found before the
      FIRST wait comes back                                                                                                                     BUG_M15_RTCCLN_RESAVE, M15_NO_RTCCLN
  R12 RT-R12 86h entered with IF clear: the wait still ends on IRQ8, state as found, every RTC/PIC write made with IF = 0                       BUG_M15_RTCCLN_HLTCLI, M15_NO_RTCCLN
The RTC alarm (v0.95, switch M19_NO_ALARM; INT 1Ah AH=06h/07h and INT 4Ah from INT 70h). For these rows the model also runs a clock: registers 00h/02h/04h (BCD)
count once a second, and a match with 01h/03h/05h sets C bit 5; IRQ8 is then asked for while C and B have a common bit of 40h or 20h. The INT 4Ah hook is in RAM,
counts, notes the second and its entry IF, marks port 80h and then overwrites AX BX CX DX SI DI BP DS ES.
  R13 06h two seconds ahead: CF = 0, 01h/03h/05h written, only AIE added to B, IRQ8 and IRQ2 unmasked and no other IMR bit changed; INT 4Ah exactly once, at
      that second, after both EOIs; the interrupted program's registers kept; with the default vector the interrupt returns                  M19_NO_ALARM, BUG_ALARM_NOUNMASK, BUG_ALARM_NOSAVE
  R14 a second 06h while one is on, a held clock (B bit 7), an update that never ends, a stopped divider: CF = 1, no register and no mask changed                 M19_NO_ALARM and BUG_ALARM_TWICE (first case), BUG_ALARM_HELD (second), BUG_ALARM_NOUIP (third), BUG_ALARM_NODIV (fourth)
  R15 07h: CF = 0, only AIE cleared, masks as they were, no INT 4Ah; a second 07h is CF = 0 too                                                M19_NO_ALARM
  R16 an alarm and an Atlas wait together (83h set before the 06h and ending first; 83h ending after the alarm; 86h across the alarm): the wait ends as before,
      INT 4Ah once, IRQ8 open afterwards, A and PIE as found                                                                                   M19_NO_ALARM, BUG_ALARM_NORECORD (first case)
  R17 the alarm and the periodic flag in one read of register C: both served, C read once per interrupt; an alarm flag without AIE calls nothing   M19_NO_ALARM, BUG_ALARM_NOAIE (second case)
  R18 an alarm flag left over from before 06h calls nothing                                                                                    M19_NO_ALARM, BUG_ALARM_STALE
Regression rows (R3, R6, R9) also run on the M15_NO_RTCCLN build, where they must PASS (L0 already does them).
Every case runs on FULL (must PASS) and on each named RED build (must FAIL: CAUGHT). A build that cannot be built or POSTed is COULD-NOT-RUN, never PASS.
Exit 1 on any FAIL, NOT CAUGHT or COULD-NOT-RUN."""
import sys, os, collections, subprocess, tempfile, pathlib
sys.path.insert(0, 'tests')
from harness import *
from priv import P, PH
import toolpaths

BOARDS = ('pb686', '86box-neat')
args = sys.argv[1:]
boards = [a for a in args if a in BOARDS] or list(BOARDS)
rows = [a for a in args if a[:1] == 'R'] or ['R%d' % i for i in range(1, 19)]
tally = collections.Counter()
def rd(m, a, n=2): return int.from_bytes(m.mem(a, n), 'little')
def wr(m, a, v, n=1): m.uc.mem_write(a, int(v).to_bytes(n, 'little'))
def R(m, r): return m.uc.reg_read(r)

REC = [k for k in ('RTC_SVA', 'RTC_SVB', 'RTC_SV8', 'RTC_SV2') if k in P]       # the private record (absent before the group: then nothing to check or clear)
RTC_FLG, RTC_PTR, RTC_CNT = 0x4A0, 0x498, 0x49C                                   # BDA 40:A0 / 40:98 / 40:9C (the AT's event-wait fields; at.asm equ)
RET, IDLE, UFLAG, UFLAG2 = 0x7000, 0x7010, 0x7100, 0x7102                        # RAM at 0:7000 (caller return, idle loop, user flags)
SS_, SP_ = 0x1000, 0x8000

_B = {}
def B(defs, board):
    k = (tuple(defs), board)
    if k not in _B:
        try: _B[k] = build(tuple(defs), board=board)
        except SystemExit as e: _B[k] = None; print('     build of', board, defs, 'failed:', str(e)[-300:])
    return _B[k]

class Pic:
    def __init__(s): s.imr, s.icw, s.need = 0xFF, [], 0
    def wr(s, a0, v):
        if not a0:
            if v & 0x10: s.icw, s.imr = [v], 0; s.need = 2 + (0 if v & 2 else 1) + (v & 1)      # ICW1: ICW2, [ICW3], [ICW4] follow
            return                                                                               # OCW2 / OCW3: EOIs and read selects (not modelled)
        if len(s.icw) and len(s.icw) < s.need: s.icw.append(v); return
        s.imr = v
    def rd(s, a0): return s.imr if a0 else 0

def period(rate):
    if not rate: return None
    return (3906.25, 7812.5)[rate - 1] if rate < 3 else (1 << (rate - 1)) * 1e6 / 32768

class RT(Machine):
    def __init__(s, img, syms, cmos):
        s.pic = {0x20: Pic(), 0xA0: Pic()}
        s.pw, s.rec = [], False
        s.t, s.next_pf, s.phase, s.irq8_works = 0.0, None, 10.0, True
        s.next0, s.irq0_pend, s.shadow, s.hang, s.n70 = 54925.0, False, False, False, 0
        s.race, s.race_hit, s.vrt = False, False, False
        s.clock, s.next_sec, s.uip_stuck, s.c_reads = False, 0.0, False, 0
        super().__init__(img, syms, cmos, ram_kb=640)
        a = 0xF0000 + syms['ev83.cancel']
        s.uc.hook_add(UC_HOOK_CODE, s._cancel_hook, None, a, a)
    def _cancel_hook(s, uc, addr, size, ud):
        if s.race:                                   # a periodic flag raised as the cancel starts (its CLI is this instruction): pending inside the window
            s.cmos[0x0C] |= 0x40 | (0x80 if s.cmos[0x0B] & 0x40 else 0); s.race_hit = True
    def _in(s, uc, port, size, ud):
        if port in (0x20, 0x21, 0xA0, 0xA1): return s.pic[port & 0xFE].rd(port & 1)
        if port == 0x71:
            i = s.cidx & 0x7F
            if i == 0x0C: v = s.cmos[0x0C]; s.cmos[0x0C] = 0; s.c_reads += 1; return v
            if i == 0x0A: return s.cmos[0x0A] & 0x7F | (0x80 if s.uip_stuck else 0)
            if i == 0x0D: return 0x80 if s.vrt else 0x00
        return super()._in(uc, port, size, ud)
    def _out(s, uc, port, size, val, ud):
        val &= 255
        if s.rec: s.pw.append((port, val, bool(uc.reg_read(UC_X86_REG_EFLAGS) & 0x200)))
        if port in (0x20, 0x21, 0xA0, 0xA1): s.pic[port & 0xFE].wr(port & 1, val); return
        if port == 0x71:
            i = s.cidx & 0x7F
            if i in (0x0C, 0x0D): return
            if i == 0x0A:
                s.cmos[0x0A] = val & 0x7F; s.cmos_writes.append((0x0A, val))
                p = period(val & 0x0F); s.next_pf = None if p is None else s.t + min(s.phase, p)
                return
        super()._out(uc, port, size, val, ud)
    # ---- interrupt sources
    def tick(s):
        p = period(s.cmos[0x0A] & 0x0F)
        while s.irq8_works and p and s.next_pf is not None and s.t >= s.next_pf:
            s.cmos[0x0C] |= 0x40 | (0x80 if s.cmos[0x0B] & 0x40 else 0); s.next_pf += p
        while s.clock and s.t >= s.next_sec:
            s.second(); s.next_sec += 1e6
        while s.t >= s.next0: s.irq0_pend = True; s.next0 += 54925.0
    def second(s):
        for reg, top in ((0, 0x60), (2, 0x60), (4, 0x24)):
            v = s.cmos[reg] + 1
            if v & 15 > 9: v += 6
            s.cmos[reg] = 0 if v >= top else v
            if v < top: break
        if all(s.cmos[r] == s.cmos[r + 1] for r in (0, 2, 4)):
            s.cmos[0x0C] |= 0x20 | (0x80 if s.cmos[0x0B] & 0x20 else 0)
    def irq8_ok(s): return not s.pic[0xA0].imr & 1 and not s.pic[0x20].imr & 4
    def pending(s):
        if s.irq0_pend and not s.pic[0x20].imr & 1: return 0x08
        if s.cmos[0x0C] & s.cmos[0x0B] & 0x60 and s.irq8_ok(): return 0x70
        return None
    def next_event(s):
        c = [s.next0] if not s.pic[0x20].imr & 1 else []
        if s.irq8_works and s.next_pf is not None and s.irq8_ok() and s.cmos[0x0B] & 0x40 and period(s.cmos[0x0A] & 0x0F): c.append(s.next_pf)
        if s.clock and s.irq8_ok() and s.cmos[0x0B] & 0x20: c.append(s.next_sec)
        return min(c) if c else None
    def deliver(s, vec):
        uc = s.uc
        cs, ip, fl = R(s, UC_X86_REG_CS), R(s, UC_X86_REG_EIP) & 0xFFFF, R(s, UC_X86_REG_EFLAGS)
        sp = (R(s, UC_X86_REG_SP) - 6) & 0xFFFF; ss = R(s, UC_X86_REG_SS)
        uc.mem_write((ss << 4) + sp, ip.to_bytes(2, 'little') + cs.to_bytes(2, 'little') + (fl & 0xFFFF).to_bytes(2, 'little'))
        uc.reg_write(UC_X86_REG_SP, sp); uc.reg_write(UC_X86_REG_EFLAGS, fl & ~0x300)
        if vec == 0x08: s.irq0_pend = False
        else: s.n70 += 1
        sg, of = rd(s, vec * 4 + 2), rd(s, vec * 4)
        uc.reg_write(UC_X86_REG_CS, sg); uc.reg_write(UC_X86_REG_EIP, of)
    def run(s, stop, max_us, max_steps=400_000):
        """step from the current CS:IP until stop(pc) is true; -> True if it was"""
        uc, t_end, n = s.uc, s.t + max_us, 0
        s.hang = False
        while n < max_steps and s.t < t_end:
            s.tick()
            cs, ip = R(s, UC_X86_REG_CS), R(s, UC_X86_REG_EIP) & 0xFFFF
            pc = (cs << 4) + ip
            if stop(pc): return True
            fl = R(s, UC_X86_REG_EFLAGS)
            if fl & 0x200 and not s.shadow:
                v = s.pending()
                if v is not None: s.deliver(v); continue
            op = s.mem(pc, 1)[0]
            if op == 0xF4:                                            # HLT
                if not fl & 0x200: s.hang = True; return False
                uc.reg_write(UC_X86_REG_EIP, ip + 1)
                if s.pending() is None:
                    nx = s.next_event()
                    if nx is None: s.hang = True; return False
                    s.t = max(s.t, nx)
                s.shadow = False
                continue
            uc.emu_start(pc, 1, 0, 1)
            s.shadow = op == 0xFB
            s.t += 1.0; n += 1
        return False

def mk(board, defs):
    b = B(defs, board)
    if b is None: return None
    img, syms = b
    m = RT(img, syms, cmos_default())
    m.add_card(0x3D4)
    cs, ip = m.boot(0xF0000 + syms['post_setup_hook'], max_insn=20_000_000)
    if (cs << 4) + ip != 0xF0000 + syms['post_setup_hook']: print('     POST of', board, defs, 'did not reach post_setup_hook'); return None
    m.vrt = True                                                                       # POST saw a chip that lost power, so it set Registers A/B itself
    m.base = (m.cmos[0x0A] & 0x7F, m.cmos[0x0B], m.pic[0x20].imr, m.pic[0xA0].imr)      # what POST left: the base caller state
    m.uc.mem_write(RET, b'\xF4' * 16)
    m.uc.mem_write(IDLE, bytes([0xFB, 0xF4, 0xEB, 0xFD]))                              # sti / hlt / jmp hlt
    return m

_P = {}
def posted(board, defs):
    k = (board, tuple(defs))
    if k not in _P: _P[k] = mk(board, defs)
    return _P[k]

def state(m): return (m.cmos[0x0A] & 0x7F, m.cmos[0x0B], m.pic[0x20].imr, m.pic[0xA0].imr)
def sname(s): return 'A=%02X B=%02X IMR m=%02X s=%02X' % s
def rec(m): return bytes(m.mem(PH(REC[0]), len(REC))) if REC else b''

def setup(m, a=None, b=None, mm=None, sm=None, nmi=1):
    """a fresh case: no wait armed, no record, the caller's A/B/IMRs as given (None = POST's value)"""
    A0, B0, M0, S0 = m.base
    st = (A0 if a is None else a, B0 if b is None else b, M0 if mm is None else mm, S0 if sm is None else sm)
    m.cmos[0x0A], m.cmos[0x0B], m.cmos[0x0C] = st[0], st[1], 0
    m.pic[0x20].imr, m.pic[0xA0].imr = st[2], st[3]
    p = period(st[0] & 0x0F); m.next_pf = None if p is None else m.t + p
    wr(m, RTC_FLG, 0)
    for k in REC: wr(m, PH(k), 0)
    wr(m, PH('NMI_FLG'), nmi)
    wr(m, UFLAG, 0); wr(m, UFLAG2, 0)
    m.irq8_works, m.race, m.race_hit, m.irq0_pend, m.shadow = True, False, False, False, False
    return st

def call15(m, ax, bx=0, cx=0, dx=0, es=0, caller_if=True, max_us=2_000_000):
    uc = m.uc
    for r, v in ((UC_X86_REG_AX, ax), (UC_X86_REG_BX, bx), (UC_X86_REG_CX, cx), (UC_X86_REG_DX, dx), (UC_X86_REG_ES, es), (UC_X86_REG_DS, 0),
                 (UC_X86_REG_SS, SS_), (UC_X86_REG_SP, SP_ - 6), (UC_X86_REG_SI, 0), (UC_X86_REG_DI, 0), (UC_X86_REG_BP, 0)):
        uc.reg_write(r, v)
    uc.mem_write((SS_ << 4) + SP_ - 6, RET.to_bytes(2, 'little') + (0).to_bytes(2, 'little') + (0x0202 if caller_if else 0x0002).to_bytes(2, 'little'))
    uc.reg_write(UC_X86_REG_EFLAGS, 0x0002)
    uc.reg_write(UC_X86_REG_CS, rd(m, 0x15 * 4 + 2)); uc.reg_write(UC_X86_REG_EIP, rd(m, 0x15 * 4))
    m.pw, m.rec, m.shadow = [], True, False
    t0 = m.t
    back = m.run(lambda pc: pc == RET, max_us)
    m.rec = False
    fl, ax_ = R(m, UC_X86_REG_EFLAGS), R(m, UC_X86_REG_AX)
    return dict(back=back, hang=m.hang, cf=fl & 1, ah=ax_ >> 8 & 255, us=m.t - t0, pw=list(m.pw), iff=bool(fl & 0x200))

def idle(m, cond, max_us, record=False):
    """the caller idles (sti / hlt loop) until cond(m) or max_us of virtual time; -> (cond met, port writes while idling)"""
    uc = m.uc
    uc.reg_write(UC_X86_REG_SS, SS_); uc.reg_write(UC_X86_REG_SP, SP_)
    uc.reg_write(UC_X86_REG_CS, 0); uc.reg_write(UC_X86_REG_EIP, IDLE); uc.reg_write(UC_X86_REG_EFLAGS, 0x0002)
    m.pw, m.rec, m.shadow = [], record, False
    ok = m.run(lambda pc: cond(m), max_us)
    m.rec = False
    return ok, list(m.pw)

def ev(st, m, r=None, extra=''):
    s = 'before %s -> after %s; record %s' % (sname(st), sname(state(m)), rec(m).hex() or '(no record field)')
    if r is not None: s += '; back=%s CF=%d AH=%02X %.0f us' % (r['back'], r['cf'], r['ah'], r['us'])
    return s + extra
def clean(m): return not (rec(m)[:1] or b'\x00')[0] & 0x80            # the record is live while RTC_SVA bit 7 is set (priv.inc); the other bytes are dead then
def writes(pw, ports): return [(hex(p), hex(v)) for p, v, _ in pw if p in ports]
RTCPIC = (0x20, 0x21, 0x70, 0x71, 0xA0, 0xA1)

# ---------------------------------------------------------------------------------------------------------------------------------- the four wait paths
REQ = 3000
def p86(m, st):
    r = call15(m, 0x8600, cx=REQ >> 16, dx=REQ & 0xFFFF)
    bnd = m.mem(PH('RTC_BND'), 1)[0] & 1
    return r['back'] and not r['cf'] and not bnd and m.mem(RTC_FLG, 1)[0] == 0, ev(st, m, r, '; bound bit %d' % bnd)
def p86b(m, st):
    m.irq8_works = False
    r = call15(m, 0x8600, cx=REQ >> 16, dx=REQ & 0xFFFF)
    m.irq8_works = True
    bnd = m.mem(PH('RTC_BND'), 1)[0] & 1
    return r['back'] and not r['cf'] and bnd == 1 and m.mem(RTC_FLG, 1)[0] == 0, ev(st, m, r, '; ended on the tick bound (bit %d)' % bnd)
def p83(m, st):
    r = call15(m, 0x8300, bx=UFLAG, cx=REQ >> 16, dx=REQ & 0xFFFF)
    done, _ = idle(m, lambda m: m.mem(UFLAG, 1)[0] & 0x80, 200_000)
    return r['back'] and not r['cf'] and done and m.mem(RTC_FLG, 1)[0] == 0, ev(st, m, r, '; user flag %02X' % m.mem(UFLAG, 1)[0])
def p83c(m, st):
    r = call15(m, 0x8300, bx=UFLAG, cx=0, dx=50_000)
    r2 = call15(m, 0x8301)
    return r['back'] and r2['back'] and not r['cf'] and not r2['cf'] and m.mem(RTC_FLG, 1)[0] == 0 and not m.mem(UFLAG, 1)[0] & 0x80, ev(st, m, r2, '; cancelled, user flag %02X' % m.mem(UFLAG, 1)[0])
PATHS = (('86h', p86), ('86h bound', p86b), ('83h expiry', p83), ('83h cancel', p83c))

def as_found(board, defs, path, **cs):
    m = posted(board, defs)
    if m is None: return None
    st = setup(m, **cs)
    ok, e = path(m, st)
    return ok and state(m) == st and clean(m), e

# ---------------------------------------------------------------------------------------------------------------------------------- R6 to R12
def r6(board, defs, second):
    m = posted(board, defs)
    if m is None: return None
    st = setup(m)
    r1 = call15(m, 0x8300, bx=UFLAG, cx=0, dx=20_000)
    mid, rc = state(m), rec(m)
    r2 = call15(m, 0x8300, bx=UFLAG2, cx=0, dx=1000) if second == '83h' else call15(m, 0x8600, cx=0, dx=1000)
    same = state(m) == mid and rec(m) == rc and rd(m, RTC_PTR) == UFLAG and m.mem(RTC_FLG, 1)[0] & 1
    w = writes(r2['pw'], (0x21, 0x71, 0xA1))
    done, _ = idle(m, lambda m: m.mem(UFLAG, 1)[0] & 0x80, 200_000)
    ok = r1['back'] and not r1['cf'] and r2['back'] and r2['cf'] == 1 and r2['ah'] == 0x80 and not w and same and done and state(m) == st and clean(m)
    return ok, ev(st, m, r2, '; busy call writes %s; first wait kept %s; first wait ended %s' % (w, bool(same), bool(done)))

def r7a(board, defs):
    m = posted(board, defs)
    if m is None: return None
    A0, B0, M0, S0 = m.base
    st = setup(m, a=(A0 & 0x70) | 3, b=B0 | 0x40, sm=S0 & 0xFE)
    r = call15(m, 0x8301)
    w = writes(r['pw'], RTCPIC)
    return r['back'] and not r['cf'] and not w and state(m) == st and clean(m), ev(st, m, r, '; port writes %s' % w)
def r7b(board, defs):
    m = posted(board, defs)
    if m is None: return None
    A0, B0, M0, S0 = m.base
    st = setup(m, a=(A0 & 0x70) | 6, b=B0 | 0x40, mm=M0 & 0xFB, sm=S0 & 0xFE)
    n0 = m.n70
    idle(m, lambda m: False, 5000, record=True)
    w = writes(m.pw, (0x21, 0x71, 0xA1))
    return m.n70 - n0 >= 3 and not w and state(m) == st and clean(m), ev(st, m, None, '; IRQ8 taken by int70 %d times; RTC/IMR writes %s' % (m.n70 - n0, w))

def r8(board, defs, expiry):
    m = posted(board, defs)
    if m is None: return None
    A0, B0, M0, S0 = m.base
    st = setup(m, a=(A0 & 0x70) | 3, b=B0 | 0x40, mm=M0 & 0xFB, sm=S0 & 0xFE)
    if expiry:
        r1 = call15(m, 0x8300, bx=UFLAG, cx=0, dx=0)                   # count = one period: the second tick ends it
        idle(m, lambda m: rd(m, RTC_CNT, 4) < 976 or m.mem(UFLAG, 1)[0], 5000)    # one tick taken (40:9C below one period): the next one would expire the wait
    else:
        r1 = call15(m, 0x8300, bx=UFLAG, cx=0, dx=50_000)
    m.race = True
    r2 = call15(m, 0x8301)
    m.race = False
    n1 = m.n70
    _, w = idle(m, lambda m: False, 3000, record=True)
    w = writes(w, (0x21, 0x71, 0xA1))
    ok = r1['back'] and r2['back'] and m.race_hit and not r2['cf'] and not m.mem(UFLAG, 1)[0] & 0x80 and m.mem(RTC_FLG, 1)[0] == 0 and m.n70 > n1 and not w and state(m) == st and clean(m)
    return ok, ev(st, m, r2, '; flag raised in the window %s; IRQ8 taken after %d; user flag %02X; RTC/IMR writes after %s' % (m.race_hit, m.n70 - n1, m.mem(UFLAG, 1)[0], w))

def nmi_ok(pw):
    idx, bad = None, []
    for p, v, _ in pw:
        if p == 0x70: idx = v
        elif p == 0x71 and (idx is None or not idx & 0x80): bad.append(idx)
    last = [v for p, v, _ in pw if p == 0x70]
    return bool(last) and not last[-1] & 0x80 and not bad, 'OUT 70h %s; 71h written with NMI open %s' % ([hex(v) for v in last], bad)
def r9(board, defs, which):
    m = posted(board, defs)
    if m is None: return None
    st = setup(m, nmi=1)
    if which == '83h set':                                             # no IRQ8 inside the call: its last OUT 70h is then the helper's own
        m.irq8_works = False; r = call15(m, 0x8300, bx=UFLAG, cx=0, dx=50_000); m.irq8_works = True
    elif which == '83h cancel':
        call15(m, 0x8300, bx=UFLAG, cx=0, dx=50_000); r = call15(m, 0x8301)
    else:
        m.irq8_works = False; r = call15(m, 0x8600, cx=0, dx=REQ); m.irq8_works = True
    ok, e = nmi_ok(r['pw'])
    if which == '83h set': call15(m, 0x8301)
    return ok and r['back'] and not r['cf'], ev(st, m, r, '; ' + e)

def r10(board, defs, req):
    m = posted(board, defs)
    if m is None: return None
    A0, B0, M0, S0 = m.base
    st = setup(m, a=(A0 & 0x70) | 3, b=B0 | 0x40, mm=M0 | 0x04, sm=S0 | 0x01)
    r = call15(m, 0x8600, cx=req >> 16, dx=req & 0xFFFF)
    bnd = m.mem(PH('RTC_BND'), 1)[0] & 1
    lo = max(req, period(6))
    ok = r['back'] and not r['cf'] and not bnd and lo <= r['us'] < req + 4000 and state(m) == st and clean(m)
    return ok, ev(st, m, r, '; needs %.0f <= time < %d; bound bit %d' % (lo, req + 4000, bnd))

def r11(board, defs):
    m = posted(board, defs)
    if m is None: return None
    A0, B0, M0, S0 = m.base
    st = setup(m, a=(A0 & 0x70) | 0x0A, b=B0 & ~0x40 & 255, mm=M0 | 0x04, sm=S0 | 0x01)
    r1 = call15(m, 0x8300, bx=UFLAG, cx=0, dx=30_000)
    wr(m, RTC_FLG, 0)                                                  # the caller drops the event itself (no cancel): Atlas still owns the state
    r2 = call15(m, 0x8300, bx=UFLAG2, cx=0, dx=2000)
    done, _ = idle(m, lambda m: m.mem(UFLAG2, 1)[0] & 0x80, 200_000)
    ok = r1['back'] and r2['back'] and not r1['cf'] and not r2['cf'] and done and state(m) == st and clean(m)
    return ok, ev(st, m, r2, '; second wait ended %s' % bool(done))

def r12(board, defs):
    m = posted(board, defs)
    if m is None: return None
    A0, B0, M0, S0 = m.base
    st = setup(m, a=(A0 & 0x70) | 0x0F, b=B0 | 0x40, mm=M0 | 0x04, sm=S0 & 0xFE)
    r = call15(m, 0x8600, cx=0, dx=REQ, caller_if=False)
    bnd = m.mem(PH('RTC_BND'), 1)[0] & 1
    open_ = [(hex(p), hex(v)) for p, v, i in r['pw'] if p in (0x21, 0x70, 0x71, 0xA1) and i]
    ok = r['back'] and not r['cf'] and not bnd and not open_ and state(m) == st and clean(m)
    return ok, ev(st, m, r, '; hang=%s bound bit %d; RTC/IMR writes with IF = 1: %s; IF on return %d' % (r['hang'], bnd, open_, r['iff']))

# ---------------------------------------------------------------------------------------------------------------------------------- R13 to R18, the alarm
HOOK, CNT_, SEC_, IFL_ = 0x7200, 0x7300, 0x7301, 0x7302                          # RAM at 0:7000: the INT 4Ah hook and what it notes
def _asm(src, org):
    d = pathlib.Path(tempfile.mkdtemp()); (d / 's.asm').write_text('bits 16\ncpu 286\norg %#x\n' % org + src)
    subprocess.run([toolpaths.nasm(), '-f', 'bin', '-o', str(d / 's.bin'), str(d / 's.asm')], check=True)
    return (d / 's.bin').read_bytes()
_HOOK = None
def hook_bytes():
    global _HOOK
    if _HOOK is None:
        _HOOK = _asm("""push ax
                        pushf
                        pop ax
                        and ax, 0x200
                        mov [cs:%#x], ax
                        inc byte [cs:%#x]
                        mov al, 0x80
                        out 0x70, al
                        in al, 0x71
                        mov [cs:%#x], al
                        out 0x80, al
                        pop ax
                        mov ax, 0xDEAD
                        mov bx, ax
                        mov cx, ax
                        mov dx, ax
                        mov si, ax
                        mov di, ax
                        mov bp, ax
                        mov ds, ax
                        mov es, ax
                        iret
                     """ % (IFL_, CNT_, SEC_), HOOK)
    return _HOOK
KEPT = ((UC_X86_REG_AX, 0x1111), (UC_X86_REG_BX, 0x2222), (UC_X86_REG_CX, 0x3333), (UC_X86_REG_DX, 0x4444), (UC_X86_REG_SI, 0x5555), (UC_X86_REG_DI, 0x6666),
        (UC_X86_REG_BP, 0x0777), (UC_X86_REG_DS, 0x0123), (UC_X86_REG_ES, 0x0456))
NOW = (0x12, 0x34, 0x10)                                                        # hour, minute, second (BCD) a case starts at

def alarm_setup(board, defs, hooked=True, **cs):
    m = posted(board, defs)
    if m is None: return None
    A0, B0, M0, S0 = m.base
    cs.setdefault('b', B0 & 0x87)
    cs.setdefault('mm', M0 | 0x04); cs.setdefault('sm', S0 | 0x01)
    st = setup(m, **cs)
    if not hasattr(m, 'vec4a'): m.vec4a = m.mem(0x4A * 4, 4)
    m.uc.mem_write(0x4A * 4, HOOK.to_bytes(2, 'little') + bytes(2) if hooked else m.vec4a)
    m.uc.mem_write(HOOK, hook_bytes())
    m.uc.mem_write(CNT_, bytes(4))
    for r, v in ((0, NOW[2]), (2, NOW[1]), (4, NOW[0]), (1, 0), (3, 0), (5, 0)): m.cmos[r] = v
    m.clock, m.next_sec, m.uip_stuck = True, m.t + 1e6, False
    return m, st

def call1a(m, ax, cx=0, dx=0, max_us=2_000_000, max_steps=400_000):
    uc = m.uc
    regs = dict(ax=(UC_X86_REG_AX, ax), bx=(UC_X86_REG_BX, 0x1357), cx=(UC_X86_REG_CX, cx), dx=(UC_X86_REG_DX, dx), si=(UC_X86_REG_SI, 0x2468),
                di=(UC_X86_REG_DI, 0x369C), bp=(UC_X86_REG_BP, 0x0B0B), ds=(UC_X86_REG_DS, 0x0050), es=(UC_X86_REG_ES, 0x0060))
    for r, v in regs.values(): uc.reg_write(r, v)
    uc.reg_write(UC_X86_REG_SS, SS_); uc.reg_write(UC_X86_REG_SP, SP_ - 6)
    uc.mem_write((SS_ << 4) + SP_ - 6, RET.to_bytes(2, 'little') + bytes(2) + (0x0202).to_bytes(2, 'little'))
    uc.reg_write(UC_X86_REG_EFLAGS, 0x0002)
    uc.reg_write(UC_X86_REG_CS, rd(m, 0x1A * 4 + 2)); uc.reg_write(UC_X86_REG_EIP, rd(m, 0x1A * 4))
    m.pw, m.rec, m.shadow = [], True, False
    back = m.run(lambda pc: pc == RET, max_us, max_steps)
    m.rec = False
    fl = R(m, UC_X86_REG_EFLAGS)
    bad = [k for k, (r, v) in regs.items() if R(m, r) != v]
    return dict(back=back, cf=fl & 1, iff=bool(fl & 0x200), bad=bad, pw=list(m.pw), sp=R(m, UC_X86_REG_SP))

def wait_s(m, us):
    """the caller idles for `us` of virtual time with known registers -> (they are as they were, port writes)"""
    for r, v in KEPT: m.uc.reg_write(r, v)
    end = m.t + us
    ok, w = idle(m, lambda m: m.t >= end and m.uc.reg_read(UC_X86_REG_EIP) == IDLE + 2 and m.uc.reg_read(UC_X86_REG_CS) == 0, us + 100_000, record=True)
    return ok and all(m.uc.reg_read(r) == v for r, v in KEPT), w

def fired(m): return m.mem(CNT_, 1)[0]
def alarm_regs(m): return tuple(m.cmos[r] for r in (5, 3, 1))
def set2(m, s=2): return call1a(m, 0x0600, cx=NOW[0] << 8 | NOW[1], dx=(NOW[2] + s) << 8 | 0x5A)
def done_ok(r): return r['back'] and not r['cf'] and not r['bad'] and r['iff']
def ev1(st, m, extra): return 'before %s -> after %s; alarm registers %02X:%02X:%02X; %s' % ((sname(st), sname(state(m))) + alarm_regs(m) + (extra,))

def r13(board, defs, hooked):
    c = alarm_setup(board, defs, hooked, mm=0xFC, sm=0xFF)                        # the timer and keyboard open, everything else shut: the rest must stay shut
    if c is None: return None
    m, st = c
    n0, r = m.n70, set2(m)
    after = state(m)
    masks = after[2] == st[2] & ~0x04 and after[3] == st[3] & ~0x01
    setok = done_ok(r) and alarm_regs(m) == (NOW[0], NOW[1], NOW[2] + 2) and after[1] == st[1] | 0x20 and after[0] == st[0] and masks
    kept, w = wait_s(m, 5_000_000)
    ports = [p for p, v, _ in w]
    if hooked:
        eoi = 0x80 in ports and 0xA0 in ports[:ports.index(0x80)] and 0x20 in ports[:ports.index(0x80)]
        ok = setok and kept and eoi and fired(m) == 1 and m.mem(SEC_, 1)[0] == NOW[2] + 2 and m.n70 - n0 == 1
    else:
        ok = setok and kept and m.n70 - n0 == 1 and fired(m) == 0 and m.mem(0x4A * 4, 4) == m.vec4a
    return ok, ev1(st, m, 'CF=%d, registers changed %s, hook calls %d at second %02X, entry IF %d, IRQ8 taken %d, program registers kept %s' % (r['cf'], r['bad'], fired(m), m.mem(SEC_, 1)[0], bool(rd(m, IFL_)), m.n70 - n0, kept))

def r14(board, defs, why):
    c = alarm_setup(board, defs)
    if c is None: return None
    m, st = c
    first = None
    if why == 'on': first = set2(m)
    if why == 'held': m.cmos[0x0B] |= 0x80
    if why == 'stuck': m.uip_stuck = True
    if why == 'stopped': m.cmos[0x0A] = m.cmos[0x0A] & 0x0F | 0x60   # DV = 110: the divider is held in reset
    before = (bytes(m.cmos[1:6:2]), state(m))
    r = call1a(m, 0x0600, cx=NOW[0] << 8 | NOW[1], dx=0x4000, max_us=30_000_000, max_steps=6_000_000)   # the stuck case polls 65,536 times
    m.uip_stuck = False
    same = (bytes(m.cmos[1:6:2]), state(m)) == before
    ok = r['back'] and r['cf'] == 1 and not r['bad'] and r['iff'] and same and (first is None or done_ok(first))
    return ok, ev1(st, m, 'CF=%d, registers changed %s, nothing written %s' % (r['cf'], r['bad'], same))

def r15(board, defs):
    c = alarm_setup(board, defs)
    if c is None: return None
    m, st = c
    r1 = set2(m); mid = state(m)
    r2 = call1a(m, 0x0700); off = state(m)
    r3 = call1a(m, 0x0700)
    kept, _ = wait_s(m, 4_000_000)
    ok = done_ok(r1) and done_ok(r2) and done_ok(r3) and mid[1] & 0x20 and off == (mid[0], mid[1] & ~0x20, mid[2], mid[3]) and state(m) == off and fired(m) == 0 and kept
    return bool(ok), ev1(st, m, 'CF 06h=%d 07h=%d,%d, hook calls %d' % (r1['cf'], r2['cf'], r3['cf'], fired(m)))

def r16(board, defs, how):
    c = alarm_setup(board, defs)
    if c is None: return None
    m, st = c
    want = (st[0], st[1] | 0x20, st[2] & ~0x04, st[3] & ~0x01)
    if how == '83h short':                                                       # the wait is running when the alarm is set and ends before it
        w = call15(m, 0x8300, bx=UFLAG, cx=0x0007, dx=0xA120)                     # 0.5 s
        r = set2(m)
    else:
        r = set2(m, 1)
        if how == '83h long': w = call15(m, 0x8300, bx=UFLAG, cx=0x002D, dx=0xC6C0)   # 3 s
    t0 = m.t
    if how == '86h':
        w = call15(m, 0x8600, cx=0x002D, dx=0xC6C0, max_us=5_000_000)
        took = w['us']
        fin = w['back'] and not w['cf'] and not m.mem(PH('RTC_BND'), 1)[0] & 1 and 3_000_000 <= took < 3_010_000
        kept = True
    else:
        req = 500_000 if how == '83h short' else 3_000_000
        done, _ = idle(m, lambda m: m.mem(UFLAG, 1)[0] & 0x80, 5_000_000)
        took = m.t - t0
        fin = w['back'] and not w['cf'] and done and req - 2000 <= took < req + 4000
        kept, _ = wait_s(m, 4_000_000)
    ok = done_ok(r) and fin and kept and fired(m) == 1 and state(m) == want and clean(m) and not m.mem(RTC_FLG, 1)[0] & 1
    return bool(ok), ev1(st, m, 'CF=%d, wait ended %s after %.0f us, hook calls %d' % (r['cf'], bool(fin), took, fired(m)))

def r17(board, defs, aie):
    c = alarm_setup(board, defs)
    if c is None: return None
    m, st = c
    m.clock = False
    r = set2(m) if aie else None
    w = call15(m, 0x8300, bx=UFLAG, cx=0x000F, dx=0x4240)                        # 1 s
    idle(m, lambda m: False, 3000)
    idle(m, lambda m: m.uc.reg_read(UC_X86_REG_EIP) == IDLE + 2 and m.uc.reg_read(UC_X86_REG_CS) == 0, 3000)
    m.cmos[0x0C], m.irq8_works = 0xE0, False                                      # one interrupt with both flags, then no more periodic ones
    cnt, n0, c0 = rd(m, RTC_CNT, 4), m.n70, m.c_reads
    kept, _ = wait_s(m, 3000)
    taken, reads, less = m.n70 - n0, m.c_reads - c0, cnt - rd(m, RTC_CNT, 4)
    m.irq8_works = True
    call15(m, 0x8301)
    ok = w['back'] and not w['cf'] and (r is None or done_ok(r)) and kept and taken == 1 and reads == 1 and less == 976 and fired(m) == (1 if aie else 0)
    return bool(ok), ev1(st, m, 'IRQ8 taken %d, register C reads %d, count down by %d, hook calls %d' % (taken, reads, less, fired(m)))

def r18(board, defs):
    c = alarm_setup(board, defs)
    if c is None: return None
    m, st = c
    m.clock = False
    m.cmos[0x0C] = 0x20
    r = set2(m)
    kept, _ = wait_s(m, 3000)
    return bool(done_ok(r) and kept and fired(m) == 0), ev1(st, m, 'CF=%d, hook calls %d' % (r['cf'], fired(m)))

# ---------------------------------------------------------------------------------------------------------------------------------- the row table
NO = 'M15_NO_RTCCLN'
RED_OF = {'R1': (NO,), 'R2': (NO,), 'R3': ('BUG_M15_RTCCLN_UNMASK8',), 'R4': (NO,), 'R5': (NO,), 'R6': ('BUG_M15_RTCCLN_NOBUSY',), 'R7': (NO,), 'R8': (NO,),
          'R9': ('BUG_M15_RTCCLN_NONMI',), 'R10': ('BUG_M15_RTCCLN_NOPAD', NO), 'R11': ('BUG_M15_RTCCLN_RESAVE', NO), 'R12': ('BUG_M15_RTCCLN_HLTCLI', NO)}
AL = 'M19_NO_ALARM'
RED_OF.update({'R13': (AL, 'BUG_ALARM_NOUNMASK', 'BUG_ALARM_NOSAVE'), 'R14': (AL, 'BUG_ALARM_TWICE', 'BUG_ALARM_HELD', 'BUG_ALARM_NOUIP', 'BUG_ALARM_NODIV'), 'R15': (AL,), 'R16': (AL, 'BUG_ALARM_NORECORD'),
               'R17': (AL, 'BUG_ALARM_NOAIE'), 'R18': (AL, 'BUG_ALARM_STALE')})
ONLY_IN = {('R14', AL): 'on,', ('R17', AL): 'both served', 'BUG_ALARM_HELD': 'clock held', 'BUG_ALARM_NOUIP': 'never ends', 'BUG_ALARM_TWICE': 'on,', 'BUG_ALARM_NODIV': 'divider stopped', 'BUG_ALARM_NORECORD': '83h set before', 'BUG_ALARM_NOAIE': 'without AIE', 'BUG_ALARM_NOSAVE': 'hooked'}   # a RED that one case of its row shows
REGRESSION = ('R3', 'R6', 'R9')                                         # also PASS on the M15_NO_RTCCLN build

def cases(row):
    c = []
    def add(name, fn): c.append((name, fn))
    def with_(f, **kw):
        def g(bd, d):
            m = posted(bd, d)
            if m is None: return None
            A0, B0, M0, S0 = m.base
            return as_found(bd, d, f, **{k: v(A0, B0, M0, S0) for k, v in kw.items()})
        return g
    if row == 'R1':
        for n, f in PATHS: add('R1 caller PIE on, IRQ8 unmasked; ' + n, with_(f, b=lambda A, Bb, M, S: Bb | 0x40, sm=lambda A, Bb, M, S: S & 0xFE))
    if row == 'R2':
        for n, f in PATHS: add('R2 IRQ8 unmasked, PIE off; ' + n, with_(f, b=lambda A, Bb, M, S: Bb & 0xBF, sm=lambda A, Bb, M, S: S & 0xFE))
    if row == 'R3':
        for n, f in PATHS: add('R3 IRQ8 masked, PIE off; ' + n, with_(f, b=lambda A, Bb, M, S: Bb & 0xBF, sm=lambda A, Bb, M, S: S | 0x01))
    if row == 'R4':
        for rate in (3, 0x0A, 0x0F, 0):
            for n, f in PATHS[0:1] + PATHS[3:4]:
                add('R4 rate %Xh before; %s' % (rate, n), with_(f, a=lambda A, Bb, M, S, rate=rate: (A & 0x70) | rate, b=lambda A, Bb, M, S: Bb & 0xBF))
    if row == 'R5':
        for s8 in (0, 1):
            for n, f in PATHS[0:1] + PATHS[3:4]:
                add('R5 master IRQ2 masked, IRQ8 %s; %s' % ('masked' if s8 else 'unmasked', n),
                    with_(f, mm=lambda A, Bb, M, S: M | 0x04, sm=lambda A, Bb, M, S, s8=s8: (S & 0xFE) | s8))
    if row == 'R6':
        for s in ('83h', '86h'): add('R6 %s while an 83h wait is active: busy, no write, the active wait unharmed' % s, lambda bd, d, s=s: r6(bd, d, s))
    if row == 'R7':
        add('R7a cancel with no wait active (caller PIE on, rate 3, IRQ8 unmasked): no RTC/PIC port write', r7a)
        add('R7b IRQ8 the caller enabled, taken by int70 with no wait active: no RTC/IMR write, PIE stays on', r7b)
    if row == 'R8':
        add('R8a IRQ8 raised inside the cancel window of an active 83h (caller PIE on, rate 3)', lambda bd, d: r8(bd, d, False))
        add('R8b expiry race: the tick that would end the wait is raised inside the cancel window', lambda bd, d: r8(bd, d, True))
    if row == 'R9':
        for w in ('83h set', '83h cancel', '86h bound'): add('R9 NMI after the helpers (NMI_FLG = 1): ' + w, lambda bd, d, w=w: r9(bd, d, w))
    if row == 'R10':
        for q in (0, 1, 500, 1900): add('R10 86h for %d us (caller PIE on, rate 3, both masked)' % q, lambda bd, d, q=q: r10(bd, d, q))
    if row == 'R11':
        add('R11 a second 83h after the caller cleared 40:A0 itself (Atlas still owns the state; caller rate Ah, PIE off, both masked)', r11)
    if row == 'R12':
        add('R12 86h entered with IF clear (caller PIE on, rate Fh, IRQ2 masked)', r12)
    if row == 'R13':
        add('R13 06h: INT 4Ah once at the set second (hooked: registers trashed by the hook)', lambda bd, d: r13(bd, d, True))
        add('R13 06h with the default INT 4Ah vector: the interrupt returns', lambda bd, d: r13(bd, d, False))
    if row == 'R14':
        for w, t in (('on', 'on, a second 06h'), ('held', 'the clock held (B bit 7)'), ('stuck', 'an update that never ends'), ('stopped', 'the divider stopped (A bits 6-4 = 110)')):
            add('R14 %s: CF = 1, nothing changed' % t, lambda bd, d, w=w: r14(bd, d, w))
    if row == 'R15': add('R15 07h stops the alarm, only AIE cleared', r15)
    if row == 'R16':
        for w, t in (('83h short', '83h set before the 06h, ending before the alarm'), ('83h long', '83h across the alarm'), ('86h', '86h across the alarm')):
            add('R16 alarm and wait: ' + t, lambda bd, d, w=w: r16(bd, d, w))
    if row == 'R17':
        add('R17 alarm and periodic flag in one register C read: both served', lambda bd, d: r17(bd, d, True))
        add('R17 alarm flag without AIE, with a periodic one: no INT 4Ah', lambda bd, d: r17(bd, d, False))
    if row == 'R18': add('R18 a stale alarm flag before 06h calls nothing', r18)
    return c

def line(tag, name, res):
    if res is None: tally['COULD-NOT-RUN'] += 1; print('COULD-NOT-RUN', tag, name); return
    ok, e = res
    print(('PASS' if ok else 'FAIL'), tag, name, '|', e); tally['PASS' if ok else 'FAIL'] += 1
def red(tag, name, res):
    if res is None: tally['COULD-NOT-RUN'] += 1; print('COULD-NOT-RUN', tag, name); return
    ok, e = res
    print(('CAUGHT' if not ok else 'NOT CAUGHT'), tag, name, '|', e); tally['CAUGHT' if not ok else 'NOT CAUGHT'] += 1

if __name__ == '__main__':
    for board in boards:
        m = posted(board, ())
        print('     %s POST left %s; private record fields %s' % (board, sname(m.base) if m else '(no POST)', REC or 'NONE (pre-group source)'))
        for row in rows:
            for name, fn in cases(row):
                line(board + ' FULL', name, fn(board, ()))
                if row in REGRESSION: line(board + ' ' + NO, name, fn(board, ('-D' + NO,)))
                for d in RED_OF[row]:
                    only = ONLY_IN.get((row, d), ONLY_IN.get(d))
                    if only and only not in name: continue
                    red(board + ' ' + d, name, fn(board, ('-D' + d,)))
    print('TALLY', dict(tally))
    build((), board='pb686')                                        # leave the FULL pb686 test image last (vbuild convention)
    sys.exit(1 if tally['FAIL'] or tally['NOT CAUGHT'] or tally['COULD-NOT-RUN'] else 0)
