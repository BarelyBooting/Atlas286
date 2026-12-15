#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""M15 B1: MEMSOAK v2 (tools/memsoak/memsoak2.asm) under Unicorn.  EVIDENCE CLASS: emulator only (a bare 16-bit Unicorn machine with a fake DOS and a Python model of
extended memory behind INT 15h AH=87h).  Nothing here touches hardware, a COM port, a card or 86Box.  What this CANNOT show: how the real BIOS block move, the real DRAM,
the real timer or the PB686 behave.  Those are NOT MEASURED.

The fault model lives in the harness (class XM), not in the tool, so the shipped binary is the one under test.  Fault kinds (all 1-bit):
  stuck   byte address + bit stuck at 0 or 1 on every read (and forced on every write)
  coupl   an aggressor bit that RISES (0 to 1) in a block write inverts a victim bit; if the victim is in the same block and at a HIGHER address it is written afterwards
          (the BIOS copies ascending), so the flip is overwritten and nothing happens (this is the documented same-chunk limit)
  retain  a bit that is 1 decays to 0 when it is read at least T virtual ticks after the page was last written (virtual time = one tick per read of the BDA tick word)
Expectations are DERIVED from the tool's own tables (etab, bgtab parsed from the source) and from the fixtures; none is typed from a previous run.

Rows (PASS / FAIL / COULD-NOT-RUN kept apart; exit 1 on any FAIL, 2 on any COULD-NOT-RUN):
  A   assembler: builds clean, SPDX, no em dash, no port I/O instruction in the source
  C   clean runs (several memory sizes, one with a partial last chunk, two passes, midnight rollover): PASS, exact byte count, exact 87h call schedule (order and direction),
      hold honoured, no IN/OUT executed, outfile appended
  F   RED fixtures: stuck-at-1, stuck-at-0, coupling (cross-chunk both ways, intra-word), retention.  Each must be reported with the right address, bit and element
  L   documented limits characterised: same-chunk coupling is NOT seen; a hold shorter than the retention time does NOT see it
  D   direction of the checkers: the schedule checker and the hold checker are fed doctored logs and must reject them
  M   mutants of the TOOL (a direction flipped, the hold removed, the compare removed, retention reads removed): the named rows must FAIL on each
  X   REFUSED with an XMS driver, no extended memory, an 87h error, bad command lines, argument parsing
