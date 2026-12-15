# SPDX-License-Identifier: MIT
"""M14 A16: EDD packet handling (INT 13h AH=42h-44h and AH=48h) under Unicorn, on the modelled channel (tests/ata_model.py, tests/atapi_model.py).
Evidence label U: logic only, a model written from the public EDD and ATA/ATAPI descriptions, not a drive. External authority: Phoenix EDD 1.1 and
the prior-art spec docs/research/m14-specs/SPEC-romscan-edd.md A16 (XUB, Phoenix 4.0, MR); RECONCILIATION decisions 14 and 15. Where the expected
value is Atlas's own design it says so (the chunk-granular count on ATAPI devices; the 01h for a nonzero byte 3, decision 15).

    python tests/test_m14_a16.py                  good build: every check passes; the M14_NO_A16 build and BUG_A16_BYTECOUNT fail the named REDs
    python tests/test_m14_a16.py --root <tree>    the same checks against another source tree (the M13 source: the REDs must fail there)

Each RED runs on three units: the ATA fixed disk (80h), the ATAPI CD-ROM (E0h) and the ATAPI Zip (80h when alone)."""
import sys, struct, subprocess, re, pathlib, json, os
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from harness import Machine, cmos_default, fix_sums, ROOT
from atapi_model import Dev
from ata_model import AtaDev, AtaIde
import test_m12_storage as S


def build_at(root, defs=()):
    """tools/build.py of the tree `root` (pb686), with the harness's symbol-map switches; returns (image, symbols)"""
    env = dict(os.environ, ATLAS_NASM_DEFS=' '.join(('-DSYMMAP', '-DATLAS_EXT_PROBE') + tuple(defs)))
    r = subprocess.run([sys.executable, str(root / 'tools/build.py'), 'boards/pb686'], env=env, capture_output=True, text=True, cwd=root)
    if r.returncode:
        raise SystemExit(r.stdout + r.stderr)
    cfg = json.loads((root / 'boards/pb686/board.json').read_text())
    img = (root / 'build' / cfg['name'] / cfg['output']).read_bytes()
    syms = {}
    for line in (root / 'build' / cfg['name'] / 'symbols.map').read_text().splitlines():
        m = re.match(r'\s*([0-9A-Fa-f]+)\s+([0-9A-Fa-f]+)\s+(\S+)\s*$', line)
        if m:
            syms[m.group(3)] = int(m.group(1), 16)
    return img, syms


PKT = 0x0520                 # packet at 0000:0520
BUF48 = 0x0600               # AH=48h buffer at 0000:0600
CAN = 0xC3                   # canary byte


def cd_image(n=200):
    iso = bytearray(b''.join(bytes([(s * 7 + i) & 255]) * 1 for s in range(n) for i in range(2048)))
    iso[16 * 2048:16 * 2048 + 7] = b'\x01CD001\x01'
    return bytes(iso)


def units():
    """(tag, drive, sector size, factory of a fresh channel, the device whose `bad` set faults a read)"""
    return (
        ('HD', 0x80, 512, lambda: AtaIde(S.disk(8192, 1))),
        ('CD', 0xE0, 2048, lambda: AtaIde(Dev('cd', cd_image(), 'ATLAS CD MODEL'))),
        ('ZIP', 0x80, 512, lambda: AtaIde(Dev('zip', S.zip_image()))),
    )


def data_events(ide):
    """every data transfer the device saw: ATA 20h/30h/40h, ATAPI READ(10)/WRITE(10)"""
    return [e for e in ide.log if (e[0] == 'ata-cmd' and e[2] in (0x20, 0x30, 0x40)) or (e[0] == 'pkt' and e[1] in (0x28, 0x2A))] + \
           [e for e in ide.log if e[0] == 'ata-write']


