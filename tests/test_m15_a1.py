# SPDX-License-Identifier: MIT
"""M15 A1 (D77): the PB686 CPU speed toggle, under Unicorn (evidence U: a model of the CPU and of the 8042; NOT iron, NOT 86Box).
Iron (corrected 2026-10-21): this code ran on the PB686 on 2026-10-18/19 in release candidate 68be871 (docs/M15-IRON-2026-10-18.md): D107 item 6, the speed chord,
PASS (SPD_CUR 84h, 80h, 84h; `BK R 0` 21.5 s, 29.3 s, 21.5 s); and finding IRON-M15-S1, under HIMEM the CPU runs fast while SPD_CUR says slow (cause inferred: HIMEM's
own output-port writes). Groups S, R and C model only the BIOS's own D1h writes, never a third party's; group T (added in M17, 2026-10-21) models a third-party
output-port write, so S1 is now modelled on the desk (still not reproduced on iron).
(Superseded 2026-10-21: "this code has never run on hardware".)
Usage: python tests/test_m15_a1.py [GROUP ...]     groups S R C P U T N (one per commit; T added in M17 for a third-party output-port write; no argument: every group; builds pb686, 86box-neat and the RED / fallback builds itself)
Exit 1 if a good-build check fails or a RED build / the fallback image is NOT caught.

What the iron record says (MEASURED on the PB686, results\\pb686-iron-2026-10-12\\speed\\tier-0 and tier-2 README.md) and this file builds on:
  output-port bit 2 is the CPU speed line (set = 12 MHz fast, clear = 8 MHz slow, loop ratio 1.565); a plain D1h write moves it both ways; E5h / E8h change nothing visible and are
  never sent; the chord Ctrl+Alt+keypad-minus reaches the BIOS as scan code 4Ah and nothing acted on it; kbc_a20 rebuilt the byte from the POST copy, so any A20 call reverted a
  speed change (H-9); a warm reset restores fast because POST rewrites the port. The model KM (tests/test_m13_kbc.py) is an 8042 with an output port and a keyboard queue: it cannot
  show the speed LINE, only the BYTES written to the port; polarity and effect are iron questions.

Groups (one logical commit each; the RED / fallback switches are listed with each group's checks):
  S  speed shadow (SPD_CUR): kbc_a20 takes bit 2 of its write from the current speed once one is set, not from the POST copy
  R  speed set routine kbc_speed: D1h + data + FFh, bounded waits, bits 0/4/6/7 set, A20 as it is, shadow updated, CF and no change on failure
  C  chord handler in INT 09h
  P  POST apply of CMOS 34h bit 0, the lost-power default, the warm boot
  U  Setup speed field on CMOS 34h bit 0, the narrow C2.2 (cmos_commit), the write trap on 33h-37h, the defaults rule
  N  byte identity: the 86box-neat image and the pb686 -DM15_NO_A1 -DM15_NO_B3 image equal the M14 baseline image, built from git exports (HEAD must be committed: the test builds HEAD)
"""
import sys, os, collections, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, 'tests')
from harness import *
from priv import P, PH, PRIV_PHYS
import test_m13_kbc as K13            # the 8042 / keyboard model KM, mk(), post(), int15() (importing runs no test: its main is guarded)

tally = collections.Counter()      # good-build lines only: PASS / FAIL. RED and fallback builds are judged by their own lines (PASS RED / FAIL RED, PASS FALLBACK)
KIND = ['good']                    # 'good' while the candidate builds are judged; 'other' while a RED or fallback build runs (its failing lines are the evidence, not errors)
def check(name, ok, msg=''):
    ok = bool(ok)
    if KIND[0] == 'good':
        tally['PASS' if ok else 'FAIL'] += 1
        print('PASS' if ok else 'FAIL', name, '|', str(msg)[:420])
    else:
        print('     (%s) %s' % ('holds' if ok else 'fails', name), '|', str(msg)[:300])
    return ok
def rd(m, a, n=2): return int.from_bytes(m.mem(a, n), 'little')
def wr(m, a, v, n=2): m.uc.mem_write(a, int(v).to_bytes(n, 'little'))
def spd(m): return rd(m, PH('SPD_CUR'), 1)
def sst(m): return rd(m, PH('SPD_ST'), 1)

BUILDS = {}
def B(defs=(), board='pb686'):
    board = {'neat': '86box-neat'}.get(board, board)
    k = (tuple(defs), board)
    if k not in BUILDS:
        BUILDS[k] = build(tuple(defs), board=board)
    return BUILDS[k]

class KM2(K13.KM):
    """KM + an input-buffer-full model: ibf_at = None (never full), n = full once n bytes were written to ports 60h / 64h since the counter was last read as n0 (callers set ibf_at = m.nwrites + stage)"""
    def __init__(s, *a, **k):
        s.ibf_at, s.nwrites = None, 0
        super().__init__(*a, **k)
    def _in(s, uc, port, size, ud):
        v = super()._in(uc, port, size, ud)
        if port == 0x64 and s.ibf_at is not None and s.nwrites >= s.ibf_at: v |= 2
        return v
    def _out(s, uc, port, size, val, ud):
        if port in (0x60, 0x64): s.nwrites += 1
        return super()._out(uc, port, size, val, ud)

def mk2(Bd, port=0x49, cmos=None, answer_d0=True):
    img, syms = Bd
    from memmodel import cmos_b1
    m = KM2(img, syms, cmos if cmos is not None else cmos_b1(False), port=port, answer_d0=answer_d0, ram_kb=2048)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    m.add_card(0x3D4)
    m.syms = syms
    m.post_com = bytearray()                                  # every POST character, as COM1 gets it
    a = 0xF0000 + syms['post_mirror']
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: m.post_com.append(uc.reg_read(UC_X86_REG_AX) & 255), None, a, a)
    return m

def marker_rom():
    """a 2 KB option ROM for C8000 (phase 2 of the scan): its init sends the 8042 command EEh (echo: harmless to the model) so the log shows WHEN the general ROMs ran"""
    rom = bytearray(2048)
    rom[0:3] = bytes([0x55, 0xAA, 4])
    rom[3:8] = bytes([0xB0, 0xEE, 0xE6, 0x64, 0xCB])          # mov al, 0EEh / out 64h, al / retf
    rom[2047] = (-sum(rom)) & 255
    return bytes(rom)

def booted(defs=(), port=0x49, cmos=None, optrom=False, max_insn=150_000_000, preload=(), **kw):
    """cold POST to INT 19h on the 8042 model, the monitor and Setup hooks stubbed out"""
    m = mk2(B(defs), port=port, cmos=cmos, **kw)
    if optrom: m.extra.append((0xC8000, marker_rom()))
    for a, b in preload: m.extra.append((a, bytes(b)))      # RAM garbage in the private block before the cold reset (Unicorn RAM starts as zeros: a test that never preloads cannot see a field read uninitialised)
    m = K13.post(m, max_insn=max_insn)
    assert m.reached, 'POST did not reach INT 19h'
    return m

# ============================================================================================ group S
def group_S(defs=(), tag='A1'):
    """S1..S4: after POST, with the speed shadow set by hand (group R builds the routine that sets it), INT 15h 2401h / 2400h (kbc_a20)"""
    res = {}
    def ck(n, ok, msg=''): res[n] = bool(ok); check('%s [%s] %s' % (n, tag, DESC[n]), ok, msg)
    # S1: slow in force, the POST copy says fast (port 4Dh: bit 2 set): every write has bit 2 CLEAR
    m = booted(defs, port=0x4D)
    kb = rd(m, PH('KBC_OUT'), 1)
    wr(m, PH('SPD_CUR'), 0x80, 1)                                  # valid, slow
    n0 = len(m.d1); K13.int15(m, 0x2401); K13.int15(m, 0x2400); w = m.d1[n0:]
    ck('S1', kb & 4 and len(w) == 2 and all(not v & 4 and v & 0xC1 == 0xC1 for v in w) and [bool(v & 2) for v in w] == [True, False],
       'KBC_OUT=%02X (bit 2 set); writes %s' % (kb, [hex(v) for v in w]))
    # S2: fast in force, the POST copy says slow (port 49h): every write has bit 2 SET
    m = booted(defs, port=0x49)
    kb = rd(m, PH('KBC_OUT'), 1)
    wr(m, PH('SPD_CUR'), 0x84, 1)
    n0 = len(m.d1); K13.int15(m, 0x2401); K13.int15(m, 0x2400); w = m.d1[n0:]
    ck('S2', not kb & 4 and len(w) == 2 and all(v & 4 and v & 0xC1 == 0xC1 for v in w), 'KBC_OUT=%02X (bit 2 clear); writes %s' % (kb, [hex(v) for v in w]))
    # S3: no shadow set (bit 7 clear, whatever bit 2 holds): the POST copy rules, as in M14
    res3 = []
    for port, cur in ((0x49, 0x00), (0x4D, 0x00), (0x4D, 0x04), (0x49, 0x04)):
        m = booted(defs, port=port)
        wr(m, PH('SPD_CUR'), cur, 1)
        n0 = len(m.d1); K13.int15(m, 0x2401); w = m.d1[n0:]
        res3.append((hex(port), hex(cur), [hex(v) for v in w], bool(w) and (w[0] & 4) == (port & 4)))
    ck('S3', all(r[3] for r in res3), 'no valid shadow keeps the POST copy: (port, SPD_CUR, writes, ok) %s' % res3)
    # S4: A20 is carried independently: bit 1 follows the call (open 2 / close 0), bits 0, 6, 7 stay set, with the shadow slow and fast
    ok4, det = True, []
    for cur in (0x80, 0x84):
        m = booted(defs, port=0x49)
        wr(m, PH('SPD_CUR'), cur, 1)
        n0 = len(m.d1); K13.int15(m, 0x2401); a = m.a20; K13.int15(m, 0x2400); b = m.a20; w = m.d1[n0:]
        ok4 &= a and not b and len(w) == 2 and (w[0] & 2) and not (w[1] & 2) and all(v & 0xC1 == 0xC1 for v in w)
        det.append((hex(cur), [hex(v) for v in w], a, b))
    ck('S4', ok4, det)
    # S6 (review A-B1): a COLD boot with garbage in SPD_CUR / SPD_ST (RAM is not zero at power-on; Unicorn's is, so the test preloads it). The extended-memory probe and probe_resume call kbc_a20
    # BEFORE priv_create: every output-port write made before the speed apply must carry the POST copy's bit 2 (nothing has set a speed yet), whatever the garbage said, both directions
    # 0.95 (M19_NO_LOWMEM, 045bf27): base_early makes the block, zeroed, before any A20 write, unless RAM still holds a block with its header (a reset that kept
    # DRAM). So each case runs twice: bare garbage, and garbage inside a block whose header survived; only the second one still needs POST's own clearing
    ok6, det6 = True, []
    hdr = [(PRIV_PHYS, b'ATLP' + bytes(x ^ 0xFF for x in b'ATLP'))]
    for kept, port, junk in [(k, p_, j) for k in (False, True) for p_, j in ((0x4D, 0x80), (0x49, 0x84), (0x4D, 0x00), (0x49, 0xFF))]:
        m = booted(defs, port=port, cmos=cmos34(0x01 if port & 4 else 0x00), optrom=True, preload=(hdr if kept else []) + [(PH('SPD_CUR'), [junk]), (PH('SPD_ST'), [0x03])])
        n_apply = len(m.d1) - len(after_marker(m))
        pre = m.d1[:n_apply]
        okp = bool(pre) and all((v & 4) == (port & 4) for v in pre) and not sst(m) & 3
        ok6 &= okp
        det6.append((kept, hex(port), hex(junk), [hex(v) for v in pre[:4]], okp))
    ck('S6', ok6, 'writes before the apply, per (header kept, port, preloaded SPD_CUR): %s' % det6)
    return res

