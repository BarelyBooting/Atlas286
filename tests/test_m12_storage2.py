# SPDX-License-Identifier: MIT
"""M12-STORAGE2 under Unicorn (evidence U, DEVELOPMENTAL until the harness-sweep verdict): D60 Q4 (one shared channel reset at POST, one bounded budget), D60 Q2 (Zip/CD INT 13h
0Ch/0Dh/11h/14h and AH=00h must not return stub success), D60 Q3 (status-code audit), and the review findings F1 (Setup attribute of the model text), F2 (slow slave), F12
(AH=14h BSY wait), F13 (stale drive-D CMOS bytes). A MODELLED channel (tests/ata_model.py + tests/atapi_model.py): logic only, not a real controller or drive; nothing here is
iron (I) or 86Box (E) evidence.

    python tests/test_m12_storage2.py           good build must pass everything; every RED build below must FAIL the named guards (about 10 minutes: the J tests wait out
                                                real timeout bounds under the model)
RED builds (NASM -D switches in src/): BUG_NOCHRESET (no channel reset at POST), BUG_RESET_PER_DRIVE (a reset before every unit), BUG_ABSENT_WAITS (an absent Device 0 spends a wait),
BUG_LATCHFIRST (F2: the slave's task-file latch test before the BSY wait), BUG_BUDGET_PER_UNIT (a fresh time budget per unit), BUG_UNBOUNDED_WAIT (the recovery wait has no bound),
BUG_ATP_STUB (the pre-D60 stub success on ATAPI), BUG_SEEK04 (47h out of range answers 04h), BUG_DIAGNOBSY (F12), BUG_SETUP_ATTR (F1), BUG_STALE_D (F13)."""
import sys, struct, re, pathlib
sys.path.insert(0, 'tests')
from test_m12_storage import *            # the shared helpers (bootm, i13, text, pv, disk, zip_image, eltorito_cd, setup_screen, ...)
from test_m12_storage import eltorito_cd

LBA8, LBA20 = 8192, 20160


def int13_const(name):
    """an `equ` of the one named place of the POST time policy (src/core/int13.asm HD_POST_*), derived from the source"""
    s = (ROOT / 'src/core/int13.asm').read_text()
    m = re.search(r'^%s\s+equ\s+(0x[0-9A-Fa-f]+|\d+)' % name, s, re.M)
    return int(m.group(1), 0)


WRAPS, INNER, OUTER, SETTLE = (int13_const(n) for n in ('HD_POST_WRAPS', 'HD_POST_INNER', 'HD_POST_OUTER', 'HD_POST_SETTLE'))
BACKSTOP = INNER * OUTER                   # the most status reads the whole probe can make (dead-PIT backstop)
FLOOR = (WRAPS - 1) * INNER                # every pass charges at most ONE PIT wrap, so a stuck unit costs at least this many reads
SLACK = 3 * INNER + SETTLE + 2000          # everything around a wait: the settle, a few passes of rounding, a few dozen status reads
PRE_G1 = 5                                 # M14 G1: an absent master reads 00h, a candidate for the empty-channel window, so the slave's select is also read before
                                           # the SRST (4 settle reads + 1): a pre-SRST cost, not budget. A present master goes straight to the SRST without it


def audit(sources):
    """D60 Q3: every `mov ah, <code>` for the five audited INT 13h status codes, as (function, code) pairs, from the source text of int13.asm and atapi.inc"""
    out = []
    for name, text_ in sources.items():
        func = None
        for l in text_.splitlines():
            m = re.match(r'([A-Za-z_]\w*):', l)
            if m:
                func = m.group(1)
            m = re.search(r'\bmov\s+ah\s*,\s*(0x[0-9A-Fa-f]+|\d+)\b', l)
            if m and int(m.group(1), 0) in (0x05, 0x07, 0x20, 0x40, 0xAA):
                out.append((func, int(m.group(1), 0)))
    return sorted(out)


# the intended mapping (IBM PC/PS/2 BIOS Interface Technical Reference, April 1987; docs/M12-storage2.md section 3): function -> the codes it may produce
AUDIT_EXPECT = sorted([
    ('int13', 0x40), ('int13', 0x40), ('int13', 0x07),          # AH=0Ch out of range and AH=47h out of range: seek failed; AH=09h table mismatch: drive parameter activity failed
    ('map_reason', 0x20), ('map_reason', 0x20), ('map_reason', 0xAA),   # transfer errors: generic controller failure; no device answering: drive not ready
    ('map_reason', 0x40), ('map_reason', 0x40),   # M14 A4 (dec 4): Error-register TK0NF maps to 40h, in the highest-first scan and in its BUG_G5_LOWFIRST RED fixture
    ('map_reason', 0x20), ('map_reason', 0x20), ('map_reason', 0x20), ('map_reason', 0xAA), ('map_reason', 0xAA), ('map_reason', 0xAA),   # M14 A4 (decs 3, 4): the Error-register decode (bits 5/3 to 20h, ABRT with DRDY clear to AAh) in the main scan and its RED fixture
    ('hd_ready', 0xAA),                                         # AH=09h/0Ch/10h/11h/47h on a drive that is not ready
    ('hd_reset', 0x05),                                         # AH=00h/0Dh: the unit did not come back
    ('hd_diag', 0x20),                                          # AH=14h: diagnostic failed
    ('atapi_cmd', 0x20), ('atapi_ready', 0xAA),                 # ATAPI: CHECK CONDITION (device-reported error) / medium not ready
    ('atp_reset', 0x05), ('atp_diag', 0x20), ('atp13', 0x40), ('atp13', 0x40),   # ATAPI AH=00h/0Dh, AH=14h, AH=0Ch out of range and AH=47h past the end (DISK-3, issue 11)
])


def bootm_poison(img, syms, ide, poison, at='hd_init'):
    """bootm, but the IDENTIFY buffer (0000:0600) holds `poison` when hd_init starts: whatever POST does, an identity may only come from a device that answered"""
    c = cmos_default()
    c[0x39] = 0
    c[0x3D] = 0
    fix_sums(c)
    m = Machine(img, syms, c, ram_kb=640)
    m.ide = ide
    m.add_card(0x3D4)
    a = 0xF0000 + syms[at]
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, addr, size, ud: uc.mem_write(0x600, poison), None, a, a)
    m.boot(0xF0000 + syms['post_setup_hook'], max_insn=20_000_000)
    return m


