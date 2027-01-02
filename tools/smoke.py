#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""Atlas 286 smoke suite v1 (milestone A3): ONE command that runs S0 and S1 and writes a dated report.

    python tools/smoke.py                       full run: S0 (every Unicorn suite + tools/lint_bda.py) then S1 (the 86Box matrix); about 98 minutes on 2026-10-08 (docs/A3.md)
    python tools/smoke.py --s0                  S0 only (not re-measured since the 2026-10-08 freeze, about 2.5 minutes then; test_m12_storage2 alone took 1,565 s on 2026-10-10).
                                                A partial run can never be GREEN: unselected rows are listed as not-run.
    python tools/smoke.py --only REGEX          rows whose id matches (ids: s0/test_f1, s1/boot/ami-hd, s1/format/pb286/A144 ...); --skip REGEX
    python tools/smoke.py --list                print the row ids (population) and exit
    python tools/smoke.py --freeze --reason "why" [full clean run, every row passing, clean tree] writes tools/smoke-baseline.json (the re-freeze procedure: docs/A3.md)
    python tools/smoke.py --red NO_F1_KEYPAD    the RED demonstration: build with that -D switch (S1) and hand it to every Unicorn suite (S0); the verdict must be RED
    python tools/smoke.py --red X --expect-red  exit 0 only if the run turned RED with at least one FAIL row (the harness is not blind); exit 1 if it stayed green
    python tools/smoke.py --tests-dir DIR       use another directory of test_*.py (the empty-population refusal demonstration uses tools/smoke-fixtures/)
    python tools/smoke.py --s1 [--red M15_NO_X] --image-dir DIR_PB686 --image-dir DIR_NEAT --manifest SHA256_LIST
                                                M15 SMOKEFIX frozen-image mode: S1 boots a PRE-BUILT image set (verified against the list first; banner read from the image) without rebuilding
    python tools/smoke.py --selftest            harness self-test with fixture suites (no emulator): green, red, zero-test refusal, could-not-run, count change; exit 0 if all behave
    python tools/smoke.py --only "^s1/(build|rtc)/" --rtc-defeat omit|local|dup --expect-red
                                                M17 deterministic S1 (D122 item 11): the clock RED. Every S1 86Box row FAILS flagged CLOCK-NOT-FIXED unless the generated config,
                                                86Box's saved config and emu-identity.json all say time_sync disabled (clock_guard); s1/rtc/<m>/fixed|invalid read the guest clock

Row status is one of PASS, FAIL, COULD-NOT-RUN (the instrument or a prerequisite was missing: never counted as a pass) and REFUSED (an empty population: a suite that
found zero tests, no suites at all; or an input that failed verification: a frozen image set, a --manifest). Counts are DERIVED from the live suites (PASS / FAIL /
COULD-NOT-RUN lines of each test file, the same as `python tests/test_x.py | grep -c ^PASS`); none is typed here. A suite that prints a line starting COULD-NOT-RUN is a
COULD-NOT-RUN row unless it also prints a FAIL line and exits non-zero (then FAIL). Counts are compared with tools/smoke-baseline.json and any difference is a FAIL flagged
COUNT-CHANGED (the baseline is edited only by --freeze, with a reason). info.reds_caught (lines starting PASS RED, RED-CAUGHT or CAUGHT) is reported, never judged.
Exit code: 0 GREEN (full run, every row PASS, baseline equal), 1 RED (a FAIL row, or a count or population changed), 2 INCOMPLETE (a COULD-NOT-RUN row, or a partial
selection, and no FAIL), 3 REFUSED (empty population, or an input that failed verification; also a --freeze that is refused).
Evidence labels: S0 = Unicorn (a Python model of the CPU), S1 = 86Box (an emulator). Nothing here touches hardware, COM ports or the CF card; nothing here is an iron claim."""
import argparse, datetime, hashlib, json, os, pathlib, re, shutil, subprocess, sys, tempfile, time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
PASS, FAIL, CNR, REFUSED, NOTRUN = 'PASS', 'FAIL', 'COULD-NOT-RUN', 'REFUSED', 'NOT-SELECTED'
BASELINE = ROOT / 'tools' / 'smoke-baseline.json'
import toolpaths
import relcheck      # D248: the one stamp-width helper
EMU = pathlib.Path(toolpaths.emu86())      # M14 T8: ATLAS_86BOX overrides the default
KEYFEED_COM = pathlib.Path(os.environ.get('KEYFEED_COM', str(ROOT / 'tools' / 'keyfeed' / 'KEYFEED.COM')))
MEM = {'ami286': 4096, 'pb286': 2048}
SFX = {'ami286': 'ami', 'pb286': 'pb'}
BOARD = {'ami286': 'boards/86box-neat', 'pb286': 'boards/pb686'}


# ---------------------------------------------------------------------------------------------------- small helpers
def git(*a):
    r = subprocess.run(['git', *a], cwd=ROOT, capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ''
def sha256(p):
    return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()
def find_bash():
    for c in (os.environ.get('SMOKE_BASH'), r'C:\Program Files\Git\usr\bin\bash.exe', r'C:\Program Files\Git\bin\bash.exe'):
        if c and pathlib.Path(c).exists():
            return c
    return shutil.which('bash')          # may be WSL's bash on a stock Windows PATH; the two Git locations above are tried first on purpose
def rel(p):
    try: return str(pathlib.Path(p).resolve().relative_to(ROOT)).replace('\\', '/')
    except ValueError: return str(p)


class Row:
    def __init__(self, rid, layer, derive=''):
        self.id, self.layer, self.derive = rid, layer, derive
        self.status, self.detail = NOTRUN, ''
        self.metrics, self.info, self.artifacts, self.flags = {}, {}, [], []
        self.seconds = 0.0
    def set(self, status, detail='', **metrics):
        self.status, self.detail = status, detail
        self.metrics.update(metrics)
        return self
    def j(self):
        return {'id': self.id, 'layer': self.layer, 'status': self.status, 'detail': self.detail, 'metrics': self.metrics, 'info': self.info,
                'flags': self.flags, 'derive': self.derive, 'seconds': round(self.seconds, 1), 'artifacts': self.artifacts}


class Ctx:
    def __init__(self, a):
        self.a = a
        self.defs = [d if d.startswith('-D') else '-D' + d for d in (a.red.split(',') if a.red else [])]
        self.bash = find_bash()
        self.run_dir = None
        self.rows = []
        self.t0 = time.time()
        self.built = {}                 # board -> {'sha256', 'banner', ...}

    def log_path(self, name):
        p = self.run_dir / 'logs'; p.mkdir(parents=True, exist_ok=True)
        return p / (name.replace('/', '__') + '.log')

    def save(self, row, *paths):
        d = self.run_dir / 'artifacts' / row.id.replace('/', '__')
        for p in paths:
            p = pathlib.Path(p)
            if p.exists():
                d.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, d / p.name)
                row.artifacts.append(f"artifacts/{row.id.replace('/', '__')}/{p.name}")


# ---------------------------------------------------------------------------------------------------- S0: Unicorn suites + lint
def s0_rows(ctx):
    tdir = pathlib.Path(ctx.a.tests_dir) if ctx.a.tests_dir else ROOT / 'tests'
    if not tdir.is_absolute(): tdir = ROOT / tdir
    suites = sorted(tdir.glob('test_*.py')) if tdir.is_dir() else []
    return tdir, suites

SUITE_TIMEOUT_S = 3600     # M13: was 1500. test_m12_storage2 (it waits out real timeout bounds under the model) took 1,565 s on the M12 tree and 1,671 s on the M13 tree,
                           # standalone, on 2026-10-10 on this PC with other load present: 1500 s turned a passing suite into a timeout FAIL (instrument, not BIOS)


def run_suite(ctx, row, path):
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    env.pop('ATLAS_NASM_DEFS', None)
    t = time.time()
    try:
        r = subprocess.run([sys.executable, str(path), *ctx.defs], cwd=ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace', env=env, timeout=SUITE_TIMEOUT_S)
        out, rc = r.stdout + r.stderr, r.returncode
    except subprocess.TimeoutExpired as e:
        out, rc = (e.stdout or b'').decode('utf-8', 'replace') if isinstance(e.stdout, bytes) else (e.stdout or ''), -999
    row.seconds = time.time() - t
    ctx.log_path(row.id).write_text(out, encoding='utf-8')
    npass = len(re.findall(r'(?m)^PASS', out)); nfail = len(re.findall(r'(?m)^FAIL', out))
    cnr_lines = re.findall(r'(?m)^COULD-NOT-RUN.*$', out)       # UXP2 FRZ-6: the suite's own could-not-run lines (same anchoring as PASS / FAIL; an indented or "INFO could-not-run" note is not one)
    ncnr = len(cnr_lines)
    row.metrics.update(passed=npass, failed=nfail, rc=rc, cnr=ncnr)
    row.info['reds_caught'] = len(re.findall(r'(?m)^(?:PASS RED|RED-CAUGHT|CAUGHT)\b', out))    # UX-X-04: informational only (info, not metrics: no verdict and no baseline reads it)
    row.derive = f"python {rel(path)} {' '.join(ctx.defs)} | grep -c ^PASS   (and ^FAIL, ^COULD-NOT-RUN, and the exit code)"
    last = ' '.join(out.strip().splitlines()[-1:])
    if rc == -999:
        return row.set(FAIL, 'timeout after %d s' % SUITE_TIMEOUT_S)
    if npass == 0 and re.search(r'ModuleNotFoundError|No module named|nasm.*(not found|cannot find)|FileNotFoundError', out):
        return row.set(CNR, 'the suite could not start: ' + last[:160])
    if nfail and rc != 0:     # a FAIL line and a failing exit: FAIL, whatever else the suite could not run
        return row.set(FAIL, f'the suite exited {rc} ({nfail} FAIL lines' + (f', {ncnr} COULD-NOT-RUN line(s)' if ncnr else '') + ')')
    if ncnr:                  # the suite says it did not measure everything: never a pass (deliberate FAIL lines at exit 0 are still compared with the baseline: compare_baseline)
        if rc != 0:
            return row.set(CNR, f'the suite exited {rc} with 0 FAIL lines and {ncnr} COULD-NOT-RUN line(s); the first: ' + cnr_lines[0][:140])
        return row.set(CNR, f'{ncnr} COULD-NOT-RUN line(s) in the suite, so it did not measure everything: ' + cnr_lines[0][:140])
    if npass == 0:
        if rc != 0:       # a suite that dies before its first PASS (a broken build under test) FAILS; REFUSED is for a suite that ran fine and found nothing
            return row.set(FAIL, f'the suite exited {rc} before printing any PASS line: ' + last[:140])
        return row.set(REFUSED, 'zero PASS lines found (rc=0): an empty population is a refusal, never a pass')
    if rc != 0:
        return row.set(FAIL, f'the suite exited {rc} ({nfail} FAIL lines)')
    return row.set(PASS, f'{npass} PASS, {nfail} FAIL lines, rc 0')

def run_lint(ctx, row):
    t = time.time()
    r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'lint_bda.py')], cwd=ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace')
    row.seconds = time.time() - t
    out = r.stdout + r.stderr
    ctx.log_path(row.id).write_text(out, encoding='utf-8')
    row.derive = 'python tools/lint_bda.py'
    m = re.search(r'(\d+) violation\(s\) in (\d+) path\(s\)', out)
    if not m:
        return row.set(CNR if r.returncode else FAIL, 'no "N violation(s) in M path(s)" line: ' + out.strip()[-120:])
    v, n = int(m.group(1)), int(m.group(2))
    row.metrics.update(violations=v, paths=n)
    if n == 0:
        return row.set(REFUSED, 'lint scanned zero paths')
    return row.set(PASS if v == 0 and r.returncode == 0 else FAIL, f'{v} violation(s) in {n} path(s), rc {r.returncode}')


# ---------------------------------------------------------------------------------------------------- S1 plumbing
def emu_ok(ctx, row, need=()):
    """prerequisites of an 86Box row; returns False (row set to COULD-NOT-RUN) when one is missing."""
    missing = []
    if not ctx.bash: missing.append('Git bash')
    if not EMU.exists(): missing.append(str(EMU))
    for n in need:
        if not (ROOT / n).exists() and not pathlib.Path(n).exists(): missing.append(n)
    if missing:
        row.set(CNR, 'prerequisite missing: ' + ', '.join(missing))
        return False
    # tools/run-86box.ps1 wipes its run directory BEFORE it takes the emulator mutex, so a second session's 86Box would be clobbered (and would clobber us): wait for it to finish
    waited = 0
    while b'86Box.exe' in subprocess.run(['tasklist', '/FI', 'IMAGENAME eq 86Box.exe'], capture_output=True).stdout and waited < 1500:
        time.sleep(10); waited += 10
    if waited >= 1500:
        row.set(CNR, 'another 86Box instance is still running after 25 minutes')
        return False
    return True

def bash(ctx, row, args, timeout, env_extra=None, tag=''):
    env = dict(os.environ, PYTHONIOENCODING='utf-8', **(env_extra or {}))
    for k in ('ATLAS_ROOT', 'ATLAS_ROM_FILES', 'ATLAS_ROM_SHA256'): env.pop(k, None)    # M15 SMOKEFIX: never another tree's rig, never an inherited selection
    if len(args) > 1 and args[1] in BOARD:      # every S1 script takes the machine as its first argument: hand the rig EXACTLY the selected image(s) and their sha256
        env.update(stage_env(ctx, args[1]))
    t = time.time()
    try:
        r = subprocess.run([ctx.bash, *args], cwd=ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace', env=env, timeout=timeout)
        out, rc = r.stdout + r.stderr, r.returncode
    except subprocess.TimeoutExpired:
        out, rc = 'TIMEOUT', -999
    row.seconds += time.time() - t
    with open(ctx.log_path(row.id + tag), 'a', encoding='utf-8') as f:
        f.write(f'$ bash {" ".join(args)}\n{out}\n')
    return rc, out

def stale(*paths):
    for p in paths:
        try: pathlib.Path(p).unlink()
        except FileNotFoundError: pass

def fresh(p, t0):
    p = pathlib.Path(p)
    return p.exists() and p.stat().st_mtime >= t0 - 2

def emu_ran(ctx, row, t0, m, clock_soft=False):
    """86Box left its run record (the script ran and the emulator did not exit by itself), (M15 SMOKEFIX) the ROM it was given is the selected image, and
    (M17, D122 item 11) the guest clock was the fixture's (clock_guard). clock_soft=True (s1/rtc rows only): a CLOCK-NOT-FIXED row stays FAIL but the caller
    still reads the probe, so a defeated config is caught twice, by the config and by the guest's own clock."""
    p = RUN_DIR / 'run.txt'
    if not fresh(p, t0):
        row.set(CNR, 'no fresh run.txt: the emulator script did not complete'); return False
    if not staged_guard(ctx, row, m): return False
    if not clock_guard(row) and not clock_soft: return False
    txt = p.read_text(errors='replace')
    if 'exited=True' in txt:
        if 'CLOCK-NOT-FIXED' in row.flags: row.detail += ' (and the emulator exited by itself)'
        else: row.set(CNR, 'the emulator exited by itself (' + txt.strip()[:80] + ')')
        return False
    return True

