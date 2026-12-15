# SPDX-License-Identifier: MIT
"""M14 group G3: the floppy INT 13h contract (items A7 to A14), Unicorn + the strict RF model of tests/test_floppy_m9f.py (executed here up to its section A, so
there is ONE controller model) extended by RG below: change line, SENSE DRIVE STATUS, VERSION, a TRK0 sensor that can assert early, a recalibrate that fails.
Every property is driven in both directions. The default build must meet it, and the SAME check on the build with -DM14_NO_G3 (byte-identical to the M13
source, see the commit message) must fail it: that line is printed as "RED ... on the M13 behaviour" and passes when the check sees the failure.
Nothing here ran on iron; RG is a model of a 765-class controller and of a drive with a change line, not a measurement.
Usage: python tests/test_m14_g3.py [-D...]   exit 1 on any FAIL."""
import sys, os, re, subprocess, pathlib; sys.path.insert(0, 'tests')
_src = open('tests/test_floppy_m9f.py', encoding='utf-8').read().split('# ======================= A.')[0]
exec(compile(_src, 'test_floppy_m9f.py[model]', 'exec'))
RED = lambda n, cond, msg='': check('RED ' + n, cond, msg)
NOG3 = ('-DM14_NO_G3',)
BLANK = b'\x00' * 512

class RG(RF):
    LEN = dict(RF.LEN); LEN.update({0x04: 2, 0x10: 1})
    def __init__(s, image, *a, **k):
        s.ev = []                   # ordered: ('rate', v) for a 3F7 write, ('dor', v), ('cmd', bytes) for a complete FDC command
        s.line = False; s.disk = True; s.r3f7 = 0
        s.ver = 0x90                # the answer to VERSION; None = the command never answers
        s.trk0_at = None            # None: TRK0 only at cylinder 0; N: asserted at cylinders <= N; 'never': never asserted
        s.recal_fail = False; s.seek_fail = False; s.fail_n = 0; s.no_sense = False; s.st0_force = None
        super().__init__(image, *a, **k)
    def _in(s, uc, port, size, ud):
        if port == 0x3F7: s.r3f7 += 1; return 0x80 if s.line else 0
        return super()._in(uc, port, size, ud)
    def _out(s, uc, port, size, val, ud):
        if port == 0x3F7: s.ev.append(('rate', val & 3))
        if port == 0x3F2: s.ev.append(('dor', val))
        super()._out(uc, port, size, val, ud)
    def run(s, c):
        s.ev.append(('cmd', tuple(c)))
        op = c[0]
        if op == 0x10:
            if s.ver is not None: s.res = [s.ver]
            return
        if op == 0x04:
            if s.no_sense: return
            t0 = False if s.trk0_at == 'never' else (s.pos == 0 if s.trk0_at is None else s.pos <= s.trk0_at)
            s.res = [0x28 | (c[1] & 7) | (0x10 if t0 else 0)]
            return
        if op == 0x08 and s.st0_force is not None:
            s.res = [s.st0_force, s.pos]; s.st0_force = None; return
        if op == 0x07:
            super().run(c)
            if s.recal_fail: s.st0_force = 0x70
            elif s.disk: s.line = False
            return
        if op == 0x0F:
            if s.seek_fail: s.log.append(('seek', c[2], 'failed')); s.irq(); return
            super().run(c)
            if s.disk: s.line = False
            return
        super().run(c)
    def xfer(s, op, c):
        if op in (0x45, 0x46, 0x4A, 0x4D) and not s.disk:
            s.log.append(('nodisk', hex(op))); return
        if op in (0x45, 0x46) and s.fail_n > 0:
            s.fail_n -= 1; s.res = [0x40 | (c[1] & 7), 0x04, 0, c[2], c[3], c[4], c[5]]; s.irq(); return
        super().xfer(op, c)
    def cmds(s, op=None): return [e[1] for e in s.ev if e[0] == 'cmd' and (op is None or e[1][0] == op)]

def mk(dt=4, dtb=0, variant=None, cm=None, **kw):
    global syms
    c = cmos_default(); c[0x10] = dt << 4 | dtb
    if cm: cm(c)
    fix_sums(c)
    keep = syms
    try:
        image, sy = (img, syms) if variant is None else vbuild(variant)
        syms = sy
        m = RG(image, sy, c, ram_kb=640, spin_ms=None, settle_ms=None, **kw)
        m.boot(0xF0000 + sy['post_setup_hook'])
    finally:
        syms = keep
    m.image = image
    return m

def go(m, ax, cx=1, dx=0, bx=0x7C00, es=0, **kw):
    t0 = m.tick(); r = m.int(0x13, ax=ax, cx=cx, dx=dx, bx=bx, es=es, max_insn=40_000_000, **kw)
    return r['ax'] >> 8, r['fl'] & 1, (m.tick() - t0) & 0xFFFF
def fresh(dt=4, variant=None, spt=18, rate=0, **kw):
    m = mk(dt, variant=variant, **kw); m.preformat(spt=spt, rate=rate, boot=BLANK); return m
def established(dt=4, variant=None, spt=18, rate=0, **kw):
    m = fresh(dt, variant, spt, rate, **kw)
    ah, cf, _ = go(m, 0x0201)
    assert ah == 0, ('first read of a preformatted disk', ah)
    m.ev.clear(); m.log.clear()
    return m
