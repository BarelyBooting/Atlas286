# SPDX-License-Identifier: MIT
"""M17 B1-02: the base-memory probe (POST 07h, 1 KB steps to 640 KB) refuses a window that is KB 0 again.
Evidence U (Unicorn): a model of the CPU and of RAM; no timing; NOT iron, NOT 86Box.
    python tests/test_m17_basealias.py [pb686|86box-neat|both]     (exit 1 on a FAIL or a RED not caught, 2 on could-not-run only)

THE PROBLEM.  The probe (src/core/post.asm, entry.size) writes two test words at the start of each KB and reads them back.  A board whose base RAM is smaller than
640 KB and whose decoder ignores the address lines above its size (a 256 KB board decoded modulo 256 KB, or a stuck high address line) passes that test at every KB:
the window at 256 KB IS KB 0.  The probe sizes 640 KB, POST goes on with a 640 KB map, and its later writes (the RAM test, the IVT and BDA, the private block at 9FC00h)
land on the IVT it has just built.  The wanted outcome is the one an unaliased board of that size gets: since v0.95 it starts with 256 KB or more (40:13 = the size less 1) and halts at F6h below that (until v0.94: F7h at every size below 640 KB).

THE MODEL (BaseBoard, this file; tests/harness.py and tests/memmodel.py are not changed).  A B1M (poisoned RAM, A20, 8042) whose base RAM is rebuilt:
  plain    the harness's 640 KB (control)
  open     fit_kb of RAM, open bus above it (reads FFh, writes dropped): a genuinely small board that does not alias
  alias    fit_kb of RAM and REAL aliasing: one host buffer (ctypes) mapped with uc.mem_map_ptr at 0, fit_kb, 2*fit_kb ... up to A0000h, so a write at
           k*fit_kb*1024 + x IS the cell x
Cell 0 can be preset (the probe must not depend on what RAM held at power-on).  Between base_early (which runs the probe loop for the first time) and entry.sized (after the second time) every
write marks its host cell and every read of a cell that was never written is recorded: the check must add no such read to the old probe's (the old probe reads each
KB's first word before writing it, with the parity checks still off; the new check only compares KB 0 after the probe has written it).  After entry.sized a guest
write at or above fit_kb*1024 whose host cell is below 500h stops the run and is reported: on an aliased board that write is a write onto the IVT or BDA.

rows (A, B on pb686 and 86box-neat unless a board is named):
  A1  aliased 128, 256 and 512 KB boards: sized as the real RAM: 128 KB halts at F6h, 256 and 512 KB reach INT 19h with 40:13 = 255 / 511
  A2  the same boards: no guest write at or above the real size after the probe whose host cell is in 0-4FFh (nothing lands on the aliased IVT or BDA).  The private block
      at 9FC00h is written by priv_create on every board, small or not, and on an aliased board lands in the board's top KB (counted, not judged: not the IVT)
  A3  aliased 256 KB board with cell 0 preset to A55Ah, 5AA5h, FFFFh, 0000h, 0801h: still sized 256 (the check does not depend on the old contents)
  N1  plain 640 KB: sized 640 (40:13 = PRIV_KB), INT 19h reached, no F7h
  N2  small non-aliased boards (256 and 512 KB, open bus above): INT 19h, 40:13 = the size less 1 (control: same with and without the change)
  N3  plain 640 KB with cell 0 preset to A55Ah, 5AA5h, FFFFh, 0000h, 0801h: sized 640, INT 19h reached (no false alias)
  P1  the reads of never-written cells inside the probe loop are a subset of the old probe's (-DM17_NO_BASEALIAS build), on the aliased board and the plain one
  N4  plain and open boards: the new build and the -DM17_NO_BASEALIAS build agree on 40:13, the port-80h trace and the serial text
  INFO  a mirror that does not touch KB 0 (KB 300 mirrors KB 44) is NOT caught: the check compares KB 0 only (see the commit message)
REDs (each must FAIL the rows named):
  -DM17_NO_BASEALIAS         the M16 probe: A1, A2, A3
  -DBUG_M17_BASEALIAS_NOCMP  the compare is built but never branches on a difference: A1, A2, A3
  -DBUG_M17_BASEALIAS_KB0    the compare also runs at KB 0 (against the complement just written there): N1, N3
  -DBUG_M17_BASEALIAS_SAME   the compare reads the first pattern, not the complement (a cell 0 that already held that pattern is missed): A3
"""
import sys, ctypes, collections, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests'))
from harness import *
from memmodel import B1M, cmos_b1, POISON
from priv import PRIV_KB

