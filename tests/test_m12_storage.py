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
def mode_always(img, syms):
    """planted fault for E3: ro_mode's `jne ro_geo.no` (no disk in use: a dash) made two NOPs, so Setup shows a translation for a disk Atlas does not use"""
    a = syms['ro_mode']; at = [i for i in range(a, a + 12) if img[i] == 0x75 and i + 2 + (img[i + 1] ^ 0x80) - 0x80 == syms['ro_geo.no']]
    assert len(at) == 1, 'ro_mode: its jump to ro_geo.no not found'
    at = at[0]
    b = bytearray(img); b[at:at + 2] = b'\x90\x90'
    return bytes(b), syms


def run_all(defs, label='', patch=None):
    res = {}

    def ck(name, ok, msg=''):
        res[name] = (bool(ok), msg)

    pb = build(defs, board='pb686')
    if patch: pb = patch(*pb)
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
    ide, m = two(); post = ide.wire[:]                    # v0.95: POST's own reads (part_geo): the filler in these disks' partition entries names any address
    i13(m, ax=0x0201, bx=0, cx=3, dx=0x80, es=0x0200)
    i13(m, ax=0x0201, bx=0, cx=3, dx=0x81, es=0x0200)
    i13(m, ax=0x0301, bx=0, cx=4, dx=0x81, es=0x0200)
    i13(m, ax=0x0401, bx=0, cx=5, dx=0x81)
    i13(m, ax=0x0401, bx=0, cx=5, dx=0x80)
    m.uc.mem_write(0x5000, bytes((i % 251) + 1 for i in range(512)))
    m.uc.mem_write(0x520, struct.pack('<BBHHHQ', 0x10, 0, 1, 0x0000, 0x0500, 9))
    m.int(0x13, ax=0x4300, dx=0x81, ds=0, si=0x520, max_insn=6_000_000)
    m.int(0x13, ax=0x4200, dx=0x80, ds=0, si=0x520, max_insn=6_000_000)
    w = ide.wire[len(post):]
    ck('H11 the data path on the wire: master commands carry drive/head E0h (LBA, DEV=0), slave commands F0h (LBA, DEV=1); IDENTIFY went to both units; read 20h, write 30h, verify 40h reached the right unit through AH=02h/03h/04h/42h/43h',
       all(c == 0x20 and h & 0xF0 == 0xE0 | u << 4 for u, c, h in post) and all(h == 0xE0 for u, c, h in w if u == 0) and all(h == 0xF0 for u, c, h in w if u == 1) and (0, 0x20) in [(u, c) for u, c, h in w] and (1, 0x20) in [(u, c) for u, c, h in w] and (1, 0x30) in [(u, c) for u, c, h in w] and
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


# ---------------------------------------------------------------- SPIN (0.95): a disk that is still spinning up (src/storage/spinup.inc)
# MODELLED on what one PB686 showed on 2026-12-29 with a 1991 WD drive: after power-on no drive for tens of seconds, later status 50h with the ATA
# signature; a sister drive that had stopped showed status 00h with that signature. The model is logic only: not a drive, and its time is model time.
class SpinDev(AtaDev):
    """an AtaDev that is not ready until `ready_s` seconds after hd_init starts: status `spin` (00h, 10h or 80h), the signature, commands ignored.
    A software reset does not shorten it. `blip_s`: one status read at or after that time reads 02h (IDX alone), once."""
    def __init__(self, ready_s, spin=0x00, blip_s=None, **kw):
        kw.setdefault('model', 'SPIN %g' % ready_s)
        super().__init__(8192, content=media(8192, 7), **kw)
        self.ready_us, self.spin = ready_s * 1e6, spin
        self.blip_us = None if blip_s is None else blip_s * 1e6


class SpinIde(AtaIde):
    """AtaIde plus spinning disks, and ATA's single device configuration: a unit that is not there is answered by the other one, status 00h and
    its task file (`noise`: those status bytes instead, as the drive above does once it is ready: CDh, DDh, EDh; `where`: a pair of labels,
    the noise is read only by the code between them, any other code reads 00h: nothing drives the bus, so the value is what the last fetch left there)."""
    def __init__(self, master=None, slave=None, noise=(), where=None, **k):
        super().__init__(master, slave, **k)
        self.where, self.at = where, None
        self.noise, self.early, self.nn = tuple(noise), [], 0

    def spinning(self):
        d = self.dev[self.sel]
        return d if isinstance(d, SpinDev) and self.clock() < d.ready_us else None

    def partner(self):
        """the device that answers for the selected, absent unit (or None)"""
        return None if self.dev[self.sel] is not None or self.float_value is not None else self.dev[1 - self.sel]

    def rd(self, port, size):
        o = self.partner()
        if o is not None and (0x1F1 <= port <= 0x1F5 or port in (0x1F7, 0x3F6)):
            if port in (0x1F7, 0x3F6):
                self.polls += 1
                if not self.noise or (self.where and not self.at(*self.where)):
                    return 0
                self.nn += 1
                return self.noise[self.nn % len(self.noise)]
            if isinstance(o, AtaDev):
                return o.regs[port - 0x1F0]
            r = self.saved[1 - self.sel]            # an ATAPI device: (status, error, count, byte count low, high, ...)
            return {0x1F1: r[1], 0x1F2: r[2], 0x1F3: 1, 0x1F4: r[3], 0x1F5: r[4]}[port]
        d = self.spinning()
        if d is not None and port in (0x1F7, 0x3F6):
            self.polls += 1
            if d.blip_us is not None and self.clock() >= d.blip_us:
                d.blip_us, d.blipped = None, True
                return 0x02
            return d.spin
        return super().rd(port, size)

    def wr(self, port, val, size):
        o = self.partner()
        if o is not None and 0x1F2 <= port <= 0x1F5 and isinstance(o, AtaDev):
            o.regs[port - 0x1F0] = val & 255
            return
        if port == 0x1F7 and self.spinning() is not None:
            self.early.append((self.sel, val & 255))
            return
        super().wr(port, val, size)


def spin_boot(img, syms, ide, us_per_io=40.0, ide2=None, max_insn=40_000_000):
    """POST to the Setup hook under the clock of tests/test_m14_g1.py (from hd_init to cmos_post). -> (machine, PIT wraps of 27.46 ms spent there)"""
    from test_m14_g1 import ClockMachine, WRAP_US
    c = cmos_default()
    c[0x39] = c[0x3D] = 0
    fix_sums(c)
    m = ClockMachine(img, syms, c, ram_kb=640, us_per_io=us_per_io)
    m.ide, m.ide2 = ide, ide2
    for x in (ide, ide2):
        if x is not None:
            x.clock = lambda: m.us
            x.at = lambda lo, hi: syms[lo] <= m.uc.reg_read(UC_X86_REG_IP) < syms[hi]
    m.add_card(0x3D4)
    t = {}

    def start(uc, a, s, u):
        m.on, t['a'] = True, m.us

    def stop(uc, a, s, u):
        if m.on:
            m.on, t['b'] = False, m.us
    a0, a1 = 0xF0000 + syms['hd_init'], 0xF0000 + syms['cmos_post']
    m.uc.hook_add(UC_HOOK_CODE, start, None, a0, a0)
    m.uc.hook_add(UC_HOOK_CODE, stop, None, a1, a1)
    m.boot(0xF0000 + syms['post_setup_hook'], max_insn=max_insn)
    return m, (t['b'] - t['a']) / WRAP_US if 'b' in t else float('inf')


def run_spin(defs, only=None):
    """the SPIN rows on the build with `defs`; `only` = the row names to run (a RED runs the rows it must fail)"""
    res = {}
    want_ = lambda n: only is None or n in only

    def ck(name, ok, msg=''):
        res[name] = (bool(ok), msg)
    from test_m14_g1 import WRAP_US
    img, syms = build(defs, board='pb686')
    old = build(('-DM19_NO_SPINUP',), board='pb686')
    W = lambda sec: sec * 1e6 / WRAP_US             # seconds -> wraps
    P = int(re.search(r'^HD_POST_WRAPS\s+equ\s+(\d+)', (ROOT / 'src/core/int13.asm').read_text(), re.M).group(1))
    S = int(re.search(r'^HD_SEC_WRAPS\s+equ\s+(\d+)\s', (ROOT / 'src/core/int13.asm').read_text(), re.M).group(1))

    def units(m):
        return [pv(m, 'HD_UNIT', 2) >> 8 * i & 255 for i in range(pv(m, 'HD_PRES'))]

    def row(name, what, want, lo, hi, us=40.0, sec=None, ide=None, **ik):
        """boot one channel model; want = the units of the disks found, lo/hi = PIT wraps"""
        if not want_(name):
            return None
        ide = ide or SpinIde(**ik)
        m, w = spin_boot(img, syms, ide, us_per_io=us, ide2=sec)
        got, tx = units(m), text(m)
        ok = got == want and lo <= w <= hi and ('CMOS settings valid' in tx) and ('Hard disk 0: none' in tx) == (not want)
        ck('%s %s' % (name, what), ok and not ide.early and not (sec and sec.early),
           'units %s (want %s), %.0f wraps (want %d-%d), commands to a drive that was not ready %s' % (got, want, w, lo, hi, ide.early + (sec.early if sec else [])))
        return m

    for n, t in (('SP1', 5), ('SP2', 20)):
        row(n, 'one disk, status 00h with the signature for %d s: found' % t, [0], W(t) - 2, W(t) + 40, master=SpinDev(t))
    row('SP3', 'status 10h (DRDY clear) for 5 s: found, no command before it is ready', [0], W(5) - 2, W(5) + 40, master=SpinDev(5, spin=0x10))
    row('SP4', 'never ready: "Hard disk 0: none" when the one 31 s budget is spent, POST goes on', [], P - 3, P + 40, master=SpinDev(1e6))
    row('SP5', 'slave only, 8 s: the slave answering for the missing master does not use up the wait, found as 80h', [1], W(8) - 2, W(8) + 40, slave=SpinDev(8))
    row('SP6', 'two disks ready at the same time, 8 s: both found', [0, 1], W(8) - 2, W(8) + 40, master=SpinDev(8), slave=SpinDev(8))
    # KNOWN LIMITATION, pinned (docs/KNOWN-LIMITATIONS.md): the registers cannot tell a slower second disk from a missing one
    row('SP7', 'LIMITATION: slave ready at 3 s, master at 9 s: the slave alone at this start', [1], W(3) - 2, W(3) + 40, master=SpinDev(9), slave=SpinDev(3))
    row('SP8', 'LIMITATION: master ready at 3 s, slave at 9 s: the master alone at this start', [0], W(3) - 2, W(3) + 40, master=SpinDev(3), slave=SpinDev(9))
    row('SP9', '... and a restart with both spinning finds both', [0, 1], 0, 40, master=SpinDev(0), slave=SpinDev(0))
    m = row('SP10', 'a spinning master (5 s) beside a packet device: the disk is found', [0], W(5) - 2, W(5) + 40, master=SpinDev(5), slave=Dev('cd', None))
    if m is not None:
        ck('SP10b ... and the packet device too', pv(m, 'AT_T1') == 1, 'AT_T1=%d' % pv(m, 'AT_T1'))
    if want_('SP11'):
        m, w = spin_boot(img, syms, SpinIde(master=SpinDev(5), noise=(0xCD, 0xDD, 0xED)))
        ck('SP11 a missing slave that reads CDh/DDh/EDh (the drive above, once ready) does not end the master\'s wait', units(m) == [0], 'units %s, %.0f wraps' % (units(m), w))
    row('SP12', 'secondary channel, 5 s (its own 10 s budget): found', [2], W(5) - 2, W(5) + 60, ide=SpinIde(), sec=SpinIde(master=SpinDev(5)))
    row('SP13', 'secondary channel, never ready: none after its 10 s budget', [], S - 3, S + 60, ide=SpinIde(), sec=SpinIde(master=SpinDev(1e6)))
    row('SP14', 'BSY alone for 9.8 s then ready (a Conner drive on the PB686): found, the path as before', [0], W(9.8) - 2, W(9.8) + 40, us=10.0, master=SpinDev(9.8, spin=0x80))

    # THE REAL DRIVE, as the trace of 2026-12-29 recorded it (PB686, a 1991 WD WDAC280 alone as master, cold start): status 00h with 01/01/00/00 and no BSY
    # at any time, 02h for an instant 1.263 s after the reset, 00h again, 50h at 4.942 s. What the slave select read while it span up was not recorded: both
    # of the two things seen or allowed are run (00h as ATA says; CDh/DDh/EDh as this drive read once ready).
    for n, noise in (('SP15', ()), ('SP16', (0xCD, 0xDD, 0xED))):
        d = SpinDev(4.942, blip_s=1.263)
        m = row(n, 'the real drive\'s cold start (00h, one 02h at 1.263 s, 50h at 4.942 s; slave select %s): found' % ('floating' if noise else '00h'),
                [0], W(4.942) - 2, W(4.942) + 40, us=10.0 if noise else 40.0, ide=SpinIde(master=d, noise=noise))
        if m is not None:
            ck(n + 'b ... and the 02h was read while it was waited for', getattr(d, 'blipped', False), 'the 02h was never read')

    # ---- no extra time: the same model on this build and on -DM19_NO_SPINUP
    cases = (('NX1', 'one ready disk, the missing slave answered by it', lambda: dict(master=disk(8192, 1))),
             ('NX2', 'a ready slave alone, answering for the missing master', lambda: dict(slave=disk(8192, 1))),
             ('NX3', 'two ready disks', lambda: dict(master=disk(8192, 1), slave=disk(8192, 2))),
             ('NX4', 'a packet device alone as master, answering for the slave', lambda: dict(master=Dev('cd', None))),
             ('NX5', 'a packet device alone as slave, answering for the master', lambda: dict(slave=Dev('cd', None))),
             ('NX6', 'an empty channel (FFh)', lambda: dict(float_value=0xFF)),
             ('NX7', 'an empty channel (00h)', lambda: dict(float_value=0x00)),
             ('NX8', 'a disk and a packet device', lambda: dict(master=disk(8192, 1), slave=Dev('cd', None))),
             ('NX9', 'a disk that refused IDENTIFY (status 51h), the missing slave answered by it', lambda: dict(master=disk(8192, 1, ident_fail=True))),
             # the 1991 WD drive alone on the PB686, 2026-12-30: "IDE slave: no answer (timed out)" and 20 s more at every start with the first spin-up wait
             ('NX10', 'a ready disk; the missing slave reads CDh, DDh, EDh in the wait loop and 00h elsewhere', lambda: dict(master=disk(8192, 1), noise=(0xCD, 0xDD, 0xED), where=('hd_bwait', 'hd_reset'))),
             ('NX11', 'the same with FDh first, then CDh and FFh for all code, as traced', lambda: dict(master=disk(8192, 1), noise=(0xFF, 0xFD, 0xCD, 0xCD, 0xCD, 0xCD, 0xCD, 0xCD))),
             ('NX12', 'a ready slave alone, the missing master reads CDh, DDh, EDh: found (the code before missed it)', lambda: dict(slave=disk(8192, 1), noise=(0xCD, 0xDD, 0xED))))
    for n, what, kw in cases:
        if not want_(n):
            continue
        m, w = spin_boot(img, syms, SpinIde(**kw()))
        m0, w0 = spin_boot(old[0], old[1], SpinIde(**kw()))
        ck('%s no extra wait: %s' % (n, what), w <= (40 if n in ('NX11', 'NX12') else w0 + 4) and units(m) == ([1] if n == 'NX12' else units(m0)) and pv(m, 'AT_T0') == pv(m0, 'AT_T0') and pv(m, 'AT_T1') == pv(m0, 'AT_T1'),
           '%.2f wraps (without the wait %.2f), units %s / %s' % (w, w0, units(m), units(m0)))
    return res


SPIN_REDS = (('-DM19_NO_SPINUP', ('SP1', 'SP2', 'SP3', 'SP5', 'SP6', 'SP10', 'SP11', 'SP12', 'SP15', 'SP16')),   # the code before: status 00h is "no drive"
             ('-DBUG_SPIN_NOBUDGET', ('SP4', 'SP13')),                                           # the wait charges no budget
             ('-DBUG_SPIN_NOOTHER', ('NX2', 'NX9', 'SP5')),                                      # the partner is not looked at: a missing unit is waited out
             ('-DBUG_SPIN_NOFLOAT', ('NX10', 'NX11', 'NX12')),                                   # an undriven bus is taken for a busy drive
             ('-DBUG_SPIN_ATPFLOAT', ('NX11', 'NX12', 'SP16')),                                  # ... by the search for packet devices alone
             ('-DBUG_SPIN_ERRBUSY', ('NX9', 'SP8')),                                             # ERR beside DRDY taken for not ready
             ('-DBUG_SPIN_NOSIG', ('NX4', 'NX5')))                                               # no signature test: a packet device is waited for


def spin_suite():
    """the SPIN rows and their REDs -> number of failures"""
    fails = 0
    for k, (ok, msg) in run_spin(()).items():
        print('PASS' if ok else 'FAIL', k, '|', msg)
        fails += not ok
    for d, names in SPIN_REDS:
        rr = run_spin((d,), only=names)
        miss = [n for n in names if not any(k.startswith(n + ' ') and not v[0] for k, v in rr.items())]
        print('PASS RED' if not miss else 'FAIL RED', d, 'caught ' + ','.join(names) if not miss else 'NOT CAUGHT ' + ','.join(miss))
        fails += bool(miss)
    return fails


# ---------------------------------------------------------------- v0.95: one command for a run of sectors (M19_NO_MULTI: one a sector)
class MultiIde(AtaIde):
    """AtaIde with errors on write and verify as well as read (reads use AtaDev.bad), and drives that hang until the channel is reset:
    ack (the WDAC280): after a data block, the next one comes only if the STATUS register (1F7h) was read while that block was offered;
    stall_runs: no second block ever comes in one command; stall_at: these sectors are never delivered or taken; dead: not even a reset helps"""
    def __init__(self, dev, badw=(), badv=(), ack=False, stall_runs=False, stall_at=(), dead=False):
        self.ack, self.stall_runs, self.stall_at, self.dead = ack, stall_runs, set(stall_at), dead
        self.acked, self.hung = False, 0
        super().__init__(dev)
        self.badw, self.badv = set(badw), set(badv)

    def _hang(self, d):
        d.stuck_busy, d.hang_till_srst = True, not self.dead
        self.hung += 1

    def _next(self, d, more):
        """a block was just taken and `more` says another follows in the same command"""
        if more and (self.stall_runs or (self.ack and not self.acked)):
            self._hang(d)

    def _more(self, d):
        if d.state == 'dout' and not d.out:
            self._next(d, bool(d.pend and d.pend[1] > 0))
        if d.pend and d.pend[1] > 0 and d.pend[0] in self.stall_at:
            self._hang(d)
        self.acked = False
        super()._more(d)

    def rd(self, port, size):
        v = super().rd(port, size)
        if port in (0x1F7, 0x177) and v & 0x88 == 0x08:
            self.acked = True
        return v

    def _cmd(self, d, cmd):
        n0 = len(self.data_cmds)
        super()._cmd(d, cmd)
        if cmd == 0x40 and len(self.data_cmds) > n0 and d.status == 0x50:
            _, _, lba, n = self.data_cmds[-1]
            if self.badv & set(range(lba, lba + n)):
                d.status, d.regs[1], d.state = 0x51, 0x40, 'idle'

    def wr(self, port, val, size):
        d = self._ata()
        if port == 0x1F0 and d is not None and d.state == 'din' and len(d.inbuf) == 510:
            lba, n = d.pend
            if lba in self.badw:
                d.inbuf, d.pend, d.state, d.status, d.regs[1] = bytearray(), None, 'idle', 0x51, 0x40
                return
            if lba in self.stall_at:
                self._hang(d)
                return
            super().wr(port, val, size)
            self._next(d, n > 1)
            self.acked = False
            return
        super().wr(port, val, size)


def multi_runs(n):
    """the runs a request of n sectors should be sent in"""
    return [min(127, n - i) for i in range(0, n, 127)]


def run_multi(defs=(), only=None):
    """rows -> (ok, msg). The expected values of every error row come from the one-command-a-sector build, run beside this one."""
    res = {}

    def ck(name, ok, msg=''):
        res[name] = (bool(ok), msg)
    img, syms = build(defs, board='pb686')
    old_img, old_syms = build(('-DM19_NO_MULTI',), board='pb686')
    SECT, BUF = 4096, 0x20000

    def lbadisk(**kw):
        return disk(SECT, 3, **kw)

    def chsdisk(**kw):          # the shape of the drive on the bench: 980/10/17, no LBA
        return AtaDev(980 * 10 * 17, lba=False, chs=(980, 10, 17), model='CHS 980', serial='', sparse=True, strict6=True, strict_drq=True, **kw)

    def boot(which, mk=lbadisk, badw=(), badv=(), **kw):
        i, s = (img, syms) if which == 'new' else (old_img, old_syms)
        c = cmos_default()
        c[0x39] = c[0x3D] = 0
        fix_sums(c)
        ide = MultiIde(mk(**kw), badw, badv)
        m = Machine(i, s, c, ram_kb=2048)
        m.ide = ide
        m.add_card(0x3D4)
        m.boot(0xF0000 + s['post_setup_hook'], max_insn=20_000_000)
        return m, ide

    def fill(m, addr, n):
        b = bytes((i * 7 + (i >> 9) * 3 + 11) & 255 for i in range(n * 512))
        m.uc.mem_write(addr, b)
        return b

    def clear(m):
        m.uc.mem_write(BUF - 0x200, b'\xEE' * (0x10400))

    def chs(lba, h=16, s=63):
        c, rem = divmod(lba, h * s)
        hd, sc = divmod(rem, s)
        return (c & 255) << 8 | (c >> 8 & 3) << 6 | (sc + 1), hd << 8 | 0x80

    def call(m, ide, op, lba, n, es=0x2000, bx=0, ext=False, geo=(16, 63)):
        """-> dict: ah, al, cf, count word (EDD), the commands sent, the buffer window, the disk sectors around"""
        n0 = len(ide.data_cmds)
        if ext:
            m.uc.mem_write(0x600, struct.pack('<BBHHHQ', 0x10, 0, n, bx, es, lba))
            r = m.int(0x13, ax={'r': 0x4200, 'w': 0x4300, 'v': 0x4400}[op], dx=0x80, ds=0, si=0x600, max_insn=60_000_000)
        else:
            cx, dx = chs(lba, *geo)
            r = m.int(0x13, ax={'r': 2, 'w': 3, 'v': 4}[op] << 8 | (n & 255), bx=bx, cx=cx, dx=dx, es=es, max_insn=60_000_000)
        dev = ide.dev[0]
        return dict(ah=r['ax'] >> 8, al=r['ax'] & 255, cf=r['fl'] & 1, word=int.from_bytes(m.mem(0x602, 2), 'little') if ext else None,
                    cmds=[(c[1], c[2], c[3]) for c in ide.data_cmds[n0:]], buf=m.mem(BUF - 0x200, 0x10400),
                    media=b''.join(bytes(dev.media[s * 512:(s + 1) * 512]) for s in range(max(0, lba - 2), lba + max(n, 1) + 2)))

    def both(op, lba, n, mk=lbadisk, badr=(), badw=(), badv=(), unc_drq=False, **kw):
        out = []
        for which in ('new', 'old'):
            extra = dict(bad=badr, unc_drq=unc_drq) if badr else {}
            m, ide = boot(which, mk, badw, badv, **extra)
            clear(m)
            es, bx = kw.get('es', 0x2000), kw.get('bx', 0)
            if op == 'w':
                fill(m, es * 16 + bx, n)
            out.append(call(m, ide, op, lba, n, **kw))
        return out

    OPC = {'r': 0x20, 'w': 0x30, 'v': 0x40}
    NAME = {'r': 'read', 'w': 'write', 'v': 'verify'}

    def want(name):
        return only is None or name.split()[0] in only

    # C: counts. One command a run, the same bytes as one command a sector.
    for tag, op, n, ext in [('C%d%s%s' % (n, o, 'x' if e else ''), o, n, e) for o in 'rwv' for n, e in
                            ((1, False), (2, False), (127, False), (128, False), (1, True), (127, True))]:
        if not want(tag):
            continue
        a, b = both(op, 100, n, ext=ext)
        exp = [(OPC[op], 100 + sum(multi_runs(n)[:i]), k) for i, k in enumerate(multi_runs(n))]
        same = all(a[k] == b[k] for k in ('ah', 'al', 'cf', 'word', 'buf', 'media'))
        ck('%s %s of %d sectors (%s): %d command(s), result and data as one command a sector' % (tag, NAME[op], n, 'AH=4xh' if ext else 'AH=0xh', len(exp)),
           a['ah'] == 0 and same and a['cmds'] == exp and len(b['cmds']) == n, f'ah={a["ah"]:02X} cmds={a["cmds"][:4]} same={same} old={len(b["cmds"])}')
    for tag, n, ext, ah in (('C0', 0, False, 1), ('C0x', 0, True, 0), ('C255', 255, False, 9), ('C255x', 255, True, 1)):
        if want(tag):
            a, b = both('r', 100, n, ext=ext)
            ck('%s a count of %d (%s): status %02Xh and no command, as before' % (tag, n, 'AH=42h' if ext else 'AH=02h', ah),
               a['ah'] == ah and a['cmds'] == [] == b['cmds'] and a == b, f'ah={a["ah"]:02X} cmds={a["cmds"]}')

    # E: an error in the first, a middle and the last sector of a run, and in the single sector after a full run. Everything the caller can see is as before.
    for op in 'rwv':
        for tag, n, k, drq, ext in (('first', 10, 0, False, False), ('middle', 10, 4, False, False), ('last', 10, 9, False, False), ('drq', 10, 4, True, False),
                                    ('second-run', 128, 127, False, False), ('in-128', 128, 60, False, False), ('one', 1, 0, False, False),
                                    ('edd', 20, 11, False, True)):
            name = 'E-%s-%s' % (op, tag)
            if not want(name) or (drq and op != 'r'):
                continue
            bad = {100 + k}
            a, b = both(op, 100, n, badr=bad if op == 'r' else (), badw=bad if op == 'w' else (), badv=bad if op == 'v' else (), unc_drq=drq, ext=ext)
            diff = [key for key in ('ah', 'al', 'cf', 'word', 'buf', 'media') if a[key] != b[key]]
            # commands: the runs before the failing one, the failing run once, then one a sector from its start to the bad one
            start = 127 if k >= 127 else 0
            head = [(OPC[op], 100, 127)] if start else []
            runlen = min(127, n - start)
            redo = [(OPC[op], 100 + i, 1) for i in range(start, k + 1)] if runlen > 1 else []
            exp = head + [(OPC[op], 100 + start, runlen)] + redo
            ck('%s %s of %d, sector %d bad: status, sectors done, buffer and disk as one command a sector; the run is redone one at a time' % (name, NAME[op], n, k),
               a['cf'] and b['cf'] and not diff and a['cmds'] == exp, f'ah={a["ah"]:02X}/{b["ah"]:02X} al={a["al"]}/{b["al"]} diff={diff} cmds={a["cmds"][:4]}..{len(a["cmds"])} want {len(exp)}')

    # A: addresses. The 64 KB segment, an odd offset, a buffer in the HMA.
    for name, es, bx, n, what in (('A64k', 0x2000, 0, 128, '128 sectors from 2000:0000, the whole segment'),
                                  ('Aoff', 0x2000, 0x000F, 127, '127 sectors from 2000:000F, ending 15 bytes short of the segment end'),
                                  ('Anorm', 0x2000, 0xFE00, 10, '10 sectors from 2000:FE00, past the end of 2000h before it is normalised'),
                                  ('Ahma', 0xFFFF, 0x1000, 40, '40 sectors into the HMA at FFFF:1000'),
                                  ('Ahmaend', 0xFFFF, 0xC000, 32, '32 sectors into the HMA ending at FFFF:FFFF')):
        for op in 'rw':
            tag = '%s-%s' % (name, op)
            if not want(tag):
                continue
            out = []
            for which in ('new', 'old'):
                m, ide = boot(which)
                base = es * 16 + bx
                m.uc.mem_write(base - 64, b'\xEE' * (n * 512 + 128))
                if op == 'w':
                    fill(m, base, n)
                before = m.mem(0, 0x300)                # vectors 00h-BFh: the harness's own stack sits at 0300h-03FFh
                d = call(m, ide, op, 200, n, es=es, bx=bx)
                d['lin'] = m.mem(base - 64, n * 512 + 128)
                d['low'] = m.mem(0, 0x300) == before       # the vector table, against itself (the two builds' handlers sit at different addresses)
                out.append(d)
            a, b = out
            ck('%s %s %s: the data where one command a sector put it, the guard bytes and the vector table untouched' % (tag, NAME[op], what),
               a['ah'] == 0 and a['lin'] == b['lin'] and a['media'] == b['media'] and a['low'] and b['low'] and len(a['cmds']) == len(multi_runs(n)),
               f'ah={a["ah"]:02X}/{b["ah"]:02X} lin={a["lin"] == b["lin"]} media={a["media"] == b["media"]} cmds={len(a["cmds"])}')

    # G: a drive without LBA, a run that crosses the end of a track, of a cylinder and many cylinders.
    for tag, lba, n in (('G-track', 16, 2), ('G-cyl', 169, 3), ('G-long', 10 * 17 * 3 - 5, 128)):
        for op in 'rwv':
            name = '%s-%s' % (tag, op)
            if not want(name):
                continue
            a, b = both(op, lba, n, mk=chsdisk, geo=(10, 17))
            sent = []
            for which in ('new',):
                m, ide = boot(which, chsdisk)
                if op == 'w':
                    fill(m, BUF, n)
                call(m, ide, op, lba, n, geo=(10, 17))
                sent = [t for t in ide.tf]
            pos, exp = lba, []
            for k in multi_runs(n):
                c, rem = divmod(pos, 170)
                h, s = divmod(rem, 17)
                exp.append((0, OPC[op], k, s + 1, c & 255, c >> 8, 0xA0 | h))
                pos += k
            ck('%s CHS 980/10/17: %s of %d from sector %d: one task file per run, data as one command a sector' % (name, NAME[op], n, lba),
               a['ah'] == 0 and a['buf'] == b['buf'] and a['media'] == b['media'] and sent == exp, f'ah={a["ah"]:02X} tf={sent[:3]} want {exp[:3]}')
    return res


def run_stall(defs=(), only=None):
    """v0.95: the WDAC280's handshake, and drives that stall. Model time: tests/test_m14_g1.py's clock, 5 us an I/O. Above about 5.1 us the wait's least number of
    reads (ATAW_MIN, 960 passes of 2048) lasts longer than its 10 s of PIT wraps and the times below no longer mean anything"""
    from test_m14_g1 import ClockMachine, WRAP_US
    res = {}

    def ck(name, ok, msg=''):
        res[name] = (bool(ok), msg)
    img, syms = build(defs, board='pb686')
    old_img, old_syms = build(('-DM19_NO_MULTI',), board='pb686')
    data = bytes((i * 7 + (i >> 9) * 3 + 11) & 255 for i in range(128 * 512))

    def one(op, n, lba=100, chs=False, which='new', **kw):
        i, s = (img, syms) if which == 'new' else (old_img, old_syms)
        dev = (AtaDev(980 * 10 * 17, lba=False, chs=(980, 10, 17), model='CHS 980', serial='', sparse=True, strict6=True, strict_drq=True)
               if chs else disk(4096, 3))
        c = cmos_default()
        c[0x39] = c[0x3D] = 0
        fix_sums(c)
        ide = MultiIde(dev, **kw)
        m = ClockMachine(i, s, c, ram_kb=640, us_per_io=5.0)
        m.ide = ide
        ide.clock = lambda: m.us
        m.add_card(0x3D4)
        m.boot(0xF0000 + s['post_setup_hook'], max_insn=40_000_000)
        m.uc.mem_write(0x20000, data[:n * 512] if op == 'w' else bytes(n * 512))
        h, sp = (10, 17) if chs else (16, 63)
        cy, rem = divmod(lba, h * sp)
        hd, sc = divmod(rem, sp)
        n0, m.on, t0 = len(ide.data_cmds), True, m.us
        r = m.int(0x13, ax={'r': 2, 'w': 3}[op] << 8 | n, bx=0, cx=(cy & 255) << 8 | (cy >> 8 & 3) << 6 | (sc + 1), dx=hd << 8 | 0x80, es=0x2000,
                  max_insn=200_000_000)
        secs, m.on = (m.us - t0) / 1e6, False
        disk_now = b''.join(bytes(dev.media[x * 512:(x + 1) * 512]) for x in range(lba, lba + n))
        return dict(ah=r['ax'] >> 8, al=r['ax'] & 255, secs=secs, cmds=[(x[1], x[2], x[3]) for x in ide.data_cmds[n0:]], buf=m.mem(0x20000, n * 512),
                    disk=disk_now, hung=ide.hung)

    def want(name):
        return only is None or name.split()[0] in only
    OP = {'r': ('read', 0x20), 'w': ('write', 0x30)}
    for op in 'rw':
        word, code = OP[op]
        for tag, chs, n in (('W2', False, 2), ('W128', False, 128), ('WCHS', True, 128)):
            name = '%s-%s' % (tag, op)
            if want(name):
                a = one(op, n, chs=chs, ack=True)
                got = a['buf'] == a['disk'] and (op == 'r' or a['disk'] == data[:n * 512])
                ck('%s a drive that holds each next sector until STATUS is read (the WDAC280): %s of %d sectors%s, one command a run, no stall' %
                   (name, word, n, ' (CHS 980/10/17)' if chs else ''), a['ah'] == 0 and got and a['hung'] == 0 and len(a['cmds']) == len(multi_runs(n)) and a['secs'] < 2,
                   'ah=%02X data=%s hung=%d cmds=%d secs=%.1f' % (a['ah'], got, a['hung'], len(a['cmds']), a['secs']))
        for tag, chs in (('S', False), ('SCHS', True)):
            name = '%s-%s' % (tag, op)
            if want(name):
                a = one(op, 6, chs=chs, stall_runs=True)
                got = a['buf'] == a['disk'] and (op == 'r' or a['disk'] == data[:6 * 512])
                ck('%s a run that stalls%s: after one wait the channel is reset and the %s is done one sector a command' % (name, ' (CHS)' if chs else '', word),
                   a['ah'] == 0 and got and a['cmds'] == [(code, 100, 6)] + [(code, 100 + i, 1) for i in range(6)] and 8 < a['secs'] < 13,
                   'ah=%02X data=%s cmds=%s secs=%.1f' % (a['ah'], got, a['cmds'][:3], a['secs']))
        name = 'Shard-%s' % op
        if want(name):
            a = one(op, 8, stall_at={104})
            b = one(op, 8, stall_at={104}, which='old')
            same = all(a[k] == b[k] for k in ('ah', 'al', 'buf', 'disk'))
            ck('%s a sector the drive never finishes: status, sectors done, buffer and disk as one command a sector, in two waits' % name,
               a['ah'] == 0x80 and same and a['secs'] < 22, 'ah=%02X/%02X al=%d/%d same=%s secs=%.1f/%.1f' % (a['ah'], b['ah'], a['al'], b['al'], same, a['secs'], b['secs']))
        name = 'Sdead-%s' % op
        if want(name):
            a = one(op, 8, stall_at={104}, dead=True)
            b = one(op, 8, stall_at={104}, dead=True, which='old')
            ck('%s a drive that hangs and no reset brings back: the call ends, 80h, in under 31 s (no third wait for a redo)' % name,
               a['ah'] == 0x80 and b['ah'] == 0x80 and a['secs'] < 31, 'ah=%02X/%02X secs=%.1f/%.1f' % (a['ah'], b['ah'], a['secs'], b['secs']))
    return res


STALL_REDS = (('-DBUG_MULTI_NOACK', ('W2-r', 'W2-w', 'W128-r', 'WCHS-w')),
              ('-DBUG_MULTI_NORESET', ('S-r', 'S-w', 'SCHS-w')))


MULTI_REDS = (('-DM19_NO_MULTI', ('C2r', 'C127w', 'C128v')),
              ('-DBUG_MULTI_NOREDO', ('E-r-middle', 'E-w-middle', 'E-v-middle')),
              ('-DBUG_MULTI_NOADV', ('C128r', 'C128w')))


def multi_suite():
    ok = True
    res = run_multi()
    for k, (good, msg) in res.items():
        print('PASS' if good else 'FAIL', k, '' if good else '| ' + msg, flush=True)
        ok &= good
    for flag, rows in MULTI_REDS:
        rr = run_multi((flag,), only={r.split()[0] for r in rows})
        names = {k.split()[0]: v for k, v in rr.items()}
        missed = [r for r in rows if r not in names or names[r][0]]
        print('PASS' if not missed else 'FAIL', 'RED %s %s' % (flag, 'caught ' + ','.join(rows) if not missed else 'NOT CAUGHT ' + ','.join(missed)), flush=True)
        ok &= not missed
    res = run_stall()
    for k, (good, msg) in res.items():
        print('PASS' if good else 'FAIL', k, '|', msg, flush=True)
        ok &= good
    for flag, rows in STALL_REDS:
        rr = run_stall((flag,), only=set(rows))
        names = {k.split()[0]: v for k, v in rr.items()}
        missed = [r for r in rows if r not in names or names[r][0]]
        print('PASS' if not missed else 'FAIL', 'RED %s %s' % (flag, 'caught ' + ','.join(rows) if not missed else 'NOT CAUGHT ' + ','.join(missed)), flush=True)
        ok &= not missed
    return ok


# ---------------------------------------------------------------- v0.95: the private block is looked up once per entry (M19_NO_PVONCE: at every access)
def run_once(defs=()):
    """two channels, INT 13h from a caller whose DS is its own: the calls work on both, and every body that assumes DS = the private block is entered so.
    The bodies are the .bdy labels and settle's m3a_ata_settle_body; a build without them has nothing to guard and row O3 says so by failing."""
    from unicorn import UC_HOOK_CODE
    from unicorn.x86_const import UC_X86_REG_DS
    res = {}

    def ck(name, ok, msg=''):
        res[name] = (bool(ok), msg)
    img, syms = build(defs, board='pb686')
    c = cmos_default()
    c[0x39] = c[0x3D] = 0
    fix_sums(c)
    devs = [disk(4096, 3), disk(4096, 5)]
    ides = [AtaIde(devs[0]), AtaIde(devs[1])]
    m = Machine(img, syms, c, ram_kb=640)
    m.ide, m.ide2 = ides
    m.add_card(0x3D4)
    m.boot(0xF0000 + syms['post_setup_hook'], max_insn=40_000_000)
    points = sorted({syms[k] for k in syms if k.endswith('.bdy') or k == 'm3a_ata_settle_body' or (k in ('chs2lba', 'xfer') and k + '.bdy' not in syms)})
    block = (640 - 1) * 64
    hits, bad = [], []

    def hook(uc, a, size, u):
        hits.append(a)
        if uc.reg_read(UC_X86_REG_DS) != block:
            bad.append('%04X ds=%04X' % (a - 0xF0000, uc.reg_read(UC_X86_REG_DS)))
    for p in points:
        m.uc.hook_add(UC_HOOK_CODE, hook, None, 0xF0000 + p, 0xF0000 + p)
    data = bytes((i * 5 + (i >> 9) + 1) & 255 for i in range(3 * 512))
    for row, unit in (('O1', 0), ('O2', 1)):
        dev, other = devs[unit], ides[1 - unit]
        n0, m0 = len(other.data_cmds), bytes(dev.media[100 * 512:103 * 512])
        cx, dx = 0 << 8 | (100 % 63 + 1), (100 // 63) << 8 | (0x80 + unit)
        m.uc.mem_write(0x20000, data)
        got = [m.int(0x13, ax=a, bx=0, cx=cx, dx=dx, es=0x2000, ds=0x1234, max_insn=20_000_000)['ax'] >> 8 for a in (0x0303, 0x0403)]
        m.uc.mem_write(0x20000, bytes(3 * 512))
        got.append(m.int(0x13, ax=0x0203, bx=0, cx=cx, dx=dx, es=0x2000, ds=0x1234, max_insn=20_000_000)['ax'] >> 8)
        back = m.mem(0x20000, 3 * 512)
        got += [m.int(0x13, ax=a, dx=0x80 + unit, ds=0x1234, max_insn=40_000_000)['ax'] >> 8 for a in (0x0000, 0x1000)]
        on_disk = bytes(dev.media[100 * 512:103 * 512])
        ck('%s INT 13h write, verify, read, reset and ready on the %s channel from a caller with its own DS' % (row, ('primary', 'secondary')[unit]),
           got == [0] * 5 and on_disk == data and back == data and on_disk != m0 and len(other.data_cmds) == n0,
           'ah=%s disk=%s buffer=%s other channel commands=%d' % (got, on_disk == data, back == data, len(other.data_cmds) - n0))
    ck('O3 every body that assumes DS = the private block is entered with it', len(points) >= 6 and hits and not bad,
       '%d bodies, %d entries, wrong DS %d times %s' % (len(points), len(hits), len(bad), bad[:4]))
    return res


# ---------------------------------------------------------------- ENTRY (0.95): one look-up of the private block for the dispatch; get status before hd_sel
# (tag, AX, DL, LBA or None) -> (AH, CF) as 0.94 answers them (measured on the v0.94 tree with this same sequence, 2026-12-30: every call identical)
ENTRY_SEQ = (
    ('read 80h', 0x0201, 0x80, 100, 0x00, 0), ('01h 80h', 0x0100, 0x80, None, 0x00, 0), ('01h 81h', 0x0100, 0x81, None, 0x00, 0),
    ('read 81h bad', 0x0201, 0x81, 200, 0x10, 1),
    ('01h 80h after an error on 81h', 0x0100, 0x80, None, 0x10, 0), ('01h 81h after it', 0x0100, 0x81, None, 0x10, 0), ('01h 80h again', 0x0100, 0x80, None, 0x10, 0),
    ('01h 82h, no such drive', 0x0100, 0x82, None, 0x01, 1), ('01h 80h after that', 0x0100, 0x80, None, 0x01, 0), ('01h 9Fh, no such drive', 0x0100, 0x9F, None, 0x01, 1),
    ('read 81h bad again', 0x0201, 0x81, 200, 0x10, 1),
    ('01h floppy 00h', 0x0100, 0x00, None, 0x80, 1), ('01h floppy 01h', 0x0100, 0x01, None, 0x80, 1), ('01h 80h after the floppy', 0x0100, 0x80, None, 0x10, 0),
    ('01h 82h after an error', 0x0100, 0x82, None, 0x01, 1),
    ('read 80h again', 0x0201, 0x80, 100, 0x00, 0), ('01h 81h after it', 0x0100, 0x81, None, 0x00, 0), ('read 80h after 01h 81h', 0x0201, 0x80, 101, 0x00, 0))


def run_entry(defs=()):
    from unicorn import UC_HOOK_CODE
    res = {}

    def ck(name, ok, msg=''):
        res[name] = (bool(ok), msg)
    img, syms = build(defs, board='pb686')
    c = cmos_default()
    c[0x39] = c[0x3D] = 0
    fix_sums(c)
    ides = [AtaIde(disk(4096, 3)), AtaIde(disk(4096, 5, bad=(200,)))]
    m = Machine(img, syms, c, ram_kb=640)
    m.ide, m.ide2 = ides
    m.add_card(0x3D4)
    m.boot(0xF0000 + syms['post_setup_hook'], max_insn=40_000_000)
    looks = []
    look = 0xF0000 + syms.get('priv_loc.find', syms['priv_loc'])        # .find: the part every look-up goes through, also one that does not call priv_loc
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, a, size, u: looks.append(a), None, look, look)

    def call(ax, dl, lba=None, cx=0):
        regs = dict(ax=ax, cx=cx, dx=dl, bx=0, es=0x2000, max_insn=40_000_000)
        if lba is not None:
            regs.update(cx=(lba // (16 * 63)) << 8 | (lba % 63 + 1), dx=(lba // 63 % 16) << 8 | dl)
        del looks[:]
        r = m.int(0x13, **regs)
        return r['ax'] >> 8, r['fl'] & 1, len(looks)
    wrong, n_sec = [], None
    for i, (tag, ax, dl, lba, ah, cf) in enumerate(ENTRY_SEQ):
        if i == len(ENTRY_SEQ) - 1:
            n_sec = len(ides[1].data_cmds)
        got = call(ax, dl, lba)[:2]
        if got != (ah, cf):
            wrong.append('%s: AH=%02X CF=%d, 0.94 gives AH=%02X CF=%d' % ((tag,) + got + (ah, cf)))
    ck('N1 get status, and the calls around it, answer as 0.94 (both drives, a floppy, a drive that is not there, after an error)', not wrong, '; '.join(wrong[:4]))
    ck('N2 a read on 80h after get status on 81h goes to the primary channel alone', len(ides[1].data_cmds) == n_sec, 'secondary data commands %d' % (len(ides[1].data_cmds) - n_sec))
    n = (call(0x0100, 0x80)[2], call(0x0800, 0x80)[2], call(0x0201, 0x80, 100)[2])
    ck('N3 look-ups of the private block: get status, get parameters and a one-sector read 1 each', n == (1, 1, 1), 'got %s' % (n,))
    return res


def entry_suite():
    ok = True
    for k, (good, msg) in run_entry().items():
        print('PASS' if good else 'FAIL', k, '' if good else '| ' + msg, flush=True)
        ok &= good
    for defs, row in ((('-DBUG_GETST_FIRST',), 'N1'), (('-DM19_NO_ENTRYSEG',), 'N3')):
        rr = run_entry(defs)
        caught = not rr[next(k for k in rr if k.startswith(row))][0]
        print('PASS' if caught else 'FAIL', 'RED %s %s %s' % (defs[0], 'caught' if caught else 'NOT CAUGHT', row), flush=True)
        ok &= caught
    return ok


# ---------------------------------------------------------------- SEEK (0.95): AH=0Ch / 47h send SEEK, AH=11h sends RECALIBRATE, and wait for DSC
def run_seek(defs=(), only=None):
    """on the pb686 build under the clock of tests/test_m14_g1.py (us_per_io model microseconds a port access). M19_NO_SEEKCMD is the code before."""
    from test_m14_g1 import ClockMachine
    from unicorn.x86_const import UC_X86_REG_IP
    res = {}

    def ck(name, ok, msg=''):
        res[name] = (bool(ok), msg)
    img, syms = build(defs, board='pb686')
    W = lambda name: only is None or name in only

    def boot(master, slave=None, clock=True, us_per_io=4.0):
        ide = AtaIde(master, slave)
        c = cmos_default()
        c[0x39] = c[0x3D] = 0
        fix_sums(c)
        if clock:
            m = ClockMachine(img, syms, c, ram_kb=640, us_per_io=us_per_io)
            ide.clock = lambda: m.us
        else:
            m = Machine(img, syms, c, ram_kb=640)
        m.ide = ide
        m.add_card(0x3D4)
        m.boot(0xF0000 + syms['post_setup_hook'], max_insn=40_000_000)
        del ide.seeks[:], ide.cmd_log[:]
        return ide, m

    def call(m, ah, dl, clock=True, **kw):
        if clock:
            m.on, t = True, m.us
        r = m.int(0x13, ax=ah << 8, dx=(kw.pop('head', 0) << 8) | dl, max_insn=60_000_000, **kw)
        back = m.uc.reg_read(UC_X86_REG_IP) == m.stub & 0xFFFF
        us = 0
        if clock:
            m.on, us = False, m.us - t
        return (r['ax'] >> 8, r['fl'] & 1) if back else ('no return', 1), us

    def seek47(m, dl, lba, **kw):
        m.uc.mem_write(0x520, struct.pack('<BBHHHQ', 0x10, 0, 1, 0, 0x0500, lba))
        return call(m, 0x47, dl, ds=0, si=0x520, **kw)

    chs = lambda c, h, s: dict(cx=(c & 255) << 8 | (c >> 8) << 6 | s, head=h)

    if W('K1'):
        ide, m = boot(disk(8192, 1), disk(20160, 2))
        got = [call(m, 0x0C, 0x80, **chs(5, 3, 7))[0], call(m, 0x0C, 0x81, **chs(19, 15, 63))[0], seek47(m, 0x80, 4321)[0], seek47(m, 0x81, 20159)[0]]
        want = [(0, 0x70, (5 * 16 + 3) * 63 + 6, 0xE0), (1, 0x70, (19 * 16 + 15) * 63 + 62, 0xF0), (0, 0x70, 4321, 0xE0), (1, 0x70, 20159, 0xF0)]
        seen = [(u, c, a, h & 0xF0) for u, c, a, h in ide.seeks]
        ck('K1 AH=0Ch and 47h on LBA disks, master and slave: SEEK (70h) arrives with the LBA of the position, and STATUS is read after it', got == [(0, 0)] * 4 and seen == want and ide.dev[0].acked and ide.dev[1].acked,
           '%s %s acked=%s/%s' % (got, seen, ide.dev[0].acked, ide.dev[1].acked))
    if W('K2'):
        ide, m = boot(disk(20 * 10 * 17, 3, lba=False, refuse91=False, chs=(20, 10, 17)))
        got = call(m, 0x0C, 0x80, **chs(13, 7, 11))[0]
        d = ide.dev[0]
        tf = (d.regs[4] | d.regs[5] << 8, d.head & 15, d.regs[3], d.head & 0xF0)
        ck('K2 AH=0Ch on a CHS disk: SEEK with the physical cylinder, head and sector, no LBA bit', got == (0, 0) and [s[1] for s in ide.seeks] == [0x70] and tf == (13, 7, 11, 0xA0), '%s %s %s' % (got, ide.seeks, tf))
    if W('K3'):
        ide, m = boot(disk(8192, 1))
        ide.dev[0].seek_us = 40_000
        r = [call(m, 0x0C, 0x80, **chs(7, 0, 1)), seek47(m, 0x80, 100), call(m, 0x11, 0x80)]
        ck('K3 AH=0Ch, 47h and 11h come back only after DSC (40 ms here), with success', all(x == (0, 0) and 40_000 <= us < 80_000 for x, us in r), str(r))
    if W('K4'):
        ide, m = boot(disk(8192, 1), disk(20160, 2))
        got = [call(m, 0x11, 0x80)[0], call(m, 0x11, 0x81)[0]]
        ck('K4 AH=11h sends RECALIBRATE (10h) to the drive asked for', got == [(0, 0)] * 2 and [(u, c, h & 0x10) for u, c, a, h in ide.seeks] == [(0, 0x10, 0), (1, 0x10, 0x10)], '%s %s' % (got, ide.seeks))
    if W('K5'):
        ide, m = boot(disk(8192, 1))
        ide.dev[0].seek_err = 0x04
        r = [call(m, 0x0C, 0x80, **chs(3, 0, 1)), seek47(m, 0x80, 9), call(m, 0x11, 0x80)]
        rd = m.int(0x13, ax=0x0201, bx=0, cx=2, dx=0x80, es=0x0200)['ax'] >> 8
        ck('K5 a drive that aborts SEEK and RECALIBRATE (ERR, ABRT): success at once, and it still reads', all(x == (0, 0) and us < 5_000 for x, us in r) and [s[1] for s in ide.seeks] == [0x70, 0x70, 0x10] and rd == 0, '%s %s %s' % (r, ide.seeks, rd))
    if W('K6'):
        ide, m = boot(disk(8192, 1))
        ide.dev[0].seek_us = float('inf')
        r = [call(m, 0x0C, 0x80, **chs(3, 0, 1)), seek47(m, 0x80, 9), call(m, 0x11, 0x80)]
        ck('K6 a drive that never sets DSC: success, after at least 150 ms and at most 300 ms', all(x == (0, 0) and 150_000 <= us <= 300_000 for x, us in r), str(r))
    if W('K7'):
        ide, m = boot(disk(8192, 1))
        m.count = lambda: 0x1234                                  # the timer stands still
        ide.dev[0].seek_us = float('inf')
        r = call(m, 0x0C, 0x80, **chs(3, 0, 1))[0]
        ck('K7 ... and with the timer standing still the poll count ends the wait', r == (0, 0) and [s[1] for s in ide.seeks] == [0x70], '%s %s' % (r, ide.seeks))
    if W('K8'):
        ide, m = boot(disk(8192, 1))
        ide.dev[0].seek_err = 0x10
        r = call(m, 0x0C, 0x80, **chs(3, 0, 1))[0]
        ck('K8 any other error of the seek is reported as for a read (ID not found: 04h)', r == (0x04, 1), str(r))
    if W('K9'):
        ide, m = boot(disk(8192, 1))
        ide.dev[0].seek_hang = True
        n0 = ide.srst_count
        m.us_per_io = 200.0
        r = call(m, 0x0C, 0x80, **chs(3, 0, 1))
        ck('K9 a drive that stays busy: 80h after the run-time bound, and the channel is reset', r[0] == (0x80, 1) and ide.srst_count > n0, '%s srst=%d' % (r, ide.srst_count - n0))
    if W('K10'):
        ide, m = boot(disk(8192, 1))
        got = [call(m, 0x0C, 0x80, **chs(8, 0, 1))[0], call(m, 0x0C, 0x80, **chs(0, 16, 1))[0], call(m, 0x0C, 0x80, **chs(0, 0, 0))[0], seek47(m, 0x80, 8192)[0]]
        ck('K10 a position the disk does not have: 40h, and no command is sent', got == [(0x40, 1)] * 4 and ide.cmd_log == [], '%s %s' % (got, ide.cmd_log))
    if W('K11'):
        ide, m = boot(disk(8192, 1))
        ide.dev[0].status, ide.dev[0].not_ready = 0x10, True
        got = [call(m, 0x0C, 0x80, **chs(1, 0, 1))[0], call(m, 0x11, 0x80)[0], seek47(m, 0x80, 1)[0]]
        ck('K11 a drive that is not ready: AAh, and no command is sent', got == [(0xAA, 1)] * 3 and ide.cmd_log == [], '%s %s' % (got, ide.cmd_log))
    if W('K12'):
        ide, m = boot(disk(8192, 1), Dev('zip', zip_image()))
        got = [call(m, 0x0C, 0x81, **chs(1, 0, 1))[0], call(m, 0x11, 0x81)[0], seek47(m, 0x81, 1)[0]]
        ck('K12 a Zip drive is never sent SEEK or RECALIBRATE', got == [(0, 0)] * 3 and not [c for c in ide.cmd_log if c in (0x70, 0x10)], '%s %s' % (got, [hex(c) for c in ide.cmd_log]))
    return res


SEEK_REDS = (('-DM19_NO_SEEKCMD', ('K1', 'K2', 'K3', 'K4', 'K8', 'K9')),      # the code before: nothing is sent to the drive
             ('-DBUG_SEEK_NODSC', ('K3', 'K6')),                             # BSY clear taken for the end of the seek
             ('-DBUG_SEEK_ABRT', ('K5',)),                                   # an aborted SEEK reported as an error
             ('-DBUG_SEEK_LONG', ('K6',)),                                   # a bound of over a second
             ('-DBUG_SEEK_NOPOLL', ('K7',)),                                 # no bound when the timer stands still
             ('-DBUG_SEEK_RANGE', ('K10',)))                                 # a position outside the disk is not refused


def seek_suite():
    ok = True
    for k, (good, msg) in run_seek().items():
        print('PASS' if good else 'FAIL', k, '' if good else '| ' + msg, flush=True)
        ok &= good
    for flag, rows in SEEK_REDS:
        names = {k.split()[0]: v for k, v in run_seek((flag,), only=set(rows)).items()}
        missed = [r for r in rows if r not in names or names[r][0]]
        print('PASS' if not missed else 'FAIL', 'RED %s %s' % (flag, 'caught ' + ','.join(rows) if not missed else 'NOT CAUGHT ' + ','.join(missed)), flush=True)
        ok &= not missed
    return ok


# ---------------------------------------------------------------- SMALL (0.95): what a short call costs, and that it does what it did (M19_NO_SMALLHD: before)
# (instructions, a REP counted once; port accesses without the data) of one call on a drive that is never busy. Counted 2026-12-30: 388/19, 428/20, 108/0, 54/0;
# before the change 780/35, 840/39, 168/0, 69/0. The room above is for a small change, not for another look-up of the block (31) or another wait
SMALL_MAX = (('read 1', 0x0201, 400, 19), ('write 1', 0x0301, 440, 20), ('AH=08h', 0x0800, 115, 0), ('AH=01h', 0x0100, 58, 0))


def run_small(defs=(), only=None):
    from unicorn import UC_HOOK_CODE
    from unicorn.x86_const import UC_X86_REG_DS, UC_X86_REG_ES, UC_X86_REG_SI, UC_X86_REG_DI, UC_X86_REG_BP, UC_X86_REG_SP
    res = {}

    def ck(name, ok, msg=''):
        res[name] = (bool(ok), msg)

    def boot(d, m1, s1=None, m2=None):
        img, syms = build(d, board='pb686')
        c = cmos_default()
        c[0x39] = c[0x3D] = 0
        fix_sums(c)
        m = Machine(img, syms, c, ram_kb=640)
        m.ide, m.ide2 = AtaIde(m1, s1), AtaIde(m2) if m2 else None
        m.add_card(0x3D4)
        m.boot(0xF0000 + syms['post_setup_hook'], max_insn=40_000_000)
        return m

    def chsdisk():
        return AtaDev(980 * 10 * 17, lba=False, chs=(980, 10, 17), model='CHS 980', serial='', sparse=True, strict6=True, strict_drq=True, bad=(200,))
    m = boot(defs, disk(4096, 3))
    m.ide.busy_reads = 0
    over = []
    for tag, ax, imax, pmax in SMALL_MAX:
        n, ports, last = [0], [0], [None]

        def step(uc, a, size, u):
            n[0] += a != last[0]
            last[0] = a
        rd, wr = m.ide.rd, m.ide.wr
        m.ide.rd = lambda p, s: (ports.__setitem__(0, ports[0] + (p != 0x1F0)), rd(p, s))[1]
        m.ide.wr = lambda p, v, s: (ports.__setitem__(0, ports[0] + (p != 0x1F0)), wr(p, v, s))[1]
        h = m.uc.hook_add(UC_HOOK_CODE, step)
        r = m.int(0x13, ax=ax, cx=0x0105, dx=0x80, es=0x2000, max_insn=40_000_000)
        m.uc.hook_del(h)
        m.ide.rd, m.ide.wr = rd, wr
        if r['ax'] >> 8 or not n[0] or n[0] > imax or ports[0] > pmax:
            over.append('%s: AH=%02X, %d instructions (at most %d), %d port accesses (at most %d)' % (tag, r['ax'] >> 8, n[0], imax, ports[0], pmax))
    ck('S1 the cost of a short call: one sector read and written, AH=08h, AH=01h', not over, '; '.join(over))
    if only == 'S1':
        return res

    # the same calls on both builds. dev: a thing done to the unit before the call
    BUF = 0x20000

    def slow(ide, d): d.busy = 60                       # BSY when the call comes and for 60 reads of the status
    def noready(ide, d): d.status = 0x10                # BSY clear, DRDY clear
    def ready(ide, d): d.status = 0x50
    def gone(v):
        def f(ide, d): ide.float_value = v
        return f
    def back(ide, d): ide.float_value = None
    def seq(u, geo):
        def at(lba):
            h, s = geo
            return (lba // (h * s)) << 8 | (lba % s + 1), (lba // s % h) << 8 | 0x80 | u
        g = lambda ax, lba=0, bx=0, es=0x2000, do=None, si=0: (ax, at(lba), bx, es, do, si)
        return [g(0x0201, 100), g(0x0301, 101), g(0x0401, 101), g(0x0208, 95, bx=0x0123), g(0x0308, 103), g(0x0201, 200), g(0x0201, 100), g(0x0100), g(0x0204, 198), g(0x0301, 7),
                g(0x0201, 100, do=slow), g(0x0301, 101, do=slow), g(0x0401, 101, do=slow), g(0x0201, 100, do=noready), g(0x0201, 100, do=ready),
                g(0x0201, 100, do=gone(0xFF)), g(0x0301, 100), g(0x0401, 100), g(0x0201, 100, do=gone(0x00)), g(0x0201, 100, do=gone(0x7F)), g(0x0201, 100, do=back),
                g(0x0200, 100), g(0x0281, 100), g(0x0280, 100, bx=1), g(0x0280, 100), (0x0201, (0xFFFF, 0x0F80 | u), 0, 0x2000, None, 0), (0x0201, (0x0100, 0x80 | u), 0, 0x2000, None, 0),
                g(0x0201, 100, bx=0xFFF0, es=0xFFFF), g(0x0301, 100, bx=0xFFF0, es=0xFFFF), g(0x0401, 100, bx=0xFFF0, es=0xFFFF), g(0x0201, 100, bx=0xFFF0, es=0x8000),
                g(0x0800), g(0x1500), g(0x0100), g(0x0500), g(0x0600), g(0x0700), g(0x0900), g(0x0C00, 100), (0x0C00, (0xFFFF, 0x0F80 | u), 0, 0x2000, None, 0),
                g(0x1000), g(0x1100), g(0x4100, bx=0x55AA), g(0x4200, si=0x600), g(0x4300, si=0x600), g(0x4400, si=0x600), g(0x4700, si=0x600), g(0x4800, si=0x620), g(0x1400), g(0x0000),
                g(0x0201, 100), g(0x7700), g(0x0100)]
    for row, what, mk in (('S2', 'an LBA master and a CHS slave', lambda: (disk(4096, 3, bad=(200,)), chsdisk())),
                          ('S3', 'an LBA master and an LBA disk on the secondary channel', lambda: (disk(4096, 3), None, disk(4096, 5, bad=(200,))))):
        runs = []
        for d in (defs, tuple(x for x in defs if not x.startswith('-DBUG_SMALL')) + ('-DM19_NO_SMALLHD',)):
            devs = mk()
            m = boot(d, *devs)
            both = [(m.ide, devs[0]), (m.ide, devs[1]) if devs[1] else (m.ide2, devs[2])]
            out, late, cur = [], 0, []
            for u, (ide, dev) in enumerate(both):
                for k, (ax, (cx, dx), bx, es, do, si) in enumerate(seq(u, (dev.chs[1], dev.chs[2]) if u and devs[1] else (16, 63))):
                    if do:
                        do(ide, dev)
                    m.uc.mem_write(BUF - 64, bytes((i * 7 + (i >> 9) + k) & 255 for i in range(0x1400)))
                    m.uc.mem_write(0x600, struct.pack('<BBHHHQ', 0x10, 0, 3, 0x40, 0x2000, 90) + b'\0' * 16 + struct.pack('<H', 30))
                    n0 = [len(i.tf) for i, _ in both]
                    r = m.int(0x13, ax=ax, bx=bx, cx=cx, dx=dx, es=es, ds=0, si=si, max_insn=60_000_000)
                    regs = [m.uc.reg_read(x) for x in (UC_X86_REG_DS, UC_X86_REG_ES, UC_X86_REG_SI, UC_X86_REG_DI, UC_X86_REG_BP, UC_X86_REG_SP)]
                    out.append(((u, k, hex(ax)), r['ax'], r['bx'], r['cx'], r['dx'], r['fl'] & 1, regs, m.mem(BUF - 64, 0x1400), m.mem(0x600, 0x40), m.mem(0x474, 1), m.mem(0x8FF00, 0x400),
                                [i.tf[x:] for (i, _), x in zip(both, n0)]))
                    if m.mem(PH('HD_CUR'), 1) != b'\0':
                        cur.append(hex(ax))
            late = [c for i in {id(i): i for i, _ in both}.values() for c in i.busy_cmds]
            media = [dev.media.w if hasattr(dev.media, 'w') else bytes(dev.media) for _, dev in both]
            runs.append((out, late, cur, media, sum(1 for x in out if x[5])))
        a, b = runs
        diff = [x[0] for x, y in zip(a[0], b[0]) if x != y]
        ck('%s %s, %d calls (good, bad sector, BSY at the start, no DRDY, nothing there, limits, buffers, small calls): registers, buffer, 40:74, disk and task files as before' % (row, what, len(a[0])),
           not diff and a[3] == b[3] and 0 < a[4] < len(a[0]), 'different: %s, disk same %s, calls with CF %d' % (diff[:6], a[3] == b[3], a[4]))
        ck('%sb ... no command to a unit that is BSY, HD_CUR 0 after every call' % row, a[1] == b[1] and not a[2], 'BSY: %s / %s, HD_CUR left after %s' % (a[1][:3], b[1][:3], a[2][:6]))
    return res


def small_suite():
    ok = True
    for k, (good, msg) in run_small().items():
        print('PASS' if good else 'FAIL', k, '' if good else '| ' + msg, flush=True)
        ok &= good
    for defs, rows in ((('-DM19_NO_SMALLHD',), ('S1',)), (('-DBUG_SMALL_NOBSY',), ('S2b', 'S3b')), (('-DBUG_SMALL_NOUNIT',), ('S2b', 'S3b')), (('-DBUG_SMALL_HIBUF',), ('S2', 'S3'))):
        rr = run_small(defs, 'S1' if rows == ('S1',) else None)
        miss = [r for r in rows if rr[next(k for k in rr if k.startswith(r + ' '))][0]]
        print('FAIL' if miss else 'PASS', 'RED %s %s %s' % (defs[0], 'NOT CAUGHT' if miss else 'caught', ' '.join(miss or rows)), flush=True)
        ok &= not miss
    return ok


def once_suite():
    ok = True
    for k, (good, msg) in run_once().items():
        print('PASS' if good else 'FAIL', k, '' if good else '| ' + msg, flush=True)
        ok &= good
    try:
        rr = run_once(('-DBUG_PVONCE_NODS',))
        caught = not rr[next(k for k in rr if k.startswith('O3'))][0]
    except Exception as e:                      # the faulted build may run off: that is a catch only if it got as far as running
        caught = True
        print('     the faulted build stopped: %s' % str(e)[:120])
    print('PASS' if caught else 'FAIL', 'RED -DBUG_PVONCE_NODS %s O3' % ('caught' if caught else 'NOT CAUGHT'), flush=True)
    return ok and caught


def main():
    if sys.argv[1:] == ['entry']:               # the dispatch rows alone
        sys.exit(0 if entry_suite() else 1)
    if sys.argv[1:] == ['seek']:                # the SEEK rows alone
        sys.exit(0 if seek_suite() else 1)


    if sys.argv[1:] == ['small']:               # the short-call rows alone
        sys.exit(0 if small_suite() else 1)
    if sys.argv[1:] == ['once']:                # the look-up rows alone
        sys.exit(0 if once_suite() else 1)
    if sys.argv[1:] == ['multi']:               # the one-command-a-run rows alone
        sys.exit(0 if multi_suite() else 1)
    if sys.argv[1:] == ['spin']:                # the SPIN rows alone
        sys.exit(1 if spin_suite() else 0)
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
    rr = run_all((), patch=mode_always)
    bad = sorted({k.split()[0] for k, v in rr.items() if not v[0]} - {k.split()[0] for k, v in good.items() if not v[0]})
    print('PASS RED' if bad == ['E3'] else 'FAIL RED', 'a translation shown for a disk that is not used (patched image): fails %s, must be E3 alone' % bad, '|', next(v[1] for k, v in rr.items() if k.startswith('E3 ')))
    allred = allred and bad == ['E3']
    slow = run_slow(())
    for k, (ok, msg) in slow.items():
        print('PASS' if ok else 'FAIL', k, '|', msg)
        fails += not ok
    for d, names in (('-DBUG_NOBUDGET', ('J1',)), ('-DBUG_NORESET', ('J2',))):
        rr = run_slow((d,))
        miss = [n for n in names if not any(k.startswith(n + ' ') and not v[0] for k, v in rr.items())]
        print('PASS RED' if not miss else 'FAIL RED', d, 'caught ' + ','.join(names) if not miss else 'NOT CAUGHT ' + ','.join(miss))
        allred = allred and not miss
    n = spin_suite()
    fails += n
    fails += not multi_suite()
    fails += not once_suite()
    fails += not entry_suite()
    fails += not seek_suite()


    fails += not small_suite()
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
