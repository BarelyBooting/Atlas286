# SPDX-License-Identifier: MIT
"""M9g floppy (iron F11 candidates), Unicorn + the strict RF model of tests/test_floppy_m9f.py (executed here up to its section A, so there is ONE model).
Every property is driven in both directions: the default build (all M9g switches ON) must meet it, and the variant build with ONE switch off (-DNO_G_*, listed in
src/storage/floppy.inc) must FAIL the same check (a RED line passes when the check sees the failure).  Nothing here ran on iron; the model's thresholds are the
survey's consensus (docs/M9g.md), not measurements of a drive.
Usage: python tests/test_floppy_m9g.py [-D...]   exit 1 on any FAIL."""
import sys, os, re, subprocess, pathlib; sys.path.insert(0, 'tests')
_src = open('tests/test_floppy_m9f.py', encoding='utf-8').read().split('# ======================= A.')[0]
exec(compile(_src, 'test_floppy_m9f.py[model]', 'exec'))
RED = lambda n, cond, msg='': check('RED ' + n, cond, msg)
BLANK = b'\x00' * 512
def fresh(variant=None, dt=4, fmt=True, **kw):
    m = mkm(variant=variant, dt=dt, **kw)
    if fmt: m.preformat(boot=BLANK)
    return m
def call(m, ax, cx=1, dx=0, bx=0x7C00, es=0, **kw):
    t0 = m.tick(); r = m.int(0x13, ax=ax, cx=cx, dx=dx, bx=bx, es=es, max_insn=40_000_000, **kw)
    return r['ax'] >> 8, (m.tick() - t0) & 0xFFFF
def age(m, ticks=30):
    m.motor_t -= ticks
    st = int.from_bytes(m.mem(PH('FD_MST'), 2), 'little'); m.uc.mem_write(PH('FD_MST'), ((st - ticks) & 0xFFFF).to_bytes(2, 'little'))
def lst(l): return [hex(x) for x in l]

# ============ G1: spin-up before the data command: 1.0 s write/format, 0.625 s read/verify/media probe (model: worst-case phase)
m = fresh(spin_r=625, spin_w=None, spin_ms=None); ah_r, tk_r = call(m, 0x0201)
check('G1a cold READ needs 0.625 s: fd_spin waits long enough (media probe READ ID and the read both complete)', ah_r == 0, f'AH={ah_r:02X} ticks={tk_r} notready={[x for x in m.log if x[0] == "notready"][:1]}')
# M18 FL-15 (D176): fixture invalidated by an intentional contract change; semantic assertion retained; no acceptance threshold relaxed. Since FL-15 every
# transfer SEEKs (and settles) even on its own cylinder, which adds enough time before the READ that the no-spin-up build happens to pass the 500 ms property.
# The RED therefore rebuilds the behaviour it was written against with -DM18_NO_FL15 as well (no SEEK on the same cylinder, as in M9f-M17).
# [Superseded 2026-10-25: variant=('-DNO_G_SPIN',...) without -DM18_NO_FL15]
m = fresh(variant=('-DNO_G_SPIN', '-DM18_NO_FL15'), spin_r=625, spin_ms=None); ah, tk = call(m, 0x0201)
RED('G1a the same with -DNO_G_SPIN (10 ticks, 494 ms): the READ fails', ah != 0, f'AH={ah:02X}')
m = fresh(spin_w=1000, spin_r=None, spin_ms=None); m.int(0x13, ax=0x1800, cx=79 << 8 | 18, dx=0); ah_w, tk_w = call(m, 0x0301, bx=0, es=0x1000)
check('G1b cold WRITE needs 1.0 s: fd_spin waits long enough', ah_w == 0, f'AH={ah_w:02X} ticks={tk_w} notready={[x for x in m.log if x[0] == "notready"][:1]}')
m = fresh(variant=('-DNO_G_SPIN',), spin_w=1000, spin_r=None, spin_ms=None); m.int(0x13, ax=0x1800, cx=79 << 8 | 18, dx=0); ah, tk = call(m, 0x0301, bx=0, es=0x1000)
RED('G1b the same with -DNO_G_SPIN: the WRITE fails (AH=80, controller never answered)', ah != 0, f'AH={ah:02X}')
m = fresh(spin_w=1000, spin_r=None, spin_ms=None); m.int(0x13, ax=0x1800, cx=79 << 8 | 18, dx=0); m.uc.mem_write(0x600, b''.join(bytes([0, 0, i, 2]) for i in range(1, 19)))
ah_f, tk_f = call(m, 0x0512, bx=0x600)
check('G1c cold FORMAT needs 1.0 s: fd_spin waits long enough', ah_f == 0, f'AH={ah_f:02X} ticks={tk_f}')
m = fresh(variant=('-DNO_G_SPIN',), spin_w=1000, spin_r=None, spin_ms=None); m.int(0x13, ax=0x1800, cx=79 << 8 | 18, dx=0); m.uc.mem_write(0x600, b''.join(bytes([0, 0, i, 2]) for i in range(1, 19)))
ah, tk = call(m, 0x0512, bx=0x600)
RED('G1c the same with -DNO_G_SPIN: the FORMAT fails', ah != 0, f'AH={ah:02X}')
check('G1d a cold read waits less than a cold write (0.625 s vs 1.0 s: at least 5 ticks apart)', tk_w - tk_r >= 5 or tk_f - tk_r >= 5, f'read {tk_r} ticks, write {tk_w}, format {tk_f}')
# the write minimum is 8 units: a mutant that gives a write only 5 units is caught (model: a write after a read on the SAME motor run still needs 1.0 s from the start)
mut = patched(img, bytes.fromhex('80 7e ff 45 75 02 b0 08'), bytes.fromhex('80 7e ff 45 75 02 b0 05'), 'fd_attempt')
for nm, image in (('', None), ('mutant (write minimum 5 units instead of 8)', mut)):
    m = mkm(image, spin_r=625, spin_w=1000, spin_ms=None); m.preformat(boot=BLANK)
    a1, _ = call(m, 0x0201); a2, t2 = call(m, 0x0301, bx=0, es=0x1000)
    if not nm: check('G2a "just started": a WRITE right after a READ on the same motor run still gets its full 1.0 s (waits the remainder only)', a1 == 0 and a2 == 0, f'read AH={a1:02X} write AH={a2:02X} write took {t2} ticks')
    else: RED('G2a ' + nm + ' fails the model (write before 1.0 s)', a1 == 0 and a2 != 0, f'read AH={a1:02X} write AH={a2:02X}')
