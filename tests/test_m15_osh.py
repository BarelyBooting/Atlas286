# SPDX-License-Identifier: MIT
"""M15 OSH: INT 15h AH=90h ("device busy") / AH=91h ("interrupt complete") on the caller side (switch M15_NO_OSH; M15Q-12 YES, D79 class D; contract
docs/M15-GROUP-CONTRACTS-2026-10-13.md section 15, records branch; prior art kb/bios-anatomy/prior-art-osh.md). Unicorn (evidence U), NOT 86Box, NOT iron.

Usage: python tests/test_m15_osh.py [pb686|86box-neat|both] [R1 ... R10]     (default: both boards, every row)

THE CONTRACT (own words there): before each BIOS wait a person can notice Atlas announces "device busy" (INT 15h AH = 90h, AL = device type) and at the matching
completion point "interrupt complete" (AH = 91h): the keyboard wait of INT 16h AH = 00h/10h (device 02h) paired with IRQ 1 (int09), and the diskette IRQ 6 wait
(fd_wait, device 01h) paired with IRQ 6 (int0e). Atlas's own INT 15h 90h/91h answers stay; Atlas does not change its wait on what the hook returns (M15).
THE DESK PROOF (acceptance a-d): a synthetic INT 15h interceptor, installed in RAM at 0:7200 after POST, records every call and chains to Atlas's handler; for
90h/91h it then CLOBBERS what INT 15h may clobber (AX, and CF PF AF ZF SF OF toggled; IF set or cleared, both variants) before it returns with RETF 2:
  (a) pairing: per device, every 90h is followed by its 91h before the next 90h, on every path (key arrives, diskette completes, diskette times out);
  (b) device type: AL = 02h on the keyboard paths, 01h on the diskette paths, nothing else;
  (c) registers: every register and flag the service promises its caller is as before (INT 16h: all but AX, DF and IF; INT 13h: all but AX and CF, DF and IF),
      what it returns (INT 16h AX; INT 13h AH, CF and the data) equals the pass-through run, and every hardware interrupt (int09, int0e) returns every register
      and the whole flags word as it found them;
  (d) no unbalanced pair: a 91h with no open 90h, or a 90h still open when the path ends, FAILs.

THE MODEL (OM below): the strict floppy controller RF of tests/test_floppy_m9f.py (executed up to its section A, as tests/test_m15_fdstate.py does; one model)
on a CPU that is single-stepped after POST, so interrupts arrive between instructions as on the chip: IRQ 1 (a scan code in port 60h) and IRQ 6 are delivered
when IF = 1 and the master mask (port 21h, as the BIOS wrote it) lets them, one instruction after STI is not interruptible, a HLT with IF = 1 sleeps to the
next event, a HLT with IF = 0 is a hang. Time is one unit per instruction. RF's own clock (one BDA tick per pass of fd_wait / fd_delay) is kept. When the
controller interrupts is a parameter of the path: 'now' (at once, before fd_wait is entered), 'poll' (on the third pass of fd_wait's loop), 'hook' (when the
diskette 90h reaches the interceptor, i.e. while the hook runs; else on the third pass). During POST RF's interrupt goes straight to 40:3E as before.
Addresses come from the symbol map (-DSYMMAP): int09, int0e, fd_wait (its loop top found by RF), spd_chord (the A1 chord exists only where the symbol does);
the private block from src/core/priv.inc. Nothing else is typed.

Paths (each a fresh POST): K1 INT 16h 00h, a key arrives later; K2 the same with 10h; K3 00h, F11 (an enhanced-only key 00h drops) then a key; K4 00h, the key
arrives while the 90h hook runs; K5 a key already waiting, 00h and 10h; K6 00h with consumed keys first (Shift; on a board with the A1 chord also
Ctrl+Alt+keypad minus), then a key; K7 a key stored with no wait open (the CPU idles); K8 00h, a key word reaches the buffer while the 90h hook runs WITHOUT
an IRQ 1 (as the serial console's ser_pump or an AH = 05h store does); F1 INT 13h read, IRQ 6 during the poll; F2 the same, IRQ 6 inside the 90h hook; F3 the
same, IRQ 6 before each wait; F4 the controller never finishes a transfer (every transfer wait times out); F5 a read of cylinder 5 whose SEEK interrupt is lost
(the head moves; that wait times out and the BIOS answers from the time-out). K1, F1, F4 and F5 also run with the hook returning IF = 1.

Rows (GREEN on the FULL build; the builds that must make the same assertion FAIL = CAUGHT; 'L0' = -DM15_NO_OSH: caught, or must pass where the row is a regression):
  R1  OS-R1 (a): every keyboard wait (K1-K4) is announced once and completed once: exactly 90h/91h per wait, the 91h made by IRQ 1        BUG_M15_OSH_NO90K, L0 caught
  R2  OS-R2 (b): every 90h/91h on every path carries AL = 02h (keyboard) or 01h (diskette); the population is not empty                BUG_M15_OSH_DEV, L0 caught
  R3  OS-R3 (c): INT 16h and INT 13h keep what they promise and return what a pass-through hook gives, int09 and int0e return
      everything, with the clobbering hook (the RED keeps fd_wait's time-out CF across an inline 91h)                                 BUG_M15_OSH_REG, L0 pass
  R4  OS-R4 (a)(d) diskette: F1/F2 announce and complete every wait, F3 announces nothing, F4/F5 close each timed-out wait         BUG_M15_OSH_TONO, BUG_M15_OSH_TOX, L0 caught
  R5  OS-R5: a key already waiting: INT 16h 00h/10h return it at once with no 90h and no 91h                                         BUG_M15_OSH_EARLY, L0 pass
  R6  A1 interaction (design pin): a consumed key (Shift; the speed chord) with a wait open owes no 91h; the stored key after it does    BUG_M15_OSH_DONE, L0 caught
  R7  (d) design pin: a key stored with no wait open: no 91h (the vendors post one; contract (d) forbids it: finding OSH-F1)              BUG_M15_OSH_ALW, L0 pass
  R8  every 90h/91h is made with the caller's IF = 1 (the hook may wait for the interrupt that completes it)                           BUG_M15_OSH_CLI (not run on L0: no calls)
  R9  (a) a key that reaches the buffer without IRQ 1 while the wait is open: INT 16h closes the wait itself when it takes the key      BUG_M15_OSH_NOWC, L0 caught
  R10 the hook's answer does not change Atlas's wait (CF = 1 / AH != 0 back from 90h: K1 still returns the key, F1 still reads); and
      Atlas's own 90h / 91h answers stay (AH = 0 CF = 0; AH = 0 flags kept)                                                          BUG_M15_OSH_CFQ, L0 pass
A RED build that cannot be built, or a POST that does not reach post_setup_hook, is COULD-NOT-RUN, never PASS. Exit 1 on any FAIL, NOT CAUGHT or COULD-NOT-RUN."""
import sys, os, collections
sys.path.insert(0, 'tests')
_argv = sys.argv; sys.argv = sys.argv[:1]
_src = open('tests/test_floppy_m9f.py', encoding='utf-8').read().split('# ======================= A.')[0]
exec(compile(_src, 'test_floppy_m9f.py[model]', 'exec'))
sys.argv = _argv
from priv import P, PH

