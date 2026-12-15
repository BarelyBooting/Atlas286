<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Install and recovery

You change a BIOS at your own risk. A wrong image, a wrong chip order or a bad write leaves the machine unable to start until you refit its old chips. Atlas has no rollback of its own. This page is about not being stuck. The programming steps for the PB686 itself are in `docs/PROGRAMMING-AND-RECOVERY.md`; the supported and tested machines are in `docs/COMPATIBILITY.md`.

## 1. Preserve your original BIOS first

1. Power off and unplug. Note the chip positions and orientation, with a photo.
2. Remove the original ROMs. On a PB686 these are U41 (low, even bytes) and U40 (high, odd bytes). Use a chip puller; do not lever with a screwdriver.
3. Read each chip twice with your programmer, into two separate files, and compare the SHA-256 of the two reads. If they differ, clean the pins, reseat the chip in the programmer and read again until two reads agree.
4. Keep the files, labelled with the board, chip position, chip type and date, in at least two places. Label the physical chips the same way and keep them in anti-static storage.
5. Do not publish the dumps. They are someone else's copyrighted code.

## 2. Check the replacement before you fit it

- Compatibility. The PB686 BIOS is two 28-pin ROMs of the 27256 type (32 KB each). 27C256 EPROMs, W27E257-class EEPROMs and a pair of One ROMs are the known choices. Check the part's datasheet against your socket: size, pinout, voltage, and for an EEPROM or One ROM whether it matches the 27256 pin layout.
- Files. Check the download against `SHA256SUMS`: `sha256sum -c SHA256SUMS`. Use the `U41-LOW-EVEN` file for the chip in U41 and the `U40-HIGH-ODD` file for the chip in U40. The `COMBINED` file is the whole 64 KB image and is not for one chip.
- Program, then read back. Write each chip, then read it back to a file and compare the SHA-256 with the file you wrote, or use the programmer's verify. A chip that does not read back exactly is not fitted.
- Orientation. Pin 1 matches the socket's notch. Check that no pin is folded under.

## 3. Keep a recovery path

Plan this before the first power-on.

- Best: a second pair of chips, or a spare machine, so an original pair can stay untouched in its labelled storage while you test.
- Good: sockets you can reach, a programmer that works, and your verified original dumps. Then recovery is: reprogram the originals, read back, refit.
- Also useful: a POST card that shows port 80h, and a serial cable. With the serial POST mirror on, POST text goes to COM1 at the speed set in Setup (8N1), which is how you see POST when the screen is the problem. Codes are in `docs/POST-CODES.md`.
- Atlas does not erase or rewrite your original ROMs. Going back means refitting them.

## 4. Fit and start

1. Power off and unplug. Fit the even chip in U41 and the odd chip in U40.
2. Plug in and power on. You should see the Atlas banner and POST text, then `Press DEL to enter Setup, F10 for the boot menu`.
3. On a first start, or after a flat CMOS battery, Atlas loads its defaults and says so. Open Setup, check the date, time, drives and boot order, and save.

## 5. If it does not start

1. Power off and unplug. Do not keep power-cycling.
2. Check the chip order (U41 even, U40 odd), orientation, folded pins, and that the files were the right ones. Swapped chips or the combined file in one chip give a machine that does not start. Swapping back or burning the right file fixes it.
3. If you have a POST card or serial capture, note the last code and message. Then refit your original chips. If the old BIOS starts, you are back.
4. If the old BIOS does not start either, suspect the socket, a bent pin or the board, not Atlas.
5. Report it with the banner or code, the ROM hash and the machine (see the issue forms). If the fault damaged hardware or lost data, follow `SECURITY.md` instead.

If your PB686 stops with `I/O channel check (IOCHK) - system halted`, see the open fault E1 in `docs/KNOWN-LIMITATIONS.md` and say whether your original BIOS shows it too.
