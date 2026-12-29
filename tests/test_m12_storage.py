# SPDX-License-Identifier: MIT
"""M12-STORAGE under Unicorn (evidence U): D43 (an ATA disk without LBA fails closed) and D45 (primary-channel slave fixed ATA disk, 80h / 81h).
A MODELLED channel (tests/ata_model.py: ATA disks, CHS-only disks, a "ghost" slave, next to the ATAPI devices of tests/atapi_model.py): logic only,
not a real controller or drive, nothing here is iron (I) or 86Box (E) evidence.

    python tests/test_m12_storage.py            good build must pass everything; every RED build below must FAIL the named guards
RED builds (NASM -D switches in src/): BUG_CHSLBA (the pre-M12 use of a disk without LBA), BUG_UNIT0 (every ATA command goes to the master),
BUG_ONEDISK (INT 13h knows only drive 80h), BUG_NODEVCHK (no read-back test of the slave's task file), BUG_NOT46 (INT 46h never points at a table),
BUG_ZIP81 (the pre-M12 Zip number rule), M13 BUG_CFA_BIT15 (RD4: the M12 word-0 bit-15 rule that refused a CFA card silently). The Setup/help guards are also driven with the pre-M12 help.txt (git show of the base revision)."""
import sys, struct, subprocess, re, pathlib
sys.path.insert(0, 'tests')
from harness import *
from setupnav import SetupNav
from priv import P, PH, PRIV_SEG
from screen import Screen, CLEAR, LOG, setup_any
from atapi_model import Dev
from ata_model import AtaDev, AtaIde
import test_setup as TS

SETTLE_ = int(re.search(r'^HD_POST_SETTLE\s+equ\s+(\d+)', (pathlib.Path(__file__).resolve().parent.parent / 'src/core/int13.asm').read_text(), re.M).group(1))
BASE_REV = '89a92aa'                      # main when M12 started (the pre-M12 sources, for the RED help fixture)
UP_, DN_, LF_, RT_, TAB_, ENT_, F10_ = 0x4800, 0x5000, 0x4B00, 0x4D00, 0x0F09, 0x1C0D, 0x4400


def pat(s, seed, n=512):
    return bytes((s * 13 + i * 5 + seed) & 255 for i in range(n))


def media(sectors, seed, boot=True, nfill=64):
    """a disk image: sector s (s < nfill) = pat(s, seed); sector 0 starts with a tag and ends in 55AA when `boot`"""
    b = bytearray(sectors * 512)
    for s in range(min(sectors, nfill)):
        b[s * 512:(s + 1) * 512] = pat(s, seed)
    b[0:8] = b'DISK%04d' % seed
    if boot:
        b[510:512] = b'\x55\xAA'
    else:
        b[510:512] = b'\x00\x00'
    return bytes(b)


def disk(sectors=8192, seed=1, boot=True, lba=True, model=None, **kw):
    if not lba:
        kw.setdefault('refuse91', True)     # M14 A15: a disk without LBA that ACCEPTS 91h is now served in CHS mode (tests/test_m14_a15.py); the D43 refusal is
                                            # kept under test with one that refuses it (refused on both builds: no LBA under M14_NO_A15, 91h refused under A15)
    return AtaDev(sectors, lba=lba, model=model or ('MODEL SEED %d' % seed), serial='SER%04d' % seed, content=media(sectors, seed, boot), **kw)


def zip_image(sectors=8192):
    z = bytearray(b''.join(pat(s, 99) for s in range(sectors)))
    z[510:512] = b'\x55\xAA'
    z[0:4] = b'ZIP!'
    return bytes(z)


def screen(m):
    return Screen.read(m).rows_text(LOG)      # POST text: characters AND the clear attribute (the teletype keeps the attribute under it)


def text(m):
    """the screen's lines, and the lines POST wrote (0.94: the report shows several of them as values, COM1 gets them whole)"""
    s = screen(m); on = {l.strip() for l in s}      # (a line that is on the screen too counts once)
    return '\n'.join(s + [l for l in bytes(m.post_com or b'').decode('latin1').replace('\r', '\n').split('\n') if l.strip() not in on])


def pv(m, name, n=1):
    return int.from_bytes(m.mem(PH(name), n), 'little')


def bd(m, off, n=1):
    return int.from_bytes(m.mem(0x400 + off, n), 'little')


def bootm(img, syms, ide, order=0, zp=0, cd=0, cmos=None, max_insn=20_000_000):
    c = cmos if cmos is not None else cmos_default()
    c[0x39] = order
    c[0x3D] = (cd & 3) << 2 | (zp & 3) << 4
    fix_sums(c)
    m = Machine(img, syms, c, ram_kb=640)
    m.ide = ide
    m.add_card(0x3D4)
    m.boot(0xF0000 + syms['post_setup_hook'], max_insn=max_insn)
    return m


def run19(m, max_insn=6_000_000):
    """INT 19h through the IVT; stops at the first fetch from 7C00h; returns (DL, CS) or None"""
    uc = m.uc
    res = {}

    def cb(uc, addr, size, ud):
        res['dl'] = uc.reg_read(UC_X86_REG_DX) & 255
        res['cs'] = uc.reg_read(UC_X86_REG_CS)
        uc.emu_stop()
    h = uc.hook_add(UC_HOOK_CODE, cb, None, 0x7C00, 0x7C00)
    try:
        m.int(0x19, max_insn=max_insn)
    finally:
        uc.hook_del(h)
    return res or None


def i13(m, **kw):
    r = m.int(0x13, max_insn=6_000_000, **kw)
    return r['ax'] >> 8, bool(r['fl'] & 1), r


def geom08(r):
    cyl = ((r['cx'] >> 8) & 255) | ((r['cx'] >> 6 & 3) << 8)
    return cyl + 1, (r['dx'] >> 8 & 255) + 1, r['cx'] & 0x3F, r['dx'] & 255          # C, H, S, drive count


def table(m, vec):
    off, seg = int.from_bytes(m.mem(vec * 4, 2), 'little'), int.from_bytes(m.mem(vec * 4 + 2, 2), 'little')
    t = m.mem(seg * 16 + off, 16)
    return seg, off, int.from_bytes(t[0:2], 'little'), t[2], t[0x0E]


def setup_screen(m, keys=()):
    """Setup on the machine POST left (private block, IDENTIFY records and all); `keys` are scancodes through the real INT 16h"""
    uc = m.uc
    bda = bytearray(m.mem(0x400, 0x100))
    uc.mem_write(0x9100, bytes([0xCF]))
    uc.mem_write(0x10 * 4, (0x9100).to_bytes(2, 'little') + (0).to_bytes(2, 'little'))
    for i, k in enumerate(keys):
        uc.mem_write(0x41E + 2 * i, k.to_bytes(2, 'little'))
    uc.mem_write(0x41A, (0x1E).to_bytes(2, 'little'))
    uc.mem_write(0x41C, (0x1E + 2 * len(keys)).to_bytes(2, 'little'))
    m.call('setup_main', max_insn=3_000_000)
    return Screen.read(m).rows_text(setup_any())      # Setup text: characters AND one of Setup's own attributes (src/setup/setup.asm)


NAV = SetupNav('pb686'); HD = [NAV.row(x) for x in ('Fixed disk 0 (auto-detected)', 'C/H/S, capacity', 'Translation', 'Fixed disk 1 (auto-detected)')]
def row(scr, r, a=4, b=79):
    return scr[r][a:b].rstrip()


def fields(src):
    """priv.inc fields -> offset, size (sizes of the multi-byte ones are declared here, once)"""
    sizes = {'ZIP_TOT': 4, 'G_CYL': 2, 'G_HDS': 2, 'G_SPT': 2, 'G_TOTLO': 2, 'G_TOTHI': 2, 'FD_TYPEA': 2, 'T41': 16, 'ZIP_CYL': 2, 'EM_LBA': 4,
             'EM_SEG': 2, 'EM_CNT': 2, 'OPT_SEG': 2, 'FD_MST': 4, 'MT_KB': 2, 'MT_FAIL': 24, 'HD_UNIT': 2, 'HD_ST': 2, 'G1_CYL': 2, 'G1_HDS': 2,
             'G1_SPT': 2, 'G1_TOTLO': 2, 'G1_TOTHI': 2, 'T46': 16, 'GW_CYL': 2, 'GW_HDS': 2, 'GW_SPT': 2, 'GW_TOTLO': 2, 'GW_TOTHI': 2,
             'HD_MOD0': 40, 'HD_MOD1': 40, 'PH_HDS': 4, 'PH_SPT': 4}
    sizes['HD_ST'] = 4          # M18 FD-13 (D177, D222), 2026-10-27: HD_ST, PH_HDS, PH_SPT have one byte per ATA unit 0-3; superseded sizes (M12-M17): 2, 2, 2
    return sizes


