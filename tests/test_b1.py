# SPDX-License-Identifier: MIT
"""B1 under Unicorn: the RAM test engine (src/core/memtest.asm), wired to Setup's Quick / Thorough option (CMOS 3Ah).
Usage: python tests/test_b1.py   (builds the image itself, once per RED switch)   B1_BOARD=86box-neat for the NEAT image (default pb686).
Evidence label U: a Python model of the CPU and of RAM that can carry an injected fault. NOT iron, NOT 86Box. The timing numbers are an instruction-count model (section T), not a measurement.
Every guard has a RED build: `-DNO_B1_*` / `-DBUG_B1_*` must make the named check FAIL (printed as 'PASS RED ...' when it does)."""
import sys, os, re, pathlib; sys.path.insert(0, 'tests')
from memmodel import *
ROOT = pathlib.Path(__file__).resolve().parent.parent
tally = {'PASS': 0, 'FAIL': 0}
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', msg)
# ============================================================================== section T first: spec list (written before the code; every item below has a check)
# S1 clean RAM passes Quick and Thorough, end state ALL ZERO (valid parity), nothing unwritten is read, KB count = base 635 + extended
# S2 a stuck bit is FOUND (address, bit mask, kind) in base and in extended memory, by Quick where the cell is in the Quick sample and by Thorough anywhere
# S3 an open address line, an aliased window are found by Quick
# S4 policy: extended fault = non-fatal, CMOS 30h/31h shortened, POST goes on; base fault = fatal, halt with a message
# S5 never touches the private block, the IVT/BDA/stack; a warm boot skips the test (B4 holds the full warm matrix)
# S6 progress on screen and on the COM1 mirror, KB counted
# S7 timing: Quick at 2 MB well under 1 s (instruction-count model), 16 MB inside the 6 s POST budget
RAM = 1280                                   # 1 MB + 256 KB extended: blocks 10h..13h
EXT0 = 0x100000

# ---------------------------------------------------------------------------- S1 clean RAM
# F-KBR-1: the POST stack (ivt_settle: POST_SS:POST_SP, parsed from src/core/ivt.asm, the default branch) leaves stale words below POST_SP that may equal a poison byte by chance when code moves.
# The excluded range is [lowest address a push/call wrote on that stack during THIS run, POST_SP): derived from the source and the run, never typed. S1d excludes only it.
_iv = (ROOT / 'src' / 'core' / 'ivt.asm').read_text()
_pm = re.search(r'^%else\s*\nPOST_SS equ (0x[0-9A-Fa-f]+|\d+)\s*\nPOST_SP equ (0x[0-9A-Fa-f]+|\d+)\s*\n%endif', _iv, re.M)
POST_SS_V, POST_SP_V = (int(_pm.group(1), 0), int(_pm.group(2), 0)) if _pm else (None, None)
stk_w = []
def stk_hook(m, syms):
    def h(uc, access, a, size, value, ud):
        if uc.reg_read(UC_X86_REG_SS) == POST_SS_V and a == uc.reg_read(UC_X86_REG_SP) - size: stk_w.append(a)      # a PUSH / CALL / INT frame on the POST stack (the write lands at SP - size)
    m.uc.hook_add(UC_HOOK_MEM_WRITE, h, None, 0, POST_SP_V - 1 if _pm else 0)
m, syms, ok = run(ram_kb=3072, hook=stk_hook if _pm else None)
v = verdict(m)
base_kb = (PRIV_KB * 1024 - 0x1000) // 1024
check('S1a clean 3 MB machine, Quick: POST reaches INT 19h, verdict PASS, no fault', ok and v['stat'] == 1 and v['n'] == 0 and v['mode'] == 0, f"at={m.at:X} {v}")
check('S1b the KB count is exactly base (0000:1000 up to the private block) + extended', v['kb'] == base_kb + 2048, f"counted {v['kb']} KB, expected {base_kb} + 2048")
scr = screen(m)
check('S1c the verdict is on the screen: "Quick memory test" with "N KB OK"', scr.report('Quick memory test') == f'{base_kb + 2048} KB OK' and scr.report('Thorough test') is None, scr.report('Quick memory test'))
STK = (min(stk_w), POST_SP_V) if _pm and stk_w else None                    # [lo, hi) of the POST stack; None = could not derive (S1d0 FAILS, S1d excludes nothing)
def unwritten(m, ranges, excl):
    """bytes still equal to their poison value, not counting [excl[0], excl[1]) (the POST stack)"""
    u = 0
    for a, n in ranges:
        cur = m.mem(a, n); pz = POISON[a:a + n]
        u += sum(1 for i, (x, y) in enumerate(zip(cur, pz)) if x == y and not (excl and excl[0] <= a + i < excl[1]))
    return u
