# SPDX-License-Identifier: MIT
"""v0.95: the pb686 and the 86box-neat with 256 to 640 KB of base memory (until then both halted at F7h below 640 KB).
Evidence U (Unicorn): a model of the CPU, RAM, the 8042 and the CMOS chip; no timing.  NOT 86Box, NOT a machine.
    python tests/test_lowmem.py [ROW ...]      exit 0 all PASS, 1 a FAIL or a RED not caught

The design: src/core/basemem.asm (the locator the other boards already had; base_early, base_probe and priv_pv are for these two), src/core/priv.inc (M19_PACK).
Rows, on both boards (LOWMEM_BOARDS=name,name for others) unless said:
  A  every size (256, 320, 384, 448, 512, 576, 640 KB) x every CMOS (valid; Atlas range sum wrong; all 00h; all FFh; noise): cold POST reaches INT 19h, the block is the
     last KB and the only one, 40:13 = size - 1, CMOS 15h/16h = size (installed), no F6h / F7h, "Base memory" on COM1 says size - 1; then a WARM start of the same machine: the same,
     and base memory from 4 KB up to the block is byte-identical
  B  640 KB is what it was: against the -DM19_NO_LOWMEM image (the fixed block): the same text on COM1, the same screen, checkpoints, CMOS and BDA (40:12 aside), the
     same block address and contents; with less memory that image halts at F7h (the control: what v0.94 did)
  C  a CMOS chip that takes no writes, and one that is absent: the block does not depend on it, 512 KB
  D  no CMOS copy of the top: 3Bh bits 6-4 as they were; RED -DM19_NO_HOMEONLY writes them
  E  RAM decoded modulo its size, and a bus that keeps the last word above the top: 256 and 512 KB, sized right
  F  planted: the last KB of 512 KB stuck (sized 448 with a 511 KB reading, never a block in the bad KB); fewer than 256 KB: F6h; a video ROM that keeps 16 KB
  F5 a video ROM that leaves 127 KB: F7h with the text for these boards
  G  pb686: the 8042 output port is read once, before sizing, and the copy is in the block after POST, at 256 and 640 KB, cold and warm; every D1h write keeps the
     speed bit.  RED -DM19_NO_EARLYBLK: the copy has no place, so POST reads the port again for every A20 write
  H  the sizes of the services: INT 12h, INT 15h 88h and C1h, INT 15h 87h out of the top of base memory into extended memory and back, at 256 and 512 KB
  S  pb686, the parity / IOCHK scan at 512 KB: a fault in the last KB is named; nothing is read above the top although such a read raises IOCHK there; a fault in
     extended memory is named and the piece read lands in the block.  REDs -DM19_NO_SCANTOP and -DBUG_M19_SCANPHYS
"""
import sys, os, collections, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
os.chdir(ROOT)
sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'tools')]
os.environ.pop('ATLAS_NASM_DEFS', None)
from m20fault import *
from priv import P, m19_basemem, m19_topcode
SIZES = list(range(256, 641, 64)); assert len(SIZES) == 7
BOARDS = (os.environ.get('LOWMEM_BOARDS') or 'pb686,86box-neat').split(',')
OFF = '-DM19_NO_LOWMEM'
ONLY = [a for a in sys.argv[1:] if not a.startswith('-')]
tally = collections.Counter()


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('%s %s | %s' % ('PASS' if ok else 'FAIL', name, str(msg)[:600]), flush=True)
    return bool(ok)


BUILDS = {}
def B(board, *defs):
    if (board, defs) not in BUILDS: BUILDS[board, defs] = build(defs, board=board)
    return BUILDS[board, defs]


def rd(m, a, n=2): return int.from_bytes(m.mem(a, n), 'little')
def com(m): return bytes(m.post_com or b'').decode('latin1')


def badrange():
    c = cmos_valid(); c[0x3E] ^= 0x55
    return c


CMOS = (('valid', cmos_valid), ('Atlas range sum wrong', badrange), ('all 00h', lambda: cmos_blank(0)), ('all FFh', lambda: cmos_blank(0xFF)), ('noise', cmos_junk))


