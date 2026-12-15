# SPDX-License-Identifier: MIT
"""M17 B3-11 (D110, software evidence section 0.4, D154-1 section G): tools/benchkit/handoff.asm (HANDOFF.COM), the A1 hand-off state auditor.
Evidence label: U (Unicorn 2.x 16-bit CPU with a fake DOS and a SOFTWARE model of the AT's 8259A pair, 8254, 8237A status, 8042, port 61h, MC146818, A20 and the
BDA/IVT; no emulated BIOS, no 86Box, no iron). The model is not the hardware: it answers the reads the auditor makes, nothing more.
Usage: python tests/test_m17_handoff.py   (NASM 3.02 by toolpaths; exit 1 on any FAIL)

What it proves (docs/M17-B3-11-AUDITOR.md):
  A  the auditor is a 286 program (cpu 286 in the source, no 386 near Jcc in the binary: the H18 rule) and the card build stages it (mkcard ASM table).
  B  run against a CORRECT hand-off state, built from the contract values below (each with its ruling), every judged item is PASS, the item list is the
     whole list (an item the auditor silently drops is a FAIL here), DMA-MASK is NOMEAS (the 8237A's masks are write-only: never a pass), the last line
     is RESULT NOFAIL and the exit code is 0; with and without a 287.
  C  run against a PLANTED fault, the auditor reports exactly that item FAIL (and only the items the fault reaches), RESULT FAIL, exit 1. The first planted
     fault is the brief's: a mis-set master PIC mask, BCh, the M16 byte (cascade closed). The others drive each judged item once, so no check is untested.
  D  it does not disturb what it measures: OUT only to the allowed (port, value) pairs, the master IMR, the OCW3 selection, the CMOS index, 0000:04F0 and
     the IVT as found at the end, nothing above 1 MB read, no INT other than 21h/11h/12h.
  R  both ways: the -DBUG_AUD_PICM build (master IMR judged against itself) misses the planted BCh, so C1 would fail on it. R2 checks the
     MSW PE judgement in the source (Unicorn runs real mode only); R2a-R2f drive that scan both ways on edited copies of the source.
"""
import sys, re, struct, pathlib, subprocess, tempfile, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import toolpaths

SRC = ROOT / 'tools' / 'benchkit' / 'handoff.asm'
WORK = pathlib.Path(tempfile.gettempdir()) / 'handoff-test'
SEG = 0x1000
tally = collections.Counter()

def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:400])
    return bool(ok)

# ---------------------------------------------------------------------------------------------------------------- the contract (sources: docs/M17-B3-11-AUDITOR.md)
C_PIC_M = 0xB8          # D143 T-04, D145 item 1; tools/m17_changes.json M17_NO_IRQ2CASCADE (floppy builds, both boards)
C_PIC_S_NOFPU = 0xFD    # D145 item 1: slave IRQ9 open always
C_PIC_S_FPU = 0xDD      # D145 item 1: IRQ13 too when a 287 answered
C_PIT0 = 0x36           # src/core/post.asm POST 03h: 36h to 43h (ch0 LSB/MSB, mode 3, binary)
C_PIT1 = 0x14           # 54h to 43h: ch1 LSB, mode 2 (status bits 5-0 = 01 010 0)
C_KBC_CMD = 0x45        # src/core/post.asm M14 B5: 45h before the first key window
C_RTC_A, C_RTC_B = 0x26, 0x02   # src/core/cmos.asm
M16_PIC_M = 0xBC        # the planted fault: the M16 master byte (cascade closed), M17_NO_IRQ2CASCADE's old value

# every item the auditor must print, with whether it is judged (PASS/FAIL) or reported (INFO) or never measurable (NOMEAS)
JUDGED = ['CPU-MSW', 'PIC-M-IMR', 'PIC-S-IMR', 'PIC-M-ISR', 'PIC-S-ISR', 'PIT-0', 'PIT-1', 'DMA-1-REQ', 'DMA-2-REQ', 'KBC-SYS', 'KBC-BUF', 'KBC-CMD', 'A20',
          'P61', 'P61-LATCH', 'P61-REFRESH', 'RTC-A', 'RTC-B', 'CMOS-0F', 'RTC-D', 'BDA-EQUIP', 'BDA-EQ-COM', 'BDA-EQ-LPT', 'BDA-MEM', 'BDA-TICK',
          'IVT-SLAVE', 'IVT-71', 'IVT-75']
