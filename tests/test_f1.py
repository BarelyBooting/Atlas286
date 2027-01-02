# SPDX-License-Identifier: MIT
"""F1: AT keyboard and interrupt-plumbing completeness under Unicorn. Scan-code sequences go through the REAL INT 09h and INT 16h (the 8042 path: port 60h bytes raising the handler, ACKs from a keyboard MODEL).
Prelude, keyboard model and helpers are those of tests/test_m9e.py (executed up to its section P). Every behaviour has a section. Every section except M, R, T, X, N and D has a RED build switch (-DNO_F1_* / BUG_*) that must make it FAIL (corrected 2026-10-21:
T, X and N lost theirs when D113 deleted NO_F1_TYPEMATIC / NO_F1_STORE / NO_F1_IRQ9 on 2026-10-20; M, R and D never had one; the list is REDS in __main__).
(Superseded 2026-10-21: "every section has a RED build switch (-DNO_F1_* / BUG_*) that must make it FAIL".)
Expected values are typed here from the public IBM AT / enhanced-keyboard tables (independent of the BIOS tables). Logic only: the keyboard is a MODEL, the speaker is a port log, there is no clock.
Usage: python tests/test_f1.py [-D...]   exit 1 on FAIL.   F1_BOARD=86box-neat for the NEAT image (default pb686).
Sections: K keypad/Num Lock, G gray keys, A Alt+keypad, I Insert, M Ctrl/Alt left-right, F function keys, S INT 16h filtering, B Ctrl-Break, P Print Screen, W Pause, Q SysRq, C Ctrl-Alt-Del, R INT 16h 02h/12h,
T typematic, X AH=05h, E buffer-full beep and stray codes, N IRQ9, H INT 13h, Z POST without a keyboard, D D18 (no write to 40:A1-FF)."""
import sys, os
sys.path.insert(0, 'tests')
os.environ.setdefault('M9E_BOARD', os.environ.get('F1_BOARD', 'pb686'))
_src = open('tests/test_m9e.py', encoding='utf-8').read().split('# ====================================================================== P:')[0]
exec(compile(_src, 'test_m9e.py[prelude]', 'exec'))
sys.setrecursionlimit(10000)

class KM2(KM):
    """KM + an ordered log of the port writes that matter (EOI to either PIC, speaker, timer 2, POST-code marker port 80h) and a port 61h that reads back what was written."""
    def __init__(self, *a, **k):
        self.plog, self.p61 = [], 0x0C
        super().__init__(*a, **k)
    def _in(self, uc, port, size, ud):
        if port == 0x61: return self.p61 ^ self.rfbit()   # D243 item 2 (the owner's AR-61): bit 4 moves inside hw_chk's refresh loop (harness rfbit); elsewhere what was written
        return super()._in(uc, port, size, ud)
    def _out(self, uc, port, size, val, ud):
        if port in (0x20, 0xA0, 0x61, 0x42, 0x43, 0x80): self.plog.append((port, val & 255))
        if port == 0x61: self.p61 = val & 255
        super()._out(uc, port, size, val, ud)

def boot2(mode='ack', cmos=None, refresh=True, max_insn=12_000_000):
    m = KM2(img, syms, cmos if cmos is not None else cmos_default(), mode=mode)
    m.refresh = refresh                                  # False: 61h bit 4 never moves (Z3)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    m.add_card(0x3D4)
    cs, ip = m.boot(0xF0000 + syms['int19'], max_insn=max_insn, max_resets=6)
    m.reached = (cs, ip) == (0xF000, syms['int19'])
    m.defvec = {v: (rd(m, v * 4), rd(m, v * 4 + 2)) for v in (0x05, 0x0A, 0x15, 0x1B, 0x71)}
    return m

def kreset(m):
    for a, v, n in ((0x417, 0, 1), (0x418, 0, 1), (0x419, 0, 1), (0x496, 0, 1), (0x497, 0, 1), (0x471, 0, 1), (0x41A, 0x1E, 2), (0x41C, 0x1E, 2), (0x500, 0, 1)): wr(m, a, v, n)
    for f in ('KB_OP', 'KB_PEND', 'KB_TM', 'LED_RTY', 'LED_TMO'): m.uc.mem_write(PH(f), b'\0')
    m.scan_q.clear(); m.sent.clear(); m.plog.clear(); m.leds = None; m.expect = False; m.mode = 'ack'; m.rs.clear()
    for v, (o, s) in m.defvec.items(): wr(m, v * 4, o); wr(m, v * 4 + 2, s)
    clr_stub_state(m)
def prep(m, *vecs):
    kreset(m)
    for v in vecs: stub(m, v, {0x05: STUB05, 0x1B: STUB1B, 0x15: STUB15, 0x0A: STUB0A}[v], {0x05: 0x5200, 0x1B: 0x5300, 0x15: 0x5400, 0x0A: 0x5500}[v])
def words(m, clear=True):
    h, t, out = rd(m, 0x41A), rd(m, 0x41C), []
    while h != t:
        out.append(rd(m, 0x400 + h)); h += 2
        if h >= rd(m, 0x482): h = rd(m, 0x480)
    if clear: wr(m, 0x41A, t)
    return out
def feed(m, seq, clear=True):
    for sc in seq:
        key(m, sc); drain(m)
    return words(m, clear)
def tap(sc): return [sc, sc | 0x80]
def gtap(sc): return [0xE0, sc, 0xE0, sc | 0x80]
def hold(mods, body, rel=None):                      # make the modifiers, the body, break the modifiers in reverse
    return list(mods) + list(body) + [x | 0x80 for x in reversed(rel if rel is not None else mods)]
SH, CT, AL = 0x2A, 0x1D, 0x38
def S(m): return rd(m, 0x417, 1)
def fmt(ws): return '[' + ' '.join(f'{w:04X}' for w in ws) + ']'
def stub(m, vec, src, addr):
    m.uc.mem_write(addr, asm(src)); wr(m, vec * 4, addr); wr(m, vec * 4 + 2, 0)

STUB05 = '''inc word [cs:0x5100]
 push bp
 mov bp, sp
 mov ax, [bp+6]
 mov [cs:0x5102], ax
 pop bp
 push ds
 mov ax, 0x50
 mov ds, ax
 mov al, [0]
 mov [cs:0x5104], al
 pop ds
 mov al, 5
 out 0x80, al
 iret'''
STUB1B = '''inc word [cs:0x5110]
 push ds
 mov ax, 0x40
 mov ds, ax
 mov ax, [0x1A]
 mov [cs:0x5112], ax
 mov ax, [0x1C]
 mov [cs:0x5114], ax
 mov al, [0x71]
 mov [cs:0x5116], al
 pop ds
 mov al, 0x1B
 out 0x80, al
 iret'''
STUB15 = '''cmp ah, 0x4F
 jne r
 stc
 retf 2
r: cmp ah, 0x85
 jne x
 push bx
 mov bx, [cs:0x5120]
 mov [cs:bx+0x5122], ax
 add bx, 2
 mov [cs:0x5120], bx
 pop bx
 mov al, 0x15
 out 0x80, al
 xor ah, ah
 clc
 retf 2
x: stc
 retf 2'''
STUB0A = '''push ax
 mov al, 0x0A
 out 0x80, al
 pop ax
 iret'''
def clr_stub_state(m):
    for a in (0x5100, 0x5102, 0x5104, 0x5110, 0x5112, 0x5114, 0x5116, 0x5120): wr(m, a, 0)

NUMOFF = {sc: sc << 8 for sc in (0x47, 0x48, 0x49, 0x4B, 0x4C, 0x4D, 0x4F, 0x50, 0x51, 0x52, 0x53)}
DIG = {0x47: '7', 0x48: '8', 0x49: '9', 0x4B: '4', 0x4C: '5', 0x4D: '6', 0x4F: '1', 0x50: '2', 0x51: '3', 0x52: '0', 0x53: '.'}
CTRL_KP = {0x47: 0x7700, 0x48: 0x8D00, 0x49: 0x8400, 0x4A: 0x8E00, 0x4B: 0x7300, 0x4C: 0x8F00, 0x4D: 0x7400, 0x4E: 0x9000, 0x4F: 0x7500, 0x50: 0x9100, 0x51: 0x7600, 0x52: 0x9200, 0x53: 0x9300}
GRAY_CTRL = {0x47: 0x77E0, 0x48: 0x8D00, 0x49: 0x84E0, 0x4B: 0x73E0, 0x4D: 0x74E0, 0x4F: 0x75E0, 0x50: 0x9100, 0x51: 0x76E0, 0x52: 0x9200, 0x53: 0x9300}
GRAY = (0x47, 0x48, 0x49, 0x4B, 0x4D, 0x4F, 0x50, 0x51, 0x52, 0x53)

