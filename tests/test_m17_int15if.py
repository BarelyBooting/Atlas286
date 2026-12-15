# SPDX-License-Identifier: MIT
"""M17 B1-15 (D145 item 4, D154-1): INT 15h 85h, 88h, C0h, 90h and 4Fh hand back the caller's interrupt flag.
    python tests/test_m17_int15if.py [pb686|86box-neat|both]
Evidence label U: the Unicorn model of tests/test_m15_rtccln.py (CPU, RAM, an MC146818-class RTC, two 8259s; virtual time).  NOT 86Box, NOT iron.

THE DEFECT: the INT 15h dispatcher (src/core/svc.asm int15) runs STI before it looks at AH, and 85h, 88h, C0h, 90h (and the unsupported exit) leave by `retf 2`, which
drops the saved FLAGS word and keeps the live ones: IF was 1 on return whatever it was on entry.  4Fh leaves BEFORE the STI (it is called from INT 09h), so its live IF
is the INT gate's 0: an IF = 0 caller is right (guard, must PASS on both builds); an IF = 1 caller gets IF = 0 back, recorded as an INFO row, NOT asserted.  Contract: IF on return equals IF on entry, for a caller with IF = 0 and a caller with IF = 1; AH, CF and the
other registers are what each function always gave.  80h-82h share the 85h exit; 91h and an unsupported AH are driven as well (91h leaves by IRET, a guard).

Each case runs with caller IF = 0 and IF = 1 on both boards, FULL (must PASS) and -DM17_NO_INT15IF (the M16 exits).  Under the switch the cases that were wrong in
M16 must FAIL (CAUGHT) and the ones that were right must still PASS (regression); that expectation is the BAD_UNDER_NO table below.  A build that cannot be built or
POSTed is COULD-NOT-RUN, never PASS.  Exit 1 on any FAIL, NOT CAUGHT or COULD-NOT-RUN."""
import sys, collections
sys.path.insert(0, 'tests')
import test_m15_rtccln as T
from test_m15_rtccln import posted, setup, call15, R
from unicorn.x86_const import UC_X86_REG_AX, UC_X86_REG_ES, UC_X86_REG_BX

BOARDS = ('pb686', '86box-neat')
boards = [a for a in sys.argv[1:] if a in BOARDS] or list(BOARDS)
tally = collections.Counter()
NO = 'M17_NO_INT15IF'

def verdict(r, m, caller_if, want_cf, want_ah=None, want_al=None, extra_ok=True, extra=''):
    ax = R(m, UC_X86_REG_AX)
    ok = (r['back'] and r['cf'] == want_cf and r['iff'] == caller_if and (want_ah is None or r['ah'] == want_ah)
          and (want_al is None or ax & 255 == want_al) and extra_ok)
    return ok, 'IF in %d out %d; back=%s CF=%d AH=%02X AL=%02X%s' % (caller_if, r['iff'], r['back'], r['cf'], r['ah'], ax & 255, extra)

def simple(ax, cf, ah, al=None):
    def f(m, fl):
        setup(m)
        return verdict(call15(m, ax, caller_if=fl), m, fl, cf, ah, al)
    return f
def c88(m, fl):
    setup(m)
    r = call15(m, 0x8800, caller_if=fl)
    return verdict(r, m, fl, 0, None, None, R(m, UC_X86_REG_AX) <= 0x3C00, '; AX=%04X' % R(m, UC_X86_REG_AX))
def cc0(m, fl):
    setup(m)
    r = call15(m, 0xC000, caller_if=fl)
    es, bx = R(m, UC_X86_REG_ES), R(m, UC_X86_REG_BX)
    return verdict(r, m, fl, 0, 0, None, es == 0xF000 and bx >= 0xE000, '; ES:BX=%04X:%04X' % (es, bx))

# (label, function, the caller IF values for which the M16 exit (-DM17_NO_INT15IF) is wrong)
CASES = (('85h SysReq (AH=0 CF=0)',                simple(0x8500, 0, 0),         (0,)),
         ('88h extended memory size (CF=0)',       c88,                          (0,)),
         ('C0h system configuration (CF=0)',       cc0,                          (0,)),
         ('90h device wait (AH=0 CF=0)',           simple(0x9000, 0, 0),         (0,)),
         ('4Fh keyboard intercept (CF=1, AL kept)', simple(0x4F1E, 1, None, 0x1E), ()),     # leaves before the STI: the IF = 0 case is a guard; the IF = 1 case is an INFO row (INFO_IF1)
         ('80h device open (shares the 85h exit)', simple(0x8000, 0, 0),         (0,)),
         ('unsupported AH=7Fh (AH=86h CF=1)',      simple(0x7F00, 1, 0x86),      (0,)),
         ('91h interrupt complete (guard: IRET)',  simple(0x9100, 0, 0),         ()))

INFO_IF1 = ('4Fh',)        # INFO, not asserted: 4Fh leaves before the STI, so an IF = 1 caller gets IF = 0 back today (own follow-up; D154-1 strikes 4Fh from B1-15)
def run(board, defs, fn, f):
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
        for name, fn, bad in CASES:
            for f in (0, 1):
                label = '%s, caller IF=%d' % (name, f); n += 1
                if f and name.startswith(INFO_IF1):
                    r = run(board, (), fn, True)
                    print('COULD-NOT-RUN' if r is None else 'INFO', board, label, '|', 'not asserted' if r is None else r[1])
                    if r is None: tally['COULD-NOT-RUN'] += 1
                    continue
                line(board + ' FULL', label, run(board, (), fn, bool(f)))
                if f in bad: red(board + ' ' + NO, label, run(board, ('-D' + NO,), fn, bool(f)))
                else: line(board + ' ' + NO, label + ' (regression: the M16 exit was right here)', run(board, ('-D' + NO,), fn, bool(f)))
    print('CASES', n, 'TALLY', dict(tally))
    T.build((), board='pb686')
    sys.exit(1 if tally['FAIL'] or tally['NOT CAUGHT'] or tally['COULD-NOT-RUN'] else 0)
