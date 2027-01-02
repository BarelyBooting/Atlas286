# SPDX-License-Identifier: MIT
"""M17 B1-01 (RULED, D143 1A, 2026-10-24): A20 is checked before the extended-memory probe and before the RAM test's protected-mode session.
Evidence U (Unicorn): a model of the CPU, RAM and 8042; no timing; NOT iron, NOT 86Box (86Box COULD-NOT-RUN: it cannot hold the gate shut).
D143 1A items 2 and 3 (added 2026-10-24, lane b101-land): the gate is seen open by a WRITE-FIRST check, a20_wopen (src/core/at.asm, beside a20_test, which is
unchanged): X at 0000:0000, NOT X at FFFF:0010, read 0000:0000 (X open, NOT X closed), 0000:0000 put back; nothing above 1 MB is read before it is written
(test_b1 S1e stays at 32).  At the RAM-test site a gate that will not open prints the approved line "A20 gate: not open, extended memory not used" (its own
table row, class N) in place of the "RAM fault at ... test aborted" wording, and no RAM-EX.
D155 A (the owner, 2026-10-24; supersedes the write-first order of D143 1A item 3 where they differ): a20_wopen reads 0000:X and FFFF:(X+10h) first and writes
nothing when they differ (the gate is open); only when they match does it write-test a scratch word below 64 KB that Atlas owns (not the IVT), saved and
restored with IF = 0. "No IVT writes outside installers" stays an unqualified audit rule (tools/f3/audit.py, test_m12_ivt: not changed here). Reason
(D155): CLI does not mask NMI, parity is armed after B1-09, and a fault inside the window would vector through a broken vector 0. Rows M8-M10, A9, B10 and
C4 are its REDs; M6, C3, A2/B2's exemption and A8/B6's restore were rewritten for it (D144: fixture invalidated by an intentional contract change; semantic
assertion retained; no acceptance threshold relaxed), the superseded wording kept beside each.
    python tests/test_m17_a20chk.py      (builds pb686 and 86box-neat, then pb686 once per RED switch; exit 1 on a FAIL or a RED not caught, 2 on could-not-run)

THE PROBLEM.  ext_probe (src/core/cmos.asm) and mt_pm (src/core/memtest.asm) send the A20 open command (kbc_a20, AL = 2), ignore its CF and never look at
the gate, then enter protected mode and write from 1 MB up.  POST's own gate test (a20_post) runs only after both.  With the gate closed, linear 1 MB + x
is x: the probe's test words pass on conventional memory (extended memory is sized wrong), its F1 fill writes zeros over 0-64 KB (IVT, BDA, the probe GDT
at 0000:0700, POST's stack at 0000:0300), and the RAM test pattern-fills the same 64 KB.

THE MODEL (StuckA20, this file; tests/harness.py and tests/memmodel.py are not changed).  A B1M (tests/memmodel.py) with a20_mode 'noopen' (the 8042 takes
every command, D1h data is ignored, so kbc_a20 returns CF clear) and REAL aliasing: one host buffer (ctypes) is mapped twice with uc.mem_map_ptr, at 000000h
and at 100000h, for A0000h bytes.  A read or write at 100000h + x IS the cell x, for x < A0000h.  100000h + A0000h up to 1FFFFFh is left unmapped (open
bus: reads FFh, writes dropped): on iron with A20 low that range is the alias of A0000h-FFFFFh, the VGA window (not decoded in text mode, INFERRED), the
option ROMs and the BIOS ROM, none of which passes the probe's write/read test.  2 MB and up is open bus too: the board has no RAM there, and the probe
and the RAM test never get past their first failing 64 KB block anyway.  Every guest write at 100000h-19FFFFh is counted (a write that, through the closed
gate, lands in conventional memory).  The old flat models do not alias writes (tests/harness.py maps 1 MB up flat; B1M aliases READS of the first
64 KB only, for a20_test): rows M1-M4 show the difference.

rows (A, B on pb686 and 86box-neat; C on pb686 1280 KB and 3072 KB and 86box-neat 1280 KB):
  M1  stuck model: a20_test (the ROM's own routine) answers 0 (gate closed)
  M2  stuck model: a guest word write at FFFF:1010 (linear 101000h) reads back at 0000:1000
  M3  normal B1M, gate open: a20_test answers 1 and the same write does NOT appear at 0000:1000
  M4  INFO: the plain tests/harness.py Machine (2 MB, gate flag closed): a20_test answers 1, a write at 1 MB does not alias (why this file has its own model)
  M5  stuck model: a20_wopen called alone returns CF set (not open), 0000:0000 holds what it held before the call, and every byte below 1 MB it wrote holds
      its entry value at the return (D155 A: the scratch word, and the NOT X word that reaches it through the shut gate)
  M6  normal B1M, gate open: a20_wopen returns CF clear, 0000:0000 unchanged, and it wrote nothing at all (D155 A: the read pair differed)
      [Superseded 2026-10-24 by D155 A: "0000:0000 is put back, the word at 100000h was written (not poison) and never read unwritten" (write-first).]
  M7  a20_test is byte-identical in the default image and the -DM17_NO_A20CHK image (D143 1A item 3: a new routine, not a change to a20_test)
  M8  (D155 A) stuck model, NMI model: at every instruction boundary of a20_wopen inside its write window (a byte below 1 MB it wrote does not hold its
      entry value) an NMI would fetch vector 2 and find vector 0 as installed at entry; the window must exist (a run with no window is a FAIL, not a pass)
  M9  (D155 A) stuck model, #DE model: the same boundaries, a divide error fetches vector 0 as installed at entry
  M10 (D155 A) stuck model: the IVT (a20_wopen's own stack frame excepted, derived from SS:SP) is the same at every boundary and at the return as at
      entry, and its checksum (sum of the 512 words) is unchanged.  The fault models are a vector-fetch model: the vector the CPU would load at that
      boundary is compared with the installed one; the handler is not run.
  A   stuck gate, cold POST, CMOS 30h/31h preset to a stale 1024 KB:
      A1 no protected-mode entry: the LMSW of ext_probe and of mt_pm (found by disassembling each routine in the image) never runs
      A2 no guest write lands at 100000h-19FFFFh (none reaches conventional memory through the gate), except a20_wopen's own NOT X word (its scratch word
         through the shut gate; A8 shows every byte it wrote put back)
         [Superseded 2026-10-24 by D155 A: the exempt word was "at 100000h (= 0000:0000 through the shut gate)"; the probe word moved off the IVT.]
      A3 no CPU reset and no shutdown code 0Ah written: the probe goes on into POST without the 8042 pulse
      A4 the probe stores 0 KB: the CMOS writes to 30h/31h made before memtest_post's first instruction are 00h, 00h; COM1 says "Extended memory (sized):
         0 KB"; no "initialised" line; 30h/31h = 0 at INT 19h.  (The RAM test runs BEFORE the sized line is printed, so the final value alone cannot tell the
         probe's 0 from the RAM test's reduction: the writes are split at memtest_post.)
      A5 POST reaches INT 19h
      A6 a20_post reports A20-NO: A20_RES = 1, checkpoint FEh, "POSTERR FE N A20-NO" on COM1, the text on screen
      A7 the RAM test tests base memory only and passes (MT_STAT = 1, no RAM-EX line, no A20-not-open line: the probe site keeps A20-NO alone)
      A8 the gate check ran from ext_probe, every call with IF = 0 and NMI masked (the last port-70h write had bit 7 set), and 0000:0000 was the
         same at each return as at its entry, and so was every byte below 1 MB a20_wopen wrote (D155 A)
      A9 (D155 A) M8-M10 over every a20_wopen call of this POST: IVT unchanged at every boundary and the return, checksum unchanged, NMI and #DE models
         intact inside the write window, a window at every ext_probe call
  B   stuck gate, the RAM test's extended path reached with a size: at memtest_post's first instruction CMOS 30h/31h is set to 256 KB (as if the gate
      had stuck after the probe)
      B1 no LMSW at all (mt_pm does not enter protected mode)
      B2 no guest write lands at 100000h-19FFFFh (a20_wopen's own word excepted, as A2)
      B3 no CPU reset and no shutdown code 0Ah
      B4 MT_STAT = 4 (D150: a stuck gate is its own outcome, a value distinct from 0-3 in src/core/priv.inc), one entry, kind 5 (A20 not open) at
         100000h; CMOS 30h/31h = 0 at INT 19h; the approved line "A20 gate: not open, extended memory not used" on screen and on COM1, after the
         verdict line, right after the POSTERR line of the table row that carries that text (class N; the row is found by its text, never typed); no
         "RAM fault at" line, no RAM-EX, no "Extended memory reduced"
         [Superseded 2026-10-24 by D150: B4 asked for MT_STAT = 2 (the FAULT verdict); D143 1A had kept 2 so that MT_SAFE stays 0.]
      B5 POST reaches INT 19h and a20_post reports A20-NO
      B6 the gate check ran from mt_pm as well, with IF = 0, NMI masked and 0000:0000 and its scratch word put back (as A8)
      B10 (D155 A) the stuck-gate verdict path: MT_STAT 4, and A9's assertions over every a20_wopen call of the run, a window at every mt_pm call
      B7 (D150, added 2026-10-24) the verdict line is "Memory test (Quick): <n> KB tested, extended not tested (A20)", <n> = MT_KB (the KB actually
         tested), on COM1 and on screen; "FAULT", "RAM fault" and "RAM-EX" are absent from COM1 and the screen
      B8 (D150) the same with Setup's Thorough test (CMOS 3Ah bit 0): "Memory test (Thorough): <n> KB tested, extended not tested (A20)" (the mode word
         is the one the verdict line already uses), MT_STAT 4, no FAULT, RAM fault or RAM-EX
      B9 (D150) Setup's RAM parity option On (CMOS 3Dh bit 7): MT_SAFE stays 0 and the last port-61h write leaves bit 2 set (parity not armed): a stuck
         gate is not "all memory filled and tested without a fault"
  C   normal gate (B1M): the build is compared with the -DM17_NO_A20CHK build (the M16 configuration of this change)
      C1 the probe sized ram_kb - 1024 KB (first CMOS writes to 30h/31h) and 30h/31h hold it at INT 19h; the probe entered protected mode once
      C2 identical to the M16 configuration: port-80h trace, COM1 text, CMOS 30h/31h, CPU resets, LMSW counts per routine, RAM-test verdict, screen below row 1
      C3 the gate check ran from ext_probe and mt_pm with IF = 0, NMI masked and 0000:0000 put back
         [Superseded 2026-10-24 by D155 A: "; no read of an unwritten word at 100000h (B1M's poison hook; with a20_test the first FFFF:0010 read was one,
         test_b1 S1e's 33rd)". D155 A reads FFFF:(X+10h) first, so that read is now the contract.]
      C4 (D155 A) a20_wopen wrote nothing at either site (the read pair differed), and the IVT is unchanged across every call (as A9)
REDs (pb686; each must FAIL the rows named; a RED that is caught by nothing else is still judged only on its rows):
  -DM17_NO_A20CHK            the M16 configuration: A1, A2, A8, B1, B2, B4
  -DBUG_M17_A20CHK_PROBE     the probe site unchecked: A1, A2
  -DBUG_M17_A20CHK_MT        the RAM-test site unchecked: B1, B2 (A passes: the probe sized 0, so the RAM test has nothing to enter PM for)
  -DBUG_M17_A20CHK_CF        both sites trust kbc_a20's CF and never test the gate: A1, B1
  -DBUG_M17_A20CHK_STALE     the probe skips protected mode but does not store 0 KB: A4, A7 (the RAM-test guard then meets the stale size and reports it as RAM-EX)
  -DBUG_M17_A20CHK_WAITCLOSED a20_wopen's sense inverted (it waits for the gate CLOSED): C1 (an open gate is taken as failed)
  -DBUG_M17_A20CHK_NORESTORE a20_wopen leaves its scratch word as the test wrote it: A8, B6
                             [Superseded 2026-10-24 by D155 A: "leaves 0000:0000 (the INT 0 vector) as the test wrote it: A8, C3"; an open gate now writes nothing,
                             so C3 has nothing to see and the shut-gate rows judge it]
  -DBUG_M17_A20CHK_IVTPROBE  (D155 A) the scratch word is 0000:0000 again (the 52acb2a target): A9, B10
  -DBUG_M17_A20CHK_NOREAD    (D155 A) no read-first: the write test runs even when the gate reads open: C4
  -DBUG_M17_A20CHK_KIND4     memtest_post ignores mt_pm's not-open mark and records kind 4 (the old "test aborted" wording and RAM-EX): B4
  -DBUG_M17_A20CHK_FAULTV    (D150) the verdict is not told apart: MT_STAT 2 and " KB tested, FAULT" for a stuck gate: B4, B7, B8
  -DBUG_M17_A20CHK_SAFE      (D150) the stuck-gate verdict also sets MT_SAFE (parity may be armed): B9
Before the fix (aec05e2) every switch above builds the same M16 code, so A and B FAIL there; that is the RED-first run (docs in the B1-01 packet).
Items 2 and 3 were made RED first against the b101 source (the a20_wait check, kind 4): M5, M6, A8, B4, B6, C3 FAIL there.
D150 (2026-10-24) was made RED first against 6e1c5f0 (MT_STAT 2, " KB tested, FAULT"): B4, B7, B8 FAIL there on both boards; B9 passes there (2 never set
MT_SAFE) and is held by BUG_M17_A20CHK_SAFE.
D155 A was made RED first against 52acb2a (the write test on 0000:0000): M6, M8, M9, M10, A9, B10, C4 FAIL there; IVTPROBE and NOREAD build the 52acb2a
code there too, so they are judged after the fix."""
import sys, ctypes, collections
sys.path.insert(0, 'tests'); sys.path.insert(0, 'tools/b3')
from harness import *
import gen_postcodes
from memmodel import B1M, cmos_b1, verdict, rd, POISON
import hashlib
from screen import Screen, LOG
from priv import PH, PRIV_PHYS
from capstone import Cs, CS_ARCH_X86, CS_MODE_16

