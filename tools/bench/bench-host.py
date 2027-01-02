#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""bench-host: the PC side of the M12 unattended bench run (own code).  Python 3 + pyserial (a real port) or pipe:NAME (86Box).

  python tools/bench/bench-host.py --port COM6 --rom-image <COMBINED 64 KB image of the candidate>      the run
  python tools/bench/bench-host.py --dry-run [--rom-image ...]                                          print the plan, open nothing
  python tools/bench/bench-host.py --port COM6 --rom-image ... --resume results/bench/bench-...         continue a run of THIS host/kit code (else REFUSED)
  python tools/bench/bench-host.py --verify-card <copy of the card's \\RESULTS folder>                   offline: SUMMARY/MANIFEST of a collected card vs the staged expectations
  python tools/bench/bench-host.py --selftest

From 0.96 the released ROMs have no monitor: the run needs the candidate built with ATLAS_NASM_DEFS=-DATLAS_MONITOR.

What it does (docs/BENCH-M12-RUNALL.md):
  * listens on COM1 for the whole run and keeps every byte (serial-all.bin) and every line with host time (serial-all.log);
  * at each POST banner (power-on or reboot) it reuses tools/serial/rs232-suite.py unchanged (run_suite): ATLAS! break-in, READ-ONLY monitor commands,
    crc32 + sum against --rom-image, CMOS dump checksum, IVT V05, then `boot`; it adds the D50 check (CMOS 14h bit 1 == INT 11h bit 1).  Writes only with --allow-write
    (never in the main run);
  * follows the DOS run from the framed markers  @@M12|boot|attempt|id|event|verdict|text*XX  that BK.COM sends on COM1, checks every frame sum,
    gives each step a timeout; a silent step is a HARD HANG: the host SAYS so and WAITS for the next POST (detection, not recovery; a human reset does not
    invalidate the run, the card resumes at that step);
  * compares what the card says it hashed (CRC-32 of every executable and script, every boot) with M12-EXPECTED.json written by mkcard.py;
  * writes results/bench/bench-<date>-<stamp>/report.md + report.json (+ frames.jsonl, state.json, suite-*/ with the rs232-suite evidence).
