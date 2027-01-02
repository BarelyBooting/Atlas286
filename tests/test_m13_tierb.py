# SPDX-License-Identifier: MIT
"""M13 tier B (ruling D67 item 2: the M12 quality-gate Minor items whose RED partner is cheap) under Unicorn (evidence U; nothing here is iron or 86Box).
Usage: python tests/test_m13_tierb.py      (builds pb686 and the RED builds itself; `PASS RED ...` = the old behaviour failed the named check)

checks and the RED switch that restores the M12 behaviour (each must FAIL its check):
  T1 POST drains a byte left in the 8042 output buffer before the self-test (AAh): a stale scan code ahead of the 55h answer no longer halts POST at F2h      BUG_KBC_ST_NODRAIN
     (control T1b: an 8042 that really answers 01h to AAh still gets its warning line, so the drain does not hide a failed self-test. M18 IS-17, D210,
      2026-10-26: a wrong value now warns and POST goes on; superseded T1b (M13-M17): "still halts at F2h". T1 now also wants no warning line.)
  T2 Setup "save" ends through cpu_reset_post: with an 8042 that ignores FEh the triple-fault fallback is reached (M12: HLT for ever after FEh)                BUG_SAVE_HLT
  T3 a READ ID that never completes in the media probe (no index pulses) resets the FDC: the next INT 13h read of a now-present disk succeeds, no AH=00h needed  BUG_FD_PROBE_NORESET
  T4 floppy waits (fd_wait, fd_delay, so fd_spin / fd_settle) end even if IRQ 0 never ticks: INT 13h AH=00h on a dead timer returns an error instead of hanging BUG_FD_NOCAP
  T5 the POST ATA probe's dead-PIT backstop (HD_POST_INNER x HD_POST_OUTER status reads, derived from src/core/int13.asm) lasts at least 31 s at the
     documented 0.98 us per read (int13.asm: "2048 reads are about 2-4 ms"; DOCUMENTED, NOT MEASURED on the PB686)                                             the M12 value 8192 (arithmetic RED)
  T7b tools/build.py itself on tests/fixtures/m13-padfix keeps code bytes FFh at 7FFCh/7FFDh (built in a throw-away copy)               the M12 build.py (run in a 97f90db worktree)
  T8 no OUT 71h ever writes a CMOS index above 3Fh (write trap: POST three ways, Setup Load defaults and an edit, INT 1Ah set, INT 15h 83h), both boards BUG_CMOS_HIIDX
  (T6, cmos_commit skipping the registers Atlas does not own, was tried and moved to tier C: see docs/M13-roadmap-tier-c.md C2.2)
  T7 tools/relcheck.balance_lanes (the PB686 lane balance of tools/build.py): a pad byte is placed only in FREE space (a run of 64+ FFh, or the reserved
     offsets 0/1); a CODE byte FFh at a usual pad address (7FFCh/7FFDh) is never overwritten                                                   legacy=True (the M12 predicate)
"""
import sys, re, pathlib, collections
sys.path.insert(0, 'tests'); sys.path.insert(0, 'tools')
from harness import *
from screen import Screen, CLEAR, LOG
from setupnav import SetupNav

ROOT = pathlib.Path(__file__).resolve().parent.parent
tally = collections.Counter()
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', msg)
    return bool(ok)

def post_machine(B, cls=Machine, cmos=None, ram_kb=640, until='post_setup_hook', **kw):
    img, syms = B
    m = cls(img, syms, cmos if cmos is not None else cmos_default(), ram_kb=ram_kb, **kw)
    m.add_card(0x3D4)
    cs, ip = m.boot(0xF0000 + syms[until], max_insn=40_000_000)
    m.reached = (cs << 4) + ip == 0xF0000 + syms[until]
    m.syms = syms
    return m

# ---- T1 -------------------------------------------------------------------------------------------------------------------------------------------
class ST(Machine):
    """harness 8042 (output buffer always reads full) + a self-test answer (tests/harness.py Machine.selftest: AAh queues it BEHIND whatever already waits)"""
    def __init__(s, *a, selftest=0x55, stale=(), **k):
        super().__init__(*a, **k)
        s.selftest = selftest; s.scan_q = list(stale)
