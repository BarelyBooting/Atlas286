# SPDX-License-Identifier: MIT
"""M17 T-02 (D143, D144 item 4): tools/benchkit/wdread.asm (WDREAD.COM), the read-only whole-drive INT 13h reader for the WD AC280 session.
Evidence label: E (Unicorn 2.x 16-bit CPU model with a fake DOS and a fake INT 13h over a SYNTHETIC disk; no emulated BIOS, no 86Box, no real drive).
Usage: python tests/test_m17_wdread.py          (assembles wdread.asm with the NASM 3.02 at its full path; capstone for the static scan)

The contract (D72 (b), D143 T-02, D144 item 4: "make 'no write path' mechanically provable"):
  A  STATIC, on the ASSEMBLED BINARY (capstone, linear disassembly of the code part, which ends where the data starts):
       every INT 13h is directly preceded by `mov ah, 00h/02h/08h` (or `mov ax, 00xxh/02xxh/08xxh`) and no branch target lands on the INT or between;
       every INT 21h likewise by AH = 40h (write to a handle) or 4Ch (exit); no other INT number, no INT3/INTO/IRET/RETF;
       no IN, OUT, INS, OUTS at all (so no 1F0h-1F7h, 170h-177h, 3F6h either); no far/indirect JMP or CALL (so no INT 13h reachable by a computed path);
       every direct branch lands on an instruction boundary inside the code; the code ends in an unconditional transfer; the file holds no CD 13 byte pair outside the
       INT 13h instructions found; no store to an absolute address inside the code (no self-modification by a fixed address).
  B  A deliberately bad variant of the source for each rule is refused by the scan with that rule (AH=03h, AH computed, AX=03xxh, INT 26h, OUT 1F7h, INT 13h with a
     jump target between mov and int, indirect call, far jump, IRET, INT 25h); the DISKCALL macro itself refuses to assemble AH=03h/05h/06h/07h/0Bh/0Fh.
  C  DYNAMIC (Unicorn): the full 980/10/17 synthetic run, then runs with injected read errors; an INT 13h hook records EVERY AH (and DL) seen; the set must be inside
     {00h, 02h, 08h}, DL always 81h, and no store into the code. The variants with AH=03h and with a computed AH are driven through the same harness and FAIL it.
  D  Behaviour: per-cylinder CRC-32 lines equal zlib's over the synthetic image; the whole-drive CRC equals zlib's over the whole stream (the crc32_combine path);
     a failed sector is 512 zero bytes in the CRC and an E line; a transient track failure retries (R line, AH=00h only after an error); refusals read nothing.
"""
import sys, os, re, struct, zlib, subprocess, tempfile, pathlib, shutil
HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
SRC = ROOT / 'tools' / 'benchkit' / 'wdread.asm'
sys.path.insert(0, str(ROOT / 'tools'))
import toolpaths
NASM = toolpaths.nasm()      # ATLAS_NASM overrides the default (the CI runner has NASM elsewhere)
tally = {'PASS': 0, 'FAIL': 0}
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:400])

# ------------------------------------------------------------------------------------------------------------------------------------------------- build
def assemble(src_text, work, tag):
    """-> (com bytes, code length in bytes, nasm output or None).  Returns (None, 0, error text) when NASM refuses."""
    s = work / (tag + '.asm'); out = work / (tag + '.com'); lst = work / (tag + '.lst')
    s.write_text(src_text, encoding='ascii', newline='\n')
    r = subprocess.run([NASM, '-f', 'bin', '-l', str(lst), '-o', str(out), str(s)], capture_output=True, text=True)
    if r.returncode != 0:
        return None, 0, r.stderr
    com = out.read_bytes()
    m = re.search(r'^\s*\d+\s+([0-9A-F]{8})\s+\S+\s+m_banner\s+db', lst.read_text(), re.M)
    return com, int(m.group(1), 16), None   # the listing address of the first data byte is a file offset (org is not added)

# ------------------------------------------------------------------------------------------------------------------------------------------------- A: the static scan
ALLOW13 = {0x00, 0x02, 0x08}
ALLOW21 = {0x40, 0x4C}
BANNED = {'ljmp', 'lcall', 'lret', 'retf', 'iret', 'iretd', 'in', 'out', 'insb', 'insw', 'insd', 'outsb', 'outsw', 'outsd', 'int3', 'into', 'int1', 'icebp', 'hlt', 'sysenter', 'syscall', 'cli_x'}

