# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Tony Atkins
"""tools/benchkit/TEXTSPD.COM: is it the source, and does it print the rates it should?  The program runs on the built 86box-neat (its own INT 10h) under a
modelled DOS: INT 21h (open, write, close, character out, exit) and INT 29h are answered here, and the BIOS tick moves on by one at every look the program takes.
So every test makes exactly 36 batches in 36 ticks and each rate is (batch size) * 18.207, which the rows below state.  The speed of anything real is NOT measured.
RED rows: a copy of the source with a wrong constant, and one that does not restore the mode, must be caught.
Usage: python tests/test_m20_textspd.py       exit 1 on a FAIL or a RED not caught, 2 on a could-not-run."""
import sys, subprocess, tempfile, pathlib
sys.path[:0] = [__file__.replace('\\', '/').rsplit('/', 1)[0]]
from harness import (ROOT, NASM, build, cmos_default, fix_sums, Machine, UC_HOOK_CODE, UC_X86_REG_AX, UC_X86_REG_BX, UC_X86_REG_CX, UC_X86_REG_DX,
                     UC_X86_REG_DS, UC_X86_REG_ES, UC_X86_REG_SS, UC_X86_REG_SP, UC_X86_REG_CS, UC_X86_REG_EIP, UC_X86_REG_EFLAGS)

SRC = ROOT / 'tools' / 'benchkit' / 'textspd.asm'
COM = ROOT / 'tools' / 'benchkit' / 'TEXTSPD.COM'
SEG = 0x2000
TICK = bytes.fromhex('06b840008ec026a16c0007c3')      # the program's tick routine: push es, ES = 40h, AX = [es:6Ch], pop es, ret
BATCH = dict(tty_scroll_chars_per_s=81, scrolls_per_s=1, clears_per_s=1, int29_chars_per_s=81, dos_con_chars_per_s=81, direct_chars_per_s=2000)
bad = []


def line(ok, name, msg=''):
    bad.extend([] if ok else [name])
    print('PASS' if ok else 'FAIL', name, '|', msg)


def assemble(text):
    d = pathlib.Path(tempfile.mkdtemp())
    (d / 'x.asm').write_text(text, encoding='utf-8', newline='\n')
    subprocess.run([NASM, '-f', 'bin', str(d / 'x.asm'), '-o', str(d / 'x.com')], check=True, capture_output=True)
    b = (d / 'x.com').read_bytes()
    return b, 0x100 + b.index(TICK)


class Dos(Machine):
    def __init__(s, *a, **k):
        s.out, s.done, s.con, s.n29 = bytearray(), None, 0, 0
        super().__init__(*a, **k)

    def _intr(s, uc, intno, ud):
        ax, bx, cx, dx = (uc.reg_read(r) for r in (UC_X86_REG_AX, UC_X86_REG_BX, UC_X86_REG_CX, UC_X86_REG_DX))
        ds = uc.reg_read(UC_X86_REG_DS)
        fl = uc.reg_read(UC_X86_REG_EFLAGS) & ~1
        if intno == 0x29:
            s.n29 += 1
        elif intno == 0x21:
            ah = ax >> 8
            if ah == 0x02:
                s.out.append(dx & 255)
            elif ah == 0x3D:
                name = bytes(uc.mem_read(ds * 16 + dx, 4))
                uc.reg_write(UC_X86_REG_AX, 5)
                fl |= name != b'CON\0'
            elif ah == 0x40:
                s.con += cx if bx == 5 else 0
                uc.reg_write(UC_X86_REG_AX, cx)
            elif ah == 0x3E:
                pass
            elif ah == 0x4C:
                s.done = ax & 255
                uc.emu_stop()
            else:
                raise RuntimeError('INT 21h AH=%02X' % ah)
        else:
            return super()._intr(uc, intno, ud)
        uc.reg_write(UC_X86_REG_EFLAGS, fl)


def run(img, syms, com, tick, mono, mode):
    c = cmos_default()
    if mono:
        c[0x14] = 0x30
        fix_sums(c)
    m = Dos(img, syms, c, ram_kb=640)
    m.add_card(0x3B4 if mono else 0x3D4)
    m.boot(0xF0000 + syms['post_setup_hook'], max_insn=40_000_000)
    m.int(0x10, ax=mode)
    uc = m.uc
    uc.mem_write(SEG * 16 + 0x100, com)
    for r, v in ((UC_X86_REG_DS, SEG), (UC_X86_REG_ES, SEG), (UC_X86_REG_SS, SEG), (UC_X86_REG_SP, 0xFFFE), (UC_X86_REG_CS, SEG), (UC_X86_REG_EFLAGS, 0x202)):
        uc.reg_write(r, v)

    def clock(u, a, size, d):
        u.mem_write(0x46C, ((int.from_bytes(u.mem_read(0x46C, 2), 'little') + 1) & 0xFFFF).to_bytes(2, 'little'))
    uc.hook_add(UC_HOOK_CODE, clock, None, SEG * 16 + tick, SEG * 16 + tick)
    ivt = m.mem(0, 1024)
    uc.emu_start(SEG * 16 + 0x100, 0, 0, 60_000_000)
    return m, m.out.decode('ascii', 'replace'), ivt == m.mem(0, 1024)


def want(adapter, mode, vec):
    head = 'TEXTSPD 1.0 adapter=%s mode=%d int10=%04X:%04X int10_in_F000=yes' % (adapter, mode, vec >> 16, vec & 0xFFFF)
    return [head] + ['%s=%d.%d' % ((k,) + divmod(n * 18207 // 100, 10)) for k, n in BATCH.items()]      # in tenths: n * 182.07


def check(img, syms, text):
    """-> [(name, ok, message)] for one version of the source"""
    com, tick = assemble(text)
    rows = []
    for name, mono, mode, adapter in (('CGA', False, 2, 'CGA'), ('MDA', True, 7, 'MDA/Hercules')):
        m, out, same_ivt = run(img, syms, com, tick, mono, mode)
        vec = int.from_bytes(m.mem(0x40, 4), 'little')
        rows.append((name + ' exit code 0', m.done == 0, 'exit %s' % m.done))
        w = want(adapter, mode, vec)
        rows.append((name + ' the seven lines', out.split('\r\n') == w + [''], repr(out) if out.split('\r\n') != w + [''] else out.split('\r\n')[1]))
        rows.append((name + ' the video mode is as it was', m.mem(0x449, 1)[0] == mode, '40:49=%02X' % m.mem(0x449, 1)[0]))
        rows.append((name + ' no vector changed', same_ivt, ''))
        rows.append((name + ' each test did its output: 36 x 81 to INT 29h and to CON', m.n29 == m.con == 36 * 81, 'int29=%d con=%d' % (m.n29, m.con)))
    return rows


def main():
    text = SRC.read_text(encoding='utf-8')
    line(assemble(text)[0] == COM.read_bytes(), 'TEXTSPD.COM is textspd.asm assembled', '%d bytes' % COM.stat().st_size)
    img, syms = build((), board='86box-neat')
    for name, ok, msg in check(img, syms, text):
        line(ok, name, msg)
    for red, old, new in (('a wrong tick constant', 'mov bx, 18207', 'mov bx, 1821'), ('the mode is left at 3', 'mov al, [old_mode]\n        int 0x10', 'mov al, [mode]\n        int 0x10')):
        assert text.count(old) == 1, red
        caught = [n for n, ok, _ in check(img, syms, text.replace(old, new)) if not ok]
        bad.extend([] if caught else [red])
        print('PASS RED' if caught else 'FAIL RED not caught', red, '|', caught[:3])
    print('SUMMARY failing=%d' % len(bad))
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
