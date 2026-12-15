# SPDX-License-Identifier: MIT
"""M15 KBCPROBE.COM under Unicorn (evidence U: emulator only, nothing here touches hardware, a COM port or 86Box).

The tool (tools/benchkit/kbcprobe.asm) is built with NASM, loaded as a COM file in a bare 16-bit Unicorn machine with a fake DOS (INT 21h 09h / 40h / 4Ch) and a
SOFTWARE 8042 (class KM below), a CMOS, the PIC mask port, a COM1 UART and a BDA tick that advances with every Nth read.  Not a real 8042: no firmware timing; the PB686 D8742's
behaviour is NOT MEASURED.  What the model knows: an output buffer queue, the output port (A20 bit 1, speed bit 2), the keyboard interface switch, D1h waiting for its data byte
with no timeout (a command write cancels it), E5h/E8h, and the knobs the plan needs.

Model knobs: stray=True (unknown commands, and E5h/E8h, leave a byte), d0=False (D0h unanswered), ab_fail=True (ABh returns 03h), speed_e (speed bit follows E5h/E8h),
speed_d1 (speed bit follows D1h bit 2), kbd_at_d0=[bytes] (a keyboard byte pending when D0h arrives), ibf_hold_d1=N ticks (IBF stays set after D1h),
d0_hi=True (bits 6/7 read HIGH under ADh; the default reads them LOW under ADh, as the M13/M14 G2 model KM in test_m13_kbc.py does: port & 3Fh while the keyboard interface is off), d0_val=N (D0h returns N), ibf_stuck, script.  Expectations derive from the model and from the tool's own table; none is typed from a previous run.

Usage: python tests/test_m15_kbcprobe.py   (normal build: all checks; then the RED builds, each of which must fail its named checks; exit 1 on any normal FAIL or any RED missed)
"""
import sys, os, re, pathlib, subprocess, tempfile, importlib.util, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import toolpaths
from unicorn import *
from unicorn.x86_const import *

ASM = ROOT / 'tools' / 'benchkit' / 'kbcprobe.asm'
WORK = pathlib.Path(tempfile.gettempdir()) / 'kbcprobe-test'
SEG = 0x1000
tally = collections.Counter()
RUNS = []                # every run made, so a property of the whole suite (W7) is judged over the live population of runs


def _load_host():
    spec = importlib.util.spec_from_file_location('bench_host', str(ROOT / 'tools' / 'bench' / 'bench-host.py'))
    m = importlib.util.module_from_spec(spec); sys.modules['bench_host'] = m; spec.loader.exec_module(m)
    return m
BH = _load_host()

_built = {}
def build(defs=()):
    """-> (COM bytes, linear address of timing_entry).  NASM at the project's path (toolpaths), assembled with a listing to find the timing loop."""
    key = tuple(sorted(defs))
    if key in _built: return _built[key]
    WORK.mkdir(exist_ok=True)
    tag = '_'.join(d.lstrip('-D').replace('=', '') for d in key) or 'normal'
    out, lst = WORK / ('KBCPROBE-%s.COM' % tag), WORK / ('KBCPROBE-%s.lst' % tag)
    r = subprocess.run([toolpaths.nasm(), '-f', 'bin', *key, str(ASM), '-o', str(out), '-l', str(lst)], capture_output=True, text=True)
    if r.returncode: raise SystemExit('nasm failed: ' + r.stdout + r.stderr)
    addr = None
    L = lst.read_text(errors='replace').splitlines()
    for i, l in enumerate(L):
        if re.match(r'^\s*\d+\s+timing_entry:', l):
            addr = int(re.match(r'^\s*\d+\s+([0-9A-F]{8})', L[i + 1]).group(1), 16) + 0x100      # the listing shows offsets from the start of the file; org 0x100
            break
    assert addr is not None, 'timing_entry not found in the listing'
    _built[key] = (out.read_bytes(), addr)
    return _built[key]