INFO = ['PIC-IRR', 'PIT-2', 'DMA-PAGE', 'P61-PARITY', 'RTC-C', 'BDA-INFO', 'IVT-CLASS', 'IVT-RAM', 'IVT-DPT']
NOMEAS = ['DMA-MASK']

# ---------------------------------------------------------------------------------------------------------------- build
_built = {}
def build(defs=()):
    """-> COM bytes, or None and the error text (a missing or broken source is a FAIL of every check that needs it, never a skip)"""
    key = tuple(sorted(defs))
    if key in _built: return _built[key]
    WORK.mkdir(exist_ok=True)
    tag = '_'.join(d.lstrip('-D') for d in key) or 'normal'
    out = WORK / ('HANDOFF-%s.COM' % tag)
    if not SRC.exists():
        _built[key] = (None, 'source %s does not exist' % SRC.relative_to(ROOT)); return _built[key]
    r = subprocess.run([toolpaths.nasm(), '-f', 'bin', *key, str(SRC), '-o', str(out)], capture_output=True, text=True)
    _built[key] = (out.read_bytes(), '') if r.returncode == 0 else (None, 'nasm: ' + r.stdout + r.stderr)
    return _built[key]

# ---------------------------------------------------------------------------------------------------------------- the machine model
IVT_OWNED_F000 = {0x02: 0xE2C3, 0x05: 0xFF54, 0x08: 0xFEA5, 0x09: 0xE987, 0x0A: 0x1234, 0x0E: 0xEF57, 0x10: 0xF065, 0x11: 0xF84D, 0x12: 0xF841,
                  0x13: 0xEC59, 0x14: 0xE739, 0x15: 0xF859, 0x16: 0xE82E, 0x17: 0xEFD2, 0x18: 0x1300, 0x19: 0xE6F2, 0x1A: 0xFE6E, 0x1D: 0xF0A4,
                  0x1E: 0xEFC7, 0x41: 0xE401, 0x46: 0xE401, 0x70: 0x1400, 0x71: 0x1410, 0x75: 0x1420, 0x76: 0x1430}
DOS_SEG = 0x0070
DOS_HOOKS = [0x08, 0x09, 0x13, 0x1B, 0x1E, 0x20, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x29, 0x2A, 0x2E, 0x2F]