LOW = 0xA0000                       # conventional memory: the part of the first megabyte that is RAM in the model
STALE_KB = 1024                     # A: CMOS 30h/31h before POST (a value an earlier boot could have left)
MT_KB = 256                         # B: the size set at memtest_post's entry
WORD = 'A20 gate: not open, extended memory not used'      # D143 1A item 2, the owner's wording (approved as written)
VERDICT = 'Memory test (%s): %d KB tested, extended not tested (A20)'      # D150, the owner's wording; %s = the mode word of the verdict line, %d = MT_KB
MT_STUCK = 4                        # D150: the stuck-gate MT_STAT value; B4 also demands it differ from every value priv.inc gives MT_STAT a meaning for (0-3)
tally = collections.Counter()
RED_RUN = [False]


def wording_row():
    """the COND row of src/core/postcodes.asm whose message text is WORD (derived from the table, never typed); None if there is none"""
    labs = gen_postcodes.labels()
    return next((r for r in gen_postcodes.conditions() if labs.get(r['label']) == WORD), None)


def wopen_range(img, syms):
    """(entry, ret) offsets of a20_wopen in the image (its first RET, by disassembly), or None when the image has no a20_wopen"""
    if 'a20_wopen' not in syms:
        return None
    a = syms['a20_wopen']
    for ins in Cs(CS_ARCH_X86, CS_MODE_16).disasm(bytes(img[a:a + 0x80]), a):
        if ins.mnemonic == 'ret':
            return a, ins.address
    cnr('no RET in the first 80h bytes of a20_wopen')


