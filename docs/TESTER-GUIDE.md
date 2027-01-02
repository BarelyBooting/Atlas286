<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Test Atlas on your 286

Got a 286? You could be the first person to run Atlas on your chipset. Set aside an evening, and keep your old ROMs safe: they are how you get back.

## 1. Pick your ROM

Read the markings on the biggest chips on the board, then find them here.

| Your machine or chips | ROM set |
|---|---|
| Packard Bell PB686 | [PB686](../README.md#choose-your-roms) |
| IBM PC/AT 5170 | [IBM 5170](../README.md#choose-your-roms), and read [its guide](IBM-5170.md) first |
| 82C201, 82C202 | CS8220 |
| 82C211, 82C212, 82C215 | NEAT |
| GC101, GC102 | GC10X |
| GC103 | GC103 |
| HT12, HT12A | HT12 |
| HT22 with a 286 | HT22 |
| ST62C00x, ST62BC00x | SUNTAC-E8 if DIP switch 4 is on, SUNTAC-98 if it's off |
| UM82C230 | UM82C230 |
| VL82C100 to VL82C104 | VLSI-100 |
| VL82C201 to VL82C204 | VLSI-200 |
| VL82C320, VL82C331 | TOPCAT |
| FE3000A, FE3010 or FE3010B, FE3020, FE3030 | FE3400 |
| FE3001, FE3010B, FE3021, FE3031 | FE3600 |
| 82230, 82231 | POACH |

The files are in the [README table](../README.md#looking-for-their-first-real-board). **The SCAT and SCAMP files are for 86Box only.** Chipset not here, or not sure? Send a photo with the [Identify my 286](https://github.com/BarelyBooting/Atlas286/issues/new?template=identify-my-286.yml) form, and please don't try another board's ROM.

Two 28-pin ROM sockets take the LOW / EVEN and HIGH / ODD files, in 27256-type chips. If your board has anything else, ask first.

The board needs at least 256 KB of conventional memory. If yours has less than 640 KB, I would love to hear from you: on most chipsets that has only been checked on a CPU model.

## 2. Back up the original

1. Unplug the machine. Photograph the ROMs so you know which goes where, and which way round.
2. Read each chip twice in your programmer. The two reads must match.
3. Keep the files in two places, and put the original chips away. Never write to them.
4. Write down your old BIOS settings. Atlas replaces them.

## 3. Try it

1. **Disconnect any hard disk or CF card that holds something you need.** Start with a video card, keyboard and floppy drive.
2. [Check your download](INSTALL-AND-RECOVERY.md#checking-files-against-sha256sums), program spare chips, then read them back to make sure.
3. Unplug, fit the chips, and check pin 1 and the even/odd order.
4. Switch on. You want the Atlas banner, then `[DEL] Enter Setup      [F10] Boot Menu`.
5. Boot DOS from a floppy. Restart with Ctrl+Alt+Del and boot it again.

## 4. If it doesn't start

Give it a minute, then switch off and unplug. Check the even/odd order and for bent pins, and try once more. Still nothing? **Fit your original ROMs again** and re-enter your old settings. Switch off at once if anything smells or gets hot.

More detail is in [Install and recovery](INSTALL-AND-RECOVERY.md).

## 5. Tell me what happened

Use the short [board report form](https://github.com/BarelyBooting/Atlas286/issues/new?template=board-report.yml). I need:

- the board and its chipset markings
- which ROM set you used
- how far it got: nothing, banner, Setup or DOS
- any beeps, messages or POST codes, and a photo if you have one

**A blank screen is a useful answer too.** Please don't post copies of your original ROMs.
