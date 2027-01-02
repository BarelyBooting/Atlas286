# SPDX-License-Identifier: MIT
"""v0.95: the disk size in MB is right from 64 GB up. It was kept in 16 bits, so an 80 GB disk read as 10783 MB (76319 - 65536). Unicorn only: not iron.
  P  POST's "Hard disk 0" line, sizes on both sides of 65,536 MB and the largest 28-bit LBA disk
  G  Setup's "C/H/S, capacity" row for the same sizes (the private block filled in as POST leaves it)
  S  Setup's row of the second disk
  N  numbers that are not disk sizes still print as before: the base memory line of POST
RED: -DM19_NO_DISKMB fails P, G and S for every size from 65,536 MB up and passes the smaller ones.
Usage: python tests/test_m19_diskmb.py   (pb686).  Exit 0 all PASS, 1 any FAIL."""
import sys, os, re, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
os.chdir(ROOT); sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'tools')]
os.environ.pop('ATLAS_NASM_DEFS', None)
from priv import PH, PRIV_PHYS
from harness import cmos_default, fix_sums
from ata_model import AtaDev, AtaIde
import test_m12_storage as S
from test_m14_a16 import build_at
from screen import Screen, setup_any
from setupnav import SetupNav
from test_setup import TAB, setup_machine
SECTORS = [2048 * n for n in (1, 81, 9999, 32768, 65535, 65536, 65537, 76319, 99999, 100000)] + [156301488, 2 ** 28 - 1]
assert len(set(SECTORS)) == 12
tally = {'PASS': 0, 'FAIL': 0}


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('%s %s | %s' % ('PASS' if ok else 'FAIL', name, str(msg)[:300]), flush=True)


def post(img, syms, n):
    m = S.bootm(img, syms, AtaIde(AtaDev(n, model='SIZE', serial='', sparse=True)))
    t = S.text(m)
    r = re.search(r'Hard disk 0: (\d+) MB', t); b = re.search(r'Conventional memory: (\d+) KB', t)
    return (int(r.group(1)) if r else None), (int(b.group(1)) if b else None)


def setup(img, syms, n, second):
    """what Setup shows for a first (or second) disk of n sectors"""
    nav = SetupNav('pb686'); label = [l for _, _, l, _ in nav.items if 'disk 1 (auto' in l][0].strip() if second else 'C/H/S, capacity'
    c = cmos_default(); fix_sums(c)
    m = setup_machine(img, syms, c, [TAB] * nav.find(label)[0])
    w = m.uc.mem_write
    w(PRIV_PHYS, b'ATLP' + bytes(b ^ 0xFF for b in b'ATLP')); w(0x412, b'\x70'); w(0x413, (639).to_bytes(2, 'little'))
    w(PH('HD_ST'), b'\x01\x01' if second else b'\x01\x00'); w(PH('HD_PRES'), b'\x02' if second else b'\x01')
    for g in ('G', 'G1'):
        w(PH(g + '_CYL'), (1024).to_bytes(2, 'little') + (255).to_bytes(2, 'little') + (63).to_bytes(2, 'little'))
        w(PH(g + '_TOTLO'), (n if (g == 'G1') == second else 4096).to_bytes(4, 'little'))
    m.call('setup_main')
    v = nav.value(Screen.read(m), label, setup_any()); r = re.search(r'(\d+) MB', v)
    return (int(r.group(1)) if r else None), v


def rows(defs=()):
    img, syms = build_at(ROOT, defs)
    out = {}
    for n in SECTORS:
        mb = n // 2048
        p, base = post(img, syms, n)
        out['P', n] = (p == mb, 'shows %s' % p)
        out['N', n] = (base == 639, 'base memory %s' % base)
        for k, sec in (('G', False), ('S', True)):
            g, v = setup(img, syms, n, sec)
            out[k, n] = (g == mb, repr(v))
    return out


if __name__ == '__main__':
    for (k, n), (ok, msg) in rows().items():
        check('%s %d sectors = %d MB' % (k, n, n // 2048), ok, msg)
    red = rows(('-DM19_NO_DISKMB',))
    big = {n for n in SECTORS if n // 2048 > 65535}
    want = {(k, n) for k in 'PGS' for n in big}; got = {x for x, (ok, _) in red.items() if not ok}
    check('RED -DM19_NO_DISKMB fails P, G, S for exactly the %d sizes from 65536 MB up' % len(big), big and got == want, sorted(got ^ want))
    print('SUMMARY', 'FAILED' if tally['FAIL'] else 'ok', tally)
    sys.exit(1 if tally['FAIL'] else 0)