# ======================================================================================================================================
def run_all(defs, label=''):
    res = {}

    def ck(name, ok, msg=''):
        res[name] = (bool(ok), msg)

    pb = build(defs, board='pb686')
    img, syms = pb
    A15 = '-DM14_NO_A15' not in defs              # M14 A15: the refusal reason and the Setup text of an unsupported disk follow the build
    IDEW = 'ATA' if '-DM18_NO_IDEW' in defs else 'IDE'      # M18 D225 (AR-46 item 3): "IDE" in user-visible text
    WHY = 'INITIALIZE (91h) refused' if A15 else IDEW + ' LBA unavailable'
    UXP2 = '-DM15_NO_UXP2' not in defs             # M15 UXP2 (D98): UX-S-03 and UX-P-03 texts follow the switch (CC-T)
    USET = ('unsupported, not used' if UXP2 else 'unsupported: not served') if A15 else 'unsupported: no %s LBA' % IDEW
    B15 = ': packet (ATAPI) device, not a fixed disk' if UXP2 else ': IDENTIFY word 0 bit 15 set (packet device), not a fixed disk'

    LBA8 = 8192          # 8192 sectors = 8 cylinders x 16 heads x 63 (rounded down: 8)
    LBA20 = 20160        # 20 cylinders of 1008

    # ---------------------------------------------------------------- A. D43: an ATA disk without LBA fails closed
    ide = AtaIde(disk(LBA8, 1, lba=False, model='OLD CHS DISK'))
    m = bootm(img, syms, ide)
    t = text(m)
    ck('A1 CHS-only master: identified and kept (HD_ST[0] = 2, model in the private block), NOT exposed (HD_PRES = 0, 40:75 = 0, no geometry)',
       pv(m, 'HD_ST') == 2 and pv(m, 'HD_PRES') == 0 and bd(m, 0x75) == 0 and pv(m, 'G_CYL', 2) == 0 and
       b'OLD CHS DISK' in b''.join(bytes([m.mem(PH('HD_MOD0') + 2 * i, 2)[1], m.mem(PH('HD_MOD0') + 2 * i, 2)[0]]) for i in range(20)),
       f'ST={pv(m,"HD_ST")} PRES={pv(m,"HD_PRES")} 75={bd(m,0x75)}')
    ck('A2 POST says so: "ATA master: unsupported, ATA LBA unavailable: <model>" and "Hard disk 0: none"',
       IDEW + ' master: unsupported, %s: OLD CHS DISK' % WHY in t and 'Hard disk 0: none' in t, row(screen(m), 4) + ' | ' + row(screen(m), 5))
    ck('A3 no LBA data command (20h/30h/40h) was sent to it during POST, and only IDENTIFY ever was', ide.data_cmds == [] and [e for e in ide.log if e[0] == 'ata-cmd' and e[2] != 0x91] == [('ata-cmd', 0, 0xEC, 0, 0)],
       f'{ide.data_cmds} {ide.log[:4]}')
    outs = {}
    for dl in (0x80, 0x81):
        for ah, cx in ((2, 1), (3, 1), (4, 1), (8, 0), (0x15, 0), (0x41, 0), (0x48, 0)):
            a, cf, r = i13(m, ax=ah << 8 | 1, bx=0x55AA if ah == 0x41 else 0, cx=cx, dx=dl, es=0x0200, ds=0x40)
            outs[(dl, ah)] = (a, cf)
    DISK4 = '-DM19_NO_DISK4' not in defs          # M19 F-DISK-4 (c45b7028): AH=15h on a fixed-disk number with no disk answers AH=00h, CF clear (RV-DISK4)
    want = {k: ((0, False) if DISK4 and k[1] == 0x15 else (1, True)) for k in outs}
    ck('A4 INT 13h on 80h and 81h (read, write, verify, AH=08h, 41h, 48h: AH=01, CF set; AH=15h: AH=00h, CF clear, F-DISK-4, unless M19_NO_DISK4): no such drive, the BDA count unchanged',
       outs == want and bd(m, 0x75) == 0, str({k: v for k, v in outs.items() if v != want[k]}))
    ck('A5 ... and after all of that still no LBA data command reached the disk', ide.data_cmds == [], f'{ide.data_cmds}')
    ck('A5b INT 41h: a table of zeros (cylinders 0); INT 46h: the ROM table of zeros', table(m, 0x41)[2:] == (0, 0, 0) and table(m, 0x46)[0] == 0xF000, f'{table(m, 0x41)} {table(m, 0x46)}')
    r = run19(m)
    t19 = text(m)
    ck('A6 INT 19h: no drive, falls through to INT 18h ("No bootable disk"), no hang, still no data command, a bounded amount of polling',
       r is None and 'No bootable disk' in t19 and ide.data_cmds == [] and ide.polls < 400 + SETTLE_, f'r={r} polls={ide.polls} data={ide.data_cmds}')   # + the post-SRST settle (D62-1), read from int13.asm
    zi = zip_image()
    ide = AtaIde(disk(LBA8, 1, lba=False), Dev('zip', zi))
    m = bootm(img, syms, ide, order=0, zp=2)
    r = run19(m)
    ck('A7 CHS-only master + Zip slave: no exposed hard disk, so the Zip takes 80h (Zip-as-C:) and INT 19h boots it with DL = 80h; the CHS-only disk got no data command',
       bool(r) and r['dl'] == 0x80 and m.mem(0x7C00, 4) == b'ZIP!' and ide.data_cmds == [] and pv(m, 'ZIP_DRV') == 0x80 and bd(m, 0x75) == 1,
       f'{r} ZIP_DRV={pv(m,"ZIP_DRV"):02X} 75={bd(m,0x75)}')
    # the same with a slave ATA disk that DOES support LBA behind the CHS-only master: the slave is the only fixed disk
    ide = AtaIde(disk(LBA8, 1, lba=False), disk(LBA20, 2))
    m = bootm(img, syms, ide)
    a, cf, r1 = i13(m, ax=0x0201, bx=0, cx=1, dx=0x80, es=0x0200)
    ck('A8 CHS-only master + LBA slave: the slave is fixed disk 80h (contiguous numbers; the unsupported disk takes none), count 1, a read of 80h reads the SLAVE, the master got no data command',
       pv(m, 'HD_PRES') == 1 and bd(m, 0x75) == 1 and pv(m, 'HD_UNIT') == 1 and a == 0 and m.mem(0x2000, 8) == b'DISK0002' and
       [c for c in ide.data_cmds if c[0] == 0] == [] and [c for c in ide.data_cmds if c[0] == 1] != [], f'a={a:02X} data={ide.data_cmds[:3]}')
    ide = AtaIde(disk(LBA8, 1), disk(LBA20, 2, lba=False))
    m = bootm(img, syms, ide)
    a, cf, r1 = i13(m, ax=0x0201, bx=0, cx=1, dx=0x81, es=0x0200)
    t = text(m)
    ck('A9 LBA master + CHS-only slave: one fixed disk, 81h is "no such drive", POST says "ATA slave: unsupported ...", the slave got no data command',
       pv(m, 'HD_PRES') == 1 and bd(m, 0x75) == 1 and a == 1 and cf and IDEW + ' slave: unsupported, ' + WHY in t and [c for c in ide.data_cmds if c[0] == 1] == [] and
       'Hard disk 0: ' in t, f'a={a:02X}')

    # ---------------------------------------------------------------- B. positive: an LBA master alone is exactly what it was
    ide = AtaIde(disk(LBA8, 1))
    m = bootm(img, syms, ide)
    t = text(m)
    a, cf, r = i13(m, ax=0x0801, dx=0x80)
    g = geom08(r)
    a2, cf2, r2 = i13(m, ax=0x0201, bx=0, cx=2, dx=0x80, es=0x0200)
    ck('B1 LBA master alone: "Hard disk 0: 4 MB", HD_PRES = 1, 40:75 = 1, AH=08h 8/16/63 and DL = 1, INT 13h read returns the disk\'s sector, 81h is no drive',
       'Hard disk 0: 4 MB' in t and 'Hard disk 1' not in t and pv(m, 'HD_PRES') == 1 and bd(m, 0x75) == 1 and g == (8, 16, 63, 1) and a2 == 0 and
       m.mem(0x2000, 512) == pat(1, 1) and i13(m, ax=0x0201, bx=0, cx=1, dx=0x81, es=0x0200)[0] == 1, f'{g} a2={a2:02X}')
    ck('B2 LBA master alone: INT 41h = the private-block table with 8/16/63, INT 46h = the ROM table of zeros, HD_UNIT[0] = 0',
       table(m, 0x41) == (PRIV_SEG, P['T41'], 8, 16, 63) and table(m, 0x46)[0] == 0xF000 and table(m, 0x46)[2:] == (0, 0, 0) and pv(m, 'HD_UNIT') == 0, f'{table(m,0x41)} {table(m,0x46)}')
    # write path to the model, read back
    w = bytes((i * 3 + 5) & 255 for i in range(512))
    m.uc.mem_write(0x3000, w)
    a, cf, r = i13(m, ax=0x0301, bx=0, cx=5, dx=0x80, es=0x0300)
    ck('B3 LBA master alone: INT 13h write then the model holds the data on the MASTER', a == 0 and bytes(ide.dev[0].media[4 * 512:5 * 512]) == w and ('ata-write', 0, 4) in ide.log, f'a={a:02X}')

    # ---------------------------------------------------------------- C. D45: master + slave
    ide = AtaIde(disk(LBA8, 1), disk(LBA20, 2))
    m = bootm(img, syms, ide)
    t = text(m)
    ck('C1 master + slave: "Hard disk 0: 4 MB" and "Hard disk 1: 9 MB", HD_PRES = 2, 40:75 = 2, HD_UNIT = (0, 1), HD_ST = (1, 1)',
       'Hard disk 0: 4 MB' in t and 'Hard disk 1: 9 MB' in t and pv(m, 'HD_PRES') == 2 and bd(m, 0x75) == 2 and
       int.from_bytes(m.mem(PH('HD_UNIT'), 2), 'little') == 0x0100 and int.from_bytes(m.mem(PH('HD_ST'), 2), 'little') == 0x0101, repr(screen(m)[4:7]))
    a0, _, r0 = i13(m, ax=0x0201, bx=0, cx=3, dx=0x80, es=0x0200)
    d0 = m.mem(0x2000, 512)
    a1, _, r1 = i13(m, ax=0x0201, bx=0, cx=3, dx=0x81, es=0x0300)
    d1 = m.mem(0x3000, 512)
    ck('C2 INT 13h 80h reads the MASTER\'s sector, 81h the SLAVE\'s (different contents), each command went to its own unit',
       a0 == 0 and a1 == 0 and d0 == pat(2, 1) and d1 == pat(2, 2) and d0 != d1 and (0, 0x20, 2, 1) in ide.data_cmds and (1, 0x20, 2, 1) in ide.data_cmds, f'{a0:02X} {a1:02X} {ide.data_cmds[-3:]}')
    _, _, r80 = i13(m, ax=0x0800, dx=0x80)
    _, _, r81 = i13(m, ax=0x0800, dx=0x81)
    ck('C3 AH=08h: 80h = 8/16/63, 81h = 20/16/63, both report DL = 2 (AT: the number of fixed disks)', geom08(r80) == (8, 16, 63, 2) and geom08(r81) == (20, 16, 63, 2), f'{geom08(r80)} {geom08(r81)}')
    t80 = i13(m, ax=0x1500, dx=0x80)[2]
    t81 = i13(m, ax=0x1500, dx=0x81)[2]
    n80 = (t80['cx'] & 0xFFFF) << 16 | (t80['dx'] & 0xFFFF)
    n81 = (t81['cx'] & 0xFFFF) << 16 | (t81['dx'] & 0xFFFF)
    ck('C4 AH=15h: type 3 with the sector counts of each disk (8192 and 20160)', t80['ax'] >> 8 == 3 and t81['ax'] >> 8 == 3 and (n80, n81) == (LBA8, LBA20), f'{n80} {n81}')
    ck('C5 INT 41h = disk 80h (8/16/63), INT 46h = disk 81h (20/16/63) in the private block', table(m, 0x41) == (PRIV_SEG, P['T41'], 8, 16, 63) and table(m, 0x46) == (PRIV_SEG, P['T46'], 20, 16, 63), f'{table(m,0x41)} {table(m,0x46)}')
    a, cf, _ = i13(m, ax=0x0201, bx=0, cx=1, dx=0x82, es=0x0200)
    ck('C6 82h is no drive (AH=01, CF)', a == 1 and cf, f'{a:02X}')
    w = bytes((i * 7 + 1) & 255 for i in range(512))
    m.uc.mem_write(0x4000, w)
    before0 = bytes(ide.dev[0].media)
    a, cf, _ = i13(m, ax=0x0301, bx=0, cx=9, dx=0x81, es=0x0400)
    ck('C7 a write to 81h lands on the SLAVE\'s media (sector 8) and leaves the master\'s media untouched', a == 0 and bytes(ide.dev[1].media[8 * 512:9 * 512]) == w and bytes(ide.dev[0].media) == before0, f'{a:02X}')
    dap = struct.pack('<BBHHHQ', 0x10, 0, 2, 0x0000, 0x0500, 6)
    m.uc.mem_write(0x520, dap)
    r = m.int(0x13, ax=0x4200, dx=0x81, ds=0, si=0x520, max_insn=6_000_000)
    ck('C8 AH=42h on 81h reads 2 sectors from the SLAVE', not r['fl'] & 1 and m.mem(0x5000, 1024) == pat(6, 2) + pat(7, 2), f'{r["ax"]>>8:02X}')
    r = m.int(0x13, ax=0x4800, dx=0x81, ds=0, si=0x600, max_insn=6_000_000)
    ck('C9 AH=48h on 81h reports the slave\'s 20160 sectors', not r['fl'] & 1 and int.from_bytes(m.mem(0x600 + 16, 4), 'little') == LBA20, f'{r["ax"]>>8:02X}')
    ide_boot = AtaIde(disk(LBA8, 1), disk(LBA20, 2))
    m = bootm(img, syms, ide_boot)
    r = run19(m)
    ck('C10 INT 19h boots the FIRST fixed disk (80h, the master): DL = 80h and the master\'s sector 0 at 0000:7C00', bool(r) and r['dl'] == 0x80 and m.mem(0x7C00, 8) == b'DISK0001', f'{r}')
    ide_boot = AtaIde(disk(LBA8, 1, boot=False), disk(LBA20, 2))
    m = bootm(img, syms, ide_boot)
    r = run19(m)
    ck('C11 80h readable but not bootable: the attempt list moves on (INT 18h), it does NOT boot 81h (AT behaviour: C: is drive 80h)', r is None and 'No bootable disk' in text(m), f'{r}')

    # ---------------------------------------------------------------- D. master-only, slave-only, ATAPI neighbours, ghost
    ide = AtaIde(None, disk(LBA20, 2))
    m = bootm(img, syms, ide)
    t = text(m)
    a, _, _ = i13(m, ax=0x0201, bx=0, cx=1, dx=0x80, es=0x0200)
    r = run19(m)
    ck('D1 slave-only: "Hard disk 0: 9 MB" (the slave, drive 80h), count 1, a read of 80h reads the slave, INT 19h boots it with DL = 80h, 81h is no drive',
       'Hard disk 0: 9 MB' in t and pv(m, 'HD_PRES') == 1 and bd(m, 0x75) == 1 and pv(m, 'HD_UNIT') == 1 and a == 0 and m.mem(0x2000, 8) == b'DISK0002' and bool(r) and r['dl'] == 0x80 and
       i13(m, ax=0x0201, bx=0, cx=1, dx=0x81, es=0x0200)[0] == 1, f'{a:02X} {r}')
    ide = AtaIde(disk(LBA8, 1), None)
    m = bootm(img, syms, ide)
    ck('D2 master-only: one fixed disk, nothing probed at the slave but status reads (no command written to unit 1)', pv(m, 'HD_PRES') == 1 and bd(m, 0x75) == 1 and pv(m, 'HD_ST', 2) == 1 and all(e[1] != 1 for e in ide.log if e[0] == 'ata-cmd'), f'{ide.log[:3]}')
    ide = AtaIde(disk(LBA8, 1), None, ghost=True)
    m = bootm(img, syms, ide)
    ck('D3 a GHOST slave (the bridge answers for an absent slave with the master\'s status and IDENTIFY; its own task-file registers do not hold what is written): not a disk. HD_PRES = 1, 40:75 = 1, HD_ST[1] = 0',
       pv(m, 'HD_PRES') == 1 and bd(m, 0x75) == 1 and int.from_bytes(m.mem(PH('HD_ST'), 2), 'little') == 0x0001, f'PRES={pv(m,"HD_PRES")} ST={m.mem(PH("HD_ST"),2).hex()}')
    cd = eltorito_cd()
    ide = AtaIde(Dev('cd', cd, 'ATLAS CD MODEL'), disk(LBA20, 2))
    m = bootm(img, syms, ide)
    t = text(m)
    ck('D4 ATAPI CD-ROM master + ATA slave: the CD is not an ATA disk (no "Fixed disk" line for it, AT_T0 = 1), the slave is 80h, E0h is still the CD',
       pv(m, 'AT_T0') == 1 and pv(m, 'HD_PRES') == 1 and pv(m, 'HD_UNIT') == 1 and pv(m, 'HD_ST', 2) == 0x0100 and 'Hard disk 0: 9 MB' in t and 'Hard disk 1' not in t and bd(m, 0x75) == 1 and
       i13(m, ax=0x0201, bx=0, cx=1, dx=0x80, es=0x0200)[0] == 0 and m.mem(0x2000, 8) == b'DISK0002', f'T0={pv(m,"AT_T0")} ST={m.mem(PH("HD_ST"),2).hex()}')
    ide = AtaIde(disk(LBA8, 1), Dev('zip', zi))
    m = bootm(img, syms, ide)
    ck('D5 ATA master + Zip slave (as before M12): the Zip is fixed disk 81h, count 2; 80h is the ATA disk, 81h reads the Zip', pv(m, 'ZIP_DRV') == 0x81 and bd(m, 0x75) == 2 and pv(m, 'HD_PRES') == 1 and
       i13(m, ax=0x0201, bx=0, cx=1, dx=0x81, es=0x0200)[0] == 0 and m.mem(0x2000, 4) == b'ZIP!', f'{pv(m,"ZIP_DRV"):02X}')
    ide = AtaIde(Dev('zip', zi), disk(LBA20, 2))
    m = bootm(img, syms, ide)
    a80 = i13(m, ax=0x0201, bx=0, cx=1, dx=0x80, es=0x0200)[0]
    d80 = m.mem(0x2000, 8)
    a81 = i13(m, ax=0x0201, bx=0, cx=1, dx=0x81, es=0x0300)[0]
    ck('D6 Zip master + ATA slave: the ATA disk is 80h (it comes first), the Zip is 81h; each reads its own medium', pv(m, 'ZIP_DRV') == 0x81 and pv(m, 'AT_T0') == 2 and pv(m, 'HD_UNIT') == 1 and a80 == 0 and a81 == 0 and
       d80 == b'DISK0002' and m.mem(0x3000, 4) == b'ZIP!', f'{pv(m,"ZIP_DRV"):02X} {a80:02X} {a81:02X}')
    ide = AtaIde(Dev('zip', zi))
    m = bootm(img, syms, ide, zp=1)
    r = run19(m)
    ck('D7 Zip-as-C: with NO ATA disk the Zip is 80h, 40:75 = 1, and it boots with DL = 80h', pv(m, 'ZIP_DRV') == 0x80 and bd(m, 0x75) == 1 and pv(m, 'HD_PRES') == 0 and bool(r) and r['dl'] == 0x80, f'{r}')
    # the Zip number rule at HD_PRES = 2: on the primary channel both units are then ATA disks, so no Zip can sit there; the RULE (80h + the number of ATA fixed disks) is driven
    # synthetically: two disks found, then the slave swapped for a Zip and ATAPI detection run again (a secondary channel would make this real; out of scope, D49)
    ide = AtaIde(disk(LBA8, 1), disk(LBA20, 2))
    m = bootm(img, syms, ide)
    ide.dev[1] = Dev('zip', zi)
    m.uc.mem_write(PH('ZIP_DRV'), b'\x00')
    m.uc.mem_write(0x475, b'\x02')
    ide.sel = 0
    m.call('atapi_init', max_insn=80_000_000)
    ck('D8 Zip number at two ATA fixed disks (synthetic, see comment): 82h, 40:75 = 3', pv(m, 'ZIP_DRV') == 0x82 and bd(m, 0x75) == 3, f'{pv(m,"ZIP_DRV"):02X} 75={bd(m,0x75)}')

    # ---------------------------------------------------------------- E. Setup shows both disks, with help
    def setup_of(ide, keys=(), cmos=None):
        m = bootm(img, syms, ide, cmos=cmos)
        return m, setup_screen(m, keys)
    m, s = setup_of(AtaIde(disk(LBA8, 1, model='FIRST MODEL'), disk(LBA20, 2, model='SECOND MODEL')))
    r8, r9, r10, r11 = (row(s, r) for r in HD)
    ck('E1 Setup, master + slave: row 0.8 = master model, 0.9 = 8/16/63 and 4 MB, 0.11 = "Fixed disk 1" (M15 UXP UX-17, CC-T) with the slave\'s model, 9 MB and drive 81h',
       'Fixed disk 0' in r8 and 'FIRST MODEL' in r8 and '8/16/63' in r9 and 'LBA28' in r10 and '4 MB' in r9 and 'Fixed disk 1' in r11 and 'SECOND MODEL' in r11 and '9 MB' in r11 and r11.endswith('81h'), f'{r8!r} {r9!r} {r11!r}')
    m, s = setup_of(AtaIde(disk(LBA8, 1, model='FIRST MODEL'), None))
    r8, r11 = row(s, HD[0]), row(s, HD[3])
    ck('E2 Setup, master only (single-disk display as before): 0.8 = the model, 0.11 = None', 'FIRST MODEL' in r8 and r11.endswith('None'), f'{r8!r} {r11!r}')
    m, s = setup_of(AtaIde(disk(LBA8, 1, lba=False, model='OLD CHS DISK'), None))
    r8, r9, r10, r11 = (row(s, r) for r in HD)
    ck('E3 Setup, CHS-only master: 0.8 shows the model and "unsupported: no ATA LBA", 0.9 shows a dash (nothing is given to DOS), 0.10 a dash too (0.94: no translation to show for a disk that is not used), 0.11 = None',
       'OLD CHS DISK' in r8 and USET in r8 and r9.endswith('-') and r10.split() == ['Translation', '-'] and r11.endswith('None'), f'{r8!r} {r9!r} {r10!r} {r11!r}')
    m, s = setup_of(AtaIde(None, disk(LBA20, 2, model='SECOND MODEL')))
    r8, r11 = row(s, HD[0]), row(s, HD[3])
    ck('E4 Setup, slave only: 0.8 = None, 0.11 shows the slave with drive 80h', r8.endswith('None') and 'SECOND MODEL' in r11 and r11.endswith('80h'), f'{r8!r} {r11!r}')
    m, s = setup_of(AtaIde(disk(LBA8, 1), disk(LBA20, 2, lba=False, model='SLAVE CHS')))
    r11 = row(s, HD[3])
    ck('E5 Setup, LBA master + CHS-only slave: 0.11 = "SLAVE CHS" and "unsupported: no ATA LBA"', 'SLAVE CHS' in r11 and USET in r11, f'{r11!r}')
    m, s = setup_of(AtaIde(disk(LBA8, 1), disk(LBA20, 2)), keys=NAV.keys('Fixed disk 1 (auto-detected)'))
    ck('E6 selecting item 0.11 shows ITS help (two lines, the help rows)', row(s, NAV.HELP).startswith('Shows the slave disk') and ('No %s LBA: CHS mode' % IDEW if A15 else 'No %s LBA: unsupported' % IDEW) in row(s, NAV.HELP + 1), f'{row(s, NAV.HELP)!r} {row(s, NAV.HELP + 1)!r}')
    m, s = setup_of(AtaIde(disk(LBA8, 1), disk(LBA20, 2)), keys=NAV.keys('Fixed disk 0 (auto-detected)'))
    ck('E7 selecting item 0.8 shows the new help: no slave-not-detected claim, the no-LBA rule instead', 'not detected' not in row(s, NAV.HELP + 1) and 'No %s LBA' % IDEW in row(s, NAV.HELP + 1), f'{row(s, NAV.HELP + 1)!r}')
    hlp = (ROOT / 'src/setup/help.txt').read_text(encoding='utf-8')
    ck('E8 help.txt carries no sentence that a slave disk is not detected', 'slave disk is not detected' not in hlp.lower() and 'A slave disk is not' not in hlp, '')

    # ---------------------------------------------------------------- F. CMOS-visible state (86box-neat: the board whose CMOS Atlas owns) and the foreign-CMOS board
    neat = build(defs, board='86box-neat')
    ide = AtaIde(disk(LBA8, 1), disk(LBA20, 2))
    m = bootm(neat[0], neat[1], ide)
    c = m.cmos
    ck('F1 [86box-neat] master + slave: CMOS 12h = FFh (drive C: and D: type Fh), 19h = 1Ah = 2Fh (type 47), drive C geometry at 1Bh = 8/16/63, drive D at 24h = 20/16/63, checksum valid',
       c[0x12] == 0xFF and c[0x19] == 0x2F and c[0x1A] == 0x2F and (c[0x1B] | c[0x1C] << 8, c[0x1D], c[0x23]) == (8, 16, 63) and (c[0x24] | c[0x25] << 8, c[0x26], c[0x2C]) == (20, 16, 63) and
       (c[0x2A] | c[0x2B] << 8) == 20 and sums_ok(c), f'12h={c[0x12]:02X} 19h={c[0x19]:02X} 1Ah={c[0x1A]:02X} C={c[0x1B]|c[0x1C]<<8}/{c[0x1D]}/{c[0x23]} D={c[0x24]|c[0x25]<<8}/{c[0x26]}/{c[0x2C]}')
    ide = AtaIde(disk(LBA8, 1), None)
    m = bootm(neat[0], neat[1], ide)
    c = m.cmos
    ck('F2 [86box-neat] master only (as before): CMOS 12h = F0h, 19h = 2Fh, drive C geometry 8/16/63, no drive D type', c[0x12] == 0xF0 and c[0x19] == 0x2F and (c[0x1B] | c[0x1C] << 8, c[0x1D], c[0x23]) == (8, 16, 63) and c[0x1A] == 0, f'12h={c[0x12]:02X} 1Ah={c[0x1A]:02X}')
    ide = AtaIde(disk(LBA8, 1, lba=False), None)
    m = bootm(neat[0], neat[1], ide)
    c = m.cmos
    ck('F3 [86box-neat] CHS-only master: no fixed disk in CMOS (12h = 00h, 19h = 00h): the CMOS does not advertise a disk Atlas will not serve', c[0x12] == 0 and c[0x19] == 0, f'12h={c[0x12]:02X} 19h={c[0x19]:02X}')
    c0 = cmos_default()
    c0[0x12] = 0x11
    fix_sums(c0)
    ide = AtaIde(disk(LBA8, 1), disk(LBA20, 2))
    m = bootm(img, syms, ide, cmos=bytearray(c0))
    keep = [0x12] + list(range(0x19, 0x2E))
    for i, r in enumerate(keep):
        c0[r] = (0x40 + i) & 255                      # distinctive values for every drive-type byte
    fix_sums(c0)
    before = bytes(c0)
    m = bootm(img, syms, ide, cmos=bytearray(c0))
    changed = [hex(r) for r in keep if m.cmos[r] != before[r]]
    ck("F4 [pb686, foreign CMOS] master + slave: the stock BIOS's drive-type bytes (12h, 19h-2Dh) keep the values they had (Atlas overwrote none of them)", changed == [] and bd(m, 0x75) == 2, f'changed={changed}')

    # ---------------------------------------------------------------- G. the private block: the new fields overlap nothing
    src = (ROOT / 'src/core/priv.inc').read_text()
    sz = fields(src)
    items = sorted((v, k) for k, v in P.items() if not k.startswith(('PRIV_', 'PS_', 'TRC_')))
    bad = [(a, b) for (va, a), (vb, b) in zip(items, items[1:]) if va + sz.get(a, 1) > vb]
    bad += [k for v, k in items if k in sz and not ((0x10 <= v and v + sz[k] <= 0x100) or (0x140 <= v and v + sz[k] <= 0x200)) and k not in ('MT_FAIL',)]
    sizes_known = all(k in P for k in sz)
    ck('G1 priv.inc: every field, with the declared sizes of the multi-byte ones (including the new HD_*, G1_*, GW_*, T46, HD_MOD*), overlaps nothing and lies in 10h-FFh or the M14 runtime extension 140h-1FFh', not bad and sizes_known, f'{bad}')

    # ---------------------------------------------------------------- H. G12: the fixed-disk functions that must DO something (the owner's G12 historical check, 2026-10-09)
    def two():
        ide_ = AtaIde(disk(LBA8, 1), disk(LBA20, 2))
        return ide_, bootm(img, syms, ide_)

    def fn(m, ah, dl, **kw):
        a, cf, r = i13(m, ax=ah << 8, dx=dl, **kw)
        return a, cf

    ide, m = two()
    n0 = ide.srst_count
    r00 = fn(m, 0x00, 0x80)
    after = (i13(m, ax=0x0201, bx=0, cx=2, dx=0x80, es=0x0200)[0], i13(m, ax=0x0201, bx=0, cx=2, dx=0x81, es=0x0300)[0])
    ck('H1 AH=00h on 80h: ONE channel reset (SRST), success, and BOTH disks still read afterwards (the peer is not left unusable)',
       r00 == (0, False) and ide.srst_count - n0 == 1 and after == (0, 0) and m.mem(0x2000, 512) == pat(1, 1) and m.mem(0x3000, 512) == pat(1, 2), f'{r00} srst={ide.srst_count - n0} {after}')
    n0 = ide.srst_count
    r0d = fn(m, 0x0D, 0x81)
    ck('H2 AH=0Dh (alternate reset) on the slave dispatches to the same reset: one SRST, success, the master still reads', r0d == (0, False) and ide.srst_count - n0 == 1 and i13(m, ax=0x0201, bx=0, cx=2, dx=0x80, es=0x0200)[0] == 0, f'{r0d}')
    ide = AtaIde(disk(LBA8, 1, lba=False), disk(LBA20, 2))
    m = bootm(img, syms, ide)
    n0 = ide.srst_count
    r = fn(m, 0x00, 0x80)
    ck('H3 AH=00h with a CHS-only master and an exposed slave (= 80h): reset once, success, the slave reads; the CHS-only disk still got no data command', r == (0, False) and ide.srst_count - n0 == 1 and i13(m, ax=0x0201, bx=0, cx=1, dx=0x80, es=0x0200)[0] == 0 and [c for c in ide.data_cmds if c[0] == 0] == [], f'{r}')
    ide = AtaIde()
    m = bootm(img, syms, ide)
    r = [fn(m, ah, 0x80) for ah in (0x00, 0x0D, 0x0C, 0x10, 0x11, 0x14, 0x09)] + [fn(m, 0x47, 0x80, ds=0x40, si=0x200)]
    ck('H4 no fixed disk at all (absent/absent): every one of the eight functions on 80h fails AH=01 / CF and nothing is sent to the channel (no SRST, no command)', all(x == (1, True) for x in r) and ide.srst_count == 0 and ide.log == [], f'{r}')
    ide = AtaIde(disk(LBA8, 1, lba=False))
    m = bootm(img, syms, ide)
    n0, l0 = ide.srst_count, len(ide.log)
    r = [fn(m, ah, 0x80) for ah in (0x00, 0x0D, 0x0C, 0x10, 0x11, 0x14, 0x09)]
    ck('H5 an unsupported (CHS-only) disk: the same functions fail AH=01 and never reach it (no SRST, no command after POST)', all(x == (1, True) for x in r) and ide.srst_count == n0 and len(ide.log) == l0, f'{r}')
    ide, m = two()
    ok10 = [fn(m, 0x10, d) for d in (0x80, 0x81)] + [fn(m, 0x11, d) for d in (0x80, 0x81)]
    ide.dev[1].status, ide.dev[1].not_ready = 0x10, True
    nr = [fn(m, 0x10, 0x81), fn(m, 0x11, 0x81)]
    ck('H6 AH=10h / AH=11h: success while the drive is ready (80h, 81h); AAh (not ready) when the SLAVE\'s DRDY is clear; the master stays ready', ok10 == [(0, False)] * 4 and nr == [(0xAA, True)] * 2 and fn(m, 0x10, 0x80) == (0, False), f'{ok10} {nr}')
    ide, m = two()
    r_in = i13(m, ax=0x0C00, cx=(7 << 8) | 1, dx=0x0F80)[0]            # master: cylinder 7 (max), head 15, sector 1
    r_out = i13(m, ax=0x0C00, cx=(8 << 8) | 1, dx=0x0080)                  # master: cylinder 8 does not exist
    r_in1 = i13(m, ax=0x0C00, cx=(19 << 8) | 1, dx=0x0F81)[0]           # slave: cylinder 19 (max of 20)
    r_out1 = i13(m, ax=0x0C00, cx=(20 << 8) | 1, dx=0x0081)
    ide.dev[0].status, ide.dev[0].not_ready = 0x10, True
    r_nr = i13(m, ax=0x0C00, cx=(1 << 8) | 1, dx=0x0080)
    ck('H7 AH=0Ch seek: inside the geometry succeeds (master cyl 7, slave cyl 19), outside fails 40h (seek failed) on each, and a master that is not ready gives AAh',
       r_in == 0 and r_out[0] == 0x40 and r_out[1] and r_in1 == 0 and r_out1[0] == 0x40 and r_out1[1] and r_nr[0] == 0xAA, f'{r_in} {r_out[:2]} {r_in1} {r_out1[:2]} {r_nr[:2]}')
    ide, m = two()
    d_ = [fn(m, 0x14, 0x80), fn(m, 0x14, 0x81)]
    ran = list(ide.diag_log)
    ide.dev[1].diag_fail = True
    d_slave_fail_seen_by_master = fn(m, 0x14, 0x80)
    d_slave_fail = fn(m, 0x14, 0x81)
    ide.dev[1].diag_fail = False
    ide.dev[0].diag_fail = True
    d_master_fail = fn(m, 0x14, 0x80)
    ck('H8 AH=14h: EXECUTE DEVICE DIAGNOSTIC reaches the device (model saw 90h for unit 0 and unit 1) and passes (0); a failing slave is reported by the master (bit 7) AND by the slave itself, a failing master by the master: AH=20h each',
       d_ == [(0, False)] * 2 and [u for u, c in ran] == [0, 1] and d_slave_fail_seen_by_master == (0x20, True) and d_slave_fail == (0x20, True) and d_master_fail == (0x20, True), f'{d_} {ran} {d_slave_fail_seen_by_master} {d_slave_fail} {d_master_fail}')
    ide, m = two()
    p09 = [fn(m, 0x09, 0x80), fn(m, 0x09, 0x81)]
    bad = bytearray(16)
    bad[0:2] = (99).to_bytes(2, 'little')
    bad[2] = 16
    bad[0x0E] = 63
    m.uc.mem_write(0x7000, bytes(bad))
    m.uc.mem_write(0x46 * 4, (0x7000).to_bytes(2, 'little') + (0).to_bytes(2, 'little'))
    p09b = [fn(m, 0x09, 0x81), fn(m, 0x09, 0x80)]
    ide.dev[0].status, ide.dev[0].not_ready = 0x10, True
    p09c = fn(m, 0x09, 0x80)
    ck('H9 AH=09h: success while INT 41h / 46h still describe the geometry Atlas gave; AH=07h (drive parameter activity failed) when INT 46h is repointed at another geometry (slave) while the master is still fine; AAh when the drive is not ready',
       p09 == [(0, False)] * 2 and p09b == [(7, True), (0, False)] and p09c == (0xAA, True), f'{p09} {p09b} {p09c}')
    ide, m = two()

    def dap(lba, size=0x10, hi=0):
        m.uc.mem_write(0x520, struct.pack('<BBHHHQ', size, 0, 1, 0, 0x0500, lba) if not hi else struct.pack('<BBHHHQ', size, 0, 1, 0, 0x0500, lba | hi << 32))
    res47 = {}
    for name, dl, lba, kw in (('m_ok', 0x80, LBA8 - 1, {}), ('m_end', 0x80, LBA8, {}), ('s_ok', 0x81, LBA20 - 1, {}), ('s_end', 0x81, LBA20, {}), ('size8', 0x80, 1, {'size': 8}), ('hi', 0x80, 1, {'hi': 1})):
        dap(lba, **kw)
        r = m.int(0x13, ax=0x4700, dx=dl, ds=0, si=0x520, max_insn=6_000_000)
        res47[name] = (r['ax'] >> 8, bool(r['fl'] & 1))
    r41 = m.int(0x13, ax=0x4100, bx=0x55AA, dx=0x81)
    ck('H10 AH=47h (EDD extended seek): last sector of each disk succeeds, one past it fails 40h (seek failed; D60 Q3 audit, was 04h), packet size 8 fails 01h, a non-zero high LBA fails 01h; AH=41h still advertises the extended-access subset (CX bit 0) it belongs to',
       res47 == {'m_ok': (0, False), 'm_end': (0x40, True), 's_ok': (0, False), 's_end': (0x40, True), 'size8': (1, True), 'hi': (1, True)} and r41['bx'] == 0xAA55 and r41['cx'] & 1, f'{res47} cx={r41["cx"]:X}')
    # the data path on the wire: IDENTIFY and read / write / verify (AH=02h, 03h, 04h, 42h, 43h) for both units, with the DEV bit and the LBA bit
    ide, m = two()
    i13(m, ax=0x0201, bx=0, cx=3, dx=0x80, es=0x0200)
    i13(m, ax=0x0201, bx=0, cx=3, dx=0x81, es=0x0200)
    i13(m, ax=0x0301, bx=0, cx=4, dx=0x81, es=0x0200)
    i13(m, ax=0x0401, bx=0, cx=5, dx=0x81)
    i13(m, ax=0x0401, bx=0, cx=5, dx=0x80)
    m.uc.mem_write(0x5000, bytes((i % 251) + 1 for i in range(512)))
    m.uc.mem_write(0x520, struct.pack('<BBHHHQ', 0x10, 0, 1, 0x0000, 0x0500, 9))
    m.int(0x13, ax=0x4300, dx=0x81, ds=0, si=0x520, max_insn=6_000_000)
    m.int(0x13, ax=0x4200, dx=0x80, ds=0, si=0x520, max_insn=6_000_000)
    w = ide.wire
    ck('H11 the data path on the wire: master commands carry drive/head E0h (LBA, DEV=0), slave commands F0h (LBA, DEV=1); IDENTIFY went to both units; read 20h, write 30h, verify 40h reached the right unit through AH=02h/03h/04h/42h/43h',
       all(h == 0xE0 for u, c, h in w if u == 0) and all(h == 0xF0 for u, c, h in w if u == 1) and (0, 0x20) in [(u, c) for u, c, h in w] and (1, 0x20) in [(u, c) for u, c, h in w] and (1, 0x30) in [(u, c) for u, c, h in w] and
       (1, 0x40) in [(u, c) for u, c, h in w] and (0, 0x40) in [(u, c) for u, c, h in w] and ide.dev[1].media[9 * 512:9 * 512 + 8] != bytes(8) and {0, 1} <= {e[1] for e in ide.log if e[0] == 'ata-cmd' and e[2] == 0xEC}, f'{w}')

    # ---------------------------------------------------------------- I. D51: the device-pair matrix and the channel
    ide = AtaIde()
    m = bootm(img, syms, ide)
    ck('I1 absent / absent: no fixed disk ("Hard disk 0: none"), 40:75 = 0, nothing sent, no reset', pv(m, 'HD_PRES') == 0 and bd(m, 0x75) == 0 and 'Hard disk 0: none' in text(m) and ide.log == [] and ide.srst_count == 0, '')
    ide = AtaIde(Dev('cd', eltorito_cd(), 'ATLAS CD MODEL'), Dev('zip', zi))
    m = bootm(img, syms, ide)
    ck('I2 ATAPI / ATAPI: no ATA fixed disk, both packet devices classified (CD-ROM at unit 0, Zip at unit 1), the Zip is fixed disk 80h, and no ATA IDENTIFY was answered', pv(m, 'HD_PRES') == 0 and pv(m, 'AT_T0') == 1 and pv(m, 'AT_T1') == 2 and pv(m, 'ZIP_DRV') == 0x80 and
       bd(m, 0x75) == 1 and not [e for e in ide.log if e[0] == 'ata-cmd'], f'T0={pv(m,"AT_T0")} T1={pv(m,"AT_T1")}')
    ide = AtaIde(disk(LBA8, 1, lba=False, model='CHS MASTER'), Dev('cd', eltorito_cd(), 'ATLAS CD MODEL'))
    m = bootm(img, syms, ide)
    ck('I3 CHS-only / ATAPI: the CHS-only disk is refused (not counted, no data command) and the CD-ROM on the slave is still found for the existing ATAPI code', pv(m, 'HD_PRES') == 0 and pv(m, 'HD_ST') == 2 and pv(m, 'AT_T1') == 1 and ide.data_cmds == [] and bd(m, 0x75) == 0, f'T1={pv(m,"AT_T1")}')
    for kind in ('sig', 'w0'):
        ide = AtaIde(Dev('cd', eltorito_cd(), 'ATLAS CD MODEL'), disk(LBA20, 2))
        ide.atapi_ec = kind
        m = bootm(img, syms, ide)
        ck('I4%s an ATAPI device that ANSWERS ECh with ATA-looking data (%s) is still a packet device: not a fixed disk, found as the CD-ROM; the real ATA slave is 80h' % ('a' if kind == 'sig' else 'b', 'signature 14h/EBh is the only tell' if kind == 'sig' else 'word 0 bit 15 set'),
           pv(m, 'AT_T0') == 1 and pv(m, 'HD_PRES') == 1 and pv(m, 'HD_UNIT') == 1 and pv(m, 'HD_ST', 2) == 0x0100, f'T0={pv(m,"AT_T0")} PRES={pv(m,"HD_PRES")} ST={m.mem(PH("HD_ST"),2).hex()}')
    # M13 (RD4, M12 quality gate chunk 2 S1): CompactFlash cards report IDENTIFY word 0 = 848Ah (or 844Ah), bit 15 SET; they are ATA disks (exact values only)
    for w0, tagx in ((0x848A, 'a'), (0x844A, 'b')):
        ide = AtaIde(disk(LBA8, 1, word0=w0))
        m = bootm(img, syms, ide)
        a, cf, r = i13(m, ax=0x0201, bx=0, cx=1, dx=0x80, es=0x0200)
        ck('I6%s a CompactFlash card whose IDENTIFY word 0 is the CFA value %04Xh (bit 15 set) is an ATA disk: exposed as 80h (HD_PRES = 1, HD_ST = [1, 0]), sector 0 reads, no refusal line' % (tagx, w0),
           pv(m, 'HD_PRES') == 1 and list(m.mem(PH('HD_ST'), 2)) == [1, 0] and a == 0 and m.mem(0x2000, 8) == b'DISK0001' and 'bit 15' not in text(m), f'PRES={pv(m,"HD_PRES")} ST={m.mem(PH("HD_ST"),2).hex()} a={a:02X}')
    ide = AtaIde(disk(LBA8, 1, word0=0x8040), disk(LBA20, 2))          # an ATA-signature unit whose IDENTIFY word 0 has bit 15 set and is not a CFA value
    m = bootm(img, syms, ide)
    t = text(m)
    ck('I6c a unit that answered IDENTIFY with word 0 bit 15 set and not a CFA value (8040h) is refused AND named: exactly one POST line "ATA master%s"; the slave disk is 80h' % B15,
       t.count(B15) == 1 and IDEW + ' master' + B15 in t and pv(m, 'HD_PRES') == 1 and pv(m, 'HD_UNIT') == 1, f'lines={[l for l in t.splitlines() if B15 in l]} PRES={pv(m, "HD_PRES")} UNIT={pv(m, "HD_UNIT")}')
    ide = AtaIde(disk(LBA8, 1), disk(LBA20, 2))
    m = bootm(img, syms, ide)
    ck('I5 reset policy: POST resets the channel exactly once and never per drive (D60 Q4; the model counts SRST)', ide.srst_count == 1, f'srst={ide.srst_count}')   # D60 Q4: exactly one (was <= 1, which a POST with no reset also met)
    return res


