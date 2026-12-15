#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Build the STAGING copy of the M12 unattended-run CF card (own code).  Nothing here touches a physical card, a COM port or a programmer.

  python tools/benchkit/mkcard.py [--out build/benchkit/M12-CARD] [--rom-image PATH] [--board PB686] [--scale 1.5] [--no-lint]

Reads the card sources (tools/benchkit/card/ and tools/benchkit/card/m12/), the plan (tools/benchkit/m12plan.py) and the assembler sources, and writes
  <out>/                       the folder the owner copies onto the card (generated: not committed)
  <out>/../M12-EXPECTED.json   what the host (tools/bench/bench-host.py) must find: kit id, plan, ROM CRC-32, CRC-32 of every executable and script staged
Every .BAT / .KEY / CONFIG.SYS written is checked by tools/benchkit/lintbat.py first; a lint error stops the build.
--rom-image is the COMBINED 64 KB image of the candidate being burned; it is a PARAMETER (the M12 candidate does not exist yet).  Without it the card
still builds, the card-side ROM identity check is COULD-NOT-RUN and the host refuses to call the ROM identity a pass.
"""
import argparse, json, os, pathlib, re, shutil, stat, subprocess, sys, zlib, datetime

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
import m12plan as P
import lintbat
import cardmanifest

NASM = r'C:\Program Files\NASM\nasm.exe'
CARD = HERE / 'card'
M12 = CARD / 'm12'
KIT_EXT = ('.BAT', '.COM', '.SYS', '.KEY', '.SCR', '.TXT')       # hashed on the card at every boot: every executable and script; .TXT only for the files RUNALL reads (HUMAN.TXT)
# programs built from the assembler sources next to this file (nasm); name -> source
ASM = {'ATLTEST.COM': 'atltest.asm', 'F1TEST.COM': 'f1test.asm', 'FPUID.COM': 'fpuid.asm', 'FDTEST.COM': 'fdtest.asm', 'BK.COM': 'bk.asm',
       'KEYFEED.COM': '../keyfeed/keyfeed.asm', 'FDCVER.COM': 'fdcver.asm',
       'KBCPROBE.COM': 'kbcprobe.asm', 'WDREAD.COM': 'wdread.asm', 'HANDOFF.COM': 'handoff.asm',
       'MEMSOAK2.COM': '../memsoak/memsoak2.asm'}     # M15 K2: MEMSOAK v2 (tools/memsoak/README-v2.md): RUNALL step MSQ runs only the pinned QUICK line; \SOAK.BAT holds the SOAK line, never run by RUNALL
# M17 B3-11: HANDOFF, the A1 hand-off state auditor (tools/benchkit/handoff.asm, tests/test_m17_handoff.py, docs/M17-B3-11-AUDITOR.md), run by hand from a bare DOS boot, never by RUNALL
# M17 T-02: WDREAD, the read-only whole-drive INT 13h reader for the WD AC280 session (tools/benchkit/wdread.asm, tests/test_m17_wdread.py), run by hand, never by RUNALL
# M13: FDCVER, the FDC VERSION probe of the M13 bench sheet (run by hand, not by RUNALL); M15 K2: KBCPROBE, the 8042 command-discovery tool (docs/M15-KBCPROBE.md), run by hand, never by RUNALL
# D61: DEMO4D is deferred (its binary was built with WSL GNU as/ld, no reproducible NASM build): no binary is ever staged; the manifest lists it in category C.
DEFERRED = {'\\DEMO4D.COM': P.DEFER_HYP}
ANY_NASM = ['NASM version 3.02']


RO_FIX = True    # M15: tests turn this off to show the RED (a read-only staged tree is then refused by Windows with WinError 5)


def _ro_retry(func, path, exc):
    """rmtree error handler: Windows refuses to delete a file or REMOVE A DIRECTORY that carries the read-only attribute (WinError 5). Clear the attribute on that
    one path and retry once. The attribute is not set by any kit tool (no chmod/attrib in the repo); on the owner's PC folders gain it from outside (seen on src, tools,
    docs, build). Only the OLD tree being deleted is touched; the produced card is written fresh and nothing here changes its attributes."""
    if not RO_FIX or not isinstance(exc, PermissionError):
        raise exc
    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    func(path)


def rmtree_rw(path):
    """shutil.rmtree that also removes read-only files AND directories (M15)."""
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=_ro_retry)
    else:
        shutil.rmtree(path, onerror=lambda f, p, ei: _ro_retry(f, p, ei[1]))


def git(*a):
    try:
        return subprocess.run(['git', '-C', str(ROOT)] + list(a), capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        return ''


def kit_identity():
    sys.path.insert(0, str(ROOT / 'tools')); import relcheck      # D248: the one stamp-width helper
    commit = relcheck.head7(ROOT) or 'nogit00'
    dirty = bool(git('status', '--porcelain', '--', 'tools/benchkit', 'tools/bench', 'tools/keyfeed', 'tools/memsoak'))
    return commit, dirty, 'K%d-%s%s' % (P.SCHEMA, commit, 'x' if dirty else '')


def crlf(lines):
    text = '\r\n'.join(lines) + '\r\n'
    text.encode('ascii')
    return text.encode('ascii')


def norm_text(b):
    t = b.decode('ascii').replace('\r\n', '\n').replace('\r', '\n')
    return t.replace('\n', '\r\n').encode('ascii')


def missing_tools(manifest):
    """M15 K2: every program in ASM must be in category A of the manifest; a kit (or an expected list) without one of them is refused, never staged quietly short."""
    have = {p.upper() for p in manifest.get('A', {})}
    return sorted(n for n in ASM if '\\' + n.upper() not in have)


def soak_bat():
    """M15 (M15Q-30 YES, D80): the SOAK session, outside K2/RUNALL and the 600 s watchdog; run by hand from the plain-DOS prompt on the owner's word. RUNALL never calls it."""
    return ['@ECHO OFF', 'REM SOAK.BAT: MEMSOAK v2 SOAK, its own session (bench sheet section 6). Never called by RUNALL or AUTOEXEC.',
            'REM Start it from plain DOS (boot choice 1, countdown cancelled). No record line in C:\\MSSOAK.TXT is not a pass.',
            'IF "%CONFIG%"=="HIMEM" GOTO WRONGCF', P.MEMSOAK_SOAK, 'ECHO SOAK finished: read C:\\MSSOAK.TXT', 'GOTO END',
            ':WRONGCF', 'ECHO SOAK must start from boot choice 1 (plain DOS, no XMS driver).', ':END']