def run_all(root, defs=()):
    res = {}

    def ck(name, ok, msg=''):
        res[name] = (bool(ok), msg)
    img, syms = build_at(root, defs)
    for tag, dl, bs, mk in units():
        ide = mk()
        m = S.bootm(img, syms, ide, cd=1 if tag == 'CD' else 0)
        uc = m.uc

        def x48(size):
            uc.mem_write(BUF48, struct.pack('<H', size) + bytes([CAN]) * 70)
            r = m.int(0x13, ax=0x4800, dx=dl, ds=0, si=BUF48, max_insn=6_000_000)
            return r['ax'] >> 8, bool(r['fl'] & 1), m.mem(BUF48, 72)

        def pkt(count, lba=0, seg=0x1000, off=0, size=0x10, fn=0x42, al=0, hi=0):
            p = struct.pack('<BBHHHQ', size, 0, count, off, seg, lba | hi << 32)
            uc.mem_write(PKT, p)
            n0 = len(data_events(ide))
            r = m.int(0x13, ax=fn << 8 | al, dx=dl, ds=0, si=PKT, max_insn=40_000_000)
            return r['ax'] >> 8, bool(r['fl'] & 1), m.mem(PKT, 16), p, len(data_events(ide)) - n0

        a, cf, b = x48(0x10)
        ck('R1-%s AH=48h with size word 10h: AH=01h CF, nothing written (the canary from offset 2 on is intact)' % tag,
           (a, cf) == (1, True) and b == struct.pack('<H', 0x10) + bytes([CAN]) * 70, f'ah={a:02X} cf={cf} {b[:32].hex()}')
        a, cf, b = x48(0x1E)
        ck('R2-%s AH=48h with size word 1Eh: success, size word 1Eh, FFFF:FFFF at offset 26, nothing past offset 30' % tag,
           (a, cf) == (0, False) and b[0:2] == b'\x1e\x00' and b[26:30] == b'\xff' * 4 and b[30:72] == bytes([CAN]) * 42, f'ah={a:02X} {b[:34].hex()}')
        a, cf, b = x48(0x42)
        ck('R3-%s AH=48h with size word 42h (66): size word 1Eh, nothing past offset 30' % tag,
           (a, cf) == (0, False) and b[0:2] == b'\x1e\x00' and b[30:72] == bytes([CAN]) * 42, f'ah={a:02X} {b[:34].hex()}')
        a, cf, b = x48(0x1A)
        ck('R9-%s AH=48h with size word 1Ah: 26 bytes, size word 1Ah, flags bit 0 set (DMA boundary handled), nothing past 26' % tag,
           (a, cf) == (0, False) and b[0:2] == b'\x1a\x00' and b[2] & 1 and b[26:72] == bytes([CAN]) * 46, f'ah={a:02X} {b[:30].hex()}')
        a, cf, b = x48(0x19)
        ck('R10-%s AH=48h with size word 19h (25, one short): AH=01h, nothing written' % tag, (a, cf) == (1, True) and b[2:72] == bytes([CAN]) * 70, f'ah={a:02X}')
        for cnt in (0x0100, 0x0080):
            a, cf, now, was, nd = pkt(cnt)
            ck('R4-%s count word %04Xh: AH=01h CF, the packet unchanged, no transfer command' % (tag, cnt), (a, cf) == (1, True) and now == was and nd == 0,
               f'ah={a:02X} cf={cf} count now {struct.unpack("<H", now[2:4])[0]:04X} cmds={nd}')
        a, cf, now, was, nd = pkt(0)
        ck('G3-%s count word 0: success, no transfer command, the count stays 0' % tag, (a, cf) == (0, False) and nd == 0 and now == was, f'ah={a:02X} cmds={nd}')
        a, cf, now, was, nd = pkt(127, lba=1, seg=0x1000)
        lim = 127 * bs
        good = m.mem(0x10000, lim) == (bytes(ide.dev[0].media[bs:bs + lim]) if tag != 'CD' else bytes(ide.dev[0].media[2048:2048 + lim]))
        ck('G4-%s count word 127 (7Fh): success, the count word reads 127, the data is the medium\'s' % tag, (a, cf) == (0, False) and struct.unpack('<H', now[2:4])[0] == 127 and good,
           f'ah={a:02X} count={struct.unpack("<H", now[2:4])[0]}')
        # R5: a fault inside the request; the count word must report what was done
        req, badi, want = {'HD': (8, 2, 2), 'CD': (20, 10, 8), 'ZIP': (40, 35, 32)}[tag]
        dev = ide.dev[0]
        dev.bad = {100 + badi}
        a, cf, now, was, nd = pkt(req, lba=100, seg=0x2000)
        dev.bad = set()
        got = struct.unpack('<H', now[2:4])[0]
        ck('R5-%s count %d with sector %d of the request faulting: CF set and the count word reads %d (the sectors done%s)' %
           (tag, req, badi + 1, want, '' if tag == 'HD' else '; Atlas design: whole 16 KB chunks, a failed chunk counts as not done'),
           cf and got == want, f'ah={a:02X} cf={cf} count={got}')
        a, cf, now, was, nd = pkt(3, lba=5, seg=0x2000)
        ck('G5-%s a good read of 3: the count word reads 3' % tag, (a, cf) == (0, False) and struct.unpack('<H', now[2:4])[0] == 3, f'ah={a:02X}')
        uc.mem_write(0xFFE0, bytes([CAN]) * 0x900)
        a, cf, now, was, nd = pkt(1, lba=5, seg=0xFFFF, off=0xFFFF)
        ck('R6-%s buffer FFFF:FFFF (the flat-pointer form): AH=01h, no transfer, memory around 0FFE:000F untouched, packet unchanged' % tag,
           (a, cf) == (1, True) and nd == 0 and m.mem(0xFFE0, 0x900) == bytes([CAN]) * 0x900 and now == was, f'ah={a:02X} cmds={nd}')
        med0 = bytes(ide.dev[0].media)
        a, cf, now, was, nd = pkt(1, lba=6, seg=0x2000, fn=0x43, al=2)
        ck('R7-%s AH=43h with AL=2: AH=01h, nothing written to the medium, no transfer command' % tag,
           (a, cf) == (1, True) and nd == 0 and bytes(ide.dev[0].media) == med0, f'ah={a:02X} cmds={nd}')
        a, cf, now, was, nd = pkt(1, lba=6, seg=0x2000, size=0x0F)
        ck('R8-%s packet size 0Fh: AH=01h, no transfer command, packet unchanged' % tag, (a, cf) == (1, True) and nd == 0 and now == was, f'ah={a:02X} cmds={nd}')
    return res


