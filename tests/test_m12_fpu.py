# SPDX-License-Identifier: MIT
"""M12-FPU (D44): acceptance tests for the 80287 / 80287XL BIOS contract in docs/M12-287-contract.md.  Evidence label: U (Unicorn).  NOT a real 287, NOT iron.
The 287 here is a MODEL (same idea as tests/test_m9g_fpu.py, whose probe-order checks H1-H4 are reused, not repeated): Unicorn executes the x87 instructions for real
(presence), "absent" is made by a hook that leaves the empty-socket pattern 55AAh where FNSTCW/FNSTSW should store, and the error latch / IRQ13 line is derived from the port
writes the BIOS actually made (OUT F0h clears the latch) and from the live 8259 programming (ICW2/ICW3, masks) and IVT.  Nothing is typed in: vectors, masks and addresses come
from the live POST.  Every check has a RED partner: a one-instruction ROM mutation (bytes located by symbol, asserted unique), a hook fixture, a normal-POST control path, or the
existing -DBUG_287_NO_EOI switch.
Usage: python tests/test_m12_fpu.py [-D...]   M9B_BOARD=pb686 for the PB686 image (default 86box-neat).   exit 1 on FAIL."""
import sys, os, contextlib
sys.path.insert(0, 'tests')
from screen import Screen
_src = open('tests/test_m9b.py', encoding='utf-8').read().split('# ======================================================================= S:')[0]
exec(compile(_src, 'test_m9b.py[prelude]', 'exec'))
RED = lambda n, cond, msg='': check('RED ' + n, cond, msg)
IMG0 = (img, syms)
TAG = 'fixture invalidated by an intentional contract change (D143 T-04, D145, D146); semantic assertion retained; no acceptance threshold relaxed'
class Skip(Exception): pass
CNR = [0]
def skipped(why): CNR[0] += 1; print('COULD-NOT-RUN', why)

@contextlib.contextmanager
def using(imgsyms):
    global img, syms
    keep = (img, syms)
    try:
        img, syms = imgsyms
        yield
    finally:
        img, syms = keep

def patched(sym, span, old, new, extra=None):
    """The image with ONE occurrence of `old` inside [sym, sym+span) replaced by `new` (same length).  Asserts the pattern is unique: a mutation that matched twice or never is a broken fixture."""
    i, s = IMG0
    o = s[sym]; w = bytes(i[o:o + span]); old = bytes.fromhex(old); new = bytes.fromhex(new)
    assert len(old) == len(new), sym
    if w.count(old) != 1:
        if defs: raise Skip()          # a -D build has other bytes: the mutation fixtures belong to the default image
        raise AssertionError((sym, old.hex(), w.count(old)))
    b = bytearray(i); p = o + w.index(old); b[p:p + len(old)] = new
    return bytes(b), s

def hook_absent_cw(m):                               # no 287: the control/status words keep the empty-socket pattern
    def h(uc, addr, size, ud):
        bp, ss = R(m, UC_X86_REG_BP), R(m, UC_X86_REG_SS)
        uc.mem_write((ss << 4) + bp + 2, (0x55AA).to_bytes(2, 'little'))
        uc.mem_write((ss << 4) + bp, (0x55AA).to_bytes(2, 'little'))
    m.uc.hook_add(UC_HOOK_CODE, h, None, 0xF0000 + syms['fpu_chk'], 0xF0000 + syms['fpu_chk'])

def hook_dirty_sw(m):                                # a chip that answers the control word but reports a pending exception in the status word
    cmpat = syms['fpu_chk'] + bytes(img[syms['fpu_chk']:syms['fpu_chk'] + 60]).index(bytes.fromhex('807e0000'))
    def h(uc, addr, size, ud):
        bp, ss = R(m, UC_X86_REG_BP), R(m, UC_X86_REG_SS)
        uc.mem_write((ss << 4) + bp, (0x0001).to_bytes(2, 'little'))
    m.uc.hook_add(UC_HOOK_CODE, h, None, 0xF0000 + cmpat, 0xF0000 + cmpat)