unw = unwritten(m, ((0x500, 0xA0000 - 0x500), (0x100000, 0x200000)), STK)
check('S1d0 the POST stack range is derived: POST_SS:POST_SP parsed from ivt.asm, lowest push seen in this run, every push inside [lo, POST_SP)', STK is not None and all(STK[0] <= a < STK[1] for a in stk_w) and POST_SS_V == 0, f"STK={STK and (hex(STK[0]), hex(STK[1]))} pushes={len(stk_w)}")
def nz(m, lo, hi): return [a for a in range(lo, hi, 4096) if any(m.mem(a, min(4096, hi - a)))]
low_nonzero = nz(m, 0x1000, PRIV_KB * 1024)
ext_nonzero = [a for a in nz(m, EXT0 + 16, EXT0 + 0x200000)]                # (the first 16 bytes of 1 MB: the MODEL's A20-closed alias of the IVT, written by a20_post's HMA read after the test)
check('S1d end state: every byte of the tested base memory and of all 2 MB extended memory is ZERO (valid parity), no poison left', not low_nonzero and not ext_nonzero and unw == 0, f"nonzero 4K pages low={len(low_nonzero)} ext={len(ext_nonzero)} unwritten={unw}")
# S1d RED (F-KBR-1): the exclusion is exactly the stack, no wider. Plant the poison byte at chosen addresses of an otherwise-zero image and count again.
class _M:
    def __init__(s, ov): s.ov = ov
    def mem(s, a, n): return bytes(s.ov.get(a + i, 0) for i in range(n))
def _unw_with(addrs, excl):
    return unwritten(_M({x: POISON[x] for x in addrs}), ((0x500, 0xA0000 - 0x500),), excl)
if STK:
    lo, hi = STK; mid = lo + (hi - lo) // 2
    check('S1d RED a stale poison byte inside the stack range is NOT counted (the F-KBR-1 leftover)', _unw_with([mid], STK) == 0, _unw_with([mid], STK))
    check('S1d RED the stack range ends where the stack does: poison at lo-1 and at 0x500 IS caught, poison at POST_SP IS caught', _unw_with([lo - 1], STK) == 1 and _unw_with([0x500], STK) == 1 and _unw_with([hi], STK) == 1, f'{_unw_with([lo - 1], STK)} {_unw_with([0x500], STK)} {_unw_with([hi], STK)}')
    check('S1d RED with no exclusion the same inside byte IS counted (the old behaviour)', _unw_with([mid, lo - 1], None) == 2, _unw_with([mid, lo - 1], None))
# S1e (D155 A, 2026-10-24; D144: fixture invalidated by an intentional contract change; semantic assertion retained; no acceptance threshold relaxed).
# a20_wopen now reads FFFF:0010 (= EXT0 with the gate open) before anything is written, and writes nothing when the gate reads open, so EXT0 is read unwritten
# twice (that read, then the probe's own word-0 read of block 10h) and every other block's word 0 once. The judge names that exact multiset, derived from RAM3.
# [Superseded 2026-10-24: "the only such reads are the probe own word-0 reads, which run with NMI masked", judged as every offset 0 and at most 32 reads.]
import collections
RAM3 = 3072                                                                  # the machine of S1a (run(ram_kb=3072) above)
def s1e_ok(events):
    n = (RAM3 - 1024) // 64
    want = {EXT0: 2, **{EXT0 + i * 0x10000: 1 for i in range(1, n)}}
    return collections.Counter(a for a, nm, en in events) == want and all(nm for a, nm, en in events)
def s1e_msg(events):
    return f"events={len(events)} by address={dict(sorted((hex(k), v) for k, v in collections.Counter(a for a, nm, en in events).items())[:4])}... NMI unmasked at {[hex(a) for a, nm, en in events if not nm][:4]}"
