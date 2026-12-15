<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Atlas 286 0.9 user guide

**Status: preview text for release candidate 0.9 (v0.9.0-rc.1).** Adapted on 2026-12-12 from the 1.0 draft of 2026-11-02. Points marked **[confirm]** are still open. The only qualified machine is the Packard Bell PB686.

## What Atlas 286 is

Atlas 286 is an open-source PC/AT-compatible BIOS, written from scratch. The 0.9 preview is qualified for one machine and can be tried on a second in an emulator:

- Packard Bell PB686, the board it is tested on.
- 86Box's `ami286` machine (a NEAT board), for trying it without hardware.

Other boards, including the IBM 5170, are not supported in 0.9.

## The download

Each release has these files:

| File | What it's for |
|---|---|
| `pb686/RELEASE-<version>-<commit>-ATLAS286-PB686-U41-LOW-EVEN.BIN` | the chip for socket U41 (low, even bytes) |
| `pb686/RELEASE-<version>-<commit>-ATLAS286-PB686-U40-HIGH-ODD.BIN` | the chip for socket U40 (high, odd bytes) |
| `pb686/RELEASE-<version>-<commit>-ATLAS286-PB686-COMBINED.BIN` | the whole 64 KB image, before the split |
| `86box-neat/RELEASE-<version>-<commit>-AMIC206.BIN` | the 86Box image: 86Box's `ami286` machine loads one 64 KB file |
| `*.manifest.json` | what the build says about each image: version, commit, mode and hashes |
| `atlas286-src-<commit>.tar` | the source |
| `SHA256SUMS` | a hash for every other file |

Check the files before you use them:

    sha256sum -c SHA256SUMS

Every line should say `OK`. If one doesn't, download that file again. With the source unpacked, `python tools/verify-build.py <folder>` re-checks an image against its manifest and says `VERIFIED` or why not.

## Putting Atlas on a PB686

The PB686 BIOS is two 32 KB chips of the 27256 type, in 28-pin sockets: U41 holds the low (even) bytes and U40 the high (odd) bytes. Keep your original chips safe and labelled. They are how you go back.

### With EPROMs or EEPROMs

1. Use 27C256 EPROMs or W27E257-class EEPROMs, and a programmer that supports them.
2. Burn the `...-U41-LOW-EVEN.BIN` file into one chip and the `...-U40-HIGH-ODD.BIN` file into the other. Label them.
3. Read each chip back and compare it with its file. Use the programmer's verify, or read it to a file and compare the hash with `SHA256SUMS`.
4. With the machine off and unplugged, fit the even chip in U41 and the odd chip in U40. Check pin 1 and that no pin is folded under.

Swapping the two chips, or burning the combined file into one of them, gives a machine that doesn't start. The fix is to swap them back or burn the right files.

### With One ROM

A One ROM sits in a 28-pin ROM socket in place of a chip and is programmed over USB. The Atlas bench uses two of them: one in U41 with the even file, one in U40 with the odd file.

1. Program each One ROM with its file, using the One ROM tools. **[confirm]** the One ROM version and command line to name here.
2. Read each one back and check that it matches the file exactly before fitting it.
3. Fit them with the machine off, the even one in U41 and the odd one in U40.

### In 86Box

Put the `...-AMIC206.BIN` file where 86Box keeps the `ami286` machine's ROM, under that name, and choose that machine. **[confirm]** the folder name for current 86Box versions.

## First start

When the machine starts, POST runs a few quick checks and counts memory, then shows:

    Press DEL to enter Setup, F10 for the boot menu

You have about 1.5 seconds. Press Del for Setup, or F10 (or F12 on a 101-key keyboard) for the boot menu.

On the very first start, or after the CMOS battery has been flat, Atlas loads its defaults and says so. Go into Setup, check the date, time, drives and boot order, and save with F10.

On a cold start you can press Esc during the memory test to skip the rest of it. A skipped test doesn't count as a clean one, so RAM parity checking stays off for that boot.

## Setup

Setup has three pages: Standard, Advanced and Exit. The two lines at the bottom of the screen explain whichever row is selected.

Keys:

