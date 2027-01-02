# SPDX-License-Identifier: MIT
"""M17 T1-1 (D121) under Unicorn (evidence U, a model; nothing here ran on iron): a divide error and an invalid opcode after POST reach the Atlas handlers
(src/core/exc.asm), which name the vector and the faulting CS:IP on screen and on COM1, write checkpoint EBh / ECh, send the POSTERR line and halt. No loop.
Usage: python tests/test_m17_exc.py   (builds pb686 and 86box-neat, then pb686 with -DNO_EXC_HANDLERS = the M16 behaviour and with the four D129 mutants;
`PASS RED ...` = that build failed the named check, as it must)

D129 (the owner, 2026-10-22): the handlers get their OWN bounded terminal path; the shared class-F post_fatal (beeps for ever) is not changed. The sequence:
diagnostic line -> EBh/ECh checkpoint and POSTERR line (the table row, as post_say does) -> the row's beep pattern EXACTLY 3 times -> NMI masked -> CLI ->
exc_halt: HLT / JMP exc_halt.  THE BEEP CONTRACT, fixed here before the code: EXC-00 (pattern 21h, 2 long + 1 short) is exactly 9 speaker-on writes to port 61h,
EXC-06 (pattern 22h, 2 long + 2 short) exactly 12; none after exc_halt.  A speaker-on write is an OUT 61h with bits 0 and 1 set.

THE PROBLEM (M15 iron T1, FDSWEEP): every vector started as dummy_int (IRET). A 286 fault pushes the address of the faulting instruction, so the IRET ran it again, for ever.
THE CPU MODEL. Unicorn 2 delivers a divide error to UC_HOOK_INTR with EIP at the faulting DIV (measured here: X0a), and tests/harness.py walks the real-mode IVT
with that IP, which is the 286 fault behaviour (Intel 80286 documentation: interrupts 0 and 6 are faults; the saved CS:IP points at the faulting instruction).
For an undefined opcode Unicorn calls UC_HOOK_INSN_INVALID instead and stops; this test's machine delivers INT 06h through the IVT there, with the same frame
(IP = the faulting opcode). The opcode is 0F FF: undefined on a 286 (only 0F 00 to 0F 06 exist there, 0F 05 being LOADALL) and undefined in Unicorn too (X0b
measures that Unicorn faults on it). Unicorn runs 0F 05 without a fault (X0c, information only): LOADALL is valid on a 286, so INT 06h is never involved.

checks (each on pb686 and 86box-neat; the -DNO_EXC_HANDLERS build must FAIL X1 and X2):
  X1 DIV by zero in a stub at 1000:0100: the DIV runs once, post_fatal is reached, COM1 has "CPU exception 00h at 1000:<ip of the DIV>" and then
     "POSTERR EB F EXC-00", the screen shows both texts, the last checkpoint is EBh
  X2 0F FF in the stub: the same through INT 06h: "CPU exception 06h at 1000:<ip of 0F>", "POSTERR EC F EXC-06", checkpoint ECh
  X3 vectors 00h and 06h at INT 19h are F000:exc00 / F000:exc06 (from the symbol map)
  X4 a program left COM1 at divisor 1, LCR 1Ah: every byte of the report goes out at the CMOS 3Ch rate (divisor 12, 8N1)
  X5 mirror off in Setup (CMOS 3Ch = 5): the report is on screen, nothing is written to COM1's THR
  X6 the halt has NMI masked (the last port 70h write before exc_halt has bit 7 set) and interrupts off (IF = 0 at exc_halt)
  X7 the beeps are bounded: exactly 9 speaker-on writes for INT 00h and 12 for INT 06h between the fault and exc_halt (the table rows' patterns 21h / 22h, read
     from the image, three times each)
  X8 the terminal loop holds: run on from exc_halt (8 slices of 4 instructions; Unicorn stops at each HLT): every instruction executed is the HLT or the JMP
     back to it, no port is written, and the faulting instruction never runs again
  X9 a program left INT 10h on a hook that returns with interrupts ON (STI, PUSHF, CALL FAR to the old handler, RETF 2, as some video BIOSes and TSRs do):
     the report still goes out and IF = 0 at exc_halt (the final CLI; the CPU's own IF clear at the exception is undone by the first INT 10h)
  X10 D141 (the owner, 2026-10-23; finding M17-R1, measured on the PB686): a program's shutdown reset taken with A20 closed fetches FFh at EFFFF0h and faults with
     F000:FFF0 saved. The model enters exc06 with that exact frame (FLAGS, CS, IP pushed as the CPU does):
     X10a frame F000:FFF0: the handler returns to F000:FFF0 (IRET, as M16's dummy_int did) with SP restored; no report, no checkpoint, no beep
     X10b frame F000:FFF1: not the reset vector, so it still reports "CPU exception 06h at F000:FFF1" and halts (the check is exact, not a range)
     X10c frame E000:FFF0: the reset IP under another CS still reports and halts (CS is compared as well as IP)
REDs (pb686; each must FAIL the checks named):
  -DNO_EXC_HANDLERS         the M16 vectors (dummy_int): X1, X2, X3
  -DBUG_M17_EXC_BEEPFOREVER the shared post_fatal after the report (the pattern for ever): X7
  -DBUG_M17_EXC_NOCLI       no CLI before the HLT: X9
  -DBUG_M17_EXC_NONMI       no NMI masking (ser_init's CMOS reads end in nmi_rest, which unmasks NMI after POST): X6
  -DBUG_M17_EXC_RETURN      IRET after the HLT instead of the JMP: the loop escapes to the faulting instruction: X8
  -DBUG_M17_EXC_NORESET     no reset-vector check (exc06 as at 708cf3e): X10a
  -DBUG_M17_EXC_IPONLY      the check compares IP only: X10c
"""
import sys, collections
sys.path.insert(0, 'tests')
from harness import *
from memmodel import B1M, cmos_b1
from screen import Screen, STOP, LOG

