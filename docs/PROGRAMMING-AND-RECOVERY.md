<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Putting Atlas on a PB686, and getting back

You change a BIOS at your own risk. A wrong image or a wrong chip order leaves the machine unable to start until you refit its old chips. Atlas has no rollback of its own.

## Before anything

This is the short form of [Install and recovery](INSTALL-AND-RECOVERY.md), which has the reasons and the commands. The procedure is the same in both.

1. **Keep your original BIOS chips.** Remove them with the machine off and unplugged, and label them U41 and U40.
2. Read each original chip twice with your programmer and compare the two reads. Keep the files, and do not put them anywhere public.
3. Store the originals untouched. Never erase or reprogram them. Atlas goes into spare chips or One ROMs.
4. Write down what the original BIOS Setup shows. Its settings live in CMOS, and refitting the chips does not bring them back.
5. Check both Atlas files against `SHA256SUMS`. Both must be present and both must match. The commands are in [Install and recovery](INSTALL-AND-RECOVERY.md#checking-files-against-sha256sums).
6. Check the memory: Atlas needs 640 KiB of conventional memory on a PB686. The memory check stops a 256 or 512 KiB configuration at POST code F7h, before Setup ([Known limitations](KNOWN-LIMITATIONS.md#memory-640-kib-of-conventional-memory-is-required)).

## With EPROMs or EEPROMs

1. Use spare 27C256 EPROMs or W27E257-class EEPROMs and a programmer that supports them. Burned chips have not been qualified yet; the test board ran on One ROMs.
2. Program `ATLAS286-PB686-U41-LOW-EVEN.BIN` into one chip and `ATLAS286-PB686-U40-HIGH-ODD.BIN` into the other. Label them.
3. **Read each chip back and compare** it with its file (the programmer's verify, or read to a file and compare the SHA-256 value).
   From a clone of this repository, `python tools/eprom_check.py --chip 27c256 FILE.BIN DUMP.BIN` (or `--chip 27c512` for a doubled chip) does the compare and says what is wrong: swapped files, one half only, blank, one bit.
4. With the machine off and unplugged, fit the even chip in U41 and the odd chip in U40. Check pin 1 and that no pin is folded under.

**Only have 27C512 chips?** They are twice the size, and the 28-pin versions can work in a 27256 socket if you program the same 32 KB file twice, once at 0000h and again at 8000h. The reason is pin 1. On a 27C256 it is VPP, which a board normally holds at +5 V for reading. On a 27C512 it is address line A15, so the chip shows its upper half there. With the file in both halves, it does not matter which half the board picks. In PowerShell, `cmd /c copy /b FILE.BIN+FILE.BIN DOUBLE.BIN` makes the 64 KB file. Pin 1 must be tied high or low, not left open. This comes from the Atmel AT27C256R and AT27C512R data sheets. I haven't tried it on a real board, so check your own chip's data sheet first.

**A set that is one 64 KB file, but your board has two sockets?** `python tools/romsplit.py FILE.BIN OUTPUT-FOLDER` makes the even and the odd file, 32 KB each.

Swapped chips, or the combined file burned into one chip, give a machine that does not start. Swap them back or burn the right files.

## With One ROM

A One ROM sits in a 28-pin socket in place of a chip and is programmed over USB. Use one in U41 with the even file and one in U40 with the odd file. Program each with the One ROM tools, read each back and check that it matches the file exactly before fitting it. The One ROM version and command line are not pinned in this repository. Follow the One ROM project's own instructions for your hardware revision: [onerom.org](https://onerom.org/) and [its repository](https://github.com/piersfinlayson/one-rom).

## First start

The machine should print the Atlas banner and POST text, then `Press DEL to enter Setup, F10 for the boot menu`. On a first start or after a flat CMOS battery Atlas loads its defaults and says so. Check the date, time, drives and boot order in Setup.

With the serial POST mirror on, the same text goes to COM1 at the speed set in Setup (8N1). That is the way to see POST when the screen is the problem.

## Getting back

1. Power off and unplug.
2. Refit your original chips in U41 and U40.
3. Power on. If the old BIOS starts, you are back. If it does not, check the chip orientation and order first.
4. Expect to run the original BIOS's own Setup again. Atlas kept its settings in CMOS, and putting the old chips back does not restore the old values.

If Atlas shows a message and stops, note the message and the checkpoint code on port 80h if you have a POST card (`docs/POST-CODES.md`), then go back as above.
