# SPDX-License-Identifier: MIT
"""M9b under Unicorn: stale-shutdown guard (8042 system flag), A20 at HIMEM grade + INT 15h 2400-2403, 80287 + IRQ13/INT 75h, NMI
discipline and handler, INT 17h printer, equipment word. Usage: python tests/test_m9b.py [-DBUG_...]  (a RED build must FAIL the named checks)
M9B_BOARD=pb686 runs the PB686 image (A20 by read-modify-write). Logic only: the 8042 here is a MODEL (input buffer busy for 4 status reads after
every byte it accepts, bytes written while busy are DROPPED, which is what a missing handshake loses on a real controller); not a real 8042,
287, printer port or UART, and no timing."""
import sys, subprocess, tempfile, os, pathlib; sys.path.insert(0, 'tests')
from harness import *
from priv import P, PH
defs = tuple(a for a in sys.argv[1:] if a.startswith('-D'))
board = os.environ.get('M9B_BOARD', '86box-neat')
img, syms = build(defs, board=board)
end = 0xF0000 + syms['post_setup_hook']
fin = 0xF0000 + syms['int19']
tally = {'PASS': 0, 'FAIL': 0}
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', msg)

def asm(src, org=0x5000):
    d = tempfile.mkdtemp()
    p = pathlib.Path(d) / 's.asm'; p.write_text(f'bits 16\ncpu 286\norg {org:#x}\n' + src)
    subprocess.run([NASM, '-f', 'bin', '-o', d + '/s.bin', str(p)], check=True)
    return (pathlib.Path(d) / 's.bin').read_bytes()

NEAT = board == '86box-neat'
class M(Machine):
    BUSY = 4
    # M9c: model of the C&T NEAT on ports 22h/23h (stores every index; 6Fh bit 1 = 1 forces A20 low, 86Box's semantics: gate open if the 8042
    # key gate is open OR 6Fh bit 1 is clear). Reset value of 6Fh = 62h (bit 1 set, EMS-size bits 5 set) so a lost read-modify-write shows.
    @property
    def a20(self): return getattr(self, 'mode', '') != 'stuck_closed' and bool(self.key or (NEAT and not self.n6f[0x6F] & 2))
    @a20.setter
    def a20(self, v): self.key = bool(v)
    def __init__(self, *a, ram_kb=4096, sysflag=False, a20=False, mode='ok', lpt=(), lpt_stat=0xDF, com=(), **k):
        self.pw, self.p61, self.mode = [], 0, mode
        self.n6f, self.nidx, self.nrd, self.key = {i: 0 for i in range(256)}, 0, [], False
        self.n6f.update({0x61: 0x45, 0x62: 0x3C, 0x64: 0x20, 0x65: 0x0E, 0x6A: 0x80, 0x6B: 0x6B, 0x6C: 0x10, 0x6F: 0x62})      # power-on values as in tests/test_neat.py, except 6Fh
        self.nif = []
        self.imr = {0x21: 0xFF, 0xA1: 0xFF}
        self.busy, self.q, self.sysflag, self.expect, self.dropped, self.outport = 0, [], sysflag, None, 0, 0x01
        self.lpt, self.lpt_stat, self.lptlatch, self.com = lpt, lpt_stat, {}, {b: [0] * 8 for b in com}
        super().__init__(*a, ram_kb=ram_kb, **k)
        self.a20 = a20
        self.under = {}                           # what 100000h on really holds where a closed gate made it show low RAM
        self.uc.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, self._alias, None, 0x100000, 0x10FFEF)
    def _alias(self, uc, access, addr, size, value, ud):
        if not self.a20:
            if access != UC_MEM_WRITE:
                for i in range(addr, addr + size): self.under.setdefault(i, bytes(uc.mem_read(i, 1)))
                uc.mem_write(addr, bytes(uc.mem_read(addr - 0x100000, size)))
        elif self.under:                          # gate open again: a look through a closed gate changes nothing on a real board
            for i, v in self.under.items(): uc.mem_write(i, v)
            self.under = {}
    def kw(self, port, val):                      # 8042 write: accepted only when the input buffer is empty
        if self.mode == 'dead' or self.busy > 0:
            self.dropped += 1; return
        self.busy = self.BUSY
        if port == 0x64:
            self.expect = None
            if val == 0xFE: self.reset_req = True; self.uc.emu_stop()
            elif val == 0xAA: self.q = [0x55]
            elif val == 0xAB: self.q = [0x00]     # M15 KBR: the 8042 interface test answers 00h (interface good)
            elif val == 0xD0: self.q = [self.outport | (2 if self.a20 else 0)]
            elif val in (0xD1, 0x60): self.expect = val
        else:
            if self.expect == 0xD1:
                self.outport = val & ~2
                want = bool(val & 2)
                if self.mode == 'ok' or (self.mode == 'stuck_open' and want) or (self.mode == 'stuck_closed' and not want):
                    self.a20 = want
            elif self.expect == 0x60:
                self.sysflag = bool(val & 4)
            elif val == 0xFF: self.q += [0xFA, 0xAA]   # M15 KBR: a keyboard byte: reset is ACKed and passes its BAT; enable (F4h) is ACKed. Nothing else is answered, as before
            elif val == 0xF4: self.q += [0xFA]
            self.expect = None
    def _in(self, uc, port, size, ud):
        if port in (0x22, 0x23):
            self.nrd.append(port)
            return self.nidx if port == 0x22 else self.n6f[self.nidx]
        if port == 0x64:
            st = (1 if self.q else 0) | (4 if self.sysflag else 0)
            if self.mode == 'dead' or self.busy > 0:
                st |= 2; self.busy = max(0, self.busy - 1)
            return st
        if port == 0x60: return self.q.pop(0) if self.q else 0x55
        if port == 0x61: return self.p61 ^ self.rfbit()   # D245 item 1 (the owner's AR-63): the refresh toggle inside hw_chk's loop (harness rfbit), as test_f1/test_m9e (D243 item 2)
        if port in self.imr: return self.imr[port]
        if port == 0x71 and (self.cidx & 0x7F) == 0x0C:
            v = self.cmos[0x0C]; self.cmos[0x0C] = 0; return v
        for b in self.lpt:
            if b <= port <= b + 2: return (self.lptlatch.get(b, 0), self.lpt_stat, self.lptlatch.get(b + 2, 0))[port - b]
        for b, r in self.com.items():
            if b <= port < b + 8: return 0x60 if port - b == 5 else (0x01 if port - b == 2 else r[port - b])
        return super()._in(uc, port, size, ud)
    def _out(self, uc, port, size, val, ud):
        self.pw.append((port, val & 255))
        if port in (0x22, 0x23): self.nif.append(bool(uc.reg_read(UC_X86_REG_EFLAGS) & 0x200))
        if port == 0x22: self.nidx = val & 255
        if port == 0x23:
            self.n6f[self.nidx] = (val & 0xE6) if self.nidx == 0x6F else val & 255
        if port in (0x60, 0x64): return self.kw(port, val & 255)
        if port in self.imr: self.imr[port] = val & 255
        for b in self.lpt:
            if b <= port <= b + 2: self.lptlatch[port] = val & 255; self.lptlatch[b if port == b else b + 2] = val & 255
        for b, r in self.com.items():
            if b <= port < b + 8: r[port - b] = val & 255
        super()._out(uc, port, size, val, ud)
    def w(self, ports):
        ports = (ports,) if isinstance(ports, int) else ports
        return [v for p, v in self.pw if p in ports]

