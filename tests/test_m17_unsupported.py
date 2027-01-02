# SPDX-License-Identifier: MIT
"""M17 B2-09 and B2-10 (the owner D143 T-08): the functions the contract documents as unsupported answer what the matrix says, on both boards.
    python tests/test_m17_unsupported.py [pb686|86box-neat|both]
Evidence label U: the Unicorn model of the CPU, RAM, the 8042, the POST-built IVT and an ATA disk (tests/ata_model.py) on IDE master.  NOT 86Box, NOT iron.
Not run by the lane that wrote it: the coordinator releases the run.

Each call goes through the real dispatcher (the vector is read from the IVT POST left) with a frame that pushes a known caller word.  The answers are read from
the source as it stands at 52acb2a (no src change in this suite):
  INT 15h  the dispatcher falls to its "unsupported" exit: AH = 86h, CF = 1, retf 2   (src/core/svc.asm int15, the last lines before .ok)
  INT 13h  fixed disk 80h, AH = 05h/06h/07h: the .unsup exit, AH = 0Ch, CF = 1, and the last-status byte 40:74 = 0Ch   (src/core/int13.asm .hd, .unsup, .fail)
  INT 1Ah  AH = 08h: AH is returned as it came, CF = 1   (src/core/svc.asm int1a). 06h/07h are the RTC alarm since v0.95 (rows U4a-U4d, ALARM below)

Rows, each on both boards (after a real POST with an IDE master):
  U1  INT 15h AX=8400h (joystick), C100h (EBDA), C200h (pointing device)                  AH = 86h, CF = 1
  U2  INT 15h AX=E801h, E820h, E881h (memory map, 386+)                                   AH = 86h, CF = 1
  U3  INT 13h AX=0500h/0600h/0700h, DL = 80h (fixed disk format and bad-track forms)       AH = 0Ch, CF = 1, 40:74 = 0Ch
  U3x INT 1Ah AX=0800h (not an AT function)                                                 AH = 08h as entered, CF = 1
  U4  INT 1Ah AH=06h, 06h again, 07h, 06h (the RTC alarm, v0.95; was CF = 1 stubs until 2026-12-30)  CF = 0, 1, 0, 0; AH and the registers unchanged
      (what the alarm does: tests/test_m15_rtccln.py R13-R18; under -DM19_NO_ALARM U4a, U4c and U4d must FAIL)
  C1  control, INT 15h AX=8800h (supported): CF = 0.  C2  control, INT 13h AX=1500h DL=80h (supported): CF = 0.  (The probe can see a clear CF.)
Checks per row (every answer is asserted, nothing is accepted by default):
  - the AH answer above; CF = 1; AL unchanged; BX, CX, DX, SI, DI, BP, DS, ES unchanged (the values put in); SS:SP = entry SP + 6 (the far return dropped the flags word)
  - TF = 0 and DF as it went in.  The arithmetic flags are not asserted: the compare chain leaves them undefined.
  - a separate IF row.  INT 15h (U-UNSUP-IF): IF on return equals IF on entry.  The owner's D145 item 4 ruled IF=1 returned to an IF=0 caller from
    INT 15h an ABI defect; lane b115-int15if routes the unsupported exit through a helper that restores the caller's IF.  The row depends on
    M17_NO_INT15IF being UNDEFINED: on 52acb2a alone it FAILS until b115 lands.  INT 13h and INT 1Ah IF rows are INFO only (no assertion).
  - no -D switch exists for these rows (no src change in this lane).  The one mutant is R1: the INT 15h unsupported exit's stc patched to clc; U1a must
    then FAIL (CAUGHT).  Written in this lane and NOT RUN: every row is undriven both ways until the coordinator's run.
Current (2026-10-24, lane fix-unsupif, D144: fixture invalidated by an intentional contract change; semantic assertion retained; no acceptance threshold relaxed):
  - IF.  A real INT pushes the caller's FLAGS and then clears IF, so "IF on entry" is the IF of the pushed caller word, which is what int15_if reads
    (registry text of M17_NO_INT15IF: "return with the caller IF").  The old frame pushed a caller word with IF = 1 and expected IF = 0 back: it asked for the
    live gate IF, which no contract says.  Each INT 15h IF row now runs twice, caller word IF = 0 (the D145 item 4 case) and IF = 1, and asserts IF on return =
    the caller word's IF.  R2 drives it: under -DM17_NO_INT15IF the caller IF = 0 rows must FAIL (CAUGHT).
  - DF.  D143 T-08 asks for "documented unsupported, each answer asserted by a test"; docs/PC-AT-CONTRACT-MATRIX.md (INT 13h 05h-07h) documents AH = 0Ch, CF = 1,
    40:74 = 0Ch, AL and the other registers unchanged, and says nothing about DF.  Every fixed-disk INT 13h call clears DF (hd_sel's cld, since M12).  For INT 13h
    the DF on return is now an INFO row (U-UNSUP-DF-INFO), not asserted; INT 15h and INT 1Ah still assert DF as it went in.
  - R1 finds the unsupported exit with or without B1-15's call int15_if between mov ah, 86h and stc (the old pattern no longer exists, so R1 was could-not-run).
Superseded 2026-10-24 (kept as the record): the IF bullet above (IF on return = the live IF at the handler's entry), "DF as it went in" for INT 13h, and R1's
single pattern.
Exit 1 on any FAIL or NOT CAUGHT; 2 when nothing ran (could-not-run only, never PASS)."""
import sys, time, pathlib, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests'))
from harness import *
from memmodel import B1M, cmos_b1
from ata_model import AtaDev, AtaIde
from unicorn.x86_const import (UC_X86_REG_AX, UC_X86_REG_BX, UC_X86_REG_CX, UC_X86_REG_DX, UC_X86_REG_SI, UC_X86_REG_DI, UC_X86_REG_BP,
                               UC_X86_REG_DS, UC_X86_REG_ES, UC_X86_REG_SS, UC_X86_REG_SP, UC_X86_REG_CS, UC_X86_REG_EFLAGS)

