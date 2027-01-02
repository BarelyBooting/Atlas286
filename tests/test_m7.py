# SPDX-License-Identifier: MIT
"""M7 (D13): INT 14h, COM detect, POST mirror, break-in window, ROM monitor, console redirection, against a modelled 16550.
RED: -DBUG_ANYBYTE must fail N1 (noise enters the monitor); -DBUG_NOCHKSUM must fail L2 (corrupted load runs); -DBUG_M17_LOADPRIV must fail L4 (a load reaches the private block).  Logic only (Unicorn)."""
import sys; sys.path.insert(0, 'tests')
from harness import *
from priv import P, PH
fails = 0
def check(name, ok, msg=''):
    global fails
    fails += not ok
    print('PASS' if ok else 'FAIL', name, '|', msg)

class Uart:
    def __init__(self, base, fifo=True):
        self.base, self.fifo = base, fifo
        self.rx, self.tx = [], bytearray()
        self.r = {1: 0, 2: 0, 3: 0, 4: 0, 7: 0}
        self.dll = self.dlm = 0
        self.fcr = 0

class M7(Machine):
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
        if r == 0:
            return self.dll if u.r[3] & 0x80 else (u.rx.pop(0) if u.rx else 0)
        if r == 1:
            return self.dlm if u.r[3] & 0x80 else u.r[1]
        if r == 2:
            return (0xC1 if u.fcr & 1 else 0x01) if u.fifo else 0x01
        if r == 5:
            if not u.rx:
                self.polls += 1
                if self.polls % 40 == 0:                       # no IRQ0 in the harness: the empty-poll count is the clock
                    t = int.from_bytes(self.mem(0x46C, 2), 'little')
                    self.uc.mem_write(0x46C, ((t + 1) & 0xFFFF).to_bytes(2, 'little'))
            return 0x60 | (1 if u.rx else 0)
        if r == 6:
            return 0xB0
        return u.r.get(r, 0)
    def _out(self, uc, port, size, val, ud):
        u, r = self._find(port)
        if u is None:
            return super()._out(uc, port, size, val, ud)
        val &= 255
        if r == 0:
            if u.r[3] & 0x80: u.dll = val
            else: u.tx.append(val)
        elif r == 1 and u.r[3] & 0x80: u.dlm = val
        elif r == 2: u.fcr = val if u.fifo else 0
        elif r in u.r: u.r[r] = val

img, syms = build(('-DATLAS_MONITOR',) + tuple(sys.argv[1:]), board='pb686')      # 0.96: the monitor and console redirection are a build option
def boot(uarts, cmos=None, rx=b''):
    m = M7(img, syms, cmos or cmos_default(), ram_kb=640, uarts=uarts)
    if uarts and rx:
        uarts[0].rx[:] = list(rx)
    m.boot(0xF0000 + syms['post_setup_hook'])
    return m
def run_window(m, max_insn=3_000_000):
    try:
        m.call('mon_window', max_insn=max_insn)
        return True
    except UcError:
        return False
def cmd(s): return s.encode() + b'\r'
def cks(b): return bytes([(-sum(b)) & 255])

# P: detection, setup, POST mirror
u1, u2 = Uart(0x3F8), Uart(0x2F8, fifo=False)
m = boot([u1, u2])
com = [int.from_bytes(m.mem(0x400 + 2 * i, 2), 'little') for i in range(4)]
check('P1 COM1/COM2 found by scratch+LCR read-back, COM3/4 absent', com == [0x3F8, 0x2F8, 0, 0], str([hex(c) for c in com]))
check('P2 COM1: 9600 8N1 (divisor 12, LCR 03), FIFO enabled on the 16550A, off on the 16450', u1.dll == 12 and u1.dlm == 0 and u1.r[3] == 3 and u1.fcr & 1 and not u2.fcr & 1, f'dll={u1.dll} lcr={u1.r[3]:02X} fcr={u1.fcr:02X}/{u2.fcr:02X}')
check('P3 POST text mirrored to COM1 (banner and the "Conventional memory" line, M18.1 s_base), nothing to COM2', b'Atlas 286 BIOS v' in u1.tx and b'Conventional memory' in u1.tx and not u2.tx, repr(bytes(u1.tx[:40])))
c = cmos_default(); c[0x3C] = 4; fix_sums(c)
u = Uart(0x3F8); m = boot([u], c)
check('P4 Setup rate 115200 -> divisor 1; CMOS 3C=5 (Off) -> no mirror but COM1 still configured',
      u.dll == 1, f'dll={u.dll}')
