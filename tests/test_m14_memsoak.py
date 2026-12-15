#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""M14 MEMSOAK tests (tools/memsoak/memsoak.asm).  Every load-bearing check is driven both ways: the normal build must report PASS, the -DBUG_MS_FLIP build must report FAIL at the
right address; an XMS driver must make it REFUSE, none must not.  Labels: PASS / FAIL / COULD-NOT-RUN are kept apart; a could-not-run is never counted as a pass (exit 2).
  A1  both builds assemble cleanly (NASM 3.02, cpu 286), SPDX header, no em dash, the .COM size is bounded (the buffers are bss, not in the file)
  A2  RED partner at the assembler level: the bug build is a different, slightly larger binary (the flip code is only in it)
  E1  86Box: normal build, 2 MB extended memory, 2 passes: result=PASS, fails=0, ERRORLEVEL 0, bytes = passes * phases * ext, secs within the budget, line framed as specified
  E2  86Box: BUG_MS_FLIP build: result=FAIL, fails=1, addr=108000 exp=5555 got=5455 xor=0100, ERRORLEVEL 1
  E3  86Box: HIMEM loaded (XMS present): result=REFUSED, ERRORLEVEL 3, passes=0; the outfile is APPENDED to (a pre-seeded line survives)
  E4  86Box: a bad command line: ERRORLEVEL 9, nothing written to the outfile
  T   timing: emulator seconds per 2 MB pass (MEASURED in 86Box), and the INFERRED iron range (NOT MEASURED on iron)