DESC = {
    'S1': 'shadow slow, POST copy fast (bit 2 set): every output-port write made by A20 open and close has bit 2 clear (and bits 0, 6, 7 set)',
    'S2': 'shadow fast, POST copy slow (bit 2 clear): every output-port write has bit 2 set',
    'S3': 'no valid shadow (bit 7 clear): the POST copy still decides bit 2 (the M14 behaviour), whatever bit 2 of SPD_CUR holds',
    'S6': 'a cold boot with garbage preloaded in SPD_CUR and SPD_ST (RAM at power-on, and a block left by a reset): every write before the speed apply keeps the POST copy speed bit, both directions, and SPD_ST ends clear',
    'S4': 'the A20 bit follows the call (open 2, close 0), bits 0, 6, 7 stay set, with the shadow slow and fast',
}

# ============================================================================================ group R
def call_spd(m, al, flags=0x2, max_insn=300_000):
    """run kbc_speed with AL = al and the given EFLAGS; -> dict(reached, cf, iflag, bx, dx, cmds = the non-read log entries it made, data = the D1h data bytes)"""
    uc = m.uc
    n0 = len(m.log); w0 = len(m.d1)
    uc.reg_write(UC_X86_REG_AX, al); uc.reg_write(UC_X86_REG_BX, 0x1234); uc.reg_write(UC_X86_REG_DX, 0x5678); uc.reg_write(UC_X86_REG_EFLAGS, flags)
    m.reset_req = False
    m.call('kbc_speed', max_insn=max_insn)
    fl = uc.reg_read(UC_X86_REG_EFLAGS)
    reached = uc.reg_read(UC_X86_REG_EIP) == m.stub
    return dict(reached=reached, cf=bool(fl & 1), iflag=bool(fl & 0x200), bx=uc.reg_read(UC_X86_REG_BX), dx=uc.reg_read(UC_X86_REG_DX),
                cmds=[e for e in m.log[n0:] if e[0] != 'rd'], data=m.d1[w0:])

def group_R(defs=(), tag='A1'):
    res = {}
    def ck(n, ok, msg=''): res[n] = bool(ok); check('%s [%s] %s' % (n, tag, RDESC[n]), ok, msg)
    def want(kb, bit2, a20): return (kb & 0x28) | 0xD1 | (4 if bit2 else 0) | (2 if a20 else 0)    # derived from the copy POST took, never typed
    det, ok1, ok2, ok3, ok3b = [], True, True, True, True
    for a20 in (False, True):
        for bit2 in (False, True):
            m = booted(defs, port=0x49)
            kb = rd(m, PH('KBC_OUT'), 1)
            m.a20 = a20
            r = call_spd(m, 4 if bit2 else 0)
            w = want(kb, bit2, a20)
            seq_ok = r['cmds'] == [('cmd', 0xD1), ('data', w), ('cmd', 0xFF)] and r['data'] == [w]
            ok1 &= r['reached'] and not r['cf'] and seq_ok
            ok2 &= spd(m) == (0x84 if bit2 else 0x80) and not sst(m) & 2
            d = (r['data'] or [0])[0]
            ok3 &= d & 0xD1 == 0xD1 and bool(d & 2) == a20 and bool(d & 4) == bit2
            ok3b &= r['bx'] == 0x1234 and r['dx'] == 0x5678
            det.append((a20, bit2, [hex(v) for v in r['data']], hex(w), r['cf']))
    ck('R1', ok1, 'per (A20, fast): written byte, expected, CF: %s' % det)
    ck('R2', ok2, 'SPD_CUR is 84h after a fast set and 80h after a slow set; SPD_ST bit 1 clear')
    ck('R3', ok3, 'bits 0, 4, 6, 7 of the data byte set, bit 2 as asked, bit 1 = the gate as it was (open stays open, closed stays closed)')
    ck('R3b', ok3b, 'BX and DX are returned unchanged')
    m = booted(defs); r1 = call_spd(m, 4); r2 = call_spd(m, 0)
    cmds = {v for k, v in r1['cmds'] + r2['cmds'] if k == 'cmd'}
    ck('R4', r1['reached'] and r2['reached'] and cmds == {0xD1, 0xFF}, 'commands sent by two calls: %s' % sorted(hex(c) for c in cmds))
    det5, ok5 = [], True
    for stage in (0, 1, 2, 3):
        m = booted(defs); wr(m, PH('SPD_CUR'), 0x84, 1)
        m.ibf_at = m.nwrites + stage
        r = call_spd(m, 0, max_insn=1_500_000)         # asks slow; the shadow says fast
        # review A-S1: a stall BEFORE D1h abandons cleanly (stage 0: nothing sent); once D1h is out the 8042 waits for its data byte, so the sequence is COMPLETED (D1h and the data byte, never
        # a half-sent D1h: the model's `expect` says whether the 8042 is still waiting for the output-port byte), and still reports failure
        want_cmds = {0: 0, 1: 2, 2: 2, 3: 3}[stage]
        okc = r['reached'] and r['cf'] and spd(m) == 0x84 and sst(m) & 2 and len(r['cmds']) == want_cmds and m.expect != 'out'
        ok5 &= bool(okc)
        det5.append((stage, r['reached'], r['cf'], hex(spd(m)), sst(m), len(r['cmds']), m.expect))
    ck('R5', ok5, 'IBF stuck before write n (n, returned, CF, SPD_CUR, SPD_ST, writes made, 8042 still waiting for data): %s' % det5)
    m = booted(defs); wr(m, PH('SPD_CUR'), 0x84, 1); m.ibf_at = m.nwrites
    call_spd(m, 0, max_insn=400_000); m.ibf_at = None
    r = call_spd(m, 0)
    ck('R6', not r['cf'] and spd(m) == 0x80 and not sst(m) & 2, 'SPD_CUR=%02X SPD_ST=%02X CF=%s' % (spd(m), sst(m), r['cf']))
    m = booted(defs); wr(m, PH('KBC_OUT'), 0, 1); wr(m, PH('SPD_CUR'), 0x84, 1)
    r = call_spd(m, 0)
    ck('R7', r['reached'] and r['cf'] and r['cmds'] == [] and spd(m) == 0x84 and sst(m) & 2, 'writes %s CF=%s SPD_CUR=%02X' % (r['cmds'], r['cf'], spd(m)))
    m = booted(defs); ra = call_spd(m, 4, flags=0x202); rb = call_spd(m, 0, flags=0x002)
    ck('R8', ra['iflag'] and not rb['iflag'] and not ra['cf'] and not rb['cf'], 'IF after: %s (entered 1), %s (entered 0)' % (ra['iflag'], rb['iflag']))
    ok9, det9 = True, []
    for bit2 in (False, True):
        m = booted(defs, port=0x4D if not bit2 else 0x49)        # the POST copy is the OPPOSITE of the speed set
        call_spd(m, 4 if bit2 else 0)
        n0 = len(m.d1); K13.int15(m, 0x2401); K13.int15(m, 0x2400); w = m.d1[n0:]
        ok9 &= len(w) == 2 and all(bool(v & 4) == bit2 for v in w)
        det9.append((bit2, [hex(v) for v in w]))
    ck('R9', ok9, 'speed set, then A20 open and close: the speed bit of both writes is the one set: %s' % det9)
    return res

RDESC = {
    'R1': 'the routine writes exactly D1h, the data byte, FFh (derived from the POST copy, the speed asked and the gate), CF clear, both directions, gate closed and open',
    'R2': 'the shadow SPD_CUR becomes valid with the speed set (84h fast, 80h slow); the failure bit is clear',
    'R3': 'the data byte has bits 0, 4, 6, 7 set, bit 2 as asked, bit 1 the gate as it IS (never closed under a user of the HMA)',
    'R3b': 'BX and DX survive the call',
    'R4': 'only the commands D1h and FFh are ever sent: no E5h, E8h, AAh, D0h, ADh or AEh',
    'R5': 'a stuck input buffer at any stage: CF set, shadow unchanged, SPD_ST bit 1 set, the call returns (bounded); a stall before D1h sends nothing, a stall after D1h still completes D1h + data (the 8042 is never left waiting for the byte)',
    'R6': 'after a failure the next good call succeeds and clears the failure bit',
    'R7': 'no POST copy (KBC_OUT bit 0 clear): nothing is written, CF set, the shadow unchanged, SPD_ST bit 1 set',
    'R8': "the caller's IF is returned as it was (set stays set, clear stays clear)",
    'R9': 'speed set then A20 open and close: both writes carry the speed that was set (the POST copy is the opposite): the H-9 repair end to end',
}

