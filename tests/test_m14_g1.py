# SPDX-License-Identifier: MIT
"""M14 G1 (A1, A2: D69 item 1; M14 brief section 5; RECONCILIATION decisions 1 and 24) under Unicorn (evidence U: a MODELLED channel, logic only).
An empty IDE channel is classified before any SRST: FFh / 7Fh at once; 00h, or BSY with any of ERR/CORR/DRQ/DF and every task-file register equal,
only if it holds for about 1 s. Everything else takes the SRST and the 31 s budget as in M13.

THE CLOCK. The shared harness PIT moves by 7 per byte read, which is not time. Here a ClockMachine charges every port access a fixed number of model
microseconds (US_PER_IO; iron measured about 2.0 us per Alternate Status read, M13 bench sheet F) and PIT counter 0 is modelled in mode 3 from that
clock (counts down by 2 at 1.193182 MHz, so the BIOS sees a wrap every 27.46 ms). Durations below are model time between hd_init's entry and
cmos_post's entry (hd_init + atapi_init), in wraps of 27.46 ms. It shows the BOUND in model time, not iron seconds. Display-adapter ports
(3B0h-3DFh) are not charged: the model CGA never shows retrace, so its status polls run to a timeout no real adapter costs (57,400 reads for two lines).

    python tests/test_m14_g1.py            good build passes; M13 (-DM14_NO_G1) fails the REDs; each guard fails under its own wrong build
    python tests/test_m14_g1.py -DBUG_G1_NOEQ          only that RED (an argv item that names a RED below is the item filter, as before)
    python tests/test_m14_g1.py -DM15_NO_UXP           FRZ-4: any OTHER -D item is a build define applied to the good build and every RED build (tools/smoke.py --red)
Wrong builds: BUG_G1_BSYONLY (BSY alone also empty), BUG_G1_SHORTWIN (window of one wrap), BUG_G1_FFWAIT (FFh waits the window), BUG_G1_ANY00 (00h
empty at once), BUG_G1_NOEQ (no register-equality clause), BUG_G1_ERRABS (a stale ERR with BSY clear taken for empty)."""
import sys, pathlib, re
sys.path.insert(0, 'tests')
from test_m12_storage import *            # build, Machine, bootm helpers, text, pv, disk, PH
from ata_model import AtaIde, AtaDev
import argvdefs

WRAP_US = 32768 / 1.193182               # one latch-read wrap of PIT counter 0 in mode 3: 27,462 us
SRC = (ROOT / 'src/core/int13.asm').read_text()
POST_WRAPS = int(re.search(r'^HD_POST_WRAPS\s+equ\s+(\d+)', SRC, re.M).group(1))
LBA8 = 8192


class ClockMachine(Machine):
    def __init__(self, *a, us_per_io=1.0, **k):
        self.us, self.us_per_io, self.on = 0.0, us_per_io, False
        self.latch, self.lsb = None, True
        super().__init__(*a, **k)

    def count(self):
        return (65536 - (2 * int(self.us * 1.193182)) % 65536) & 0xFFFE

    def _in(self, uc, port, size, ud):
        if not self.on:
            return super()._in(uc, port, size, ud)
        if not 0x3B0 <= port <= 0x3DF:          # the display adapter's ports are not charged: the model CGA has no retrace, so its status polls run to their timeout
            self.us += self.us_per_io
        if port == 0x40:
            v = self.latch if self.latch is not None else self.count()
            if self.lsb:
                self.lsb = False
                return v & 255
            self.lsb, self.latch = True, None
            return v >> 8
        return super()._in(uc, port, size, ud)

    def _out(self, uc, port, size, val, ud):
        if not self.on:
            return super()._out(uc, port, size, val, ud)
        if not 0x3B0 <= port <= 0x3DF:
            self.us += self.us_per_io
        if port == 0x43:
            if val & 0xF0 == 0:                 # counter 0 latch
                self.latch, self.lsb = self.count(), True
            return
        if port == 0x40:
            return
        return super()._out(uc, port, size, val, ud)