# only when needed: an old motor costs nothing
m = fresh(spin_r=625, spin_w=1000, spin_ms=None); call(m, 0x0200 | 1)               # first call: reset, motor on
call(m, 0x0201); age(m, 30)
ah_o, tk_o = call(m, 0x0201, cx=2)
m = fresh(spin_r=625, spin_w=1000, spin_ms=None); ah_c, tk_c = call(m, 0x0201, cx=2)
check('G2b a motor already running for >= 1 s costs no spin wait: the READ takes <= 6 ticks (seek settle only), the cold one takes at least 10 more', ah_o == 0 and tk_o <= 6 and tk_c - tk_o >= 10, f'old motor {tk_o} ticks, cold {tk_c} ticks')
RED('G2b control: the cold call is not cheap, so the "old motor" measurement can fail', tk_c > 6, f'cold {tk_c} ticks')

# ============ G3: the caller's INT 1Eh table is honoured when sane (settle ms, motor start 1/8 s), defaults when not
def with_table(m, settle, motor):
    base = syms['fd_dpt'] + 11 * 4                      # the 1.44 MB entry of the ROM table, copied to RAM and patched
    t = bytearray(m.mem(0xF0000 + base, 11)); t[9] = settle; t[10] = motor
    m.uc.mem_write(0x700, bytes(t)); m.uc.mem_write(0x78, (0x700).to_bytes(2, 'little') + (0).to_bytes(2, 'little'))