def t1(B, tag):
    # M14 (A5, 2026-10-11): two stale bytes (a key's make 1Ch and break 9Ch), not one. A5 retries AAh once, so a single stale byte no longer halts even
    # WITHOUT the drain, and BUG_KBC_ST_NODRAIN went uncaught; with two, the retry alone reads the second stale byte and halts, so T1 still proves the drain.
    m = post_machine(B, ST, stale=(0x1C, 0x9C))
    # M18 IS-17 (D210): a stale byte read as the answer is now a warning, not a halt, so T1 also wants no self-test warning line
    w = Screen.read(m).has('Keyboard controller self-test', LOG)      # wording D225 (AR-46); before: '8042 self-test'
    a = check(f'T1 [{tag}] two stale scan codes (1Ch, 9Ch) in the 8042 output buffer before the self-test, the self-test answers 55h: POST does not halt at F2h, reaches the Setup hook, no self-test warning',
              m.reached and getattr(m, 'last_post', 0) != 0xF2 and not w, f'reached={m.reached} last POST code {getattr(m, "last_post", 0):02X} warning line={w}')
    m = post_machine(B, ST, selftest=0x01)
    w = Screen.read(m).has('Keyboard controller self-test returned 01, carrying on', LOG)
    b = check(f'T1b [{tag}] control: an 8042 that answers 01h to AAh (self-test failed) gets "Keyboard controller self-test returned 01, carrying on" (the drain does not hide a failed self-test; M18 IS-17, D210)',
              m.reached and w, f'reached={m.reached} last POST code {m.last_post:02X} warning line={w}')
    return a, b

# ---- T2 -------------------------------------------------------------------------------------------------------------------------------------------
class NoFE(Machine):
    """an 8042 that does not pulse the reset line on FEh"""
    def _out(s, uc, port, size, val, ud):
        if port == 0x64 and val & 255 == 0xFE: s.fe = getattr(s, 'fe', 0) + 1; return
        super()._out(uc, port, size, val, ud)
def t2(B, tag):
    img, syms = B
    import test_setup as TS
    keep = TS.Machine
    TS.Machine = NoFE                                              # tests/test_setup.setup_machine builds its machine from this name
    try:
        m = TS.setup_machine(img, syms, cmos_default(), TS.SAVE)
    finally:
        TS.Machine = keep
    fb = []
    a = 0xF0000 + syms['cpu_reset.tf']
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: (fb.append(ad), uc.emu_stop()), None, a, a)      # 2026-10-26: the run ends here, where the CPU would reset
    # (Unicorn does not model the shutdown of a triple fault; the code after it ran on into garbage, which the AR-25 balance-byte tripwire reports)
    try: m.call('setup_main', max_insn=6_000_000)
    except UcError as e: print('ERR', e)
    return check(f'T2 [{tag}] Setup F10 save with an 8042 that ignores FEh: the reset falls back to the triple-fault path (cpu_reset.tf reached), not HLT for ever',
                 getattr(m, 'fe', 0) >= 1 and len(fb) >= 1, f'FEh sent {getattr(m, "fe", 0)} time(s), fallback reached {len(fb)} time(s)')

# ---- T3 -------------------------------------------------------------------------------------------------------------------------------------------
def floppy_ns(defs):
    """the strict RF floppy model of tests/test_floppy_m9f.py (its section above A), built for `defs`, with one extension: a controller whose command never
    finished stays BUSY (main status 10h: command in progress, no RQM) until the next reset through the DOR"""
    ns = {'__name__': 'rfmodel'}
    old = sys.argv[1:]
    sys.argv[1:] = list(defs)
    try:
        src = open('tests/test_floppy_m9f.py', encoding='utf-8').read().split('# ======================= A.')[0]
        exec(compile(src, 'test_floppy_m9f.py[model]', 'exec'), ns)
    finally:
        sys.argv[1:] = old
    RF = ns['RF']
    class RFB(RF):
        def __init__(s, *a, **k):
            s.busy = False
            super().__init__(*a, **k)
        def _in(s, uc, port, size, ud):
            if port == 0x3F4 and s.busy: return 0x10
            return super()._in(uc, port, size, ud)
        def _out(s, uc, port, size, val, ud):
            if port == 0x3F2 and not val & 4: s.busy = False
            super()._out(uc, port, size, val, ud)
        def xfer(s, op, c):
            if s.dead: s.busy = True
            super().xfer(op, c)
    ns['RF'] = RFB
    return ns