def pr(m, name): return int.from_bytes(m.mem(PH(name), 1), 'little')
def pair(name, fn, red=True):
    """fn(variant) -> (bool, message). Default build must satisfy it; the M13-behaviour build must not."""
    ok, msg = fn(None)
    check(name, ok, msg)
    if red:
        ok2, msg2 = fn(NOG3)
        RED(name + ' [on -DM14_NO_G3, the M13 behaviour]', not ok2, msg2)

# ============ A7: one attempt once the media is established; after AH=00h exactly one recalibrate; 40h and 80h never try another candidate
def a7_one_attempt(v):
    m = established(variant=v)
    m.trk.pop((0, 0))                                    # a track that always answers No Data
    ah, cf, _ = go(m, 0x0201)
    n46, n07 = len(m.cmds(0x46)), len(m.cmds(0x07))
    return ah == 4 and cf == 1 and n46 == 1 and n07 <= 1, f'AH={ah:02X} transfer commands={n46} recalibrates={n07}'
pair('A7a established media, a track that never reads: AH=04h after exactly 1 transfer command and at most 1 recalibrate', a7_one_attempt)
def a7_recal_once(v):
    m = established(variant=v)
    go(m, 0x0000); m.ev.clear()
    ah, cf, _ = go(m, 0x0201)
    return ah == 0 and len(m.cmds(0x07)) == 1, f'AH={ah:02X} recalibrates after AH=00h = {len(m.cmds(0x07))}'
check('A7b after AH=00h the next call recalibrates exactly once and reads (confirms; the M13 count is the same)', a7_recal_once(None)[0], a7_recal_once(None)[1])
def a7_no_recal_after_error(v):
    m = established(variant=v)
    m.trk.pop((0, 0)); go(m, 0x0201); m.ev.clear()
    m.preformat(spt=18, rate=0, boot=BLANK)
    ah, cf, _ = go(m, 0x0201)
    return ah == 0 and len(m.cmds(0x07)) == 0, f'AH={ah:02X} recalibrates in the call after a plain error = {len(m.cmds(0x07))}'
check('A7c a plain error leaves the position cache alone: the next good call needs no recalibrate (a guard: the M13 loop also ended with a valid cache)', a7_no_recal_after_error(None)[0], a7_no_recal_after_error(None)[1])
def a7_seek_fail(v):
    m = fresh(variant=v); m.recal_fail = True
    ah, cf, _ = go(m, 0x0201)
    n07 = len(m.cmds(0x07))
    # D144/D146 (M17 FPS-1, spec 5.4, D153 A7): fixture invalidated by an intentional contract change; semantic assertion retained; no acceptance threshold relaxed.
    # fd_recal now tries 4 times at runtime (was 2), so one candidate's failed recalibrate is 4 commands; "one candidate only" and "no READ ID" are unchanged.
    return ah == 0x40 and cf == 1 and n07 == 4 and not m.cmds(0x4A), f'AH={ah:02X} recalibrates={n07} READ IDs={len(m.cmds(0x4A))}'
pair('A7d media probe, the head cannot reach track 0 (recalibrate fails 4 times, M17 FPS-1): AH=40h at once, one candidate only (4 recalibrate commands), no READ ID', a7_seek_fail)
def a7_timeout(v):
    m = fresh(variant=v); m.disk = False
    ah, cf, _ = go(m, 0x0201)
    return ah == 0x80 and len(m.log) and len([x for x in m.log if x[0] == 'nodisk']) == 1, f'AH={ah:02X} log={m.log[:4]}'
check('A7e media probe, READ ID never ends: AH=80h after ONE READ ID (the M13 .tmo path, kept)', a7_timeout(None)[0], a7_timeout(None)[1])
def a7_dma(v):
    m = established(variant=v)
    ah, cf, _ = go(m, 0x0202, bx=0xFE00, es=0x1000)
    return ah == 9 and not m.cmds(0x46) and len(m.cmds(0x07)) == 0, f'AH={ah:02X} transfers={len(m.cmds(0x46))}'
check('A7f DMA boundary (09h) is final: no transfer command, no recalibrate', a7_dma(None)[0], a7_dma(None)[1])

# ============ A8: the private re-issue counter
m = established(); m.trk.pop((0, 0)); go(m, 0x0201)
check('A8a default build, always-failing track: FD_RTRY[A] = 0 and 1 transfer command (with A7 in place a passing counter test shows only that the instrument reads)', pr(m, 'FD_RTRY') == 0 and len(m.cmds(0x46)) == 1, f'{pr(m, "FD_RTRY")} {len(m.cmds(0x46))}')
RB = ('-DBUG_FD_RETRY',)
M14SYM = 'fd_rtry' in syms          # False when this file is run against the M13 source (a comparison run): the counter fixtures need the M14 symbols
def cnr(name): print('COULD-NOT-RUN', name, '| the M14 symbol this fixture patches is not in this image')
m = established(variant=RB); m.trk.pop((0, 0)); ah, _, _ = go(m, 0x0201); n = len(m.cmds(0x46))
check('A8b -DBUG_FD_RETRY (the M13 three-try loop kept as a fixture), always-failing track: FD_RTRY[A] equals the model\'s own count of extra attempts (2 of 3)', pr(m, 'FD_RTRY') == n - 1 == 2, f'counter={pr(m, "FD_RTRY")} transfers={n}')
m = established(variant=RB); m.fail_n = 1; ah, _, _ = go(m, 0x0201); n = len(m.cmds(0x46))
check('A8c -DBUG_FD_RETRY, the first attempt fails and the second passes: AH=00h and FD_RTRY[A] = 1', ah == 0 and pr(m, 'FD_RTRY') == 1 == n - 1, f'AH={ah:02X} counter={pr(m, "FD_RTRY")} transfers={n}')
def patched_in(variant, pat, rep, sym):
    image, sy = vbuild(variant)
    keep = globals()['syms']
    globals()['syms'] = sy
    try: return patched(image, pat, rep, sym), sy
    finally: globals()['syms'] = keep