def mk(cmos=None, **kw):
    m = M(img, syms, cmos if cmos is not None else cmos_default(), **kw)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))       # the 1 s serial break-in window is M7's (tested there); skipped here: no timer in the model
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))   # (Setup-on-Del wait likewise; runs only if until is past it)
    return m
def post(until=fin, cmos=None, cards=(), **kw):
    m = mk(cmos, **kw)
    for c in cards: m.add_card(c)
    cs, ip = m.boot(until, max_insn=6_000_000)
    m.at = (cs << 4) + ip
    return m
def rd(m, a, n=2): return int.from_bytes(m.mem(a, n), 'little')
def wr(m, a, v, n=2): m.uc.mem_write(a, int(v).to_bytes(n, 'little'))
def R(m, r): return m.uc.reg_read(r)
def run(m, code, at=0x5000, max_insn=8_000_000, **regs):
    """Run a test program (ends with HLT at the end) in real mode on POST's IVT; follows CPU resets."""
    m.uc.mem_write(at, code)
    for r, v in (('ax', 0), ('bx', 0), ('cx', 0), ('dx', 0), ('si', 0), ('di', 0), ('bp', 0), ('es', 0), ('ds', 0)):
        m.uc.reg_write({'ax': UC_X86_REG_AX, 'bx': UC_X86_REG_BX, 'cx': UC_X86_REG_CX, 'dx': UC_X86_REG_DX, 'si': UC_X86_REG_SI, 'di': UC_X86_REG_DI, 'bp': UC_X86_REG_BP, 'es': UC_X86_REG_ES, 'ds': UC_X86_REG_DS}[r], regs.get(r, v))
    m.uc.reg_write(UC_X86_REG_SS, 0x30); m.uc.reg_write(UC_X86_REG_SP, 0x100)
    m.uc.reg_write(UC_X86_REG_CS, 0)
    m.uc.reg_write(UC_X86_REG_EFLAGS, 0x2)
    m.reset_req = False
    m.uc.emu_start(at, 0x5F00, 0, max_insn)