BOARDS = ('pb686', '86box-neat')
args = sys.argv[1:]
boards = [a for a in args if a in BOARDS] or list(BOARDS)
tally = collections.Counter()
RED_RUN = [False]
LOW = 0xA0000
PRESETS = (0xA55A, 0x5AA5, 0xFFFF, 0x0000, 0x0801)


def check(name, ok, msg=''):
    if RED_RUN[0]:
        print('INFO red build:', 'held' if ok else 'failed', name, '|', str(msg)[:300]); return
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:400])


def info(msg): print('INFO', msg)


def rd(m, a, n=2): return int.from_bytes(m.mem(a, n), 'little')


class BaseBoard(B1M):
    """see the module text"""
    def __init__(self, img, syms, kind='plain', fit_kb=640, preset=None):
        super().__init__(img, syms, cmos_b1(), ram_kb=1024)
        uc = self.uc
        self.kind, self.fit = kind, fit_kb
        self.size = LOW if kind == 'plain' else fit_kb * 1024
        self.buf = None
        if kind == 'open':
            uc.mem_unmap(self.size, LOW - self.size)
        elif kind == 'alias':
            uc.mem_unmap(0, LOW)
            self.buf = ctypes.create_string_buffer(POISON[:self.size], self.size)
            p = ctypes.addressof(self.buf)
            for base in range(0, LOW, self.size):
                uc.mem_map_ptr(base, min(self.size, LOW - base), UC_PROT_ALL, p)
        if preset is not None:
            uc.mem_write(0, preset.to_bytes(2, 'little'))
        self.phase = 'pre'
        self.wr = bytearray(self.size)                    # host cell written?
        self.uw_reads = set()                             # (cell) read inside the probe loop before any write
        self.hi, self.other = [], 0                       # guest writes at or above the real size after the probe whose cell is in 0-4FFh (IVT, BDA); the others, counted
        self.p61_at_probe = None
        self._hooks = []
        self._cells = lambda a, n: [(a + i) % self.size for i in range(n)]
        self._hooks.append(uc.hook_add(UC_HOOK_MEM_WRITE, self._w, None, 0, LOW - 1))
        a = 0xF0000 + syms['base_early' if 'base_early' in syms else 'entry.size']
        uc.hook_add(UC_HOOK_CODE, self._enter, None, a, a)
        a = self.sized_at = 0xF0000 + syms['entry.sized']
        uc.hook_add(UC_HOOK_CODE, self._leave, None, a, a)

    def _w(self, uc, access, addr, size, value, ud):
        for c in self._cells(addr, size): self.wr[c] = 1

    def _hi(self, uc, access, addr, size, value, ud):
        if (uc.reg_read(UC_X86_REG_CS) << 4) + uc.reg_read(UC_X86_REG_EIP) == self.sized_at:
            return                                                         # the probe's own restore at entry.sized: it writes back the word it read, at the failing KB
        if addr % self.size >= 0x500:                                      # not the IVT / BDA window: the private block at 9FC00h (priv_create) is written on every board, small or not
            self.other += 1
            return
        self.hi.append((addr, uc.reg_read(UC_X86_REG_CS), uc.reg_read(UC_X86_REG_EIP)))
        if len(self.hi) >= 3: uc.emu_stop()

    def _r(self, uc, access, addr, size, value, ud):
        for c in self._cells(addr, size):
            if not self.wr[c]: self.uw_reads.add(c)

    def _enter(self, uc, addr, sz, ud):
        if self.phase == 'pre':
            self.phase = 'probe'
            self.p61_at_probe = self.p61w
            self._hooks.append(uc.hook_add(UC_HOOK_MEM_READ, self._r, None, 0, LOW - 1))

    def _leave(self, uc, addr, sz, ud):
        if self.phase == 'probe':
            self.phase = 'post'
            for h in self._hooks:
                uc.hook_del(h)
            self._hooks = []
            if self.kind == 'alias':
                uc.hook_add(UC_HOOK_MEM_WRITE, self._hi, None, self.size, LOW - 1)


