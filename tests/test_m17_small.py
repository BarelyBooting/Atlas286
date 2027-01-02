# SPDX-License-Identifier: MIT
"""M17 T2-4 (D121): small missing Unicorn checks (evidence label U: a model of the CPU, RAM, an ATA disk and the 8042; not 86Box, not iron).
    python tests/test_m17_small.py [pb686|86box-neat|both]

Rows (both boards; each RED is either an existing BUG_ switch or a copy of the built image patched in memory; the worktree's src is never touched):
  L1  LOADALL area: from INT 19h's entry (the handoff) through the boot-sector load and a sweep of the services afterwards (INT 02h, 08h, 09h, 10h, 11h, 12h,
      13h, 14h, 15h 88h/C0h/24h/87h with its CPU reset, 16h, 17h, 1Ah), nothing writes 0000:0800-0865.  INFO: what POST left there (the CMOS shadow SHB = 0800h
      and the probe map live there DURING POST; that is allowed, the area is the OS's after the handoff)
      RED L1-R: int12 patched to store AX at 0040:0400 (= 0000:0800)
  M22 INT 15h 88h reads CMOS 30h/31h, not 17h/18h: (a) after POST on a 4 MB board 17h/18h are set to another value: 88h still returns 30h/31h;
      (b) stale 17h/18h AND 30h/31h before POST: after POST both pairs and 88h are the measured size
      RED M22-R: 88h's `mov al, 0B1h` / `mov al, 0B0h` patched to 98h / 97h (it reads 18h/17h)
  M34 INT 15h C0h returns ES:BX = the segment of the ROM (F000) : cfg_table, whatever ES and DS the caller had, AH = 0, CF = 0, and the 10 bytes there are the table
      RED M34-R1: `push cs; pop es` patched to `push ds; pop es`;  M34-R2: patched to two NOPs (ES stays the caller's)
  M24 a stack-hungry option ROM at C800 (phase 2) that pushes 1 KB and checks it back: it runs, its stack survives, SS:SP at its entry leaves at least 1 KB above
      0A60h (src/core/ivt.asm: POST's stack 0000:1000 grows down through 0A60h-0FFFh, above the monitor variables 0A00h-0A5Fh), the IVT, the BDA and 0A00h-0A5Fh
      are the same at its return as at its entry, POST reaches INT 19h.  INFO: the measured headroom, and what a 2 KB ROM reaches.
      RED M24-R: -DBUG_IVT_NOMOVE (the pre-M12 POST stack 0030:0100 inside the IVT)
      D125 (2026-10-22): the headroom is checked against a documented MINIMUM, M24_MIN_HEADROOM = 1 KB (measured 1436 bytes, entry SP 0FFCh), not the measured number.
      RED M24-R2: every `mov sp, 1000h` (POST_SP) in a copy of the image moved to 0E00h, so the headroom is 924 bytes
  M25 (D125) a 2 KB ROM at C800 overwrites the CMOS shadow at 0800h (precondition, measured), then Setup is opened (as Del does, on POST's stack), floppy A: is edited and
      saved: the saved CMOS 0Eh-3Fh equals the same run with a 2-byte ROM.  RED M25-R: setup_main's `call cmos_load` -> NOPs (Setup works on the overwritten shadow):
      fails with the 2 KB ROM and passes with the control ROM, so the deep ROM is what exposes it
  M26 (D125) a 2 KB ROM overwrites the monitor variables 0A00h-0A5Fh (precondition, measured), then mon_window gets the handshake, `sum`, `boot`: the monitor answers,
      returns to POST, and MB_BAD (load not verified) is 0.  RED M26-R1: mon_run's `mov byte [MB_BAD], 0` -> NOPs (fails with the 2 KB ROM, passes with the control);
      M26-R2: mon_run's save of POST's SS:SP -> NOPs (the monitor cannot return)
NOT REPEATED HERE (already in the tree, with their own REDs): zero-length option ROM = tests/test_m15_oromcln.py R5a/R5b (BUG_M15_OROMCLN_ZLEN); a ROM that
returns with IF clear = R6a/R6b (BUG_M15_OROMCLN_NOCLI / _NOSTI): POST runs CLI after every return and enters the next ROM with STI (src/core/post.asm .back,
"M15 OROMCLN (edge case 61)"; contract docs/M15-GROUP-CONTRACTS-2026-10-13.md OR-R6).  CMOS century byte 32h: the m17 ROM lane's.
Exit 1 on a FAIL or a RED not caught; 2 on COULD-NOT-RUN only."""
import sys, time, pathlib, collections, subprocess, tempfile, shutil
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests'))
from harness import *
from memmodel import B1M, cmos_b1
from ata_model import AtaDev, AtaIde

