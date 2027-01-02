# SPDX-License-Identifier: MIT
"""M9g 80287: the POST probe follows the safe order (reset via F1h + delay, F0h, IRQ13 masked and IF=0 for the whole probe, FNINIT, settle delay, control word FIRST, status word LAST),
and the result (40:A7 FPU_FLG, INT 11h bit 1, IRQ13 unmask) is identical to M9b's.  Unicorn executes the x87 instructions for real; the 287 MODEL on top of it is a set of
requirements checked at each x87 store inside fpu_init: the first store after FNINIT must be FNSTCW, at least SETTLE_MIN instructions after FNINIT (a 287 read too soon can lock the
bus: the PB686 FPUID hang, 2026-10-07; instructions here stand for time and are NOT microseconds), consecutive stores at least GAP_MIN apart, IF=0 and IRQ13 masked at each,
and OUT F1h before FNINIT.  RED: the M9b probe (-DNO_G_287) and an image with the settle delay cut to one pass.  Nothing here is a real 287.
M15 A4W: the settles are PIT minimums now; "instructions" became model time (1 instruction = 1 us, PIT channel 0 on the same clock during the probe; see MT below).
Usage: python tests/test_m9g_fpu.py [-D...]   M9B_BOARD=pb686 for the PB686 image (default 86box-neat).   exit 1 on FAIL."""
import sys, os
sys.path.insert(0, 'tests')
_src = open('tests/test_m9b.py', encoding='utf-8').read().split('# ======================================================================= S:')[0]
exec(compile(_src, 'test_m9b.py[prelude]', 'exec'))
SETTLE_MIN, GAP_MIN = 64, 16
RED = lambda n, cond, msg='': check('RED ' + n, cond, msg)
# M15 A4W (tests only): the settle waits are now PIT minimums (src/core/m9b.asm fpu_wt), so "instructions stand for time" needs a timer that runs on the same clock.
# MODEL TIME: 1 instruction = 1 us (a LOOP pass at 8 MHz), counted inside fpu_init..fpu_unmask AND inside m3a_pit_read (the latch routine fpu_wt calls); SETTLE_MIN and
# GAP_MIN are in those units. During the probe (fpu_init entry to the first scan_begin) PIT channel 0 counts from that clock in the mode and divisor POST programmed
# (derived from the port 43h/40h writes before fpu_init, never typed); outside it the harness's PIT is untouched. For the M15_NO_A4W / NO_G_287 code (no PIT reads)
# this is exactly the old instruction count.
PIT_HZ = 1193182
def pit_setup(pw):
    mode = div = None
    for i, (p, v) in enumerate(pw):
        if p == 0x43 and v >> 6 == 0 and (v >> 4) & 3 == 3:
            mode = (v >> 1) & 7; mode = mode - 4 if mode >= 6 else mode
            d = [x for q, x in pw[i + 1:] if q == 0x40][:2]
            div = d[0] | d[1] << 8 if len(d) == 2 else None
    return mode, div
class MT(M):
    hi, phase = False, 0                             # hi: a latched count comes back as its high byte twice, as on one PB686 (2026-12-29); phase: us already run at fpu_init
    us = 1                                           # us an instruction takes (H5: 0.4, about five clocks at 12 MHz, the PB686)
    pt = None                                        # None: the harness PIT; else the probe's model time in us
    def _in(self, uc, port, size, ud):
        if self.pt is not None and port == 0x40:
            if not getattr(self, 'rq', None):
                n = self.div or 65536
                v = self.lat if getattr(self, 'lat', None) is not None else (n - (2 if self.mode == 3 else 1) * int(self.pt * PIT_HZ / 1e6)) % n
                if self.hi: v = (v >> 8) * 257
                self.rq, self.lat = [v & 255, v >> 8], None
            return self.rq.pop(0)
        return super()._in(uc, port, size, ud)
    def _out(self, uc, port, size, val, ud):
        if self.pt is not None and port == 0x43 and val & 0xF0 == 0:
            n = self.div or 65536
            self.lat, self.rq = (n - (2 if self.mode == 3 else 1) * int(self.pt * PIT_HZ / 1e6)) % n, []
        return super()._out(uc, port, size, val, ud)
M = MT                                               # mk() builds M

def hook_absent_cw(m):                               # no 287: Unicorn's x87 would answer, so the empty socket is made here
    def h(uc, addr, size, ud):                       # at the compare label: the control word reads as what an empty socket leaves
        bp, ss = R(m, UC_X86_REG_BP), R(m, UC_X86_REG_SS)
        uc.mem_write((ss << 4) + bp + 2, (0x55AA).to_bytes(2, 'little'))
        uc.mem_write((ss << 4) + bp, (0x55AA).to_bytes(2, 'little'))
    m.uc.hook_add(UC_HOOK_CODE, h, None, 0xF0000 + syms['fpu_chk'], 0xF0000 + syms['fpu_chk'])