# ======================================================================= S: stale-shutdown guard (8042 system flag)
SENT = 0xA5
TRAP = 0x5000
def stale(code, sysflag, until, cmos_prep=None):
    c = cmos_default(); c[0x0F] = code
    m = mk(c, sysflag=sysflag)
    wr(m, 0x467, TRAP); wr(m, 0x469, 0)               # garbage resume vector
    m.uc.mem_write(TRAP, b'\xEB\xFE')                  # a jump through 40:67 would spin here
    m.uc.mem_write(0x4F0, bytes([SENT]) * 16)
    cs, ip = m.boot(until, max_insn=6_000_000)
    return m, (cs << 4) + ip
for code in (0x04, 0x05, 0x06, 0x09, 0x0A):
    m, at = stale(code, False, end)
    check(f'S1 power-on (system flag clear), stale CMOS 0Fh = {code:02X}h + garbage 40:67: ignored, normal POST reaches Setup hook, nothing executed at 40:67', at == end and m.cmos[0x0F] == 0 and m.cmos_writes[0] == (0x0F, 0), f'at={at:X} 0F={m.cmos[0x0F]:02X} first write={m.cmos_writes[:1]}')
m, at = stale(0x00, False, end)
check('S1b power-on with 0Fh = 00: the guard writes nothing to CMOS 0Fh (no needless write)', at == end and (0x0F, 0) not in m.cmos_writes[:1], f'{m.cmos_writes[:2]}')
for code, tgt in ((0x05, 0x5000), (0x0A, 0x5000), (0x06, 0x5000)):
    m, at = stale(code, True, TRAP)
    check(f'S2 warm reset (system flag set), CMOS 0Fh = {code:02X}h: resumes through 40:67 as in M9a', at == TRAP and m.cmos[0x0F] == 0, f'at={at:X}')
m = post(end)
check('S3 full cold POST on a power-on 8042 (flag clear): our own 8042 command byte sets the flag, and the ext-probe reset/resume (0Ah) still works', m.at == end and m.resets == 2 + 3 and m.sysflag and m.cmos[0x30] | m.cmos[0x31] << 8 == 3072, f'resets={m.resets} flag={m.sysflag} ext={m.cmos[0x30] | m.cmos[0x31] << 8}')
first64 = [p for p, v in m.pw if p in (0x64, 0x60)][:2]
check('S4 the guard only READS 64h before the dispatch: first 8042 access of the whole run is the self-test command AAh (written after the guard)', [(p, v) for p, v in m.pw if p in (0x64, 0x60)][:1] == [(0x64, 0xAA)], str([(p, hex(v)) for p, v in m.pw if p in (0x64, 0x60)][:3]))

# ======================================================================= A: A20
def a20_prog(n):
    return asm(f"""
        xor si, si                 ; first failing step
        mov cx, {n}
.l:     mov ax, 0x2401
        int 0x15
        jc .e1
        test ah, ah
        jnz .e1
        call wrap
        test al, al
        jnz .e2                    ; must NOT wrap
        mov ax, 0x2402
        int 0x15
        cmp ax, 1
        jne .e3
        mov ax, 0x2400
        int 0x15
        jc .e4
        test ah, ah
        jnz .e4
        call wrap
        test al, al
        jz .e5                     ; must wrap
        mov ax, 0x2402
        int 0x15
        test ax, ax
        jnz .e6
        loop .l
        jmp .done
.e1:    inc si
.e2:    inc si
.e3:    inc si
.e4:    inc si
.e5:    inc si
.e6:    inc si
.done:  mov [0x6002], si           ; si = 6 - n for failure step n... (0 = no failure)
        mov [0x6004], cx
        hlt
wrap:   push ds
        push es
        xor ax, ax
        mov ds, ax
        dec ax
        mov es, ax
        mov bx, [0x600]
        mov word [0x600], 0x1234
        cmp word [es:0x610], 0x1234
        jne .no
        mov word [0x600], 0xEDCB
        cmp word [es:0x610], 0xEDCB
        jne .no
        mov ax, 1
        jmp .r
.no:    xor ax, ax
.r:     mov [0x600], bx
        pop es
        pop ds
        ret
""")
m = post(a20=True)
check('A0 POST ends with the gate CLOSED (power-on state open), gate test result 0, 16 cycles run, nothing dropped', m.at == fin and not m.a20 and rd(m, PH('A20_RES'), 1) == 0 and m.dropped == 0, f'a20={m.a20} A6={rd(m, PH('A20_RES'), 1)} dropped={m.dropped}')
m = post(a20=False)
check('A0b same from a closed power-on state; keyboard controller idle (nothing left in the output buffer)', m.at == fin and not m.a20 and m.q == [], f'a20={m.a20} q={m.q}')
mm = post(a20=True)
n = 1000
run(mm, a20_prog(n))
check(f'A1 INT 15h 2401/2402/2400 x{n} with an independent wraparound test each way, 2402 each way, 8042 never written while busy, final gate state agrees with the model', rd(mm, 0x6002) == 0 and rd(mm, 0x6004) == 0 and mm.dropped == 0 and not mm.a20,
      f'failstep(0=none)={rd(mm, 0x6002)} loops_left={rd(mm, 0x6004)} dropped={mm.dropped} a20={mm.a20}')
