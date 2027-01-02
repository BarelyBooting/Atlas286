# SPDX-License-Identifier: MIT
"""M17 B2-04 (D143 T-08): INT 05h Print Screen is a service (evidence label U: a model of the CPU, RAM and the 8042, with FAKE INT 10h and INT 17h; not 86Box, not iron).
    python tests/test_m17_prtsc.py [pb686|86box-neat|both]        exit 1 on a FAIL, 2 on COULD-NOT-RUN only

Before: INT 05h pointed at the IRET at F000:FF53 and F000:FF54 was a bare IRET; the Print Screen key (INT 09h) set 50:00 = 1, called INT 05h and cleared the byte, and nothing
printed. After: the vector points at F000:FF54, a near JMP to the handler (src/core/svc.asm int05). Prior art in our own words: kb/bios-anatomy/prior-art-m17-print-screen.md.
The contract judged here is the note's, stated independently of the source:
  - 50:00 = 01h on entry: return at once, nothing else touched (no INT 10h, no INT 17h, byte stays 01h).
  - otherwise the byte is 01h while the print runs, and 00h after a good print or FFh after an error.
  - CR LF is sent before the first row as well (all five images in the note do; D154-delegated 4c).
  - the printer is checked first (INT 17h AH=02h, printer 0): busy (bit 7 clear) or out of paper (bit 5) -> nothing printed, FFh.
  - then every cell of the current page, columns from INT 10h AH=0Fh and rows from 40:84 + 1, each read with INT 10h AH=08h, a 00h cell printed as a space, CR LF after each row,
    all on printer 0 by INT 17h AH=00h. Graphics modes take the same path (the note records no special case): a 40-column mode-4 screen prints 40 cells per row.
  - an INT 17h status with time-out (01h), I/O error (08h) or out of paper (20h) after a character ends the print, byte FFh, no more bytes printed.
  - the cursor is put back; AX, BX, CX, DX come back as they went in.
  - the Print Screen key (Shift + scan 37h through the real INT 09h) is EOI, STI, INT 05h, CLI and never touches 50:00 (D154-delegated 4b, option i): it reaches the handler and prints;
    a program's own INT 05h (a stub) sees 00h throughout; a second PrtSc while 50:00 = 01h reaches the handler, which returns at once (K3). Under -DM17_NO_PRTSC the M16 key path
    stays: the stub sees 01h (K2's control value).
  - 40:84 = 24 after POST (prior-art trap 5: the row count comes from 40:84 + 1).
The cell grid, the cursor and the status script belong to the fakes; the expected byte stream is built from the grid here. Not derived from the BIOS.

Rows (each board):
  V1  IVT[05h] = F000:int05 (the handler, the way every other Atlas vector names its handler; test_cov C1/C3), the byte at FF54 is E9 (a near JMP) aimed at int05, FF53 stays CFh
      (wave-3 fix 2026-10-24: was IVT[05h] = F000:FF54; test_cov C1 found INT 05h was the one ENTRY handler with no VEC line of its own)
  P1  80x25: the bytes printed are exactly the grid, row by row, CR LF after each row, 00h cells as spaces; INT 10h AH=08h was asked once per cell; every INT 17h used printer 0
  P2  50:00 was 01h at the first INT 17h call (during the print) and is 00h after; the INT 17h calls started with AH=02h
  P3  50:00 = FFh before: the print runs and ends 00h (only 01h blocks)
  P4  40 columns, mode 4 (graphics), 25 rows: 40 cells per row
  P5  43 rows (40:84 = 42), 80 columns: 43 rows printed
  P6  cursor: the last INT 10h AH=02h put it back where AH=03h found it
  P7  registers: AX, BX, CX, DX equal what they were on the INT. Control row (wave-3 fix 2026-10-24): the old IRET keeps them too, so P7-R could never be caught
  G1  guard: 50:00 = 01h on entry -> no INT 17h call, no INT 10h call, byte still 01h
  E1  printer busy at the check (AH=02h answers 10h): no byte printed, 50:00 = FFh, cursor untouched or put back
  E2  printer out of paper at the check (B0h): no byte printed, 50:00 = FFh
  E3  an error status (01h) on the 100th character: exactly 100 bytes printed, no INT 17h call after it, 50:00 = FFh, cursor put back
  E4  the same with I/O error (08h) and with out of paper (20h) after the character: each ends the print, FFh
  E5  after a failed print (FFh) the next print runs and ends 00h
  K1  Shift + PrtSc through the real INT 09h prints the grid, and 50:00 = 00h afterwards
  K2  with INT 05h hooked by a stub: the stub sees 00h and the key leaves 00h (default build); on the -DM17_NO_PRTSC build the stub sees 01h and 00h after (M16 path). Control row.
      D146/D144: fixture invalidated by an intentional contract change (D143 T-08, B2-04, 4b); semantic assertion retained; no acceptance threshold relaxed (was: the stub sees 01h on both builds)
  K3  second PrtSc while 50:00 = 01h (default build): the handler is reached, returns at once, nothing printed, byte still 01h; on the old build the key skips the call, nothing printed, byte 01h. Control row.
  A1  40:84 = 24 after POST with the built-in MDA/CGA INT 10h (prior-art trap 5, D154-2 4c). Not a control any more (wave-3 fix 2026-10-24): the M16 POST leaves 40:84 = 0
      (the BDA clear writes 0 and the C1 mode set does not own the EGA field, D18), so the fix is a POST write in vid_init under the switch and A1 fails on the old build
  C1  instrument: the fakes answer when driven directly (INT 17h AH=00h logs the byte, INT 10h AH=08h returns the grid cell) so a silent handler fails P1 rather than passing it
RED: the same rows on the -DM17_NO_PRTSC build (the old IRET) must FAIL V1, P1-P6, E1-E5 (printing rows fail by their stream), K1 and A1, and must pass G1, K2, K3, P7 and C1 (controls). Run with
-DM17_NO_PRTSC on the command line the rows themselves FAIL.
Exit 1 on a FAIL or a RED not caught; 2 on COULD-NOT-RUN only."""
import sys, re, pathlib, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests')); sys.path.insert(0, str(ROOT / 'tools'))
from harness import *
from memmodel import B1M, cmos_b1