def screen(png, t0, row):
    """OCR the screenshot. returns (rows, unmatched) or None with the row set to COULD-NOT-RUN / FAIL."""
    import smoke_screen as ss
    if not fresh(png, t0):
        row.set(CNR, 'no fresh screenshot'); return None
    if ss.is_blank(png):
        row.set(FAIL, 'blank screen (nothing was drawn)'); return None
    try:
        rows, unk, origin, exact = ss.read_text(png, search=False)
    except ss.CalibrationMissing as e:          # AR-32 (D202): no calibration screenshot (ATLAS_CAL_PNG, tools/calscreen.py)
        row.set(CNR, f'screen reader not calibrated: {e}'); return None
    except ss.CalibrationRefused as e:          # a calibration that is not the exact layout fails the row, never reads it
        row.set(FAIL, f'calibration screenshot refused: {e}'); return None
    if rows is None:
        row.set(CNR, 'screenshot is not an 80x25 text screen the reader can locate'); return None
    if unk > 12:
        row.set(CNR, f'the screen reader could not match {unk} cells: instrument cannot read this screen'); return None
    row.info['ocr_unmatched_cells'] = unk
    return rows


# ---------------------------------------------------------------------------------------------------- S1: builds, candidate hygiene
from relcheck import BANNER_ANY as BANNER      # both forms: 'Atlas 286 BIOS v0.91 ...' and, before 0.91, 'Atlas 286 (universal) ...'

def release_name(n, rel):
    """The file name tools/build.py --release writes for board/role name n (relcheck.release_name).  rel = (version, commit) from a release manifest; None = the
    development/fixture name unchanged.  A set made before 0.91 has the version and commit in its names."""
    if not rel: return n
    import relcheck
    if re.fullmatch(r'\d+\.\d+', rel[0]): return relcheck.release_name(n)
    return 'RELEASE-%s-%s-' % rel + n.replace('CANDIDATE-NOT-BURNED-', '').replace('CANDIDATE-NOT-BURNED', '')

def select_images(cfg, out_dir, defs, rel=None):
    """F-SMOKE-1 (test-artifact identity): the images an S1 row boots, chosen by EXACT name, never by glob. -> (files, {name: {'path', 'sha256'}}, problems); a non-empty problems list = REFUSE (the caller sets COULD-NOT-RUN).
    The names come from the board's board.json (output / even_name / odd_name) through relcheck.output_name, so a FULL build selects the FULL names and a requested -DM15_NO_* build selects its own fallback names;
    a leftover '...-FALLBACK-M15-NO-A1.BIN' beside the FULL image is never picked up for it. The manifest beside the combined image must list exactly these files with the same size and sha256, carry exactly the requested defines, and name no test knob."""
    import relcheck
    out_dir, probs, files, imgs = pathlib.Path(out_dir), [], [], {}
    names = [release_name(relcheck.output_name(n, defs), rel) for n in [cfg['output']] + ([cfg['even_name'], cfg['odd_name']] if cfg.get('split_even_odd') else [])]
    for n in sorted(names):
        f = out_dir / n
        if not f.is_file(): probs.append(f'expected image {n} is missing from {out_dir}'); continue
        files.append(f); imgs[n] = {'path': str(f), 'sha256': sha256(f)}
    mp = out_dir / (pathlib.Path(release_name(relcheck.output_name(cfg['output'], defs), rel)).stem + '.manifest.json')
    if not mp.is_file(): return [], imgs, probs + [f'manifest {mp.name} is missing beside the image']
    try: man = json.loads(mp.read_text(encoding='utf-8'))
    except Exception as e: return [], imgs, probs + [f'manifest {mp.name} unreadable: {e}']
    listed = {x.get('name'): x for x in man.get('files', [])}
    if set(listed) != set(names): probs.append(f'manifest lists {sorted(listed)} but the expected images are {sorted(names)}')
    for f in files:
        x = listed.get(f.name)
        if x and (x.get('sha256') != imgs[f.name]['sha256'] or x.get('size') != f.stat().st_size): probs.append(f'{f.name}: sha256/size differ from the manifest (a stale image under a newer manifest, or the reverse)')
    if sorted(man.get('defs', [])) != sorted(defs): probs.append(f"manifest defs {man.get('defs')} != the defines this run asked for {defs}")
    if man.get('test_knobs') or man.get('test_env'): probs.append(f"manifest names test knobs: {man.get('test_knobs') or man.get('test_env')}")
    return ([] if probs else files), imgs, probs

# ---- M15 SMOKEFIX: exact staging, the staged-hash guard and the frozen-image mode (evidence tooling; no ROM build input)
# The defect: tools/run-86box.ps1 staged FIXED names (build/86box-neat/AMIC206.BIN, a glob for the PB686 halves), so a --red M15_NO_X run that selected the fallback files booted
# the FULL image beside them, and every row that does not read the banner would have PASSed while measuring FULL. Now smoke hands the rig EXACTLY the selected files
# (ATLAS_ROM_FILES) and their sha256 (ATLAS_ROM_SHA256: the rig refuses to start on a mismatch), and after every 86Box row it re-hashes the files the emulator loaded
# (build/86box-neat/run/roms/machines/<machine>/...) itself: a mismatch is a FAIL flagged STAGED-HASH-MISMATCH, never a pass; the staged hashes go into every S1 row's info.
STAGED = {'ami286': ['AMIC206.BIN'], 'pb286': ['LB_V332P.BIN', 'HB_V332P.BIN']}     # the names 86Box loads, in the order the rig stages them (pb286: even, odd)
RUN_DIR = ROOT / 'build' / '86box-neat' / 'run'

def stage_names(cfg, defs, rel=None):
    """the image file(s) 86Box loads for this board, in STAGED order: the single image, or (split boards) the even then the odd half; exact names via relcheck.output_name (release names via release_name)."""
    import relcheck
    return [release_name(relcheck.output_name(n, defs), rel) for n in ([cfg['even_name'], cfg['odd_name']] if cfg.get('split_even_odd') else [cfg['output']])]

def stage_env(ctx, m):
    b = ctx.built.get(m) or {}
    st = b.get('stage') or []
    return {'ATLAS_ROM_FILES': ';'.join(x['path'] for x in st), 'ATLAS_ROM_SHA256': ';'.join(x['sha256'] for x in st)}

def staged_guard(ctx, row, m, run_dir=None):
    """hash the ROM file(s) the emulator was given and compare them with the selected image(s). True = they match; False = row set to FAIL (STAGED-HASH-MISMATCH or rig refusal)."""
    run_dir = pathlib.Path(run_dir) if run_dir else RUN_DIR
    want = (ctx.built.get(m) or {}).get('stage') or []
    if len(want) != len(STAGED[m]):
        row.set(FAIL, f'STAGED-HASH guard has no selected image for {m} (nothing to compare: never a pass)'); row.flags.append('STAGED-HASH-MISMATCH'); return False
    got, bad = {}, []
    for name, w in zip(STAGED[m], want):
        p = run_dir / 'roms' / 'machines' / m / name
        h = sha256(p) if p.is_file() else None
        got[name] = {'sha256': h, 'selected': w['name'], 'selected_sha256': w['sha256']}
        if h != w['sha256']: bad.append(f"{name} staged {h[:16] if h else 'MISSING'} != selected {w['name']} {w['sha256'][:16]}")
    row.info['staged'] = got
    sj = run_dir / 'staged.json'
    if sj.is_file():
        try: row.info['staged_by_rig'] = json.loads(sj.read_text(encoding='utf-8-sig'))
        except Exception as e: row.info['staged_by_rig'] = f'unreadable: {e}'
    ij = run_dir / 'emu-identity.json'      # D121 T1-6: exe path, ProductVersion, SHA-256, machine, NVR SHA-256s as written by tools/run-86box.ps1 for THIS run
    if ij.is_file():
        try: row.info['emulator'] = json.loads(ij.read_text(encoding='utf-8-sig'))
        except Exception as e: row.info['emulator'] = f'unreadable: {e}'
    else: row.info['emulator'] = 'MISSING: tools/run-86box.ps1 wrote no emu-identity.json (an older rig, or a script that does not stage through it)'
    rt = run_dir / 'run.txt'
    rig = rt.read_text(errors='replace').strip() if rt.is_file() else ''
    if bad:
        row.flags.append('STAGED-HASH-MISMATCH')
        row.set(FAIL, 'STAGED-HASH-MISMATCH: the emulator was given another image than the one selected (' + '; '.join(bad) + '): this row measured the wrong ROM, never a pass'); return False
    if rig.startswith('REFUSED'):
        row.flags.append('STAGED-HASH-MISMATCH')
        row.set(FAIL, 'the rig refused to start the emulator: ' + rig[:200]); return False
    return True

# ---- M17 deterministic S1 (D122 item 11): every 86Box row runs on the NVR fixture's clock, never the host's
def clock_problems(text, generated):
    """the problems with the guest-clock setting of an 86Box config; [] = time_sync is disabled where 86Box 6.0 reads it ([Machine], desk-measured 2026-10-21).
    generated=True: the file tools/run-86box.ps1 wrote (86box.generated.cfg): one [Machine] section and exactly one time_sync key in the whole file, there, = disabled.
    generated=False: the file 86Box re-saved on exit (86box.cfg): one [Machine], at least one time_sync, every one in [Machine] and = disabled.
    86Box 6.0 keeps the first of two keys and saves it twice (measured 2026-10-23), so a second key in the generated file is refused: its meaning is parser precedence."""
    sec, nmach, found = None, 0, []
    for ln in text.splitlines():
        s = ln.strip()
        if s.startswith('[') and s.endswith(']'):
            sec = s[1:-1].strip().lower(); nmach += sec == 'machine'; continue
        k, eq, v = s.partition('=')
        if eq and k.strip().lower() == 'time_sync': found.append((sec, v.strip().lower()))
    probs = [] if nmach == 1 else [f'{nmach} [Machine] sections']
    if not found: probs.append('no time_sync key')
    probs += [f'time_sync = {v} under [{s_}]' for s_, v in found if s_ != 'machine']
    probs += [f'time_sync = {v} in [Machine]' for s_, v in found if s_ == 'machine' and v != 'disabled']
    if generated and len(found) > 1: probs.append(f'{len(found)} time_sync keys (which one 86Box obeys is parser precedence)')
    return probs

