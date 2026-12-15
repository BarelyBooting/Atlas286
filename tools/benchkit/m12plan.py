# SPDX-License-Identifier: MIT
"""M12 bench kit: the ONE definition of the unattended run (own code).

mkcard.py imports this to generate RUNALL.BAT, the step helpers and the KEYFEED scripts; tools/bench/bench-host.py imports it to know the steps,
their order, the per-step host timeouts and the verdict contract.  Nothing here runs on the machine; the generated batch files do.

Vocabulary (kept deliberately plain so a later community package can reuse it; D57: not generalised now):
  verdicts : PASS | FAIL | COULD-NOT-RUN | HUMAN | NOT-REQUESTED   (NOT-REQUESTED = optional step the operator did not ask for; never counts as a pass)
  frame    : @@M12|boot|attempt|id|event|verdict|text*XX         event = BEGIN | END | NOTE | INFO | FILE | ROM | STATE | RUN
MS-DOS 6.22 batch limits obeyed (checked by lintbat.py on every generated file): no IF /I, no redirection characters in REM lines, ERRORLEVEL tests are >=,
labels 8 characters, no CALL :label (helpers are separate .BAT files called by full path), at most %9.
"""
import pathlib, re, sys

SCHEMA = 1                      # state / frame schema: bumped when marker names or frame fields change; the card and the host refuse a mismatch
MAX_BOOTS = 40
HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent

PASS, FAIL, CNR, HUMAN, NOTREQ = 'PASS', 'FAIL', 'COULD-NOT-RUN', 'HUMAN', 'NOT-REQUESTED'
VERDICTS = (PASS, FAIL, CNR, HUMAN, NOTREQ)

RUN = r'\RESULTS\RUN'
BOOTDIR = r'\RESULTS\BOOT%BN%'


class Step:
    # M15 G11-R: the `min_s` field is gone. No Step ever set it (every step had the default 0, re-derived 2026-10-15), so the host's "finished under the minimum" branch
    # never fired. An expected list written before this change still carries "min_s": 0 per step; the host ignores the key.
    def __init__(self, nn, sid, title, phase, timeout_s, needs=(), optional=None, note='', fixture=False, expect=None, skips_ok=False, deferred=None, cnr_only=None, wd_need_s=None):
        self.wd_need_s = wd_need_s          # M15: None, or the step is PINNED under the machine-side watchdog (WATCHDOG_S): the slowest measured run of it, in seconds
        self.nn, self.id, self.title, self.phase, self.timeout_s = nn, sid, title, phase, timeout_s
        self.needs = list(needs)            # (path, 'KIT'|'CARD'): files the step needs; missing -> the step is COULD-NOT-RUN (PREFLT records which)
        self.optional = optional            # None or the RUNALL option word that requests it
        self.note, self.fixture = note, fixture
        self.expect = expect                # fixtures: the verdict the step is DESIGNED to produce
        self.skips_ok = skips_ok
        self.cnr_only = cnr_only            # M13: None, or why the card can only say COULD-NOT-RUN for this step (its real test is a HUMAN item): the host refuses any other verdict
        self.deferred = deferred            # None, or the reason text of a KNOWN TEST INTENTIONALLY DEFERRED (D61): no binary is staged, the step records COULD-NOT-RUN with this reason

    def to_json(self):
        return {'nn': self.nn, 'id': self.id, 'title': self.title, 'phase': self.phase, 'timeout_s': self.timeout_s, 'optional': self.optional,
                'fixture': self.fixture, 'expect': self.expect, 'note': self.note, 'deferred': self.deferred, 'cnr_only': self.cnr_only, 'wd_need_s': self.wd_need_s}


# KEYFEED script lengths decide the host timeouts: seconds = ticks / 18.2
def ticks_to_s(t): return t / 18.2


def scale_script(lines, scale):
    out = []
    for ln in lines:
        m = re.match(r'^(WAIT|TIMEOUT)\s+(\d+)\s*$', ln)
        out.append('%s %d' % (m.group(1), max(1, int(round(int(m.group(2)) * scale)))) if m else ln)
    return out


def script_seconds(lines):
    return sum(int(m.group(1)) for ln in lines for m in [re.match(r'^WAIT\s+(\d+)', ln)] if m) / 18.2


def key_text(lines):
    return '\r\n'.join(lines) + '\r\n'


def win_key(scale):
    """Windows 3.x Standard Mode ladder (KEYFEED, BIOS key-buffer mode since M13; it was 8042 hardware mode), adapted from tools/e1/scripts.py (the E1 generators, imported not copied).
    The batch starts WIN /S itself; this script only waits for it, walks Program Manager and leaves with File > Exit Windows.  It types NOTHING at the DOS
    prompt afterwards (RUNALL.BAT carries on by itself when WIN returns)."""
    sys.path.insert(0, str(ROOT / 'tools' / 'e1'))
    import scripts as e1
    s = ['; M12 benchkit: Windows 3.x Standard Mode ladder (from tools/e1/scripts.py); M13: KEYFEED MODE BUF (the PB686 8042 takes no D2h: iron 2026-10-10 finding K1)', 'MODE BUF', 'TIMEOUT 1100', 'LOG M12 win-std: waiting for Windows to load', 'WAIT 1000']
    s += e1._about()
    for i in (1, 2, 3):
        s += e1._dosbox(i, False)
    s += e1._notepad()
    s += e1._winfile(False)
    s += ['KEY Alt+F', 'WAIT 18', 'TEXT x', 'WAIT 90', 'LOG SHOT:exit-dialog', 'KEY Enter', 'WAIT 900', 'LOG M12 win-std: exit sent', 'LOG E1-DONE', 'END']
    return scale_script(s, scale)


EDIT_MENU = 'Save As...'          # text of EDIT's open File menu: every key that acts on the menu waits for it (iron 2026-10-10: the final Alt+F, x left the menu open at 12 MHz)


