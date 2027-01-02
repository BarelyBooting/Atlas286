# SPDX-License-Identifier: MIT
"""B4 under Unicorn: the warm-boot policy. A warm boot (Ctrl-Alt-Del: 40:72 = 1234h and the 8042 system flag) skips the destructive RAM test (B1) and the zero fill (F1) and keeps everything a
warm start must keep; a reset WITHOUT the 1234h flag is a cold boot and rewrites memory; the shutdown-byte resumes (CMOS 0Fh = 04h/05h/06h/09h/0Ah) never run POST and never write RAM they do not own.
Usage: python tests/test_b4.py (builds the image itself, once per RED switch)   B1_BOARD=86box-neat for the NEAT image.
Evidence label U (a model of the CPU, RAM, the 8042 flag, CMOS): NOT 86Box, NOT iron. Every guard has a RED build ('PASS RED ...' = the build broke the named check)."""
import sys, os, re, pathlib, random, hashlib; sys.path.insert(0, 'tests')
from memmodel import *
ROOT = pathlib.Path(__file__).resolve().parent.parent
tally = {'PASS': 0, 'FAIL': 0}
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', msg)
def wr(m, a, v, n=2): m.uc.mem_write(a, int(v).to_bytes(n, 'little'))
def R(m, r): return m.uc.reg_read(r)
EXT0 = 0x100000
RAMKB = 2048                                              # 1 MB extended
KEEP = [(0x1000, PRIV_KB * 1024), (EXT0 + 16, EXT0 + 0x100000)]  # what a warm start must keep: base memory above the POST-owned first 4 KB, up to the private block, and all extended memory
def digest(m, regions=KEEP): return [hashlib.md5(m.mem(a, b - a)).hexdigest() for a, b in regions]

def cold(defs=(), stuck=()):
    """a cold POST to INT 19h, then fill every kept region with pseudo-random bytes and mark word 0 of every KB of base memory (the base sizing probe touches those words)."""
    img, syms = build(tuple(defs), board=board)
    m = B1M(img, syms, cmos_b1(), ram_kb=RAMKB)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    m.add_card(0x3D4)
    m.snap = None
    a = 0xF0000 + syms['post_scratch_clear']
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: setattr(m, 'snap', bytes(uc.mem_read(PRIV_PHYS, 0x400))), None, a, a)
    m.syms, m.fin = syms, 0xF0000 + syms['int19']
    m.com = bytearray()
    ma = 0xF0000 + syms['post_mirror']
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: m.com.append(uc.reg_read(UC_X86_REG_AX) & 255), None, ma, ma)
    cs, ip = m.boot(m.fin, max_insn=60_000_000, max_resets=40)
    m.cold_ok = (cs << 4) + ip == m.fin
    rnd = random.Random(0xB4)
    for a, b in KEEP:
        m.uc.mem_write(a, bytes(rnd.getrandbits(8) for _ in range(b - a)))
    for kb in range(4, PRIV_KB): wr(m, kb * 1024, (0xA000 + kb) & 0xFFFF)
    wr(m, 0xFFFC, 0x5AA5); wr(m, 0xFFFE, 0xC33C)
    m.before = digest(m)
    m.before_fffc = m.mem(0xFFFC, 4)
    return m

def again(m, flag=True, warm_word=0x1234, cmos0f=0, entry=None):
    """a second boot of the SAME machine (RAM kept). flag = the 8042 system flag (status bit 2), warm_word = 40:72."""
    m.p80.clear(); m.ev.clear(); m.com.clear(); m.snap = None
    m.uc.mem_write(0xB8000, bytes(4000))
    m.kbc_status = (m.kbc_status & ~4) | (4 if flag else 0)
    wr(m, 0x472, warm_word)
    m.cmos[0x0F] = cmos0f
    r0 = m.resets
    cs, ip = m.boot(m.fin, max_insn=60_000_000, max_resets=40)
    m.at = (cs << 4) + ip
    m.reached = m.at == m.fin
    m.dresets = m.resets - r0
    m.scr = screen(m)
    return m

