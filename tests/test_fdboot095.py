# SPDX-License-Identifier: MIT
"""Version 0.95: start from drive B:, disks set up under another BIOS, the Setup password (switches M19_NO_BBOOT, M19_NO_PARTGEO, M19_NO_SETUPPW, M19_NO_GEOPACK).
Unicorn with models of the hardware (evidence U: not 86Box, not iron).
    python tests/test_fdboot095.py [B] [G] [P] [K] [--no-reds]    no letter = every section

B, start from B: (two drives and their controller: the model of tests/test_abswap.py; "first" / "second" = the drive on select line 0 / 1; pb686 and ibm5170)
  B1  the boot menu's choice B: starts the second drive's disk with DL = 0 and SP = 7C00h; then DL = 0 reads the second drive and DL = 1 the first, AH=08h gives
      their types the same way round, INT 1Eh is the table of the new A:, and CMOS is as it was
  B2  the next INT 19h, and a warm restart, have the drives as they were
  B3  B: without a disk, or with one that does not start: the normal order follows (A: = the first drive), and the motor that was started is switched off
  B4  boot order 3, "B: then C:": B: starts as in B1, at every INT 19h; when B: does not start, C: is read and A: is not
  B5  only B: fitted: it starts as A:.  B6  with "Swap floppy drives" On the menu's B: is the first drive
  B7  the orders 0, 1, 2 read the same drives in the same order as -DM19_NO_BBOOT, whatever A: and C: answer
REDs: -DM19_NO_BBOOT; -DBUG_BBOOT_STAY (the exchange survives into the next INT 19h)

G, the geometry a disk was partitioned with: whole POSTs on pb686 with modelled ATA disks (tests/ata_model.py). "As without it" = AH=08h/15h and the INT 41h/46h
   tables are those of -DM19_NO_PARTGEO. Every row also asks that no write command reached a disk and that its bytes are as they were.
  G1  disks partitioned and formatted with other heads and sectors get them: AH=08h, INT 41h, the reads of the boot sector and of a sector far in; the total of
      AH=15h is the disk's; the Standard page says "as partitioned"
  G2  a disk partitioned with Atlas's own numbers, and one with no partition, no 55AAh, no FAT, 256 heads, an end in cylinder 0, an end cut off at cylinder 1023,
      an end that is not its LBA, two entries that disagree, a boot sector that names another geometry or another start, a sector that cannot be read: as without it
  G3  CMOS 3Bh bit 7 (Setup: Off): as without it.  G4  a second disk (the slave) is looked at by itself.  G5  a disk without LBA is not looked at
  G6  the claim "no other pair fits", by trying all 255 x 63 pairs on random partitions; an end in cylinder 0 is the one that fits more than one
  G7  m3a_translate as a loop gives what the written-out one gave (-DM19_NO_GEOPACK), for sizes around every step and random ones
REDs: -DM19_NO_PARTGEO; -DBUG_PGEO_CYL0; -DBUG_PGEO_NOLBA

P, the Setup password (setup_main with keys, as tests/test_setup.py; whole POSTs for P6-P8)
  P1  set on the Exit page and saved: only 39h bits 7-2 and 3Ah bits 5-1 change (and the sums, and the signature 38h, which a test build writes as A3h), the typed text is nowhere in CMOS, the row says On
  P2  Setup then asks before it shows anything: a wrong one is asked again, the right one opens it (capitals and Backspace too), Esc leaves; nothing is written
  P3  an empty one, and "Restore all defaults", take it off.  P4  Esc at the question for a new one changes nothing
  P5  the number: never 0 for a typed password, always within its bits, and about one wrong password in 2,000 fits
  P6  a bad checksum, a lost clock, and the way the user guide gives (38h set to 0) leave no password (pb686, 86box-neat, ibm5170)
  P7  ibm5170 keeps settings when only the clock was lost: the boot order stays, the password goes
  P9  a wrong or empty one is answered with "Wrong password." where the stars were; the next key takes that away and is the first of the new try
  P8  with a password set, POST prints what it prints without one (memory test, boot order, waits)
REDs: -DM19_NO_SETUPPW; -DBUG_PW_ANY; -DBUG_PW_LPKEEP; -DBUG_PW_MUTE

K, the space made for these (M19_NO_V095PACK)
  K1  the monitor's help and crc32 print the same bytes with and without it (crc32: the value of each image is checked by tests/test_m12_crc.py)
  N1  the conditions of src/core/rom.asm and V095_NEEDS of tools/uxpbranch.py are the same"""
import sys, os, re, pathlib, collections, itertools
ROOT = pathlib.Path(__file__).resolve().parent.parent
os.chdir(ROOT); sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'tools')]
from harness import *
from priv import PH, P
SECT = [a for a in sys.argv[1:] if a in ('B', 'G', 'P', 'K')] or ['B', 'G', 'P', 'K']
REDS = '--no-reds' not in sys.argv
tally = collections.Counter()


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:420], flush=True)