def t3(defs, tag):
    ns = floppy_ns(defs)
    m = ns['mkm'](spin_ms=None, settle_ms=None)
    m.preformat(boot=b'T3BOOT'.ljust(512, b'\0'))
    m.dead = True                                                  # no index pulses: READ ID (the media probe) never completes
    r1 = m.int(0x13, ax=0x0201, cx=1, dx=0, bx=0x7C00, es=0, max_insn=40_000_000)['ax'] >> 8
    m.dead = False                                                 # the disk turns now
    r2 = m.int(0x13, ax=0x0201, cx=1, dx=0, bx=0x7C00, es=0, max_insn=40_000_000)['ax'] >> 8
    return check(f'T3 [{tag}] a media-probe READ ID that never completes (AH={r1:02X}) resets the FDC: the next read of the now-turning disk succeeds without an AH=00h (AH={r2:02X}, sector 1 read)',
                 r1 != 0 and r2 == 0 and m.mem(0x7C00, 6) == b'T3BOOT', f'first AH={r1:02X} second AH={r2:02X} busy={m.busy}')

# ---- T4 -------------------------------------------------------------------------------------------------------------------------------------------
def t4(B, tag):
    c = cmos_default(); c[0x10] = 0x40; fix_sums(c)              # drive A: 1.44 MB
    m = post_machine(B, cmos=c)
    t0 = m.mem(0x46C, 4)
    ret = None
    try:
        r = m.int(0x13, ax=0x0000, dx=0, max_insn=60_000_000)
        at = (m.uc.reg_read(UC_X86_REG_CS) << 4) + m.uc.reg_read(UC_X86_REG_EIP)
        ret = (r['ax'] >> 8, r['fl'] & 1) if at == 0xF0000 + m.stub else None
    except UcError as e: print('ERR', e)
    return check(f'T4 [{tag}] IRQ 0 never ticks (40:6C frozen) and the FDC never interrupts: INT 13h AH=00h on drive A: still RETURNS, with an error (CF set, AH not 0) instead of looping for ever',
                 ret is not None and ret[0] != 0 and ret[1] == 1 and m.mem(0x46C, 4) == t0, f'returned (AH, CF)={ret} tick unchanged={m.mem(0x46C, 4) == t0}')

# ---- T5 -------------------------------------------------------------------------------------------------------------------------------------------
def t5():
    s = (ROOT / 'src/core/int13.asm').read_text()
    get = lambda n: int(re.search(r'^%s\s+equ\s+(0x[0-9A-Fa-f]+|\d+)' % n, s, re.M).group(1), 0)
    inner, outer = get('HD_POST_INNER'), get('HD_POST_OUTER')
    us = 2.0e-3 / 2048                                             # the source's own figure: "2048 reads are about 2-4 ms" -> at least 0.98 us per read
    secs = inner * outer * us
    a = check(f'T5 the POST probe\'s dead-PIT backstop HD_POST_INNER x HD_POST_OUTER = {inner} x {outer} = {inner * outer:,} reads lasts {secs:.1f} s >= 31 s at 0.98 us per read (DOCUMENTED figure)',
              secs >= 31.0, f'{secs:.2f} s')
    red = inner * 8192 * us
    b = check(f'RED T5 the M12 value HD_POST_OUTER = 8192 gives {red:.1f} s < 31 s: the check fails for it', red < 31.0, f'{red:.2f} s')
    return a, b

