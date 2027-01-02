# SPDX-License-Identifier: MIT
"""M15 B3 (D77 / D78: REPORT-ONLY IOCHK / parity fault localisation) under Unicorn (evidence U: a model of the CPU, of RAM and of port 61h; NOT iron, NOT 86Box).
Iron (corrected 2026-10-21): the PB686 has printed a B3 line once. At the IOCHK halt of the first HIMEM boot on 2026-10-18 (IRON-M15-E1, release candidate 68be871) the
M14 E1 line `NMI: 61h=44 re-armed=14 at 034B:0190 tick 00121730` was followed by `NMI: IOCHK, scan not localised` (<private work folder> lines 17-18),
one of the not-localised forms in docs/M15-B3-B5.md. docs/M15-IRON-2026-10-18.md quotes the first line, not the second. Nothing in this file ran on iron.
(Superseded 2026-10-21: "the PB686 has never produced an E1 report".)
Usage: python tests/test_m15_b3.py [GROUP ...]     groups L M R N (no argument: all; builds pb686, 86box-neat and every RED / fallback build itself; N needs HEAD committed)
Exit 1 if a good-build check fails or a RED build / the fallback image is NOT caught.

What B3 is (src/core/m9b.asm nmi_scan, behind M15_B3 = ATLAS_NMI_LOCALISE (the pb686 board profile; until M16 K0a it was ATLAS_PB686) and not -DM15_NO_B3; docs/M15-B3-B5.md): nmi_report (M14 E1) writes ONE line before the IOCHK halt. B3 adds a SECOND line, after it and before the
halt text: which latch fired in words, and a bounded read of every 64 KB block (conventional 0-9FFFFh, then extended up to CMOS 30h/31h through INT 15h 87h in 256-byte pieces) with NMI masked and the latches cleared and
both checks enabled before each read; the FIRST block whose read sets a latch is reported ("at 0x3000:0000 (block 3) +0C00h" or "at 0x110000 (block 17) +5400h" for extended memory), else "not localised". The halt is unchanged.
THE MODEL: tests/test_m14_e1.EM (B1M + an NMI line + a UART at 3F8h) plus: a PARITY latch (61h bit 7, set by a read in a fault range while 61h bit 2 is clear), the IOCHK latch (bit 6, bit 3 clear), the NMI line
LEVEL-sensitive (a latch that sets while port 70h bit 7 is clear raises NMI at once: a scan that does not mask NMI is taken, nested), 61h bits 1:0 reading back what was written, and CPU resets followed (INT 15h 87h returns through
the 8042 reset and the 09h shutdown path). Faults: a range of physical addresses; a read there sets the latch if the matching check is enabled; "once" = only the first read (an intermittent fault).

groups (each check on pb686; REDs are builds with a -DBUG_M15_B3_* switch, judged by the check named; every RED is also a model of a wrong implementation):
  L  localisation and the report line
    L1 IOCHK, fault in conventional block 3 at 0x30C00: the second line "NMI: IOCHK, scan at 0x3000:0000 (block 3) +0C00h" is on COM1 and the screen, after the M14 line and before the halt text   RED NOARM, SWAP, NOCAP-n/a
    L2 IOCHK, fault in extended memory (0x115400): "at 0x110000 (block 17) +5400h"
    L3 PARITY latch, parity fault in block 1: "NMI: PARITY, scan at 0x1000:0000 (block 1) +0000h"
    L4 both latches: "NMI: PARITY+IOCHK, scan at 0x5000:0000 (block 5) +0400h"
    L5 no latch set by any block: "NMI: IOCHK, scan not localised", no block named                                                                       RED CLAIM
    L6 the line is held (a card): "not localised (line held)", no block named                                                                           RED NOHELD
    L7 INT 15h 87h refused (A20 will not open): "not localised (87h AH=03 at block 16)", and POST-style halt reached (no hang)
    L8 an intermittent fault (only the first read sets the latch): the block is named, no sub-block offset
    L9 the halt is kept in every case above (checkpoint FBh, post_fatal reached, beeps path)                                                         RED CONTINUE
  M  mask, writes, bounds, restore
    M1 NMI is never taken again during the scan: exactly one NMI, in both paths (mirror on and no COM1), and a 70h write with bit 7 set precedes the first check enable of the scan                  RED NOMASK
    M2 61h as nmi_report left it (bits 2 and 3 set, speaker bits as found), NMI_FLG restored, port 70h BCh (COM1 path) or 0Dh (no COM1)                          RED NORESTORE
    M3 the scan writes no memory under test: every write between nmi_scan and the end is inside the stack, IVT 0:0-3, the BDA, or the private block                  RED WRITES
    M4 bounded: CMOS 30h/31h = FFFFh (garbage): at most 240 * 256 + 4 87h calls, the scan ends                                                         RED NOCAP
    M5 conventional memory is read in full: a fault in the LAST conventional byte (0x9FFFF) is found; and the extended top: a fault in the last sized byte is found
  R  fallbacks and the 86box-neat board: -DM15_NO_B3 (the M14 E1 line only, no second line), 86box-neat (no second line)
  N  byte identity (built from git exports, HEAD committed): 86box-neat equals the M14 baseline for every combination of -DM15_NO_A1 / -DM15_NO_B3; pb686 with BOTH switches equals it
"""
import sys, os, collections, bisect, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, 'tests')
from harness import *
from memmodel import B1M, cmos_b1
from screen import Screen, LOG
from priv import PH, PRIV_PHYS
from test_m13_iochk import NM, PROG
import test_m14_e1 as E1