# ============================================================================================ group C
CTRL, ALT, MINUS, PLUS = 0x1D, 0x38, 0x4A, 0x4E
BRK = lambda c: c | 0x80
HOOK_SWALLOW = bytes([0xF8, 0xCA, 0x02, 0x00])        # INT 15h hook: CLC, RETF 2  (AH=4Fh: CF clear = the key is consumed)
HOOK_PASS = bytes([0xF9, 0xCA, 0x02, 0x00])           # STC, RETF 2 (CF set: the key goes on)

def bufwords(m):
    h, t = rd(m, 0x41A), rd(m, 0x41C)
    w, n = [], 0
    while h != t and n < 16:
        w.append(rd(m, 0x400 + h)); h += 2; n += 1
        if h >= rd(m, 0x482): h = rd(m, 0x480)
    return w

def key(m, code, max_insn=2_000_000):
    """one byte from the keyboard through the REAL INT 09h; -> (the writes it made to the 8042 output port, returned)"""
    m.q.append(code)
    w0 = len(m.d1); m.reset_req = False
    m.int(0x09, max_insn=max_insn)
    return m.d1[w0:], m.uc.reg_read(UC_X86_REG_EIP) == m.stub

def scenario(defs, seq, spd0=0x84, hook=None, port=0x49, ibf_before=None):
    """boot, set the shadow, install the INT 15h hook, send the bytes of seq; -> dict(writes, spd, st, buf, returned, cmos, steps, m)"""
    m = booted(defs, port=port)
    wr(m, PH('SPD_CUR'), spd0, 1)
    if hook is not None:
        m.uc.mem_write(0x5200, hook); wr(m, 0x15 * 4, 0x5200); wr(m, 0x15 * 4 + 2, 0)
    n0 = len(m.d1); c0 = len(m.cmos_writes); ok = True; steps = []
    for i, c in enumerate(seq):
        if ibf_before is not None and i == ibf_before: m.ibf_at = m.nwrites
        w, r = key(m, c); ok &= r
        steps.append((hex(c), [hex(v) for v in w], sst(m) & 3))
    return dict(writes=m.d1[n0:], spd=spd(m), st=sst(m), buf=bufwords(m), returned=ok, cmos=m.cmos_writes[c0:], steps=steps, m=m)

def obs(r): return (tuple(r['writes']), r['spd'], tuple(r['buf']))

# D127 / D124 (2026-10-22): the chord's M17 behaviour (S1, the re-read of the live output port) is tests/test_m17_s1.py's.  Groups C and T keep the M15 chord
# contract, so they build the M16 configuration of S1: -DM17_NO_S1REREAD (tools/m17_changes.json).  Their fixtures set SPD_CUR by hand against a port that
# disagrees with it, which is the stale world S1 changes.
S1_M16 = ('-DM17_NO_S1REREAD',)

def group_C(defs=(), tag='A1'):
    defs = S1_M16 + tuple(defs)
    res = {}
    def ck(n, ok, msg=''): res[n] = bool(ok); check('%s [%s] %s' % (n, tag, CDESC[n]), ok, msg)
    # C1 a single press: one write with bit 2 flipped (fast -> slow), the shadow follows, nothing in the key buffer, the held flag set during the press and clear after the break
    r = scenario(defs, [CTRL, ALT, MINUS])
    held = sst(r['m']) & 1
    for c in (BRK(MINUS), BRK(ALT), BRK(CTRL)): key(r['m'], c)
    ck('C1', r['returned'] and len(r['writes']) == 1 and not r['writes'][0] & 4 and r['writes'][0] & 0xC1 == 0xC1 and r['spd'] == 0x80 and r['buf'] == [] and held == 1 and not sst(r['m']) & 1,
       'writes %s SPD_CUR=%02X buffer %s held during/after %s/%s' % ([hex(v) for v in r['writes']], r['spd'], [hex(v) for v in r['buf']], held, sst(r['m']) & 1))
    # C2 held key: the make repeats (typematic) six more times with no break: still exactly one write
    r = scenario(defs, [CTRL, ALT] + [MINUS] * 7)
    ck('C2', r['returned'] and len(r['writes']) == 1 and r['spd'] == 0x80 and r['buf'] == [], 'writes %s buffer %s' % ([hex(v) for v in r['writes']], r['buf']))
    # C3 two presses (a break between): two writes, slow then fast, the shadow back where it began
    r = scenario(defs, [CTRL, ALT, MINUS, BRK(MINUS), MINUS, BRK(MINUS), BRK(ALT), BRK(CTRL)])
    w = r['writes']
    ck('C3', r['returned'] and len(w) == 2 and not w[0] & 4 and w[1] & 4 and r['spd'] == 0x84 and r['buf'] == [], 'writes %s SPD_CUR=%02X' % ([hex(v) for v in w], r['spd']))
    # C4 not the chord: Ctrl only, Alt only, neither, the break code alone with Ctrl+Alt, keypad plus with Ctrl+Alt, an E0 prefix: no 8042 write at all, and the shadow and the key buffer
    # are exactly what the M14 behaviour (the -DM15_NO_A1 image) gives for the same bytes
    seqs = {'Ctrl only': [CTRL, MINUS, BRK(MINUS), BRK(CTRL)], 'Alt only': [ALT, MINUS, BRK(MINUS), BRK(ALT)], 'plain': [MINUS, BRK(MINUS)],
            'Ctrl+Alt break alone': [CTRL, ALT, BRK(MINUS), BRK(ALT), BRK(CTRL)], 'Ctrl+Alt plus': [CTRL, ALT, PLUS, BRK(PLUS), BRK(ALT), BRK(CTRL)],
            'Ctrl+Alt E0 4A': [CTRL, ALT, 0xE0, MINUS, 0xE0, BRK(MINUS), BRK(ALT), BRK(CTRL)]}
    ok4, det = True, []
    for name, seq in seqs.items():
        a = scenario(defs, seq)
        f = scenario(('-DM15_NO_A1',), seq)
        same = obs(a) == obs(f)
        ok4 &= a['returned'] and not a['writes'] and a['spd'] == 0x84 and same
        det.append((name, len(a['writes']), same, [hex(v) for v in a['buf']]))
    ck('C4', ok4, 'no write, shadow unchanged, buffer identical to the M14 image: %s' % det)
    # C5 the 4Fh intercept: a hook that swallows every key (CF clear) swallows the chord too (no write, nothing buffered); a hook that passes (CF set) leaves the chord working
    seq5 = [CTRL, ALT, MINUS, BRK(MINUS), BRK(ALT), BRK(CTRL)]
    r1 = scenario(defs, seq5, hook=HOOK_SWALLOW)
    r2 = scenario(defs, seq5, hook=HOOK_PASS)
    ck('C5', r1['returned'] and not r1['writes'] and r1['spd'] == 0x84 and r1['buf'] == [] and r2['returned'] and len(r2['writes']) == 1 and r2['spd'] == 0x80,
       'swallowing hook: writes %s SPD_CUR=%02X; passing hook: writes %s SPD_CUR=%02X' % (r1['writes'], r1['spd'], [hex(v) for v in r2['writes']], r2['spd']))
    # C6 the 8042 will not take a byte: the chord is abandoned (no byte, shadow unchanged, SPD_ST bit 1), the key is consumed (nothing buffered), INT 09h RETURNS; after the 8042 recovers the next press works
    r = scenario(defs, [CTRL, ALT, MINUS], ibf_before=2)
    m = r['m']; st_fail = sst(m)
    m.ibf_at = None
    for c in (BRK(MINUS), MINUS): key(m, c)
    ck('C6', r['returned'] and not r['writes'] and r['spd'] == 0x84 and st_fail & 2 and r['buf'] == [] and spd(m) == 0x80 and not sst(m) & 2,
       'busy: writes %s SPD_CUR=%02X SPD_ST=%02X returned=%s; after recovery SPD_CUR=%02X SPD_ST=%02X' % (r['writes'], r['spd'], st_fail, r['returned'], spd(m), sst(m)))
    # C7 no shadow yet (SPD_CUR bit 7 clear): the toggle starts from the speed the POST copy holds (port 4Dh = fast -> slow, 49h = slow -> fast)
    ok7, det7 = True, []
    for port, want_bit2 in ((0x4D, False), (0x49, True)):
        r = scenario(defs, [CTRL, ALT, MINUS], spd0=0, port=port)
        ok7 &= len(r['writes']) == 1 and bool(r['writes'][0] & 4) == want_bit2 and r['spd'] == (0x84 if want_bit2 else 0x80)
        det7.append((hex(port), [hex(v) for v in r['writes']], hex(r['spd'])))
    ck('C7', ok7, det7)
    # C8 the chord (presses, repeats, a failed attempt) writes no CMOS byte at all
    r = scenario(defs, [CTRL, ALT, MINUS, MINUS, BRK(MINUS), MINUS, BRK(MINUS)])
    rb = scenario(defs, [CTRL, ALT, MINUS], ibf_before=2)
    # C10 (review A-S2): the break code of 4Ah is LOST (a program's own INT 9, or a hook that swallows it): the next ordinary key clears the held flag, so the chord works again
    r10 = scenario(defs, [CTRL, ALT, MINUS, 0x1E, BRK(0x1E), MINUS, BRK(MINUS)])
    ck('C10', r10['returned'] and len(r10['writes']) == 2 and not r10['writes'][0] & 4 and r10['writes'][1] & 4 and r10['spd'] == 0x84, 'writes %s SPD_CUR=%02X' % ([hex(v) for v in r10['writes']], r10['spd']))
    ck('C8', r['cmos'] == [] and rb['cmos'] == [], 'CMOS writes during the chord sequences: %s and %s' % (r['cmos'], rb['cmos']))
    return res