def fpu_model(m):
    st = dict(n=0, events=[], init=None)
    lo, hi = 0xF0000 + syms['fpu_init'], 0xF0000 + syms['fpu_unmask']
    def hk(uc, addr, size, ud):
        st['n'] += 1
        if addr == lo:
            m.imr[0xA1] = 0x00                           # on entry to fpu_init the slave mask is 'everything open' (POST had closed it), so the probe's own masking is visible
            if m.pt is None: m.mode, m.div = pit_setup(m.pw); m.pt = 0.0; st['t0'] = st['n']
        if m.pt is not None: m.pt = st['n'] * m.us + m.phase
        b = bytes(uc.mem_read(addr, 2)); fl = uc.reg_read(UC_X86_REG_EFLAGS)
        if b == b'\xdb\xe3':
            st['init'] = dict(n=st['n'], IF=bool(fl & 0x200), masked=bool(m.imr[0xA1] & 0x20), f1=any(p == 0xF1 for p, v in m.pw))
        elif b[0] in (0xD9, 0xDD) and (b[1] >> 3) & 7 == 7 and b[1] < 0xC0:
            st['events'].append(('cw' if b[0] == 0xD9 else 'sw', st['n'] - st['init']['n'] if st['init'] else None, bool(fl & 0x200), bool(m.imr[0xA1] & 0x20)))
    m.uc.hook_add(UC_HOOK_CODE, hk, None, lo, hi)
    def hp(uc, addr, size, ud):                      # M15 A4W: m3a_pit_read's instructions are probe time too (only while the probe runs)
        if m.pt is not None: st['n'] += 1; m.pt = st['n'] * m.us + m.phase
    m.uc.hook_add(UC_HOOK_CODE, hp, None, 0xF0000 + syms['m3a_pit_read'], 0xF0000 + syms['m3a_pit_charge'] - 1)
    sb = 0xF0000 + syms['scan_begin']                 # M15 OROMCLN: the end of each scan phase now masks the whole slave, so 'restored as found' is read where the probe hands over: the first scan_begin
    def hs(uc, a, s_, u):
        st.setdefault('a1_probe', m.imr[0xA1]); m.pt = None
    m.uc.hook_add(UC_HOOK_CODE, hs, None, sb, sb)
    return st

def run_post(image_syms=None, absent=False, stale=False):
    global img, syms
    keep = (img, syms)
    try:
        if image_syms: img, syms = image_syms
        c = cmos_default(); c[0x14] |= 2; fix_sums(c)
        m = mk(c)
        if absent: hook_absent_cw(m)
        if stale:                                         # M12 (D50): POST rewrites CMOS 14h before cmos_apply reads it, so a stale bit set in the starting CMOS never arrived; plant it at the entry of cmos_apply
            m.uc.hook_add(UC_HOOK_CODE, lambda uc, a, s_, u: m.cmos.__setitem__(0x14, m.cmos[0x14] | 2), None, 0xF0000 + syms['cmos_apply'], 0xF0000 + syms['cmos_apply'])
        st = fpu_model(m)
        m.boot(0xF0000 + syms['post_scratch_clear'], max_insn=6_000_000)
        return m, st, (rd(m, PH('FPU_FLG'), 1), rd(m, 0x410), m.imr[0xA1])
    finally:
        img, syms = keep

def hang_free(st):
    ev = st['events']
    if not ev or not st['init']: return False, 'no FNINIT/store seen'
    why = []
    if ev[0][0] != 'cw': why.append('first read after FNINIT is the STATUS word')
    if ev[0][1] < SETTLE_MIN: why.append(f'first read {ev[0][1]} instructions after FNINIT (< {SETTLE_MIN})')
    for a, b in zip(ev, ev[1:]):
        if b[1] - a[1] < GAP_MIN: why.append(f'{b[0]} only {b[1] - a[1]} after {a[0]}')
    if any(e[2] for e in ev) or st['init']['IF']: why.append('interrupts on during the probe')
    if not all(e[3] for e in ev) or not st['init']['masked']: why.append('IRQ13 not masked during the probe')
    if not st['init']['f1']: why.append('no OUT F1h before FNINIT')
    return not why, '; '.join(why)

