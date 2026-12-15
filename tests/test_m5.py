# SPDX-License-Identifier: MIT
"""M5 RTC data-mode/24h handling under Unicorn. Usage: python tests/test_m5.py [-DBUG_IGNORE_DM]  (the RED build must fail the binary-mode cases)"""
import sys; sys.path.insert(0, 'tests')
from harness import *
img, syms = build(tuple(sys.argv[1:]))
end = 0xF0000 + syms['post_setup_hook']
fails = 0
def check(name, ok, msg=''):
    global fails
    fails += not ok
    print('PASS' if ok else 'FAIL', name, '|', msg)

def boot(b, h, mi, s, d=5, mo=10, y=26, valid=True):
    c = cmos_default(); c[0x0B] = b
    c[0x04], c[0x02], c[0x00], c[0x07], c[0x08], c[0x09] = h, mi, s, d, mo, y
    c[0x0D] = 0x80 if valid else 0
    fix_sums(c)
    m = Machine(img, syms, c, ram_kb=640)
    cs, ip = m.boot(end)
    assert (cs, ip) == (0xF000, syms['post_setup_hook'])
    return m

def tm(m):
    r = m.int(0x1A, ax=0x0200); return f"{r['cx']:04X}{r['dx'] >> 8:02X}"
def dt(m):
    r = m.int(0x1A, ax=0x0400); return f"{r['cx']:04X}{r['dx']:04X}"

m = boot(0x02, 0x13, 0x45, 0x07, 5, 0x10, 0x26)
check('T1 BCD/24h: INT 1Ah time + date', tm(m) == '134507' and dt(m) == '20261005', f'{tm(m)} {dt(m)}')
m = boot(0x06, 13, 45, 7, 5, 10, 26)
check('T2 binary/24h: INT 1Ah time + date as BCD', tm(m) == '134507' and dt(m) == '20261005', f'{tm(m)} {dt(m)}')
m = boot(0x00, 0x81, 0x45, 0x07)
check('T3 BCD/12h 1 PM -> 13', tm(m) == '134507', tm(m))
m = boot(0x04, 0x8C, 45, 7)
check('T4 binary/12h 12 PM -> 12', tm(m) == '124507', tm(m))
m = boot(0x04, 0x0C, 45, 7)
check('T5 binary/12h 12 AM -> 00', tm(m) == '004507', tm(m))
# Setup path: cmos_load normalises to BCD/24h, rtc_write converts back into the RTC's own format
for b, h, mi, want, name in ((0x06, 13, 45, 0x17, 'binary/24h'), (0x00, 0x81, 0x45, 0x91, 'BCD/12h')):
    m = boot(b, h, mi, 7, *((5, 10, 26) if b == 6 else (5, 0x10, 0x26)))
    m.call('cmos_load')
    sh = m.mem(0x800, 12)
    ok1 = sh[4] == 0x13 and sh[2] == 0x45 and sh[0] == 0x07 and sh[7] == 5 and sh[8] == 0x10 and sh[9] == 0x26
    m.uc.mem_write(0x800 + 4, bytes([0x23]))
    m.call('rtc_write')
    check(f'T6 Setup shadow normalised + write-back, {name}', ok1 and m.cmos[4] == want and m.cmos[0x0B] == b and m.cmos[2] == mi,
          f'shadow={sh.hex()} rtc hour={m.cmos[4]:02X} min={m.cmos[2]:02X} B={m.cmos[0x0B]:02X}')
# cold init with invalid RTC: status B = BCD + 24 h; valid RTC keeps its mode
m = boot(0x06, 0, 0, 0, valid=False)
check('T7 invalid RTC: status B set to BCD+24h (02h), clock reset', m.cmos[0x0B] == 0x02 and m.cmos[0x09] == 0x26, f'B={m.cmos[0x0B]:02X} yr={m.cmos[9]:02X}')
m = boot(0x06, 13, 45, 7)
check('T8 valid RTC: binary mode kept at POST', m.cmos[0x0B] == 0x06, f'B={m.cmos[0x0B]:02X}')

# ---- PB686 8042 output port: A20 writes must preserve bit 2 (CPU speed line); a constant write would force it
def outport_run(board, bit2):
    im, sy = build(('-DBUG_IGNORE_DM',) if False else (), board=board)
    e = 0xF0000 + sy['post_setup_hook']
    c = bytearray(cmos_default())
    c[0x34] = bit2                                     # M15 A1 (D77): POST now applies the SAVED speed (CMOS 34h bit 0) to the port, so the saved speed here is the port's: on a real PB686 the two agree
    m = Machine(im, sy, c, ram_kb=2048)
    m.kbc_out = 0x49 | (bit2 << 2)                     # bit 0 set (reset line high), bit 2 as given
    cs, ip = m.boot(e)
    ext = m.cmos[0x31] << 8 | m.cmos[0x30]
    return m.out_written, ext, (cs, ip) == (0xF000, sy['post_setup_hook'])
for bit2 in (0, 1):
    w, ext, ok = outport_run('pb686', bit2)
    check(f'K1 pb686: A20 writes keep output-port bit 2 = {bit2}', ok and ext == 1024 and len(w) >= 2 and all((v >> 2 & 1) == bit2 for v in w) and any(v & 2 for v in w) and any(not v & 2 for v in w),
          f'writes={[hex(v) for v in w]} ext={ext}')
w, ext, ok = outport_run('86box-neat', 0)
check('K2 RED-by-construction: the constant-write NEAT build forces bit 2 = 1 on a bit-2-clear port (must be what K1 forbids)', any((v >> 2 & 1) for v in w), f'writes={[hex(v) for v in w]}')
# ---- PB686 CMOS belongs to Phoenix: valid standard range + no Atlas signature must not be 'defaulted'
for board, want_keep in (('pb686', True), ('86box-neat', False)):
    im, sy = build(('-DM17_NO_S2MARK',), board=board)      # M17 S2 (D128): after a development save 38h is A3h, an M17 expectation that tests/test_m17_s2.py owns; this suite keeps the M16 configuration of S2 (D124)
    c = cmos_default(); c[0x34] = 1; c[0x33] = 0x5A; c[0x12] = 0x00; c[0x10] = 0x40; c[0x3A] = 7
    fix_sums(c); c[0x38] = 0                              # standard checksum valid, Atlas signature absent
    m = Machine(im, sy, c, ram_kb=640)
    m.boot(0xF0000 + sy['post_setup_hook'])
    kept = m.cmos[0x34] == 1 and m.cmos[0x33] == 0x5A and m.cmos[0x10] == 0x40 and m.cmos[0x12] == 0
    check(f'K3 {board}: foreign CMOS {"kept" if want_keep else "wiped (defaults path, as before)"}; Atlas range initialised; sums valid',
          kept == want_keep and m.cmos[0x38] == 0xA2 and sums_ok(m.cmos), f'34h={m.cmos[0x34]:02X} 33h={m.cmos[0x33]:02X} 10h={m.cmos[0x10]:02X} 38h={m.cmos[0x38]:02X}')
sys.exit(1 if fails else 0)
