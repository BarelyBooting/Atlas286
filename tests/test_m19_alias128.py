# SPDX-License-Identifier: MIT
"""F-5170-ALIAS128 (provisional name, 2026-11-06): a 128 KB board must reach the RAM-SM fatal check, and nothing after sizing may write the IVT or POST's stack
except POST's own IVT build and stack work.  Evidence U (Unicorn): a model of the CPU and of RAM; no timing; NOT iron, NOT 86Box.
    python tests/test_m19_alias128.py [-D...]      exit 0 all PASS, 1 a FAIL (or a RED not caught), 2 COULD-NOT-RUN only

THE FAULT.  On a build with M19_BASEMEM (the ibm5170 profile), sizing a 128 KB board leaves 40:13 = 128 (post.asm .keepsz: below 256 KB the measured size, so
POST halts after the banner).  priv_create then zeroes 1 KB at 40:13 * 64 = 2000:0000 and writes the 'ATLP' header there.  On a board that decodes modulo 128 KB
that is physical 0000h-03FFh: the IVT and POST's stack (0030:0100 down) are wiped, priv_create's RET pops 0000h, and POST runs off to F000:0000 without reaching
the fatal check.  pb686 on the same board reaches post_fatal (checkpoint F7h).  By design (src/core/basemem.asm): on ibm5170 a base of 256 or
512 KB does NOT halt, and 40:13 = top - 1; that must hold after the fix.

THE MODEL.  A B1M (tests/memmodel.py: poisoned RAM, 8042, A20) with mon_window and post_setup_hook patched to RET (as test_m19_5170mem), Quick POST CMOS (cmos_b1):
  alias  one 128 KB host buffer mapped (uc.mem_map_ptr) at 0, 128 KB, 256 KB ... up to A0000h: a decoder that ignores the address lines above 128 KB
  open   N KB of RAM, nothing mapped from N KB to A0000h (open bus: reads FFh, writes dropped)
A write hook covers every guest address whose PHYSICAL cell is 0000h-03FFh (the cell is the address modulo 128 KB on the alias board).  "After sizing" starts at
port 80h checkpoint 08h (IVT + BDA), the first one after the probe loop.

WHAT IS ALLOWED, derived per board from that board's own 256 KB open control run (never a typed list):
  W  the CS:IPs that wrote physical 0000h-03FFh after checkpoint 08h in the control: POST's IVT build, its vector installs, and the stack work of shared code;
  S  a write whose guest address is in the control's stack window, SS*16 up to SS*16+SP sampled at checkpoint 08h (POST's stack): the stack work of code the
     control never ran (the fatal path's post_say);
  and in both cases the guest address must BE the cell: a write that lands on 0000h-03FFh through the alias (guest address 128 KB or more) is never POST's own.

ROWS (boards from tools/m16_test.py boards(), the live boards/ list; derived, not typed):
  A1  every board, 128 KB aliased: POST reaches post_fatal with checkpoint F7h (RAM-SM), INT 19h not reached, 40:13 = 128
  A2  every board, 128 KB aliased: no write after checkpoint 08h lands on physical 0000h-03FFh outside W and S
  B1  every board, 128 KB open (not aliased): as A1
  B2  every board, 128 KB open: as A2
  C1  boards with M19_BASEMEM (tests/priv.py m19_basemem: the profile, not the image), 256 KB open: INT 19h reached, 40:13 = 255, no F7h
  C2  the same, 512 KB open: INT 19h reached, 40:13 = 511, no F7h, and no write outside W and S (the 256 KB run is the reference, so it is not checked against itself)
  C1 and C2 are NOT APPLICABLE on a board without M19_BASEMEM: there a base below 640 KB halts by design (test_m19_5170mem N2, test_m17_basealias N2); printed,
  never counted as a PASS.
  E1  boards with M19_BASEMEM (2026-11-07): 255 KB of RAM (256 KB mapped, every read of the KB at 255 KB gives FFh, as open bus: Unicorn
      maps whole 4 KB pages), CMOS holding the code of a 256 KB top (the last boot's): sizing measures exactly 255 KB,
      so 40:13 = 255, which is also the 40:13 of a legal 256 KB top. POST reaches post_fatal with checkpoint F7h, INT 19h not reached, and nothing after checkpoint
      08h writes at or above 255 KB (3FC00h, up to A0000h, RAM or open bus)
  E2  the same on 256 KB of RAM whose last KB fails the probe (tests/memmodel.py stuck: bit 0 of 3FC00h reads 1, so 0A55Ah reads back wrong): sizing measures 255 KB,
      and the KB that failed must not become the private block (before the fix priv_create writes its header there, the stale code finds it, and POST boots)
  E1 and E2 are NOT APPLICABLE without M19_BASEMEM, like C1 and C2 (there the block is the constant one, written at 639 KB on every board size).
  R1  RED, only when no -D is given and the board has M19_BASEMEM: the build with -DM19_NO_ALIAS128FIX (the fix compiled out) FAILS A1 or A2 on the 128 KB alias board
  R2  RED, the same condition: -DM19_NO_ALIAS128FIX FAILS E1 or E2 (the 255 KB edge shares the ALIAS128 switch: provisional, review pending)
This suite runs every board in boards/ (R-DER: the list comes from boards()); it skips none.

2026-12-21, F-5170-FLOOR.  A board with M19_BASEMEM now halts below 256 KB right after the first stack exists (checkpoint F6h, RAM-LO), long before priv_create,
so in its default build the guard under M19_NO_ALIAS128FIX is never reached and cannot be told apart from its absence (tests/test_m20_floor.py P1 shows that).
On such a board the rows A, B, E, R1 and R2 above are therefore run on the build WITH THE FLOOR COMPILED OUT (-DBUG_M20_NO_FLOOR added to the defs given): that
is the only build in which the guard decides anything, and what the rows say about it is unchanged.  The C controls run on that build too.  One row is new:
  D1  boards with M19_BASEMEM, the build as given (floor in): 128 KB aliased, 128 KB open and both 255 KB edges halt with F6h as the last checkpoint,
      INT 19h not reached, and never reach checkpoint 08h (nothing after sizing ran at all)
The guard is DEFENSIVE HARDENING: no board that decodes its base RAM modulo 128 KB is on record; the fault is modelled here, never observed.
"""
import sys, os, ctypes, collections, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
os.chdir(ROOT)
sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'tools')]
os.environ.pop('ATLAS_NASM_DEFS', None)
from harness import *
from memmodel import B1M, cmos_b1, POISON
from priv import m19_basemem, m19_lookup
import m16_test as M