def edit_key(scale):
    # M13 (iron 2026-10-10, finding K1): the PB686 8042 takes no D2h, so 8042 injection (MODE HW) typed nothing; the key buffer (MODE BUF) typed, opened the menu and saved
    s = ['; M12 benchkit: MS-DOS EDIT, typed line, File menu by Alt+F, save, exit; M13: through the BIOS key buffer (MODE BUF), each menu key after a WAITSCREEN on the menu',
         'LOG editk start: waiting for the EDIT menu bar', 'TIMEOUT 910', 'MODE BUF', 'WAITSCREEN File  Edit  Search', 'WAIT 18',
         'TEXT KEYFEED was here 1234 ABC xyz!', 'LOG typed the line', 'WAIT 9', 'KEY Alt+F', 'LOG sent Alt+F (BUF)', 'WAITSCREEN ' + EDIT_MENU, 'WAIT 9', 'TEXT s', 'LOG sent s', 'WAIT 36',
         'DUMP', 'KEY Alt+F', 'WAITSCREEN ' + EDIT_MENU, 'WAIT 9', 'TEXT x', 'LOG sent x', 'WAIT 90', 'LOG editk done', 'END']      # no WAITSCREEN C:\: RUNALL runs with ECHO OFF, so no prompt is ever drawn while the batch goes on (found in 86Box); EDIT having exited is proven by the batch continuing
    return scale_script(s, scale)


K2HW_LINES = 6          # M13 fix round (gate finding 2): lines typed in MODE HW, each Enter ends one; every key is a D2h injection (make and break)


def k2hw_key(scale):
    """Bench sheet step H-3 (K2 reproduction, iron README 2026-10-10 session 1): repeated HW-mode injection (KEYFEED MODE HW = make/break codes through the 8042 with D2h,
    as the M12 EDITK.KEY did) typed into a DOS PROMPT.  No WAITSCREEN: nothing here waits for a program, so it cannot hang on a screen text.  Run by hand, never by RUNALL."""
    s = ['; M13 bench sheet H-3: K2 reproduction. KEYFEED MODE HW (D2h injection) typing at a DOS prompt, no WAITSCREEN. Run by hand: KEYFEED \\TOOLS\\K2HW.KEY', 'MODE HW', 'WAIT 36', 'LOG k2hw: start']
    for i in range(1, K2HW_LINES + 1):
        s += ['TEXT echo K2 HW line %d 0123456789 abcdefghij' % i, 'KEY Enter', 'WAIT 18']
    s += ['LOG k2hw: done', 'WAIT 18', 'END']
    return scale_script(s, scale)


BENCH_START = {'BLM': ['WAIT 182', 'LOG bench: a key for the Landmark splash screen', 'KEY Enter']}    # M13: Landmark 6.0 waits at its splash for a key (iron 2026-10-10)


def bench_key(secs, scale, sid=None):
    s = ['; M12 benchkit: let a benchmark run, copy its text screen into the log, then dismiss it with ESC/Enter (its screen is read by a human)',
         'MODE BUF'] + BENCH_START.get(sid, []) + ['LOG bench: waiting %d s' % secs, 'WAIT %d' % int(secs * 18.2), 'DUMP', 'LOG bench: sending ESC', 'KEY Esc', 'WAIT 54', 'KEY Esc', 'WAIT 54', 'KEY Enter', 'WAIT 36', 'LOG bench done', 'END']
    return scale_script(s, scale)


REBOOT_KEY = ['; M12 benchkit FIXTURE (RUNALL SELFTEST only): simulates a power loss in the middle of a step', 'WAIT 36', 'LOG fixture: rebooting now', 'REBOOT', 'END']

HUMAN_STEPS = {'EDITK': 'H5', 'WINS': 'H9'}     # M13 option: steps the card records HUMAN without starting a program (see body)
RESET_SCR = ['o 64 fe', 'q', '']   # M13: the 8042 pulse reset (64h FEh) by DEBUG: about 15 clean resets on the PB686 on 2026-10-10 (iron README, session 2); planned restarts and the HIMEM reboot no longer depend on F1TEST /C (8042 Ctrl-Alt-Del injection, K1)
RESET_CMD = r'DEBUG < \TOOLS\R8042.SCR'
XMS_SCR = ['a 100', 'mov ax,4300', 'int 2f', 'int 3', '', 'g =100', 'q', '']
CMOS14_SCR = ['o 70 14', 'i 71', 'd 40:10 l2', 'q', '']

# M15 (plan V2 0.2 row 7, 1.2 row 21; D77 R5; M15Q-30 YES, D80): MEMSOAK v2 (tools/memsoak/memsoak2.asm) as TWO PINNED COMMAND LINES, not two modes in the tool.
# QUICK runs inside RUNALL (step MSQ) and must finish well under the 600 s bench-daemon watchdog. Run time (tools/memsoak/README-v2.md "Limits"):
#   86Box (EMULATOR, 2026-10-15, chain tip 026522d): `4 1` = 173 s at ext=2048 (86Box neat machine), 65 s at ext=384 (86Box pb286 machine: 86Box caps it at 1 MB);
#   iron (PB686, 2026-10-13, M14-FULL, fast arm): `4 1` = 132 s at ext=2048 (results\pb686-iron-2026-10-12\m15-b1-memsoak2-iron-2026-10-13\README.txt in the main tree).
# SOAK is its own session outside K2 and the watchdog (bench sheet section 6): staged as \SOAK.BAT, run by hand on the owner's word, NEVER by RUNALL.
MEMSOAK_QUICK = r'\MEMSOAK2 4 1 MSQ.TXT QUICK'            # run in the step directory: the record lands in \RESULTS\BOOTnn\MSQ\MSQ.TXT
# SOAK, sized 2026-10-15 to the owner's "Short, about 2 h" (via the coordinator) from README-v2's cost model (a pass = 70 range transfers + 10 holds) and the FAST-arm iron datum
# (`4 1` = 132 s at ext 2048 KB = 40 s of holds + 92 s of transfers). Hold kept at 60 s: SOAK is the long-retention instrument and QUICK already covers 4 s holds.
#   per pass at hold 60: fast 600 + 92 = 692 s; slow (INFERRED: transfers x 12/8, CPU-bound copy) 600 + 138 = 738 s.  10 passes: fast 6920 s = 1 h 55 min, slow 7380 s = 2 h 03 min (INFERRED).
# Superseded 2026-10-15: `\MEMSOAK2 60 255 C:\MSSOAK.TXT SOAK` (the plan's example, about 49 h).
MEMSOAK_SOAK = r'\MEMSOAK2 60 10 C:\MSSOAK.TXT SOAK'
MEMSOAK_QUICK_LIMIT_S = 480                               # host limit of step MSQ at scale 1: under 600 s, 2.8x the slowest measured QUICK run (173 s, 86Box)
MEMSOAK_QUICK_NEED_S = 173                                # the slowest measured QUICK run (86Box neat, ext 2048 KB, 2026-10-15; iron 132 s)

