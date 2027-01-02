# SPDX-License-Identifier: MIT
"""M14 group G2 (shutdown, 8042, PIC) under Unicorn (evidence U: models of the 8259s, the 8042 and the 287 reset line; no timing; NOT iron, NOT 86Box).
Usage: python tests/test_m14_g2.py [ITEM ...]      (no argument: every item; builds pb686 and 86box-neat, then the RED builds itself)
Exit 1 if a good-build check fails or a RED build is NOT caught.

Build switch of the lane: -DM14_NO_G2 rebuilds the M13 behaviour of every item here; the RED runs below use it as the RED of each item, so the same run is the
proof that the switch works (every item's RED check must FAIL on it). The same file, copied into an M13 source tree (b7aad9a), gives the "on M13 source" counts.

Items (M14 brief section 5 and 4.7; dispatch section 3.3):
  A3   shutdown 05h: EOI, 287 reset, bounded 8042 drain, jump through 40:67, stackless; since M18 SV-12 (D172, the owner's AR-7, amending D69 item 2) the 8259s
       are NOT re-initialised: the caller's bases and masks come back untouched.  [Superseded 2026-10-25: "EOI, 287 reset, both 8259s re-initialised to
       08h/70h, every IRQ masked, bounded 8042 drain, jump through 40:67, stackless"; -DM18_NO_SV12 builds that and is the RED of A3-R1b, A3-mask, A3-irq0]
  A24  shutdown 04h: 287 reset, POST's ICW text, POST's end-of-POST masks before INT 19h
  A6   INT 15h 91h keeps the caller's IF and CF; 90h still enables interrupts while it runs (since M17 B1-15 it returns the caller's IF; under
       M17_NO_INT15IF, IF = 1, the M14 expectation, asserted in a GREEN run of that build)
  A5   one more AAh self-test (after a drain and a settle) before the fatal F2
  B5   the keyboard disabled in the 8042 command byte (5Dh) through the A20 test, when the memory test starts and again from its end (hd_init);
       45h before the first key window.  M18 UX-08 (D176, AR-11), 2026-10-26: the interface is ON, with INT 09h live, during the real-mode parts of
       the cold-boot RAM test (Esc skips it, no other key is lost: tests/test_m18_mem.py UX08).  Superseded (M14-M17): "through the A20 test and the
       memory test"
  A25  kbc_rdout refuses a D0h answer with bit 0 clear (the reset line cannot read low on a running CPU); a POST note when the port could not be read
  A26  one IBF wait before D1h in kbc_a20 (was two back to back)
  A27  kbc_rdout: the AEh cleanup retried (bounded) and its failure reported (flag KBC_ST bit 0, CF set, POST line), the valid copy kept
  B4   DROPPED, no ROM change and no test: H-3 on the PB686 (M13 bench, 2026-10-11) found the keyboard alive after HW-mode injection and an 8042
       pulse reset, which was B4's only condition (brief B4, dec 8); dispatch section 0 and 3.3 record it as not needed on this board.
  A25 C4.3 has no test: Atlas makes no CPU speed change of its own (nothing to record in KBC_OUT).
"""
import sys, os, collections
sys.path.insert(0, 'tests')
from harness import *
from priv import P, PH
from screen import Screen, LOG

tally = collections.Counter()
RES = {}
def check(name, ok, msg=''):
    ok = bool(ok)
    tally['PASS' if ok else 'FAIL'] += 1
    RES[name] = ok
    print('PASS' if ok else 'FAIL', name, '|', msg)
    return ok
def rd(m, a, n=2): return int.from_bytes(m.mem(a, n), 'little')
def kst(m): return rd(m, PH('KBC_ST'), 1) if 'KBC_ST' in P else -1     # -1: a tree without the field (the M13 source)
def wr(m, a, v, n=2): m.uc.mem_write(a, int(v).to_bytes(n, 'little'))
def R(m, r): return m.uc.reg_read(r)

# ============================================================================================ models
class PIC8259:
    """ICW1-ICW4 sequencing, IMR, ISR, non-specific EOI. ICW1 clears the IMR (8259A data sheet); it is NOT assumed to clear the ISR (86Box keeps an
    in-service bit across a CPU reset, docs/M9a.md), so a stale ISR bit is cleared only by an EOI."""
    def __init__(s):
        s.imr, s.isr, s.state, s.cur, s.seqs = 0xFF, 0, 0, [], []
    def wr(s, a0, v):
        if a0 == 0:
            if v & 0x10:
                s.cur, s.state, s.imr = [v], 1, 0
            elif v == 0x20 and s.isr:                       # non-specific EOI: the highest-priority bit in service
                s.isr &= s.isr - 1
        elif s.state == 1:
            s.cur.append(v); s.state = 2 if not s.cur[0] & 2 else (3 if s.cur[0] & 1 else 0)
            if s.state == 0: s.seqs.append(list(s.cur))
        elif s.state == 2:
            s.cur.append(v); s.state = 3 if s.cur[0] & 1 else 0
            if s.state == 0: s.seqs.append(list(s.cur))
        elif s.state == 3:
            s.cur.append(v); s.state = 0; s.seqs.append(list(s.cur))
        else:
            s.imr = v
    @property
    def base(s): return s.seqs[-1][1] & 0xF8 if s.seqs else None

class G2M(Machine):
    """harness Machine + two 8259 models, the 287 reset line (OUT F1h puts the control word to its power-up value 037Fh in the CPU's x87, which Unicorn
    executes), port-write log. The 8042 is either the harness one (`kbc=None`: status OBF always set, 60h reads 55h) or a queue: status OBF = a byte waits;
    `stream` = a keyboard that never stops sending (a new byte is there at every status read); `late` = (status reads after the first data read, byte)."""
    def __init__(s, img, syms, cmos, kbc=None, sysflag=True, **k):
        s.pic = {0x20: PIC8259(), 0xA0: PIC8259()}
        s.pw, s.reads60, s.f1 = [], 0, 0
        s.kq = kbc; s.stream = False; s.late = []; s.st_reads = 0; s.first_read_at = None
        super().__init__(img, syms, cmos, **k)
        if sysflag: s.kbc_status |= 4
    def _in(s, uc, port, size, ud):
        if port in (0x21, 0xA1): return s.pic[port - 1].imr
        if s.kq is not None and port == 0x64:
            s.st_reads += 1
            if s.first_read_at is not None:
                for ent in list(s.late):
                    if s.st_reads - s.first_read_at >= ent[0]: s.kq.append(ent[1]); s.late.remove(ent)
            return (1 if (s.kq or s.stream) else 0) | 4
        if s.kq is not None and port == 0x60:
            s.reads60 += 1
            if s.first_read_at is None: s.first_read_at = s.st_reads
            if s.kq: return s.kq.pop(0)
            return 0x1E if s.stream else 0
        return super()._in(uc, port, size, ud)
    def _out(s, uc, port, size, val, ud):
        val &= 255
        s.pw.append((port, val))
        if port in (0x20, 0xA0): s.pic[port].wr(0, val)
        elif port in (0x21, 0xA1): s.pic[port - 1].wr(1, val)
        if port == 0xF1:
            s.f1 += 1; uc.reg_write(UC_X86_REG_FPCW, 0x037F)
        super()._out(uc, port, size, val, ud)
    def w(s, ports):
        ports = (ports,) if isinstance(ports, int) else ports
        return [v for p, v in s.pw if p in ports]

