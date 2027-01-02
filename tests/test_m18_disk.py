# SPDX-License-Identifier: MIT
"""M18 fixed-disk items of the 1.0rc gap audit (D176 Tier 1), each with its M18_NO_* switch as its RED (D178).  Unicorn, both boards, tests/ata_model.py.
Nothing here ran on iron.

  FD18  bench FD-06/FD-18: a disk option ROM in the first scan phase (C000-C7FF, run before hd_init) that counts its own drive in 40:75 keeps it: Atlas ADDS
        its fixed disks to 40:75 instead of overwriting it.  Model: a 512-byte ROM at C400 whose init does `inc byte [40:75]`; one ATA disk on the channel.
        At INT 19h 40:75 must be 2 (the ROM's 1 + Atlas's 1).  Control: without the ROM it is 1.  RED: -DM18_NO_FD18 (the M17 `mov`, 40:75 = 1) fails.
        Not covered (recorded in the M18 report): such a ROM and Atlas both still number their first disk 80h.
  FD06  gap audit FD-06: Setup "Primary IDE channel" Auto / None (CMOS 3Bh bit 2, set = None).  Model: a phase-2 ROM at C800 (an XT-IDE type ROM) that
        takes the drive number 80h + 40:75 as it finds it, adds itself to 40:75 and hooks INT 13h for that number (CX = FEEDh, CF clear); one ATA disk on
        the channel (tests/ata_model.py), port accesses to 1F0h-1F7h / 3F6h counted.
    N1  None: the ROM found 40:75 = 0 (it is 80h), 40:75 = 1 at INT 19h, Atlas's own INT 13h (F000:int13) answers DL=80h AH=08h with CF set, INT 13h
        through the vector gives the ROM's answer, and POST wrote nothing to the channel (the one read left is atapi_init's
        Alternate Status read, side-effect free, before it looks at HD_FLT).  RED: -DM18_NO_FD06 fails (Atlas probes and takes 80h).
    N2  3Bh bit 2 set but no Atlas range (38h = 00h, as a CMOS the stock BIOS or a flat battery left): Auto behaviour (Atlas is 80h, the ROM 81h), the
        bit is not trusted.  Both builds; RED: the build with BUG_FD06_NOSIG (3Bh read without the signature) fails.
    A1  control, Auto (bit clear): the ROM found 40:75 = 1 (it is 81h), 40:75 = 2, Atlas answers 80h.  Both builds, never driven red.
    S1  Setup: the row "Primary IDE channel" shows Auto at 3Bh = 01h and None after Right; F10 saves 3Bh = 05h (bit 0 kept) with valid sums, and
        from 05h Left saves 01h; a POST on the CMOS the save left behaves as N1.  RED: -DM18_NO_FD06 fails (no such row).
    R1  (AR-43, D223 item 3) None set, then a bad checksum at POST (standard 2Fh or Atlas 3Fh off by one): that same boot probes the disk and INT 19h
        boots its boot sector (0:7C00, DL = 80h); after that POST 3Bh bit 2 is clear with valid sums, and the next POST probes the disk too (Atlas is
        80h).  REDs: the build with BUG_FD06_NOSUM (hd_init trusts the bit without the checksums) fails on the same-boot probe; the build with
        BUG_FD06_KEEPDEF (cmos_defaults keeps bit 2) fails, on the cases that go through cmos_defaults (standard sum, both boards; Atlas sum on
        86box-neat). The PB686 Atlas-sum case resets 38h-3Dh in cmos_post itself (zeroed there, not in cmos_defaults), so that fixture cannot reach
        it: no KEEPDEF RED there.
        [Superseded 2026-10-27 by D223 item 3: "The reset POST itself still ran hd_init on the old None (hd_init runs before cmos_post); its state is
        printed, not judged."]
    G1  (AR-43) None with a valid signature: Del in the Setup window opens setup_main.  Both builds.
    G2  (AR-43) None, boot order C: then A:, a disk on the channel with no boot sector and a bootable floppy in A: (the strict FDC model of
        tests/test_floppy_m9f.py): INT 19h reads the A: boot sector to 0:7C00 and jumps to it with DL = 00h.  Both builds.
        G1 and G2 RED: the build with BUG_FD06_NOPOP (the None path leaves hd_init by RET without its register restore, a plausible early exit) fails both.
  FD13  gap audit FD-13 (D177 AR-17, D222 item 2, D223 item 1): the secondary IDE channel, 170h-177h / 376h, auto-detect only, polled (IRQ 15 not used),
        reusing the primary's code with the channel as a parameter. Model: a second AtaIde on m.ide2 (tests/harness.py; none = the ports read FFh).
    S1  a disk on the secondary only: Atlas finds it (HD_UNIT[0] = 2, "Hard disk 0: 2 MB"), it is 80h, INT 13h AH=02h reads LBA 1 from it, and INT 19h boots
        its boot sector with DL = 80h.
    S2  disks on both channels: the primary's is 80h, the secondary's 81h (HD_UNIT = 0, 2), 40:75 = 2, each reads its own medium; the read of 81h makes no
        primary port access at all and writes its sector count (1) to the secondary; after a call on 81h HD_CUR is back to 0; AH=00h on 81h resets the secondary channel only.  S2b two primary disks and one secondary: two fixed disks only (the INT 41h / 46h tables
        describe two), the secondary unit gets no command (both builds: a control).  S2c a primary master and two secondary disks: 80h, 81h = units 0, 2,
        the secondary slave gets no command.
    S3  an empty secondary (floating, FFh): the primary channel sees exactly the port reads and writes (values included) of the -DM18_NO_FD13 build, the
        secondary costs at most 24 port accesses (no SRST, no POST line).  RED: BUG_G1_FFWAIT (an FFh bus watched for the 1 s window) fails the cost bound.
    S4  a secondary master that never leaves BSY: POST goes on, one line "Secondary IDE master: no answer (timed out)", the primary disk is 80h and reads, the
        secondary slave is not probed, and the secondary's status reads lie between the floor of a 10 s budget ((W10 - 1) x HD_POST_INNER, W10 = 10 s in
        27.46 ms PIT wraps) and the floor of the primary's 31 s one ((HD_POST_WRAPS - 1) x HD_POST_INNER). The model's PIT is not a clock: the bound is shown
        in status reads, as tests/test_m12_storage2.py J3 does. RED: BUG_FD13_SEC31 (the secondary given the primary's 31 s budget) fails.
    S5  a CHS-only disk as the secondary SLAVE (unit 3) next to an LBA primary master: 81h, served in CHS mode ("Hard disk 1: 3 MB, CHS"), 91h sent with its
        physical geometry, every select it sees without bit 6, a CHS read reaches the right sector.
    S6  a Zip on the primary and a disk on the secondary: the disk is 80h, the Zip 81h; a read of 80h then of 81h each returns its own medium (the ATAPI code
        shares settle and wait: HD_CUR must be back on the primary). RED: BUG_FD13_KEEPCUR (HD_CUR not reset on INT 13h exit) fails.
    S7  Setup "Primary IDE channel" None (FD-06) with a disk on the secondary: the primary channel sees no write and no read but atapi_init's one Alternate
        Status read, the secondary disk is 80h, 40:75 = 1 (DECIDED for FD-13: None names the primary channel only).
        Every FD13 row but S2b is driven red by -DM18_NO_FD13 (S3 is the comparison with it).

Usage: python tests/test_m18_disk.py [pb686|86box-neat]     exit 1 on a FAIL or a RED not caught."""
import sys, collections
sys.path.insert(0, 'tests')
from harness import *
from memmodel import B1M, cmos_b1
from ata_model import AtaDev, AtaIde
import test_setup as TS
from setupnav import SetupNav

