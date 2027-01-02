# SPDX-License-Identifier: MIT
"""M17 B2-01 (the owner T-08, D143): INT 15h AH = 80h (device open), 81h (device close), 82h (program termination) succeed.   Evidence label: U (a model of the CPU, RAM,
the 8042 and the POST-built IVT; not 86Box, not iron).
    python tests/test_m17_int15_8x.py [pb686|86box-neat|both]
The return value is the IBM AT's, from the own-words note kb/bios-anatomy/prior-art-m17-int15-80h-82h.md section 1: AH = 00h, CF = 0, ZF = 1, IF = 1 (the flags the
far return gives back are the live ones, not the caller's pushed word), AL, BX, CX, DX, SI, DI, BP, DS, ES unchanged.  Before this change the three fell to the
"unsupported" exit (AH = 86h, CF = 1).
Rows (each board, after a real POST; the registers get distinct values and the entry flags are chosen to catch a leak of the caller's flags or of the entry flags):
  S1  80h, 81h, 82h: AH = 0, CF = 0, ZF = 1, IF = 1, TF = 0; AL, BX, CX, DX, SI, DI, BP, DS, ES, SS unchanged; SP = entry SP + 6 (the far return dropped the flags word)
      - run twice: entry flags with CF, SF, OF, DF set and the pushed caller flags with CF set; and entry flags clear with DF clear.  DF comes back as it went in.
  S2  the neighbours still say unsupported (AH = 86h, CF = 1): 7Fh, 84h, 8Ah.  (Guards a test that accepts one function too many.)
REDs (the first board; each must make S1 or S2 FAIL):
  R0  the built image with -DM17_NO_INT15_8X (the M16 configuration): S1 fails
  R1  the 82h compare patched to 84h (82h unsupported, S2 sees 84h succeed);  R2  the 80h compare patched to 7Fh;  R6  the 81h compare patched to 8Ah
  R3  the success exit's `clc` patched to `stc`;  R4  its `retf 2` patched to `iret` (the caller's pushed CF comes back);  R5  its `xor ah, ah` patched to NOPs
Exit 1 on a FAIL or a RED not caught; 2 on COULD-NOT-RUN only."""
import sys, time, pathlib, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests'))
from harness import *
from memmodel import B1M, cmos_b1
from unicorn.x86_const import (UC_X86_REG_AX, UC_X86_REG_BX, UC_X86_REG_CX, UC_X86_REG_DX, UC_X86_REG_SI, UC_X86_REG_DI, UC_X86_REG_BP,
                               UC_X86_REG_DS, UC_X86_REG_ES, UC_X86_REG_SS, UC_X86_REG_SP, UC_X86_REG_CS, UC_X86_REG_EFLAGS)

BOARDS = ('pb686', '86box-neat')
args = sys.argv[1:]
boards = [a for a in args if a in BOARDS] or list(BOARDS)
tally = collections.Counter()
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:600])
def red(name, failed, msg=''):
    tally['PASS' if failed else 'FAIL'] += 1
    print('PASS RED' if failed else 'FAIL RED NOT CAUGHT', name, '|', str(msg)[:600])
def cnr(name, why):
    tally['CNR'] += 1
    print('COULD-NOT-RUN', name, '|', why)

CF, PF, ZF, SF, TF, IF, DF, OF = 0x1, 0x4, 0x40, 0x80, 0x100, 0x200, 0x400, 0x800
REGS = (('bx', UC_X86_REG_BX, 0x1357), ('cx', UC_X86_REG_CX, 0x2468), ('dx', UC_X86_REG_DX, 0x369C), ('si', UC_X86_REG_SI, 0x48D0),
        ('di', UC_X86_REG_DI, 0x5AE1), ('bp', UC_X86_REG_BP, 0x6B02), ('ds', UC_X86_REG_DS, 0x0050), ('es', UC_X86_REG_ES, 0x1234))
SP0 = 0x100 - 6
# (label, flags live at entry (the INT gate already cleared IF and TF), flags word the INT pushed)
FLAGSETS = (('CF+SF+OF+DF live, caller CF pushed', 0x0002 | CF | SF | OF | DF, 0x0002 | CF | SF | OF | DF | IF),
            ('all clear live, DF clear', 0x0002, 0x0002 | IF))