def run_slow(defs):
    """tests that run a full wait bound or more under the model (stuck BSY): good build and the build that breaks the budget / the recovery only"""
    res = {}

    def ck(name, ok, msg=''):
        res[name] = (bool(ok), msg)
    img, syms = build(defs, board='pb686')
    BIG = 400_000_000
    ide = AtaIde(disk(8192, 1, stuck_busy=True), disk(20160, 2))
    m = bootm(img, syms, ide, max_insn=BIG)
    p1 = ide.polls
    ide2 = AtaIde(disk(8192, 1, stuck_busy=True), disk(20160, 2, stuck_busy=True))
    m2 = bootm(img, syms, ide2, max_insn=BIG)
    p2 = ide2.polls
    ck('J1 channel budget: a master stuck in BSY ends the probe after ONE bounded wait; a stuck slave behind it costs nothing more (polls %d vs %d), POST still completes, no fixed disk' % (p1, p2),
       p1 > 1000 and p2 <= p1 + 200 and pv(m2, 'HD_PRES') == 0 and bd(m2, 0x75) == 0 and 'CMOS settings valid' in text(m2), f'polls {p1} / {p2} PRES={pv(m2,"HD_PRES")}')
    ide = AtaIde(disk(8192, 1), disk(20160, 2))
    m = bootm(img, syms, ide)
    ide.dev[0].stuck_busy = True
    n0 = ide.srst_count
    r = m.int(0x13, ax=0x0201, bx=0, cx=2, dx=0x80, es=0x0200, max_insn=BIG)
    ck('J2 a transfer that times out is recovered: INT 13h answers 80h (timeout) AND a channel reset was attempted (SRST); the slave is not touched by the master\'s hang until the reset', r['ax'] >> 8 == 0x80 and ide.srst_count - n0 >= 1, f'ah={r["ax"]>>8:02X} srst={ide.srst_count - n0}')
    return res


