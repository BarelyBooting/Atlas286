# SPDX-License-Identifier: MIT
"""M17 B1-11b (D150, 2026-10-24): the INT 15h AH=86h wait (src/core/at.asm wt86) sleeps in HLT only when the caller entered with IF = 1 AND IRQ0 is unmasked
in the master PIC, so the A23 tick bound (M14: ceil(request / 54,925 us) + 3 BDA ticks, then RTC_BND bit 0) can always end it.  Otherwise it spins: the same
deadline, counted in ticks, where a tick is the BDA tick moving or 65,536 passes of the spin with the tick unmoved; the bound sets the same bit.  It never
HLTs for a caller that entered with IF = 0.  B1-12 (RTC-3) stays: IF on return equals IF on entry.
    python tests/test_m17_wt86.py [pb686|86box-neat|both]
Evidence label U: the Unicorn model of tests/test_m15_rtccln.py (CPU, RAM, an MC146818-class RTC, two 8259s; virtual time, 1 us per instruction; a HLT with
IF = 1 sleeps to the next deliverable event, a HLT with nothing that can wake it is a hang).  NOT 86Box, NOT iron.

THE DEFECT (docs/M17-B1-11-LOOP-INVENTORY.md row 51, UNBOUNDED): the wait is a HLT.  With IRQ0 masked (or dead) and IRQ8 dead nothing wakes it, and the
tick bound never runs because the tick never moves.

HOW A HANG IS SEEN: an instruction budget (BUDGET, below) and the model's own hang (a HLT nothing can wake).  While no interrupt source can fire at all (IRQ0
masked, IRQ8 dead), the runner here executes natively in chunks of CHUNK instructions (the result is the same: nothing could have interrupted it; the
chunk is counted in full against the budget and does not move virtual time, so the "us" of W5 and W6 is not their length), with a code
hook on every HLT and the LOOP of wt86 (found by disassembling the routine in the image), so a HLT is still seen and the spin's passes are counted exactly;
a chunk starts only inside wt86 and stops at rtc_arm and rtc_off (they change what can fire); the runner steps through those.

Rows, request REQ us, so the deadline is N = ceil(REQ / 54,925) + 3 ticks (the A23 formula, at.asm); each on pb686 and 86box-neat:
  W1 control  IF=1, IRQ0 live,   IRQ8 live: ends on IRQ8 (bound bit 0), CF 0, through HLT (at least one, every one with IF = 1), IF 1 on return
  W2 control  IF=1, IRQ0 live,   IRQ8 dead: ends on the tick bound (bit 1) through HLT, after N-1 to N+1 ticks of virtual time
  W3          IF=0, IRQ0 live,   IRQ8 live: ends on IRQ8 (bit 0), CF 0, no HLT in wt86, IF 0 on return
  W4          IF=0, IRQ0 live,   IRQ8 dead: ends on the tick bound (bit 1) after N-1 to N+1 ticks (the same deadline), no HLT, IF 0 on return
  W5          IF=1, IRQ0 masked, IRQ8 dead: returns within BUDGET instructions, bit 1, no HLT, exactly N x 65,536 spin passes, PIC/RTC state as found
  W6          IF=0, IRQ0 masked, IRQ8 dead: the same as W5, IF 0 on return
  W7          IF=1, IRQ0 masked, IRQ8 live: ends on IRQ8 (bit 0), CF 0, no HLT (IRQ0 could not end one), state as found
REDs (pb686 and 86box-neat; each must FAIL the rows named, and the controls W1, W2 must still PASS unless named):
  -DM17_NO_WT86HLT        the M16 wait (HLT for every caller): W3-W7
  -DBUG_M17_WT86_NOMASK   the IRQ0 mask is not looked at: W5, W7
  -DBUG_M17_WT86_SPIN     every caller spins: W1, W2 (the HLT path is still used where the ruling allows it)
Before the fix (5591a56) W3-W7 FAIL on both boards: that is the RED.  A build that cannot be built or POSTed is COULD-NOT-RUN, never PASS.
Exit 1 on any FAIL or RED not caught, 2 on could-not-run."""
import sys, collections
sys.path.insert(0, 'tests')
import test_m15_rtccln as T                       # the model and the call helpers (its main block is guarded)
from test_m15_rtccln import posted, setup, state, sname, RET, SS_, SP_, RTC_FLG, rd, R
from harness import *
from capstone import Cs, CS_ARCH_X86, CS_MODE_16

