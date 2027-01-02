# SPDX-License-Identifier: MIT
"""The console redirection hint: bit 0 of the RAM home 40:12 (src/core/priv.inc, RED_HINT; v0.95).
Evidence U (Unicorn): a model of the CPU, RAM, a 16550 and the CMOS ports; no timing; NOT iron, NOT 86Box.
    python tests/test_m19_redhint.py [--all | board ...]      exit 0 all PASS, 1 a FAIL (or a RED not caught), 2 COULD-NOT-RUN only

THE RULE.  Bit 0 clear = redirection is off, nothing is looked up. Bit 0 set = ask the private block through the checked look-up. So a program that writes
junk to 40:12 can end a redirection, never start one. The built-in video flag (VID_BI) is not in 40:12: INT 10h still looks it up.

ROWS, with --all on every board whose build has the locator (about a minute each). Without it, on one board of each kind: smaller locator (ATLAS_BASE_PACKED) or not:
  K1  POST: every write to 40:12 from reset to INT 19h, cold with FFh in it at power-on. At ser_init it holds the code alone, at INT 19h the code + (redirection on)
  K2  before the block exists: 40:12 = FFh at power-on, redirection off, serial mirror off: POST sends nothing to COM1
  K3  redirection on: INT 10h AH=0Eh sends the character, INT 16h AH=00h returns the byte of COM1. Off: neither, and INT 16h AH=01h makes no look-up
  K4  a machine with redirection on gets no CMOS-W line (checkpoint DFh), which compares the code in 40:12 with CMOS 3Bh
  K5  Ctrl+Alt+Del with the setting changed, on to off and off to on, and with FFh in 40:12: the flag follows the setting
  K6  all 256 values of 40:12 (so 00h, FFh and every single bit), redirection on and off, COM1 there and not there, built-in video on and off: INT 16h AH=01h
      and INT 10h AH=0Eh return; COM1's ports are used only with COM1 there, redirection really on and the byte as POST left it; the built-in video code
      runs exactly when VID_BI is 1 and the byte has the right code and no junk outside bit 0
REDS: -DBUG_RED_TRUST (a set hint believed without the look-up) fails K6; -DBUG_RED_NOHINT fails K3 and K5; -DBUG_RED_OLDMASK fails K3 and, for the built-in video, K6; -DBUG_RED_CMOSCMP fails K4 on the boards that
make the comparison; -DM19_NO_REDHINT fails K3's look-up count; a hint planted before ser_init fails K1."""
import sys, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'tests')]
boards_asked, sys.argv = sys.argv[1:], sys.argv[:1]
MON = ('-DATLAS_MONITOR',)      # 0.96: console redirection, the thing this suite tests, is a build option; every image here has it
import test_m19_privloc as V
from test_m19_privloc import *
from priv import PH
_t = (ROOT / 'tests/test_m7.py').read_text(encoding='utf-8')
exec(_t[_t.index('class Uart:'):_t.index('class M7(')])
HOME, COM = 0x412, range(0x3F8, 0x400)
SINGLE = [0x00, 0xFF] + [1 << i for i in range(8)]


class RM(PM):
    u = None
    ser, cp = 0, ()
    def _in(self, uc, port, size, ud):
        if port in COM:
            self.ser += 1
            u, r = self.u, port - 0x3F8
            if u is None: return 0xFF
            if u.r[3] & 0x80 and r < 2: return u.dll if r == 0 else u.dlm
            if r == 0: return u.rx.pop(0) if u.rx else 0
            if r == 2: return 0xC1 if u.fcr & 1 else 0x01
            if r == 5: return 0x60 | (1 if u.rx else 0)
            if r == 6: return 0xB0
            return u.r.get(r, 0)
        return super()._in(uc, port, size, ud)
    def _out(self, uc, port, size, val, ud):
        if port == 0x80: self.cp += (val & 255,)
        if port in COM:
            self.ser += 1
            u, r, val = self.u, port - 0x3F8, val & 255
            if u is None: return
            if u.r[3] & 0x80 and r < 2:
                if r == 0: u.dll = val
                else: u.dlm = val
            elif r == 0: u.tx.append(val)
            elif r == 2: u.fcr = val
            else: u.r[r] = val
            return
        return super()._out(uc, port, size, val, ud)


def setting(c, red):
    c[0x3D] = c[0x3D] & ~2 | (2 if red else 0); fix_sums(c)


