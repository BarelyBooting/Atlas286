# SPDX-License-Identifier: MIT
"""The 86Box IDE hard-disk geometry for every test rig (one place: tools/hdgeom.json).

86Box's IDENTIFY reports LBA support (word 49 bit 9) only for a geometry a plain CHS BIOS could not address: heads > 16 or cylinders >= 1024
(measured with the M12 ROM's POST text, docs/M12-s1geom.md; a 63/16/64 disk is reported WITHOUT LBA and D43 refuses it).  geom_for(size) gives
'spt, heads, cylinders' (the order of 86box.cfg hdd_NN_parameters) with the same sector count as the image (rounded up to whole cylinders).
"""
import json, math, pathlib

SPEC = json.loads((pathlib.Path(__file__).resolve().parent / 'hdgeom.json').read_text(encoding='utf-8'))
SECTOR = 512

def lba_reported(spt, heads, cyl):
    """what 86Box 6.0 does (measured, not read from its source): LBA only when CHS cannot describe the disk."""
    return heads > 16 or cyl >= 1024

def geom_tuple(size_bytes):
    spt, heads = SPEC['spt'], SPEC['heads']
    sectors = -(-int(size_bytes) // SECTOR)
    cyl = max(1, math.ceil(sectors / (spt * heads)))
    assert cyl <= 16383, f'{size_bytes} bytes does not fit 86Box CHS limits with {spt}/{heads}'
    return spt, heads, cyl

def geom_for(size_bytes):
    return '%d, %d, %d' % geom_tuple(size_bytes)

def geom_for_file(path):
    return geom_for(pathlib.Path(path).stat().st_size)