BOARDS = ('pb686', '86box-neat')
boards = [a for a in sys.argv[1:] if a in BOARDS] or list(BOARDS)
REQ = 3000                                       # us (a short wait: the bound is N = 4 ticks)
TICK = 54925
N = -(-REQ // TICK) + 3
PASSES = 65536                                   # spin passes that stand for one tick (CX from 0 through LOOP), at.asm wt86
BUDGET = 8_000_000                               # instructions: about 3x the N x 65,536 passes of about 10 instructions the fixed spin needs
CHUNK = 200_000
tally = collections.Counter()
RED_RUN = [False]


def wt86_range(m):
    """(start, end, [HLT addresses], [LOOP addresses]) of wt86 in the image: up to the next symbol that is not one of its own local labels"""
    s = m.syms
    a = s['wt86']
    e = min(v for k, v in s.items() if v > a and not k.startswith('wt86.'))
    hl, lp = [], []
    for ins in Cs(CS_ARCH_X86, CS_MODE_16).disasm(bytes(m.img[a:e]), a):
        if ins.mnemonic == 'hlt': hl.append(ins.address)
        if ins.mnemonic == 'loop': lp.append(ins.address)
    if not hl:
        print('COULD-NOT-RUN wt86 has no HLT in the image (range %04X-%04X)' % (a, e)); sys.exit(2)
    return a, e, hl, lp


def arm(m):
    """hooks once per machine: HLT seen in native chunks, spin passes counted"""
    if getattr(m, 'w86', None):
        return
    a, e, hl, lp = wt86_range(m)
    m.w86 = (0xF0000 + a, 0xF0000 + e)
    m.passes, m.nat_hlt, m.native, m.nat_stop = 0, None, False, False
    def h_hlt(uc, ad, sz, ud):
        if m.native: m.nat_hlt = bool(uc.reg_read(UC_X86_REG_EFLAGS) & 0x200); uc.emu_stop()
    def h_rtc(uc, ad, sz, ud):                  # rtc_arm / rtc_off change what can fire: back to stepping (one step first, so the stop is not met again)
        if m.native: m.nat_stop = True; uc.emu_stop()
    for name in ('rtc_arm', 'rtc_off'):
        x = 0xF0000 + m.syms[name]
        m.uc.hook_add(UC_HOOK_CODE, h_rtc, None, x, x)
    def h_ret(uc, ad, sz, ud):                  # emu_start's `until` is not reliable once the block at RET is cached: the return is seen by this hook as well
        if m.native: m.ret_hit = True; uc.emu_stop()
    m.ret_hit = False
    m.uc.hook_add(UC_HOOK_CODE, h_ret, None, RET, RET)
    def h_loop(uc, ad, sz, ud):
        m.passes += 1
    for x in hl:
        m.uc.hook_add(UC_HOOK_CODE, h_hlt, None, 0xF0000 + x, 0xF0000 + x)
    for x in lp:
        m.uc.hook_add(UC_HOOK_CODE, h_loop, None, 0xF0000 + x, 0xF0000 + x)


def run(m, max_us):
    """RT.run (tests/test_m15_rtccln.py) to RET, plus: HLTs inside wt86 recorded with their IF; native chunks while nothing can fire. -> (back, steps)"""
    uc, t_end, n = m.uc, m.t + max_us, 0
    m.hang, m.hlts = False, []
    while n < BUDGET and m.t < t_end:
        m.tick()
        cs, ip = R(m, UC_X86_REG_CS), R(m, UC_X86_REG_EIP) & 0xFFFF
        pc = (cs << 4) + ip
        if pc == RET: return True, n
        fl = R(m, UC_X86_REG_EFLAGS)
        if fl & 0x200 and not m.shadow:
            v = m.pending()
            if v is not None: m.deliver(v); continue
        op = m.mem(pc, 1)[0]
        if op == 0xF4:
            if m.w86[0] <= pc < m.w86[1]: m.hlts.append(bool(fl & 0x200))
            if not fl & 0x200: m.hang = True; return False, n
            uc.reg_write(UC_X86_REG_EIP, ip + 1)
            if m.pending() is None:
                nx = m.next_event()
                if nx is None: m.hang = True; return False, n
                m.t = max(m.t, nx)
            m.shadow = False
            continue
        if m.w86[0] <= pc < m.w86[1] and m.next_event() is None and m.pending() is None and not m.nat_stop:
            k = min(CHUNK, BUDGET - n)              # nothing can interrupt: run natively (stops at RET, at a wt86 HLT, at rtc_arm / rtc_off, or after k)
            m.nat_hlt, m.native, m.ret_hit = None, True, False
            uc.emu_start(pc, RET, 0, k)
            m.native = False
            n += k; m.shadow = False                # k is an upper bound on what ran (conservative for the budget); virtual time does not move (nothing can fire)
            if m.ret_hit: return True, n
            if m.nat_hlt is not None:
                m.hlts.append(m.nat_hlt); m.hang = True; return False, n   # a HLT with nothing that can wake it
            continue
        m.nat_stop = False
        uc.emu_start(pc, 1, 0, 1)
        m.shadow = op == 0xFB
        m.t += 1.0; n += 1
    return False, n


def call86(m, caller_if):
    uc = m.uc
    for r, v in ((UC_X86_REG_AX, 0x8600), (UC_X86_REG_BX, 0), (UC_X86_REG_CX, REQ >> 16), (UC_X86_REG_DX, REQ & 0xFFFF), (UC_X86_REG_ES, 0), (UC_X86_REG_DS, 0),
                 (UC_X86_REG_SS, SS_), (UC_X86_REG_SP, SP_ - 6), (UC_X86_REG_SI, 0), (UC_X86_REG_DI, 0), (UC_X86_REG_BP, 0)):
        uc.reg_write(r, v)
    uc.mem_write((SS_ << 4) + SP_ - 6, RET.to_bytes(2, 'little') + (0).to_bytes(2, 'little') + (0x0202 if caller_if else 0x0002).to_bytes(2, 'little'))
    uc.reg_write(UC_X86_REG_EFLAGS, 0x0002)
    uc.reg_write(UC_X86_REG_CS, rd(m, 0x15 * 4 + 2)); uc.reg_write(UC_X86_REG_EIP, rd(m, 0x15 * 4))
    m.shadow, m.passes = False, 0
    t0 = m.t
    back, steps = run(m, 3_000_000)
    fl, ax = R(m, UC_X86_REG_EFLAGS), R(m, UC_X86_REG_AX)
    return dict(back=back, hang=m.hang, steps=steps, cf=fl & 1, ah=ax >> 8 & 255, us=m.t - t0, iff=bool(fl & 0x200), hlts=list(m.hlts), passes=m.passes,
                cx=R(m, UC_X86_REG_CX), dx=R(m, UC_X86_REG_DX))


def case(m, caller_if, irq0, irq8):
    M0 = m.base[2]
    st = setup(m, mm=(M0 & 0xFE) if irq0 else (M0 | 0x01))
    arm(m)
    m.irq8_works = irq8
    r = call86(m, caller_if)
    m.irq8_works = True
    r['bnd'] = m.mem(T.PH('RTC_BND'), 1)[0] & 1
    r['asfound'] = state(m) == st and m.mem(RTC_FLG, 1)[0] == 0
    r['st'] = (sname(st), sname(state(m)))
    return r


def msg(r):
    return ('back %s hang %s, %d steps, %.0f us (%.2f ticks), CF %d AH %02X, IF out %d, bound bit %d, HLTs in wt86 %d (IF %s), spin passes %d, CX:DX %04X:%04X, state %s'
            % (r['back'], r['hang'], r['steps'], r['us'], r['us'] / TICK, r['cf'], r['ah'], r['iff'], r['bnd'], len(r['hlts']), sorted(set(r['hlts'])), r['passes'],
               r['cx'], r['dx'], 'as found' if r['asfound'] else '%s -> %s' % r['st']))


def ok_common(r, caller_if):
    return r['back'] and r['cf'] == 0 and r['ah'] == 0 and r['iff'] == caller_if and (r['cx'], r['dx']) == (REQ >> 16, REQ & 0xFFFF)


ROWS = (
    ('W1', 'control: IF=1, IRQ0 live, IRQ8 live: ends on IRQ8 through HLT', 1, 1, 1,
     lambda r: ok_common(r, 1) and r['bnd'] == 0 and r['hlts'] and all(r['hlts'])),
    ('W2', 'control: IF=1, IRQ0 live, IRQ8 dead: the A23 tick bound ends it through HLT', 1, 1, 0,
     lambda r: ok_common(r, 1) and r['bnd'] == 1 and r['hlts'] and all(r['hlts']) and (N - 1) * TICK <= r['us'] <= (N + 1) * TICK),
    ('W3', 'IF=0, IRQ0 live, IRQ8 live: ends on IRQ8, no HLT', 0, 1, 1,
     lambda r: ok_common(r, 0) and r['bnd'] == 0 and not r['hlts']),
    ('W4', 'IF=0, IRQ0 live, IRQ8 dead: the tick bound, same deadline, no HLT', 0, 1, 0,
     lambda r: ok_common(r, 0) and r['bnd'] == 1 and not r['hlts'] and (N - 1) * TICK <= r['us'] <= (N + 1) * TICK),
    ('W5', 'IF=1, IRQ0 masked, IRQ8 dead: returns within the budget, bound bit, no HLT, N x 65,536 passes', 1, 0, 0,
     lambda r: ok_common(r, 1) and r['bnd'] == 1 and not r['hlts'] and r['passes'] == N * PASSES and r['asfound']),
    ('W6', 'IF=0, IRQ0 masked, IRQ8 dead: returns within the budget, bound bit, no HLT, N x 65,536 passes', 0, 0, 0,
     lambda r: ok_common(r, 0) and r['bnd'] == 1 and not r['hlts'] and r['passes'] == N * PASSES and r['asfound']),
    ('W7', 'IF=1, IRQ0 masked, IRQ8 live: ends on IRQ8, no HLT', 1, 0, 1,
     lambda r: ok_common(r, 1) and r['bnd'] == 0 and not r['hlts'] and r['asfound']),
)


def judge(board, defs, tag):
    m = posted(board, defs)
    if m is None:
        return None
    m.img = bytes(m.uc.mem_read(0xF0000, 0x10000))
    out = {}
    for rid, name, f, i0, i8, ok in ROWS:
        r = case(m, f, i0, i8)
        good = bool(ok(r))
        out[rid] = good
        if RED_RUN[0]:
            print('     INFO %s %s %s: %s | %s' % (tag, rid, 'held' if good else 'failed', name, msg(r)))
        else:
            tally['PASS' if good else 'FAIL'] += 1
            print('PASS' if good else 'FAIL', tag, rid, name, '|', msg(r))
    return out


REDS = (('M17_NO_WT86HLT', ('W3', 'W4', 'W5', 'W6', 'W7')), ('BUG_M17_WT86_NOMASK', ('W5', 'W7')), ('BUG_M17_WT86_SPIN', ('W1', 'W2')))

if __name__ == '__main__':
    print('     request %d us: deadline N = %d ticks; budget %d instructions' % (REQ, N, BUDGET))
    cnr = 0
    missed = []
    for board in boards:
        if judge(board, (), board + ' FULL') is None:
            print('COULD-NOT-RUN', board, 'FULL'); cnr += 1
    for sw, need in REDS:
        for board in boards:
            RED_RUN[0] = True
            res = judge(board, ('-D' + sw,), board + ' -D' + sw)
            RED_RUN[0] = False
            if res is None:
                print('COULD-NOT-RUN', board, sw); cnr += 1; continue
            failed = sorted(k for k, v in res.items() if not v)
            c = all(not res[k] for k in need)
            print('PASS RED' if c else 'FAIL RED', board, '-D' + sw, ('caught by ' if c else 'NOT CAUGHT by ') + ','.join(need), '| failed:', ','.join(failed) or 'nothing')
            if not c: missed.append(board + ' ' + sw)
    print('RESULT test_m17_wt86: %d PASS, %d FAIL; REDs missed: %s; could-not-run %d' % (tally['PASS'], tally['FAIL'], missed or 'none', cnr))
    T.build((), board='pb686')                                          # leave the FULL pb686 test image last (vbuild convention)
    sys.exit(2 if cnr else (1 if tally['FAIL'] or missed else 0))