def ivt_sum(b):
    """the IVT checksum: the sum of its 512 words, mod 10000h"""
    return sum(int.from_bytes(b[i:i + 2], 'little') for i in range(0, len(b), 2)) & 0xFFFF


def ivt_wo_stack(b, frame):
    """the IVT bytes with a20_wopen's own stack frame [lo, hi) blanked (before ivt_settle POST's stack lives in 0300h-03FFh; the pushes there are the
    routine's frame, not a vector write; the frame is derived per call from SS:SP at entry and the lowest SP seen inside the routine, never typed)"""
    lo, hi = frame
    return bytes(0 if lo <= i < hi else x for i, x in enumerate(b))


def watch_wopen(m, img, syms):
    """m.wo = one [caller offset, IF, NMI masked, word 0:0 at entry, word 0:0 at return, record] per a20_wopen call. The record (a dict) holds what D155 A asks of the
    probe: 'w' {conventional address: byte before a20_wopen first wrote it} (a write at 100000h + x in the stuck model IS x and is keyed x; a write above 1 MB in
    the open model is not conventional memory and is kept in 'xw'); 'win' instruction boundaries inside the window (a word a20_wopen wrote below 1 MB holds
    something other than its entry value); 'nmi' / 'de' boundaries in the window at which the NMI model / the #DE model fetched a vector (2 and 0 / 0) that is
    not the one installed at entry; 'ivt' boundaries, the return included, at which the IVT (its frame excepted) differs from entry; 'sum' the IVT checksum
    at entry and at return; 'back' every conventional byte it wrote holds its entry value at return.
    The fault models are a vector-fetch model: an NMI or a #DE taken at a boundary makes the CPU load CS:IP from 0000:0008 or 0000:0000 at that instant, so
    a vector that differs from the one installed at entry is the fault the ruling names (vectoring through a broken vector 0); the handler is not run."""
    m.wo = []
    r = wopen_range(img, syms)
    if r is None:
        return
    lo_a, hi_a = 0xF0000 + r[0], 0xF0000 + r[1]
    stuck = isinstance(m, StuckA20)
    def ent(uc, ad, sz, ud):
        ss, sp = uc.reg_read(UC_X86_REG_SS), uc.reg_read(UC_X86_REG_SP)
        caller = int.from_bytes(uc.mem_read((ss << 4) + sp, 2), 'little')
        last70 = next((v for p, v in reversed(m.pw) if p == 0x70), None)
        rec = dict(w={}, xw=set(), win=0, nmi=0, de=0, ivt=0, ivt0=m.mem(0, 0x400), ss=ss, sp0=sp, spmin=sp, sum=[None, None], back=None)
        m.wo.append([caller, bool(uc.reg_read(UC_X86_REG_EFLAGS) & 0x200), last70 is not None and bool(last70 & 0x80), m.mem(0, 2), None, rec])
        rec['h'] = uc.hook_add(UC_HOOK_MEM_WRITE, wr, rec, 0, 0x1FFFFF)
    def wr(uc, access, addr, size, value, rec):
        ip = uc.reg_read(UC_X86_REG_EIP)
        if uc.reg_read(UC_X86_REG_CS) != 0xF000 or not (r[0] <= ip <= r[1]):
            return
        for a in range(addr, addr + size):
            if a >= 0x100000 and not (stuck and a < 0x100000 + LOW):
                rec['xw'].add(a); continue
            k = a - 0x100000 if a >= 0x100000 else a
            base = rec['ss'] << 4
            if base + uc.reg_read(UC_X86_REG_SP) - 4 <= k < base + rec['sp0']:
                continue                                    # a PUSH into the routine's own frame (just below SS:SP)
            rec['w'].setdefault(k, m.mem(k, 1)[0])
    def frame(rec):
        base = rec['ss'] << 4
        return (base + rec['spmin'], base + rec['sp0'] + 2)
    def step(uc, ad, sz, ud):
        if not m.wo or m.wo[-1][4] is not None:
            return
        rec = m.wo[-1][5]
        rec['spmin'] = min(rec['spmin'], uc.reg_read(UC_X86_REG_SP))
        if any(m.mem(k, 1)[0] != v for k, v in rec['w'].items()):
            rec['win'] += 1
            v0, v2 = m.mem(0, 4), m.mem(8, 4)
            rec['nmi'] += v0 != rec['ivt0'][0:4] or v2 != rec['ivt0'][8:12]
            rec['de'] += v0 != rec['ivt0'][0:4]
        f = frame(rec)
        if ivt_wo_stack(m.mem(0, 0x400), f) != ivt_wo_stack(rec['ivt0'], f):
            rec['ivt'] += 1
    def ex(uc, ad, sz, ud):
        if m.wo and m.wo[-1][4] is None:
            rec = m.wo[-1][5]
            m.wo[-1][4] = m.mem(0, 2)
            f = frame(rec)
            rec['sum'] = [ivt_sum(ivt_wo_stack(rec['ivt0'], f)), ivt_sum(ivt_wo_stack(m.mem(0, 0x400), f))]
            rec['back'] = all(m.mem(k, 1)[0] == v for k, v in rec['w'].items())
            uc.hook_del(rec.pop('h'))
    m.uc.hook_add(UC_HOOK_CODE, ent, None, lo_a, lo_a)
    m.uc.hook_add(UC_HOOK_CODE, step, None, lo_a, hi_a)
    m.uc.hook_add(UC_HOOK_CODE, ex, None, hi_a, hi_a)


