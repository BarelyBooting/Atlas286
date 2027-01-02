# SPDX-License-Identifier: MIT
"""M18 POST hardware checks (D238, the owner's AR-56 item 3, a feature-freeze exception; src/core/hwchk.asm, cmos.asm cmos_post).  Unicorn, tests/memmodel.py B1M,
both boards.  Evidence label U (a model: no real timer, refresh or RTC); nothing here ran on iron.

Each check warns and continues: its B3 row (checkpoint on port 80h, the serial POSTERR line, the screen text) and POST still reaches INT 19h.  The model is a
healthy board by default (tests/harness.py Machine: refresh, pit0, rtc, irq0, romsum, rtc_upd); a row turns one of those off to inject that fault.
  H0   healthy cold POST: none of the rows D8h-DEh on port 80h, no POSTERR line for them, none of their texts on screen, INT 19h reached.
  RF   refresh toggle never changes (61h bit 4 still): D8h RFS-NO.               RED: -DM18_NO_RFCHK (the fault goes unreported).
  RB   D243 item 1 (the owner's AR-61): the same fault; hw_chk's refresh loop runs at most 1,024 times (512 reads, about 1 ms; the old 4,096 failed this), D8h
       shown, INT 19h reached.  RED: -DBUG_M18_RF_LONG (65,536 reads).  tests/test_f1.py Z3 shows the warning and INT 19h within its 12M-instruction limit.
  TK   no tick (IRQ 0 never moves 40:6Ch): D9h TICKNO.                           RED: -DM18_NO_TICKCHK.
  C1   counter 0 counts but returns its high byte twice (one PB686): no report.     RED: -DM19_NO_PITGAP.
  C0   counter 0 reads one value: DAh PIT-C0.                                     RED: -DM18_NO_PITCHK.
  CS   one byte of free ROM changed (the sum is not 0): DCh ROM-CS.             RED: -DM18_NO_ROMCS.
  RT   the RTC never sets update-in-progress: DEh RTC-ST.                         RED: -DM18_NO_RTCRUN.
  SZ   CMOS 17h/18h says 1024 KB, the board has 2048 KB of extended RAM: DDh CMOSSZ with "1024 KB in CMOS, 2048 KB found", and 17h/18h hold 2048 after
       POST (the update as before).                                               RED: -DM18_NO_CMSZ.
  SZ0  controls: 17h/18h = 0 (a CMOS that never recorded a size) and 17h/18h = 2048 (unchanged): no CMOSSZ.  SZ1: the stored size differs but the
       checksum is bad (defaults loaded): no CMOSSZ (the stored size means nothing).
  UW   D240 item 2: an RTC update in progress at POST's first clock read (harness rtc_upd: the time registers read FFh until register 0Ah has been
       read 3 times): rtc_uip waits it out and the tick count is the RTC time exactly; the RTC check does not fire.  RED: -DBUG_M18_RTC_NOUIP (no wait:
       the time is read mid-update).  86Box cannot show this: its RTC update is instant (E1DIAG's TT read the seconds without the wait and passed
       there, and failed on the PB686, AR-54 2026-10-28).  D244 (the owner's AR-62): POST sets 40:6C from the RTC a second time after the checks, so UW reads
       the first setting at hw_chk's entry (the second read would hide the RED) and also wants the RTC time at INT 19h.
  RW   D242 item 2 (the owner's AR-60): the RTC check runs in the Del window.  The real post_setup_hook runs (the rows above patch it out, so there rtc_fin
       does the whole bounded wait).  Healthy RTC: the window's reads of register 0Ah see bit 7 (rtc_poll), rtc_fin reads 0Ah no more times, no DEh.
       RED: -DBUG_M18_RTC_NOWIN (the window does not read the RTC): rtc_fin has to wait after the window.  RW2: RTC stopped, real window: DEh RTC-ST,
       and INT 19h is reached after it (the warning comes before the boot hand-off).
  AS   D242 item 2: an AUTO_SETUP build has no window; the RTC check still runs, before Setup (setup_main patched to a RET here): RTC stopped, DEh is on
       port 80h when setup_main is entered; healthy RTC, no DEh.
Counter 2 is not checked at POST (D240 item 1, the owner's AR-58): it drives only the speaker; E1DIAG's TC2 covers it on the bench.
Not covered here (COULD-NOT-RUN in this model): a warm POST skipping the checks is shown only by the source (WARM_FLG test at the top of hw_chk); real timer,
refresh and RTC behaviour needs 86Box or iron.
Usage: python tests/test_m18_postchk.py [pb686|86box-neat]     exit 1 on a FAIL or a RED not caught."""
import sys, os, collections
sys.path.insert(0, 'tests')
from memmodel import B1M, cmos_b1
from harness import build, fix_sums, UC_HOOK_CODE, UC_X86_REG_AX
from screen import Screen, CLEAR, LOG

