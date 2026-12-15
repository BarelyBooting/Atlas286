<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Atlas 286: supported hardware (0.9 preview)

Every claim says where it was proven: **[I]** on real hardware, **[E]** in the 86Box emulator (a model), **[U]** on a CPU model.

| Machine | Tier | Evidence |
|---|---|---|
| **Packard Bell PB686** (TI TACT82xxx chipset, 80286 at 8 or 12 MHz) | **Qualified for the preview**, one unit | Earlier Atlas builds have run on it [I]. Qualification of the 0.9 image itself has not been run yet (`docs/QUALIFICATION-0.9.md`). |
| 86Box `ami286` (a NEAT board) | Emulated | Image builds and boots in 86Box [E]. Name the machine whenever you cite this. |
| Any other 286 board | Unsupported | Not tried. "Same chipset" does not make a board supported. |

The IBM 5170, Hyundai SUPER-286C and other boards are planned for 1.x and are not part of this preview. One PB686 does not show that Atlas works on other chipsets.

## What the PB686 needs

- Two 32 KB ROMs of the 27256 type in 28-pin sockets: **U41 holds the low (even) bytes, U40 the high (odd) bytes**. 27C256 EPROMs or W27E257-class EEPROMs work; so do two One ROM units.
- An ATA/IDE or CompactFlash disk on a multi-I/O card. LBA is required. CHS-only disks are refused on purpose.
- Floppy drive types 360 KB, 1.2 MB, 720 KB, 1.44 MB and 2.88 MB are supported; the 2.88 MB type has only been modelled in software.
- Keep your original BIOS chips. They are how you go back.

## What has been proven where

This page does not list individual bench results. The evidence for each claim is in the test records and `docs/QUALIFICATION-0.9.md`, which is filled in as the qualification session runs. Until it is filled in, treat anything not marked [I] there as emulator or CPU-model evidence only.

Known gaps for the preview: no real CD-ROM drive has been tried, ATAPI and El Torito boot are emulator-only, and no second 286 board has been tried. The test PB686 has an unresolved first-boot fault (see `docs/KNOWN-LIMITATIONS.md`).
