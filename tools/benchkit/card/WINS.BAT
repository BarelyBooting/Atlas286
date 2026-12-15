@ECHO OFF
REM SPDX-License-Identifier: MIT
REM Normal Windows start, Standard Mode (WIN /S). Needs boot-menu choice 2.
REM 86Box hangs here; allow about a minute. Start/return logged to \RESULTS\WIN.LOG
IF "%CONFIG%"=="PLAIN" ECHO Reboot and pick choice 2 (HIMEM) in the boot menu first.
IF "%CONFIG%"=="PLAIN" GOTO END
ECHO ==== WINS (WIN /S) start, choice %CONFIG%>> \RESULTS\WIN.LOG
ECHO.|TIME>> \RESULTS\WIN.LOG
C:
CD \WINDOWS
WIN /S
CD \
ECHO ==== WINS returned to DOS>> \RESULTS\WIN.LOG
ECHO.|TIME>> \RESULTS\WIN.LOG
:END
