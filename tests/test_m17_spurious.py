# SPDX-License-Identifier: MIT
"""M17 fix lane C (D155 C): the spurious IRQ7 / IRQ15 handlers return to the interrupted code.  Evidence label U (Unicorn, the test_m12_pic machine model:
8259 ISR/IRR/IMR, OCW2 EOIs, OCW3 read-ISR); NOT 86Box, NOT iron.
    python tests/test_m17_spurious.py [pb686|86box-neat|both]        exit 1 on a FAIL or a RED not caught, 2 on COULD-NOT-RUN only

Why: the premerge on 52acb2a crashed test_m12_pic at its first spurious IRQ7 (UC_ERR_FETCH_UNMAPPED).  The M12-PIC stray handlers (dummy_irq, dummy_irq7, dummy_irq15 in
src/core/post.asm) end at dummy_irq_st with POP AX and fell through into the IRET labelled dummy_int.  B2-05 (M17_NO_FF53) moved dummy_int to F000:FF53 and stopped
assembling that IRET, so every stray handler ran on into the string data after it.
D155 C, the contract (the owner's words): "IRQ7: read the master ISR with OCW3; if bit 7 is clear, IRET with no EOI.  IRQ15: read the slave ISR; if bit 7 is clear, EOI the
master only.  Add a RED for the spurious IRQ15 case alongside IRQ7."

Rows (each board; POST run to post_setup_hook, then each case entered through the IVT POST left, from a RAM snapshot taken there; "returns" = execution reaches the
harness IRET stub at F000:stub with SP back at 100h, i.e. an IRET popped the 3-word frame, inside the instruction bound, without a Unicorn fault):
  S1  spurious IRQ7, IRQ1 in service (master ISR 02h): OCW3 0Bh written to 20h before any EOI; no EOI on either PIC; master ISR still 02h; returns; AX-DX and DS kept
  S2  spurious IRQ7, nothing in service (master ISR 00h): as S1 (ISR 00h)
  S3  spurious IRQ15, IRQ13 in service on the slave (master ISR 04h = the cascade, slave ISR 20h): OCW3 0Bh written to A0h before any EOI; no slave EOI; slave ISR still
      20h; the master gets exactly one EOI, specific IRQ2 (62h); returns; registers kept
  S4  spurious IRQ15, slave idle (master ISR 04h, slave ISR 00h): as S3 (slave ISR 00h)
  S5  every IRQ vector 08h-0Fh / 70h-77h that POST leaves on a stray handler (derived from the IVT and the symbols, never typed; empty = refusal), entered as a software
      INT with nothing in service: returns, no EOI
  S6  genuine IRQ7 (master ISR 80h) and genuine IRQ15 (slave ISR 80h, master 04h) return after their specific EOIs (the same tail ends them)
REDs (built by this suite, each board):
  -DBUG_M17_SPUR_NOIRET   the stray-handler tail without its IRET (the 52acb2a bytes):  must FAIL S1-S6
  -DM17_NO_FF53           control, the M16 layout (the handlers fall into the POST-body IRET):  must PASS every row"""
import sys, collections
sys.path.insert(0, 'tests')
_src = open('tests/test_m12_pic.py', encoding='utf-8').read().split('\ndef run_board(')[0]
exec(compile(_src, 'test_m12_pic.py[prelude]', 'exec'))          # harness *, PIC, Sys

BOARDS = ('pb686', '86box-neat')
_args = sys.argv[1:]
boards = [a for a in _args if a in BOARDS] or list(BOARDS)
tally = collections.Counter()


def out(kind, name, msg=''):
    print(kind, name, '|', str(msg)[:600])


