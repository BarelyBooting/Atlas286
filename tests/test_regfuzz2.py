# SPDX-License-Identifier: MIT
"""D329 item 5 (AR-136): the REDs of tools/regfuzz2.py (the register fuzzer extended to the other BIOS interrupts) and the reproducers of what it found.
Evidence label U (Unicorn; NOT 86Box, NOT iron).

    python tests/test_regfuzz2.py [--board pb686] [--seed N] [--ext N] [--deep N]

REDs.  Every check regfuzz2.py adds is driven both ways on the same call seeds, as tests/test_regfuzz.py does for regfuzz.py's own: BROKEN (a stub handler
written into free ROM space of the image in the emulator, the vector pointed at it; the built file is not touched) must make that check FAIL on at least
one call, and CLEAN (the build as it is, the same seeds) must leave it at zero.  The stub REDs run on --board only (they test the judge, not board code).
  RED-HWKEEP   INT 1Ch  INC AX; IRET                       X-HWKEEP (a register)
  RED-HWFL     INT 1Bh  STC; RETF 2                        X-HWKEEP (the flags word)
  RED-TICK     INT 08h  IRET                               X-TICK and X-EOI08
  RED-KEY      INT 09h  PUSH AX; IN AL,60h; POP AX; IRET   X-KEY (the key is read and dropped)
  RED-SPUR     INT 0Bh  an EOI to 20h; IRET                X-SPUR
  RED-287      INT 75h  IRET                               X-287
  RED-IRQ9     INT 71h  IRET                               X-IRQ9
  RED-PRTSC    INT 05h  50:00 = 01h; IRET                  X-PRTSC
  RED-CFAH40   INT 40h  STC; MOV AH,0; RETF 2              X-CFAH40
  RED-10       INT 10h  a byte to B800:0000, AX BX CX DX = BEEFh; IRET     D-10KEEP D-10UNS D-1003 D-1005 D-100F
  RED-13       INT 13h  XOR AX,AX; CLC; RETF 2             D-1302 D-1308 D-1315 D-1341 D-1348
  RED-15       INT 15h  MOV AX,1; CLC; RETF 2              D-1588 D-15C0 D-1587
  RED-16       INT 16h  MOV AX,1234h; IRET                 D-1600 D-1601 D-1602 D-1605
  RED-1A       INT 1Ah  AX CX DX = 1234h; CLC; RETF 2      D-1A00 to D-1A05
Findings, fixed under M19_NO_RF2 (src/core/int10c1.asm c1_inpage, commit 00552322; D329 item 6: replayed by Claude, then fixed on m19/rf2).  Each row is judged by
regfuzz.py's I-WRITE (RED-WRITE in tests/test_regfuzz.py drives it both ways) and has a CONTROL beside it that must PASS, on EVERY board of boards/:
  F-RF2        INT 10h AH=13h AL=00h BH=3 DX=FFFFh CX=1 (ES:BP one character): no write outside video memory.
  F-RF2-CTL    the same with DX=184Fh (the last cell of page 3): PASS.
  F-RF3        INT 10h AH=02h BH=3 DX=FFFFh, AH=05h AL=3, then AH=0Eh AL=41h: no write outside video memory.
  F-RF3-CTL    the same with DX=184Fh: PASS.
  RED-RF2      the same four rows on the -DM19_NO_RF2 build of every board: F-RF2 and F-RF3 must FAIL and both controls PASS.
  FUZZ         ext and deep, the bounded run (--seed, --ext / --deep calls) on the clean build of every board: no failing call.  WAIT calls are COULD-NOT-RUN,
               counted apart; a run where every call was a WAIT is a FAIL.  The deep run can draw an F-RF2/F-RF3 call: its FAIL names the seed.
Exit 1 on any FAIL or RED not caught, else 2 on any COULD-NOT-RUN, else 0."""
import sys, pathlib, collections, argparse
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
import regfuzz as R
import regfuzz2 as Q
from test_regfuzz import Stub, all_boards

T = collections.Counter()