c = cmos_default(); c[0x3C] = 5; fix_sums(c)
u = Uart(0x3F8); m = boot([u], c)
check('P5 mirror Off: no text on COM1', not u.tx and u.dll == 12, repr(bytes(u.tx[:20])))
m = boot([])
check('P6 no UART: POST completes, BDA COM1 = 0, window returns at once', int.from_bytes(m.mem(0x400, 2), 'little') == 0 and run_window(m), '')

# N: break-in window
u = Uart(0x3F8)
m = boot([u]); u.tx.clear()
u.rx[:] = list(b'ATLAS\x00\xff\r\nhello \x80\x00ATLA')           # near-misses and noise
ok = run_window(m)
check('N1 noise and partial handshakes: monitor NOT entered, boot proceeds', ok and b'monitor' not in u.tx and b'> ' not in u.tx, f'returned={ok} tx={bytes(u.tx[:50])!r}')
m = boot([u]); u.tx.clear()
u.rx[:] = list(b'xxATLAS!' + cmd('boot'))
ok = run_window(m)
check('N2 exact handshake (after noise) enters the monitor; "boot" returns to POST', ok and b'Atlas monitor' in u.tx and b'booting' in u.tx, repr(bytes(u.tx[-60:])))
c = cmos_default(); c[0x3D] = 1; fix_sums(c)
u = Uart(0x3F8); m = boot([u], c); u.tx.clear()
u.rx[:] = list(b'ATLAS!' + cmd('boot'))
ok = run_window(m)
check('N3 Setup Monitor = Off: handshake ignored, bytes never read', ok and b'monitor' not in u.tx and len(u.rx) == 6 + 5, f'rx left={len(u.rx)}')

# M: monitor commands (one session)
u = Uart(0x3F8)
m = boot([u]); u.tx.clear()
prog = bytes([0xB8, 0x34, 0x12, 0xCB])                          # mov ax,1234h ; retf
bad = prog + bytes([(-sum(prog) + 1) & 255])
m.uc.mem_write(0x500, bytes([0x11, 0x22, 0x33, 0x44]))
script = (b'ATLAS!' + cmd('help') + cmd('DB 0000:0500 4') + cmd('eb 0:600 aa bb') + cmd('ew 0:610 beef') + cmd('i 3fd') + cmd('o 3f8 41')
          + cmd('cmos set 3c 04') + cmd('cmos') + cmd('regs')
          + cmd('load 0:8000 4') + prog + cks(prog) + cmd('go 0:8000')
          + cmd('load 0:8100 4') + prog + b'\x55' + cmd('go 0:8100')
          + cmd('load 0:100 4') + cmd('bogus') + cmd('boot'))
