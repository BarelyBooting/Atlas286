# SPDX-License-Identifier: MIT
"""M17 S1 (IRON-M15-S1; D122 item 6, D126, D127): the speed chord re-reads the live 8042 output port before it trusts the speed shadow.
Evidence U (Unicorn): the 8042 model KM of tests/test_m13_kbc.py (an output port register, D0h answers, ADh/AEh, a keyboard queue), driven through the REAL INT 09h,
pb686 only (the board with the CPU speed line, ATLAS_SPEED_CTL).  NOT iron, NOT 86Box.
    python tests/test_m17_s1.py

The iron case (D108): under HIMEM the CPU ran fast while SPD_CUR said slow.  HIMEM writes the output port itself, so the shadow goes stale.  The contract (D127): on the
first make of the chord, once POST is over with a healthy 8042 (NMI_FLG = 1, A20_RES = 0), the chord runs the existing bounded kbc_rdout; on success the live port
byte refreshes KBC_OUT and SPD_CUR, a saved-vs-live disagreement sets SPD_ST bit 2 (sticky until POST clears SPD_ST), and the toggle is computed from the live bit;
on failure nothing is written and SPD_ST bit 1 is set.  Generic runtime read-modify-write stays prohibited (kbc_a20 sends no D0h).

Rows (each a fresh POST; the "live" speed is put on the port by a third-party D1h, as HIMEM does):
  Q1 stale slow, live fast: the chord writes slow; SPD_CUR = 80h; SPD_ST bit 2 set; KBC_OUT = the live byte as kbc_rdout keeps it; exactly one D0h
  Q2 stale fast, live slow: the chord writes fast; SPD_CUR = 84h; SPD_ST bit 2 set (synchronisation, not a HIMEM-only patch)
  Q3 saved == live: two chords toggle slow, then fast, as before; SPD_ST bit 2 stays clear
  Q4 the 8042 does not answer D0h: no output-port write, SPD_ST bit 1 set, SPD_CUR and KBC_OUT unchanged, INT 09h returns (bounded); after recovery the next chord works
  Q5 a break code after the re-read clears the held flag; the next press toggles again
  Q6 Ctrl and Alt released after the re-read: the shift flags (40:17 bits 2, 3) clear
  Q7 the make code repeating (typematic) six times: one D0h and one write for the whole press
  Q8 the disagreement bit is sticky: a later chord whose shadow and port agree leaves SPD_ST bit 2 set
  Q9 the 8042 not known healthy (POST not over; POST's A20 test failed): no D0h, no write, SPD_ST bit 1
  Q10 INT 15h 2401h after the chord sends no D0h (no generic runtime read-modify-write)
REDs (built here; each must FAIL its row):
  M17_NO_S1REREAD       Q1  the M16 configuration of S1 (tools/m17_changes.json): no re-read, the toggle from the stale shadow
  BUG_M17_S1_STALE      Q1  the port is re-read, but the toggle is computed from the saved shadow
  BUG_M17_S1_UNSTICKY   Q8  an agreeing re-read clears the disagreement bit
  BUG_M17_S1_NOGATE     Q9  the re-read runs before POST has shown the 8042 healthy
Exit 1 on a FAIL or a RED not caught."""
import sys, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests'))
import test_m15_a1 as A
import test_m13_kbc as K13
from priv import PH

CTRL, ALT, MINUS, BRK = A.CTRL, A.ALT, A.MINUS, A.BRK
REDS = (('-DM17_NO_S1REREAD', 'no re-read: the toggle from the stale shadow', 'q1'), ('-DBUG_M17_S1_STALE', 'the port re-read, the toggle from the saved shadow', 'q1'),
        ('-DBUG_M17_S1_UNSTICKY', 'an agreeing read clears the disagreement bit', 'q8'), ('-DBUG_M17_S1_NOGATE', 'the re-read runs without the health gate', 'q9'))
fails = [0]


def d0s(m, i0=0): return sum(1 for e in m.log[i0:] if e == ('cmd', 0xD0))
def b1(m, a): return A.rd(m, a, 1)


def fresh(defs, fast=True):
    """POST with CMOS 34h = fast (or slow); the shadow and the port agree after POST"""
    return A.booted(defs, port=0x4D if fast else 0x49, cmos=A.cmos34(0x01 if fast else 0x00))


def press(m, seq):
    """keys through INT 09h -> (output-port writes, D0h count, all returned)"""
    i0, w, ok = len(m.log), [], True
    for c in seq:
        ww, r = A.key(m, c); w += ww; ok &= r
    return w, d0s(m, i0), ok


