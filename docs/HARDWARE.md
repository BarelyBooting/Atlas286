<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Atlas 286: supported hardware

Every claim says where it was proven: **[I]** on real hardware, **[E]** in the 86Box emulator (a model), **[U]** on a CPU model.

| Machine | Tier | Evidence |
|---|---|---|
| **Packard Bell PB686** (TI TACT82xxx chipset, 80286 at 8 or 12 MHz) | **Qualified**, one unit | The final tested image `af60eb3` ran on it on 2026-12-13 with a pair of One ROMs [I]: programmed and read back exactly, identity, ROM CRC, ATLTEST and FPUID passed, 2 clean cold boots and 5 clean warm resets, and 2 more resets that ended in IOCHK. The endurance gate of 20 cold and 20 warm boots was waived, not passed. The published `42ad5d5` and `df7a027` files have no recorded run on this board. Details: [qualification report](QUALIFICATION-PUBLIC.md), section 8. |
| 86Box 6.0 `ami286` (a NEAT board) and `pb286` | Emulated | The `6350fda` images boot and pass the emulator runs in the [qualification report](QUALIFICATION-PUBLIC.md), section 6 [E]. Those images differ from the published `42ad5d5` files only in the identity fields (commit stamp, date and the checksum-balancing bytes). The reset sequence (100 resets: 99 warm, 1 cold) and the separate 50 cold boots ran on `pb286`. Name the machine whenever you cite this. |
| Any other 286 board | Unsupported | Not tried. "Same chipset" does not make a board supported. |

Superseded text, kept for the record (2026-12-12, before the qualification runs): the PB686 row said "Earlier Atlas builds have run on it [I]. Qualification of the 0.9 image itself has not been run yet (`docs/QUALIFICATION-0.9.md`)." and the emulator row said "Image builds and boots in 86Box [E]."

There is also an experimental pair for the IBM 5170. It works in an emulator, has booted DOS on a real PB686, and is waiting for its first real 5170: [Trying Atlas on an IBM 5170](IBM-5170.md). Some other chipsets, C&T NEAT among them, have ROMs marked untested ([Compatibility](COMPATIBILITY.md)). One PB686 does not show that Atlas works on other chipsets. If you have another 286, the [Identify my 286](https://github.com/BarelyBooting/Atlas286/issues/new?template=identify-my-286.yml) form is the place to tell me about it.

Superseded text (2026-12-12): "The IBM 5170, Hyundai SUPER-286C and other boards are planned for 1.x and are not part of this preview." No board or date is promised.

## What the PB686 needs

- At least 256 KiB of conventional memory (640 KiB up to v0.94). Less than 640 KiB has been checked on a CPU model and in the 86Box emulator only. Extended memory does not make up for missing conventional memory. See [Known limitations](KNOWN-LIMITATIONS.md#memory-256-to-640-kib-of-conventional-memory).
- Two 32 KB ROMs of the 27256 type in 28-pin sockets: **U41 holds the low (even) bytes, U40 the high (odd) bytes**. 27C256 EPROMs and W27E257-class EEPROMs are the matching chip types, and so are two One ROM units. Only the One ROM pair has been used in the tests; burned chips are not qualified yet ([issue #4](https://github.com/BarelyBooting/Atlas286/issues/4)).
- For a fixed disk, an ATA/IDE or CompactFlash disk on a multi-I/O card. Use one that supports LBA. An IDE drive without LBA (CHS only) is not refused: if it identifies itself, Atlas presents it as a hard disk and programs can write to it. One such drive has been tested on a real PC: a 1991 Western Digital WDAC280 in the PB686 [I]. Others have been checked with modelled drives only [U], so do not connect a CHS-only drive that holds data you need. The PB686 ROM does not support ST-506/MFM drives; the other ROMs do from 0.95, in simulation only. Setup works without any hard disk.
- Floppy drive types 360 KB, 1.2 MB, 720 KB, 1.44 MB and 2.88 MB are supported; the 2.88 MB type has only been modelled in software.
- Keep your original BIOS chips. They are how you go back.

## What has been proven where

This page does not list individual bench results. The evidence for each claim is in the [qualification report](QUALIFICATION-PUBLIC.md), which is final for v0.9.0-rc.1 (2026-12-15). Three builds appear in it and they are kept apart: `af60eb3` ran on the PB686, `6350fda` ran in 86Box, and `42ad5d5` is the published set, which was built and verified by CI and has no recorded PB686 run. Treat anything not marked [I] there as emulator or CPU-model evidence only.

Superseded text (2026-12-12): "The evidence for each claim is in the test records and `docs/QUALIFICATION-0.9.md`, which is filled in as the qualification session runs. Until it is filled in, treat anything not marked [I] there as emulator or CPU-model evidence only." `docs/QUALIFICATION-0.9.md` is still in the tree as the desk record of 2026-12-13.

Known gaps: no real CD-ROM drive has been tried, ATAPI and El Torito boot are emulator-only, and a second 286 board is what we'd love to try next. The test PB686 has a suspected hardware fault of its own (see `docs/KNOWN-LIMITATIONS.md`).