BOARDS = ('pb686', '86box-neat')
args = sys.argv[1:]
boards = [a for a in args if a in BOARDS] or list(BOARDS)
tally = collections.Counter()
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:600])
def red(name, failed, msg=''):
    tally['PASS' if failed else 'FAIL'] += 1
    print('PASS RED' if failed else 'FAIL RED NOT CAUGHT', name, '|', str(msg)[:600])
def info(name, msg=''):
    print('INFO', name, '|', str(msg)[:600])
def cnr(name, why):
    tally['CNR'] += 1
    print('COULD-NOT-RUN', name, '|', why)

CF, TF, IF, DF = 0x1, 0x100, 0x200, 0x400
SP0 = 0x100 - 6
# the input values: every register the answer must not change carries one of these
KEEP = (('bx', UC_X86_REG_BX, 0x1357), ('cx', UC_X86_REG_CX, 0x2468), ('si', UC_X86_REG_SI, 0x48D0), ('di', UC_X86_REG_DI, 0x5AE1),
        ('bp', UC_X86_REG_BP, 0x6B02), ('ds', UC_X86_REG_DS, 0x0050), ('es', UC_X86_REG_ES, 0x1234))
DL80 = 0x0080       # fixed disk 80h: the INT 13h input in DX (DH = 0, DL = 80h); DX is checked against this
LIVE, PUSHED = 0x0002 | DF, 0x0002 | IF | DF            # entry flags (IF clear, DF set); the caller word pushed with IF set


def posted(img, syms):
    m = B1M(img, syms, cmos_b1(), ram_kb=1024, poison=False)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], b'\xC3')
    m.add_card(0x3D4); m.ide = AtaIde(master=boot_disk()); m.extra = []
    cs, ip = m.boot(0xF0000 + syms['int19'], max_insn=150_000_000, max_resets=40)
    m.reached = (cs, ip) == (0xF000, syms['int19'])
    return m


