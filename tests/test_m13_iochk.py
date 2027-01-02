# SPDX-License-Identifier: MIT
"""M13 RD1 under Unicorn (evidence U): the port 61h parity / I/O channel check latches during POST.
Usage: python tests/test_m13_iochk.py      (builds pb686 and 86box-neat, then the RED build -DBUG_NO_P61_CLEAR on pb686; `PASS RED ...` = the old behaviour failed the named checks)

THE DEFECT (M12 quality gate, chunk 1 S2 / package RD1): POST reads RAM before writing it (.ram1, base sizing, ext_probe), the PB686 RAMBANK asserts IOCHK on such a read
(iron record in cmos.asm ext_probe), and before M13 nothing wrote port 61h bits 2/3 until nmi_enable at the very end of POST. The IOCHK latch (61h bit 6) therefore stayed
set and armed through both option-ROM scan phases, and an option ROM that wrote a plain CMOS index (port 70h bit 7 clear) unmasked NMI: POST halted with FBh, blaming a card.
THE FIX: right after checkpoint 03 POST writes 61h with bits 2 and 3 set (both checks off, both latches cleared) and keeps them so; nmi_enable re-arms IOCHK at the end (unchanged).

THE MODEL (tests/memmodel.B1M plus an NMI line): 61h bit 6 is a latch, set by a read of never-written extended RAM (B1M) or at power-on (`latch0`, the RAMBANK case), cleared
while 61h bit 3 is written 1; NMI is delivered when port 70h is written with bit 7 clear while the latch is set and 61h bit 3 is clear (corrected 2026-10-21: the model has only the IOCHK latch; nothing sets 61h bit 7 or reads bit 2, so the
parity path is not modelled; superseded text: "while (latch and 61h bit 3 clear) or (parity latch and bit 2 clear)"). The delivery is
made at the next instruction fetched in the test ROM window or the test program window (the only places that unmask NMI in these runs), through the real IVT entry 02h.
Not a real chipset: no timing, no parity bits, no real IOCHK source. Expectations are derived from the image's symbols and the model; none is typed.

checks (each on pb686 and 86box-neat) and the RED switch that must make it FAIL (pb686):
  I1 power-on IOCHK latch set (RAMBANK model) + a C800 ROM that writes port 70h = 0Fh: POST reaches INT 19h, no NMI taken, no FBh          BUG_NO_P61_CLEAR
  I2 the latch set by POST's own read-before-write of extended RAM (1280 KB, poisoned) + the same ROM: POST reaches INT 19h, no NMI         BUG_NO_P61_CLEAR
  I3 the first port 61h write of POST comes after checkpoint 03 and before checkpoint 04, has bits 2 and 3 set; every 61h write up to the
     last one keeps bits 2 and 3 set; the last one (nmi_enable) has bit 3 clear (IOCHK armed for the OS)                                    BUG_NO_P61_CLEAR,
                                                                                                                                          BUG_M18_HWCHK_LATE61 (D240)
  I4 control, the check can still fire: after POST a NEW IOCHK (latch set while armed) and a program writing port 70h = 0Dh: NMI taken,
     checkpoint FBh (the fix does not disable IOCHK for the OS)                                                       (no RED: it is the model's own control)
  I5 no option ROM, power-on latch set: POST reaches INT 19h with no NMI (old and new builds alike: the ROM is the trigger)                  (no RED)
"""
import sys, collections
sys.path.insert(0, 'tests')
from harness import *
from memmodel import B1M, cmos_b1

tally = collections.Counter()
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', msg)

def asm(src):
    import tempfile, pathlib, subprocess
    d = tempfile.mkdtemp()
    p = pathlib.Path(d) / 's.asm'; p.write_text('bits 16\ncpu 286\norg 0\n' + src)
    subprocess.run([NASM, '-f', 'bin', '-o', d + '/s.bin', str(p)], check=True)
    return (pathlib.Path(d) / 's.bin').read_bytes()

def rom(body, blocks=1):
    b = bytearray(asm('db 0x55, 0xAA, %d\n' % blocks + body).ljust(blocks * 512, b'\0'))
    b[-1] = 0; b[-1] = (-sum(b)) & 255
    return bytes(b)