# M15 (coordinator fix before FREEZE): the 600 s watchdog is the bench daemon's EXEC window ON THE MACHINE (an INT 1Ch counter that resets the
# PB686 itself; documented in the bench daemon's own, unpublished, overview). bench-host's --timeout-scale does not reach it and the kit does not own it, so
# it is a FIXED ceiling. Chosen: a pinned step's scaled host limit is CLAMPED to WATCHDOG_S - WATCHDOG_MARGIN_S, and a scale whose clamped (or scaled) limit no longer
# covers the step's slowest measured run is REFUSED by the host before it starts. Rejected: scaling the watchdog with --timeout-scale, because the host cannot change
# the bench daemon's window (it is set when the bench daemon starts on the machine, outside the kit), so a scaled "watchdog" in the host would describe a limit the machine does not have.
WATCHDOG_S = 600
WATCHDOG_MARGIN_S = 60
ALLOWED_SCALES = (0.5, 1.0, 1.5, 2.0)                     # --timeout-scale values in use: 0.5 (86Box fault runs), 1 (default), 2 (first iron, HUMAN.TXT); 1.5 between


def host_limit(step, scale):
    """The host's limit for STEP at --timeout-scale SCALE: timeout_s x scale, clamped under the watchdog (with the margin) for a pinned step."""
    lim = step.timeout_s * scale
    return min(lim, WATCHDOG_S - WATCHDOG_MARGIN_S) if step.wd_need_s is not None else lim


def scale_refusals(steps, scale):
    """Reasons SCALE cannot be used: a pinned step whose host limit at that scale would not cover its slowest measured run."""
    return ['%s: host limit %.0f s at scale %g is under its slowest measured run %d s (watchdog %d s, margin %d s)' % (s.id, host_limit(s, scale), scale, s.wd_need_s, WATCHDOG_S, WATCHDOG_MARGIN_S)
            for s in steps if s.wd_need_s is not None and host_limit(s, scale) < s.wd_need_s]


DEFER_HYP = 'deferred: no reproducible NASM build of DEMO4D (D61)'
OPTFILE = {'SHOW': 'OSHOW', 'FD': 'OFD', 'SELFTEST': 'OSELFT'}


def optfile(opt):
    return OPTFILE[opt]


