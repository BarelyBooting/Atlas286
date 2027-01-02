# SPDX-License-Identifier: MIT
"""M9e F6 under Unicorn: the AT keyboard LED protocol (EDh + mask, FAh/FEh handling, 40:97 bits, no ACK in the key buffer, bounded when the keyboard is silent).
Usage: python tests/test_m9e.py [-DBUG_...]   (a RED build must FAIL the named checks, docs/M9e.md)   M9E_BOARD=86box-neat for the NEAT image (default pb686).
Logic only: the keyboard here is a MODEL (it answers FAh to EDh and to the mask, can answer FEh or stay silent); not a real keyboard, no LED is seen, no timing."""
import sys, os, subprocess, tempfile, pathlib; sys.path.insert(0, 'tests')
from harness import *
from priv import P, PH
from screen import Screen, LOG
defs = tuple(a for a in sys.argv[1:] if a.startswith('-D'))
board = os.environ.get('M9E_BOARD', 'pb686')
img, syms = build(defs, board=board)
fin = 0xF0000 + syms['int19']
tally = {'PASS': 0, 'FAIL': 0}
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', msg)
def asm(src):
    d = tempfile.mkdtemp()
    p = pathlib.Path(d) / 's.asm'; p.write_text('bits 16\ncpu 286\norg 0x5000\n' + src)
    subprocess.run([NASM, '-f', 'bin', '-o', d + '/s.bin', str(p)], check=True)
    return (pathlib.Path(d) / 's.bin').read_bytes()
def rd(m, a, n=2): return int.from_bytes(m.mem(a, n), 'little')
def wr(m, a, v, n=2): m.uc.mem_write(a, int(v).to_bytes(n, 'little'))
def R(m, r): return m.uc.reg_read(r)

class KM(Machine):
    """8042 + keyboard model. Port 64h bit 0 = OBF only while a byte is queued (so a silent keyboard really is silent). mode: 'ack' (FAh to EDh and to the mask),
    'never' (ignores EDh and its data), 'resend:N' (FEh N times per byte, then FAh), 'resendall' (always FEh)."""
    def __init__(self, *a, mode='ack', **k):
        self.mode, self.sent, self.leds, self.expect, self.rs, self.imr = mode, [], None, False, {}, {0x21: 0xFF, 0xA1: 0xFF}
        self.eoi = 0
        super().__init__(*a, ram_kb=1024, **k)
    def _in(self, uc, port, size, ud):
        if port == 0x64: return (self.kbc_status & ~1) | (1 if self.scan_q else 0)
        if port == 0x61: return self.rfbit()          # D243 item 2 (the owner's AR-61): the refresh toggle inside hw_chk's loop (harness rfbit); elsewhere 0 as before
        if port in self.imr: return self.imr[port]
        if port == 0x71 and (self.cidx & 0x7F) == 0x0C:
            v = self.cmos[0x0C]; self.cmos[0x0C] = 0; return v
        return super()._in(uc, port, size, ud)
    def _out(self, uc, port, size, val, ud):
        val &= 255
        if port == 0x20 and val == 0x20: self.eoi += 1
        if port in self.imr: self.imr[port] = val
        if port == 0x64 and val == 0xAA: self.scan_q.append(0x55)
        if port == 0x64 and val == 0xD0:
            super()._out(uc, port, size, val, ud); self.d0 = False; self.scan_q.append(self.kbc_out if self.kbc_out is not None else 0x55); return
        if port == 0x60 and self.kbd_cmd is None:
            self.sent.append(val)
            if self.mode == 'never': return
            if self.mode == 'resendall': self.scan_q.append(0xFE); return
            if self.mode.startswith('resend:'):
                n = int(self.mode[7:]); k = (len(self.sent), val)
                key = (self.expect, val)
                if self.rs.get(key, 0) < n:
                    self.rs[key] = self.rs.get(key, 0) + 1; self.scan_q.append(0xFE); return
            if self.expect: self.leds = val; self.expect = False; self.scan_q.append(0xFA); return
            if val == 0xED: self.expect = True
            self.scan_q.append(0xFA)
            if val == 0xFF: self.scan_q.append(0xAA)   # D246 item 3 (the owner's AR-64): a reset is answered FAh then the BAT pass byte AAh, as a real keyboard does (the harness Machine does the same)
            return
        super()._out(uc, port, size, val, ud)

