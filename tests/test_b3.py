# SPDX-License-Identifier: MIT
"""B3 under Unicorn: the POST error taxonomy (src/core/postcodes.asm, docs/POST-CODES.md).
Usage: python tests/test_b3.py   (builds the image itself, once per RED switch)   B1_BOARD=86box-neat for the NEAT image (default pb686).
Part S (static): the document, the source table and the call sites agree (the document is GENERATED from the source and re-generated here); no failure code exists outside the table.
Part R (run): every condition that can be forced in the model IS forced; checkpoint on port 80h, the serial line, the screen text, the beep pattern (decoded from the speaker
and delay events of the real code, the delay loops shortened), halt versus continue.  Evidence label U: a model of the CPU, RAM, 8042; the beeps are never HEARD; no timing; not iron.
Could-not-run conditions are listed at the end and are not counted as passes."""
import sys, os, re, pathlib, importlib; sys.path.insert(0, 'tests'); sys.path.insert(0, 'tools/b3')
from memmodel import *
from screen import STOP, WARN           # 0.94: the line of a table row is marked in its class's colour
from capstone import Cs, CS_ARCH_X86, CS_MODE_16
ROOT = pathlib.Path(__file__).resolve().parent.parent
tally = {'PASS': 0, 'FAIL': 0}
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', msg)
import gen_postcodes as G
rows = G.conditions()
labs = G.labels()
by = {r['code']: r for r in rows}

# ================================================================================ S: static
t1, t2 = G.generate()
c1, c2 = G.current_blocks((ROOT / 'docs/POST-CODES.md').read_text(encoding='utf-8'))
check('S1 docs/POST-CODES.md: the generated condition table equals what the source table says (regenerated here)', c1 == t1, f'{len(rows)} conditions' if c1 == t1 else 'DIFFERS: run python tools/b3/gen_postcodes.py --write')
check('S2 docs/POST-CODES.md: the generated checkpoint table equals the POST lines of src/core/post.asm', c2 == t2, '')
asm_text = (ROOT / 'src/core/postcodes.asm').read_text(encoding='utf-8')
n_cond = len(re.findall(r'^\s+COND\s+0x', asm_text, re.M))
check('S3 the parser sees every COND line of the source (none skipped because of its format)', n_cond == len(rows) and n_cond > 15, f'COND lines={n_cond} parsed={len(rows)}')
check('S4 codes unique, ids unique and 6 characters, class F or N, every message label resolves to a string', len({r['code'] for r in rows}) == len(rows) and len({r['id'] for r in rows}) == len(rows) and all(len(r['id']) == 6 and r['cls'] in 'FN' for r in rows)
      and all(r['label'] == '0' or r['label'] in labs for r in rows), '')
fat = [r for r in rows if r['cls'] == 'F']
check('S5 fatal conditions have distinct non-empty beep patterns (the ear can tell them apart); non-fatal ones are silent', len({r['beeps'] for r in fat}) == len(fat) and all(r['beeps'] for r in fat) and all(r['beeps'] == 0 for r in rows if r['cls'] == 'N'), f'{[(hex(r["code"]), hex(r["beeps"])) for r in fat]}')
src_all = {p: p.read_text(encoding='utf-8', errors='replace') for p in G.src_files()}
def self_reported(r, src=None):
    """D391: a row whose text cannot be in the table (only one board has it) reports itself: the pc_ label directly on ITS COND line is loaded into BX outside postcodes.asm,
    and the next instructions write the row's checkpoint byte to port 80h and call post_ser, as post_say does.  All of it, in that order, or the row is not wired."""
    src = src or src_all
    lab = re.search(r'(?m)^(pc_\w+):[^\n]*\n(?:\s*;[^\n]*\n)*\s+COND\s+0x%02X\b' % r['code'], asm_text)
    if not lab: return False
    seq = r'(?m)^\s+mov\s+bx,\s*%s\b[^\n]*\n\s+mov\s+al,\s*\[cs:bx\][^\n]*\n\s+out\s+0x80,\s*al\b[^\n]*\n\s+call\s+post_ser\b' % lab.group(1)
    return any(re.search(seq, t) for p, t in src.items() if p.name != 'postcodes.asm')
