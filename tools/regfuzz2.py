# SPDX-License-Identifier: MIT
"""D329 item 5 (AR-136, the owner 2026-11-18): the register fuzzer extended to the other BIOS interrupts.  Built on tools/regfuzz.py (D310 item 8): the same
Unicorn world (one POST to INT 19h, snapshotted), the same call model (a 32-bit seed per call, printed on every FAIL line) and the same universal invariants
(I-RET, I-STACK, I-EXEC, I-WRITE, I-KEEP, I-TF, I-CFAH, I-CONV).  Evidence label U (Unicorn; NOT 86Box, NOT iron).  regfuzz.py itself is unchanged, so its
seeds, its F-RF1 replay and its coverage table stay as they were.

    python tools/regfuzz2.py [--board pb686|86box-neat|ibm5170] [--seed N] [--iterations N] [--part ext|deep|both]
    python tools/regfuzz2.py --call 0xSEED [--part ...]      replay ONE call (the seed and part a FAIL line printed), verbose
    python tools/regfuzz2.py --coverage N [--seed S]         draw N calls of each part (nothing emulated) and print what is fuzzed and which checks apply

Two parts.
  ext   the vectors Atlas owns outside the D310 scope.  The population is DERIVED: the contract's `ivt` list (docs/matrix/contract.json: how vec_table or
        default) minus the D310 vectors, plus every IRQ vector (08h-0Fh, 70h-77h) the live IVT points at a dummy_irq entry (R03: POST fills IRQ0-7 and
        IRQ8-15 with dummy_irq).  Vectors that by their own contract row never return to the caller are NOT FUZZED, each printed with its reason; the data
        pointers (how explicit: 1Dh, 1Eh, 1Fh, 41h, 46h) are not code and are printed as such.
  deep  the D310 vectors again (INT 10h, 13h, 15h, 16h, 1Ah), now with checks of the documented OUTPUTS, which regfuzz.py does not make (its I-KEEP covers
        DS SI DI BP ES only, its I-CONV only the 'not implemented' answers).  Calls come from regfuzz.gen() (the same generator), drawn until the target
        function comes up, then nudged so the check has something to judge (BX=55AAh for INT 13h 41h, plain keys for INT 16h, valid BCD for INT 1Ah 03h/05h).

Checks and where each comes from (Atlas's own docs and the contract; published interface facts where named; never a vendor listing, D197):
  ext
  X-HWKEEP   a hardware interrupt handler (INT 02h, 08h, 09h, 0Ah, 0Eh, 70h, 71h, 75h and every dummy_irq vector) and the default hooks 1Bh, 1Ch, 4Ah (dummy_int,
             an IRET: contract ivt 'default') return AX BX CX DX SI DI BP DS ES and the flags word exactly as the interrupted code had them.  Source: an
             interrupt is asynchronous, the interrupted code saved nothing (the 8086 interrupt model); docs/M12-287-contract.md d3 states it for int75 ('all
             registers kept').
  X-TICK     INT 08h: the dword at 40:6C goes up by one; from 1800AFh it becomes 0 and 40:70 is set (docs/M12-ivt.md: 'the rollover at 1800B0h zeroes the
             count and sets 40:70'; contract R31).
  X-KEY      INT 09h, one make code of the typed US set-1 table below (accepted interface table C5 names it: 'the characters of the US keyboard layout in
             scan-code order, as set 1 defines it'), no shift state in 40:17: the word (scan << 8 | character) is stored at the buffer tail, tail + 2 (R08).
  X-SPUR     every dummy_irq vector entered with nothing in service on either 8259 (the model's reads ISR = 0): 40:6B = FFh and no EOI (docs/M12-pic.md,
             the table: 'a software INT with nothing in service: no EOI, FFh').  The table's 62h for INT 77h is for a spurious IRQ15, with IRQ2 in service
             on the master, which the model cannot present.
  X-EOI08    INT 08h ends the interrupt: an EOI (OCW2) reaches port 20h (contract R31: 'and ends the interrupt').
  X-287      INT 75h: the first OUT is F0h <- 00h, then an EOI to the slave (A0h) before one to the master (20h) (docs/M12-287-contract.md d3).
  X-IRQ9     INT 71h: an EOI reaches the slave (A0h) (docs/F1.md: 'IRQ9 (INT 71h): EOI to the slave, then INT 0Ah').
  X-PRTSC    INT 05h: entered with 50:00 = 00h, it comes back with 50:00 = 00h (ok) or FFh (error), never 01h (printing) (contract R08 note: '50:00 = 00h
             idle/ok, 01h printing, FFh error').  I-WRITE allows 50:00 for INT 05h only.
  X-CFAH40   INT 40h (the diskette service INT 13h hands DL < 80h to): the INT 13h status convention (I-CFAH, published), with the same value-in-AH exceptions.
  deep
  D-10KEEP   INT 10h AH=00h-0Fh and 13h: BX CX DX and AX come back unchanged except the documented outputs (03h: CX DX; 04h: AX BX CX DX; 08h: AX; 0Dh: AL;
             0Fh: AX BH).  Source: docs/C1.md, Functions: 'Registers: all preserved except the documented outputs (the 1984 AT rule)'.
  D-10UNS    INT 10h AH=00h with an unsupported mode (AL and 7Fh = 8 or above, or 7 on a colour adapter: 40:10 bits 5-4 not 11b): nothing written (no video
             memory byte and no BDA byte changes).  docs/C1.md: 'return with every register unchanged, nothing written'.
  D-1003     INT 10h AH=03h, BH 0-7: DX = the word at 40:50 + 2 BH and CX = 40:60 (published INT 10h interface; R37 maps those BDA fields).
  D-1005     INT 10h AH=05h: AL in the mode's range (docs/C1.md: 'modes 0/1: 0-7, 2/3: 0-3, others 0 only') makes 40:62 = AL; out of range leaves 40:62
             ('out of range ignored').
  D-100F     INT 10h AH=0Fh: AL = 40:49, AH = 40:4A, BH = 40:62 (published).
  D-1302     INT 13h AH=02h and 42h on the fixed disk, CF=0: the buffer holds the disk's bytes for the sectors asked (published).  The world's disk gets a
             per-sector pattern (tests/ata_model.AtaDev.pat) so a read that moved nothing is seen; the buffer is filled with C3h first.  CHS is mapped with the
             geometry Atlas's own INT 13h 08h reports at start-up (printed).
  D-1308     INT 13h AH=08h DL=80h, CF=0: DL = 40:75 (contract INT13-HD 08h: 'DL = drive count (HD + Zip)'; the world has no Zip).
  D-1315     INT 13h AH=15h DL=80h: AH = 03h, CF=0 (contract: 'type 3 and sector count').
  D-1341     INT 13h AH=41h DL=80h BX=55AAh: CF=0, BX = AA55h, AH = 21h, CX = 1 (contract: 'BX=AA55, version 21h, CX=1').
  D-1348     INT 13h AH=48h DL=80h, buffer size >= 1Ah, CF=0: the word at +18h = 512 (contract: '512-byte sectors') and the qword at +10h = the disk's
             sector count (published EDD result buffer).
  D-1588     INT 15h AH=88h: AX = CMOS 31h:30h (contract INT15 88h: 'CMOS 31h:30h, 0 if unset'), CF=0.
  D-15C0     INT 15h AH=C0h: CF=0, AH=0, ES:BX -> bytes +2 = FCh, +3 = 01h, +5 = 70h (contract: 'model FCh, submodel 01, features 70h').
  D-1587     INT 15h AH=87h, CF=0 and AH=0: the CX words at entry 3's base equal those at entry 2's (published block move); the destination is filled with
             5Ah first.  Overlapping or unmapped ranges are not judged.
  D-1600     INT 16h AH=00h/10h with a plain first key (scan 02h-35h, ASCII 20h-7Eh): AX = that word and 40:1A moves on by 2, wrapping 40:80-40:82 (published).
  D-1601     INT 16h AH=01h/11h with a plain first key: ZF=0, AX = that word, 40:1A unchanged (published).
  D-1602     INT 16h AH=02h: AL = 40:17 (published).
  D-1605     INT 16h AH=05h, buffer not full: AL = 00h and the word at the old tail = CX (published).
  D-1A00     INT 1Ah AH=00h: CX:DX = 40:6E:40:6C, AL = 40:70 as found, 40:70 = 0 after (published; contract R30 'tick count (midnight flag)').
  D-1A01     INT 1Ah AH=01h: 40:6E:40:6C = CX:DX and 40:70 = 0 after (published).
  D-1A02     INT 1Ah AH=02h, CF=0: CH, CL, DH = CMOS 04h, 02h, 00h (published; MC146818 register map).
  D-1A03     INT 1Ah AH=03h with valid BCD (hours < 24h, minutes and seconds < 60h), CF=0: CMOS 04h, 02h, 00h = CH, CL, DH after (published).
  D-1A04     INT 1Ah AH=04h, CF=0: CH, CL, DH, DL = CMOS 32h, 09h, 08h, 07h (published).
  D-1A05     INT 1Ah AH=05h with a valid BCD date, CF=0: CMOS 32h, 09h, 08h, 07h = CH, CL, DH, DL after (published).
Not covered (no model): EOI ordering that needs an in-service IRQ (the harness's 8259 reads ISR = 0); IRQ timing; anything waiting for an interrupt
(COULD-NOT-RUN (WAIT), as in regfuzz.py).

Output: FAIL lines as regfuzz.py's, with 'part' added; a RESULT line.  Exit 1 on any FAIL, 2 when nothing ran, else 0."""
import sys, re, json, time, random, argparse, pathlib, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
import regfuzz as R
from ata_model import AtaDev
from unicorn import UC_HOOK_INSN
from unicorn.x86_const import UC_X86_INS_OUT

