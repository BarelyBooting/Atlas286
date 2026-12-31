# SPDX-License-Identifier: MIT
"""tools/mfmfmt/MFMFMT.COM, the low-level format program for MFM disks under Atlas (0.95). The program runs in Unicorn with DOS (INT 21h) and the keyboard
(INT 16h) played by this script.

  C  the checked-in MFMFMT.COM is what NASM makes of mfmfmt.asm
  T  against a played INT 13h: every disk that is not an MFM disk of Atlas, every wrong word and Esc end without one Format; the track order, the interleave,
     the marked and the found bad tracks, the stop after eight bad tracks in a row and after an error that is not the surface
  A  against the real Atlas INT 13h and the controller model of tests/wd1003_model.py (ibm5170, 86box-neat): a whole small disk is formatted and reads back
  RED rows: the program with one check taken out must fail its row.

Usage: python tests/test_mfmfmt.py [--tool]      --tool = C, T and the RED rows only: no ROM is built or run"""
import collections, pathlib, shutil, subprocess, sys, tempfile
sys.path.insert(0, 'tests')
from unicorn import *
from unicorn.x86_const import *
ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = ROOT / 'tools/mfmfmt/mfmfmt.asm'
NASM = shutil.which('nasm') or r'C:\Program Files\NASM\nasm.exe'
tally = collections.Counter()
R = dict(ax=UC_X86_REG_AX, bx=UC_X86_REG_BX, cx=UC_X86_REG_CX, dx=UC_X86_REG_DX, es=UC_X86_REG_ES, ds=UC_X86_REG_DS, sp=UC_X86_REG_SP, ss=UC_X86_REG_SS, ip=UC_X86_REG_IP)
SEG, STUBS = 0x3000, 0x2F00            # the program's segment; three IRETs for INT 21h, 16h and 13h


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1; print('PASS' if ok else 'FAIL', name, '|', str(msg)[:400]); sys.stdout.flush()


def assemble(*subs):
    t = SRC.read_text(encoding='utf-8')
    for a, b in subs:
        assert t.count(a) == 1, (t.count(a), a)
        t = t.replace(a, b)
    d = pathlib.Path(tempfile.mkdtemp()); (d / 'm.asm').write_text(t, encoding='utf-8')
    try:
        subprocess.run([NASM, '-f', 'bin', str(d / 'm.asm'), '-o', str(d / 'm.com')], check=True); return (d / 'm.com').read_bytes()
    finally: shutil.rmtree(d)


def vector(uc, n, ud):
    """Unicorn does not walk the real-mode interrupt table"""
    ss, sp = uc.reg_read(R['ss']), uc.reg_read(R['sp']) - 6 & 0xFFFF; fl = uc.reg_read(UC_X86_REG_EFLAGS)
    uc.mem_write(ss * 16 + sp, b''.join((v & 0xFFFF).to_bytes(2, 'little') for v in (uc.reg_read(R['ip']), uc.reg_read(UC_X86_REG_CS), fl)))
    uc.reg_write(R['sp'], sp); uc.reg_write(UC_X86_REG_EFLAGS, fl & ~0x300)
    v = bytes(uc.mem_read(n * 4, 4)); uc.reg_write(UC_X86_REG_CS, int.from_bytes(v[2:], 'little')); uc.reg_write(R['ip'], int.from_bytes(v[:2], 'little'))


