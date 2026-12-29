<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Atlas 286: known limitations

Updated 2026-12-19: the memory requirement, the fixed-disk scope and the line about the published files were added. They describe v0.9.0-rc.1 as released; nothing in the ROM changed.

## Memory: 640 KiB of conventional memory is required

This section is about the PB686 pair and the 86Box image. The IBM 5170 pair, added in v0.9.0-rc.2, works with 256 to 640 KiB ([IBM 5170](IBM-5170.md)).

The PB686 pair and the 86Box image start only on a machine with a full 640 KiB of conventional (base) memory.

- What the source specifies for a 256 or 512 KiB configuration: POST shows the banner and the memory count, then stops with `Base memory is not 640 KB: system halted. Check the RAM.`, POST code F7h, one long and four short beeps. That halt comes before the Setup prompt, so Setup is not reached. See [POST codes](POST-CODES.md). This describes the memory check, not every board: a machine nobody has tried can stop earlier for reasons of its own.
- Extended memory does not fill the gap. Memory above 1 MB is counted separately, and only RAM that brings the base up to 640 KiB helps.
- Why: Atlas keeps its own working data in the top 1 KiB of conventional memory, at a fixed place just under 640 KiB. If that kilobyte is not there, Atlas has nowhere to put it.
- This is also why a full machine reports 639 KB, on the POST memory line and in Setup. 640 KiB is fitted, Atlas holds 1 KiB, and 639 KiB is what DOS and programs get. That reading is correct.

Both published images carry this check, the PB686 pair and the 86Box test image. In 86Box, give the machine at least 640 KiB. The IBM 5170 pair has its own memory handling, and nothing above describes it.

## IBM 5170: experimental

The 5170 pair works in 86Box and in the project's CPU model, and it has booted DOS on a real 286, the test PB686. It is waiting for its first real 5170. It replaces the settings the IBM BIOS kept in CMOS. The rest is in [Trying Atlas on an IBM 5170](IBM-5170.md).

## Fixed disks

For a fixed disk, use an IDE drive or a CompactFlash card that supports LBA, on a plain IDE or multi-I/O card. Original ST-506/MFM drives and their controllers are not supported. None of this is needed for Setup: the clock, floppy types and boot order can be set with no hard disk fitted.

IDE drives without LBA (CHS only) are detected but not validated. If the drive identifies itself with a usable geometry, POST shows its size followed by `CHS`, and programs can read it and write to it. POST and Setup do not write to it themselves. Both published images behave this way in the project's CPU model, with modelled drives. No such drive has been qualified on real hardware. Do not connect one that holds data you need. If you are not sure whether your drive supports LBA, treat it as CHS only.

Corrected 2026-12-22: this section used to say "CHS-only disks are refused on purpose." That was wrong for v0.9.0-rc.1.

## Our test machine (E1, P1)

Current summary (2026-12-28). The one test PB686 is old and had two separate faults. The first stopped when its add-in memory card came out. The second is still open.