mm = post()
r = mm.int(0x15, ax=0x2403, bx=0x1111, cx=0x2222, dx=0x3333)
check('A2 2403: AH=0, CF clear, BX = 0001 (8042 only, no port 92h on these boards); CX/DX preserved', r['ax'] == 0 and not r['fl'] & 1 and r['bx'] == 1 and r['cx'] == 0x2222 and r['dx'] == 0x3333, str({k: hex(v) for k, v in r.items()}))
r = mm.int(0x15, ax=0x2402, bx=0x1111, cx=0x2222, dx=0x3333)
check('A2b 2402 with the gate closed: AH=0, AL=0, CF clear, BX/CX/DX preserved', r['ax'] == 0 and not r['fl'] & 1 and (r['bx'], r['cx'], r['dx']) == (0x1111, 0x2222, 0x3333), str({k: hex(v) for k, v in r.items()}))
r = mm.int(0x15, ax=0x2401)
r2 = mm.int(0x15, ax=0x2402)
check('A2c 2401 then 2402: gate open (model agrees), AL=1', r['ax'] >> 8 == 0 and mm.a20 and r2['ax'] == 1, f"a20={mm.a20} ax={r2['ax']:04X}")
r = mm.int(0x15, ax=0x2404)
check('A2d 2404 (unknown): AH=86h, CF set', r['ax'] >> 8 == 0x86 and r['fl'] & 1, f"ax={r['ax']:04X}")
mm.int(0x15, ax=0x2400)
mm.mode = 'dead'
mm.a20 = True
mm.uc.mem_write(0x5000, b'')
r = mm.int(0x15, ax=0x2400, max_insn=20_000_000)
check('A3 8042 not answering: 2400 returns AH=01, CF set after the time-out (no hang), gate unchanged', r['ax'] >> 8 == 1 and r['fl'] & 1 and mm.a20, f"ax={r['ax']:04X} a20={mm.a20}")
m = post(a20=True, mode='stuck_open')
check('A4 gate that IGNORES the close command (the ami286 behaviour): POST completes, result 2 recorded, message printed, no hang', m.at == fin and rd(m, PH('A20_RES'), 1) == 2 and m.a20, f'A6={rd(m, PH('A20_RES'), 1)}')
m = post(a20=False, mode='stuck_closed')
check('A5 gate that will not open: result 1, POST completes', m.at == fin and rd(m, PH('A20_RES'), 1) == 1 and not m.a20, f'A6={rd(m, PH('A20_RES'), 1)}')
mm = post()
mm.mode = 'ok'
for code in (0x0A, 0x05):
    for a20 in (True, False):
        c = cmos_default(); c[0x0F] = code
        m = mk(c, sysflag=True, a20=a20)
        wr(m, 0x467, 0x5000); wr(m, 0x469, 0)
        m.uc.mem_write(0x5000, b'\xEB\xFE')
        cs, ip = m.boot(0x5000)
        check(f'A7 resume {code:02X}h with the gate {"open" if a20 else "closed"}: gate state preserved, no 8042 byte written', m.a20 == a20 and not m.w((0x60, 0x64)), f'a20={m.a20} 8042={m.w((0x60, 0x64))}')

# 87h on the handshaking model (A20 restore with the real sequence)
def desc(limit, base, acc): return limit.to_bytes(2, 'little') + (base & 0xFFFF).to_bytes(2, 'little') + bytes([(base >> 16) & 255, acc, 0, 0])
def go87(m, ret=0x5200):
    TB = 0x9000
    words = 0x10
    t = bytes(16) + desc(words * 2 - 1, 0x20000, 0x93) + desc(words * 2 - 1, 0x110000, 0x93) + bytes(16)
    m.uc.mem_write(TB, t + bytes(0x30 - len(t)))
    m.uc.mem_write(0x20000, bytes(range(32)))
    m.uc.mem_write(ret, b'\xF4')
    uc = m.uc
    for r, v in ((UC_X86_REG_AX, 0x8700), (UC_X86_REG_CX, words), (UC_X86_REG_ES, 0), (UC_X86_REG_SI, TB), (UC_X86_REG_DS, 0x40), (UC_X86_REG_SS, 0x30), (UC_X86_REG_SP, 0xFA), (UC_X86_REG_CS, 0xF000)):
        uc.reg_write(r, v)
    uc.mem_write(0x3FA, ret.to_bytes(2, 'little') + (0).to_bytes(2, 'little') + (2).to_bytes(2, 'little'))
    uc.reg_write(UC_X86_REG_EFLAGS, 2)
    pc = 0xF0000 + rd(m, 0x15 * 4)
    m.pw = []
    while True:
        m.reset_req = False
        uc.emu_start(pc, ret, 0, 4_000_000)
        if m.reset_req: m.reset(); pc = 0xFFFF0; continue
        break
