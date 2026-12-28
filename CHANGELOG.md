<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Changelog

Newest first. Each release's files are on the [releases page](https://github.com/BarelyBooting/Atlas286/releases).

## 0.93

December 2026

- New in Setup: a Drives page with "Swap floppy drives". Turn it on and drive B: answers as A:, and A: as B:, so DOS can start from the drive you have as B:. It is off by default and needs both drives. Tested on a software model and in the 86Box emulator with DOS 6.22, not yet on a real machine.
- Eighteen smaller faults fixed, all found by reading the code and then reproduced on a CPU model. Nobody has reported any of them. All ROMs have these fixes; the CD-ROM and Zip ones are only in ROMs that support those drives.
  - Keyboard: the lights follow a program that changes Num Lock, Caps Lock or Scroll Lock itself. Holding Ctrl+Num Lock no longer ends its own pause. Ctrl+Insert and Alt+Insert no longer switch insert mode. Ctrl with a key that has no control code no longer types that key, and Ctrl+Shift with a letter now gives the control code instead of the capital letter. A key pressed while text arrives over COM1 is no longer lost.
  - Screen: BIOS text output keeps the right colours when a program prints from an interrupt, and monochrome text goes to the right memory whatever page a program asks for.
  - Video cards: a card whose ROM keeps some base memory for itself no longer stops the start-up with "Base memory is not 640 KB".
  - Disks: a turning floppy that cannot be read reports a read error, not a time-out. A CD-ROM or Zip drive answers the extended seek call. Errors on a CD-ROM's emulated floppy are reported where programs look for floppy errors.
  - Programs: the BIOS wait call no longer sleeps up to one timer tick too long. The call that enters protected mode keeps the caller's CX and DX.
- FE3600: the ROM now handles the later production versions of the chipset's memory controller too. Before, it left them as they were. On those it switches off expanded memory and the chip's own A20 gate at a normal start. Checked on a CPU model made from the data sheet; no board has run it.
- HT12: the ROM opens the A20 line before it restarts the CPU, at start-up and after Setup saves. The chipset's data sheet suggests that the restart could miss the ROM otherwise. This is inferred from the data sheet and checked on a CPU model only; no board has run it.

## 0.92

December 2026

- The ROM now reads and writes its settings memory (CMOS) with interrupts off. Before, an interrupt at the wrong moment could make it use a wrong boot order, or show a wrong memory size in the memory test. The ROM monitor's `cmos set` could change the wrong setting. Nobody has reported any of these. All ROMs have this fix.
- Safer on early 286 chips. Intel found that on some of them the POPF instruction can let an interrupt in while interrupts are off. Atlas now restores the flags another way (one spot in the disk code keeps POPF, where an extra interrupt does no harm). Checked on a CPU model only; nobody has reported a crash from this. All ROMs have this change.
- VLSI 200 series: a restart switches off shadow RAM that a program left on. Before, it stayed on and could hide the video card's ROM. Checked on a CPU model only.
- A ROM for the C&T NEAT chipset is in the release files (`ATLAS286-NEAT-UNTESTED.BIN`). It was written from the chipset's data books and runs in 86Box. No real NEAT board has run it yet.

## 0.91

December 2026

- Simpler version names, file names and boot screen. File names now stay the same from one release to the next.
- Clearer messages.
- New C&T NEAT chipset code, tested in 86Box. It is not in the release files.

## 0.9.0-rc.7

26 December 2026

- A new ROM pair, untested on its chipset, for the Western Digital / Faraday FE3400 and FE3400B (`FE3400-UNTESTED`), written from the data sheets.
- The other ROMs behave as they did in rc.6.

## 0.9.0-rc.6

25 December 2026

- A new ROM pair, untested on its chipset, for the ZyMOS POACH and Intel 82230 and 82231 (`POACH-UNTESTED`), written from Intel's data sheet.
- SCAT: a warm start closes the A20 line even if a program opened it with port 92h. Before, the self-test reported an error there.
- HT22: same ROM code. [Compatibility](docs/COMPATIBILITY.md) explains why 384 KB stay unused on boards above 1 MB.

## 0.9.0-rc.5

25 December 2026

- ROMs for 11 more 286 chipsets, each written from its maker's manual or data sheet: CS8220, GC101/GC102, GC103, HT12, HT22, Suntac, UM82C230, VLSI 100 and 200 series, VLSI TOPCAT and WD FE3600.
- `UNTESTED` in a file name means that no board with that chipset has run it.

## 0.9.0-rc.4

24 December 2026

- SCAT: the ROM checks that its chipset is there before it writes to it. The rc.3 SCAT ROM hung in the memory test on a real PB686, which has a different chipset; the fixed ROM booted DOS there.
- SCAT: leftover EMS and shadow RAM mapping is switched off at a warm restart.

## 0.9.0-rc.3

24 December 2026

- First ROMs for C&T SCAT and VLSI SCAMP, for the 86Box emulator only.

## 0.9.0-rc.2

23 December 2026

- First ROM pair for the IBM 5170, with Setup built in. Experimental.
- The 86Box `ami286` image (`AMIC206.BIN`) went into this release by mistake and was removed a few hours later, because it was held back at the time. `SHA256SUMS` in this release still lists the two removed files. v0.9.0-rc.1 still has the image.

## 0.9.0-rc.1

15 December 2026

- First public release: ROMs for the Packard Bell PB686 and an image for 86Box's `ami286` machine.
- Built from the development baseline plus 13 fixes: the real-time clock and century, fixed disk and CD-ROM, floppy, keyboard, video register handling, and INT 13h and INT 15h edge cases.