def eltorito_cd():
    iso = bytearray(40 * 2048)
    iso[16 * 2048:16 * 2048 + 7] = b'\x01CD001\x01'
    return bytes(iso)


def old_help():
    r = subprocess.run(['git', 'show', '%s:src/setup/help.txt' % BASE_REV], cwd=ROOT, capture_output=True)
    return r.stdout.decode('utf-8') if r.returncode == 0 else None


def help_without(label='Fixed disk 1'):
    """2026-12-21: the RED help fixture for a clone whose history does not have BASE_REV (every public clone: that commit was never published).
    -> (today's src/setup/help.txt with every record of the item whose label is `label` removed, the item id), or (None, None) when no record has that
    label.  What the pre-M12 file is used for is exactly this property (no record for the item M12 added), so tools/mkhelp.py must refuse this file
    for the same reason.  Derived from the live file; a clone that does have BASE_REV still uses the old file itself."""
    lines = (ROOT / 'src' / 'setup' / 'help.txt').read_text(encoding='utf-8').split(chr(10))
    ids = {l.split('|')[0].strip() for l in lines if l.startswith('@ ') and len(l.split('|')) >= 2 and l.split('|')[1].strip().startswith(label)}
    if len(ids) != 1:
        return None, None
    out, skip = [], 0
    for l in lines:
        if l.startswith('@ ') and l.split('|')[0].strip() in ids:
            skip = 2            # the header and its two text lines (the format, src/setup/help.txt)
            continue
        if skip and not l.startswith('@ ') and not l.startswith('$ '):
            skip -= 1
            continue
        skip = 0
        out.append(l)
    return chr(10).join(out), ids.pop()