def red(name, r, fail, hold=()):
    ok = all(not r[k][0] for k in fail) and all(r[k][0] for k in hold)
    tally['RED-CAUGHT' if ok else 'RED-MISSED'] += 1
    print('PASS RED' if ok else 'FAIL RED', name, ': fail', ' '.join(fail), '; hold', ' '.join(hold), '|',
          '; '.join(f'{k} {"holds" if r[k][0] else "fails"}: {str(r[k][1])[:150]}' for k in tuple(fail) + (() if ok else tuple(hold))), flush=True)


_im = {}
def image(board, defs=()):
    if (board, defs) not in _im: _im[board, defs] = build(defs, board=board)
    return _im[board, defs]


# ---- B: the model and helpers of tests/test_abswap.py, up to its own runs
def abswap_model():
    ns = dict(__file__=str(ROOT / 'tests/test_abswap.py'), __name__='abswap_model')
    argv, sys.argv = sys.argv, sys.argv[:1]
    exec(compile((ROOT / 'tests/test_abswap.py').read_text(encoding='utf-8').split("\nfor board in ('pb686', 'ibm5170')")[0], 'test_abswap.py[model]', 'exec'), ns)
    sys.argv = argv
    return ns


def suite_b(board, defs=()):
    im = image(board, defs); img, syms = im; res = {}
    fixed = 'priv_loc' not in syms
    def field(m, name): return PH(name) if fixed else (int.from_bytes(m.mem(0x413, 2), 'little') << 10) + P[name]

    def start(m, sel=0):
        """INT 19h as POST (sel = the menu's choice) or a program (sel = None) runs it -> what happened"""
        uc = m.uc
        uc.mem_write(0x7C00, bytes(512))
        if sel is not None: uc.mem_write(field(m, 'BOOT_SEL'), bytes([sel]))
        tl, h18 = [], []
        def log(u, a, s, d): tl.append((u.reg_read(UC_X86_REG_AX) >> 8, u.reg_read(UC_X86_REG_DX) & 255))
        def e18(u, a, s, d): h18.append(1); u.emu_stop()
        hs = [uc.hook_add(UC_HOOK_CODE, log, None, 0xF0000 + syms['int13'], 0xF0000 + syms['int13']),
              uc.hook_add(UC_HOOK_CODE, e18, None, 0xF0000 + syms['int18'], 0xF0000 + syms['int18'])]
        for r in (UC_X86_REG_CS,): uc.reg_write(r, 0xF000)
        m.clear(); uc.emu_start(0xF0000 + syms['int19'], 0x7C00, 0, 200_000_000)
        for x in hs: uc.hook_del(x)
        at = (uc.reg_read(UC_X86_REG_CS) << 4) + uc.reg_read(UC_X86_REG_EIP)
        rd = [d for a, d in tl if a == 2]
        return dict(up=at == 0x7C00 and not h18, dl=uc.reg_read(UC_X86_REG_DX) & 255, sp=uc.reg_read(UC_X86_REG_SP), who=m.mem(0x7C00, 1)[0], reads=[d for d, _ in itertools.groupby(rd)])

    def sees(m):
        """whose disk each drive number reads, the types, INT 1Eh's row"""
        d = [A['settled_read'](m, n) for n in (0, 1)]
        t = [m.int(0x13, ax=0x0800, dx=n)['bx'] & 255 for n in (0, 1)]
        return [x[1][0] if x[0] == 0 else None for x in d], t, (int.from_bytes(m.mem(0x78, 2), 'little') - syms['fd_dpt']) // 11

    post, cmos, drive, again = (A[k] for k in ('post', 'cmos', 'drive', 'again'))
    ok_b = lambda r: r['up'] and r['dl'] == 0 and r['sp'] == 0x7C00 and r['who'] == 0xA2
    c = cmos(0x42, False, boot=1); m = post(im, c, 'int19'); was = bytes(m.cmos[0x10:0x40])
    r = start(m, 2); s = sees(m)
    res['B1'] = (ok_b(r) and s == ([0xA2, 0xA1], [2, 4], 2) and bytes(m.cmos[0x10:0x40]) == was, f'{r}; (whose disk, types, INT 1Eh row) {s}; CMOS as it was {bytes(m.cmos[0x10:0x40]) == was}')
    r2 = start(m, None); s2 = sees(m)
    start(m, 2); m.uc.mem_write(0x472, b'\x34\x12'); again(m, 'int19'); r3 = start(m, 0); s3 = sees(m)
    straight = ([0xA1, 0xA2], [4, 2], 4)
    res['B2'] = (r2['up'] and r2['who'] == 0xA1 and s2 == straight and r3['who'] == 0xA1 and s3 == straight, f'INT 19h again {r2} {s2}; warm restart {r3} {s3}')
    out = []
    for kind in ('no disk', 'no 55AA'):
        m = post(im, cmos(0x42, False, boot=1), 'int19')
        if kind == 'no disk': m.drives[1].disk = False
        else: m.drives[1].trk[(0, 0)][1] = bytes(512)
        seen = {}
        def at_a(u, a, sz, d):                                # at the first read of the normal order: is the second drive's motor on its way off?
            if u.reg_read(UC_X86_REG_DX) & 255 == 0 and m.mem(field(m, 'BOOT_SEL'), 1)[0] == 0: seen.setdefault('t', m.mem(0x440, 1)[0])
        h = m.uc.hook_add(UC_HOOK_CODE, at_a, None, 0xF0000 + syms['int13'], 0xF0000 + syms['int13'])
        r = start(m, 2); m.uc.hook_del(h); s = sees(m)
        if kind == 'no disk': s = (s[0][:1] + [0xA2], *s[1:])
        out.append((kind, r['who'] == 0xA1 and r['dl'] == 0 and s[0][0] == 0xA1 and s[1:] == straight[1:] and seen.get('t') == 1, r, s, seen))
    res['B3'] = (all(x[1] for x in out), out)
    m = post(im, cmos(0x42, False, boot=3), 'int19'); r = [start(m, 0), start(m, None)]
    m = post(im, cmos(0x42, False, boot=3), 'int19'); m.drives[1].disk = False; x = start(m, 0)
    res['B4'] = (all(ok_b(y) for y in r) and not x['up'] and x['reads'] == [0, 0x80], f'{r}; B: empty {x}')
    m = post(im, cmos(0x04, False, boot=1), 'int19', drives=[drive(4, 0xA1), drive(4, 0xA2)]); r = start(m, 2); d = A['settled_read'](m, 0)
    res['B5'] = (ok_b(r) and d[0] == 0 and d[1][0] == 0xA2, f'{r}, DL = 0 reads {d[1][0]:02X}')
    m = post(im, cmos(0x42, True, boot=1), 'int19'); r = start(m, 2); s = sees(m)
    res['B6'] = (r['up'] and r['who'] == 0xA1 and r['dl'] == 0 and s == straight, f'{r} {s}')
    return res