BOARDS = ('pb686', '86box-neat')
args = sys.argv[1:]
boards = [a for a in args if a in BOARDS] or list(BOARDS)
cli_defs = tuple(a for a in args if a.startswith('-D'))
tally = collections.Counter()
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:600])
def red(name, failed, msg=''):
    tally['PASS' if failed else 'FAIL'] += 1
    print('PASS RED' if failed else 'FAIL RED NOT CAUGHT', name, '|', str(msg)[:600])
def cnr(name, why):
    tally['CNR'] += 1
    print('COULD-NOT-RUN', name, '|', why)
def info(name, msg=''): print('INFO', name, '|', str(msg)[:600])

A10, A17, A05 = 0x5000, 0x5100, 0x5200      # the fakes' code addresses (an IRET each); hooks do the work


def rd(m, a, n=1): return int.from_bytes(m.mem(a, n), 'little')
def wr(m, a, v, n=1): m.uc.mem_write(a, int(v).to_bytes(n, 'little'))


def cell(r, c):
    """the grid: printable bytes, a 00h cell now and then, never CR, LF or FF"""
    if (r * 5 + c) % 11 == 0: return 0
    return 0x21 + (r * 7 + c * 3) % 90 if (r + c) % 9 else 0xB0 + (r + c) % 8


def stream(rows, cols):
    out = [13, 10]                      # D143 4c / Fable review 2: the AT sends CR LF before the first row (protects a printer head left mid-line)
    for r in range(rows):
        out += [cell(r, c) or 0x20 for c in range(cols)] + [13, 10]
    return out