def steps(scale=1.5):
    wk = win_key(scale)
    win_s = script_seconds(wk)
    S = []
    add = S.append
    K = lambda p: (p, 'KIT')
    C = lambda p: (p, 'CARD')
    add(Step('01', 'PREFLT', 'Preflight: every file the run needs is on the media; XMS driver absent in this phase', 'P', 150,
             needs=[], note='missing kit file = FAIL, missing card file = COULD-NOT-RUN for the steps that need it'))
    add(Step('02', 'DIAG', 'DEBUG vectors/BDA/8042/CMOS 14h, MEM /C, CHKDSK C: (read-only)', 'P', 240,
             needs=[C(r'\DOS\DEBUG.EXE'), C(r'\DOS\MEM.EXE'), C(r'\DOS\CHKDSK.EXE'), K(r'\TOOLS\DIAG1.SCR'), K(r'\TOOLS\I64.SCR'), K(r'\TOOLS\CMOS14.SCR')]))
    add(Step('03', 'ATLP', 'ATLTEST, plain DOS (3 real CPU resets; resumes by itself)', 'P', 900, needs=[K(r'\ATLTEST.COM')]))
    add(Step('04', 'F1T', 'F1TEST automatic (keys injected through the 8042 into the real INT 09h)', 'P', 300, needs=[K(r'\F1TEST.COM')]))
    add(Step('05', 'FPU', 'FPUID: 287 identity, 387-class instructions, speed, IRQ13 path', 'P', 300, needs=[K(r'\FPUID.COM')],
             note='a hang at ATTEMPT IRQ13 is the known iron failure mode (M9g/M12 D44); the log is flushed before the attempt'))
    add(Step('18', 'MSQ', 'MEMSOAK v2 QUICK: one March C- pass over extended memory, 4 s retention holds', 'P', MEMSOAK_QUICK_LIMIT_S, needs=[K(r'\MEMSOAK2.COM')], wd_need_s=MEMSOAK_QUICK_NEED_S,
             note='plain DOS phase (no XMS driver, proven by PREFLT); the SOAK line is its own session, never run here'))
    add(Step('06', 'HYP', 'DEMO4D: DEFERRED (D61), no reproducible NASM build; records COULD-NOT-RUN', 'P', 60, deferred=DEFER_HYP, expect=CNR,
             note='the owner D61: DEMO4D is pulled from the M12 card; the step stays visible and is never a pass'))
    add(Step('07', 'EDITK', 'EDIT typing: HUMAN item H5 (KEYFEED BUF hung in the card rehearsal)', 'P', 60, needs=[C(r'\DOS\EDIT.COM')]))
    add(Step('08', 'FDV', 'FDTEST A /V: read-only verify of the pattern disk left in A:', 'P', 600, needs=[K(r'\FDTEST.COM')], optional='FD',
             note='only with RUNALL FD and the PC-written pattern disk in A:; otherwise a HUMAN item (H8)'))
    add(Step('09', 'CAD', 'Reboot into the HIMEM phase by the 8042 pulse (64h FEh); the Ctrl-Alt-Del path is HUMAN item H11', 'P', 180,
             needs=[K(r'\TOOLS\R8042.SCR'), C(r'\DOS\DEBUG.EXE'), K(r'\TOOLS\CFG-HIM.SYS')],
             note='expects a reboot; the next boot completes this step with COULD-NOT-RUN (the BIOS Ctrl-Alt-Del path is a human item since M13: the PB686 8042 takes no injected keys, K1)',
             cnr_only='the BIOS Ctrl-Alt-Del path is HUMAN item H11 (the PB686 8042 takes no injected keys, iron 2026-10-10 K1)'))
    add(Step('10', 'CFGH', 'HIMEM phase: XMS driver present', 'H', 90, needs=[K(r'\TOOLS\XMS.SCR'), C(r'\DOS\DEBUG.EXE')]))
    add(Step('11', 'ATLH', 'ATLTEST under HIMEM (reset/A20/88h tests skip by design)', 'H', 600, needs=[K(r'\ATLTEST.COM')], skips_ok=True))
    add(Step('12', 'WINS', 'Windows 3.x Standard Mode: HUMAN item H9 (Windows does not see BIOS-buffer keys)', 'H', 60,
             needs=[C(r'\WINDOWS\WIN.COM')]))
    for nn, sid, folder, prog, secs in (('13', 'BCPU', 'CHKCPU', 'CHKCPU', 40), ('14', 'BLM', 'LM60', 'LM60', 90), ('15', 'BSI', 'SI8', 'SYSINFO', 60)):
        add(Step(nn, sid, 'Benchmark %s (runs %d s, text screen copied to the log, then ESC)' % (folder, secs), 'H', secs + 420,
                 needs=[C('\\BENCH\\%s\\%s.*' % (folder, prog)), K(r'\KEYFEED.COM'), K('\\TOOLS\\%s.KEY' % sid)],
                 note='numbers are for a human to read (verdict HUMAN when it returns to DOS)'))
    add(Step('16', 'BTOP', 'Benchmark TOPBENCH: HUMAN item H12 (waits at its main menu, no known unattended path)', 'H', 60,
             needs=[C(r'\BENCH\TOPBENCH\TOPBENCH.*')], note='M13 (iron 2026-10-10): the card records HUMAN and does not start TOPBENCH'))
    add(Step('17', 'SHOW', 'SHOWCASE Q: Fractint 800x600 images (many minutes)', 'H', 14400, optional='SHOW', needs=[C(r'\FRACTINT\FRACTINT.EXE')]))
    add(Step('91', 'XINT', 'FIXTURE: reboot in the middle of the step on the first attempt, complete on the second', 'H', 240, fixture=True, optional='SELFTEST', expect=PASS,
             needs=[K(r'\KEYFEED.COM'), K(r'\TOOLS\XREB.KEY')], note='proves a power loss mid-step reruns the step and keeps both attempts'))
    add(Step('92', 'XHANG', 'FIXTURE: reboots on every attempt', 'H', 360, fixture=True, optional='SELFTEST', expect=FAIL,
             needs=[K(r'\KEYFEED.COM'), K(r'\TOOLS\XREB.KEY')], note='after the second interruption the step is FAIL (HANG), not skipped as a pass'))
    add(Step('93', 'XBAD', 'FIXTURE: a tool whose log says FAIL', 'H', 120, fixture=True, optional='SELFTEST', expect=FAIL))
    add(Step('94', 'XNOLOG', 'FIXTURE: a tool that leaves no log', 'H', 120, fixture=True, optional='SELFTEST', expect=FAIL))
    add(Step('99', 'FINISH', 'Restore CONFIG.SYS, write MANIFEST.TXT, print HUMAN.TXT', 'H', 240, needs=[K(r'\HUMAN.TXT')]))
    return S, {'WINS.KEY': wk, 'win_s': win_s}


# ------------------------------------------------------------------------------------------------------------------------------------------------
# human-only items (D58 (7)): never done by RUNALL.BAT.  (id, title, what to look at, where the result goes)
STOP_NOTES = [
    'STOP AND RESTART PATHS',
    'Cancel the start: press any key during the 10 second countdown after the first boot; you stay at the prompt (type RUNALL later to start by hand).',
    'A RESUME after a reboot has NO countdown, by design (the run must continue by itself).',
    'Stop a RUNNING resume chain: press F5 when "Starting MS-DOS..." appears; DOS 6.22 then skips CONFIG.SYS and AUTOEXEC.BAT. (Knowledge of DOS 6.22, not measured here.)',
    'Start over: copy \\RESULTS away, then run CLEAN (it moves \\RESULTS to \\OLDRES and restores the original CONFIG.SYS), then reboot.',
    'Restarts you will see: one deliberate reboot at step CAD, then 2 planned restarts (BLM, BSI: KEYFEED may be loaded once per boot; BCPU is the first load after CAD); RUNALL SELFTEST adds 2 (XINT, XHANG). Every one is the 8042 pulse reset (DEBUG o 64 fe), not an injected Ctrl-Alt-Del.',
    'If the 8042 pulse does not reset the machine, step CAD fails first and the planned restarts then fail from the same cause: read it as ONE finding.',
    'First iron run: the PC host may be started with --timeout-scale 2 (no change on the card).',
    'The old DEMO4D.COM on the physical card must be deleted before the run (it is not evidence; PREFLT fails the run if it is still there).',
]