tally = collections.Counter()
KIND = ['good']
def check(name, ok, msg=''):
    ok = bool(ok)
    if KIND[0] == 'good':
        tally['PASS' if ok else 'FAIL'] += 1
        print('PASS' if ok else 'FAIL', name, '|', str(msg)[:500])
    else:
        print('     (%s) %s' % ('holds' if ok else 'fails', name), '|', str(msg)[:260])
    return ok

BUILDS = {}
def B(defs=(), board='pb686'):
    board = {'neat': '86box-neat'}.get(board, board)
    k = (tuple(defs), board)
    if k not in BUILDS:
        BUILDS[k] = build(tuple(defs), board=board)
    return BUILDS[k]

XMAX_CALLS = 240 * 256 + 4          # the bound the source states: B3_XMAX blocks of 256 pieces, plus 4 for the narrowing

class SM(E1.EM):
    """see the module docstring"""
    WINDOWS = NM.WINDOWS + ((0xF0000, 0xFFFFF),)
    def __init__(self, *a, **k):
        self.plat, self.sp, self.fault, self.nmask, self.log = False, 0, None, True, []
        self.in_scan, self.wr_bad, self.fired = False, [], 0
        super().__init__(*a, **k)
    def _in(self, uc, port, size, ud):
        if port == 0x61:
            return (0x40 if self.latch else 0) | (0x80 if self.plat else 0) | self.sp
        return super()._in(uc, port, size, ud)
    def _out(self, uc, port, size, val, ud):
        val &= 255
        if port == 0x61:
            self.log.append(('61', val, self.in_scan))
            if val & 4: self.plat = False
        if port == 0x70:
            self.log.append(('70', val, self.in_scan))
            self.nmask = bool(val & 0x80)
        super()._out(uc, port, size, val, ud)
        if port == 0x70 and not val & 0x80 and self.plat and not self.p61w & 4:
            self.nmi_pending = True
        if port == 0x61:
            self.sp = val & 3                                    # bits 1:0 read back
    def on_read(self, uc, access, addr, size, value, ud):
        f = self.fault
        if not f or not f['lo'] <= addr < f['hi']: return
        if f.get('once') and self.fired: return
        hit = False
        if f['kind'] == 'io' and not self.p61w & 8: self.latch = hit = True
        if f['kind'] == 'par' and not self.p61w & 4: self.plat = hit = True
        if hit:
            self.fired += 1
            if not self.nmask: self.nmi_pending = True           # the NMI line is level: a latch that sets with NMI unmasked is taken at the next instruction

def allowed_write(a):
    return a < 4 or 0x300 <= a < 0x500 or PRIV_PHYS <= a < 0xA0000     # IVT 0:0-3 (a20_test), the NMI stack, the BDA, the private block

