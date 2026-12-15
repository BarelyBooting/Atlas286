#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""wdread_compare.py - host side of the D143 T-02 session: compare a captured WDREAD.COM console log with the WD AC280 master image.

    python tools/wdread_compare.py <console.log> --image <drive image> [--print-expected]

The image is private data (a recovery drive).  It is opened READ-ONLY ('rb'), streamed once or twice, never copied, and nothing from it is printed except CRC-32 values
and sector numbers.  The script has no write path to the image and writes nothing at all.

What it does
  * computes, from the image, the same per-cylinder lines the tool prints:   C <cyl> crc=<CRC-32 lowercase hex>     (CRC-32/ISO-HDLC = zlib, LBA order, 512-byte sectors)
    and the whole-drive CRC-32; --print-expected prints them and exits;
  * reads the log (the lines after the LAST "START" line; COM1 capture noise on other lines is ignored) and reports, per cylinder, MATCH / MISMATCH / MISSING;
  * a cylinder the tool reported with E lines (unreadable sectors, hashed as 512 zero bytes) is also recomputed from the image with exactly those sectors zeroed:
    if that equals the tool's CRC the cylinder is EXPLAINED (the tool saw nothing but the E-reported sectors differ); otherwise it is a MISMATCH that the E lines do not explain.

Verdicts and exit codes (a log that cannot be judged is never a pass)
  0  MATCH             every cylinder matches the image and the whole-drive CRC equals the image's; the tool reported no error
  3  MATCH-ZERO-FILL   every cylinder matches the image or is explained by its E lines, and the whole-drive CRC equals the image's with those sectors zeroed
  1  MISMATCH          some cylinder differs without an E line to explain it, or the whole-drive CRC does not follow
  2  COULD-NOT-RUN     no usable log (no G line, no T line, a missing cylinder), the image is absent or its size does not fit the log's geometry, or bad usage
