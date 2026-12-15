<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Atlas 286 0.9: known limitations (2026-12-12)

## Open fault on the test machine (E1, P1): not closed

Status (2026-12-13, owner ruling): E1 is a known issue, owner-accepted, suspected hardware, not proven. It is reopened as a blocker if evidence implicates Atlas or shows a corruption or hardware-damage risk. P1 is open on the same footing.

E1 on 2026-12-13: three IOCHK halts on this one board, one on the earlier image e6d124b and two on the final image af60eb3. The cause is unattributed. An offline reading of our own source found no Atlas defect, but that is reading, not measurement. The address in the report on the final image (F000:896E) is the return of the serial-console poll in the "Press DEL" wait loop, so it shows where the CPU was waiting, not what raised the line. Port 61h bit 6 is the ISA I/O channel check, not RAM parity. A timing interaction between Atlas and this board is not ruled out, and the two images were not compared from the same cold start. Neither Atlas nor the board is cleared or blamed. The counts and the other physical results are in `docs/QUALIFICATION-PUBLIC.md`.

The bench PB686 has stopped at power-on with `I/O channel check (IOCHK) - system halted`, 14 times on record to 2026-11-27, once at the end of POST on a plain boot. A separate RAM parity fault repeats at the same offset in each 512-byte block of one 256 KB bank, though the data reads back correct. A parity event also happened under the original Phoenix BIOS on 2026-09-07. The power supply has never been recapped. The leading suspicion is the board or its supply, but that is a hypothesis, not a finding. Neither E1 nor P1 is closed. The planned order of checks is in `docs/QUALIFICATION-0.9.md`.

## Scope

- One qualified board, the PB686. One PB686 does not show that Atlas works on other chipsets.
- The final image ran on the board: 2 clean cold boots and 5 clean warm resets, plus 2 IOCHK halts (E1). The planned endurance gate of 20 cold and 20 warm boots (`docs/QUALIFICATION-0.9.md`) was not completed on the final image. The owner waived it for this release candidate. Results from the earlier build e6d124b are history and do not count for the final image.
- ATAPI CD-ROM, El Torito boot and the second IDE channel are tested in the emulator only.
- The 2.88 MB floppy type is modelled in software only.

## Behaviour

- Keys typed during POST are discarded except Del, F10 and F12.
- No booting from B:; no A:/B: swap.
- Disks partitioned under another BIOS, or under an early Atlas build, may need repartitioning; Atlas uses the disk's own geometry when it is LBA-capable and fits 1024 cylinders and 16 heads.
- CHS calls see at most 8.4 GB of a disk; extended calls see up to 137 GB (LBA28).
- Disk and diskette buffers above 1 MB (the HMA, FFFF:0010 to FFFF:FFFF): with address bit 20 open (A20) a read or write to such a buffer works on the INT 13h fixed disk, CD-ROM/Zip, El Torito emulated diskette and the diskette itself. A buffer that runs past FFFF:FFFF, or that reaches 100000h while A20 is closed (where a 286 would wrap the address to low memory), is refused before any command: AH=09h, CF set, AL=0, nothing written. A verify has no buffer and is not checked. INT 15h AH=87h uses 24-bit addresses and is not affected.
- Programs that clear memory up to 640 KB without asking the BIOS can overwrite Atlas's working area in the top 1 KB of base memory.

## Not in 0.9

Chipset tuning pages, a password, a logo screen, low-level format tools, ST-506/MFM disks, BIOS Boot Specification boot entries, a POST summary table, further POST checks, other boards.

## Provenance

Atlas is written from scratch, but its history is not clean-room: see `docs/PROVENANCE.md`.
