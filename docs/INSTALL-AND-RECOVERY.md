<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Install and recovery

You change a BIOS at your own risk. A wrong image, a wrong chip order or a bad write leaves the machine unable to start until you refit its old chips. Atlas has no rollback of its own. This page is about not being stuck. The programming steps for the PB686 itself are in [Programming and recovery](PROGRAMMING-AND-RECOVERY.md); the supported and tested machines are in [Compatibility](COMPATIBILITY.md).

The [latest release](https://github.com/BarelyBooting/Atlas286/releases/latest) has a pair for the PB686, an experimental pair for the IBM 5170 ([Trying Atlas on an IBM 5170](IBM-5170.md)), and ROMs for more chipsets that are [looking for their first real board](../README.md#looking-for-their-first-real-board). If your board isn't among them, stop here and use the [Identify my 286](https://github.com/BarelyBooting/Atlas286/issues/new?template=identify-my-286.yml) form instead of programming anything.

## 1. Preserve your original BIOS first

1. Power off and unplug. Note the chip positions and orientation, with a photo.
2. Remove the original ROMs. On a PB686 these are U41 (low, even bytes) and U40 (high, odd bytes). Use a chip puller; do not lever with a screwdriver.
3. Read each chip twice with your programmer, into two separate files, and compare the SHA-256 of the two reads. If they differ, clean the pins, reseat the chip in the programmer and read again until two reads agree.
4. Keep the files, labelled with the board, chip position, chip type and date, in at least two places. Label the physical chips the same way and keep them in anti-static storage.
5. Leave the original chips as they are. Program Atlas into spare chips or One ROMs, never over the originals.
6. Do not publish the dumps. They are someone else's copyrighted code.

## 2. Check the replacement before you fit it

- Compatibility. The PB686 BIOS is two 28-pin ROMs of the 27256 type (32 KB each). 27C256 EPROMs, W27E257-class EEPROMs and a pair of One ROMs are the known choices. Check the part's datasheet against your socket: size, pinout, voltage, and for an EEPROM or One ROM whether it matches the 27256 pin layout.
- Memory. From v0.95 every ROM set works with 256 to 640 KiB of conventional memory; v0.94 and earlier PB686 and NEAT files needed all 640. Extended memory does not make up for missing conventional memory. Less than 640 KiB on a PB686 or NEAT board has been checked on a CPU model only, so with a machine like that you would be the first. More in [Known limitations](KNOWN-LIMITATIONS.md#memory-256-to-640-kib-of-conventional-memory).
- Files. Check both downloaded files against `SHA256SUMS`. Both must be present and both must match: see [Checking files against SHA256SUMS](#checking-files-against-sha256sums) below. Use the `U41-LOW-EVEN` file for the chip in U41 and the `U40-HIGH-ODD` file for the chip in U40. The `COMBINED` file is the whole 64 KB image and is not for one chip.
- Program, then read back. Write each chip, then read it back to a file and compare the SHA-256 with the file you wrote, or use the programmer's verify. A chip that does not read back exactly is not fitted.
- Orientation. Pin 1 matches the socket's notch. Check that no pin is folded under.

## 3. Keep a recovery path

Plan this before the first power-on.

- Best: a second pair of chips, or a spare machine, so an original pair can stay untouched in its labelled storage while you test.
- Good: sockets you can reach, and your original chips, labelled and untouched. Recovery is refitting them.
- The verified dumps are a second copy. Never erase or reprogram an original chip. If an original is ever lost or damaged, its dump can go into a spare chip, read back and compared like any other.
- Also useful: a POST card that shows port 80h, and a serial cable. With the serial POST mirror on, POST text goes to COM1 at the speed set in Setup (8N1), which is how you see POST when the screen is the problem. Codes are in `docs/POST-CODES.md`.
- Atlas does not erase or rewrite your original ROMs. Going back means refitting them.
- Refitting the ROMs does not put the old settings back. Atlas keeps its own settings in CMOS, so write down what the original BIOS Setup shows (drive types, memory, anything you changed) before you start, and expect to enter it again afterwards.

## 4. Fit and start

1. Power off and unplug. Fit the even chip in U41 and the odd chip in U40.
2. Plug in and power on. You should see the Atlas banner and POST text, then `[DEL] Enter Setup      [F10] Boot Menu`.
3. On a first start, or after a flat CMOS battery, Atlas loads its defaults and says so. Open Setup, check the date, time, drives and boot order, and save.

## 5. If it does not start

1. Power off and unplug. Do not keep power-cycling.
2. Check the chip order (U41 even, U40 odd), orientation, folded pins, and that the files were the right ones. Swapped chips or the combined file in one chip give a machine that does not start. Swapping back or burning the right file fixes it.
3. If you have a POST card or serial capture, note the last code and message. Then refit your original chips. If the old BIOS starts, you are back. It may ask you to run its own Setup again, because the CMOS settings are not restored with the chips.
4. If the old BIOS does not start either, suspect the socket, a bent pin or the board, not Atlas.
5. Report it with the [hardware compatibility form](https://github.com/BarelyBooting/Atlas286/issues/new?template=hardware-compatibility.yml): the version shown on the screen or "no banner", the last POST code if you have one, the ROM file names and the machine. SHA-256 values are welcome but optional. If the fault damaged hardware or lost data, follow [SECURITY.md](../SECURITY.md) instead.

If your PB686 stops with `I/O channel check (IOCHK) - system halted`, see [our test machine](KNOWN-LIMITATIONS.md#our-test-machine-e1-p1) and say whether your original BIOS shows it too.

If it stops with `Memory fault at the top of base memory: system halted. Check the RAM.` (POST code F7h, one long and four short beeps), the last kilobyte of conventional memory did not hold what Atlas wrote there, or a video card took too much memory for itself. Reseat or swap the RAM, and try another video card. If there is no picture and you hear two long and four short beeps (POST code F6h), Atlas found less than 256 KiB of working conventional memory.

In v0.94 and earlier the PB686 and NEAT files stopped with `Base memory is not 640 KB: system halted. Check the RAM.` on any machine with less than 640 KiB. A newer version starts there.

## Checking files against SHA256SUMS

[SHA256SUMS](https://github.com/BarelyBooting/Atlas286/releases/latest/download/SHA256SUMS) lists the SHA-256 of every file in the release. Download it into the same folder as the files you chose.

For the PB686 you are checking a pair. The IBM 5170 is the same, with `IBM5170-U27-LOW-EVEN.BIN` and `IBM5170-U47-HIGH-ODD.BIN` in place of the PB686 names below. The check passes only when all of this is true:

- both files are in the folder, under their published names;
- `SHA256SUMS` has a line for each of the two names;
- both files match their lines. Two matches, not one.

One good file proves nothing about the other, and two good files under each other's names are a swapped pair.

Two commands to avoid for this job. `sha256sum -c SHA256SUMS` on the whole list complains about every file you did not download, which buries the two answers you want. `sha256sum -c --ignore-missing SHA256SUMS` is worse for a pair: with one half missing it still reports the other as `OK` and exits successfully.

With `sha256sum` (Linux, Git Bash on Windows, and other systems with GNU coreutils), check exactly the two lines for the pair:

    grep -F -e PB686-U41-LOW-EVEN.BIN -e PB686-U40-HIGH-ODD.BIN SHA256SUMS | sha256sum -c -

You need two lines of output, one naming each file, both ending in `OK`:

    ATLAS286-PB686-U40-HIGH-ODD.BIN: OK
    ATLAS286-PB686-U41-LOW-EVEN.BIN: OK

A missing file shows as `FAILED open or read` and a wrong or swapped one as `FAILED`. Fewer than two lines means `SHA256SUMS` is incomplete: download it again.

In Windows PowerShell:

    $pair = 'ATLAS286-PB686-U41-LOW-EVEN.BIN',
            'ATLAS286-PB686-U40-HIGH-ODD.BIN'
    foreach ($file in $pair) {
        $line = Select-String -Path SHA256SUMS -SimpleMatch "*$file"
        if (-not $line) { "$file : NOT LISTED IN SHA256SUMS" }
        elseif (-not (Test-Path $file)) { "$file : MISSING" }
        elseif ((Get-FileHash $file -Algorithm SHA256).Hash -eq $line.Line.Split(' ')[0]) { "$file : OK" }
        else { "$file : FAILED" }
    }

Again you need two lines and both must end in `OK`. `Get-FileHash` prints the hash in capitals and the list has it in lower case; the comparison ignores that.

For a single file such as the 86Box image, the same commands work with one name: one line, ending in `OK`.

If anything is missing or fails, download that file again. Do not program a pair until both halves match.

`python tools/verify-build.py` is a different check, for people working from the source. It needs the image's `.manifest.json` and every file that manifest lists (for the PB686 that is the pair and the `COMBINED` file), and it runs from a checkout of the repository. If you downloaded just the two chip files, `SHA256SUMS` is the check to use.

After programming, the same hashes are what a chip should read back as: read the chip to a file and compare that file the same way.