defs = tuple(a for a in sys.argv[1:] if a.startswith('-D'))
LOW = 0xA0000
ALIAS_KB = 128
FIX_OFF = '-DM19_NO_ALIAS128FIX'
NO_FLOOR = '-DBUG_M20_NO_FLOOR'
tally = collections.Counter()
NA = []


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('%s %s | %s' % ('PASS' if ok else 'FAIL', name, str(msg)[:600]), flush=True)


class Board(B1M):
    def __init__(self, img, syms, kind, kb, cmos=None, watch=None):
        super().__init__(img, syms, cmos if cmos is not None else cmos_b1(), ram_kb=1024)
        uc = self.uc
        self.size = kb * 1024
        self.kind = kind
        self.buf = None
        if kind == 'alias':
            uc.mem_unmap(0, LOW)
            self.buf = ctypes.create_string_buffer(POISON[:self.size], self.size)
            for base in range(0, LOW, self.size):
                uc.mem_map_ptr(base, min(self.size, LOW - base), UC_PROT_ALL, ctypes.addressof(self.buf))
            self.cell = lambda a: a % self.size
            spans = [(base, base + 0x3FF) for base in range(0, LOW, self.size)]
        elif kind == 'open':
            if self.size < LOW:
                uc.mem_unmap(self.size, LOW - self.size)
            self.cell = lambda a: a
            spans = [(0, 0x3FF)]
        else:
            raise ValueError(kind)
        if 'mon_window' in syms: uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
        uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
        self.add_card(0x3D4)
        self.after08 = False
        self.stack0 = None                 # (SS, SP) at checkpoint 08h
        self.writes = []                   # (CS:IP linear, guest, cell, size, SS, SP) after checkpoint 08h, cell < 400h
        self.hit = set()
        for lo, hi in spans:
            uc.hook_add(UC_HOOK_MEM_WRITE, self._w, None, lo, hi)
        self.high = set()                  # the 255 KB edge: guest addresses in `watch` (lo, hi) written after checkpoint 08h, RAM or open bus
        self.watch = watch
        if watch:
            for t in (UC_HOOK_MEM_WRITE, UC_HOOK_MEM_WRITE_UNMAPPED):
                uc.hook_add(t, self._hi, None, watch[0], watch[1] - 1)
        self.allowed = None                # (W, (lo, hi)) when stray writes are to be stopped early
        self.strays = 0
        self.stops = {}
        for n in ('post_fatal', 'int19'):
            a = 0xF0000 + syms[n]
            self.stops[a] = n
            uc.hook_add(UC_HOOK_CODE, self._stop, n, a, a)

    def _out(self, uc, port, size, val, ud):
        if port == 0x80 and (val & 255) == 0x08 and not self.after08:
            self.after08 = True
            self.stack0 = (uc.reg_read(UC_X86_REG_SS), uc.reg_read(UC_X86_REG_SP))
        return super()._out(uc, port, size, val, ud)

    def _w(self, uc, access, addr, size, value, ud):
        if not self.after08: return
        c = self.cell(addr)
        if c >= 0x400: return
        cs, ip = uc.reg_read(UC_X86_REG_CS), uc.reg_read(UC_X86_REG_EIP)
        rec = ((cs << 4) + ip, addr, c, size, uc.reg_read(UC_X86_REG_SS), uc.reg_read(UC_X86_REG_SP))
        self.writes.append(rec)
        if self.allowed is not None and not ok_write(rec, *self.allowed):
            self.strays += 1
            if self.strays >= 64: uc.emu_stop()      # enough evidence: the IVT is being overwritten

    def _hi(self, uc, access, addr, size, value, ud):
        if self.after08 and self.watch[0] <= addr < self.watch[1]: self.high.add(addr)
        return True

    def _stop(self, uc, addr, sz, name):
        self.hit.add(name)
        uc.emu_stop()


