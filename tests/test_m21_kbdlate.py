# SPDX-License-Identifier: MIT
"""A keyboard that is slow to wake (2026-12-28).  IBM's PC AT Technical Reference (March 1984, pp. 4-4 and 4-5, as given by the coordinating session; not opened
here): the keyboard's power-on reset lasts 300 ms to 9 s, its self-test (BAT) 600 to 900 ms, and only then does it answer commands, within 20 ms.
    python tests/test_m21_kbdlate.py [-D...]      exit 0 all PASS, 1 a FAIL (or a RED not caught)

Evidence kind: CPU MODEL (tests/test_m15_kbr.py KBRM on Unicorn), no timing; row W is arithmetic on Intel's 80286 clock counts.  Not hardware.
The keyboard here hears nothing until it wakes at a chosen point of POST, then sends AAh by itself.  Until then the 8042 either stays silent ('mute') or answers
every byte with FEh, as an 8042 that times out a transmission does ('fe').

ROWS
  W   the BAT wait alone (KBR_BAT_N x 65536 passes of the loop in kbr_post) lasts over 900 ms on a 25 MHz 80286 with every bus cycle at zero wait states
  L   woken inside the BAT wait ('mute'): "Keyboard: reset OK" and no error line
  M   woken after the reset gave up, at led_post, at the Setup window, and at INT 19h: POST gets to INT 19h; the late AAh puts no key in the buffer and leaves no
      shift state; then 'a' is typed as 'a', and Caps Lock works and sends its light (which also clears the error bit 40:97 bit 7)
  RED -DBUG_M15_KBR_HALT: the M rows fail (POST halts on a keyboard that is not awake yet)
"""
import sys, os, re
for _n in [n for n in ('ATLAS_NASM_DEFS',) if n in os.environ]: os.environ.pop(_n)
_defs = tuple(a for a in sys.argv[1:] if a.startswith('-D'))
sys.argv = sys.argv[:1]
import test_m15_kbr as K
from harness import *

BOARD = 'ibm5170'
fails = 0
def check(name, ok, msg=''):
    global fails
    fails += not ok
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:400], flush=True)


class Late(K.KBRM):
    """wake: a symbol, or a number of status reads after kbr_post is entered"""
    def __init__(s, img, syms, cmos, wake, mode, **k):
        s.wake, s.mode, s.awake, s.armed = wake, mode, False, None
        super().__init__(img, syms, cmos, **k)
        if isinstance(wake, str):
            a = 0xF0000 + syms[wake]
            s.uc.hook_add(UC_HOOK_CODE, lambda *_: s.up(), None, a, a)
        a = 0xF0000 + syms['kbr_post']
        s.uc.hook_add(UC_HOOK_CODE, lambda *_: setattr(s, 'armed', s.n64), None, a, a)

    def up(s):
        if not s.awake:
            s.awake = True; s.q.append(0xAA)

    def _in(s, uc, port, size, ud):
        if port == 0x64 and isinstance(s.wake, int) and s.armed is not None and s.n64 - s.armed >= s.wake:
            s.up()
        return super()._in(uc, port, size, ud)

    def _out(s, uc, port, size, val, ud):
        if port == 0x60 and s.expect is None and not s.awake:
            s.kev.append(('lost', val & 255))
            if s.mode == 'fe': s.q.append(0xFE)
            return
        return super()._out(uc, port, size, val, ud)


def key(m, *codes):
    """each byte arrives as IRQ 1; the keyboard's own answers follow the same way"""
    for c in codes:
        m.q.append(c)
        while m.q:
            m.int(9)
def bda(m, a, n=1): return int.from_bytes(m.mem(0x400 + a, n), 'little')


def run(B, wake, mode):
    img, syms = B
    m = Late(img, syms, K.cmos_b1(False), wake, mode, port=0x49, ram_kb=1024)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], b'\xC3')
    m.add_card(0x3D4); m.syms = syms
    K.post(m, max_insn=200_000_000)
    m.lines = [l for l in K.text(m).replace('\r', '').split('\n') if l.startswith('Keyboard') and 'system flag' not in l]
    return m


def late_ok(m):
    if not m.reached: return False, 'INT 19h not reached: %s' % m.lines
    m.up()                                              # woken at INT 19h at the latest
    while m.q: m.int(9)
    empty, shift = bda(m, 0x1A, 2) == bda(m, 0x1C, 2), bda(m, 0x17)
    key(m, 0x1E, 0x9E)
    a = m.int(0x16, ax=0)['ax'] & 0xFFFF
    m.led_mask_got = None
    key(m, 0x3A, 0xBA)
    caps, led, err = bool(bda(m, 0x17) & 0x40), m.led_mask_got, bool(bda(m, 0x97) & 0x80)
    ok = empty and shift & 0x0F == 0 and a == 0x1E61 and caps and led == 4 and not err
    return ok, 'buffer empty=%s shift=%02X a=%04X caps=%s light=%s error bit=%s %s' % (empty, shift, a, caps, led, err, m.lines)


def main():
    src = K._SRC
    loop = re.search(r'^\.w:\s+in al, 0x64\n\s+test al, 1\n\s+jnz \.got\n\s+loop \.w', src.replace('\r', ''), re.M)
    clocks = 5 + 3 + 3 + 9                              # Intel 80286: IN AL,imm 5; TEST AL,imm 3; Jcc not taken 3; LOOP taken 8 + m, m at least 1
    ms = K.KBR_BAT_N * 65536 * clocks / 25e6 * 1000
    check('W  the BAT wait is over 900 ms at 25 MHz, no wait states', loop is not None and ms > 900, '%d passes x %d clocks = %.0f ms (6 MHz: %.1f s)' % (K.KBR_BAT_N * 65536, clocks, ms, ms * 25 / 6000))
    B = build(_defs, board=BOARD)
    m = run(B, 300_000, 'mute')
    check('L  woken inside the wait', m.reached and m.lines == ['Keyboard: reset OK'], m.lines)
    for mode in ('mute', 'fe'):
        for wake in ('kbr_post.en', 'led_post', 'post_setup_hook', 'int19'):
            ok, why = late_ok(run(B, wake, mode)); check('M  %s, woken at %s' % (mode, wake), ok, why)
    if not _defs:
        ok, why = late_ok(run(build(('-DBUG_M15_KBR_HALT',), board=BOARD), 'int19', 'mute'))
        check('RED -DBUG_M15_KBR_HALT: M fails', not ok, why)
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