# ---------------------------------------------------------------- sections: each takes the check function `ck` (check normally, a recorder in a RED run) and returns nothing
def sec_K(ck, m):
    kreset(m)
    got = {sc: feed(m, tap(sc)) for sc in list(NUMOFF) + [0x4A, 0x4E]}
    ok = all(got[sc] == [NUMOFF[sc]] for sc in NUMOFF) and got[0x4A] == [0x4A2D] and got[0x4E] == [0x4E2B]
    ck('K1 Num Lock off: keypad 47h-53h give (scan, 00h) cursor codes; keypad - and + give (4Ah, "-") and (4Eh, "+")', ok, str({hex(k): fmt(v) for k, v in got.items() if v != [NUMOFF.get(k, -1)]}))
    feed(m, tap(0x45)); kb = S(m) & 0x20
    got = {sc: feed(m, tap(sc)) for sc in DIG}
    bad = {hex(sc): fmt(v) for sc, v in got.items() if v != [(sc << 8) | ord(DIG[sc])]}
    ck('K2 Num Lock on (toggled by the real 45h key, LED exchange drained): keypad digits 7 8 9 4 5 6 1 2 3 0 . with their scan codes', kb == 0x20 and not bad, f'numlock={kb:02X} wrong={bad}')
    got = {sc: feed(m, hold([SH], tap(sc))) for sc in DIG}
    ok = all(got[sc] == [sc << 8] for sc in DIG)
    ck('K3a Num Lock on + Shift: the keypad gives cursor codes again (Shift inverts)', ok, str({hex(k): fmt(v) for k, v in got.items() if v != [k << 8]}))
    feed(m, tap(0x45)); assert not S(m) & 0x20
    got = {sc: feed(m, hold([SH], tap(sc))) for sc in DIG}
    bad = {hex(sc): fmt(v) for sc, v in got.items() if v != [(sc << 8) | ord(DIG[sc])]}
    ck('K3b Num Lock off + Shift: the keypad gives digits', not bad, str(bad))
    got = {sc: feed(m, hold([CT], tap(sc))) for sc in CTRL_KP}
    bad = {hex(sc): fmt(v) for sc, v in got.items() if v != [CTRL_KP[sc]]}
    ck('K4 Ctrl + keypad: the Ctrl words (Left 7300, Right 7400, End 7500, PgDn 7600, Home 7700, PgUp 8400, Up 8D00, Down 9100, Ins 9200, Del 9300, 5 8F00, - 8E00, + 9000)', not bad, str(bad))
    feed(m, tap(0x45))
    got = {sc: feed(m, hold([CT], tap(sc))) for sc in CTRL_KP}
    ck('K4b ... with Num Lock on the Ctrl words are the same', all(got[sc] == [CTRL_KP[sc]] for sc in CTRL_KP), '')
    feed(m, tap(0x45))
def sec_G(ck, m):
    kreset(m)
    bad = {}
    for nl in (0, 1):
        wr(m, 0x417, 0x20 if nl else 0, 1)
        for sh in (0, 1):
            for sc in GRAY:
                w = feed(m, hold([SH], gtap(sc)) if sh else gtap(sc))
                if w != [(sc << 8) | 0xE0]: bad[(nl, sh, hex(sc))] = fmt(w)
    ck('G1 gray (E0) cursor block 47 48 49 4B 4D 4F 50 51 52 53: (scan, E0h), whatever Num Lock and Shift say', not bad, str(list(bad.items())[:4]))
    wr(m, 0x417, 0, 1)
    ck('G2 a keypad key and its gray twin are distinct words: keypad Left = 4B00h, gray Left = 4BE0h', feed(m, tap(0x4B)) == [0x4B00] and feed(m, gtap(0x4B)) == [0x4BE0], '')
    w = feed(m, [0xE0, 0x2A, 0xE0, 0x4B, 0xE0, 0xCB, 0xE0, 0xAA])
    ck('G3 the fake shifts a 101-key keyboard wraps round gray keys (E0 2A ... E0 AA) change nothing: one word, 40:17 and 40:96 shift bits clear', w == [0x4BE0] and S(m) & 3 == 0, f'{fmt(w)} 17={S(m):02X}')
    w = feed(m, [0xE0, 0x1C, 0xE0, 0x9C, 0xE0, 0x35, 0xE0, 0xB5])
    ck('G4 gray Enter = E00Dh, gray / = E02Fh', w == [0xE00D, 0xE02F], fmt(w))
    feed(m, [0xE0, 0x1C, 0xE0, 0x9C, 0xE0, 0x35, 0xE0, 0xB5, 0xE0, 0x4B, 0xE0, 0xCB], clear=False)
    a = go(m, 0x16, ax=0x1000)['ax']; b = go(m, 0x16, ax=0x1000)['ax']; c = go(m, 0x16, ax=0x1000)['ax']
    feed(m, [0xE0, 0x1C, 0xE0, 0x9C, 0xE0, 0x35, 0xE0, 0xB5, 0xE0, 0x4B, 0xE0, 0xCB], clear=False)
    d = go(m, 0x16, ax=0x0000)['ax']; e = go(m, 0x16, ax=0x0000)['ax']; f = go(m, 0x16, ax=0x0000)['ax']
    ck('G5 INT 16h AH=10h returns the gray words (E00D, E02F, 4BE0); AH=00h returns the 83-key view (1C0Dh, 352Fh, 4B00h)', (a, b, c) == (0xE00D, 0xE02F, 0x4BE0) and (d, e, f) == (0x1C0D, 0x352F, 0x4B00), f'10h={a:04X},{b:04X},{c:04X} 00h={d:04X},{e:04X},{f:04X}')
    w = feed(m, hold([CT], gtap(0x1C))) + feed(m, hold([AL], gtap(0x1C))) + feed(m, hold([CT], gtap(0x35))) + feed(m, hold([AL], gtap(0x35)))
    ck('G6 gray Enter / gray / with Ctrl: E00Ah / 9500h; with Alt: A600h / A400h', w == [0xE00A, 0xA600, 0x9500, 0xA400], fmt(w))
    bad = {hex(sc): fmt(w) for sc in GRAY for w in [feed(m, hold([CT], gtap(sc)))] if w != [GRAY_CTRL[sc]]}
    ck('G7 gray cursor block with Ctrl: 77E0 8D00 84E0 73E0 74E0 75E0 9100 76E0 9200 9300 (the codes that existed before the 101-key keyboard keep E0h)', not bad, str(bad))
    bad = {hex(sc): fmt(w) for sc in GRAY for w in [feed(m, hold([AL], gtap(sc)))] if w != [(sc + 0x50) << 8]}
    ck('G8 gray cursor block with Alt: scan + 50h, AL = 0 (9700 9800 9900 9B00 9D00 9F00 A000 A100 A200 A300)', not bad, str(bad))
    m.uc.mem_write(0x496, b'\0'); feed(m, tap(0x1E)); pre = rd(m, 0x496, 1); feed(m, gtap(0x4B)); post = rd(m, 0x496, 1)
    ck('G9 40:96 bit 4 (enhanced keyboard heard) is clear after plain keys and set once a gray key has arrived; the E0 pending bits are clear between keys', pre == 0 and post & 0x10 and post & 3 == 0, f'96: {pre:02X} -> {post:02X}')
    w = feed(m, [0xE0, 0x5B, 0xE0, 0xDB, 0xE0, 0x10, 0xE0, 0x90])
    ck('G10 E0-prefixed codes that mean no key here (Windows keys 5Bh, a multimedia 10h) store nothing (not the letter whose scan code they share)', w == [], fmt(w))