- E1, IOCHK ([issue #6](https://github.com/BarelyBooting/Atlas286/issues/6)): the test PB686 used to stop at times while DOS was starting, with `I/O channel check (IOCHK) - system halted`. The parity check on its DFI memory card raised this. Without the card, Atlas 0.93 started DOS in 20 of 20 starts, with no halt and no memory error. We now treat this as a fault of that card.
  - The fault came and went, so 20 clean starts are strong evidence, not proof. With the card in, one round of 20 cold starts had 14 halts.
  - The card really did end up with wrong data. Test ROMs that repeat one short pattern of memory accesses left wrong data in 97 of 219 rounds at 12 MHz, and in 0 of 110 at 8 MHz. Every wrong word was in the card's bank 0, in the low byte only.
  - We did not find out which part of the card is bad, and we have stopped looking. The card stays out.
  - If you see this halt with an old memory card, don't just switch the card's parity check off. That stops the halts, but probably not the damage. Try the machine without the card first.
- P1, RAM parity ([issue #7](https://github.com/BarelyBooting/Atlas286/issues/7)): a parity fault repeats at the same offset in each 512-byte block of one 256 KB bank, though the data reads back correct. The event of 2026-09-07 under the original BIOS was recorded as a memory parity interrupt, so it belongs here and not under E1.

If your PB686 does the same, please say so on the issue: a second machine would settle a lot.

<details><summary>Earlier dated text, kept as written</summary>

Summary of 2026-12-27 (replaced 2026-12-28):

Current summary (2026-12-27). The one test PB686 is old, and it has two separate faults. The first comes from its memory card. No part has been proven bad for either, so both issues stay open.

- E1, IOCHK ([issue #6](https://github.com/BarelyBooting/Atlas286/issues/6)): the test PB686 sometimes stops while DOS is starting, with `I/O channel check (IOCHK) - system halted`. The parity check on its DFI memory card raises this. With the check on, 14 of 20 cold starts halted. With it off, 0 of 20. Back on, 8 of 20.
  - The card really does end up with wrong data. Test ROMs that repeat one short pattern of memory accesses left wrong data in 97 of 219 rounds at 12 MHz, and in 0 of 110 at 8 MHz. Every wrong word was in the card's bank 0, in the low byte only.
  - Eight chips failing together points to something they share, such as a control signal, a driver chip or a bad joint. That is a suspicion. No part has been proven bad.
  - The pattern Atlas uses to access memory may be what sets it off, and another BIOS might rarely hit it. Faulty hardware is still much the likelier cause, because ordinary memory accesses shouldn't change data somewhere else on a card.
  - If you see this halt with an old memory card, don't just switch the card's parity check off. That stops the halts, but probably not the damage. Try the machine without the card first.
- P1, RAM parity ([issue #7](https://github.com/BarelyBooting/Atlas286/issues/7)): a parity fault repeats at the same offset in each 512-byte block of one 256 KB bank, though the data reads back correct. The event of 2026-09-07 under the original BIOS was recorded as a memory parity interrupt, so it belongs here and not under E1.

Summary of 2026-12-24, with counts from 2026-12-25 (replaced 2026-12-27):

The one test PB686 is old, and it has two separate faults that are suspected hardware. Neither has been tracked down, so both issues stay open.

- E1, IOCHK ([issue #6](https://github.com/BarelyBooting/Atlas286/issues/6)): the test PB686 sometimes stops while DOS is starting, with `I/O channel check (IOCHK) - system halted`. On 2026-12-25 it did so in 19 of 84 cold starts with the PB686's own ROM and its memory card's parity check on, in three short bursts with long quiet spells between. With that check off, there were no halts in 10 starts. The add-in memory card or its contacts are the leading suspect, not proven. No record shows an IOCHK halt under the original BIOS.

Neither cause has been measured.

Status (2026-12-13, owner ruling): E1 is a known issue, owner-accepted, suspected hardware, not proven. It is reopened as a blocker if evidence implicates Atlas or shows a corruption or hardware-damage risk. P1 is open on the same footing.

E1 on 2026-12-13: three IOCHK halts on this one board, one on the earlier image e6d124b and two on the final image af60eb3. The cause is unattributed. An offline reading of our own source found no Atlas defect, but that is reading, not measurement. The address in the report on the final image (F000:896E) is the return of the serial-console poll in the "Press DEL" wait loop, so it shows where the CPU was waiting, not what raised the line. Port 61h bit 6 is the ISA I/O channel check, not RAM parity. A timing interaction between Atlas and this board is not ruled out, and the two images were not compared from the same cold start. Neither Atlas nor the board is cleared or blamed. The counts and the other physical results are in `docs/QUALIFICATION-PUBLIC.md`.

The bench PB686 has stopped at power-on with `I/O channel check (IOCHK) - system halted`, 14 times on record to 2026-11-27, once at the end of POST on a plain boot. A separate RAM parity fault repeats at the same offset in each 512-byte block of one 256 KB bank, though the data reads back correct. A parity event also happened under the original Phoenix BIOS on 2026-09-07. The power supply has never been recapped. The leading suspicion is the board or its supply, but that is a hypothesis, not a finding. Neither E1 nor P1 is closed. The planned order of checks is in `docs/QUALIFICATION-0.9.md`.

</details>

## Scope

- One qualified board, the PB686. One PB686 does not show that Atlas works on other chipsets.
- v0.9.0-rc.7 (`09721f3`): the FE3400 files booted MS-DOS 6.22 on the test PB686 on 2026-12-26 and passed 17 of 17 kit tests. The other 17 sets differ from the v0.9.0-rc.6 files only in the version, date, commit and checksum bytes.
- v0.9.0-rc.6 (`ee1b8b3`): the POACH and SCAT files booted MS-DOS 6.22 on the test PB686 on 2026-12-25 and passed 17 of 17 kit tests. The other 15 sets differ from the v0.9.0-rc.5 files, which did the same that day, only in the version, date, commit and checksum bytes. Every ROM with `UNTESTED` in its name has yet to meet its own chipset.
- All four published v0.9.0-rc.4 sets (`50ed128`) booted MS-DOS 6.22 on the test PB686 on 2026-12-24 and passed 17 of 17 kit tests ([Compatibility](COMPATIBILITY.md#atlas-roms-on-a-real-pb686)). Their PB686, IBM 5170 and SCAMP files differ from v0.9.0-rc.3 only in the version, commit and checksum bytes. The SCAT and SCAMP images are for 86Box only.
- The published `5049eff` PB686, IBM 5170 and SCAMP files (v0.9.0-rc.3) booted MS-DOS 6.22 on the test PB686 on 2026-12-24 and passed 17 of 17 kit tests ([Compatibility](COMPATIBILITY.md#atlas-roms-on-a-real-pb686)). The SCAT file hung in the memory test there; v0.9.0-rc.4 fixes that. The PB686 and IBM 5170 pairs differ from v0.9.0-rc.2 only in the version, commit, date and checksum bytes. The SCAT and SCAMP images are for 86Box only.
- The published `df7a027` files (v0.9.0-rc.2) have no recorded run on a real board. They differ from v0.9.0-rc.1 only in the version, commit, date and checksum bytes, apart from the new IBM 5170 pair.
- The published `42ad5d5` files (v0.9.0-rc.1) have no recorded run on the PB686. The board ran `af60eb3`, the emulator ran `6350fda`, and the published set differs from the first in a reworded CMOS checksum warning and the identity fields (commit stamp, date and the checksum-balancing bytes), and from the second in the identity fields only ([Compatibility](COMPATIBILITY.md#which-build-ran-where)). Burned EPROMs are not qualified; the board ran on One ROMs.
- The final image ran on the board: 2 clean cold boots and 5 clean warm resets, plus 2 IOCHK halts (E1). The planned endurance gate of 20 cold and 20 warm boots (`docs/QUALIFICATION-0.9.md`) was not completed on the final image. The owner waived it for v0.9.0-rc.1. Results from the earlier build e6d124b are history and do not count for the final image.
- ATAPI CD-ROM, El Torito boot and the second IDE channel are tested in the emulator only.
- The 2.88 MB floppy type is modelled in software only.

## Behaviour

- Keys typed during POST are discarded except Del, F10 and F12.
- Add-in card interrupts (after v0.93): a line that a card's ROM switched on stays on at boot only if its interrupt vector then points outside the BIOS (IRQ3-7, 10-12, 14 and 15). A card ROM that switches a line on and leaves the handler for a later driver finds it off again; a DOS driver normally switches its own line on. The rest of the lines a ROM opened are switched off, so a stray interrupt has nowhere to go. Checked on a CPU model only.
- No booting from B: as B:. Setup can swap the two floppy drives (from v0.93). Programs that run the floppy controller without the BIOS do not see the swap.
- Disks partitioned under another BIOS, or under an early Atlas build, may need repartitioning; Atlas uses the disk's own geometry when it is LBA-capable and fits 1024 cylinders and 16 heads.
- CHS calls see at most 8.4 GB of a disk; extended calls see up to 137 GB (LBA28).
- Disk and diskette buffers above 1 MB (the HMA, FFFF:0010 to FFFF:FFFF): with address bit 20 open (A20) a read or write to such a buffer works on the INT 13h fixed disk, CD-ROM/Zip, El Torito emulated diskette and the diskette itself. A buffer that runs past FFFF:FFFF, or that reaches 100000h while A20 is closed (where a 286 would wrap the address to low memory), is refused before any command: AH=09h, CF set, AL=0, nothing written. A verify has no buffer and is not checked. INT 15h AH=87h uses 24-bit addresses and is not affected.
- Programs that clear memory up to 640 KB without asking the BIOS can overwrite Atlas's working area in the top 1 KB of base memory.

## Not included yet

Chipset tuning pages, a password, a logo screen, low-level format tools, ST-506/MFM disks, BIOS Boot Specification boot entries, a POST summary table, further POST checks, other boards.

## Provenance

Atlas is written from scratch, but its history is not clean-room: see `docs/PROVENANCE.md`.