def build_pair(defs, board):
    return build(defs, board=board)

def program_pics(m, mbase=0x20, sbase=0x28, mmask=0x5A, smask=0xA5, misr=0, sisr=0):
    """the state a previous session (an OS in protected mode) left: bases moved, masks of its own, in-service bits"""
    for ch, base, cas, msk, isr in ((m.pic[0x20], mbase, 4, mmask, misr), (m.pic[0xA0], sbase, 2, smask, sisr)):
        for a0, v in ((0, 0x11), (1, base), (1, cas), (1, 1), (1, msk)): ch.wr(a0, v)
        ch.isr = isr

def irq0_lands(m):
    """IRQ0 as the model would deliver it once the resumed code opens it: blocked by a set IMR bit 0 or an ISR bit 0 (nothing outranks IRQ0); else
    vector = master base + 0. Returns (vector or None, why)."""
    mp = m.pic[0x20]
    if mp.isr & 1: return None, 'ISR bit 0 still set (no EOI): IRQ0 is blocked'
    return mp.base, 'base %s' % (hex(mp.base) if mp.base is not None else None)

TRAP = 0x5000
def shut(B, code, pre=None, kbc=(), stream=False, late=(), until=None, max_insn=3_000_000):
    """a CPU reset with the 8042 system flag held and CMOS 0Fh = code; the resume vector 40:67 -> 0000:TRAP holds `fnstcw [5100h]` then `jmp $` (the 287 control word
    the resumed program sees). Returns the machine, where it stopped, and the control word the resumed code read."""
    img, syms = B
    c = cmos_default(); c[0x0F] = code
    m = G2M(img, syms, c, kbc=list(kbc) if kbc is not None else None)
    m.stream = stream; m.late = list(late)
    wr(m, 0x467, TRAP); wr(m, 0x469, 0)
    m.uc.mem_write(TRAP, bytes([0x2E, 0xD9, 0x3E, 0x00, 0x51, 0xEB, 0xFE]))     # fnstcw [cs:0x5100] ; jmp $  (CS = 0 at the resume)
    wr(m, 0x5100, 0xDEAD)
    m.uc.mem_write(0x1000, bytes([0xA5]) * 0x3000)                       # RAM that a POST would disturb
    m.uc.mem_write(0x4F0, bytes([0xA5]) * 16)                            # BDA tail
    m.uc.reg_write(UC_X86_REG_FPCW, 0x0272)                               # a non-default control word, as a program in the dead session left it
    if pre: pre(m)
    stop = until if until is not None else TRAP + 5
    cs, ip = m.boot(stop, max_insn=max_insn)
    m.at = (cs << 4) + ip
    m.cw = rd(m, 0x5100)
    return m

def untouched(m): return m.mem(0x1000, 0x3000) == bytes([0xA5]) * 0x3000 and m.mem(0x4F0, 16) == bytes([0xA5]) * 16

# ============================================================================================ A3: shutdown 05h
POST_ICW = None
def post_icw(B):
    """POST's own ICW sequences on both chips, derived from a cold POST of the same image (never typed)"""
    img, syms = B
    m = G2M(img, syms, cmos_default(), sysflag=False)
    m.add_card(0x3D4)
    m.boot(0xF0000 + syms['post_setup_hook'], max_insn=40_000_000)
    return m.pic[0x20].seqs[-1], m.pic[0xA0].seqs[-1]

