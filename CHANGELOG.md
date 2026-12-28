<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Changelog

Newest first. Each release's files are on the [releases page](https://github.com/BarelyBooting/Atlas286/releases).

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
