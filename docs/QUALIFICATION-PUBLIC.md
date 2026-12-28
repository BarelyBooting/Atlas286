<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Qualification report, v0.9.0-rc.1

Status: final for v0.9.0-rc.1 (2026-12-15). Each result carries its evidence class: [I] real hardware, [E] 86Box emulator, [U] CPU model (Unicorn), [S] static or source review. A check that could not run is reported as could-not-run and never counted as a pass. Source of the facts below unless stated: `docs/QUALIFICATION-0.9.md` (desk results of 2026-12-13, run on the 0.9 baseline `e6d124ba`).

## 1. Reproducible build [S]/[U]

- Command: `python tools/build.py boards/pb686 --release` then `python tools/verify-build.py build/pb686`. A release build refuses a dirty tree and names its commit.
- A second checkout of the same commit built the same SHA-256 (recorded in `docs/QUALIFICATION-0.9.md`, 2026-12-13). CI repeats this on every push (`.github/workflows/ci.yml`, step "Same commit builds the same image").
- Release image identity: version `0.9r1`. The images attached to the `v0.9.0-rc.1` release are built from the tagged commit and carry its short hash and date in the banner: `Atlas 286 (universal) 0.9r1 (2026-12-15 42ad5d5 RELEASE)`. Their SHA-256 sums are in the release's `SHA256SUMS`.
- Corrected 2026-12-19: until then the line above gave `Atlas 286 (universal) 0.9r1 (2026-12-14 6350fda RELEASE)` as its example. That is the banner of the images the emulator ran, listed next. The published banner was read from the published `COMBINED` file.
- Three builds are named in this report and are kept apart: `af60eb3` ran on the PB686 with One ROMs (section 8), `6350fda` ran in the emulator (section 6), and `42ad5d5` is the published set, built and checked by CI, with no recorded PB686 or emulator run of its own. Neither test result belongs to the published files.
- The emulator and test runs in this report used the images of the public export `6350fda` (SHA-256):
  - `RELEASE-0.9r1-6350fda-ATLAS286-PB686-COMBINED.BIN` `280d96e7f30ca87ec20b5e10beeee502906be7c9a13c301b34450620ae558c23`
  - `RELEASE-0.9r1-6350fda-ATLAS286-PB686-U41-LOW-EVEN.BIN` `64e2b4bb96a7c0e6d4d1da29c6948e123cbafe15cb25e0f135d33d4acad1b80b`
  - `RELEASE-0.9r1-6350fda-ATLAS286-PB686-U40-HIGH-ODD.BIN` `9ce64de4ef39ca577ec1f983d5c7c95e61e22f56b4b313d53e5b568b278273db`
  - `RELEASE-0.9r1-6350fda-AMIC206.BIN` `d4257c59718f81f9ebf0fcba4e9fa207ea3029daaa5ad3b96120f38e21e6fdc4`
- Later commits changed only documents, tests and test tools, not `src/` or `boards/`. The released images differ from these only in the identity fields (commit stamp, date, and the balance bytes that keep the ROM checksum right). This was checked before release by building both trees and comparing the images byte for byte: only the commit stamp and its date, the balance bytes and the last byte differ, and builds without a commit stamp are identical.

## 2. Automated tests [U]

Desk run of 2026-12-13 on the 0.9 baseline, Unicorn models. Counts are as recorded in `docs/QUALIFICATION-0.9.md`; each is the PASS-line count of the suite named.

