<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Atlas 286 0.9 release candidate 6

One more chipset, and a fix for the SCAT image.

- **ZyMOS POACH / Intel 82230 and 82231** has a ROM pair: `POACH-UNTESTED`, two 32 KB chips. It is written from Intel's data sheet and is looking for its first real board.
- **SCAT:** a warm start now closes the A20 line even if a program opened it with the chip's own fast switch (port 92h). Before, the self-test reported an error there.
- **Headland HT22:** same ROM code. [Compatibility](COMPATIBILITY.md) explains why 384 KB stay unused on boards above 1 MB.

The other ROMs behave as they did in candidate 5. All 16 of candidate 5's ROMs started DOS on a real Packard Bell PB686 on 25 December 2026.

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
