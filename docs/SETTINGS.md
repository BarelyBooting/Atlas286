<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Everything you can set

Atlas 286 keeps Setup in the ROM, so there is plenty to change without a setup disk: press Del at start-up. This page lists what version 0.95 offers, with the names as they appear on the screen.

There are 28 settings across all the ROMs, counting the MFM hard disks box as one. The PB686 ROM has 20 of them, and `CPU speed` is on that ROM only. Which rows you see depends on your ROM.

How to read the "ROMs" column:

- **All**: every ROM.
- **NEAT, SCAT, SCAMP**: those three ROMs. The SCAT and SCAMP files are for the 86Box emulator only.

Pick a row with Up and Down, change it with Left and Right, then press F10 to save and reboot. Nothing is saved before that. The default is what `Restore all defaults` gives.

## Standard

| Setting | Choices | Default | What it is for | ROMs |
|---|---|---|---|---|
| `Date (month/day/year)` | Month, day and year | The clock's own | Sets the date | All |
| `Time (24-hour clock)` | Hour, minute and second | The clock's own | Sets the time. The time on screen does not tick. | All |
| `Floppy A: drive type` | None, 360 KB, 1.2 MB, 720 KB, 1.44 MB, 2.88 MB | 1.44 MB | Tells Atlas what drive A: is. A wrong type makes disks fail. | All |
| `Floppy B: drive type` | None, 360 KB, 1.2 MB, 720 KB, 1.44 MB, 2.88 MB | None | The same for drive B: | All |

The page also shows, but does not let you change: the fixed disks it found, their size and translation, and the base and extended memory it measured.

## Advanced