def static_scan(com, code_len):
    """-> list of violations (empty = clean).  Capstone linear disassembly of com[:code_len] (address = file offset + 0x100)."""
    from capstone import Cs, CS_ARCH_X86, CS_MODE_16
    from capstone.x86 import X86_OP_REG, X86_OP_IMM, X86_OP_MEM, X86_REG_AH, X86_REG_AX
    from capstone import CS_GRP_JUMP, CS_GRP_CALL, CS_GRP_RET
    v = []
    md = Cs(CS_ARCH_X86, CS_MODE_16); md.detail = True
    ins = list(md.disasm(com[:code_len], 0x100))
    covered = sum(i.size for i in ins)
    if covered != code_len:
        v.append('DECODE: the disassembly covers %d of %d code bytes (undecodable at %#x)' % (covered, code_len, 0x100 + covered))
    addrs = {i.address: k for k, i in enumerate(ins)}
    targets = {}
    n13 = 0
    for k, i in enumerate(ins):
        mn = i.mnemonic.split()[-1]          # capstone may fold a REP prefix into the mnemonic
        if mn in BANNED:
            v.append('BANNED %s at %#x' % (mn, i.address))
        if i.group(CS_GRP_JUMP) or i.group(CS_GRP_CALL):
            op = i.operands[0] if i.operands else None
            if op is None or op.type != X86_OP_IMM:
                v.append('INDIRECT %s %s at %#x' % (mn, i.op_str, i.address))
            else:
                targets.setdefault(op.imm, []).append(i.address)
        if mn == 'int':
            num = i.operands[0].imm if i.operands and i.operands[0].type == X86_OP_IMM else None
            prev = ins[k - 1] if k else None
            allow = ALLOW13 if num == 0x13 else ALLOW21 if num == 0x21 else None
            if allow is None:
                v.append('INT %s at %#x (only 13h and 21h exist in this tool)' % (hex(num) if num is not None else i.op_str, i.address))
                continue
            ok = False
            if prev is not None and prev.mnemonic == 'mov' and len(prev.operands) == 2 and prev.operands[0].type == X86_OP_REG and prev.operands[1].type == X86_OP_IMM:
                if prev.operands[0].reg == X86_REG_AH and prev.operands[1].imm in allow:
                    ok = True
                if prev.operands[0].reg == X86_REG_AX and (prev.operands[1].imm >> 8) in allow:
                    ok = True
            if not ok:
                v.append('INT %02Xh at %#x not directly preceded by a constant AH in %s (previous: %s %s)' % (num, i.address, sorted('%02X' % a for a in allow), prev.mnemonic if prev else '-', prev.op_str if prev else ''))
            if num == 0x13:
                n13 += 1
        # a store to an absolute address inside the code: a read-modify-write or mov whose destination is [abs] with no base and no index
        if len(i.operands) >= 1 and i.operands[0].type == X86_OP_MEM and mn in ('mov', 'add', 'adc', 'sub', 'sbb', 'inc', 'dec', 'not', 'or', 'and', 'xor', 'shl', 'shr', 'rcr', 'rcl', 'xchg', 'neg', 'stosb', 'stosw'):
            m = i.operands[0].mem
            if m.base == 0 and m.index == 0 and 0x100 <= m.disp < 0x100 + code_len:
                v.append('SELF-MODIFY: %s %s at %#x stores into the code' % (mn, i.op_str, i.address))
    for t, frm in sorted(targets.items()):
        if t not in addrs:
            v.append('BRANCH from %s to %#x which is not an instruction boundary in the code' % ([hex(a) for a in frm], t))
        elif ins[addrs[t]].mnemonic == 'int':
            v.append('BRANCH from %s lands on the INT at %#x, skipping the AH load' % ([hex(a) for a in frm], t))
    if ins and not (ins[-1].mnemonic in ('ret', 'jmp')):
        v.append('CODE END: the last code instruction is %s, so execution could run into the data' % ins[-1].mnemonic)
    raw13 = len([m for m in re.finditer(b'\xCD\x13', com)])
    if raw13 != n13:
        v.append('RAW: %d CD 13 byte pairs in the file but %d INT 13h instructions in the code' % (raw13, n13))
    if n13 == 0:
        v.append('NO INT 13h found: the scan has nothing to check (a scan that sees nothing is not a pass)')
    return v

