@ECHO OFF
REM SPDX-License-Identifier: MIT
REM Standard Mode Windows without WIN.COM (DOSX KRNL286), the route that
REM worked in 86Box. Needs boot-menu choice 2. Logged to \RESULTS\WIN.LOG
IF "%CONFIG%"=="PLAIN" ECHO Reboot and pick choice 2 (HIMEM) in the boot menu first.
IF "%CONFIG%"=="PLAIN" GOTO END
ECHO ==== WDOSX (DOSX KRNL286) start, choice %CONFIG%>> \RESULTS\WIN.LOG
ECHO.|TIME>> \RESULTS\WIN.LOG
SET windir=C:\WINDOWS
C:
CD \WINDOWS
C:\WINDOWS\SYSTEM\DOSX.EXE KRNL286
CD \
ECHO ==== WDOSX returned to DOS>> \RESULTS\WIN.LOG
ECHO.|TIME>> \RESULTS\WIN.LOG
:END