class Fakes:
    """FAKE INT 10h (AH=0Fh, 03h, 02h, 08h over a grid) and FAKE INT 17h (printer status, a script of statuses, a log of bytes). Hooked at an IRET in RAM."""
    def __init__(self, m, cols=80, rows=25, mode=3, cur=(7, 13), pre=0x90, char_status=None):
        self.m, self.cols, self.rows, self.mode, self.cur0 = m, cols, rows, mode, cur
        self.cur = cur
        self.pre, self.char_status = pre, char_status or {}
        self.reads, self.data, self.cur_sets, self.calls17, self.bad17, self.other10, self.seen50 = [], [], [], [], [], [], []
        m.uc.mem_write(A10, b'\xCF'); m.uc.mem_write(A17, b'\xCF')
        wr(m, 0x10 * 4, A10, 2); wr(m, 0x10 * 4 + 2, 0, 2); wr(m, 0x17 * 4, A17, 2); wr(m, 0x17 * 4 + 2, 0, 2)
        wr(m, 0x44A, cols, 2); wr(m, 0x484, rows - 1)
        self.hooks = [m.uc.hook_add(UC_HOOK_CODE, self.h10, None, A10, A10), m.uc.hook_add(UC_HOOK_CODE, self.h17, None, A17, A17)]

    def close(self):
        for h in self.hooks: self.m.uc.hook_del(h)
        self.hooks = []

    def h10(self, uc, addr, size, ud):
        ax, dx = uc.reg_read(UC_X86_REG_AX), uc.reg_read(UC_X86_REG_DX)
        ah = ax >> 8
        if ah == 0x0F:
            uc.reg_write(UC_X86_REG_AX, (self.cols << 8) | self.mode)
            uc.reg_write(UC_X86_REG_BX, uc.reg_read(UC_X86_REG_BX) & 0x00FF)      # BH = page 0
        elif ah == 0x03:
            uc.reg_write(UC_X86_REG_DX, (self.cur[0] << 8) | self.cur[1]); uc.reg_write(UC_X86_REG_CX, 0x0607)
        elif ah == 0x02:
            self.cur = (dx >> 8, dx & 255); self.cur_sets.append(self.cur)
        elif ah == 0x08:
            r, c = dx >> 8, dx & 255
            self.reads.append((r, c))
            uc.reg_write(UC_X86_REG_AX, (0x07 << 8) | cell(r, c))
        else:
            self.other10.append(ah)

    def h17(self, uc, addr, size, ud):
        ax, dx = uc.reg_read(UC_X86_REG_AX), uc.reg_read(UC_X86_REG_DX)
        ah = ax >> 8
        self.calls17.append(ah)
        self.seen50.append(rd(self.m, 0x500))
        if dx != 0: self.bad17.append(dx)
        if ah == 0x02:
            uc.reg_write(UC_X86_REG_AX, (self.pre << 8) | (ax & 255))
        elif ah == 0x00:
            self.data.append(ax & 255)
            st = self.char_status.get(len(self.data), 0x90)
            uc.reg_write(UC_X86_REG_AX, (st << 8) | (ax & 255))


def boot(board, defs):
    img, syms = build(tuple(defs), board=board)
    m = B1M(img, syms, cmos_b1(), ram_kb=640, poison=False)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], b'\xC3')
    m.add_card(0x3D4)
    a = 0xF0000 + syms['int19']
    cs, ip = m.boot(a, max_insn=150_000_000, max_resets=40)
    return m, img, syms, (cs << 4) + ip == a


def run05(m, f, regs=(0x1234, 0x5678, 0x9ABC, 0xDEF0), max_insn=6_000_000):
    """INT 05h through the IVT as POST left it. -> dict of AX..DX at return, or None when the run died"""
    try:
        r = m.int(5, ax=regs[0], bx=regs[1], cx=regs[2], dx=regs[3], max_insn=max_insn)
    except UcError as e:
        info('run05 died', str(e)); return None
    return r


