# SPDX-License-Identifier: MIT
"""M18 keyboard-service items of the 1.0rc gap audit (D176 Tier 1), each with its M18_NO_* switch as its RED (D178).  Unicorn, both boards.  Nothing here ran on iron.
Keys are put straight into the BDA ring buffer (40:1E-3D, head 40:1A, tail 40:1C, as an INT 09h, or KEYB's copy of IBM's handler, leaves them).

  SV01  bench SV-01 to SV-04: INT 16h AH=92h (KEYB's "extended keyboard functions?" probe) returns AH = 80h, so MS-DOS KEYB uses 10h-12h on a 101-key
        keyboard; AH=A2h (the 122-key functions 20h-22h, which Atlas does not have) comes back unchanged, and an unknown AH (93h) too.
        RED: -DM18_NO_SV01 (92h falls through with AH = 92h) fails.
  SV02  bench SV-01 to SV-04: a key word whose low byte is F0h and high byte not 0 (KEYB writes these for keys an 83/84-key program does not know) is
        dropped by AH=00h and AH=01h (01h peeks past it), and AH=10h / 11h return it with AL = 00h.  A low byte F0h with AH = 0 (Alt + keypad 240) is a
        character and passes untouched.  RED: -DM18_NO_SV02 (F0h packets reach 00h/01h callers and 10h/11h return F0h) fails.

  SV03  bench SV-03: at POST the BIOS reads the keyboard ID (F2h). A keyboard answering FAh ABh 41h (a 101/102-key keyboard through the 8042's translation)
        or FAh ABh 83h leaves 40:96 bit 4 set at the end of POST, before any key; one answering another ID (ABh 84h), or not answering F2h (an 84-key
        keyboard), leaves it clear; the ID bytes never reach the key buffer.  RED: -DM18_NO_SV03 (M17: the bit only after the first E0 key) fails.

Usage: python tests/test_m18_kbd.py [pb686|86box-neat]     exit 1 on a FAIL or a RED not caught."""
import sys, collections
sys.path.insert(0, 'tests')
from harness import *

BOARDS = [a for a in sys.argv[1:] if a in ('pb686', '86box-neat')] or ['pb686', '86box-neat']
tally = collections.Counter()


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', ' / '.join(str(msg).splitlines())[:300])


def red(name, ok, msg=''):
    tally['RED-CAUGHT' if ok else 'RED-MISSED'] += 1
    print('PASS RED' if ok else 'FAIL RED', name, '|', ' / '.join(str(msg).splitlines())[:300])


_cache = {}
def machine(board, defs):
    k = (board, defs)
    if k not in _cache: _cache[k] = build(defs, board=board)
    img, syms = _cache[k]
    m = Machine(img, syms, cmos_default(), ram_kb=640)
    m.add_card(0x3D4)
    m.boot(0xF0000 + syms['post_setup_hook'], max_insn=40_000_000)
    return m


def put_keys(m, words):
    """the ring buffer holds exactly `words` (head at its start)"""
    start = int.from_bytes(m.mem(0x480, 2), 'little')
    m.uc.mem_write(0x400 + start, b''.join(w.to_bytes(2, 'little') for w in words))
    m.uc.mem_write(0x41A, start.to_bytes(2, 'little') + (start + 2 * len(words)).to_bytes(2, 'little'))


def i16(m, ax):
    r = m.int(0x16, ax=ax, max_insn=2_000_000)
    return r['ax'], r['fl']


def sc_sv01(board, defs):
    m = machine(board, defs)
    got = {ah: i16(m, ah << 8)[0] >> 8 for ah in (0x92, 0xA2, 0x93)}
    return got[0x92] == 0x80 and got[0xA2] == 0xA2 and got[0x93] == 0x93, 'AH back for 92h, A2h, 93h: ' + ', '.join('%02Xh -> %02Xh' % kv for kv in got.items())


