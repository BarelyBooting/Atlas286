# SPDX-License-Identifier: MIT
"""M17 T2-3 (D121): the ends of the memory configuration under Unicorn (evidence label U: a model of the CPU and of RAM; not 86Box, not iron).
    python tests/test_m17_ramends.py [pb686|86box-neat|both]

Before this suite the Unicorn sizes in use were 640 KB to 4 MB (plan section T2-3, MEASURED there); test_b3 R4 alone had a 512 KB board, for the F7h text.
Atlas's policy since v0.95 (src/core/priv.inc, src/core/basemem.asm): the private block is the last KB of the base memory that is there, 256 to 640 KB.
Until v0.94 these two boards had it at the top of 640 KB and halted at F7h with less; S1 checked that, and the -DM19_NO_LOWMEM build still does it (RED S1-R).

Rows (both boards; S1-R is a build with the switch, each other RED a copy of the built image patched in memory):
  S1  256 KB and 512 KB base boards: INT 19h reached, 40:13 = INT 12h = the size less 1, and exactly one private-block header ('ATLP' at a paragraph) in RAM, in the last KB
      RED S1-R: -DM19_NO_LOWMEM (v0.94): the measured size in 40:13, post_fatal with F7h, no header
  S2  control, 640 KB: 40:13 = INT 12h = PRIV_KB, the header at PRIV_PHYS, INT 19h reached
  E1  15 MB extended (16 MB board), a functional cold POST to INT 19h: CMOS 30h/31h = 15360, INT 15h 88h = 15360 with CF clear, CMOS 17h/18h agree (cmos_measured), 40:13 = INT 12h = PRIV_KB
      RED E1-R1: INT 15h 88h's `cmp ax, 3C00h` limit made 3BFFh (an off-by-one at the 15 MB end: 88h reports 0)
      RED E1-R2: cmos_measured's `cmp ax, 3C00h` made 3BFFh (POST zeroes 30h/31h and 17h/18h at exactly 15 MB)
NOT IN THIS SUITE (listed for T2-1, the 86Box lane): the 512 KB and 16 MB rows on the 86Box `ami286` machine; no 86Box run is made here.
Exit 1 on a FAIL or a RED not caught; 2 on COULD-NOT-RUN only."""
import sys, time, pathlib, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests'))
from harness import *
from memmodel import B1M, cmos_b1
from priv import P, PRIV_KB, PRIV_PHYS

BOARDS = ('pb686', '86box-neat')
args = sys.argv[1:]
boards = [a for a in args if a in BOARDS] or list(BOARDS)
tally = collections.Counter()
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:400])
def red(name, failed, msg=''):
    tally['PASS' if failed else 'FAIL'] += 1
    print('PASS RED' if failed else 'FAIL RED NOT CAUGHT', name, '|', str(msg)[:400])
def cnr(name, why):
    tally['CNR'] += 1
    print('COULD-NOT-RUN', name, '|', why)
def rd(m, a, n=2): return int.from_bytes(m.mem(a, n), 'little')
SIG = (0x5441).to_bytes(2, 'little') + (0x504C).to_bytes(2, 'little')       # 'ATLP', priv.inc PRIV_SIG_LO / PRIV_SIG_HI


def find_patch(img, lo, hi, old, new):
    """the ONE occurrence of `old` in img[lo:hi] replaced by `new` -> patched copy, or None"""
    seg = bytes(img[lo:hi]); i = seg.find(old)
    if i < 0 or seg.find(old, i + 1) >= 0: return None
    b = bytearray(img); b[lo + i:lo + i + len(new)] = new
    return bytes(b)


def machine(img, syms, ram_kb, base_kb=640, poison=True):
    m = B1M(img, syms, cmos_b1(), ram_kb=max(ram_kb, 640), poison=poison)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], b'\xC3')
    m.add_card(0x3D4)
    if base_kb < 640: m.uc.mem_unmap(base_kb * 1024, 0xA0000 - base_kb * 1024)       # the board has base_kb of base RAM: open bus above it
    return m


def run(img, syms, ram_kb=640, base_kb=640, until='int19', max_insn=150_000_000, max_resets=60):
    m = machine(img, syms, ram_kb, base_kb, poison=ram_kb <= 4096)
    other = 0xF0000 + syms['int19' if until == 'post_fatal' else 'post_fatal']      # either end stops the run (a RED build goes the other way)
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, a, sz, ud: uc.emu_stop(), None, other, other)
    cs, ip = m.boot(0xF0000 + syms[until], max_insn=max_insn, max_resets=max_resets)
    m.at = (cs << 4) + ip
    m.halted = m.at == 0xF0000 + syms['post_fatal']        # the fatal path (checkpoint, serial line, text, beeps, then halt): stopped at its entry
    m.reached = m.at == 0xF0000 + syms['int19']
    return m


