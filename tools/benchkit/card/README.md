<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# CF bench card scripts (own code)

Copy of the DOS batch files, CONFIG.SYS, run order and DEBUG scripts that sit on the PB686 bench CF card
(volume "PB686 BENCH"), as of the 2026-10-08 code review. Edit here, then copy to the card with CRLF line
endings (ASCII only). No Microsoft or other vendor files are in this folder: DOS itself, the benchmarks,
Fractint and Windows live only on the card and in <retail media folder>.

MS-DOS 6.22 limits to remember when editing: no IF /I, no redirection characters in REM lines,
ERRORLEVEL tests are ">=", labels are 8 characters.

## M12 unattended run (2026-10-09)
`card/m12/` (AUTOEXEC.BAT, CLEAN.BAT, CFG-HIM.SYS) plus the generated RUNALL.BAT, TOOLS\SB/SE/BOOT/KFWAIT/MK/KIT.BAT, the KEYFEED scripts and BK.COM are produced by
`python tools\benchkit\mkcard.py --rom-image <COMBINED image>` into `build\benchkit\M12-CARD\` (staging; not committed). Everything is checked by
`tools\benchkit\lintbat.py` (the checker for the limits listed above; before it there was none). Operation, contract and recovery: `docs\BENCH-M12-RUNALL.md`.