def ok_write(rec, W, win):
    at, guest, cell, size, ss, sp = rec
    if guest != cell: return False                    # landed on 0000h-03FFh through the alias
    if at in W: return True
    return win[0] <= guest < win[1]


def post(img, syms, kind, kb, allowed=None, max_insn=60_000_000, cmos=None, faults=(), watch=None):
    m = Board(img, syms, kind, kb, cmos, watch)
    m.allowed = allowed
    for f in faults: f(m)
    err = None
    try:
        cs, ip = m.boot(0xF0000 + syms['int19'], max_insn=max_insn, max_resets=8)
    except Exception as e:                            # an unmodelled stop is reported, never a pass
        err = repr(e)[:120]
    cs, ip = m.uc.reg_read(UC_X86_REG_CS), m.uc.reg_read(UC_X86_REG_EIP)
    end = '%04X:%04X' % (cs, ip)
    if err is None and (cs << 4) + ip == 0xF0000 + syms['int19']:
        m.hit.add('int19')                            # boot() stops AT int19 (its `until`), before the code hook there can fire
    b413 = int.from_bytes(bytes(m.uc.mem_read(0x413, 2)), 'little')
    return m, dict(end=end, err=err, b413=b413, p80=' '.join('%02X' % v for v in m.p80), hit=sorted(m.hit))


def reference(img, syms):
    """the 256 KB open control: W (writer CS:IPs after 08h on 0000h-03FFh) and the stack window"""
    m, r = post(img, syms, 'open', 256)
    if not m.after08 or m.stack0 is None:
        return None, r
    ss, sp = m.stack0
    W = {w[0] for w in m.writes}
    return (W, (ss << 4, (ss << 4) + sp)), r


def strays(m, allowed):
    bad = [w for w in m.writes if not ok_write(w, *allowed)]
    groups = collections.OrderedDict()
    for at, guest, cell, size, ss, sp in bad:
        g = groups.setdefault(at, [0, guest, guest, cell, cell])
        g[0] += 1; g[2] = guest; g[4] = cell
    return bad, ', '.join('F000:%04X n=%d guest %05X-%05X cell %04X-%04X' % (at - 0xF0000 if at >= 0xF0000 else at, n, a1, a2, c1, c2)
                          for at, (n, a1, a2, c1, c2) in list(groups.items())[:8])


