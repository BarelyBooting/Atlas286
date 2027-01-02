# SPDX-License-Identifier: MIT
"""F-5170-PRIVLOC (provisional name, 2026-11-07): after POST no private-field access may touch port 70h/71h.
Evidence U (Unicorn): a model of the CPU, RAM and the CMOS ports; no timing; NOT iron, NOT 86Box.
    python tests/test_m19_privloc.py [-D...]      exit 0 all PASS, 1 a FAIL (or a RED not caught), 2 COULD-NOT-RUN only

THE FINDING.  On a build with M19_BASEMEM (the ibm5170 profile) every private-field access called priv_ds -> priv_loc, which wrote port 70h (index 3Bh with NMI
masked, then 0Dh with NMI open once POST was over) and read 71h.  Port 70h cannot be read back on an AT, so an interrupt-time path that reaches the block (the
keyboard IRQ, the LED timeout in the timer IRQ, INT 13h, INT 15h 83h) changed the CMOS index a program had just selected, and the NMI mask with it.  Found by
the board-coverage run of tests/test_m15_rtccln.py (R7a: an INT 15h 8301h cancel with no wait active wrote 70h twice; R9: the NONMI RED was not caught there).
The owner's ruling: read the locator bits once at POST and keep the segment in RAM; nothing touches 70h at run time; the validation rules of the design
item 21 stay (the seven legal codes, the block header, the ROM zero block on a bad value).

THE MODEL.  harness.Machine, 640 KB (and 512 KB) of base RAM, mon_window and post_setup_hook patched to RET (as test_m19_5170mem), POST to INT 19h.  Then each
run-time call below starts with port 70h holding 0Ah (a program's own index, NMI open), and every IN/OUT of ports 70h and 71h it makes is logged with its CS:IP.

ROWS (boards from tools/m16_test.py boards(), the live boards/ list; a board whose build has no M19_BASEMEM (tests/priv.py m19_basemem) is NOT APPLICABLE:
its blocks are at a constant segment and no locator exists; printed, never counted):
  P1  each run-time call, 640 KB: no IN or OUT of port 70h/71h, and port 70h still holds the program's index.  The calls: INT 13h AH=01h DL=80h, INT 16h
      AH=01h, INT 15h AX=8301h with no wait active (R7a's case), INT 10h AH=0Eh; and the interrupt-time paths: INT 09h with NUM LOCK make (an LED update
      starts: LED_SNT, LED_TMO, KB_OP), the timer IRQ INT 08h x 3 during that update (led_tick: LED_TMO), INT 09h for each keyboard ACK, INT 09h NUM LOCK break.
  P2  the interrupt-time rows reach the private block at all (priv_loc called at least once during them): P1 is not vacuous
  P3  a second measurement of a different kind: across every call of P1, no IN/OUT of 70h/71h is made by an instruction inside the locator's code,
      priv_loc up to the next routine after priv_ds (top_put), from the symbol map
  P4  512 KB (a block that is not at the top of 640 KB): P1's calls again, as one row
  H1  the RAM home (PRIV_HOME, src/core/priv.inc) corrupted after POST, 512 KB: every other code 0-7, junk bits beside the right code, and the right code
      with the block header wiped.  INT 13h (80h), INT 16h and a NUM LOCK make/break make no write into base RAM outside the true block (500h up) and no
      port 70h/71h access.  On a build without PRIV_HOME in priv.inc: FAIL (there is no RAM home to corrupt)
  J1-J7 (2026-11-07): a program writes junk to the RAM home after boot, 640 KB: every bit set (FFh), junk bit 3 beside the right
      code, and a legal code that is not this boot's top.  J1 INT 13h AH=01h, INT 09h key A make/break, INT 16h AH=00h, three INT 08h ticks and a NUM LOCK
      make/ACKs/break all return (no hang); J2 none touches port 70h/71h; J3 the ROM zero block (priv_null) is read and the true block is not written;
      J4 INT 16h returns the key typed (1E61h); J5 40:6C counts the three ticks; J6 MEASURED, not counted: after an INT 1Ah AH=02h RTC read (a CMOS
      service, so it writes 70h by design) is NMI left masked; J7 Ctrl+Alt+Del with the junk home still in place reaches the reset entry with 40:72 =
      1234h, POST reaches INT 19h again, and the home is rewritten from CMOS
  J8 (0.94): the blank INT 1Fh glyph table starts at the reserved half (200h) of the ROM zero block (v0.95: right behind the last field on the two small ROMs). With the junk home the fallback's fields are written
      (F0000h takes writes here, as shadow RAM can): every write stays below 200h, the table still reads as zeros, 80h-FFh draw blank; RED: a table at offset 0
  R4  RED, only with no -D: -DBUG_M19_NOVALIDATE (the junk home trusted) FAILS J1-J5 or J7 on every board the rows apply to
  R1  RED, only with no -D: -DBUG_M19_PRIVLOC_IRQ70 (the locator writes 70h = 0Dh on every access again) FAILS P1 on the interrupt-time rows, on every board
      the rows apply to
  R2  RED, only with no -D: -DM19_NO_PRIVLOC (the fix compiled out) FAILS P1 on every board the rows apply to
  R3  RED, only with no -D: -DBUG_M19_NOVALIDATE (the home's bits trusted alone, no header check) FAILS H1 on every board the rows apply to
Written first (2026-11-07), before the change: P1, P3, P4 and H1 fail there; the REDs name switches that build nothing yet, so they are caught by the old code."""
import sys, os, re, collections, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
os.chdir(ROOT)
sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'tools')]
os.environ.pop('ATLAS_NASM_DEFS', None)
from harness import *
from priv import P, m19_basemem, m19_home, m19_lookup, m19_topcode
import m16_test as M

