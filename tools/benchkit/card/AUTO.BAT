@ECHO OFF
REM SPDX-License-Identifier: MIT
REM Unattended bench run. Run once per boot-menu choice (1 and 2).
REM Everything goes to \RESULTS\(choice).LOG, appended, for reading on the PC.
REM Takes a few minutes. Keyboard not needed. ATLTEST resets the CPU 7 times
REM under choice 1 (expected; it resumes by itself).
C:
CD \
IF "%CONFIG%"=="" SET CONFIG=NOMENU
SET L=\RESULTS\%CONFIG%.LOG
ECHO ==================================================>> %L%
ECHO AUTO run, boot menu choice %CONFIG%>> %L%
VER>> %L%
ECHO.|TIME>> %L%
ECHO.|DATE>> %L%
ECHO [1/8] DEBUG: vectors, BDA, INT 1Ah time/date, 8042 status
ECHO ---- DIAG1 (vectors, BDA, INT 1Ah) ---->> %L%
DEBUG < \TOOLS\DIAG1.SCR >> %L%
DEBUG < \TOOLS\I64.SCR >> %L%
ECHO [2/8] MEM
ECHO ---- MEM /C ---->> %L%
MEM /C >> %L%
ECHO ---- MEM /F ---->> %L%
MEM /F >> %L%
ECHO [3/8] CHKDSK C: (read-only)
ECHO ---- CHKDSK C: ---->> %L%
CHKDSK C: >> %L%
ECHO [4/8] ATLTEST (resets the CPU under choice 1; that is expected)
ECHO ---- ATLTEST ---->> %L%
ATLTEST
TYPE ATLTEST.LOG >> %L%
COPY ATLTEST.LOG \RESULTS\AT-%CONFIG%.LOG >NUL
ECHO [5/8] F1TEST (keyboard, keys injected through the 8042)
ECHO ---- F1TEST ---->> %L%
F1TEST
TYPE F1TEST.LOG >> %L%
COPY F1TEST.LOG \RESULTS\F1-%CONFIG%.LOG >NUL
ECHO [6/8] Fractint, integer maths (no 287), VGA 320x200, saves a GIF
ECHO ---- Fractint integer: start ---->> %L%
ECHO.|TIME>> %L%
CD \FRACTINT
FRACTINT batch=yes video=F3 type=mandel maxiter=500 overwrite=yes savename=\RESULTS\FI%CONFIG%
CD \
ECHO ---- Fractint integer: end ---->> %L%
ECHO.|TIME>> %L%
ECHO [7/8] Fractint, floating point (uses the 287), saves a GIF
ECHO ---- Fractint float=yes: start ---->> %L%
ECHO.|TIME>> %L%
CD \FRACTINT
FRACTINT batch=yes video=F3 type=mandel maxiter=500 float=yes overwrite=yes savename=\RESULTS\FF%CONFIG%
CD \
ECHO ---- Fractint float=yes: end ---->> %L%
ECHO.|TIME>> %L%
ECHO [8/8] done
ECHO ---- AUTO run complete ---->> %L%
ECHO.
ECHO AUTO done. Results in \RESULTS\%CONFIG%.LOG and the FI/FF GIFs.
SET L=
