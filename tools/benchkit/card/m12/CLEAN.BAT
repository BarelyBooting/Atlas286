@ECHO OFF
REM SPDX-License-Identifier: MIT
REM CLEAN.BAT: start a new RUNALL. Moves \RESULTS to \OLDRES (copy it to the PC first). Refuses when \OLDRES exists.
IF EXIST \OLDRES\NUL GOTO BUSY
IF NOT EXIST \RESULTS\NUL GOTO NONE
IF EXIST \RESULTS\RUN\CONFIG.ORG COPY \RESULTS\RUN\CONFIG.ORG \CONFIG.SYS > NUL
REN \RESULTS OLDRES
ECHO Done: \RESULTS is now \OLDRES. CONFIG.SYS restored. Reboot to start a fresh run.
GOTO END
:BUSY
ECHO \OLDRES already exists. Copy it away and delete it first.
GOTO END
:NONE
ECHO No \RESULTS here.
:END