def used(r):
    if r['label'] == '0' and self_reported(r): return True
    if r['label'] != '0':
        return any(re.search(r'mov\s+si,\s*%s\b' % r['label'], t) and 'post_say' in t for p, t in src_all.items() if p.name != 'postcodes.asm')
    return any(re.search(r'mov\s+al,\s*0x%02X\b[^\n]*\n\s*jmp\s+post_fatal_early' % r['code'], t, re.I) for t in src_all.values())
unw = [r['id'] for r in rows if not used(r)]
check('S6 every table row is WIRED: its label is loaded into SI in a file that calls post_say, or its code is jumped to through post_fatal_early, or (no text in the table) the row reports itself', not unw, f'unwired: {unw}')
own = [r for r in rows if r['label'] == '0' and self_reported(r)]
def doctored(a, b): return {p: re.sub(a, b, t) for p, t in src_all.items()}
for r in own:                                     # RED: each part of the self-report taken away on its own must unwire the row
    lab = re.search(r'(?m)^(pc_\w+):[^\n]*\n(?:\s*;[^\n]*\n)*\s+COND\s+0x%02X\b' % r['code'], asm_text).group(1)
    pre = r'(mov\s+bx,\s*%s\b[^\n]*\n)(\s+mov\s+al,\s*\[cs:bx\][^\n]*\n)(\s+out\s+0x80,\s*al\b[^\n]*\n)(\s+call\s+post_ser\b)' % lab
    reds = {'label not loaded': doctored(pre, r'xor bx, bx\n\2\3\4'), 'no checkpoint': doctored(pre, r'\1\2\4'), 'no serial line': doctored(pre, r'\1\2\3'), 'commented out': doctored(r'(?m)^(.*\bmov\s+bx,\s*%s\b)' % lab, r';\1')}
    missed = [k for k, src in reds.items() if src == src_all or self_reported(r, src)]
    check('RED S6 %s: without its label, its checkpoint, its serial line, or with the code commented out, the row counts as unwired' % r['id'], not missed, f'missed: {missed}')
lit = set()
for p, t in src_all.items():
    for m in re.finditer(r'^\s+POST\s+0x([EF][0-9A-Fa-f])\b', t, re.M): lit.add(int(m.group(1), 16))
    for m in re.finditer(r'mov\s+al,\s*0x([EF][0-9A-Fa-f])\b[^\n]*\n\s*jmp\s+post_fatal_early', t, re.I): lit.add(int(m.group(1), 16))
check('S7 no failure code in the E0h-FFh range is used in the source that is not in the table', lit <= set(by), f'used={sorted(hex(x) for x in lit)} missing={sorted(hex(x) for x in lit - set(by))}')
raw = [(p.name, ln.strip()) for p, t in src_all.items() if p.name not in ('postcodes.asm',) for ln in t.splitlines()
       if re.search(r'call\s+puts', ln) and False]
leaks = []
for p, t in src_all.items():
    lines = t.splitlines()
    for i, ln in enumerate(lines):
        for r in rows:
            if r['label'] != '0' and re.search(r'mov\s+si,\s*%s\b' % r['label'], ln) and p.name != 'postcodes.asm':
                nxt = ' '.join(lines[i + 1:i + 5])
                if 'call puts' in nxt and 'post_say' not in nxt:
                    leaks.append((p.name, i + 1, r['id']))
check('S8 no table message is still printed with a bare "call puts" right after its label is loaded (a path that bypasses the table)', not leaks, f'{leaks}')

# ================================================================================ R: run
img0, syms0 = build((), board=board)
def decode_beeps(ev):
    """ev: [('s', bits), ('D', n), ...] in time order. A beep = speaker on, then the delay that follows; long = 9 units, short = 3 units."""
    L = S = 0
    i = 0
    while i < len(ev):
        if ev[i][0] == 's' and ev[i][1] == 3 and i + 1 < len(ev) and ev[i + 1][0] == 'D':
            n = ev[i + 1][1]
            if n == 9: L += 1
            elif n == 3: S += 1
        i += 1
    return L << 4 | S