BOARDS = ('pb686', '86box-neat')
args = sys.argv[1:]
boards = [a for a in args if a in BOARDS] or list(BOARDS)
rows = [a for a in args if a[:1] == 'R'] or ['R%d' % i for i in range(1, 11)]
tally = collections.Counter()
def rd(m, a, n=2): return int.from_bytes(m.mem(a, n), 'little')
def wr(m, a, v, n=2): m.uc.mem_write(a, int(v).to_bytes(n, 'little'))
def R(m, r): return m.uc.reg_read(r)

RET, IDLE, HOOK = 0x7000, 0x7010, 0x7200                  # RAM at 0:7000 (caller return: HLTs; idle loop; the interceptor)
SS_, SP_ = 0x1000, 0x8000
KB, FD = 0x02, 0x01                                       # the device types the contract names (review M-7: 9002h, 9001h)
REGS = (('ax', UC_X86_REG_AX), ('bx', UC_X86_REG_BX), ('cx', UC_X86_REG_CX), ('dx', UC_X86_REG_DX), ('si', UC_X86_REG_SI), ('di', UC_X86_REG_DI),
        ('bp', UC_X86_REG_BP), ('sp', UC_X86_REG_SP), ('ds', UC_X86_REG_DS), ('es', UC_X86_REG_ES), ('ss', UC_X86_REG_SS))
FLAGS = 0x0FD5                                            # CF PF AF ZF SF TF IF DF OF
ARITH = 0x08D5                                            # CF PF AF ZF SF OF: what the interceptor toggles

_B = {}
def B(defs, board):
    k = (tuple(defs), board)
    if k not in _B:
        try: _B[k] = build(tuple(defs), board=board)
        except SystemExit as e: _B[k] = None; print('     build of', board, defs, 'failed:', str(e)[-300:])
    return _B[k]