| Area | Result |
|---|---|
| The 13 fixes (`test_m19_review`, `test_regfuzz`, `test_regfuzz2`) | 35, 26 and 47 pass |
| Storage integrity (nine suites, `docs/QUALIFICATION-0.9.md`) | all pass |
| Floppy (five suites) | all pass |
| A20 and reset (six suites) | all pass; `test_m13_iochk` prints 16 pass and 4 deliberate RED fails, as its recorded baseline says |
| ROM layout and CPU (six suites, including the no-386-opcode scan) | all pass |
| Release identity (`test_m12_release`, `test_m16_identity --fast`, `verify-build`) | pass |
| Fast loop (`python tools/m16_test.py fast`) | 7 pass, 0 fail, 0 could-not-run |
| CI subset | GitHub Actions runs every suite in `.github/ci-suites.txt` in three shards on each push, with the same judge as the full run. The release is published only after the run on the tagged commit shows 0 FAIL and 0 could-not-run; the release notes link that run. |
| Full suite | Every test file in the public tree (155), run on clean copies of the public export on 2026-12-14 (18:24 to 21:37 PST), judged by `tools/ci_suites.py` with the same rules as CI: 140 PASS, 0 real failures, 14 could-not-run (section 2a lists them and why). The runner listed `test_m11b` as FAIL. That is a counting effect: its could-not-run controls change its expected number of deliberate RED lines. Its own summary line says `failed=False all_red_caught=True`, and in the private tree, where every control can run, it passes (146 PASS, 33 of 33 RED caught, exit 0, 2026-12-14). Command: `python tools/ci_suites.py <list>` with every `tests/test_*.py` in the list. |
| `test_m11b` (Setup, boot order, RTC and CMOS rules) | Negative controls: 33 guards driven both ways, all caught. 146 PASS lines, exit 0, `all_red_caught=True`, 0 could-not-run, 8 min 13 s on 2026-12-13 [U]. Raw log: the suite prints each deliberate RED partner as a `FAIL` line by convention, directly followed by a `PASS RED ... caught <guard>` line. These 33 lines are not failures and are not extra passes. The authoritative result is the exit code and the last `SUMMARY` line. The record of that run is an internal engineering record, not published. |

## 2a. What the public tree cannot run

These are the checks that need something the public repository does not carry. None of them counts as a pass. Two kinds are kept apart:

- Historical comparison: the check compares today's build with an old private commit, a private reference set or a private record. It guards how the project got here more than what the ROM does now.
- Ongoing coverage kept private: the check tests current behaviour but needs a file that cannot be published (third-party code, retail media, bench records).

Test files that run in the public tree with some rows could-not-run (full run of 2026-12-14):

| Test | What cannot run | Why | Kind |
|---|---|---|---|
| `test_m12_storage` | 1 RED control (86 checks pass) | builds an old help text from a private commit | historical comparison |
| `test_m15_a1`, `test_m15_b3` | group N | byte identity with a private milestone build | historical comparison |
| `test_m15_c22` | the design-document half of one requirement (22 checks pass, including its image-against-model half) | the design document is a private record | historical comparison |
| `test_m15_entries` | 4 rows (36 pass) | compare with old private builds | historical comparison |
| `test_floppy_m9f` | 2 RED controls (36 pass) | build old tools from a private commit | historical comparison |
| `test_m16_identity`, `test_m17_identity` | all | compare with a private reference set of earlier builds | historical comparison |
| `test_m18_version` | 1 row (21 pass) | the same private reference set | historical comparison |
| `test_m11b` | 11 of 33 RED controls (146 PASS in the private tree) | compare with an older private image and a private record | historical comparison |
| `test_m17_kbrline` | 10 wording rows (18 pass) | check the text against private ruling records | historical comparison |
| `test_m17_fps1` | W1 (74 pass) | checks the message texts against a private spec | historical comparison |
| `test_m15_r03` | the older bench-log rows (14 pass) | need recorded bench logs | ongoing coverage kept private (bench records) |
| `test_m14_memsoak` | the 5 86Box rows (5 pass) | need DOS rig disk images built from retail media | ongoing coverage kept private (retail media) |
| `test_m9e_ati` | all | runs a real ATI VGA Wonder option ROM, which is third-party code | ongoing coverage kept private (third-party payload) |

Test files not in the public tree at all (18 of 173; the reason for each is in internal engineering record, not published, lines starting `x tests/`):

