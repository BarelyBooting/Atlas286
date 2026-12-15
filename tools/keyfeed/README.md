<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# KEYFEED: scripted keystrokes for DOS programs on the Atlas 286 BIOS

Our own code (D2: nothing vendor-derived). `keyfeed.asm` -> `KEYFEED.COM`, a DOS TSR, about 11 KB resident.
Built with `"C:\Program Files\NASM\nasm.exe" -f bin -o KEYFEED.COM keyfeed.asm` (286 instructions only).

Why: 86Box ignores keystrokes posted to its Qt window by `tools\run-86box.ps1` (`-KeySeq`, `-Type`), so every
interactive step was could-not-run. KEYFEED runs inside the guest and feeds the keys itself.

## Use

    KEYFEED script.key

It compiles the script, prints `resident, script compiled to N bytes of ops`, and returns to DOS. From then on
it works from the timer tick (INT 08h, chained first), from INT 16h (AH=00/01/10/11, chained) and from INT 28h
(DOS idle). Syntax errors are reported with the line number and nothing goes resident. Only one copy at a time
(no double-load guard: do not load it twice).

## Two delivery paths (this is the important part)

| `MODE BUF` (default) | `MODE HW` |
|---|---|
| Writes the key word (scan, ASCII) into the BIOS ring (40:1A head, 40:1C tail, bounds 40:80/82), only when the ring is empty, one key per timer tick. Sets the Alt/Ctrl/Shift bits in 40:17 while the key is pending. | Sends make and break scan codes through the 8042 with command D2h ("write output buffer"): IRQ1 fires, the byte is at port 60h, **INT 09h runs**. Set-1 codes (the 8042 translation is on), E0 prefix for the arrow/Ins/Del/Home/End/PgUp/PgDn keys, modifier makes first and breaks last. |
| Reached by anything that reads through INT 16h or polls the BIOS buffer: DOS, COMMAND.COM, EDIT's text area. | Reached by anything: INT 16h readers (through the BIOS's own INT 09h), programs that hook INT 09h, programs that read port 60h. Also exercises the BIOS keyboard code, **and the BIOS's own limits** (below). |
| Misses: programs that hook INT 09h and read port 60h (EDIT's menus), anything that needs Ctrl-Alt-Del (the BIOS chord is in INT 09h). | Depends on the BIOS INT 09h: **it does not turn Alt+letter into (scan, 0)** (see Known BIOS finding), so Alt+letter reaches programs as the plain letter. |

`MODE BUF` and `MODE HW` can be switched anywhere in a script (compile-time, per following KEY/TEXT).
**EDIT's menus need both**: Alt+F in BUF mode (the BIOS would give 'f'), the menu letter in HW mode (EDIT ignores
the BIOS buffer while a menu is open). `scripts\t1-edit.key` does exactly that.

## Script language (one item per line; `;` or `#` or `REM` starts a comment; case-insensitive keywords)

    TEXT hello World!           typed characters, US layout, Shift added where needed (no Enter at the end)
    KEY Enter                   Enter Return Esc Escape Tab Backspace Space F1..F10 Up Down Left Right
                                PgUp PgDn Home End Ins Del; a single character is typed as given
    KEY Alt+F   KEY Ctrl+X   KEY Shift+F3   KEY Ctrl+Alt+Del  (modifiers Alt+ Ctrl+ Shift+, any combination)
    WAIT 18                     wait n timer ticks (18.2 per second, from 40:6C)
    TIMEOUT 910                 default timeout, ticks, for the WAITSCREEN lines that follow (default 1092 = 60 s)
    WAITSCREEN File  Edit       wait until this exact text (case-sensitive) is in the B800 text page (from the
                                page offset in 40:4E) or in B000; on timeout: counted as a failure and logged, script goes on
    LOG some text               append "[tick] text" to KEYFEED.LOG
    LOGSTATE                    log 40:17 shift flags, 40:1A head, 40:1C tail (diagnostic)
    DUMP                        log the whole text screen (trailing blanks trimmed, empty rows skipped)
    MODE BUF | MODE HW          see above
    REBOOT                      flush the log, 40:72 = 1234h, jump F000:FFF0
    END                         stop; logs "END PASS" or "END FAIL count=nnnn" (count of WAITSCREEN timeouts)

`TEXT`/`KEY` rules: one key is delivered per timer tick at most (about 18 keys per second); put `WAIT` between
steps that need the program to finish something. A script holds at most 6144 bytes of compiled ops (4 bytes per
BUF key, 3 per HW key) and 15000 bytes of source; TEXT/LOG/WAITSCREEN lines up to 200 characters.

## Log (`KEYFEED.LOG`, current directory at load time)