def fatal_ok(r, kb):
    return 'post_fatal' in r['hit'] and 'int19' not in r['hit'] and r['p80'].split()[-1:] == ['F7'] and r['b413'] == kb and r['err'] is None


def small(board, img, syms, allowed, kind, tag, quiet=False):
    """rows A1/A2 (kind alias) or B1/B2 (kind open) at 128 KB; returns (fatal reached, no stray)"""
    m, r = post(img, syms, kind, ALIAS_KB, allowed)
    f = fatal_ok(r, ALIAS_KB)
    bad, txt = strays(m, allowed)
    if not quiet:
        check('%s1 %s %d KB %s: POST reaches post_fatal with checkpoint F7h (RAM-SM), INT 19h not reached, 40:13 = %d' % (tag, board, ALIAS_KB, kind, ALIAS_KB), f,
              'end %s err %s 40:13=%d hit %s checkpoints %s' % (r['end'], r['err'], r['b413'], r['hit'], r['p80']))
        check('%s2 %s %d KB %s: no write after checkpoint 08h on physical 0000h-03FFh outside POST\'s own IVT and stack work (%d writes there, W from the 256 KB control)'
              % (tag, board, ALIAS_KB, kind, len(m.writes)), not bad, '%d stray: %s' % (len(bad), txt))
    return f, not bad, r, len(bad), txt


EDGE_KB = 255           # sizing that measures exactly 255 KB, the KB below the lowest legal top (256), so 40:13 = 255 = the 40:13 of a 256 KB top