check("S1e no read of an unwritten extended location after the F1 fill (the iron IOCHK of F1): the only such reads are the probe's word-0 read of each block plus a20_wopen's one FFFF:0010 read before the fill, every one with NMI masked",
      s1e_ok(m.events), s1e_msg(m.events))
_m0, _s0, _ok0 = run(defs=('-DM17_NO_A20CHK',), ram_kb=RAM3)
check('S1e RED -DM17_NO_A20CHK (no gate check: one unwritten read at EXT0, the probe\'s) FAILS S1e', not s1e_ok(_m0.events), s1e_msg(_m0.events))
def _unmask(m, syms):                                                        # fixture: a port-70h write with bit 7 clear recorded just before a20_wopen runs
    a = 0xF0000 + syms['a20_wopen']
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: m.pw.append((0x70, 0x00)), None, a, a)
_m1, _s1, _ok1 = run(ram_kb=RAM3, hook=_unmask)
check('S1e RED NMI unmasked at a20_wopen\'s read (a 70h write with bit 7 clear injected at its entry) FAILS S1e', any(not nm for a, nm, en in _m1.events) and not s1e_ok(_m1.events), s1e_msg(_m1.events))
snap = m.snap
check('S1f the private block is intact after the test (header ATLP, complement, length 400h) and 40:13 = 639', snap[:4] == b'ATLP' and snap[4:8] == bytes(255 - b for b in b'ATLP') and int.from_bytes(snap[8:10], 'little') == 0x400 and rd(m, 0x413) == 639, '')
check('S1g IVT entry 19h and BDA intact: INT 19h vector = F000:int19, BDA memory size 639, equipment word present', rd(m, 0x19 * 4) == syms['int19'] and rd(m, 0x19 * 4 + 2) == 0xF000 and rd(m, 0x410) != 0xFFFF, '')
check('S1h the shutdown resume left no stray vector: 40:67/69 = 0 and 0000:FFFC = 0', rd(m, 0x467, 4) == 0 and rd(m, 0xFFFC, 4) == 0, f"{rd(m, 0x467, 4):X} {rd(m, 0xFFFC, 4):X}")
check('S1i extended memory size unchanged by a clean test (CMOS 30h/31h = 2048 KB)', m.cmos[0x30] | m.cmos[0x31] << 8 == 2048, '')
check('S1j resets: power-on + probe + one per 1 MB session = 4 (the sessions are real CPU resets in the model)', m.resets == 4, f'{m.resets}')

m, syms, ok = run(thorough=True)
v = verdict(m)
check('S1k Thorough on clean RAM: header says Thorough, verdict PASS, KB counted, all zero afterwards', ok and v['stat'] == 1 and v['mode'] == 1 and v['kb'] == base_kb + 256 and screen(m).report('Thorough test') == f'{base_kb + 256} KB OK' and screen(m).report('Quick memory test') is None
      and not nz(m, 0x1000, PRIV_KB * 1024) and not nz(m, EXT0 + 16, EXT0 + 0x40000), f'{v}')

# ---------------------------------------------------------------------------- S2/S3 injected faults (the scenarios the RED builds are run against)
EXT_STUCK = EXT0 + 0x10000 + 5 * 128 + 4               # block 11h, group 5, word 2: in the Quick sample
BASE_STUCK = 0x20000 + 3 * 128 + 6                      # base, in the sample
EXT_THIN = EXT0 + 0x20000 + 9 * 128 + 40                # block 12h, group 9, word 20: NOT in the Quick sample
EXT_WALK = EXT0 + 0xFFFC                                # block 10h, last-but-one word (offset FFFCh): only the walking test reads it
scen = {}
def scenario(name, defs=(), thorough=False, faults=(), ram=RAM):
    m, syms, ok = run(defs, ram_kb=ram, thorough=thorough, faults=faults)
    scen[name] = (m, syms, ok, verdict(m))
    return scen[name]
def found(name, phys, kinds=(1,), mask=None):
    m, syms, ok, v = scen[name]
    return any(e[0] == phys and e[1] in kinds and (mask is None or e[2] == mask) for e in v['ent'])

