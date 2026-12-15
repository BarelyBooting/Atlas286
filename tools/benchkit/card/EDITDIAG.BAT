@ECHO OFF
REM SPDX-License-Identifier: MIT
REM EDIT hang diagnostics. Boot menu choice 1 (plain DOS).
REM Part 1 is logged to DIAG1.LOG. Parts 2 and 3 show on screen only,
REM so a hang cannot lose the log: photograph the screen.
ECHO Part 1: vectors, BDA, INT 1Ah time/date, DOS TIME/DATE...
DEBUG < \TOOLS\DIAG1.SCR > \DIAG1.LOG
ECHO.|TIME >> \DIAG1.LOG
ECHO.|DATE >> \DIAG1.LOG
ECHO Part 1 saved to DIAG1.LOG.
ECHO.
ECHO Part 2a: INT 16h AH=12h (extended shift status). If it stops,
ECHO press a key ONCE. Moves on = note it. Still stuck = photo, reset.
DEBUG < \TOOLS\DIAG2A.SCR
ECHO Part 2b: INT 16h AH=11h (extended key check). Same rule as 2a.
DEBUG < \TOOLS\DIAG2B.SCR
ECHO Part 2 done. Press a key to start EDIT (part 3; may hang).
PAUSE >NUL
EDIT \TONIGHT.TXT
