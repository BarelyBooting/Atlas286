<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Atlas 286

**Press Del for Setup.**

Set the clock, choose your floppy drives and change the boot order right in the BIOS. Just want to boot from a floppy this time, in A: or in B:? Press F10 when the machine starts.

Atlas 286 is an open-source PC/AT-compatible BIOS, written from scratch. I've been trying it on a Packard Bell PB686. With a plain IDE card and a CompactFlash card, it boots DOS without an XT-IDE ROM.

The plan is to get more 286s running from the same source, with a ROM set for each board that needs one. So far there is a pair for the PB686, an experimental pair for the IBM 5170, SCAT and SCAMP images for the 86Box emulator, and ROMs for [13 more 286 chipsets](#looking-for-their-first-real-board), each looking for its first real board.

**[Download Atlas 286](https://github.com/BarelyBooting/Atlas286/releases/latest)** | [Choose your ROMs](#choose-your-roms) | [Test it on your 286](docs/TESTER-GUIDE.md) | [Install and recover](docs/INSTALL-AND-RECOVERY.md) | [Report your 286](#report-your-286)

F10 does two jobs. During POST it opens a one-time boot menu. Inside Setup it asks whether to save your changes and reboot. The [user guide](docs/USER-GUIDE.md) covers both.

Want to know what you can change? See [Everything you can set](docs/SETTINGS.md).

## It runs on real hardware

On 25 and 26 December 2026 I put all 18 Atlas ROMs into one real Packard Bell PB686, one after another. Every one booted MS-DOS 6.22, passed all 17 tests in our test kit, and copied 256 KB each way over a 3Com network card with every byte right. ([Which files, exactly](docs/COMPATIBILITY.md#atlas-roms-on-a-real-pb686).)

That was every ROM set of the time on one real 286, which is why I'm excited about where this can go. It tested the code the Atlas ROMs share. The chipset code still needs its own boards, and I don't have most of them. **You might.** If there's a 286 in your cupboard, [tell me what it is](#report-your-286).

## Choose your ROMs

Atlas is still a preview. The links here always fetch the newest release.

**Before you program a chip**, check for **at least 256 KiB of conventional memory**. From v0.95 every ROM here works with 256 to 640 KiB. On the PB686 and NEAT, less than 640 KiB has been checked on a CPU model and in 86Box only. For a fixed disk, use IDE or CompactFlash with LBA. An older IDE drive without LBA (CHS only) works too, but only one model has been tested on a real PC, a 1991 Western Digital WDAC280 in the PB686. Copy off any data you need before you connect one. Old MFM drives on a 16-bit controller (WD1003 type) are supported from 0.95, in simulation only so far ([how to set one up](docs/USER-GUIDE.md#old-mfm-hard-disks)); disconnect one that holds data you need. Setup needs no hard disk. Atlas has no rollback. [Read the recovery guide](docs/INSTALL-AND-RECOVERY.md), read each original ROM twice, compare the reads and keep those chips intact. Use spares and verify each by reading it back.

Atlas has booted DOS on my real PB686 from a pair of One ROMs. Nobody has reported it running from burned EPROMs yet, so yours could be the first.

Pick the row for your machine. The files are attached to the [latest release](https://github.com/BarelyBooting/Atlas286/releases/latest). Their names stay the same from one release to the next.

| Your machine | What to get |
|---|---|
| Packard Bell PB686 | **Download both.** [U41 LOW / EVEN, 32 KiB](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-PB686-U41-LOW-EVEN.BIN) and [U40 HIGH / ODD, 32 KiB](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-PB686-U40-HIGH-ODD.BIN). U41 and U40 are the PB686's socket numbers. They mean nothing on another board. [Programming guide](docs/PROGRAMMING-AND-RECOVERY.md) |
| 86Box 6.0, machine `pb286` | The PB686 pair from the first row. 86Box loads the U41 LOW / EVEN file as `LB_V332P.BIN` and the U40 HIGH / ODD file as `HB_V332P.BIN`. The [user guide](docs/USER-GUIDE.md#in-86box) has the folder names. |
| 86Box 6.0, machine `ami286` | [NEAT image, 64 KiB](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-NEAT-UNTESTED.BIN). 86Box loads it as `AMIC206.BIN`; the [user guide](docs/USER-GUIDE.md#in-86box) has the folder name. Got a real NEAT board? See [the table below](#looking-for-their-first-real-board). |
| 86Box 6.0, machine `senorscat286` (C&T SCAT) | [SCAT image, 64 KiB](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-SCAT-86BOX.BIN). **86Box only for now**, so please don't program it into a chip. Got a real SCAT board? [I want to hear from you](#report-your-286). The [user guide](docs/USER-GUIDE.md#in-86box) has the folder and file name. |
| 86Box 6.0, machine `pc7286` (VLSI SCAMP) | [SCAMP image, 64 KiB](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-SCAMP-86BOX.BIN). **86Box only for now**, so please don't program it into a chip. Got a real SCAMP board? [I want to hear from you](#report-your-286). The machine wants a 128 KiB file; the [user guide](docs/USER-GUIDE.md#in-86box) has the one command that makes it. |
| IBM PC/AT 5170 | **Experimental, and looking for its first real 5170.** Could it be yours? **Download both.** [U27 LOW / EVEN, 32 KiB](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-IBM5170-U27-LOW-EVEN.BIN) and [U47 HIGH / ODD, 32 KiB](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-IBM5170-U47-HIGH-ODD.BIN). Read [Trying Atlas on an IBM 5170](docs/IBM-5170.md) before you program anything. |
| A real board with another chipset | See [Looking for their first real board](#looking-for-their-first-real-board). |
| Anything else | Send me the board markings with the [Identify my 286](https://github.com/BarelyBooting/Atlas286/issues/new?template=identify-my-286.yml) form, or reply on [issue #16](https://github.com/BarelyBooting/Atlas286/issues/16). |

### Looking for their first real board

Written from each maker's own manuals and data sheets. **Yours could be the first to run one.**

| Chipset | Look for these chips | Files |
|---|---|---|
| **C&T CS8220** | 82C201, 82C202 | [LOW / EVEN](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-CS8220-UNTESTED-LOW-EVEN.BIN) and [HIGH / ODD](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-CS8220-UNTESTED-HIGH-ODD.BIN) |
| **C&T NEAT (CS8221)** | 82C211, 82C212, 82C215 | [one 64 KB file](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-NEAT-UNTESTED.BIN) |
| **G-2 GC101 / GC102** | GC101, GC102 | [LOW / EVEN](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-GC10X-UNTESTED-LOW-EVEN.BIN) and [HIGH / ODD](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-GC10X-UNTESTED-HIGH-ODD.BIN) |
| **Headland GC103** | GC103 | [LOW / EVEN](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-GC103-UNTESTED-LOW-EVEN.BIN) and [HIGH / ODD](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-GC103-UNTESTED-HIGH-ODD.BIN) |
| **Headland HT12** | HT12, HT12A | [one 64 KB file](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-HT12-UNTESTED.BIN) |
| **Headland HT22 with a 286** | HT22 | [LOW / EVEN](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-HT22-UNTESTED-LOW-EVEN.BIN) and [HIGH / ODD](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-HT22-UNTESTED-HIGH-ODD.BIN), or [one 64 KB file](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-HT22-UNTESTED-COMBINED.BIN) |
| **Suntac, DIP switch 4 on (EMS port E8h)** | ST62C00x, ST62BC00x | [LOW / EVEN](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-SUNTAC-E8-UNTESTED-LOW-EVEN.BIN) and [HIGH / ODD](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-SUNTAC-E8-UNTESTED-HIGH-ODD.BIN) |
| **Suntac, DIP switch 4 off (EMS port 98h)** | ST62C00x, ST62BC00x | [LOW / EVEN](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-SUNTAC-98-UNTESTED-LOW-EVEN.BIN) and [HIGH / ODD](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-SUNTAC-98-UNTESTED-HIGH-ODD.BIN) |
| **UMC MORTAR** | UM82C230 | [LOW / EVEN](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-UM82C230-UNTESTED-LOW-EVEN.BIN) and [HIGH / ODD](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-UM82C230-UNTESTED-HIGH-ODD.BIN) |
| **VLSI PC/AT, 100 series** | VL82C100 to VL82C104 | [LOW / EVEN](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-VLSI-100-UNTESTED-LOW-EVEN.BIN) and [HIGH / ODD](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-VLSI-100-UNTESTED-HIGH-ODD.BIN) |
| **VLSI PC/AT, 200 series** | VL82C201 to VL82C204 | [LOW / EVEN](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-VLSI-200-UNTESTED-LOW-EVEN.BIN) and [HIGH / ODD](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-VLSI-200-UNTESTED-HIGH-ODD.BIN) |
| **VLSI TOPCAT 286** | VL82C320, VL82C331 | [one 64 KB file](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-TOPCAT-UNTESTED.BIN) |
| **Western Digital / Faraday FE3400** | FE3000A, FE3010 or FE3010B, FE3020, FE3030 | [LOW / EVEN](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-FE3400-UNTESTED-LOW-EVEN.BIN) and [HIGH / ODD](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-FE3400-UNTESTED-HIGH-ODD.BIN) |
| **Western Digital FE3600** | FE3001, FE3010B, FE3021, FE3031 | [one 64 KB file](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-FE3600-UNTESTED.BIN) |
| **ZyMOS POACH / Intel 82230** | 82230, 82231 | [LOW / EVEN](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-POACH-UNTESTED-LOW-EVEN.BIN) and [HIGH / ODD](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-POACH-UNTESTED-HIGH-ODD.BIN) |

**New to this? Start with the one-page [tester guide](docs/TESTER-GUIDE.md).** Before you try one:

- **Read your board's own ROMs twice, compare, and keep them.** If a ROM doesn't suit your board it stays dead until they go back in.
- **Start with a video card and a floppy drive, no hard disk.**
- **Match the chipset and the sockets.** A pair is for two 32 KB, 27256-type chips. If your board takes something else, [tell me](https://github.com/BarelyBooting/Atlas286/issues/new?template=identify-my-286.yml) and I'll make the files.
- Then [tell me what happened](https://github.com/BarelyBooting/Atlas286/issues/new?template=board-report.yml). A blank screen is a perfectly good result.

### Checking the PB686 files

[COMBINED, 64 KiB](https://github.com/BarelyBooting/Atlas286/releases/latest/download/ATLAS286-PB686-COMBINED.BIN) is the interleaved image before it is split into the pair. It is for checking the pair. Don't burn it for a single-socket board.

Check each file against [SHA256SUMS](https://github.com/BarelyBooting/Atlas286/releases/latest/download/SHA256SUMS). For the pair, both files have to be present and both have to match. The commands are in [Checking files against SHA256SUMS](docs/INSTALL-AND-RECOVERY.md#checking-files-against-sha256sums).

### What ran where

- **Real hardware, published files.** All 18 ROM sets of the time booted MS-DOS 6.22 on my PB686 and passed 17 of 17 kit tests, 25 and 26 December 2026. The [full table](docs/COMPATIBILITY.md#atlas-roms-on-a-real-pb686) has every ROM I tried. The NEAT ROM, which joined the releases later, has also started DOS on it, in a development build; the PB686 has no NEAT chipset, so that says nothing about its chipset set-up.
- **Real hardware, an earlier build.** `af60eb3` booted DOS on the same PB686 on two cold starts and five warm resets. A longer run of 20 cold starts and 20 warm resets was planned but not completed, and releases no longer wait for it ([issue #5](https://github.com/BarelyBooting/Atlas286/issues/5)).
- In 86Box 6.0, build `6350fda` ran DOS 6.22 and Windows 3.1 in standard mode. An emulator is a model, not a board.
- **86Box 6.0, published files.** The PB686, IBM 5170, SCAT and SCAMP sets of `09721f3` started, opened Setup and reached the boot step, the 5170 pair passed the Setup tests at 256, 512 and 640 KiB, and the SCAT and SCAMP images booted MS-DOS 6.22. The CS8220 and GC103 ROMs boot MS-DOS 6.22 on emulated machines with those chipsets, in a build with the same code.

My test PB686 is old, and it has had two hardware faults of its own. It used to halt at times with an I/O channel check ([issue #6](https://github.com/BarelyBooting/Atlas286/issues/6)): on 24 December in 15 of 44 cold boots. That stopped when its add-in memory card came out. One bank of its RAM also shows a parity fault ([issue #7](https://github.com/BarelyBooting/Atlas286/issues/7)), and I haven't tracked down that cause yet.

The [qualification report](docs/QUALIFICATION-PUBLIC.md) has the counts and keeps real hardware, emulator, CPU-model and CI results apart. [Known limitations](docs/KNOWN-LIMITATIONS.md) explains the memory check, and [Compatibility](docs/COMPATIBILITY.md) has the rest.

## IBM PC/AT 5170

**Still have the setup disk for your IBM AT?** With Atlas you change the battery, press Del and set up the machine right there. In 86Box 6.0's IBM AT model, at 256, 512 and 640 KiB, it starts with its settings lost and no disk in either drive. You can set the clock, floppy types and boot order in Setup, and they are still there after a restart.

There is a [ROM pair for it](#choose-your-roms). Builds of this pair have booted DOS on a real 286, my PB686. What they haven't had yet is a real 5170, so they're still marked experimental, and **the first one could be yours.** Two things to know: Atlas replaces the settings the IBM BIOS kept, and its support for the original MFM hard disk is new in 0.95 and has only been simulated. [Trying Atlas on an IBM 5170](docs/IBM-5170.md) has the steps and the risks.

If you have a 5170 and spare 27256-type chips, I'd love your help. Not ready to program anything? [Tell me which board, ROM chips, memory and disk controller you have](https://github.com/BarelyBooting/Atlas286/issues/15). That helps too.

The PB686 pair is not a stand-in for a 5170, and the 5170 pair is not for any other board.

## Report your 286

Tried Atlas on your PB686? I'd like to hear how far it got, even if all you saw was a blank screen. If you have another 286, send me the board markings first. A photo of the board and the ROM sockets helps, too.

- Tried Atlas, working or not: the [hardware compatibility form](https://github.com/BarelyBooting/Atlas286/issues/new?template=hardware-compatibility.yml). "No banner" is a fine answer.
- Haven't tried it and want to know where your board stands: the [Identify my 286](https://github.com/BarelyBooting/Atlas286/issues/new?template=identify-my-286.yml) form. Board markings or a photo is enough to start.
- Atlas damaged hardware or lost data: don't post it publicly. Follow [SECURITY.md](SECURITY.md).

GitHub needs a free account for all three. Please don't post dumps of the original BIOS or anything private. This is a hobby, so I can't promise to read or answer every report, and a report by itself doesn't make a board supported. Firmware bugs, OS reports and feature requests have their own forms under [New issue](https://github.com/BarelyBooting/Atlas286/issues/new/choose). To help with the code, see [CONTRIBUTING.md](CONTRIBUTING.md).

## What is supported

This is a hobby project.

| Tier | Machines | Meaning |
|---|---|---|
| Released and tested on real hardware | Packard Bell PB686 (TI TACT82xxx chipset), with a pair of One ROMs | Files are in the release. Published builds booted MS-DOS 6.22 on the board and passed 17 of 17 kit tests on 25 December 2026. |
| Released and tested in an emulator | 86Box 6.0 `ami286` (a NEAT board) and `pb286` | The files for both are in the release. An earlier build (`6350fda`) boots and passes the emulator runs. These are emulator models, not evidence about real boards. |
| Experimental, first tester wanted | IBM 5170 | Files are in the release. Setup, starting from lost settings, works in 86Box 6.0's IBM AT model, and builds of these files have booted DOS on a real PB686. Next: a real 5170. |
| Emulator only | C&T SCAT (86Box `senorscat286`) and VLSI SCAMP (86Box `pc7286`) | They boot MS-DOS 6.22 in 86Box 6.0. Real SCAT and SCAMP boards come next, so please don't program these yet. |
| Untested on its chipset, first tester wanted | C&T NEAT (CS8221) | The file is in the release. It runs in 86Box. No board with this chipset has run it yet. |
| Untested on their chipset, first testers wanted | C&T CS8220, G-2 GC101/102, Headland GC103, HT12 and HT22, Suntac, UMC UM82C230, VLSI 100 and 200 series, VLSI TOPCAT, WD FE3600, ZyMOS POACH / Intel 82230 | Files are in the release. Builds of all of them have booted DOS on a real PB686, which has none of these chipsets. |
| Wanted | Every other 286 board | Not tried yet. Two boards with the same chipset can still need different ROMs, so send me the markings first. |

The details, with the evidence behind each line, are in [Compatibility](docs/COMPATIBILITY.md).

## Quick start for a PB686

1. Read [Install and recover](docs/INSTALL-AND-RECOVERY.md). Read each original ROM twice, compare the two reads, label the chips and put them away untouched. They are the way back.
2. Download both PB686 files and [SHA256SUMS](https://github.com/BarelyBooting/Atlas286/releases/latest/download/SHA256SUMS), and [check both files against the list](docs/INSTALL-AND-RECOVERY.md#checking-files-against-sha256sums). Both have to match.
3. Program the U41 (even) and U40 (odd) files into two spare 27256-type chips or two One ROMs, never over the originals. Read each back and compare, then fit them. The PB686 steps are in [Programming and recovery](docs/PROGRAMMING-AND-RECOVERY.md).
4. At power-on you should see the Atlas banner, then `[DEL] Enter Setup      [F10] Boot Menu`. Setup and the boot menu are described in the [user guide](docs/USER-GUIDE.md).

## Build it yourself

You need Windows, Python 3, NASM 3.02 and git. The tests also need `pip install unicorn==2.1.4 capstone==5.0.9`. From a clean checkout:

    python tools/build.py boards/pb686 --release
    python tools/verify-build.py build/pb686/release

The same commit builds the same image every time, so you can compare your SHA-256 values with the release's `SHA256SUMS`. More in [Building Atlas 286](docs/BUILD.md). The repository's CI does the same on a GitHub Windows runner. On Linux, with NASM 3.02 built from source, the build reproduced the v0.9.0-rc.1 ROM files exactly.

## Reading test output

Some suites build a deliberately broken image to prove a check can fail. Their raw output shows those as `FAIL` lines followed by `PASS RED ... caught`. They are negative controls, not failures. Judge a suite by its exit code and final `SUMMARY` line; `tools/ci_suites.py` and `tools/m16_test.py` do that for you.

## Risks

- A wrong image or a wrong chip order leaves the machine dead until you refit your original chips. Atlas has no rollback of its own. Refitting the original chips brings back the original BIOS, not the settings it kept in CMOS.
- Atlas is checked by tests, a CPU model and an emulator. On real hardware it has booted DOS and passed its test kit on one PB686. A longer run of 20 cold and 20 warm starts was planned but not completed.
- Only the PB686 is supported. Other boards may fail to start or misbehave.
- You change a BIOS at your own risk. The licence disclaims all warranty.

## Where things are

| Need | Read |
|---|---|
| What runs on what, with evidence | [Compatibility](docs/COMPATIBILITY.md), [Supported hardware](docs/HARDWARE.md) |
| Install, and get back to your old BIOS | [Install and recover](docs/INSTALL-AND-RECOVERY.md), [Programming and recovery](docs/PROGRAMMING-AND-RECOVERY.md) |
| Use Setup and the boot menu | [User guide](docs/USER-GUIDE.md) |
| What is not done yet | [Known limitations](docs/KNOWN-LIMITATIONS.md) |
| What was tested and how | [Qualification report](docs/QUALIFICATION-PUBLIC.md) |
| What changed | [Changelog](CHANGELOG.md) |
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