m, st, (flg, eq, a1) = run_post()
ok, why = hang_free(st)
check('H1 287 present: the probe is hang-safe in the model (F1h reset before FNINIT, IF=0 and IRQ13 masked throughout, settle >= 64 instructions, control word first, status last)', ok and [e[0] for e in st['events']] == ['cw', 'sw'], f"{why} events={st['events']} init={st['init']}")
check('H2 287 present: results identical to M9b: 40:A7 = 1, INT 11h bit 1 set, IRQ13 open on the slave (fpu_unmask), IRQ2 open on the master', flg == 1 and eq & 2 and not a1 & 0x20 and not m.imr[0x21] & 4, f'A7={flg} equip={eq:04X} A1={a1:02X} 21={m.imr[0x21]:02X}')
def h3(m):         # one predicate each for H3 and H3b, so the GREEN checks and the FA-R1/FA-R2 REDs judge with the same code
    return m.w(0xF1) == [0] and m.w(0xF0) == [0, 0]
def h3b(m):
    mi = [i for i, (p, v) in enumerate(m.pw) if p == 0xF1][:1]
    return bool(mi) and [p for p, v in m.pw[mi[0]:] if p in (0xF1, 0xF0, 0xA1)][:5] == [0xF1, 0xF0, 0xA1, 0xF0, 0xA1]
check('H3 port F1h written once with 0 (the 287 reset), port F0h written 0 twice (after the reset and after a successful probe)', h3(m), f'F1={m.w(0xF1)} F0={m.w(0xF0)}')
mi = ([i for i, (p, v) in enumerate(m.pw) if p == 0xF1] or [0])[0]      # (a build without the F1h reset, e.g. -DNO_G_287, prints from the start instead of crashing)
check('H3b order of the port writes: F1h, then F0h, then the slave mask is closed (A1h), ...F0h again, the slave mask restored last', h3b(m), str([(hex(p), v) for p, v in m.pw[mi:mi + 8]]))
m, st, (flg, eq, a1) = run_post(absent=True)
ok, why = hang_free(st)
check('H4 no 287 (the control word reads back as an empty socket leaves it): 40:A7 = 0, INT 11h bit 1 clear, the probe stops after the control word (no status read), slave mask restored as found (00h), F1h/F0h still written once',
      flg == 0 and not eq & 2 and [e[0] for e in st['events']] == ['cw'] and st.get('a1_probe') == 0 and m.w(0xF1) == [0] and m.w(0xF0) == [0], f'A7={flg} equip={eq:04X} A1 after the probe={st.get("a1_probe")} (at POST end {a1:02X}) events={st["events"]} F1={m.w(0xF1)} F0={m.w(0xF0)}')
check('H4b the same probe without a chip is also hang-safe in the model', ok, why)
m, st, (flg, eq, a1) = run_post(absent=True, stale=True)
check('H4c no 287 and the CMOS equipment byte says one (stale Setup value): INT 11h bit 1 is still clear (not trusted from CMOS)', not eq & 2, f'equip={eq:04X}')

# ---- RED 1: the M9b probe (-DNO_G_287): reads the status word first, no reset, IRQ13 not masked
m, st, (flg, eq, a1) = run_post(build(defs + ('-DNO_G_287',), board=board))
ok, why = hang_free(st)
RED('H1 the M9b probe (-DNO_G_287) is NOT hang-safe in the model: ' + why, not ok and [e[0] for e in st['events']][:1] == ['sw'] and 'F1h' in why and 'STATUS' in why, f"events={st['events']} F1={m.w(0xF1)}")
RED('H2 and its result (40:A7, INT 11h) is the same as the M9g probe (the behaviour is unchanged, only the order)', flg == 1 and eq & 2, f'A7={flg} equip={eq:04X}')
# ---- RED 2: the M9g probe with the settle delay cut to one pass
img_g, syms_g = img, syms
lo = syms_g['fpu_init']; win = bytes(img_g[lo:lo + 160]); mut = bytearray(img_g)
pos = win.find(bytes.fromhex('db e3 b9 00 01 e2 fe'))           # the LOOP settle (M15_NO_A4W): FNINIT; mov cx, 256; loop $
if pos >= 0:
    assert win.count(bytes.fromhex('db e3 b9 00 01 e2 fe')) == 1
    mut[lo + pos + 3:lo + pos + 5] = bytes.fromhex('01 00'); kind = 'LOOP settle cut from 256 passes to 1'
else:                                                              # M15 A4W: FNINIT; mov ax, units; mov cx, 256; call fpu_wt -> 2 units (one PIT clock), cap 1 pass
    rel = win.find(bytes.fromhex('db e3 b8')); pos = rel
    assert rel >= 0 and win.count(bytes.fromhex('db e3 b8')) == 1 and win[rel + 5:rel + 8] == bytes.fromhex('b9 00 01') and win[rel + 8] == 0xE8
    tgt = (lo + rel + 11 + int.from_bytes(win[rel + 9:rel + 11], 'little')) & 0xFFFF
    assert tgt == syms_g['fpu_wt'], hex(tgt)
    mut[lo + rel + 3:lo + rel + 5] = bytes.fromhex('02 00'); mut[lo + rel + 6:lo + rel + 8] = bytes.fromhex('01 00'); kind = 'PIT settle cut to one PIT clock and one pass'