def sec_A(ck, m):
    kreset(m)
    w = feed(m, hold([AL], tap(0x4F) + tap(0x50) + tap(0x51)))
    ck('A1 Alt + keypad 1 2 3 (Num Lock off) then release Alt: one word (scan 00h, ASCII 7Bh "{") and not before', w == [0x007B], fmt(w))
    wr(m, 0x417, 0x20, 1)
    w = feed(m, hold([AL], tap(0x51) + tap(0x50) + tap(0x4F)))
    ck('A2 same with Num Lock on: Alt + 3 2 1 = 321 mod 256 = 65 = "A" (word 0041h); Num Lock does not matter', w == [0x0041], fmt(w))
    w = feed(m, hold([AL], tap(0x52) + tap(0x52)))
    ck('A3 Alt + 0 0 stores nothing (value 0)', w == [] and rd(m, 0x419, 1) == 0, fmt(w))
    wr(m, 0x417, 0, 1)
    w1 = feed(m, [AL] + tap(0x4F) + tap(0x50) + tap(0x51), clear=False)
    ck('A4 nothing is stored while Alt is still held; the accumulator 40:19 holds 123 (7Bh)', w1 == [] and rd(m, 0x419, 1) == 123, f'{fmt(w1)} 19={rd(m, 0x419, 1)}')
    w = feed(m, [AL | 0x80])
    ck('A4b ... and Alt up stores the word and clears 40:19', w == [0x007B] and rd(m, 0x419, 1) == 0, fmt(w))
    w = feed(m, hold([AL], gtap(0x4B) + gtap(0x4F)))
    ck('A5 Alt + gray cursor keys are NOT number entry (9B00h, 9F00h stored at once, 40:19 stays 0)', w == [0x9B00, 0x9F00] and rd(m, 0x419, 1) == 0, fmt(w))
    w = feed(m, hold([AL], tap(0x4A) + tap(0x4E) + tap(0x53)))
    ck('A6 Alt + keypad - + Del: not digits, (scan, 00h) as before', w == [0x4A00, 0x4E00, 0x5300] and rd(m, 0x419, 1) == 0, fmt(w))
    w = feed(m, hold([AL], tap(0x4B) + tap(0x4B)) + tap(0x1E))
    ck('A7 Alt + 4 4 = 44 = ","; then an ordinary key afterwards is unaffected', w == [0x002C, 0x1E61], fmt(w))
    feed(m, [AL] + tap(0x4F) + [0xE0, AL, AL | 0x80], clear=False)
    w1 = words(m, False)
    w2 = feed(m, [0xE0, AL | 0x80])
    ck('A8 left and right Alt both down: releasing one stores nothing, releasing the last stores the character (here Alt+1 = 01h)', w1 == [] and w2 == [0x0001], f'{fmt(w1)} {fmt(w2)}')
def sec_I(ck, m):
    kreset(m)
    w1 = feed(m, [0x52]); a = S(m) & 0x80; h = rd(m, 0x418, 1) & 0x80
    w2 = feed(m, [0x52]); b = S(m) & 0x80
    feed(m, [0xD2]); c = rd(m, 0x418, 1) & 0x80
    feed(m, tap(0x52)); d = S(m) & 0x80
    ck('I1 keypad 0 with Num Lock off is the Ins key: stores 5200h, toggles 40:17.7 and sets 40:18.7 (held); a repeat make stores again but toggles nothing; the break clears the held bit; the next press toggles back',
       w1 == [0x5200] and w2 == [0x5200] and a and h and b and not c and not d, f'a={a:02X} b={b:02X} c={c:02X} d={d:02X} w1={fmt(w1)}')
    kreset(m)
    w = feed(m, gtap(0x52)); a = S(m) & 0x80
    ck('I2 gray Ins: (52h, E0h) and the Insert state toggles', w == [0x52E0] and a, f'{fmt(w)} 17={S(m):02X}')
    kreset(m); wr(m, 0x417, 0x20, 1)
    feed(m, tap(0x52))
    ck('I3 keypad 0 as a digit (Num Lock on) does not touch Insert', S(m) & 0x80 == 0, f'17={S(m):02X}')
def sec_M(ck, m):
    kreset(m)
    feed(m, [0xE0, AL]); a = (S(m) & 8, rd(m, 0x496, 1) & 8, rd(m, 0x418, 1) & 2)
    feed(m, [AL]); b = (S(m) & 8, rd(m, 0x496, 1) & 8, rd(m, 0x418, 1) & 2)
    feed(m, [0xE0, AL | 0x80]); c = (S(m) & 8, rd(m, 0x496, 1) & 8, rd(m, 0x418, 1) & 2)
    feed(m, [AL | 0x80]); d = (S(m) & 8, rd(m, 0x496, 1) & 8, rd(m, 0x418, 1) & 2)
    ck('M1 right Alt (E0 38) sets 40:96.3 and 40:17.3; left Alt sets 40:18.1; releasing the right keeps 40:17.3 while the left is down; both up clears all',
       a == (8, 8, 0) and b == (8, 8, 2) and c == (8, 0, 2) and d == (0, 0, 0), f'{a} {b} {c} {d}')
    kreset(m)
    feed(m, [0xE0, CT]); a = (S(m) & 4, rd(m, 0x496, 1) & 4, rd(m, 0x418, 1) & 1)
    feed(m, [CT]); b = (S(m) & 4, rd(m, 0x496, 1) & 4, rd(m, 0x418, 1) & 1)
    feed(m, [CT | 0x80]); c = (S(m) & 4, rd(m, 0x496, 1) & 4, rd(m, 0x418, 1) & 1)
    feed(m, [0xE0, CT | 0x80]); d = (S(m) & 4, rd(m, 0x496, 1) & 4, rd(m, 0x418, 1) & 1)
    ck('M2 Ctrl the same way (right = 40:96.2, left = 40:18.0), released in the other order', a == (4, 4, 0) and b == (4, 4, 1) and c == (4, 4, 0) and d == (0, 0, 0), f'{a} {b} {c} {d}')
def sec_F(ck, m):
    kreset(m)
    exp = {}
    for i in range(10): exp[0x3B + i] = (0x3B + i, 0x54 + i, 0x5E + i, 0x68 + i)
    exp[0x57] = (0x85, 0x87, 0x89, 0x8B); exp[0x58] = (0x86, 0x88, 0x8A, 0x8C)
    bad = []
    for sc, (p, s, c, a) in exp.items():
        for mods, want in (([], p), ([SH], s), ([CT], c), ([AL], a), ([CT, AL], a), ([SH, CT], c), ([SH, AL], a)):
            w = feed(m, hold(mods, tap(sc)))
            if w != [want << 8]: bad.append((hex(sc), mods, fmt(w), hex(want << 8)))
    ck('F1 F1-F10 and F11/F12 (57h/58h) plain / Shift / Ctrl / Alt = the IBM words (3B00.. 5400.. 5E00.. 6800..; F11/12 8500/8600, 8700/8800, 8900/8A00, 8B00/8C00); AL = 0; Alt beats Ctrl beats Shift',
       len(exp) == 12 and not bad, f'{len(bad)} wrong, first {bad[:3]}')
    wr(m, 0x417, 0x40, 1)
    w = feed(m, tap(0x57) + tap(0x3B))
    ck('F2 Caps Lock does not change function-key words', w == [0x8500, 0x3B00], fmt(w))
def sec_S(ck, m):
    kreset(m)
    feed(m, tap(0x57) + tap(0x1E), clear=False)                      # F11 then 'a'
    a = go(m, 0x16, ax=0x0100)                                       # AH=01h: skips the enhanced-only F11, sees 'a'
    zf = bool(a['fl'] & 0x40)
    ck('S1 INT 16h AH=01h with F11 at the head: the enhanced-only key is dropped and the next key is reported (ZF clear, 1E61h); AH=00h then returns the same key', not zf and a['ax'] == 0x1E61 and go(m, 0x16, ax=0)['ax'] == 0x1E61, f"ax={a['ax']:04X} zf={zf}")
    kreset(m)
    feed(m, tap(0x58) + tap(0x1E), clear=False)
    a = go(m, 0x16, ax=0x1100); b = go(m, 0x16, ax=0x1000); c = go(m, 0x16, ax=0x1000)
    ck('S2 AH=11h/10h see every key: peek 8600h (ZF clear), reads 8600h then 1E61h', not a['fl'] & 0x40 and a['ax'] == 0x8600 and b['ax'] == 0x8600 and c['ax'] == 0x1E61, f"{a['ax']:04X} {b['ax']:04X} {c['ax']:04X}")
    kreset(m)
    a = go(m, 0x16, ax=0x0100); b = go(m, 0x16, ax=0x1100)
    ck('S3 empty buffer: AH=01h and AH=11h return ZF set without hanging', a['fl'] & 0x40 and b['fl'] & 0x40, f"{a['fl']:X} {b['fl']:X}")
    kreset(m)
    feed(m, hold([AL], tap(0x57)) + tap(0x1E), clear=False)           # Alt+F11 (8B00) then 'a'
    a = go(m, 0x16, ax=0x0000)
    ck('S4 AH=00h drops every enhanced-only word (AH >= 85h, here Alt+F11 8B00h) and returns the next: 1E61h', a['ax'] == 0x1E61 and rd(m, 0x41A) == rd(m, 0x41C), f"{a['ax']:04X}")