def orders(board, defs):
    """INT 19h with INT 13h replaced: every read logged and answered from a script"""
    img, syms = image(board, defs); out = {}
    m = A['post']((img, syms), A['cmos'](0x42, False), 'int19'); uc = m.uc
    uc.mem_write(0x4F0, b'\xCF'); st = {}
    def i13(u, a, s, d):
        ax, dl = u.reg_read(UC_X86_REG_AX), u.reg_read(UC_X86_REG_DX) & 255
        fp = u.reg_read(UC_X86_REG_SS) * 16 + u.reg_read(UC_X86_REG_SP) + 4; f = int.from_bytes(u.mem_read(fp, 2), 'little') & ~1
        if ax >> 8 == 2:
            st['tl'].append(dl); how = st['how'][dl]
            u.mem_write(0x7C00, bytes(510) + (b'\x55\xAA' if how == 'ok' else b'\0\0') if how in ('ok', 'blank') else b'')
            if how in ('80', '04'): f |= 1; ax = int(how, 16) << 8
        else: st['tl'].append(-1)
        u.reg_write(UC_X86_REG_AX, ax if f & 1 else ax & 255); u.mem_write(fp, f.to_bytes(2, 'little'))
    uc.hook_add(UC_HOOK_CODE, i13, None, 0x4F0, 0x4F0)
    uc.hook_add(UC_HOOK_CODE, lambda u, a, s, d: u.emu_stop(), None, 0xF0000 + syms['int18'], 0xF0000 + syms['int18'])
    for order, a, c in itertools.product((0, 1, 2), ('ok', 'blank', '80', '04'), ('ok', 'blank', '80')):
        m.cmos[0x39] = order; st.update(tl=[], how={0: a, 0x80: c}); uc.mem_write(0x4C, (0x4F0).to_bytes(4, 'little')); uc.mem_write(0x7C00, bytes(512))
        uc.reg_write(UC_X86_REG_CS, 0xF000); uc.emu_start(0xF0000 + syms['int19'], 0x7C00, 0, 3_000_000)
        at = (uc.reg_read(UC_X86_REG_CS) << 4) + uc.reg_read(UC_X86_REG_EIP)
        out[order, a, c] = (tuple(st['tl']), at == 0x7C00, uc.reg_read(UC_X86_REG_DX) & 255 if at == 0x7C00 else None, uc.reg_read(UC_X86_REG_SP) if at == 0x7C00 else None)
    return out


if 'B' in SECT:
    A = abswap_model()
    for board in ('pb686', 'ibm5170'):
        for k, v in suite_b(board).items(): check(f'{k} [{board}]', *v)
    new, old = orders('pb686', ()), orders('pb686', ('-DM19_NO_BBOOT',))
    diff = [(k, new[k], old[k]) for k in new if new[k] != old[k]]
    check('B7 the orders 0, 1, 2 read and start the same drives as before', len(new) == 36 and not diff and len(set(new.values())) > 8, f'{len(new)} cases, {len(set(new.values()))} different outcomes, differences {diff[:2]}')
    if REDS:
        red('-DM19_NO_BBOOT', suite_b('pb686', ('-DM19_NO_BBOOT',)), ('B1', 'B4', 'B5', 'B6'))
        red('-DBUG_BBOOT_STAY', suite_b('pb686', ('-DBUG_BBOOT_STAY',)), ('B2',), ('B1', 'B5'))