class HW:
    """the correct hand-off state by default; a knob plants one fault"""
    def __init__(s, fpu=False, **kn):
        s.fpu = fpu
        s.m_imr = C_PIC_M
        s.s_imr = C_PIC_S_FPU if fpu else C_PIC_S_NOFPU
        s.m_isr = s.s_isr = 0
        s.m_irr, s.s_irr = 0x01, 0x00
        s.sel = {0x20: 'irr', 0xA0: 'irr'}
        s.pit_status = [0x80 | C_PIT0, 0x00 | C_PIT1, 0x40 | 0x36]
        s.latch = [None, None, None]
        s.dma1, s.dma2 = 0x04, 0x00            # TC on ch2 from the floppy boot, no request
        s.pages = {p: 0 for p in (0x81, 0x82, 0x83, 0x87, 0x89, 0x8A, 0x8B, 0x8F)}
        s.kst, s.cmdbyte, s.q = 0x14, C_KBC_CMD, []
        s.a20_open = False
        s.p61, s.refresh = 0x04, True
        s.cmos = bytearray(128); s.cmos[0x0A], s.cmos[0x0B], s.cmos[0x0C], s.cmos[0x0D] = C_RTC_A, C_RTC_B, 0x00, 0x80
        s.cmos[0x0F] = 0x00; s.cmos[0x10] = 0x40
        s.idx = 0x0D
        s.ports_com = [0x3F8, 0x2F8, 0, 0]; s.ports_lpt = [0x378, 0, 0]
        s.base_kb = 639
        s.tick_stopped = False
        s.int11 = s.int12 = None                # None: the service answers the BDA word
        s.ivt_patch = {}
        for k, v in kn.items():
            if not hasattr(s, k): raise KeyError(k)
            setattr(s, k, v)
        s.outs, s.ins, s.viol, s.ints = [], [], [], []
        s.out, s.exit, s.hi_reads, s.reads46c = bytearray(), None, [], 0

    def equip(s):
        n_com = sum(1 for p in s.ports_com if p); n_lpt = sum(1 for p in s.ports_lpt if p)
        return (n_lpt << 14) | (n_com << 9) | 0x20 | (2 if s.fpu else 0) | 0x01
    def ivt(s):
        v = {n: (0xF000, 0xFF53) for n in range(256)}
        v[0x1F] = (0, 0); v[0x43] = (0xF000, 0xFA6E)
        for n, o in IVT_OWNED_F000.items(): v[n] = (0xF000, o)
        for i, n in enumerate(DOS_HOOKS): v[n] = (DOS_SEG, 0x0100 + 8 * i)
        v.update(s.ivt_patch)
        return v

    # ---- ports
    def _in(s, uc, port, size, ud):
        s.ins.append(port)
        if port == 0x21: return s.m_imr
        if port == 0xA1: return s.s_imr
        if port in (0x20, 0xA0):
            isr, irr = (s.m_isr, s.m_irr) if port == 0x20 else (s.s_isr, s.s_irr)
            return isr if s.sel[port] == 'isr' else irr
        if port in (0x40, 0x41, 0x42):
            c = port - 0x40
            if s.latch[c] is None: s.viol.append('PIT %02Xh read with nothing latched' % port); return 0
            v, s.latch[c] = s.latch[c], None; return v
        if port == 0x08: v = s.dma1; s.dma1 &= 0xF0; return v
        if port == 0xD0: v = s.dma2; s.dma2 &= 0xF0; return v
        if port in s.pages: return s.pages[port]
        if port == 0x64: return s.kst | (1 if s.q else 0)
        if port == 0x60: return s.q.pop(0) if s.q else 0x00
        if port == 0x61:
            if s.refresh: s.p61 ^= 0x10
            return s.p61
        if port == 0x71:
            v = s.cmos[s.idx]
            if s.idx == 0x0C: s.cmos[0x0C] = 0
            return v
        s.viol.append('IN from unmodelled port %03Xh' % port); return 0xFF
    def _out(s, uc, port, size, val, ud):
        val &= 0xFF
        s.outs.append((port, val))
        if port in (0x20, 0xA0):
            if val in (0x0A, 0x0B): s.sel[port] = 'isr' if val & 1 else 'irr'
            else: s.viol.append('OUT %02Xh,%02Xh: not an OCW3 read (an EOI or ICW)' % (port, val))
        elif port == 0x21: s.m_imr = val
        elif port == 0x43:
            if val & 0xF0 == 0xE0 and val & 0x0E and not val & 1:
                for c in range(3):
                    if val & (2 << c): s.latch[c] = s.pit_status[c]
            else: s.viol.append('OUT 43h,%02Xh: not a status-only read-back' % val)
        elif port == 0x64:
            if val == 0x20: s.q.append(s.cmdbyte)
            else: s.viol.append('OUT 64h,%02Xh: only 20h is allowed' % val)
        elif port == 0x70:
            if val & 0x80: s.viol.append('OUT 70h,%02Xh: NMI bit set' % val)
            s.idx = val & 0x7F
        else: s.viol.append('OUT %03Xh,%02Xh: port not allowed' % (port, val))

    def on_int(s, uc, n, ud):
        from unicorn.x86_const import UC_X86_REG_AX, UC_X86_REG_BX, UC_X86_REG_CX, UC_X86_REG_DX, UC_X86_REG_DS
        s.ints.append(n)
        ax = uc.reg_read(UC_X86_REG_AX)
        if n == 0x21 and ax >> 8 == 0x40:
            if uc.reg_read(UC_X86_REG_BX) != 1: s.viol.append('INT 21h 40h to handle %d' % uc.reg_read(UC_X86_REG_BX))
            cx = uc.reg_read(UC_X86_REG_CX)
            s.out += bytes(uc.mem_read((uc.reg_read(UC_X86_REG_DS) << 4) + uc.reg_read(UC_X86_REG_DX), cx))
            uc.reg_write(UC_X86_REG_AX, cx)
        elif n == 0x21 and ax >> 8 == 0x4C:
            s.exit = ax & 0xFF; uc.emu_stop()
        elif n == 0x11:
            uc.reg_write(UC_X86_REG_AX, s.equip() if s.int11 is None else s.int11)
        elif n == 0x12:
            uc.reg_write(UC_X86_REG_AX, s.base_kb if s.int12 is None else s.int12)
        else:
            s.viol.append('INT %02Xh AX=%04X' % (n, ax)); uc.emu_stop()