def good(m, r, kb):
    okb, txt = block_ok(m, r, kb)
    line = ' %d KB' % (kb - 1) in com(m)
    ok = r['booted'] and okb and r['c1516'] == kb and not {'F6', 'F7'} & set(r['p80']) and line
    return ok, 'end %s err %s %s CMOS 15/16=%d (installed), "%d KB" on COM1 %s, last checkpoints %s' % (r['end'], r['err'], txt, r['c1516'], kb - 1, line, ' '.join(r['p80'][-3:]))


def again(m, syms, sysflag=True):
    """Ctrl+Alt+Del's restart of the same machine: 40:72 = 1234h and the 8042 system flag"""
    m.kbc_status = (m.kbc_status & ~4) | (4 if sysflag else 0)
    m.uc.mem_write(0x472, b'\x34\x12'); m.uc.mem_write(0xB8000, bytes(4000)); m.post_com = bytearray() if m.post_com is not None else None
    return go(m, syms, max_insn=60_000_000)


def row_A(bd):
    img, syms = B(bd)
    for kb in SIZES:
        for what, mk in CMOS:
            m, r = run(img, syms, kb, mk())
            ok, txt = good(m, r, kb)
            check('A1 %s %d KB, CMOS %s, cold' % (bd, kb, what), ok, txt)
            if not ok: continue
            lo, hi = 0x1000, (kb - 1) * 1024
            m.uc.mem_write(lo, POISON[lo:hi])                  # what a program left there
            r2 = again(m, syms); ok, txt = good(m, r2, kb)
            kept = m.mem(lo, hi - lo) == POISON[lo:hi]
            check('A2 %s %d KB, CMOS %s, warm: the same, and the memory below the block is kept' % (bd, kb, what), ok and kept, 'kept %s; %s' % (kept, txt))


def row_B(bd):
    (img, syms), (io, so) = B(bd), B(bd, OFF)
    for what, mk in CMOS[:3]:
        a, ra = run(img, syms, 640, mk()); b, rb = run(io, so, 640, mk())
        bda = [i for i in range(0x100) if i != 0x12 and a.mem(0x400 + i, 1) != b.mem(0x400 + i, 1)]
        blk = [i for i in range(0x400) if a.mem(0x9FC00 + i, 1) != b.mem(0x9FC00 + i, 1)]
        cm = [i for i in range(0x0E, 0x40) if a.cmos[i] != b.cmos[i]]
        strip = lambda s: re.sub(r'test [0-9a-f]{7}\S*( \S*NO_\S*)*', 'test', s)
        ta, tb = strip(com(a)), strip(com(b))
        ok = ra['booted'] and rb['booted'] and ta == tb and ra['p80'] == rb['p80'] and not bda and not blk and not cm and ra['b413'] == rb['b413'] == 639
        check('B1 %s 640 KB, CMOS %s: COM1 text, checkpoints, CMOS, BDA and block as with the fixed block' % (bd, what), ok,
              '%d characters, text same %s, checkpoints same %s, BDA %s block %s CMOS %s' % (len(ta), ta == tb, ra['p80'] == rb['p80'], ['%02X' % i for i in bda[:8]], ['%03X' % i for i in blk[:8]], ['%02X' % i for i in cm]))
    n = sum(run(io, so, kb, cmos_valid())[1]['p80'][-1:] == ['F7'] for kb in SIZES[:-1])
    check('B2 %s RED %s: every size below 640 KB ends at F7h, as in 0.94' % (bd, OFF), n == 6, '%d of 6' % n)


def row_C(bd):
    img, syms = B(bd)
    def noreply(m): m.c_float = 0xFF
    def deaf(m): m.c_drop = True
    for what, f in (('absent (71h reads FFh)', noreply), ('there but takes no writes', deaf)):
        m, r = run(img, syms, 512, cmos_valid(), faults=(f,))
        okb, txt = block_ok(m, r, 512)
        check('C1 %s 512 KB, the CMOS chip %s: INT 19h reached, the block in the last KB' % (bd, what), r['booted'] and okb, 'end %s err %s %s' % (r['end'], r['err'], txt))


def row_D(bd):
    got = {}
    for d in ((), ('-DM19_NO_HOMEONLY',)):
        c = cmos_valid(); c[0x3B] |= 0x30; fix_sums(c)
        m, r = run(*B(bd, *d), 512, c)
        got[d] = r['c3b'] & 0x70, sorted({v for k, g, v in m.cmos_io if k == 'w' and g == 0x3B and v & 0x70 != 0x30}), r['booted']
    check('D1 %s: POST leaves CMOS 3Bh bits 6-4 as they were (30h)' % bd, got[()] == (0x30, [], True) and not m19_topcode(bd), got[()])
    check('D1 %s RED -DM19_NO_HOMEONLY: they hold the code of 512 KB (50h)' % bd, got[('-DM19_NO_HOMEONLY',)][0] == 0x50, got[('-DM19_NO_HOMEONLY',)])


