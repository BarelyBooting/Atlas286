# SPDX-License-Identifier: MIT
"""M17 deterministic S1 (D122 item 11, D124 order): python tests/test_m17_rtc.py   (desk test: no 86Box, no build, no hardware)
The live half is the S1 rows s1/rtc/<machine>/fixed and s1/rtc/<machine>/invalid in tools/smoke.py, and its RED is
`python tools/smoke.py --only "^s1/(build|rtc)/" --rtc-defeat omit|local|dup --expect-red`.
  1  clock_problems: the [Machine] time_sync rule, on the config the rig generated (exactly one key, in the only [Machine], = disabled) and on the
     config 86Box saved on exit (every key in [Machine] and = disabled).  86Box 6.0 re-saves 86box.cfg on exit, sorted, and keeps the FIRST of two
     time_sync keys (measured 2026-10-23: `disabled` then `local` booted 1990-01-01 and was saved as two `disabled` lines), so a second key is refused
     in the generated file: what it means would depend on parser precedence.
  2  clock_guard: a run directory without the generated copy, or with a defeated one, FAILS the row flagged CLOCK-NOT-FIXED; emu_ran (the path every
     S1 86Box row takes) calls it.
  3  rtc_verdict judges RTCPROBE output against the staged NVR fixture (tools/nvrdate.py), never against typed dates.  Fixtures: probe output measured
     2026-10-23 on 86Box 6.0 [build 9001], ami286, m17 development build (AMIC206.BIN sha256 99637dd7...0c0b27), RTCPROBE.COM sha256 ee04a8d8...ba397d:
       tests/fixtures/m17_rtc/fixed.txt     def-nofd.nvr stamped 1990-01-01 12:00:00 (a second boot with a duplicate `time_sync = local` was byte-identical)
       tests/fixtures/m17_rtc/invalid.txt   nvrdate.invalid(def-nofd.nvr): month 00 day 00 and a bad 2Eh/2Fh checksum
       tests/fixtures/m17_rtc/hosttime.txt  the same as fixed with -HostTime (no time_sync line): the guest read the host clock, 2026-10-23 08:54
  4  the population: s1/rtc/<m>/fixed and s1/rtc/<m>/invalid for every board, separate rows; --rtc-defeat exists and --freeze refuses it.
  5  no ordinary S1 checker reads the host clock: inside every row_* function of tools/smoke.py the only clock call is time.time() (the t0 of the
     freshness test, a host-relative mtime comparison, not a date value), and datetime is never used there.  The scanner is driven both ways.
  6  every tools/ file that writes an 86Box [Machine] section is a known generator (tests/test_t16_86box_hygiene.py GENS) or edits the config
     tools/serial/vm86.py generated (derived from the tree, not typed)."""
import sys, ast, json, types, tempfile, pathlib, importlib.util, datetime
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools')); sys.path.insert(0, str(ROOT / 'tests'))
spec = importlib.util.spec_from_file_location('smoke', ROOT / 'tools' / 'smoke.py'); smoke = importlib.util.module_from_spec(spec); spec.loader.exec_module(smoke)
import nvrdate, harness
tally = {'PASS': 0, 'FAIL': 0}
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:300])
def has(name):
    ok = hasattr(smoke, name)
    if not ok: check(f'0 tools/smoke.py has {name}', False, 'missing')
    return ok