defs = tuple(a for a in sys.argv[1:] if a.startswith('-D'))
REDS = (('R1', '-DBUG_M19_PRIVLOC_IRQ70', 'P1 irq'), ('R2', '-DM19_NO_PRIVLOC', 'P1'))
NOVAL = '-DBUG_M19_NOVALIDATE'
tally = collections.Counter()
NA = []
PROG_IDX = 0x0A                          # the index a program left in port 70h (status A, NMI open)


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('%s %s | %s' % ('PASS' if ok else 'FAIL', name, str(msg)[:700]), flush=True)


def rd(m, a, n=2): return int.from_bytes(m.mem(a, n), 'little')


class PM(Machine):
    """logs every IN/OUT of 70h/71h with CS:IP while self.log is a list; keeps the whole byte last written to 70h"""
    log = None
    p70 = None
    def _where(self, uc):
        return (uc.reg_read(UC_X86_REG_CS) << 4) + uc.reg_read(UC_X86_REG_EIP)
    def _in(self, uc, port, size, ud):
        if port in (0x70, 0x71) and self.log is not None: self.log.append(('in', port, None, self._where(uc)))
        return super()._in(uc, port, size, ud)
    def _out(self, uc, port, size, val, ud):
        if port in (0x70, 0x71) and self.log is not None: self.log.append(('out', port, val & 255, self._where(uc)))
        if port == 0x70: self.p70 = val & 255
        return super()._out(uc, port, size, val, ud)


def go(m, n, max_insn=4_000_000, **regs):
    """INT n through the IVT POST left, as test_m19_5170mem go(): an IRET frame at 0030:00FA returning to the free stub"""
    uc = m.uc
    for r, v in (('ax', 0), ('bx', 0), ('cx', 0), ('dx', 0), ('si', 0), ('di', 0), ('bp', 0), ('es', 0), ('ds', 0x40)):
        regs.setdefault(r, v)
    for r, k in (('ax', UC_X86_REG_AX), ('bx', UC_X86_REG_BX), ('cx', UC_X86_REG_CX), ('dx', UC_X86_REG_DX), ('si', UC_X86_REG_SI),
                 ('di', UC_X86_REG_DI), ('bp', UC_X86_REG_BP), ('es', UC_X86_REG_ES), ('ds', UC_X86_REG_DS)):
        uc.reg_write(k, regs[r])
    uc.reg_write(UC_X86_REG_SS, 0x30); uc.reg_write(UC_X86_REG_SP, 0xFA)
    uc.mem_write(0x3FA, m.stub.to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little') + (2).to_bytes(2, 'little'))
    off, seg = rd(m, n * 4), rd(m, n * 4 + 2)
    uc.reg_write(UC_X86_REG_CS, seg)
    m.reset_req = False
    uc.emu_start((seg << 4) + off, 0xF0000 + m.stub, 0, max_insn)


def post(img, syms, kb):
    m = PM(img, syms, cmos_default(), ram_kb=1024)
    if kb < 640:
        m.uc.mem_unmap(kb * 1024, 0xA0000 - kb * 1024)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    m.add_card(0x3D4)
    try:
        cs, ip = m.boot(0xF0000 + syms['int19'], max_insn=12_000_000, max_resets=6)
    except Exception as e:
        return None, repr(e)[:100]
    if (cs, ip) != (0xF000, syms['int19']):
        return None, 'POST stopped at %04X:%04X, not INT 19h' % (cs, ip)
    m.calls = 0
    a = 0xF0000 + syms['priv_loc']
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: setattr(m, 'calls', m.calls + 1), None, a, a)
    return m, ''


