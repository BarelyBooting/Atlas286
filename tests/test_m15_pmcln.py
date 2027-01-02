# SPDX-License-Identifier: MIT
"""M15 PMCLN: protected-mode and A20 cleanup (switch M15_NO_PMCLN; M15Q-14 YES, D79; contract docs/M15-GROUP-CONTRACTS-2026-10-13.md section 8, records branch).
Unicorn (evidence U: a model of the CPU, RAM with A20 by aliasing, and the 8042 of tests/test_m13_kbc.py KM, extended here by an input buffer that can stick full).
NOT 86Box, NOT iron. The failure paths cannot be induced on iron (class DC): the model is the only place they are driven.

Usage: python tests/test_m15_pmcln.py [pb686|86box-neat|both] [R1 ... R7]     (default: both boards, every row)

THE CONTRACT (own words there): each protected-mode service reports success only if the operation and every cleanup succeeded, and every exit gives the caller its own
interrupt flag. (1) INT 15h 87h, the shutdown 09h return (at.asm .s9): when 87h opened A20 it closes it; a close that fails (kbc_a20 CF) is returned as an error AH with
CF = 1 in the caller's frame. (2) INT 15h 89h error exit (A20 would not open): AH = FFh, CF = 1 and the caller's own IF. (3) a20_final at the end of POST: a close that
fails prints one non-fatal POST line before INT 19h.

THE MODEL: PM (below) = KM + `ibf`: while set, port 64h reads with the input buffer full (bit 1) and the 8042 takes no byte, so every kb_wibf in kbc_a20 times out (CF).
Armed (a) after the CPU reset of the 87h return (`deaf_after_reset`: the 8042 took FEh, then stops), (b) after the next output-port data byte (`stall_after_data`: D1h and
the data byte are taken, the null pulse is not), (c) for a whole 89h call, (d) at a20_final's entry (a code hook). Addresses come from the symbol map (-DSYMMAP), private
fields from src/core/priv.inc (tests/priv.py), the A20-TO checkpoint code and text from the image's own postcond_tab row and string; nothing is typed.

Rows (GREEN on the FULL build; the build(s) that must make the same assertion FAIL; a regression row has no RED of its own unless one is named):
  R1 PM-R1 87h opened A20, the close on the 09h return fails: CF = 1, AH = 03h (A20 class; a 01h/02h answer already set is kept), the caller's IF either way    M15_NO_PMCLN
  R2 PM-R2 87h success: AH = 00h, CF = 0, the data moved, A20 closed, A20_FLG clear, the caller's IF either way                                                     BUG_87_NO_A20_RESTORE
  R3 PM-R3 89h, A20 will not open: AH = FFh, CF = 1, real mode, IF = the caller's (0 and 1), the rest of the caller's flags kept                                   M15_NO_PMCLN
  R4 PM-R4 89h success: protected mode as before (CS 30h, DS/ES/SS 18h/20h/28h, AX = 0, CF = 0, IF = 0, A20 open, the PIC masks restored)                           BUG_89_NOMASK
  R1b / R3b: the halves L0 already gets right (an earlier 01h answer kept; a caller at IF=1) run as regression rows on FULL and on M15_NO_PMCLN.
  R5 PM-R5 a20_final's close fails: one A20-TO line (checkpoint + text) after a20_final, POST reaches INT 19h; a20_final runs before ser_post_end (COM1 mirror on) M15_NO_PMCLN
     R5c control: a healthy 8042 at a20_final: no A20 line, A20 closed at INT 19h                                                                                     regression
  R6 PM-R6 the failing close still takes output-port bit 2 from SPD_CUR (pb686: the speed line), and the failure is reported                                          BUG_M15_NOSHADOW, M15_NO_PMCLN
     (86box-neat has no speed line: N/A, reported as such, never PASS. Since 2026-10-21 (D120) "has a speed line" is read from boards/<board>/profile.inc
     (ATLAS_SPEED_CTL); a board whose profile has it and whose build lacks SPD_CUR / spd_apply is a FAIL. Superseded: N/A was decided by whether those symbols existed.)
  R7 PM-R7 87h with A20 already open (HIMEM): no gate command, A20 still open, AH = 00h CF = 0; with the 8042 dead after the reset as well: still CF = 0
     (nothing was opened, nothing failed)                                                                                                                             BUG_M15_PMCLN_CLOSEALL
  R8 F-PMCLN-1 (coordinator 2026-10-15, D72 rule): 89h, A20 will not open, NMI_FLG = 1: the last port-70h write leaves bit 7 clear (NMI as POST left it), and the caller's
     registers (AL BX CX DX SI DI BP DS ES SS SP) and FLAGS come back unchanged apart from AH = FFh and CF = 1                                                     BUG_M15_PMCLN_89NMI, M15_NO_PMCLN
  R9 the same with NMI_FLG = 0: NMI stays masked (no unmask write), the caller's registers kept (L0 clobbers AL, CX, DX: a RED, not a regression)                  M15_NO_PMCLN
Every RED row runs on FULL (must PASS) and on each named RED build (must FAIL: CAUGHT). A build that cannot be built is COULD-NOT-RUN, never PASS.
Exit 1 on any FAIL, NOT CAUGHT or COULD-NOT-RUN."""
import sys, os, re, collections, pathlib
sys.path.insert(0, 'tests')
ROOT = pathlib.Path(__file__).resolve().parent.parent
from harness import *
from priv import P, PH
from screen import Screen
import test_m13_kbc as K13            # the 8042 model KM (importing runs no test: its main is guarded)