CF, ZF, IF = 0x1, 0x40, 0x200
FLAGMASK = 0x0FD5                    # CF PF AF ZF SF TF IF DF OF: the flags an IRET gives back
REGS9 = [k for k, _ in R.REGS]
# vectors whose contract row says they never come back to the caller: not fuzzed, printed with the reason
NOT_FUZZED = {0x00: 'contract ivt exc00: the divide-error handler prints the fault and halts (src/core/exc.asm, T1-1); it never returns',
              0x06: 'contract ivt exc06: the invalid-opcode handler prints the fault and halts (it returns only for the F000:FFF0 reset frame, D141)',
              0x18: 'contract R28: prints its message, waits for a key and runs the boot list again through INT 19h; never returns',
              0x19: 'contract R29: boots (jumps to 0000:7C00) or runs INT 18h; never returns'}
# accepted interface table C5 describes the set-1 US layout; these make codes and characters are typed here from that published layout, not read from the ROM
US_SET1 = dict(list(zip(range(0x02, 0x0C), b'1234567890')) + list(zip(range(0x10, 0x1A), b'qwertyuiop')) + list(zip(range(0x1E, 0x27), b'asdfghjkl')) +
               list(zip(range(0x2C, 0x33), b'zxcvbnm')) + [(0x39, 0x20)])
OUT10 = {0x03: ('cx', 'dx'), 0x04: ('ax', 'bx', 'cx', 'dx'), 0x08: ('ax',), 0x0D: ('al',), 0x0F: ('ax', 'bx')}    # C1.md: the documented outputs
DEEP = [(0x10, f) for f in (0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F, 0x13)] + \
       [(0x13, f) for f in (0x02, 0x08, 0x15, 0x41, 0x42, 0x48)] + [(0x15, f) for f in (0x87, 0x88, 0xC0)] + \
       [(0x16, f) for f in (0x00, 0x01, 0x02, 0x05, 0x10, 0x11)] + [(0x1A, f) for f in (0x00, 0x01, 0x02, 0x03, 0x04, 0x05)]
PAT_BUF, PAT_DST = 0xC3, 0x5A


def is_eoi(v):
    """an OCW2 end-of-interrupt: non-specific 20h, specific 60h-67h (OCW3 has bit 3 set, ICW1 bit 4)"""
    return v & 0x18 == 0 and v & 0xE0 in (0x20, 0x60)


def bcd(v):
    return (v >> 4) * 10 + (v & 15) if (v >> 4) < 10 and (v & 15) < 10 else None