class OM(RF):
    def __init__(s, image, sy, *a, **k):
        s.stepping = False; s.pend = set(); s.ev = []; s.t = 0; s.shadow = False; s.hang = False
        s.mode = 'poll'; s.armed6 = False; s.passes = 0; s.hook_if = 0; s.drop_seek = 0; s.mute = False
        s.log = []; s.calls = []; s.hf = []; s.frames = []; s.viol = []; s.last_scan = None; s.on90 = None
        super().__init__(image, sy, *a, **k)
        s.sy = sy
        s.log = []
    def _in(s, uc, port, size, ud):
        v = super()._in(uc, port, size, ud)
        if port == 0x60 and s.stepping: s.last_scan = v
        return v
    def run(s, c):                                        # RF's controller: F5 loses the interrupt of the next SEEK (the head still moves)
        s.mute = c[0] == 0x0F and s.drop_seek > 0
        if s.mute: s.drop_seek -= 1
        super().run(c); s.mute = False
    def irq(s):                                           # RF calls this when the controller interrupts
        if not s.stepping: return super().irq()           # POST: straight to 40:3E, as RF always did
        if s.mute: return
        if s.mode == 'now': s.pend.add(6)
        else: s.armed6, s.passes = True, 0
    # ---- interrupt delivery
    def deliverable(s):
        fl = R(s, UC_X86_REG_EFLAGS)
        if not fl & 0x200 or s.shadow: return None
        for n in (1, 6):
            if n in s.pend and not s.imr >> n & 1: return n
        return None
    def deliver(s, n):
        uc = s.uc; s.pend.discard(n)
        cs, ip, fl = R(s, UC_X86_REG_CS), R(s, UC_X86_REG_EIP) & 0xFFFF, R(s, UC_X86_REG_EFLAGS)
        snap = {k: R(s, r) for k, r in REGS}; snap['fl'] = fl & FLAGS
        sp = (snap['sp'] - 6) & 0xFFFF; ss = snap['ss']
        uc.mem_write((ss << 4) + sp, ip.to_bytes(2, 'little') + cs.to_bytes(2, 'little') + (fl & 0xFFFF).to_bytes(2, 'little'))
        uc.reg_write(UC_X86_REG_SP, sp); uc.reg_write(UC_X86_REG_EFLAGS, fl & ~0x300)
        vec = 8 + n
        s.frames.append(dict(vec=vec, ret=(cs << 4) + ip, snap=snap))
        uc.reg_write(UC_X86_REG_CS, rd(s, vec * 4 + 2)); uc.reg_write(UC_X86_REG_EIP, rd(s, vec * 4))
    def frame_check(s, pc):
        f = s.frames[-1]
        if pc != f['ret'] or R(s, UC_X86_REG_SP) != f['snap']['sp']: return
        s.frames.pop()
        now = {k: R(s, r) for k, r in REGS}; now['fl'] = R(s, UC_X86_REG_EFLAGS) & FLAGS
        bad = ['%s %04X->%04X' % (k, f['snap'][k], now[k]) for k in f['snap'] if f['snap'][k] != now[k]]
        if bad: s.viol.append('INT %02Xh handler changed %s' % (f['vec'], ', '.join(bad)))
    # ---- the interceptor (RAM 0:7200: nop / pushf / call far Atlas / nop / retf 2)
    def install(s):
        s.orig = (rd(s, 0x15 * 4 + 2), rd(s, 0x15 * 4))
        stub = bytes([0x90, 0x9C, 0x9A]) + s.orig[1].to_bytes(2, 'little') + s.orig[0].to_bytes(2, 'little') + bytes([0x90, 0xCA, 0x02, 0x00])
        s.uc.mem_write(HOOK, stub); wr(s, 0x15 * 4, HOOK); wr(s, 0x15 * 4 + 2, 0)
    def ctx(s): return 'int%02Xh' % s.frames[-1]['vec'] if s.frames else 'svc'
    def hook_entry(s):
        ax = R(s, UC_X86_REG_AX); ah, al = ax >> 8, ax & 255
        s.hf.append(ah)
        if ah not in (0x90, 0x91): return
        sp, ss = R(s, UC_X86_REG_SP), R(s, UC_X86_REG_SS)
        cfl = rd(s, (ss << 4) + ((sp + 4) & 0xFFFF))
        s.calls.append(dict(fn=ah, dev=al, iff=bool(cfl & 0x200), ctx=s.ctx(), scan=s.last_scan, t=s.t))
        if ah == 0x90 and al == FD and s.armed6 and s.mode == 'hook': s.armed6 = False; s.pend.add(6)
        if ah == 0x90 and s.on90 is not None: f, s.on90 = s.on90, None; f(s)
    def hook_exit(s):
        ah = s.hf.pop() if s.hf else None
        if ah not in (0x90, 0x91): return
        if s.hook_if is None: return                                           # pass-through interceptor (the reference run of (c))
        s.uc.reg_write(UC_X86_REG_AX, 0xA55A ^ (len(s.calls) * 0x0101 & 0xFFFF) | 0x8000)
        fl = R(s, UC_X86_REG_EFLAGS) ^ ARITH
        s.uc.reg_write(UC_X86_REG_EFLAGS, (fl | 0x200) if s.hook_if else (fl & ~0x200))
    # ---- the stepped CPU
    def fire_events(s):
        while s.ev and s.ev[0][0] <= s.t:
            _, kind, v = s.ev.pop(0)
            if kind == 'key': s.scan_q.append(v); s.pend.add(1)
            elif kind == 'late' and s.on90 is not None: f, s.on90 = s.on90, None; f(s)      # no 90h came: the event happens anyway
    def srun(s, stop, max_steps=3_000_000):
        uc, n = s.uc, 0
        s.hang = False
        while n < max_steps:
            s.fire_events()
            cs, ip = R(s, UC_X86_REG_CS), R(s, UC_X86_REG_EIP) & 0xFFFF
            pc = (cs << 4) + ip
            if s.frames: s.frame_check(pc)
            if stop(pc): return True
            v = s.deliverable()
            if v is not None: s.deliver(v); continue
            if pc == HOOK: s.hook_entry()
            elif pc == HOOK + 7: s.hook_exit()
            if s.wait_top is not None and pc == 0xF0000 + s.wait_top and s.armed6:
                s.passes += 1
                if s.passes >= 3: s.armed6 = False; s.pend.add(6)
            op = s.mem(pc, 1)[0]
            if op == 0xF4:                                                   # HLT
                if not R(s, UC_X86_REG_EFLAGS) & 0x200: s.hang = 'HLT with IF = 0'; return False
                uc.reg_write(UC_X86_REG_EIP, ip + 1); s.shadow = False
                if s.deliverable() is None:
                    if not s.ev: s.hang = 'HLT with nothing left to wake it'; return False
                    s.t = max(s.t, s.ev[0][0])
                continue
            uc.emu_start(pc, 1, 0, 1)
            s.shadow = op == 0xFB
            s.t += 1; n += 1
        s.hang = 'step budget spent'
        return False
    def service(s, vec, regs, max_steps=3_000_000):
        """INT vec from a caller at 0:7000 with IF = 1; -> (returned, regs before, regs after)"""
        uc = s.uc
        init = dict(ax=0, bx=0x1357, cx=0x2468, dx=0x0000, si=0x3579, di=0x468A, bp=0x579B, ds=0x0123, es=0x0000)
        init.update(regs)
        for k, r in REGS:
            if k in init: uc.reg_write(r, init[k])
        uc.reg_write(UC_X86_REG_SS, SS_); uc.reg_write(UC_X86_REG_SP, SP_ - 6)
        uc.mem_write((SS_ << 4) + SP_ - 6, RET.to_bytes(2, 'little') + (0).to_bytes(2, 'little') + (0x0202).to_bytes(2, 'little'))
        uc.reg_write(UC_X86_REG_EFLAGS, 0x0002)
        before = {k: R(s, r) for k, r in REGS}; before['sp'] = SP_; before['fl'] = 0x0202
        uc.reg_write(UC_X86_REG_CS, rd(s, vec * 4 + 2)); uc.reg_write(UC_X86_REG_EIP, rd(s, vec * 4))
        s.shadow = False
        back = s.srun(lambda pc: pc == RET, max_steps)
        after = {k: R(s, r) for k, r in REGS}; after['fl'] = R(s, UC_X86_REG_EFLAGS) & FLAGS
        return back, before, after
    def idle(s, until, max_steps=200_000):
        uc = s.uc
        uc.reg_write(UC_X86_REG_SS, SS_); uc.reg_write(UC_X86_REG_SP, SP_)
        uc.reg_write(UC_X86_REG_CS, 0); uc.reg_write(UC_X86_REG_EIP, IDLE); uc.reg_write(UC_X86_REG_EFLAGS, 0x0202)
        s.shadow = False
        return s.srun(lambda pc: until(s), max_steps)
    def key_at(s, dt, code): s.ev.append((s.t + dt, 'key', code)); s.ev.sort(key=lambda e: e[0])

