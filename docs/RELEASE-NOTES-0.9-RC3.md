<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Atlas 286 0.9 release candidate 3

A test release, not a final one. It adds the first Atlas ROMs for two more 286 chipsets, C&T SCAT and VLSI SCAMP. Both are for the 86Box emulator only.

## Added 24 December 2026: it runs on real hardware

The published PB686, IBM 5170 and VLSI SCAMP ROMs each booted MS-DOS 6.22 on a real Packard Bell PB686 and passed all 17 of our kit tests. This tests Atlas's shared code on real hardware, not the IBM 5170 board or the SCAMP chipset.

The published SCAT image hung in the memory test on that board, because it wrote to its chipset without checking that the chipset was there. One added check fixed it, and the fixed build booted DOS and passed 17 of 17 the same day. The fix is in [release candidate 4](RELEASE-NOTES-0.9-RC4.md). The full table is in [Compatibility](COMPATIBILITY.md#atlas-roms-on-a-real-pb686).

These notes used to say that these files had not run on a real machine.

## New: C&T SCAT and VLSI SCAMP, 86Box only

| Chipset | 86Box 6.0 machine | What works there |
|---|---|---|
| C&T SCAT (82C235) | `senorscat286` | Setup, memory from 512 KB to 4 MB, MS-DOS 6.22 from floppy and IDE disk, HIMEM |
| VLSI SCAMP (VL82C311) | `pc7286` | Setup, memory from 1 to 16 MB, MS-DOS 6.22 from floppy, HIMEM |

**Please don't program these into a chip yet.** Neither has run on a board with its own chipset. A wrong memory setup leaves a board dead until its own ROM goes back in.

- With 3 MB on the SCAT machine, 1 MB goes unused.
- On `pc7286` the built-in hard disk controller starts switched off, and Atlas doesn't turn it on yet. Boot from a floppy.
- Neither has a CD-ROM driver.

The file names and folders are in the [user guide](USER-GUIDE.md#in-86box). The SCAMP machine needs a 128 KB file, and the guide has the one command that makes it.

If you have a real board with either chipset, I'd love to hear from you. Send me its markings with the [Identify my 286](https://github.com/BarelyBooting/Atlas286/issues/new?template=identify-my-286.yml) form.

## Packard Bell PB686 and IBM 5170

Nothing changed in how these ROM pairs behave. If you run candidate 2, there is no reason to change. The 5170 pair is still experimental and waiting for its first real 5170: read [Trying Atlas on an IBM 5170](IBM-5170.md) first.

The PB686 pair still needs 640 KiB of conventional memory.

## Still true

- The 86Box `ami286` image is in v0.9.0-rc.1 only. It is held back from newer releases pending a review.
- IDE drives without LBA (CHS only) are not refused, and programs can write to them. That comes from tests in a CPU model, not real hardware. Leave any drive that holds data you need disconnected. If you are not sure whether your drive supports LBA, treat it as CHS only.
- The test PB686 has two suspected hardware faults of its own, IOCHK and RAM parity, that are not tracked down ([Known limitations](KNOWN-LIMITATIONS.md)).
- Original ST-506/MFM drives are not supported.