"""
import sys, re, zlib, argparse, pathlib

SECTOR = 512

def parse_log(text):
    """-> dict(G, C, E, R, T, dup).  Only the lines after the last START line count (the tool prints START just before cylinder 0)."""
    lines = [ln.strip() for ln in text.replace('\r', '\n').split('\n')]
    last = max((k for k, ln in enumerate(lines) if ln == 'START'), default=-1)
    g = None
    for ln in lines:                      # the G line comes before START
        m = re.match(r'G drive=81h cyl=(\d+) heads=(\d+) spt=(\d+) sectors=(\d+) drives=(\d+) override=(no|yes)$', ln)
        if m: g = tuple(int(x) for x in m.groups()[:5]) + (m.group(6),)
    c, e, r, t, dup = {}, [], [], None, []
    for ln in lines[last + 1:]:
        m = re.match(r'C (\d+) crc=([0-9a-f]{8}) err=(\d+)$', ln)
        if m:
            k = int(m.group(1)); v = (int(m.group(2), 16), int(m.group(3)))
            if k in c and c[k] != v: dup.append(k)
            c[k] = v
            continue
        m = re.match(r'E (\d+)/(\d+)/(\d+) ah=([0-9a-f]{2})$', ln)
        if m: e.append(tuple(int(x) for x in m.groups()[:3]) + (int(m.group(4), 16),)); continue
        m = re.match(r'R (\d+)/(\d+) retries=(\d+)$', ln)
        if m: r.append(tuple(int(x) for x in m.groups())); continue
        m = re.match(r'T sectors=(\d+) errors=(\d+) crc=([0-9a-f]{8}) ticks=(\d+) secs=(\d+)$', ln)
        if m: t = (int(m.group(1)), int(m.group(2)), int(m.group(3), 16), int(m.group(4)), int(m.group(5)))
    return {'G': g, 'C': c, 'E': e, 'R': r, 'T': t, 'dup': dup, 'start': last >= 0}

def image_crcs(path, cyls, heads, spt, zero=None):
    """-> (list of per-cylinder CRC-32, whole-drive CRC-32) from the image, opened read-only.  zero: set of (cyl, head, sec) hashed as 512 zero bytes (BIOS sector 1-based)."""
    zero = zero or set()
    per = []; whole = 0
    with open(path, 'rb') as f:                  # read-only, never a copy
        for c in range(cyls):
            crc = 0
            for h in range(heads):
                data = f.read(spt * SECTOR)
                if len(data) != spt * SECTOR:
                    raise ValueError('image ends inside cylinder %d' % c)
                if zero and any((c, h, s) in zero for s in range(1, spt + 1)):
                    b = bytearray(data)
                    for s in range(1, spt + 1):
                        if (c, h, s) in zero: b[(s - 1) * SECTOR:s * SECTOR] = bytes(SECTOR)
                    data = bytes(b)
                crc = zlib.crc32(data, crc)
                whole = zlib.crc32(data, whole)
            per.append(crc)
    return per, whole

def compare(log_text, image, geometry=None, out=print):
    """-> (exit code, verdict text).  geometry (cyl, heads, spt) overrides the log's G line (for a log with no G line)."""
    L = parse_log(log_text)
    if geometry is None:
        if L['G'] is None:
            out('COULD-NOT-RUN: the log has no G (geometry) line'); return 2, 'COULD-NOT-RUN'
        geometry = L['G'][:3]
    cyls, heads, spt = geometry
    p = pathlib.Path(image)
    if not p.is_file():
        out('COULD-NOT-RUN: image %s not found' % p); return 2, 'COULD-NOT-RUN'
    want = cyls * heads * spt * SECTOR
    if p.stat().st_size != want:
        out('COULD-NOT-RUN: image is %d bytes, the log geometry %d/%d/%d is %d bytes' % (p.stat().st_size, cyls, heads, spt, want)); return 2, 'COULD-NOT-RUN'
    if not L['start']:
        out('NOTE: no START line in the log; every line counts')
    per, whole = image_crcs(p, cyls, heads, spt)
    errs_by_cyl = {}
    for c, h, s, ah in L['E']:
        errs_by_cyl.setdefault(c, set()).add((c, h, s))
    zero_all = {x for v in errs_by_cyl.values() for x in v}
    per_z = whole_z = None
    if zero_all:
        per_z, whole_z = image_crcs(p, cyls, heads, spt, zero_all)
    match, mism, expl, miss = [], [], [], []
    for c in range(cyls):
        got = L['C'].get(c)
        if got is None:
            miss.append(c); continue
        if got[0] == per[c] and c not in errs_by_cyl:
            match.append(c)
        elif c in errs_by_cyl and per_z is not None and got[0] == per_z[c]:
            expl.append(c)
        elif got[0] == per[c]:
            match.append(c)                              # E lines but the data equals the master (the master holds zeros there)
        else:
            mism.append(c)
    out('geometry %d/%d/%d (%d sectors); image CRC-32 over the whole drive %08x' % (cyls, heads, spt, cyls * heads * spt, whole))
    out('cylinders: %d matched, %d explained by E lines (unreadable sectors hashed as zeros), %d MISMATCHED, %d MISSING' % (len(match), len(expl), len(mism), len(miss)))
    for c in mism:
        out('  MISMATCH cylinder %d: tool %08x, image %08x%s' % (c, L['C'][c][0], per[c], '' if c not in errs_by_cyl else ' (image with the E sectors zeroed: %08x)' % per_z[c]))
    for c in expl:
        out('  EXPLAINED cylinder %d: E %s; tool %08x = image with those sectors zeroed (image as is: %08x)' % (c, sorted('%d/%d/%d' % x for x in errs_by_cyl[c]), L['C'][c][0], per[c]))
    if miss:
        out('  MISSING cylinders: %s' % (miss[:40] if len(miss) <= 40 else '%s ... (%d)' % (miss[:40], len(miss))))
    for c in L['dup']:
        out('  NOTE: cylinder %d appears twice in the log with different CRCs (the later one counted)' % c)
    if L['R']:
        out('  tracks read only after retries: %s' % ', '.join('%d/%d x%d' % x for x in L['R']))
    T = L['T']
    if T is None:
        out('COULD-NOT-RUN: the log has no T (totals) line, so the run did not finish; cylinder results above are partial'); return 2, 'COULD-NOT-RUN'
    out('tool totals: sectors=%d errors=%d whole-drive crc=%08x ticks=%d (~%d s)' % (T[0], T[1], T[2], T[3], T[4]))
    if miss:
        return 2, 'COULD-NOT-RUN'
    total_ok = T[0] == cyls * heads * spt
    if not total_ok:
        out('NOTE: the tool says %d sectors, the geometry is %d' % (T[0], cyls * heads * spt))
    if not mism and total_ok and not expl and T[1] == 0 and not L['E'] and T[2] == whole:
        out('WHOLE-DRIVE VERDICT: MATCH (all %d cylinders and the whole-drive CRC equal the master image)' % cyls); return 0, 'MATCH'
    if not mism and total_ok and T[1] == len(L['E']) and whole_z is not None and T[2] == whole_z:
        out('WHOLE-DRIVE VERDICT: MATCH-ZERO-FILL (%d reported unreadable sector(s): %s; everything else equals the master image)' % (len(L['E']), ', '.join('%d/%d/%d ah=%02x' % x for x in L['E'])))
        return 3, 'MATCH-ZERO-FILL'
    why = []
    if mism: why.append('%d cylinder(s) differ' % len(mism))
    if T[1] != len(L['E']): why.append('T errors=%d but %d E line(s)' % (T[1], len(L['E'])))
    if T[2] != (whole_z if whole_z is not None else whole): why.append('whole-drive CRC %08x != %08x' % (T[2], whole_z if whole_z is not None else whole))
    if not total_ok: why.append('sector count')
    out('WHOLE-DRIVE VERDICT: MISMATCH (%s)' % '; '.join(why or ['unexplained difference']))
    return 1, 'MISMATCH'