mm = post(a20=False)
mm.a20 = False
go87(mm)
check('A8 87h through the handshaking 8042: data moved above 1 MB, gate closed again afterwards, nothing dropped', mm.mem(0x110000, 32) == bytes(range(32)) and not mm.a20 and mm.dropped == 0 and rd(mm, 0x4A1, 1) == 0, f'a20={mm.a20} dropped={mm.dropped} A1={rd(mm, 0x4A1, 1)}')

# ======================================================================= N: NMI
m = post()
p70 = m.w(0x70)
check('N1 NMI masked from reset to the last act of POST (every port 70h write has bit 7 set), then on (the last write has bit 7 clear), flag set', all(v & 0x80 for v in p70[:-1]) and not p70[-1] & 0x80 and rd(m, PH('NMI_FLG'), 1) == 1, f'last={p70[-3:]} flag={rd(m, PH('NMI_FLG'), 1)}')
def last70(m): return m.w(0x70)[-1]
for name, fn in (('INT 1Ah time', lambda: m.int(0x1A, ax=0x0200)), ('INT 1Ah date', lambda: m.int(0x1A, ax=0x0400)), ('INT 15h 88h', lambda: m.int(0x15, ax=0x8800)),
                 ('INT 15h 83h arm', lambda: m.int(0x15, ax=0x8300, bx=0x5400, cx=0, dx=1000)), ('INT 15h 83h cancel', lambda: m.int(0x15, ax=0x8301))):
    m.pw = []; fn()
    check(f'N2 after {name}: NMI is on again (last port 70h write has bit 7 clear)', m.w(0x70) and not last70(m) & 0x80, f'70h={m.w(0x70)}')
m.cmos[0x0C] = 0xC0; m.pw = []; m.int(0x70)
check('N2b after the IRQ8 handler: NMI on again', m.w(0x70) and not last70(m) & 0x80, f'70h={m.w(0x70)}')
mm = post(a20=False); mm.pw = []
go87(mm)
check('N3 87h: NMI masked (8Fh) for the protected-mode window, back on after the 09h return', 0x8F in mm.w(0x70) and not mm.w(0x70)[-1] & 0x80, f'70h={mm.w(0x70)}')
# handler
def nmi(m, p61):
    m.p61 = p61; m.pw = []
    cap = 0x7000
    m.uc.mem_write(cap, bytes(256)); wr(m, 0x6F0, 0)
    m.uc.mem_write(0x5400, asm("""push ds
 push bx
 xor bx, bx
 mov ds, bx
 mov bx, [0x6F0]
 mov [bx + 0x7000], al
 inc word [0x6F0]
 pop bx
 pop ds
 iret""", 0x5400))
    wr(m, 0x10 * 4, 0x5400); wr(m, 0x10 * 4 + 2, 0)
    uc = m.uc
    uc.reg_write(UC_X86_REG_SS, 0x30); uc.reg_write(UC_X86_REG_SP, 0xF0); uc.reg_write(UC_X86_REG_DS, 0x40)
    uc.mem_write(0x3F0, (0x5800).to_bytes(2, 'little') + (0).to_bytes(2, 'little') + (2).to_bytes(2, 'little'))
    uc.mem_write(0x5800, b'\xF4')
    uc.reg_write(UC_X86_REG_CS, rd(m, 10)); halted = True
    uc.reg_write(UC_X86_REG_AX, 0x1234)
    uc.emu_start((rd(m, 10) << 4) + rd(m, 8), 0x5800, 0, 200_000)
    txt = m.mem(cap, rd(m, 0x6F0)).decode('latin1')
    return txt, (R(m, UC_X86_REG_CS) << 4) + R(m, UC_X86_REG_EIP), R(m, UC_X86_REG_AX)
txt, at, ax = nmi(m, 0x80)
check('N4 INT 02h with port 61h bit 7 (RAM parity): prints "Parity error", disables both checks (61h bits 3,2), halts', 'Parity error' in txt and 'I/O channel' not in txt and at != 0x5800 and m.w(0x61) and m.w(0x61)[0] & 0x0C == 0x0C, f'text={txt[:40]!r} at={at:X} 61h={m.w(0x61)}')    # B3: the FIRST write is the disable; the speaker writes of the beeper follow it
txt, at, ax = nmi(m, 0x40)
check('N4b INT 02h with port 61h bit 6 (IOCHK): prints "I/O channel check", halts', 'I/O channel check' in txt and 'Parity' not in txt and at != 0x5800, f'text={txt[:40]!r} at={at:X}')
txt, at, ax = nmi(m, 0x00)
check('N4c INT 02h with no latch set (the IRQ13 path calls it): returns, prints nothing, registers kept, 61h not written', txt == '' and at == 0x5800 and ax == 0x1234 and not m.w(0x61), f'text={txt!r} at={at:X} ax={ax:X}')

