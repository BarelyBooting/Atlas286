# SPDX-License-Identifier: MIT
"""M18 AR-25 (D194): the harness balance-byte tripwire (tests/harness.py BALANCE), driven both ways.  Unicorn, both boards.  Nothing here ran on iron.

  T1  the offsets: pb686 = 0000h, 0001h and the four lane pads build.py used (parsed from its "balance pad ... using" lines; the usual 7FFC/7FFD/FFEC/FFED
      otherwise), 86box-neat = FFFFh.  Each offset holds the byte build.py balanced (pb686: every quadrant sums to 0; neat: the image sums to 0).
  T2  a fetch from each offset ends the run at once: the CPU is started AT the offset (no ROM byte is changed), and the run stops before executing anything
      else, with Machine.trip = "executed balance byte at F000:XXXX" and one FAIL TRIPWIRE line printed.  RED: the same start one byte away from every offset
      (an ordinary code or data byte) must NOT trip.
  T3  a normal POST to INT 19h on each board does not trip.
  T4  the INFO form: with TRIP_RED[0] set, the line is INFO, not FAIL (suites running deliberate RED builds).

Usage: python tests/test_m18_tripwire.py     exit 1 on a FAIL."""
import sys, io, contextlib, collections
sys.path.insert(0, 'tests')
import harness
from harness import *

tally = collections.Counter()


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', ' / '.join(str(msg).splitlines())[:300])


def start_at(m, off, n=50):
    """run up to n instructions from F000:off with a harmless stack; returns (trip, printed lines, instructions run)"""
    uc = m.uc
    cnt = [0]
    h = uc.hook_add(UC_HOOK_CODE, lambda u, a, s, d: cnt.__setitem__(0, cnt[0] + 1))
    uc.reg_write(UC_X86_REG_SS, 0); uc.reg_write(UC_X86_REG_SP, 0x7000); uc.reg_write(UC_X86_REG_CS, 0xF000)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            uc.emu_start(0xF0000 + off, 0xFFFFFFFF, 0, n)
        except UcError:
            pass
    uc.hook_del(h)
    return m.trip, buf.getvalue().splitlines(), cnt[0]


for board in ('pb686', '86box-neat'):
    img, syms = build((), board=board)
    import hashlib
    offs = harness.BALANCE[hashlib.sha1(img).digest()][0]
    if board == 'pb686':
        quads = [range(0, 0x8000, 2), range(1, 0x8000, 2), range(0x8000, 0x10000, 2), range(0x8001, 0x10000, 2)]
        sums = [sum(img[i] for i in q) & 255 for q in quads]
        ok = 0 in offs and 1 in offs and len(offs) in (4, 5, 6) and all(s == 0 for s in sums) and sum(1 for o in offs if o >= 0x8000) == 2
    else:
        ok = offs == (0xFFFF,) and sum(img) & 255 == 0
    check(f'T1 [{board}] balance offsets recorded for the image', ok, 'offsets ' + ', '.join('%04X' % o for o in offs))
    for o in offs:
        m = Machine(img, syms, cmos_default(), ram_kb=640)
        trip, lines, n = start_at(m, o)
        want = 'executed balance byte at F000:%04X' % o
        check(f'T2 [{board}] a fetch at F000:{o:04X} trips at once', trip == want and n <= 1 and len(lines) == 1 and lines[0].startswith('FAIL TRIPWIRE ' + want),
              f'trip {trip!r}, {n} instruction(s) hooked, lines {lines}')
        near = o - 1 if o > 0 else 2
        if near in offs: near = max(offs) + 1 if max(offs) < 0xFFFF else min(offs) - 1
        m = Machine(img, syms, cmos_default(), ram_kb=640)
        trip, lines, n = start_at(m, near, n=1)
        check(f'T2 [{board}] RED: a start at F000:{near:04X} (not a balance byte) does not trip', trip is None and not lines, f'trip {trip!r}, lines {lines}')
    m = Machine(img, syms, cmos_default(), ram_kb=640)
    m.add_card(0x3D4)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        cs, ip = m.boot(0xF0000 + syms['int19'], max_insn=60_000_000)
    check(f'T3 [{board}] POST to INT 19h does not trip', (cs << 4) + ip == 0xF0000 + syms['int19'] and m.trip is None and 'TRIPWIRE' not in buf.getvalue(),
          f'at {cs:04X}:{ip:04X}, trip {m.trip!r}')
    harness.TRIP_RED[0] = True
    m = Machine(img, syms, cmos_default(), ram_kb=640)
    trip, lines, n = start_at(m, offs[0])
    harness.TRIP_RED[0] = False
    check(f'T4 [{board}] with TRIP_RED set the line is INFO', len(lines) == 1 and lines[0].startswith('INFO TRIPWIRE'), f'lines {lines}')

for defs, want in ((('-DBUG_C1_CRTC',), 'INFO'), (('-DM18_NO_SV18',), 'FAIL')):      # T5: a -DBUG_ build is a RED fixture (INFO); a switch build is not (FAIL)
    img, syms = build(defs, board='86box-neat')
    o = harness.BALANCE[hashlib.sha1(img).digest()][0][0]
    m = Machine(img, syms, cmos_default(), ram_kb=640)
    trip, lines, n = start_at(m, o)
    check(f'T5 a trip in a {defs[0]} build prints {want}', len(lines) == 1 and lines[0].startswith(want + ' TRIPWIRE'), f'lines {lines}')

print(dict(tally))
sys.exit(1 if tally['FAIL'] else 0)