"""
import sys, os, re, pathlib, subprocess, tempfile, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import toolpaths
from unicorn import *
from unicorn.x86_const import *

SRC = ROOT / 'tools' / 'memsoak' / 'memsoak2.asm'
OUT = ROOT / 'build' / 'memsoak2'
WORK = pathlib.Path(tempfile.gettempdir()) / 'memsoak2-test'
SEG = 0x1000
RES = collections.Counter()
LOG = []


def check(cid, title, ok, detail=''):
    RES['pass' if ok else 'fail'] += 1
    print('%s %-5s %s%s' % ('PASS' if ok else 'FAIL', cid, title, '' if ok else '  -- ' + str(detail)[:600]))
    return bool(ok)


def cnr(cid, title, why):
    RES['cnr'] += 1
    print('COULD-NOT-RUN %-5s %s  -- %s' % (cid, title, why))


# ------------------------------------------------------------------ build
def build(text, label):
    WORK.mkdir(exist_ok=True)
    asm, com = WORK / (label + '.asm'), WORK / (label + '.COM')
    asm.write_text(text, encoding='utf-8', newline='\n')
    r = subprocess.run([toolpaths.nasm(), '-f', 'bin', str(asm), '-o', str(com)], capture_output=True, text=True)
    if r.returncode or r.stdout.strip() or r.stderr.strip():
        raise SystemExit('nasm failed for %s: %s%s' % (label, r.stdout, r.stderr))
    return com.read_bytes()


SRCTEXT = SRC.read_text(encoding='utf-8')

# the schedule, derived from the source tables
BGS = [int(x, 16) for x in re.search(r'^bgtab\s+dw\s+(.+)$', SRCTEXT, re.M).group(1).replace(',', ' ').split()]
ETAB = []
_in = False
for ln in SRCTEXT.splitlines():
    if ln.startswith('etab'):
        _in = True
    if _in:
        m = re.match(r'^(?:etab)?\s+db\s+([^;]+)', ln)
        if not m:
            break
        ETAB.append([int(x, 0) for x in m.group(1).split(',')])
NELEM = int(re.search(r'^NELEM\s+equ\s+(\d+)', SRCTEXT, re.M).group(1))
NBG = int(re.search(r'^NBG\s+equ\s+(\d+)', SRCTEXT, re.M).group(1))
READS = [e for e in ETAB if e[1] != 2 and e[2] != 0xFF]


def schedule(extkb, hold_ticks_expected=None, passes=1):
    """expected sequence of events: ('R'|'W', chunk addr, ckb) and ('H',) for a hold, derived from etab / bgtab / geometry"""
    nch = (extkb + 31) // 32
    ev = []
    for p in range(passes):
        for bg in range(NBG):
            for eid, d, rd, wr in ETAB:
                if d == 2:
                    ev.append(('H',))
                    continue
                order = range(nch - 1, -1, -1) if d == 1 else range(nch)
                for ci in order:
                    ck = min(32, extkb - ci * 32)
                    addr = 0x100000 + ci * 32768
                    if rd != 0xFF:
                        ev.append(('R', addr, ck))
                    if wr != 0xFF:
                        ev.append(('W', addr, ck))
    return ev


# ------------------------------------------------------------------ the model
class XM:
    def __init__(s, extkb, faults=(), xms=False, err_call=0, start_tick=0x123400, no88=False):
        s.extkb, s.ext = extkb, bytearray(extkb * 1024)
        s.faults, s.xms, s.err_call, s.no88 = list(faults), xms, err_call, no88
        s.vt = 0                                   # virtual ticks, +1 per BDA tick-word read
        s.bda = start_tick
        s.lastw = {}
        s.calls = []                               # (op, addr, ckb, vt)
        s.ports = []
        s.stdout = bytearray()
        s.files = {}
        s.hand = {}
        s.exit = None
        s.oob = []
        s.fired = set()
        s.n87 = 0

    def page(s, off): return off >> 9

    def forced(s, f, data, off):
        a = f['addr'] - off
        if 0 <= a < len(data):
            if f['v']: data[a] |= 1 << f['bit']
            else: data[a] &= ~(1 << f['bit']) & 255

    def read_ext(s, off, n):
        for i, f in enumerate(s.faults):
            if f['k'] == 'retain' and off <= f['addr'] < off + n:
                lw = s.lastw.get(s.page(f['addr']), 0)
                if s.vt - lw >= f['T'] and s.ext[f['addr']] >> f['bit'] & 1:
                    s.ext[f['addr']] &= ~(1 << f['bit']) & 255
                    s.fired.add(i)
        data = bytearray(s.ext[off:off + n])
        for f in s.faults:
            if f['k'] == 'stuck': s.forced(f, data, off)
        return data

    def write_ext(s, off, data):
        old = bytes(s.ext[off:off + len(data)])
        s.ext[off:off + len(data)] = data
        for p in range(off >> 9, ((off + len(data) - 1) >> 9) + 1): s.lastw[p] = s.vt
        for f in s.faults:
            if f['k'] == 'coupl':
                a = f['agg']
                if off <= a < off + len(data):
                    ob, nb = old[a - off] >> f['abit'] & 1, data[a - off] >> f['abit'] & 1
                    if not ob and nb:
                        v = f['vic']
                        if off <= v < off + len(data) and v > a: continue      # the victim is written after the aggressor: overwritten
                        s.ext[v] ^= 1 << f['vbit']
        for f in s.faults:
            if f['k'] == 'stuck':
                tmp = s.ext[off:off + len(data)]
                s.forced(f, tmp, off)
                s.ext[off:off + len(data)] = tmp


def run(com, mem, args='', ports_ok=False, limit=300_000_000, pre=None):
    """run one MEMSOAK2.COM -> mem (with .exit, .text, .files, .calls) ; None in .err if it ended normally"""
    uc = Uc(UC_ARCH_X86, UC_MODE_16)
    uc.mem_map(0, 0x110000)
    uc.mem_write(SEG * 16 + 0x100, com)
    tail = (' ' + args + '\r').encode() if args else b'\r'
    uc.mem_write(SEG * 16 + 0x80, bytes([len(tail) - 1]) + tail)
    uc.mem_write(0x46C, mem.bda.to_bytes(4, 'little'))
    if pre: mem.files.update(pre)

    def tick(uc_, acc, addr, size, val, ud):
        mem.vt += 1
        mem.bda += 1
        if mem.bda >= 0x1800B0: mem.bda -= 0x1800B0
        uc_.mem_write(0x46C, mem.bda.to_bytes(4, 'little'))

    def cf(v):
        fl = uc.reg_read(UC_X86_REG_EFLAGS)
        uc.reg_write(UC_X86_REG_EFLAGS, (fl | 1) if v else (fl & ~1))

    def asz(p):
        b = bytearray()
        while uc.mem_read(p + len(b), 1)[0]: b.append(uc.mem_read(p + len(b), 1)[0])
        return b.decode('latin1')

    def intr(uc_, n, ud):
        ax = uc.reg_read(UC_X86_REG_AX); ah = ax >> 8
        ds, dx = uc.reg_read(UC_X86_REG_DS), uc.reg_read(UC_X86_REG_DX)
        bx, cx = uc.reg_read(UC_X86_REG_BX), uc.reg_read(UC_X86_REG_CX)
        if n == 0x2F:
            uc.reg_write(UC_X86_REG_AX, (ax & 0xFF00) | (0x80 if (ax == 0x4300 and mem.xms) else 0)); return
        if n == 0x15 and ah == 0x88:
            uc.reg_write(UC_X86_REG_AX, 0 if mem.no88 else mem.extkb); cf(False); return
        if n == 0x15 and ah == 0x87:
            mem.n87 += 1
            es, si = uc.reg_read(UC_X86_REG_ES), uc.reg_read(UC_X86_REG_SI)
            g = bytes(uc.mem_read(es * 16 + si, 48))
            sb = g[0x12] | g[0x13] << 8 | g[0x14] << 16
            db = g[0x1A] | g[0x1B] << 8 | g[0x1C] << 16
            n_ = cx * 2
            if g[0x15] != 0x93 or g[0x1D] != 0x93 or (g[0x10] | g[0x11] << 8) < n_ - 1 or (g[0x18] | g[0x19] << 8) < n_ - 1:
                mem.oob.append('bad descriptor')
            if mem.err_call and mem.n87 == mem.err_call:
                uc.reg_write(UC_X86_REG_AX, (ax & 0xFF) | 0x0200); cf(True); return
            if sb >= 0x100000:
                if sb - 0x100000 + n_ > len(mem.ext): mem.oob.append('src %06X+%d' % (sb, n_)); n_ = max(0, len(mem.ext) - (sb - 0x100000))
                data = mem.read_ext(sb - 0x100000, n_) if n_ else bytearray()
                mem.calls.append(('R', sb, n_ // 1024, mem.vt))
            else:
                data = bytearray(uc.mem_read(sb, n_))
            if db >= 0x100000:
                if db - 0x100000 + n_ > len(mem.ext): mem.oob.append('dst %06X+%d' % (db, n_)); n_ = max(0, len(mem.ext) - (db - 0x100000)); data = data[:n_]
                mem.write_ext(db - 0x100000, data)
                mem.calls.append(('W', db, n_ // 1024, mem.vt))
            else:
                uc.mem_write(db, bytes(data))
            uc.reg_write(UC_X86_REG_AX, (ax & 0xFF)); cf(False); return
        if n != 0x21: return
        if ah == 0x2A:
            uc.reg_write(UC_X86_REG_CX, 2026); uc.reg_write(UC_X86_REG_DX, 10 << 8 | 13); return
        if ah == 0x2C:
            uc.reg_write(UC_X86_REG_CX, 12 << 8 | 34); uc.reg_write(UC_X86_REG_DX, 56 << 8); return
        if ah == 9:
            p = (ds << 4) + dx; b = bytearray()
            while uc.mem_read(p + len(b), 1)[0] != 0x24: b.append(uc.mem_read(p + len(b), 1)[0])
            mem.stdout += b; return
        if ah == 0x40:
            data = bytes(uc.mem_read((ds << 4) + dx, cx))
            if bx == 1: mem.stdout += data
            else:
                nm = mem.hand[bx][0]; mem.files[nm][mem.hand[bx][1]:mem.hand[bx][1]] = data   # position is always the end in this tool
                mem.hand[bx][1] += len(data)
            uc.reg_write(UC_X86_REG_AX, len(data)); cf(False); return
        if ah in (0x3D, 0x3C):
            nm = asz((ds << 4) + dx)
            if ah == 0x3D and nm not in mem.files:
                uc.reg_write(UC_X86_REG_AX, 2); cf(True); return
            if ah == 0x3C: mem.files[nm] = bytearray()
            h = 5 + len(mem.hand)
            mem.hand[h] = [nm, 0]
            uc.reg_write(UC_X86_REG_AX, h); cf(False); return
        if ah == 0x42:
            mem.hand[bx][1] = len(mem.files[mem.hand[bx][0]]); uc.reg_write(UC_X86_REG_AX, 0); uc.reg_write(UC_X86_REG_DX, 0); cf(False); return
        if ah == 0x3E: cf(False); return
        if ah == 0x0D: return
        if ah == 0x4C:
            mem.exit = ax & 255; uc.emu_stop(); return
        mem.oob.append('unhandled INT 21h AH=%02X' % ah)

    def port(uc_, *a): mem.ports.append(a[:3])
    uc.hook_add(UC_HOOK_INTR, intr)
    uc.hook_add(UC_HOOK_MEM_READ, tick, None, 0x46C, 0x46D)
    uc.hook_add(UC_HOOK_INSN, lambda uc_, p, sz, ud: mem.ports.append(('in', p)) or 0, None, 1, 0, UC_X86_INS_IN)
    uc.hook_add(UC_HOOK_INSN, lambda uc_, p, sz, v, ud: mem.ports.append(('out', p, v)), None, 1, 0, UC_X86_INS_OUT)
    for r, v in ((UC_X86_REG_DS, SEG), (UC_X86_REG_ES, SEG), (UC_X86_REG_SS, SEG), (UC_X86_REG_CS, SEG), (UC_X86_REG_SP, 0xFFFE)): uc.reg_write(r, v)
    uc.reg_write(UC_X86_REG_EFLAGS, 0x202)
    mem.err = None
    try:
        uc.emu_start(SEG * 16 + 0x100, 0, 0, limit)
    except UcError as e:
        mem.err = str(e)
    if mem.exit is None and mem.err is None: mem.err = 'instruction limit reached'
    mem.text = bytes(mem.stdout).decode('latin1')
    mem.lines = [l for l in mem.text.replace('\r', '').split('\n') if l]
    return mem


SUM = re.compile(r'^MEMSOAK2 v2 date=(\d{4}-\d\d-\d\d) time=(\d\d:\d\d:\d\d) ext=(\d+) passes=(\d+) secs=(\d+) bytes=(\d+) fails=(\d+) hold=(\d+) speed=not-read tag=(\S+) result=(PASS|FAIL|ERROR|REFUSED)$')
FAIL = re.compile(r'^MEMSOAK2 v2 FAIL addr=([0-9A-F]{6}) exp=([0-9A-F]{4}) got=([0-9A-F]{4}) xor=([0-9A-F]{4}) pass=(\d+) bg=(\d) elem=(M[0-5]|RA|RB)$')
ENAME = {0: 'M0', 1: 'M1', 2: 'M2', 3: 'M3', 4: 'M4', 5: 'M5'}


def parse(m):
    s = SUM.match(m.lines[0]) if m.lines else None
    fl = [FAIL.match(l) for l in m.lines[1:]]
    return s, [f for f in fl if f], len(m.lines) - 1 - len([f for f in fl if f])


def events(m):
    """the 87h extended-memory call log as (op, address, KB)"""
    return [(o, a, k) for (o, a, k, vt) in m.calls]


def sched_ok(m, extkb, hold, passes=1):
    """the 87h calls (conventional side dropped, as logged) equal the schedule with holds removed, and each hold gap is >= hold seconds of ticks"""
    exp = [e for e in schedule(extkb, passes=passes) if e[0] != 'H']
    got = events(m)
    if got != exp: return False, 'order differs at %d' % next((i for i, (a, b) in enumerate(zip(got, exp)) if a != b), min(len(got), len(exp)))
    # hold: the biggest gaps in virtual ticks between consecutive calls
    need = hold * 18.2065
    gaps = [m.calls[i + 1][3] - m.calls[i][3] for i in range(len(m.calls) - 1)]
    big = [g for g in gaps if g >= 5]
    nh = sum(1 for e in ETAB if e[1] == 2) * NBG * passes
    if len(big) != nh: return False, 'hold gaps %d, expected %d' % (len(big), nh)
    if any(g < need for g in big): return False, 'a hold gap %s is shorter than %.1f ticks' % (min(big), need)
    return True, ''


def wordinfo(addr, bit):
    """byte address + bit -> (word address, bit within the word)"""
    return addr & ~1, (addr & 1) * 8 + bit


# ------------------------------------------------------------------ A
OUT.mkdir(parents=True, exist_ok=True)
if not pathlib.Path(toolpaths.nasm()).is_file():
    cnr('A1', 'assemble', 'NASM not found at ' + toolpaths.nasm())
    sys.exit(2)
COM = build(SRCTEXT, 'MEMSOAK2')
(OUT / 'MEMSOAK2.COM').write_bytes(COM)
ports_in_src = [l for l in SRCTEXT.splitlines() if re.match(r'^\s*(?:\w+:)?\s*(in|out|insb|insw|outsb|outsw)\b', l.split(';')[0])]
check('A1', 'assembles with no output, SPDX header, no em dash, .COM %d B within 1..4000, no in/out instruction in the source (%d found)' % (len(COM), len(ports_in_src)),
      SRCTEXT.startswith('; SPDX-License-Identifier: MIT') and '\u2014' not in SRCTEXT and 0 < len(COM) <= 4000 and not ports_in_src)
check('A2', 'tables derived from the source: %d backgrounds, %d elements (%d reads, %d holds), NBG/NELEM consistent' % (len(BGS), len(ETAB), len(READS), sum(1 for e in ETAB if e[1] == 2)),
      len(BGS) == NBG and len(ETAB) == NELEM and READS and all(b ^ 0xFFFF for b in BGS))
check('A3', 'backgrounds are distinct and every PAIR of bit positions differs in at least one background (intra-word coupling coverage; 5 = log2(16)+1 needed)',
      len(set(BGS)) == 5 and all(any((b >> i & 1) != (b >> j & 1) for b in BGS) for i in range(16) for j in range(i + 1, 16)))
# the March C- element list against the literature text: any(w0); up(r0,w1); up(r1,w0); down(r0,w1); down(r1,w0); any(r0)
MC = [(0xFF, 0), (0, 1), (1, 0), (0, 1), (1, 0), (0, 0xFF)]
dirs = [0, 0, 0, 1, 1, 0]
check('A4', 'the first six elements of etab are March C-: (rd,wr) = %s, directions up/up/up/down/down/up' % MC,
      [(e[2], e[3]) for e in ETAB[:6]] == MC and [e[1] for e in ETAB[:6]] == dirs)

# ------------------------------------------------------------------ C clean runs
SIZES = [(160, 'five full chunks'), (80, 'partial last chunk (32+32+16)'), (32, 'one chunk')]
for ext, why in SIZES:
    m = run(COM, XM(ext), '1')
    s, fl, other = parse(m)
    exp_bytes = NBG * len(READS) * ext * 1024
    okb = bool(s) and int(s[3]) == ext and int(s[4]) == 1 and int(s[6]) == exp_bytes and int(s[7]) == 0 and s[10] == 'PASS' and m.exit == 0 and not fl and other == 0
    check('C1.%d' % ext, 'clean %d KB (%s): PASS, exit 0, fails=0, bytes=%s = %d reads x %d bg x ext, line framed, hold=1, tag -' % (ext, why, s[6] if s else '?', len(READS), NBG),
          okb and s[9] == '-' and s[8] == '1' and m.err is None, (m.lines, m.exit, m.err))
    ok, d = sched_ok(m, ext, 1)
    check('C2.%d' % ext, 'clean %d KB: the 87h calls equal the derived schedule (%d calls: order, direction, chunk size) and %d holds of >= 1 s' % (ext, len(m.calls), sum(1 for e in ETAB if e[1] == 2) * NBG), ok, d)
    check('C3.%d' % ext, 'clean %d KB: no IN/OUT executed (no 8042, no port 61h, no NMI mask), no out-of-range or malformed 87h, nothing unhandled' % ext, not m.ports and not m.oob, (m.ports, m.oob))
    check('C4.%d' % ext, 'clean %d KB: the outfile C:\\MSRES2.TXT holds exactly the printed text' % ext, bytes(m.files.get('C:\\MSRES2.TXT', b'')) == m.text.replace('\r', '').replace('\n', '\r\n').encode('latin1') or
          bytes(m.files.get('C:\\MSRES2.TXT', b'')).decode('latin1') == m.text, (m.files, m.text))
m = run(COM, XM(96), '2 2 R:\\X.TXT B1', pre={'R:\\X.TXT': bytearray(b'OLD\r\n')})
s, fl, other = parse(m)
check('C5', 'two passes, hold 2, custom outfile, tag B1: passes=2, bytes doubled, tag=B1, the pre-existing line survives (append), default file untouched',
      bool(s) and s[4] == '2' and int(s[6]) == 2 * NBG * len(READS) * 96 * 1024 and s[9] == 'B1' and s[8] == '2' and bytes(m.files['R:\\X.TXT']).startswith(b'OLD\r\n') and
      bytes(m.files['R:\\X.TXT']).decode().count('MEMSOAK2 v2 date') == 1 and 'C:\\MSRES2.TXT' not in m.files, (m.lines, m.files))
ok, d = sched_ok(m, 96, 2, passes=2)
check('C6', 'two passes, hold 2 s: schedule over 2 passes and 2 s holds', ok, d)
m = run(COM, XM(96, start_tick=0x1800B0 - 20), '3')
s, fl, other = parse(m)
ok, d = sched_ok(m, 96, 3)
check('C7', 'clock starts 20 ticks before midnight (BDA wraps to 0 during the first hold): PASS, holds still >= 3 s', bool(s) and s[10] == 'PASS' and ok, (m.lines, d))
m1 = run(COM, XM(64), '1 1 C:\\A.TXT')
m2 = XM(64); m2.files.update(m1.files)
m2 = run(COM, m2, '1 1 C:\\A.TXT')
check('C8', 'two runs append two lines to the same outfile (per-run result file, no network)', bytes(m2.files['C:\\A.TXT']).decode('latin1').count('MEMSOAK2 v2 date') == 2, m2.files)

# ------------------------------------------------------------------ F fixtures (RED)
EXT = 160           # five chunks: 0x100000 .. 0x127FFF


def fixture_run(com, faults, args='4', ext=EXT):
    return run(com, XM(ext, faults=faults), args)


def stuck_expect(addr, bit, v):
    """derived: fails = reads whose expected bit differs from the stuck value, over every background"""
    wa, wb = wordinfo(addr, bit)
    n = 0
    for b in BGS:
        for e in READS:
            exp = b if e[2] == 0 else (~b & 0xFFFF)
            if (exp >> wb & 1) != v: n += 1
    return wa, wb, n


def fixture_checks(tag, com, fx, expect_detect=True):
    """-> dict of check id -> bool for the named fixtures, so the same function serves the normal build and the mutants"""
    out = {}
    for name, faults, kind in fx:
        m = fixture_run(com, faults)
        s, fl, other = parse(m)
        det = bool(s) and s[10] == 'FAIL' and m.exit == 1 and len(fl) >= 1 and other == 0
        if kind[0] == 'stuck':
            wa, wb, n = stuck_expect(faults[0]['addr'] + 0x100000, faults[0]['bit'], faults[0]['v'])
            good = det and int(s[7]) == n and len(fl) == min(16, n) and all(int(f[1], 16) == wa and int(f[4], 16) == 1 << wb and (int(f[3], 16) >> wb & 1) == faults[0]['v'] for f in fl)
            out[name] = (good, (m.lines[:4], n, m.err))
        elif kind[0] == 'coupl':
            va = (faults[0]['vic'] + 0x100000) & ~1
            vb = (faults[0]['vic'] & 1) * 8 + faults[0]['vbit']
            good = det and any(int(f[1], 16) == va and int(f[4], 16) == 1 << vb for f in fl) and int(fl[0][1], 16) == va
            out[name] = (good, (m.lines[:4], m.err))
        elif kind[0] == 'retain':
            va = (faults[0]['addr'] + 0x100000) & ~1
            vb = (faults[0]['addr'] & 1) * 8 + faults[0]['bit']
            good = det and all(f[7] in ('RA', 'RB') and int(f[1], 16) == va and int(f[4], 16) == 1 << vb for f in fl) and 0 in m.fired
            out[name] = (good, (m.lines[:4], m.err, m.fired))
        elif kind[0] == 'limit':
            out[name] = (not det and bool(s) and s[10] == 'PASS' and m.exit == 0, (m.lines[:4], m.err))
    return out


FX = [
    ('F1', [dict(k='stuck', addr=0x8123, bit=3, v=1)], ('stuck',)),
    ('F2', [dict(k='stuck', addr=0x1FFFF, bit=7, v=0)], ('stuck',)),
    ('F3', [dict(k='coupl', agg=0x0100, abit=2, vic=0x20040, vbit=5)], ('coupl',)),                # aggressor in chunk 0, victim in chunk 4 (later)
    ('F4', [dict(k='coupl', agg=0x20041, abit=0, vic=0x0102, vbit=6)], ('coupl',)),                # aggressor in chunk 4, victim in chunk 0 (earlier)
    ('F5', [dict(k='coupl', agg=0x4001, abit=0, vic=0x4000, vbit=1)], ('coupl',)),                 # intra-word: victim is the LOW byte, aggressor the HIGH byte of the same word
    ('F6', [dict(k='retain', addr=0x9001, bit=4, T=36)], ('retain',)),
]
LIM = [
    ('L1', [dict(k='coupl', agg=0x4000, abit=0, vic=0x4100, vbit=0)], ('limit',)),               # same chunk, victim after aggressor: overwritten, NOT seen (documented)
]
res = fixture_checks('normal', COM, FX)
TITLES = {
    'F1': 'stuck-at-1 (byte 0x8123 bit 3): FAIL, exit 1, fails and every line match the DERIVED count/bit/word',
    'F2': 'stuck-at-0 (byte 0x1FFFF bit 7, last byte of chunk 3): FAIL, derived count, right word and bit',
    'F3': 'coupling, aggressor in chunk 0 rising flips a victim in chunk 4: reported at the victim word with the victim bit',
    'F4': 'coupling, aggressor in chunk 4 flips a victim in chunk 0 (victim earlier in march order): reported',
    'F5': 'coupling inside one word (aggressor high byte, victim low byte): reported',
    'F6': 'retention (a 1 bit at 0x9001/4 decays after 36 ticks, hold 4 s = 73 ticks): reported, ONLY in RA/RB, retention fault fired',
}
for k, (g, d) in res.items():
    check(k, TITLES[k], g, d)
lim = fixture_checks('normal', COM, LIM)
check('L1', 'LIMIT characterised: coupling between cells of the SAME chunk (victim written after aggressor) is NOT detected (PASS); documented in the README', lim['L1'][0], lim['L1'][1])
m = run(COM, XM(EXT, faults=[dict(k='retain', addr=0x9001, bit=4, T=36)]), '1')
s, fl, other = parse(m)
check('L2', 'LIMIT characterised: hold 1 s (19 ticks) is shorter than the 36-tick retention time so it is NOT detected; the same fixture at hold 4 s IS (F6): the hold is the lever',
      bool(s) and s[10] == 'PASS' and 0 not in m.fired, (m.lines[:3], m.fired))
m = run(COM, XM(EXT, faults=[dict(k='retain', addr=0x9001, bit=4, T=36)]), '4')
sched_ok_d = sched_ok(m, EXT, 4)
check('L3', 'a retention fixture does not disturb the schedule: derived order and holds still hold', sched_ok_d[0], sched_ok_d[1])

# ------------------------------------------------------------------ D doctored logs
mc = run(COM, XM(96), '1')
good_ok, _ = sched_ok(mc, 96, 1)
swapped = XM(96); swapped.calls = list(mc.calls); swapped.calls[3], swapped.calls[5] = swapped.calls[5], swapped.calls[3]
short = XM(96); short.calls = [(o, a, k, vt) for (o, a, k, vt) in mc.calls]
big_idx = [i for i in range(len(short.calls) - 1) if short.calls[i + 1][3] - short.calls[i][3] >= 5][0]
short.calls = [(o, a, k, vt - (40 if i > big_idx else 0)) for i, (o, a, k, vt) in enumerate(short.calls)]
nohold = XM(96); nohold.calls = [(o, a, k, 0) for (o, a, k, vt) in mc.calls]
check('D1', 'schedule checker, both directions: accepts the real log, REJECTS a log with two calls swapped', good_ok and not sched_ok(swapped, 96, 1)[0])
check('D2', 'hold checker, both directions: REJECTS a log whose first hold gap was shortened, and a log with no gaps at all', not sched_ok(short, 96, 1)[0] and not sched_ok(nohold, 96, 1)[0])
sch = [e for e in schedule(96) if e[0] != 'H']
desc = any(sch[i][0] == 'R' and sch[i + 1][0] == 'W' and sch[i + 2][0] == 'R' and sch[i][1] == sch[i + 1][1] and sch[i][1] > sch[i + 2][1] for i in range(len(sch) - 2))
asc = any(sch[i][0] == 'R' and sch[i + 1][0] == 'W' and sch[i + 2][0] == 'R' and sch[i][1] == sch[i + 1][1] and sch[i][1] < sch[i + 2][1] for i in range(len(sch) - 2))
check('D3', 'the derived schedule contains both a descending (M3/M4) and an ascending read-write chunk run, so the order check can tell direction apart', desc and asc)

# ------------------------------------------------------------------ M mutants of the tool
MUT = [
    ('M1', 'M3 direction flipped to up', lambda t: t.replace('db 3, 1, 0, 1', 'db 3, 0, 0, 1'), {'C2.160'}),
    ('M2', 'the hold removed (loop exits at once)', lambda t: t.replace('        cmp ax, [hold_t]\n        jb .w\n', '        cmp ax, [hold_t]\n        jmp .d\n'), {'C2.160', 'F6'}),
    ('M3', 'the compare removed (cmpbuf never called)', lambda t: t.replace('        call cmpbuf\n', ''), {'F1', 'F2', 'F3', 'F4', 'F5', 'F6'}),
    ('M4', 'retention read rows removed (RA/RB read V0/V1 become writes)', lambda t: t.replace('db 6, 0, 0, 0xFF ', 'db 6, 0, 0xFF, 0 ').replace('db 7, 0, 1, 0xFF ', 'db 7, 0, 0xFF, 1 '), {'F6'}),
    ('M5', 'only one background (all five are 5555h)', lambda t: re.sub(r'^bgtab\s+dw.*$', 'bgtab   dw 0x5555, 0x5555, 0x5555, 0x5555, 0x5555', t, flags=re.M), {'A3'}),
]
for mid, why, f, must in MUT:
    t2 = f(SRCTEXT)
    if t2 == SRCTEXT:
        cnr(mid, 'mutant: ' + why, 'the mutation did not change the source (pattern stale)')
        continue
    c2 = build(t2, 'MUT' + mid)
    failed = set()
    if mid == 'M5':
        bg2 = [int(x, 16) for x in re.search(r'^bgtab\s+dw\s+(.+)$', t2, re.M).group(1).replace(',', ' ').split()]
        if not (len(set(bg2)) == 5): failed.add('A3')
    else:
        m = run(c2, XM(160), '1')
        ok, _ = sched_ok(m, 160, 1)
        if not ok: failed.add('C2.160')
        r2 = fixture_checks('mut', c2, [x for x in FX if x[0] in must])
        failed |= {k for k, (g, d) in r2.items() if not g}
    check(mid, 'mutant (%s) is caught: the rows %s FAIL on it (they did: %s)' % (why, sorted(must), sorted(failed)), must <= failed, sorted(failed))

# ------------------------------------------------------------------ X
m = run(COM, XM(160, xms=True), '1')
s, fl, other = parse(m)
check('X1', 'XMS driver present: REFUSED, exit 3, passes=0, no 87h call made', bool(s) and s[10] == 'REFUSED' and m.exit == 3 and s[4] == '0' and s[5] == '0' and not m.calls, (m.lines, m.exit))
m = run(COM, XM(160, no88=True), '1')
s, fl, other = parse(m)
check('X2', 'INT 15h AH=88h returns 0: ERROR, exit 2, the no-extended-memory line, no 87h call', bool(s) and s[10] == 'ERROR' and m.exit == 2 and any('no-extended-memory' in l for l in m.lines) and not m.calls, (m.lines, m.exit))
m = run(COM, XM(160, err_call=7), '1')
s, fl, other = parse(m)
errl = [l for l in m.lines if 'ERR int15h-87h' in l]
check('X3', '87h fails on call 7: ERROR, exit 2, ERR line with ah=02 op=, addr, pass, bg and elem; the run stops there (7 calls)',
      bool(s) and s[10] == 'ERROR' and m.exit == 2 and len(errl) == 1 and re.match(r'^MEMSOAK2 v2 ERR int15h-87h ah=02 op=[RW] addr=[0-9A-F]{6} pass=1 bg=0 elem=M\d$', errl[0]) and m.n87 == 7, (m.lines, m.exit, m.n87))
bad = ['0', '61', 'abc', '1 0', '1 256', '1 1 C:\\X.TXT TOOLONGTAG1', '1 1 C:\\X.TXT T extra', '4x']
rows = []
for a in bad:
    m = run(COM, XM(96), a)
    rows.append((a, m.exit, m.files, m.calls))
check('X4', 'bad command lines %s: exit 9, usage text only, nothing written to any file, no memory touched' % bad, all(r[1] == 9 and not r[2] and not r[3] for r in rows), [r[:3] for r in rows if not (r[1] == 9 and not r[2] and not r[3])])
m = run(COM, XM(96), '60 1 C:\\Z.TXT')
check('X5', 'hold 60 (the maximum) is accepted and held: hold=60 in the line', parse(m)[0] is not None and parse(m)[0][8] == '60' and sched_ok(m, 96, 60)[0], m.lines[:2])
m = run(COM, XM(96))
s, fl, other = parse(m)
check('X6', 'no arguments: defaults hold 4, 1 pass, C:\\MSRES2.TXT, tag -, PASS', bool(s) and s[8] == '4' and s[9] == '-' and s[4] == '1' and 'C:\\MSRES2.TXT' in m.files and s[10] == 'PASS', m.lines)

print('RESULT: %d PASS, %d FAIL, %d COULD-NOT-RUN' % (RES['pass'], RES['fail'], RES['cnr']))
sys.exit(1 if RES['fail'] else (2 if RES['cnr'] else 0))