# ------------------------------------------------------------------------------------------------------------------------------------------------- C/D: the Unicorn run
SEG = 0x1000
class FakeDisk:
    """A fake BIOS drive 81h.  Sector content is a pure function of the LBA (the LBA repeated as little-endian dwords), so nothing has to be stored."""
    def __init__(self, C=980, H=10, S=17, drives=2, fail08=False, bad=(), flaky=None, junk=0xEE, status_bad=0x10, status_08=0x07):
        self.C, self.H, self.S, self.drives, self.fail08 = C, H, S, drives, fail08
        self.bad = set(bad)                # LBAs that can never be read: any read covering one fails
        self.flaky = dict(flaky or {})     # (cyl, head) -> number of multi-sector track reads that fail before one succeeds
        self.junk, self.status_bad, self.status_08 = junk, status_bad, status_08
        self.calls = []                    # (AH, DL) of EVERY INT 13h
        self.viol = []
        self.reads = 0
    def lba(self, c, h, s): return (c * self.H + h) * self.S + s - 1
    @staticmethod
    def sector(lba): return struct.pack('<I', lba) * 128
    def total(self): return self.C * self.H * self.S
    def stream(self):
        """the whole drive as the tool must hash it: unreadable sectors are 512 zero bytes"""
        for l in range(self.total()):
            yield bytes(512) if l in self.bad else self.sector(l)
    def cyl_bytes(self, c):
        return b''.join(bytes(512) if l in self.bad else self.sector(l) for l in range(c * self.H * self.S, (c + 1) * self.H * self.S))