def run(defs=(), board='pb686', fault=None, held=False, com=True, rate=0, init='io', ram_kb=1280, ext_kb=None, a20_closed=False, sp=0, abort_calls=None):
    img, syms = B(defs, board)
    c = cmos_b1(False)
    c[0x3C] = rate
    fix_sums(c)
    m = SM(img, syms, c, latch0=False, ram_kb=ram_kb)
    m.com_present = com
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    m.add_card(0x3D4)
    fin = 0xF0000 + syms['int19']
    cs, ip = m.boot(fin, max_insn=150_000_000, max_resets=40)
    m.reached = (cs << 4) + ip == fin
    m.tx.clear(); m.uart_io = 0; m.p80.clear(); m.log.clear()
    m.syms = syms
    if ext_kb is not None:
        m.cmos[0x30], m.cmos[0x31] = ext_kb & 255, ext_kb >> 8
    m.uc.mem_write(0x46C, E1.TICKS.to_bytes(4, 'little'))
    m.latch, m.plat, m.line = init in ('io', 'both'), init in ('par', 'both'), held
    if init in ('par', 'both'): m.p61w &= ~4                    # parity armed: the Setup option (3Dh bit 7) with a clean cold boot
    m.sp = sp
    m.fault = fault
    if a20_closed:
        m.a20, m.a20_mode = False, 'closed'
    m.wr_calls0 = m.resets
    scan_a, scan_z = 0xF0000 + syms.get('nmi_scan', -1), 0xF0000 + syms['post_say']
    def enter(uc, a, s, ud): m.in_scan, m.calls_start = True, m.resets
    def leave(uc, a, s, ud):
        if m.in_scan: m.in_scan, m.calls_end = False, m.resets
    m.in_scan, m.calls_start, m.calls_end = False, None, None
    if 'nmi_scan' in syms: m.uc.hook_add(UC_HOOK_CODE, enter, None, scan_a, scan_a)
    m.uc.hook_add(UC_HOOK_CODE, leave, None, scan_z, scan_z)
    def wh(uc, access, addr, size, value, ud):
        if m.in_scan and not allowed_write(addr): m.wr_bad.append(addr)
    m.uc.hook_add(UC_HOOK_MEM_WRITE, wh, None, 0, 0x9FFFF)
    if ram_kb > 1024: m.uc.hook_add(UC_HOOK_MEM_WRITE, wh, None, 0x100000, 0x100000 + (ram_kb - 1024) * 1024 - 1)
    if fault: m.uc.hook_add(UC_HOOK_MEM_READ, m.on_read, None, fault['lo'], fault['hi'] - 1)       # only the fault's own range is hooked (a hook over all RAM makes a scan take minutes)
    m.uc.mem_write(PROG, E1.TRIGGER)
    for r, v in ((UC_X86_REG_SS, 0x30), (UC_X86_REG_SP, 0x100), (UC_X86_REG_CS, 0), (UC_X86_REG_DS, 0), (UC_X86_REG_EFLAGS, 2)):
        m.uc.reg_write(r, v)
    stop = 0xF0000 + syms['post_fatal']
    pc, m.aborted = PROG, False
    r0 = m.resets
    limit = abort_calls if abort_calls is not None else XMAX_CALLS + 4000
    while True:
        try: m.uc.emu_start(pc, stop, 0, 60_000_000)
        except UcError as e: print('ERR', e); break
        if m.reset_req:
            m.reset(); pc = 0xFFFF0
            if m.resets - r0 > limit: m.aborted = True; break
            continue
        break
    m.at = m.uc.reg_read(UC_X86_REG_CS) * 16 + m.uc.reg_read(UC_X86_REG_EIP)
    m.fatal = m.at == stop
    m.scr = Screen.read(m)
    m.calls = (m.calls_end - m.calls_start) if m.calls_start is not None and m.calls_end is not None else None
    return m

def line1(m, rearm=0):
    return E1.detail(m, rearm)
def second(m, text, names='IOCHK'):
    return 'NMI: %s, scan %s' % (names, text)
def ordered(m, l1, l2):
    t = m.text()
    i, j, k = t.find(l1), t.find(l2), t.find('POSTERR FB F NMI-IO') if 'PARITY' not in l2.split(',')[0] else t.find('POSTERR')
    return 0 <= i < j and (k < 0 or j < k), t
def scr_has(m, s): return m.scr.has(s, LOG)