def clock_guard(row, run_dir=None):
    """True = the run directory shows a fixed guest clock: the generated config, the config 86Box saved and emu-identity.json all say time_sync disabled.
    False = row set to FAIL flagged CLOCK-NOT-FIXED (a missing file is a problem too: absence is not a pass)."""
    run_dir = pathlib.Path(run_dir) if run_dir else RUN_DIR
    probs = []
    for name, gen in (('86box.generated.cfg', True), ('86box.cfg', False)):
        p = run_dir / name
        probs += [f'{name}: {x}' for x in (clock_problems(p.read_text(errors='replace'), gen) if p.is_file() else ['missing'])]
    ij = run_dir / 'emu-identity.json'
    try: ts = json.loads(ij.read_text(encoding='utf-8-sig')).get('time_sync') if ij.is_file() else 'MISSING'
    except Exception as e: ts = f'unreadable: {e}'
    if ts != 'disabled': probs.append(f'emu-identity.json time_sync: {ts}')
    row.info['clock'] = {'problems': probs, 'identity_time_sync': ts}
    if probs:
        row.flags.append('CLOCK-NOT-FIXED')
        row.set(FAIL, 'CLOCK-NOT-FIXED: the guest RTC may follow the host clock (' + '; '.join(probs) + '): this row did not run on the fixture clock, never a pass')
        return False
    return True

def read_sha256_list(p):
    """a `sha256sum` list (`<hex> *./<dir>/<file>`) -> {'<dir>/<file>': hex}; the last two path parts are the key (the list sits beside the a/ tree it hashes)."""
    out = {}
    for line in pathlib.Path(p).read_text(encoding='utf-8', errors='replace').splitlines():
        mm = re.match(r'^([0-9a-fA-F]{64}) [ *]?(.+)$', line.strip())
        if mm:
            parts = mm.group(2).replace('\\', '/').split('/')
            out['/'.join(parts[-2:])] = mm.group(1).lower()
    return out

def load_frozen(ctx):
    """--image-dir (one per board) + --manifest: S1 boots a PRE-BUILT image set, never a rebuild. Every image in each directory is checked against the sha256 list BEFORE any row
    runs; the board comes from the image's own manifest.json, the defines must equal --red, and the expected banner is read from the image bytes (cross-checked with the
    manifest's stamp), never from HEAD. A mismatch REFUSES the board's build row (exit 3) and every S1 row of the run is could-not-run."""
    a = ctx.a
    lst = read_sha256_list(a.manifest) if a.manifest and pathlib.Path(a.manifest).is_file() else None
    ctx.frozen = {'manifest': str(a.manifest), 'manifest_sha256': sha256(a.manifest) if lst is not None else None, 'image_dirs': [str(x) for x in a.image_dir], 'boards': {}}
    by_m, probs_all = {}, []
    for d in map(pathlib.Path, a.image_dir):
        mans = sorted(d.glob('*.manifest.json')) if d.is_dir() else []
        if len(mans) != 1: probs_all.append(f'{d}: expected exactly one *.manifest.json, found {len(mans)}'); continue
        man = json.loads(mans[0].read_text(encoding='utf-8'))
        bdir = ROOT / 'boards' / str(man.get('board'))
        if not (bdir / 'board.json').is_file(): probs_all.append(f'{d}: manifest board {man.get("board")!r} is not a board of this tree'); continue
        cfg = json.loads((bdir / 'board.json').read_text())
        m = cfg.get('emulator_machine') or {v: k for k, v in BOARD.items()}.get(f'boards/{man.get("board")}')
        if m in by_m: probs_all.append(f'two --image-dir for {m}: {by_m[m][0]} and {d}'); continue
        by_m[m] = (d, cfg, man)
    for m in BOARD:
        row = ctx.rows_by_id[f's1/build/{m}']
        row.derive = f'--image-dir (frozen, not rebuilt) checked against --manifest {a.manifest}'
        if probs_all: row.set(REFUSED, 'frozen image set refused: ' + '; '.join(probs_all)); continue
        if lst is None: row.set(REFUSED, f'--manifest {a.manifest} is missing or unreadable: frozen images are never booted unverified'); continue
        if m not in by_m: row.set(REFUSED, f'no --image-dir for {m} ({BOARD[m]}): give one image directory per board'); continue
        d, cfg, man = by_m[m]
        probs = []
        if sorted(man.get('defs', [])) != sorted(ctx.defs): probs.append(f"the images were built with {man.get('defs')} but this run asked for {ctx.defs} (pass --red to match: the defines are named, never inferred)")
        rel = (str(man.get('version')).strip(), man.get('commit')) if man.get('mode') == 'release' else None     # M15 final (D105): a frozen RELEASE set is selected by its RELEASE- names
        files, imgs, p2 = select_images(cfg, d, list(man.get('defs', [])), rel)
        probs += p2
        on_disk = sorted(f.name for f in d.iterdir() if f.is_file() and f.suffix.upper() == '.BIN')
        listed = sorted(k.split('/')[1] for k in lst if k.split('/')[0] == d.name)
        if on_disk != listed: probs.append(f'{d.name}: images on disk {on_disk} != images the sha256 list names for this directory {listed}')
        for f in on_disk:
            h, w = sha256(d / f), lst.get(f'{d.name}/{f}')
            if w is not None and h != w: probs.append(f'{d.name}/{f}: sha256 {h[:16]} != the list {w[:16]} (the image is not the frozen one)')
        sn = stage_names(cfg, list(man.get('defs', [])), rel)
        if not all((d / n).is_file() for n in sn): probs.append(f'staged image(s) {sn} missing from {d}')
        banner = cdboot = None
        if files:
            mm = BANNER.search(files[0].read_bytes())
            banner = mm.group(0).decode() if mm else None
            cdboot = cd_boot_text(files[0].read_bytes())
            if not banner: probs.append(f'{files[0].name}: no banner string in the image')
            elif not banner.endswith(str(man.get('stamp'))): probs.append(f'banner in the image {banner!r} does not end with the manifest stamp {man.get("stamp")!r}')
        if probs: row.set(REFUSED, 'frozen image set refused (never booted): ' + '; '.join(probs)); continue
        stage = [{'name': n, 'path': str(d / n), 'sha256': sha256(d / n)} for n in sn]
        ctx.built[m] = {'banner': banner, 'cdboot': cdboot, 'files': files, 'images': imgs, 'stage': stage, 'manifest': man, 'dir': str(d)}
        ctx.frozen['boards'][m] = {'dir': str(d), 'commit': man.get('commit'), 'stamp': man.get('stamp'), 'banner': banner, 'stage': stage}
        row.info.update(images=imgs, banner=banner, frozen_dir=str(d), image_commit=man.get('commit'), stage=stage)
        row.set(PASS, f"frozen images verified against {pathlib.Path(a.manifest).name} ({len(on_disk)} file(s)), not rebuilt; banner from the image: {banner}")
    commits = {x['commit'] for x in ctx.frozen['boards'].values()}
    if len(commits) > 1:
        for m in BOARD: ctx.rows_by_id[f's1/build/{m}'].set(REFUSED, f'the two boards are images of different commits {sorted(commits)}')

def build_boards(ctx):
    """clean (or RED) builds of both boards: every S1 row runs the images built here, never a leftover (the Unicorn suites overwrite build/ with their own variants)."""
    if ctx.a.image_dir:
        return load_frozen(ctx)
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    env['ATLAS_NASM_DEFS'] = ' '.join(ctx.defs)
    for m, b in BOARD.items():
        row = ctx.rows_by_id[f's1/build/{m}']
        t = time.time()
        r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'build.py'), b], cwd=ROOT, capture_output=True, text=True, env=env, encoding='utf-8', errors='replace')
        row.seconds = time.time() - t
        ctx.log_path(row.id).write_text(r.stdout + r.stderr, encoding='utf-8')
        row.derive = f"{'ATLAS_NASM_DEFS=' + repr(' '.join(ctx.defs)) + ' ' if ctx.defs else ''}python tools/build.py {b}"
        if r.returncode:
            row.set(FAIL, 'build failed: ' + (r.stdout + r.stderr).strip()[-200:]); continue
        cfg = json.loads((ROOT / b / 'board.json').read_text())
        files, imgs, probs = select_images(cfg, ROOT / 'build' / cfg['name'], list(ctx.defs))        # F-SMOKE-1: exactly the FULL names (or the fallback names of the requested defines), checked against their manifest; never a glob
        if probs:
            row.set(CNR, 'image selection refused (never a stale or look-alike file): ' + '; '.join(probs)); continue
        row.info['images'] = imgs
        row.info['files'] = {f.name: {'sha256_16': sha256(f)[:16], 'sum16': f'{sum(f.read_bytes()) & 0xFFFF:04X}', 'bytes': f.stat().st_size} for f in files}
        img = files[0].read_bytes()
        mm = BANNER.search(img)
        out_dir = ROOT / 'build' / cfg['name']
        ctx.built[m] = {'banner': mm.group(0).decode() if mm else None, 'cdboot': cd_boot_text(img), 'files': files, 'images': imgs,
                        'stage': [{'name': n, 'path': str(out_dir / n), 'sha256': sha256(out_dir / n)} for n in stage_names(cfg, list(ctx.defs))]}    # M15 SMOKEFIX: exactly these are staged
        row.info['stage'] = ctx.built[m]['stage']
        row.info['banner'] = ctx.built[m]['banner']
        if m == 'pb286':
            comb = [f for f in files if 'COMBINED' in f.name]
            free = sum(len(x.group(0)) for x in re.finditer(rb'\xff{512,}', comb[0].read_bytes())) if comb else 0
            row.info['free_rom_bytes'] = free
            row.info['free_rom_derive'] = "sum(len(m) for m in re.finditer(b'\\xff{512,}', combined))"
        row.set(PASS, f"built {len(files)} file(s); banner {ctx.built[m]['banner']}")

def verify_build_mod():
    import importlib.util
    sp = importlib.util.spec_from_file_location('verify_build', ROOT / 'tools' / 'verify-build.py'); mod = importlib.util.module_from_spec(sp); sp.loader.exec_module(mod); return mod

def row_candidate(ctx, row):
    """candidate hygiene: the stamp names this commit, the tree is clean, no diagnostic/RED switch is in the image, and the lane/byte sums are balanced. In a RED run this row must FAIL."""
    problems = []
    head, dirty = relcheck.head7(ROOT), bool(git('status', '--porcelain', '--', 'src', 'boards', 'tools'))
    ver = re.search(r'VERSION = "([^"]+)"', (ROOT / 'tools' / 'build.py').read_text()).group(1)
    frozen = bool(ctx.a.image_dir)        # M15 SMOKEFIX: frozen images are compared with THEIR OWN manifest (commit, version), never with HEAD (the run happens at a tooling commit)
    for m in ('ami286', 'pb286'):
        b = ctx.built.get(m)
        if not b or not b['banner']:
            problems.append(f'{m}: no banner in the image'); continue
        st = relcheck.stamp_of(next(iter([f for f in b['files'] if 'COMBINED' in f.name] or b['files'])).read_bytes())
        v, h, sw = st['version'], st['commit'], ' '.join(st['tokens'])
        release = frozen and b['manifest'].get('mode') == 'release'
        want_v, want_h, what = (b['manifest'].get('version'), str(b['manifest'].get('commit')), 'the frozen manifest commit') if frozen else (ver, head, 'HEAD')
        if v != want_v: problems.append(f'{m}: version {v} != {"the frozen manifest" if frozen else "build.py"} {want_v}')
        if h.rstrip('+') != want_h and not (release and not h): problems.append(f'{m}: stamp hash {h} != {what} {want_h}')
        if h.endswith('+'): problems.append(f'{m}: stamp marks a dirty tree ({h})')
        if release and sw.split()[-1:] == ['RELEASE']:
            sw = ' '.join(sw.split()[:-1])      # M15 B.6 (iron day 2026-10-18): the release marker that build.py --release appends (relcheck.RELEASE_MARK) is the release identity, not a switch; any OTHER token still fails
        if sw: problems.append(f'{m}: switches in the stamp: {sw}')
        for f in b['files']:
            if sum(f.read_bytes()) % 256: problems.append(f'{f.name}: byte sum not 0 mod 256')
        comb = [f for f in b['files'] if 'COMBINED' in f.name] or b['files'][:1]      # F6: the manifest of the image just checked (derived from the file, not typed) must verify (tools/verify-build.py, exit 0)
        vcode, vlines = verify_build_mod().verify_target(comb[0].with_suffix('.manifest.json'), ROOT)
        row.info.setdefault('verify_build', {})[m] = {'exit': vcode, 'manifest': comb[0].with_suffix('.manifest.json').name}
        if vcode: problems.append(f'{m}: verify-build exit {vcode} (' + ' / '.join(x.strip() for x in vlines[1:])[:300] + ')')
    if dirty: problems.append('working tree has uncommitted changes in src/boards/tools')
    row.info.update(head=head, version=ver, dirty=dirty, frozen_images={m: ctx.built[m]['manifest'].get('commit') for m in ctx.built} if frozen else None)
    row.derive = 'banner string in each built image vs the first 7 characters of git rev-parse HEAD (tools/relcheck.py head7, D248), tools/build.py VERSION, git status --porcelain -- src boards tools, byte sums, tools/verify-build.py on each manifest'
    if ctx.defs and not any('switches in the stamp' in p for p in problems):
        problems.append('a RED switch was requested but the stamp does not show it')
    return row.set(FAIL if problems else PASS, '; '.join(problems) if problems else (f'frozen images: stamps match their manifest commit {sorted({ctx.built[m]["manifest"].get("commit") for m in ctx.built})} (run at HEAD {head}), clean, no switches, sums balanced' if frozen else f'candidate stamps match HEAD {head}, clean, no switches, sums balanced'))