def line(kind, name, msg=''):
    T[kind] += 1
    print(kind, name, '|', msg)
    sys.stdout.flush()


H = bytes.fromhex
REDS = (   # name, vector, stub, part, calls, the checks it must break
    ('RED-HWKEEP', 0x1C, H('40CF'), 'ext', 40, ('X-HWKEEP',)),
    ('RED-HWFL', 0x1B, H('F9CA0200'), 'ext', 40, ('X-HWKEEP',)),
    ('RED-TICK', 0x08, H('CF'), 'ext', 40, ('X-TICK', 'X-EOI08')),
    ('RED-KEY', 0x09, H('50E46058CF'), 'ext', 80, ('X-KEY',)),
    ('RED-SPUR', 0x0B, H('50B020E62058CF'), 'ext', 40, ('X-SPUR',)),
    ('RED-287', 0x75, H('CF'), 'ext', 40, ('X-287',)),
    ('RED-IRQ9', 0x71, H('CF'), 'ext', 40, ('X-IRQ9',)),
    ('RED-PRTSC', 0x05, H('1E50B850008ED8C606000001581FCF'), 'ext', 60, ('X-PRTSC',)),
    ('RED-CFAH40', 0x40, H('F9B400CA0200'), 'ext', 60, ('X-CFAH40',)),
    ('RED-10', 0x10, H('06BF00B88EC726C60600000107') + H('B8EFBE89C389C189C2CF'), 'deep', 170, ('D-10KEEP', 'D-10UNS', 'D-1003', 'D-1005', 'D-100F')),
    ('RED-13', 0x13, H('31C0F8CA0200'), 'deep', 90, ('D-1302', 'D-1308', 'D-1315', 'D-1341', 'D-1348')),
    ('RED-15', 0x15, H('B80100F8CA0200'), 'deep', 60, ('D-1588', 'D-15C0', 'D-1587')),
    ('RED-16', 0x16, H('B83412CF'), 'deep', 90, ('D-1600', 'D-1601', 'D-1602', 'D-1605')),
    ('RED-1A', 0x1A, H('B8341289C189C2F8CA0200'), 'deep', 90, ('D-1A00', 'D-1A01', 'D-1A02', 'D-1A03', 'D-1A04', 'D-1A05')),
)


def seq(x, setup, last, mem=()):
    """the setup calls (the first from the snapshot), then the last INT 10h call -> the I-WRITE problems of the last call"""
    w, pop = x.w, x.pop
    for i, (vec, regs) in enumerate(setup):
        R.run_call(w, R.explicit(pop, vec, regs), keep=i > 0)
    c = R.explicit(pop, 0x10, last, setup=list(mem))
    o = R.run_call(w, c, keep=bool(setup))
    return [b for b in R.check(pop, c, o) if b[0] in ('I-WRITE', 'I-RET', 'I-EXEC')]


STR = ((0x30000, b'R' * 16),)          # ES:BP = 3000:0000, the string of AH=13h (outside every other area)


