# SPDX-License-Identifier: MIT
"""M14 A15: CHS transfers on ATA drives without LBA, under Unicorn, on the modelled channel (tests/ata_model.py). Evidence label U: a model
written from the public ATA description; not a drive, not iron, not 86Box. External authority: ATA-1/ATA-2 task file and INITIALIZE DEVICE
PARAMETERS (91h); the prior-art specs docs/research/m14-specs/SPEC-chs.md (R1-R9) and SPEC-chs-real-drives.md (L1-L7); RECONCILIATION decisions
11-14, 24-26, 28; the owner's ruling M14 brief 4.4 item 6 (a refused 91h refuses the unit, unless word 53 bit 0 and words 54-56 = the geometry set).
Atlas's own design where it says so (the POST line text, 09h for a 128-sector transfer off a paragraph boundary is IBM's rule, adopted).

Subjects are DERIVED, never typed: the three blanked IDENTIFY fixtures of real CHS-only drives (tests/fixtures/m14-a15, made by
tools/a15_fixtures.py; geometry read from words 1, 3, 6 at test time) plus synthetic geometries the specs name (615/4/17; 1500/16/63 for the
halving; exactly 1024 cylinders; LBA bit with no sector count). Expected register values come from an independent formula in this file
(logical CHS -> LBA by the logical geometry, LBA -> physical CHS by the drive's own heads and sectors), not from Atlas.

    python tests/test_m14_a15.py                  good build: every check passes; -DM14_NO_A15 and each BUG_A15_* build fail the named REDs
    python tests/test_m14_a15.py --root <tree>    the checks only, against another tree (the M13 source: the REDs must fail there)"""
import sys, struct, re, pathlib, json
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from harness import ROOT, cmos_default, fix_sums
from priv import P, PH, PRIV_SEG
from ata_model import AtaDev, AtaIde
import test_m12_storage as S
from test_m14_a16 import build_at

FIX = pathlib.Path(__file__).resolve().parent / 'fixtures' / 'm14-a15'


def words(blob):
    return struct.unpack('<256H', blob)


def fixtures():
    """name -> 512-byte blanked IDENTIFY; an empty set is a refusal, not a pass"""
    man = json.loads((FIX / 'MANIFEST.json').read_text())
    out = {k: (FIX / v['fixture']).read_bytes() for k, v in sorted(man.items())}
    if not out:
        raise SystemExit('REFUSED: no IDENTIFY fixtures under ' + str(FIX))
    for k, b in out.items():
        if any(words(b)[10:20]):
            raise SystemExit('REFUSED: fixture %s carries words 10-19 (a serial)' % k)
    return out


def logical(c, h, s):
    """decision 11, independent of the ROM: pass-through at 1024 cylinders or fewer, else halve/double at most 3 times; None = refused"""
    n = 0
    while c > 1024:
        if n == 3:
            return None
        c, h, n = c >> 1, h << 1, n + 1
    return c, h, s


def phys(lba, h, s):
    """LBA -> (cylinder, head, sector) by the drive's own geometry"""
    return lba // (h * s), (lba // s) % h, lba % s + 1


def tf_expect(lba, h, s, unit=0):
    c, hd, sc = phys(lba, h, s)
    return (unit, 0x20, 1, sc, c & 255, c >> 8, 0xA0 | unit << 4 | hd)


def synth(c, h, s, model, **kw):
    return AtaDev(c * h * s, lba=False, chs=(c, h, s), model=model, serial='', sparse=True, strict6=True, strict_drq=True, **kw)


def real(blob, **kw):
    w = words(blob)
    return AtaDev(w[1] * w[3] * w[6], lba=False, chs=(w[1], w[3], w[6]), ident=blob, sparse=True, strict6=True, strict_drq=True, **kw)