def sec_B(ck, m):
    prep(m, 0x1B)
    feed(m, tap(0x1E) + tap(0x30), clear=False)                       # two keys waiting
    wr(m, 0x471, 0, 1); m.plog.clear()
    feed(m, [CT, 0x46], clear=False)
    n = rd(m, 0x5110); h, t, fl = rd(m, 0x5112), rd(m, 0x5114), rd(m, 0x5116, 1)
    lg = m.plog
    ck('B1 Ctrl + Scroll Lock (Ctrl-Break): INT 1Bh is called once, with the buffer already flushed (head = tail) and 40:71 bit 7 set',
       n == 1 and h == t and fl & 0x80 and rd(m, 0x471, 1) & 0x80, f'calls={n} head={h:X} tail={t:X} 40:71={fl:02X}')
    i = lg.index((0x80, 0x1B)) if (0x80, 0x1B) in lg else -1
    ck('B2 the end-of-interrupt is given BEFORE INT 1Bh (so a handler that never returns does not freeze the keyboard) and only once for the key', i >= 1 and lg[:i].count((0x20, 0x20)) == 2 and lg.count((0x20, 0x20)) == 2, str(lg))   # Ctrl make = 1 EOI, the Break key = 1 EOI (early)
    w = words(m)
    ck('B3 the buffer then holds exactly the word 0000h (the earlier keys are gone)', w == [0x0000], fmt(w))
    ck('B4 Ctrl-Break is not a Scroll Lock toggle: 40:17.4 clear, no LED command sent', not S(m) & 0x10 and m.sent == [], f'17={S(m):02X} sent={m.sent}')
    feed(m, [CT | 0x80, 0xC6])
    prep(m, 0x1B)
    w = feed(m, [CT, 0xE0, 0x46, 0xE0, 0xC6, CT | 0x80])
    ck('B5 the 101-key Ctrl+Break (E0 46) does the same: INT 1Bh once, 0000h in the buffer', rd(m, 0x5110) == 1 and w == [0x0000], f'calls={rd(m, 0x5110)} {fmt(w)}')
    prep(m, 0x1B)
    feed(m, tap(0x46)); a = S(m) & 0x10
    ck('B6 plain Scroll Lock still toggles (LED exchange EDh 01h) and does not call INT 1Bh', a and rd(m, 0x5110) == 0 and m.sent == [0xED, 0x01], f'17={S(m):02X} sent={m.sent} calls={rd(m, 0x5110)}')
    m2 = boot2('ack'); prep(m2, 0x1B)                    # (a machine that has reached the reset entry is not reusable: a fresh one)
    r = chord_ok(m2, [CT, AL, 0x53])
    ck('B7 Ctrl-Alt-Del is not caught by the Break handling', r and rd(m2, 0x5110) == 0, f'reached={r} INT 1Bh calls={rd(m2, 0x5110)}')
TAG34 = 'D146/D144: fixture invalidated by an intentional contract change (D143 T-08, B2-04 Print Screen service); semantic assertion retained; no acceptance threshold relaxed'
def sec_P(ck, m):
    prep(m, 0x05)
    m.plog.clear()
    w = feed(m, [0xE0, 0x2A, 0xE0, 0x37, 0xE0, 0xB7, 0xE0, 0xAA])
    n = rd(m, 0x5100); fl = rd(m, 0x5102); st = rd(m, 0x5104, 1)
    lg = m.plog; i = lg.index((0x80, 5)) if (0x80, 5) in lg else -1
    ck('P1 Print Screen (E0 2A E0 37): INT 05h is called once; nothing is stored; the fake shifts leave no Shift state',
       n == 1 and w == [] and S(m) & 3 == 0, f'calls={n} words={fmt(w)} 17={S(m):02X}')
    ck('P2 the end-of-interrupt is given before INT 05h and interrupts are ON inside it (the keyboard stays live): IF=1 in the pushed flags, 4 EOIs (E0, 2A, E0 and the 37h key) before the call, 8 in all = one per byte, none doubled',
       n == 1 and fl & 0x200 and i >= 1 and lg[:i].count((0x20, 0x20)) == 4 and lg.count((0x20, 0x20)) == 8, f'flags={fl:04X} log={lg}')
    if '-DM17_NO_PRTSC' in defs:      # the M16 key path (kept as its own case)
        ck('P3 status byte 50:00 is 1 while INT 05h runs and 0 when it returns', st == 1 and rd(m, 0x500, 1) == 0, f'inside={st} after={rd(m, 0x500, 1)}')
    else:                             # M17 B2-04: the handler owns the byte; the key never touches it (the IBM key path: EOI, INT 05h, nothing else)
        ck('P3 [D146/D144: was: 50:00 is 1 while INT 05h runs; now the key leaves it alone] status byte 50:00 is 0 in a stub on INT 05h and 0 when it returns. %s' % TAG34, st == 0 and rd(m, 0x500, 1) == 0, f'inside={st} after={rd(m, 0x500, 1)}')
    prep(m, 0x05); wr(m, 0x500, 1, 1)
    feed(m, [0xE0, 0x2A, 0xE0, 0x37, 0xE0, 0xB7, 0xE0, 0xAA])
    if '-DM17_NO_PRTSC' in defs:
        ck('P4 with a print already in progress (50:00 = 1) a second Print Screen does not call INT 05h again', rd(m, 0x5100) == 0 and rd(m, 0x500, 1) == 1, f'calls={rd(m, 0x5100)} 50:00={rd(m, 0x500, 1)}')
    else:
        ck('P4 [D146/D144: was: no second call] with a print already in progress (50:00 = 1) a second Print Screen still reaches INT 05h (the handler returns at once: test_m17_prtsc G1) and the key leaves 50:00 = 1. %s' % TAG34, rd(m, 0x5100) == 1 and rd(m, 0x500, 1) == 1, f'calls={rd(m, 0x5100)} 50:00={rd(m, 0x500, 1)}')
    prep(m, 0x05)
    feed(m, hold([SH], tap(0x37)))
    ck('P5 83/84-key keyboard: Shift + PrtSc (scan 37h, no E0) calls INT 05h', rd(m, 0x5100) == 1 and words(m) == [], f'calls={rd(m, 0x5100)}')
    feed(m, gtap(0x4B)); words(m); clr_stub_state(m)
    w = feed(m, hold([SH], tap(0x37)))
    ck('P6 once an enhanced keyboard has been heard, Shift + keypad * is "*" (0037h... word 372Ah) and does not print', rd(m, 0x5100) == 0 and w == [0x372A], f'calls={rd(m, 0x5100)} {fmt(w)}')
    prep(m, 0x05)
    w = feed(m, hold([CT], [0xE0, 0x37, 0xE0, 0xB7]))
    ck('P7 Ctrl + Print Screen stores 7200h and does not call INT 05h', w == [0x7200] and rd(m, 0x5100) == 0, f'{fmt(w)} calls={rd(m, 0x5100)}')
    prep(m, 0x05)
    w = feed(m, tap(0x37))
    ck('P8 plain keypad * (no Shift) is still "*": word 372Ah', w == [0x372A] and rd(m, 0x5100) == 0, fmt(w))
def partial(m, sc, n=400):
    m.scan_q.append(sc); go(m, 9, max_insn=n)
def nested(m, sc, n=200000):
    m.scan_q.append(sc)
    m._intr(m.uc, 9, None)
    uc = m.uc
    pc = (R(m, UC_X86_REG_CS) << 4) + R(m, UC_X86_REG_EIP)
    uc.emu_start(pc, 0xF0000 + m.stub, 0, n)
    return (R(m, UC_X86_REG_CS) << 4) + R(m, UC_X86_REG_EIP) == 0xF0000 + m.stub
