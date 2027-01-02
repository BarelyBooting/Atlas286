# SPDX-License-Identifier: MIT
"""M11: ser_probe accepts a plain 8250 (86Box's COM1 has no scratch register) and still rejects absent ports; the monitor's `sum` command.  Unicorn (U).
Usage: python tests/test_m11_serial.py   (builds good + RED variants itself).  Every guard has a RED build that must fail it: -DBUG_PROBE_NO8250 (the pre-M11 rule),
-DBUG_PROBE_NOIIR and -DBUG_PROBE_NOLSR (each plausibility test removed), -DBUG_SUM_SHORT.  `PASS RED ...` = the broken variant failed the guard, as required."""
import sys, re, json, pathlib
sys.path.insert(0, 'tests')
from harness import *

ROOT = pathlib.Path(__file__).resolve().parent.parent


class Uart:
    """kind: 16550 (scratch + FIFO), 16450 (scratch), 8250 (no scratch register: writes ignored, reads 0), void00 / voidFF (nothing there), const1B (a bus that always reads 1Bh),
    deadlcr (LCR does not hold), lsrff (LCR holds, IIR plausible, LSR reads FFh)"""
    def __init__(self, base, kind='16550'):
        self.base, self.kind = base, kind
        self.rx, self.tx = [], bytearray()
        self.r = {1: 0, 2: 0, 3: 0, 4: 0, 7: 0}
        self.dll = self.dlm = self.fcr = 0

    def present(self):
        return self.kind in ('16550', '16450', '8250')


class M11(Machine):
    def __init__(self, *a, uarts=(), **k):
        self.uarts = {u.base: u for u in uarts}
        self.polls = 0
        super().__init__(*a, **k)

    def _find(self, port):
        for b, u in self.uarts.items():
            if b <= port < b + 8:
                return u, port - b
        return None, 0

    def _in(self, uc, port, size, ud):
        u, r = self._find(port)
        if u is None:
            return super()._in(uc, port, size, ud)
        k = u.kind
        if k == 'void00': return 0
        if k == 'voidFF': return 0xFF
        if k == 'const1B': return 0x1B
        if r == 0:
            return u.dll if u.r[3] & 0x80 else (u.rx.pop(0) if u.rx else 0)
        if r == 1:
            return u.dlm if u.r[3] & 0x80 else u.r[1]
        if r == 2:
            return (0xC1 if u.fcr & 1 else 0x01) if k == '16550' else 0x01
        if r == 3:
            return 0 if k == 'deadlcr' else u.r[3]
        if r == 5:
            if k == 'lsrff': return 0xFF
            if not u.rx:
                self.polls += 1
                if self.polls % 40 == 0:
                    t = int.from_bytes(self.mem(0x46C, 2), 'little')
                    self.uc.mem_write(0x46C, ((t + 1) & 0xFFFF).to_bytes(2, 'little'))
            return 0x60 | (1 if u.rx else 0)
        if r == 6:
            return 0xB0
        if r == 7:
            return u.r[7] if k in ('16550', '16450') else 0
        return u.r.get(r, 0)

    def _out(self, uc, port, size, val, ud):
        u, r = self._find(port)
        if u is None:
            return super()._out(uc, port, size, val, ud)
        val &= 255
        if u.kind in ('void00', 'voidFF', 'const1B'):
            return
        if r == 0:
            if u.r[3] & 0x80: u.dll = val
            else: u.tx.append(val)
        elif r == 1 and u.r[3] & 0x80: u.dlm = val
        elif r == 2: u.fcr = val if u.kind == '16550' else 0
        elif r == 7 and u.kind not in ('16550', '16450'): pass
        elif r in u.r: u.r[r] = val


def serial_boot(img, syms, uarts, rx=b''):
    m = M11(img, syms, cmos_default(), ram_kb=640, uarts=uarts)
    if uarts and rx:
        uarts[0].rx[:] = list(rx)
    m.boot(0xF0000 + syms['post_setup_hook'])
    return m


def com1(m):
    return int.from_bytes(m.mem(0x400, 2), 'little')