- Historical comparison (7): `test_m12_benchkit`, `test_m11b_nogit`, `test_m14_t6r`, `test_m14_t8`, `test_m9d2`, `test_s1_geometry`, `test_m18_identity`. They read old private commits, tags or records.
- Private records and documents (7): `test_m12_matrix`, `test_m16_matrix`, `test_m15_a4w`, `test_m15_authpending`, `test_m15_safehw_report`, `test_m15_switchmatrix`, `test_m12_selftest`. They check documents or bench logs that are not published.
- Private tools and the bench (4): `test_publication_audit`, `test_m18_release_export`, `test_m16_bench`, `test_bench_stoppath`. They test tools that are not published.

`test_m9d` was once recorded as a failure. It was a fault in the test's own expectation, not in the ROM. The record, the corrected two-pattern measurement and its controls are kept in the private engineering record.

## 3. Negative controls [U]

A test that decides something is shown to fail when the thing it guards is broken. Many suites build a deliberately broken image (a RED build) and print the guard's failure as a `FAIL` line, then a `PASS RED ... caught` line. The log shows them as FAIL by convention. They are counted here as negative controls, never as failures and never as passes. Judge a suite by its exit code and its SUMMARY line. The recorded count of deliberate lines is in `tools/smoke-baseline.json`; an unexpected FAIL line (a different count, or a non-zero exit) is a real failure. `python tests/test_m19_review.py --red` drives each fix's control: 10 of 10 RED builds caught (desk run 2026-12-13). Many other suites carry `-DBUG_*` red builds that the test runner (`tools/m16_test.py`) runs on its extended path. `test_m11b`: 33 guards, all caught (see section 2). In the full run of 2026-12-14 the suite logs hold 1,174 `PASS RED` lines and 488 `RED-CAUGHT` or `CAUGHT` lines (`grep -c '^PASS RED'` and `grep -cE '^(RED-CAUGHT|CAUGHT)'` over the per-suite logs). Suites word their controls differently, so read these as a floor, not an exact total.

## 4. Register fuzzing [U]

`tests/test_regfuzz.py` and `tests/test_regfuzz2.py` pass (26 and 47 checks, desk run 2026-12-13). The fuzzing found two issues (RF1, RF2: INT 10h and others), fixed in the 13 fixes. Both passed again in the full run of 2026-12-14 on the public tree (26 and 47 PASS).

## 5. Historical failure dispositions

The open faults on the one test machine are E1 (IOCHK halts) and P1 (RAM parity at a repeating offset); neither is closed (`docs/KNOWN-LIMITATIONS.md`). Earlier failures in the test record were test-side or environmental where the record says so. Failures found while qualifying this release candidate, 2026-12-14 and 15. None was in the ROM:

- `test_m15_a1`, `test_m15_b3`, `test_m15_c22`: crashed or failed in the public tree because they reach for a private commit or document. They now report those rows as could-not-run and run everything else.
- `test_b3`, `tools/serial/rs232-suite.py`: still expected the old CMOS checksum message after it was reworded for the provenance ruling. Updated.
- `test_f3`: an ownership table in `tools/f3/ibm_maps.py` was out of date (it also failed on the tested build `af60eb3`). Updated.
- `test_mutscore`: the export's name sanitiser changed two strings the test looks for. The tool and test now use the public wording.
- `test_m17_fps1`: crashed in the public tree because its spec file is private. W1 now reports could-not-run; the other 74 checks run and pass.
- The floppy FORMAT smoke rows in 86Box (`tools/m9e/fmt86.sh`, `tools/smoke.py`): 8 of 8 failed because the second test file was a private program that the export had renamed. The script now generates its own 264 KB test file. Rerun: 8 of 8 pass, with both files read back and compared on the host.
- The 86Box storage rows: the lane's own judge expected 7 file compares where the test makes 5. Rejudged by a corrected judge that was driven both ways; all 4 pass. The original verdicts are kept.
- `test_m9d`: an earlier failure was a fault in the test's expectation, not the ROM (see section 2a).