def scen(defs=(), faults=(), ram_kb=1280, thorough=False, cmos=None, scan_q=None, a20=None, stop_at_beep=True, kbd_ack=True, max_insn=60_000_000, until_sym='int19', cards=(0x3D4,), p61=None, selftest=None):
    img, syms = build(tuple(defs), board=board)
    m = B1M(img, syms, cmos if cmos is not None else cmos_b1(thorough), ram_kb=ram_kb)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    m.snap = None
    m.kbd_ack = kbd_ack
    for c in cards: m.add_card(c)
    if a20: m.a20_mode = a20
    if scan_q: m.scan_q = list(scan_q)
    if selftest is not None: m.selftest = selftest       # M13: the 8042 ANSWERS AAh with this byte (POST drains the output buffer before AAh since M13 tier B)
    if p61 is not None: m.p61_in = p61
    m.com = bytearray()
    ma = 0xF0000 + syms['post_mirror']
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: m.com.append(uc.reg_read(UC_X86_REG_AX) & 255), None, ma, ma)
    # the beeper: shorten every DLY (patch `mov bx, imm16` to 1 after logging its value) and stop after the first full pattern (the pause D30)
    lo, hi = 0xF0000 + syms['post_fatal'], 0xF0000 + syms['post_fatal'] + 0x90
    cs_ = Cs(CS_ARCH_X86, CS_MODE_16)
    m.dly = {}
    for ins in cs_.disasm(img[syms['post_fatal']:syms['post_fatal'] + 0x90], lo):
        if ins.mnemonic == 'mov' and ins.op_str.startswith('bx, ') and ins.size == 3 and re.fullmatch(r'(0x[0-9a-f]+|\d+)', ins.op_str.split(',')[1].strip()):
            m.dly[ins.address] = int(ins.op_str.split(',')[1].strip(), 0)
    def dly_hook(uc, ad, sz, ud):
        n = m.dly[ad]
        m.ev.append(('D', n))
        uc.mem_write(ad + 1, (1).to_bytes(2, 'little'))
        if n == 30 and stop_at_beep: uc.emu_stop()
    for a in m.dly: m.uc.hook_add(UC_HOOK_CODE, dly_hook, None, a, a)
    for f in faults: f(m)
    fin = 0xF0000 + syms[until_sym]
    cs, ip = m.boot(fin, max_insn=max_insn, max_resets=40)
    m.at = (cs << 4) + ip
    m.syms = syms
    m.in_fatal = lo <= m.at < hi + 0x40 or (0xF0000 + syms['post_fatal'] <= m.at < 0xF0000 + syms['post_fatal'] + 0x90)
    m.reached = m.at == fin
    m.serial = bytes(m.com).decode('latin1')
    m.beeps = decode_beeps([e for e in m.ev])
    m.scr = screen(m)
    return m
def ser_line(code, cls, ident): return f'POSTERR {code:02X} {cls} {ident}'
def sp_events(m): return [e for e in m.ev if e[0] == 's' and e[1] == 3]
# M17 B2-16 (D151, D154-1): a successful POST now ends with ONE short beep at the INT 19h hand-off (after the last checkpoint). Fixture invalidated by an intentional contract change;
# semantic assertion retained (no speaker-on write for any other reason); no acceptance threshold relaxed: the class N rows below judge sp_other(), every speaker-on write except that one.
def sp_other(m):
    ons = [(n, v) for n, v in m.p61log if v & 3 == 3]
    return ons[:-1] if (m.reached and ons and ons[-1][0] == len(m.p80)) else ons

# ---- healthy machine: nothing changes (checkpoints 01..0C, no POSTERR, no beeps, no halt)
mh = scen()
check('R0a healthy cold POST: port-80h trace is exactly 01..0C (the F1b trace), no POSTERR line, no speaker, INT 19h reached', mh.reached and mh.p80 == list(range(1, 0x0D)) and 'POSTERR' not in mh.serial and not sp_other(mh), f'{[hex(x) for x in mh.p80]} reached={mh.reached}')
mb = scen(defs=('-DNO_B3_TABLE',))
check('R0b a healthy machine behaves the same with the table bypassed: identical screen (the banner names the build variant, so compared below line 1) and identical port-80h trace (the table only acts on a failure)', mb.scr.same_cells(mh.scr, skip_rows=1) and mb.p80 == mh.p80, '')