CDESC = {
    'C1': 'one press of Ctrl+Alt+keypad minus: exactly one output-port write with bit 2 flipped, the shadow follows, nothing in the key buffer, the held flag is set during the press and cleared by the break',
    'C2': 'the make code repeating (typematic, no break) six more times toggles nothing more: still one write',
    'C3': 'a break between two presses: two writes (slow, then fast), the shadow back where it began, the key buffer empty',
    'C4': 'Ctrl only, Alt only, no modifier, the break alone, keypad plus with Ctrl+Alt, E0 4Ah: no 8042 write, shadow unchanged, key buffer identical to the M14 (-DM15_NO_A1) image',
    'C5': 'INT 15h AH=4Fh first: a hook that swallows the key (CF clear) swallows the chord (no write, no key); a hook that lets it pass (CF set) leaves the chord working',
    'C6': 'the 8042 will not take a byte: no byte sent, shadow unchanged, SPD_ST bit 1 set, the key consumed, INT 09h returns; the next press after recovery works and clears the bit',
    'C7': 'no shadow yet: the toggle starts from the speed bit the POST copy holds',
    'C8': 'the chord writes no CMOS byte',
    'C10': 'a lost break code of 4Ah: any other make code clears the held flag, so the next chord press toggles again (two writes)',
}

# ============================================================================================ group P
from screen import Screen
from setupnav import SetupNav
def cmos34(b34, power=True, badsum=False):
    from memmodel import cmos_b1
    c = cmos_b1(False)
    c[0x34] = b34
    if not power: c[0x0D] = 0               # 0Dh bit 7 clear: the RTC lost power (cmos.asm: CMOS_ST bit 1)
    if badsum: c[0x2F] ^= 0xFF              # the standard checksum bad with the RTC healthy (CMOS_ST bit 0)
    return c

def after_marker(m):
    """the 8042 output-port data bytes written after the general option ROM ran (the EEh the marker ROM sent): [0] is the speed apply (A20 closed), then a20_post, a20_final"""
    i = max(k for k, e in enumerate(m.log) if e == ('cmd', 0xEE))
    n_d1 = sum(1 for e in m.log[:i] if e == ('cmd', 0xD1))
    return m.d1[n_d1:]

def says(m, text): return Screen.read(m).has(text, 0x07)
def speeds(m): return [l for l in m.post_com.decode('latin1').split('\r\n') if l.startswith('CPU speed')]      # 0.94: the speed lines, on COM1 only
SAVED_FAST, SAVED_SLOW = 'CPU speed: fast (12 MHz, saved in CMOS)', 'CPU speed: slow (8 MHz, saved in CMOS)'
LOST_FAST = 'CPU speed: fast (12 MHz, default: CMOS power lost or checksum bad)'

def group_P(defs=(), tag='A1'):
    res = {}
    def ck(n, ok, msg=''): res[n] = bool(ok); check('%s [%s] %s' % (n, tag, PDESC[n]), ok, msg)
    # P1 saved fast (34h = 01), the POST copy says slow (port 49h): the apply makes the line fast and every later write keeps it; silent on screen
    m = booted(defs, port=0x49, cmos=cmos34(0x01), optrom=True)
    w = after_marker(m)
    ck('P1', spd(m) == 0x84 and w and not w[0] & 2 and all(v & 4 for v in w) and speeds(m) == [SAVED_FAST], 'SPD_CUR=%02X, writes after the option ROM %s, COM1 %s' % (spd(m), [hex(v) for v in w[:4]], speeds(m)))
    # P2 saved slow (34h = 00), the POST copy says fast (4Dh): the apply makes it slow, every later write keeps it, and POST says so
    m = booted(defs, port=0x4D, cmos=cmos34(0x00), optrom=True)
    w = after_marker(m)
    ck('P2', spd(m) == 0x80 and w and not w[0] & 2 and all(not v & 4 for v in w) and speeds(m) == [SAVED_SLOW], 'SPD_CUR=%02X, writes after the option ROM %s, COM1 %s' % (spd(m), [hex(v) for v in w[:4]], speeds(m)))
    # P3 only bit 0 counts: 34h = FEh is slow, FFh is fast (bits 7-1 are the board BIOS's)
    ok3, d3 = True, []
    for b34, fast in ((0xFE, False), (0xFF, True), (0x02, False), (0x80, False)):
        m = booted(defs, port=0x49 if not fast else 0x4D, cmos=cmos34(b34))
        ok3 &= spd(m) == (0x84 if fast else 0x80)
        d3.append((hex(b34), hex(spd(m))))
    ck('P3', ok3, 'CMOS 34h -> SPD_CUR: %s' % d3)
    # P4 the RTC lost power (34h is outside both checksums and unreliable): fast, whatever 34h holds (here bit 0 clear), and POST says why
    m = booted(defs, port=0x4D, cmos=cmos34(0x00, power=False))
    ck('P4', spd(m) == 0x84 and speeds(m) == [LOST_FAST], 'SPD_CUR=%02X, COM1 %s' % (spd(m), speeds(m)))
    # P9 (D78 decision 1): the RTC healthy but the standard checksum bad: the same default, fast, whatever bit 0 of 34h holds
    m = booted(defs, port=0x4D, cmos=cmos34(0x00, badsum=True))
    ck('P9', spd(m) == 0x84 and speeds(m) == [LOST_FAST], 'SPD_CUR=%02X, COM1 %s' % (spd(m), speeds(m)))
    # P10 (D78 decisions 1 and 4): the default is WRITTEN (34h bit 0 = fast, bits 7-1 as they were), so the SECOND boot, with the RTC healthy again and the checksum re-stamped (both signals are one-shot),
    # applies fast, not the garbage bit 0
    ok10, det10 = True, []
    for what, kw in (('RTC lost', dict(power=False)), ('bad checksum', dict(badsum=True))):
        c = cmos34(0xA4, **kw)
        m = booted(defs, port=0x4D, cmos=c)
        c2 = bytearray(m.cmos); c2[0x0D] = 0x80                  # second boot: the RTC valid-RAM bit reads set again
        m2 = booted(defs, port=0x49, cmos=c2)
        ok10 &= m.cmos[0x34] == 0xA5 and spd(m2) == 0x84 and speeds(m2) == [SAVED_FAST]
        det10.append((what, hex(m.cmos[0x34]), hex(spd(m2))))
    ck('P10', ok10, 'first boot writes 34h = A5 (was A4), the second boot applies fast from CMOS: %s' % det10)
    # P5 an 8042 that never answers D0h (no POST copy): POST completes, nothing is written to the output port (as M13 K8), the shadow stays invalid, POST says it did not set the speed
    m = booted(defs, port=0x49, cmos=cmos34(0x00), answer_d0=False, max_insn=400_000_000)
    ck('P5', m.reached and not m.d1 and spd(m) == 0 and says(m, 'CPU speed: not set'), 'writes %s SPD_CUR=%02X line=%s' % (m.d1, spd(m), says(m, 'CPU speed: not set')))
    # P6 a warm boot (40:72 = 1234h, system flag set) applies the saved speed again
    m = booted(defs, port=0x4D, cmos=cmos34(0x00), optrom=True)
    m.uc.mem_write(0x472, (0x1234).to_bytes(2, 'little')); m.sysflag = True; m.log.clear(); m.d1.clear()
    wr(m, PH('SPD_CUR'), 0x84, 1)
    K13.post(m)
    w = after_marker(m)
    ck('P6', m.reached and spd(m) == 0x80 and w and not w[0] & 2 and all(not v & 4 for v in w), 'warm boot: SPD_CUR=%02X, writes after the option ROM %s' % (spd(m), [hex(v) for v in w[:4]]))
    # P7 order: after the last AAh, after the D0h of kbc_rdout, after the general option ROM, and before the A20 test (the first write after the ROM is the apply: A20 still closed)
    m = booted(defs, port=0x49, cmos=cmos34(0x01), optrom=True)
    L = m.log
    last = lambda e: max(k for k, x in enumerate(L) if x == e)
    iaa, id0, iee = last(('cmd', 0xAA)), last(('cmd', 0xD0)), last(('cmd', 0xEE))
    ap = next((k for k in range(iee, len(L)) if L[k] == ('cmd', 0xD1)), None)
    w = after_marker(m)
    ck('P7', ap is not None and iaa < id0 < iee < ap and w and not w[0] & 2 and w[1] & 2, 'log index: last AAh %s, last D0h %s, option ROM %s, apply D1h %s; first two writes after the ROM %s' % (iaa, id0, iee, ap, [hex(v) for v in w[:2]]))
    return res

PDESC = {
    'P1': 'CMOS 34h bit 0 set (saved fast), power kept: the apply makes the line fast against a slow POST copy, every later write keeps it, and POST prints "CPU speed: fast (12 MHz, saved in CMOS)" (D78 decision 2: a line for every outcome)',
    'P2': 'CMOS 34h bit 0 clear (saved slow), power kept: the apply makes the line slow against a fast POST copy, every later write keeps it, POST prints "CPU speed: slow"',
    'P3': 'only bit 0 of 34h counts (FEh and 02h and 80h slow, FFh fast)',
    'P4': 'the RTC lost power: FAST whatever 34h holds, with a POST line saying why',
    'P9': 'D78 decision 1: the RTC healthy but the standard checksum bad: FAST (34h bit 0 clear), with the same POST line',
    'P10': 'D78 decisions 1 and 4: the lost-power / bad-checksum default is written to 34h bit 0 (bits 7-1 kept), so the second boot, with both signals gone, applies fast from CMOS',
    'P5': 'no 8042 answer to D0h (no POST copy): POST completes, nothing is written to the port, SPD_CUR stays invalid, POST prints "CPU speed: not set"',
    'P6': 'a warm boot applies the saved speed again',
    'P7': 'order: after the last AAh, after kbc_rdout (D0h), after the general option ROM, before the A20 test',
}

