# SPDX-License-Identifier: MIT
"""M15 RESET-MATRIX desk rows (contracts section 18, D79 correction 4) under Unicorn (evidence U: a model of the CPU, the 8042, both 8259s, the RTC and CMOS; NOT iron, NOT 86Box).
Tests only: no ROM byte is changed (the RED rows use existing BUG_* defines or a patched COPY of the image).

    python tests/test_m15_resetmatrix.py [pb686|86box-neat|both] [-D<NAME> ...]        (default both; exit 1 on a FAIL or a RED not caught, 2 on COULD-NOT-RUN)
    FRZ-4: each -D item is a build define applied to every image built and judged (tools/smoke.py --red); "FULL" below then means this run's build with those defines.

PATHS (each starts from a fresh cold POST of the same image, then the path's own "previous session" leaves state behind):
  R1  cold POST to INT 19h.  Its end state IS the expectation for R2 and R3 (derived, never typed).
  R2  Ctrl-Alt-Del: the real chord (1Dh 38h 53h) through the image's INT 09h handler, which jumps to POST; run to INT 19h.
  R3  Setup F10 save and reset: setup_main with a floppy-A edit and Save (keys in the BDA ring), cpu_reset_post's 8042 pulse, the CPU reset, POST to INT 19h.
  R4  286 shutdown re-entry: (a) INT 15h 87h, whose 09h return goes through the CPU reset (the A20 it opened must be closed again: RM-R6); (b) CMOS 0Fh = 0Ah, a CPU reset,
      the jump through 40:67 to a trap (D69: quiet); (c) 0Fh = 05h with a byte waiting in the 8042 (EOI, 287 reset, buffer drained, jump; since M18 SV-12, D172, the PICs are no longer re-programmed: before, "PICs re-programmed").  Expectation: the CALLER's state before the call (derived from the machine), with the path's own named changes only.
  R5  INT 19h restart without POST: INT 19h through the IVT from the state POST handed over, to the INT 18h handler (no boot device in the model).  Expectation: the state before.
  The "previous session" (before R2 and R3): the speed toggled at run time (SPD_CUR fast, the 8042 output port fast, CMOS saved slow; pb686), an armed INT 15h 83h RTC wait
  (PIE on, IRQ8 unmasked, the BIOS wait flag set), the master mask opened, Ctrl/Alt and the 40:96 flags, equipment bit 1 cleared, a marker in the POST scratch.
INVARIANTS: V1 A20 (the model's gate and A20_FLG)  V2 speed shadow vs the 8042 output port (pb686; 86box-neat has no speed line: n/a)  V3 keyboard (command byte, keyboard
  enabled, 8042 output buffer empty, 40:17/40:18/40:96)  V4 PIC masks  V5 FPU (40:10 bit 1, CMOS 14h bit 1, slave IRQ13 mask agree)  V6 RTC (registers A/B, IRQ8 mask, no Atlas
  wait left: RTC_SVA bit 7 and 40:A0)  V7 BDA and private state (private block, the POST scratch, kept fields)  V8 CMOS ownership (pb686: no bit outside the c22_own masks of the
  FULL image changes; on R3 the commit runs while a foreign bit is changed by "the board BIOS"; 86box-neat: n/a, not a foreign-CMOS board).
REDs (each: the cell PASSes on FULL and FAILs on the RED; 'driven both ways'):
  RM-R1 -DBUG_M15_P_NOWARM (the warm re-apply of the speed skipped)            -> V2 FAILs on R2        (pb686 only)
  RM-R2 R3's POST with a late keyboard byte (no BAT, a FAh after the BAT bound, as KBR KB7) and -DBUG_M15_KBR_NODRAIN: the byte stays in the 8042 -> V3 FAILs on R3
  RM-R3 the armed wait's IRQ8 unmask survives R2: POST's slave mask writes removed (a patched copy)             -> V6 FAILs on R2
  RM-R4 -DBUG_SCRATCH_KEPT (POST does not clear its scratch before INT 19h)       -> V7 FAILs on R2
  RM-R5 -DBUG_COMMIT_FOREIGN (a save damages CMOS 12h, which Atlas does not own)  -> V8 FAILs on R3     (pb686 only: the foreign-CMOS board)
  RM-R6 -DBUG_87_NO_A20_RESTORE (the 87h 09h return leaves the A20 it opened)    -> V1 FAILs on R4a
COULD-NOT-RUN cells are reported as such with the reason and the iron / 86Box row that covers them; they never count as PASS."""
import sys, os, re, pathlib, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests'))
from harness import *
from priv import P, PH, PRIV_PHYS
import test_m15_kbr as KB
import test_m13_kbc as K13
import test_setup as TS
from setupnav import SetupNav