# ---- T7b ------------------------------------------------------------------------------------------------------------------------------------------
def t7b():
    """tools/build.py ITSELF (whatever version this tree holds) on the fixture tests/fixtures/m13-padfix: code bytes FFh at 7FFCh/7FFDh. Built in a throw-away copy of
    tools/ and src/ (the fixture is named pb686 for tools/mkhelp.py, so it must never touch the real build/). Copied into a 97f90db worktree this check FAILS (the
    M12 build.py writes its pads there); here it must PASS."""
    import shutil, subprocess, tempfile, os
    tmp = pathlib.Path(tempfile.mkdtemp(prefix='m13-padfix-'))
    try:
        shutil.copytree(ROOT / 'tools', tmp / 'tools', ignore=shutil.ignore_patterns('benchkit', 'serial', 'e1', 'smoke-fixtures', '__pycache__'))
        shutil.copytree(ROOT / 'src', tmp / 'src')
        (tmp / 'boards' / 'pb686').mkdir(parents=True)
        shutil.copy(ROOT / 'tests' / 'fixtures' / 'm13-padfix' / 'board.json', tmp / 'boards' / 'pb686' / 'board.json')
        shutil.copy(ROOT / 'boards' / 'pb686' / 'profile.inc', tmp / 'boards' / 'pb686' / 'profile.inc')      # 0.94: tools/mkhelp.py reads there which Setup rows the board has
        (tmp / 'tests' / 'fixtures' / 'm13-padfix').mkdir(parents=True)
        shutil.copy(ROOT / 'tests' / 'fixtures' / 'm13-padfix' / 'top.asm', tmp / 'tests' / 'fixtures' / 'm13-padfix' / 'top.asm')
        env = {k: v for k, v in os.environ.items() if k not in ('MKBUILD_BUG', 'MKBUILD_TESTMODE', 'ATLAS_HELP_FILE')}
        env['ATLAS_NASM_DEFS'] = '-DPADFIX'
        r = subprocess.run([sys.executable, str(tmp / 'tools' / 'build.py'), 'boards/pb686'], cwd=tmp, env=env, capture_output=True, text=True)
        out = tmp / 'build' / 'pb686' / 'PADFIX.BIN'
        b = out.read_bytes() if out.exists() else b''
        sums = [sum(b[a:a + 0x8000:2]) % 256 for a in (0, 1, 0x8000, 0x8001)] if b else None
        ok = r.returncode == 0 and len(b) == 65536 and b[0x7FFC:0x7FFE] == b'\xff\xff' and sums == [0, 0, 0, 0]
        return check('T7b tools/build.py itself on the fixture tests/fixtures/m13-padfix (code bytes FFh at 7FFCh/7FFDh): the image keeps both code bytes and every lane quadrant sums to 0 (RED: the M12 build.py, run the same way in a 97f90db worktree, overwrites 7FFDh)',
                     ok, f'rc={r.returncode} bytes 7FFC-7FFD={b[0x7FFC:0x7FFE].hex() if b else None} sums={sums} {(r.stdout + r.stderr).strip().splitlines()[-1:] if r.returncode else ""}')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

# ---- T8 -------------------------------------------------------------------------------------------------------------------------------------------
def t8(B, tag, board='pb686'):
    """write trap on every OUT 71h (harness Machine.cmos_writes records the 7-bit index of each): no write above 3Fh in POST (bad checksum, RTC lost power,
    valid CMOS), Setup Load defaults + save, an edit + save, INT 1Ah AH=03h/05h (set time / date), INT 15h AH=83h (RTC periodic interrupt)"""
    img, syms = B
    import test_setup as TS
    out = {}
    def post(c):
        m = Machine(img, syms, c, ram_kb=640); m.add_card(0x3D4); m.boot(0xF0000 + syms['post_setup_hook'], max_insn=40_000_000); return m
    c = cmos_default(); c[0x2F] ^= 0xFF; out['POST bad checksum'] = post(c).cmos_writes
    c = cmos_default(); c[0x0D] = 0; out['POST RTC lost power'] = post(c).cmos_writes
    c = cmos_default(); m = post(c); out['POST valid CMOS'] = list(m.cmos_writes)
    n = len(m.cmos_writes)
    m.int(0x1A, ax=0x0300, cx=0x1234, dx=0x5600); m.int(0x1A, ax=0x0500, cx=0x2026, dx=0x1010); m.int(0x15, ax=0x8300, bx=0x5400, cx=0, dx=1000); m.int(0x15, ax=0x8301)
    out['INT 1Ah 03h/05h, INT 15h 83h'] = m.cmos_writes[n:]
    nav = SetupNav(board)                                             # the Exit page's place differs by board (86box-neat has a Chipset page before it)
    ld = nav.checked_keys('Restore all defaults', img, syms, cmos_default())
    c = cmos_default(); mm, _ = TS.run(img, syms, c, ld + [TS.ENT, TS.KY] + TS.SAVE); out['Setup Load defaults + save'] = mm.cmos_writes
    c = cmos_default(); mm, _ = TS.run(img, syms, c, nav.keys('Floppy A: drive type') + [TS.RT] + TS.SAVE); out['Setup edit + save'] = mm.cmos_writes
    hi = {k: sorted({r for r, v in w if r > 0x3F}) for k, w in out.items()}
    ok = all(not v for v in hi.values()) and all(out.values())
    return check(f'T8 [{tag}] write trap on every OUT 71h: no CMOS index above 3Fh is ever written (the PB686 RTC has 64 bytes, 40h-7Fh alias 00h-3Fh: MEASURED on iron 2026-10-10); paths: ' + ', '.join(out),
                 ok, '; '.join(f'{k}: {len(w)} writes, above 3Fh {["%02X" % r for r in hi[k]] or "none"}' for k, w in out.items()))

