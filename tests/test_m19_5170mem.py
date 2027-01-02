# SPDX-License-Identifier: MIT
"""M19: base memory below 640 KB on the IBM 5170, under Unicorn. The design is described at the top of src/core/basemem.asm.
Usage: python tests/test_m19_5170mem.py [-D...]   (board ibm5170; M19MEM_BOARD overrides it for a look at another board)
Base memory of a given size is modelled as test_m9d2 C1 does: the RAM above it is unmapped, so it reads as open bus (FFh) and writes vanish.
Checks B1-B5 of the design note; B6 (Setup keeps the bits), B7 (NMI) and B9 (other boards byte-identical, tools/m16_identity.py) follow in their own commits.
Written first (2026-11-05): before the change every size below 640 KB halts, so B1-B5 fail there.  Logic only: not iron, not 86Box.
2026-11-06 (trial finding T10): on a board whose build has no M19_BASEMEM (pb686, 86box-neat, or -DM19_NO_5170MEM) B0-B7 are NOT APPLICABLE and N0-N2 check
the fixed block there instead (no locator in the image, POST leaves the CMOS code alone, every base below 640 KB halts); B0 and N0 check the image against the profile."""
import sys, os, pathlib; sys.path.insert(0, 'tests')
from harness import *
from priv import PRIV_KB, PRIV_PHYS, m19_basemem, m19_topcode, m19_labels, m19_lookup, m19_home
HOME = m19_home()      # F-5170-PRIVLOC (2026-11-07): the RAM home the run-time locator reads (None on a source without one)

defs = tuple(a for a in sys.argv[1:] if a.startswith('-D'))
board = os.environ.get('M19MEM_BOARD', 'ibm5170')
img, syms = build(defs, out='build/%s/test-m19mem.bin' % board, board=board)
fin = 0xF0000 + syms['int19']
TOPS = list(range(256, 641, 64))          # the seven legal tops, derived, not typed
assert len(TOPS) == 7
SIG = bytes([0x41, 0x54, 0x4C, 0x50]); SIGC = bytes(b ^ 0xFF for b in SIG)
tally = {'PASS': 0, 'FAIL': 0}

def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('%s %s | %s' % ('PASS' if ok else 'FAIL', name, msg), flush=True)

def rd(m, a, n=2): return int.from_bytes(m.mem(a, n), 'little')
def code_of(top): return (top - 192) // 64     # 256 -> 1 ... 640 -> 7 (design note section 1)
TOPC = m19_topcode(board, defs)    # v0.95: the pb686 and the 86box-neat find the block without CMOS and do not write the code there at all
def want(top, was=0): return code_of(top) if TOPC else was      # 3Bh bits 6-4 after POST: the code, or on those two boards what was there before
WR = '' if TOPC else ' (this board leaves these CMOS bits alone)'
def R(m, r): return m.uc.reg_read(r)

def go(m, n, until=None, ip=None, cs=0xF000, flags=2, max_insn=4_000_000, **regs):
    """call INT n as test_m9d2's go() does (copied from it, 2026-11-05): an IRET frame at 0030:00FA returning to the free stub"""
    uc = m.uc
    if ip is None: ip = m.stub
    if until is None: until = 0xF0000 + ip
    for r, v in (('ax', 0), ('bx', 0), ('cx', 0), ('dx', 0), ('si', 0), ('di', 0), ('bp', 0), ('es', 0), ('ds', 0x40)):
        regs.setdefault(r, v)
    for r, k in (('ax', UC_X86_REG_AX), ('bx', UC_X86_REG_BX), ('cx', UC_X86_REG_CX), ('dx', UC_X86_REG_DX), ('si', UC_X86_REG_SI),
                 ('di', UC_X86_REG_DI), ('bp', UC_X86_REG_BP), ('es', UC_X86_REG_ES), ('ds', UC_X86_REG_DS)):
        uc.reg_write(k, regs[r])
    uc.reg_write(UC_X86_REG_SS, 0x30); uc.reg_write(UC_X86_REG_SP, 0xFA)
    uc.mem_write(0x3FA, ip.to_bytes(2, 'little') + cs.to_bytes(2, 'little') + flags.to_bytes(2, 'little'))
    off, seg = rd(m, n * 4), rd(m, n * 4 + 2)
    uc.reg_write(UC_X86_REG_CS, seg)
    m.reset_req = False
    pc = (seg << 4) + off
    while True:
        uc.emu_start(pc, until, 0, max_insn)
        if m.reset_req:
            m.reset(); pc = 0xFFFF0; m.reset_req = False; continue
        break
    return {k: R(m, v) for k, v in (('ax', UC_X86_REG_AX), ('fl', UC_X86_REG_EFLAGS))}