def boot_post(mode='ack', cmos=None, hold=True):
    m = KM(img, syms, cmos if cmos is not None else cmos_default(), mode=mode)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    m.add_card(0x3D4)
    cs, ip = m.boot(fin, max_insn=14_000_000, max_resets=6)     # D239 item 3 (a timing pin): was 12,000,000. P3 (keyboard never answers) needs 11,698,910 instructions
    m.reached = (cs, ip) == (0xF000, syms['int19'])           # with the six D238 POST checks off and 12,081,639 with them on (counted 2026-10-28, scratch m9e_budget.py)
    return m

def go(m, n, until=None, ip=None, cs=0xF000, flags=2, max_insn=4_000_000, **regs):
    uc = m.uc
    if ip is None:
        ip = m.stub          # M12: never a fixed F000:8000 (now ROM code); harness.free_stub
    if until is None:
        until = 0xF0000 + ip
    for r, v in (('ax', 0), ('bx', 0), ('cx', 0), ('dx', 0), ('si', 0), ('di', 0), ('bp', 0), ('es', 0), ('ds', 0x40)):
        regs.setdefault(r, v)
    for r, k in (('ax', UC_X86_REG_AX), ('bx', UC_X86_REG_BX), ('cx', UC_X86_REG_CX), ('dx', UC_X86_REG_DX), ('si', UC_X86_REG_SI),
                 ('di', UC_X86_REG_DI), ('bp', UC_X86_REG_BP), ('es', UC_X86_REG_ES), ('ds', UC_X86_REG_DS)):
        uc.reg_write(k, regs[r])
    uc.reg_write(UC_X86_REG_SS, 0x30); uc.reg_write(UC_X86_REG_SP, 0xFA)
    uc.mem_write(0x3FA, ip.to_bytes(2, 'little') + cs.to_bytes(2, 'little') + flags.to_bytes(2, 'little'))
    off, seg = rd(m, n * 4), rd(m, n * 4 + 2)
    uc.reg_write(UC_X86_REG_CS, seg)
    m.reset_req = False
    uc.emu_start((seg << 4) + off, until, 0, max_insn)
    return {k: R(m, v) for k, v in (('ax', UC_X86_REG_AX), ('bx', UC_X86_REG_BX), ('cx', UC_X86_REG_CX), ('dx', UC_X86_REG_DX), ('fl', UC_X86_REG_EFLAGS))}

def key(m, sc):
    m.scan_q.append(sc); go(m, 9)
def drain(m, n=12):                        # the interrupts the keyboard's answers raise
    k = 0
    while m.scan_q and k < n:
        go(m, 9); k += 1
def tick(m, n=1):
    for _ in range(n): go(m, 8)
def buf(m): return rd(m, 0x41A), rd(m, 0x41C)
def b97(m): return rd(m, 0x497, 1)
def b17(m): return rd(m, 0x417, 1)
def led_part(sent):                         # M15 KBR (contract section 5 (2)-(4)): POST now sends FFh (cold) and F4h before led_post; the LED checks below judge the
    return sent[sent.index(0xED):] if 0xED in sent else sent      # exchange from its first EDh, exactly as before (the KBR bytes are tests/test_m15_kbr.py's)

NUM = cmos_default(); NUM[0x3B] |= 1; fix_sums(NUM)

# ====================================================================== P: POST sets the LEDs from 40:17 (NUM LOCK per Setup)
m = boot_post('ack', NUM)
check('P1 POST with NUM LOCK on in Setup: reaches INT 19h; keyboard got EDh then mask 02h (Num); 40:97 = 02h (bit 6 and 7 clear)',
      m.reached and led_part(m.sent) == [0xED, 0x02] and m.leds == 2 and b97(m) == 0x02 and b17(m) & 0x20, f'sent={m.sent} 40:97={b97(m):02X} 40:17={b17(m):02X} at int19={m.reached}')
m = boot_post('ack')
check('P2 NUM LOCK off in Setup: mask 00h is sent (EDh, 00h), 40:97 = 00h', m.reached and led_part(m.sent) == [0xED, 0x00] and b97(m) == 0, f'sent={m.sent} 40:97={b97(m):02X}')
m = boot_post('never', NUM)
check('P3 a keyboard that never answers: POST still reaches INT 19h (no hang), error bit 40:97.7 set, no update in progress (bit 6 clear)',
      m.reached and b97(m) & 0x80 and not b97(m) & 0x40, f'40:97={b97(m):02X} sent={m.sent} at int19={m.reached}')
