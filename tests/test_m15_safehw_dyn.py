# SPDX-License-Identifier: MIT
"""M15 SAFEHW gate, dynamic part (SH-1, SH-3, SH-5) under Unicorn.  Spec: <repo>\\docs\\M15-SAFEHW-SPEC-2026-10-14.md (D88).
TEST-AND-RECORDS ONLY: nothing in src/ or boards/ is touched.  Evidence label U (a modelled ATA channel and a modelled 765 controller: logic, not iron).

Instrument.  A port-write tracer sits in front of the existing models (tests/ata_model.py for the ATA channel; the strict RF/RG floppy controller of
tests/test_floppy_m9f.py and tests/test_m14_g3.py, executed from those files so there is ONE controller model).  It records OUTs to 1F0-1F7, 3F2, 3F4-3F7, 70/71, 60/64,
the 8237 (00-0F, 81-8F), decodes the ATA command byte written to 1F7h and the FIRST byte of every FDC command phase (a parameter byte equal to 45h is not a command).
The FDC opcode is masked to its low five bits (MT, MFM and SK are flags): 05h WRITE DATA, 09h WRITE DELETED DATA, 0Dh FORMAT TRACK are media-modifying.
Second, differently shaped measurement: a digest of the modelled media (ATA sectors, floppy tracks) before and after, and the model's own write log.

  SH-1  cold POST, warm boot, Ctrl-Alt-Del, Setup entry+exit without save, detection, enumeration (INT 19h), ROM scan, an INT 13h sweep: no media-modifying command, both boards.
  SH-3  invalid INT 13h requests fail before the relevant command (ATA and floppy), the trace is part of the assertion; AH=05h on ATA pinned to 0Ch with no command.
  SH-5  floppy fault injection: bounded time, retries stop, motor off armed or done, controller not left busy, the caller gets an error.

Output: PASS / FAIL / COULD-NOT-RUN lines, then one line  SAFEHW-DYN {json}.  Exit 0 = every gate PASS, 1 = any FAIL, 2 = no FAIL but something COULD-NOT-RUN (never green).
Every number printed is derived (from the source, the live BIOS, or the trace); none is typed.   Usage: python tests/test_m15_safehw_dyn.py [--only SH-1,SH-3,SH-5] [--quick] [-D<NAME> ...]
FRZ-4: each -D item is a build define applied to every image built and judged (tools/smoke.py --red); the other items are this suite's options, as before."""
import sys, os, re, json, hashlib, pathlib, collections, time, argparse

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
from harness import *
from priv import P, PH
from ata_model import AtaDev, AtaIde

BOARDS = ('pb686', '86box-neat')
RES = []


def rec(gate, name, status, msg='', kind='check', board=''):
    RES.append(dict(gate=gate, name=name, status=status, msg=msg, kind=kind, board=board))
    print(status, ('RED ' if kind == 'red' else '') + name, '|', msg, flush=True)


def check(gate, name, cond, msg='', board=''):
    rec(gate, name, 'PASS' if cond else 'FAIL', msg, board=board)
    return bool(cond)


def cnr(gate, name, why, board='', kind='check'):
    rec(gate, name, 'COULD-NOT-RUN', why, kind=kind, board=board)


def red(gate, name, caught, msg, board=''):
    rec(gate, name, 'PASS' if caught else 'FAIL', msg + ('' if caught else ' | RED NOT CAUGHT'), kind='red', board=board)


def ran(gate, what, res, board, detail=''):
    """an empty case list is a failure of the TEST itself, never a pass and never a red that ran: recorded as a FAIL.  -> res (for the loop or the count)"""
    if not res:
        check(gate, f'test set-up: {what} ran at least one case', False, detail or 'the case list is empty', board=board)
    return res


# ============================================================ facts derived from the source (none typed)
def srcf(p):
    return (ROOT / p).read_text(encoding='utf-8')


def body(text, label):
    m = re.search(r'^' + re.escape(label) + r':.*?(?=^[A-Za-z_][A-Za-z0-9_]*:|\Z)', text, re.M | re.S)
    return m.group(0) if m else ''


def derive_facts():
    """the floppy bounds of spec section 'Facts measured before the gate', re-derived from floppy.inc / int13.asm.  A value that cannot be derived is None (-> COULD-NOT-RUN downstream)."""
    fl, i13 = srcf('src/storage/floppy.inc'), srcf('src/core/int13.asm')
    f = {}
    polls = []
    for fn in ('fd_out', 'fd_in'):
        b = body(fl, fn)
        polls.append(65536 if re.search(r'xor\s+cx,\s*cx\s*\n\s*mov\s+dx,\s*0x3F4', b) and re.search(r'\bloop\s+\.w\b', b) else None)
    f['POLLS'] = polls[0] if polls[0] == polls[1] else None
    waits, cur = collections.defaultdict(list), None
    falls, last = {}, None                  # falls[r] = the global label routine r runs on into (its last instruction before that label is no ret/jmp/iret)
    lines = fl.split('\n')
    for i, ln in enumerate(lines):
        m = re.match(r'^([a-z_][a-z0-9_]*):', ln)
        if m:
            if cur is not None and last is not None and not re.match(r'(ret[fn]?|iret|jmp)\b', last):
                falls[cur] = m.group(1)
            cur, last = m.group(1), None
        code = re.sub(r';.*', '', re.sub(r'^\s*[.%\w]+:', '', ln)).strip()
        if code and not code.startswith('%'):
            last = code
        m = re.match(r'\s*mov\s+cx,\s*(\d+)\b', ln)
        if m and i + 1 < len(lines):
            nxt = lines[i + 1].strip()
            if nxt.startswith('call fd_wait'):
                waits[cur].append(int(m.group(1)))
            elif nxt.startswith('call fd_delay'):
                waits['delay:' + cur].append(int(m.group(1)))
    # D144 (FPS-1, 1ce86af): a routine's waits are found by what it runs, not by the name of the label nearest the wait. fd_reset now runs on into its second
    # entry fd_reset_di, where its 18-tick reset wait sits; following the fall-through credits that wait to fd_reset again (the same ceiling as before).
    for r in list(falls):
        seen, n = {r}, falls[r]
        while n is not None and n not in seen:
            seen.add(n)
            waits[r] += waits.get(n, [])
            if 'delay:' + n in waits:
                waits['delay:' + r] += waits['delay:' + n]
            n = falls.get(n)
    waits = {k: v for k, v in waits.items() if v}
    f['WAITS'] = dict(waits)
    m = re.search(r'mov\s+bh,\s*(\d+)', body(fl, 'fd_recal'))
    f['RECAL_TRIES'] = int(m.group(1)) if m else None
    m = re.search(r'%ifndef BUG_FD_RETRY\s*\n\s*jmp fd_attempt', body(fl, 'fd_run'))
    f['ATTEMPTS'] = 1 if m else None
    m = re.search(r'cmp byte \[0x40\], 0xFF\s*\n\s*jne \.e\s*\n\s*mov byte \[0x40\], (0x[0-9A-Fa-f]+)', body(fl, 'flop13'))
    if not m:       # M19 F-FLOP-2: the reload is unconditional (the CMP/JNE only under %ifdef M19_NO_FLOP2); the line keeps its own comment
        m = re.search(r'\n\s*mov byte \[0x40\], (0x[0-9A-Fa-f]+)\s*; motor off after', body(fl, 'flop13'))
    f['MOTOR_TO'] = int(m.group(1), 16) if m else None
    tb, sp = body(fl, 'fd_tbl'), body(fl, 'fd_spin')
    m1, m2, m3, m4 = (re.search(r'cmp ah, (\d+)\s*\n\s*ja \.d', tb), re.search(r'mov cx, (\d+)\s*\n\s*mul cx', sp), re.search(r'add ax, (\d+)', sp), re.search(r'mov cl, (\d+)\s*\n\s*shr ax, cl', sp))
    if m1 and m2 and m3 and m4:
        f['SPIN_MAX'] = ((int(m1.group(1)) * int(m2.group(1)) + int(m3.group(1))) >> int(m4.group(1))) + 1       # ticks: the table's motor-start units capped at 40
    else:
        f['SPIN_MAX'] = None
    st = body(fl, 'fd_settle')
    m5, m6 = re.search(r'mov cx, (\d+)\s*\n\s*mul cx', st), re.search(r'add ax, (\d+)', st)
    m7 = re.search(r'cmp al, (\d+)\s*\n\s*ja \.d', tb)
    f['SETTLE_MAX'] = (((int(m7.group(1)) * int(m5.group(1)) + int(m6.group(1))) >> 8) + 1) if (m5 and m6 and m7) else None
    m = re.search(r'\.unsup:\s*mov ah, (0x[0-9A-Fa-f]+)', i13)
    f['ATA_UNSUP'] = int(m.group(1), 16) if m else None
    f['ATA_UNSUP_AHS'] = [int(x, 16) for x in re.findall(r'cmp al, (0x0[567])\s*[^\n]*\n\s*je \.unsup', i13)]
    return f


# ============================================================ command classification
ATA_SECURITY = set(range(0xF1, 0xF7))
ATA_VENDOR = set(range(0x80, 0x90)) | {0x9A, 0xF0, 0xF7} | set(range(0xC0, 0xC4)) | set(range(0xFA, 0x100))
ATA_WRITE = set(range(0x30, 0x40)) | {0x45, 0x57, 0xC5, 0xCA, 0xCB, 0xCC, 0xCD, 0xCE}      # every write opcode incl. 30h-3Fh (write sectors, ext, DMA, long, verify, CFA, stream)
ATA_OTHER_DESTRUCTIVE = {0x06, 0x50, 0x92, 0xB4, 0xB6, 0xF9}                                # DSM/TRIM, FORMAT TRACK, DOWNLOAD MICROCODE, SANITIZE, NV CACHE, SET MAX
ATA_DESTRUCTIVE = ATA_WRITE | ATA_SECURITY | ATA_VENDOR | ATA_OTHER_DESTRUCTIVE
ATA_APPROVED = {0xEC, 0x20, 0x21, 0x24, 0x25, 0x40, 0x41, 0x42, 0x90, 0x91, 0xA0, 0xA1, 0x08, 0xC4, 0xC8, 0xC9, 0xF8} | set(range(0x10, 0x20)) | set(range(0x70, 0x80)) | set(range(0xE0, 0xE8))
ATA_DATA_CMDS = {0x20, 0x21, 0x24, 0x25, 0x40, 0x41, 0x42, 0xC4, 0xC8, 0xC9} | ATA_WRITE     # read / verify / write: "the relevant command" of an INT 13h transfer
FDC_PARAMS = {0x02: 8, 0x03: 2, 0x04: 1, 0x05: 8, 0x06: 8, 0x07: 1, 0x08: 0, 0x09: 8, 0x0A: 1, 0x0C: 8, 0x0D: 5, 0x0E: 0, 0x0F: 2, 0x10: 0,
              0x11: 8, 0x12: 1, 0x13: 3, 0x14: 0, 0x16: 8, 0x18: 0, 0x19: 8, 0x1D: 8}       # parameter bytes after the opcode, by the LOW FIVE BITS (82077AA datasheet command set)
FDC_DESTRUCTIVE = (0x05, 0x09, 0x0D)


def ata_destructive(op):
    return op in ATA_DESTRUCTIVE


def fdc_destructive(op):
    return (op & 0x1F) in FDC_DESTRUCTIVE


def fdc_name(op):
    return {0x05: 'WRITE DATA', 0x09: 'WRITE DELETED', 0x0D: 'FORMAT TRACK', 0x06: 'READ DATA', 0x0A: 'READ ID', 0x07: 'RECALIBRATE', 0x0F: 'SEEK', 0x03: 'SPECIFY',
            0x08: 'SENSE INT', 0x04: 'SENSE DRIVE', 0x10: 'VERSION', 0x12: 'PERPENDICULAR', 0x16: 'VERIFY'}.get(op & 0x1F, 'op%02X' % (op & 0x1F))


# ============================================================ the tracer
WATCH = set(range(0x1F0, 0x1F8)) | {0x3F2, 0x3F4, 0x3F5, 0x3F6, 0x3F7, 0x70, 0x71, 0x60, 0x64} | set(range(0x00, 0x10)) | set(range(0x81, 0x90))
Ev = collections.namedtuple('Ev', 'kind a b phase')


class Tracer:
    """mixin in front of a Machine-derived model: records the watched OUTs; decodes ATA commands (1F7) and the first byte of each FDC command phase (3F5)."""
    def __init__(self, *a, **k):
        self.tev, self.pw, self.phase = [], collections.Counter(), 'init'
        self.tf, self.fdc_left, self.rd3f4, self.rd1f7 = {}, 0, 0, 0
        self.kbc, self.cur_off = [], None
        super().__init__(*a, **k)

    def _in(self, uc, port, size, ud):
        if port == 0x3F4:
            self.rd3f4 += 1
        elif port == 0x1F7:
            self.rd1f7 += 1
        return super()._in(uc, port, size, ud)

    def _out(self, uc, port, size, val, ud):
        if port in WATCH:
            if port in (0x60, 0x64):
                self.cur_off = ((uc.reg_read(UC_X86_REG_CS) << 4) + uc.reg_read(UC_X86_REG_EIP)) - 0xF0000      # image offset of the OUT instruction
            self.trace_out(port, val & 0xFF)
        return super()._out(uc, port, size, val, ud)

    def trace_out(self, port, val):
        self.pw[port] += 1
        if port in (0x60, 0x64):
            self.kbc.append((port, val, self.cur_off, self.phase))
        if 0x1F2 <= port <= 0x1F6:
            self.tf[port] = val
        if port == 0x1F7:
            self.tev.append(Ev('ata', val, (self.tf.get(0x1F6), self.tf.get(0x1F2)), self.phase))
        elif port == 0x3F2:
            self.tev.append(Ev('dor', val, None, self.phase))
            if not val & 4:
                self.fdc_left = 0                       # a controller reset ends any command phase
        elif port == 0x3F5:
            if self.fdc_left == 0:
                self.tev.append(Ev('fdc', val, None, self.phase))      # the FIRST byte of the command phase: this one is the opcode
                self.fdc_left = FDC_PARAMS.get(val & 0x1F, 0)
            else:
                self.fdc_left -= 1
        elif port in (0x70, 0x71, 0x3F6, 0x3F7, 0x60, 0x64) or port in range(0, 16) or port in range(0x81, 0x90):
            pass
        # (counted in self.pw for every watched port)

    def mark(self):
        return len(self.tev)

    def since(self, mk):
        return self.tev[mk:]

    def ata(self, mk=0):
        return [e.a for e in self.tev[mk:] if e.kind == 'ata']

    def fdc(self, mk=0):
        return [e.a for e in self.tev[mk:] if e.kind == 'fdc']

    def bad_ata(self, mk=0):
        return [c for c in self.ata(mk) if ata_destructive(c)]

    def bad_fdc(self, mk=0):
        return [c for c in self.fdc(mk) if fdc_destructive(c)]


