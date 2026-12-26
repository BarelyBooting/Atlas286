<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# 0.9 physical qualification plan (2026-12-12)

**Plan only. Nothing here is authorized to run.** Every step needs the owner's separate authorization and the owner at the board. The old rules for unattended hardware runs are suspended; their limits (plug first, live monitoring, 09:00 to 21:00, last power-on 20:15, three IOCHKs a day, AUTHORIZED back to "no" afterwards) apply as conditions of any authorization given.

## Before the session (desk, done or pending)

| Item | State |
|---|---|
| Release image built, `verify-build` says VERIFIED, SHA-256 recorded | pending |
| Targeted regression tests pass on the release commit | done 2026-12-13, results below |
| Image written to the One ROM pair and read back exact | owner or authorized step |

## Order on the board

1. **Reseat**: socketed chips, RAM, cards, connectors. Then observe.
2. **Card out**: remove the DFI parity RAM board and test the base machine.
3. **Rails under load**: measure +5 V and +12 V at the board during boot and disk activity.
4. Only if justified by 1 to 3: repair or recap.

E1 and P1 are not closed without evidence from this sequence. A power-supply fault is a hypothesis.

## Acceptance for 0.9

- 20 cold boots and 20 warm boots with the 0.9 image, each recorded with IOCHK yes or no.
- DOS boots from the CF card; Setup opens and saves; the F10 menu works; keyboard and floppy basics.
- A could-not-run is recorded as such and never counted as a pass.

Not required for 0.9: burned-chip qualification (that is a 1.0 gate), other boards.

## Iron results, 2026-12-13 [I]: PB686 platform qualification on One ROMs (partial)

