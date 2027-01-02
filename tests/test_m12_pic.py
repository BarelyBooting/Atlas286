# SPDX-License-Identifier: MIT
"""M12-PIC (D53): G09 (unclaimed / spurious IRQ discipline) and G11 (PIC / PIT / DMA initialisation as POST leaves it). Unicorn (U) only.
Usage: python tests/test_m12_pic.py      (builds the good image of BOTH boards, then every RED variant itself)
`PASS RED <switch> ...` means the deliberately broken build failed the named guards, as required; the script exits 1 if any good-build
check fails or any RED variant is NOT caught.  Model limits: the 8259 model has ISR/IRR/IMR, ICW1-4 sequencing, OCW2 (non-specific and
specific EOI) and OCW3 read-ISR/IRR; it has no interrupt delivery (a test sets ISR as the hardware would have and calls the vector through
the IVT as left by POST).  The PIT and 8237 models only record programming (no counting, no transfers).  It proves what POST writes, not
that a real 8259/8254/8237 accepts it (that is E/I)."""
import sys; sys.path.insert(0, 'tests')
from harness import *

BOARDS = ('86box-neat', 'pb686')
# RED variant -> the check-name prefixes it must fail
REDS = [
    (('-DBUG_PIC_ALWAYS_EOI',), ('G09-spur7', 'G09-spur15', 'G09-sw', 'G09-gen7', 'G09-gen15')),
    (('-DBUG_PIC_BASE',), ('G11-pic-base',)),
    (('-DBUG_PIC_ICW3',), ('G11-pic-cascade',)),
    (('-DBUG_PIT_DIV',), ('G11-pit-ch0',)),
    (('-DBUG_DMA_CASCADE',), ('G11-dma-cascade',)),
    (('-DBUG_DMA_NOUNMASK',), ('G11-dma-mask',)),
    (('-DBUG_PIC_ICW1',), ('G11-pic-icw1',)),
    (('-DBUG_PIC_ICW4',), ('G11-pic-icw4',)),
    (('-DBUG_PIC_NOSLAVE',), ('G11-pic-count', 'G11-pic-icw1 slave')),
    (('-DBUG_PIC_MASK',), ('G11-pic-mask timer',)),
    (('-DBUG_PIT_CH1',), ('G11-pit-ch1',)),
    (('-DBUG_PIT_CH2',), ('G11-pit-ch2 speaker', 'G11-pit-ch2 beeper')),
    (('-DBUG_DMA_NOCLEAR',), ('G11-dma-init master 8237 (ch0-3): master clear',)),
    (('-DBUG_DMA_CMD',), ('G11-dma-init master 8237 (ch0-3): command',)),
    (('-DBUG_DMA_MODE',), ('G11-dma-mode',)),
    (('-DBUG_DMA_PAGE',), ('G11-dma-page',)),
    (('-DBUG_PIC_NOMASK',), ('D54-gen-master', 'D54-gen-slave')),
    (('-DBUG_PIC_MASK_CASCADE',), ('D54-gen-slave',)),
    (('-DBUG_PIC_SLAVE_MASKALL',), ('D54-slave-usable',)),
    (('-DBUG_PIC_SPUR7_MASK',), ('D54-spur7',)),
    (('-DBUG_PIC_SPUR15_MASK',), ('D54-spur15',)),
    (('-DBUG_PIC_SW_MASK',), ('D54-sw',)),
    (('-DBUG_PIC_SW77_EOI',), ('D54-sw software',)),
]


def hx(v):
    return 'none' if v is None else f'{v:#x}'