def boot_post(absent=False, cmos14_bit1=True, warm=False, hook=None, imgsyms=None, c10=None, c14=None):
    """POST to post_scratch_clear (FPU_FLG is POST scratch, read before it is zeroed).  Returns the machine with m.fi = fpu_init entries, m.flg, m.sy = the symbols used."""
    with using(imgsyms or IMG0):
        c = cmos_default()
        if cmos14_bit1: c[0x14] |= 2
        else: c[0x14] &= ~2
        if c10 is not None: c[0x10] = c10
        if c14 is not None: c[0x14] = c14
        fix_sums(c)
        m = mk(c, sysflag=warm)
        if warm: wr(m, 0x472, 0x1234)
        if absent: hook_absent_cw(m)
        if hook: hook(m)
        n = [0]
        m.uc.hook_add(UC_HOOK_CODE, lambda *a: n.__setitem__(0, n[0] + 1), None, 0xF0000 + syms['fpu_init'], 0xF0000 + syms['fpu_init'])
        m.boot(0xF0000 + syms['post_scratch_clear'], max_insn=6_000_000)
        m.fi, m.flg, m.sy = n[0], rd(m, PH('FPU_FLG'), 1), dict(syms)
        return m

def route(m):
    """IRQ13 as the live 8259 programming and IVT would deliver it: the LAST ICW1 on each chip, then its ICW2/ICW3, the masks, and where the vector points."""
    def icws(chip, mask):
        i = max(k for k, (p, v) in enumerate(m.pw) if p == chip and v == 0x11)
        return [v for p, v in m.pw[i + 1:] if p == mask][:3]
    mi, si = icws(0x20, 0x21), icws(0xA0, 0xA1)
    vec = si[0] + 5
    return dict(master_icw3=mi[1], slave_icw2=si[0], slave_icw3=si[1], vec=vec,
                cascade_open=not m.imr[0x21] & 4, irq13_open=not m.imr[0xA1] & 0x20,
                target=(rd(m, vec * 4 + 2), rd(m, vec * 4)), imr=(m.imr[0x21], m.imr[0xA1]))
def routed(m):
    r = route(m); ent = (0xF000, m.sy['int75'] & 0xFFFF)
    return r['master_icw3'] & 4 and r['slave_icw3'] == 2 and r['vec'] == 0x75 and r['target'] == ent and r['cascade_open'] and r['irq13_open']

def sw_ok(m): return m.flg == 1

# ======================================================================= A: presence and the equipment word (a)
m = boot_post()
r = m.int(0x11)
check('A1 287 present: INT 11h (called through the IVT) returns the BDA word with bit 1 set and nothing else changed (AX == 40:10)', m.flg == 1 and r['ax'] & 2 and r['ax'] == rd(m, 0x410), f"flg={m.flg} int11={r['ax']:04X} 40:10={rd(m, 0x410):04X}")
ma = boot_post(absent=True); ra = ma.int(0x11)
check('A1b 287 absent: INT 11h bit 1 clear, 40:A7 flag 0, and the only difference from the present word is bit 1', ma.flg == 0 and not ra['ax'] & 2 and (r['ax'] & ~2) == ra['ax'], f"present={r['ax']:04X} absent={ra['ax']:04X}")
mc = boot_post(cmos14_bit1=False)
check('A2 detection is by probe, not by CMOS: 287 answering while CMOS 14h bit 1 is CLEAR -> INT 11h bit 1 set (the stale-set / absent direction: A2b, A2c)', mc.flg == 1 and rd(mc, 0x410) & 2, f'flg={mc.flg} equip={rd(mc, 0x410):04X}')
md = boot_post(hook=hook_dirty_sw)
check('A3 a chip that answers FNSTCW but reports exception bits in FNSTSW is NOT reported as a 287 (INT 11h bit 1 clear, IRQ13 stays masked), POST completes', md.flg == 0 and not rd(md, 0x410) & 2 and md.imr[0xA1] & 0x20, f'flg={md.flg} equip={rd(md, 0x410):04X} A1={md.imr[0xA1]:02X}')
# RED partners
try:
    i2 = patched('equip_fix', 160, '74020c02', '90900c02')              # equip_fix: the "no 287" skip removed -> bit 1 always set
    mr = boot_post(absent=True, imgsyms=i2)
    RED('A1b equip_fix always sets bit 1 (je .nf removed): the absent machine reports a 287', mr.flg == 0 and rd(mr, 0x410) & 2, f'equip={rd(mr, 0x410):04X}')