def mk(board, defs):
    global syms
    b = B(defs, board)
    if b is None: return None
    image, sy = b
    c = cmos_default(); c[0x10] = 4 << 4; fix_sums(c)
    keep = syms; syms = sy
    try:
        m = OM(image, sy, c, ram_kb=640, spin_ms=None, settle_ms=None)
        cs, ip = m.boot(0xF0000 + sy['post_setup_hook'])
    finally:
        syms = keep
    if (cs << 4) + ip != 0xF0000 + sy['post_setup_hook']: print('     POST of', board, defs, 'did not reach post_setup_hook'); return None
    m.preformat()
    m.trk[(0, 0)]['data'][1][:] = bytes([0xA5]) * 512
    m.uc.mem_write(RET, b'\xF4' * 16)
    m.uc.mem_write(IDLE, bytes([0xFB, 0xF4, 0xEB, 0xFD]))                          # sti / hlt / jmp hlt
    m.install()
    m.stepping = True; m.log = []
    return m

# ---------------------------------------------------------------------------------------------------- pairing / device / register evaluation
def pairing(calls, dev):
    """(a) + (d) for one device: -> list of problems (empty = every 90h closed by one 91h before the next 90h, no 91h without an open 90h, nothing left open)"""
    out, open_ = [], False
    for i, c in enumerate(x for x in calls if x['dev'] == dev):
        if c['fn'] == 0x90:
            if open_: out.append('call %d: 90h/%02Xh while a 90h is still open' % (i, dev))
            open_ = True
        else:
            if not open_: out.append('call %d: 91h/%02Xh with no open 90h (from %s)' % (i, dev, c['ctx']))
            open_ = False
    if open_: out.append('90h/%02Xh still open when the path ended' % dev)
    return out
