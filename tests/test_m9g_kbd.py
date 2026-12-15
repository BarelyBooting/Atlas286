# SPDX-License-Identifier: MIT
"""M9g keyboard (iron F10): INT 09h stores (scan code, 00h) for Alt+letter and Alt+digit (the IBM Alt-table miss; EDIT's Alt menu needs it) and the plain ASCII only without Alt.
Unicorn, scan-code sequences through the REAL INT 09h and INT 16h (the keyboard model, helpers and BDA ring are those of tests/test_m9e.py, executed up to its section P).
Everything M9e/M6 had stays: Ctrl-Alt-Del, the INT 15h 4Fh/85h hooks, the LED protocol, Shift/Caps.  RED: the build with the switch off (-DNO_G_ALT) stores ASCII for Alt+letter.
Usage: python tests/test_m9g_kbd.py [-D...]   exit 1 on FAIL."""
import sys
sys.path.insert(0, 'tests')
_src = open('tests/test_m9e.py', encoding='utf-8').read().split('# ====================================================================== P:')[0]
exec(compile(_src, 'test_m9e.py[prelude]', 'exec'))
RED = lambda n, cond, msg='': check('RED ' + n, cond, msg)
ALT, ALT_UP = 0x38, 0xB8
SHIFT, SHIFT_UP = 0x2A, 0xAA

def word(m):                                         # the key word the last key stored (buffer tail - 2), via the BDA ring
    t = rd(m, 0x41C); return rd(m, 0x400 + (t - 2 if t != rd(m, 0x480) else rd(m, 0x482) - 2))
def press(m, sc, alt=False, shift=False):
    """make/break of one key with the modifiers held around it; returns the key word stored, or None when nothing was stored"""
    n0 = rd(m, 0x41C)
    if alt: key(m, ALT)
    if shift: key(m, SHIFT)
    key(m, sc)
    w = word(m) if rd(m, 0x41C) != n0 else None
    wr(m, 0x41A, rd(m, 0x41C))                        # the program has read it: head = tail, so the 15-word ring never fills
    key(m, sc | 0x80)
    if shift: key(m, SHIFT_UP)
    if alt: key(m, ALT_UP)
    return w
def tables():
    lo = bytes(img[syms['kb_lo']:syms['kb_lo'] + 0x3A])
    letters = {sc: lo[sc] for sc in range(0x3A) if 0x61 <= lo[sc] <= 0x7A}
    digits = {sc: lo[sc] for sc in range(0x02, 0x0C)}
    return lo, letters, digits

def suite(tag, expect_alt):
    lo, letters, digits = tables()
    m = boot_post('ack')
    # letters: 26 of them, derived from the live scan table, not typed
    bad = []
    for sc, ch in letters.items():
        w = press(m, sc, alt=True)
        want = (sc << 8) | 0x00 if expect_alt else (sc << 8) | ch
        if w != want: bad.append((hex(sc), None if w is None else hex(w), hex(want)))
    check(f'{tag}1 Alt+letter (all {len(letters)} letter keys) stores ({"scan code, 00h" if expect_alt else "scan code, ASCII"})', len(letters) == 26 and not bad, f'{len(bad)} wrong, first {bad[:3]}')
    bad = []
    for sc, ch in digits.items():
        w = press(m, sc, alt=True)
        want = ((sc + 0x76) << 8) if expect_alt else (sc << 8) | ch     # F1b (2026-10-08): the IBM Alt+digit words 7800h-8100h; M9g had (scan, 00h)
        if w != want: bad.append((hex(sc), None if w is None else hex(w), hex(want)))
    check(f'{tag}2 Alt+digit (the ten digit-row keys 02h-0Bh) stores ({"the IBM word 7800h-8100h (F1b; M9g had scan code, 00h)" if expect_alt else "scan code, ASCII"})', len(digits) == 10 and not bad, f'{len(bad)} wrong, first {bad[:3]}')
    return m, letters, digits, lo