BOARDS = ('pb686', '86box-neat')
args = sys.argv[1:]
boards = [a for a in args if a in BOARDS] or list(BOARDS)
tally = collections.Counter()
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:400])
def red(name, failed, msg=''):
    tally['PASS' if failed else 'FAIL'] += 1
    print('PASS RED' if failed else 'FAIL RED NOT CAUGHT', name, '|', str(msg)[:400])
def cnr(name, why):
    tally['CNR'] += 1
    print('COULD-NOT-RUN', name, '|', why)
def info(name, msg=''): print('INFO', name, '|', str(msg)[:400])
def rd(m, a, n=2): return int.from_bytes(m.mem(a, n), 'little')
LA = (0x800, 0x865)          # the LOADALL area, inclusive


def patched(img, lo, hi, old, new):
    seg = bytes(img[lo:hi]); i = seg.find(old)
    if i < 0 or seg.find(old, i + 1) >= 0: return None
    b = bytearray(img); b[lo + i:lo + i + len(new)] = new
    return bytes(b)


def machine(img, syms, ram_kb=640, ide=None, extra=()):
    m = B1M(img, syms, cmos_b1(), ram_kb=ram_kb, poison=ram_kb <= 4096)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], b'\xC3')
    m.add_card(0x3D4); m.ide = ide; m.extra = list(extra)
    return m


def boot_disk(sectors=4096):
    b = bytearray(sectors * 512); b[0:8] = b'T24DISK0'; b[0x1FE:0x200] = b'\x55\xAA'
    return AtaDev(sectors, lba=True, model='T24 TEST DISK', serial='T240001', content=bytes(b))


# ------------------------------------------------------------------------------------------------ L1 LOADALL area
def go87(m, words=16):
    """INT 15h 87h, words from 2 0000h to 11 0000h; returns to 0000:5200 (HLT); follows the CPU reset of the return. -> (back, moved)"""
    RET, TB = 0x5200, 0x9000
    def desc(limit, base): return limit.to_bytes(2, 'little') + (base & 0xFFFF).to_bytes(2, 'little') + bytes([base >> 16 & 255, 0x93, 0, 0])
    m.uc.mem_write(TB, bytes(16) + desc(words * 2 - 1, 0x20000) + desc(words * 2 - 1, 0x110000) + bytes(16))
    m.uc.mem_write(0x20000, bytes((i * 5 + 3) & 255 for i in range(words * 2))); m.uc.mem_write(0x110000, bytes(words * 2))
    m.uc.mem_write(RET, b'\xF4')
    uc = m.uc
    for r, v in ((UC_X86_REG_AX, 0x8700), (UC_X86_REG_CX, words), (UC_X86_REG_ES, 0), (UC_X86_REG_SI, TB), (UC_X86_REG_DS, 0x40), (UC_X86_REG_SS, 0x30), (UC_X86_REG_SP, 0xFA), (UC_X86_REG_CS, 0xF000)):
        uc.reg_write(r, v)
    uc.mem_write(0x3FA, RET.to_bytes(2, 'little') + (0).to_bytes(2, 'little') + (0x202).to_bytes(2, 'little'))
    uc.reg_write(UC_X86_REG_EFLAGS, 2)
    pc = 0xF0000 + rd(m, 0x15 * 4); n = 0
    while n < 4:
        m.reset_req = False
        uc.emu_start(pc, RET, 0, 6_000_000)
        if m.reset_req: m.reset(); pc = 0xFFFF0; n += 1; continue
        break
    back = (uc.reg_read(UC_X86_REG_CS) << 4) + uc.reg_read(UC_X86_REG_EIP) == RET
    return back, m.mem(0x110000, words * 2) == m.mem(0x20000, words * 2)


