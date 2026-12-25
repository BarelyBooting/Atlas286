<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Atlas 286 0.9 user guide

**Status: preview text for release candidate 0.9 (v0.9.0-rc.6).** Adapted on 2026-12-12 from the 1.0 draft of 2026-11-02. The only qualified machine is the Packard Bell PB686. The two points the 2026-12-12 text left open (the One ROM command line and the 86Box folder name) were settled on 2026-12-19: see "With One ROM" and "In 86Box" below.

## What Atlas 286 is

Atlas 286 is an open-source PC/AT-compatible BIOS, written from scratch. The 0.9 preview is qualified for one machine and can be tried on a second in an emulator:

- Packard Bell PB686, the board it is tested on.
- 86Box's `ami286` machine (a NEAT board) and its `pb286` machine, for trying it without hardware.

Release candidate 2 adds experimental files for the IBM 5170, tested in an emulator only ([Trying Atlas on an IBM 5170](IBM-5170.md)). Release candidate 3 adds images for 86Box's C&T SCAT and VLSI SCAMP machines. Other boards are not supported in 0.9.

On the PB686 and on those two 86Box machines, Atlas 0.9 needs 640 KiB of conventional memory. With less it stops during POST before Setup; see "First start" below.

## The download

To pick files by machine, use [Choose your ROMs](../README.md#choose-your-roms) in the README. The release is one flat list of files, with no folders. These are the files of v0.9.0-rc.6:

| File | What it's for |
|---|---|
| `RELEASE-0.9r6-ee1b8b3-ATLAS286-PB686-U41-LOW-EVEN.BIN` | the chip for PB686 socket U41 (low, even bytes); in 86Box, the `pb286` machine's `LB_V332P.BIN` |
| `RELEASE-0.9r6-ee1b8b3-ATLAS286-PB686-U40-HIGH-ODD.BIN` | the chip for PB686 socket U40 (high, odd bytes); in 86Box, the `pb286` machine's `HB_V332P.BIN` |
| `RELEASE-0.9r6-ee1b8b3-ATLAS286-PB686-COMBINED.BIN` | the two PB686 files interleaved into one 64 KB image, for checking the pair. Not for a chip, and not for a board with one ROM socket. |
| `RELEASE-0.9r6-ee1b8b3-ATLAS286-IBM5170-U27-LOW-EVEN.BIN`, `RELEASE-0.9r6-ee1b8b3-ATLAS286-IBM5170-U47-HIGH-ODD.BIN` | the experimental pair for an IBM 5170, with a COMBINED file for checking it. Read [Trying Atlas on an IBM 5170](IBM-5170.md) first. |
| `RELEASE-0.9r6-ee1b8b3-ATLAS286-SCAT-86BOX.BIN`, `RELEASE-0.9r6-ee1b8b3-ATLAS286-SCAMP-86BOX.BIN` | C&T SCAT and VLSI SCAMP images for 86Box only, each with a `.manifest.json`. Not for a chip. See [In 86Box](#in-86box). |
| `RELEASE-0.9r6-ee1b8b3-ATLAS286-PB686-COMBINED.manifest.json`, `RELEASE-0.9r6-ee1b8b3-ATLAS286-IBM5170-COMBINED.manifest.json` | what the build says about each image: version, commit, mode and hashes |
| files with `UNTESTED` in the name | ROMs for 11 more chipsets, each looking for its first real board: [which file, and what to do first](../README.md#looking-for-their-first-real-board) |
| `atlas286-src-ee1b8b3.tar` | the source |
| `SHA256SUMS` | a hash for every other file |

Corrected 2026-12-19: this table used to show the names with `pb686/` and `86box-neat/` in front. Those are folders of a local build, not of the release.

Check the files before you use them. For the PB686 pair, both files have to be present and both have to match their lines in `SHA256SUMS`: [Checking files against SHA256SUMS](INSTALL-AND-RECOVERY.md#checking-files-against-sha256sums) has the commands for `sha256sum` and for Windows PowerShell. If a file doesn't match, download it again.

`python tools/verify-build.py <folder>` is for people working from the source. It needs the image's manifest and every file the manifest lists, and says `VERIFIED` or why not. With just the two chip files, use `SHA256SUMS`.

## Putting Atlas on a PB686

The PB686 BIOS is two 32 KB chips of the 27256 type, in 28-pin sockets: U41 holds the low (even) bytes and U40 the high (odd) bytes. Read each original chip twice, compare the reads, then keep the originals safe, labelled and untouched. They are how you go back. Atlas goes into spare chips or One ROMs. The full routine is in [Install and recovery](INSTALL-AND-RECOVERY.md).

### With EPROMs or EEPROMs

1. Use spare 27C256 EPROMs or W27E257-class EEPROMs, and a programmer that supports them. Burned chips have not been qualified for 0.9; the test board ran on One ROMs.
2. Burn the `...-U41-LOW-EVEN.BIN` file into one chip and the `...-U40-HIGH-ODD.BIN` file into the other. Label them.
3. Read each chip back and compare it with its file. Use the programmer's verify, or read it to a file and compare the hash with `SHA256SUMS`.
4. With the machine off and unplugged, fit the even chip in U41 and the odd chip in U40. Check pin 1 and that no pin is folded under.

Swapping the two chips, or burning the combined file into one of them, gives a machine that doesn't start. The fix is to swap them back or burn the right files.

### With One ROM

A One ROM sits in a 28-pin ROM socket in place of a chip and is programmed over USB. The Atlas bench uses two of them: one in U41 with the even file, one in U40 with the odd file.

1. Program each One ROM with its file, using the One ROM project's own tools and instructions: [onerom.org](https://onerom.org/) and [its repository](https://github.com/piersfinlayson/one-rom). This guide does not name a One ROM version or command line, because none is pinned in this repository. Use the instructions that match your One ROM hardware revision.
2. Read each one back and check that it matches the file exactly before fitting it.
3. Fit them with the machine off, the even one in U41 and the odd one in U40.

### In 86Box

These names were checked against the 86Box 6.0 source ([`src/machine/m_at_286.c`](https://github.com/86Box/86Box/blob/v6.0/src/machine/m_at_286.c)). Other 86Box versions may differ. The `roms` folder is your 86Box ROM set; the [86Box manual](https://86box.readthedocs.io/en/latest/usage/roms.html) says where it lives.

| 86Box machine | Atlas file | Copy it to |
|---|---|---|
| `ami286` | `RELEASE-<version>-<commit>-AMIC206.BIN` | `roms/machines/ami286/AMIC206.BIN` |
| `pb286` | `...-ATLAS286-PB686-U41-LOW-EVEN.BIN` | `roms/machines/pb286/LB_V332P.BIN` |
| `pb286` | `...-ATLAS286-PB686-U40-HIGH-ODD.BIN` | `roms/machines/pb286/HB_V332P.BIN` |
| `senorscat286` (C&T SCAT) | `...-ATLAS286-SCAT-86BOX.BIN` | `roms/machines/senor286/AMI-DSC2-1115-061390-K8.rom` |
| `pc7286` (VLSI SCAMP) | `...-ATLAS286-SCAMP-86BOX.BIN`, joined to itself (see below) | `roms/machines/pc7286/PC7286 BIOS (AM27C010@DIP32).BIN` |

86Box loads the `pb286` pair as two interleaved halves, so that machine takes the two PB686 files and not the `COMBINED` file. The `ami286` machine loads one 64 KB file. Those names already hold other files in a normal ROM set, so move the existing files somewhere safe first and put them back when you are done. Give the machine at least 640 KiB of memory.

The SCAT and SCAMP files are for 86Box only. **Don't program them into a chip.** Neither has run on a board with its own chipset yet, and a wrong memory setup leaves a board dead until its own ROM goes back in.

The `pc7286` machine loads one 128 KB file, so join the 64 KB SCAMP file to itself. In a Windows Command Prompt, in the folder with the download:

    copy /b RELEASE-<version>-<commit>-ATLAS286-SCAMP-86BOX.BIN + RELEASE-<version>-<commit>-ATLAS286-SCAMP-86BOX.BIN "PC7286 BIOS (AM27C010@DIP32).BIN"

On Linux, `cat` the file twice into that name. The result must be 131072 bytes. Boot this machine from a floppy: its built-in hard disk controller starts switched off, and Atlas doesn't turn it on yet.

The `AMIC206.BIN` image is in v0.9.0-rc.1 only. AMIC206.BIN was in v0.9.0-rc.2 for a few hours on 2026-12-23 by mistake and was removed: it is held back pending a review. It is an 86Box test image only. It is not for a physical AMI or NEAT board.

## First start

When the machine starts, POST runs a few quick checks and counts memory, then shows:

    Press DEL to enter Setup, F10 for the boot menu

You have about 1.5 seconds. Press Del for Setup, or F10 (or F12 on a 101-key keyboard) for the boot menu.

If the machine instead stops with `Base memory is not 640 KB: system halted. Check the RAM.` (POST code F7h, one long and four short beeps), the memory check found less than 640 KiB of conventional memory. That is what the 0.9 source does with a 256 or 512 KiB configuration, and the halt comes before the Setup prompt. Extended memory does not help; only RAM that brings base memory up to 640 KiB does.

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
- Base and extended memory. Read-only and measured. 639 KB base memory is right on a 640 KB machine, because Atlas keeps the top 1 KB for itself. The POST memory line shows the same 639. That reserved kilobyte is also why 640 KiB has to be fitted: see [Known limitations](KNOWN-LIMITATIONS.md#memory-640-kib-of-conventional-memory-is-required).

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

- 640 KiB of conventional memory is required. The memory check in this release stops a 256 or 512 KiB configuration at POST code F7h, before Setup.
- A fixed disk must be an IDE drive or CompactFlash card with LBA. Setup itself needs no hard disk.
- First boot after power-on on the test PB686 can stop with `I/O channel check (IOCHK) - system halted`. The next cold start is normally fine. It looks like that machine's own hardware, and the cause is not tracked down ([issue #6](https://github.com/BarelyBooting/Atlas286/issues/6)). The same board has a separate RAM parity fault ([issue #7](https://github.com/BarelyBooting/Atlas286/issues/7)). Details are in [Known limitations](KNOWN-LIMITATIONS.md).
- Keys typed during POST are thrown away. Only Del, F10 and F12 are read. Type commands once the DOS prompt is up. Planned for 1.x.
- No booting from B:. Planned for 1.x, with an A:/B: swap.
- Disks partitioned under another BIOS may need repartitioning, because Atlas doesn't read a partition table to copy the old geometry. A disk partitioned under an earlier Atlas build may be affected too. Back it up first.
- Disk sizes: programs that use CHS calls see at most 8.4 GB of a disk. Programs that use the extended calls see up to 137 GB (LBA28). A FAT16 partition holds at most 2 GiB, which is a DOS limit.
- Programs that clear memory up to 640 KB without asking the BIOS how much there is (some 1986-87 Xenix releases, for example) can overwrite Atlas's working area, and BIOS services may then misbehave until a restart.
- CD-ROM booting and the secondary IDE channel are tested in 86Box only.
- An XT-IDE card with XUB in an IBM 5170 hasn't been tried.
- Not in 0.9: chipset settings, a password, a logo screen, low-level format tools, ST-506/MFM disks, and BIOS Boot Specification boot entries.
