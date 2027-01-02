<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Atlas 286: known limitations

Updated 2027-01-01 for v0.95.

Updated 2026-12-19: the memory requirement, the fixed-disk scope and the line about the published files were added. They describe v0.9.0-rc.1 as released; nothing in the ROM changed.

## Memory: 256 to 640 KiB of conventional memory

From v0.95 every Atlas ROM starts with 256 to 640 KiB of conventional (base) memory, in steps of 64 KiB. Extended memory is counted separately and does not make up for missing conventional memory.

- Atlas keeps its own working data in the top 1 KiB of the memory it finds. So a machine with 640 KiB reports 639 KB, one with 512 KiB reports 511 KB, and one with 256 KiB reports 255 KB, on the start-up screen, in Setup and in DOS. That reading is correct.
- Below 256 KiB the machine halts before there is a picture: POST code F6h, two long and four short beeps.
- Memory between two steps is not used. With 600 KiB, for example, Atlas uses 576.
- For the PB686 and NEAT ROMs, less than 640 KiB is new in v0.95 and has been checked on a CPU model and in the 86Box emulator only. No real PB686 or NEAT board has started Atlas with less than 640 KiB. If you try one, please [tell me how it went](https://github.com/BarelyBooting/Atlas286/issues).
- An operating system or a program can need more memory than your machine has. Atlas can't change that.

Up to and including v0.94, the PB686 and NEAT ROMs needed all 640 KiB. With less they stopped at POST code F7h with `Base memory is not 640 KB: system halted. Check the RAM.`

## IBM 5170: experimental

The 5170 pair works in 86Box and in the project's CPU model, and it has booted DOS on a real 286, the test PB686. It is waiting for its first real 5170. It replaces the settings the IBM BIOS kept in CMOS. The rest is in [Trying Atlas on an IBM 5170](IBM-5170.md).

## Chipset settings: not tried on a real board

The Chipset page (0.95) was made from the data books. Shadow RAM works in 86Box on its NEAT, SCAT and SCAMP machines. **The wait states and the bus speed of the NEAT ROM are untested on a real NEAT board.** An emulator can't show a setting that is too fast, because its memory and cards never are. What Atlas does when a setting gives wrong data or stops the machine can only be tested on a CPU model. A passed memory test is no guarantee: it runs for seconds, on a cold or a warm machine but not both, and it doesn't test the cards. The disk check that goes with the bus speed and card settings reads one sector of the first hard disk; without a hard disk there is none.

There is no refresh setting: the NEAT data book describes none.

## Fixed disks

For a fixed disk, use an IDE drive or a CompactFlash card that supports LBA, on a plain IDE or multi-I/O card. Old ST-506/MFM drives are supported from 0.95 in simulation only; see [MFM hard disks](#mfm-hard-disks). None of this is needed for Setup: the clock, floppy types and boot order can be set with no hard disk fitted.

IDE drives without LBA (CHS only) have had little testing on real hardware. If the drive identifies itself with a usable geometry, POST shows its size followed by `CHS`, and programs can read it and write to it. POST and Setup do not write to it themselves. One such drive has run on a real PC: a 1991 Western Digital WDAC280 (81 MB) in the PB686, in December 2026, with test builds of v0.95. It started DOS and Windows 3.0, and files written to it were read back and compared without a difference. Other models have only been tried as modelled drives. Do not connect one that holds data you need. If you are not sure whether your drive supports LBA, treat it as CHS only.

Corrected 2026-12-22: this section used to say "CHS-only disks are refused on purpose." That was wrong for v0.9.0-rc.1.

Disks that are slow to spin up (from v0.95): at power-on Atlas waits for a disk that is still spinning up, within the same time limit it always had (31 seconds on the first IDE channel, 10 on the second). A disk can still be missed at a cold start in two cases:

- It is still spinning up beside a drive on the same cable that is already ready, such as a CompactFlash card or a quicker disk. Some drives, our 1991 Western Digital among them, don't say they are busy while they spin up, and Atlas cannot tell such a drive from an empty position. It stops waiting as soon as the other drive is ready, so that a PC with one drive does not wait at every start for a second one that isn't there. With two slow disks, the one that is ready second may be missed in the same way. A drive that does say it is busy (BSY alone) is still waited for.
- It is busy and shows BSY, DRQ and ERR all at once, beside a ready drive. On our PB686 the empty second position reads like that, so Atlas takes it to mean "no drive". A busy drive that reads the same way is missed. We have not seen a real drive do that.

A restart, with both drives already spinning, finds a disk that was missed at a cold start. Both cases have been checked on a software model. Two real drives on one cable have not been tried.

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
- The published `42ad5d5` files (v0.9.0-rc.1) have no recorded run on the PB686. The board ran `af60eb3`, the emulator ran `6350fda`, and the published set differs from the first in a reworded CMOS checksum warning and the identity fields (commit stamp, date and the checksum-balancing bytes), and from the second in the identity fields only ([Compatibility](COMPATIBILITY.md#which-build-ran-where)). Burned EPROMs are not qualified; the board ran on One ROMs. With an 80287 fitted, One ROMs need [slow 2 mA data pins](USER-GUIDE.md#with-one-rom).
- The final image ran on the board: 2 clean cold boots and 5 clean warm resets, plus 2 IOCHK halts (E1). The planned endurance gate of 20 cold and 20 warm boots (`docs/QUALIFICATION-0.9.md`) was not completed on the final image. The owner waived it for v0.9.0-rc.1. Results from the earlier build e6d124b are history and do not count for the final image.
- ATAPI CD-ROM, El Torito boot and the second IDE channel are tested in the emulator only.
- The 2.88 MB floppy type is modelled in software only.

## Behaviour

- Keys typed during POST are discarded except Del, F10 and F12.
- Add-in card interrupts (after v0.93): a line that a card's ROM switched on stays on at boot only if its interrupt vector then points outside the BIOS (IRQ3-7, 10-12, 14 and 15). A card ROM that switches a line on and leaves the handler for a later driver finds it off again; a DOS driver normally switches its own line on. The rest of the lines a ROM opened are switched off, so a stray interrupt has nowhere to go. Checked on a CPU model only.
- A disk in B: starts as A: (from v0.95, in the boot menu and the boot order), and the drive you call A: is B: until the next restart. Setup can also swap the two drives for good (from v0.93). Programs that run the floppy controller without the BIOS do not see either swap. On the test PB686, MS-DOS 6.22 has started from the 1.2 MB drive with the boot order "B: then C:". B: in the F10 menu has been tried on a software model and in the 86Box emulator only.
- Disks partitioned under another BIOS, or under an early Atlas build: from v0.95 Atlas takes the heads and sectors from the partition table when that and the first FAT partition agree on them. Otherwise it uses the disk's own geometry when it is LBA-capable and fits 1024 cylinders and 16 heads, and such a disk may need repartitioning. That includes disks with 256 heads, partitions that end beyond cylinder 1023, and disks with no FAT partition first. Checked with modelled disks only.
- The Setup password (from v0.95) only stops casual changes. A line or two in DEBUG clears it, about one wrong password in 2,000 also works, and the ROM monitor on COM1 does not ask for it.
- CHS calls see at most 8.4 GB of a disk; extended calls see up to 137 GB (LBA28).
- Disk and diskette buffers above 1 MB (the HMA, FFFF:0010 to FFFF:FFFF): with address bit 20 open (A20) a read or write to such a buffer works on the INT 13h fixed disk, CD-ROM/Zip, El Torito emulated diskette and the diskette itself. A buffer that runs past FFFF:FFFF, or that reaches 100000h while A20 is closed (where a 286 would wrap the address to low memory), is refused before any command: AH=09h, CF set, AL=0, nothing written. A verify has no buffer and is not checked. INT 15h AH=87h uses 24-bit addresses and is not affected.
- A few programs restart the boot with shutdown code 04h, without a full start-up. After that, DMA channels 0 to 3 stay closed, so a disk card that uses one of them may not read its disk until the next full start (from reading the code; not seen on a real card).
- Programs that clear memory up to 640 KB without asking the BIOS can overwrite Atlas's working area in the top 1 KB of base memory. On a machine with less memory, they reach for memory that is not there as well.

## MFM hard disks

New in 0.95, in every ROM except the PB686's: hard disks on a 16-bit controller of the WD1003 type at the primary address (1F0h, IRQ 14). How to set one up is in the [user guide](USER-GUIDE.md#old-mfm-hard-disks).

- No real MFM controller or drive has run it yet; it has only been simulated. The controller model was written from the makers' manuals. Do not connect a disk that holds data you need.
- The drive type must be set in Setup; Atlas doesn't guess it. Types 1 to 14, 16 to 23 and User (up to 1024 cylinders, 16 heads, 63 sectors) are there. Types 24 to 46 are not.
- A very old IDE disk that doesn't identify itself looks like an MFM disk once a type is set. Don't set a type for a drive with a single 40-wire cable, and never format one.
- Not covered: 8-bit XT controllers, a second MFM controller, RLL and ESDI controllers without a ROM of their own. A card with its own BIOS ROM runs its own disks, and Atlas leaves them alone.
- The step rate is 35 microseconds only when every MFM drive has shown at start-up that it follows it. Otherwise it is 3.5 ms.
- As on an AT, programs are told one cylinder less than the drive has. The last one can still be read and written.
- For MFM disks the last byte of the INT 41h or 46h table holds the drive type. On other disks it is 0.
- `MFMFMT.COM` has been run with a modelled controller and in the 86Box emulator only.

## Not included yet

Chipset settings beyond the Chipset page of the NEAT, SCAT and SCAMP ROMs, a password for starting the PC, a logo screen, BIOS Boot Specification boot entries, a POST summary table, further POST checks, other boards.

## Provenance

Atlas is written from scratch, but its history is not clean-room: see `docs/PROVENANCE.md`.