def posted(img, syms):
    m = B1M(img, syms, cmos_b1(), ram_kb=1024, poison=False)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], b'\xC3')
    m.add_card(0x3D4); m.ide = None; m.extra = []
    cs, ip = m.boot(0xF0000 + syms['int19'], max_insn=150_000_000, max_resets=40)
    m.reached = (cs, ip) == (0xF000, syms['int19'])
    return m


def call15(m, ah, live, pushed, al=0xA5):
    uc = m.uc
    uc.reg_write(UC_X86_REG_AX, ah << 8 | al)
    for _n, r, v in REGS: uc.reg_write(r, v)
    uc.reg_write(UC_X86_REG_SS, 0x30); uc.reg_write(UC_X86_REG_SP, SP0)
    uc.mem_write(0x300 + SP0, m.stub.to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little') + pushed.to_bytes(2, 'little'))
    off, seg = int.from_bytes(uc.mem_read(0x15 * 4, 2), 'little'), int.from_bytes(uc.mem_read(0x15 * 4 + 2, 2), 'little')
    uc.reg_write(UC_X86_REG_CS, seg); uc.reg_write(UC_X86_REG_EFLAGS, live)
    uc.emu_start((seg << 4) + off, 0xF0000 + m.stub, 0, 2_000_000)
    r = {'ax': uc.reg_read(UC_X86_REG_AX), 'fl': uc.reg_read(UC_X86_REG_EFLAGS), 'ss': uc.reg_read(UC_X86_REG_SS), 'sp': uc.reg_read(UC_X86_REG_SP)}
    for n, reg, _v in REGS: r[n] = uc.reg_read(reg)
    return r


def s1(m):
    """-> (ok, evidence) for 80h, 81h, 82h under both flag sets"""
    bad, ev = [], []
    for ah in (0x80, 0x81, 0x82):
        for lab, live, pushed in FLAGSETS:
            r = call15(m, ah, live, pushed)
            probs = []
            if r['ax'] >> 8 != 0: probs.append('AH=%02X' % (r['ax'] >> 8))
            if r['ax'] & 255 != 0xA5: probs.append('AL=%02X' % (r['ax'] & 255))
            if r['fl'] & CF: probs.append('CF=1')
            if not r['fl'] & ZF: probs.append('ZF=0')
            if not r['fl'] & IF: probs.append('IF=0')
            if r['fl'] & TF: probs.append('TF=1')
            if (r['fl'] & DF) != (live & DF): probs.append('DF changed')
            for n, _reg, v in REGS:
                if r[n] != v: probs.append('%s=%04X' % (n, r[n]))
            if r['ss'] != 0x30 or r['sp'] != SP0 + 6: probs.append('SS:SP=%04X:%04X' % (r['ss'], r['sp']))
            ev.append('%02Xh[%s] AX=%04X FL=%04X' % (ah, lab[:6], r['ax'], r['fl']))
            if probs: bad.append('%02Xh [%s]: %s' % (ah, lab, ' '.join(probs)))
    return not bad, ('; '.join(bad) if bad else 'all six calls clean: ' + ' | '.join(ev[:2]) + ' ...')


def s2(m):
    bad = []
    for ah in (0x7F, 0x84, 0x8A):
        r = call15(m, ah, 0x0002, 0x0002 | IF)
        if r['ax'] >> 8 != 0x86 or not r['fl'] & CF: bad.append('%02Xh AH=%02X CF=%d' % (ah, r['ax'] >> 8, r['fl'] & 1))
    return not bad, ('; '.join(bad) if bad else '7Fh, 84h, 8Ah: AH=86h, CF=1')


def patched(img, lo, hi, old, new):
    seg = bytes(img[lo:hi]); i = seg.find(old)
    if i < 0 or seg.find(old, i + 1) >= 0: return None
    b = bytearray(img); b[lo + i:lo + i + len(new)] = new
    return bytes(b)


def main():
    t0 = time.time()
    for board in boards:
        first = board == boards[0]
        try: img, syms = build((), board=board)
        except SystemExit as e: cnr('%s build' % board, str(e)[-200:]); continue
        m = posted(img, syms)
        if not m.reached: cnr('%s POST' % board, 'did not reach INT 19h'); continue
        ok, ev = s1(m); check('S1 %s INT 15h 80h/81h/82h: AH=0, CF=0, ZF=1, IF=1, registers and DF kept, SP+6' % board, ok, ev)
        ok, ev = s2(m); check('S2 %s neighbours 7Fh, 84h, 8Ah still unsupported' % board, ok, ev)
        if not first: continue
        # R0: the M16 configuration
        try:
            bi, sy = build(('-DM17_NO_INT15_8X',), board=board)
            mr = posted(bi, sy)
            if not mr.reached: cnr('R0 %s' % board, 'POST of the M16 configuration did not reach INT 19h')
            else:
                okr, evr = s1(mr); red('R0 %s -DM17_NO_INT15_8X (M16 configuration): S1 fails' % board, not okr, evr)
                ok2, ev2 = s2(mr); check('R0b %s -DM17_NO_INT15_8X: S2 (neighbours) still passes, so the switch only moves 80h-82h' % board, ok2, ev2)
        except SystemExit as e: cnr('R0 %s' % board, 'build failed: %s' % str(e)[-200:])
        # R1..R5: patched copies of the built image.  Find the range test and the success exit inside int15 (symbols int15 .. int15.k4f).
        lo, hi = syms['int15'], syms.get('int15.k4f', syms['int15'] + 0x80)
        seg = bytes(img[lo:hi])
        # the dispatch: cmp ah,80h / je / cmp ah,81h / je / cmp ah,82h / je (three literal compares, 15 bytes)
        at = seg.find(b'\x80\xFC\x80\x74')
        okpat = at >= 0 and seg[at + 5:at + 8] == b'\x80\xFC\x81' and seg[at + 8] == 0x74 and seg[at + 10:at + 13] == b'\x80\xFC\x82' and seg[at + 13] == 0x74
        xr = b'\x30\xE4' if seg.count(b'\x30\xE4\xF8\xCA\x02\x00') == 1 else b'\x32\xE4'     # xor ah, ah (NASM picks 30h /r)
        tail = xr + b'\xF8\xCA\x02\x00'              # xor ah, ah / clc / retf 2: the shared success exit, the last thing before .k4f
        muts = (('R1 82h compare -> 84h', (lo + at + 12, 0x82, 0x84) if okpat else None, None),
                ('R2 80h compare -> 7Fh', (lo + at + 2, 0x80, 0x7F) if okpat else None, None),
                ('R6 81h compare -> 8Ah', (lo + at + 7, 0x81, 0x8A) if okpat else None, None),
                ('R3 clc -> stc', None, (tail, xr + b'\xF9\xCA\x02\x00')),
                ('R4 retf 2 -> iret', None, (tail, xr + b'\xF8\xCF\x90\x90')),
                ('R5 xor ah, ah -> NOPs', None, (tail, b'\x90\x90\xF8\xCA\x02\x00')))
        for tag, byte, blk in muts:
            if byte:
                p, old, new = byte
                if img[p] != old: cnr(tag, 'byte at %X is not %02X' % (p, old)); continue
                bi = bytearray(img); bi[p] = new; bi = bytes(bi)
            elif tag[:2] in ('R1', 'R2', 'R6'):
                cnr(tag, 'the three compares (cmp ah,80h / 81h / 82h, each with je) not found in int15: the change is not in this image'); continue
            else:
                bi = patched(img, lo, hi, *blk)
                if bi is None: cnr(tag, 'success exit (xor ah,ah / clc / retf 2) not found exactly once in int15'); continue
            mr = posted(bi, syms)
            if not mr.reached: cnr(tag, 'POST of the patched image did not reach INT 19h'); continue
            a, ea = s1(mr); b, eb = s2(mr)
            red('%s %s: S1 or S2 fails' % (tag, board), not (a and b), ea if not a else eb)
    print('--- %d PASS, %d FAIL, %d COULD-NOT-RUN in %.0fs' % (tally['PASS'], tally['FAIL'], tally['CNR'], time.time() - t0))
    sys.exit(1 if tally['FAIL'] else (2 if tally['CNR'] and not tally['PASS'] else 0))


if __name__ == '__main__':
    main()
