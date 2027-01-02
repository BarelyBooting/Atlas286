# SPDX-License-Identifier: MIT
"""M18 IS-04 (D176, the owner's AR-11): the option-ROM watchdog. Unicorn, both boards, the harness Machine. The timer is driven by the test ROMs themselves: each
tick is one INT 08h the ROM issues (as tests/test_m15_oromcln.py TICK does), so it reaches the scan's INT 08h (the watchdog, or a ROM's chain to it) as an
IRQ0 would, with the fewest instructions per tick; one INT 08h = one 54.925 ms tick. The test ROMs are assembled here and planted at C800 (phase 2), a
512-byte RETF ROM at C000 (phase 1). Nothing here ran on iron or 86Box.

  O1  a ROM at C800 hooks INT 13h and 19h, then ticks forever: the watchdog abandons it (OPT_WD = 1, OPT_SEG = C800), the IVT when POST resumes equals the
      IVT at the ROM's entry, all 256 vectors (the ROM's hooks were in place at the abort), and POST reaches INT 19h with INT 13h / 19h Atlas's.
      RED: -DM18_NO_IS04 (M17: the hooks stay, pointing into the abandoned ROM).
  O2  the same ROM is abandoned only after 60 s or more of ticks: 40:6C advanced 1092 to 1149 ticks between its entry and the resume (the tick that trips
      the watchdog does not advance it).  RED: -DM18_NO_IS04 (M17: 545, about 30 s).
  O3  a ROM that waits 600 ticks (33 s, just past the old 30 s limit) on 40:6C and then returns is NOT abandoned (OPT_WD = 0), POST reaches INT 19h.
      RED: -DM18_NO_IS04 (M17 aborts it at 546).
  O4  control: a ROM that hooks INT 13h and 19h and returns at once keeps its hooks (the snapshot is put back only on an abort). Both builds. Never driven red.
  O5  D59: a video ROM at C000 hooks INT 08h (chaining), the never-returning ROM at C800 hooks it too (chaining) and INT 13h: after the abort INT 08h is
      the video ROM's again at INT 19h, not the abandoned ROM's.  RED: -DM18_NO_IS04 (INT 08h stays C800's).
  O6  the snapshot area 0:1000-13FF is all zero when the B1 RAM test starts (after phase 1) and at INT 19h (after phase 2). Holds at HEAD (no snapshot there);
      RED: the build with BUG_IS04_NOCLEAR defined (the snapshot left in place), a fixture the IS-04 source adds (run by this suite itself, not
      offered as a command-line RED build).

Usage: python tests/test_m18_optrom.py [pb686|86box-neat]     exit 1 on a FAIL or a RED not caught."""
import sys, collections, pathlib, tempfile, subprocess
sys.path.insert(0, 'tests')
from harness import *
from priv import PH

BOARDS = [a for a in sys.argv[1:] if a in ('pb686', '86box-neat')] or ['pb686', '86box-neat']
tally = collections.Counter()
NO = ('-DM18_NO_IS04',)


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', ' / '.join(str(msg).splitlines())[:300])


def red(name, ok, msg=''):
    tally['RED-CAUGHT' if ok else 'RED-MISSED'] += 1
    print('PASS RED' if ok else 'FAIL RED', name, '|', ' / '.join(str(msg).splitlines())[:300])


def asm(src):
    d = tempfile.mkdtemp()
    p = pathlib.Path(d) / 's.asm'; p.write_text('bits 16\ncpu 286\norg 0\n' + src)
    subprocess.run([NASM, '-f', 'bin', '-o', d + '/s.bin', str(p)], check=True)
    return (pathlib.Path(d) / 's.bin').read_bytes()


def rom(body, blocks=1):
    b = bytearray(asm('db 0x55, 0xAA, %d\n' % blocks + body).ljust(blocks * 512, b'\0'))
    b[-1] = 0; b[-1] = (-sum(b)) & 255
    return bytes(b)


HOOKS = '''
        push ds
        xor ax, ax
        mov ds, ax
        mov word [0x13 * 4], h13
        mov [0x13 * 4 + 2], cs
        mov word [0x19 * 4], h19
        mov [0x19 * 4 + 2], cs
        pop ds
'''
TAIL = '''
h13:    iret
h19:    iret
'''
HANG = rom(HOOKS + '.h:     int 8\n        jmp .h\n' + TAIL)                    # hooks INT 13h and 19h, then never returns
QUICK = rom(HOOKS + '        retf\n' + TAIL)                                  # hooks INT 13h and 19h, returns at once
NWAIT = 600                                                                    # 600 ticks = 33.0 s
WAIT33 = rom(f'''
        push ds
        mov ax, 0x40
        mov ds, ax
        mov bx, [0x6C]
        add bx, {NWAIT}
.w:     int 8
        mov ax, [0x6C]
        sub ax, bx
        js .w
        pop ds
        retf
''')
RET = rom('        retf\n')


