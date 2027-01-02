<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Compatibility

Every line says where it was proven. [I] real hardware, [E] the 86Box emulator, [U] the CPU model the tests run on (Unicorn, a 286 configuration), [S] reading the source. An emulator or a model is not evidence about a real board.

## Which build ran where

Ten builds appear on this page. They are not the same bytes, so the results are not interchangeable.

| Build | Where it ran | What that is evidence of |
|---|---|---|
| `af60eb3` | The one test PB686, 2026-12-13, with a pair of One ROMs [I] | The physical results listed under Tier 1 |
| `6350fda` | 86Box 6.0, machines `ami286` and `pb286`, 2026-12-14 and 15 [E] | The emulator results under Tier 2 |
| `aadc41c` | Built and verified by CI. This is the published v0.91 set, 18 ROM sets. A second build on Linux gave the same 44 ROM files byte for byte. In 86Box 6.0 the PB686, IBM 5170, SCAT and SCAMP files passed the same checks as `50ed128`. Against `09721f3`, the shared ROM code differs only in the version line and message texts. | Emulator results of the exact files. The PB686 pair ran on the test PB686 on 2026-12-26 ([table](#atlas-roms-on-a-real-pb686)). The other 17 sets were not run on it again |
| `09721f3` | Built and verified by CI. This is the published v0.9.0-rc.7 set, 18 ROM sets. A second build on Linux gave the same 44 ROM files byte for byte. In 86Box 6.0 the PB686, IBM 5170, SCAT and SCAMP files passed the same checks as `50ed128`. Against `ee1b8b3`, FE3400 is new and the other 17 sets differ only in the version, commit, date and checksum bytes. | Emulator results of the exact files. FE3400 ran on the PB686 on 2026-12-26 ([table](#atlas-roms-on-a-real-pb686)) |
| `ee1b8b3` | Built and verified by CI. This is the published v0.9.0-rc.6 set, 17 ROM sets. A second build on Linux gave the same 41 ROM files byte for byte. In 86Box 6.0 the PB686, IBM 5170, SCAT and SCAMP files passed the same checks as `50ed128`. Against `b322c5d`, only SCAT has different code, and POACH is new. | Emulator results of the exact files. POACH and SCAT ran on the PB686 on 2026-12-25 ([table](#atlas-roms-on-a-real-pb686)) |
| `b322c5d` | Built and verified by CI. This is the published v0.9.0-rc.5 set, 16 ROM sets. A second build on Linux gave the same 38 ROM files byte for byte. In 86Box 6.0 the PB686, IBM 5170, SCAT and SCAMP files passed the same checks as `50ed128`. | Emulator results of the exact files. All 16 sets ran on the PB686 on 2026-12-25 ([table](#atlas-roms-on-a-real-pb686)) |
| `50ed128` | Built and verified by CI. This is the published v0.9.0-rc.4 set. Run in 86Box 6.0 before release, 2026-12-24 [E]: all four sets start, open Setup and reach the boot step; the IBM 5170 pair passes the Setup tests; the SCAT and SCAMP images run MS-DOS 6.22. All four run on the test PB686 the same day [I]: see [Atlas ROMs on a real PB686](#atlas-roms-on-a-real-pb686). | Emulator and real-hardware results of the exact files |
| `5049eff` | Built and verified by CI. This is the published v0.9.0-rc.3 set. Run in 86Box 6.0 before release, 2026-12-24 [E]: all four sets start, open Setup and reach the boot step; the IBM 5170 pair passes the Setup tests; the SCAT and SCAMP images run MS-DOS 6.22. Run on the test PB686 the same day [I]: see [Atlas ROMs on a real PB686](#atlas-roms-on-a-real-pb686). | Emulator and real-hardware results of the exact files |
| `df7a027` | Built and verified by CI. This is the published v0.9.0-rc.2 set. Run in 86Box 6.0 before release, 2026-12-23 [E]: all three sets built from it start, open Setup and reach the boot step (the NEAT set was then removed from the release, see the [changelog](../CHANGELOG.md#090-rc2)); the IBM 5170 pair passes the Setup tests. | Emulator start-up of the exact files. No recorded run on a real board |
| `42ad5d5` | Built and verified by CI. This is the published v0.9.0-rc.1 set. Run in 86Box 6.0 after release, 2026-12-23 [E]. | Emulator results of the exact files. No recorded PB686 run |

The PB686 files of `09721f3`, `ee1b8b3`, `b322c5d`, `50ed128` and `5049eff`, and the PB686 and NEAT files of `df7a027`, differ from `42ad5d5` only in the version, commit, date and checksum bytes. `42ad5d5` differs from `af60eb3` in the reworded CMOS checksum warning and the identity fields (commit stamp, date and the checksum-balancing bytes), and from `6350fda` in the identity fields only. Neither test result belongs to the published files. The byte comparison is in the [qualification report](QUALIFICATION-PUBLIC.md), sections 1 and 8.

## Atlas ROMs on a real PB686

24 to 26 December 2026 [I]. One Packard Bell PB686 (TI TACT82000 chipset), a pair of One ROMs, MS-DOS 6.22 from a CompactFlash card, and ATLTEST, our 17-test kit.

| ROM | Files | Result on the PB686 |
|---|---|---|
| PB686 | published v0.95 | Started DOS on 5 of 5 cold starts on 2 January 2027 |
| PB686 | published v0.91, read back exact after programming | Reached DOS on 13 of 13 cold starts on 26 December |
| **WD / Faraday FE3400** | published v0.9.0-rc.7, read back exact after programming | Booted DOS, 17 of 17, back to DOS after a warm reset, and the network copy below, on 26 December. Development build `525f84a` did the same on 25 December |
| **ZyMOS POACH** and **C&T SCAT** | published v0.9.0-rc.6, read back exact after programming | Booted DOS, 17 of 17, back to DOS after a warm reset, and the network copy below, on 25 December |
| **All 16 ROM sets** | published v0.9.0-rc.5, each read back exact after programming | Each booted DOS, 17 of 17, on 25 December. All 16 also came back to DOS after a warm reset, and all 16 passed the network copy: an address by DHCP through a 3Com 3C509B, then 256 KB written to the CompactFlash disk and read back, every byte the same. The Suntac 98h warm reset stopped once on the test machine's known I/O check halt ([issue #6](https://github.com/BarelyBooting/Atlas286/issues/6)) and passed on the next try |
| PB686 | published v0.9.0-rc.4 and rc.3 | Booted DOS, 17 of 17 with each |
| IBM 5170 | published v0.9.0-rc.4 and rc.3 | Booted DOS, 17 of 17 with each |
| VLSI SCAMP | published v0.9.0-rc.4 and rc.3 | Booted DOS, 17 of 17 with each |
| C&T SCAT | published v0.9.0-rc.4 | Booted DOS, 17 of 17 |
| C&T SCAT | published v0.9.0-rc.3 | Hung in the extended memory test, two tries |
| C&T SCAT with the chip check | development build `dd1259b` | Booted DOS, 17 of 17 |
| VLSI TOPCAT | development build `7dac590` | Booted DOS, 17 of 17 |
| C&T CS8220, G-2 GC101/102, Headland GC103, UMC UM82C230, VLSI 100 series, VLSI 200 series, Headland HT12, WD FE3600, Suntac E8h, Suntac 98h | development build `560a69e`, ten ROMs | Each booted DOS, 17 of 17, first try, with at least 7 minutes off before each start |
| C&T NEAT, the 86Box test image | development build `7dac590` | Stopped before the floppy check, two tries. That image had older NEAT code, since replaced, so it was not looked into |
| C&T NEAT, newer code | development build `c56ed4b` | On 26 December: one cold start to the MS-DOS 6.22 prompt, 17 of 17. The PB686 has no NEAT chipset (the ROM said `no NEAT found, chipset registers left alone`), so this does not test the chipset set-up |

What it shows: the shared code (POST, the memory test, disks and the BIOS services DOS uses) runs on this real 286 whichever chipset file it is built with, as long as that file leaves an unfamiliar chipset alone. SCAT didn't, and now it does. What it doesn't show yet: any of these ROMs driving its own chipset on a real board. That needs the boards, so if you have one, [say hello](https://github.com/BarelyBooting/Atlas286/issues/new?template=identify-my-286.yml). It is not a reason to fit another board's ROM.

### A hard disk that is slow to spin up

29 December 2026 [I], the same PB686, with a 1991 Western Digital WDAC280 (81 MB, no LBA) as its only disk. Released v0.94 reported `Hard disk 0: none` at both cold starts tried. In one trace the drive was ready 4.9 seconds after Atlas reset it, and until then v0.94 had taken it for no drive. A test ROM with the v0.95 wait (a development build, not a published file) found the disk at 10 of 10 cold starts, with the power off for 8 to 120 seconds before each one: `81 MB, CHS`, DOS from C: every time, 31 to 33 seconds from plugging in to the DOS prompt, and no `no answer` line. Two slow disks on one cable have not been tried yet ([known limitations](KNOWN-LIMITATIONS.md#fixed-disks)).

The wait was changed once more on 30 December, because the PB686's empty second position reads like a busy drive. With that change and the drive alone, three restarts took 8.3 to 8.6 seconds each and printed no `IDE slave` line.

The same day, the same drive, a test ROM that sends one command for a run of sectors: 5 files, 652 KB, written at 87 KB/s (24 KB/s with one command a sector) and read back at 160 KB/s (110), 0 differences. Calls at track, cylinder and bad-sector edges gave the same answers as the one-sector ROM. A test ROM before it stopped at the second sector of every run: this drive sends the next sector only after its status register is read, which v0.95 now does for every sector.

### A 0.96 test build: the new settings and sound

1 and 2 January 2027 [I], the same PB686, with a 0.96 test build, not a published file.

- Drive write cache at Off: the drive, an 80 GB Seagate, answered that its write cache was off.
- Boot sector write warning: N refused the write, and no answer refused it after about 30 seconds, both with the write-protect error (AH=03h). Y let it through. The sector was unchanged each time.
- Pause on the start-up report: the start stopped, and the space bar let it go on.
- Keyboard repeat at Fast has not been felt on a real keyboard yet.

Sound cards in the same PB686, with MS-DOS 6.22:

- A Sound Blaster Pro compatible Packard Bell card made by Aztech passed our Sound Blaster Pro, AdLib and OPL3 tests with 0.95 and with the 0.96 test build. Wolfenstein 3D's self-playing demo ran on it with sound.
- A PicoGUS 2.0, one card that can stand in for several, played sound with the 0.96 test build in these modes: PicoGUS 2.0 in Gravis Ultrasound, Sound Blaster (1.x, 2.0, Pro 1, Pro 2 and 16), AdLib, Tandy 3-voice and CMS mode. All but AdLib mode were also tried while the disk was being read. Sound Blaster mode also ran with 0.95.
- PicoGUS 2.0 in MPU-401 mode sent MIDI data and raised its interrupt. No synthesizer was connected.
- In one case the PicoGUS's FM timer behaves differently from the Aztech card's ([reported to the project](https://github.com/polpo/picogus/issues/161)). Its joystick port and CD-ROM support were not tested.

### 0.95 test builds on the PB686

30 and 31 December 2026 [I], the same PB686, 12 MHz. These were test builds, not the files that will be published.

- 30 December, with the WDAC280: CheckIt 3.0 passed its clock tests, the alarm included, and its system board tests. Our alarm test passed, our math coprocessor test had 44 passes, no failures and 1 part not run, and 113 files written to the disk were checked back without an error.
- 30 December, with an 80 GB Seagate ST380215A: the size showed as 76319 MB, and the PC reached DOS on 7 of 7 cold starts.
- 31 December: MS-DOS 6.22 started from the 1.2 MB drive, with the boot order "B: then C:".
- 1 January 2027, with a build of the v0.95 release code: 2 of 2 cold starts after at least 40 minutes without power, and each time our benchmark ran to the end without a failed check.
- 1 January: Ctrl+Alt+Del on the real keyboard restarted the PC, with the DOS prompt back in about 15 seconds.
- 1 January: a 1.44 MB disk in drive A: was formatted with `/S`, 16 files were written to it and read back without a difference, and the PC started from it.

Writing and reading a whole 1.2 MB disk is not confirmed. This PC's 5.25-inch drive had errors on its inner tracks (from about track 59), also with v0.93, and on 1 January a noise ended the floppy tests. It counts as needing repair.

Keeping both floppy motors running when a program goes from one drive to the other (new in 0.95) is tested only in a software model so far.

## Tier 1: tested on real hardware

| Machine | What is known |
|---|---|
| Packard Bell PB686: TI TACT82xxx chipset, 80286 at 8 or 12 MHz, two 32 KB ROMs (U41 even, U40 odd), fitted as a pair of One ROMs | An earlier release candidate (`8fce8b8`, 2026-10-30) ran a bench campaign on this board [I]: cold boots, warm boots by Ctrl+Alt+Del, the F10 boot menu, DOS 6.22 from a CompactFlash card, floppy format and verify, Windows 3.1 in standard mode. The record is internal engineering record, not published. The final image tested for v0.9.0-rc.1 (`af60eb3`, 2026-12-13) was tested on it too: see the list below. The endurance gate was not completed and was waived. |

Physical tests on this board, 2026-12-13 [I], one unit. Counts come from the maintainer's run records, derived by counting capture files.

- Final tested image `af60eb3` (banner `Atlas 286 (universal) 0.9r1 (2026-12-13 af60eb3 RELEASE)`, ROM CRC 76DCD398). Passed: both One ROMs programmed and read back exactly, identity banner, ROM CRC read from DOS, ATLTEST 17 PASS 0 FAIL 0 SKIP, FPUID PASS, 2 cold boots (power cycled) and 5 warm resets, all booting to a DOS prompt. Two resets of the final image ended in IOCHK (see E1): 1 cold-flag soft reset and 1 warm reset.
- Earlier build `e6d124b` (a different image, history only, not counted for the final image): programming exact, ATLTEST 17/0/0, FPUID PASS, 19 clean cold boots, 53 clean warm resets, 1 warm reset ended in IOCHK.
- Endurance gate on the final image: not passed. It stopped after its first cycle when the bench's daily IOCHK limit was reached, and the owner waived it for v0.9.0-rc.1.
- The v0.9.0-rc.1 images differ from `af60eb3` in two places only: the reworded CMOS checksum warning (same slot, no code moved) and the identity fields. So the rc.1 images themselves have not run on this board. Details: `docs/QUALIFICATION-PUBLIC.md` section 8.

About this one test machine (2026-12-28): it is old, and it had two faults of its own (details in `docs/KNOWN-LIMITATIONS.md`). E1, the IOCHK halts, stopped when its add-in memory card came out: 20 of 20 starts were clean on Atlas 0.93, so we treat it as a fault of that card. P1, the RAM parity fault, is still open. The counts below are the earlier record, with the card in:

- E1 ([issue #6](https://github.com/BarelyBooting/Atlas286/issues/6)): the test PB686 has halted at power-on with `I/O channel check (IOCHK) - system halted`, 14 times on record to 2026-11-27, 3 times on 2026-12-13 and 15 times in 44 cold boots on 2026-12-24. Twelve of those 15 were in a row, on restarts about 45 seconds apart; none came after at least 7 minutes off.
- P1 ([issue #7](https://github.com/BarelyBooting/Atlas286/issues/7)): a RAM parity fault repeats at the same offset in each 512-byte block of one 256 KB bank, though the data reads back correct. A parity event also happened under the original BIOS on 2026-09-07. The cause is not found.

Corrected 2026-12-19: the E1 line used to say "It also happened once under the original Phoenix BIOS on 2026-09-07 (a parity event)" and "The leading suspicion is the board or its power supply, which has never been recapped, but that is a hypothesis." The 2026-09-07 event was recorded as a memory parity interrupt, so it is listed under P1. No record shows an IOCHK halt under the original BIOS. The two faults are separate, both are open, and nothing on record shows that Atlas, the board or its power supply caused either.

Status (2026-12-13, owner ruling): E1 is a known issue, owner-accepted, suspected hardware, not proven. It is reopened as a blocker if evidence implicates Atlas or shows corruption or hardware-damage risk. Neither fault is closed. On 2026-12-13 E1 showed up 3 times on this one board (1 on `e6d124b`, 2 on `af60eb3`), cause unattributed. The offline reading of our source found no Atlas defect, which is a limited result: it is reading, not measurement. F000:896E, the address in the final-image reports, is the return of the serial-console poll in the "Press DEL" wait loop and shows where the CPU was waiting. Port 61h bit 6 is the ISA I/O channel check, not parity. A timing interaction is not ruled out and the two images were not compared from the same cold start. If your PB686 shows the same, please report it.

Also needed on the PB686: at least 256 KiB of conventional memory. From v0.95 it works with 256 to 640 KiB; v0.94 and earlier needed all 640. Less than 640 KiB has been checked on the CPU model [U] and in 86Box [E], not on the real machine ([Known limitations](KNOWN-LIMITATIONS.md#memory-256-to-640-kib-of-conventional-memory)). For a fixed disk: an ATA or CompactFlash disk that supports LBA, on a plain IDE or multi-I/O card. An IDE disk without LBA (CHS only) is detected and writable but not validated ([Known limitations](KNOWN-LIMITATIONS.md#fixed-disks)). Setup works without any hard disk. Floppy types 360 KB, 1.2 MB, 720 KB and 1.44 MB are in the tests; 2.88 MB is modelled in software only [U].

## Tier 2: tested in an emulator

| Configuration | What is known |
|---|---|
| 86Box `ami286` (NEAT chipset), image `...-AMIC206.BIN` | Builds and boots [E]. ATAPI CD-ROM, El Torito boot and the second IDE channel have only been exercised here. 86Box 6.0 with the `6350fda` images, 2026-12-14 and 15: boot from hard disk, CD-ROM and floppy; HIMEM with DOS=HIGH; floppy FORMAT of all four sizes; storage with a warm reboot; MS-DOS 6.22 and Windows 3.1 in standard mode (installed, three DOS boxes, Notepad save, File Manager, exit). All passed; details and the two test faults found on the way are in `docs/QUALIFICATION-PUBLIC.md` sections 5 to 7. Those images had older NEAT code. The code in the release was written from the chipset's data books on 2026-12-26: see the NEAT row below. |
| 86Box `pb286`, the PB686 pair staged as `LB_V332P.BIN` (the U41 LOW / EVEN file) and `HB_V332P.BIN` (the U40 HIGH / ODD file) | The second machine in the same runs [E]: the floppy FORMAT, storage and Windows 3.1 standard-mode rows ran on both machines (`docs/QUALIFICATION-PUBLIC.md` sections 6 and 7). The reset sequence ran on this machine: 100 resets in a row, 99 warm and 1 cold, then a file compare. A separate run made 50 cold boots, in two sets of 25. This is 86Box's model of a Packard Bell 286 and says nothing more about a real PB686 than Tier 1 does. |
| 86Box `senorscat286` (C&T SCAT, 82C235), board `86box-scat` | Released for 86Box only, from v0.9.0-rc.3. Built from the C&T data book, 2026-12-23 [E]: starts, opens Setup and sizes memory at 512, 640, 1024, 1536, 2048, 3072 and 4096 KB (at 3072 KB, 1 MB goes unused); MS-DOS 6.22 from floppy and IDE disk, HIMEM with DOS=HIGH at 1 MB and 4 MB, warm restart. No ATAPI. Never run on a physical SCAT board. |
| 86Box `pc7286` (VLSI SCAMP, VL82C311), board `86box-scamp` | Released for 86Box only, from v0.9.0-rc.3. Built from the VLSI data book, 2026-12-23 [E]: starts, opens Setup and sizes memory at 1, 2, 3, 4, 5, 6, 8, 12 and 16 MB (above 16 MB the rest goes unused); MS-DOS 6.22 from floppy, and from IDE disk with a warm restart; HIMEM with DOS=HIGH at 1, 4 and 16 MB. The machine's own disk controller and serial ports need its super I/O chip set up, which Atlas does not do, so the disk runs used a helper floppy. No ATAPI. Never run on a physical SCAMP board. |
| C&T NEAT (CS8221: 82C211, 82C212, 82C215), board `86box-neat`, file `ATLAS286-NEAT-UNTESTED.BIN` | Released from v0.92, untested. Written from two editions of the C&T data book, 2026-12-26, and run on a CPU model made from the same books. 86Box 6.0 `ami286`, 2026-12-26 [E]: 9 of 9 runs from 640 KB to 8 MB, with DOS from floppy and hard disk, a warm restart and HIMEM. No board with this chipset has run it yet. From v0.95 it works with 256 to 640 KB of base memory (v0.94 and earlier needed 640); less than 640 KB has been checked on the CPU model [U] and in 86Box [E] only. One 64 KB file: a board with two ROM chips needs it split. **Experimental, and looking for its first real board: keep the board's own ROMs, they are the way back, and start with a video card and a floppy drive only.** |
| VLSI TOPCAT 286 (VL82C320 and VL82C331), board `topcat-untested` | Released from v0.9.0-rc.5, untested. Written from the VLSI data manual, 2026-12-24, and run only on a CPU model made from the same manual. 86Box 6.0 has no 286 machine with this chipset, and no board has run it. **Experimental, and looking for its first real board: keep the board's own ROMs, they are the way back, and start with a video card and a floppy drive only.** |
| Headland HT12, board `ht12-untested` | Released from v0.9.0-rc.5, untested. Written from the Headland data sheet, 2026-12-24, and run only on a CPU model made from the same data sheet. 86Box 6.0 has no machine with this chipset, and no board has run it. **Experimental, and looking for its first real board: keep the board's own ROMs, they are the way back, and start with a video card and a floppy drive only.** |
| ZyMOS POACH / Intel 82230 and 82231, board `poach-untested` | Released from v0.9.0-rc.6, untested. The board sets the memory, so Atlas programs nothing. Two 27256-type chips. Written from Intel's data sheet, which does not name ZyMOS. Run on a CPU model, 2026-12-25 [U]. 86Box 6.0 `ibmat`, which has no POACH chips, 2026-12-25 [E]: MS-DOS 6.22 from floppy at 640 KB. **Experimental, and looking for its first real board: keep the board's own ROMs, they are the way back, and start with a video card and a floppy drive only.** |
| Western Digital / Faraday FE3400 and FE3400B (FE3000A, FE3010 or FE3010B, FE3020, FE3030), board `fe3400-untested` | Released from v0.9.0-rc.7, untested. The board sets the memory, so Atlas programs nothing. Two 27256-type chips. Written from the Faraday and Western Digital data sheets of the FE3000A, FE3010 and FE3010B; none was found for the FE3020 and FE3030. Run on a CPU model, 2026-12-25 [U]. 86Box 6.0 `ibmat`, which has no FE3400 chips, 2026-12-25 [E]: MS-DOS 6.22 from floppy at 640 KB. **Experimental, and looking for its first real board: keep the board's own ROMs, they are the way back, and start with a video card and a floppy drive only.** |
| Western Digital FE3600 (FE3001, FE3010B, FE3021, FE3031), board `fe3600-untested` | Released from v0.9.0-rc.5, untested. Written from the Western Digital manual, 2026-12-24, and since 2026-12-27 also from the later FE3021 data sheet; run only on a CPU model made from the same two books. It takes the initial, early production and production versions of the FE3021 (0.92 and earlier programmed only the initial one). A normal start switches off RAM copies of ROM, write protection and, on the two production versions, EMS and the chip's own A20 gate. It uses the chipset's power-on memory map, so at most 640 KB of the board's own memory, and none if the board has no 256K chips where that map expects them. 86Box 6.0 has no machine with this chipset, and no board has run it. **Experimental, and looking for its first real board: keep the board's own ROMs, they are the way back, and start with a video card and a floppy drive only.** |
| Headland HT22 with a 286, board `ht22-untested` | Released from v0.9.0-rc.5, untested. Written from the Headland data sheet, 2026-12-24, and run only on a CPU model made from the same data sheet. The board has no memory until the BIOS sets the chip, so every start depends on this code being right. It finds and uses 512 KB to 16 MB in the layouts the data sheet lists; on boards above 1 MB, 384 KB stay unused. The data sheet describes one move for that memory, up by 384 KB to 1 MB (p. 76, p. 89), and such a board already has memory at that address. Atlas makes the move on 1 MB boards only; on the others the chip can still give the 384 KB to expanded memory (EMS) or shadow RAM, which Atlas does not set up. With mixed memory sizes the data sheet does not print which bank comes first in memory: if the chip does not put the first bank first, Atlas goes back to 512 KB. 86Box 6.0 has no 286 machine with this chipset, and no HT22 board has run it. The HT21 has no data sheet here and is not covered. **Experimental, and looking for its first real board: keep the board's own ROMs, they are the way back, and start with a video card and a floppy drive only.** |
| Suntac ST62C00x / ST62BC00x, boards `suntac-e8-untested` and `suntac-98-untested` | Released from v0.9.0-rc.5, untested. Written from the G S Technology data sheets and the HT-286 and Magitronic B233 board manuals, 2026-12-24, and run only on a CPU model made from the same pages, plus a DOS start on 86Box's plain IBM AT, which has no Suntac chip. The manual asks the BIOS for one register write before memory refresh starts, and the chip cannot be recognised before that write, so these images make it unchecked. There is one image per EMS port: DIP switch 4 on is E8h, off is 98h (HT-286 schematic, Magitronic B233 manual; the text on page 8 of the HT-286 manual has it the other way round). Two 27256 chips, DIP switch 5 off: on the HT-286 the low (even) one goes in ROM1 (IC23), the high (odd) one in ROM3 (IC33). No board has run them. **Experimental, and looking for its first real board: keep the board's own ROMs, they are the way back, and start with a video card and a floppy drive only.** |
| C&T CS8220, board `cs8220-untested` | Released from v0.9.0-rc.5, untested. Straps set the memory, so Atlas programs nothing. Two 27256-type chips, even and odd. 86Box 6.0, 2026-12-24 [E]: starts and opens Setup on `super286c` at 512, 640 and 1024 KB and on `at122`, `wellamerastar` and `dells200` at 640 KB; MS-DOS 6.22 from floppy on `super286c` and `at122`, and from IDE disk on all four; HIMEM with DOS=HIGH at 1 MB on `super286c`. **Experimental, and looking for its first real board: keep the board's own ROMs, they are the way back, and start with a video card and a floppy drive only.** |
| Headland GC103, board `gc103-untested` | Released from v0.9.0-rc.5, untested. Straps set the memory. Atlas does not touch the chip's registers, so a board that leaves the bank pins open shows its first RAM bank only, and EMS left on by a program is not switched off by a warm start. Two 27256-type chips. 86Box 6.0 `quadt286`, 2026-12-24 [E]: starts and opens Setup at 640 and 1024 KB; MS-DOS 6.22 from floppy at 640 and 1024 KB and from IDE disk at 640, 1024, 2048 and 4096 KB; HIMEM with DOS=HIGH at 2 and 4 MB. At 1 MB the emulated machine gives no extended memory, so HIMEM does not load. **Experimental, and looking for its first real board: keep the board's own ROMs, they are the way back, and start with a video card and a floppy drive only.** |
| G-2 GC101/GC102 (`gc10x-untested`), UMC UM82C230 (`um82c230-untested`), VLSI VL82C100 series (`vlsi-100-untested`) | Released from v0.9.0-rc.5, untested. Straps set the memory, so Atlas programs nothing. These differ from the CS8220 ROMs only in the chipset line and the identity and checksum bytes. Two 27256-type chips. Run on a CPU model made from the data sheets, 2026-12-24 [U]. 86Box 6.0 has no machine labelled with these chipsets. **Experimental, and looking for its first real board: keep the board's own ROMs, they are the way back, and start with a video card and a floppy drive only.** |
| VLSI VL82C200 series (VL82C201 to VL82C204), board `vlsi-200-untested` | Released from v0.9.0-rc.5, untested. Straps set the memory; Atlas handles port 92h (reset latch and A20) and, from v0.92, switches off shadow RAM that a program left on when the machine restarts. Two 27256-type chips. Run on a CPU model made from the VLSI data manual, 2026-12-24 [U]. 86Box 6.0 has no machine with this chipset. **Experimental, and looking for its first real board: keep the board's own ROMs, they are the way back, and start with a video card and a floppy drive only.** |
| The IBM 5170 pair on 86Box C&T CS8220 machines: `super286c` (Hyundai Super-286C), `at122`, `wellamerastar`, `dells200` | The published v0.9.0-rc.2 files, 2026-12-23 [E]: all four start and open Setup at 640 KB, `super286c` also at 512 KB and 1 MB. MS-DOS 6.22 from floppy and IDE disk on `super286c` and `at122`, from IDE disk on `wellamerastar`; not tried on `dells200`. The emulator does not show what a real board's custom chips or keyboard controller lines need, so this is not a reason to fit the pair in one. |
| The IBM 5170 pair on 86Box `quadt286` (G2 GC103) | The published v0.9.0-rc.2 files, 2026-12-23 [E]: starts, opens Setup, MS-DOS 6.22 from floppy and IDE disk at 640 KB. The same caution applies. |

Corrected 2026-12-19, two points. The first row used to say "86Box 6.0 with the rc.1 images". The emulator ran the `6350fda` images, which differ from the published `42ad5d5` files only in the identity fields (commit stamp, date and the checksum-balancing bytes). The published files themselves were not run in the emulator. The first row also listed "100 warm reboots and 50 cold boots" under `ami286`. The run records name `pb286` for both, the 100 resets were 99 warm and 1 cold, and the 50 cold boots were a separate run. There is no such log for `ami286`.

Say which emulator version and machine you used when you quote this.

## Tier 3: development tier

| Machine | State |
|---|---|
| IBM 5170 | Experimental files from v0.9.0-rc.2 on. Tested in an emulator and the CPU model [E] [U], and booted DOS on a real PB686 [I]. Waiting for its first real 5170. |

[Trying Atlas on an IBM 5170](IBM-5170.md) says what to do first, what was tested and what was not. [Issue #15](https://github.com/BarelyBooting/Atlas286/issues/15) tracks it. The PB686 pair is not for a 5170, and the 5170 pair is not for any other board.

<details><summary>Superseded text (2026-12-19), from when there was no 5170 file</summary>

> | Machine | State |
> |---|---|
> | IBM 5170 | Development work exists outside this release. It has never been powered on with Atlas and is not part of 0.9. No claim of support. A private development build has been tested in an emulator only (below). |
>
> Notes on the 5170 work (added 2026-12-19). [Issue #15](https://github.com/BarelyBooting/Atlas286/issues/15) tracks it.
>
> - The aim is a 5170 that still has its original IBM BIOS, which needs IBM's setup disk to change a setting. With Atlas the settings would be made in ROM Setup after pressing Del.
> - There is no 5170 image in this preview. Four things are kept apart here:
>   - Public release: v0.9.0-rc.1 has files for the PB686 and for 86Box. It has nothing for a 5170, and none of what follows is part of its qualification.
>   - Private development build: the 5170 work is a separate build that is not published.
>   - Emulator validation [E], 2026-12-19: in 86Box 6.0's IBM AT model, at 256, 512 and 640 KiB of base memory, that build started with its settings lost and no disk in either drive. Del opened Setup. The clock, floppy types and boot order were set from the keyboard and saved, and they were still there after the emulator was closed and started again. An earlier build had booted DOS in 86Box with settings already in place.
>   - Physical validation [I]: none. No real 5170 has run Atlas.
> - What the emulator cannot show: it always reports a good battery, so a real loss of battery power is untested. So are a real keyboard and keyboard controller, any fixed disk, real memory boards and the ROM layouts of real AT boards. No operating system was booted in that test; every drive was empty.
> - The PB686 pair is not for a 5170. It does not fit what an IBM AT needs from its firmware: it carries the PB686's own keyboard-controller and CMOS handling, and its memory check requires 640 KiB. AT boards also differ in the ROM chips they take, so a pair that fits the sockets is not a reason to try it.
> - The 640 KiB requirement belongs to the published images. The 5170 development build has its own memory handling and is not published.
> - The development profile for the 5170 writes CMOS. It keeps its own settings there, and that can replace the fixed-disk configuration the original BIOS stored. After going back to the IBM ROMs, a machine may need to be set up again with IBM's own disk.
> - Atlas drives ST-506/MFM disks from 0.95, with a type set in Setup, and has done so on a controller model only [U]. Up to 0.94 it did not. Fitting Atlas for a while to configure a machine that will go back to the IBM BIOS is not a use I recommend: Atlas can overwrite the settings that were there.
> - Nothing here promises a date, a particular board revision, or a replacement for IBM's diagnostics and adapter utilities.
>
> If you have a 5170, the useful details are which board, how much base memory and which disk controller.

</details>

## Disk cards with their own ROM

SCSI host adapters, and some RLL and ESDI controllers, serve their disks from a boot ROM on the card. Atlas starts the ROM and leaves the disk to it. The [User Guide](USER-GUIDE.md#scsi-rll-and-esdi-cards-with-their-own-rom) says what to set.

This has been tested in simulation only, in two ways.

In 86Box, with the C&T NEAT build and the card makers' own ROMs at DC000 [E]:

| Card | Only the SCSI disk | Beside an IDE disk |
|---|---|---|
| Adaptec AHA-1540B/1542B | MS-DOS 6.22 starts from it as C: | IDE disk is C:, SCSI disk is D: |
| Trantor T130B (8-bit) | MS-DOS 6.22 starts from it as C: | IDE disk is C:, SCSI disk is D: |

In all four, DOS FORMAT, copying and comparing files, CHKDSK and a warm start worked. A small test program made the partition, so FDISK itself has not been tried.

On the CPU model, with the PB686 build, a small test ROM written for this project and a modelled card [U]:

- The card's disk starts the machine when there is no IDE disk. Beside an IDE disk it comes second. Two cards work together, with and without an IDE disk.
- The boot order and the F10 menu choose between the diskette and the card's disk, and diskettes still work once the card has taken over the disk calls.
- The card keeps its interrupt line, DMA channel 5 and the memory it reserves. Ctrl+Alt+Del finds the same drives again.
- A ROM with a wrong checksum is skipped. A ROM that takes 33 seconds to start is waited for.

No real SCSI, RLL or ESDI card has been tried [I]. The Seagate ST01 and ST02 have not been tried anywhere, and no RLL or ESDI card's ROM has run with Atlas.

Not every controller of the time has a ROM. This is what the makers' manuals say:

| Controller | Type | ROM on the card |
|---|---|---|
| Seagate ST01 | SCSI | Yes, at CA000, C8000, CE000 or DE000 |
| Adaptec ACB-2320, ACB-2322 | ESDI | Yes, at C8000 or CC000, or switched off |
| Adaptec ACB-2370, ACB-2372 | RLL | Optional, at C8000 or CC000. The manual asks for drive type 1 in Setup; leave MFM hard disks on Auto in Atlas |
| Western Digital WD1007A-WAH, WD1007A-WA2 | ESDI | Optional |
| Western Digital WD1003-RAH, WD1003-RA2 | RLL | No |

A controller with no ROM needs a BIOS that runs it. From v0.95 Atlas runs MFM disks on a 16-bit WD1003 type controller, in every ROM except the PB686's ([user guide](USER-GUIDE.md#old-mfm-hard-disks)). It can't use the disks of an RLL or ESDI controller that has no ROM.

## Tier 4: untested

Other 286 boards, other chipsets, other IDE adapters and drives. They may work. Nothing here says they do. "Same chipset" does not make a board supported.

## Unsupported

- MFM disks on the PB686 ROM, on 8-bit controllers, and RLL or ESDI controllers without a ROM of their own. MFM disks on a 16-bit WD1003 type controller are new in 0.95 with the other ROMs, checked with a modelled controller only [U].
- Booting from a B: that stays B:. A disk in B: starts as A: (from v0.95; MS-DOS 6.22 has started that way from the 1.2 MB drive of the PB686 [I]).
- CHS-only IDE disks (no LBA) as a tested configuration. Atlas does not refuse them: one that identifies itself is presented as a hard disk and can be written to. One has run on the PB686, the WDAC280 described above [I]; the others have been checked with modelled drives only [U].
- Chipset settings beyond the Chipset page of the NEAT, SCAT and SCAMP ROMs, a password for starting the PC, a logo screen, BIOS Boot Specification entries.
- 386 and later CPUs. The image must contain only 286 instructions, and a test checks that.

Reports of hardware or software that works or fails are welcome. Use the [hardware compatibility form](https://github.com/BarelyBooting/Atlas286/issues/new?template=hardware-compatibility.yml) or the OS compatibility form on GitHub Issues. If nothing appeared on the screen, "no banner" is a valid report. A working report on an untested board moves it forward only when it comes with the version shown on the screen, the ROM file name and the board details.

If you have not tried Atlas and want to know where your board stands, use the [Identify my 286](https://github.com/BarelyBooting/Atlas286/issues/new?template=identify-my-286.yml) form. Board markings or a photo is enough to start. Do not program a file for another board to find out. GitHub needs a free account for either form.