def finding_rows(x):
    out = []
    for rid, dx in (('F-RF2', 0xFFFF), ('F-RF2-CTL', 0x184F)):
        bad = seq(x, [], {'ax': 0x1300, 'bx': 0x0307, 'cx': 1, 'dx': dx, 'es': 0x3000, 'bp': 0}, STR)
        out.append((rid, not bad, 'AX=1300h BX=0307h CX=0001h DX=%04Xh ES:BP=3000:0000: %s' % (dx, bad[0][1][:150] if bad else 'no write outside video memory')))
    for rid, dx in (('F-RF3', 0xFFFF), ('F-RF3-CTL', 0x184F)):
        bad = seq(x, [(0x10, {'ax': 0x0200, 'bx': 0x0300, 'dx': dx}), (0x10, {'ax': 0x0503})], {'ax': 0x0E41, 'bx': 0x0307})
        out.append((rid, not bad, 'AH=02h BH=3 DX=%04Xh, AX=0503h, then AX=0E41h: %s' % (dx, bad[0][1][:150] if bad else 'no write outside video memory')))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--board', default='pb686')
    ap.add_argument('--seed', type=int, default=329)
    ap.add_argument('--ext', type=int, default=1500)
    ap.add_argument('--deep', type=int, default=300)
    a = ap.parse_args()
    x = Q.X(a.board)
    if x.w is None:
        line('COULD-NOT-RUN', 'world', 'POST of %s did not reach INT 19h' % a.board)
        sys.exit(2)
    if not x.ext:
        line('COULD-NOT-RUN', 'population', 'empty ext population: a refusal, not a pass')
        sys.exit(2)
    print('INFO board %s, run seed %d; ext vectors %s' % (a.board, a.seed, ' '.join('%02Xh' % v for v in x.ext)))
    quiet = lambda *_: None
    for name, vec, code, part, n, checks in REDS:
        st = Stub(x.w, vec, code)
        broken, _, _, _, seeds = Q.fuzz(x, a.seed, n, part, out=quiet, only_vec=vec)
        st.undo()
        clean, _, _, _, _ = Q.fuzz(x, a.seed, n, part, out=quiet, seeds=seeds)
        for cid in checks:
            ok = broken.get(cid, 0) > 0 and clean.get(cid, 0) == 0
            line('PASS' if ok else 'FAIL', '%s %s' % (name, cid), '%s: broken %d on INT %02Xh (%d calls), clean %d on the same seeds%s' % (
                'caught' if ok else 'NOT CAUGHT' if not broken.get(cid) else 'clean side not clean', broken.get(cid, 0), vec, len(seeds), clean.get(cid, 0),
                '' if not clean else ' (clean side: %s)' % ', '.join('%s %d' % kv for kv in sorted(clean.items()))))
    for board in all_boards():
        xb = x if board == a.board else Q.X(board)
        if xb.w is None:
            line('COULD-NOT-RUN', 'board %s' % board, 'POST did not reach INT 19h')
            continue
        for rid, ok, msg in finding_rows(xb):
            line('PASS' if ok else 'FAIL', '%s %s' % (rid, board), msg)
        xr = Q.X(board, ('-DM19_NO_RF2',))          # RED-RF2: the code before the fix, the same rows
        if xr.w is None:
            line('COULD-NOT-RUN', 'RED-RF2 %s' % board, 'POST of the -DM19_NO_RF2 build did not reach INT 19h')
        else:
            red = finding_rows(xr)
            main_rows = [rid for rid, _ok, _m in red if '-CTL' not in rid]
            main_failed = [rid for rid, ok, _m in red if '-CTL' not in rid and not ok]
            ctl_bad = [rid for rid, ok, _m in red if '-CTL' in rid and not ok]
            caught = bool(main_rows) and main_failed == main_rows and not ctl_bad
            line('PASS' if caught else 'FAIL', 'RED-RF2 %s -DM19_NO_RF2' % board, '%s: main rows failing %s of %s; controls failing %s' % (
                'caught' if caught else 'NOT CAUGHT', ' '.join(main_failed) or 'none', ' '.join(main_rows), ' '.join(ctl_bad) or 'none'))
        for part, n in (('ext', a.ext), ('deep', a.deep)):
            counts, ran, findings, _, _ = Q.fuzz(xb, a.seed, n, part)
            waits = counts.get('WAIT', 0)
            line('PASS' if not findings and ran > waits else 'FAIL', 'FUZZ-%s %s seed %d' % (part, board, a.seed),
                 '%d call(s), %d failing, %d COULD-NOT-RUN (WAIT)%s' % (ran, len(findings), waits, '' if not findings else '; ' + ', '.join(
                     '%s %d' % kv for kv in sorted(counts.items()) if kv[0] != 'WAIT')))
    R.build((), board=a.board)                      # leave the default image and its symbols.map last
    print('RESULT test_regfuzz2: %d PASS, %d FAIL, %d COULD-NOT-RUN' % (T['PASS'], T['FAIL'], T['COULD-NOT-RUN']))
    sys.exit(1 if T['FAIL'] else 2 if T['COULD-NOT-RUN'] else 0)


if __name__ == '__main__':
    main()