def group_L(defs=(), tag='good'):
    res = {}
    def ck(n, ok, msg=''): res[n] = bool(ok); check('%s [%s] %s' % (n, tag, LDESC[n]), ok, msg)
    m = run(defs, fault=dict(lo=0x30C00, hi=0x31000, kind='io'))
    l2 = second(m, 'at 0x3000:0000 (block 3) +0C00h'); l1 = line1(m)
    ok, t = ordered(m, l1, l2)
    ck('L1', m.reached and ok and scr_has(m, l2) and len(m.nmis) == 1, 'COM1=%r screen=%s NMIs=%s' % (t[-190:], scr_has(m, l2), len(m.nmis)))
    m = run(defs, fault=dict(lo=0x115400, hi=0x115800, kind='io'))
    l2 = second(m, 'at 0x110000 (block 17) +5400h'); ok, t = ordered(m, line1(m), l2)
    ck('L2', ok and scr_has(m, l2), 'COM1=%r calls=%s' % (t[-140:], m.calls))
    m = run(defs, fault=dict(lo=0x10000, hi=0x10400, kind='par'), init='par')
    l2 = second(m, 'at 0x1000:0000 (block 1) +0000h', 'PARITY'); t = m.text(); l1 = line1(m)
    ck('L3', l2 in t and scr_has(m, l2) and t.find(l1) < t.find(l2) and m.fatal, 'COM1=%r' % t[-170:])
    m = run(defs, fault=dict(lo=0x50400, hi=0x50800, kind='par'), init='both')
    l2 = second(m, 'at 0x5000:0000 (block 5) +0400h', 'PARITY+IOCHK'); t = m.text()
    ck('L4', l2 in t and scr_has(m, l2) and m.fatal, 'COM1=%r' % t[-170:])
    m = run(defs, fault=None)
    l2 = second(m, 'not localised'); t = m.text()
    ck('L5', (l2 + '\r\n') in t + '\r\n' and l2 in t and 'scan at 0x' not in t and scr_has(m, l2), 'COM1=%r' % t[-160:])
    m = run(defs, fault=dict(lo=0x30C00, hi=0x31000, kind='io'), held=True)
    l2 = second(m, 'not localised (line held)'); t = m.text()
    ck('L6', l2 in t and 'scan at 0x' not in t and scr_has(m, l2), 'COM1=%r' % t[-170:])
    m = run(defs, a20_closed=True)
    l2 = second(m, 'not localised (87h AH=03 at block 16)'); t = m.text()
    ck('L7', l2 in t and m.fatal and not m.aborted, 'COM1=%r fatal=%s calls=%s' % (t[-170:], m.fatal, m.calls))
    m = run(defs, fault=dict(lo=0x30C00, hi=0x31000, kind='io', once=True))
    l2 = second(m, 'at 0x3000:0000 (block 3)'); t = m.text(); i = t.find(l2)
    ck('L8', i >= 0 and t[i + len(l2):i + len(l2) + 2] == '\r\n' or (i >= 0 and t[i + len(l2):].startswith('\r\n')), 'COM1=%r fired=%s' % (t[-150:], m.fired))
    ms = [run(defs, fault=dict(lo=0x115400, hi=0x115800, kind='io')), run(defs, fault=None), run(defs, fault=dict(lo=0x30C00, hi=0x31000, kind='io'), held=True)]
    ck('L9', all(x.fatal and x.p80[-1:] == [0xFB] for x in ms), 'fatal/p80 %s' % [(x.fatal, [hex(v) for v in x.p80[-1:]]) for x in ms])
    return res

LDESC = {
    'L1': 'IOCHK, fault at 0x30C00: the second line names block 3 and the 1 KB sub-block, on COM1 and screen, after the M14 line and before the halt text, one NMI only',
    'L2': 'IOCHK, fault in extended memory 0x115400: "at 0x110000 (block 17) +5400h"',
    'L3': 'PARITY latch, parity fault in block 1: "NMI: PARITY, scan at 0x1000:0000 (block 1) +0000h"',
    'L4': 'both latches, parity fault in block 5: "NMI: PARITY+IOCHK, scan at 0x5000:0000 (block 5) +0400h"',
    'L5': 'no read sets a latch: "NMI: IOCHK, scan not localised", no block named',
    'L6': 'the IOCHK line is held: "not localised (line held)", no block named',
    'L7': 'INT 15h 87h refused (A20 will not open): "not localised (87h AH=03 at block 16)", halt reached, no hang',
    'L8': 'an intermittent fault (only the first read): the block is named and no sub-block offset',
    'L9': 'the halt is kept (checkpoint FBh, post_fatal reached) with a fault, without one, and with the line held',
}