def row_E(bd):
    img, syms = B(bd)
    for kind in ('alias', 'hold'):
        for kb in (256, 512):
            m, r = run(img, syms, kb, cmos_valid(), kind=kind); ok, txt = block_ok(m, r, kb)
            check('E1 %s %d KB, %s' % (bd, kb, {'alias': 'decoded again above the top', 'hold': 'the bus keeps the last word above the top'}[kind]), r['booted'] and ok, 'end %s err %s %s' % (r['end'], r['err'], txt))


def vrom(m, keep):
    """a video ROM that lowers 40:13 by `keep` KB: mov ax,40h / mov ds,ax / sub word [13h],keep / retf"""
    rom = bytearray(512); rom[:3] = b'\x55\xAA\x01'
    rom[3:15] = b'\xB8\x40\x00\x8E\xD8\x81\x2E\x13\x00' + keep.to_bytes(2, 'little') + b'\xCB'
    rom[511] = -sum(rom) & 255
    m.fake_vga = lambda: m.uc.mem_write(0xC0000, bytes(rom))


def row_F(bd):
    img, syms = B(bd)
    m, r = run(img, syms, 512, cmos_valid(), faults=(lambda m: m.stuck(511 * 1024, set=1),))
    check('F1 %s 512 KB with a stuck bit in the first word of the last KB: 448 KB used, no block in the bad KB' % bd, r['booted'] and r['b413'] == 447 and r['hdr'][:1] == [447] and r['home'] == 0x40, r)
    for kb in (64, 128, 192):
        m, r = run(img, syms, kb, cmos_valid())
        w = [x for x in m.cmos_io if x[0] == 'w']
        check('F2 %s %d KB: checkpoints 01 02 03 F6, no CMOS write' % (bd, kb), r['fatal'] and r['p80'] == ['01', '02', '03', 'F6'] and not w, '%s %s %s' % (r['p80'], r['end'], w[:3]))
    for kb in (256, 512):
        m, r = run(img, syms, kb, cmos_valid(), faults=(lambda m: vrom(m, 16),))
        check('F3 %s %d KB, a video ROM keeps 16 KB: INT 19h reached, 40:13 = %d, the block still in the last KB' % (bd, kb, kb - 17), r['booted'] and r['b413'] == kb - 17 and r['hdr'] == [kb - 1], r)
        m, r = run(img, syms, kb, cmos_valid(), faults=(lambda m: vrom(m, 127) if kb == 256 else vrom(m, 100),))
        check('F4 %s %d KB, a video ROM keeps %d KB: %s' % (bd, kb, 127 if kb == 256 else 100, 'exactly 128 KB is left, enough' if kb == 256 else 'enough is left'), r['booted'], r)


def row_F5(bd):
    m, r = run(*B(bd), 256, cmos_valid(), faults=(lambda m: vrom(m, 128),))        # 127 KB left
    t = com(m)
    check('F5 %s 256 KB, a video ROM keeps 128 KB (127 left): F7h, its serial line and the new text' % bd,
          r['fatal'] and r['p80'][-1:] == ['F7'] and 'POSTERR F7 F RAM-SM' in t and 'Memory fault at the top of base memory: system halted. Check the RAM.' in t and 'not 640 KB' not in t, '%s %r' % (r['p80'][-3:], t[-160:]))