def serial_tests(img, syms, board):
    res = {}
    kinds = {}
    for k in ('16550', '16450', '8250'):
        u = Uart(0x3F8, k)
        m = serial_boot(img, syms, [u])
        kinds[k] = (com1(m), bytes(u.tx[:40]), u.dll, u.r[3])
    res['S1 [%s] ser_probe accepts a plain 8250 (no scratch register) as COM1, like the 16450 and 16550A: BDA 40:00 = 3F8, 9600 8N1 set, POST text mirrored' % board] = (
        all(v[0] == 0x3F8 and b'Atlas 286 BIOS v' in v[1] and v[2] == 12 and v[3] == 3 for v in kinds.values()), str({k: (hex(v[0]), v[1][:6]) for k, v in kinds.items()}))
    absent = {}
    for k in ('void00', 'voidFF', 'const1B', 'deadlcr', 'lsrff'):
        u = Uart(0x3F8, k)
        m = serial_boot(img, syms, [u])
        absent[k] = (com1(m), len(u.tx))
    res['S2 [%s] ser_probe still rejects an absent port: floating bus 00, floating bus FF, a bus stuck at 1Bh, a part whose LCR does not hold, an LSR of FFh' % board] = (
        all(v == (0, 0) for v in absent.values()), str(absent))
    u1, u2 = Uart(0x3F8, '8250'), Uart(0x2F8, 'void00')
    m = serial_boot(img, syms, [u1, u2])
    res['S3 [%s] an 8250 at COM1 and nothing at COM2: exactly one port' % board] = (
        [int.from_bytes(m.mem(0x400 + 2 * i, 2), 'little') for i in range(4)] == [0x3F8, 0, 0, 0], str([hex(int.from_bytes(m.mem(0x400 + 2 * i, 2), 'little')) for i in range(4)]))
    return res


def sum_tests(img, syms, board):
    res = {}
    u = Uart(0x3F8, '8250')
    m = serial_boot(img, syms, [u]); u.tx.clear()
    u.rx[:] = list(b'ATLAS!' + b'sum\r' + b'boot\r')
    try:
        m.call('mon_window', max_insn=40_000_000)
    except UcError as e:
        print('ERR', e)
    t = bytes(u.tx).decode('latin1')
    mt = re.search(r'sum F000:0000-FFFF \(65536 bytes, plain 16-bit byte sum\) = ([0-9A-F]{4})\r\n', t)
    want = sum(img) & 0xFFFF
    seen = m.mem(0xF0000, 0x10000)
    res['M1 [%s] monitor `sum`: prints the plain 16-bit byte sum of F000:0000-FFFF, equal to the sum computed from the built image file (%04X)' % (board, want)] = (
        mt is not None and int(mt.group(1), 16) == want and sum(seen) & 0xFFFF == want and 'booting' in t, f'{mt.group(1) if mt else None} want {want:04X}')
    if board == 'pb686':
        cfg = __import__('json').loads((ROOT / 'boards/pb686/board.json').read_text())
        d = ROOT / 'build' / cfg['name']
        ev, od = sum((d / cfg['even_name']).read_bytes()) & 0xFFFF, sum((d / cfg['odd_name']).read_bytes()) & 0xFFFF
        res['M2 [pb686] the printed sum = U41 (even bytes) sum + U40 (odd bytes) sum, mod 65536, computed from the two built chip files (%04X + %04X)' % (ev, od)] = (
            mt is not None and (ev + od) & 0xFFFF == int(mt.group(1), 16), f'{ev:04X}+{od:04X} -> {(ev + od) & 0xFFFF:04X}, monitor {mt.group(1) if mt else None}')
    return res


def show(r):
    for k, (ok, msg) in r.items():
        print('PASS' if ok else 'FAIL', k, '|', msg)


def full(img, syms, board):
    r = {}
    r.update(serial_tests(img, syms, board))
    r.update(sum_tests(img, syms, board))
    return r


def red(flag, board, checks):
    rr = full(*build(('-DATLAS_MONITOR', flag), board=board), board)
    show(rr)
    miss = [w for w in checks if not [v for k, v in rr.items() if k.startswith(w + ' ')] or [v for k, v in rr.items() if k.startswith(w + ' ')][0][0]]
    print('PASS RED' if not miss else 'FAIL RED', flag, ('caught ' if not miss else 'NOT CAUGHT ') + ','.join(checks if not miss else miss))
    return not miss


if __name__ == '__main__':
    failed = False
    for board in ('86box-neat', 'pb686'):
        print('--- good build', board)
        img, syms = build(('-DATLAS_EXT_PROBE', '-DATLAS_MONITOR'), board=board)      # 0.96: `sum` is a monitor command
        r = full(img, syms, board)
        show(r)
        failed |= not all(ok for ok, _ in r.values())
        print('--- good build', board, '(shipped form, no monitor): the probe rows')
        r = serial_tests(*build(('-DATLAS_EXT_PROBE',), board=board), board)
        show(r)
        failed |= not all(ok for ok, _ in r.values())
    print('--- RED builds: each broken variant must fail the named guard')
    caught = True
    caught &= red('-DBUG_PROBE_NO8250', '86box-neat', ('S1', 'S3'))
    caught &= red('-DBUG_PROBE_NOIIR', '86box-neat', ('S2',))
    caught &= red('-DBUG_PROBE_NOLSR', '86box-neat', ('S2',))
    caught &= red('-DBUG_SUM_SHORT', 'pb686', ('M1', 'M2'))
    sys.exit(0 if (not failed and caught) else 1)