def chain8(save):
    """hooks INT 08h, the old vector kept at 0:save (the intra-application area 40:F0); the handler calls the old one"""
    return f'''
        push ds
        xor ax, ax
        mov ds, ax
        cli
        mov ax, [0x20]
        mov [{save}], ax
        mov ax, [0x22]
        mov [{save} + 2], ax
        mov word [0x20], h8
        mov [0x22], cs
        pop ds
'''


def h8(save):
    return f'''
h8:     push ds
        push ax
        xor ax, ax
        mov ds, ax
        pushf
        call far [{save}]
        pop ax
        pop ds
        iret
'''


VID8 = rom(chain8(0x4F0) + '        retf\n' + h8(0x4F0))                                                    # phase 1: hooks INT 08h, returns
HANG8 = rom(chain8(0x4F4) + HOOKS + '.h:     int 8\n        jmp .h\n' + h8(0x4F4) + TAIL)                    # phase 2: hooks INT 08h, 13h, 19h, hangs

_B = {}
def get(board, defs):
    k = (board, tuple(defs))
    if k not in _B: _B[k] = build(tuple(defs), board=board)
    return _B[k]


def ivt(uc): return bytes(uc.mem_read(0, 1024))
def vec(b, n): return int.from_bytes(b[4 * n + 2:4 * n + 4], 'little'), int.from_bytes(b[4 * n:4 * n + 2], 'little')


def tk(uc): return int.from_bytes(uc.mem_read(0x46C, 4), 'little')


def timed(board, defs, c8, c0=RET):
    img, syms = get(board, defs)
    m = Machine(img, syms, cmos_default(), ram_kb=640)
    m.fake_vga = lambda: m.uc.mem_write(0xC0000, c0)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    m.add_card(0x3D4)
    m.extra = [(0xC8000, c8)]
    sn = {}
    def entry(uc, a, sz, ud):
        if 'pre' not in sn: sn['pre'] = ivt(uc); sn['t0'] = tk(uc)
    m.uc.hook_add(UC_HOOK_CODE, entry, None, 0xC8003, 0xC8003)
    def back(uc, a, sz, ud):
        if 'pre' in sn and 'back' not in sn: sn['back'] = ivt(uc); sn['t1'] = tk(uc)
    a = 0xF0000 + syms['entry.back']
    m.uc.hook_add(UC_HOOK_CODE, back, None, a, a)
    def abort(uc, a, sz, ud):
        if 'pre' in sn and 'abort' not in sn: sn['abort'] = ivt(uc)
    a = 0xF0000 + syms['wd_int08.abort']
    m.uc.hook_add(UC_HOOK_CODE, abort, None, a, a)
    def i19(uc, n, ud):                                                         # POST's INT 19h: a ROM that hooked it would get it, so stop at the INT itself
        if n == 0x19 and 'i19' not in sn: sn['i19'] = True; uc.emu_stop()
    m.uc.hook_add(UC_HOOK_INTR, i19)
    a = 0xF0000 + syms['int19']
    cs, ip = m.boot(a, max_insn=150_000_000)
    sn['reached'] = (cs << 4) + ip == a or sn.get('i19', False)
    sn['end'] = ivt(m.uc)
    sn['wd'] = m.mem(PH('OPT_WD'), 1)[0]
    sn['seg'] = int.from_bytes(m.mem(PH('OPT_SEG'), 2), 'little')
    return sn


def o1(sn):
    hooked = 'abort' in sn and vec(sn['abort'], 0x13)[0] == 0xC800 and vec(sn['abort'], 0x19)[0] == 0xC800
    same = 'back' in sn and sn['back'] == sn['pre']
    diff = [n for n in range(256) if 'back' in sn and sn['back'][4 * n:4 * n + 4] != sn['pre'][4 * n:4 * n + 4]]
    atl = vec(sn['end'], 0x13)[0] == 0xF000 and vec(sn['end'], 0x19)[0] == 0xF000
    ok = sn['reached'] and sn['wd'] == 1 and sn['seg'] == 0xC800 and hooked and same and atl
    return ok, (f"reached={sn['reached']} OPT_WD={sn['wd']} OPT_SEG={sn['seg']:04X} ROM's hooks in place at the abort={hooked} IVT at resume = IVT at entry={same}"
                f" (vectors differing: {[hex(n) for n in diff][:8]}) INT 13h/19h at INT 19h={vec(sn['end'], 0x13)[0]:04X}/{vec(sn['end'], 0x19)[0]:04X}")