# ---------------------------------------------------------------------------------------------- the spec list (written first)
# (the first 16 bytes of extended memory are left out of the kept regions: the MODEL copies low memory into them whenever A20 is closed and POST reads the HMA word in its A20 test; real RAM does not)
# W1 warm (flag held + 40:72 = 1234h): base above 4 KB and ALL extended memory byte-identical, the RAM test and the fill skipped (verdict 3, no "Memory test" / "initialised" line), one CPU entry only (no probe, no session)
# W2 flag held but 40:72 <> 1234h: that is a COLD boot (full POST: probe, fill, test) - memory is rewritten; W3 power-on with a stale 1234h (flag clear): cold
# W4 the real Ctrl-Alt-Del path (INT 09h chord -> reset entry) is warm in the same sense
# W5 the shutdown-byte resumes 04h 05h 06h 09h 0Ah: no POST, RAM identical, nothing written at 0000:FFFC-FFFF (the CPU-reset stack), CMOS 0Fh consumed, landing place right
# W6 what a warm POST DOES redo: IVT, BDA (40:13 = 639), private block (header, verdict 3), checkpoints 01..0C, keyboard / video / disks as at a cold boot; the first 4 KB of RAM is POST's
m = cold()
check('W0 the cold boot that sets the scene reaches INT 19h with the Quick test done (MT_STAT = 1)', m.cold_ok and m.snap is not None and m.snap[P['MT_STAT']] == 1, f'ok={m.cold_ok}')
c0 = digest(m)
check('W0b the sentinel fill is in place (kept regions differ from the post-test zeros)', all(x != hashlib.md5(bytes(b - a)).hexdigest() for x, (a, b) in zip(c0, KEEP)), '')

again(m)
d1 = digest(m)
check('W1a warm boot (8042 flag + 40:72 = 1234h): POST completes, ONE CPU entry (no extended-memory probe, no test session)', m.reached and m.dresets == 1, f'reached={m.reached} cpu entries={m.dresets}')
check('W1b base memory 0000:1000 up to the private block AND all 1 MB of extended memory are byte-identical after the warm POST', d1 == m.before, f'changed regions: {[hex(a) for (a, b), x, y in zip(KEEP, d1, m.before) if x != y]}')
check('W1c the RAM test and the fill were skipped: verdict 3 (skipped), no "Memory test" line, no "Extended memory initialised" line, no POSTERR', m.snap is not None and m.snap[P['MT_STAT']] == 3 and m.scr.lacks('Memory test (') and m.scr.lacks('initialised') and 'POSTERR' not in bytes(m.com).decode('latin1'), f'MT_STAT={m.snap[P["MT_STAT"]] if m.snap else None}')
check('W1d the base-memory sizing probe put word 0 of every KB back (the per-KB sentinels survive)', all(rd(m, kb * 1024) == (0xA000 + kb) & 0xFFFF for kb in range(4, PRIV_KB)), '')   # 2026-10-21 (D120): `or d1 == m.before` removed (it made W1d follow from W1b)
check('W6a what a warm POST redoes: checkpoints 01..0C, IVT (INT 19h vector), BDA (40:13 = %d), private block header ATLP + verdict field' % PRIV_KB, m.p80 == list(range(1, 0x0D)) and rd(m, 0x19 * 4) == m.syms['int19'] and rd(m, 0x413) == PRIV_KB and m.snap[:4] == b'ATLP' and m.snap[P['MT_STAT']] == 3, f'p80={[hex(x) for x in m.p80]}')
# W6b, 2026-10-21 (D120): the check was `m.mem(0x500, 0x100) != bytes(0x100) or True`, which cannot fail, under the text "the first 4 KB of RAM (IVT, BDA, POST
# scratch, stack) is POST's: it is rewritten" (superseded). Measured on this model the same day: a warm POST rewrites every byte of the BDA 40:00-40:FF, but keeps
# 246 of 256 bytes of 0000:0500-05FF and 2332 of 2560 of 0600-0FFF. So W6b now checks the BDA only (a sentinel there must not survive), with a control that the
# predicate is false before the POST; the rest of the first 4 KB is reported (INFO), not asserted: it is outside the kept regions, so losing it is no loss.
mw = cold()
SENT6 = bytes(((0xC5 ^ i) | 1) & 255 for i in range(0x400, 0x1000))       # never zero, so a cleared byte counts as rewritten
mw.uc.mem_write(0x400, SENT6)
def w6_kept(mm, lo, hi): return sum(a == b for a, b in zip(mm.mem(lo, hi - lo), SENT6[lo - 0x400:hi - 0x400]))
check('W6b0 control: before the warm POST the BDA sentinel is in place (so the W6b predicate can fail)', w6_kept(mw, 0x400, 0x500) == 0x100, f'kept {w6_kept(mw, 0x400, 0x500)} of 256')
again(mw)
k5, k6 = w6_kept(mw, 0x500, 0x600), w6_kept(mw, 0x600, 0x1000)
check('W6b a warm POST rebuilds the BDA: no byte of a sentinel planted over 40:00-40:FF survives', mw.reached and w6_kept(mw, 0x400, 0x500) == 0, f'reached={mw.reached} kept {w6_kept(mw, 0x400, 0x500)} of 256')
print(f'INFO  W6b the rest of the first 4 KB (POST\'s, outside the kept regions; not asserted): 0000:0500-05FF kept {k5} of 256 sentinel bytes, 0600-0FFF kept {k6} of 2560')

