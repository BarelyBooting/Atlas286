# SPDX-License-Identifier: MIT
"""The Suntac chipset body (src/chipset/suntac) and its ops, under Unicorn, on a model written from the data sheets and a board manual.
python tests/test_suntac.py [board ...]   (default: every board whose profile names the suntac body)   Exit 0 all PASS, 1 any FAIL, 2 could not run.
Evidence label U: a model, not iron, and the only chipset evidence there is: no board has run this code. Model and firmware come from the same pages, so this cannot show
that the pages are right.

THE MODEL ("sheet" = G S Technology data sheets, book pages; "manual" = HT-286 Installation Manual): memory modes 0-7 by pins (sheet p. 20); EMS port by pin, E8h or 98h (sheet
p. 40); R0 = its own port address A9-A3 in bits 6-0, written bit 7 = may be read, read bit 7 = 1 until the write has been passed on (manual p. 14, p. 17); refresh is asked
for by timer channel 1 (OUT1, sheet p. 15), taken to start when POST has loaded that counter.
ASSUMED, the documents do not say: bits 6-0 read back as written; the transfer happens in the first refresh; R0 before any write reads FFh; registers survive a CPU reset;
WORST CASE, an inference and not a statement of the manual: a refresh that starts before R0 was written leaves no RAM. With that off (strict=False) the write changes nothing.
NOT MODELLED: timing, parity, EMS pages, A20.

S1 cold start in each memory mode   S2 the write comes before refresh, before any RAM access, once per pass, and nothing else goes to E8-EFh or 98-9Fh
S3 the ports written are those of the ibm5170 image plus the one   S4 warm start, refresh running, EMS in use   S5 resume (CMOS 0Fh = 0Ah): RAM and EMS registers unchanged
S6 other boards: nothing at the port, plain storage at the port (a page register), RAM that does not need the write: POST completes, the line says NOT confirmed
S7 the board has the other EMS port: the write misses, and what follows in the worst case and without it
RED (scratch copies): R1 no write; R2 the write only after refresh has started; R3 bit 7 not set; R4 the other port's value; R5 a second register written; R6 a write to the
other port as well; R7 a POST line that always confirms."""
import sys, os, re, json, mmap, ctypes, shutil, tempfile, subprocess, pathlib, collections
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from harness import *

tally = collections.Counter()
KB, TRAP = 1024, 0x5000
MODES = {0: (512, 0), 1: (640, 0), 2: (640, 384), 3: (640, 0), 4: (640, 1408), 5: (640, 0), 6: (640, 3456), 7: (640, 0)}     # sheet p. 20: base KB, extended KB
VALUE = {0xE8: 0x9D, 0x98: 0x93}                                                            # manual p. 14
WINDOWS = set(range(0xE8, 0xF0)) | set(range(0x98, 0xA0))