tally = collections.Counter()
RED_RUN = [False]                                          # while the -DNO_EXC_HANDLERS build runs, its outcomes are information; the verdict is the PASS RED / FAIL RED lines
def check(name, ok, msg=''):
    if RED_RUN[0]:
        print('INFO red build:', 'held' if ok else 'failed', name, '|', msg); return
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', msg)

COM1 = 0x3F8
CS0, IP0 = 0x1000, 0x0100
DIV0 = bytes([0xB8, 0x34, 0x12, 0x31, 0xD2, 0x31, 0xDB, 0xF7, 0xF3, 0xF4])      # mov ax,1234h / xor dx,dx / xor bx,bx / div bx / hlt
BADOP = bytes([0x90, 0x90, 0x0F, 0xFF, 0xF4])                                  # nop / nop / 0F FF (undefined on a 286) / hlt
FAULT_AT = {'div': IP0 + DIV0.index(b'\xF7\xF3'), 'ud': IP0 + BADOP.index(b'\x0F\xFF')}

class XM(B1M):
    """B1M + a UART at 3F8h (as tests/test_m14_e1.py: THR bytes recorded with the divisor and LCR in force) + INT 06h delivery for an undefined opcode."""
    def __init__(self, *a, **k):
        self.uart = dict(ier=0, lcr=0, mcr=0, scr=0, dll=0, dlm=0)
        self.tx, self.ud_hits = [], 0
        super().__init__(*a, **k)
        self.uc.hook_add(UC_HOOK_INSN_INVALID, self._ud)
    def _ud(self, uc, ud):
        self.ud_hits += 1
        if self.ud_hits > 3:
            return False                                   # the same fault again and again: the loop the fix removes; let Unicorn stop
        self._intr(uc, 6, None)                            # a 286 pushes FLAGS, CS and the IP OF the undefined opcode, then takes vector 6
        return True
    def _in(self, uc, port, size, ud):
        if COM1 <= port <= COM1 + 7:
            r, u = port - COM1, self.uart
            if r == 0: return u['dll'] if u['lcr'] & 0x80 else 0
            if r == 1: return u['dlm'] if u['lcr'] & 0x80 else u['ier']
            return {2: 0x01, 3: u['lcr'], 4: u['mcr'], 5: 0x60, 6: 0xB0, 7: u['scr']}[r]
        return super()._in(uc, port, size, ud)
    def _out(self, uc, port, size, val, ud):
        val &= 255
        if COM1 <= port <= COM1 + 7:
            r, u = port - COM1, self.uart
            if r == 0:
                if u['lcr'] & 0x80: u['dll'] = val
                else: self.tx.append((val, u['dlm'] << 8 | u['dll'], u['lcr']))
            elif r == 1:
                if u['lcr'] & 0x80: u['dlm'] = val
                else: u['ier'] = val
            elif r in (3, 4, 7): u[{3: 'lcr', 4: 'mcr', 7: 'scr'}[r]] = val
            return
        super()._out(uc, port, size, val, ud)
    def text(self):
        return bytes(b for b, _, _ in self.tx).decode('latin-1')