def sec_W(ck, m):
    for how in ('Ctrl-NumLock', 'the E1 sequence'):
        kreset(m)
        if how == 'Ctrl-NumLock':
            feed(m, [CT])
        else:
            key(m, 0xE1); key(m, 0x1D)
        e0 = m.plog.count((0x20, 0x20)); partial(m, 0x45)
        held = rd(m, 0x418, 1) & 8
        fl = R(m, UC_X86_REG_EFLAGS)
        ck(f'W1 Pause via {how}: 40:18 bit 3 (hold) set, interrupt ended (one more EOI), interrupts ON while waiting, nothing in the buffer, 40:17 Num Lock not toggled',
           held and fl & 0x200 and m.plog.count((0x20, 0x20)) == e0 + 1 and rd(m, 0x41A) == rd(m, 0x41C) and not S(m) & 0x20, f'held={held} flags={fl:X} eoi+{m.plog.count((0x20, 0x20)) - e0} 17={S(m):02X}')
        if how != 'Ctrl-NumLock':                                    # the break half of the Pause sequence arrives meanwhile and must not release it
            ok1 = nested(m, 0xE1, 3000); ok2 = nested(m, 0x9D, 3000); ok3 = nested(m, 0xC5, 3000)
            still = rd(m, 0x418, 1) & 8
            ck('W2 the break half of the Pause sequence (E1 9D C5) does not release the hold', still and not (ok1 or ok2 or ok3), f'held={still}')
        e1 = m.plog.count((0x20, 0x20))
        done = nested(m, 0x1E)
        ck(f'W3 ({how}) the next key releases the hold, is NOT stored, and the waiting handler returns (exactly one EOI for the releasing key, none extra)',
           done and not rd(m, 0x418, 1) & 8 and rd(m, 0x41A) == rd(m, 0x41C) and m.plog.count((0x20, 0x20)) == e1 + 1, f'returned={done} 40:18={rd(m, 0x418, 1):02X} words={fmt(words(m, False))} eoi+{m.plog.count((0x20, 0x20)) - e1}')
    kreset(m)
    key(m, 0x45); drain(m); a = S(m) & 0x20
    ck('W4 Num Lock alone (no Ctrl) is still a lock key, not a Pause: toggles and sends the LED command', a and m.sent == [0xED, 0x02] and not rd(m, 0x418, 1) & 8, f'sent={m.sent}')
def sec_Q(ck, m):
    prep(m, 0x15)
    m.plog.clear()
    key(m, 0x54); n1 = rd(m, 0x5120) // 2; held = rd(m, 0x418, 1) & 4
    key(m, 0x54); key(m, 0x54); n2 = rd(m, 0x5120) // 2
    key(m, 0xD4); n3 = rd(m, 0x5120) // 2; held2 = rd(m, 0x418, 1) & 4
    calls = [rd(m, 0x5122 + 2 * i) for i in range(n3)]
    ck('Q1 SysRq: make calls INT 15h AX=8500h once (typematic repeats do not), sets 40:18.2; break calls AX=8501h and clears it; nothing is stored',
       held and n1 == 1 and n2 == 1 and n3 == 2 and calls == [0x8500, 0x8501] and not held2 and rd(m, 0x41A) == rd(m, 0x41C), f'calls={[hex(c) for c in calls]} held={held},{held2}')
    lg = m.plog; i = lg.index((0x80, 0x15)) if (0x80, 0x15) in lg else -1
    ck('Q2 the end-of-interrupt is given before the INT 15h call (the hook may take long)', i >= 1 and (0x20, 0x20) in lg[:i], str(lg))