def o2(sn):
    n = (sn.get('t1', 0) - sn.get('t0', 0)) & 0xFFFFFFFF
    return sn['wd'] == 1 and 'back' in sn and 1092 <= n < 1150, f"OPT_WD={sn['wd']} abandoned after {n} ticks ({n * 0.054925:.1f} s)"


def o3(sn):
    n = (sn.get('t1', 0) - sn.get('t0', 0)) & 0xFFFFFFFF
    return sn['reached'] and sn['wd'] == 0 and 'back' in sn and n >= NWAIT, f"reached={sn['reached']} OPT_WD={sn['wd']} returned after {n} ticks ({n * 0.054925:.1f} s)"


def o4(sn):
    v13, v19 = vec(sn['end'], 0x13), vec(sn['end'], 0x19)
    return sn['reached'] and sn['wd'] == 0 and v13[0] == 0xC800 and v19[0] == 0xC800, f"reached={sn['reached']} OPT_WD={sn['wd']} INT 13h={v13[0]:04X}:{v13[1]:04X} INT 19h={v19[0]:04X}:{v19[1]:04X}"


def o5(sn):
    v8 = vec(sn['end'], 8)
    return sn['reached'] and sn['wd'] == 1 and v8[0] == 0xC000 and vec(sn['end'], 0x13)[0] == 0xF000, f"reached={sn['reached']} OPT_WD={sn['wd']} INT 08h at INT 19h={v8[0]:04X}:{v8[1]:04X} INT 13h seg={vec(sn['end'], 0x13)[0]:04X}"


def o6(board, defs):
    img, syms = get(board, defs)
    out = {}
    for stop in ('memtest_post', 'int19'):
        m = Machine(img, syms, cmos_default(), ram_kb=640)
        m.add_card(0x3D4)
        if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
        m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
        m.extra = [(0xC8000, RET)]
        a = 0xF0000 + syms[stop]
        cs, ip = m.boot(a, max_insn=80_000_000)
        out[stop] = ((cs << 4) + ip == a, bytes(m.mem(0x1000, 0x400)) == bytes(0x400))
    ok = all(r and z for r, z in out.values())
    return ok, ' '.join(f'{k}: reached={r} 0:1000-13FF zero={z}' for k, (r, z) in out.items())


for board in BOARDS:
    for name, fn, c8, c0, txt, isred in (
            ('O1', o1, HANG, RET, 'a ROM at C800 that hooks INT 13h and 19h and never returns: abandoned, the IVT put back to its state at the ROM\'s entry (all 256), POST reaches INT 19h with Atlas\'s 13h/19h', True),
            ('O2', o2, HANG, RET, 'the hung ROM is abandoned after 60 s or more of ticks (not 30 s)', True),
            ('O3', o3, WAIT33, RET, f'a ROM that waits {NWAIT} ticks (33 s) on 40:6C and returns is not abandoned, POST reaches INT 19h', True),
            ('O4', o4, QUICK, RET, 'control: a ROM that hooks INT 13h and 19h and returns at once keeps its hooks at INT 19h', False),
            ('O5', o5, HANG8, VID8, 'D59: a video ROM hooked INT 08h in phase 1; the hung C800 ROM hooks 08h and 13h: after the abort INT 08h is the video ROM\'s at INT 19h', True)):
        if name == 'O2':
            sn_ok, sn_no = cache_ok, cache_no                       # O2 reads the O1 runs
        else:
            sn_ok = timed(board, (), c8, c0)
            sn_no = timed(board, NO, c8, c0)
            if name == 'O1': cache_ok, cache_no = sn_ok, sn_no
        ok, msg = fn(sn_ok)
        check(f'{name} [{board}] {txt} (IS-04, D176)', ok, msg)
        ok, msg = fn(sn_no)
        if isred:
            red(f'{name} [{board}] -- fails with -DM18_NO_IS04', not ok, msg)
        else:
            check(f'{name} [{board} -DM18_NO_IS04] {txt}', ok, msg)
    ok, msg = o6(board, ())
    check(f'O6 [{board}] the snapshot area 0:1000-13FF is all zero when the B1 RAM test starts and at INT 19h (ROMs at C000 and C800)', ok, msg)
    ok, msg = o6(board, ('-DBUG_IS04_NOCLEAR',))
    red(f'O6 [{board}] -- fails with -DBUG_IS04_NOCLEAR', not ok, msg)

print(dict(tally))
sys.exit(1 if tally['FAIL'] or tally['RED-MISSED'] else 0)