m = boot_post('resend:1', NUM)
check('P4 a keyboard that asks for a resend once per byte (FEh then FAh): sent EDh,EDh,02h,02h, mask 02h taken, no error', m.reached and led_part(m.sent) == [0xED, 0xED, 2, 2] and m.leds == 2 and b97(m) == 2, f'sent={m.sent} 40:97={b97(m):02X}')
m = boot_post('resendall', NUM)
check('P5 a keyboard that only ever says FEh: POST goes on (3 tries then give up), error bit set', m.reached and b97(m) & 0x80 and len(led_part(m.sent)) == 3, f'sent={m.sent} 40:97={b97(m):02X}')

# ====================================================================== K: lock keys at run time (INT 09h)
m = boot_post('ack')
m.sent.clear()
key(m, 0x3A)                                # Caps make
a_state = (b17(m) & 0x40, b97(m), list(m.sent))
check('K1 Caps make: 40:17.6 toggles at once, an update starts (40:97.6 set), EDh sent, nothing in the key buffer', a_state[0] == 0x40 and a_state[1] & 0x40 and a_state[2] == [0xED] and buf(m)[0] == buf(m)[1], f'17={b17(m):02X} 97={a_state[1]:02X} sent={a_state[2]}')
drain(m)
check('K2 the two ACKs are consumed by INT 09h: mask 04h sent after the first, 40:97 = 04h at the end (bit 6 clear, no error), key buffer still empty (no FAh in it)',
      m.sent == [0xED, 0x04] and m.leds == 4 and b97(m) == 0x04 and buf(m)[0] == buf(m)[1], f'sent={m.sent} 97={b97(m):02X} buf={buf(m)}')