# ---- G: modelled ATA disks
def disk(H, S, C=None, n=None, own=(1000, 15, 34), start=None, bpb=None, hidden=None, sig=True, bootsig=True, ends=None, typ=6, extra=None, **kw):
    """an LBA disk whose own geometry is `own`, partitioned with H heads and S sectors: one partition from cylinder 0 head 1 to the end of cylinder C - 1"""
    from ata_model import AtaDev
    n = n or own[0] * own[1] * own[2]; C = C or min(n // (H * S), 1024); start = S if start is None else start
    d = AtaDev(n, chs=own, sparse=True, **kw)
    def chs(lba):
        c, h, s = lba // (H * S), lba // S % H, lba % S + 1
        return bytes([h & 255, s | (min(c, 1023) >> 2 & 0xC0), min(c, 1023) & 255])
    def ent(a, size, t, e=None): return bytes([0x80]) + chs(a) + bytes([t]) + (e or chs(a + size - 1)) + a.to_bytes(4, 'little') + size.to_bytes(4, 'little')
    size = C * H * S - start
    mbr = bytearray(b'MBR.' + bytes(442)) + ent(start, size, typ, ends) + bytes(48) + (b'\x55\xAA' if sig else b'\0\0')
    if extra: mbr[446 + 16 * extra[0]:462 + 16 * extra[0]] = extra[1]
    b = bytearray(b'BOOT' + bytes(506)) + (b'\x55\xAA' if bootsig else b'\0\0')
    bh, bs = bpb or (H, S)
    b[0x18:0x1A], b[0x1A:0x1C], b[0x1C:0x20] = bs.to_bytes(2, 'little'), bh.to_bytes(2, 'little'), (start if hidden is None else hidden).to_bytes(4, 'little')
    if typ: d.media[0:512] = bytes(mbr)
    d.media[start * 512:start * 512 + 512] = bytes(b)
    d.before = dict(d.media.w); d.geo = (C, H, S)
    return d


def post_disks(board, defs, disks, b3b=0):
    """a whole POST with these disks -> the machine and what INT 13h and the tables say of each"""
    from ata_model import AtaIde
    img, syms = image(board, defs); c = cmos_default(); c[0x3D] = 0; c[0x3B] |= b3b; fix_sums(c)
    m = Machine(img, syms, c, ram_kb=640); m.ide = AtaIde(*disks); m.add_card(0x3D4)
    at = 0xF0000 + syms['post_setup_hook']; cs, ip = m.boot(at, max_insn=60_000_000)
    if (cs << 4) + ip != at: raise RuntimeError(f'{board} {defs}: POST did not reach Setup\'s hook ({cs:04X}:{ip:04X})')
    out = []
    for n in range(sum(d is not None for d in disks)):
        a, b = m.int(0x13, ax=0x0800, dx=0x80 + n), m.int(0x13, ax=0x1500, dx=0x80 + n)
        v = int.from_bytes(m.mem((0x41, 0x46)[n] * 4, 2), 'little') + 16 * int.from_bytes(m.mem((0x41, 0x46)[n] * 4 + 2, 2), 'little')
        out.append(((a['cx'] >> 8 | a['cx'] << 2 & 0x300) + 1, (a['dx'] >> 8) + 1, a['cx'] & 63, b['cx'] << 16 | b['dx'], m.mem(v, 16).hex()))
    return m, out


def rdchs(m, n, c, h, s):
    r = m.int(0x13, max_insn=8_000_000, ax=0x0201, bx=0, cx=(c & 255) << 8 | c >> 2 & 0xC0 | s, dx=h << 8 | 0x80 + n, es=0x2000)
    return None if r['fl'] & 1 else m.mem(0x20000, 512)


def untouched(ds): return all(d.media.w == d.before for d in ds)
def nowrites(m): return not [x for x in m.ide.data_cmds if x[1] == 0x30]


def suite_g(board, defs=(), off=('-DM19_NO_PARTGEO',)):
    res = {}; big = (16383, 16, 63)
    cases = {'32/63 of 1000/15/34': dict(H=32, S=63), '64/32': dict(H=64, S=32), '16/63 of 984/10/34': dict(H=16, S=63, own=(984, 10, 34)), '128/63 of a 2 GB disk': dict(H=128, S=63, n=4_194_304, own=big, C=500),
             '255/63 of a 2 GB disk': dict(H=255, S=63, n=4_194_304, own=big), '15/63, three entries used': dict(H=15, S=63)}
    out = []
    for name, kw in cases.items():
        d = disk(**kw); C, H, S = d.geo
        if 'three' in name:                                    # a second and a fourth entry that say the same
            half = C // 2; d = disk(**kw, C=half); a = half * H * S; w = 0
            for i, cy in ((1, 100), (3, 30)):
                q = a + w; w += cy * H * S; e = q + cy * H * S - 1
                f = lambda l: bytes([l // S % H, l % S + 1 | (l // (H * S) >> 2 & 0xC0), l // (H * S) & 255])
                mb = bytearray(d.media[0:512]); mb[446 + 16 * i:462 + 16 * i] = b'\0' + f(q) + b'\5' + f(e) + q.to_bytes(4, 'little') + (cy * H * S).to_bytes(4, 'little'); d.media[0:512] = bytes(mb)
            d.before = dict(d.media.w); C = half
        m, o = post_disks(board, defs, (d, None)); g = o[0]; full = min(d.sectors // (H * S), 1024)
        far = (C - 1) * H * S + (H - 1) * S + S - 1
        fdpt = bytes.fromhex(g[4]); t = (fdpt[0] | fdpt[1] << 8, fdpt[2], fdpt[14])
        ok = g[1:4] == (H, S, d.sectors) and full - 1 <= g[0] <= full and rdchs(m, 0, 0, 1, 1) == bytes(d.media[S * 512:S * 512 + 512]) and rdchs(m, 0, C - 1, H - 1, S) == bytes(d.media[far * 512:far * 512 + 512]) \
            and t[1:] == (H & 255, S) and untouched((d,)) and nowrites(m)
        out.append((name, ok, g[:4], 'INT 41h', t))
        if name == '64/32':
            m.mem_text = setup_text(m)
            out.append(('Standard page', any('as partitioned' in x for x in m.mem_text), [x.strip() for x in m.mem_text if 'LBA28' in x]))
    res['G1'] = (all(x[1] for x in out), [x for x in out if not x[1]] or out[:3])

    H, S = 32, 63
    def other(h, s, **kw):                                     # a second entry with its own idea of the geometry
        a = 200 * H * S; size = 20 * h * s; l = a + size - 1
        return dict(extra=(1, b'\0' + bytes([a // s % h, a % s + 1, a // (h * s) & 255]) + b'\5' + bytes([l // s % h, l % s + 1 | (l // (h * s) >> 2 & 0xC0), l // (h * s) & 255]) + a.to_bytes(4, 'little') + size.to_bytes(4, 'little')), C=200)
    keep = {'Atlas\'s own numbers': dict(H=15, S=34), 'no partition': dict(H=H, S=S, typ=0), 'no 55AAh': dict(H=H, S=S, sig=False), 'no 55AAh in the boot sector': dict(H=H, S=S, bootsig=False),
            'not FAT (zeros)': dict(H=H, S=S, bpb=(0, 0), hidden=0), '256 heads': dict(H=256, S=63, n=4_194_304, own=big), 'an end in cylinder 0': dict(H=64, S=32, C=1),
            'an end cut off at 1023': dict(H=16, S=63, n=4_194_304, own=big, C=2000), 'an end that is not its LBA': dict(H=H, S=S, ends=bytes([31, 63, 100])),
            'entries that disagree': dict(H=H, S=S, **other(16, 63)), 'boot sector: other heads': dict(H=H, S=S, bpb=(16, 63)), 'boot sector: other sectors': dict(H=H, S=S, bpb=(32, 32)),
            'boot sector: another start': dict(H=H, S=S, hidden=0), 'sector 0 unreadable': dict(H=H, S=S, bad=(0,)), 'boot sector unreadable': dict(H=H, S=S, bad=(63,))}
    out = []
    for name, kw in keep.items():
        d, d0 = disk(**kw), disk(**kw); m, o = post_disks(board, defs, (d, None)); _, o0 = post_disks(board, off, (d0, None))
        out.append((name, o == o0 and untouched((d,)) and nowrites(m) and m.mem(PH('PH_SPT'), 1) == b'\0', o[0][:4], o0[0][:4]))
    res['G2'] = (all(x[1] for x in out), [x for x in out if not x[1]] or f'{len(out)} disks')
    d, d0 = disk(H, S), disk(H, S); m, o = post_disks(board, defs, (d, None), 0x80); _, o0 = post_disks(board, off, (d0, None))
    n0 = [x for x in m.ide.data_cmds if x[2] == 0]
    res['G3'] = (o == o0 and not n0 and o[0][1:3] != (H, S), f'{o[0][:4]}, without it {o0[0][:4]}, reads of sector 0: {len(n0)}')
    a, b = disk(15, 34), disk(64, 32); m, o = post_disks(board, defs, (a, b))
    res['G4'] = (o[0][1:3] == (15, 34) and o[1][1:3] == (64, 32) and m.mem(PH('PH_SPT'), 2) == b'\0\1' and rdchs(m, 1, 0, 1, 1) == bytes(b.media[32 * 512:33 * 512]) and rdchs(m, 0, 0, 1, 1) == bytes(a.media[34 * 512:35 * 512]) and untouched((a, b)), [x[:4] for x in o])
    d = disk(H, S, lba=False); m, o = post_disks(board, defs, (d, None))
    res['G5'] = (o[0][:3] == (1000, 15, 34) and m.mem(PH('PH_SPT'), 1) == b'\x22' and not [x for x in m.ide.data_cmds if x[2] == 0], o[0][:4])
    return res


def setup_text(m):
    """Setup opened on a machine after POST: its first page, as text"""
    from screen import Screen, setup_any
    m.uc.mem_write(0x449, b'\3'); m.uc.mem_write(0x41A, bytes([0x1E, 0, 0x1E, 0]))
    m.call('setup_main', max_insn=8_000_000)
    return Screen.read(m).rows_text(setup_any())


def pairs(end, a, size):
    """every (heads, sectors) an MBR entry's end fits"""
    h, s, c = end; l = a + size - 1
    return [(H, S) for S in range(max(s, 1), 64) for H in range(h + 1, 256) if (c * H + h) * S + s - 1 == l]


if 'G' in SECT:
    import random
    for k, v in suite_g('pb686').items(): check(f'{k} [pb686]', *v)
    rnd = random.Random(286); bad = []; zero = 0
    for i in range(300):
        H, S = rnd.randint(1, 255), rnd.randint(1, 63); a = rnd.randint(0, 3 * S); c = rnd.randint(1, 1023); got = pairs((H - 1, S, c), a, (c + 1) * H * S - a)
        if got != [(H, S)]: bad.append((H, S, c, got))
        zero += len(pairs((H - 1, S, 0), 0, H * S)) > 1
    check('G6 an entry that ends past cylinder 0 fits one pair of heads and sectors', not bad and zero > 100, f'300 random entries, more than one pair: {bad[:3]}; with the end in cylinder 0: {zero} of 300 fit more')
    def tr(defs, ns):
        img, syms = image('pb686', defs); m = Machine(img, syms, cmos_default(), ram_kb=640); out = []
        for n in ns:
            m.uc.reg_write(UC_X86_REG_SI, n >> 16); m.uc.reg_write(UC_X86_REG_DI, n & 0xFFFF); m.call('m3a_translate')
            out.append(tuple(m.uc.reg_read(r) & 0xFFFF for r in (UC_X86_REG_BX, UC_X86_REG_CX, UC_X86_REG_SI, UC_X86_REG_DI)) + (m.uc.reg_read(UC_X86_REG_EFLAGS) & 1,))
        return out
    ns = sorted({max(0, 1024 * 63 * h * k // 4 + e) for h in (1, 2, 4, 8, 16, 32, 64, 128, 255, 256) for k in (1, 2, 3, 4, 5) for e in (-1, 0, 1, 62, 63, 64)} | {0, 1, 62, 63, 64, 0xFFFFF, 0xFFFFFFF} | {random.Random(9).randrange(1 << 28) >> i % 14 for i in range(300)})
    x, y = tr((), ns), tr(('-DM19_NO_GEOPACK', '-DM19_NO_PARTGEO'), ns)
    dif = [(n, p, q) for n, p, q in zip(ns, x, y) if p != q]
    check('G7 m3a_translate: the loop and the written-out steps agree', not dif and len(set(x)) > 50, f'{len(ns)} sizes, {len(set(x))} different results, differences {dif[:2]}')
    if REDS:
        red('-DM19_NO_PARTGEO', suite_g('pb686', ('-DM19_NO_PARTGEO',)), ('G1', 'G4'), ('G2', 'G3', 'G5'))
        red('-DBUG_PGEO_CYL0', suite_g('pb686', ('-DBUG_PGEO_CYL0',)), ('G2',), ('G1',))
        red('-DBUG_PGEO_NOLBA', suite_g('pb686', ('-DBUG_PGEO_NOLBA',)), ('G2',), ('G1',))


# ---- P: the password
UP, DN, TAB, ENT, ESC, F10, BS, LF = 0x4800, 0x5000, 0x0F09, 0x1C0D, 0x011B, 0x4400, 0x0E08, 0x4B00
SAVE = [F10, UP, UP, ENT]
typed = lambda s: [0x1E00 | ord(c) for c in s]
PWM = 0x3EFC
word = lambda c: c[0x39] | c[0x3A] << 8


def suite_p(board, defs=()):
    import test_setup as T
    from setupnav import SetupNav
    from screen import Screen, setup_any
    img, syms = image(board, defs); res = {}
    nav = SetupNav(board); to = nav.keys('Setup password') + [ENT]
    def go(c, keys):
        m, out = T.run(img, syms, c, keys); s = Screen.read(m).rows_text(setup_any())
        return m, out, s
    base = cmos_default(); base[0x39] = 3; base[0x3A] = 0xC1; base[0x3B] = 0x85; fix_sums(base)
    c = bytearray(base); m, out, _ = go(c, to + typed('Atlas 286') + [ENT] + SAVE); diff = {i for i in range(128) if c[i] != base[i]}
    m1, o1, s1 = go(bytearray(base), to + typed('Atlas 286') + [ENT]); _, _, s0 = go(bytearray(base), to[:-1])
    row = nav.row('Setup password')
    keepb = word(c) & ~PWM == word(base) & ~PWM
    res['P1'] = (out == 'save-reset' and word(c) & PWM != 0 and keepb and sums_ok(c) and diff <= {0x38, 0x39, 0x3A, 0x3E, 0x3F} | T.RTC_REGS and c[0x38] in (0xA2, 0xA3) and b'tlas' not in bytes(c) and s0[row][nav.VCOL:].split() == ['Off'] and s1[row][nav.VCOL:].split() == ['On'],
                 f'{out}, 3Ah:39h {word(base):04X} -> {word(c):04X}, changed {sorted(map(hex, diff))}, row {s0[row].strip()!r} -> {s1[row].strip()!r}')
    def ask(keys):
        k = bytearray(c); m, out, s = go(k, keys); t = '\n'.join(s)
        return ('setup' if 'Standard' in t else 'asks' if 'Setup password' in t else 'neither'), out, not m.cmos_writes and k == c, t
    a = {n: ask(k) for n, k in dict(none=[], wrong=typed('atlas 287') + [ENT], right=typed('Atlas 286') + [ENT], caps=typed('ATLAS 28') + typed('7') + [BS] + typed('6') + [ENT], second=typed('x') + [ENT] + typed('Atlas 286') + [ENT],
                                    empty=[ENT], esc=[ESC], stars=typed('abc'), again=typed('0123456789') + [ENT] + typed('abc')).items()}
    want = dict(none='asks', wrong='asks', right='setup', caps='setup', second='setup', empty='asks', stars='asks', again='asks')
    bad = [n for n, w in want.items() if a[n][0] != w or a[n][1] != 'waiting-for-key']
    res['P2'] = (not bad and a['esc'][1] == 'return' and all(x[2] for x in a.values()) and '***_' in a['stars'][3] and 'abc' not in a['stars'][3], f'wrong: {[(n, a[n][:3]) for n in bad]}; Esc: {a["esc"][1]}')
    said = {n: 'Wrong password.' in a[n][3] for n in a}
    line = {n: a[n][3].split('\n')[12] for n in ('wrong', 'empty', 'again')}
    res['P9'] = ({n for n in said if said[n]} == {'wrong', 'empty'} and not any(x in line[n] for x in '*_' for n in ('wrong', 'empty')) and '***_' in line['again'] and '****' not in line['again'], f'{said}, {[x.strip() for x in line.values()]}')
    e = bytearray(c); _, o1, _ = go(e, typed('Atlas 286') + [ENT] + to + [ENT] + SAVE)
    d = bytearray(c); _, o2, _ = go(d, typed('Atlas 286') + [ENT] + nav.keys('Restore all defaults') + [ENT, 0x1579] + SAVE)
    res['P3'] = (o1 == o2 == 'save-reset' and word(e) == word(base) and not word(d) & PWM and sums_ok(e) and sums_ok(d), f'empty {o1} {word(e):04X}, defaults {o2} {word(d):04X}')
    f = bytearray(base); m, o, s = go(f, to + typed('abc') + [ESC]); t = '\n'.join(s)
    res['P4'] = (o == 'waiting-for-key' and s[row][nav.VCOL:].split() == ['Off'] and 'not saved' not in t.lower() and f == base, f'{o}, {s[row].strip()!r}')
    return res


def number(s):
    """pw_type's number, written down here a second time"""
    b = 0
    for ch in reversed(s): b = (b + (ord(ch) | 0x20)) * 0x6D35 & 0xFFFF
    return b & PWM or (4 if s else 0)


def bootpw(board, defs, w, how='good', order=1):
    """a whole POST with the password bits w in CMOS -> CMOS, POST's text"""
    img, syms = image(board, defs); c = cmos_default(); c[0x39] = order; c[0x3D] = 1
    v = word(c) | w; c[0x39], c[0x3A] = v & 255, v >> 8; fix_sums(c)
    if how == 'clear': c[0x38] = 0
    if how == 'sum': c[0x3F] ^= 0x5A; c[0x2F] ^= 0x5A
    if 'lost' in how: c[0x0D] = 0
    m = Machine(img, syms, c, ram_kb=640); m.add_card(0x3D4); at = 0xF0000 + syms['post_setup_hook']; cs, ip = m.boot(at, max_insn=60_000_000)
    return c, bytes(m.post_com or b'').decode('latin1'), (cs << 4) + ip == at


if 'P' in SECT:
    import random, string
    for k, v in suite_p('pb686').items(): check(f'{k} [pb686]', *v)
    import test_setup as T
    from setupnav import SetupNav
    img, syms = image('pb686'); words = ['a', 'Atlas 286', 'zzzzzzzzzz', '0', 'Swordfish!', '~{}', '1234567890']; got = []
    for s in words:
        c = cmos_default(); T.run(img, syms, c, SetupNav('pb686').keys('Setup password') + [ENT] + typed(s) + [ENT] + SAVE); got.append(word(c) & PWM)
    rnd = random.Random(1); many = {''.join(rnd.choice(string.ascii_lowercase + string.digits) for _ in range(rnd.randint(3, 8))) for _ in range(20000)}
    cnt = collections.Counter(number(s) for s in many); hit = sum(v * v for v in cnt.values()) / len(many) ** 2
    check('P5 the number of a password', got == [number(s) for s in words] and 0 not in cnt and all(not k & ~PWM for k in cnt) and 1 / hit > 1500, f'{[hex(x) for x in got]}; {len(many)} random passwords give {len(cnt)} numbers, one wrong one in {1 / hit:.0f} fits')
    PW = number('Atlas 286')
    for board in ('pb686', '86box-neat', 'ibm5170'):
        r = {h: bootpw(board, (), PW, h) for h in ('good', 'clear', 'sum', 'sum lost')}
        check(f'P6 [{board}]', all(x[2] for x in r.values()) and word(r['good'][0]) & PWM == PW and all(not word(r[h][0]) & PWM and sums_ok(r[h][0]) for h in ('clear', 'sum', 'sum lost')), {h: '%04X' % word(x[0]) for h, x in r.items()})
        a, b = (bootpw(board, (), w)[1] for w in (0, PW))
        cl = lambda t: re.sub(r'\d\d:\d\d:\d\d', '', t)
        check(f'P8 [{board}]', cl(a) == cl(b) and len(a) > 200, f'{len(a)} characters, first difference {next((a[i-20:i+20], b[i-20:i+20]) for i in range(min(len(a), len(b))) if a[i] != b[i]) if cl(a) != cl(b) else None}')
    lp = lambda defs: (lambda x: (x[2] and x[0][0x39] & 3 == 2 and not word(x[0]) & PWM and sums_ok(x[0]), '39h %02X 3Ah %02X' % (x[0][0x39], x[0][0x3A])))(bootpw('ibm5170', defs, PW, 'lost', order=2))
    check('P7 [ibm5170]', *lp(()))
    if REDS:
        red('-DBUG_PW_LPKEEP', dict(P7=lp(('-DBUG_PW_LPKEEP',))), ('P7',))
        red('-DBUG_PW_ANY', suite_p('pb686', ('-DBUG_PW_ANY',)), ('P2',), ('P1', 'P3', 'P4'))
        img0, syms0 = image('pb686', ('-DM19_NO_SETUPPW',)); c = cmos_default(); c[0x39] |= PW & 255; c[0x3A] |= PW >> 8; fix_sums(c)
        from screen import Screen, setup_any
        m, o = T.run(img0, syms0, c, []); t = '\n'.join(Screen.read(m).rows_text(setup_any()))
        red('-DBUG_PW_MUTE', suite_p('pb686', ('-DBUG_PW_MUTE',)), ('P9',), ('P1', 'P2', 'P3', 'P4'))
        red('-DM19_NO_SETUPPW', dict(P2=('Standard' not in t, 'Setup opens without asking: %s' % ('Standard' in t))), ('P2',))

if 'K' in SECT:
    from test_m12_crc import run_monitor
    r = [run_monitor(*image('pb686', d), b'help\r?\rcrc32\rboot\r')[1] for d in (('-DATLAS_MONITOR',), ('-DATLAS_MONITOR', '-DM19_NO_V095PACK'))]      # 0.96: the monitor is a build option
    r = [re.sub(r'(HDLC\) = )[0-9A-F]{8}|v[0-9][^\r]*', r'\1', x) for x in r]
    check('K1 the monitor prints the same help', r[0] == r[1] and r[0].count('leave the monitor') == 2 and r[0].count('HDLC') == 1, f'{len(r[0])} and {len(r[1])} characters')
    import uxpbranch
    src = (ROOT / 'src/core/rom.asm').read_text(); need = {}
    st = []
    for l in src.splitlines():
        l = l.split(';')[0].split()
        if not l: continue
        if l[0] in ('%ifdef', '%ifndef'): st.append((l[0] == '%ifndef', l[1]))
        elif l[0].startswith('%if'): st.append((False, '?'))
        elif l[0] == '%endif' and st: st.pop()
        elif l[0] == '%define' and l[1] in uxpbranch.V095_NEEDS: need[l[1]] = set(x for neg, x in st if neg).union(*(need[x] for neg, x in st if not neg and x in need))
    check('N1 rom.asm and V095_NEEDS', need == {k: set(v) for k, v in uxpbranch.V095_NEEDS.items()} and len(need) == 7, need)

print('%d passed, %d failed, %d RED caught, %d RED missed' % (tally['PASS'], tally['FAIL'], tally['RED-CAUGHT'], tally['RED-MISSED']))
sys.exit(1 if tally['FAIL'] or tally['RED-MISSED'] or not tally['PASS'] else 0)