def run_com(com, code_len, tail=b'', disk=None, tick0=1000, max_insn=4_000_000_000, tick_step=1):
    """Runs a .COM in Unicorn.  -> dict(out, exit, disk, writes_to_code, insn_ok, dos_viol)"""
    from unicorn import Uc, UC_ARCH_X86, UC_MODE_16, UC_HOOK_INTR, UC_HOOK_MEM_WRITE, UcError
    from unicorn.x86_const import (UC_X86_REG_AX, UC_X86_REG_BX, UC_X86_REG_CX, UC_X86_REG_DX, UC_X86_REG_DS, UC_X86_REG_ES, UC_X86_REG_CS, UC_X86_REG_SS, UC_X86_REG_SP,
                                   UC_X86_REG_EFLAGS)
    disk = disk or FakeDisk()
    uc = Uc(UC_ARCH_X86, UC_MODE_16)
    uc.mem_map(0, 0x100000)
    base = SEG << 4
    uc.mem_write(base + 0x100, com)
    uc.mem_write(base, b'\xCD\x20' + struct.pack('<H', 0x9FFF))
    uc.mem_write(base + 0x80, bytes([len(tail) + 1]) + tail + b'\r')
    uc.mem_write(0x46C, struct.pack('<I', tick0))
    st = {'out': b'', 'exit': None, 'ticks': tick0, 'wr_code': [], 'dos': [], 'unk13': []}
    def setcf(err, ah):
        fl = uc.reg_read(UC_X86_REG_EFLAGS)
        uc.reg_write(UC_X86_REG_EFLAGS, (fl | 1) if err else (fl & ~1))
        ax = uc.reg_read(UC_X86_REG_AX)
        uc.reg_write(UC_X86_REG_AX, (ax & 0x00FF) | (ah << 8))
    def int13(uc):
        ax = uc.reg_read(UC_X86_REG_AX); cx = uc.reg_read(UC_X86_REG_CX); dx = uc.reg_read(UC_X86_REG_DX); bx = uc.reg_read(UC_X86_REG_BX)
        ah, al, dl, dh = ax >> 8, ax & 255, dx & 255, dx >> 8
        disk.calls.append((ah, dl))
        if dl != 0x81:
            disk.viol.append('DL=%02X' % dl)
        if ah == 0x08:
            if disk.fail08 or dl != 0x81:
                setcf(True, disk.status_08); return
            mc = disk.C - 1
            uc.reg_write(UC_X86_REG_CX, ((mc & 255) << 8) | ((mc >> 8) << 6) | disk.S)
            uc.reg_write(UC_X86_REG_DX, ((disk.H - 1) << 8) | disk.drives)
            setcf(False, 0)
        elif ah == 0x00:
            setcf(False, 0)
        elif ah == 0x02:
            disk.reads += 1
            st['ticks'] = (st['ticks'] + tick_step) % 0x1800B0
            uc.mem_write(0x46C, struct.pack('<I', st['ticks']))
            es = uc.reg_read(UC_X86_REG_ES)
            c = ((cx >> 6) & 3) << 8 | (cx >> 8); s = cx & 63; h = dh
            if not (0 <= c < disk.C and h < disk.H and 1 <= s <= disk.S and s + al - 1 <= disk.S and al >= 1):
                disk.viol.append('PARAM c=%d h=%d s=%d n=%d' % (c, h, s, al)); setcf(True, 0x01); return
            phys = (es << 4) + bx
            if (phys & 0xFFFF) + al * 512 > 0x10000:
                disk.viol.append('64K boundary crossed phys=%#x n=%d' % (phys, al))
            l0 = disk.lba(c, h, s)
            fail = any((l0 + i) in disk.bad for i in range(al))
            if not fail and al > 1 and disk.flaky.get((c, h), 0) > 0 and s == 1 and al == disk.S:
                disk.flaky[(c, h)] -= 1; fail = True
            if fail:
                uc.mem_write(phys, bytes([disk.junk]) * (al * 512))     # a failed read leaves garbage behind: the tool must not hash it
                setcf(True, disk.status_bad); return
            uc.mem_write(phys, b''.join(disk.sector(l0 + i) for i in range(al)))
            setcf(False, 0)
        else:
            st['unk13'].append(ah)
            setcf(True, 0x01)               # an unknown or mutating function is refused by the fake BIOS and recorded (the verdict is on the recorded AH values)
    def int21(uc):
        ax = uc.reg_read(UC_X86_REG_AX); ah = ax >> 8
        if ah == 0x40:
            cx = uc.reg_read(UC_X86_REG_CX); bx = uc.reg_read(UC_X86_REG_BX)
            p = (uc.reg_read(UC_X86_REG_DS) << 4) + uc.reg_read(UC_X86_REG_DX)
            if bx != 1: st['dos'].append('write to handle %d' % bx)
            st['out'] += bytes(uc.mem_read(p, cx))
            uc.reg_write(UC_X86_REG_AX, cx)
            fl = uc.reg_read(UC_X86_REG_EFLAGS); uc.reg_write(UC_X86_REG_EFLAGS, fl & ~1)
        elif ah == 0x4C:
            st['exit'] = ax & 255; uc.emu_stop()
        else:
            st['dos'].append('INT 21h AH=%02X' % ah); uc.emu_stop()
    def intr(uc, n, ud):
        if n == 0x13: int13(uc)
        elif n == 0x21: int21(uc)
        else:
            st['dos'].append('INT %02Xh' % n); uc.emu_stop()
    def memw(uc, access, addr, size, value, ud):
        st['wr_code'].append(addr)
    uc.hook_add(UC_HOOK_INTR, intr)
    uc.hook_add(UC_HOOK_MEM_WRITE, memw, None, base + 0x100, base + 0x100 + code_len - 1)
    for r, val in ((UC_X86_REG_DS, SEG), (UC_X86_REG_ES, SEG), (UC_X86_REG_SS, SEG), (UC_X86_REG_SP, 0xFFFE), (UC_X86_REG_CS, SEG)):
        uc.reg_write(r, val)
    try:
        uc.emu_start(base + 0x100, 0, 0, max_insn)
        err = None
    except UcError as e:
        err = str(e)
    return {'uc': uc, 'out': st['out'].decode('latin1'), 'exit': st['exit'], 'disk': disk, 'wr_code': st['wr_code'], 'dos': st['dos'], 'unk13': st['unk13'], 'err': err}

def dyn_verdict(r):
    """the dynamic rule: every AH seen on INT 13h is 00h/02h/08h, DL is 81h, no store into the code, no DOS call but write-to-console and exit.  -> list of violations"""
    v = []
    bad = sorted({ah for ah, dl in r['disk'].calls if ah not in ALLOW13})
    if bad: v.append('AH values outside {00,02,08}: %s' % ['%02X' % a for a in bad])
    v += r['disk'].viol
    if r['wr_code']: v.append('%d stores into the code' % len(r['wr_code']))
    v += r['dos']
    if r['err']: v.append('CPU error: %s' % r['err'])
    return v