def row_G(bd):
    if 'kbc_rdout' not in B(bd)[1]:
        return print('NOT-APPLICABLE G on %s: no 8042 port copy (ATLAS_KBC_RMW)' % bd)
    import test_m13_kbc as K
    def one(defs, kb, port):
        m = K.mk(B(bd, *defs), port=port, saved_speed=port >> 2 & 1)
        if kb < 640: m.uc.mem_unmap(kb * 1024, LOW - kb * 1024)
        # the harness maps the ROM writable, and then the zero block there works like RAM and hides the loss. A real EPROM drops the writes: so here
        m._romw = lambda *a: FM._romw(m, *a); m.rom_writes = []
        m.uc.hook_add(UC_HOOK_MEM_WRITE_PROT, m._romw); m.uc.mem_protect(0xF0000, 0x10000, UC_PROT_READ | UC_PROT_EXEC)
        out = []
        for warm in (False, True):
            if warm:
                m.uc.mem_write(0x472, b'\x34\x12'); m.kbc_status |= 4
            m.d1.clear(); m.log.clear()
            K.post(m)
            blk = (kb - 1) * 1024
            out.append((m.reached and m.mem(blk, 4) == b'ATLP', m.mem(blk + P['KBC_OUT'], 1)[0], all((v ^ port) & 4 == 0 for v in m.d1), len(m.d1), m.log.count(('cmd', 0xD0))))
        return out
    for kb in (256, 640):
        for port in (0x4D, 0x49):
            g = one((), kb, port)
            check('G1 %s %d KB, port %02Xh: cold and warm, the 8042 port is read once (D0h), the copy %02Xh is in the block, every D1h write keeps bit 2 (the speed)' % (bd, kb, port, K.sanitized(port)),
                  all(a and c == K.sanitized(port) and s and n and d0 == 1 for a, c, s, n, d0 in g), g)
    g = one(('-DM19_NO_EARLYBLK',), 256, 0x4D)
    check('G1 %s RED -DM19_NO_EARLYBLK: a cold start reads the port again and again' % bd, g[0][4] > 1, g)


def row_H(bd):
    img, syms = B(bd)
    for kb in (256, 512):
        m = B1M(img, syms, cmos_b1(), ram_kb=2048)
        m.uc.mem_unmap(kb * 1024, LOW - kb * 1024)
        for n in [n for n in ('mon_window', 'post_setup_hook') if n in syms]: m.uc.mem_write(0xF0000 + syms[n], b'\xC3')
        m.add_card(0x3D4)
        cs, ip = m.boot(0xF0000 + syms['int19'], max_insn=80_000_000, max_resets=40)
        up = (cs << 4) + ip == 0xF0000 + syms['int19']
        ax = lambda r: r['ax'] if isinstance(r, dict) else r
        def call(n, **k):
            m.int(n, max_insn=4_000_000, **k)
            return m.uc.reg_read(UC_X86_REG_AX), m.uc.reg_read(UC_X86_REG_EFLAGS) & 1
        i12, e88 = call(0x12)[0], call(0x15, ax=0x8800)[0]
        c1, cf = call(0x15, ax=0xC100)
        src = (kb - 1) * 1024 - 0x400; pat = bytes((i * 5 + 1) & 255 for i in range(0x400))
        m.uc.mem_write(src, pat)
        def mv(a, b):
            d = lambda p: b'\xFF\xFF' + p.to_bytes(3, 'little') + b'\x93\0\0'
            m.uc.mem_write(0x20000, bytes(16) + d(a) + d(b) + bytes(16))
            m.reset_req = False
            seg = rd(m, 0x15 * 4 + 2)
            for r_, v in ((UC_X86_REG_SS, 0x30), (UC_X86_REG_SP, 0xFA), (UC_X86_REG_ES, 0x2000), (UC_X86_REG_SI, 0), (UC_X86_REG_CX, 0x200), (UC_X86_REG_AX, 0x8700), (UC_X86_REG_CS, seg)): m.uc.reg_write(r_, v)
            m.uc.mem_write(0x3FA, m.stub.to_bytes(2, 'little') + b'\x00\xF0\x02\x00')
            pc = seg * 16 + rd(m, 0x15 * 4)
            for _ in range(4):
                m.uc.emu_start(pc, 0xF0000 + m.stub, 0, 4_000_000)
                if not m.reset_req: break
                m.reset(); pc = 0xFFFF0
            return m.uc.reg_read(UC_X86_REG_AX) >> 8
        s1 = mv(src, 0x120000); s2 = mv(0x120000, 0x30000)
        check('H1 %s %d KB, 1 MB extended: INT 12h = %d, 88h = 1024, C1h refused (no EBDA), 87h copies the KB below the block up and back, the block untouched' % (bd, kb, kb - 1),
              up and i12 == kb - 1 and e88 == 1024 and cf and s1 == s2 == 0 and m.mem(0x30000, 0x400) == pat and m.mem((kb - 1) * 1024, 4) == b'ATLP',
              'INT 19h %s, 12h %d, 88h %d, C1h AX=%04X CF=%d, 87h %02X %02X' % (up, i12, e88, c1, cf, s1, s2))