def live_copy(m):
    """what kbc_rdout keeps for the port as it is now (the model answers D0h under ADh with bits 6/7 as d0hi says; kbc_rdout forces 0, 6, 7 set and 1 clear)"""
    v = (m.port & 0x3F) | (0xC0 if m.d0hi else 0)
    return (v | 0xC1) & 0xFD


def q1(defs):
    m = fresh(defs, True)
    A.chord(m)                                                     # slow: shadow 80h, port bit 2 clear
    A.third_party_d1(m, 0xDF)                                      # HIMEM-style: the line fast behind the BIOS
    want_kbc = live_copy(m)
    w, n, ok = press(m, [CTRL, ALT, MINUS])
    good = ok and len(w) == 1 and not w[0] & 4 and A.spd(m) == 0x80 and A.sst(m) & 4 and b1(m, PH('KBC_OUT')) == want_kbc and n == 1
    return good, 'writes %s SPD_CUR=%02X SPD_ST=%02X KBC_OUT=%02X (want %02X) D0h=%d' % ([hex(v) for v in w], A.spd(m), A.sst(m), b1(m, PH('KBC_OUT')), want_kbc, n)


def q2(defs):
    m = fresh(defs, True)                                          # shadow 84h (fast), port fast
    A.third_party_d1(m, 0xDB)                                      # the line slow behind the BIOS (A20 on)
    w, n, ok = press(m, [CTRL, ALT, MINUS])
    good = ok and len(w) == 1 and w[0] & 4 and A.spd(m) == 0x84 and A.sst(m) & 4 and n == 1
    return good, 'writes %s SPD_CUR=%02X SPD_ST=%02X D0h=%d' % ([hex(v) for v in w], A.spd(m), A.sst(m), n)


def q3(defs):
    m = fresh(defs, True)
    w1, n1, ok1 = press(m, [CTRL, ALT, MINUS, BRK(MINUS)])
    s1 = A.spd(m)
    w2, n2, ok2 = press(m, [MINUS, BRK(MINUS), BRK(ALT), BRK(CTRL)])
    good = ok1 and ok2 and len(w1) == 1 and not w1[0] & 4 and s1 == 0x80 and len(w2) == 1 and w2[0] & 4 and A.spd(m) == 0x84 and not A.sst(m) & 4
    return good, 'first %s (SPD_CUR %02X), second %s (SPD_CUR %02X), SPD_ST=%02X, D0h %d+%d' % ([hex(v) for v in w1], s1, [hex(v) for v in w2], A.spd(m), A.sst(m), n1, n2)


def q4(defs):
    m = fresh(defs, True)
    A.third_party_d1(m, 0xDB)
    m.answer_d0 = False
    w, n, ok = press(m, [CTRL, ALT, MINUS, BRK(MINUS)])
    fail_st = A.sst(m)
    m.answer_d0 = True
    w2, _n, ok2 = press(m, [MINUS, BRK(MINUS)])
    good = ok and not w and bool(fail_st & 2) and ok2 and len(w2) == 1 and not A.sst(m) & 2
    return good, 'no answer: writes %s SPD_ST=%02X D0h=%d returned=%s; after recovery writes %s SPD_ST=%02X' % ([hex(v) for v in w], fail_st, n, ok, [hex(v) for v in w2], A.sst(m))


def q4_unchanged(defs):
    m = fresh(defs, True)
    A.third_party_d1(m, 0xDB)
    s0, k0 = A.spd(m), b1(m, PH('KBC_OUT'))
    m.answer_d0 = False
    w, n, ok = press(m, [CTRL, ALT, MINUS])
    return ok and not w and A.spd(m) == s0 and b1(m, PH('KBC_OUT')) == k0 and A.sst(m) & 2, 'SPD_CUR %02X -> %02X, KBC_OUT %02X -> %02X, SPD_ST=%02X' % (s0, A.spd(m), k0, b1(m, PH('KBC_OUT')), A.sst(m))


def q5(defs):
    m = fresh(defs, True)
    A.third_party_d1(m, 0xDF)
    w1, _n, _ok = press(m, [CTRL, ALT, MINUS])
    held = A.sst(m) & 1
    press(m, [BRK(MINUS)])
    cleared = not A.sst(m) & 1
    w2, _n2, ok = press(m, [MINUS, BRK(MINUS)])
    return held and cleared and ok and len(w1) == 1 and len(w2) == 1, 'held %s, cleared by the break %s, writes %s then %s' % (bool(held), cleared, [hex(v) for v in w1], [hex(v) for v in w2])