# ======================================================================= F: 80287
def hook_absent(m):                                  # no 287: ESC instructions leave memory untouched, FNSTSW does not overwrite the 55AAh pattern
    def h(uc, addr, size, ud):
        bp, ss = R(m, UC_X86_REG_BP), R(m, UC_X86_REG_SS)
        uc.mem_write((ss << 4) + bp, (0x55AA).to_bytes(2, 'little'))
        uc.mem_write((ss << 4) + bp + 2, (0x55AA).to_bytes(2, 'little'))      # M9g: the control word is read first, at fpu_chk
    m.uc.hook_add(UC_HOOK_CODE, h, None, 0xF0000 + syms['fpu_chk'], 0xF0000 + syms['fpu_chk'])
c = cmos_default(); c[0x14] |= 2; fix_sums(c)
m = post(cmos=c, until=0xF0000 + syms['post_scratch_clear'])   # M9d2: FPU_FLG is POST scratch (class a), read before it is zeroed
check('F1 287 present (probe answers): 40:A7 = 1, INT 11h bit 1 set, IRQ2 and IRQ13 unmasked, port F1h (the 287 reset) written 0 once and F0h written 0 twice (M9g: was F0h once, F1h never; see test_m9g_fpu.py)', rd(m, PH('FPU_FLG'), 1) == 1 and rd(m, 0x410) & 2 and not m.imr[0x21] & 4 and not m.imr[0xA1] & 0x20 and m.w(0xF0) == [0, 0] and m.w(0xF1) == [0], f'A7={rd(m, PH('FPU_FLG'), 1)} equip={rd(m, 0x410):04X} imr={m.imr} F0={m.w(0xF0)}')
m = mk(c); hook_absent(m)
def stale_at_apply(m):                              # M12 (D50): POST rewrites CMOS 14h (cmos_measured) before cmos_apply reads it, so the stale bit of 'c' never arrived; plant it AFTER that rewrite, at the entry of cmos_apply
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, a, s, u: m.cmos.__setitem__(0x14, m.cmos[0x14] | 2), None, 0xF0000 + syms['cmos_apply'], 0xF0000 + syms['cmos_apply'])
stale_at_apply(m); m.boot(0xF0000 + syms['post_scratch_clear'], max_insn=6_000_000)
check('F2 no 287 (CMOS 14h bit 1 SET, as a stale Setup value): 40:A7 = 0, INT 11h bit 1 CLEAR (not trusted from CMOS), IRQ13 stays masked, F1h and F0h written once each (M9g: the reset is unconditional; was no write)', rd(m, PH('FPU_FLG'), 1) == 0 and not rd(m, 0x410) & 2 and m.imr[0xA1] & 0x20 and m.w(0xF1) == [0] and m.w(0xF0) == [0], f'A7={rd(m, PH('FPU_FLG'), 1)} equip={rd(m, 0x410):04X} imr={m.imr}')
m = post()
wr(m, 0x2 * 4, 0x5600); wr(m, 0x2 * 4 + 2, 0)
m.uc.mem_write(0x5600, asm("inc word [cs:0x5700]\n iret", 0x5600)); wr(m, 0x5700, 0)
m.pw = []
r = m.int(0x75, ax=0xBEEF)
eoi = [(p, v) for p, v in m.pw if p in (0x20, 0xA0)]
check('F3 INT 75h (IRQ13): OUT F0h,0; EOI slave then master; INT 02h called once; AX kept; F1h untouched', m.w(0xF0) == [0] and eoi == [(0xA0, 0x20), (0x20, 0x20)] and rd(m, 0x5700) == 1 and r['ax'] == 0xBEEF and not m.w(0xF1), f'F0={m.w(0xF0)} eoi={eoi} int2 calls={rd(m, 0x5700)}')
ordr = [p for p, v in m.pw if p in (0xF0, 0xA0, 0x20)]
check('F3b order of the AT handler: F0h first, then the EOIs', ordr[:1] == [0xF0], str(ordr))

