SPDX-License-Identifier: MIT

M14 A15 IDENTIFY fixtures (RECONCILIATION decision 26). Three real CHS-only drives on record in an unpublished sibling project:
WD AC280, Seagate ST3250A, WD AC2120M. Each .ident file is the drive's 512-byte IDENTIFY DEVICE answer with words 10-19
(the drive serial) set to zero. Word 255 is re-summed only when its low byte carries the A5h signature; none of the
three dumps carries it, so word 255 is as dumped. Nothing else is changed; no sector content, file listing or
recovered data of any drive is here or was read to make these.

MANIFEST.json records, per fixture: the source path, the sha256 of the source dump, the sha256 of the fixture.
Made and re-checked by tools/a15_fixtures.py (--check re-derives them from the sources; COULD-NOT-RUN when a
source is not on this machine). tests/test_m14_a15.py reads the geometry (words 1, 3, 6, 53-56) from these files
at test time; no geometry is typed in the test.