def nasm_version():
    """`nasm -v` of the NASM 3.02 at the full path in NASM (never PATH).  Anything but 3.02, or a missing file, stops the build (RULING NEEDED): no other assembler is allowed (D61)."""
    if not pathlib.Path(NASM).exists():
        raise SystemExit('RULING NEEDED: %s does not exist; no other assembler may be used' % NASM)
    v = subprocess.run([NASM, '-v'], capture_output=True, text=True).stdout.strip().splitlines()[0]
    if cardmanifest.NASM_REQUIRED not in v:
        raise SystemExit('RULING NEEDED: %s -v says %r, not NASM version 3.02' % (NASM, v))
    return v


def build_com(name, src, objdir, nasm_v, log):
    out = objdir / name
    s = (HERE / src).resolve()
    cmd = [NASM, '-f', 'bin', '-o', str(out), str(s)]
    log.append('%s' % ' '.join('"%s"' % c if ' ' in c else c for c in cmd))
    subprocess.run(cmd, check=True, capture_output=True)
    rel = str(s.relative_to(ROOT)).replace('\\', '/')
    commit = git('log', '-1', '--format=%h', '--', rel) or 'untracked'
    dirty = bool(git('status', '--porcelain', '--', rel))
    return out, {'nasm_v': nasm_v, 'nasm_path': NASM, 'source': rel, 'source_commit': commit, 'source_dirty': dirty}


