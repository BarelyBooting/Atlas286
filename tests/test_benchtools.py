# SPDX-License-Identifier: MIT
"""ATLTEST.COM and FPUID.COM (tools/benchkit): does a PASS mean what it says, and can a fault hide?  Evidence label: U (Unicorn CPU; DOS, the BIOS calls, the ports, the
clock and the disk are played by this script, so nothing here speaks for a ROM or for real hardware).

  A  ATLTEST on a good machine with 640 KB, and with extended memory: the rows, the exit code, the START and END lines, the log, and everything it changed is back
  B  ATLTEST with one fault planted in the machine: the row that must FAIL does, no other row does, and the exit code is 1
  C  ATLTEST when something cannot run, is left out, is stopped or cannot be logged: SKIP is never a pass, and the exit code is 2 or 3
  D  what ATLTEST may never do: touch the timer ports, call the disk with anything but the five read-only functions, or name any drive but 80h
  F  FPUID: the same questions
  RED builds of both programs (a fault planted in the program itself) must be caught by the row that owns them.

Usage: python tests/test_benchtools.py"""
import collections, pathlib, re, subprocess, sys, tempfile
from unicorn import *
from unicorn.x86_const import *
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import toolpaths
KIT = ROOT / 'tools' / 'benchkit'
SEG = 0x1000
tally = collections.Counter()
REG = {n: globals()['UC_X86_REG_' + n.upper()] for n in 'ax bx cx dx si di bp sp ip cs ds es ss ah al bh bl ch cl dh dl eflags'.split()}
ATL_ROWS = ['T%d' % n for n in range(1, 20) if n != 12]


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:600], flush=True)


_built = {}
def build(src, defs=(), subs=()):
    """-> (COM bytes, listing text). subs: (old, new) pairs, each found exactly once in the source"""
    key = (src, tuple(defs), tuple(subs))
    if key not in _built:
        t = (KIT / src).read_bytes().replace(b'\r\n', b'\n').decode()
        for a, b in subs:
            assert t.count(a) == 1, (t.count(a), a)
            t = t.replace(a, b)
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d); (d / 'x.asm').write_text(t, encoding='ascii')
            subprocess.run([toolpaths.nasm(), '-f', 'bin', *['-D' + x for x in defs], 'x.asm', '-o', 'x.com', '-l', 'x.lst'], cwd=d, check=True)
            _built[key] = (d / 'x.com').read_bytes(), (d / 'x.lst').read_text()
    return _built[key]


def bcd(n): return n // 10 * 16 + n % 10
def unbcd(n): return (n >> 4) * 10 + (n & 15)