def build(board, *edits):
    """a scratch copy of the tree with edits (file, pattern, text), each matching exactly once, built with a symbol map: image, symbols"""
    d = pathlib.Path(tempfile.mkdtemp(prefix='suntac-'))
    try:
        for s in ('src', 'boards', 'tools'):
            shutil.copytree(ROOT / s, d / s, ignore=shutil.ignore_patterns('__pycache__'))
        for rel, a, b in edits:
            t, n = re.subn(a, b, (d / rel).read_text(), flags=re.M)
            assert n == 1, 'the edit of %s matched %d times' % (rel, n)
            (d / rel).write_text(t)
        env = dict(os.environ, ATLAS_NASM_DEFS='-DSYMMAP -DATLAS_EXT_PROBE', ATLAS_BUILD_DATE='2026-12-24')
        r = subprocess.run([sys.executable, str(d / 'tools/build.py'), 'boards/' + board], cwd=d, env=env, capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError((r.stdout + r.stderr)[-400:])
        cfg = json.loads((d / 'boards' / board / 'board.json').read_text())
        out = d / 'build' / cfg['name']
        syms = {m.group(2): int(m.group(1), 16) for m in re.finditer(r'^\s*[0-9A-Fa-f]+\s+([0-9A-Fa-f]+)\s+(\S+)\s*$', (out / 'symbols.map').read_text(), re.M)}
        return (out / cfg['output']).read_bytes(), syms
    finally:
        shutil.rmtree(d, ignore_errors=True)


def check(name, ok, msg='', cnr=False):
    st = 'COULD-NOT-RUN' if cnr else ('PASS' if ok else 'FAIL')
    tally[st] += 1
    print(st, name, '|', msg, flush=True)


class Suntac(Machine):
    """pin: the EMS port the board is wired for, None = no Suntac chip. other: what answers at the two EMS windows apart from R0: None nothing (FFh), 'latch' plain storage"""
    def __init__(self, b, pin=0xE8, mode=2, strict=True, other=None, running=False, r0=None, ems=(), code=0, sysflag=False, ram=()):
        self.pin, self.mode, self.strict, self.other = pin, mode, strict and pin is not None, other
        self.port, self.r0, self.ren, self.pending = pin, r0, r0 is not None, False         # port: where the chip answers now
        self.ems = dict(ems)                                                                # R2-R7, write only
        self.running, self.ctl, self.good, self.latch = running, False, True, {}
        self.wr, self.outs, self.early, self.touched = [], set(), [], False
        img, syms = b
        c = cmos_default(); c[0x0F] = code
        super().__init__(img, syms, c, ram_kb=1024)
        self.buf = mmap.mmap(-1, 0x600000)
        self.ptr = ctypes.addressof(ctypes.c_char.from_buffer(self.buf))
        self.uc.mem_unmap(0, 0xA0000)
        self.base, self.ext = MODES[mode]
        self.map(self.base * KB)
        if self.ext:
            self.uc.mem_map_ptr(0x100000, self.ext * KB, UC_PROT_ALL, self.ptr + 0x100000)
        if sysflag:
            self.kbc_status |= 4
        self.add_card(0x3D4)
        if 'mon_window' in syms: self.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')          # no timer in the model
        for a, v in ram:
            self.buf[a:a + len(v)] = v
        self.hk = self.uc.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, self._touch, None, 0, 0x9FFFF)

    def map(self, low):
        if low:
            self.uc.mem_map_ptr(0, low, UC_PROT_ALL, self.ptr)
        if low < 0xA0000:
            self.uc.mmio_map(low, 0xA0000 - low, lambda uc, a, size, ud: (1 << 8 * size) - 1, None, lambda *a: None, None)

    def _touch(self, *a):            # the first RAM access of a run; one is enough
        self.touched = True
        self.uc.hook_del(self.hk)

    def start(self):                 # the first refresh: it passes R0 on; without a write there is nothing sane to pass on
        self.running = True
        if self.r0 is None and self.strict:
            self.good = False
            self.uc.mem_unmap(0, 0xA0000)
            self.map(0)
            if self.ext:
                self.uc.mem_unmap(0x100000, self.ext * KB)
        self.pending = False

    def _in(self, uc, port, size, ud):
        if port in WINDOWS:
            if self.port is not None and port == self.port:
                return 0xFF if not self.ren else (0x80 if self.pending else 0) | self.r0 & 0x7F
            return self.latch.get(port, 0xFF) if self.other == 'latch' else 0xFF
        return super()._in(uc, port, size, ud)

    def _out(self, uc, port, size, val, ud):
        self.outs.add(port)
        val &= 255
        if port in WINDOWS:
            self.wr.append((port, val, self.resets, self.running))
            if self.touched and self.resets == 1:
                self.early.append(port)
            if self.port is not None and port == self.port:
                self.r0, self.ren, self.pending = val, bool(val & 0x80), True
                self.port = (val & 0x7F) << 3
                if self.running:
                    self.pending = False
            elif self.port is not None and self.port < port < self.port + 8:
                self.ems[port - self.port] = val
            else:
                self.latch[port] = val
            return
        if port == 0x43:
            self.ctl = val >> 6 == 1
        elif port == 0x41 and self.ctl and not self.running:
            self.start()
        super()._out(uc, port, size, val, ud)


def run(b, until=None, **k):
    m = Suntac(b, **k)
    before, e0 = bytes(m.buf), dict(m.ems)
    end = until or 0xF0000 + b[1]['post_setup_hook']
    cs, ip = m.boot(end, max_insn=120_000_000, max_resets=40)
    m.done = (cs << 4) + ip == end
    m.size = int.from_bytes(m.buf[0x413:0x415], 'little'), m.cmos[0x30] | m.cmos[0x31] << 8
    m.same, m.kept = before == bytes(m.buf), e0 == m.ems
    m.text = re.sub(' +', ' ', bytes(m.uc.mem_read(0xB8000, 4000))[::2].decode('latin-1'))  # screen-textonly: POST report and notice texts only; no colour is asserted here
    return m