def run(hw, defs=()):
    """runs HANDOFF.COM on the model; -> hw with .text, .lines {id: (verdict, details)}, .order, .exit, .err, .end (state at exit)"""
    from unicorn import Uc, UcError, UC_ARCH_X86, UC_MODE_16, UC_HOOK_INSN, UC_HOOK_INTR, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
    from unicorn.x86_const import (UC_X86_INS_IN, UC_X86_INS_OUT, UC_X86_REG_DS, UC_X86_REG_ES, UC_X86_REG_SS, UC_X86_REG_CS, UC_X86_REG_SP,
                                   UC_X86_REG_EFLAGS)
    com, err = build(defs)
    hw.err, hw.text, hw.lines, hw.order, hw.end = err, '', {}, [], {}
    if com is None: return hw
    uc = Uc(UC_ARCH_X86, UC_MODE_16)
    uc.mem_map(0, 0x110000)
    ivt = hw.ivt()
    uc.mem_write(0, b''.join(struct.pack('<HH', o, sg) for sg, o in (ivt[n] for n in range(256))))
    bda = bytearray(256)
    for i, p in enumerate(hw.ports_com): struct.pack_into('<H', bda, 2 * i, p)
    for i, p in enumerate(hw.ports_lpt): struct.pack_into('<H', bda, 8 + 2 * i, p)
    struct.pack_into('<H', bda, 0x10, hw.equip()); struct.pack_into('<H', bda, 0x13, hw.base_kb)
    struct.pack_into('<HH', bda, 0x1A, 0x1E, 0x1E); struct.pack_into('<I', bda, 0x6C, 0x00012345); struct.pack_into('<H', bda, 0x72, 0x1234)
    bda[0xF0] = 0x5C                                                        # 0000:04F0, the auditor's A20 witness byte
    uc.mem_write(0x400, bytes(bda))
    hw.ivt0, hw.low0 = bytes(uc.mem_read(0, 0x400)), bytes(uc.mem_read(0x4F0, 16))
    uc.mem_write(SEG * 16, b'\xCD\x20' + struct.pack('<H', 0x9FFF)); uc.mem_write(SEG * 16 + 0x80, b'\x00\r')
    uc.mem_write(SEG * 16 + 0x100, com)
    def on_hi_write(uc_, access, addr, size, value, ud):                     # A20 closed: 1 MB + x is x
        if not hw.a20_open: uc_.mem_write(addr - 0x100000, (value & ((1 << (8 * size)) - 1)).to_bytes(size, 'little'))
    def on_hi_read(uc_, access, addr, size, value, ud): hw.hi_reads.append(addr)
    def on_tick(uc_, access, addr, size, value, ud):
        hw.reads46c += 1
        if not hw.tick_stopped and hw.reads46c % 16 == 0:
            t = struct.unpack('<I', bytes(uc_.mem_read(0x46C, 4)))[0] + 1
            uc_.mem_write(0x46C, struct.pack('<I', t & 0xFFFFFFFF))
    uc.hook_add(UC_HOOK_INSN, hw._in, None, 1, 0, UC_X86_INS_IN)
    uc.hook_add(UC_HOOK_INSN, hw._out, None, 1, 0, UC_X86_INS_OUT)
    uc.hook_add(UC_HOOK_INTR, hw.on_int)
    uc.hook_add(UC_HOOK_MEM_WRITE, on_hi_write, None, 0x100000, 0x10FFEF)
    uc.hook_add(UC_HOOK_MEM_READ, on_hi_read, None, 0x100000, 0x10FFFF)
    uc.hook_add(UC_HOOK_MEM_READ, on_tick, None, 0x46C, 0x46D)
    for r, v in ((UC_X86_REG_DS, SEG), (UC_X86_REG_ES, SEG), (UC_X86_REG_SS, SEG), (UC_X86_REG_CS, SEG), (UC_X86_REG_SP, 0xFFFE)): uc.reg_write(r, v)
    uc.reg_write(UC_X86_REG_EFLAGS, 0x202)
    try: uc.emu_start(SEG * 16 + 0x100, 0, 0, 50_000_000)
    except UcError as e: hw.err = 'unicorn: %s' % e
    if hw.exit is None and not hw.err: hw.err = 'no exit (instruction budget spent)'
    hw.text = bytes(hw.out).decode('latin1')
    for l in hw.text.splitlines():
        m = re.match(r'^(PASS  |FAIL  |INFO  |NOMEAS) (\S+) ?(.*)$', l)
        if m:
            hw.order.append(m.group(2))
            if m.group(2) in hw.lines: hw.viol.append('item %s printed twice' % m.group(2))
            hw.lines[m.group(2)] = (m.group(1).strip(), m.group(3))
    res = [l for l in hw.text.splitlines() if l.startswith('RESULT ')]
    hw.result = res[-1] if res else None
    hw.end = dict(m_imr=hw.m_imr, sel=dict(hw.sel), idx=hw.idx, ivt=bytes(uc.mem_read(0, 0x400)), low=bytes(uc.mem_read(0x4F0, 16)))
    return hw

