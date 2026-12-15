<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Atlas 286

An open-source PC/AT-compatible BIOS, written from scratch, for 286 machines. It is written in assembly. It boots DOS from an ATA hard disk or a CompactFlash card on a plain IDE port, so no XT-IDE option ROM is needed. It has its own ROM Setup, a memory test, a serial POST mirror, a small serial ROM monitor and a one-time boot menu.

Status: release candidate for 0.9 (v0.9.0-rc.1). This is a hobby project and a preview. It has been tested on one machine, the Packard Bell PB686. The final tested image programmed and read back exactly, and passed the identity, ROM CRC, ATLTEST and FPUID checks on that board, with 2 clean cold boots and 5 clean warm resets. The images in this release are that image with two changes: the CMOS checksum warning was reworded (same place, no code moved) and the identity stamp names the release commit. So the release files themselves have not run on the PB686. The planned endurance gate (20 cold and 20 warm boots) was not completed on the final image, and the owner waived it for this release candidate. The one test PB686 also has two open faults whose cause is not found: intermittent IOCHK halts (E1, three events on 2026-12-13, owner-accepted and nonblocking) and a RAM parity fault (P1). `docs/QUALIFICATION-PUBLIC.md` separates what ran on the final image from older results on an earlier build. Read `docs/KNOWN-LIMITATIONS.md` before you flash anything. The BIOS can leave a machine unable to start until you refit the old chips, so read `docs/INSTALL-AND-RECOVERY.md` first.

## What is supported

| Tier | Machines | Meaning |
|---|---|---|
| Tested on real hardware | Packard Bell PB686 (TI TACT82xxx chipset), with a pair of One ROMs | The final image passed the checks listed in `docs/QUALIFICATION-PUBLIC.md`. The endurance gate was not completed and was waived. Two open caveats (E1, P1). |
| Tested in an emulator | 86Box `ami286` (a NEAT board) | Builds and boots. This is an emulator model, not evidence about real boards. |
| Development tier | IBM 5170 | Work exists, not in this release, never powered on with Atlas. |
| Unsupported | Every other 286 board | Not tried. The same chipset does not make a board supported. |

The details, with the evidence behind each line, are in `docs/COMPATIBILITY.md`.

## Quick start

1. Read `docs/INSTALL-AND-RECOVERY.md`. Dump and keep your original BIOS before you do anything else.
2. Download the files from the release page and check them with `sha256sum -c SHA256SUMS`. Every line should say `OK`. With the source, `python tools/verify-build.py <folder>` re-checks an image against its manifest.
3. Program the U41 (even) and U40 (odd) files into two 27256-type ROMs or two One ROMs, read each back and compare, then fit them. The PB686 steps are in `docs/PROGRAMMING-AND-RECOVERY.md`.
4. At power-on you should see the Atlas banner, then `Press DEL to enter Setup, F10 for the boot menu`. Setup and the boot menu are described in `docs/USER-GUIDE.md`.

## Build it yourself

You need Windows, Python 3, NASM 3.02 and git. The tests also need `pip install unicorn==2.1.4 capstone==5.0.9`. From a clean checkout:

    python tools/build.py boards/pb686 --release
    python tools/verify-build.py build/pb686

The same commit builds the same image every time, so you can compare your SHA-256 values with the release's `SHA256SUMS`. More in `docs/BUILD.md`. The build has only been run on Windows; the repository's CI does the same on a GitHub Windows runner.

## Reading test output

Some suites build a deliberately broken image to prove a check can fail. Their raw output shows those as `FAIL` lines followed by `PASS RED ... caught`. They are negative controls, not failures. Judge a suite by its exit code and final `SUMMARY` line; `tools/ci_suites.py` and `tools/m16_test.py` do that for you.

## Risks

- A wrong image or a wrong chip order leaves the machine dead until you refit your original chips. Atlas has no rollback of its own.
- The 0.9 image was verified by tests, a CPU model and an emulator. On real hardware it is not yet fully qualified.
- Only the PB686 is supported. Other boards may fail to start or misbehave.
- You change a BIOS at your own risk. The licence disclaims all warranty.

## Where to report problems

Open an issue and pick the form that fits: firmware bug, hardware compatibility, OS compatibility or feature request. Hardware reports are welcome, working ones as much as failures: [hardware compatibility form](https://github.com/BarelyBooting/Atlas286/issues/new?template=hardware-compatibility.yml). Include the banner text and the SHA-256 of your ROM file. If a fault damaged hardware or corrupted data on a disk, do not post it publicly: follow `SECURITY.md`. To help, see `CONTRIBUTING.md`.

## Where things are

| Need | Read |
|---|---|
| What runs on what, with evidence | `docs/COMPATIBILITY.md`, `docs/HARDWARE.md` |
| Install, and get back to your old BIOS | `docs/INSTALL-AND-RECOVERY.md`, `docs/PROGRAMMING-AND-RECOVERY.md` |
| Use Setup and the boot menu | `docs/USER-GUIDE.md` |
| What is not done, and the open fault | `docs/KNOWN-LIMITATIONS.md` |
| What was tested and how | `docs/QUALIFICATION-PUBLIC.md` |
| What changed | `docs/RELEASE-NOTES-0.9.md` |
| Build and test | `docs/BUILD.md` |
| How AI was used in development | `docs/AI-DEVELOPMENT.md` |
| Where the code came from | `docs/PROVENANCE.md` |

Everything under `docs/` not listed above is development history: kept, not maintained.

## Layout

| Path | Holds |
|---|---|
| `src/core/` | the board-independent BIOS: POST, services, memory test, reset path |
| `src/storage/` | ATA, ATAPI, El Torito, floppy, disk geometry |
| `src/setup/` | ROM Setup and its help text |
| `src/chipset/<name>/` | per-chipset operations |
| `boards/<board>/` | one folder per board: profile, board file, board.json |
| `tools/`, `tests/` | build and test tools |

## Trademarks

PB686, Packard Bell, IBM, Phoenix, 86Box, One ROM, MS-DOS and Windows are names of their owners. Atlas 286 is not affiliated with or endorsed by them.

## Licence

Source code is MIT licensed (`LICENSE`). Documentation is CC BY 4.0 (`docs/LICENSE-DOCS`). Copyright (c) 2026 Tony Atkins. The owner confirmed this holder line and both licences on 2026-12-13 and accepts having his name publicly associated with the project.

The project was developed with substantial AI assistance. The stated licenses apply to rights held by the copyright holder. No exclusive copyright is asserted over material that is not independently eligible for copyright protection.

That confirmation says who holds the rights the licences cover. It is not a legal finding that AI-generated material is copyrightable, and it does not settle provenance or waive anyone else's rights. Provenance questions are still open; see `docs/PROVENANCE.md` before you reuse anything.