What this is: measurements on the PB686 with the 0.9 candidate e6d124b in the One ROM pair, run under a one-session authorization from the owner (scope: power and One ROM programming; no card, floppy or CMOS writes; it has expired). It is platform qualification on One ROMs. It does NOT satisfy the 20 cold plus 20 warm boot gate above, and burned-EPROM qualification is a separate, later 1.0 requirement. E1 and P1 are not closed by it. Evidence root: `<private work folder>` (`results.txt` lines from 10:32 on 2026-12-13, run folders under `runs\2026-12-13\`). Image: combined SHA-256 `5d6832cf7b0dee554a29aa6b07895efe0038f3a49c6917e30abf5e32519f53fc`, CRC-32 `F70AF417`.

| Step (2026-12-13, PST) | Result [I] | Evidence |
|---|---|---|
| Programming, plug OFF confirmed first (10:32) | Both units read back exact: 32768 / 32768 bytes, 0 differing bytes, `EXACT MATCH: True`; U41 `0a6ec187e8582193`, U40 `c22e95b4b4dfefca` | `progr09-103230\prog-unit1-r09.txt`, `prog-unit2-r09.txt` |
| Plug self-test, 3 cycles (10:33 to 10:37) | Plug state and COM1 state agreed in every state (OFF: silent; ON: banner, prompt, VER answered); webcam gave no frame (ffmpeg rc 127), not needed for the result | `plugtest-103338\` |
| Identity after cold boot (10:38) | Banner `e6d124b RELEASE`, 639 KB, CMOS valid, A20 ok, flag held | `r09id-103810\cold1.txt` |
| ROM CRC from DOS (`BK R 0`) | `F70AF417`, matches the combined image | `romcrc.txt` |
| ATLTEST | 17 PASS, 0 FAIL, 0 SKIP | `atltest.txt` |
| FPUID | PASS (387-class core; IRQ13 reached INT 02h through the BIOS) | `fpuid.txt` |
| Warm resets (DEBUG `-g=ffff:0`) | 3 executed and passed (warm 1, 2, 3); warm 4 ended in an IOCHK; warm 5 and the two cold-flag resets were never executed | `warm1.txt` to `warm4.txt` |
| Cold boots reaching the prompt | 4: plugtest cycles 1, 2, 3 (ON boots) plus the r09id cold boot | `plugtest-103338\c1-boot.txt` to `c3-boot.txt`, `cold1.txt` |

Counts, derived from the logs (commands: `grep -n "r09id\|plugtest" results.txt`, `grep -c "Press DEL"` on `warm1.txt` to `warm5.txt` and the cold files):

| Quantity | Planned | Executed on the powered machine | Passed | Not executed |
|---|---|---|---|---|
| Warm resets (r09id) | 5 | 4 | 3 (warm 1 to 3) | 1 stopped on IOCHK (warm 4); warm 5 never sent to a live machine |
| Cold-flag DEBUG resets (r09id) | 2 | 0 | 0 | 2 (coldr1, coldr2) |
| Cold boots with banner and prompt | not planned as a count | 4 (plugtest 3, r09id 1) | 4 | 0 |
| IOCHK events | | 1 | | |

The warm reset count discrepancy, resolved 2026-12-13: `results.txt` after 10:38 shows "warm5", "coldr1" and "coldr2" FAIL lines. Those are not boots. The script ran its reset helper in a subshell, so the stop after warm 4 (plug cut 10:39:52, "plug was True now False") did not end the row, and the later orders went to a powered-off machine (plug log "was False now False" each time; `warm5.txt`, `coldr1.txt`, `coldr2.txt` are 0 bytes). The correct statement is: 4 warm resets executed, 3 passed, 1 IOCHK. The script is fixed (`r09id.sh`; the faulty copy is kept as `r09id.sh.2026-12-13-subshell-bug`) and the stop path is checked by simulation only, in internal engineering record, not published [S]; that simulation drove no hardware.

The IOCHK: during POST after warm reset 4, at 10:39:53, the NMI handler logged `NMI: 61h=74 re-armed=34 at 8E81:2082 tick 000AA774`, then `NMI: IOCHK, scan at 0x9000:0000 (block 9)`, `POSTERR FB F NMI-IO`, and the halt text "I/O channel check (IOCHK) - system halted". Port 61h = 74h has the IOCHK bit set. The row stopped itself and cut the plug first. It is recorded as the 5th line of `e1-events.tsv` (`wc -l` gives 5 lines; I could not find an "event 15" numbering in that file or in `results.txt`, so the "event 15" in the dispatch is unverified). It is pre-recap and unattributed: not blamed on the firmware, the board or the supply without evidence. One IOCHK today; the three-a-day limit was not reached. Earlier IOCHK rows in the same file have the same `61h=74` signature (2026-11-18, 11-19, 11-26, 11-27).

Open: the 20 cold and 20 warm gate (not started), the fault diagnosis sequence (reseat, card out, rails under load), DOS 6.22 and Windows 3.1 on the card, Setup save, F10 menu, burned-pair qualification. The AUTHORIZED file was set back to "no" and the PB686 left OFF (confirmed in `results.txt` 10:45:20).

## Desk results (2026-12-13, emulator and CPU-model evidence only: [E] and [U], nothing on iron)

Run on the 0.9 baseline with the Unicorn models. Pass, fail and could-not-run are kept apart; no could-not-run is counted as a pass.

| Area | Suites | Result |
|---|---|---|
| The 13 fixes | test_m19_review (and --red), test_regfuzz, test_regfuzz2 | 35 pass, 10 of 10 RED caught; 26 pass; 47 pass |
| Storage integrity | test_m12_storage, test_m12_storage2, test_m14_a15, test_m15_stor, test_m15_fdstate, test_m15_safehw_dyn, test_m15_safehw_static, test_m17_stor1, test_m17_wdread | all pass (87, 64, 83, 16, 104, 657, 61, 14, 59) |
| Floppy | test_floppy, _m6b, _m9f, _m9g, _floppyx | all pass |
| A20 and reset | test_m15_resetmatrix, test_m17_a20chk, test_m7, test_m9d, test_m9d2, test_m13_iochk | all pass (test_m13_iochk 16 pass and 4 deliberate RED fails, as its baseline records) |
| ROM layout and CPU | test_m14_cpu286 (no 386 opcode), test_romlint, test_m17_floorcheck, test_m17_postcodes, test_m17_ramends, test_m17_basealias | all pass |
| Release identity | test_m12_release, test_m16_identity --fast, verify-build; second checkout builds the same SHA-256 | pass |
| Fast loop | m16_test fast | 7 pass, 0 fail, 0 could-not-run |

One finding was fixed on the way: test_m15_safehw_static refused the CMOS write that F-RTC-2 makes (register 0Ah) because its ledger did not list it; the ledger line was added from the candidate branch.

test_m11b prints 33 FAIL lines. The unmodified baseline prints the same 146 pass and 33 fail lines, so they are not caused by the 13 fixes. They were not investigated further and are not a pass.

Not run: the full suite, the 86Box matrix, any hardware. Two earlier failures were mine, not the firmware's: a build-date variable I had set confused test_m12_release, and test_m12_storage2 needs more than 20 minutes when the machine is busy.