def fails(hw): return sorted(k for k, (v, _) in hw.lines.items() if v == 'FAIL')
def verdicts_ok(hw):
    """every expected item printed once with its kind; nothing unknown"""
    want = set(JUDGED) | set(INFO) | set(NOMEAS)
    probs = ['missing %s' % k for k in sorted(want - set(hw.lines))] + ['unknown item %s' % k for k in sorted(set(hw.lines) - want)]
    for k in INFO:
        if k in hw.lines and hw.lines[k][0] != 'INFO': probs.append('%s is %s, not INFO' % (k, hw.lines[k][0]))
    for k in NOMEAS:
        if k in hw.lines and hw.lines[k][0] != 'NOMEAS': probs.append('%s is %s, not NOMEAS (the 8237A mask is write-only: never a pass)' % (k, hw.lines[k][0]))
    for k in JUDGED:
        if k in hw.lines and hw.lines[k][0] not in ('PASS', 'FAIL'): probs.append('%s is %s, not judged' % (k, hw.lines[k][0]))
    return probs
def undisturbed(hw):
    """D: what the auditor touched is as it found it"""
    p = list(hw.viol)
    if hw.end.get('m_imr') != hw.m_imr0: p.append('master IMR %02X at exit, %02X found' % (hw.end.get('m_imr', -1), hw.m_imr0))
    if hw.end.get('sel') != {0x20: 'irr', 0xA0: 'irr'}: p.append('OCW3 selection at exit %s (IRR expected)' % hw.end.get('sel'))
    if hw.end.get('idx') != 0x0D: p.append('CMOS index at exit %s (0Dh expected)' % hw.end.get('idx'))
    if hw.end.get('ivt') != hw.ivt0: p.append('IVT changed')
    if hw.end.get('low') != hw.low0: p.append('0000:04F0-04FF changed: %s' % hw.end.get('low', b'').hex())
    if hw.hi_reads: p.append('%d reads above 1 MB (first %#x): a parity card could raise IOCHK' % (len(hw.hi_reads), hw.hi_reads[0]))
    if set(hw.ints) - {0x21, 0x11, 0x12}: p.append('INT %s used' % sorted('%02X' % i for i in set(hw.ints) - {0x21, 0x11, 0x12}))
    return p

def go(**kn):
    defs = kn.pop('defs', ())
    hw = HW(**kn); hw.m_imr0 = hw.m_imr
    return run(hw, defs)

