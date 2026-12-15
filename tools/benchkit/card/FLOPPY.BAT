@ECHO OFF
REM SPDX-License-Identifier: MIT
REM FLOPPY A  or  FLOPPY B : FORMATS the disk in that drive, then writes,
REM reads back and compares. SCRATCH DISKS ONLY. Log: \RESULTS\FLOPPY.LOG
REM Stops at once if FORMAT fails (no blind copying onto a dead disk).
SET D=
IF "%1"=="A" SET D=A
IF "%1"=="a" SET D=A
IF "%1"=="A:" SET D=A
IF "%1"=="a:" SET D=A
IF "%1"=="B" SET D=B
IF "%1"=="b" SET D=B
IF "%1"=="B:" SET D=B
IF "%1"=="b:" SET D=B
IF "%D%"=="" GOTO USAGE
C:
CD \
SET L=\RESULTS\FLOPPY.LOG
ECHO.
ECHO This will ERASE the disk in drive %D%:. Ctrl-C now to stop.
ECHO Use a HIGH-DENSITY disk: 1.44 MB in A:, 1.2 MB in B: (DD disks fail).
PAUSE
ECHO ==================================================>> %L%
ECHO FLOPPY %D%, boot menu choice %CONFIG%>> %L%
ECHO.|TIME>> %L%
ECHO Answer FORMAT's questions on screen (Enter, then N at the end).
FORMAT %D%: /U /V:ATLASTEST
IF ERRORLEVEL 1 GOTO BAD
ECHO ---- after FORMAT: DIR and CHKDSK ---->> %L%
DIR %D%: >> %L%
CHKDSK %D%: >> %L%
ECHO ---- write two files ---->> %L%
COPY \ATLTEST.COM %D%:\ >> %L%
COPY \DOS\SCANDISK.EXE %D%:\ >> %L%
ECHO ---- compare floppy copies with the CF originals ---->> %L%
FC /B \ATLTEST.COM %D%:\ATLTEST.COM >> %L%
FC /B \DOS\SCANDISK.EXE %D%:\SCANDISK.EXE >> %L%
ECHO ---- read back to the CF and compare again ---->> %L%
COPY %D%:\SCANDISK.EXE \RESULTS\FLOPBACK.TMP >> %L%
FC /B \DOS\SCANDISK.EXE \RESULTS\FLOPBACK.TMP >> %L%
DEL \RESULTS\FLOPBACK.TMP
DIR %D%: >> %L%
ECHO ---- FLOPPY %D% complete ---->> %L%
ECHO.|TIME>> %L%
ECHO.
ECHO FLOPPY %D% done. Look for "no differences encountered" in \RESULTS\FLOPPY.LOG
GOTO END
:BAD
ECHO ---- FORMAT FAILED (exit code 1 or more), copy and compare steps SKIPPED ---->> %L%
ECHO.|TIME>> %L%
ECHO.
ECHO FORMAT FAILED. Nothing was copied. Press Ctrl-Alt-Del before the next floppy test.
GOTO END
:USAGE
ECHO Usage: FLOPPY A   or   FLOPPY B   (formats that disk!)
:END
SET D=
SET L=