# S2a: stuck-at-1 in extended memory, inside the Quick sample
f_ext = lambda m: m.stuck(EXT_STUCK, set=0x0008)
m, syms, ok, v = scenario('ext_quick', faults=[f_ext])
check('S2a Quick finds a stuck-at-1 bit (bit 3) in extended memory at the exact address, mask 0008h, kind data', found('ext_quick', EXT_STUCK, (1,), 0x0008), f"{[(hex(a), k, hex(x)) for a, k, x in v['ent']]}")
check('S2b policy: an extended fault is NOT fatal: POST reaches INT 19h, verdict FAULT, CMOS 30h/31h shortened to the blocks below the fault (64 KB)',
      ok and v['stat'] == 2 and m.cmos[0x30] | m.cmos[0x31] << 8 == 64, f"at={m.at:X} stat={v['stat']} ext={m.cmos[0x30] | m.cmos[0x31] << 8}")
t = screen(m)
check('S2c screen: "RAM fault at 110284h, differing bits 0008h: data / pattern" and "Extended memory reduced to 64 KB"', t.has('RAM fault at 110284h, differing bits 0008h: data / pattern', LOG) and t.has('Extended memory reduced to 64 KB', LOG), '')
check('S2d the window with the fault is left zero apart from the stuck cell, the others are zero', not any(m.mem(EXT0 + 0x10000, 0x10000)[:0x284]) and not any(m.mem(EXT0 + 0x20000, 0x10000)), '')

# S2e: stuck-at-0 in base memory (sampled): fatal halt
f_base = lambda m: m.stuck(BASE_STUCK, clr=0x0080)
m, syms, ok, v = scenario('base_quick', faults=[f_base])
check('S2e Quick finds a stuck-at-0 bit (bit 7) in base memory at the exact address (kind data, mask 0080h)', found('base_quick', BASE_STUCK, (1,), 0x0080), f"{[(hex(a), k, hex(x)) for a, k, x in v['ent']]}")
check('S2f policy: a base-memory fault is FATAL: POST does NOT reach INT 19h, the screen says so', not ok and screen(m).has('Base memory fault: system halted', LOG) and v['stat'] == 2, f"at={m.at:X}")

# S2g/h: a cell outside the Quick sample: Quick misses it (the stated limit), Thorough finds it
f_thin = lambda m: m.stuck(EXT_THIN, set=0x0100)
m, syms, ok, v = scenario('thin_quick', faults=[f_thin])
check('S2g the stated limit: Quick does NOT see a stuck cell outside its 1/8 sample (verdict PASS)', v['stat'] == 1 and v['n'] == 0, f"{v}")
m, syms, ok, v = scenario('thin_thor', thorough=True, faults=[f_thin])
check('S2h Thorough finds the same stuck bit (bit 8) at the exact address', found('thin_thor', EXT_THIN, (1, 2), 0x0100), f"{[(hex(a), k, hex(x)) for a, k, x in v['ent']]}")

# S2i: the walking test's own word (last but one of a window), not in the sample and not an address-test word
f_walk = lambda m: m.stuck(EXT_WALK, set=0x4000)
m, syms, ok, v = scenario('walk', faults=[f_walk])
check('S2i Quick finds a stuck bit that only the walking-bit test touches (block 10h, offset FFFCh)', found('walk', EXT_WALK, (1,)), f"{[(hex(a), k, hex(x)) for a, k, x in v['ent']]}")