def say(m):
    line = re.search(r'Chipset:.{0,95}', m.text)
    return 'done=%s post=%02X base=%d ext=%d resets=%d ram=%s port=%s R0=%s writes=%s %r' % (m.done, getattr(m, 'last_post', 0), *m.size, m.resets, m.good,
        m.port and '%02X' % m.port, m.r0 is not None and '%02X' % m.r0, ['%02X:%02X@%d%s' % (p, v, n, '+' if r else '') for p, v, n, r in m.wr][:6], line and line.group(0))


def ours(m, port):                   # exactly one write per pass through the reset entry, of the documented value, and nothing else in either window
    return [w[:3] for w in m.wr] == [(port, VALUE[port], n + 1) for n in range(m.resets)]


def good(m, port, mode):
    b, e = MODES[mode]
    return m.done and m.good and m.size == (b - 1, e) and ours(m, port) and not m.wr[0][3] and not m.early and 'R0 reads %02X (confirmed)' % (VALUE[port] & 0x7F) in m.text


PLAIN = [(0x472, b'\x34\x12')]
EMS = {2: 0xA0, 3: 0xC0, 4: 40, 5: 41, 6: 42, 7: 43}                                        # a driver's settings (manual p. 15, p. 17)


def resume(b, port, **k):
    pat = bytes((i * 7 + (i >> 8)) & 255 for i in range(0x90000 - 0x6000))
    return run(b, until=TRAP, pin=port, mode=3, running=True, r0=VALUE[port], ems=EMS, code=0x0A, sysflag=True,
               ram=[(0x6000, pat), (0x467, TRAP.to_bytes(2, 'little') + b'\0\0'), (TRAP, b'\xEB\xFE')], **k)