BOARDS = ('pb686', '86box-neat')
args = sys.argv[1:]
boards = [a for a in args if a in BOARDS] or list(BOARDS)
rows = [a for a in args if a[:1] == 'R'] or ['R%d' % i for i in range(1, 10)]
tally = collections.Counter()
def rd(m, a, n=2): return int.from_bytes(m.mem(a, n), 'little')
def R(m, r): return m.uc.reg_read(r)

_B = {}
def B(defs, board):
    k = (tuple(defs), board)
    if k not in _B:
        try: _B[k] = build(tuple(defs), board=board)
        except SystemExit as e: _B[k] = None; print('     build of', board, defs, 'failed:', str(e)[-300:])
    return _B[k]

class PM(K13.KM):
    def __init__(s, img, syms, cmos, **k):
        s.ibf, s.stall_after_data, s.deaf_after_reset = False, False, False
        s.text, s.marks, s.p80log, s.order = [], {}, [], []
        super().__init__(img, syms, cmos, **k)
        uc = s.uc
        for name in ('a20_final', 'ser_post_end', 'int19', 'post_say'):
            if name in syms:
                a = 0xF0000 + syms[name]
                def cb(uc_, addr, size, ud, name=name):
                    s.marks.setdefault(name, []).append(len(s.text)); s.order.append(name)
                    if name == 'a20_final' and getattr(s, 'deaf_at_final', False): s.ibf = True
                uc.hook_add(UC_HOOK_CODE, cb, None, a, a)
        a = 0xF0000 + syms['putc']
        uc.hook_add(UC_HOOK_CODE, lambda uc_, addr, size, ud: s.text.append(chr(uc_.reg_read(UC_X86_REG_AX) & 0xFF)), None, a, a)
    def _in(s, uc, port, size, ud):
        v = super()._in(uc, port, size, ud)
        if port == 0x64 and s.ibf: v |= 2
        return v
    def _out(s, uc, port, size, val, ud):
        if port == 0x80: s.p80log.append((len(s.text), val & 255))
        if port in (0x60, 0x64) and s.ibf:
            s.log.append(('lost', port, val & 255)); return             # the 8042 takes nothing while its input buffer is full
        was_out = port == 0x60 and s.expect == 'out'
        super()._out(uc, port, size, val, ud)
        if was_out and s.stall_after_data: s.ibf = True; s.stall_after_data = False

def mk(board, defs):
    b = B(defs, board)
    if b is None: return None
    img, syms = b
    c = K13.cmos_b1(False)
    m = PM(img, syms, c, port=0x49, ram_kb=2048)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    m.add_card(0x3D4)
    m.syms = syms
    return m