key(m, 0x3A); key(m, 0x3A); drain(m)
check('K3 typematic: two more Caps makes with no break (key held) toggle nothing and send nothing', b17(m) & 0x40 and m.sent == [0xED, 0x04] and b97(m) == 4, f'17={b17(m):02X} sent={m.sent}')
key(m, 0xBA); key(m, 0x3A); drain(m)
check('K4 after the break, the next Caps make toggles it off: mask 00h, 40:97 = 00h', not b17(m) & 0x40 and m.sent[-2:] == [0xED, 0x00] and b97(m) == 0, f'17={b17(m):02X} sent={m.sent} 97={b97(m):02X}')
key(m, 0xBA)
m.sent.clear()
key(m, 0x45); drain(m); key(m, 0xC5)
check('K5 Num Lock (45h): 40:17.5 toggles on, mask 02h; the key is not stored; break clears the held bit', b17(m) & 0x20 and m.sent == [0xED, 0x02] and b97(m) == 2 and buf(m)[0] == buf(m)[1] and not rd(m, 0x418, 1) & 0x20, f'17={b17(m):02X} sent={m.sent}')
m.sent.clear()
key(m, 0x46); drain(m); key(m, 0xC6)
check('K6 Scroll Lock (46h): 40:17.4 toggles on, mask 03h (Scroll+Num), 40:97 = 03h', b17(m) & 0x10 and m.sent == [0xED, 0x03] and b97(m) == 3, f'17={b17(m):02X} sent={m.sent}')
# mid-update toggles
m = boot_post('ack'); m.sent.clear()
key(m, 0x3A); m.scan_q.insert(0, 0x45); go(m, 9)                  # both before the first ACK: one update, the mask read when sent has both
drain(m)
check('K7 a second lock key during the update: the mask is read when it is sent (one update, EDh 06h), final 40:97 = 06h', m.sent == [0xED, 0x06] and b97(m) == 6 and b17(m) & 0x60 == 0x60, f'sent={m.sent} 97={b97(m):02X}')
m = boot_post('ack'); m.sent.clear()
key(m, 0x3A); go(m, 9)                      # first ACK -> mask 04h sent
m.scan_q.insert(0, 0x45); go(m, 9)         # toggled after the mask went out, before its ACK
drain(m)
check('K8 a lock key after the mask was sent: a second update follows (ED 04 ED 06), final 40:97 = 06h, no error', m.sent == [0xED, 0x04, 0xED, 0x06] and b97(m) == 6, f'sent={m.sent} 97={b97(m):02X}')
m = boot_post('ack'); m.sent.clear()
key(m, 0x3A); m.scan_q.insert(0, 0x1E); go(m, 9); drain(m)        # an ordinary key while the update is in progress
tail = rd(m, 0x41C)
check("K9 an ordinary key ('a') during an update is stored normally and the update still completes", rd(m, 0x400 + tail - 2, 1) == ord('A') or rd(m, 0x400 + tail - 2, 1) == ord('a'), f'buf={buf(m)} 97={b97(m):02X}')
check('K9b ... and exactly one key is in the buffer (the ACKs added none)', (buf(m)[1] - buf(m)[0]) == 2 and b97(m) == 4, f'buf={buf(m)}')
# silent / failing keyboard at run time
m = boot_post('ack'); m.mode = 'never'; m.sent.clear()
key(m, 0x3A)
tick(m, 2)
mid = b97(m)
tick(m, 3)
check('K10 a keyboard that never ACKs: no hang; still in progress after 2 ticks, error bit set and bit 6 clear after 5 ticks (bits 0-2 keep the last known LEDs)', mid & 0x40 and not mid & 0x80 and b97(m) & 0x80 and not b97(m) & 0x40 and b97(m) & 7 == 0 and b17(m) & 0x40, f'mid={mid:02X} end={b97(m):02X}')
key(m, 0xBA); m.mode = 'ack'; m.sent.clear(); key(m, 0x3A); drain(m)       # (toggles Caps back off) a later toggle retries and clears the error
check('K11 the next toggle starts a fresh update and a working keyboard clears the error bit', not b97(m) & 0x80 and not b97(m) & 0x40 and m.sent == [0xED, 0x00], f'97={b97(m):02X} sent={m.sent}')
m = boot_post('ack'); m.mode = 'resend:2'; m.sent.clear(); m.rs.clear()
key(m, 0x3A); drain(m)
check('K12 FEh twice per byte then FAh: resent each time (ED ED ED 04 04 04), done, no error, no key stored', m.sent == [0xED] * 3 + [4] * 3 and b97(m) == 4 and buf(m)[0] == buf(m)[1], f'sent={m.sent} 97={b97(m):02X}')
m = boot_post('ack'); m.mode = 'resendall'; m.sent.clear()
key(m, 0x3A); drain(m)
check('K13 FEh forever: gives up after 3 resends, error bit set, bit 6 clear, no loop', b97(m) & 0x80 and not b97(m) & 0x40 and len(m.sent) == 4, f'sent={m.sent} 97={b97(m):02X}')
# stray ACK with no update in progress goes through the old path (hook still sees it, nothing stored). Issue 11, KBD-3 (2026-12-27): 40:97 bit 4 (acknowledge received)
# is set for the program that talked to the keyboard, and nothing else changes; this line asked for 40:97 = 00h before that, which -DM19_NO_KBD3 still gives
m = boot_post('ack'); m.sent.clear()
key(m, 0xFA)
K14 = 0x00 if '-DM19_NO_KBD3' in sys.argv[1:] else 0x10
check(f'K14 a stray FAh with no update in progress sets 40:97 = {K14:02X}h, stores nothing and sends nothing', b97(m) == K14 and buf(m)[0] == buf(m)[1] and m.sent == [], f'97={b97(m):02X}')
# INT 15h 4Fh hook still sees the scan code and can consume it (a consumed Caps does not toggle)
m = boot_post('ack'); m.sent.clear()
code = asm('mov [cs:0x5100], ax\n clc\n retf 2'); m.uc.mem_write(0x5200, code); wr(m, 0x15 * 4, 0x5200); wr(m, 0x15 * 4 + 2, 0)
wr(m, 0x5100, 0); key(m, 0x3A)
check('K15 INT 15h 4Fh hook consuming the key (CF clear): Caps does not toggle, no LED command', rd(m, 0x5100) == 0x4F3A and not b17(m) & 0x40 and m.sent == [], f'hook={rd(m, 0x5100):04X} 17={b17(m):02X}')
code = asm('mov [cs:0x5100], ax\n stc\n retf 2'); m.uc.mem_write(0x5240, code); wr(m, 0x15 * 4, 0x5240)
wr(m, 0x5100, 0); key(m, 0x3A); drain(m)
check('K16 hook passing the key (CF set): the hook saw 4F3Ah and Caps toggled with its LED update', rd(m, 0x5100) == 0x4F3A and b17(m) & 0x40 and m.sent == [0xED, 4], f'hook={rd(m, 0x5100):04X} sent={m.sent}')
# Ctrl-Alt-Del still resets, typing still works
m = boot_post('ack')
def chord(m, seq):                         # single-step: Unicorn's 'until' misses a far-jump target (as test_m6)
    E = 0xF0000 + syms['entry']
    for sc in seq:
        m.scan_q.append(sc)
        for r, v in ((UC_X86_REG_AX, 0), (UC_X86_REG_DS, 0x40), (UC_X86_REG_SS, 0x30), (UC_X86_REG_SP, 0x100 - 6)): m.uc.reg_write(r, v)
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
r = chord(m, [0x1D, 0x38, 0x53])
check('K17 Ctrl-Alt-Del still reaches the reset entry with 40:72 = 1234h (warm reset path), and no LED command was sent for it', r and rd(m, 0x472) == 0x1234 and led_part(m.sent) == [0xED, 0x00], f'reached={r} 40:72={rd(m, 0x472):04X} sent={m.sent}')
m = boot_post('ack')
key(m, 0x1E); key(m, 0x30)
check('K18 typing still works with the LED code in place: "ab" in the buffer', rd(m, 0x41E, 1) == ord('a') and rd(m, 0x420, 1) == ord('b'), f'buf={buf(m)}')