def mk_img(image, sy, dt=4, **kw):
    global syms
    c = cmos_default(); c[0x10] = dt << 4; fix_sums(c)
    keep = syms; syms = sy
    try:
        m = RG(image, sy, c, ram_kb=640, spin_ms=None, settle_ms=None, **kw); m.boot(0xF0000 + sy['post_setup_hook'])
    finally: syms = keep
    m.preformat(spt=18, boot=BLANK); return m
if M14SYM:
    mut, sy = patched_in(RB, bytes.fromhex('fe 84 aa 00'), bytes([0x90] * 4), 'fd_rtry')
    m = mk_img(mut, sy); go(m, 0x0201); m.ev.clear(); m.fail_n = 1; ah, _, _ = go(m, 0x0201); n = len(m.cmds(0x46))
    RED('A8d the same fail-then-pass with the increment removed reads 0, not 1: the counter check can fail', ah == 0 and pr(m, 'FD_RTRY') == 0 and n == 2, f'counter={pr(m, "FD_RTRY")} transfers={n}')
else: cnr('A8d')
m = established(variant=RB); m.fail_n = 1; go(m, 0x0201); m.fail_n = 1; go(m, 0x0201)
c2 = pr(m, 'FD_RTRY'); ah, _, _ = go(m, 0x0000); c3 = pr(m, 'FD_RTRY')
check('A8e the counter accumulates across calls (2 after two fail-then-pass calls) and AH=00h clears it', c2 == 2 and c3 == 0, f'before reset {c2}, after {c3}')
def a8_reset(v):
    m = established(variant=v); m.uc.mem_write(PH('FD_RTRY'), bytes([7, 9])); go(m, 0x0000)
    return pr(m, 'FD_RTRY') == 0 and int.from_bytes(m.mem(PH('FD_RTRY') + 1, 1), 'little') == 0, f'{pr(m, "FD_RTRY")}'
pair('A8f AH=00h clears the counters of both drives', a8_reset)
m2 = fresh(variant=RB, rate=2, spt=9)                    # a 720 KB disk in the 1.44 drive: the probe fails its first candidate at the wrong rate, then finds 720
ah, _, _ = go(m2, 0x0201)
check('A8g probe READ IDs are not counted: a call that needed a second media candidate leaves FD_RTRY at 0', ah == 0 and len(m2.cmds(0x4A)) >= 2 and pr(m2, 'FD_RTRY') == 0, f'AH={ah:02X} READ IDs={len(m2.cmds(0x4A))} counter={pr(m2, "FD_RTRY")}')
def sat(variant, patch=None):
    image, sy = vbuild(variant) if variant else (img, syms)
    if patch:                                            # the compare-with-FFh branch (CMP byte [si+FD_RTRY], FFh; JE .x) is turned into two NOPs
        im = bytearray(image); lo = sy['fd_rtry']; pos = bytes(im[lo:lo + 64]).find(bytes.fromhex('80 bc aa 00 ff 1f 74')); assert pos >= 0
        im[lo + pos + 6] = 0x90; im[lo + pos + 7] = 0x90; image = bytes(im)
    m = mk_img(image, sy)
    for _ in range(300):
        m.uc.reg_write(UC_X86_REG_EBX, 0); m.uc.reg_write(UC_X86_REG_DS, 0x40); m.call('fd_rtry', max_insn=2000)
    return pr(m, 'FD_RTRY')
if M14SYM:
    v = sat(None)
    check('A8h 300 re-issues saturate the counter at FFh', v == 255, str(v))
    v = sat(None, 'nosat')
    RED('A8i with the saturation test removed the counter wraps (300 mod 256 = 44, not 255)', v == 300 % 256, str(v))
else: cnr('A8h'); cnr('A8i')

# ============ A9: a disk change answers 06h (80h if the line stays set) and stops
def a9_change(v):
    m = established(variant=v); m.line = True
    ah, cf, _ = go(m, 0x0201); n46 = len(m.cmds(0x46))
    ah2, cf2, _ = go(m, 0x0201)
    return ah == 6 and cf == 1 and n46 == 0 and ah2 == 0 and cf2 == 0, f'first AH={ah:02X} CF={cf} transfers={n46}, next AH={ah2:02X}'