def main(argv=None):
    ap = argparse.ArgumentParser(description='compare a WDREAD.COM console log with the WDAC280 master image (read-only)')
    ap.add_argument('log', nargs='?', help='captured console log of WDREAD.COM')
    ap.add_argument('--image', required=True, help='the drive image to compare against (no default, D197)')
    ap.add_argument('--geometry', default='980/10/17', help='cyl/heads/spt, used by --print-expected and when the log has no G line (default 980/10/17)')
    ap.add_argument('--print-expected', action='store_true', help='print the C lines and the whole-drive CRC computed from the image, and exit')
    a = ap.parse_args(argv)
    try:
        geo = tuple(int(x) for x in a.geometry.split('/'))
        assert len(geo) == 3
    except Exception:
        print('COULD-NOT-RUN: bad --geometry %r' % a.geometry); return 2
    if a.print_expected:
        p = pathlib.Path(a.image)
        if not p.is_file() or p.stat().st_size != geo[0] * geo[1] * geo[2] * SECTOR:
            print('COULD-NOT-RUN: image missing or its size does not fit %s' % a.geometry); return 2
        per, whole = image_crcs(p, *geo)
        for c, v in enumerate(per): print('C %d crc=%08x' % (c, v))
        print('T crc=%08x' % whole)
        return 0
    if not a.log:
        ap.print_usage(); print('COULD-NOT-RUN: no log given'); return 2
    try:
        text = pathlib.Path(a.log).read_text(errors='replace')
    except OSError as e:
        print('COULD-NOT-RUN: %s' % e); return 2
    code, _ = compare(text, a.image, None)
    return code

if __name__ == '__main__':
    sys.exit(main())