class KM:
    """BDA tick + CMOS + PIC + COM1 + the software 8042; records every port access"""
    def __init__(s, timing_addr, p2=0xDF, cmos34=0x01, b5=0x04, pic=0x00, com1=True, **kn):
        s.timing_addr = timing_addr
        s.p2 = p2                                  # output port: bit 1 A20, bit 2 speed (1 = fast), bits 0/4/6/7 set as Phoenix's constants
        s.cmos = bytearray(128); s.cmos[0x34] = cmos34
        s.b5, s.pic, s.pic0, s.com1 = b5, pic, pic, com1
        s.kn = dict(stray=False, d0=True, ab_fail=False, speed_e=False, speed_d1=False, kbd_at_d0=[], ibf_hold_d1=0, d0_hi=False, d0_val=None, ibf_stuck=False, script=[], chord_at=None,
                    resp={}, data_resp={}, cmdbyte=0x45, q0=[])
        s.kn.update(kn)
        s.q, s.kbd_off, s.d1_pending, s.expect_data = list(s.kn['q0']), False, False, None
        s.acc, s.cmds, s.datas, s.cmos_w, s.idx_w, s.p61, s.pic_w = [], [], [], [], [], [], []
        s.d1_cancels, s.d1_resets, s.pending_at_end, s.aa = 0, 0, False, 0
        s.fired = []
        s.ibf_until, s.reads, s.chord_done, s.com, s.lcr = 0, 0, False, bytearray(), 0
        s.out, s.exit, s.stdout_frames = bytearray(), None, []
        s.insn = 0
        s.script = sorted(s.kn['script'])                   # (tick offset from the start, action, value): the BDA, the output buffer and IBF change at scripted ticks
        s.tick0 = 0x00123400
        s.ibf_force = False

    # ---- virtual time: the BDA tick
    @property
    def fast(s): return bool(s.p2 & 4)
    def tick(s, uc): return int.from_bytes(uc.mem_read(0x46C, 4), 'little')
    def set_tick(s, uc, v): uc.mem_write(0x46C, (v & 0xFFFFFFFF).to_bytes(4, 'little'))
    def on_tick_read(s, uc, access, addr, size, value, ud):
        s.reads += 1
        if s.reads % 8 == 0: s.set_tick(uc, s.tick(uc) + 1)
        while s.script and s.tick(uc) >= s.tick0 + s.script[0][0]:
            off, act, val = s.script.pop(0)
            if act == 'b5': s.b5 = val; uc.mem_write(0x4B5, bytes([val]))
            elif act == 'obf': s.q.append(val)
            elif act == 'ibf': s.ibf_force = bool(val)
            s.fired.append((off, act, s.tick(uc)))
        c = s.kn['chord_at']
        if c is not None and not s.chord_done and s.tick(uc) >= c and not s.kbd_off:    # the BIOS handles the chord: toggles the shadow (40:B5 bit 2) and the speed
            s.chord_done = True; s.p2 ^= 4; s.b5 ^= 4
            uc.mem_write(0x4B5, bytes([s.b5]))
    def on_timing(s, uc, addr, size, ud):                    # the timing loop takes 25 ticks fast, 39 slow (ratio 1.55): added when the loop is entered
        s.set_tick(uc, s.tick(uc) + (25 if s.fast else 39))

    # ---- ports
    def _in(s, uc, port, size, ud):
        s.acc.append(('in', port, None))
        if port == 0x64:
            return (1 if s.q else 0) | (2 if (s.tick(uc) < s.ibf_until or s.kn['ibf_stuck'] or s.ibf_force) else 0)
        if port == 0x60:
            return s.q.pop(0) if s.q else 0x00
        if port == 0x21: return s.pic
        if port == 0x71: return s.cmos[s.idx & 0x7F]
        if port == 0x3FD: return 0x60
        return 0
    def _out(s, uc, port, size, val, ud):
        val &= 0xFF
        s.acc.append(('out', port, val))
        if port == 0x21: s.pic = val; s.pic_w.append(val)
        elif port == 0x70: s.idx = val & 0x7F; s.idx_w.append(val)
        elif port == 0x71: s.cmos_w.append((s.idx, val))
        elif port == 0x61: s.p61.append(val)
        elif port == 0x3FB: s.lcr = val
        elif port == 0x3F8 and not s.lcr & 0x80: s.com.append(val)
        elif port == 0x64: s.command(uc, val)
        elif port == 0x60: s.data(uc, val)
    idx = 0

    def command(s, uc, v):
        s.cmds.append(v)
        if s.d1_pending: s.d1_pending = False; s.d1_cancels += 1       # a command write drops the waiting D1h (D3)
        s.expect_data = None
        k = s.kn
        if v == 0xAA: s.aa += 1; s.q.append(0x55)
        elif v == 0xAD: s.kbd_off = True
        elif v == 0xAE: s.kbd_off = False
        elif v == 0x20: s.q.append(k['cmdbyte'])
        elif v == 0xAB: s.q.append(3 if k['ab_fail'] else 0)
        elif v == 0xC0: s.q.append(0xBF)
        elif v == 0xE0: s.q.append(0x02)
        elif v == 0xD0:
            s.q.extend(k['kbd_at_d0'])
            if k['d0']: s.q.append(k['d0_val'] if k['d0_val'] is not None else (s.p2 if (k['d0_hi'] or not s.kbd_off) else (s.p2 & 0x3F)))      # as KM.port_read: bits 6/7 low while the interface is off
        elif v == 0xD1:
            s.d1_pending = True; s.ibf_until = s.tick(uc) + k['ibf_hold_d1'] if k['ibf_hold_d1'] else 0
        elif v == 0xE5:
            if k['speed_e']: s.p2 |= 4
            if k['stray']: s.q.append(0x7E)
        elif v == 0xE8:
            if k['speed_e']: s.p2 &= ~4
            if k['stray']: s.q.append(0x7E)
        elif v == 0xFF: pass
        elif v in k['resp']: s.q.extend(k['resp'][v])
        elif v in k['data_resp']: s.expect_data = v
        elif k['stray']: s.q.append(0x7E)
    def data(s, uc, v):
        s.datas.append(v)
        if s.d1_pending:
            s.d1_pending = False
            s.p2 = v
            if not v & 1: s.d1_resets += 1
            if s.kn['speed_d1']: pass                      # the speed bit is bit 2 of p2 itself: it follows D1h by construction; without speed_d1 it is restored below
            else: s.p2 = (v & ~4) | (s.p2_speed_keep & 4)
        elif s.expect_data is not None:
            s.q.extend(s.kn['data_resp'][s.expect_data]); s.expect_data = None
    p2_speed_keep = 0

    # ---- DOS
    def dos(s, uc, n, ud):
        if n != 0x21: return
        ax = uc.reg_read(UC_X86_REG_AX); ah = ax >> 8
        ds, dx = uc.reg_read(UC_X86_REG_DS), uc.reg_read(UC_X86_REG_DX)
        if ah == 9:
            p = (ds << 4) + dx; b = bytearray()
            while uc.mem_read(p + len(b), 1)[0] != 0x24: b.append(uc.mem_read(p + len(b), 1)[0])
            s.out += b
        elif ah == 0x40:
            cx = uc.reg_read(UC_X86_REG_CX); s.out += bytes(uc.mem_read((ds << 4) + dx, cx))
        elif ah == 0x4C:
            s.exit = ax & 255; uc.emu_stop()


def run(defs, args, **kn):
    """run KBCPROBE <args> once; -> the KM with .exit, .text (stdout), .frames (parsed), .com_text"""
    com, taddr = build(defs)
    m = KM(taddr + SEG * 16 - 0, **kn)
    m.p2_speed_keep = m.p2
    uc = Uc(UC_ARCH_X86, UC_MODE_16)
    uc.mem_map(0, 0x110000)
    uc.mem_write(SEG * 16 + 0x100, com)
    tail = (' ' + args + '\r').encode() if args else b'\r'
    uc.mem_write(SEG * 16 + 0x80, bytes([len(tail) - 1]) + tail)
    uc.mem_write(0x400, (0x3F8 if m.com1 else 0).to_bytes(2, 'little'))
    uc.mem_write(0x4B5, bytes([m.b5]))
    uc.mem_write(0x46C, (0x00123400).to_bytes(4, 'little'))
    uc.mem_write(0, bytes(range(1, 65)))                            # distinctive low memory so the A20 alias test compares something
    refresh = lambda: uc.mem_write(0x100000, bytes(uc.mem_read(0, 64)) + bytes(range(100, 100 + 64)) if not (m.p2 & 2) else bytes(0x5A for _ in range(128)))
    # A20 aliasing: with the gate closed FFFF:0010 (linear 100000h) reads the same bytes as 0000:0000, open it reads its own memory
    m_out = m._out
    def out_a20(uc_, port, size, val, ud):
        m_out(uc_, port, size, val, ud)
        if port == 0x60: refresh()
    refresh()
    uc.hook_add(UC_HOOK_INSN, m._in, None, 1, 0, UC_X86_INS_IN)
    uc.hook_add(UC_HOOK_INSN, out_a20, None, 1, 0, UC_X86_INS_OUT)
    uc.hook_add(UC_HOOK_INTR, m.dos)
    uc.hook_add(UC_HOOK_MEM_READ, m.on_tick_read, None, 0x46C, 0x46D)
    uc.hook_add(UC_HOOK_CODE, m.on_timing, None, taddr_lin := (SEG * 16 + taddr), taddr_lin)
    for r, v in ((UC_X86_REG_DS, SEG), (UC_X86_REG_ES, SEG), (UC_X86_REG_SS, SEG), (UC_X86_REG_CS, SEG), (UC_X86_REG_SP, 0xFFFE)): uc.reg_write(r, v)
    uc.reg_write(UC_X86_REG_EFLAGS, 0x202)
    err = None
    try: uc.emu_start(SEG * 16 + 0x100, 0, 0, 120_000_000)
    except UcError as e: err = str(e)
    m.uc, m.err = uc, err
    m.text = bytes(m.out).decode('latin1')
    m.frames = [BH.parse_frame(l) for l in m.text.split('\n') if '@@M12|' in l]
    m.com_text = bytes(m.com).decode('latin1')
    m.args = args
    RUNS.append(m)
    return m


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', msg)
    return bool(ok)