def post(m, max_insn=150_000_000):
    fin = 0xF0000 + m.syms['int19']
    cs, ip = m.boot(fin, max_insn=max_insn, max_resets=40)
    m.reached = (cs << 4) + ip == fin
    return m

_P = {}
def posted(board, defs):
    """one cold POST per build, reused by the INT 15h rows (each row sets the state it needs)"""
    k = (board, tuple(defs))
    if k not in _P:
        m = mk(board, defs)
        _P[k] = None if m is None else post(m)
        if _P[k] is not None and not _P[k].reached: print('     POST of', board, defs, 'did not reach INT 19h'); _P[k] = None
    m = _P[k]
    if m is not None: m.ibf = m.stall_after_data = m.deaf_after_reset = False; m.p61_in = None; m.latch = False
    return m

RET = 0x5200
def desc(limit, base, acc): return limit.to_bytes(2, 'little') + (base & 0xFFFF).to_bytes(2, 'little') + bytes([(base >> 16) & 255, acc, 0, 0])
def regs(m):
    return {k: R(m, v) for k, v in (('ax', UC_X86_REG_AX), ('fl', UC_X86_REG_EFLAGS), ('cs', UC_X86_REG_CS), ('ip', UC_X86_REG_EIP), ('cr0', UC_X86_REG_CR0),
                                    ('ds', UC_X86_REG_DS), ('es', UC_X86_REG_ES), ('ss', UC_X86_REG_SS), ('sp', UC_X86_REG_SP))}
def go87(m, flags, words=16, until=RET):
    """INT 15h 87h, `words` words from 2 0000h to 11 0000h; the frame returns to 0000:RET with FLAGS = `flags`; follows the CPU reset of the 09h return"""
    TB = 0x9000
    t = bytes(16) + desc(words * 2 - 1, 0x20000, 0x93) + desc(words * 2 - 1, 0x110000, 0x93) + bytes(16)
    m.uc.mem_write(TB, t + bytes(0x30 - len(t)))
    m.uc.mem_write(0x20000, bytes((i * 5 + 3) & 255 for i in range(words * 2))); m.uc.mem_write(0x110000, bytes(words * 2))
    m.uc.mem_write(RET, b'\xF4')
    uc = m.uc
    for r, v in ((UC_X86_REG_AX, 0x8700), (UC_X86_REG_CX, words), (UC_X86_REG_ES, 0), (UC_X86_REG_SI, TB), (UC_X86_REG_DS, 0x40), (UC_X86_REG_SS, 0x30), (UC_X86_REG_SP, 0xFA), (UC_X86_REG_CS, 0xF000)):
        uc.reg_write(r, v)
    uc.mem_write(0x3FA, RET.to_bytes(2, 'little') + (0).to_bytes(2, 'little') + flags.to_bytes(2, 'little'))
    uc.reg_write(UC_X86_REG_EFLAGS, 2)
    pc = 0xF0000 + rd(m, 0x15 * 4)
    m.d1_at_reset = None; n = 0
    while n < 4:
        m.reset_req = False
        uc.emu_start(pc, until, 0, 6_000_000)
        if m.reset_req:
            m.reset(); pc = 0xFFFF0; n += 1; m.d1_at_reset = len(m.d1)
            if m.deaf_after_reset: m.ibf = True
            continue
        break
    r = regs(m); r['back'] = (r['cs'] << 4) + r['ip'] == until; r['resets'] = n
    r['moved'] = m.mem(0x110000, words * 2) == m.mem(0x20000, words * 2)
    return r
def ahcf(r): return r['ax'] >> 8, r['fl'] & 1
IFB = 0x200

# ---------------------------------------------------------------------------------------------------- the rows: each returns (ok, evidence) or None (could not run)
def r1(board, defs, flags, pre_ah=None):
    m = posted(board, defs)
    if m is None: return None
    m.a20 = False; m.deaf_after_reset = True
    if pre_ah == 1: m.p61_in = 0x40                                   # an I/O channel check latched during the move: 87h's own answer is 01h before the close
    r = go87(m, flags)
    m.ibf = False; m.p61_in = None
    ah, cf = ahcf(r); want = 1 if pre_ah == 1 else 3
    return (r['back'] and r['resets'] == 1 and cf == 1 and ah == want and (r['fl'] & IFB) == (flags & IFB)), \
        f'back={r["back"]} resets={r["resets"]} AH={ah:02X} (want {want:02X}) CF={cf} IF={r["fl"] >> 9 & 1} (caller {flags >> 9 & 1}) A20 flag={rd(m, PH("A20_FLG"), 1)}'