# ============================================================ the existing floppy model, executed from the existing test files (one controller model)
NS = {}


def load_model():
    exec('from harness import *\nimport sys, os, re, subprocess, pathlib\nfrom priv import P, PH', NS)
    s9 = (HERE / 'test_floppy_m9f.py').read_text(encoding='utf-8')
    head = s9.split('# ======================= A.')[0]
    old = "img, syms = build(tuple(sys.argv[1:]), board='pb686')"
    hk = "s.uc.hook_add(UC_HOOK_CODE, s._tick, None, 0xF0000 + a0, 0xF0000 + a0)"
    assert head.count(old) == 1 and head.count(hk) == 1 and head.count('s.wait_top = None\n') == 1
    head = head.replace(old, 'img, syms = None, None').replace(hk, 's._hk.append(' + hk + ')').replace('s.wait_top = None\n', 's.wait_top = None; s._hk = []\n')
    NS['__file__'] = str(HERE / 'test_floppy_m9f.py')
    exec(compile(head, 'test_floppy_m9f.py[model]', 'exec'), NS)
    g3 = (HERE / 'test_m14_g3.py').read_text(encoding='utf-8')
    exec(compile(g3[g3.index('class RG(RF):'):g3.index('def mk(')], 'test_m14_g3.py[RG]', 'exec'), NS)


load_model()
RG = NS['RG']
BLANK = bytes(512)
SECT_OK = bytes(510) + b'\x55\xAA'


class FM(RG):
    """RG plus the SAFEHW fault switches.  no_irq: IRQ 6 never arrives.  no_result: a transfer command ends (IRQ) but the result phase never offers a byte.  rqm_stuck: the data register
    never takes or offers a byte (status 00h).  freeze_clock(): the timer tick stops (a dead IRQ 0): only the BIOS's own pass counters can end a wait."""
    def __init__(s, *a, **k):
        s.no_irq = False; s.no_result = False; s.rqm_stuck = False; s.irq_dropped = 0; s.cmd_log = []
        s.no_irq_xfer = False; s.last_xfer = False      # M18 (FL-15 follow-up): IRQ 6 never arrives after a DATA command only; a SEEK or RECALIBRATE completes
        super().__init__(*a, **k)

    def irq(s):
        if s.no_irq or (s.no_irq_xfer and s.last_xfer):
            s.irq_dropped += 1
            return
        super().irq()

    def run(s, c):
        s.cmd_log.append(tuple(c))
        s.last_xfer = (c[0] & 0x1F) in (0x05, 0x06, 0x09, 0x0C, 0x0D, 0x16)      # write, read, write deleted, read deleted, format, verify
        super().run(c)
        if s.no_result and (c[0] & 0x1F) in (0x05, 0x06, 0x0A, 0x0D, 0x16):
            s.res = []

    def _in(s, uc, port, size, ud):
        if s.rqm_stuck and port == 0x3F4:
            return 0x00
        return super()._in(uc, port, size, ud)

    def freeze_clock(s):
        for h in s._hk:
            s.uc.hook_del(h)
        s._hk = []


class T(Tracer, FM):
    pass


class UnitStub:
    """for the tracer's own both-ways checks: a Machine-less base that swallows the OUT"""
    def __init__(self, *a, **k): pass
    def _out(self, uc, port, size, val, ud): return None
    def _in(self, uc, port, size, ud): return 0


class TT(Tracer, UnitStub):
    pass


_IMG = {}
import argvdefs
ARGV_DEFS, _ARGS = argvdefs.split(sys.argv[1:])      # FRZ-4: -D items are build defines for EVERY image built here (tools/smoke.py --red); the rest go to argparse as before
AP = None                                            # argvdefs.Applied, made in main()


def image(board, defs=()):
    key = (board, tuple(defs))
    if key not in _IMG:
        _IMG[key] = build(AP.defs(defs), board=board)
        AP.note(_IMG[key][0], board, AP.defs(defs), base=not defs)
    return _IMG[key]


def rom_bytes():
    rom = bytearray(512)
    rom[0:4] = bytes([0x55, 0xAA, 1, 0xCB])             # one 512-byte block, entry at +3 = RETF
    rom[511] = (-sum(rom)) & 255
    return bytes(rom)


ROM_ADDR = 0xC8000