def preflight_lines(steps):
    """PREFLT step body: the file inventory is derived from the plan (steps' needs), never typed twice."""
    nn, sid = '01', 'PREFLT'
    run = P.RUN
    L = ['REM ---- step 01 PREFLT: every file the run needs, and the XMS driver must be absent in this phase']
    L += P.sb(nn, sid)
    L += [P.dirline(sid), 'IF EXIST %s\\M.* DEL %s\\M.*' % (run, run), 'ECHO PREFLT kit %KIT% config %CONFIG% > PREFLT.LOG']
    for dp in sorted(DEFERRED):
        L.append('IF EXIST %s ECHO DEFERRED-PRESENT %s>> PREFLT.LOG' % (dp, dp))
    seen = {}
    for st in steps:
        for path, kind in st.needs:
            seen.setdefault((path, kind), []).append(st)
    for (path, kind), sts in sorted(seen.items(), key=lambda kv: kv[0][0]):
        optional_only = all(s.optional for s in sts)
        tag = 'MISSING-OPT' if optional_only else ('MISSING-KIT' if kind == 'KIT' else 'MISSING-CARD')
        L.append('IF NOT EXIST %s ECHO %s %s>> PREFLT.LOG' % (path, tag, path))
        for s in sts:
            L.append('IF NOT EXIST %s CALL \\TOOLS\\MK.BAT %s\\M.%s' % (path, run, s.nn))
    L += ['DEBUG < \\TOOLS\\XMS.SCR > XMS.LOG', 'CD \\']
    log = '%s\\%s\\PREFLT.LOG' % (P.BOOTDIR, sid)
    xms = '%s\\%s\\XMS.LOG' % (P.BOOTDIR, sid)
    L += ['BK G %s DEFERRED-PRESENT' % log, 'IF NOT ERRORLEVEL 1 GOTO D01',
          'BK G %s MISSING-KIT' % log, 'IF NOT ERRORLEVEL 1 GOTO K01', 'IF ERRORLEVEL 2 GOTO L01',
          'BK G %s MISSING-CARD' % log, 'IF NOT ERRORLEVEL 1 GOTO C01',
          'BK G %s AX=4300' % xms, 'IF ERRORLEVEL 1 GOTO X01',
          P.se(nn, sid, P.PASS, 'files present XMS driver absent'), 'GOTO N01',
          ':D01', P.se(nn, sid, P.FAIL, 'deferred item binary on the card'), 'GOTO N01',
          ':K01', P.se(nn, sid, P.FAIL, 'kit file missing see PREFLT.LOG'), 'GOTO N01',
          ':L01', P.se(nn, sid, P.FAIL, 'PREFLT.LOG missing'), 'GOTO N01',
          ':C01', P.se(nn, sid, P.CNR, 'card file missing see PREFLT.LOG'), 'GOTO N01',
          ':X01', P.se(nn, sid, P.FAIL, 'XMS present or not proven absent'), 'GOTO N01', ':N01']
    return L


def sb_bat():
    R = P.RUN
    return ['@ECHO OFF', 'REM SB.BAT nn id : step begin. Sets GO=1 when the step has to run now.',
            'REM A step is complete ONLY when SE.BAT wrote the marker Dnn after the verdict line.', 'REM An attempt marker Ann.k without Dnn = interrupted step.',
            'SET GO=', 'IF EXIST %s\\D%%1 GOTO END' % R, 'IF EXIST %s\\X%%1 GOTO REBOOT' % R, 'SET ATT=1', 'IF EXIST %s\\A%%1.1 GOTO RETRY' % R,
            ':BEGIN', 'IF EXIST \\RESULTS\\BOOT%BN%\\%2\\NUL GOTO DIREX', 'ECHO.> %s\\A%%1.%%ATT%%' % R, 'MD \\RESULTS\\BOOT%BN%\\%2',
            'BK M %BN% %ATT% %2 BEGIN - step %1 >> \\RESULTS\\SUMMARY.TXT', 'SET GO=1', 'GOTO END',
            ':RETRY', 'SET ATT=2', 'IF EXIST %s\\A%%1.2 GOTO HANG' % R,
            'BK M %BN% 1 %2 END INTERRUPTED no completion marker >> \\RESULTS\\SUMMARY.TXT', 'GOTO BEGIN',
            ':HANG', 'BK M %BN% 2 %2 END INTERRUPTED no completion marker >> \\RESULTS\\SUMMARY.TXT',
            'BK M %BN% 3 %2 END FAIL HANG interrupted twice step skipped >> \\RESULTS\\SUMMARY.TXT', 'BK S', 'ECHO.> %s\\D%%1' % R, 'GOTO END',
            ':REBOOT', 'BK M %BN% 1 %2 END COULD-NOT-RUN restarted by 64h FEh Ctrl-Alt-Del is HUMAN item H11 >>\\RESULTS\\SUMMARY.TXT', 'BK S', 'ECHO.> %s\\D%%1' % R, 'GOTO END',
            ':DIREX', 'BK M %BN% %ATT% %2 END FAIL step directory exists reboot to retry >> \\RESULTS\\SUMMARY.TXT', 'BK S', 'ECHO.> %s\\D%%1' % R,
            ':END']


def se_bat():
    R = P.RUN
    return ['@ECHO OFF', 'REM SE.BAT nn id verdict text : step end. Order: hashes, verdict line, flush, THEN the marker Dnn.',
            'FOR %%F IN (\\RESULTS\\BOOT%BN%\\%2\\*.*) DO BK C %BN% %2 %%F >> \\RESULTS\\BOOT%BN%\\%2.CRC',
            'BK M %BN% %ATT% %2 END %3 %4 %5 %6 %7 %8 %9 >> \\RESULTS\\SUMMARY.TXT',
            'IF "%ATT%"=="2" BK M %BN% %ATT% %2 NOTE - retried after interrupted attempt 1 both kept >> \\RESULTS\\SUMMARY.TXT',
            'BK S', 'ECHO.> %s\\D%%1' % R]