except Skip: skipped("mutation does not apply to a -D build")
try:
    i2 = patched('equip_fix', 160, '74020c02', '74029090')              # the set removed -> never set
    mr = boot_post(imgsyms=i2)
    RED('A1 equip_fix never sets bit 1 (or al,2 removed): a present 287 is not reported', mr.flg == 1 and not rd(mr, 0x410) & 2, f'equip={rd(mr, 0x410):04X}')
except Skip: skipped("mutation does not apply to a -D build")
def stale_bit(imgsyms=None):                          # equip_fix called directly with a stale bit 1 in 40:10 and no chip (the CMOS route to it is closed, see A2c)
    m = boot_post(absent=True, imgsyms=imgsyms)
    with using(imgsyms or IMG0):
        wr(m, 0x410, rd(m, 0x410) | 2); m.call('equip_fix')
    return m
ms = stale_bit()
check('A2b equip_fix drops a stale bit 1 when the probe found nothing (the BDA word is rebuilt from the probe, whatever 40:10 held)', not rd(ms, 0x410) & 2 and ms.flg == 0, f'equip={rd(ms, 0x410):04X}')
# ---- D50: POST derives INT 11h bit 1 AND CMOS 14h bit 1 from the one probe result; CMOS is never an input; the commit leaves the checksum right
def agree(m): return bool(rd(m, 0x410) & 2) == bool(m.cmos[0x14] & 2)
s1 = boot_post(cmos14_bit1=False)                 # CMOS says no 287 (valid checksum), the probe succeeds
s2 = boot_post(absent=True, cmos14_bit1=True)     # CMOS says a 287 (valid checksum), the probe fails
s3 = boot_post(cmos14_bit1=True); s4 = boot_post(absent=True, cmos14_bit1=False)
check('S1 CMOS 14h says no 287, probe succeeds: INT 11h bit 1 AND CMOS 14h bit 1 both SET', s1.flg == 1 and rd(s1, 0x410) & 2 and s1.cmos[0x14] & 2, f'equip={rd(s1, 0x410):04X} cmos14={s1.cmos[0x14]:02X}')
check('S2 CMOS 14h says a 287, probe fails: INT 11h bit 1 AND CMOS 14h bit 1 both CLEARED, and IRQ13 stays MASKED, the cascade is OPEN (CMOS never overrides a failed probe; M17 B1-04: the cascade does not depend on the 287) [%s]' % TAG, s2.flg == 0 and not rd(s2, 0x410) & 2 and not s2.cmos[0x14] & 2 and s2.imr[0xA1] & 0x20 and not s2.imr[0x21] & 4, f'equip={rd(s2, 0x410):04X} cmos14={s2.cmos[0x14]:02X} imr={s2.imr}')
check('S3 INT 11h bit 1 and CMOS 14h bit 1 agree in all four (CMOS claim x probe) combinations', all(agree(x) for x in (s1, s2, s3, s4)) and s3.cmos[0x14] & 2 and not s4.cmos[0x14] & 2, str([(x.flg, rd(x, 0x410) & 2, x.cmos[0x14] & 2) for x in (s1, s2, s3, s4)]))
check('S4 the CMOS checksums (10h-2Dh -> 2Eh/2Fh, 38h-3Dh -> 3Eh/3Fh) are correct after POST changed 14h, in the combinations where 14h changed (S1, S2)', sums_ok(s1.cmos) and sums_ok(s2.cmos), f'{sums_ok(s1.cmos)} {sums_ok(s2.cmos)}')
ib = build(defs + ('-DBUG_287_NO_CMOS_SYNC',), board=board)
r1 = boot_post(cmos14_bit1=False, imgsyms=ib); r2 = boot_post(absent=True, cmos14_bit1=True, imgsyms=ib)
RED('S1/S3 -DBUG_287_NO_CMOS_SYNC (the sync omitted): a present 287 leaves CMOS 14h bit 1 clear while INT 11h says present (disagree)', r1.flg == 1 and rd(r1, 0x410) & 2 and not r1.cmos[0x14] & 2 and not agree(r1), f'equip={rd(r1, 0x410):04X} cmos14={r1.cmos[0x14]:02X}')
ic = patched('cmos_measured', 140, '1f74020c02', '1f90900c02')   # the sync made unconditional (the "not detected" skip removed): the closest mutation, since omitting the sync can only ever clear the bit (14h is rebuilt from scratch)
r2 = boot_post(absent=True, imgsyms=ic)
RED('S2/S3 the sync sets bit 1 whatever the probe said (je .nf removed in cmos_measured): CMOS 14h bit 1 set with no 287 while INT 11h says none', r2.flg == 0 and r2.cmos[0x14] & 2 and not agree(r2), f'cmos14={r2.cmos[0x14]:02X}')
ib = build(defs + ('-DBUG_NOSUM',), board=board)                  # existing switch: the commit skips the checksum, so a changed 14h leaves the OLD sum
r1 = boot_post(cmos14_bit1=False, imgsyms=ib)
RED('S4 -DBUG_NOSUM (the commit without a checksum update): 14h changed and the checksum is wrong', not sums_ok(r1.cmos) and r1.cmos[0x14] & 2, f'sums_ok={sums_ok(r1.cmos)}')
try:
    i2 = patched('equip_fix', 160, '25fd31', '25ff31')                    # the BDA word's bit 1 not cleared before it is rebuilt
    mr = stale_bit(i2)
    RED('A2b equip_fix keeps the old bit 1 (and ax,31FDh -> 31FFh): the stale bit survives with no chip', rd(mr, 0x410) & 2 and mr.flg == 0, f'equip={rd(mr, 0x410):04X}')