# ---------------------------------------------------------------------------------------------------- S1 rows
BOOT = [  # id, machine, nvr, extra args for tools/m8/run1.sh (same as tools/f1/regress.sh), expectation
    ('ami-hd', 'ami286', 'def-nofd.nvr', ['-Disk', str(ROOT / 'build' / 'm6' / 'rig-c.img')], 'dos'),
    ('pb-hd', 'pb286', 'def-nofd.nvr', ['-Mem', '2048', '-Disk', str(ROOT / 'build' / 'm6' / 'rig-c.img')], 'dos'),
    ('ami-hdcd-def', 'ami286', 'def-nofd.nvr', ['-Disk', str(ROOT / 'build' / 'm6' / 'rig-c.img'), '-Cd', str(ROOT / 'build' / 'm8' / 'm8-noemu.iso'), '-CdChannel', '0:1'], 'dos'),
    ('pb-hdcd-def', 'pb286', 'def-nofd.nvr', ['-Mem', '2048', '-Disk', str(ROOT / 'build' / 'm6' / 'rig-c.img'), '-Cd', str(ROOT / 'build' / 'm8' / 'm8-noemu.iso'), '-CdChannel', '0:1'], 'dos'),
    ('ami-hdcd-first', 'ami286', 'cd1-nofd.nvr', ['-Disk', str(ROOT / 'build' / 'm6' / 'rig-c.img'), '-Cd', str(ROOT / 'build' / 'm8' / 'm8-noemu.iso'), '-CdChannel', '0:1'], 'cd-noemu'),
    ('pb-hdcd-first', 'pb286', 'cd1-nofd.nvr', ['-Mem', '2048', '-Disk', str(ROOT / 'build' / 'm6' / 'rig-c.img'), '-Cd', str(ROOT / 'build' / 'm8' / 'm8-noemu.iso'), '-CdChannel', '0:1'], 'cd-noemu'),
    ('ami-flop', 'ami286', 'cd1-fd144.nvr', ['-Cd', str(ROOT / 'build' / 'm8' / 'm8-flop.iso'), '-CdChannel', '0:0', '-Floppy', str(ROOT / 'build' / 'm6b' / 'm6b-1440.img'), '-FloppyType', '35_2hd'], 'cd-flop'),
    ('pb-flop', 'pb286', 'cd1-fd144.nvr', ['-Mem', '2048', '-Cd', str(ROOT / 'build' / 'm8' / 'm8-flop.iso'), '-CdChannel', '0:0', '-Floppy', str(ROOT / 'build' / 'm6b' / 'm6b-1440.img'), '-FloppyType', '35_2hd'], 'cd-flop'),
]
FORMATS = [('A144', 420, 'A', 'blank144.img', '', 1457664), ('A720', 320, 'A', 'blank720.img', '/F:720', 730112), ('B120', 420, 'B', 'blank120.img', '/F:1200', 1213952), ('B360', 320, 'B', 'blank360.img', '/F:360', 362496)]
# the byte totals above are the DOS FORMAT results for those media (MS-DOS 6.22, typed from the DOS tables, independent of the BIOS); the expected count of FCMP OK lines is 2 (the 20 KB and the 264 KB file)

def row_ids():
    ids = ['s0/lint_bda']
    ids += [f's1/build/{m}' for m in BOARD]
    ids += ['s1/candidate']
    ids += [f's1/rtc/{m}/{k}' for m in BOARD for k in RTC_KINDS]      # M17 deterministic S1: the guest clock first, so a clock failure shows before the ordinary rows
    ids += [f's1/boot/{b[0]}' for b in BOOT]
    for m in BOARD:
        ids += [f's1/himem-high-mem/{m}', f's1/edit/{m}', f's1/win-s/{m}', f's1/atltest/{m}/plain', f's1/atltest/{m}/himem', f's1/f1test/{m}/plain', f's1/f1test/{m}/himem']
    for m in BOARD:
        ids += [f's1/a4/{m}/hw-words', f's1/a4/{m}/hw-cad', f's1/a4/{m}/buf-words-bypass', f's1/a4/{m}/buf-cad-bypass', f's1/cad-f1test/{m}']
    for m in BOARD:
        ids += [f's1/format/{m}/{f[0]}' for f in FORMATS]
    return ids

def row_boot(ctx, row, spec):
    rid, m, nvr, args, kind = spec
    if not emu_ok(ctx, row, ['build/m6/rig-c.img', 'build/m8/m8-noemu.iso', 'build/m8/m8-flop.iso', 'build/m6b/m6b-1440.img', 'build/m8/' + nvr]): return
    label = f'smoke-{rid}'
    png = ROOT / 'build' / 'm8' / f'shot-{label}.png'
    stale(png); t0 = time.time()
    rc, out = bash(ctx, row, ['tools/m8/run1.sh', m, label, nvr, *args], 240)
    row.derive = f"bash tools/m8/run1.sh {m} {label} {nvr} ...; screenshot text read by tools/smoke_screen.py"
    if not emu_ran(ctx, row, t0, m): return
    text = screen(png, t0, row)
    ctx.save(row, png)
    if text is None: return
    d = ctx.run_dir / 'artifacts' / row.id.replace('/', '__'); d.mkdir(parents=True, exist_ok=True)
    (d / 'screen.txt').write_text('\n'.join(text), encoding='utf-8'); row.artifacts.append(f"artifacts/{row.id.replace('/', '__')}/screen.txt")
    exp = ctx.built.get(m, {}).get('banner')       # derived from the image bytes (build or frozen image), never from HEAD
    row.info['expected_banner'] = exp
    miss = boot_misses(text, exp, kind, ctx.built.get(m, {}).get('cdboot'))
    row.set(FAIL if miss else PASS, ('missing on screen: ' + ', '.join(miss)) if miss else 'banner = the image under test; ' + ('DOS prompt reached' if kind == 'dos' else 'El Torito boot code printed RESULT PASS'))

# M18.1 relabel (AR-79 D262, AR-85 D266): the El Torito boot line s_cdbt as the image under test holds it (with its CR LF and terminator).  The default build has
# the first; a -DM18_NO_RELABEL build, and every image before M18.1, the second.  Derived from the image bytes like the banner, never from HEAD.
CD_BOOT = (b'Starting the CD boot image\r\n\0', b'Booting from CD...\r\n\0')

def cd_boot_text(img):
    """the s_cdbt text of an image, without its line end and trailing dots (the screen check is a substring); None unless exactly one of CD_BOOT is in the image"""
    found = [c for c in CD_BOOT if c in img]
    return found[0][:-3].decode('latin1').rstrip('.') if len(found) == 1 else None

def boot_misses(text, exp, kind, cdboot=None):
    """what a boot screen lacks: the EXACT expected banner line (an image without a banner never matches), then the DOS prompt or the El Torito RESULT lines.
    cdboot: the image's own CD boot line (cd_boot_text); an El Torito row with none derived from the image is a miss, never a pass."""
    miss = []
    if not exp or not any(l.strip() == exp for l in text): miss.append(f'banner "{exp}"')
    j = '\n'.join(text)
    if kind == 'dos':
        if 'Starting MS-DOS' not in j: miss.append('"Starting MS-DOS"')
        if not any(re.match(r'^C:\\>', l) for l in text): miss.append('the C:\\> prompt')
    else:
        if 'RESULT PASS' not in j: miss.append('"RESULT PASS"')
        if not cdboot: miss.append('the CD boot line (not derived from the image under test: neither or both of CD_BOOT in it)')
        elif cdboot not in j: miss.append(f'"{cdboot}"')
        want = 'DL=E0' if kind == 'cd-noemu' else 'DL=00'
        if want not in j: miss.append(f'"{want}" (the M8 boot code line for this El Torito mode)')
    return miss

# ---- M17 deterministic S1 (D122 item 11): what the guest clock reads, judged against the staged NVR fixture (tools/nvrdate.py), never against typed dates
RTC_KINDS = ('fixed', 'invalid')       # separate rows: the fixed valid date, and the deliberately invalid one (month 00 day 00, bad 2Eh/2Fh checksum)
RTC_DEFEAT = {'omit': ['-HostTime'],                                        # --rtc-defeat (RED demonstration only, refused by --freeze): no time_sync line, the guest follows the host
              'local': ['-HostTime', '-ExtraMachine', 'time_sync = local'],  # time_sync = local, the guest follows the host's local time
              'dup': ['-ExtraMachine', 'time_sync = local']}                 # disabled then local: 86Box 6.0 obeys the first, the guard refuses the ambiguity
RTC_PROBE = ROOT / 'build' / 'm17' / 'RTCPROBE.COM'

def rtc_expect(nvr):
    """what RTCPROBE must read in a guest booted on this NVR image, derived from its bytes: INT 1Ah 04h CX/DX (BCD century+year, month+day), the RTC hour and minute, the CMOS date bytes."""
    c = bytes(nvr)
    import nvrdate
    return {'i1a04_cx': f'{c[0x32]:02X}{c[9]:02X}', 'i1a04_dx': f'{c[8]:02X}{c[7]:02X}', 'hour': c[4], 'minute': c[2],
            'date_bytes': {0x07: c[7], 0x08: c[8], 0x09: c[9], 0x32: c[0x32]}, 'sums_valid': nvrdate.sums(c)}

def parse_probe(text):
    p = {}
    for ln in text.splitlines():
        w = ln.split()
        if not w: continue
        if w[0] in ('I1A04', 'I1A02', 'D2A', 'D2C'): p[w[0]] = dict(x.split('=', 1) for x in w[1:] if '=' in x)
        elif w[0] in ('CMOS0', 'CMOS2'):
            try: p[w[0]] = [int(x, 16) for x in w[1:]]
            except ValueError: p[w[0]] = []
        elif w[0] in ('RTCPROBE', 'END'): p[w[0]] = True
    return p