import argvdefs
ARGV_DEFS, _ARGS = argvdefs.split(sys.argv[1:])      # FRZ-4: -D items are build defines for EVERY image built here (the FULL-of-this-run expectation, the path image, each RED); the rest keeps its meaning
AP = argvdefs.Applied(ARGV_DEFS, 'test_m15_resetmatrix')
ARG = (_ARGS or ['both'])[0]
BOARDS = ['pb686', '86box-neat'] if ARG == 'both' else [ARG]
PATHS = ('R1', 'R2', 'R3', 'R4a', 'R4b', 'R4c', 'R5')
INV = ('V1', 'V2', 'V3', 'V4', 'V5', 'V6', 'V7', 'V8')
tally = collections.Counter()
TABLE = {}


def rd(m, a, n=1): return int.from_bytes(m.mem(a, n), 'little')
def wr(m, a, v, n=1): m.uc.mem_write(a, int(v).to_bytes(n, 'little'))


class RMM(KB.KBRM):
    """KBRM (8042 with command byte, output port, output buffer, keyboard) + B1M's port 61h / A20 aliasing, with the 8259 initialisation sequence modelled: ICW1 clears the mask
    (as the chip does) and the next two or three writes to the odd port are ICW2-ICW4, not masks."""
    def __init__(s, *a, neat=False, **k):
        s.icw = {0x21: 0, 0xA1: 0}
        s.neat, s.nidx, s.n6f = neat, 0, {0x61: 0x45, 0x62: 0x3C, 0x64: 0x20, 0x65: 0x0E, 0x6A: 0x80, 0x6B: 0x6B, 0x6C: 0x10, 0x6F: 0x62}      # power-on values as in tests/test_neat.py, except 6Fh; 86box-neat: the C&T NEAT 6Fh A20 force-low bit, as tests/test_m9b.py models it (reset value 62h)
        s.under = {}
        super().__init__(*a, **k)
        s.uc.hook_add(UC_HOOK_MEM_WRITE, s._put, None, 0x100000, 0x10FFEF)
    def a20_eff(s):
        """the A20 line as the bus sees it: the 8042 key gate, OR (NEAT) 6Fh bit 1 clear (86Box's semantics, test_m9b)"""
        return bool(s.a20 or (s.neat and not s.n6f.get(0x6F, 0) & 2))
    def _alias(s, uc, access, addr, size, value, ud):
        """memory follows the same line: the NEAT code measures the gate through RAM (2026-12-26)"""
        if not s.a20_eff():
            for i in range(addr, addr + size): s.under.setdefault(i, bytes(uc.mem_read(i, 1)))
            uc.mem_write(addr, bytes(uc.mem_read(addr - 0x100000, size)))
        else: s._put(uc)
    def _put(s, uc, *a):
        """a look through a closed gate changes nothing on a real board: what 100000h on really holds comes back when the gate is open"""
        if s.under and s.a20_eff():
            for i, v in s.under.items(): uc.mem_write(i, v)
            s.under = {}
    def _in(s, uc, port, size, ud):
        if s.neat and port in (0x22, 0x23):
            return s.nidx if port == 0x22 else s.n6f.get(s.nidx, 0)
        return super()._in(uc, port, size, ud)
    def _out(s, uc, port, size, val, ud):
        v = val & 255
        if s.neat and port == 0x22: s.nidx = v; return
        if s.neat and port == 0x23: s.n6f[s.nidx] = (v & 0xE6) if s.nidx == 0x6F else v; return
        if port in (0x20, 0xA0) and v & 0x10:                 # ICW1
            s.icw[port + 1] = 3 if v & 1 else 2               # ICW2, ICW3 (cascade), ICW4 if IC4
            s.imr[port + 1] = 0
            s.pw.append((port, v)); return
        if port in (0x21, 0xA1) and s.icw[port]:
            s.icw[port] -= 1; s.pw.append((port, v)); return
        return super()._out(uc, port, size, val, ud)


BUILDS, BOARD_OF = {}, {}
def B(board, defs=()):
    k = (board, tuple(defs))
    if k not in BUILDS:
        BUILDS[k] = build(AP.defs(defs), board=board)
        BOARD_OF[id(BUILDS[k][1])] = board
        AP.note(BUILDS[k][0], board, AP.defs(defs), base=not defs)
    return BUILDS[k]