SERVICES = [('INT 10h AH=0Eh teletype', 0x10, dict(ax=0x0E41)), ('INT 10h AH=02h cursor', 0x10, dict(ax=0x0200, dx=0x0505)), ('INT 10h AH=06h scroll', 0x10, dict(ax=0x0601, cx=0, dx=0x184F, bx=0x0700)),
            ('INT 10h AH=0Fh', 0x10, dict(ax=0x0F00)), ('INT 11h', 0x11, {}), ('INT 12h', 0x12, {}),
            ('INT 13h AH=00h DL=80h', 0x13, dict(ax=0x0000, dx=0x0080)), ('INT 13h AH=08h DL=80h', 0x13, dict(ax=0x0800, dx=0x0080)),
            ('INT 13h AH=02h read 1 sector DL=80h', 0x13, dict(ax=0x0201, cx=0x0001, dx=0x0080, bx=0x7E00, es=0)), ('INT 13h AH=15h DL=80h', 0x13, dict(ax=0x1500, dx=0x0080)),
            ('INT 13h AH=01h DL=00h', 0x13, dict(ax=0x0100, dx=0)), ('INT 14h AH=03h', 0x14, dict(ax=0x0300)), ('INT 15h AH=88h', 0x15, dict(ax=0x8800)),
            ('INT 15h AH=C0h', 0x15, dict(ax=0xC000)), ('INT 15h AX=2402h', 0x15, dict(ax=0x2402)), ('INT 16h AH=01h', 0x16, dict(ax=0x0100)), ('INT 16h AH=02h', 0x16, dict(ax=0x0200)),
            ('INT 17h AH=02h', 0x17, dict(ax=0x0200)), ('INT 1Ah AH=00h', 0x1A, dict(ax=0)), ('INT 1Ah AH=02h', 0x1A, dict(ax=0x0200)), ('INT 1Ah AH=04h', 0x1A, dict(ax=0x0400)),
            ('INT 08h tick', 0x08, {}), ('INT 08h tick', 0x08, {}), ('INT 09h key A make', 0x09, {}), ('INT 09h key A break', 0x09, {}), ('INT 16h AH=00h', 0x16, dict(ax=0)), ('INT 02h no latch', 0x02, {})]


def l1(img, syms):
    """-> (reached the boot sector, writes [(addr, size, value, cs, ip)] into the area from INT 19h on, services run, 87h result, area at the handoff)"""
    m = machine(img, syms, ram_kb=2048, ide=AtaIde(master=boot_disk()))
    st = {'armed': False, 'w': []}
    a19 = 0xF0000 + syms['int19']
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, a, sz, ud: st.__setitem__('armed', True), None, a19, a19)
    def w(uc, access, a, size, value, ud):
        if st['armed']: st['w'].append((a, size, value & ((1 << 8 * size) - 1), uc.reg_read(UC_X86_REG_CS), uc.reg_read(UC_X86_REG_EIP)))
    m.uc.hook_add(UC_HOOK_MEM_WRITE, w, None, LA[0], LA[1])
    cs, ip = m.boot(0x7C00, max_insn=150_000_000, max_resets=40)
    reached = (cs << 4) + ip == 0x7C00 and st['armed']
    at_handoff = m.mem(LA[0], LA[1] - LA[0] + 1)
    ran = []
    if reached:
        for name, n, kw in SERVICES:
            if n == 0x09: m.scan_q = [0x1E] if 'make' in name else [0x9E]
            try: m.int(n, max_insn=3_000_000, **kw); ran.append(name)
            except UcError as e: ran.append(name + ' (fault %s)' % e)
        try: r87 = go87(m)
        except UcError as e: r87 = ('fault %s' % e, False)
    else: r87 = (None, None)
    return reached, st['w'], ran, r87, at_handoff


def int12_writer(img, syms):
    """the RED: int12 = push 40h / pop ds / mov ax,[13h] / mov [400h],ax / iret (10 bytes; the handler is 11)"""
    b = bytearray(img); a = syms['int12']
    code = bytes([0x6A, 0x40, 0x1F, 0xA1, 0x13, 0x00, 0xA3, 0x00, 0x04, 0xCF])
    if syms['int15'] - a < len(code): return None
    b[a:a + len(code)] = code
    return bytes(b)


# ------------------------------------------------------------------------------------------------ M22 / M34
def posted(img, syms, ram_kb=4096, cmos=None):
    m = machine(img, syms, ram_kb=ram_kb)
    if cmos is not None: m.cmos[:] = cmos
    cs, ip = m.boot(0xF0000 + syms['int19'], max_insn=150_000_000, max_resets=40)
    m.reached = (cs, ip) == (0xF000, syms['int19'])
    return m


