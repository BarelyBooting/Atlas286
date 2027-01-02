@ECHO OFF
REM SPDX-License-Identifier: MIT
PROMPT $P$G
PATH \;\DOS;\WINDOWS
SET TEMP=C:\WINDOWS\TEMP
REM Every boot: one record in \RESULTS\BOOTS.LOG (choice, time, 8042 status).
IF NOT EXIST \RESULTS\NUL MD \RESULTS
ECHO ==== BOOT, choice %CONFIG%>> \RESULTS\BOOTS.LOG
ECHO.|TIME>> \RESULTS\BOOTS.LOG
DEBUG < \TOOLS\I64.SCR >> \RESULTS\BOOTS.LOG
ECHO.
ECHO ====================================================
ECHO  ATLAS 286 BENCH CARD 5   boot menu: %CONFIG%
ECHO ====================================================
ECHO  TONIGHT        run order for this session
ECHO  AUTO           unattended tests, logs to \RESULTS
ECHO  WINS / WDOSX   Windows 3.1: WIN /S, or DOSX KRNL286
ECHO  EDIT           works; leave with Alt, then arrows (Alt+F is a known bug)
ECHO  FLOPRD x       read-only floppy test, x = A or B
ECHO  FLOPPY x       FORMAT + write + compare, scratch disk
ECHO  ATLTEST [/R]   BIOS tests on their own (18 rows; /R no CPU resets, /K no keyboard)
ECHO  F1TEST [/K /C]  keyboard tests: auto, /K type keys, /C Ctrl-Alt-Del
ECHO  FPUID, FDTEST x [/N /I /M /V /W], SHOWCASE [Q], BENCH name, MEM /C
ECHO.