m = fresh(spin_r=3000, spin_w=None, spin_ms=None); with_table(m, 15, 24); ah, tk = call(m, 0x0201)
check('G3a table motor-start 24 (3.0 s) is used for a read: the 3000 ms model needs it', ah == 0, f'AH={ah:02X} ticks={tk}')
m = fresh(spin_r=3000, spin_w=None, spin_ms=None); with_table(m, 15, 0); ah, tk = call(m, 0x0201)
check('G3b an insane table (motor start 0) falls back to the defaults (0.625 s): a model that needs 3000 ms is NOT satisfied, one that needs 625 is', ah != 0, f'AH={ah:02X}')
m = fresh(spin_r=625, spin_w=1000, spin_ms=None); with_table(m, 200, 0); m.int(0x13, ax=0x1800, cx=79 << 8 | 18, dx=0); ah, tk = call(m, 0x0301, bx=0, es=0x1000)
check('G3c an insane table (settle 200, motor 0) gives the default 1.0 s write spin-up', ah == 0, f'AH={ah:02X}')
m = fresh(variant=('-DNO_G_SPIN',), spin_r=3000, spin_w=None, spin_ms=None); with_table(m, 15, 24); ah, tk = call(m, 0x0201)
RED('G3a -DNO_G_SPIN ignores the table: the 3000 ms model fails', ah != 0, f'AH={ah:02X}')
def fmt_settle(variant, settle, cyl=3):
    m = mkm(variant=variant, spin_ms=None, settle_ms=settle); m.preformat(boot=BLANK)
    for ah, cx in ((0, 0), (0x16, 0), (0x18, 79 << 8 | 18)): m.int(0x13, ax=ah << 8, cx=cx, dx=0)
    with_table(m, settle, 8); age(m)
    r = fdtest_seq(m, cyl=cyl, preamble=False); f = [x for x in m.log if x[0] == 'format']
    return r, f[0][-1] if f else None
r, ms = fmt_settle(None, 100)
check('G3d table settle 100 ms is waited after the seek (>= 100 ms before the FORMAT; 3 ticks)', ms is not None and ms >= 100 and allok({k: v for k, v in r.items() if k != 'chg'}), f'{ms} ms {r}')
r, ms = fmt_settle(('-DNO_G_SETTLE',), 100)
RED('G3d -DNO_G_SETTLE: only the old one-tick edge', ms is not None and ms < 100, f'{ms} ms')

# ============ G4: FORMAT TRACK result judged on ST0, ST1 and ST2; G5: No Data and Missing Address Mark split
CASES = [((0x00, 0x00, 0x00), 0x00, 'clean'), ((0x00, 0x04, 0x00), 0x04, 'ST0 clean, ST1 No Data'), ((0x00, 0x01, 0x00), 0x02, 'ST0 clean, ST1 Missing Address Mark'),
         ((0x00, 0x10, 0x00), 0x08, 'ST0 clean, ST1 Overrun'), ((0x00, 0x20, 0x00), 0x10, 'ST0 clean, ST1 CRC'), ((0x00, 0x00, 0x01), 0x02, 'ST0 clean, ST2 Missing Address Mark (data)'),
         ((0x00, 0x00, 0x20), 0x10, 'ST0 clean, ST2 CRC in data'), ((0x00, 0x02, 0x00), 0x03, 'ST0 clean, ST1 Not Writable'), ((0x40, 0x02, 0x00), 0x03, 'ST0 abnormal, ST1 Not Writable (write-protected)'),
         ((0x40, 0x05, 0x00), 0x04, 'ST0 abnormal, ST1 No Data + Missing Address Mark (blank disk)'), ((0x40, 0x01, 0x00), 0x02, 'ST0 abnormal, ST1 Missing Address Mark alone'),
         ((0x40, 0x10, 0x00), 0x08, 'ST0 abnormal, Overrun'), ((0x40, 0x20, 0x00), 0x10, 'ST0 abnormal, CRC')]
def fmt_cases(variant):
    m = fresh(variant=variant, spin_ms=None, settle_ms=None)
    m.int(0x13, ax=0x1800, cx=79 << 8 | 18, dx=0); m.uc.mem_write(0x600, b''.join(bytes([0, 0, i, 2]) for i in range(1, 19)))
    out = []
    for res, want, name in CASES:
        m.fmt_res = list(res); ah, _ = call(m, 0x0512, bx=0x600); out.append((name, want, ah))
    m.fmt_res = None; m.dead = True; ah, _ = call(m, 0x0512, bx=0x600); out.append(('controller never answers (timeout)', 0x80, ah))
    return out
out = fmt_cases(None)
check('G4a FORMAT TRACK maps ST0/ST1/ST2 to AH: ' + '; '.join(f'{n} -> {w:02X}' for n, w, a in out), all(w == a for n, w, a in out), str([(n, hex(w), hex(a)) for n, w, a in out if w != a]))
out = fmt_cases(('-DNO_G_FMTCHK',))
bad = [n for n, w, a in out if w != a]
RED('G4a -DNO_G_FMTCHK (ST0 only, no READ ID) misreports ST0-clean flagged results as success', any('ST0 clean, ST1' in n or 'ST2' in n for n in bad), f'{len(bad)} of {len(out)} cases differ: {bad}')
def read_st1(variant, st1):
    m = fresh(variant=variant, spin_ms=None, settle_ms=None); m.trk[(0, 0)]['ids'] = [x for x in m.trk[(0, 0)]['ids'] if x[2] != 2]; m.read_st1 = st1      # sector 2 of track 0/0 cannot be found
    return call(m, 0x0202)[0]