- Left/Right pick a page; Down or Enter go into it; Tab goes to the next page.
- Inside a page: Up/Down pick a row, and Left/Right or Enter change it. Up from the top row goes back to the page tabs.
- F10 saves and reboots, after asking. Esc leaves Setup, and asks first if anything changed.
- Nothing is saved until F10.

Standard page:

- Date and time. If you change them, F10 sets the clock to what is shown. The time on screen doesn't tick.
- Floppy drives A: and B:. Choose the drive types. Default: A: 1.44 MB, B: None. A wrong type makes disks fail.
- Fixed disks. Read-only. Atlas finds IDE and CF disks itself and shows the model, size and geometry. There is no way to type a geometry in 0.9.
- Base and extended memory. Read-only and measured. 639 KB base memory is right on a 640 KB machine, because Atlas keeps the top 1 KB for itself.

Advanced page:

- Boot order: C: then A:, A: then C:, or C: only.
- Memory test: Quick tests a sample at a cold start; Thorough tests every cell.
- NUM LOCK at boot: On or Off.
- CPU speed (PB686): Fast (12 MHz) or Slow (8 MHz). Ctrl+Alt+keypad minus switches it until the next start.
- Serial POST mirror: copies the start-up text to COM1 at the speed you pick (8N1).
- ROM monitor on COM1: a debugging aid that listens briefly on COM1 before booting. It can change memory and CMOS. A release image has it Off by default.
- Console redirection to COM1: keys from COM1 reach DOS and BIOS text goes to COM1. Not with an EGA or VGA card, and Setup itself can't be used over COM1.
- Boot from CD-ROM and Boot from Zip: First, Last or Off.
- Floppy step test at cold boot: steps each drive out and back to track 0 and shows the result.
- RAM parity check: On halts the machine on a parity error and says so. Default: Off.
- Video: read-only, Colour or Monochrome 80x25.
- Beep after POST: one short beep when the boot starts.
- Primary IDE channel: Auto, or None to leave the channel to a card with its own ROM (an XT-IDE or SCSI card, for example).

Exit page: save and reboot, leave without saving, or load the defaults. Loading the defaults puts them on screen only; they are saved when you press F10. The date and time are kept.

## The F10 boot menu

Press F10 (or F12) while `Press DEL...` is showing. The menu lists what POST found, numbered from 1: `Floppy A:`, `Hard disk C:`, `CD-ROM`, `Zip`.

- Press a number to boot that device once. The choice isn't saved.
- Esc, or about 10 seconds without a choice, uses the normal boot order.
- If the chosen device doesn't boot, Atlas carries on with the normal boot order.
- B: isn't offered. A DOS disk in B: can't boot from B:, so put a boot floppy in A:.

Inside Setup, F10 means save and reboot. During POST it opens this menu.

## Known issues and limits in 0.9

- First boot after power-on on the test PB686 can stop with `I/O channel check (IOCHK) - system halted`. The next cold start is normally fine. It is suspected to be a fault on that board, which has never been recapped, and isn't attributed to Atlas. It will be retested after the power supply is recapped.
- Keys typed during POST are thrown away. Only Del, F10 and F12 are read. Type commands once the DOS prompt is up. Planned for 1.x.
- No booting from B:. Planned for 1.x, with an A:/B: swap.
- Disks partitioned under another BIOS may need repartitioning, because Atlas doesn't read a partition table to copy the old geometry. A disk partitioned under an earlier Atlas build may be affected too. Back it up first.
- Disk sizes: programs that use CHS calls see at most 8.4 GB of a disk. Programs that use the extended calls see up to 137 GB (LBA28). A FAT16 partition holds at most 2 GiB, which is a DOS limit.
- Programs that clear memory up to 640 KB without asking the BIOS how much there is (some 1986-87 Xenix releases, for example) can overwrite Atlas's working area, and BIOS services may then misbehave until a restart.
- CD-ROM booting and the secondary IDE channel are tested in 86Box only.
- An XT-IDE card with XUB in an IBM 5170 hasn't been tried.
- Not in 0.9: chipset settings, a password, a logo screen, low-level format tools, ST-506/MFM disks, and BIOS Boot Specification boot entries.
