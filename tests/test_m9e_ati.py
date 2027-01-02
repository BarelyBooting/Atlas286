# SPDX-License-Identifier: MIT
"""M9e F7 under Unicorn: our POST + the REAL ATI VGA Wonder-16 V5-1.00 option ROM (a test payload, executed only: tools/payloads.py loads it by sha256 from <payload folder>, D197; never copied here, D2) with a minimal port model
of ours (tools/m9e/atiemu.py) and a virtual clock (tools/m9e/atirun.py timed_boot). If the payload is missing, or its file does not hash to atiemu.ROM_SHA, every ATI check is reported COULD-NOT-RUN (a refusal, not a pass).
Usage: python tests/test_m9e_ati.py [-DBUG_...]   (the RED is -DWD_TICKS=40: the M9d2 watchdog; A3/A4 must FAIL)
What it shows (docs/M9e.md): the ROM's init needs seconds on a 12 MHz 286 (it executes ~1.7 M instructions out of an ISA ROM and tests 512 KB of video RAM), POST's 2.2 s option-ROM
watchdog killed it before init step j (40:8A), so INT 10h 1A00h answered BL=00 exactly as on the iron; with the watchdog at 30 s the init finishes, 40:8A = 0Bh and 1A00h gives BL=08h.
The clock is a MODEL (CPU 12 MHz, 6 clocks per instruction, 0.75 us per byte fetched from the ROM, 0.5 us per video-RAM access): the margin is in docs/M9e.md (sweep)."""
import sys, os, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests')); sys.path.insert(0, str(ROOT / 'tools' / 'm9e'))
from harness import *
import atiemu, atirun
defs = tuple(a for a in sys.argv[1:] if a.startswith('-D'))
tally = {'PASS': 0, 'FAIL': 0, 'COULD-NOT-RUN': 0}
def check(name, ok, msg=''):
    k = 'PASS' if ok else 'FAIL'
    tally[k] += 1
    print(k, name, '|', msg)
try:
    atiemu.load_rom()
except atiemu.payloads.Refused as e:
    print('COULD-NOT-RUN all ATI checks: payload refused:', e)
    print('RESULT 0 pass 0 fail (could-not-run)')
    sys.exit(2)
T = dict(cpu_mhz=12.0, rom_us=0.75, io_us=1.0, vram_us=0.5, clocks=6)

def dcc(m):
    r = m.int(0x10, ax=0x1A00, bx=0, max_insn=20_000_000)
    return r['ax'] & 0xFFFF, r['bx'] & 0xFFFF

# A1: no watchdog at all (logic of the ROM alone)
m, ports, st, syms, at = atirun.run(defs=('-DWD_TICKS=60000',))
ax, bx = dcc(m)
check('A1 full init (watchdog out of the way): 40:8A = 0Bh (VGA colour), 40:A8 = C000:2AA4, 1A00h -> AL=1Ah BL=08h BH=00h',
      m.mem(0x48A, 1)[0] == 0x0B and m.mem(0x4A8, 4) == bytes([0xA4, 0x2A, 0x00, 0xC0]) and ax & 255 == 0x1A and bx == 0x0008, f'8A={m.mem(0x48A,1)[0]:02X} A8={m.mem(0x4A8,4).hex()} 1A00 AX={ax:04X} BX={bx:04X}; init = {st["insn"]} ROM instructions, {st["rombytes"]} ROM bytes fetched')
check('A1b the same run: 40:84/87/89 = 18 60 11 (what ATLTEST T13 printed on the iron) and 40:10 video bits still 00 until a mode is set', m.mem(0x484, 1)[0] == 0x18 and m.mem(0x487, 1)[0] == 0x60 and m.mem(0x489, 1)[0] == 0x11 and not m.mem(0x410, 1)[0] & 0x30, f'84/87/89={m.mem(0x484,1)[0]:02X} {m.mem(0x487,1)[0]:02X} {m.mem(0x489,1)[0]:02X} 40:10={m.mem(0x410,2).hex()}')
v0 = m.mem(0x410, 1)[0] & 0x30
m.int(0x10, ax=0x0003)
v1 = m.mem(0x410, 1)[0] & 0x30
check('A5 INT 11h video bits: the ROM\'s own mode set writes 40:10 bits 5-4 (00b after POST -> 10b = 80x25 colour after INT 10h AX=0003): this is the 00 -> 10 change seen on the iron', v0 == 0 and v1 == 0x20, f'before={v0:02X} after={v1:02X}')

# A2: the M9d2 watchdog (40 ticks) on a slow clock: reproduces the iron (8A = 0, BL = 0).  Built with -DM18_NO_IS04 (D229 premerge finding,
# 2026-10-27): M18 IS-04 puts the interrupt table back when the watchdog abandons a ROM, so on the current build the abandoned ATI no longer answers
# INT 10h at all (A2b below); the M9d2 iron behaviour is IS-04 switched off.
m2, ports2, st2, syms2, at2 = atirun.run(defs=('-DWD_TICKS=40', '-DM18_NO_IS04'), timing=T)
ax2, bx2 = dcc(m2)
check('A2 M9d2 behaviour (watchdog 40 ticks = 2.2 s, slow-ROM clock): the init is aborted before step j; 40:8A = 00h, 40:A8 valid, 40:84/87/89 = 18 60 11, 1A00h -> AL=1Ah BL=00h BH=00h = the iron T13 line',
      st2['j'] is None and m2.mem(0x48A, 1)[0] == 0 and m2.mem(0x4A8, 4) == bytes([0xA4, 0x2A, 0x00, 0xC0]) and ax2 & 255 == 0x1A and bx2 == 0 and m2.mem(0x487, 1)[0] == 0x60 and m2.mem(0x489, 1)[0] == 0x11,
      f'step j reached={st2["j"] is not None} watchdog ticks={st2.get("wd_ticks")} 8A={m2.mem(0x48A,1)[0]:02X} 1A00 AX={ax2:04X} BX={bx2:04X} 84/87/89={m2.mem(0x484,1)[0]:02X} {m2.mem(0x487,1)[0]:02X} {m2.mem(0x489,1)[0]:02X}')