def poison_ident():
    w = [0] * 256
    w[0], w[1], w[3], w[6], w[49], w[60], w[61] = 0x0040, 99, 9, 9, 0x0200, 0x2000, 0
    name = b'POISON IDENTITY'.ljust(40)
    for i in range(20):
        w[27 + i] = name[2 * i] << 8 | name[2 * i + 1]
    return struct.pack('<256H', *w)


def run_all(defs):
    res = {}

    def ck(name, ok, msg=''):
        res[name] = (bool(ok), msg)

    img, syms = build(defs, board='pb686')
    zi = zip_image()
    cd = lambda: Dev('cd', eltorito_cd(), 'ATLAS CD MODEL')

    def st(m):
        return list(m.mem(PH('HD_ST'), 2))

    # ------------------------------------------------------------ A. D60 Q4: ONE shared channel reset at POST, then Device 0 and Device 1 classified independently
    ide = AtaIde(disk(LBA8, 1), disk(LBA20, 2))
    m = bootm(img, syms, ide)
    ix = [e[0] for e in ide.srst_log if e[1] == 'srst']             # the position in the command log at which the reset happened
    first_cmd = next((i for i, e in enumerate(ide.log) if e[0] == 'ata-cmd'), None)
    p_two = ide.polls
    ck('A1 master + slave: exactly ONE channel reset (SRST) at POST, issued BEFORE the first command to either device, and both disks are classified and exposed (80h, 81h)',
       ide.srst_count == 1 and len(ix) == 1 and first_cmd is not None and ix[0] <= first_cmd and pv(m, 'HD_PRES') == 2 and st(m) == [1, 1], f'srst={ide.srst_count} at {ix} first cmd {first_cmd} PRES={pv(m,"HD_PRES")} ST={st(m)}')
    matrix = [('ATA / absent', lambda: AtaIde(disk(LBA8, 1)), 1), ('absent / ATA', lambda: AtaIde(None, disk(LBA20, 2)), 1),
              ('ATA / ATA', lambda: AtaIde(disk(LBA8, 1), disk(LBA20, 2)), 1), ('CD / absent', lambda: AtaIde(cd()), 1), ('absent / CD', lambda: AtaIde(None, cd()), 1),
              ('CD / Zip', lambda: AtaIde(cd(), Dev('zip', zi)), 1), ('CHS-only / ATA', lambda: AtaIde(disk(LBA8, 1, lba=False), disk(LBA20, 2)), 1),
              ('ATA / CHS-only', lambda: AtaIde(disk(LBA8, 1), disk(LBA20, 2, lba=False)), 1), ('Zip / ATA', lambda: AtaIde(Dev('zip', zi), disk(LBA20, 2)), 1),
              ('absent / absent', lambda: AtaIde(), 0)]
    counts = {}
    for nm, mk, want in matrix:
        i_ = mk()
        bootm(img, syms, i_)
        counts[nm] = (i_.srst_count, want)
    ck('A2 the pair matrix: exactly one SRST whenever anything answers on the channel (never zero, never per drive), none on a channel that floats high (absent / absent)',
       all(a == b for a, b in counts.values()), str({k: v for k, v in counts.items() if v[0] != v[1]}))
    ide = AtaIde(None, disk(LBA20, 2))
    m = bootm(img, syms, ide)
    a, cf, r1 = i13(m, ax=0x0201, bx=0, cx=1, dx=0x80, es=0x0200)
    p_abs = ide.polls
    ck('A3 absent master + usable slave: still reaches slave classification (IDENTIFY went to unit 1, model kept, HD_ST = [0, 1], the slave is fixed disk 80h and READS), after exactly one reset',
       ide.srst_count == 1 and ('ata-cmd', 1, 0xEC, 0, 0) in ide.log and st(m) == [0, 1] and pv(m, 'HD_PRES') == 1 and pv(m, 'HD_UNIT') == 1 and a == 0 and m.mem(0x2000, 8) == b'DISK0002',
       f'srst={ide.srst_count} ST={st(m)} PRES={pv(m,"HD_PRES")} a={a:02X}')
    ck('A4 TIME, absent master: its absence does not consume the channel budget. Model polls %d with the master absent vs %d with it present (the work of classifying the slave is a subset, so never more); beyond the one post-reset settle (%d reads) it costs less than one wait pass (%d reads): Device 1 is neither suppressed nor delayed'
       % (p_abs, p_two, SETTLE, INNER), p_abs <= p_two + PRE_G1 and p_abs - SETTLE < INNER, f'absent={p_abs} present={p_two} settle={SETTLE} pass={INNER}')
    ide = AtaIde(None, cd())
    m = bootm(img, syms, ide)
    ck('A5 absent master + ATAPI slave: the CD-ROM on unit 1 is classified (AT_T1 = 1) after one reset, polls %d, no ATA fixed disk' % ide.polls, ide.srst_count == 1 and pv(m, 'AT_T1') == 1 and pv(m, 'HD_PRES') == 0 and ide.polls - SETTLE < INNER, f'srst={ide.srst_count} T1={pv(m,"AT_T1")} polls={ide.polls}')
    ide = AtaIde(cd(), disk(LBA20, 2))
    ide.srst_ua = True
    m = bootm(img, syms, ide)
    a10, cf10, r10 = i13(m, ax=0x1000, dx=0xE0)
    a_rd, cf_rd, r_rd = i13(m, ax=0x0201, bx=0, cx=1, dx=0x80, es=0x0200)
    ck('A6 ATAPI master + ATA slave: the shared SRST reset the CD-ROM too (model: srst-atapi 0, with UNIT ATTENTION enabled), it is still classified (AT_T0 = 1), answers INT 13h AH=10h after absorbing the UNIT ATTENTION a reset leaves (AT_CHG bit 0), and the ATA slave (80h) still reads',
       ide.srst_count == 1 and (ide.srst_log and any(e[1:] == ('srst-atapi', 0) for e in ide.srst_log)) and pv(m, 'AT_T0') == 1 and a10 == 0 and pv(m, 'AT_CHG') & 1 and a_rd == 0 and m.mem(0x2000, 8) == b'DISK0002' and pv(m, 'HD_PRES') == 1,
       f'srst={ide.srst_count} T0={pv(m,"AT_T0")} a10={a10:02X} CHG={pv(m,"AT_CHG")} rd={a_rd:02X}')
    # F2: a slow-starting slave (BSY for 200 channel reads after the reset) is WAITED FOR before its task file is tested
    ide = AtaIde(disk(LBA8, 1), disk(LBA20, 2, reset_busy=SETTLE + 200))
    m = bootm(img, syms, ide)
    ck('F2a a slave that is still BSY 200 reads after the post-reset settle is found (HD_ST = [1, 1], two fixed disks): the BSY wait comes BEFORE the task-file latch test (a BSY unit ignores task-file writes)',
       st(m) == [1, 1] and pv(m, 'HD_PRES') == 2 and ide.srst_count == 1, f'ST={st(m)} PRES={pv(m,"HD_PRES")}')
    ide = AtaIde(disk(LBA8, 1, reset_busy=SETTLE + 200), disk(LBA20, 2, reset_busy=SETTLE + 200))
    m = bootm(img, syms, ide)
    ck('F2b ... and with both units slow the total is one shared wait, not two (polls %d)' % ide.polls, st(m) == [1, 1] and ide.polls < SETTLE + INNER, f'ST={st(m)} polls={ide.polls}')
    # the ghost slave is still not adopted with the reorder
    ide = AtaIde(disk(LBA8, 1), None, ghost=True)
    m = bootm(img, syms, ide)
    ck('F2c the ghost-slave rejection (D3) still works: a slave that answers with the master\'s registers is not adopted', pv(m, 'HD_PRES') == 1 and st(m) == [1, 0], f'ST={st(m)}')

    # ------------------------------------------------------------ B. D60 Q2: the ATAPI facade of INT 13h
    def zipm(**kw):
        z = Dev('zip', zi, **kw)
        i_ = AtaIde(None, z)
        return i_, z, bootm(img, syms, i_)

    # B1: AH=00h / 0Dh = ATAPI DEVICE RESET of that device, not a channel reset; an ATA disk beside it is not touched
    ide = AtaIde(disk(LBA8, 1), Dev('zip', zi))
    m = bootm(img, syms, ide)
    n0, l0 = ide.srst_count, len(ide.log)
    r_00, r_0d = i13(m, ax=0x0000, dx=0x81), i13(m, ax=0x0D00, dx=0x81)
    new = ide.log[l0:]
    ck('B1 Zip (81h behind an ATA disk) AH=00h and AH=0Dh: success AND the Zip received an ATAPI DEVICE RESET (model: reset unit 1, twice); NOT a channel reset (SRST unchanged) and the ATA disk got no command',
       r_00[:2] == (0, False) and r_0d[:2] == (0, False) and new.count(('reset', 1)) == 2 and ide.srst_count == n0 and not [e for e in new if e[0] == 'ata-cmd'], f'{r_00[:2]} {r_0d[:2]} {new[:6]}')
    ide = AtaIde(cd())
    m = bootm(img, syms, ide)
    l0 = len(ide.log)
    r = i13(m, ax=0x0D00, dx=0xE0)
    ck('B2 CD-ROM facade (E0h) AH=0Dh: the CD-ROM is device-reset (model saw reset unit 0), success', r[:2] == (0, False) and ('reset', 0) in ide.log[l0:], f'{r[:2]} {ide.log[l0:][:4]}')
    ide, z, m = zipm(reset_lose_sig=True)
    r = i13(m, ax=0x0D00, dx=0x80)
    ck('B3 a Zip whose DEVICE RESET does not restore the packet signature: AH=05h (reset failed), CF set (an honest failure, not success)', r[:2] == (5, True), f'{r[:2]}')
    # B4: 14h
    ide = AtaIde(disk(LBA8, 1), Dev('zip', zi))
    m = bootm(img, syms, ide)
    l0 = len(ide.log)
    r = i13(m, ax=0x1400, dx=0x81)
    ide2 = AtaIde(cd())
    m2 = bootm(img, syms, ide2)
    l2 = len(ide2.log)
    r2 = i13(m2, ax=0x1400, dx=0xE0)
    ck('B4 AH=14h on the Zip (81h) and the CD-ROM (E0h): EXECUTE DEVICE DIAGNOSTIC reached the device (model: edd-atapi with its unit), success', r[:2] == (0, False) and ('edd-atapi', 1) in ide.log[l0:] and r2[:2] == (0, False) and ('edd-atapi', 0) in ide2.log[l2:], f'{r[:2]} {r2[:2]}')
    ide, z, m = zipm(diag_fail=True)
    r = i13(m, ax=0x1400, dx=0x80)
    ck('B5 a Zip whose diagnostic fails (Error = 05h): AH=20h (generic controller failure), CF set', r[:2] == (0x20, True), f'{r[:2]}')
    # B6: 0Ch seek on the Zip: the destination must exist in the 64 x 32 translation, the medium must be ready; no data is read
    ide, z, m = zipm()
    cyl_max = int.from_bytes(m.mem(PH('ZIP_CYL'), 2), 'little')
    i13(m, ax=0x1000, dx=0x80)              # (capacity is cached by the first prepared call)
    l0 = len(ide.log)
    ok_ = i13(m, ax=0x0C00, cx=(3 << 8) | 1, dx=0x0080)
    cyl = int.from_bytes(m.mem(PH('ZIP_CYL'), 2), 'little')
    last = i13(m, ax=0x0C00, cx=((cyl - 1) & 255) << 8 | ((cyl - 1) >> 8) << 6 | 32, dx=0x3F80)       # last cylinder, head 63, sector 32
    past = i13(m, ax=0x0C00, cx=(cyl & 255) << 8 | (cyl >> 8) << 6 | 1, dx=0x0080)                         # one cylinder past the end
    s0 = i13(m, ax=0x0C00, cx=(3 << 8) | 0, dx=0x0080)                                                     # sector 0 does not exist
    h64 = i13(m, ax=0x0C00, cx=(3 << 8) | 1, dx=0x4080)                                                    # head 64 does not exist
    reads = [e for e in ide.log[l0:] if e[0] == 'pkt' and e[1] in (0x28, 0x2A)]
    ck('B6 Zip AH=0Ch seek: inside the translation succeeds (cyl 3, and the last cylinder/head 63/sector 32 of %d cylinders), past it or sector 0 or head 64 fail AH=40h (seek failed); nothing is read or written' % cyl,
       ok_[:2] == (0, False) and last[:2] == (0, False) and past[:2] == (0x40, True) and s0[:2] == (0x40, True) and h64[:2] == (0x40, True) and not reads and cyl > 1,
       f'{ok_[:2]} {last[:2]} {past[:2]} {s0[:2]} {h64[:2]} cyl={cyl}')
    z.media, = [None]
    nm = i13(m, ax=0x0C00, cx=(3 << 8) | 1, dx=0x0080)
    ck('B7 Zip AH=0Ch with NO medium: AH=31h (no medium), not the old success', nm[:2] == (0x31, True), f'{nm[:2]}')
    # B8: 11h
    ide, z, m = zipm()
    okr = i13(m, ax=0x1100, dx=0x0080)
    z.media = None
    nmr = i13(m, ax=0x1100, dx=0x0080)
    ide3 = AtaIde(cd())
    m3 = bootm(img, syms, ide3)
    cdr = [i13(m3, ax=ah << 8, dx=0xE0)[:2] for ah in (0x0C, 0x11)]
    ck('B8 AH=11h: Zip success while the medium is ready, AH=31h with no medium (same post-condition as an LBA fixed disk: present and ready); the CD-ROM facade has no CHS positioning: AH=0Ch and 11h fail AH=01h (invalid function), not success',
       okr[:2] == (0, False) and nmr[:2] == (0x31, True) and cdr == [(1, True), (1, True)], f'{okr[:2]} {nmr[:2]} {cdr}')

    # ------------------------------------------------------------ C. D60 Q3: the five status codes (IBM PC/PS/2 BIOS Interface Technical Reference, Apr 1987)
    srcs = {n: (ROOT / p).read_text() for n, p in (('int13', 'src/core/int13.asm'), ('atapi', 'src/storage/atapi.inc'))}
    got = audit(srcs)
    ck('C1 AUDIT: every use of 05h/07h/20h/40h/AAh as `mov ah, code` in int13.asm and atapi.inc is in the function the mapping allows (reset failure 05h, parameter-init failure 07h, generic controller failure 20h, seek failure 40h, not ready AAh)',
       got == AUDIT_EXPECT, 'unexpected: %s missing: %s' % ([x for x in got if x not in AUDIT_EXPECT], [x for x in AUDIT_EXPECT if x not in got]))
    mut = dict(srcs)
    mut['int13'] = re.sub(r'(hd_reset:.*?\.f:\s+mov ah,) 0x05', r'\1 0x07', srcs['int13'], flags=re.S, count=1)         # the reset failure answers 07h
    mut2 = dict(srcs)
    mut2['int13'] = srcs['int13'].replace('mov ah, 0x40\n', 'mov ah, 0x04\n', 1).replace('mov ah, 0x40\r\n', 'mov ah, 0x04\r\n', 1)   # the seek failure answers 04h
    ck('C1r the audit is not vacuous: a reset failure that answers 07h, and a seek failure that answers 04h, are both REFUSED by the same check', audit(mut) != AUDIT_EXPECT and audit(mut2) != AUDIT_EXPECT, f'{len(audit(mut))} {len(audit(mut2))}')
    ide, m = AtaIde(disk(LBA8, 1), disk(LBA20, 2)), None
    m = bootm(img, syms, ide)

    def dap(lba):
        m.uc.mem_write(0x520, struct.pack('<BBHHHQ', 0x10, 0, 1, 0, 0x0500, lba))
    res47 = []
    for dl, lba in ((0x80, LBA8), (0x81, LBA20), (0x80, LBA8 - 1)):
        dap(lba)
        r = m.int(0x13, ax=0x4700, dx=dl, ds=0, si=0x520, max_insn=6_000_000)
        res47.append((r['ax'] >> 8, bool(r['fl'] & 1)))
    ck('C2 AH=47h (extended seek) past the end of either disk is a SEEK failure, AH=40h, the same status as AH=0Ch outside the geometry (it was 04h, sector not found); the last sector still succeeds',
       res47 == [(0x40, True), (0x40, True), (0, False)], f'{res47}')
    r0c = i13(m, ax=0x0C00, cx=(8 << 8) | 1, dx=0x0080)
    ide.dev[0].status, ide.dev[0].not_ready = 0x10, True
    rnr = i13(m, ax=0x0C00, cx=(1 << 8) | 1, dx=0x0080)
    ide.dev[0].not_ready = False
    ide.dev[1].diag_fail = True
    rdg = i13(m, ax=0x1400, dx=0x0081)
    ck('C3 the other mappings by behaviour: AH=0Ch outside the geometry 40h, a drive that is not ready AAh, a failing diagnostic 20h', r0c[0] == 0x40 and rnr[0] == 0xAA and rdg[0] == 0x20, f'{r0c[0]:02X} {rnr[0]:02X} {rdg[0]:02X}')

    # D62-1 PROVISIONAL (Fable 5.1, D62): the post-SRST settle. A unit that reads FFh for the first 1000 channel reads after the reset (an interface not driven yet) must not be called absent
    ide = AtaIde(disk(LBA8, 1, reset_float=1000), disk(LBA20, 2, reset_float=1000))
    m = bootm(img, syms, ide)
    ck('S1 post-reset settle: both units read FFh (not driven yet) for 1000 channel reads after the reset; the first status read comes after the counted settle (%d reads, >= 2 ms), so both are found (HD_ST = [1, 1])' % SETTLE, st(m) == [1, 1] and ide.srst_count == 1, f'ST={st(m)}')
    ide = AtaIde()
    m = bootm(img, syms, ide)
    ck('S2 worst case (a), NO disk: a floating channel costs nothing (no reset, no settle): %d status reads in all, fewer than one wait pass (%d)' % (ide.polls, INNER), ide.polls < INNER and ide.srst_count == 0, f'polls={ide.polls}')
    # ------------------------------------------------------------ D. review findings
    # F12: AH=14h waits for BSY clear before 90h, and the command goes to the selected unit
    ide = AtaIde(disk(LBA8, 1), disk(LBA20, 2))
    m = bootm(img, syms, ide)
    ide.dev[1].busy = 40
    ide.dev[0].busy = 40
    r80 = i13(m, ax=0x1400, dx=0x80)
    ide.dev[1].busy = 40
    r81 = i13(m, ax=0x1400, dx=0x81)
    ck('F12 AH=14h: the unit is not BSY when 90h is written (model: no command written to a busy unit), the command runs on the selected unit (diagnostic log unit 0 for 80h, unit 1 for 81h), both succeed',
       r80[:2] == (0, False) and r81[:2] == (0, False) and ide.busy_cmds == [] and [u for u, c in ide.diag_log][-2:] == [0, 1], f'{r80[:2]} {r81[:2]} busy_cmds={ide.busy_cmds} log={ide.diag_log}')
    # F13: stale drive-D CMOS fields on ami286 boards
    neat = build(defs, board='86box-neat')
    ide = AtaIde(disk(LBA8, 1), disk(LBA20, 2))
    m = bootm(neat[0], neat[1], ide)
    c2 = bytearray(m.cmos)
    had = c2[0x1A] == 0x2F and c2[0x24] | c2[0x25] << 8 == 20
    ide1 = AtaIde(disk(LBA8, 1))
    m1 = bootm(neat[0], neat[1], ide1, cmos=bytearray(c2))
    c = m1.cmos
    dflds = [c[0x1A]] + list(c[0x24:0x2D])
    ck('F13 [86box-neat] a CMOS that an earlier two-disk boot filled, now with ONE disk: 12h = F0h (no drive D) and the drive-D fields 1Ah, 24h-2Ch are cleared, not left stale; checksum valid',
       had and c[0x12] == 0xF0 and not any(dflds) and sums_ok(c), f'had={had} 12h={c[0x12]:02X} D={bytes(dflds).hex()}')
    ide0 = AtaIde()
    m0 = bootm(neat[0], neat[1], ide0, cmos=bytearray(c2))
    c = m0.cmos
    ck('F13b ... and with NO disk (12h = 00h as before), the same drive-D fields are cleared', c[0x12] == 0 and not any([c[0x1A]] + list(c[0x24:0x2D])) and sums_ok(c), f'12h={c[0x12]:02X}')
    # F1: Setup draws the model text with the row's attribute (it was drawn with attribute 00 beside 1F)
    def attrs_ok(ide_):
        m_ = bootm(img, syms, ide_)
        scr = setup_screen(m_)
        bad_, seen = [], 0
        for r_ in range(4, 20):
            ln = scr[r_][:78]
            if 'Fixed disk' in ln and '(auto-detected)' in ln:      # M15 UXP (UX-17, CC-T): the Setup label
                line = bytes(m_.mem(0xB8000 + r_ * 160, 160))
                lab = line[ln.index('Fixed disk') * 2 + 1]
                c0 = ln.index('(auto-detected)') + len('(auto-detected)')
                vals = ln[c0:].strip()
                if not vals:
                    continue
                seen += 1
                first = c0 + len(ln[c0:]) - len(ln[c0:].lstrip())
                for col in range(first, first + len(vals)):
                    if line[col * 2 + 1] != lab:
                        bad_.append((r_, col, line[col * 2 + 1], lab))
        return bad_, seen
    b1, s1 = attrs_ok(AtaIde(disk(LBA8, 1), disk(LBA20, 2, model='SLAVE MODEL')))
    b2, s2 = attrs_ok(AtaIde(disk(LBA8, 1, lba=False, model='OLD CHS')))
    ck('F1 Setup, Fixed disk 0 / Fixed disk 1 rows: EVERY cell of the model text (and the " MB 80h" / "unsupported" text after it) has the attribute of the row label (E1 only compared characters; the model text was drawn with attribute 00)',
       not b1 and not b2 and s1 == 2 and s2 >= 1, f'{b1[:3]} {b2[:3]} rows {s1}/{s2}')

    # ------------------------------------------------------------ E. D64: the ATA test rig cross-check items (evidence stream, not authority; see docs/M12-storage2.md section 5)
    # (a) the budget is ONE named constant
    i13src = srcs['int13']
    pat_ = r'M3A_TMO_OUTER|M3A_TMO_INNER|M3A_PIT_WRAPS'
    uses = [l for l in i13src.splitlines() if re.search(pat_, l) and not l.lstrip().startswith(';')]
    mut_src = i13src.replace('mov cx, HD_POST_INNER', 'mov cx, M3A_TMO_INNER', 1)
    uses_m = [l for l in mut_src.splitlines() if re.search(pat_, l) and not l.lstrip().startswith(';')]
    ck('E1a every wait of the POST probe is expressed through the one named place (int13.asm HD_POST_WRAPS / INNER / OUTER / SETTLE, budget set by the macro HD_POST_BUDGET_SET): the code names none of the m3a_ata_wait bounds; a source that takes the inner count from them again is refused by the same check',
       len(uses) == 0 and len(uses_m) == 1 and i13src.count('HD_POST_BUDGET_SET') >= 3 and i13src.count('HD_POST_INNER') >= 2, f'{uses[:2]} mutated={len(uses_m)}')
    # (b) signature before any register write other than the device select: an ATAPI slave whose signature a host write to Sector Count/Number would overwrite
    ide = AtaIde(disk(LBA8, 1), Dev('cd', eltorito_cd(), 'ATLAS CD MODEL', sig_clobber=True, reset_status=0x10))
    m = bootm(img, syms, ide)
    ck('E1b ATAPI SLAVE whose packet signature a write to Sector Count / Sector Number overwrites: still classified as the CD-ROM (AT_T1 = 1), not an ATA disk; the signature is read right after BSY clears, before the slave latch test writes anything',
       pv(m, 'AT_T1') == 1 and pv(m, 'HD_PRES') == 1 and st(m) == [1, 0], f'T1={pv(m,"AT_T1")} ST={st(m)}')
    # (c, f) capacity from words 60-61; the measured CF (word 0 044Ah, word 49 2B00, 993/16/63, 1,000,944); word 1 = 3FFFh clamp; > 1024 cylinders
    stec = AtaDev(1000944, chs=(993, 16, 63), word0=0x044A, w49=0x2B00, model='STEC M2T', content=bytes(4096 * 512))
    ide = AtaIde(stec)
    m = bootm(img, syms, ide)
    polls_cf = ide.polls
    g = geom08(i13(m, ax=0x0800, dx=0x80)[2])
    m.uc.mem_write(0x520, struct.pack('<BBHHHQ', 0x10, 0, 1, 0, 0x0500, 1000943))
    last = m.int(0x13, ax=0x4200, dx=0x80, ds=0, si=0x520, max_insn=6_000_000)['ax'] >> 8
    n0 = len(ide.data_cmds)
    m.uc.mem_write(0x520, struct.pack('<BBHHHQ', 0x10, 0, 1, 0, 0x0500, 1000944))
    past = m.int(0x13, ax=0x4200, dx=0x80, ds=0, si=0x520, max_insn=6_000_000)['ax'] >> 8
    ck('E1c the measured CF (IDENTIFY word 0 = 044Ah, not 848Ah; word 49 = 2B00; 993/16/63; 1,000,944 sectors): classified ATA by signature/IDENTIFY, NOT by a word-0 value, exposed as 80h with capacity from words 60-61 (993/16/63 = 1,000,944 exactly), the last sector reads, one past it is refused 04h with no command; POST took less than the settle plus one wait pass (worst case b)',
       pv(m, 'HD_PRES') == 1 and g[:3] == (993, 16, 63) and pv(m, 'G_TOTLO', 2) | pv(m, 'G_TOTHI', 2) << 16 == 1000944 and last == 0 and past == 4 and len(ide.data_cmds) == n0 and polls_cf < SETTLE + INNER, f'{g} last={last} past={past} polls={polls_cf}')
    big = AtaDev(4000000, chs=(16383, 16, 63), content=bytes(4096 * 512))
    ide = AtaIde(big)
    m = bootm(img, syms, ide)
    g = geom08(i13(m, ax=0x0800, dx=0x80)[2])
    tot = pv(m, 'G_TOTLO', 2) | pv(m, 'G_TOTHI', 2) << 16
    ck('E1d a 4,000,000-sector disk whose IDENTIFY word 1 is the 3FFFh clamp (16383): the capacity comes from words 60-61 (%d), word 1 is not used, INT 13h shows %d cylinders x %d heads x %d (<= 1024 cylinders)' % (4000000, g[0], g[1], g[2]),
       tot == 4000000 and g[0] <= 1024 and g[0] * g[1] * g[2] <= 4000000 and g[0] * g[1] * g[2] > 3_900_000, f'{g} tot={tot}')
    # (d) out of range is refused BEFORE any ATA command
    ide = AtaIde(disk(8064, 1))                                  # 8 x 16 x 63 = 8064 exactly
    m = bootm(img, syms, ide)
    n0 = len(ide.data_cmds)
    oor = {}
    for nm, ah, cx, dx in (('cyl8', 2, (8 << 8) | 1, 0x80), ('head16', 2, 1, 0x1080), ('sec0', 2, 0, 0x80), ('sec64', 2, 64, 0x80), ('w-cyl8', 3, (8 << 8) | 1, 0x80), ('v-head16', 4, 1, 0x1080)):
        a, cf, r = i13(m, ax=ah << 8 | 1, cx=cx, dx=dx, es=0x200)
        oor[nm] = (a, cf)
    a2, cf2, r2 = i13(m, ax=0x0202, cx=(7 << 8) | 63, dx=0x0F80, es=0x200)             # the last sector, two sectors: one is past the end
    a3, cf3, r3 = i13(m, ax=0x0302, cx=(7 << 8) | 63, dx=0x0F80, es=0x200)
    ext = {}
    for ah, lba, cnt in ((0x42, 8064, 1), (0x42, 8063, 2), (0x43, 8063, 2), (0x44, 8064, 1), (0x44, 8000, 100)):
        m.uc.mem_write(0x520, struct.pack('<BBHHHQ', 0x10, 0, cnt, 0, 0x0500, lba))
        rr = m.int(0x13, ax=ah << 8, dx=0x80, ds=0, si=0x520, max_insn=6_000_000)
        ext[(ah, lba, cnt)] = (rr['ax'] >> 8, bool(rr['fl'] & 1))
    m.uc.mem_write(0x520, struct.pack('<BBHHHQ', 0x10, 0, 1, 0, 0x0500, 8064))
    rr = m.int(0x13, ax=0x4700, dx=0x80, ds=0, si=0x520, max_insn=6_000_000)
    ck('E1e OUT OF RANGE never reaches the drive (an out-of-range access wedged a drive until power-cycle in the ATA test rig E evidence): CHS read/write/verify outside the geometry (cyl 8, head 16, sector 0 and 64), a 2-sector read/write at the last sector, AH=42h/43h/44h at or across the end and AH=47h past it all fail (04h / 40h) with NO command sent to the model',
       all(v == (4, True) for v in oor.values()) and (a2, cf2) == (4, True) and (a3, cf3) == (4, True) and all(v == (4, True) for v in ext.values()) and rr['ax'] >> 8 == 0x40 and len(ide.data_cmds) == n0,
       f'{oor} {a2:02X} {a3:02X} {ext} new={ide.data_cmds[n0:][:3]}')
    # (e) never trust: poison in the IDENTIFY buffer must not become an identity
    pois = poison_ident()
    out = []
    for nm, dev in (('ERR abort', disk(LBA8, 1, ident_fail=True)), ('no DRQ', disk(LBA8, 1, ident_silent=True))):
        ide = AtaIde(dev)
        m = bootm_poison(img, syms, ide, pois)
        out.append((nm, pv(m, 'HD_PRES'), st(m), 'POISON' in text(m)))
    ide = AtaIde()
    m = bootm_poison(img, syms, ide, pois)
    out.append(('no device', pv(m, 'HD_PRES'), st(m), 'POISON' in text(m)))
    ide = AtaIde(disk(LBA8, 1))
    m = bootm_poison(img, syms, ide, pois)
    ok_ = pv(m, 'HD_PRES') == 1 and pv(m, 'G_TOTLO', 2) == LBA8
    ck('E1f POISON: a unit whose IDENTIFY aborts (ERR), never raises DRQ, or is not there leaves the poisoned buffer (a valid-looking LBA identity) UNPARSED: no fixed disk, HD_ST = [0, 0]; a real disk still replaces the poison with its own identity',
       all(o[1] == 0 and o[2] == [0, 0] and not o[3] for o in out) and ok_, f'{out} real={ok_}')
    # (g) POST never uses 90h
    ide = AtaIde(disk(LBA8, 1), disk(LBA20, 2))
    m = bootm(img, syms, ide)
    ide2 = AtaIde(cd(), disk(LBA20, 2))
    bootm(img, syms, ide2)
    ck('E1g POST (reset, presence, classification, IDENTIFY) never sends EXECUTE DEVICE DIAGNOSTIC (90h): none in the model log for ATA/ATA or CD/ATA; AH=14h alone sends it',
       not [e for i_ in (ide, ide2) for e in i_.log if e[0] == 'ata-cmd' and e[2] == 0x90] and not [e for e in ide2.log if e[0] == 'edd-atapi'], '')
    # (h) 91h
    allsrc = ''.join((ROOT / p_).read_text() for p_ in ('src/storage/ata.inc', 'src/core/int13.asm', 'src/storage/atapi.inc', 'src/storage/eltorito.inc', 'src/core/post.asm'))
    # M14 A15: 91h now exists for CHS-mode units, in ONE place (int13.asm hd_idp, inside the M14_NO_A15 switch); LBA drives still get none (tests/test_m14_a15.py R4-LBA)
    # 0.96: with block transfers the byte is sent by hd_ncmd, which hd_idp calls; the other branch of %ifdef HD_MUL has it in hd_idp itself. One build has one of the two
    i13s = (ROOT / 'src/core/int13.asm').read_text().replace('\r\n', '\n')
    al91 = lambda s: re.findall(r'mov\s+al\s*,\s*(?:0x91|91h)\b', s, re.I)
    at = i13s.find('\n%ifdef HD_MUL\nhd_idp:'); mul = []
    if at >= 0:                                                    # the two branches: to the %else and the %endif of the same level
        depth, part = 0, []
        for ln in i13s[at + 1:].split('\n'):
            w = ln.split(';')[0].split()[:1]
            if w and w[0].startswith('%if'): depth += 1
            elif w == ['%endif']: depth -= 1
            elif w == ['%else'] and depth == 1: mul.append('\n'.join(part)); part = []
            if depth == 0: mul.append('\n'.join(part)); break
            part.append(ln)
    ck('E1h INITIALIZE DEVICE PARAMETERS (91h) is written in exactly one place of a build, for hd_idp in int13.asm (M14 A15, CHS-mode units only), and in none of ata.inc, atapi.inc, eltorito.inc, post.asm',
       len(al91(allsrc)) == 2 and len(mul) == 2 and [len(al91(x)) for x in mul] == [1, 1] and len(re.findall(r'mov\s+cl\s*,\s*(?:0x91|91h)\b', allsrc, re.I)) == 1,
       f"mov al, 91h: {len(al91(allsrc))} in the five files, {[len(al91(x)) for x in mul]} in the two branches of hd_idp")
    # (i) NUL padding in the model strings
    nulm = 'OLD CHS' + '\0' * 33
    ide = AtaIde(disk(LBA8, 1, lba=False, model=nulm), Dev('cd', eltorito_cd(), 'ATLAS CD' + '\0' * 32))
    m = bootm(img, syms, ide)
    t_ = text(m); nul = b'\0' in m.mem(0xB8000, 4000)[::2] or b'\0' in m.post_com      # 0.94: the raw cells and COM1 (rows_text marks a cell of another colour, such as a label, as NUL)  # screen-textonly: looks for raw NUL characters, which no colour changes
    scr = setup_screen(m)
    ctl = [r_ for r_ in scr[4:20] if any(ord(c) < 32 for c in r_[:78])]
    ck('E1i NUL-padded model strings (5 of 8 measured IDENTIFY files are NUL padded): the POST line for the unsupported disk and for the CD-ROM and the Setup row show the name and no raw NUL/control character',
       'OLD CHS' in t_ and 'ATLAS CD' in t_ and not nul and not ctl and 'OLD CHS' in ''.join(scr), f'{[repr(r_[:60]) for r_ in ctl[:1]]}')
    return res