def small(m, kb, syms):
    """-> (ok, evidence) of S1 on a machine POSTed with kb of base RAM"""
    bda = rd(m, 0x413)
    try: i12 = m.int(0x12)['ax']
    except UcError as e: i12 = None
    hdr = [a for a in range(0, kb * 1024, 16) if m.mem(a, 4) == SIG]
    last = m.p80[-1] if m.p80 else None
    ok = bda == i12 == kb - 1 and m.reached and last != 0xF7 and hdr == [(kb - 1) * 1024]
    return ok, '40:13=%d INT12h=%s halted=%s last checkpoint=%s headers in RAM at %s' % (bda, i12, m.halted, '%02X' % last if last is not None else None, ['%05X' % a for a in hdr][:4])


def ext(m):
    c = m.cmos
    c30, c17 = c[0x30] | c[0x31] << 8, c[0x17] | c[0x18] << 8
    try: r = m.int(0x15, ax=0x8800); r88, cf = r['ax'], r['fl'] & 1
    except UcError: r88, cf = None, None
    bda = rd(m, 0x413)
    try: i12 = m.int(0x12)['ax']
    except UcError: i12 = None
    want = 15 * 1024
    ok = m.reached and c30 == want and r88 == want and cf == 0 and c17 == want and bda == i12 == PRIV_KB
    return ok, 'reached INT 19h=%s CMOS 30h/31h=%d 17h/18h=%d INT15h 88h AX=%s CF=%s 40:13=%d INT12h=%s' % (m.reached, c30, c17, r88, cf, bda, i12)


def main():
    t0 = time.time()
    for board in boards:
        try: img, syms = build((), board=board)
        except SystemExit as e: cnr('%s build' % board, str(e)[-200:]); continue
        for kb in (256, 512):
            m = run(img, syms, base_kb=kb, max_insn=60_000_000)
            ok, ev = small(m, kb, syms)
            check('S1 %s %d KB base board: INT 19h reached, 40:13 = INT 12h = %d, the only private-block header in the last KB' % (board, kb, kb - 1), ok, ev)
        m = run(img, syms)
        bda = rd(m, 0x413); i12 = m.int(0x12)['ax']
        check('S2 %s 640 KB control: 40:13 = INT 12h = PRIV_KB %d, header ATLP at PRIV_PHYS %05X, INT 19h reached' % (board, PRIV_KB, PRIV_PHYS),
              m.reached and bda == i12 == PRIV_KB and m.mem(PRIV_PHYS, 4) == SIG, '40:13=%d INT12h=%d header=%s' % (bda, i12, m.mem(PRIV_PHYS, 4)))
        t = time.time()
        m = run(img, syms, ram_kb=16 * 1024, max_insn=400_000_000)
        ok, ev = ext(m)
        check('E1 %s 15 MB extended, functional cold POST: CMOS 30h/31h = INT 15h 88h = 17h/18h = 15360, 40:13 = INT 12h = PRIV_KB (%.0f s)' % (board, time.time() - t), ok, ev)
        if board != boards[0]: continue
        # ---- RED fixtures: copies of the image patched in memory (the worktree's src is not touched)
        io, so = build(('-DM19_NO_LOWMEM',), board=board)
        m = run(io, so, base_kb=256, until='post_fatal', max_insn=60_000_000)
        ok, ev = small(m, 256, so)
        red('S1-R %s -DM19_NO_LOWMEM: a 256 KB board halts at F7h with 40:13 = 256, as in v0.94' % board, not ok and m.halted and m.p80[-1:] == [0xF7] and rd(m, 0x413) == 256, ev)
        b1 = find_patch(img, syms['int15.m88'], syms['int15.m88ok'], b'\x3D\x00\x3C', b'\x3D\xFF\x3B')
        b2 = find_patch(img, syms['cmos_measured'], syms['cmos_measured.ok'], b'\x3D\x00\x3C', b'\x3D\xFF\x3B')
        for tag, bi, what in (('E1-R1', b1, 'INT 15h 88h limit 3C00h -> 3BFFh'), ('E1-R2', b2, 'cmos_measured limit 3C00h -> 3BFFh')):
            if bi is None: cnr('%s %s' % (tag, board), 'the cmp ax, 3C00h was not found exactly once'); continue
            m = run(bi, syms, ram_kb=16 * 1024, max_insn=400_000_000)
            ok, ev = ext(m)
            red('%s %s %s: E1 fails' % (tag, board, what), not ok, ev)
    print('INFO NOT IN THIS SUITE: 86Box ami286 rows at 512 KB and 16 MB (T2-1 lane); no 86Box run is made here')
    print('\n==== test_m17_ramends: %d PASS, %d FAIL, %d COULD-NOT-RUN  (%.0f s)' % (tally['PASS'], tally['FAIL'], tally['CNR'], time.time() - t0))
    return 1 if tally['FAIL'] else (2 if tally['CNR'] else 0)


if __name__ == '__main__':
    sys.stdout.reconfigure(line_buffering=True)
    sys.exit(main())