# ---- T7 -------------------------------------------------------------------------------------------------------------------------------------------
def t7():
    import relcheck
    img = bytearray((i * 37 + 11) % 251 for i in range(65536))        # "code": no byte is FFh, no FFh run anywhere ...
    img[0:2] = b'\xff\xff'                                              # ... but the two reserved bytes of board.asm
    img[0x7FFA:0x7FFF] = bytes([0x31, 0x31, 0xFF, 0xFF, 0xB0])         # ... and CODE that holds FFh at 7FFCh and 7FFDh (xor di, di = 31 FF; the M12 crash case)
    img[0x9000:0x9100] = b'\xff' * 0x100                                # free run in the high half
    img[0xFFE0:0xFFF0] = b'\xff' * 16                                   # FFECh/FFEDh: FFh but NOT free (a 16-byte run): must not be used either
    good = bytearray(img); used = relcheck.balance_lanes(good)
    sums = lambda b: [sum(b[a:a + 0x8000:2]) % 256 for a in (0, 1, 0x8000, 0x8001)]
    code_kept = good[0x7FFC:0x7FFE] == b'\xff\xff' and good[0xFFE0:0xFFF0] == b'\xff' * 16
    a = check('T7 lane balance: the four pads go to free space only (offsets 0/1, the 256-byte FFh run), never onto the code bytes FFh at 7FFCh/7FFDh or the 16-byte FFh run at FFECh/FFEDh; every quadrant sums to 0',
              code_kept and sums(good) == [0, 0, 0, 0] and all(p in (0, 1) or 0x9000 <= p < 0x9100 for w, p in used), f'pads {[(hex(w), hex(p)) for w, p in used]} code kept={code_kept} sums={sums(good)}')
    old = bytearray(img); used_old = relcheck.balance_lanes(old, legacy=True)
    b = check('RED T7 the M12 predicate ("the pad byte is FFh") writes its pads over the code bytes at 7FFCh/7FFDh (the T7 check fails for it)',
              old[0x7FFC:0x7FFE] != b'\xff\xff', f'pads {[(hex(w), hex(p)) for w, p in used_old]} bytes now {old[0x7FFC:0x7FFE].hex()}')
    return a, b

if __name__ == '__main__':
    B = build((), board='pb686')
    t1(B, 'pb686'); t2(B, 'pb686'); t3((), 'pb686'); t4(B, 'pb686'); t5(); t7(); t7b(); t8(B, 'pb686'); t8(build((), board='86box-neat'), '86box-neat', '86box-neat')
    good_fails = tally['FAIL']
    missed = []
    for d, fn in (('-DBUG_KBC_ST_NODRAIN', lambda B, t: t1(B, t)[0]), ('-DBUG_SAVE_HLT', t2), ('-DBUG_FD_PROBE_NORESET', None), ('-DBUG_FD_NOCAP', t4), ('-DBUG_CMOS_HIIDX', t8)):
        ok = t3((d,), 'RED ' + d[2:]) if fn is None else fn(build((d,), board='pb686'), 'RED ' + d[2:])
        print('PASS RED' if not ok else 'FAIL RED', d, 'caught' if not ok else 'NOT CAUGHT')
        if ok: missed.append(d)
    print(f"RESULT good build {good_fails} FAIL; {tally['PASS']} PASS and {tally['FAIL']} FAIL check lines (good + RED builds), plus one PASS RED line per caught switch; REDs missed: {missed or 'none'}")
    sys.exit(1 if good_fails or missed else 0)