# ---------------------------------------------------------------------------------------------------------------- the planted faults: knob -> the items it must turn FAIL
PLANTED = [
    ('C1', 'master PIC mask BCh (the M16 byte, cascade closed): the brief\'s RED', dict(m_imr=M16_PIC_M), ['PIC-M-IMR']),
    ('C2', 'slave mask DDh (IRQ13 open) with no 287 in the equipment word', dict(s_imr=C_PIC_S_FPU), ['PIC-S-IMR']),
    ('C3', 'slave mask FDh with a 287 (IRQ13 left masked)', dict(fpu=True, s_imr=C_PIC_S_NOFPU), ['PIC-S-IMR']),
    ('C4', 'slave mask FFh, IRQ9 closed (M16 without a 287)', dict(s_imr=0xFF), ['PIC-S-IMR']),
    ('C5', 'master ISR bit 0 in service', dict(m_isr=0x01), ['PIC-M-ISR']),
    ('C6', 'slave ISR bit 6 in service', dict(s_isr=0x40), ['PIC-S-ISR']),
    ('C7', 'PIT ch0 in mode 2', dict(pit_status=[0x34, C_PIT1, 0x36]), ['PIT-0']),
    ('C8', 'PIT ch1 in mode 3 (BUG_PIT_CH1)', dict(pit_status=[C_PIT0, 0x16, 0x36]), ['PIT-1']),
    ('C9', 'DMA1 request pending on ch2', dict(dma1=0x40), ['DMA-1-REQ']),
    ('C10', 'DMA2 request pending on ch5', dict(dma2=0x20), ['DMA-2-REQ']),
    ('C11', '8042 system flag clear', dict(kst=0x10), ['KBC-SYS']),
    ('C12', '8042 command byte 44h (IRQ1 off)', dict(cmdbyte=0x44), ['KBC-CMD']),
    ('C13', 'A20 left open', dict(a20_open=True), ['A20']),
    ('C14', 'port 61h IOCHK disabled (bit 3 set)', dict(p61=0x0C), ['P61']),
    ('C15', 'port 61h speaker gate on', dict(p61=0x05), ['P61']),
    ('C16', 'port 61h IOCHK latch set', dict(p61=0x44), ['P61-LATCH']),
    ('C17', 'refresh bit stuck', dict(refresh=False), ['P61-REFRESH']),
    ('C18', 'RTC A rate 0 (no periodic base)', dict(), ['RTC-A']),
    ('C19', 'RTC B periodic interrupt on', dict(), ['RTC-B']),
    ('C20', 'shutdown byte 05h left', dict(), ['CMOS-0F']),
    ('C21', 'RTC D: VRT clear (battery)', dict(), ['RTC-D']),
    ('C22', 'INT 11h disagrees with 40:10', dict(int11=0x0221), ['BDA-EQUIP']),
    ('C23', 'equipment COM count 1 with two ports in the table', dict(), ['BDA-EQ-COM']),
    ('C24', 'equipment LPT count 0 with one port in the table', dict(), ['BDA-EQ-LPT']),
    ('C25', 'INT 12h disagrees with 40:13', dict(int12=640), ['BDA-MEM']),
    ('C26', 'the tick stopped', dict(tick_stopped=True), ['BDA-TICK']),
    ('C27', 'INT 71h into RAM', dict(ivt_patch={0x71: (0x0070, 0x0400)}), ['IVT-SLAVE', 'IVT-71']),
    ('C28', 'INT 75h into an option ROM', dict(ivt_patch={0x75: (0xC800, 0x0010)}), ['IVT-75']),
    ('C29', 'INT 76h into RAM', dict(ivt_patch={0x76: (0x0070, 0x0410)}), ['IVT-SLAVE']),
    ('C30', 'protected mode (MSW PE) cannot be planted in Unicorn real mode: driven by the source scan R2 instead', None, []),
]
CMOS_PLANT = {'C18': (0x0A, 0x20), 'C19': (0x0B, 0x42), 'C20': (0x0F, 0x05), 'C21': (0x0D, 0x00)}

def plant(cid, kn):
    hw = HW(**kn)
    if cid in CMOS_PLANT: hw.cmos[CMOS_PLANT[cid][0]] = CMOS_PLANT[cid][1]
    eq = hw.equip
    if cid == 'C23': hw.equip = lambda: eq() & ~0x0E00 | (1 << 9)
    if cid == 'C24': hw.equip = lambda: eq() & ~0xC000
    hw.m_imr0 = hw.m_imr
    return run(hw)

def _imm(t):
    t = t.strip().lower()
    try:
        return int(t[:-1], 16) if t.endswith('h') else int(t, 0)
    except ValueError:
        return None

_AL_WRITERS = {'lodsb', 'lodsw', 'xlat', 'xlatb', 'cbw', 'cwd', 'lahf', 'aaa', 'aas', 'daa', 'das', 'aam', 'aad', 'mul', 'imul', 'div', 'idiv', 'in', 'pop', 'xchg'}