def run(img, syms, ide, us_per_io=1.0, end_after_us=None, max_insn=400_000_000):
    """POST to the Setup hook with the clock running from hd_init's entry to cmos_post's entry. end_after_us: the float ends that long after hd_init
    starts (a device that reads like a float while it starts up). Returns (machine, wraps spent in hd_init + atapi_init)."""
    c = cmos_default()
    c[0x39] = 0
    c[0x3D] = 0
    fix_sums(c)
    m = ClockMachine(img, syms, c, ram_kb=640, us_per_io=us_per_io)
    m.ide = ide
    ide.clock = lambda: m.us
    m.add_card(0x3D4)
    t = {}

    def start(uc, a, s, u):
        m.on, t['a'] = True, m.us
        if end_after_us is not None:
            ide.float_end = m.us + end_after_us

    def stop(uc, a, s, u):
        if m.on:
            m.on, t['b'] = False, m.us
    a0, a1 = 0xF0000 + syms['hd_init'], 0xF0000 + syms['cmos_post']
    m.uc.hook_add(UC_HOOK_CODE, start, None, a0, a0)
    m.uc.hook_add(UC_HOOK_CODE, stop, None, a1, a1)
    m.boot(0xF0000 + syms['post_setup_hook'], max_insn=max_insn)
    w = (t['b'] - t['a']) / WRAP_US if 'b' in t else float('inf')
    return m, w


def st(m):
    return list(m.mem(PH('HD_ST'), 2))


def run_all(defs):
    res = {}

    def ck(name, ok, msg=''):
        res[name] = (bool(ok), msg)
    img, syms = build(AP.defs(defs), board='pb686')         # FRZ-4: the command line's build defines first, then this run's own RED switch
    AP.note(img, 'pb686', AP.defs(defs), base=not defs)

    def found(m):
        return st(m) == [1, 0] and pv(m, 'HD_PRES') == 1

    # ---- REDs: a float that is not FFh
    for nm, v in (('R1', 0xEF), ('R2', 0xED)):
        ide = AtaIde(float_value=v)
        m, w = run(img, syms, ide)
        tx = text(m)
        ck('%s float_value=%02Xh (every register, BSY+DRDY+DF+DSC+ERR class): hd_init returns within 40 wraps (%.1f), no SRST (%d), HD_ST = 0/0, no "not ready" line, ONE line "ATA channel: no device (bus reads %02Xh)", "Hard disk 0: none"'
           % (nm, v, w, ide.srst_count, v), w < 40 and ide.srst_count == 0 and st(m) == [0, 0] and 'not ready' not in tx
           and tx.count('IDE channel: no device (bus reads %02Xh)' % v) == 1 and 'Hard disk 0: none' in tx, f'w={w:.1f} srst={ide.srst_count} ST={st(m)}')
    ide = AtaIde(float_value=0x7F)
    m, w = run(img, syms, ide)
    ck('R3 float_value=7Fh: empty at once, no SRST (%d), %.2f wraps, the POST line names 7Fh' % (ide.srst_count, w),
       ide.srst_count == 0 and w < 1 and 'bus reads 7Fh' in text(m), f'srst={ide.srst_count} w={w:.2f}')
    ide = AtaIde(float_value=0x00)
    m, w = run(img, syms, ide)
    ck('R4 float_value=00h held through the window: empty, no SRST (%d), %.1f wraps (under 40), HD_ST 0/0, line names 00h' % (ide.srst_count, w),
       ide.srst_count == 0 and w < 40 and st(m) == [0, 0] and 'bus reads 00h' in text(m), f'srst={ide.srst_count} w={w:.1f}')

    # ---- guards
    ide = AtaIde(disk(LBA8, 1), float_value=0x80)
    m, w = run(img, syms, ide, us_per_io=4.0, end_after_us=5_000_000)
    ck('g1 a device reading 80h in every register for 5 s (%.0f wraps) then answering IDENTIFY is found (HD_ST %s), via the SRST path (%d), %.0f wraps'
       % (5e6 / WRAP_US, st(m), ide.srst_count, w), found(m) and ide.srst_count == 1 and w > 5e6 / WRAP_US - 2, f'ST={st(m)} srst={ide.srst_count} w={w:.0f}')
    ide = AtaIde(disk(LBA8, 1), float_value=0x89)
    m, w = run(img, syms, ide, end_after_us=200_000)
    ck('g2 a device showing 89h (BSY, DRQ, ERR) in every register for 200 ms and then a changing status is found (HD_ST %s), SRST %d' % (st(m), ide.srst_count),
       found(m) and ide.srst_count == 1, f'ST={st(m)} srst={ide.srst_count} w={w:.1f}')
    ide = AtaIde()
    m, w = run(img, syms, ide)
    ck('g3 float FFh (an empty AtaIde, as S2): empty with no SRST, at once (%.3f wraps, %d status reads), the line names FFh' % (w, ide.polls),
       ide.srst_count == 0 and w < 1 and ide.polls < 2048 and 'bus reads FFh' in text(m), f'srst={ide.srst_count} w={w:.3f} polls={ide.polls}')
    ide = AtaIde(float_value=0x80)
    m, w = run(img, syms, ide, us_per_io=10.0)
    ck('g4 PINNED LIMITATION: float_value=80h (BSY alone) is a device by the rule: one SRST, the full budget (%.0f wraps of %d), HD_ST[0] = 3, "ATA master: no answer (timed out)" (M15 UXP UX-05, CC-T)'
       % (w, POST_WRAPS), ide.srst_count == 1 and w >= POST_WRAPS - 2 and st(m)[0] == 3 and 'IDE master: no answer (timed out)' in text(m), f'srst={ide.srst_count} w={w:.0f} ST={st(m)}')

    # ---- edge cases (brief A1/A2 "added REDs")
    ide = AtaIde(disk(LBA8, 1), float_value=0x00)
    m, w = run(img, syms, ide, end_after_us=100_000)
    ck('e1 a bus that reads 00h for 100 ms and then changes is NOT empty: SRST %d, the disk is found (HD_ST %s)' % (ide.srst_count, st(m)),
       ide.srst_count == 1 and found(m), f'srst={ide.srst_count} ST={st(m)}')
    ide = AtaIde(float_value=0xEF, float_regs={0x1F2: 0x01})
    m, w = run(img, syms, ide, us_per_io=10.0)
    ck('e2 EFh everywhere but Sector Count reads 01h: not the float pattern (decision 1), takes the SRST path (%d SRST, %.0f wraps)' % (ide.srst_count, w),
       ide.srst_count == 1 and 'IDE channel: no device' not in text(m), f'srst={ide.srst_count} w={w:.0f}')
    ide = AtaIde(disk(LBA8, 1), float_value=0x80)
    m, w = run(img, syms, ide, us_per_io=4.0, end_after_us=3_000_000)
    ck('e3 a CF busy (80h everywhere) for 3 s after power-on is still found (HD_ST %s)' % st(m), found(m), f'ST={st(m)} srst={ide.srst_count}')
    a, b = disk(LBA8, 1), disk(LBA8 * 2, 2)
    for d_ in (a, b):
        d_.status, d_.regs[1] = 0x51, 0x04
    ide = AtaIde(a, b)
    m, w = run(img, syms, ide)
    ck('e4 a stale ERR with BSY clear and DRDY set (51h) on both selects is not an empty channel: SRST %d, both disks found (HD_ST %s)' % (ide.srst_count, st(m)),
       ide.srst_count == 1 and st(m) == [1, 1], f'srst={ide.srst_count} ST={st(m)}')
    return res