def key(m, code):
    m.scan_q[:] = [code]
    go(m, 0x09)


def acks(m):
    for _ in range(6):
        if not m.scan_q: break
        go(m, 0x09)


# (name, interrupt-time, action)
CALLS = (
    ('INT 13h AH=01h DL=80h', False, lambda m: go(m, 0x13, ax=0x0100, dx=0x0080)),
    ('INT 16h AH=01h', False, lambda m: go(m, 0x16, ax=0x0100)),
    ('INT 15h AX=8301h, no wait active', False, lambda m: go(m, 0x15, ax=0x8301)),
    ('INT 10h AH=0Eh', False, lambda m: go(m, 0x10, ax=0x0E41, bx=0x0007)),
    ('INT 09h NUM LOCK make (LED update starts)', True, lambda m: key(m, 0x45)),
    ('INT 08h x 3 during the LED update (led_tick)', True, lambda m: [go(m, 0x08) for _ in range(3)]),
    ('INT 09h for the keyboard ACKs', True, acks),
    ('INT 09h NUM LOCK break', True, lambda m: key(m, 0xC5)),
)


def measure(m, act):
    """run act with port 70h holding the program's index: -> (log, index after, NMI bit after, locator calls, error)"""
    m.uc.reg_write(UC_X86_REG_EFLAGS, 2)
    m.cidx, m.p70 = PROG_IDX, PROG_IDX
    m.log, c0, err = [], m.calls, ''
    try:
        act(m)
    except Exception as e:
        err = repr(e)[:80]
    log, m.log = m.log, None
    return log, m.cidx, m.p70, m.calls - c0, err


def fmt(log, syms):
    return ', '.join('%s %02Xh%s at F000:%04X' % (d, p, '' if v is None else '=%02X' % v, a - 0xF0000) for d, p, v, a in log[:6]) or 'none'


def run_calls(m, syms):
    """every call of CALLS once: -> list of (name, irq, log, idx, p70, calls, err)"""
    return [(n, irq) + measure(m, act) for n, irq, act in CALLS]


def window(syms):
    """the locator's code: priv_loc up to the first routine after priv_ds (from the symbol map)"""
    lo = syms['priv_loc']
    after = sorted(v for k, v in syms.items() if '.' not in k and v > syms.get('priv_ds', lo))
    return 0xF0000 + lo, 0xF0000 + (after[0] if after else 0x10000)


def p1_ok(res):
    n, irq, log, idx, p70, calls, err = res
    return not err and not log and idx == PROG_IDX and p70 == PROG_IDX


