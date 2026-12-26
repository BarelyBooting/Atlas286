<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Atlas 286 0.9 release candidate 7

One more chipset.

- **Western Digital / Faraday FE3400 and FE3400B** has a ROM pair: `FE3400-UNTESTED`, two 32 KB chips. Look for an FE3000A, an FE3010 or FE3010B, an FE3020 and an FE3030. It is written from the Faraday and Western Digital data sheets and is looking for its first real board.

The other ROMs behave as they did in candidate 6. All 17 of candidate 6's ROMs started DOS on a real Packard Bell PB686 on 25 December 2026, and so did a development build of the FE3400 ROM.

## If you try one

The [tester guide](TESTER-GUIDE.md) is one page: which ROM to pick, how to keep your way back, and what to report.

- **Keep your board's own ROMs.** Read each one twice and compare. If the setup is wrong the board stays dead until they go back in.
- **Start with a video card and a floppy drive only.** Leave every hard disk disconnected.

## Still true

- UNTESTED means that no board with that chipset has run it.
- The SCAT and SCAMP images are for the 86Box emulator.
- The 86Box `ami286` image is in v0.9.0-rc.1 only. It is held back from newer releases pending a review.
- IDE drives without LBA (CHS only) are not refused, and programs can write to them. That comes from tests in a CPU model, not real hardware. Leave any drive that holds data you need disconnected. If you are not sure whether your drive supports LBA, treat it as CHS only.
- Original ST-506/MFM drives are not supported.