| Setting | Choices | Default | What it is for | ROMs |
|---|---|---|---|---|
| `Boot order` | C: then A:, A: then C:, C: only, B: then C: | C: then A: | Which disks to start from, in order. [B: then C:](USER-GUIDE.md#starting-from-b) starts drive B: as A:. | All |
| `Memory test` | Quick, Thorough | Quick | Quick tests a sample at a cold start. Thorough tests all but 5 KB of it, and takes longer. | All |
| `NUM LOCK at boot` | Off, On | Off | Turns NUM LOCK on at start-up | All |
| `Beep after POST` | On, Off | On | One short beep when the boot starts. Error beeps stay either way. | All |
| `Serial POST mirror (COM1 8N1)` | 9600, 19200, 38400, 57600, 115200, Off | 9600 | Copies the start-up text to COM1. The speed also applies to the two rows below (9600 when Off). | All |
| `ROM monitor on COM1 (handshake)` | Off, On | Off | A debugging aid that listens briefly on COM1 before booting. It can change memory and saved settings. | All |
| `Console redirection to COM1` | Off, On | Off | Keys from COM1 reach DOS, and BIOS text goes to COM1. No text is copied with an EGA or VGA card, and Setup cannot be used over COM1. | All |
| `RAM parity check (NMI)` | Off, On | Off | Halts the PC on a memory parity error and says so | All |
| `CPU speed` | 12 MHz (Fast), 8 MHz (Slow) | 12 MHz (Fast) | The processor speed. Ctrl+Alt+keypad minus switches it while you work. | PB686 only |

The page also shows the video mode, `Colour 80x25` or `Monochrome 80x25`.

## Drives

| Setting | Choices | Default | What it is for | ROMs |
|---|---|---|---|---|
| `Floppy step test at cold boot` | On, Off | On | Steps each floppy drive out and back to track 0 at a cold start | All |
| `Swap floppy drives` | Off, On | Off | Drive B: answers as A:, and A: as B:. No cable has to move. [More](USER-GUIDE.md#swapping-a-and-b). | All |
| `Primary IDE channel` | Auto, None | Auto | None leaves the channel to a card with its own ROM, such as XT-IDE or SCSI | All |
| `Boot from CD-ROM (ATAPI)` | Off, First, Last | Off | Starts from a CD, before or after the disks | PB686, NEAT (see below) |
| `Boot from Zip (ATAPI)` | Off, First, Last | Off | An extra try at the Zip drive, before or after the disks | PB686, NEAT (see below) |
| `Geometry from partition table` | On, Off | On | Lets a [disk set up in another PC](USER-GUIDE.md#disks-from-another-pc) keep its heads and sectors | All |
| `MFM hard disks` | Press Enter. For disk 0 and disk 1: Auto, types 1 to 14 and 16 to 23, or User with your own numbers | Auto | Sets up [old MFM drives](USER-GUIDE.md#old-mfm-hard-disks). Only simulated so far. | All but PB686 |

The two CD-ROM and Zip rows are on the screen in every ROM. Only the PB686 and NEAT ROMs have the CD-ROM and Zip code, so on the others these two rows do nothing. So far CD-ROM start has been tested in emulation only.

With `User`, you type the cylinders (1 to 1024), heads (1 to 16), sectors per track (1 to 63) and write precompensation (0 to 1023, or None).

The page also shows which drive will answer as A: and B: after the reboot.

## Chipset

Only the NEAT, SCAT and SCAMP ROMs have this page. Nothing on it has been tried on a real NEAT, SCAT or SCAMP board.

| Setting | Choices | Default | What it is for | ROMs |
|---|---|---|---|---|
| `System BIOS in shadow RAM` | Off, On | Off | Runs the BIOS from RAM, which is faster | NEAT, SCAT, SCAMP |
| `Video BIOS in shadow RAM` | Off, On | Off | Runs the video card's BIOS from RAM. Some cards fail. | NEAT, SCAT, SCAMP |
| `Wait states: RAM` | Auto, 0 | Auto | Fewer wait states are faster | NEAT |
| `Wait states: ROM` | Auto, 2, 1, 0 | Auto | The same for ROM | NEAT |
| `Wait states: 16-bit cards` | Auto, 2, 1, 0 | Auto | The same for 16-bit cards | NEAT |
| `Wait states: 8-bit cards` | Auto, 4, 3, 2 | Auto | The same for 8-bit cards | NEAT |
| `Card bus speed` | Auto, Double, Own crystal | Auto | The speed of the add-in card bus. Own crystal works only if the board has one. | NEAT |

Auto is the chipset's own value. A number or a choice other than Auto shows with "(changed)" after it. The page also shows the chipset, whether shadow RAM can be used, and on SCAT and SCAMP the RAM wait states.

**Wait states and bus speed can stop the PC or damage files on disk.** Change one at a time, and have a backup. If the PC stops, switch it off and on: the next start is at Auto. The [user guide](USER-GUIDE.md#setup) says what Atlas checks and what it cannot check.

## Exit

| Setting or action | Choices | Default | What it is for | ROMs |
|---|---|---|---|---|
| `Save changes and reboot (F10)` | Action | | Saves what you changed and restarts | All |
| `Exit discarding changes (Esc)` | Action | | Leaves Setup and keeps the saved settings | All |
| `Restore all defaults` | Action, asks Y first | | Puts the defaults on screen. Date and time are kept. Nothing is saved until F10. It clears the password too. | All |
| `Setup password` | Up to ten characters, or none | None | Setup asks for it next time. It only [stops casual changes](USER-GUIDE.md#setup-password). | All |

## Choices you make outside Setup

- **F10 boot menu.** Press F10 (or F12 on a 101-key keyboard) while `[DEL] Enter Setup` is showing, and pick what to start from this once. The choice is not saved. [More](USER-GUIDE.md#the-f10-boot-menu).
- **INS at start-up** (NEAT, SCAT and SCAMP ROMs). Hold INS while the PC starts, or tap it a few times, and Atlas leaves out all chipset settings for that start, shadow RAM included. They stay saved.
- **Ctrl+Alt+keypad minus** (PB686). Switches the CPU speed until the next start.
- **MFMFMT.COM.** A small DOS program for the low-level format of an MFM disk that Atlas itself runs. It is a separate download. **Everything on the disk is lost.** [How to use it](USER-GUIDE.md#low-level-format-with-mfmfmt).

## What Atlas sets by itself

- It finds IDE and CompactFlash disks and works out their geometry, so you type no disk type. Old MFM disks are the exception.
- It measures base and extended memory.
- It finds the math coprocessor and the serial and parallel ports.
- It sees whether the screen is colour or monochrome.
