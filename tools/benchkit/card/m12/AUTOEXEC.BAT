@ECHO OFF
REM SPDX-License-Identifier: MIT
PROMPT $P$G
PATH \;\DOS;\WINDOWS
SET TEMP=C:\WINDOWS\TEMP
IF NOT EXIST C:\WINDOWS\TEMP\NUL MD C:\WINDOWS\TEMP
CALL \TOOLS\KIT.BAT
IF EXIST \RESULTS\RUN\CFG.HIM SET CONFIG=HIMEM
IF "%CONFIG%"=="" SET CONFIG=PLAIN
REM Every boot: BOOT.BAT picks the boot number, makes \RESULTS\BOOTnn and records provenance.
CALL \TOOLS\BOOT.BAT
ECHO.
ECHO ====================================================
ECHO  ATLAS 286 BENCH CARD 6   unattended run   config %CONFIG%   boot %BN%
ECHO ====================================================
ECHO  RUNALL [SHOW] [FD]   unattended run of everything, see \BENCH.TXT
ECHO  CLEAN                move \RESULTS aside to start a new run
ECHO  TONIGHT, AUTO, WINS, WDOSX, FLOPRD x, FLOPPY x, FDTEST, F1TEST, BENCH name: as before
ECHO.
IF EXIST \RESULTS\RUN\DONE GOTO FIN
IF EXIST \RESULTS\RUN\GO GOTO RESUME
ECHO RUNALL starts by itself in 10 seconds. Press any key to stay at the prompt.
BK W 10
IF ERRORLEVEL 1 GOTO KEYPR
CALL \RUNALL.BAT
GOTO FIN
:RESUME
ECHO Resuming RUNALL after a reboot.
CALL \RUNALL.BAT
GOTO FIN
:KEYPR
ECHO Cancelled. Type RUNALL to start by hand.
:FIN