def mk(base_kb, cmos=None):
    m = Machine(img, syms, cmos if cmos is not None else cmos_default(), ram_kb=1024)
    if base_kb < 640:
        lo = base_kb * 1024
        m.uc.mem_unmap(lo, 0xA0000 - lo)  # base RAM ends at base_kb: the rest of 0-9FFFFh is open bus
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    m.add_card(0x3D4)
    return m

def post(base_kb, cmos=None, max_insn=12_000_000):
    m = mk(base_kb, cmos)
    try:
        cs, ip = m.boot(fin, max_insn=max_insn, max_resets=6)
    except Exception as e:                # an unmodelled stop is reported, never a pass
        return m, None, repr(e)[:80]
    return m, (cs, ip) == (0xF000, syms['int19']), '%X:%X' % (cs, ip)

def sums_ok(c):
    d = bytearray(c); fix_sums(d)
    return d[0x2E:0x30] == c[0x2E:0x30] and d[0x3E:0x40] == c[0x3E:0x40]

def state(m, top):
    c = m.cmos
    blk = (top - 1) * 1024
    h = bytes(m.mem(blk, 8))
    return dict(b413=rd(m, 0x413), c1516=c[0x15] | c[0x16] << 8, hdr=(h[:4] == SIG and h[4:8] == SIGC),
                code=(c[0x3B] >> 4) & 7, sums=sums_ok(c), b40e=rd(m, 0x40E))

# ======================================================================= which design this build has (trial finding T10, 2026-11-06)
# tools/m16_test.py premerge runs this suite on every board. B1-B7 hold only for a build with M19_BASEMEM (priv.inc: the profile's ATLAS_BASE_LOCATE and not
# -DM19_NO_5170MEM; tests/priv.py m19_basemem reads it from the profile and the defs, not from the image). On any other build the block is the constant one
# at PRIV_PHYS, so N0-N2 check that instead, and B1-B7 are printed as NOT APPLICABLE, which is never counted as a PASS.
M19 = m19_basemem(board, defs)
LK = m19_lookup()
_labs = [l for l in m19_labels() if l in syms]
if not M19:
    check('N0 %s (defs %s) does not build M19_BASEMEM, and the image has none of the basemem.asm labels %s' % (board, defs, ' '.join(m19_labels())), not _labs, 'labels in the image: %s' % _labs)
    stale = cmos_default(); stale[LK['index']] = (stale[LK['index']] & ~LK['mask'] & 0xFF) | (code_of(512) << LK['shift']); fix_sums(stale)
    m, reached, at = post(640, stale)
    c = m.cmos; h = bytes(m.mem(PRIV_PHYS, 8))
    s = dict(b413=rd(m, 0x413), c1516=c[0x15] | c[0x16] << 8, hdr=(h[:4] == SIG and h[4:8] == SIGC), code=(c[LK['index']] & LK['mask']) >> LK['shift'], sums=sums_ok(c), b40e=rd(m, 0x40E)) if reached else {}
    check('N1 640 KB base, CMOS %02Xh holding the code %d: POST reaches INT 19h, 40:13 = %d, CMOS 15h/16h one more (installed), the block header at PRIV_PHYS %05Xh, the code left as it was (POST does not write it here), both checksums valid, 40:0E = 0'
          % (LK['index'], code_of(512), PRIV_KB, PRIV_PHYS), bool(reached) and s['b413'] == PRIV_KB and s['c1516'] == PRIV_KB + 1 and s['hdr'] and s['code'] == code_of(512) and s['sums'] and s['b40e'] == 0,
          'at=%s %s' % (at, s))
    for kb in TOPS[:-1] + [600]:
        m, reached, at = post(kb)
        ip = int(at.split(':')[1], 16) if reached is False else -1
        check('N2 %d KB base (legal on a build with M19_BASEMEM, not here): POST stops in post_fatal (the F7 halt) before INT 19h, with 40:13 = %d, the measured size' % (kb, kb),
              reached is False and syms['post_fatal'] <= ip < syms['post_fatal'] + 0x90 and rd(m, 0x413) == kb, 'at=%s (post_fatal %04X) 40:13=%d' % (at, syms['post_fatal'], rd(m, 0x413)))
    print('NOT-APPLICABLE B1-B7 (the M19 design, src/core/basemem.asm) on %s: this build has no M19_BASEMEM (N0), so its block is the constant one and there is no '
          'code or locator to check. Not run, not counted as a PASS.' % board)
    print('%d passed, %d failed, 7 groups not applicable (board %s, defs %s)' % (tally['PASS'], tally['FAIL'], board, defs))
    sys.exit(1 if tally['FAIL'] else 0)