Opened (append) at load; written with INT 21h only when DOS is safe: InDOS = 0 and critical-error flag = 0, or
from INT 28h (DOS idle, which is where COMMAND.COM waits at the prompt). The writes run under KEYFEED's own PSP, are
committed (AH=68h) and use a private 512-byte stack. A line buffered when the machine is reset or killed before a
safe moment is lost (`REBOOT` waits up to 2 s for the flush). Pull the log off a stopped image with
`python tools\fatput.py get IMG KEYFEED.LOG out.txt`. `END PASS` means every WAITSCREEN was found; **a passing run is
only meaningful because a never-appearing text is logged `FAIL WAITSCREEN timeout` and `END FAIL`**
(`scripts\neg-waitscreen.key`).

## Limits (read before trusting a result)

- **Real mode only.** The hooks are real-mode IVT hooks. Windows 3.x Standard/386 and OS/2 run protected mode and
  take the keyboard themselves: KEYFEED reaches Windows only until it switches modes. Windows itself in Real mode
  or DOS programs under it: HW mode feeds IRQ1, which a real-mode Windows keyboard driver sees. Protected-mode
  Windows: the 8042 injection may still arrive (it is a hardware byte), but that is untested here, see docs\TOOL-KEYFEED.md.
- **BUF mode is invisible to anything that hooks INT 09h without chaining or reads port 60h** (EDIT's open menus,
  some installers). HW mode reaches those but needs a working 8042 `D2h` command (86Box has it; real 8042s and
  most clones have it; some chipsets' emulation does not).
- **Ctrl-Alt-Del cannot be done through the BIOS buffer** (BUF mode): the chord is recognised inside INT 09h on the
  make codes, and the buffer path never runs INT 09h. It works in HW mode (the BIOS sees Ctrl, Alt, E0 53 as a
  keyboard would) and `REBOOT` does the same warm start without the chord. After a reset KEYFEED is gone: if
  AUTOEXEC loads it again you get a reset loop; guard with a flag file (`IF EXIST C:\R.FLG`), see `runtest.py` use in
  docs\TOOL-KEYFEED.md.
- WAITSCREEN reads text mode only (a graphics screen has no text; Windows' graphical phase cannot be waited on).
  It scans one text page, 80x25 attribute-less, at one scan per tick.
- Key timing is ticks, not "when the program is ready". Slow phases need a WAITSCREEN on a message or a long WAIT.
- DF, flags and registers are preserved; the feeder switches to its own 512-byte stack. A program that runs with
  interrupts off for a long time sees no keys until it re-enables them.
- INT 21h from the timer path can in principle meet a non-DOS caller of INT 13h (BIOS not reentrant); the flush is
  therefore only attempted when InDOS is 0 or from INT 28h, which is what DOS programs do, not a proof.
- Alt+digit, Ctrl+arrow, Alt+Enter and similar BIOS-specific key words are not generated in BUF mode (emitted as the
  plain key); F11/F12 are not available.

## Known BIOS finding (not fixed here, found with this tool)

`src/core/svc.asm` `int09` translates a letter with Alt held through `kb_lo`/`kb_hi` like any other letter, so Alt+F
arrives as 'f' (ASCII 66h) instead of scan 21h, ASCII 00h. EDIT/QBASIC and anything that tests Alt-letter hotkeys by
(scan, 0) will not see them from a real keyboard on this BIOS. KEYFEED `MODE HW` reproduces it (EDIT typed "f"
instead of opening the File menu); `MODE BUF` works around it. Reported, not edited: the BIOS belongs to the main
checkout.

## Files

| file | what |
|---|---|
| `keyfeed.asm`, `KEYFEED.COM` | the TSR (the .COM is our own build of our own source) |
| `mkdisk.py` | image builder: copy of a DOS 6.22 HD image + KEYFEED + script + AUTOEXEC (uses `tools\m9c\mkhd.py`, `tools\fatput.py`) |
| `runtest.py` | build image, run 86Box via `tools\run-86box.ps1`, keep screenshot, pull `KEYFEED.LOG` and files off the disk |
| `scripts\*.key` | the scripts behind the evidence in docs\TOOL-KEYFEED.md |

Typical use:

    python tools\keyfeed\runtest.py LABEL ami286 75 tools\keyfeed\scripts\t1-edit.key ^
        --put EDIT.COM=build\EDIT.COM --put QBASIC.EXE=build\QBASIC.EXE --run "EDIT C:\KFTEST.TXT" --get KFTEST.TXT

(`EDIT.COM` and `QBASIC.EXE` are copied off the user's MS-DOS 6.22 Enhanced Tools disk 1 with `tools\fatput.py get`;
neither is committed.)

Fallbacks when KEYFEED cannot reach a program: Windows 3.x: unattended `SETUP /H:file.SHH` and WIN.INI `run=` (as in
docs\M9c.md), Windows to DOS via `EXITWIN`; installers with response files; programs run from AUTOEXEC with
command-line switches.
