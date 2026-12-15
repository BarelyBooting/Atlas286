# SPDX-License-Identifier: MIT
"""M6 item 1: Ctrl-Alt-Del through the REAL INT 09h, scripted scancodes. RED: python tests/test_m6.py -DBUG_NOCHORD (must fail C1, C2)."""
import sys; sys.path.insert(0, 'tests')
from harness import *
from priv import P, PH
fails = 0
def check(name, ok, msg=''):
    global fails
    fails += not ok
    print('PASS' if ok else 'FAIL', name, '|', msg)
img, syms = build(tuple(sys.argv[1:]), board='pb686')
E = 0xF0000 + syms['entry']
def booted(status=0x01, pre72=None):
    m = Machine(img, syms, cmos_default(), ram_kb=640)
    m.kbc_status = status
    if pre72 is not None:
        m.extra.append((0x472, pre72.to_bytes(2, 'little')))
    m.boot(0xF0000 + syms['post_setup_hook'])
    return m
def keys(m, seq):
    """Feed each scancode through INT 09h (via the IVT as POST left it, IRET to a stub at F000:8000);
    True if execution arrives at the reset entry (single-stepped)."""
    uc = m.uc
    for sc in seq:
        m.scan_q = [sc]
        for r, v in ((UC_X86_REG_AX, 0), (UC_X86_REG_DS, 0x40), (UC_X86_REG_SS, 0x30), (UC_X86_REG_SP, 0x100 - 6)):
            uc.reg_write(r, v)
        uc.mem_write(0x300 + 0x100 - 6, (m.stub).to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little') + (2).to_bytes(2, 'little'))
        off, seg = int.from_bytes(uc.mem_read(0x24, 2), 'little'), int.from_bytes(uc.mem_read(0x26, 2), 'little')
        uc.reg_write(UC_X86_REG_CS, seg)
        pc = (seg << 4) + off
        for _ in range(600):                        # single-step: Unicorn's 'until' misses a far-jump target
            try:
                uc.emu_start(pc, 0, 0, 1)
            except UcError:
                break
            pc = (uc.reg_read(UC_X86_REG_CS) << 4) + uc.reg_read(UC_X86_REG_EIP)
            if pc == E:
                return True
            if pc == 0xF0000 + m.stub:
                break
    return False
CTRL, ALT, DEL = 0x1D, 0x38, 0x53
m = booted(); m.uc.mem_write(0x472, bytes(2))
r = keys(m, [CTRL, ALT, DEL]); w = int.from_bytes(m.mem(0x472, 2), 'little')
check('C1 Ctrl, Alt, Del make codes reach the reset entry with 40:72 = 1234h', r and w == 0x1234, f'reached={r} 40:72={w:04X}')
m = booted(); m.uc.mem_write(0x472, bytes(2))
r = keys(m, [0xE0, 0x1D, 0xE0, 0x38, 0xE0, 0x53]); w = int.from_bytes(m.mem(0x472, 2), 'little')
check('C2 same with E0-prefixed (right-hand / grey) keys', r and w == 0x1234, f'reached={r} 40:72={w:04X}')
for name, seq in (('Ctrl+Del', [CTRL, DEL]), ('Alt+Del', [ALT, DEL]), ('Del alone', [DEL]), ('Ctrl+Alt then both released, Del', [CTRL, ALT, 0x9D, 0xB8, DEL])):
    m = booted(); m.uc.mem_write(0x472, bytes(2))
    r = keys(m, seq); w = int.from_bytes(m.mem(0x472, 2), 'little')
    check(f'C3 {name}: no reset, 40:72 untouched', not r and w == 0, f'reached={r} 40:72={w:04X}')
# the entry really takes the warm path with 40:72 = 1234h and the 8042 system flag set; and a cold power-on clears 40:72
m = booted(status=0x05, pre72=0x1234)
check('C4 entry with 40:72 = 1234h and 8042 sys flag: warm path (40:F0 = 4), 40:72 cleared afterwards', m.mem(PH('WARM_FLG'), 1)[0] == 4 and m.mem(0x472, 2) == bytes(2), f'F0={m.mem(PH('WARM_FLG'),1)[0]:02X} 72={m.mem(0x472,2).hex()}')
m = booted(status=0x01, pre72=0x1234)
check('C5 cold power-on (sys flag clear) with stale 1234h in RAM: cold path (F0 = 0), 40:72 cleared', m.mem(PH('WARM_FLG'), 1)[0] == 0 and m.mem(0x472, 2) == bytes(2), f'F0={m.mem(PH('WARM_FLG'),1)[0]:02X} 72={m.mem(0x472,2).hex()}')
m = booted(status=0x05, pre72=0x4321)
check('C6 sys flag set but 40:72 != 1234h: cold path', m.mem(PH('WARM_FLG'), 1)[0] == 0, f'F0={m.mem(PH('WARM_FLG'),1)[0]:02X}')
sys.exit(1 if fails else 0)