check('B0 %s (defs %s) builds M19_BASEMEM, and the image has every basemem.asm label %s' % (board, defs, ' '.join(m19_labels(board, defs))), _labs == m19_labels(board, defs), 'labels in the image: %s' % _labs)

# ======================================================================= B1: every legal top, cold
for top in TOPS:
    m, reached, at = post(top)
    s = state(m, top) if reached else {}
    ok = bool(reached) and s['b413'] == top - 1 and s['c1516'] == top and s['hdr'] and s['code'] == want(top) and s['sums'] and s['b40e'] == 0
    check('B1 %d KB base: POST reaches INT 19h; 40:13 = %d, CMOS 15h/16h one more (installed); the block header at %05Xh; 3Bh bits 6-4 = %d; both checksums valid; 40:0E = 0'
          % (top, top - 1, (top - 1) * 1024, want(top)), ok, 'at=%s %s' % (at, s))

# ======================================================================= B2: below 256 KB halts; a size between steps rounds down
for kb in (128, 192):
    m, reached, at = post(kb)
    check('B2 %d KB base (below the 256 KB minimum): POST halts before INT 19h' % kb, reached is False, 'at=%s 40:13=%d' % (at, rd(m, 0x413)))
m, reached, at = post(600)
s = state(m, 576) if reached else {}
check('B2 600 KB base (not a 64 KB step): POST reaches INT 19h with the top rounded down to 576 (40:13 = 575, the block at 575 KB, code %d)' % want(576),
      bool(reached) and s['b413'] == 575 and s['hdr'] and s['code'] == want(576), 'at=%s %s' % (at, s))

# ======================================================================= B3: POST writes the code on every boot, cold (stale CMOS) and warm
stale = cmos_default(); stale[0x3B] = (stale[0x3B] & 0x8F) | (code_of(640) << 4); fix_sums(stale)
m, reached, at = post(512, stale)
s = state(m, 512) if reached else {}
check('B3 cold boot on 512 KB with a stale code for 640 in 3Bh: it holds %d after POST%s' % (want(512, code_of(640)), WR), bool(reached) and s['hdr'] and s['code'] == want(512, code_of(640)) and s['sums'], 'at=%s %s' % (at, s))
if reached:
    m.cmos[0x3B] = (m.cmos[0x3B] & 0x8F) | (code_of(384) << 4); fix_sums(m.cmos)
    m.uc.mem_write(0x472, (0x1234).to_bytes(2, 'little'))      # the warm-boot flag
    try:
        cs, ip = m.boot(fin, max_insn=12_000_000, max_resets=6); r2 = (cs, ip) == (0xF000, syms['int19']); at2 = '%X:%X' % (cs, ip)
    except Exception as e:
        r2, at2 = None, repr(e)[:80]
    s2 = state(m, 512) if r2 else {}
    check('B3 warm boot after the code was changed to %d: it holds %d after POST%s, and the block is found' % (code_of(384), want(512, code_of(384)), WR), bool(r2) and s2['hdr'] and s2['code'] == want(512, code_of(384)) and s2['sums'], 'at=%s %s' % (at2, s2))
else:
    check('B3 warm boot after the code was changed: POST writes it again', False, 'the cold boot did not reach INT 19h, so the warm boot could not run (counted as FAIL here, not a pass)')