IMG = {}
def image(defs, board):
    k = (tuple(defs), board)
    if k not in IMG:
        IMG[k] = build(tuple(defs), board=board)
    return IMG[k]


def post(defs, board, kind='plain', fit_kb=640, preset=None, max_insn=60_000_000):
    img, syms = image(defs, board)
    m = BaseBoard(img, syms, kind, fit_kb, preset)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], b'\xC3')
    m.add_card(0x3D4)
    m.com = bytearray()
    ma = 0xF0000 + syms['post_mirror']
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: m.com.append(uc.reg_read(UC_X86_REG_AX) & 255), None, ma, ma)
    fatal, fin = 0xF0000 + syms['post_fatal'], 0xF0000 + syms['int19']
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: uc.emu_stop(), None, fatal, fatal)      # the fatal path: stop at its entry
    cs, ip = m.boot(fin, max_insn=max_insn, max_resets=40)
    m.at = (cs << 4) + ip
    m.halted = m.at == fatal
    m.reached = m.at == fin
    m.serial = bytes(m.com).decode('latin1')
    m.bda = rd(m, 0x413)
    m.last = m.p80[-1] if m.p80 else None
    return m


def sized(m, kb):
    """the outcome of a board whose real size is kb"""
    if kb < 256: ok = m.halted and m.last == 0xF6 and not m.reached
    else: ok = m.reached and m.bda == kb - 1 and not {0xF6, 0xF7} & set(m.p80)
    return ok, '40:13=%d halted=%s last checkpoint=%s reached INT 19h=%s' % (m.bda, m.halted, '%02X' % m.last if m.last is not None else None, m.reached)


def rows_a(defs, board, tag):
    res = {}
    for kb in (128, 256, 512):
        m = post(defs, board, 'alias', kb)
        ok, ev = sized(m, kb)
        check('A1 %s aliased %d KB board: %s' % (tag, kb, 'halts at F6h' if kb < 256 else 'sized %d, INT 19h reached' % kb), ok, ev); res.setdefault('A1', []).append(ok)
        ok = not m.hi
        check('A2 %s aliased %d KB board: no write at or above %d KB onto the IVT/BDA cells (0-4FFh) after the probe' % (tag, kb, kb), ok,
              'writes %s; other aliased writes (private block) %d' % (['%05X by %04X:%04X' % h for h in m.hi[:3]], m.other)); res.setdefault('A2', []).append(ok)
    for p in PRESETS:
        m = post(defs, board, 'alias', 256, preset=p)
        ok, ev = sized(m, 256)
        check('A3 %s aliased 256 KB board, cell 0 preset %04X: still sized 256' % (tag, p), ok, ev); res.setdefault('A3', []).append(ok)
    return res


def rows_n(defs, board, tag):
    res = {}
    m = post(defs, board)
    ok = m.reached and m.bda == PRIV_KB and m.last != 0xF7
    check('N1 %s plain 640 KB: 40:13 = %d, INT 19h reached, no F7h' % (tag, PRIV_KB), ok, '40:13=%d reached=%s last=%s' % (m.bda, m.reached, m.last)); res['N1'] = [ok]
    for kb in (256, 512):
        m = post(defs, board, 'open', kb)
        ok, ev = sized(m, kb)
        check('N2 %s small non-aliased %d KB board (open bus above): sized %d, INT 19h reached' % (tag, kb, kb), ok, ev); res.setdefault('N2', []).append(ok)
    for p in PRESETS:
        m = post(defs, board, 'plain', preset=p)
        ok = m.reached and m.bda == PRIV_KB
        check('N3 %s plain 640 KB, cell 0 preset %04X: sized 640, INT 19h reached' % (tag, p), ok, '40:13=%d reached=%s last=%s' % (m.bda, m.reached, m.last)); res.setdefault('N3', []).append(ok)
    return res