REDS = [('-DM14_NO_G1', ('R1', 'R2', 'R3', 'R4')),          # the M13 rule
        ('-DBUG_G1_BSYONLY', ('g1', 'g4', 'e3')),
        ('-DBUG_G1_SHORTWIN', ('g2',)),
        ('-DBUG_G1_FFWAIT', ('g3',)),
        ('-DBUG_G1_ANY00', ('e1',)),
        ('-DBUG_G1_NOEQ', ('e2',)),
        ('-DBUG_G1_ERRABS', ('e4',))]


AP = None


def main():
    global AP
    reds = {d for d, _ in REDS}
    only = [a for a in sys.argv[1:] if a in reds or not a.startswith('-D')]      # the item filter (its meaning before FRZ-4)
    AP = argvdefs.Applied(tuple(a for a in sys.argv[1:] if a.startswith('-D') and a not in reds), 'test_m14_g1')
    fails = 0
    if not only:
        good = run_all(())
        for k, (ok, msg) in good.items():
            print('PASS' if ok else 'FAIL', k, '|', msg)
            fails += not ok
        print('good build:', 'ALL PASS' if not fails else '%d FAILING' % fails)
    allred = True
    for d, names in REDS:
        if only and d not in only:
            continue
        rr = run_all((d,))
        nf = sum(not v[0] for v in rr.values())
        miss = [n for n in names if not any(k.split(' ')[0] == n and not v[0] for k, v in rr.items())]
        print('PASS RED' if not miss else 'FAIL RED', d, ('caught ' + ','.join(names)) if not miss else 'NOT CAUGHT ' + ','.join(miss),
              '| %d PASS %d FAIL: %s' % (len(rr) - nf, nf, ' '.join(k.split(' ')[0] for k, v in rr.items() if not v[0])))
        allred = allred and not miss
    v = AP.verdict()
    if v is not None:                       # FRZ-4: only when the command line gave build defines (the FULL run prints no extra PASS/FAIL line)
        print('PASS' if v[0] else 'FAIL', 'IDENT', '|', v[1])
        fails += not v[0]
    print('SUMMARY', 'ok' if not fails and allred else 'FAILED', 'failing=%d all_red_caught=%s' % (fails, allred))
    sys.exit(0 if not fails and allred else 1)


if __name__ == '__main__':
    main()
