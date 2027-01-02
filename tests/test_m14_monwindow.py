# SPDX-License-Identifier: MIT
"""M14 T3 (M13 roadmap C1.9): the mon_window CMOS gate (3Dh bit 0, 1 = ROM monitor Off) driven BOTH ways, Unicorn only, no ROM change.
External source: none; the expected behaviour is Atlas's own design (D37: Setup "Monitor = Off" keeps the serial break-in closed).  Grade: MEASURED in the model, NOT MEASURED on iron.
Instrument: the M11 UART model (tests/test_m11_serial.py).  Driven both ways means: gate bit 0 clear + the handshake -> the monitor answers; bit 0 set + the same bytes -> nothing
is sent and the receive bytes are not consumed.  The guard is shown able to fail by two in-memory mutants of the built image, found by searching the bytes at mon_window
(never by a typed offset): the gate branch removed (monitor can no longer be closed) and the gate branch inverted (closed when it should be open).
Usage: python tests/test_m14_monwindow.py"""
import sys, re, pathlib
sys.path.insert(0, 'tests')
from harness import *
import test_m11_serial as S

fails = 0
def check(name, ok, msg=''):
    global fails
    fails += not ok
    print('PASS' if ok else 'FAIL', name, '|', msg)

PROBE = b'ATLAS!sum\rboot\r'     # the handshake, a read-only command whose answer is easy to recognise, then boot to leave the monitor
GATE = bytes([0xB0, 0x3D])        # mov al, 3Dh ; call cmos_rd ; test al, 1 ; jnz .out


def gate_site(img, syms):
    """-> offset (in the image) of the opcode of the `jnz .out` that follows `test al, 1` after the CMOS 3Dh read inside mon_window; searched, and required to be unique"""
    lo = syms['mon_window']; blk = bytes(img[lo:lo + 40])
    hits = [m.start() for m in re.finditer(re.escape(GATE) + rb'\xe8..\xa8\x01\x75.', blk, re.S)]
    assert len(hits) == 1, 'mon_window gate pattern not found exactly once: %s' % hits
    return lo + hits[0] + 7


def run_gate(img, syms, off, patch=None):
    """boot, set CMOS 3Dh bit 0 to `off`, feed the handshake, run mon_window; -> (text sent, receive bytes left, the CMOS 3Dh value the ROM saw)"""
    u = S.Uart(0x3F8, '8250')
    m = S.serial_boot(img, syms, [u])
    c = bytearray(m.cmos); c[0x3D] = (c[0x3D] & ~1) | (1 if off else 0); fix_sums(c); m.cmos[:] = c
    if patch:
        at, new = patch
        m.uc.mem_write(0xF0000 + at, new)
    u.tx.clear(); u.rx[:] = list(PROBE)
    try: m.call('mon_window', max_insn=40_000_000)
    except Exception as e: print('ERR', e)
    return bytes(u.tx).decode('latin1'), len(u.rx), m.cmos[0x3D]


def verdicts(img, syms, patch=None):
    on_t, on_left, on_c = run_gate(img, syms, False, patch)
    off_t, off_left, off_c = run_gate(img, syms, True, patch)
    entered = lambda t: re.search(r'sum F000:0000-FFFF', t) is not None
    return dict(on_ok=entered(on_t) and on_left < len(PROBE), off_ok=(not entered(off_t) and off_t == '' and off_left == len(PROBE)),
                seen=(on_c & 1, off_c & 1), on_tx=len(on_t), off_tx=len(off_t), off_left=off_left)


for board in ('pb686', '86box-neat'):
    img, syms = build(('-DATLAS_EXT_PROBE', '-DATLAS_MONITOR'), board=board)      # 0.96: the window is a build option
    at = gate_site(img, syms)
    v = verdicts(img, syms)
    check('T3a [%s] gate bit 0 clear: the handshake opens the monitor (`sum` answered)' % board, v['on_ok'] and v['seen'][0] == 0, str(v))
    check('T3b [%s] gate bit 0 set (Monitor Off): the same bytes send nothing and none of them is consumed' % board, v['off_ok'] and v['seen'][1] == 1, str(v))
    jnz = img[at]
    vm = verdicts(img, syms, (at, bytes([0x90, 0x90])))
    check('T3c [%s] RED mutant, gate branch removed (jnz -> nop nop): the Off case is caught (monitor opens although Off), the On case still passes' % board, vm['on_ok'] and not vm['off_ok'], str(vm))
    vi = verdicts(img, syms, (at, bytes([0x74])))
    check('T3d [%s] RED mutant, gate branch inverted (jnz -> jz): both cases are caught' % board, not vi['on_ok'] and not vi['off_ok'], str(vi))
    check('T3e [%s] the patched byte really was the gate branch (jnz = 75h)' % board, jnz == 0x75, hex(jnz))