def a3(B, tag):
    icw_m, icw_s = post_icw(B)
    pre = lambda m: program_pics(m, sisr=0x01)
    m = shut(B, 5, pre=pre, kbc=[0x9C])                                  # one byte (Enter break) waiting in the 8042
    eoi = [(p, v) for p, v in m.pw if p in (0x20, 0xA0) and not v & 0x10]
    ok_icw = m.pic[0x20].seqs[-1:] == [icw_m] and m.pic[0xA0].seqs[-1:] == [icw_s] and icw_m[1] == 0x08 and icw_s[1] == 0x70
    check(f'A3-R1 [{tag}] 05h: EOI to the slave then the master before anything else on the 8259s, jump through 40:67, CMOS 0Fh cleared',
          m.at == TRAP + 5 and eoi[:2] == [(0xA0, 0x20), (0x20, 0x20)] and m.pw.index((0xA0, 0x20)) < min([i for i, (p, v) in enumerate(m.pw) if p in (0x21, 0xA1) or (p in (0x20, 0xA0) and v & 0x10)] or [10**9]) and m.cmos[0x0F] == 0,
          f'at={m.at:X} eoi={[(hex(p), hex(v)) for p, v in eoi]} cmos0F={m.cmos[0x0F]}')
    # M18 SV-12 (D172, AR-7, amending D69 item 2): fixture invalidated by an intentional contract change; semantic assertion retained; no acceptance threshold
    # relaxed.  The previous session (program_pics) moved the master to 20h and the slave to 28h with masks 5Ah/A5h: 05h must hand those back as they were.
    # [Superseded 2026-10-25: A3-R1b "both 8259s get ICW1-ICW4 equal to POST's own" (ok_icw, derived from a cold POST: master %s slave %s); A3-mask "every
    # IRQ masked at the jump (IMR FFh/FFh), written after the ICWs".  -DM18_NO_SV12 builds that behaviour and must fail both rows below.]
    icws = [(p, v) for p, v in m.pw if p in (0x20, 0xA0) and v & 0x10]
    check(f'A3-R1b [{tag}] 05h: neither 8259 is programmed (no ICW1): the bases the previous session set come back (master 20h, slave 28h)',
          not icws and m.pic[0x20].base == 0x20 and m.pic[0xA0].base == 0x28 and not ok_icw,
          f'ICW1 writes {[(hex(p), hex(v)) for p, v in icws]} bases {m.pic[0x20].base}/{m.pic[0xA0].base} (POST\'s own: master {[hex(v) for v in icw_m]}, slave {[hex(v) for v in icw_s]})')
    mw = [(p, v) for p, v in m.pw if p in (0x21, 0xA1)]
    check(f'A3-mask [{tag}] 05h: no mask write; the masks the previous session set come back (IMR 5Ah/A5h)', not mw and (m.pic[0x20].imr, m.pic[0xA0].imr) == (0x5A, 0xA5),
          f'mask writes {[(hex(p), hex(v)) for p, v in mw]} imr={m.pic[0x20].imr:02X}/{m.pic[0xA0].imr:02X}')
    check(f'A3-drain [{tag}] 05h: the byte waiting in the 8042 output buffer is gone at the jump', m.kq == [] and m.reads60 >= 1, f'left {m.kq} reads={m.reads60}')
    check(f'A3-287 [{tag}] 05h: a non-default 287 control word (0272h) before the trip reads as the post-reset value 037Fh in the resumed program (one OUT F1h, 0)',
          m.cw == 0x037F and m.w(0xF1) == [0], f'cw={m.cw:04X} F1={m.w(0xF1)}')
    check(f'A3-ram [{tag}] 05h: RAM and the BDA tail untouched, 40:67 intact, CMOS written only to clear 0Fh, no video write',
          untouched(m) and rd(m, 0x467) == TRAP and m.cmos_writes == [(0x0F, 0)] and not [1 for p, v in m.pw if p in (0x3B4, 0x3B5, 0x3D4, 0x3D5, 0x3B8, 0x3D8)],
          f'ram={untouched(m)} cmos={m.cmos_writes}')
    # the resumed program opens IRQ0: where does it land?  (the previous session had the master at 20h)
    vec, why = irq0_lands(m)
    check(f'A3-irq0 [{tag}] 05h after a session that moved the master to 20h/the slave to 28h with the slave in service: IRQ0 lands on the caller\'s base, INT 20h, once the program unmasks it (M18 SV-12; was INT 08h)',
          vec == 0x20, why)
    m2 = shut(B, 5, kbc=[0x1C], late=[(400, 0x9C)])                      # a second byte arrives while the drain runs
    check(f'A3-late [{tag}] 05h: a second byte arriving during the drain is taken too (the quiet window restarts)', m2.at == TRAP + 5 and m2.kq == [] and not m2.late and m2.reads60 == 2,
          f'left={m2.kq} pending={m2.late} reads={m2.reads60}')
    m3 = shut(B, 5, kbc=[], stream=True, max_insn=3_000_000)            # a keyboard that never stops sending
    check(f'A3-bound [{tag}] 05h with a keyboard that never stops sending: the drain stops at its bound (at most 16 bytes) and the resume is reached',
          m3.at == TRAP + 5 and 1 <= m3.reads60 <= 16, f'at={m3.at:X} reads={m3.reads60}')
    for code in (0x09, 0x0A):
        if code == 0x09:
            def pre9(m):
                regs = [0x1111, 0x2222, 0x3333, 0x4444, 0x5555, 0, 0x6666, 0x7777, 0x8888, 0x9999, TRAP, 0x0000, 0x0202]
                m.uc.mem_write(0x20800, b''.join(v.to_bytes(2, 'little') for v in regs)); wr(m, 0x469, 0x2000); wr(m, 0x467, 0x800)
            mq = shut(B, code, pre=pre9, kbc=[0x9C])
        else:
            mq = shut(B, code, kbc=[0x9C])
        check(f'A3-quiet{code:02X} [{tag}] {code:02X}h stays quiet: no 8259, F1h or 8042 data traffic, the waiting byte is still there, the control word survives',
              mq.at == TRAP + 5 and not [1 for p, v in mq.pw if p in (0x21, 0xA1, 0xF1, 0x60) or (p in (0x20, 0xA0) and v & 0x10)] and mq.kq == [0x9C] and mq.cw == 0x0272,
              f'at={mq.at:X} pw={[(hex(p), hex(v)) for p, v in mq.pw if p in (0x20, 0x21, 0xA0, 0xA1, 0xF1, 0x60)]} kq={mq.kq} cw={mq.cw:04X}')


# ============================================================================================ A24: shutdown 04h
def hook_absent(m):
    """no 287: the probe's control/status words keep the empty-socket pattern 55AAh (as tests/test_m12_fpu.py hook_absent_cw)"""
    syms = m.syms
    def h(uc, addr, size, ud):
        bp, ss = uc.reg_read(UC_X86_REG_BP), uc.reg_read(UC_X86_REG_SS)
        uc.mem_write((ss << 4) + bp + 2, (0x55AA).to_bytes(2, 'little')); uc.mem_write((ss << 4) + bp, (0x55AA).to_bytes(2, 'little'))
    m.uc.hook_add(UC_HOOK_CODE, h, None, 0xF0000 + syms['fpu_chk'], 0xF0000 + syms['fpu_chk'])

def cold_post(B, absent=False, kbc=None):
    img, syms = B
    m = G2M(img, syms, cmos_default(), kbc=kbc, sysflag=False, ram_kb=1024)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    m.add_card(0x3D4)
    if absent: hook_absent(m)
    cs, ip = m.boot(0xF0000 + syms['int19'], max_insn=60_000_000)
    m.reached = (cs << 4) + ip == 0xF0000 + syms['int19']
    return m