# ======================================================================= B4: a range reset (bad 3Eh/3Fh) still ends with the right code
bad = cmos_default(); fix_sums(bad); bad[0x3E] ^= 0x55
m, reached, at = post(448, bad, max_insn=60_000_000)   # a range reset turns the floppy step test on (3Dh bit 6, M17 FPS-1): its bounded IRQ 6 waits need ~5x the budget (measured 2026-11-05: the M19_NO_5170MEM build at 640 KB stops at 12M too, reaches INT 19h at 60M)
s = state(m, 448) if reached else {}
check('B4 448 KB, Atlas range checksum bad (range reset by POST): code %d and valid sums after POST' % want(448), bool(reached) and s['code'] == want(448) and s['sums'], 'at=%s %s' % (at, s))

# ======================================================================= B5: a corrupt code after POST never writes RAM outside the true block
TOP = 512
m, reached, at = post(TOP)
if not reached:
    check('B5 corrupt code after POST, 512 KB: no RAM write outside the true block', False, 'POST did not reach INT 19h (at=%s), so the corrupt cases could not run (FAIL, not a pass)' % at)
else:
    blk = (TOP - 1) * 1024
    good = m.cmos[0x3B]
    hdr0 = bytes(m.mem(blk, 8))
    for v in range(8):
        for hdr_ok in (True, False):
            if v == code_of(TOP) and hdr_ok: continue          # the one good case
            m.cmos[0x3B] = (good & 0x8F) | (v << 4); fix_sums(m.cmos)
            if HOME is not None: m.uc.mem_write(HOME, bytes([v << 4]))     # F-5170-PRIVLOC (2026-11-07): the run-time locator reads the RAM home, so B5 corrupts it too
            if not hdr_ok: m.uc.mem_write(blk, bytes(8))
            lo = bytes(m.mem(0x500, blk - 0x500))              # all base RAM below the block, after the BDA
            wild = []                                          # every write made into base RAM outside the true block (a write of the value already there counts too)
            hk = m.uc.hook_add(UC_HOOK_MEM_WRITE, lambda uc, acc, a, sz, v, ud: wild.append(a) if not (blk <= a < blk + 0x400) else None, None, 0x500, TOP * 1024 - 1)
            err = ''
            try:
                go(m, 0x16, ax=0x0100)
                go(m, 0x13, ax=0x0100, dx=0x0080)                # the fixed-disk path: its exit writes HD_CUR (M18 FD-13)
                go(m, 0x13, ax=0x0100, dx=0x0000)
                for _ in range(20): go(m, 0x08)
            except Exception as e:
                err = repr(e)[:60]
            m.uc.hook_del(hk)
            after = bytes(m.mem(0x500, blk - 0x500))
            diff = [i + 0x500 for i in range(len(lo)) if lo[i] != after[i]]
            check('B5 code %d, header %s: INT 16h, INT 13h (80h and 00h) and 20 ticks make no write into base RAM outside the true block (500h up)' % (v, 'good' if hdr_ok else 'bad'),
                  not err and not diff and not wild, 'err=%s changed=%d writes=%d first=%s' % (err, len(diff), len(wild), ['%05X' % a for a in (wild or diff)[:4]]))
            m.uc.mem_write(blk, hdr0)
    m.cmos[0x3B] = good; fix_sums(m.cmos)
    if HOME is not None: m.uc.mem_write(HOME, bytes([good & 0x70]))

# ======================================================================= B6: a Setup save and Load defaults keep 3Bh bits 6-4 (the routines Setup calls, driven directly)
def near(m, sym, max_insn=4_000_000):
    """call the near routine `sym` with a return to the free stub (SS:SP = 0030:00FC), DS = 40h, ES = 0"""
    uc = m.uc
    uc.reg_write(UC_X86_REG_SS, 0x30); uc.reg_write(UC_X86_REG_SP, 0xFC)
    uc.mem_write(0x3FC, m.stub.to_bytes(2, 'little'))
    uc.reg_write(UC_X86_REG_DS, 0x40); uc.reg_write(UC_X86_REG_ES, 0); uc.reg_write(UC_X86_REG_CS, 0xF000)
    uc.emu_start(0xF0000 + syms[sym], 0xF0000 + m.stub, 0, max_insn)