HUMAN_ITEMS = [
    ('H1', 'Setup keyboard and screen', 'Del at POST. Up from the top row, Left/Right wrap, Down, Esc. Look: tab bar highlight, no stray rows.', 'photo + sheet'),
    ('H2', 'F10 reset through the real 8042', 'Setup: F10 (save and exit). Look: the machine restarts cleanly to the POST banner.', 'sheet; bench-host sees the new POST banner'),
    ('H3', 'DEMO4D picture (DEFERRED, D61)', 'Nothing to look at in this run: DEMO4D has no reproducible NASM build and is not on the card. The old DEMO4D.COM on the physical card is not evidence.', 'none until a NASM build exists'),
    ('H4', 'F1TEST /K, physical keyboard', 'F1TEST /K: keypad with Num Lock on/off, F11/F12, Ctrl-Break, Print Screen, Pause, Alt+6 5. Esc leaves.', 'sheet + F1TEST.LOG'),
    ('H5', 'EDIT menu from the physical keyboard', 'EDIT, then Alt+F. The card records HUMAN and never types into EDIT (KEYFEED BUF hung it in 86Box, and the PB686 8042 takes no injected keys). Look: the File menu opens.', 'sheet'),
    ('H6', 'Battery-out CMOS notice', 'Power off, remove the CMOS battery by your usual procedure, power on. Look: the POST message about CMOS/checksum. Restore Setup values afterwards.', 'photo + sheet'),
    ('H7', '287 removal', 'Power off, remove the 287XL, boot, then run the host with --expect-fpu absent (D50: CMOS 14h bit 1 and INT 11h bit 1 both clear). Put it back.', 'host report + sheet'),
    ('H8', 'Floppy tests', 'FDTEST A /N /I, /V, /W, /I, /M with the disks named in TONIGHT.TXT (these WRITE; RUNALL never does). FDTEST A /V alone is read-only: RUNALL FD does it.', 'FDTEST.LOG + sheet'),
    ('H9', 'Windows picture', 'The card records HUMAN and never drives Windows (Windows reads the 8042 itself, so BIOS-buffer keys never reach it). Run WINS once by hand: look at the video, the DOS boxes, Exit.', 'photo + sheet'),
    ('H11', 'Ctrl-Alt-Del from the physical keyboard', 'At the DOS prompt press Ctrl-Alt-Del. Look: the machine restarts to the POST banner without a power cycle (a warm start: no memory count from zero if Atlas shows it).', 'sheet; bench-host sees the new POST banner'),
    ('H12', 'TOPBENCH', r'Run \BENCH\TOPBENCH\TOPBENCH: Benchmarking, then a one-shot benchmark (not Realtime, which never exits). Note the score.', 'photo + sheet'),
    ('H10', 'Photos', 'POST banner with the stamp, Windows, Setup pages. Note the stamp on every photo.', 'photo folder'),
]


def human_txt(width=76):
    out = ['HUMAN CHECKLIST (RUNALL never does these; each says what to look at and where the result goes)', '']
    for hid, title, look, where in HUMAN_ITEMS:
        out.append('[ ] %s  %s' % (hid, title))
        for part in (('Look: ' + look), ('Result: ' + where)):
            words, cur = part.split(), '      '
            for w in words:
                if len(cur) + len(w) + 1 > width:
                    out.append(cur.rstrip()); cur = '      '
                cur += w + ' '
            out.append(cur.rstrip())
        out.append('')
    for n, line in enumerate(STOP_NOTES):
        words, cur = line.split(), ('' if n == 0 else '  ')
        for w in words:
            if len(cur) + len(w) + 1 > width:
                out.append(cur.rstrip()); cur = '    '
            cur += w + ' '
        out.append(cur.rstrip())
    out.append('')
    return out


# ------------------------------------------------------------------------------------------------------------------------------------------------
# batch generation
def words_ok(text):
    if len(text.split()) > 6:       # M14 (G11): explicit failures, not `assert` (python -O strips asserts and the card text would go out unchecked)
        raise ValueError('step text over 6 words: %r' % text)
    if re.search(r'[|<>*]', text):
        raise ValueError('step text with a batch metacharacter: %r' % text)
    return text


def se(nn, sid, verdict, text):
    return 'CALL \\TOOLS\\SE.BAT %s %s %s %s' % (nn, sid, verdict, words_ok(text))


def sb(nn, sid):
    return ['CALL \\TOOLS\\SB.BAT %s %s' % (nn, sid), 'IF "%%GO%%"=="" GOTO N%s' % nn]


def cnr_guard(nn, sid):
    return ['IF EXIST %s\\M.%s GOTO C%s' % (RUN, nn, nn)]


def cnr_tail(nn, sid):
    return [':C%s' % nn, se(nn, sid, CNR, 'needed file missing see PREFLT.LOG'), 'GOTO N%s' % nn]


def verdict_chain(nn, sid, log, need=(), bad=(), pass_text='all checks passed', passv=PASS):
    """need: [(text, reason)] each must be present in the log (else FAIL); bad: [(text, verdict, reason)] present -> that verdict.  Log missing = FAIL."""
    L = []
    tails = []
    if not need:       # M14 (G7): the BK G lines below are what notices a missing log; with no `need` entry there is none, so test for the file itself
        L += ['IF NOT EXIST %s GOTO L%s' % (log, nn)]
    for k, (text, reason) in enumerate(need, 1):
        L += ['BK G %s %s' % (log, text), 'IF ERRORLEVEL 2 GOTO L%s' % nn, 'IF ERRORLEVEL 1 GOTO R%s%d' % (nn, k)]
        tails += [':R%s%d' % (nn, k), se(nn, sid, FAIL, reason), 'GOTO N%s' % nn]
    for k, (text, verdict, reason) in enumerate(bad, 1):
        L += ['BK G %s %s' % (log, text), 'IF NOT ERRORLEVEL 1 GOTO B%s%d' % (nn, k)]
        tails += [':B%s%d' % (nn, k), se(nn, sid, verdict, reason), 'GOTO N%s' % nn]
    L += [se(nn, sid, passv, pass_text), 'GOTO N%s' % nn, ':L%s' % nn, se(nn, sid, FAIL, 'expected log is missing')]
    L += ['GOTO N%s' % nn] + tails
    return L


def dirline(sid): return 'CD %s\\%s' % (BOOTDIR, sid)


def kf_pre(nn, sid):
    """KEYFEED has no unload and no double-load guard (tools/keyfeed/README.md), so a SECOND load in one boot is wrong: found in 86Box, where the step after DEMO4D
    (EDITK) failed on the second copy.  Every step that loads KEYFEED therefore checks the per-boot marker KFbb: if a copy is already resident this boot, the step
    sends a NOTE 'planned restart', removes its own attempt marker (a planned restart is not an interruption), reboots with the 8042 pulse (DEBUG o 64 fe; M13: it was F1TEST /C,
    8042 Ctrl-Alt-Del injection, which the PB686 8042 does not take: finding K1) and begins again
    in the fresh boot.  Otherwise it sets the marker and goes on."""
    r = RUN
    return ['IF NOT EXIST %s\\KF%%BN%% GOTO U%s' % (r, nn),
            'BK M %%BN%% %%ATT%% %s NOTE - planned restart for a fresh KEYFEED >> \\RESULTS\\SUMMARY.TXT' % sid,
            'DEL %s\\A%s.%%ATT%%' % (r, nn), 'BK S', dirline(sid), RESET_CMD,
            'REM only reached when the machine did not reset', 'CD \\', se(nn, sid, FAIL, 'planned restart did not happen'), 'GOTO N' + nn,
            ':U' + nn, 'CALL \\TOOLS\\MK.BAT %s\\KF%%BN%%' % r]