def wo_site(syms, caller):
    for name in ('ext_probe', 'mt_pm'):
        if syms[name] <= caller < syms[name] + 0x100:
            return name
    return '%04X' % caller


def wo_ok(m, site):
    """(ok, message): a20_wopen ran from `site`, and every call had IF 0, NMI masked, 0000:0000 put back and (D155 A, 2026-10-24) every byte below 1 MB it wrote
    put back (its scratch word; in the stuck model also the NOT X word that lands on it through the shut gate)"""
    calls = [(wo_site(m.syms, c[0]),) + tuple(c[1:]) for c in m.wo]
    from_site = [c for c in calls if c[0] == site]
    bad = [c for c in calls if c[1] or not c[2] or c[3] != c[4] or not c[5]['back']]
    return (bool(from_site) and not bad,
            'calls %d (%s), from %s %d, bad (site, IF, NMI masked, 0:0 in, 0:0 out, low bytes put back) %s' % (len(calls), dict(collections.Counter(c[0] for c in calls)), site, len(from_site),
                                                                                         [(c[0], c[1], c[2], c[3].hex(), c[4].hex() if c[4] else None, c[5]['back']) for c in bad[:3]]))


def d155_ok(m, site, window):
    """(ok, message), D155 A: for every a20_wopen call, the IVT (the routine's own stack frame excepted) is the same at every instruction boundary and at the
    return as at entry, its checksum unchanged; the NMI model (vectors 2 and 0) and the #DE model (vector 0) fetched the installed vector at every boundary
    inside the probe's write window. `window` True (stuck gate): every call from `site` had a window (the models fired inside one; a call without a write
    window would make the row vacuous). False (open gate): no call wrote anything at all (the read pair differed, D155: nothing is written)."""
    calls = [(wo_site(m.syms, c[0]), c[5]) for c in m.wo]
    from_site = [r for s, r in calls if s == site]
    bad = [(s, r['ivt'], r['nmi'], r['de'], r['sum']) for s, r in calls if r['ivt'] or r['nmi'] or r['de'] or r['sum'][0] != r['sum'][1]]
    shape = all(r['win'] > 0 for r in from_site) if window else all(not r['w'] and not r['xw'] for s, r in calls)
    return (bool(from_site) and not bad and shape,
            'calls %d, from %s %d, windows %s, writes (low, above 1 MB) %s, bad (site, IVT-changed boundaries, NMI-model faults, #DE-model faults, IVT checksum in/out) %s'
            % (len(calls), site, len(from_site), [r['win'] for s, r in calls][:6], [(len(r['w']), len(r['xw'])) for s, r in calls][:6],
               [(s, i, n, d, '%04X/%s' % (c[0], '%04X' % c[1] if c[1] is not None else None)) for s, i, n, d, c in bad[:3]]))


def check(res, name, ok, msg=''):
    res[name] = bool(ok)
    if RED_RUN[0]:
        print('INFO red build:', 'held' if ok else 'failed', name, '|', msg); return
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', msg)


def cnr(why):
    print('COULD-NOT-RUN', why)
    sys.exit(2)


