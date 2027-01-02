#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Atlas 286 RS-232 bench suite: capture the COM1 POST mirror, break into the ROM monitor, run READ-ONLY commands, check the answers.

  python tools/serial/rs232-suite.py --port COM6                    full run: wait for a reset, capture POST, break in, check, boot
  python tools/serial/rs232-suite.py --port COM6 --post-only        listen only (sends NOTHING), parse + check the POST mirror
  python tools/serial/rs232-suite.py --port COM6 --allow-write      ALSO the short, restoring write tests (docs/SERIAL-TEST.md section 6)
  python tools/serial/rs232-suite.py --port COM6 --freeze-golden    after a fully green run: store the golden file for this ROM stamp + target
  python tools/serial/rs232-suite.py --port pipe:NAME               an 86Box named pipe (tools/serial/vm86.py stages one)
  python tools/serial/rs232-suite.py --analyze FILE                 offline: parse a capture (.bin raw or serialcap .log) and run what its content allows
  python tools/serial/rs232-suite.py --selftest                     parser + runner against a fake monitor and the recorded captures, incl. RED cases

Exit codes: 0 = every check that was run passed and none could not run; 1 = at least one FAIL; 2 = nothing failed but something COULD NOT RUN
(or the run was REFUSED: zero parsed POST lines is a refusal, never a pass). Needs pyserial for a real port (pip install pyserial); nothing else.
Nothing is written to memory or I/O unless --allow-write is given. See docs/SERIAL-TEST.md.
From 0.96 the released ROMs have no monitor: the break-in and the monitor checks need a development build with
ATLAS_NASM_DEFS=-DATLAS_MONITOR (without one they are COULD-NOT-RUN); on a released ROM use --post-only.
"""
import argparse, sys, os, re, json, time, datetime, hashlib, pathlib, struct, importlib.util, collections, subprocess

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
TOOL_VERSION = '1.0'
HS = b'ATLAS!'
PASS, FAIL, CNR = 'PASS', 'FAIL', 'COULD-NOT-RUN'
BS = chr(92)
CRLF_PROMPT = bytes([13, 10, 62, 32])     # CR LF > space
PIPEPFX = BS * 2 + '.' + BS + 'pipe' + BS


# --------------------------------------------------------------------------------------------------------------------------------------------------
# clocks and transports
class RealClock:
    def now(self): return time.monotonic()
    def wall(self): return datetime.datetime.now()
    def sleep(self, s): time.sleep(max(0.0, s))


class VClock:
    """Virtual time for --selftest: sleeping and waiting advance it, nothing really waits."""
    def __init__(self): self.t = 0.0; self.base = datetime.datetime(2026, 10, 8, 12, 0, 0)
    def now(self): return self.t
    def wall(self): return self.base + datetime.timedelta(seconds=self.t)
    def sleep(self, s): self.t += max(0.0, s)


class SerialEndpoint:
    paced = True            # a real UART: output is limited to baud/10 bytes per second
    def __init__(self, port, baud, clk):
        try:
            import serial
        except ImportError:
            raise SystemExit('pyserial is not installed: pip install pyserial   (then re-run; nothing was opened)')
        self.clk = clk
        try:
            self.s = serial.Serial(port, baud, bytesize=8, parity='N', stopbits=1, timeout=0.02, xonxoff=False, rtscts=False, dsrdtr=False)
        except serial.SerialException as e:
            print('COULD-NOT-RUN: cannot open %s: %s' % (port, e)); raise SystemExit(2)
        self.name = port
    def read(self, timeout):
        end = self.clk.now() + timeout
        while True:
            d = self.s.read(256)
            if d: return d
            if self.clk.now() >= end: return b''
    def write(self, b): self.s.write(b); self.s.flush()
    def close(self): self.s.close()


class PipeEndpoint:
    """A Windows named pipe that 86Box serves (server mode). Single thread: PeekNamedPipe before every read, so a pending read never blocks a write."""
    paced = False
    def __init__(self, name, clk, connect_timeout=60):
        import ctypes, msvcrt
        from ctypes import wintypes
        self.clk = clk; self.ct = ctypes; self.wt = wintypes; self.msvcrt = msvcrt
        path = name if name.startswith(BS * 2) else PIPEPFX + name
        end = time.monotonic() + connect_timeout
        self.f = None
        while time.monotonic() < end:
            try:
                self.f = open(path, 'r+b', buffering=0); break
            except OSError:
                time.sleep(0.25)
        if self.f is None:
            raise SystemExit('COULD-NOT-RUN: pipe %s did not appear within %ds' % (path, connect_timeout))
        self.h = msvcrt.get_osfhandle(self.f.fileno())
        self.k = ctypes.WinDLL('kernel32', use_last_error=True)
        self.k.PeekNamedPipe.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        self.name = path
    def _avail(self):
        n = self.wt.DWORD(0)
        if not self.k.PeekNamedPipe(self.h, None, 0, None, self.ct.byref(n), None):
            raise EOFError('pipe closed')
        return n.value
    def read(self, timeout):
        end = self.clk.now() + timeout
        while True:
            n = self._avail()
            if n: return os.read(self.f.fileno(), min(n, 4096))
            if self.clk.now() >= end: return b''
            time.sleep(0.004)
    def write(self, b): os.write(self.f.fileno(), b)
    def close(self):
        try: self.f.close()
        except OSError: pass


class Link:
    """Everything that crosses the wire is recorded here with host time; the line assembler stamps each line with the time its first byte arrived."""
    def __init__(self, ep, clk):
        self.ep, self.clk = ep, clk
        self.rx = []           # (t, bytes)
        self.tx = []           # (t, bytes)
        self.lines = []        # (t_first_byte, text)  completed lines
        self._cur = bytearray(); self._cur_t = None
        self.t0 = clk.now()
    def pump(self, timeout=0.05):
        d = self.ep.read(timeout)
        if d:
            t = self.clk.now()
            self.rx.append((t, d))
            for b in d:
                if self._cur_t is None and b not in (10, 13): self._cur_t = t
                if b == 10:
                    self.lines.append((self._cur_t if self._cur_t is not None else t, self._cur.decode('latin1').rstrip('\r')))
                    self._cur = bytearray(); self._cur_t = None
                elif b != 13 or True:
                    self._cur.append(b)
        return d
    def send(self, b):
        self.tx.append((self.clk.now(), b)); self.ep.write(b)
    def raw_rx(self): return b''.join(d for _, d in self.rx)


# --------------------------------------------------------------------------------------------------------------------------------------------------
# results
class Checks:
    def __init__(self): self.items = []; self.na = []
    def add(self, cid, title, status, detail='', basis=''):
        self.items.append({'id': cid, 'title': title, 'status': status, 'detail': detail, 'basis': basis})
    def ok(self, cid, title, cond, detail='', basis='', fail_detail=None):
        self.add(cid, title, PASS if cond else FAIL, detail if cond else (fail_detail if fail_detail is not None else detail), basis)
    def cnr(self, cid, title, why, basis=''):
        self.add(cid, title, CNR, why, basis)
    def note(self, cid, text): self.na.append({'id': cid, 'note': text})
    def count(self, s): return sum(1 for c in self.items if c['status'] == s)
    def exit_code(self):
        if self.count(FAIL): return 1
        if self.count(CNR): return 2
        if not self.items: return 2
        return 0


# --------------------------------------------------------------------------------------------------------------------------------------------------
# source-derived facts (never typed twice): monitor command names, private block offsets
def monitor_command_names():
    p = ROOT / 'src' / 'core' / 'serial.asm'
    try:
        names = re.findall(r"^\s*CMD\s+'([^']+)'\s*,", p.read_text(encoding='latin1'), re.M)
        if names: return names, str(p)
    except OSError:
        pass
    return ['help', '?', 'db', 'dw', 'eb', 'ew', 'i', 'ib', 'iw', 'o', 'ob', 'ow', 'cmos', 'regs', 'bda', 'load', 'go', 'boot', 'reset'], 'built-in fallback list'


def priv_layout():
    p = ROOT / 'src' / 'core' / 'priv.inc'
    d = {}
    try:
        t = p.read_text(encoding='latin1')
        d = {m.group(1): int(m.group(2), 16) for m in re.finditer(r'^([A-Z][A-Z0-9_]*)\s+equ\s+0x([0-9A-Fa-f]+)', t, re.M)}
        kb = int(re.search(r'^PRIV_KB\s+equ\s+(\d+)', t, re.M).group(1))
        d['PRIV_KB'] = kb; d['PRIV_SEG'] = kb * 64
        # M15 K2 rehearsal: the reserved (always-zero) zone is read from the layout header ("200-3FF zero, reserved"); M14/M15 own 140-1FF (PH_HDS, SPD_CUR, RTC_SV*, OSH_OPEN ...).
        # Header not found: keep the old, stricter 140h start
        m = re.search(r'^;\s+([0-9A-Fa-f]{3})-3FF\s+zero, reserved', t, re.M)
        d['PRIV_RESV'] = int(m.group(1), 16) if m else 0x140
        return d, str(p)
    except (OSError, AttributeError):
        return {'PRIV_KB': 639, 'PRIV_SEG': 0x9FC0, 'SER_MIR': 0x101, 'WARM_FLG': 0x100, 'FPU_FLG': 0x102, 'CON_RED': 0x28, 'SYSF_REC': 0x50, 'A20_RES': 0x51,
                'OPT_WD': 0x55, 'HD_PRES': 0x25}, 'built-in fallback (src/core/priv.inc not found)'


def load_ibm_maps():
    p = ROOT / 'tools' / 'f3' / 'ibm_maps.py'
    try:
        spec = importlib.util.spec_from_file_location('ibm_maps_f3', str(p))
        m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
        return m.IBM_BDA, m.IBM_CMOS
    except Exception:
        return None, None


# --------------------------------------------------------------------------------------------------------------------------------------------------
# POST mirror parser
# M18.1 relabel (AR-79 D262, AR-85 D266): the base, disk, CMOS and option-ROM lines accept the M18.1 text and the M18 text (an image before M18.1,
# or a -DM18_NO_RELABEL build), so one suite reads both; each alternative is the exact ruled text.
POST_PATTERNS = [
    ('banner', re.compile(r'Atlas 286 (?:BIOS v(?P<v>\d+\.\d+)(?:(?: test |-test \()(?P<t>[\w+]+(?: \w+)*)\)?)?|\(universal\) (?P<ver>\S+) +\((?P<build>[^)]*)\))')),      # D228 item 5: the VERSION field pads with spaces ("M18  ")
    ('base', re.compile(r'^(?:Conventional|Base) memory: (?P<kb>\d+) KB\s*$')),
    ('chipset', re.compile(r'^Chipset: (?P<text>.*)$')),
    ('neat', re.compile(r'^NEAT ')),
    ('disk', re.compile(r'^(?:Hard|Fixed) disk 0: (?:(?P<mb>\d+) MB|none)\s*$')),
    ('cmos', re.compile(r'^CMOS (?:checksum |(?=settings valid$))(?P<text>.*)$')),      # 'OK', 'bad ...' (M18) or 'settings valid' (M18.1)
    ('rtc', re.compile(r'^RTC lost power')),
    ('ext', re.compile(r'^Extended memory \(sized\): (?P<kb>\d+) KB')),
    ('extinit', re.compile(r'^Extended memory initialised: (?P<kb>\d+) KB')),
    ('a20', re.compile(r'^A20 gate: (?P<text>.*)$')),
    ('sysflag', re.compile(r'^8042 system flag: (?P<text>.*)$')),
    ('del', re.compile(r'^(?:Press DEL to enter Setup|\[DEL\] Enter Setup)')),
    ('mon_hs', re.compile(r'^Serial monitor: handshake received')),
    ('mon_banner', re.compile(r'^Atlas monitor (?P<ver>\S+)(?: test \S+(?: \w+)*)? +\(help for commands\)')),      # D228 item 5, as the banner above
    ('optwd', re.compile(r'^(?:Add-in card|Option) ROM at (?P<seg>\S+)h did not finish')),
    ('nokbd', re.compile(r'^Keyboard: no answer')),
    ('boot', re.compile(r'^No bootable disk')),
]
ERROR_RE = re.compile(r'NOT held|WILL NOT|STUCK|timeout|checksum bad|check failed|lost power|halted|Parity error|I/O channel|did not finish|no answer|needs 640 KB', re.I)
CHECKPOINT_RE = re.compile(r'^\s*(?:POST|CP|checkpoint)\s*[:=]?\s*([0-9A-Fa-f]{2})h?\s*$|^\s*\[([0-9A-F]{2})\]\s*$', re.I)


def parse_post(lines):
    """lines: [(t, text)] up to the monitor. Returns a list of POST records (one per banner)."""
    recs, cur = [], None
    for t, text in lines:
        if not text.strip(): continue
        kind, m = None, None
        for k, rx in POST_PATTERNS:
            m = rx.search(text)
            if m: kind = k; break
        if kind == 'banner':
            ver, bld = (m.group('v'), m.group('t') or 'release') if m.group('v') else (m.group('ver'), m.group('build'))
            cur = {'t_banner': t, 'stamp': '%s (%s)' % (ver, bld), 'version': ver, 'build': bld, 'lines': [], 'errors': [],
                   'checkpoints': [], 'other': [], 'base_kb': None, 'ext_kb': None, 'extinit_kb': None, 'disk_mb': None, 'disk_none': False, 'cmos': None, 'a20': None,
                   'sysflag': None, 'chipset': None, 't_del': None, 't_last': t, 'optwd': False, 'garbage_bytes': 0, 'lead_nuls': len(text) - len(text.lstrip(chr(0)))}
            recs.append(cur)
        if cur is None:
            continue            # text before the first banner: power-on noise, not a POST line
        cur['lines'].append({'t': t, 'text': text, 'kind': kind or 'other'})
        cur['t_last'] = t
        garb = sum(1 for ch in text if (ord(ch) < 32 and ch not in '\t\r') or ord(ch) > 126)      # M11: a bare CR inside a line is the memory test's progress rewriting itself (B1), not line noise
        cur['garbage_bytes'] += garb
        cp = CHECKPOINT_RE.match(text)
        if cp: cur['checkpoints'].append((cp.group(1) or cp.group(2)).upper())
        if kind == 'base': cur['base_kb'] = int(m.group('kb'))
        elif kind == 'ext': cur['ext_kb'] = int(m.group('kb'))
        elif kind == 'extinit': cur['extinit_kb'] = int(m.group('kb'))
        elif kind == 'disk':
            cur['disk_mb'] = int(m.group('mb')) if m.group('mb') else None; cur['disk_none'] = m.group('mb') is None
        elif kind == 'cmos': cur['cmos'] = m.group('text').strip()
        elif kind == 'a20': cur['a20'] = m.group('text').strip()
        elif kind == 'sysflag': cur['sysflag'] = m.group('text').strip()
        elif kind == 'chipset': cur['chipset'] = m.group('text').strip()
        elif kind == 'del': cur['t_del'] = t
        elif kind == 'optwd': cur['optwd'] = True
        if kind in (None,) and not cp: cur['other'].append(text)
        if ERROR_RE.search(text) and kind not in ('mon_hs', 'mon_banner'): cur['errors'].append(text)
    return recs


def stamp_slug(stamp):
    return re.sub(r'[^A-Za-z0-9._+-]+', '_', stamp).strip('_') or 'nostamp'


def parse_log_lines(text):
    """serialcap.py .log format: '[HH:MM:SS.mmm] text' lines plus '====' marker lines. Returns [(seconds, text)]."""
    out = []
    for ln in text.splitlines():
        m = re.match(r'^\[(\d\d):(\d\d):(\d\d)\.(\d\d\d)\]\s?(.*)$', ln)
        if m:
            h, mi, s, ms = (int(m.group(i)) for i in range(1, 5))
            out.append((h * 3600 + mi * 60 + s + ms / 1000.0, m.group(5)))
    return out


def lines_from_raw(raw, bps=960.0):
    """A raw byte capture has no host time: give each line the time its first byte would have at line rate (monotone, only the order and spacing are meaningful)."""
    out, cur, t0, pos = [], bytearray(), None, 0
    for i, b in enumerate(raw):
        if b in (10, 13) and not cur:
            continue
        if not cur: t0 = i / bps
        if b == 10:
            out.append((t0, cur.decode('latin1').rstrip('\r'))); cur = bytearray()
        else:
            cur.append(b)
    return out


# --------------------------------------------------------------------------------------------------------------------------------------------------
# monitor session
CMD_NAMES, CMD_SRC = monitor_command_names()
PRIV, PRIV_SRC = priv_layout()
PRIV_SEG = PRIV['PRIV_SEG']
DUMP_RE = re.compile(r'^([0-9A-Fa-f]{4}):([0-9A-Fa-f]{4})((?: [0-9A-Fa-f]{2})+)\s*$')
IN_RE = re.compile(r'^in ([0-9A-Fa-f]{4}) = ([0-9A-Fa-f]{2,4})\s*$')
CMOS_LINE_RE = re.compile(r'^([0-9A-Fa-f]{2}):((?: [0-9A-Fa-f]{2}){16})\s*$')
REGS_RE = re.compile(r'^(.+?) = ([0-9A-Fa-f]{2,4})\s*$')
SUM_RE = re.compile(r'^sum F000:0000-FFFF \(65536 bytes, plain 16-bit byte sum\) = ([0-9A-F]{4})\s*$')      # M11: the monitor's `sum` reply (src/core/serial.asm s_sum)
REGS_HEAD_RE = re.compile(r'^CS=([0-9A-Fa-f]{4}) DS=([0-9A-Fa-f]{4}) ES=([0-9A-Fa-f]{4}) SP=([0-9A-Fa-f]{4})\s*$')

# (id, command, kind, expected size / port).  kind: dump n | in | cmos | regs | help | sum
READONLY = [
    ('ticks1', 'db 0:46c 4', 'dump', 4),
    ('regs', 'regs', 'regs', 0),
    ('help', 'help', 'help', 0),
    ('bda', 'db 40:0 100', 'dump', 0x100),
    ('ivt', 'db 0:0 400', 'dump', 0x400),
    ('cmos', 'cmos', 'cmos', 0),
    ('priv', 'db %x:0 400' % PRIV_SEG, 'dump', 0x400),
    ('rom_tail', 'db f000:fff0 10', 'dump', 0x10),
    ('rom_sum', 'sum', 'sum', 0),             # M11: read-only; the ROM computes the 16-bit byte sum of F000:0000-FFFF (about 0.1 s on a 12 MHz 286)
]
# M15 L0: the stub list is DERIVED from src/core/entries.asm (tools/fixedmap.py): every ENTRY (E9 expected) and every IRET_AT (CFh expected). It was a typed list
# that omitted E2C3 and EF57 and accepted any non-FFh byte (review M-1: PASS on the M14 image with four entries inside other code).
sys.path.insert(0, str(ROOT / 'tools'))
import fixedmap
FIXED_INV, _FIXED_PROB = fixedmap.inventory()
ENTRY_STUBS = fixedmap.r03_stubs(FIXED_INV)
R03_IRET = [a for a in ENTRY_STUBS if FIXED_INV[a]['kind'] == 'IRET']
def judge_stubs(stubs):
    """M15 tooling (D80, review M-1): R03 used to reject only `FF FF`, so it PASSed on the burned M14 image where E6F2, E739, E82E and E987 held bytes of other code.  An entry stub
    is `E9 lo hi` (a near JMP, tests/test_m15_entries.py): the first byte must be E9 and the target (address + 3 + rel16) must not lie inside the stub's own instruction (E9 FF FF, the
    FFh-fill shape, jumps into itself).  stubs = [(address, bytes read)]; -> list of problem strings (empty = every stub passes)."""
    bad = []
    for a, d in stubs:
        d = bytes(d)
        if len(d) < 3:
            bad.append('F000:%04X read %d bytes, 3 needed' % (a, len(d))); continue
        if d[0] != 0xE9:
            bad.append('F000:%04X holds %s, not an E9 jump' % (a, d[:3].hex(' ').upper())); continue
        rel = int.from_bytes(d[1:3], 'little', signed=True)
        t = (a + 3 + rel) & 0xFFFF
        if a <= t < a + 3:
            bad.append('F000:%04X E9 target %04X is inside the stub itself (FFh fill reads this way)' % (a, t))
    return bad



for _a in ENTRY_STUBS:
    READONLY.append(('stub_%04x' % _a, 'db f000:%x 3' % _a, 'dump', 3))
# ---- M12-CRC begin (D47): the monitor's `crc32` command; read-only; the block is self-contained (parse branch, R06 check and call site are marked the same way)
CRC_RE = re.compile(r'^crc32 F000:0000-FFFF \(65536 bytes, CRC-32/ISO-HDLC\) = ([0-9A-F]{8})\s*$')      # src/core/serial.asm s_crc
READONLY.append(('rom_crc', 'crc32', 'crc', 0))   # the ROM computes the standard CRC-32 of F000:0000-FFFF: bitwise, a model of 0.7-1.5 s on a 12 MHz 286 (docs/M12-crc32.md), no output until done
# ---- M12-CRC end
# I/O reads: only ports whose READ has no side effect on the machine (not 60h = keyboard data, not 3F8h = UART receive, not 70h/71h, not 40h-43h)
PORT_READS = [(0x64, '8042 status'), (0x21, 'PIC1 mask'), (0xA1, 'PIC2 mask'), (0x61, 'system control port B')]
COM_READS = [(3, 'LCR'), (4, 'MCR'), (1, 'IER'), (5, 'LSR')]


class CmdResult:
    def __init__(self, cid, cmd, kind, size):
        self.id, self.cmd, self.kind, self.size = cid, cmd, kind, size
        self.raw = b''; self.output = []; self.data = None; self.value = None; self.ok = False; self.why = ''
        self.t_send = self.t_done = None; self.echo_ok = None; self.attempts = 0
    def to_json(self):
        return {'id': self.id, 'cmd': self.cmd, 'ok': self.ok, 'why': self.why, 'attempts': self.attempts, 't_send': self.t_send, 't_done': self.t_done, 'echo_ok': self.echo_ok,
                'output': self.output, 'data_hex': self.data.hex() if isinstance(self.data, (bytes, bytearray)) else None, 'value': self.value}


def parse_dump(output, seg_expect, off_expect, n):
    data = bytearray(); seg0 = off0 = None; nxt = None
    for ln in output:
        if not ln.strip(): continue
        m = DUMP_RE.match(ln)
        if not m: return None, 'unparsable line %r' % ln[:60]
        seg, off = int(m.group(1), 16), int(m.group(2), 16)
        bs = bytes(int(x, 16) for x in m.group(3).split())
        if seg0 is None: seg0, off0 = seg, off
        if seg != seg0 or (nxt is not None and off != nxt): return None, 'address discontinuity at %r' % ln[:20]
        data += bs; nxt = (off + len(bs)) & 0xFFFF
    if seg0 is None: return None, 'no dump lines'
    if (seg0, off0) != (seg_expect, off_expect): return None, 'dump starts at %04X:%04X, asked %04X:%04X' % (seg0, off0, seg_expect, off_expect)
    if len(data) != n: return None, 'got %d bytes, asked %d' % (len(data), n)
    return bytes(data), ''


def parse_cmos(output):
    rows = {}
    for ln in output:
        if not ln.strip(): continue
        m = CMOS_LINE_RE.match(ln)
        if not m: return None, 'unparsable line %r' % ln[:60]
        rows[int(m.group(1), 16)] = bytes(int(x, 16) for x in m.group(2).split())
    if sorted(rows) != list(range(0, 0x80, 16)): return None, 'CMOS rows present: %s' % ','.join('%02X' % k for k in sorted(rows))
    return b''.join(rows[k] for k in sorted(rows)), ''


def parse_regs(output):
    d = {}
    for ln in output:
        if not ln.strip(): continue
        m = REGS_HEAD_RE.match(ln)
        if m:
            d['CS'], d['DS'], d['ES'], d['SP'] = (int(m.group(i), 16) for i in range(1, 5)); continue
        m = REGS_RE.match(ln)
        if m: d[m.group(1).strip()] = int(m.group(2), 16); continue
        return None, 'unparsable line %r' % ln[:60]
    if 'CS' not in d or 'COM1' not in d: return None, 'regs answer lacks CS= / COM1 ='
    return d, ''


def parse_result(res):
    """Fill res.data / res.value / res.ok from res.output according to its kind."""
    k = res.kind
    if k == 'dump':
        m = re.match(r'db ([0-9a-f]+):([0-9a-f]+) ([0-9a-f]+)$', res.cmd)
        res.data, res.why = parse_dump(res.output, int(m.group(1), 16), int(m.group(2), 16), int(m.group(3), 16))
    elif k == 'in':
        m = IN_RE.match(res.output[0]) if len(res.output) == 1 else None
        if m and int(m.group(1), 16) == res.size:
            res.value = int(m.group(2), 16); res.data = b''
        else: res.data, res.why = None, 'bad answer %r' % res.output[:2]
    elif k == 'cmos': res.data, res.why = parse_cmos(res.output)
    elif k == 'regs': res.value, res.why = parse_regs(res.output); res.data = b'' if res.value else None
    elif k == 'help':
        res.data = b'' if len([x for x in res.output if x.strip()]) >= 1 else None; res.why = '' if res.data is not None else 'empty'
        res.value = res.output
    elif k == 'sum':
        m = SUM_RE.match(res.output[0]) if len(res.output) == 1 else None
        if m: res.value = int(m.group(1), 16); res.data = b''
        else: res.data, res.why = None, 'bad sum answer %r' % res.output[:2]
    elif k == 'crc':    # M12-CRC: exactly one line, exactly 8 upper-case hex digits, exactly this text; anything else is refused
        m = CRC_RE.match(res.output[0]) if len(res.output) == 1 else None
        if m: res.value = int(m.group(1), 16); res.data = b''
        else: res.data, res.why = None, 'bad crc32 answer %r' % res.output[:2]
    elif k == 'echo':
        res.data = b''; res.value = res.output
    res.ok = res.data is not None and not any(x.startswith('? (help)') or x.startswith('ERR') for x in res.output)
    if res.data is not None and not res.ok and not res.why: res.why = 'monitor answered with an error: %r' % res.output[:2]


class Monitor:
    def __init__(self, link, log):
        self.link, self.clk, self.log = link, link.clk, log
        self.buf = b''
    def _read_until_prompt(self, timeout, mark):
        end = self.clk.now() + timeout
        while self.clk.now() < end:
            d = self.link.pump(0.05)
            if d:
                self.buf += d
                end = max(end, self.clk.now() + 0.0)
            if self.buf.endswith(b'\n> ') or self.buf == b'> ':
                return True
        return False
    def drain(self, quiet=0.25, limit=3.0):
        end, last = self.clk.now() + limit, self.clk.now()
        got = b''
        while self.clk.now() < end:
            d = self.link.pump(0.05)
            if d: got += d; last = self.clk.now()
            elif self.clk.now() - last >= quiet: break
        return got
    def sync(self, tries=6):
        for i in range(tries):
            self.drain(0.25)
            self.buf = b''
            self.link.send(b'\r')
            ok = self._read_until_prompt(2.0, None)
            if ok and self.buf.replace(b'\r', b'') == b'\n> ':
                return True, i + 1
        return False, tries
    def run(self, cid, cmd, kind, size, retries=2, paced=True):
        res = CmdResult(cid, cmd, kind, size)
        for attempt in range(retries + 1):
            res.attempts = attempt + 1
            self.drain(0.05, 1.0)
            self.buf = b''
            res.t_send = self.clk.now()
            for i, ch in enumerate(cmd.encode('ascii')):
                self.link.send(bytes([ch]))
                t_end = self.clk.now() + 0.5
                while len(self.buf) <= i and self.clk.now() < t_end:
                    self.buf += self.link.pump(0.05)
            t_cr = self.clk.now()
            self.link.send(b'\r')
            res.t_send = t_cr
            expect_chars = {'dump': 60 * (size // 16 + 1), 'cmos': 8 * 52, 'help': 1300, 'regs': 400}.get(kind, 60)
            tmo = 4.0 + (expect_chars * 10.0 / 9600.0 * 1.4 if paced else expect_chars / 2000.0)
            if kind == 'crc': tmo = max(tmo, 15.0)    # M12-CRC: the ROM is silent while it computes (model 0.7-1.5 s); never wait forever, never give up early
            ok = self._read_until_prompt(tmo, None)
            res.t_done = self.clk.now()
            res.raw = self.buf
            text = self.buf.decode('latin1').replace('\r\n', '\n')
            self.log.append((t_cr, cmd, self.buf))
            res.echo_ok = text.startswith(cmd + '\n')
            if not ok:
                res.why = 'no prompt after %.1fs' % tmo; res.output = text.split('\n'); res.data = None; res.ok = False
                continue
            body = text[len(cmd) + 1:] if res.echo_ok else text
            if body.endswith('> '): body = body[:-2]
            res.output = [x for x in body.split('\n')]
            while res.output and res.output[-1] == '': res.output.pop()
            parse_result(res)
            if res.ok: break
        return res


def hexdump_lines(data, base=0):
    return ['%04X: %s' % (base + i, ' '.join('%02X' % b for b in data[i:i + 16])) for i in range(0, len(data), 16)]


# --------------------------------------------------------------------------------------------------------------------------------------------------
# the checks
def bcd_ok(v, lo, hi):
    return (v & 0xF) <= 9 and (v >> 4) <= 9 and lo <= ((v >> 4) * 10 + (v & 15)) <= hi


def checks_post(ck, recs, args, link_paced, timings):
    if not recs:
        ck.cnr('P00', 'a POST record was captured', 'no banner line seen (nothing to parse)', 'refusal'); return
    last = recs[-1]
    ck.ok('P01', 'POST banner parsed (stamp, version, build)', bool(last['stamp']), 'stamp = %s; %d record(s) in this capture' % (last['stamp'], len(recs)), 'serial.asm post_mirror / post.asm s_banner')
    seq = [l['kind'] for l in last['lines'] if l['kind'] != 'other']
    want = ['banner', 'base', 'chipset', 'disk', 'cmos', 'ext', 'a20', 'del']
    pos, missing = -1, []
    for w in want:
        if w == 'chipset' and 'neat' in seq: w = 'neat'
        try:
            i = seq.index(w, pos + 1); pos = i
        except ValueError:
            if w == 'chipset' and 'neat' in seq: continue
            missing.append(w)
    ck.ok('P02', 'POST lines present and in order (banner, base memory, chipset, fixed disk, CMOS, extended, A20, Press DEL)', not missing,
          'all %d present in order' % len(want), 'post.asm order', 'missing or out of order: %s' % ', '.join(missing))
    memok = last['base_kb'] in (639, 640) and last['ext_kb'] is not None
    ck.ok('P03', 'memory sizing line: base memory 639/640 KB, extended memory parsed', memok,
          'base %s KB, extended sized %s KB, initialised %s' % (last['base_kb'], last['ext_kb'], last['extinit_kb']), 'M9d2 (639 KB, private block) / IBM',
          'base %s KB, extended %s KB' % (last['base_kb'], last['ext_kb']))
    if last['ext_kb'] is not None and last['extinit_kb'] is not None:
        ck.ok('P04', 'extended memory initialised == sized (F1 parity fix)', last['extinit_kb'] == last['ext_kb'], '%d KB both' % last['ext_kb'], 'docs/M9d.md F1',
              'sized %s KB, initialised %s KB' % (last['ext_kb'], last['extinit_kb']))
    else:
        ck.note('P04', 'no "Extended memory initialised" line in this ROM stamp (pre-F1) or no extended memory: not applicable')
    ck.ok('P05', 'no error line in the POST text', not last['errors'], 'none', 'ERROR_RE in this tool', '; '.join(last['errors'][:3]))
    # M15 desk-b (review m-5): the ONE allowance is exactly one 00h at the very start of the first banner line of the FIRST record of the capture, and only when the
    # operator declares this is boot 1 after a plug-on (--after-plug-on).  A second 00h, a 00h anywhere else, or a 00h on a warm boot still counts as garbage.
    allow = 1 if (getattr(args, 'after_plug_on', False) and last is recs[0] and last.get('lead_nuls', 0) >= 1) else 0
    garb = last['garbage_bytes'] - allow
    ck.ok('P06', 'no garbage bytes (non 7-bit printable) in the POST text: baud rate / framing sane', garb == 0,
          '0 non-printable bytes in the record' if not allow else '0 non-printable bytes in the record besides the one allowed leading 00h (boot 1 after a plug-on)',
          '9600 8N1 on both ends', '%d non-printable bytes%s' % (garb, ' (after the one allowed leading 00h)' if allow else ''))
    if last['a20'] is not None:
        ck.ok('P07', 'A20 line reports verified and closed', 'verified' in last['a20'] and 'closed' in last['a20'], last['a20'], 'm9b.asm s_a20ok', last['a20'])
    # timing: a UART-paced mirror cannot deliver more than baud/10 bytes per second
    nbytes = sum(len(l['text']) + 2 for l in last['lines'])
    span = last['t_last'] - last['t_banner']
    if not link_paced:
        ck.cnr('P08', 'mirror byte rate <= line rate (9600 baud = 960 B/s)', 'transport is not rate limited (86Box pipe / replay): the check needs a real UART', 'serial.asm ser_tx waits for THR empty')
    elif span <= 0.2:
        ck.cnr('P08', 'mirror byte rate <= line rate (9600 baud = 960 B/s)', 'record spans %.2fs: too short to measure' % span, 'serial.asm ser_tx waits for THR empty')
    else:
        rate = (nbytes - len(last['lines'][-1]['text']) - 2) / span
        ck.ok('P08', 'mirror byte rate <= line rate (9600 baud = 960 B/s, +8%% timestamp slack)', rate <= 960 * 1.08, '%.0f B/s over %.2fs' % (rate, span), 'serial.asm ser_tx waits for THR empty',
              '%.0f B/s over %.2fs: faster than 9600 baud allows (wrong rate or a timestamping artefact: re-measure)' % (rate, span))
    ck.add('P09', 'checkpoint codes in the mirror', PASS, ('%d codes: %s' % (len(last['checkpoints']), ' '.join(last['checkpoints']))) if last['checkpoints'] else
           'none emitted: this ROM does not mirror port-80 codes (wish list in docs/SERIAL-TEST.md). Recorded, not a verdict on the BIOS.', 'info')
    timings['banner_to_del_s'] = (last['t_del'] - last['t_banner']) if last['t_del'] is not None else None
    ck.add('P10', 'timings recorded (host time)', PASS, 'banner->Press DEL %s s; first->last line %.2f s' % (('%.2f' % timings['banner_to_del_s']) if timings['banner_to_del_s'] is not None else 'n/a', span), 'info')


def get(results, cid):
    r = results.get(cid)
    return r if r is not None and r.ok else None


V05_SERVICE = set([0x00, 0x02, 0x06] + list(range(0x08, 0x1B)) + [0x1D, 0x1E, 0x1F, 0x41, 0x46] + list(range(0x70, 0x78)))   # V02-V04 judge these (handlers, IRQs, data pointers); 00h / 06h since M17 T1-1 (D121): the exception handlers exc00 / exc06, no longer the default
V05_OWNED = [v for v in range(0x78) if v not in V05_SERVICE]                                                       # the rest of the range the IBM AT BIOS initialises (00h-77h)


V05_USER = list(range(0x60, 0x68))      # M18 SV-18 (D173): the user vectors; all eight 0000:0000 (Atlas M18 and the IBM AT) or all the default (M17 and before)
V05_PRTSC = 0x05            # M17 B2-04 (D143 T-08, D154-2): INT 05h Print Screen is an Atlas service when F000:FF54 holds its fixed near JMP; under -DM17_NO_PRTSC FF54 is an IRET and 05h is the default again
V05_PRTSC_ENTRY = 0xFF54


def v05_int05_expect(ff54):
    """M17 B2-04: the expected INT 05h vector, DERIVED from the ROM's own bytes at F000:FF54 (never typed). ff54 = the bytes read there (3 or more), or None.
    Returns (kind, value, text): ('handler', (F000, target of the E9 jump), ...) for an E9 near JMP; ('default', None, ...) for an IRET (CFh: the M17_NO_PRTSC / M16 form, 05h = the default);
    (None, None, why) when the bytes are missing or neither form (05h cannot be judged, so V05 cannot pass)."""
    if ff54 is None or len(ff54) < 3:
        return None, None, 'F000:%04X not read (%s bytes): the INT 05h expectation cannot be derived' % (V05_PRTSC_ENTRY, 'no' if ff54 is None else len(ff54))
    d = bytes(ff54)
    if d[0] == 0xE9:
        t = (V05_PRTSC_ENTRY + 3 + int.from_bytes(d[1:3], 'little', signed=True)) & 0xFFFF
        return 'handler', (0xF000, t), 'F000:%04X = E9 jump to F000:%04X (the Print Screen handler)' % (V05_PRTSC_ENTRY, t)
    if d[0] == 0xCF:
        return 'default', None, 'F000:%04X = IRET (no Print Screen service: 05h is the default)' % V05_PRTSC_ENTRY
    return None, None, 'F000:%04X holds %s: neither the E9 Print Screen entry nor an IRET' % (V05_PRTSC_ENTRY, d[:3].hex(' ').upper())


def v05_owned_defaults(vec, ff54=None):
    """M12 (D51): vec = 256 (segment, offset). Returns (ok, detail, failure text). Ownership, not shape: the upper IVT 78h-FFh (POST's stack area on the IBM AT) is not judged.
    M17 B2-04: ff54 = the ROM bytes at F000:FF54. 05h must hold the handler that entry jumps to (or an option-ROM hook); with an IRET there it must hold the default, as before.
    Without ff54 the rule cannot judge 05h and does not pass."""
    kind, want5, txt5 = v05_int05_expect(ff54)
    slots = [v for v in V05_OWNED if not (v == V05_PRTSC and kind == 'handler')]
    zero_user = all(vec[v] == (0, 0) for v in V05_USER)      # M18 SV-18 (D173, AR-8): 60h-67h are 0000:0000 as on the IBM AT; an M17 image keeps the default there
    if zero_user:
        slots = [v for v in slots if v not in V05_USER]
    vals = [vec[v] for v in slots]
    common = max(set(vals), key=vals.count)
    bad, hooks, reloc = [], [], []
    for v in slots:
        sg, of = vec[v]
        if vec[v] == common: continue
        if 0xC000 <= sg <= 0xDFFF: hooks.append(v); continue
        if v in (0x40, 0x42) and sg == 0xF000: reloc.append(v); continue
        bad.append('%02X=%04X:%04X' % (v, sg, of))
    if kind == 'handler':
        sg, of = vec[V05_PRTSC]
        if 0xC000 <= sg <= 0xDFFF: hooks.append(V05_PRTSC)
        elif vec[V05_PRTSC] != want5: bad.append('%02X=%04X:%04X (want the Print Screen handler %04X:%04X)' % ((V05_PRTSC, sg, of) + want5))
    elif kind is None:
        bad.append('05h unjudged: ' + txt5)
    ok = common[0] == 0xF000 and vals.count(common) * 2 > len(vals) and not bad
    det = 'default %04X:%04X in %d of %d owned slots; 05h %s; option-ROM hooks %s; relocations %s' % (common[0], common[1], vals.count(common), len(vals),
          ('%04X:%04X, %s' % (vec[V05_PRTSC] + (txt5,))) if kind == 'handler' else ('judged with the default (%s)' % txt5) if kind == 'default' else 'NOT judged',
          ' '.join('%02X' % v for v in hooks) or 'none', ' '.join('%02X' % v for v in reloc) or 'none')
    return ok, det, det + ('; NOT the default: ' + ' '.join(bad[:8]) if bad else '') + ('' if common[0] == 0xF000 else '; the common value is not in F000')


def checks_monitor(ck, results, recs, args, ibm_bda, ibm_cmos, extra):
    last = recs[-1] if recs else None
    com1 = args.com1_base
    # ---- protocol
    help_r = get(results, 'help')
    getd = lambda cid: (results[cid].data if cid in results and results[cid].ok else None)
    if help_r is None:
        ck.cnr('M03', 'help lists every monitor command (names derived from src/core/serial.asm)', 'help did not answer')
    else:
        words = set()
        for ln in help_r.value:
            for w in re.split(r'[ |]+', ln.split('  ')[0].strip()):
                if w: words.add(w)
        need = [n for n in CMD_NAMES]
        miss = [n for n in need if n not in words]
        ck.ok('M03', 'help lists every monitor command (names derived from %s)' % CMD_SRC, not miss, '%d names, all listed' % len(need), 'serial.asm mon_cmds / s_help', 'not listed: %s' % ' '.join(miss))
    bad = [r.id for r in results.values() if not r.ok]
    ck.ok('M04', 'every scripted command answered with a clean, parsable reply', not bad, '%d commands' % len(results), 'serial.asm', 'failed: %s' % ', '.join('%s (%s)' % (results[i].id, results[i].why) for i in bad))
    badecho = [r.id for r in results.values() if r.echo_ok is False]
    ck.ok('M05', 'the monitor echoed every command exactly (line integrity both ways)', not badecho, 'all echoes exact', 'serial.asm mgetline echoes', 'echo mismatch: %s' % ', '.join(badecho))
    # ---- BDA
    b = getd('bda')
    cm = getd('cmos'); rg = get(results, 'regs'); pv = getd('priv')
    if b is None:
        for cid, t in (('B01', 'COM1 base'), ('B02', '40:0E-0F zero'), ('B03', '40:A1-FF zero'), ('B04', 'BDA bytes only in listed non-reserved fields'), ('B05', 'base memory consistency'),
                       ('B06', 'equipment word self-consistency'), ('B07', 'video fields'), ('B08', 'keyboard buffer pointers'), ('B09', 'serial timeouts'), ('B10', 'fixed disk count'),
                       ('B11', 'regs vs dump')):
            ck.cnr(cid, 'BDA: ' + t, 'BDA dump (db 40:0 100) not obtained: %s' % (results['bda'].why if 'bda' in results else 'not run'))
    else:
        w = lambda o: b[o] | (b[o + 1] << 8)
        ck.ok('B01', 'BDA 40:00 COM1 base == %04X (the port this link uses)' % com1, w(0) == com1, '%04X' % w(0), 'IBM map; M7 ser_init', '%04X' % w(0))
        ck.ok('B02', 'BDA 40:0E-0F == 0 (no EBDA published; LPT4 slot on an AT)', w(0x0E) == 0, '0000', 'Atlas D18', '%04X' % w(0x0E))
        nz = [o for o in range(0xA1, 0x100) if b[o] and not (0xA8 <= o <= 0xAB)]
        ck.ok('B03', 'BDA 40:A1-FF all zero (A8-AB = video save pointer excepted) before any OS', not nz, 'zero', 'Atlas D18; F3 audit A6', 'non-zero at 40:%s' % ' '.join('%02X=%02X' % (o, b[o]) for o in nz[:8]))
        if ibm_bda is None:
            ck.cnr('B04', 'every non-zero BDA byte lies in a field the IBM map (tools/f3/ibm_maps.py) lists as owned', 'tools/f3/ibm_maps.py could not be imported')
        else:
            viol = [o for o in range(256) if b[o] and ibm_bda(o)['owner'] in ('reserved', 'LAN', 'unmapped') and not (0xA8 <= o <= 0xAB)]
            ck.ok('B04', 'every non-zero BDA byte lies in a field the IBM map (tools/f3/ibm_maps.py) lists as owned', not viol, 'no non-zero byte in a reserved/LAN field',
                  'F3 tool IBM_BDA', 'non-zero in reserved fields: %s' % ' '.join('%02X=%02X(%s)' % (o, b[o], ibm_bda(o)['name'][:20]) for o in viol[:6]))
        kb = w(0x13)
        post_kb = last['base_kb'] if last else None
        cmos_kb = (cm[0x15] | (cm[0x16] << 8)) if cm else None
        probs = []
        if kb not in (639, 640): probs.append('40:13 = %d' % kb)
        if post_kb is not None and kb != post_kb: probs.append('POST line says %d' % post_kb)
        if cmos_kb is not None and (kb + 1) & ~1 != cmos_kb: probs.append('CMOS 15/16 (installed) says %d' % cmos_kb)
        if rg and 'base KB' in rg.value and rg.value['base KB'] != kb: probs.append('regs says %d' % rg.value['base KB'])
        ck.ok('B05', 'base memory: 40:13 == POST line == regs, 639 or 640, and CMOS 15/16 holds the installed size', not probs, '%d KB in %s' % (kb, ', '.join(x for x, y in (('BDA', 1), ('POST', post_kb is not None), ('CMOS', cm is not None), ('regs', rg is not None)) if y)),
              'Atlas M9d2 / IBM', '; '.join(probs))
        eq = w(0x10)
        ncom = sum(1 for o in (0, 2, 4, 6) if w(o)); nlpt = sum(1 for o in (8, 10, 12) if w(o))
        mode = b[0x49]
        pr = []
        if ((eq >> 9) & 7) != ncom: pr.append('COM count %d vs %d non-zero ports' % ((eq >> 9) & 7, ncom))
        if ((eq >> 14) & 3) != nlpt: pr.append('LPT count %d vs %d' % ((eq >> 14) & 3, nlpt))
        if (mode == 7) != (((eq >> 4) & 3) == 3): pr.append('video bits %d vs mode %02X' % ((eq >> 4) & 3, mode))
        if cm and eq & 1:
            nflop = sum(1 for n in (cm[0x10] >> 4, cm[0x10] & 15) if n)
            if nflop != ((eq >> 6) & 3) + 1: pr.append('floppies %d (CMOS 10h) vs equipment %d' % (nflop, ((eq >> 6) & 3) + 1))
        ck.ok('B06', 'equipment word 40:10 agrees with port table, video mode and CMOS floppy types', not pr, 'word %04X: %d COM, %d LPT, mode %02X' % (eq, ncom, nlpt, mode), 'IBM map (INT 11h)', '; '.join(pr))
        pr = []
        if mode not in (2, 3, 7): pr.append('mode %02X is not a POST text mode' % mode)
        if w(0x63) != (0x3B4 if mode == 7 else 0x3D4): pr.append('CRTC port %04X for mode %02X' % (w(0x63), mode))
        if w(0x4A) != 80: pr.append('columns %d' % w(0x4A))
        ck.ok('B07', 'video: POST text mode (2/3/7), CRTC port and 80 columns match', not pr, 'mode %02X CRTC %04X' % (mode, w(0x63)), 'IBM map; F3 vid rules', '; '.join(pr))
        pr = []
        if w(0x80) != 0x1E or w(0x82) != 0x3E: pr.append('buffer start/end %04X/%04X (want 001E/003E)' % (w(0x80), w(0x82)))
        for nm, o in (('head', 0x1A), ('tail', 0x1C)):
            if not (0x1E <= w(o) <= 0x3C and w(o) % 2 == 0): pr.append('%s %04X out of ring' % (nm, w(o)))
        ck.ok('B08', 'keyboard buffer pointers inside the ring (start 1Eh, end 3Eh)', not pr, 'head %04X tail %04X' % (w(0x1A), w(0x1C)), 'Atlas rules_bda 80-83; IBM map', '; '.join(pr))
        ck.ok('B09', 'COM time-out counts 40:7C-7F == 01 (ser_init)', bytes(b[0x7C:0x80]) == b'\x01\x01\x01\x01', b[0x7C:0x80].hex(), 'serial.asm ser_init', b[0x7C:0x80].hex())
        if last and last['disk_mb'] is not None:
            ck.ok('B10', 'fixed disk count 40:75 >= 1 when POST reported a fixed disk', b[0x75] >= 1, '%d' % b[0x75], 'IBM map; int13.asm', '%d with "Hard disk 0: %d MB" (M18: "Fixed disk 0:") in POST' % (b[0x75], last['disk_mb']))
        else:
            ck.cnr('B10', 'fixed disk count 40:75 vs POST', 'POST reported no fixed disk (or no POST text): nothing to compare')
        if rg:
            v = rg.value; pr = []
            for nm, o in (('COM1', 0), ('COM2', 2), ('COM3', 4), ('COM4', 6), ('equipment', 0x10), ('base KB', 0x13)):
                if nm == 'equipment' and nm not in v: nm = 'equip flags'      # M18.1 relabel (AR-85 D266): the regs label of 40:10h
                if nm in v and v[nm] != w(o): pr.append('%s regs %04X vs dump %04X' % (nm, v[nm], w(o)))
            for nm, o in (('kbd flags', 0x17), ('video mode', 0x49), ('hard disks', 0x75)):
                nm = {'video mode': 'display mode', 'hard disks': 'disk count'}.get(nm, nm) if nm not in v else nm      # M18.1 labels of 40:49h, 40:75h
                if nm in v and v[nm] != b[o]: pr.append('%s regs %02X vs dump %02X' % (nm, v[nm], b[o]))
            for a_, b_ in (('equipment', 'equip flags'), ('video mode', 'display mode'), ('hard disks', 'disk count')):
                if (a_ in v) == (b_ in v): pr.append('regs has %s of the labels %r / %r (want exactly one)' % ('both' if a_ in v else 'neither', a_, b_))
            ck.ok('B11', 'two differently shaped reads agree: "regs" summary vs "db 40:0 100"', not pr, 'COM1-4, equipment, base KB, kbd flags, video mode, hard disks equal', 'monitor self-consistency', '; '.join(pr))
        else:
            ck.cnr('B11', 'regs vs dump cross-check', 'regs did not answer')
    # tick rate
    t1, t2 = results.get('ticks1'), results.get('ticks2')
    if t1 is not None and t2 is not None and t1.ok and t2.ok:
        v1 = struct.unpack('<I', t1.data)[0]; v2 = struct.unpack('<I', t2.data)[0]
        dt = t2.t_send - t1.t_send
        dtk = (v2 - v1) & 0xFFFFFFFF
        if dt < 6.0:
            ck.cnr('B12', 'timer tick rate 18.2065 Hz against the host clock', 'only %.1fs between the two reads (need 6s)' % dt)
        else:
            rate = dtk / dt
            ck.ok('B12', 'timer tick rate 18.2065 Hz against the host clock (+-3%)', abs(rate / 18.2065 - 1) <= 0.03, '%.3f Hz over %.1fs (%d ticks)' % (rate, dt, dtk), 'PIT 1193182/65536; IRQ0 path', '%.3f Hz over %.1fs (%d ticks)' % (rate, dt, dtk))
    else:
        ck.cnr('B12', 'timer tick rate 18.2065 Hz against the host clock', 'the two 40:6C reads did not both succeed')
    # ---- IVT
    iv = getd('ivt')
    if iv is None:
        for cid, t in (('V01', 'IVT population'), ('V02', 'core vectors non-null'), ('V03', 'vector segments'), ('V04', 'INT 41h'), ('V05', 'owned vectors without a service hold the default')):
            ck.cnr(cid, 'IVT: ' + t, 'IVT dump (db 0:0 400) not obtained')
    else:
        vec = [(struct.unpack('<H', iv[4 * i + 2:4 * i + 4])[0], struct.unpack('<H', iv[4 * i:4 * i + 2])[0]) for i in range(256)]
        ck.ok('V01', 'IVT: 256 vectors read', len(vec) == 256, '256', 'db 0:0 400')
        core = list(range(0x00, 0x20)) + list(range(0x70, 0x78))
        core = [i for i in core if i != 0x1F]
        nul = [i for i in core if vec[i] == (0, 0)]
        ck.ok('V02', 'IVT: vectors 00-1E and 70-77 are non-null', not nul, 'all set', 'IBM map; install_vectors', 'null: %s' % ' '.join('%02X' % i for i in nul))
        badseg = []
        for i in core + [0x40, 0x46]:
            s = vec[i][0]
            if s == 0xF000 or 0xC000 <= s <= 0xEFFF: continue
            if i in (0x41, 0x46) and s == PRIV_SEG: continue
            badseg.append('%02X=%04X:%04X' % (i, vec[i][0], vec[i][1]))
        ck.ok('V03', 'IVT: BIOS vectors point into the ROM (F000) or an option ROM (C000-EFFF)', not badseg, 'all in F000 or option ROM space', 'IBM map', 'elsewhere: %s' % ' '.join(badseg[:8]))
        if last and last['disk_mb'] is not None:
            ck.ok('V04', 'IVT: INT 41h -> %04X:0040 (fixed-disk parameter table in the private block) when a disk answered' % PRIV_SEG, vec[0x41] == (PRIV_SEG, 0x40), '%04X:%04X' % vec[0x41], 'priv.inc T41', '%04X:%04X' % vec[0x41])
        else:
            ck.cnr('V04', 'IVT: INT 41h -> private block', 'no fixed disk in POST: INT 41h not defined')
        ff54 = getd('stub_%04x' % V05_PRTSC_ENTRY)          # M17 B2-04: the INT 05h expectation is derived from the live ROM's bytes at F000:FF54 (read with the R03 stubs)
        ok5, det5, why5 = v05_owned_defaults(vec, ff54)
        if ff54 is None:
            ck.cnr('V05', 'IVT (M12/D51, M17 B2-04): every Atlas-owned vector of 00h-77h holds its expected value', 'F000:%04X not read (stub_%04x missing or failed): INT 05h cannot be judged; the rest: %s' % (V05_PRTSC_ENTRY, V05_PRTSC_ENTRY, why5))
        else:
          ck.ok('V05', 'IVT (M12/D51, M17 B2-04): 05h holds the Print Screen handler F000:FF54 jumps to (the default when FF54 is an IRET); every other Atlas-owned vector of 00h-77h without a service of its own holds the one default handler in F000, or an option-ROM hook (C000-DFFF), or (40h/42h) a relocated F000 service; 78h-FFh are not Atlas-owned (IBM AT: available / BASIC / user, 0300h-03FFh = POST stack) and are not judged',
              ok5, det5, 'post.asm IVT fill; tools/f3/ibm_maps.py IBM_IVT; docs/M12-ivt.md', why5)
    # ---- CMOS
    if cm is None:
        for cid, t in (('C01', 'CMOS checksum 2E/2F'), ('C02', 'Atlas range'), ('C03', 'diagnostic / battery'), ('C04', 'time registers'), ('C05', 'memory bytes'), ('C06', 'RTC registers A/B')):
            ck.cnr(cid, 'CMOS: ' + t, 'CMOS dump not obtained')
    else:
        s1 = sum(cm[0x10:0x2E]) & 0xFFFF; st = (cm[0x2E] << 8) | cm[0x2F]
        ck.ok('C01', 'CMOS checksum 2Eh/2Fh (big-endian) == sum of 10h-2Dh', s1 == st, '%04X' % st, 'cmos.asm cmos_sums; IBM map', 'sum %04X stored %04X' % (s1, st))
        s2 = sum(cm[0x38:0x3E]) & 0xFFFF; st2 = (cm[0x3E] << 8) | cm[0x3F]
        ck.ok('C02', 'Atlas range: signature 38h == A2h (bits 4-3 are settings), checksum 3Eh/3Fh == sum of 38h-3Dh, serial rate index (3Ch bits 2-0) <= 5', cm[0x38] & 0xE7 == 0xA2 and s2 == st2 and cm[0x3C] & 7 <= 5,
              'sig %02X sum %04X rate idx %d' % (cm[0x38], st2, cm[0x3C] & 7), 'cmos.asm header; M7', 'sig %02X, sum %04X vs stored %04X, rate idx %d' % (cm[0x38], s2, st2, cm[0x3C] & 7))
        ck.ok('C03', 'CMOS diagnostic byte 0Eh == 00 and RTC battery bit (0Dh bit 7) set', cm[0x0E] == 0 and cm[0x0D] & 0x80, '0E=%02X 0D=%02X' % (cm[0x0E], cm[0x0D]), 'IBM map (diag status)', '0E=%02X 0D=%02X' % (cm[0x0E], cm[0x0D]))
        tp = []
        if not bcd_ok(cm[0], 0, 59): tp.append('sec %02X' % cm[0])
        if not bcd_ok(cm[2], 0, 59): tp.append('min %02X' % cm[2])
        if not bcd_ok(cm[4], 0, 23): tp.append('hour %02X' % cm[4])
        if not bcd_ok(cm[6], 1, 7): tp.append('weekday %02X' % cm[6])
        if not bcd_ok(cm[7], 1, 31): tp.append('day %02X' % cm[7])
        if not bcd_ok(cm[8], 1, 12): tp.append('month %02X' % cm[8])
        if not bcd_ok(cm[9], 0, 99): tp.append('year %02X' % cm[9])
        if cm[0x32] != 0x20 and cm[0x32] != 0x19: tp.append('century %02X' % cm[0x32])
        ck.ok('C04', 'CMOS time/date registers are valid BCD (weekday 1-7, century 19/20)', not tp, '%02X:%02X:%02X %02X-%02X-%02X%02X' % (cm[4], cm[2], cm[0], cm[0x32], cm[9], cm[8], cm[7]), 'IBM map; M9d F3', ' '.join(tp))
        pr = []
        ext_cfg = cm[0x17] | (cm[0x18] << 8); ext_found = cm[0x30] | (cm[0x31] << 8)
        if last and last['ext_kb'] is not None:
            want = min(last['ext_kb'], 0x3C00)
            if ext_found != want: pr.append('30/31 = %d, POST sized %d' % (ext_found, last['ext_kb']))
            if ext_cfg != want: pr.append('17/18 = %d, POST sized %d' % (ext_cfg, last['ext_kb']))
        if b is not None and (cm[0x15] | (cm[0x16] << 8)) != ((b[0x13] | (b[0x14] << 8)) + 1) & ~1: pr.append('15/16 is not the installed size (40:13 rounded up to even)')
        ck.ok('C05', 'CMOS memory bytes: 17/18 and 30/31 == POST "Extended memory (sized)", 15/16 == installed size', not pr and last is not None, 'ext %d KB base %d KB' % (ext_found, cm[0x15] | (cm[0x16] << 8)),
              'cmos.asm; RULES_CMOS 14-18', '; '.join(pr) if pr else 'no POST record to compare with')
        pr = []
        if (cm[0x0A] & 0x70) != 0x20: pr.append('reg A divider %02X' % cm[0x0A])
        if cm[0x0B] & 0x06 != 0x02 or cm[0x0B] & 0x60: pr.append('reg B %02X (want 24h, BCD, no alarm/periodic IRQ)' % cm[0x0B])
        ck.ok('C06', 'RTC register A divider 32.768 kHz, register B = 24-hour BCD with no alarm/periodic interrupts', not pr, 'A=%02X B=%02X' % (cm[0x0A], cm[0x0B]), 'RULES_CMOS 0B; cmos.asm rtc init', '; '.join(pr))
    # ---- private block
    if pv is None:
        for cid, t in (('Q01', 'header ATLP'), ('Q02', 'reserved tail zero'), ('Q03', 'regs agree'), ('Q04', 'POST records agree'), ('Q05', 'FPU flag vs equipment')):
            ck.cnr(cid, 'private block 9FC0: ' + t, 'dump of %04X:0000 400 not obtained' % PRIV_SEG)
    else:
        comp = bytes(x ^ 0xFF for x in pv[0:4])
        ck.ok('Q01', 'private block header: "ATLP" at 0 and its bitwise complement at 4', pv[0:4] == b'ATLP' and pv[4:8] == comp, pv[0:8].hex(), 'post.asm lines 623-627; priv.inc', pv[0:8].hex())
        resv = PRIV.get('PRIV_RESV', 0x140)
        nz = [o for o in range(resv, 0x400) if pv[o]]
        ck.ok('Q02', 'private block %03Xh-3FFh (reserved, from the priv.inc layout header) is zero' % resv, not nz, 'zero', 'priv.inc', 'non-zero at %s' % ' '.join('%03X=%02X' % (o, pv[o]) for o in nz[:6]))
        if rg:
            v = rg.value; pr = []
            for nm, key in (('warm flag (private block)', 'WARM_FLG'), ('POST mirror (private block)', 'SER_MIR'), ('console redirect (private block)', 'CON_RED')):
                if nm in v and key in PRIV and v[nm] != pv[PRIV[key]]: pr.append('%s regs %02X vs dump %02X' % (nm, v[nm], pv[PRIV[key]]))
            ck.ok('Q03', 'regs private-block fields == the same bytes in the 9FC0 dump', not pr, 'warm flag, POST mirror, console redirect equal', 'serial.asm bda_tab / priv.inc', '; '.join(pr))
        else:
            ck.cnr('Q03', 'regs private-block fields == dump', 'regs did not answer')
        pr = []; cmp_n = 0
        if last:
            if last['a20'] is not None and 'A20_RES' in PRIV:
                cmp_n += 1
                exp = 0 if 'closed' in last['a20'] and 'verified' in last['a20'] else None
                if exp is not None and pv[PRIV['A20_RES']] != exp: pr.append('A20_RES %d vs POST "%s"' % (pv[PRIV['A20_RES']], last['a20']))
            if last['sysflag'] is not None and 'SYSF_REC' in PRIV:
                cmp_n += 1
                exp = 1 if last['sysflag'].startswith('held') else 2
                if pv[PRIV['SYSF_REC']] != exp: pr.append('SYSF_REC %d vs POST "%s"' % (pv[PRIV['SYSF_REC']], last['sysflag']))
            if 'OPT_WD' in PRIV:
                cmp_n += 1
                if (pv[PRIV['OPT_WD']] != 0) != last['optwd']: pr.append('OPT_WD %d vs POST option-ROM watchdog line %s' % (pv[PRIV['OPT_WD']], last['optwd']))
            if 'HD_PRES' in PRIV and last['disk_mb'] is not None:
                cmp_n += 1
                if pv[PRIV['HD_PRES']] != 1: pr.append('HD_PRES %d vs POST fixed disk' % pv[PRIV['HD_PRES']])
        if not last or not cmp_n:
            ck.cnr('Q04', 'private-block evidence bytes agree with the POST lines', 'no POST record / no comparable line')
        else:
            ck.ok('Q04', 'private-block evidence bytes (A20_RES, SYSF_REC, OPT_WD, HD_PRES) agree with the POST lines', not pr, '%d comparisons' % cmp_n, 'priv.inc; m9b.asm', '; '.join(pr))
        if b is not None and 'FPU_FLG' in PRIV:
            ck.ok('Q05', 'private FPU flag == equipment word bit 1 (80287 answer)', pv[PRIV['FPU_FLG']] == ((b[0x10] >> 1) & 1), 'FPU flag %d' % pv[PRIV['FPU_FLG']], 'priv.inc FPU_FLG', 'FPU_FLG %d vs equipment bit1 %d' % (pv[PRIV['FPU_FLG']], (b[0x10] >> 1) & 1))
        else:
            ck.cnr('Q05', 'private FPU flag == equipment bit 1', 'BDA dump or FPU_FLG offset not available')
    # ---- ROM
    rt = getd('rom_tail')
    if rt is None:
        ck.cnr('R01', 'ROM reset vector F000:FFF0', 'dump not obtained'); ck.cnr('R02', 'ROM date / model byte', 'dump not obtained')
    else:
        ck.ok('R01', 'ROM F000:FFF0 is a far JMP (EA) into segment F000', rt[0] == 0xEA and rt[3:5] == b'\x00\xf0', rt[:5].hex(), 'AT reset-vector convention', rt[:5].hex())
        date = rt[5:13].decode('latin1')
        ck.ok('R02', 'ROM F000:FFF5 date is MM/DD/YY text and F000:FFFE model byte == FCh (AT)', re.match(r'^\d\d/\d\d/\d\d$', date) is not None and rt[14] == 0xFC, 'date %s model %02X' % (date, rt[14]), 'IBM AT model byte', 'date %r model %02X' % (date, rt[14]))
    check_r03(ck, results, args)
    # ---- I/O reads
    for cid, port, nm, test in extra['port_tests']:
        r = results.get('in_%04x' % port)
        if r is None or not r.ok:
            ck.cnr(cid, nm, 'read of port %04X failed' % port)
        else:
            okc, detail, basis = test(r.value)
            ck.ok(cid, nm, okc, detail, basis, detail)
    return


def check_r03(ck, results, args):
    """M15 L0 (tightened, review M-1): each ENTRY stub starts with E9 (near JMP), each IRET address holds CFh; with --rom-image the dumped bytes equal the image's.
    A wrong byte is a FAIL even when other dumps are missing; missing dumps with nothing wrong are COULD-NOT-RUN."""
    title = 'fixed F000 entry stubs (%d, from src/core/entries.asm) start with E9 and the IRET addresses (%s) hold CFh' % (len(ENTRY_STUBS) - len(R03_IRET), ' '.join('%04X' % a for a in R03_IRET))
    if _FIXED_PROB or not ENTRY_STUBS: ck.cnr('R03', title, 'entries.asm inventory refused: %s' % ('; '.join(_FIXED_PROB) or 'empty')); return
    img = None
    if getattr(args, 'rom_image', None):
        try: img = pathlib.Path(args.rom_image).read_bytes()
        except OSError as e: ck.cnr('R03', title, 'cannot read %s: %s' % (args.rom_image, e)); return
        if len(img) != 0x10000: ck.cnr('R03', title, '%s is %d bytes, not the 64 KB COMBINED image' % (args.rom_image, len(img))); return
    dumps = {}
    for a in ENTRY_STUBS:
        r = results.get('stub_%04x' % a)
        dumps[a] = bytes(r.data) if r is not None and r.ok and r.data else None
    prob, miss = fixedmap.r03_problems(dumps, FIXED_INV, img)
    # merge of m15/candidate-001 (tooling, review M-1): each ENTRY stub's E9 target must also lie outside the stub itself (judge_stubs; E9 FF FF jumps into itself)
    prob = prob + [x for x in judge_stubs([(a, d) for a, d in dumps.items() if d is not None and FIXED_INV[a]['kind'] != 'IRET']) if x not in prob]
    if prob: ck.ok('R03', title, False, '', 'src/core/entries.asm; docs/M15-L0-CONTRACT.md', '; '.join(prob)); return
    if miss: ck.cnr('R03', title, '%d of %d stub reads missing (%s)' % (len(miss), len(ENTRY_STUBS), ' '.join('%04X' % a for a in miss))); return
    ck.ok('R03', title, True, '%d stubs%s' % (len(ENTRY_STUBS), ', equal to the image' if img is not None else ''), 'src/core/entries.asm; docs/M15-L0-CONTRACT.md')


def r03_from_parsed(path, args):
    """M15 L0: re-judge R03 from a recorded session (its parsed.json monitor answers), so the tightened check can be driven on old bench logs. -> exit code"""
    d = json.loads(pathlib.Path(path).read_text())
    results = {}
    for k, v in (d.get('monitor') or {}).items():
        if isinstance(v, dict) and str(v.get('id', k)).startswith('stub_'):
            r = CmdResult(v.get('id', k), v.get('cmd', ''), 'dump', 3); r.ok = bool(v.get('ok')); r.data = bytes.fromhex(v['data_hex']) if v.get('data_hex') else None; results[r.id] = r
    ck = Checks(); check_r03(ck, results, args)
    c = [x for x in ck.items if x['id'] == 'R03'][0]
    print('R03 %s | %s%s' % (c['status'], c['title'], ('  -- ' + c['detail']) if c['detail'] else ''))
    return {PASS: 0, FAIL: 1}.get(c['status'], 2)


def port_tests(com1):
    def t64(v): return ((v & 0xC3) == 0 and bool(v & 4)), '8042 status %02X (want IBF=0 OBF=0 no error bits, SYS=1)' % v, 'IBM AT 8042; iron 1Ch'
    def t21(v): return (not v & 1), 'PIC1 mask %02X (IRQ0 timer unmasked)' % v, 'IRQ0 must run for 18.2 Hz ticks'
    def tmask2(v): return True, 'PIC2 mask %02X (recorded; compared only against golden)' % v, 'golden'
    def t61(v): return True, 'port 61h %02X (recorded; compared only against golden)' % v, 'golden'
    def lcr(v): return v == 3, 'COM1 LCR %02X (want 03 = 8N1, DLAB off)' % v, 'serial.asm ser_init'
    def mcr(v): return (v & 3) == 3, 'COM1 MCR %02X (DTR+RTS asserted)' % v, 'serial.asm ser_init'
    def ier(v): return v == 0, 'COM1 IER %02X (no UART interrupts)' % v, 'serial.asm ser_init'
    def lsr(v): return (v & 0x9E) == 0, 'COM1 LSR %02X (no overrun / parity / framing / break / FIFO error bits; THRE and TEMT are NOT asserted: the monitor has just been transmitting, so they are legitimately 0)' % v, 'serial.asm; 16550 LSR'
    return [('I01', 0x64, 'port 64h 8042 status: no stuck byte, no error, system flag set', t64), ('I02', 0x21, 'port 21h PIC1 mask: timer IRQ unmasked', t21),
            ('I03', 0xA1, 'port A1h PIC2 mask (recorded)', tmask2), ('I04', 0x61, 'port 61h system control B (recorded)', t61),
            ('I05', com1 + 3, 'COM1 line control = 03 (8N1)', lcr), ('I06', com1 + 4, 'COM1 modem control has DTR+RTS', mcr),
            ('I07', com1 + 1, 'COM1 interrupt enable = 0', ier), ('I08', com1 + 5, 'COM1 line status: no error bits', lsr)]


# --------------------------------------------------------------------------------------------------------------------------------------------------
# golden files
BDA_VOLATILE = set(range(0x6C, 0x71)) | {0x3F, 0x40}
CMOS_VOLATILE = set(range(0x00, 0x0A)) | {0x0A, 0x0C} | set(range(0x40, 0x50)) | {0x4A, 0x4C}
PRIV_VOLATILE = {0x53} | set(range(0x58, 0x5C))


def golden_name(stamp, target):
    return '%s__%s.json' % (stamp_slug(stamp), re.sub(r'[^A-Za-z0-9._-]+', '_', target))


def build_golden(results, recs, args):
    g = {'tool': TOOL_VERSION, 'stamp': recs[-1]['stamp'], 'target': args.target, 'created': datetime.datetime.now().isoformat(timespec='seconds'),
         'volatile': {'bda': sorted(BDA_VOLATILE), 'cmos': sorted(CMOS_VOLATILE), 'priv': sorted(PRIV_VOLATILE)},
         'note': 'Frozen on request (--freeze-golden) from a run with zero FAIL and zero COULD-NOT-RUN. Volatile offsets are masked on compare.'}
    for k in ('bda', 'ivt', 'cmos', 'priv', 'rom_tail'):
        r = results.get(k)
        g[k] = r.data.hex() if r is not None and r.ok else None
    g['ports'] = {('%04x' % p): results['in_%04x' % p].value for p in [x[1] for x in args._port_tests] if ('in_%04x' % p) in results and results['in_%04x' % p].ok}
    last = recs[-1]
    g['post_lines'] = [re.sub(r'\s+$', '', l['text']) for l in last['lines'] if l['kind'] not in ('mon_hs', 'mon_banner', 'boot')]
    return g


def compare_golden(ck, g, results, recs, args):
    def cmp_bytes(cid, name, key, vol):
        r = results.get(key)
        if g.get(key) is None: ck.cnr(cid, 'golden %s' % name, 'golden file has no %s' % key); return
        if r is None or not r.ok: ck.cnr(cid, 'golden %s' % name, 'this run has no %s' % key); return
        want = bytes.fromhex(g[key]); got = r.data
        diff = [i for i in range(min(len(want), len(got))) if want[i] != got[i] and i not in vol] if len(want) == len(got) else None
        if diff is None: ck.add(cid, 'matches golden: %s' % name, FAIL, 'length %d vs golden %d' % (len(got), len(want)), 'golden')
        else: ck.ok(cid, 'matches golden: %s (volatile bytes masked)' % name, not diff, '%d bytes equal' % len(got), 'golden',
                    '%d differ: %s' % (len(diff), ' '.join('%X:%02X->%02X' % (i, want[i], got[i]) for i in diff[:10])))
    cmp_bytes('G01', 'BDA 40:00-FF', 'bda', set(g['volatile']['bda']))
    cmp_bytes('G02', 'vector table 0:0-3FF', 'ivt', set())
    cmp_bytes('G03', 'CMOS 00-7F', 'cmos', set(g['volatile']['cmos']))
    cmp_bytes('G04', 'private block 9FC0:0000-03FF', 'priv', set(g['volatile']['priv']))
    cmp_bytes('G05', 'ROM tail F000:FFF0-FFFF', 'rom_tail', set())
    pd = [(p, v) for p, v in g.get('ports', {}).items() if ('in_' + p) in results and results['in_' + p].ok and results['in_' + p].value != v]
    ck.ok('G06', 'matches golden: I/O port reads', not pd, '%d ports equal' % len(g.get('ports', {})), 'golden', 'differ: %s' % ' '.join('%s %02X->%02X' % (p, v, results['in_' + p].value) for p, v in pd))
    cur = [re.sub(r'\s+$', '', l['text']) for l in recs[-1]['lines'] if l['kind'] not in ('mon_hs', 'mon_banner', 'boot')]
    ck.ok('G07', 'matches golden: POST text (all lines, exact)', cur == g['post_lines'], '%d lines equal' % len(cur), 'golden',
          'differs: golden %d lines, now %d; first difference %r' % (len(g['post_lines']), len(cur), next(((a, b) for a, b in zip(g['post_lines'], cur) if a != b), ('(length)', ''))))


# --------------------------------------------------------------------------------------------------------------------------------------------------
# write tests (only with --allow-write)
SCRATCH_SEG, SCRATCH_OFF = 0x0000, 0x8F00     # conventional RAM above the monitor stack (0000:6F00 down) and below the HMA, inside the area `load` may use; DOS is not loaded yet
def write_tests(mon, ck, args, recs):
    last = recs[-1] if recs else None
    r = mon.run('w1_orig', 'db 0:8f00 4', 'dump', 4, args.retries, args.link_paced)
    if not r.ok:
        ck.cnr('W1', 'scratch RAM write/read-back/restore at 0000:8F00', 'could not read the original 4 bytes (%s)' % r.why); orig = None
    else:
        orig = r.data
        a = mon.run('w1_w', 'eb 0:8f00 a5 5a c3 3c', 'echo', 0, 0, args.link_paced)
        b = mon.run('w1_r', 'db 0:8f00 4', 'dump', 4, args.retries, args.link_paced)
        rest = mon.run('w1_restore', 'eb 0:8f00 %s' % ' '.join('%02x' % x for x in orig), 'echo', 0, 0, args.link_paced)
        c = mon.run('w1_v', 'db 0:8f00 4', 'dump', 4, args.retries, args.link_paced)
        okc = a.ok and b.ok and c.ok and rest.ok and b.data == bytes([0xA5, 0x5A, 0xC3, 0x3C]) and c.data == orig
        ck.ok('W1', 'scratch RAM 0000:8F00 (4 bytes): write A5 5A C3 3C, read back, restore the original, verify', okc, 'written value read back, original %s restored' % orig.hex(), 'monitor eb/db',
              'write ok=%s readback=%s restored=%s' % (a.ok, b.data.hex() if b.ok else '?', c.data.hex() if c.ok else '?'))
    # W2: A20 + first byte above 1 MB, only when it is parity-safe (write before any read) and the ROM says extended memory was initialised
    if last and (last['extinit_kb'] or args.force_ext) and last['ext_kb']:
        steps = []
        def ex(cid, cmd, kind='echo', size=0, retries=0):
            rr = mon.run(cid, cmd, kind, size, retries, args.link_paced); steps.append(rr); return rr
        v0 = ex('w2_vec0', 'db 0:0 4', 'dump', 4, args.retries)
        ex('w2_cmd', 'o 64 d1'); ex('w2_open', 'o 60 df')
        ex('w2_wr', 'eb ffff:10 a5 5a')           # 100000h: write first (RAMBANK parity), then read
        hi = ex('w2_hi', 'db ffff:10 2', 'dump', 2, args.retries)
        v1 = ex('w2_vec0b', 'db 0:0 4', 'dump', 4, args.retries)
        ex('w2_zero', 'eb ffff:10 00 00')         # POST wrote zeros there (F1): put zeros back
        ex('w2_cmd2', 'o 64 d1'); ex('w2_close', 'o 60 dd')
        ex('w2_wrap', 'db ffff:10 2', 'dump', 2, args.retries)
        st = ex('w2_st', 'i 64', 'in', 0x64, args.retries)
        wrap = steps[-2]
        good = all(s.ok for s in steps)
        a20_works = good and hi.data == b'\xa5\x5a' and v0.data == v1.data
        closed = good and wrap.data == v0.data[0:2] if good else False
        ck.ok('W2', 'A20 opened through the 8042 (D1/DF), 100000h written A5 5A and read back, vector 0 unchanged, zeros restored, A20 closed (DD) and wrap seen again',
              a20_works and closed, 'A20 opens and closes; byte above 1 MB holds A5 5A; restored to 00 00 (what the F1 init wrote)', 'monitor o/eb/db; 8042 D1/DF/DD',
              'all steps ok=%s; high=%s vec0 %s->%s; after close ffff:10 reads %s (vector0 low word %s)' % (good, hi.data.hex() if hi.ok else '?', v0.data.hex() if v0.ok else '?', v1.data.hex() if v1.ok else '?',
                                                                                                           wrap.data.hex() if wrap.ok else '?', v0.data[:2].hex() if v0.ok else '?'))
    else:
        ck.cnr('W2', 'A20 / extended memory write test', 'skipped for safety: POST did not print "Extended memory initialised" (a read of unwritten RAMBANK memory can raise IOCHK); --force-ext overrides')
    o = mon.run('w3', 'o 80 5a', 'echo', 0, 0, args.link_paced)
    ck.ok('W3', 'port 80h write (POST code latch) echoed "out 0080 <= 5A": monitor output-port path', o.ok and o.output[:1] == ['out 0080 <= 5A'], 'echoed', 'serial.asm mout', repr(o.output[:2]))


# --------------------------------------------------------------------------------------------------------------------------------------------------
# the run
def session_dirname(root, stamp):
    base = '%s-%s' % (datetime.date.today().isoformat(), stamp_slug(stamp))
    d = root / base; n = 2
    while d.exists():
        d = root / ('%s-%d' % (base, n)); n += 1
    return d


def run_suite(args, ep, clk, out_root, quiet=False, announce=True):
    """Returns (exit_code, run_dir, summary dict)."""
    say = (lambda *a: None) if quiet else (lambda *a: print(*a, flush=True))
    link = Link(ep, clk)
    ck = Checks(); timings = {}
    ibm_bda, ibm_cmos = load_ibm_maps()
    args.link_paced = getattr(ep, 'paced', True)
    args._port_tests = port_tests(args.com1_base)
    # ---- phase 1: capture the POST mirror from the next reset
    if announce:
        say('Opened %s. %s' % (getattr(ep, 'name', '?'), 'Listening only (--post-only).' if args.post_only else 'Waiting for the POST banner; the handshake is sent only after the banner appears.'))
        say('Power-cycle or reset the machine now (waiting up to %ds)...' % args.wait)
    t_start = clk.now(); banner_seen = False; hs_last = -1.0; mon = None; in_monitor = False; hs_stop = False
    t_banner = None; tdel = None
    mon_log = []
    banner_rx = POST_PATTERNS[0][1]; del_rx = [rx for k, rx in POST_PATTERNS if k == 'del'][0]
    while clk.now() - t_start < args.wait:
        link.pump(0.05)
        now = clk.now()
        if not banner_seen and (any(banner_rx.search(t) for _, t in link.lines[-3:]) or banner_rx.search(link._cur.decode('latin1'))):
            banner_seen = True; t_banner = now
            say('[%.1fs] POST banner seen' % (now - t_start))
        tail = link.raw_rx()[-400:]
        if b'Serial monitor: handshake' in tail or b'Atlas monitor' in tail: hs_stop = True      # stop sending the moment the ROM answers: every further byte is echoed into its line buffer
        if not args.post_only and not hs_stop and (banner_seen or args.handshake_from_start) and now - hs_last > 0.05:
            link.send(HS); hs_last = now
        if tdel is None and any(del_rx.search(t) for _, t in link.lines[-3:]): tdel = now
        if not args.post_only and b'(help for commands)' + CRLF_PROMPT in tail:
            in_monitor = True; break
        if tdel is not None:
            if args.post_only and link.rx and now - link.rx[-1][0] > args.idle and now - tdel > 2.0: break
            if not args.post_only and now - tdel > args.window: break
    post_lines = [l for l in link.lines]
    recs = parse_post(post_lines)
    timings['wait_for_banner_s'] = (t_banner - t_start) if t_banner else None
    results = {}
    mon_ok = False
    # ---- phase 2: the monitor
    if not args.post_only:
        if not in_monitor:
            ck.cnr('M01', 'break-in with "ATLAS!" reached the monitor prompt', 'no "Atlas monitor" banner within the window (ROM built without -DATLAS_MONITOR? Setup: Monitor = Off? COM1 absent? handshake sent %s)' % ('after the banner' if banner_seen else 'never: no banner'), 'serial.asm mon_window')
        else:
            ck.add('M01', 'break-in with "ATLAS!" reached the monitor prompt', PASS, 'monitor banner seen %.2fs after the POST banner' % (clk.now() - t_banner), 'serial.asm mon_window')
            mon = Monitor(link, mon_log)
            ok, tries = mon.sync()
            ck.ok('M02', 'monitor prompt synchronised (an empty line answers exactly CR LF "> ")', ok, 'after %d attempt(s)' % tries, 'serial.asm', 'no clean prompt after %d attempts' % tries)
            if ok:
                cmds = list(READONLY)
                for p, nm in [(x[1], x[2]) for x in args._port_tests]:
                    cmds.append(('in_%04x' % p, 'i %x' % p, 'in', p))
                if args.rom_dump:
                    for i in range(4): cmds.append(('rom_%d' % i, 'db f000:%x 4000' % (i * 0x4000), 'dump', 0x4000))
                for cid, cmd, kind, size in cmds:
                    results[cid] = mon.run(cid, cmd, kind, size, args.retries, args.link_paced)
                    say('  %-10s %-18s %s' % (cid, cmd, 'ok' if results[cid].ok else 'FAILED: ' + results[cid].why))
                # pad so the two tick reads are at least tick_window apart, then read again
                t1 = results['ticks1'].t_send if 'ticks1' in results else clk.now()
                if args.allow_write:
                    write_tests(mon, ck, args, recs)
                pad = args.tick_window - (clk.now() - t1)
                if pad > 0: clk.sleep(pad)
                results['ticks2'] = mon.run('ticks2', 'db 0:46c 4', 'dump', 4, args.retries, args.link_paced)
                mon_ok = True
                if args.no_boot:
                    say('--no-boot: leaving the machine in the monitor.')
                else:
                    link.send(b'boot\r'); clk.sleep(0.3)
                    t_b = clk.now()
                    while clk.now() - t_b < args.after_boot: link.pump(0.05)
    # ---- checks
    if recs: checks_post(ck, recs, args, args.link_paced, timings)
    else: ck.cnr('P00', 'a POST record was captured', 'no "Atlas 286" banner line in %d captured line(s)' % len(link.lines))
    if mon_ok:
        extra = {'port_tests': args._port_tests}
        checks_monitor(ck, results, recs, args, ibm_bda, ibm_cmos, extra)
        checks_rom_sum(ck, results, args)
        checks_rom_crc(ck, results, args)    # M12-CRC
        if args.rom_image and args.rom_dump:
            checks_rom_image(ck, results, args)
    # ---- golden
    gdir = pathlib.Path(args.golden_dir)
    gpath = gdir / golden_name(recs[-1]['stamp'], args.target) if recs else None
    golden_status = 'n/a'
    if mon_ok and recs:
        if gpath.exists():
            try:
                g = json.loads(gpath.read_text())
                compare_golden(ck, g, results, recs, args); golden_status = 'compared with %s' % gpath
            except (OSError, ValueError, KeyError) as e:
                ck.cnr('G00', 'golden file readable', 'could not load %s: %s' % (gpath, e)); golden_status = 'unreadable'
        else:
            golden_status = 'no golden for this stamp + target (%s); not compared' % gpath.name
            ck.note('G00', golden_status + '. Freeze one with --freeze-golden after a fully green run.')
    refusal = not recs or not any(l['kind'] != 'other' for r in recs for l in r['lines'])
    code = 2 if refusal else ck.exit_code()
    # ---- freeze
    frozen = None
    if args.freeze_golden:
        if refusal or code != 0 or not mon_ok:
            say('--freeze-golden REFUSED: needs a run with zero FAIL, zero COULD-NOT-RUN and the monitor checks done (this run exits %d).' % code)
        elif gpath.exists() and not args.replace_golden:
            say('--freeze-golden REFUSED: %s exists. Review it, then use --replace-golden (the old file is kept under golden/history/).' % gpath)
        else:
            gdir.mkdir(parents=True, exist_ok=True)
            if gpath.exists():
                (gdir / 'history').mkdir(exist_ok=True)
                gpath.replace(gdir / 'history' / (gpath.stem + '.' + datetime.datetime.now().strftime('%Y%m%d-%H%M%S') + '.json'))
            gpath.write_text(json.dumps(build_golden(results, recs, args), indent=1)); frozen = str(gpath)
            say('golden FROZEN (explicit request): %s' % frozen)
    # ---- save
    run_dir = None
    if not args.no_save:
        stamp = recs[-1]['stamp'] if recs else 'nostamp'
        run_dir = session_dirname(pathlib.Path(out_root), stamp); run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / 'serial-rx.bin').write_bytes(link.raw_rx())
        (run_dir / 'serial-tx.bin').write_bytes(b''.join(d for _, d in link.tx))
        with open(run_dir / 'capture.log', 'w', encoding='latin1') as f:
            f.write('==== rs232-suite %s on %s at %s, %d baud 8N1, target=%s\n' % (TOOL_VERSION, getattr(ep, 'name', '?'), clk.wall().isoformat(timespec='seconds'), args.baud, args.target))
            for t, text in link.lines:
                f.write('[%s] %s\n' % ((clk.wall().replace(hour=0, minute=0, second=0, microsecond=0) + datetime.timedelta(seconds=t - link.t0)).strftime('%H:%M:%S.%f')[:-3], text))
        with open(run_dir / 'monitor-transcript.txt', 'w', encoding='latin1') as f:
            for t, cmd, raw in mon_log:
                f.write('==== t=%.3f send: %s\n%s\n' % (t - link.t0, cmd, raw.decode('latin1').replace('\r\n', '\n')))
        summary = {'tool': TOOL_VERSION, 'argv': sys.argv[1:], 'port': getattr(ep, 'name', '?'), 'target': args.target, 'host_time': clk.wall().isoformat(timespec='seconds'),
                   'exit_code': code, 'refusal': refusal, 'pass': ck.count(PASS), 'fail': ck.count(FAIL), 'could_not_run': ck.count(CNR), 'golden': golden_status, 'golden_frozen': frozen,
                   'post_records': [{k: v for k, v in r.items() if k != 'lines'} | {'lines': [{'t': round(l['t'] - link.t0, 3), 'text': l['text'], 'kind': l['kind']} for l in r['lines']]} for r in recs],
                   'timings': timings, 'monitor': {k: v.to_json() for k, v in results.items()}, 'checks': ck.items, 'not_applicable': ck.na,
                   'sources': {'monitor_commands': CMD_SRC, 'private_block': PRIV_SRC}}
        (run_dir / 'parsed.json').write_text(json.dumps(summary, indent=1, default=str))
        (run_dir / 'report.md').write_text(render_report(summary))
    # ---- console
    say('')
    for c in ck.items:
        say('%-14s %-5s %s%s' % (c['status'], c['id'], c['title'], ('  -- ' + c['detail']) if c['status'] != PASS and c['detail'] else ''))
    for n in ck.na: say('%-14s %-5s %s' % ('not applicable', n['id'], n['note']))
    if refusal: say('REFUSED: no parsed POST lines. A run that saw nothing is not a pass.')
    say('\nresult: %d PASS, %d FAIL, %d COULD-NOT-RUN -> exit %d%s' % (ck.count(PASS), ck.count(FAIL), ck.count(CNR), code, ('   saved: ' + str(run_dir)) if run_dir else ''))
    return code, run_dir, ck


def checks_rom_sum(ck, results, args):
    """M11. The ROM's own `sum` (plain 16-bit sum of the 65,536 bytes it sees at F000:0000-FFFF = the whole COMBINED image) against the same sum computed here from the built image
    file.  Read-only on the machine.  No --rom-image: COULD-NOT-RUN (never a pass).  It does not compare with a programmer's checksum screen (docs/SERIAL-TEST.md says how U41/U40/COMBINED sums relate)."""
    title = 'ROM byte sum from the monitor `sum` equals the sum of the built COMBINED image'
    r = results.get('rom_sum')
    if r is None or not r.ok:
        ck.cnr('R05', title, 'the `sum` command did not answer: %s' % (r.why if r else 'not run'), 'serial.asm c_sum'); return
    ck.add('S01', 'monitor `sum` answers a well-formed 16-bit sum (F000:0000-FFFF, 65536 bytes)', PASS, '%04X' % r.value, 'serial.asm c_sum')
    if not args.rom_image:
        ck.cnr('R05', title, 'no --rom-image given (pass the COMBINED image, e.g. build\\pb686\\ATLAS286-PB686-CANDIDATE-NOT-BURNED-COMBINED.BIN); the ROM said %04X' % r.value, 'serial.asm c_sum'); return
    try: want = pathlib.Path(args.rom_image).read_bytes()
    except OSError as e:
        ck.cnr('R05', title, 'cannot read %s: %s' % (args.rom_image, e)); return
    if len(want) != 65536:
        ck.cnr('R05', title, '%s is %d bytes, not the 64 KB COMBINED image (the monitor sums the 64 KB window; U41/U40 are 32 KB halves)' % (args.rom_image, len(want))); return
    w = sum(want) & 0xFFFF
    ck.ok('R05', title + ' (%04X from %s)' % (w, pathlib.Path(args.rom_image).name), r.value == w, 'both %04X' % w, 'serial.asm c_sum; image file', 'monitor %04X, image %04X' % (r.value, w))


# ---- M12-CRC begin (D47)
def checks_rom_crc(ck, results, args):
    """M12 R06.  The ROM's own `crc32` (standard CRC-32, CRC-32/ISO-HDLC, of the 65,536 bytes it sees at F000:0000-FFFF = the whole COMBINED image) against zlib.crc32 of the image
    file given with --rom-image, computed here.  Read-only on the machine.  The reply parser refuses garbage (CRC_RE: exact text, 8 upper-case hex digits).  No --rom-image, an unreadable
    file or a file that is not 64 KB: COULD-NOT-RUN with the reason (same rules as R05), never a pass."""
    import zlib
    title = 'ROM CRC-32 from the monitor `crc32` equals zlib.crc32 of the built COMBINED image'
    r = results.get('rom_crc')
    if r is None or not r.ok:
        ck.cnr('R06', title, 'the `crc32` command did not answer: %s' % (r.why if r else 'not run'), 'serial.asm c_crc'); return
    ck.add('S02', 'monitor `crc32` answers a well-formed CRC-32 (F000:0000-FFFF, 65536 bytes, CRC-32/ISO-HDLC)', PASS, '%08X' % r.value, 'serial.asm c_crc')
    if not args.rom_image:
        ck.cnr('R06', title, 'no --rom-image given (pass the COMBINED image); the ROM said %08X' % r.value, 'serial.asm c_crc'); return
    try: want = pathlib.Path(args.rom_image).read_bytes()
    except OSError as e:
        ck.cnr('R06', title, 'cannot read %s: %s' % (args.rom_image, e)); return
    if len(want) != 65536:
        ck.cnr('R06', title, '%s is %d bytes, not the 64 KB COMBINED image (the monitor reads the 64 KB window; U41/U40 are 32 KB halves)' % (args.rom_image, len(want))); return
    w = zlib.crc32(want) & 0xFFFFFFFF
    ck.ok('R06', title + ' (%08X from %s)' % (w, pathlib.Path(args.rom_image).name), r.value == w, 'both %08X' % w, 'serial.asm c_crc; image file', 'monitor %08X, image %08X' % (r.value, w))
# ---- M12-CRC end


def checks_rom_image(ck, results, args):
    parts = [results.get('rom_%d' % i) for i in range(4)]
    if not all(p is not None and p.ok for p in parts):
        ck.cnr('R04', 'F000 segment read over serial equals the ROM image file', 'the 64 KB dump did not complete'); return
    got = b''.join(p.data for p in parts)
    try: want = pathlib.Path(args.rom_image).read_bytes()
    except OSError as e:
        ck.cnr('R04', 'F000 segment read over serial equals the ROM image file', 'cannot read %s: %s' % (args.rom_image, e)); return
    if len(want) != 65536: ck.cnr('R04', 'F000 segment read over serial equals the ROM image file', '%s is %d bytes, not 64 KB (use the COMBINED image)' % (args.rom_image, len(want))); return
    diff = [i for i in range(65536) if got[i] != want[i]]
    ck.ok('R04', 'F000 segment read over serial (64 KB) equals the ROM image file', not diff, 'identical, byte sum %d mod 256' % (sum(got) % 256), 'build/pb686 COMBINED image', '%d bytes differ, first at F000:%04X' % (len(diff), diff[0] if diff else 0))


def render_report(s):
    L = ['# RS-232 suite report', '', 'tool %s, port %s, target %s, %s' % (s['tool'], s['port'], s['target'], s['host_time']), '',
         '**exit %d** (%d PASS, %d FAIL, %d COULD-NOT-RUN)%s' % (s['exit_code'], s['pass'], s['fail'], s['could_not_run'], '  REFUSED: no parsed POST lines' if s['refusal'] else ''), '',
         'golden: %s' % s['golden'], '', '| id | status | check | detail | basis |', '|---|---|---|---|---|']
    for c in s['checks']:
        L.append('| %s | %s | %s | %s | %s |' % (c['id'], c['status'], c['title'].replace('|', '/'), str(c['detail']).replace('|', '/'), c['basis']))
    for n in s['not_applicable']: L.append('| %s | n/a | %s | | |' % (n['id'], n['note']))
    L += ['', '## POST records']
    for r in s['post_records']:
        L += ['', 'stamp `%s`: base %s KB, extended %s KB, errors %d, checkpoints %d' % (r['stamp'], r['base_kb'], r['ext_kb'], len(r['errors']), len(r['checkpoints']))]
        L += ['    [%7.3f] %s' % (l['t'], l['text']) for l in r['lines']]
    return '\n'.join(L) + '\n'


# --------------------------------------------------------------------------------------------------------------------------------------------------
# offline analysis of a capture file
class ReplayEndpoint:
    paced = False
    name = 'replay'
    def __init__(self, raw, clk): self.raw, self.pos, self.clk = raw, 0, clk
    def read(self, timeout):
        if self.pos >= len(self.raw): self.clk.sleep(timeout); return b''
        d = self.raw[self.pos:self.pos + 64]; self.pos += len(d); return d
    def write(self, b): pass
    def close(self): pass


def transcript_from_raw(raw):
    """Split a raw capture that contains a monitor session into (post_bytes, [(cmd, output_text)]). Used for the recorded iron captures."""
    i = raw.find(b'Atlas monitor ')
    if i < 0: return raw, []
    post, rest = raw[:i], raw[i:]
    cmds, cur = [], None
    text = rest.decode('latin1').replace('\r\n', '\n')
    parts = text.split('\n> ')
    for p in parts[1:]:
        lines = p.split('\n')
        first = lines[0]
        cmds.append((first, [x for x in lines[1:] if x != '']))
    return post, cmds


def analyze_file(path, args):
    p = pathlib.Path(path)
    data = p.read_bytes()
    if p.suffix.lower() == '.log':
        text = data.decode('latin1')
        lines = parse_log_lines(text)
        base_t = lines[0][0] if lines else 0
        lines = [(t - base_t, x) for t, x in lines]
        raw = None
    else:
        raw = data
        post_raw, _ = transcript_from_raw(raw)
        lines = lines_from_raw(raw)
    recs = parse_post(lines)
    ck = Checks(); timings = {}
    if not recs:
        ck.cnr('P00', 'a POST record was captured', 'no banner line in %s (%d lines)' % (p.name, len(lines)))
        return 2, ck, recs, {}
    checks_post(ck, recs, args, False, timings)
    # monitor part from the transcript, when present: rebuild CmdResults from the recorded answers
    results = {}
    if raw is not None:
        _, cmds = transcript_from_raw(raw)
        for cmd, out in cmds:
            cmd = cmd.strip()
            if not cmd: continue
            kind, size, cid = None, 0, None
            m = re.match(r'^db ([0-9a-f]+):([0-9a-f]+) ([0-9a-f]+)$', cmd)
            if cmd == 'regs': kind, cid = 'regs', 'regs'
            elif cmd == 'help': kind, cid = 'help', 'help'
            elif cmd == 'cmos': kind, cid = 'cmos', 'cmos'
            elif m and (int(m.group(1), 16), int(m.group(2), 16), int(m.group(3), 16)) == (0x40, 0, 0x100): kind, size, cid = 'dump', 0x100, 'bda'
            elif re.match(r'^i [0-9a-f]+$', cmd): kind, size = 'in', int(cmd.split()[1], 16); cid = 'in_%04x' % size
            if kind:
                r = CmdResult(cid, cmd, kind, size); r.output = out; r.echo_ok = True; parse_result(r); results[cid] = r
    return None, ck, recs, results


# --------------------------------------------------------------------------------------------------------------------------------------------------
def make_parser():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('--port', default='COM6', help='COM6 (default), or pipe:NAME for an 86Box named pipe')
    a.add_argument('--baud', type=int, default=9600)
    a.add_argument('--target', default='pb686', help='label stored with golden files and reports (pb686, 86box-ami286, 86box-pb286 ...)')
    a.add_argument('--out', default=str(ROOT / 'results' / 'serial'), help='results root (default results/serial)')
    a.add_argument('--golden-dir', default=str(ROOT / 'results' / 'serial' / 'golden'))
    a.add_argument('--wait', type=float, default=120, help='seconds to wait for a POST banner after opening the port')
    a.add_argument('--window', type=float, default=6.0, help='seconds after "Press DEL" to keep sending the handshake before giving up')
    a.add_argument('--idle', type=float, default=3.0, help='post-only: seconds of silence after "Press DEL" that end the capture')
    a.add_argument('--after-plug-on', action='store_true', help='this is boot 1 after a power-on: P06 tolerates exactly one leading 00h at the start of the first banner line (never on a warm boot)')
    a.add_argument('--post-only', action='store_true', help='listen only, send nothing, check the POST mirror')
    a.add_argument('--handshake-from-start', action='store_true', help='send ATLAS! from the moment the port opens instead of after the banner')
    a.add_argument('--no-boot', action='store_true', help='leave the machine in the monitor at the end instead of sending "boot"')
    a.add_argument('--after-boot', type=float, default=3.0, help='seconds of capture after "boot"')
    a.add_argument('--allow-write', action='store_true', help='ALSO run the restoring write tests (W1-W3); without it nothing is written')
    a.add_argument('--force-ext', action='store_true', help='run the above-1MB write test even though POST did not print "Extended memory initialised"')
    a.add_argument('--freeze-golden', action='store_true', help='after a fully green run, store the golden file for this ROM stamp + target (never automatic)')
    a.add_argument('--replace-golden', action='store_true', help='with --freeze-golden: replace an existing golden (the old one moves to golden/history)')
    a.add_argument('--rom-dump', action='store_true', help='also dump all 64 KB of F000 over serial (about 3.5 minutes at 9600)')
    a.add_argument('--rom-image', help='the COMBINED 64 KB ROM image: the monitor `sum` (read-only, always run) is compared with its byte sum (R05; without this option R05 is COULD-NOT-RUN); with --rom-dump all 64 KB read over serial are compared too (R04)')
    a.add_argument('--com1-base', type=lambda s: int(s, 16), default=0x3F8, help='COM1 base port, hex (default 3F8)')
    a.add_argument('--tick-window', type=float, default=10.0, help='seconds between the two timer-tick reads')
    a.add_argument('--retries', type=int, default=2)
    a.add_argument('--no-save', action='store_true')
    a.add_argument('--analyze', metavar='FILE', help='offline: parse a capture (.bin or serialcap .log) and run the checks its content allows')
    a.add_argument('--selftest', action='store_true')
    a.add_argument('--r03-parsed', metavar='PARSED_JSON', help='M15 L0: re-judge only R03 from a recorded session parsed.json (with --rom-image: also compare the bytes); exit 0/1/2')
    return a


def main(argv=None):
    args = make_parser().parse_args(argv)
    if args.selftest:
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
        import rs232_selftest
        return rs232_selftest.run(sys.modules[__name__], args)
    if args.r03_parsed:
        return r03_from_parsed(args.r03_parsed, args)
    if args.analyze:
        code, ck, recs, results = analyze_file(args.analyze, args)
        args.link_paced = False; args._port_tests = port_tests(args.com1_base)
        if code is None:
            if results:
                checks_monitor_partial(ck, results, recs, args)
            code = ck.exit_code()
        for c in ck.items: print('%-14s %-5s %s%s' % (c['status'], c['id'], c['title'], ('  -- ' + c['detail']) if c['detail'] else ''))
        print('result: %d PASS, %d FAIL, %d COULD-NOT-RUN -> exit %d' % (ck.count(PASS), ck.count(FAIL), ck.count(CNR), code))
        return code
    clk = RealClock()
    if args.post_only is False and args.allow_write:
        print('--allow-write: the write tests W1-W3 (docs/SERIAL-TEST.md section 6) WILL write RAM / I/O and restore them.')
    if args.port.lower().startswith('pipe:'): ep = PipeEndpoint(args.port[5:], clk)
    else: ep = SerialEndpoint(args.port, args.baud, clk)
    try:
        code, _, _ = run_suite(args, ep, clk, args.out)
    finally:
        ep.close()
    return code


def checks_monitor_partial(ck, results, recs, args):
    ibm_bda, ibm_cmos = load_ibm_maps()
    r2 = dict(results)
    for need in ('ivt', 'priv', 'rom_tail', 'ticks1', 'ticks2'):
        pass
    sub = Checks()
    checks_monitor(sub, r2, recs, args, ibm_bda, ibm_cmos, {'port_tests': args._port_tests})
    ck.items += sub.items; ck.na += sub.na


if __name__ == '__main__':
    sys.exit(main())