def rows_for(m, img, syms, board, noprt=False):
    """-> {row: (ok, evidence)}. The machine is reused: each row sets its own fakes and BDA bytes."""
    R_ = {}
    R_['A1'] = (rd(m, 0x484) == 24, '40:84 = %d after POST' % rd(m, 0x484))
    ivt5 = (rd(m, 0x16, 2), rd(m, 0x14, 2))
    h05 = syms.get('int05')
    tgt = (0xFF57 + int.from_bytes(img[0xFF55:0xFF57], 'little')) & 0xFFFF
    R_['V1'] = (h05 is not None and ivt5 == (0xF000, h05) and img[0xFF54] == 0xE9 and tgt == h05 and img[0xFF53] == 0xCF,
                'IVT[05h] = %04X:%04X, int05 = %s, FF53..FF54 = %s, FF54 JMP target %04X' % (ivt5[0], ivt5[1], None if h05 is None else '%04X' % h05, img[0xFF53:0xFF55].hex(), tgt))
    vec5 = (rd(m, 0x14, 2), rd(m, 0x16, 2))

    cur_f = []

    def fresh(**k):
        wr(m, 0x500, k.pop('b50', 0))
        wr(m, 0x14, vec5[0], 2); wr(m, 0x16, vec5[1], 2)
        if cur_f: cur_f.pop().close()
        cur_f.append(Fakes(m, **k))
        return cur_f[0]

    # C1 instrument
    f = fresh()
    # drive the fakes directly through the IVT: INT 17h AH=00h AL=41h, INT 10h AH=08h at (2,3)
    r = m.int(0x17, ax=0x0041, dx=0, max_insn=1000)
    r2 = m.int(0x10, ax=0x0800, bx=0, dx=0x0203, max_insn=1000)
    R_['C1'] = (f.data == [0x41] and (r2['ax'] & 255) == cell(2, 3) and (r['ax'] >> 8) == 0x90, 'INT 17h logged %s, status %02X; INT 10h AH=08h at (2,3) gave %02X, grid %02X' % (f.data, r['ax'] >> 8, r2['ax'] & 255, cell(2, 3)))

    # P1, P2, P6, P7
    f = fresh(); regs = (0x1234, 0x5678, 0x9ABC, 0xDEF0)
    r = run05(m, f, regs)
    want = stream(25, 80)
    R_['P1'] = (r is not None and f.data == want and len(f.reads) == 25 * 80 and not f.bad17 and f.reads[:3] == [(0, 0), (0, 1), (0, 2)],
                '%d bytes printed, %d expected; first diff at %s; %d cell reads; printer numbers other than 0: %s' % (
                    len(f.data), len(want), next((i for i in range(min(len(f.data), len(want))) if f.data[i] != want[i]), None), len(f.reads), f.bad17))
    R_['P2'] = (bool(f.calls17) and f.calls17[0] == 0x02 and f.seen50 and all(s == 1 for s in f.seen50) and rd(m, 0x500) == 0, '17h first AH=%s; 50:00 inside: %s; after %02X' % (f.calls17[:1], sorted(set(f.seen50)), rd(m, 0x500)))
    R_['P6'] = (bool(f.cur_sets) and f.cur_sets[-1] == f.cur0, 'cursor %s, last AH=02h set %s' % (f.cur0, f.cur_sets[-1:]))
    R_['P7'] = (r is not None and (r['ax'], r['bx'], r['cx'], r['dx']) == regs, 'in %s out %s' % ([hex(x) for x in regs], None if r is None else [hex(r[k]) for k in ('ax', 'bx', 'cx', 'dx')]))

    # P3
    f = fresh(b50=0xFF); run05(m, f)
    R_['P3'] = (f.data == want and rd(m, 0x500) == 0, '%d bytes, 50:00 after = %02X' % (len(f.data), rd(m, 0x500)))

    # P4 40 columns, graphics mode 4
    f = fresh(cols=40, mode=4); run05(m, f)
    R_['P4'] = (f.data == stream(25, 40), '%d bytes, expected %d' % (len(f.data), len(stream(25, 40))))
    # P5 43 rows
    f = fresh(rows=43); run05(m, f)
    R_['P5'] = (f.data == stream(43, 80), '%d bytes, expected %d' % (len(f.data), len(stream(43, 80))))

    # G1 guard
    f = fresh(b50=1); r = run05(m, f)
    R_['G1'] = (r is not None and not f.calls17 and not f.reads and not f.cur_sets and not f.other10 and rd(m, 0x500) == 1, '17h calls %d, cell reads %d, cursor sets %d, 50:00 = %02X' % (len(f.calls17), len(f.reads), len(f.cur_sets), rd(m, 0x500)))

    # E1, E2 printer not ready at the check
    for k, pre, why in (('E1', 0x10, 'busy'), ('E2', 0xB0, 'out of paper')):
        f = fresh(pre=pre); r = run05(m, f)
        R_[k] = (r is not None and f.data == [] and rd(m, 0x500) == 0xFF and f.cur == f.cur0 and not f.reads, '%s: %d bytes, 50:00 = %02X, cursor %s' % (why, len(f.data), rd(m, 0x500), f.cur))
    # E3, E4 error on the 100th character
    bad = []
    for st, why in ((0x01, 'time-out'), (0x08, 'I/O error'), (0x20, 'out of paper')):
        f = fresh(char_status={100: st}); r = run05(m, f)
        if not (r is not None and f.data == want[:100] and f.calls17[-1] == 0x00 and rd(m, 0x500) == 0xFF and f.cur == f.cur0 and f.cur_sets and f.cur_sets[-1] == f.cur0):
            bad.append('%s: %d bytes, 50:00 = %02X, cursor %s' % (why, len(f.data), rd(m, 0x500), f.cur))
        if st == 0x01: e3 = (not bad, '%d bytes printed (want 100), last 17h call AH=%s, 50:00 = %02X' % (len(f.data), f.calls17[-1:], rd(m, 0x500)))
    R_['E3'] = e3
    R_['E4'] = (not bad, 'failed: %s' % bad)
    # E5 a failed print does not block the next one
    wr(m, 0x500, 0xFF); f = fresh(b50=0xFF); run05(m, f)
    R_['E5'] = (f.data == want and rd(m, 0x500) == 0, '%d bytes, 50:00 = %02X' % (len(f.data), rd(m, 0x500)))

    # K1: Shift + PrtSc (scan 37h) through the real INT 09h
    f = fresh(); wr(m, 0x417, 0x01); wr(m, 0x496, 0x00)
    m.scan_q[:] = [0x37]
    try:
        m.int(9, max_insn=6_000_000); died = False
    except UcError as e:
        died = True
    R_['K1'] = (not died and f.data == want and rd(m, 0x500) == 0, '%d bytes via INT 09h, expected %d; 50:00 = %02X' % (len(f.data), len(want), rd(m, 0x500)))
    wr(m, 0x417, 0x00)
    # K2: a stub on INT 05h still finds 50:00 = 1
    seen = []
    m.uc.mem_write(A05, b'\xCF')
    def h05(uc, addr, size, ud): seen.append(rd(m, 0x500))
    hk = m.uc.hook_add(UC_HOOK_CODE, h05, None, A05, A05)
    f = fresh(); wr(m, 0x14, A05, 2); wr(m, 0x16, 0, 2); wr(m, 0x417, 0x01)
    m.scan_q[:] = [0x37]
    try:
        m.int(9, max_insn=2_000_000); died = False
    except UcError as e:
        died = True
    R_['K2'] = (not died and seen == [1 if noprt else 0] and rd(m, 0x500) == 0 and not f.data, 'stub saw 50:00 = %s (want %s), after %02X, bytes printed %d' % (seen, [1 if noprt else 0], rd(m, 0x500), len(f.data)))
    wr(m, 0x417, 0x00); m.uc.hook_del(hk)
    # K3: a second PrtSc while 50:00 = 01h
    f = fresh(b50=1); wr(m, 0x417, 0x01)
    m.scan_q[:] = [0x37]
    try:
        m.int(9, max_insn=2_000_000); died = False
    except UcError as e:
        died = True
    R_['K3'] = (not died and f.data == [] and not f.calls17 and not f.reads and rd(m, 0x500) == 1, 'bytes %d, 17h calls %d, 50:00 = %02X' % (len(f.data), len(f.calls17), rd(m, 0x500)))
    wr(m, 0x417, 0x00); wr(m, 0x500, 0)
    if cur_f: cur_f.pop().close()
    return R_