def main():
    pat = r'^%include "src/chipset/suntac/port-(e8|98)\.inc"'
    prof = {p.parent.name: re.search(pat, p.read_text(), re.M) for p in (ROOT / 'boards').glob('*/profile.inc') if 'src/chipset/suntac/suntac.asm' in p.read_text()}
    boards = sys.argv[1:] or sorted(prof)
    if not boards:
        check('population: a board with the suntac body', False, 'none', cnr=True)
    for bd in boards:
        if not prof.get(bd):
            check('%s: its profile names one EMS port' % bd, False, 'no port-e8.inc or port-98.inc'); continue
        tag = prof[bd].group(1)
        P = int(tag, 16); V = VALUE[P]; Q = 0xE8 + 0x98 - P                                 # this board's port and value, the other port
        inc, ops, body, post = 'src/chipset/suntac/port-%s.inc' % tag, 'src/chipset/suntac/ops.inc', 'src/chipset/suntac/suntac.asm', 'src/core/post.asm'
        gone = (post, r'^        CS_EARLY\b[^\n]*\n', '')
        out = r'^        out 0x%02X, al\n' % P
        jobs = dict(shipped=(), r1=(gone,), r2=(gone, (body, r'^chipset_init:\n', 'chipset_init:\n        SUNTAC_R0_OUT\n')),
                    r3=((inc, r'^(%%define SUNTAC_R0) 0x%02X$' % V, r'\1 0x%02X' % (V & 0x7F)),), r4=((inc, r'^(%%define SUNTAC_R0) 0x%02X$' % V, r'\1 0x%02X' % VALUE[Q]),),
                    r5=((inc, out, '        out 0x%02X, al\n        mov al, 0xA0\n        out 0x%02X, al\n' % (P, P + 2)),),
                    r6=((inc, out, '        out 0x%02X, al\n        out 0x%02X, al\n' % (P, Q)),), r7=((body, r'^        je \.p$', '        jmp short .p'),))
        B = {}
        with ThreadPoolExecutor(3) as ex:
            fut = {k: ex.submit(build, bd, *v) for k, v in jobs.items()}
            fut['at'] = ex.submit(build, 'ibm5170')
            for k, f in fut.items():
                try:
                    B[k] = f.result()
                except Exception as e:
                    check('%s build %s' % (bd, k), False, str(e)[:300], cnr=True)
        if len(B) != len(fut):
            continue
        s = B['shipped']
        for mode in MODES:
            m = run(s, pin=P, mode=mode)
            check('S1 S2 %s: memory mode %d, %d KB base and %d KB extended; one write of %02Xh, before refresh and RAM; confirmed' % (bd, mode, *MODES[mode], V), good(m, P, mode), say(m))
        m, a = run(s, pin=None), run(B['at'], pin=None)
        check('S3 %s: ports written = those of the ibm5170 image plus %02Xh' % (bd, P), m.done and a.done and m.outs - a.outs == {P} and not a.outs - m.outs and len(a.outs) > 10,
              'only here %s, only there %s, common %d' % (['%X' % p for p in m.outs - a.outs], ['%X' % p for p in a.outs - m.outs], len(m.outs & a.outs)))
        m = run(s, pin=P, mode=3, running=True, r0=V, ems=EMS, sysflag=True, ram=PLAIN)
        check('S4 %s: warm start with refresh running and EMS in use: POST completes, the same value written once, R2-R7 not touched' % bd,
              m.done and m.good and m.size[0] == 639 and ours(m, P) and m.kept and m.r0 == V and '(confirmed)' in m.text, say(m))
        m = resume(s, P)
        check('S5 %s: resume 0Ah reaches the program: all RAM, R2-R7 and the port as they were' % bd, m.done and m.same and m.kept and m.port == P and ours(m, P), say(m))
        for nm, k in (('nothing at the port', {}), ('plain storage at the port, as a page register', dict(other='latch'))):
            m = run(s, pin=None, **k)
            check('S6 %s: another board, %s: POST completes, NOT confirmed' % (bd, nm), m.done and m.size == (639, 384) and ours(m, P) and 'NOT confirmed' in m.text, say(m))
        m = run(s, pin=Q)
        check('S7 %s: the board has its EMS port at %02Xh, worst case: no RAM, POST halts' % (bd, Q), not m.done and not m.good and m.r0 is None and ours(m, P), say(m))
        m = run(s, pin=Q, strict=False)
        check('S7 %s: the same if RAM does not need the write: POST completes, NOT confirmed, R0 still unwritten' % bd, m.done and m.r0 is None and 'NOT confirmed' in m.text, say(m))

        m = run(B['r1'], pin=P); check('RED R1 %s: without the write there is no RAM in the worst case' % bd, not good(m, P, 2) and not m.good and not m.wr, say(m))
        m = run(B['r1'], pin=P, strict=False); check('RED R1 %s: without the write, RAM not needing it: NOT confirmed' % bd, m.done and not good(m, P, 2) and 'NOT confirmed' in m.text, say(m))
        m = run(B['r2'], pin=P); check('RED R2 %s: a write after refresh has started is too late' % bd, not good(m, P, 2) and not m.good, say(m))
        m = run(B['r2'], pin=P, strict=False); check('RED R2 %s: the late write is seen as late' % bd, not good(m, P, 2) and bool(m.wr) and m.wr[0][3] and bool(m.early), say(m))
        m = run(B['r3'], pin=P); check('RED R3 %s: bit 7 not set, R0 cannot be read' % bd, not good(m, P, 2) and 'NOT confirmed' in m.text, say(m))
        m = run(B['r4'], pin=P); check('RED R4 %s: the value for the other port moves R0 away' % bd, not good(m, P, 2) and m.port == Q, say(m))
        m = run(B['r5'], pin=P); check('RED R5 %s: a second register written is seen' % bd, not good(m, P, 2) and m.ems.get(2) == 0xA0, say(m))
        m = run(B['r6'], pin=P); check('RED R6 %s: a write to the other port is seen' % bd, not good(m, P, 2) and any(w[0] == Q for w in m.wr), say(m))
        m = run(B['r7'], pin=None); check('RED R7 %s: a line that always confirms is seen' % bd, m.done and 'NOT confirmed' not in m.text and '(confirmed)' in m.text, say(m))
    print('PASS %d FAIL %d COULD-NOT-RUN %d' % (tally['PASS'], tally['FAIL'], tally['COULD-NOT-RUN']))
    sys.exit(1 if tally['FAIL'] else (2 if tally['COULD-NOT-RUN'] or not tally['PASS'] else 0))


if __name__ == '__main__':
    main()