class PC:
    """one AT-class machine with DOS; every keyword is a knob that is off or normal by default"""
    def __init__(s, com, args='', ext=0, **kn):
        s.kn = dict(atlas=True, fpu_bit=True, himem=False, drive=2, free=0xA000, lpt=[0x378], bda_lpt=None, disk=True, edd=True, geo=(1024, 255, 63), total=156301488, sector=None,
                    d_short=False, d_swap=False, d_over=False, d_err=False, d_bad1=False, d_nogeo=False, rtc0=12 * 3600 + 30 * 60 + 10, dos_off=0, t_noop=False, d_noop=False, rtc_cf=False,
                    a20_stuck=None, no2403=False, x87_ah0=False, led=True, sysf=0x14, log_create=True, log_room=10 ** 9, ctrlc=None, tick=True, no_eoi=False, sentinel_hit=False,
                    cm0f_left=False, badmove=False, parity=False, cmos_kb=None, p61=0x10, mirq=0x98, sirq=0xDD, irq13=True, ready=b'')
        for k in kn: assert k in s.kn, k
        s.kn.update(kn); s.__dict__.update(s.kn)
        s.ext, s.args = ext, args
        u = s.u = Uc(UC_ARCH_X86, UC_MODE_16)
        u.mem_map(0, 0x100000 + 0x400000)
        u.mem_write(0xF1234, b'Atlas 286 BIOS v0.95\0' if s.atlas else b'Another BIOS\0')
        u.mem_write(0xFF000, b'\xF4' * 256)
        if s.atlas: u.mem_write(0x9FC00, b'ATLP' + bytes(0xFF ^ c for c in b'ATLP') + b'\0\4' + bytes(0x3F6)); u.mem_write(0x9FC50, b'\1')
        w = lambda a, v: u.mem_write(a, v.to_bytes(2, 'little'))
        w(0x400, 0x3F8)
        bl = s.lpt if s.bda_lpt is None else s.bda_lpt
        for i, p in enumerate(bl): w(0x408 + 2 * i, p)
        s.eq = len(bl) << 14 | 1 << 9 | (2 if s.fpu_bit else 0) | 1
        w(0x410, s.eq); w(0x413, 639 if s.atlas else 640); w(0x417, 0x20); w(0x497, 2); w(0x475, 1 if s.disk else 0); w(0x4A8, 0x1234); w(0x4AA, 0xC000)
        w(0x46C, 0x1000); w(0x467, 0x1111); w(0x469, 0x2222)
        s.cmos = bytearray(128); kb = ext if s.cmos_kb is None else s.cmos_kb
        for lo, hi in ((0x17, 0x18), (0x30, 0x31)): s.cmos[lo], s.cmos[hi] = kb & 255, kb >> 8
        s.idx = 0x0D; s.a20 = False; s.bus = 0; s.latch = {p: 0x5C for p in s.lpt}
        s.masks = [s.mirq, s.sirq]; s.rtc_add = 0; s.date = [0x20, 0x27, 0x01, 0x04]; s.rtc_sets = []
        s.out, s.code = bytearray(), None
        s.ports, s.dcalls, s.resets, s.reads, s.viol, s.stop, s.chars = set(), [], 0, 0, [], False, 0
        s.log = bytearray(b'RESULT: 17 PASS, 0 FAIL, 0 SKIP (an old run)\r\n')
        s.keys = list(s.ready)
        b = SEG * 16
        u.mem_write(b, b'\xCD\x20' + s.free.to_bytes(2, 'little') + bytes(124) + bytes([len(args)]) + args.encode() + b'\r')
        u.mem_write(b + 0x100, com); u.mem_write(b + 0x100 + len(com), b'\xA5' * (0xFF00 - len(com)))
        for r in ('cs', 'ds', 'es', 'ss'): u.reg_write(REG[r], SEG)
        u.reg_write(REG['sp'], 0xFFFC); u.reg_write(REG['eflags'], 0x202)
        u.hook_add(UC_HOOK_INTR, s.intr)
        u.hook_add(UC_HOOK_INSN, s._in, None, 1, 0, UC_X86_INS_IN); u.hook_add(UC_HOOK_INSN, s._out, None, 1, 0, UC_X86_INS_OUT)
        u.hook_add(UC_HOOK_MEM_READ, s.tickread, None, 0x46C, 0x46D)
        u.hook_add(UC_HOOK_MEM_READ, s.wrap, None, 0x100000, 0x10FFEF)
        s.before = bytes(u.mem_read(0, 0x500)); s.cmos0 = bytes(s.cmos)

    def __getitem__(s, r): return s.u.reg_read(REG[r])
    def __setitem__(s, r, v): s.u.reg_write(REG[r], v & 0xFFFF)
    def word(s, a): return int.from_bytes(s.u.mem_read(a, 2), 'little')
    def cf(s, on): s['eflags'] = s['eflags'] | 1 if on else s['eflags'] & ~1

    # ---- time: a tick for every 40 looks at 40:6C
    def tickread(s, uc, access, addr, size, value, ud):
        s.reads += 1
        if s.reads % 40 == 0 and s.tick: uc.mem_write(0x46C, (s.word(0x46C) + 1 & 0xFFFF).to_bytes(2, 'little'))
    def now(s):
        s.reads += 1
        if s.reads % 40 == 0 and s.tick: s.u.mem_write(0x46C, (s.word(0x46C) + 1 & 0xFFFF).to_bytes(2, 'little'))
        return s.rtc0 + int((s.word(0x46C) - 0x1000) / 18.2)
    def wrap(s, uc, access, addr, size, value, ud):
        if not s.a20: uc.mem_write(addr, bytes(uc.mem_read(addr - 0x100000, size)))
        elif not s.ext: uc.mem_write(addr, (s.bus & 255).to_bytes(1, 'little') * size)

    # ---- ports: an empty port gives back the last byte written anywhere
    def _in(s, uc, port, size, ud):
        s.ports.add(port)
        if port == 0x71: return s.cmos[s.idx]
        if port == 0x64: return s.sysf
        if port == 0x61: return s.p61
        if port in (0x21, 0xA1): return s.masks[port == 0xA1]
        if port in s.latch: return s.latch[port]
        return s.bus
    def _out(s, uc, port, size, v, ud):
        v &= 0xFF; s.ports.add(port); s.bus = v
        if port == 0x70: s.idx = v & 0x7F
        elif port == 0x71: s.cmos[s.idx] = v
        elif port in (0x21, 0xA1): s.masks[port == 0xA1] = v
        elif port in s.latch: s.latch[port] = v
        elif port == 0x60 and v == 0xED and s.led: uc.mem_write(0x497, bytes([s.word(0x417) >> 4 & 7]))
        elif port == 0x64 and v == 0xFE: s.stop = 'reset'; uc.emu_stop()

    def cpu_reset(s):
        code = s.cmos[0x0F]
        if not s.cm0f_left: s.cmos[0x0F] = 0
        if code not in (5, 0x0A): s.code = 'cold boot'; return False
        s.resets += 1
        if code == 5: s.masks = [0xFF, 0xFF]
        if s.no_eoi: s.tick = False
        if s.sentinel_hit: s.u.mem_write(0x9FFF0, bytes(8))
        for r in ('ds', 'es', 'ss', 'sp'): s[r] = 0
        s['cs'], s['ip'] = s.word(0x469), s.word(0x467)
        return True

    def iret_to(s, n):
        """start the program's own handler for vector n"""
        sp = s['sp'] - 6 & 0xFFFF
        s.u.mem_write(s['ss'] * 16 + sp, b''.join(v.to_bytes(2, 'little') for v in (s['ip'], s['cs'], s['eflags'] & 0xFFFF)))
        s['sp'] = sp; s['ip'], s['cs'] = s.word(n * 4), s.word(n * 4 + 2)

    def intr(s, uc, n, ud):
        f = getattr(s, 'i%02x' % n, None)
        if f is None: s.viol.append('INT %02Xh' % n); s.code = 'unexpected INT %02Xh' % n; uc.emu_stop(); return
        f(s['ah'], s['al'])

    # ---- DOS
    def i21(s, ah, al):
        u, dx = s.u, s['ds'] * 16 + s['dx']
        if ah == 2:
            s.chars += 1
            if s.chars == s.ctrlc: s.iret_to(0x23); return
            s.out.append(s['dl'])
        elif ah == 9:
            t = bytes(u.mem_read(dx, 400)); s.out += t[:t.index(b'$')]
        elif ah == 0x19: s['al'] = s.drive
        elif ah == 0x25: u.mem_write(al * 4, s['dx'].to_bytes(2, 'little') + s['ds'].to_bytes(2, 'little'))
        elif ah == 0x2A: s['cx'], s['dx'], s['al'] = 2027, 0x0104, 1
        elif ah == 0x2C:
            t = (s.now() + s.dos_off) % 86400
            s['cx'], s['dx'] = t // 3600 << 8 | t // 60 % 60, t % 60 << 8
        elif ah == 0x30: s['ax'] = 0x1606
        elif ah == 0x3C:
            s.cf(not s.log_create)
            if s.log_create: s.log = bytearray(); s['ax'] = 5
            else: s['ax'] = 5
        elif ah == 0x3D: s.cf(not s.log_create); s['ax'] = 5
        elif ah == 0x3E: s.cf(False)
        elif ah == 0x42: s.cf(False)
        elif ah == 0x40:
            n = min(s['cx'], s.log_room - len(s.log)); s.log += u.mem_read(dx, n); s['ax'] = n; s.cf(False)
        elif ah == 0x4C: s.code = al; u.emu_stop()
        else: s.viol.append('INT 21h AH=%02Xh' % ah)
    def i2f(s, ah, al): s['al'] = 0x80 if s.himem else 0

    # ---- BIOS
    def i10(s, ah, al): s['al'], s['bx'] = 0x1A, 8
    def i11(s, ah, al): s['ax'] = s.eq
    def i12(s, ah, al): s['ax'] = s.word(0x413)
    def i16(s, ah, al):
        zf = not s.keys
        s['eflags'] = s['eflags'] | 0x40 if zf else s['eflags'] & ~0x40
        if s.keys: s['ax'] = s.keys[0] if ah else s.keys.pop(0)
    def i15(s, ah, al):
        s.cf(False)
        if ah == 0x88: s['ax'] = s.ext
        elif ah == 0xC0: s.u.mem_write(0xF2000, bytes((8, 0, 0xFC, 1, 0, 0x70, 0, 0, 0, 0))); s['es'], s['bx'], s['ah'] = 0xF000, 0x2000, 0
        elif ah == 0x24:
            s['ah'] = 0
            if al == 3 and s.no2403: s['ah'] = 0x86; s.cf(True)
            if al in (0, 1): s.a20 = bool(al) if s.a20_stuck is None else s.a20_stuck
            if al == 2: s['al'] = s.a20
        elif ah == 0x87:
            g = bytes(s.u.mem_read(s['es'] * 16 + s['si'], 48)); lin = lambda o: int.from_bytes(g[o + 2:o + 5], 'little')
            d = bytearray(s.u.mem_read(lin(16), s['cx'] * 2)); s['ah'] = 0
            if s.badmove and lin(24) < 0x100000: d[77] ^= 4
            s.u.mem_write(lin(24), bytes(d))
            if s.parity and lin(16) >= 0x100000: s['ah'] = 1; s.cf(True)
            if s.x87_ah0: s['ah'] = 0; s.cf(True)
        else: s.viol.append('INT 15h AH=%02Xh' % ah)
    def i1a(s, ah, al):
        s.cf(s.rtc_cf)
        if s.rtc_cf: return
        t = (s.now() + s.rtc_add) % 86400
        if ah == 2: s['cx'], s['dx'] = bcd(t // 3600) << 8 | bcd(t // 60 % 60), bcd(t % 60) << 8
        elif ah == 3:
            new = unbcd(s['ch']) * 3600 + unbcd(s['cl']) * 60 + unbcd(s['dh']); s.rtc_sets.append(new)
            if not s.t_noop: s.rtc_add += new - t
        elif ah == 4: s['cx'], s['dx'] = s.date[0] << 8 | s.date[1], s.date[2] << 8 | s.date[3]
        elif ah == 5:
            if not s.d_noop: s.date = [s['ch'], s['cl'], s['dh'], s['dl']]
        else: s.viol.append('INT 1Ah AH=%02Xh' % ah)

    # ---- the disk: INT 13h
    def data(s, lba):
        if s.sector: return s.sector(lba)
        if lba == 0: return bytes(446) + b'\x80\1\1\0\6\xFE\x3F\x7F' + (63).to_bytes(4, 'little') + (4000000).to_bytes(4, 'little') + bytes(48) + b'\x55\xAA'
        return (b'%016x' % lba) * 32
    def i13(s, ah, al):
        s.dcalls.append((ah, s['dl']))
        C, H, S = s.geo
        if s['dl'] != 0x80 or not s.disk: s['ah'] = 1; s['dl'] = 0; s.cf(True); return
        s.cf(False)
        if ah == 8:
            if s.d_nogeo: s['ah'] = 7; s.cf(True); return
            c = C - 1; s['ax'], s['cx'], s['dx'] = 0, (c & 255) << 8 | c >> 2 & 0xC0 | S, (H - 1) << 8 | 1; return
        if ah == 0x41:
            if s.edd: s['bx'], s['cx'], s['ah'] = 0xAA55, 1, 0x21
            else: s['ah'] = 1; s.cf(True)
            return
        if ah == 0x48:
            s.u.mem_write(s['ds'] * 16 + s['si'], (26).to_bytes(2, 'little') + bytes(14) + s.total.to_bytes(8, 'little') + (512).to_bytes(2, 'little')); s['ah'] = 0; return
        if ah == 2:
            lba = ((s['cl'] & 0xC0) * 4 + s['ch']) * H * S + s['dh'] * S + (s['cl'] & 63) - 1; n, buf = al, s['es'] * 16 + s['bx']
        elif ah == 0x42:
            p = bytes(s.u.mem_read(s['ds'] * 16 + s['si'], 16)); q = lambda o, k=2: int.from_bytes(p[o:o + k], 'little')
            lba, n, buf = q(8, 8), q(2), q(6) * 16 + q(4)
            if p[0] != 16 or n > 127: s.viol.append('packet'); s.cf(True); return
        else: s.viol.append('INT 13h AH=%02Xh' % ah); return
        if lba + n > max(s.total if ah == 0x42 else 0, C * H * S): s['ah'] = 4; s.cf(True); return
        L = list(range(lba, lba + n))
        if n > 1 and s.d_swap: L[3], L[4] = L[4], L[3]
        if n > 1 and s.d_short: L.pop()
        if (n > 1 and s.d_err) or (n == 1 and lba and s.d_bad1): s['ah'] = 0x10; s.cf(True); return
        s.u.mem_write(buf, b''.join(map(s.data, L)) + (b'\x77' if n > 1 and s.d_over else b'')); s['ah'] = 0

    # ---- run
    def run(s, ip=0x100, seconds=120):
        s['ip'] = ip
        while s.code is None:
            s.stop = False
            try: s.u.emu_start(s['cs'] * 16 + s['ip'], 0xFFFFFFFF, timeout=seconds * 1_000_000)
            except Exception as e:                               # the CPU, or a slip in this model: never a pass
                s.code = 'stopped: %r at %04X:%04X' % (e, s['cs'], s['ip']); break
            if s.code is not None: break
            if s.stop != 'reset': s.code = 'ran on without an end at %04X:%04X' % (s['cs'], s['ip']); break
            if not s.cpu_reset(): break
        s.text = s.out.decode('ascii', 'replace').replace('\r', ''); s.logtext = s.log.decode('ascii', 'replace').replace('\r', '')
        return s


# ------------------------------------------------------------------------------------------------ ATLTEST
def atl(args='', defs=(), subs=(), **kn):
    m = PC(build('atltest.asm', defs, subs)[0], args, **kn).run()
    m.rows = collections.OrderedDict()
    for v, n in re.findall(r'(?m)^(PASS|FAIL|SKIP)  (T\d+) ', m.text):
        m.rows[n] = v if n not in m.rows else m.rows[n] + '+' + v
    m.by = lambda v: [n for n in m.rows if m.rows[n] == v]
    return m


def line(m, row): return next((l for l in m.text.split('\n') if re.match(r'(PASS|FAIL|SKIP)  %s ' % row, l)), '(no such row)')


def whole(m, code):
    """the run reports itself as it should: every row once, counts, the START and END lines with one time, the same text in the log, nothing it may not do"""
    bad = []
    if sorted(m.rows, key=ATL_ROWS.index) != ATL_ROWS: bad.append('rows %s' % list(m.rows))
    c = tuple(len(m.by(v)) for v in ('PASS', 'FAIL', 'SKIP'))
    if 'RESULT: %d PASS, %d FAIL, %d SKIP\n' % c not in m.text: bad.append('the RESULT line does not say %s' % (c,))
    s, e = re.search(r'START OF RUN (.{19})\n', m.text), re.search(r'END OF RUN (.{19}): 18 of 18 rows, exit code (\d) \(', m.text)
    if not s or not e or s[1] != e[1] or int(e[2]) != code: bad.append('START or END line')
    if m.code != code: bad.append('exit code %s' % m.code)
    if m.logtext != m.text: bad.append('the log is not the text')
    return bad + m.viol


def restored(m):
    """what the run must have put back"""
    u, bad = m.u, []
    if m.cmos != bytearray(m.cmos0): bad.append('CMOS')
    if m.idx != 0x0D: bad.append('CMOS index %02X' % m.idx)
    if m.masks != [m.mirq, m.sirq]: bad.append('8259 masks %s' % m.masks)
    if m.a20: bad.append('A20 open')
    if m.latch != {p: 0x5C for p in m.lpt}: bad.append('printer data')
    now = bytes(u.mem_read(0, 0x500))
    d = [a for a in range(0x500) if now[a] != m.before[a] and not 0x46C <= a < 0x470 and not 0x8C <= a < 0x94]      # the tick; INT 23h and 24h are put back by DOS itself
    if d: bad.append('low memory at ' + ' '.join('%03X' % a for a in d[:8]))
    if m.date != [0x20, 0x27, 0x01, 0x04]: bad.append('date %s' % m.date)
    if not -2 <= m.rtc_add <= 0: bad.append('clock %+d s' % m.rtc_add)
    return bad


m = atl()
check('A1 640 KB, disk, 287, keyboard: 16 PASS, T2 and T16 SKIP, exit code 2', m.by('SKIP') == ['T2', 'T16'] and not m.by('FAIL') and not whole(m, 2), (whole(m, 2), m.rows))
check('A2 everything it changed is back', not restored(m), restored(m))
check('A3 the clock was set ahead and back, and the day too', len(m.rtc_sets) == 2 and m.rtc_sets[0] - m.rtc_sets[1] == 5, (m.rtc_sets, line(m, 'T15')))
check('D1 the timer ports are never touched', not m.ports & {0x40, 0x41, 0x42, 0x43}, sorted('%03X' % p for p in m.ports))
check('D2 INT 13h: get parameters, read, the extension check, read and size, on drive 80h only', {f for f, d in m.dcalls} == {8, 2, 0x41, 0x42, 0x48} and {d for f, d in m.dcalls} == {0x80}, sorted(set(m.dcalls)))
src = [l.split(';')[0] for l in (KIT / 'atltest.asm').read_text().splitlines()]
i13s = [i for i, l in enumerate(src) if re.match(r'\s*(?:[.\w]+:)?\s*int\s+(0x1[39]|0x2[56]|0x40|1[39]h|2[56]h|40h)', l, re.I)]
check('D3 the source has one INT 13h, inside the macro that lets only those five functions through, and no INT 19h, 25h, 26h or 40h', len(i13s) == 1 and any('%macro DISKCALL' in l for l in src[i13s[0] - 7:i13s[0]]), i13s)
check('D4 INT 24h answers "fail"', bytes(m.u.mem_read(m.word(0x24 * 4 + 2) * 16 + m.word(0x24 * 4), 3)) == b'\xB0\x03\xCF', '')
m = atl(ext=2048)
check('A4 with 2 MB of extended memory: 18 PASS, exit code 0', len(m.by('PASS')) == 18 and not whole(m, 0) and not restored(m), (whole(m, 0), restored(m), m.rows))
m = atl(ext=2048, geo=(980, 10, 17), total=166600, edd=False)
check('A5 a CHS disk without the extensions: three runs, 18 PASS', len(m.by('PASS')) == 18 and not whole(m, 0) and 'runs 3, sectors 176,' in line(m, 'T19'), line(m, 'T19'))
m = atl(ext=2048, rtc0=23 * 3600 + 59 * 60 + 52)
check('A6 started at 23:59:52: waits until midnight is past, the day stays right', not m.by('FAIL') and not restored(m) and all(x < 86400 - 5 for x in m.rtc_sets), (m.rtc_sets, restored(m), line(m, 'T15')))
m = atl(ext=2048, atlas=False)
check('A7 another BIOS: T17 SKIP, the rest still judged', m.by('SKIP') == ['T17'] and not m.by('FAIL') and not whole(m, 2), (whole(m, 2), m.rows))

FAULTS = [  # knob(s), the row(s) that must FAIL, what it is
    ('T1', dict(cmos_kb=1024), 'the CMOS says another size than INT 15h 88h'),
    ('T2 T10', dict(badmove=True), 'a block move changes one bit'),
    ('T2 T10 T16', dict(x87_ah0=True), 'a block move answers CF = 1 with AH = 0'),
    ('T3', dict(a20_stuck=True), 'A20 stuck open'),
    ('T3', dict(a20_stuck=False), 'A20 stuck closed'),
    ('T3', dict(no2403=True), 'INT 15h 2403h missing on an Atlas ROM (said SKIP before)'),
    ('T4', dict(sysf=0x10), 'the 8042 system flag is clear'),
    ('T6', dict(fpu_bit=False), 'INT 11h does not report the 287 that answers'),
    ('T7', dict(bda_lpt=[0x378, 0x278]), 'the BIOS lists a port that is not there (the empty bus gives back the last byte)'),
    ('T7', dict(lpt=[0x3BC, 0x378], bda_lpt=[0x378]), 'the BIOS misses a port'),
    ('T7', dict(bda_lpt=[]), 'the BIOS lists no port at all (said SKIP before)'),
    ('T15', dict(dos_off=10), 'DOS is 10 s off'),
    ('T15', dict(t_noop=True), 'INT 1Ah 03h does nothing and says it is fine (said PASS before)'),
    ('T15', dict(d_noop=True), 'INT 1Ah 05h does nothing and says it is fine (said PASS before)'),
    ('T15', dict(rtc_cf=True), 'the clock cannot be read'),
    ('T2 T16', dict(parity=True), 'a parity error in extended memory'),
    ('T18', dict(led=False), 'the keyboard never answers'),
    ('T9 T11', dict(no_eoi=True), 'the timer is dead after the resume'),
    ('T9 T11', dict(cm0f_left=True), 'the shutdown code stays in CMOS'),
    ('T17', dict(sentinel_hit=True), 'a resume clears the private block'),
    ('T19', dict(d_short=True), 'a run is moved one sector short and reported whole'),
    ('T19', dict(d_swap=True), 'two sectors of a run change places'),
    ('T19', dict(d_over=True), 'a run writes one byte too many'),
    ('T19', dict(d_err=True), 'runs fail, single sectors work'),
    ('T19', dict(d_bad1=True), 'a sector cannot be read'),
    ('T19', dict(d_nogeo=True), 'INT 13h 08h does not know a disk that 40:75 counts'),
    ('T19', dict(edd=False, d_short=True, geo=(980, 10, 17)), 'short runs on a CHS disk'),
]
for i, (rows, kn, what) in enumerate(FAULTS, 1):
    m = atl(ext=2048, **kn); want = rows.split()
    got = m.by('FAIL')
    check('B%d %s: FAIL in %s only, exit code 1' % (i, what, rows), sorted(got) == sorted(want) and not whole(m, 1), (got, whole(m, 1), line(m, want[0])))
    if 'led' in kn: check('B%da ... and the "update in progress" bit is not left behind' % i, not m.word(0x497) & 0x40, hex(m.word(0x497) & 255))

for defs, row in (('FORCE_FAIL_T13', 'T13'), ('FORCE_FAIL_T14', 'T14'), ('FORCE_FAIL_T15', 'T15'), ('FORCE_FAIL_T16', 'T16'), ('FORCE_FAIL_T18', 'T18'), ('FORCE_FAIL_T19', 'T19')):
    m = atl(ext=2048, defs=(defs,))
    check('RED %s: FAIL in %s only' % (defs, row), m.by('FAIL') == [row] and m.code == 1, (m.by('FAIL'), m.code))
m = atl(ext=2048, defs=('BUG_T9_NORESTORE',))
check('RED BUG_T9_NORESTORE: the masks are not put back after T9, and A2 sees it', '8259 masks' in str(restored(m)), restored(m))
m = atl(ext=2048, defs=('BUG_NO_PULSE',))
check('RED BUG_NO_PULSE: a CPU reset that never comes is a FAIL in T9 and T11 and the run goes on (it hung before)', m.by('FAIL') == ['T9', 'T11'] and not whole(m, 1) and not restored(m), (m.by('FAIL'), whole(m, 1), restored(m)))
m = atl(ext=2048, defs=('BUG_ROW_LOST',))
check('RED BUG_ROW_LOST: a row that never reports: "17 of 18 rows", exit code 3', m.code == 3 and '17 of 18 rows, exit code 3' in m.text, m.text[-120:])

NO287 = (('        fnstsw [fsw]\n', ''),)
m = atl(ext=2048, subs=NO287, fpu_bit=False)
check('C1 no math chip and INT 11h says so: SKIP, never PASS, exit code 2', m.by('SKIP') == ['T6'] and m.code == 2 and 'no 80287' in line(m, 'T6'), line(m, 'T6'))
m = atl(ext=2048, subs=NO287)
check('C2 no math chip but INT 11h claims one: FAIL', m.by('FAIL') == ['T6'] and 'no 80287' in line(m, 'T6'), line(m, 'T6'))
m = atl('/R', ext=2048)
check('C3 /R: T9, T10, T11 SKIP, and T17 too, because no resume ran', sorted(m.by('SKIP')) == ['T10', 'T11', 'T17', 'T9'] and not m.by('FAIL') and not whole(m, 2) and m.resets == 0, (m.rows, whole(m, 2)))
m = atl(ext=2048, ready=b'\x1b')
check('C4 ESC in the countdown: the same four', sorted(m.by('SKIP')) == ['T10', 'T11', 'T17', 'T9'] and not whole(m, 2), m.rows)
m = atl('/K', ext=2048, led=False)
check('C5 /K without a keyboard: T18 SKIP, exit code 2', m.by('SKIP') == ['T18'] and not whole(m, 2), m.rows)
m = atl(ext=2048, himem=True)
check('C6 under HIMEM: eight rows SKIP', sorted(m.by('SKIP')) == ['T1', 'T10', 'T11', 'T16', 'T17', 'T2', 'T3', 'T9'] and not whole(m, 2), m.rows)
m = atl(ext=2048, disk=False)
check('C7 no hard disk: T19 SKIP', m.by('SKIP') == ['T19'] and not whole(m, 2), line(m, 'T19'))
m = atl(ext=2048, sector=lambda n: bytes(512))
check('C8 a blank disk: nothing could be told apart, T19 SKIP', m.by('SKIP') == ['T19'] and not whole(m, 2), line(m, 'T19'))
m = atl(ext=2048, free=0x2800)
check('C9 too little memory for the run buffer: T19 SKIP and no read', m.by('SKIP') == ['T19'] and not whole(m, 2) and 2 not in {f for f, d in m.dcalls}, line(m, 'T19'))
m = atl(ext=2048, drive=0)
check('C10 current drive A: no log is created or written, the screen says so', m.log.startswith(b'RESULT: 17') and 'NO LOG' in m.text and m.code == 0, (m.code, m.logtext[:50]))
m = atl(ext=2048, log_create=False)
check('C11 the log cannot be created: exit code 3, never 0, and a warning about the old one', m.code == 3 and m.text.count('LOG ERROR') == 2 and len(m.by('PASS')) == 18, (m.code, m.text[-130:]))
m = atl(ext=2048, log_room=1500)
check('C12 the disk is full half way: exit code 3', m.code == 3 and 'LOG ERROR' in m.text and len(m.by('PASS')) == 18, (m.code, len(m.log)))
m = atl(ext=2048, log_room=len(atl(ext=2048).log) - 1)
check('C13 only the last byte does not fit: still exit code 3', m.code == 3, m.code)
m = atl(ext=2048, ctrlc=1200)
check('C14 Ctrl-C: exit code 3, no END line, the log says it was stopped', m.code == 3 and 'END OF RUN' not in m.logtext and 'STOPPED by Ctrl-C' in m.logtext and m.logtext.startswith('ATLTEST'), (m.code, m.logtext[-80:]))
for a in ('/X', '/', 'R', '/R /Q'):
    m = atl(a, ext=2048)
    check('C15 "%s": usage, exit code 3, nothing run, the old log is not touched' % a, m.code == 3 and not m.rows and 'Usage' in m.text and m.log.startswith(b'RESULT: 17'), (m.code, m.text[:60]))
m = atl(ext=2048, tick=False)
check('C16 a timer that stands still: the run still ends, T9 and T11 FAIL', m.code == 1 and m.by('FAIL') == ['T9', 'T11'] and 'END OF RUN' in m.text, (m.code, m.rows))
m = atl(ext=2048, log_room=0, ctrlc=None)
check('C17 no room for any log: the text does not run over the end of the buffer', m.code == 3 and len(m.by('PASS')) == 18, m.code)


# ------------------------------------------------------------------------------------------------ FPUID
def fpu(defs=(), subs=(), **kn):
    com, lst = build('fpuid.asm', defs, subs)
    m = PC(com, **kn)
    a = [int(x, 16) for x in re.findall(r'(?m)^ *\d+ ([0-9A-F]{8}) DEF9 .*raises the error', lst)]
    assert len(a) == 1, a
    def raised(uc, addr, size, ud):                     # the instruction after the divide: the interrupt arrives through the played BIOS, which calls INT 02h
        if m.irq13 and not m.masks[1] & 0x20 and not m.masks[0] & 4 and not m.hits: m.hits += 1; m.iret_to(2)
    m.hits = 0
    at = SEG * 16 + 0x100 + a[0] + 2
    m.u.hook_add(UC_HOOK_CODE, raised, None, at, at)
    m.run()
    return m


def fwhole(m, code, *c):
    bad = []
    s, e = re.search(r'START OF RUN (.{19})\n', m.text), re.search(r'END OF RUN (.{19}), exit code (\d)\n', m.text)
    if not s or not e or s[1] != e[1] or int(e[2]) != code: bad.append('START or END line')
    if m.code != code: bad.append('exit code %s' % m.code)
    if 'RESULT: %d passed, %d failed, %d skipped (not tested)\n' % c not in m.text: bad.append('counts: %s' % re.findall('RESULT.*', m.text))
    if m.logtext != m.text: bad.append('the log is not the text')
    return bad + m.viol


m = fpu()
check('F1 a 387-class chip: 6 passed, exit code 0', not fwhole(m, 0, 6, 0, 0) and 'FAIL' not in m.text, (fwhole(m, 0, 6, 0, 0), m.text[:900]))
check('F2 the masks and the INT 02h vector are back', m.masks == [m.mirq, m.sirq] and m.word(8) == 0 and not m.ports & {0x40, 0x41, 0x42, 0x43}, m.masks)
for d, row in (('BUG_NAN', 'FSIN '), ('BUG_COS', 'FSINCOS'), ('BUG_FPREM', 'FPREM1')):
    m = fpu((d,)); f = [l for l in m.text.split('\n') if 'FAIL' in l]
    check('RED %s: FAIL in %s only, exit code 1' % (d, row.strip()), not fwhole(m, 1, 5, 1, 0) and len(f) == 1 and row in f[0], (f, fwhole(m, 1, 5, 1, 0)))
m = fpu(('BUG_MASKED',))
check('RED BUG_MASKED: IRQ13 found masked is a FAIL (the old text said only "MASKED" and then PASS)', not fwhole(m, 1, 5, 1, 0) and 'MASKED' in m.text, fwhole(m, 1, 5, 1, 0))
m = fpu(mirq=0x9C)
check('F3 the cascade (IRQ2) found masked: FAIL, and both masks are printed', not fwhole(m, 1, 5, 1, 0) and '9C/DD' in m.text, fwhole(m, 1, 5, 1, 0))
m = fpu(irq13=False)
check('F4 the interrupt never comes: FAIL, and BUSY is released for the next program', not fwhole(m, 1, 5, 1, 0) and 0xF0 in m.ports, (fwhole(m, 1, 5, 1, 0), m.text[-300:]))
m = fpu(p61=0x50)
check('F5 INT 02h from a card error is not taken for the coprocessor', not fwhole(m, 1, 5, 1, 0) and 'parity or card error' in m.text, fwhole(m, 1, 5, 1, 0))
m = fpu(subs=(('        fnstsw [sw]\n        cmp byte [sw], 0\n', '        cmp byte [sw], 0\n'),))
check('F6 no chip: NONE found, 6 skipped, exit code 2 (0 before)', not fwhole(m, 2, 0, 0, 6) and 'Coprocessor: NONE' in m.text, fwhole(m, 2, 0, 0, 6))
m = fpu(subs=(('        fchs                    ; -inf\n', ''),))
check('F7 an 80287 (the two infinities compare equal): four rows SKIP, exit code 2', not fwhole(m, 2, 2, 0, 4) and 'original 80287' in m.text, fwhole(m, 2, 2, 0, 4))
m = fpu(subs=(('        fdivp st1, st0          ; +inf', '        fldz\n        fdivp st1, st0          ; not a number\n        fstp st1;'),))
check('F8 the infinity test gets a NaN: FAIL, not "an 80287"', m.code == 1 and 'original 80287' not in m.text and '1/0 did not give an infinity' in m.text, (m.code, m.text[:300]))
m = fpu(drive=0)
check('F9 current drive A: no log', m.code == 0 and m.log.startswith(b'RESULT: 17'), m.code)
m = fpu(log_create=False)
check('F10 no log: exit code 3', m.code == 3 and 'LOG ERROR' in m.text, m.code)
m = fpu(ctrlc=300)
check('F11 Ctrl-C: exit code 3, no END line', m.code == 3 and 'END OF RUN' not in m.logtext and 'STOPPED' in m.logtext, m.code)
check('F12 the words tools/benchkit/m12plan.py looks for: "PASS  IRQ13" and no "FAIL" in a good log', 'PASS  IRQ13' in fpu().logtext and 'FAIL' not in fpu().logtext, '')
print('PASS %d FAIL %d' % (tally['PASS'], tally['FAIL']))
sys.exit(1 if tally['FAIL'] else 0)