# ============================================================================================ group U (Setup speed field, the narrow C2.2, the write trap)
def foreign34(b34=0xA4):
    """a stock-Phoenix-looking CMOS: valid sums, RTC powered, 33h-37h hold distinct non-default values (34h as asked: bits 7-1 are a distinctive pattern, bit 0 as in b34)"""
    c = cmos_default()
    for r in range(0x33, 0x38): c[r] = ((0x6B ^ (r * 7)) | 0x11) & 0xFF
    c[0x34] = b34
    fix_sums(c)
    return c

SPEEDKEYS = None
def u_paths(Bd, c0, live_hook=None):
    """-> {path: (cmos writes, final CMOS list, Setup shadow byte 34h)}"""
    import test_setup as TS
    img, syms = Bd
    out = {}
    def post(c):
        m = Machine(img, syms, c, ram_kb=640); m.add_card(0x3D4); m.boot(0xF0000 + syms['post_setup_hook'], max_insn=40_000_000); return m
    def setup(c, keys, hook=None):
        m = TS.setup_machine(img, syms, c, keys)
        # M15 C22: Setup's shadow byte 34h is taken at cmos_commit ENTRY (what the editor or Load defaults left), before the hook; under C22 the commit itself copies the
        # not-owned bits 7-1 from CMOS into the shadow, so a read after setup_main would see the commit's repair, not the editor's work
        def entry(m):
            if not hasattr(m, 'sh34'): m.sh34 = m.mem(0x834, 1)[0]
            if hook: hook(m)
        m.uc.hook_add(UC_HOOK_CODE, lambda uc, a, sz, ud: entry(m), begin=0xF0000 + syms['cmos_commit'], end=0xF0000 + syms['cmos_commit'])
        m.call('setup_main')
        return m
    SPEED = SetupNav('pb686').keys('CPU speed')                   # 0.94: found by name, not by a count of keys
    cases = (('POST valid CMOS', lambda c: post(c)),
             ('POST bad checksum', lambda c: post(c)),
             ('POST RTC lost power', lambda c: post(c)),
             ('Setup Load defaults + save', lambda c: setup(c, SetupNav().keys('Restore all defaults') + [TS.ENT, TS.KY] + TS.SAVE)),
             ('Setup floppy A edit + save', lambda c: setup(c, SetupNav().keys('Floppy A: drive type') + [TS.RT] + TS.SAVE)),
             ('Setup speed edit + save', lambda c: setup(c, SPEED + [TS.RT] + TS.SAVE)),
             ('Setup speed edited twice + save', lambda c: setup(c, SPEED + [TS.RT, TS.RT] + TS.SAVE)),
             ('Setup speed edit + save, CMOS 34h bits changed under it', lambda c: setup(c, SPEED + [TS.RT] + TS.SAVE, hook=live_hook)))
    for name, fn in cases:
        c = bytearray(c0)
        if name == 'POST bad checksum': c[0x2F] ^= 0xFF
        if name == 'POST RTC lost power': c[0x0D] = 0
        m = fn(c)
        out[name] = (list(m.cmos_writes), list(c), getattr(m, 'sh34', m.mem(0x834, 1)[0]))
    return out

def group_U(defs=(), tag='A1'):
    import test_setup as TS
    res = {}
    def ck(n, ok, msg=''): res[n] = bool(ok); check('%s [%s] %s' % (n, tag, UDESC[n]), ok, msg)
    Bd = B(defs)
    c0 = foreign34(0xA4)                                           # saved slow, a distinctive bits 7-1
    FLIP = 0x0A
    def hook(m): m.cmos[0x34] ^= FLIP                              # something else changed bits 3 and 1 of 34h between Setup's load and its commit
    P = u_paths(Bd, c0, live_hook=hook)
    EDIT, LIVE = 'Setup speed edit + save', 'Setup speed edit + save, CMOS 34h bits changed under it'
    # U1 the write trap: 33h, 35h, 36h, 37h are never written by any path, and hold their values at the end
    hit = {k: sorted({r for r, v in w if r in (0x33, 0x35, 0x36, 0x37)}) for k, (w, f, sh) in P.items()}
    kept = all(f[r] == c0[r] for k, (w, f, sh) in P.items() for r in (0x33, 0x35, 0x36, 0x37))
    ck('U1', not any(hit.values()) and kept, 'writes to 33h/35h/36h/37h per path: %s; values kept: %s' % ({k: ['%02X' % r for r in v] or 'none' for k, v in hit.items()}, kept))
    # U2 34h: no path but the speed edit writes it; the speed edit writes it ONCE with bit 0 flipped and bits 7-1 as they were; editing twice (net no change) writes nothing
    w34 = {k: [v for r, v in w if r == 0x34] for k, (w, f, sh) in P.items()}
    # D78 decision 4 (the second D38 amendment): the paths that LOAD DEFAULTS (Setup Load defaults, POST with a bad checksum, POST with the RTC lost) also set bit 0 = FAST, bit 0 only
    DEFAULTS = ('POST bad checksum', 'POST RTC lost power', 'Setup Load defaults + save')
    fast0 = c0[0x34] | 1
    only_edit = all(not w34[k] and P[k][1][0x34] == c0[0x34] for k in P if k not in (EDIT, LIVE) + DEFAULTS)
    dflt_ok = all(w34[k] == [fast0] and P[k][1][0x34] == fast0 for k in DEFAULTS)
    e = P[EDIT]
    edit_ok = w34[EDIT] == [c0[0x34] ^ 1] and e[1][0x34] == (c0[0x34] ^ 1)
    ck('U2', only_edit and dflt_ok and edit_ok, 'writes to 34h per path: %s; final 34h after the speed edit %02X, after Load defaults %02X (was %02X)' % ({k: ['%02X' % v for v in x] or 'none' for k, x in w34.items()}, e[1][0x34], P[DEFAULTS[2]][1][0x34], c0[0x34]))
    # U6 the unchanged-bit skip: with 34h already FAST nothing writes 34h on any path except a speed edit (which flips it to slow); a commit that always wrote 34h would show up here
    c1 = foreign34(0xA5)
    P1_ = u_paths(Bd, c1, live_hook=None)
    w34b = {k: [v for r, v in w if r == 0x34] for k, (w, f, sh) in P1_.items()}
    ok6 = all(not w34b[k] and P1_[k][1][0x34] == c1[0x34] for k in P1_ if k not in (EDIT, LIVE)) and w34b[EDIT] == [c1[0x34] ^ 1]
    ck('U6', ok6, 'with 34h already fast, writes to 34h per path: %s' % {k: ['%02X' % v for v in x] or 'none' for k, x in w34b.items()})
    # U7 Load defaults changes the SHADOW byte of 34h in bit 0 only (bits 7-1 kept): a defaults step that set the whole byte shows here even though the commit keeps the live bits 7-1
    ck('U7', P[DEFAULTS[2]][2] == fast0 and P1_[DEFAULTS[2]][2] == c1[0x34], 'shadow 34h after Load defaults: %02X (want %02X) and %02X (want %02X)' % (P[DEFAULTS[2]][2], fast0, P1_[DEFAULTS[2]][2], c1[0x34]))
    # U3 the editor keeps bits 7-1 of 34h in the shadow, and when the byte in CMOS changed under Setup (bits 3 and 1 flipped by the hook just before the commit) the commit writes the LIVE
    # bits 7-1 with the shadow's bit 0, never the stale shadow byte
    h = P[LIVE]
    want = ((c0[0x34] ^ FLIP) & 0xFE) | ((c0[0x34] & 1) ^ 1)
    ck('U3', e[2] == c0[0x34] ^ 1 and h[1][0x34] == want, 'shadow 34h after the edit %02X (want %02X); CMOS 34h after a commit with bits flipped under it %02X (want %02X)' % (e[2], c0[0x34] ^ 1, h[1][0x34], want))
    # U4 the row on screen: label, value Slow / Fast from 34h bit 0, toggled by Right; the help of the row
    ok4, det = True, []
    img, syms = Bd
    nav = SetupNav('pb686')
    at, keys = nav.row('CPU speed'), nav.keys('CPU speed')
    for b34, was, then in ((0xA4, '8 MHz (Slow)', '12 MHz (Fast)'), (0xA5, '12 MHz (Fast)', '8 MHz (Slow)')):
        m = TS.setup_machine(img, syms, foreign34(b34), keys); m.call('setup_main')
        r1 = TS.screen_row(m, at); h1 = TS.screen_row(m, nav.HELP)
        m = TS.setup_machine(img, syms, foreign34(b34), keys + [TS.RT]); m.call('setup_main')
        r2 = TS.screen_row(m, at)
        ok4 &= 'CPU speed' in r1 and was in r1 and then in r2 and 'Choose 12 MHz (Fast) or 8 MHz (Slow)' in h1
        det.append((hex(b34), r1.strip()[:50], r2.strip()[:50], h1.strip()[:40]))
    ck('U4', ok4, det)
    return res

UDESC = {
    'U1': 'write trap on every OUT 71h, every path (POST valid / bad checksum / RTC lost, Load defaults, floppy edit, speed edit): 33h, 35h, 36h, 37h are never written and keep their values',
    'U2': '34h is written by no path except a speed edit (flips bit 0 only, keeps bits 7-1; twice = nothing) and the three paths that load defaults (POST bad checksum, POST RTC lost, Setup Load defaults), which set bit 0 = fast only (D78 decision 4)',
    'U6': 'with 34h already fast no path writes 34h except a speed edit (the unchanged-bit skip in cmos_commit)',
    'U7': 'Load defaults sets bit 0 of the SHADOW byte 34h and nothing else of it',
    'U3': 'the Setup editor keeps bits 7-1 of 34h in the shadow, and the commit takes bits 7-1 from the byte in CMOS NOW (a stale shadow cannot change them)',
    'U4': 'the row "CPU speed" shows 8 MHz (Slow) / 12 MHz (Fast) from 34h bit 0, Right toggles it, and its help says "Choose 12 MHz (Fast) or 8 MHz (Slow)"',
}