def seq(calls): return ' '.join('%02X/%02X@%s' % (c['fn'], c['dev'], c['ctx']) for c in calls) or '(no 90h/91h call)'
def svc_diff(before, after, keep_fl, outputs=('ax',)):
    bad = ['%s %04X->%04X' % (k, before[k], after[k]) for k, _ in REGS if k not in outputs and before[k] != after[k]]
    if (before['fl'] ^ after['fl']) & keep_fl: bad.append('flags %04X->%04X (mask %04X)' % (before['fl'], after['fl'], keep_fl))
    return bad

KEY_A, KEY_A_BRK, F11 = 0x1E, 0x9E, 0x57
def kpath(board, defs, name, hook_if=0):
    """one keyboard path on a fresh POST; -> dict(ok_run, calls, viol, ax, extra) or None (COULD-NOT-RUN)"""
    m = mk(board, defs)
    if m is None: return None
    m.hook_if = hook_if
    extra = {}
    if name == 'K1' or name == 'K2':
        m.key_at(3000, KEY_A); m.key_at(6000, KEY_A_BRK)
        back, b, a = m.service(0x16, dict(ax=0x0000 if name == 'K1' else 0x1000))
    elif name == 'K3':
        m.key_at(3000, F11); m.key_at(6000, F11 | 0x80); m.key_at(9000, KEY_A)
        back, b, a = m.service(0x16, dict(ax=0x0000))
    elif name == 'K4':
        m.on90 = lambda s: (s.scan_q.append(KEY_A), s.pend.add(1))               # the key arrives while the 90h hook runs (no 90h by step 5000: it arrives then)
        m.ev.append((m.t + 5000, 'late', 0))
        back, b, a = m.service(0x16, dict(ax=0x0000))
    elif name == 'K5':
        m.key_at(10, KEY_A)
        ok0 = m.idle(lambda s: rd(s, 0x41A) != rd(s, 0x41C) and not s.frames)
        n0 = len(m.calls)
        back, b, a = m.service(0x16, dict(ax=0x0000))
        d1 = m.calls[n0:]
        m.key_at(10, KEY_A)
        ok1 = m.idle(lambda s: rd(s, 0x41A) != rd(s, 0x41C) and not s.frames)
        n2 = len(m.calls)
        back2, b2, a2 = m.service(0x16, dict(ax=0x1000))
        extra = dict(pre=(ok0, ok1), ax2=a2['ax'], back2=back2, svc2=svc_diff(b2, a2, 0x0600), during=d1 + m.calls[n2:])
        back = back and back2 and ok0 and ok1
    elif name == 'K6':
        chord = 'spd_chord' in m.sy
        sc = [0x2A, 0xAA] + ([0x1D, 0x38, 0x4A, 0xCA, 0xB8, 0x9D] if chord else []) + [KEY_A, KEY_A_BRK]
        for i, c in enumerate(sc): m.key_at(3000 * (i + 1), c)
        extra = dict(chord=chord, sc=sc)
        back, b, a = m.service(0x16, dict(ax=0x0000))
    elif name == 'K7':
        m.key_at(10, KEY_A); m.key_at(3000, KEY_A_BRK); m.ev.append((6000, 'nop', 0))
        ok = m.idle(lambda s: s.t > 6000 and not s.frames)
        extra = dict(stored=rd(m, 0x41A) != rd(m, 0x41C), idle=ok)
        back, b, a = ok, None, None
    elif name == 'K8':
        def put(s):                                                              # a key word placed in the ring with no IRQ 1 (ser_pump / AH = 05h do this)
            t = rd(s, 0x41C); wr(s, 0x400 + t, 0x1E61); nt = t + 2
            if nt >= rd(s, 0x482): nt = rd(s, 0x480)
            wr(s, 0x41C, nt)
        m.on90 = put; m.ev.append((m.t + 5000, 'late', 0))                       # (no 90h by step 5000: the word arrives then)
        back, b, a = m.service(0x16, dict(ax=0x0000), max_steps=400_000)
    return dict(back=back, hang=m.hang, calls=list(m.calls), viol=list(m.viol), ax=None if a is None else a['ax'],
                svc=[] if b is None else svc_diff(b, a, 0x0600), extra=extra, m=m)

