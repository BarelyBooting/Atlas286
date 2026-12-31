# SPDX-License-Identifier: MIT
"""M8 under Unicorn: ATAPI packet sequencing against a MODELLED device, El Torito catalog parsing, floppy-emulation INT 13h,
Zip as a BIOS disk, CD INT 13h extensions, boot order. Logic only (tests/atapi_model.py is not a real drive).
Section H: the data phases as `rep insw` / `rep outsw`: exact bytes, at most one 512-byte burst with interrupts off, registers and IF kept.
Usage: python tests/test_m8.py [-DBUG_NOCSUM | -DBUG_NO55AA | -DBUG_NOREDIRECT | -DBUG_NOSKIP]   (each RED build must FAIL tests, see docs/M8.md)
Section H's REDs: -DBUG_ATP_BURST (no 512-byte limit), -DBUG_ATP_PHASE (a burst runs past its DRQ block), -DBUG_ATP_OVER (one word past the caller's bytes),
-DBUG_ATP_ODD (the odd last byte is not stored), -DBUG_ATP_IFOFF (IF not given back).  -DM19_NO_ATPSTR (the word loops) must fail the string I/O rows.
Section J: a drive that holds its next phase until Status (1F7h) is read.  REDs: -DBUG_ATP_NOACK (no read at all), -DBUG_ATP_NOACK_PK (not at the packet
phase), -DBUG_ATP_NOACK_PH (not at the data phases and the completion), -DBUG_ATP_NOACK_ID (not at IDENTIFY PACKET DEVICE); -DM19_NO_ATP1F7 fails J."""
import sys, struct; sys.path.insert(0, 'tests')
from harness import *
from setupnav import SetupNav
from priv import P, PH
from screen import Screen, CLEAR, LOG, setup_any
from atapi_model import Ide, Dev

defs = tuple(sys.argv[1:])
img, syms = build(defs, board='pb686')
fails = 0
def check(name, ok, msg=''):
    global fails
    fails += not ok
    print('PASS' if ok else 'FAIL', name, '|', msg)

def pat(s, n=512, k=7):                        # deterministic sector content
    return bytes((s * k + i * 3 + (s >> 8)) & 255 for i in range(n))