# ============================================================================================ group N (byte identity with the M14 baseline: review A-S5)
# M15 L0 (D79 correction 1, plan 0.2 row 1): the identity anchor is L0, the layout baseline commit, built with EVERY M15_NO_* switch of the tree defined (the switches
# derived from src/, never typed). Superseded 2026-10-13: BASE_REV = 'e5f59e8' (the M14 baseline) with no defines; L0 moved the layout by design, so no byte compare with M14 can hold.
# At the L0 commits themselves the compare is L0 against L0; it bites from the first group that lands after L0 (docs/M15-L0.md).
BASE_REV = '88a30ac'                  # M15 L0 step 2b: the layout baseline ROM commit
def _all_no_switches():
    import pathlib, re
    txt = ''.join(p.read_text(errors='replace') for p in pathlib.Path(ROOT, 'src').rglob('*') if p.suffix in ('.asm', '.inc'))
    return tuple('-D' + n for n in sorted(set(re.findall(r'\b(M15_NO_[A-Z0-9]+)\b', txt))))
BASE_DEFS = _all_no_switches()
# M15 KBR (2026-10-14; contract section 0 rules 4 and 5: identity is judged with every M15_NO_* of the groups that exist defined): the A1 and B3 compares below isolate
# their own two switches, so every OTHER group's switch (derived, never typed) is defined in every image built here, as -DM15_NO_B3 was added to N2 when B3 landed.
OTHER_DEFS = tuple(d for d in BASE_DEFS if d not in ('-DM15_NO_A1', '-DM15_NO_B3'))

_TREES = {}
def tree(rev):
    """a throwaway export of a committed revision (git archive): NOT a git work tree, so build.py stamps both images 'nogit' and a byte compare sees code only"""
    if rev not in _TREES:
        import tempfile, subprocess, tarfile, io
        d = tempfile.mkdtemp(prefix='m15n-')
        tar = subprocess.run(['git', 'archive', rev], cwd=str(ROOT), capture_output=True, check=True).stdout
        tarfile.open(fileobj=io.BytesIO(tar)).extractall(d)
        _TREES[rev] = d
        import atexit, shutil
        atexit.register(shutil.rmtree, d, True)
    return _TREES[rev]

def m16_cfg(d):
    """M17 (D122 item 3): the M16 configuration of the export d (every M17_NO_* defined; tools/m17cfg.py, derived from its src/boards and checked against its
    tools/m17_changes.json).  () for a tree with no M17 contract (L0, M16): the build is exactly as before.  What N1/N2 demand does not change."""
    import pathlib
    if str(pathlib.Path(ROOT, 'tools')) not in sys.path: sys.path.insert(0, str(pathlib.Path(ROOT, 'tools')))
    import m17cfg
    try:
        c = m17cfg.m16_config_defs(d)
    except m17cfg.Refused as e:
        raise SystemExit('REFUSED: the M16 configuration of %s: %s' % (d, e))
    if c and not _CFG_SAID.get(d):
        _CFG_SAID[d] = True
        print('INFO N: the export %s has an M17 contract: its images are built in the M16 configuration, %d M17_NO_* defined: %s' % (d, len(c), ' '.join(c)))
    return c
_CFG_SAID = {}

def version_field(d):
    """the VERSION field (padding included) in <d>/tools/build.py, or None"""
    import re, pathlib
    m = re.search(r'^VERSION = "([^"]*)"', (pathlib.Path(d) / 'tools' / 'build.py').read_text(encoding='utf-8'), re.M)
    return m.group(1) if m else None

def image(rev, board, defs=()):
    import subprocess, json, pathlib
    d = tree(rev)
    defs = tuple(defs) + tuple(x for x in OTHER_DEFS if x not in defs)      # M15 KBR: every other group off (see OTHER_DEFS)
    defs = defs + tuple(x for x in m16_cfg(d) if x not in defs)             # M17 (D122 item 3): the M16 configuration of a tree that has one (see m16_cfg)
    env = dict(os.environ, ATLAS_NASM_DEFS=' '.join(defs), ATLAS_BUILD_DATE='2026-10-12', ATLAS_STAMP_PLAIN='1')      # M15 STAMP: the identity compares are about ROM bytes, so the banner names no switch here (tools/build.py ATLAS_STAMP_PLAIN, tests only)
    env.pop('ATLAS_IDENTITY_REFVER', None)
    rv, cv = version_field(tree(BASE_REV)), version_field(d)
    if rv and cv and len(rv) != len(cv):
        env['ATLAS_IDENTITY_REFVER'] = rv      # D231 item 1: built at the L0 baseline's VERSION width, so the 5-character field (D228 item 5) does not shift the layout
    r = subprocess.run([sys.executable, 'tools/build.py', 'boards/' + board], cwd=d, env=env, capture_output=True, text=True)
    if r.returncode: raise SystemExit(r.stdout + r.stderr)
    cfg = json.loads((pathlib.Path(d) / 'boards' / board / 'board.json').read_text())
    # M15 STAMP: a fallback writes its own file name.  M15 matrix: the name is read from the manifest THAT revision's build.py wrote (its combined file), not re-derived with
    # this tree's relcheck: since tools11 (TOOL-PATH-1) HEAD names an all-switch fallback M15-NO-ALL while BASE_REV's build.py writes the explicit list (FileNotFoundError).
    bd = pathlib.Path(d) / 'build' / cfg['name']
    hits = [m for m in (json.loads(p.read_text()) for p in bd.glob('*.manifest.json')) if list(m.get('defs') or []) == list(defs)]
    if len(hits) != 1: raise SystemExit('REFUSED: %d manifests in %s for the defines %s (expected exactly one)' % (len(hits), bd, ' '.join(defs)))
    img = (bd / next(f['name'] for f in hits[0]['files'] if f['role'] == 'combined')).read_bytes()
    # M15 FRZFIX (D79 correction 1): the stamp map of THIS build, read from its own listing and version.inc now (the next build in this export overwrites them)
    try:
        sm = stampmap.of_build(img, d, board)
    except stampmap.Refused as e:
        raise SystemExit('REFUSED: no stamp map for %s %s %s: %s' % (rev, board, ' '.join(defs), e))
    _SMAPS.setdefault(img, []).append(sm)
    return img

# M15 FRZFIX (the owner's ruling: a tooling commit on c8c96c1, no re-stamp; D79 correction 1): identity compares are STAMP-NEUTRAL.  After the M15 stamp (VERSION M14 -> M15) a plain
# build of HEAD differs from L0 by exactly the stamp bytes (the version digit at its two sites, the checksum / lane balance bytes that balance it), so the plain byte compare failed.
# The compare below excludes exactly the positions of both images' stamp maps (tests/stampmap.py: derived from each build's own listing and version.inc, never typed) and nothing
# else; stamp_controls() proves it is not blind.
import stampmap
_SMAPS = {}
def smap(img):
    """the stamp map of an image built by image(): the union of every map recorded for these bytes; an image with none is a refusal, never a pass"""
    ms = _SMAPS.get(bytes(img))
    if not ms: raise SystemExit('REFUSED: an image with no recorded stamp map was handed to the stamp-neutral compare')
    return dict(ms[0], positions=frozenset().union(*(m['positions'] for m in ms)))
def sdiff(a, b, ma=None, mb=None): return stampmap.sdiff(a, b, ma or smap(a), mb or smap(b))
def sn(a, b): return len(sdiff(a, b))
def rawdiff(a, b): return [i for i in range(min(len(a), len(b))) if a[i] != b[i]]