pair('A9a AH=02h with the change line set: 06h with CF and no transfer, then 00h on the next call (the 06h does not repeat)', a9_change)
def a9_ops(v):
    r = {}
    for nm, ax, extra in (('verify', 0x0401, {}), ('write', 0x0301, dict(bx=0, es=0x1000))):
        m = established(variant=v); m.line = True; r[nm] = go(m, ax, **extra)[0]
    m = established(variant=v); m.line = True
    m.uc.mem_write(0x600, b''.join(bytes([0, 0, i, 2]) for i in range(1, 19)))
    r['format'] = go(m, 0x0512, cx=1, dx=0, bx=0x600, es=0)[0]
    return all(x == 6 for x in r.values()), str({k: f'{x:02X}' for k, x in r.items()})
pair('A9b AH=03h, 04h and 05h answer 06h on a disk change too', a9_ops)
def a9_empty(v):
    m = established(variant=v); m.line = True; m.disk = False
    a1, c1, t1 = go(m, 0x0201); n = len(m.cmds(0x4A)); a2, c2, t2 = go(m, 0x0201)
    return a1 == 0x80 and a2 == 0x80 and c1 == c2 == 1 and n == 0 and max(t1, t2) < 9, f'AH={a1:02X},{a2:02X} READ IDs={n} ticks={t1},{t2}'
pair('A9c an empty drive (line stays set after the step): 80h on every call with no READ ID and no probe time-out wait (under 9 ticks)', a9_empty)
def a9_type1(v):
    m = established(dt=1, spt=9, rate=2, variant=v); m.line = True; m.r3f7 = 0
    ah, cf, _ = go(m, 0x0201)
    return ah == 0 and m.r3f7 == 0, f'AH={ah:02X} line reads={m.r3f7}'
check('A9d a type 1 (360 KB) drive never reads the change line: the read succeeds with the line "set", 3F7 read 0 times', a9_type1(None)[0], a9_type1(None)[1])
check('A9d control: a type 4 drive does read the line (3F7 read at least once), so the zero above is not an unwired counter', (lambda m: (setattr(m, 'r3f7', 0), go(m, 0x0201), m.r3f7 > 0)[2])(established()), '')
def a9_others(v):
    m = established(variant=v); m.line = True; m.r3f7 = 0
    r = {n: go(m, ax, **k) for n, ax, k in (('08', 0x0800, {}), ('15', 0x1500, {}), ('17', 0x1704, {}), ('18', 0x1800, dict(cx=79 << 8 | 18)), ('01', 0x0100, {}))}
    return all(x[0] != 6 for x in r.values()) and m.r3f7 == 0, f'{ {k: x[0] for k, x in r.items()} } line reads={m.r3f7}'
check('A9e AH=01h, 08h, 15h, 17h and 18h never return 06h and never read the line', a9_others(None)[0], a9_others(None)[1])
def a9_16(v):
    m = established(variant=v); m.line = True
    a1, c1, _ = go(m, 0x1600); a2, c2, _ = go(m, 0x0201)
    return a1 == 6 and c1 == 1 and a2 == 0, f'AH=16h {a1:02X}/{c1}, then read {a2:02X}'
check('A9f AH=16h on a type 4 drive is unchanged (06h once; its step clears the latch, so the next read is 00h)', a9_16(None)[0], a9_16(None)[1])
# the bootstrap: INT 19h retries a failed floppy read
def boot19(m, max_insn=60_000_000):
    uc = m.uc; m.reset_req = False
    uc.reg_write(UC_X86_REG_CS, 0xF000)
    try: uc.emu_start(0xF0000 + m.syms['int19'], 0x7C00, 0, max_insn)
    except UcError: pass
    return uc.reg_read(UC_X86_REG_EIP) == 0x7C00
SECT = bytes(510) + b'\x55\xAA'
def boot_machine(image=None, sy=None, variant=None, **kw):
    cm = lambda c: c.__setitem__(0x39, 1)               # boot order: A: first
    if image is None: m = mk(4, variant=variant, cm=cm, **kw)
    else:
        global syms
        c = cmos_default(); c[0x10] = 4 << 4; c[0x39] = 1; fix_sums(c)
        keep = syms; syms = sy
        try: m = RG(image, sy, c, ram_kb=640, spin_ms=None, settle_ms=None, **kw); m.boot(0xF0000 + sy['post_setup_hook'])
        finally: syms = keep
    m.preformat(spt=18, boot=SECT); return m
m = boot_machine(); m.line = True; ok = boot19(m)
check('A9g cold boot with a disk in and the change line latched: the first read answers 06h and INT 19h retries it, so the boot sector runs (reaches 0000:7C00)', ok and len(m.cmds(0x46)) == 1, f'booted={ok} reads={len(m.cmds(0x46))}')
image, sy = (img, syms)
mut = bytearray(image); lo = sy['int19']; pos = bytes(mut[lo:lo + 600]).find(bytes.fromhex('84 d2 78'))
if pos >= 0:
    mut[lo + pos + 2] = 0xEB                             # JS .rd1 becomes JMP .rd1: floppy reads are single again
    m = boot_machine(bytes(mut), sy); m.line = True; ok = boot19(m)
    RED('A9g the same with the bootstrap retry removed (floppy reads single again): the 06h stops the boot', not ok, f'booted={ok}')
