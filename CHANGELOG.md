<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Changelog

Newest first. Each release's files are on the [releases page](https://github.com/BarelyBooting/Atlas286/releases).

## 0.96 (in preparation)

Four new settings in Setup. All four start out the way 0.95 works, also on a PC that comes from an older version. A 0.96 test build ran on a PB686 on 1 and 2 January 2027. With "Drive write cache" at Off, the drive (an 80 GB Seagate) answered that its write cache was off. The boot sector write warning refused the write at N and after about 30 seconds with no answer, both with the write-protect error (AH=03h), and let it through at Y; the sector was unchanged each time. The pause stopped the start, and the space bar let it go on. "Keyboard repeat" at Fast has not been felt on a real keyboard yet.

- "Keyboard repeat", Normal or Fast. Fast makes a held key repeat after a quarter of a second, 30 times a second.
- "Pause on the start-up report", Off or On. On waits for a key at every start, so you can read the report. DEL and F10 work during the pause. If no keyboard answers, the PC starts without waiting.
- "Drive write cache", Drive's default or Off. Off tells every IDE disk that has a write cache not to use it, at start-up and after a disk reset. Going back to the drive's default may need a power-off, because a drive can keep its cache off until then.
- "Boot sector write warning", Off or On. On asks before a program writes or formats the first sector of a hard disk through the BIOS. If you answer no, or nobody answers for 30 seconds, nothing is written and the program gets a write-protect error. With graphics on the screen Atlas can't ask, so it refuses the write. Programs and systems with their own disk drivers don't use the BIOS, and are not seen.

Sound cards were also tried on the PB686. A Sound Blaster Pro compatible card passed our tests, and Wolfenstein 3D's demo ran on it with sound. A PicoGUS 2.0 in its Gravis Ultrasound, Sound Blaster, AdLib, Tandy 3-voice and CMS modes played sound too. Details are in [Compatibility](docs/COMPATIBILITY.md#a-096-test-build-the-new-settings-and-sound).

Going back to an older version: first set "Pause on the start-up report" to Off and "Drive write cache" to Drive's default. If either is still changed, the older version takes its settings for invalid and loads its defaults.

The other changes:

- Large hard disk reads and writes are faster on drives that can move several sectors at a time (most IDE drives from the early 1990s on). Atlas now asks the drive for its block size at start-up, 16 sectors at most, and uses it for every read or write of two or more sectors. On a PB686 at 12 MHz with an 80 GB Seagate drive, reads of 127 sectors per call went from 2273 to 2586 KB/s. A drive without this feature works as before. If an old drive or CF card doesn't get on with it, set "Fast disk transfers" to Off on the Drives page of Setup.
- On a PC with an MFM disk type set in Setup, the report of a hardware fault (an NMI) now goes to COM1 at the speed you chose, and stays off COM1 if you turned the copy off. Before, it always went out at 9600. Checked on a software model only.
- On CGA, MDA and Hercules cards, scrolling, clearing the screen and printing text through the BIOS take fewer instructions. Not yet measured on a real card. EGA and VGA cards use their own BIOS and are not affected.
- Two debugging aids are no longer in the ROMs, to make room: the ROM monitor on COM1 and console redirection to COM1. Their two rows are gone from Setup, and a PC that had redirection on now behaves as if it were off. The start-up text is still copied to COM1, and programs can still use the serial ports.
- Setup shows "Boot from CD-ROM" and "Boot from Zip" only in the two ROMs that can do it, for the PB686 and the NEAT. In the other 17 the rows did nothing.

## 0.95

January 2027