BOARDS = [a for a in sys.argv[1:] if a in ('pb686', '86box-neat')] or ['pb686', '86box-neat']
tally = collections.Counter()


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', ' / '.join(str(msg).splitlines())[:300])


def red(name, ok, msg=''):
    tally['RED-CAUGHT' if ok else 'RED-MISSED'] += 1
    print('PASS RED' if ok else 'FAIL RED', name, '|', ' / '.join(str(msg).splitlines())[:300])


def disk_rom():
    """512 B option ROM: entry +3: push ds / push ax / mov ax,40h / mov ds,ax / inc byte [75h] / pop ax / pop ds / retf"""
    r = bytearray(512)
    r[0:3] = bytes([0x55, 0xAA, 1])
    r[3:3 + 13] = bytes([0x1E, 0x50, 0xB8, 0x40, 0x00, 0x8E, 0xD8, 0xFE, 0x06, 0x75, 0x00, 0x58, 0x1F]) + b''
    r[16] = 0xCB
    r[511] = (-sum(r)) & 255
    return bytes(r)


_cache = {}
def run(board, defs, rom):
    k = (board, defs)
    if k not in _cache: _cache[k] = build(defs, board=board)
    img, syms = _cache[k]
    m = B1M(img, syms, cmos_b1(), ram_kb=640, poison=True)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], b'\xC3')
    m.add_card(0x3D4)
    m.ide = AtaIde(master=AtaDev(4096, lba=True, model='M18 FD18 DISK', serial='FD180001'))
    m.extra = [(0xC4000, disk_rom())] if rom else []
    m.boot(0xF0000 + syms['int19'], max_insn=150_000_000, max_resets=40)
    return m.mem(0x475, 1)[0]


def sc_fd18(board, defs):
    with_rom, without = run(board, defs, True), run(board, defs, False)
    return with_rom == 2 and without == 1, f'40:75 at INT 19h: {with_rom} with the phase-1 disk ROM at C400 (want 2), {without} without it (want 1)'


for board in BOARDS:
    ok, msg = sc_fd18(board, ())
    check(f'FD18 [{board}] a phase-1 disk ROM\'s drive in 40:75 survives hd_init: Atlas adds its disks (bench FD-06/FD-18)', ok, msg)
    ok, msg = sc_fd18(board, ('-DM18_NO_FD18',))
    red(f'FD18 [{board}] -- fails with -DM18_NO_FD18 (the M17 hd_init overwrites 40:75)', not ok, msg)


# ---- FD-06 ----------------------------------------------------------------------------------------------------------------------------------------------
NO6 = ('-DM18_NO_FD06',)
XROM = 0xC8000
MINE = 0x100                    # the ROM keeps its drive number at C800:0100 and the 40:75 it found at C800:0101


def asm(src):
    import pathlib, tempfile, subprocess
    d = tempfile.mkdtemp()
    p = pathlib.Path(d) / 's.asm'; p.write_text('bits 16\ncpu 286\norg 0\n' + src)
    subprocess.run([NASM, '-f', 'bin', '-o', d + '/s.bin', str(p)], check=True)
    return (pathlib.Path(d) / 's.bin').read_bytes()


