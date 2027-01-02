# SPDX-License-Identifier: MIT
"""Unicorn harness for the Atlas 286 universal BIOS image (M3). Loads a built 64 KB image at F0000h, emulates CMOS
(ports 70/71), the 8042 reset pulse, and RAM of a chosen size. Used for (a) POST + extended-memory probe/resume
flow and (b) scripted-key Setup runs. Symbols come from build/86box-neat/symbols.map (nasm [map symbols], -DSYMMAP)."""
import re, sys, os, pathlib, atexit, bisect, collections
from unicorn import *
from unicorn.x86_const import *

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import toolpaths
NASM = toolpaths.nasm()      # M14 T8: ATLAS_NASM overrides the default


# M18 AR-25 (D194): the balance-byte tripwire.  tools/build.py writes sum-balance bytes into every image: on a "lanes" board (pb686) one pad per quadrant
# (7FFC/7FFD/FFEC/FFED, or the free byte it names in "balance pad XXXX is in use: using YYYY"), plus the two bytes board.asm reserves at 0000h/0001h; on the
# others the last byte.  Their values follow from every other byte, so executing one is a runaway, never code: AR-22 (D193) found a RED build looping on
# 0000h/0001h for 60M instructions.  build() records the offsets per image (by sha1); every Machine made from that image hooks them, and the first fetch from
# one ends the emulation at once: Machine.trip = "executed balance byte at F000:XXXX", a FAIL line (an INFO line while TRIP_RED[0] is set, or when the
# image was built with a -DBUG_ define: a deliberate RED fixture, 2026-10-26), boot() stops following resets.  Images not made by build() have no recorded offsets and no tripwire.  No ROM byte changes.
BALANCE = {}
TRIP_RED = [False]


def balance_offsets(stdout, board, img):
    import json
    cfg = json.loads((ROOT / "boards" / board / "board.json").read_text())
    if cfg.get("balance") != "lanes":
        return (len(img) - 1,)
    import relcheck
    pads = {pad: pad for pad, _quad in relcheck.LANE_PADS}
    for m in re.finditer(r"balance pad ([0-9A-F]{4}) is in use: using ([0-9A-F]{4})", stdout):
        pads[int(m.group(1), 16)] = int(m.group(2), 16)
    return tuple(sorted({0, 1} | set(pads.values())))


