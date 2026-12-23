<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Atlas 286

**Press Del for Setup.**

Set the clock, choose your floppy drives and change the boot order right in the BIOS. Just want to boot from a floppy this time? Press F10 when the machine starts.

Atlas 286 is an open-source PC/AT-compatible BIOS, written from scratch. I've been trying it on a Packard Bell PB686. With a plain IDE card and a CompactFlash card, it boots DOS without an XT-IDE ROM.

The plan is to get more 286s running from the same source, with a ROM set for each board that needs one. This preview has a pair for the PB686 and a test image for 86Box.

**[Download the v0.9.0-rc.1 prerelease](https://github.com/BarelyBooting/Atlas286/releases/tag/v0.9.0-rc.1)** | [Choose your ROMs](#choose-your-roms) | [Install and recover](docs/INSTALL-AND-RECOVERY.md) | [Report your 286](#report-your-286)

F10 does two jobs. During POST it opens a one-time boot menu. Inside Setup it asks whether to save your changes and reboot. The [user guide](docs/USER-GUIDE.md) covers both.

## Choose your ROMs

**Before you program a chip**, check for **640 KiB of conventional memory**. The memory check in this release stops a 256 or 512 KiB configuration at POST code F7h, before Setup. For a fixed disk, use IDE or CompactFlash with LBA. An older IDE drive without LBA (CHS only) may be detected and written to, but that has not been validated. Leave one that holds data you need disconnected. Original MFM drives are unsupported. Setup needs no hard disk. Atlas has no rollback. [Read the recovery guide](docs/INSTALL-AND-RECOVERY.md), read each original ROM twice, compare the reads and keep those chips intact. Use spares and verify each by reading it back.

The PB686 tests used an earlier build on One ROMs. The exact downloads have no recorded PB686 run. Burned EPROMs remain unqualified.

Pick the row for your machine. The files are attached to the [v0.9.0-rc.1 prerelease](https://github.com/BarelyBooting/Atlas286/releases/tag/v0.9.0-rc.1).

| Your machine | What to get |
|---|---|
| Packard Bell PB686 | **Download both.** [U41 LOW / EVEN, 32 KiB](https://github.com/BarelyBooting/Atlas286/releases/download/v0.9.0-rc.1/RELEASE-0.9r1-42ad5d5-ATLAS286-PB686-U41-LOW-EVEN.BIN) and [U40 HIGH / ODD, 32 KiB](https://github.com/BarelyBooting/Atlas286/releases/download/v0.9.0-rc.1/RELEASE-0.9r1-42ad5d5-ATLAS286-PB686-U40-HIGH-ODD.BIN). U41 and U40 are the PB686's socket numbers. They mean nothing on another board. [Programming guide](docs/PROGRAMMING-AND-RECOVERY.md) |
| 86Box 6.0, machine `pb286` | The PB686 pair from the first row. 86Box loads the U41 LOW / EVEN file as `LB_V332P.BIN` and the U40 HIGH / ODD file as `HB_V332P.BIN`. The [user guide](docs/USER-GUIDE.md#in-86box) has the folder names. |
| 86Box 6.0, machine `ami286` | [AMIC206.BIN, 64 KiB](https://github.com/BarelyBooting/Atlas286/releases/download/v0.9.0-rc.1/RELEASE-0.9r1-42ad5d5-AMIC206.BIN). This is an 86Box test image only. Don't program it for a physical AMI or NEAT board. |
| IBM PC/AT 5170 | In development. There is no 5170 image in this preview. [Issue #15](https://github.com/BarelyBooting/Atlas286/issues/15) tracks it, and [I'd like to hear about your board](#ibm-pcat-5170). |
| Headland, SCAT, Hyundai or any other 286 | No verified match in this preview, so there is nothing to download yet. Send me the board markings with the [Identify my 286](https://github.com/BarelyBooting/Atlas286/issues/new?template=identify-my-286.yml) form, or reply on [issue #16](https://github.com/BarelyBooting/Atlas286/issues/16). A matching chipset or socket count alone doesn't establish compatibility, so please don't flash anything on a guess. |

### Checking the PB686 files

[COMBINED, 64 KiB](https://github.com/BarelyBooting/Atlas286/releases/download/v0.9.0-rc.1/RELEASE-0.9r1-42ad5d5-ATLAS286-PB686-COMBINED.BIN) is the interleaved image before it is split into the pair. It is for checking the pair. Don't burn it for a single-socket board.

Check each file against [SHA256SUMS](https://github.com/BarelyBooting/Atlas286/releases/download/v0.9.0-rc.1/SHA256SUMS). For the pair, both files have to be present and both have to match. The commands are in [Checking files against SHA256SUMS](docs/INSTALL-AND-RECOVERY.md#checking-files-against-sha256sums).

### What ran where

- On my PB686, build `af60eb3` booted DOS on two cold starts and five warm resets. Two other resets halted on an I/O channel check. I waived the planned run of 20 cold starts and 20 warm resets ([issue #5](https://github.com/BarelyBooting/Atlas286/issues/5)). [IOCHK](https://github.com/BarelyBooting/Atlas286/issues/6) and [RAM parity](https://github.com/BarelyBooting/Atlas286/issues/7) are separate faults on that board and both remain open.
- In 86Box 6.0, build `6350fda` ran DOS 6.22 and Windows 3.1 in standard mode. An emulator is a model, not a board.
- The published build `42ad5d5` was built and checked by CI. It differs from the bench build in the CMOS warning and the identity fields, and from the emulator build in the identity fields only. Neither test result belongs to the exact downloads.

The [qualification report](docs/QUALIFICATION-PUBLIC.md) has the counts and keeps real hardware, emulator, CPU-model and CI results apart. [Known limitations](docs/KNOWN-LIMITATIONS.md) explains the memory check and the open faults, and [Compatibility](docs/COMPATIBILITY.md) has the rest.

## IBM PC/AT 5170

**Still have the setup disk for your IBM AT?** I'd like to change the battery, press Del and set up a 5170 right there. In 86Box 6.0's IBM AT model, at 256, 512 and 640 KiB, a private development build started with its settings lost and no disk in either drive. Del opened Setup, the clock, floppy types and boot order were set and saved, and they were still there after the emulator was closed and started again. No physical 5170 has run it, and there's no 5170 image in this preview. [Tell me which board, memory and disk controller you have](https://github.com/BarelyBooting/Atlas286/issues/15).

Four things are easy to mix up here, so I keep them apart:

- The public release is v0.9.0-rc.1. It has files for the PB686 and for 86Box, and nothing for a 5170.
- The IBM work is a private development build. It is not published and it is not part of the release or its test record.
- Its result above is emulator validation. The emulator always reports a good battery, so real battery loss has not been tested. Neither has a real keyboard, a real disk or a real board.
- Physical validation of that build is none. No 5170 has run Atlas.

The PB686 pair is not a stand-in. It does not fit what an IBM AT needs from its firmware, and its memory check wants 640 KiB. The [compatibility notes](docs/COMPATIBILITY.md#tier-3-development-tier) say what the 5170 work does to CMOS and why it is not for a machine that boots from its original MFM disk.

## Report your 286

Tried Atlas on your PB686? I'd like to hear how far it got, even if all you saw was a blank screen. If you have another 286, send me the board markings first. A photo of the board and the ROM sockets helps, too.

- Tried Atlas, working or not: the [hardware compatibility form](https://github.com/BarelyBooting/Atlas286/issues/new?template=hardware-compatibility.yml). "No banner" is a fine answer.
- Haven't tried it and want to know where your board stands: the [Identify my 286](https://github.com/BarelyBooting/Atlas286/issues/new?template=identify-my-286.yml) form. Board markings or a photo is enough to start.
- Atlas damaged hardware or lost data: don't post it publicly. Follow [SECURITY.md](SECURITY.md).

GitHub needs a free account for all three. Please don't post dumps of the original BIOS or anything private. This is a hobby, so I can't promise to read or answer every report, and a report by itself doesn't make a board supported. Firmware bugs, OS reports and feature requests have their own forms under [New issue](https://github.com/BarelyBooting/Atlas286/issues/new/choose). To help with the code, see [CONTRIBUTING.md](CONTRIBUTING.md).

## What is supported

Status: release candidate for 0.9 (v0.9.0-rc.1). This is a hobby project and a preview.

| Tier | Machines | Meaning |
|---|---|---|
| Released and tested on real hardware | Packard Bell PB686 (TI TACT82xxx chipset), with a pair of One ROMs | Files are in the release. An earlier build (`af60eb3`) passed the checks listed in the [qualification report](docs/QUALIFICATION-PUBLIC.md) on the board; the published files have no recorded PB686 run. The endurance gate was not completed and was waived. Two open caveats (E1, P1). |
| Released and tested in an emulator | 86Box 6.0 `ami286` (a NEAT board) and `pb286` | Files are in the release. An earlier build (`6350fda`) boots and passes the emulator runs. These are emulator models, not evidence about real boards. |
| Private development build, emulator only | IBM 5170 | Not in this release and not published. Setup starting from lost settings passed in 86Box 6.0's IBM AT model. No physical 5170 has run Atlas. |
| Unsupported | Every other 286 board | Not tried. The same chipset does not make a board supported. |

The details, with the evidence behind each line, are in [Compatibility](docs/COMPATIBILITY.md).

## Quick start for a PB686

1. Read [Install and recover](docs/INSTALL-AND-RECOVERY.md). Read each original ROM twice, compare the two reads, label the chips and put them away untouched. They are the way back.
2. Download both PB686 files and [SHA256SUMS](https://github.com/BarelyBooting/Atlas286/releases/download/v0.9.0-rc.1/SHA256SUMS), and [check both files against the list](docs/INSTALL-AND-RECOVERY.md#checking-files-against-sha256sums). Both have to match.
3. Program the U41 (even) and U40 (odd) files into two spare 27256-type chips or two One ROMs, never over the originals. Read each back and compare, then fit them. The PB686 steps are in [Programming and recovery](docs/PROGRAMMING-AND-RECOVERY.md).
4. At power-on you should see the Atlas banner, then `Press DEL to enter Setup, F10 for the boot menu`. Setup and the boot menu are described in the [user guide](docs/USER-GUIDE.md).

## Build it yourself

You need Windows, Python 3, NASM 3.02 and git. The tests also need `pip install unicorn==2.1.4 capstone==5.0.9`. From a clean checkout:

    python tools/build.py boards/pb686 --release
    python tools/verify-build.py build/pb686

The same commit builds the same image every time, so you can compare your SHA-256 values with the release's `SHA256SUMS`. More in [Building Atlas 286](docs/BUILD.md). The build has only been run on Windows; the repository's CI does the same on a GitHub Windows runner.

## Reading test output

Some suites build a deliberately broken image to prove a check can fail. Their raw output shows those as `FAIL` lines followed by `PASS RED ... caught`. They are negative controls, not failures. Judge a suite by its exit code and final `SUMMARY` line; `tools/ci_suites.py` and `tools/m16_test.py` do that for you.

## Risks

- A wrong image or a wrong chip order leaves the machine dead until you refit your original chips. Atlas has no rollback of its own. Refitting the original chips brings back the original BIOS, not the settings it kept in CMOS.
- The 0.9 image was verified by tests, a CPU model and an emulator. On real hardware it is not yet fully qualified.
- Only the PB686 is supported. Other boards may fail to start or misbehave.
- You change a BIOS at your own risk. The licence disclaims all warranty.

## Where things are

| Need | Read |
|---|---|
| What runs on what, with evidence | [Compatibility](docs/COMPATIBILITY.md), [Supported hardware](docs/HARDWARE.md) |
| Install, and get back to your old BIOS | [Install and recover](docs/INSTALL-AND-RECOVERY.md), [Programming and recovery](docs/PROGRAMMING-AND-RECOVERY.md) |
| Use Setup and the boot menu | [User guide](docs/USER-GUIDE.md) |
| What is not done, and the open fault | [Known limitations](docs/KNOWN-LIMITATIONS.md) |
| What was tested and how | [Qualification report](docs/QUALIFICATION-PUBLIC.md) |
| What changed | [Release notes](docs/RELEASE-NOTES-0.9.md) |
| Build and test | [Building Atlas 286](docs/BUILD.md) |
| How AI was used in development | [How Atlas was developed and tested](docs/AI-DEVELOPMENT.md) |
| Where the code came from | [Provenance](docs/PROVENANCE.md) |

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