BOARDS = [a for a in sys.argv[1:] if a in ('pb686', '86box-neat')] or ['pb686', '86box-neat']
tally = collections.Counter()
ROWS = {0xD8: ('RFS-NO', 'POST check: refresh failed, carrying on'),       # D239 item 1: one shared format, "POST check: <name> failed, carrying on" (M18.1 relabel, AR-85 D266: ", continuing" before)
        0xD9: ('TICKNO', 'POST check: timer tick failed, carrying on'),
        0xDA: ('PIT-C0', 'POST check: timer 0 failed, carrying on'),
        0xDC: ('ROM-CS', 'POST check: BIOS image checksum failed, carrying on'),
        0xDD: ('CMOSSZ', 'POST check: extended RAM count failed (CMOS '),
        0xDE: ('RTC-ST', 'POST check: RTC failed, carrying on')}


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', ' / '.join(str(msg).splitlines())[:300])


def red(name, ok, msg=''):
    tally['RED-CAUGHT' if ok else 'RED-MISSED'] += 1
    print('PASS RED' if ok else 'FAIL RED', name, '|', ' / '.join(str(msg).splitlines())[:300])


def ext_cmos(kb):
    c = cmos_b1(False)
    c[0x17], c[0x18] = kb & 255, kb >> 8
    fix_sums(c)
    return c


def run(board, defs=(), fault=None, cmos=None, ram_kb=3072, window=False, auto=False):
    img, syms = build(tuple(defs), board=board)
    m = B1M(img, syms, cmos if cmos is not None else cmos_b1(False), ram_kb=ram_kb)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.rd = {'win': 0, 'fin': 0}                     # reads of RTC register 0Ah (rtc_rd calls): in the Del window, and inside rtc_fin
    m.at_setup = None
    m.nrf = 0                                       # passes of hw_chk's refresh loop (.rf)
    m.t_first = None                                # 40:6C at hw_chk's entry: the first RTC read's tick count, before any tick moves it (UW)
    if 'hw_chk' in syms:
        def hwe(uc, ad, sz, ud):
            if m.t_first is None:
                m.t_first = int.from_bytes(uc.mem_read(0x46C, 4), 'little')
        a = 0xF0000 + syms['hw_chk']
        m.uc.hook_add(UC_HOOK_CODE, hwe, None, a, a)
    if 'hw_chk.rf' in syms:
        def rfp(uc, ad, sz, ud): m.nrf += 1
        a = 0xF0000 + syms['hw_chk.rf']
        m.uc.hook_add(UC_HOOK_CODE, rfp, None, a, a)
    if 'hw_chk.lat0' in syms:                       # pit0 = 'hi' (C1): 12F0h at the first latch, so 64 reads later the high byte is still 12h
        def lat(uc, ad, sz, ud): m.n61_0 = m.n61_0 or m.n61
        a = 0xF0000 + syms['hw_chk.lat0']
        m.uc.hook_add(UC_HOOK_CODE, lat, None, a, a)
    if 'rtc_rd' in syms:
        st = {'fin': False}
        fa, fx = 0xF0000 + syms['rtc_fin'], 0xF0000 + syms['rtc_fin.x']
        def ent(uc, ad, sz, ud): st['fin'] = ad == fa
        m.uc.hook_add(UC_HOOK_CODE, ent, None, fa, fa)
        m.uc.hook_add(UC_HOOK_CODE, ent, None, fx, fx)
        ra = 0xF0000 + syms['rtc_rd']
        def rd(uc, ad, sz, ud): m.rd['fin' if st['fin'] else 'win'] += 1
        m.uc.hook_add(UC_HOOK_CODE, rd, None, ra, ra)
    if auto:
        sa = 0xF0000 + syms['setup_main']
        m.uc.mem_write(sa, bytes([0xC3]))
        def ats(uc, ad, sz, ud):
            if m.at_setup is None:
                m.at_setup = list(m.p80)
        m.uc.hook_add(UC_HOOK_CODE, ats, None, sa, sa)
    elif not window:
        m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    m.snap = None
    m.add_card(0x3D4)
    m.com = bytearray()
    ma = 0xF0000 + syms['post_mirror']
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: m.com.append(uc.reg_read(UC_X86_REG_AX) & 255), None, ma, ma)
    if fault:
        fault(m)
    fin = 0xF0000 + syms['int19']
    cs, ip = m.boot(fin, max_insn=80_000_000, max_resets=40)
    m.reached = (cs << 4) + ip == fin
    m.serial = bytes(m.com).decode('latin1')
    m.scr = Screen.read(m)
    return m