Verdicts: PASS | FAIL | COULD-NOT-RUN | HUMAN (| NOT-REQUESTED, listed, never a pass).  Exit: 0 = everything passed, 1 = any FAIL, 2 = nothing failed but something could not
run / needs a human / the run was REFUSED.  M14 (G8): exit 0 is NOT reachable by a full run, because the human-only items are always pending, so a clean run exits 2 (the same as a
ROM-identity COULD-NOT-RUN): read report.md, not the exit code.  Absence is never a pass.  Nothing is ever written to the ROM; the monitor is used read-only unless --allow-write is given.
"""
import argparse, datetime, importlib.util, json, os, pathlib, re, subprocess, sys, time, zlib

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / 'tools' / 'benchkit'))
import m12plan as P                                                      # the plan the card was generated from: ONE definition

HOST_SCHEMA = 1
GAP_S = 300                     # M13 (G3): seconds of silence allowed while no step is open (x --timeout-scale); the default step limit of the host
PASS, FAIL, CNR, HUMAN, NOTREQ = P.PASS, P.FAIL, P.CNR, P.HUMAN, P.NOTREQ
FRAME_RE = re.compile(r'@@M12\|([^*]*)\*([0-9A-Fa-f]{2})\s*$')


def load_suite():
    spec = importlib.util.spec_from_file_location('rs232_suite', str(ROOT / 'tools' / 'serial' / 'rs232-suite.py'))
    m = importlib.util.module_from_spec(spec)
    sys.modules['rs232_suite'] = m
    spec.loader.exec_module(m)
    return m


def git_commit():
    try:
        sys.path.insert(0, str(ROOT / 'tools')); import relcheck      # D248: the one stamp-width helper
        return relcheck.head7(ROOT) or 'nogit00'
    except Exception:
        return 'nogit00'


def frame_sum(body):
    return sum(body.encode('latin1')) & 0xFF


def parse_frame(line):
    """-> dict, or {'bad': reason, 'raw': line}.  The sum is over every byte after '@@' up to '*' (BK.COM emit)."""
    i = line.find('@@M12|')
    if i < 0:
        return None
    s = line[i:]
    m = FRAME_RE.match(s)
    if not m:
        return {'bad': 'frame does not parse (no *XX trailer)', 'raw': s}
    body = 'M12|' + m.group(1)
    if frame_sum(body) != int(m.group(2), 16):
        return {'bad': 'frame sum %s != computed %02X' % (m.group(2), frame_sum(body)), 'raw': s}
    f = m.group(1).split('|', 5)
    if len(f) != 6:
        return {'bad': 'frame has %d fields, want 6' % len(f), 'raw': s}
    return {'boot': f[0], 'att': f[1], 'id': f[2], 'event': f[3], 'verdict': f[4], 'text': f[5]}


def make_frame(boot, att, sid, event, verdict, text):
    """The same framing in Python (tests and fakes)."""
    body = 'M12|%s|%s|%s|%s|%s|%s' % (boot, att, sid, event, verdict, text)
    return '@@%s*%02X\r\n' % (body, frame_sum(body))


class Tee:
    """Wraps the endpoint: every byte read is kept (raw file + memory) and fed to the line scanner."""
    def __init__(self, inner, clk, outdir, on_data):
        self.inner, self.clk, self.on_data = inner, clk, on_data
        self.all = bytearray()
        self.fraw = open(pathlib.Path(outdir) / 'serial-all.bin', 'ab') if outdir else None
        self.paced = getattr(inner, 'paced', True)
        self.name = getattr(inner, 'name', '?')
    def read(self, timeout):
        d = self.inner.read(timeout)
        if d:
            t = self.clk.now()
            start = len(self.all)
            self.all += d
            if self.fraw:
                self.fraw.write(d); self.fraw.flush()
            self.on_data(t, d, start)
        return d
    def write(self, b): self.inner.write(b)
    def close(self):
        if self.fraw: self.fraw.close()
        try: self.inner.close()
        except Exception: pass


class PrefixEndpoint:
    """Hands rs232-suite the bytes of the banner that triggered it (already consumed here), then the live stream."""
    def __init__(self, prefix, tee):
        self.prefix, self.tee = bytes(prefix), tee
        self.paced = tee.paced
        self.name = tee.name
    def read(self, timeout):
        if self.prefix:
            d, self.prefix = self.prefix, b''
            return d
        return self.tee.read(timeout)
    def write(self, b): self.tee.write(b)
    def close(self): pass


class Scanner:
    def __init__(self, on_line):
        self.on_line = on_line
        self.cur = bytearray(); self.t0 = None; self.s0 = None
    def feed(self, t, d, start):
        for k, b in enumerate(d):
            if b == 10:
                text = self.cur.decode('latin1').rstrip('\r')
                self.on_line(self.t0 if self.t0 is not None else t, text, self.s0 if self.s0 is not None else start + k)
                self.cur = bytearray(); self.t0 = None; self.s0 = None
            else:
                if self.t0 is None and b != 13: self.t0 = t; self.s0 = start + k
                self.cur.append(b)


class BenchHost:
    def __init__(self, args, ep, clk, expected, run_dir, suite=None):
        self.a, self.clk, self.exp, self.dir = args, clk, expected, pathlib.Path(run_dir)
        self.suite = suite
        self.steps = [P.Step(s['nn'], s['id'], s['title'], s['phase'], s['timeout_s'], optional=s['optional'], note=s['note'], fixture=s['fixture'], expect=s['expect'], deferred=s.get('deferred'), cnr_only=s.get('cnr_only'), wd_need_s=s.get('wd_need_s'))
                      for s in expected['steps']]
        self.by_id = {s.id: s for s in self.steps}
        self.frames = []; self.bad_frames = []; self.lines = []
        self.attempts = {}                  # step id -> [attempt dict]
        self.boot_info = {}                 # card boot -> {'kit','board','config','t'}
        self.rom_frames = {}                # card boot -> text
        self.romid = {}                     # card boot -> (verdict, text)
        self.kit_files = {}                 # card boot -> {name: (crc,size)}
        self.kit_done = {}                  # card boot -> True
        self.categories = {}                # card boot -> 'A6B41C1' (what the card says its manifest holds)
        self.evid = {}                      # (boot, id) -> {name: crc}
        self.run_end = None; self.state_msgs = []
        self.banners = []                   # host boot index -> {'t','abs','text'}
        self.pending_banner = None
        self.identity = []                  # per host boot dict
        self.hangs = []; self.notes = []
        self.in_identity = False
        self.cur = None                     # (id, att, card boot, t_begin, host boot index) while a step is open
        self.last_frame_t = None
        self.t_start = clk.now()
        self.last_progress = None           # M13 (G3): host clock of the last frame or POST banner: the between-steps watch runs from it while no step is open
        self.gap_hung = None                # host clock when a between-steps HARD HANG was declared (None = none open)
        self.finished = False
        self.log = open(self.dir / 'serial-all.log', 'a', encoding='latin1')
        self.fj = open(self.dir / 'frames.jsonl', 'a', encoding='ascii')
        self.tee = Tee(ep, clk, self.dir, self._on_data)
        self.scan = Scanner(self._on_line)
        self.boot_wait_start = None
        self.resumed = False

    # ---- stream
    def _on_data(self, t, d, start):
        self.scan.feed(t, d, start)

    def _on_line(self, t, text, start):
        self.log.write('[%9.3f] %s\n' % (t - self.t_start, text)); self.log.flush()
        if '@@M12|' in text:
            f = parse_frame(text)
            if f and 'bad' in f:
                f['t'] = t - self.t_start
                self.bad_frames.append(f)
                self.fj.write(json.dumps({'bad': f}) + '\n'); self.fj.flush()
                return
            f['t'] = t - self.t_start
            f['hostboot'] = len(self.banners)
            self._frame(f)
            return
        if self.suite and not self.in_identity and '@@' not in text and self.suite.POST_PATTERNS[0][1].search(text):
            self.banners.append({'t': t - self.t_start, 'abs': start, 'text': text.strip()})
            self.last_progress = self.clk.now(); self.gap_hung = None
            self.pending_banner = self.banners[-1]
            self.boot_wait_start = t
            if self.cur:                                   # a step was open when the machine restarted: its clock starts again at this boot
                self.cur['saw_reboot'] = True
                self.cur['t'] = t
                self.cur['hung'] = False
                self.cur['boot_paused'] = t                # M13 card rehearsal (R3-REBOOTCLK): paused until this boot's KIT END; the boot watch covers POST, DOS and the kit hash

    def _frame(self, f):
        self.frames.append(f); self.last_frame_t = f['t']
        self.last_progress = self.clk.now(); self.gap_hung = None
        self.fj.write(json.dumps(f) + '\n'); self.fj.flush()
        sid, ev, v, txt, boot = f['id'], f['event'], f['verdict'], f['text'], f['boot']
        if sid == 'BOOT' and ev == 'INFO':
            m = dict(re.findall(r'(\w+)=(\S+)', txt))
            self.boot_info[boot] = {'kit': m.get('kit'), 'board': m.get('board'), 'config': m.get('config'), 't': f['t']}
            self.boot_wait_start = None
        elif sid == 'BOOT' and ev == 'ROM':
            self.rom_frames[boot] = txt
        elif sid == 'ROMID' and ev == 'END':
            self.romid[boot] = (v, txt)
        elif sid == 'KIT' and ev == 'FILE':
            m = re.match(r'crc=([0-9A-Fa-f]{8}) size=([0-9A-Fa-f]{8}) (\S+)', txt)
            if m: self.kit_files.setdefault(boot, {})[m.group(3).upper()] = (m.group(1).upper(), m.group(2).upper())
        elif sid == 'KIT' and ev == 'INFO':
            m = re.search(r'categories (A\d+B\d+C\d+)', txt)
            if m: self.categories[boot] = m.group(1)
        elif sid == 'KIT' and ev == 'END':
            self.kit_done[boot] = True
            if self.cur and self.cur.get('boot_paused') is not None:     # R3-REBOOTCLK: the card is back in DOS; the open step's clock starts again now
                self.cur['t'] = self.clk.now(); self.cur['boot_paused'] = None
        elif ev == 'FILE':
            m = re.match(r'crc=([0-9A-Fa-f]{8}) size=([0-9A-Fa-f]{8}) (\S+)', txt)
            if m: self.evid.setdefault((boot, sid), {})[m.group(3).upper()] = m.group(1).upper()
        elif sid == 'RUN' and ev == 'END':
            self.run_end = (v, txt)
        elif sid in ('STATE', 'RUN') and ev in ('END', 'INFO'):
            self.state_msgs.append((sid, ev, v, txt))
            if sid == 'STATE' and ev == 'END':
                self.run_end = ('STATE-REFUSED', txt)
        elif sid in self.by_id or sid.startswith('X'):
            L = self.attempts.setdefault(sid, [])
            if ev == 'BEGIN':
                a = {'att': f['att'], 'boot': boot, 'hostboot': f['hostboot'], 'begin_t': f['t'], 'end_t': None, 'verdict': None, 'text': '', 'notes': [], 'end_boot': None, 'saw_reboot': False}
                L.append(a); self.cur = {'id': sid, 'att': f['att'], 'boot': boot, 't': self.clk.now(), 'rec': a, 'hung': False, 'saw_reboot': False}
            elif ev == 'END':
                a = next((x for x in reversed(L) if x['att'] == f['att'] and x['verdict'] is None), None)
                if a is None:
                    a = {'att': f['att'], 'boot': boot, 'hostboot': f['hostboot'], 'begin_t': None, 'end_t': None, 'verdict': None, 'text': '', 'notes': [], 'end_boot': None, 'saw_reboot': False}
                    L.append(a)
                a['verdict'], a['text'], a['end_t'], a['end_boot'] = v, txt, f['t'], boot
                if self.cur and self.cur['id'] == sid and v != 'INTERRUPTED':
                    self.cur = None
            elif ev == 'NOTE':
                if L:
                    L[-1]['notes'].append(txt)
                    if txt.startswith('planned restart') and L[-1]['verdict'] is None:     # a deliberate reboot (fresh KEYFEED), not an interruption
                        L[-1].update(verdict='RESTARTED', text=txt, planned=True, end_t=f['t'], end_boot=boot)
                        if self.cur and self.cur['id'] == sid:
                            self.cur = None

    # ---- the live loop
    def say(self, *a):
        print(*a, flush=True)

    def identity_pass(self):
        """A POST banner was seen: break in with rs232-suite (read-only), then let it boot.  Returns the identity record."""
        b = self.pending_banner; self.pending_banner = None
        idx = len(self.banners)
        rec = {'hostboot': idx, 't': b['t'], 'banner': b['text'], 'suite_exit': None, 'checks': [], 'suite_dir': None, 'skipped': None}
        self.identity.append(rec)
        if self.a.no_monitor:
            rec['skipped'] = '--no-monitor: the monitor was not used'
            return rec
        S = self.suite
        sargs = S.make_parser().parse_args(['--port', 'x'])
        sargs.rom_image = self.a.rom_image
        sargs.wait = 30.0
        sargs.after_boot = 1.0
        sargs.tick_window = 10.0 if idx == 1 else 0.0
        sargs.allow_write = bool(self.a.allow_write and idx == 1)
        sargs.after_plug_on = bool(getattr(self.a, 'after_plug_on', False) and idx == 1)     # M15 P06: only host boot 1, only when the operator says it followed a plug-on
        sargs.retries = 2
        sargs.target = self.a.target
        sargs.com1_base = 0x3F8
        sargs.golden_dir = str(self.dir / 'golden-none')
        prefix = bytes(self.tee.all[b['abs']:])
        ep2 = PrefixEndpoint(prefix, self.tee)
        out_root = self.dir / ('suite-boot%02d' % idx)
        self.in_identity = True
        try:
            code, rdir, ck = S.run_suite(sargs, ep2, self.clk, out_root, quiet=True, announce=False)
        finally:
            self.in_identity = False
            self.pending_banner = None
        rec['suite_exit'] = code
        rec['suite_dir'] = str(rdir) if rdir else None
        items = list(ck.items)
        if idx > 1:                           # the 10 s tick-rate check (B12) and the UART pacing check are only meaningful once
            items = [c for c in items if c['id'] not in ('B12', 'P08')]
        rec['checks'] = items
        rec['d50'] = None
        if rdir:
            try:
                pj = json.loads((pathlib.Path(rdir) / 'parsed.json').read_text())
                rec['d50'] = d50_from_parsed(pj)
                rec['monitor_crc'] = (pj['monitor'].get('rom_crc') or {}).get('value')
                rec['monitor_sum'] = (pj['monitor'].get('rom_sum') or {}).get('value')
                rec['stamp'] = (pj['post_records'][-1]['stamp'] if pj.get('post_records') else None)
            except (OSError, ValueError, KeyError, IndexError) as e:
                rec['d50'] = {'status': CNR, 'detail': 'parsed.json unreadable: %s' % e}
        else:
            rec['d50'] = {'status': CNR, 'detail': 'the suite saved nothing'}
        # the suite's own reads may have contained DOS frames after "boot": the Tee fed them to the scanner already
        self.ensure_boot(rec)
        return rec

    def ensure_boot(self, rec):
        """The suite sends "boot\r" in one burst.  On a pipe (86Box 8250, no FIFO) a burst can lose a character ("boo" -> "? (help)") and the machine then waits in
        the monitor for ever.  Detect that (the stream ends in the monitor prompt and stays silent) and send boot again one character at a time; every resend is
        recorded in the report notes (no silent retry)."""
        if self.a.no_monitor or rec['suite_exit'] is None:
            return
        for attempt in range(1, 4):
            t_end = self.clk.now() + 3.0
            while self.clk.now() < t_end:
                self.tee.read(0.2)
            tail = bytes(self.tee.all[-8:])
            if not tail.endswith(b'\n> '):
                return
            self.notes.append('host boot %d: the machine was still at the monitor prompt after the suite finished; "boot" re-sent character by character (attempt %d)' % (rec['hostboot'], attempt))
            self.say('machine still in the monitor: sending boot again (attempt %d)' % attempt)
            for ch in b'boot\r':
                self.tee.write(bytes([ch]))
                self.tee.read(0.15)

    def total_budget(self):
        # M13 (G3): the derived budget scales with --timeout-scale like every step limit (an explicit --overall-timeout is taken as given)
        return self.a.overall_timeout or (sum(s.timeout_s for s in self.steps if not s.fixture or self.a.fixtures) + 900 + 300 * self.a.max_boots) * self.a.timeout_scale

    def gap_limit(self):
        """M13 (G3): the longest silence allowed while NO step is open (after an END, after a planned-restart NOTE, before the next BEGIN): the default step limit"""
        return GAP_S * self.a.timeout_scale

    def run(self):
        a = self.a
        self.say('bench-host: listening on %s. Power-cycle or reset the machine now (waiting up to %d s for the first POST banner).' % (self.tee.name, a.wait_power))
        t_wait = self.clk.now()
        last_hang_note = None
        while not self.finished:
            try:
                self.tee.read(0.2)
            except (EOFError, OSError) as e:
                if self.a.pipe_reconnect and self.a.port.lower().startswith('pipe:'):
                    try:
                        self.tee.inner = self.suite.PipeEndpoint(self.a.port[5:], self.clk, connect_timeout=120)
                        self.notes.append('86Box pipe re-opened after t=%.0f s (E only: the emulator was restarted to stand in for the human reset)' % (self.clk.now() - self.t_start))
                        continue
                    except SystemExit:
                        pass
                self.notes.append('serial stream closed (%s): run ended here' % e)
                self.say('serial stream closed: %s' % e)
                break
            now = self.clk.now()
            if self.pending_banner and not self.in_identity:
                self.say('[%.0fs] POST banner: %s' % (now - self.t_start, self.pending_banner['text']))
                self.identity_pass()
                continue
            if self.run_end is not None:
                if now - (self.last_frame_t + self.t_start if self.last_frame_t is not None else now) > a.settle:
                    break
            # per-step timeout: detection only
            if self.cur and self.cur.get('boot_paused') is not None and self.boot_wait_start is None and not self.pending_banner \
                    and now - self.cur['boot_paused'] > a.boot_timeout:          # R3-REBOOTCLK: BOOT INFO came but the kit hash never ended
                self.hangs.append({'step': 'boot', 'att': 0, 'boot': '?', 'after_s': round(now - self.cur['boot_paused'], 1), 'kind': 'boot-timeout'})
                self.say('HARD HANG: power-cycle/reset now; the boot after the reset did not finish its kit hash within %d s of the POST banner (step %s stays open).' % (a.boot_timeout, self.cur['id']))
                self.cur['boot_paused'] = None; self.cur['t'] = now
            if self.cur and not self.cur['hung'] and self.cur.get('boot_paused') is None:
                st = self.by_id.get(self.cur['id'])
                limit = P.host_limit(st, a.timeout_scale) if st else 300 * a.timeout_scale     # M15: a watchdog-pinned step is clamped under the machine's watchdog
                if now - self.cur['t'] > limit:
                    self.cur['hung'] = True
                    self.cur['rec']['hung'] = True
                    if not self.cur.get('saw_reboot'):
                        self.cur['rec']['hung_pre_reboot'] = True       # M13 (G2): the machine hung BEFORE any restart of this attempt
                    self.hangs.append({'step': self.cur['id'], 'att': self.cur['att'], 'boot': self.cur['boot'], 'after_s': round(now - self.cur['t'], 1), 'kind': 'step-timeout'})
                    self.cur['t_hang'] = now
                    self.say('HARD HANG: power-cycle/reset now; state will resume at %s (%s: no verdict for %d s, limit %d s). Waiting for the next POST.' % (
                        self.cur['id'], 'attempt ' + str(self.cur['att']), now - self.cur['t'], limit))
            # M13 (gate finding G3): between steps (after an END or a planned-restart NOTE, before the next BEGIN) M12 ran no timer at all: only the overall budget caught a hang
            if (not self.cur and self.run_end is None and self.boot_wait_start is None and not self.pending_banner and self.last_progress is not None
                    and self.gap_hung is None and now - self.last_progress > self.gap_limit()):
                last = self.frames[-1] if self.frames else None
                where = ('after %s %s' % (last['id'], last['event'])) if last else 'before the first frame'
                self.gap_hung = now
                self.hangs.append({'step': 'between-steps', 'att': 0, 'boot': last['boot'] if last else '?', 'after_s': round(now - self.last_progress, 1), 'kind': 'between-steps', 'where': where})
                self.say('HARD HANG: power-cycle/reset now; no step is open and nothing came for %d s (%s). The card resumes at the next step. Waiting for the next POST.' % (now - self.last_progress, where))
            if self.gap_hung is not None and now - self.gap_hung > a.hang_wait:
                self.notes.append('hung between steps and no reset within %d s: run abandoned' % a.hang_wait)
                break
            if self.boot_wait_start is not None and not self.pending_banner and now - self.boot_wait_start > a.boot_timeout:
                self.hangs.append({'step': 'boot', 'att': 0, 'boot': '?', 'after_s': round(now - self.boot_wait_start, 1), 'kind': 'boot-timeout'})
                self.say('HARD HANG: power-cycle/reset now; state will resume at the step after the last one reported (no BOOT frame %d s after the POST banner: DOS or AUTOEXEC did not come up).' % a.boot_timeout)
                self.boot_wait_start = None
            if not self.banners and self.last_frame_t is None and now - t_wait > a.wait_power:
                self.notes.append('no POST banner and no frame within %d s' % a.wait_power)
                break
            if self.cur and self.cur.get('hung') and now - self.cur['t_hang'] > a.hang_wait:
                self.notes.append('hung at %s and no reset within %d s: run abandoned' % (self.cur['id'], a.hang_wait))
                break
            if now - self.t_start > self.total_budget():
                self.notes.append('overall time budget %d s exhausted' % self.total_budget())
                break
        self.finalize()

    # ---- results
    def expected_rom(self):
        r = self.exp.get('rom')
        if self.a.rom_image:
            try:
                b = pathlib.Path(self.a.rom_image).read_bytes()
            except OSError:
                return None, 'cannot read %s' % self.a.rom_image
            if len(b) != 65536:
                return None, '%s is %d bytes, not the 64 KB COMBINED image' % (self.a.rom_image, len(b))
            return '%08X' % (zlib.crc32(b) & 0xFFFFFFFF), 'file %s' % self.a.rom_image
        if r:
            return r['crc32'], 'staged with the card (%s)' % r['path']
        return None, 'no --rom-image and none staged'

    def step_results(self):
        out = []
        complete = self.run_end is not None and self.run_end[0] == 'ALLDONE'
        for s in self.steps:
            if s.fixture and not self.a.fixtures:
                continue
            Lall = self.attempts.get(s.id, [])
            L = [x for x in Lall if not x.get('planned')]          # planned restarts are listed but are neither a retry nor a result
            r = {'nn': s.nn, 'id': s.id, 'title': s.title, 'phase': s.phase, 'optional': s.optional, 'fixture': s.fixture, 'expect': s.expect, 'attempts': [], 'verdict': None, 'text': '', 'boot': None, 'retried': False, 'why': []}
            for x in Lall:
                r['attempts'].append({k: x[k] for k in ('att', 'boot', 'begin_t', 'end_t', 'verdict', 'text', 'notes')} | {'hung': bool(x.get('hung'))})
            r['retried'] = len(L) > 1
            if not L:
                if self.run_end and self.run_end[0] == 'STATE-REFUSED':
                    r['verdict'], r['text'] = CNR, 'run refused by the card (state from other benchkit code)'
                elif complete:
                    r['verdict'], r['text'] = FAIL, 'run completed but this step never reported (no BEGIN/END frame): absence is not a pass'
                else:
                    r['verdict'], r['text'] = CNR, 'not reached (the run did not complete)'
                out.append(r); continue
            last = L[-1]
            v = last['verdict']
            if v is None:
                r['verdict'] = FAIL
                r['text'] = ('HANG: attempt %s had a BEGIN and no END' % last['att']) + (' (host timeout %d s)' % self.by_id[s.id].timeout_s if last.get('hung') else ' (the machine restarted or the stream ended)')
            elif v == 'INTERRUPTED':
                r['verdict'], r['text'] = FAIL, 'attempt %s interrupted and no later verdict' % last['att']
            elif v in P.VERDICTS:
                r['verdict'], r['text'] = v, last['text']
            else:
                r['verdict'], r['text'] = FAIL, 'unknown verdict %r from the card' % v
            r['boot'] = last['end_boot'] or last['boot']
            if len(L) > 1:
                r['why'].append('RETRIED: attempts %s kept in the record; ' % ','.join('%s=%s' % (x['att'], x['verdict'] or 'no END') for x in L) + 'a retry only follows an interrupted attempt (power loss/reset), never a FAIL')
            # M13 card rehearsal (R1-HANG): D62-4 (signed) "a step that outlives its timeout is FAIL HANG as designed".  The card retries after the human reset
            # (SB.BAT, D58 (6)) and that retry may pass, but the hang stays the step's verdict; both attempts stay in the record.  CAD keeps its own rule (G2 below).
            hung = [x for x in L if x.get('hung')]
            if hung and s.id != 'CAD' and r['verdict'] != FAIL:
                r['why'].append('HANG kept: the later attempt said %s (%s)' % (r['verdict'], r['text']))
                r['verdict'], r['text'] = FAIL, 'HANG: attempt %s outlived the host limit of %d s (HARD HANG, then a reset)' % (hung[0]['att'], P.host_limit(s, self.a.timeout_scale))
            # host-side corroboration
            if s.cnr_only and r['verdict'] == PASS:            # M13 (iron 2026-10-10, K1): the card can only say COULD-NOT-RUN for this step; its real test is a HUMAN item
                r['verdict'], r['text'] = FAIL, 'the card reported PASS for a step that can only be COULD-NOT-RUN: %s' % s.cnr_only
            if s.id == 'CAD' and r['verdict'] in (PASS, CNR):     # M13: CNR too (the reboot into the HIMEM phase is still corroborated: a later boot, a second banner, no HARD HANG)
                if not (last['end_boot'] and last['boot'] and last['end_boot'] != last['boot']):
                    r['verdict'], r['text'] = FAIL, 'the card claims a reboot but END came in the same boot as BEGIN'
                elif len(self.banners) < 2:
                    r['verdict'], r['text'] = FAIL, 'the card claims a reboot but the host saw %d POST banner(s)' % len(self.banners)
                elif any(x.get('hung_pre_reboot') for x in L):      # M13 (gate finding G2): SB.BAT writes END PASS after ANY reboot past the X marker, a manual reset after a HARD HANG included
                    r['verdict'], r['text'] = FAIL, 'HARD HANG during CAD (no reset within the step limit): the reboot that followed was a manual reset, not the reset the step issued'
                elif s.cnr_only:
                    r['text'] = s.cnr_only + ' (' + r['text'] + ')'
            if r['verdict'] == NOTREQ and not s.optional and not s.fixture:      # M14 (G8): only an optional step may say NOT-REQUESTED
                r['verdict'], r['text'] = FAIL, 'a mandatory step reported NOT-REQUESTED: %s' % r['text']
            if s.deferred:
                if r['verdict'] != CNR:
                    r['verdict'], r['text'] = FAIL, 'a DEFERRED step (%s) reported %s: it must be COULD-NOT-RUN' % (s.deferred, last['verdict'])
                else:
                    r['text'] = s.deferred + ' (' + r['text'] + ')'
            if s.fixture:
                ok = (r['verdict'] == s.expect)
                r['why'].append('fixture designed to give %s: %s' % (s.expect, 'behaved as designed' if ok else 'DID NOT behave as designed (%s)' % r['verdict']))
                r['fixture_ok'] = ok
            out.append(r)
        return out

    def boot_checks(self):
        """Per card boot: kit id, hashes of every executable/script vs M12-EXPECTED.json, ROM CRC from the card side."""
        want_kit = self.exp['kit_id']
        exp_files = {k.upper(): [x.upper() for x in v] for k, v in self.exp['kit_files'].items()}
        exp_rom, rom_src = self.expected_rom()
        res = []
        boots = sorted(set(self.boot_info) | set(self.kit_files) | set(self.rom_frames) | set(self.romid))
        for b in boots:
            bi = self.boot_info.get(b)
            if bi is None:
                res.append({'boot': b, 'id': 'KITID', 'status': CNR, 'detail': 'no BOOT INFO frame for this boot'})
            elif bi['kit'] != want_kit:
                res.append({'boot': b, 'id': 'KITID', 'status': FAIL, 'detail': 'card kit %s != staged %s' % (bi['kit'], want_kit)})
            else:
                res.append({'boot': b, 'id': 'KITID', 'status': PASS, 'detail': '%s board %s config %s' % (bi['kit'], bi['board'], bi['config'])})
            cs = self.categories.get(b)
            want_cs = self.exp.get('category_string')
            if cs is None:
                res.append({'boot': b, 'id': 'CATEGORIES', 'status': CNR, 'detail': 'no KIT INFO categories frame for this boot'})
            else:
                res.append({'boot': b, 'id': 'CATEGORIES', 'status': PASS if cs == want_cs else FAIL, 'detail': 'card says %s, staged manifest %s (A reproducibly built, B data-only, C deferred)' % (cs, want_cs)})
            got = self.kit_files.get(b)
            if not got or not self.kit_done.get(b):
                res.append({'boot': b, 'id': 'KITHASH', 'status': CNR if not got else FAIL,
                            'detail': 'no KIT FILE frames' if not got else 'KIT list incomplete (%d files, no KIT END frame): the manifest is unreadable' % len(got)})
            else:
                missing = sorted(set(exp_files) - set(got))
                extra = sorted(set(got) - set(exp_files))
                bad = sorted(n for n in got if n in exp_files and got[n][0] not in exp_files[n])
                if missing or bad or extra:
                    d = []
                    if bad: d.append('hash mismatch: ' + ', '.join('%s card %s expected %s' % (n, got[n][0], '/'.join(exp_files[n])) for n in bad))
                    if missing: d.append('missing on the card: ' + ', '.join(missing))
                    if extra: d.append('not in the staged list: ' + ', '.join(extra))
                    res.append({'boot': b, 'id': 'KITHASH', 'status': FAIL, 'detail': '; '.join(d)})
                else:
                    res.append({'boot': b, 'id': 'KITHASH', 'status': PASS, 'detail': 'CRC-32 of all %d executables/scripts equal the staged list' % len(exp_files)})
            rf = self.rom_frames.get(b)
            if rf is None:
                res.append({'boot': b, 'id': 'ROM-DOS', 'status': CNR, 'detail': 'no ROM frame from the card'})
            else:
                m = re.search(r'crc=([0-9A-F]{8})', rf)
                if not m:
                    res.append({'boot': b, 'id': 'ROM-DOS', 'status': FAIL, 'detail': 'unparsable ROM frame %r' % rf})
                elif exp_rom is None:
                    res.append({'boot': b, 'id': 'ROM-DOS', 'status': CNR, 'detail': 'card read F000 CRC %s; nothing to compare (%s)' % (m.group(1), rom_src)})
                else:
                    ok = m.group(1) == exp_rom
                    res.append({'boot': b, 'id': 'ROM-DOS', 'status': PASS if ok else FAIL, 'detail': 'card (direct read of F000:0000-FFFF) %s, expected %s from %s' % (m.group(1), exp_rom, rom_src)})
        return res

    def identity_checks(self):
        """From the rs232-suite runs: R05/R06/S01/S02, C01, V05, ... per host boot; D50; plus the monitor CRC vs the file."""
        exp_rom, rom_src = self.expected_rom()
        out = []
        if not self.identity:
            out.append({'boot': 0, 'id': 'IDENT', 'status': CNR, 'detail': 'no POST banner was seen: the monitor identity checks did not run'})
        for rec in self.identity:
            n = rec['hostboot']
            if rec['skipped']:
                out.append({'boot': n, 'id': 'IDENT', 'status': CNR, 'detail': rec['skipped']}); continue
            if rec['suite_exit'] is None:
                out.append({'boot': n, 'id': 'IDENT', 'status': CNR, 'detail': 'the suite did not finish'}); continue
            for c in rec['checks']:
                out.append({'boot': n, 'id': 'suite:' + c['id'], 'status': c['status'], 'detail': c['title'] + ((' -- ' + c['detail']) if c['detail'] and c['status'] != PASS else '')})
            d = rec.get('d50')
            if d:
                out.append({'boot': n, 'id': 'FPU-BITS', 'status': d['status'], 'detail': d['detail']})
                exp_fpu = self.a.expect_fpu
                if d.get('fpu') is not None and exp_fpu in ('present', 'absent'):
                    ok = (d['fpu'] == 1) == (exp_fpu == 'present')
                    out.append({'boot': n, 'id': 'FPU-EXPECT', 'status': PASS if ok else FAIL, 'detail': 'INT 11h bit 1 = %d, --expect-fpu %s' % (d['fpu'], exp_fpu)})
            if rec.get('monitor_crc') is not None and exp_rom is not None:
                ok = rec['monitor_crc'] == int(exp_rom, 16)
                out.append({'boot': n, 'id': 'ROM-MON', 'status': PASS if ok else FAIL, 'detail': 'monitor crc32 %08X, expected %s (%s)' % (rec['monitor_crc'], exp_rom, rom_src)})
            elif exp_rom is None:
                out.append({'boot': n, 'id': 'ROM-MON', 'status': CNR, 'detail': 'no usable ROM image: %s' % rom_src})
            if self.a.rom_image and exp_rom is None:
                pass
        return out

    def finalize(self):
        steps = self.step_results()
        bchecks = self.boot_checks()
        lint = self.exp.get('lint')       # M14 (G6): the kit says whether its scripts went through lintbat; absence of the field is not a pass
        bchecks.append({'boot': 0, 'id': 'LINT', 'status': PASS if lint == 'applied' else CNR, 'detail': 'kit scripts passed the lintbat gate' if lint == 'applied' else 'the expected list says lint %r: the kit scripts were not gated' % lint})
        for h in self.hangs:                 # M13 (G3): a machine that hung between steps is a finding of the run, never silently absorbed by the resume
            if h['kind'] == 'between-steps':
                bchecks.append({'boot': h['boot'], 'id': 'GAP-HANG', 'status': FAIL, 'detail': 'HARD HANG between steps (%s): nothing for %s s while no step was open' % (h.get('where'), h['after_s'])})
        ichecks = self.identity_checks()
        rom_ident = self.rom_identity(bchecks, ichecks)
        allv = [r['verdict'] for r in steps if not (r['fixture'])] + [c['status'] for c in bchecks + ichecks]
        fixfail = [r for r in steps if r['fixture'] and not r.get('fixture_ok', False)]
        fails = sum(1 for v in allv if v == FAIL) + len(fixfail)
        other = sum(1 for v in allv if v in (CNR, HUMAN)) + len(P.HUMAN_ITEMS)
        sv = [r['verdict'] for r in steps if not r['fixture']]
        cv = [c['status'] for c in bchecks + ichecks]
        by = lambda L: {'pass': L.count(PASS), 'fail': L.count(FAIL), 'could_not_run': L.count(CNR), 'human': L.count(HUMAN), 'not_requested': L.count(NOTREQ)}
        refused = self.run_end is not None and self.run_end[0] == 'STATE-REFUSED'
        code = 1 if fails else 2 if (other or refused) else 0
        if not self.frames and not self.identity:
            code = max(code, 2)
        self.result = {'tool': 'bench-host', 'host_schema': HOST_SCHEMA, 'host_commit': git_commit(), 'kit_id': self.exp['kit_id'], 'board': self.exp.get('board'),
                       'argv': sys.argv[1:], 'started': self.started_iso(), 'rom_identity': rom_ident, 'post_stamp': next((r.get('stamp') for r in self.identity if r.get('stamp')), None), 'rom_frames': self.rom_frames, 'steps': steps, 'boot_checks': bchecks, 'identity_checks': ichecks,
                       'hangs': self.hangs, 'bad_frames': self.bad_frames, 'notes': self.notes, 'run_end': self.run_end, 'state_msgs': self.state_msgs, 'banners': self.banners,
                       'human': [dict(zip(('id', 'title', 'look', 'result'), h)) | {'verdict': HUMAN} for h in P.HUMAN_ITEMS], 'exit_code': code,
                       'counts': {'fail': fails, 'cnr_or_human': other, 'pass': sum(1 for v in allv if v == PASS), 'steps': by(sv), 'checks': by(cv), 'human_items': len(P.HUMAN_ITEMS)}, 'manifest': {'counts': self.exp['manifest']['counts'], 'category_string': self.exp.get('category_string'), 'A': self.exp['manifest']['A'], 'C': self.exp['manifest']['C'], 'nasm': self.exp.get('nasm', {}).get('version')}, 'forced_resume': bool(getattr(self.a, 'force_resume', False) and self.resumed)}
        self.write_report()
        self.say(self.summary_line())

    def started_iso(self): return getattr(self, '_started_iso', datetime.datetime.now().isoformat(timespec='seconds'))

    def rom_identity(self, bchecks, ichecks):
        """One row: the ROM on the board is the candidate.  PASS needs at least one independent measurement that matches and none that differ."""
        rel = [c for c in bchecks + ichecks if c['id'] in ('ROM-DOS', 'ROM-MON', 'suite:R05', 'suite:R06')]
        if any(c['status'] == FAIL for c in rel):
            return {'status': FAIL, 'detail': '; '.join(c['detail'] for c in rel if c['status'] == FAIL)[:400]}
        if any(c['status'] == PASS for c in rel):
            return {'status': PASS, 'detail': '%d independent measurement(s) match (card-side F000 CRC-32, monitor crc32, monitor sum)' % sum(1 for c in rel if c['status'] == PASS)}
        return {'status': CNR, 'detail': 'no measurement could be compared with a candidate image (give --rom-image)'}

    def summary_line(self):
        r = self.result
        c = r['counts']
        return 'steps %s | checks %s | human items pending %d -> exit %d   report: %s' % (c['steps'], c['checks'], c['human_items'], r['exit_code'], self.dir / 'report.md')

    def write_report(self):
        r = self.result
        (self.dir / 'report.json').write_text(json.dumps(r, indent=1, default=str), encoding='ascii')
        L = ['# bench-host report', '',
             'Kit `%s`  board %s  host schema %d commit %s  exit **%d** (0 all pass, 1 any FAIL, 2 could-not-run / human / refused)' % (r['kit_id'], r['board'], r['host_schema'], r['host_commit'], r['exit_code']), '',
             'Steps: %s.  Checks (card kit/ROM per boot + rs232-suite per boot): %s.  The %d human-only items are always pending.  NOT-REQUESTED is listed and never a pass.' % (r['counts']['steps'], r['counts']['checks'], len(P.HUMAN_ITEMS)), '',
             '## ROM identity', '', '**%s** %s' % (r['rom_identity']['status'], r['rom_identity']['detail']), '',
             '## Card manifest categories', '', 'A staged reproducibly built (NASM 3.02 by full path): %d, B staged data-only: %d, C known test intentionally deferred: %d (%s).  Nasm: %s' % (r['manifest']['counts']['A'], r['manifest']['counts']['B'], r['manifest']['counts']['C'], r['manifest']['category_string'], r['manifest']['nasm']),
             ''] + ['- A %s  source %s commit %s  crc %s' % (k, v['source'], v['source_commit'], v['crc']) for k, v in sorted(r['manifest']['A'].items())] + ['- C %s: %s' % (k, v['reason']) for k, v in sorted(r['manifest']['C'].items())] + ['']
        if r['forced_resume']: L += ['**--force-resume was used**: the run continued from a state written by other code. Recorded here on purpose.', '']
        if r['notes']: L += ['## Notes', ''] + ['- ' + n for n in r['notes']] + ['']
        if r['hangs']:
            L += ['## Hard hangs (detected by host timeout; a human reset follows, the card resumes)', ''] + ['- step %s attempt %s boot %s after %s s (%s)' % (h['step'], h['att'], h['boot'], h['after_s'], h['kind']) for h in r['hangs']] + ['']
        L += ['## Steps (provenance: kit %s, board %s)' % (r['kit_id'], r['board']), '', '| nn | id | verdict | boot | attempts | text |', '|---|---|---|---|---|---|']
        for s in r['steps']:
            att = ' / '.join('%s:%s' % (a['att'], a['verdict'] or 'no END') for a in s['attempts']) or '-'
            L.append('| %s | %s%s | **%s** | %s | %s | %s %s |' % (s['nn'], s['id'], ' (fixture)' if s['fixture'] else '', s['verdict'], s['boot'] or '-', att, s['text'], ' '.join(s['why'])))
        L += ['', '## Per-boot card checks', '', '| card boot | check | status | detail |', '|---|---|---|---|']
        for c in r['boot_checks']:
            L.append('| %s | %s | **%s** | %s |' % (c['boot'], c['id'], c['status'], c['detail'][:300]))
        L += ['', '## Monitor / identity checks (rs232-suite, read-only)', '', '| host boot | check | status | detail |', '|---|---|---|---|']
        for c in r['identity_checks']:
            L.append('| %s | %s | **%s** | %s |' % (c['boot'], c['id'], c['status'], c['detail'][:300]))
        if r['bad_frames']:
            L += ['', '## Frames refused (bad sum / malformed)', ''] + ['- t=%.1f %s: `%s`' % (b['t'], b['bad'], b['raw'][:100]) for b in r['bad_frames']]
        L += ['', '## HUMAN items (never done by RUNALL; see HUMAN.TXT on the card)', ''] + ['- %s **HUMAN** %s: %s -> %s' % (h['id'], h['title'], h['look'], h['result']) for h in r['human']]
        L += ['', 'Raw evidence next to this file: serial-all.bin (every byte), serial-all.log, frames.jsonl, suite-bootNN/ (rs232-suite output per boot).', '']
        (self.dir / 'report.md').write_text('\n'.join(L), encoding='ascii', errors='replace')


def d50_from_parsed(pj):
    """D50: after POST, CMOS 14h bit 1 equals INT 11h bit 1 (BDA 40:10).  Both read through the monitor; read-only."""
    try:
        cmos = bytes.fromhex(pj['monitor']['cmos']['data_hex'])
        bda = bytes.fromhex(pj['monitor']['bda']['data_hex'])
    except (KeyError, TypeError, ValueError):
        return {'status': CNR, 'detail': 'cmos or bda dump not available from the monitor', 'fpu': None}
    c, e = (cmos[0x14] >> 1) & 1, (bda[0x10] >> 1) & 1
    return {'status': PASS if c == e else FAIL, 'detail': 'CMOS 14h = %02X (bit 1 = %d), INT 11h word low byte = %02X (bit 1 = %d)' % (cmos[0x14], c, bda[0x10], e), 'fpu': e}


def verify_card(path, expected):
    """Offline: the \\RESULTS folder copied back from the card.  MANIFEST.TXT / BOOTnn\\KIT.CRC vs the staged list; SUMMARY.TXT frames re-checked."""
    p = pathlib.Path(path)
    out = []
    exp_files = {k.upper(): [x.upper() for x in v] for k, v in expected['kit_files'].items()}
    man = p / 'MANIFEST.TXT'
    if not man.exists():
        out.append(('MANIFEST', CNR, 'no MANIFEST.TXT in %s (the run did not finish, or the folder is incomplete)' % p))
    else:
        try:
            text = man.read_text(encoding='ascii')
        except (OSError, UnicodeDecodeError) as e:
            out.append(('MANIFEST', CNR, 'MANIFEST.TXT unreadable: %s' % e)); text = None
        n_bad = 0; seen = {}
        unreadable = text is None
        text = text or ''
        for ln in text.splitlines():
            f = parse_frame(ln)
            if f is None: continue
            if 'bad' in f: n_bad += 1; continue
            m = re.match(r'crc=([0-9A-Fa-f]{8}) size=([0-9A-Fa-f]{8}) (\S+)', f['text'])
            if f['id'] == 'KIT' and m: seen.setdefault(f['boot'], {})[m.group(3).upper()] = m.group(1).upper()
        if not unreadable and not seen:        # absence is not a pass: an EMPTY manifest holds no kit hash frames either
            out.append(('MANIFEST', CNR, 'MANIFEST.TXT holds no kit hash frames (empty or unreadable manifest)'))
        for b, got in sorted(seen.items()):
            bad = [n for n in got if n in exp_files and got[n] not in exp_files[n]]
            missing = sorted(set(exp_files) - set(got))
            out.append(('KITHASH boot %s' % b, FAIL if (bad or missing) else PASS, ('mismatch %s missing %s' % (bad, missing)) if (bad or missing) else 'all %d equal the staged list' % len(exp_files)))
        if n_bad: out.append(('MANIFEST', FAIL, '%d frame(s) with a bad sum' % n_bad))
    summ = p / 'SUMMARY.TXT'
    if not summ.exists():
        out.append(('SUMMARY', CNR, 'no SUMMARY.TXT'))
    else:
        n = bad = 0
        for ln in summ.read_text(encoding='ascii', errors='replace').splitlines():
            f = parse_frame(ln)
            if f is None: continue
            n += 1; bad += 1 if 'bad' in f else 0
        out.append(('SUMMARY', FAIL if bad else (PASS if n else CNR), '%d frames, %d with a bad sum' % (n, bad) + ('' if n else ' (no frames: nothing was verified)')))
    # evidence files vs their recorded CRC (BOOTnn\<step>.CRC lists)
    crcs = [c for c in sorted(p.glob('BOOT*/*.CRC')) if c.name != 'KIT.CRC']
    if not crcs:
        out.append(('EVIDENCE', CNR, 'no BOOTnn/<step>.CRC evidence lists in the copy: no evidence file was verified'))
    n_ev = 0
    for crc in crcs:
        for ln in crc.read_text(encoding='ascii', errors='replace').splitlines():
            f = parse_frame(ln)
            if f is None: continue
            if 'bad' in f:
                out.append(('EVIDENCE %s' % crc.name, FAIL, 'a frame with a bad sum in the evidence list (the list itself is damaged)')); continue
            m = re.match(r'crc=([0-9A-Fa-f]{8}) size=([0-9A-Fa-f]{8}) (\S+)', f['text'])
            if not m: continue
            if not re.fullmatch(r'[A-Z0-9]+', f['id']):      # M14 T2: the step id becomes a path component below; a card file cannot steer it out of the copy (separators, drive letters, dot-dot)
                out.append(('EVIDENCE %s' % crc.name, FAIL, 'step id %r in the evidence list is not [A-Z0-9]+: refused, no file was opened for it' % f['id'])); continue
            fn = p / crc.parent.name / f['id'] / pathlib.Path(m.group(3).replace('\\', '/')).name
            if not fn.exists():
                out.append(('EVIDENCE %s' % fn.name, FAIL, 'listed in %s but missing in the copy' % crc.name)); continue
            if fn.name.upper() == 'KEYFEED.LOG': continue      # excluded from the compare, so not counted (M13 security review F1: a list of only KEYFEED.LOG verified nothing)
            n_ev += 1
            c = '%08X' % (zlib.crc32(fn.read_bytes()) & 0xFFFFFFFF)
            if c != m.group(1).upper():
                out.append(('EVIDENCE %s' % fn.name, FAIL, 'CRC %s != recorded %s (changed after the step)' % (c, m.group(1))))
    if n_ev and not any(n.startswith('EVIDENCE') and s == FAIL for n, s, _ in out):     # M13 card rehearsal (R2-EVPASS): a passing check is named, with its count
        out.append(('EVIDENCE', PASS, '%d evidence file(s) re-hashed equal their recorded CRC (%d list(s); KEYFEED.LOG excluded from the compare)' % (n_ev, len(crcs))))
    if crcs and not n_ev and not any(n.startswith('EVIDENCE') for n, s, _ in out):
        out.append(('EVIDENCE', CNR, 'the %d evidence list(s) hold no verifiable entry (empty or unparsable): no evidence file was verified' % len(crcs)))
    return out


def dry_run(exp, a):
    steps = [s for s in exp['steps'] if a.fixtures or not s['fixture']]
    print('bench-host --dry-run: nothing is opened. Plan for kit %s (board %s)' % (exp['kit_id'], exp.get('board')))
    print('  port %s, %d baud 8N1, card COM1 9600 (BK.COM programs 9600)' % (a.port, a.baud))
    ep = exp.get('rom')
    print('  candidate ROM: %s' % (a.rom_image or (ep and ep['path']) or 'NONE GIVEN -> ROM identity will be COULD-NOT-RUN'))
    print('  at every POST banner: ATLAS! break-in, READ-ONLY monitor commands (rs232-suite run_suite), crc32 + sum vs the image, CMOS checksum, IVT V05, coprocessor bits (CMOS 14h bit 1 == INT 11h bit 1), then boot.')
    print('  writes to the machine: %s' % ('ONLY on the first boot (--allow-write: RAM scratch, A20, port 80h)' if a.allow_write else 'none (no --allow-write)'))
    print('  per-boot card checks: kit id, CRC-32 of %d executables/scripts, ROM CRC-32 read directly by the card' % len(exp['kit_files']))
    print('  %-3s %-7s %-5s %-8s %s' % ('nn', 'id', 'phase', 'timeout', 'what'))
    tot = 0
    for s in steps:
        tot += s['timeout_s']
        print('  %-3s %-7s %-5s %6ds  %s%s' % (s['nn'], s['id'], s['phase'], s['timeout_s'], s['title'], ('  [RUNALL %s]' % s['optional']) if s['optional'] else ''))
    print('  worst-case sum of the step timeouts: %d s (%.1f h); a normal run is far shorter' % (tot, tot / 3600.0))
    print('  hard hang: prints HARD HANG, waits up to %d s for the next POST, then abandons the run (report written either way)' % a.hang_wait)
    print('  human-only items (always pending): %s' % ', '.join(h[0] for h in P.HUMAN_ITEMS))
    return 0


def make_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--port', default='COM6', help='COM6, or pipe:NAME for an 86Box named pipe')
    ap.add_argument('--baud', type=int, default=9600)
    ap.add_argument('--rom-image', help='COMBINED 64 KB image of the candidate (parameter: the M12 candidate path)')
    ap.add_argument('--expected', default=str(ROOT / 'build' / 'benchkit' / 'M12-EXPECTED.json'), help='written by tools/benchkit/mkcard.py')
    ap.add_argument('--out', default=str(ROOT / 'results' / 'bench'))
    ap.add_argument('--target', default='pb686')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--no-monitor', action='store_true', help='never break into the monitor (listen to the markers only)')
    ap.add_argument('--after-plug-on', action='store_true', help='host boot 1 follows a plug-on: rs232-suite P06 tolerates one leading 00h on that boot only')
    ap.add_argument('--allow-write', action='store_true', help='the rs232-suite restoring write tests on the FIRST boot only; not for the main run')
    ap.add_argument('--fixtures', action='store_true', help='the card was started with RUNALL SELFTEST: judge the fixture steps (they are DESIGNED to FAIL/PASS as stated)')
    ap.add_argument('--expect-fpu', choices=('any', 'present', 'absent'), default='any')
    ap.add_argument('--wait-power', type=float, default=600, help='seconds to wait for the first POST banner or frame')
    ap.add_argument('--boot-timeout', type=float, default=240, help='seconds from a POST banner to the card BOOT frame before HARD HANG is reported')
    ap.add_argument('--hang-wait', type=float, default=3600, help='seconds to wait for a human reset after a HARD HANG before abandoning the run')
    ap.add_argument('--settle', type=float, default=8.0, help='seconds of quiet after RUN END before the report is written')
    ap.add_argument('--timeout-scale', type=float, default=1.0, help='multiply every step timeout (a slower machine)')
    ap.add_argument('--overall-timeout', type=float, default=0)
    ap.add_argument('--max-boots', type=int, default=8)
    ap.add_argument('--resume', metavar='RUNDIR', help='continue an earlier run directory (refused if its schema/kit differ)')
    ap.add_argument('--force-resume', action='store_true', help='resume although the saved state is from other code; recorded in the report')
    ap.add_argument('--verify-card', metavar='RESULTSDIR')
    ap.add_argument('--pipe-reconnect', action='store_true', help='86Box only: re-open the named pipe when the emulator is restarted (stands in for a human reset)')
    ap.add_argument('--selftest', action='store_true')
    return ap.parse_args(argv)


def load_expected(path):
    try:
        e = json.loads(pathlib.Path(path).read_text())
    except (OSError, ValueError) as ex:
        print('COULD-NOT-RUN: %s unreadable (%s). Run tools/benchkit/mkcard.py first.' % (path, ex)); return None
    return e


def scale_refusals(exp, scale):
    """M15: the plan's refusals for SCALE, from the expected list's steps (wd_need_s; an expected list without it pins nothing)."""
    return P.scale_refusals([P.Step(s['nn'], s['id'], s['title'], s['phase'], s['timeout_s'], wd_need_s=s.get('wd_need_s')) for s in exp['steps']], scale)


def check_resume(run_dir, exp, force):
    """(9): a state written by other code is refused unless a human overrides."""
    st = pathlib.Path(run_dir) / 'state.json'
    try:
        s = json.loads(st.read_text())
    except (OSError, ValueError) as e:
        return False, 'REFUSED: %s unreadable (%s)' % (st, e)
    why = []
    if s.get('host_schema') != HOST_SCHEMA: why.append('host schema %r != %r' % (s.get('host_schema'), HOST_SCHEMA))
    if s.get('frame_schema') != P.SCHEMA: why.append('frame schema %r != %r' % (s.get('frame_schema'), P.SCHEMA))
    if s.get('kit_id') != exp['kit_id']: why.append('kit %r != staged %r' % (s.get('kit_id'), exp['kit_id']))
    if why and not force:
        return False, 'REFUSED to resume %s: %s. Start a new run, or use --force-resume (recorded in the report).' % (run_dir, '; '.join(why))
    return True, ('forced over: ' + '; '.join(why)) if why else 'state compatible'


def main(argv=None):
    a = make_args(argv)
    if a.selftest:
        sys.path.insert(0, str(ROOT / 'tests'))
        import test_m12_benchkit
        return test_m12_benchkit.run_all()
    exp = load_expected(a.expected)
    if exp is None:
        return 2
    if a.verify_card:
        rows = verify_card(a.verify_card, exp)
        for n, s, d in rows: print('%-14s %-34s %s' % (s, n, d))
        fails = any(s == FAIL for _, s, _ in rows)
        return 1 if fails else (2 if any(s == CNR for _, s, _ in rows) or not rows else 0)
    if a.dry_run:
        return dry_run(exp, a)
    refused = scale_refusals(exp, a.timeout_scale)
    if refused:      # M15: a scale under which a watchdog-pinned step cannot finish is refused before anything starts
        for r in refused: print('REFUSED --timeout-scale %g: %s' % (a.timeout_scale, r))
        return 2
    suite = load_suite()
    clk = suite.RealClock()
    run_dir = pathlib.Path(a.resume) if a.resume else pathlib.Path(a.out) / ('bench-%s' % datetime.datetime.now().strftime('%Y%m%d-%H%M%S'))
    forced = False
    if a.resume:
        ok, msg = check_resume(run_dir, exp, a.force_resume)
        print(msg)
        if not ok:
            return 2
        forced = a.force_resume and msg.startswith('forced')
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / 'state.json').write_text(json.dumps({'host_schema': HOST_SCHEMA, 'frame_schema': P.SCHEMA, 'kit_id': exp['kit_id'], 'host_commit': git_commit(), 'argv': sys.argv[1:],
                                                    'rom_image': a.rom_image}, indent=1))
    if a.port.lower().startswith('pipe:'):
        ep = suite.PipeEndpoint(a.port[5:], clk)
    else:
        ep = suite.SerialEndpoint(a.port, a.baud, clk)
    host = BenchHost(a, ep, clk, exp, run_dir, suite)
    host.resumed = bool(a.resume)
    host._started_iso = datetime.datetime.now().isoformat(timespec='seconds')
    if a.resume:
        for ln in (run_dir / 'frames.jsonl').read_text().splitlines() if (run_dir / 'frames.jsonl').exists() else []:
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            if 'bad' not in d:
                host._frame(d)
        host.notes.append('resumed from %s with %d earlier frames' % (run_dir, len(host.frames)))
        if forced: host.notes.append('FORCED resume: saved state came from other code')
    try:
        host.run()
    except KeyboardInterrupt:
        host.notes.append('interrupted by the operator'); host.finalize()
    finally:
        host.tee.close()
    return host.result['exit_code']


if __name__ == '__main__':
    sys.exit(main())