def kf_block(nn, sid, key, prog_lines, extra_need=(), extra_bad=(), pass_verdict=PASS, pass_text='script completed'):
    """A step driven by KEYFEED: load the script in the step directory (its KEYFEED.LOG lands there), run the program, wait for the script to finish, judge by END PASS."""
    log = '%s\\%s\\KEYFEED.LOG' % (BOOTDIR, sid)
    L = sb(nn, sid) + cnr_guard(nn, sid) + kf_pre(nn, sid) + [dirline(sid), 'KEYFEED \\TOOLS\\%s' % key] + prog_lines + [dirline(sid),
         'CALL \\TOOLS\\KFWAIT.BAT %s' % log, 'CD \\',
         'IF "%KFR%"=="TIMEOUT" GOTO T' + nn, 'IF "%KFR%"=="FAIL" GOTO K' + nn]
    L += verdict_chain(nn, sid, log, need=list(extra_need), bad=list(extra_bad), pass_text=pass_text, passv=pass_verdict)
    L += [':T' + nn, se(nn, sid, FAIL, 'KEYFEED script never finished'), 'GOTO N' + nn,
          ':K' + nn, se(nn, sid, FAIL, 'KEYFEED reported a failed wait'), 'GOTO N' + nn]
    return L + cnr_tail(nn, sid) + [':N' + nn]


