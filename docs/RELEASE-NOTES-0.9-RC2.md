<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Atlas 286 0.9 release candidate 2

A test release, not a final one. It adds a first ROM for the IBM 5170.

## New: IBM 5170 (experimental)

A ROM pair for the IBM PC/AT 5170, with Setup built in. Press Del and set the clock, floppy types and boot order with no setup disk. It works with 256 to 640 KiB of base memory. **It has run in an emulator only. No physical 5170 has run Atlas.** Read [Trying Atlas on an IBM 5170](IBM-5170.md) before you program anything.

## Removed: the 86Box `ami286` image

AMIC206.BIN was in v0.9.0-rc.2 for a few hours on 2026-12-23 by mistake and was removed: it is held back pending a review. v0.9.0-rc.1 still has it. `SHA256SUMS` in the release still lists the two removed files.

## Packard Bell PB686

Nothing changed in how this ROM pair behaves. The files differ from release candidate 1 only in the version, commit, date and checksum bytes. If you run candidate 1, there is no reason to change. These exact files have not run on a real PB686.

The pair still needs 640 KiB of conventional memory.

## Still true

- IDE drives without LBA (CHS only) are not refused, and programs can write to them. That comes from tests in a CPU model, not real hardware. Leave any drive that holds data you need disconnected. If you are not sure whether your drive supports LBA, treat it as CHS only.
- The two open faults on the test PB686, IOCHK and RAM parity, are not explained ([Known limitations](KNOWN-LIMITATIONS.md)).
- Original ST-506/MFM drives are not supported.