class StuckA20(B1M):
    """A20 stuck closed with real aliasing (see the module text). The 8042 accepts every byte; D1h data never opens the gate."""
    def __init__(self, img, syms, cmos):
        super().__init__(img, syms, cmos, ram_kb=1024)
        self.a20_mode = 'noopen'
        uc = self.uc
        self.buf = ctypes.create_string_buffer(bytes(uc.mem_read(0, LOW)), LOW)       # the poisoned contents B1M wrote, kept
        uc.mem_unmap(0, LOW)
        p = ctypes.addressof(self.buf)
        uc.mem_map_ptr(0, LOW, UC_PROT_ALL, p)
        uc.mem_map_ptr(0x100000, LOW, UC_PROT_ALL, p)
        self.awn, self.aw_first, self.aw_wopen = 0, [], 0
        self.wr = wopen_range(img, syms)
        uc.hook_add(UC_HOOK_MEM_WRITE, self._aw, None, 0x100000, 0x100000 + LOW - 1)

    def _aw(self, uc, access, addr, size, value, ud):
        ip = uc.reg_read(UC_X86_REG_EIP)
        if self.wr and uc.reg_read(UC_X86_REG_CS) == 0xF000 and self.wr[0] <= ip <= self.wr[1]:
            self.aw_wopen += 1                  # a20_wopen's NOT X word: its scratch word through the shut gate, put back before it returns (A8, B6 check that)
            return
        self.awn += 1
        if len(self.aw_first) < 4:
            self.aw_first.append('%06X by %04X:%04X' % (addr, uc.reg_read(UC_X86_REG_CS), uc.reg_read(UC_X86_REG_EIP)))


def lmsw_sites(img, syms):
    """{routine: offset of its first LMSW} for ext_probe and mt_pm, from the image's own bytes (a site not found is a refusal)"""
    cs, out = Cs(CS_ARCH_X86, CS_MODE_16), {}
    for name in ('ext_probe', 'mt_pm'):
        a = syms[name]
        for ins in cs.disasm(bytes(img[a:a + 0x100]), a):
            if ins.mnemonic == 'lmsw':
                out[name] = ins.address; break
        if name not in out:
            cnr('no LMSW found in the first 100h bytes of %s' % name)
    return out


IMG = {}
def image(defs, board):
    k = (tuple(defs), board)
    if k not in IMG:
        IMG[k] = build(tuple(defs), board=board)
    return IMG[k]


def post(defs, board, stuck, ram_kb=1280, cmos30=None, mt_kb=None, thorough=False, parity=False):
    img, syms = image(defs, board)
    c = cmos_b1(thorough, parity)
    if cmos30 is not None:
        c[0x30], c[0x31] = cmos30 & 255, cmos30 >> 8                                # outside both checksum ranges
    m = StuckA20(img, syms, c) if stuck else B1M(img, syms, c, ram_kb=ram_kb)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    m.snap = None
    a = 0xF0000 + syms['post_scratch_clear']
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: setattr(m, 'snap', bytes(uc.mem_read(PRIV_PHYS, 0x400))), None, a, a)
    m.com = bytearray()
    ma = 0xF0000 + syms['post_mirror']
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: m.com.append(uc.reg_read(UC_X86_REG_AX) & 255), None, ma, ma)
    m.pe = collections.Counter()
    for name, off in lmsw_sites(img, syms).items():
        m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud, n=name: m.pe.update([n]), None, 0xF0000 + off, 0xF0000 + off)
    m.nw_mt = None
    def at_mt(uc, ad, sz, ud):                                                       # the first instruction of memtest_post (it runs once, before the sized line)
        if m.nw_mt is None:
            m.nw_mt = len(m.cmos_writes)
            if mt_kb is not None:
                m.mt_set = True
                m.cmos[0x30], m.cmos[0x31] = mt_kb & 255, mt_kb >> 8
    mt = 0xF0000 + syms['memtest_post']
    m.uc.hook_add(UC_HOOK_CODE, at_mt, None, mt, mt)
    watch_wopen(m, img, syms)
    m.add_card(0x3D4)
    fin = 0xF0000 + syms['int19']
    cs, ip = m.boot(fin, max_insn=60_000_000, max_resets=40)
    m.reached = (cs << 4) + ip == fin
    m.serial = bytes(m.com).decode('latin1')
    m.scr = Screen.read(m)
    m.w3031 = [v for r, v in m.cmos_writes[:m.nw_mt] if r in (0x30, 0x31)]                 # 30h/31h writes made before the RAM test (the probe's); all of them if it never ran
    m.kb3031 = m.cmos[0x30] | m.cmos[0x31] << 8
    m.v = verdict(m)
    m.sh0a = (0x0F, 0x0A) in m.cmos_writes
    return m


def awn(m): return getattr(m, 'awn', 0)


