#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""D121 T1-6 follow-up: give the 86Box NVR fixtures a fixed VALID date, and make the one deliberately invalid fixture.
With time_sync = disabled the guest RTC is whatever the NVR holds, and the old fixtures held all zeros (2000-00-00, month 00 is not a date).
  python tools/nvrdate.py stamp IN OUT            normal fixture: 1990-01-01 12:00:00 Monday, BCD (status B bit 2 clear, as the fixtures already are) and 24 h,
                                                  century 19h at 32h. Only the RTC registers 00h-09h and 32h are written; status A-D, the Atlas
                                                  checksum 2Eh/2Fh (over 10h-2Dh, src/core/cmos.asm) and 3Eh/3Fh (over 38h-3Dh) are not touched, so a fixture
                                                  that was deliberately corrupt stays corrupt and a good one stays good (both asserted).
  python tools/nvrdate.py invalid IN OUT          the deliberately invalid fixture: month 00 day 00 (not a date) AND a bad 2Eh/2Fh checksum.  Atlas POST (cmos_post) never judges the
                                                  date bytes; it prints 'CMOS check failed: defaults restored' on a bad checksum and 'RTC lost power' only when status D bit 7 is
                                                  clear, and 86Box 6.0 forces that bit on (measured 2026-10-21: D-clear fixture printed 'CMOS checksum OK').  So the checksum is what
                                                  reaches the invalid-CMOS path under 86Box; the month 00 date is left unrepaired by it.  D bit 7 is cleared as well (harmless).
                                                  Name it *-INVALID-*.nvr; run-86box.ps1 never stamps such a name.
  python tools/nvrdate.py record SRC_DIR OUT.json  derive the table (source sha256 -> stamped sha256) for every *.nvr under SRC_DIR (never typed)
No binary or ROM code is involved; this is test-fixture tooling."""
import sys, json, hashlib, pathlib

def sums(c):
    a = sum(c[0x10:0x2E]); b = sum(c[0x38:0x3E])
    return (c[0x2E] << 8 | c[0x2F]) == a & 0xFFFF, (c[0x3E] << 8 | c[0x3F]) == b & 0xFFFF

def stamp(raw):
    c = bytearray(raw)
    if len(c) <= 0x32: raise ValueError(f'NVR image too short for the century byte: {len(c)}')
    before = sums(c) if len(c) >= 0x40 else None
    keep = bytes(c[0x0A:0x0E]) + bytes(c[0x10:0x2E])
    c[0x00], c[0x02], c[0x04] = 0x00, 0x00, 0x12          # seconds, minutes, hours (alarms 01/03/05 left alone)
    c[0x06], c[0x07], c[0x08], c[0x09] = 0x02, 0x01, 0x01, 0x90   # Monday (Sunday = 1), 1st, January, year 90
    c[0x32] = 0x19
    assert bytes(c[0x0A:0x0E]) + bytes(c[0x10:0x2E]) == keep, 'stamp touched status or the checksum domain'
    if before is not None: assert sums(c) == before, 'stamp changed checksum validity'
    return bytes(c)

def invalid(raw):
    c = bytearray(stamp(raw))
    c[0x07] = c[0x08] = 0x00
    c[0x0D] &= 0x7F
    c[0x2F] ^= 0xFF                          # checksum bad: this is what 86Box lets reach the BIOS's invalid-CMOS path
    return bytes(c)

def sha(b): return hashlib.sha256(b).hexdigest()

if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) == 3 and a[0] in ('stamp', 'invalid'):
        out = (stamp if a[0] == 'stamp' else invalid)(pathlib.Path(a[1]).read_bytes())
        pathlib.Path(a[2]).write_bytes(out); print(a[0], a[2], sha(out))
    elif len(a) == 3 and a[0] == 'record':
        rows = {}
        for p in sorted(pathlib.Path(a[1]).rglob('*.nvr')):
            rel = p.relative_to(a[1]).parts
            if 'INVALID' in p.name.upper() or rel[0].startswith(('serial', '86box')) or 'nvr' in rel[:-1]: continue      # the build/m*/ and build/b/ fixtures only, not VM run directories
            raw = p.read_bytes()
            if len(raw) <= 0x32: continue
            rows[p.relative_to(a[1]).as_posix()] = {'size': len(raw), 'source_sha256': sha(raw), 'stamped_sha256': sha(stamp(raw)), 'checksums_valid': sums(raw) if len(raw) >= 0x40 else None}
        pathlib.Path(a[2]).write_text(json.dumps({'date': '1990-01-01 12:00:00 Monday BCD, century 19h', 'script': 'tools/nvrdate.py record', 'fixtures': rows}, indent=1), encoding='ascii')
        print(len(rows), 'fixtures ->', a[2])
    else:
        print(__doc__); sys.exit(2)
