# SPDX-License-Identifier: MIT
"""M17 B1-04 (D143 T-04): IRQ2, the master cascade, at the end of POST.  Evidence label U (Unicorn, the test_m9b / test_m12_fpu machine model); NOT 86Box, NOT iron.
    python tests/test_m17_irq2.py [pb686|86box-neat|both] [-D...]        exit 1 on a FAIL, 2 on COULD-NOT-RUN only

The ruling (T-04): "IRQ2: open the master cascade whenever the slave PIC exists; mask slave lines individually; IRQ13 masked unless a 287 answered."
D145 (2026-10-24) adds IRQ9 / INT 71h to B1-04: "master IRQ2 cascade unmasked whenever the slave PIC exists; slave IRQ1 / IRQ9 unmasked at POST end; INT 71h installed as the
compatibility redirect to INT 0Ah; IRQ13 remains conditional on a detected 287", RED-first including a RED for a missing INT 71h redirect.  ("Slave IRQ1" is the slave's
input 1 = IRQ9, port A1h bit 1: one line, not two.)  Behaviour of the redirect: kb/bios-anatomy/prior-art-m17-pic-end-masks.md (own words, notes-m17 lane): every image
sends EOI to the slave, then issues INT 0Ah.
Atlas builds only AT boards; PIC_INIT (src/core/at.asm) programs the slave on every one of them and entries.asm declares it (feature byte 1: 2nd 8259), so "the slave exists"
is unconditional here: no board flag, no probe.  M16 closed the cascade (master bit 2 set) at the end of POST unless a 287 answered, which cut off IRQ8 (RTC), IRQ9 and IRQ14
on every 287-less machine, and left IRQ9 masked everywhere.

The oracle for "what the old contract left" is the same source built with -DM17_NO_IRQ2CASCADE (M16 bytes), derived at run time, not typed.  The new contract is stated
independently of it:  master = the old value with bit 2 (the cascade) clear;  slave = FDh without a 287 (IRQ9 alone open), DDh with one (IRQ9 and IRQ13);  every other slave line
(IRQ8, IRQ10-12, IRQ14, IRQ15) masked;  fpu_unmask touches the slave only.

Rows (per board):
  R1  no 287: master IRQ2 (cascade) OPEN, IRQ0/IRQ1 open, every other master line as before; slave FDh (IRQ9 open; IRQ8, IRQ13, IRQ14 masked, individually)
  R2  287 present: the same master byte; slave DDh (IRQ9 and IRQ13 open).  The master half is unchanged from M16; the slave half (IRQ9) is new
  R3  the master byte is the same with and without a 287 (the cascade does not depend on the coprocessor)
  R4  fpu_unmask on its own (masks preset to FFh): with a 287 it writes port A1h only, DDh; without, A1h only, FDh; port 21h never
  R5  the master byte is exactly B8h (floppy builds) or F8h (otherwise): the constant the ruling names
  R6  IVT[71h] -> int71 and IVT[0Ah] -> irq_master (ends the master only)
  R7  INT 71h run through the IVT (the redirect): EOI to the slave (A0h <- 20h) first, then INT 0Ah is entered (a stub hooked on INT 0Ah runs), and with the default INT 0Ah
      the master is ended (20h <- 20h) after the slave
RED: the M16 build (-DM17_NO_IRQ2CASCADE) must FAIL R1, R2, R3, R4, R5 and pass R6, R7 (the suite builds it itself and reports each as a RED or a control); a copy of the
current image whose vec_table maps INT 71h to dummy_int (the redirect missing) must FAIL R6 and R7 and pass R1-R5; run with -DM17_NO_IRQ2CASCADE the rows themselves FAIL."""
import sys, os, contextlib
sys.path.insert(0, 'tests')
_src = open('tests/test_m9b.py', encoding='utf-8').read().split('# ======================================================================= S:')[0]
_args = [a for a in sys.argv[1:] if not a.startswith('-D')]
BOARDS = ('pb686', '86box-neat')
boards = [a for a in _args if a in BOARDS] or list(BOARDS)
sys.argv = [a for a in sys.argv if a not in BOARDS and a != 'both']
exec(compile(_src, 'test_m9b.py[prelude]', 'exec'))
OLD = '-DM17_NO_IRQ2CASCADE'
def red(name, failed, msg=''):
    """a RED: `failed` must be True (the named check failed on the broken build)"""
    tally['PASS' if failed else 'FAIL'] += 1
    print('PASS RED' if failed else 'FAIL RED NOT CAUGHT', name, '|', msg)