def report(res, label):
    fails = [k for k, (ok, _) in res.items() if not ok]
    for k, (ok, msg) in res.items():
        print('PASS' if ok else 'FAIL', label, k, '|', msg)
    return fails


def main():
    root = ROOT
    if '--root' in sys.argv:
        root = pathlib.Path(sys.argv[sys.argv.index('--root') + 1]).resolve()
        res = run_all(root)
        fails = report(res, '[%s]' % root.name)
        print('SUMMARY (other tree) %d PASS %d FAIL' % (len(res) - len(fails), len(fails)))
        sys.exit(0)
    good = run_all(root)
    fails = report(good, '[good]')
    allred = True
    reds = (('-DM14_NO_A16', ('R1', 'R2', 'R3', 'R4', 'R5', 'R6', 'R7', 'R8', 'R9', 'R10')),
            ('-DBUG_A16_BYTECOUNT', ('R4',)))
    for d, names in reds:
        rr = run_all(root, (d,))
        miss = [n for n in names for t in ('HD', 'CD', 'ZIP') if not any(k.startswith('%s-%s ' % (n, t)) and not v[0] for k, v in rr.items())]
        if d == '-DBUG_A16_BYTECOUNT':
            miss = [n for n in names if not any(k.startswith(n + '-') and not v[0] for k, v in rr.items())]
        stray = [k for k, v in rr.items() if not v[0] and k.split('-')[0] not in names]
        print('PASS RED' if not miss else 'FAIL RED', d, ('caught ' + ','.join(names)) if not miss else 'NOT CAUGHT ' + ','.join(sorted(set(miss))),
              '| other checks failing: %s' % (stray or 'none'))
        allred = allred and not miss
    print('SUMMARY', 'ok' if not fails and allred else 'FAILED', '%d PASS %d FAIL all_red_caught=%s' % (len(good) - len(fails), len(fails), allred))
    sys.exit(0 if not fails and allred else 1)


if __name__ == '__main__':
    main()