# S3a/b/c: address-line and window faults
f_a12 = lambda m: m.addr_line(EXT0 + 0x20000, EXT0 + 0x28000, 4)
m, syms, ok, v = scenario('a12', faults=[f_a12])
check('S3a Quick finds an open address line (A4 open on reads in the first half of block 12h: a line the 1/8 sample never reaches and the walking words do not touch): kind address', any(k == 2 and EXT0 + 0x20000 <= a < EXT0 + 0x30000 for a, k, x in v['ent']), f"{[(hex(a), k, hex(x)) for a, k, x in v['ent']]}")
f_alias = lambda m: m.window_alias(EXT0, EXT0 + 0x20000, 0x10000)
m, syms, ok, v = scenario('alias', defs=('-DM18_NO_IS13',), faults=[f_alias])      # 2026-10-26: M18 IS-13's probe stops before an alias of 1 MB,
# so the RAM test would never meet this one; S3b judges the RAM test, so its probe is the M17 one (IS-13 itself: tests/test_m18_mem.py IS13)
check('S3b Quick finds two windows that are one (blocks 10h and 12h decode the same cells): the later window sees the earlier tag (kind 1 or 3)', any(k in (1, 3) and a in (EXT0, EXT0 + 0x20000) for a, k, x in v['ent']), f"{[(hex(a), k, hex(x)) for a, k, x in v['ent']]}")
f_balias = lambda m: m.window_alias(0x1000, 0x21000, 0x10000)
m, syms, ok, v = scenario('balias', faults=[f_balias])
check('S3c the same in base memory (windows 0 and 2 decode the same cells): detected, POST halts (base fault)', any(k in (1, 3) and a in (0x1000, 0x21000) for a, k, x in v['ent']) and not ok, f"{[(hex(a), k, hex(x)) for a, k, x in v['ent']]} at={m.at:X}")

# ---------------------------------------------------------------------------- S4/S5: the RED matrix
def red(name, defs, scen_name, faults, thorough=False, expect_missed=True, ram=RAM, what=''):
    m, syms, ok, v = scenario(scen_name + '/' + name, defs=defs, thorough=thorough, faults=faults, ram=ram)
    return m, syms, ok, v
m, syms, ok, v = red('NO_B1_TEST', ('-DNO_B1_TEST',), 'ext_quick', [f_ext])
check('RED NO_B1_TEST: the test disabled, the injected stuck bit (S2a) goes unseen (verdict never set, no fault, no "Memory test" line)', v['stat'] == 3 and v['n'] == 0 and not screen(m).report('Memory test') and not screen(m).report('Quick memory test') and not screen(m).report('Thorough test'), f"{v}")
m, syms, ok, v = red('NO_B1_MARCH', ('-DNO_B1_MARCH',), 'ext_quick', [f_ext])
check('RED NO_B1_MARCH: without the sampled march the sampled stuck bit (S2a) is missed', v['n'] == 0 and v['stat'] == 1, f"{v}")
m, syms, ok, v = red('NO_B1_ADDR', ('-DNO_B1_ADDR',), 'a12', [f_a12])
check('RED NO_B1_ADDR: without the address test the open address line (S3a) is missed', not any(k == 2 for a, k, x in v['ent']) and v['n'] == 0, f"{v}")
m, syms, ok, v = red('NO_B1_WALK', ('-DNO_B1_WALK',), 'walk', [f_walk])
check('RED NO_B1_WALK: without the walking test the stuck bit of S2i is missed', v['n'] == 0 and v['stat'] == 1, f"{v}")
m, syms, ok, v = red('NO_B1_THOROUGH', ('-DNO_B1_THOROUGH',), 'thin_thor', [f_thin], thorough=True)
check('RED NO_B1_THOROUGH: the Setup option "Thorough" does nothing extra, the thin stuck bit of S2h is missed', v['n'] == 0 and v['stat'] == 1 and v['mode'] == 1, f"{v}")
m, syms, ok, v = red('NO_B1_TAGS', ('-DNO_B1_TAGS', '-DM18_NO_IS13'), 'alias', [f_alias])      # the same probe as S3b, as above
check('RED NO_B1_TAGS: without the window tags the aliased windows of S3b are missed', not any(k == 3 for a, k, x in v['ent']), f"{v}")
# M12-B1CRASH: a wrecked machine runs on chaotically (its path depends on the exact ROM bytes, version stamp included) and can fault Unicorn 2.1.4 NATIVELY (host access violation)
# long after the verdict is decided. Bound the two wreck REDs by the instruction count a HEALTHY 1 MB machine needs to reach INT 19h (measured here, not typed), doubled:
# a machine that has not reached INT 19h in twice the healthy time has not reached it. The bound is a measurement, never a way to turn a crash into a PASS (a crash inside it still aborts the suite).
_cnt = [0]
def _count(m, syms): m.uc.hook_add(UC_HOOK_CODE, lambda *a: _cnt.__setitem__(0, _cnt[0] + 1))
_m, _s, _ok = run((), ram_kb=1024, hook=_count)
print('INFO  RED bound control: a healthy 1 MB machine reaches INT 19h in', _cnt[0], 'instructions; wreck REDs are bounded at twice that')
if not _ok:     # UXP2 UX-X-05: the healthy build failing to boot is a FAIL of the build under test; the two wreck REDs it bounds could not run
    print('FAIL RED bound control: a healthy 1 MB machine reaches INT 19h | it did not (%d instructions)' % _cnt[0])
    print('COULD-NOT-RUN RED BUG_B1_TOP, RED BUG_B1_LOWSTART | their instruction bound is measured on that healthy machine, so it is meaningless')
    sys.exit(1)