def kfwait_bat(loops=36):
    L = ['@ECHO OFF', 'REM KFWAIT.BAT log : wait up to %d s for the END line of the KEYFEED script. Sets KFR.' % (loops * 5), 'SET KFR=']
    for _ in range(loops):
        L += ['BK G %1 END PASS', 'IF NOT ERRORLEVEL 1 GOTO OK', 'BK G %1 END FAIL', 'IF NOT ERRORLEVEL 1 GOTO BAD', 'BK W 5']
    L += ['SET KFR=TIMEOUT', 'GOTO END', ':OK', 'SET KFR=PASS', 'GOTO END', ':BAD', 'SET KFR=FAIL', ':END']
    return L


def boot_bat(kitfiles, expect_rom):
    R = P.RUN
    L = ['@ECHO OFF', 'REM BOOT.BAT: once per boot, called by AUTOEXEC.BAT. Boot number, BOOTnn directory, provenance, kit hashes.',
         'IF NOT EXIST \\RESULTS\\NUL MD \\RESULTS', 'IF NOT EXIST %s\\NUL MD %s' % (R, R)]
    for b in range(1, P.MAX_BOOTS + 1):
        n = '%02d' % b
        L += ['SET BN=' + n, 'IF NOT EXIST %s\\B%s GOTO MK' % (R, n)]
    L += ['SET BN=99', 'GOTO MK', ':MK', 'ECHO.> %s\\B%%BN%%' % R, 'IF NOT EXIST \\RESULTS\\BOOT%BN%\\NUL MD \\RESULTS\\BOOT%BN%',
          'ECHO ==== BOOT %BN% kit %KIT% config %CONFIG% > \\RESULTS\\BOOT%BN%\\BOOT.LOG', 'VER >> \\RESULTS\\BOOT%BN%\\BOOT.LOG',
          'ECHO.|TIME >> \\RESULTS\\BOOT%BN%\\BOOT.LOG', 'DEBUG < \\TOOLS\\I64.SCR >> \\RESULTS\\BOOT%BN%\\BOOT.LOG',
          'BK R %BN% %ROMCRC% >> \\RESULTS\\BOOT%BN%\\BOOT.LOG', 'IF ERRORLEVEL 2 GOTO ROM2', 'IF ERRORLEVEL 1 GOTO ROM1',
          'BK M %BN% 0 ROMID END PASS DOS read of F000 equals staged image >> \\RESULTS\\SUMMARY.TXT', 'GOTO KITS',
          ':ROM1', 'BK M %BN% 0 ROMID END FAIL ROM differs from staged image >> \\RESULTS\\SUMMARY.TXT', 'GOTO KITS',
          ':ROM2', 'BK M %BN% 0 ROMID END COULD-NOT-RUN no expected CRC staged >> \\RESULTS\\SUMMARY.TXT',
          ':KITS', 'BK M %BN% 0 BOOT INFO - kit=%KIT% board=%BOARD% config=%CONFIG% >> \\RESULTS\\SUMMARY.TXT']
    for f in kitfiles:
        L.append('BK C %%BN%% KIT %s >> \\RESULTS\\BOOT%%BN%%\\KIT.CRC' % f)
    L += ['BK M %BN% 0 KIT INFO - categories %KCAT% >> \\RESULTS\\SUMMARY.TXT', 'BK M %BN% 0 KIT END DONE kit files hashed >> \\RESULTS\\SUMMARY.TXT']
    return L


