# SPDX-License-Identifier: MIT
"""F-5170-LOSTPWR (2026-12-22): on a board that reads CMOS back (ibm5170), a clock that lost power keeps settings that pass every check, says so and resets
the clock; a blank (one repeated value) range is refused even when its sum fits.
    python tests/test_m20_lostpower.py       exit 0 all PASS, 1 a FAIL (or a RED not caught), 2 COULD-NOT-RUN
Evidence kind of every row: INJECTED FAULT in the CPU model (tests/m20fault.py).  NOT 86Box, NOT a 5170: how a real clock chip reports lost power is not shown.
Every rule is driven both ways: the row that must be kept has a neighbour that must be refused, and each rule compiled out must fail its own rows."""
import sys, os, pathlib, importlib.util
from concurrent.futures import ProcessPoolExecutor
ROOT = pathlib.Path(__file__).resolve().parent.parent
os.chdir(ROOT)
sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'tools')]
os.environ.pop('ATLAS_NASM_DEFS', None)
from m20fault import *
from test_m20_cmosfault import KM, ctext, DEL
import mkhelp

SIZES = (256, 512, 640)
ONLY = next((int(a[5:]) for a in sys.argv if a.startswith('--kb=')), None)      # --kb=512: that size only, no RED rows (a quick partial run, not the suite)
CLK = {0: 0x33, 2: 0x44, 4: 0x10, 7: 0x17, 8: 0x06, 9: 0x24}      # the clock before the boot: 2024-06-17 10:44:33
RESET = {2: 0x00, 4: 0x00, 7: 0x01, 8: 0x01, 9: 0x26, 0x32: 0x20}
SETTINGS = [r for r in range(0x10, 0x14)] + [0x39, 0x3A, 0x3C, 0x3D]    # what the user chose (14h-18h, 30h, 31h, 3Bh 6-4 and the sums are POST's)


def std_sum(c):
    s = sum(c[0x10:0x2E]); c[0x2E], c[0x2F] = s >> 8 & 255, s & 255


def atl_sum(c):
    s = sum(c[0x38:0x3E]); c[0x3E], c[0x3F] = s >> 8 & 255, s & 255


def chip(top, kind):
    c = cmos_valid(top)
    c[0x10] = 0x24; c[0x39] = c[0x39] ^ 1                         # not the defaults: floppy A 1.2 MB, B 1.44 MB as saved by a user; another boot order
    std_sum(c); atl_sum(c)
    for r, v in CLK.items(): c[r] = v
    if kind.endswith('/lost'): c[0x0D] = 0x00
    k = kind.split('/')[0]
    if k in ('std00', 'stdFF'):
        for i in range(0x10, 0x2E): c[i] = 0 if k == 'std00' else 0xFF
        std_sum(c)
    elif k == 'std00+1':                                          # the neighbour of std00: one byte differs, the sum fits
        for i in range(0x10, 0x2E): c[i] = 0
        c[0x10] = 0x24; std_sum(c)
    elif k == 'atlA2':
        for i in range(0x38, 0x3E): c[i] = 0xA2
        atl_sum(c)
    elif k == 'badstd': c[0x2F] ^= 0x55
    elif k == 'badatl': c[0x3F] ^= 0x55
    elif k == 'nosig': c[0x38] = 0x00; atl_sum(c)
    elif k in ('all00', 'allFF'):
        v = 0 if k == 'all00' else 0xFF
        for i in range(0x0E, 0x80): c[i] = v
    else: assert k == 'good', kind
    return c


KEPT, VALID, BAD, LOST, BLANK = 'kept', 'valid', 'bad', 'lost', 'blank'
# kind, what POST must decide, whether the clock must be reset
CASES = [('good/lost', KEPT, True), ('good/ok', VALID, False), ('std00+1/lost', KEPT, True), ('std00+1/ok', VALID, False),
         ('std00/lost', BLANK, True), ('std00/ok', BLANK, True), ('stdFF/lost', BLANK, True), ('stdFF/ok', BLANK, True), ('atlA2/lost', BLANK, True), ('atlA2/ok', BLANK, True),
         ('all00/lost', BLANK, True), ('allFF/lost', BLANK, True), ('all00/ok', BLANK, True), ('allFF/ok', BLANK, True),
         ('badstd/lost', LOST, True), ('badstd/ok', BAD, False), ('badatl/lost', LOST, True), ('badatl/ok', BAD, False), ('nosig/lost', LOST, True), ('nosig/ok', BAD, False)]
SETUP = [('good/lost', 's_ck1', 'hs_cr1'), ('good/ok', None, None), ('std00/ok', 's_cu1', 's_ck1'), ('all00/lost', 'hs_cr1', 's_ck1'), ('badstd/lost', 'hs_cr1', 's_ck1'), ('badstd/ok', 'hs_cb1', 's_ck1')]


def msgs(img, syms):
    return {k: ctext(img, syms, n) for k, n in dict(kept='s_rtc_kept', ok='s_cmos_ok', bad='s_cmos_bad', rtc='s_rtc_bad').items()}