class PIC:
    def __init__(self, name):
        self.name, self.imr, self.isr, self.irr = name, 0xFF, 0, 0
        self.read_isr, self.state, self.icw, self.eoi = False, 0, [], []      # eoi: ('nonspec',) / ('spec', n)
        self.icw_done = []            # every completed ICW sequence: list of ICW values

    def wr(self, a0, v):
        if a0 == 0:
            if v & 0x10:              # ICW1: clears IMR, ISR; edge/cascade/ICW4 from bits
                self.icw, self.state, self.imr, self.isr, self.read_isr = [v], 2, 0, 0, False
            elif v & 0x08:            # OCW3
                if v & 2:
                    self.read_isr = bool(v & 1)
            else:                     # OCW2
                if v == 0x20:
                    self.eoi.append(('nonspec',))
                    if self.isr:
                        self.isr &= ~(self.isr & -self.isr) & 0xFF
                elif v & 0xE0 == 0x60:
                    self.eoi.append(('spec', v & 7)); self.isr &= ~(1 << (v & 7)) & 0xFF
                else:
                    self.eoi.append(('other', v))
        elif self.state:
            self.icw.append(v)
            need = 2 + (0 if self.icw[0] & 2 else 1) + (1 if self.icw[0] & 1 else 0)    # ICW1, 2, [3 if cascade], [4 if IC4]
            if len(self.icw) >= need:
                self.state = 0; self.icw_done.append(list(self.icw))
        else:
            self.imr = v

    def rd(self, a0):
        return self.imr if a0 else (self.isr if self.read_isr else self.irr)


class Sys(Machine):
    """Machine + PIC/PIT/DMA programming models + a full OUT log."""
    def __init__(self, *a, **k):
        self.m, self.s = PIC('master'), PIC('slave')
        self.log = []                                   # (port, value) for every OUT, in order
        self.pit_prog = {0: [], 1: [], 2: []}           # channel -> list of (mode, rw, count) as completed
        self._pit_state = {}
        self.dma = {c: dict(mask=0xF, mode=[None] * 4, cmd=None, clears=0, seen=[]) for c in ('m', 's')}
        self.page = {}
        super().__init__(*a, ram_kb=1024, **k)

    def _in(self, uc, port, size, ud):
        if port in (0x20, 0x21):
            return self.m.rd(port & 1)
        if port in (0xA0, 0xA1):
            return self.s.rd(port & 1)
        if port == 0x61:      # M13: port B reads back bits 0-3 as last written (AT 8255 / its successors); M13 RD1 reads 61h and ORs bits 2/3 in after checkpoint 03
            return next((v for p, v in reversed(self.log) if p == 0x61), 0) & 0x0F
        return super()._in(uc, port, size, ud)

    def _out(self, uc, port, size, val, ud):
        val &= 255
        self.log.append((port, val))
        if port in (0x20, 0x21):
            self.m.wr(port & 1, val)
        elif port in (0xA0, 0xA1):
            self.s.wr(port & 1, val)
        elif port == 0x43:
            ch = val >> 6
            if ch < 3:
                self._pit_state[ch] = dict(ctl=val, got=[], need=(2 if (val >> 4) & 3 == 3 else 1))
        elif port in (0x40, 0x41, 0x42):
            st = self._pit_state.get(port - 0x40)
            if st:
                st['got'].append(val)
                if len(st['got']) >= st['need']:
                    cnt = st['got'][0] | (st['got'][1] << 8 if st['need'] == 2 else 0)
                    self.pit_prog[port - 0x40].append(((st['ctl'] >> 1) & 7, (st['ctl'] >> 4) & 3, cnt))
                    del self._pit_state[port - 0x40]
        elif port in (0x0D, 0xDA):
            d = self.dma['m' if port == 0x0D else 's']
            d['mask'], d['mode'], d['cmd'] = 0xF, [None] * 4, None; d['clears'] += 1
        elif port in (0x08, 0xD0):
            self.dma['m' if port == 0x08 else 's']['cmd'] = val
        elif port in (0x0B, 0xD6):
            self.dma['m' if port == 0x0B else 's']['mode'][val & 3] = val
        elif port in (0x0A, 0xD4):
            d = self.dma['m' if port == 0x0A else 's']
            d['mask'] = (d['mask'] | 1 << (val & 3)) if val & 4 else d['mask'] & ~(1 << (val & 3))
        elif port in (0x0F, 0xDE):
            d = self.dma['m' if port == 0x0F else 's']
            d['mask'] = val & 0xF; d['seen'].append(val & 0xF)
        elif 0x80 <= port <= 0x8F and port != 0x80:
            self.page[port] = val
        super()._out(uc, port, size, val, ud)