u.rx[:] = list(script)
m.polls = 0
ok = run_window(m, 8_000_000)
t = bytes(u.tx).decode('latin1')
check('M0 session ran to "boot" and returned', ok and 'booting' in t, '')
check('M1 db round-trips memory (seg:off, upper-case command accepted)', '0000:0500 11 22 33 44' in t, '')
check('M2 eb / ew write memory and echo what they did', m.mem(0x600, 2) == b'\xaa\xbb' and m.mem(0x610, 2) == b'\xef\xbe' and '0000:0600 <= AA (now AA)' in t and '0000:0610 <= BEEF (now BEEF)' in t, '')
check('M3 i reads a port (LSR 3FD = 60), o writes one (3F8 <- 41 reaches the UART) and echoes', 'in 03FD = 6' in t and 'out 03F8 <= 41' in t and 0x41 in u.tx, '')
check('M4 cmos set writes via 70/71 and echoes; dump lists all 128 bytes', (0x3C, 4) in m.cmos_writes and 'cmos 3C <= 04 (now 04)' in t and '70:' in t, str(m.cmos_writes))
check('M5 regs / bda summary', 'COM1 = 03F8' in t and 'base KB = 027F' in t, '')
check('L1 load with a good checksum: loaded, echoed, memory = program; go runs it (far call, returns AX=1234)', m.mem(0x8000, 4) == prog and 'loaded 0004 bytes at 0000:8000, checksum OK' in t and 'go 0000:8000' in t and 'returned AX=1234' in t, '')
check('L2 corrupted load: ERR checksum, go REFUSED (program not run)', 'ERR checksum' in t and 'go refused' in t and t.count('returned AX') == 1, '')
check('L3 load below 7000h refused', 'ERR range' in t, '')
check('M6 unknown command answered', '? (help)' in t, '')
# M17 (review s3 #7, 2026-10-21): the load range ends at the BIOS private block (PRIV_PHYS = 9FC00h), not at A0000h. `load 9000:F000 1000` ends at A0000h and
# would overwrite the private block (CON_RED, OSH_OPEN, the 'ATLP' header) that POST and the runtime use after `boot`.
u = Uart(0x3F8)
m = boot([u]); u.tx.clear()
priv0 = m.mem(0x9FC00, 0x400)
u.rx[:] = list(b'ATLAS!' + cmd('load 9000:F000 1000') + cmd('load 9000:FC01 1') + cmd('boot'))
ok = run_window(m, 8_000_000)
t4 = bytes(u.tx).decode('latin1')
check('L4 load reaching into the private block 9FC00h-9FFFFh refused (ERR range, no READY), the block unchanged; a load starting inside it refused too',
      ok and t4.count('ERR range') == 2 and 'READY' not in t4 and m.mem(0x9FC00, 0x400) == priv0, repr(t4[-160:]))
u = Uart(0x3F8)
m = boot([u]); u.tx.clear()
blk = bytes((i * 7 + 3) & 255 for i in range(0x100))
u.rx[:] = list(b'ATLAS!' + cmd('load 9000:FB00 100') + blk + cks(blk) + cmd('boot'))
ok = run_window(m, 8_000_000)
t5 = bytes(u.tx).decode('latin1')
check('L5 a load that ends exactly at 9FC00h (9000:FB00, 100h bytes) is still accepted and lands', ok and 'loaded 0100 bytes at 9000:FB00, checksum OK' in t5 and m.mem(0x9FB00, 0x100) == blk, repr(t5[-160:]))
check('M7 all commands answered in order (help text present)', 'load seg:off len' in t, '')

# R: reset command
# D144 rewrite of R1 (2026-10-24, D155 item D): fixture invalidated by an intentional contract change; semantic assertion retained; no acceptance threshold relaxed.
# R1 used to read WARM_FLG (private 100h) after the window. That byte is POST scratch (PS_LO..PS_HI) and post_scratch_clear zeroes it before INT 19h; R1
# passed under M16 only because POST never left the Del window here (the model's tick is dead). With the B1-11 bound (M17_NO_BOUNDED) POST runs on to INT 19h.
# R1 now watches the warm-path decision while POST runs: after the monitor writes 1234h to 40:72, POST stores 04h (warm) to WARM_FLG, not 00h (cold).
u = Uart(0x3F8); m = boot([u]); u.tx.clear(); u.rx[:] = list(b'ATLAS!' + cmd('reset'))
m.uc.mem_write(0x472, bytes(2))
wf, wtrace = PH('WARM_FLG'), []
def r1_trace(uc, access, addr, size, value, ud):
    if addr <= 0x472 and 0x473 < addr + size:
        wtrace.append(('40:72', (value >> 8 * (0x472 - addr)) & 0xFFFF))
    if addr <= wf < addr + size:
        wtrace.append(('warm', (value >> 8 * (wf - addr)) & 0xFF))
