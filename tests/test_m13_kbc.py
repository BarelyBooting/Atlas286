# SPDX-License-Identifier: MIT
"""M13 RD3 under Unicorn (evidence U): the PB686 8042 output port (A20, CPU speed, reset line) read ONCE at POST in a controlled window; constants written thereafter.
Usage: python tests/test_m13_kbc.py      (pb686 only: ATLAS_KBC_RMW; then the RED builds; `PASS RED ...` = the broken build failed the named checks)

THE DEFECT (M12 quality gate, chunk 3 S1 / package RD3; ruling D67 item 3): kbc_a20 read the output port with D0h at EVERY call and wrote back what it read with only bit 1
changed. A keyboard byte still on the wire when D0h was taken (a keystroke, a typematic repeat, an LED ACK) arrived first and was written to the output port: an even byte
(bit 0 clear) resets the CPU, an odd one changes the speed line (bit 2) or the keyboard lines (bits 6/7). The drain before D0h (and the one in cpu_reset) threw a real key
away; a dropped break code leaves Shift/Ctrl/Alt stuck.
THE FIX (the Phoenix design named in D67(3), our own code): POST reads the output port ONCE (kbc_rdout: ADh keyboard interface off, the output buffer drained for a bounded
time, D0h, the answer, AEh on again) and keeps it in the private block (KBC_OUT, bits 0/6/7 forced set, bit 1 clear), carried across base_init/priv_create; kbc_a20 writes
(KBC_OUT & ~2) | want with no D0h and reads nothing; cpu_reset (the INT 15h 87h return) reads nothing from the 8042; the POST / Setup reset path (cpu_reset_post) still drains.

THE MODEL (KM below): an 8042 with an output buffer queue, an output port register, the keyboard interface switch (ADh / AEh), and a keyboard whose bytes can be
  * `race`: on the wire when a D0h is taken: the byte completes first and sits in the output buffer AHEAD of the D0h answer (the RD3 race);
  * `inflight`: on the wire when ADh is taken: it lands in the output buffer just after (a reception the 8042 cannot abort);
  * `waiting`: already in the output buffer (IRQ 1 pending) when the BIOS routine starts.
While the interface is off the output port reads with bits 6/7 low (keyboard clock held). A D1h data byte with bit 0 clear is a CPU reset (the reset line). Not a real
8042: no timing, no firmware ordering; the D8742's real behaviour is NOT MEASURED. Expectations derive from the model and the image's symbols; none is typed.

checks and the RED switch(es) that must make them FAIL:
  K1 cold POST: exactly ONE D0h, issued with the keyboard interface off (ADh before it, AEh after it, nothing but status/drain reads between), keyboard on at the end   BUG_KBC_RMW_RUNTIME, BUG_KBC_NOCARRY
  K2 a keyboard byte in flight when ADh is taken (bit 2 opposite to the port's): it is drained, never taken as the port: KBC_OUT = the port (bits 0/6/7 set, 1 clear)
     and every output-port write keeps the port's speed bit                                                                                                         BUG_KBC_NODRAIN
  K3 after POST, INT 15h 2401h with an EVEN keyboard byte on the wire: no CPU reset, every output-port write has bit 0 set, the gate opens                         BUG_KBC_RMW_RUNTIME
  K4 after POST, a waiting break code (AAh, Left Shift released) and INT 15h 2401h then 2400h: the byte is still in the output buffer for INT 09h afterwards        BUG_KBC_RMW_RUNTIME
  K5 after POST, a waiting byte and INT 15h 87h (block move, CPU reset return): the move is done, the byte is still in the output buffer afterwards                 BUG_KBC_RMW_RUNTIME
  K6 POST's A20 test (16 cycles) passes; every output-port write keeps the port's speed bit, with the bit at 0 and at 1, and has bits 0, 6, 7 set                    (no RED: test_m5 K1/K2 drive the speed bit red)
  K7 a warm POST (Ctrl-Alt-Del path: 40:72 = 1234h, system flag set) reads the port once again, in the same window                                                 (no RED)
  K8 an 8042 that never answers D0h: POST completes, the A20 test reports the timeout, NO output-port write is ever made (nothing is guessed)                       (no RED: unchanged behaviour)
"""
import sys, collections
sys.path.insert(0, 'tests')
from harness import *
from memmodel import B1M, cmos_b1
from priv import P, PH

tally = collections.Counter()
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', msg)
def rd(m, a, n=2): return int.from_bytes(m.mem(a, n), 'little')