def r2(board, defs, flags):
    m = posted(board, defs)
    if m is None: return None
    m.a20 = False
    r = go87(m, flags); ah, cf = ahcf(r)
    return (r['back'] and ah == 0 and cf == 0 and r['moved'] and not m.a20 and rd(m, PH('A20_FLG'), 1) == 0 and (r['fl'] & IFB) == (flags & IFB)), \
        f'AH={ah:02X} CF={cf} moved={r["moved"]} a20={m.a20} A20_FLG={rd(m, PH("A20_FLG"), 1)} IF={r["fl"] >> 9 & 1} (caller {flags >> 9 & 1})'
GT = 0x9100
def go89(m, flags, until=None):
    gdt = bytes(8) + (0x3F).to_bytes(2, 'little') + (GT).to_bytes(3, 'little') + bytes([0x93, 0, 0]) + (0x07).to_bytes(2, 'little') + (0x9200).to_bytes(3, 'little') + bytes([0x93, 0, 0]) \
        + desc(0xFFFF, 0, 0x93) + desc(0xFFFF, 0x10000, 0x93) + desc(0xFFFF, 0x300, 0x93) + desc(0xFFFF, 0, 0x9B) + bytes(8)
    m.uc.mem_write(GT, gdt); m.uc.mem_write(RET, b'\xF4')
    uc = m.uc
    for r, v in ((UC_X86_REG_AX, 0x8900), (UC_X86_REG_BX, 0x2028), (UC_X86_REG_ES, 0), (UC_X86_REG_SI, GT), (UC_X86_REG_DS, 0x40), (UC_X86_REG_SS, 0x30), (UC_X86_REG_SP, 0xFA), (UC_X86_REG_CS, 0xF000)):
        uc.reg_write(r, v)
    uc.mem_write(0x3FA, RET.to_bytes(2, 'little') + (0).to_bytes(2, 'little') + flags.to_bytes(2, 'little'))
    uc.reg_write(UC_X86_REG_EFLAGS, 2)
    uc.emu_start(0xF0000 + rd(m, 0x15 * 4), RET, 0, 6_000_000)
    r = regs(m); r['back'] = r['ip'] == RET and (r['cs'] == 0 or r['cr0'] & 1)
    return r
def r3(board, defs, flags):
    m = posted(board, defs)
    if m is None: return None
    m.a20 = False; m.ibf = True                                       # the 8042 takes nothing: A20 never opens
    r = go89(m, flags); m.ibf = False
    ah, cf = ahcf(r)
    keep = 0x0CD4                                                     # OF DF SF ZF AF PF ... of the caller (all but CF / IF / TF) are compared too
    return (r['back'] and r['cs'] == 0 and not r['cr0'] & 1 and ah == 0xFF and cf == 1 and (r['fl'] & IFB) == (flags & IFB)), \
        f'back={r["back"]} cs={r["cs"]:X} cr0={r["cr0"]:X} AH={ah:02X} CF={cf} IF={r["fl"] >> 9 & 1} (caller {flags >> 9 & 1}) flags={r["fl"]:04X} caller={flags:04X} other flags kept={(r["fl"] & keep) == (flags & keep)}'
def r4(board, defs):
    m = mk(board, defs)                                               # its own POST: the call leaves the machine in protected mode
    if m is None: return None
    post(m)
    if not m.reached: return False, 'POST did not reach INT 19h'
    m.a20 = False
    for p, v in ((0x21, 0xB8), (0xA1, 0x9D)): m.imr[p] = v              # masks the call must put back (values chosen by the test, read back from the model)
    masks0 = dict(m.imr)
    r = go89(m, 0x202, until=RET)
    ok = (r['cr0'] & 1 and (r['cs'], r['ds'], r['es'], r['ss']) == (0x30, 0x18, 0x20, 0x28) and r['ax'] == 0 and not r['fl'] & (IFB | 1) and m.a20 and m.imr == masks0)
    return ok, f'cr0={r["cr0"]:X} cs={r["cs"]:X} ds={r["ds"]:X} es={r["es"]:X} ss={r["ss"]:X} ax={r["ax"]:04X} fl={r["fl"]:04X} a20={m.a20} masks={m.imr} (before {masks0})'