def fpath(board, defs, name, hook_if=0):
    """one diskette path: INT 13h AH = 02h, one sector C0 H0 S1 to 0:7C00 (F4: the controller never finishes a transfer)"""
    m = mk(board, defs)
    if m is None: return None
    m.hook_if = hook_if
    m.mode = {'F1': 'poll', 'F2': 'hook', 'F3': 'now', 'F4': 'poll', 'F5': 'poll'}[name]
    if name == 'F4': m.dead = True
    cyl = 0
    if name == 'F5': m.drop_seek, cyl = 1, 5; m.trk[(5, 0)]['data'][1][:] = bytes([0xA5]) * 512
    back, b, a = m.service(0x13, dict(ax=0x0201, cx=cyl << 8 | 1, dx=0x0000, bx=0x7C00, es=0x0000), max_steps=6_000_000)
    data = m.mem(0x7C00, 512)
    return dict(back=back, hang=m.hang, calls=list(m.calls), viol=list(m.viol), ah=None if a is None else a['ax'] >> 8, cf=None if a is None else a['fl'] & 1,
                svc=[] if b is None else svc_diff(b, a, 0x0600), data_ok=data == bytes([0xA5]) * 512, m=m)

_PC = {}
def P_(board, defs, name, hook_if=0):
    k = (board, tuple(defs), name, hook_if)
    if k not in _PC: _PC[k] = (kpath if name[0] == 'K' else fpath)(board, defs, name, hook_if)
    return _PC[k]

def runok(p): return p['back'] and not p['hang']
def where(p): return '' if runok(p) else ' [did not return: %s]' % (p['hang'] or '?')

# ---------------------------------------------------------------------------------------------------- the rows: each returns (ok, evidence) or None
def r1(board, defs):
    ev, ok = [], True
    want = {'K1': 1, 'K2': 1, 'K3': 2, 'K4': 1}
    for k, n in want.items():
        p = P_(board, defs, k)
        if p is None: return None
        c = [x for x in p['calls'] if x['dev'] == KB]
        good = (runok(p) and p['ax'] == 0x1E61 and not pairing(p['calls'], KB) and [x['fn'] for x in c] == [0x90, 0x91] * n
                and all(x['ctx'] == 'int09h' for x in c if x['fn'] == 0x91))
        ok &= good; ev.append('%s AX=%s %s%s' % (k, '%04X' % p['ax'] if p['ax'] is not None else '-', seq(p['calls']), where(p)))
    return ok, '; '.join(ev)
def r2(board, defs):
    n, bad, ev = 0, [], []
    for k in ('K1', 'K3', 'K4', 'K6', 'K8', 'F1', 'F2', 'F4', 'F5'):
        p = P_(board, defs, k)
        if p is None: return None
        want = KB if k[0] == 'K' else FD
        n += len(p['calls'])
        bad += ['%s %02Xh AL=%02Xh' % (k, c['fn'], c['dev']) for c in p['calls'] if c['dev'] != want]
        ev.append('%s: %s' % (k, ' '.join(sorted({'%02X/%02X' % (c['fn'], c['dev']) for c in p['calls']})) or '-'))
    if n == 0: return False, 'REFUSAL: no 90h/91h call on any path (empty population)'
    return not bad, '%d calls; %s%s' % (n, '; '.join(ev), ('; WRONG: ' + ', '.join(bad)) if bad else '')
