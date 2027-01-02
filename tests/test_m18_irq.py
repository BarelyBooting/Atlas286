# SPDX-License-Identifier: MIT
"""M18 interrupt-controller items of the 1.0rc gap audit (D176 Tier 1), each with its M18_NO_* switch as its RED (D178).  Unicorn, both boards.  Nothing here
ran on iron.  The machine is tests/harness.py's, plus a log of port writes and the two 8259 mask registers (21h, A1h) held as written.

  IS15  bench IS-15: an IRQ9 nobody claimed (INT 0Ah still Atlas's default, irq_master in F000) is masked on the slave (A1h bit 1) by INT 71h, after its
        EOIs, so it cannot storm; when a driver has hooked INT 0Ah the mask is left alone and its handler is called.  RED: -DM18_NO_IS15 fails.
  SV18  bench SV-18 (Lotus 1-2-3 R3 looks for a free vector): at INT 19h every vector of 60h-67h and 80h-FFh is 0000:0000 (no IRET pointer, no POST-stack
        residue in FEh-FFh), while 68h-6Fh and 78h-7Fh keep Atlas's IRET (F000:FF53) and 00h-5Fh and 70h-77h are unchanged in kind.  A full cold POST
        (tests/memmodel.py B1M).  RED: -DM18_NO_SV18 (the M17 fill: F000:FF53 in 60h-67h and 80h-FDh) fails: it finds a non-zero vector in 80h-FFh.

Usage: python tests/test_m18_irq.py [pb686|86box-neat]     exit 1 on a FAIL or a RED not caught."""
import sys, collections
sys.path.insert(0, 'tests')
from harness import *
from memmodel import B1M, cmos_b1

BOARDS = [a for a in sys.argv[1:] if a in ('pb686', '86box-neat')] or ['pb686', '86box-neat']
tally = collections.Counter()


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', ' / '.join(str(msg).splitlines())[:300])


def red(name, ok, msg=''):
    tally['RED-CAUGHT' if ok else 'RED-MISSED'] += 1
    print('PASS RED' if ok else 'FAIL RED', name, '|', ' / '.join(str(msg).splitlines())[:300])


class PM(Machine):
    def __init__(s, *a, **k):
        s.pw = []; s.imr = {0x21: 0xFF, 0xA1: 0xFF}
        super().__init__(*a, **k)
    def _in(s, uc, port, size, ud):
        if port in (0x21, 0xA1): return s.imr[port]
        return super()._in(uc, port, size, ud)
    def _out(s, uc, port, size, val, ud):
        s.pw.append((port, val & 0xFF))
        if port in (0x21, 0xA1): s.imr[port] = val & 0xFF
        return super()._out(uc, port, size, val, ud)


_cache = {}
def machine(board, defs):
    k = (board, defs)
    if k not in _cache: _cache[k] = build(defs, board=board)
    img, syms = _cache[k]
    m = PM(img, syms, cmos_default(), ram_kb=640)
    m.add_card(0x3D4)
    m.boot(0xF0000 + syms['post_setup_hook'], max_insn=40_000_000)
    return m


HOOK = 0x5000          # a driver's INT 0Ah: mov byte [cs:5100h], 1 ; mov al, 20h ; out 20h, al ; iret


def sc_is15(board, defs):
    m = machine(board, defs)
    m.imr[0xA1] = 0x00; m.pw.clear()
    m.int(0x71, max_insn=200_000)
    a = dict(slave_eoi=(0xA0, 0x20) in m.pw, master_eoi=(0x20, 0x20) in m.pw, masked=bool(m.imr[0xA1] & 2), others=m.imr[0xA1] & ~2 & 0xFF)
    m2 = machine(board, defs)
    m2.uc.mem_write(HOOK, bytes([0x2E, 0xC6, 0x06, 0x00, 0x51, 0x01, 0xB0, 0x20, 0xE6, 0x20, 0xCF]))
    m2.uc.mem_write(0x5100, b'\0')
    m2.uc.mem_write(0x0A * 4, HOOK.to_bytes(2, 'little') + b'\0\0')
    m2.imr[0xA1] = 0x00; m2.pw.clear()
    m2.int(0x71, max_insn=200_000)
    b = dict(called=m2.mem(0x5100, 1)[0] == 1, masked=bool(m2.imr[0xA1] & 2))
    ok = a['slave_eoi'] and a['master_eoi'] and a['masked'] and a['others'] == 0 and b['called'] and not b['masked']
    return ok, f'default INT 0Ah: {a}; hooked INT 0Ah: {b}'


for board in BOARDS:
    ok, msg = sc_is15(board, ())
    check(f'IS15 [{board}] an unclaimed IRQ9 is masked on the slave (A1h bit 1) after its EOIs; a hooked INT 0Ah is called and the mask left open (bench IS-15)', ok, msg)
    ok, msg = sc_is15(board, ('-DM18_NO_IS15',))
    red(f'IS15 [{board}] -- fails with -DM18_NO_IS15 (the M17 INT 71h never masks IRQ9)', not ok, msg)

def sc_sv18(board, defs):
    k = (board, defs)
    if k not in _cache: _cache[k] = build(defs, board=board)
    img, syms = _cache[k]
    m = B1M(img, syms, cmos_b1(), ram_kb=640, poison=True)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], b'\xC3')
    m.add_card(0x3D4)
    m.boot(0xF0000 + syms['int19'], max_insn=150_000_000, max_resets=40)
    v = [int.from_bytes(m.mem(4 * i, 4), 'little') for i in range(256)]
    iret = 0xF000FF53
    nz = ['%02Xh=%08X' % (i, v[i]) for i in list(range(0x60, 0x68)) + list(range(0x80, 0x100)) if v[i]]
    keep = ['%02Xh=%08X' % (i, v[i]) for i in list(range(0x68, 0x70)) + list(range(0x78, 0x80)) if v[i] != iret]
    return not nz and not keep, f'non-zero in 60h-67h/80h-FFh: {nz[:6]}{" ..." if len(nz) > 6 else ""} ({len(nz)}); 68h-6Fh/78h-7Fh not the IRET: {keep}'


for board in BOARDS:
    ok, msg = sc_sv18(board, ())
    check(f'SV18 [{board}] at INT 19h 60h-67h and 80h-FFh are 0000:0000, 68h-6Fh and 78h-7Fh keep F000:FF53 (bench SV-18)', ok, msg)
    ok, msg = sc_sv18(board, ('-DM18_NO_SV18',))
    red(f'SV18 [{board}] -- fails with -DM18_NO_SV18 (the M17 IVT: a non-zero vector in 80h-FFh)', not ok, msg)

print(dict(tally))
sys.exit(1 if tally['FAIL'] or tally['RED-MISSED'] else 0)