def a20to(m):
    """the A20-TO row of the image's own postcond_tab: (checkpoint code, label offset) located by the label of s_a20to; the text from the image"""
    img = bytes(m.mem(0xF0000, 0x10000)); lab = m.syms['s_a20to']; t = m.syms['postcond_tab']
    code = None
    for i in range(64):
        row = img[t + 12 * i: t + 12 * i + 12]
        if int.from_bytes(row[4:6], 'little') == lab: code = row[0]; break
    txt = img[lab: img.index(b'\0', lab)].decode('latin-1')
    return code, txt
def r5(board, defs, fail=True):
    m = mk(board, defs)
    if m is None: return None
    m.deaf_at_final = fail
    post(m)
    code, txt = a20to(m)
    fin = m.marks.get('a20_final', [None])[-1]
    after = ''.join(m.text[fin:]) if fin is not None else ''
    n = after.count(txt.rstrip('\r\n'))
    p80 = [v for at, v in m.p80log if fin is not None and at >= fin]
    sp = m.marks.get('ser_post_end', [None])[-1]
    order = 'a20_final' in m.order and 'ser_post_end' in m.order and m.order.index('a20_final') < m.order.index('ser_post_end')
    if fail:
        ok = m.reached and n == 1 and code in p80 and order
        return ok, f'reached INT 19h={m.reached}; after a20_final: {n} x "{txt.rstrip()}", checkpoints {[hex(v) for v in p80]} (A20-TO = {code:02X}h); a20_final before ser_post_end={order}'
    ok = m.reached and n == 0 and not m.a20 and code not in p80
    return ok, f'healthy 8042: reached={m.reached} A20-TO lines after a20_final={n} a20 at INT 19h={m.a20}'
def speed_line(board):
    """does the board have a CPU speed line? From its profile (boards/<board>/profile.inc defines ATLAS_SPEED_CTL), not from the build's symbols (D120, 2026-10-21)"""
    return re.search(r'^\s*%define\s+ATLAS_SPEED_CTL\b', (ROOT / 'boards' / board / 'profile.inc').read_text(encoding='utf-8', errors='replace'), re.M) is not None
def r6(board, defs):
    m = posted(board, defs)
    if m is None: return None
    have = 'SPD_CUR' in P and 'spd_apply' in m.syms
    if not speed_line(board):
        return 'NA' if not have else (False, 'the profile has no ATLAS_SPEED_CTL but the build has the speed code (SPD_CUR / spd_apply): the N/A would hide it')
    if not have:      # until 2026-10-21 this read N/A, so a pb686 build that lost the speed code passed R6
        return False, 'boards/%s/profile.inc defines ATLAS_SPEED_CTL but SPD_CUR / spd_apply is absent from this build' % board
    k = rd(m, PH('KBC_OUT'), 1); want = (~k) & 4                        # the opposite of the POST copy's speed bit: only the shadow can supply it
    m.uc.mem_write(PH('SPD_CUR'), bytes([0x80 | want]))
    m.a20 = False; m.stall_after_data = False
    # arm the stall for the close only: the open at 87h entry must succeed
    m.deaf_after_reset = False
    orig = m.reset
    def reset_and_arm():
        orig(); m.stall_after_data = True
    m.reset = reset_and_arm
    try: r = go87(m, 0x202)
    finally: m.reset = orig
    m.ibf = False; m.stall_after_data = False
    w = m.d1[m.d1_at_reset:] if m.d1_at_reset is not None else []
    ah, cf = ahcf(r)
    m.uc.mem_write(PH('SPD_CUR'), bytes([0]))
    return (r['back'] and len(w) == 1 and (w[0] & 4) == want and not w[0] & 2 and cf == 1), \
        f'KBC_OUT={k:02X} SPD_CUR={0x80 | want:02X}; close data byte(s) after the reset {[hex(v) for v in w]} (bit 2 want {want >> 2}); AH={ah:02X} CF={cf}'