def run(uc, com, keys, int13=None, drive=0, args='', esc_at=None, budget=400_000_000):
    """the program with these keys -> (exit code, what it printed). A key string per question: the program throws away what was typed before a question"""
    out, st, q = [], {'code': None}, [list(k) for k in keys]
    uc.mem_write(SEG * 16, b'\xCD\x20' + bytes(126) + bytes([len(args)]) + args.encode() + b'\r'); uc.mem_write(SEG * 16 + 0x100, com)
    uc.mem_write(SEG * 16 + 0x100 + len(com), b'\xA5' * 8192)                     # DOS does not clear memory for a program
    uc.mem_write(STUBS, b'\xCF' * 3)
    for i, n in enumerate((0x21, 0x16) + ((0x13,) if int13 else ())): uc.mem_write(n * 4, (STUBS + i).to_bytes(2, 'little') + b'\0\0')
    g, s = (lambda r: uc.reg_read(R[r])), (lambda r, v: uc.reg_write(R[r], v & 0xFFFF))

    def flag(mask, on):
        a = g('ss') * 16 + g('sp') + 4; f = int.from_bytes(uc.mem_read(a, 2), 'little'); uc.mem_write(a, (f | mask if on else f & ~mask).to_bytes(2, 'little'))

    def hook(uc, a, size, ud):
        ah, al, dx = g('ax') >> 8, g('ax') & 255, g('dx')
        if a == STUBS:
            if ah == 9:
                p = g('ds') * 16 + dx; t = bytes(uc.mem_read(p, 1500)); out.append(t[:t.index(b'$')].decode('ascii'))
            elif ah == 2: out.append(chr(dx & 255))
            elif ah == 0x19: s('ax', ah << 8 | drive)
            elif ah == 0x4C: st['code'] = al; uc.emu_stop()
            else: raise AssertionError('INT 21h AH=%02X' % ah)
        elif a == STUBS + 1:
            text = ''.join(out)
            if ah == 1:
                esc = esc_at and text.endswith('Cylinder %d   ' % esc_at); st['esc'] = esc; flag(0x40, not esc)
            elif st.pop('esc', False): s('ax', 0x011B)
            else:
                assert q, 'the program waits for a key that this row does not have: ' + text[-200:]
                s('ax', 0x1C0D if not q[0] else (0x0100 | ord(q[0][0])))
                if q[0]: 
                    if q[0].pop(0) == '\x1b': q.pop(0)
                else: q.pop(0)
        elif int13:
            r = int13(uc, ah, al, g('cx') >> 8 | (g('cx') & 0xC0) << 2, dx >> 8, g('cx') & 63, dx & 127, g('es') * 16 + g('bx'))
            s('ax', r[0] << 8 | al); flag(1, r[0] or (len(r) > 1 and r[1] == 'cf'))
            if len(r) == 3: s('cx', r[1]); s('dx', r[2])
    if int13: h2 = uc.hook_add(UC_HOOK_INTR, vector)         # (the harness of the A rows has this itself)
    h = uc.hook_add(UC_HOOK_CODE, hook, None, STUBS, STUBS + 2)
    for r, v in (('ds', SEG), ('es', SEG), ('ss', SEG), ('sp', 0xFFFE), ('ax', 0)): s(r, v)
    uc.reg_write(UC_X86_REG_CS, SEG); uc.reg_write(UC_X86_REG_EFLAGS, 0x202)
    try: uc.emu_start(SEG * 16 + 0x100, 0, 0, budget)
    finally:
        uc.hook_del(h)
        if int13: uc.hook_del(h2)
    if st['code'] is None: raise AssertionError('the program did not end: ' + ''.join(out)[-200:])
    return st['code'], ''.join(out)


class Disk:
    """a played INT 13h with one MFM disk (or what `kind` says)"""
    def __init__(self, geo=(12, 4, 17), typ=47, n=1, bad=(), err=None, kind='mfm', rom=b'Atlas 286 BIOS v0.95', tab=None, geo08=None, edd=False):
        self.geo, self.bad, self.err, self.kind, self.edd = geo, set(bad), err, kind, edd
        self.fmt, self.ver, self.probe, self.g8 = [], [], 0, geo08 or geo
        self.uc = uc = Uc(UC_ARCH_X86, UC_MODE_16); uc.mem_map(0, 0x100000)
        uc.mem_write(0xF8100, b'Atlas 28 is not it. ' + rom); uc.mem_write(0x475, bytes([n]))
        row = lambda g, t: g[0].to_bytes(2, 'little') + bytes([g[1], 0, 0, 0xFF, 0xFF, 0, 0, 0, 0, 0, 0, 0, g[2], t])
        for v in (0x41, 0x46): uc.mem_write(v * 4, b'\x40\0\0\x90'); 
        uc.mem_write(0x90040, row(geo, typ))
        if 1 <= typ <= 23: uc.mem_write(0xFE401 + 16 * (typ - 1), row(tab or geo, 0))

    def __call__(self, uc, ah, al, c, h, s, u, buf):
        cy, hd, sp = self.g8
        if ah == 8: m = cy - 2; return 0, (m & 255) << 8 | m >> 2 & 0xC0 | sp, (hd - 1) << 8 | 1
        if ah == 0x41: return (0,) if self.edd else (1,)
        if ah == 5:
            t = bytes(uc.mem_read(buf, 512)); e = [(t[2 * i], t[2 * i + 1]) for i in range(self.geo[2])]
            if self.kind == 'ide': return (0x0C,)
            if sorted(x[1] for x in e) != list(range(1, self.geo[2] + 1)) or any(x[0] not in (0, 0x80) for x in e): self.probe += 1; return (1,)
            if self.err and self.err[0] == 5 and self.err[1:3] == (c, h): return (self.err[3],)
            self.fmt.append((u, c, h, e[0][0], [x[1] for x in e])); assert not any(t[2 * self.geo[2]:]); return (0,)
        if ah == 4:
            assert al == self.geo[2] and s == 1
            self.ver.append((c, h))
            if self.err and self.err[0] == 4 and self.err[1:3] == (c, h): return (self.err[3],)
            return (self.bad_code(c, h),) if (c, h) in self.bad else (0,)
        raise AssertionError('INT 13h AH=%02X' % ah)

    def bad_code(self, c, h): return (2, 4, 0x0A, 0x10, 0x11)[(c + h) % 5]