def boot(img, syms, rate=0):
    c = cmos_b1(False)
    c[0x3C] = rate
    fix_sums(c)
    m = XM(img, syms, c, ram_kb=640)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    m.add_card(0x3D4)
    fin = 0xF0000 + syms['int19']
    cs, ip = m.boot(fin, max_insn=150_000_000, max_resets=40)
    m.reached = (cs << 4) + ip == fin
    return m

LEAK = (0x3000, 0x0000)        # X9: where the IF-leaking INT 10h hook is put (free RAM in this model, away from the stub at 1000:0100 and the stack at 2000:1000)

def leak_int10(m):
    """X9: INT 10h -> STI, PUSHF, CALL FAR <old INT 10h>, RETF 2: the caller gets its flags back with IF set"""
    old = m.uc.mem_read(0x40, 4)
    stub = bytes([0xFB, 0x9C, 0x9A]) + bytes(old) + bytes([0xCA, 0x02, 0x00])
    m.uc.mem_write((LEAK[0] << 4) + LEAK[1], stub)
    m.uc.mem_write(0x40, LEAK[1].to_bytes(2, 'little') + LEAK[0].to_bytes(2, 'little'))

def fault(m, syms, code, kind, uart_mess=False, budget=120_000_000):
    """run the stub after POST until exc_halt (or the budget, or a repeated fault); returns the facts the checks need"""
    m.tx.clear(); m.p80.clear(); m.pw.clear(); m.ud_hits = 0
    if uart_mess:
        m.uart.update(dll=1, dlm=0, lcr=0x1A)              # what a program may leave behind: 115200, 7 bits, even parity
    m.uc.mem_write((CS0 << 4) + IP0, code)
    at = (CS0 << 4) + FAULT_AT[kind]
    runs = [0]
    def seen(uc, ad, sz, ud):
        runs[0] += 1
        if runs[0] > 3: uc.emu_stop()                       # the faulting instruction ran again: the old hang
    h = m.uc.hook_add(UC_HOOK_CODE, seen, None, at, at)
    for r, v in ((UC_X86_REG_SS, 0x2000), (UC_X86_REG_SP, 0x1000), (UC_X86_REG_CS, CS0), (UC_X86_REG_DS, CS0), (UC_X86_REG_ES, CS0), (UC_X86_REG_EFLAGS, 0x202)):
        m.uc.reg_write(r, v)
    stop = 0xF0000 + syms['exc_halt'] if 'exc_halt' in syms else 0x100000        # no exc_halt (the code before D129, or the M16 build): run to the budget
    err = None
    try: m.uc.emu_start((CS0 << 4) + IP0, stop, 0, budget)
    except UcError as e: err = str(e)
    pc = m.uc.reg_read(UC_X86_REG_CS) * 16 + m.uc.reg_read(UC_X86_REG_EIP)
    w70 = [v for p, v in m.pw if p == 0x70]
    res = dict(fatal=pc == stop, runs=runs[0], ud=m.ud_hits, err=err, com=m.text(), tx=list(m.tx), p80=list(m.p80), scr=Screen.read(m),
               nmi_masked=bool(w70) and bool(w70[-1] & 0x80), iflag=bool(m.uc.reg_read(UC_X86_REG_EFLAGS) & 0x200), pc=pc,
               beeps=sum(1 for p, v in m.pw if p == 0x61 and v & 3 == 3))
    res['after'] = terminal(m, stop, runs) if res['fatal'] else None
    m.uc.hook_del(h)
    return res