def stamp_controls(base, head, label):
    """-> [(name, ok, msg)] the controls of the stamp-neutral compare of `head` against `base` (D79: a one-byte functional change must be seen):
    SC1 a one-byte change of a functional byte (outside every stamp range; the middle of the image's non-stamp, non-FFh bytes: derived, never typed) is seen as exactly that byte
    SC2 a one-byte change at every byte that BORDERS a stamp range (in the image, not in the map) is seen: the exclusion is no wider than the map
    SC3 RED: the same SC2 with the exclusion widened by one byte (test knob M15_STAMP_WIDEN=1) goes blind, and is reported as blind"""
    out = []
    ma, mb = smap(base), smap(head)
    d0 =set(stampmap.sdiff(base, head, ma, mb))
    def seen(p):          # the compare's verdict changes at p, and only at p
        h = bytearray(head); h[p] ^= 0x01
        return set(stampmap.sdiff(base, bytes(h), ma, mb)) ^ d0 == {p}
    raw = ma['positions'] | mb['positions']             # the maps themselves, not the knob-widened set: the subjects do not move with the knobs, so a widened exclusion is SEEN as blind
    func = [i for i in range(len(head)) if head[i] != 0xFF and i not in raw]
    if not func: return [('SC1 [%s]' % label, False, 'REFUSED: no functional byte to change (an empty population is a refusal)')]
    p1 = func[len(func) // 2]
    out.append(('SC1 [%s] a one-byte change of a functional byte outside the stamp map (offset %05X, derived) is seen' % (label, p1), seen(p1), 'seen=%s' % seen(p1)))
    border = sorted({q for p in raw for q in (p - 1, p + 1) if 0 <= q < len(head) and q not in raw})
    blind = [q for q in border if not seen(q)]
    out.append(('SC2 [%s] a one-byte change at each of the %d bytes bordering the stamp ranges (in no stamp range) is seen: the exclusion is exactly the map' % (label, len(border)),
                bool(border) and not blind, 'border %s; blind at %s' % (['%05X' % q for q in border], ['%05X' % q for q in blind] or 'none')))
    old = os.environ.get('M15_STAMP_WIDEN')
    os.environ['M15_STAMP_WIDEN'] = str(int(old or 0) + 1)
    try:
        wblind = [q for q in border if not seen(q)]
    finally:
        if old is None: os.environ.pop('M15_STAMP_WIDEN', None)
        else: os.environ['M15_STAMP_WIDEN'] = old
    out.append(('SC3 [%s] RED: the exclusion widened by one byte (M15_STAMP_WIDEN) makes SC2 blind, and it is reported' % label, bool(border) and wblind == border,
                'widened: blind at %d of %d bordering bytes' % (len(wblind), len(border))))
    return out

def base_image(board):
    if not BASE_DEFS: raise SystemExit('REFUSED: no M15_NO_* switch found in src/ (an empty population is a refusal)')
    return image(BASE_REV, board, BASE_DEFS)

def ndiff(a, b): return len(a) != len(b) or sum(1 for x, y in zip(a, b) if x != y)

def group_N(tag='A1'):
    res = {}
    def ck(n, ok, msg=''): res[n] = bool(ok); check('%s [%s] %s' % (n, tag, NDESC[n]), ok, msg)
    base_neat, base_pb = base_image('86box-neat'), base_image('pb686')
    head_neat, head_pb = image('HEAD', '86box-neat'), image('HEAD', 'pb686')
    fb = image('HEAD', 'pb686', ('-DM15_NO_A1', '-DM15_NO_B3'))      # M15 B3 (2026-10-13): the A1 fallback is judged with the B3 group off too, so the comparison still sees only A1
    def why(a, b):       # M15 FRZFIX: the raw differing offsets, each with whether it lies in a stamp range of the two builds' own maps, and both maps
        ex = stampmap.excluded(smap(a), smap(b))
        return 'raw differing offsets %s; stamp map base: %s; head: %s' % (['%05X%s' % (i, ' (stamp)' if i in ex else ' (NOT stamp)') for i in rawdiff(a, b)], stampmap.describe(smap(a)), stampmap.describe(smap(b)))
    ck('N1', sn(base_neat, head_neat) == 0, '86box-neat head vs %s: %s differing bytes outside the stamp maps; %s' % (BASE_REV, sn(base_neat, head_neat), why(base_neat, head_neat)))
    ck('N2', sn(base_pb, fb) == 0, 'pb686 -DM15_NO_A1 -DM15_NO_B3 head vs %s: %s differing bytes outside the stamp maps; %s' % (BASE_REV, sn(base_pb, fb), why(base_pb, fb)))
    ck('N3', sn(base_pb, head_pb) > 500, 'the comparison can see a difference: pb686 with A1 differs from %s in %s bytes outside the stamp maps' % (BASE_REV, sn(base_pb, head_pb)))
    for n, ok, msg in stamp_controls(base_neat, head_neat, 'N1 86box-neat') + stamp_controls(base_pb, fb, 'N2 pb686'):
        res[n] = bool(ok); check(n, ok, msg)
    return res, (base_neat, base_pb)

NDESC = {
    'N1': 'the 86box-neat image built from HEAD equals the L0 baseline image (L0 commit, every M15_NO_* defined; both exports built outside git, same pinned date, ATLAS_STAMP_PLAIN) on every byte outside the two builds\' stamp maps (D79 correction 1: identity-neutral; the maps derived from each build\'s own listing and version.inc, never typed)',
    'N2': 'the pb686 image built from HEAD with -DM15_NO_A1 and -DM15_NO_B3 (the A1 and B3 groups both off) equals the L0 baseline pb686 image (L0 commit, every M15_NO_* defined) on every byte outside the two builds\' stamp maps',
    'N3': 'control: the pb686 image with A1 differs from the baseline outside the stamp maps (so a compare that sees nothing is not blind)',
}

# ============================================================================================ group T (M17, 2026-10-21)
# The test review (<private work folder>, top 5 #4) found that no desk test models a write to the 8042 output port made by a program that is
# not the BIOS. That is the shape of IRON-M15-S1 (docs/M15-IRON-2026-10-18.md): under HIMEM the chord set slow, SPD_CUR said slow, the CPU ran fast; INFERRED that HIMEM's own
# D1h writes for A20 carry bit 2 set. Group T puts such a write on the model between Atlas's own calls. Evidence U (Unicorn + the KM 8042 model), NOT iron.
def third_party_d1(m, data):
    """a program that is not the BIOS (HIMEM driving A20 itself) writes the output port: D1h to 64h, the data byte to 60h, through the same 8042 model the BIOS talks to"""
    m._out(m.uc, 0x64, 1, 0xD1, None)
    m._out(m.uc, 0x60, 1, data, None)

def chord(m):
    w = []
    for c in (CTRL, ALT, MINUS, BRK(MINUS), BRK(ALT), BRK(CTRL)):
        w += key(m, c)[0]
    return w

def group_T(defs=(), tag='A1'):
    defs = S1_M16 + tuple(defs)
    res = {}
    def ck(n, ok, msg=''): res[n] = bool(ok); check('%s [%s] %s' % (n, tag, TDESC[n]), ok, msg)
    # POST fast (the copy has bit 2 set, CMOS 34h bit 0 = fast), the chord sets slow, then HIMEM-style D1h DFh (A20 on, every other bit set: the speed line says fast)
    m = booted(defs, port=0x4D, cmos=cmos34(0x01))
    chord(m)
    s0, p0 = spd(m), m.port
    third_party_d1(m, 0xDF)
    s1, p1 = spd(m), m.port
    if KIND[0] == 'good':
        print('KNOWN IRON-M15-S1 on the desk (model, not iron): after the chord set slow (SPD_CUR=%02X, port %02X), a third-party D1h DFh leaves the port at %02X (bit 2 set, fast) '
              'while SPD_CUR still says %02X. In the M16 configuration of S1, which this group builds. Decided 2026-10-22 (D127): the M17 chord re-reads the port before it trusts '
              'the shadow; tests/test_m17_s1.py owns that. (Before D127 this line said the decision was not taken.)' % (s0, p0, p1, s1))
    # T1: the next Atlas A20 call puts the shadow's speed back on the line (D77: kbc_a20 takes bit 2 from SPD_CUR), with A20 as asked
    n0 = len(m.d1); K13.int15(m, 0x2401); w = m.d1[n0:]
    ck('T1', s0 == 0x80 and not p0 & 4 and p1 & 4 and s1 == 0x80 and len(w) == 1 and not w[0] & 4 and w[0] & 2 and w[0] & 0xC1 == 0xC1 and m.a20,
       'SPD_CUR %02X -> %02X, port %02X -> %02X (third party) -> 2401h writes %s' % (s0, s1, p0, p1, [hex(v) for v in w]))
    # T2: the chord after the third-party write toggles from the shadow (slow -> fast) and leaves shadow and port in agreement again
    m = booted(defs, port=0x4D, cmos=cmos34(0x01))
    chord(m)
    third_party_d1(m, 0xDF)
    w = chord(m)
    ck('T2', len(w) == 1 and w[0] & 4 and spd(m) == 0x84 and m.port & 4 and w[0] & 0xC1 == 0xC1,
       'chord writes %s, SPD_CUR=%02X, port=%02X' % ([hex(v) for v in w], spd(m), m.port))
    return res

TDESC = {
    'T1': 'after the chord set slow and a third-party D1h DFh set the line fast behind the BIOS, INT 15h 2401h writes bit 2 CLEAR (the shadow speed, slow) with A20 open and bits 0, 6, 7 set',
    'T2': 'after the same third-party write the next chord writes fast (bit 2 set, toggled from the shadow) and SPD_CUR (84h) and the port agree again',
}

# ============================================================================================ driver
def red(missed, defs, group, names):
    KIND[0] = 'other'
    r = group(tuple(defs), 'RED ' + ' '.join(d[2:] for d in defs))
    KIND[0] = 'good'
    for n in names:
        c = not r[n]
        print('PASS RED' if c else 'FAIL RED', ' '.join(defs), ('caught by ' if c else 'NOT CAUGHT by ') + n)
        if not c: missed.append('%s:%s' % (' '.join(defs), n))

CNR = []      # groups that could not run (RC1: the historical group N in a clone without the private baseline commit)
def run_group(name, results):
    missed = []
    if name == 'S':
        results['S'] = group_S()
        red(missed, ['-DBUG_M15_NOSHADOW'], group_S, ('S1', 'S2'))
        red(missed, ['-DBUG_M15_SPD_NOINIT'], group_S, ('S6',))
        # the fallback image: -DM15_NO_A1 is the M14 behaviour, so the shadow is ignored (S1 and S2 fail by design) and S3 and S4 still hold
        KIND[0] = 'other'; rf = group_S(('-DM15_NO_A1',), 'FALLBACK M15_NO_A1'); KIND[0] = 'good'
        c = (not rf['S1']) and (not rf['S2']) and rf['S3'] and rf['S4']
        print('PASS FALLBACK' if c else 'FAIL FALLBACK', '-DM15_NO_A1 ignores SPD_CUR (S1, S2 fail as in M14; S3, S4 hold)', rf)
        if not c: missed.append('M15_NO_A1:S')
    elif name == 'T':
        results['T'] = group_T()
        red(missed, ['-DBUG_M15_NOSHADOW'], group_T, ('T1',))
    elif name == 'R':
        results['R'] = group_R()
        for d, names in (('-DBUG_M15_SPD_E5E8', ('R4',)), ('-DBUG_M15_SPD_NOBITS', ('R1', 'R3')), ('-DBUG_M15_SPD_NOA20', ('R1', 'R3')),
                         ('-DBUG_M15_SPD_SHADOW_FIRST', ('R5',)), ('-DBUG_M15_SPD_UNBOUNDED', ('R5',)), ('-DBUG_M15_SPD_ABORT_D1', ('R5',)), ('-DBUG_M15_SPD_NOSTATUS', ('R5', 'R7')),
                         ('-DBUG_M15_SPD_NOCOPYGUARD', ('R7',)), ('-DBUG_M15_SPD_NOSTI', ('R8',)), ('-DBUG_M15_SPD_ALWAYSTI', ('R8',))):
            red(missed, [d], group_R, names)
        c1 = 'kbc_speed' not in B((), 'neat')[1] and 'kbc_speed' not in B(('-DM15_NO_A1',))[1] and 'kbc_speed' in B(())[1]
        check('R10 kbc_speed exists in the pb686 image only: absent from the 86box-neat image and from the pb686 -DM15_NO_A1 fallback', c1, '')
    elif name == 'C':
        results['C'] = group_C()
        for d, names in (('-DBUG_M15_C_NOREPEAT', ('C2',)), ('-DBUG_M15_C_BUFFER', ('C1',)), ('-DBUG_M15_C_IGN4F', ('C5',)), ('-DBUG_M15_C_NOMOD', ('C4',)),
                         ('-DBUG_M15_C_NOBREAK', ('C3',)), ('-DBUG_M15_C_NOKEYCLR', ('C10',)), ('-DBUG_M15_C_NOE0', ('C4',)), ('-DBUG_M15_SPD_UNBOUNDED', ('C6',)), ('-DBUG_M15_SPD_SHADOW_FIRST', ('C6',))):
            red(missed, [d], group_C, names)
        # the fallback image has no chord at all: C1 fails (no write), C4 holds (it is the M14 behaviour)
        KIND[0] = 'other'; rf = group_C(('-DM15_NO_A1',), 'FALLBACK M15_NO_A1'); KIND[0] = 'good'
        c = not rf['C1'] and rf['C4'] and rf['C8']
        print('PASS FALLBACK' if c else 'FAIL FALLBACK', '-DM15_NO_A1 has no chord (C1 fails, C4 and C8 hold)', rf)
        if not c: missed.append('M15_NO_A1:C')
        # the neat image: the same 4Ah sequence is the old behaviour (no write, key buffered); there is nothing to switch
        seq = [CTRL, ALT, MINUS, BRK(MINUS), BRK(ALT), BRK(CTRL)]
        mn = K13.post(mk2(B((), 'neat'), port=0x49))
        n0 = len(mn.d1)
        for c_ in seq: key(mn, c_)
        check('C9 [neat] the 86box-neat image has no chord: Ctrl+Alt+keypad minus writes nothing to the 8042 and the key is buffered as before (4A00)',
              mn.reached and mn.d1[n0:] == [] and bufwords(mn) == [0x4A00], 'writes %s buffer %s' % (mn.d1[n0:], [hex(v) for v in bufwords(mn)]))
    elif name == 'P':
        results['P'] = group_P()
        for d, names in (('-DBUG_M15_P_NOAPPLY', ('P1', 'P2')), ('-DBUG_M15_P_SILENTFAST', ('P1',)), ('-DBUG_M15_P_IGNLOST', ('P4', 'P9')), ('-DBUG_M15_P_VRTONLY', ('P9',)), ('-DBUG_M15_U_DEFNOT', ('P10',)), ('-DBUG_M15_P_EARLY', ('P7',)),
                         ('-DBUG_M15_P_FULLBYTE', ('P3',)), ('-DBUG_M15_P_NOWARM', ('P6',))):
            red(missed, [d], group_P, names)
        KIND[0] = 'other'; rf = group_P(('-DM15_NO_A1',), 'FALLBACK M15_NO_A1'); KIND[0] = 'good'
        c = not any(rf.values())
        print('PASS FALLBACK' if c else 'FAIL FALLBACK', '-DM15_NO_A1 applies no speed and prints no speed line (every P check fails, as in M14)', rf)
        if not c: missed.append('M15_NO_A1:P')
        img, syms = B((), 'neat')
        check('P8 [neat] the 86box-neat image has no spd_apply (no speed line there)', 'spd_apply' not in syms and 'kbc_speed' not in syms, '')
    elif name == 'N':
        # RC1 (2026-12-14): group N is a historical comparison against the private L0 baseline commit. A clone without it (the public repository) cannot run it:
        # that is COULD-NOT-RUN (exit 2), never a pass and never a crash. The functional groups do not need the history.
        import subprocess
        if subprocess.run(['git', 'cat-file', '-e', BASE_REV + '^{commit}'], cwd=str(ROOT), capture_output=True).returncode:
            CNR.append('N')
            print('COULD-NOT-RUN N [historical comparison] byte identity with the private L0 baseline commit %s, which this clone does not have' % BASE_REV)
            return missed
        r, (base_neat, base_pb) = group_N()
        results['N'] = r
        # RED: the same compare must FAIL when the speed group leaks into the neat image (the board define forced on) and when the fallback image carries an unrelated change
        leak = image('HEAD', '86box-neat', ('-DATLAS_SPEED_CTL',))
        c = sn(base_neat, leak) > 0      # M15 FRZFIX: judged by the same stamp-neutral compare as N1
        print('PASS RED' if c else 'FAIL RED', '-DATLAS_SPEED_CTL on 86box-neat', 'caught by N1 (differs in %s bytes outside the stamp maps)' % sn(base_neat, leak))
        if not c: missed.append('ATLAS_SPEED_CTL(neat):N1')
        dirty = image('HEAD', 'pb686', ('-DM15_NO_A1', '-DM15_NO_B3', '-DBUG_KBC_NOCARRY'))
        c = sn(base_pb, dirty) > 0
        print('PASS RED' if c else 'FAIL RED', '-DM15_NO_A1 -DM15_NO_B3 -DBUG_KBC_NOCARRY on pb686', 'caught by N2 (differs in %s bytes outside the stamp maps)' % sn(base_pb, dirty))
        if not c: missed.append('NO_A1+change:N2')
    elif name == 'U':
        results['U'] = group_U()
        for d, names in (('-DBUG_M15_U_FULLCOMMIT', ('U1', 'U2')), ('-DBUG_M15_U_34WHOLE', ('U3',)), ('-DBUG_M15_U_MASKFF', ('U3',)),
                         ('-DBUG_M15_U_DEFNOT', ('U2', 'U7')), ('-DBUG_M15_U_DEFWHOLE', ('U7',)), ('-DBUG_M15_U_ALWAYS34', ('U6',))):
            red(missed, [d], group_U, names)
        # the fallback image: the read-only row (U4 fails, as in M14), no speed default (U2, U7 fail). M15 L0 (review M-2): the narrow C2.2 is no longer under M15_A1, so the fallback keeps it
        # and U1 HOLDS (33h, 35h-37h never written). Before L0 the fallback rewrote 33h-37h and U1 failed: that expectation is superseded 2026-10-13 (docs/M15-L0.md).
        KIND[0] = 'other'; rf = group_U(('-DM15_NO_A1',), 'FALLBACK M15_NO_A1'); KIND[0] = 'good'
        c = rf['U1'] and not rf['U4'] and not rf['U2'] and not rf['U7']
        print('PASS FALLBACK' if c else 'FAIL FALLBACK', '-DM15_NO_A1: the row is read-only (U4 fails), no speed default (U2, U7 fail), and the narrow C2.2 stays (U1 holds: M15 L0)', rf)
        if not c: missed.append('M15_NO_A1:U')
        # the neat board has no speed line: since 0.94 its Setup has no "CPU speed" row at all (before: a read-only row "n/a (no speed control)").  Every page is drawn
        # and read, and the keys that reach the row on the PB686 are pressed, changed and saved: 34h keeps its value
        import test_setup as TS
        img, syms = B((), 'neat')
        nav = SetupNav('86box-neat')
        # 36h/37h = 0: the chipset settings on Auto. Since 0.95 34h of the NEAT ROM holds the state of those settings and a save with any set writes it (src/chipset/timing.asm)
        c5 = foreign34(0xA4); c5[0x36] = c5[0x37] = 0; fix_sums(c5)
        rows, drawn = [], True
        for p in range(len(nav.pages)):
            m = TS.setup_machine(img, syms, bytearray(c5), [TS.TAB] * p); m.call('setup_main')
            page = [TS.screen_row(m, r).strip() for r in range(4, nav.HELP)]
            drawn &= all(any(l.startswith(lab.strip()) for l in page) for lab, _ in nav.labels(p)[:1])      # the page really was read
            rows += [l for l in page if l.startswith('CPU speed')]
        m = TS.setup_machine(img, syms, bytearray(c5), SetupNav('pb686').keys('CPU speed') + [TS.RT] + TS.SAVE); m.call('setup_main')
        w = [v for r, v in m.cmos_writes if r == 0x34]
        check('U5 [neat] the 86box-neat Setup has no "CPU speed" row on any page, and a change saved where the PB686 has it leaves the value of CMOS 34h as it was',
              drawn and not rows and bool(m.cmos_writes) and all(v == 0xA4 for v in w) and m.cmos[0x34] == 0xA4,      # the NEAT ROM owns 34h: its save may write the same value back
              'pages read %s; CPU speed rows %s; %d CMOS writes, to 34h %s, 34h=%02X' % (drawn, rows, len(m.cmos_writes), w, m.cmos[0x34]))
    return missed

if __name__ == '__main__':
    groups = [a for a in sys.argv[1:] if not a.startswith('-')] or ['S', 'R', 'C', 'P', 'U', 'T', 'N']
    results, missed = {}, []
    for g in groups:
        missed += run_group(g, results)
    print('RESULT good builds: %d PASS, %d FAIL; REDs / fallbacks missed: %s; could-not-run groups: %s' % (tally['PASS'], tally['FAIL'], missed or 'none', CNR or 'none'))
    sys.exit(1 if tally['FAIL'] or missed else (2 if CNR else 0))