else: cnr('A9g retry-removed fixture')
m = boot_machine(); m.fail_n = 2; ok = boot19(m)
check('A9h a boot sector whose first two reads fail (no driver retry any more) still boots: INT 19h tries up to 4 times', ok and len(m.cmds(0x46)) == 3, f'booted={ok} reads={len(m.cmds(0x46))}')
m = boot_machine(); m.fail_n = 100; ok = boot19(m, 80_000_000)
check('A9i a floppy that never reads is tried exactly 4 times and then INT 18h (no endless loop)', not ok and len(m.cmds(0x46)) == 4, f'booted={ok} reads={len(m.cmds(0x46))}')
m = boot_machine(); m.disk = False; ok = boot19(m, 80_000_000)
check('A9j an empty drive (80h) stops the bootstrap loop at the first try', not ok and len([x for x in m.log if x[0] == 'nodisk']) == 1, f'booted={ok} READ IDs hung={len([x for x in m.log if x[0] == "nodisk"])}')

# ============ A10: AH=16h on a drive with no change line
def a10_t1(v):
    m = mk(1, variant=v); m.ev.clear(); m.r3f7 = 0
    ah, cf, _ = go(m, 0x1600)
    return ah == 6 and cf == 1 and not m.ev and m.r3f7 == 0, f'AH={ah:02X} CF={cf} events={m.ev[:3]} line reads={m.r3f7}'
pair('A10a type 1 drive, AH=16h: 06h with CF, controller untouched', a10_t1)
def a10_t4(v):
    m = established(variant=v); a0, c0, _ = go(m, 0x1600); m.line = True; a1, c1, _ = go(m, 0x1600)
    return a0 == 0 and c0 == 0 and a1 == 6 and c1 == 1, f'clear {a0:02X}/{c0}, set {a1:02X}/{c1}'
check('A10b type 4 drive: 00h when the line is clear, 06h when set (unchanged)', a10_t4(None)[0], a10_t4(None)[1])
m = mk(0, 0); ah, cf, _ = go(m, 0x1600); a15, c15, _ = go(m, 0x1500)
check('A10c type 0 (no drive): AH=16h answers 80h with CF (Atlas already did; reported), AH=15h says no drive with CF clear', ah == 0x80 and cf == 1 and c15 == 0, f'AH=16h {ah:02X}/{cf}, AH=15h {a15:02X}/{c15}')

# ============ A11: AH=18h returns the table of the MEDIA
def rows(image, sy, sym, n, w): o = sy[sym]; return [bytes(image[o + i * w:o + (i + 1) * w]) for i in range(n)]
MED = rows(img, syms, 'fd_media', 6, 6); CAND = rows(img, syms, 'fd_cand', 6, 4); DPT = rows(img, syms, 'fd_dpt', 6, 11)
def setmedia(m, cx):
    ah, cf, _ = go(m, 0x1800, cx=cx)
    es = m.uc.reg_read(UC_X86_REG_ES); di = m.uc.reg_read(UC_X86_REG_DI)
    return ah, cf, bytes(m.mem((es << 4) + di, 11))
def a11_all(v):
    bad = []; n = 0
    for t in range(1, 6):
        for idx in [x for x in CAND[t] if x != 0xFF]:
            med = MED[idx]; cx = (med[2] - 1) << 8 | med[1]
            m = mk(t, variant=v); ah, cf, tb = setmedia(m, cx); n += 1
            gap_want = 0x2A if med[4] else med[3]            # the double-step 360-in-1.2 entry keeps 23h inside Atlas, the table says 2Ah
            if not (ah == 0 and tb[4] == med[1] and tb[5] == gap_want and tb[7] == med[5]): bad.append((t, idx, f'{ah:02X}', tb.hex()))
            if idx == CAND[t][0] and tb != DPT[t]: bad.append((t, idx, 'native table differs from fd_dpt', tb.hex()))
    return not bad and n == sum(1 for t in range(1, 6) for x in CAND[t] if x != 0xFF), f'{n} drive-type x candidate pairs from the image tables; mismatches: {bad[:3]}'
pair('A11a for every drive type and every medium it can take (derived from fd_cand/fd_media in the image): AH=18h with CH=last cylinder, CL=sectors gives a table with those sectors, the medium\'s gap and format gap; the native one is byte-identical to fd_dpt', a11_all)
def a11_nomatch(v):
    bad = []; n = 0
    for t in range(1, 6):
        allowed = {c for c in CAND[t] if c != 0xFF}
        for idx in range(6):
            if idx in allowed: continue
            med = MED[idx]; cx = (med[2] - 1) << 8 | med[1]
            if any((MED[a][2] - 1) << 8 | MED[a][1] == cx for a in allowed): continue
            m = mk(t, variant=v)
            before = bytes(m.mem(0x490, 8)); ah, cf, tb = setmedia(m, cx); after = bytes(m.mem(0x490, 8)); n += 1
            if not (ah == 0x0C and cf == 1 and before == after): bad.append((t, idx, f'{ah:02X}'))
    return not bad and n >= 4, f'{n} impossible pairs; failures {bad[:3]}'