# M17 (test review 2026-10-21, C top 5 #4; iron: docs/M15-IRON-2026-10-18.md item 9, "3Dh = 40h, ROM monitor ON under the release ROM", limitation S2).
# T4: the release defaults end to end: POST on a CMOS it must initialise, then the same handshake at mon_window. Built as the M11b release FIXTURE
# (-DRELEASE_BUILD through the harness, which also defines ATLAS_EXT_PROBE; the shipped release image has no EXT_PROBE, so this is the release DEFAULTS, not the
# shipped bytes). Evidence U (Unicorn), NOT iron.
def post_then_window(img, syms, cmos):
    u = S.Uart(0x3F8, '8250')
    m = S.M11(img, syms, cmos, ram_kb=640, uarts=[u])
    m.boot(0xF0000 + syms['post_setup_hook'])
    after = m.cmos[0x3D]
    u.tx.clear(); u.rx[:] = list(PROBE)
    try: m.call('mon_window', max_insn=40_000_000)
    except Exception as e: print('ERR', e)
    t = bytes(u.tx).decode('latin1')
    return after, re.search(r'sum F000:0000-FFFF', t) is not None, len(u.rx)

for board in ('pb686', '86box-neat'):
    for tag, defs, want_off in (('release fixture', ('-DRELEASE_BUILD',), True), ('development', (), False)):
        img, syms = build(defs + ('-DATLAS_MONITOR',), board=board)
        bad = cmos_default(checksum=False); bad[0x3D] = 0x40           # a bad standard checksum: POST loads the defaults (3Dh included)
        c3d, entered, left = post_then_window(img, syms, bad)
        check('T4a [%s] %s build: POST with a bad CMOS checksum leaves 3Dh bit 0 = %d and the handshake %s the monitor' % (board, tag, int(want_off), 'does not open' if want_off else 'opens'),
              (c3d & 1) == int(want_off) and entered == (not want_off), '3Dh=%02X entered=%s rx left=%d' % (c3d, entered, left))
        if board == 'pb686':                                            # foreign CMOS: standard range valid, Atlas range absent -> only 38h-3Dh initialised
            ca = cmos_default()
            for r in range(0x38, 0x40): ca[r] = 0
            ca[0x3D] = 0x40
            c3d, entered, left = post_then_window(img, syms, ca)
            check('T4b [%s] %s build: POST that initialises only the Atlas range leaves 3Dh bit 0 = %d and the handshake %s the monitor' % (board, tag, int(want_off), 'does not open' if want_off else 'opens'),
                  (c3d & 1) == int(want_off) and entered == (not want_off), '3Dh=%02X entered=%s' % (c3d, entered))
    # the iron state: a CMOS a development build wrote (valid sums, 3Dh = 40h, bit 0 clear = monitor On) under the release defaults
    img, syms = build(('-DRELEASE_BUILD', '-DATLAS_MONITOR'), board=board)
    dev = cmos_default(); dev[0x3D] = 0x40; fix_sums(dev)
    c3d, entered, left = post_then_window(img, syms, dev)
    print('KNOWN [%s] S2 on the desk (model, not iron): release defaults, a valid CMOS last written by a development build (3Dh = 40h): POST keeps 3Dh = %02X and the '
          'handshake %s the monitor. Forcing it Off on such a CMOS is the open M17 item "release monitor default"; it needs a decision (which boots may override a '
          'valid saved setting), not taken here (<private work folder>).' % (board, c3d, 'opens' if entered else 'does not open'))
sys.exit(1 if fails else 0)