class KM(B1M):
    """B1M (A20 by aliasing, poisoned RAM) + the 8042 model of the module docstring"""
    def __init__(s, img, syms, cmos, port=0x49, answer_d0=True, d0hi=False, **k):
        s.d0hi = d0hi          # M15 desk-b (additive, B-2): False (DEFAULT, unchanged) = bits 6/7 read LOW under ADh; True = they read HIGH (the PB686 as measured: ED)
        s.q, s.port, s.kbd_off, s.expect, s.sysflag = [], port, False, None, False
        s.race, s.inflight, s.d1, s.log, s.bios_reads = [], [], [], [], []
        s.answer_d0, s.d1_resets, s.last60 = answer_d0, 0, 0
        super().__init__(img, syms, cmos, poison=False, **k)
    def port_read(s):
        if s.kbd_off: return (s.port & 0x3F) | (0xC0 if s.d0hi else 0)
        return s.port
    def _in(s, uc, port, size, ud):
        if port == 0x64:
            return (1 if s.q else 0) | (4 if s.sysflag else 0)
        if port == 0x60:
            if s.q: s.last60 = s.q.pop(0)
            s.log.append(('rd', s.last60))
            if uc.reg_read(UC_X86_REG_CS) == 0xF000: s.bios_reads.append(s.last60)
            return s.last60
        return super()._in(uc, port, size, ud)
    def _out(s, uc, port, size, val, ud):
        val &= 255
        if port == 0x64:
            s.log.append(('cmd', val)); s.expect = None
            if val == 0xAA: s.q.append(0x55)
            elif val == 0x60: s.expect = 'cmd'
            elif val == 0xAD:
                s.kbd_off = True; s.q.extend(s.inflight); s.inflight = []
            elif val == 0xAE: s.kbd_off = False
            elif val == 0xD0:
                if s.race and not s.kbd_off: s.q.append(s.race.pop(0))
                if s.answer_d0: s.q.append(s.port_read())
            elif val == 0xD1: s.expect = 'out'
            elif val == 0xFE: s.reset_req = True; uc.emu_stop()
            return
        if port == 0x60:
            s.log.append(('data', val))
            if s.expect == 'cmd': s.sysflag = bool(val & 4)
            elif s.expect == 'out':
                s.d1.append(val); s.port = val; s.a20 = bool(val & 2)
                if not val & 1: s.d1_resets += 1; s.reset_req = True; uc.emu_stop()
            elif s.kbd_ack:                                    # the keyboard: EDh / F3h and their data bytes are ACKed
                s.q.append(0xFA)
            s.expect = None
            return
        super()._out(uc, port, size, val, ud)

def mk(B, port=0x49, answer_d0=True, ram_kb=2048, saved_speed=None):
    img, syms = B
    c = cmos_b1(False)
    if saved_speed is not None: c[0x34] = saved_speed       # M15 A1 (D77): POST applies the saved speed (CMOS 34h bit 0) to the port; K6 gives it the port's own bit, as on a real PB686 where they agree
    m = KM(img, syms, c, port=port, answer_d0=answer_d0, ram_kb=ram_kb)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    m.add_card(0x3D4)
    m.syms = syms
    return m

def post(m, max_insn=150_000_000):
    fin = 0xF0000 + m.syms['int19']
    cs, ip = m.boot(fin, max_insn=max_insn, max_resets=40)
    m.reached = (cs << 4) + ip == fin
    return m

def window_ok(log):
    """every D0h has ADh as the last command before it, AEh as the next command after it, and only reads in between"""
    ok = True
    for i, e in enumerate(log):
        if e == ('cmd', 0xD0):
            before = [x for x in log[:i] if x[0] != 'rd']
            after = [x for x in log[i + 1:] if x[0] != 'rd']
            ok &= bool(before) and before[-1] == ('cmd', 0xAD) and bool(after) and after[0] == ('cmd', 0xAE)
    return ok

def sanitized(p): return (p | 0xC1) & 0xFD

def int15(m, ax, **kw):
    m.reset_req = False
    try:
        r = m.int(0x15, ax=ax, max_insn=3_000_000, **kw)
    except UcError as e:
        print('ERR', e); r = None
    return r