def a24(B, tag):
    img, syms = B
    for absent in (False, True):
        t = f'{tag} 287 {"absent" if absent else "present"}'
        m = cold_post(B, absent=absent)
        end_imr = (m.pic[0x20].imr, m.pic[0xA0].imr); icw = (m.pic[0x20].seqs[-1], m.pic[0xA0].seqs[-1]); equip = rd(m, 0x410)
        # the dead session: bases moved, masks of its own, IRQ0 in service; then CMOS 0Fh = 04h and a reset with the system flag held
        program_pics(m, misr=0x01, sisr=0x01)
        wr(m, 0x19 * 4, 0x5100); wr(m, 0x19 * 4 + 2, 0)
        m.uc.mem_write(0x5100, bytes([0x2E, 0xD9, 0x3E, 0x00, 0x52, 0xEB, 0xFE]))      # fnstcw [cs:5200h] ; jmp $
        wr(m, 0x5200, 0xDEAD)
        m.uc.mem_write(0x20000, bytes([0xA5]) * 0x3000)
        m.uc.reg_write(UC_X86_REG_FPCW, 0x0272)
        m.cmos[0x0F] = 4; m.kbc_status |= 4; m.pw = []; m.f1 = 0; m.cmos_writes = []
        n0 = (len(m.pic[0x20].seqs), len(m.pic[0xA0].seqs))
        cs, ip = m.boot(0x5105, max_insn=3_000_000)
        at = (cs << 4) + ip
        ss = m.uc.reg_read(UC_X86_REG_SS)
        f1i = [i for i, (p, v) in enumerate(m.pw) if p == 0xF1]
        lastmask = max([i for i, (p, v) in enumerate(m.pw) if p in (0x21, 0xA1)] or [-1])
        check(f'A24-boot [{t}] 04h: INT 19h reached with the POST stack (SS = 0030h), CMOS 0Fh cleared, no 8042 or video write, RAM untouched',
              at == 0x5105 and ss == 0x30 and m.cmos[0x0F] == 0 and not [1 for p, v in m.pw if p in (0x60, 0x64, 0x3B4, 0x3B5, 0x3D4, 0x3D5, 0x3B8, 0x3D8)] and m.mem(0x20000, 0x3000) == bytes([0xA5]) * 0x3000,
              f'at={at:X} ss={ss:X} cmos0F={m.cmos[0x0F]}')
        check(f'A24-icw [{t}] 04h: both 8259s get the ICW1-ICW4 of POST (derived from the cold POST of this image: {[[hex(v) for v in q] for q in icw]})',
              (m.pic[0x20].seqs[-1:], m.pic[0xA0].seqs[-1:]) == ([icw[0]], [icw[1]]) and (len(m.pic[0x20].seqs), len(m.pic[0xA0].seqs)) == (n0[0] + 1, n0[1] + 1),
              f'master {m.pic[0x20].seqs} slave {m.pic[0xA0].seqs}')
        check(f'A24-mask [{t}] 04h: the IMRs at INT 19h entry equal those at INT 19h entry of a cold POST ({end_imr[0]:02X}/{end_imr[1]:02X}, derived, equipment word {equip:04X})',
              (m.pic[0x20].imr, m.pic[0xA0].imr) == end_imr, f'got {m.pic[0x20].imr:02X}/{m.pic[0xA0].imr:02X}')
        check(f'A24-287 [{t}] 04h: one OUT F1h,0 before the masks are opened; the resumed boot code reads the post-reset control word 037Fh',
              m.w(0xF1) == [0] and f1i and f1i[0] < lastmask and rd(m, 0x5200) == 0x037F, f'F1={m.w(0xF1)} cw={rd(m, 0x5200):04X}')
        vec, why = irq0_lands(m)
        check(f'A24-irq0 [{t}] 04h after a session with the master at 20h and IRQ0 in service: IRQ0 is open and lands on INT 08h', vec == 0x08 and not m.pic[0x20].imr & 1, why)
        check(f'A24-scratch [{t}] 04h: FPU_FLG (POST scratch) is zero again at INT 19h', rd(m, PH('FPU_FLG'), 1) == 0, f'FPU_FLG={rd(m, PH("FPU_FLG"), 1)}')
    # the system flag clear: a stale 04h is no shutdown, a normal POST runs
    c = cmos_default(); c[0x0F] = 4
    m = G2M(img, syms, c, sysflag=False); m.add_card(0x3D4)
    cs, ip = m.boot(0xF0000 + syms['post_setup_hook'], max_insn=40_000_000)
    check(f'A24-flag [{tag}] 04h in CMOS with the 8042 system flag clear (power-on): a normal POST runs (the POST probe writes F1h once), CMOS 0Fh cleared',
          (cs << 4) + ip == 0xF0000 + syms['post_setup_hook'] and m.f1 == 1 and m.cmos[0x0F] == 0, f'at={(cs << 4) + ip:X} F1 writes={m.f1}')