def msw_scan(text):
    """R2: the t_cpu block (label t_cpu: to the first jmp chk) reads the MSW with SMSW AX, then hands chk AL untouched, mask BL = 01h and
    expected AH = 00h, with no preprocessor conditional inside the block. Returns (ok, reason)."""
    lines = text.splitlines()
    start = next((i for i, l in enumerate(lines) if re.match(r'\s*t_cpu\s*:', l, re.I)), None)
    if start is None:
        return False, 'no t_cpu: label'
    ins = []
    for l in lines[start:]:
        l = l.split(';')[0].strip()
        if l.startswith('%'):
            return False, 'preprocessor line in the block: %r' % l
        l = re.sub(r'^\s*[A-Za-z_.][\w.]*\s*:', '', l, count=1).strip().lower()
        if not l:
            continue
        ins.append(re.sub(r'\s+', ' ', l))
        if re.match(r'jmp (short )?chk$', ins[-1]):
            break
    else:
        return False, 'no jmp chk after t_cpu:'
    if ins.count('smsw ax') != 1:
        return False, 'smsw ax appears %d times in the block' % ins.count('smsw ax')
    after = ins[ins.index('smsw ax') + 1:-1]
    bl = ah = None
    for i in after:
        mn, _, ops = i.partition(' ')
        dst = [o.strip() for o in ops.split(',')]
        if mn in _AL_WRITERS or (dst and dst[0] in ('al', 'ax', 'eax')):
            return False, 'AL written after SMSW: %r' % i
        if mn == 'mov' and len(dst) == 2 and dst[0] == 'bl':
            bl = _imm(dst[1])
        elif mn == 'mov' and len(dst) == 2 and dst[0] == 'ah':
            ah = _imm(dst[1])
        elif dst and dst[0] in ('bl', 'bx', 'ebx', 'ah'):
            return False, 'mask or expected value written other than by mov imm: %r' % i
    if bl != 0x01 or ah != 0x00:
        return False, 'mask BL=%r expected AH=%r (want 01h, 00h)' % (bl, ah)
    return True, 'smsw ax; mask 01h; expected 00h'

