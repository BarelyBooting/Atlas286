# SPDX-License-Identifier: MIT
"""M9f (iron F11): a stricter fake FDC and the upgraded FDTEST.COM, in Unicorn.  Unicorn + a MODEL of a real controller: nothing here ran on iron.

The M6b fake FDC (test_floppy_m6b.py) forgives what a real 765/82077 and a real drive do not.  RF below models, on a virtual clock that
advances one BDA tick per pass through the BIOS delay loops (fd_delay, fd_wait):
  * SPIN-UP: a transfer/READ ID command issued before the motor has run SPIN_MS (worst case: (ticks - 1) * 54.9 ms, because the first tick edge can come at once)
    never completes (no result, no IRQ 6), like a real controller waiting for index pulses from a disk that is not turning;
  * HEAD SETTLE: a FORMAT or WRITE begun before 15 ms (guaranteed, same worst-case rule) after the last step does not leave usable data (silent corruption);
  * the 8237: channel 2 mask, mode (transfer type), address, page, count and flip-flop, as the BIOS programs them; FORMAT TRACK reads its 4 bytes per sector from
    memory THROUGH that DMA state, and a track is only readable if the ID list the FDC wrote contains the C,H,R,N the READ asks for (else ST1 = No Data);
  * a track formatted at another data rate cannot be read at this one.
Each property check is driven in both directions: the current build, and the same image with ONE byte patched to break exactly that property (the RED).
Lines: PASS / FAIL (counted), OPEN (a property the current build does not meet; reported, not counted, see docs/M9f-floppy-audit.md), COULD-NOT-RUN (a RED whose
old source is not in this clone's history: T1d, the E13 RED half; exit 2 when nothing FAILed; added 2026-10-21, D120).
M9g: C3, D1, D2 (the three OPEN properties) are met by the M9g build and now PASS; their RED is the same property on the variant build with the M9g switch off (NO_G_SPIN / NO_G_SETTLE).
The model (everything above section A) is reused by tests/test_floppy_m9g.py, which executes this file up to that marker."""
import sys, os, re, subprocess, pathlib; sys.path.insert(0, 'tests')
from harness import *
from priv import P, PH
fails = 0
def check(name, ok, msg=''):
    global fails
    fails += not ok
    print('PASS' if ok else 'FAIL', name, '|', msg)
def opened(name, ok, msg=''):
    print('PASS' if ok else 'OPEN', name, '|', msg)
cnr_n = 0
def could_not_run(name, msg=''):
    """a check that could not run (2026-10-21, D120): a line the loop counts (^COULD-NOT-RUN) and exit 2, never folded into PASS"""
    global cnr_n
    cnr_n += 1
    print('COULD-NOT-RUN', name, '|', msg)
img, syms = build(tuple(sys.argv[1:]), board='pb686')
TICK_MS = 54.925