def boot(a):
    img, syms, top, kind, want, clk, stay0 = a
    c = chip(top, kind); before = bytes(c); T = msgs(img, syms)
    notes = []; good = True
    for n in range(3 if stay0 else 2):
        f = (lambda m: setattr(m, 'vrt_sets', False),) if stay0 else ()
        prev = bytes(c)
        m, r = run(img, syms, top, c, faults=f); s = m.text()
        seen = {k for k, t in T.items() if t and t in s}
        w = want if n == 0 else KEPT if stay0 else VALID           # later starts: what the first one saved is valid; a chip that still reports lost power gets the kept line
        exp = {KEPT: {'kept'}, VALID: {'ok'}, BAD: {'bad'}, LOST: {'bad'}, BLANK: {'bad'}}[w]
        keep = w in (KEPT, VALID)
        same = [x for x in SETTINGS if (c[x] ^ prev[x]) & (0x8F if x == 0x3B else 0xFF)]
        ck = {x: c[x] for x in RESET}
        rst = ck == RESET
        want_rst = clk if n == 0 or stay0 else None
        if want_rst is None: ck_ok = all(c[x] == prev[x] for x in RESET)
        elif want_rst: ck_ok = rst
        else: ck_ok = all(c[x] == before[x] for x in CLK if x != 0)
        fd = 'FD' in r['p80']
        g = (r['booted'] and block_ok(m, r, top)[0] and seen == exp and (not same) == keep and ck_ok and sums_ok(c) and fd == (w == KEPT) and 'DF' not in r['p80']
             and not m.rom_writes and bool(c[0x0E] & 0x80) == (kind.endswith('/lost') and (n == 0 or stay0)))
        good &= g
        notes.append('start %d: %s lines %s changed %s clock %02X-%02X-%02X %02X:%02X 0Eh=%02X FD %s err %s' % (n + 1, 'ok' if g else 'WRONG', sorted(seen), ['%02X' % x for x in same], c[9], c[8], c[7], c[4], c[2], c[0x0E], fd, r['err']))
    return '%s %d KB%s: %s%s' % (kind, top, ', chip reports lost power at every start' if stay0 else '', want, ', clock reset' if clk else ', clock kept'), good, ' | '.join(notes)


def setup(a):
    img, syms, top, kind, show, hide = a
    m = KM(img, syms, chip(top, kind), top, [[DEL]])
    r = go(m, syms, max_insn=40_000_000, max_resets=6); s = m.text()
    t = lambda n: (lambda x: x and mkhelp.expand(x.encode('latin1')).decode('latin1'))(ctext(img, syms, n))   # 0.93 packs the phrases the Setup texts repeat
    every = [n for n in ('s_ck1', 's_cu1', 'hs_cr1', 'hs_cb1') if t(n) and t(n) in s]
    in_setup = m.prompts == 1 and not r['booted'] and r['err'] is None
    return 'Setup notice, %s %d KB: %s' % (kind, top, show or 'none'), in_setup and every == ([show] if show else []), 'in Setup %s, notices shown %s, err %s' % (in_setup, every, r['err'])


def main():
    if '--board' in sys.argv: raise SystemExit('ibm5170 only')
    B = {}
    for d in ((), ('-DBUG_M20_LP_DEFAULTS',), ('-DBUG_M20_UNIF_OK',), ('-DBUG_M20_LP_KEEPCLK',)):
        B[d] = build(d, board='ibm5170')
    build((), board='ibm5170')
    img, syms = B[()]
    if any(n not in syms for n in ('s_rtc_kept', 's_ck1', 's_cu1', 'hs_cr1', 'hs_cb1')):
        print('FAIL the image does not carry the lost-power messages'); return 1
    long = [n for n, lim in (('s_rtc_kept', 79), ('s_ck1', 75), ('s_ck2', 75), ('s_ck3', 75), ('s_cu1', 75), ('s_cu3', 75)) if len(ctext(img, syms, n)) > lim]
    jobs = [(boot, (img, syms, t, k, w, c, False)) for t in SIZES for k, w, c in CASES]
    jobs += [(boot, (img, syms, t, k, w, c, True)) for t in SIZES for k, w, c in CASES if k in ('good/lost', 'badstd/lost')]
    jobs += [(setup, (img, syms, t) + s) for t in SIZES for s in SETUP]
    red = {'-DBUG_M20_LP_DEFAULTS': {'good/lost', 'std00+1/lost'}, '-DBUG_M20_UNIF_OK': {'std00/lost', 'std00/ok', 'stdFF/lost', 'stdFF/ok', 'atlA2/lost', 'atlA2/ok', 'all00/ok', 'allFF/ok'},
           '-DBUG_M20_LP_KEEPCLK': {'good/lost', 'std00+1/lost'}}
    rj = [(d, k, (B[(d,)][0], B[(d,)][1], 512, k, w, c, False)) for d in red for k, w, c in CASES]
    p = f = 0
    with ProcessPoolExecutor(max(2, (os.cpu_count() or 4) * 3 // 4)) as ex:
        a = [ex.submit(fn, x) for fn, x in jobs if ONLY is None or x[2] == ONLY]; b = [] if ONLY else [(d, k, ex.submit(boot, x)) for d, k, x in rj]
        rows = [x.result() for x in a] + [('message lengths within 79 (POST) and 75 (Setup)', not long, long)]
        got = {d: {k for dd, k, x in b if dd == d and not x.result()[1]} for d in red}
    for d in ([] if ONLY else red):
        rows.append(('RED %s fails exactly its own rows' % d, got[d] == red[d], 'failed %s; expected %s' % (sorted(got[d]), sorted(red[d]))))
    for n, ok, t in rows:
        p += ok; f += not ok; print('%s %s | %s' % ('PASS' if ok else 'FAIL', n, t), flush=True)
    print('%d passed, %d failed, 0 could not run (INJECTED FAULT, CPU model)' % (p, f))
    return 1 if f else 0


if __name__ == '__main__':
    sys.exit(main())