except Skip: skipped("mutation does not apply to a -D build")
try:
    _w = bytes(IMG0[0][IMG0[1]['fpu_chk']:IMG0[1]['fpu_chk'] + 60]); _j = _w.find(bytes.fromhex('807e000075'))      # the jne displacement is read, not typed (0.95: the block access after it got shorter)
    i2 = patched('fpu_chk', 60, '807e000075%02x' % (_w[_j + 5] if _j >= 0 else 0), '807e00009090')   # the status-word test removed
    mr = boot_post(hook=hook_dirty_sw, imgsyms=i2)
    RED('A3 FNSTSW result not tested (jne removed): the chip with a pending exception IS reported as a 287', mr.flg == 1, f'flg={mr.flg}')
except Skip: skipped("mutation does not apply to a -D build")
try:
    _w = bytes(IMG0[0][IMG0[1]['fpu_chk']:IMG0[1]['fpu_chk'] + 60]); _j = _w.find(bytes.fromhex('83f83f75'))      # M15 A4W: the jne displacement is read, not typed (W23's wait moved it)
    i2 = patched('fpu_chk', 60, '83f83f75%02x' % (_w[_j + 4] if _j >= 0 else 0), '83f83f9090')                 # the control-word test removed
    mr = boot_post(absent=True, imgsyms=i2)
    RED('A1b control word not tested (jne removed): an empty socket is reported as a 287', mr.flg == 1, f'flg={mr.flg}')
