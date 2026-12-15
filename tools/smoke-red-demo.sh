#!/bin/bash
# SPDX-License-Identifier: MIT
# A3/A4: the RED demonstration of the smoke suite: deliberately broken builds and an empty population, each of which must make tools/smoke.py say RED / REFUSED. 86Box-only evidence for the S1 cases.
# Run from a CLEAN tree (the reports name the commit). One emulator at a time. About 45 minutes. Output: results/smoke/<date>-<hash>-RED-<switch>-selection/ per case, and the summary results/smoke/RED-DEMO-<date>-<hash>.txt
cd /d/Development/Atlas286-universal
export PYTHONIOENCODING=utf-8
H=$(python -c "import sys; sys.path.insert(0, 'tools'); import relcheck; print(relcheck.head7())"); D=$(date +%F)      # D248: the stamp width from tools/relcheck.py head7, as tools/smoke.py names its reports
OUT=results/smoke/RED-DEMO-$D-$H.txt
: > $OUT
say() { echo "$*" | tee -a $OUT; }
say "RED demonstration at $H ($D); each case: command, then the tool's own verdict line"
case_() {   # description, expected exit code, args...
  desc=$1; want=$2; shift 2
  say ""; say "== $desc"; say "   python tools/smoke.py $*"
  python -u tools/smoke.py "$@" 2>&1 | grep -E "^(VERDICT|EXPECT-RED|REFUSED|  s[01]/.*(FAIL|REFUSED|COULD-NOT-RUN|PASS))" | cut -c1-260 | tee -a $OUT
  rc=${PIPESTATUS[0]}
  say "   exit code $rc (wanted $want): $([ "$rc" = "$want" ] && echo AS-REQUIRED || echo NOT-AS-REQUIRED)"
}
# ---- harness only (no emulator)
say "== harness self-test"; python tools/smoke.py --selftest 2>&1 | tail -12 | tee -a $OUT
case_ "empty population: a suite that finds zero tests" 3 --s0 --tests-dir tools/smoke-fixtures/zero-tests --only '^s0/test_|^s0/suites'
case_ "empty population: no suites at all" 3 --s0 --tests-dir tools/smoke-fixtures/no-suites --only '^s0/test_|^s0/suites'
# ---- S0 with a RED switch
case_ "S0 RED -DNO_F1_KEYPAD (every Unicorn suite gets the switch)" 0 --s0 --red NO_F1_KEYPAD --expect-red
case_ "S0 RED -DBUG_WRITE_BDA_B0 (a private BDA byte at 40:B0: test_m9d2 AND the F3 audit test_f3 must fail)" 0 --s0 --red BUG_WRITE_BDA_B0 --expect-red
case_ "S0 RED -DBUG_F3_CMOS_RESERVED (POST writes a CMOS byte IBM lists reserved: the F3 audit test_f3 must fail)" 0 --s0 --red BUG_F3_CMOS_RESERVED --expect-red
# ---- S1 with RED builds (ami286 rows; one RED per row type)
case_ "S1 RED -DBUG_SMOKE_NOBOOT: INT 19h boots nothing -> boot, HIMEM/MEM, EDIT, WIN /S rows" 0 --red BUG_SMOKE_NOBOOT --expect-red --only '^s1/(build|candidate|boot/(ami-hd$|ami-hdcd-first|ami-flop)|himem-high-mem/ami286|edit/ami286|win-s/ami286)'
case_ "S1 RED -DNO_F1_KEYPAD: F1TEST rows (keys through the 8042)" 0 --red NO_F1_KEYPAD --expect-red --only '^s1/(build|f1test/ami286/plain)'
case_ "S1 RED -DNO_F1_GRAY: the KEYFEED words lose their E0h" 0 --red NO_F1_GRAY --expect-red --only '^s1/(build|a4/ami286/hw-words)'
case_ "S1 RED -DBUG_NOCHORD: Ctrl-Alt-Del through INT 09h does nothing (KEYFEED HW and F1TEST /C)" 0 --red BUG_NOCHORD --expect-red --only '^s1/(build|a4/ami286/hw-cad|cad-f1test/ami286)'
case_ "S1 RED -DBUG_SMOKE_DEAD09: INT 09h dead: HW words FAIL, BUF words still PASS (the BUF path goes around INT 09h)" 0 --red BUG_SMOKE_DEAD09 --expect-red --only '^s1/(build|a4/ami286/(hw-words|buf-words-bypass)|f1test/ami286/plain)'
case_ "S1 RED -DBUG_NO_PRIV_SIG: ATLTEST (T14 scans for the private block signature)" 0 --red BUG_NO_PRIV_SIG --expect-red --only '^s1/(build|atltest/ami286/plain)'
case_ "S1 RED -DBUG_FDSWAP: the floppy driver swaps the drives -> FORMAT row" 0 --red BUG_FDSWAP --expect-red --only '^s1/(build|format/ami286/A720)'
say ""; say "done"