got = {st1: read_st1(None, st1) for st1 in (0x01, 0x04, 0x05)}
check('G5a READ: ST1 Missing Address Mark alone -> AH=02, No Data -> 04, both (a blank disk) -> 04', got == {0x01: 2, 0x04: 4, 0x05: 4}, str(got))
RED('G5a -DNO_G_STSPLIT maps Missing Address Mark to 04 as M6-M9f did', read_st1(('-DNO_G_STSPLIT',), 0x01) == 4, '')
m = fresh(spin_ms=None, settle_ms=None); m.write_dead = True; m.int(0x13, ax=0x1800, cx=79 << 8 | 18, dx=0); m.uc.mem_write(0x600, b''.join(bytes([0, 0, i, 2]) for i in range(1, 19)))
ah, _ = call(m, 0x0512, bx=0x600)
m2 = fresh(variant=('-DNO_G_FMTID',), spin_ms=None, settle_ms=None); m2.write_dead = True; m2.int(0x13, ax=0x1800, cx=79 << 8 | 18, dx=0); m2.uc.mem_write(0x600, b''.join(bytes([0, 0, i, 2]) for i in range(1, 19)))
ah2, _ = call(m2, 0x0512, bx=0x600)
check('G4b a format that wrote no readable header (dead write channel) is refused with AH=02 by the READ ID that follows the format', ah == 2, f'AH={ah:02X}')
RED('G4b -DNO_G_FMTID reports it as success (the F11 signature)', ah2 == 0, f'AH={ah2:02X}')
m = fresh(spin_ms=None, settle_ms=None); m.int(0x13, ax=0x1800, cx=79 << 8 | 18, dx=0); m.uc.mem_write(0x600, b''.join(bytes([5, 1, i, 2]) for i in range(1, 19)))
m.tracing = True; m.trace.clear(); ah, _ = call(m, 0x0512, cx=5 << 8 | 1, dx=0x0100, bx=0x600); b = [v for p, v in m.trace if p == 0x3F5]
check('G4c READ ID follows the FORMAT on the head just formatted: last FDC bytes are 4Ah, 04h (head 1, drive 0)', ah == 0 and b[-2:] == [0x4A, 0x04], str(lst(b[-8:])))

# ============ G6: SPECIFY AFh 02h for 3.5" drive types, DFh 02h for 5.25", at init and after every reset
def specify_bytes(variant, dt, how):
    m = fresh(variant=variant, dt=dt, spin_ms=None, settle_ms=None); m.tracing = True; m.trace.clear()
    if how == 'init': call(m, 0x0201)
    elif how == 'reset': m.int(0x13, ax=0, dx=0)
    else:
        m.int(0x13, ax=0x1800, cx=79 << 8 | 18, dx=0); m.dead = True; m.trace.clear(); call(m, 0x0201); m.dead = False        # media set, so no probe: the data command times out and the BIOS resets the controller
    b = [v for p, v in m.trace if p == 0x3F5]
    return [b[i + 1:i + 3] for i in range(len(b) - 2) if b[i] == 3]
for dt, want in ((4, [0xAF, 2]), (3, [0xAF, 2]), (5, [0xAF, 2]), (2, [0xDF, 2]), (1, [0xDF, 2])):
    got = {how: specify_bytes(None, dt, how) for how in ('init', 'reset', 'timeout')}
    check(f'G6 drive type {dt}: SPECIFY (03h) = {want[0]:02X}h {want[1]:02X}h at init (first use), after AH=00 reset and after a timeout reset', all(g and g[-1] == want for g in got.values()), str({k: [lst(x) for x in v] for k, v in got.items()}))
g = specify_bytes(('-DNO_G_SPEC',), 4, 'init')
RED('G6 -DNO_G_SPEC sends DFh 02h to the 1.44 MB drive (the M6-M9f value)', g and g[-1] == [0xDF, 2], str([lst(x) for x in g]))

