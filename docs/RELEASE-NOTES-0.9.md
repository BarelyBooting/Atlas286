<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Atlas 286 0.9 release notes (release candidate, prepared 2026-12-12)

Published as the [v0.9.0-rc.1 prerelease](https://github.com/BarelyBooting/Atlas286/releases/tag/v0.9.0-rc.1) on 2026-12-15 (added here 2026-12-19; the notes below are the text prepared on 2026-12-12). To pick files, use [Choose your ROMs](../README.md#choose-your-roms) in the README. Three things to know first: this release needs 640 KiB of conventional memory (its memory check stops a 256 or 512 KiB configuration at POST code F7h, before Setup), a fixed disk must be IDE or CompactFlash with LBA, and the published files have no recorded PB686 run ([Known limitations](KNOWN-LIMITATIONS.md), [qualification report](QUALIFICATION-PUBLIC.md)).

Release candidate, not a final release. Baseline: M18.1 (`b6093b21`, tag `m18.1-release`) plus 13 fixes, each one commit in one source file.

| Fix | Area |
|---|---|
| CENTURY | INT 1Ah century handling |
| RTC1, RTC2 | real-time clock; Setup's save starts a stopped divider |
| DISK1, DISK2, DISK4 | fixed disk and CD-ROM: refused write reaches nothing; AH=15h on an absent disk |
| FLOP1, FLOP2, FLOP3 | floppy handling, motor, reset |
| KBD1, KBD8 | keyboard controller |
| RF1, RF2 | register-fuzz findings in INT 10h and others |
| rc1: HMA | INT 13h and diskette transfers into a buffer above 1 MB: written to the right address, or refused with AH=09h (A20 closed, or past FFFF:FFFF); before, the sector went into the vector table and the call reported success |
| rc1: CMOS88 | INT 15h AH=88h no longer reports 0 KB when the RTC interrupt lands between its two port accesses |
| rc1: ISR86 | INT 15h AH=86h called inside the timer interrupt no longer sleeps forever |
| rc1: DISK7, FLOP4 | AL = 0 on the 09h refusal; the diskette DMA set-up runs with interrupts off |

Deferred: FD55AA (POST boot-sector rule), the IBM 5170 work, all other M19 changes. The 13 fixes use 231 bytes of free ROM (11,369 before, 11,138 after, `tools/floorcheck.py`).

## How this baseline was checked (2026-12-12)

- The 13 cherry-picks applied with no conflicts.
- The PB686 image built from M18.1 plus the 13 cherry-picks differs from the candidate branch with only FD55AA off by 9 bytes: the build stamp and checksum.
- Tests on this branch: see the qualification record that goes with the release commit.