def rows_cmp(board, tag):
    """P1 and N4 against the M16 probe"""
    ok1, ok4 = True, True
    for kind, kb in (('alias', 256), ('plain', 640), ('open', 256)):
        n = post((), board, kind, kb)
        o = post(('-DM17_NO_BASEALIAS',), board, kind, kb)
        extra = sorted(n.uw_reads - o.uw_reads)
        good = not extra
        ok1 &= good
        check('P1 %s %s %d KB: reads of never-written cells in the probe loop, new %d, M16 %d, new-only %s' % (tag, kind, kb, len(n.uw_reads), len(o.uw_reads), ['%05X' % c for c in extra[:4]]), good,
              'port 61h at the probe %s' % (None if n.p61_at_probe is None else '%02X' % n.p61_at_probe))
        if kind != 'alias':
            same = n.bda == o.bda and n.p80 == o.p80 and n.serial == o.serial
            ok4 &= same
            check('N4 %s %s %d KB: new build equals the M16 build in 40:13, port-80h trace and serial text' % (tag, kind, kb), same, '40:13 %d/%d, p80 equal %s, serial equal %s' % (n.bda, o.bda, n.p80 == o.p80, n.serial == o.serial))
    return {'P1': [ok1], 'N4': [ok4]}


def info_mirror(board):
    img, syms = image((), board)
    m = BaseBoard(img, syms, 'plain')
    m.window_alias(44 * 1024, 300 * 1024, 0x400)                     # KB 300 and KB 44 are the same cells
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], b'\xC3')
    m.add_card(0x3D4)
    fatal, fin = 0xF0000 + syms['post_fatal'], 0xF0000 + syms['int19']
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: uc.emu_stop(), None, fatal, fatal)
    cs, ip = m.boot(fin, max_insn=60_000_000, max_resets=40)
    info('mirror of KB 300 onto KB 44 (not KB 0), %s: 40:13 = %d, INT 19h reached = %s (known limit: only KB 0 is compared)' % (board, rd(m, 0x413), (cs << 4) + ip == fin))


def all_rows(defs, board, tag, want):
    res = {}
    if 'A' in want: res.update(rows_a(defs, board, tag))
    if 'N' in want: res.update(rows_n(defs, board, tag))
    return res


def main():
    if not boards:
        print('COULD-NOT-RUN no board named'); sys.exit(2)
    for b in boards:
        try: image((), b)
        except SystemExit as e:
            print('COULD-NOT-RUN build', b, str(e)[-200:]); sys.exit(2)
    for b in boards:
        all_rows((), b, b, 'AN')
        rows_cmp(b, b)
    info_mirror(boards[0])
    good_fails = tally['FAIL']
    missed = []
    REDS = (('M17_NO_BASEALIAS', ('A1', 'A2', 'A3'), 'A'), ('BUG_M17_BASEALIAS_NOCMP', ('A1', 'A2', 'A3'), 'A'),
            ('BUG_M17_BASEALIAS_KB0', ('N1', 'N3'), 'N'), ('BUG_M17_BASEALIAS_SAME', ('A3',), 'A'))
    b = boards[0]
    for sw, need, which in REDS:
        RED_RUN[0] = True
        r = all_rows(('-D' + sw,), b, b + ' RED ' + sw, which)
        RED_RUN[0] = False
        c = all(not all(r.get(n, [True])) for n in need)
        failed = sorted(k for k, v in r.items() if not all(v))
        print('PASS RED' if c else 'FAIL RED', '-D' + sw, ('caught by ' if c else 'NOT CAUGHT by ') + ','.join(need), '| failed:', ','.join(failed) or 'nothing')
        if not c: missed.append(sw)
    print('RESULT test_m17_basealias: %d PASS, %d FAIL; REDs missed: %s' % (tally['PASS'], good_fails, missed or 'none'))
    sys.exit(1 if good_fails or missed else 0)


main()
