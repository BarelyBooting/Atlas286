@ECHO OFF
REM SPDX-License-Identifier: MIT
REM BENCH name : runs one of the period benchmarks from its own folder, so it finds
REM its data files. Names: CHKCPU, LM60, SI8, TOPBENCH. Start and return are logged
REM to \RESULTS\BENCH.LOG; if the machine hangs, the log shows which one.
SET B=
IF "%1"=="CHKCPU" SET B=CHKCPU
IF "%1"=="chkcpu" SET B=CHKCPU
IF "%1"=="LM60" SET B=LM60
IF "%1"=="lm60" SET B=LM60
IF "%1"=="SI8" SET B=SI8
IF "%1"=="si8" SET B=SI8
IF "%1"=="TOPBENCH" SET B=TOPBENCH
IF "%1"=="topbench" SET B=TOPBENCH
IF "%B%"=="" GOTO USAGE
C:
CD \BENCH\%B%
ECHO ==== BENCH %B% start, choice %CONFIG%>> \RESULTS\BENCH.LOG
ECHO.|TIME>> \RESULTS\BENCH.LOG
IF "%B%"=="CHKCPU" CHKCPU
IF "%B%"=="LM60" LM60
IF "%B%"=="SI8" SYSINFO
IF "%B%"=="TOPBENCH" TOPBENCH
CD \
ECHO ==== BENCH %B% returned to DOS>> \RESULTS\BENCH.LOG
ECHO.|TIME>> \RESULTS\BENCH.LOG
GOTO END
:USAGE
ECHO Usage: BENCH CHKCPU   or   BENCH LM60   or   BENCH SI8   or   BENCH TOPBENCH
:END
SET B=