def m22(img, syms):
    """-> (ok_a, ev_a, ok_b, ev_b)"""
    m = posted(img, syms)
    want = 4096 - 1024
    c = m.cmos
    c30 = c[0x30] | c[0x31] << 8
    other = 0x0100 if want != 0x0100 else 0x0200
    c[0x17], c[0x18] = other & 255, other >> 8; fix_sums(c)
    r = m.int(0x15, ax=0x8800)
    ok_a = m.reached and c30 == want and r['ax'] == want and not r['fl'] & 1
    ev_a = 'reached=%s 30h/31h=%d 17h/18h set to %d after POST, 88h AX=%d CF=%d' % (m.reached, c30, other, r['ax'], r['fl'] & 1)
    pre = cmos_b1(); pre[0x17], pre[0x18] = 0x00, 0x02; pre[0x30], pre[0x31] = 0x00, 0x04; fix_sums(pre)     # stale: 512 KB / 1024 KB
    m = posted(img, syms, cmos=pre)
    c = m.cmos; r = m.int(0x15, ax=0x8800)
    v17, v30 = c[0x17] | c[0x18] << 8, c[0x30] | c[0x31] << 8
    ok_b = m.reached and v17 == v30 == r['ax'] == want
    ev_b = 'stale 17h/18h=512 30h/31h=1024 before POST; after: 17h/18h=%d 30h/31h=%d 88h AX=%d' % (v17, v30, r['ax'])
    return ok_a, ev_a, ok_b, ev_b


def m34(m, img, syms):
    from unicorn.x86_const import UC_X86_REG_ES
    r = m.int(0x15, ax=0xC000, es=0x1234, ds=0x40)
    es = m.uc.reg_read(UC_X86_REG_ES)
    t = syms['cfg_table']
    tbl = m.mem((es << 4) + r['bx'], 10)
    ok = es == 0xF000 and r['bx'] == t and r['ax'] >> 8 == 0 and not r['fl'] & 1 and tbl == bytes(img[t:t + 10])
    return ok, 'ES:BX=%04X:%04X (want F000:%04X) AH=%02X CF=%d table=%s' % (es, r['bx'], t, r['ax'] >> 8, r['fl'] & 1, tbl.hex())


# ------------------------------------------------------------------------------------------------ M24 stack-hungry option ROM
def asm(src):
    d = tempfile.mkdtemp(prefix='t24-')
    try:
        p = pathlib.Path(d) / 's.asm'; p.write_text('bits 16\ncpu 286\norg 0\n' + src)
        subprocess.run([NASM, '-f', 'bin', '-o', str(pathlib.Path(d) / 's.bin'), str(p)], check=True)
        return (pathlib.Path(d) / 's.bin').read_bytes()
    finally: shutil.rmtree(d, ignore_errors=True)


def hungry_rom(depth):
    w = depth // 2
    body = f'''
        push ds
        xor ax, ax
        mov ds, ax
        mov [0x4F2], sp
        mov [0x4F4], ss
        mov cx, {w}
.p:     mov ax, cx
        xor ax, 0xA5C3
        push ax
        loop .p
        xor bx, bx
        mov cx, 1
.q:     pop ax
        xor ax, 0xA5C3
        cmp ax, cx
        je .ok
        inc bx
.ok:    inc cx
        cmp cx, {w + 1}
        jne .q
        mov [0x4F6], bx
        inc byte [0x4F0]
        pop ds
        retf
'''
    b = bytearray(asm('db 0x55, 0xAA, 2\n' + body).ljust(1024, b'\0'))
    b[-1] = 0; b[-1] = (-sum(b)) & 255
    return bytes(b)


def m24(img, syms, depth):
    rom = hungry_rom(depth)
    m = machine(img, syms, extra=[(0xC8000, rom)])
    snaps = {}
    def area(): return m.mem(0, 0x400), m.mem(0x400, 0x100), m.mem(0xA00, 0x60)
    def at_entry(uc, a, sz, ud):
        if 'in' not in snaps: snaps['in'] = area(); snaps['sssp'] = (uc.reg_read(UC_X86_REG_SS), uc.reg_read(UC_X86_REG_SP))
    def at_back(uc, a, sz, ud):
        if 'in' in snaps and 'out' not in snaps: snaps['out'] = area()
    m.uc.hook_add(UC_HOOK_CODE, at_entry, None, 0xC8003, 0xC8003)
    b = 0xF0000 + syms['entry.back']
    m.uc.hook_add(UC_HOOK_CODE, at_back, None, b, b)
    cs, ip = m.boot(0xF0000 + syms['int19'], max_insn=150_000_000, max_resets=40)
    reached = (cs, ip) == (0xF000, syms['int19'])
    ran, bad = m.mem(0x4F0, 1)[0], rd(m, 0x4F6)
    if 'in' not in snaps or 'out' not in snaps: return dict(reached=reached, ran=ran, bad=bad, entry=None, diff=['ROM entry/return not seen'])
    ss, sp = snaps['sssp']
    lin = (ss << 4) + sp
    diff = []
    (i0, b0, v0), (i1, b1, v1) = snaps['in'], snaps['out']
    diff += ['IVT %03X' % a for a in range(0x400) if i0[a] != i1[a]][:3]
    diff += ['BDA 40:%02X' % a for a in range(0x100) if b0[a] != b1[a] and not (0x6C <= a <= 0x70 or 0xF0 <= a)][:3]     # ticks, and the ICA 40:F0-FF the test ROM writes
    diff += ['mon %03X' % (0xA00 + a) for a in range(0x60) if v0[a] != v1[a]][:3]
    return dict(reached=reached, ran=ran, bad=bad, entry=(ss, sp, lin), diff=diff)


