@ECHO OFF
REM SPDX-License-Identifier: MIT
REM FLOPRD A  or  FLOPRD B : READ-ONLY test of any disk you already have.
REM Lists it, checks it, and reads every file. Log: \RESULTS\FLOPRD.LOG
REM If DOS says Not ready reading drive, press A (Abort), then Ctrl-Alt-Del.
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
SET L=\RESULTS\FLOPRD.LOG
ECHO ==================================================>> %L%
ECHO FLOPRD %D%, boot menu choice %CONFIG%>> %L%
ECHO.|TIME>> %L%
DIR %D%:\ /S >> %L%
CHKDSK %D%: >> %L%
ECHO ---- read every file (copied to a temp folder, then deleted) ---->> %L%
IF EXIST \RESULTS\FLOPRD\NUL DELTREE /Y \RESULTS\FLOPRD >NUL
MD \RESULTS\FLOPRD
XCOPY %D%:\ \RESULTS\FLOPRD\ /S >> %L%
DELTREE /Y \RESULTS\FLOPRD >NUL
ECHO ---- FLOPRD %D% complete ---->> %L%
ECHO.|TIME>> %L%
ECHO FLOPRD %D% done. See \RESULTS\FLOPRD.LOG
GOTO END
:USAGE
ECHO Usage: FLOPRD A   or   FLOPRD B   (read-only)
:END
SET D=
SET L=