# ---- images
def eltorito_iso(media=2, load_seg=0, count=1, bad_sum=False, no55=False, no_brvd=False, bootable=0x88, platform=0, cat_lba=18, img_lba=20, nsect=None, size_sectors=None):
    """2048-byte sectors. 16 = PVD, 17 = BRVD, cat_lba = boot catalog, img_lba = the boot image."""
    if media == 0:
        nvirt = nsect or 8                         # 512-byte units available at the image
    else:
        nvirt = {1: 2400, 2: 2880, 3: 5760, 4: 2880}[media]
    size = size_sectors or (img_lba + (nvirt * 512 + 2047) // 2048 + 2)
    iso = bytearray(size * 2048)
    iso[16 * 2048:16 * 2048 + 7] = b'\x01CD001\x01'
    if not no_brvd:
        b = 17 * 2048
        iso[b:b + 7] = b'\x00CD001\x01'
        iso[b + 7:b + 7 + 23] = b'EL TORITO SPECIFICATION'
        iso[b + 0x47:b + 0x4B] = struct.pack('<I', cat_lba)
    c = cat_lba * 2048
    v = bytearray(32)
    v[0], v[1] = 1, platform
    v[4:4 + 8] = b'ATLAS M8'
    v[30], v[31] = (0x55, 0xAA) if not no55 else (0x55, 0x00)
    w = sum(struct.unpack('<16H', bytes(v))) & 0xFFFF
    v[28:30] = struct.pack('<H', (-w) & 0xFFFF)
    if bad_sum:
        v[28] ^= 0x01
    iso[c:c + 32] = v
    e = bytearray(32)
    e[0], e[1] = bootable, media
    e[2:4] = struct.pack('<H', load_seg)
    e[6:8] = struct.pack('<H', count)
    e[8:12] = struct.pack('<I', img_lba)
    iso[c + 32:c + 64] = e
    for s in range(nvirt):                          # the image: virtual 512-byte sector s at CD sector img_lba + s/4
        o = img_lba * 2048 + s * 512
        iso[o:o + 512] = pat(s)
    if media != 0:
        o = img_lba * 2048
        iso[o:o + 4] = b'FLOP'
        iso[o + 510:o + 512] = b'\x55\xAA'
    return bytes(iso)

def zip_image(sectors=8192):
    z = bytearray(b''.join(pat(s, 512, 5) for s in range(sectors)))
    z[510:512] = b'\x55\xAA'
    z[0:4] = b'ZIP!'
    return bytes(z)

# ---- machine
def screen(m):
    return Screen.read(m).rows_text(LOG)      # POST/INT 18h text: characters AND the clear attribute
def text(m): return '\n'.join(screen(m))

def bootm(ide, cd=0, zp=0, order=0, ram=640, flop=0):
    c = cmos_default()
    c[0x39] = order
    c[0x3D] = (cd & 3) << 2 | (zp & 3) << 4
    c[0x10] = flop
    fix_sums(c)
    m = Machine(img, syms, c, ram_kb=ram)
    m.ide = ide
    m.add_card(0x3D4)
    m.boot(0xF0000 + syms['post_setup_hook'])
    return m

def bda(m, o, n=1):
    a = PH(o) if isinstance(o, str) else 0x400 + o     # M9d2: a name is a field of the private block; a number is a BDA offset
    return int.from_bytes(m.mem(a, n), 'little')

def run19(m, stops=(0x7C00,), max_insn=6_000_000):
    """INT 19h through the IVT; stops at the first fetch from any of `stops` (linear), returns (reached, DL, CS)."""
    uc = m.uc
    res = {}
    def cb(uc, addr, size, ud):
        res['at'] = addr
        res['dl'] = uc.reg_read(UC_X86_REG_DX) & 255
        res['cs'] = uc.reg_read(UC_X86_REG_CS)
        uc.emu_stop()
    hs = [uc.hook_add(UC_HOOK_CODE, cb, None, a, a) for a in stops]
    try:
        m.int(0x19, max_insn=max_insn)
    finally:
        for h in hs: uc.hook_del(h)
    return res

def callr(m, sym, **regs):
    for k, v in regs.items():
        m.uc.reg_write(getattr(__import__('unicorn.x86_const', fromlist=['x']), 'UC_X86_REG_' + k.upper()), v)
    m.call(sym, max_insn=80_000_000)
    ax = m.uc.reg_read(UC_X86_REG_AX); fl = m.uc.reg_read(UC_X86_REG_EFLAGS)
    return ax, bool(fl & 1)

def int13(m, **kw):
    r = m.int(0x13, max_insn=6_000_000, **kw)
    return r['ax'] >> 8, bool(r['fl'] & 1), r

pk_ops = lambda ide: [e[1] for e in ide.log if e[0] == 'pkt']

# =============================================================================== A. detection at POST
ide = Ide(Dev('cd', eltorito_iso(2), 'ATLAS CD MODEL'))
m = bootm(ide)
check('A1 master CD: AT_T0=1, T1=0, no packet command sent during POST', bda(m, 'AT_T0') == 1 and bda(m, 'AT_T1') == 0 and not pk_ops(ide), f'T0={bda(m,0xF1)} T1={bda(m,0xF2)} pkts={pk_ops(ide)}')
names = [e[0] for e in ide.log]
check('A1b on the wire: status 00h (an idle ATAPI device) makes hd_init skip its ATA IDENTIFY; IDENTIFY PACKET is the first command', names[:2] == ['IDENTIFY PACKET', 'blk'], f'{names[:4]}')
check('A1c POST prints the device line', (Screen.read(m).report('CD/Zip master') or '').startswith('CD-ROM ATLAS CD MODEL'), Screen.read(m).report('CD/Zip master'))
check('A1d no ATA disk: Zip/CD do not take 80h, count 0', bda(m, 0x75) == 0 and bda(m, 'ZIP_DRV') == 0 and bda(m, 'HD_PRES') == 0, f'75={bda(m,0x75)} FF={bda(m,0xFF)}')
ide = Ide(Dev('cd', None), Dev('zip', zip_image()))
m = bootm(ide)
check('A2 master CD (empty) + slave Zip: T0=1 T1=2, Zip is fixed disk 80h, 40:75 = 1', (bda(m, 'AT_T0'), bda(m, 'AT_T1'), bda(m, 'ZIP_DRV'), bda(m, 0x75)) == (1, 2, 0x80, 1), f'{bda(m,0xF1)} {bda(m,0xF2)} {bda(m,0xFF):02X} {bda(m,0x75)}')
check('A2b slave line printed', (Screen.read(m).report('CD/Zip slave') or '').startswith('Zip/removable'))
m = bootm(None)
check('A3 no IDE devices: nothing detected, POST completes', (bda(m, 'AT_T0'), bda(m, 'AT_T1'), bda(m, 'ZIP_DRV')) == (0, 0, 0))
ide = Ide(Dev('cd', None, pkt16=True))
m = bootm(ide)
check('A4 device wanting 16-byte packets is not claimed', bda(m, 'AT_T0') == 0, f'T0={bda(m,0xF1)}')

ide = Ide(Dev('cd', eltorito_iso(2)), Dev('zip', zip_image()))
m = bootm(ide)
check('A5 after POST probing master and slave the MASTER is selected again (ATA hard-disk float test reads the selected device)', ide.sel == 0, f'sel={ide.sel}')
ide.sel = 0
callr(m, 'atapi_ready', dx=1)
check('A5b ... and after a packet command on the slave', ide.sel == 0 and ide.log[-1] != ('reset', 1), f'sel={ide.sel}')

# =============================================================================== B. packet sequencing (atapi_ready)
def ready_case(dev, label, expect_ah, expect_cf, expect_ops, extra=None):
    ide = Ide(dev)
    m = bootm(ide)
    ide.log.clear()
    ax, cf = callr(m, 'atapi_ready', dx=0)
    ok = (ax >> 8) == expect_ah and cf == expect_cf and pk_ops(ide) == expect_ops and (extra is None or extra(m, ide))
    check(label, ok, f'AH={ax>>8:02X} CF={int(cf)} ops={[hex(o) for o in pk_ops(ide)]}')
    return m, ide
ready_case(Dev('cd', eltorito_iso(2)), 'B1 medium ready: one TEST UNIT READY', 0, False, [0x00])
ready_case(Dev('cd', eltorito_iso(2), becoming=2), 'B2 becoming ready twice: TUR, SENSE, TUR, SENSE, TUR, then ready', 0, False, [0, 3, 0, 3, 0])
ready_case(Dev('cd', None), 'B3 no medium: TUR + SENSE then AH=31h at once (no retry loop)', 0x31, True, [0, 3])
m, ide = ready_case(Dev('cd', eltorito_iso(2), attention=True), 'B4 unit attention: noted in AT_CHG, retried, ready', 0, False, [0, 3, 0],
                    lambda m, i: bda(m, 'AT_CHG') & 1 == 1)
m, ide = ready_case(Dev('cd', eltorito_iso(2), becoming=1000), 'B5 never ready: gives up with AH=AAh (bounded retries)', 0xAA, True, None) if False else (None, None)
ide = Ide(Dev('cd', eltorito_iso(2), becoming=1000)); m = bootm(ide); ide.log.clear()
ax, cf = callr(m, 'atapi_ready', dx=0)
check('B5 never ready: gives up with AH=AAh after a bounded number of retries (48)', (ax >> 8) == 0xAA and cf and pk_ops(ide).count(0) == 48, f'AH={ax>>8:02X} TURs={pk_ops(ide).count(0)}')
ide = Ide(Dev('cd', eltorito_iso(2), hang=True)); m = bootm(ide); ide.log.clear()
ax, cf = callr(m, 'atapi_ready', dx=0)
check('B6 device hangs after PACKET: AH=80h timeout and an ATAPI soft reset (08h) is issued', (ax >> 8) == 0x80 and cf and ('reset', 0) in ide.log, f'AH={ax>>8:02X} log={ide.log[-3:]}')

# =============================================================================== C. El Torito catalog
def boot_iso(iso, label, expect_boot, expect_msg=None, cd=1, order=0, **kw):
    ide = Ide(Dev('cd', iso))
    m = bootm(ide, cd=cd, order=order)
    stops = kw.get('stops', (0x7C00,))
    r = run19(m, stops)
    t = text(m)
    ok = (bool(r) == expect_boot) and (expect_msg is None or expect_msg in t)
    check(label, ok, f'reached={r} msg={[l.strip() for l in screen(m) if "CD" in l][:2]}')
    return m, ide, r
m, ide, r = boot_iso(eltorito_iso(2), 'C1 floppy emulation 1.44M: boots, DL=00h, state active', True)
check('C1b  boot sector at 7C00 is the image sector (FLOP.., 55AA) and EM_ACT=1, EM_MT=2', m.mem(0x7C00, 4) == b'FLOP' and m.mem(0x7DFE, 2) == b'\x55\xAA' and bda(m, 'EM_ACT') == 1 and bda(m, 'EM_MT') == 2 and r.get('dl') == 0, f'dl={r.get("dl")} act={bda(m,0xF3)}')
ops = [e[2] for e in ide.log if e[0] == 'pkt']
check('C1c  wire order: TUR, READ(10) sector 17, catalog, image', [o[0] for o in ops][:4] == [0, 0x28, 0x28, 0x28] and [struct.unpack('>I', o[2:6])[0] for o in ops[1:4]] == [17, 18, 20], f'{[(hex(o[0]), struct.unpack(">I", o[2:6])[0]) for o in ops[:5]]}')
m, ide, r = boot_iso(eltorito_iso(0, count=5, nsect=12), 'C2 no emulation, 5 x 512 bytes at 07C0:0, DL=E0h', True)
exp = b''.join(pat(s) for s in range(5))
check('C2b  loaded bytes exact, byte after the 5th unit untouched, EM_ACT=2', m.mem(0x7C00, 2560) == exp and r.get('dl') == 0xE0 and bda(m, 'EM_ACT') == 2, f'dl={r.get("dl"):02X} match={m.mem(0x7C00,2560)==exp}')
check('C2c  byte past the load is not written (partial last sector discards the rest)', m.mem(0x7C00 + 2560, 16) == bytes(16), m.mem(0x7C00 + 2560, 4).hex())
m, ide, r = boot_iso(eltorito_iso(0, count=1, load_seg=0x0800), 'C3 no emulation at a catalog load segment 0800h: entered at 0800:0000', True, stops=(0x8000,))
check('C3b  loaded at 8000h', m.mem(0x8000, 512) == pat(0), '')
m, ide, r = boot_iso(eltorito_iso(1), 'C4 floppy emulation 1.2M also accepted', True)
m, ide, r = boot_iso(eltorito_iso(2, bad_sum=True), 'C5 RED-class: bad validation checksum refused with "no bootable CD"', False, 'no bootable CD')
m, ide, r = boot_iso(eltorito_iso(2, no55=True), 'C6 missing 55h AAh key bytes refused', False, 'no bootable CD')
m, ide, r = boot_iso(eltorito_iso(2, no_brvd=True), 'C7 no Boot Record Volume Descriptor refused', False, 'no bootable CD')
m, ide, r = boot_iso(eltorito_iso(4), 'C8 hard-disk emulation (media 4) refused, not hung', False, 'no bootable CD')
m, ide, r = boot_iso(eltorito_iso(2, bootable=0), 'C9 default entry not marked bootable refused', False, 'no bootable CD')
m, ide, r = boot_iso(eltorito_iso(2, platform=0xEF), 'C10 non-x86 platform refused', False, 'no bootable CD')
ide = Ide(Dev('cd', None)); m = bootm(ide, cd=1); r = run19(m)
check('C11 CD configured, tray empty: "CD: not ready or no disc", one TUR + one SENSE only (no delay), falls through to INT 18h', not r and 'CD: not ready or no disc' in text(m) and 'No bootable disk' in text(m) and pk_ops(ide) == [0, 3], f'ops={[hex(o) for o in pk_ops(ide)]}')
m = bootm(None, cd=1); r = run19(m)
check('C12 CD configured but no drive: silent (no CD message), straight to INT 18h', not r and 'CD:' not in text(m) and 'No bootable disk' in text(m), '')
ide = Ide(Dev('cd', eltorito_iso(2), becoming=3)); m = bootm(ide, cd=1); r = run19(m)
check('C13 drive still spinning up (3 not-ready answers): boots after the retries', bool(r) and r['dl'] == 0, f'{r}')
ide = Ide(Dev('cd', eltorito_iso(2))); m = bootm(ide, cd=0); r = run19(m)
check('C14 default order (CMOS 3Dh = 0, today\'s behaviour): the CD is never touched, no packet sent', not r and not pk_ops(ide) and 'No bootable disk' in text(m), f'ops={pk_ops(ide)}')
ide = Ide(Dev('cd', eltorito_iso(2))); m = bootm(ide, cd=2); r = run19(m)
check('C15 CD "Last": tried after A:/C: (none present here) and boots', bool(r), f'{r}')
ide = Ide(Dev('cd', eltorito_iso(0, count=1)), None); m = bootm(ide, cd=1)
ide2 = Ide(Dev('zip', zip_image()), Dev('cd', eltorito_iso(2)))
m = bootm(ide2, cd=1); r = run19(m)
check('C16 CD on the SLAVE with a Zip as master: the CD is found and booted', bool(r) and bda(m, 'EM_DEV') == 1, f'{r} dev={bda(m,0xF5)}')

# =============================================================================== D. floppy emulation INT 13h (after a CD boot)
ide = Ide(Dev('cd', eltorito_iso(2))); m = bootm(ide, cd=1); run19(m)
isoimg = ide.dev[0].media
def vsec(s): return bytes(isoimg[20 * 2048 + s * 512:20 * 2048 + s * 512 + 512])
ah, cf, r = int13(m, ax=0x0203, bx=0, cx=(1 << 8) | 5, dx=0x0100, es=0x0200)   # C=1 H=1 S=5, 3 sectors
lba = (1 * 2 + 1) * 18 + 4
check('D1 INT 13h AH=02 drive 00h reads the CD image: C1 H1 S5 x3 = virtual sectors 58..60', ah == 0 and not cf and m.mem(0x2000, 1536) == b''.join(vsec(lba + i) for i in range(3)), f'AH={ah:02X} CF={int(cf)} match={m.mem(0x2000,1536)==b"".join(vsec(lba+i) for i in range(3))}')
ah, cf, r = int13(m, ax=0x0201, bx=0, cx=0x0001, dx=0, es=0x0200)
check('D1b sector 0 (boot sector) readable again', ah == 0 and m.mem(0x2000, 4) == b'FLOP', '')
ah, cf, r = int13(m, ax=0x0301, bx=0, cx=0x0001, dx=0, es=0x0200)
check('D2 write refused: AH=03 (write protected), CF set', ah == 3 and cf, f'AH={ah:02X}')
ah, cf, r = int13(m, ax=0x0800, dx=0)
check('D3 AH=08: 18 sectors, 80 cylinders, 2 heads', ah == 0 and (r['cx'] & 0x3F) == 18 and (r['cx'] >> 8) == 79 and (r['dx'] >> 8) == 1, f'cx={r["cx"]:04X} dx={r["dx"]:04X}')
ah, cf, r = int13(m, ax=0x0201, bx=0, cx=(80 << 8) | 1, dx=0, es=0x0200)
check('D4 cylinder 80 refused (AH=04)', ah == 4 and cf, f'AH={ah:02X}')
ah, cf, r = int13(m, ax=0x0201, bx=0, cx=0x0001, dx=1, es=0x0200)
check('D5 DL=01h is the REAL A: (shifted up); there is none here, so it is NOT the CD image', ah != 0 and cf and m.mem(0x2000, 4) != b'FLOP' or ah != 0, f'AH={ah:02X}')
pk = 0x300
# M17 (review #9): the packet layout is El Torito 1.0 Figure 9: 0Ah user buffer segment, 0Ch load segment, 0Eh sector
# count, 10h cylinders low, 11h sectors + cylinder bits 9-8, 12h heads.  The buffer is pre-filled with A5h, not zero, so a
# field the ROM never writes shows up (the old layout left 11h-12h untouched).
m.uc.mem_write(0x400 + 0x100, b'\xA5' * 32)
r = m.int(0x13, ax=0x4B01, dx=0, ds=0x40, si=0x100)
p = m.mem(0x400 + 0x100, 19)
check('D6 INT 13h 4B01h: packet size 13h, media type 2, drive 00h, LBA 20, buffer seg 0 at 0Ah, load seg 07C0 at 0Ch, count 1 at 0Eh, geometry 79/18/2 at 10h-12h',
      p[0] == 0x13 and p[1] == 2 and p[2] == 0 and struct.unpack('<I', p[4:8])[0] == 20 and struct.unpack('<H', p[10:12])[0] == 0 and struct.unpack('<H', p[12:14])[0] == 0x07C0 and struct.unpack('<H', p[14:16])[0] == 1 and p[16] == 79 and p[17] == 18 and p[18] == 2 and not r['fl'] & 1,
      p.hex())
r = m.int(0x13, ax=0x4B00, dx=0, ds=0x40, si=0x100)
ah, cf, r = int13(m, ax=0x0201, bx=0, cx=0x0001, dx=0, es=0x0200)
check('D7 4B00h terminates: afterwards drive 00h is the real (absent) floppy again', ah != 0 and bda(m, 'EM_ACT') == 0, f'AH={ah:02X} act={bda(m,0xF3)}')
r = m.int(0x13, ax=0x4B01, dx=0, ds=0x40, si=0x100)
check('D8 4B01h with no emulation active: CF set', bool(r['fl'] & 1), '')
# no-emulation 4B01
ide = Ide(Dev('cd', eltorito_iso(0, count=4))); m = bootm(ide, cd=1); run19(m)
m.uc.mem_write(0x500, b'\xA5' * 32)
r = m.int(0x13, ax=0x4B01, dx=0xE0, ds=0x40, si=0x100)
p = m.mem(0x500, 19)
check('D9 4B01h after a no-emulation boot: media 0, drive E0h, count 4 at 0Eh, geometry zero at 10h-12h', p[0] == 0x13 and p[1] == 0 and p[2] == 0xE0 and struct.unpack('<H', p[14:16])[0] == 4 and p[16:19] == bytes(3), p.hex())

# =============================================================================== E. CD INT 13h extensions on E0h
iso = eltorito_iso(0, count=4)
ide = Ide(Dev('cd', iso)); m = bootm(ide, cd=1); run19(m)
ah, cf, r = int13(m, ax=0x4100, bx=0x55AA, dx=0xE0)
check('E1 AH=41h on E0h: BX=AA55h, extended access + removable bits', ah == 0x21 and (r['bx'] & 0xFFFF) == 0xAA55 and (r['cx'] & 3) == 3 and not cf, f'ax={r["ax"]:04X} bx={r["bx"]:04X} cx={r["cx"]:04X}')
dap = struct.pack('<BBHHHQ', 0x10, 0, 2, 0x0000, 0x0300, 17)
m.uc.mem_write(0x520, dap)
r = m.int(0x13, ax=0x4200, dx=0xE0, ds=0x0, si=0x520)
check('E2 AH=42h reads two 2048-byte sectors (17,18) to 0300:0000', not r['fl'] & 1 and m.mem(0x3000, 4096) == bytes(iso[17 * 2048:19 * 2048]), f'ah={r["ax"]>>8:02X}')
m.uc.mem_write(0x540, bytes(26)); m.uc.mem_write(0x540, b'\x1A')
r = m.int(0x13, ax=0x4800, dx=0xE0, ds=0x0, si=0x540)
q = m.mem(0x540, 26)
check('E3 AH=48h: bytes/sector 2048, total = image size in sectors', not r['fl'] & 1 and struct.unpack('<H', q[24:26])[0] == 2048 and struct.unpack('<I', q[16:20])[0] == len(iso) // 2048, f'{q.hex()}')
r = m.int(0x13, ax=0x4600, dx=0xE0)
check('E4 AH=46h eject: START STOP UNIT (LoEj) sent, medium gone', ('eject',) in ide.log, f'{[e[0] for e in ide.log][-3:]}')
r = m.int(0x13, ax=0x4200, dx=0xE0, ds=0x0, si=0x520)
check('E5 read after eject: AH=31h no media', (r['ax'] >> 8) == 0x31 and r['fl'] & 1, f'ah={r["ax"]>>8:02X}')
ah, cf, r = int13(m, ax=0x4100, bx=0x55AA, dx=0xE1)
check('E6 DL=E1h is not a drive: AH=01', ah == 1 and cf, '')
ide = Ide(Dev('zip', zip_image())); m = bootm(ide)
ah, cf, r = int13(m, ax=0x4100, bx=0x55AA, dx=0xE0)
check('E7 E0h with no CD-ROM (Zip only): AH=01', ah == 1 and cf, f'AH={ah:02X}')

# =============================================================================== F. Zip as a BIOS disk
zi = zip_image()
ide = Ide(Dev('zip', zi)); m = bootm(ide)
ah, cf, r = int13(m, ax=0x0800, dx=0x80)
cyl = ((r['cx'] >> 8) | (r['cx'] >> 6 & 3) << 8) + 1
check('F1 AH=08 on the Zip (80h): 8192 sectors -> 4 cylinders x 64 heads x 32 sectors, 1 drive', ah == 0 and cyl == 4 and (r['cx'] & 0x3F) == 32 and (r['dx'] >> 8) == 63 and (r['dx'] & 255) == 1, f'cx={r["cx"]:04X} dx={r["dx"]:04X}')
ah, cf, r = int13(m, ax=0x0204, bx=0, cx=(2 << 8) | 7, dx=0x0500 | 0x80, es=0x0200)   # C=2 H=5 S=7, 4 sectors
lba = (2 * 64 + 5) * 32 + 6
check('F2 AH=02 CHS (2,5,7) x4 reads Zip sectors 4294.. (512 B each)', ah == 0 and m.mem(0x2000, 2048) == zi[lba * 512:(lba + 4) * 512], f'AH={ah:02X} lba={lba}')
ah, cf, r = int13(m, ax=0x0201, bx=0, cx=0x0001, dx=0x80, es=0x0200)
check('F3 sector 0 is the boot sector with 55AA', ah == 0 and m.mem(0x2000, 4) == b'ZIP!' and m.mem(0x21FE, 2) == b'\x55\xAA', '')
dap = struct.pack('<BBHHHQ', 0x10, 0, 40, 0, 0x0400, 100)
m.uc.mem_write(0x520, dap)
r = m.int(0x13, ax=0x4200, dx=0x80, ds=0, si=0x520)
check('F4 AH=42h 40 sectors (two chunks of <=16 KB) from LBA 100', not r['fl'] & 1 and m.mem(0x4000, 40 * 512) == zi[100 * 512:140 * 512], f'ah={r["ax"]>>8:02X}')
newd = bytes((i * 11 + 3) & 255 for i in range(1024))
m.uc.mem_write(0x6000, newd)
ah, cf, r = int13(m, ax=0x0302, bx=0, cx=(0 << 8) | 3, dx=0x80, es=0x0600)       # write C0 H0 S3-4
check('F5 AH=03 write: the device model received WRITE(10) and the media holds the data', ah == 0 and bytes(ide.dev[0].media[2 * 512:4 * 512]) == newd and ('write', 2, 2) in ide.log, f'AH={ah:02X}')
ah, cf, r = int13(m, ax=0x0202, bx=0, cx=3, dx=0x80, es=0x0700)
check('F5b read back matches', ah == 0 and m.mem(0x7000, 1024) == newd, '')
ah, cf, r = int13(m, ax=0x1500, dx=0x80)
check('F6 AH=15h: type 3, 8192 sectors in CX:DX', (r['ax'] >> 8) == 3 and ((r['cx'] & 0xFFFF) << 16 | (r['dx'] & 0xFFFF)) == 8192 and not cf, f'ax={r["ax"]:04X} cx={r["cx"]:04X} dx={r["dx"]:04X}')
ah, cf, r = int13(m, ax=0x0201, bx=0, cx=0x0001, dx=0x81, es=0x0200)
check('F7 DL=81h with no second disk: AH=01', ah == 1 and cf, f'AH={ah:02X}')
ah, cf, r = int13(m, ax=0x0201, bx=0, cx=(4 << 8) | 1, dx=0x80, es=0x0200)
check('F8 cylinder 4 (beyond the medium) refused: AH=04', ah == 4 and cf, f'AH={ah:02X}')
r = m.int(0x13, ax=0x4900, dx=0x80)
check('F9 AH=49h before any change: no change (CF clear)', not r['fl'] & 1, '')
ide.dev[0].attention = True
ah, cf, r = int13(m, ax=0x0201, bx=0, cx=0x0001, dx=0x80, es=0x0200)
check('F10 media change (UNIT ATTENTION) is absorbed: the read still succeeds', ah == 0 and m.mem(0x2000, 4) == b'ZIP!', f'AH={ah:02X}')
r = m.int(0x13, ax=0x4900, dx=0x80)
check('F11 ... and AH=49h reports it once (AH=06, CF), then clears', (r['ax'] >> 8) == 6 and r['fl'] & 1, f'ah={r["ax"]>>8:02X}')
r = m.int(0x13, ax=0x4900, dx=0x80)
check('F11b second AH=49h: clear', not r['fl'] & 1, '')
# different capacity after a media change: the cache is refreshed
ide.dev[0].media = bytearray(zip_image(4096)); ide.dev[0].attention = True
ah, cf, r = int13(m, ax=0x0800, dx=0x80)
cyl = ((r['cx'] >> 8) | (r['cx'] >> 6 & 3) << 8) + 1
check('F12 new 4096-sector medium after a change: geometry re-read (2 cylinders)', ah == 0 and cyl == 2, f'cyl={cyl}')
ah, cf, r = int13(m, ax=0x4600, dx=0x80)
ah2, cf2, r = int13(m, ax=0x0201, bx=0, cx=0x0001, dx=0x80, es=0x0200)
check('F13 AH=46h eject then a read: AH=31h (no media)', ah == 0 and ah2 == 0x31 and cf2, f'eject AH={ah:02X} read AH={ah2:02X}')

# Zip boot
ide = Ide(Dev('zip', zi)); m = bootm(ide, zp=1); r = run19(m)
check('F14 Zip "First": INT 13h CHS read of sector 0, 55AA, booted with DL=80h', bool(r) and r['dl'] == 0x80 and m.mem(0x7C00, 4) == b'ZIP!', f'{r}')
ide = Ide(Dev('zip', None)); m = bootm(ide, zp=1); r = run19(m)
check('F15 Zip configured, no disk: "Zip: not ready or not bootable", falls through', not r and 'Zip: not ready' in text(m), '')
ide = Ide(Dev('cd', eltorito_iso(2)), Dev('zip', zi)); m = bootm(ide, cd=1, zp=1); r = run19(m)
check('F16 CD first and Zip first together: the CD wins', bool(r) and r['dl'] == 0, f'{r}')
ide = Ide(Dev('cd', None), Dev('zip', zi)); m = bootm(ide, cd=1, zp=1); r = run19(m)
check('F17 CD empty, Zip configured: falls from the CD to the Zip', bool(r) and r['dl'] == 0x80, f'{r}')


# =============================================================================== G. Setup writes the new boot-device fields (scripted keys through the real INT 16h)
UP_, DN_, LF_, RT_, TAB_, ENT_, F10_ = 0x4800, 0x5000, 0x4B00, 0x4D00, 0x0F09, 0x1C0D, 0x4400
sys.path.insert(0, 'tests')
import test_setup as TS                       # M11: F10 now opens the leave dialog (more keys than the 16-slot BDA ring holds): the Setup key feeder lives in test_setup
def setup_run(cmos, keys):
    m = TS.setup_machine(img, syms, cmos, keys)
    m.call('setup_main')
    return m
c = cmos_default(); fix_sums(c)
m = setup_run(c, SetupNav().keys('Boot from CD-ROM (ATAPI)') + [RT_, DN_, RT_, RT_] + TS.SAVE)
check('G1 Setup: CD-ROM Off->First, Zip Off->Last: CMOS 3Dh = 24h, checksums valid, reset requested', m.reset_req and c[0x3D] == 0x24 and sums_ok(c), f'3Dh={c[0x3D]:02X} reset={m.reset_req} sums={sums_ok(c)}')
c = cmos_default(); fix_sums(c)
m = setup_run(c, SetupNav().keys('Boot from CD-ROM (ATAPI)') + [LF_] + TS.SAVE)
check('G2 Left from Off wraps to Last (3Dh bits 3-2 = 2) and leaves the serial bits (3Dh bits 1-0) alone', c[0x3D] == 0x08 and sums_ok(c), f'3Dh={c[0x3D]:02X}')
c = cmos_default(); c[0x3D] = 0x03; fix_sums(c)
m = setup_run(c, SetupNav().keys('Boot from CD-ROM (ATAPI)') + [RT_] + TS.SAVE)
check('G3 existing 3Dh serial bits (monitor Off, redirection On = 03h) survive an edit of the CD field', c[0x3D] == 0x07, f'3Dh={c[0x3D]:02X}')

# =============================================================================== H. string I/O in the data phases (atapi_cmd called directly)
from unicorn.x86_const import UC_X86_REG_EFLAGS, UC_X86_REG_CS, UC_X86_REG_IP, UC_X86_REG_AX, UC_X86_REG_BX, UC_X86_REG_CX, UC_X86_REG_DX, \
    UC_X86_REG_SI, UC_X86_REG_DI, UC_X86_REG_BP, UC_X86_REG_DS, UC_X86_REG_ES

class Probe(Ide):
    """the model, counting for every data port word how it was moved: by a string instruction or one IN/OUT, and how many in a row with IF = 0"""
    m = None
    def arm(self, m):
        self.m, self.str_in, self.str_out, self.one, self.off, self.longest = m, 0, 0, 0, 0, 0
    def _seen(self, port):
        if port != 0x1F0 or self.m is None or self.state == 'pkt': return
        uc = self.m.uc
        at = uc.mem_read((uc.reg_read(UC_X86_REG_CS) << 4) + uc.reg_read(UC_X86_REG_IP), 3)
        op = bytes(at[:2])
        if op == b'\xF3\x6D': self.str_in += 1
        elif op == b'\xF3\x6F': self.str_out += 1
        else: self.one += 1
        if not uc.reg_read(UC_X86_REG_EFLAGS) & 0x200:
            self.off += 1; self.longest = max(self.longest, self.off)
    def rd(self, port, size):
        self._seen(port); return super().rd(port, size)
    def wr(self, port, val, size):
        self._seen(port); super().wr(port, val, size)

H = bootm(Ide(Dev('cd', None)))
def on_ins(uc, addr, size, ud):
    if H.ide is not None and getattr(H.ide, 'm', None) is not None and uc.reg_read(UC_X86_REG_EFLAGS) & 0x200:
        H.ide.off = 0                                      # interrupts are on at this instruction: a pending one is taken here
H.uc.hook_add(UC_HOOK_CODE, on_ins, None, 0xF0000, 0xFFFFF)

def rd10(lba, n): return struct.pack('>BBIBHBH', 0x28, 0, lba, 0, n, 0, 0)
def wr10(lba, n): return struct.pack('>BBIBHBH', 0x2A, 0, lba, 0, n, 0, 0)

def acmd(dev, packet, cx, es=0x2000, di=0, dh=0, iflag=True, buf=None, span=None):
    """atapi_cmd on a fresh Probe: the buffer's surroundings pre-filled with A5h (or buf at ES:DI).  -> (probe, ok-so-far dict, bytes from 16 before ES:DI)"""
    ide = Probe(dev)
    ide.arm(None)
    H.ide = ide
    lin = es * 16 + di
    span = (cx if span is None else span) + 64
    H.uc.mem_write(lin - 16, b'\xA5' * (span + 16))
    if buf is not None:
        H.uc.mem_write(lin, buf)
    H.uc.mem_write(0x340, packet)                          # SS:SI (call() sets SS = 30h)
    regs = {UC_X86_REG_DS: 0x40, UC_X86_REG_ES: es, UC_X86_REG_DI: di, UC_X86_REG_SI: 0x40, UC_X86_REG_CX: cx,
            UC_X86_REG_DX: dh << 8, UC_X86_REG_BX: 0x1234, UC_X86_REG_BP: 0x5678}
    for r, v in regs.items():
        H.uc.reg_write(r, v)
    H.uc.reg_write(UC_X86_REG_EFLAGS, 0x202 if iflag else 2)
    ide.arm(H)
    H.call('atapi_cmd', max_insn=12_000_000)
    ide.m = None
    cf = H.uc.reg_read(UC_X86_REG_EFLAGS) & 1
    ax = H.uc.reg_read(UC_X86_REG_AX)
    lost = [n for n, r in (('DS', UC_X86_REG_DS), ('ES', UC_X86_REG_ES), ('DI', UC_X86_REG_DI), ('SI', UC_X86_REG_SI), ('CX', UC_X86_REG_CX),
                           ('DX', UC_X86_REG_DX), ('BX', UC_X86_REG_BX), ('BP', UC_X86_REG_BP)) if H.uc.reg_read(r) != regs[r]]
    now_if = bool(H.uc.reg_read(UC_X86_REG_EFLAGS) & 0x200)
    st = dict(cf=cf, ah=ax >> 8, lost=lost, ifok=now_if == iflag, bad=ide.bad_data)
    return ide, st, H.mem(lin - 16, span + 16)

def good(st): return not st['cf'] and st['ah'] == 0 and not st['lost'] and st['ifok'] and not st['bad']
def shows(ide, st): return f'{st} str_in={ide.str_in} str_out={ide.str_out} single={ide.one} longest_if0={ide.longest}'
def framed(data, total): return b'\xA5' * 16 + data + b'\xA5' * (total - len(data))

cdm = b''.join(pat(s, 2048, 11) for s in range(24))
whole = cdm[2 * 2048:10 * 2048]                            # 8 sectors = 16 KB
def rcase(label, cx, mb=0xFFFE, di=3, dh=0, expect=None, iflag=True, es=0x2000, packet=None, strw=None, src=None):
    ide, st, got = acmd(Dev('cd', bytearray(cdm), maxblk=mb), packet or rd10(2, 8), cx, es=es, di=di, dh=dh, iflag=iflag)
    exp = (src if src is not None else whole)[dh * 512:][:cx] if expect is None else expect
    ok = good(st) and got == framed(exp, len(got) - 16) and (strw is None or ide.str_in == strw) and (not iflag or ide.longest <= 256)
    check(label, ok, shows(ide, st) + f' data={got[16:16 + len(exp)] == exp} around={got[:16] == bytes([0xA5]) * 16 and got[16 + len(exp):] == bytes([0xA5]) * (len(got) - 16 - len(exp))}')
    return ide

ide = rcase('H1 READ(10) 16 KB in one DRQ block into an odd offset: exact bytes, all 8192 words by rep insw', 16384, strw=8192)
check('H1b ... and with interrupts off for one 512-byte burst at most (the string words are moved with IF = 0)', ide.longest == 256, f'longest run of words with IF = 0: {ide.longest}')
rcase('H2 the same in DRQ blocks of 1500 bytes (each split into bursts): exact, no access past a block, all words by rep insw', 16384, mb=1500, strw=8192)
rcase('H3 an odd caller count (4095): 4095 bytes stored, not one more; the rest of the data phase is read away', 4095, strw=2047)
rcase('H3b one byte wanted', 1, strw=0)
rcase('H3c no byte wanted (verify): nothing stored, the data phase is read out', 0, strw=0)
rcase('H4 a longer data phase than the caller wants (1000 of 16384 bytes): the excess is discarded', 1000, strw=500)
one = rd10(2, 1)
rcase('H5 DH = 1: the first 512 bytes of a sector are discarded, the next 512 stored', 512, dh=1, packet=one, strw=256)
rcase('H5b DH = 3, DRQ blocks of 300 bytes (the discard crosses blocks): the last quarter', 512, mb=300, dh=3, packet=one, strw=256)
rcase('H6 a caller with interrupts off keeps them off, data exact', 4096, iflag=False)
rcase('H7 a buffer that ends at its segment\'s last byte (ES:F800, 2048 bytes): exact, nothing past it', 2048, di=0xF800, packet=one, strw=1024)

zimg = zip_image(64)
src = bytes((i * 13 + 7) & 255 for i in range(2048))
def wcase(label, cx, mb=0xFFFE, di=5, iflag=True, strw=None):
    dev = Dev('zip', bytearray(zimg), maxblk=mb)
    ide, st, got = acmd(dev, wr10(8, 4), cx, di=di, iflag=iflag, buf=src, span=2048)
    sent = cx & ~1                                          # an odd last byte is not sent: its word goes out as zero, as before string I/O
    exp = src[:sent] + bytes(2048 - sent)
    have = bytes(dev.media[8 * 512:12 * 512])
    ok = (good(st) and have == exp and bytes(dev.media[:8 * 512]) == zimg[:8 * 512] and bytes(dev.media[12 * 512:]) == zimg[12 * 512:]
          and got[16:16 + 2048] == src and (strw is None or ide.str_out == strw) and (not iflag or ide.longest <= 256))
    check(label, ok, shows(ide, st) + f' media={have == exp}')
    return ide

ide = wcase('H8 WRITE(10) 2048 bytes from an odd offset: the media holds them, all 1024 words by rep outsw', 2048, strw=1024)
check('H8b ... one 512-byte burst at most with interrupts off', ide.longest == 256, f'longest run of words with IF = 0: {ide.longest}')
wcase('H9 the same in DRQ blocks of 700 bytes: exact, no access past a block', 2048, mb=700, strw=1024)
wcase('H10 the caller has 1000 bytes of a 2048-byte data phase: the rest is zero-filled', 1000, mb=700, strw=500)
wcase('H11 an odd caller count (1001): 500 words, then zeros', 1001, strw=500)
wcase('H12 a caller with interrupts off keeps them off, media exact', 2048, iflag=False, strw=1024)

pk_ide = Probe(Dev('cd', bytearray(cdm))); pk_ide.arm(None); H.ide = pk_ide
words = []
orig_wr = pk_ide.wr
def pk_wr(port, val, size):
    if port == 0x1F0 and pk_ide.state == 'pkt':
        uc = H.uc
        words.append(bytes(uc.mem_read((uc.reg_read(UC_X86_REG_CS) << 4) + uc.reg_read(UC_X86_REG_IP), 2)))
    orig_wr(port, val, size)
pk_ide.wr = pk_wr
H.uc.mem_write(0x340, rd10(2, 1))
for r, v in ((UC_X86_REG_DS, 0x40), (UC_X86_REG_ES, 0x2000), (UC_X86_REG_DI, 0), (UC_X86_REG_SI, 0x40), (UC_X86_REG_CX, 2048), (UC_X86_REG_DX, 0)):
    H.uc.reg_write(r, v)
H.call('atapi_cmd', max_insn=12_000_000)
check('H13 the 12-byte packet goes out as six words by rep outsw, intact', words == [b'\xF3\x6F'] * 6 and [e[2] for e in pk_ide.log if e[0] == 'pkt'] == [rd10(2, 1)], f'{words}')

# =============================================================================== J. a drive that holds its next phase until Status (1F7h) is read
def held_dev(kind, media, **kw): return Dev(kind, media, hold_1f7=True, **kw)
jm = bootm(Ide(held_dev('cd', bytearray(cdm)), held_dev('zip', bytearray(zimg))))
check('J1 POST finds a holding CD-ROM and Zip (IDENTIFY PACKET DEVICE answers only after a 1F7h read)', (bda(jm, 'AT_T0'), bda(jm, 'AT_T1'), bda(jm, 'ZIP_DRV')) == (1, 2, 0x80),
      f'T0={bda(jm, "AT_T0")} T1={bda(jm, "AT_T1")} zip={bda(jm, "ZIP_DRV"):02X}')

def jcase(label, dev, packet, cx, ok_extra, buf=None, span=None):
    ide, st, got = acmd(dev, packet, cx, buf=buf, span=span)
    check(label, ok_extra(ide, st, got) and not st['lost'] and st['ifok'] and not st['bad'] and not ide.held and ('reset', 0) not in ide.log,
          shows(ide, st) + f' held={ide.held} tail={[e[0] for e in ide.log][-3:]}')

jcase('J2 packet, four data blocks and the completion of a holding drive: READ(10) exact', held_dev('cd', bytearray(cdm), maxblk=4096), rd10(2, 8), 16384,
      lambda i, st, got: good(st) and got == framed(whole, len(got) - 16))
wdev = held_dev('zip', bytearray(zimg), maxblk=512)
jcase('J3 the same for WRITE(10) in four 512-byte blocks: the media holds the data', wdev, wr10(8, 4), 2048,
      lambda i, st, got: good(st) and bytes(wdev.media[8 * 512:12 * 512]) == src, buf=src, span=2048)
jcase('J4 a holding drive that ends in CHECK CONDITION: AH=20h with the sense key, no timeout, no reset', held_dev('cd', None), bytes(12), 0,
      lambda i, st, got: st['cf'] and st['ah'] == 0x20 and H.uc.reg_read(UC_X86_REG_AX) & 255 == 2)

print(f'{"FAILED" if fails else "ALL PASS"}: {fails} failing')
sys.exit(1 if fails else 0)