# ====================================================================== W: the option-ROM watchdog (F7): limit 30 s, records what it killed, a hung ROM is still skipped
import re as _re
sys.path.insert(0, 'tools/m9e')
import atirun, atiemu
src_post = open('src/core/post.asm', encoding='utf-8').read() + open('src/core/ivt.asm', encoding='utf-8').read()   # M12: wd_int08 and WD_TICKS moved to ivt.asm
WD = int(next((d.split('=')[1] for d in defs if d.startswith('-DWD_TICKS=')), _re.search(r'%define WD_TICKS (\d+)', src_post).group(1)))
check('W0 the watchdog limit is at least 30 s of ticks (546); under test it is %d' % WD, WD >= 546, f'WD_TICKS={WD} = {WD * 54.925 / 1000:.1f} s')
def hung_rom():
    code = asm('db 0x55, 0xAA, 8' + chr(10) + ' jmp short st' + chr(10) + ' st: sti' + chr(10) + ' h: jmp h' + chr(10)).ljust(4096, bytes(1))
    b = bytearray(code); b[4095] = 0; b[4095] = (-sum(b)) & 255
    return bytes(b)
Tfast = dict(cpu_mhz=12.0, rom_us=0.0, io_us=0.0, vram_us=0.0, clocks=6, rom_clocks=3000, max_s=120)     # 250 us per instruction: a 30 s limit is 120 000 instructions
mh, ph, sth, symh, ath = atirun.run(defs=defs, timing=Tfast, rom=hung_rom())
scr = Screen.read(mh)
# M18 IS-04 (D176, AR-11), 2026-10-26: the limit is 60 s (1093 ticks); the M17 window (25 to 60 s, "not before ~30 s") stays for the M17 bytes
# (-DM18_NO_IS04 or -DM14_NO_G5). Superseded W1 (M9e-M17): "not before ~30 s", 25e6 < t < 60e6 for every build.
W1LO, W1HI = (25e6, 60e6) if ('-DM18_NO_IS04' in defs or '-DM14_NO_G5' in defs) else (55e6, 90e6)
check('W1 a ROM that hangs with interrupts on is given up after the limit (not before ~%d s, not never): POST reaches INT 19h, OPT_WD = 1, OPT_SEG = C000h' % (30 if W1LO < 30e6 else 60),
      ath == (0xF000, symh['int19']) and mh.mem(atirun.PHYS('OPT_WD'), 1)[0] == 1 and int.from_bytes(mh.mem(atirun.PHYS('OPT_SEG'), 2), 'little') == 0xC000 and W1LO < sth['t'] < W1HI,
      f'at {ath[0]:04X}:{ath[1]:04X} OPT_WD={mh.mem(atirun.PHYS("OPT_WD"), 1)[0]} OPT_SEG={int.from_bytes(mh.mem(atirun.PHYS("OPT_SEG"), 2), "little"):04X} virtual time {sth["t"] / 1e6:.1f} s ticks={sth.get("wd_ticks")}')
check('W2 POST says so on the screen: "Add-in card ROM at C000h did not finish in time (POST watchdog): stopped" (M15 UXP2 UX-P-04; the check reads the prefix only)', scr.has(b'Add-in card ROM at C000h did not finish in time', LOG), scr.bytes_noattr('failure-detail text only, not an assertion')[:400].decode('latin1').replace(chr(0), ' ').strip()[:120])
check('W3 the scan state store no longer lands in option-ROM space (the segment under test is kept in the private block since M15 OROMCLN, 0:05F2 before): the ROM image bytes are untouched',
      bytes(mh.mem(0xC0000, 4096)) == hung_rom(), 'ROM image unchanged after POST' if bytes(mh.mem(0xC0000, 4096)) == hung_rom() else 'ROM bytes changed')
print(f"RESULT {tally['PASS']} pass {tally['FAIL']} fail")
sys.exit(1 if tally['FAIL'] else 0)
