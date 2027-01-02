# SPDX-License-Identifier: MIT
"""Issue 11: the review findings that were found by reading only (2026-11-05), each reproduced here.  Unicorn: every device is a MODEL; nothing here ran on
a board or in 86Box.  A main line FAILs on the code before the fix, for the reason the finding gives; the -CTLn lines hold on both.  Board pb686, and
I11-POST1 on ibm5170 as well (its private block moves).

  I11-DISK3  INT 13h AH=41h on the Zip and the CD-ROM reports the fixed-disk access subset (CX bit 0), and that subset includes AH=47h (extended seek):
             AH=47h must be served there.  CTL: a packet shorter than 16 bytes is still 01h.
  I11-DISK6  A CD that boots as a floppy: the status of drive 00h belongs in 40:41 (diskette), not 40:74 (fixed disk).  CTL: AH=01h gives it back.
  I11-FLOP5  A disk that turns but has no readable ID field is not "not ready" (80h).  CTL: a formatted disk reads; a drive with no index pulses, and one
             whose change line stays set after a step (no disk), still answer 80h.
  I11-I153   INT 15h AH=89h keeps CX and DX over the switch to protected mode (A20 closed at the call).
  I11-POST1  A ROM at C000h-C7FFh that lowers 40:13 by 1 KB: POST boots, keeps the lowered size and leaves the reserved KB alone.  CTL: an ordinary ROM; a ROM
             that raises 40:13, still halts at F7h; a pb686 with 512 KB starts (v0.95; F7h until v0.94).
  I11-RTC4   INT 15h AH=86h: the last IRQ 8 arrives as interrupts come on.  The call must not then sleep until the next timer tick.
  I11-KBD2   A program changes Num Lock in 40:17: the next INT 16h brings the LED into line.  CTL: nothing is sent when nothing changed, or to a silent keyboard.
  I11-KBD3   40:97 bit 4 = acknowledge received, bit 5 = resend received, for a program that talks to the keyboard itself; bit 5 stays 0 during an ordinary update.
  I11-KBD4   Ctrl with a digit or punctuation key that has no control code stores nothing.  CTL: the Ctrl keys that do have a word.
  I11-KBD5   Ctrl+Insert and Alt+Insert (gray key) leave the insert state (40:17 bit 7) alone.  CTL: Insert toggles it.
  I11-KBD6   Ctrl+Num Lock held down: the key's own repeat does not end the pause.  CTL: another key does.
  I11-KBD7   Console redirection: a key that arrives while a COM1 byte is being stored is not lost, nor is the byte.
  I11-VID1   AH=13h writes attribute FFh, on the built-in handler and on the one a video ROM chains to.  CTL: 1Eh; AH=0Eh keeps the attribute.
  I11-VID2   Mode 7 has one page: a page number of 2 must not reach the colour card at B800h.  CTL: page 1 of mode 3 is where it was.
  I11-VID3   With an EGA/VGA ROM, CMOS 14h bits 5-4 are 00b after POST.  CTL: 10b with a CGA.
  I11-VID4   Mode 7 through INT 42h: 40:4C holds at least one screen (4000 bytes).
  I11-VID5   AH=04h through INT 42h answers AH=00h (light pen not triggered).
  I11-VID6   A nested teletype call from an interrupt does not change the attribute of the character in progress.
  I11-POST4  A line a card ROM opens in the 8259 (IRQ3-7, 10-12, 14, 15) is open at INT 19h when its vector points outside F000h.  CTL: a line with no
             handler stays closed; so does a hooked line the ROM did not open, and the lines of a ROM the watchdog abandoned.
             RED -DBUG_POST4_ANYVEC (a line is kept whether or not anything hooked its vector): I11-POST4-CTL1 and CTL2 FAIL.

Usage: python tests/test_issue11.py [-DNAME ...] [ID ...]         exit 1 on a FAIL, else 2 on a COULD-NOT-RUN
       python tests/test_issue11.py --red [SWITCH ...]            each fix taken out by its switch: its main lines must FAIL and its controls PASS"""
import sys, pathlib, subprocess, traceback
sys.path.insert(0, 'tests')
ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFS = tuple(a for a in sys.argv[1:] if a.startswith('-D'))
WANT = [a.upper() for a in sys.argv[1:] if not a.startswith('-')]
T = {'PASS': 0, 'FAIL': 0, 'COULD-NOT-RUN': 0}
RED = (('M19_NO_DISK3', ('I11-DISK3',)), ('M19_NO_DISK6', ('I11-DISK6',)), ('M19_NO_FLOP5', ('I11-FLOP5',)), ('M19_NO_I153', ('I11-I153',)),
       ('M19_NO_POST1', ('I11-POST1',)), ('M19_NO_POST4', ('I11-POST4',)), ('M19_NO_RTC4', ('I11-RTC4',)), ('M19_NO_KBD2', ('I11-KBD2',)), ('M19_NO_KBD3', ('I11-KBD3',)),
       ('M19_NO_KBD4', ('I11-KBD4',)), ('M19_NO_KBD5', ('I11-KBD5',)), ('M19_NO_KBD6', ('I11-KBD6',)), ('M19_NO_KBD7', ('I11-KBD7',)),
       ('M19_NO_VID1', ('I11-VID1', 'I11-VID6')), ('M19_NO_VID2', ('I11-VID2',)), ('M19_NO_VID3', ('I11-VID3',)), ('M19_NO_VID4', ('I11-VID4',)),
       ('M19_NO_VID5', ('I11-VID5',)))