m, letters, digits, lo = suite('K', True)
bad = [(hex(sc), hex(press(m, sc) or 0)) for sc, ch in letters.items() if press(m, sc) != (sc << 8 | ch)]
check('K3 without Alt the plain ASCII is stored (scan, ASCII) for all letters', not bad, str(bad[:3]))
bad = [hex(sc) for sc, ch in digits.items() if press(m, sc) != (sc << 8 | ch)]
check('K4 without Alt the digit row stores (scan, ASCII)', not bad, str(bad[:3]))
w = press(m, 0x1E, shift=True)
check('K5 Shift+A (no Alt) is (1Eh, "A"); Caps Lock still flips case; Alt+Shift+A is (1Eh, 00h)', w == 0x1E41 and press(m, 0x1E, alt=True, shift=True) == 0x1E00, f'shift={w:04X}')
key(m, 0x3A); drain(m); key(m, 0xBA); drain(m)
w_caps = press(m, 0x1E); w_altcaps = press(m, 0x1E, alt=True)
key(m, 0x3A); drain(m); key(m, 0xBA); drain(m)
check('K5b Caps Lock on: "a" is "A"; Alt+a is still (1Eh, 00h)', w_caps == 0x1E41 and w_altcaps == 0x1E00, f'caps={w_caps:04X} altcaps={w_altcaps:04X}')
# the Alt state is the BDA flag: released Alt returns the ASCII; other keys are untouched
check('K6 after Alt is released the next letter is ASCII again,', press(m, 0x1E) == 0x1E61 and rd(m, 0x417, 1) & 8 == 0, '')
res = {}
for nm, sc in (('Esc', 0x01), ('Backspace', 0x0E), ('Tab', 0x0F), ('Enter', 0x1C), ('Space', 0x39)):
    res[nm] = (press(m, sc, alt=True), press(m, sc))
check('K7 Alt with Esc, Backspace, Tab, Enter, Space: F1b words 0100h, 0E00h, A500h, 1C00h and (unchanged) 3920h; M9g stored the plain word (0000 low byte only for Space)', {k: v[0] for k, v in res.items()} == {'Esc': 0x0100, 'Backspace': 0x0E00, 'Tab': 0xA500, 'Enter': 0x1C00, 'Space': 0x3920} and res['Space'][0] == res['Space'][1], str({k: (hex(a or 0), hex(b or 0)) for k, (a, b) in res.items()}))
res = {hex(sc): press(m, sc, alt=True) for sc in (0x3B, 0x44, 0x48, 0x4B, 0x53)}
# F1 (2026-10-08) supersedes the M9g wording: Alt+F1/F10 are the IBM words 6800h/7100h (were (scan, 00h)); Alt+keypad cursor keys are digit entry (nothing stored until Alt is released); Alt+Del stays (53h, 00h)
check('K8 Alt+F1/F10 = 6800h/7100h (F1: IBM Alt-F table), Alt+keypad Up/Left store nothing (Alt+number entry), Alt+Del stays 5300h',
      res['0x3b'] == 0x6800 and res['0x44'] == 0x7100 and res['0x48'] is None and res['0x4b'] is None and res['0x53'] == 0x5300, str({k: (None if v is None else hex(v)) for k, v in res.items()}))