def run_slow(defs):
    """tests that wait out real timeout bounds under the model. The bounds come from the constants (HD_POST_*), never from typed numbers; the model's PIT is NOT a clock (the harness returns a
    counter that moves by 7 per read), so these show the BOUND of the budget in status reads (floor and backstop), not 31 seconds: that is bench observation 1 and 2 of docs/M12-storage2.md section 6"""
    IDEW = 'ATA' if '-DM18_NO_IDEW' in defs else 'IDE'      # M18 D225 (AR-46 item 3): "IDE" in user-visible text
    res = {}

    def ck(name, ok, msg=''):
        res[name] = (bool(ok), msg)
    img, syms = build(defs, board='pb686')
    BIG = 600_000_000
    zi = zip_image()
    ide = AtaIde(disk(LBA8, 1, stuck_busy=True), disk(LBA20, 2))
    m = bootm(img, syms, ide, max_insn=BIG)
    P = ide.polls
    ck('J3 reset/recovery timeout ends CLEANLY (worst case d, never ready): a master that never leaves BSY after the one reset: POST completes (%s), one SRST, the unit is recorded not ready (HD_ST[0] = 3), ONE POST line says so, reads %d between the floor %d and the backstop %d'
       % ('CMOS settings valid' in text(m), P, FLOOR, BACKSTOP), 'CMOS settings valid' in text(m) and ide.srst_count == 1 and pv(m, 'HD_ST') == 3 and pv(m, 'HD_PRES') == 0 and FLOOR <= P <= BACKSTOP and text(m).count('no answer (timed out)') == 1 and IDEW + ' master: no answer (timed out)' in text(m), f'polls={P} ST={m.mem(PH("HD_ST"), 2).hex()}')
    ide = AtaIde(disk(LBA8, 1), disk(LBA20, 2, stuck_busy=True))
    m = bootm(img, syms, ide, max_insn=BIG)
    a, cf, r = i13(m, ax=0x0201, bx=0, cx=1, dx=0x80, es=0x0200)
    ck('F2d a slave that NEVER leaves BSY is bounded and dropped: POST completes, master found (80h reads), HD_ST = [1, 3], one SRST, ONE line "IDE slave: no answer (timed out)" ("ATA" with -DM18_NO_IDEW, D225) (M15 UXP UX-05, CC-T), reads %d within the budget (<= %d + slack)' % (ide.polls, P),
       'CMOS settings valid' in text(m) and ide.srst_count == 1 and list(m.mem(PH('HD_ST'), 2)) == [1, 3] and pv(m, 'HD_PRES') == 1 and a == 0 and m.mem(0x2000, 8) == b'DISK0001' and FLOOR <= ide.polls <= P + SLACK and text(m).count('no answer (timed out)') == 1 and IDEW + ' slave: no answer (timed out)' in text(m), f'polls={ide.polls} ST={m.mem(PH("HD_ST"), 2).hex()} a={a:02X}')
    # ONE shared budget: the master needs 60% of what a stuck unit costs, the slave never comes within it. The units reset concurrently, so the slave gets what is LEFT; a fresh budget
    # per unit would add the master's 60% to a full budget (160%).
    ide = AtaIde(disk(LBA8, 1, reset_busy=int(P * 0.6)), disk(LBA20, 2, reset_busy=P * 3))
    m = bootm(img, syms, ide, max_insn=BIG)
    ck('J4 ONE budget for the channel: master back after 60%% of a full budget, slave never within it: the whole POST makes %d reads, no more than one budget (%d + slack), the slave is dropped (HD_ST = [1, 3]); two slow devices never cost 2 x 31 s' % (ide.polls, P),
       ide.polls <= P + SLACK and list(m.mem(PH('HD_ST'), 2)) == [1, 3] and 'CMOS settings valid' in text(m), f'polls={ide.polls} ST={m.mem(PH("HD_ST"), 2).hex()} P={P}')
    # (c) a slow vintage disk: busy for most of the budget, still found
    ide = AtaIde(disk(LBA8, 1, reset_busy=int(P * 0.8)))
    m = bootm(img, syms, ide, max_insn=BIG)
    ck('J8 worst case (c), a slow disk: BSY for 80%% of the budget after the reset: found (HD_ST = [1, 0], 80h), the whole POST makes %d reads, within the budget' % ide.polls, list(m.mem(PH('HD_ST'), 2)) == [1, 0] and pv(m, 'HD_PRES') == 1 and ide.polls <= P + SLACK, f'polls={ide.polls} P={P}')
    # absent master: the time of Device 1's classification against a hung master (what the master's absence COULD have cost)
    ide = AtaIde(None, disk(LBA20, 2))
    m = bootm(img, syms, ide, max_insn=BIG)
    p_abs = ide.polls
    ck('J5 absent master costs ~nothing against what it could have cost: Device 1 classified in %d reads (the settle is %d) vs %d for a hung master (one full budget): under 1%%' % (p_abs, SETTLE, P), list(m.mem(PH('HD_ST'), 2)) == [0, 1] and p_abs * 100 < P and p_abs - SETTLE < INNER, f'{p_abs} vs {P}')
    # reset failures at run time
    ide = AtaIde(disk(LBA8, 1), disk(LBA20, 2))
    m = bootm(img, syms, ide)
    ide.dev[0].stuck_busy = True
    r = m.int(0x13, ax=0x0000, dx=0x80, max_insn=BIG)
    ck('J6 AH=00h with a unit that does not come back after the reset: AH=05h (reset failed), CF set, bounded', r['ax'] >> 8 == 5 and r['fl'] & 1, f'ah={r["ax"] >> 8:02X} cf={r["fl"] & 1}')
    ide = AtaIde(None, Dev('zip', zi, reset_hang=True))
    m = bootm(img, syms, ide, max_insn=BIG)
    r = m.int(0x13, ax=0x0000, dx=0x80, max_insn=BIG)
    ck('J7 a Zip whose DEVICE RESET leaves it BSY for ever: AH=00h answers 05h after ONE bound, it does not hang', r['ax'] >> 8 == 5 and r['fl'] & 1, f'ah={r["ax"] >> 8:02X}')
    return res