# ---- fatal conditions
# M18 IS-17 (AR-36, D210), 2026-10-26: F2 is now "no answer within the wait". Superseded R1 (M13-M17): "8042 self-test answers 01h: checkpoints end ...,02,F2";
# a wrong value now warns and POST goes on (R1b).
m = scen(faults=(lambda m: setattr(m, 'kbc_status', 0x00),))         # the 8042 never sets output-buffer-full: the self-test is never answered
check('R1 F2 KBC-ST: the 8042 self-test is never answered: checkpoints end ...,02,F2; beeps 1 long + 2 short; halted before any stack; no serial line, no text', m.in_fatal and m.p80[-2:] == [0x02, 0xF2] and m.beeps == 0x12 and 'POSTERR' not in m.serial and not m.reached, f'p80={[hex(x) for x in m.p80]} beeps={m.beeps:02X} at={m.at:X}')
m = scen(selftest=0x01)
check('R1b the 8042 self-test answers 01h: POST goes on to INT 19h (checkpoints 01..0C, no F2), the screen says "Keyboard controller self-test returned 01, carrying on" (M18 IS-17, D210; wording D225, its ending AR-85 D266)', m.reached and 0xF2 not in m.p80 and m.scr.has('Keyboard controller self-test returned 01, carrying on', WARN), f'p80={[hex(x) for x in m.p80]} reached={m.reached}')
def dead_ram(m): m.uc.hook_add(UC_HOOK_MEM_READ, lambda uc, a, ad, sz, v, ud: uc.mem_write(ad, bytes([0xFF]) * sz), None, 0, 0x9FFFF)
m = scen(faults=[dead_ram])
check('R2 F3 RAM-NO: the first KB of base memory reads FFh: checkpoints 01,02,03,F3 (the check is made before the first stack use); beeps 3 short; halted; no text (no video, no stack)', m.in_fatal and m.p80 == [0x01, 0x02, 0x03, 0xF3] and m.beeps == 0x03 and not m.reached, f'p80={[hex(x) for x in m.p80]} beeps={m.beeps:02X} at={m.at:X}')
m = scen(faults=[lambda m: m.stuck(0x20186, clr=0x0080)])
check('R3 F4 RAM-BS: a stuck base-memory bit: checkpoint F4, serial line, screen text, beeps 1 long + 3 short, halted', m.in_fatal and 0xF4 in m.p80 and ser_line(0xF4, 'F', 'RAM-BS') in m.serial and m.scr.has('Base memory fault: system halted', STOP) and m.beeps == 0x13, f'p80={[hex(x) for x in m.p80][-3:]} beeps={m.beeps:02X} ser={m.serial[-120:]!r}')
check('R3b the serial line comes BEFORE the human text of the same condition, on a line of its own', m.serial.index(ser_line(0xF4, 'F', 'RAM-BS')) < m.serial.index('Base memory fault: system halted') and '\r\nPOSTERR F4 F RAM-BS\r\n' in m.serial, '')
# v0.95: with 512 KB this board now starts (tests/test_lowmem.py). The F7h path of a 512 KB board is that of the build without the change, so R4 and R4b are run
# on it; F7h in the build as shipped (a video ROM that leaves too little, the new text) is row F5 of tests/test_lowmem.py.
OLD = '-DM19_NO_LOWMEM'
def small(m): m.uc.mem_unmap(0x80000, 0x20000)
m = scen(defs=(OLD,), faults=[small])
check('R4 F7 RAM-SM: a 512 KB board: checkpoint F7, serial line, text "Base memory is not 640 KB..." (M15 UXP UX-09, M15 UXP2 UX-P-05, CC-T), beeps 1 long + 4 short, halted', m.in_fatal and 0xF7 in m.p80 and ser_line(0xF7, 'F', 'RAM-SM') in m.serial and m.scr.has('Base memory is not 640 KB: system halted. Check the RAM.', STOP) and m.beeps == 0x14, f'p80={[hex(x) for x in m.p80][-3:]} beeps={m.beeps:02X}')
# M17 (review #12, 2026-10-21): the same 512 KB board with NO option ROM at all (a CGA card, nothing in C000-DFFF). The private block 9FC00h does not exist, so the
# option-ROM scan state it holds reads as open bus (FFFFh); before the fix the phase-1 scan never ended and POST sat at checkpoint 09h, silent. R4 cannot see that:
# the harness puts fake_vga at C0000 on every boot.
def no_rom(m): m.fake_vga = lambda: None
m = scen(defs=(OLD,), faults=[small, no_rom], max_insn=80_000_000)
check('R4b F7 RAM-SM with no option ROM (512 KB, CGA, C000-DFFF empty): the scan ends, checkpoint F7, serial line, the text, beeps 1 long + 4 short, halted', m.in_fatal and 0xF7 in m.p80 and ser_line(0xF7, 'F', 'RAM-SM') in m.serial and m.scr.has('Base memory is not 640 KB: system halted. Check the RAM.', STOP) and m.beeps == 0x14, f'p80={[hex(x) for x in m.p80][-3:]} beeps={m.beeps:02X} fatal={m.in_fatal}')
# NMI paths: INT 02h with the latch bits of port 61h forced
def nmi(p61):
    m = scen(until_sym='int19')
    m.p80.clear(); m.ev.clear(); m.com.clear()
    m.p61_in = p61
    m.uc.emu_stop()
    m.uc.reg_write(UC_X86_REG_SS, 0x30); m.uc.reg_write(UC_X86_REG_SP, 0xF0 - 6)
    m.uc.mem_write(0x300 + 0xF0 - 6, (m.stub).to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little') + (2).to_bytes(2, 'little'))
    m.uc.reg_write(UC_X86_REG_CS, 0xF000); m.uc.reg_write(UC_X86_REG_DS, 0x40)
    m.reset_req = False
    try: m.uc.emu_start(0xF0000 + syms0['nmi_int'], 0xF0000 + m.stub, 0, 40_000_000)
    except UcError as e: pass
    m.at = m.uc.reg_read(UC_X86_REG_EIP) + 0xF0000
    m.serial = bytes(m.com).decode('latin1'); m.beeps = decode_beeps(m.ev); m.scr = screen(m)
    return m
m = nmi(0x80)
check('R5 FA NMI-PA: NMI with the parity latch: checkpoint FAh, the parity text, beeps 1 long + 5 short, never returns', 0xFA in m.p80 and m.scr.has('Parity error', STOP) and m.beeps == 0x15 and m.at != 0xF0000 + m.stub, f'p80={[hex(x) for x in m.p80]} beeps={m.beeps:02X}')
m = nmi(0x40)
check('R6 FB NMI-IO: NMI with the I/O channel check latch: checkpoint FBh, the IOCHK text, beeps 1 long + 6 short, never returns', 0xFB in m.p80 and m.scr.has('I/O channel check', STOP) and m.beeps == 0x16 and m.at != 0xF0000 + m.stub, f'p80={[hex(x) for x in m.p80]} beeps={m.beeps:02X}')
m = nmi(0x00)
check('R6b NMI with neither latch (the IRQ13 path calls us like this): returns, no checkpoint, no beep', m.at == 0xF0000 + m.stub and not m.p80 and not sp_events(m), f'at={m.at:X}')

# ---- non-fatal conditions: reported, never halt, never beep
m = scen(faults=[lambda m: m.stuck(0x100000 + 0x10000 + 5 * 128 + 4, set=0x0008)], ram_kb=1280)
check('R7 F5 RAM-EX: a stuck bit in extended memory: checkpoint F5, serial line, text "Extended memory reduced to", POST goes on to INT 19h, NO beeps', m.reached and 0xF5 in m.p80 and ser_line(0xF5, 'N', 'RAM-EX') in m.serial and m.scr.has('Extended memory reduced to 64 KB', WARN) and not sp_other(m), f'p80={[hex(x) for x in m.p80]}')
m = scen(kbd_ack=False)
check('R8 F8 KBD-NA: no keyboard answer: checkpoint F8, serial line, the message, POST goes on, no beeps', m.reached and 0xF8 in m.p80 and ser_line(0xF8, 'N', 'KBD-NA') in m.serial and m.scr.has('Keyboard: no answer', WARN) and not sp_other(m), f'p80={[hex(x) for x in m.p80]} reached={m.reached}')
bad = cmos_b1(); bad[0x10] ^= 0x44
m = scen(cmos=bad)
check('R9 FC CMOS-B: bad CMOS checksum: checkpoint FC, serial line, text, POST goes on, no beeps', m.reached and 0xFC in m.p80 and ser_line(0xFC, 'N', 'CMOS-B') in m.serial and m.scr.has('CMOS check failed', WARN) and not sp_other(m), f'p80={[hex(x) for x in m.p80]}')
blank = bytearray(128)
m = scen(cmos=blank)
check('R10 FD RTC-LP: blank NVR (RTC lost power): checkpoint FD, serial line, text, POST goes on', m.reached and ((0xFD in m.p80 and ser_line(0xFD, 'N', 'RTC-LP') in m.serial and m.scr.has('RTC lost power', WARN)) or (board != 'pb686' and 0xFC in m.p80)), f'p80={[hex(x) for x in m.p80]}')
m = scen(a20='noopen')
check('R11 FE A20-NO: the gate never opens: checkpoint FE, serial line, text, POST goes on', m.reached and 0xFE in m.p80 and ser_line(0xFE, 'N', 'A20-NO') in m.serial and m.scr.has('WILL NOT OPEN', WARN), f'p80={[hex(x) for x in m.p80]} scr={m.scr.text_noattr('failure-detail text for the message only, not an assertion')[600:900].strip()!r}')
m = scen(a20='stuck')
check('R12 E1 A20-ST: the gate ignores the close command: checkpoint E1, serial line, text, POST goes on', m.reached and 0xE1 in m.p80 and ser_line(0xE1, 'N', 'A20-ST') in m.serial and m.scr.has('STUCK OPEN', WARN), f'p80={[hex(x) for x in m.p80]}')

# ---- conditions forced through the one place they all use: post_say with the label (the call site is isolated; the trigger itself is covered elsewhere or could not run)
def say(label, defs=()):
    m = scen(defs=defs)
    m.p80.clear(); m.ev.clear(); m.com.clear()
    uc = m.uc
    uc.reg_write(UC_X86_REG_SI, m.syms[label]); uc.reg_write(UC_X86_REG_DS, 0xF000)
    uc.reg_write(UC_X86_REG_SS, 0x30); uc.reg_write(UC_X86_REG_SP, 0xF0)
    uc.mem_write(0x300 + 0xF0, (m.stub).to_bytes(2, 'little'))
    uc.reg_write(UC_X86_REG_CS, 0xF000)
    try: uc.emu_start(0xF0000 + m.syms['post_say'], 0xF0000 + m.stub, 0, 40_000_000)
    except UcError: pass
    m.returned = uc.reg_read(UC_X86_REG_EIP) == m.stub
    m.serial = bytes(m.com).decode('latin1')
    return m
# D144 (M17 FPS-1, D152/D153, 2026-10-24): fixture invalidated by an intentional contract change; semantic assertion retained; no acceptance threshold relaxed.
# Rows E3h-E6h (the M16 boot-time seek) exist only in the M16 configuration now (-DM17_NO_FPS1, src/core/postcodes.asm); they are forced on that build.
# The FPS-1 rows D1h-D7h that replace them are forced on the default build with the same assertion.
M16_SEEK = (0xE3, 0xE4, 0xE5, 0xE6)
_syms_of = {dd: build(dd, board=board)[1] for dd in ((), ('-DM17_NO_FPS1',))}
for code in (0xE2, 0xE3, 0xE4, 0xE5, 0xE6, 0xE7, 0xE8, 0xE9, 0xEA, 0xF9, 0xD1, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7):
    r = by[code]
    dd = ('-DM17_NO_FPS1',) if code in M16_SEEK else ()
    if r['label'] not in _syms_of[dd]:
        check(f"R13 {code:02X}h {r['id']} through post_say: checkpoint, serial line, returns (class N), no beeps", False, f"label {r['label']} not in the image (defs {dd})"); continue
    m = say(r['label'], dd)
    check(f"R13 {code:02X}h {r['id']} through post_say: checkpoint, serial line, returns (class N), no beeps", m.p80 == [code] and ser_line(code, 'N', r['id']) in m.serial and m.returned and not sp_events(m), f'p80={m.p80} ret={m.returned}')
m = say('s_cmos_ok')
check('R14 a message that is not in the table (the CMOS OK line) goes through post_say as plain text: no checkpoint, no serial line, returns', m.p80 == [] and 'POSTERR' not in m.serial and m.returned, '')

# ---- RED builds: each guard must make its check fail
m = scen(defs=('-DNO_B3_TABLE',), faults=[lambda m: m.stuck(0x20186, clr=0x0080)])
check('RED NO_B3_TABLE: with the table bypassed the base-memory fault has no checkpoint F4, no POSTERR line and no beeps (R3 must FAIL)', not (0xF4 in m.p80 or 'POSTERR' in m.serial or m.beeps), f'p80={[hex(x) for x in m.p80][-3:]} beeps={m.beeps:02X}')
m = scen(defs=('-DBUG_B3_NOSER',), faults=[lambda m: m.stuck(0x20186, clr=0x0080)])
check('RED BUG_B3_NOSER: without post_ser the serial line is missing (R3 must FAIL), the beeps and checkpoint are still there', 'POSTERR' not in m.serial and m.beeps == 0x13 and 0xF4 in m.p80, f'beeps={m.beeps:02X}')
m = scen(defs=('-DBUG_B3_NOBEEP',), faults=[lambda m: m.stuck(0x20186, clr=0x0080)])
check('RED BUG_B3_NOBEEP: a silent speaker: no beep pattern (R3 must FAIL)', m.beeps == 0 and m.in_fatal, f'beeps={m.beeps:02X}')
m = scen(defs=('-DBUG_B3_NOCP',), faults=[lambda m: m.stuck(0x20186, clr=0x0080)])
check('RED BUG_B3_NOCP: no checkpoint written for the condition (R3 must FAIL)', 0xF4 not in m.p80, f'p80={[hex(x) for x in m.p80][-3:]}')
m = scen(defs=(OLD, '-DBUG_B3_FATAL_RETURNS'), faults=[small])
check('RED BUG_B3_FATAL_RETURNS: a fatal condition that returns instead of beeping and halting: R4 must FAIL (no beeps)', m.beeps != 0x14, f'beeps={m.beeps:02X} reached={m.reached}')
m = scen(defs=(OLD, '-DBUG_M17_SCANBOUND'), faults=[small, no_rom], max_insn=80_000_000)
check('RED BUG_M17_SCANBOUND: the scan bound removed (the pre-M17 loop): R4b must FAIL (no F7, POST still at checkpoint 09h)', not m.in_fatal and 0xF7 not in m.p80, f'p80={[hex(x) for x in m.p80][-3:]} fatal={m.in_fatal}')

# ---- could-not-run, said out loud
print('INFO  could-not-run in U (never counted as a pass): the TRIGGER of F9 (option-ROM watchdog; test_m9e W1/W2 run it and show the screen text, R13 above runs the table path), E3-E6 (floppy seek failures; test_m9d N1 runs the triggers, R13 the table path),')
print('INFO    E2 A20 8042 timeout (the model cannot hold IBF low and high at the right times), E7-E9 (CD / Zip not ready: test_m8 drives the INT 19h paths, R13 the table path), EA (INT 18h reached through INT 19h with no device: 86Box row "no boot device"); the beeps are never HEARD (I).')
print(f"RESULT {tally['PASS']} PASS {tally['FAIL']} FAIL")
sys.exit(1 if tally['FAIL'] else 0)