def parse(out):
    cs = {}; es_ = []; rs = []; t = None; g = None
    for ln in out.splitlines():
        m = re.match(r'C (\d+) crc=([0-9a-f]{8}) err=(\d+)$', ln)
        if m: cs[int(m.group(1))] = (int(m.group(2), 16), int(m.group(3)))
        m = re.match(r'E (\d+)/(\d+)/(\d+) ah=([0-9a-f]{2})$', ln)
        if m: es_.append(tuple(int(x) for x in m.groups()[:3]) + (int(m.group(4), 16),))
        m = re.match(r'R (\d+)/(\d+) retries=(\d+)$', ln)
        if m: rs.append(tuple(int(x) for x in m.groups()))
        m = re.match(r'T sectors=(\d+) errors=(\d+) crc=([0-9a-f]{8}) ticks=(\d+) secs=(\d+)$', ln)
        if m: t = (int(m.group(1)), int(m.group(2)), int(m.group(3), 16), int(m.group(4)), int(m.group(5)))
        m = re.match(r'G drive=81h cyl=(\d+) heads=(\d+) spt=(\d+) sectors=(\d+) drives=(\d+) override=(no|yes)$', ln)
        if m: g = m.groups()
    return {'C': cs, 'E': es_, 'R': rs, 'T': t, 'G': g}

def expect_crcs(disk):
    return {c: zlib.crc32(disk.cyl_bytes(c)) for c in range(disk.C)}

def whole_crc(disk):
    crc = 0
    for s in disk.stream(): crc = zlib.crc32(s, crc)
    return crc

# ------------------------------------------------------------------------------------------------------------------------------------------------- variants
def variant(text, old, new, count=1):
    assert text.count(old) >= 1, old
    return text.replace(old, new, count)