def xide_rom():
    """an XT-IDE type disk ROM for phase 2: drive number = 80h + 40:75 as found, 40:75 + 1, INT 13h hooked for that number, the rest chained"""
    b = bytearray(asm(f"""
        db 0x55, 0xAA, 1
        push ds
        push ax
        xor ax, ax
        mov ds, ax
        mov ax, [0x4C]
        mov [cs:old], ax
        mov ax, [0x4E]
        mov [cs:old + 2], ax
        mov word [0x4C], h13
        mov [0x4E], cs
        mov al, [0x475]
        mov [cs:{MINE} + 1], al
        or al, 0x80
        mov [cs:{MINE}], al
        inc byte [0x475]
        pop ax
        pop ds
        retf
h13:    cmp dl, [cs:{MINE}]
        jne .ch
        mov cx, 0xFEED
        xor ah, ah
        clc
        retf 2
.ch:    jmp far [cs:old]
old:    dd 0
        times {MINE} - ($ - $$) db 0
        db 0, 0
""").ljust(512, b'\0'))
    b[-1] = 0; b[-1] = (-sum(b)) & 255
    return bytes(b)


class CountIde(AtaIde):
    def __init__(s, *a, **k):
        super().__init__(*a, **k); s.acc = []
    def rd(s, port, size):
        s.acc.append(('rd', port)); return super().rd(port, size)
    def wr(s, port, val, size):
        s.acc.append(('wr', port)); return super().wr(port, val, size)


def cmos6(b3b):
    c = cmos_b1(); c[0x3B] = b3b; fix_sums(c); return c