def terminal(m, halt, runs):
    """X8: from exc_halt, 8 slices of 4 instructions. -> (instructions outside HLT/JMP, port writes, faulting-instruction runs)"""
    pcs, n0, r0 = [], len(m.pw), runs[0]
    hk = m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: pcs.append(ad))
    for _ in range(8):
        pc = m.uc.reg_read(UC_X86_REG_CS) * 16 + m.uc.reg_read(UC_X86_REG_EIP)
        try: m.uc.emu_start(pc, 0x100000, 0, 4)
        except UcError: break
    m.uc.hook_del(hk)
    out = sorted({a for a in pcs if not halt <= a < halt + 3})
    return dict(n=len(pcs), outside=out, writes=m.pw[n0:], reruns=runs[0] - r0)

def detail(vec, kind): return 'CPU exception %02Xh at %04X:%04X' % (vec, CS0, FAULT_AT[kind])

def reset_frame(m, syms, cs, ip, budget=120_000_000):
    """X10: enter exc06 as the CPU does for an invalid opcode at CS:IP (FLAGS, CS, IP on the stack, IF = 0). Stops at the first instruction at CS:IP (the
    handler returned there) or at exc_halt. -> facts"""
    m.tx.clear(); m.p80.clear(); m.pw.clear()
    ss, sp = 0x2000, 0x1000
    m.uc.mem_write((ss << 4) + sp - 6, ip.to_bytes(2, 'little') + cs.to_bytes(2, 'little') + (0x0002).to_bytes(2, 'little'))
    for r, v in ((UC_X86_REG_SS, ss), (UC_X86_REG_SP, sp - 6), (UC_X86_REG_CS, 0xF000), (UC_X86_REG_DS, 0x0040), (UC_X86_REG_ES, 0x0000), (UC_X86_REG_EFLAGS, 0x0002)):
        m.uc.reg_write(r, v)
    target, halt = (cs << 4) + ip, 0xF0000 + syms['exc_halt'] if 'exc_halt' in syms else 0x100000
    hit = []
    def stop(uc, ad, sz, ud): hit.append(ad); uc.emu_stop()
    hs = [m.uc.hook_add(UC_HOOK_CODE, stop, None, a, a) for a in {target, halt} if a < 0x100000]
    for a in {target, halt}:                                # Unicorn keeps code it translated during POST (the reset vector ran at boot); a hook added
        if a < 0x100000: m.uc.ctl_remove_cache(a, a + 16)  # later does not reach it until that translation is dropped (measured 2026-10-23: X10a hit nothing)
    err = None
    try: m.uc.emu_start(0xF0000 + syms['exc06'], 0x100000, 0, budget)
    except UcError as e: err = str(e)
    for h in hs: m.uc.hook_del(h)
    return dict(returned=bool(hit) and hit[0] == target and m.uc.reg_read(UC_X86_REG_CS) == cs and m.uc.reg_read(UC_X86_REG_EIP) == ip,
                halted=bool(hit) and hit[0] == halt, sp=m.uc.reg_read(UC_X86_REG_SP), com=m.text(), p80=list(m.p80),
                beeps=sum(1 for p, v in m.pw if p == 0x61 and v & 3 == 3), err=err, at=hit[:1])