# INT 16h: what a program (EDIT) reads
n0 = rd(m, 0x41C); key(m, ALT); key(m, 0x21); key(m, 0xA1); key(m, ALT_UP)       # Alt+F
r1 = m.int(0x16, ax=0x0100) if False else None
r = go(m, 0x16, ax=0x0000)
check('K9 INT 16h AH=00h after Alt+F returns AX = 2100h (EDIT sees the Alt-F menu key)', r['ax'] == 0x2100, f"ax={r['ax']:04X}")
# the old behaviours that must not move
m2 = boot_post('ack'); m2.sent.clear()
code = asm('mov [cs:0x5100], ax\n clc\n retf 2'); m2.uc.mem_write(0x5200, code); wr(m2, 0x15 * 4, 0x5200); wr(m2, 0x15 * 4 + 2, 0)
key(m2, ALT); wr(m2, 0x5100, 0); n1 = rd(m2, 0x41C); key(m2, 0x1E)
check('K10 INT 15h 4Fh hook consuming the key: nothing is stored for Alt+A, the hook saw AX = 4F1Eh', rd(m2, 0x5100) == 0x4F1E and rd(m2, 0x41C) == n1, f'hook={rd(m2, 0x5100):04X}')
m2 = boot_post('ack'); m2.sent.clear()
code = asm('mov [cs:0x5100], ax\n stc\n retf 2'); m2.uc.mem_write(0x5200, code); wr(m2, 0x15 * 4, 0x5200); wr(m2, 0x15 * 4 + 2, 0)
w = press(m2, 0x1E, alt=True)
check('K11 INT 15h 4Fh hook passing the key (CF set): Alt+A is still stored as 1E00h', w == 0x1E00, f'w={w}')
m2 = boot_post('ack'); m2.sent.clear()
key(m2, 0x3A); drain(m2); key(m2, 0xBA); key(m2, 0x45); drain(m2); key(m2, 0xC5)
check('K12 LEDs: Caps then Num toggles still send EDh with the mask (04h, then 06h)', m2.sent == [0xED, 0x04, 0xED, 0x06], f'sent={m2.sent}')
m2 = boot_post('ack')
def chord(m, seq):                         # single-step: Unicorn's 'until' misses a far-jump target (as test_m6)
    E = 0xF0000 + syms['entry']
    for sc in seq:
        m.scan_q.append(sc)
        for r_, v in ((UC_X86_REG_AX, 0), (UC_X86_REG_DS, 0x40), (UC_X86_REG_SS, 0x30), (UC_X86_REG_SP, 0x100 - 6)): m.uc.reg_write(r_, v)
        m.uc.mem_write(0x300 + 0x100 - 6, (m.stub).to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little') + (2).to_bytes(2, 'little'))
        seg, off = rd(m, 0x26), rd(m, 0x24)
        m.uc.reg_write(UC_X86_REG_CS, seg); pc = (seg << 4) + off
        for _ in range(900):
            try: m.uc.emu_start(pc, 0, 0, 1)
            except UcError: break
            pc = (R(m, UC_X86_REG_CS) << 4) + R(m, UC_X86_REG_EIP)
            if pc == E: return True
            if pc == 0xF0000 + m.stub: break
    return False
r = chord(m2, [0x1D, 0x38, 0x53])
check('K13 Ctrl-Alt-Del still reaches the reset entry with 40:72 = 1234h', r and rd(m2, 0x472) == 0x1234, f'reached={r} 40:72={rd(m2, 0x472):04X}')
m2 = boot_post('ack')
check('K14 Ctrl+letter (no Alt) is still the control code (Ctrl-A = 01h), buffer not flooded', (lambda: (key(m2, 0x1D), key(m2, 0x1E), key(m2, 0x9E), key(m2, 0x9D), word(m2))[-1] == 0x1E01)(), f'w={word(m2):04X}')

# ---- RED: the same suite on the build with the M9g switch off (the M6-M9f mapping) must show ASCII for Alt+letter / Alt+digit
img_g, syms_g = img, syms
img, syms = build(defs + ('-DNO_G_ALT',), board=board)
try:
    lo2, letters2, digits2 = tables()
    m3 = boot_post('ack')
    w = press(m3, 0x21, alt=True); wd = press(m3, 0x02, alt=True)
finally:
    img, syms = img_g, syms_g
RED('K1/K2 -DNO_G_ALT: Alt+F stores (21h, "f") = 2166h and Alt+1 stores (02h, "1") = 0231h, the iron F10 behaviour: the check can fail', w == 0x2166 and wd == 0x0231, f'altF={w:04X} alt1={wd:04X}')
sys.exit(1 if tally['FAIL'] else 0)