def go87(m, ret=0x5200):
    """INT 15h 87h, 16 words from 2 0000h to 11 0000h, following the CPU reset of the return (as test_m9b go87)"""
    TB = 0x9000
    def desc(limit, base, acc): return limit.to_bytes(2, 'little') + (base & 0xFFFF).to_bytes(2, 'little') + bytes([(base >> 16) & 255, acc, 0, 0])
    t = bytes(16) + desc(31, 0x20000, 0x93) + desc(31, 0x110000, 0x93) + bytes(16)
    m.uc.mem_write(TB, t + bytes(0x30 - len(t)))
    m.uc.mem_write(0x20000, bytes(range(32))); m.uc.mem_write(0x110000, bytes(32))
    m.uc.mem_write(ret, b'\xF4')
    uc = m.uc
    for r, v in ((UC_X86_REG_AX, 0x8700), (UC_X86_REG_CX, 16), (UC_X86_REG_ES, 0), (UC_X86_REG_SI, TB), (UC_X86_REG_DS, 0x40), (UC_X86_REG_SS, 0x30), (UC_X86_REG_SP, 0xFA), (UC_X86_REG_CS, 0xF000)):
        uc.reg_write(r, v)
    uc.mem_write(0x3FA, ret.to_bytes(2, 'little') + (0).to_bytes(2, 'little') + (2).to_bytes(2, 'little'))
    uc.reg_write(UC_X86_REG_EFLAGS, 2)
    pc = 0xF0000 + rd(m, 0x15 * 4)
    n = 0
    while n < 4:
        m.reset_req = False
        uc.emu_start(pc, ret, 0, 4_000_000)
        if m.reset_req: m.reset(); pc = 0xFFFF0; n += 1; continue
        break
    return uc.reg_read(UC_X86_REG_EIP) == ret and uc.reg_read(UC_X86_REG_CS) == 0

def run_checks(B, tag, only=None):
    res = {}
    def ck(name, ok, msg):
        res[name] = bool(ok)
        check(f'{name} [{tag}] ' + DESC[name], ok, msg)
    want = lambda n: only is None or n in only
    m = post(mk(B, port=0x49))
    d0 = [e for e in m.log if e == ('cmd', 0xD0)]
    if want('K1'):
        ck('K1', m.reached and len(d0) == 1 and window_ok(m.log) and [e for e in m.log if e in (('cmd', 0xAD), ('cmd', 0xAE))][-1:] == [('cmd', 0xAE)] and not m.kbd_off,
           f'reached={m.reached} D0h x{len(d0)} window={window_ok(m.log)} keyboard off at the end={m.kbd_off}')
    if want('K6'):
        res6 = []
        for p in (0x49, 0x4D):
            mm = m if p == 0x49 else post(mk(B, port=p, saved_speed=p >> 2 & 1))
            res6.append((p, mm.reached, rd(mm, PH('A20_RES'), 1), len(mm.d1), all((v & 4) == (p & 4) and v & 0xC1 == 0xC1 for v in mm.d1)))
        ck('K6', all(r and a == 0 and n >= 32 and keep for p, r, a, n, keep in res6), f'(port, reached, A20 result, output-port writes, all keep bit 2 and set 0/6/7): {res6}')
    if want('K3') or want('K4') or want('K5'):
        mm = post(mk(B, port=0x49))
        n0 = len(mm.d1); mm.race = [0x1C]                      # Enter make code: even, so as an output-port value it would pull the reset line
        r = int15(mm, 0x2401)
        w = mm.d1[n0:]
        if want('K3'):
            ck('K3', r is not None and mm.d1_resets == 0 and not mm.reset_req and w and all(v & 1 for v in w) and mm.a20 and r['ax'] >> 8 == 0,
               f'resets by the output port={mm.d1_resets} writes={[hex(v) for v in w]} a20={mm.a20} ax={r["ax"] if r else None}')
        mm = post(mk(B, port=0x49))
        mm.q = [0xAA]; mm.bios_reads.clear()                  # a Left Shift release waiting for INT 09h
        r1 = int15(mm, 0x2401); r2 = int15(mm, 0x2400)
        if want('K4'):
            ck('K4', r1 is not None and r2 is not None and mm.q == [0xAA] and not mm.bios_reads and not mm.a20,
               f'output buffer after the calls {[hex(v) for v in mm.q]} bytes the BIOS read {[hex(v) for v in mm.bios_reads]} a20={mm.a20}')
        mm = post(mk(B, port=0x49))
        mm.q = [0xAA]; mm.bios_reads.clear()
        ok = go87(mm)
        if want('K5'):
            ck('K5', ok and mm.mem(0x110000, 32) == bytes(range(32)) and mm.q == [0xAA] and not mm.bios_reads,
               f'returned={ok} moved={mm.mem(0x110000, 32) == bytes(range(32))} output buffer {[hex(v) for v in mm.q]} bytes the BIOS read {[hex(v) for v in mm.bios_reads]}')
    if want('K2'):
        m2 = mk(B, port=0x49)
        m2.inflight = [0x1D]                                  # bit 2 SET, the port's bit 2 clear: taken as the port it would change the speed line
        # M14 (A25, 2026-10-11): 1Dh (Left Ctrl make), not 1Ch. A25 refuses an answer with bit 0 clear, so an even in-flight byte (1Ch) is now refused even
        # WITHOUT the drain and the next window reads the port: BUG_KBC_NODRAIN went uncaught (measured). An odd byte passes that filter, as half of all
        # scan codes do, so only the drain keeps it from being taken as the port: K2 proves the drain again.
        post(m2)
        sh = rd(m2, PH('KBC_OUT'), 1)
        ck('K2', m2.reached and sh == sanitized(0x49) and m2.d1 and all(not v & 4 for v in m2.d1) and 0x1D in m2.bios_reads,
           f'KBC_OUT={sh:02X} want {sanitized(0x49):02X}; writes {[hex(v) for v in m2.d1[:4]]}...; drained {[hex(v) for v in m2.bios_reads[:6]]}')
    if want('K7'):
        m.uc.mem_write(0x472, (0x1234).to_bytes(2, 'little')); m.sysflag = True; m.log.clear()
        post(m)
        d0 = [e for e in m.log if e == ('cmd', 0xD0)]
        ck('K7', m.reached and len(d0) == 1 and window_ok(m.log) and rd(m, PH('KBC_OUT'), 1) == sanitized(0x49),
           f'reached={m.reached} D0h x{len(d0)} window={window_ok(m.log)} KBC_OUT={rd(m, PH("KBC_OUT"), 1):02X}')
    if want('K8'):
        m3 = post(mk(B, port=0x49, answer_d0=False), max_insn=400_000_000)
        ck('K8', m3.reached and rd(m3, PH('A20_RES'), 1) == 3 and not m3.d1,
           f'reached={m3.reached} A20 result={rd(m3, PH("A20_RES"), 1)} output-port writes={[hex(v) for v in m3.d1]}')
    return res