except Skip: skipped("mutation does not apply to a -D build")

# ======================================================================= B/C: cold start, warm boot, shutdown return (b, c)
m = boot_post()
f01 = [(p, v) for p, v in m.pw if p in (0xF0, 0xF1)]
check('B1 cold POST (8042 system flag clear): fpu_init ran once per POST pass (entries == F1h writes), the reset is OUT F1h,0 and the LAST word the 287 sees from the BIOS is OUT F0h,0 (busy/error latch clear, reset released)',
      m.fi >= 1 and m.fi == len(m.w(0xF1)) and set(m.w(0xF1)) == {0} and f01[-1] == (0xF0, 0), f'entries={m.fi} F1={m.w(0xF1)} last={f01[-1:]}')
mw = boot_post(warm=True)
check('C1 warm boot (8042 system flag + 40:72 = 1234h, the Ctrl-Alt-Del path): the warm POST path was taken, the 287 is reset (F1h once) and probed again, same result as cold', mw.fi == 1 and mw.w(0xF1) == [0] and mw.flg == 1 and rd(mw, 0x410) & 2 and mw.w(0xF0) == [0, 0], f'entries={mw.fi} F1={mw.w(0xF1)} flg={mw.flg} equip={rd(mw, 0x410):04X}')
def shutdown(code):                                        # a real reset through the BIOS entry with the 8042 flag held: CMOS 0Fh = code, resume vector at TRAP
    m = mk(sysflag=True); m.cmos[0x0F] = code
    wr(m, 0x467, TRAP); wr(m, 0x469, 0); m.uc.mem_write(TRAP, b'\xEB\xFE')
    m.boot(TRAP, max_insn=300_000)
    return m
TRAP = 0x5000
for code in (0x05, 0x09, 0x0A):
    ms = shutdown(code)
    if code == 5:      # M14 A3 (the owner's 4.2 ruling, D69 item 2): 05h resets the 287 (one OUT F1h,0); still no F0h and no port 61h write.  M18 SV-12 (D172, AR-7): the 8259s
        # are no longer re-programmed (fixture invalidated by an intentional contract change; semantic assertion retained; no acceptance threshold relaxed).
        # [Superseded 2026-10-25: "both 8259s are re-initialised (ICW1 on 20h and A0h) and masked"; -DM18_NO_SV12 builds that]
        icw = [(p, v) for p, v in ms.pw if p in (0x20, 0xA0) and v & 0x10]
        check('C2 shutdown return 05h (M14 A3, M18 SV-12): the 287 is reset (one OUT F1h,0, no F0h), neither 8259 is re-initialised or masked (no ICW1, no 21h/A1h write), port 61h untouched',
              ms.w(0xF1) == [0] and not ms.w(0xF0) and icw == [] and not ms.w(0x21) and not ms.w(0xA1) and not ms.w(0x61),
              f'pw={[(hex(p), v) for p, v in ms.pw if p in (0xF0, 0xF1, 0x20, 0x21, 0xA0, 0xA1, 0x61)]}')
        continue
    check(f'C2 shutdown return {code:02X}h: no write to F1h/F0h (the 287 is NOT reset or cleared) and none to the 8259s/8042 on the way to the resume vector (the PC/AT shutdown-return contract: nothing is re-initialised); port 61h untouched',
          ms.w((0xF1, 0xF0, 0x20, 0x21, 0xA0, 0xA1)) == [] and not ms.w(0x61) and ms.w(0xF1) == [], f'pw={[(hex(p), v) for p, v in ms.pw if p in (0xF0, 0xF1, 0x20, 0x21, 0xA0, 0xA1, 0x61)]}')