class X:
    """the extended world: a regfuzz World and population plus the ext vectors, the OUT log, the patterned disk and the disk geometry"""
    def __init__(self, board, defs=(), budget=16_000_000):
        self.w, self.pop = R.make_world(board, defs, budget)
        if self.w is None:
            return
        w = self.w
        for v in range(256):
            w.vectors.setdefault(v, (w.rd(v * 4 + 2), w.rd(v * 4)))
        self.outs = None
        w.m.uc.hook_add(UC_HOOK_INSN, self._out, None, 1, 0, UC_X86_INS_OUT)
        dev = w.m.ide.dev[0]
        sig = bytes(dev.media[0x1FE:0x200])
        for s in range(dev.sectors):
            dev.media[s * 512:(s + 1) * 512] = AtaDev.pat(s)
        dev.media[0x1FE:0x200] = sig
        w.snap()
        self.sectors = dev.sectors
        o = R.run_call(w, R.explicit(self.pop, 0x13, {'ax': 0x0800, 'dx': 0x0080}))
        self.geom = None
        if not o['fl'] & CF:
            cyl = (o['cx'] >> 8) | ((o['cx'] & 0xC0) << 2)
            self.geom = (cyl + 1, (o['dx'] >> 8) + 1, o['cx'] & 0x3F)
        d = json.loads(R.CONTRACT.read_text(encoding='utf-8'))
        self.ivt = {int(e['vec'][:2], 16): e for e in d.get('ivt', ())}
        self.ext, self.data, self.nf = [], [], []
        dummy = [v for v in list(range(0x08, 0x10)) + list(range(0x70, 0x78)) if (w.inv.get(w.vectors[v][1]) or '').startswith('dummy_irq')
                 and w.vectors[v][0] == 0xF000]
        for v in sorted(set(self.ivt) | set(dummy)):
            e = self.ivt.get(v)
            if v in R.SCOPE:
                continue
            if e and e['how'] == 'explicit':
                self.data.append('%02Xh: %s' % (v, e['owner'][:90]))
                continue
            if v in NOT_FUZZED:
                self.nf.append((v, NOT_FUZZED[v]))
                continue
            self.ext.append(v)
        self.dummy = set(dummy)
        self.hw = {0x02, 0x08, 0x09, 0x0A, 0x0E, 0x70, 0x71, 0x75, 0x1B, 0x1C, 0x4A} | self.dummy
        self.flop = sorted({f['n'] for h in self.pop.heads if h['id'] == 'INT13-FLOP' for f in h['fns']})

    def _out(self, uc, port, size, val, ud):
        if self.outs is not None:
            self.outs.append((port & 0xFFFF, val & 0xFF))


# ------------------------------------------------------------------------------------------------------------------------------- generators
def gen_ext(rng, x):
    w = x.w
    vec = rng.choice(x.ext)
    regs = {k: R.r16(rng) for k in REGS9}
    fn = None
    setup, allow, scan = [], [], []
    if vec == 0x40:
        fn = rng.choice(x.flop) if rng.random() < 0.75 and x.flop else rng.getrandbits(8)
        regs['ax'] = fn << 8 | R.r8(rng)
        regs['dx'] = (regs['dx'] & 0xFF00) | rng.choice((0, 1, 2, 3, 0x7F, 0x80, rng.getrandbits(8)))
        if fn in (0x02, 0x0A):
            n = regs['ax'] & 0xFF
            regs['es'], regs['bx'] = R.far_in(rng, max(1, n) * 512)
            allow.append((R.lin(regs['es'], regs['bx']), R.lin(regs['es'], regs['bx']) + max(1, n) * 512, 'ES:BX buffer, AL sectors'))
    elif vec == 0x08:
        t = rng.choice((0, 1, 0xFFFF, 0x10000, 0x1800AE, 0x1800AF, 0x1800AF, rng.randrange(0, 0x1800B0)))
        setup.append((0x46C, t.to_bytes(4, 'little') + b'\x00'))
        setup.append((0x440, bytes([rng.choice((0, 1, 2, 0x25, 0xFF))])))
    elif vec == 0x09:
        k = rng.random()
        scan = [rng.choice(sorted(US_SET1)) if k < 0.5 else rng.getrandbits(8) if k < 0.8 else rng.choice((0x1D, 0x2A, 0x36, 0x38, 0x3A, 0x45, 0x46,
                                                                                                        0x9D, 0xAA, 0xB6, 0xB8, 0xE0, 0xE1, 0xFA, 0xFE, 0xFF, 0x00))]
    elif vec == 0x05:
        setup.append((0x500, bytes([rng.choice((0, 0, 0, 1, 0xFF))])))
        allow.append((0x500, 0x501, '50:00 print-screen status (INT 05h)'))
    sp0 = rng.choice((0x0400, 0x0800, 0x1000, 0x7FFA, 0xFFF0, 0xFFFA, rng.randrange(0x400, 0xFFF8) & ~1))
    ss = rng.randrange(R.STACK_RANGE[0] >> 4, (R.STACK_RANGE[1] - sp0 - 6) >> 4)
    hwlike = vec in x.hw
    flags = 0x0002 | (CF if rng.random() < 0.5 else 0) | (IF if (rng.random() < (0.9 if hwlike else 0.5)) else 0) | \
        (0x400 if rng.random() < 0.2 else 0) | (ZF if rng.random() < 0.5 else 0) | (0x80 if rng.random() < 0.3 else 0) | (0x800 if rng.random() < 0.2 else 0)
    allow += [(0x400, 0x500, 'BDA'), (w.priv[0], w.priv[1], 'Atlas private block (40:13 KB)'), (ss << 4, (ss << 4) + sp0 + 6, 'caller stack')]
    return {'part': 'ext', 'vec': vec, 'fn': fn, 'regs': regs, 'flags': flags, 'ss': ss, 'sp': sp0, 'setup': setup, 'allow': allow, 'scan': scan}


def plain_key(rng):
    return (rng.randrange(0x02, 0x36) << 8) | rng.randrange(0x20, 0x7F)