RTC_A = {}
def rtc_a(Bd):
    """the Register A value the image itself writes when the RTC lost power (a cold POST with 0Dh bit 7 clear): the value a running RTC holds.  The harness default (00h, divider
    stopped) is not a state any RTC is in, and an armed wait changing its rate bits from 0 would look like a reset-path defect.  Derived, never typed."""
    k = id(Bd[0])
    if k not in RTC_A:
        c = KB.cmos_b1(False); c[0x0D] = 0
        m = RMM(Bd[0], Bd[1], c, port=0x49, ram_kb=2048, neat=BOARD_OF.get(id(Bd[1])) == '86box-neat')
        if 'mon_window' in Bd[1]: m.uc.mem_write(0xF0000 + Bd[1]['mon_window'], bytes([0xC3]))
        m.uc.mem_write(0xF0000 + Bd[1]['post_setup_hook'], bytes([0xC3])); m.add_card(0x3D4); m.syms = Bd[1]
        KB.post(m)
        RTC_A[k] = m.cmos[0x0A]
    return RTC_A[k]


def cmos_start(ra=None):
    c = KB.cmos_b1(False)
    if ra is not None: c[0x0A] = ra
    c[0x34] &= ~1                                             # saved speed: slow (the previous session toggled to fast at run time)
    c[0x12] = 0x2F                                            # a foreign byte with bits set, so a save that zeroes it is visible (RM-R5)
    fix_sums(c)
    return c


def mk(Bd, cmos=None, ra=None):
    img, syms = Bd
    m = RMM(img, syms, bytearray(cmos) if cmos is not None else cmos_start(ra), port=0x49, ram_kb=2048, neat=BOARD_OF.get(id(syms)) == '86box-neat')
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    m.add_card(0x3D4)
    m.syms = syms
    return m


def run_to(m, pc, until, max_insn=200_000_000, resets=40):
    """emu from linear pc to linear until, following 8042 / shutdown CPU resets (RAM kept), as harness.boot does"""
    uc, n = m.uc, 0
    while True:
        m.reset_req = False
        try:
            uc.emu_start(pc, until, 0, max_insn)
        except UcError as e:
            m.err = str(e); return False
        if m.reset_req and n < resets:
            m.reset(); pc = 0xFFFF0; n += 1; continue
        return (uc.reg_read(UC_X86_REG_CS) << 4) + uc.reg_read(UC_X86_REG_EIP) == until


def cold(Bd, cmos=None, ra=None):
    m = mk(Bd, cmos, ra)
    KB.post(m)
    return m


def snap(m):
    s = m.syms
    return dict(a20=m.a20_eff(), a20flg=rd(m, PH('A20_FLG')), spd=rd(m, PH('SPD_CUR')), port=m.port, cb=m.cmdbyte, kbd_off=m.kbd_off, q=list(m.q), qf4=getattr(m, 'q_at_f4', None),
                b17=rd(m, 0x417), b18=rd(m, 0x418), b96=rd(m, 0x496), m21=m.imr[0x21], a1=m.imr[0xA1], eq1=rd(m, 0x410) >> 1 & 1, c14=m.cmos[0x14] >> 1 & 1,
                ra=m.cmos[0x0A], rb=m.cmos[0x0B], sva=rd(m, PH('RTC_SVA')), rtcflg=rd(m, 0x4A0), priv=bytes(m.mem(PRIV_PHYS, 0x400)), bda=bytes(m.mem(0x400, 0x100)),
                cmos=bytes(m.cmos[:64]), pc=(m.uc.reg_read(UC_X86_REG_CS) << 4) + m.uc.reg_read(UC_X86_REG_EIP))


def int_vec(m, n): return rd(m, n * 4 + 2, 2) * 16 + rd(m, n * 4, 2)