def post6(board, defs, c):
    k = (board, defs)
    if k not in _cache: _cache[k] = build(defs, board=board)
    img, syms = _cache[k]
    m = B1M(img, syms, c, ram_kb=640, poison=True)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], b'\xC3')
    m.add_card(0x3D4)
    m.ide = CountIde(master=AtaDev(4096, lba=True, model='M18 FD06 DISK', serial='FD060001'))
    m.extra = [(XROM, xide_rom())]
    cs, ip = m.boot(0xF0000 + syms['int19'], max_insn=150_000_000, max_resets=40)
    acc = m.ide.acc                                             # None: atapi_init's one Alternate Status read (no side effect) before it sees HD_FLT is all
    r = dict(reached=(cs << 4) + ip == 0xF0000 + syms['int19'], acc=len(acc), quiet=acc in ([], [('rd', 0x3F6)]), found=m.mem(XROM + MINE + 1, 1)[0], n75=m.mem(0x475, 1)[0])
    vec = m.mem(0x4C, 4)
    m.uc.mem_write(0x4C, syms['int13'].to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little'))
    a = m.int(0x13, ax=0x0800, dx=0x0080)                       # Atlas's own INT 13h, not the chain
    m.uc.mem_write(0x4C, vec)
    r['atlas_cf'] = a['fl'] & 1
    v = m.int(0x13, ax=0x0800, dx=0x0080)                       # through the vector, as DOS and INT 19h call it
    r['vec_rom'] = v['cx'] == 0xFEED and not v['fl'] & 1
    return r


def fd06_none(board, defs, c=None):
    r = post6(board, defs, c or cmos6(0x05))
    ok = r['reached'] and r['found'] == 0 and r['n75'] == 1 and r['atlas_cf'] == 1 and r['vec_rom'] and r['quiet']
    return ok, str(r)


def fd06_auto(board, defs):
    r = post6(board, defs, cmos6(0x01))
    ok = r['reached'] and r['found'] == 1 and r['n75'] == 2 and r['atlas_cf'] == 0 and not r['vec_rom'] and r['acc'] > 1
    return ok, str(r)


def fd06_nosig(board, defs):
    c = cmos_b1(); c[0x38] = 0; c[0x3B] = 0x05; fix_sums(c)
    r = post6(board, defs, c)
    ok = r['reached'] and r['found'] == 1 and r['n75'] == 2 and r['atlas_cf'] == 0 and not r['vec_rom']
    return ok, str(r)


def fd06_setup(board, defs):
    k = (board, defs)
    if k not in _cache: _cache[k] = build(defs, board=board)
    img, syms = _cache[k]
    def go(b3b, keys):
        c = cmos_default(); c[0x08] = 0x01; c[0x39] = 2; c[0x3B] = b3b; fix_sums(c)
        m, out = TS.run(img, syms, c, keys)
        return c, out, m
    nav = SetupNav(board); row, at = nav.row('Primary IDE channel'), nav.keys('Primary IDE channel')      # its page and row (0.94: on Drives)
    val = lambda mm: TS.screen_row(mm, row)[nav.VCOL:nav.VCOL + 4].strip()
    _, _, m0 = go(0x01, at)
    if 'Primary IDE channel' not in TS.screen_row(m0, row):
        return False, 'no "Primary IDE channel" row on its page', None
    _, _, m1 = go(0x01, at + [TS.RT])
    c3, out3, _ = go(0x01, at + [TS.RT] + TS.SAVE)
    c4, out4, _ = go(0x05, at + [TS.LF] + TS.SAVE)
    ok = val(m0) == 'Auto' and val(m1) == 'None' and out3 == out4 == 'save-reset' and c3[0x3B] == 0x05 and c4[0x3B] == 0x01 and sums_ok(c3) and sums_ok(c4)
    return ok, f'row {row} shown {val(m0)!r}/{val(m1)!r}, saves {c3[0x3B]:02X}/{c4[0x3B]:02X} {out3}/{out4} sums {sums_ok(c3)}/{sums_ok(c4)}', c3


for board in BOARDS:
    ok, msg = fd06_none(board, ())
    check(f'FD06 N1 [{board}] None: the phase-2 disk ROM is 80h, 40:75 = its 1 only, Atlas does not answer 80h, nothing written to the channel (gap audit FD-06)', ok, msg)
    ok, msg = fd06_none(board, NO6)
    red(f'FD06 N1 [{board}] -- fails with -DM18_NO_FD06 (M17: Atlas probes the channel and takes 80h)', not ok, msg)
    for defs in ((), NO6):
        ok, msg = fd06_nosig(board, defs)
        check(f'FD06 N2 [{board} {" ".join(defs) or "default"}] 3Bh bit 2 set without the Atlas range signature (38h = 00h): ignored, Atlas is 80h', ok, msg)
    ok, msg = fd06_nosig(board, ('-DBUG_FD06_NOSIG',))
    red(f'FD06 N2 [{board}] -- fails with BUG_FD06_NOSIG (the bit read without the signature)', not ok, msg)
    for defs in ((), NO6):
        ok, msg = fd06_auto(board, defs)
        check(f'FD06 A1 [{board} {" ".join(defs) or "default"}] control, Auto: Atlas is 80h, the ROM 81h, 40:75 = 2', ok, msg)
    ok, msg, saved = fd06_setup(board, ())
    if ok:
        ok2, msg2 = fd06_none(board, (), bytearray(saved))
        ok, msg = ok and ok2, msg + ' | POST on the saved CMOS: ' + msg2
    check(f'FD06 S1 [{board}] Setup row "Primary IDE channel": Auto/None on 3Bh bit 2, the save keeps bit 0 and the sums, the saved None takes effect', ok, msg)
    ok, msg, _ = fd06_setup(board, NO6)
    red(f'FD06 S1 [{board}] -- fails with -DM18_NO_FD06 (no such row)', not ok, msg)


def img6(board, defs):
    k = (board, defs)
    if k not in _cache: _cache[k] = build(defs, board=board)
    return _cache[k]


HDBOOT = bytes((i * 5 + 1) & 255 for i in range(510)) + b'\x55\xAA'


def fd06_reset(board, defs, which):
    """None set, one checksum off by one -> (the same boot probes the disk and boots it, then bit 2 clear and sums valid and the next POST probes, message)"""
    c = cmos6(0x05)
    c[0x2F if which == 'std' else 0x3F] ^= 1
    img, syms = img6(board, defs)
    m = B1M(img, syms, c, ram_kb=640, poison=True)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], b'\xC3')
    m.add_card(0x3D4)
    m.ide = CountIde(master=AtaDev(4096, lba=True, model='M18 FD06 DISK', serial='FD060001', content=HDBOOT + bytes(4095 * 512)))
    a19 = 0xF0000 + syms['int19']
    cs, ip = m.boot(a19, max_insn=150_000_000, max_resets=40)
    first = dict(reached=(cs << 4) + ip == a19, b3b=m.cmos[0x3B], sums=sums_ok(m.cmos), probed_this_boot=len(m.ide.acc) > 1, n75=m.mem(0x475, 1)[0])
    if first['reached']:
        m.uc.mem_write(0x7C00, bytes(512))
        try:
            m.uc.emu_start(a19, 0x7C00, 0, 80_000_000)
        except UcError as e:
            first['err'] = str(e)
        at = (m.uc.reg_read(UC_X86_REG_CS) << 4) + m.uc.reg_read(UC_X86_REG_EIP)
        first['booted'] = at == 0x7C00 and m.uc.reg_read(UC_X86_REG_DX) & 255 == 0x80 and m.mem(0x7C00, 512) == HDBOOT
    nxt = post6(board, defs, bytearray(m.cmos))
    ok = (first['reached'] and first.get('booted') and not first['b3b'] & 4 and first['sums']
          and nxt['reached'] and nxt['found'] == 1 and nxt['n75'] == 2 and nxt['atlas_cf'] == 0)
    return ok, f'reset POST {first} | next POST {nxt}'


def no_ram_code(m):
    """POST runs no code in RAM (0500h-9FFFFh): the first instruction there ends the run, before a wild return walks through empty RAM for good
    (with BUG_FD06_NOPOP that walk ended in an access violation inside the emulator, and the suite with it: 0.94)"""
    def h(uc, addr, size, ud):
        if m.trip is None and addr != 0x7C00:
            m.trip = 'code ran in RAM at %05X' % addr
            uc.emu_stop()
    m.uc.hook_add(UC_HOOK_CODE, h, None, 0x500, 0x9FFFF)


