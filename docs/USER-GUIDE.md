<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Atlas 286 user guide

The only qualified machine is the Packard Bell PB686.

## What Atlas 286 is

Atlas 286 is an open-source PC/AT-compatible BIOS, written from scratch. It is qualified on one machine and can be tried in an emulator:

- Packard Bell PB686, the board it is tested on.
- 86Box's `ami286` machine (a NEAT board) and its `pb286` machine, for trying it without hardware.

There are also experimental files for the IBM 5170, which no real 5170 has run ([Trying Atlas on an IBM 5170](IBM-5170.md)), images for 86Box's C&T SCAT and VLSI SCAMP machines, and untested ROMs for more chipsets ([Compatibility](COMPATIBILITY.md)). Other boards are not supported yet.

On the PB686 and on 86Box's `ami286` and `pb286` machines, Atlas needs 640 KiB of conventional memory. With less it stops during POST before Setup; see "First start" below.

## The download

To pick files by machine, use [Choose your ROMs](../README.md#choose-your-roms) in the README. The [latest release](https://github.com/BarelyBooting/Atlas286/releases/latest) is one flat list of files, with no folders. The names stay the same from one release to the next:

| File | What it's for |
|---|---|
| `ATLAS286-PB686-U41-LOW-EVEN.BIN` | the chip for PB686 socket U41 (low, even bytes); in 86Box, the `pb286` machine's `LB_V332P.BIN` |
| `ATLAS286-PB686-U40-HIGH-ODD.BIN` | the chip for PB686 socket U40 (high, odd bytes); in 86Box, the `pb286` machine's `HB_V332P.BIN` |
| `ATLAS286-PB686-COMBINED.BIN` | the two PB686 files interleaved into one 64 KB image, for checking the pair. Not for a chip, and not for a board with one ROM socket. |
| `ATLAS286-IBM5170-U27-LOW-EVEN.BIN`, `ATLAS286-IBM5170-U47-HIGH-ODD.BIN` | the experimental pair for an IBM 5170, with a COMBINED file for checking it. Read [Trying Atlas on an IBM 5170](IBM-5170.md) first. |
| `ATLAS286-SCAT-86BOX.BIN`, `ATLAS286-SCAMP-86BOX.BIN` | C&T SCAT and VLSI SCAMP images for 86Box only, each with a `.manifest.json`. Not for a chip. See [In 86Box](#in-86box). |
| `ATLAS286-PB686-COMBINED.manifest.json`, `ATLAS286-IBM5170-COMBINED.manifest.json` | what the build says about each image: version, commit, mode and hashes |
| files with `UNTESTED` in the name | ROMs for more chipsets, each looking for its first real board: [which file, and what to do first](../README.md#looking-for-their-first-real-board) |
| `ATLAS286-SOURCE.tar` | the source |
| `SHA256SUMS` | a hash for every other file |

Check the files before you use them. For the PB686 pair, both files have to be present and both have to match their lines in `SHA256SUMS`: [Checking files against SHA256SUMS](INSTALL-AND-RECOVERY.md#checking-files-against-sha256sums) has the commands for `sha256sum` and for Windows PowerShell. If a file doesn't match, download it again.

`python tools/verify-build.py <folder>` is for people working from the source. It needs the image's manifest and every file the manifest lists, and says `VERIFIED` or why not. With just the two chip files, use `SHA256SUMS`.

## Putting Atlas on a PB686

The PB686 BIOS is two 32 KB chips of the 27256 type, in 28-pin sockets: U41 holds the low (even) bytes and U40 the high (odd) bytes. Read each original chip twice, compare the reads, then keep the originals safe, labelled and untouched. They are how you go back. Atlas goes into spare chips or One ROMs. The full routine is in [Install and recovery](INSTALL-AND-RECOVERY.md).

### With EPROMs or EEPROMs

1. Use spare 27C256 EPROMs or W27E257-class EEPROMs, and a programmer that supports them. Burned chips have not been qualified yet; the test board ran on One ROMs.
2. Burn `ATLAS286-PB686-U41-LOW-EVEN.BIN` into one chip and `ATLAS286-PB686-U40-HIGH-ODD.BIN` into the other. Label them.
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
| `ami286` | `ATLAS286-NEAT-UNTESTED.BIN` | `roms/machines/ami286/AMIC206.BIN` |
| `pb286` | `ATLAS286-PB686-U41-LOW-EVEN.BIN` | `roms/machines/pb286/LB_V332P.BIN` |
| `pb286` | `ATLAS286-PB686-U40-HIGH-ODD.BIN` | `roms/machines/pb286/HB_V332P.BIN` |
| `senorscat286` (C&T SCAT) | `ATLAS286-SCAT-86BOX.BIN` | `roms/machines/senor286/AMI-DSC2-1115-061390-K8.rom` |
| `pc7286` (VLSI SCAMP) | `ATLAS286-SCAMP-86BOX.BIN`, joined to itself (see below) | `roms/machines/pc7286/PC7286 BIOS (AM27C010@DIP32).BIN` |

86Box loads the `pb286` pair as two interleaved halves, so that machine takes the two PB686 files and not the `COMBINED` file. The `ami286` machine loads one 64 KB file. Those names already hold other files in a normal ROM set, so move the existing files somewhere safe first and put them back when you are done. Give the machine at least 640 KiB of memory.

The SCAT and SCAMP files are for 86Box only. **Don't program them into a chip.** Neither has run on a board with its own chipset yet, and a wrong memory setup leaves a board dead until its own ROM goes back in.

The `pc7286` machine loads one 128 KB file, so join the 64 KB SCAMP file to itself. In a Windows Command Prompt, in the folder with the download:

    copy /b ATLAS286-SCAMP-86BOX.BIN + ATLAS286-SCAMP-86BOX.BIN "PC7286 BIOS (AM27C010@DIP32).BIN"

On Linux, `cat` the file twice into that name. The result must be 131072 bytes. Boot this machine from a floppy: its built-in hard disk controller starts switched off, and Atlas doesn't turn it on yet.

The NEAT file runs in 86Box. No real NEAT board has run it yet, so its name says `UNTESTED`. It is one 64 KB file. A real board with two ROM chips needs it split, so [ask first](https://github.com/BarelyBooting/Atlas286/issues/new?template=identify-my-286.yml).

## First start

When the machine starts, Atlas draws a report and fills it in as it goes, in four groups: processor, coprocessor and chipset; memory; drives; ports, boot order and whether the saved settings are good. Everything in it was found or measured during this start, except the floppy types and the boot order, which come from Setup, and the chipset on boards like the PB686, where a program cannot read it: there the report names the chipset the ROM was made for. The title line names the Atlas version and what the ROM was made for. "Untested" there means nobody has run that ROM on a real board yet.

- "OK" beside a floppy drive means the drive moved its head and found track 0. It says nothing about the disk in it or the head's alignment.
- A second hard disk, a CD-ROM and a Zip drive are listed only when there is one.
- Warnings come under the report, in yellow (bright on a monochrome screen).
- If the machine has to stop, that line is white on red (black on white without colour). The line under it says what to try.

Then you see:

    Press DEL to enter Setup, F10 for the boot menu

You have about 1.5 seconds. Press Del for Setup, or F10 (or F12 on a 101-key keyboard) for the boot menu. To read the report in peace, hold a Shift key: the screen waits until you let go, for a minute at most. The report stays on the screen when the boot begins and scrolls away as DOS prints.

COM1 gets the plain start-up text, line by line, with a few more details than the screen shows.

If the machine instead stops with `Base memory is not 640 KB: system halted. Check the RAM.` (POST code F7h, one long and four short beeps), the memory check found less than 640 KiB of conventional memory. That is what the source does with a 256 or 512 KiB configuration, and the halt comes before the Setup prompt. Extended memory does not help; only RAM that brings base memory up to 640 KiB does.

On the very first start, or after the CMOS battery has been flat, Atlas loads its defaults and says so. Go into Setup, check the date, time, drives and boot order, and save with F10.

On a cold start you can press Esc during the memory test to skip the rest of it. A skipped test doesn't count as a clean one, so RAM parity checking stays off for that boot.

## Setup

Setup has four pages: Standard, Advanced, Drives and Exit. Bright values can be changed; grey ones are only shown. The two lines under the page explain the selected row, and the last line of the screen lists the keys that work right now.

Keys:

- Left/Right pick a page; Down or Enter go into it; Tab goes to the next page.
- Inside a page: Up/Down pick a row, and Left/Right or Enter change it. Up from the top row goes back to the page tabs.
- The date and the time are one row each with three parts. Up and Down go through the parts too.
- F10 saves and reboots, after asking. Esc leaves Setup, and asks first if anything changed.
- Nothing is saved until F10.

Standard page:

- Date and time. If you change them, F10 sets the clock to what is shown. The time on screen doesn't tick.
- Floppy drives A: and B:. Choose the drive types. Default: A: 1.44 MB, B: None. A wrong type makes disks fail.
- Fixed disks. Read-only. Atlas finds IDE and CF disks itself and shows the model, size and geometry. There is no way to type a geometry.
- Base and extended memory. Read-only and measured. 639 KB base memory is right on a 640 KB machine, because Atlas keeps the top 1 KB for itself. The POST memory line shows the same 639. That reserved kilobyte is also why 640 KiB has to be fitted: see [Known limitations](KNOWN-LIMITATIONS.md#memory-640-kib-of-conventional-memory-is-required).

Advanced page:

- Boot order: C: then A:, A: then C:, or C: only.
- Memory test: Quick tests a sample at a cold start; Thorough tests every cell.
- NUM LOCK at boot: On or Off.
- Beep after POST: one short beep when the boot starts.
- Serial POST mirror: copies the start-up text to COM1 at the speed you pick (8N1).
- ROM monitor on COM1: a debugging aid that listens briefly on COM1 before booting. It can change memory and CMOS. A release image has it Off by default.
- Console redirection to COM1: keys from COM1 reach DOS and BIOS text goes to COM1. Not with an EGA or VGA card, and Setup itself can't be used over COM1.
- RAM parity check: On halts the machine on a parity error and says so. Default: Off.
- CPU speed (PB686 only): Fast (12 MHz) or Slow (8 MHz). Ctrl+Alt+keypad minus switches it until the next start.
- Video: read-only, Colour or Monochrome 80x25.

Drives page:

- Floppy step test at cold boot: steps each drive out and back to track 0. A drive that passes shows OK in the start-up report.
- Swap floppy drives: On or Off. Default: Off. See below.
- Drive A: and drive B: after the reboot. Read-only. They show which type of drive will answer to each letter.
- Primary IDE channel: Auto, or None to leave the channel to a card with its own ROM (an XT-IDE or SCSI card, for example).
- Boot from CD-ROM and Boot from Zip: First, Last or Off.

Exit page: save and reboot, leave without saving, or load the defaults. Loading the defaults puts them on screen only; they are saved when you press F10. The date and time are kept.

### Swapping A: and B:

DOS starts from floppy drive A: only. If your boot disk fits the drive you have as B:, set Swap floppy drives to On and save with F10. After the reboot that drive is A: and the other one is B:, for booting, for DOS and for FORMAT. No cable has to move. It stays that way after Ctrl+Alt+Del and after power off, until you turn it off.

- Leave the drive types on the Standard page as the drives are cabled. The swap takes each drive's type along with it. The Drives page shows the result.
- Both drives must be set on the Standard page. With only one drive, the swap does nothing.
- The floppy step test at start-up names the drives by their new letters.
- A program that runs the floppy controller itself, without the BIOS, still sees the drives as they are cabled. Some disk copiers, Linux and other systems with their own floppy driver work that way. Turn the swap off before you use one, so you don't write to the wrong disk.
- Loading the defaults turns the swap off. So does a flat CMOS battery that loses the settings.

This option has run on a software model and in the 86Box emulator, where DOS 6.22 started from the second drive. It has not run on a real machine yet, and FORMAT has not been tried in DOS.

## The F10 boot menu

Press F10 (or F12) while `Press DEL...` is showing. The menu opens over the report and lists what POST found, numbered from 1: `Floppy A:`, `Hard disk C:`, `CD-ROM`, `Zip`.

- Press a number to boot that device once, or pick it with Up and Down and press Enter. The choice isn't saved.
- Esc uses the normal boot order. So does waiting: the menu counts down 10 seconds, and starts again when you press Up or Down.
- If the chosen device doesn't boot, Atlas carries on with the normal boot order.
- B: isn't offered. A DOS disk in B: can't boot from B:, so put a boot floppy in A:, or swap the drives in Setup.

Inside Setup, F10 means save and reboot. During POST it opens this menu.

## Known issues and limits

- 640 KiB of conventional memory is required. The memory check stops a 256 or 512 KiB configuration at POST code F7h, before Setup.
- A fixed disk must be an IDE drive or CompactFlash card with LBA. Setup itself needs no hard disk.
- First boot after power-on on the test PB686 can stop with `I/O channel check (IOCHK) - system halted`. The next cold start is normally fine. It looks like that machine's own hardware, and the cause is not tracked down ([issue #6](https://github.com/BarelyBooting/Atlas286/issues/6)). The same board has a separate RAM parity fault ([issue #7](https://github.com/BarelyBooting/Atlas286/issues/7)). Details are in [Known limitations](KNOWN-LIMITATIONS.md).
- Keys typed during POST are thrown away. Only Del, F10 and F12 are read. Type commands once the DOS prompt is up. Planned for 1.x.
- No booting from B: as B:. Swap floppy drives in Setup makes that drive A:.
- Disks partitioned under another BIOS may need repartitioning, because Atlas doesn't read a partition table to copy the old geometry. A disk partitioned under an earlier Atlas build may be affected too. Back it up first.
- Disk sizes: programs that use CHS calls see at most 8.4 GB of a disk. Programs that use the extended calls see up to 137 GB (LBA28). A FAT16 partition holds at most 2 GiB, which is a DOS limit.
- Programs that clear memory up to 640 KB without asking the BIOS how much there is (some 1986-87 Xenix releases, for example) can overwrite Atlas's working area, and BIOS services may then misbehave until a restart.
- CD-ROM booting and the secondary IDE channel are tested in 86Box only.
- An XT-IDE card with XUB in an IBM 5170 hasn't been tried.
- Not included: chipset settings, a password, a logo screen, low-level format tools, ST-506/MFM disks, and BIOS Boot Specification boot entries.