check('A11b a combination the drive cannot take (e.g. 9 sectors/39 on a type 4, 18 sectors on a type 3): 0Ch with CF, and the media-state bytes 40:90-97 are untouched', a11_nomatch(None)[0], a11_nomatch(None)[1])
m = mk(4); ah, cf, tb = setmedia(m, 79 << 8 | 9)
check('A11c the brief\'s example: type 4, CX=4F09 gives a table with byte 4 = 09h, read gap 2Ah, format gap 50h', ah == 0 and tb[4] == 9 and tb[5] == 0x2A and tb[7] == 0x50, tb.hex())
m = mk(2); ah, cf, tb = setmedia(m, 39 << 8 | 9)
check('A11d type 2, CX=2709 (360 KB in a 1.2 MB drive): byte 4 = 09h, gap 2Ah, format gap 50h', ah == 0 and tb[4] == 9 and tb[5] == 0x2A and tb[7] == 0x50, tb.hex())
m = mk(4); ah, cf, tb = setmedia(m, 39 << 8 | 9)
check('A11e type 4, CX=2709 (a 40-track disk in a 1.44 drive): 0Ch', ah == 0x0C and cf == 1, f'{ah:02X}')
_t = setmedia(mk(4, variant=NOG3), 79 << 8 | 9)[2]
RED('A11c on the M13 behaviour: type 4 CX=4F09 returns the 18-sector table (byte 4 = 12h)', _t[4] == 18, _t.hex())

# ============ A12: the boot-time TRK0 check (CMOS 3Dh bit 6)
# D144/D146 (M17 FPS-1, D152/D153; Fable review 1 I-b, D154): fixture invalidated by an intentional contract change; semantic assertion retained; no acceptance
# threshold relaxed. fs_one and its texts (s_fsok ...) became fps_init + fps_drive and the spec section 9 texts; each A12 row keeps its case and its guards
# (the sequence 10..0 / 8..0, one SENSE DRIVE STATUS per step command, the rate written right before every seek, a failure is never the pass text). The pass
# result is the pass text; a failure is any other text (fs_one's CF is not part of fps_drive's contract). The TXT names are read from the image's symbols,
# so a build without them is an empty dict and a FAIL line, never a crash. The RED reference is the M13 behaviour, which since FPS-1 also needs -DM17_NO_FPS1.
FPS_TXT = ('s_fpp1', 's_fpn0', 's_fps1', 's_fps0', 's_fpe1', 's_fpla', 's_fpwd', 's_fptmo')
TXT = {n: syms[n] for n in FPS_TXT if n in syms}
NOG3F = NOG3 + ('-DM17_NO_FPS1',)
def pair12(name, fn):
    ok, msg = fn(None); check(name, ok, msg)
    ok2, msg2 = fn(NOG3F); RED(name + ' [on -DM14_NO_G3 -DM17_NO_FPS1, the M13 behaviour]', not ok2, msg2)
def fsone(v, dt=4, drive=0, **model):
    m = mk(dt, dtb=0, variant=v)
    for k, x in model.items(): setattr(m, k, x)
    uc = m.uc; uc.reg_write(UC_X86_REG_DS, 0x40); uc.reg_write(UC_X86_REG_EBX, drive)
    m.ev.clear(); m.log.clear()
    if 'fps_drive' in m.syms:
        m.call('fps_init', max_insn=20_000_000)
        uc.reg_write(UC_X86_REG_DS, 0x40); uc.reg_write(UC_X86_REG_EBX, drive)
        m.call('fps_drive', max_insn=60_000_000)
    else:
        m.call('fs_one', max_insn=60_000_000)
    si = uc.reg_read(UC_X86_REG_SI)
    names = {v2: k for k, v2 in m.syms.items() if k in FPS_TXT}
    txt = names.get(si, hex(si))
    return m, txt, 0 if txt == 's_fpp1' else 1
def a12_ok(v):
    m, txt, cf = fsone(v)
    seeks = [e[2] for e in m.cmds(0x0F)]; senses = m.cmds(0x04); steps = len(seeks) + len(m.cmds(0x07))
    want = list(range(10, -1, -1))
    pre = all(i > 0 and m.ev[i - 1][0] == 'rate' for i, e in enumerate(m.ev) if e[0] == 'cmd' and e[1][0] == 0x0F)
    return txt == 's_fpp1' and cf == 0 and seeks == want and len(senses) == steps == 12 and pre, f'{txt} CF={cf} seeks={seeks} SENSE DRIVE STATUS x{len(senses)} step commands={steps} rate written before every seek={pre}'
pair12('A12a a normal 1.44 MB drive A: seeks 10,9,...,0, one SENSE DRIVE STATUS per step command (after the recalibrate, at 10, at 9..0: 12, D153 A1), the data rate written right before every seek, and the PASS_RANGE text', a12_ok)
def a12_t1(v):
    m, txt, cf = fsone(v, dt=1)
    seeks = [e[2] for e in m.cmds(0x0F)]; steps = len(seeks) + len(m.cmds(0x07))
    return txt == 's_fpp1' and cf == 0 and seeks == list(range(8, -1, -1)) and len(m.cmds(0x04)) == steps == 10, f'{txt} seeks={seeks} senses={len(m.cmds(0x04))} step commands={steps}'
pair12('A12b a 40-track type 1 drive starts at cylinder 8: seeks 8,...,0 and one SENSE DRIVE STATUS per step command (10)', a12_t1)
for nm, at in (('1', 1), ('2', 2)):
    def f(v, at=at):
        m, txt, cf = fsone(v, trk0_at=at)
        return txt == 's_fpe1' and cf == 1, f'TRK0 asserting from cylinder {at}: line {txt} CF={cf}'
    pair12(f'A12c{nm} TRK0 asserts already at cylinder {at}: the EARLY_TRK0 fault text (never the pass text)', f)