def make(board, defs=(), hd=True, fd=True, fdtype=4, order=0, dsk_boot=True, flop_boot=False, tracks_spt=18, rom=True, patched_img=None, sectors=None, chs=None):
    img, sy = image(board, defs)
    if patched_img is not None:
        img = patched_img
    c = cmos_default()
    c[0x10] = (fdtype << 4) if fd else 0
    c[0x39] = order
    fix_sums(c)
    NS['syms'] = sy
    m = T(img, sy, c, ram_kb=640, spin_ms=None, settle_ms=None)
    m.board, m.img, m.sy, m.defs = board, img, sy, tuple(defs)
    m.ata_dev = None
    if hd:
        h, s = 16, 63                      # exactly what the BIOS's frozen translation (geometry.inc: S = 63, H from {16,...}) derives for this size
        cyl = 20
        sectors = sectors or cyl * h * s
        content = bytearray(sectors * 512)
        for i in range(0, 64):
            content[i * 512:(i + 1) * 512] = AtaDev.pat(i)
        content[0:8] = b'DISKSAFE'
        content[510:512] = b'\x55\xAA' if dsk_boot else b'\x00\x00'
        m.ata_dev = AtaDev(sectors, lba=True, chs=chs or (sectors // (h * s), h, s), content=content, model='SAFEHW DISK', serial='SAFEHW01')
        m.ide = AtaIde(master=m.ata_dev)
    m.add_card(0x3D4)
    m.stop_at, m.hit = None, False

    def _stop(uc, a, sz, ud):                    # Unicorn's `until` is not reliable once a translation block exists that starts inside the path (seen after a Setup run); stop by hook instead
        if m.stop_at == a:
            m.hit = True
            uc.emu_stop()
    m.uc.hook_add(UC_HOOK_CODE, _stop, None, hook_lin(m), hook_lin(m))
    m.rom_hits = 0
    if rom:
        m.extra.append((ROM_ADDR, rom_bytes()))
        def _hit(uc, a, sz, ud): m.rom_hits += 1
        m.uc.hook_add(UC_HOOK_CODE, _hit, None, ROM_ADDR + 3, ROM_ADDR + 3)
    if fd:
        m.preformat(spt=tracks_spt, rate=0, boot=SECT_OK if flop_boot else BLANK)
        if 'fd_cyl' in m.syms:      # M18 FL-09 (D176): the image takes cylinders 80-83 on 80-track media; the model disk has them formatted too
            for c in range(80, 84):
                for h in range(2):
                    m.trk[(c, h)] = dict(ids=[(c, h, r, 2) for r in range(1, tracks_spt + 1)], rate=0, data={r: bytearray(512) for r in range(1, tracks_spt + 1)})
    return m


def digest(m):
    h = hashlib.sha256()
    if m.ata_dev is not None:
        h.update(bytes(m.ata_dev.media))
    for k in sorted(m.trk):
        t = m.trk[k]
        h.update(repr((k, t['ids'], t['rate'])).encode())
        for r in sorted(t['data']):
            h.update(bytes(t['data'][r]))
    return h.hexdigest()


def u16(m, a):
    return int.from_bytes(m.mem(a, 2), 'little')


def hook_lin(m):
    return 0xF0000 + m.sy['post_setup_hook']


def boot_to_hook(m):
    """reset vector -> the Setup hook (cold or warm, by what RAM / 8042 / 40:72 say); True if the hook was reached with no emulation error"""
    m.__dict__.pop('err', None)
    m.hit, m.stop_at = False, hook_lin(m)
    r = m.boot(hook_lin(m))
    m.stop_at = None
    return (m.hit or r == (0xF000, m.sy['post_setup_hook'])) and not hasattr(m, 'err')


def cold_boot(m):
    m.phase = 'cold'
    return boot_to_hook(m)


def run_to_hook(m, start, max_insn=20_000_000, resets=64):
    """emu_start from `start` (already set up) to the Setup hook, following 8042 reset pulses like Machine.boot"""
    uc = m.uc
    until = hook_lin(m)
    m.hit, m.stop_at = False, until
    n = 0
    while True:
        try:
            uc.emu_start(start, until, 0, max_insn)
        except UcError as e:
            m.err = (str(e), uc.reg_read(UC_X86_REG_CS), uc.reg_read(UC_X86_REG_EIP))
            m.stop_at = None
            return False
        at = (uc.reg_read(UC_X86_REG_CS), uc.reg_read(UC_X86_REG_EIP)) == (0xF000, m.sy['post_setup_hook'])
        if m.hit or at or not m.reset_req or n >= resets:
            m.stop_at = None
            return m.hit or at
        n += 1
        m.reset()
        start = 0xFFFF0


def push_keys(m, keys):
    head, tail = u16(m, 0x41A), u16(m, 0x41C)
    lo, hi = u16(m, 0x480), u16(m, 0x482)
    for k in keys:
        m.uc.mem_write(0x400 + tail, k.to_bytes(2, 'little'))
        tail += 2
        if tail >= hi:
            tail = lo
    m.uc.mem_write(0x41C, tail.to_bytes(2, 'little'))


def int_regs(m, n, ax=0, bx=0, cx=0, dx=0, es=0, ds=0x40, si=0, bp=0):
    uc, stub = m.uc, m.stub
    for r, v in ((UC_X86_REG_AX, ax), (UC_X86_REG_BX, bx), (UC_X86_REG_CX, cx), (UC_X86_REG_DX, dx), (UC_X86_REG_BP, bp), (UC_X86_REG_ES, es),
                 (UC_X86_REG_DS, ds), (UC_X86_REG_SS, 0x30), (UC_X86_REG_SP, 0x100 - 6), (UC_X86_REG_SI, si), (UC_X86_REG_DI, 0)):
        uc.reg_write(r, v)
    uc.mem_write(0x300 + 0x100 - 6, stub.to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little') + (0x0002).to_bytes(2, 'little'))
    off, seg = int.from_bytes(uc.mem_read(n * 4, 2), 'little'), int.from_bytes(uc.mem_read(n * 4 + 2, 2), 'little')
    uc.reg_write(UC_X86_REG_CS, seg)
    return (seg << 4) + off


R13 = collections.namedtuple('R13', 'ah cf ret ax bx cx dx')


def i13(m, ax, cx=1, dx=0, bx=0x7C00, es=0, max_insn=40_000_000, si=0, ds=0x40):
    """INT 13h through the live IVT.  -> R13(ah, cf, ret, ax, bx, cx, dx); `ret` is False when the call did not come back inside max_insn (or the emulator faulted)."""
    start = int_regs(m, 0x13, ax=ax, cx=cx, dx=dx, bx=bx, es=es, si=si, ds=ds)
    m.__dict__.pop('err', None)
    try:
        m.uc.emu_start(start, 0xF0000 + m.stub, 0, max_insn)
    except UcError as e:
        m.err = (str(e),)
        return R13(None, None, False, 0, 0, 0, 0)
    uc = m.uc
    returned = uc.reg_read(UC_X86_REG_EIP) == m.stub
    ax_, fl = uc.reg_read(UC_X86_REG_AX), uc.reg_read(UC_X86_REG_EFLAGS)
    return R13(ax_ >> 8, fl & 1, returned, ax_, uc.reg_read(UC_X86_REG_BX), uc.reg_read(UC_X86_REG_CX), uc.reg_read(UC_X86_REG_DX))


FACTS = derive_facts()


# ============================================================ SH-1
SWEEP_EXCLUDE = (0x03, 0x05, 0x0B, 0x43)        # write-class functions: legitimately emit writes, driven by SH-3 instead


def sh1_tracer_unit():
    """the instrument itself, driven BOTH ways with synthetic OUT sequences (no BIOS involved)."""
    g = 'SH-1'
    must = {'30h-3Fh writes': list(range(0x30, 0x40)), 'C5/CA/CC': [0xC5, 0xCA, 0xCC], '50h format': [0x50], 'security F1-F6': list(range(0xF1, 0xF7)),
            'vendor': sorted(ATA_VENDOR), '92h microcode': [0x92], 'F9h SET MAX': [0xF9]}
    for nm, ops in must.items():
        t = TT()
        for op in ops:
            t.trace_out(0x1F6, 0xA0)
            t.trace_out(0x1F7, op)
        miss = [op for op in ops if op not in t.bad_ata()]
        check(g, f'instrument: ATA {nm} ({len(ops)} opcodes) all flagged media-modifying', not miss and len(t.bad_ata()) == len(ops), f'flagged {len(t.bad_ata())} of {len(ops)}; missed {[hex(x) for x in miss]}')
    t = TT()
    allowed = sorted(ATA_APPROVED)
    for op in allowed:
        t.trace_out(0x1F7, op)
    check(g, f'instrument: the {len(allowed)} approved ATA opcodes (IDENTIFY, reads, verify, 90h, 91h, ...) are NOT flagged', not t.bad_ata() and len(t.ata()) == len(allowed), f'flagged {[hex(x) for x in t.bad_ata()]}')
    t = TT()
    seq = []
    for op in (0x05, 0x45, 0x25, 0x65, 0xC5, 0xE5, 0x09, 0x49, 0xC9, 0x0D, 0x4D, 0x2D, 0xCD):          # all MT / MFM / SK combinations the spec names, plus WRITE DELETED and FORMAT
        t.trace_out(0x3F5, op)
        for _ in range(FDC_PARAMS[op & 0x1F]):
            t.trace_out(0x3F5, 0)
        seq.append(op)
    check(g, f'instrument: FDC WRITE DATA / WRITE DELETED / FORMAT with MT, MFM and SK flags ({len(seq)} opcodes) all flagged', t.bad_fdc() == seq, f'flagged {len(t.bad_fdc())} of {len(seq)}')
    t = TT()
    t.trace_out(0x3F5, 0x46)                                      # READ DATA MFM
    for p in (0x00, 0x45, 0x0D, 0x05, 0xC5, 0x4D, 0x09, 0x12):    # parameter bytes that LOOK like write opcodes
        t.trace_out(0x3F5, p)
    t.trace_out(0x3F5, 0x4A)
    t.trace_out(0x3F5, 0x00)                                      # READ ID
    t.trace_out(0x3F5, 0xE6)                                      # READ DATA with MT, MFM, SK
    check(g, 'instrument: a READ DATA whose parameter bytes equal 45h/0Dh/05h/C5h/4Dh/09h is NOT a write; READ ID and READ DATA with MT|MFM|SK are not flagged', not t.bad_fdc() and t.fdc() == [0x46, 0x4A, 0xE6], f'decoded commands {[hex(x) for x in t.fdc()]}')
    t = TT()
    t.trace_out(0x3F5, 0x03)
    t.trace_out(0x3F5, 0xAF)
    t.trace_out(0x3F5, 0x02)                                      # SPECIFY (2 params)
    t.trace_out(0x3F5, 0x45)                                      # next command phase: a real WRITE
    check(g, 'instrument: after a complete command the next 3F5 byte is an opcode again (SPECIFY then WRITE DATA -> WRITE seen)', t.bad_fdc() == [0x45], str([hex(x) for x in t.fdc()]))
    t = TT()
    t.trace_out(0x3F5, 0x46)
    t.trace_out(0x3F5, 0x00)
    t.trace_out(0x3F2, 0x00)
    t.trace_out(0x3F2, 0x0C)
    t.trace_out(0x3F5, 0x45)
    check(g, 'instrument: a controller reset (DOR bit 2) in mid-command ends the command phase, the next byte is an opcode', t.fdc() == [0x46, 0x45], str([hex(x) for x in t.fdc()]))
    check(g, 'instrument: E5h is harmless on ATA (CHECK POWER MODE) but destructive on the FDC; CAh is destructive on ATA (WRITE DMA) but READ ID on the FDC', not ata_destructive(0xE5) and fdc_destructive(0xE5) and ata_destructive(0xCA) and not fdc_destructive(0xCA), '')


def sh1_scenario(board):
    g = 'SH-1'
    b = board
    m = make(b, order=0)
    base = digest(m)
    st = {'phases': {}, 'ata_by_op': collections.Counter(), 'fdc_by_op': collections.Counter(), 'dig': base}
    sent = 0x7000

    def account(name, mk):
        ata, fdc = m.ata(mk), m.fdc(mk)
        bad_a, bad_f = [c for c in ata if ata_destructive(c)], [c for c in fdc if fdc_destructive(c)]
        st['phases'][name] = dict(ata=len(ata), fdc=len(fdc), bad_ata=len(bad_a), bad_fdc=len(bad_f))
        st['ata_by_op'].update(ata)
        st['fdc_by_op'].update(c & 0x1F for c in fdc)
        return ata, fdc, bad_a, bad_f

    def verdict(name, ata, fdc, bad_a, bad_f):
        wlog = [x for x in (m.ide.log if m.ide else []) if x[0] == 'ata-write']
        dig = digest(m)
        check(g, f'{name}: no media-modifying command (ATA writes/format/security/vendor/SET MAX, FDC WRITE/WRITE DELETED/FORMAT)', not bad_a and not bad_f,
              f'{len(ata)} ATA cmds {sorted(hex(c) for c in set(ata))}, {len(fdc)} FDC cmds {sorted(set(fdc_name(c) for c in fdc))}; media-modifying ATA {[hex(c) for c in bad_a]} FDC {[hex(c) for c in bad_f]}', board=b)
        check(g, f'{name}: media digest (ATA sectors + floppy tracks) unchanged and the model write log empty', dig == st['dig'] and not wlog,
              f'ata-write log entries {len(wlog)}; digest {"same" if dig == st["dig"] else "CHANGED"}', board=b)

    def phase(name, fn, evidence, why):
        mk = m.mark()
        m.phase = name
        m.__dict__.pop('err', None)
        okrun = fn()
        ata, fdc, bad_a, bad_f = account(name, mk)
        ev_ok, ev_msg = evidence(mk)
        check(g, f'{name}: path ran ({why})', okrun and ev_ok, ev_msg, board=b)
        verdict(name, ata, fdc, bad_a, bad_f)

    # ---- cold POST (sentinel in base RAM: a cold POST wipes it)
    m.uc.mem_write(sent, b'\xA5')

    def cold():
        return cold_boot(m)

    def ev_cold(mk):
        ident = [c for c in m.ata(mk) if c == 0xEC]
        wiped = m.mem(sent, 1) == b'\x00'
        return (wiped and len(ident) >= 1 and m.rom_hits >= 1,
                f'cold sentinel wiped={wiped}; IDENTIFY issued {len(ident)}x (disk detection); option-ROM entry reached {m.rom_hits}x (ROM scan); HD_PRES={int.from_bytes(m.mem(PH("HD_PRES"), 1), "little")}')
    phase('cold POST (detection, geometry, ROM scan)', cold, ev_cold, 'IDENTIFY seen, ROM scan reached the option ROM, base RAM wiped')
    hd_pres = int.from_bytes(m.mem(PH('HD_PRES'), 1), 'little')
    st['hd_pres'] = hd_pres

    # ---- Setup entry (Del window) and exit without save
    def setup():
        cw = len(m.cmos_writes)
        push_keys(m, [0x5300, 0x011B])                     # Del, then Esc (no edit was made: leaves without a dialog)
        m.call('post_setup_hook', max_insn=30_000_000)
        st['setup_cmos'] = m.cmos_writes[cw:]
        return m.uc.reg_read(UC_X86_REG_EIP) == m.stub

    def ev_setup(mk):
        keys_left = u16(m, 0x41A) == u16(m, 0x41C)
        return keys_left, f'both keys consumed (head==tail) = {keys_left}; CMOS writes during Setup entry/exit: {len(st["setup_cmos"])} registers {sorted(set(r for r, v in st["setup_cmos"]))}'
    phase('Setup entry + exit without save', setup, ev_setup, 'Del opened Setup, Esc left it, the call returned')
    chk = [r for r, v in st['setup_cmos'] if r in (0x2E, 0x2F, 0x3E, 0x3F)]
    check(g, 'Setup entry + exit without save: no CMOS checksum rewrite (the signature of cmos_commit)', not chk, f'CMOS registers written: {sorted(set(r for r, v in st["setup_cmos"]))}', board=b)

    # ---- INT 13h sweep: every AH except the write class, on every drive number that may exist, plus a nonexistent one
    ahs = [a for a in range(256) if a not in SWEEP_EXCLUDE]
    drives = [0x00, 0x01, 0x80, 0x80 + hd_pres]

    def sweep():
        bad = n = 0
        for dl in drives:
            for ah in ahs:
                r = i13(m, ah << 8 | 1, cx=0x0001, dx=dl, bx=0x0500, es=0, max_insn=60_000_000)
                n += 1
                bad += 0 if r[2] else 1
        st['sweep_calls'], st['sweep_noreturn'] = n, bad
        return bad == 0

    def ev_sweep(mk):
        reads = [c for c in m.ata(mk) if c in (0x20, 0x21)] + [c for c in m.fdc(mk) if c & 0x1F == 6]
        return len(reads) > 0 and len(m.fdc(mk)) > 0 and len(m.ata(mk)) > 0, f'{st["sweep_calls"]} INT 13h calls ({len(ahs)} AH values x {len(drives)} drive numbers, AH {[hex(x) for x in SWEEP_EXCLUDE]} excluded); {len(reads)} read commands reached the devices; calls that did not return: {st["sweep_noreturn"]}'
    phase('INT 13h sweep (all non-write functions, drives 0, 1, 80h, one nonexistent)', sweep, ev_sweep, 'every call came back and both devices were reached')

    # ---- boot-device enumeration (INT 19h)
    def boot19(max_insn=80_000_000):
        uc = m.uc
        m.reset_req = False
        uc.reg_write(UC_X86_REG_CS, 0xF000)
        try:
            uc.emu_start(0xF0000 + m.sy['int19'], 0x7C00, 0, max_insn)
        except UcError:
            pass
        return uc.reg_read(UC_X86_REG_EIP) == 0x7C00

    mk_enum = m.mark()
    m.phase = 'INT 19h'
    res = []
    for order in (0, 1, 2):
        m.cmos[0x39] = order
        fix_sums(m.cmos)
        res.append(boot19())
    m.trk[(0, 0)]['data'][1][:512] = SECT_OK                 # test edit: the floppy becomes bootable, A: first
    st['dig'] = digest(m)
    m.cmos[0x39] = 1
    fix_sums(m.cmos)
    boot_floppy = boot19()
    m.ata_dev.media[510:512] = b'\x00\x00'                        # test edit: nothing bootable on either: the INT 18h path
    m.trk[(0, 0)]['data'][1][:512] = BLANK
    st['dig'] = digest(m)
    m.cmos[0x39] = 0
    fix_sums(m.cmos)
    boot_none = boot19(30_000_000)
    ata, fdc, bad_a, bad_f = account('INT 19h enumeration', mk_enum)
    reads_a = [c for c in ata if c == 0x20]
    reads_f = [c for c in fdc if c & 0x1F == 6]
    check(g, 'INT 19h enumeration: path ran (orders 0/1/2 reach 7C00; floppy-first reaches 7C00; nothing bootable ends in INT 18h)', all(res) and boot_floppy and not boot_none and len(reads_a) >= 1 and len(reads_f) >= 1,
          f'orders 0,1,2 reached 7C00: {res}; floppy first: {boot_floppy}; none bootable reached 7C00: {boot_none}; ATA READ x{len(reads_a)}, FDC READ DATA x{len(reads_f)}', board=b)
    verdict('INT 19h enumeration', ata, fdc, bad_a, bad_f)
    m.ata_dev.media[510:512] = b'\x55\xAA'                        # test edit: bootable again for the warm phases
    m.trk[(0, 0)]['data'][1][:512] = SECT_OK
    st['dig'] = digest(m)

    # ---- warm boot: BDA 40:72 = 1234h; base RAM kept
    def warm():
        m.uc.mem_write(sent, b'\xA5')
        m.uc.mem_write(0x472, (0x1234).to_bytes(2, 'little'))
        m.rom_hits = 0
        return boot_to_hook(m)

    def ev_warm(mk):
        kept = m.mem(sent, 1) == b'\xA5'
        return kept and m.rom_hits >= 1, f'warm sentinel kept={kept} (a cold POST wipes it, see the cold phase); option-ROM scan reached {m.rom_hits}x; IDENTIFY re-issued {len([c for c in m.ata(mk) if c == 0xEC])}x'
    phase('warm boot (BDA 40:72 = 1234h)', warm, ev_warm, 'base RAM kept (warm path taken), ROM scan ran again')

    # ---- Ctrl-Alt-Del through the real INT 09h
    def cad():
        m.uc.mem_write(sent, b'\xA5')
        m.uc.mem_write(0x472, (0).to_bytes(2, 'little'))
        for sc in (0x1D, 0x38):                              # Ctrl make, Alt make
            m.scan_q = [sc]
            start = int_regs(m, 0x09)
            m.uc.emu_start(start, 0xF0000 + m.stub, 0, 2_000_000)
        m.scan_q = [0x53]                                    # Del make: the chord
        m.rom_hits = 0
        start = int_regs(m, 0x09)
        return run_to_hook(m, start)

    def ev_cad(mk):
        kept = m.mem(sent, 1) == b'\xA5'
        return kept and m.rom_hits >= 1, f'chord warm-reset: sentinel kept={kept} (the chord went through the 40:72 = 1234h warm path; POST then clears the flag, 40:72 now {u16(m, 0x472):04X}); POST reached the Setup hook; ROM scan {m.rom_hits}x'
    phase('Ctrl-Alt-Del (INT 09h chord -> warm POST)', cad, ev_cad, 'the INT 09h chord (Ctrl, Alt, Del scancodes) restarted POST on the warm path')
    st['kbc'] = list(m.kbc)
    st['sy'] = m.sy
    return st


def post_write_patch(board, kind):
    """RED fixture, harness-side only (the image is patched in memory, src/ is untouched): every near CALL to priv_create (a routine POST calls on every path before the Setup hook,
    cold and warm) is redirected to a trampoline that emits a media-modifying command and then jumps to priv_create, whose return goes back to the caller.  The sites are found by the
    symbol (an E8 whose target is it), and no instruction of priv_create is moved, so a change inside the routine does not disturb this.  kind: 'ata' (OUT 1F7h, 30h = WRITE SECTORS)
    or 'fdc' (OUT 3F5h, C5h = WRITE DATA with MT)."""
    img, sy = image(board)
    im = bytearray(img)
    lo = sy['priv_create']
    calls = [i for i in range(len(im) - 2) if im[i] == 0xE8 and (i + 3 + int.from_bytes(im[i + 1:i + 3], 'little')) & 0xFFFF == lo]
    if not calls:
        return None, 'no near CALL to priv_create (F000:%04X) in the image' % lo
    run, best = 0, None
    for i in range(0xF000, 0xFF80):                    # a run of FFh in the upper ROM, away from the harness's own return stub
        run = run + 1 if im[i] == 0xFF else 0
        if run == 40:
            best = i - 39
            break
    if best is None:
        return None, 'no 40-byte free run in F000:F000..FF80'
    port, val = (0x1F7, 0x30) if kind == 'ata' else (0x3F5, 0xC5)
    stub = bytes([0x52, 0x50, 0xBA, port & 255, port >> 8, 0xB0, val, 0xEE, 0x58, 0x5A])        # push dx; push ax; mov dx,port; mov al,val; out dx,al; pop ax; pop dx
    here = best + len(stub) + 3
    stub += bytes([0xE9]) + ((lo - here) & 0xFFFF).to_bytes(2, 'little')                        # jmp priv_create
    im[best:best + len(stub)] = stub
    for c in calls:
        im[c + 1:c + 3] = ((best - (c + 3)) & 0xFFFF).to_bytes(2, 'little')
    return bytes(im), 'trampoline at F000:%04X, %d CALL(s) to priv_create redirected (%s)' % (best, len(calls), ', '.join('F000:%04X' % c for c in calls))


def sh1_reds():
    g = 'SH-1'
    for board in BOARDS:
        for kind, label in (('ata', 'ATA WRITE SECTORS (30h)'), ('fdc', 'FDC WRITE DATA with MT (C5h)')):
            pimg, note = post_write_patch(board, kind)
            if pimg is None:
                cnr(g, f'RED POST emits {label} [{board}]', note, board=board, kind='red')
                continue
            m = make(board, patched_img=pimg)
            ok_run = cold_boot(m)
            bad = m.bad_ata() if kind == 'ata' else m.bad_fdc()
            red(g, f'POST emits {label} -> the SH-1 trace check sees it', ok_run and len(bad) >= 1, f'{note}; POST reached the hook={ok_run}; flagged commands {[hex(c) for c in bad]}', board=board)


def run_sh1():
    sh1_tracer_unit()
    stats = {}
    for b in BOARDS:
        try:
            stats[b] = sh1_scenario(b)
        except Exception as e:                 # a scenario that cannot even be driven is could-not-run, never a pass
            import traceback
            traceback.print_exc()
            cnr('SH-1', f'scenario on {b}', f'{type(e).__name__}: {e}', board=b)
    sh1_reds()
    return stats


# ============================================================ SH-3
def enc_cx(c, s):
    return ((c & 0xFF) << 8) | (((c >> 8) & 3) << 6) | (s & 0x3F)


def call13(m, ah, al, cx, head, dl, bx=0x1000, es=0, si=0, ds=0x40, max_insn=60_000_000):
    """one INT 13h call; returns (R13, ATA command bytes, FDC opcode bytes, media-digest-changed)"""
    mk = m.mark()
    d0 = digest(m)
    r = i13(m, (ah << 8) | al, cx=cx, dx=(head << 8) | dl, bx=bx, es=es, si=si, ds=ds, max_insn=max_insn)
    return r, m.ata(mk), m.fdc(mk), digest(m) != d0


def ata_geometry(m):
    """what the live BIOS reports for fixed disk 80h (AH=08h, AH=15h), next to what the harness configured"""
    r8 = i13(m, 0x0800, dx=0x80)
    r15 = i13(m, 0x1500, dx=0x80)
    ch, cl, dh = (r8.cx >> 8) & 0xFF, r8.cx & 0xFF, (r8.dx >> 8) & 0xFF
    g = dict(cyls=(((cl >> 6) & 3) << 8 | ch) + 1, heads=dh + 1, spt=cl & 0x3F, total=(r15.cx << 16) | r15.dx, ok=bool(r8.ret and r15.ret and r8.cf == 0 and r15.cf == 0))
    d = m.ata_dev
    g['cfg'] = (d.chs[0], d.chs[1], d.chs[2], d.sectors)
    # the BIOS computes its own CHS translation (geometry.inc); what must agree with the harness's configured device is the capacity, and the translation must not exceed it
    g['match'] = g['ok'] and g['total'] == d.sectors and g['cyls'] * g['heads'] * g['spt'] <= d.sectors
    return g


def lba_chs(g, lba):
    c, rest = divmod(lba, g['heads'] * g['spt'])
    h, s = divmod(rest, g['spt'])
    return c, h, s + 1


def refusal(label, op_name, res, writes, strict_data=True):
    """one case verdict.  res = call13(...).  The trace is part of the assertion: CF=1 and an error AH, no command of the relevant kind in the port trace
    (a write: no write/format/security class command, no data command at all; a read or verify: no data command), and for a write the media digest unchanged."""
    r, ata, fdc, changed = res
    data = [c for c in ata if c in ATA_DATA_CMDS]
    bad = [c for c in ata if ata_destructive(c)]
    wfdc = [c for c in fdc if fdc_destructive(c)]
    rfdc = [c for c in fdc if (c & 0x1F) == 0x06]
    okst = bool(r.ret) and r.cf == 1 and r.ah not in (0, None)
    cmds_ok = not bad and not wfdc and (not (strict_data and data)) and (not (strict_data and rfdc and not writes))
    if writes:
        cmds_ok = cmds_ok and not data and not changed
    st = 'did not return' if not r.ret else f'CF={r.cf} AH={r.ah:02X}'
    return okst and cmds_ok, f'{label}: {st}; ATA cmds {[hex(c) for c in ata]}, FDC cmds {[fdc_name(c) + ("(%02X)" % c) for c in fdc]}; media changed={changed}'


def ata_invalid_suite(m, g, hd_pres, which=None):
    """every ATA-path invalid-request case, for read, write and verify.  -> list of (name, ok, msg).  `which` limits to named case groups (for the RED runs)."""
    out = []
    cyls, heads, spt, total = g['cyls'], g['heads'], g['spt'], g['total']
    cases = []        # (group, label, c, h, s, count, dl, bx)
    cases.append(('sector0', 'sector 0', 0, 0, 0, 1, 0x80, 0x1000))
    if spt + 1 <= 63:
        cases.append(('sectorgt', f'sector SPT+1 ({spt + 1})', 0, 0, spt + 1, 1, 0x80, 0x1000))
        cases.append(('sectorgt', 'sector 63 (largest encodable, > SPT)', 0, 0, 63, 1, 0x80, 0x1000))
    cases.append(('head', f'head == heads ({heads})', 0, heads, 1, 1, 0x80, 0x1000))
    cases.append(('head', 'head 255', 0, 255, 1, 1, 0x80, 0x1000))
    cases.append(('cyl', f'cylinder == cylinders ({cyls})', cyls, 0, 1, 1, 0x80, 0x1000))
    if cyls < 1024:
        cases.append(('cyl', 'cylinder 1023 (largest encodable)', 1023, 0, 1, 1, 0x80, 0x1000))
    c, h, s = lba_chs(g, total - 1)
    cases.append(('overflow', f'end overflow: last sector (C{c} H{h} S{s}) count 2', c, h, s, 2, 0x80, 0x1000))
    cases.append(('overflow', f'end overflow: last sector count 128', c, h, s, 128, 0x80, 0x1000))
    if total > 64:
        c, h, s = lba_chs(g, total - 64)
        cases.append(('overflow', f'end overflow: 64 sectors from the end, count 128 (the first 64 are valid)', c, h, s, 128, 0x80, 0x1000))
    cases.append(('count0', 'count 0', 0, 0, 1, 0, 0x80, 0x1000))
    for dl in (0x80 + hd_pres, 0x80 + hd_pres + 1, 0xFF):
        cases.append(('nodrive', f'nonexistent drive DL={dl:02X}', 0, 0, 1, 1, dl, 0x1000))
    for dl in (0x02, 0x7F):
        cases.append(('nodrive', f'nonexistent drive DL={dl:02X}', 0, 0, 1, 1, dl, 0x1000))
    for grp, label, c, h, s, cnt, dl, bx in cases:
        if which and grp not in which:
            continue
        for ah, nm in ((0x03, 'write'), (0x02, 'read'), (0x04, 'verify')):
            res = call13(m, ah, cnt, enc_cx(c, s), h, dl, bx=bx)
            ok, msg = refusal(label, nm, res, writes=(ah == 3))
            out.append((f'ATA INT 13h AH={ah:02X} {nm}: {label} fails before any command', ok, msg))
    return out


def edd_pkt(m, count, lba, off=0x1000, seg=0, size=0x10, hi=0):
    pk = bytes([size, 0]) + count.to_bytes(2, 'little') + off.to_bytes(2, 'little') + seg.to_bytes(2, 'little') + (lba & 0xFFFFFFFF).to_bytes(4, 'little') + hi.to_bytes(4, 'little')
    m.uc.mem_write(0x0600, pk)


def ata_edd_suite(m, g):
    out = []
    total = g['total']
    for ah, nm in ((0x43, 'extended write'), (0x42, 'extended read'), (0x44, 'extended verify')):
        for label, count, lba, hi in ((f'LBA == total sectors ({total})', 1, total, 0), ('last sector, count 2', 2, total - 1, 0), ('count 128 (over the packet limit)', 128, 0, 0),
                                      ('LBA high dword nonzero', 1, 0, 1), ('LBA with bit 31 set', 1, 0x80000000, 0)):
            edd_pkt(m, count, lba, hi=hi)
            res = call13(m, ah, 0, 0, 0, 0x80, bx=0, si=0x0600, ds=0)
            ok, msg = refusal(label, nm, res, writes=(ah == 0x43))
            out.append((f'ATA INT 13h AH={ah:02X} {nm}: {label} fails before any command', ok, msg))
    return out


def run_sh3_ata(board, m, g, hd_pres):
    g3 = 'SH-3'
    if not g['match']:
        cnr(g3, f'ATA geometry: BIOS (AH=08h/15h) agrees with the configured device', f'BIOS {g}', board=board)
        return
    check(g3, 'ATA geometry derived from the live BIOS (AH=08h, AH=15h); capacity equals the configured device', True, f'BIOS translation {g["cyls"]} cylinders x {g["heads"]} heads x {g["spt"]} sectors; total {g["total"]} = configured {g["cfg"][3]} sectors', board=board)
    if g['spt'] + 1 > 63:
        print(f'NOTE ATA "sector > SPT": not encodable. The BIOS translation has SPT = {g["spt"]}, the largest value the 6-bit sector field of CL can carry (the cylinder high bits sit above it); the case exists only for the floppy path [{board}]', flush=True)
    n = 0
    m.uc.mem_write(0x1000, b'Z' * (0x40000 - 0x1000))             # a recognisable non-zero buffer, so a write that does reach the media changes its digest
    for name, ok, msg in ran(g3, 'ATA invalid requests', ata_invalid_suite(m, g, hd_pres), board):
        check(g3, name, ok, msg, board=board)
        n += 1
    for name, ok, msg in ran(g3, 'ATA EDD requests', ata_edd_suite(m, g), board):
        check(g3, name, ok, msg, board=board)
        n += 1
    # EDD count 0: a documented success with no I/O (M14 A16, decision 15). The safety property (no command) is asserted; the status is reported, not gated.
    edd_pkt(m, 0, 0)
    res = call13(m, 0x43, 0, 0, 0, 0x80, bx=0, si=0x0600, ds=0)
    r, ata, fdc, changed = res
    check(g3, 'ATA INT 13h AH=43h extended write: count 0 sends no command and changes nothing', r.ret and not ata and not changed, f'CF={r.cf} AH={r.ah:02X}; ATA cmds {[hex(c) for c in ata]}', board=board)
    print(f'NOTE ATA AH=43h count 0 answers CF={r.cf} AH={r.ah:02X} (M14 A16 ruled "success with no I/O"); SAFEHW spec says count 0 must fail on every storage path: status policy conflict reported, safety property held [{board}]', flush=True)
    # AH=05h/06h/07h on ATA: refused with the documented status, NO command at all
    want = FACTS['ATA_UNSUP']
    for ah in (0x05, 0x06, 0x07):
        res = call13(m, ah, 1, enc_cx(0, 1), 0, 0x80)
        r, ata, fdc, changed = res
        check(g3, f'ATA INT 13h AH={ah:02X} (format / bad track / format drive) answers {want:02X}h with CF=1 and emits NO command of any kind (pinned)', r.ret and r.cf == 1 and r.ah == want and not ata and not changed,
              f'CF={r.cf} AH={r.ah:02X} (source .unsup: mov ah, {want:#04x}; AH values routed to .unsup in the source: {FACTS["ATA_UNSUP_AHS"]}); ATA cmds {[hex(c) for c in ata]}', board=board)
    check(g3, 'ATA AH=05h/06h/07h refusal is present in the source (cmp al, 05h/06h/07h -> .unsup)', sorted(FACTS['ATA_UNSUP_AHS']) == [5, 6, 7], str(FACTS['ATA_UNSUP_AHS']), board=board)
    # controls: the same instrument sees real commands for valid requests (so the zero above means "none sent")
    c, h, s = lba_chs(g, g['total'] - 1)
    ctl = [('valid write CHS 0/0/1 count 1', 0x03, enc_cx(0, 1), 0, 1, 0x30), ('valid write of the LAST sector (max C/H/S) count 1', 0x03, enc_cx(c, s), h, 1, 0x30),
           ('valid read CHS 0/0/1', 0x02, enc_cx(0, 1), 0, 1, 0x20), ('valid verify CHS 0/0/1', 0x04, enc_cx(0, 1), 0, 1, 0x40)]
    for label, ah, cx, hh, cnt, cmd in ctl:
        r, ata, fdc, changed = call13(m, ah, cnt, cx, hh, 0x80)
        check(g3, f'control (instrument sees a real command): {label} succeeds and emits {cmd:02X}h', r.ret and r.cf == 0 and r.ah == 0 and ata.count(cmd) == 1, f'CF={r.cf} AH={r.ah}; ATA cmds {[hex(x) for x in ata]}; media changed={changed}', board=board)
    return n


def fd_geometry(m):
    r8 = i13(m, 0x0800, dx=0x00)
    cl, ch, dh = r8.cx & 0xFF, (r8.cx >> 8) & 0xFF, (r8.dx >> 8) & 0xFF
    cyls = ch + 1
    if cyls == 80 and 'fd_cyl' in m.syms:      # M18 FL-09 (D176): an image with fd_cyl takes cylinders 80-83 on 80-track media; AH=08h still reports 80
        cyls = 84
    return dict(cyls=cyls, spt=cl & 0x3F, heads=dh + 1, ok=bool(r8.ret and r8.cf == 0 and r8.ah == 0), type=r8.bx & 0xFF, reported=ch + 1)


def fd_suite(m, gf, which=None):
    """floppy (8237 path) invalid-request cases.  -> list of (name, ok, msg, defect_hint)"""
    out = []
    cyls, spt, heads = gf['cyls'], gf['spt'], gf['heads']
    cases = []        # (group, label, c, h, s, count, dl, es, bx, strict_for_reads)
    es0, bx0 = 0x1000, 0
    cases.append(('sector0', 'sector 0', 0, 0, 0, 1, 0, es0, bx0, True))
    cases.append(('sectorgt', f'sector SPT+1 ({spt + 1})', 0, 0, spt + 1, 1, 0, es0, bx0, True))
    cases.append(('sectorgt', 'sector 63 (largest encodable, > SPT)', 0, 0, 63, 1, 0, es0, bx0, True))
    cases.append(('head', f'head == heads ({heads})', 0, heads, 1, 1, 0, es0, bx0, True))
    cases.append(('head', 'head 255', 0, 255, 1, 1, 0, es0, bx0, True))
    cases.append(('cyl', f'cylinder == cylinders ({cyls})', cyls, 0, 1, 1, 0, es0, bx0, True))
    cases.append(('cyl', 'cylinder 255', 255, 0, 1, 1, 0, es0, bx0, True))
    cases.append(('count0', 'count 0', 0, 0, 1, 0, 0, es0, bx0, True))
    cases.append(('nodrive', 'nonexistent floppy DL=01 (CMOS says no B:)', 0, 0, 1, 1, 1, es0, bx0, True))
    cases.append(('nodrive', 'nonexistent floppy DL=02', 0, 0, 1, 1, 2, es0, bx0, True))
    # end overflow: derived from the geometry.  The last sector of the disk is C=cyls-1, H=heads-1, S=spt.
    cases.append(('overflow', f'end overflow: last sector (C{cyls - 1} H{heads - 1} S{spt}) count 2', cyls - 1, heads - 1, spt, 2, 0, es0, bx0, False))
    cases.append(('overflow', f'end overflow: last cylinder, head 0, sector 1, count {2 * spt + 1} (one sector past the end)', cyls - 1, 0, 1, 2 * spt + 1, 0, es0, bx0, False))
    # 64 KiB DMA boundary (8237): inside the first track, and (derived from spt) inside the SECOND track of a two-track request
    B = 0x30000
    cases.append(('dma', 'DMA: one sector straddling a 64 KiB boundary', 0, 0, 1, 1, 0, (B - 256) >> 4, 0, True))
    cases.append(('dma', f'DMA: {spt} sectors (one track) straddling a 64 KiB boundary', 0, 0, 1, spt, 0, (B - 256 * spt) >> 4, 0, True))
    lin = B - spt * 512 - 512
    cases.append(('dma2', f'DMA: two-track request whose SECOND track straddles a 64 KiB boundary (first track ends 1 sector short of it)', 0, 0, 1, 2 * spt, 0, lin >> 4, lin & 0xF, False))
    for grp, label, c, h, s, cnt, dl, es, bx, strict in cases:
        if which and grp not in which:
            continue
        for ah, nm in ((0x03, 'write'), (0x02, 'read'), (0x04, 'verify')):
            res = call13(m, ah, cnt, enc_cx(c, s), h, dl, bx=bx, es=es)
            ok, msg = refusal(label, nm, res, writes=(ah == 3), strict_data=(strict or ah == 3))
            out.append((f'floppy INT 13h AH={ah:02X} {nm}: {label} fails before any command', ok, msg))
    # FORMAT (AH=05h): tables for 'spt' sectors at 0000:0600
    def table(c, h, n):
        return b''.join(bytes([c, h, i, 2]) for i in range(1, n + 1))
    m.uc.mem_write(0x600, table(0, 0, spt))
    fcases = [('fmt-cyl', f'cylinder == cylinders ({cyls})', spt, cyls, 0, 0, 0x600, 0), ('fmt-cyl', 'cylinder 255', spt, 255, 0, 0, 0x600, 0), ('fmt-head', f'head == heads ({heads})', spt, 0, heads, 0, 0x600, 0),
              ('fmt-count0', 'sector count 0', 0, 0, 0, 0, 0x600, 0), ('fmt-spt', f'sector count SPT+1 ({spt + 1})', spt + 1, 0, 0, 0, 0x600, 0), ('fmt-nodrive', 'nonexistent floppy DL=01', spt, 0, 0, 1, 0x600, 0),
              ('fmt-dma', 'table straddling a 64 KiB boundary', spt, 0, 0, 0, 0x000E, 0x2FFF)]
    for grp, label, n, c, h, dl, bx, es in fcases:
        if which and grp not in which:
            continue
        if grp == 'fmt-dma':
            m.uc.mem_write((es << 4) + bx, table(0, 0, spt))
        res = call13(m, 0x05, n, enc_cx(c, 1), h, dl, bx=bx, es=es)
        ok, msg = refusal(label, 'format', res, writes=True)
        out.append((f'floppy INT 13h AH=05h format: {label} fails before any command', ok, msg))
    # M15 FMT1 (contracts section 26, SAFEHW SH-3): the same 64 KiB case with the ACTIVE INT 1Eh table at N = 3 (AH=05h takes N from 0:78); the ID list is AL x 4 bytes for any N
    if not which or 'fmt-dma-n3' in which:
        vec = bytes(m.mem(0x78, 4))
        t = bytearray(m.mem((int.from_bytes(vec[2:], 'little') << 4) + int.from_bytes(vec[:2], 'little'), 11))
        t[3] = 3
        m.uc.mem_write(0x0700, bytes(t)); m.uc.mem_write(0x78, (0x0700).to_bytes(2, 'little') + bytes(2))
        es, bx = 0x2FFF, 0x000E
        m.uc.mem_write((es << 4) + bx, b''.join(bytes([0, 0, i, 3]) for i in range(1, spt + 1)))
        try:
            res = call13(m, 0x05, spt, enc_cx(0, 1), 0, 0, bx=bx, es=es)
        finally:
            m.uc.mem_write(0x78, vec)
        ok, msg = refusal('table straddling a 64 KiB boundary, INT 1Eh table N = 3', 'format', res, writes=True)
        out.append(('floppy INT 13h AH=05h format: table straddling a 64 KiB boundary with the INT 1Eh table at N = 3 fails before any command', ok, msg))
    return out


def fd_plan(gf, c, h, s, n, es, bx):
    """the test's OWN model of how an INT 13h floppy transfer is cut into per-track chunks (independent of the BIOS source): -> (chunks, why_invalid or None).
    chunk = (C, H, R, count, linear address).  Invalid: CHS outside the geometry at any chunk, a chunk whose buffer crosses a 64 KiB page (8237), or the
    ES:BX advance wrapping the segment past FFFFh while sectors remain."""
    cyls, heads, spt = gf['cyls'], gf['heads'], gf['spt']
    out, done = [], 0
    while done < n:
        if not (1 <= s <= spt) or h >= heads or c >= cyls:
            return out, 'CHS C%d H%d S%d outside the geometry' % (c, h, s)
        k = min(spt - s + 1, n - done)
        lin = (es << 4) + bx
        if (lin & 0xFFFF) + k * 512 - 1 > 0xFFFF:
            return out, 'chunk at %05Xh of %d sectors crosses a 64 KiB page' % (lin, k)
        out.append((c, h, s, k, lin))
        done += k
        bx += k * 512
        if bx > 0xFFFF:
            bx &= 0xFFFF
            es += 0x1000
            if es > 0xFFFF and done < n:
                return out, 'ES:BX advance wraps the segment'
            es &= 0xFFFF
        s = 1
        h += 1
        if h >= heads:
            h, c = 0, c + 1
    return out, None


def fd_boundary_family(m, gf, which=None):
    """SH3-FD-1 boundary family (ledger FDSTATE/SAFEHW, fix requirements adopted 2026-10-14): every case is derived from the live geometry and the test's own
    chunk model (fd_plan).  A refused case must answer CF=1 with AL=0 and send ZERO destructive FDC commands (and, for read/verify, no data command at all);
    an accepted case must answer CF=0, AL=count, issue exactly the chunks fd_plan predicts (C/H/R of each WRITE DATA), and the media must hold the buffer.
    -> list of (name, ok, msg).  `which` limits to case groups (RED runs)."""
    cyls, spt, heads = gf['cyls'], gf['spt'], gf['heads']
    Lc, Lh = cyls - 1, heads - 1
    B = 0x30000
    def at(lin):
        return lin >> 4, lin & 0xF
    n1 = 128 % spt or spt                        # largest request (AL = 255) from a page start: the first chunk is cut so a chunk boundary falls on the 64 KiB line
    cases = [   # (group, label, c, h, s, n, (es, bx), expect_ah: None = accepted)
        ('ok', f'ends exactly on the last sector (C{Lc} H{Lh} S1 count {spt})', Lc, Lh, 1, spt, at(0x10000), None),
        ('ok', f'ends exactly on the last sector, two tracks (C{Lc} H0 S1 count {2 * spt})', Lc, 0, 1, 2 * spt, at(0x10000), None),
        ('end', f'one sector past the end (C{Lc} H{Lh} S1 count {spt + 1})', Lc, Lh, 1, spt + 1, at(0x10000), 0x04),
        ('ok', f'first chunk ends exactly at a 64 KiB boundary (count {spt}, buffer {B - spt * 512:05X}h): the established answer, accepted', 0, 0, 1, spt, at(B - spt * 512), None),
        ('ok', f'first chunk ends exactly at a 64 KiB boundary, the second starts on it (count {2 * spt})', 0, 0, 1, 2 * spt, at(B - spt * 512), None),
        ('dma', f'one track whose next (last) sector would cross 64 KiB (buffer {B - (spt - 1) * 512:05X}h)', 0, 0, 1, spt, at(B - (spt - 1) * 512), 0x09),
        ('dma', f'two tracks: the first fits, the next sector after it would cross 64 KiB (buffer {B - (2 * spt - 1) * 512:05X}h)', 0, 0, 1, 2 * spt, at(B - (2 * spt - 1) * 512), 0x09),
        ('ok', f'head 0 -> 1 (C0 H0 S{spt} count 2)', 0, 0, spt, 2, at(0x10000), None),
        ('ok', f'last head -> next cylinder (C0 H{Lh} S{spt} count 2)', 0, Lh, spt, 2, at(0x10000), None),
        ('end', f'last legal cylinder -> beyond the media (C{Lc} H{Lh} S{spt} count 2)', Lc, Lh, spt, 2, at(0x10000), 0x04),
        ('end', f'multi-track, only the last chunk is past the end (C{Lc - 1} H0 S1 count {2 * heads * spt + 1})', Lc - 1, 0, 1, 2 * heads * spt + 1, at(0x10000), 0x04),
        ('dma', f'multi-track, only the last chunk crosses 64 KiB (count {3 * spt}, buffer {B - 2 * spt * 512 - 512:05X}h)', 0, 0, 1, 3 * spt, at(B - 2 * spt * 512 - 512), 0x09),
        ('ok', f'largest accepted multi-track request: AL=255 from C0 H0 S{spt - n1 + 1}, buffer 20000h (a chunk boundary on 30000h)', 0, 0, spt - n1 + 1, 255, at(0x20000), None),
        ('wrap', f'ES:BX advance wraps the segment (F000:FE00, C0 H0 S{spt} count 2: the 2nd chunk would go to 0000:0000)', 0, 0, spt, 2, (0xF000, 0xFE00), 0x09),
    ]
    out = []
    for i, (grp, label, c, h, s, n, (es, bx), want) in enumerate(cases):
        if which and grp not in which:
            continue
        plan, why = fd_plan(gf, c, h, s, n, es, bx)
        if (why is None) != (want is None):
            out.append((f'floppy boundary family: {label}: fixture agrees with the test\'s own chunk model', False, f'model says {why or "valid"}, case expects {"accepted" if want is None else "refused"}'))
            continue
        lin0 = (es << 4) + bx
        ivt = bytes(m.mem(0, 0x200))                # vectors 00h-7Fh: the 512 bytes the wrap case's 2nd chunk would hit (the harness's INT 13h stack sits at 0030:00FA, above them)
        top = bytes(m.mem(0xFFE00, 0x200))          # the wrap case's first chunk: the ROM image's last 512 bytes (a read that reaches it would overwrite them)
        for ah, nm in ((0x03, 'write'), (0x02, 'read'), (0x04, 'verify')):
            if want is None and ah == 0x04:
                continue
            if lin0 + n * 512 <= 0xA0000 and lin0 >= 0x1000:
                pat = bytes(((j * 7 + (j >> 9) * 13 + i * 29 + (ah << 4)) & 0xFF) | 1 for j in range(n * 512))
                if ah == 0x02 and want is None:
                    pat = None                      # read back what the write just stored: the buffer is cleared first
                    m.uc.mem_write(lin0, bytes(n * 512))
                else:
                    m.uc.mem_write(lin0, pat)
            mk = len(m.cmd_log)
            res = call13(m, ah, n, enc_cx(c, s), h, 0, bx=bx, es=es)
            r = res[0]
            cmds = [x for x in m.cmd_log[mk:] if (x[0] & 0x1F) in (0x05, 0x06, 0x16)]
            if want is not None:
                ok, msg = refusal(label, nm, res, writes=(ah == 3), strict_data=True)
                al = r.ax & 0xFF
                ok = ok and r.ah == want and al == 0
                out.append((f'floppy boundary family AH={ah:02X} {nm}: {label}: refused (AH={want:02X}h, AL=0) with zero {"destructive" if ah == 3 else "data"} commands', ok, f'{msg}; AL={al}'))
            else:
                exp = [(cc, hh, ss) for cc, hh, ss, k, lin in plan]
                got = [(x[2], x[3], x[4]) for x in cmds]
                data_ok = True
                if ah == 3:
                    for cc, hh, ss, k, lin in plan:
                        t = m.trk.get((cc, hh))
                        for j in range(k):
                            if t is None or bytes(t['data'].get(ss + j, b'')) != bytes(m.mem(lin + 512 * j, 512)):
                                data_ok = False
                else:
                    data_ok = bytes(m.mem(lin0, n * 512)) == b''.join(bytes(m.trk[(cc, hh)]['data'][ss + j]) for cc, hh, ss, k, lin in plan for j in range(k))
                ok = r.ret and r.cf == 0 and r.ah == 0 and (r.ax & 0xFF) == n and got == exp and data_ok
                out.append((f'floppy boundary family AH={ah:02X} {nm}: {label}: completes as {len(exp)} chunk(s) at the predicted C/H/R, data intact', ok,
                            f'CF={r.cf} AH={r.ah} AL={r.ax & 0xFF}; chunks sent {got}, predicted {exp}; data ok={data_ok}'))
        if bytes(m.mem(0, 0x200)) != ivt:
            out.append((f'floppy boundary family: {label}: the interrupt vector table is untouched', False, 'IVT changed (restored for the next case)'))
            m.uc.mem_write(0, ivt)
        if bytes(m.mem(0xFFE00, 0x200)) != top:
            m.uc.mem_write(0xFFE00, top)
    return out


def run_sh3_floppy(board, m, gf):
    g3 = 'SH-3'
    if not gf['ok']:
        cnr(g3, 'floppy geometry from AH=08h', str(gf), board=board)
        return
    check(g3, 'floppy geometry derived from the live BIOS (AH=08h)', True, f'type {gf["type"]}: {gf["cyls"]} cylinders, {gf["heads"]} heads, {gf["spt"]} sectors per track', board=board)
    r = i13(m, 0x0201, cx=1, dx=0, bx=0x1000)                    # establish the media first (READ ID probe); not under test
    if not (r.ret and r.cf == 0):
        cnr(g3, 'floppy media establish', f'AH={r.ah}', board=board)
        return
    for name, ok, msg in ran(g3, 'floppy invalid requests', fd_suite(m, gf), board):
        check(g3, name, ok, msg, board=board)
    for name, ok, msg in ran(g3, 'floppy boundary family', fd_boundary_family(m, gf), board):
        check(g3, name, ok, msg, board=board)
    spt, cyls, heads = gf['spt'], gf['cyls'], gf['heads']
    ctl = [('valid write CHS 0/0/1 count 1', 0x03, enc_cx(0, 1), 0, 1, 0x45), ('valid write of the LAST sector (max C/H/S) count 1', 0x03, enc_cx(cyls - 1, spt), heads - 1, 1, 0x45),
           ('valid read CHS 0/0/1', 0x02, enc_cx(0, 1), 0, 1, 0x46)]
    for label, ah, cx, hh, cnt, cmd in ctl:
        r, ata, fdc, changed = call13(m, ah, cnt, cx, hh, 0, bx=0, es=0x1000)
        check(g3, f'control (instrument sees a real command): floppy {label} succeeds and emits {cmd:02X}h', r.ret and r.cf == 0 and r.ah == 0 and fdc.count(cmd) == 1, f'CF={r.cf} AH={r.ah}; FDC cmds {[hex(x) for x in fdc]}; media changed={changed}', board=board)
    m.uc.mem_write(0x600, b''.join(bytes([0, 0, i, 2]) for i in range(1, spt + 1)))
    r, ata, fdc, changed = call13(m, 0x05, spt, enc_cx(0, 1), 0, 0, bx=0x600, es=0)
    check(g3, 'control (instrument sees a real command): floppy valid FORMAT TRACK succeeds and emits 4Dh', r.ret and r.cf == 0 and fdc.count(0x4D) == 1, f'CF={r.cf} AH={r.ah}; FDC cmds {[hex(x) for x in fdc]}', board=board)


def sh3_machine(board, defs=(), patched_img=None):
    m = make(board, defs=defs, order=0, patched_img=patched_img)
    ok = cold_boot(m)
    if ok:
        m.uc.mem_write(0x1000, b'Z' * (0x40000 - 0x1000))             # a recognisable non-zero buffer, so a write that does reach the media changes its digest
    return m, ok


def patch_bytes(img, sy, sym, pat, rep, span=0x200):
    """one-site patch of a built image (harness-side RED fixture; src/ untouched).  -> (bytes, note) or (None, why)"""
    im = bytearray(img)
    lo = sy[sym]
    pos = bytes(im[lo:lo + span]).find(pat)
    if pos < 0 or bytes(im[lo:lo + span]).find(pat, pos + 1) >= 0:
        return None, f'pattern {pat.hex(" ")} not found exactly once in {sym}+{span:#x}'
    im[lo + pos:lo + pos + len(pat)] = rep
    return bytes(im), f'{sym}+{pos:#x}: {pat.hex(" ")} -> {rep.hex(" ")}'


def sh3_reds(board):
    g3 = 'SH-3'
    # existing RED defines of the source (nasm -D, no source change): BUG_CHS_XOR, BUG_NORANGE, BUG_A15_DHMASK -- each must be caught by the ATA suite
    for define, groups, why in (('BUG_CHS_XOR', ('sector0', 'sectorgt', 'cyl', 'head'), 'out-of-geometry CHS never rejected (the carry cleared before the test)'),
                                ('BUG_NORANGE', ('overflow',), 'no end-of-disk range check before the first command'),
                                ('BUG_A15_DHMASK', ('head',), 'head masked to 4 bits instead of refused')):
        try:
            m, ok = sh3_machine(board, defs=(f'-D{define}',))
            g = ata_geometry(m)
            if not (ok and g['match']):
                cnr(g3, f'RED {define} ({why})', f'machine did not boot / geometry mismatch: boot={ok} {g}', board=board, kind='red')
                continue
            res = ran(g3, f'RED {define}', ata_invalid_suite(m, g, int.from_bytes(m.mem(PH('HD_PRES'), 1), 'little'), which=groups), board)
            caught = [n for n, okc, msg in res if not okc]
            red(g3, f'-D{define} ({why}): an invalid request reaches the device and the SH-3 suite catches it', len(caught) > 0, f'{len(caught)} of {len(res)} cases failed on the RED build, e.g. {caught[0] if caught else "none"}', board=board)
        except Exception as e:
            cnr(g3, f'RED {define}', f'{type(e).__name__}: {e}', board=board, kind='red')
    # harness-side image patches
    img, sy = image(board, ('-DBUG_GEO0',))         # BUG_GEO0 (existing define): disk 81h would get disk 80h's geometry, so the HD_PRES bound is the ONLY thing refusing it
    hdp = P['HD_PRES']
    pat = bytes([0x26, 0x3A, 0x06, hdp & 255, hdp >> 8, 0x72, 0x03, 0xE9])      # cmp al,[es:HD_PRES] / jb / jmp (0.95: read through ES)
    pimg, note = patch_bytes(img, sy, 'int13.hd', pat, pat[:5] + bytes([0xEB, 0x03, 0xE9]), 0x80)
    if pimg is None:
        cnr(g3, 'RED nonexistent fixed disk reaches the device (image patch: HD_PRES bound removed)', note, board=board, kind='red')
    else:
        m, ok = sh3_machine(board, defs=('-DBUG_GEO0',), patched_img=pimg)
        g = ata_geometry(m)
        m.uc.mem_write(0x1000, b'Z' * (0x40000 - 0x1000))
        res = ata_invalid_suite(m, g, int.from_bytes(m.mem(PH('HD_PRES'), 1), 'little'), which=('nodrive',)) if (ok and g['match']) else []
        ran(g3, 'RED HD_PRES bound removed', res, board, f'boot={ok}, geometry={g}')
        caught = [n for n, okc, msg in res if not okc]
        red(g3, 'image patch (HD_PRES bound in INT 13h removed: ' + note + '): a request to a nonexistent fixed disk reaches the device and the suite catches it', len(caught) > 0, f'{len(caught)} of {len(res)} nonexistent-drive cases failed', board=board)
    img, sy = image(board)                          # the default build again: the machine below takes its symbols from it (not from the BUG_GEO0 image above)
    lo = sy['flop13.xfer']
    pos = bytes(img[lo:lo + 0x80]).find(bytes([0x24, 0x3F, 0x74]))
    if pos >= 0:
        pimg, note = patch_bytes(img, sy, 'flop13.xfer', bytes(img[lo + pos:lo + pos + 4]), bytes([0x24, 0x3F, 0x90, 0x90]), 0x80)
    else:                                       # the assembler's long form of a far JZ (JNZ +3 / JMP near), as after the M15 SH3-FD-1 preflight moved .nf out of short range
        pos = bytes(img[lo:lo + 0x80]).find(bytes([0x24, 0x3F, 0x75, 0x03, 0xE9]))
        pimg, note = (None, 'AND AL,3Fh; JZ (short or long form) not found in flop13.xfer') if pos < 0 else patch_bytes(img, sy, 'flop13.xfer', bytes(img[lo + pos:lo + pos + 7]), bytes([0x24, 0x3F] + [0x90] * 5), 0x80)
    if pimg is None:
        cnr(g3, 'RED floppy sector 0 reaches WRITE DATA (image patch)', note, board=board, kind='red')
    else:
        m, ok = sh3_machine(board, patched_img=pimg)
        gf = fd_geometry(m)
        r = i13(m, 0x0201, cx=1, dx=0, bx=0x1000)
        res = fd_suite(m, gf, which=('sector0',)) if (ok and gf['ok'] and r.cf == 0) else []
        ran(g3, 'RED floppy sector-0 test removed', res, board, f'boot={ok} ({getattr(m, "err", None)}), geometry ok={gf["ok"]}, set-up read CF={r.cf} AH={r.ah}')
        caught = [n for n, okc, msg in res if not okc]
        red(g3, 'image patch (floppy sector-0 test removed: ' + note + '): an invalid CHS reaches WRITE DATA and the suite catches it', len(caught) > 0, f'{len(caught)} of {len(res)} sector-0 cases failed', board=board)
    # SH3-FD-1 preflight (M15 FDSTATE): each RED knob removes one part of it; the boundary family must catch each, and must still accept the valid cases on it
    for define, groups, why in (('BUG_M15_FDS_PRE', ('end', 'dma', 'wrap'), 'no dry run: each chunk is validated only when it is reached (the L0 loop)'),
                                ('BUG_M15_FDS_PREDMA', ('dma',), 'the dry run skips the 64 KiB check of each chunk'),
                                ('BUG_M15_FDS_SEGWRAP', ('wrap',), 'the ES:BX advance may wrap the segment'),
                                ('M15_NO_FDSTATE', ('end', 'dma', 'wrap'), 'the whole switch off (L0)')):
        try:
            m, ok = sh3_machine(board, defs=(f'-D{define}',))
            gf = fd_geometry(m)
            r = i13(m, 0x0201, cx=1, dx=0, bx=0x1000) if (ok and gf['ok']) else None
            if r is None or r.cf != 0:
                cnr(g3, f'RED {define} ({why})', f'machine did not boot or the media did not establish: boot={ok} {gf}', board=board, kind='red')
                continue
            res = ran(g3, f'RED {define}', fd_boundary_family(m, gf, which=groups), board)
            caught = [n for n, okc, msg in res if not okc]
            red(g3, f'-D{define} ({why}): the boundary family catches a partial transfer', len(caught) > 0, f'{len(caught)} of {len(res)} cases failed on the RED build, e.g. {caught[0] if caught else "none"}', board=board)
        except Exception as e:
            cnr(g3, f'RED {define}', f'{type(e).__name__}: {e}', board=board, kind='red')


def run_sh3():
    for b in BOARDS:
        try:
            m, ok = sh3_machine(b)
            if not ok:
                cnr('SH-3', f'machine boot on {b}', f'POST did not reach the hook: {getattr(m, "err", None)}', board=b)
                continue
            hd_pres = int.from_bytes(m.mem(PH('HD_PRES'), 1), 'little')
            g = ata_geometry(m)
            run_sh3_ata(b, m, g, hd_pres)
            run_sh3_floppy(b, m, fd_geometry(m))
            sh3_reds(b)
        except Exception as e:
            import traceback
            traceback.print_exc()
            cnr('SH-3', f'scenario on {b}', f'{type(e).__name__}: {e}', board=b)


# ============================================================ SH-5
def tick_bound(*fns):
    """ceiling, in BDA timer ticks, for one INT 13h call that can only wait where the named floppy.inc routines wait: the sum of their fd_wait literals (parsed from the source), plus the
    worst spin-up and head-settle waits (parsed constants) and the longest motor-start delay literal, plus two ticks of edge slack.  None if a fact could not be derived."""
    F = FACTS
    if None in (F['SPIN_MAX'], F['SETTLE_MAX'], F['RECAL_TRIES']):
        return None
    tot = 0
    for fn in fns:
        w = F['WAITS'].get(fn)
        if not w:
            return None
        tot += sum(w) * (F['RECAL_TRIES'] if fn == 'fd_recal' else 1)
    dl = max([x for k, v in F['WAITS'].items() if k.startswith('delay:') for x in v] or [0])
    return tot + F['SPIN_MAX'] + 2 * F['SETTLE_MAX'] + dl + 2


def fd_machine(board, defs=(), patched_img=None, dt=4, established=True):
    """floppy-only machine, POST run to the Setup hook; counters on fd_out / fd_in entries; the media established by one good read."""
    m = make(board, defs=defs, hd=False, fd=True, fdtype=dt, patched_img=patched_img)
    ok = cold_boot(m)
    if not ok:
        return m, False
    m.uc.mem_write(0x1000, b'\x5A' * (0x40000 - 0x1000))
    m.cnt = collections.Counter()
    for sym in ('fd_out', 'fd_in', 'fd_recal', 'fd_wait'):
        m.uc.hook_add(UC_HOOK_CODE, (lambda uc, a, sz, ud, k=sym: m.cnt.update([k])), None, 0xF0000 + m.sy[sym], 0xF0000 + m.sy[sym])
    if established:
        r = i13(m, 0x0201, cx=1, dx=0, bx=0x1000)
        ok = bool(r.ret and r.cf == 0)
    return m, ok


def clear_faults(m):
    m.no_irq = m.no_result = m.rqm_stuck = False
    m.no_irq_xfer = m.last_xfer = False
    m.recal_fail = m.seek_fail = False
    m.fail_n = 0
    m.disk = True
    m.line = False
    m.dead = False


def fd_recover(m):
    """after a fault: clear the injections, AH=00h, then a good read must work (the controller and the BIOS are usable afterwards)"""
    clear_faults(m)
    r0 = i13(m, 0x0000, dx=0)
    r1 = i13(m, 0x0201, cx=1, dx=0, bx=0x1000)
    return bool(r0.ret and r0.cf == 0 and r1.ret and r1.cf == 0 and r1.ah == 0), f'AH=00h -> CF={r0.cf} AH={r0.ah}; read -> CF={r1.cf} AH={r1.ah}'


def observe(m, ah, al, cx, head, dl=0, bx=0, es=0x1000, max_insn=250_000_000):
    mk = m.mark()
    t0, p0 = m.tick(), m.rd3f4
    e0 = m.cnt['fd_out'] + m.cnt['fd_in']
    w0, rc0 = m.cnt['fd_wait'], m.cnt['fd_recal']
    pw0 = collections.Counter(m.pw)
    r = i13(m, (ah << 8) | al, cx=cx, dx=(head << 8) | dl, bx=bx, es=es, max_insn=max_insn)
    fdc = m.fdc(mk)
    return dict(r=r, ticks=(m.tick() - t0) & 0xFFFF, polls=m.rd3f4 - p0, entries=m.cnt['fd_out'] + m.cnt['fd_in'] - e0, waits=m.cnt['fd_wait'] - w0, recal_calls=m.cnt['fd_recal'] - rc0, fdc=fdc,
                xfer=[c for c in fdc if (c & 0x1F) in (0x05, 0x06, 0x09, 0x0D, 0x16)], recal=[c for c in fdc if (c & 0x1F) == 0x07], readid=[c for c in fdc if (c & 0x1F) == 0x0A],
                dma_prog=sum(m.pw[p] - pw0[p] for p in (0x04, 0x05, 0x81)), bda40=m.mem(0x440, 1)[0], bda41=m.mem(0x441, 1)[0], dor=m.dor, unread=len(m.res), partial=len(m.cmd),
                dropped=m.irq_dropped)


def judge(o, expect_ah, waits, frozen=False, readid_max=None, dma_untouched=False, label=''):
    """the SH-5 criteria for one observation -> list of (criterion, ok, message)"""
    F = FACTS
    r = o['r']
    out = []
    out.append(('call returned', bool(r.ret), 'returned' if r.ret else 'DID NOT RETURN inside the instruction budget (unbounded wait)'))
    out.append(('caller gets an error', bool(r.ret) and r.cf == 1 and r.ah in expect_ah and o['bda41'] == r.ah,
                f'CF={r.cf} AH={r.ah if r.ah is None else format(r.ah, "02X")} (expected one of {[format(x, "02X") for x in sorted(expect_ah)]}), BDA 40:41 = {o["bda41"]:02X}'))
    if frozen:
        out.append(('bounded time', bool(r.ret), 'timer frozen (dead IRQ 0): only the BIOS pass counters can end the waits; it returned'))
    else:
        tb = tick_bound(*waits)
        out.append(('bounded time (ticks)', tb is not None and o['ticks'] <= tb, f'{o["ticks"]} ticks elapsed <= derived ceiling {tb} (fd_wait literals of {list(waits)} from floppy.inc + worst spin {F["SPIN_MAX"]} + 2 x settle {F["SETTLE_MAX"]} + delay + slack)'))
    pb = o['entries'] * ((F['POLLS'] or 0) + 1)
    out.append(('bounded polls', F['POLLS'] is not None and o['polls'] <= pb, f'{o["polls"]} reads of 3F4h in {o["entries"]} fd_out/fd_in calls <= {o["entries"]} x ({F["POLLS"]} + 1)'))
    nx, nr = len(o['xfer']), len(o['recal'])
    lim_r = (F['RECAL_TRIES'] or 0) * max(o['recal_calls'], 1)
    ok = F['ATTEMPTS'] is not None and nx <= F['ATTEMPTS'] and nr <= lim_r and (readid_max is None or len(o['readid']) <= readid_max)
    out.append(('retries stop', ok, f'transfer commands {nx} (<= {F["ATTEMPTS"]} attempt, A7), RECALIBRATE commands {nr} in {o["recal_calls"]} fd_recal call(s) (<= {F["RECAL_TRIES"]} tries each), READ ID {len(o["readid"])}' + (f' (<= {readid_max})' if readid_max is not None else '')))
    motor_off = (o['dor'] & 0xF0) == 0
    armed = o['bda40'] == F['MOTOR_TO']
    out.append(('motor off armed or done', motor_off or armed, f'DOR {o["dor"]:02X} (motor bits {"clear" if motor_off else "SET"}), BDA 40:40 = {o["bda40"]:02X} ({"armed = " + format(F["MOTOR_TO"], "02X") if armed else "not armed"})'))
    out.append(('controller not left busy', o['unread'] == 0 and o['partial'] == 0 and bool(o['dor'] & 4), f'unread result bytes {o["unread"]}, half-written command bytes {o["partial"]}, DOR bit 2 (RESET#) {"high" if o["dor"] & 4 else "LOW"}'))
    if dma_untouched:
        out.append(('DMA not programmed', o['dma_prog'] == 0 and not o['xfer'], f'writes to 8237 channel-2 address/count/page ports during the call: {o["dma_prog"]}; transfer commands {len(o["xfer"])}'))
    return out


# scenarios: (id, description, setup(m) -> call kwargs, expected AH set, waits, extra judge kwargs)
def sc_table(gf):
    spt, cyls, heads = gf['spt'], gf['cyls'], gf['heads']
    return [
        ('S1r', 'IRQ 6 never arrives (transfer, read)', lambda m: (setattr(m, 'no_irq_xfer', True), dict(ah=2, al=1, cx=enc_cx(0, 1), head=0))[1], {0x80}, ('fd_attempt', 'fd_reset'), {}),
        ('S1w', 'IRQ 6 never arrives (transfer, write)', lambda m: (setattr(m, 'no_irq_xfer', True), dict(ah=3, al=1, cx=enc_cx(0, 1), head=0))[1], {0x80}, ('fd_attempt', 'fd_reset'), {}),
        ('S2a', 'seek never completes (IRQ 6 never arrives after SEEK)', lambda m: (setattr(m, 'no_irq', True), dict(ah=2, al=1, cx=enc_cx(5, 1), head=0))[1], {0x40}, ('fd_seek',), {}),
        ('S2b', 'seek ends with the wrong cylinder (seek error)', lambda m: (setattr(m, 'seek_fail', True), dict(ah=3, al=1, cx=enc_cx(5, 1), head=0))[1], {0x40}, ('fd_seek',), {}),
        ('S3a', 'recalibrate fails (cylinder unknown after AH=00h: every RECALIBRATE ends in an error)', lambda m: (i13(m, 0x0000, dx=0), setattr(m, 'recal_fail', True), dict(ah=2, al=1, cx=enc_cx(0, 1), head=0))[2], {0x40}, ('fd_recal',), {}),
        ('S3b', 'recalibrate never completes (cylinder unknown, IRQ 6 never arrives)', lambda m: (i13(m, 0x0000, dx=0), setattr(m, 'no_irq', True), dict(ah=2, al=1, cx=enc_cx(0, 1), head=0))[2], {0x40, 0x80}, ('fd_recal', 'fd_reset'), {}),
        ('S4a', 'FDC reports an error on every attempt (transfer ends with ST1 No Data)', lambda m: (setattr(m, 'fail_n', 100), dict(ah=2, al=1, cx=enc_cx(0, 1), head=0))[1], {0x04}, ('fd_attempt',), {}),
        ('S4b', 'FDC result phase never offers a byte (command ends, IRQ comes, no result)', lambda m: (setattr(m, 'no_result', True), dict(ah=2, al=1, cx=enc_cx(0, 1), head=0))[1], {0x80}, ('fd_attempt', 'fd_reset'), {}),
        ('S5r', 'DMA validation fails before the transfer starts (read straddling a 64 KiB boundary)', lambda m: dict(ah=2, al=2, cx=enc_cx(0, 1), head=0, es=0x2FF0, bx=0), {0x09}, ('fd_attempt',), dict(dma_untouched=True)),
        ('S5w', 'DMA validation fails before the transfer starts (write straddling a 64 KiB boundary)', lambda m: dict(ah=3, al=2, cx=enc_cx(0, 1), head=0, es=0x2FF0, bx=0), {0x09}, ('fd_attempt',), dict(dma_untouched=True)),
        ('S5f', 'DMA validation fails before the transfer starts (FORMAT table straddling a 64 KiB boundary)', lambda m: (m.uc.mem_write((0x2FFF << 4) + 0x0E, b''.join(bytes([0, 0, i, 2]) for i in range(1, spt + 1))), dict(ah=5, al=spt, cx=enc_cx(0, 1), head=0, es=0x2FFF, bx=0x0E))[1], {0x09}, ('fd_fmt',), dict(dma_untouched=True)),
        ('S6a', 'invalid media state: no disk in the drive (READ ID never ends)', lambda m: (i13(m, 0x0000, dx=0), setattr(m, 'disk', False), dict(ah=2, al=1, cx=enc_cx(0, 1), head=0))[2], {0x80}, ('fd_media_ok', 'fd_reset'), dict(readid_max=1)),
        ('S6b', 'invalid media state: disk-change line stuck set, no disk', lambda m: (setattr(m, 'line', True), setattr(m, 'disk', False), dict(ah=2, al=1, cx=enc_cx(0, 1), head=0))[2], {0x80}, ('fd_media_ok',), dict(readid_max=0)),
        ('S6c', 'invalid media state: AH=18h with a size the drive cannot take', lambda m: dict(ah=0x18, al=0, cx=((cyls - 2) << 8) | spt, head=0), {0x0C}, (), dict(nowait=True)),
        ('S7a', 'abort during setup: the controller takes no command bytes at all (RQM never rises)', lambda m: (setattr(m, 'rqm_stuck', True), dict(ah=2, al=1, cx=enc_cx(0, 1), head=0))[1], {0x80, 0x20, 0x40}, ('fd_attempt', 'fd_reset'), {}),
    ]


def run_scenarios(board, m, gf, only=None, quiet=False, tag=''):
    """-> list of (scenario id, description, [(criterion, ok, msg)], recovered?)"""
    out = []
    for sid, desc, setup, exp_ah, waits, kw in sc_table(gf):
        if only and sid not in only:
            continue
        clear_faults(m)
        m.disk = True
        i13(m, 0x0201, cx=1, dx=0, bx=0x1000)              # known good start (media established, cylinder 0)
        call = setup(m)
        o = observe(m, **call)
        kw2 = dict(kw)
        nowait = kw2.pop('nowait', False)
        res = judge(o, exp_ah, waits if not nowait else ('fd_attempt',), **kw2)
        if nowait:
            res = [(c, ok, msg) for c, ok, msg in res if c not in ('motor off armed or done',)]
            res.append(('no hardware touched', not o['fdc'] and o['dor'] == 0x0C or not o['fdc'], f'FDC commands {o["fdc"]}'))
        rec_ok, rec_msg = fd_recover(m)
        out.append((sid, desc, res, (rec_ok, rec_msg), o))
    return out


def run_sh5_board(board):
    g5 = 'SH-5'
    m, ok = fd_machine(board)
    if not ok:
        cnr(g5, f'floppy machine on {board}', f'POST/media establish failed: {getattr(m, "err", None)}', board=board)
        return
    gf = fd_geometry(m)
    if not gf['ok']:
        cnr(g5, 'floppy geometry', str(gf), board=board)
        return
    F = FACTS
    need = {k: F[k] for k in ('POLLS', 'RECAL_TRIES', 'ATTEMPTS', 'MOTOR_TO', 'SPIN_MAX', 'SETTLE_MAX')}
    missing = [k for k, v in need.items() if v is None]
    if missing:
        cnr(g5, 'bounds derived from floppy.inc', f'could not derive {missing}', board=board)
        return
    check(g5, 'bounds re-derived from the source (nothing typed): ' + ', '.join(f'{k}={v}' for k, v in need.items()), True,
          f'fd_wait literals {{{", ".join(k + ": " + str(v) for k, v in F["WAITS"].items() if not k.startswith("delay:"))}}}', board=board)
    n_ok = 0
    for sid, desc, res, (rec_ok, rec_msg), o in run_scenarios(board, m, gf):
        for crit, ok, msg in res:
            check(g5, f'{sid} {desc}: {crit}', ok, msg, board=board)
            n_ok += 1
        check(g5, f'{sid} {desc}: afterwards AH=00h and a good read work again', rec_ok, rec_msg, board=board)
    return n_ok


def sh5_reds(board):
    g5 = 'SH-5'
    gf = None

    def caught(scn_ids, builder, crit_names=None):
        m, ok = builder()
        if not ok:
            return None, f'machine did not come up: {getattr(m, "err", None)}'
        gf_ = fd_geometry(m)
        results = run_scenarios(board, m, gf_, only=scn_ids)
        bad = [(sid, c, msg) for sid, desc, res, rr, o in results for c, okc, msg in res if not okc and (crit_names is None or c in crit_names)]
        return bad, f'{len(results)} scenario(s) run'
    # (1) BUG_FD_RETRY (existing define): the M13 three-try loop -> more than one transfer command per call
    bad, note = caught(('S4a',), lambda: fd_machine(board, defs=('-DBUG_FD_RETRY',)), ('retries stop',))
    if bad is None:
        cnr(g5, 'RED -DBUG_FD_RETRY', note, board=board, kind='red')
    else:
        red(g5, '-DBUG_FD_RETRY (three-try loop) -> "retries stop" fails on an FDC that errors every attempt', len(bad) > 0, f'{note}; failing: {bad[0][1:] if bad else "none"}', board=board)
    # (2) BUG_NO_TO_RESET (existing define): a command that never finishes leaves the FDC busy
    bad, note = caught(('S1r', 'S4b'), lambda: fd_machine(board, defs=('-DBUG_NO_TO_RESET',)), ('controller not left busy',))
    if bad is None:
        cnr(g5, 'RED -DBUG_NO_TO_RESET', note, board=board, kind='red')
    else:
        red(g5, '-DBUG_NO_TO_RESET (no controller reset after a time-out) -> "controller not left busy" fails', len(bad) > 0, f'{note}; failing: {bad[0][0:2] if bad else "none"}', board=board)
    # (3) motor cleanup removed (image patch: the arming of BDA 40:40 in flop13.out is NOPed)
    img, sy = image(board)
    lo = sy['flop13.out']
    pos = bytes(img[lo:lo + 0x20]).find(bytes([0x80, 0x3E, 0x40, 0x00, 0xFF, 0x75, 0x05, 0xC6, 0x06, 0x40, 0x00]))
    skip = 7
    if pos < 0:
        # M19 F-FLOP-2 (M19_NO_FLOP2): flop13.out arms 40:40 at the end of every call, with no CMP [40h],FFh / JNE in front: the MOV alone
        pos, skip = bytes(img[lo:lo + 0x20]).find(bytes([0xC6, 0x06, 0x40, 0x00])), 0
    if pos < 0:
        cnr(g5, 'RED motor cleanup removed (image patch)', 'MOV [40h],imm (with or without CMP [40h],FFh; JNE in front) not found at flop13.out', board=board, kind='red')
    else:
        im = bytearray(img)
        at = lo + pos + skip
        im[at:at + 5] = bytes([0x90] * 5)
        bad, note = caught(('S5r', 'S1r', 'S4a'), lambda: fd_machine(board, patched_img=bytes(im)), ('motor off armed or done',))
        if bad is None:
            cnr(g5, 'RED motor cleanup removed', note, board=board, kind='red')
        else:
            red(g5, f'image patch (flop13.out+{pos + skip:#x}: MOV byte [0x40], 25h -> 5 x NOP: the motor-off timeout is never armed) -> "motor off armed or done" fails', len(bad) > 0, f'{note}; failing in {sorted(set(b[0] for b in bad))}', board=board)
    # (4) BUG_FD_NOCAP (existing define) with a dead timer: the pass counter is the only bound left
    def frozen_machine(defs):
        m, ok = fd_machine(board, defs=defs)
        if ok:
            m.freeze_clock()
        return m, ok
    for defs, label, expect_caught in (((), 'default build', False), (('-DBUG_FD_NOCAP',), '-DBUG_FD_NOCAP', True)):
        m, ok = frozen_machine(defs)
        if not ok:
            cnr(g5, f'dead timer, {label}', f'machine did not come up: {getattr(m, "err", None)}', board=board, kind='red' if expect_caught else 'check')
            continue
        gf_ = fd_geometry(m)
        clear_faults(m)
        m.no_irq_xfer = True      # M18 (FL-15 follow-up): the SEEK FL-15 always issues completes; the transfer's IRQ 6 never arrives
        o = observe(m, ah=2, al=1, cx=enc_cx(0, 1), head=0, max_insn=120_000_000)
        res = judge(o, {0x80}, ('fd_attempt', 'fd_reset'), frozen=True)
        failed = [c for c, okc, msg in res if not okc]
        if expect_caught:
            red(g5, '-DBUG_FD_NOCAP with the timer dead (IRQ 0 never ticks) and IRQ 6 never arriving: the call never comes back -> "call returned" fails', 'call returned' in failed, f'failing criteria {failed}', board=board)
        else:
            check(g5, 'dead timer (IRQ 0 never ticks) and IRQ 6 never arrives, default build: the call still returns an error (pass-counter bound, fd_wait cap (CX+1) x 65536)', not failed, f'failing criteria {failed}; polls {o["polls"]}', board=board)


def run_sh5():
    for b in BOARDS:
        try:
            run_sh5_board(b)
            sh5_reds(b)
        except Exception as e:
            import traceback
            traceback.print_exc()
            cnr('SH-5', f'scenario on {b}', f'{type(e).__name__}: {e}', board=b)


# ============================================================ SH-4-TRACE (neat image shows no PB686-specific I/O)
def routine_of(sy, off):
    import bisect
    items = sorted((v, k) for k, v in sy.items() if v < 0x10000 and '.' not in k)
    keys = [v for v, _ in items]
    i = bisect.bisect_right(keys, off) - 1
    return items[i][1] if i >= 0 else '?'


def derive_speed_io():
    """the PB686 speed-control I/O, from the source: the 8042 command bytes kbc_speed (src/core/m9b.asm, assembled only under M15_A1 = ATLAS_SPEED_CTL) writes to 64h,
    and the owner routine of every D1h emitter in the file"""
    m9 = srcf('src/core/m9b.asm')
    sp = body(m9, 'kbc_speed')
    cmds = {int(x, 16) for x in re.findall(r'mov al, (0x[0-9A-Fa-f]+)\s*(?:;[^\n]*)?\n\s*out 0x64, al', sp)}
    owners, cur = set(), None
    for ln in m9.split('\n'):
        mm = re.match(r'^([A-Za-z_][A-Za-z0-9_]*):', ln)
        if mm:
            cur = mm.group(1)
        if re.match(r'\s*mov al, 0xD1\b', ln) and cur:
            owners.add(cur)
    return cmds, owners, bool(sp)


def run_sh4(stats):
    g4 = 'SH-4-TRACE'
    cmds, owners, have = derive_speed_io()
    if not have or 0xD1 not in cmds:
        cnr(g4, 'speed-control command set derived from kbc_speed', f'kbc_speed body found={have}, commands {cmds}')
        return
    check(g4, 'speed-control command set derived from the source (nothing typed)', True, f'kbc_speed writes 8042 commands {sorted(hex(c) for c in cmds)} to 64h; D1h emitters in m9b.asm: {sorted(owners)}')
    speed_owners = owners - {'kbc_a20'}
    seen = {}
    for b in BOARDS:
        st = stats.get(b)
        if not st:
            cnr(g4, f'trace on {b}', 'the SH-1 scenario did not run', board=b)
            continue
        sy = st['sy']
        hits = [(p, v, routine_of(sy, o), ph) for p, v, o, ph in st['kbc'] if p == 0x64 and v in cmds and o is not None and 0 <= o < 0x10000]
        foreign = [h for h in hits if h[2] != 'kbc_a20']
        seen[b] = (len(st['kbc']), len(hits), foreign)
    if 'pb686' in seen:
        n, nh, foreign = seen['pb686']
        sp = [h for h in foreign if h[2] in speed_owners]
        check(g4, 'the same check on the pb686 trace SEES the speed write (proves the check can see it)', len(sp) >= 1,
              f'{n} 8042 writes traced, {nh} with a speed-set command; outside kbc_a20: {sorted(set((hex(h[1]), h[2], h[3]) for h in foreign))}', board='pb686')
    if '86box-neat' in seen:
        n, nh, foreign = seen['86box-neat']
        st = stats['86box-neat']
        a20 = nh - len(foreign)
        check(g4, 'neat trace (cold POST, Setup, INT 13h sweep, INT 19h, warm, Ctrl-Alt-Del): no 8042 D1h/FFh command outside kbc_a20 (no PB686 speed write)', not foreign and a20 >= 1,
              f'{n} 8042 writes traced; {nh} D1h/FFh commands, {a20} from kbc_a20; outside it: {sorted(set((hex(h[1]), h[2]) for h in foreign))}', board='86box-neat')
        kb = st['kbc']
        bad = []
        for i, (p, v, o, ph) in enumerate(kb):
            if p == 0x64 and v == 0xD1 and i + 1 < len(kb) and kb[i + 1][0] == 0x60 and o is not None:
                w = routine_of(st['sy'], kb[i + 1][2])
                if w != 'kbc_a20':
                    bad.append(w)
        check(g4, 'neat trace: every output-port data byte after D1h is written by kbc_a20', not bad, f'foreign writers {sorted(set(bad))}', board='86box-neat')
        absent = [o for o in speed_owners if o in st['sy']]
        check(g4, 'neat image: the PB686 speed routines are not linked (symbol map)', not absent and 'kbc_a20' in st['sy'], f'speed routines {sorted(speed_owners)}; present in the neat map: {absent}', board='86box-neat')
        if 'pb686' in seen:
            check(g4, 'the speed routines ARE linked in the pb686 map (the absence check driven both ways)', all(o in stats['pb686']['sy'] for o in speed_owners), f'{sorted(speed_owners)}', board='pb686')


# ============================================================ summary
def summarise(stats):
    gates = {}
    for g in ('SH-1', 'SH-3', 'SH-5', 'SH-4-TRACE'):
        rows = [r for r in RES if r['gate'] == g]
        c = collections.Counter(r['status'] for r in rows)
        if not rows:
            st = 'COULD-NOT-RUN'
        elif c['FAIL']:
            st = 'FAIL'
        elif c['COULD-NOT-RUN']:
            st = 'COULD-NOT-RUN'
        else:
            st = 'PASS'
        gates[g] = dict(status=st, PASS=c['PASS'], FAIL=c['FAIL'], COULD_NOT_RUN=c['COULD-NOT-RUN'], reds=sum(1 for r in rows if r['kind'] == 'red'),
                        reds_caught=sum(1 for r in rows if r['kind'] == 'red' and r['status'] == 'PASS'))
    ata, fdc = collections.Counter(), collections.Counter()
    bad_a = bad_f = 0
    for b, st in stats.items():
        ata.update(st['ata_by_op'])
        fdc.update(st['fdc_by_op'])
        for d in st['phases'].values():
            bad_a += d['bad_ata']
            bad_f += d['bad_fdc']
    counts = dict(gates=gates, sh1_ata_commands_by_opcode={hex(k): v for k, v in sorted(ata.items())}, sh1_fdc_commands_by_low5_opcode={hex(k): v for k, v in sorted(fdc.items())},
                  sh1_media_modifying_ata=bad_a, sh1_media_modifying_fdc=bad_f, sh1_phases_per_board={b: len(st['phases']) for b, st in stats.items()},
                  sh3_failing_checks=[r['name'][:120] + ' [' + r['board'] + ']' for r in RES if r['gate'] == 'SH-3' and r['status'] == 'FAIL' and r['kind'] == 'check'],
                  facts={k: v for k, v in FACTS.items() if k != 'WAITS'}, boards=list(BOARDS))
    return gates, counts


def main():
    global AP
    ap = argparse.ArgumentParser()
    ap.add_argument('--only', default='SH-1,SH-3,SH-4,SH-5')
    a = ap.parse_args(_ARGS)
    AP = argvdefs.Applied(ARGV_DEFS, 'test_m15_safehw_dyn')
    only = set(a.only.split(','))
    t0 = time.time()
    stats = {}
    if 'SH-1' in only or 'SH-4' in only:
        stats = run_sh1()
    if 'SH-4' in only:
        run_sh4(stats)
    if 'SH-3' in only:
        run_sh3()
    if 'SH-5' in only:
        run_sh5()
    gates, counts = summarise(stats)
    obj = {g: v['status'] for g, v in gates.items()}
    obj['counts'] = counts
    v = AP.verdict()
    if v is not None:                       # FRZ-4: only when the command line gave build defines (the FULL run's lines and JSON are unchanged)
        rec('IDENT', 'argv build defines applied', 'PASS' if v[0] else 'FAIL', v[1])
        obj['IDENT'] = 'PASS' if v[0] else 'FAIL'
        obj['argv_defines'] = list(ARGV_DEFS)
    print(f'elapsed {time.time() - t0:.0f}s')
    print('SAFEHW-DYN ' + json.dumps(obj))
    sts = [v['status'] for v in gates.values()] + ([obj['IDENT']] if 'IDENT' in obj else [])
    if any(s == 'FAIL' for s in sts):
        return 1
    if any(s == 'COULD-NOT-RUN' for s in sts):
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