Deferred on purpose: FD55AA (POST boot-sector rule), the IBM 5170 work and all other later changes (`CHANGELOG.md`).

Note added 2026-12-19, outside this qualification: the IBM 5170 work is a private development build that is not published. It has since been tested in an emulator only, and no physical 5170 has run it. Those tests are not part of the v0.9.0-rc.1 qualification and nothing in this report rests on them. They are described in [Compatibility](COMPATIBILITY.md#tier-3-development-tier).

## 6. Emulator [E]

86Box 6.0 (build 9001), run on 2026-12-14 and 15 with the release images of the public export (`6350fda`; the ROM source has not changed since). Two machines: `ami286` with the 86box-neat image, and `pb286` with the PB686 image pair. MS-DOS 6.22 throughout. A row counts for both machines only where it says so. The reset sequence and the cold-boot run were made on `pb286`; there is no such log for `ami286`.

| Scenario | Result |
|---|---|
| Smoke group A (boot from hard disk, CD-ROM and floppy, El Torito; HIMEM with DOS=HIGH; EDIT; `WIN /S`; ATLTEST plain and under HIMEM; F1TEST keyboard suite) | 29 PASS, 0 FAIL, 0 could-not-run. ATLTEST under HIMEM skips 7 tests that HIMEM blocks; a skip is not a pass. |
| Smoke group B (identity rows, A4 buffer and Ctrl+Alt+Del rows) | 13 PASS, 0 FAIL, 0 could-not-run |
| Floppy FORMAT, 1.44M, 720K, 1.2M and 360K on both machines: format, CHKDSK, an 18 KB and a 264 KB file written to the new disk, read back and compared in the guest and on the host | 8 of 8 PASS (rerun on 2026-12-15 after the test-file fix in section 5; the first run failed 8 of 8 for that reason) |
| Storage on both machines, plain and with HIMEM: copy, compare, subdirectory, rename, delete, CHKDSK, then a warm reboot that must keep the BIOS private data, then the files compared again in the guest and by SHA-256 on the host | 4 of 4 PASS by the corrected judge (the first judge expected 7 compares where the test makes 5; both verdicts are kept in the record) |
| Reset sequence on `pb286`: 100 resets in a row (99 warm and 1 cold), then a file compare | PASS: 100 resets, 99 warm and 1 cold as planned, compare OK, 639 KB conventional every time |
| Cold boots on `pb286`, a separate run: 50 cold boots (25 per set) | 50 of 50 PASS on the runner's checks. The full logs were kept for 4 of them, and a stricter line-by-line check passes on those 4. |
| `tests/test_m18_86box.py` | 7 PASS and 5 deliberate faults caught, exit 0 |

Corrected 2026-12-19: the reset row was headed "100 warm reboots in a row, then a file compare", which did not match its own result (99 warm and 1 cold), and neither that row nor the cold-boot row named its machine. The run records name `pb286` for both. The results are unchanged.

All of this is emulator evidence [E]. 86Box models these machines; it is not the hardware.

## 7. Operating-system smoke tests [E]/[I]

An earlier release candidate (`8fce8b8`, 2026-10-30) ran MS-DOS 6.22 and Windows 3.1 standard mode on the PB686 [I], recorded in internal engineering record, not published. That is not the rc.1 image. For this release candidate [E]: MS-DOS 6.22 boots and runs on both 86Box machines (section 6). Windows 3.1 was installed unattended (`SETUP /H`) on `ami286` with the release image, in 8.5 minutes. The standard-mode walk then passed on both machines: `WIN /S`, Program Manager, three DOS boxes opened and closed, a line typed into Notepad and saved, File Manager, and a clean exit to DOS. The host found the saved file with the right text. An earlier attempt failed at the Notepad step because it used a smaller Windows image without Notepad; with a full install it passes. No operating system was run on real hardware with the rc.1 image beyond the boot to DOS in section 8.

## 8. Physical qualification [I]

One board, one unit: the owner's Packard Bell PB686 with a pair of One ROMs. All runs are from 2026-12-13. Counts come from the maintainer's run records, derived by counting capture files and their verdicts. The four parts below are kept apart on purpose.

(a) Successful physical tests on the final tested image `af60eb3` (banner `Atlas 286 (universal) 0.9r1 (2026-12-13 af60eb3 RELEASE)`, ROM CRC 76DCD398):

- Both One ROMs programmed and read back exactly, 0 differing bytes.
- Identity banner correct, 639 KB conventional memory, CMOS valid.
- ROM CRC read from DOS matches the combined image.
- ATLTEST: 17 PASS, 0 FAIL, 0 SKIP. Its Ctrl+Alt+Del item is manual and was not run.
- FPUID: PASS.
- 2 cold boots (power cycled) and 5 warm resets (DEBUG jump to FFFF:0 with the warm-boot flag), all clean and all reaching a DOS prompt.
- Not clean: 1 cold-flag soft reset and 1 warm reset ended in IOCHK, see (d).
- Not recorded for the final image: Setup open and save, the F10 menu, keyboard and floppy checks.

(b) Historical engineering results on the earlier image `e6d124b`. This is a different build and none of it counts for the final image: programming exact, ATLTEST 17/0/0, FPUID PASS, 19 clean cold boots (3 of them power-cycle checks of the bench, with the serial console answering each time), 53 clean warm resets, and 1 warm reset that ended in IOCHK.

(c) Final-image endurance gate: not passed. The plan in `docs/QUALIFICATION-0.9.md` is 20 cold and 20 warm boots with the release image. It stopped after its first cycle when the bench's limit of 3 IOCHK events per day was reached. The owner waived it for publication of this release candidate. Waived is not passed.

(d) E1, observed on this one board: 3 IOCHK events on 2026-12-13, 1 on the earlier image and 2 on the final image. The cause is unattributed. The owner accepts it as nonblocking. The offline examination had limits. It was a reading of our own source and found no Atlas defect. The address in the final-image reports, F000:896E, is the return of the serial-console poll in the "Press DEL" wait loop, so it says where the CPU was waiting, not where the fault came from. Port 61h bit 6 is the ISA I/O channel check, not RAM parity. A timing interaction between Atlas and this board is not ruled out. The two images were not compared from the same cold start. The result says nothing about whether the board is faulty. P1 stays open as recorded in `docs/KNOWN-LIMITATIONS.md`.

The released images are not byte for byte the image tested on the PB686. Compared with `af60eb3` they differ in two places: the CMOS checksum warning, reworded for the provenance ruling ("CMOS check failed: defaults restored. See Setup.", in the same slot, with no code moved), and the identity fields (commit hash and date in the banner, the BIOS date, and the balance bytes that keep the ROM checksum right). On the `6350fda` images that is 51 of 65,536 bytes, measured with a byte compare of the combined images. No other byte differs. The reworded message has passed the test suites and the emulator runs above, but it has not run on the PB686.

Still planned and not run: the E1/P1 diagnostic order (reseat, remove the parity RAM card, measure the rails under load). The bench is parked, so no further hardware runs are scheduled for this release candidate. Community hardware reports go to GitHub Issues: [hardware compatibility form](https://github.com/BarelyBooting/Atlas286/issues/new?template=hardware-compatibility.yml).

## 9. Limitations

- One real board, one unit, with an open fault whose cause is not found.
- Most checks are on models. The model and the code were written by the same kind of author and can share a mistake (`docs/AI-DEVELOPMENT.md`).
- No independent human code review is recorded.
- ATAPI, El Torito and the second IDE channel: emulator only. 2.88 MB floppy: model only.
- The burned-chip (EPROM) path has not been qualified for 0.9; the bench used One ROMs.

## 10. Checksums

The SHA-256 of every release file is in `SHA256SUMS`, attached to the `v0.9.0-rc.1` release and generated by `sha256sum` when the files are built. The images used for the tests in this report are listed in section 1.
