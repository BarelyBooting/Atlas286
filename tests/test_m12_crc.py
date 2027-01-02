# SPDX-License-Identifier: MIT
"""M12 / D47: the monitor's `crc32` command (standard CRC-32, CRC-32/ISO-HDLC) over F000:0000-FFFF.  Unicorn (U).
Usage: python tests/test_m12_crc.py   (builds the good images and the RED variants itself).
Guards and their RED partners (each RED build must fail the named check; `PASS RED ...` = caught):
  K1 monitor `crc32` == zlib.crc32 of the built COMBINED image file, both boards (the real image, as the CPU sees it)   RED: -DBUG_CRC_POLY, -DBUG_CRC_NOXOR, -DBUG_CRC_SHORT, -DBUG_CRC_LATE
  K2 the printed value also equals zlib.crc32 of the 64 KB the CPU reads at F000:0000 (the harness memory, not the file)  (same REDs)
  K3 crc32_buf over '123456789' = CBF43926, the published CRC-32 check value, and over the empty-ish edge cases           RED: -DBUG_CRC_POLY, -DBUG_CRC_NOXOR
  K4 `sum` is unchanged next to `crc32` (same reply as before, equal to the image byte sum)                              (no RED; M11's own test_m11_serial drives sum RED)
  K5 the monitor is still in a sane state after the command: next prompt answers, `boot` still leaves the monitor; no instruction-budget overrun
Instruction count (model input for the time estimate in docs/M12-crc32.md) is printed."""
import sys, re, json, zlib, pathlib
sys.path.insert(0, 'tests')
from harness import *
from test_m11_serial import Uart, serial_boot

ROOT = pathlib.Path(__file__).resolve().parent.parent
CRC_RE = re.compile(r'crc32 F000:0000-FFFF \(65536 bytes, CRC-32/ISO-HDLC\) = ([0-9A-F]{8})\r\n')


def run_monitor(img, syms, script):
    u = Uart(0x3F8, '8250')
    m = serial_boot(img, syms, [u]); u.tx.clear()
    u.rx[:] = list(b'ATLAS!' + script)
    n = [0]
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, a, s, ud: n.__setitem__(0, n[0] + 1), None, 0xF0000, 0xFFFFF)
    over = False
    try:
        m.call('mon_window', max_insn=60_000_000)
    except UcError as e:
        print('ERR', e); over = True
    return m, bytes(u.tx).decode('latin1'), n[0]


def crc_tests(img, syms, board):
    res = {}
    m, t, n = run_monitor(img, syms, b'crc32\rsum\rcrc32\rboot\r')
    allm = CRC_RE.findall(t)
    want = '%08X' % zlib.crc32(img)
    seen = m.mem(0xF0000, 0x10000)
    res['K1 [%s] monitor `crc32` prints the standard CRC-32 of the built COMBINED image file (%s = zlib.crc32), every time it is asked' % (board, want)] = (
        len(allm) == 2 and all(x == want for x in allm), f'{allm} want {want}')
    res['K2 [%s] the same value equals zlib.crc32 of the 65,536 bytes the CPU sees at F000:0000 (emulator memory, not the file)' % board] = (
        len(allm) == 2 and allm[0] == '%08X' % zlib.crc32(seen) and len(seen) == 65536, f'{allm[:1]} want {zlib.crc32(seen):08X}')
    ms = re.search(r'sum F000:0000-FFFF \(65536 bytes, plain 16-bit byte sum\) = ([0-9A-F]{4})\r\n', t)
    res['K4 [%s] `sum` is unchanged: same reply format and value (%04X) as before M12, between two crc32 runs' % (board, sum(img) & 0xFFFF)] = (
        ms is not None and int(ms.group(1), 16) == sum(img) & 0xFFFF, str(ms.group(1) if ms else None))
    res['K5 [%s] the monitor is sane after crc32: prompts continue, `boot` still leaves the monitor; whole script used %d insns (budget 60M)' % (board, n)] = (
        t.count('\r\n> ') >= 3 and 'booting' in t and n < 60_000_000, f'{t.count(chr(13) + chr(10) + "> ")} prompts, booting={"booting" in t}, insns={n}')
    # K3: the published check value through the real subroutine
    u = Uart(0x3F8, '8250')
    mm = serial_boot(img, syms, [u])
    vec = {b'123456789': 0xCBF43926, b'a': 0xE8B7BE43, b'': None}
    got = {}
    for data, exp in vec.items():
        if exp is None: continue
        mm.uc.mem_write(0x5000, data)
        uc = mm.uc
        for r, v in ((UC_X86_REG_DS, 0), (UC_X86_REG_SI, 0x5000), (UC_X86_REG_CX, len(data)), (UC_X86_REG_AX, 0), (UC_X86_REG_DX, 0)):
            uc.reg_write(r, v)
        mm.call('crc32_buf', max_insn=200_000)
        got[data] = (uc.reg_read(UC_X86_REG_DX) << 16) | uc.reg_read(UC_X86_REG_AX)
    ok = all(got[d] == vec[d] == zlib.crc32(d) for d in got)
    res['K3 [%s] crc32_buf over "123456789" = CBF43926 and over "a" = E8B7BE43 (published CRC-32 check values, also = zlib)' % board] = (ok, str({k.decode(): '%08X' % v for k, v in got.items()}))
    return res, n


def show(r):
    for k, (ok, msg) in r.items():
        print('PASS' if ok else 'FAIL', k, '|', msg)


def red(flag, board, checks):
    rr, _ = crc_tests(*build(('-DATLAS_MONITOR', flag), board=board), board)
    show(rr)
    miss = [w for w in checks if not [v for k, v in rr.items() if k.startswith(w + ' ')] or [v for k, v in rr.items() if k.startswith(w + ' ')][0][0]]
    print('PASS RED' if not miss else 'FAIL RED', flag, ('caught ' if not miss else 'NOT CAUGHT ') + ','.join(checks if not miss else miss))
    return not miss


if __name__ == '__main__':
    failed = False
    for board in ('86box-neat', 'pb686'):
        print('--- good build', board)
        img, syms = build(('-DATLAS_EXT_PROBE', '-DATLAS_MONITOR'), board=board)      # 0.96: `crc32` is a monitor command
        r, n = crc_tests(img, syms, board)
        show(r)
        failed |= not all(ok for ok, _ in r.values())
        print('INFO [%s] instructions executed in F000 for the script (boot excluded; 2 x crc32 + sum + prompts) = %d' % (board, n))
    print('--- RED builds: each broken variant must fail the named guard')
    caught = True
    for flag, chk in (('-DBUG_CRC_POLY', ('K1', 'K2', 'K3')), ('-DBUG_CRC_NOXOR', ('K1', 'K2', 'K3')), ('-DBUG_CRC_SHORT', ('K1', 'K2')), ('-DBUG_CRC_LATE', ('K1', 'K2'))):
        caught &= red(flag, 'pb686', chk)
    caught &= red('-DBUG_CRC_SHORT', '86box-neat', ('K1', 'K2'))
    sys.exit(0 if (not failed and caught) else 1)