def r7(board, defs, dead):
    m = posted(board, defs)
    if m is None: return None
    m.a20 = True; m.port |= 2; m.deaf_after_reset = dead
    n0 = len(m.log)
    r = go87(m, 0x202); m.ibf = False
    gate = [e for e in m.log[n0:] if e[:2] == ('cmd', 0xD1) or e[0] == 'lost']
    ah, cf = ahcf(r)
    a20 = m.a20
    ok = r['back'] and ah == 0 and cf == 0 and a20 and not gate and r['moved']
    m.a20 = False; m.port &= ~2
    return ok, f'{"8042 dead after the reset; " if dead else ""}AH={ah:02X} CF={cf} a20 after={a20} gate traffic={gate} moved={r["moved"]}'

def r8(board, defs, nmi):
    m = posted(board, defs)
    if m is None: return None
    m.a20 = False; m.ibf = True                                       # the 8042 takes nothing: A20 never opens
    m.uc.mem_write(PH('NMI_FLG'), bytes([nmi]))
    gdt = bytes(0x40)
    m.uc.mem_write(GT, gdt); m.uc.mem_write(RET, b'\xF4')
    uc = m.uc
    want = {UC_X86_REG_AX: 0x89A5, UC_X86_REG_BX: 0x2028, UC_X86_REG_CX: 0x1357, UC_X86_REG_DX: 0x2468, UC_X86_REG_SI: GT, UC_X86_REG_DI: 0x7531,
            UC_X86_REG_BP: 0x8642, UC_X86_REG_DS: 0x0777, UC_X86_REG_ES: 0}
    for r, v in want.items(): uc.reg_write(r, v)
    uc.reg_write(UC_X86_REG_SS, 0x30); uc.reg_write(UC_X86_REG_SP, 0xFA); uc.reg_write(UC_X86_REG_CS, 0xF000)
    flags = 0x08D6
    uc.mem_write(0x3FA, RET.to_bytes(2, 'little') + (0).to_bytes(2, 'little') + flags.to_bytes(2, 'little'))
    uc.reg_write(UC_X86_REG_EFLAGS, 2)
    n0 = len(m.pw)
    uc.emu_start(0xF0000 + rd(m, 0x15 * 4), RET, 0, 6_000_000)
    m.ibf = False
    w70 = [v for p, v in m.pw[n0:] if p == 0x70]
    got = {r: R(m, r) for r in want}
    diff = [hex(r) for r in want if (got[r] if r != UC_X86_REG_AX else got[r] & 0xFF) != (want[r] if r != UC_X86_REG_AX else want[r] & 0xFF)]
    ah = got[UC_X86_REG_AX] >> 8; fl = R(m, UC_X86_REG_EFLAGS) & 0x0FD7
    back = R(m, UC_X86_REG_CS) == 0 and R(m, UC_X86_REG_EIP) == RET and R(m, UC_X86_REG_SS) == 0x30 and R(m, UC_X86_REG_SP) == 0xFA + 6
    nmi_ok = bool(w70) and (not w70[-1] & 0x80) if nmi else (bool(w70) and w70[-1] & 0x80)
    m.uc.mem_write(PH('NMI_FLG'), bytes([1]))
    ok = back and ah == 0xFF and fl == (flags | 1) and not diff and nmi_ok
    return ok, f'NMI_FLG={nmi}: port 70h writes {[hex(v) for v in w70]} (last bit 7 {"clear" if w70 and not w70[-1] & 0x80 else "set"}); AH={ah:02X} flags={fl:04X} (want {flags | 1:04X}); registers changed: {[k for k in ("AL", "BX", "CX", "DX", "SI", "DI", "BP", "DS", "ES") if hex(dict(zip(("AL","BX","CX","DX","SI","DI","BP","DS","ES"), want))[k]) in diff]}; back with SS:SP={back}'