def sc_sv02(board, defs):
    m = machine(board, defs)
    out = []
    put_keys(m, [0x1AF0, 0x1E61]); out.append(('00h', '%04X' % i16(m, 0x0000)[0], '1E61'))                       # dropped, the next key comes
    put_keys(m, [0x1AF0, 0x1E61]); ax, fl = i16(m, 0x0100); out.append(('01h', '%04X%s' % (ax, '' if fl & 0x40 else '+'), '1E61+'))   # peeks past it
    put_keys(m, [0x1AF0]); out.append(('10h', '%04X' % i16(m, 0x1000)[0], '1A00'))
    put_keys(m, [0x1AF0]); ax, fl = i16(m, 0x1100); out.append(('11h', '%04X%s' % (ax, '' if fl & 0x40 else '+'), '1A00+'))
    put_keys(m, [0x00F0]); out.append(('00h Alt+240', '%04X' % i16(m, 0x0000)[0], '00F0'))                          # a character, not a packet
    put_keys(m, [0x00F0]); out.append(('10h Alt+240', '%04X' % i16(m, 0x1000)[0], '00F0'))
    return all(g == w for _n, g, w in out), '; '.join('%s got %s want %s' % x for x in out) + ' (+ = ZF clear, a key)'


for board in BOARDS:
    for item, fn, sw, what in (('SV01', sc_sv01, 'M18_NO_SV01', 'INT 16h AH=92h returns AH = 80h; A2h and 93h unchanged'),
                               ('SV02', sc_sv02, 'M18_NO_SV02', 'F0h packets: dropped by 00h/01h, AL = 00h from 10h/11h; Alt+240 untouched')):
        ok, msg = fn(board, ())
        check(f'{item} [{board}] {what} (bench SV-01 to SV-04)', ok, msg)
        ok, msg = fn(board, ('-D' + sw,))
        red(f'{item} [{board}] -- fails with -D{sw} (the M17 INT 16h)', not ok, msg)


# ---------------------------------------------------------------- SV03
class KID(Machine):
    """the harness keyboard, plus an answer to F2h (read ID): kid = the bytes after FAh, or None = F2h ignored (an 84-key keyboard)"""
    kid = None
    def _out(s, uc, port, size, val, ud):
        if port == 0x60 and s.kbd_cmd is None and s.kbd_ack and not s.led_expect and val == 0xF2:
            if s.kid is not None:
                s.scan_q.extend((0xFA,) + tuple(s.kid))
            return
        return super()._out(uc, port, size, val, ud)


def sc_sv03(board, defs):
    out = []
    for kid in ((0xAB, 0x41), (0xAB, 0x83), (0xAB, 0x84), None):
        k = (board, defs)
        if k not in _cache: _cache[k] = build(defs, board=board)
        img, syms = _cache[k]
        KID.kid = kid
        m = KID(img, syms, cmos_default(), ram_kb=640)
        m.add_card(0x3D4)
        m.boot(0xF0000 + syms['post_setup_hook'], max_insn=40_000_000)
        b96 = m.mem(0x496, 1)[0]
        head, tail = int.from_bytes(m.mem(0x41A, 2), 'little'), int.from_bytes(m.mem(0x41C, 2), 'little')
        out.append((kid, b96, head == tail))
    want = {(0xAB, 0x41): True, (0xAB, 0x83): True, (0xAB, 0x84): False, None: False}
    ok = all(bool(b & 0x10) == want[kid] and empty for kid, b, empty in out)
    return ok, '; '.join('ID %s: 40:96=%02X, key buffer %s' % ('none' if kid is None else ' '.join('%02X' % x for x in kid), b, 'empty' if e else 'NOT empty') for kid, b, e in out)


for board in BOARDS:
    ok, msg = sc_sv03(board, ())
    check(f'SV03 [{board}] the keyboard ID at POST: ABh 41h / ABh 83h set 40:96 bit 4, ABh 84h and no answer leave it clear, no ID byte in the key buffer (bench SV-03)', ok, msg)
    ok, msg = sc_sv03(board, ('-DM18_NO_SV03',))
    red(f'SV03 [{board}] -- fails with -DM18_NO_SV03 (M17: 40:96 bit 4 only after the first E0 key)', not ok, msg)

print(dict(tally))
sys.exit(1 if tally['FAIL'] or tally['RED-MISSED'] else 0)