def runall_bat(steps, bodies):
    R = P.RUN
    L = ['@ECHO OFF', 'REM RUNALL.BAT [SHOW] [FD] [SELFTEST] [/FORCE] : the unattended run. A step with %s\\Dnn is skipped.' % R,
         'REM Reboots: 8042 pulse (CAD, planned restarts), fixtures.  Options are remembered as %s\\O.xxx files.' % R,
         'C:', 'CD \\', 'IF EXIST %s\\DONE GOTO ALREADY' % R, 'IF EXIST %s\\GO GOTO RESUME' % R,
         'IF "%CONFIG%"=="HIMEM" GOTO WRONGCF']
    for opt in ('SHOW', 'FD', 'SELFTEST'):
        for k in ('%1', '%2', '%3', '%4'):
            for w in (opt, opt.lower()):
                L.append('IF "%s"=="%s" CALL \\TOOLS\\MK.BAT %s\\%s' % (k, w, R, P.optfile(opt)))
    L += ['ECHO KITID=%%KIT%%;> %s\\KITID.TXT' % R, 'COPY \\CONFIG.SYS %s\\CONFIG.ORG > NUL' % R, 'ECHO.> %s\\GO' % R,
          'BK M %BN% 0 RUN INFO - fresh start kit=%KIT% >> \\RESULTS\\SUMMARY.TXT', 'GOTO STEPS',
          ':RESUME', 'BK G %s\\KITID.TXT KITID=%%KIT%%;' % R, 'IF NOT ERRORLEVEL 1 GOTO STEPS', 'IF "%1"=="/FORCE" GOTO FORCE',
          'ECHO REFUSED: the state on this card was written by other benchkit code.',
          'ECHO Delete %s (after copying \\RESULTS) or run RUNALL /FORCE; the override is recorded.' % R,
          'BK M %BN% 0 STATE END FAIL refused state from other benchkit code >> \\RESULTS\\SUMMARY.TXT', 'GOTO FIN',
          ':FORCE', 'ECHO FORCE KITID=%%KIT%%;>> %s\\KITID.TXT' % R, 'BK M %BN% 0 STATE INFO - FORCE override state kit differed >> \\RESULTS\\SUMMARY.TXT', 'GOTO STEPS',
          ':WRONGCF', 'ECHO RUNALL must start from boot menu choice 1 (plain DOS). Reboot and pick 1.',
          'BK M %BN% 0 RUN END FAIL started under HIMEM not choice 1 >> \\RESULTS\\SUMMARY.TXT', 'GOTO FIN',
          ':ALREADY', 'ECHO RUNALL already complete. Copy \\RESULTS away, then run CLEAN to start again.', 'GOTO FIN', ':STEPS']
    for st in steps:
        L += bodies[st.id]
    L += ['IF NOT EXIST %s\\D99 GOTO FIN' % R, 'IF EXIST %s\\DONE GOTO FIN' % R,
          'BK M %BN% 0 RUN END ALLDONE all steps attempted >> \\RESULTS\\SUMMARY.TXT', 'ECHO.> %s\\DONE' % R, 'IF EXIST %s\\GO DEL %s\\GO' % (R, R), ':FIN']
    return L


def bench_txt(steps, kit):
    L = ['ATLAS 286 BENCH CARD: M12 unattended run   (kit %s)' % kit, '',
         'Power on with the null-modem on COM1 and the PC running bench-host.py (see docs\\BENCH-M12-RUNALL.md).',
         'The card boots choice 1 (plain DOS), shows a 10 second countdown, then RUNALL runs by itself. A key press cancels the countdown.',
         'It reboots by itself (step CAD, and the fixtures with RUNALL SELFTEST). Do not touch the keyboard. Results: \\RESULTS (BOOTnn, SUMMARY.TXT, MANIFEST.TXT).',
         'If the machine hangs the PC says HARD HANG: press Reset or power-cycle. The run resumes at that step.', '', 'STEPS (number, id, what):']
    for s in steps:
        if not s.fixture:
            L.append('  %s %-7s %s%s' % (s.nn, s.id, s.title, ('   [only with RUNALL %s]' % s.optional) if s.optional else ''))
    L += ['', 'Human-only items are in \\HUMAN.TXT and are printed at the end. Bring the card back: all of \\RESULTS.']
    import textwrap
    L += ['']
    for n, t in enumerate(P.STOP_NOTES):
        L += textwrap.wrap(t, 76, initial_indent='' if n == 0 else '  ', subsequent_indent='    ')
    return L


def verify_staged(folder, expected_path):
    """Every file under FOLDER must be in exactly one manifest category; executables only in A with NASM 3.02 provenance and the staged CRC; deferred items absent."""
    exp = json.loads(pathlib.Path(expected_path).read_text())
    root = pathlib.Path(folder)
    files = {('\\' + str(f.relative_to(root)).replace('/', '\\')).upper(): f.read_bytes() for f in root.rglob('*') if f.is_file()}
    bad = cardmanifest.check(exp['manifest'], files) + ['\\%s: program missing from category A (the kit is short)' % n for n in missing_tools(exp['manifest'])]
    for r in bad:
        print('REFUSED: ' + r)
    c = exp['manifest']['counts']
    print('%s: %d files, categories A=%d B=%d C=%d, %d refusal(s)' % (folder, len(files), c['A'], c['B'], c['C'], len(bad)))
    return 1 if bad else 0