mn = mk(sysflag=True); mn.cmos[0x0F] = 0x01; mn.boot(0xF0000 + syms['post_scratch_clear'], max_insn=6_000_000)
RED('C2 control: CMOS 0Fh = 01h is no shutdown code, POST runs and writes F1h (the same predicate used by C2 sees it)', mn.w(0xF1) == [0], f'F1={mn.w(0xF1)}')

# ======================================================================= D: IRQ13 / INT 75h (d)
m = boot_post()
rt = route(m)
check('D1 287 present: IRQ13 is routed and open - slave ICW2 = 70h so IRQ13 = INT 75h, slave ICW3 = 2 / master ICW3 bit 2 (the cascade on IRQ2), IVT[75h] = the BIOS handler int75, master IRQ2 and slave IRQ13 unmasked', routed(m), str({k: (hex(v) if isinstance(v, int) else v) for k, v in rt.items()}))
check('D1b ...and the state is exactly "nothing else open on the slave" except IRQ9, the INT 71h redirect (A1h = DDh) and the master has IRQ0/1(/6) + the cascade (characterisation of Atlas, not a PC/AT requirement) [%s]' % TAG, m.imr[0xA1] == 0xDD and not m.imr[0x21] & 4, f'imr 21={m.imr[0x21]:02X} A1={m.imr[0xA1]:02X}')
try:
    i2 = patched('fpu_unmask', 40, '24df', '24ff'); mr = boot_post(imgsyms=i2)
    RED('D1 fpu_unmask leaves IRQ13 masked on the slave (and al,DFh -> FFh)', not routed(mr) and mr.flg == 1, str(route(mr)['irq13_open']))
except Skip: skipped("mutation does not apply to a -D build")
try:
    if defs: raise Skip()
    _o = bytes(IMG0[0]); _fu = IMG0[1]['fpu_unmask']
    # an expansion of the macro is `mov al, B8h|F8h` / `out 21h, al` / `call fpu_unmask`; the call is what tells it from another write of the same value (0.95,
    # M19_NO_SCANIRQ2: the adapter ROM scan writes F8h to 21h too, so the two-byte-pair count of before found a second "constant")
    _at = [k for k in range(len(_o) - 6) if _o[k] == 0xB0 and _o[k + 1] in (0xB8, 0xF8) and _o[k + 2:k + 5] == bytes.fromhex('e621e8')
           and (k + 7 + int.from_bytes(_o[k + 5:k + 7], 'little')) & 0xFFFF == _fu & 0xFFFF]
    assert len(_at) == 2 and len({_o[k + 1] for k in _at}) == 1, ('POST_END_MASKS master constant: expected the macro twice (POST and shutdown 04h), one constant', [(hex(k), hex(_o[k + 1])) for k in _at])
    _b = bytearray(_o)
    for _i in _at: _b[_i + 1] |= 0x04       # both expansions of the macro: B8h/F8h -> BCh/FCh: the M16 closed-cascade constant (the line in fpu_unmask that used to open it is gone)
    mr = boot_post(imgsyms=(bytes(_b), IMG0[1]))
    RED('D1 POST_END_MASKS leaves the cascade IRQ2 masked on the master (mov al,B8h -> BCh): IRQ13 can never reach the CPU [%s]' % TAG, not routed(mr) and mr.flg == 1, str(route(mr)['cascade_open']))
except Skip: skipped("mutation does not apply to a -D build")
ma = boot_post(absent=True); ra = route(ma)
check('D2 no 287: IRQ13 stays masked after POST (no IRQ13 can ever fire), the cascade is OPEN and IRQ9 is open (slave A1h = FDh), the handler vector is installed anyway [%s]' % TAG, not ra['irq13_open'] and ra['cascade_open'] and ma.imr[0xA1] == 0xFD and ra['target'] == (0xF000, ma.sy['int75'] & 0xFFFF), str(ra))
try:
    i2 = patched('fpu_unmask', 40, '1f7402', '1f9090'); mr = boot_post(absent=True, imgsyms=i2)
    RED('D2 fpu_unmask opens IRQ13 even with no 287 (je .x removed): a floating bus line could interrupt', route(mr)['irq13_open'] and route(mr)['cascade_open'], str(route(mr)['imr']))