def boot_disk(sectors=4096):
    b = bytearray(sectors * 512); b[0:8] = b'T24DISK0'; b[0x1FE:0x200] = b'\x55\xAA'
    return AtaDev(sectors, lba=True, model='T24 TEST DISK', serial='T240001', content=bytes(b))


def probe(m, vec, ax, dx=0x0000, al=0xA5, pushed=PUSHED):
    """one INT through the IVT entry for vector `vec`, the caller word `pushed` on the stack; -> the registers and flags at the far return"""
    uc = m.uc
    ax = (ax & 0xFF00) | al
    for r, v in ((UC_X86_REG_AX, ax), (UC_X86_REG_DX, dx), (UC_X86_REG_ES, KEEP[6][2]), (UC_X86_REG_DS, KEEP[5][2]),
                 (UC_X86_REG_BX, KEEP[0][2]), (UC_X86_REG_CX, KEEP[1][2]), (UC_X86_REG_SI, KEEP[2][2]), (UC_X86_REG_DI, KEEP[3][2]), (UC_X86_REG_BP, KEEP[4][2]),
                 (UC_X86_REG_SS, 0x30), (UC_X86_REG_SP, SP0)):
        uc.reg_write(r, v)
    uc.mem_write(0x300 + SP0, m.stub.to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little') + pushed.to_bytes(2, 'little'))
    off, seg = int.from_bytes(uc.mem_read(vec * 4, 2), 'little'), int.from_bytes(uc.mem_read(vec * 4 + 2, 2), 'little')
    uc.reg_write(UC_X86_REG_CS, seg); uc.reg_write(UC_X86_REG_EFLAGS, LIVE)
    uc.emu_start((seg << 4) + off, 0xF0000 + m.stub, 0, 2_000_000)
    r = {'ax': uc.reg_read(UC_X86_REG_AX), 'dx': uc.reg_read(UC_X86_REG_DX), 'fl': uc.reg_read(UC_X86_REG_EFLAGS),
         'ss': uc.reg_read(UC_X86_REG_SS), 'sp': uc.reg_read(UC_X86_REG_SP), 'in_ax': ax, 'in_dx': dx,
         'st74': m.mem(0x474, 1)[0]}
    for n, reg, _v in KEEP: r[n] = uc.reg_read(reg)
    return r


def answer(r, want_ah, want_cf, want_ah_is_entry=False, check_df=True):
    """-> list of the problems with the answer (empty = the documented answer); check_df=False for INT 13h (the contract says nothing on DF)"""
    bad = []
    want = (r['in_ax'] >> 8) if want_ah_is_entry else want_ah
    if r['ax'] >> 8 != want: bad.append('AH=%02X (want %02X)' % (r['ax'] >> 8, want))
    if (r['fl'] & CF) != want_cf: bad.append('CF=%d (want %d)' % (r['fl'] & CF, want_cf))
    if r['ax'] & 255 != r['in_ax'] & 255: bad.append('AL=%02X changed' % (r['ax'] & 255))
    if r['dx'] != r['in_dx']: bad.append('DX=%04X changed' % r['dx'])
    for n, _reg, v in KEEP:
        if r[n] != v: bad.append('%s=%04X changed' % (n, r[n]))
    if r['ss'] != 0x30 or r['sp'] != SP0 + 6: bad.append('SS:SP=%04X:%04X' % (r['ss'], r['sp']))
    if r['fl'] & TF: bad.append('TF=1')
    if check_df and (r['fl'] & DF) != (LIVE & DF): bad.append('DF changed')
    return bad


def flags_if(r):
    """IF on return, as the live flags carry it"""
    return bool(r['fl'] & IF)


# (row, vector, AX input, DX input, the documented AH on return (None = as entered), CF, extra: 40:74 check)
UNSUPPORTED = (
    ('U1a INT 15h AX=8400h joystick', 0x15, 0x8400, 0x0000, 0x86, 1, False),
    ('U1b INT 15h AX=C100h EBDA segment', 0x15, 0xC100, 0x0000, 0x86, 1, False),
    ('U1c INT 15h AX=C200h pointing device', 0x15, 0xC200, 0x0000, 0x86, 1, False),
    ('U2a INT 15h AX=E801h memory map', 0x15, 0xE801, 0x0000, 0x86, 1, False),
    ('U2b INT 15h AX=E820h memory map', 0x15, 0xE820, 0x0000, 0x86, 1, False),
    ('U2c INT 15h AX=E881h memory map', 0x15, 0xE881, 0x0000, 0x86, 1, False),
    ('U3a INT 13h AH=05h DL=80h format track', 0x13, 0x0500, DL80, 0x0C, 1, True),
    ('U3b INT 13h AH=06h DL=80h format and set bad flags', 0x13, 0x0600, DL80, 0x0C, 1, True),
    ('U3c INT 13h AH=07h DL=80h format drive', 0x13, 0x0700, DL80, 0x0C, 1, True),
    ('U3x INT 1Ah AH=08h', 0x1A, 0x0800, 0x0000, None, 1, False),
)
# the RTC alarm, in this order on one machine: (row, AX, CF)
ALARM = (('U4a INT 1Ah AH=06h RTC alarm set', 0x0600, 0), ('U4b AH=06h again while it is on', 0x0600, 1), ('U4c AH=07h RTC alarm reset', 0x0700, 0),
         ('U4d AH=06h after 07h', 0x0600, 0))
# (row, vector, AX input, DX input, the AH a supported call returns, CF = 0 expected)
CONTROLS = (
    ('C1 control INT 15h AX=8800h (supported)', 0x15, 0x8800, 0x0000, 0x00),
    ('C2 control INT 13h AH=15h DL=80h (fixed disk type, supported)', 0x13, 0x1500, DL80, 0x03),
)


def rows(m, board):
    for name, vec, ax, dx, ah, cf, bda in UNSUPPORTED:
        r = probe(m, vec, ax, dx)
        bad = answer(r, ah, cf, want_ah_is_entry=ah is None, check_df=vec != 0x13)
        if bda and r['st74'] != 0x0C: bad.append('40:74=%02X (want 0C, the last-status byte of the .fail exit)' % r['st74'])
        check('U-UNSUP %s %s: AH=%s, CF=1, nothing else changed' % (board, name, 'as entered' if ah is None else '%02Xh' % ah), not bad,
              'AX=%04X FL=%04X' % (r['ax'], r['fl']) if not bad else '; '.join(bad))
        if vec == 0x13:   # D144 (fix-unsupif): the contract says nothing on DF for INT 13h; recorded, not asserted
            info('U-UNSUP-DF-INFO %s %s DF on return (no assertion)' % (board, name), 'entry DF=%d observed DF=%d' % (bool(LIVE & DF), bool(r['fl'] & DF)))
        if vec == 0x15:   # requires M17_NO_INT15IF undefined (lane b115-int15if; D145 item 4): IF on return equals the caller word's IF
            for caller_if in (0, 1):
                ri = probe(m, vec, ax, dx, pushed=(PUSHED & ~IF) | (IF if caller_if else 0))
                check('U-UNSUP-IF %s %s IF on return = IF on entry, caller IF=%d (requires M17_NO_INT15IF undefined)' % (board, name, caller_if),
                      flags_if(ri) == bool(caller_if), 'caller IF=%d return IF=%d' % (caller_if, flags_if(ri)))
        else:             # INT 13h and INT 1Ah: recorded, not asserted
            info('U-UNSUP-IF-INFO %s %s IF on return (no assertion)' % (board, name), 'entry IF=%d observed IF=%d' % (bool(LIVE & IF), flags_if(r)))
    for name, ax, cf in ALARM:
        r = probe(m, 0x1A, ax, 0x0000)
        bad = answer(r, None, cf, want_ah_is_entry=True)
        check('U-ALARM %s %s: CF=%d, AH and the registers unchanged' % (board, name, cf), not bad, 'AX=%04X FL=%04X' % (r['ax'], r['fl']) if not bad else '; '.join(bad))
    for name, vec, ax, dx, want in CONTROLS:
        r = probe(m, vec, ax, dx)
        ok = (r['fl'] & CF) == 0 and (r['ax'] >> 8) == want and r['ss'] == 0x30 and r['sp'] == SP0 + 6
        check('U-UNSUP-CTRL %s %s: AH=%02Xh, CF=0 (the probe can see a clear CF)' % (board, name, want), ok, 'FL=%04X AX=%04X' % (r['fl'], r['ax']))


def mutant(img, syms):
    """R1: the INT 15h unsupported exit's stc -> clc (mov ah,86h / stc / retf 2 is the only place with this pattern in int15)."""
    lo, hi = syms['int15'], syms.get('int15.k4f', syms['int15'] + 0x200)
    import re
    seg = bytes(img[lo:hi])
    # mov ah, 86h, then (B1-15) call int15_if (E8h rel16) or nothing, then stc, retf 2
    hits = list(re.finditer(re.escape(b'\xB4\x86') + b'(?:\xE8..)?' + re.escape(b'\xF9\xCA\x02\x00'), seg, re.S))
    if len(hits) != 1: return None
    b = bytearray(img); b[lo + hits[0].end() - 4] = 0xF8          # F9h stc -> F8h clc
    return bytes(b)


def drive_no_int15if(board):
    """R2: under -DM17_NO_INT15IF (the M16 exits) every caller IF = 0 row must FAIL: the unsupported exit returns the gate's STI"""
    try: img, syms = build(('-DM17_NO_INT15IF',), board=board)
    except SystemExit as e: cnr('R2 %s build' % board, str(e)[-200:]); return
    finally: build((), board=board)          # leave the FULL image and its symbols.map last (vbuild convention)
    m = posted(img, syms)
    if not m.reached: cnr('R2 %s' % board, 'POST of the -DM17_NO_INT15IF build did not reach INT 19h'); return
    for name, vec, ax, dx, _ah, _cf, _bda in UNSUPPORTED:
        if vec != 0x15: continue
        ri = probe(m, vec, ax, dx, pushed=PUSHED & ~IF)
        red('R2 %s -DM17_NO_INT15IF %s caller IF=0: the IF row must FAIL' % (board, name), flags_if(ri) != False, 'return IF=%d' % flags_if(ri))


def main():
    t0 = time.time()
    for board in boards:
        try: img, syms = build((), board=board)
        except SystemExit as e: cnr('%s build' % board, str(e)[-200:]); continue
        m = posted(img, syms)
        if not m.reached:
            cnr('%s POST' % board, 'POST did not reach INT 19h: every row on this board is could-not-run')
            continue
        rows(m, board)
        if board == boards[0]:
            bi = mutant(img, syms)
            if bi is None: cnr('R1 %s' % board, 'the mov ah,86h / stc / retf 2 pattern is not unique in int15: the mutant is not built')
            else:
                mr = posted(bi, syms)
                if not mr.reached: cnr('R1 %s' % board, 'POST of the mutant did not reach INT 19h')
                else:
                    r = probe(mr, 0x15, 0x8400)
                    bad = answer(r, 0x86, 1)
                    red('R1 %s stc -> clc in the unsupported exit: U1a must FAIL' % board, bool(bad), '; '.join(bad) or 'CF=0 came back, no answer problem')
            drive_no_int15if(board)
    print('--- %d PASS, %d FAIL, %d COULD-NOT-RUN in %.0fs' % (tally['PASS'], tally['FAIL'] + tally['NOT CAUGHT'], tally['CNR'], time.time() - t0))
    sys.exit(1 if tally['FAIL'] or tally['NOT CAUGHT'] else (2 if tally['CNR'] and not tally['PASS'] else 0))


if __name__ == '__main__':
    main()