def gen_deep(rng, x):
    pop = x.pop
    tv, tf = rng.choice(DEEP)
    for _ in range(200000):
        try:
            c = R.gen(rng, pop)
        except OverflowError:       # regfuzz.far_in() can return an offset above FFFFh (off + up to 15 after the segment is rounded down): the
            continue                # packet poke then fails in gen(); measured 2026-11-18 by --coverage 2000 --seed 0.  A generator defect, not a BIOS one
        # a DS:SI structure that runs past offset FFFFh is poked LINEARLY by regfuzz.gen(), but the CPU wraps the offset inside the segment, so the
        # BIOS reads other bytes than the fuzzer wrote (measured 2026-11-18, call 0x3B6005F9 of the first run: a harness artifact, not a BIOS finding)
        wrap = c['vec'] == 0x13 and c['fn'] in (0x42, 0x43, 0x44, 0x47, 0x48, 0x4B) and c['regs']['si'] + 0x42 > 0x10000
        if c['vec'] == tv and c['fn'] == tf and not wrap:
            break
    else:
        raise RuntimeError('gen() did not draw INT %02Xh AH=%02Xh' % (tv, tf))
    c['part'], c['scan'] = 'deep', []
    r = c['regs']
    if tv == 0x13 and rng.random() < 0.8:
        r['dx'] = (r['dx'] & 0xFF00) | 0x80
    if (tv, tf) == (0x13, 0x41) and rng.random() < 0.7:
        r['bx'] = 0x55AA
    if (tv, tf) == (0x10, 0x03) and rng.random() < 0.7:
        r['bx'] = (r['bx'] & 0xFF) | (rng.randrange(0, 8) << 8)
    if (tv, tf) == (0x10, 0x05) and rng.random() < 0.6:
        r['ax'] = 0x0500 | rng.randrange(0, 9)
    if (tv, tf) == (0x1A, 0x03) and rng.random() < 0.7:
        b = lambda n: (n // 10) << 4 | n % 10
        r['cx'] = b(rng.randrange(24)) << 8 | b(rng.randrange(60)); r['dx'] = b(rng.randrange(60)) << 8 | rng.choice((0, 1))
    if (tv, tf) == (0x1A, 0x05) and rng.random() < 0.7:
        b = lambda n: (n // 10) << 4 | n % 10
        r['cx'] = b(rng.choice((19, 20))) << 8 | b(rng.randrange(100)); r['dx'] = b(rng.randrange(1, 13)) << 8 | b(rng.randrange(1, 29))
    if tv == 0x16 and tf in (0x00, 0x01, 0x10, 0x11) and rng.random() < 0.7:
        head = x.w.rd(0x41A)
        for i, (a, d) in enumerate(c['setup']):
            if a == 0x400 + head:
                c['setup'][i] = (a, b''.join(plain_key(rng).to_bytes(2, 'little') for _ in range(len(d) // 2)))
    pre = []
    for lo, hi, why in c['allow']:
        if why in ('ES:BX buffer, AL sectors', 'packet buffer, packet count sectors'):
            pre.append((lo, bytes([PAT_BUF]) * min(hi - lo, 0x10000)))
        if why == 'entry 3 destination, CX words' and hi <= 0xA0000:
            pre.append((lo, bytes([PAT_DST]) * (hi - lo)))
    c['setup'] = pre + c['setup']
    return c


def gen(rng, x, part):
    if part == 'both':
        part = rng.choice(('ext', 'deep'))
    return gen_ext(rng, x) if part == 'ext' else gen_deep(rng, x)


# ------------------------------------------------------------------------------------------------------------------------------- running and judging
def run(x, call):
    w = x.w
    w.restore()
    w.m.scan_q = list(call.get('scan', ()))
    x.outs = []
    pre = {'bda': bytes(w.m.mem(0x400, 0x100)), 'cmos': list(w.m.cmos)}
    for a, d in call['setup']:                         # what the call will find (the setup pokes land before the call starts)
        if 0x400 <= a < 0x500:
            b = bytearray(pre['bda']); b[a - 0x400:a - 0x400 + len(d)] = d[:0x500 - a]; pre['bda'] = bytes(b)
    pre['vid'] = None
    if call['vec'] == 0x10:
        for a, d in call['setup']:
            w.poke(a, d)
        pre['vid'] = bytes(w.m.mem(0xA0000, 0x20000))
        call = dict(call, setup=[])
    o = R.run_call(w, call, keep=True)
    o['outs'], x.outs = x.outs, None
    o['pre'] = pre
    o['cmos_after'] = list(w.m.cmos)
    o['p500'] = w.m.mem(0x500, 1)[0]
    if call['vec'] == 0x10:
        o['vid'] = bytes(w.m.mem(0xA0000, 0x20000))
    return o


def returned(x, o):
    return o['pc'] == 0xF0000 + x.w.stub and o['cs'] == 0xF000 and not o['err'] and not o['bad_x'] and not o['trip']


def check(x, call, o):
    """-> [(check id, detail)]: regfuzz's universal invariants, then this part's own checks"""
    w, vec, fn, r = x.w, call['vec'], call['fn'], call['regs']
    bad = R.check(x.pop, call, o)
    if vec == 0x40 and fn == 0x08:
        bad = [b for b in bad if not (b[0] == 'I-KEEP' and set(re.findall(r'\b([A-Z]{2}) ', b[1])) <= {'ES', 'DI'})]
    if bad and bad[-1][0] == 'WAIT' or not returned(x, o):
        return bad
    ah, al, cf = o['ax'] >> 8, o['ax'] & 0xFF, o['fl'] & CF
    bda0, bda1 = o['pre']['bda'], o['bda']
    rd0 = lambda a, n=2: int.from_bytes(bda0[a - 0x400:a - 0x400 + n], 'little')
    rd1 = lambda a, n=2: int.from_bytes(bda1[a - 0x400:a - 0x400 + n], 'little')
    mem = lambda a, n: bytes(w.m.mem(a, n))
    add = lambda cid, msg: bad.append((cid, msg))
    if call['part'] == 'ext':
        if vec in x.hw:
            ch = ['%s %04X->%04X' % (k.upper(), r[k], o[k]) for k in REGS9 if o[k] != r[k]]
            if (o['fl'] ^ call['flags']) & FLAGMASK:
                ch.append('FLAGS %04X->%04X' % (call['flags'] & FLAGMASK, o['fl'] & FLAGMASK))
            if ch:
                add('X-HWKEEP', ', '.join(ch))
        if vec == 0x08:
            t0, t1 = rd0(0x46C, 4), rd1(0x46C, 4)
            want = 0 if t0 + 1 >= 0x1800B0 else t0 + 1
            if t1 != want:
                add('X-TICK', '40:6C %06Xh -> %06Xh, want %06Xh' % (t0, t1, want))
            if want == 0 and not bda1[0x70]:
                add('X-TICK', '40:6C rolled over from %06Xh but 40:70 = 00h' % t0)
            if not any(p == 0x20 and is_eoi(v) for p, v in o['outs']):
                add('X-EOI08', 'no EOI to port 20h; OUTs %s' % o['outs'][:8])
        if vec == 0x09 and call['scan'] and call['scan'][0] in US_SET1 and not bda0[0x17] & 0x4F and not bda0[0x96] & 0x03:
            s = call['scan'][0]
            st, en, tl = rd0(0x480), rd0(0x482), rd0(0x41A + 2)
            nt = tl + 2 if tl + 2 < en else st
            if nt != rd0(0x41A):
                want = s << 8 | US_SET1[s]
                got = int.from_bytes(bda1[tl:tl + 2], 'little') if tl < 0x100 else None
                if got != want or rd1(0x41C) != nt:
                    add('X-KEY', 'scan %02Xh: word at 40:%02X = %s, want %04Xh; tail %02Xh -> %02Xh, want %02Xh' % (
                        s, tl, '%04Xh' % got if got is not None else '?', want, tl, rd1(0x41C), nt))
        if vec in x.dummy:
            if bda1[0x6B] != 0xFF:
                add('X-SPUR', '40:6B = %02Xh, want FFh (nothing in service)' % bda1[0x6B])
            eois = [(p, v) for p, v in o['outs'] if p in (0x20, 0xA0) and is_eoi(v)]
            want = []          # the model's 8259s read ISR = 0 on both: 'a software INT with nothing in service: no EOI' (the 62h of INT 77h is for a
            if eois != want:   # spurious IRQ15, which needs IRQ2 in service on the master; the first run expected it here, the check was wrong, 2026-11-18)
                add('X-SPUR', 'EOIs %s, want %s' % (['%02Xh<-%02Xh' % e for e in eois] or 'none', ['%02Xh<-%02Xh' % e for e in want] or 'none'))
        if vec == 0x75:
            outs = o['outs']
            ia = next((i for i, (p, v) in enumerate(outs) if p == 0xA0 and is_eoi(v)), None)
            im = next((i for i, (p, v) in enumerate(outs) if p == 0x20 and is_eoi(v)), None)
            if not outs or outs[0] != (0xF0, 0) or ia is None or im is None or im < ia:
                add('X-287', 'OUTs %s: want F0h<-00h first, then an EOI to A0h before one to 20h' % ['%02Xh<-%02Xh' % e for e in outs[:8]])
        if vec == 0x71 and not any(p == 0xA0 and is_eoi(v) for p, v in o['outs']):
            add('X-IRQ9', 'no EOI to the slave (A0h); OUTs %s' % ['%02Xh<-%02Xh' % e for e in o['outs'][:8]])
        if vec == 0x05 and bda0 is not None:
            p0 = next((d[0] for a, d in call['setup'] if a == 0x500), None)
            if p0 == 0 and o['p500'] not in (0x00, 0xFF):
                add('X-PRTSC', '50:00 = %02Xh on return (entered 00h), want 00h or FFh' % o['p500'])
        if vec == 0x40 and fn not in R.CFAH_VALUE:
            if cf and ah == 0:
                add('X-CFAH40', 'CF=1 with AH=00h')
            if not cf and ah != 0:
                add('X-CFAH40', 'CF=0 with AH=%02Xh' % ah)
        return bad
    # deep
    if vec == 0x10 and fn in [f for v, f in DEEP if v == 0x10]:
        outs = OUT10.get(fn, ())
        ch = []
        for k in ('ax', 'bx', 'cx', 'dx'):
            if k in outs:
                continue
            if k == 'ax' and 'al' in outs:
                if ah != r['ax'] >> 8:
                    ch.append('AH %02X->%02X' % (r['ax'] >> 8, ah))
                continue
            if o[k] != r[k]:
                ch.append('%s %04X->%04X' % (k.upper(), r[k], o[k]))
        if fn == 0x0F and o['bx'] & 0xFF != r['bx'] & 0xFF:
            ch.append('BL %02X->%02X' % (r['bx'] & 0xFF, o['bx'] & 0xFF))
        if ch:
            add('D-10KEEP', 'AH=%02Xh: %s (documented outputs: %s)' % (fn, ', '.join(ch), ' '.join(outs).upper() or 'none'))
        if fn == 0x00:
            mode = r['ax'] & 0x7F
            if mode >= 8 or (mode == 7 and (rd0(0x410) >> 4) & 3 != 3):
                nv = sum(1 for i in range(0x20000) if o['pre']['vid'][i] != o['vid'][i]) if o['pre']['vid'] else 0
                nb = [0x400 + i for i in range(0x100) if bda0[i] != bda1[i]]
                if nv or nb:
                    add('D-10UNS', 'mode %02Xh (unsupported): %d video byte(s) and BDA %s changed' % (r['ax'] & 0xFF, nv, ' '.join('%X' % a for a in nb[:8]) or 'none'))
        if fn == 0x03 and r['bx'] >> 8 < 8:
            p = r['bx'] >> 8
            if o['dx'] != rd0(0x450 + 2 * p) or o['cx'] != rd0(0x460):
                add('D-1003', 'BH=%d: DX=%04X CX=%04X, want DX=%04X (40:%02X) CX=%04X (40:60)' % (p, o['dx'], o['cx'], rd0(0x450 + 2 * p), 0x50 + 2 * p, rd0(0x460)))
        if fn == 0x05:
            m = bda0[0x49]
            hi = 7 if m in (0, 1) else 3 if m in (2, 3) else 0
            want = al_in = r['ax'] & 0xFF
            want = al_in if al_in <= hi else bda0[0x62]
            if bda1[0x62] != want:
                add('D-1005', 'mode %d, AL=%02Xh (range 0-%d): 40:62 = %02Xh, want %02Xh' % (m, al_in, hi, bda1[0x62], want))
        if fn == 0x0F:
            if al != bda1[0x49] or ah != bda1[0x4A] or o['bx'] >> 8 != bda1[0x62]:
                add('D-100F', 'AL=%02X AH=%02X BH=%02X, want %02X %02X %02X (40:49 40:4A 40:62)' % (al, ah, o['bx'] >> 8, bda1[0x49], bda1[0x4A], bda1[0x62]))
    dl = r['dx'] & 0xFF
    if vec == 0x13 and dl == 0x80:
        if fn in (0x02, 0x42) and not cf:
            if fn == 0x02:
                n = r['ax'] & 0xFF
                c = (r['cx'] >> 8) | ((r['cx'] & 0xC0) << 2); s = r['cx'] & 0x3F; h = r['dx'] >> 8
                buf = R.lin(r['es'], r['bx'])
                lba = None if not x.geom or not s else (c * x.geom[1] + h) * x.geom[2] + s - 1
            else:
                pk = mem(R.lin(r['ds'], r['si']), 0x10)
                n = int.from_bytes(pk[2:4], 'little'); buf = R.lin(int.from_bytes(pk[6:8], 'little'), int.from_bytes(pk[4:6], 'little'))
                lba = int.from_bytes(pk[8:12], 'little')
                n = int.from_bytes(mem(R.lin(r['ds'], r['si']) + 2, 2), 'little')   # the count as returned (the published 42h writes back the sectors moved)
            if lba is not None and n and lba + n <= x.sectors and buf + n * 512 <= 0xA0000:
                want = b''.join(AtaDev.pat(sct) if sct else AtaDev.pat(0)[:0x1FE] + b'\x55\xAA' for sct in range(lba, lba + n))
                got = mem(buf, n * 512)
                if got != want:
                    first = next(i for i in range(len(want)) if got[i] != want[i])
                    add('D-1302', 'AH=%02Xh LBA %d count %d CF=0: buffer %05Xh differs from the disk at byte %d (%02X, want %02X)' % (
                        fn, lba, n, buf, first, got[first], want[first]))
        if fn == 0x08 and not cf and o['dx'] & 0xFF != bda1[0x75]:
            add('D-1308', 'DL=%02X, want 40:75 = %02X' % (o['dx'] & 0xFF, bda1[0x75]))
        if fn == 0x15 and (ah != 3 or cf):
            add('D-1315', 'AH=%02Xh CF=%d, want AH=03h CF=0' % (ah, cf))
        if fn == 0x41 and r['bx'] == 0x55AA and (cf or o['bx'] != 0xAA55 or ah != 0x21 or o['cx'] != 1):
            add('D-1341', 'CF=%d BX=%04X AH=%02X CX=%04X, want CF=0 BX=AA55 AH=21 CX=0001' % (cf, o['bx'], ah, o['cx']))
        if fn == 0x48 and not cf:
            b = R.lin(r['ds'], r['si'])
            sz = next((int.from_bytes(d[:2], 'little') for a, d in call['setup'] if a == b), 0)
            if sz >= 0x1A:
                res = mem(b, 0x1A)
                bps, tot = int.from_bytes(res[0x18:0x1A], 'little'), int.from_bytes(res[0x10:0x18], 'little')
                if bps != 512 or tot != x.sectors:
                    add('D-1348', 'size %04Xh: bytes/sector %d, total %d; want 512 and %d' % (sz, bps, tot, x.sectors))
    if vec == 0x15:
        if fn == 0x88:
            want = o['pre']['cmos'][0x31] << 8 | o['pre']['cmos'][0x30]
            if o['ax'] != want or cf:
                add('D-1588', 'AX=%04X CF=%d, want AX=%04X (CMOS 31h:30h) CF=0' % (o['ax'], cf, want))
        if fn == 0xC0:
            t = mem(R.lin(o['es'], o['bx']), 6)
            if cf or ah or t[2] != 0xFC or t[3] != 0x01 or t[5] != 0x70:
                add('D-15C0', 'CF=%d AH=%02X, ES:BX=%04X:%04X model %02X submodel %02X features %02X; want CF=0 AH=00 FC 01 70' % (
                    cf, ah, o['es'], o['bx'], t[2], t[3], t[5]))
        if fn == 0x87 and not cf and ah == 0:
            g = mem(R.lin(r['es'], r['si']), 0x30)
            src, dst = int.from_bytes(g[0x12:0x15], 'little'), int.from_bytes(g[0x1A:0x1D], 'little')
            n = min(r['cx'], 0x8000) * 2
            stk = (call['ss'] << 4, (call['ss'] << 4) + call['sp'] + 6)        # the caller's stack moves during the call: a range over it is not judged
            apart = lambda a, b, m: a + m <= b[0] or b[1] <= a           # (measured 2026-11-18, call 0x94BB461C: 6 bytes of the frame inside the source)
            if n and dst + n <= 0xA0000 and src + n <= 0xA0000 and (src + n <= dst or dst + n <= src) and apart(src, stk, n) and apart(dst, stk, n):
                if mem(dst, n) != mem(src, n):
                    add('D-1587', 'CX=%04Xh: %06Xh..+%d does not hold the bytes of %06Xh' % (r['cx'], dst, n, src))
    if vec == 0x16:
        head0, head1 = rd0(0x41A), rd1(0x41A)
        st, en = rd0(0x480), rd0(0x482)
        k0 = int.from_bytes(bda0[head0:head0 + 2], 'little') if head0 < 0x100 else None
        plain = head0 != rd0(0x41C) and k0 is not None and 0x02 <= k0 >> 8 <= 0x35 and 0x20 <= k0 & 0xFF <= 0x7E
        if fn in (0x00, 0x10) and plain:
            nh = head0 + 2 if head0 + 2 < en else st
            if o['ax'] != k0 or head1 != nh:
                add('D-1600', 'AX=%04X head %02X->%02X, want AX=%04X head %02X' % (o['ax'], head0, head1, k0, nh))
        if fn in (0x01, 0x11) and plain:
            if o['ax'] != k0 or o['fl'] & ZF or head1 != head0:
                add('D-1601', 'AX=%04X ZF=%d head %02X->%02X, want AX=%04X ZF=0 head unchanged' % (o['ax'], 1 if o['fl'] & ZF else 0, head0, head1, k0))
        if fn == 0x02 and al != bda1[0x17]:
            add('D-1602', 'AL=%02X, want 40:17 = %02X' % (al, bda1[0x17]))
        if fn == 0x05:
            tl = rd0(0x41C)
            nt = tl + 2 if tl + 2 < en else st
            if nt != head0:
                got = int.from_bytes(bda1[tl:tl + 2], 'little')
                if al != 0 or got != r['cx']:
                    add('D-1605', 'AL=%02X, word at 40:%02X = %04X; want AL=00 and %04X' % (al, tl, got, r['cx']))
    if vec == 0x1A:
        cm0, cm1 = o['pre']['cmos'], o['cmos_after']
        if fn == 0x00:
            if o['cx'] != rd0(0x46E) or o['dx'] != rd0(0x46C) or al != bda0[0x70] or bda1[0x70]:
                add('D-1A00', 'CX:DX=%04X:%04X AL=%02X 40:70 after %02X; want %04X:%04X AL=%02X 40:70 00' % (
                    o['cx'], o['dx'], al, bda1[0x70], rd0(0x46E), rd0(0x46C), bda0[0x70]))
        if fn == 0x01 and (rd1(0x46C) != r['dx'] or rd1(0x46E) != r['cx'] or bda1[0x70]):
            add('D-1A01', '40:6E:40:6C = %04X:%04X 40:70 = %02X, want %04X:%04X 00' % (rd1(0x46E), rd1(0x46C), bda1[0x70], r['cx'], r['dx']))
        if fn == 0x02 and not cf and (o['cx'] >> 8, o['cx'] & 0xFF, o['dx'] >> 8) != (cm1[4], cm1[2], cm1[0]):
            add('D-1A02', 'CH CL DH = %02X %02X %02X, want CMOS 04h 02h 00h = %02X %02X %02X' % (o['cx'] >> 8, o['cx'] & 0xFF, o['dx'] >> 8, cm1[4], cm1[2], cm1[0]))
        if fn == 0x04 and not cf and (o['cx'] >> 8, o['cx'] & 0xFF, o['dx'] >> 8, o['dx'] & 0xFF) != (cm1[0x32], cm1[9], cm1[8], cm1[7]):
            add('D-1A04', 'CH CL DH DL = %02X %02X %02X %02X, want CMOS 32h 09h 08h 07h = %02X %02X %02X %02X' % (
                o['cx'] >> 8, o['cx'] & 0xFF, o['dx'] >> 8, o['dx'] & 0xFF, cm1[0x32], cm1[9], cm1[8], cm1[7]))
        if fn == 0x03 and not cf:
            hh, mm, ss_ = bcd(r['cx'] >> 8), bcd(r['cx'] & 0xFF), bcd(r['dx'] >> 8)
            if None not in (hh, mm, ss_) and hh < 24 and mm < 60 and ss_ < 60 and (cm1[4], cm1[2], cm1[0]) != (r['cx'] >> 8, r['cx'] & 0xFF, r['dx'] >> 8):
                add('D-1A03', 'set %02X:%02X:%02X, CMOS 04h 02h 00h after = %02X %02X %02X' % (r['cx'] >> 8, r['cx'] & 0xFF, r['dx'] >> 8, cm1[4], cm1[2], cm1[0]))
        if fn == 0x05 and not cf:
            vals = [bcd(r['cx'] >> 8), bcd(r['cx'] & 0xFF), bcd(r['dx'] >> 8), bcd(r['dx'] & 0xFF)]
            if None not in vals and vals[0] in (19, 20) and 1 <= vals[2] <= 12 and 1 <= vals[3] <= 28 and \
                    (cm1[0x32], cm1[9], cm1[8], cm1[7]) != (r['cx'] >> 8, r['cx'] & 0xFF, r['dx'] >> 8, r['dx'] & 0xFF):
                add('D-1A05', 'set %04X-%02X-%02X, CMOS 32h 09h 08h 07h after = %02X %02X %02X %02X' % (
                    r['cx'], r['dx'] >> 8, r['dx'] & 0xFF, cm1[0x32], cm1[9], cm1[8], cm1[7]))
    return bad


def describe(call):
    s = R.describe(call)
    return s if call['vec'] != 0x09 or not call['scan'] else s + ' scan %02Xh' % call['scan'][0]


def fuzz(x, seed, n, part, out=print, only_vec=None, seeds=None):
    """-> (counts per check, calls run, findings [(call seed, call, obs, bad)], calls per function, the seeds run)"""
    rng = random.Random(seed)
    counts, findings, ran, done = collections.Counter(), [], collections.Counter(), []
    tries = 0
    while len(done) < n and tries < n * 400:
        tries += 1
        cs = seeds[len(done)] if seeds is not None else rng.getrandbits(32)
        call = gen(random.Random(cs), x, part)
        if seeds is None and only_vec is not None and call['vec'] != only_vec:
            continue
        o = run(x, call)
        bad = check(x, call, o)
        done.append(cs)
        ran[describe(call).split(' DL')[0].split(' scan')[0]] += 1
        for inv, _d in bad:
            counts[inv] += 1
        if bad and bad[-1][0] == 'WAIT':
            out('COULD-NOT-RUN WAIT %s | call=0x%08X part %s | %s' % (describe(call), cs, part, bad[-1][1]))
            bad = bad[:-1]
        if bad:
            findings.append((cs, call, o, bad))
            for inv, det in bad:
                out('FAIL %s %s | call=0x%08X --part %s (run seed %d, board %s%s) | in %s | out %s | %s' % (
                    inv, describe(call), cs, part, seed, x.w.board, ''.join(' ' + d for d in x.w.defs), R.fmt_regs(call['regs'], call['flags']),
                    R.fmt_regs(o, o['fl']), det))
    return counts, len(done), findings, ran, done


def coverage(x, n, seed):
    """per part and vector/function: calls drawn in n, and the checks that apply (measured by drawing, nothing emulated)"""
    lines = ['| Part | Vector | AH | Calls in %d | Checks beyond the universal invariants |' % n, '|---|---|---|---|---|']
    for part in ('ext', 'deep'):
        rng = random.Random(seed)
        st = collections.Counter()
        for _ in range(n):
            c = gen(random.Random(rng.getrandbits(32)), x, part)
            st[(c['vec'], c['fn'])] += 1
        for (v, f), k in sorted(st.items(), key=lambda kv: (kv[0][0], -1 if kv[0][1] is None else kv[0][1])):
            if part == 'ext':
                ch = (['X-HWKEEP'] if v in x.hw else []) + (['X-TICK', 'X-EOI08'] if v == 8 else []) + (['X-KEY'] if v == 9 else []) + \
                     (['X-SPUR'] if v in x.dummy else []) + (['X-287'] if v == 0x75 else []) + (['X-IRQ9'] if v == 0x71 else []) + \
                     (['X-PRTSC'] if v == 5 else []) + (['X-CFAH40'] if v == 0x40 and f not in R.CFAH_VALUE else [])
                fl = '-' if v != 0x40 else ('%02Xh' % f if f in x.flop else 'unlisted %02Xh' % f)
                if v == 0x40 and f not in x.flop:
                    continue
            else:
                ch = {0x10: ['D-10KEEP'] + (['D-10UNS'] if f == 0 else []) + (['D-1003'] if f == 3 else []) + (['D-1005'] if f == 5 else []) +
                      (['D-100F'] if f == 0x0F else [])}.get(v, []) + \
                     {(0x13, 2): ['D-1302'], (0x13, 0x42): ['D-1302'], (0x13, 8): ['D-1308'], (0x13, 0x15): ['D-1315'], (0x13, 0x41): ['D-1341'],
                      (0x13, 0x48): ['D-1348'], (0x15, 0x88): ['D-1588'], (0x15, 0xC0): ['D-15C0'], (0x15, 0x87): ['D-1587'],
                      (0x16, 0): ['D-1600'], (0x16, 0x10): ['D-1600'], (0x16, 1): ['D-1601'], (0x16, 0x11): ['D-1601'], (0x16, 2): ['D-1602'],
                      (0x16, 5): ['D-1605']}.get((v, f), []) + (['D-1A%02X' % f] if v == 0x1A else [])
                fl = '%02Xh' % f
            lines.append('| %s | %02Xh | %s | %d | %s |' % (part, v, fl, k, ' '.join(ch) or '-'))
        if part == 'ext':
            u = sum(k for (v, f), k in st.items() if v == 0x40 and f not in x.flop)
            lines.append('| ext | 40h | unlisted (any AH not in INT13-FLOP) | %d | - |' % u)
    for v, why in x.nf:
        lines.append('| ext | %02Xh | - | 0 | NOT FUZZED: %s |' % (v, why))
    for d in x.data:
        lines.append('| ext | %s | - | 0 | not code: a data pointer |' % d.split(':')[0])
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--board', default='pb686')
    ap.add_argument('--seed', type=int, default=None)
    ap.add_argument('--iterations', type=int, default=400)
    ap.add_argument('--part', choices=('ext', 'deep', 'both'), default='both')
    ap.add_argument('--budget', type=int, default=16_000_000)
    ap.add_argument('--call', default=None)
    ap.add_argument('--coverage', type=int, default=None, metavar='N')
    a, rest = ap.parse_known_args(argv)
    defs = tuple(d for d in rest if d.startswith('-D'))
    if [d for d in rest if not d.startswith('-D')]:
        ap.error('unknown arguments: %s' % ' '.join(rest))
    seed = a.seed if a.seed is not None else int(time.time() * 1000) & 0x7FFFFFFF
    x = X(a.board, defs, a.budget)
    if x.w is None:
        print('COULD-NOT-RUN regfuzz2 %s: POST did not reach INT 19h' % a.board)
        return 2
    print('INFO regfuzz2 board %s defs %s; ext vectors %s; dummy_irq %s; disk %d sectors, INT 13h 08h geometry %s' % (
        a.board, ' '.join(defs) or 'none', ' '.join('%02Xh' % v for v in x.ext), ' '.join('%02Xh' % v for v in sorted(x.dummy)), x.sectors, x.geom))
    for v, why in x.nf:
        print('NOT-FUZZED INT %02Xh: %s' % (v, why))
    for d in x.data:
        print('NOT-CODE', d)
    if not x.ext:
        print('COULD-NOT-RUN regfuzz2: empty ext population: a refusal, not a pass')
        return 2
    if a.coverage:
        for l in coverage(x, a.coverage, seed):
            print(l)
        return 0
    if a.call is not None:
        cs = int(a.call, 0)
        part = a.part if a.part != 'both' else 'ext'
        call = gen(random.Random(cs), x, part)
        o = run(x, call)
        bad = check(x, call, o)
        print('CALL 0x%08X part %s %s\n  in  %s SS:SP=%04X:%04X scan %s\n  out %s SS:SP=%04X:%04X at %04X:%04X\n  OUTs %s' % (
            cs, part, describe(call), R.fmt_regs(call['regs'], call['flags']), call['ss'], call['sp'], call['scan'], R.fmt_regs(o, o['fl']), o['ss'], o['sp'],
            o['cs'], o['ip'], ['%02Xh<-%02Xh' % e for e in o['outs'][:16]]))
        for inv, det in bad:
            print('COULD-NOT-RUN' if inv == 'WAIT' else 'FAIL', inv, det)
        real = [b for b in bad if b[0] != 'WAIT']
        print('RESULT call 0x%08X: %s' % (cs, 'PASS' if not real else '%d check(s) broken' % len(real)))
        return 1 if real else 2 if bad else 0
    parts = ('ext', 'deep') if a.part == 'both' else (a.part,)
    nfind = 0
    for part in parts:
        t1 = time.time()
        counts, n, findings, ran, _ = fuzz(x, seed, a.iterations, part)
        nfind += len(findings)
        print('INFO part %s calls per function: %s' % (part, ', '.join('%s x%d' % kv for kv in sorted(ran.items()))))
        print('RESULT regfuzz2 board %s part %s seed %d: %d call(s) in %.1fs, %d failing call(s), %s' % (
            a.board, part, seed, n, time.time() - t1, len(findings), ', '.join('%s %d' % kv for kv in sorted(counts.items())) or 'no check broken'))
    return 1 if nfind else 0


if __name__ == '__main__':
    sys.exit(main())