def run_board(board, defs):
    img, syms = build(defs, board=board)
    m = Sys(img, syms, cmos_default())
    cs, ip = m.boot(0xF0000 + syms['post_setup_hook'])
    res = []
    def check(name, ok, msg=''):
        res.append((name, bool(ok), msg))

    # ---------------------------------------------------------------- G11: PIC
    for pic, base, icw3 in ((m.m, 0x08, 0x04), (m.s, 0x70, 0x02)):
        seq = pic.icw_done[-1] if pic.icw_done else []
        check(f'G11-pic-icw1 {pic.name}', len(seq) == 4 and seq[0] == 0x11, f'ICW1..4={[hex(x) for x in seq]} (11h = edge, cascade, ICW4 needed)')
        check(f'G11-pic-base {pic.name}', len(seq) > 1 and seq[1] == base, f'ICW2={hx(seq[1] if len(seq) > 1 else None)} want {base:#x}')
        check(f'G11-pic-cascade {pic.name}', len(seq) > 2 and seq[2] == icw3, f'ICW3={hx(seq[2] if len(seq) > 2 else None)} want {icw3:#x} ({"IRQ2 has the slave" if pic is m.m else "slave id 2"})')
        check(f'G11-pic-icw4 {pic.name}', len(seq) == 4 and seq[3] & 1 == 1 and seq[3] & 0x0E == 0, f'ICW4={hx(seq[3] if len(seq) == 4 else None)} (bit0 8086 mode, normal EOI, non-buffered, not special fully nested)')
    check('G11-pic-count', len(m.m.icw_done) >= 1 and len(m.s.icw_done) >= 1, f'master sequences={len(m.m.icw_done)} slave={len(m.s.icw_done)}')
    mi, si = m.m.imr, m.s.imr
    check('G11-pic-mask timer+keyboard open', mi & 3 == 0, f'master IMR={mi:#04x} slave IMR={si:#04x} at post_setup_hook')
    check('G11-pic-mask cascade open iff slave has a source', (mi & 4 == 0) or si == 0xFF, f'master IMR={mi:#04x} slave IMR={si:#04x} (a slave source needs IRQ2 open; a closed slave may keep IRQ2 closed)')
    check('G11-pic-mask no ISR left', m.m.isr == 0 and m.s.isr == 0, f'ISR m={m.m.isr:#x} s={m.s.isr:#x}')

    # ---------------------------------------------------------------- G11: PIT
    p0, p1, p2 = m.pit_prog[0], m.pit_prog[1], m.pit_prog[2]
    c0 = p0[-1] if p0 else None
    check('G11-pit-ch0 mode 3, lo/hi, divisor 65536 (0)', c0 == (3, 3, 0), f'last ch0 programming (mode, rw, count)={c0}')
    hz = 1193182 / (65536 if c0 and c0[2] == 0 else (c0[2] if c0 else 1))
    check('G11-pit-ch0 rate 18.2 Hz', c0 is not None and abs(hz - 18.2065) < 0.01, f'{hz:.4f} Hz from 1193182 Hz / divisor')
    c1 = p1[-1] if p1 else None
    check('G11-pit-ch1 refresh mode 2, count 18 (about 15 us)', c1 is not None and c1[0] == 2 and c1[2] == 18, f'last ch1 programming={c1}')
    last61 = [v for p, v in m.log if p == 0x61]
    check('G11-pit-ch2 speaker silent at end of POST (61h bits 0,1 clear)', not last61 or last61[-1] & 3 == 0, f'port 61h writes={[hex(x) for x in last61][-6:]}, ch2 programmings={len(p2)}')
    check('G11-pit-ch2 beeper programs mode 3 only', all(x[0] == 3 for x in p2), f'ch2 modes={[x[0] for x in p2]}')

    # ---------------------------------------------------------------- G11: DMA
    for key, name, first in (('m', 'master 8237 (ch0-3)', 0), ('s', 'slave 8237 (ch4-7)', 4)):
        d = m.dma[key]
        check(f'G11-dma-init {name}: master clear issued', d['clears'] >= 1, f"clears={d['clears']}")
        check(f'G11-dma-init {name}: command 00h', d['cmd'] == 0, f"cmd={d['cmd']}")
    d = m.dma['m']
    check('G11-dma-mode master ch0-3 = single mode, verify, increment (40h-43h)', d['mode'] == [0x40, 0x41, 0x42, 0x43], str([hex(x) if x is not None else None for x in d['mode']]))
    # 0.95: POST opens the four channels for its own work and closes them before the card ROMs run, so that a bus master's ROM can open its own (tests/test_scsi095.py DMA0, DMA3).
    # Up to 0.94 they were closed after this test's stopping point, so only the open state was seen here.
    check('G11-dma-mask master all four channels unmasked by POST, then closed before the card ROMs', d['seen'] == [0, 0xF] and d['mask'] == 0xF, f"mask register writes={[hex(x) for x in d['seen']]}, mask={d['mask']:#x}")
    d = m.dma['s']
    check('G11-dma-cascade slave channel 0 (= DMA channel 4) mode C0h cascade', d['mode'][0] == 0xC0, f"mode[0]={d['mode'][0]}")
    check('G11-dma-mask slave channel 4 (cascade) unmasked, 5-7 masked', d['mask'] == 0xE, f"mask={d['mask']:#x}")
    pages = {0x81, 0x82, 0x83, 0x87, 0x89, 0x8A, 0x8B, 0x8F}
    check('G11-dma-page registers 81-83, 87, 89-8B, 8F zeroed', set(m.page) >= pages and all(m.page[p] == 0 for p in pages), str({hex(k): v for k, v in sorted(m.page.items())}))

    # ---------------------------------------------------------------- G09
    uc = m.uc
    def raise_irq(vec, mis=0, sis=0, mimr=None, simr=None, ax=0x1234, bx=0x5678, ds=0x2222):
        """Set the PIC state the hardware would have, run the vector through POST's IVT, return the observation."""
        m.m.isr, m.s.isr, m.m.eoi, m.s.eoi, m.m.read_isr, m.s.read_isr = mis, sis, [], [], False, False
        m.m.imr, m.s.imr = (m.m.imr if mimr is None else mimr), (m.s.imr if simr is None else simr)
        uc.mem_write(0x46B, b'\x00')
        r = m.int(vec, ax=ax, bx=bx, cx=0x9ABC, dx=0xDEF0, ds=ds)
        return dict(r=r, flag=m.mem(0x46B, 1)[0], meoi=list(m.m.eoi), seoi=list(m.s.eoi), mi=m.m.isr, si=m.s.isr, mimr=m.m.imr, simr=m.s.imr,
                    ds=uc.reg_read(UC_X86_REG_DS), irr_sel=(m.m.read_isr, m.s.read_isr))
    def regs_ok(o, ds=0x2222):
        r = o['r']
        return (r['ax'], r['bx'], r['cx'], r['dx']) == (0x1234, 0x5678, 0x9ABC, 0xDEF0) and o['ds'] == ds

    o = raise_irq(0x0F, mis=0x02)                         # IRQ1 in service, spurious IRQ7
    check('G09-spur7 spurious IRQ7 with IRQ1 in service: no EOI, IRQ1 stays in service', o['meoi'] == [] and o['seoi'] == [] and o['mi'] == 0x02, f"master EOIs={o['meoi']} ISR={o['mi']:#x} (want none, 02h)")
    check('G09-spur7 spurious IRQ7: 40:6B = FFh, IMR untouched, registers kept', o['flag'] == 0xFF and o['mimr'] == m.m.imr and regs_ok(o), f"40:6B={o['flag']:#x}")
    o = raise_irq(0x0F, mis=0x00)                         # idle controller, spurious IRQ7
    check('G09-spur7 spurious IRQ7 with nothing in service: no EOI', o['meoi'] == [] and o['seoi'] == [], f"EOIs={o['meoi']}")
    o = raise_irq(0x0F, mis=0x80, mimr=0x00)               # genuine unclaimed IRQ7
    check('G09-gen7 genuine IRQ7: master EOI once (specific IRQ7), slave untouched, ISR clear, IRQ7 masked', o['meoi'] == [('spec', 7)] and o['seoi'] == [] and o['mi'] == 0 and o['mimr'] == 0x80, f"EOIs={o['meoi']}/{o['seoi']} IMR={o['mimr']:#x}")
    check('G09-gen7 genuine IRQ7: 40:6B = 80h, registers kept', o['flag'] == 0x80 and regs_ok(o), f"40:6B={o['flag']:#x}")
    o = raise_irq(0x0F, mis=0x82, mimr=0x00)               # genuine unclaimed IRQ7 taken while IRQ1 is still in service
    check('G09-gen7 genuine IRQ7 while IRQ1 in service: IRQ7 acknowledged (specific) and masked, IRQ1 stays in service', o['mi'] == 0x02 and o['meoi'] == [('spec', 7)] and o['mimr'] == 0x80 and o['flag'] == 0x80, f"ISR={o['mi']:#x} EOIs={o['meoi']} IMR={o['mimr']:#x} 40:6B={o['flag']:#x}")

    o = raise_irq(0x77, mis=0x04, sis=0x20)               # IRQ13 in service on the slave, spurious IRQ15 (cascade latched in the master)
    check('G09-spur15 spurious IRQ15: slave gets NO EOI, slave ISR untouched', o['seoi'] == [] and o['si'] == 0x20, f"slave EOIs={o['seoi']} slave ISR={o['si']:#x} (want none, 20h)")
    check('G09-spur15 spurious IRQ15: master gets exactly one specific EOI of IRQ2 (cascade)', o['meoi'] == [('spec', 2)] and o['mi'] == 0, f"master EOIs={o['meoi']} ISR={o['mi']:#x}")
    check('G09-spur15 spurious IRQ15: 40:6B = FFh, IMRs untouched, registers kept', o['flag'] == 0xFF and o['simr'] == m.s.imr and regs_ok(o), f"40:6B={o['flag']:#x}")
    o = raise_irq(0x77, mis=0x04, sis=0x80, simr=0x00)     # genuine unclaimed IRQ15
    order = [x for x in m.log[-5:] if x in ((0xA0, 0x67), (0x20, 0x62))]
    check('G09-gen15 genuine IRQ15: slave EOI then master EOI, both ISRs clear, IRQ15 masked on the slave', o['seoi'] == [('spec', 7)] and o['meoi'] == [('spec', 2)] and o['si'] == 0 and o['mi'] == 0 and o['simr'] == 0x80, f"EOIs s={o['seoi']} m={o['meoi']} slave IMR={o['simr']:#x}")
    check('G09-gen15 genuine IRQ15: order slave (A0h) then master (20h); 40:6B = 80h', [p for p, _ in order][-2:] == [0xA0, 0x20] and o['flag'] == 0x80 and regs_ok(o), f"order={[hex(p) for p, _ in order]} 40:6B={o['flag']:#x}")
    o = raise_irq(0x74, mis=0x04, sis=0x10, simr=0x00)     # genuine unclaimed IRQ12
    check('G09-gen12 genuine IRQ12 (INT 74h): slave+master EOI, slave bit 4 masked', o['seoi'] == [('nonspec',)] and o['meoi'] == [('spec', 2)] and o['si'] == 0 and o['simr'] == 0x10 and o['flag'] == 0x10, f"EOIs s={o['seoi']} m={o['meoi']} IMR={o['simr']:#x} flag={o['flag']:#x}")
    vec = lambda n: int.from_bytes(m.mem(n * 4, 2), 'little')
    ded = {syms['dummy_irq']} | {syms[k] for k in ('dummy_irq7', 'dummy_irq15') if k in syms}
    um = [n for n in range(8, 16) if vec(n) in ded and n not in (0x0A, 0x0F)]     # unclaimed master vectors at post_setup_hook (derived, not typed)
    us = [n for n in range(0x70, 0x78) if vec(n) in ded and n != 0x77]
    check('G09-pop there are unclaimed master and slave vectors to test (derived from the IVT; empty = refusal)', bool(um) and bool(us), f'master={[hex(n) for n in um]} slave={[hex(n) for n in us]}')
    if um:
        n = um[0]; bit = 1 << (n - 8)                      # this IRQ unclaimed, interrupting a lower-priority IRQ7 still in service
        o = raise_irq(n, mis=bit | 0x80, mimr=0x00)
        check('G09-nest unclaimed master IRQ while IRQ7 in service: only that IRQ EOIed and masked, IRQ7 stays in service', o['mi'] == 0x80 and o['mimr'] == bit and o['meoi'] == [('nonspec',)] and o['flag'] == bit, f"INT {n:02X}h ISR={o['mi']:#x} IMR={o['mimr']:#x} EOIs={o['meoi']} 40:6B={o['flag']:#x}")
        o = raise_irq(n, mis=0x00)                         # software INT, nothing in service
        check('G09-sw software INT %02Xh with nothing in service: no EOI at all, 40:6B = FFh' % n, o['meoi'] == [] and o['seoi'] == [] and o['flag'] == 0xFF, f"EOIs={o['meoi']}/{o['seoi']} flag={o['flag']:#x}")
    if us:
        n = us[0]; bit = 1 << (n - 0x70)
        o = raise_irq(n, mis=0x00)
        check('G09-sw software INT %02Xh with nothing in service: no EOI at all' % n, o['meoi'] == [] and o['seoi'] == [], f"EOIs={o['meoi']}/{o['seoi']}")
        o = raise_irq(n, mis=0x04, sis=bit | 0x80, simr=0x00)
        check('G09-nest unclaimed slave IRQ while IRQ15 in service: only that IRQ EOIed and masked, IRQ15 stays in service', o['si'] == 0x80 and o['simr'] == bit and o['seoi'] == [('nonspec',)], f"INT {n:02X}h slave ISR={o['si']:#x} IMR={o['simr']:#x} EOIs={o['seoi']}")
    o = raise_irq(0x0F, mis=0x80, mimr=0x00)
    check('G09-ocw3 the handler leaves both PICs reading IRR (OCW3 0Ah), as after reset', o['irr_sel'] == (False, False), f"read_isr selected m/s={o['irr_sel']}")
    # ---------------------------------------------------------------- D54: unclaimed-IRQ contract (record, mask THAT line, EOI; never IRQ2; spurious/software mask nothing)
    ok54 = len(um) >= 1 and len(us) >= 2
    check('D54-pop two unclaimed slave vectors and one master vector exist (derived from the IVT; fewer = refusal)', ok54, f'master={[hex(n) for n in um]} slave={[hex(n) for n in us]}')
    if ok54:
        n = um[0]; bit = 1 << (n - 8)
        o = raise_irq(n, mis=bit, mimr=0x00, simr=0x00)
        check('D54-gen-master genuine unclaimed master IRQ: exactly that line masked, slave IMR untouched, master EOI only', o['mimr'] == bit and o['simr'] == 0 and o['meoi'] == [('nonspec',)] and o['seoi'] == [], f"INT {n:02X}h IMR m={o['mimr']:#x} s={o['simr']:#x} EOIs m={o['meoi']} s={o['seoi']}")
        a, b = us[0], us[1]; ba, bb = 1 << (a - 0x70), 1 << (b - 0x70)
        c = next(i for i in range(8) if (1 << i) not in (ba, bb))
        o = raise_irq(a, mis=0x04, sis=ba, mimr=0x00, simr=0x00)
        check('D54-gen-slave genuine unclaimed slave IRQ: that slave line masked, IRQ2/cascade and every other master line NOT masked, EOI slave then master', o['simr'] == ba and o['mimr'] == 0 and o['seoi'] == [('nonspec',)] and o['meoi'] == [('spec', 2)], f"INT {a:02X}h IMR m={o['mimr']:#x} s={o['simr']:#x} EOIs s={o['seoi']} m={o['meoi']}")
        deliv = lambda line: not (m.m.imr & 4) and not (m.s.imr & (1 << line))
        d1 = deliv(c) and deliv(b - 0x70)
        o = raise_irq(b, mis=0x04, sis=bb)                  # keep the IMRs the first call left
        check('D54-slave-usable after one unclaimed slave IRQ another is still deliverable, and a second unclaimed one masks only itself', d1 and deliv(c) and o['simr'] == ba | bb and o['mimr'] == 0, f"unclaimed IRQ{a - 0x70 + 8} then IRQ{b - 0x70 + 8}: slave IMR={o['simr']:#x}, master IMR={o['mimr']:#x}, IRQ{c + 8} deliverable={deliv(c)}")
        o = raise_irq(0x0F, mis=0x02, mimr=0x00, simr=0x00)
        check('D54-spur7 spurious IRQ7: no mask on either PIC and no EOI', o['mimr'] == 0 and o['simr'] == 0 and o['meoi'] == [] and o['seoi'] == [], f"IMR m={o['mimr']:#x} s={o['simr']:#x} EOIs m={o['meoi']} s={o['seoi']}")
        o = raise_irq(0x77, mis=0x04, sis=0x20, mimr=0x00, simr=0x00)
        check('D54-spur15 spurious IRQ15: no slave EOI, master (cascade) EOI only, nothing masked', o['seoi'] == [] and o['meoi'] == [('spec', 2)] and o['mimr'] == 0 and o['simr'] == 0, f"IMR m={o['mimr']:#x} s={o['simr']:#x} EOIs m={o['meoi']} s={o['seoi']}")
        bad = []
        for v in (n, a, 0x0F, 0x77):
            o = raise_irq(v, mis=0x00, sis=0x00, mimr=0x00, simr=0x00)
            if o['mimr'] or o['simr'] or o['seoi'] or o['meoi']:
                bad.append((hex(v), o['mimr'], o['simr'], o['meoi'], o['seoi']))
        o = raise_irq(0x77, mis=0x04, sis=0x20, mimr=0x00, simr=0x00)
        check('D54-sw-nested characterisation: a software INT 77h inside another slave IRQ handler (master bit 2 set by that real interrupt) is taken for a spurious IRQ15: master IRQ2 EOI, nothing masked (documented residual edge case)', o['meoi'] == [('spec', 2)] and o['seoi'] == [] and o['mimr'] == 0 and o['simr'] == 0, f"EOIs m={o['meoi']} s={o['seoi']}")
        check('D54-sw software execution of the vector (no ISR bit) masks nothing and sends no EOI  (INT %02Xh, %02Xh, 0Fh, 77h)' % (n, a), not bad, f'violations={bad}')
    ours = [n for n in list(range(8, 16)) + list(range(0x70, 0x78)) if vec(n) in (syms['dummy_irq'], syms.get('dummy_irq7'), syms.get('dummy_irq15'))]
    check('G09-ivt vectors 08-0Fh and 70-77h still point at the unclaimed handlers (this task changes none other)', len(ours) >= 1, f'{len(ours)} of 16 slots still unclaimed at post_setup_hook; 0Fh->{vec(0x0F):#06x} 77h->{vec(0x77):#06x}')
    return res


def main():
    ok_all = True
    print('--- good builds, both boards')
    for b in BOARDS:
        res = run_board(b, ())
        for n, ok, msg in res:
            print('PASS' if ok else 'FAIL', f'[{b}]', n, '|', msg)
        ok_all &= all(ok for _, ok, _ in res)
    print('--- RED builds: each broken variant must fail the named guards (on both boards)')
    for defs, prefixes in REDS:
        for b in BOARDS:
            res = run_board(b, defs)
            miss = [p for p in prefixes if not any((not ok) and n.startswith(p) for n, ok, _ in res)]
            for n, ok, msg in res:
                if not ok:
                    print('  FAIL (expected in RED)', f'[{b}] {defs[0]}', n, '|', msg)
            print('PASS RED' if not miss else 'FAIL RED', f'[{b}]', defs[0], ('caught ' + ','.join(prefixes)) if not miss else 'NOT CAUGHT ' + ','.join(miss))
            ok_all &= not miss
    sys.exit(0 if ok_all else 1)


main()