def rows_p(board, img, syms, tag='', quiet=False):
    """P1-P4 on one build; -> (P1 all pass, P1 interrupt-time rows all pass)"""
    m, why = post(img, syms, 640)
    if m is None:
        check('P0%s %s 640 KB: POST reaches INT 19h' % (tag, board), False, why); return False, False
    res = run_calls(m, syms)
    lo, hi = window(syms)
    for r in res:
        n, irq, log, idx, p70, calls, err = r
        if not quiet:
            check('P1%s %s 640 KB, %s%s: no IN/OUT of port 70h/71h, port 70h still holds the program\'s %02Xh' % (tag, board, n, ' (interrupt time)' if irq else '', PROG_IDX),
                  p1_ok(r), 'err %s; %d locator calls; 70h/71h: %s; index after %02Xh, last 70h byte %s' % (err or 'none', calls, fmt(log, syms), idx, '%02X' % p70 if p70 is not None else '-'))
    irq_calls = sum(r[5] for r in res if r[1])
    inwin = [e for r in res for e in r[2] if lo <= e[3] < hi]
    if not quiet:
        check('P2%s %s 640 KB: the interrupt-time rows reach the private block (priv_loc called %d times)' % (tag, board, irq_calls), irq_calls > 0, '')
        check('P3%s %s 640 KB: no IN/OUT of 70h/71h by the locator\'s own code (F000:%04X-%04X, priv_loc to the routine after priv_ds) in any P1 call' % (tag, board, lo - 0xF0000, hi - 0xF0001),
              not inwin, '%d accesses: %s' % (len(inwin), fmt(inwin, syms)))
        m5, why = post(img, syms, 512)
        if m5 is None:
            check('P4%s %s 512 KB: POST reaches INT 19h' % (tag, board), False, why)
        else:
            r5 = run_calls(m5, syms)
            bad = [r for r in r5 if not p1_ok(r)]
            check('P4%s %s 512 KB: every P1 call again makes no IN/OUT of port 70h/71h' % (tag, board), not bad,
                  '; '.join('%s: %s' % (r[0], fmt(r[2], syms)) for r in bad[:3]) or '%d calls, %d locator calls' % (len(r5), sum(r[5] for r in r5)))
    return all(p1_ok(r) for r in res), all(p1_ok(r) for r in res if r[1])


def rows_h(board, img, syms, tag='', quiet=False):
    """H1 on one build; -> True when every case held"""
    home = m19_home()
    if home is None:
        if not quiet:
            check('H1%s %s: the RAM home is corrupted after POST' % (tag, board), False, 'src/core/priv.inc has no PRIV_HOME: there is no RAM home (the locator reads CMOS at run time)')
        return False
    TOP = 512
    m, why = post(img, syms, TOP)
    if m is None:
        if not quiet: check('H1%s %s %d KB: POST reaches INT 19h' % (tag, board, TOP), False, why)
        return False
    lk = m19_lookup()
    blk = (TOP - 1) * 1024
    good = m.mem(home, 1)[0]
    hdr0 = bytes(m.mem(blk, 8))
    code = (TOP - 192) // 64
    cases = [((v << lk['shift']) & 0xFF, True) for v in range(8) if v != code] + [(good | 0x80, True), (good | 0x01, True), (good | 0x08, True), (0xFF, True), (good, False)]
    allok = True
    for val, hdr_ok in cases:
        m.uc.mem_write(home, bytes([val]))
        if not hdr_ok: m.uc.mem_write(blk, bytes(8))
        wild = []
        hk = m.uc.hook_add(UC_HOOK_MEM_WRITE, lambda uc, acc, a, sz, v, ud: wild.append(a) if not (blk <= a < blk + 0x400) else None, None, 0x500, TOP * 1024 - 1)
        log, idx, p70, calls, err = measure(m, lambda m: (go(m, 0x13, ax=0x0100, dx=0x0080), go(m, 0x16, ax=0x0100), key(m, 0x45), acks(m), key(m, 0xC5)))
        m.uc.hook_del(hk)
        ok = not err and not wild and not log
        allok &= ok
        if not quiet:
            check('H1%s %s %d KB, home %02Xh (right %02Xh), header %s: INT 13h, INT 16h, NUM LOCK make/break write no base RAM outside the true block and touch no 70h/71h'
                  % (tag, board, TOP, val, good, 'good' if hdr_ok else 'wiped'), ok,
                  'err %s; %d wild writes %s; %d locator calls; 70h/71h: %s' % (err or 'none', len(wild), ['%05X' % a for a in wild[:4]], calls, fmt(log, syms)))
        m.uc.mem_write(blk, hdr0)
    m.uc.mem_write(home, bytes([good]))
    return allok


def ret_ok(m):
    """the call came back to the IRET stub (no hang, no runaway)"""
    return (m.uc.reg_read(UC_X86_REG_CS), m.uc.reg_read(UC_X86_REG_EIP)) == (0xF000, m.stub)