r1_hook = m.uc.hook_add(UC_HOOK_MEM_WRITE, r1_trace)
run_window(m, 3_000_000)
m.uc.hook_del(r1_hook)
r1_set = wtrace.index(('40:72', 0x1234)) if ('40:72', 0x1234) in wtrace else None
check('R1 reset: 40:72 = 1234h makes POST take the warm path (BDA 40:F0 = 04, as Ctrl-Alt-Del), "resetting" echoed',
      r1_set is not None and ('warm', 4) in wtrace[r1_set:] and b'resetting' in u.tx and u.tx.count(b'Atlas 286 BIOS v') == 1,
      f'writes={wtrace}')   # M9b: the 8042 system flag is modelled now, POST completes inside the window and rebuilds the BDA

# I: INT 14h
u1, u2 = Uart(0x3F8), Uart(0x2F8)
m = boot([u1, u2]); u1.tx.clear()
r = m.int(0x14, ax=0x00E3, dx=1)                                 # 9600 8N1 on COM2
check('I1 AH=0 init COM2 9600 8N1: divisor 12, LCR 03, returns line+modem status', u2.dll == 12 and u2.dlm == 0 and u2.r[3] == 3 and r['ax'] == 0x60B0, f"ax={r['ax']:04X}")
r = m.int(0x14, ax=0x0100 | ord('K'), dx=0)
check('I2 AH=1 send: byte on COM1, AH bit 7 clear', u1.tx == b'K' and not r['ax'] & 0x8000, f"ax={r['ax']:04X}")
u1.rx[:] = [0x5A]
r = m.int(0x14, ax=0x0200, dx=0)
check('I3 AH=2 receive: AL = byte, no timeout', r['ax'] & 0xFF == 0x5A and not r['ax'] & 0x8000, f"ax={r['ax']:04X}")
r = m.int(0x14, ax=0x0200, dx=0)
check('I4 AH=2 with nothing to read: timeout bit 7', r['ax'] & 0x8000, f"ax={r['ax']:04X}")
r = m.int(0x14, ax=0x0300, dx=0)
check('I5 AH=3 status', r['ax'] == 0x60B0, f"ax={r['ax']:04X}")
r = m.int(0x14, ax=0x0300, dx=3)
check('I6 absent port (COM4): AH bit 7', r['ax'] & 0x8000, f"ax={r['ax']:04X}")

# C: console redirection
c = cmos_default(); c[0x3D] = 2; fix_sums(c)
u = Uart(0x3F8); m = boot([u], c); u.tx.clear()
m.add_card(0x3D4); m.uc.mem_write(0x449, b'\x03'); m.uc.mem_write(0x44A, (80).to_bytes(2, 'little')); m.uc.mem_write(0x44C, (4000).to_bytes(2, 'little')); m.uc.mem_write(0x463, (0x3D4).to_bytes(2, 'little'))
m.int(0x10, ax=0x0E5A, bx=7)
u.rx[:] = [ord('q')]
r = m.int(0x16, ax=0x0000)
check('C1 redirect On: INT 10h AH=0Eh output reaches COM1; INT 16h AH=0 returns the COM1 byte', b'Z' in u.tx and r['ax'] & 0xFF == ord('q'), f"tx={bytes(u.tx)!r} ax={r['ax']:04X}")
u = Uart(0x3F8); m = boot([u]); u.tx.clear()
m.int(0x10, ax=0x0E5A, bx=7)
u.rx[:] = [ord('q')]
r = m.int(0x16, ax=0x0100)
check('C2 redirect Off (default): nothing mirrored after POST, COM1 input ignored (INT 16h AH=1: ZF set = empty)', not u.tx and len(u.rx) == 1 and r['fl'] & 0x40, f"tx={bytes(u.tx)!r}")
sys.exit(1 if fails else 0)