def fd06_setup_reach(board, defs):
    img, syms = img6(board, defs)
    m = B1M(img, syms, cmos6(0x05), ram_kb=640, poison=True)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')
    m.add_card(0x3D4)
    m.ide = CountIde(master=AtaDev(4096, lba=True, model='M18 FD06 DISK', serial='FD060001'))
    no_ram_code(m)
    hook = 0xF0000 + syms['post_setup_hook']
    cs, ip = m.boot(hook, max_insn=150_000_000, max_resets=40)
    if (cs << 4) + ip != hook:
        return False, f'POST stopped at {cs:04X}:{ip:04X}, not at post_setup_hook ({m.trip})'
    tail = int.from_bytes(m.mem(0x41C, 2), 'little')
    m.uc.mem_write(0x400 + tail, (0x5300).to_bytes(2, 'little'))      # Del (scan 53h), as INT 09h would queue it
    m.uc.mem_write(0x41C, (tail + 2).to_bytes(2, 'little'))
    try:
        m.uc.emu_start(hook, 0xF0000 + syms['setup_main'], 0, 5_000_000)
    except UcError as e:
        return False, f'emulation error {e}'
    at = (m.uc.reg_read(UC_X86_REG_CS) << 4) + m.uc.reg_read(UC_X86_REG_EIP)
    return at == 0xF0000 + syms['setup_main'], f'stopped at {at:05X}, setup_main {0xF0000 + syms["setup_main"]:05X}'


_RF = {}
BOOTSEC = bytes((i * 7 + 3) & 255 for i in range(510)) + b'\x55\xAA'


def fd06_floppy_boot(board, defs):
    if not _RF:
        argv = sys.argv; sys.argv = [argv[0]]
        try:
            src = open('tests/test_floppy_m9f.py', encoding='utf-8').read().split('# ======================= A.')[0]
            exec(compile(src, 'test_floppy_m9f.py[model]', 'exec'), _RF)
        finally:
            sys.argv = argv
    img, syms = img6(board, defs)
    _RF['syms'] = syms                                               # the model finds its loop tops through the module's syms
    c = cmos6(0x05); c[0x10] = 0x40; c[0x39] = 0; fix_sums(c)          # A: 1.44 MB, B: none; boot order C: then A:
    m = _RF['RF'](img, syms, c, ram_kb=640)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], b'\xC3')
    m.add_card(0x3D4)
    m.ide = CountIde(master=AtaDev(4096, lba=True, model='M18 FD06 DISK', serial='FD060001'))
    no_ram_code(m)
    a19 = 0xF0000 + syms['int19']
    cs, ip = m.boot(a19, max_insn=150_000_000, max_resets=40)
    if (cs << 4) + ip != a19:
        return False, f'POST stopped at {cs:04X}:{ip:04X}, not at int19 ({m.trip})'
    m.preformat(boot=BOOTSEC)
    m.uc.mem_write(0x7C00, bytes(512))
    try:
        m.uc.emu_start(a19, 0x7C00, 0, 80_000_000)
    except UcError as e:
        return False, f'emulation error {e}'
    at = (m.uc.reg_read(UC_X86_REG_CS) << 4) + m.uc.reg_read(UC_X86_REG_EIP)
    dl = m.uc.reg_read(UC_X86_REG_DX) & 255
    sec = m.mem(0x7C00, 512)
    return at == 0x7C00 and dl == 0 and sec == BOOTSEC, f'stopped at {at:05X}, DL={dl:02X}, boot sector matches={sec == BOOTSEC}'


KEEP = ('-DBUG_FD06_KEEPDEF',)
# 0.96: where an unbalanced RET goes depends on the ROM's layout. The -DATLAS_MONITOR layout is the one this planted fault was shown to break; in the
# released form it happens to run on to the Setup hook, so there it would show nothing.
NOPOP = ('-DBUG_FD06_NOPOP', '-DATLAS_MONITOR')
for board in BOARDS:
    for which in ('std', 'atlas'):
        for defs in ((), NO6):
            ok, msg = fd06_reset(board, defs, which)
            check(f'FD06 R1 [{board} {" ".join(defs) or "default"}] None, then a bad {which} checksum: that boot probes the disk and boots it, 3Bh bit 2 clear after it, the next POST probes (AR-43, D223)', ok, msg)
        ok, msg = fd06_reset(board, ('-DBUG_FD06_NOSUM',), which)
        red(f'FD06 R1 [{board} {which}] -- fails with BUG_FD06_NOSUM (hd_init trusts the bit without the checksums: the reset boot skips the disk)', not ok, msg)
        if which == 'std' or board != 'pb686':
            ok, msg = fd06_reset(board, KEEP, which)
            red(f'FD06 R1 [{board} {which}] -- fails with BUG_FD06_KEEPDEF (cmos_defaults keeps bit 2)', not ok, msg)
    for defs in ((), NO6):
        ok, msg = fd06_setup_reach(board, defs)
        check(f'FD06 G1 [{board} {" ".join(defs) or "default"}] None: Del in the Setup window opens setup_main (AR-43)', ok, msg)
        ok, msg = fd06_floppy_boot(board, defs)
        check(f'FD06 G2 [{board} {" ".join(defs) or "default"}] None: INT 19h boots the floppy in A: (C: then A:, the disk has no boot sector) (AR-43)', ok, msg)
    ok, msg = fd06_setup_reach(board, NOPOP)
    red(f'FD06 G1 [{board}] -- fails with BUG_FD06_NOPOP (the None path exits without the register restore)', not ok, msg)
    ok, msg = fd06_floppy_boot(board, NOPOP)
    red(f'FD06 G2 [{board}] -- fails with BUG_FD06_NOPOP', not ok, msg)


