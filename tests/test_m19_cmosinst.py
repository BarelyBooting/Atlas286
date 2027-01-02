# SPDX-License-Identifier: MIT
"""v0.95: CMOS 15h/16h hold the INSTALLED base memory (640 on a full board), as on an AT; 40:13 and INT 12h stay 1 KB lower (the private block).
Until then Atlas stored 40:13 (639), and a PC put back on its old BIOS said "Memory size in CMOS invalid" and waited for F1. Unicorn only: not iron.
  A  cold POST and then a warm one, every size from 256 to 640 KB: 15h/16h = the size, 40:13 = size - 1, both checksums right.
  B  a CMOS an earlier Atlas left (15h/16h = size - 1, settings not the defaults): the first start writes the size; screen text on COM1, checkpoints and every CMOS
     byte from 0Eh to 3Fh are as in a start from a CMOS that already held the size, so no message about the settings and nothing lost.
  C  a video ROM that keeps 16 KB (40:13 lowered): 15h/16h still the size.
  D  Setup: "Base memory (measured)" shows 40:13 (what DOS gets), not the CMOS bytes; Load defaults and save writes the size.
REDs: -DM19_NO_CMOSINST (the 0.94 form) fails A, B, C and the screen row of D; -DBUG_CMOSINST_BDA (the size from 40:13, rounded up to even) passes A and fails C.
Usage: python tests/test_m19_cmosinst.py   (boards pb686 and 86box-neat; CMOSINST_BOARDS overrides).  Exit 0 all PASS, 1 any FAIL."""
import sys, os, re, pathlib, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
os.chdir(ROOT)
sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'tools')]
os.environ.pop('ATLAS_NASM_DEFS', None)
from m20fault import *
from screen import Screen, setup_any
from setupnav import SetupNav
from test_setup import TAB, DN, ENT, KY, SAVE, setup_machine
SIZES = list(range(256, 641, 64)); assert len(SIZES) == 7
BOARDS = (os.environ.get('CMOSINST_BOARDS') or 'pb686,86box-neat').split(',')
OLD, RED2 = '-DM19_NO_CMOSINST', '-DBUG_CMOSINST_BDA'
tally = collections.Counter()


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('%s %s | %s' % ('PASS' if ok else 'FAIL', name, str(msg)[:400]), flush=True)


BUILDS = {}
def B(board, *defs):
    if (board, defs) not in BUILDS: BUILDS[board, defs] = build(defs, board=board)
    return BUILDS[board, defs]


def com(m): return re.sub(r'test [0-9a-f]{7}\S*( \S*NO_\S*| \S*BUG_\S*)*', 'test', bytes(m.post_com or b'').decode('latin1'))


def settings(base_kb_stored):
    """a healthy CMOS with settings that are not the defaults, and base_kb_stored in 15h/16h"""
    c = cmos_valid()
    c[0x10] = 0x22; c[0x39] = 1; c[0x3A] = 1; c[0x15], c[0x16] = base_kb_stored & 255, base_kb_stored >> 8
    fix_sums(c)
    return c


def vrom(m, keep):
    rom = bytearray(512); rom[:3] = b'\x55\xAA\x01'
    rom[3:15] = b'\xB8\x40\x00\x8E\xD8\x81\x2E\x13\x00' + keep.to_bytes(2, 'little') + b'\xCB'      # sub word [13h],keep
    rom[511] = -sum(rom) & 255
    m.fake_vga = lambda: m.uc.mem_write(0xC0000, bytes(rom))


def again(m, syms):
    """Ctrl+Alt+Del's restart of the same machine"""
    m.kbc_status |= 4
    m.uc.mem_write(0x472, b'\x34\x12'); m.uc.mem_write(0xB8000, bytes(4000)); m.post_com = bytearray() if m.post_com is not None else None
    return go(m, syms, max_insn=60_000_000)


def row_A(bd, defs=()):
    img, syms = B(bd, *defs)
    good = {}
    for kb in SIZES:
        m, r = run(img, syms, kb, cmos_valid())
        cold = (r['booted'], r['c1516'], r['b413'], sums_ok(m.cmos))
        r2 = again(m, syms)
        warm = (r2['booted'], r2['c1516'], r2['b413'], sums_ok(m.cmos))
        good[kb] = (cold == warm == (True, kb, kb - 1, True), cold, warm)
    return good