WRECK_BOUND = 2 * _cnt[0]
def red_w(name, defs):
    m, syms, ok = run(defs, ram_kb=1024, max_insn=WRECK_BOUND)
    return m, syms, ok
m, syms, ok = red_w('BUG_B1_TOP', ('-DBUG_B1_TOP',)); v = verdict(m)
sn = m.snap or m.mem(PRIV_PHYS, 0x400)
check('RED BUG_B1_TOP: a test that runs through the private block destroys it (S1f must FAIL)', not (sn[:4] == b'ATLP' and int.from_bytes(sn[8:10], 'little') == 0x400), f"hdr={sn[:4]!r}")
m, syms, ok = red_w('BUG_B1_LOWSTART', ('-DBUG_B1_LOWSTART',))
check('RED BUG_B1_LOWSTART: a test that starts at 0000:0000 tramples the IVT/BDA/stack (S1g must FAIL: INT 19h not reached, or the vector gone)', not (ok and rd(m, 0x19 * 4) == syms['int19'] and rd(m, 0x413) == 639), f"ok={ok} vec={rd(m, 0x19 * 4):X} 40:13={rd(m, 0x413)}")

# ---------------------------------------------------------------------------- S6 the COM1 mirror
def mirror_hook(m, syms):
    m.com = bytearray()
    a = 0xF0000 + syms['post_mirror']
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: m.com.append(uc.reg_read(UC_X86_REG_AX) & 255), None, a, a)
m, syms, ok = run(ram_kb=RAM, hook=mirror_hook)
txt = bytes(m.com).decode('latin1')
check('S6a every character POST prints goes through the COM1 mirror hook, including the progress and the verdict line', 'Memory test (Quick): 635 KB' in txt and f'Memory test (Quick): {base_kb + 256} KB OK' in txt, f'{len(txt)} chars')
check('S6b progress counts up: the mirror saw 64 KB, 128 KB, ... 576 KB, 635 KB (base windows) and base + 256 KB (the extended session)', all(f'Memory test (Quick): {k} KB' in txt for k in (64, 128, 576, base_kb, base_kb + 256)), '')

# ---------------------------------------------------------------------------- S7 the timing model
from capstone import Cs, CS_ARCH_X86, CS_MODE_16
cs_ = Cs(CS_ARCH_X86, CS_MODE_16)
def clocks(ins, taken):
    """Intel 80286 data-sheet clocks, real-address mode, 0 wait states, instruction prefetch assumed to keep up (a stated model, not a measurement)."""
    mn, op = ins.mnemonic, ins.op_str
    mem = '[' in op
    imm = bool(re.search(r'(^|, )(0x)?[0-9a-f]+$', op)) and not mem and not re.search(r'[a-z]{2}$', op.split(',')[-1].strip())
    if mn in ('lodsw',): return 5
    if mn == 'stosw': return 3
    if mn == 'scasw': return 7
    if mn.startswith('rep'): return 4
    if mn == 'loop': return 8 if taken else 4
    if mn in ('jmp',): return 7
    if mn.startswith('j'): return 7 if taken else 3
    if mn == 'call': return 7
    if mn == 'ret': return 11
    if mn in ('push',): return 3
    if mn in ('pop',): return 5
    if mn == 'pusha': return 17
    if mn == 'popa': return 19
    if mn in ('shl', 'shr', 'sar', 'sal'): return 5 + (int(op.split(',')[-1], 0) if re.search(r'0x[0-9a-f]+$|\d+$', op) and not mem else 1)
    if mn in ('inc', 'dec', 'not', 'neg'): return 7 if mem else 2
    if mn in ('clc', 'stc', 'cld', 'cli', 'sti'): return 2
    if mn == 'lea': return 3
    if mn == 'mov':
        if op.split(',')[0].strip() in ('ds', 'es', 'ss'): return 2
        dst = op.split(',')[0]
        if '[' in dst: return 3
        if mem: return 5
        return 2
    if mn in ('or', 'and', 'xor', 'add', 'sub', 'cmp', 'test'):
        dst = op.split(',')[0]
        if mem:
            if mn == 'cmp' or mn == 'test': return 6 if imm else 6
            return 7
        return 3 if imm else 2
    return 3
