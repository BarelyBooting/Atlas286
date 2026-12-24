<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Atlas 286 0.9 release candidate 4

A test release, not a final one. It makes the C&T SCAT ROM behave on real hardware.

## SCAT: two fixes that came from a real 286

- **It checks that its chipset is there before it writes to it.** On 24 December 2026 the candidate 3 SCAT ROM hung in the memory test on a real Packard Bell PB686, which has a different chipset. The candidate 4 ROM booted MS-DOS 6.22 on the same machine and passed all 17 of our kit tests.
- **It switches leftover memory mapping off at a warm restart.** A program that left EMS or shadow RAM on could make Atlas see the wrong memory after Ctrl+Alt+Del. This one has been tested in the project's CPU model.

The SCAT and SCAMP images are still for the 86Box emulator only. Please don't program them into a chip yet: neither has run on a board with its own chipset. If you have one of those boards, [I'd love to hear from you](https://github.com/BarelyBooting/Atlas286/issues/new?template=identify-my-286.yml).

## Packard Bell PB686, IBM 5170 and SCAMP

These behave as they did in candidate 3. If you run one of them, there is no reason to change.

- The PB686 pair needs 640 KiB of conventional memory.
- The IBM 5170 pair is experimental and looking for its first real 5170: read [Trying Atlas on an IBM 5170](IBM-5170.md) first.

## Also in the source

First code for two more chipsets, VLSI TOPCAT and Headland HT12. Both are marked untested, and neither is in this release.

## Still true

- The 86Box `ami286` image is in v0.9.0-rc.1 only. It is held back from newer releases pending a review.
- IDE drives without LBA (CHS only) are not refused, and programs can write to them. That comes from tests in a CPU model, not real hardware. Leave any drive that holds data you need disconnected. If you are not sure whether your drive supports LBA, treat it as CHS only.
- Original ST-506/MFM drives are not supported.
- On `pc7286` the built-in hard disk controller starts switched off, and Atlas doesn't turn it on yet. Boot from a floppy.