def a12_never(v):
    m, txt, cf = fsone(v, trk0_at='never')
    return txt == 's_fps0' and cf == 1, f'{txt} CF={cf}'
pair12('A12d the sensor never shows TRK0, not even at cylinder 0 (the FDC\'s own recalibrate said OK): the STUCK_FALSE_AT_0 fault text', a12_never)
def a12_tmo(v):
    m, txt, cf = fsone(v, no_sense=True)
    return txt == 's_fptmo' and cf == 1, f'{txt} CF={cf}'
pair12('A12e SENSE DRIVE STATUS never answers: bounded, the controller (TIMEOUT) text', a12_tmo)
def a12_seekfail(v):
    m, txt, cf = fsone(v, seek_fail=True)
    return txt in FPS_TXT and txt != 's_fpp1' and cf == 1, f'{txt} CF={cf}'
check('A12f a seek that does not arrive: a failure text (never the pass text) and the call returns', a12_seekfail(None)[0], a12_seekfail(None)[1])
# the wording says what was measured (A12g inverted under D144/D146: the pass line never claims "seek OK" and states the honest limit)
def _txt(n): return bytes(img[syms[n]:syms[n] + 80]).split(b'\0')[0].decode() if n in syms else None
ok_txt, ok_tail = _txt('s_fpp1'), _txt('s_fpp2')
check('A12g the pass line never starts with "seek OK" and contains "Alignment not checked"', ok_txt is not None and ok_tail is not None and not ok_txt.startswith('seek OK')
      and 'Alignment not checked' in ok_txt + ok_tail and b'seek OK, TRK0 checked' not in img, f'{ok_txt!r} + N + {ok_tail!r}')

# ============ A13: VERSION before PERPENDICULAR MODE
def a13_plain(v):
    m = fresh(5, variant=v); m.ver = 0x80
    ah, cf, _ = go(m, 0x0201)
    return ah == 0 and not m.cmds(0x12) and (v is not None or pr(m, 'FD_VER') == 2), f'AH={ah:02X} PERPENDICULAR commands={m.cmds(0x12)} VERSION asked={len(m.cmds(0x10))} FD_VER={pr(m, "FD_VER")}'
pair('A13a type 5 drive, the controller answers 80h to VERSION: no PERPENDICULAR MODE command is ever sent, the 1.44 MB disk still reads, FD_VER = 2', a13_plain)
def a13_enh(v):
    m = fresh(5, variant=v); m.ver = 0x90
    ah, cf, _ = go(m, 0x0201); p = m.cmds(0x12)
    return ah == 0 and any(c[1] == 0x83 for c in p) and any(c[1] == 0x80 for c in p) and (v is not None or pr(m, 'FD_VER') == 1), f'AH={ah:02X} 12h bytes={[hex(c[1]) for c in p]} FD_VER={pr(m, "FD_VER")}'
check('A13b the controller answers 90h: PERPENDICULAR MODE is sent as before (83h for the 1 Mbps candidate, 80h for the others), FD_VER = 1', a13_enh(None)[0], a13_enh(None)[1])
m = fresh(5); m.ver = None; ah, cf, _ = go(m, 0x0201)
_i = m.ev.index(('cmd', (0x10,))) if ('cmd', (0x10,)) in m.ev else len(m.ev)       # no VERSION at all (the M13 behaviour) leaves an empty slice, which fails the check
check('A13c VERSION never answers: bounded, counted as "not enhanced" (FD_VER = 2), the FDC is reset right after it (DOR 00h then 0Ch), no 12h, the read works', ah == 0 and pr(m, 'FD_VER') == 2 and not m.cmds(0x12) and m.ev[_i + 1:_i + 3] == [('dor', 0), ('dor', 12)], f'AH={ah:02X} FD_VER={pr(m, "FD_VER")} after VERSION: {m.ev[_i + 1:_i + 3]}')
m = fresh(5); m.ver = 0x80; go(m, 0x0201); go(m, 0x0201, cx=2); go(m, 0x0000); go(m, 0x0201)
check('A13d VERSION is sent once per boot, not per call (3 reads and a reset: one 10h command)', len(m.cmds(0x10)) == 1, f'{len(m.cmds(0x10))}')
m = established(4); m.ver = 0x90; go(m, 0x0201)
check('A13e types 1 to 4 never see VERSION or PERPENDICULAR MODE', not m.cmds(0x10) and not m.cmds(0x12) and pr(m, 'FD_VER') == 0, f'{m.cmds(0x10)} {m.cmds(0x12)}')
m = mk(5); ah0, _, tb0 = setmedia(m, 79 << 8 | 36)
m = fresh(5); m.ver = 0x80; go(m, 0x0201); ah1, cf1, _ = go(m, 0x1800, cx=79 << 8 | 36)
m2 = fresh(5); m2.ver = 0x90; go(m2, 0x0201); ah2, cf2, _ = go(m2, 0x1800, cx=79 << 8 | 36)
check('A13f 2.88 MB candidate: before VERSION is known AH=18h matches it (pure BDA); on a plain controller it gives 0Ch; on an enhanced one it still matches', ah0 == 0 and ah1 == 0x0C and cf1 == 1 and ah2 == 0, f'unknown {ah0:02X}, plain {ah1:02X}, enhanced {ah2:02X}')
m = fresh(5); m.ver = 0x80; m.uc.mem_write(0x600, b''.join(bytes([0, 0, i, 2]) for i in range(1, 19)))
ah, cf, _ = go(m, 0x0512, cx=1, bx=0x600); f = [x for x in m.log if x[0] == 'format']
check('A13g FORMAT on a type 5 drive with a plain controller (no media chosen yet) formats the first medium it can run (1.44 MB: 18 sectors, rate 0), not 2.88 MB', ah == 0 and f and f[0][1] == 0 and f[0][5] == 18, f'AH={ah:02X} {f[:1]}')

