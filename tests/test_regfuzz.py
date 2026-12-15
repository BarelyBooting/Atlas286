# SPDX-License-Identifier: MIT
"""D310 item 8 (AR-116): the REDs of tools/regfuzz.py, and the reproducers of what it found.  Evidence label U (Unicorn; NOT 86Box, NOT iron).

    python tests/test_regfuzz.py [--board pb686|86box-neat] [--seed N] [--calls N] [--fuzz N]

REDs.  Every invariant of the fuzzer is driven both ways on the same calls: BROKEN (a stub handler in the harness, or a -D switch already in src) must
make that invariant FAIL on at least one call, and CLEAN (the build as it is, the same call seeds) must leave it at zero.  A RED passes only when both
hold.  The stubs are written into free ROM space of the image in the emulator (a patched copy; the built file is not touched) and the IVT entry
is pointed at them, then the world is snapshotted again; the clean side restores the original bytes and vector.
  RED-RET    INT 1Ah  jmp $                                       I-RET    (never returns)
  RED-STACK  INT 11h  AX = 40:10, then RETF (the flags word left) I-STACK
  RED-EXEC   INT 12h  far jump to RAM 0000:05F0 (AX = 40:13; IRET) I-EXEC
  RED-WRITE  INT 12h  writes 0000:05F8, then AX = 40:13; IRET     I-WRITE
  RED-KEEP   INT 12h  XOR SI,SI, then AX = 40:13; IRET            I-KEEP
  RED-TF     INT 12h  sets TF in the caller's flags word; IRET    I-TF
  RED-CFAH   INT 13h  STC; MOV AH,0; RETF 2                       I-CFAH
  RED-CONV   INT 1Ah  CLC; RETF 2 (AH as entered, CF clear)      I-CONV   (contract: 06h-0Fh and every AH above 05h return CF=1)
  RED-HLT    INT 15h  STI; HLT, explicit AX=8600h, caller IF=0    I-CONV   (R25: the 86h wait HLTs only for a caller with IF = 1)
  RED-F1     -DNO_F1_13H09 (src/core/int13.asm): INT 13h AH=05h/06h/07h DL=80h fall through to AH=01h   I-CONV (contract: AH=0Ch CF=1)
The stub REDs and RED-F1 run on --board only: they drive the fuzzer's judge with a harness stub, not board code.
F-RF1 (found by this fuzzer 2026-11-18: INT 10h AH=09h/0Ah with a count past the page wrote on through video memory into C0000h; before the fix
`python tools/regfuzz.py --seed 310` gave four such calls on pb686, the first `--call 0x68185A51`).  Fixed under M19_NO_RF1 (src/core/int10c1.asm
c1_clamp; AR-134 item 1: the published interface sets no limit on CX, the clamp is Atlas's choice).  Rows, on EVERY board of boards/ (D317; the code
is identical on every board, so one would do, and all are run):
  RF1-A      mode 3 page 0 from 0,0, AH=0Ah CX=4001h: no write outside video memory, the next page's first word (a marker) untouched, the page's last
             cell written.  RF1-B the same for AH=09h.
  RF1-C      page 2, cursor on its last cell (24,79), AH=0Ah CX=FFFFh: that cell written, page 3's first word untouched.
  RF1-D      mode 1 (the 800h page), from 0,0, CX = the page's cells + 1: page 1's first word untouched, the last cell written.
  RF1-CTL1   CX = the page's cells exactly: the last cell written (a legal count is not cut short).
  RF1-CTL2   mode 4 (graphics), AH=0Ah CX=FFFFh from 0,0: only character row 0 changes (c1_fgw already stops at the last column; no clamp needed).
  RED-RF1    the same rows on the -DM19_NO_RF1 build: every main row must FAIL and both controls PASS.
  FUZZ       the bounded fuzz run (--fuzz calls, run seed --seed) on the clean build: no call that ran to an end broke an invariant.  Calls that end
             on a HLT with IF=1 are COULD-NOT-RUN (WAIT) and counted apart; a run where every call was a WAIT is a FAIL, never a pass.
Page lengths and columns are read from the BDA the mode set left (40:4C, 40:4A), never typed.
Exit 1 on any FAIL or RED not caught, else 2 on any COULD-NOT-RUN, else 0."""
import sys, pathlib, random, collections, argparse
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
import regfuzz as R

T = collections.Counter()


