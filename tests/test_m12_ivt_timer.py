# SPDX-License-Identifier: MIT
"""M12-IVT, D55 item 3, under Unicorn (U): the option-ROM environment keeps AT timer semantics while the POST watchdog runs.
Usage: python tests/test_m12_ivt_timer.py      (builds both boards, then one RED build per guard on pb686; `PASS RED ...` = the broken build failed the guard)

Model: tools/m9e/atirun.timed_boot, a virtual clock in which every instruction costs time and IRQ0 arrives every 54.925 ms of virtual time, delivered through the
IVT only when IF=1 (an 8259 keeps one latched). Tfast = 250 us per instruction, so the 60 s watchdog (M18 IS-04, D176; 30 s until M17) is about 240 000 instructions. The option ROMs are test models at C000.
Checks: T1 a ROM that hooks INT 1Ch, enables interrupts and waits on 40:6C for N ticks returns NORMALLY (OPT_WD = 0, before the watchdog limit) with 40:6C advanced
by at least N and its INT 1Ch hook called at least N times; T2 a ROM that sets the count to just below midnight (1800AEh) and waits for the 40:70 rollover flag returns
normally with 40:70 = 1 and the count restarted from 0; T3 a ROM that never returns is still given up by the watchdog (OPT_WD = 1, OPT_SEG = C000h), POST reaches INT 19h.
REDs: BUG_WD_FROZEN (the pre-M12 watchdog tick, EOI only: T1 T2), BUG_WD_NO1C (count advances, no INT 1Ch: T1), BUG_WD_OFF (no watchdog: T3)."""
import sys, pathlib, tempfile, subprocess
sys.path.insert(0, 'tests'); sys.path.insert(0, 'tools/m9e')
from harness import *
from priv import PH
import atiemu, atirun

ROOT = pathlib.Path(__file__).resolve().parent.parent
fails = 0
def check(name, ok, msg=''):
    global fails
    fails += not ok
    print('PASS' if ok else 'FAIL', name, '|', msg)

def asm(src):
    d = tempfile.mkdtemp()
    p = pathlib.Path(d) / 's.asm'; p.write_text('bits 16\ncpu 286\norg 0\n' + src)
    subprocess.run([NASM, '-f', 'bin', '-o', d + '/s.bin', str(p)], check=True)
    return (pathlib.Path(d) / 's.bin').read_bytes()

def rom(body):
    b = bytearray(asm('db 0x55, 0xAA, 8\n' + body).ljust(4096, b'\0'))
    b[4095] = 0; b[4095] = (-sum(b)) & 255
    return bytes(b)

N = 20                                   # ticks the waiting ROM waits for (about 1.1 s of virtual time; the watchdog limit is 546)
CNT = 0x4F0                              # the waiting ROM's INT 1Ch counter: 40:F0, the intra-application area (NOT conventional RAM above 0:1000: B1's RAM test expects that
                                         # still zero after the scan and halts on a ROM's scratch there; docs/M12-ivt.md section 10 finding)
WAIT = rom(f'''
        push ds
        xor ax, ax
        mov ds, ax
        mov word [{CNT}], 0
        mov word [0x1C * 4], h1c        ; hook INT 1Ch (the user timer tick)
        mov [0x1C * 4 + 2], cs
        mov ax, 0x40
        mov ds, ax
        sti
        mov bx, [0x6C]
        add bx, {N}
.w:     mov ax, [0x6C]
        sub ax, bx
        js .w                           ; a ROM that times something out on the BDA tick count, as disk and network ROMs do
        pop ds
        retf
h1c:    push ds
        push ax
        xor ax, ax
        mov ds, ax
        inc word [{CNT}]
        pop ax
        pop ds
        iret
''')
MIDNIGHT = rom('''
        push ds
        mov ax, 0x40
        mov ds, ax
        cli
        mov word [0x6E], 0x18
        mov word [0x6C], 0xAE           ; two ticks before 24 hours (1800B0h)
        mov byte [0x70], 0
        sti
.w:     cmp byte [0x70], 0
        je .w
        pop ds
        retf
''')
HUNG = rom('''
        sti
.h:     jmp .h
''')
Tfast = dict(cpu_mhz=12.0, rom_us=0.0, io_us=0.0, vram_us=0.0, clocks=6, rom_clocks=3000, max_s=120)

def run(img, syms, r):
    ports = atiemu.NullPorts()
    m = atiemu.make_machine(Machine, img, syms, cmos_default(), ports, r)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    st = {}
    snap = {}
    bk = 0xF0000 + syms['entry.back']
    def at_back(uc, a, sz, ud):
        if 'back' not in snap:
            snap['back'] = dict(t=st.get('t', 0), ticks=int.from_bytes(uc.mem_read(0x46C, 4), 'little'), r70=uc.mem_read(0x470, 1)[0], cnt=int.from_bytes(uc.mem_read(CNT, 2), 'little'))
    m.uc.hook_add(UC_HOOK_CODE, at_back, None, bk, bk)
    sc = 0xF0000 + syms['scan_begin']
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, a, sz, ud: snap.setdefault('scan', int.from_bytes(uc.mem_read(0x46C, 4), 'little')), None, sc, sc)
    m.add_card(0x3D4)
    at = atirun.timed_boot(m, ports, st, syms, 0xF0000 + syms['int19'], Tfast)
    return m, st, snap, at