def soft_int(m, n, until, regs=(), fl=0x0202):
    """INT n through the IVT with a return frame to the harness's IRET stub; run until `until` (linear)"""
    uc = m.uc
    for r, v in ((UC_X86_REG_SS, 0x30), (UC_X86_REG_SP, 0x100 - 6), (UC_X86_REG_DS, 0x40)) + tuple(regs):
        uc.reg_write(r, v)
    uc.mem_write(0x300 + 0x100 - 6, m.stub.to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little') + fl.to_bytes(2, 'little'))
    uc.reg_write(UC_X86_REG_CS, rd(m, n * 4 + 2, 2))
    return run_to(m, int_vec(m, n), until)


def previous_session(m):
    """the state a running system leaves before R2 / R3 (derived controls in the report show each item really was dirty)"""
    s = m.syms
    if 'spd_apply' in s:                                       # pb686: the chord toggled to fast at run time; CMOS still says slow
        wr(m, PH('SPD_CUR'), 0x84); m.port |= 4
    flag = 0x9000
    wr(m, flag, 0)
    m.uc.reg_write(UC_X86_REG_ES, 0); m.uc.reg_write(UC_X86_REG_BX, flag)
    soft_int(m, 0x15, 0xF0000 + m.stub, ((UC_X86_REG_AX, 0x8300), (UC_X86_REG_CX, 0x00FF), (UC_X86_REG_DX, 0xFFFF), (UC_X86_REG_ES, 0), (UC_X86_REG_BX, flag)))
    m.imr[0x21] = 0x00                                        # a program opened every master line
    m.a20 = True; m.port |= 2; m.n6f[0x6F] &= ~2              # ... and A20 (HIMEM style: the 8042 gate, and the NEAT 6Fh bit)
    wr(m, 0x496, rd(m, 0x496) | 0x02)                         # an E0 prefix pending (40:96 bit 1)
    wr(m, 0x410, rd(m, 0x410) & ~2, 2)                        # equipment bit 1 cleared by a program
    wr(m, PRIV_PHYS + P['PS_HI'] - 1, 0x5A)                   # a marker in the POST scratch
    return snap(m)


def chord(m):
    """Ctrl, Alt, Del make codes through the image's INT 09h; the last one jumps to POST: run to INT 19h"""
    fin = 0xF0000 + m.syms['int19']
    for sc in (0x1D, 0x38):
        m.q.append(sc)
        if not soft_int(m, 9, 0xF0000 + m.stub): return False
    m.q.append(0x53)
    return soft_int(m, 9, fin)


def r3_setup_save(m, keys):
    """Setup with `keys` in a BDA ring (test_setup's layout), from the machine as POST left it, to cpu_reset_post's pulse; then the CPU reset and POST to INT 19h"""
    uc, syms = m.uc, m.syms
    ring, end = 0x100, 0x100 + 2 * 48
    for off, v in ((0x1A, ring), (0x80, ring), (0x82, end)):
        wr(m, 0x400 + off, v, 2)
    for i, k in enumerate(keys):
        wr(m, 0x400 + ring + 2 * i, k, 2)
    wr(m, 0x41C, ring + 2 * len(keys), 2)
    m.reset_req = False
    try:
        m.call('setup_main', max_insn=60_000_000)
    except UcError as e:
        m.err = str(e); return False
    if not m.reset_req:
        return False
    m.reset()
    return run_to(m, 0xFFFF0, 0xF0000 + syms['int19'])


def foreign_flip(m, own):
    """at every cmos_commit entry: 'the board BIOS' changes every register 10h-2Dh Atlas owns no bit of (from the FULL image's c22_own: XOR 50h); returns the record.
    The commit must leave those bytes as the board BIOS just made them (C22: foreign bits are taken from CMOS as it is NOW)."""
    regs = [r for r in sorted(own) if own[r] == 0 and 0x10 <= r < 0x2E]
    rec = {}
    if not regs: return rec
    def h(uc, a, sz, ud):
        for r in regs: m.cmos[r] ^= 0x50
        rec['regs'] = regs; rec['ref'] = bytes(m.cmos[:64])
    m.uc.hook_add(UC_HOOK_CODE, h, None, 0xF0000 + m.syms['cmos_commit'], 0xF0000 + m.syms['cmos_commit'])
    return rec


def owned_masks(Bd):
    img, syms = Bd
    if 'c22_own' not in syms: return None
    o = syms['c22_own']
    return {r: img[o + r - 0x0E] for r in range(0x0E, 0x40)}


# ---------------------------------------------------------------------------------------------------- the invariants
PS_LO, PS_HI = P['PS_LO'], P['PS_HI']
WARM_DEFINED = {P['MT_STAT'], P['MT_KB'], P['MT_KB'] + 1}     # the memory-test record says what THIS boot did: a warm POST skips the test (MT_STAT 3, MT_KB 0), priv.inc


def cells(path, e, g, ctx):
    """-> {V: (verdict, why)}; e = expected state, g = got state, ctx = path facts.  verdicts: PASS FAIL N/A COULD-NOT-RUN"""
    out = {}
    def put(v, ok, why): out[v] = ('PASS' if ok else 'FAIL', why)
    # V1
    put('V1', g['a20'] == e['a20'] and g['a20flg'] == e['a20flg'] == 0, 'gate %s A20_FLG %d (expected gate %s, flag 0)' % (g['a20'], g['a20flg'], e['a20']))
    # V2
    if not ctx['speed']:
        out['V2'] = ('N/A', 'no CPU speed line on this board (ATLAS_SPEED_CTL is pb686 only): SPD_CUR is not used')
    else:
        put('V2', g['spd'] == e['spd'] and bool(g['spd'] & 4) == bool(g['port'] & 4) and (g['port'] & 4) == (e['port'] & 4),
            'SPD_CUR %02X port %02X (expected SPD_CUR %02X, port bit 2 %d, shadow == port)' % (g['spd'], g['port'], e['spd'], e['port'] >> 2 & 1))
    # V3
    # 2026-10-26: also the output buffer when POST enables the keyboard (F4h), as test_m15_kbr KB4/KB7 (afd3160): SV-03's kb_id (1f21330) reads the keyboard ID
    # after kbr_post and takes a late byte, so an empty buffer at INT 19h no longer shows that KBR drained it. Superseded: the buffer at INT 19h only.
    put('V3', g['cb'] == e['cb'] and not g['kbd_off'] and not g['q'] and g['qf4'] in (None, []) and (g['b17'], g['b18'], g['b96']) == (e['b17'], e['b18'], e['b96']),
        'command byte %s, keyboard off %s, output buffer %s (at F4h %s), 40:17/18/96 %02X/%02X/%02X (expected %s, False, [], %02X/%02X/%02X)' % (
            g['cb'], g['kbd_off'], [hex(x) for x in g['q']], g['qf4'], g['b17'], g['b18'], g['b96'], e['cb'], e['b17'], e['b18'], e['b96']))
    # V4
    if ctx.get('v4') == 'n/a':
        out['V4'] = ('N/A', ctx['v4why'])
    else:
        put('V4', (g['m21'], g['a1']) == (e['m21'], e['a1']), 'masks %02X/%02X (expected %02X/%02X)' % (g['m21'], g['a1'], e['m21'], e['a1']))
    # V5
    put('V5', (g['eq1'], g['c14']) == (e['eq1'], e['c14']) and g['eq1'] == g['c14'] and (g['eq1'] == (0 if g['a1'] & 0x20 else 1) or ctx.get('irq13_free')),
        '40:10 bit 1 = %d, CMOS 14h bit 1 = %d, IRQ13 %s (expected %d/%d)' % (g['eq1'], g['c14'], 'masked' if g['a1'] & 0x20 else 'open', e['eq1'], e['c14']))
    # V6
    put('V6', (g['ra'], g['rb'], g['a1'] & 1) == (e['ra'], e['rb'], e['a1'] & 1) and not g['sva'] & 0x80 and g['rtcflg'] == e['rtcflg'],
        'RTC A %02X B %02X IRQ8 %s RTC_SVA %02X 40:A0 %02X (expected A %02X B %02X IRQ8 %s 40:A0 %02X)' % (
            g['ra'], g['rb'], 'masked' if g['a1'] & 1 else 'OPEN', g['sva'], g['rtcflg'], e['ra'], e['rb'], 'masked' if e['a1'] & 1 else 'OPEN', e['rtcflg']))
    # V7
    skip = ctx.get('priv_skip', set())
    pb = ctx.get('priv_bits', {})
    dp = [i for i in range(0x400) if (g['priv'][i] ^ e['priv'][i]) & ~pb.get(i, 0) & 0xFF and i not in skip]
    db = [i for i in range(0x100) if g['bda'][i] != e['bda'][i] and i not in ctx.get('bda_skip', set())]
    put('V7', not dp and not db, 'private bytes differing %s; BDA bytes differing %s%s' % (['%03X' % i for i in dp[:12]], ['40:%02X' % i for i in db[:12]],
        ' (declared path-defined: %s)' % sorted('%03X' % i for i in skip) if skip else ''))
    # V8
    own = ctx.get('own')
    if own is None:
        out['V8'] = ('N/A', 'not a foreign-CMOS board (no c22_own table: Atlas owns every CMOS byte here; contracts section 6 applies to ATLAS_FOREIGN_CMOS)')
    else:
        ref = ctx['cmos_ref']
        bad = ['%02X:%02X' % (r, (ref[r] ^ g['cmos'][r]) & ~own[r] & 0xFF) for r in range(0x10, 0x40) if r not in (0x2E, 0x2F, 0x3E, 0x3F) and (ref[r] ^ g['cmos'][r]) & ~own[r] & 0xFF]
        put('V8', not bad and g['cmos'][0x0F] == 0, 'bits outside the owned masks changed (reg:bits) %s; 0Fh = %02X%s' % (bad or 'none', g['cmos'][0x0F], ctx.get('v8note', '')))
    return out


# ---------------------------------------------------------------------------------------------------- the paths
def path_run(board, path, defs=(), patch=None, extra=None):
    """-> (cells, controls) for one path on one build.  The expectation comes from the FULL image's cold POST (R1-R3) or from the machine before the path (R4, R5)."""
    full = B(board)
    Bd = B(board, defs)
    if patch:
        Bd = (patch(bytes(Bd[0]), Bd[1]), Bd[1])
    RA = rtc_a(full)
    exp_m = cold(full, ra=RA)
    E = snap(exp_m)
    own = owned_masks(full)
    ctx = dict(speed='spd_apply' in full[1], own=own, cmos_ref=E['cmos'])
    ctl = {}
    m = cold(Bd, ra=RA)
    if not m.reached:
        return {v: ('FAIL', 'the cold POST did not reach INT 19h') for v in INV}, ctl
    if path == 'R1':
        return cells(path, E, snap(m), ctx), ctl
    if path == 'R2':
        pre = previous_session(m)
        if extra: extra(m)
        ctl = dict(spd=pre['spd'], port_fast=bool(pre['port'] & 4), irq8=('open' if not pre['a1'] & 1 else 'masked'), pie=bool(pre['rb'] & 0x40), rtcflg=pre['rtcflg'], m21=pre['m21'])
        ok = chord(m)
        if not ok:
            return {v: ('FAIL', 'the chord did not reach INT 19h (%s)' % getattr(m, 'err', '')) for v in INV}, ctl
        ctx['priv_skip'] = WARM_DEFINED
        ctx['priv_bits'] = {P['KBC_OUT']: 0x04}            # KBC_OUT is the output port as THIS POST read it; its bit 2 is the previous session's speed (A1 takes bit 2 from SPD_CUR, V2)
        ctx['bda_skip'] = set(range(0x50, 0x60))           # cursor positions: the screen, not machine state
        return cells(path, E, snap(m), ctx), ctl
    if path == 'R3':
        pre = previous_session(m)
        if extra: extra(m)
        rec = foreign_flip(m, own) if own else {}
        ctl = dict(spd=pre['spd'], irq8=('open' if not pre['a1'] & 1 else 'masked'), q=list(m.q))
        ok = r3_setup_save(m, SetupNav().keys('Floppy A: drive type') + [TS.RT] + TS.SAVE)
        if not ok:
            return {v: ('FAIL', 'Setup save did not reach the reset and INT 19h (%s)' % getattr(m, 'err', '')) for v in INV}, ctl
        g = snap(m)
        # R3's expectation: a cold POST of the FULL image from the CMOS the save left (the edit legitimately changes the floppy type, the equipment word, ...)
        E = snap(cold(full, cmos=bytes(m.cmos)))
        ctx['priv_skip'] = set()
        ctx['priv_bits'] = {P['KBC_OUT']: 0x04}
        ctx['bda_skip'] = set(range(0x50, 0x60))
        if own:
            if 'ref' not in rec:
                return dict(cells(path, E, g, ctx), V8=('COULD-NOT-RUN', 'cmos_commit never ran')), ctl
            ctx['cmos_ref'] = rec['ref']; ctx['v8note'] = '; the commit ran with %d foreign registers (%s) changed by the board BIOS at its entry' % (len(rec['regs']), ' '.join('%02X' % r for r in rec['regs']))
        ctl['edit'] = '10h %02X -> %02X' % (pre['cmos'][0x10], g['cmos'][0x10])
        c = cells(path, E, g, ctx)
        # R3's CMOS is legitimately different (the edit, and the foreign change): V7/V8 compare against the commit snapshot; the RTC/A20/keyboard/PIC/FPU cells against R1
        return c, ctl
    if path == 'R4a':
        pre = snap(m)
        ok = K13.go87(m)
        g = snap(m)
        ctx['priv_skip'] = set(); ctx['bda_skip'] = set(range(0x67, 0x6B)) | set(range(0x6C, 0x71))     # 40:67 the resume address the 87h path stores; the timer ticks
        ctx['cmos_ref'] = pre['cmos']; ctx['irq13_free'] = False
        ctl = dict(moved=ok, a20_during='opened by 87h, gate closed before the call: %s' % (not pre['a20']))
        if not ok:
            return {v: ('FAIL', 'INT 15h 87h did not return (%s)' % getattr(m, 'err', '')) for v in INV}, ctl
        return cells(path, pre, g, ctx), ctl
    if path in ('R4b', 'R4c'):
        code = 0x0A if path == 'R4b' else 0x05
        m.a20 = True; m.port |= 2; m.n6f[0x6F] &= ~2             # the caller had opened A20 (8042 gate and, on the NEAT, 6Fh) and masked things its own way
        m.imr[0x21], m.imr[0xA1] = 0x5A, 0xA5
        trap = 0x9100
        m.uc.mem_write(trap, b'\xEB\xFE')
        wr(m, 0x467, trap, 2); wr(m, 0x469, 0, 2)
        m.cmos[0x0F] = code
        if code == 5: m.q.append(0x9C)                          # 05h: a byte waits in the 8042 (its contract drains it, bounded)
        pre = snap(m)
        m.reset()
        ok = run_to(m, 0xFFFF0, trap)
        g = snap(m)
        ctx['priv_skip'] = set(); ctx['bda_skip'] = set(range(0x6C, 0x71))
        ctx['cmos_ref'] = pre['cmos']; ctx['irq13_free'] = True
        ctl = dict(reached_trap=ok, code='%02Xh' % code)
        if code == 5:     # 05h's own contract (at.asm .s5, M14 A3): the 287 reset and the 8042 output buffer emptied.  M18 SV-12 (D172, AR-7): the 8259s are no longer
            # re-programmed, so V4 (PIC masks) is compared again: the caller's 5Ah/A5h must come back.  [Superseded 2026-10-25: V4 was 'n/a' here, "05h re-programs both
            # 8259s and masks every IRQ by its contract"; -DM18_NO_SV12 builds that and tests/test_m14_g2.py A3 is its RED]
            pre = dict(pre, q=[])
        if not ok:
            return {v: ('FAIL', 'the 0Ah jump did not reach 40:67 (%s)' % getattr(m, 'err', '')) for v in INV}, ctl
        pre = dict(pre, cmos=bytes(pre['cmos'][:0x0F]) + b'\0' + bytes(pre['cmos'][0x10:]))    # 0Fh is consumed by the dispatcher (its contract): expected 00h
        return cells(path, pre, g, ctx), ctl
    if path == 'R5':
        pre = snap(m)
        t18 = int_vec(m, 0x18)
        ok = soft_int(m, 0x19, t18)
        g = snap(m)
        ctx['priv_skip'] = set(i for i in range(0x400) if pre['priv'][i] != g['priv'][i] and i in R5_FIELDS())
        ctx['bda_skip'] = set(range(0x6C, 0x71)) | set(range(0x3E, 0x49)) | {0x74}     # timer ticks; the diskette (40:3E-48) and fixed-disk (40:74) status of the INT 13h calls INT 19h makes
        ctx['cmos_ref'] = pre['cmos']
        ctl = dict(reached_int18=ok)
        if not ok:
            return {v: ('FAIL', 'INT 19h did not reach INT 18h (%s)' % getattr(m, 'err', '')) for v in INV}, ctl
        return cells(path, pre, g, ctx), ctl
    raise ValueError(path)


def R5_FIELDS():
    """private fields INT 19h and the INT 13h calls it makes own (priv.inc names: the boot order, the drive state of the disk services), each byte of each"""
    names = ('BOOT_ORD', 'BOOT_EXT', 'FD_INIT', 'FD_TYPEA', 'HD_CUR', 'AT_SHIFT', 'AT_CUR', 'AT_CHG', 'FD_RTRY', 'FD_MST', 'GW_CYL')
    out = set()
    for n in names:
        if n in P:
            out |= set(range(P[n], P[n] + (10 if n == 'GW_CYL' else 4 if n == 'FD_MST' else 2)))
    return out


def run(board):
    for path in PATHS:
        c, ctl = path_run(board, path)
        TABLE[(board, path)] = c
        for v in INV:
            verdict, why = c[v]
            key = 'PASS' if verdict == 'PASS' else 'FAIL' if verdict == 'FAIL' else verdict
            tally[key] += 1
            print('%-13s %-10s %-4s %s | %s' % (verdict, board, path, v, why[:300]))
        if ctl: print('              control %s %s: %s' % (board, path, ctl))


# ---------------------------------------------------------------------------------------------------- REDs
def next_global(syms, a):
    return min((v for k, v in syms.items() if '.' not in k and v > a), default=0x10000)


def patch_post_slave_mask(img, syms):
    """inside POST (`entry` to the next global symbol): every 'mov al,FFh; out 21h,al; out A1h,al' keeps the master write and loses the slave one; None if there is no site"""
    lo, hi = syms['entry'], next_global(syms, syms['entry'])
    pat = bytes.fromhex('b0ffe621e6a1')
    hits = [i for i in range(lo, hi - 5) if img[i:i + 6] == pat]
    if not hits: return None
    b = bytearray(img)
    for h in hits: b[h + 4:h + 6] = bytes.fromhex('9090')
    return bytes(b)


def late_byte(m):
    """R3's POST: the keyboard answers the reset with FAh only (no BAT) and a late FAh lands at kbr_post.none (after the BAT bound), as test_m15_kbr KB7.  POST's own drains
    are several deep (cpu_reset_post, the 8042 self-test drain, KBR's): a byte waiting at the reset itself is consumed by any of them, so the RED stimulus is the late one."""
    m.reset_reply = [0xFA]
    m.q_at_f4 = None                                    # judge R3's own F4h, not the cold POST's
    a = 0xF0000 + m.syms['kbr_post.none']
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: m.q.append(0xFA), None, a, a)