def start(img, syms, red, com1=True, mirror=True, plant=False):
    c = cmos_default(); c[0x3C] = 0 if mirror else 5; setting(c, red)
    m = RM(img, syms, c, ram_kb=1024)
    m.u = Uart(0x3F8) if com1 else None
    for n in [n for n in ('mon_window', 'post_setup_hook') if n in syms]: m.uc.mem_write(0xF0000 + syms[n], b'\xC3')
    m.add_card(0x3D4)
    m.uc.mem_write(HOME, b'\xFF')                                        # power-on junk
    m.at_ser, m.look, m.c1 = [], 0, 0
    a = 0xF0000 + syms['ser_init']
    def at(uc, ad, sz, ud):
        if plant: uc.mem_write(HOME, bytes([uc.mem_read(HOME, 1)[0] | 1]))
        m.at_ser.append(uc.mem_read(HOME, 1)[0])
    m.uc.hook_add(UC_HOOK_CODE, at, None, a, a)
    p = 0xF0000 + syms.get('priv_loc.find', syms['priv_loc'])
    m.uc.hook_add(UC_HOOK_CODE, lambda *x: setattr(m, 'look', m.look + 1), None, p, p)
    p = 0xF0000 + syms['c1_tty']
    m.uc.hook_add(UC_HOOK_CODE, lambda *x: setattr(m, 'c1', m.c1 + 1), None, p, p)
    post_on(m, syms)
    return m


def post_on(m, syms):
    m.at_ser.clear(); m.cp = ()
    cs, ip = m.boot(0xF0000 + syms['int19'], max_insn=12_000_000, max_resets=6)
    if (cs, ip) != (0xF000, syms['int19']): raise RuntimeError('POST stopped at %04X:%04X' % (cs, ip))
    m.good = m.mem(HOME, 1)[0] & 0x70


def io(m, irq_ax, n):
    m.ser = m.look = m.c1 = 0
    m.uc.reg_write(UC_X86_REG_EFLAGS, 2)
    try: go(m, n, max_insn=400_000, ax=irq_ax, bx=7)
    except UcError as e:
        if ret_ok(m): return ''                # after cad() Unicorn reports an invalid instruction AT the return stub (FFh bytes, or a HLT put there): the call came back
        return '%s at %04X:%04X' % (e, m.uc.reg_read(UC_X86_REG_CS), m.uc.reg_read(UC_X86_REG_EIP))
    return '' if ret_ok(m) else 'did not return'


def k1(img, syms, plant=False):
    out = []
    for red in (0, 1):
        m = start(img, syms, red, plant=plant)
        end = m.mem(HOME, 1)[0]
        ok = m.good and m.at_ser == [m.good] and end == m.good | red and m.mem(PH('CON_RED'), 1)[0] == red
        out.append((ok, 'redirection %d: at ser_init %s, at INT 19h %02X' % (red, ['%02X' % x for x in m.at_ser], end)))
    return out


def k2(img, syms):
    m = start(img, syms, 0, mirror=False)
    return [(not m.u.tx, 'sent %d bytes: %r' % (len(m.u.tx), bytes(m.u.tx[:20])))]


def k3(img, syms):
    out = []
    for red in (0, 1):
        m = start(img, syms, red); m.u.tx.clear()
        e = io(m, 0x0E5A, 0x10); tx = bytes(m.u.tx)
        m.u.rx[:] = [ord('q')]
        e2 = io(m, 0x0100, 0x16); look = m.look
        z = m.uc.reg_read(UC_X86_REG_AX) & 0xFF
        if red: ok = not e and not e2 and tx == b'Z' and z == ord('q')
        else: ok = not e and not e2 and tx == b'' and len(m.u.rx) == 1 and look == 0
        out.append((ok, 'redirection %d: COM1 got %r, INT 16h AH=01h: AL=%02X, %d look-ups %s' % (red, tx, z, look, e + e2)))
    return out


def k4(img, syms):
    m = start(img, syms, 1)
    return [(0xDF not in m.cp and len(m.cp) > 10, '%d checkpoints, DFh %s' % (len(m.cp), 0xDF in m.cp))]


def k5(img, syms):
    out = []
    for was in (1, 0):
        m = start(img, syms, was)
        setting(m.cmos, 1 - was)
        m.uc.mem_write(HOME, b'\xFF')
        if not cad(m, syms):
            out.append((False, 'Ctrl+Alt+Del did not reach the reset entry')); continue
        post_on(m, syms); m.u.tx.clear()
        end = m.mem(HOME, 1)[0]
        e = io(m, 0x0E5A, 0x10)
        out.append((not e and end == m.good | (1 - was) and m.at_ser == [m.good] and bytes(m.u.tx) == (b'' if was else b'Z') ,
                    'redirection %d -> %d: 40:12 %02X, COM1 got %r %s' % (was, 1 - was, end, bytes(m.u.tx), e)))
    return out