CMOSROM = rom('''
        push ax
        mov al, 0x0F            ; a plain CMOS index, bit 7 clear: what many option ROMs do to read the shutdown byte / a CMOS field
        out 0x70, al
        jmp short $+2
        in al, 0x71
        mov al, 0x8F            ; and masks NMI again (a well-behaved ROM: the damage is done by the first write)
        out 0x70, al
        pop ax
        retf
''')
PROG = 0x5000
TRIGGER = asm('''
        mov al, 0x0D            ; after POST: an ordinary CMOS access with NMI on (what nmi_rest does)
        out 0x70, al
        nop
        nop
        hlt
''')

class NM(B1M):
    """B1M + an NMI line (see the module docstring)"""
    WINDOWS = ((0xC8000, 0xC8FFF), (PROG, PROG + 0xFFF))
    def __init__(self, img, syms, cmos, latch0=False, **k):
        super().__init__(img, syms, cmos, **k)
        self.latch = latch0
        self.nmi_pending, self.nmis = False, []
        for lo, hi in self.WINDOWS:
            self.uc.hook_add(UC_HOOK_CODE, self._deliver, None, lo, hi)
    def _out(self, uc, port, size, val, ud):
        super()._out(uc, port, size, val, ud)
        if port == 0x80 and (val & 255) == 0xFB:
            uc.emu_stop()                                  # the FBh halt: nothing after it matters (post_say beeps for ever)
        if port == 0x70 and not val & 0x80 and self.latch and not self.p61w & 8:
            self.nmi_pending = True                        # IOCHK latched and armed, NMI unmasked: the NMI line rises
    def _deliver(self, uc, addr, size, ud):
        if not self.nmi_pending: return
        self.nmi_pending = False
        cs = uc.reg_read(UC_X86_REG_CS); ip = (addr - (cs << 4)) & 0xFFFF
        self.nmis.append(addr)
        sp = (uc.reg_read(UC_X86_REG_SP) - 6) & 0xFFFF; ss = uc.reg_read(UC_X86_REG_SS)
        fl = uc.reg_read(UC_X86_REG_EFLAGS) & 0xFFFF
        uc.mem_write((ss << 4) + sp, ip.to_bytes(2, 'little') + cs.to_bytes(2, 'little') + fl.to_bytes(2, 'little'))
        uc.reg_write(UC_X86_REG_SP, sp)
        uc.reg_write(UC_X86_REG_EFLAGS, fl & ~0x300)
        off, seg = int.from_bytes(uc.mem_read(8, 2), 'little'), int.from_bytes(uc.mem_read(10, 2), 'little')
        uc.reg_write(UC_X86_REG_CS, seg)
        uc.reg_write(UC_X86_REG_EIP, off)

def post(img, syms, latch0=False, rom_c8=None, ram_kb=640):
    m = NM(img, syms, cmos_b1(False), latch0=latch0, ram_kb=ram_kb)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    m.add_card(0x3D4)
    if rom_c8 is not None: m.extra = [(0xC8000, rom_c8)]
    fin = 0xF0000 + syms['int19']
    cs, ip = m.boot(fin, max_insn=150_000_000, max_resets=40)
    m.reached = (cs << 4) + ip == fin
    return m

def p61_writes(m):
    """(index into the port-80h trace at the time of the write, value) for every port 61h write"""
    return m.p61log