def model_rows(res):
    img, syms = image((), 'pb686')
    stub = bytes([0xB8, 0xFF, 0xFF, 0x8E, 0xC0, 0x26, 0xC7, 0x06, 0x10, 0x10, 0x34, 0x12])      # mov ax,FFFFh / mov es,ax / mov word [es:1010h],1234h
    def run_stub(m):
        uc = m.uc
        uc.mem_write(0x7000, stub)
        uc.reg_write(UC_X86_REG_CS, 0x700); uc.reg_write(UC_X86_REG_EIP, 0)
        uc.emu_start(0x7000, 0x7000 + len(stub), 0, 10)
    def a20t(m):
        m.call('a20_test')
        return m.uc.reg_read(UC_X86_REG_AX)
    s = StuckA20(img, syms, cmos_b1())
    check(res, 'M1 stuck model: a20_test answers 0 (closed)', a20t(s) == 0, 'AX=%d' % a20t(s))
    before = s.mem(0x1000, 2)
    run_stub(s)
    check(res, 'M2 stuck model: a guest write at FFFF:1010 (101000h) reads back at 0000:1000', s.mem(0x1000, 2) == b'\x34\x12' and before != b'\x34\x12' and s.awn == 1,
          '0:1000 %s -> %s, counted aliased writes %d' % (before.hex(), s.mem(0x1000, 2).hex(), s.awn))
    n = B1M(img, syms, cmos_b1(), ram_kb=1280)
    n.a20 = True
    before = n.mem(0x1000, 2)
    r = a20t(n)
    run_stub(n)
    check(res, 'M3 normal B1M, gate open: a20_test answers 1 and the write stays at 101000h', r == 1 and n.mem(0x1000, 2) == before and n.mem(0x101000, 2) == b'\x34\x12',
          'AX=%d 0:1000 %s -> %s, 101000h %s' % (r, before.hex(), n.mem(0x1000, 2).hex(), n.mem(0x101000, 2).hex()))
    p = Machine(img, syms, cmos_b1(), ram_kb=2048)
    before = p.mem(0x1000, 2)
    r = a20t(p)
    run_stub(p)
    print('INFO M4 the plain harness Machine (2 MB, a20 flag %s): a20_test answers %d, 0:1000 %s -> %s after a write at 101000h (the flat model never aliases)'
          % (p.a20, r, before.hex(), p.mem(0x1000, 2).hex()))
    if 'a20_wopen' not in syms:
        check(res, 'M5 stuck model: a20_wopen returns CF set and puts 0000:0000 back', False, 'no a20_wopen in the image')
        check(res, 'M6 normal B1M, gate open: a20_wopen returns CF clear, puts 0000:0000 back, writes 100000h before any read of it', False, 'no a20_wopen in the image')
    else:
        s = StuckA20(img, syms, cmos_b1())
        watch_wopen(s, img, syms)
        s.uc.mem_write(0, b'\x34\x12')
        s.call('a20_wopen')
        cf = s.uc.reg_read(UC_X86_REG_EFLAGS) & 1
        r5 = s.wo[-1][5] if s.wo else None
        check(res, 'M5 stuck model: a20_wopen returns CF set, puts 0000:0000 back and every byte below 1 MB it wrote back (D155 A: its scratch word)', cf == 1 and s.mem(0, 2) == b'\x34\x12'
              and r5 is not None and r5['back'], 'CF=%d 0:0 1234 -> %s, low bytes written %s, put back %s' % (cf, s.mem(0, 2)[::-1].hex(), r5 and sorted('%X' % k for k in r5['w']), r5 and r5['back']))
        # D155 A (2026-10-24): the fault models fire inside the write window of the shut-gate path (the only path that writes)
        check(res, 'M8 stuck model, NMI model (D155 A): an NMI taken at any boundary between the probe write and the restore fetches vector 2 and finds vector 0 as installed at entry',
              r5 is not None and r5['win'] > 0 and r5['nmi'] == 0, 'window boundaries %s, NMI-model faults %s' % (r5 and r5['win'], r5 and r5['nmi']))
        check(res, 'M9 stuck model, #DE model (D155 A): a divide error raised at any boundary between the probe write and the restore fetches vector 0 as installed at entry',
              r5 is not None and r5['win'] > 0 and r5['de'] == 0, 'window boundaries %s, #DE-model faults %s' % (r5 and r5['win'], r5 and r5['de']))
        check(res, 'M10 stuck model (D155 A): the IVT checksum is unchanged across a20_wopen, at every boundary and at the return (its own stack frame excepted)',
              r5 is not None and r5['ivt'] == 0 and r5['sum'][0] == r5['sum'][1], 'IVT-changed boundaries %s, checksum in/out %s' % (r5 and r5['ivt'], r5 and r5['sum']))
        n = B1M(img, syms, cmos_b1(), ram_kb=1280)
        n.a20 = True
        watch_wopen(n, img, syms)
        n.uc.mem_write(0, b'\x34\x12')
        n.call('a20_wopen')
        cf = n.uc.reg_read(UC_X86_REG_EFLAGS) & 1
        r6 = n.wo[-1][5] if n.wo else None
        # [Superseded 2026-10-24 by D155 A: M6 asked that a20_wopen write 100000h before any read of it (write-first, D143 1A item 3). D155 A reads 0000:X and
        #  FFFF:(X+10h) first and writes nothing when they differ.]
        check(res, 'M6 normal B1M, gate open: a20_wopen returns CF clear, 0000:0000 unchanged, and it wrote nothing at all (D155 A: the read pair differed)', cf == 0 and n.mem(0, 2) == b'\x34\x12'
              and r6 is not None and not r6['w'] and not r6['xw'], 'CF=%d 0:0 1234 -> %s, bytes written low %s, above 1 MB %s' % (cf, n.mem(0, 2)[::-1].hex(), r6 and len(r6['w']), r6 and len(r6['xw'])))
    i0, s0 = image(('-DM17_NO_A20CHK',), 'pb686')
    def body(i, s):
        a = s['a20_test']
        for ins in Cs(CS_ARCH_X86, CS_MODE_16).disasm(bytes(i[a:a + 0x60]), a):
            if ins.mnemonic == 'ret':
                return bytes(i[a:ins.address + 1])
    b1, b0 = body(img, syms), body(i0, s0)
    check(res, 'M7 a20_test is byte-identical in the default and the -DM17_NO_A20CHK image (a new routine beside it, not a change to it)', b1 is not None and b1 == b0, '%d bytes, sha256 %s / %s' % (len(b1 or b''), hashlib.sha256(b1 or b'').hexdigest()[:12], hashlib.sha256(b0 or b'').hexdigest()[:12]))