def run(board, defs):
    """-> {row: (ok, evidence)}, or None when POST did not reach post_setup_hook (could-not-run)"""
    img, syms = build(defs, board=board)
    m = Sys(img, syms, cmos_default())
    hook = 0xF0000 + syms['post_setup_hook']
    cs, ip = m.boot(hook)
    if (cs << 4) + ip != hook:
        return None
    uc = m.uc
    regions = [(b, e) for b, e, _ in uc.mem_regions()]
    snap = [(b, bytes(uc.mem_read(b, e - b + 1))) for b, e in regions]
    imr0 = (m.m.imr, m.s.imr)
    stub = 0xF0000 + m.stub

    def case(vecn, mis=0, sis=0, mimr=None, simr=None):
        for b, data in snap:
            uc.mem_write(b, data)
        m.m.isr, m.s.isr, m.m.eoi, m.s.eoi, m.m.read_isr, m.s.read_isr = mis, sis, [], [], False, False
        m.m.imr, m.s.imr = (imr0[0] if mimr is None else mimr), (imr0[1] if simr is None else simr)
        n0 = len(m.log)
        err = None
        try:
            r = m.int(vecn, ax=0x1234, bx=0x5678, cx=0x9ABC, dx=0xDEF0, ds=0x2222, max_insn=200_000)
        except UcError as e:
            err, r = str(e), {}
        sp, cs_ = uc.reg_read(UC_X86_REG_SP), uc.reg_read(UC_X86_REG_CS)
        pc = (cs_ << 4) + uc.reg_read(UC_X86_REG_IP)
        ret = err is None and pc == stub and sp == 0x100 and cs_ == 0xF000
        regs = err is None and (r['ax'], r['bx'], r['cx'], r['dx']) == (0x1234, 0x5678, 0x9ABC, 0xDEF0) and uc.reg_read(UC_X86_REG_DS) == 0x2222
        outs = m.log[n0:]
        def ocw3_first(port):
            """OCW3 0Bh (read ISR) written to `port` before the first EOI write to either PIC"""
            for p, v in outs:
                if p == port and v == 0x0B:
                    return True
                if p in (0x20, 0xA0) and not (v & 0x18):        # an OCW2
                    return False
            return False
        ev = 'returned=%s%s pc=%05X sp=%04X EOIs m=%s s=%s ISR m=%02X s=%02X OUTs=%s' % (
            ret, (' (%s)' % err) if err else '', pc, sp, m.m.eoi, m.s.eoi, m.m.isr, m.s.isr, ' '.join('%X<%02X' % pv for pv in outs[:12]))
        return dict(ret=ret, regs=regs, meoi=list(m.m.eoi), seoi=list(m.s.eoi), mi=m.m.isr, si=m.s.isr, o20=ocw3_first(0x20), oA0=ocw3_first(0xA0), ev=ev)

    R = {}
    o = case(0x0F, mis=0x02)
    R['S1'] = (o['o20'] and o['meoi'] == [] and o['seoi'] == [] and o['mi'] == 0x02 and o['ret'] and o['regs'], o['ev'])
    o = case(0x0F, mis=0x00)
    R['S2'] = (o['o20'] and o['meoi'] == [] and o['seoi'] == [] and o['mi'] == 0x00 and o['ret'] and o['regs'], o['ev'])
    o = case(0x77, mis=0x04, sis=0x20)
    R['S3'] = (o['oA0'] and o['seoi'] == [] and o['si'] == 0x20 and o['meoi'] == [('spec', 2)] and o['ret'] and o['regs'], o['ev'])
    o = case(0x77, mis=0x04, sis=0x00)
    R['S4'] = (o['oA0'] and o['seoi'] == [] and o['si'] == 0x00 and o['meoi'] == [('spec', 2)] and o['ret'] and o['regs'], o['ev'])
    stray = {syms[k] for k in ('dummy_irq', 'dummy_irq7', 'dummy_irq15') if k in syms}
    vec = lambda n: (int.from_bytes(snap_ivt[n * 4 + 2:n * 4 + 4], 'little'), int.from_bytes(snap_ivt[n * 4:n * 4 + 2], 'little'))
    snap_ivt = next(d for b, d in snap if b == 0)[:0x400]
    pop = [n for n in list(range(0x08, 0x10)) + list(range(0x70, 0x78)) if vec(n)[0] == 0xF000 and vec(n)[1] in stray]
    bad = []
    for n in pop:
        o = case(n)
        if not (o['ret'] and o['meoi'] == [] and o['seoi'] == []):
            bad.append('INT %02Xh: %s' % (n, o['ev'][:160]))
    R['S5'] = (bool(pop) and not bad, '%d stray-handler vectors %s; failing: %s' % (len(pop), ' '.join('%02X' % n for n in pop), bad[:3] or 'none') if pop else 'REFUSAL: no vector 08h-0Fh/70h-77h points at a stray handler')
    o7 = case(0x0F, mis=0x80, mimr=0x00)
    o15 = case(0x77, mis=0x04, sis=0x80, simr=0x00)
    R['S6'] = (o7['ret'] and o7['meoi'] == [('spec', 7)] and o15['ret'] and o15['seoi'] == [('spec', 7)] and o15['meoi'] == [('spec', 2)], 'IRQ7: %s || IRQ15: %s' % (o7['ev'][:200], o15['ev'][:200]))
    return R


REDS = [(('-DBUG_M17_SPUR_NOIRET',), ('S1', 'S2', 'S3', 'S4', 'S5', 'S6'), 'red'),
        (('-DM17_NO_FF53',), (), 'control')]


def main():
    for b in boards:
        R = run(b, ())
        if R is None:
            tally['CNR'] += 1; out('COULD-NOT-RUN', f'[{b}] good build', 'POST did not reach post_setup_hook'); continue
        for k, (ok, ev) in R.items():
            tally['PASS' if ok else 'FAIL'] += 1; out('PASS' if ok else 'FAIL', f'[{b}] {k}', ev)
        for defs, must, kind in REDS:
            Rr = run(b, defs)
            if Rr is None:
                tally['CNR'] += 1; out('COULD-NOT-RUN', f'[{b}] {defs[0]}', 'POST did not reach post_setup_hook'); continue
            if kind == 'red':
                miss = [k for k in must if Rr[k][0]]
                extra = [k for k, (ok, _) in Rr.items() if not ok and k not in must]
                ok = not miss and not extra
                tally['PASS' if ok else 'FAIL'] += 1
                out('PASS RED' if ok else 'FAIL RED', f'[{b}] {defs[0]}', ('failed ' + ','.join(must)) if ok else 'not caught: %s; unexpected FAIL: %s' % (miss, extra))
            else:
                fails = [k for k, (ok, _) in Rr.items() if not ok]
                tally['PASS' if not fails else 'FAIL'] += 1
                out('PASS CONTROL' if not fails else 'FAIL CONTROL', f'[{b}] {defs[0]}', 'every row passes (M16 layout)' if not fails else 'rows failing: %s' % fails)
    print('TOTAL', dict(tally))
    sys.exit(1 if tally['FAIL'] else (2 if tally['CNR'] else 0))


main()