def measured(ram_kb, thorough, defs=()):
    img, syms = build(tuple(defs), board=board)
    lo, hi = 0xF0000 + syms['mt_win'], 0xF0000 + syms['mt_pm']
    counts, taken = {}, {}
    st = {'prev': None, 'psz': 0}
    def hk(uc, ad, sz, ud):
        counts[ad] = counts.get(ad, 0) + 1
        p = st['prev']
        if p is not None and ad != st['pend']:
            taken[p] = taken.get(p, 0) + 1
        st['prev'], st['pend'] = ad, ad + sz
    def setup(m, syms2):
        m.uc.hook_add(UC_HOOK_CODE, hk, None, lo, hi - 1)
    m, syms2, ok = run(defs, ram_kb=ram_kb, thorough=thorough, hook=setup, poison=False)
    code = bytes(m.mem(lo, hi - lo))
    cyc = ninst = 0
    for ad, c in counts.items():
        ins = next(cs_.disasm(bytes(m.mem(ad, 15)), ad))
        t = taken.get(ad, 0)
        if ins.mnemonic.startswith('rep'):
            # Unicorn calls the hook once per REP iteration (verified: the counts equal the iterations), so c = iterations: 3 clocks per STOSW, 4 per LODSW/MOVSW (+4/+5 start-up per execution, negligible)
            cyc += c * (4 if ('lods' in ins.mnemonic or 'movs' in ins.mnemonic) else 3)
            ninst += c
            continue
        cyc += c * clocks(ins, False) + t * (clocks(ins, True) - clocks(ins, False))
        ninst += c
    return m, ok, cyc, ninst, counts

m2, ok2, cyc2, n2, _ = measured(3072, False)
v2 = verdict(m2)
mhz = 12.0
print('INFO  Quick, 2 MB extended + 635 KB base (model): engine instructions executed', n2, 'clocks', cyc2, f'= {cyc2 / mhz / 1e6:.3f} s at {mhz:.0f} MHz, 0 wait states')
check('S7a model: Quick on the 2 MB PB686 (635 KB base + 2048 KB extended) adds well under 1 s of engine time', ok2 and v2['stat'] == 1 and cyc2 / (mhz * 1e6) < 0.5, f'{cyc2 / mhz / 1e6:.3f} s (limit 0.5 s = "well under 1 s")')
# 16 MB: the engine cost is linear in the number of words tested (per-window cost is constant): scale from the measured per-KB cost
per_kb = cyc2 / v2['kb']
t16 = per_kb * (635 + 15360) / (mhz * 1e6)
check('S7b model: Quick on a 16 MB board (635 KB base + 15360 KB extended) costs under 3 s of engine time (the POST budget of D24 is 6 s in total; the F1 fill is about 2 s of it)', t16 < 3.0, f'{t16:.2f} s')
mt, okt, cyct, nt, _ = measured(1280, True)
vt = verdict(mt)
per_kb_t = cyct / vt['kb']
print(f'INFO  Thorough (model): {per_kb_t * 2048 / mhz / 1e6:.1f} s for 2 MB, {per_kb_t * 16384 / mhz / 1e6:.1f} s for 16 MB at {mhz:.0f} MHz (opt-in)')
check('S7c model: Thorough costs more than Quick per KB (it does something), and passes clean RAM', okt and vt['stat'] == 1 and per_kb_t > 3 * per_kb, f'{per_kb:.0f} vs {per_kb_t:.0f} clocks per KB')

print(f"RESULT {tally['PASS']} PASS {tally['FAIL']} FAIL")
sys.exit(1 if tally['FAIL'] else 0)