def order(n, spt=17):
    t, p = [0] * spt, 0
    for s in range(1, spt + 1):
        while t[p]: p = (p + 1) % spt
        t[p] = s; p = (p + n) % spt
    return t


GO = ['0', '', '', 'format 0']                     # drive 0, interleave Enter, no bad track, the words (small letters do)


def go(com, d, keys=GO, **k): c, t = run(d.uc, com, keys, d, **k); return c, t


def t_refuse(com):
    out = []
    for nm, d, k in (('IDE table byte 0', Disk(typ=0), {}), ('type 24', Disk(typ=24), {}), ('no disk counted', Disk(n=0), {}), ('another BIOS', Disk(rom=b'Some 286 BIOS'), {}),
                     ('not the ROM table', Disk(typ=2, tab=(12, 5, 17)), {}), ('AH=08h differs', Disk(geo08=(12, 5, 17)), {}), ('has EDD', Disk(edd=True), {}), ('5 heads of 17', Disk((12, 17, 17)), {}),
                     ('from C:', Disk(), dict(drive=2)), ('an argument', Disk(), dict(args=' /?'))):
        c, t = go(com, d, keys=[], **k)
        if c != 1 or d.fmt or d.probe: out.append((nm, c, t[-80:]))
    d = Disk(kind='ide'); c, t = go(com, d)
    if c != 1 or 'Nothing was written' not in t: out.append(('IDE at the last question', c, t[-80:]))
    return not out, out


def t_words(com):
    out = []
    for w in ('', 'FORMAT', 'FORMAT 1', 'FORMAT  0', 'FORMAT 00', 'Y', '\x1b', 'FORMAT 0 '):
        d = Disk(); c, t = go(com, d, GO[:3] + [w])
        if c != 1 or d.fmt or 'Nothing was written' not in t: out.append((w, c, len(d.fmt)))
    for i in range(3):
        d = Disk(); c, t = go(com, d, GO[:i] + ['\x1b'])
        if c != 1 or d.fmt: out.append(('Esc', i, c))
    return not out, out


def t_order(com):
    out = []
    for geo, typ, il in (((12, 4, 17), 47, ''), ((9, 15, 17), 47, '1'), ((10, 8, 26), 47, '5'), ((306, 4, 17), 1, '2'), ((5, 9, 63), 47, '4')):
        d = Disk(geo, typ); c, t = go(com, d, ['0', il, '', 'FORMAT 0'])
        want = [(cy, h) for g in range(0, geo[1], 8) for cy in range(geo[0]) for h in range(g, min(g + 8, geo[1]))]
        o = order(int(il or 3), geo[2])
        if c or [x[1:3] for x in d.fmt] != want or d.ver != want or any(x[0] or x[3] or x[4] != o for x in d.fmt) or 'No bad tracks' not in t or d.probe != 1: out.append((geo, il, c, len(d.fmt), d.fmt[:1], t[-200:]))
        if geo == (306, 4, 17) and ': type 1, 306 cylinders, 4 heads, 17 sectors, 10 MB' not in t: out.append(t[:400])
    d = Disk(n=2); c, t = go(com, d, ['1', '', '', 'FORMAT 1'])
    if c or {x[0] for x in d.fmt} != {1}: out.append(('drive 1', c))
    return not out, out


def t_bad(com):
    out = []
    d = Disk((12, 9, 17), bad={(3, 2), (11, 8)}); c, t = go(com, d, ['2', 'x', '0', '9', '3', '5,1', '12,0', '3,9', '7 8', '5', 'a,b', '99999,1', '0,3', '', 'FORMAT 0'])
    f = [(x[1], x[2], x[3]) for x in d.fmt]; typed, found = {(5, 1), (7, 8), (0, 3)}, {(3, 2), (11, 8)}
    if c or {x[:2] for x in f if x[2]} != typed | found or [x[2] for x in f if x[:2] in found] != [0, 0x80] * 2 or any(f.count((a, b, 0x80)) != 1 or (a, b, 0) in f for a, b in typed) or typed & set(d.ver): out.append((c, [x for x in f if x[2]]))
    if t.count('Not a track of this drive') != 5 or any('from your list: %d,%d\r' % x not in t for x in typed) or any('did not read back: %d,%d\r' % x not in t for x in found): out.append(t[-300:])
    d = Disk(bad={(0, 0)}); c, t = go(com, d)
    if c or 'Track 0,0 is bad' not in t: out.append(('0,0', c))
    return not out, (out, t[-260:] if out else '')