def hook_absent_cw(m):                               # no 287: the control/status words keep the empty-socket pattern (as tests/test_m12_fpu.py)
    def h(uc, addr, size, ud):
        bp, ss = R(m, UC_X86_REG_BP), R(m, UC_X86_REG_SS)
        uc.mem_write((ss << 4) + bp + 2, (0x55AA).to_bytes(2, 'little'))
        uc.mem_write((ss << 4) + bp, (0x55AA).to_bytes(2, 'little'))
    m.uc.hook_add(UC_HOOK_CODE, h, None, 0xF0000 + syms['fpu_chk'], 0xF0000 + syms['fpu_chk'])

def boot_post(absent=False):
    """POST to post_scratch_clear (after POST_END_MASKS, before FPU_FLG is zeroed).  m.flg = FPU_FLG, m.sy = the symbols of this image."""
    c = cmos_default(); c[0x14] |= 2; fix_sums(c)
    m = mk(c)
    if absent: hook_absent_cw(m)
    m.boot(0xF0000 + syms['post_scratch_clear'], max_insn=6_000_000)
    m.flg, m.sy = rd(m, PH('FPU_FLG'), 1), dict(syms)
    return m

def unmask_only(m, flg, pre21=0xFF, pre_a1=0xFF):
    """fpu_unmask called on its own with FPU_FLG = flg and the masks preset; returns (port writes, master, slave)"""
    wr(m, PH('FPU_FLG'), flg)
    m.imr[0x21], m.imr[0xA1] = pre21, pre_a1
    m.pw.clear()
    m.call('fpu_unmask')
    return [(p, v) for p, v in m.pw if p in (0x21, 0xA1)], m.imr[0x21], m.imr[0xA1]

def rows(tag):
    """the R rows for the image in img/syms; returns {row: (ok, msg)}"""
    out = {}
    mp, ma = boot_post(), boot_post(absent=True)
    M_, S_ = mp.imr[0x21], mp.imr[0xA1]
    Ma, Sa = ma.imr[0x21], ma.imr[0xA1]
    out['R1'] = (ma.flg == 0 and not Ma & 4 and not Ma & 3 and Sa == 0xFD and not Sa & 2 and all(Sa >> b & 1 for b in (0, 5, 6)),
                 f'no 287: flg={ma.flg} master={Ma:02X} slave={Sa:02X}')
    out['R2'] = (mp.flg == 1 and not M_ & 4 and not M_ & 3 and S_ == 0xDD and not S_ & 0x20 and not S_ & 2 and all(S_ >> b & 1 for b in (0, 6, 7)),
                 f'287: flg={mp.flg} master={M_:02X} slave={S_:02X}')
    out['R3'] = (M_ == Ma and not M_ & 4, f'master with={M_:02X} without={Ma:02X}')
    w1, m1, s1 = unmask_only(mp, 1)
    w0, m0, s0 = unmask_only(ma, 0)
    out['R4'] = (w1 == [(0xA1, 0xDD)] and m1 == 0xFF and s1 == 0xDD and w0 == [(0xA1, 0xFD)] and m0 == 0xFF and s0 == 0xFD,
                 f'287: writes={[(hex(p), hex(v)) for p, v in w1]} master={m1:02X} slave={s1:02X}; none: writes={w0}')
    out['R5'] = (M_ in (0xB8, 0xF8) and Ma in (0xB8, 0xF8), f'master with={M_:02X} without={Ma:02X}')
    iv = lambda v: (rd(mp, v * 4 + 2), rd(mp, v * 4))
    out['R6'] = (iv(0x71) == (0xF000, syms['int71'] & 0xFFFF) and iv(0x0A) == (0xF000, syms['irq_master'] & 0xFFFF),
                 f'71h={iv(0x71)[0]:04X}:{iv(0x71)[1]:04X} 0Ah={iv(0x0A)[0]:04X}:{iv(0x0A)[1]:04X}')
    out['R7'] = redirect(mp)
    return out