def timer_checks(img, syms, tag, which=('T1', 'T2', 'T3')):
    res = {}
    if 'T1' in which:
        m, st, sn, at = run(img, syms, WAIT)
        b = sn.get('back', {}); wd = m.mem(PH('OPT_WD'), 1)[0]
        adv = (b.get('ticks', 0) - sn.get('scan', 0)) & 0xFFFFFFFF if b else None
        ok = at == (0xF000, syms['int19']) and b and wd == 0 and adv is not None and adv >= N and b['cnt'] >= N and b['t'] < 25e6
        check(f'T1 [{tag}] a ROM that hooks INT 1Ch and waits on 40:6C for {N} ticks returns NORMALLY: no watchdog abort (OPT_WD = 0), 40:6C advanced >= {N} during its init, its INT 1Ch hook ran >= {N} times, returned at < 25 s',
              ok, f'reached={at == (0xF000, syms["int19"])} OPT_WD={wd} ticks advanced={adv} INT1Ch calls={b.get("cnt")} returned at {b.get("t", 0) / 1e6:.2f} s virtual')
        res['T1'] = ok
    if 'T2' in which:
        m, st, sn, at = run(img, syms, MIDNIGHT)
        b = sn.get('back', {}); wd = m.mem(PH('OPT_WD'), 1)[0]
        ok = at == (0xF000, syms['int19']) and b and wd == 0 and b['r70'] == 1 and b['ticks'] < 10
        check(f'T2 [{tag}] a ROM that sets 40:6C/6E to 1800AEh and waits for the midnight flag returns normally: 40:70 = 1 and the count restarted from 0 (rollover at 1800B0h, as INT 08h does)',
              ok, f'OPT_WD={wd} 40:70={b.get("r70")} count at return={b.get("ticks")}')
        res['T2'] = ok
    if 'T3' in which:
        m, st, sn, at = run(img, syms, HUNG)
        wd = m.mem(PH('OPT_WD'), 1)[0]; sg = int.from_bytes(m.mem(PH('OPT_SEG'), 2), 'little')
        # M18 IS-04 (D176, AR-11), 2026-10-26: the watchdog is 60 s (1093 ticks). Superseded T3 (M12-M17): "after about 30 s", 25e6 < t < 60e6.
        ok = at == (0xF000, syms['int19']) and wd == 1 and sg == 0xC000 and 55e6 < st['t'] < 90e6
        check(f'T3 [{tag}] a ROM that never returns is still given up by the watchdog after about 60 s (M18 IS-04): POST reaches INT 19h, OPT_WD = 1, OPT_SEG = C000h',
              ok, f'reached={at == (0xF000, syms["int19"])} OPT_WD={wd} OPT_SEG={sg:04X} virtual {st["t"] / 1e6:.1f} s')
        res['T3'] = ok
    return res

for board in ('pb686', '86box-neat'):
    img, syms = build((), board=board)
    timer_checks(img, syms, board)
# ---- INFO (not a gate, a finding for the owner; docs/M12-ivt.md section 10): an option ROM that reserves 1 KB at the top of base memory during init, as fixed-disk ROMs do
RESERVE = rom('''
        push ds
        mov ax, 0x40
        mov ds, ax
        dec word [0x13]
        mov ax, [0x13]
        mov cl, 6
        shl ax, cl
        mov ds, ax
        mov word [0], 0x1234
        pop ds
        retf
''')
img, syms = build((), board='pb686')
m, st, sn, at = run(img, syms, RESERVE)
print('INFO F1 [pb686] an option ROM that lowers 40:13 by 1 KB and keeps a variable there during init: POST reaches INT 19h = %s, last POST code %02X, 40:13 = %d (F7h = RAM-SM halt: POST requires 40:13 = 639 after the scan)'
      % (at == (0xF000, syms['int19']), m.last_post, int.from_bytes(m.mem(0x413, 2), 'little')), '|', 'finding, not judged')
good = fails
missed = []
for d, which in (('-DBUG_WD_FROZEN', ('T1', 'T2')), ('-DBUG_WD_NO1C', ('T1',)), ('-DBUG_WD_OFF', ('T3',))):
    img, syms = build((d,), board='pb686')
    r = timer_checks(img, syms, 'RED', which)
    caught = all(not v for v in r.values())
    print('PASS RED' if caught else 'FAIL RED', d, ('caught ' if caught else 'NOT CAUGHT ') + ','.join(which))
    if not caught: missed.append(d)
print(f'RESULT good builds {good} FAIL; REDs missed: {missed or "none"}')
sys.exit(1 if good or missed else 0)