# ---- FD-13 ----------------------------------------------------------------------------------------------------------------------------------------------
import re as _re, math as _math, pathlib as _pl
from atapi_model import Dev
from screen import Screen, LOG
from priv import PH
NO13 = ('-DM18_NO_FD13',)
_I13 = (_pl.Path('src/core/int13.asm')).read_text()
INNER = int(_re.search(r'^HD_POST_INNER\s+equ\s+(\d+)', _I13, _re.M).group(1))
W31 = int(_re.search(r'^HD_POST_WRAPS\s+equ\s+(\d+)', _I13, _re.M).group(1))
W10 = _math.ceil(10.0 / (32768 / 1193182))          # D223 item 1: 10 s in PIT latch wraps (27.46 ms each), derived from the ruling, not from the source


def media13(sectors, seed):
    b = bytearray(sectors * 512)
    for s in range(min(sectors, 64)):
        b[s * 512:(s + 1) * 512] = bytes((s * 13 + i * 5 + seed) & 255 for i in range(512))
    b[0:8] = b'DISK%04d' % seed
    b[510:512] = b'\x55\xAA'
    return bytes(b)


def d13(sectors, seed, **kw):
    return AtaDev(sectors, model='FD13 DISK %d' % seed, serial='FD13%04d' % seed, content=media13(sectors, seed), **kw)


class LogIde(AtaIde):
    def __init__(s, *a, **k):
        super().__init__(*a, **k); s.acc = []
    def rd(s, port, size):
        v = super().rd(port, size); s.acc.append(('rd', port, v)); return v
    def wr(s, port, val, size):
        s.acc.append(('wr', port, val & 0xFFFF)); return super().wr(port, val, size)


def m13(board, defs, ide, ide2, cmos=None, max_insn=40_000_000):
    img, syms = img6(board, defs)
    c = cmos if cmos is not None else cmos_default()
    c[0x39] = 0; c[0x3D] = 0; fix_sums(c)
    m = Machine(img, syms, c, ram_kb=640)
    m.ide, m.ide2 = ide, ide2
    m.add_card(0x3D4)
    cs, ip = m.boot(0xF0000 + syms['post_setup_hook'], max_insn=max_insn)
    m.reached = (cs << 4) + ip == 0xF0000 + syms['post_setup_hook']
    return m


def t13(m):
    """the lines under the POST report, then the report's two disk rows (0.94) as "Hard disk 0: 2 MB  model" """
    s = Screen.read(m)
    return '\n'.join(s.rows_text(LOG) + ['Hard disk %d: %s' % (n, s.report('Hard disk %d' % n, 63)) for n in (0, 1)])


def pv13(m, name, n=1):
    return int.from_bytes(m.mem(PH(name), n), 'little')


def rd13(m, drive, cx=1, dh=0, es=0x0200):
    r = m.int(0x13, max_insn=6_000_000, ax=0x0201, bx=0, cx=cx, dx=dh << 8 | drive, es=es)
    return (r['ax'] >> 8) if not r['fl'] & 1 else (0x100 | r['ax'] >> 8)


def boot19(m):
    res = {}
    def cb(uc, addr, size, ud):
        res['dl'] = uc.reg_read(UC_X86_REG_DX) & 255; uc.emu_stop()
    h = m.uc.hook_add(UC_HOOK_CODE, cb, None, 0x7C00, 0x7C00)
    try:
        m.int(0x19, max_insn=6_000_000)
    finally:
        m.uc.hook_del(h)
    return res.get('dl')


def fd13_s1(board, defs):
    ide2 = AtaIde(d13(4096, 7))
    m = m13(board, defs, None, ide2)
    t = t13(m)
    a = rd13(m, 0x80, cx=2)
    data = m.mem(0x2000, 512)
    dl = boot19(m)
    r = dict(reached=m.reached, pres=pv13(m, 'HD_PRES'), n75=m.mem(0x475, 1)[0], unit=pv13(m, 'HD_UNIT'), line='Hard disk 0: 2 MB ' in t, rd=a,
             lba1=data == media13(4096, 7)[512:1024], dl=dl, boot=m.mem(0x7C00, 8))
    ok = (r['reached'] and r['pres'] == 1 and r['n75'] == 1 and r['unit'] == 2 and r['line'] and a == 0 and r['lba1'] and dl == 0x80 and r['boot'] == b'DISK0007')
    return ok, str(r)


def fd13_s2(board, defs):
    ide, ide2 = LogIde(d13(4096, 1)), AtaIde(d13(8192, 2))
    m = m13(board, defs, ide, ide2)
    t = t13(m)
    a80 = rd13(m, 0x80); d80 = m.mem(0x2000, 8)
    n0, c0 = len(ide.acc), len(ide2.data_cmds)
    a81 = rd13(m, 0x81, es=0x0300); d81 = m.mem(0x3000, 8)
    prim81, sec81 = ide.acc[n0:], ide2.tf[-1:]
    cur = pv13(m, 'HD_CUR')
    s1, s2 = ide.srst_count, ide2.srst_count
    r0 = m.int(0x13, max_insn=6_000_000, ax=0x0000, dx=0x81)
    rs = (ide.srst_count - s1, ide2.srst_count - s2, r0['fl'] & 1)
    r = dict(reached=m.reached, pres=pv13(m, 'HD_PRES'), n75=m.mem(0x475, 1)[0], units=list(m.mem(PH('HD_UNIT'), 2)), lines=('Hard disk 0: 2 MB ' in t, 'Hard disk 1: 4 MB ' in t),
             a80=a80, d80=d80, a81=a81, d81=d81, primary_during_81=prim81[:4], sec_tf=sec81, cur_after=cur, reset81=rs)
    ok = (r['reached'] and r['pres'] == 2 and r['n75'] == 2 and r['units'] == [0, 2] and all(r['lines']) and a80 == 0 and d80 == b'DISK0001' and a81 == 0
          and d81 == b'DISK0002' and not prim81 and len(sec81) == 1 and sec81[0][1:3] == (0x20, 1) and cur == 0 and rs == (0, 1, 0))
    return ok, str(r)