def q6(defs):
    m = fresh(defs, True)
    A.third_party_d1(m, 0xDF)
    press(m, [CTRL, ALT, MINUS])
    during = b1(m, 0x417) & 0x0C
    press(m, [BRK(MINUS), BRK(ALT), BRK(CTRL)])
    after = b1(m, 0x417) & 0x0C
    return during == 0x0C and after == 0, '40:17 bits 2-3 during %02X after %02X' % (during, after)


def q7(defs):
    m = fresh(defs, True)
    A.third_party_d1(m, 0xDF)
    w, n, ok = press(m, [CTRL, ALT] + [MINUS] * 7)
    return ok and n == 1 and len(w) == 1, 'D0h %d, writes %s' % (n, [hex(v) for v in w])


def q8(defs):
    m = fresh(defs, True)                                          # shadow and port fast
    A.third_party_d1(m, 0xDB)                                      # the line slow behind the BIOS: the next chord disagrees
    w1, _n, _ok = press(m, [CTRL, ALT, MINUS, BRK(MINUS)])         # disagreement recorded; toggled from the live slow to fast; shadow and port agree again
    st1 = A.sst(m)
    w, n, ok = press(m, [MINUS, BRK(MINUS), BRK(ALT), BRK(CTRL)])   # shadow and port agree: a plain toggle to slow
    return ok and st1 & 4 and A.sst(m) & 4 and len(w1) == 1 and w1[0] & 4 and len(w) == 1 and not w[0] & 4, 'SPD_ST after the disagreeing chord %02X (writes %s), after the agreeing one %02X (writes %s)' % (st1, [hex(v) for v in w1], A.sst(m), [hex(v) for v in w])


def q9(defs):
    out, det = True, []
    for name, field, val in (('POST not over (NMI_FLG = 0)', 'NMI_FLG', 0), ('POST A20 test failed (A20_RES = 3)', 'A20_RES', 3)):
        m = fresh(defs, True)
        A.wr(m, PH(field), val, 1)
        w, n, ok = press(m, [CTRL, ALT, MINUS])
        r = ok and n == 0 and not w and bool(A.sst(m) & 2)
        out &= r; det.append((name, 'D0h %d writes %s SPD_ST %02X' % (n, [hex(v) for v in w], A.sst(m)), r))
    return out, det


def q10(defs):
    m = fresh(defs, True)
    A.third_party_d1(m, 0xDF)
    press(m, [CTRL, ALT, MINUS, BRK(MINUS), BRK(ALT), BRK(CTRL)])
    i0 = len(m.log); K13.int15(m, 0x2401); K13.int15(m, 0x2400)
    return d0s(m, i0) == 0, 'D0h during INT 15h 2401h/2400h: %d' % d0s(m, i0)


ROWS = [('Q1', 'stale slow, live fast: the chord writes slow, SPD_CUR 80h, SPD_ST bit 2, KBC_OUT = the live byte, one D0h', q1),
        ('Q2', 'stale fast, live slow: the chord writes fast, SPD_CUR 84h, SPD_ST bit 2', q2),
        ('Q3', 'saved == live: slow then fast as before, no disagreement recorded', q3),
        ('Q4', 'no D0h answer: no write, SPD_ST bit 1, INT 09h returns; after recovery the chord works and clears bit 1', q4),
        ('Q4b', 'no D0h answer: SPD_CUR and KBC_OUT are left as they were (no value invented)', q4_unchanged),
        ('Q5', 'a break code after the re-read clears the held flag; the next press toggles again', q5),
        ('Q6', 'Ctrl and Alt released after the re-read: 40:17 bits 2 and 3 clear', q6),
        ('Q7', 'typematic repeats while held: one D0h and one write for the press', q7),
        ('Q8', 'the disagreement bit stays set after a later agreeing chord (sticky until POST)', q8),
        ('Q9', 'the 8042 not known healthy: no D0h, no write, SPD_ST bit 1', q9),
        ('Q10', 'INT 15h 2401h/2400h after the chord send no D0h (no generic runtime read-modify-write)', q10)]


def main():
    for rid, title, fn in ROWS:
        ok, det = fn(())
        print('PASS' if ok else 'FAIL', rid, title, '|', det); fails[0] += not ok
    missed = 0
    for d, what, row in REDS:
        A.KIND[0] = 'other'
        ok, det = globals()[row]((d,))
        print('PASS RED' if not ok else 'FAIL RED', d, '(%s): %s %s' % (what, row.upper(), 'fails' if not ok else 'still passes'), '|', det)
        missed += ok
    print('SUMMARY test_m17_s1: %d FAIL, %d RED not caught' % (fails[0], missed))
    return 1 if fails[0] or missed else 0


if __name__ == '__main__':
    sys.exit(main())