- The user guide now gives the One ROM setting to use when an 80287 is fitted: slow data pins at 2 mA. Without it, programs that use the math chip could crash on the test PB686.
- A new page, [Everything you can set](docs/SETTINGS.md), lists every Setup setting with its choices, its default and which ROMs have it.
- The start-up screen says things a little differently: the title names the board without "ROM for", a test build reads `v0.95-test` with its commit in brackets, the processor line reads `12 MHz (Fast)`, the memory line says which test ran (`Quick memory test` or `Thorough test`), port addresses end in "h", and the key line is `[DEL] Enter Setup` and `[F10] Boot Menu`, with the keys in yellow. The key line and a test build's first line read the same on COM1, so a script that waits for the old `Press DEL` text has to change. The [user guide](docs/USER-GUIDE.md#the-memory-numbers) now explains why a 640 KB PC shows 639 and 635 KB.
- The real-time clock alarm works. Programs can set it and switch it off through the BIOS (INT 1Ah, functions 06h and 07h), and Atlas calls their alarm routine (INT 4Ah) when the time comes. Before, both calls answered "not supported", which is why CheckIt 3.0 failed its alarm test. On the PB686 a test build of 0.95 passed that test, and our own alarm test too.
- Going back to the PC's old BIOS no longer starts with a "memory size in CMOS invalid" message and a wait for F1. Atlas saved 639 KB as the size of the base memory, which is what DOS gets. An AT keeps the installed size there, 640 KB on a full board, and Atlas now does the same. DOS still gets 639 KB. A PC that already runs Atlas is corrected at its first start, with nothing to do and no settings lost. Checked on a software model only.
- A hard disk that takes a while to spin up is waited for at power-on. Before, an older drive could be reported as `Hard disk 0: none` after a cold start and only be found after a restart. On one PB686 with a 1991 81 MB Western Digital drive, 0.94 missed the disk at both cold starts tried, and a test ROM with this change found it at 10 of 10. The wait does not hold up a PC with one drive, even where the empty second position on the cable answers with values that look like a busy drive, as on this PB686. Atlas recognises them, both when it looks for hard disks and when it looks for CD-ROM and Zip drives. A disk that is still spinning up beside a drive that is already ready can still be missed at a cold start: see [known limitations](docs/KNOWN-LIMITATIONS.md#fixed-disks).
- Hard disk reads, writes and verifies are much faster on older drives: one command now asks for a whole run of sectors, where before each sector had its own. On a PB686 with a 1991 81 MB Western Digital drive, writing the same files went from 24 to 87 KB/s and reading them back from 110 to 160 KB/s, with no differences. Errors are reported as before.
- Reading several sectors in one call is faster. On a PB686 with the same drive, reads of 17 sectors per call went from 305 KB/s in 0.94 to 760 KB/s. Reading one sector per call went from 286 to 304 KB/s.
- Hard disks of 64 GB and more show their real size at start-up and in Setup. Before, an 80 GB drive was listed as 10783 MB. Only the number on the screen was wrong; the drive itself worked. Checked on a PB686 with an 80 GB Seagate ST380215A.
- The OS/2 1.30.1 install disk starts. It used to hang on a black screen: when a program switched the 286 back from protected mode by itself, Atlas handed two registers back in the wrong order. So far this has only run in an emulator.
- A few short BIOS calls, measured on the same PB686 with a 0.95 test ROM: asking for the last hard disk status (INT 13h AH=01h) is quicker than in 0.94, 95 microseconds against 110. Asking for the drive's size (AH=08h), checking for a key (INT 16h AH=01h) and reading the clock (INT 1Ah AH=00h) take about as long as before or slightly longer: 140 microseconds against 136, 37 against 36 and 16 against 15.
- A program that asks the BIOS to move a hard disk's heads (seek or recalibrate) now gets a real movement, and the call returns when the drive says it is done. Before, Atlas answered at once without asking the drive, so seek benchmarks showed times near zero and old head-parking programs did nothing. A drive or card that does not take the command is left alone. On the PB686 with the 1991 drive, a test ROM took 26 ms for a seek across 978 cylinders, and CheckIt 3.0 measured an average seek of 17 ms where 0.94 showed 0.2 ms.
- Old MFM hard disks. Atlas can now run a hard disk on a 16-bit controller of the WD1003 type, the kind an IBM AT came with, without a ROM on the card. Set the drive type in Setup, on the Drives page: types 1 to 14, 16 to 23, or your own numbers. On an IBM 5170 the box starts at the type number the IBM BIOS left behind. IDE disks work as before. Every ROM except the PB686's has it. No real MFM controller or drive has run it yet; it has only been simulated.
- `MFMFMT.COM`, a DOS program for the low-level format of such a disk. It works only with MFM disks that Atlas runs itself, asks for the words FORMAT 0 or FORMAT 1, reads every track back and marks the bad ones. It is a separate download on the release page. It has run with a modelled controller and in the 86Box emulator only.
- A hard disk that doesn't identify itself now gets a line at start-up that says to set its type if it is an MFM drive.
- The PB686 and NEAT ROMs now start with 256 to 640 KB of base memory, in steps of 64 KB, as the other ROMs already did. Before, they stopped with less than 640 KB. Checked on a software model and in the 86Box emulator, not on a real board with less memory.
- Disk cards with their own ROM, such as SCSI cards: a card set to DMA channel 0 to 3 (the Adaptec AHA-1540B offers channel 0) no longer loses that channel after its ROM has set it up, and a card on IRQ 8 to 15 is heard while its ROM starts. A program that restarts the boot with shutdown code 04h now gets the card's interrupt line opened again. Checked in simulation only, with no real card.
- Start from drive B:. The F10 boot menu offers B:, and Boot order has "B: then C:". DOS can only start from A:, so your B: drive is A: and your A: drive is B: until the next restart. The boot menu says so: "Floppy B: (starts as A:)".
- Hard disks set up in another PC. If the partition table and the first DOS partition agree on the number of heads and sectors, Atlas now uses those numbers, so the disk can start without repartitioning. It only reads the disk. Setup shows when it is used, and "Geometry from partition table" on the Drives page switches it off.
- Setup can have a password. It is off until you set one on the Exit page. It keeps people from changing settings by accident, and no more than that; the [user guide](docs/USER-GUIDE.md#setup-password) says how to clear a forgotten one.
- Floppy reads pause less. Atlas waited for the head to settle before every transfer, even when the head had not moved, so a long read could lose a turn of the disk on every track. A read now skips the wait when the head is still where the last good transfer left it. Writing and formatting wait as before. On a PB686, reading 40 cylinders (both sides) went from 32 to 24 seconds on a 3.5 inch 1.44 MB disk and from 27 to 20 seconds on a 5.25 inch 1.2 MB disk.
- The floppy step test at a cold start is about half a second shorter for each drive. It checks the same things at every cylinder.
- CD-ROM and Zip drives move data faster. Atlas now moves each block with the processor's block input and output instructions instead of one word at a time, and keeps interrupts off for no more than 512 bytes at once.
- CD-ROM and Zip drives: Atlas now reads the drive's main status register at every step of a command. Some old drives wait for that before they go on.
- Both changes have been checked on a software model only. They have not run on a real drive yet.
- Going from floppy A: to B: and back no longer stops the first drive's motor, so copying between two drives does not wait for it to spin up again at every change. Both motors stop about two seconds after the last access, as before. Checked on a software model only.
- The start-up check of timer 0 waits longer between its two readings. A timer chip that counts but returns only the upper half of its count, as one PB686 here does, can no longer be reported as failed. The timed waits in the math coprocessor check allow for such a chip too.
- The boot order "B: then C:" has started MS-DOS 6.22 from the 1.2 MB drive of the PB686. B: in the boot menu and the Setup password have been tried in the 86Box emulator and on a software model, not yet on a real machine. The disk geometry part and the "Wrong password" line have been checked on the software model only.
- New in Setup, for the NEAT, SCAT and SCAMP ROMs: a Chipset page. It can run the system BIOS, the video card's BIOS or both from RAM ("shadow RAM"), which is faster than ROM. Both are off by default. If the RAM behind the ROM is missing or bad, or the PC stops while Atlas switches over, Atlas goes back to ROM and says so.
- The NEAT ROM can also change the wait states of RAM, ROM and add-in cards, and the speed of the card bus. Everything starts at Auto, which is what the chipset itself starts with. Atlas tests all memory under a new value before it touches a disk. With a changed bus speed or card setting it also reads one sector of the first hard disk twice and compares. If either check finds an error, or the PC stops before Setup would open, it goes back to Auto and says so.
- Hold the INS key while the PC starts to leave out all chipset settings for that start.
- Be careful with wait states and bus speed: a wrong value can stop the PC or damage files on disk, and passing these checks is no guarantee. Shadow RAM works in the 86Box emulator. Nothing on the Chipset page has been tried on a real NEAT, SCAT or SCAMP board.

## 0.94

December 2026

- A new start-up screen. A compact report shows the processor, chipset, memory, drives, ports, boot order and settings in four groups, and fills in as Atlas finds them. Warnings and errors stand out under it, and a machine that has to stop now also says what to try. The report stays when the boot begins and scrolls away as DOS prints. Hold Shift to read it, for a minute at most.
- The title line names what the ROM was made for, and says "untested" when nobody has run it on a real board.
- Setup has a clearer layout: the order is now Standard, Advanced, Drives, Exit. Everything about drives is on the Drives page. Related settings stand together with a blank line between groups. The date and the time take one row each, values you can change are bright, and the keys that work are on the last line. The questions about leaving and about loading the defaults have their own boxes. No setting was removed, and saved settings carry over.
- CPU speed is listed only on machines where Atlas can set it.
- The F10 boot menu opens in a box: Up, Down and Enter work as well as the numbers, and it shows how many seconds are left.
- All screens are made for colour and for monochrome cards (MDA, Hercules).
- The PB686 ROM now names the machine's TI TACT82000 chipset. It used to say "none (discrete board)", which was wrong.
- The start-up text on COM1 is the same as in 0.93, except for that one PB686 line, so scripts that read it keep working.
- Checked on a CPU model and in 86Box with a colour and a monochrome card. On 28 December 2026 test builds of 0.94 started DOS on a real Packard Bell PB686, where the new start-up report was looked at on the monitor. Setup has been seen in 86Box only.
- Add-in cards: if a card's ROM switches on its interrupt line at start-up and points that interrupt at its own handler, the line is now still on when the operating system starts. Before, the BIOS switched it off again. A line with no handler is switched off as before. Checked on a CPU model only.
- Hard disks, CD-ROM and Zip drives: a drive that is busy now gets ten seconds to answer. Before, it could be as little as three on a fast machine, so a disk that had to spin up could give an error.
- CD-ROM and Zip drives started as a floppy: after a read or write error, programs are told how many sectors were really done.
- Clock: a PC whose clock chip still says 19xx for a year from 2000 on, such as 1926 for 2026, now gets the right century by itself. Real dates from 1980 to 1999 stay as they are.
- A dead settings chip (CMOS) no longer makes the machine restart over and over. Atlas starts with its defaults, says so, and skips the test of extended memory. Found on a software model.
- IBM 5170: with no memory above 1 MB, the start-up test could report a bad A20 line or find memory that is not there. Saving in Setup also restarts the CPU more safely. Both were found on a software model; the ROM has not run on a real 5170 yet.
- HT12: the ROM checks more carefully that the chipset really is an HT12 before it changes any setting.
- Thanks to [limeefun](https://github.com/limeefun), our first outside contributor, who brought the font pictures and their notes up to date ([#18](https://github.com/BarelyBooting/Atlas286/pull/18)).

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