# ============ A14: format gaps per medium
CONTRACT = {9: 0x50, 15: 0x54, 18: 0x6C, 36: 0x54}      # format gap by sectors per track: 360/720 KB 50h, 1.2 MB 54h, 1.44 MB 6Ch, 2.88 MB 54h
def gaps(image, sy):
    med = rows(image, sy, 'fd_media', 6, 6); dpt = rows(image, sy, 'fd_dpt', 6, 11); bad = []
    for i, r in enumerate(med):
        if r[5] != CONTRACT.get(r[1]): bad.append(('fd_media', i, f'spt {r[1]} format gap {r[5]:02X}'))
    for t in range(6):
        r = dpt[t]
        if r[4] != 0 and r[7] != CONTRACT.get(r[4]): bad.append(('fd_dpt', t, f'spt {r[4]} format gap {r[7]:02X}'))
    if 'fd_mdpt' in sy:
        for i, r in enumerate(rows(image, sy, 'fd_mdpt', 6, 11)):
            if r[7] != CONTRACT.get(r[4]): bad.append(('fd_mdpt', i, f'spt {r[4]} format gap {r[7]:02X}'))
            if r[7] != med[i][5] or r[4] != med[i][1]: bad.append(('fd_mdpt vs fd_media', i, r.hex()))
    if med[5][3] != 0x1B or dpt[5][5] != 0x1B: bad.append(('2.88 read gap', med[5][3], dpt[5][5]))
    return bad
b = gaps(img, syms)
check('A14a every row of fd_media, fd_dpt and fd_mdpt (read from the image) carries the contract format gap for its sectors per track: 50h (9), 54h (15), 6Ch (18), 54h (36); 2.88 MB read gap 1Bh', not b, str(b[:3]))
im2, sy2 = vbuild(NOG3); b2 = gaps(im2, sy2)
RED('A14a on the M13 behaviour: the 2.88 MB row (38h/53h) is caught', any(x[1] == 5 or x[0] == '2.88 read gap' for x in b2), str(b2[:3]))
im3, sy3 = vbuild(('-DNO_G_GAP',)); b3 = gaps(im3, sy3)
RED('A14b the wrong build the brief names (-DNO_G_GAP, 1.44 MB format gap 54h) is caught', any(x[1] == 0 for x in b3), str(b3[:3]))
def fmt_gpl(dt, v, setup, spt, ver=0x90):
    m = mk(dt, variant=v); m.ver = ver; m.preformat(spt=spt, boot=BLANK)
    m.int(0x13, ax=setup[0], cx=setup[1], dx=0)
    m.uc.mem_write(0x600, b''.join(bytes([3, 0, i, 2]) for i in range(1, spt + 1))); m.log.clear()
    ah, cf, _ = go(m, 0x0500 | spt, cx=3 << 8 | 1, bx=0x600)
    f = [x for x in m.log if x[0] == 'format']
    return ah, (f[0][6] if f else None)
for name, dt, setup, spt, want in (('720 KB in a 1.44 drive', 4, (0x1800, 79 << 8 | 9), 9, 0x50), ('1.2 MB', 2, (0x1800, 79 << 8 | 15), 15, 0x54), ('360 KB', 1, (0x1801, 39 << 8 | 9), 9, 0x50), ('1.44 MB', 4, (0x1800, 79 << 8 | 18), 18, 0x6C)):
    ah, g = fmt_gpl(dt, None, setup, spt)
    check(f'A14c FORMAT TRACK of {name} sends gap {want:02X}h (the controller model\'s capacity rule accepts it)', ah == 0 and g == want, f'AH={ah:02X} gap={g}')
ah, g = fmt_gpl(5, None, (0x1800, 79 << 8 | 36), 36)
ah0, g0 = fmt_gpl(5, NOG3, (0x1800, 79 << 8 | 36), 36)
check('A14d FORMAT TRACK of 2.88 MB on an enhanced controller sends gap 54h (Linux drivers/block/floppy.c E2880); the track fits the model\'s 25,000-byte rule', ah == 0 and g == 0x54, f'AH={ah:02X} gap={g:02X}' if g else f'AH={ah:02X}')
RED('A14d on the M13 behaviour the same format sends 53h', g0 == 0x53, f'AH={ah0:02X} gap={g0}')

print(f'{"FAIL" if fails else "OK"}: {fails} failed (defs {sys.argv[1:]})')
sys.exit(1 if fails else 0)