SHB = 0x800                                     # src/core/cmos.asm SHB: the shadow of CMOS 00h-3Fh at 0:0800
m, reached, at = post(512)
if not reached:
    check('B6 a save and Load defaults keep 3Bh bits 6-4', False, 'POST did not reach INT 19h (at=%s): could not run (FAIL, not a pass)' % at)
else:
    for name, seq in (('a save (cmos_commit) of the shadow as read', ('cmos_commit',)), ('Load defaults then a save (cmos_defaults, cmos_commit)', ('cmos_defaults', 'cmos_commit'))):
        m.uc.mem_write(SHB, bytes(m.cmos[:0x40]))
        err = ''
        try:
            for s in seq: near(m, s)
        except Exception as e:
            err = repr(e)[:60]
        s = state(m, 512)
        check('B6 %s keeps 3Bh bits 6-4 = %d with both checksums valid' % (name, want(512)), not err and s['code'] == want(512) and s['sums'], 'err=%s %s' % (err, s))

# ======================================================================= B7: NMI after a block access: the access leaves port 70h alone, good locator or fallback
# Superseded 2026-11-07 (F-5170-PRIVLOC): B7 asked that a block access after POST leave 70h with NMI unmasked on a good CMOS and masked on the
# fallback, because priv_loc read CMOS 3Bh on every access. The owner's ruling: nothing touches 70h at run time. B7 now asks that the access make no OUT 70h at
# all, with the right code and with code 0 (both in CMOS and in the RAM home), so a program's index and NMI mask survive it. The last 70h byte is still shown.
class M70(Machine):
    """the harness keeps only the index of a 70h write; this keeps the whole byte (bit 7 = NMI masked) and counts the writes"""
    n70 = 0
    def _out(self, uc, port, size, val, ud):
        if port == 0x70: self.p70 = val & 255; self.n70 += 1
        return super()._out(uc, port, size, val, ud)
m = M70(img, syms, cmos_default(), ram_kb=1024)
m.uc.mem_unmap(512 * 1024, 0xA0000 - 512 * 1024)
if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3])); m.add_card(0x3D4)
cs, ip = m.boot(fin, max_insn=12_000_000, max_resets=6)
if (cs, ip) != (0xF000, syms['int19']) or 'priv_loc' not in syms:
    check('B7 NMI after a block access', False, 'POST did not reach INT 19h (at=%X:%X) or the build has no priv_loc: could not run (FAIL, not a pass)' % (cs, ip))
else:
    calls = []
    a = 0xF0000 + syms['priv_loc']
    hk = m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: calls.append(ad), None, a, a)
    good = m.cmos[0x3B]
    hgood = bytes(m.mem(HOME, 1)) if HOME is not None else None
    w0 = m.n70
    go(m, 0x13, ax=0x0100, dx=0x0080)
    n1, p1, w1 = len(calls), m.p70, m.n70 - w0
    m.cmos[0x3B] = good & 0x8F; fix_sums(m.cmos)          # code 0: every access takes the zero block
    if HOME is not None: m.uc.mem_write(HOME, bytes(1))
    w0 = m.n70
    go(m, 0x13, ax=0x0100, dx=0x0080)
    n2, p2, w2 = len(calls) - n1, m.p70, m.n70 - w0
    m.cmos[0x3B] = good; fix_sums(m.cmos)
    if HOME is not None: m.uc.mem_write(HOME, hgood)
    m.uc.hook_del(hk)
    check('B7 good locator, after POST: INT 13h (80h) locates the block (%d calls) and writes port 70h %d times (must be 0)' % (n1, w1), n1 > 0 and w1 == 0, 'last 70h byte %s' % (p1 if p1 is None else '%02X' % p1))
    check('B7 code 0 (fallback): INT 13h (80h) locates (%d calls) and writes port 70h %d times (must be 0)' % (n2, w2), n2 > 0 and w2 == 0, 'last 70h byte %s' % (p2 if p2 is None else '%02X' % p2))

print('%d passed, %d failed (board %s, defs %s)' % (tally['PASS'], tally['FAIL'], board, defs))
sys.exit(1 if tally['FAIL'] else 0)