REDS = (
    ('RM-R1', 'pb686-only', 'R2', 'V2', ('-DBUG_M15_P_NOWARM',), None, None, 'the warm re-apply of the saved speed skipped'),
    ('RM-R2', 'all', 'R3', 'V3', ('-DBUG_M15_KBR_NODRAIN',), None, late_byte, 'a late keyboard byte left in the 8042 output buffer (KBR drain removed)'),
    ('RM-R3', 'all', 'R2', 'V6', (), patch_post_slave_mask, None, "POST's slave mask-all writes removed: IRQ8 left open after the armed wait and R2"),
    ('RM-R4', 'all', 'R2', 'V7', ('-DBUG_SCRATCH_KEPT',), None, None, 'POST does not clear its scratch before INT 19h'),
    ('RM-R5', 'pb686-only', 'R3', 'V8', ('-DBUG_COMMIT_FOREIGN',), None, None, 'a save damages CMOS 12h, which Atlas does not own'),
    ('RM-R6', 'all', 'R4a', 'V1', ('-DBUG_87_NO_A20_RESTORE',), None, None, 'the 87h 09h return leaves the A20 it opened'),
)


def reds(board):
    for rid, where, path, v, defs, patch, extra, what in REDS:
        if where == 'pb686-only' and board != 'pb686':
            print('N/A           %-10s %s %s %s: %s (the defect class needs %s)' % (board, rid, path, v, what, 'a speed line' if rid == 'RM-R1' else 'a foreign-CMOS board')); continue
        g, _ = path_run(board, path, (), None, extra)                      # GREEN with the same stimulus
        if patch:
            img, syms = B(board, defs)
            if patch(img, syms) is None:
                tally['COULD-NOT-RUN'] += 1
                print('COULD-NOT-RUN %-10s %s: the image patch found no site in this build' % (board, rid)); continue
        r, _ = path_run(board, path, defs, patch, extra)
        ok = g[v][0] == 'PASS' and r[v][0] == 'FAIL'
        tally['CAUGHT' if ok else 'NOT-CAUGHT'] += 1
        print('%-13s %-10s %s %s %s on %s (%s): FULL %s, RED %s | %s' % ('PASS RED' if ok else 'FAIL RED', board, rid, v, path, ' '.join(defs) + (' + patch' if patch else ''), what, g[v][0], r[v][0], r[v][1][:200]))


