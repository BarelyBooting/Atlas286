<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Putting Atlas on a PB686, and getting back

You change a BIOS at your own risk. A wrong image or a wrong chip order leaves the machine unable to start until you refit its old chips. Atlas has no rollback of its own.

## Before anything

1. **Keep your original BIOS chips.** Remove them with the machine off and unplugged, label them U41 and U40, and store them.
2. If your original chips are the only copy of that BIOS, dump them first with your programmer and keep the files. Do not put them anywhere public.
3. Check the files: with the release files and `SHA256SUMS`, `sha256sum -c SHA256SUMS` should say `OK` for each.

## With EPROMs or EEPROMs

1. Use 27C256 EPROMs or W27E257-class EEPROMs and a programmer that supports them.
2. Program the `...-U41-LOW-EVEN.BIN` file into one chip and the `...-U40-HIGH-ODD.BIN` file into the other. Label them.
3. **Read each chip back and compare** it with its file (the programmer's verify, or read to a file and compare the SHA-256 value).
4. With the machine off and unplugged, fit the even chip in U41 and the odd chip in U40. Check pin 1 and that no pin is folded under.

Swapped chips, or the combined file burned into one chip, give a machine that does not start. Swap them back or burn the right files.

## With One ROM

A One ROM sits in a 28-pin socket in place of a chip and is programmed over USB. Use one in U41 with the even file and one in U40 with the odd file. Program each with the One ROM tools, read each back and check that it matches the file exactly before fitting it. The One ROM version and command line are not pinned in this repository yet.

## First start

The machine should print the Atlas banner and POST text, then `Press DEL to enter Setup, F10 for the boot menu`. On a first start or after a flat CMOS battery Atlas loads its defaults and says so. Check the date, time, drives and boot order in Setup.

With the serial POST mirror on, the same text goes to COM1 at the speed set in Setup (8N1). That is the way to see POST when the screen is the problem.

## Getting back

1. Power off and unplug.
2. Refit your original chips (or the previous image) in U41 and U40.
3. Power on. If the old BIOS starts, you are back. If it does not, check the chip orientation and order first.

If Atlas shows a message and stops, note the message and the checkpoint code on port 80h if you have a POST card (`docs/POST-CODES.md`), then go back as above.