class RF(Machine):
    LEN = {0x03: 3, 0x07: 2, 0x08: 1, 0x0F: 3, 0x4A: 2, 0x46: 9, 0x45: 9, 0x4D: 6, 0x12: 2}
    def __init__(s, image, *a, spin_ms=450, settle_ms=15, spin_w=None, spin_r=None, **k):
        s.rate = 0; s.cmd = []; s.res = []; s.pos = 0; s.log = []; s.dor = 0; s.perp = []
        s.motor_t = None; s.step_t = None; s.trace = []; s.tracing = False; s.trk = {}
        s.spin_ms, s.settle_ms = spin_ms, settle_ms          # None = property not modelled
        s.spin_w, s.spin_r = spin_w, spin_r                  # M9g: separate spin-up needs for WRITE/FORMAT and READ/VERIFY/READ ID (None = spin_ms)
        s.icnt = None; s.last_w = None; s.gaps = []           # M9g: instruction counter (a list cell) -> instructions between an FDC data write and the next MSR read
        s.last_r = None; s.rgaps = []                         # M13 (RD2): the same after an FDC data READ
        s.imr = 0xBC; s.fmt_res = None; s.read_st1 = None    # 8259 mask (port 21h); a forced FORMAT result [ST0, ST1, ST2]; a forced ST1 for a read that finds no sector
        s.drop_r = set(); s.write_dead = False; s.wedge_after = None; s.nd_count = 0; s.dead = False   # a drive whose writes vanish; a controller that wedges after N failures
        s.dma = dict(ff=0, addr=0, cnt=0, mode=0, mask=1, page=0)
        super().__init__(image, *a, **k)
        s.wait_top = None
        for sym, op in (('fd_delay', b'\xa1\x6c\x00'), ('fd_wait', b'\xf6\x06\x3e\x00\x80')):   # virtual clock: +1 tick per pass through the loop top
            lo = syms[sym]; blk = bytes(image[lo:lo + 32]); a0 = lo + (blk.find(op) if sym == 'fd_wait' else blk.find(op, blk.find(op) + 1))     # the loop top is FOUND, not assumed: M9g put the IRQ 6 unmask in front of fd_wait's loop; fd_delay's is its SECOND read of 40:6C (M13 put an iteration cap in front)
            assert bytes(image[a0:a0 + len(op)]) == op, sym
            if sym == 'fd_wait': s.wait_top = a0
            s.uc.hook_add(UC_HOOK_CODE, s._tick, None, 0xF0000 + a0, 0xF0000 + a0)
    def _tick(s, uc, a, sz, ud):
        if a - 0xF0000 == s.wait_top and s.mem(0x43E, 1)[0] & 0x80: return     # IRQ 6 already there: this pass waits for nothing
        uc.mem_write(0x46C, ((s.tick() + 1) & 0xFFFF).to_bytes(2, 'little'))
    def tick(s): return int.from_bytes(s.mem(0x46C, 2), 'little')
    def irq(s): s.uc.mem_write(0x43E, bytes([s.mem(0x43E, 1)[0] | 0x80]))
    def preformat(s, spt=18, boot=None, rate=0):
        for c in range(80):
            for h in range(2):
                s.trk[(c, h)] = dict(ids=[(c, h, r, 2) for r in range(1, spt + 1)], rate=rate, data={r: bytearray(512) for r in range(1, spt + 1)})
        if boot: s.trk[(0, 0)]['data'][1][:len(boot)] = boot
    def _in(s, uc, port, size, ud):
        if port == 0x3F4:
            if s.icnt is not None and s.last_w is not None: s.gaps.append(s.icnt[0] - s.last_w); s.last_w = None
            if s.icnt is not None and s.last_r is not None: s.rgaps.append(s.icnt[0] - s.last_r); s.last_r = None
            return 0xD0 if s.res else 0x80
        if port == 0x3F5:
            if s.icnt is not None: s.last_r = s.icnt[0]
            return s.res.pop(0) if s.res else 0
        if port == 0x3F7: return 0
        if port in (0x04, 0x05):
            k = 'addr' if port == 4 else 'cnt'; v = s.dma[k]; b = v >> 8 if s.dma['ff'] else v & 255; s.dma['ff'] ^= 1; return b
        if port == 0x81: return s.dma['page']
        if port == 0x21: return s.imr
        return super()._in(uc, port, size, ud)
    def _out(s, uc, port, size, val, ud):
        if s.tracing and port in (0x3F2, 0x3F7, 0x3F5, 0x0A, 0x0B, 0x0C, 0x04, 0x05, 0x81): s.trace.append((port, val))
        d = s.dma
        if port == 0x3F2:
            if val & 0x10 and not s.dor & 0x10: s.motor_t = s.tick()
            if not val & 0x10: s.motor_t = None
            if val & 4 and not s.dor & 4: s.irq()
            if not val & 4: s.cmd, s.res = [], []
            s.dor = val
        elif port == 0x3F7: s.rate = val & 3
        elif port == 0x3F5:
            if s.icnt is not None: s.last_w = s.icnt[0]
            s.cmd.append(val)
            if len(s.cmd) == 1 and val not in s.LEN: s.res = [0x80]; s.cmd = []
            elif len(s.cmd) == s.LEN.get(s.cmd[0]): c = s.cmd; s.cmd = []; s.run(c)
        elif port == 0x0A and val & 3 == 2: d['mask'] = val >> 2 & 1
        elif port == 0x0B and val & 3 == 2: d['mode'] = val
        elif port == 0x0C: d['ff'] = 0
        elif port == 0x0D: d.update(mask=1, ff=0)
        elif port == 0x0F: d['mask'] = val >> 2 & 1
        elif port in (0x04, 0x05):
            k = 'addr' if port == 4 else 'cnt'
            d[k] = (d[k] & 0xFF00 | val) if d['ff'] == 0 else (d[k] & 0xFF | val << 8)
            d['ff'] ^= 1
        elif port == 0x81: d['page'] = val
        elif port == 0x21: s.imr = val
        else: super()._out(uc, port, size, val, ud)
    # ---- real-controller properties
    def ms_since(s, t): return None if t is None else max(0, s.tick() - t - 1) * TICK_MS     # worst case: the first tick edge may come at once
    def ready(s, op=None):
        if s.motor_t is None: return False
        need = s.spin_w if op in (0x45, 0x4D) else s.spin_r
        if need is None: need = s.spin_ms
        return need is None or s.ms_since(s.motor_t) >= need
    def run(s, c):
        op = c[0]
        if op == 0x08: s.res = [0x20, s.pos]
        elif op == 0x07: s.pos = 0; s.step_t = s.tick(); s.irq()
        elif op == 0x0F: s.pos = c[2]; s.step_t = s.tick(); s.log.append(('seek', c[2])); s.irq()
        elif op == 0x12: s.perp.append(c[1])
        elif op == 0x03: pass
        else: s.xfer(op, c)
    def xfer(s, op, c):
        hd, drv = c[1] >> 2 & 1, c[1] & 3
        if s.dead or not s.ready(op):
            s.log.append(('hang' if s.dead else 'notready', hex(op), s.ms_since(s.motor_t))); return
        d = s.dma; lin = d['page'] << 16 | d['addr']; avail = d['cnt'] + 1; tm = d['mode'] >> 2 & 3
        st0 = hd << 2 | drv; st1 = 0
        ms = s.ms_since(s.step_t)
        unsettled = s.settle_ms is not None and ms is not None and ms < s.settle_ms
        if op == 0x4A:
            t = s.trk.get((s.pos, hd)); ok = t is not None and t['rate'] == s.rate and t['ids']
            s.res = [st0, 0, 0, *t['ids'][0]] if ok else [0x40 | st0, 1, 0, 0, 0, 0, 0]; s.irq(); return
        if op == 0x4D:
            sc, gpl = c[3], c[4]
            s.log.append(('format', s.rate, s.pos, hd, c[2], sc, gpl, c[5], 'dma', tm, d['mask'], avail, 'settle_ms', ms))
            if s.fmt_res is not None:
                s.res = [s.fmt_res[0] | st0, s.fmt_res[1], s.fmt_res[2], 0, 0, 0, 2]; s.irq(); return
            cap = {0: 12500, 1: 6250, 2: 6250, 3: 25000}[s.rate]
            if sc * (574 + gpl) + 146 > cap:     # M9g: a 1.44 MB track with gap 6Ch needs 12,422 of 12,500 bytes: fits one revolution; 6Ch is the gap in ~96-97 % of 506 surveyed BIOS images (inspiration-survey.md), so the 1 % drive-speed margin M9e demanded is dropped
                s.res = [0x40 | st0, 0x10, 0, 0, 0, 0, 2]; s.irq(); return
            if d['mask'] or avail < 4 * sc:                  # no DMA request served: the FDC overruns
                s.res = [0x40 | st0, 0x10, 0, 0, 0, 0, 2]; s.irq(); return
            if tm == 2: raw = bytes(s.mem(lin, 4 * sc))
            else: raw = bytes(4 * sc)                        # DMA in the wrong direction: the FDC reads whatever the bus floats
            ids = [tuple(raw[4 * i:4 * i + 4]) for i in range(sc)]
            ids = [x for x in ids if x[2] not in s.drop_r]
            if unsettled or s.write_dead: ids = []           # written while the head was settling / by a dead write channel: nothing findable, no error
            s.trk[(s.pos, hd)] = dict(ids=ids, rate=s.rate, data={})
            d['addr'] = (d['addr'] + 4 * sc) & 0xFFFF; d['cnt'] = (d['cnt'] - 4 * sc) & 0xFFFF
            s.res = [st0, 0, 0, 0, 0, 0, 2]; s.irq(); return
        C, H, R, N, EOT = c[2], c[3], c[4], c[5], c[6]
        t = s.trk.get((s.pos, hd))
        nsec = max(1, min(EOT - R + 1, avail // 512))          # the 8237 terminal count ends the transfer after the last sector it has room for
        s.log.append(('rw', hex(op), s.pos, hd, R, EOT, 'dma', tm, 'settle_ms', ms))
        if t is None or t['rate'] != s.rate or any((C, H, r, N) not in t['ids'] for r in range(R, R + nsec)):
            s.nd_count += 1
            if s.wedge_after is not None and s.nd_count >= s.wedge_after: s.dead = True
            s.res = [0x40 | st0, s.read_st1 if s.read_st1 is not None else (0x05 if t is None else 0x04), 0, C, H, R, N]; s.irq(); return
        if d['mask'] or avail < 512: s.res = [0x40 | st0, 0x10, 0, C, H, R, N]; s.irq(); return
        if op == 0x45:
            if tm != 2: s.res = [0x40 | st0, 0x10, 0, C, H, R, N]; s.irq(); return
            if not (unsettled or s.write_dead):
                for i, r in enumerate(range(R, R + nsec)): t['data'][r] = bytearray(s.mem(lin + 512 * i, 512))
        else:
            if tm == 1:
                for i, r in enumerate(range(R, R + nsec)): s.uc.mem_write(lin + 512 * i, bytes(t['data'].get(r, bytes(512))))
        d['addr'] = (d['addr'] + 512 * nsec) & 0xFFFF; d['cnt'] = (d['cnt'] - 512 * nsec) & 0xFFFF
        s.res = [st0, 0, 0, C, H, R + nsec - 1, N]; s.irq()

def patched(image, old, new, where=None, count=1):
    """one-site byte patch of the BIOS image (RED proofs); old must occur exactly `count` times inside [where, where+3000) if given"""
    im = bytearray(image); lo = syms[where] if where else 0; hi = lo + 3000 if where else len(im)
    pos = bytes(im[lo:hi]).find(old)
    assert pos >= 0, (old.hex(), where)
    im[lo + pos:lo + pos + len(old)] = new
    return bytes(im)

_VB = {}
def vbuild(defs):
    """M9g: the image and symbols of a build with extra defines (a switch off); cached. NB build() overwrites build/pb686: the candidate is always rebuilt last, from the clean tree."""
    if defs not in _VB: _VB[defs] = build(tuple(defs), board='pb686')
    return _VB[defs]
def mkm(image=None, dt=4, variant=None, **kw):
    global syms
    c = cmos_default(); c[0x10] = dt << 4; fix_sums(c)
    keep = syms
    try:
        if variant is not None: image, syms = vbuild(variant)
        m = RF(image or img, syms, c, ram_kb=640, **kw)
        m.boot(0xF0000 + syms['post_setup_hook'])
    finally:
        syms = keep
    return m

def fdtest_seq(m, cyl=0, head=0, preamble=True):
    """what FDTEST does for one track, via INT 13h: RESET, CHGLINE, SETMEDIA, then FORMAT, WRITE, READ, VERIFY. Returns AH of each and whether the read-back equals."""
    r = {}
    if preamble:
        r['reset'] = m.int(0x13, ax=0, dx=0)['ax'] >> 8
        r['chg'] = m.int(0x13, ax=0x1600, dx=0)['ax'] >> 8
        r['setm'] = m.int(0x13, ax=0x1800, cx=79 << 8 | 18, dx=0)['ax'] >> 8
    m.uc.mem_write(0x600, b''.join(bytes([cyl, head, i, 2]) for i in range(1, 19)))
    pat = bytes((i * 7 + (i >> 8) + cyl * 31 + head * 17) & 255 for i in range(18 * 512))
    m.uc.mem_write(0x10000, pat)
    cx = cyl << 8 | 1; dx = head << 8
    r['fmt'] = m.int(0x13, ax=0x0512, cx=cx, dx=dx, bx=0x600, es=0)['ax'] >> 8
    r['wr'] = m.int(0x13, ax=0x0312, cx=cx, dx=dx, bx=0, es=0x1000)['ax'] >> 8
    m.uc.mem_write(0x20000, bytes(18 * 512))
    r['rd'] = m.int(0x13, ax=0x0212, cx=cx, dx=dx, bx=0, es=0x2000)['ax'] >> 8
    r['same'] = bytes(m.mem(0x20000, 18 * 512)) == pat
    r['vf'] = m.int(0x13, ax=0x0412, cx=cx, dx=dx, bx=0, es=0)['ax'] >> 8
    return r
allok = lambda r: all(v == 0 for k, v in r.items() if k not in ('same',)) and r['same']

# ======================= A. the byte sequence of a 1.44 MB FORMAT of cylinder 0 head 0 =======================
m = mkm(spin_ms=None, settle_ms=None)
for ah, cx, dx in ((0, 0, 0), (0x16, 0, 0), (0x18, 79 << 8 | 18, 0)): m.int(0x13, ax=ah << 8, cx=cx, dx=dx)
m.uc.mem_write(0x600, b''.join(bytes([0, 0, i, 2]) for i in range(1, 19)))
m.tracing = True; m.trace.clear()
r = m.int(0x13, ax=0x0512, cx=1, dx=0, bx=0x600, es=0)
tr = m.trace; m.tracing = False
print('TRACE (port:value) FORMAT cyl 0 head 0, 18 sectors, list at 0000:0600 (after RESET, CHGLINE, SETMEDIA like FDTEST):', ' '.join(f'{p:03X}:{v:02X}' for p, v in tr))
last4d = max(i for i, x in enumerate(tr) if x == (0x3F5, 0x4D))
fdc = [v for p, v in tr[last4d:] if p == 0x3F5][:6]          # M9g: a READ ID (4Ah 00h) follows the FORMAT; it is checked in test_floppy_m9g.py
dma = [(p, v) for p, v in tr if p in (0x0A, 0x0B, 0x0C, 0x04, 0x05, 0x81)]
want_dma = [(0x0A, 6), (0x0C, 6), (0x0B, 0x4A), (0x04, 0x00), (0x04, 0x06), (0x81, 0x00), (0x05, 71), (0x05, 0), (0x0A, 2)]     # linear 0x600 = page 0, addr 0600h, count 4*18-1 = 71
check('A1 FDC bytes of the FORMAT TRACK command (after the recalibrate+sense 07 00 08 that fd_seek issues first) = datasheet 4Dh, head/drive 00h, N=02h, SC=12h(18), GPL=6Ch (M9g; 54h in M9e), D=F6h', fdc == [0x4D, 0x00, 0x02, 0x12, 0x6C, 0xF6], str([hex(x) for x in fdc]))
check('A2 DMA ch2 for FORMAT: mask, clear flip-flop, mode 4Ah (single, memory->FDC), address 0600h, page 00h, count 71 (= 4*18-1), unmask; programmed BEFORE the FDC command',
      dma == want_dma and max(i for i, x in enumerate(tr) if x[0] in (0x0A, 0x0B, 0x0C, 0x04, 0x05, 0x81)) < last4d, str([(hex(p), hex(v)) for p, v in dma]))
def a3_ok(tr):
    w = [i for i, x in enumerate(tr) if x[0] == 0x3F7]
    return bool(w) and all(tr[i][1] == 0 for i in w) and [v for p, v in tr if p == 0x3F2] in ([0x1C], []) and max(w) < tr.index((0x3F5, 0x4D))
check('A3 3F7 data rate = 00h (500 kbit/s) written before the FORMAT command; DOR = 1Ch (motor A, DMA/IRQ enabled, not in reset, drive 0) written before it',
      # M14 B2 (G4) writes the rate again before the recalibrate/seek step, so the rate may be written more than once: every write must be 00h, the last before 4Dh
      a3_ok(tr),
      f"3F7={[v for p, v in tr if p == 0x3F7]} 3F2={[hex(v) for p, v in tr if p == 0x3F2]} (empty = motor already on from CHGLINE, DOR not rewritten)")
_bad = [tr[:i] + [(0x3F7, 2)] + tr[i:] for i in (tr.index((0x3F5, 0x4D)),)] + [[x for x in tr if x[0] != 0x3F7]] + [[x for x in tr if x[0] != 0x3F7][:-2] + [(0x3F7, 0)] + tr[-2:]]
check('A3 guard: the A3 rule rejects a trace with a 250 kbit/s write before 4Dh, with no 3F7 write, and with the rate written only after 4Dh', not any(a3_ok(b) for b in _bad), str([a3_ok(b) for b in _bad]))
t = m.trk[(0, 0)]
check('A4 the ID list the model FDC wrote on track 0 head 0 is C,H,R,N = (0,0,1..18,2) in order', r['ax'] >> 8 == 0 and t['ids'] == [(0, 0, i, 2) for i in range(1, 19)], f"AH={r['ax'] >> 8:02X} ids[:3]={t['ids'][:3]}")

# ======================= B. FDTEST's whole per-track sequence on the strict model, properties off =======================
m = mkm(spin_ms=None, settle_ms=None); r = fdtest_seq(m)
check('B1 RESET, CHGLINE, SETMEDIA, FORMAT, WRITE, READ (compare equal), VERIFY on a blank disk: every AH=00', r['fmt'] == 0 and allok({k: v for k, v in r.items() if k != 'chg'}) and r['chg'] in (0, 6), str(r))
RED = lambda n, cond, msg='': check('RED ' + n, cond, msg)
# --- ID list through DMA: property "IDs written correctly" is driven both ways
mut = patched(img, bytes.fromhex('c6 46 ff 4d c6 46 fe 4a'), bytes.fromhex('c6 46 ff 4d c6 46 fe 46'), 'flop13')      # FORMAT's DMA mode becomes 'device -> memory'
m = mkm(mut, spin_ms=None, settle_ms=None); r = fdtest_seq(m)
RED('B2 FORMAT with the wrong DMA direction (mode 46h) returns AH=00 yet WRITE/READ/VERIFY return AH=04 (sector not found): the iron F11 signature is reproducible when the ID list is wrong, and the check sees it',
    r['fmt'] == 0 and r['wr'] == 4 and r['rd'] == 4 and r['vf'] == 4 and not r['same'], str(r))
mut = patched(img, bytes.fromhex('c1 e0 02 eb 03'), bytes.fromhex('c1 e0 01 eb 03'), 'fd_dma')                             # FORMAT DMA count 4*SC-1 becomes 2*SC-1
m = mkm(mut, spin_ms=None, settle_ms=None); r = fdtest_seq(m)
RED('B3 FORMAT with a short DMA count (35 instead of 71): the FDC overruns, INT 13h reports an error (a format that cannot finish is not reported as success)', r['fmt'] != 0, str(r))
# --- a drive whose write channel is dead: FORMAT 'succeeds', nothing findable (model of the iron symptom, independent of the BIOS)
m = mkm(spin_ms=None, settle_ms=None, variant=('-DNO_G_FMTID',)); m.write_dead = True; r = fdtest_seq(m)
check('B4 model of the iron symptom (write channel dead), BIOS WITHOUT the M9g post-format READ ID (-DNO_G_FMTID): FORMAT AH=00, WRITE/READ/VERIFY AH=04: that BIOS cannot tell, the same signature comes from hardware', r['fmt'] == 0 and r['wr'] == 4 and r['rd'] == 4 and r['vf'] == 4, str(r))
m = mkm(spin_ms=None, settle_ms=None); m.write_dead = True; r = fdtest_seq(m)
check('B4b the same dead write channel on the M9g BIOS: FORMAT is refused with AH=02 (Missing Address Mark: no header can be read back), not reported as success', r['fmt'] == 2, str(r))

# ======================= C. hypothesis 1: spin-up before FORMAT =======================
def cold_format(image, spin):
    m = mkm(image, spin_ms=spin, settle_ms=None)
    m.uc.mem_write(0x600, b''.join(bytes([0, 0, i, 2]) for i in range(1, 19)))
    m.log.clear()
    r = m.int(0x13, ax=0x0512, cx=1, dx=0, bx=0x600, es=0, max_insn=20_000_000)
    return m, r['ax'] >> 8, [x for x in m.log if x[0] == 'notready']
m, ah, nr = cold_format(img, 450)
check('C1 cold motor (first call after POST), model needs 450 ms spin-up (worst-case phase): FORMAT is accepted', ah == 0 and not nr, f'AH={ah:02X} notready={nr}')
mut = patched(img, bytes.fromhex('b1 05 d3 e8'), bytes.fromhex('b1 0f d3 e8'), 'fd_spin')                                    # fd_spin: units x 73 >> 5 becomes >> 15 = 0 (+1 tick)
m, ah, nr = cold_format(mut, 450)
RED('C2 the same with the spin-up wait cut to 1 tick: the controller never answers, INT 13h returns AH=80 (timeout): the spin-up check can fail', ah == 0x80 and nr, f'AH={ah:02X} notready={nr[:1]}')
m, ah, nr = cold_format(img, 500)
check('C3 (OPEN in M9f, met by M9g) spin-up wait guaranteed >= 500 ms in the worst phase: fd_spin waits 20 ticks = 1043 ms worst case for a format', ah == 0 and not nr, f'AH={ah:02X} {nr[:1]}')
# M18 FL-15 (D176): fixture invalidated by an intentional contract change; semantic assertion retained; no acceptance threshold relaxed. Since FL-15 every
# transfer SEEKs (and settles) even on its own cylinder, which adds enough time before the READ that the no-spin-up build happens to pass the 500 ms property.
# The RED therefore rebuilds the behaviour it was written against with -DM18_NO_FL15 as well (no SEEK on the same cylinder, as in M9f-M17).
# [Superseded 2026-10-25: variant=('-DNO_G_SPIN',...) without -DM18_NO_FL15]
m = mkm(variant=('-DNO_G_SPIN', '-DNO_G_SETTLE', '-DM18_NO_FL15'), spin_ms=500, settle_ms=None); m.uc.mem_write(0x600, b''.join(bytes([0, 0, i, 2]) for i in range(1, 19)))
r = m.int(0x13, ax=0x0512, cx=1, dx=0, bx=0x600, es=0, max_insn=20_000_000); ah = r['ax'] >> 8; nr = [x for x in m.log if x[0] == 'notready']
RED('C3r the M9f behaviour (-DNO_G_SPIN -DNO_G_SETTLE: 10 ticks inside fd_motor) still fails the 500 ms property (494.3 ms): the check can fail', ah == 0x80 and nr, f'AH={ah:02X} {nr[:1]}')

# ======================= D. hypothesis 2: head settle before FORMAT / WRITE =======================
def age_motor(m, ticks=30):
    """M9g: make the motor 'old' (as if it had run `ticks` ticks) in the BIOS stamp and in the model, WITHOUT moving the clock, so the spin-up wait cannot hide a missing head settle (it runs after the seek)"""
    m.motor_t -= ticks
    st = int.from_bytes(m.mem(PH('FD_MST'), 2), 'little'); m.uc.mem_write(PH('FD_MST'), ((st - ticks) & 0xFFFF).to_bytes(2, 'little'))
def settle_case(image, cyl, variant=None):
    m = mkm(image, spin_ms=None, settle_ms=15, variant=variant)
    for ah, cx in ((0, 0), (0x16, 0), (0x18, 79 << 8 | 18)): m.int(0x13, ax=ah << 8, cx=cx, dx=0)          # RESET, CHGLINE (recalibrates), SETMEDIA like FDTEST
    age_motor(m)
    r = fdtest_seq(m, cyl=cyl, preamble=False)
    f = [x for x in m.log if x[0] == 'format']
    return m, r, f[0][-1] if f else None
m, r, ms = settle_case(img, 0)
check('D1 (OPEN in M9f, met by M9g) the first FORMAT of FDTEST (cylinder 0, straight after the recalibrate inside CHGLINE): >= 15 ms guaranteed since the last step', ms is not None and ms >= 15 and allok({k: v for k, v in r.items() if k != 'chg'}), f"settle {ms} ms; {r}")
m, r, ms = settle_case(img, 3)
check('D2 (OPEN in M9f, met by M9g) FORMAT after a seek to cylinder 3: >= 15 ms guaranteed since the last step (fd_settle: 2 ticks)', ms is not None and ms >= 15 and allok({k: v for k, v in r.items() if k != 'chg'}), f"settle {ms} ms; {r}")
def settle_var(cyl):
    m, r, ms = settle_case(None, cyl, variant=('-DNO_G_SETTLE',))
    return r, ms
for cyl, nm in ((0, 'D1r'), (3, 'D2r')):
    r, ms = settle_var(cyl)
    RED(nm + f' the M6-M9f settle (-DNO_G_SETTLE, motor already spun up so the spin wait cannot hide it) leaves {ms} ms before the FORMAT of cylinder {cyl} and the model then loses the format (the M9g READ ID refuses it with AH=02; without that READ ID it reported OK and the sectors were not findable): the check can fail',
        ms is not None and ms < 15 and not allok({k: v for k, v in r.items() if k != 'chg'}), f"settle {ms} ms; {r}")

# ======================= E. FDTEST.COM under a fake DOS and the strict model =======================
# NASM comes from tests/harness.py (tools/toolpaths.py: ATLAS_NASM overrides the default)
src = pathlib.Path('tools/benchkit/fdtest.asm'); out = pathlib.Path('build/benchkit/test'); out.mkdir(parents=True, exist_ok=True)
subprocess.run([NASM, '-f', 'bin', str(src), '-o', str(out / 'FDTEST.COM'), '-l', str(out / 'fdtest.lst')], check=True)
com = (out / 'FDTEST.COM').read_bytes(); lst = (out / 'fdtest.lst').read_text().splitlines()
def lst_addr(label_after, pat):
    i = next(n for n, l in enumerate(lst) if label_after in l.split(';')[0] and ':' in l)
    j = next(n for n in range(i, len(lst)) if re.search(pat, lst[n]))
    return int(lst[j].split()[1], 16)
WAIT_L = lst_addr('wait1s:', r'\.l:')
FD = 0x10000                                                  # COM segment 1000h

def run_fdtest(args, rf, answer=b'y', max_insn=400_000_000):
    """load FDTEST.COM at 1000:0100 with a command tail, a fake INT 21h (console, file create/write, memory), run to AH=4C. Returns (screen text, log file text, rf)"""
    uc = rf.uc; st = dict(screen=bytearray(), files={}, cur=None, exit=False, keys=bytearray(answer), alloc=0x2800)
    uc.mem_write(FD, b'\xcd\x20'); uc.mem_write(FD + 0x100, com)
    tail = (' ' + args + '\r').encode(); uc.mem_write(FD + 0x80, bytes([len(tail) - 1]) + tail)
    uc.mem_write(0x84, (0).to_bytes(2, 'little') + (0x9000).to_bytes(2, 'little')); uc.mem_write(0x90000, b'\xcf')
    R = lambda r: uc.reg_read(r)
    def dos(uc, a, sz, ud):
        ax = R(UC_X86_REG_AX); ah = ax >> 8; sp = R(UC_X86_REG_SP); ss = R(UC_X86_REG_SS); fl_at = (ss << 4) + sp + 4
        fl = int.from_bytes(uc.mem_read(fl_at, 2), 'little') & ~1
        if ah == 0x02: st['screen'].append(R(UC_X86_REG_DX) & 255)
        elif ah == 0x08:
            k = st['keys'].pop(0) if st['keys'] else ord('n'); uc.reg_write(UC_X86_REG_AX, k)
        elif ah == 0x48: uc.reg_write(UC_X86_REG_AX, st['alloc'])
        elif ah == 0x3C:
            name = bytearray(); p = (R(UC_X86_REG_DS) << 4) + R(UC_X86_REG_DX)
            while uc.mem_read(p + len(name), 1)[0]: name.append(uc.mem_read(p + len(name), 1)[0])
            st['cur'] = name.decode(); st['files'][st['cur']] = bytearray(); uc.reg_write(UC_X86_REG_AX, 5)
        elif ah == 0x40:
            p = (R(UC_X86_REG_DS) << 4) + R(UC_X86_REG_DX); n = R(UC_X86_REG_CX)
            st['files'][st['cur']] += uc.mem_read(p, n); uc.reg_write(UC_X86_REG_AX, n)
        elif ah == 0x4C: st['exit'] = True; uc.emu_stop()
        uc.mem_write(fl_at, fl.to_bytes(2, 'little'))
    def clock(uc, a, sz, ud): uc.mem_write(0x46C, ((rf.tick() + 1) & 0xFFFF).to_bytes(2, 'little'))      # FDTEST's /M wait loop: one tick per pass
    h1 = uc.hook_add(UC_HOOK_CODE, dos, None, 0x90000, 0x90000)
    h2 = uc.hook_add(UC_HOOK_CODE, clock, None, FD + 0x100 + WAIT_L, FD + 0x100 + WAIT_L)
    for r_, v in ((UC_X86_REG_DS, 0x1000), (UC_X86_REG_ES, 0x1000), (UC_X86_REG_SS, 0x1000), (UC_X86_REG_SP, 0xFFFE), (UC_X86_REG_CS, 0x1000),
                  (UC_X86_REG_AX, 0), (UC_X86_REG_BX, 0), (UC_X86_REG_CX, 0), (UC_X86_REG_DX, 0), (UC_X86_REG_SI, 0), (UC_X86_REG_DI, 0), (UC_X86_REG_BP, 0)):
        uc.reg_write(r_, v)
    uc.reg_write(UC_X86_REG_EFLAGS, 0x202)
    rf.reset_req = False
    try: uc.emu_start(FD + 0x100, 0, 0, max_insn)
    except UcError as e: st['err'] = str(e)
    uc.hook_del(h1); uc.hook_del(h2)
    log = bytes(st['files'].get('FDTEST.LOG', b'')).decode('latin1')
    return st['screen'].decode('latin1'), log, st

BOOT = bytearray(512); BOOT[0:3] = bytes([0xEB, 0x3C, 0x90]); BOOT[3:11] = b'MSDOS5.0'; BOOT[0x0B:0x0D] = (512).to_bytes(2, 'little'); BOOT[0x15] = 0xF0
BOOT[0x18:0x1A] = (18).to_bytes(2, 'little'); BOOT[0x1FE:0x200] = bytes([0x55, 0xAA])
def disk(**kw):
    m = mkm(spin_ms=None, settle_ms=None, **kw); m.preformat(boot=bytes(BOOT)); return m

m = disk(); scr, log, st = run_fdtest('A', m)
n_ahs = re.findall(r'\n(FORMAT|WRITE|READ|VERIFY) +\S+ +in AX=\w+ CX=\w+ DX=\w+ +-> AH=(\w\w) CF=(\d)', log)
check('E1 FDTEST A on a good disk: PRE-READ ok with boot sector decoded (OEM "MSDOS5.0", media F0, 55 AA valid), 18 FORMAT/WRITE/READ/VERIFY calls all AH=00, compares EQUAL, FDC lines present, RESULT line is the all-good one',
      'exit' in st and st['exit'] and 'PRE-READ' in log and 'OEM "MSDOS5.0"' in log and 'media byte F0' in log and '(55 AA valid)' in log and len(n_ahs) == 24 and all(a == '00' for _, a, _ in n_ahs)
      and log.count('pattern: EQUAL') == 6 and 'DIFFERENT' not in log and len(re.findall(r'DMA ch2 after the call: address=\w{4} count=FFFF', log)) >= 24 and 'FDC 40:42-48: ST0=00 ST1=00 ST2=00' in log and 'every test call above shows AH=00' in log and 'read pass: 160 track reads, errors: 0' in log,
      f"calls={len(n_ahs)} err={st.get('err')} tail={log[-300:]!r}")
trk_after = m.trk[(0, 0)]['data'][1][:8]
m = disk(); scr, log, st = run_fdtest('A /N', m)
n_ahs = re.findall(r'\n(FORMAT|WRITE|READ|VERIFY) +(\S+) +in AX=\w+ CX=\w+ DX=\w+ +-> AH=(\w\w) CF=(\d)', log)
check('E2 FDTEST A /N: AH=05h is never called, WRITE/READ/VERIFY only on cylinder 4F (both heads), PRE-READ of cylinder 4F first, compares EQUAL, cylinders 0-2 untouched (boot sector intact)',
      st['exit'] and not any(n == 'FORMAT' for n, *_ in n_ahs) and len(n_ahs) == 6 and all(x[1] == '4F/00' or x[1] == '4F/01' for x in n_ahs) and all(x[2] == '00' for x in n_ahs)
      and log.count('PRE-READ') >= 3 and log.count('pattern: EQUAL') == 2 and bytes(m.trk[(0, 0)]['data'][1][:512]) == bytes(BOOT) and 'NO-FORMAT test /N' in log, f"{n_ahs} err={st.get('err')}")
m = disk(); scr, log, st = run_fdtest('A', m, answer=b'n')
check('E3 answering N: nothing is written or formatted (no FORMAT/WRITE in the log, model disk unchanged), PRE-READ and boot sector were printed', st['exit'] and 'Nothing was touched' in log and not re.search(r'\n(FORMAT|WRITE) +\d\d/', log) and 'PRE-READ' in log and bytes(m.trk[(0, 0)]['data'][1]) == bytes(BOOT), log[-200:])
m = disk(variant=('-DNO_G_FMTID',)); m.write_dead = True; scr, log, st = run_fdtest('A', m)
check('E4 iron signature (dead write channel): log shows PRE-READ ok, FORMAT AH=00 then WRITE/READ/VERIFY AH=04 with ST1 decoded as "No Data", and the verdict is the failure legend (not the all-good line)',
      st['exit'] and re.search(r'FORMAT +00/00 .*-> AH=00 CF=0', log) and re.search(r'WRITE +00/00 .*-> AH=04 CF=1', log) and 'ST1[No Data]' in log and 'every test call above shows AH=00' not in log and 'at least one call failed' in log,
      f"err={st.get('err')}")
i = log.find('WRITE   00/00'); print(log[i:i + 380])
m = disk(variant=('-DNO_G_FMTID',)); m.write_dead = True; m.wedge_after = 12; scr, log, st = run_fdtest('A', m, max_insn=600_000_000)
nread = int(re.search(r'read pass: (\d+) track reads', log).group(1)) if 'read pass:' in log else -1
check('E5 controller wedges after the failures (iron: every later read times out): the read pass ABORTS after 3 consecutive AH=80 instead of scanning 160 tracks', st['exit'] and 'ABORTED' in log and 0 < nread < 20, f"track reads={nread} err={st.get('err')}")
m = mkm(spin_ms=None, settle_ms=None); scr, log, st = run_fdtest('A /N', m)       # blank (never formatted) disk
check('E6 /N on an UNFORMATTED disk: PRE-READ fails (AH=04, ST1 Missing Address Mark + No Data decoded) and the NOTE line says the disk was not readable before the test',
      st['exit'] and 'PRE-READ' in log and re.search(r'PRE-READ 4F/00 .*-> AH=04 CF=1', log) and 'ST1[No Data, Missing Address Mark]' in log and 'was not readable BEFORE the test' in log and 'boot sector NOT readable' in log, f"err={st.get('err')} {log[300:900]!r}")
m = disk(); scr, log, st = run_fdtest('A /M', m)
t = [int(x) for x in re.findall(r'\nFORMAT .* t=(\d+)', log)]
check('E7 /M: a ~1 s wait line precedes each of the 6 FORMAT calls and the run still passes', st['exit'] and log.count('/M: waiting about 1 s') == 6 and log.count('every test call above shows AH=00') == 1, f"waits={log.count('/M: waiting')}")
m = disk(); scr, log, st = run_fdtest('', m)
m = disk(); scr, log, st = run_fdtest('A /I', m)
check('E9 /I on a good disk: READ ID straight at the FDC before the test (C=00 H=00 R=01 N=02) and after each FORMAT, run still all-good',
      st['exit'] and len(re.findall(r'cmd 4Ah\): ST0=0[04] ST1=00 ST2=00 C=\w\w H=\w\w R=01 N=02', log)) == 7 and 'cmd 4Ah): ST0=00 ST1=00 ST2=00 C=00 H=00 R=01 N=02' in log and 'every test call above shows AH=00' in log, f"n={log.count('READ ID direct')} err={st.get('err')}")
m = disk(variant=('-DNO_G_FMTID',)); m.write_dead = True; scr, log, st = run_fdtest('A /I', m)
check('E10 /I on the dead-write-channel disk: READ ID before the test valid, right after FORMAT Missing Address Mark (no header written)',
      st['exit'] and re.search(r'cmd 4Ah\): ST0=00 ST1=00 ST2=00 C=00 H=00 R=01 N=02', log) and re.search(r'cmd 4Ah\): ST0=40 ST1=01 .*ST1\[Missing Address Mark\]', log), f"err={st.get('err')}")
i = log.find('FORMAT   00/00'); print(log[i:i + 760])
m = disk(); m.drop_r = {1}; scr, log, st = run_fdtest('A', m)
mp = re.search(r'SECTOR MAP .*cyl/head 00/00\r?\n(.*?)\r?\n', log)
check('E11 only sector 1 unfindable on every track: the track READ fails like the iron one (AH=04) but the SECTOR MAP shows S01=04 and S02..S12=00, i.e. it tells "all missing" from "only the first"',
      st['exit'] and mp and ' S01=04 S02=00 S03=00' in mp.group(1) and mp.group(1).count('=00') == 17, repr(mp.group(1)[:120]) if mp else log[-300:])
m = disk(variant=('-DNO_G_FMTID',)); m.write_dead = True; scr, log, st = run_fdtest('A', m)
mp = re.search(r'SECTOR MAP .*cyl/head 00/00\r?\n(.*?)\r?\n', log)
check('E12 dead write channel: SECTOR MAP shows all 18 sectors AH=04, printed once per run (not per track)', st['exit'] and mp and mp.group(1).count('=04') == 18 and log.count('SECTOR MAP') == 1, repr(mp.group(1)[:120]) if mp else log[-300:])
m = disk(); scr, log, st = run_fdtest('A /Q', m)
check('E8b unknown option: usage line, nothing written', 'usage: FDTEST' in log and not re.search(r'\n(FORMAT|WRITE) +\d\d/', log), log[:60])
m = disk(); scr, log, st = run_fdtest('', m)
check('E8 no arguments: usage line, nothing touched', 'usage: FDTEST A [/N] [/M]' in log and not m.log, log[:120])
# M13 (iron 2026-10-10): FDTEST /V printed "mode: FORMAT test (cylinders 0-2: ...)" although /V is read-only; the header must name the mode actually run
def mode_line(log): return next((l for l in log.splitlines() if l.startswith('mode: ')), None)
modes = {}
for a in ('A /V', 'A', 'A /N'):
    m = disk(); scr, log, st = run_fdtest(a, m, answer=b'n'); modes[a] = mode_line(log)
cur_com = com
old_src = subprocess.run(['git', 'show', '97f90db:tools/benchkit/fdtest.asm'], capture_output=True, text=True).stdout
if old_src:
    (out / 'fdtest97.asm').write_text(old_src)
    subprocess.run([NASM, '-f', 'bin', str(out / 'fdtest97.asm'), '-o', str(out / 'FDTEST97.COM')], check=True)
    com = (out / 'FDTEST97.COM').read_bytes()
    m = disk(); scr, log, st = run_fdtest('A /V', m); old_v = mode_line(log)
    com = cur_com
else:
    old_v = None
e13_green = bool(modes['A /V'] and 'VERIFY /V' in modes['A /V'] and 'read-only' in modes['A /V'] and 'FORMAT test' in (modes['A'] or '') and 'NO-FORMAT' in (modes['A /N'] or ''))
if old_v is not None:
    check('E13 the header names the mode actually run: /V -> "VERIFY /V ... read-only", no option -> "FORMAT test", /N -> "NO-FORMAT"; RED: the M12 FDTEST (97f90db) says "FORMAT test" for /V',
          e13_green and old_v and 'FORMAT test' in old_v, f'{modes} M12 /V: {old_v}')
else:      # 2026-10-21 (D120): without the history the RED half cannot run; it was a FAIL of the whole row, now the green half is checked and the RED is COULD-NOT-RUN
    check('E13 the header names the mode actually run: /V -> "VERIFY /V ... read-only", no option -> "FORMAT test", /N -> "NO-FORMAT" (RED half below)', e13_green, f'{modes}')
    could_not_run('E13 RED', 'git show 97f90db:tools/benchkit/fdtest.asm failed (no history in this clone)')
# ---- M14 T1 (external source: Atlas's own design, M14 brief 4.3 T1; the READ ID command layout is the uPD765 datasheet's): /V /I lists one sector header per track side
def t1_run(src_text, args, shift=(), none=()):
    """build FDTEST from src_text, run it on a good disk where the sides in `shift` carry headers naming cylinder+1 and the sides in `none` have no header"""
    global com
    keep = com
    (out / 'fdtest_t1.asm').write_text(src_text)
    subprocess.run([NASM, '-f', 'bin', str(out / 'fdtest_t1.asm'), '-o', str(out / 'FDTEST_T1.COM')], check=True)
    com = (out / 'FDTEST_T1.COM').read_bytes()
    try:
        m = disk()
        for (c, h), t in m.trk.items():          # the /V pattern (header of fdtest.asm): byte i of a track = (cyl*31 + head*17 + (i and 255)*7 + (i shr 8)) mod 256
            pat = bytes((c * 31 + h * 17 + (i & 255) * 7 + (i >> 8)) & 255 for i in range(18 * 512))
            t['data'] = {r: bytearray(pat[(r - 1) * 512:r * 512]) for r in range(1, 19)}
        for c, h in shift: m.trk[(c, h)]['ids'] = [(c + 1, h, r, 2) for r in range(1, 19)]
        for k in none: del m.trk[k]
        scr, log, st = run_fdtest(args, m)
    finally:
        com = keep
    return log, st
cur_src = src.read_text()
head_src = subprocess.run(['git', 'show', 'b7aad9a:tools/benchkit/fdtest.asm'], capture_output=True, text=True).stdout
mut_src = re.sub(r'[ ]+jne \.sh\r?\n', '', cur_src, count=1)
SH, NO = [(5, 0)], [(7, 1)]
ID_RE = r'\n  ID (\w\w/\w\w): (.*)'
log, st = t1_run(cur_src, 'A /V /I', SH, NO)
lines = re.findall(ID_RE, log)
check('T1a /V /I, side 05/00 with a header naming cylinder 6 and side 07/01 with no header: one ID line per track side (160), the shifted one marked SHIFTED with C=06, the empty one NOID, summary 1 and 1, RESULT /V 158 of 160',
      st['exit'] and len(lines) == 160 and dict(lines)['05/00'].startswith('C=06 H=00 R=01 N=02') and 'SHIFTED' in dict(lines)['05/00'] and dict(lines)['07/01'].startswith('NOID')
      and sum('SHIFTED' in v for _, v in lines) == 1 and 'READ ID cylinder list: 160 track sides, 1 with a header naming another cylinder or head, 1 with no readable header' in log and 'RESULT /V: 158 of 160' in log,
      f"lines={len(lines)} err={st.get('err')} {log[-200:]!r}")
log, st = t1_run(cur_src, 'A /V /I')
lines = re.findall(ID_RE, log)
check('T1b clean disk, /V /I: 160 ID lines, none SHIFTED or NOID, summary 0 and 0 (the flag has no false positive)',
      st['exit'] and len(lines) == 160 and not any('SHIFTED' in v or 'NOID' in v for _, v in lines) and 'READ ID cylinder list: 160 track sides, 0 with a header naming another cylinder or head, 0 with no readable header' in log and 'RESULT /V: 160 of 160' in log, f"err={st.get('err')}")
log, st = t1_run(cur_src, 'A /V')
check('T1c /V alone prints no ID lines and no cylinder-list summary (the mode is opt-in; M13 output unchanged)', st['exit'] and '  ID ' not in log and 'READ ID cylinder list' not in log and 'RESULT /V: 160 of 160' in log, f"err={st.get('err')}")
if head_src:
    log, st = t1_run(head_src, 'A /V /I', SH, NO)
    check('T1d RED: the FDTEST of M13 (b7aad9a, before T1) run with /V /I on the same shifted disk prints no cylinder list and no SHIFTED mark',
          st['exit'] and 'SHIFTED' not in log and 'READ ID cylinder list' not in log and 'RESULT /V: 158 of 160' in log, f"err={st.get('err')}")
else:      # 2026-10-21 (D120): this printed "OPEN T1d RED", which the loop does not see, so the suite passed with the RED skipped; now a COULD-NOT-RUN line and exit 2
    could_not_run('T1d RED', 'git show b7aad9a:tools/benchkit/fdtest.asm failed (no history in this clone)')
check('T1e RED mutant guard: the build with the shifted-cylinder compare removed prints no SHIFTED for 05/00, so T1a can fail',
      mut_src != cur_src and 'SHIFTED' not in t1_run(mut_src, 'A /V /I', SH, NO)[0], 'mutation applied' if mut_src != cur_src else 'mutation did not apply')
sys.exit(1 if fails else (2 if cnr_n else 0))      # a could-not-run exits 2, never 0 (UXP2 UX-X-01; D120 for this suite)