The E rows need 86Box and the images from tools/build.py boards/86box-neat (plus build/m8/def-nofd.nvr and build/m9b/him/rig-himem.img, as the other 86Box rows);
without them they are COULD-NOT-RUN.  Set MEMSOAK_NO_EMU=1 to skip them on purpose.  tools/memsoak/run86.sh takes <private work folder> (the m14 tree's 86box.lock until 2026-10-25) while 86Box runs.
Since 2026-10-21 (D120) the two build/ inputs, when absent here, are copied from the main worktree <repo> (read only there; a NOTE line names
each with its sha256), so the E rows run in a fresh tree too: about 8 minutes of 86Box.  They are COULD-NOT-RUN only when the main tree lacks them as well.
Usage: python tests/test_m14_memsoak.py"""
import sys, os, re, subprocess, pathlib, shutil

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import toolpaths

SRC = ROOT / 'tools' / 'memsoak' / 'memsoak.asm'
OUT = ROOT / 'build' / 'memsoak'
NORMAL = OUT / 'MEMSOAK.COM'
BUGBLD = OUT / 'MEMSOAK_BUG.COM'
VMKB = 3072                    # 86Box ami286 memory: 1 MB + 2 MB extended = the PB686's 2 MB at 100000h-2FFFFFh
EXT = VMKB - 1024
RES = {'pass': 0, 'fail': 0, 'cnr': 0}


def check(cid, title, ok, detail=''):
    RES['pass' if ok else 'fail'] += 1
    print('%s %-3s %s%s' % ('PASS' if ok else 'FAIL', cid, title, '' if ok else '  -- ' + str(detail)[:400]))


def cnr(cid, title, why):
    RES['cnr'] += 1
    print('COULD-NOT-RUN %-3s %s  -- %s' % (cid, title, why))


def nasm(defs, out):
    r = subprocess.run([toolpaths.nasm(), '-f', 'bin', *defs, str(SRC), '-o', str(out)], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


# ---------------------------------------------------------------- A
OUT.mkdir(parents=True, exist_ok=True)
if not pathlib.Path(toolpaths.nasm()).is_file():
    cnr('A1', 'assemble', 'NASM not found at ' + toolpaths.nasm())
    sys.exit(2)
rc1, o1 = nasm([], NORMAL)
rc2, o2 = nasm(['-DBUG_MS_FLIP'], BUGBLD)
text = SRC.read_text(encoding='utf-8')
size, bsize = NORMAL.stat().st_size, BUGBLD.stat().st_size
check('A1', 'both builds assemble with no output (NASM 3.02), SPDX header, no em dash, .COM %d B and bug build %d B both within 1..3000' % (size, bsize),
      rc1 == 0 and rc2 == 0 and not o1.strip() and not o2.strip() and text.startswith('; SPDX-License-Identifier: MIT') and '\u2014' not in text and 'cpu 286' in text
      and 0 < size <= 3000 and 0 < bsize <= 3000, (o1, o2))
a, b = NORMAL.read_bytes(), BUGBLD.read_bytes()
check('A2', 'RED partner: the bug build is a different, slightly larger binary (%+d B)' % (bsize - size), a != b and 10 <= bsize - size <= 60)
m = re.search(r'^NPHASE\s+equ\s+(\d+)', text, re.M)
NPHASE = int(m.group(1)) if m else 0
check('A3', 'NPHASE derived from the source (%d)' % NPHASE, NPHASE > 0)


# ---------------------------------------------------------------- E
def bash():
    for c in (os.environ.get('SMOKE_BASH'), r'C:\Program Files\Git\usr\bin\bash.exe', r'C:\Program Files\Git\bin\bash.exe'):
        if c and pathlib.Path(c).exists():
            return c
    return shutil.which('bash')


MAIN = pathlib.Path('<repo>')      # the main worktree: read only, as tools/c1/e2e.py reads the same two rig inputs from it
RIG_INPUTS = ('build/m8/def-nofd.nvr', 'build/m9b/him/rig-himem.img')


def fetch_rig_inputs():
    """2026-10-21 (D120): the two inputs are untracked, so a fresh tree or a loop copy never had them and E1-E4 were COULD-NOT-RUN for good. A missing one is copied
    from MAIN into this tree's build/ (never written in MAIN) and named with its sha256, so the run says which file it used. Not found there either: COULD-NOT-RUN."""
    import hashlib
    for rel in RIG_INPUTS:
        dst, src = ROOT / rel, MAIN / rel
        if dst.exists() or not src.is_file() or dst.resolve() == src.resolve():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        print('NOTE rig input %s copied from %s (sha256 %s)' % (rel, src, hashlib.sha256(dst.read_bytes()).hexdigest()))


def emu_ready():
    if os.environ.get('MEMSOAK_NO_EMU'):
        return 'MEMSOAK_NO_EMU is set'
    fetch_rig_inputs()
    miss = [p for p in (toolpaths.emu86(), str(ROOT / 'build' / 'm8' / 'def-nofd.nvr'), str(ROOT / 'build' / 'm9b' / 'him' / 'rig-himem.img'), bash() or 'git bash') if not pathlib.Path(p).exists()]
    if not (ROOT / 'build' / '86box-neat' / 'AMIC206.BIN').exists():
        r = subprocess.run([sys.executable, 'tools/build.py', 'boards/86box-neat'], cwd=ROOT, capture_output=True, text=True)
        if r.returncode:
            miss.append('build/86box-neat/AMIC206.BIN (tools/build.py failed)')
    return ('missing: ' + ', '.join(miss)) if miss else ''


def vm(label, com, args, vm_secs, him=0, preseed=False):
    """(outfile lines, errorlevel text) or None when the run did not complete (COULD-NOT-RUN)"""
    for ext in ('MSR', 'EL', 'DONE'):
        (OUT / f'{label}.{ext}').unlink(missing_ok=True)
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    if preseed:
        env['MEMSOAK_PRESEED'] = '1'
    r = subprocess.run([bash(), 'tools/memsoak/run86.sh', label, str(VMKB), str(vm_secs), str(him), str(com), *args], cwd=ROOT, capture_output=True, text=True,
                       encoding='utf-8', errors='replace', env=env, timeout=vm_secs + 600)
    if 'COULD-NOT-RUN' in r.stdout:
        return None

    def rd(e):
        p = OUT / f'{label}.{e}'
        return p.read_text(errors='replace') if p.exists() else ''
    if 'DONE' not in rd('DONE'):
        return None          # the guest never reached the end of AUTOEXEC.BAT
    return rd('MSR').replace('\r', '').splitlines(), rd('EL').strip()


# D231 item 5: run86.sh must work when bash inherits a Windows PATH without Git's /usr/bin (the premerge is started from PowerShell).  P1 runs its preflight
# with exactly such a PATH (this PATH minus every Git usr\bin and mingw64\bin entry); RED: with MEMSOAK_BUG=nopath the same run must name a missing command.
def preflight(bug=None):
    keep = [d for d in os.environ.get('PATH', '').split(os.pathsep) if not re.search(r'[\\/]Git[\\/](usr[\\/]bin|mingw64[\\/]bin)[\\/]?$', d, re.I)]
    env = dict(os.environ, PATH=os.pathsep.join(keep), MEMSOAK_PREFLIGHT_ONLY='1')
    env.pop('MEMSOAK_BUG', None)
    if bug: env['MEMSOAK_BUG'] = bug
    r = subprocess.run([bash(), 'tools/memsoak/run86.sh', 'preflight', '2048', '1', '0', 'NONE'], cwd=ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace', env=env, timeout=120)
    return r.returncode, (r.stdout + r.stderr).strip()
rc, out = preflight()
check('P1', 'run86.sh preflight passes with a Windows PATH that lacks Git usr/bin (as under the PowerShell-started premerge)', rc == 0 and 'preflight ok' in out, '%d %s' % (rc, out[-160:]))
rc, out = preflight('nopath')
check('P1R', 'RED: the same run with the PATH line skipped (MEMSOAK_BUG=nopath) refuses before the lock, naming a missing command', rc == 2 and 'not found on PATH' in out, '%d %s' % (rc, out[-160:]))


LINE = re.compile(r'^MEMSOAK v1 date=(\d{4}-\d\d-\d\d) time=(\d\d:\d\d:\d\d) ext=(\d+) passes=(\d+) secs=(\d+) bytes=(\d+) fails=(\d+) result=(PASS|FAIL|ERROR|REFUSED|INCOMPLETE)$')
why = emu_ready()
timing = None
if why:
    for cid in ('E1', 'E2', 'E3', 'E4', 'T'):
        cnr(cid, '86Box row', why)
else:
    BUDGET = 110
    r = vm('e1', NORMAL, [str(BUDGET)], BUDGET + 95)
    if r is None:
        cnr('E1', 'normal build', 'the guest did not finish, or the 86box.lock was held by another session')
    else:
        lines, el = r
        mm = LINE.match(lines[0]) if lines else None
        ok = bool(mm) and len(lines) == 1
        if mm:
            ext, passes, secs, byt, fl, res = int(mm[3]), int(mm[4]), int(mm[5]), int(mm[6]), int(mm[7]), mm[8]
            ok = ok and ext == EXT and res == 'PASS' and fl == 0 and el == 'EL=0' and passes >= 2 and byt == passes * NPHASE * ext * 1024 and secs <= BUDGET
            timing = (passes, secs)
        check('E1', 'normal build: ext=%d, >= 2 passes, PASS, fails=0, EL=0, bytes = passes*phases*ext, secs <= budget' % EXT, ok, (lines, el))
    r = vm('e2', BUGBLD, ['15'], 110)
    if r is None:
        cnr('E2', 'bug build', 'the guest did not finish')
    else:
        lines, el = r
        mm = LINE.match(lines[0]) if lines else None
        ok = bool(mm) and mm[8] == 'FAIL' and mm[7] == '1' and el == 'EL=1' and len(lines) == 2 and lines[1].startswith('MEMSOAK v1 FAIL addr=108000 exp=5555 got=5455 xor=0100 pass=1 phase=0')
        check('E2', 'bug build: FAIL, fails=1, addr=108000 exp=5555 got=5455 xor=0100, EL=1', ok, (lines, el))
    r = vm('e3', NORMAL, ['10'], 85, him=1, preseed=True)
    if r is None:
        cnr('E3', 'refused with HIMEM', 'the guest did not finish')
    else:
        lines, el = r
        mm = re.search(r'MEMSOAK v1 date=\S+ time=\S+ ext=\d+ passes=0 secs=0 bytes=0 fails=0 result=REFUSED', '\n'.join(lines))
        check('E3', 'XMS present: REFUSED, passes=0, EL=3, outfile appended (pre-seeded line kept)', bool(mm) and el == 'EL=3' and lines[:1] == ['PRESEED LINE'], (lines, el))
    r = vm('e4', NORMAL, ['abc'], 85)
    if r is None:
        cnr('E4', 'usage error', 'the guest did not finish')
    else:
        lines, el = r
        check('E4', 'bad command line: EL=9 and nothing appended to the outfile', el == 'EL=9' and not lines, (lines, el))
    # ---- T
    if timing is None:
        cnr('T', 'timing', 'E1 did not complete')
    else:
        passes, secs = timing
        print('MEASURED  86Box (ami286 / NEAT model, %d KB VM, 2 MB extended): %d passes in %d s = %.1f s per 2 MB pass (%d phases, each writes and reads all 2 MB)' % (VMKB, passes, secs, secs / passes, NPHASE))
        words = EXT * 512
        # clock model, words per phase: INT 87h move W 5 + fill 3 + move R 5 + REPE SCASW 9 = 22; the address phase fills and compares by loop (~16 + ~12 instead of 3 + 9)
        cyc = (NPHASE - 1) * 22 * words + 38 * words
        lo, hi = cyc / 12e6, cyc / 8e6 * 1.5
        print('INFERRED  iron (NOT MEASURED): clock-count model, %.0f clocks per word per pass => %.0f s (12 MHz, zero wait) to %.0f s (8 MHz, 50 %% memory stall) per 2 MB pass; '
              'a guess, not a measurement, and the emulator figure is not cycle-accurate' % (cyc / words, lo, hi))
        print('          so the default 420 s budget holds about %d..%d passes; pass 1 stops at the next phase boundary once the budget is gone, so a slower iron cannot run past about budget + one phase'
              % (int(420 // hi), int(420 // lo)))

print('RESULT: %d PASS, %d FAIL, %d COULD-NOT-RUN' % (RES['pass'], RES['fail'], RES['cnr']))
sys.exit(1 if RES['fail'] else (2 if RES['cnr'] else 0))