# ======================================================================= L: printer
def lptmap(m, a=0): return [rd(m, 0x408 + 2 * i) for i in range(3)]
m = post(lpt=(0x378, 0x278))
check('L1 LPT detect (378h and 278h present): BDA 40:08 = 378h, 40:0A = 278h, 40:0C = 0, INT 11h bits 15-14 = 2, time-outs 40:78-7B set', lptmap(m) == [0x378, 0x278, 0] and rd(m, 0x410) >> 14 == 2 and m.mem(0x478, 4) == bytes([0x14] * 4), f'{[hex(x) for x in lptmap(m)]} equip={rd(m, 0x410):04X}')
m = post(lpt=(0x278, 0x378, 0x3BC))
check('L2 all three present: order 3BCh, 378h, 278h (not the order of discovery of the machine), count 3 -> bits 15-14 = 11', lptmap(m) == [0x3BC, 0x378, 0x278] and rd(m, 0x410) >> 14 == 3, f'{[hex(x) for x in lptmap(m)]}')
m = post()
check('L3 none: BDA 08-0D zero, count 0; INT 17h on LPT1: AH=01 (time-out), no port access', lptmap(m) == [0, 0, 0] and rd(m, 0x410) >> 14 == 0 and (m.pw.clear() or m.int(0x17, ax=0x0041, dx=0)['ax'] >> 8 == 1) and not m.pw, '')
m = post(lpt=(0x378,))
m.pw = []
r = m.int(0x17, ax=0x0041, dx=0)
ctl = [v for p, v in m.pw if p == 0x37A]
check("L4 INT 17h AH=0 print 'A' on LPT1: data 41h to 378h, strobe 0Dh then 0Ch on 37Ah, AL kept, AH = 90h (not busy, selected) from port status DFh",
      [v for p, v in m.pw if p == 0x378] == [0x41] and ctl == [0x0D, 0x0C] and r['ax'] == 0x9041, f"ax={r['ax']:04X} ctl={ctl} data={m.w(0x378)}")
m.lpt_stat = 0x97                                    # busy line high (= ready), ACK# low, SELECT high, ERROR# low
r = m.int(0x17, ax=0x0200, dx=0)
check('L5 INT 17h AH=2 status with ACK# and ERROR# low on the port: bits 6 and 3 inverted: AH = D8h (not busy, acknowledge, selected, I/O error)', r['ax'] >> 8 == 0xD8, f"ax={r['ax']:04X}")
m.lpt_stat = 0x5F; wr(m, 0x478, 1, 1)                # BUSY low = busy; time-out 1
m.pw = []
r = m.int(0x17, ax=0x0058, dx=0, max_insn=12_000_000)      # M14 (A18): the time-out is counted in BDA ticks; this model has no clock, so the pass-count cap (12 x 65536 polls per unit) ends the wait
check('L6 busy printer: time-out (M14: through the pass cap, the model has no timer ticks; tick behaviour is tested in test_m14_g5 A18), AH bit 0 set, character never written to the data port', r['ax'] >> 8 & 1 and r['ax'] & 0xFF == 0x58 and 0x378 not in [p for p, v in m.pw], f"ax={r['ax']:04X}")
m.lpt_stat = 0xDF; m.pw = []
r = m.int(0x17, ax=0x0100, dx=0)
check('L7 INT 17h AH=1 initialise: INIT# low (08h) then high (0Ch) on 37Ah, status returned (90h)', [v for p, v in m.pw if p == 0x37A] == [0x08, 0x0C] and r['ax'] >> 8 == 0x90, f"ax={r['ax']:04X} ctl={[v for p, v in m.pw if p == 0x37A]}")
m.pw = []
r = m.int(0x17, ax=0x0041, dx=3)
check('L8 printer number 3 (does not exist): AH=01, no port access', r['ax'] >> 8 == 1 and not m.pw, f"ax={r['ax']:04X}")

# ======================================================================= E: equipment word / BDA audit
m = post(com=(0x3F8, 0x2F8), lpt=(0x378,), cmos=c)
e = rd(m, 0x410)
check('E1 equipment: 2 COM (bits 11-9 = 010), 1 LPT (bits 15-14 = 01); INT 11h returns the same word as BDA 40:10; BDA COM1/COM2 filled', e >> 9 & 7 == 2 and e >> 14 == 1 and m.int(0x11)['ax'] == e and rd(m, 0x400) == 0x3F8 and rd(m, 0x402) == 0x2F8 and rd(m, 0x404) == 0, f'equip={e:04X}')
m = post()
check('E1b no COM, no LPT: both counts 0', rd(m, 0x410) >> 9 & 7 == 0 and rd(m, 0x410) >> 14 == 0, f'equip={rd(m, 0x410):04X}')
for cm10, bit0, cnt in ((0x44, 1, 1), (0x40, 1, 0), (0x00, 0, 0)):
    cc = cmos_default(); cc[0x10] = cm10; fix_sums(cc)
    m = post(cmos=cc)
    e = rd(m, 0x410)
    check(f'E2 floppy bits from CMOS 10h = {cm10:02X}: bit 0 = {bit0}, bits 7-6 = {cnt} (count - 1)', e & 1 == bit0 and e >> 6 & 3 == cnt, f'equip={e:04X}')