def window_ok(m):
    """first 61h write of the scan that enables a check comes after a 70h write with bit 7 set, both inside the scan window"""
    seq = [e for e in m.log if e[2]]
    seen70 = False
    for kind, val, ins in seq:
        if kind == '70' and val & 0x80: seen70 = True
        if kind == '61' and not val & 0x08: return seen70
    return False

def group_M(defs=(), tag='good'):
    res = {}
    def ck(n, ok, msg=''): res[n] = bool(ok); check('%s [%s] %s' % (n, tag, MDESC[n]), ok, msg)
    f = dict(lo=0x115400, hi=0x115800, kind='io')
    ma = run(defs, fault=f, sp=2)
    mb = run(defs, fault=f, com=False, sp=2)
    ck('M1', len(ma.nmis) == 1 and len(mb.nmis) == 1 and window_ok(ma) and window_ok(mb), 'NMIs path A %d, path B %d; mask before enable A=%s B=%s' % (len(ma.nmis), len(mb.nmis), window_ok(ma), window_ok(mb)))
    def tail(m): return [e for e in m.log if e[0] == '61'][-1], [e for e in m.log if e[0] == '70'][-1]
    ta, tb = tail(ma), tail(mb)
    nf = rd(ma, PH('NMI_FLG'), 1), rd(mb, PH('NMI_FLG'), 1)
    ck('M2', ta[0][1] & 0x0F == 0x0E and tb[0][1] & 0x0F == 0x0E and ta[1][1] == 0xBC and tb[1][1] == 0x0D and nf == (1, 1),
       'last 61h writes A %02X B %02X (want x?0E: bits 2,3 set, speaker bits 2), last 70h writes A %02X B %02X (want BC / 0D), NMI_FLG %s' % (ta[0][1], tb[0][1], ta[1][1], tb[1][1], nf))
    mw = run(defs, fault=dict(lo=0x30C00, hi=0x31000, kind='io'))
    mx = run(defs, fault=f)
    ck('M3', not mw.wr_bad and not mx.wr_bad and mw.fatal, 'writes outside the allowed set: conventional-fault run %s, extended-fault run %s' % ([hex(a) for a in mw.wr_bad[:4]], [hex(a) for a in mx.wr_bad[:4]]))
    mg = run(defs, ext_kb=0xFFFF)
    ck('M4', not mg.aborted and mg.fatal and mg.calls is not None and mg.calls <= XMAX_CALLS, 'ext size FFFFh: 87h calls in the scan %s (bound %d), aborted=%s' % (mg.calls, XMAX_CALLS, mg.aborted))
    ml = run(defs, fault=dict(lo=0x9FFFE, hi=0xA0000, kind='io'))
    top = 0x140000
    mt = run(defs, fault=dict(lo=top - 2, hi=top, kind='io'))
    c1 = second(ml, 'at 0x9000:0000 (block 9) +FC00h') in ml.text()
    c2 = second(mt, 'at 0x130000 (block 19) +FC00h') in mt.text()
    ck('M5', c1 and c2, 'last conventional word found %s; last sized extended word found %s; COM1 tail %r / %r' % (c1, c2, ml.text()[-60:], mt.text()[-60:]))
    return res

MDESC = {
    'M1': 'NMI masked for the whole scan: exactly one NMI (a latch that sets while NMI is unmasked would be taken again), in both paths, and a 70h write with bit 7 set precedes the first check enable',
    'M2': 'as nmi_report left them: 61h bits 2 and 3 set, speaker bits as found, NMI_FLG back to 1, port 70h BCh (COM1 path) / 0Dh (no COM1)',
    'M3': 'the scan writes no memory under test: every write inside the scan is in the stack, IVT 0:0-3, the BDA or the private block',
    'M4': 'bounded: CMOS 30h/31h = FFFFh, at most 240 * 256 + 4 INT 15h 87h calls, the scan ends and the halt is reached',
    'M5': 'the last conventional word (9FFFEh) and the last sized extended word are read: faults there are found',
}

def rd(m, a, n=2): return int.from_bytes(m.mem(a, n), 'little')