def chord_ok(m, seq):
    E = 0xF0000 + syms['entry']
    for sc in seq:
        m.scan_q.append(sc)
        for r_, v in ((UC_X86_REG_AX, 0), (UC_X86_REG_DS, 0x40), (UC_X86_REG_SS, 0x30), (UC_X86_REG_SP, 0x100 - 6)): m.uc.reg_write(r_, v)
        m.uc.mem_write(0x300 + 0x100 - 6, (m.stub).to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little') + (2).to_bytes(2, 'little'))
        seg, off = rd(m, 0x26), rd(m, 0x24)
        m.uc.reg_write(UC_X86_REG_CS, seg); pc = (seg << 4) + off
        for _ in range(1500):
            try: m.uc.emu_start(pc, 0, 0, 1)
            except UcError: break
            pc = (R(m, UC_X86_REG_CS) << 4) + R(m, UC_X86_REG_EIP)
            if pc == E: return True
            if pc == 0xF0000 + m.stub: break
    return False
def sec_C(ck, m):
    for name, seq, pre in (('left Ctrl/Alt + Del', [CT, AL, 0x53], 0), ('+ E0 Del', [CT, AL, 0xE0, 0x53], 0), ('right Ctrl + right Alt + E0 Del', [0xE0, CT, 0xE0, AL, 0xE0, 0x53], 0), ('with Num Lock on (keypad . key)', [CT, AL, 0x53], 0x20)):
        m = boot2('ack'); kreset(m); wr(m, 0x472, 0, 2); wr(m, 0x417, pre, 1)
        r = chord_ok(m, seq)
        ck(f'C1 Ctrl-Alt-Del ({name}) still reaches the reset entry with 40:72 = 1234h', r and rd(m, 0x472) == 0x1234, f'reached={r}')
    m = boot2('ack'); kreset(m); wr(m, 0x472, 0, 2)
    r = chord_ok(m, [CT, 0x53])
    ck('C2 Ctrl + Del without Alt does not reset (Ctrl-Del word 9300h stored)', not r and rd(m, 0x472) == 0, f'reached={r}')
def sec_R(ck, m):
    kreset(m); wr(m, 0x417, 0x6B, 1); wr(m, 0x418, 0x7B, 1); wr(m, 0x496, 0x0C, 1)
    a = go(m, 0x16, ax=0x0200)['ax']; b = go(m, 0x16, ax=0x1200)['ax']
    exp_ah = ((0x7B & 0x73) | 0x0C | ((0x7B & 4) << 5)) & 0xFF
    ck('R1 AH=02h: AL = 40:17; AH=12h: AL = 40:17, AH = left Ctrl/Alt, Caps/Num/Scroll held (40:18 bits 0,1,4,5,6), right Ctrl/Alt (40:96 bits 2,3), SysRq (bit 7)',
       a & 0xFF == 0x6B and b & 0xFF == 0x6B and b >> 8 == exp_ah, f'02h={a:04X} 12h={b:04X} want AH={exp_ah:02X}')
    wr(m, 0x418, 0x04, 1); wr(m, 0x496, 0, 1)
    b = go(m, 0x16, ax=0x1200)['ax']
    ck('R2 AH=12h bit 7 = SysRq pressed (40:18 bit 2)', b >> 8 == 0x80, f'12h={b:04X}')
def sec_T(ck, m):
    kreset(m); wr(m, 0x417, 0x20, 1); wr(m, 0x497, 0x02, 1)
    go(m, 0x16, ax=0x0305, bx=0x010C)
    s0 = list(m.sent); drain(m)
    ck('T1 INT 16h AH=03h AL=05h BH=1 BL=0Ch: keyboard gets F3h then 2Ch (delay 500 ms, 10 cps), the ACKs are consumed by INT 09h (buffer empty), update over, no error, 40:97 keeps the LED mask 02h (Num Lock on) and no LED command follows',
       s0 == [0xF3] and m.sent == [0xF3, 0x2C] and b97(m) == 0x02 and rd(m, 0x41A) == rd(m, 0x41C), f'sent={m.sent} 97={b97(m):02X}')
    kreset(m); wr(m, 0x417, 0x20, 1); wr(m, 0x497, 0x02, 1)
    go(m, 0x16, ax=0x0305, bx=0x0300 | 0x1F); drain(m)
    ck('T2 delay 3 / rate 1Fh = 7Fh; 40:97 keeps the LED mask 02h (Num Lock) and no LED command follows', m.sent == [0xF3, 0x7F] and b97(m) == 0x02, f'sent={m.sent} 97={b97(m):02X}')
    kreset(m)
    go(m, 0x16, ax=0x0305, bx=0xFFFF); drain(m)
    ck('T2b BH=FFh BL=FFh masks to 7Fh', m.sent == [0xF3, 0x7F], f'sent={m.sent}')
    kreset(m)
    go(m, 0x16, ax=0x0300); drain(m)
    ck('T3 AH=03h AL=00h: the default, F3h 2Bh (10.9 cps, 500 ms)', m.sent == [0xF3, 0x2B], f'sent={m.sent}')
    kreset(m); m.mode = 'never'
    go(m, 0x16, ax=0x0305, bx=0x0100)
    mid = b97(m); tick(m, 2); mid2 = b97(m); tick(m, 3)
    ck('T4 a keyboard that never answers: the call returns at once, the exchange is "in progress" for 4 ticks then the error bit (40:97.7) is set and bit 6 clear: bounded, nothing hangs',
       mid & 0x40 and mid2 & 0x40 and b97(m) & 0x80 and not b97(m) & 0x40, f'97: {mid:02X} {mid2:02X} {b97(m):02X} sent={m.sent}')
    kreset(m); m.mode = 'resend:1'
    go(m, 0x16, ax=0x0305, bx=0x010C); drain(m)
    ck('T5 a keyboard that asks for a resend (FEh) once per byte: F3 F3 2C 2C, done, no error', m.sent == [0xF3, 0xF3, 0x2C, 0x2C] and b97(m) == 0, f'sent={m.sent} 97={b97(m):02X}')
    kreset(m)
    key(m, 0x3A)                                                # LED update starts (ED sent)
    go(m, 0x16, ax=0x0305, bx=0x010C)
    q = (list(m.sent), rd(m, PH('KB_PEND'), 1)); drain(m)
    ck('T6 AH=03h while an LED update is running waits for it: ED then (after both ACKs) F3 2C, in that order; LED bits end at the Caps mask', q == ([0xED], 1) and m.sent == [0xED, 0x04, 0xF3, 0x2C] and b97(m) == 0x04, f'at call={q} sent={m.sent} 97={b97(m):02X}')
    kreset(m)
    go(m, 0x16, ax=0x0305, bx=0x010C)
    key(m, 0x3A); drain(m)
    ck('T7 a lock key pressed during the typematic exchange: its LED update follows (F3 2C ED 04), final 40:97 = 04h', m.sent == [0xF3, 0x2C, 0xED, 0x04] and b97(m) == 0x04, f'sent={m.sent} 97={b97(m):02X}')
    kreset(m)
    go(m, 0x16, ax=0x0307, bx=0x0000)
    ck('T8 other AL values (here 07h) do nothing: no command sent', m.sent == [], f'sent={m.sent}')
def sec_X(ck, m):
    kreset(m)
    r = go(m, 0x16, ax=0x0500, cx=0x1E61)
    ck('X1 INT 16h AH=05h CX=1E61h: stored, AL = 0; AH=10h reads it back', r['ax'] & 0xFF == 0 and words(m) == [0x1E61], f"ax={r['ax']:04X}")
    kreset(m)
    for i in range(15): go(m, 0x16, ax=0x0500, cx=0x2000 + i)
    r = go(m, 0x16, ax=0x0500, cx=0xBEEF)
    w = words(m)
    ck('X2 the 16th store into the 15-key ring fails with AL = 1 and stores nothing; the first 15 are intact and in order; no beep (a program asked)', r['ax'] & 0xFF == 1 and w == [0x2000 + i for i in range(15)] and not any(p == 0x61 for p, v in m.plog), f"ax={r['ax']:04X} n={len(w)} plog={m.plog}")
    kreset(m); regs = go(m, 0x16, ax=0x0500, cx=0x1111, bx=0x1234, dx=0x5678, si=0x9ABC, di=0)
    ck('X3 AH=05h preserves BX DX SI', regs['bx'] == 0x1234 and regs['dx'] == 0x5678, f"bx={regs['bx']:04X} dx={regs['dx']:04X}")
def sec_E(ck, m):
    kreset(m)
    for i in range(15): feed(m, tap(0x1E), clear=False)
    n0 = len([1 for p, v in m.plog if p == 0x61]); orig = m.p61                  # (POST leaves port 61h bit 2 set: the beep must give it back exactly as it was)
    feed(m, tap(0x30), clear=False)
    w = words(m, False)
    p61 = [v for p, v in m.plog if p == 0x61]; pit = [(p, v) for p, v in m.plog if p in (0x42, 0x43)]
    ck('E1 buffer full: the 16th key is dropped (15 words, all "a"), and a beep sounds: PIT ch2 mode 3 (B6h) with divisor 053Ch (about 890 Hz), port 61h bits 0-1 on, then back to the value it had',
       len(w) == 15 and all(x == 0x1E61 for x in w) and n0 == 0 and p61 == [orig | 3, orig] and pit == [(0x43, 0xB6), (0x42, 0x3C), (0x42, 0x05)], f'n={len(w)} 61h={p61} pit={pit}')
    m.plog.clear()
    feed(m, tap(0x30))
    ck('E1b ... and every further dropped key beeps again (one beep per key)', len([v for p, v in m.plog if p == 0x61]) == 2, f'61h={[v for p, v in m.plog if p == 0x61]}')
    kreset(m); orig = m.p61
    feed(m, [0xFF]); a = list(m.plog); w = words(m)
    ck('E2 a keyboard overrun / error code (FFh) beeps and stores nothing', w == [] and [v for p, v in a if p == 0x61] == [orig | 3, orig], f'plog={a} {fmt(w)}')
    kreset(m)
    feed(m, [0x00]); a = list(m.plog); w = words(m)
    ck('E3 scan code 00h (error) the same', w == [] and [v for p, v in a if p == 0x61] == [orig | 3, orig], f'plog={a} {fmt(w)}')
    kreset(m)
    w = feed(m, [0xAA, 0xFC, 0xFA, 0xFE, 0xEE, 0x5B, 0x70])
    ck('E4 stray AAh / FCh / FAh / FEh / EEh and codes with no key (5Bh, 70h) store nothing and do not beep', w == [] and not any(p == 0x61 for p, v in m.plog), f'{fmt(w)} plog={m.plog}')
def sec_N(ck, m):
    kreset(m)
    v = rd(m, 0x71 * 4, 2), rd(m, 0x71 * 4 + 2, 2); w = rd(m, 0x0A * 4, 2), rd(m, 0x0A * 4 + 2, 2)
    dflt = rd(m, 0x0A * 4, 2)
    prep(m, 0x0A); m.plog.clear()
    regs = go(m, 0x71, ax=0x1234, bx=0x2345, cx=0x3456, dx=0x4567, si=0x5678, di=0x6789)
    lg = m.plog
    ck('N1 INT 71h (IRQ9): end-of-interrupt to the slave (A0h), then INT 0Ah is called (a driver hooked there runs), the master gets nothing from the BIOS; registers preserved',
       lg == [(0xA0, 0x20), (0x80, 0x0A)] and (regs['ax'], regs['bx'], regs['cx'], regs['dx']) == (0x1234, 0x2345, 0x3456, 0x4567), f'log={lg} regs={ {k: hex(x) for k, x in regs.items()} }')
    kreset(m); m.plog.clear()
    go(m, 0x71, ax=0x1234)
    ck('N2 with nothing hooked on INT 0Ah the default ends the interrupt on the master (20h) once: slave EOI + master EOI, nothing else', m.plog == [(0xA0, 0x20), (0x20, 0x20)], str(m.plog))
    ck('N3 IVT: INT 71h and INT 0Ah point into the BIOS segment F000 and are not the shared dummy IRQ handler', v[1] == 0xF000 and w[1] == 0xF000 and v[0] != syms['dummy_irq'] and w[0] != syms['dummy_irq'], f'71h={v[1]:04X}:{v[0]:04X} 0Ah={w[1]:04X}:{w[0]:04X}')
def sec_H(ck, m):
    # M12 (G12): AH=09h / 10h / 11h / 14h now talk to the drive (they used to succeed with no device behind them): this section gives the machine a modelled ATA disk and its
    # geometry (private block + the INT 41h table), then checks the same contract as before (the results are unchanged for a disk that is there and ready)
    import sys as _sys
    _sys.path.insert(0, 'tests')
    from ata_model import AtaIde, AtaDev
    from priv import P as _P, PRIV_SEG as _PS
    m.ide = AtaIde(AtaDev(8192))
    m.uc.mem_write(PH('HD_PRES'), b'\x01')
    m.uc.mem_write(PH('HD_ST'), b'\x01')
    m.uc.mem_write(PH('G_CYL'), (8).to_bytes(2, 'little') + (16).to_bytes(2, 'little') + (63).to_bytes(2, 'little'))
    m.uc.mem_write(PH('T41'), (8).to_bytes(2, 'little') + bytes([16]) + bytes(11) + bytes([63, 0]))
    m.uc.mem_write(0x41 * 4, _P['T41'].to_bytes(2, 'little') + _PS.to_bytes(2, 'little'))
    out = {}
    for ah in (0x09, 0x05, 0x06, 0x07, 0x0A, 0x0B, 0x0E, 0x0F, 0x10, 0x11, 0x14):
        r = m.int(0x13, ax=ah << 8, dx=0x0080, cx=1, bx=0)
        out[ah] = (r['ax'] >> 8, r['fl'] & 1)
    ck('H1 INT 13h AH=09h on the ATA disk: AH = 0, CF clear (success)', out[0x09] == (0, 0), str(out[0x09]))
    ck('H2 AH=05h / 06h / 07h on a fixed disk: AH = 0Ch (unsupported track or invalid media), CF set', all(out[a] == (0x0C, 1) for a in (5, 6, 7)), str({hex(a): out[a] for a in (5, 6, 7)}))
    ck('H3 the rest of the list is as before: 0Ah/0Bh/0Eh/0Fh still 01h CF set (D2); 10h/11h/14h still success', all(out[a] == (1, 1) for a in (0x0A, 0x0B, 0x0E, 0x0F)) and all(out[a] == (0, 0) for a in (0x10, 0x11, 0x14)), str({hex(a): out[a] for a in out}))
from screen import Screen, CLEAR, LOG
def screen_has(m, text): return Screen.read(m).has(text, LOG)      # characters AND the clear attribute (POST text keeps the attribute under the teletype)
def sec_Z(ck, _m):
    msg = 'Keyboard: no answer'
    res = {}
    for mode in ('never', 'resendall', 'ack'):
        m = boot2(mode, max_insn=14_000_000 if mode == 'never' else 12_000_000)   # D245 item 2 (the owner's AR-63, a timing pin): 'never' was 12,000,000. It needs 11,879,556 instructions on pb686
                                                    # and 11,778,925 on 86box-neat (largest segment; a keyboard that answers needs 4,158,858 / 4,058,227 now that the model sends the BAT byte, D246 item 3;
                                                    # counted 2026-10-29 after d244a6b, scratch f1budget.py. Before D246: 11,875,240 / 11,774,609 and 9,475,181 / 9,374,550 at e19078e)
                                                    # 'resendall' (a keyboard that only says FEh) stays at 12,000,000: it needs 4,467,277 on pb686 and 4,350,349 on 86box-neat (largest segment
                                                    # 4,450,477 / 4,349,846; counted 2026-10-29 with the D246 model, scratch f1budget.py, ar64-item3.txt; written here under D248 item 2)
        res[mode] = (m.reached, screen_has(m, msg), b97(m) & 0x80)
    ck('Z1 no keyboard (it never answers the LED command) or one that only says FEh: POST prints "Keyboard: no answer ..." and still reaches INT 19h (no hang, no halt)', res['never'] == (True, True, 0x80) and res['resendall'] == (True, True, 0x80), str(res))
    ck('Z2 a keyboard that answers: no such line, POST reaches INT 19h', res['ack'] == (True, False, 0), str(res['ack']))
    m = boot2('ack', refresh=False)                 # D243 item 1 (the owner's AR-61): the refresh check's bounded wait and its warning fit this test's limit
    z3 = (m.reached, screen_has(m, 'POST check: refresh failed, carrying on'))
    ck('Z3 refresh toggle never moves (61h bit 4 still): POST prints "POST check: refresh failed, carrying on" and reaches INT 19h within the 12,000,000-instruction limit', z3 == (True, True), str(z3))
def sec_D(ck, m):
    prep(m, 0x05, 0x1B, 0x15)
    hits = []
    m.uc.hook_add(UC_HOOK_MEM_WRITE, lambda uc, access, addr, size, value, ud: hits.append(addr), None, 0x4A1, 0x4FF)
    seq = []
    for mods in ([], [SH], [CT], [AL], [CT, AL]):
        for sc in list(range(0x01, 0x59)):
            if sc in (0x53, 0x45, 0x46, 0x2A, 0x36, 0x1D, 0x38) and mods in ([CT, AL], [CT]): continue
            seq += hold(mods, tap(sc))
    for sc in list(range(0x01, 0x59)): seq += gtap(sc) if sc not in (0x53,) else []
    seq += [0xE0, 0x2A, 0xE0, 0x37, 0xE0, 0xB7, 0xE0, 0xAA, 0x54, 0xD4, 0xFF, 0x00, 0xAA, 0xFA, 0xFE]
    for sc in seq:
        key(m, sc); drain(m)
        wr(m, 0x41A, rd(m, 0x41C))
    go(m, 0x16, ax=0x0305, bx=0x010C); drain(m); go(m, 0x16, ax=0x0500, cx=0x1111)
    ck('D1 a storm of ~1000 key bytes (every scan code with every modifier, gray keys, PrtSc, SysRq, error codes) + AH=03h/05h writes nothing to 40:A1-FF (D18)', len(hits) == 0 and len(seq) > 800, f'{len(hits)} writes, first {[hex(a) for a in hits[:4]]}; {len(seq)} bytes')

def sec_U(ck, _m):
    from screen import Screen, setup_any, setup_attrs
    def screen_row(m, row): return Screen.read(m).row_text(row, setup_any())      # characters AND attribute (Setup's own attributes, from setup.asm)
    res = {}
    for name, seq, pre in (('keypad arrows, Num Lock off', [0x0F, 0x8F, 0x50, 0xD0], 0), ('gray arrows (E0 prefix)', [0x0F, 0x8F, 0xE0, 0x50, 0xE0, 0xD0], 0), ('keypad arrows, Num Lock ON (the key word is a digit with AH = scan)', [0x0F, 0x8F, 0x50, 0xD0], 0x20)):
        m = boot2('ack'); kreset(m); wr(m, 0x417, pre, 1)
        feed(m, seq, clear=False)                      # Tab, Down, through INT 09h into the ring
        m.call('setup_main', max_insn=3_000_000)       # Setup reads them with INT 16h AH=00h
        sel = [r for r in range(4, 8) if m.uc.mem_read(0xB8000 + r * 160 + 9, 1)[0] == setup_attrs()[1]]
        res[name] = ('Boot order' in screen_row(m, 4) and sel == [5], sel)
    ck('U1 Setup (M10 navigation) keeps working with keys that arrive through INT 09h: Tab shows Advanced, Down moves the highlight to row 5, for keypad arrows, gray arrows and keypad arrows with Num Lock on',
       all(v[0] for v in res.values()), str(res))
def sec_Y(ck, m):
    """F1b: Shift+Tab and the Ctrl / Alt words of the non-letter keys of the main block (IBM AT / enhanced-keyboard table, typed here, not read from the BIOS)."""
    def one(mods, sc, extra=()):
        kreset(m)
        w = feed(m, hold(mods, tap(sc)), clear=False)
        a = go(m, 0x16, ax=0x1000) if rd(m, 0x41A) != rd(m, 0x41C) else None      # AH=10h: every word, enhanced-only ones too
        kreset(m)
        return a['ax'] if a else None
    ck('Y1 Shift+Tab is 0F00h (back tab), plain Tab stays 0F09h, Ctrl+Shift+Tab is the Ctrl word 9400h', one([SH], 0x0F) == 0x0F00 and one([], 0x0F) == 0x0F09 and one([CT, SH], 0x0F) == 0x9400, f"{one([SH], 0x0F)} {one([], 0x0F)}")
    CW = {0x03: 0x0300, 0x07: 0x071E, 0x0C: 0x0C1F, 0x0E: 0x0E7F, 0x0F: 0x9400, 0x1A: 0x1A1B, 0x1B: 0x1B1D, 0x1C: 0x1C0A, 0x2B: 0x2B1C}   # Ctrl+2 6 - Backspace Tab [ ] Enter \
    bad = {hex(sc): (hex(one([CT], sc) or 0), hex(w)) for sc, w in CW.items() if one([CT], sc) != w}
    ck('Y2 Ctrl words (IBM table): Ctrl+2 0300h, Ctrl+6 071Eh, Ctrl+- 0C1Fh, Ctrl+Backspace 0E7Fh, Ctrl+Tab 9400h, Ctrl+[ 1A1Bh, Ctrl+] 1B1Dh, Ctrl+Enter 1C0Ah, Ctrl+backslash 2B1Ch', not bad and len(CW) == 9, str(bad))
    bad = {hex(sc): (hex(one([CT, SH], sc) or 0), hex(w)) for sc, w in CW.items() if one([CT, SH], sc) != w}
    ck('Y2b Ctrl wins over Shift for the same nine keys (Ctrl+Shift+2 is 0300h, not "@")', not bad, str(bad))
    CS = {0x01: 0x011B, 0x39: 0x3920, 0x1E: 0x1E01}
    bad = {hex(sc): (hex(one([CT], sc) or 0), hex(w)) for sc, w in CS.items() if one([CT], sc) != w}
    ck('Y2c Ctrl words that already existed are unchanged: Ctrl+Esc 011Bh, Ctrl+Space 3920h, Ctrl+A 1E01h', not bad, str(bad))
    AW = {0x01: 0x0100, 0x0E: 0x0E00, 0x0F: 0xA500, 0x1C: 0x1C00, 0x1A: 0x1A00, 0x1B: 0x1B00, 0x27: 0x2700, 0x28: 0x2800, 0x29: 0x2900, 0x2B: 0x2B00, 0x33: 0x3300, 0x34: 0x3400, 0x35: 0x3500, 0x37: 0x3700, 0x39: 0x3920}
    bad = {hex(sc): (hex(one([AL], sc) or 0), hex(w)) for sc, w in AW.items() if one([AL], sc) != w}
    ck('Y3 Alt words: Alt+Esc 0100h, Backspace 0E00h, Tab A500h, Enter 1C00h, [ ] ; \' ` backslash , . / and keypad * = (scan, 00h) (1A00h 1B00h 2700h 2800h 2900h 2B00h 3300h 3400h 3500h 3700h), Alt+Space 3920h', not bad and len(AW) == 15, str(bad))
    DW = {sc: 0x7800 + (sc - 2) * 0x100 for sc in range(0x02, 0x0E)}                # Alt+1..0, -, = = 7800h-8300h
    bad = {hex(sc): (hex(one([AL], sc) or 0), hex(w)) for sc, w in DW.items() if one([AL], sc) != w}
    ck('Y3b Alt + digit row, - and = are the IBM words 7800h 7900h ... 8100h 8200h 8300h', not bad and DW[0x02] == 0x7800 and DW[0x0D] == 0x8300 and len(DW) == 12, str(bad))
    ok = one([AL], 0x1E) == 0x1E00 and one([AL, SH], 0x0F) == 0xA500 and one([AL, SH], 0x02) == 0x7800
    ck('Y3c Alt+letter stays (scan, 00h) (M9g), Alt wins over Shift (Alt+Shift+Tab A500h, Alt+Shift+1 7800h)', ok, f"{one([AL], 0x1E)} {one([AL, SH], 0x0F)} {one([AL, SH], 0x02)}")
    kreset(m)
    feed(m, hold([AL], tap(0x0F)) + hold([CT], tap(0x0F)) + tap(0x1E), clear=False)
    a = go(m, 0x16, ax=0x0000)
    kreset(m)
    feed(m, hold([AL], tap(0x0F)) + tap(0x1E), clear=False)
    b = go(m, 0x16, ax=0x1100); c = go(m, 0x16, ax=0x1000); d = go(m, 0x16, ax=0x1000)
    ck('Y4 Alt+Tab and Ctrl+Tab are enhanced-only words (AH >= 85h, the F1 rule): AH=00h skips both and returns 1E61h; AH=10h/11h see A500h first', a['ax'] == 0x1E61 and b['ax'] == 0xA500 and c['ax'] == 0xA500 and d['ax'] == 0x1E61, f"{a['ax']:04X} {b['ax']:04X} {c['ax']:04X} {d['ax']:04X}")
    kreset(m)
    ok = [one([], sc) for sc in (0x02, 0x0C, 0x1A, 0x2B, 0x1C, 0x01, 0x0E)] == [0x0231, 0x0C2D, 0x1A5B, 0x2B5C, 0x1C0D, 0x011B, 0x0E08]
    ck('Y5 the same keys without a modifier are unchanged (1, -, [, backslash, Enter, Esc, Backspace)', ok, '')
SECTIONS = [('K', sec_K), ('G', sec_G), ('A', sec_A), ('I', sec_I), ('M', sec_M), ('F', sec_F), ('S', sec_S), ('B', sec_B), ('P', sec_P), ('W', sec_W), ('Q', sec_Q), ('C', sec_C), ('R', sec_R), ('T', sec_T), ('X', sec_X), ('E', sec_E), ('N', sec_N), ('H', sec_H), ('Z', sec_Z), ('D', sec_D), ('U', sec_U), ('Y', sec_Y)]
def run_sections(ck, only=None):
    m = boot2('ack')
    assert m.reached, 'POST did not reach INT 19h'
    for name, fn in SECTIONS:
        if only is not None and name not in only: continue
        fn(ck, m)

if __name__ == '__main__':
    run_sections(check)
    # ---- RED: every switch must break the named checks (and only a check that CAN fail counts)
    # D113 (2026-10-20, docs/M16-D79.md): NO_F1_TYPEMATIC, NO_F1_STORE and NO_F1_IRQ9 were deleted from the source; sections T, X and N keep their checks
    # but have no RED switch now (their last RED results: results/smoke/2026-10-13-444ccfe-run3/2026-10-13-444ccfe/logs/s0__test_f1.log)
    REDS = [('-DNO_F1_KEYPAD', 'K', ['K2', 'K3b']), ('-DNO_F1_GRAY', 'G', ['G1', 'G3', 'G4']), ('-DNO_F1_ALTNUM', 'A', ['A1', 'A2']), ('-DNO_F1_INS', 'I', ['I1']),
            ('-DNO_F1_FKEYS', 'F', ['F1']), ('-DNO_F1_STD16', 'S', ['S1', 'S4']), ('-DNO_F1_BREAK', 'B', ['B1', 'B3']), ('-DBUG_F1_EOI2', 'B', ['B2']), ('-DNO_F1_PRTSC', 'P', ['P1', 'P5']),
            ('-DNO_F1_PAUSE', 'W', ['W1', 'W3']), ('-DNO_F1_SYSRQ', 'Q', ['Q1']), ('-DBUG_NOCHORD', 'C', ['C1']),
            ('-DNO_F1_BEEP', 'E', ['E1', 'E2']), ('-DNO_F1_13H09', 'H', ['H1', 'H2']), ('-DNO_F1_KBDMSG', 'Z', ['Z1']), ('-DM18_NO_RFCHK', 'Z', ['Z3']), ('-DBUG_F1_STDAH', 'U', ['U1']),
            ('-DNO_F1B_SHTAB', 'Y', ['Y1']), ('-DNO_F1B_CTRL', 'Y', ['Y2', 'Y2b']), ('-DNO_F1B_ALT', 'Y', ['Y3', 'Y4']), ('-DNO_F1B_ALTDIG', 'Y', ['Y3b'])]
    img_g, syms_g = img, syms
    for d, sec, names in REDS:
        img, syms = build(defs + (d,), board=board)
        got = {}
        def rec(name, ok, msg='', got=got): got.setdefault(name.split()[0], []).append(bool(ok))
        try:
            run_sections(rec, only=[sec])
        except Exception as e:
            got['EXC'] = [repr(e)]
        finally:
            pass
        failed = [n for n in names if n in got and not all(got[n])]
        check(f'RED {d}: {" ".join(names)} must FAIL', len(failed) == len(names) and 'EXC' not in got, f'failed={failed} exc={got.get("EXC")}')
    img, syms = img_g, syms_g
    print(f"RESULT {tally['PASS']} pass {tally['FAIL']} fail")
    sys.exit(1 if tally['FAIL'] else 0)