def k6(img, syms, values=range(256), reds=(0, 1)):
    out = []
    for red in reds:
        for com1 in (True, False):
            m = start(img, syms, red, com1=com1)
            nul, blk = 0xF0000 + syms['priv_null'], PRIV_PHYS_640
            areas = ((0, 0x600), (blk, 0x400), (nul, 0x160), (0xB8000, 4000))
            vals = set(values) | {m.good, m.good | 1}
            for vid in (1, 0):
                m.uc.mem_write(PH('VID_BI'), bytes([vid]))
                keep = [(a, m.mem(a, n)) for a, n in areas]
                bad, sent, drew = [], 0, 0
                for v in sorted(vals):
                    want_ser = bool(com1 and red and v == m.good | 1)
                    want_c1 = bool(vid and v & 0xFE == m.good)
                    for n, ax in ((0x16, 0x0100), (0x10, 0x0E5A)):
                        for a, d in keep: m.uc.mem_write(a, bytes(d))
                        m.uc.mem_write(HOME, bytes([v]))
                        e = io(m, ax, n)
                        sent += m.ser > 0; drew += m.c1
                        if e or (m.ser > 0) != want_ser or (n == 0x10 and bool(m.c1) != want_c1):
                            bad.append('%02X INT %02Xh: %s COM1 I/O %d, built-in %d' % (v, n, e, m.ser, m.c1))
                for a, d in keep: m.uc.mem_write(a, bytes(d))
                out.append((not bad and (sent == 2 if com1 and red else sent == 0) and drew == (2 if vid else 0),
                            'redirection %d, COM1 %s, VID_BI %d: %d values, COM1 used by %d calls, built-in text by %d; bad %d: %s'
                            % (red, 'there' if com1 else 'absent', vid, len(vals), sent, drew, len(bad), '; '.join(bad[:3]) or 'none')))
    return out


PRIV_PHYS_640 = 639 * 1024
NAMES = (('K1', k1, '40:12 through POST'), ('K2', k2, 'nothing sent before the block exists'), ('K3', k3, 'redirection on and off'), ('K4', k4, 'no false CMOS-W'),
         ('K5', k5, 'warm start'), ('K6', k6, 'every value of 40:12'))


def fails(f, *a, **k):
    try: r = f(*a, **k)
    except RuntimeError as e: return True, str(e)
    return any(not ok for ok, _ in r), '; '.join(t for ok, t in r if not ok)[:300] or 'nothing failed'


def main():
    every = [b for b in M.boards() if m19_basemem(b, ())]
    kinds = {}
    for b in every: kinds.setdefault(m19_topcode(b, ()), b)
    boards = every if boards_asked == ['--all'] else [b for b in every if b in boards_asked] if boards_asked else sorted(kinds.values())
    if not boards:
        print('COULD-NOT-RUN no board to test (empty population: refused, not a pass)'); return 2
    cmp_boards = 0
    for b in boards:
        img, syms = build(MON, board=b)
        for n, f, what in NAMES:
            try: rows = f(img, syms)
            except RuntimeError as e: rows = [(False, str(e))]
            for ok, t in rows: check('%s %s %s' % (n, b, what), ok, t)
        r, t = fails(k1, img, syms, plant=True); check('RED K1 %s: a hint set before ser_init is seen' % b, r, t)
        for d, f, n, kw in (('BUG_RED_TRUST', k6, 'K6', dict(values=SINGLE)), ('BUG_RED_NOHINT', k3, 'K3', {}), ('BUG_RED_NOHINT', k5, 'K5', {}),
                            ('BUG_RED_OLDMASK', k3, 'K3', {}), ('BUG_RED_OLDMASK', k6, 'K6', dict(values=SINGLE, reds=(0,))),
                            ('M19_NO_REDHINT', k3, 'K3', {}), ('BUG_RED_CMOSCMP', k4, 'K4', {})):
            i2, s2 = build(MON + ('-D' + d,), board=b)
            if d == 'BUG_RED_CMOSCMP':
                if not (m19_topcode(b, ()) and 'cmos_vfy' in s2): print('NOT-APPLICABLE RED %s %s: this board does not make the comparison' % (d, b)); continue
                cmp_boards += 1
            r, t = fails(f, i2, s2, **kw); check('RED %s %s: fails %s' % (d, b, n), r, t)
        build((), board=b)                                                # leave the shipped form's test image in build/
    if not boards_asked or boards_asked == ['--all']: check('RED BUG_RED_CMOSCMP was tried on at least one board', cmp_boards > 0, cmp_boards)
    print('%d passed, %d failed, on %d boards' % (V.tally['PASS'], V.tally['FAIL'], len(boards)))
    return 1 if V.tally['FAIL'] else 0


if __name__ == '__main__':
    sys.exit(main())