# D125 (2026-10-22): the guarded property is a MINIMUM, not the measured number.  Measured 2026-10-22 on both boards: SS:SP = 0000:0FFC at the ROM's entry, 1436 bytes
# above 0A60h (<private work folder>).  The minimum is 1 KB, four times the 256-byte stack the IBM AT's POST
# gave option ROMs (0030:0100, which -DBUG_IVT_NOMOVE restores): a layout change that keeps 1 KB passes; one that leaves less reopens the stack finding.
M24_MIN_HEADROOM = 1024
MON_VARS = (0x0A00, 0x0A60)          # the monitor's variables (src/core/serial.asm MB_*), protected: the 1 KB ROM must not change them


def m24_ok(r, depth):
    lin = r['entry'][2] if r['entry'] else 0
    ok = r['reached'] and r['ran'] == 1 and r['bad'] == 0 and r['entry'] is not None and r['entry'][0] == 0 and lin - M24_MIN_HEADROOM >= MON_VARS[1] and not r['diff']
    ev = 'reached=%s ran=%d mismatches=%d SS:SP at entry=%s headroom above 0A60h=%s (minimum %d) changed=%s' % (
        r['reached'], r['ran'], r['bad'], '%04X:%04X' % r['entry'][:2] if r['entry'] else None, (lin - 0x0A60) if r['entry'] else None, M24_MIN_HEADROOM, r['diff'])
    return ok, ev


def stack_moved(img, new_sp=0x0E00):
    """RED M24-R2: every `mov sp, 1000h` (POST_SP, src/core/ivt.asm: ivt_settle, the watchdog abort, entry.back, entry.video) -> `mov sp, NEW_SP` in a copy of the image;
    None unless exactly four are found (the layout this RED was written for)"""
    old, new = b'\xBC\x00\x10', b'\xBC' + new_sp.to_bytes(2, 'little')
    hits = [i for i in range(len(img) - 2) if img[i:i + 3] == old]
    if len(hits) != 4: return None
    b = bytearray(img)
    for i in hits: b[i:i + 3] = new
    return bytes(b)


# ------------------------------------------------------------------------------------------------ M25 / M26: what runs after a 2 KB option ROM (D125)
# A 2 KB ROM at C800 (scan phase 2) writes its pushes over 0800-0FFF: the CMOS shadow at 0800h and the monitor's variables at 0A00h-0A5Fh (measured: all of both).
# Phase 2 runs after cmos_post, so the shadow has been used; what matters is the code that runs later and reads that memory.  M25 and M26 drive the two consumers
# end to end and check their state, each against the same run with a 2-byte ROM (control), and each with a precondition that the 2 KB ROM really overwrote it.
def call_on_post_stack(m, sym, max_insn=40_000_000):
    """call SYM the way POST does at post_setup_hook / mon_window: near, on POST's own stack 0000:1000 (harness Machine.call uses 0030:0100, inside the IVT)"""
    uc = m.uc
    uc.reg_write(UC_X86_REG_SS, 0); uc.reg_write(UC_X86_REG_SP, 0x1000 - 2); uc.mem_write(0x1000 - 2, m.stub.to_bytes(2, 'little'))
    uc.reg_write(UC_X86_REG_CS, 0xF000); m.reset_req = False
    uc.emu_start(0xF0000 + m.syms[sym], 0xF0000 + m.stub, 0, max_insn)


def find_call(img, lo, hi, target):
    """offset of the one `call target` (E8 rel16) in img[lo:hi]; None unless exactly one"""
    hits = [i for i in range(lo, hi - 2) if img[i] == 0xE8 and (i + 3 + int.from_bytes(img[i + 1:i + 3], 'little', signed=True)) & 0xFFFF == target]
    return hits[0] if len(hits) == 1 else None