def red_run(names):
    sys.path.insert(0, str(ROOT / 'tools'))
    import m17cfg
    pop = m17cfg.switch_population(ROOT, 'M19_NO_')
    n = {'caught': 0, 'missed': 0, 'cnr': 0}
    for s in names:
        if s not in [r[0] for r in RED]:
            print('COULD-NOT-RUN RED %s | not a row of RED in this file' % s); n['cnr'] += 1
    for sw, ids in RED:
        if names and sw not in names:
            continue
        if sw not in pop:
            print('COULD-NOT-RUN RED %s | the switch is in no file of src/ or boards/' % sw); n['cnr'] += 1
            continue
        p = subprocess.run([sys.executable, str(pathlib.Path(__file__).resolve()), '-D' + sw] + list(ids), capture_output=True, text=True, cwd=str(ROOT))
        ls = [l.split()[:2] if not l.startswith('COULD') else ['COULD-NOT-RUN', l.split()[1]] for l in p.stdout.splitlines()
              if l.startswith(('PASS ', 'FAIL ', 'COULD-NOT-RUN '))]
        main, ctl = [l for l in ls if '-CTL' not in l[1]], [l for l in ls if '-CTL' in l[1]]
        k = 'cnr' if not main or any(l[0] == 'COULD-NOT-RUN' for l in ls) else 'caught' if all(l[0] == 'FAIL' for l in main) and all(l[0] == 'PASS' for l in ctl) else 'missed'
        n[k] += 1
        print('%s RED %s | %s' % ({'caught': 'PASS', 'missed': 'FAIL', 'cnr': 'COULD-NOT-RUN'}[k], sw, ' '.join('%s=%s' % (l[1], l[0]) for l in ls)))
        sys.stdout.flush()
    print('RESULT test_issue11 --red: %(caught)d caught, %(missed)d missed, %(cnr)d could not run' % n)
    sys.exit(1 if n['missed'] else 2 if n['cnr'] else 0)


if '--red' in sys.argv[1:]:
    red_run([a for a in sys.argv[1:] if not a.startswith('-')])


def check(name, ok, msg=''):
    T['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', msg)
    sys.stdout.flush()


def cnr(name, msg=''):
    T['COULD-NOT-RUN'] += 1
    print('COULD-NOT-RUN', name, '|', msg)
    sys.stdout.flush()


# the build cache, the preludes and the floppy models of tests/test_m19_review.py (it reads the -D defines from argv, as this file does)
_src = (ROOT / 'tests/test_m19_review.py').read_text(encoding='utf-8')
assert _src.count('\nTESTS = (') == 1
_argv, sys.argv = sys.argv, [sys.argv[0]] + list(DEFS)
RV = {'__name__': 'prelude', '__file__': str(ROOT / 'tests/test_m19_review.py')}
exec(compile(_src.split('\nTESTS = (')[0], 'test_m19_review.py[prelude]', 'exec'), RV)
sys.argv = _argv
import harness
from harness import *
from priv import PH
build, prelude = RV['build'], RV['prelude']
rd = lambda m, a, n=2: int.from_bytes(m.mem(a, n), 'little')
wr = lambda m, a, v, n=2: m.uc.mem_write(a, int(v).to_bytes(n, 'little'))
R = lambda m, r: m.uc.reg_read(r)
AH = lambda r: r['ax'] >> 8 & 255
CF = lambda r: r['fl'] & 1
VI = lambda: prelude('tests/test_m18_video.py', '\n_cache = {}')
D5 = lambda: __import__('test_m12_d59')


# =============================================================================== disks
def packet(size=16, lba=0, count=1):
    return bytes([size, 0]) + count.to_bytes(2, 'little') + (0x0300).to_bytes(4, 'little') + lba.to_bytes(8, 'little')


