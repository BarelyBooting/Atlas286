<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Compatibility (v0.9.0-rc.1)

Every line says where it was proven. [I] real hardware, [E] the 86Box emulator, [U] the CPU model the tests run on (Unicorn, a 286 configuration), [S] reading the source. An emulator or a model is not evidence about a real board.

## Tier 1: tested on real hardware

| Machine | What is known |
|---|---|
| Packard Bell PB686: TI TACT82xxx chipset, 80286 at 8 or 12 MHz, two 32 KB ROMs (U41 even, U40 odd), fitted as a pair of One ROMs | An earlier release candidate (`8fce8b8`, 2026-10-30) ran a bench campaign on this board [I]: cold boots, warm boots by Ctrl+Alt+Del, the F10 boot menu, DOS 6.22 from a CompactFlash card, floppy format and verify, Windows 3.1 in standard mode. The record is internal engineering record, not published. The final image of this release candidate (`af60eb3`, 2026-12-13) was tested on it too: see the list below. The endurance gate was not completed and was waived. |

Physical tests on this board, 2026-12-13 [I], one unit. Counts come from the maintainer's run records, derived by counting capture files.

- Final tested image `af60eb3` (banner `Atlas 286 (universal) 0.9r1 (2026-12-13 af60eb3 RELEASE)`, ROM CRC 76DCD398). Passed: both One ROMs programmed and read back exactly, identity banner, ROM CRC read from DOS, ATLTEST 17 PASS 0 FAIL 0 SKIP, FPUID PASS, 2 cold boots (power cycled) and 5 warm resets, all booting to a DOS prompt. Two resets of the final image ended in IOCHK (see E1): 1 cold-flag soft reset and 1 warm reset.
- Earlier build `e6d124b` (a different image, history only, not counted for the final image): programming exact, ATLTEST 17/0/0, FPUID PASS, 19 clean cold boots, 53 clean warm resets, 1 warm reset ended in IOCHK.
- Endurance gate on the final image: not passed. It stopped after its first cycle when the bench's daily IOCHK limit was reached, and the owner waived it for this release candidate.
- The released images differ from `af60eb3` in two places only: the reworded CMOS checksum warning (same slot, no code moved) and the identity fields. So the rc.1 images themselves have not run on this board. Details: `docs/QUALIFICATION-PUBLIC.md` section 8.

Two caveats are open and stated here so you can weigh them (details in `docs/KNOWN-LIMITATIONS.md`):

- E1: the test PB686 has halted at power-on with `I/O channel check (IOCHK) - system halted`, 14 times on record to 2026-11-27. It also happened once under the original Phoenix BIOS on 2026-09-07 (a parity event). The cause is not found. The leading suspicion is the board or its power supply, which has never been recapped, but that is a hypothesis.
- P1: a RAM parity fault repeats at the same offset in each 512-byte block of one 256 KB bank, though the data reads back correct.

Status (2026-12-13, owner ruling): E1 is a known issue, owner-accepted, suspected hardware, not proven. It is reopened as a blocker if evidence implicates Atlas or shows corruption or hardware-damage risk. Neither fault is closed. On 2026-12-13 E1 showed up 3 times on this one board (1 on `e6d124b`, 2 on `af60eb3`), cause unattributed. The offline reading of our source found no Atlas defect, which is a limited result: it is reading, not measurement. F000:896E, the address in the final-image reports, is the return of the serial-console poll in the "Press DEL" wait loop and shows where the CPU was waiting. Port 61h bit 6 is the ISA I/O channel check, not parity. A timing interaction is not ruled out and the two images were not compared from the same cold start. If your PB686 shows the same, please report it.

Also needed on the PB686: an ATA or CompactFlash disk that supports LBA (CHS-only disks are refused on purpose) on a plain IDE or multi-I/O card. Floppy types 360 KB, 1.2 MB, 720 KB and 1.44 MB are in the tests; 2.88 MB is modelled in software only [U].

## Tier 2: tested in an emulator

| Configuration | What is known |
|---|---|
| 86Box `ami286` (NEAT chipset), image `...-AMIC206.BIN` | Builds and boots [E]. ATAPI CD-ROM, El Torito boot and the second IDE channel have only been exercised here. 86Box 6.0 with the rc.1 images, 2026-12-14 and 15: boot from hard disk, CD-ROM and floppy; HIMEM with DOS=HIGH; floppy FORMAT of all four sizes; storage with a warm reboot; 100 warm reboots and 50 cold boots; MS-DOS 6.22 and Windows 3.1 in standard mode (installed, three DOS boxes, Notepad save, File Manager, exit). All passed; details and the two test faults found on the way are in `docs/QUALIFICATION-PUBLIC.md` sections 5 to 7. |

Say which emulator version and machine you used when you quote this.

## Tier 3: development tier

| Machine | State |
|---|---|
| IBM 5170 | Development work exists outside this release. It has never been powered on with Atlas and is not part of 0.9. No claim of support. |

## Tier 4: untested

Other 286 boards, other chipsets, other IDE adapters and drives. They may work. Nothing here says they do. "Same chipset" does not make a board supported.

## Unsupported

- ST-506 and MFM disks, CHS-only IDE disks, booting from B:, an A:/B: swap.
- Chipset tuning pages, a password, a logo screen, low-level format tools, BIOS Boot Specification entries.
- 386 and later CPUs. The image must contain only 286 instructions, and a test checks that.

Reports of hardware or software that works or fails are welcome. Use the [hardware compatibility form](https://github.com/BarelyBooting/Atlas286/issues/new?template=hardware-compatibility.yml) or the OS compatibility form on GitHub Issues. A working report on an untested board moves it forward only when it comes with the banner text, the ROM hash and the board details.