def row_S(bd):
    if 'nmi_scan' not in B(bd)[1]:
        return print('NOT-APPLICABLE S on %s: no fault scan (ATLAS_NMI_LOCALISE)' % bd)
    import test_m15_b3 as N
    KB = 512; TOP = KB * 1024
    class Low(N.SM):
        """512 KB, and the board of the finding: a read above the top raises IOCHK when the check is on"""
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.above = 0
            self.uc.mem_unmap(TOP, LOW - TOP)
            self.uc.mem_map(TOP, LOW - TOP, UC_PROT_READ | UC_PROT_WRITE)      # open bus: reads FFh, the writes are put back
            self.uc.mem_write(TOP, b'\xFF' * (LOW - TOP))
            self.uc.hook_add(UC_HOOK_MEM_WRITE, self._dn, None, TOP, LOW - 1)
            self.uc.hook_add(UC_HOOK_MEM_READ, self._up, None, TOP, LOW - 1)
            self.lost, self.wild = [], 0
        def _dn(self, uc, t, a, n, v, u):
            self.lost.append((a, n)); self.wild += bool(getattr(self, 'in_scan', False))
        def _up(self, uc, t, a, n, v, u):
            for x, k in self.lost: uc.mem_write(x, b'\xFF' * k)
            self.lost = []
            if getattr(self, 'in_scan', False):
                self.above += 1
                if not self.p61w & 8: self.latch = True
    save, N.SM = N.SM, Low
    N.PRIV_PHYS = TOP - 0x400
    try:
        def scan(defs=(), **k): return N.run(defs, board=bd, **k)
        m = scan(fault=dict(lo=TOP - 0x400, hi=TOP, kind='io'))
        check('S1 %s 512 KB, fault in the last KB: block 7 +FC00h named, no read above the top' % bd, m.reached and 'at 0x7000:0000 (block 7) +FC00h' in m.text() and not m.above, '%d reads above; %r' % (m.above, m.text()[-120:]))
        m = scan()
        check('S2 %s 512 KB, no fault: "not localised", no read above the top, the scan writes only its own places' % bd, m.reached and 'scan not localised' in m.text() and not m.above and not m.wr_bad and m.fatal,
              '%d reads above, stray writes %s; %r' % (m.above, ['%05X' % a for a in m.wr_bad[:4]], m.text()[-120:]))
        m = scan(('-DM19_NO_SCANTOP',))
        check('S2 %s RED -DM19_NO_SCANTOP: it reads above the top and names a block that is not there' % bd, m.above and '(block 8)' in m.text(), '%d reads above; %r' % (m.above, m.text()[-120:]))
        for d in ((), ('-DBUG_M19_SCANPHYS',)):
            m = scan(d, fault=dict(lo=0x115400, hi=0x115800, kind='io'))
            piece = m.mem(TOP - 0x400 + 0x240, 0x100) == m.mem(0x115400, 0x100)
            ok = 'at 0x110000 (block 17) +5400h' in m.text() and piece and not m.wild
            check('S3 %s 512 KB, fault in extended memory: block 17 +5400h named, the piece read is in the block%s' % (bd, ' RED %s: it goes to 9FE40h' % d[0][2:] if d else ''), ok != bool(d), 'piece in the block %s, writes above the top %d; %r' % (piece, m.wild, m.text()[-100:]))
    finally:
        N.SM = save


def main():
    for bd in BOARDS:
        if not m19_basemem(bd):
            print('COULD-NOT-RUN %s does not build M19_BASEMEM. Not a pass.' % bd); return 2
        for n, f in sorted((k[4:], v) for k, v in globals().items() if k.startswith('row_')):
            if not ONLY or n in ONLY: f(bd)
        B(bd); build((), board=bd)                    # leave the build directory as the plain build makes it
    if not tally: print('COULD-NOT-RUN no row ran'); return 2
    print('%d passed, %d failed, 0 could not run (boards %s)' % (tally['PASS'], tally['FAIL'], ', '.join(BOARDS)))
    return 1 if tally['FAIL'] else 0


if __name__ == '__main__':
    sys.exit(main())