def t_disk3():
    E = RV['M8']()
    mz = E['bootm'](E['Ide'](E['Dev']('zip', E['zip_image']())))
    mc = E['bootm'](E['Ide'](E['Dev']('cd', E['eltorito_iso'](0, count=4))), cd=1)
    if not E['run19'](mc):
        cnr('I11-DISK3', 'the CD did not boot'); return
    for tag, m, dl, last in (('Zip', mz, rd(mz, PH('ZIP_DRV'), 1), 8191), ('CD-ROM', mc, 0xE0, len(E['eltorito_iso'](0, count=4)) // 2048 - 1)):
        r = m.int(0x13, ax=0x4100, bx=0x55AA, dx=dl)
        if CF(r) or not r['cx'] & 1:
            cnr('I11-DISK3', '%s does not report the subset: CF=%d CX=%04X' % (tag, CF(r), r['cx'])); return

        def seek(**k):
            m.uc.mem_write(0x520, packet(**k))
            return m.int(0x13, ax=0x4700, dx=dl, ds=0, si=0x520, max_insn=6_000_000)
        r = seek(lba=last)
        check('I11-DISK3 %s (%02Xh): AH=41h reports CX bit 0, and AH=47h to the last sector succeeds' % (tag, dl), AH(r) == 0 and not CF(r), 'AH=%02X CF=%d' % (AH(r), CF(r)))
        r = seek(lba=last + 1)
        check('I11-DISK3 %s: AH=47h past the last sector fails with 40h (seek failed)' % tag, AH(r) == 0x40 and CF(r), 'AH=%02X CF=%d' % (AH(r), CF(r)))
        r = seek(size=8)
        check('I11-DISK3-CTL1 %s: a packet of 8 bytes is 01h' % tag, AH(r) == 1 and CF(r), 'AH=%02X CF=%d' % (AH(r), CF(r)))


def t_disk6():
    E = RV['M8']()
    m = E['bootm'](E['Ide'](E['Dev']('cd', E['eltorito_iso'](2))), cd=1)
    if not E['run19'](m) or E['bda'](m, 'EM_ACT') != 1:
        cnr('I11-DISK6', 'the floppy-emulation CD boot did not happen'); return
    wr(m, 0x441, 0xEE, 1); wr(m, 0x474, 0xBB, 1)
    r = m.int(0x13, ax=0x0201, bx=0x7E00, cx=(80 << 8) | 1, dx=0)
    st = rd(m, 0x441, 1), rd(m, 0x474, 1)
    check('I11-DISK6a refused read on the emulated floppy: AH=04h in 40:41, 40:74 not touched', AH(r) == 4 and CF(r) and st == (4, 0xBB), 'AH=%02X CF=%d 40:41=%02X 40:74=%02X' % ((AH(r), CF(r)) + st))
    r = m.int(0x13, ax=0x0100, dx=0)
    check('I11-DISK6-CTL1 AH=01h on drive 00h gives that status back', AH(r) == 4, 'AH=%02X CF=%d' % (AH(r), CF(r)))
    wr(m, 0x474, 0xBB, 1)
    r = m.int(0x13, ax=0x0201, bx=0x7E00, cx=0x0001, dx=0, max_insn=6_000_000)
    st = rd(m, 0x441, 1), rd(m, 0x474, 1)
    check('I11-DISK6b a good read: 40:41 = 00h, 40:74 not touched', AH(r) == 0 and not CF(r) and st == (0, 0xBB), 'AH=%02X CF=%d 40:41=%02X 40:74=%02X' % ((AH(r), CF(r)) + st))


def t_flop5():
    F, RF8, RFC, RF1, mk = RV['floppy_classes']()

    class Empty(RF8):
        """a drive with no disk whose controller still ends READ ID with an error: the change line stays set, whatever steps are made"""
        def _in(s, uc, port, size, ud):
            return 0x80 if port == 0x3F7 else super()._in(uc, port, size, ud)
    read = lambda m: m.int(0x13, ax=0x0201, cx=1, dx=0, es=0x2000, max_insn=40_000_000)
    r = read(mk(RF8))
    check('I11-FLOP5 a turning disk without ID fields: an address-mark or sector error (02h or 04h), not 80h', CF(r) and AH(r) in (2, 4), 'AH=%02X CF=%d' % (AH(r), CF(r)))
    m = mk(RF8); m.preformat(); r = read(m)
    check('I11-FLOP5-CTL1 a formatted disk reads', AH(r) == 0 and not CF(r), 'AH=%02X CF=%d' % (AH(r), CF(r)))
    m = mk(RF8); m.dead = True; r = read(m)
    check('I11-FLOP5-CTL2 READ ID never ends (no index pulses): 80h', AH(r) == 0x80 and CF(r), 'AH=%02X CF=%d' % (AH(r), CF(r)))
    r = read(mk(Empty))
    check('I11-FLOP5-CTL3 the change line stays set (no disk in the drive): not 02h or 04h', CF(r) and AH(r) not in (2, 4), 'AH=%02X CF=%d' % (AH(r), CF(r)))
    r = read(mk(Empty, 1))
    check('I11-FLOP5b a 360K drive (type 1) has no change line: bit 7 of 3F7h set there still gives 02h or 04h, not 80h', CF(r) and AH(r) in (2, 4), 'AH=%02X CF=%d' % (AH(r), CF(r)))


# =============================================================================== AT services
def t_i153():
    N = prelude('tests/test_m9a.py', '\nPIT_US, PIT0_US')
    desc = lambda lim, base, acc: lim.to_bytes(2, 'little') + base.to_bytes(3, 'little') + bytes([acc, 0, 0])
    m, gt = N['boot_post'](), 0x9100
    gdt = bytes(8) + desc(0x3F, gt, 0x93) + desc(7, 0x9200, 0x93) + desc(0xFFFF, 0, 0x93) + desc(0xFFFF, 0x10000, 0x93) + desc(0xFFFF, 0x300, 0x93) + desc(0xFFFF, 0, 0x9B) + bytes(8)
    m.uc.mem_write(gt, gdt)
    if m.a20:
        cnr('I11-I153', 'A20 is open before the call'); return
    r = N['go'](m, 0x15, ax=0x8900, bx=0x2028, cx=0x1234, dx=0x5678, si=gt, di=0x9ABC, bp=0xDEF0, ip=0x6000, cs=0, until=0x6000)
    if not r['cr0'] & 1:
        cnr('I11-I153', 'not in protected mode: AX=%04X' % r['ax']); return
    check('I11-I153 AH=89h with A20 closed: CX and DX come back as passed', (r['cx'], r['dx']) == (0x1234, 0x5678), 'CX=%04X DX=%04X' % (r['cx'], r['dx']))
    check('I11-I153-CTL1 AH=0, CF=0, the INT frame is gone, CS=30h DS=18h ES=20h SS=28h; BX SI DI BP as passed',
          (r['ax'], CF(r), r['sp'], R(m, UC_X86_REG_CS), r['ds'], r['es'], r['ss']) == (0, 0, 0x100, 0x30, 0x18, 0x20, 0x28) and (r['bx'], r['si'], r['di'], r['bp']) == (0x2028, gt, 0x9ABC, 0xDEF0),
          ' '.join('%s=%X' % (k, r[k]) for k in ('ax', 'sp', 'ds', 'es', 'ss', 'bx', 'si', 'di', 'bp')))


def t_rtc4():
    import test_m15_rtccln as Q
    m = Q.mk('pb686', DEFS)
    if m is None:
        cnr('I11-RTC4', 'no POST'); return
    lo = 0xF0000 + m.syms['wt86']
    hi = 0xF0000 + min(v for k, v in m.syms.items() if v > m.syms['wt86'] and not k.startswith('wt86.'))
    m.late, base = False, m.tick

    def tick():
        pc = (R(m, UC_X86_REG_CS) << 4) + (R(m, UC_X86_REG_EIP) & 0xFFFF)
        if m.late and lo <= pc < hi and m.mem(pc, 1)[0] == 0xFB and rd(m, Q.RTC_CNT, 4) < 976 and rd(m, Q.RTC_FLG, 1) == 1 and m.next_pf:
            m.t = max(m.t, m.next_pf)            # the period that ends the wait is over as interrupts come on: IRQ 8 is pending at the STI
            m.late, m.hit = False, True
        base()
    m.tick = tick
    for name, late in (('I11-RTC4', True), ('I11-RTC4-CTL1', False)):
        Q.setup(m)
        m.next0 = m.t + 50_000                   # the next timer tick is far away
        m.late, m.hit = late, False
        r = Q.call15(m, 0x8600, dx=3000)
        if late and not m.hit:
            cnr(name, 'the last period was never met at an STI of wt86'); continue
        check(name + ' 86h for 3000 us, last IRQ 8 %s: back in under 3000 + 2000 us' % ('pending at the STI' if late else 'undisturbed'),
              r['back'] and not r['cf'] and 3000 <= r['us'] < 5000, 'back=%s CF=%d %.0f us' % (r['back'], r['cf'], r['us']))


# =============================================================================== POST and option ROMs
def t_post1():
    D = D5()
    grow = D.rom('push ds\npush word 0x40\npop ds\ninc word [0x13]\npop ds\nretf\n')
    for board in ('pb686', 'ibm5170'):
        B = D.get_build((), board)

        def run(rom, kb=640, B=B):
            m = D.M(B, rom_c0=rom)
            if kb != 640:
                m.uc.mem_unmap(kb * 1024, (640 - kb) * 1024)
            cs, ip = m.boot(0xF0000 + B['syms']['int19'], max_insn=150_000_000, max_resets=40)
            return m, (cs, ip) == (0xF000, B['syms']['int19'])
        m, ok = run(D.RESERVE)
        pat = b''.join((D.PAT0 + i & 0xFFFF).to_bytes(2, 'little') for i in range(512))
        same = m.mem(638 * 1024, 1024) == pat
        check('I11-POST1 [%s] a ROM at C000h lowers 40:13 to 638: POST boots, 40:13 = 638 and the ROM\'s 1 KB is intact' % board, ok and rd(m, 0x413) == 638 and same,
              'reached INT 19h=%s last checkpoint=%02X 40:13=%d data intact=%s' % (ok, m.last_post, rd(m, 0x413), same))
        m, ok = run(D.RETROM)
        check('I11-POST1-CTL1 [%s] an ordinary ROM at C000h: POST boots with 639 KB' % board, ok and rd(m, 0x413) == 639, 'reached=%s 40:13=%d' % (ok, rd(m, 0x413)))
        m, ok = run(grow)
        check('I11-POST1-CTL2 [%s] a ROM that raises 40:13: halt at F7h' % board, not ok and m.last_post == 0xF7, 'reached=%s last=%02X' % (ok, m.last_post))
        if board == 'pb686':
            m, ok = run(D.RETROM, 512)
            check('I11-POST1-CTL3 [pb686] 512 KB of RAM on a 640 KB board: POST boots with 511 KB', ok and rd(m, 0x413) == 511, 'reached=%s last=%02X 40:13=%d' % (ok, m.last_post, rd(m, 0x413)))
            m, ok = run(D.RETROM, 512, D.get_build(('-DM19_NO_LOWMEM',), board))
            check('I11-POST1-CTL4 [pb686] the same with -DM19_NO_LOWMEM (the block at its fixed place, not there): halt at F7h', not ok and m.last_post == 0xF7, 'reached=%s last=%02X' % (ok, m.last_post))


def irq_rom(hook=None, open_=None, hang=False):
    """a card ROM model: hook the vector of IRQ `hook`, open IRQ `open_` in the 8259, then return (or never return)"""
    body = 'push ds\npush ax\nxor ax, ax\nmov ds, ax\n'
    if hook is not None:
        v = 0x08 + hook if hook < 8 else 0x70 + hook - 8
        body += 'mov word [%d], h\nmov [%d], cs\n' % (v * 4, v * 4 + 2)
    if open_ is not None:
        port = 0x21 if open_ < 8 else 0xA1
        body += 'in al, %d\nand al, %d\nout %d, al\n' % (port, 0xFF & ~(1 << (open_ & 7)), port)
    body += 'w: int 8\njmp short w\n' if hang else 'pop ax\npop ds\nretf\n'
    body += 'h: push ax\nmov al, 0x20\nout 0xA0, al\nout 0x20, al\npop ax\niret\n'
    return D5().rom(body)


def t_post4():
    D = D5()
    B = D.get_build((), 'pb686')

    def go(c0=None, c8=None):
        m = D.post(B, rom_c0=c0, rom_c8=c8)
        return m, m.imr[0x21] | m.imr[0xA1] << 8

    plain = go()[1]                             # the masks with no card: every other line must be exactly this

    def row(name, want_open, what, **k):
        m, got = go(**k)
        want = plain
        for n in want_open:
            want &= ~(1 << n)
        check(name + ' ' + what, m.reached and got == want,
              'reached=%s masks at INT 19h %04X, expected %04X (no card %04X)' % (m.reached, got, want, plain))

    row('I11-POST4', (5,), 'a ROM hooks INT 0Dh and opens IRQ 5: open at INT 19h', c8=irq_rom(5, 5))
    row('I11-POST4b', (11,), 'a ROM hooks INT 73h and opens IRQ 11: open at INT 19h', c8=irq_rom(11, 11))
    row('I11-POST4c', (3, 10), 'a ROM at C000h (IRQ 3) and one at C800h (IRQ 10): both open', c0=irq_rom(3, 3), c8=irq_rom(10, 10))
    row('I11-POST4-CTL1', (), 'a stray IRQ 5 opened with no vector hooked stays closed', c8=irq_rom(None, 5))
    row('I11-POST4-CTL2', (), 'a stray IRQ 11 opened with no vector hooked stays closed', c8=irq_rom(None, 11))
    row('I11-POST4-CTL3', (), 'INT 0Dh hooked but IRQ 5 never opened: closed', c8=irq_rom(5, None))
    row('I11-POST4-CTL4', (), 'INT 0Dh hooked, IRQ 7 opened: IRQ 7 stays closed', c8=irq_rom(5, 7))
    row('I11-POST4-CTL5', (), 'a ROM that hooks, opens IRQ 5 and never returns (watchdog): closed', c8=irq_rom(5, 5, hang=True))
    row('I11-POST4-CTL6', (), 'the same on a slave line (IRQ 11): closed', c8=irq_rom(11, 11, hang=True))


# =============================================================================== keyboard
def kbm(mode='ack', num=False):
    K = RV['KB']()
    m = K['boot_post'](mode, bytearray(K['NUM']) if num else None)
    assert m.reached, 'POST did not reach INT 19h'
    wr(m, 0x41A, rd(m, 0x41C))
    return K, m


def words(m):
    h, t, s, e = rd(m, 0x41A), rd(m, 0x41C), rd(m, 0x480), rd(m, 0x482)
    o = []
    while h != t:
        o.append(rd(m, 0x400 + h)); h = h + 2 if h + 2 < e else s
    wr(m, 0x41A, t)
    return o


hx = lambda w: ' '.join('%04X' % x for x in w) or 'nothing'


def t_kbd2():
    K, m = kbm(num=True)
    if m.leds != 2 or rd(m, 0x497, 1) & 0xC7 != 2:
        cnr('I11-KBD2', 'Num Lock is not lit after POST: LEDs=%s 40:97=%02X' % (m.leds, rd(m, 0x497, 1))); return
    n = len(m.sent)
    for f in (1, 0x11, 2, 1):
        K['go'](m, 0x16, ax=f << 8); K['drain'](m)
    check('I11-KBD2-CTL1 INT 16h with 40:17 unchanged sends the keyboard nothing', len(m.sent) == n, 'sent %s' % m.sent[n:])
    wr(m, 0x417, rd(m, 0x417, 1) & ~0x20, 1)
    K['go'](m, 0x16, ax=0x0100); K['drain'](m)
    check('I11-KBD2 a program clears Num Lock in 40:17 and calls INT 16h AH=01h: the LED goes out', m.leds == 0 and rd(m, 0x497, 1) & 0xC7 == 0, 'LEDs=%s 40:97=%02X' % (m.leds, rd(m, 0x497, 1)))
    K, m = kbm('never', num=True)
    n = len(m.sent)
    wr(m, 0x417, rd(m, 0x417, 1) ^ 0x20, 1)
    for _ in range(20): K['go'](m, 0x16, ax=0x0100)
    check('I11-KBD2-CTL2 a keyboard that never answered in POST (40:97 bit 7) is left alone', len(m.sent) == n and rd(m, 0x497, 1) & 0x80, 'sent %s 40:97=%02X' % (m.sent[n:], rd(m, 0x497, 1)))


def t_kbd3():
    K, m = kbm()
    for name, byte, bit in (('a acknowledge (FAh)', 0xFA, 0x10), ('b resend (FEh)', 0xFE, 0x20)):
        wr(m, 0x497, rd(m, 0x497, 1) & 0x0F, 1)
        K['key'](m, byte)
        v = rd(m, 0x497, 1)
        check('I11-KBD3%s answering a program: 40:97 bit %d is set, no key stored' % (name, 4 if bit == 0x10 else 5), v & 0x30 == bit and not words(m), '40:97=%02X' % v)
    wr(m, 0x497, rd(m, 0x497, 1) & 0x0F, 1)
    K['key'](m, 0x3A)                            # Caps Lock: EDh goes out
    K['go'](m, 9)                                # FAh: the mask byte goes out
    v = rd(m, 0x497, 1)
    check('I11-KBD3c between the two bytes of an ordinary update no resend is shown (bit 6 set, bit 5 clear)', v & 0x60 == 0x40, '40:97=%02X' % v)
    K['drain'](m)
    check('I11-KBD3-CTL1 the update ends with the Caps LED lit and bits 3-7 clear', m.leds == 4 and rd(m, 0x497, 1) == 4, 'LEDs=%s 40:97=%02X' % (m.leds, rd(m, 0x497, 1)))


def t_kbd4():
    K, m = kbm()

    def chord(sc, mods=(0x1D,)):
        for s in mods: K['key'](m, s)
        K['key'](m, sc); K['key'](m, sc | 0x80)
        for s in mods: K['key'](m, s | 0x80)
        return words(m)
    none = (0x02, 0x04, 0x05, 0x06, 0x08, 0x09, 0x0A, 0x0B, 0x0D, 0x27, 0x28, 0x29, 0x33, 0x34, 0x35)
    got = {s: chord(s) for s in none}
    check('I11-KBD4a Ctrl with 1 3 4 5 7 8 9 0 = ; \' ` , . / stores nothing', not any(got.values()), ' '.join('%02X:%s' % (s, hx(w)) for s, w in got.items() if w) or 'nothing stored')
    got = {s: chord(s, (0x1D, 0x2A)) for s in none}
    check('I11-KBD4b the same with Shift held as well', not any(got.values()), ' '.join('%02X:%s' % (s, hx(w)) for s, w in got.items() if w) or 'nothing stored')
    want = {0x1E: 0x1E01, 0x2E: 0x2E03, 0x2C: 0x2C1A}
    got = {s: chord(s, (0x1D, 0x2A)) for s in want}
    check('I11-KBD4c Ctrl+Shift+A, C and Z give the control code, as without Shift', all(got[s] == [w] for s, w in want.items()), ' '.join('%02X:%s' % (s, hx(w)) for s, w in got.items()))
    want = {0x03: 0x0300, 0x07: 0x071E, 0x0C: 0x0C1F, 0x01: 0x011B, 0x39: 0x3920, 0x1E: 0x1E01, 0x1A: 0x1A1B, 0x1B: 0x1B1D, 0x2B: 0x2B1C, 0x0E: 0x0E7F, 0x1C: 0x1C0A, 0x0F: 0x9400}
    got = {s: chord(s) for s in want}
    check('I11-KBD4-CTL1 Ctrl with 2 6 - Esc Space A [ ] \\ Backspace Enter Tab keeps its word', all(got[s] == [w] for s, w in want.items()), ' '.join('%02X:%s' % (s, hx(w)) for s, w in got.items()))
    w = chord(0x02, ())
    check('I11-KBD4-CTL2 1 alone is 0231h', w == [0x0231], hx(w))


def t_kbd5():
    K, m = kbm()

    def ins(mod):
        a = rd(m, 0x417, 1) & 0x80
        for s in ([mod] if mod else []) + [0xE0, 0x52, 0xE0, 0xD2] + ([mod | 0x80] if mod else []): K['key'](m, s)
        return bool((rd(m, 0x417, 1) ^ a) & 0x80), words(m)
    for name, mod, word in (('I11-KBD5a Ctrl+Insert', 0x1D, 0x9200), ('I11-KBD5b Alt+Insert', 0x38, 0xA200)):
        t, w = ins(mod)
        check(name + ' (gray key) does not change the insert state', not t and [x & 0xFF00 for x in w] == [word], 'changed=%s word=%s' % (t, hx(w)))
    t, w = ins(0)
    check('I11-KBD5-CTL1 Insert alone changes it', t and w == [0x52E0], 'changed=%s word=%s' % (t, hx(w)))
    t, w = ins(0x2A)
    check('I11-KBD5-CTL2 and so does Shift+Insert', t and w == [0x52E0], 'changed=%s word=%s' % (t, hx(w)))


def t_kbd6():
    K, m = kbm()
    paused = lambda: bool(rd(m, 0x418, 1) & 8)
    K['key'](m, 0x1D)
    m.scan_q.append(0x45); K['go'](m, 9, max_insn=20_000)            # stops inside the pause loop
    if not paused():
        cnr('I11-KBD6', 'Ctrl+Num Lock did not start a pause'); return
    st = []
    for _ in range(4):
        m.scan_q.append(0x45); K['go'](m, 9, max_insn=20_000)        # the keyboard repeats the key that is held
        st.append(paused())
    check('I11-KBD6 Ctrl+Num Lock held: still paused after each of 4 repeats', all(st), 'paused after each repeat: %s' % st)
    wr(m, 0x418, rd(m, 0x418, 1) | 8, 1)
    K['key'](m, 0x1E)
    check('I11-KBD6-CTL1 the A key ends the pause and is not stored', not paused() and not words(m), 'paused=%s' % paused())


def t_kbd7():
    ns = RV['KB']()
    com1(ns['KM'])
    keep = ns['img'], ns['syms'], ns['fin']       # 0.96: console redirection is a build option; this row runs on such a build
    img, syms = build(('-DATLAS_MONITOR',), board=ns['board'])
    ns['img'], ns['syms'], ns['fin'] = img, syms, 0xF0000 + syms['int19']
    try:
        K, m = kbm()
    finally:
        ns['img'], ns['syms'], ns['fin'] = keep
    rx = m.rx = []
    from capstone import Cs, CS_ARCH_X86, CS_MODE_16
    a = m.syms['ser_pump']
    e = min(v for k, v in m.syms.items() if v > a and not k.startswith('ser_pump.'))
    at = [i.address for i in Cs(CS_ARCH_X86, CS_MODE_16).disasm(m.mem(0xF0000 + a, e - a), a) if i.mnemonic == 'mov' and i.op_str == 'word ptr [bx], ax']
    if len(at) != 1:
        cnr('I11-KBD7', 'the store of ser_pump was not found: %s' % at); return
    wr(m, 0x400, 0x3F8); wr(m, PH('CON_RED'), 1, 1); wr(m, 0x412, m.mem(0x412, 1)[0] | 1, 1)      # the flag and its hint (priv.inc)

    def call(stop):
        rx[:] = [ord('s')]
        m.scan_q[:] = [0x1E]                     # the A key is down: IRQ 1 is pending
        held = True
        if stop:
            K['go'](m, 0x16, ax=0x0100, flags=0x202, until=0xF0000 + at[0])
            if R(m, UC_X86_REG_EIP) & 0xFFFF != at[0]:
                return None
            if R(m, UC_X86_REG_EFLAGS) & 0x200:  # interrupts are on: the CPU takes IRQ 1 here
                held = False
                nest(m, 9)
            m.uc.emu_start(0xF0000 + at[0], 0xF0000 + m.stub, 0, 200_000)
        else:
            K['go'](m, 0x16, ax=0x0100, flags=0x202)
        if held: K['go'](m, 9)
        m.scan_q[:] = []
        K['key'](m, 0x9E)
        return sorted(words(m)), held
    for name, stop in (('I11-KBD7 a key arrives', True), ('I11-KBD7-CTL1 the key arrives after the call', False)):
        r = call(stop)
        if r is None:
            cnr(name, 'the store was not reached'); continue
        check(name + (' just before the COM1 byte is stored: both are in the buffer' if stop else ': both are in the buffer'), r[0] == [0x0073, 0x1E61],
              'buffer %s; IRQ 1 %s' % (hx(r[0]), 'held off until later' if r[1] else 'taken at the store'))


def com1(cls):
    """a COM1 for a machine of class cls: once m.rx is a list, 3FDh says ready to send, and data ready while m.rx holds bytes"""
    if 'i11' in cls.__dict__: return
    i0 = cls._in

    def _in(s, uc, port, size, ud):
        rx = getattr(s, 'rx', None)
        if rx is not None and port == 0x3FD: return 0x61 if rx else 0x60
        if rx is not None and port == 0x3F8: return rx.pop(0) if rx else 0
        return i0(s, uc, port, size, ud)
    cls._in, cls.i11 = _in, True


def nest(m, n, **regs):
    """interrupt n is taken at the current instruction: its handler runs on the current stack, then every register comes back"""
    uc = m.uc
    ctx = uc.context_save()
    sp, ss = (R(m, UC_X86_REG_SP) - 6) & 0xFFFF, R(m, UC_X86_REG_SS)
    for k, v in regs.items(): uc.reg_write(getattr(sys.modules['unicorn.x86_const'], 'UC_X86_REG_' + k.upper()), v)
    uc.mem_write((ss << 4) + sp, m.stub.to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little') + (2).to_bytes(2, 'little'))
    uc.reg_write(UC_X86_REG_SP, sp); uc.reg_write(UC_X86_REG_EFLAGS, 2)
    seg, off = rd(m, n * 4 + 2), rd(m, n * 4)
    uc.reg_write(UC_X86_REG_CS, seg)
    uc.emu_start((seg << 4) + off, 0xF0000 + m.stub, 0, 500_000)
    uc.context_restore(ctx)


# =============================================================================== video
def vm(cards=(0x3D4,), rom=False, until='post_setup_hook', defs=()):
    V = VI()
    im, sy = build(defs, board='pb686')
    m = V['CM'](im, sy, cmos_default(), ram_kb=640)
    if until != 'post_setup_hook':
        for s in [s for s in ('mon_window', 'post_setup_hook') if s in sy]: m.uc.mem_write(0xF0000 + sy[s], b'\xc3')
    for c in cards: m.add_card(c)
    if rom: m.extra.append((0xC0000, V['vrom']()))
    cs, ip = m.boot(0xF0000 + sy[until], max_insn=40_000_000)
    assert (cs, ip) == (0xF000, sy[until]), 'POST did not reach %s' % until
    return m


def mono(m):
    wr(m, 0x410, rd(m, 0x410) | 0x30)


def t_vid1():
    m = vm()
    m.int(0x10, ax=0x0003)
    for path, n, k in (('built-in', 0x10, m), ('INT 42h', 0x42, None)):
        if k is None:
            k = vm(rom=True); wr(k, 0x463, 0x3D4); k.int(n, ax=0x0003)
        wr(k, 0x5000, ord('X'), 1); wr(k, 0x5001, 0xFF, 1)

        def s13(al, bl):
            k.uc.mem_write(0xB8000, b'A\x07B\x07')
            k.int(n, ax=0x1300 | al, bx=bl, cx=1, dx=0, bp=0x5000)
            return k.mem(0xB8000, 2)
        a, b, c = s13(0, 0xFF), s13(2, 0x07), s13(0, 0x1E)
        check('I11-VID1a %s: AH=13h AL=0 BL=FFh writes attribute FFh' % path, a == b'X\xff', a.hex())
        check('I11-VID1b %s: AH=13h AL=2 with FFh in the string writes attribute FFh' % path, b == b'X\xff', b.hex())
        k.uc.mem_write(0xB8000, b'A\x07B\x07'); k.int(n, ax=0x0200); k.int(n, ax=0x0E51)
        d = k.mem(0xB8000, 2)
        check('I11-VID1-CTL1 %s: attribute 1Eh is written; AH=0Eh keeps the one on the screen' % path, c == b'X\x1e' and d == b'Q\x07', '%s %s' % (c.hex(), d.hex()))


def t_vid6():
    com1(VI()['CM'])
    m = vm(defs=('-DATLAS_MONITOR',))              # 0.96: console redirection is a build option
    m.rx = []
    wr(m, PH('CON_RED'), 1, 1); wr(m, 0x412, m.mem(0x412, 1)[0] | 1, 1); wr(m, 0x400, 0x3F8)
    wr(m, 0x5000, ord('X'), 1)
    at, hit = 0xF0000 + m.syms['ser_tx'], [1]
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, a, s, d: None if hit else (hit.append(1), uc.emu_stop()), None, at, at)
    for name, inner in (('I11-VID6 with an AH=0Eh call from an interrupt in between', True), ('I11-VID6-CTL1 undisturbed', False)):
        m.int(0x10, ax=0x0003)
        m.uc.mem_write(0xB8000, b'A\x07B\x07C\x07D\x07')
        hit.clear()
        m.int(0x10, ax=0x1300, bx=0x001E, cx=1, dx=0, bp=0x5000)
        if not hit or not R(m, UC_X86_REG_EFLAGS) & 0x200:
            cnr(name, 'ser_tx not reached with interrupts on (hit=%s)' % bool(hit)); continue
        if inner: nest(m, 0x10, ax=0x0E07 + 0x2A, bx=0)
        m.uc.emu_start(at, 0xF0000 + m.stub, 0, 500_000)
        cells = m.mem(0xB8000, 4)
        check(name + ': the string character has its attribute 1Eh', b'X\x1e' in (cells[:2], cells[2:]), cells.hex())


def t_vid2():
    m = vm((0x3D4, 0x3B4))
    mono(m); m.int(0x10, ax=0x0007)
    if rd(m, 0x463) != 0x3B4 or rd(m, 0x449, 1) != 7:
        cnr('I11-VID2', 'mode 7 was not set: 40:63=%04X' % rd(m, 0x463)); return
    wr(m, 0x5000, ord('X'), 1)
    for name, ax, bx in (('a AH=09h', 0x0958, 0x0207), ('b AH=0Ah', 0x0A58, 0x0200), ('c AH=13h', 0x1300, 0x0207)):
        m.uc.mem_write(0xB8000, b'Z\x1f' * 0x2000); m.uc.mem_write(0xB0000, b'.\x07' * 2000)
        m.int(0x10, ax=0x0200, bx=0x0200)
        m.int(0x10, ax=ax, bx=bx, cx=1, dx=0, bp=0x5000)
        c, d = m.mem(0xB8000, 0x4000) == b'Z\x1f' * 0x2000, m.mem(0xB0000, 1)
        check('I11-VID2%s with BH=2 in mode 7: drawn on the monochrome screen, the colour card is not touched' % name, c and d == b'X', 'colour card untouched=%s, B000:0000=%s' % (c, d))
    m.uc.mem_write(0xB0000, b'.\x07' * 2000)
    m.int(0x10, ax=0x0958, bx=0x0007, cx=1)
    check('I11-VID2-CTL1 BH=0 in mode 7 draws at B000:0000', m.mem(0xB0000, 2) == b'X\x07', m.mem(0xB0000, 2).hex())
    m = vm(); m.int(0x10, ax=0x0003); m.int(0x10, ax=0x0958, bx=0x011E, cx=1)
    check('I11-VID2-CTL2 page 1 of mode 3 is at B800:1000', m.mem(0xB9000, 2) == b'X\x1e', m.mem(0xB9000, 2).hex())


def t_vid3():
    b = vm(rom=True, until='int19').cmos[0x14]
    check('I11-VID3 an EGA/VGA ROM owns INT 10h: CMOS 14h bits 5-4 = 00b after POST', b & 0x30 == 0, 'CMOS 14h=%02X' % b)
    m = vm(until='int19'); b = m.cmos[0x14]
    check('I11-VID3-CTL1 a CGA: 10b', b & 0x30 == 0x20 and sums_ok(m.cmos), 'CMOS 14h=%02X' % b)


def t_vid4():
    m = vm((0x3D4, 0x3B4), rom=True)
    mono(m); m.int(0x42, ax=0x0007)
    v = rd(m, 0x44C)
    check('I11-VID4 mode 7 through INT 42h: 40:4C holds one screen (at least 0FA0h)', v >= 4000, '40:4C=%04X' % v)
    check('I11-VID4-CTL1 mode 7 was set, on the monochrome card', rd(m, 0x449, 1) == 7 and rd(m, 0x463) == 0x3B4, '40:49=%02X 40:63=%04X' % (rd(m, 0x449, 1), rd(m, 0x463)))


def t_vid5():
    m = vm((0x3D4, 0x3B4), rom=True)
    mono(m); m.int(0x42, ax=0x0007)
    r = m.int(0x42, ax=0x0400, bx=0x1111, cx=0x2222, dx=0x3333)
    check('I11-VID5 AH=04h through INT 42h: AH=00h, not triggered', AH(r) == 0, 'AH=%02X' % AH(r))
    r = vm().int(0x10, ax=0x0400)
    check('I11-VID5-CTL1 the built-in handler answers AH=00h', AH(r) == 0, 'AH=%02X' % AH(r))


TESTS = (('I11-DISK3', t_disk3), ('I11-DISK6', t_disk6), ('I11-FLOP5', t_flop5), ('I11-I153', t_i153), ('I11-POST1', t_post1), ('I11-POST4', t_post4), ('I11-RTC4', t_rtc4),
         ('I11-KBD2', t_kbd2), ('I11-KBD3', t_kbd3), ('I11-KBD4', t_kbd4), ('I11-KBD5', t_kbd5), ('I11-KBD6', t_kbd6), ('I11-KBD7', t_kbd7),
         ('I11-VID1', t_vid1), ('I11-VID2', t_vid2), ('I11-VID3', t_vid3), ('I11-VID4', t_vid4), ('I11-VID5', t_vid5), ('I11-VID6', t_vid6))
for w in WANT:
    if w not in [t[0] for t in TESTS]:
        cnr(w, 'no such row')
for tid, fn in TESTS:
    if WANT and tid not in WANT:
        continue
    try:
        fn()
    except Exception:                            # a test that crashed did not run: never a pass
        cnr(tid, 'exception: ' + ' / '.join(traceback.format_exc().strip().splitlines()[-3:]))
print('RESULT test_issue11: %d PASS, %d FAIL, %d COULD-NOT-RUN' % (T['PASS'], T['FAIL'], T['COULD-NOT-RUN']))
sys.exit(1 if T['FAIL'] else (2 if T['COULD-NOT-RUN'] else 0))