except Skip: skipped("mutation does not apply to a -D build")

def deliver(m, sy, pre=None):
    """IRQ13 taken: the CPU vectors through the IVT to int75 (m.int does the same walk).  The 287 error latch is set by us; it is "cleared" by an OUT F0h; nmi_int entries are counted."""
    ent = [0]
    m.uc.hook_add(UC_HOOK_CODE, lambda *a: ent.__setitem__(0, ent[0] + 1), None, 0xF0000 + sy['nmi_int'], 0xF0000 + sy['nmi_int'])
    m.pw = []; m.p61 = 0
    r = m.int(0x75, ax=0xBEEF, bx=0x1111, cx=0x2222, dx=0x3333, si=0x4444)
    order = [(p, v) for p, v in m.pw if p in (0xF0, 0xF1, 0x20, 0xA0, 0x61)]
    return r, order, ent[0], Screen.read(m)
def irq13_ok(m, r, order, nmi, scr):
    latch_cleared = any(p == 0xF0 for p, v in order)
    first = [p for p, v in order]
    return (latch_cleared and first[:1] == [0xF0] and [(p, v) for p, v in order if p in (0xA0, 0x20)] == [(0xA0, 0x20), (0x20, 0x20)]
            and not any(p == 0xF1 for p, v in order) and nmi == 1 and not any(p == 0x61 for p, v in order)
            and (r['ax'], r['bx'], r['cx'], r['dx']) == (0xBEEF, 0x1111, 0x2222, 0x3333) and R(m, UC_X86_REG_SI) == 0x4444 and R(m, UC_X86_REG_DS) == 0x40 and scr.lacks(b'rror'))      # negative: the characters are absent whatever their attribute
m = boot_post()
r, order, nmi, scr = deliver(m, m.sy)
check('D3 287 error taken (IRQ13 -> INT 75h, the real nmi_int behind it): OUT F0h,0 FIRST (latch cleared), then EOI to the slave then the master, INT 02h entered exactly once and returns (port 61h shows no parity/IOCHK latch -> no message, no halt), F1h not written, AX BX CX DX SI DS kept', irq13_ok(m, r, order, nmi, scr), f'order={[(hex(p), v) for p, v in order]} nmi={nmi} regs={r}')
for nm, mkimg in (('BUG_287_NO_EOI (existing switch)', lambda: build(defs + ('-DBUG_287_NO_EOI',), board=board)),
                  ('OUT F0h removed (e6 f0 -> nops): the error latch stays set and IRQ13 stays asserted', lambda: patched('int75', 24, 'e6f0', '9090')),
                  ('EOI order swapped (master before slave)', lambda: patched('int75', 24, 'e6a0e620', 'e620e6a0')),
                  ('INT 02h not chained (cd 02 -> nops): a runtime hooking INT 02h never hears of the error', lambda: patched('int75', 24, 'cd02', '9090'))):
    try: imgs = mkimg()
    except Skip: skipped('D3 ' + nm); continue
    mr = boot_post(imgsyms=imgs); rr = deliver(mr, mr.sy)
    RED('D3 ' + nm, not irq13_ok(mr, *rr), f'order={[(hex(p), v) for p, v in rr[1]]} nmi={rr[2]}')
# AT convention, documented limit: INT 02h behind IRQ13 judges port 61h; with a parity latch really set the IRQ13 path reports it (halts) - the NMI discipline tests (test_m9b N4/N4b, test_b2, test_b3) own that, not repeated.