GOOD = '[General]\nconfirm_exit = 0\n\n[Machine]\nmachine = ami286\nmem_size = 640\ncpu_use_dynarec = 0\ntime_sync = disabled\n\n\n\n[Video]\ngfxcard = vga\n'
SAVED_DUP = '[Machine]\ncpu_family = 286\nmachine = ami286\ntime_sync = disabled\ntime_sync = disabled\n\n[Video]\ngfxcard = vga\n'
# ---- 1 clock_problems
if has('clock_problems'):
    cp = smoke.clock_problems
    check('1 the generated config of tools/run-86box.ps1 passes', cp(GOOD, True) == [], cp(GOOD, True))
    check('1 RED time_sync omitted', cp(GOOD.replace('time_sync = disabled\n', ''), True) != [], cp(GOOD.replace('time_sync = disabled\n', ''), True))
    g = GOOD.replace('time_sync = disabled\n', '').replace('confirm_exit = 0\n', 'confirm_exit = 0\ntime_sync = disabled\n')
    check('1 RED time_sync under [General] only (86Box 6.0 ignores it there: measured 2026-10-21)', cp(g, True) != [], cp(g, True))
    check('1 RED time_sync = local', cp(GOOD.replace('= disabled', '= local'), True) != [], cp(GOOD.replace('= disabled', '= local'), True))
    check('1 RED time_sync = utc', cp(GOOD.replace('= disabled', '= utc'), True) != [], '')
    d = GOOD.replace('time_sync = disabled\n', 'time_sync = disabled\ntime_sync = local\n')
    check('1 RED a second time_sync key in the generated config (meaning depends on parser precedence)', cp(d, True) != [], cp(d, True))
    d2 = GOOD.replace('time_sync = disabled\n', 'time_sync = disabled\ntime_sync = disabled\n')
    check('1 RED even two identical keys in the GENERATED config', cp(d2, True) != [], cp(d2, True))
    check('1 the 86Box re-save with two disabled keys passes as the SAVED config', cp(SAVED_DUP, False) == [], cp(SAVED_DUP, False))
    check('1 RED the saved config with a local key', cp(SAVED_DUP.replace('disabled\ntime_sync = disabled', 'disabled\ntime_sync = local'), False) != [], '')
    two = GOOD + '\n[Machine]\ntime_sync = local\n'
    check('1 RED a second [Machine] section (ExtraCfg can append one)', cp(two, True) != [] and cp(two, False) != [], cp(two, True))
    check('1 RED an empty file', cp('', True) != [] and cp('', False) != [], '')
    check('1 key and section names are case-insensitive, values compared lower-case', cp(GOOD.replace('time_sync = disabled', 'Time_Sync = Disabled').replace('[Machine]', '[machine]'), True) == [], '')

# ---- 2 clock_guard and emu_ran
TMP = pathlib.Path(tempfile.mkdtemp(prefix='m17rtc-'))
def rdir(gen, saved, ident_ts='disabled'):
    r = pathlib.Path(tempfile.mkdtemp(prefix='run-', dir=TMP))
    if gen is not None: (r / '86box.generated.cfg').write_text(gen, encoding='ascii')
    if saved is not None: (r / '86box.cfg').write_text(saved, encoding='ascii')
    if ident_ts is not None: (r / 'emu-identity.json').write_text(json.dumps({'machine': 'ami286', 'time_sync': ident_ts}), encoding='ascii')
    return r
if has('clock_guard'):
    row = smoke.Row('s1/boot/ami-hd', 's1'); ok = smoke.clock_guard(row, rdir(GOOD, SAVED_DUP))
    check('2 good generated + saved configs and identity time_sync disabled -> True, row untouched', ok is True and row.status == smoke.NOTRUN and 'CLOCK-NOT-FIXED' not in row.flags, (row.status, row.detail))
    check('2 the clock evidence is kept in the row', isinstance(row.info.get('clock'), dict) and row.info['clock'].get('problems') == [], row.info.get('clock'))
    for name, args in (('no generated copy', (None, SAVED_DUP)), ('no saved config', (GOOD, None)), ('generated without the line', (GOOD.replace('time_sync = disabled\n', ''), SAVED_DUP)),
                       ('saved says local', (GOOD, SAVED_DUP.replace('disabled\ntime_sync = disabled', 'local'))), ('generated duplicate', (GOOD.replace('disabled\n', 'disabled\ntime_sync = local\n'), SAVED_DUP))):
        row = smoke.Row('s1/boot/ami-hd', 's1'); ok = smoke.clock_guard(row, rdir(*args))
        check(f'2 RED {name} -> False, FAIL flagged CLOCK-NOT-FIXED', ok is False and row.status == smoke.FAIL and 'CLOCK-NOT-FIXED' in row.flags, (row.status, row.detail[:120]))
    row = smoke.Row('s1/boot/ami-hd', 's1'); ok = smoke.clock_guard(row, rdir(GOOD, SAVED_DUP, 'not set (host clock)'))
    check('2 RED emu-identity.json says the host clock (-HostTime) -> FAIL CLOCK-NOT-FIXED', ok is False and 'CLOCK-NOT-FIXED' in row.flags, row.detail[:120])
    row = smoke.Row('s1/boot/ami-hd', 's1'); ok = smoke.clock_guard(row, rdir(GOOD, SAVED_DUP, None))
    check('2 RED no emu-identity.json -> FAIL CLOCK-NOT-FIXED (absence is not a pass)', ok is False and 'CLOCK-NOT-FIXED' in row.flags, row.detail[:120])