# ============================================================================================ group N (byte identity)
import test_m15_a1 as A1
def group_N(tag='B3'):
    res = {}
    def ck(n, ok, msg=''): res[n] = bool(ok); check('%s [%s] %s' % (n, tag, NDESC[n]), ok, msg)
    base_neat, base_pb = A1.base_image('86box-neat'), A1.base_image('pb686')      # M15 L0: the anchor is L0 with every M15_NO_* defined (test_m15_a1.BASE_REV / BASE_DEFS)
    combos = [(), ('-DM15_NO_A1',), ('-DM15_NO_B3',), ('-DM15_NO_A1', '-DM15_NO_B3')]
    d = [A1.sn(base_neat, A1.image('HEAD', '86box-neat', c)) for c in combos]
    ck('N1', not any(d), 'differing bytes vs %s for %s: %s' % (A1.BASE_REV, [' '.join(c) or 'none' for c in combos], d))
    both = A1.image('HEAD', 'pb686', ('-DM15_NO_A1', '-DM15_NO_B3'))
    ck('N2', A1.sn(base_pb, both) == 0, 'pb686 -DM15_NO_A1 -DM15_NO_B3: %s differing bytes' % A1.sn(base_pb, both))
    b3only = A1.image('HEAD', 'pb686', ('-DM15_NO_A1',))
    ck('N3', A1.sn(base_pb, b3only) > 300, 'control: pb686 with B3 (no A1) differs from the baseline in %s bytes' % A1.sn(base_pb, b3only))
    a1only = A1.image('HEAD', 'pb686', ('-DM15_NO_B3',))
    ck('N4', A1.sn(base_pb, a1only) > 500 and A1.sn(a1only, A1.image('HEAD', 'pb686')) > 300, 'control: -DM15_NO_B3 (A1 only) differs from the baseline in %s bytes and from the full image in %s' % (A1.sn(base_pb, a1only), A1.sn(a1only, A1.image('HEAD', 'pb686'))))
    for n, ok, msg in A1.stamp_controls(base_pb, both, 'N2 pb686'):      # M15 FRZFIX (D79 correction 1): the stamp-neutral compare is not blind
        res[n] = bool(ok); check(n, ok, msg)
    return res, base_neat, base_pb

NDESC = {
    'N1': 'the 86box-neat image equals the L0 baseline (L0 commit, every M15_NO_* defined) outside the stamp maps of the two builds (D79 correction 1, test_m15_a1.sdiff) for every combination of -DM15_NO_A1 / -DM15_NO_B3 (built outside git, same pinned date)',
    'N2': 'the pb686 image with BOTH -DM15_NO_A1 and -DM15_NO_B3 equals the L0 baseline pb686 image outside the stamp maps of the two builds (M15 L0 re-anchor; superseded 2026-10-13: the M14 baseline)',
    'N3': 'control: pb686 with B3 and without A1 differs from the baseline (the compare can see B3)',
    'N4': 'control: pb686 with A1 and without B3 differs from the baseline and from the full image',
}

# ============================================================================================ driver
def red(missed, defs, group, names, extra=()):
    KIND[0] = 'other'
    r = group(tuple(defs), 'RED ' + ' '.join(d[2:] for d in defs))
    KIND[0] = 'good'
    for n in names:
        c = not r[n]
        print('PASS RED' if c else 'FAIL RED', ' '.join(defs), ('caught by ' if c else 'NOT CAUGHT by ') + n)
        if not c: missed.append('%s:%s' % (' '.join(defs), n))