# ======================================================================= E: what POST leaves in the MSW (e, f)
def msw_clear(m): cr0 = R(m, UC_X86_REG_CR0); return cr0 & 0xF == 0
def set_em(m):
    def h(uc, addr, size, ud): uc.reg_write(UC_X86_REG_CR0, uc.reg_read(UC_X86_REG_CR0) | 4)
    m.uc.hook_add(UC_HOOK_CODE, h, None, 0xF0000 + syms['cmos_apply'], 0xF0000 + syms['cmos_apply'])
m = boot_post(); ma = boot_post(absent=True)
check('E1 MSW after POST, 287 present and absent: PE, MP, EM, TS all clear - ESC instructions are executed (not trapped as #NM / not emulated), so an application probing with its own FNINIT/FNSTSW sees the real chip or none', msw_clear(m) and msw_clear(ma), f'present MSW={R(m, UC_X86_REG_CR0) & 0xF:X} absent MSW={R(ma, UC_X86_REG_CR0) & 0xF:X}')
mr = boot_post(hook=set_em)
RED('E1 fixture: something sets MSW.EM during POST -> the MSW check fails', not msw_clear(mr), f'MSW={R(mr, UC_X86_REG_CR0) & 0xF:X}')
check('E2 no 287: POST runs to its end without waiting on the coprocessor (the probe uses no WAIT, reached post_scratch_clear within the instruction budget) and INT 11h answers', ma.flg == 0 and ma.int(0x11)['ax'] == rd(ma, 0x410), f'flg={ma.flg}')

# ---- D50: bit 1 must not disturb the other bits of 14h (floppy present/count 7-6 and 0, video 5-4).  Expected values are derived from POST's inputs by the rule cmos_measured applies
# (drive types in CMOS 10h: count = non-zero nibbles; 14h = 0 for none, else ((count-1)<<6)|1; video mode 7 -> 30h else 20h); the starting 14h is garbage that must be replaced, not merged.
def exp14(c10, mono):
    n = (c10 >> 4 != 0) + (c10 & 15 != 0)
    return (0 if n == 0 else (((n - 1) << 6) | 1)) | (0x30 if mono else 0x20)
def mono_hook(m):
    def h(uc, addr, size, ud): uc.mem_write(0x449, b'')
    m.uc.hook_add(UC_HOOK_CODE, h, None, 0xF0000 + syms['cmos_measured'], 0xF0000 + syms['cmos_measured'])
PAT = [('two floppies + colour', 0x44, False, 0xFF), ('one floppy + mono', 0x40, True, 0x00), ('no floppy + colour', 0x00, False, 0x5C), ('one floppy (B only) + mono', 0x04, True, 0xFD)]
def bits_ok(imgsyms=None):
    bad = []
    for nm, c10, mono, c14 in PAT:
        for absent in (False, True):
            m = boot_post(absent=absent, c10=c10, c14=c14, hook=mono_hook if mono else None, imgsyms=imgsyms)
            want = exp14(c10, mono) | (0 if absent else 2); got = m.cmos[0x14]
            if got != want or (got & ~2) != exp14(c10, mono): bad.append((nm, 'absent' if absent else 'present', f'{got:02X}!={want:02X}'))
    return bad
bad = bits_ok()
check('S5 every bit of 14h other than bit 1 ends as POST derives it from its inputs (drive types, video mode), from 4 input patterns x 287 present/absent; bit 1 = the probe', not bad, str(bad))
ib = build(defs + ('-DBUG_287_CMOS_LITERAL',), board=board)
bad = bits_ok(ib)
RED('S5 -DBUG_287_CMOS_LITERAL (14h written as the literal 02h): the other bits are lost', bool(bad), f'{len(bad)} of {len(PAT) * 2} cases differ, e.g. {bad[:2]}')
print(f"{tally['PASS']} PASS, {tally['FAIL']} FAIL")
sys.exit(1 if tally['FAIL'] else (2 if CNR[0] else 0))      # UXP2 UX-X-01: a mutation that could not run exits 2, never 0
