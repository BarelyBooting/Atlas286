# SPDX-License-Identifier: MIT
"""M17 B1-12 (RTC-3; D143 T-08): INT 15h AH=86h (and 83h, which shares its exits) hand back the caller's interrupt flag.
    python tests/test_m17_rtc3.py [pb686|86box-neat|both]
Evidence label U: the Unicorn model of tests/test_m15_rtccln.py (CPU, RAM, an MC146818-class RTC, two 8259s; virtual time).  NOT 86Box, NOT iron.

THE DEFECT (audit 1.23): the INT 15h dispatcher runs STI before it looks at AH, and the wait services leave by `retf 2`, which drops the saved FLAGS
word and keeps the live ones.  So IF was 1 on return whatever it was on entry.  The contract (M17 B1-12): IF on return equals IF on entry, for a
caller entered with IF = 0 and with IF = 1, on every return path.  An IF = 0 caller still gets its wait: the dispatcher's own STI lets IRQ8 in during the
wait, as before; only the exit changes (the same exits as before, CF and AH unchanged).

Return paths driven (each with caller IF = 0 and IF = 1, on both boards):
  86h  success on IRQ8 | success ending on the BDA tick bound (IRQ8 dead) | 86h of 0 us | busy (an 83h wait already armed: CF = 1, AH = 80h)
  83h  set (success) | set while busy | cancel | an AL the service does not take (AL = 2: CF = 1, AH = 80h)
There is no invalid CX:DX: every 32-bit count is a request (the top saturates, M17_NO_WAITREGS).
Each case is judged on: the call came back, CF and AH are what the path always gave, and IF on return == IF on entry.

Builds: FULL (must PASS everywhere) and -DM17_NO_RTC3 (the M16 exits): the IF = 1 cases still PASS there (nothing was wrong for them), the IF = 0 cases
must FAIL (CAUGHT).  A build that cannot be built or POSTed is COULD-NOT-RUN, never PASS.  Exit 1 on any FAIL, NOT CAUGHT or COULD-NOT-RUN."""
import sys, collections
sys.path.insert(0, 'tests')
import test_m15_rtccln as T                       # the model and the call helpers (its main block is guarded)
from test_m15_rtccln import posted, setup, call15, idle, UFLAG, UFLAG2, RTC_FLG

BOARDS = ('pb686', '86box-neat')
boards = [a for a in sys.argv[1:] if a in BOARDS] or list(BOARDS)
tally = collections.Counter()
NO = 'M17_NO_RTC3'

def verdict(r, want_cf, want_ah, caller_if, extra_ok=True, extra=''):
    ok = r['back'] and r['cf'] == want_cf and r['ah'] == want_ah and r['iff'] == caller_if and extra_ok
    return ok, 'IF in %d out %d; back=%s hang=%s CF=%d AH=%02X %.0f us%s' % (caller_if, r['iff'], r['back'], r['hang'], r['cf'], r['ah'], r['us'], extra)

def c86(m, f):
    setup(m)
    r = call15(m, 0x8600, cx=0, dx=3000, caller_if=f)
    bnd = m.mem(T.PH('RTC_BND'), 1)[0] & 1
    return verdict(r, 0, 0, f, not bnd and m.mem(RTC_FLG, 1)[0] == 0, '; bound bit %d' % bnd)
def c86bound(m, f):
    setup(m); m.irq8_works = False
    r = call15(m, 0x8600, cx=0, dx=3000, caller_if=f)
    m.irq8_works = True
    bnd = m.mem(T.PH('RTC_BND'), 1)[0] & 1
    return verdict(r, 0, 0, f, bnd == 1 and m.mem(RTC_FLG, 1)[0] == 0, '; ended on the tick bound (bit %d)' % bnd)
def c86zero(m, f):
    setup(m)
    return verdict(call15(m, 0x8600, cx=0, dx=0, caller_if=f), 0, 0, f)
def c86busy(m, f):
    setup(m)
    call15(m, 0x8300, bx=UFLAG, cx=0, dx=20_000)                          # an 83h wait armed (its own IF does not matter here)
    r = call15(m, 0x8600, cx=0, dx=1000, caller_if=f)
    ok = verdict(r, 1, 0x80, f)
    idle(m, lambda m: m.mem(UFLAG, 1)[0] & 0x80, 200_000)
    return ok
def c83set(m, f):
    setup(m)
    r = call15(m, 0x8300, bx=UFLAG, cx=0, dx=20_000, caller_if=f)
    ok = verdict(r, 0, 0, f)
    call15(m, 0x8301)
    return ok
def c83busy(m, f):
    setup(m)
    call15(m, 0x8300, bx=UFLAG, cx=0, dx=20_000)
    r = call15(m, 0x8300, bx=UFLAG2, cx=0, dx=1000, caller_if=f)
    ok = verdict(r, 1, 0x80, f)
    idle(m, lambda m: m.mem(UFLAG, 1)[0] & 0x80, 200_000)
    return ok
def c83cancel(m, f):
    setup(m)
    call15(m, 0x8300, bx=UFLAG, cx=0, dx=50_000)
    return verdict(call15(m, 0x8301, caller_if=f), 0, 0, f)
def c83bad(m, f):
    setup(m)
    return verdict(call15(m, 0x8302, caller_if=f), 1, 0x80, f)

CASES = (('86h success on IRQ8', c86), ('86h ending on the tick bound', c86bound), ('86h of 0 us', c86zero), ('86h busy (CF=1 AH=80h)', c86busy),
         ('83h set', c83set), ('83h set while busy', c83busy), ('83h cancel', c83cancel), ('83h AL=2 (CF=1 AH=80h)', c83bad))

def run(board, defs, name, fn, f):
    m = posted(board, defs)
    return None if m is None else fn(m, f)
def line(tag, name, res):
    if res is None: tally['COULD-NOT-RUN'] += 1; print('COULD-NOT-RUN', tag, name); return
    ok, e = res; tally['PASS' if ok else 'FAIL'] += 1; print('PASS' if ok else 'FAIL', tag, name, '|', e)
def red(tag, name, res):
    if res is None: tally['COULD-NOT-RUN'] += 1; print('COULD-NOT-RUN', tag, name); return
    ok, e = res; k = 'CAUGHT' if not ok else 'NOT CAUGHT'; tally[k] += 1; print(k, tag, name, '|', e)

if __name__ == '__main__':
    n = 0
    for board in boards:
        for name, fn in CASES:
            for f in (False, True):
                label = '%s, caller IF=%d' % (name, f); n += 1
                line(board + ' FULL', label, run(board, (), name, fn, f))
                if f: line(board + ' ' + NO, label + ' (regression: the M16 exits were right for IF=1)', run(board, ('-D' + NO,), name, fn, f))
                else: red(board + ' ' + NO, label, run(board, ('-D' + NO,), name, fn, f))
    print('CASES', n, 'TALLY', dict(tally))
    T.build((), board='pb686')                                          # leave the FULL pb686 test image last (vbuild convention)
    sys.exit(1 if tally['FAIL'] or tally['NOT CAUGHT'] or tally['COULD-NOT-RUN'] else 0)