# ============ G7: ~12 us (here: >= 40 instructions, 40 LOOP passes = 12 us at 26 MHz) between an FDC data write (M13: or read, G7b) and the next status-register read
def us_gaps(variant):
    m = fresh(variant=variant, spin_ms=None, settle_ms=None); cnt = [0]
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, a, sz, ud: cnt.__setitem__(0, cnt[0] + 1), None, 0xF0000, 0xFFFFF)
    m.icnt = cnt; m.gaps = []; call(m, 0x0201); m.icnt = None
    return m.gaps
gp = us_gaps(None); gn = us_gaps(('-DNO_G_US12',))
check('G7 every FDC data-register write is followed by >= 40 instructions (40 LOOP passes) before the next MSR read', len(gp) > 20 and min(gp) >= 40, f'{len(gp)} writes, min gap {min(gp) if gp else None}')
RED('G7 -DNO_G_US12: the next MSR read comes within a few instructions', len(gn) > 20 and min(gn) < 10, f'min gap {min(gn) if gn else None}')
# M13 (RD2, M12 quality gate chunk 2 S2): the same ~12 us after a data-register READ (result phase) before the next MSR read
def us_rgaps(variant):
    m = fresh(variant=variant, spin_ms=None, settle_ms=None); cnt = [0]
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, a, sz, ud: cnt.__setitem__(0, cnt[0] + 1), None, 0xF0000, 0xFFFFF)
    m.icnt = cnt; m.rgaps = []; call(m, 0x0201); m.icnt = None
    return m.rgaps
rp = us_rgaps(None); rn = us_rgaps(('-DBUG_FD_IN_NODELAY',))
check('G7b every FDC data-register READ (result bytes, sense interrupt) is followed by >= 40 instructions (40 LOOP passes) before the next MSR read', len(rp) > 10 and min(rp) >= 40, f'{len(rp)} reads, min gap {min(rp) if rp else None}')
RED('G7b -DBUG_FD_IN_NODELAY (the M12 fd_in): the next MSR read comes sooner than 40 instructions after a data read (the G7b check fails for it)', len(rn) > 10 and min(rn) < 40, f'min gap {min(rn) if rn else None}')

# ============ G8: IRQ 6 is unmasked in every interrupt wait
def irq6(variant):
    m = fresh(variant=variant, spin_ms=None, settle_ms=None); m.imr = 0xFF
    m.int(0x13, ax=0, dx=0); return m.imr
check('G8 a masked IRQ 6 (8259 mask FFh) is unmasked by the wait loop of an INT 13h call (AH=00)', irq6(None) & 0x40 == 0, f'imr={irq6(None):02X}')
RED('G8 -DNO_G_UNMASK leaves IRQ 6 masked', irq6(('-DNO_G_UNMASK',)) & 0x40, f'imr={irq6(("-DNO_G_UNMASK",)):02X}')

# ============ G9: 1.44 MB format gap 6Ch (the other media keep their table gaps); RED is test_floppy_m6b.py F1/P4 on the -DNO_G_GAP build
tbl = {}
for dt in (1, 2, 3, 4, 5):
    m = fresh(dt=dt, fmt=False); r = m.int(0x13, ax=0x0800, dx=0)
    es_di = (m.uc.reg_read(UC_X86_REG_ES) << 4) + m.uc.reg_read(UC_X86_REG_DI); tbl[dt] = (m.mem(es_di, 11)[7], m.mem(es_di, 1)[0])
check('G9a format gap per drive type (INT 1Eh table byte 7): 360K 50h, 1.2M 54h, 720K 50h, 1.44M 6Ch, 2.88M 54h (M14 A14; 53h before)', {k: v[0] for k, v in tbl.items()} == {1: 0x50, 2: 0x54, 3: 0x50, 4: 0x6C, 5: 0x54}, str({k: hex(v[0]) for k, v in tbl.items()}))
check('G9a2 SPECIFY first byte in the tables: 5.25" types DFh, 3.5" types AFh', {k: v[1] for k, v in tbl.items()} == {1: 0xDF, 2: 0xDF, 3: 0xAF, 4: 0xAF, 5: 0xAF}, str({k: hex(v[1]) for k, v in tbl.items()}))
r = subprocess.run([sys.executable, 'tests/test_floppy_m6b.py', '-DNO_G_GAP'], capture_output=True, text=True, encoding='utf-8', errors='replace')
RED('G9b test_floppy_m6b.py on the -DNO_G_GAP build (54h) fails F1 and P4: the gap check can fail', r.returncode != 0 and 'FAIL F1 ' in r.stdout and 'FAIL P4 ' in r.stdout, f'rc={r.returncode}')
sys.exit(1 if fails else 0)