def fields(f):
    """'ph=B st=00 d0=DF ...' -> dict (keys without the leading space)"""
    d = {}
    for t in f['text'].split():
        k, _, v = t.partition('=')
        d[k] = v
    return d

def near(hexs, want, tol=2): return abs(int(hexs, 16) - want) <= tol     # the model adds 25 / 39 ticks in the loop; its own tick reads add a few more

def no_ports(m): return not m.acc
def clean_ports(m):
    """CMOS only read (never OUT 71h), index writes only 34h and 0Dh (NMI bit clear), port 61h never touched, AAh never sent"""
    return (not m.cmos_w and set(m.idx_w) <= {0x34, 0x0D} and not m.p61 and m.aa == 0 and not any(p == 0x61 for _, p, _ in m.acc))

def table_steps():
    """the step table, derived from the tool's source: [(name, tier, flags-text)]"""
    src = ASM.read_text()
    return [(m.group(1), int(m.group(2)), m.group(3).strip()) for m in re.finditer(r"^\s*STEP '([A-Z0-9]+)',\s*(\d),\s*([^,]+),", src, re.M)]


# ---------------------------------------------------------------------------------------------------------------- the checks
def checks(defs, only=None, quiet=False):
    res = {}
    r0 = len(RUNS)
    want = lambda n: only is None or n in only
    def ck(name, ok, msg):
        res[name] = bool(ok)
        if quiet:
            print('  %s %s [%s] %s' % ('ok  ' if ok else 'FAIL', name, TAG(defs), msg[:150]))
        else:
            check('%s [%s] %s' % (name, TAG(defs), DESC[name]), ok, msg)

    steps = table_steps()
    if want('P1'):
        ck('P1', len(steps) > 20 and {t for _, t, _ in steps} == {0, 1, 2, 3, 4, 5}, 'step table has %d steps over tiers %s' % (len(steps), sorted({t for _, t, _ in steps})))

    # ---- usage
    if want('U1'):
        m = run(defs, '')
        ck('U1', m.exit == 9 and 'KBCPROBE <tier' in m.text and no_ports(m) and not m.frames, 'exit %s, port accesses %d' % (m.exit, len(m.acc)))
    if want('U2'):
        bad = ['6 REST', 'x REST', '2', '0', '0 ', '00 REST', '0 REST CONFIRM extra', '0 REST confirm', '1 AB nope', '- A']
        rs = [(a, run(defs, a)) for a in bad]
        ck('U2', all(m.exit == 9 and no_ports(m) for _, m in rs), 'exit codes %s, port accesses %s' % ([m.exit for _, m in rs], [len(m.acc) for _, m in rs]))

    # ---- refusals: all decided before any port access
    if want('R1'):
        cases = ['0 ZZ', '1 ZZ', '5 NOSUCHSTEPXX', '1 F0', '1 FF', '2 AAA CONFIRM', '3 E5 CONFIRM', '4 D1 CONFIRM']
        rs = [(a, run(defs, a)) for a in cases]
        ck('R1', all(m.exit == 3 and 'not on the allowlist' in m.text and no_ports(m) and not m.frames for _, m in rs), 'exit %s, port accesses %s' % ([m.exit for _, m in rs], [len(m.acc) for _, m in rs]))
    if want('R2'):
        # tier ordering, derived from the table: every step with a tier above the one given is refused, for every tier given
        cases = []
        for name, t, fl in steps:
            if 'F_FORBID' in fl: continue
            for given in range(0, t):
                cases.append('%d %s CONFIRM' % (given, name))
        rs = [(a, run(defs, a)) for a in cases]
        bad = [(a, m.exit, len(m.acc)) for a, m in rs if not (m.exit == 3 and no_ports(m))]
        ck('R2', len(cases) > 100 and not bad, '%d (tier given, step above it) pairs, all exit 3 with no port access; failures %s' % (len(cases), bad[:4]))
    if want('R3'):
        cases = ['2 A', '2 A confirm', '2 A CONFIRMX', '2 A CONFIRMED', '2 REST', '3 A0', '5 WARM', '2 20']
        rs = [(a, run(defs, a)) for a in cases]
        ck('R3', all(m.exit == 3 and 'CONFIRM' in m.text and no_ports(m) for _, m in rs), 'exit %s, port accesses %s' % ([m.exit for _, m in rs], [len(m.acc) for _, m in rs]))
    if want('R4'):
        cases = ['1 AA', '2 AA CONFIRM', '5 AA CONFIRM', '4 CT04 CONFIRM', '4 CT05 CONFIRM', '5 CT04 CONFIRM']
        rs = [(a, run(defs, a)) for a in cases]
        ck('R4', all(m.exit == 3 and 'never allowed' in m.text and no_ports(m) for _, m in rs) and all(m.aa == 0 for _, m in rs),
           'exit %s, port accesses %s, AAh seen %s' % ([m.exit for _, m in rs], [len(m.acc) for _, m in rs], [m.aa for _, m in rs]))
    if want('R5'):
        # every step of tiers 3 to 5 is DEFINED, NOT ENABLED in the normal build, derived from the table; refused at its own tier and at tier 5, with CONFIRM
        cand = [(n, t) for n, t, fl in steps if t >= 3 and 'F_FORBID' not in fl]
        rs = [('%d %s CONFIRM' % (g, n), run(defs, '%d %s CONFIRM' % (g, n))) for n, t in cand for g in sorted({t, 5})]
        bad = [(a, m.exit, len(m.acc)) for a, m in rs if not (m.exit == 3 and 'DEFINED, NOT ENABLED' in m.text and no_ports(m))]
        ck('R5', len(cand) >= 20 and not bad, '%d tier 3-5 steps (%d runs) refused as DEFINED, NOT ENABLED with no port access; failures %s' % (len(cand), len(rs), bad[:4]))

    # ---- tier 0 passive
    base = run(defs, '0 REST', cmos34=0x01, b5=0x04)
    if want('T0'):
        f = base.frames
        fb, fa, fz = (fields(f[0]), fields(f[1]), fields(f[2])) if len(f) == 3 and all('bad' not in x for x in f) else ({}, {}, {})
        ok = base.exit == 0 and len(f) == 3 and [x.get('verdict') for x in f] == ['BEFORE', 'AFTER', 'PASS'] and all(x.get('event') == 'KBCP' and x.get('id') == 'T0-REST' for x in f)
        ok = ok and fb.get('st') is not None and fb['d0'] == '1F' and fb['dp'] == '1' and fb['d0hi'] == '0' and fa['dp'] == '1' and fb['c0'] == 'BF' and fb['e0'] == '02' and fb['b5'] == '04' and fb['cm'] == '01' and fb['ab'] == '00' and fb['a20'] == 'DIFF' and fa['d0'] == '1F'
        ok = ok and fz['rc'] == '0' and fa['sent'] == ','.join('64:%02X' % c for c in (0xAD, 0xC0, 0xE0, 0xD0, 0xAB, 0xC0, 0xE0, 0xD0, 0xAB))
        ok = ok and near(fb['lp'], 25) and near(fa['lp'], 25) and fa['stray'] == '-' and fz['why'] == '-' and fz['eff'] == '-'
        ck('T0', ok, 'exit %s, frames %s; before %s; final %s' % (base.exit, [x.get('verdict') for x in f], fb, fz))
    if want('F1'):
        ck('F1', base.frames and all('bad' not in x for x in base.frames) and base.com_text == base.text.replace('\r\n', '\r\n') and base.com_text.count('@@M12|') == 3,
           'every frame parses with its 8-bit sum (bench-host.parse_frame); COM1 carries the same %d frames as STDOUT: %s' % (base.com_text.count('@@M12|'), base.com_text == base.text))
    if want('W1'):
        # the window: ADh, drain, C0h E0h D0h ABh, [step], C0h E0h D0h ABh, AEh; only the allowlist; PIC mask put back; IRQ1 masked while the window is open
        want_cmds = [0xAD, 0xC0, 0xE0, 0xD0, 0xAB, 0xC0, 0xE0, 0xD0, 0xAB, 0xAE]
        ck('W1', base.cmds == want_cmds and base.pic_w[0] == base.pic0 | 2 and base.pic_w[-1] == base.pic0 and base.pic == base.pic0 and clean_ports(base) and not base.d1_pending,
           'commands %s; PIC writes %s; D1h/data %s' % ([hex(x) for x in base.cmds], [hex(x) for x in base.pic_w], base.datas))
    if want('W2'):
        # the aliveness check (ABh) is run once in EVERY record
        ck('W2', base.cmds.count(0xAB) == 2 and all(fields(x).get('ab') == '00' for x in base.frames[:2]), 'ABh x%d, ab= %s' % (base.cmds.count(0xAB), [fields(x).get('ab') for x in base.frames[:2]]))
    if want('W3'):
        m1, m2 = run(defs, '0 REST', pic=0x00), run(defs, '0 REST', pic=0x02)
        ck('W3', m1.pic == 0x00 and m2.pic == 0x02 and m1.pic_w[0] == 0x02 and m2.pic_w[0] == 0x02 and m1.pic_w[-1] == 0 and m2.pic_w[-1] == 0x02, 'PIC mask as found: %02X -> %02X, %02X -> %02X' % (0, m1.pic, 2, m2.pic))
    if want('W4'):
        # CMOS 34h is only ever read; port 61h never touched; across every run of this suite so far plus a CMOS value that must come back unchanged
        m = run(defs, '0 REST', cmos34=0x5A)
        ck('W4', not m.cmos_w and bytes(m.cmos)[0x34] == 0x5A and fields(m.frames[0])['cm'] == '5A' and set(m.idx_w) <= {0x34, 0x0D} and all(i & 0x80 == 0 for i in m.idx_w) and not m.p61 and m.exit == 0,
           'CMOS writes %s, index writes %s (NMI bit clear), port 61h accesses %d' % (m.cmos_w, [hex(i) for i in m.idx_w], len(m.p61)))
    if want('W5'):
        m = run(defs, '0 REST', com1=False)
        ck('W5', m.exit == 0 and len(m.frames) == 3 and m.com_text == '' and not any(p in range(0x3F8, 0x400) for _, p, _ in m.acc), 'COM1 absent (BDA 40:0 = 0): STDOUT frames %d, no UART access, exit %s' % (len(m.frames), m.exit))
    if want('W6'):
        # a keyboard byte already pending at window open is drained and logged (dr=), not a finding
        m = run(defs, '0 REST', q0=[0x1D, 0x2A])
        fb = fields(m.frames[0])
        ck('W6', m.exit == 0 and fb['dr'] == '1D.2A' and not m.q, 'pending 1D 2A drained and logged: dr=%s, exit %s, buffer left %s' % (fb['dr'], m.exit, m.q))

    # ---- NOANSWER, ERROR, FINDING
    if want('N1'):
        m = run(defs, '0 REST', d0=False)
        f = m.frames
        f0 = fields(f[0])
        ck('N1', m.exit == 2 and f0['d0'] == 'NOANSWER' and f0['dp'] == '-' and fields(f[1])['d0'] == 'NOANSWER' and 'NOD0' in fields(f[2])['why'] and f[2]['verdict'] == 'ERROR' and not m.d1_pending
           and f0['ab'] == '00' and f0['c0'] == 'BF' and f0['e0'] == '02' and f0['b5'] == '04' and f0['cm'] == '01' and len(f0['lp']) == 4 and f0['a20'] == 'DIFF',
           'D0h unanswered: exit %s (not a pass), d0=%s/%s; the rest of the BEFORE record is still written (c0 %s e0 %s b5 %s cm %s lp %s a20 %s ab %s); why=%s' % (m.exit, f0['d0'], fields(f[1])['d0'], f0['c0'], f0['e0'], f0['b5'], f0['cm'], f0['lp'], f0['a20'], f0['ab'], fields(f[2])['why']))
    if want('N2'):
        mg = run(defs, '0 REST'); mh = run(defs, '0 REST', d0_hi=True)              # a real answer: bits 6/7 low (the model default under ADh) or high; both accepted, bit 0 is the rule
        m = run(defs, '0 REST', d0_val=0x1E)                                       # bit 0 clear: not an output-port answer
        m2 = run(defs, '2 A CONFIRM', d0_val=0x1E)                                 # tier 2 keeps running on it
        fg, fh, fb, fz = fields(mg.frames[0]), fields(mh.frames[0]), fields(m.frames[0]), fields(m.frames[2])
        fb2 = fields(m2.frames[0])
        ck('N2', mg.exit == 0 and fg['d0'] == '1F' and fg['dp'] == '1' and fg['d0hi'] == '0' and mh.exit == 0 and fh['d0'] == 'DF' and fh['dp'] == '1' and fh['d0hi'] == '1'
           and m.exit == 1 and fb['d0'] == '1E' and fb['dp'] == '0' and 'D0ODD' in fz['why'] and 'NOD0' not in fz['why'] and m.frames[2]['verdict'] == 'FINDING'
           and m2.exit == 1 and fb2['d0'] == '1E' and fb2['dp'] == '0' and m2.cmds.count(0xD1) == 1 and m2.datas == [(0x1E & 0xFB) | 0xD1] and 'D0ODD' in fields(m2.frames[2])['why'],
           'bits 6/7 low (d0=%s dp=%s d0hi=%s, exit %s) and high (d0=%s dp=%s d0hi=%s, exit %s) are both plain answers; bit 0 clear: raw d0=%s dp=%s, exit %s, why=%s; tier 2 on d0=1E: exit %s, D1h %d, data %s' %
           (fg['d0'], fg['dp'], fg['d0hi'], mg.exit, fh['d0'], fh['dp'], fh['d0hi'], mh.exit, fb['d0'], fb['dp'], m.exit, fz['why'], m2.exit, m2.cmds.count(0xD1), [hex(x) for x in m2.datas]))
    if want('N3'):
        m = run(defs, '2 A CONFIRM', d0=False)
        ck('N3', m.exit == 2 and 0xD1 not in m.cmds and not m.datas and not m.d1_pending, 'tier 2 step A with D0h unanswered writes nothing: exit %s, D1h seen %s, data bytes %s' % (m.exit, 0xD1 in m.cmds, m.datas))
    if want('K1'):
        m = run(defs, '0 REST', kbd_at_d0=[0x1C])
        f = m.frames
        ck('K1', m.exit == 1 and fields(f[0])['d0'] == '1C' and fields(f[0])['dp'] == '0' and not m.q,
           'a keyboard byte pending when D0h arrives is recorded raw, not hidden: exit %s, d0=%s dp=%s, ab=%s, stray=%s, buffer left %s' % (m.exit, fields(f[0])['d0'], fields(f[0])['dp'], fields(f[0])['ab'], fields(f[1])['stray'], m.q))
    if want('K2'):
        m = run(defs, '0 REST', kbd_at_d0=[0x1C])
        f = m.frames
        ck('K2', fields(f[0])['ab'] == '00' and 'STRAY' in fields(f[2])['why'] and not m.q, 'the late byte is not read as the answer to the next command (ab=%s), is logged and flagged: why=%s' % (fields(f[0])['ab'], fields(f[2])['why']))
    if want('W8'):
        # every exit path re-enables the keyboard interface: AEh is the last command whenever ADh was sent, and the PIC mask is back as found
        scen = [('0 REST', {}), ('0 REST', {'d0': False}), ('0 REST', {'ab_fail': True}), ('0 REST', {'ibf_stuck': True}), ('2 C CONFIRM', {'ibf_hold_d1': 8}), ('2 B CONFIRM', {'stray': True}),
                ('2 A CONFIRM', {'d0': False}), ('0 CHORD', {}), ('1 20', {}), ('0 WATCH 3', {})]
        rs = [(a, k, run(defs, a, **k)) for a, k in scen] + [('G', {}, run(defs + ('-DTEST_GUARD=0xB1',), '0 REST'))]
        bad = [(a, k, m.exit, [hex(c) for c in m.cmds[-2:]]) for a, k, m in rs if not (m.cmds and m.cmds[-1] == 0xAE and m.kbd_off is False and m.pic == m.pic0)]   # AEh is forced even when ADh could not be written (IBF stuck): the interface state is then unknown
        pop = [m for m in RUNS[r0:] if 0xAD in m.cmds]
        bad_pop = [m.args for m in pop if not (m.cmds[-1] == 0xAE and m.kbd_off is False and m.pic == m.pic0)]
        ck('W8', len(pop) > 15 and not bad and not bad_pop, 'AEh last and the PIC mask as found on every path (OK, ERROR %d, FINDING, REFUSED after open, stuck IBF, D1h abort); %d scenarios, plus all %d runs that sent ADh: failures %s %s' % (sum(1 for _, _, m in rs if m.exit == 2), len(rs), len(pop), bad[:3], bad_pop[:3]))
    if want('A1'):
        m = run(defs, '0 REST', ab_fail=True)
        f = m.frames
        ck('A1', m.exit == 1 and f[2]['verdict'] == 'FINDING' and fields(f[0])['ab'] == '03' and 'ABNZ' in fields(f[2])['why'], 'ABh answers 03h: exit %s (FINDING), why=%s' % (m.exit, fields(f[2])['why']))
    if want('A2'):
        # dead 8042: nothing answers at all: could-not-run, bounded (the run ends)
        m = run(defs, '0 REST', d0=False, resp={}, cmdbyte=0)
        ck('A2', m.exit == 2, 'exit %s' % m.exit)

    # ---- tier 1
    if want('T1'):
        m = run(defs, '1 20', cmdbyte=0x47)
        fa = fields(m.frames[1])
        ck('T1', m.exit == 0 and fa['cb'] == '47' and m.cmds.count(0x20) == 1 and m.frames[0]['id'] == 'T1-20',
           '1 20: exit %s, command byte %s, 20h sent %d time' % (m.exit, fa['cb'], m.cmds.count(0x20)))
    if want('T1b'):
        m = run(defs, '1 AB'); m2 = run(defs, '1 AB', ab_fail=True)
        ck('T1b', m.exit == 0 and fields(m.frames[1])['ab2'] == '00' and m.cmds.count(0xAB) == 3 and m2.exit == 1 and fields(m2.frames[1])['ab2'] == '03',
           '1 AB: exit %s ab2=%s; with ABh failing exit %s ab2=%s' % (m.exit, fields(m.frames[1])['ab2'], m2.exit, fields(m2.frames[1])['ab2']))
    if want('T0c'):
        # the chord step: window closed between the records (interface and IRQ1 as the BIOS has them), the chord toggles speed + shadow, effects recorded, exit 0
        m = run(defs, '0 CHORD', chord_at=0x00123400 + 60)
        f = m.frames; fb, fa, fz = fields(f[0]), fields(f[1]), fields(f[2])
        gap = m.cmds[m.cmds.index(0xAE):m.cmds.index(0xAE) + 2]
        ck('T0c', m.exit == 0 and gap == [0xAE, 0xAD] and fb['d0'] == '1F' and fa['d0'] == '1B' and fa['b5'] == '00' and near(fa['lp'], 39) and set(fz['eff'].split(',')) == {'BIT2', 'LOOP', 'B5'} and fz['why'] == '-' and 'press' in m.text
           and m.pic_w == [2, 0, 2, 0], 'chord: exit %s, d0 %s -> %s, b5 %s -> %s, lp %s -> %s, eff=%s, commands around the gap %s, PIC writes %s' % (m.exit, fb['d0'], fa['d0'], fb['b5'], fa['b5'], fb['lp'], fa['lp'], fz['eff'], [hex(x) for x in gap], m.pic_w))
    if want('T0d'):
        m = run(defs, '0 CHORD')                                           # no chord pressed: no change, eff=- (NO EFFECT is not a pass of anything, just exit 0 and eff=-)
        fz = fields(m.frames[2])
        ck('T0d', m.exit == 0 and fz['eff'] == '-', 'no chord: exit %s eff=%s' % (m.exit, fz['eff']))

    # ---- tier 0 WATCH
    if want('WT1'):
        # scripted: 40:B5 changes at +150 and +260 ticks, a byte reaches the output buffer at +210; 25 s = 455 ticks, so two 10 s heartbeats
        m = run(defs, '0 WATCH 25', script=[(150, 'b5', 0x00), (210, 'obf', 0x1D), (260, 'b5', 0x04)])
        ev = [(f['verdict'], fields(f)) for f in m.frames if f['event'] == 'KBCW']
        chg = [fl for v, fl in ev if v == 'CHG']; hb = [fl for v, fl in ev if v == 'HB']
        t0 = m.tick0
        fired = {a: t for (o, a, t) in m.fired}
        got = [(int(fl['t'], 16), fl['st'], fl['b5']) for fl in chg]
        want_ev = [((t0 + 150) & 0xFFFF, '00', '00'), ((t0 + 210) & 0xFFFF, '01', '00'), ((t0 + 260) & 0xFFFF, '01', '04')]     # the frame carries the low 16 bits of the BDA tick
        within = len(got) == 3 and all(w[0] <= g[0] <= w[0] + 4 and g[1:] == w[1:] for g, w in zip(got, want_ev))
        between = m.cmds[m.cmds.index(0xAE) + 1:len(m.cmds) - m.cmds[::-1].index(0xAD) - 1] if m.cmds.count(0xAD) == 2 else None
        ck('WT1', m.exit == 0 and within and len(hb) == 2 and between == [] and m.cmds == [0xAD, 0xC0, 0xE0, 0xD0, 0xAB, 0xAE, 0xAD, 0xC0, 0xE0, 0xD0, 0xAB, 0xAE] and not m.datas
           and fields(m.frames[0])['ph'] == 'B' and any(f['verdict'] == 'AFTER' for f in m.frames) and fields([f for f in m.frames if f['verdict'] == 'AFTER'][0])['dr'] == '1D' and m.com_text.count('@@M12|') == len(m.frames),
           'WATCH 25: exit %s, change events (tick, st, b5) %s want %s, heartbeats %d, commands between the BEFORE and AFTER windows %s, all commands %s' % (m.exit, [(hex(a), b, c) for a, b, c in got], [(hex(a), b, c) for a, b, c in want_ev], len(hb), between, [hex(c) for c in m.cmds]))
    if want('WT2'):
        m = run(defs, '0 WATCH 20', script=[(120, 'ibf', 1), (230, 'ibf', 0)])       # IBF set for 110 ticks (6 s), then clear
        m0 = run(defs, '0 WATCH 20', script=[(120, 'ibf', 1), (140, 'ibf', 0)])      # a brief IBF is not a finding
        ck('WT2', m.exit == 1 and 'IBFSTK' in fields(m.frames[-1])['why'] and m0.exit == 0, 'IBF stuck 6 s during WATCH: exit %s why=%s; a 20-tick IBF: exit %s' % (m.exit, fields(m.frames[-1])['why'], m0.exit))
    if want('WT3'):
        bad = ['0 WATCH 0', '0 WATCH 301', '0 WATCH x', '0 WATCH 5 6', '0 WATCH 5 CONFIRM extra', '0 WATCH CONFIRM 5', '0 WATCH 5 junk', '0 WATCH -3']
        rs = [(a, run(defs, a)) for a in bad]
        r2 = [(a, run(defs, a)) for a in ('2 WATCH 5', '2 WATCH 5 junk', '2 WATCH')]
        ok_ = run(defs, '2 WATCH 3 CONFIRM'); dflt = run(defs, '0 WATCH', d0=True)
        hb = [f for f in dflt.frames if f['verdict'] == 'HB']
        ck('WT3', all(m.exit == 9 and no_ports(m) for _, m in rs) and all(m.exit == 3 and no_ports(m) for _, m in r2) and ok_.exit == 0 and len(hb) == (60 * 182 // 10 - 1) // 182,
           'bad WATCH arguments exit %s (no port access); tier 2 without CONFIRM exit %s; "2 WATCH 3 CONFIRM" exit %s; default 60 s gives %d heartbeats (every 182 ticks, none at the very end)' % ([m.exit for _, m in rs], [m.exit for _, m in r2], ok_.exit, len(hb)))
    if want('WT4'):
        m = run(defs, '0 WATCH 4', d0=False)
        ck('WT4', m.exit == 2 and 'NOD0' in fields(m.frames[-1])['why'], 'WATCH with D0h unanswered: exit %s' % m.exit)

    # ---- tier 2 matrix, derived from the model: start arm x which element the model's speed follows
    if want('M1'):
        bad, n = [], 0
        for start in (0xDF, 0xDB):
            for knobs in ({'speed_e': True}, {'speed_d1': True}, {'speed_e': True, 'speed_d1': True}, {}):
                for step in 'ABCD':
                    n += 1
                    m = run(defs, '2 %s CONFIRM' % step, p2=start, **knobs)
                    fr = m.frames; fa = fields(fr[1]) if len(fr) == 3 else {}
                    s0 = (start >> 2) & 1; t = 1 - s0
                    e_ok, d1_ok = knobs.get('speed_e', False), knobs.get('speed_d1', False)
                    final = s0
                    if step == 'A' and d1_ok: final = t
                    if step == 'B' and e_ok: final = t
                    if step == 'C': final = t if (e_ok or d1_ok) else s0
                    if step == 'D': final = (1 - t) if e_ok else (t if d1_ok else s0)
                    eff = set()
                    if final != s0: eff = {'BIT2', 'LOOP'}
                    d1val = ((start & 0xFB) | (t << 2) | 0xD1)
                    e_t = 0xE5 if t else 0xE8
                    e_d = 0xE8 if t else 0xE5
                    want_cmds = {'A': [0xD1], 'B': [e_t], 'C': [0xD1, e_t], 'D': [0xD1, e_d]}[step]
                    want_data = [] if step == 'B' else [d1val]
                    got_cmds = [c for c in m.cmds if c in (0xD1, 0xE5, 0xE8)]
                    ok = (m.exit == 0 and len(fr) == 3 and int(fa['d0'], 16) >> 2 & 1 == final and near(fa['lp'], 25 if final else 39) and set(x for x in fields(fr[2])['eff'].split(',') if x != '-') == eff
                          and got_cmds == want_cmds and m.datas == want_data and fields(fr[2])['why'] == '-' and not m.d1_pending and m.d1_resets == 0 and clean_ports(m) and m.kbd_off is False)
                    if not ok: bad.append((hex(start), tuple(knobs), step, m.exit, got_cmds, m.datas, fa.get('d0'), fields(fr[2]).get('eff') if len(fr) == 3 else None))
        ck('M1', n == 32 and not bad, '%d runs (2 start arms x 4 model behaviours x steps A-D): exact command/data bytes, speed bit, loop ticks, eff= all as the model dictates; failures %s' % (n, bad[:3]))
    if want('M2'):
        # D1h data byte: bit 0 never clear, bit 4 set, bits 6/7 set, A20 (bit 1) as read, bit 2 as asked; and D1h comes with its data byte before any E command
        m = run(defs, '2 C CONFIRM', p2=0xDD, speed_e=True)
        d = m.datas[0] if m.datas else 0
        ck('M2', m.datas == [0xD9] and d & 1 and d & 0xD0 == 0xD0 and (d & 2) == (0xDD & 2) and (d >> 2 & 1) == 0 and m.d1_resets == 0 and m.cmds.index(0xD1) < m.cmds.index(0xE8),
           'start p2=DDh (fast, A20 closed), step C to slow: data %s (bits 0/4/6/7 set, A20 as read, bit 2 = 0)' % [hex(x) for x in m.datas])
    if want('X1'):
        # an abort between D1h and its data byte (IBF stuck 8 ticks): FFh cancels, no half-sent D1h is left, no data byte, exit 2
        m = run(defs, '2 C CONFIRM', ibf_hold_d1=8, speed_e=True, speed_d1=True)
        i = m.cmds.index(0xD1) if 0xD1 in m.cmds else -1
        ck('X1', m.exit == 2 and not m.d1_pending and m.cmds[i + 1:i + 2] == [0xFF] and not m.datas and 0xE5 not in m.cmds and 'D1ABORT' in fields(m.frames[2])['why'] and m.d1_resets == 0 and m.kbd_off is False and 0 <= m.cmds.index(0xFF) < m.cmds.index(0xAE),
           'IBF stuck after D1h: exit %s, D1h pending at exit %s, command after D1h %s, data bytes %s, why=%s' % (m.exit, m.d1_pending, [hex(x) for x in m.cmds[i + 1:i + 2]], m.datas, fields(m.frames[2])['why']))
    if want('S1'):
        m = run(defs, '2 B CONFIRM', stray=True, speed_e=True)
        f = m.frames
        ck('S1', m.exit == 1 and f[2]['verdict'] == 'FINDING' and fields(f[1])['stray'] == '7E' and 'STRAY' in fields(f[2])['why'] and not m.q,
           'E5h/E8h returning a byte (unknown command leaves a byte): exit %s, stray=%s, why=%s, buffer left %s' % (m.exit, fields(f[1])['stray'], fields(f[2])['why'], m.q))
    if want('S2'):
        m = run(defs, '0 REST')
        ck('S2', m.exit == 0 and fields(m.frames[1])['stray'] == '-', 'a quiet 8042 leaves no stray: stray=%s' % fields(m.frames[1])['stray'])

    # ---- guard fixtures: a build that makes REST try a command that is not on its list; the runtime guard must stop it before it is written
    if want('G1'):
        rs = []
        for b in (0xAA, 0xB1, 0xFF, 0xD1):
            m = run(defs + ('-DTEST_GUARD=0x%02X' % b,), '0 REST')
            rs.append((b, m.exit, b in m.cmds, m.aa, m.cmds[-1:] == [0xAE]))
        ck('G1', all(e == 3 and not seen and a == 0 and ae for _, e, seen, a, ae in rs), 'REST that tries AAh / B1h / FFh / D1h: exit, command seen by the model, AAh count, AEh last: %s' % rs)
    if want('G2'):
        m = run(defs + ('-DTEST_GUARD=0xAA',), '0 REST')
        ck('G2', m.exit == 3 and m.aa == 0 and 'stopped before it was written' in m.text, 'AAh through the runtime guard: exit %s, AAh reached the 8042 %d times' % (m.exit, m.aa))

    # ---- the generic command path, with the all-steps fixture build (the normal build refuses these: R5)
    if want('E1'):
        E = defs + ('-DTEST_ENABLE_ALL',)
        a0 = run(E, '3 A0 CONFIRM', resp={0xA0: [0x41, 0x4D]})
        a2 = run(E, '4 A2 CONFIRM', stray=True)
        ct = run(E, '4 CT00 CONFIRM', data_resp={0xA1: [0x38]})
        p22 = run(E, '4 P22 CONFIRM')
        und = run(E, '5 A20LOOP CONFIRM')
        ok = (a0.exit == 0 and fields(a0.frames[1])['stray'] == '41.4D' and 0xA0 in a0.cmds and 'why=' in a0.frames[2]['text']
              and a2.exit == 1 and fields(a2.frames[1])['stray'] == '7E' and a2.cmds.count(0xA2) == 1
              and ct.exit == 0 and fields(ct.frames[1])['stray'] == '38' and ct.cmds.count(0xA1) == 1 and ct.datas == [0x00]
              and p22.exit == 0 and p22.cmds.count(0xFB) == 1 and p22.cmds.count(0xFE) == 0 and und.exit == 3 and no_ports(und))
        ck('E1', ok, 'fixture build: A0h bytes %s exit %s; A2h stray exit %s; CT00 data %s id %s; P22 sends FBh only; A20LOOP (no action) refused %s' %
           (fields(a0.frames[1])['stray'], a0.exit, a2.exit, ct.datas, fields(ct.frames[1])['stray'], und.exit))
    if want('W7'):
        pop = RUNS[r0:]
        ran = [m for m in pop if m.cmds]            # runs that reached the 8042
        ck('W7', len(ran) > 30 and not any(m.cmos_w or m.p61 or m.aa or m.err for m in pop),
           'over all %d runs of this build (%d reached the 8042): no OUT 71h (CMOS never written), no access to port 61h, no AAh, no emulator error' % (len(pop), len(ran)))
    return res


TAG = lambda defs: ('RED ' + ' '.join(d[2:] for d in defs)) if defs else 'normal'
DESC = {
    'P1': 'the step table (derived from the source) covers tiers 0-5',
    'U1': 'no arguments: usage, exit 9, no port touched, no frame',
    'U2': 'bad arguments (tier out of range, missing step, extra word, junk third word below tier 2): usage, exit 9, no port touched',
    'R1': 'a step not on the allowlist is REFUSED (exit 3) before any port access',
    'R2': 'every step above the tier given is REFUSED (exit 3), for every (tier given, step) pair of the table, before any port access',
    'R3': 'tier 2 and above without the literal word CONFIRM is REFUSED (exit 3) before any port access',
    'R4': 'AAh (and the C&T 04h/05h sub-commands) are never allowed: REFUSED, no port access, AAh never reaches the 8042',
    'R5': 'every tier 3-5 step is DEFINED, NOT ENABLED in the normal build: REFUSED before any port access',
    'T0': 'tier 0 REST: before/after/verdict frames, every record field as the model dictates, exit 0',
    'F1': 'frames are valid BK frames (sum, six fields); COM1 carries exactly what STDOUT carries',
    'W1': 'the window: ADh, C0h E0h D0h ABh, ..., AEh; PIC IRQ1 mask on while open and as found after; nothing else sent',
    'W2': 'the ABh aliveness check runs in every record and its result is recorded',
    'W3': 'the PIC IRQ1 mask is restored as found (set and clear)',
    'W4': 'CMOS 34h is only read (no OUT 71h, index 34h/0Dh, NMI bit clear), port 61h untouched',
    'W5': 'COM1 absent: the run still works, no UART access, exit unaffected',
    'W8': 'every exit path (OK, ERROR, FINDING, REFUSED after the window opened, stuck IBF, D1h abort) ends with AEh and the PIC mask as found',
    'WT1': 'WATCH: events exactly when 40:B5 / status change, heartbeats every 10 s, no command and no drain between the BEFORE and AFTER windows, BEFORE and AFTER records written',
    'WT2': 'WATCH: IBF set for over 2 s is a FINDING (IBFSTK); a brief IBF is not',
    'WT3': 'WATCH arguments: secs 1 to 300 (default 60), bad ones exit 9 with no port access; tier 2 needs CONFIRM',
    'WT4': 'WATCH with D0h unanswered: exit 2',
    'W7': 'across every run: CMOS never written, port 61h never touched, AAh never sent',
    'W6': 'bytes pending at window open are drained and logged (dr=), the buffer is left empty',
    'N1': 'D0h unanswered (no byte): NOANSWER in both records, exit 2 (could-not-run), the rest of the BEFORE record still written',
    'N2': 'D0h: the M14 rule (bit 0 set = dp=1; bits 6/7 low or high only change d0hi, never a finding); bit 0 clear is recorded raw (dp=0) as a D0ODD FINDING (exit 1), not an error; tier 2 keeps running on it',
    'N3': 'tier 2 step with no D0h answer writes nothing (no D1h, no data), exit 2',
    'K1': 'a keyboard byte pending when D0h arrives is recorded raw (dp=0, a finding), nothing left in the buffer',
    'K2': 'the late byte does not shift the next answers (ABh still reads 00) and is logged and flagged STRAY',
    'A1': 'ABh nonzero is a FINDING (exit 1)',
    'A2': 'a dead 8042 ends the run, bounded, exit 2',
    'T1': 'tier 1 step 20: command byte read and recorded, exit 0',
    'T1b': 'tier 1 step AB: ab2 recorded; nonzero is a FINDING',
    'T0c': 'tier 0 CHORD: window closed between records, a chord is recorded as BIT2/LOOP/B5 effect, exit 0',
    'T0d': 'tier 0 CHORD without a chord: eff=- (no effect), exit 0',
    'M1': 'tier 2 matrix A-D over start arms and model behaviours: exact commands and data bytes, speed bit, loop ratio, eff=',
    'M2': 'D1h data byte keeps bit 0, sets bits 4/6/7, keeps A20, D1h always followed by its data byte before E5h/E8h',
    'X1': 'abort between D1h and its data byte: FFh cancels, no half-sent D1h is left, no data written, exit 2',
    'S1': 'a byte after E5h/E8h (unknown command leaves a byte) is a STRAY finding (exit 1) and is read out of the buffer',
    'S2': 'a quiet 8042 leaves no stray',
    'G1': 'runtime guard: a command not on the step\'s list (AAh, B1h, FFh, D1h) is stopped before it is written (exit 3), the window is closed',
    'G2': 'AAh through the runtime guard never reaches the 8042',
    'E1': 'fixture build (all steps enabled): generic command path - response bytes, stray finding, data byte, pulse command, no-action step refused',
}

# the RED builds and the checks each must make FAIL
REDS = [
    (('-DBUG_KBCP_TIER',), ('R2',)),
    (('-DBUG_KBCP_NOALIVE',), ('W2',)),
    (('-DBUG_KBCP_AAH',), ('R4',)),
    (('-DBUG_KBCP_GUARD',), ('G1',)),
    (('-DBUG_KBCP_HALFD1',), ('X1',)),
    (('-DBUG_KBCP_D0STRICT',), ('N2',)),
    (('-DBUG_KBCP_NOAE',), ('W8',)),
    (('-DBUG_KBCP_WATCHCMD',), ('WT1',)),
]

if __name__ == '__main__':
    print('KBCPROBE tests, evidence U (Unicorn, software 8042 model): nothing here is iron')
    good = checks(())
    good_fail = tally['FAIL']
    print('normal build: %d PASS, %d FAIL, 0 COULD-NOT-RUN' % (tally['PASS'], good_fail))
    missed, red_lines = [], []
    for defs, names in REDS:
        t0 = (tally['PASS'], tally['FAIL'])
        r = checks(defs, only=None, quiet=True)
        caught = [n for n in names if not r.get(n, True)]
        other = sorted(n for n, ok in r.items() if not ok and n not in names)
        for n in names:
            c = n in caught
            line = '%s RED %s %s %s' % ('PASS' if c else 'FAIL', ' '.join(defs), 'caught by' if c else 'NOT CAUGHT by', n)
            print(line); red_lines.append(line)
            if not c: missed.append(' '.join(defs) + ':' + n)
        print('     (RED %s also failed: %s)' % (' '.join(defs), other or 'nothing else'))
    # the RED builds' own check lines are expected failures: report the real counts of the normal build apart
    print('RESULT normal build %d FAIL; REDs: %d of %d named checks caught; REDs missed: %s' % (good_fail, sum(len(n) for _, n in REDS) - len(missed), sum(len(n) for _, n in REDS), missed or 'none'))
    sys.exit(1 if good_fail or missed else 0)