def stale_cmos():
    """Quick POST CMOS (cmos_b1) holding the code of a 256 KB top in the locator's bits, as the last boot of a 256 KB board left it (tests/priv.py m19_lookup)"""
    c = cmos_b1(); lk = m19_lookup()
    c[lk['index']] = (c[lk['index']] & ~lk['mask'] & 0xFF) | (((256 - 192) // 64) << lk['shift'])
    fix_sums(c)
    return c


def openkb(m):
    """the KB at 255 KB is open bus for reads: every read there returns FFh (a read hook rewrites the cell first, as tests/memmodel.py's faults do)"""
    def h(uc, access, a, size, value, ud):
        uc.mem_write(a, b'\xFF' * size)
    m.uc.hook_add(UC_HOOK_MEM_READ, h, None, EDGE_KB * 1024, 256 * 1024 - 1)


def edge(board, img, syms, tag='E', quiet=False):
    """rows E1/E2; -> True when both held"""
    ok = True
    for n, what, kind, kb, faults in (
            ('1', '255 KB of RAM, open bus above (the KB at 255 reads FFh: Unicorn maps whole 4 KB pages)', 'open', 256, (openkb,)),
            ('2', '256 KB of RAM whose last KB fails the probe (bit 0 of 3FC00h stuck at 1)', 'open', 256, (lambda m: m.stuck(EDGE_KB * 1024, set=1),))):
        m, r = post(img, syms, kind, kb, cmos=stale_cmos(), faults=faults, watch=(EDGE_KB * 1024, LOW))
        f = fatal_ok(r, EDGE_KB)
        hi = sorted(m.high)
        good = f and not hi
        ok &= good
        if not quiet:
            check('%s%s %s %s, CMOS holding the code of a 256 KB top (the last boot): sizing measures %d KB, POST reaches post_fatal with checkpoint F7h (RAM-SM), INT 19h not reached, '
                  '40:13 = %d, and nothing after checkpoint 08h writes at or above %05Xh' % (tag, n, board, what, EDGE_KB, EDGE_KB, EDGE_KB * 1024), good,
                  'end %s err %s 40:13=%d hit %s checkpoints %s; %d writes at or above %05Xh: %s' % (r['end'], r['err'], r['b413'], r['hit'], r['p80'][-30:], len(hi), EDGE_KB * 1024,
                                                                                                 ['%05X' % a for a in hi[:6]]))
    return ok


def main():
    boards = M.boards()
    if not boards:
        print('COULD-NOT-RUN no board in boards/ (empty population: refused, not a pass)'); return 2
    print('INFO boards (tools/m16_test.py boards()): %s; defs %s' % (', '.join(boards), defs or 'none'))
    for board in boards:
        img, syms = build(defs, board=board)
        gd = defs
        if m19_basemem(board, defs):
            d1 = []
            for kind, what in (('alias', '128 KB aliased'), ('open', '128 KB open')):
                m, r = post(img, syms, kind, ALIAS_KB)
                d1.append((what, r))
            for tag, fl, what in (('a', (openkb,), '255 KB (last KB open bus)'), ('b', (lambda m: m.stuck(EDGE_KB * 1024, set=1),), '255 KB (last KB fails the probe)')):
                m, r = post(img, syms, 'open', 256, cmos=stale_cmos(), faults=fl)
                d1.append((what, r))
            check('D1 %s, the build as given (the 256 KB floor in): 128 KB aliased, 128 KB open and both 255 KB edges halt with F6h (RAM-LO) as the last checkpoint, '
                  'INT 19h not reached, checkpoint 08h never reached' % board,
                  all('post_fatal' in r['hit'] and 'int19' not in r['hit'] and r['p80'].split()[-1:] == ['F6'] and '08' not in r['p80'].split() and r['err'] is None for w, r in d1),
                  '; '.join('%s: end %s err %s checkpoints %s' % (w, r['end'], r['err'], r['p80']) for w, r in d1))
            gd = defs + (NO_FLOOR,)
            img, syms = build(gd, board=board)
            print('INFO %s has M19_BASEMEM: rows A, B, C, E below run on the build with the floor compiled out (%s)' % (board, ' '.join(gd)))
        allowed, rr = reference(img, syms)
        if allowed is None:
            check('A0 %s 256 KB open control reaches checkpoint 08h (the reference for W and S)' % board, False, rr); continue
        print('INFO %s control 256 KB open: end %s, 40:13=%d, %d writer CS:IPs in W, stack window %05X-%05X, checkpoints %s'
              % (board, rr['end'], rr['b413'], len(allowed[0]), allowed[1][0], allowed[1][1] - 1, rr['p80']))
        small(board, img, syms, allowed, 'alias', 'A')
        small(board, img, syms, allowed, 'open', 'B')
        if m19_basemem(board, defs):
            check('C1 %s 256 KB open: INT 19h reached, 40:13 = 255, no F7h' % board,
                  'int19' in rr['hit'] and rr['b413'] == 255 and 'F7' not in rr['p80'].split() and rr['err'] is None, rr)
            m, r = post(img, syms, 'open', 512)
            bad, txt = strays(m, allowed)
            check('C2 %s 512 KB open: INT 19h reached, 40:13 = 511, no F7h, no write on 0000h-03FFh outside W and S' % board,
                  'int19' in r['hit'] and r['b413'] == 511 and 'F7' not in r['p80'].split() and r['err'] is None and not bad,
                  '%s; %d stray: %s' % (r, len(bad), txt))
            edge(board, img, syms)
            if not defs:
                i3, s3 = build((FIX_OFF, NO_FLOOR), board=board)
                check('R2 RED %s %s (the fix compiled out): E1 or E2 FAILS at %d KB on this board' % (board, FIX_OFF, EDGE_KB), not edge(board, i3, s3, quiet=True), '')
                img2, syms2 = build((FIX_OFF, NO_FLOOR), board=board)
                al2, rr2 = reference(img2, syms2)
                if al2 is None:
                    check('R1 %s %s: 256 KB control reaches checkpoint 08h' % (board, FIX_OFF), False, rr2)
                else:
                    f, clean, r, nbad, txt = small(board, img2, syms2, al2, 'alias', 'R', quiet=True)
                    check('R1 RED %s %s (the fix compiled out): A1 or A2 FAILS on the 128 KB alias board' % (board, FIX_OFF), not (f and clean),
                          'fatal reached %s, %d stray (%s); end %s checkpoints %s' % (f, nbad, txt, r['end'], r['p80']))
                build(defs, board=board)               # leave the board's build directory as the main build made it
        else:
            NA.append(board)
            print('NOT-APPLICABLE C1 C2 E1 E2 R1 R2 on %s: its build has no M19_BASEMEM, so a base below 640 KB halts by design (test_m19_5170mem N2). Not run, not counted.' % board)
    fails = tally['FAIL']
    print('%d passed, %d failed, 0 could not run; C1/C2/E1/E2/R1/R2 not applicable on %s' % (tally['PASS'], fails, ', '.join(NA) or 'none'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