src = (ROOT / 'tools' / 'smoke.py').read_text(encoding='utf-8')
fn = next((n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef) and n.name == 'emu_ran'), None)
calls = [c.func.id for c in ast.walk(fn) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)] if fn else []
check('2 emu_ran (every S1 86Box row) calls clock_guard after staged_guard', 'clock_guard' in calls and 'staged_guard' in calls and calls.index('staged_guard') < calls.index('clock_guard'), calls)
ps = (ROOT / 'tools' / 'run-86box.ps1').read_text(encoding='utf-8')
check('2 tools/run-86box.ps1 keeps a copy of the config it generated (86box.generated.cfg) before 86Box starts', '86box.generated.cfg' in ps and ps.find('86box.generated.cfg') < ps.find('Start-Process'), '')

# ---- 3 rtc_verdict on measured probe output
FX = ROOT / 'tests' / 'fixtures' / 'm17_rtc'
base = bytes(harness.cmos_default())
fixed, invalid = nvrdate.stamp(base), nvrdate.invalid(base)
TODAY = datetime.date(2026, 10, 23)
if has('rtc_verdict'):
    v = smoke.rtc_verdict
    t = {k: (FX / f'{k}.txt').read_text(encoding='ascii') for k in ('fixed', 'invalid', 'hosttime')}
    p = v(t['fixed'], fixed, 'fixed', TODAY); check('3 fixed fixture + measured fixed output -> no problem', p == [], p)
    p = v(t['hosttime'], fixed, 'fixed', TODAY); check('3 RED measured -HostTime output judged as fixed -> problems', p != [], p)
    check('3 RED ... and one of them says the guest date is the host date', any('host' in x for x in p), p)
    p = v(t['invalid'], invalid, 'invalid', TODAY); check('3 invalid fixture + measured invalid output -> no problem', p == [], p)
    p = v(t['invalid'], fixed, 'fixed', TODAY); check('3 RED measured invalid output judged as fixed -> problems (date 00-00)', p != [], p)
    p = v(t['fixed'], invalid, 'invalid', TODAY); check('3 RED measured fixed output judged as invalid -> problems (the checksum path did not run, date differs)', p != [], p)
    p = v(t['hosttime'], invalid, 'invalid', TODAY); check('3 RED -HostTime output judged as invalid -> problems', p != [], p)
    p = v(t['fixed'].replace('END', ''), fixed, 'fixed', TODAY); check('3 RED probe output without END -> problems', p != [], p)
    p = v('', fixed, 'fixed', TODAY); check('3 RED empty probe output -> problems', p != [], p)
    p = v(t['fixed'].replace('I1A04 CF=0', 'I1A04 CF=1'), fixed, 'fixed', TODAY); check('3 RED INT 1Ah 04h with CF set -> problems', p != [], p)
    p = v(t['fixed'].replace('I1A02 CF=0 CX=1200', 'I1A02 CF=0 CX=1215'), fixed, 'fixed', TODAY); check('3 RED guest time 15 minutes past the fixture (more than one boot of emulated time) -> problems', p != [], p)
    late = t['fixed'].replace('CX=1990 DX=0101', 'CX=1990 DX=0102'); p = v(late, fixed, 'fixed', TODAY); check('3 RED INT 1Ah date one day off the fixture -> problems', p != [], p)
    cm = t['fixed'].replace(' 04 A1 00 0C 19', ' 04 A2 00 0C 19'); p = v(cm, fixed, 'fixed', TODAY); check('3 RED the guest CMOS 2Eh/2Fh sum is bad in a fixed run -> problems', p != [], p)
    alt = nvrdate.stamp(base)
    p = v(t['fixed'], bytes(alt[:7]) + bytes([0x02]) + bytes(alt[8:]), 'fixed', TODAY); check('3 RED a fixture with another day (expectation derived from the staged bytes, never typed) -> problems', p != [], p)
    p = v(t['hosttime'], fixed, 'fixed', datetime.date(2026, 10, 24)); check('3 RED -HostTime output is still refused on another host day (the date check is against the fixture, not only the host)', p != [], p)
if has('rtc_expect'):
    e = smoke.rtc_expect(fixed); check('3 rtc_expect derives 1990-01-01 12:00 and century 19 from the stamped bytes', (e['i1a04_cx'], e['i1a04_dx'], e['hour'], e['minute']) == ('1990', '0101', 0x12, 0x00), e)
    e = smoke.rtc_expect(invalid); check('3 rtc_expect of the invalid fixture keeps its non-date 1990-00-00', (e['i1a04_cx'], e['i1a04_dx']) == ('1990', '0000'), e)