for cards, want, name in (((0x3D4,), 0x20, 'colour card -> 10 (80x25 colour)'), ((0x3B4,), 0x30, 'mono card -> 11')):
    cc = cmos_default(); cc[0x14] = 0x10 if want == 0x30 else 0x30; fix_sums(cc)           # CMOS says the other kind: the card found wins
    m = post(cmos=cc, cards=cards)
    check(f'E3 video bits 5-4 from the built-in card found, not from CMOS 14h: {name}', rd(m, 0x410) & 0x30 == want, f'equip={rd(m, 0x410):04X}')
m = post(com=(0x3F8,), lpt=(0x378, 0x278), cmos=c)
e = rd(m, 0x410)
check('E4 whole word re-derived from the BDA: bits 1 (287), 8 (DMA absent = 0), 12 (game port = 0), 13 = 0 on this board', e & 0x3100 == 0 and e & 2, f'equip={e:04X}')

# ======================================================================= G: NEAT A20 gate (6Fh bit 1) - M9c. PB686: the chipset port pair is never touched.
def n22(m): return [(p, v) for p, v in m.pw if p in (0x22, 0x23)]
if NEAT:
    # 2026-12-26: the new NEAT code leaves A20 to the 8042. 6Fh bit 1 stays at the value that lets it (tests/test_neat.py a20_gate has both kinds of chip); BIOS calls do not touch the chipset.
    m = post(a20=True)
    check('G1 POST ends closed AND the chipset agrees: 6Fh bit 1 set, every other bit of 6Fh as POST found it (62h), gate test result 0', m.at == fin and not m.a20 and m.n6f[0x6F] == 0x62 and rd(m, PH('A20_RES'), 1) == 0, f'6F={m.n6f[0x6F]:02X} a20={m.a20} A6={rd(m, PH('A20_RES'), 1)}')
    mm = post()
    mm.n6f[0x6F] = 0xA6
    mm.int(0x15, ax=0x2401)
    ok1 = mm.n6f[0x6F] == 0xA6 and mm.a20
    mm.int(0x15, ax=0x2400)
    ok2 = mm.n6f[0x6F] == 0xA6 and not mm.a20
    check('G2 INT 15h 2401 opens and 2400 closes the gate through the 8042, 6Fh stays as it was (0A6h)', ok1 and ok2, f'6F={mm.n6f[0x6F]:02X} open ok={ok1} closed ok={ok2}')
    mm.nif.clear(); mm.pw.clear()
    run(mm, asm("sti\nmov ax,0x2401\nint 0x15\nmov ax,0x2400\nint 0x15\npushf\npop bx\nhlt"))
    pairs = n22(mm)
    check('G3 the A20 calls make no access to ports 22h/23h, caller IF=1 comes back', not mm.nif and not pairs and R(mm, UC_X86_REG_BX) & 0x200, f'nif={mm.nif} bx={R(mm, UC_X86_REG_BX):04X} pairs={[(hex(p), hex(v)) for p, v in pairs]}')
    mm = post(a20=True)
    mm.mode = 'ok'; mm.key = False
    mm.n6f[0x6F] = 0x06
    go87(mm)
    check('G4 87h: gate closed again and 6Fh bit 1 set afterwards (A20 opened for the copy, closed through both gates)', not mm.a20 and mm.n6f[0x6F] & 2, f'6F={mm.n6f[0x6F]:02X} a20={mm.a20}')
    for code in (0x0A, 0x05):
        c = cmos_default(); c[0x0F] = code
        m = mk(c, sysflag=True, a20=True); m.n6f[0x6F] = 0x04
        wr(m, 0x467, 0x5000); wr(m, 0x469, 0); m.uc.mem_write(0x5000, b'\xEB\xFE')
        m.boot(0x5000)
        check(f'G5 resume {code:02X}h with the gate open: chipset register not touched (no 22h/23h access)', m.a20 and not n22(m) and not m.nrd, f'{n22(m)}')
    mm = post()
    mm.mode = 'dead'
    r = mm.int(0x15, ax=0x2400, max_insn=20_000_000)
    check('G6 8042 dead: 2400 still reports AH=01/CF (the chipset write does not mask the 8042 failure)', r['ax'] >> 8 == 1 and r['fl'] & 1, f"ax={r['ax']:04X}")
else:
    m = post(a20=True)
    mm = post()
    mm.int(0x15, ax=0x2401); mm.int(0x15, ax=0x2400)
    check('G0 PB686 image: POST, 2401 and 2400 never access ports 22h/23h (no NEAT 6Fh in this image)', not n22(m) and not m.nrd and not n22(mm) and not mm.nrd, f'{n22(m)[:4]} reads={m.nrd[:4]}')

print(f'TALLY pass={tally["PASS"]} fail={tally["FAIL"]}')
sys.exit(1 if tally['FAIL'] else 0)