def lint_or_die(name, data, kind):
    if kind == 'bat':
        res = lintbat.lint_bytes(data, name, 'bat')
    elif kind == 'key':
        res = lintbat.lint_bytes(data, name, 'key')
    else:
        res = lintbat.lint_bytes(data, name, 'sys')
    errs = [r for r in res if r['severity'] == 'error']
    if errs:
        for r in errs[:20]:
            print('LINT %s:%d %s %s' % (name, r['line'], r['rule'], r['msg']), file=sys.stderr)
        raise SystemExit('lintbat refused %s (%d errors)' % (name, len(errs)))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--out', default=str(ROOT / 'build' / 'benchkit' / 'M12-CARD'))
    ap.add_argument('--rom-image', help='COMBINED 64 KB image of the candidate (parameter: the M12 candidate path)')
    ap.add_argument('--board', default='PB686')
    ap.add_argument('--scale', type=float, default=1.5, help='multiplies the KEYFEED WAIT/TIMEOUT values (1.0 = the E1 emulator timing)')
    ap.add_argument('--no-lint', action='store_true')
    ap.add_argument('--verify-staged', metavar='DIR', help='check a staged folder against the manifest categories in the expected list (refusal = exit 1)')
    ap.add_argument('--expected', help='expected list to verify against (default build/benchkit/M12-EXPECTED.json)')
    ap.add_argument('--expected-out', help='where to write the expected list (default build/benchkit/M12-EXPECTED.json; tests use their own)')
    a = ap.parse_args(argv)
    if a.verify_staged:
        return verify_staged(a.verify_staged, a.expected or str(ROOT / 'build' / 'benchkit' / 'M12-EXPECTED.json'))
    out = pathlib.Path(a.out).resolve()
    build_root = (ROOT / 'build' / 'benchkit').resolve()
    if build_root not in out.parents and out != build_root:
        raise SystemExit('refusing to write outside %s (staging only)' % build_root)
    objdir = build_root / 'obj'
    objdir.mkdir(parents=True, exist_ok=True)
    if out.exists():
        rmtree_rw(out)
    out.mkdir(parents=True)
    commit, dirty, kit = kit_identity()
    if a.no_lint:      # M14 (G6): a kit built with the lint gate off says so in its id, its expected list and on stderr
        kit += '-NL'
        print('WARNING: --no-lint: the lint gate is OFF for this kit; the kit id carries -NL and the host reports LINT as COULD-NOT-RUN', file=sys.stderr)
    rom_crc = None
    rom_info = None
    if a.rom_image:
        b = pathlib.Path(a.rom_image).read_bytes()
        if len(b) != 65536:
            raise SystemExit('%s is %d bytes, not the 64 KB COMBINED image' % (a.rom_image, len(b)))
        rom_crc = '%08X' % (zlib.crc32(b) & 0xFFFFFFFF)
        rom_info = {'path': str(pathlib.Path(a.rom_image).resolve()), 'crc32': rom_crc, 'sum16': '%04X' % (sum(b) & 0xFFFF), 'size': len(b)}
    steps, extra = P.steps(a.scale)
    files = {}                # DOS path (upper case, backslashes) -> bytes
    notes = []

    def put(path, data, kind=None):
        data = bytes(data)
        if kind and not a.no_lint:
            lint_or_die(path, data, kind)
        files[path.upper()] = data

    # 1. the existing card scripts (unchanged) except AUTOEXEC.BAT, which the M12 card replaces
    for f in sorted(CARD.rglob('*')):
        if f.is_dir() or 'm12' in f.relative_to(CARD).parts or f.name in ('README.md',) or f.name == 'AUTOEXEC.BAT':
            continue
        rel = '\\' + str(f.relative_to(CARD)).replace('/', '\\')
        data = norm_text(f.read_bytes())
        put(rel, data, 'bat' if f.suffix.upper() == '.BAT' else ('sys' if f.suffix.upper() == '.SYS' else None))
    # 2. m12 static sources
    put('\\AUTOEXEC.BAT', norm_text((M12 / 'AUTOEXEC.BAT').read_bytes()), 'bat')
    put('\\CLEAN.BAT', norm_text((M12 / 'CLEAN.BAT').read_bytes()), 'bat')
    put('\\TOOLS\\CFG-HIM.SYS', norm_text((M12 / 'CFG-HIM.SYS').read_bytes()), 'sys')
    for n in ('EDITK.KEY', 'XREB.KEY'):
        pass
    # 3. generated
    put('\\TOOLS\\KIT.BAT', crlf(['@ECHO OFF', 'REM generated by mkcard.py: identity of this build (source commit; x = uncommitted changes in the kit sources)', 'SET KIT=' + kit, 'SET BOARD=' + a.board] +
                                  (['SET ROMCRC=' + rom_crc] if rom_crc else ['SET ROMCRC='])), 'bat')
    put('\\TOOLS\\SB.BAT', crlf(sb_bat()), 'bat')
    put('\\TOOLS\\MK.BAT', crlf(['@ECHO OFF', 'REM MK.BAT file : create an empty marker file. A helper so that no IF line carries a redirection (lint B080).', 'ECHO.> %1']), 'bat')
    put('\\TOOLS\\SE.BAT', crlf(se_bat()), 'bat')
    put('\\TOOLS\\KFWAIT.BAT', crlf(kfwait_bat()), 'bat')
    put('\\TOOLS\\XMS.SCR', crlf(P.XMS_SCR[:-1]), None)
    put('\\TOOLS\\CMOS14.SCR', crlf(P.CMOS14_SCR[:-1]), None)
    put('\\TOOLS\\WINS.KEY', crlf(extra['WINS.KEY']), 'key')
    put('\\TOOLS\\EDITK.KEY', crlf(P.edit_key(a.scale)), 'key')
    put('\\TOOLS\\XREB.KEY', crlf(P.REBOOT_KEY), 'key')
    put('\\TOOLS\\K2HW.KEY', crlf(P.k2hw_key(a.scale)), 'key')          # M13 fix round: bench sheet H-3 (K2 reproduction), run by hand, never by RUNALL
    put('\\TOOLS\\R8042.SCR', crlf(P.RESET_SCR[:-1]), None)          # M13: the 8042 pulse reset for planned restarts and the HIMEM reboot (iron 2026-10-10, K1)
    for sid, secs in (('BCPU', 40), ('BLM', 90), ('BSI', 60)):           # M13: BTOP is a HUMAN item (H12): no script
        put('\\TOOLS\\%s.KEY' % sid, crlf(P.bench_key(secs, a.scale, sid)), 'key')
    put('\\SOAK.BAT', crlf(soak_bat()), 'bat')                     # M15: the pinned SOAK line, its own session, never run by RUNALL
    put('\\HUMAN.TXT', crlf(P.human_txt()), None)
    put('\\BENCH.TXT', crlf(bench_txt(steps, kit)), None)
    # 4. programs: every executable is built by C:\Program Files\NASM\nasm.exe 3.02 BY FULL PATH (category A), the version string is recorded; DEMO4D is deferred (category C)
    nasm_v = nasm_version()
    build_log = ['nasm -v: ' + nasm_v, 'nasm path: ' + NASM]
    built = {}
    for name, src in ASM.items():
        pth, prov = build_com(name, src, objdir, nasm_v, build_log)
        put('\\' + name, pth.read_bytes())
        built['\\' + name] = prov
    prov_lines = ['PROVENANCE of the staged executables (category A, D61): built by %s, %s' % (NASM, nasm_v)] + \
                 ['%s  source %s  commit %s%s' % (k[1:], v['source'], v['source_commit'], 'x' if v['source_dirty'] else '') for k, v in sorted(built.items())] + \
                 ['DEFERRED (category C), no binary staged: %s  %s' % (k[1:], v) for k, v in sorted(DEFERRED.items())]
    put('\\TOOLS\\PROV.TXT', crlf(prov_lines), None)
    # 5. KIT.BAT / BOOT.BAT: the category counts are derived from the file LIST (names are final here; counts do not depend on contents)
    bodies = {}
    for st in steps:
        bodies[st.id] = preflight_lines(steps) if st.id == 'PREFLT' else P.body(st, a.scale)
    put('\\RUNALL.BAT', crlf(runall_bat(steps, bodies)), 'bat')
    names = set(files) | {'\\TOOLS\\KIT.BAT', '\\TOOLS\\BOOT.BAT'}
    kcat = 'A%dB%dC%d' % (len(built), len(names) - len(built), len(DEFERRED))
    put('\\TOOLS\\KIT.BAT', crlf(['@ECHO OFF', 'REM generated by mkcard.py: identity of this build (source commit; x = uncommitted changes in the kit sources)', 'SET KIT=' + kit, 'SET BOARD=' + a.board,
                                  'SET KCAT=' + kcat] + (['SET ROMCRC=' + rom_crc] if rom_crc else ['SET ROMCRC='])), 'bat')
    kitfiles = sorted(names)                      # every staged file is hashed on the card at every boot (A and B)
    put('\\TOOLS\\BOOT.BAT', crlf(boot_bat(kitfiles, rom_crc)), 'bat')
    manifest, refusals = cardmanifest.build(files, built, DEFERRED)
    refusals += ['program %s missing from category A of the manifest' % n for n in missing_tools(manifest)]
    if cardmanifest.count_string(manifest) != kcat:
        refusals.append('category counts %s differ from the ones put in KIT.BAT %s' % (cardmanifest.count_string(manifest), kcat))
    if refusals:
        for r in refusals:
            print('MANIFEST REFUSED: ' + r, file=sys.stderr)
        raise SystemExit('mkcard refused: %d manifest problem(s)' % len(refusals))
    expected = {}
    cfg_him = zlib.crc32(files['\\TOOLS\\CFG-HIM.SYS']) & 0xFFFFFFFF
    for f in kitfiles:
        expected[f] = ['%08X' % (zlib.crc32(files[f]) & 0xFFFFFFFF)]
    expected['\\CONFIG.SYS'].append('%08X' % cfg_him)       # the CAD step swaps CONFIG.SYS for the menu-less HIMEM one; both are legitimate on the media
    for p, data in sorted(files.items()):
        dest = out / p.lstrip('\\').replace('\\', '/')
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    (build_root / 'mkcard-build.log').write_text('\n'.join(build_log) + '\n', encoding='ascii')
    exp = {'schema': P.SCHEMA, 'kit_id': kit, 'commit': commit, 'dirty': dirty, 'lint': 'SKIPPED (--no-lint)' if a.no_lint else 'applied', 'board': a.board, 'rom': rom_info, 'scale': a.scale, 'built': datetime.datetime.now().isoformat(timespec='seconds'),
           'steps': [s.to_json() for s in steps], 'kit_files': expected, 'manifest': manifest, 'category_string': kcat, 'nasm': {'path': NASM, 'version': nasm_v},
           'human': [list(h) for h in P.HUMAN_ITEMS], 'max_boots': P.MAX_BOOTS, 'card_dir': str(out), 'win_script_seconds': round(extra['win_s'], 1)}
    exp_path = pathlib.Path(a.expected_out) if a.expected_out else build_root / 'M12-EXPECTED.json'
    exp_path.write_text(json.dumps(exp, indent=1), encoding='ascii')
    ml = ['M12 CARD MANIFEST (generated by tools\\benchkit\\mkcard.py, kit %s): every staged file is in exactly one category' % kit, 'nasm: %s (%s)' % (nasm_v, NASM),
          'counts: A=%d B=%d C=%d' % (manifest['counts']['A'], manifest['counts']['B'], manifest['counts']['C']), '',
          'A STAGED, REPRODUCIBLY BUILT (executable, NASM 3.02 by full path, source path + source commit):']
    ml += ['  %-14s crc %s  size %d  source %s  commit %s%s' % (k, v['crc'], v['size'], v['source'], v['source_commit'], 'x' if v['source_dirty'] else '') for k, v in sorted(manifest['A'].items())]
    ml += ['', 'B STAGED, DATA-ONLY (scripts, text, configuration; never an executable):'] + ['  %-28s crc %s  size %d' % (k, v['crc'], v['size']) for k, v in sorted(manifest['B'].items())]
    ml += ['', 'C KNOWN TEST INTENTIONALLY DEFERRED (no binary staged):'] + ['  %s  %s' % (k, v['reason']) for k, v in sorted(manifest['C'].items())]
    (exp_path.parent / 'M12-MANIFEST.txt').write_text('\n'.join(ml) + '\n', encoding='ascii')
    print('staged %d files in %s' % (len(files), out))
    print('nasm: %s (%s)' % (nasm_v, NASM))
    print('categories (from the manifest): A staged reproducibly built %d, B staged data-only %d, C deferred %d  (%s)' % (manifest['counts']['A'], manifest['counts']['B'], manifest['counts']['C'], kcat))
    for k, v in sorted(DEFERRED.items()):
        print('  C %s: %s' % (k, v))
    print('kit %s   rom %s   steps %d   files hashed per boot %d' % (kit, rom_crc or '(none: card-side ROM identity will be COULD-NOT-RUN)', len(steps), len(kitfiles)))
    print('expected list: %s' % exp_path)
    return 0


if __name__ == '__main__':
    sys.exit(main())