def run_checks(img, syms, tag, with_controls=True):
    out = {}
    m = post(img, syms, latch0=True, rom_c8=CMOSROM)
    out['I1'] = m.reached and not m.nmis and 0xFB not in m.p80
    check(f'I1 [{tag}] power-on IOCHK latch set (the RAMBANK model) + a C800 ROM that writes port 70h = 0Fh: POST reaches INT 19h, no NMI taken, no FBh',
          out['I1'], f'reached={m.reached} NMIs at {[hex(a) for a in m.nmis]} last POST codes {[hex(x) for x in m.p80[-3:]]}')
    m = post(img, syms, latch0=False, rom_c8=CMOSROM, ram_kb=1280)
    reads = [a for a, nm, en in m.events]          # memmodel events are (addr, NMI masked, IOCHK enabled) since 2026-10-24
    out['I2'] = m.reached and not m.nmis and 0xFB not in m.p80 and len(reads) > 0
    check(f'I2 [{tag}] the latch set by POST\'s own read of never-written extended RAM (1280 KB, poisoned; {len(m.events)} such reads) + the same ROM: POST reaches INT 19h, no NMI taken',
          out['I2'], f'reached={m.reached} NMIs at {[hex(a) for a in m.nmis]} last POST codes {[hex(x) for x in m.p80[-3:]]}')
    m = post(img, syms, latch0=True)
    w = p61_writes(m)
    first = w[0] if w else None
    keep = all(v & 0x0C == 0x0C for i, v in w[:-1]) if w else False
    out['I3'] = bool(w) and first[0] == 3 and first[1] & 0x0C == 0x0C and keep and not w[-1][1] & 0x08 and m.reached
    check(f'I3 [{tag}] the first port 61h write of POST comes after checkpoint 03 and before 04 with bits 2 and 3 set; every later write up to the last keeps them; the last (nmi_enable) has bit 3 clear',
          out['I3'], f'61h writes (after n checkpoints, value): {[(i, hex(v)) for i, v in w]}')
    if with_controls:
        out['I5'] = m.reached and not m.nmis
        check(f'I5 [{tag}] no option ROM, power-on latch set: POST reaches INT 19h, no NMI (the ROM is the trigger)', out['I5'], f'reached={m.reached} NMIs={m.nmis}')
        m.latch = True; m.p80.clear()                     # a NEW I/O channel check after POST, with the check armed by nmi_enable
        m.uc.mem_write(PROG, TRIGGER)
        for r, v in ((UC_X86_REG_SS, 0x30), (UC_X86_REG_SP, 0x100), (UC_X86_REG_CS, 0), (UC_X86_REG_DS, 0), (UC_X86_REG_EFLAGS, 2)):
            m.uc.reg_write(r, v)
        try: m.uc.emu_start(PROG, PROG + len(TRIGGER) - 1, 0, 3_000_000)
        except UcError as e: print('ERR', e)
        out['I4'] = len(m.nmis) == 1 and m.nmis[0] >= PROG and m.p80 == [0xFB]
        check(f'I4 [{tag}] control: after POST a new IOCHK (latch set, check armed) and a program writing port 70h = 0Dh: NMI taken (through IVT 02h = nmi_int), checkpoint FBh (NMI-IO)',
              out['I4'], f'NMIs={[hex(a) for a in m.nmis]} p80={[hex(x) for x in m.p80]}')
    return out

if __name__ == '__main__':
    for board in ('pb686', '86box-neat'):
        img, syms = build((), board=board)
        run_checks(img, syms, board)
    good_fails = tally['FAIL']
    missed = []
    img, syms = build(('-DBUG_NO_P61_CLEAR',), board='pb686')
    f0 = tally['FAIL']
    r = run_checks(img, syms, 'RED BUG_NO_P61_CLEAR', with_controls=False)
    for n in ('I1', 'I2', 'I3'):
        c = not r[n]
        print('PASS RED' if c else 'FAIL RED', '-DBUG_NO_P61_CLEAR', ('caught by ' if c else 'NOT CAUGHT by ') + n)
        if not c: missed.append(n)
    img, syms = build(('-DBUG_M18_HWCHK_LATE61',), board='pb686')      # D240 item 3: a fixed 61h write after nmi_enable (0Ch: IOCHK off again for the OS)
    r = run_checks(img, syms, 'RED BUG_M18_HWCHK_LATE61', with_controls=False)
    c = not r['I3']
    print('PASS RED' if c else 'FAIL RED', '-DBUG_M18_HWCHK_LATE61', ('caught by ' if c else 'NOT CAUGHT by ') + 'I3')
    if not c: missed.append('I3 (LATE61)')
    print(f"RESULT good builds {good_fails} FAIL, {tally['PASS']} PASS lines in total (good + RED lines); REDs missed: {missed or 'none'}")
    sys.exit(1 if good_fails or missed else 0)