def run_checks(img, syms, tag):
    out = {}
    m = boot(img, syms)
    out['boot'] = m.reached
    check(f'X0 [{tag}] POST reaches INT 19h in the model (the precondition of every check below)', m.reached, '')
    for key, code, kind, vec, line, cp in (('X1', DIV0, 'div', 0x00, 'POSTERR EB F EXC-00', 0xEB), ('X2', BADOP, 'ud', 0x06, 'POSTERR EC F EXC-06', 0xEC)):
        if key == 'X2': m = boot(img, syms)                 # each fault on a machine fresh from POST: nothing carried over from the first halt
        r = fault(m, syms, code, kind)
        d = detail(vec, kind); t = r['com']
        i, j = t.find(d), t.find(line)
        txt = 'Divide error - system halted.' if vec == 0 else 'Invalid opcode (not a 286 instruction) - system halted.'
        out[key] = (m.reached and r['fatal'] and r['runs'] == 1 and i >= 0 and j > i and r['p80'][-1:] == [cp]
                    and r['scr'].has(d, LOG) and r['scr'].has(txt, STOP))
        check(f'{key} [{tag}] INT {vec:02X}h: the fault runs once, COM1 gets "{d}" then "{line}", the screen shows it, checkpoint {cp:02X}h, exc_halt reached (no loop)', out[key],
              f'fatal={r["fatal"]} runs={r["runs"]} ud_hits={r["ud"]} err={r["err"]} p80={[hex(x) for x in r["p80"][-3:]]} at={r["pc"]:05X} COM1={t[:160]!r}')
        want_b = {0x00: 9, 0x06: 12}[vec]
        pat = row_pattern(img, syms, cp)
        out['X7' + key[1]] = r['fatal'] and r['beeps'] == want_b and pat in (0x21, 0x22) and 3 * ((pat >> 4) + (pat & 15)) == want_b
        check(f'X7 [{tag}] INT {vec:02X}h: exactly {want_b} speaker-on writes between the fault and exc_halt (row {cp:02X}h pattern {pat if pat is None else hex(pat)}, three times)', out['X7' + key[1]],
              f'speaker-on writes={r["beeps"]} reached={r["fatal"]}')
        if key == 'X1':
            a = r['after']
            out['X8'] = bool(a) and a['n'] >= 8 and not a['outside'] and not a['writes'] and a['reruns'] == 0
            check(f'X8 [{tag}] from exc_halt the CPU stays on HLT / JMP exc_halt: nothing else runs, no port is written, the DIV never runs again', out['X8'],
                  'not reached' if not a else f'{a["n"]} instructions, outside the loop {["%05X" % x for x in a["outside"][:6]]}, writes {a["writes"][:4]}, DIV re-runs {a["reruns"]}')
        if key == 'X2':
            out['X6'] = r['fatal'] and r['nmi_masked'] and not r['iflag']
            check(f'X6 [{tag}] the halt: NMI masked (last port 70h write has bit 7 set), IF = 0 at exc_halt', out['X6'], f'nmi_masked={r["nmi_masked"]} IF={r["iflag"]} reached={r["fatal"]}')
    want = {n: (0xF000, syms.get(s, -1)) for n, s in ((0x00, 'exc00'), (0x06, 'exc06'))}
    m2 = boot(img, syms)
    got = {n: (int.from_bytes(m2.uc.mem_read(4 * n + 2, 2), 'little'), int.from_bytes(m2.uc.mem_read(4 * n, 2), 'little')) for n in want}
    out['X3'] = m2.reached and got == want
    check(f'X3 [{tag}] at INT 19h, INT 00h = F000:exc00 and INT 06h = F000:exc06 (symbol map)', out['X3'], f'got {[(hex(n), "%04X:%04X" % g) for n, g in got.items()]}')
    r = fault(m2, syms, DIV0, 'div', uart_mess=True)
    bad = [(hex(b), dv, hex(l)) for b, dv, l in r['tx'] if (dv, l) != (12, 0x03)]
    out['X4'] = detail(0, 'div') in r['com'] and not bad and r['fatal']
    check(f'X4 [{tag}] COM1 left at divisor 1 / LCR 1Ah by a program: the report goes out at divisor 12, 8N1', out['X4'], f'{len(r["tx"])} bytes, wrong-rate bytes {bad[:4]}')
    m3 = boot(img, syms, rate=5)
    r = fault(m3, syms, BADOP, 'ud')
    out['X5'] = m3.reached and r['scr'].has(detail(6, 'ud'), LOG) and not r['tx'] and r['fatal']
    check(f'X5 [{tag}] mirror off (CMOS 3Ch = 5): the report is on screen, nothing written to COM1', out['X5'], f'screen={r["scr"].has(detail(6, "ud"), LOG)} COM1 bytes={len(r["tx"])}')
    m4 = boot(img, syms)
    leak_int10(m4)
    r = fault(m4, syms, DIV0, 'div')
    out['X9'] = m4.reached and r['fatal'] and not r['iflag'] and detail(0, 'div') in r['com']
    check(f'X9 [{tag}] INT 10h hooked by a handler that returns with IF set (RETF 2): the report goes out and IF = 0 at exc_halt', out['X9'],
          f'IF={r["iflag"]} reached={r["fatal"]} report={detail(0, "div") in r["com"]}')
    m5 = boot(img, syms)
    if 'exc06' in syms:
        r = reset_frame(m5, syms, 0xF000, 0xFFF0)
        out['X10a'] = m5.reached and r['returned'] and r['sp'] == 0x1000 and 'CPU exception' not in r['com'] and 0xEC not in r['p80'] and r['beeps'] == 0
        check(f'X10a [{tag}] D141: exc06 entered with the reset-vector frame F000:FFF0 returns there (IRET), SP restored, no report, no ECh, no beep', out['X10a'],
              f'returned={r["returned"]} halted={r["halted"]} SP={r["sp"]:04X} COM1={r["com"][:80]!r} p80={[hex(x) for x in r["p80"][-3:]]} beeps={r["beeps"]} err={r["err"]}')
        for key, cs, ip in (('X10b', 0xF000, 0xFFF1), ('X10c', 0xE000, 0xFFF0)):
            m6 = boot(img, syms)
            r = reset_frame(m6, syms, cs, ip)
            d = 'CPU exception 06h at %04X:%04X' % (cs, ip)
            out[key] = m6.reached and r['halted'] and d in r['com'] and r['p80'][-1:] == [0xEC]
            check(f'{key} [{tag}] D141: a frame of {cs:04X}:{ip:04X} is not the reset vector: "{d}", ECh, exc_halt', out[key],
                  f'returned={r["returned"]} halted={r["halted"]} COM1={r["com"][:90]!r} p80={[hex(x) for x in r["p80"][-3:]]} err={r["err"]}')
    else:
        for key in ('X10a', 'X10b', 'X10c'): out[key] = False
        check(f'X10 [{tag}] no exc06 in the symbol map: nothing to enter', False, '')
    return out