mc = cold()
again(mc, flag=True, warm_word=0)
d2 = digest(mc)
check('W2 8042 flag held but 40:72 <> 1234h: a COLD boot: probe, fill and Quick test run (3 CPU entries), kept regions are rewritten to zero, verdict 1', mc.reached and mc.dresets == 3 and mc.snap[P['MT_STAT']] == 1 and not any(any(mc.mem(a, min(4096, PRIV_KB * 1024 - a))) for a in range(0x1000, PRIV_KB * 1024, 4096)) and d2 != mc.before, f'entries={mc.dresets} stat={mc.snap[P["MT_STAT"]] if mc.snap else None}')
mp = cold()
again(mp, flag=False, warm_word=0x1234)
check('W3 power-on (8042 flag clear) with a stale 1234h left in RAM: a COLD boot (the flag decides, not RAM): test runs, memory rewritten', mp.reached and mp.snap[P['MT_STAT']] == 1 and digest(mp) != mp.before, f'stat={mp.snap[P["MT_STAT"]] if mp.snap else None}')

# W4: the real chord. INT 09h with Ctrl, Alt, Del make codes reaches the reset entry with 40:72 = 1234h; then POST runs from there.
def chord_then_post(m):
    E = 0xF0000 + m.syms['entry']
    CT, AL, DEL = 0x1D, 0x38, 0x53
    wr(m, 0x472, 0); wr(m, 0x417, 0, 1); wr(m, 0x418, 0, 1)
    for sc in (CT, AL, DEL):
        m.scan_q.append(sc)
        for r_, v in ((UC_X86_REG_AX, 0), (UC_X86_REG_DS, 0x40), (UC_X86_REG_SS, 0x30), (UC_X86_REG_SP, 0x100 - 6)): m.uc.reg_write(r_, v)
        m.uc.mem_write(0x300 + 0x100 - 6, (m.stub).to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little') + (2).to_bytes(2, 'little'))
        seg, off = rd(m, 0x26), rd(m, 0x24)
        m.uc.reg_write(UC_X86_REG_CS, seg); pc = (seg << 4) + off
        for _ in range(3000):
            try: m.uc.emu_start(pc, 0, 0, 1)
            except UcError: break
            pc = (R(m, UC_X86_REG_CS) << 4) + R(m, UC_X86_REG_EIP)
            if pc == E: return True
            if pc == 0xF0000 + m.stub: break
    return False
mk = cold()
mk.p80.clear(); mk.com.clear(); mk.snap = None
mk.uc.mem_write(0xB8000, bytes(4000))
hit = chord_then_post(mk)
w = rd(mk, 0x472)
mk.kbc_status |= 4
ok4 = False
if hit:
    try: mk.uc.emu_start(0xF0000 + mk.syms['entry'], mk.fin, 0, 60_000_000)
    except UcError as e: print('ERR', e)
    ok4 = (R(mk, UC_X86_REG_CS) << 4) + R(mk, UC_X86_REG_EIP) == mk.fin
check('W4a Ctrl-Alt-Del through INT 09h reaches the reset entry with 40:72 = 1234h', hit and w == 0x1234, f'hit={hit} 40:72={w:04X}')
check('W4b ... and the POST that follows is the warm one: INT 19h reached, memory byte-identical, verdict 3, no test line', ok4 and digest(mk) == mk.before and mk.snap is not None and mk.snap[P['MT_STAT']] == 3 and screen(mk).lacks('Memory test ('), f'ok={ok4}')

# W5: shutdown-byte resumes. CPU reset state: SS:SP = 0000:0000 (the harness reset() does that). RAM must come out identical, 0000:FFFC-FFFF included.
TRAP = 0x0F80                                    # in the first 4 KB (POST's own, not part of the kept regions)
def resume(m, code, flag=True):
    m.uc.mem_write(TRAP, b'\xEB\xFE')
    wr(m, 0x467, TRAP & 0xF); wr(m, 0x469, TRAP >> 4)
    fr = 0x0F00                                   # a 09h frame: DS ES POPA(8 words) IP CS FLAGS at 0000:0F00 on SS = 0
    m.uc.mem_write(fr, b''.join(w.to_bytes(2, 'little') for w in (0x1111, 0x2222, 1, 2, 3, 4, 5, 6, 7, 8, m.stub, 0xF000, 2)))
    wr(m, 0x467, fr) if code == 9 else wr(m, 0x467, TRAP)
    if code == 9: wr(m, 0x469, 0)
    else: wr(m, 0x469, 0)
    m.kbc_status = (m.kbc_status & ~4) | (4 if flag else 0)
    m.cmos[0x0F] = code
    m.p80.clear(); m.snap = None
    r0 = m.resets
    until = {4: m.fin, 9: 0xF0000 + m.stub}.get(code, TRAP)
    cs, ip = m.boot(until, max_insn=2_000_000, max_resets=40)
    return (cs << 4) + ip == until, m.resets - r0, until
for code in (0x04, 0x05, 0x06, 0x09, 0x0A):
    mr = cold()
    wr(mr, 0x472, 0)
    ok, ents, until = resume(mr, code)
    check(f'W5 shutdown byte {code:02X}h: lands where it should ({"INT 19h" if code == 4 else "the IRET target" if code == 9 else "the 40:67 target"}), ONE CPU entry (POST not run), CMOS 0Fh consumed, no checkpoint written, RAM byte-identical',
          ok and ents == 1 and mr.cmos[0x0F] == 0 and not mr.p80 and digest(mr) == mr.before, f'landed={ok} entries={ents} 0F={mr.cmos[0x0F]:02X} p80={mr.p80}')
    if code in (0x05, 0x06, 0x0A):
        check(f'W5{code:02X} ... and nothing was written at 0000:FFFC-FFFF (the stack of a CPU that has just been reset is 0000:0000)', mr.mem(0xFFFC, 4) == mr.before_fffc, f'{mr.mem(0xFFFC, 4).hex()} was {mr.before_fffc.hex()}')
        if code == 0x0A:
            # the same with the 8042 flag NOT held (a board that drops it, M9c2): stale-code guard path, no magic -> normal POST, not a resume; we only require the held case here
            pass

# ---------------------------------------------------------------------------------------------- RED builds
mr = cold(('-DBUG_B1_WARM_TEST',)); again(mr)
check('RED BUG_B1_WARM_TEST: the RAM test also runs on a warm boot - kept memory is destroyed and the verdict is not "skipped" (W1b, W1c must FAIL)', digest(mr) != mr.before and (mr.snap is None or mr.snap[P['MT_STAT']] != 3), f'stat={mr.snap[P["MT_STAT"]] if mr.snap else None}')
mr = cold(('-DBUG_B4_WARM_FILL',)); again(mr)
check('RED BUG_B4_WARM_FILL: the F1 zero fill also runs on a warm boot - base memory is destroyed (W1b must FAIL)', digest(mr) != mr.before, '')
mr = cold(('-DBUG_IS04_WARMSNAP',)); again(mr)
check('RED BUG_IS04_WARMSNAP: the M18 IS-04 IVT snapshot (0:1000-13FF) and its phase-end zeroing also run on a warm POST - kept base memory is destroyed (W1b must FAIL; D230 item 1)', digest(mr) != mr.before, '')
mr = cold(('-DBUG_B4_SHUTSTACK',)); wr(mr, 0x472, 0)
ok, ents, until = resume(mr, 0x0A)
check('RED BUG_B4_SHUTSTACK: the old shut_dispatch (PV pushes on the reset stack) writes 4 bytes at 0000:FFFC (W50A must FAIL)', ok and mr.mem(0xFFFC, 4) != mr.before_fffc, f'{mr.mem(0xFFFC, 4).hex()} was {mr.before_fffc.hex()}')

print('INFO  could-not-run in U: a warm boot on iron (the 8042 flag and 40:72 as the real PB686 leaves them: M9c2 recorded the flag as held by 86Box only), the video / disk / keyboard side effects of a warm POST on real hardware, DOS programs that survive a warm reboot.')
print(f"RESULT {tally['PASS']} PASS {tally['FAIL']} FAIL")
sys.exit(1 if tally['FAIL'] else 0)