def stuck_rows(res, defs, board, tag):
    m = post(defs, board, True, cmos30=STALE_KB)
    a20no = 'POSTERR FE N A20-NO' in m.serial and 0xFE in m.p80 and rd(m, PH('A20_RES'), 1) == 1 and m.scr.has('WILL NOT OPEN', LOG)
    check(res, 'A1 %s stuck gate: no protected-mode entry (LMSW in ext_probe / mt_pm never ran)' % tag, not m.pe, 'LMSW runs %s' % dict(m.pe))
    check(res, 'A2 %s stuck gate: no write reached conventional memory through the gate (100000h-19FFFFh)' % tag, awn(m) == 0, 'writes %d, first %s' % (awn(m), m.aw_first))
    check(res, 'A3 %s stuck gate: no CPU reset, no shutdown code 0Ah' % tag, m.resets == 1 and not m.sh0a, 'resets %d, 0Fh=0Ah written %s' % (m.resets, m.sh0a))
    check(res, 'A4 %s stuck gate: the probe stores 0 KB over a stale %d KB (30h/31h writes before the RAM test 00h,00h; sized line 0 KB; no initialised line; 0 at INT 19h)' % (tag, STALE_KB),
          m.w3031[:2] == [0, 0] and 'Extended memory (sized): 0 KB' in m.serial and 'Extended memory initialised' not in m.serial and m.kb3031 == 0,
          '30h/31h writes %s, at the end %d KB, sized line %s' % (m.w3031[:4], m.kb3031, 'Extended memory (sized): 0 KB' in m.serial))
    check(res, 'A5 %s stuck gate: POST reaches INT 19h' % tag, m.reached, 'at %X' % ((m.uc.reg_read(UC_X86_REG_CS) << 4) + m.uc.reg_read(UC_X86_REG_EIP)))
    check(res, 'A6 %s stuck gate: a20_post reports A20-NO (A20_RES 1, FEh, COM1 line, screen text)' % tag, a20no, 'A20_RES=%d p80=%s' % (rd(m, PH('A20_RES'), 1), [hex(x) for x in m.p80]))
    check(res, 'A7 %s stuck gate: the RAM test passes on base memory alone (MT_STAT 1, no RAM-EX, no A20-not-open line)' % tag, m.v['stat'] == 1 and 'RAM-EX' not in m.serial and WORD not in m.serial,
          'verdict %s, A20-not-open line %s' % (m.v, WORD in m.serial))
    ok, msg = wo_ok(m, 'ext_probe')
    check(res, 'A8 %s stuck gate: the gate check ran from ext_probe, IF 0 and NMI masked at every call, 0000:0000 and its scratch word put back' % tag, ok, msg)
    ok, msg = d155_ok(m, 'ext_probe', True)
    check(res, 'A9 %s stuck gate (D155 A): across every a20_wopen call from ext_probe the IVT checksum is unchanged at every boundary and the return; the NMI and #DE models in the write window find vectors 2 and 0 intact' % tag, ok, msg)
    m = post(defs, board, True, mt_kb=MT_KB)
    ent = m.v['ent']
    check(res, 'B1 %s stuck gate, %d KB set at memtest_post: no LMSW at all (mt_pm stays in real mode)' % (tag, MT_KB), not m.pe and getattr(m, 'mt_set', False), 'LMSW runs %s, size set %s' % (dict(m.pe), getattr(m, 'mt_set', False)))
    check(res, 'B2 %s stuck gate, RAM test: no write reached conventional memory through the gate' % tag, awn(m) == 0, 'writes %d, first %s' % (awn(m), m.aw_first))
    check(res, 'B3 %s stuck gate, RAM test: no CPU reset, no shutdown code 0Ah' % tag, m.resets == 1 and not m.sh0a, 'resets %d, 0Fh=0Ah %s' % (m.resets, m.sh0a))
    row = wording_row()
    ser = ('POSTERR %02X %s %s\r\n' % (row['code'], row['cls'], row['id'])) + WORD + '\r\n' if row else None
    vline = m.serial.rfind('Memory test (')
    check(res, 'B4 %s stuck gate, RAM test: MT_STAT %d, one entry kind 5 at 100000h, 30h/31h = 0, the A20-not-open line (table row, class N) after the verdict, no RAM-fault line, no RAM-EX' % (tag, MT_STUCK),
          m.v['stat'] == MT_STUCK and MT_STUCK not in (0, 1, 2, 3) and m.v['n'] == 1 and ent[:1] == [(0x100000, 5, 0)] and m.kb3031 == 0 and row is not None and row['cls'] == 'N' and ser in m.serial
          and 0 <= vline < m.serial.index(ser) and m.scr.has(WORD, LOG) and 'RAM fault at' not in m.serial and 'RAM-EX' not in m.serial and 'Extended memory reduced' not in m.serial,
          'verdict %s, 30h/31h %d KB, row %s, line on COM1 %s, on screen %s, RAM fault line %s, RAM-EX %s' % (m.v, m.kb3031, row and (hex(row['code']), row['cls'], row['id']),
          bool(ser and ser in m.serial), m.scr.has(WORD, LOG), 'RAM fault at' in m.serial, 'RAM-EX' in m.serial))
    a20no = 'POSTERR FE N A20-NO' in m.serial and rd(m, PH('A20_RES'), 1) == 1
    check(res, 'B5 %s stuck gate, RAM test: POST reaches INT 19h, A20-NO reported' % tag, m.reached and a20no, 'reached %s A20_RES=%d' % (m.reached, rd(m, PH('A20_RES'), 1)))
    ok, msg = wo_ok(m, 'mt_pm')
    check(res, 'B6 %s stuck gate, RAM test: the gate check ran from mt_pm too, IF 0 and NMI masked at every call, 0000:0000 and its scratch word put back' % tag, ok, msg)
    ok, msg = d155_ok(m, 'mt_pm', True)
    check(res, 'B10 %s stuck gate, RAM test, the stuck-gate verdict (D155 A): MT_STAT %d, and across every a20_wopen call the IVT checksum is unchanged at every boundary and the return; the NMI and #DE models find vectors 2 and 0 intact' % (tag, MT_STUCK),
          ok and m.v['stat'] == MT_STUCK, 'MT_STAT %d; %s' % (m.v['stat'], msg))
    verdict_rows(res, m, 'B7', 'Quick', tag)
    verdict_rows(res, post(defs, board, True, mt_kb=MT_KB, thorough=True), 'B8', 'Thorough', tag)
    m = post(defs, board, True, mt_kb=MT_KB, parity=True)
    p61 = m.p61log[-1][1] if m.p61log else None
    safe = m.snap[PH('MT_SAFE') - PRIV_PHYS] if m.snap else None
    check(res, 'B9 %s stuck gate, RAM test, Setup parity option On: MT_SAFE 0 and the last 61h write leaves bit 2 set (parity not armed)' % tag,
          m.reached and safe == 0 and p61 is not None and p61 & 0x04 == 0x04, 'reached %s, MT_SAFE %s, last 61h %s, MT_STAT %d' % (m.reached, safe, None if p61 is None else hex(p61), m.v['stat']))


def verdict_rows(res, m, rid, mode, tag):
    """D150: the stuck-gate verdict line, and FAULT, RAM fault and RAM-EX absent (COM1 and screen)"""
    line = VERDICT % (mode, m.v['kb'])
    want = '%d KB tested, extended not tested (A20)' % m.v['kb']; shown = m.scr.report('Quick memory test' if mode == 'Quick' else 'Thorough test', 62)      # 0.94: the verdict is a value of the report on the screen, the whole line on COM1; 0.95: the label says which test
    gone = [w for w in ('FAULT', 'RAM fault', 'RAM-EX') if w in m.serial or not m.scr.lacks(w)]
    check(res, '%s %s stuck gate, RAM test (%s): verdict line "%s" on COM1 and screen; no FAULT, RAM fault or RAM-EX' % (rid, tag, mode, line),
          m.reached and m.v['stat'] == MT_STUCK and m.v['mode'] == (mode == 'Thorough') and line + '\r\n' in m.serial and shown == want and not gone,
          'MT_STAT %d, mode %d, KB %d, line on COM1 %s, on screen %s, present of the three: %s; COM1 verdict %r' % (m.v['stat'], m.v['mode'], m.v['kb'],
          line + '\r\n' in m.serial, shown, gone, m.serial[m.serial.rfind('Memory test ('):][:70]))