def main():
    fails = 0
    good = run_all(())
    for k, (ok, msg) in good.items():
        print('PASS' if ok else 'FAIL', k, '|', msg)
        fails += not ok
    print('good build:', 'ALL PASS' if not fails else '%d FAILING' % fails)
    reds = [
        ('-DBUG_NOCHRESET', ('A1', 'A2')),                         # zero channel resets at POST
        ('-DBUG_RESET_PER_DRIVE', ('A1', 'A2')),                   # a reset per device
        ('-DBUG_ABSENT_WAITS', ('A4', 'A5')),                      # an absent Device 0 spends a full pass of reads
        ('-DBUG_LATCHFIRST', ('F2a',)),                            # F2: the slave latch test before the BSY wait
        ('-DBUG_ATP_STUB', ('B1', 'B2', 'B3', 'B4', 'B5', 'B6', 'B7', 'B8')),  # the pre-D60 stub success on ATAPI
        ('-DBUG_SEEK04', ('C2',)),                                 # 47h out of range answers 04h
        ('-DBUG_DIAGNOBSY', ('F12',)),                             # F12
        ('-DBUG_SETUP_ATTR', ('F1',)),                             # F1
        ('-DBUG_STALE_D', ('F13', 'F13b')),                        # F13
        ('-DBUG_NOSETTLE', ('S1',)),                               # D62-1: first status read straight after SRST
        ('-DBUG_SIGLAST', ('E1b',)),                               # D64 b: signature after the latch writes
        ('-DBUG_CHS_XOR', ('E1e',)),                               # D64 d: out-of-geometry CHS accepted (the carry cleared by the XOR)
        ('-DBUG_NORANGE', ('E1e',)),                               # D64 d: no capacity check before the commands
        ('-DBUG_IDENT_NOCHECK', ('E1f',)),                         # D64 e: failed IDENTIFY parsed anyway
        ('-DBUG_RAWMODEL', ('E1i',)),                              # D64 i: raw model bytes on screen
    ]
    allred = True
    for d, names in reds:
        rr = run_all((d,))
        miss = [n for n in names if not any(k.split(' ')[0] == n and not v[0] for k, v in rr.items())]
        print('PASS RED' if not miss else 'FAIL RED', d, 'caught ' + ','.join(names) if not miss else 'NOT CAUGHT ' + ','.join(miss))
        allred = allred and not miss
    slow = run_slow(())
    for k, (ok, msg) in slow.items():
        print('PASS' if ok else 'FAIL', k, '|', msg)
        fails += not ok
    for d, names in (('-DBUG_UNBOUNDED_WAIT', ('J3', 'F2d')), ('-DBUG_BUDGET_PER_UNIT', ('J4',)), ('-DBUG_ABSENT_WAITS', ('J5',)), ('-DBUG_NOCHRESET', ('J3',)), ('-DBUG_ATP_STUB', ('J7',)), ('-DBUG_NOBUDGET', ('J3',))):
        rr = run_slow((d,))
        miss = [n for n in names if not any(k.split(' ')[0] == n and not v[0] for k, v in rr.items())]
        print('PASS RED' if not miss else 'FAIL RED', d, 'caught ' + ','.join(names) if not miss else 'NOT CAUGHT ' + ','.join(miss))
        allred = allred and not miss
    print('SUMMARY', 'ok' if not fails and allred else 'FAILED', 'failing=%d all_red_caught=%s' % (fails, allred))
    sys.exit(0 if not fails and allred else 1)


if __name__ == '__main__':
    main()