def row_pattern(img, syms, code):
    """the beep byte of the postcond_tab row with this code, read from the image (rows of POSTCOND_LEN = 12 bytes: code, class, beeps, ...)"""
    t, e = syms['postcond_tab'], syms['postcond_end']
    for a in range(t, e, 12):
        if img[a] == code: return img[a + 2]
    return None

def unicorn_facts():
    """X0a-c: what this Unicorn does with the three opcodes, measured on a bare CPU (no ROM): the premise of the CPU model above"""
    res = {}
    for key, code in (('div', DIV0), ('ud', BADOP), ('loadall', bytes([0x90, 0x0F, 0x05, 0xF4]))):
        uc = Uc(UC_ARCH_X86, UC_MODE_16); uc.mem_map(0, 0x100000)
        uc.mem_write(0x1000, code); uc.reg_write(UC_X86_REG_SS, 0x2000); uc.reg_write(UC_X86_REG_SP, 0x100)
        ev = []
        def intr(u, n, d): ev.append(('intr', n, u.reg_read(UC_X86_REG_EIP))); u.emu_stop()
        def inv(u, d): ev.append(('invalid', u.reg_read(UC_X86_REG_EIP))); u.emu_stop(); return True
        uc.hook_add(UC_HOOK_INTR, intr); uc.hook_add(UC_HOOK_INSN_INVALID, inv)
        uc.reg_write(UC_X86_REG_CS, 0x100); uc.reg_write(UC_X86_REG_EIP, 0)
        try: uc.emu_start(0x1000, 0x1000 + len(code), 0, 50)
        except UcError as e: ev.append(('err', str(e)))
        res[key] = ev
    d = FAULT_AT['div'] - IP0; u = FAULT_AT['ud'] - IP0
    check('X0a Unicorn: DIV by zero reaches UC_HOOK_INTR with vector 0 and EIP AT the DIV (the 286 fault frame)', res['div'] == [('intr', 0, d)], str(res['div']))
    check('X0b Unicorn: 0F FF reaches UC_HOOK_INSN_INVALID with EIP AT the opcode (so the model can deliver INT 06h with the 286 frame)', res['ud'] == [('invalid', u)], str(res['ud']))
    print('INFO X0c Unicorn runs 0F 05 (LOADALL on a 286) without a fault: %s. Not judged: on a 286 it is valid too, so INT 06h never sees it (T1-1 adds no special case).' % (res['loadall'] or 'no event'))

