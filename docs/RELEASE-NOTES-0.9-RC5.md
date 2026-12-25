<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Atlas 286 0.9 release candidate 5

ROMs for 11 more 286 chipsets. Each one is written from its maker's own manual or data sheet, and each one is looking for its first real board.

| Chipset | Files | Chips |
|---|---|---|
| Chips and Technologies CS8220 | `CS8220-UNTESTED` | two 32 KB |
| G-2 GC101 and GC102 | `GC10X-UNTESTED` | two 32 KB |
| Headland GC103 | `GC103-UNTESTED` | two 32 KB |
| Headland HT12 | `HT12-UNTESTED` | one 64 KB |
| Headland HT22 with a 286 | `HT22-UNTESTED` | two 32 KB, or COMBINED in one 64 KB |
| Suntac ST62C00x, EMS port E8h | `SUNTAC-E8-UNTESTED` | two 32 KB |
| Suntac ST62C00x, EMS port 98h | `SUNTAC-98-UNTESTED` | two 32 KB |
| UMC UM82C230 | `UM82C230-UNTESTED` | two 32 KB |
| VLSI VL82C100 series | `VLSI-100-UNTESTED` | two 32 KB |
| VLSI VL82C200 series | `VLSI-200-UNTESTED` | two 32 KB |
| VLSI TOPCAT 286 | `TOPCAT-UNTESTED` | one 64 KB |
| Western Digital FE3600 | `FE3600-UNTESTED` | one 64 KB |

UNTESTED means that no board with that chipset has run it. [Compatibility](COMPATIBILITY.md) says what an emulator or a model has shown.

## If you try one

- **Keep your board's own ROMs.** Read each one twice and compare. If the setup is wrong the board stays dead until they go back in.
- **Start with a video card and a floppy drive only.** Leave every hard disk disconnected.
- **Match the chipset and the ROM sockets.** If your board takes other chips than the table says, [tell me](https://github.com/BarelyBooting/Atlas286/issues/new?template=identify-my-286.yml) and I'll make the files.
- "No picture" is a useful report too.

## Packard Bell PB686, IBM 5170, SCAT and SCAMP

These behave as they did in candidate 4. The SCAT and SCAMP images are still for the 86Box emulator.

## Still true

- The 86Box `ami286` image is in v0.9.0-rc.1 only. It is held back from newer releases pending a review.
- IDE drives without LBA (CHS only) are not refused, and programs can write to them. That comes from tests in a CPU model, not real hardware. Leave any drive that holds data you need disconnected. If you are not sure whether your drive supports LBA, treat it as CHS only.
- Original ST-506/MFM drives are not supported.