def row_B(bd, defs=()):
    img, syms = B(bd, *defs)
    out = {}
    for kb in (256, 512, 640):
        a, ra = run(img, syms, kb, settings(kb - 1)); b, rb = run(img, syms, kb, settings(kb))
        diff = ['%02X' % i for i in range(0x0E, 0x40) if a.cmos[i] != b.cmos[i]]
        kept = (a.cmos[0x10], a.cmos[0x39], a.cmos[0x3A]) == (0x22, 1, 1)
        said = 'CMOS settings valid' in com(a)
        ok = ra['booted'] and rb['booted'] and ra['c1516'] == kb and sums_ok(a.cmos) and com(a) == com(b) and ra['p80'] == rb['p80'] and not diff and kept and said
        out[kb] = (ok, '15/16=%d, text same %s, checkpoints same %s, CMOS differs at %s, settings kept %s, "valid" line %s' % (ra['c1516'], com(a) == com(b), ra['p80'] == rb['p80'], diff, kept, said))
    return out


def row_C(bd, defs=()):
    img, syms = B(bd, *defs)
    out = {}
    for kb in (256, 512, 640):
        m, r = run(img, syms, kb, cmos_valid(), faults=(lambda m: vrom(m, 16),))
        out[kb] = (r['booted'] and r['b413'] == kb - 17 and r['c1516'] == kb, '40:13=%d 15/16=%d' % (r['b413'], r['c1516']))
    return out


def row_D(bd, defs=()):
    img, syms = B(bd, *defs)
    nav = SetupNav(bd)
    page = nav.find('Base memory (measured)')[0]
    def after_post(c, keys):
        """Setup on a machine as POST leaves it: the private block in the last KB, its code in the RAM home, 40:13 one less (setup_machine runs no POST)"""
        m = setup_machine(img, syms, c, keys)
        m.uc.mem_write(639 * 1024, b'ATLP' + bytes(b ^ 0xFF for b in b'ATLP'))
        m.uc.mem_write(0x412, b'\x70')
        m.uc.mem_write(0x413, (639).to_bytes(2, 'little'))
        return m
    c = settings(640)
    m = after_post(c, [TAB] * page)
    m.call('setup_main')
    shown = nav.value(Screen.read(m), 'Base memory (measured)', setup_any())
    c = settings(639)
    m = after_post(c, nav.keys('Restore all defaults') + [ENT, KY] + SAVE)
    m.call('setup_main')
    stored = c[0x15] | c[0x16] << 8
    return (shown == '639 KB', 'shows %r' % shown), (stored == 640 and c[0x10] != 0x22 and sums_ok(c), '15/16=%d, 10h=%02X' % (stored, c[0x10]))


for bd in BOARDS:
    for kb, (ok, c, w) in row_A(bd).items():
        check('A %s %d KB, cold and warm: 15/16 = %d, 40:13 = %d' % (bd, kb, kb, kb - 1), ok, 'cold %s warm %s' % (c, w))
    for kb, (ok, t) in row_B(bd).items():
        check('B %s %d KB, a CMOS holding %d: becomes %d, no message, nothing lost' % (bd, kb, kb - 1, kb), ok, t)
    for kb, (ok, t) in row_C(bd).items():
        check('C %s %d KB, a video ROM keeps 16 KB: 15/16 = %d' % (bd, kb, kb), ok, t)
    d1, d2 = row_D(bd)
    check('D1 %s Setup shows 639 KB with 640 in CMOS' % bd, *d1)
    check('D2 %s Setup Load defaults and save writes 640' % bd, *d2)
    a, b, c, d = row_A(bd, (OLD,)), row_B(bd, (OLD,)), row_C(bd, (OLD,)), row_D(bd, (OLD,))
    check('%s RED %s: A, B, C and D1, D2 fail' % (bd, OLD), not any(v[0] for x in (a, b, c) for v in x.values()) and not d[1][0] and not d[0][0],
          'A %s B %s C %s D %s' % ([k for k, v in a.items() if v[0]], [k for k, v in b.items() if v[0]], [k for k, v in c.items() if v[0]], [d[0], d[1]]))
    a, c = row_A(bd, (RED2,)), row_C(bd, (RED2,))
    check('%s RED %s: A passes, C fails at every size' % (bd, RED2), all(v[0] for v in a.values()) and not any(v[0] for v in c.values()), [v[1] for v in c.values()])

print('%d PASS, %d FAIL' % (tally['PASS'], tally['FAIL']))
sys.exit(1 if tally['FAIL'] or not tally['PASS'] else 0)