def rtc_verdict(text, staged, kind, host_today):
    """problems with an RTCPROBE output for a guest booted on the NVR image `staged`; [] = the guest clock is the fixture's.
    Both kinds: INT 1Ah 04h/02h CF clear, the date the fixture holds, the hour of the fixture and less than 10 minutes past it (a boot is about one emulated
    minute), the CMOS date bytes as staged, a valid 2Eh/2Fh sum after POST, and neither the BIOS nor the DOS date equal to the host's date.
    fixed: the staged fixture has valid sums and DOS took the same date. invalid: the staged fixture's 2Eh/2Fh sum is bad and the guest's is not the staged one
    (Atlas took the checksum-bad path and loaded defaults), while the non-date 1990-00-00 is reported as stored (Atlas resets the clock only on lost power)."""
    import nvrdate
    e, p, probs = rtc_expect(staged), parse_probe(text), []
    miss = [k for k in ('RTCPROBE', 'I1A04', 'I1A02', 'D2A', 'D2C', 'CMOS0', 'CMOS2', 'END') if k not in p]
    if miss: return [f'probe output incomplete: no {" ".join(miss)} line']
    cm = p['CMOS0'] + p['CMOS2']
    if len(cm) != 64: return [f'the CMOS dump has {len(cm)} bytes, not 64']
    bcd = lambda v: (v >> 4) * 10 + (v & 15)
    i4, i2 = p['I1A04'], p['I1A02']
    for nm, d in (('04h', i4), ('02h', i2)):
        if d.get('CF') != '0': probs.append(f"INT 1Ah {nm} returned CF={d.get('CF')}")
    got = (i4.get('CX'), i4.get('DX'))
    if got != (e['i1a04_cx'], e['i1a04_dx']): probs.append(f"INT 1Ah 04h date {got[0]}-{got[1]} is not the staged fixture's {e['i1a04_cx']}-{e['i1a04_dx']}")
    if got == (f'{host_today.year:04d}', f'{host_today.month:02d}{host_today.day:02d}'): probs.append(f'INT 1Ah 04h date is the host date {host_today}: the guest follows the host clock')
    try: dos = (int(p['D2A'].get('CX', ''), 16), int(p['D2A'].get('DX', ''), 16) >> 8, int(p['D2A'].get('DX', ''), 16) & 255)
    except ValueError: dos = None
    if dos is None: probs.append('the DOS date line is unreadable')
    elif dos == (host_today.year, host_today.month, host_today.day): probs.append(f'the DOS date is the host date {host_today}')
    try: hh, mm = int(i2.get('CX', '')[:2], 16), int(i2.get('CX', '')[2:], 16)
    except ValueError: hh = mm = None
    if hh != e['hour']: probs.append(f"INT 1Ah 02h hour {i2.get('CX', '')[:2]} is not the fixture's {e['hour']:02X}")
    elif not 0 <= bcd(mm) - bcd(e['minute']) < 10: probs.append(f"INT 1Ah 02h minutes {i2.get('CX', '')[2:]} are not within 10 minutes after the fixture's {e['minute']:02X}")
    for r, v in e['date_bytes'].items():
        if cm[r] != v: probs.append(f'guest CMOS {r:02X}h = {cm[r]:02X}, the fixture holds {v:02X}')
    if not nvrdate.sums(bytes(cm))[0]: probs.append('the guest CMOS 2Eh/2Fh checksum is bad after POST')
    if kind == 'fixed':
        if e['sums_valid'] != (True, True): probs.append(f"the staged fixed fixture's checksums are not both valid: {e['sums_valid']}")
        want = (bcd(staged[0x32]) * 100 + bcd(staged[9]), bcd(staged[8]), bcd(staged[7]))
        if dos is not None and dos != want: probs.append(f'the DOS date {dos} is not the fixture date {want}')
    else:
        if e['sums_valid'][0]: probs.append('the staged invalid fixture has a GOOD 2Eh/2Fh checksum, so it does not reach the invalid-CMOS path')
        if bytes(cm[0x2E:0x30]) == bytes(staged[0x2E:0x30]): probs.append("the guest 2Eh/2Fh is still the fixture's bad sum: Atlas did not take the checksum-bad path")
    return probs

def host_today():
    """the host date, read by row_rtc ONLY, to show the guest is NOT on it (no ordinary row reads the host clock: tests/test_m17_rtc.py part 5)"""
    return datetime.date.today()

def row_rtc(ctx, row, m, kind):
    """s1/rtc/<m>/fixed and /invalid: boot DOS on rig-himem with RTCPROBE in AUTOEXEC, the NVR fixture def-nofd.nvr (fixed: the rig stamps it 1990-01-01 12:00:00;
    invalid: nvrdate.invalid of it, a name the rig never stamps), and judge the probe output against the staged bytes (rtc_verdict)."""
    import nvrdate, toolpaths
    if not emu_ok(ctx, row, ['build/m9b/him/rig-himem.img', 'build/m8/def-nofd.nvr', 'tools/m17/rtcprobe.asm', 'tools/nvr-fixtures-rtc.json']): return
    T = ROOT / 'build' / 'm17'; T.mkdir(parents=True, exist_ok=True)
    stale(RTC_PROBE)
    r = subprocess.run([toolpaths.nasm(), '-f', 'bin', str(ROOT / 'tools' / 'm17' / 'rtcprobe.asm'), '-o', str(RTC_PROBE)], capture_output=True, text=True)
    if r.returncode or not RTC_PROBE.is_file(): return row.set(CNR, 'nasm could not assemble tools/m17/rtcprobe.asm: ' + (r.stdout + r.stderr).strip()[-160:])
    src = ROOT / 'build' / 'm8' / 'def-nofd.nvr'
    rec = json.loads((ROOT / 'tools' / 'nvr-fixtures-rtc.json').read_text(encoding='utf-8')).get('fixtures', {}).get('m8/def-nofd.nvr', {})
    if rec.get('source_sha256') != sha256(src):
        return row.set(REFUSED, f"build/m8/def-nofd.nvr sha256 {sha256(src)[:16]} is not the recorded fixture {str(rec.get('source_sha256'))[:16]} (tools/nvr-fixtures-rtc.json)")
    staged = nvrdate.stamp(src.read_bytes()) if kind == 'fixed' else nvrdate.invalid(src.read_bytes())
    if kind == 'fixed' and hashlib.sha256(staged).hexdigest() != rec.get('stamped_sha256'):
        return row.set(REFUSED, 'nvrdate.stamp(def-nofd.nvr) is not the recorded stamped fixture (tools/nvr-fixtures-rtc.json)')
    nvr = src
    if kind == 'invalid':
        nvr = T / 'def-nofd-INVALID-DATE-AND-CHECKSUM.nvr'; nvr.write_bytes(staged)
    label = f'smoke-rtc-{m}-{kind}'
    out, png = ROOT / 'build' / 'm9d' / f'{label}.RTC.TXT', ROOT / 'build' / 'm9d' / f'{label}.png'
    stale(out, png); t0 = time.time()
    defeat = RTC_DEFEAT[ctx.a.rtc_defeat] if getattr(ctx.a, 'rtc_defeat', None) else []
    auto = 'C:' + chr(92) + 'RTCPROBE.COM > C:' + chr(92) + 'RTC.TXT'
    bash(ctx, row, ['tools/m9d/run.sh', m, label, str(MEM[m]), '45', 'FILES=20', auto, '--put', 'RTCPROBE.COM=build/m17/RTCPROBE.COM', '--get', 'RTC.TXT'] + (['--', *defeat] if defeat else []), 300, {'NVR': str(nvr)})
    row.derive = f'NVR={rel(nvr)} bash tools/m9d/run.sh {m} {label} {MEM[m]} 45 FILES=20 "{auto}" --put RTCPROBE.COM=build/m17/RTCPROBE.COM --get RTC.TXT' + (' -- ' + ' '.join(defeat) if defeat else '') + '; rtc_verdict against the staged NVR bytes'
    ok = emu_ran(ctx, row, t0, m, clock_soft=True)
    clock_bad = 'CLOCK-NOT-FIXED' in row.flags
    if not ok and not clock_bad: return
    ctx.save(row, out, png)
    ident = row.info.get('emulator') if isinstance(row.info.get('emulator'), dict) else {}
    nv = [x.get('sha256') for x in ident.get('nvr') or [] if isinstance(x, dict) and x.get('name') == f'{m}.nvr']
    probs = [] if nv == [hashlib.sha256(staged).hexdigest()] else [f'the NVR the rig staged {[h[:16] for h in nv if h]} is not the {kind} fixture {hashlib.sha256(staged).hexdigest()[:16]}']
    text = out.read_text(errors='replace') if fresh(out, t0) else None
    probs += rtc_verdict(text, staged, kind, host_today()) if text is not None else ['no RTC.TXT came back (RTCPROBE did not run)']
    pr = parse_probe(text or '')
    row.info['rtc'] = {'kind': kind, 'fixture_sha256': hashlib.sha256(staged).hexdigest(), 'probe_sha256': sha256(RTC_PROBE), 'host_date': str(host_today()), 'probe_output': text, 'problems': probs}
    if clock_bad:
        row.detail += ' | the guest clock itself: ' + ('; '.join(probs) if probs else "still the fixture's (86Box obeyed the first key)")
        return
    row.metrics.update(guest_date='%s-%s' % (pr.get('I1A04', {}).get('CX'), pr.get('I1A04', {}).get('DX')))
    row.set(FAIL if probs else PASS, '; '.join(probs) if probs else (f"guest clock is the fixture's: INT 1Ah {pr['I1A04']['CX']}-{pr['I1A04']['DX']} {pr['I1A02']['CX']}, not the host date {host_today()}" +
            ('; DOS took the same date' if kind == 'fixed' else "; Atlas repaired the bad 2Eh/2Fh sum (defaults loaded) and reported the stored non-date as it is")))

def stage_row(ctx, row, m, stage, secs, gets=()):
    img = f'build/m9d/m9d2-{stage}-{SFX[m]}.img'
    if not emu_ok(ctx, row, [img, 'build/m8/def-nofd.nvr']): return None
    label = f'smoke-{stage}-{m}'
    outs = [ROOT / 'build' / 'm9d' / f'{label}.{g}' for g in gets] + [ROOT / 'build' / 'm9d' / f'{label}.png']
    stale(*outs); t0 = time.time()
    rc, out = bash(ctx, row, ['tools/m9d/run.sh', m, label, str(MEM[m]), str(secs), 'x', 'x', *sum([['--get', g] for g in gets], [])], secs + 240, {'IMG': img})
    row.derive = f'IMG={img} bash tools/m9d/run.sh {m} {label} {MEM[m]} {secs} x x' + ''.join(f' --get {g}' for g in gets)
    if not emu_ran(ctx, row, t0, m): return None
    ctx.save(row, *outs)
    return label, t0

def row_mem(ctx, row, m):
    r = stage_row(ctx, row, m, 'mem', 90, ('MEM.TXT', 'MEMC.TXT'))
    if not r: return
    label, t0 = r
    texts = []
    for g in ('MEM.TXT', 'MEMC.TXT'):
        p = ROOT / 'build' / 'm9d' / f'{label}.{g}'
        if fresh(p, t0): texts.append(p.read_text(errors='replace'))
    if not texts: return row.set(FAIL, 'no MEM output came back from the guest (DOS did not run MEM)')
    j = '\n'.join(texts)
    hma = 'MS-DOS is resident in the high memory area' in j
    c = re.search(r'Conventional\s+(\d+)K', j)
    conv = int(c.group(1)) if c else 0
    row.metrics.update(hma=hma, conventional_kb=conv)
    bad = []
    if not hma: bad.append('MEM does not say MS-DOS is in the high memory area (HIMEM + DOS=HIGH)')
    if not c or not (600 <= conv <= 639): bad.append(f'conventional memory {conv}K outside 600-639K')
    row.set(FAIL if bad else PASS, '; '.join(bad) if bad else f'HIMEM + DOS=HIGH: DOS in the HMA, conventional {conv}K')

def row_edit(ctx, row, m):
    r = stage_row(ctx, row, m, 'edit', 60)
    if not r: return
    label, t0 = r
    text = screen(ROOT / 'build' / 'm9d' / f'{label}.png', t0, row)
    if text is None: return
    ok = any('Welcome to the MS-DOS Editor' in l for l in text)
    row.set(PASS if ok else FAIL, 'EDIT shows its welcome dialog' if ok else 'EDIT welcome dialog not on screen')

def row_wins(ctx, row, m):
    r = stage_row(ctx, row, m, 'wbox', 200, ('DBOX.LOG',))
    if not r: return
    label, t0 = r
    import smoke_screen as ss
    png = ROOT / 'build' / 'm9d' / f'{label}.png'
    if not fresh(png, t0): return row.set(CNR, 'no fresh screenshot')
    pm, sig = ss.is_program_manager(png)
    row.info['colour_signature'] = {k: round(v, 3) for k, v in sig.items()}
    p = ROOT / 'build' / 'm9d' / f'{label}.DBOX.LOG'
    boxes = len(re.findall(r'DOSBOX\s+\d', p.read_text(errors='replace'))) if fresh(p, t0) else 0
    row.metrics.update(program_manager=pm, dos_boxes=boxes)
    bad = []
    if not pm: bad.append('Program Manager colour signature not found (heuristic; see docs/A3.md)')
    if boxes != 3: bad.append(f'DBOX.LOG shows {boxes} DOS boxes, expected 3 (the boxes write it from inside Windows: a second measurement independent of the screen)')
    row.set(FAIL if bad else PASS, '; '.join(bad) if bad else 'WIN /S: Program Manager on screen and three DOS boxes logged from inside Windows')