def cad(m, syms):
    """Ctrl, Alt, Del make codes through the real INT 09h, single-stepped as tests/test_m6.py keys() does: True if execution reaches the reset entry"""
    uc, E = m.uc, 0xF0000 + syms['entry']
    for sc in (0x1D, 0x38, 0x53):
        m.scan_q[:] = [sc]
        for r, v in ((UC_X86_REG_AX, 0), (UC_X86_REG_DS, 0x40), (UC_X86_REG_SS, 0x30), (UC_X86_REG_SP, 0x100 - 6)):
            uc.reg_write(r, v)
        uc.mem_write(0x300 + 0x100 - 6, m.stub.to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little') + (2).to_bytes(2, 'little'))
        off, seg = rd(m, 0x24), rd(m, 0x26)
        uc.reg_write(UC_X86_REG_CS, seg)
        pc = (seg << 4) + off
        # pb686: without its block there is no copy of the 8042 output port, so kbc_a20 reads the port again (kbc_rdout), and the drain before that is KBC_DRAIN = 4096 passes
        for _ in range(40000 if 'kbc_rdout' in syms else 4000):
            try:
                uc.emu_start(pc, 0, 0, 1)
            except UcError:
                return False
            pc = (uc.reg_read(UC_X86_REG_CS) << 4) + uc.reg_read(UC_X86_REG_EIP)
            if pc == E:
                return True
            if pc == 0xF0000 + m.stub:
                break
    return False


def rows_j(board, img, syms, tag='', quiet=False):
    """J1-J6: a program writes junk to the RAM home after boot. -> True when J1-J5 all held (J6 is measured, never counted)"""
    home = m19_home()
    if home is None:
        if not quiet:
            check('J1%s %s: junk in the RAM home after boot' % (tag, board), False, 'src/core/priv.inc has no PRIV_HOME: there is no RAM home to corrupt')
        return False
    m, why = post(img, syms, 640)
    if m is None:
        if not quiet: check('J0%s %s 640 KB: POST reaches INT 19h' % (tag, board), False, why)
        return False
    good = m.mem(home, 1)[0]
    blk = 639 * 1024
    nul = 0xF0000 + syms['priv_null']
    allok = True
    nsz = syms['c1_1f_empty'] - syms['priv_null'] if 'c1_1f_empty' in syms else 0x200      # the zero block's size: 200h, or the fields alone on the pb686 and 86box-neat (v0.95)
    nulw = []                                      # J8: every write that lands in the zero block or the glyphs behind it (this model's F0000h takes writes, as shadow RAM can)
    m.uc.hook_add(UC_HOOK_MEM_WRITE, lambda uc, acc, a, sz, v, ud: nulw.append(a + sz - 1 - nul), None, nul, nul + nsz + 0x3FF)
    if not quiet:                                  # J6's control: the same RTC read with the right home, so the junk rows can be compared with it
        logc, _i, _p, _c, errc = measure(m, lambda m: go(m, 0x1A, ax=0x0200))
        lc = [e[2] for e in logc if e[0] == 'out' and e[1] == 0x70]
        print('MEASURED J6%s %s control, home %02Xh (right): after INT 1Ah AH=02h NMI is %s; last 70h byte %s; err %s (recorded, not counted)'
              % (tag, board, good, 'masked (70h bit 7 set)' if lc and lc[-1] & 0x80 else ('open (70h bit 7 clear)' if lc else 'no 70h write'),
                 '%02X' % lc[-1] if lc else '-', errc or 'none'), flush=True)
    for junk in (0xFF, good | 0x08, 0x10 if good != 0x10 else 0x20):   # every bit set; junk bit 3 beside (bit 0 is the redirection hint since v0.95: tests/test_m19_redhint.py) the right code; a legal code that is not this boot's top
        m.uc.mem_write(home, bytes([junk]))
        fb, blkw = [0], []
        h1 = m.uc.hook_add(UC_HOOK_MEM_READ, lambda uc, acc, a, sz, v, ud: fb.__setitem__(0, fb[0] + 1), None, nul, nul + 0x3FF)
        h2 = m.uc.hook_add(UC_HOOK_MEM_WRITE, lambda uc, acc, a, sz, v, ud: blkw.append(a), None, blk, blk + 0x3FF)
        t0 = rd(m, 0x46C, 4)
        steps = []
        def run(name, act):
            log, idx, p70, calls, err = measure(m, act)
            steps.append((name, not err and ret_ok(m), log, err, calls))
        run('INT 13h AH=01h DL=80h', lambda m: go(m, 0x13, ax=0x0100, dx=0x0080))
        run('INT 09h key A make', lambda m: key(m, 0x1E))
        run('INT 09h key A break', lambda m: key(m, 0x9E))
        run('INT 16h AH=00h', lambda m: go(m, 0x16, ax=0x0000))
        ax16 = m.uc.reg_read(UC_X86_REG_AX)
        run('INT 08h x 3 (timer tick)', lambda m: [go(m, 0x08) for _ in range(3)])
        t1 = rd(m, 0x46C, 4)
        run('INT 09h NUM LOCK make, ACKs, break', lambda m: (key(m, 0x45), acks(m), key(m, 0xC5)))
        m.uc.hook_del(h1); m.uc.hook_del(h2)
        hung = [s[0] + (' (' + s[3] + ')' if s[3] else '') for s in steps if not s[1]]
        ports = [(s[0], fmt(s[2], syms)) for s in steps if s[2]]
        j1 = not hung
        j2 = not ports
        j3 = fb[0] > 0 and not blkw
        j4 = ax16 == 0x1E61
        j5 = (t1 - t0) & 0xFFFFFFFF == 3
        # J6, MEASURED: an RTC read through INT 1Ah (a CMOS service, so it writes 70h by design) with the junk home: does it leave NMI masked (bit 7 of 70h)?
        log6, idx6, p706, calls6, err6 = measure(m, lambda m: go(m, 0x1A, ax=0x0200))
        last70 = [e[2] for e in log6 if e[0] == 'out' and e[1] == 0x70]
        nmi = 'masked (70h bit 7 set)' if last70 and last70[-1] & 0x80 else ('open (70h bit 7 clear)' if last70 else 'no 70h write')
        ok = j1 and j2 and j3 and j4 and j5
        allok &= ok
        if not quiet:
            check('J1%s %s home %02Xh (right %02Xh): INT 13h, INT 09h, INT 16h, INT 08h and NUM LOCK all return (no hang)' % (tag, board, junk, good), j1, 'hung: %s' % (', '.join(hung) or 'none'))
            check('J2%s %s home %02Xh: none of those calls touches port 70h/71h' % (tag, board, junk), j2, '; '.join('%s: %s' % p for p in ports[:3]) or 'none')
            check('J3%s %s home %02Xh: the fallback (ROM zero block) is used and the true block is not written' % (tag, board, junk), j3, '%d reads of priv_null, %d writes into the true block' % (fb[0], len(blkw)))
            check('J4%s %s home %02Xh: INT 16h AH=00h returns the key typed (1E61h)' % (tag, board, junk), j4, 'AX=%04X' % ax16)
            check('J5%s %s home %02Xh: the timer tick still counts (40:6C +3 for 3 ticks)' % (tag, board, junk), j5, '40:6C %08X -> %08X' % (t0, t1))
            print('MEASURED J6%s %s home %02Xh: after INT 1Ah AH=02h (RTC read) NMI is %s; last 70h byte %s; err %s (recorded, not counted)'
                  % (tag, board, junk, nmi, '%02X' % last70[-1] if last70 else '-', err6 or 'none'), flush=True)
    if not quiet:                                  # J8: the fallback has been in use and written; the blank INT 1Fh glyphs share the block's reserved half
        top = max(v + (2 if n in ('PS_SUF', 'OPT_IRQ', 'KB_POST') else 1) for n, v in P.items() if not n.startswith(('PRIV_', 'TRC_', 'MF_')))
        if 'mf_tables' in syms: top = max(top, P['MF_ST'] + 2, P['MF_FK'] + 1, P['MF_SR'] + 1, P['MF_ROW'] + 32)      # only on boards with the MFM driver
        top = max(top, P['PH_SPT'] + 4)
        kbm = [m.mem(nul + o, 1024) == bytes(1024) for o in (nsz, 0)]
        jh = m.mem(home, 1); m.uc.mem_write(home, bytes([good]))      # (the block is found again: VID_BI, which picks the graphics handler, is one of its fields)
        go(m, 0x10, ax=0x0006); mode = m.mem(0x449, 1)[0]
        drawn = {}
        for c in (0x41, 0x80, 0xDB, 0xFF):         # mode 6: 'A' from the ROM font, the others through INT 1Fh
            m.uc.mem_write(0xB8000, bytes(0x4000)); go(m, 0x10, ax=0x0900 | c, bx=1, cx=1)
            drawn[c] = any(m.mem(0xB8000, 0x4000))
        vec = rd(m, 0x7C, 4)
        check('J8%s %s: with the fallback in use and F0000h writable, no write goes to %Xh or above, where the glyphs start, every field of priv.inc ends below it, and the INT 1Fh table still reads as 1024 zeros' % (tag, board, nsz),
              bool(nulw) and max(nulw) < nsz and top <= nsz and vec == 0xF0000000 | (syms['priv_null'] + nsz) and kbm[0], '%d writes, highest offset %s, INT 1Fh %08X' % (len(nulw), '%Xh' % max(nulw) if nulw else 'none', vec))
        check('J8%s %s RED: a table at the start of the block would have been written over' % (tag, board), not kbm[1])
        check('J8%s %s: graphics text (mode 6): A is drawn, 80h, DBh and FFh stay blank' % (tag, board), mode == 6 and drawn == {0x41: True, 0x80: False, 0xDB: False, 0xFF: False}, 'mode %d %s' % (mode, drawn))
        m.uc.mem_write(home, bytes(jh))
    # J7: Ctrl+Alt+Del with the junk home still in place: the reset entry is reached, POST runs again and rewrites the home from CMOS
    m.log = None
    reached = cad(m, syms)
    w72 = rd(m, 0x472)
    cs, ip = m.boot(0xF0000 + syms['int19'], max_insn=12_000_000, max_resets=6)
    again = m.mem(home, 1)[0]
    j7 = reached and w72 == 0x1234 and (cs, ip) == (0xF000, syms['int19']) and again == good
    allok &= j7
    if not quiet:
        check('J7%s %s: Ctrl+Alt+Del with a junk home reaches the reset entry (40:72 = 1234h), POST reaches INT 19h again and the home is rewritten' % (tag, board), j7,
              'reset entry %s, 40:72 %04X, POST ended at %04X:%04X, home %02Xh (want %02Xh)' % (reached, w72, cs, ip, again, good))
    return allok


def main():
    boards = M.boards()
    if not boards:
        print('COULD-NOT-RUN no board in boards/ (empty population: refused, not a pass)'); return 2
    print('INFO boards (tools/m16_test.py boards()): %s; defs %s; RAM home %s' % (', '.join(boards), defs or 'none',
          '%05Xh (40:%02X)' % (m19_home(), m19_home() - 0x400) if m19_home() is not None else 'none in src/core/priv.inc'))
    applied = 0
    for board in boards:
        if not m19_basemem(board, defs):
            NA.append(board)
            print('NOT-APPLICABLE P1-P4 H1 R1-R3 on %s: its build has no M19_BASEMEM, so the block is at a constant segment and there is no locator. Not run, not counted.' % board)
            continue
        applied += 1
        img, syms = build(defs, board=board)
        rows_p(board, img, syms)
        rows_h(board, img, syms)
        rows_j(board, img, syms)
        if not defs:
            for tag, d, what in REDS:
                i2, s2 = build((d,), board=board)
                allp, irqp = rows_p(board, i2, s2, tag=' ' + tag, quiet=True)
                caught = not (irqp if what == 'P1 irq' else allp)
                check('%s RED %s %s: FAILS %s on this board' % (tag, board, d, 'the interrupt-time rows of P1' if what == 'P1 irq' else 'P1'), caught,
                      'P1 all %s, interrupt-time rows %s' % ('pass' if allp else 'fail', 'pass' if irqp else 'fail'))
            i3, s3 = build((NOVAL,), board=board)
            caught = not rows_h(board, i3, s3, tag=' R3', quiet=True)
            check('R3 RED %s %s: FAILS H1 on this board' % (board, NOVAL), caught, '')
            caught = not rows_j(board, i3, s3, tag=' R4', quiet=True)
            check('R4 RED %s %s: FAILS J1-J5 or J7 on this board (the junk home is trusted)' % (board, NOVAL), caught, '')
            build(defs, board=board)               # leave the board's build directory as the main build made it
    if not applied:
        print('COULD-NOT-RUN no board in boards/ builds M19_BASEMEM (empty population for these rows: refused, not a pass)'); return 2
    fails = tally['FAIL']
    print('%d passed, %d failed, 0 could not run; not applicable on %s' % (tally['PASS'], fails, ', '.join(NA) or 'none'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