m, st, (flg, eq, a1) = run_post((bytes(mut), syms_g))
ok, why = hang_free(st)
RED(f'H1 the M9g probe with the post-FNINIT settle ({kind}) reads the control word too soon: {why}', not ok and 'first read' in why, f"events={st['events']}")
# ---- M15 FPU-REDS (contracts section 17, FA-R1 / FA-R2; tests only): the two POST-probe F0h writes, each removed by an image patch (e6 f0 -> 90 90), must FAIL H3 (and FA-R1 H3b).
# The sites are derived from the image: the OUT F0h,AL instructions between fpu_init and fpu_unmask, in address order; exactly two are required (the M9g probe).  A build where
# that does not hold (e.g. -DNO_G_287, one F0h write) cannot carry the patch: COULD-NOT-RUN, never PASS.
cnr = 0
# ---- H5 (v0.95): a timer whose latched count comes back as its high byte twice, as measured on one PB686 (2026-12-29). The count read there moves in steps of
# 257 units (about 107 us), and the first step can come at once. Each of the four waits must still last its time in the A4 table (256, 256, 32, 32 us), wherever in a step it starts.
NEED = (256, 256, 32, 32)
def waits(image_syms, hi):
    global img, syms
    keep, least = (img, syms), []
    img, syms = image_syms
    try:
        for phase in range(0, 108, 6):
            m = mk(); m.hi, m.phase, m.us = hi, phase, 0.4
            st = fpu_model(m); t = []
            a = 0xF0000 + syms['fpu_wt']
            m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: t.append([st['n'], None, rd(m, (R(m, UC_X86_REG_SS) << 4) + R(m, UC_X86_REG_SP), 2)]), None, a, a)
            def back(uc, ad, sz, ud):
                if t and t[-1][1] is None and ad - 0xF0000 == t[-1][2]: t[-1][1] = st['n']
            m.uc.hook_add(UC_HOOK_CODE, back, None, 0xF0000 + syms['fpu_init'], a - 1)
            m.boot(0xF0000 + syms['post_scratch_clear'], max_insn=6_000_000)
            least.append([round(((e or s) - s) * m.us) for s, e, _ in t])
    finally:
        img, syms = keep
    return [min(c) for c in zip(*least)] if all(len(x) == 4 for x in least) else []
ge = lambda w: len(w) == 4 and all(a >= b for a, b in zip(w, NEED))
if 'fpu_wt' not in syms_g:
    cnr += 1; print('COULD-NOT-RUN H5: no fpu_wt in this build')
else:
    w = waits((img_g, syms_g), False); check('H5a an ordinary timer: the four waits last at least 256, 256, 32 and 32 us', ge(w), 'shortest of 18 starts: %s' % w)
    w = waits((img_g, syms_g), True); check('H5b a timer that gives the high byte twice: the same', ge(w), 'shortest of 18 starts: %s' % w)
    w = waits(build(defs + ('-DM19_NO_A4WHI',), board=board), True); RED('H5b without the 257 units (-DM19_NO_A4WHI) a wait can be too short', len(w) == 4 and not ge(w), 'shortest of 18 starts: %s' % w)
lo_, hi_ = syms_g['fpu_init'], syms_g['fpu_unmask']
sites = [lo_ + i for i in range(hi_ - lo_ - 1) if img_g[lo_ + i:lo_ + i + 2] == bytes.fromhex('e6f0')]
if len(sites) != 2:
    for n in ('FA-R1', 'FA-R2'):
        cnr += 1; print(f'COULD-NOT-RUN RED {n} | {len(sites)} OUT F0h sites between fpu_init and fpu_unmask in this build (defs {defs}), the patch needs exactly 2')
else:
    for n, at, what, need_b in (('FA-R1', sites[0], 'the first probe F0h write (after the F1h reset)', True), ('FA-R2', sites[1], 'the second probe F0h write (after a successful probe)', False)):
        mut = bytearray(img_g); mut[at:at + 2] = bytes.fromhex('9090')
        m, st, (flg, eq, a1) = run_post((bytes(mut), syms_g))
        RED(f'{n} {what} removed (F000:{at:04X} e6 f0 -> 90 90): H3 FAILs' + (' and H3b FAILs' if need_b else ''), not h3(m) and (not h3b(m) if need_b else True) and m.w(0xF0) == [0],
            f'F0={m.w(0xF0)} H3={h3(m)} H3b={h3b(m)}')
print(f'FPU-REDS could-not-run: {cnr}')
sys.exit(1 if tally['FAIL'] else (2 if cnr else 0))