def t_stop(com):
    out = []
    d = Disk(bad={(c, h) for c in range(2, 12) for h in range(4)}); c, t = go(com, d)
    if c != 2 or 'Eight bad tracks in a row' not in t or len({x[1:3] for x in d.fmt}) != 16 or 'only partly' not in t: out.append(('row', c, len(d.fmt), t[-200:]))
    for e in ((4, 3, 1, 0x80), (4, 3, 1, 0xCC), (5, 3, 1, 0x40), (4, 3, 1, 0xAA)):
        d = Disk(err=e); c, t = go(com, d)
        if c != 2 or 'error %02Xh at track 3,1' % e[3] not in t or (3, 2) in [x[1:3] for x in d.fmt] or any(x[3] for x in d.fmt): out.append((e, c, t[-200:]))
    d = Disk(); c, t = go(com, d, esc_at=6)
    if c != 2 or max(x[1] for x in d.fmt) != 5 or 'Stopped' not in t: out.append(('Esc', c, d.fmt[-1:]))
    return not out, out


REDS = [('the table byte is not looked at', ('        cmp cl, 47\n        je .g\n', '        jmp .g\n'), t_refuse), ('EDD does not refuse', ('        jnc .no\n        pop es\n        clc', '        pop es\n        clc'), t_refuse), ('the last question is not asked', ('        jnc .no\n        cmp ah, 0x01\n        je .fmt\n', '        jmp .fmt\n'), t_refuse),
        ('from C: allowed', ('        cmp al, 2\n        jb .fl\n', '        jmp .fl\n'), t_refuse), ('any words do', ('        repe cmpsb\n        je .sure\n', '        jmp .sure\n'), t_words),
        ('heads in one pass', ('        test al, 7\n        jz .hx\n', ''), t_order), ('not read back', ('        jc .bad\n        mov byte [inrow], 0\n', '        mov byte [inrow], 0\n'), t_bad),
        ('no limit in a row', ('        je stop\n        mov di, found', '        mov di, found'), t_stop), ('every error is the surface', ('        repne scasb\n        jne fail\n', ''), t_stop)]


def a_rom(com, board):
    import test_mfm as M
    from wd1003_model import Wd1003, Drive
    out = []
    w = Wd1003(Drive(20, 10, 17, formatted=False), None, allow_format=True); m = M.mach(board, w, M.cmos(47, user={0: (20, 10, 65535, 17)})); w.log.clear()
    com_key = run(m.uc, com, ['0', '', '3,9', '', 'FORMAT 0'], budget=4_000_000_000); c, t = com_key
    f = [x[2:4] for x in w.log if x[0] == 'format']
    if c or sorted(f) != [(a, b) for a in range(20) for b in range(10)] or w.bad: out.append((c, len(f), w.bad[:3], t[-300:]))
    for cy, h, st in ((0, 0, 0), (19, 9, 0), (7, 8, 0), (3, 9, 0x0A)):
        r = M.i13(m, 2, 1, cy, h, 5)
        if M.AH(r) != st: out.append((cy, h, hex(r['ax'])))
    ide = M.AtaIde(master=M.AtaDev(8160, lba=False, chs=(120, 4, 17))); m = M.mach(board, ide, M.cmos(2)); c, t = run(m.uc, com, [])
    if c != 1 or 'Drive 0: not an MFM disk' not in t: out.append(('IDE', c, t[-200:]))
    return not out, out


if __name__ == '__main__':
    good = assemble(); f = SRC.with_name('MFMFMT.COM')
    check('C1 the checked-in program is the source, assembled', f.exists() and f.read_bytes() == good, len(good))
    for n, fn in (('T1 what is refused', t_refuse), ('T2 the words, and Esc at every question', t_words), ('T3 track order and interleave', t_order), ('T4 bad tracks, typed and found', t_bad), ('T5 when it stops', t_stop)): check(n, *fn(good))
    for n, sub, fn in REDS:
        try: ok, msg = fn(assemble(sub))
        except AssertionError as e: ok, msg = False, e
        tally['RED-MISSED' if ok else 'RED-CAUGHT'] += 1; print('FAIL RED' if ok else 'PASS RED', n, 'fails', fn.__name__, '|', str(msg)[:160])
    if '--tool' in sys.argv: print('COULD NOT RUN (--tool): A, the rows with the ROM')
    else:
        sys.argv = sys.argv[:1]
        for b in ('ibm5170', '86box-neat'): check('A1 a whole disk, and an IDE disk refused [%s]' % b, *a_rom(good, b))
    print('RESULT test_mfmfmt:', ' '.join('%s=%d' % x for x in sorted(tally.items())))
    sys.exit(1 if tally['FAIL'] or tally['RED-MISSED'] else 0)