# ============================================================================================ A6: INT 15h 91h / 90h
def int_flags(m, n, ax, flags, seen_if=None):
    """INT n through the IVT with the caller's FLAGS word chosen (Machine.int always pushes 0002h); returns (AX, FLAGS at the return stub).
    seen_if: a list; when given, every instruction run in the F000 segment before the return stub appends 1 if IF was set as it started, else 0."""
    uc, stub = m.uc, m.stub
    hk = None
    if seen_if is not None:
        def h(uc_, ad, sz, ud):
            if ad != 0xF0000 + stub: seen_if.append(1 if uc_.reg_read(UC_X86_REG_EFLAGS) & 0x200 else 0)
        hk = uc.hook_add(UC_HOOK_CODE, h, None, 0xF0000, 0xFFFFF)
        uc.ctl_flush_tb()      # a block translated before the hook was added (the 91h calls run the same STI path under -DM14_NO_G2) would not call it
    for r, v in ((UC_X86_REG_AX, ax), (UC_X86_REG_DS, 0x40), (UC_X86_REG_SS, 0x30), (UC_X86_REG_SP, 0x100 - 6)):
        uc.reg_write(r, v)
    uc.reg_write(UC_X86_REG_EFLAGS, flags)
    uc.mem_write(0x300 + 0x100 - 6, stub.to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little') + flags.to_bytes(2, 'little'))
    off, seg = rd(m, n * 4), rd(m, n * 4 + 2)
    uc.reg_write(UC_X86_REG_CS, seg)
    try:
        uc.emu_start((seg << 4) + off, 0xF0000 + stub, 0, 200_000)
    finally:
        if hk is not None: uc.hook_del(hk); uc.ctl_flush_tb()
    return uc.reg_read(UC_X86_REG_AX), uc.reg_read(UC_X86_REG_EFLAGS)

def a6(B, tag, m16_if=False):
    """m16_if: the build is -DM17_NO_INT15IF (the M16 exits): A6-90 then expects the old IF = 1 on return, as before B1-15"""
    img, syms = B
    m = G2M(img, syms, cmos_default(), sysflag=False); m.add_card(0x3D4)
    m.boot(0xF0000 + syms['post_setup_hook'], max_insn=40_000_000)
    IF, CF = 0x200, 1
    res = {}
    for fl in (0x0002, 0x0002 | CF, 0x0002 | IF, 0x0002 | IF | CF):
        res[fl] = int_flags(m, 0x15, 0x91FF, fl)
    check(f'A6-if0 [{tag}] INT 15h AX=91FFh entered with IF = 0 returns with IF = 0 (an interrupt handler calls it before its EOI)',
          not res[0x0002][1] & IF and not res[0x0003][1] & IF, f'flags out {res[0x0002][1]:04X} {res[0x0003][1]:04X}')
    check(f'A6-if1 [{tag}] INT 15h 91h entered with IF = 1 returns with IF = 1', res[0x0202][1] & IF and res[0x0203][1] & IF, f'flags out {res[0x0202][1]:04X} {res[0x0203][1]:04X}')
    check(f'A6-cf [{tag}] INT 15h 91h returns the caller CF (set stays set, clear stays clear; the mature-BIOS rule, dec 2)',
          bool(res[0x0003][1] & CF) and bool(res[0x0203][1] & CF) and not res[0x0002][1] & CF and not res[0x0202][1] & CF,
          ' '.join(f'{k:04X}->{v[1]:04X}' for k, v in res.items()))
    check(f'A6-ah [{tag}] INT 15h 91h: AH = 0, AL unchanged (FFh)', all(v[0] == 0x00FF for v in res.values()), str([hex(v[0]) for v in res.values()]))
    # A6-90, rewritten 2026-10-24 for M17 B1-15 (D145 item 4, D154-1 section C: INT 15h 90h now returns the caller's IF; the entry STI stays).
    # Fixture invalidated by an intentional contract change; semantic assertion retained; no acceptance threshold relaxed.
    # The retained assertion is what 90h does: interrupts are enabled while it runs (every located image does this; BUG_A6_90_TOO, 90h above the STI,
    # must still fail), AH = 0, CF clear.  Only the IF on return changes: the caller's IF (B1-15), or IF = 1 under -DM17_NO_INT15IF (the M16 exit, the
    # old expectation, still asserted there).  The superseded single case (entry FLAGS 0002h, IF = 1 on return) is the first case below; two cases are added:
    # a caller with CF set (the CF clear assertion then has something to clear) and a caller with IF = 1.
    out90 = []
    for fl in (0x0002, 0x0002 | CF, 0x0002 | IF):
        seen = []
        a0, f0 = int_flags(m, 0x15, 0x9000, fl, seen)
        want_if = True if m16_if else bool(fl & IF)
        out90.append((bool(seen) and max(seen) == 1 and bool(f0 & IF) == want_if and a0 >> 8 == 0 and not f0 & CF,
                      f'in {fl:04X}: ax={a0:04X} fl={f0:04X} IF on during the call={bool(seen) and max(seen) == 1} want IF out={int(want_if)}'))
    check(f'A6-90 [{tag}] INT 15h 90h: interrupts enabled during the call (every located image enables interrupts on 90h), AH = 0, CF clear; IF on return = '
          + ('1 (the M16 exit, -DM17_NO_INT15IF)' if m16_if else "the caller's (M17 B1-15)") + '; callers IF=0, IF=0 CF=1, IF=1',
          all(o for o, _ in out90), '; '.join(e for _, e in out90))


# ============================================================================================ the 8042 at POST (A5, B5, A25, A26, A27)
import test_m13_kbc as KBC
class G2K(KBC.KM):
    """tests/test_m13_kbc.py KM (output buffer queue, output port, ADh/AEh, race / in-flight bytes) plus:
      aa_script  the answers to successive AAh commands (a list of byte lists; default [55h]): a stale byte ahead of the answer, no answer, FCh ...
      cmdbyte    the command byte as written (60h + data); bit 4 = keyboard interface disabled, kept in step with ADh / AEh
      held       keys the keyboard holds while the interface is off (its clock is inhibited); released into the output buffer when the interface is enabled
      stray      bytes that land in the output buffer at a D0h even with the interface off (the A25 refusal case)
      ibf_after  status reads during which IBF stays set once the D0h answer has been read; a command or data byte written while IBF is set is LOST
      status reads are logged as ('rd', 'st') (window_ok ignores 'rd' entries)."""
    def __init__(s, *a, **k):
        s.aa_script, s.cmdbyte, s.held, s.stray, s.ibf_after, s.ibf, s.lost, s.offers = [], None, [], [], 0, 0, [], []
        s.aa_n, s.last_cmd, s.cmdbytes = 0, None, []
        super().__init__(*a, **k)
    def set_off(s, off):
        s.kbd_off = off
        if s.cmdbyte is not None: s.cmdbyte = (s.cmdbyte | 0x10) if off else (s.cmdbyte & ~0x10)
        if not off and s.held: s.q.extend(s.held); s.held = []
    def offer(s, sc, where):
        s.offers.append((where, s.kbd_off, s.cmdbyte))
        if s.kbd_off: s.held.append(sc)
        else: s.q.append(sc)
    def _in(s, uc, port, size, ud):
        if port == 0x64:
            s.log.append(('rd', 'st'))
            v = KBC.KM._in(s, uc, port, size, ud)
            if s.ibf > 0: s.ibf -= 1; v |= 2
            return v
        if port == 0x60:
            v = KBC.KM._in(s, uc, port, size, ud)
            if s.last_cmd == 0xD0 and s.ibf_after: s.ibf = s.ibf_after; s.ibf_after = 0
            s.last_cmd = None
            return v
        return KBC.KM._in(s, uc, port, size, ud)
    def _out(s, uc, port, size, val, ud):
        val &= 255
        if port in (0x60, 0x64) and s.ibf > 0:
            s.lost.append((port, val)); s.log.append(('lost', port, val)); return
        if port == 0x64:
            s.last_cmd = val
            if val == 0xAA:
                s.aa_n += 1
                s.log.append(('cmd', val)); s.expect = None
                s.q.extend(s.aa_script.pop(0) if s.aa_script else [0x55]); return
            if val == 0xD0 and s.stray: s.q.append(s.stray.pop(0))
            if val == 0xAD: s.set_off(True)
            if val == 0xAE:
                KBC.KM._out(s, uc, port, size, val, ud); s.set_off(False); return
        if port == 0x60 and s.expect == 'cmd':
            KBC.KM._out(s, uc, port, size, val, ud)
            s.cmdbyte = val; s.cmdbytes.append(val); s.set_off(bool(val & 0x10)); return
        KBC.KM._out(s, uc, port, size, val, ud)

def kpost(B, until='int19', max_insn=150_000_000, setup=None, hooks=(), port=0x49, d0hi=False):
    img, syms = B
    m = G2K(img, syms, KBC.cmos_b1(False), port=port, ram_kb=2048, d0hi=d0hi)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    m.add_card(0x3D4); m.syms = syms
    if setup: setup(m)
    for sym, fn in hooks:
        a = 0xF0000 + syms[sym]
        m.uc.hook_add(UC_HOOK_CODE, (lambda f: (lambda uc, ad, sz, ud: f(m)))(fn), None, a, a)
    fin = 0xF0000 + syms[until]
    cs, ip = m.boot(fin, max_insn=max_insn, max_resets=40)
    m.reached = (cs << 4) + ip == fin
    return m

def a5(B, tag):
    def cmds_between_aa(m):
        idx = [i for i, e in enumerate(m.log) if e == ('cmd', 0xAA)]
        return [e for e in m.log[idx[0] + 1:idx[1]] if e[0] != 'rd'] if len(idx) >= 2 else None
    m = kpost(B, setup=lambda m: setattr(m, 'aa_script', [[0x1C, 0x55], [0x55]]))
    check(f'A5-stale [{tag}] a stale 1Ch arrives after the drain and is read as the answer to the first AAh, the second AAh answers 55h: POST continues to INT 19h, no F2',
          m.reached and m.aa_n == 2 and 0xF2 not in m.p80, f'reached={m.reached} AAh x{m.aa_n} last POST {m.p80[-1:]}')
    between = cmds_between_aa(m)
    check(f'A5-noside [{tag}] between the two AAh commands the BIOS writes nothing to the 8042 (no output-port command or data byte runs twice; only status and data reads)',
          between == [], f'writes between: {between}')
    m = kpost(B, setup=lambda m: setattr(m, 'aa_script', [[], [0x55]]))
    check(f'A5-timeout [{tag}] no answer at all to the first AAh (the wait runs out), 55h to the second: POST continues, no F2', m.reached and m.aa_n == 2 and 0xF2 not in m.p80,
          f'reached={m.reached} AAh x{m.aa_n} last POST {m.p80[-1:]}')
    m = kpost(B)
    check(f'A5-once [{tag}] a healthy 8042 (55h at once) gets exactly one AAh', m.reached and m.aa_n == 1, f'AAh x{m.aa_n}')
    # M18 IS-17 (AR-36, D210), 2026-10-26: a wrong answer twice now warns and POST goes on; superseded A5-guard (M14-M17): "FCh to both AAh commands still
    # halts at F2". The guard still proves the answer is read (BUG_KBC_ST_IGNORE gives no warning line); A5-none keeps the fatal F2 for no answer.
    m = kpost(B, setup=lambda m: setattr(m, 'aa_script', [[0xFC], [0xFC]]))
    w = Screen.read(m).has('Keyboard controller self-test returned FC, carrying on', LOG)      # wording D225 (AR-46)
    check(f'A5-guard [{tag}] (GREEN guard) an 8042 that answers FCh to both AAh commands: POST goes on to INT 19h with "Keyboard controller self-test returned FC, carrying on", no F2',
          m.reached and 0xF2 not in m.p80 and m.aa_n == 2 and w, f'reached={m.reached} AAh x{m.aa_n} POST codes {m.p80[-3:]} warning line={w}')
    m = kpost(B, setup=lambda m: setattr(m, 'aa_script', [[], []]), max_insn=40_000_000)
    check(f'A5-none [{tag}] no answer to either AAh command: still the fatal F2 (B3), INT 19h never reached',
          not m.reached and m.p80[-1:] == [0xF2] and m.aa_n == 2, f'reached={m.reached} AAh x{m.aa_n} POST codes {m.p80[-3:]}')


def b5(B, tag):
    hooks = [(w, (lambda w: (lambda m: m.offer(0x1E, w)))(w)) for w in ('a20_post', 'memtest_post', 'hd_init', 'post_setup_hook', 'mon_window')]
    m = kpost(B, hooks=hooks)
    off = {w: (o, c) for w, o, c in m.offers}
    writes = m.cmdbytes
    # M18 UX-08, 2026-10-26: hd_init (the first call after the memory test) added; superseded name (M14-M17): "... OFF in the command byte (bit 4) at the
    # memory test and at the A20 test ..."
    check(f'B5-off [{tag}] the keyboard interface is OFF in the command byte (bit 4) when the memory test starts, right after it (hd_init) and at the A20 test, and a key offered there does not reach the output buffer',
          m.reached and all(off.get(w, (False, None))[0] and (off[w][1] or 0) & 0x10 for w in ('a20_post', 'memtest_post', 'hd_init')),
          f'(off, command byte) memtest={off.get("memtest_post")} a20={off.get("a20_post")}')
    check(f'B5-45 [{tag}] at INT 19h the command byte is 45h and the interface is on; the held keys reached the output buffer once it was enabled',
          m.reached and m.cmdbyte == 0x45 and not m.kbd_off and not m.held, f'command byte {m.cmdbyte} off={m.kbd_off} held={m.held} writes={[hex(v) for v in writes]}')
    check(f'B5-keywin [{tag}] the Setup key window and the monitor window see a key (interface on, command byte 45h, before them)',
          all(off.get(w, (True, 0))[0] is False and off[w][1] == 0x45 for w in ('post_setup_hook', 'mon_window')),
          f'setup={off.get("post_setup_hook")} monitor={off.get("mon_window")}')
    check(f'B5-sys [{tag}] every command byte POST writes keeps the system flag (bit 2) and IRQ1 (bit 0): the warm-start detection is unchanged',
          writes and all(v & 0x05 == 0x05 for v in writes) and m.sysflag, f'command bytes {[hex(v) for v in writes]}')
    m2 = kpost(B, setup=lambda m: m.uc.mem_write(0x472, (0x1234).to_bytes(2, 'little')) or setattr(m, 'sysflag', True), hooks=hooks)
    off2 = {w: (o, c) for w, o, c in m2.offers}
    check(f'B5-warm [{tag}] a warm POST (40:72 = 1234h, system flag set) also keeps the keyboard off through the A20 test and ends with 45h',
          m2.reached and off2.get('a20_post', (False,))[0] and m2.cmdbyte == 0x45, f'a20={off2.get("a20_post")} end={m2.cmdbyte}')


def a25(B, tag, d0hi=False, port=0x49):
    m = kpost(B, port=port, d0hi=d0hi)
    check(f'A25-guard [{tag}] (GREEN guard) {"on the measured PB686 profile (bits 6/7 HIGH under ADh)" if d0hi else "in the synthetic low-bits-6/7 world"}, an 8042 that answers D0h with the real port ({port:02X}h) is accepted: KBC_OUT = the sanitised port, KBC_ST = 0, no 8042 note on screen',
          m.reached and rd(m, PH('KBC_OUT'), 1) == KBC.sanitized(port) and kst(m) in (0, -1) and Screen.read(m).lacks(b'8042 output port') and Screen.read(m).lacks(b'keyboard interface did not'),
          f'KBC_OUT={rd(m, PH("KBC_OUT"), 1):02X} KBC_ST={kst(m)}')
    if 'KBC_ST' in P:
        m = kpost(B, port=port, d0hi=d0hi, setup=lambda m: m.uc.mem_write(PH('KBC_ST'), bytes([0x5F])))   # RAM garbage in the KBC_ST byte at power-on (test_b1 S1d found it left as it was)
        check(f'A25-clear [{tag}] KBC_ST holds garbage (5Fh) before POST and the D0h read is good: POST clears it, KBC_ST = 0 at INT 19h, no 8042 note on screen',
              m.reached and kst(m) == 0 and Screen.read(m).lacks(b'keyboard interface did not'), f'KBC_ST={kst(m)}')
    def stray(m): m.answer_d0 = False; m.stray = [0x1C]
    m = kpost(B, port=port, d0hi=d0hi, setup=stray, max_insn=400_000_000)
    check(f'A25-refuse [{tag}] the byte that answers the POST D0h is a stray 1Ch (bits 0, 6, 7 clear): it is refused, KBC_OUT stays "no copy" (0), KBC_ST bit 1 set, no output-port write ever carries it',
          m.reached and rd(m, PH('KBC_OUT'), 1) == 0 and kst(m) > 0 and kst(m) & 2 and not m.d1, f'KBC_OUT={rd(m, PH("KBC_OUT"), 1):02X} KBC_ST={kst(m)} writes={[hex(v) for v in m.d1[:4]]}')
    check(f'A25-noteref [{tag}] the refusal is said on screen at POST (C4.2: a visible note, no retry)', m.reached and Screen.read(m).has(b'D0h answer refused', LOG), '')
    m = kpost(B, port=port, d0hi=d0hi, setup=lambda m: setattr(m, 'answer_d0', False), max_insn=400_000_000)
    check(f'A25-note [{tag}] an 8042 that never answers D0h: POST completes and says so on screen (C4.2); A20 test reports the timeout as before (K8)',
          m.reached and Screen.read(m).has(b'no answer to D0h; A20 will read it each time', LOG) and rd(m, PH('A20_RES'), 1) == 3, f'A20_RES={rd(m, PH("A20_RES"), 1)}')
    def stale(m):
        m.answer_d0 = False
        from priv import PRIV_PHYS, m19_basemem, m19_seed
        if m19_basemem('pb686'): m19_seed(m, PRIV_PHYS >> 4)    # v0.95: a warm start keeps the last session's block only if its code and header are there (base_early): they are
        m.uc.mem_write(PH('KBC_OUT'), bytes([0xCD]))            # what the last session read (a valid copy, bit 0 set) still sits in the block on a warm start
        m.uc.mem_write(0x472, (0x1234).to_bytes(2, 'little')); m.sysflag = True
    m = kpost(B, port=port, d0hi=d0hi, setup=stale, max_insn=400_000_000)
    check(f'A25-fresh [{tag}] a warm POST whose D0h gets no answer does not keep the copy of the last session (CDh): KBC_OUT = 0 and the note is printed',
          m.reached and rd(m, PH('KBC_OUT'), 1) == 0 and Screen.read(m).has(b'no answer to D0h; A20 will read it each time', LOG), f'KBC_OUT={rd(m, PH("KBC_OUT"), 1):02X} writes={[hex(v) for v in m.d1[:3]]}')


def a26(B, tag):
    def st_before_d1(m):
        i = m.log.index(('cmd', 0xD1)) if ('cmd', 0xD1) in m.log else None
        if i is None: return None
        j = max([k for k in range(i) if m.log[k][0] in ('cmd', 'data', 'lost')] or [-1])
        return sum(1 for e in m.log[j + 1:i] if e == ('rd', 'st'))
    m = kpost(B)
    m.log.clear(); r = KBC.int15(m, 0x2401)
    n = st_before_d1(m)
    check(f'A26-one [{tag}] INT 15h 2401h after POST (the kept-copy path, an idle 8042): exactly one input-buffer wait (one status read) between the last 8042 write and D1h',
          r is not None and n == 1 and m.a20, f'status reads before D1h: {n}; a20={m.a20}')
    m.log.clear(); m.ibf = 3000; m.lost.clear()
    r = KBC.int15(m, 0x2400)
    check(f'A26-busy [{tag}] the 8042 busy (IBF set for 3000 status reads) when 2400h starts: the one wait absorbs it, no byte is lost, the gate closes',
          r is not None and not m.lost and not m.a20 and ('cmd', 0xD1) in m.log, f'lost={m.lost} a20={m.a20}')
    if 'KBC_OUT' in P and tag.startswith(('pb686', 'RED')):
        m.uc.mem_write(PH('KBC_OUT'), bytes([0])); m.log.clear(); m.lost.clear()
        r = KBC.int15(m, 0x2401)
        cmds = [e[1] for e in m.log if e[0] == 'cmd']
        check(f'A26-fallback [{tag}] no copy in KBC_OUT: the window runs (ADh, D0h, AEh) and its AEh is taken before D1h is written; nothing lost, the gate opens',
              r is not None and cmds[:3] == [0xAD, 0xD0, 0xAE] and 0xD1 in cmds and not m.lost and m.a20 and KBC.window_ok(m.log), f'commands {[hex(c) for c in cmds]} lost={m.lost} a20={m.a20}')


def a27(B, tag):
    def unit(m, ibf_after):
        """kbc_rdout called directly (the run-time path: no copy in KBC_OUT), the 8042 keeps IBF set for `ibf_after` status reads once its D0h answer is read"""
        m.uc.mem_write(PH('KBC_OUT'), bytes([0]))
        if 'KBC_ST' in P: m.uc.mem_write(PH('KBC_ST'), bytes([0]))
        m.log.clear(); m.lost.clear(); m.ibf_after = ibf_after; m.ibf = 0
        m.call('kbc_rdout', max_insn=6_000_000)
        back = m.uc.reg_read(UC_X86_REG_EIP) == m.stub
        return back, m.uc.reg_read(UC_X86_REG_EFLAGS) & 1
    m = kpost(B)
    back, cf = unit(m, 10 ** 7)
    aes = [e for e in m.log if e[0] in ('cmd', 'lost') and e[-1] == 0xAE]
    check(f'A27-stuck [{tag}] D0h answered, then IBF stays set at the AEh cleanup: kbc_rdout returns (bounded) with CF SET, KBC_ST bit 0 set, the valid copy kept in KBC_OUT, no AEh pushed into the full buffer',
          back and cf == 1 and kst(m) > 0 and kst(m) & 1 and rd(m, PH('KBC_OUT'), 1) == KBC.sanitized(0x49) and not aes,
          f'returned={back} CF={cf} KBC_ST={kst(m)} KBC_OUT={rd(m, PH("KBC_OUT"), 1):02X} AEh events={aes}')
    back, cf = unit(m, 70000)
    check(f'A27-retry [{tag}] IBF busy for 70000 status reads after the answer (longer than one 65536-poll wait): the retry writes AEh into an empty buffer, the interface is on, CF clear, KBC_ST 0',
          back and cf == 0 and not m.kbd_off and ('cmd', 0xAE) in m.log and not m.lost and kst(m) in (0, -1), f'returned={back} CF={cf} off={m.kbd_off} lost={m.lost} KBC_ST={kst(m)}')
    m = kpost(B, setup=lambda m: setattr(m, 'ibf_after', 200000))
    check(f'A27-post [{tag}] the same at POST (IBF set for 200000 status reads after the D0h answer, so all three AEh waits run out): POST continues, says so on screen, keeps the copy',
          m.reached and Screen.read(m).has(b'enable command not taken after the output-port read', LOG) and kst(m) > 0 and kst(m) & 1 and rd(m, PH('KBC_OUT'), 1) == KBC.sanitized(0x49) and m.cmdbyte == 0x45,
          f'KBC_ST={kst(m)} KBC_OUT={rd(m, PH("KBC_OUT"), 1):02X} command byte at INT 19h={m.cmdbyte}')

# ============================================================================================ driver
def a25h(B, tag):
    """M15 desk-b (B-2): the A25 guard in the HIGH world: the PB686 as measured (D0h under ADh answers EDh: bits 6/7 read high; the output port is 2Dh with the interface on)"""
    a25(B, tag + ' d0hi', d0hi=True, port=0xED & 0x3F)


ITEMS = {'A3': a3, 'A24': a24, 'A6': a6, 'A5': a5, 'B5': b5, 'A25': a25, 'A25H': a25h, 'A26': a26, 'A27': a27}
REDS = {                                   # item -> [(defs, check-name prefixes that MUST fail)]
    # M18 SV-12 (D172): the M13 05h (-DM14_NO_G2) never touched the 8259s, so it now meets A3-R1b, A3-mask and A3-irq0 and fails only the drain, the 287 reset and
    # the late byte; the D69 item 2 re-init is -DM18_NO_SV12, which must fail the three PIC rows.  [Superseded 2026-10-25: -DM14_NO_G2 had to fail A3-R1b, A3-mask,
    # A3-drain, A3-287, A3-irq0, A3-late]
    'A3': [(('-DM14_NO_G2',), ('A3-drain', 'A3-287', 'A3-late')),
           (('-DM18_NO_SV12',), ('A3-R1b', 'A3-mask', 'A3-irq0')),
           (('-DM14_NO_G2', '-DBUG_REINIT_PIC_ON_05'), ('A3-R1b', 'A3-mask')),      # the old fixture: master only, an incomplete re-init
           (('-DBUG_SHUT_DRAIN_UNBOUNDED',), ('A3-bound',))],
    'A24': [(('-DM14_NO_G2',), ('A24-icw', 'A24-mask', 'A24-287', 'A24-irq0')),
            (('-DBUG_04_NO_MASKS',), ('A24-mask',))],          # the second fixture: re-init without the mask restore must fail the mask check
    # A6 (2026-10-24, M17 B1-15): since B1-15 the 91h fall-through under -DM14_NO_G2 leaves by int15_if, which hands back the caller's IF, so -DM14_NO_G2 alone
    # no longer rebuilds the M13 IF on 91h; the M13 behaviour of A6 is -DM14_NO_G2 -DM17_NO_INT15IF, which must fail A6-if0 and A6-cf.  -DM14_NO_G2 alone keeps
    # A6-cf.  -DM17_NO_INT15IF alone must fail A6-90 as rewritten (an IF = 0 caller of 90h gets IF = 1 back); GREEN below runs it with the old expectation.
    'A6': [(('-DM14_NO_G2',), ('A6-cf',)), (('-DM14_NO_G2', '-DM17_NO_INT15IF'), ('A6-if0', 'A6-cf')), (('-DBUG_A6_90_TOO',), ('A6-90',)),
           (('-DM17_NO_INT15IF',), ('A6-90',))],
    'A5': [(('-DM14_NO_G2',), ('A5-stale', 'A5-timeout')), (('-DBUG_KBC_ST_IGNORE',), ('A5-guard',))],
    'B5': [(('-DM14_NO_G2',), ('B5-off', 'B5-warm')), (('-DBUG_B5_NO45',), ('B5-45', 'B5-keywin'))],
    'A25': [(('-DM14_NO_G2',), ('A25-refuse', 'A25-noteref', 'A25-note', 'A25-fresh')),
            (('-DBUG_A25_C1H',), ('A25-guard',))],          # the literal C1h filter. D72/D82 invariant (the owner): in the synthetic low-bits-6/7 world, the C1h mask demonstrates why an over-constrained interpretation is unsafe. On the measured PB686 profile, D0h = EDh and (EDh & C1h) == C1h, so C1h does not reject the real board and therefore is not evidence for the historical premise originally attached to the RED.
    'A26': [(('-DM14_NO_G2',), ('A26-one',)), (('-DBUG_A26_NOWAIT',), ('A26-busy',))],
    'A27': [(('-DM14_NO_G2',), ('A27-stuck', 'A27-retry', 'A27-post'))],
}
# M15 desk-b (B-2): the SAME RED in the HIGH world must be ACCEPTED (not caught): on the PB686 the literal C1h filter passes the real answer (EDh AND C1h = C1h).  Recorded, not a defect of the
# test: BUG_A25_C1H stays the RED in the low world (D72); this row documents what the PB686 profile does to it.  Nothing here changes the default.
ACCEPTED = {'A25H': [(('-DBUG_A25_C1H',), ('A25-guard',))]}
# 2026-10-24 (M17 B1-15): a switched build on which every check of the item must PASS, run with the item's keyword arguments.  -DM17_NO_INT15IF restores the M16
# INT 15h exits, so A6-90's superseded expectation (IF = 1 on return from 90h) is asserted there, on both boards.
GREEN = {'A6': [(('-DM17_NO_INT15IF',), {'m16_if': True})]}
BOARDS = {'A3': ('pb686', '86box-neat'), 'A24': ('pb686', '86box-neat'), 'A6': ('pb686', '86box-neat'), 'A5': ('pb686', '86box-neat'), 'B5': ('pb686', '86box-neat'), 'A25': ('pb686',), 'A25H': ('pb686',), 'A26': ('pb686', '86box-neat'), 'A27': ('pb686',)}

if __name__ == '__main__':
    want = [a for a in sys.argv[1:] if not a.startswith('-')] or list(ITEMS)
    cache = {}
    def B(defs, board):
        k = (defs, board)
        if k not in cache: cache[k] = build(defs, board=board)
        return cache[k]
    MON = {'B5': ('-DATLAS_MONITOR',)}      # 0.96: B5 looks at the monitor window too; that window is a build option
    for it in want:
        for bd in BOARDS[it]:
            ITEMS[it](B(MON.get(it, ()), bd), bd)
    for it in want:
        for defs, kw in GREEN.get(it, []):
            for bd in BOARDS[it]:
                ITEMS[it](B(MON.get(it, ()) + defs, bd), bd + ' GREEN ' + ' '.join(d[2:] for d in defs), **kw)
    good_fails = tally['FAIL']
    missed = []
    for it in want:
        for defs, names in REDS.get(it, []):
            RES.clear()
            ITEMS[it](B(MON.get(it, ()) + defs, 'pb686'), 'RED ' + ' '.join(d[2:] for d in defs))
            for n in names:
                hit = [k for k, v in RES.items() if k.startswith(n + ' ') and not v]
                print(('PASS RED' if hit else 'FAIL RED'), ' '.join(defs), ('caught by ' if hit else 'NOT CAUGHT by ') + n)
                if not hit: missed.append(' '.join(defs) + ':' + n)
    for it in want:
        for defs, names in ACCEPTED.get(it, []):
            RES.clear()
            ITEMS[it](B(MON.get(it, ()) + defs, 'pb686'), 'ACCEPT ' + ' '.join(d[2:] for d in defs))
            for n in names:
                hit = [k for k, v in RES.items() if k.startswith(n + ' ') and v]
                print(('PASS ACCEPTED' if hit else 'FAIL ACCEPTED'), ' '.join(defs), ('accepted on the PB686 profile by ' if hit else 'unexpectedly CAUGHT by ') + n)
                if not hit: missed.append('ACCEPTED ' + ' '.join(defs) + ':' + n)
    print(f"RESULT good builds {good_fails} FAIL; {tally['PASS']} PASS and {tally['FAIL']} FAIL check lines (good + RED builds); REDs missed: {missed or 'none'}")
    sys.exit(1 if good_fails or missed else 0)