RED_OF = {'R1': ('M15_NO_PMCLN',), 'R2': ('BUG_87_NO_A20_RESTORE',), 'R3': ('M15_NO_PMCLN',), 'R4': ('BUG_89_NOMASK',), 'R5': ('M15_NO_PMCLN',),
          'R6': ('BUG_M15_NOSHADOW', 'M15_NO_PMCLN'), 'R7': ('BUG_M15_PMCLN_CLOSEALL',), 'R8': ('BUG_M15_PMCLN_89NMI', 'M15_NO_PMCLN'), 'R9': ('M15_NO_PMCLN',)}
def cases(row):
    if row == 'R1': return [('R1 87h close fails, caller IF=%d' % (f >> 9 & 1), (lambda b, d, f=f: r1(b, d, f))) for f in (0x002, 0x202)]
    if row == 'R2': return [('R2 87h success, caller IF=%d' % (f >> 9 & 1), (lambda b, d, f=f: r2(b, d, f))) for f in (0x002, 0x202)]
    if row == 'R3': return [('R3 89h A20 will not open, caller FLAGS=%04X (IF=%d)' % (f, f >> 9 & 1), (lambda b, d, f=f: r3(b, d, f))) for f in (0x0002, 0x08D6)]
    if row == 'R4': return [('R4 89h success', r4)]
    if row == 'R5': return [('R5 a20_final close fails', r5)]
    if row == 'R6': return [('R6 failing close keeps the SPD_CUR speed bit', r6)]
    if row == 'R7': return [('R7 A20 open by the caller', lambda b, d: r7(b, d, False)), ('R7b A20 open by the caller, 8042 dead after the reset', lambda b, d: r7(b, d, True))]
    if row == 'R9': return [('R9 89h A20 will not open, NMI_FLG=0: NMI stays masked, caller registers kept', lambda b, d: r8(b, d, 0))]
    if row == 'R8': return [('R8 89h A20 will not open, NMI_FLG=1: NMI unmasked again, caller registers kept', lambda b, d: r8(b, d, 1))]
    return []
REG = {'R1': [('R1b 87h close fails after an IOCHK latch (01h kept; L0 already answers 01h, CF = 1)', lambda b, d: r1(b, d, 0x202, pre_ah=1))],
       'R3': [('R3b 89h A20 will not open, caller FLAGS=0202 (IF=1: L0 forces IF=1, so this half is a regression row)', lambda b, d: r3(b, d, 0x0202))],
       'R5': [('R5c control: healthy 8042 at a20_final', lambda b, d: r5(b, d, fail=False))]}

def line(tag, name, res):
    if res is None: tally['COULD-NOT-RUN'] += 1; print('COULD-NOT-RUN', tag, name); return
    if res == 'NA': tally['N/A'] += 1; print('N/A', tag, name, '| no speed line on this board (its profile.inc has no ATLAS_SPEED_CTL; the build has no SPD_CUR / spd_apply)'); return
    ok, ev = res
    print(('PASS' if ok else 'FAIL'), tag, name, '|', ev); tally['PASS' if ok else 'FAIL'] += 1
def red(tag, name, res):
    if res is None: tally['COULD-NOT-RUN'] += 1; print('COULD-NOT-RUN', tag, name); return
    if res == 'NA': tally['N/A'] += 1; print('N/A', tag, name); return
    ok, ev = res
    print(('CAUGHT' if not ok else 'NOT CAUGHT'), tag, name, '|', ev); tally['CAUGHT' if not ok else 'NOT CAUGHT'] += 1

if __name__ == '__main__':
    for board in boards:
        for row in rows:
            for name, fn in REG.get(row, []):
                for defs, tag in (((), board + ' FULL'), (('-DM15_NO_PMCLN',), board + ' NO_PMCLN')):
                    line(tag, name, fn(board, defs))
            for name, fn in cases(row):
                line(board + ' FULL', name, fn(board, ()))
                for d in RED_OF[row]:
                    red(board + ' ' + d, name, fn(board, ('-D' + d,)))
    print('TALLY', dict(tally))
    build((), board='pb686')                                        # leave the FULL pb686 test image last (vbuild convention)
    sys.exit(1 if tally['FAIL'] or tally['NOT CAUGHT'] or tally['COULD-NOT-RUN'] else 0)