# ---- 4 population and the RED switch
if has('row_ids'):
    ids = smoke.row_ids()
    for m in smoke.BOARD:
        for k in ('fixed', 'invalid'):
            check(f'4 row s1/rtc/{m}/{k} exists', f's1/rtc/{m}/{k}' in ids, '')
    check('4 the fixed and invalid fixtures are separate rows (no row id holds both)', not any('fixed' in i and 'invalid' in i for i in ids), '')
    check('4 the RTC rows run right after s1/candidate, before the ordinary rows', [i for i in ids if i.startswith('s1/')][1 + len(smoke.BOARD):1 + 3 * len(smoke.BOARD)] == [f's1/rtc/{m}/{k}' for m in smoke.BOARD for k in ('fixed', 'invalid')], [i for i in ids if i.startswith('s1/')][:8])
if has('RTC_DEFEAT'):
    check('4 RTC_DEFEAT has omit, local and dup', set(smoke.RTC_DEFEAT) == {'omit', 'local', 'dup'}, smoke.RTC_DEFEAT)
    a = smoke.build_parser().parse_args(['--rtc-defeat', 'omit']); check('4 --rtc-defeat parses', a.rtc_defeat == 'omit', '')
    import io, contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf): rc = smoke.main(['--freeze', '--reason', 'x', '--rtc-defeat', 'omit'])
    check('4 RED --freeze with --rtc-defeat is REFUSED (exit 3) before anything runs', rc == 3 and 'REFUSED' in buf.getvalue(), buf.getvalue()[:160])

# ---- 5 no ordinary S1 checker reads the host clock
def clock_uses(source):
    """every time.* / datetime.* use inside functions named row_* -> [(function, use)]"""
    out = []
    for f in ast.walk(ast.parse(source)):
        if not (isinstance(f, ast.FunctionDef) and f.name.startswith('row_')): continue
        for n in ast.walk(f):
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in ('time', 'datetime'): out.append((f.name, f'{n.value.id}.{n.attr}'))
            elif isinstance(n, ast.Name) and n.id == 'datetime': out.append((f.name, 'datetime'))
    return out
uses = clock_uses(src)
rows_fns = [f.name for f in ast.walk(ast.parse(src)) if isinstance(f, ast.FunctionDef) and f.name.startswith('row_')]
check('5 the scanner found the row checkers (an empty population is a refusal)', len(rows_fns) >= 10, rows_fns)
bad = [u for u in uses if u[1] != 'time.time' and not (u[0] == 'row_rtc' and u[1] in ('datetime.date',))]
check('5 inside row_* the only clock call is time.time() (freshness t0); row_rtc alone reads the host date, to prove the guest is NOT on it', bad == [], bad)
check('5 RED the scanner catches a row checker that compares with datetime.date.today()', clock_uses('def row_x(ctx, row):\n    if d == datetime.date.today(): pass\n') != [], '')
check('5 RED the scanner catches time.localtime() in a row checker', [u for u in clock_uses('def row_y(c, r):\n    t = time.localtime()\n') if u[1] != 'time.time'] != [], '')

# ---- 6 the generator population is derived from the tree
sys.path.insert(0, str(ROOT / 'tests'))
gens = set()
for p in sorted((ROOT / 'tools').rglob('*')):
    if p.suffix not in ('.py', '.ps1', '.sh') or not p.is_file(): continue
    t = p.read_text(encoding='utf-8', errors='replace')
    if '[Machine]' in t: gens.add(p.relative_to(ROOT).as_posix())
known = set(['tools/run-86box.ps1', 'tools/c1/run-86box-c1.ps1', 'tools/serial/vm86.py', 'tools/e1/e1lib.py'])
edits_vm86 = {g for g in gens - known if 'vm86' in (ROOT / g).read_text(encoding='utf-8', errors='replace') and 'time_sync' not in (ROOT / g).read_text(encoding='utf-8', errors='replace')}
other = gens - known - edits_vm86 - {'tools/smoke.py'}
check('6 every [Machine] writer under tools/ is a T1-6 generator or edits the vm86 config (derived)', other == set() and known <= gens, sorted(other))
t16 = (ROOT / 'tests' / 'test_t16_86box_hygiene.py').read_text(encoding='utf-8')
check('6 the four generators are the GENS list of test_t16_86box_hygiene.py', all(g in t16 for g in known), '')
print('RESULT %d PASS %d FAIL' % (tally['PASS'], tally['FAIL']))
sys.exit(1 if tally['FAIL'] else 0)