NAMES = {'V1': 'IVT[05h] = F000:int05 and FF54 is a near JMP to it', 'P1': '80x25 prints the grid, CR LF per row, 00h as space', 'P2': '50:00 = 01h during the print, 00h after, printer checked first',
         'P3': '50:00 = FFh before does not block', 'P4': '40 columns (mode 4): 40 cells per row', 'P5': '43 rows from 40:84', 'P6': 'cursor put back', 'P7': 'AX BX CX DX preserved',
         'G1': '50:00 = 01h on entry: return at once, nothing touched', 'E1': 'printer busy at the check: nothing printed, FFh', 'E2': 'out of paper at the check: nothing printed, FFh',
         'E3': 'time-out on the 100th character ends the print, FFh', 'E4': 'I/O error and out of paper after a character end the print, FFh', 'E5': 'a failed print does not block the next',
         'K1': 'Shift + PrtSc through INT 09h prints, 50:00 = 00h after', 'K2': 'a stub on INT 05h sees 00h from the key, 01h on the old build (control)', 'K3': 'a second PrtSc while 50:00 = 01h prints nothing (control)', 'A1': '40:84 = 24 after POST (built-in video)', 'C1': 'instrument: the fakes answer when driven'}
CONTROLS = {'G1', 'K2', 'K3', 'C1', 'P7'}       # must PASS on the -DM17_NO_PRTSC build too (wave-3 fix: P7 in, A1 out; see the docstring)