# ---------------------------------------------------------------------------------------------------------------- the checks
def main():
    try:
        import unicorn  # noqa: F401
    except ImportError:
        print('COULD-NOT-RUN: unicorn is not installed'); return 2
    com, err = build()
    # ---- A
    src = SRC.read_text(errors='replace') if SRC.exists() else ''
    check('A1', any(l.strip().lower().startswith('cpu 286') for l in src.splitlines()), 'cpu 286 in %s' % SRC.name)
    jcc = [i + 0x100 for i in range(len(com) - 1) if com[i] == 0x0F and 0x80 <= com[i + 1] <= 0x8F] if com else None
    check('A2', com is not None and not jcc, err or 'near Jcc at %s' % jcc)
    mk = (ROOT / 'tools' / 'benchkit' / 'mkcard.py').read_text()
    m = re.search(r"^ASM = \{(.*?)\}", mk, re.S | re.M)
    check('A3', bool(m) and "'HANDOFF.COM': 'handoff.asm'" in m.group(1), 'mkcard.py ASM table stages HANDOFF.COM')
    check('A4', com is not None and len(com) <= 8192, 'size %s bytes (a COM program, at most 8 KB)' % (len(com) if com else '-'))
    # ---- B: the correct state, without and with a 287
    for cid, fpu in (('B1', False), ('B2', True)):
        hw = go(fpu=fpu)
        probs = verdicts_ok(hw)
        check(cid + 'a', not hw.err and not fails(hw), 'correct hand-off (287 %s): FAIL items %s %s' % (fpu, fails(hw), hw.err or ''))
        check(cid + 'b', not hw.err and not probs, 'every item printed with its kind: %s' % (probs or 'ok'))
        check(cid + 'c', hw.exit == 0 and hw.result is not None and hw.result.startswith('RESULT NOFAIL') and '1 NOMEAS' in hw.result,
              'exit %s, %r' % (hw.exit, hw.result))
        check(cid + 'd', not hw.err and not undisturbed(hw), 'undisturbed: %s' % (undisturbed(hw) or 'ok'))
        if cid == 'B1':
            want = {'PIC-M-IMR': 'got=%02X exp=%02X' % (C_PIC_M, C_PIC_M), 'PIC-S-IMR': 'got=%02X exp=%02X' % (C_PIC_S_NOFPU, C_PIC_S_NOFPU),
                    'KBC-CMD': 'got=%02X exp=%02X' % (C_KBC_CMD, C_KBC_CMD), 'BDA-MEM': '40:13=639 INT12=639'}
            bad = {k: hw.lines.get(k) for k, v in want.items() if not (k in hw.lines and hw.lines[k][1].startswith(v))}
            check('B1e', not hw.err and not bad, 'the measured values are printed: %s' % (bad or 'ok'))
        if cid == 'B2':
            check('B2e', hw.lines.get('PIC-S-IMR', ('', ''))[1].startswith('got=%02X exp=%02X' % (C_PIC_S_FPU, C_PIC_S_FPU)), str(hw.lines.get('PIC-S-IMR')))
    # ---- C: each planted fault is reported where it is, and nowhere else
    for cid, what, kn, items in PLANTED:
        if kn is None:
            continue
        hw = plant(cid, kn)
        f = fails(hw)
        check(cid, not hw.err and f == sorted(items) and hw.exit == 1 and (hw.result or '').startswith('RESULT FAIL') and not undisturbed(hw),
              '%s: FAIL items %s (want %s), exit %s, %r %s %s' % (what, f, sorted(items), hw.exit, hw.result, undisturbed(hw) or '', hw.err or ''))
    # the 8042 output buffer already full: nothing taken, the command byte NOMEAS, and the buffer item FAIL
    hw = go(q=[0x1C])
    check('C31', not hw.err and fails(hw) == ['KBC-BUF'] and hw.lines.get('KBC-CMD', ('',))[0] == 'NOMEAS' and hw.q == [0x1C] and not undisturbed(hw),
          'OBF full: FAIL %s, KBC-CMD %s, queue %s' % (fails(hw), hw.lines.get('KBC-CMD'), hw.q))
    # ---- R: both ways
    hw = go(m_imr=M16_PIC_M, defs=('-DBUG_AUD_PICM',))
    check('R1', not hw.err and 'PIC-M-IMR' in hw.lines and 'PIC-M-IMR' not in fails(hw),
          'the BUG_AUD_PICM build misses the planted BCh (so C1 is what catches it): FAIL items %s %s' % (fails(hw), hw.err or ''))
    ok, why = msw_scan(src)
    check('R2', ok, 'CPU-MSW judges PE (bit 0) of SMSW (source scan: Unicorn cannot run this program in protected mode): %s' % why)
    # R2 driven both ways: each fixture is the real source with one edit; the edit must apply, and the scan must give the stated verdict
    cpu_line = 't_cpu:  smsw ax\n'
    fixtures = (
        ('R2a', 'label on its own line', cpu_line, 't_cpu:\n        smsw ax\n', True),
        ('R2b', 'mask FEh (every MSW bit but PE)', '        mov bl, 0x01\n        mov ah, 0x00\n        mov si, id_msw', '        mov bl, 0xFE\n        mov ah, 0x00\n        mov si, id_msw', False),
        ('R2c', 'PE expected set', '        mov ah, 0x00\n        mov si, id_msw', '        mov ah, 0x01\n        mov si, id_msw', False),
        ('R2d', 'MSW never read (mov ax, 0)', cpu_line, 't_cpu:  mov ax, 0\n', False),
        ('R2e', 'AL cleared after SMSW', cpu_line, cpu_line + '        xor al, al\n', False),
        ('R2f', 'SMSW only under %ifdef', cpu_line, 't_cpu:\n%ifdef NEVER\n        smsw ax\n%endif\n', False),
    )
    for fid, what, old, new, want in fixtures:
        applied = old in src
        got, why = msw_scan(src.replace(old, new, 1)) if applied else (None, 'fixture edit did not apply')
        check(fid, applied and got == want, '%s: scan says %s (want %s): %s' % (what, got, want, why))
    print('\n%d PASS, %d FAIL' % (tally['PASS'], tally['FAIL']))
    return 1 if tally['FAIL'] else 0

if __name__ == '__main__':
    sys.exit(main())