def main():
    import time
    work = pathlib.Path(tempfile.mkdtemp(prefix='m17wdread-'))
    try:
        base = SRC.read_text(encoding='ascii')
        vr = subprocess.run([NASM, '-v'], capture_output=True, text=True).stdout.strip().splitlines()[0]
        check('B0 NASM at its full path is 3.02 (recorded: %s)' % vr, 'NASM version 3.02' in vr, vr)
        com, clen, err = assemble(base, work, 'good')
        check('B1 wdread.asm assembles (cpu 286)', com is not None and 0 < clen < len(com) and 'cpu 286' in base, (len(com or b''), clen, err))
        if com is None:
            print('RESULT %d PASS %d FAIL' % (tally['PASS'], tally['FAIL'])); return 1

        # ---- A: static scan of the real binary
        v = static_scan(com, clen)
        n13 = len(re.findall(b'\xCD\x13', com))
        check('A1 static scan of the assembled WDREAD.COM is clean (INT 13h sites found: %d, derived from the binary)' % n13, v == [] and n13 >= 3, v)
        # B: bad variants, each refused for its own rule
        diskcall2 = '        DISKCALL 2\n        ret'
        bads = {
            'AH=03h call (write)':          (variant(base, diskcall2, '        mov ah, 3\n        int 0x13\n        ret'), 'not directly preceded by a constant AH'),
            'AH=0Ah computed from memory':  (variant(base, diskcall2, '        mov ah, [rd_n]\n        add ah, 1\n        int 0x13\n        ret'), 'not directly preceded by a constant AH'),
            'AH computed: mov ah,2 ; add':  (variant(base, diskcall2, '        mov ah, 2\n        add ah, 1\n        int 0x13\n        ret'), 'not directly preceded by a constant AH'),
            'AX=0301h write':               (variant(base, diskcall2, '        mov ax, 0x0301\n        int 0x13\n        ret'), 'not directly preceded by a constant AH'),
            'AH=05h format':                (variant(base, diskcall2, '        mov ah, 5\n        int 0x13\n        ret'), 'not directly preceded by a constant AH'),
            'AH=0Bh write long':            (variant(base, diskcall2, '        mov ah, 0x0B\n        int 0x13\n        ret'), 'not directly preceded by a constant AH'),
            'INT 13h with no AH load':      (variant(base, diskcall2, '        int 0x13\n        ret'), 'not directly preceded by a constant AH'),
            'INT 26h absolute write':       (variant(base, 'do_reset:\n        mov dl, DRV', 'do_reset:\n        int 0x26\n        mov dl, DRV'), 'INT 0x26'),
            'INT 25h absolute read':        (variant(base, 'do_reset:\n        mov dl, DRV', 'do_reset:\n        int 0x25\n        mov dl, DRV'), 'INT 0x25'),
            'OUT to 1F7h (ATA command)':    (variant(base, 'do_reset:\n        mov dl, DRV', 'do_reset:\n        mov dx, 0x1F7\n        out dx, al\n        mov dl, DRV'), 'BANNED out'),
            'IN from 3F6h':                 (variant(base, 'do_reset:\n        mov dl, DRV', 'do_reset:\n        mov dx, 0x3F6\n        in al, dx\n        mov dl, DRV'), 'BANNED in'),
            'REP OUTSW to 1F0h':            (variant(base, 'do_reset:\n        mov dl, DRV', 'do_reset:\n        mov dx, 0x1F0\n        rep outsw\n        mov dl, DRV'), 'BANNED outsw'),
            'jump between mov ah and int':  (variant(base, diskcall2, '        mov ah, 2\n        jmp wd_x\n        nop\nwd_x:   int 0x13\n        ret'), 'lands on the INT'),
            'jump onto the INT from elsewhere': (variant(base, diskcall2, '        mov ah, 2\nwd_i:   int 0x13\n        ret\nwd_j:   mov ah, 3\n        jmp wd_i'), 'lands on the INT'),
            'indirect call':                (variant(base, 'do_reset:\n        mov dl, DRV', 'do_reset:\n        call bx\n        mov dl, DRV'), 'INDIRECT call'),
            'indirect jump':                (variant(base, 'do_reset:\n        mov dl, DRV', 'do_reset:\n        jmp bx\n        mov dl, DRV'), 'INDIRECT jmp'),
            'far jump to the BIOS':         (variant(base, 'do_reset:\n        mov dl, DRV', 'do_reset:\n        jmp 0xF000:0xE3FE\n        mov dl, DRV'), 'BANNED ljmp'),
            'IRET':                         (variant(base, 'do_reset:\n        mov dl, DRV', 'do_reset:\n        iret\n        mov dl, DRV'), 'BANNED iret'),
            'INT 21h AH=3Ch (create file)': (variant(base, 'quit:   mov ah, 0x4C', 'quit:   mov ah, 0x3C'), 'INT 21h'),
            'store into own code':          (variant(base, 'do_reset:\n        mov dl, DRV', 'do_reset:\n        mov byte [do_reset], 0x90\n        mov dl, DRV'), 'SELF-MODIFY'),
            'hidden CD 13 in the code':     (variant(base, 'do_reset:\n        mov dl, DRV', 'do_reset:\n        db 0xCD, 0x13\n        mov dl, DRV'), 'not directly preceded'),
        }
        bad_res = {}
        for name, (txt, want) in bads.items():
            c2, l2, e2 = assemble(txt, work, 'bad%d' % len(bad_res))
            if c2 is None:
                bad_res[name] = ('NASM refused', e2.strip()[:200]); continue
            vv = static_scan(c2, l2)
            bad_res[name] = (vv and any(want in x for x in vv), vv[:2])
        for name, (ok, det) in bad_res.items():
            check('B-static RED variant "%s": the scan fails it' % name, ok is True, det)
        # the macro refuses forbidden AH values at build time
        for ahv in (3, 5, 6, 7, 0x0B, 0x0F, 0x0A, 0x0C, 0x42, 0x43):
            c3, l3, e3 = assemble(variant(base, diskcall2, '        DISKCALL %d\n        ret' % ahv), work, 'mac')
            check('B-macro DISKCALL %02Xh does not assemble' % ahv, c3 is None and 'forbidden' in (e3 or ''), (e3 or '')[:100])

        # ---- C/D: dynamic
        t0 = time.time()
        d = FakeDisk()
        r = run_com(com, clen, b'', d)
        p = parse(r['out'])
        el = time.time() - t0
        exp = expect_crcs(d)
        n_match = sum(1 for c in range(d.C) if p['C'].get(c, (None, None))[0] == exp[c])
        check('C1 full 980/10/17 synthetic run (emulated, %.0f s host time): exit 0, 980 C lines, every cylinder CRC equals zlib\'s over the synthetic image' % el,
              r['exit'] == 0 and n_match == 980 and len(p['C']) == 980 and all(e == 0 for _, e in p['C'].values()), (r['exit'], n_match, r['err'], r['out'][:200]))
        wc = whole_crc(d)
        check('C2 totals line: sectors=166600 errors=0, whole-drive CRC-32 equals zlib\'s over the 85,299,200-byte stream (the crc32_combine path)',
              p['T'] is not None and p['T'][:3] == (166600, 0, wc), (p['T'], '%08x' % wc))
        check('C3 geometry line printed first and before any C line; header states reads-only and the zero-fill rule',
              p['G'] == ('980', '10', '17', '166600', '2', 'no') and r['out'].index('G drive=') < r['out'].index('C 0 ') and 'Nothing is ever written' in r['out'] and '512 zero bytes' in r['out'], p['G'])
        calls = d.calls
        check('C4 DYNAMIC: every INT 13h AH seen is 08h once then 02h x 9800 (one per track), AH values %s, DL always 81h' % sorted({'%02X' % a for a, _ in calls}),
              calls[0][0] == 8 and sum(1 for a, _ in calls if a == 2) == 9800 and {a for a, _ in calls} == {8, 2} and dyn_verdict(r) == [], (len(calls), dyn_verdict(r)))
        check('C5 clean run issues no AH=00h reset (reset only after an error) and no R/E line', all(a != 0 for a, _ in calls) and p['E'] == [] and p['R'] == [], '')

        # error runs on a small geometry (/G), several kinds of failure
        small = dict(C=12, H=3, S=17)
        S = small['S']; H = small['H']
        def lba(c, h, s): return (c * H + h) * S + s - 1
        bad1 = {lba(3, 1, 5), lba(3, 1, 6), lba(7, 0, 17), lba(11, 2, 1)}
        d2 = FakeDisk(**small, bad=bad1, flaky={(1, 2): 2, (5, 0): 3})
        r2 = run_com(com, clen, b'/G', d2)
        p2 = parse(r2['out'])
        exp2 = expect_crcs(d2)
        errs_exp = {3: 2, 7: 1, 11: 1}
        check('D1 /G on 12/3/17 with 4 bad sectors and 2 flaky tracks (emulated): exit 1; every cylinder CRC equals zlib\'s with the bad sectors as 512 zero bytes (junk left by the failed reads is not hashed)',
              r2['exit'] == 1 and all(p2['C'].get(c, (None,))[0] == exp2[c] for c in range(12)) and len(p2['C']) == 12, (r2['exit'], r2['out'][-700:]))
        check('D2 err= counts per cylinder, E lines name each failing sector (cyl/head/sec 1-based, ah=10h), nothing else is reported as E',
              {c: e for c, (_, e) in p2['C'].items() if e} == errs_exp and sorted(p2['E']) == sorted([(3, 1, 5, 0x10), (3, 1, 6, 0x10), (7, 0, 17, 0x10), (11, 2, 1, 0x10)]), (p2['E'], {c: e for c, (_, e) in p2['C'].items() if e}))
        check('D3 flaky track (1/2) read after 2 retries is reported R retries=2 with err=0 and the right CRC; (5/0) failing 3 times still reads on the 3rd retry (retries=3)',
              (1, 2, 2) in p2['R'] and (5, 0, 3) in p2['R'] and p2['C'][1][1] == 0 and p2['C'][5][1] == 0, p2['R'])
        check('D4 whole-drive CRC with the failed sectors as zeros equals zlib\'s over that stream; total errors=4',
              p2['T'] is not None and p2['T'][1] == 4 and p2['T'][2] == whole_crc(d2) and p2['T'][0] == 12 * 3 * 17, (p2['T'], '%08x' % whole_crc(d2)))
        resets = sum(1 for a, _ in d2.calls if a == 0)
        check('D5 DYNAMIC with injected errors: AH values seen %s, none outside 00h/02h/08h; AH=00h used only after errors (%d resets: flaky tracks 2+3, three bad tracks 3+2, 3+1, 3+1 = 18)' % (sorted({'%02X' % a for a, _ in d2.calls}), resets),
              dyn_verdict(r2) == [] and resets == 18, (dyn_verdict(r2), resets))
        # a track that fails 4 times (flaky 4) goes sector by sector and then reads fine: no E line, err=0
        d2b = FakeDisk(**small, flaky={(2, 1): 4})
        r2b = run_com(com, clen, b'/G', d2b); p2b = parse(r2b['out'])
        check('D6 a track failing all 4 tries is read sector by sector (17 single-sector reads); the sectors read fine, so no E line, err=0, CRCs equal zlib\'s',
              r2b['exit'] == 0 and p2b['E'] == [] and all(p2b['C'][c][0] == expect_crcs(d2b)[c] for c in range(12)) and sum(1 for a, _ in d2b.calls if a == 2) == 12 * 3 + 3 + 17, (r2b['exit'], sum(1 for a, _ in d2b.calls if a == 2)))
        # refusals
        def refusal(name, disk, tail=b'', expect_exit=2, expect_text=''):
            rr = run_com(com, clen, tail, disk)
            n02 = sum(1 for a, _ in disk.calls if a == 2)
            check('E-refuse %s: exit %d, no INT 13h AH=02h at all, says REFUSED' % (name, expect_exit),
                  rr['exit'] == expect_exit and n02 == 0 and (expect_text in rr['out']) and dyn_verdict(rr) == [], (rr['exit'], n02, rr['out'][-250:]))
            return rr
        refusal('AH=08h fails (drive absent)', FakeDisk(fail08=True), expect_text='REFUSED')
        refusal('only one fixed drive', FakeDisk(drives=1), expect_text='absent')
        refusal('geometry 1024/16/63', FakeDisk(C=1024, H=16, S=63), expect_text='not 980/10/17')
        refusal('geometry 980/10/18', FakeDisk(S=18), expect_text='not 980/10/17')
        refusal('geometry 979/10/17', FakeDisk(C=979), expect_text='not 980/10/17')
        refusal('/G does not excuse an absent drive', FakeDisk(drives=1), b'/G', expect_text='absent')
        rr = refusal('usage: unknown switch', FakeDisk(), b'/W', expect_exit=9, expect_text='usage')
        check('E-usage the usage exit makes no INT 13h call at all', rr['disk'].calls == [], rr['disk'].calls)
        rr = run_com(com, clen, b'/g', FakeDisk(C=5, H=2, S=9))
        check('E-override /g (lowercase) on 5/2/9 reads all 90 sectors, says override=yes', rr['exit'] == 0 and parse(rr['out'])['T'][0] == 90 and 'override=yes' in rr['out'], rr['out'][-200:])
        # tick difference across the midnight wrap
        dm = FakeDisk(C=4, H=1, S=17)
        rm = run_com(com, clen, b'/G', dm, tick0=0x1800B0 - 2, tick_step=1)
        pm = parse(rm['out'])
        check('E-ticks the elapsed ticks are right across the BDA midnight wrap (4 reads, +1 tick each: 4)', pm['T'] is not None and pm['T'][3] == 4, pm['T'])

        # ---- C: the dynamic hook driven both ways with the bad variants
        for name, txt, want in (
            ('AH=03h in the read path', variant(base, diskcall2, '        mov ah, 3\n        int 0x13\n        ret'), 'AH values outside'),
            ('computed AH (read +1 = 03h)', variant(base, diskcall2, '        mov ah, 2\n        add ah, 1\n        int 0x13\n        ret'), 'AH values outside'),
            ('self-modifying store', variant(base, 'do_reset:\n        mov dl, DRV', 'do_reset:\n        mov byte [do_reset], 0x90\n        mov dl, DRV'), 'stores into the code'),
            ('OUT in the run', variant(base, 'do_reset:\n        mov dl, DRV', 'do_reset:\n        int 0x26\n        mov dl, DRV'), 'INT 26h'),
        ):
            c4, l4, e4 = assemble(txt, work, 'dyn')
            rb = run_com(c4, l4, b'/G', FakeDisk(C=4, H=1, S=17, flaky={(0, 0): 1}))
            vv = dyn_verdict(rb)
            check('C-dyn RED variant "%s": the dynamic check fails it' % name, any(want in x for x in vv), vv)
        # good tool through the same verdict is clean (already C4/D5)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print('RESULT %d PASS %d FAIL' % (tally['PASS'], tally['FAIL']))
    return 1 if tally['FAIL'] else 0

if __name__ == '__main__':
    sys.exit(main())