def after_rom(img, syms, depth, mk=None):
    """POST with a DEPTH-byte ROM at C800 up to post_setup_hook (the point after phase 2 where Setup and the monitor window run). -> machine, reached"""
    rom = hungry_rom(depth)
    if mk is None: m = machine(img, syms, extra=[(0xC8000, rom)])
    else: m = mk(); m.extra = [(0xC8000, rom)]
    cs, ip = m.boot(0xF0000 + syms['post_setup_hook'], max_insn=150_000_000, max_resets=40)
    return m, (cs, ip) == (0xF000, syms['post_setup_hook'])


M25_KEYS = [0x5000] * 6 + [0x4D00] + [0x4400, 0x4800, 0x4800, 0x1C0D]       # Down x6 (floppy A:), Right (next type), F10, Up, Up, Enter = save (tests/test_setup.py SAVE)


def m25(img, syms, depth):
    """2 KB ROM -> Setup (as Del would open it) -> edit floppy A: -> save.  -> dict"""
    m, reached = after_rom(img, syms, depth)
    pre = bytes(m.cmos[:0x40])
    shb = m.mem(0x800, 0x40)
    clob = sum(1 for r in range(0x0E, 0x40) if shb[r] != pre[r])
    ring = 0x1E                                               # the BDA keyboard ring, 40:1E-3D, as POST left it
    for i, k in enumerate(M25_KEYS): m.uc.mem_write(0x400 + ring + 2 * i, k.to_bytes(2, 'little'))
    m.uc.mem_write(0x41A, ring.to_bytes(2, 'little')); m.uc.mem_write(0x41C, (ring + 2 * len(M25_KEYS)).to_bytes(2, 'little'))
    m.uc.mem_write(0x480, ring.to_bytes(2, 'little')); m.uc.mem_write(0x482, (0x3E).to_bytes(2, 'little'))
    try: call_on_post_stack(m, 'setup_main'); err = None
    except Exception as e: err = repr(e)[:120]
    return dict(reached=reached, saved=m.reset_req, err=err, pre=pre, post=bytes(m.cmos[:0x40]), clob=clob)


def m25_ok(r, ctl):
    """saved, floppy A: edited, and every other byte of 0Eh-3Fh as in the control run (2-byte ROM, same keys)"""
    diff = ['%02X' % a for a in range(0x0E, 0x40) if r['post'][a] != ctl['post'][a]]
    ok = r['reached'] and r['saved'] and not r['err'] and r['post'][0x10] != r['pre'][0x10] and not diff
    return ok, 'reached=%s saved=%s err=%s shadow bytes 0Eh-3Fh overwritten before Setup=%d 10h %02X->%02X CMOS 0Eh-3Fh differing from the control=%s' % (
        r['reached'], r['saved'], r['err'], r['clob'], r['pre'][0x10], r['post'][0x10], diff or 'none')


def m26(img, syms, depth):
    """2 KB ROM -> mon_window -> the handshake, `sum`, `boot`.  -> dict"""
    import test_m11_serial as S
    u = S.Uart(0x3F8, '8250')
    def mk():
        c = cmos_b1(); c[0x3D] &= ~1; fix_sums(c)                  # 3Dh bit 0 clear: the ROM monitor is On
        return S.M11(img, syms, c, ram_kb=640, uarts=[u])
    m, reached = after_rom(img, syms, depth, mk)
    mv = m.mem(MON_VARS[0], MON_VARS[1] - MON_VARS[0])
    clob = sum(1 for x in mv if x)                                   # base_init zeroed 0500h-top before the scan: a non-zero byte here is the ROM's
    u.tx.clear(); u.rx[:] = list(b'ATLAS!sum\rboot\r')
    try: call_on_post_stack(m, 'mon_window'); err = None
    except Exception as e: err = repr(e)[:120]
    back = m.uc.reg_read(UC_X86_REG_EIP) == m.stub
    t = bytes(u.tx).decode('latin1')
    return dict(reached=reached, err=err, back=back, summed='sum F000:0000-FFFF' in t, booting='booting' in t, bad=m.mem(0x0A49, 1)[0], clob=clob, left=len(u.rx), tail=t[-80:])


def m26_ok(r):
    ok = r['reached'] and not r['err'] and r['summed'] and r['booting'] and r['back'] and r['bad'] == 0 and r['left'] == 0
    return ok, 'reached=%s err=%s monitor-variable bytes overwritten before the window=%d sum answered=%s boot answered=%s returned to POST=%s MB_BAD=%d rx left=%d' % (
        r['reached'], r['err'], r['clob'], r['summed'], r['booting'], r['back'], r['bad'], r['left'])