def body(step, scale):
    nn, sid = step.nn, step.id
    log = lambda name: '%s\\%s\\%s' % (BOOTDIR, sid, name)
    clean = lambda t: re.sub(r'[|<>]', ' ', t)
    L = ['REM ---- step %s %s: %s' % (nn, sid, clean(step.title))]
    if step.optional:
        L += ['IF EXIST %s\\%s GOTO O%s' % (RUN, optfile(step.optional), nn)] + sb(nn, sid) + [se(nn, sid, NOTREQ, 'option %s not given' % step.optional), 'GOTO N' + nn, ':O' + nn]
    start = sb(nn, sid) + cnr_guard(nn, sid)
    if sid in HUMAN_STEPS:   # M13 option (the owner's decision pending): EDITK and WINS are HUMAN items; KEYFEED BUF hung both in the 86Box card rehearsal and Windows never sees BIOS-buffer keys
        return L + start + [se(nn, sid, HUMAN, 'run by hand see HUMAN.TXT ' + HUMAN_STEPS[sid]), 'GOTO N' + nn] + cnr_tail(nn, sid) + [':N' + nn]
    if sid in ('EDITK', 'WINS', 'XINT', 'XHANG'):       # steps that load KEYFEED outside kf_block
        start = start + kf_pre(nn, sid)
    end = cnr_tail(nn, sid) + [':N' + nn]
    if sid == 'DIAG':
        L += start + [dirline(sid), 'VER > VER.LOG', 'DEBUG < \\TOOLS\\DIAG1.SCR > DIAG1.LOG', 'DEBUG < \\TOOLS\\I64.SCR > I64.LOG', 'DEBUG < \\TOOLS\\CMOS14.SCR > CMOS14.LOG',
                      'MEM /C > MEMC.LOG', 'CHKDSK C: > CHKDSK.LOG', 'CD \\']
        tails = []
        for k, (f, text, reason) in enumerate([('DIAG1.LOG', '0040:0010', 'BDA equipment word not dumped'), ('MEMC.LOG', 'Largest executable program', 'MEM /C produced no summary'),
                                               ('CHKDSK.LOG', 'bytes total disk space', 'CHKDSK produced no summary')], 1):
            L += ['BK G %s %s' % (log(f), text), 'IF ERRORLEVEL 1 GOTO D%s%d' % (nn, k)]
            tails += [':D%s%d' % (nn, k), se(nn, sid, FAIL, reason), 'GOTO N' + nn]
        L += [se(nn, sid, PASS, 'DEBUG MEM CHKDSK logs complete'), 'GOTO N' + nn] + tails
        return L + end
    if sid in ('ATLP', 'ATLH'):
        bad = [('FAIL  T', FAIL, 'ATLTEST reported a failed test')]
        if not step.skips_ok:       # M14 G5: skips_ok was stored and never read; the rule keys on it now (ATLH sets it)
            bad.append(('SKIP  T', CNR, 'ATLTEST skipped a test'))
        L += start + [dirline(sid), '\\ATLTEST', 'CD \\']
        if sid == 'ATLP':    # the facts FPUID's guard needs: ATLTEST T6 (the Atlas-style probe, iron-proven) says whether a 287 answers
            alog = log('ATLTEST.LOG')
            L += ['BK G %s 80287 present' % alog, 'IF NOT ERRORLEVEL 1 CALL \\TOOLS\\MK.BAT %s\\FPU.YES' % RUN,
                  'BK G %s no 80287' % alog, 'IF NOT ERRORLEVEL 1 CALL \\TOOLS\\MK.BAT %s\\FPU.NO' % RUN]
        L += verdict_chain(nn, sid, log('ATLTEST.LOG'), need=[('RESULT:', 'no RESULT line in ATLTEST.LOG')] + ([('PASS  T', 'ATLTEST passed no test at all')] if step.skips_ok else []), bad=bad,
                           pass_text='all ATLTEST tests passed' if sid == 'ATLP' else 'passed skips by design under HIMEM')
        return L + end
    if sid == 'F1T':
        L += start + [dirline(sid), '\\F1TEST', 'CD \\']
        L += verdict_chain(nn, sid, log('F1TEST.LOG'), need=[('PASS F1-', 'F1TEST logged no passing row'), ('SKIP count', 'no F1TEST summary line')],
                           bad=[('FAIL F1-', FAIL, 'F1TEST reported a failed row'), ('SKIP F1-', CNR, 'F1TEST skipped a row')], pass_text='all F1TEST rows passed')
        return L + end
    if sid == 'FPU':
        # GUARD: FPUID's presence test can stop the machine when no usable 287 answers (docs/BENCH-M12-RUNALL.md section 10); ATLTEST T6 decides first
        L += start + ['IF EXIST %s\\FPU.NO GOTO Q%s' % (RUN, nn), 'IF NOT EXIST %s\\FPU.YES GOTO P%s' % (RUN, nn), dirline(sid), '\\FPUID', 'CD \\']
        lg = log('FPUID.LOG')
        L += ['BK G %s Coprocessor:' % lg, 'IF ERRORLEVEL 2 GOTO L' + nn, 'IF ERRORLEVEL 1 GOTO R%s1' % nn,
              'BK G %s Coprocessor: NONE' % lg, 'IF NOT ERRORLEVEL 1 GOTO B%s1' % nn,
              'BK G %s FAIL' % lg, 'IF NOT ERRORLEVEL 1 GOTO B%s2' % nn,
              'BK G %s PASS  IRQ13' % lg, 'IF ERRORLEVEL 1 GOTO R%s2' % nn,
              se(nn, sid, PASS, 'identity speed and IRQ13 passed'), 'GOTO N' + nn,
              ':L' + nn, se(nn, sid, FAIL, 'expected log is missing'), 'GOTO N' + nn,
              ':R%s1' % nn, se(nn, sid, FAIL, 'no coprocessor line in FPUID.LOG'), 'GOTO N' + nn,
              ':R%s2' % nn, se(nn, sid, FAIL, 'IRQ13 attempt was never answered'), 'GOTO N' + nn,
              ':B%s1' % nn, se(nn, sid, CNR, 'no coprocessor found'), 'GOTO N' + nn,
              ':B%s2' % nn, se(nn, sid, FAIL, 'FPUID reported a failure'), 'GOTO N' + nn,
              ':Q' + nn, se(nn, sid, CNR, 'ATLTEST no 80287 FPUID skipped'), 'GOTO N' + nn,
              ':P' + nn, se(nn, sid, CNR, 'no ATLTEST 287 answer FPUID skipped'), 'GOTO N' + nn]
        return L + end
    if sid == 'MSQ':
        # MEMSOAK2 writes one record line per run, `... result=PASS|FAIL|ERROR|REFUSED`; a missing record is not a pass (README-v2 "Boot hook")
        L += start + [dirline(sid), MEMSOAK_QUICK, 'CD \\']
        L += verdict_chain(nn, sid, log('MSQ.TXT'), need=[('MEMSOAK2 v2 date=', 'no MEMSOAK2 record line')],
                           bad=[('result=FAIL', FAIL, 'MEMSOAK2 found a memory error'), ('result=ERROR', FAIL, 'MEMSOAK2 ERROR block move failed'),
                                ('result=REFUSED', CNR, 'MEMSOAK2 refused an XMS driver')], pass_text='one QUICK pass no errors')
        return L + end
    if sid == 'HYP':
        # D61: deferred. Never run, never a pass, never silently omitted: the reason goes to SUMMARY.TXT and COM1 as a NOTE, then the verdict COULD-NOT-RUN.
        return L + sb(nn, sid) + ['BK M %BN% %ATT% HYP NOTE - ' + step.deferred + ' >> \\RESULTS\\SUMMARY.TXT', se(nn, sid, CNR, 'deferred no reproducible NASM build D61'), 'GOTO N' + nn, ':N' + nn]
    if sid == 'EDITK':
        klog = '%s\\%s\\KEYFEED.LOG' % (BOOTDIR, sid)
        L += start + [dirline(sid), 'KEYFEED \\TOOLS\\EDITK.KEY', 'EDIT EDITK.TXT', dirline(sid), 'CALL \\TOOLS\\KFWAIT.BAT %s' % klog, 'CD \\',
                      'IF "%KFR%"=="TIMEOUT" GOTO T' + nn, 'IF "%KFR%"=="FAIL" GOTO K' + nn]
        L += verdict_chain(nn, sid, log('EDITK.TXT'), need=[('KEYFEED was here 1234 ABC xyz!', 'saved file lacks the typed line')], pass_text='menu opened line saved EDIT exited')
        L += [':T' + nn, se(nn, sid, FAIL, 'KEYFEED script never finished'), 'GOTO N' + nn, ':K' + nn, se(nn, sid, FAIL, 'KEYFEED reported a failed wait'), 'GOTO N' + nn]
        return L + end
    if sid == 'FDV':
        L += start + [dirline(sid), '\\FDTEST A /V', 'CD \\']
        # M13 (gate finding G1): FDTEST prints "RESULT /V: n of m tracks identical" (a space after the colon) and then ALL TRACKS IDENTICAL or NOT ALL IDENTICAL
        # (tools/benchkit/fdtest.asm m_vsum, m_vall, m_vnot). M12 looked for "RESULT /V:0 of", which can never match, so a 0 of 160 verify passed.
        L += verdict_chain(nn, sid, log('FDTEST.LOG'), need=[('RESULT /V:', 'no RESULT /V line'), ('ALL TRACKS IDENTICAL', 'not every track read identical')],
                           bad=[('NOT ALL IDENTICAL', FAIL, 'not all tracks identical')], pass_text='every track read identical')
        return L + end
    if sid == 'CAD':
        # M13 (iron 2026-10-10, K1): the reboot into the HIMEM phase is the 8042 pulse; the BIOS Ctrl-Alt-Del path is HUMAN item H11, so the card's verdict for this
        # step is COULD-NOT-RUN (SB.BAT :REBOOT), never PASS; the host refuses a PASS for it (bench-host, Step.cnr_only)
        L += start + ['COPY \\TOOLS\\CFG-HIM.SYS \\CONFIG.SYS > NUL', 'ECHO.> %s\\CFG.HIM' % RUN, 'ECHO.> %s\\X%s' % (RUN, nn), dirline(sid), 'BK S', RESET_CMD,
                      'REM only reached when the machine did not reset', 'CD \\', 'DEL %s\\X%s' % (RUN, nn), 'COPY %s\\CONFIG.ORG \\CONFIG.SYS > NUL' % RUN, 'DEL %s\\CFG.HIM' % RUN,
                      se(nn, sid, FAIL, 'no reset after 64h FEh'), 'GOTO N' + nn]
        return L + end
    if sid == 'CFGH':
        L += start + [dirline(sid), 'DEBUG < \\TOOLS\\XMS.SCR > XMS.LOG', 'MEM /C > MEMC.LOG', 'CD \\']
        L += verdict_chain(nn, sid, log('XMS.LOG'), need=[('AX=4380', 'XMS driver not present after reboot')], pass_text='XMS driver present')
        return L + end
    if sid == 'WINS':
        L += start + ['IF EXIST C:\\E1NOTE.TXT DEL C:\\E1NOTE.TXT', dirline(sid), 'KEYFEED \\TOOLS\\WINS.KEY', 'CD \\WINDOWS', 'WIN /S', dirline(sid),
                      'CALL \\TOOLS\\KFWAIT.BAT %s\\%s\\KEYFEED.LOG' % (BOOTDIR, sid), 'IF EXIST C:\\E1NOTE.TXT COPY C:\\E1NOTE.TXT . > NUL', 'CD \\',
                      'IF "%KFR%"=="TIMEOUT" GOTO T' + nn, 'IF "%KFR%"=="FAIL" GOTO K' + nn]
        L += verdict_chain(nn, sid, log('E1NOTE.TXT'), need=[('E1 notepad line one', 'Notepad file missing or wrong')], pass_text='3 DOS boxes Notepad saved exit')
        L += [':T' + nn, se(nn, sid, FAIL, 'KEYFEED script never finished'), 'GOTO N' + nn, ':K' + nn, se(nn, sid, FAIL, 'KEYFEED reported a failed wait'), 'GOTO N' + nn]
        return L + end
    if sid == 'BTOP':     # M13: TOPBENCH waits at its main menu and has no known unattended path to a one-shot benchmark (iron 2026-10-10): a HUMAN item, never started here
        return L + start + [se(nn, sid, HUMAN, 'run by hand see HUMAN.TXT H12'), 'GOTO N' + nn] + end
    if sid in ('BCPU', 'BLM', 'BSI'):
        folder, prog = {'BCPU': ('CHKCPU', 'CHKCPU'), 'BLM': ('LM60', 'LM60'), 'BSI': ('SI8', 'SYSINFO')}[sid]
        return L + kf_block(nn, sid, sid + '.KEY', ['CD \\BENCH\\' + folder, prog], pass_verdict=HUMAN, pass_text='returned to DOS numbers HUMAN')
    if sid == 'SHOW':
        L += start + ['CALL \\SHOWCASE.BAT Q', 'CD \\', se(nn, sid, HUMAN, 'images rendered see SHOWCASE.LOG'), 'GOTO N' + nn]
        return L + end
    if sid == 'XINT':
        L += start + [dirline(sid), 'ECHO attempt %ATT% started> X.LOG', 'IF NOT "%ATT%"=="1" GOTO X' + nn, 'KEYFEED \\TOOLS\\XREB.KEY', 'BK W 20', 'GOTO Y' + nn,
                      ':X' + nn, 'ECHO second attempt finished>> X.LOG', 'CD \\', se(nn, sid, PASS, 'second attempt completed'), 'GOTO N' + nn,
                      ':Y' + nn, 'CD \\', se(nn, sid, FAIL, 'fixture reboot did not happen'), 'GOTO N' + nn]
        return L + end
    if sid == 'XHANG':
        L += start + [dirline(sid), 'ECHO attempt %ATT% started> X.LOG', 'KEYFEED \\TOOLS\\XREB.KEY', 'BK W 20', 'CD \\', se(nn, sid, FAIL, 'fixture reboot did not happen'), 'GOTO N' + nn]
        return L + end
    if sid == 'XBAD':
        L += start + [dirline(sid), 'ECHO PASS T1 fine> X.LOG', 'ECHO FAIL T2 deliberate failure>> X.LOG', 'CD \\']
        L += verdict_chain(nn, sid, log('X.LOG'), need=[('PASS T1', 'no passing row')], bad=[('FAIL T', FAIL, 'deliberate failure row in log')], pass_text='unexpected pass')
        return L + end
    if sid == 'XNOLOG':
        L += start + [dirline(sid), 'REM this fixture never writes the log it is judged by', 'CD \\']
        L += verdict_chain(nn, sid, log('NEVER.LOG'), need=[('RESULT', 'no RESULT line')], pass_text='unexpected pass')
        return L + end
    if sid == 'FINISH':
        L += sb(nn, sid) + [dirline(sid), 'IF EXIST %s\\CONFIG.ORG COPY %s\\CONFIG.ORG \\CONFIG.SYS > NUL' % (RUN, RUN), 'IF EXIST %s\\CFG.HIM DEL %s\\CFG.HIM' % (RUN, RUN),
                            'ECHO MANIFEST %KIT% > \\RESULTS\\MANIFEST.TXT',
                            'ECHO CATEGORIES %KCAT% (A staged reproducibly built, B staged data-only, C deferred) >> \\RESULTS\\MANIFEST.TXT',
                            'ECHO DEFERRED (category C) \\DEMO4D.COM %s >> \\RESULTS\\MANIFEST.TXT' % DEFER_HYP]
        for b in range(1, MAX_BOOTS + 1):
            n = '%02d' % b
            L += [r'FOR %%F IN (\RESULTS\BOOT' + n + r'\*.CRC) DO TYPE %%F >> \RESULTS\MANIFEST.TXT']
        L += ['CD \\', 'TYPE \\HUMAN.TXT', se(nn, sid, PASS, 'config restored manifest written'), 'GOTO N' + nn]
        return L + end
    raise KeyError(sid)