def fd13_s2b(board, defs):
    ide, ide2 = AtaIde(d13(4096, 1), d13(4096, 2)), AtaIde(d13(4096, 3))
    m = m13(board, defs, ide, ide2)
    cmds = [e for e in ide2.log if e[0] == 'ata-cmd']
    r = dict(reached=m.reached, pres=pv13(m, 'HD_PRES'), n75=m.mem(0x475, 1)[0], units=list(m.mem(PH('HD_UNIT'), 2)), sec_cmds=cmds[:4])
    return r['reached'] and r['pres'] == 2 and r['n75'] == 2 and r['units'] == [0, 1] and not cmds, str(r)


def fd13_s2c(board, defs):
    ide, ide2 = AtaIde(d13(4096, 1)), AtaIde(d13(4096, 2), d13(4096, 3))
    m = m13(board, defs, ide, ide2)
    a81 = rd13(m, 0x81)
    r = dict(reached=m.reached, pres=pv13(m, 'HD_PRES'), units=list(m.mem(PH('HD_UNIT'), 2)), a81=a81, d81=m.mem(0x2000, 8),
             slave_cmds=[e for e in ide2.log if e[0] == 'ata-cmd' and e[1] == 1][:3])
    return (r['reached'] and r['pres'] == 2 and r['units'] == [0, 2] and a81 == 0 and r['d81'] == b'DISK0002' and not r['slave_cmds']), str(r)


def fd13_s3(board, defs):
    out = {}
    for tag, dd in (('fd13', defs + ('-DM19_NO_PARTGEO', '-DM19_NO_SMALLHD')), ('no13', defs + NO13)):      # v0.95: part_geo needs FD-13, and reads the primary disk's sector 0: off on both
        # sides. The short disk calls (HD_SMALL, priv.inc) need FD-13 too and select a unit once a command, not twice: off on both sides as well
        ide, ide2 = LogIde(d13(4096, 1)), LogIde(float_value=0xFF)
        m = m13(board, dd, ide, ide2)
        out[tag] = (m.reached, ide.acc, ide2.acc, ide2.srst_count, t13(m))
    f, n = out['fd13'], out['no13']
    same = f[1] == n[1]
    first = next((i for i, (x, y) in enumerate(zip(f[1], n[1])) if x != y), None) if not same else None
    r = dict(reached=(f[0], n[0]), primary_same=same, primary_accesses=(len(f[1]), len(n[1])), first_diff=first, sec_accesses=len(f[2]), sec_srst=f[3],
             sec_line='Secondary' in f[4] or f[4].count('IDE channel') != n[4].count('IDE channel'))
    ok = f[0] and n[0] and same and len(f[1]) > 100 and len(f[2]) <= 24 and f[3] == 0 and not r['sec_line']
    return ok, str(r)


def fd13_s4(board, defs):
    ide, ide2 = AtaIde(d13(4096, 1)), AtaIde(d13(4096, 2, stuck_busy=True), d13(4096, 3))
    m = m13(board, defs, ide, ide2, max_insn=900_000_000)
    t = t13(m)
    a = rd13(m, 0x80)
    p2 = ide2.polls
    lo, hi = (W10 - 1) * INNER, (W31 - 1) * INNER
    r = dict(reached=m.reached, line=t.count('Secondary IDE master: no answer (timed out)'), pres=pv13(m, 'HD_PRES'), a80=a, d80=m.mem(0x2000, 8),
             st=list(m.mem(PH('HD_ST'), 4)), slave_cmds=[e for e in ide2.log if e[0] == 'ata-cmd' and e[1] == 1][:3], polls=p2, floor10=lo, floor31=hi)
    ok = (r['reached'] and r['line'] == 1 and r['pres'] == 1 and a == 0 and r['d80'] == b'DISK0001' and r['st'][2] == 3 and not r['slave_cmds'] and lo <= p2 < hi)
    return ok, str(r)


def fd13_s5(board, defs):
    chs = AtaDev(6800, lba=False, chs=(100, 4, 17), model='FD13 CHS DISK', serial='FD13CHS1', content=media13(6800, 3))
    ide, ide2 = AtaIde(d13(4096, 1)), AtaIde(None, chs)
    m = m13(board, defs, ide, ide2)
    t = t13(m)
    a = rd13(m, 0x81, cx=1, dh=1)                      # C0 H1 S1: LBA 17 (logical = physical: 100 cylinders, 4 heads, 17 sectors)
    tf = [x for x in ide2.tf if x[1] == 0x20]
    r = dict(reached=m.reached, pres=pv13(m, 'HD_PRES'), units=list(m.mem(PH('HD_UNIT'), 2)), line='Hard disk 1: 3 MB, CHS ' in t,
             i91=('ata-cmd', 1, 0x91, 4, 17) in ide2.log, a=a, sec17=m.mem(0x2000, 512) == media13(6800, 3)[17 * 512:18 * 512], tf=tf[-1:], bit6=chs.bit6)
    ok = (r['reached'] and r['pres'] == 2 and r['units'] == [0, 3] and r['line'] and r['i91'] and a == 0 and r['sec17'] and tf and all(x[0] == 1 and not x[6] & 0x40 for x in tf)
          and chs.bit6 == 0)
    return ok, str(r)