def main():
    fails = 0
    good = run_all(())
    for k, (ok, msg) in good.items():
        print('PASS' if ok else 'FAIL', k, '|', msg)
        fails += not ok
    print('good build:', 'ALL PASS' if not fails else '%d FAILING' % fails)
    reds = [
        ('-DBUG_CHSLBA', ('A1', 'A2', 'A4', 'A5')),                      # the pre-M12 behaviour: a disk without LBA used with its CHS capacity. M14 A15: no longer the RED for
                                                                         # "refused" as such (a CHS unit that accepts 91h is served); it now means "a disk without LBA driven with
                                                                         # LBA commands, skipping CHS mode and its 91h", still caught by the same checks (tests/test_m14_a15.py has the CHS REDs)
        ('-DBUG_COUNT_REFUSED', ('A1', 'I3')),                           # a refused CHS-only disk is counted as a fixed disk
        ('-DBUG_UNIT0', ('C2', 'C7', 'D1', 'H11')),                      # every ATA command goes to the master (wrong DEV bit on slave I/O)
        ('-DBUG_GEO0', ('C3', 'C4')),                                    # the master's descriptor reused for the slave
        ('-DBUG_ONEDISK', ('C2', 'C3')),                                 # INT 13h knows only 80h
        ('-DBUG_ONLYDEV0', ('C1', 'D1')),                                # only device 0 probed
        ('-DBUG_SKIP1', ('D1',)),                                   # device 1 skipped when device 0 is not an ATA disk
        ('-DBUG_NODEVCHK', ('D3',)),                                     # the ghost slave is adopted
        ('-DBUG_ATAPI_AS_ATA', ('I4a', 'I4b')),                          # an ATAPI device that answers ECh is classified as an ATA disk
        ('-DBUG_CFA_BIT15', ('I6a', 'I6b', 'I6c')),                      # M13 RD4: the M12 rule, word 0 bit 15 refuses a CFA card, silently
        ('-DBUG_NOATAPI_AFTER_ATA', ('D4', 'D5')),                       # a mixed ATA/ATAPI pair loses the packet device
        ('-DBUG_RESET_PER_DRIVE', ('I5',)),                              # a channel reset before every unit
        ('-DBUG_NOT46', ('C5',)),                                        # INT 46h never points at its table
        ('-DBUG_ZIP81', ('D8',)),                                        # the Zip number rule of M8 at two disks
        ('-DBUG_FOREIGN_MEASURED', ('F4',)),                             # the measured-values path writes the drive-type bytes on a foreign-CMOS board (now incl. drive D)
        ('-DBUG_NOOPSUCCESS', ('H1', 'H6', 'H7', 'H8', 'H9', 'H10')),    # G12: AH=00h/09h/0Ch/0Dh/10h/11h/14h/47h succeed without any device action
        ('-DBUG_NORESET', ('H1', 'H2')),                                 # AH=00h / 0Dh do not reset
    ]
    allred = True
    for d, names in reds:
        rr = run_all((d,))
        miss = [n for n in names if not any(k.startswith(n + ' ') and not v[0] for k, v in rr.items())]
        print('PASS RED' if not miss else 'FAIL RED', d, 'caught ' + ','.join(names) if not miss else 'NOT CAUGHT ' + ','.join(miss))
        allred = allred and not miss
    slow = run_slow(())
    for k, (ok, msg) in slow.items():
        print('PASS' if ok else 'FAIL', k, '|', msg)
        fails += not ok
    for d, names in (('-DBUG_NOBUDGET', ('J1',)), ('-DBUG_NORESET', ('J2',))):
        rr = run_slow((d,))
        miss = [n for n in names if not any(k.startswith(n + ' ') and not v[0] for k, v in rr.items())]
        print('PASS RED' if not miss else 'FAIL RED', d, 'caught ' + ','.join(names) if not miss else 'NOT CAUGHT ' + ','.join(miss))
        allred = allred and not miss
    # RED help: the pre-M12 help.txt (no record for the new item, still says a slave disk is not detected) must be refused by the build
    oh = old_help()
    cnr = 0
    what = 'old help.txt (no record for item "Fixed disk 1")'
    derived = oh is None
    if derived:         # 2026-12-21: BASE_REV is not in this clone's history: the same property from the live file (help_without)
        oh, hid = help_without()
        what = 'today\'s help.txt with the record of item %s ("Fixed disk 1") removed (git show %s:src/setup/help.txt is not in this clone)' % (hid, BASE_REV)
    if oh is None:      # 2026-10-21 (D120): was a lowercase "could-not-run" line with exit 0, which the loop scored PASS; now the loop's COULD-NOT-RUN and exit 2
        print('COULD-NOT-RUN RED old help.txt | git show %s:src/setup/help.txt failed (no history in this clone) and the live help.txt has no single item labelled "Fixed disk 1" to remove' % BASE_REV)
        cnr += 1
    else:
        if not derived:     # the label changes below bring the OLD file up to today's labels; the derived file has today's already
            oh = oh.replace('@ 0.8 | Hard disk 0 (auto-detected)', '@ 0.8 | Fixed disk 0 (auto-detected)')   # M15 UXP (UX-17, CC-T): item 0.8 carries the FULL label, so the refusal is still the one at item 0.11 (its label, now `Fixed disk 1`; MEASURED with tools/mkhelp.py on the 89a92aa file)
            # M18.1 relabel (AR-79 D262, AR-85 D266): every item label that differs between `relabel=off` and `relabel=on` in today's help.txt takes its
            # default-build (on) text in the old file too, so mkhelp's refusal stays the one at item 0.11.  Derived from the live help.txt, not typed.
            _lab = {}
            for _l in (ROOT / 'src' / 'setup' / 'help.txt').read_text(encoding='utf-8').split(chr(10)):
                _c = [x.strip() for x in _l.split('|')]
                if _l.startswith('@ ') and len(_c) == 3 and _c[2] in ('relabel=on', 'relabel=off'): _lab.setdefault(_c[0], {})[_c[2]] = _c[1]
            for _id, _v in _lab.items():
                if len(_v) == 2: oh = oh.replace('%s | %s' % (_id, _v['relabel=off']), '%s | %s' % (_id, _v['relabel=on']))
        p = ROOT / 'build' / 'm12-old-help.txt'
        p.parent.mkdir(exist_ok=True)
        p.write_text(oh, encoding='utf-8')
        import os
        env = dict(os.environ, ATLAS_HELP_FILE=str(p))
        r = subprocess.run([sys.executable, str(ROOT / 'tools/build.py'), 'boards/pb686'], env=env, capture_output=True, text=True, cwd=ROOT)
        out = r.stdout + r.stderr
        ok = r.returncode != 0 and 'REFUSED' in out and 'Fixed disk 1' in out
        print('PASS RED' if ok else 'FAIL RED', what + ' is refused by tools/mkhelp.py', '|', out.strip().splitlines()[-1][:150] if out.strip() else '')
        allred = allred and ok
    word = 'FAILED' if fails or not allred else ('COULD-NOT-RUN' if cnr else 'ok')
    print('SUMMARY', word, 'failing=%d all_red_caught=%s could_not_run=%d' % (fails, allred, cnr))
    sys.exit(1 if fails or not allred else (2 if cnr else 0))


if __name__ == '__main__':
    main()