def build(defs=(), out="build/86box-neat/test.bin", board="86box-neat"):
    import subprocess, os
    env = dict(os.environ, ATLAS_NASM_DEFS=" ".join(("-DSYMMAP", "-DATLAS_EXT_PROBE") + tuple(defs)))
    r = subprocess.run([sys.executable, str(ROOT / "tools/build.py"), "boards/" + board], env=env,
                       capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(r.stdout + r.stderr)
    import json
    cfg = json.loads((ROOT / "boards" / board / "board.json").read_text())
    import relcheck
    img = (ROOT / "build" / cfg["name"] / relcheck.output_name(cfg["output"], tuple(defs))).read_bytes()      # M15 STAMP: a fallback (-DM15_NO_*) writes its own file name
    syms = {}
    for line in (ROOT / "build" / cfg["name"] / "symbols.map").read_text().splitlines():
        m = re.match(r"\s*([0-9A-Fa-f]+)\s+([0-9A-Fa-f]+)\s+(\S+)\s*$", line)
        if m:
            syms[m.group(3)] = int(m.group(1), 16)
    if os.environ.get('STUBTRACE') or os.environ.get('ATLAS_COV'):
        _BOARD_OF[id(syms)] = board
        _DEFS_OF[id(syms)] = tuple(defs)
    import hashlib
    BALANCE[hashlib.sha1(img).digest()] = (balance_offsets(r.stdout, board, img), board, tuple(defs))
    return img, syms


def cmos_default(checksum=True):
    c = bytearray(128)
    c[0x0D] = 0x80
    c[0x0B] = 0x02
    c[0x32] = 0x20
    c[0x38] = 0xA2
    c[0x15], c[0x16] = 0x80, 0x02
    if checksum:
        fix_sums(c)
    return c


def fix_sums(c):
    s = sum(c[0x10:0x2E])
    c[0x2E], c[0x2F] = s >> 8 & 255, s & 255
    s = sum(c[0x38:0x3E])
    c[0x3E], c[0x3F] = s >> 8 & 255, s & 255


def sums_ok(c):
    s = sum(c[0x10:0x2E]); t = sum(c[0x38:0x3E])
    return (c[0x2E] << 8 | c[0x2F]) == s & 0xFFFF and (c[0x3E] << 8 | c[0x3F]) == t & 0xFFFF


def free_stub(img, need=16):
    """M12 (integration): the return / IRET stub of call() and int() must never be ROM code. It used to be the fixed F000:8000,
    which became live code as M12 grew the ROM, so a routine passing through it ended early and a test read half-run state.
    Returns the middle of the first run of >= need FFh bytes (never executed: free ROM space)."""
    run = 0
    for i, b in enumerate(img):
        run = run + 1 if b == 0xFF else 0
        if run == need:
            return i - need + 1 + need // 2
    raise AssertionError('no run of %d FFh bytes in the image for the harness stub' % need)


# ---- STUBTRACE=1 (env-gated, OFF in normal runs): count instruction fetches at the OLD fixed stub address F000:8000 (linear F8000) during a suite.
# Before M12 that address was free; it is ROM code now, so every fetch here is a spot where the old stop-at-F000:8000 harness would have cut a routine short.
# Reported at exit as "STUBTRACE <suite> board=<b> top=<routine the emu_start began in> at=<symbol+off of F000:8000> n=<fetches>".
# top = the symbol the current emu_start began at (an INT handler / call() target / 'reset' for POST); step-loops (count==1) report the stepped instruction's symbol.
OLD_STUB = 0xF0000 + 0x8000          # linear address of the old fixed stub F000:8000
_BOARD_OF = {}
_TRACE = collections.Counter()
def _sym_at(syms, off):
    items = sorted((v, k) for k, v in syms.items() if v < 0x10000)
    i = bisect.bisect_right([v for v, _ in items], off) - 1
    return '%s+%d' % (items[i][1], off - items[i][0]) if i >= 0 else '?'
def _stubtrace_attach(m, img):
    uc, rec = m.uc, {'top': 'unknown'}
    board = _BOARD_OF.get(id(m.syms), '?')
    items = sorted((v, k) for k, v in m.syms.items() if v < 0x10000)
    keys = [v for v, _ in items]
    def sym(lin):
        if not (0xF0000 <= lin < 0x100000): return 'ram:%05X' % lin
        i = bisect.bisect_right(keys, lin - 0xF0000) - 1
        return '%s+%d' % (items[i][1], lin - 0xF0000 - items[i][0]) if i >= 0 else '?'
    orig = uc.emu_start
    def emu_start(begin, until, timeout=0, count=0):
        rec['top'] = ('step:' if count == 1 else '') + ('reset' if begin == 0xFFFF0 else sym(begin))
        return orig(begin, until, timeout, count)
    uc.emu_start = emu_start
    where = sym(OLD_STUB)
    uc.hook_add(UC_HOOK_CODE, lambda uc_, a, sz, ud: _TRACE.update([(board, rec['top'], where)]), None, OLD_STUB, OLD_STUB)
def _stubtrace_report():
    suite = pathlib.Path(sys.argv[0]).name if sys.argv and sys.argv[0] else '?'
    if not _TRACE: print('STUBTRACE %s no fetch at F000:8000' % suite)
    for (b, top, where), n in sorted(_TRACE.items()):
        print('STUBTRACE %s board=%s top=%s at=%s n=%d' % (suite, b, top, where, n))
if os.environ.get('STUBTRACE'):
    atexit.register(_stubtrace_report)


# ---- ATLAS_COV=<directory> (env-gated, OFF in normal runs; M17 T2-2, D121): the STUBTRACE idea generalised from one address to the whole F000 ROM.
# Every Machine gets a UC_HOOK_BLOCK on F0000-FFFFF that records each executed basic block as (offset in F000, size); blocks are kept per IMAGE (sha1 of the 64 KB
# the Machine was built with, so a -DBUG_ build or an old image never mixes with the candidate's addresses). At exit the suite writes <dir>/<suite>-<pid>.json:
# {image key: {board, defs, blocks: [[off, size], ...]}}. tests/cov.py merges the files and maps them to symbols.map (tests/test_cov.py --s0 runs the S0 set this way).
# Cost: about 2.5x on a POST (MEASURED 2026-10-21, pb686 cold POST to INT 19h: 2.5 s -> 6.3 s). A block counts from its first instruction: a block cut short by
# emu_stop / an `until` address / a fault is counted whole (a small over-count, stated in the report). A Uc made outside Machine is not seen.
_DEFS_OF = {}
_COV = {}
def cov_attach(m, img, sink=None):
    """record the F000 blocks m executes into sink (default: the process-wide table dumped at exit); returns the image's entry {board, defs, blocks}"""
    import hashlib
    key = hashlib.sha1(bytes(img)).hexdigest()[:16]
    d = (_COV if sink is None else sink).setdefault(key, {'board': _BOARD_OF.get(id(m.syms), '?'), 'defs': list(_DEFS_OF.get(id(m.syms), ())), 'blocks': set()})
    add = d['blocks'].add
    m.uc.hook_add(UC_HOOK_BLOCK, lambda uc_, a, sz, ud: add((a - 0xF0000, sz)), None, 0xF0000, 0xFFFFF)
    return d
def _cov_dump():
    if not _COV: return
    import json
    out = pathlib.Path(os.environ['ATLAS_COV']); out.mkdir(parents=True, exist_ok=True)
    suite = pathlib.Path(sys.argv[0]).stem if sys.argv and sys.argv[0] else 'unknown'
    doc = {k: dict(board=v['board'], defs=v['defs'], blocks=sorted(v['blocks'])) for k, v in _COV.items()}
    (out / ('%s-%d.json' % (suite, os.getpid()))).write_text(json.dumps(doc))
if os.environ.get('ATLAS_COV'):
    atexit.register(_cov_dump)


class Machine:
    def __init__(self, img, syms, cmos, ram_kb=1024):
        self.syms, self.cmos = syms, cmos
        self.cards, self.crtc, self.cidx6845, self.extra = (), {}, {}, []
        self.ide = None              # M8: optional modelled IDE channel (tests/atapi_model.py)
        self.ide2 = None             # M18 FD-13: optional SECONDARY channel (170h-177h, 376h), the same models, ports given to it as 1F0h-1F7h / 3F6h; none: reads FFh
        self.post_com = None              # set by boot()
        self.cidx = 0
        self.cmos_writes = []        # (reg, value) for every OUT 71h
        self.resets = 0
        self.reset_req = False
        self.a20 = False
        self.kbc_out = None          # output-port value returned for D0h (None: old behaviour)
        self.out_written = []        # data bytes written after D1h
        self.kbd_cmd = None
        self.kbd_ack, self.led_expect, self.led_mask = True, False, None   # M9e: ACK EDh (LED command) like a keyboard
        self.kbc_status = 0x01       # port 64h read: OBF set, IBF clear, system flag (bit 2) clear = power-on
        self.scan_q = []             # scancodes returned by port 60h, in order, before the 55h default
        self.selftest = None         # M13: the answer to the 8042 self-test (AAh), queued behind whatever already waits when AAh is written (None: old behaviour)
        self.iftest = 0x00           # M15 KBR: the answer to the 8042 interface test (ABh), queued when ABh is written (00h = interface good; None = no answer)
        # M18 (D238, AR-56 item 3): a healthy board for the POST hardware checks (src/core/hwchk.asm); a test sets one of these False to inject that fault.
        #   refresh  port 61h bit 4 changes on every read made inside hw_chk's refresh loop (the refresh request toggle); elsewhere it reads as before (0),
        #            because code that reads 61h and writes it back would otherwise carry a bit that depends on how many reads came before (D239 item 2:
        #            test_m17_beep compares OUT logs across builds). Bits 0-1 (speaker gate and data) read back as last written, as on an AT (D239 item 2)
        #   pit0     port 40h counts (the existing +7 a read); False: it reads one value; 'hi': a latched count comes back as its high byte twice, the
        #            count falls by 2.4 per read of port 61h from 12F0h (one PB686, 2026-12-29)
        #   rtc      the RTC's update-in-progress flag (register 0Ah bit 7) reads set once in 32 reads of 0Ah
        #   irq0     the tick: while POST waits in hw_chk.tw with IF = 1 and the master PIC's bit 0 clear, every 8th pass adds 1 to 40:6Ch (the effect of
        #            an IRQ 0 handled by INT 08h; Unicorn has no timer, so nowhere else does the tick move, as before)
        #   romsum   boot() first sets one byte of the image's longest FFh run so that F000:0000-FFFF sums to 0 again after the test's own ROM patches (a RET
        #            at mon_window and so on), as a build containing those patches would; False leaves the sum as the patches made it
        self.n61 = self.n61_0 = 0; self.pitlat = 0x12F0       # reads of port 61h; where pit0 = 'hi' starts to count from 12F0h; the latched count
        self.refresh = self.pit0 = self.rtc = self.irq0 = self.romsum = True
        run = best = 0
        for i, b in enumerate(img):
            run = run + 1 if b == 0xFF else 0
            if run > best:
                best, self.romfix = run, i
        self.rf, self.p61o, self.pic_m, self.n0a, self.ntw = 0, 0, 0xFF, 0, 0
        self.nticks = 0              # ticks the irq0 model added (a test that pins the BDA tick count adds exactly these)
        self.rtc_upd = 0             # D240 item 2: > 0 = an RTC update in progress at the first access, lasting that many reads of register 0Ah (0: as before)
        self.rfwin = (0xF0000 + syms['hw_chk.rf'] - 8, 0xF0000 + syms['hw_chk.rfok']) if 'hw_chk.rf' in syms and 'hw_chk.rfok' in syms else (1, 0)
        self.uc = uc = Uc(UC_ARCH_X86, UC_MODE_16)
        uc.mem_map(0, int(os.environ.get('TEST_BASE_KB') or 640) * 1024)      # v0.95: less base memory for any suite (tests/priv.py BASE_KB)
        uc.mem_map(0xA0000, 0x20000)           # video
        uc.mem_map(0xC0000, 0x30000)           # option ROM area (fake VGA at C0000 supplied by caller)
        uc.mem_map(0xF0000, 0x10000)
        uc.mem_write(0xF0000, img)
        self.stub = free_stub(img)
        if ram_kb > 1024:
            uc.mem_map(0x100000, ((ram_kb - 1024) * 1024 + 0xFFFFF) // 0x100000 * 0x100000)
        uc.hook_add(UC_HOOK_INSN, self._in, None, 1, 0, UC_X86_INS_IN)
        uc.hook_add(UC_HOOK_INSN, self._out, None, 1, 0, UC_X86_INS_OUT)
        uc.hook_add(UC_HOOK_INTR, self._intr)
        uc.hook_add(UC_HOOK_MEM_READ_UNMAPPED | UC_HOOK_MEM_WRITE_UNMAPPED, self._unm)
        uc.hook_add(UC_HOOK_MEM_WRITE_PROT, lambda *a: True)
        import hashlib
        self.trip = None
        self.balance = BALANCE.get(hashlib.sha1(bytes(img)).digest())
        for o in (self.balance[0] if self.balance else ()):
            uc.hook_add(UC_HOOK_CODE, self._trip, None, 0xF0000 + o, 0xF0000 + o)
        if self.balance and 0xFFFF in self.balance[0]:        # an instruction at FFFFh fetches past F000's top: without RAM at 100000h the fetch faults first
            uc.hook_add(UC_HOOK_MEM_FETCH_UNMAPPED, lambda u, ac, ad, sz, v, d: self._trip(u, 0xFFFFF, 1, d) or False
                        if u.reg_read(UC_X86_REG_CS) == 0xF000 and u.reg_read(UC_X86_REG_EIP) == 0xFFFF else False)
        if 'hw_chk.tw' in syms:
            tw = 0xF0000 + syms['hw_chk.tw']
            uc.hook_add(UC_HOOK_CODE, self._tick, None, tw, tw)
        if os.environ.get('STUBTRACE'):
            _stubtrace_attach(self, img)
        if os.environ.get('ATLAS_COV'):
            cov_attach(self, img)

    def _in(self, uc, port, size, ud):
        if self.ide is not None and (0x1F0 <= port <= 0x1F7 or port == 0x3F6):
            return self.ide.rd(port, size)
        if 0x170 <= port <= 0x177 or port == 0x376:
            return self.ide2.rd(port ^ 0x80, size) if self.ide2 is not None else (0xFFFF if size == 2 else 0xFF)
        for b in self.cards:                          # 6845 model: index at base, data at base+1
            if port == b + 1:
                return self.crtc[b][self.cidx6845[b]]
        if port == 0x71:
            if self.rtc_upd > 0:                          # D240 item 2: an update in progress at the first access: UIP reads set and the time registers read
                r = self.cidx & 0x7F                      # FFh (mid-update) until register 0Ah has been read rtc_upd times (the update ends)
                if r == 0x0A:
                    self.rtc_upd -= 1
                    return self.cmos[0x0A] | 0x80
                if r in (0, 2, 4, 6, 7, 8, 9):
                    return 0xFF
            if (self.cidx & 0x7F) == 0x0A and self.rtc:
                self.n0a += 1
                if self.n0a % 32 == 0:
                    return self.cmos[0x0A] | 0x80
            return self.cmos[self.cidx & 0x7F]
        if port == 0x61:
            return (self.p61o & 3) | self.rfbit()
        if port == 0x64:
            return self.kbc_status
        if port == 0x60:
            if self.scan_q:
                return self.scan_q.pop(0)
            if self.kbc_out is not None and getattr(self, 'd0', False):
                self.d0 = False
                return self.kbc_out
            return 0x55
        if port == 0x40:
            if self.pit0 == 'hi':
                return self.pitlat >> 8
            if self.pit0:
                self.pit = (getattr(self, 'pit', 0) + 7) & 255
            return getattr(self, 'pit', 0)
        if 0x1F0 <= port <= 0x1F7 or port == 0x3F6:
            return 0xFF
        return 0

    def _out(self, uc, port, size, val, ud):
        if self.ide is not None and (0x1F0 <= port <= 0x1F7 or port == 0x3F6):
            self.ide.wr(port, val, size)
            return
        if 0x170 <= port <= 0x177 or port == 0x376:
            if self.ide2 is not None:
                self.ide2.wr(port ^ 0x80, val, size)
            return
        for b in self.cards:
            if port == b:
                self.cidx6845[b] = val & 31
                return
            if port == b + 1:
                self.crtc[b][self.cidx6845[b]] = val & 255
                return
            if port == b + 4:
                return
        if port == 0x43 and val & 0xF0 == 0:       # counter latch, counter 0
            self.pitlat = (0x12F0 - (self.n61 - self.n61_0) * 12 // 5) & 0xFFFF
        if port == 0x21:
            self.pic_m = val & 255
        elif port == 0x61:
            self.p61o = val & 255
        if port == 0x70:
            self.cidx = val & 0x7F
        elif port == 0x71:
            self.cmos[self.cidx & 0x7F] = val & 255
            self.cmos_writes.append((self.cidx & 0x7F, val & 255))
        elif port == 0x64:
            if val == 0xAA and self.selftest is not None:
                self.scan_q.append(self.selftest)
            if val == 0xAB and self.iftest is not None:
                self.scan_q.append(self.iftest)
            if val == 0xFE:
                self.reset_req = True
                uc.emu_stop()
            elif val == 0xD1:
                self.kbd_cmd = 0xD1
            elif val == 0xD0:
                self.d0 = True
            elif val == 0x60:
                self.kbd_cmd = 0x60
        elif port == 0x60 and self.kbd_cmd == 0xD1:
            self.a20 = bool(val & 2)
            self.out_written.append(val)
            self.kbd_cmd = None
        elif port == 0x60 and self.kbd_cmd == 0x60:      # M9b: command byte write; bit 2 = the 8042 system flag (status bit 2)
            self.kbc_status = (self.kbc_status & ~4) | (val & 4)
            self.kbd_cmd = None
        elif port == 0x60 and self.kbd_cmd is None and self.kbd_ack:      # M9e: the keyboard itself: EDh (set LEDs) and its mask byte are each ACKed with FAh
            if self.led_expect:
                self.led_expect = False; self.led_mask = val
            elif val == 0xED:
                self.led_expect = True
            elif val == 0xFF:                             # M15 KBR: reset: ACK, then the self-test (BAT) pass byte
                self.scan_q.extend((0xFA, 0xAA))
                return
            elif val != 0xF4:                             # M15 KBR: enable (F4h) is ACKed too; anything else is ignored, as before
                return
            self.scan_q.append(0xFA)
        elif port == 0x80:
            self.last_post = val

    def rfbit(self):                                      # M18 (D238): port 61h bit 4, the refresh request toggle (a fault leaves it still), inside hw_chk's loop only
        self.n61 += 1                    # both port 61h models (this one and memmodel.B1M) call this once a read
        if not self.rfwin[0] <= (self.uc.reg_read(UC_X86_REG_CS) << 4) + self.uc.reg_read(UC_X86_REG_EIP) <= self.rfwin[1]:
            return 0
        if self.refresh:
            self.rf ^= 0x10
        return self.rf

    def _tick(self, uc, addr, size, ud):                  # M18 (D238): the IRQ 0 model inside hw_chk's tick wait (see __init__)
        self.ntw += 1
        if self.irq0 and self.ntw % 8 == 0 and uc.reg_read(UC_X86_REG_EFLAGS) & 0x200 and not self.pic_m & 1:
            t = int.from_bytes(uc.mem_read(0x46C, 2), 'little')
            uc.mem_write(0x46C, ((t + 1) & 0xFFFF).to_bytes(2, 'little'))
            self.nticks += 1

    def _trip(self, uc, addr, size, ud):                  # M18 AR-25: see BALANCE
        if self.trip is None:
            self.trip = 'executed balance byte at F000:%04X' % (addr - 0xF0000)
            red = TRIP_RED[0] or any(d.startswith('-DBUG_') for d in self.balance[2])      # a -DBUG_ build is a deliberate RED fixture
            print('INFO' if red else 'FAIL', 'TRIPWIRE', self.trip, '| board %s, defs %s' % (self.balance[1], ' '.join(self.balance[2]) or 'none'))
        uc.emu_stop()

    def _unm(self, uc, access, addr, size, value, ud):    # open bus: reads FFh, writes ignored
        base = addr & ~0xFFF
        uc.mem_map(base, 0x1000, UC_PROT_READ)
        uc.mem_write(base, bytes([255]) * 0x1000)
        return True

    def _intr(self, uc, intno, ud):                       # Unicorn does not walk the real-mode IVT: do it here
        sp = uc.reg_read(UC_X86_REG_SP); ss = uc.reg_read(UC_X86_REG_SS)
        fl = uc.reg_read(UC_X86_REG_EFLAGS); cs = uc.reg_read(UC_X86_REG_CS); ip = uc.reg_read(UC_X86_REG_EIP)
        sp = (sp - 6) & 0xFFFF
        uc.mem_write((ss << 4) + sp, (ip & 0xFFFF).to_bytes(2, 'little') + cs.to_bytes(2, 'little') + (fl & 0xFFFF).to_bytes(2, 'little'))
        uc.reg_write(UC_X86_REG_SP, sp)
        off, seg = int.from_bytes(uc.mem_read(intno * 4, 2), 'little'), int.from_bytes(uc.mem_read(intno * 4 + 2, 2), 'little')
        uc.reg_write(UC_X86_REG_EFLAGS, fl & ~0x300)
        uc.reg_write(UC_X86_REG_CS, seg)
        uc.reg_write(UC_X86_REG_EIP, off)

    def reset(self):
        uc = self.uc
        self.resets += 1
        self.reset_req = False
        for r in (UC_X86_REG_AX, UC_X86_REG_BX, UC_X86_REG_CX, UC_X86_REG_DX, UC_X86_REG_SI, UC_X86_REG_DI,
                  UC_X86_REG_BP, UC_X86_REG_SP, UC_X86_REG_DS, UC_X86_REG_ES, UC_X86_REG_SS):
            uc.reg_write(r, 0)
        uc.reg_write(UC_X86_REG_CR0, 0)
        uc.reg_write(UC_X86_REG_CS, 0xF000)
        uc.reg_write(UC_X86_REG_EIP, 0xFFF0)

    def fake_vga(self):
        rom = bytearray(512)
        rom[0:4] = bytes([0x55, 0xAA, 1, 0xCB])          # 512 bytes, entry at +3 = RETF
        rom[511] = (-sum(rom)) & 255
        self.uc.mem_write(0xC0000, bytes(rom))

    def boot(self, until, max_insn=20_000_000, max_resets=64):    # B1: the RAM test adds a CPU reset per 1 MB session of extended memory (was 4)
        """Reset vector to `until` (linear address). Follows 8042 reset pulses (CPU reset, RAM kept)."""
        uc = self.uc
        self.fake_vga()
        if self.post_com is None and 'post_mirror' in self.syms:       # 0.94: every character POST prints, as COM1 gets it (the screen shows some lines as values of the report)
            self.post_com = bytearray(); a = 0xF0000 + self.syms['post_mirror']
            uc.hook_add(UC_HOOK_CODE, lambda u, ad, sz, ud: self.post_com.append(u.reg_read(UC_X86_REG_AX) & 255), None, a, a)
        for a, b in self.extra:
            uc.mem_write(a, b)
        if self.romsum:
            rom = bytes(uc.mem_read(0xF0000, 0x10000))
            s = sum(rom) & 255
            if s:
                uc.mem_write(0xF0000 + self.romfix, bytes([(rom[self.romfix] - s) & 255]))
        while True:
            self.reset()
            try:
                uc.emu_start(0xFFFF0, until, 0, max_insn)
            except UcError as e:
                self.err = (str(e), uc.reg_read(UC_X86_REG_CS), uc.reg_read(UC_X86_REG_EIP), uc.reg_read(UC_X86_REG_CR0), uc.reg_read(UC_X86_REG_ES))
                print('ERR', self.err); break
            if self.trip:                                 # M18 AR-25: a balance byte ran: the run ends here
                self.err = (self.trip, uc.reg_read(UC_X86_REG_CS), uc.reg_read(UC_X86_REG_EIP), uc.reg_read(UC_X86_REG_CR0), uc.reg_read(UC_X86_REG_ES))
                break
            if not self.reset_req or self.resets > max_resets:
                break
        return uc.reg_read(UC_X86_REG_CS), uc.reg_read(UC_X86_REG_EIP)

    def call(self, sym, max_insn=2_000_000, ret=None):
        """Call a near routine of F000 (real mode, BDA/IVT as left in RAM); stops at the return stub."""
        uc = self.uc
        if ret is None:
            ret = self.stub
        uc.reg_write(UC_X86_REG_SS, 0x30)
        uc.reg_write(UC_X86_REG_SP, 0x100 - 2)
        uc.mem_write(0x300 + 0x100 - 2, (ret).to_bytes(2, "little"))
        uc.reg_write(UC_X86_REG_CS, 0xF000)
        self.reset_req = False
        w = self.syms.get('int16.rds') if sym == 'setup_main' else None
        if w is not None:                                     # 0.94: Setup waits for a key that will not come (200 looks at an empty ring): nothing more happens, so do not run out the budget
            n = [0]

            def waits(uc, addr, size, ud):
                r = bytes(uc.mem_read(0x41A, 4)); n[0] = n[0] + 1 if r[:2] == r[2:] else 0
                if n[0] > 200: uc.emu_stop()
            h = uc.hook_add(UC_HOOK_CODE, waits, None, 0xF0000 + w, 0xF0000 + w)
        try:
            uc.emu_start(0xF0000 + self.syms[sym], 0xF0000 + ret, 0, max_insn)
        finally:
            if w is not None: uc.hook_del(h)

    def add_card(self, base):
        self.cards = self.cards + (base,)
        self.crtc[base] = [0] * 32
        self.cidx6845[base] = 0

    def int(self, n, ax=0, bx=0, cx=0, dx=0, bp=0, es=0, max_insn=2_000_000, ds=0x40, si=0):
        """Run INT n through the real-mode IVT as left by POST; returns AX/BX/CX/DX at the IRET stub."""
        uc = self.uc
        stub = self.stub
        for r, v in ((UC_X86_REG_AX, ax), (UC_X86_REG_BX, bx), (UC_X86_REG_CX, cx), (UC_X86_REG_DX, dx), (UC_X86_REG_BP, bp), (UC_X86_REG_ES, es),
                     (UC_X86_REG_DS, ds), (UC_X86_REG_SS, 0x30), (UC_X86_REG_SP, 0x100 - 6), (UC_X86_REG_SI, si), (UC_X86_REG_DI, 0)):
            uc.reg_write(r, v)
        uc.mem_write(0x300 + 0x100 - 6, stub.to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little') + (0x0002).to_bytes(2, 'little'))
        off, seg = int.from_bytes(uc.mem_read(n * 4, 2), 'little'), int.from_bytes(uc.mem_read(n * 4 + 2, 2), 'little')
        uc.reg_write(UC_X86_REG_CS, seg)
        uc.emu_start((seg << 4) + off, 0xF0000 + stub, 0, max_insn)
        return {k: uc.reg_read(v) for k, v in (('ax', UC_X86_REG_AX), ('bx', UC_X86_REG_BX), ('cx', UC_X86_REG_CX), ('dx', UC_X86_REG_DX), ('fl', UC_X86_REG_EFLAGS))}

    def mem(self, addr, n):
        return bytes(self.uc.mem_read(addr, n))