for board in boards:
    try:
        m, img, syms, ok = boot(board, cli_defs)
        mo, imgo, symso, oko = boot(board, ('-DM17_NO_PRTSC',))
    except SystemExit as e:
        cnr('[%s] build' % board, str(e)[:300]); continue
    if not (ok and oko):
        cnr('[%s] POST reached INT 19h' % board, 'current %s old %s' % (ok, oko)); continue
    res = rows_for(m, img, syms, board, noprt='-DM17_NO_PRTSC' in cli_defs)
    for k_ in sorted(res, key=lambda x: (x[0], int(x[1:]))):
        check('%s [%s] %s' % (k_, board, NAMES[k_]), res[k_][0], res[k_][1])
    ores = rows_for(mo, imgo, symso, board, noprt=True)
    for k_ in sorted(ores, key=lambda x: (x[0], int(x[1:]))):
        if k_ in CONTROLS:
            check('%s-O [%s] control on the -DM17_NO_PRTSC build still passes: %s' % (k_, board, NAMES[k_]), ores[k_][0], ores[k_][1])
        else:
            red('%s-R [%s] -DM17_NO_PRTSC (the old IRET): %s fails' % (k_, board, k_), not ores[k_][0], ores[k_][1])

print('\nTOTAL', dict(tally))
sys.exit(1 if tally['FAIL'] else 2 if tally['CNR'] and not tally['PASS'] else 0)
