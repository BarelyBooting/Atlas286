# SPDX-License-Identifier: MIT
"""0.96: the ROM monitor on COM1 and console redirection are not in the images (the owner's decision, 2026-12-31). -DATLAS_MONITOR puts both back.  Unicorn (U).

    python tests/test_m20_nomon.py            (builds pb686 and 86box-neat, each without and with -DATLAS_MONITOR)

  N1  the default image holds no monitor string: the strings are derived from the source (every quoted text that only a -DATLAS_MONITOR build assembles,
      and every help line of a `has=ATLAS_MONITOR` record), and the handshake and banner by name
  N2  bytes arriving on COM1 during POST (before reset, and after the Setup window, where the break-in window was) change nothing: the same COM1 text, screen,
      keyboard ring and CMOS as with a silent line; nothing echoed
  N3  at a DOS-like INT 16h wait the same bytes give no key (AH=01h says empty, AH=00h keeps waiting), INT 10h AH=0Eh sends nothing to COM1; a key in the ring
      still arrives
  N4  CMOS 3Dh bits 0 and 1 in all four combinations: POST, INT 10h and INT 16h do the same, and POST leaves the two bits as they were
  N5  Setup saving another setting keeps the two bits, with both checksums right
  N6  the POST text on COM1 equals that of the -DATLAS_MONITOR build, byte for byte
  RED N1, N2, N3 and N4 on the -DATLAS_MONITOR build must each fail"""
import sys, re, pathlib
sys.path.insert(0, 'tests')
from harness import *
from priv import PH
from setupnav import SetupNav
import test_setup as TS
from test_m11_serial import Uart, M11
import mkhelp, uxpbranch

ROOT = pathlib.Path(__file__).resolve().parent.parent
BOARDS = ('pb686', '86box-neat')
FEED = b'ATLAS!sum\rboot\rdir\r'      # the handshake, a monitor command, leave the monitor, and then what a DOS user might send
tally = {'PASS': 0, 'FAIL': 0}


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:600], flush=True)


def red(name, ok, msg=''):
    """ok = what the check returned on the -DATLAS_MONITOR build: it must not hold there"""
    tally['FAIL' if ok else 'PASS'] += 1
    print('FAIL RED' if ok else 'PASS RED', name, '| on the monitor build:', str(msg)[:400], flush=True)


# ---------------------------------------------------------------------------------------------------- N1
def monitor_strings():
    """every quoted text of 8 characters or more that src/core/serial.asm assembles only with ATLAS_MONITOR, and the help lines of the gated records"""
    src = (ROOT / 'src/core/serial.asm').read_text(encoding='utf-8')

    def texts(v095):
        out = []
        for ln, on in uxpbranch.active_lines(src, False, v095=v095):
            if on:
                out += re.findall(r"'([^']{8,})'", ln.split(';')[0])
        return out
    base = set(texts(set()))
    code = {t for t in texts({'ATLAS_MONITOR'}) if t not in base}
    with_, without = set(), set()
    for r in mkhelp.parse_help((ROOT / 'src/setup/help.txt').read_text(encoding='utf-8')):
        (with_ if r.get('has', {}).get('ATLAS_MONITOR') else without).update(t for _, t in r['lines'] if '{' not in t)
    return code, with_ - without                                       # a line both forms of a record have is not a monitor line


def strings(img):
    """-> (ok, what is in the image)"""
    code, helps = monitor_strings()
    assert len(code) >= 10 and len(helps) >= 4, 'the populations: %d code texts, %d help lines' % (len(code), len(helps))
    plain = mkhelp.expand(bytes(img))
    named = [t for t in ('ATLAS!', 'Atlas monitor', 'help for commands', 'ROM monitor', 'Console redirection') if t.encode() in plain]
    # the monitor's own strings stand in the ROM as written; only the help texts are packed (in expanded bytes short code words appear by chance)
    found = sorted([t for t in code if t.encode('latin1') in bytes(img)] + [t for t in helps if t.encode('latin1') in plain])
    return not named and not found, 'named %s; %d of %d source texts: %s' % (named, len(found), len(code | helps), found[:4])


# ---------------------------------------------------------------------------------------------------- a run
def post(img, syms, bits=0, feed=b''):
    """one cold POST to INT 19h with 3Dh bits 1-0 = bits; `feed` arrives on COM1 before reset and again after the Setup window"""
    c = cmos_default(); c[0x3D] = (c[0x3D] & ~3) | bits; fix_sums(c)
    u = Uart(0x3F8, '16550')
    m = M11(img, syms, c, ram_kb=640, uarts=[u])
    m.u, m.c = u, c
    u.rx[:] = list(feed)
    m.add_card(0x3D4)
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], b'\xC3')
    at = 0xF0000 + syms['post_setup_hook']
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, a, s, d: u.rx.extend(feed), None, at, at)
    cs, ip = m.boot(0xF0000 + syms['int19'], max_insn=60_000_000)
    assert (cs, ip) == (0xF000, syms['int19']), 'POST stopped at %04X:%04X with bits %d, feed %r' % (cs, ip, bits, feed)
    return m


def seen(m):
    """everything a user could see of that POST"""
    return dict(com=bytes(m.u.tx), screen=m.mem(0xB8000, 4000), ring=m.mem(0x41A, 4) + m.mem(0x41E, 32), cmos=bytes(m.c[0x0E:0x3D]) + bytes(m.c[0x40:]),
                con_red=m.mem(PH('CON_RED'), 1))