STUB = 0x5000
def redirect(m):
    """INT 71h through the IVT: with the default INT 0Ah (EOI order) and with a stub hooked on INT 0Ah (entered?)"""
    m.pw.clear(); m.int(0x71)
    dflt = [(p, v) for p, v in m.pw if p in (0x20, 0xA0)]
    m.uc.mem_write(STUB, asm('cs mov byte [0x5100], 0x77' + chr(10) + 'iret' + chr(10), org=STUB))
    m.uc.mem_write(STUB + 0x100, bytes(1))
    old = m.mem(0x0A * 4, 4); m.uc.mem_write(0x0A * 4, STUB.to_bytes(2, 'little') + bytes(2))
    m.pw.clear(); m.int(0x71)
    hooked = [(p, v) for p, v in m.pw if p in (0x20, 0xA0)]; ran = m.mem(STUB + 0x100, 1)[0]
    m.uc.mem_write(0x0A * 4, old)
    return (dflt == [(0xA0, 0x20), (0x20, 0x20)] and ran == 0x77 and hooked[:1] == [(0xA0, 0x20)],
            f'default INT 0Ah: {[(hex(p), hex(v)) for p, v in dflt]}; hooked: stub ran={ran:02X} ports={[(hex(p), hex(v)) for p, v in hooked]}')

def no_redirect(img0, sy):
    """a copy of the image whose vec_table maps INT 71h to dummy_int: the redirect missing"""
    ent = (0x71 * 4).to_bytes(2, 'little') + (sy['int71'] & 0xFFFF).to_bytes(2, 'little')
    b = bytes(img0); assert b.count(ent) == 1, ('vec_table entry for INT 71h', b.count(ent))
    i = b.index(ent); nb = bytearray(b); nb[i + 2:i + 4] = (sy['dummy_int'] & 0xFFFF).to_bytes(2, 'little')
    return bytes(nb), sy

for b in boards:
    board = b
    img, syms = build(defs, board=b)
    res = rows(b)
    for k, (ok, msg) in res.items():
        check(f'{b} {k}', ok, msg)
    # ---- the M16 build (-DM17_NO_IRQ2CASCADE) is the RED for R1-R5
    if OLD in defs:
        continue                          # run with -DM17_NO_IRQ2CASCADE: the rows above ARE the RED drive, read their FAILs
    io, so = build(defs + (OLD,), board=b)
    keep = (img, syms); img, syms = io, so
    try: old = rows(b)
    finally: img, syms = keep
    for k in ('R1', 'R2', 'R3', 'R4', 'R5'):
        red(f'{b} {k} fails on the M16 build (-DM17_NO_IRQ2CASCADE)', not old[k][0], old[k][1])
    for k in ('R6', 'R7'):
        red(f'{b} {k} control: the M16 build has the INT 71h redirect too (characterisation, not a change)', old[k][0], old[k][1])
    # ---- the redirect missing (vec_table INT 71h -> dummy_int) in the CURRENT image: R6 and R7 fail, the mask rows do not
    keep = (img, syms); img, syms = no_redirect(*keep)
    try: nr = rows(b)
    finally: img, syms = keep
    for k in ('R6', 'R7'):
        red(f'{b} {k} fails with INT 71h mapped to dummy_int (redirect missing)', not nr[k][0], nr[k][1])
    for k in ('R1', 'R2', 'R3', 'R4', 'R5'):
        red(f'{b} {k} control: still passes with the redirect missing (the mask rows do not depend on it)', nr[k][0], nr[k][1])
print(f'PASS {tally["PASS"]}  FAIL {tally["FAIL"]}')
sys.exit(1 if tally['FAIL'] else 0)