def main():
    t0 = time.time()
    for board in boards:
        try: img, syms = build((), board=board)
        except SystemExit as e: cnr('%s build' % board, str(e)[-200:]); continue
        first = board == boards[0]
        # ---- L1
        reached, w, ran, r87, hand = l1(img, syms)
        if not reached: cnr('L1 %s' % board, 'POST + INT 19h did not reach the boot sector at 0:7C00')
        else:
            check('L1 %s LOADALL area 0000:0800-0865: no write from INT 19h entry through the boot load, %d service calls and INT 15h 87h (returned=%s, moved=%s)' % (board, len(ran), r87[0], r87[1]),
                  not w and r87 == (True, True) and not any('fault' in s for s in ran), 'writes: %s; faults: %s' % (['%04X(%d)=%X by %04X:%04X' % x for x in w[:4]], [s for s in ran if 'fault' in s]))
            info('L1 %s area at the handoff: %d of %d bytes non-zero (POST\'s CMOS shadow and probe map; the OS may overwrite them)' % (board, sum(1 for x in hand if x), len(hand)), hand[:16].hex())
        if first:
            bi = int12_writer(img, syms)
            if bi is None: cnr('L1-R %s' % board, 'int12 is shorter than the patch')
            else:
                rr, w2, _r, r872, _h = l1(bi, syms)
                red('L1-R %s int12 patched to store at 0000:0800: L1 fails' % board, rr and bool(w2), 'writes: %s' % (['%04X(%d) by %04X:%04X' % (x[0], x[1], x[3], x[4]) for x in w2[:3]]))
        # ---- M22
        oka, eva, okb, evb = m22(img, syms)
        check('M22a %s 17h/18h changed after POST: INT 15h 88h still returns CMOS 30h/31h' % board, oka, eva)
        check('M22b %s stale 17h/18h and 30h/31h before POST: POST writes the measured size to both, 88h returns it' % board, okb, evb)
        if first:
            lo, hi = syms['int15.m88'], syms['int15.m88ok']
            bi = patched(img, lo, hi, b'\xB0\xB1', b'\xB0\x98')
            bi = bi and patched(bi, lo, hi, b'\xB0\xB0', b'\xB0\x97')
            if bi is None: cnr('M22-R %s' % board, 'the two mov al, 0B1h/0B0h were not found once each in int15.m88')
            else:
                ra, ea, _b, _e = m22(bi, syms)
                red('M22-R %s 88h reads 18h/17h (mutant M22): M22a fails' % board, not ra, ea)
        # ---- M34
        m = posted(img, syms, ram_kb=1024)
        ok, ev = m34(m, img, syms)
        check('M34 %s INT 15h C0h: ES:BX = F000:cfg_table with the caller\'s ES=1234h, DS=40h; AH=0, CF=0; the table bytes' % board, m.reached and ok, ev)
        if first:
            c0 = syms['int15.c0']
            for tag, new in (('M34-R1 push ds; pop es', b'\x1E\x07'), ('M34-R2 NOP NOP (ES = the caller\'s)', b'\x90\x90')):
                bi = patched(img, c0, c0 + 4, b'\x0E\x07', new)
                if bi is None: cnr(tag, 'push cs; pop es not found at int15.c0'); continue
                mr = posted(bi, syms, ram_kb=1024)
                okr, evr = m34(mr, bi, syms)
                red('%s %s: M34 fails' % (tag, board), not okr, evr)
        # ---- M24
        r = m24(img, syms, 1024)
        ok, ev = m24_ok(r, 1024)
        check('M24 %s stack-hungry option ROM at C800 (1 KB of pushes): runs, stack intact, headroom above 0A60h at entry >= the minimum %d, IVT/BDA/0A00-0A5F unchanged, INT 19h' % (board, M24_MIN_HEADROOM), ok, ev)
        r2 = m24(img, syms, 2048)
        info('M24 %s a 2 KB ROM (beyond the documented 0A60h-0FFFh): %s' % (board, m24_ok(r2, 2048)[1]))
        if first:
            try:
                bi, sy = build(('-DBUG_IVT_NOMOVE', '-DM18_NO_SV18'), board=board)      # M18 SV-18 (D173): this fixture's stack lives in 0300h-03FFh, which SV-18 zeroes
                rr = m24(bi, sy, 1024)
                okr, evr = m24_ok(rr, 1024)
                red('M24-R %s -DBUG_IVT_NOMOVE (POST stack 0030:0100): M24 fails' % board, not okr, evr)
            except SystemExit as e: cnr('M24-R %s' % board, 'build failed: %s' % str(e)[-200:])
        bs = stack_moved(bytes(img))                                   # D125: the boundary moved down 200h, so the headroom falls below the minimum
        if bs is None: cnr('M24-R2 %s' % board, 'not exactly four `mov sp, 1000h` in the image (the layout this RED was written for changed)')
        else:
            okr, evr = m24_ok(m24(bs, syms, 1024), 1024)
            red('M24-R2 %s every POST_SP load moved to 0E00h (headroom 924 < %d): M24 fails' % (board, M24_MIN_HEADROOM), not okr, evr)
        # ---- M25 / M26 (D125): the consumers that run after a 2 KB ROM, checked against a 2-byte ROM (control)
        ctl = m25(img, syms, 2)
        okc, evc = m25_ok(ctl, ctl)
        r25 = m25(img, syms, 2048)
        ok, ev = m25_ok(r25, ctl)
        check('M25 %s 2 KB option ROM -> Setup -> edit floppy A: -> save: the shadow was overwritten before Setup opened, and the saved CMOS 0Eh-3Fh equals the control run' % board,
              okc and ok and r25['clob'] > 0, ev + ' | control: ' + evc)
        at = find_call(bytes(img), syms['setup_main'], syms['setup_main'] + 0x200, syms['cmos_load'])
        if at is None: cnr('M25-R %s' % board, 'not exactly one `call cmos_load` in setup_main')
        else:
            bi = bytes(img[:at]) + b'\x90\x90\x90' + bytes(img[at + 3:])
            okr, evr = m25_ok(m25(bi, syms, 2048), ctl)
            okq, evq = m25_ok(m25(bi, syms, 2), ctl)
            red('M25-R %s Setup does not reload the shadow (call cmos_load -> NOPs): the 2 KB ROM\'s bytes are saved and M25 fails; with the control ROM it passes' % board,
                not okr and okq, evr + ' | control ROM: ' + evq)
        img, syms = build(('-DATLAS_MONITOR',), board=board)      # 0.96: M26 is about the monitor, a build option (the rows above ran on the shipped form)
        okc, evc = m26_ok(m26(img, syms, 2))
        r26 = m26(img, syms, 2048)
        ok, ev = m26_ok(r26)
        check('M26 %s 2 KB option ROM -> mon_window: the monitor variables were overwritten before the window, and the handshake, `sum`, `boot` work, the monitor returns to POST, MB_BAD = 0' % board,
              okc and ok and r26['clob'] > 0, ev + ' | control: ' + evc)
        lo = syms['mon_run']; seg = bytes(img[lo:lo + 0x30])
        for tag, pat, rom_only in (('M26-R1', b'\xC6\x06\x49\x0A\x00', True), ('M26-R2', b'\x8C\x16\x4A\x0A\x89\x26\x4C\x0A', False)):
            what = 'mov byte [MB_BAD], 0' if rom_only else 'mov [MB_SS], ss; mov [MB_SP], sp'
            if seg.count(pat) != 1: cnr('%s %s' % (tag, board), '`%s` not found once in mon_run' % what); continue
            i = lo + seg.find(pat); bm = bytes(img[:i]) + b'\x90' * len(pat) + bytes(img[i + len(pat):])
            okr, evr = m26_ok(m26(bm, syms, 2048))
            okq, evq = m26_ok(m26(bm, syms, 2))
            if rom_only:
                red('%s %s mon_run does not clear MB_BAD (%s -> NOPs): after the 2 KB ROM M26 fails (a stale "load not verified"); with the control ROM it passes' % (tag, board, what),
                    not okr and okq, evr + ' | control ROM: ' + evq)
            else:
                red('%s %s mon_run does not save POST\'s SS:SP (%s -> NOPs): M26 fails (the monitor cannot return to POST)' % (tag, board, what), not okr, evr + ' | control ROM: ' + evq)
    print('\n==== test_m17_small: %d PASS, %d FAIL, %d COULD-NOT-RUN  (%.0f s)' % (tally['PASS'], tally['FAIL'], tally['CNR'], time.time() - t0))
    return 1 if tally['FAIL'] else (2 if tally['CNR'] else 0)


if __name__ == '__main__':
    sys.stdout.reconfigure(line_buffering=True)
    sys.exit(main())