def shows(m, code):
    ident, text = ROWS[code]
    return code in m.p80 and ('POSTERR %02X N %s' % (code, ident)) in m.serial and m.scr.has(text, LOG)


def none_of(m):
    return [hex(c) for c in ROWS if c in m.p80 or ROWS[c][0] in m.serial or not m.scr.lacks(ROWS[c][1])]


def romfault(m):
    m.romsum = False
    a = 0xF0000 + m.romfix
    b = bytes(m.uc.mem_read(a, 1))[0]
    m.uc.mem_write(a, bytes([(b - 1) & 255]))


FAULTS = [('RF', 0xD8, 'M18_NO_RFCHK', lambda m: setattr(m, 'refresh', False), 'refresh toggle (61h bit 4) never changes'),
          ('TK', 0xD9, 'M18_NO_TICKCHK', lambda m: setattr(m, 'irq0', False), 'no tick: 40:6Ch never moves'),
          ('C0', 0xDA, 'M18_NO_PITCHK', lambda m: setattr(m, 'pit0', False), 'counter 0 reads one value'),
          ('CS', 0xDC, 'M18_NO_ROMCS', romfault, 'one free ROM byte changed: the sum is not 0'),
          ('RT', 0xDE, 'M18_NO_RTCRUN', lambda m: setattr(m, 'rtc', False), 'the RTC never sets update-in-progress')]

for board in BOARDS:
    h = run(board)
    check('%s H0 healthy cold POST: no row D8h-DEh (checkpoint, POSTERR line or text), INT 19h reached' % board, h.reached and not none_of(h),
          'reached=%s found=%s' % (h.reached, none_of(h)))
    for key, code, sw, f, what in FAULTS:
        m = run(board, fault=f)
        others = [c for c in none_of(m) if c != hex(code)]
        ok = m.reached and shows(m, code) and not others
        extra = ''
        check('%s %s %s: %02Xh %s, POST goes on to INT 19h, no other row%s' % (board, key, what, code, ROWS[code][0], extra), ok,
              'reached=%s shown=%s others=%s%s' % (m.reached, shows(m, code), others, extra))
        r = run(board, defs=('-D' + sw,), fault=f)
        red('%s %s RED -D%s: the same fault goes unreported (no %02Xh), POST reaches INT 19h' % (board, key, sw, code), r.reached and not shows(r, code) and code not in r.p80,
            'reached=%s p80 has code=%s' % (r.reached, code in r.p80))
    m = run(board, cmos=ext_cmos(1024))
    after = m.cmos[0x17] | m.cmos[0x18] << 8
    ok = m.reached and shows(m, 0xDD) and m.scr.has('POST check: extended RAM count failed (CMOS 1024 KB, found 2048 KB), carrying on', LOG) and after == 2048
    check('%s SZ CMOS 17h/18h = 1024 KB, 2048 KB of extended RAM: DDh CMOSSZ, the line gives both, 17h/18h = 2048 after POST' % board, ok,
          'reached=%s shown=%s 17h/18h after=%d' % (m.reached, shows(m, 0xDD), after))
    r = run(board, defs=('-DM18_NO_CMSZ',), cmos=ext_cmos(1024))
    red('%s SZ RED -DM18_NO_CMSZ: the change goes unreported' % board, r.reached and 0xDD not in r.p80, 'reached=%s' % r.reached)
    for kb in (0, 2048):
        c = run(board, cmos=ext_cmos(kb))
        check('%s SZ0 control: 17h/18h = %d KB stored: no CMOSSZ' % (board, kb), c.reached and 0xDD not in c.p80 and not none_of(c), 'reached=%s rows=%s' % (c.reached, none_of(c)))
    bad = ext_cmos(1024)
    bad[0x2F] ^= 0x55
    c = run(board, cmos=bad)
    check('%s SZ1 control: the stored size differs but the CMOS checksum is bad (defaults loaded): no CMOSSZ' % board, c.reached and 0xDD not in c.p80,
          'reached=%s' % c.reached)

for board in BOARDS:
    m = run(board, fault=lambda m: setattr(m, 'refresh', False))
    check('%s RB refresh toggle never changes: the wait ends within 1,024 passes (about 1 ms), D8h RFS-NO shown, INT 19h reached' % board,
          m.reached and shows(m, 0xD8) and 0 < m.nrf <= 1024, 'reached=%s shown=%s passes=%d' % (m.reached, shows(m, 0xD8), m.nrf))
    r = run(board, defs=('-DBUG_M18_RF_LONG',), fault=lambda m: setattr(m, 'refresh', False))
    red('%s RB RED -DBUG_M18_RF_LONG (65,536 reads): the wait is over the bound' % board, r.nrf > 1024, 'passes=%d reached=%s' % (r.nrf, r.reached))