def summary_counts(text, pat):
    m = re.search(pat, text)
    return tuple(int(x) for x in m.groups()) if m else None

def row_atltest(ctx, row, m, mode):
    if not emu_ok(ctx, row, ['tools/benchkit/ATLTEST.COM', 'build/m9b/him/rig-himem.img', 'build/m8/def-nofd.nvr']): return
    label = f'smoke-atl-{m}-{mode}'
    log = ROOT / 'build' / 'benchkit' / 'test' / f'{label}.LOG'
    stale(log); t0 = time.time()
    rc, out = bash(ctx, row, ['tools/benchkit/run86.sh', m, label, str(MEM[m]), '150', '1' if mode == 'himem' else '0'], 400)
    row.derive = f'bash tools/benchkit/run86.sh {m} {label} {MEM[m]} 150 {1 if mode == "himem" else 0}; RESULT line of ATLTEST.LOG'
    if not emu_ran(ctx, row, t0, m): return
    ctx.save(row, log, ROOT / 'build' / 'benchkit' / 'test' / f'{label}.png')
    if not fresh(log, t0): return row.set(FAIL, 'no ATLTEST.LOG came back (the guest never finished ATLTEST)')
    c = summary_counts(log.read_text(errors='replace'), r'RESULT: (\d+) PASS, (\d+) FAIL, (\d+) SKIP')
    if not c: return row.set(FAIL, 'ATLTEST.LOG has no RESULT line')
    p, f, s = c
    row.metrics.update(passed=p, failed=f, skipped=s)
    if p + f + s == 0: return row.set(REFUSED, 'ATLTEST ran zero tests')
    if 'END OF RUN' not in log.read_text(errors='replace'): return row.set(FAIL, 'ATLTEST.LOG has no END OF RUN line: the run did not finish')
    row.set(PASS if f == 0 else FAIL, f'{p} PASS, {f} FAIL, {s} SKIP' + (' (the SKIPs: T6, no math chip in this VM, and under HIMEM the tests it would fight; a SKIP is never a pass)' if s else ''))

def row_f1test(ctx, row, m, mode):
    if not emu_ok(ctx, row, ['tools/benchkit/F1TEST.COM', 'build/m9b/him/rig-himem.img', 'build/m8/def-nofd.nvr']): return
    label = f'smoke-f1test-{m}-{mode}'
    log = ROOT / 'build' / 'benchkit' / 'test' / f'{label}.LOG'
    stale(log); t0 = time.time()
    rc, out = bash(ctx, row, ['tools/benchkit/runf1.sh', m, label, str(MEM[m]), '55', '1' if mode == 'himem' else '0'], 300)
    row.derive = f'bash tools/benchkit/runf1.sh {m} {label} {MEM[m]} 55 {1 if mode == "himem" else 0}; "F1TEST: n PASS, m FAIL; SKIP count k" line of F1TEST.LOG'
    if not emu_ran(ctx, row, t0, m): return
    ctx.save(row, log, ROOT / 'build' / 'benchkit' / 'test' / f'{label}.png')
    if not fresh(log, t0): return row.set(FAIL, 'no F1TEST.LOG came back')
    c = summary_counts(log.read_text(errors='replace'), r'F1TEST: (\d+) PASS, (\d+) FAIL; SKIP count (\d+)')
    if not c: return row.set(FAIL, 'F1TEST.LOG has no summary line')
    p, f, s = c
    row.metrics.update(passed=p, failed=f, skipped=s)
    if p + f + s == 0: return row.set(REFUSED, 'F1TEST ran zero rows')
    row.set(PASS if (f == 0 and s == 0) else FAIL, f'{p} PASS, {f} FAIL, {s} SKIP (keys injected through the 8042 into INT 09h; a SKIP means the 8042 took no D2h: could-not-run, not a pass)')

A4_WANT = '48E0 50E0 4BE0 4DE0 47E0 4FE0 49E0 51E0 52E0 53E0 3B00 5600 6200 7100 2100 2D18 1E61 3062 1C0D 011B 0F00 0E7F 0100 7800'   # typed from the IBM tables (docs/A4.md)

def a4_run(ctx, row, m, kind, secs):
    if not emu_ok(ctx, row, ['tools/benchkit/KEYLOG.COM', 'tools/benchkit/runa4.sh', 'build/m9b/him/rig-himem.img', 'build/m8/def-nofd.nvr', str(KEYFEED_COM)]): return None
    label = f'smoke-a4-{m}-{kind}'
    T = ROOT / 'build' / 'benchkit' / 'test'
    outs = [T / f'{label}.TXT', T / f'{label}.CAD.TXT', T / f'{label}.KEYFEED.LOG', T / f'{label}.png']
    stale(*outs); t0 = time.time()
    rc, out = bash(ctx, row, ['tools/benchkit/runa4.sh', m, label, str(MEM[m]), str(secs), kind], secs + 300, {'KEYFEED_COM': str(KEYFEED_COM).replace('\\', '/')})
    row.derive = f'bash tools/benchkit/runa4.sh {m} {label} {MEM[m]} {secs} {kind}'
    if not emu_ran(ctx, row, t0, m): return None
    ctx.save(row, *outs)
    return T, label, t0

def read_words(T, label, t0):
    p = T / f'{label}.TXT'
    return re.sub(r'\s+', ' ', p.read_text(errors='replace')).strip() if fresh(p, t0) else None

def row_a4(ctx, row, m, kind):
    secs = {'words-hw': 60, 'words-buf': 50, 'cad-hw': 110, 'cad-buf': 110}[kind]
    r = a4_run(ctx, row, m, kind, secs)
    if not r: return
    T, label, t0 = r
    if kind.startswith('words'):
        got = read_words(T, label, t0)
        want = A4_WANT if kind == 'words-hw' else '1E61 3062 1C0D'
        row.metrics.update(words=len(got.split()) if got else 0)
        if got is None: return row.set(FAIL, 'no KEYLOG.TXT: no key reached INT 16h (KEYLOG gave up or never ran)')
        if not got: return row.set(FAIL, 'KEYLOG.TXT is empty: no key reached INT 16h')
        if got == want:
            return row.set(PASS, (f'all {len(want.split())} words as expected: the keys arrived through INT 09h (gray E0h words, Alt/Ctrl function words and the F1b words can only come from its translation)' if kind == 'words-hw'
                                  else 'a b Enter reached INT 16h (the BUF path writes the BIOS ring directly: this passes even when INT 09h is dead; that is the characterisation, not a keyboard proof)'))
        return row.set(FAIL, f'words differ: got [{got}] want [{want}]')
    p = T / f'{label}.CAD.TXT'
    got = re.sub(r'\s+', '', p.read_text(errors='replace')) if fresh(p, t0) else None
    if got is None: return row.set(FAIL, 'no CAD.TXT: the guest never reached the end of AUTOEXEC')
    row.metrics.update(outcome=got)
    if kind == 'cad-hw':
        return row.set(PASS if got == 'RESET-SEEN' else FAIL, 'Ctrl-Alt-Del sent by KEYFEED in HW mode reset the machine through INT 09h' if got == 'RESET-SEEN' else f'CAD.TXT says {got}: the chord did not reset')
    return row.set(PASS if got == 'NORESET' else FAIL, 'Ctrl-Alt-Del sent in BUF mode did not reset: the BUF path never reaches INT 09h (documented characterisation)' if got == 'NORESET' else f'CAD.TXT says {got}: BUF mode unexpectedly reset (the characterisation changed)')

def row_cad_f1test(ctx, row, m):
    if not emu_ok(ctx, row, ['tools/benchkit/F1TEST.COM', 'tools/benchkit/runcad.sh', 'build/m9b/him/rig-himem.img', 'build/m8/def-nofd.nvr']): return
    label = f'smoke-cad-{m}'
    T = ROOT / 'build' / 'benchkit' / 'test'
    out = T / f'{label}.CAD.TXT'
    stale(out); t0 = time.time()
    rc, o = bash(ctx, row, ['tools/benchkit/runcad.sh', m, label, str(MEM[m]), '70'], 300)
    row.derive = f'bash tools/benchkit/runcad.sh {m} {label} {MEM[m]} 70 (F1TEST /C injects Ctrl-Alt-Del through the 8042)'
    if not emu_ran(ctx, row, t0, m): return
    ctx.save(row, out, T / f'{label}.png')
    if not fresh(out, t0): return row.set(FAIL, 'no CAD.TXT')
    got = re.sub(r'\s+', '', out.read_text(errors='replace'))
    row.metrics.update(outcome=got)
    row.set(PASS if got == 'RESET-SEEN' else FAIL, 'F1TEST /C: Ctrl-Alt-Del injected through the 8042 reset the machine' if got == 'RESET-SEEN' else f'CAD.TXT says {got}')

def row_format(ctx, row, m, spec):
    name, secs, drv, blank, sw, total = spec
    if not emu_ok(ctx, row, ['build/m9e/' + blank, 'build/m9e/FORMAT.COM', 'build/m9e/CHKDSK.EXE', 'build/m9e/FCMP.COM', 'tools/benchkit/ATLTEST.COM', 'build/m9e/RESP.TXT', 'build/m6/a144.nvr', 'build/m6/a144b12.nvr']): return
    label = f'smoke-fmt-{m}-{name}'
    T = ROOT / 'build' / 'm9e'
    outs = [T / f'{label}.FMT.LOG', T / f'{label}.floppy.img', T / f'{label}.png']
    stale(*outs); t0 = time.time()
    rc, o = bash(ctx, row, ['tools/m9e/fmt86.sh', m, label, str(secs), drv, blank, sw], secs + 300)
    row.derive = f'bash tools/m9e/fmt86.sh {m} {label} {secs} {drv} {blank} "{sw}"; FMT.LOG lines and the floppy image read back with tools/fatput.py'
    if not emu_ran(ctx, row, t0, m): return
    ctx.save(row, outs[0], outs[2])
    if not fresh(outs[0], t0): return row.set(FAIL, 'no FMT.LOG came back')
    j = outs[0].read_text(errors='replace').replace('\r', '')
    ok_fcmp = len(re.findall(r'(?m)^FCMP OK', j))
    tot = re.search(r'([\d,]+) bytes total disk space', j)
    got_total = int(tot.group(1).replace(',', '')) if tot else 0
    row.metrics.update(fcmp_ok=ok_fcmp, total_bytes=got_total)
    bad = []
    if 'FORMAT-ERRORLEVEL-NONZERO' in j: bad.append('FORMAT returned a non-zero ERRORLEVEL')
    if got_total != total: bad.append(f'CHKDSK total {got_total} != {total} (the DOS size of this medium)')
    if ok_fcmp != 2: bad.append(f'{ok_fcmp} FCMP OK lines, expected 2 (a 20 KB and a 264 KB file written to the new disk and read back)')
    # second measurement, independent of the guest's FCMP: read the floppy image the emulator left and compare the two files byte for byte on the host
    fl = outs[1]
    if fresh(fl, t0):
        tmp = pathlib.Path(tempfile.mkdtemp())
        res = {}
        for n in ('T1.COM', 'T2.EXE'):
            r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'fatput.py'), 'get', str(fl), n, str(tmp / n)], cwd=ROOT, capture_output=True, text=True)
            res[n] = (tmp / n).read_bytes() if (tmp / n).exists() else None
        want1 = (ROOT / 'tools' / 'benchkit' / 'ATLTEST.COM').read_bytes()
        src2 = T / 'T2SRC.EXE'      # generated by fmt86.sh in this run (seeded 264,712 bytes; 2026-12-15, no file of the rig image needed)
        want2 = src2.read_bytes() if fresh(src2, t0) else None
        if want2 is None: bad.append('host read-back: build/m9e/T2SRC.EXE was not generated by fmt86.sh in this run')
        if res['T1.COM'] is None or res['T2.EXE'] is None: bad.append('host read-back: T1.COM / T2.EXE not found on the formatted floppy')
        else:
            if res['T1.COM'] != want1: bad.append('host read-back: the floppy T1.COM differs from ATLTEST.COM')
            if want2 is not None and res['T2.EXE'] != want2: bad.append('host read-back: the floppy T2.EXE differs from T2SRC.EXE')
            row.info['host_readback'] = 'T1.COM = ATLTEST.COM' + (', T2.EXE = T2SRC.EXE' if want2 is not None else ' (T2 source not found: not compared)')
    else:
        row.info['host_readback'] = 'could-not-run (no floppy image came back)'
    row.set(FAIL if bad else PASS, '; '.join(bad) if bad else f'FORMAT {drv}: {sw or "default"} -> {got_total:,} bytes, two files written and read back, FCMP OK x2')


