<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Atlas 286 user guide

The only qualified machine is the Packard Bell PB686.

## What Atlas 286 is

Atlas 286 is an open-source PC/AT-compatible BIOS, written from scratch. It is qualified on one machine and can be tried in an emulator:

- Packard Bell PB686, the board it is tested on.
- 86Box's `ami286` machine (a NEAT board) and its `pb286` machine, for trying it without hardware.

There are also experimental files for the IBM 5170, which no real 5170 has run ([Trying Atlas on an IBM 5170](IBM-5170.md)), images for 86Box's C&T SCAT and VLSI SCAMP machines, and untested ROMs for more chipsets ([Compatibility](COMPATIBILITY.md)). Other boards are not supported yet.

Atlas needs at least 256 KiB of conventional memory and uses up to 640 KiB. On the PB686 and NEAT that is new in v0.95, and less than 640 KiB there has been checked on a CPU model and in the 86Box emulator only.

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
| `MFMFMT.COM` | from v0.95: a DOS program for the [low-level format](#low-level-format-with-mfmfmt) of an old MFM disk |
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

**With an 80287 fitted, set the One ROM data pins to slow and 2 mA.** On the test PB686, faster or stronger data pins disturbed the math chip, and programs that use it could crash or have their memory overwritten. It showed most after a long power-off. With the One ROM command line, firmware v0.8.3, the options are `--data-slew slow --data-drive 2mA` when you build the firmware file. The fault is between these two parts on this board; burned chips have not been tried.

### In 86Box

These names were checked against the 86Box 6.0 source ([`src/machine/m_at_286.c`](https://github.com/86Box/86Box/blob/v6.0/src/machine/m_at_286.c)). Other 86Box versions may differ. The `roms` folder is your 86Box ROM set; the [86Box manual](https://86box.readthedocs.io/en/latest/usage/roms.html) says where it lives.

| 86Box machine | Atlas file | Copy it to |
|---|---|---|
| `ami286` | `ATLAS286-NEAT-UNTESTED.BIN` | `roms/machines/ami286/AMIC206.BIN` |
| `pb286` | `ATLAS286-PB686-U41-LOW-EVEN.BIN` | `roms/machines/pb286/LB_V332P.BIN` |
| `pb286` | `ATLAS286-PB686-U40-HIGH-ODD.BIN` | `roms/machines/pb286/HB_V332P.BIN` |
| `senorscat286` (C&T SCAT) | `ATLAS286-SCAT-86BOX.BIN` | `roms/machines/senor286/AMI-DSC2-1115-061390-K8.rom` |
| `pc7286` (VLSI SCAMP) | `ATLAS286-SCAMP-86BOX.BIN`, joined to itself (see below) | `roms/machines/pc7286/PC7286 BIOS (AM27C010@DIP32).BIN` |

86Box loads the `pb286` pair as two interleaved halves, so that machine takes the two PB686 files and not the `COMBINED` file. The `ami286` machine loads one 64 KB file. Those names already hold other files in a normal ROM set, so move the existing files somewhere safe first and put them back when you are done. Give the machine at least 640 KiB of memory: that is what the 86Box tests of these files used.

The SCAT and SCAMP files are for 86Box only. **Don't program them into a chip.** Neither has run on a board with its own chipset yet, and a wrong memory setup leaves a board dead until its own ROM goes back in.

The `pc7286` machine loads one 128 KB file, so join the 64 KB SCAMP file to itself. In a Windows Command Prompt, in the folder with the download:

    copy /b ATLAS286-SCAMP-86BOX.BIN + ATLAS286-SCAMP-86BOX.BIN "PC7286 BIOS (AM27C010@DIP32).BIN"

On Linux, `cat` the file twice into that name. The result must be 131072 bytes. Boot this machine from a floppy: its built-in hard disk controller starts switched off, and Atlas doesn't turn it on yet.

The NEAT file runs in 86Box. No real NEAT board has run it yet, so its name says `UNTESTED`. It is one 64 KB file. A real board with two ROM chips needs it split, so [ask first](https://github.com/BarelyBooting/Atlas286/issues/new?template=identify-my-286.yml).

## First start

When the machine starts, Atlas draws a report and fills it in as it goes, in four groups: processor, math coprocessor and chipset; memory; drives; ports, boot order and whether the saved settings are good. Everything in it was found or measured during this start, except the floppy types and the boot order, which come from Setup, and the chipset on boards like the PB686, where a program cannot read it: there the report names the chipset the ROM was made for. The title line names the Atlas version and what the ROM was made for. "Untested" there means nobody has run that ROM on a real board yet.

- "OK" beside a floppy drive means the drive moved its head and found track 0. It says nothing about the disk in it or the head's alignment.
- A second hard disk, a CD-ROM and a Zip drive are listed only when there is one.
- Warnings come under the report, in yellow (bright on a monochrome screen).
- If the machine has to stop, that line is white on red (black on white without colour). The line under it says what to try.

Then you see:

    [DEL] Enter Setup      [F10] Boot Menu

You have about 1.5 seconds. Press Del for Setup, or F10 (or F12 on a 101-key keyboard) for the boot menu. To read the report in peace, hold a Shift key: the screen waits until you let go, for a minute at most. The report stays on the screen when the boot begins and scrolls away as DOS prints.

COM1 gets the plain start-up text, line by line, with a few more details than the screen shows.

If the machine instead stops with `Memory fault at the top of base memory: system halted. Check the RAM.` (POST code F7h, one long and four short beeps), check the RAM and the video card. Two long and four short beeps with no picture (POST code F6h) mean less than 256 KiB of working conventional memory.

On the very first start, or after the CMOS battery has been flat, Atlas loads its defaults and says so. Go into Setup, check the date, time, drives and boot order, and save with F10.

On a cold start you can press Esc during the memory test to skip the rest of it. A skipped test doesn't count as a clean one, so RAM parity checking stays off for that boot.

### The memory numbers

On a PC with 640 KB and no memory above 1 MB the report reads `Base memory 639 KB` and `Quick memory test 635 KB OK`. Neither number means a fault.

- 1 KB, at the very top of the 640, is Atlas's own working area. DOS gets the other 639.
- 4 KB, at the very bottom, hold the interrupt table, the BIOS data and the stack. The memory test leaves them alone because they are in use while it runs.

So 635 KB are tested. **The first 4 KB and the top 1 KB are not memory-tested**, by Quick or by Thorough. At start-up Atlas only writes and reads back a few single words there. Memory above 1 MB is added to the tested figure.

Quick tests a sample: one word in eight, plus the address and data lines. It can miss a single bad cell. If you are looking for a bad chip, set Memory test to Thorough in Setup (the report then says `Thorough test`), and remember that a fault in those 5 KB won't show in either. No test runs on a warm restart (Ctrl-Alt-Del).

## Setup

Setup has four pages: Standard, Advanced, Drives and Exit. The NEAT, SCAT and SCAMP ROMs have a fifth, Chipset, before Exit. Bright values can be changed; grey ones are only shown. The two lines under the page explain the selected row, and the last line of the screen lists the keys that work right now. [Everything you can set](SETTINGS.md) has every choice and default in one place.

Keys:

- Left/Right pick a page; Down or Enter go into it; Tab goes to the next page.
- Inside a page: Up/Down pick a row, and Left/Right or Enter change it. Up from the top row goes back to the page tabs.
- The date and the time are one row each with three parts. Up and Down go through the parts too.
- F10 saves and reboots, after asking. Esc leaves Setup, and asks first if anything changed.
- Nothing is saved until F10.

Standard page:

- Date and time. If you change them, F10 sets the clock to what is shown. The time on screen doesn't tick.
- Floppy drives A: and B:. Choose the drive types. Default: A: 1.44 MB, B: None. A wrong type makes disks fail.
- Fixed disks. Read-only. Atlas finds IDE and CF disks itself and shows the model, size and geometry. Only an old MFM disk needs its type set, on the Drives page. "LBA28, as partitioned" means the disk keeps the heads and sectors it was set up with in another PC.
- Base and extended memory. Read-only and measured. 639 KB base memory is right on a 640 KB machine, and 511 KB on a 512 KB one, because Atlas keeps the top 1 KB for itself. The start-up screen shows the same number. More in [Known limitations](KNOWN-LIMITATIONS.md#memory-256-to-640-kib-of-conventional-memory).

Advanced page:

- Boot order: C: then A:, A: then C:, C: only, or B: then C:. For the last one, see [Starting from B:](#starting-from-b).
- Memory test: Quick tests a sample at a cold start; Thorough tests every cell, except in the first 4 KB and the top 1 KB ([the memory numbers](#the-memory-numbers)).
- NUM LOCK at boot: On or Off.
- Keyboard repeat: Normal or Fast. Default: Normal, the keyboard's own speed. Fast repeats a held key after a quarter of a second, 30 times a second. Used after the reboot. A DOS program such as MODE can change it later.
- Beep after POST: one short beep when the boot starts.
- Pause on the start-up report: Off or On. Default: Off. On waits for a key at every start, warm starts too. DEL, F10 and F12 do what they always do; any other key starts the PC. Keys pressed before the question don't count. If no keyboard answers, the PC starts without waiting.
- Serial POST mirror: copies the start-up text to COM1 at the speed you pick (8N1).
- RAM parity check: On halts the machine on a parity error and says so. Default: Off.
- CPU speed (PB686 only): 12 MHz (Fast) or 8 MHz (Slow). Ctrl+Alt+keypad minus switches it until the next start.
- Video: read-only, Colour or Monochrome 80x25.

Drives page:

- Floppy step test at cold boot: steps each drive out and back to track 0. A drive that passes shows OK in the start-up report.
- Swap floppy drives: On or Off. Default: Off. See below.
- Drive A: and drive B: after the reboot. Read-only. They show which type of drive will answer to each letter.
- Primary IDE channel: Auto, or None to leave the channel to a card with its own ROM (an XT-IDE or SCSI card, for example).
- Boot from CD-ROM and Boot from Zip: First, Last or Off. Only the PB686 and NEAT ROMs have these rows, because only they can start from such a drive.
- Geometry from partition table: On or Off. Default: On. See [Disks from another PC](#disks-from-another-pc).
- Fast disk transfers: Auto or Off. Default: Auto. Auto moves several sectors at a time on drives that offer it. Choose Off if an old drive or CF card gives disk errors or damaged files. One setting for all IDE disks and cards, used after the reboot.
- Drive write cache: Drive's default or Off. Default: Drive's default, and then Atlas sends the drive nothing. Off tells each IDE disk that has a write cache to stop using it, at start-up and after a disk reset. Writing gets slower. A drive that refuses works as before. Going back to the default may need a power-off, because a drive can keep its cache off until then. CD-ROM, Zip and MFM drives are left alone.
- Boot sector write warning: Off or On. Default: Off. On asks "Change boot sector of hard disk 0? Y/N" on the top line of the screen before a program writes or formats the first sector of a hard disk. Y goes on. N, Esc or 30 seconds without an answer refuse it: nothing is written, and the program gets a write-protect error. FDISK writes that sector, so it makes Atlas ask. Turn the warning off before you install a system, because an installer may show graphics. It has limits:
  - It only sees programs that use the BIOS. Windows, OS/2 and others with their own disk drivers are not seen.
  - It guards the first sector of the disk, where the partition table is. SYS and FORMAT write the first sector of a partition, which is a different one.
  - With graphics on the screen Atlas can't show the question, so it beeps twice and refuses. A program that puts a card into graphics without the BIOS, as some do on a Hercules card, gets a question nobody can see, and the refusal after 30 seconds.
  - Y and N are read as on a US keyboard, or as your keyboard driver translates them.
- MFM hard disks: Enter opens a box for the drive types of [old MFM disks](#old-mfm-hard-disks). The PB686 ROM doesn't have it.

On a PB686, a 0.96 test build has run Drive write cache at Off (the drive, an 80 GB Seagate, answered that its cache was off), the boot sector write warning (N and no answer refused the write, Y let it through) and the pause on the start-up report. Keyboard repeat at Fast has not been felt on real keys yet.

Chipset page (NEAT, SCAT and SCAMP ROMs only):

- System BIOS in shadow RAM, Video BIOS in shadow RAM: On copies that BIOS from ROM to RAM just before the boot, and it runs faster from there. Default: Off. It needs RAM that the chipset can put there; the "Shadow RAM" row says whether there is any. Some video cards don't work with it. If DOS then fails, start again, press DEL and set it to Off: Setup always runs from ROM.
- RAM wait states (SCAT and SCAMP): read-only.
- Wait states for RAM, ROM, 16-bit cards and 8-bit cards, and Card bus speed (NEAT only): Auto is the chipset's own value. Any other value shows "(changed)". Fewer wait states are faster. Card bus speed can be doubled, or taken from a crystal of its own if the board has one.

**Wait states and bus speed can stop the PC or damage files on disk.** Change one at a time, and have a backup. This is what Atlas does to limit the risk:

- The first start with a new value tests every memory cell and also checks that memory keeps its contents for a moment, before any disk is touched. You can't skip that test with Esc, and it can take a minute. If it finds an error, Atlas goes back to Auto, clears the settings and says so.
- If the PC stops, switch it off and on. The next start is at Auto, the settings are cleared, and Atlas says so. Switching the PC off during such a start counts as a stop too.
- Hold INS while the PC starts, or tap it a few times, and Atlas leaves out all chipset settings for that start, shadow RAM included. They stay saved.
- "Restore all defaults" and a flat battery give Auto and Off.

The memory test can't tell whether add-in cards keep up with a faster bus. So with a changed bus speed or card setting, Atlas also reads the first sector of the first hard disk twice at every start, once with your setting and once with Auto, and compares. If they differ, or the disk gives an error, the PC restarts at Auto and says so. That is one sector of one disk: it says little about other cards, and nothing about writing. Passing these checks is no guarantee.

Exit page: save and reboot, leave without saving, load the defaults, or set a [Setup password](#setup-password). Loading the defaults puts them on screen only; they are saved when you press F10. The date and time are kept.

### SCSI, RLL and ESDI cards with their own ROM

Atlas has no SCSI driver. A card such as the Seagate ST01 or the Adaptec AHA-1542B brings its own in a boot ROM, and Atlas starts that ROM. This has been tested in simulation only: MS-DOS 6.22 ran from a SCSI disk in the 86Box emulator with the ROMs of an Adaptec AHA-1542B and a Trantor T130B. No real card has been tried with Atlas yet, so please [tell me](https://github.com/BarelyBooting/Atlas286/issues/new?template=hardware-compatibility.yml) how yours does. [Compatibility](COMPATIBILITY.md#disk-cards-with-their-own-rom) says what has been tested.

- Switch on the ROM on the card, at an address between C8000 and DFFFF that no other card uses.
- With no IDE disk in the machine, set Primary IDE channel to None on the Drives page. Do the same for an RLL or ESDI card, because it uses the addresses of the IDE channel.
- With an IDE disk as well, leave it on Auto. The IDE disk is C: and starts the machine. The card's disk comes after it.
- With no IDE disk, the card's disk is C:. The boot order and the F10 menu call it C: or "Hard disk C:".
- If the card's manual asks for a drive type in Setup, such as "type 1" or "not installed", skip that step and leave MFM hard disks on Auto. The types there are for disks that Atlas runs itself. A card that depends on type 1 may not work.
- Give the card an interrupt and a DMA channel of its own. A diskette controller on the card must be off if the machine already has one.

### Swapping A: and B:

DOS starts from floppy drive A: only. If your boot disk fits the drive you have as B:, set Swap floppy drives to On and save with F10. After the reboot that drive is A: and the other one is B:, for booting, for DOS and for FORMAT. No cable has to move. It stays that way after Ctrl+Alt+Del and after power off, until you turn it off.

- Leave the drive types on the Standard page as the drives are cabled. The swap takes each drive's type along with it. The Drives page shows the result.
- Both drives must be set on the Standard page. With only one drive, the swap does nothing.
- The floppy step test at start-up names the drives by their new letters.
- A program that runs the floppy controller itself, without the BIOS, still sees the drives as they are cabled. Some disk copiers, Linux and other systems with their own floppy driver work that way. Turn the swap off before you use one, so you don't write to the wrong disk.
- Loading the defaults turns the swap off. So does a flat CMOS battery that loses the settings.

This option has run on a software model, in the 86Box emulator, where DOS 6.22 started from the second drive, and on the two floppy drives of the test PB686. FORMAT has not been tried with it in DOS.

### Copying between two floppy drives

From 0.95, going from one floppy drive to the other and back keeps both motors running, so a copy does not wait for a drive to spin up again at every change. Both stop about two seconds after the last access.

This is tested only in a software model so far.

### Starting from B:

To start from the disk in B: once, press F10 at start-up and choose `Floppy B: (starts as A:)`. To do it at every start, set Boot order to "B: then C:". If the disk in B: doesn't start, the menu goes on with the normal boot order, and "B: then C:" goes on with C:.

DOS always starts from the drive it calls A:, so the two drives change letters for that start. The drive you started from is A:, and the other one is B:, until the next restart. Mind that before you write to a disk or format one: `FORMAT A:` then means the drive you normally call B:. Nothing is saved, and Ctrl+Alt+Del puts the letters back.

With Swap floppy drives On, B: here means the drive that Setup shows as B: after the swap. Programs that run the floppy controller themselves still see the drives as they are cabled, as with the swap.

The boot order has been tried on a real PB686. The rest of this has been checked on a software model and in an emulator only.

### Disks from another PC

A BIOS presents a hard disk as so many cylinders, heads and sectors, and not every BIOS picks the same numbers for the same disk. DOS writes the numbers into the partition when the disk is set up, and won't start if the next PC counts differently.

Atlas looks at the partition table and at the first DOS partition when it starts. If both name one and the same number of heads and sectors, and it isn't the one Atlas would pick, Atlas uses theirs. It only reads, and it changes nothing on the disk. Setup then shows "LBA28, as partitioned" for the first disk.

- If anything doesn't add up, Atlas uses its own numbers, as earlier versions always did. That happens with a disk that isn't partitioned, partitions that aren't FAT, a partition that ends beyond cylinder 1023, and tables made with 256 heads.
- To switch it off, set Geometry from partition table to Off on the Drives page.
- It works for IDE disks and cards that support LBA.
- If you repartition such a disk, the new partitions are made with the numbers Atlas used at that start.

Back up a disk before you move it between computers. This has been checked with modelled disks only.

### Setup password

On the Exit page, choose Setup password, type up to ten characters and press Enter. You can see what you type here. Press Enter with nothing typed for no password. Then save with F10. From the next start, Setup asks for the password before it shows anything. If it is not the right one, Setup says "Wrong password." and you can simply type it again. Capital and small letters count as the same. The PC itself starts without a password.

It only keeps people from changing settings by accident or out of curiosity. Anyone who can start DOS can clear it, and because Atlas keeps just a small number made from the password, about one wrong guess in 2,000 works too. Don't use a password you use anywhere else.

If you forget it, start DOS, run `DEBUG`, and type these three lines. The first character is the letter O:

    o 70 38
    o 71 0
    q

Then restart. Atlas finds that its settings are no longer valid, goes back to the defaults and says so. Set up the drives and the boot order again, and save. Taking out the battery, or a battery that runs flat, clears the password too. So does "Restore all defaults" followed by F10.

Setting the password and being asked for it have been checked on a software model and in the 86Box emulator, clearing it with `DEBUG` on the software model only. None of it has been tried on a real machine.

### Old MFM hard disks

New in 0.95, in every ROM except the PB686's. No real MFM controller or drive has run it yet; it has only been simulated. Don't connect a disk that holds data you need.

This is for the hard disks before IDE: the drive has two flat cables, a wide one with 34 wires and a narrow one with 20, and they go to a 16-bit controller card such as the Western Digital WD1003-WA2 or the one IBM fitted in the AT. Such a drive can't say what it is, so you set its type:

1. In Setup, open Drives, go to MFM hard disks and press Enter. The box has a column for each disk: disk 0 is the first drive on the controller, disk 1 the second.
2. Up and Down pick a value. On Type, Left and Right go through Auto, the numbered types 1 to 14 and 16 to 23, and User. The box shows the cylinders, heads and sectors of the type.
3. If no number fits your drive, choose User and type the numbers from its label or manual. "Write precompensation from" is a cylinder number, or None.
4. Press Esc to close the box, then F10 to save.

After the restart the report shows, for example, `20 MB  Type 2, 615/4/17`. If the drive doesn't answer, Atlas says so and goes on without it.

- Leave the type on Auto for an IDE disk or CompactFlash card, and for a controller card with its own BIOS ROM. If an IDE disk is found, Atlas uses what the disk says and not the type.
- The type must be the one the disk was formatted with. With a wrong type the disk seems empty or gives errors: don't write to it, correct the type.
- On an IBM 5170 the number the IBM BIOS kept is still in the settings if the battery held. Press Right on Auto and the box starts at that number. Check it against the drive. Nothing is saved until F10.
- Atlas moves the heads slowly, 3.5 ms for each track, unless every MFM drive shows at start-up that it can follow fast steps.
- Primary IDE channel: None switches MFM disks off too.

### Low-level format with MFMFMT

An MFM disk that comes from another controller, or gives many read errors, usually needs a low-level format. This is not the FORMAT command of DOS: it writes the sectors themselves. **Everything on the disk is lost.** Atlas has no format in Setup. It comes as a small DOS program, `MFMFMT.COM`, which works only with MFM disks that Atlas itself runs. It refuses IDE disks, disks on a card with its own ROM, and any other BIOS.

1. Set the drive type in Setup as above and save.
2. Download [MFMFMT.COM](https://github.com/BarelyBooting/Atlas286/releases/latest/download/MFMFMT.COM), a file of its own in the [latest release](https://github.com/BarelyBooting/Atlas286/releases/latest). Copy it with `FDISK` and `FORMAT` to a DOS boot floppy. Don't load SMARTDRV or another disk cache.
3. Write down the bad tracks from the label on the drive. They are pairs of cylinder and head.
4. Mount the drive the way it will be used and let it run for half an hour. The sectors then sit where they will be read.
5. Start from the floppy and type `MFMFMT`. It lists drive 0 and drive 1 with their type and size.
6. Answer its questions: the drive, the interleave, and the bad tracks one on a line, such as `123,4`. Enter alone ends the list.
7. Check the drive it names, then type `FORMAT 0` (or `FORMAT 1`). Any other answer leaves without writing anything.

It formats every track, reads it back, and marks a track bad when it is on your list or doesn't read back. The bad tracks are listed at the end. Then restart from the floppy and run FDISK and FORMAT as on a new disk; DOS skips the marked tracks.

- Interleave is how many places on the track lie between one sector number and the next. 3 is the default. A WD1003-WA2 manages 2 at best and a WD1006 can do 1. If the number is too low for the machine, the disk gets much slower, not faster.
- Esc stops between two cylinders. The disk is then only partly formatted, so run MFMFMT again.
- Eight bad tracks in a row stop it. Look at the cables, the controller and the type first.
- If track 0,0 is bad, DOS can't use the disk.

Other DOS programs can format through the same BIOS call, INT 13h AH=05h. Atlas refuses that call for an IDE disk.

## The F10 boot menu

Press F10 (or F12) while `[DEL] Enter Setup` is showing. The menu opens over the report and lists what POST found, numbered from 1: `Floppy A:`, `Floppy B: (starts as A:)`, `Hard disk C:`, `CD-ROM`, `Zip`.

- Press a number to boot that device once, or pick it with Up and Down and press Enter. The choice isn't saved.
- Esc uses the normal boot order. So does waiting: the menu counts down 10 seconds, and starts again when you press Up or Down.
- If the chosen device doesn't boot, Atlas carries on with the normal boot order.
- A disk you start from B: runs as A:, and your A: drive is B: until the next restart. See [Starting from B:](#starting-from-b).

Inside Setup, F10 means save and reboot. During POST it opens this menu.

## If DOS is slow in a folder with many files

DOS reads a folder from the start each time it looks for a file, and it keeps only a few sectors in memory. A higher `BUFFERS` number in `CONFIG.SYS` lets it keep more:

    BUFFERS=40

On the test PB686, looking up ten files in a folder of 282 took 52 clock ticks (just under 3 seconds) and 251 disk reads with `BUFFERS=20`. With `BUFFERS=40` it took 7 ticks (under half a second) and 26 reads. Each buffer takes a little over 512 bytes of memory, so 20 more cost about 10 KB.

## Known issues and limits

- At least 256 KiB of conventional memory is required. On the PB686 and NEAT, less than 640 KiB has been checked on a CPU model and in the 86Box emulator only.
- A fixed disk should be an IDE drive or CompactFlash card with LBA. Support for old MFM disks is new and has only been simulated. Setup itself needs no hard disk.
- The test PB686 used to stop at times with `I/O channel check (IOCHK) - system halted`. That ended when its add-in memory card came out, so we treat it as a fault of that card ([issue #6](https://github.com/BarelyBooting/Atlas286/issues/6)). The same board has a separate RAM parity fault, still open ([issue #7](https://github.com/BarelyBooting/Atlas286/issues/7)). Details are in [Known limitations](KNOWN-LIMITATIONS.md).
- Keys typed during POST are thrown away. Only Del, F10 and F12 are read. Type commands once the DOS prompt is up. Planned for 1.x.
- A disk in B: starts as A:. DOS can't start from a drive it calls B:.
- Most DOS disks partitioned under another BIOS should start as they are, but some may still need repartitioning. See [Disks from another PC](#disks-from-another-pc). Back up the disk first.
- Disk sizes: programs that use CHS calls see at most 8.4 GB of a disk. Programs that use the extended calls see up to 137 GB (LBA28). A FAT16 partition holds at most 2 GiB, which is a DOS limit.
- Programs that clear memory up to 640 KB without asking the BIOS how much there is (some 1986-87 Xenix releases, for example) can overwrite Atlas's working area, and BIOS services may then misbehave until a restart.
- CD-ROM booting and the secondary IDE channel are tested in 86Box only.
- An XT-IDE card with XUB in an IBM 5170 hasn't been tried.
- Not included: chipset settings beyond the Chipset page of the NEAT, SCAT and SCAMP ROMs, a password for starting the PC, a logo screen, and BIOS Boot Specification boot entries.