def differs(a, b):
    return [k for k in a if a[k] != b[k]]


def runtime(m):
    """a DOS-like wait with bytes waiting on COM1 -> (what happened, ok)"""
    u = m.u
    u.tx.clear(); u.rx[:] = list(b'hello\r')
    before = m.mem(0x41A, 4)
    r = m.int(0x16, ax=0x0100)
    empty = bool(r['fl'] & 0x40)
    m.int(0x16, ax=0x0000, max_insn=300_000)
    waiting = m.uc.reg_read(UC_X86_REG_EIP) != m.stub
    unread, ring = bytes(u.rx), m.mem(0x41A, 4)
    m.int(0x10, ax=0x0E5A, bx=7)
    out = bytes(u.tx)
    head = int.from_bytes(m.mem(0x41A, 2), 'little')      # a key put in the ring arrives: the wait does work
    m.uc.mem_write(0x400 + head, (0x1E61).to_bytes(2, 'little'))
    nxt = head + 2 if head + 2 < 0x3E else 0x1E
    m.uc.mem_write(0x41C, nxt.to_bytes(2, 'little'))
    k = m.int(0x16, ax=0x0000, max_insn=300_000)
    ok = empty and waiting and unread == b'hello\r' and ring == before and out == b'' and k['ax'] == 0x1E61
    return dict(empty=empty, waiting=waiting, unread=unread, out=out, key=k['ax']), ok


def quiet_line(img, syms):
    a, b = seen(post(img, syms)), seen(post(img, syms, feed=FEED))
    d = differs(a, b)
    return not d, 'differs with bytes on COM1: %s; COM1 %d / %d bytes' % (d, len(a['com']), len(b['com']))


def dos_wait(img, syms):
    what, ok = runtime(post(img, syms))
    return ok, what


def four(img, syms):
    got, bad = {}, []
    for bits in range(4):
        m = post(img, syms, bits, FEED)
        s = seen(m)
        kept = m.c[0x3D] & 3 == bits and sums_ok(m.c)
        what, ok = runtime(m)
        s.update(runtime=what, screen2=m.mem(0xB8000, 4000))
        got[bits] = s
        if not kept: bad.append('bits %d: 3Dh now %02X, sums %s' % (bits, m.c[0x3D], sums_ok(m.c)))
        if not ok: bad.append('bits %d: runtime %s' % (bits, what))
    bad += ['bits %d differ from 0 in %s' % (b, differs(got[0], got[b])) for b in (1, 2, 3) if differs(got[0], got[b])]
    return not bad, bad[:5] or 'all four alike'


def saves(img, syms, board):
    """Setup: floppy A: changed, F10: bits 1-0 of 3Dh as they were"""
    bad = []
    for bits in range(4):
        c = cmos_default(); c[0x3D] = (c[0x3D] & ~3) | bits; fix_sums(c)
        old = c[0x3D]
        _m, out = TS.run(img, syms, c, SetupNav(board).keys('Floppy A: drive type') + [TS.RT] + TS.SAVE)
        if not (out == 'save-reset' and c[0x3D] == old and sums_ok(c)):
            bad.append('bits %d: %s, 3Dh %02X -> %02X, sums %s' % (bits, out, old, c[0x3D], sums_ok(c)))
    return not bad, bad or 'kept in all four'


def main():
    for board in BOARDS:
        img, syms = build((), board=board)
        mimg, msyms = build(('-DATLAS_MONITOR',), board=board)
        check('N1 [%s] the default image holds no monitor string' % board, *strings(img))
        check('N2 [%s] bytes arriving on COM1 during POST change nothing' % board, *quiet_line(img, syms))
        check('N3 [%s] bytes on COM1 at an INT 16h wait give no key, INT 10h sends nothing' % board, *dos_wait(img, syms))
        check('N4 [%s] 3Dh bits 0 and 1, all four combinations: the same POST, INT 10h and INT 16h, the bits kept' % board, *four(img, syms))
        check('N5 [%s] Setup saving another setting keeps 3Dh bits 0 and 1' % board, *saves(img, syms, board))
        a, b = bytes(post(img, syms).u.tx), bytes(post(mimg, msyms).u.tx)
        i = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
        check('N6 [%s] the POST text on COM1 equals that of the -DATLAS_MONITOR build' % board, a == b and b'Atlas 286 BIOS v' in a and b'Conventional memory' in a,
              '%d and %d bytes%s' % (len(a), len(b), '' if a == b else ', first difference at %d: %r / %r' % (i, a[max(0, i - 20):i + 20], b[max(0, i - 20):i + 20])))
        red('N1 [%s]' % board, *strings(mimg))
        red('N2 [%s]' % board, *quiet_line(mimg, msyms))
        red('N3 [%s]' % board, *dos_wait_redirect(mimg, msyms))
        red('N4 [%s]' % board, *four(mimg, msyms))
    build((), board='pb686')                                            # leave the shipped form's test image last
    print('%d passed, %d failed' % (tally['PASS'], tally['FAIL']))
    return 1 if tally['FAIL'] else 0


def dos_wait_redirect(img, syms):
    """N3 on a machine whose settings have redirection on: the monitor build hands COM1's bytes to DOS"""
    what, ok = runtime(post(img, syms, bits=2))
    return ok, what


if __name__ == '__main__':
    sys.exit(main())