def normal_core(res, defs, board, ram_kb, tag):
    m = post(defs, board, False, ram_kb=ram_kb)
    want = ram_kb - 1024
    check(res, 'C1 %s %d KB normal gate: sized %d KB (first 30h/31h writes), %d KB at INT 19h, one LMSW in ext_probe' % (tag, ram_kb, want, want),
          m.w3031[:2] == [want & 255, want >> 8] and m.kb3031 == want and m.pe['ext_probe'] == 1 and m.reached,
          '30h/31h writes %s, at the end %d, LMSW %s, reached %s' % (m.w3031[:4], m.kb3031, dict(m.pe), m.reached))
    ok1, msg1 = wo_ok(m, 'ext_probe')
    ok2, msg2 = wo_ok(m, 'mt_pm')
    # [Superseded 2026-10-24 by D155 A: C3 also asked for no unwritten read at 100000h (write-first, D143 1A item 3). D155 A reads FFFF:(X+10h) before anything
    #  is written; with the gate open nothing is written, which C4 asserts.]
    check(res, 'C3 %s %d KB normal gate: the gate check ran from ext_probe and mt_pm (IF 0, NMI masked, 0000:0000 put back)' % (tag, ram_kb),
          ok1 and ok2, '%s; mt_pm %s' % (msg1, ok2))
    ok4a, msg4a = d155_ok(m, 'ext_probe', False)
    ok4b, msg4b = d155_ok(m, 'mt_pm', False)
    check(res, 'C4 %s %d KB normal gate (D155 A): a20_wopen wrote nothing at either site (the read pair differed) and the IVT checksum is unchanged across every call' % (tag, ram_kb),
          ok4a and ok4b, '%s; mt_pm %s' % (msg4a, ok4b))
    return m


def normal_rows(res, defs, board, ram_kb, tag):
    m = normal_core(res, defs, board, ram_kb, tag)
    r = post(tuple(defs) + ('-DM17_NO_A20CHK',), board, False, ram_kb=ram_kb)
    same = dict(p80=m.p80 == r.p80, com=m.serial == r.serial, kb=m.kb3031 == r.kb3031, resets=m.resets == r.resets, pe=m.pe == r.pe, verdict=m.v == r.v,
                screen=m.scr.same_cells(r.scr, skip_rows=1), reached=m.reached and r.reached)
    check(res, 'C2 %s %d KB normal gate: identical to the M16 configuration (-DM17_NO_A20CHK)' % (tag, ram_kb), all(same.values()),
          'differs: %s; resets %d/%d, LMSW %s/%s, 30h/31h %d/%d' % ([k for k, v in same.items() if not v] or 'nothing', m.resets, r.resets, dict(m.pe), dict(r.pe), m.kb3031, r.kb3031))


def all_rows(defs, boards=('pb686', '86box-neat'), normal=True):
    res = {}
    for b in boards:
        stuck_rows(res, defs, b, b)
    if normal:
        for b, kb in (('pb686', 1280), ('pb686', 3072), ('86box-neat', 1280)):
            if b in boards:
                normal_rows(res, defs, b, kb, b)
    return res


def rows_named(res, prefix):
    return [k for k in res if k.split()[0] == prefix]


if __name__ == '__main__':
    model = {}
    model_rows(model)
    good = all_rows(())
    good_fails = tally['FAIL']
    missed = []
    REDS = (('M17_NO_A20CHK', ('A1', 'A2', 'A8', 'B1', 'B2', 'B4'), 'stuck'), ('BUG_M17_A20CHK_PROBE', ('A1', 'A2'), 'stuck'), ('BUG_M17_A20CHK_MT', ('B1', 'B2'), 'stuck'),
            ('BUG_M17_A20CHK_CF', ('A1', 'B1'), 'stuck'), ('BUG_M17_A20CHK_STALE', ('A4', 'A7'), 'stuck'), ('BUG_M17_A20CHK_WAITCLOSED', ('C1',), 'normal'),
            ('BUG_M17_A20CHK_NORESTORE', ('A8', 'B6'), 'stuck'), ('BUG_M17_A20CHK_KIND4', ('B4',), 'stuck'),
            ('BUG_M17_A20CHK_FAULTV', ('B4', 'B7', 'B8'), 'stuck'), ('BUG_M17_A20CHK_SAFE', ('B9',), 'stuck'),
            ('BUG_M17_A20CHK_IVTPROBE', ('A9', 'B10'), 'stuck'), ('BUG_M17_A20CHK_NOREAD', ('C4',), 'normal'))
    for sw, need, mode in REDS:
        RED_RUN[0] = TRIP_RED[0] = True        # M18 AR-25: a balance-byte trip in a RED build is an INFO line (tests/harness.py BALANCE)
        full = all_rows(('-D' + sw,), boards=('pb686',), normal=False) if mode in ('stuck', 'both') else {}
        if mode in ('normal', 'both'):
            normal_core(full, ('-D' + sw,), 'pb686', 1280, 'pb686')
        r = {k.split()[0]: v for k, v in full.items()}
        RED_RUN[0] = TRIP_RED[0] = False
        failed = sorted(k for k, v in r.items() if not v)
        c = all(not r.get(n, True) for n in need)
        print('PASS RED' if c else 'FAIL RED', '-D' + sw, ('caught by ' if c else 'NOT CAUGHT by ') + ','.join(need), '| failed:', ','.join(failed) or 'nothing')
        if not c: missed.append(sw)
    print(f"RESULT test_m17_a20chk: {tally['PASS']} PASS, {good_fails} FAIL; REDs missed: {missed or 'none'}")
    sys.exit(1 if good_fails or missed else 0)