# ---------------------------------------------------------------------------------------------------- driver
def select(a, rid):
    if a.only and not re.search(a.only, rid): return False
    if a.skip and re.search(a.skip, rid): return False
    if a.s0 and not rid.startswith('s0/'): return False
    if a.s1 and not rid.startswith('s1/'): return False
    return True

def compare_baseline(ctx, rows, base, full):
    """every count that differs from the baseline is flagged; rows missing from or new to the baseline are flagged. Only a freeze edits the baseline."""
    flagged = []
    brows = base['rows']
    for r in rows:
        if r.status == NOTRUN: continue
        if r.status == CNR:
            # UXP2 FRZ-6: a suite that printed COULD-NOT-RUN lines ran; its PASS count may drop for that reason, but its FAIL lines still count: a changed
            # number of FAIL lines is flagged and the row turns FAIL (so a could-not-run never hides a FAIL). Other could-not-run rows are not compared.
            b = brows.get(r.id)
            if b is not None and r.metrics.get('cnr') and 'failed' in b and r.metrics.get('failed') != b['failed']:
                msg = f"COUNT-CHANGED failed: baseline {b['failed']!r}, now {r.metrics.get('failed')!r}"
                r.flags.append(msg); flagged.append((r.id, msg)); r.status = FAIL; r.detail = msg + '. ' + r.detail
            continue
        b = brows.get(r.id)
        if b is None:
            if r.id.startswith('s1/build') or r.id == 's1/candidate': continue
            r.flags.append('NEW-ROW: not in the baseline'); flagged.append((r.id, 'NEW-ROW: not in the baseline'))
            if r.status == PASS: r.status, r.detail = FAIL, 'NEW-ROW (not in tools/smoke-baseline.json; re-freeze with a reason). ' + r.detail
            continue
        for k, v in b.items():
            if r.metrics.get(k) != v:
                msg = f'COUNT-CHANGED {k}: baseline {v!r}, now {r.metrics.get(k)!r}'
                r.flags.append(msg); flagged.append((r.id, msg))
                if r.status == PASS: r.status = FAIL
                r.detail = msg + '. ' + r.detail
    if full:
        have = {r.id for r in rows}
        for rid in brows:
            if rid not in have:
                flagged.append((rid, 'ROW-MISSING: in the baseline, not produced by this run'))
    return flagged

def verdict_of(rows, flagged, full, partial_reason=''):
    st = [r.status for r in rows]
    if REFUSED in st: return 'REFUSED', 3
    if FAIL in st or any('ROW-MISSING' in f[1] for f in flagged): return 'RED', 1
    if CNR in st or NOTRUN in st or not full: return 'INCOMPLETE', 2
    return 'GREEN', 0

def make_baseline(rows, old, reason, frozen=None):
    d = {'schema': 1, 'frozen': {'date': str(datetime.date.today()), 'commit': relcheck.head7(ROOT), 'dirty': False, 'reason': reason, 'by': 'python tools/smoke.py --freeze'},
         'rows': {r.id: {k: v for k, v in r.metrics.items()} for r in rows if not r.id.startswith('s1/build') and r.id != 's1/candidate'},
         'history': (old or {}).get('history', [])}
    if frozen:      # M15 final (D105 B.6): ROM identity and tool identity kept apart. 'commit' above is the tool tree; the candidate is the frozen image set S1 booted.
        d['frozen']['tool_commit'] = d['frozen']['commit']
        d['frozen']['candidate'] = {'commits': sorted({b.get('commit') for b in frozen['boards'].values()}), 'manifest': frozen.get('manifest'), 'manifest_sha256': frozen.get('manifest_sha256'),
                                    'boards': {m: {'stamp': b.get('stamp'), 'banner': b.get('banner'), 'staged': {s['name']: s['sha256'] for s in b.get('stage', [])}} for m, b in frozen['boards'].items()}}
    if old:
        ch = []
        for k, v in d['rows'].items():
            if k not in old['rows']: ch.append(f'+ {k} {v}')
            elif old['rows'][k] != v: ch.append(f'~ {k} {old["rows"][k]} -> {v}')
        for k in old['rows']:
            if k not in d['rows']: ch.append(f'- {k}')
        d['history'] = d['history'] + [{'date': old['frozen']['date'], 'commit': old['frozen']['commit'], 'reason_of_superseded_freeze': old['frozen']['reason'], 'superseded_by_commit': d['frozen']['commit'], 'changes': ch}]
    return d

def write_report(ctx, rows, verdict, code, flagged, mode):
    rd = ctx.run_dir
    cnt = {s: sum(1 for r in rows if r.status == s) for s in (PASS, FAIL, CNR, REFUSED, NOTRUN)}
    tools = {'python': sys.version.split()[0], 'nasm': (subprocess.run([r'C:\Program Files\NASM\nasm.exe', '-v'], capture_output=True, text=True).stdout.strip() if pathlib.Path(r'C:\Program Files\NASM\nasm.exe').exists() else 'missing'),
             '86box': str(EMU) if EMU.exists() else 'missing'}
    try:
        import unicorn; tools['unicorn'] = getattr(unicorn, '__version__', '?')
    except Exception: tools['unicorn'] = 'missing'
    emu = {'exe_path': str(EMU), 'product_version': None, 'exe_sha256': None}      # D121 T1-6: identity of the 86Box this run used (per-row machine and NVR hashes are in rows[].info.emulator)
    if EMU.exists():
        try:
            emu['product_version'] = subprocess.run(['powershell', '-NoProfile', '-Command', '(Get-Item -LiteralPath $env:ATLAS_EMU_EXE).VersionInfo.ProductVersion'], capture_output=True, text=True, env=dict(os.environ, ATLAS_EMU_EXE=str(EMU))).stdout.strip() or None
            emu['exe_sha256'] = sha256(EMU)
        except Exception as e: emu['error'] = str(e)
    kf = {}
    if KEYFEED_COM.exists():
        wt = KEYFEED_COM.parents[2]
        kf = {'path': str(KEYFEED_COM), 'sha256_16': sha256(KEYFEED_COM)[:16], 'worktree_head': relcheck.head7(wt),
              'worktree_status': subprocess.run(['git', '-C', str(wt), 'status', '--porcelain'], capture_output=True, text=True).stdout.strip() or 'clean',
              'merged_into_main': subprocess.run(['git', 'merge-base', '--is-ancestor', 'tool/keyfeed', 'main'], cwd=ROOT).returncode == 0}
    j = {'tool': 'tools/smoke.py (A3)', 'started': datetime.datetime.fromtimestamp(ctx.t0).isoformat(timespec='seconds'), 'seconds': round(time.time() - ctx.t0), 'commit': git('rev-parse', 'HEAD'),
         'dirty': bool(git('status', '--porcelain', '--', 'src', 'boards', 'tools', 'tests')), 'mode': mode, 'selection': {'only': ctx.a.only, 'skip': ctx.a.skip, 's0': ctx.a.s0, 's1': ctx.a.s1, 'tests_dir': ctx.a.tests_dir},
         'verdict': verdict, 'exit_code': code, 'counts': cnt, 'count_changes': flagged, 'tools_used': tools, 'emulator': emu, 'keyfeed': kf,
         'baseline': {'file': 'tools/smoke-baseline.json', 'sha256_16': sha256(BASELINE)[:16] if BASELINE.exists() else None}, 'images': {m: x.get('images') for m, x in ctx.built.items()}, 'staged_selection': {m: x.get('stage') for m, x in ctx.built.items()}, 'frozen': getattr(ctx, 'frozen', None), 'rows': [r.j() for r in rows]}      # F-SMOKE-1: the path and sha256 of every image the run booted
    (rd / 'report.json').write_text(json.dumps(j, indent=1), encoding='utf-8')
    L = [f'# Smoke report: {verdict}  ({mode})', '',
         f"Commit `{relcheck.head7(ROOT)}`{' (DIRTY tree)' if j['dirty'] else ''}, started {j['started']}, {j['seconds']} s. Exit code {code}.",
         f"**pass {cnt[PASS]} / fail {cnt[FAIL]} / could-not-run {cnt[CNR]} / refused {cnt[REFUSED]} / not selected {cnt[NOTRUN]}**: kept separate; a could-not-run or not-selected row never contributes to green.", '']
    for title, st in (('FAIL', FAIL), ('REFUSED (empty population, or an input that failed verification)', REFUSED), ('COULD-NOT-RUN', CNR), ('NOT SELECTED', NOTRUN)):
        rs = [r for r in rows if r.status == st]
        if rs:
            L += [f'## {title}', ''] + [f'- `{r.id}`: {r.detail}' for r in rs] + ['']
    if flagged:
        L += ['## Count changes and population changes vs tools/smoke-baseline.json', ''] + [f'- `{i}`: {m}' for i, m in flagged] + ['']
    L += ['## PASS', ''] + [f'- `{r.id}`: {r.detail}  _({r.seconds:.0f} s)_' for r in rows if r.status == PASS] + ['']
    L += ['## Counts and how they were derived', '', '| row | metrics | derive |', '|---|---|---|'] + [f"| `{r.id}` | {json.dumps(r.metrics)} | `{r.derive}` |" for r in rows if r.metrics]
    L += ['', '## Tools', '', f'`{json.dumps(tools)}`', '', f'KEYFEED (read-only, branch tool/keyfeed): `{json.dumps(kf)}`']
    (rd / 'report.md').write_text('\n'.join(L) + '\n', encoding='utf-8')

EPILOG = '''Exit codes: 0 GREEN (full run, every row PASS, baseline equal); 1 RED (a FAIL row, or a count or population changed); 2 INCOMPLETE (a COULD-NOT-RUN row, or a partial
selection, and no FAIL); 3 REFUSED (empty population, or an input that failed verification; also a refused --freeze). A COULD-NOT-RUN row is never green.
Reports: results/smoke/<date>-<hash>[-selection]/report.md (verdict on its first line), report.json, logs/. The same exit codes: tools/smoke.sh, tools/smoke.ps1, docs/A3.md.'''

def build_parser():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0], formatter_class=argparse.RawDescriptionHelpFormatter, epilog=EPILOG)
    ap.add_argument('--s0', action='store_true', help='S0 only (Unicorn suites and lint_bda). A partial run: exits 2 even when every row passes')
    ap.add_argument('--s1', action='store_true', help='S1 only (86Box rows)')
    ap.add_argument('--only', help='run rows whose id matches this regex (see --list)')
    ap.add_argument('--skip', help='skip rows whose id matches this regex')
    ap.add_argument('--list', action='store_true', help='print the row ids and exit 0')
    ap.add_argument('--freeze', action='store_true', help='rewrite tools/smoke-baseline.json; needs --reason, a clean tree and a full run with every row PASS (otherwise REFUSED, exit 3)')
    ap.add_argument('--reason', help='why the baseline is being re-frozen (recorded in the baseline history)')
    ap.add_argument('--red', help='comma list of -D switches, e.g. NO_F1_KEYPAD or BUG_SMOKE_DEAD09')
    ap.add_argument('--expect-red', action='store_true', help='with --red or --rtc-defeat: exit 0 only if the run turned RED with at least one FAIL row')
    ap.add_argument('--rtc-defeat', choices=sorted(RTC_DEFEAT), help='M17 RED demonstration: defeat time_sync in the s1/rtc rows (omit: no line; local: time_sync = local; dup: disabled then local); never with --freeze')
    ap.add_argument('--tests-dir', help='run the suites in this directory instead of tests/ (fixtures)')
    ap.add_argument('--baseline', help='compare with this baseline file instead of tools/smoke-baseline.json')
    ap.add_argument('--selftest', action='store_true', help='run the harness self-test, no emulator')
    ap.add_argument('--out-dir', help='write the report folder under this directory')
    ap.add_argument('--image-dir', action='append', default=[], help='M15 SMOKEFIX frozen-image mode: a pre-built image directory (one per board, e.g. <private work folder>); S1 boots it WITHOUT rebuilding')
    ap.add_argument('--manifest', help='the sha256 list every --image-dir file is verified against before any row runs (e.g. <private work folder>)')
    return ap