def run_group(name):
    missed = []
    if name == 'L':
        group_L()
        for d, names in (('-DBUG_M15_B3_NOARM', ('L1',)), ('-DBUG_M15_B3_SWAP', ('L1',)), ('-DBUG_M15_B3_CLAIM', ('L5',)), ('-DBUG_M15_B3_NOHELD', ('L6',)), ('-DBUG_M15_B3_CONTINUE', ('L9',))):
            red(missed, [d], group_L, names)
    elif name == 'M':
        group_M()
        for d, names in (('-DBUG_M15_B3_NOMASK', ('M1',)), ('-DBUG_M15_B3_NORESTORE', ('M2',)), ('-DBUG_M15_B3_WRITES', ('M3',)), ('-DBUG_M15_B3_NOCAP', ('M4',))):
            red(missed, [d], group_M, names)
    elif name == 'R':
        # the fallback image: -DM15_NO_B3 has the M14 E1 line and NO second line; the halt is as before
        img, syms = B(('-DM15_NO_B3',))
        m = run(('-DM15_NO_B3',), fault=dict(lo=0x30C00, hi=0x31000, kind='io'))
        t = m.text()
        c = 'nmi_scan' not in syms and line1(m) in t and 'scan' not in t and m.fatal and m.p80[-1:] == [0xFB]
        print('PASS FALLBACK' if c else 'FAIL FALLBACK', '-DM15_NO_B3: the M14 E1 line only, no second line, halt kept | COM1=%r' % t[-120:])
        if not c: missed.append('M15_NO_B3:R')
        m = run((), board='neat', fault=dict(lo=0x30C00, hi=0x31000, kind='io'))
        t = m.text(); img, syms = B((), 'neat')
        c = 'nmi_scan' not in syms and line1(m) in t and 'scan' not in t and m.fatal
        check('R2 [neat] the 86box-neat image has no second line (no nmi_scan; the M14 E1 line only; halt kept)', c, 'COM1=%r' % t[-120:])
        if not c: missed.append('neat:R2')
        # RED for R2: the same predicate on a neat build that has the PB686 define forced on (B3 leaks into the neat board) and on the default pb686 image (second line present) must FAIL
        img, syms = B(('-DATLAS_NMI_LOCALISE',), 'neat')
        c = 'nmi_scan' in syms
        print('PASS RED' if c else 'FAIL RED', '-DATLAS_NMI_LOCALISE on 86box-neat', 'caught by R2 (the image has nmi_scan: %s)' % c)
        if not c: missed.append('ATLAS_NMI_LOCALISE(neat):R2')
        m = run((), fault=dict(lo=0x30C00, hi=0x31000, kind='io'))
        c = 'scan' in m.text()
        print('PASS RED' if c else 'FAIL RED', 'default pb686 image against the FALLBACK predicate', 'caught (the second line is present: %s)' % c)
        if not c: missed.append('default:FALLBACK')
    elif name == 'N':
        # RC1 (2026-12-14): group N is a historical comparison against the private L0 baseline commit (test_m15_a1.BASE_REV). Without it (the public
        # repository) it is COULD-NOT-RUN (exit 2), never a pass and never a crash.
        import subprocess
        if subprocess.run(['git', 'cat-file', '-e', A1.BASE_REV + '^{commit}'], cwd=str(ROOT), capture_output=True).returncode:
            CNR.append('N')
            print('COULD-NOT-RUN N [historical comparison] byte identity with the private L0 baseline commit %s, which this clone does not have' % A1.BASE_REV)
            return missed
        r, base_neat, base_pb = group_N()
        # RED: the same compare must fail when B3 leaks into the neat board (the board define forced on) and when the double fallback carries an unrelated change
        leak = A1.image('HEAD', '86box-neat', ('-DATLAS_NMI_LOCALISE',))
        c = A1.sn(base_neat, leak) > 0
        print('PASS RED' if c else 'FAIL RED', '-DATLAS_NMI_LOCALISE on 86box-neat', 'caught by N1 (differs in %s bytes)' % A1.sn(base_neat, leak))
        if not c: missed.append('ATLAS_NMI_LOCALISE(neat):N1')
        dirty = A1.image('HEAD', 'pb686', ('-DM15_NO_A1', '-DM15_NO_B3', '-DBUG_KBC_NOCARRY'))
        c = A1.sn(base_pb, dirty) > 0
        print('PASS RED' if c else 'FAIL RED', '-DM15_NO_A1 -DM15_NO_B3 -DBUG_KBC_NOCARRY on pb686', 'caught by N2 (differs in %s bytes)' % A1.sn(base_pb, dirty))
        if not c: missed.append('NO_A1+NO_B3+change:N2')
    return missed

CNR = []      # RC1: groups that could not run (the historical group N without the private baseline commit)
if __name__ == '__main__':
    groups = [a for a in sys.argv[1:] if not a.startswith('-')] or ['L', 'M', 'R', 'N']
    missed = []
    for g in groups:
        missed += run_group(g)
    print('RESULT good builds: %d PASS, %d FAIL; REDs / fallbacks missed: %s; could-not-run groups: %s' % (tally['PASS'], tally['FAIL'], missed or 'none', CNR or 'none'))
    sys.exit(1 if tally['FAIL'] or missed else (2 if CNR else 0))