DESC = {
    'K1': 'cold POST: exactly one D0h, with the keyboard interface off (ADh before, AEh after, only reads between); keyboard on at the end',
    'K2': 'a keyboard byte in flight when ADh is taken is drained, never taken as the port: KBC_OUT = the port (bits 0/6/7 set, 1 clear); every write keeps the speed bit',
    'K3': 'after POST, INT 15h 2401h with an even keyboard byte on the wire: no CPU reset, every output-port write has bit 0 set, the gate opens',
    'K4': 'after POST, a waiting break code (AAh) and INT 15h 2401h, 2400h: the byte is still in the output buffer for INT 09h, the BIOS read nothing',
    'K5': 'after POST, a waiting byte and INT 15h 87h: the block move is done, the byte is still in the output buffer, the BIOS read nothing',
    'K6': 'POST A20 test (16 cycles) passes; every output-port write keeps the port speed bit (port 49h and 4Dh) and has bits 0, 6 and 7 set',
    'K7': 'a warm POST (40:72 = 1234h, system flag set) reads the port once again, in the same window',
    'K8': 'an 8042 that never answers D0h: POST completes, the A20 test reports the timeout (3), no output-port write is made',
}

if __name__ == '__main__':
    B = build((), board='pb686')
    run_checks(B, 'pb686')
    good_fails = tally['FAIL']
    missed = []
    for d, names in (('-DBUG_KBC_RMW_RUNTIME', ('K1', 'K3', 'K4', 'K5')), ('-DBUG_KBC_NOCARRY', ('K1',)), ('-DBUG_KBC_NODRAIN', ('K2',))):
        r = run_checks(build((d,), board='pb686'), 'RED ' + d[2:], only=names)
        for n in names:
            c = not r.get(n, True)
            print('PASS RED' if c else 'FAIL RED', d, ('caught by ' if c else 'NOT CAUGHT by ') + n)
            if not c: missed.append(d + ':' + n)
    print(f"RESULT good build {good_fails} FAIL; {tally['PASS']} PASS and {tally['FAIL']} FAIL check lines (good + RED builds), plus one PASS RED line per caught switch; REDs missed: {missed or 'none'}")
    sys.exit(1 if good_fails or missed else 0)