def freeze_refused(verdict):
    """UX-T-02: a --freeze whose run was not every-row-PASS is REFUSED (exit 3), and the verdict word says so too."""
    return 'REFUSED', 3, f'REFUSED: --freeze writes a baseline only from a run where every row is PASS; this run was {verdict}, so {rel(BASELINE)} is unchanged.'

def no_image_reason(R):
    """UX-T-05: the reason of an S1 row that did not run because a build row is not PASS (in frozen-image mode nothing is built, so "did not build" would mislead)."""
    m = next(m for m in BOARD if R[f's1/build/{m}'].status != PASS)
    return f'no image under test: s1/build/{m} is {R[f"s1/build/{m}"].status}, see its entry in this report'

def verdict_reason(verdict, rows, flagged, full, cnt):
    """UX-T-07: the reason printed after the verdict word."""
    if verdict == 'RED':
        f = next((r.id for r in rows if r.status == FAIL), None)
        return f'first FAIL: {f}' if f else 'ROW-MISSING: ' + next((i for i, m in flagged if 'ROW-MISSING' in m), '?')
    if verdict == 'REFUSED':
        f = next((r.id for r in rows if r.status == REFUSED), None)
        return f'first REFUSED: {f}' if f else '--freeze refused'
    if verdict == 'INCOMPLETE':
        why = ([f'{cnt[CNR]} COULD-NOT-RUN row(s)'] if cnt[CNR] else []) + ([] if full else ['partial selection: this cannot be GREEN'])
        return '; '.join(why or [f'{len(flagged)} flagged change(s)'])
    return ''

def main(argv=None):
    a = build_parser().parse_args(argv)
    if (a.image_dir or a.manifest) and not (a.image_dir and a.manifest):
        print('REFUSED: --image-dir and --manifest go together (frozen images are never booted unverified)'); return 3
    if a.image_dir and a.freeze:
        # M15 final (D105 B.6, the owner 2026-10-17): the baseline is derived from the exact frozen RELEASE images. A frozen set may be frozen from only when every board's manifest is
        # mode release and all name one commit; a development or fallback set still never feeds --freeze. The baseline then names the candidate commit and its images.
        why = []
        for d in map(pathlib.Path, a.image_dir):
            mans = sorted(d.glob('*.manifest.json')) if d.is_dir() else []
            try: man = json.loads(mans[0].read_text(encoding='utf-8')) if len(mans) == 1 else {}
            except Exception: man = {}
            if man.get('mode') != 'release': why.append(f'{d.name}: manifest mode {man.get("mode")!r}, not release')
        if why:
            print('REFUSED: --freeze with --image-dir takes only a frozen RELEASE set (' + '; '.join(why) + ')'); return 3
    if a.selftest:
        import smoke_selftest
        return smoke_selftest.run(sys.modules[__name__])
    if a.freeze and (not a.reason or a.only or a.skip or a.s0 or a.s1 or a.red or a.tests_dir or a.rtc_defeat):
        print('REFUSED: --freeze needs --reason "why" and a FULL run (no --only/--skip/--s0/--s1/--red/--tests-dir/--rtc-defeat)'); return 3
    if a.tests_dir: a.s0 = True                     # fixture suites are an S0 matter
    global BASELINE
    if a.baseline: BASELINE = pathlib.Path(a.baseline)
    ctx = Ctx(a)
    tdir, suites = s0_rows(ctx)
    ids = [f's0/{p.stem}' for p in suites] + row_ids()
    ctx.rows_by_id = {rid: Row(rid, rid.split('/')[0]) for rid in ids}
    if a.list:
        print('\n'.join(ids)); print(f'# {len(ids)} rows ({len([i for i in ids if i.startswith("s0/")])} S0, {len([i for i in ids if i.startswith("s1/")])} S1)'); return 0
    head = relcheck.head7(ROOT) or 'nogit'
    dirty = bool(git('status', '--porcelain', '--', 'src', 'boards', 'tools', 'tests'))
    mode = ('RED ' + a.red if a.red else 'normal') + (' FROZEN-IMAGES ' + ' + '.join(pathlib.Path(x).name for x in a.image_dir) if a.image_dir else '') + (' RTC-DEFEAT ' + a.rtc_defeat if a.rtc_defeat else '')
    if a.freeze and dirty:
        print('REFUSED: --freeze needs a clean tree (commit first; the baseline names the commit it was measured on)'); return 3
    stamp = f'{datetime.date.today()}-{head}{"-dirty" if dirty else ""}' + (f'-RED-{a.red.replace(",", "+")}' if a.red else '') + ('-frozen' if a.image_dir else '') + (f'-RTCDEFEAT-{a.rtc_defeat}' if a.rtc_defeat else '') + ('-selection' if (a.only or a.skip or a.s0 or a.s1) else '')
    base_dir = pathlib.Path(a.out_dir) if a.out_dir else ROOT / 'results' / 'smoke'
    rd = base_dir / stamp; n = 2
    while rd.exists(): rd = base_dir / f'{stamp}-{n}'; n += 1
    rd.mkdir(parents=True); ctx.run_dir = rd
    print(f'smoke: {mode}; report -> {rel(rd)}')
    sel = {rid: select(a, rid) for rid in ids}
    full = all(sel.values()) and not a.tests_dir
    def more(rid):      # UX-T-06: the first line (cut, unchanged) is followed, for a row that is not PASS, by its full reason and its log on lines indented by four spaces
        r = ctx.rows_by_id[rid]
        if r.status == PASS: return
        print(f'    {r.detail}')
        lp = ctx.run_dir / 'logs' / (rid.replace('/', '__') + '.log')
        if lp.is_file(): print(f'    log: {rel(lp)}')
    # ---- empty population: no suites at all is a refusal of the whole S0 layer
    if not suites and (a.tests_dir or not a.s1):
        pop = Row('s0/suites', 's0', f'glob {rel(tdir)}/test_*.py'); pop.set(REFUSED, f'no test_*.py found in {rel(tdir)}: an empty population is a refusal, not a pass')
        ctx.rows_by_id['s0/suites'] = pop
        ids.insert(0, 's0/suites'); sel['s0/suites'] = True
    # ---- S0
    for p in suites:
        rid = f's0/{p.stem}'
        if sel[rid]:
            print(f'  {rid} ...', end='', flush=True); run_suite(ctx, ctx.rows_by_id[rid], p); print(f' {ctx.rows_by_id[rid].status} {ctx.rows_by_id[rid].detail[:80]}'); more(rid)
    if sel.get('s0/lint_bda'):
        print('  s0/lint_bda ...', end='', flush=True); run_lint(ctx, ctx.rows_by_id['s0/lint_bda']); print(f' {ctx.rows_by_id["s0/lint_bda"].status} {ctx.rows_by_id["s0/lint_bda"].detail[:80]}'); more('s0/lint_bda')
    # ---- S1
    s1 = [i for i in ids if i.startswith('s1/') and sel[i]]
    if s1:
        need_build = [i for i in s1 if not i.startswith('s1/build')]
        try:
            if need_build or any(i.startswith('s1/build') for i in s1):
                build_boards(ctx)
            R = ctx.rows_by_id
            def go(rid, fn, *args):
                if not sel[rid]: return
                print(f'  {rid} ...', end='', flush=True)
                if any(R[f's1/build/{m}'].status != PASS for m in BOARD):
                    R[rid].set(CNR if rid != 's1/candidate' else FAIL, no_image_reason(R))
                else:
                    fn(ctx, R[rid], *args)
                    if R[rid].status == CNR and 'exited by itself' in R[rid].detail:
                        # one retry: 86Box has been seen to exit on its own once in a long run (instrument failure, not a BIOS verdict); the retry is recorded, and a second exit stays COULD-NOT-RUN
                        first = R[rid].detail
                        R[rid].status, R[rid].detail, R[rid].metrics, R[rid].artifacts = NOTRUN, '', {}, []
                        fn(ctx, R[rid], *args)
                        R[rid].info['retried'] = 'first attempt: ' + first
                if R[rid].info.get('staged'):          # M15 SMOKEFIX: the staged hash is part of every S1 row's evidence (report.json info.staged has the full values)
                    R[rid].detail += ' [staged ' + ', '.join(f"{k}={v['sha256'][:16] if v['sha256'] else 'MISSING'}" for k, v in R[rid].info['staged'].items()) + ']'
                print(f' {R[rid].status} {R[rid].detail[:90]}'); more(rid)
            go('s1/candidate', row_candidate)
            for m in BOARD:
                for k in RTC_KINDS: go(f's1/rtc/{m}/{k}', row_rtc, m, k)
            for spec in BOOT: go(f's1/boot/{spec[0]}', row_boot, spec)
            for m in BOARD:
                go(f's1/himem-high-mem/{m}', row_mem, m); go(f's1/edit/{m}', row_edit, m); go(f's1/win-s/{m}', row_wins, m)
                for mode_ in ('plain', 'himem'): go(f's1/atltest/{m}/{mode_}', row_atltest, m, mode_)
                for mode_ in ('plain', 'himem'): go(f's1/f1test/{m}/{mode_}', row_f1test, m, mode_)
            for m in BOARD:
                for k, nm in (('words-hw', 'hw-words'), ('cad-hw', 'hw-cad'), ('words-buf', 'buf-words-bypass'), ('cad-buf', 'buf-cad-bypass')): go(f's1/a4/{m}/{nm}', row_a4, m, k)
                go(f's1/cad-f1test/{m}', row_cad_f1test, m)
            for m in BOARD:
                for f in FORMATS: go(f's1/format/{m}/{f[0]}', row_format, m, f)
        finally:
            if a.red and not a.image_dir:               # leave build/ holding the clean candidates, never a RED image (frozen mode never built anything)
                env = dict(os.environ); env['ATLAS_NASM_DEFS'] = ''
                for b in BOARD.values(): subprocess.run([sys.executable, str(ROOT / 'tools' / 'build.py'), b], cwd=ROOT, capture_output=True, env=env)
    rows = [ctx.rows_by_id[i] for i in ids]
    for r in rows:
        if not sel[r.id]: r.status = NOTRUN; r.detail = 'not selected'
    # ---- baseline
    flagged = []
    base = json.loads(BASELINE.read_text()) if BASELINE.exists() else None
    if base and not a.freeze:
        flagged = compare_baseline(ctx, rows, base, full)
    elif not base and not a.freeze and not a.tests_dir:
        flagged = [('baseline', 'COULD-NOT-RUN: tools/smoke-baseline.json does not exist; run --freeze --reason "..." on a clean tree')]
    verdict, code = verdict_of(rows, [f for f in flagged if 'ROW-MISSING' in f[1]], full)
    if flagged and verdict == 'GREEN': verdict, code = 'INCOMPLETE', 2
    cnt = {s: sum(1 for r in rows if r.status == s) for s in (PASS, FAIL, CNR, REFUSED, NOTRUN)}
    why = verdict_reason(verdict, rows, flagged, full, cnt)
    if a.freeze:
        if not all(r.status == PASS for r in rows):
            why = f'--freeze refused; the run was {verdict}' + (f' ({why})' if why else '')
            verdict, code, msg = freeze_refused(verdict); print(msg)
        else:
            BASELINE.write_text(json.dumps(make_baseline(rows, base, a.reason, getattr(ctx, 'frozen', None) if a.image_dir else None), indent=1) + '\n', encoding='utf-8')
            verdict, code, why = 'GREEN', 0, ''
            print(f'baseline frozen -> {rel(BASELINE)} ({len(rows)} rows), reason: {a.reason}')
    write_report(ctx, rows, verdict, code, flagged, mode)
    notpass = [r for r in rows if r.status in (FAIL, REFUSED, CNR)]
    if notpass:         # UX-T-06: one line per row that is not PASS (indented "   - ": tools/smoke-red-demo.sh does not grep these)
        print('\nNot PASS:'); print('\n'.join(f'   - {r.id}: {r.status}' for r in notpass))
    print(f'\nVERDICT {verdict}' + (f' ({why})' if why else '') + f': pass {cnt[PASS]}, fail {cnt[FAIL]}, could-not-run {cnt[CNR]}, refused {cnt[REFUSED]}, not selected {cnt[NOTRUN]}; {len(flagged)} flagged change(s); {round(time.time() - ctx.t0)} s; report {rel(rd)}/report.md')
    if a.expect_red:
        ok = verdict == 'RED' and cnt[FAIL] >= 1
        print('EXPECT-RED:', 'the RED build turned the run red (harness can fail): OK' if ok else 'the RED build did NOT turn the run red: the harness is blind to this switch')
        return 0 if ok else 1
    return code

if __name__ == '__main__':
    sys.exit(main())