def subjects():
    """(tag, factory(**kw) -> AtaDev, physical C/H/S). The real ones come from the fixtures."""
    out = []
    for name, blob in fixtures().items():
        w = words(blob)
        out.append((name, (lambda b: lambda **kw: real(b, **kw))(blob), (w[1], w[3], w[6])))
    for c, h, s in ((615, 4, 17), (1500, 16, 63), (1024, 16, 63)):
        out.append(('syn%d-%d-%d' % (c, h, s), (lambda c, h, s: lambda **kw: synth(c, h, s, 'SYNTH CHS %d' % c, **kw))(c, h, s), (c, h, s)))
    return out


def lt(ide):
    """the last data command's task file, or None"""
    return ide.tf[-1] if ide.tf else None


def chs_regs(c, h, s):
    """INT 13h CX/DX for logical cylinder c, head h, sector s (drive 80h)"""
    return (c & 255) << 8 | (c >> 8 & 3) << 6 | s, h << 8 | 0x80


def run_all(root, defs=()):
    res = {}

    def ck(name, ok, msg=''):
        res[name] = (bool(ok), msg)
    img, syms = build_at(root, defs)

    def boot(ide):
        return S.bootm(img, syms, ide)

    def read(m, c, h, s, n=1, es=0x2000, bx=0):
        cx, dx = chs_regs(c, h, s)
        r = m.int(0x13, ax=0x0200 | n, bx=bx, cx=cx, dx=dx, es=es, max_insn=40_000_000)
        return r['ax'] >> 8, bool(r['fl'] & 1), r

    for tag, mk, (C, H, Sp) in subjects():
        lg = logical(C, H, Sp)
        if lg is None:
            continue
        Cl, Hl, Sl = lg
        dev = mk()
        ide = AtaIde(dev)
        m = boot(ide)
        t = S.text(m)
        a, cf, r = read(m, 0, 0, 1)
        first = lt(ide) if ide.tf else None
        ck('R1-%s CHS-only unit (word 49 bit 9 clear) %d/%d/%d: fixed disk 80h, HD_PRES 1, 40:75 1, POST says "Hard disk 0: ... MB, CHS"; the first read '
           'goes out as select A0h, sector 1, cylinder 0, head 0, and returns physical sector 0' % (tag, C, H, Sp),
           S.pv(m, 'HD_PRES') == 1 and S.bd(m, 0x75) == 1 and re.search(r'Hard disk 0: \d+ MB, CHS', t) and a == 0 and
           first == (0, 0x20, 1, 1, 0, 0, 0xA0) and m.mem(0x20000, 4) == (0).to_bytes(4, 'little'), f'a={a:02X} tf={first} PRES={S.pv(m,"HD_PRES")} 75={S.bd(m,0x75)}')
        # R2: register-exact oracle over a population derived from the live geometry
        pop = sorted({(0, 0, 1), (0, 0, Sl), (0, Hl - 1, 1), (0, Hl - 1, Sl), (Cl - 1, 0, 1), (Cl - 1, Hl - 1, Sl), (Cl - 1, Hl - 1, 1),
                      (Cl // 2, Hl // 2, (Sl + 1) // 2)} | ({(1023, 15, 63)} if (Cl, Hl, Sl) == (1024, 16, 63) else set()))
        bad = []
        for c, h, s in pop:
            a, cf, _ = read(m, c, h, s)
            lba = (c * Hl + h) * Sl + s - 1
            if a or lt(ide) != tf_expect(lba, H, Sp) or m.mem(0x20000, 4) != lba.to_bytes(4, 'little'):
                bad.append(((c, h, s), a, lt(ide), tf_expect(lba, H, Sp)))
        ck('R2-%s register-exact oracle, %d logical addresses derived from the live geometry (corners, middle%s): 1F2-1F6 = the physical CHS of the LBA, data right' %
           (tag, len(pop), ', 1023/15/63' if (Cl, Hl) == (1024, 16) else ''), pop and not bad, f'{bad[:2]}')
        # R3: 91h at init, after AH=00h, after the timeout recovery, at AH=09h
        n91 = lambda: [e for e in ide.log if e[0] == 'ata-cmd' and e[2] == 0x91]
        at_init = n91()
        S.i13(m, ax=0x0000, dx=0x80)
        after_reset = n91()[len(at_init):]
        S.i13(m, ax=0x0900, dx=0x80)
        after_09 = n91()[len(at_init) + len(after_reset):]
        ck('R3-%s 91h with heads %d and sectors %d: once at POST (after IDENTIFY), again after AH=00h, again at AH=09h' % (tag, H, Sp),
           at_init == [('ata-cmd', 0, 0x91, H, Sp)] and after_reset == [('ata-cmd', 0, 0x91, H, Sp)] and after_09 == [('ata-cmd', 0, 0x91, H, Sp)] and
           [e for e in ide.log if e[0] == 'ata-cmd'][:2] == [('ata-cmd', 0, 0xEC, 0, 0), ('ata-cmd', 0, 0x91, H, Sp)], f'{at_init} {after_reset} {after_09}')
        # R4: a drive without LBA never sees bit 6 (select or command)
        ck('R4-%s no select byte with bit 6 ever reached the drive (POST, IDENTIFY, 91h, reads, reset), and no command was refused for it' % tag,
           dev.bit6 == 0 and not [e for e in ide.log if e[0] == 'bit6-cmd'], f'bit6={dev.bit6} sel={sorted(set(ide.sel_log))}')
        # R5: three sectors across the end of a track, of the last head, of cylinder 0 (physical): data in LBA order
        lba0 = H * Sp - 2
        c, rem = divmod(lba0, Hl * Sl)
        h, s0 = divmod(rem, Sl)
        a, cf, r = read(m, c, h, s0 + 1, n=3)
        one = '-DM19_NO_MULTI' in defs          # v0.95: one command for the run (the drive counts on in the geometry 91h gave it); before, one a sector
        want = [tf_expect(lba0 + i, H, Sp) for i in range(3)] if one else [tf_expect(lba0, H, Sp)[:2] + (3,) + tf_expect(lba0, H, Sp)[3:]]
        ck('R5-%s a 3-sector read from LBA %d crosses sector, head and cylinder boundaries of the drive: one command of 3 from the start CHS, data = LBA %d, %d, %d' % (tag, lba0, lba0, lba0 + 1, lba0 + 2),
           a == 0 and [m.mem(0x20000 + 512 * i, 4) for i in range(3)] == [(lba0 + i).to_bytes(4, 'little') for i in range(3)] and
           ide.tf[-len(want):] == want, f'a={a:02X} tf={ide.tf[-3:]}')
        # AH=08h / 15h / 48h / 41h agree with the logical geometry
        a8, _, r8 = S.i13(m, ax=0x0800, dx=0x80)
        t15 = S.i13(m, ax=0x1500, dx=0x80)[2]
        n15 = (t15['cx'] & 0xFFFF) << 16 | (t15['dx'] & 0xFFFF)
        m.uc.mem_write(0x600, struct.pack('<H', 0x1E) + bytes(28))
        r48 = m.int(0x13, ax=0x4800, dx=0x80, ds=0, si=0x600, max_insn=6_000_000)
        r41 = m.int(0x13, ax=0x4100, bx=0x55AA, dx=0x80)
        ck('R8-%s AH=08h = %d/%d/%d (logical, decision 11), AH=15h type 3 with C x H x S, AH=48h total the same, AH=41h answers' % (tag, Cl, Hl, Sl),
           S.geom08(r8)[:3] == (Cl, Hl, Sl) and t15['ax'] >> 8 == 3 and n15 == Cl * Hl * Sl and int.from_bytes(m.mem(0x610, 4), 'little') == Cl * Hl * Sl and
           r41['bx'] == 0xAA55, f'08h={S.geom08(r8)} 15h={n15} 48h={int.from_bytes(m.mem(0x610,4),"little")}')
        last = Cl * Hl * Sl - 1
        a, cf, _ = read(m, Cl - 1, Hl - 1, Sl)
        ck('R8b-%s the last logical sector (%d/%d/%d) lands on physical %s' % (tag, Cl - 1, Hl - 1, Sl, phys(last, H, Sp)),
           a == 0 and lt(ide) == tf_expect(last, H, Sp) and m.mem(0x20000, 4) == last.to_bytes(4, 'little'), f'a={a:02X} {lt(ide)}')
        # EDD on a CHS unit (the mapping layer serves it)
        m.uc.mem_write(0x520, struct.pack('<BBHHHQ', 0x10, 0, 2, 0, 0x3000, 100))
        r42 = m.int(0x13, ax=0x4200, dx=0x80, ds=0, si=0x520, max_insn=10_000_000)
        ck('G1-%s AH=42h LBA 100 x2 on the CHS unit: success, data of LBA 100 and 101, sent as physical CHS' % tag,
           not r42['fl'] & 1 and m.mem(0x30000, 4) == (100).to_bytes(4, 'little') and m.mem(0x30200, 4) == (101).to_bytes(4, 'little') and
           lt(ide) == (tf_expect(101, H, Sp) if '-DM19_NO_MULTI' in defs else tf_expect(100, H, Sp)[:2] + (2,) + tf_expect(100, H, Sp)[3:]), f'ah={r42["ax"]>>8:02X} {lt(ide)}')
        # L6: out of range never reaches the drive
        n0 = len(ide.log)
        a1 = read(m, Cl, 0, 1)[0] if Cl < 1024 else 4          # (cylinder 1024 cannot be expressed in CX: only the sector is tried then)
        a2, _, _ = read(m, 0, 0, Sl + 1)
        ck('L6-%s cylinder %d (one past%s) and sector %d (one past): 04h, nothing sent to the drive' % (tag, Cl, '' if Cl < 1024 else ', not expressible', Sl + 1),
           a1 == 4 and a2 == 4 and not [e for e in ide.log[n0:] if e[0] == 'ata-cmd'], f'{a1:02X} {a2:02X}')

    # ---------------------------------------------------------------- R7: DH at or above the logical heads
    for c, h, s in ((1024, 16, 63), (615, 4, 17)):
        ide = AtaIde(synth(c, h, s, 'R7 DISK'))
        m = boot(ide)
        outs, n0, s0 = [], len(ide.log), len(ide.sel_log)
        for dh in sorted({h, 16, 255}):
            cx, dx = chs_regs(0, 0, 1)
            r = m.int(0x13, ax=0x0201, bx=0, cx=cx, dx=dh << 8 | 0x80, es=0x2000, max_insn=6_000_000)
            outs.append((dh, r['ax'] >> 8))
        ck('R7-%d DH = %s on a %d-head unit: 04h each, no ATA command, and no select byte written with a head nibble' % (h, sorted({h, 16, 255}), h),
           all(a == 4 for _, a in outs) and not [e for e in ide.log[n0:] if e[0] == 'ata-cmd'] and all(v & 0x0F == 0 for v in ide.sel_log[s0:]), f'{outs}')

    # ---------------------------------------------------------------- R9: the LBA bit with no sector count
    ide = AtaIde(synth(993, 16, 63, 'R9 NO COUNT', w49=0x0200))
    m = boot(ide)
    a, cf, _ = read(m, 0, 0, 1)
    ck('R9 word 49 bit 9 set but words 60-61 zero: exposed in CHS mode (select A0h, 91h sent)', S.pv(m, 'HD_PRES') == 1 and a == 0 and (lt(ide) or (0,) * 7)[6] == 0xA0 and
       [e for e in ide.log if e[0] == 'ata-cmd' and e[2] == 0x91], f'a={a:02X} {ide.tf[-1:]}')
    # R4 the other way: an LBA disk still gets E0h on its data commands
    ide = AtaIde(S.disk(8192, 1))
    m = boot(ide)
    n0 = len(ide.tf)                                      # v0.95: POST reads sector 0 and what its first entry names (part_geo); this disk's entries are filler, so that address is any
    read(m, 0, 0, 1)
    ck('R4-LBA an LBA disk: its data commands carry E0h (bit 6 set), no 91h is sent to it', ide.tf[n0:] and all(t[6] == 0xE0 for t in ide.tf[n0:]) and all(t[6] & 0xF0 == 0xE0 for t in ide.tf) and
       not [e for e in ide.log if e[0] == 'ata-cmd' and e[2] == 0x91], f'{ide.tf[-1:]}')

    # ---------------------------------------------------------------- R6: counts (decision 13), on an LBA disk and a CHS unit
    for kind, mk in (('LBA', lambda: S.disk(8192, 1)), ('CHS', lambda: synth(615, 4, 17, 'R6 DISK'))):
        ide = AtaIde(mk())
        m = boot(ide)
        got = {}
        for name, al, es, bx in (('0', 0, 0x1000, 0), ('129', 129, 0x1000, 0), ('128@10', 128, 0x1000, 0x10), ('128@1', 128, 0x1000, 0x1)):
            n0 = len(ide.data_cmds)
            r = m.int(0x13, ax=0x0200 | al, bx=bx, cx=1, dx=0x80, es=es, max_insn=80_000_000)
            got[name] = (r['ax'] >> 8, len(ide.data_cmds) - n0)
        full = 128 if '-DM19_NO_MULTI' in defs else 2            # v0.95: runs of 127 at most
        ck('R6-%s AL=0: 01h; AL=129: 09h; AL=128 at BX=0010h: success, two commands (127 + 1); AL=128 at BX=0001h: 09h; no command for a refused count' % kind,
           got == {'0': (1, 0), '129': (9, 0), '128@10': (0, full), '128@1': (9, 0)}, f'{got}')

    # ---------------------------------------------------------------- AL on error (decision 14); L4 drain; L5 error register
    blob = fixtures().get('wdac280')
    w = words(blob)
    dev = real(blob, bad={5}, unc_drq=True)
    ide = AtaIde(dev)
    m = boot(ide)
    a, cf, r = read(m, 0, 0, 4, n=4)
    alv = r['ax'] & 255
    a2, cf2, _ = read(m, 0, 0, 7)
    ck('A1 AH=02h of 4 sectors from LBA 3 with LBA 5 unreadable: CF set, AL = 2 (the sectors done, decision 14)', cf and alv == 2, f'ah={a:02X} al={alv}')
    ck('L4 the drive offered the data block with the error (DRQ): it was drained, so the next command was taken (no command while DRQ) and LBA 6 reads right',
       a2 == 0 and m.mem(0x20000, 4) == (6).to_bytes(4, 'little') and not [e for e in ide.log if e[0] == 'cmd-while-drq'], f'a2={a2:02X} {[e for e in ide.log if e[0]=="cmd-while-drq"]}')
    dev.regs[1] = 0x01
    a3, cf3, _ = read(m, 0, 0, 8)
    ck('L5 the Error register reads 01h with ERR clear: not an error, the read succeeds', a3 == 0 and not cf3, f'a3={a3:02X}')

    # ---------------------------------------------------------------- L1: the translation returns to the power-up default on every reset
    dev = real(blob, power_hs=(w[3] // 2 or 1, w[6]))
    ide = AtaIde(dev)
    m = boot(ide)
    probe = (w[1] - 1) * w[3] * w[6] + w[6] * (w[3] - 1)      # the first sector of the last head of the last cylinder: wrong under any other translation
    c, rem = divmod(probe, w[3] * w[6])
    h, s0 = divmod(rem, w[6])
    a, cf, _ = read(m, c, h, s0 + 1)
    okpost = a == 0 and m.mem(0x20000, 4) == probe.to_bytes(4, 'little')
    S.i13(m, ax=0x0000, dx=0x80)
    a, cf, _ = read(m, c, h, s0 + 1)
    okreset = a == 0 and m.mem(0x20000, 4) == probe.to_bytes(4, 'little')
    ck('L1 a drive whose power-up translation (%d heads) differs from IDENTIFY: LBA %d reads right after POST and again after AH=00h (91h re-sent)' % (w[3] // 2 or 1, probe),
       okpost and okreset, f'post={okpost} reset={okreset}')

    # ---------------------------------------------------------------- L2 and the owner's exception
    def refused(m, ide):
        t = S.text(m)
        return S.pv(m, 'HD_PRES') == 0 and S.pv(m, 'HD_ST') == 2 and 'IDE master: unsupported, INITIALIZE (91h) refused' in t and not ide.data_cmds
    for name in ('wdac280', 'wdac2120'):
        b = fixtures()[name]
        ide = AtaIde(real(b, refuse91=True))
        m = boot(ide)
        ck('L2-%s 91h refused, words 53-58 zero: the unit is refused (HD_PRES 0, HD_ST 2, one POST line), no data command' % name, refused(m, ide), S.text(m)[:300])
    b = fixtures()['st3250a']
    w = words(b)
    exc = w[53] & 1 and w[54:57] == (w[1], w[3], w[6])
    ide = AtaIde(real(b, refuse91=True))
    m = boot(ide)
    ck('L2x-st3250a 91h refused, but word 53 bit 0 set and words 54-56 = words 1/3/6 (%s): served (the owner, brief 4.4 item 6)' % bool(exc),
       exc and S.pv(m, 'HD_PRES') == 1 and read(m, 0, 0, 1)[0] == 0, f'PRES={S.pv(m,"HD_PRES")}')
    bb = bytearray(b)
    bb[110:112] = (w[55] + 1).to_bytes(2, 'little')
    ide = AtaIde(real(bytes(bb), refuse91=True))
    m = boot(ide)
    ck('L2y-st3250a the same with word 55 one off: refused', refused(m, ide), '')

    # ---------------------------------------------------------------- L7 / geometry refusals; L3 power-up DH 00h
    ide = AtaIde(synth(980, 17, 17, 'SEVENTEEN HEADS'))
    m = boot(ide)
    t = S.text(m)
    ck('L7 IDENTIFY with 17 heads: refused with "CHS geometry out of range", no 91h, no data command', S.pv(m, 'HD_PRES') == 0 and 'CHS geometry out of range: SEVENTEEN HEADS' in t and
       not [e for e in ide.log if e[0] == 'ata-cmd' and e[2] != 0xEC], t[:200])
    ide = AtaIde(synth(9000, 16, 63, 'TOO MANY CYLINDERS'))
    m = boot(ide)
    ck('G2 9000 cylinders (still above 1024 after three halvings): refused, nothing but IDENTIFY sent', S.pv(m, 'HD_PRES') == 0 and 'CHS geometry out of range' in S.text(m) and
       not [e for e in ide.log if e[0] == 'ata-cmd' and e[2] != 0xEC], '')
    ide = AtaIde(real(fixtures()['wdac280'], power_dh=0x00))
    m = boot(ide)
    ck('L3 a power-up task file with DH 00h: the unit is still found, set up and read (each command selects first)', S.pv(m, 'HD_PRES') == 1 and read(m, 0, 0, 1)[0] == 0, '')
    # Setup: the master served in CHS mode says so; its C/H/S row shows the logical geometry
    w = words(fixtures()['wdac280'])
    m = boot(AtaIde(real(fixtures()['wdac280'])))
    scr = S.setup_screen(m)
    r9, r10 = S.row(scr, S.HD[1]), S.row(scr, S.HD[2])
    ck('G3 Setup with a CHS master: row 0.9 shows %d/%d/%d, row 0.10 (access mode) says CHS' % logical(w[1], w[3], w[6]),
       '%d/%d/%d' % logical(w[1], w[3], w[6]) in r9 and 'CHS' in r10 and 'LBA28' not in r10, f'{r9!r} {r10!r}')
    return res


def run_slow(root, defs=()):
    """the timeout recovery (one full run-time wait bound under the model)"""
    res = {}
    img, syms = build_at(root, defs)
    blob = fixtures()['wdac280']
    w = words(blob)
    dev = real(blob)
    ide = AtaIde(dev)
    m = S.bootm(img, syms, ide)
    n0 = len([e for e in ide.log if e[0] == 'ata-cmd' and e[2] == 0x91])
    dev.stuck_busy = dev.hang_till_srst = True
    r = m.int(0x13, ax=0x0201, bx=0, cx=1, dx=0x80, es=0x2000, max_insn=400_000_000)
    n1 = len([e for e in ide.log if e[0] == 'ata-cmd' and e[2] == 0x91])
    a2 = m.int(0x13, ax=0x0201, bx=0, cx=2, dx=0x80, es=0x2000, max_insn=6_000_000)['ax'] >> 8
    res['R3t timeout recovery: a read that times out answers 80h, the channel is reset and 91h is sent again; the next read succeeds'] = (
        r['ax'] >> 8 == 0x80 and n1 - n0 == 1 and a2 == 0 and m.mem(0x20000, 4) == (1).to_bytes(4, 'little'), f'ah={r["ax"]>>8:02X} 91h+={n1-n0} a2={a2:02X}')
    return res


REDS = (
    ('-DM14_NO_A15', ('R1', 'R2', 'R3', 'R5', 'R8', 'R9', 'R6', 'A1', 'L1', 'L2', 'L2x', 'L4', 'L7', 'G3')),
    ('-DBUG_A15_REFUSE', ('R1', 'R9')),            # every unit without LBA refused (the M13 rule) inside the A15 code
    ('-DBUG_A15_BIT6', ('R4',)),                   # bit 6 on every select (the M13 constant E0h)
    ('-DBUG_A15_NOBIT6', ('R4-LBA',)),             # bit 6 never set: the LBA disk loses LBA addressing
    ('-DBUG_A15_NO91', ('R3', 'L1', 'L2')),        # no 91h at POST
    ('-DBUG_A15_NO91RESET', ('R3', 'L1')),         # no 91h after a reset
    ('-DBUG_A15_NOEXC', ('L2x',)),                 # the owner's exception left out
    ('-DBUG_A15_DHMASK', ('R7',)),                 # DH masked to 4 bits, not refused
    ('-DBUG_A15_ALKEEP', ('A1',)),                 # AL kept on error
    ('-DBUG_A15_NODRAIN', ('L4',)),                # the offered block is not drained
)


def caught(rr, names):
    miss = []
    for n in names:
        if not any((k == n or k.startswith(n + '-') or k.startswith(n + ' ')) and not v[0] for k, v in rr.items()):
            miss.append(n)
    return miss


def main():
    if '--root' in sys.argv:
        root = pathlib.Path(sys.argv[sys.argv.index('--root') + 1]).resolve()
        res = run_all(root)
        res.update(run_slow(root))
        fails = [k for k, v in res.items() if not v[0]]
        for k, (ok, msg) in res.items():
            print('PASS' if ok else 'FAIL', '[%s]' % root.name, k, '|', msg)
        print('SUMMARY (other tree) %d PASS %d FAIL' % (len(res) - len(fails), len(fails)), '| failing:', ','.join(k.split(' ')[0] for k in fails))
        sys.exit(0)
    good = run_all(ROOT)
    good.update(run_slow(ROOT))
    fails = [k for k, v in good.items() if not v[0]]
    for k, (ok, msg) in good.items():
        print('PASS' if ok else 'FAIL', '[good]', k, '|', msg)
    allred = True
    for d, names in REDS:
        rr = run_all(ROOT, (d,))
        if d in ('-DM14_NO_A15', '-DBUG_A15_NO91RESET'):
            rr.update(run_slow(ROOT, (d,)))
        miss = caught(rr, names)
        nf = sum(1 for v in rr.values() if not v[0])
        print('PASS RED' if not miss else 'FAIL RED', d, ('caught ' + ','.join(names)) if not miss else 'NOT CAUGHT ' + ','.join(miss), '| %d PASS %d FAIL' % (len(rr) - nf, nf),
              '| failing:', ','.join(k.split(' ')[0] for k, v in rr.items() if not v[0]))
        allred = allred and not miss
    print('SUMMARY', 'ok' if not fails and allred else 'FAILED', '%d PASS %d FAIL all_red_caught=%s' % (len(good) - len(fails), len(fails), allred))
    sys.exit(0 if not fails and allred else 1)


if __name__ == '__main__':
    main()