def outputs(p): return (p['ax'],) if 'ah' not in p else (p['ah'], p['cf'], p['data_ok'])
def r3(board, defs):
    """(c): with the clobbering hook every promised register is kept (svc_diff, the interrupt frames) AND what the caller gets (INT 16h: AX; INT 13h: AH, CF, the
    data) is what the same path gives through a pass-through interceptor (hook_if None): Atlas keeps nothing of its own in what INT 15h may clobber"""
    ok, ev = True, []
    for k, hi in (('K1', 0), ('K1', 1), ('K3', 0), ('K4', 0), ('K6', 0), ('K8', 0), ('F1', 0), ('F1', 1), ('F2', 0), ('F4', 0), ('F4', 1), ('F5', 0), ('F5', 1)):
        p, ref = P_(board, defs, k, hi), P_(board, defs, k, None)
        if p is None or ref is None: return None
        prob = p['viol'] + p['svc']
        if not runok(p): prob.append('did not return (%s)' % p['hang'])
        if outputs(p) != outputs(ref): prob.append('caller got %s, pass-through hook %s' % (outputs(p), outputs(ref)))
        ok &= not prob
        ev.append('%s/IF%d %s' % (k, hi, ', '.join(prob) if prob else 'kept'))
    return ok, '; '.join(ev)
def r4(board, defs):
    ok, ev = True, []
    for k in ('F1', 'F2', 'F3', 'F4', 'F5'):
        p = P_(board, defs, k)
        if p is None: return None
        c = [x for x in p['calls'] if x['dev'] == FD]
        pr = pairing(p['calls'], FD)
        n90 = sum(1 for x in c if x['fn'] == 0x90)
        if k in ('F1', 'F2'):
            good = runok(p) and p['ah'] == 0 and p['cf'] == 0 and p['data_ok'] and not pr and n90 >= 1 and all(x['ctx'] == 'int0Eh' for x in c if x['fn'] == 0x91)
        elif k == 'F3':
            good = runok(p) and p['ah'] == 0 and p['cf'] == 0 and p['data_ok'] and not c
        elif k == 'F4':
            good = runok(p) and p['ah'] == 0x80 and p['cf'] == 1 and not pr and n90 >= 1 and any(x['fn'] == 0x91 and x['ctx'] == 'svc' for x in c)
        else:
            good = runok(p) and p['cf'] == 1 and not pr and n90 >= 1 and any(x['fn'] == 0x91 and x['ctx'] == 'svc' for x in c)
        ok &= good
        ev.append('%s AH=%s CF=%s data=%s %d x 90h: %s%s%s' % (k, '%02X' % p['ah'] if p['ah'] is not None else '-', p['cf'], p['data_ok'], n90,
                  seq(c) if len(c) <= 8 else seq(c[:8]) + ' ...', ('; ' + '; '.join(pr)) if pr else '', where(p)))
    return ok, ' | '.join(ev)
def r5(board, defs):
    p = P_(board, defs, 'K5')
    if p is None: return None
    d, x = p['extra'].get('during', []), p['extra']
    good = runok(p) and p['ax'] == 0x1E61 and x['ax2'] == 0x1E61 and not d
    return good, '00h AX=%s, 10h AX=%s, calls during the two reads: %s%s' % ('%04X' % p['ax'] if p['ax'] is not None else '-',
                                                                             '%04X' % x['ax2'] if x.get('ax2') is not None else '-', seq(d), where(p))
def r6(board, defs):
    p = P_(board, defs, 'K6')
    if p is None: return None
    c = [x for x in p['calls'] if x['dev'] == KB]
    good = runok(p) and p['ax'] == 0x1E61 and [x['fn'] for x in c] == [0x90, 0x91] and c[1]['ctx'] == 'int09h' and c[1]['scan'] == KEY_A
    who = ', '.join('%02X/%s' % (x['fn'], ('scan %02Xh' % x['scan']) if x['scan'] is not None else '-') for x in c)
    return good, '%s (chord %s): AX=%s, calls %s%s' % (' '.join('%02X' % v for v in p['extra']['sc']), 'sent' if p['extra']['chord'] else 'not on this board (no spd_chord)',
                                                      '%04X' % p['ax'] if p['ax'] is not None else '-', who or '-', where(p))
def r7(board, defs):
    p = P_(board, defs, 'K7')
    if p is None: return None
    good = p['extra']['idle'] and p['extra']['stored'] and not p['calls']
    return good, 'key stored with no wait open (stored=%s): calls %s' % (p['extra']['stored'], seq(p['calls']))
def r8(board, defs):
    n, bad = 0, []
    for k in ('K1', 'K4', 'K6', 'K8', 'F1', 'F2', 'F4', 'F5'):
        p = P_(board, defs, k)
        if p is None: return None
        n += len(p['calls'])
        bad += ['%s %02X/%02X@%s' % (k, c['fn'], c['dev'], c['ctx']) for c in p['calls'] if not c['iff']]
    if n == 0: return False, 'REFUSAL: no 90h/91h call on any path (empty population)'
    return not bad, '%d calls, made with IF = 0: %s' % (n, ', '.join(bad) or 'none')