def line(kind, name, msg=''):
    T[kind] += 1
    print(kind, name, '|', msg)
    sys.stdout.flush()


def free_run(w, need, avoid):
    """offset in F000 of a run of >= need FFh bytes in the loaded ROM that does not touch [avoid[0], avoid[1])"""
    rom = bytes(w.m.mem(0xF0000, 0x10000))
    run = 0
    for i, b in enumerate(rom):
        run = run + 1 if b == 0xFF else 0
        if run == need + 16:
            lo = i - run + 9
            if (lo + need <= avoid[0] or lo >= avoid[1]) and not any(lo <= p < lo + need for p in (w.m.balance[0] if w.m.balance else ())):
                return lo
            run = 0
    return None


class Stub:
    """a handler written into free ROM space and hooked into the IVT; undo() puts the bytes and the vector back"""
    def __init__(self, w, vec, code, ram=()):
        self.w, self.vec = w, vec
        self.off = free_run(w, len(code), (w.stub - 16, w.stub + 16))
        if self.off is None:
            raise RuntimeError('no free ROM run for the stub')
        self.saved = [(0xF0000 + self.off, bytes(w.m.mem(0xF0000 + self.off, len(code)))), (vec * 4, bytes(w.m.mem(vec * 4, 4)))]
        self.saved += [(a, bytes(w.m.mem(a, len(d)))) for a, d in ram]
        self.vector = w.vectors[vec]
        w.restore()
        w.m.uc.mem_write(0xF0000 + self.off, bytes(code))
        w.m.uc.ctl_remove_cache(0xF0000 + self.off, 0xF0000 + self.off + len(code))     # Unicorn keeps translated blocks: an older stub there would run
        w.m.uc.mem_write(vec * 4, self.off.to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little'))
        for a, d in ram:
            w.m.uc.mem_write(a, bytes(d))
        w.vectors[vec] = (0xF000, self.off)
        w.snap()

    def undo(self):
        w = self.w
        w.restore()
        for a, d in self.saved:
            w.m.uc.mem_write(a, d)
            w.m.uc.ctl_remove_cache(a, a + len(d))
        w.vectors[self.vec] = self.vector
        w.snap()


def batch(w, pop, vec, seed, n, seeds=None):
    """n calls on vector vec -> (invariant counts, the call seeds run)"""
    rng = random.Random(seed)
    out, ran = collections.Counter(), []
    tries = 0
    while len(ran) < n and tries < n * 400:
        tries += 1
        cs = seeds[len(ran)] if seeds is not None else rng.getrandbits(32)
        call = R.gen(random.Random(cs), pop)
        if seeds is None and call['vec'] != vec:
            continue
        o = R.run_call(w, call)
        for inv, _d in R.check(pop, call, o):
            out[inv] += 1
        ran.append(cs)
    return out, ran


def calls(w, pop, specs):
    out = collections.Counter()
    for vec, regs, flags in specs:
        c = R.explicit(pop, vec, regs, flags=flags)
        for inv, _d in R.check(pop, c, R.run_call(w, c)):
            out[inv] += 1
    return out


GOOD12 = bytes.fromhex('1EB840008ED8A113001FCF')          # push ds; mov ax,40h; mov ds,ax; mov ax,[13h]; pop ds; iret
REDS = (
    ('RED-RET', 'I-RET', 0x1A, bytes.fromhex('EBFE'), ()),
    ('RED-STACK', 'I-STACK', 0x11, bytes.fromhex('1EB840008ED8A110001FCB'), ()),
    ('RED-EXEC', 'I-EXEC', 0x12, bytes.fromhex('EAF0050000'), ((0x5F0, GOOD12),)),
    ('RED-WRITE', 'I-WRITE', 0x12, bytes.fromhex('1E31C08ED8C606F805AA1F') + GOOD12, ()),
    ('RED-KEEP', 'I-KEEP', 0x12, bytes.fromhex('31F6') + GOOD12, ()),
    ('RED-TF', 'I-TF', 0x12, bytes.fromhex('5589E5814E0600015D') + GOOD12, ()),
    ('RED-CFAH', 'I-CFAH', 0x13, bytes.fromhex('F9B400CA0200'), ()),
    ('RED-CONV', 'I-CONV', 0x1A, bytes.fromhex('F8CA0200'), ()),
)
HLT_CALLS = [(0x15, {'ax': 0x8600, 'cx': 0, 'dx': dx}, 0x0002) for dx in (0x0001, 0x0100, 0x4000)]
F1_CALLS = [(0x13, {'ax': ah << 8 | 1, 'cx': 0x0001, 'dx': 0x0080, 'si': 0x1234, 'di': 0x5678, 'bp': 0x9ABC, 'ds': 0x2000, 'es': 0x3000}, 0x0002)
            for ah in (0x05, 0x06, 0x07)]


def both(name, inv, broken, clean, what):
    ok = broken.get(inv, 0) > 0 and clean.get(inv, 0) == 0
    line('PASS' if ok else 'FAIL', '%s %s' % (name, inv), '%s: broken %d failure(s) on %s (other invariants: %s); clean %d on the same calls%s' % (
        'caught' if ok else 'NOT CAUGHT' if not broken.get(inv) else 'clean side not clean', broken.get(inv, 0), what,
        ', '.join('%s %d' % kv for kv in sorted(broken.items()) if kv[0] != inv) or 'none', clean.get(inv, 0),
        '' if not clean else ' (clean side: %s)' % ', '.join('%s %d' % kv for kv in sorted(clean.items()))))


def all_boards():
    """the boards of boards/ (each with a board.json), pb686 and 86box-neat first: derived, never typed"""
    first = ('pb686', '86box-neat')
    have = sorted(p.name for p in (ROOT / 'boards').iterdir() if (p / 'board.json').is_file())
    return [b for b in first if b in have] + [b for b in have if b not in first]


def seq(w, pop, setup, last, marks=()):
    """run the setup calls (the first from the snapshot, the rest from the state left), poke a 2-byte marker 5Ah A5h at each address of marks,
    then the last call -> (problems the invariants report for the last call, video memory A0000h-BFFFFh before it, after it)"""
    for i, (vec, regs) in enumerate(setup):
        R.run_call(w, R.explicit(pop, vec, regs), keep=i > 0)
    for a in marks:
        w.poke(a, MARK)
    before = bytes(w.m.mem(0xA0000, 0x20000))
    c = R.explicit(pop, 0x10, last)
    o = R.run_call(w, c, keep=bool(setup))
    return R.check(pop, c, o), before, bytes(w.m.mem(0xA0000, 0x20000))


MARK = bytes([0x5A, 0xA5])
CGA = 0xB8000


def vb(img, a, n=2):
    return img[a - 0xA0000:a - 0xA0000 + n]


def bda_after(w, pop, setup):
    """the BDA once the setup calls have run (the page length 40:4C and the columns 40:4A come from here, never typed)"""
    for i, (vec, regs) in enumerate(setup):
        R.run_call(w, R.explicit(pop, vec, regs), keep=i > 0)
    return bytes(w.m.mem(0x400, 0x100))


def rf1_rows(w, pop):
    """-> [(row id, ok, detail)].  The main rows (RF1-A to RF1-D) hold only with the clamp; the controls (-CTLn) hold with and without it."""
    out = []
    home = [(0x10, {'ax': 0x0200, 'bx': 0, 'dx': 0})]
    # RF1-A / RF1-B: mode 3 as POST left it, page 0, cursor 0,0, CX=4001h (one cell more than video memory holds from there)
    for rid, ah, ch in (('RF1-A', 0x0A, 0x41), ('RF1-B', 0x09, 0x42)):
        d = bda_after(w, pop, home)
        L = int.from_bytes(d[0x4C:0x4E], 'little')
        bad, b0, b1 = seq(w, pop, home, {'ax': ah << 8 | ch, 'bx': 0x0007, 'cx': 0x4001}, marks=(CGA + L,))
        wr = [x for x in bad if x[0] == 'I-WRITE']
        ok = d[0x49] == 3 and not wr and vb(b1, CGA + L) == MARK and vb(b1, CGA + L - 2, 1) == bytes([ch])
        out.append((rid, ok, 'mode %d, AX=%04Xh BX=0007h CX=4001h from 0,0 of page 0: %s; page end %05Xh holds %s (marker 5aa5), last cell %05Xh = %s' % (
            d[0x49], ah << 8 | ch, wr[0][1][:90] if wr else 'no write outside video memory', CGA + L, vb(b1, CGA + L).hex(), CGA + L - 2,
            vb(b1, CGA + L - 2, 1).hex())))
    # RF1-C: page 2, cursor on its last cell (row 24, column 79), CX=FFFFh: that one cell is written and page 3 is untouched
    setc = [(0x10, {'ax': 0x0200, 'bx': 0x0200, 'dx': 0x184F})]
    d = bda_after(w, pop, setc)
    L, cols = int.from_bytes(d[0x4C:0x4E], 'little'), d[0x4A]
    cell = CGA + 2 * L + (24 * cols + 79) * 2
    bad, b0, b1 = seq(w, pop, setc, {'ax': 0x0A43, 'bx': 0x0207, 'cx': 0xFFFF}, marks=(CGA + 3 * L,))
    wr = [x for x in bad if x[0] == 'I-WRITE']
    ok = not wr and vb(b1, CGA + 3 * L) == MARK and vb(b1, cell, 1) == b'C'
    out.append(('RF1-C', ok, 'AX=0A43h BH=2 CX=FFFFh from row 24 column 79 of page 2: %s; page 3 start %05Xh holds %s, cell %05Xh = %s' % (
        wr[0][1][:90] if wr else 'no write outside video memory', CGA + 3 * L, vb(b1, CGA + 3 * L).hex(), cell, vb(b1, cell, 1).hex())))
    # RF1-D: mode 1 (40 columns, the smaller page), page 0 from 0,0, CX = the page's cells + 1: page 1 is untouched
    setd = [(0x10, {'ax': 0x0001})] + home
    d = bda_after(w, pop, setd)
    L = int.from_bytes(d[0x4C:0x4E], 'little')
    bad, b0, b1 = seq(w, pop, setd, {'ax': 0x0A44, 'bx': 0x0007, 'cx': L // 2 + 1}, marks=(CGA + L,))
    ok = d[0x49] == 1 and vb(b1, CGA + L) == MARK and vb(b1, CGA + L - 2, 1) == b'D'
    out.append(('RF1-D', ok, 'mode %d (40:4C = %04Xh), AX=0A44h CX=%04Xh from 0,0: page 1 start %05Xh holds %s, last cell %05Xh = %s' % (
        d[0x49], L, L // 2 + 1, CGA + L, vb(b1, CGA + L).hex(), CGA + L - 2, vb(b1, CGA + L - 2, 1).hex())))
    # CTL1: exactly the page's cells (a legal count is not cut short): the last cell is written, the next page untouched
    d = bda_after(w, pop, home)
    L = int.from_bytes(d[0x4C:0x4E], 'little')
    bad, b0, b1 = seq(w, pop, home, {'ax': 0x0A45, 'bx': 0x0007, 'cx': L // 2}, marks=(CGA + L,))
    ok = not bad and vb(b1, CGA + L - 2, 1) == b'E' and vb(b1, CGA + L) == MARK
    out.append(('RF1-CTL1', ok, 'mode 3, CX=%04Xh (the page exactly): last cell %05Xh = %s, %05Xh holds %s, invariants: %s' % (
        L // 2, CGA + L - 2, vb(b1, CGA + L - 2, 1).hex(), CGA + L, vb(b1, CGA + L).hex(), bad or 'none broken')))
    # CTL2: graphics (mode 4): AH=0Ah CX=FFFFh from 0,0 draws along character row 0 only and stops at the last column (c1_fgw, before and after the fix)
    setg = [(0x10, {'ax': 0x0004})] + home
    d = bda_after(w, pop, setg)
    bad, b0, b1 = seq(w, pop, setg, {'ax': 0x0A41, 'bx': 0x0003, 'cx': 0xFFFF})
    ch = [i + 0xA0000 for i in range(len(b0)) if b0[i] != b1[i]]
    rb = 4 * d[0x4A] * 2                                # bytes per bank for character row 0: 4 scan lines a bank, 40:4A columns, 2 bytes a column (mode 4)
    inrow = bool(ch) and all(CGA <= a < CGA + rb or CGA + 0x2000 <= a < CGA + 0x2000 + rb for a in ch)
    out.append(('RF1-CTL2', d[0x49] == 4 and not bad and inrow, 'mode %d, AX=0A41h BL=03h CX=FFFFh from 0,0: %d byte(s) changed, %05Xh-%05Xh, all in character row 0: %s; invariants: %s' % (
        d[0x49], len(ch), min(ch) if ch else 0, max(ch) if ch else 0, inrow, bad or 'none broken')))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--board', default='pb686')
    ap.add_argument('--seed', type=int, default=310)
    ap.add_argument('--calls', type=int, default=40)
    ap.add_argument('--fuzz', type=int, default=400, help='calls of the bounded fuzz run on each board')
    a = ap.parse_args()
    w, pop = R.make_world(a.board, (), 16_000_000)
    if w is None:
        line('COULD-NOT-RUN', 'world', 'POST of %s did not reach INT 19h' % a.board)
        sys.exit(2)
    if not pop.entries:
        line('COULD-NOT-RUN', 'population', 'empty: a refusal, not a pass')
        sys.exit(2)
    print('INFO board %s, run seed %d, %d calls per RED batch' % (a.board, a.seed, a.calls))
    for name, inv, vec, code, ram in REDS:
        st = Stub(w, vec, code, ram)
        broken, seeds = batch(w, pop, vec, a.seed, a.calls)
        st.undo()
        clean, _ = batch(w, pop, vec, a.seed, a.calls, seeds=seeds)
        both(name, inv, broken, clean, 'INT %02Xh' % vec)
    st = Stub(w, 0x15, bytes.fromhex('FBF4'))
    broken = calls(w, pop, HLT_CALLS)
    st.undo()
    clean = calls(w, pop, HLT_CALLS)
    both('RED-HLT', 'I-CONV', broken, clean, 'INT 15h AX=8600h, caller IF=0')
    clean = calls(w, pop, F1_CALLS)
    wf, pf = R.make_world(a.board, ('-DNO_F1_13H09',), 16_000_000)
    if wf is None:
        line('COULD-NOT-RUN', 'RED-F1', 'POST of the -DNO_F1_13H09 build did not reach INT 19h')
    else:
        both('RED-F1', 'I-CONV', calls(wf, pf, F1_CALLS), clean, 'INT 13h AH=05h/06h/07h DL=80h under -DNO_F1_13H09')
    # M19_NO_RF1 on every board (D317: a RED runs on every board whose build differs in the code under test; redboards.py of m19/board-coverage
    # finds c1_f09/c1_f0a identical on every board, so one board would do; every board of boards/ is run anyway, about ten seconds a board)
    for board in all_boards():
        wc, pc = (w, pop) if board == a.board else R.make_world(board, (), 16_000_000)
        wr, pr = R.make_world(board, ('-DM19_NO_RF1',), 16_000_000)
        if wc is None or wr is None:
            line('COULD-NOT-RUN', 'RF1 %s' % board, 'POST did not reach INT 19h (%s)' % ('clean' if wc is None else '-DM19_NO_RF1'))
            continue
        for rid, ok, msg in rf1_rows(wc, pc):
            line('PASS' if ok else 'FAIL', '%s %s' % (rid, board), msg)
        red_rows = rf1_rows(wr, pr)
        main_rows = [rid for rid, _ok, _m in red_rows if '-CTL' not in rid]
        main_failed = [rid for rid, ok, _m in red_rows if '-CTL' not in rid and not ok]
        ctl_bad = [rid for rid, ok, _m in red_rows if '-CTL' in rid and not ok]
        caught = bool(main_rows) and main_failed == main_rows and not ctl_bad
        line('PASS' if caught else 'FAIL', 'RED-RF1 %s -DM19_NO_RF1' % board, '%s: main rows failing %s of %s; controls failing %s' % (
            'caught' if caught else 'NOT CAUGHT', ' '.join(main_failed) or 'none', ' '.join(main_rows), ' '.join(ctl_bad) or 'none'))
        # the bounded fuzz run on the clean build: no call that ran to an end broke an invariant (WAIT calls are could-not-run, counted apart, never a pass)
        counts, n, findings, ran, depth = R.fuzz(wc, pc, a.seed, a.fuzz)
        waits = counts.get('WAIT', 0)
        line('PASS' if not findings and n > waits else 'FAIL', 'FUZZ %s seed %d' % (board, a.seed),
             '%d call(s), %d failing, %d COULD-NOT-RUN (WAIT: a HLT with IF=1, no interrupt model)%s' % (
                 n, len(findings), waits, '' if not findings else '; ' + ', '.join('%s %d' % kv for kv in sorted(counts.items()) if kv[0] != 'WAIT')))
    R.build((), board=a.board)                      # leave the default image and its symbols.map last
    print('RESULT test_regfuzz: %d PASS, %d FAIL, %d COULD-NOT-RUN' % (T['PASS'], T['FAIL'], T['COULD-NOT-RUN']))
    sys.exit(1 if T['FAIL'] else 2 if T['COULD-NOT-RUN'] else 0)


if __name__ == '__main__':
    main()