def info_rate(board):
    """RM-I1 (INFO, not a gate): a caller's NON-default periodic rate, an armed Atlas 83h wait, then Ctrl-Alt-Del.  RTCCLN restores the rate when ITS wait ends or is cancelled;
    a reset is neither, and POST keeps Register A of a valid RTC as found.  Printed so the contract owner can decide whether R2 owes the caller's rate back."""
    Bd = B(board)
    ra = rtc_a(Bd) & 0xF0 | 0x03                                # the image's own power-loss value with rate 3 instead of its rate bits
    m = cold(Bd, ra=ra)
    a0 = m.cmos[0x0A]; previous_session(m); a1 = m.cmos[0x0A]; chord(m)
    print('INFO          %-10s RM-I1 caller rate: Register A %02X at the cold POST, %02X while the Atlas 83h wait is armed, %02X after R2 (B %02X): %s' % (
        board, a0, a1, m.cmos[0x0A], m.cmos[0x0B], "the caller's rate is NOT restored by a reset during an armed wait (open contract question)" if m.cmos[0x0A] != a0 else 'restored'))


NOT_HERE = (
    "R1, R2, R5 on iron: the PB686 bench rows (contracts 18 'Iron'); R3 on iron is a CMOS write (the owner's word); R4 on iron is reached by MEMSOAK and ATLTEST T16",
    'the model is not a real 8042 (D8742 / Phoenix firmware NOT MEASURED), delivers no IRQs (IRQ1 / IRQ8 timing), and its RTC is a byte array: 86Box rows and the bench cover those',
)


if __name__ == '__main__':
    for bd in BOARDS:
        run(bd)
        reds(bd)
        info_rate(bd)
    print()
    print('RESET-MATRIX (Unicorn, evidence U)   ' + '  '.join('%-4s' % v for v in INV))
    for (bd, path), c in TABLE.items():
        print('%-10s %-4s                      ' % (bd, path) + '  '.join('%-4s' % {'PASS': 'PASS', 'FAIL': 'FAIL', 'N/A': 'n/a', 'COULD-NOT-RUN': 'CNR'}[c[v][0]] for v in INV))
    for x in NOT_HERE:
        print('NOT COVERED HERE:', x)
    _v = AP.verdict()
    if _v is not None:                      # FRZ-4: only when the command line gave build defines (the FULL run prints no extra line)
        print('%-13s IDENT | %s' % ('PASS' if _v[0] else 'FAIL', _v[1]))
        tally['PASS' if _v[0] else 'FAIL'] += 1
    print('RESULT %s' % dict(tally))
    sys.exit(1 if tally['FAIL'] or tally['NOT-CAUGHT'] else (2 if tally['COULD-NOT-RUN'] else 0))