if __name__ == '__main__':
    unicorn_facts()
    for board in ('pb686', '86box-neat'):
        img, syms = build((), board=board)
        run_checks(img, syms, board)
    good_fails = tally['FAIL']
    img, syms = build(('-DNO_EXC_HANDLERS',), board='pb686')
    RED_RUN[0] = True
    r = run_checks(img, syms, 'RED NO_EXC_HANDLERS')
    RED_RUN[0] = False
    missed = []
    for n in ('X1', 'X2', 'X3'):
        c = not r[n]
        print('PASS RED' if c else 'FAIL RED', '-DNO_EXC_HANDLERS', ('caught by ' if c else 'NOT CAUGHT by ') + n)
        if not c: missed.append('NO_EXC_HANDLERS ' + n)
    for sw, need in (('BUG_M17_EXC_BEEPFOREVER', ('X71', 'X72')), ('BUG_M17_EXC_NOCLI', ('X9',)), ('BUG_M17_EXC_NONMI', ('X6',)), ('BUG_M17_EXC_RETURN', ('X8',)),
                     ('BUG_M17_EXC_NORESET', ('X10a',)), ('BUG_M17_EXC_IPONLY', ('X10c',))):
        img, syms = build(('-D' + sw,), board='pb686')
        RED_RUN[0] = True
        r = run_checks(img, syms, 'RED ' + sw)
        RED_RUN[0] = False
        failed = sorted(k for k, v in r.items() if k != 'boot' and not v)
        c = all(not r.get(n, False) for n in need)
        print('PASS RED' if c else 'FAIL RED', '-D' + sw, ('caught by ' if c else 'NOT CAUGHT by ') + ','.join(need), '| failed:', ','.join(failed) or 'nothing')
        if not c: missed.append(sw)
    print(f"RESULT good builds {good_fails} FAIL; REDs missed: {missed or 'none'}")
    sys.exit(1 if good_fails or missed else 0)