# A2b: the same abort on the build under test (IS-04 on): the ROM is abandoned before step j and the interrupt table is the one from before its call, so
# INT 10h is Atlas's own again (segment F000h), not the half-initialised ROM's (C000h)
m2b, ports2b, st2b, syms2b, at2b = atirun.run(defs=('-DWD_TICKS=40',) + defs, timing=T)
iv10 = m2b.mem(0x40, 4)
check('A2b IS-04 (D176): the same 40-tick abort on the build under test puts the interrupt table back: INT 10h points into F000h again, not at the abandoned ROM',
      st2b['j'] is None and iv10[2:4] == bytes([0x00, 0xF0]), f'step j reached={st2b["j"] is not None} INT 10h={iv10[3]:02X}{iv10[2]:02X}:{iv10[1]:02X}{iv10[0]:02X}')

# A3: the build under test (default watchdog) on the same slow clock
m3, ports3, st3, syms3, at3 = atirun.run(defs=defs, timing=T)
ax3, bx3 = dcc(m3)
check('A3 THE FIX: build under test, same slow clock: the init finishes (step j reached), 40:8A = 0Bh, 1A00h -> AL=1Ah BL=08h, the POST watchdog recorded nothing',
      st3['j'] is not None and m3.mem(0x48A, 1)[0] == 0x0B and ax3 & 255 == 0x1A and bx3 == 0x0008 and m3.mem(atirun.PHYS('OPT_WD'), 1)[0] == 0,
      f'step j at {st3.get("tj", 0) / 1e6:.2f} s virtual, ROM returned at {st3.get("tback", 0) / 1e6:.2f} s; watchdog ticks counted {st3.get("wd_ticks")}; 8A={m3.mem(0x48A,1)[0]:02X} 1A00 BX={bx3:04X} OPT_WD={m3.mem(atirun.PHYS("OPT_WD"),1)[0]}')
check('A4 and POST finished normally (reached INT 19h) and the video BIOS still answers INT 10h mode sets after that', at3 == (0xF000, syms3['int19']), f'at {at3[0]:04X}:{at3[1]:04X}')
tm = m3.int(0x10, ax=0x0003)
check('A4b INT 10h AX=0003 after the full init: video bits 10b, 40:8A unchanged', m3.mem(0x410, 1)[0] & 0x30 == 0x20 and m3.mem(0x48A, 1)[0] == 0x0B, f'40:10={m3.mem(0x410,2).hex()} 8A={m3.mem(0x48A,1)[0]:02X}')

# A6: what the system BIOS hands the ROM does not matter for 40:8A (inputs the ROM could read before it writes them): equipment bits, reset flag, CRTC base, 40:87/88, CMOS
def variant(label, pre, cmos=None):
    img, syms = build(('-DWD_TICKS=60000',), board='pb686')
    rom = atiemu.load_rom()
    pp = atiemu.AtiPorts()
    mv = atiemu.make_machine(Machine, img, syms, cmos if cmos is not None else cmos_default(), pp, rom)
    if 'mon_window' in syms: mv.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    mv.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    mv.add_card(0x3D4)
    def hook(uc, a, s, u): pre(mv)
    mv.uc.hook_add(UC_HOOK_CODE, hook, None, 0xC0003, 0xC0003)
    mv.boot(0xF0000 + syms['int19'], max_insn=400_000_000, max_resets=6)
    return mv.mem(0x48A, 1)[0], dcc(mv)[1]
def wr(m, a, b): m.uc.mem_write(a, bytes(b))
rows = []
for label, pre in (('40:10 video bits 00', lambda m: wr(m, 0x410, [m.mem(0x410, 1)[0] & 0xCF])),
                   ('40:10 video bits 01', lambda m: wr(m, 0x410, [(m.mem(0x410, 1)[0] & 0xCF) | 0x10])),
                   ('40:10 video bits 10', lambda m: wr(m, 0x410, [(m.mem(0x410, 1)[0] & 0xCF) | 0x20])),
                   ('40:10 video bits 11', lambda m: wr(m, 0x410, [m.mem(0x410, 1)[0] | 0x30])),
                   ('40:72 = 1234h (warm path in the ROM)', lambda m: wr(m, 0x472, [0x34, 0x12])),
                   ('40:63 = 03B4h', lambda m: wr(m, 0x463, [0xB4, 0x03])),
                   ('40:87/88 preset FFh', lambda m: wr(m, 0x487, [0xFF, 0xFF])),
                   ('40:84..89 preset 18 00 00 FF FF FF', lambda m: wr(m, 0x484, [0x18, 0, 0, 0xFF, 0xFF, 0xFF]))):
    r = variant(label, pre)
    rows.append((label, r))
check('A6 40:8A = 0Bh and 1A00h BL = 08h whatever the system BIOS left in 40:10 / 40:72 / 40:63 / 40:84-89 before the ROM was called (8 variants)', all(r == (0x0B, 8) for _, r in rows), '; '.join(f'{l}: 8A={r[0]:02X} BL={r[1] & 255:02X}' for l, r in rows))

print(f"RESULT {tally['PASS']} pass {tally['FAIL']} fail")
sys.exit(1 if tally['FAIL'] else 0)