ZIP13 = bytes(b'ZIP!' + bytes(506) + b'\x55\xAA') + bytes(8191 * 512)


def fd13_s6(board, defs):
    ide, ide2 = AtaIde(Dev('zip', ZIP13)), AtaIde(d13(4096, 5))
    m = m13(board, defs, ide, ide2)
    a80 = rd13(m, 0x80); d80 = m.mem(0x2000, 8)
    a81 = rd13(m, 0x81, es=0x0300); d81 = m.mem(0x3000, 4)
    r = dict(reached=m.reached, zip=pv13(m, 'ZIP_DRV'), a80=a80, d80=d80, a81=a81, d81=d81)
    return r['reached'] and r['zip'] == 0x81 and a80 == 0 and d80 == b'DISK0005' and a81 == 0 and d81 == b'ZIP!', str(r)


def fd13_s7(board, defs):
    ide, ide2 = CountIde(d13(4096, 1)), AtaIde(d13(4096, 4))
    m = m13(board, defs, ide, ide2, cmos=cmos6(0x05))
    a = rd13(m, 0x80)
    r = dict(reached=m.reached, primary=ide.acc[:4], n75=m.mem(0x475, 1)[0], a80=a, d80=m.mem(0x2000, 8))
    ok = r['reached'] and ide.acc in ([], [('rd', 0x3F6)]) and r['n75'] == 1 and a == 0 and r['d80'] == b'DISK0004'
    return ok, str(r)


for board in BOARDS:
    for nm, fn, what in (('S1', fd13_s1, 'a disk on the secondary only: found, 80h, INT 13h reads it, INT 19h boots it with DL = 80h'),
                         ('S2', fd13_s2, 'disks on both channels: primary 80h, secondary 81h, 40:75 = 2, each reads its own (81h: no primary access, count 1 on the secondary); HD_CUR 0 after the call; AH=00h on 81h resets the secondary only'),
                         ('S2c', fd13_s2c, 'a primary master and two secondary disks: units 0, 2 are 80h, 81h; the secondary slave gets no command (two fixed disks at most)'),
                         ('S5', fd13_s5, 'a CHS-only disk as the secondary slave (unit 3): 81h in CHS mode, 91h with its geometry, no bit 6, a CHS read lands on LBA 17'),
                         ('S6', fd13_s6, 'a Zip on the primary, a disk on the secondary: disk 80h, Zip 81h, a read of each after the other returns its own medium'),
                         ('S7', fd13_s7, 'FD-06 None with a secondary disk: the primary untouched (atapi_init\'s one Alternate Status read), the secondary disk is 80h, 40:75 = 1')):
        ok, msg = fn(board, ())
        check(f'FD13 {nm} [{board}] {what} (gap audit FD-13)', ok, msg)
        ok, msg = fn(board, NO13)
        red(f'FD13 {nm} [{board}] -- fails with -DM18_NO_FD13 (M17: the primary channel only)', not ok, msg)
    for defs in ((), NO13):
        ok, msg = fd13_s2b(board, defs)
        check(f'FD13 S2b [{board} {" ".join(defs) or "default"}] two primary disks and a secondary one: two fixed disks, the secondary gets no command', ok, msg)
    ok, msg = fd13_s3(board, ())
    check(f'FD13 S3 [{board}] an empty secondary (FFh): the primary sees the -DM18_NO_FD13 build\'s port reads and writes exactly; the secondary costs <= 24 accesses, no SRST, no line', ok, msg)
    ok, msg = fd13_s3(board, ('-DBUG_G1_FFWAIT',))
    red(f'FD13 S3 [{board}] -- fails with BUG_G1_FFWAIT (an FFh bus watched for the 1 s window: the empty secondary is no longer cheap)', not ok, msg)
    ok, msg = fd13_s4(board, ())
    check(f'FD13 S4 [{board}] a secondary master that never comes ready: POST goes on, one line, the primary disk reads, the secondary probe ends within a 10 s budget (D223 item 1)', ok, msg)
    ok, msg = fd13_s4(board, NO13)
    red(f'FD13 S4 [{board}] -- fails with -DM18_NO_FD13', not ok, msg)
    ok, msg = fd13_s4(board, ('-DBUG_FD13_SEC31',))
    red(f'FD13 S4 [{board}] -- fails with BUG_FD13_SEC31 (the secondary given the primary\'s 31 s budget)', not ok, msg)
    ok, msg = fd13_s6(board, ('-DBUG_FD13_KEEPCUR',))
    red(f'FD13 S6 [{board}] -- fails with BUG_FD13_KEEPCUR (HD_CUR left on the secondary unit after INT 13h)', not ok, msg)

print(dict(tally))
sys.exit(1 if tally['FAIL'] or tally['RED-MISSED'] else 0)