for board in BOARDS:
    def hi(m): m.pit0 = 'hi'
    m = run(board, fault=hi)
    check('%s C1 a timer 0 that counts but returns its high byte twice: not reported, INT 19h reached' % board, m.reached and not none_of(m) and m.n61_0 > 0,
          'reached=%s found=%s count starts at read %d' % (m.reached, none_of(m), m.n61_0))
    r = run(board, defs=('-DM19_NO_PITGAP',), fault=hi)
    red('%s C1 RED -DM19_NO_PITGAP (0.94, 64 reads apart): the same timer is reported' % board, r.reached and shows(r, 0xDA), 'reached=%s' % r.reached)

def bcd(n): return (n // 10) << 4 | n % 10
def want(h, mi, s): return ((h * 3600 + mi * 60 + s) * 19663) // 1080      # the BDA tick count for that time of day (as tests/test_m9d.py F3)
def uw_cmos():
    c = cmos_b1(False)
    c[0x0B], c[0x0A] = 0x02, 0x26
    c[0x00], c[0x02], c[0x04] = bcd(54), bcd(59), bcd(15)
    fix_sums(c)
    return c
def upd(m): m.rtc_upd = 3
for board in BOARDS:
    m = run(board, fault=upd, cmos=uw_cmos())
    end = int.from_bytes(m.mem(0x46C, 4), 'little')
    check('%s UW an RTC update in progress at the first clock read of POST (the model: time registers read FFh until 0Ah has been read 3 times): POST waits it out (rtc_uip) '
          'and sets the tick count from 15:59:54 exactly; at INT 19h it is 15:59:54 again, set from the RTC after the checks (D244), though the tick check moved it; '
          'the RTC check does not fire' % board, m.reached and m.t_first == want(15, 59, 54) and end == want(15, 59, 54) and m.nticks > 0 and 0xDE not in m.p80,
          'reached=%s first=%s at INT 19h=%d ticks counted in the check=%d want=%d' % (m.reached, m.t_first, end, m.nticks, want(15, 59, 54)))
    r = run(board, defs=('-DBUG_M18_RTC_NOUIP',), fault=upd, cmos=uw_cmos())
    red('%s UW RED -DBUG_M18_RTC_NOUIP (rtc_uip does not wait): the first read is mid-update and its tick count is wrong' % board, r.t_first != want(15, 59, 54),
        'first=%s want=%d' % (r.t_first, want(15, 59, 54)))

def rtcoff(m): m.rtc = False
for board in BOARDS:
    w = run(board, window=True)
    check('%s RW healthy RTC, the real Del window: the window reads 0Ah and sees bit 7, rtc_fin reads it no more times, no DEh, INT 19h reached' % board,
          w.reached and w.rd['win'] > 0 and w.rd['fin'] == 0 and 0xDE not in w.p80, 'reached=%s reads %s' % (w.reached, w.rd))
    r = run(board, defs=('-DBUG_M18_RTC_NOWIN',), window=True)
    red('%s RW RED -DBUG_M18_RTC_NOWIN (the window does not read the RTC): rtc_fin waits after the window' % board, r.reached and r.rd['fin'] > 0,
        'reached=%s reads %s' % (r.reached, r.rd))
    w = run(board, window=True, fault=rtcoff)
    check('%s RW2 RTC stopped, the real Del window: DEh RTC-ST, then INT 19h' % board, w.reached and shows(w, 0xDE), 'reached=%s shown=%s reads %s' % (w.reached, shows(w, 0xDE), w.rd))
    for f, want in ((rtcoff, True), (None, False)):
        a = run(board, defs=('-DAUTO_SETUP',), auto=True, fault=f)
        seen = a.at_setup is not None and 0xDE in a.at_setup
        check('%s AS AUTO_SETUP build (no window), %s: %s on port 80h when Setup is entered' % (board, 'RTC stopped' if f else 'healthy RTC', 'DEh' if want else 'no DEh'),
              a.at_setup is not None and seen == want, 'setup entered=%s DEh before it=%s reads %s' % (a.at_setup is not None, seen, a.rd))

print('RESULT %d PASS %d FAIL %d RED-CAUGHT %d RED-MISSED' % (tally['PASS'], tally['FAIL'], tally['RED-CAUGHT'], tally['RED-MISSED']))
sys.exit(1 if tally['FAIL'] or tally['RED-MISSED'] else 0)