def r9(board, defs):
    p = P_(board, defs, 'K8')
    if p is None: return None
    c = [x for x in p['calls'] if x['dev'] == KB]
    good = runok(p) and p['ax'] == 0x1E61 and [x['fn'] for x in c] == [0x90, 0x91] and not pairing(p['calls'], KB)
    return good, 'AX=%s calls %s%s' % ('%04X' % p['ax'] if p['ax'] is not None else '-', seq(c), where(p))
def r10(board, defs):
    k1, f1 = P_(board, defs, 'K1'), P_(board, defs, 'F1')
    if k1 is None or f1 is None: return None
    m = mk(board, defs)
    if m is None: return None
    wr(m, 0x15 * 4, m.orig[1]); wr(m, 0x15 * 4 + 2, m.orig[0])                  # Atlas's own handler, no interceptor
    _, b9, a9 = m.service(0x15, dict(ax=0x9002))
    _, b1, a1 = m.service(0x15, dict(ax=0x9101))
    own = (a9['ax'] >> 8 == 0 and not a9['fl'] & 1 and a1['ax'] >> 8 == 0 and a1['ax'] & 255 == 0x01 and a1['fl'] & 0x0FD5 == 0x0200)
    waited = runok(k1) and k1['ax'] == 0x1E61 and runok(f1) and f1['ah'] == 0 and f1['data_ok']
    n90 = sum(1 for c in k1['calls'] + f1['calls'] if c['fn'] == 0x90)
    return own and waited, 'Atlas 9002h -> AX=%04X CF=%d; 9101h -> AX=%04X flags %04X; the interceptor answered %d x 90h with CF toggled to 1 and AH != 0: K1 AX=%s, F1 AH=%s data=%s' % (
        a9['ax'], a9['fl'] & 1, a1['ax'], a1['fl'] & 0x0FD5, n90, '%04X' % k1['ax'] if k1['ax'] is not None else '-', '%02X' % f1['ah'] if f1['ah'] is not None else '-', f1['data_ok'])

ROWS = {'R1': (r1, ['BUG_M15_OSH_NO90K'], 'caught'), 'R2': (r2, ['BUG_M15_OSH_DEV'], 'caught'), 'R3': (r3, ['BUG_M15_OSH_REG'], 'pass'),
        'R4': (r4, ['BUG_M15_OSH_TONO', 'BUG_M15_OSH_TOX'], 'caught'), 'R5': (r5, ['BUG_M15_OSH_EARLY'], 'pass'), 'R6': (r6, ['BUG_M15_OSH_DONE'], 'caught'),
        'R7': (r7, ['BUG_M15_OSH_ALW'], 'pass'), 'R8': (r8, ['BUG_M15_OSH_CLI'], None), 'R9': (r9, ['BUG_M15_OSH_NOWC'], 'caught'),
        'R10': (r10, ['BUG_M15_OSH_CFQ'], 'pass')}

def line(tag, name, res):
    if res is None: tally['COULD-NOT-RUN'] += 1; print('COULD-NOT-RUN', tag, name); return
    ok, ev = res
    print(('PASS' if ok else 'FAIL'), tag, name, '|', ev); tally['PASS' if ok else 'FAIL'] += 1
def red(tag, name, res):
    if res is None: tally['COULD-NOT-RUN'] += 1; print('COULD-NOT-RUN', tag, name); return
    ok, ev = res
    print(('CAUGHT' if not ok else 'NOT CAUGHT'), tag, name, '|', ev); tally['CAUGHT' if not ok else 'NOT CAUGHT'] += 1

for board in boards:
    for row in rows:
        fn, knobs, l0 = ROWS[row]
        line(board + ' FULL', row, fn(board, ()))
        for k in knobs: red(board + ' ' + k, row, fn(board, ('-D' + k,)))
        if l0 == 'caught': red(board + ' M15_NO_OSH', row, fn(board, ('-DM15_NO_OSH',)))
        elif l0 == 'pass': line(board + ' M15_NO_OSH', row + ' (regression on L0)', fn(board, ('-DM15_NO_OSH',)))
        else: print('     (not run on L0)', board, row, ': L0 makes no 90h/91h call, so the population is empty there by design')
    _PC.clear()
print('TALLY', dict(tally))
build((), board='pb686')                                        # leave the FULL pb686 test image last (vbuild convention)
sys.exit(1 if tally['FAIL'] or tally['NOT CAUGHT'] or tally['COULD-NOT-RUN'] else 0)
