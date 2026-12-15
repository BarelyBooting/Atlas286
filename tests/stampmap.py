# SPDX-License-Identifier: MIT
"""M15 FRZFIX (D79 correction 1): the STAMP MAP of a build, derived from that build's own outputs (never typed), and the stamp-neutral byte compare built on it.

A build of tools/build.py leaves, beside its image, build/version.inc (the stamp defines it generated: ATLAS_VERSION, ATLAS_BUILD, ATLAS_BIOS_DATE, ...) and
build/<board>/listing.txt (NASM's listing: for every source line, the address and the bytes it assembled; address == image offset, the board files say so).
The stamp map of that image is the union of
  TEXT     for every listing line whose CODE (not its comment, not the %define itself) names a define of version.inc: the bytes of that define's value inside the
           bytes the line assembled (the version digit, the banner date and commit, the BIOS date at FFF5).  Not the whole line: the constant text around a
           stamp (e.g. 'Atlas monitor ' / ' (help for commands)') is code and stays compared.  A value not found exactly once in its line is a refusal.
  BALANCE  every byte where the image differs from what the listing says was assembled: the bytes tools/build.py patched AFTER the assembler, i.e. the checksum
           byte / the lane balance pads (they balance the stamp).  At most one per checksum domain (relcheck.LANE_PADS for a "lanes" board, else 1), else a refusal:
           a build that patched more than its checksum bytes must not have them silently excluded.
A listing that does not cover every image byte is a refusal (an unknown byte is never excluded nor assumed).

Test knob (tests only, for the blindness control): M15_STAMP_WIDEN=n widens every range by n bytes on each side; M15_STAMP_EXCLUDE=0 excludes nothing (the plain compare)."""
import json, os, pathlib, re, sys

_TOOLS = pathlib.Path(__file__).resolve().parent.parent / 'tools'
if str(_TOOLS) not in sys.path: sys.path.insert(0, str(_TOOLS))
import relcheck


class Refused(Exception):
    pass


_ROW = re.compile(r'^\s*(\d+) ([0-9A-F]{8}) ([0-9A-F\[\]()]*)(?:<rep ([0-9A-F]+)h>)?(-?)\s*(?:<\d+>)?(.*)$')   # [..] / (..) = a relocated value, its bytes as placed


def parse_listing(text):
    """-> [(address, bytes, source text)] one entry per source line (continuation rows `...-` folded into their line); rows with no address are skipped"""
    out, cont = [], False
    for row in text.splitlines():
        m = _ROW.match(row)
        if not m:
            cont = False
            continue
        addr, hx, rep, dash, src = int(m.group(2), 16), re.sub(r'[\[\]()]', '', m.group(3)), m.group(4), m.group(5), m.group(6)
        if len(hx) % 2: raise Refused('listing row with an odd hex field: %r' % row[:80])
        data = bytes.fromhex(hx) * (int(rep, 16) if rep else 1)
        if cont and out and out[-1][0] + len(out[-1][1]) == addr:
            out[-1] = (out[-1][0], out[-1][1] + data, out[-1][2])
        else:
            out.append((addr, data, src))
        cont = bool(dash)
    return out


def version_defines(text):
    """build/version.inc -> {name: value bytes}"""
    d = {m.group(1): m.group(2).encode('latin-1') for m in re.finditer(r"^%define\s+(\w+)\s+'([^']*)'\s*$", text, re.M)}
    if not d: raise Refused('build/version.inc defines no stamp value')
    return d


def derive(img, listing_text, version_text, lanes):
    """-> dict(text=[(start, end, define)], balance=[offset], positions=frozenset)  (end exclusive)"""
    rows = parse_listing(listing_text)
    defs = version_defines(version_text)
    asm = [None] * len(img)
    for a, data, _ in rows:
        for k, v in enumerate(data):
            if a + k >= len(img): raise Refused('listing byte at %05X lies outside the %d-byte image' % (a + k, len(img)))
            asm[a + k] = v
    hole = [i for i, v in enumerate(asm) if v is None]
    if hole: raise Refused('the listing does not cover %d image bytes (first %05X)' % (len(hole), hole[0]))
    text = []
    for a, data, src in rows:
        code = src.split(';', 1)[0]
        if re.match(r'\s*%define\b', code): continue
        for name, val in defs.items():
            if not re.search(r'\b%s\b' % re.escape(name), code): continue
            hits = [m.start() for m in re.finditer(re.escape(val), data)] if val else []
            if len(hits) != 1: raise Refused('%s = %r found %d times in the bytes of the listing line at %05X (%s)' % (name, val, len(hits), a, code.strip()[:60]))
            text.append((a + hits[0], a + hits[0] + len(val), name))
    if not text: raise Refused('no listing line uses a stamp define of version.inc (an empty stamp map is a refusal)')
    balance = [i for i in range(len(img)) if asm[i] != img[i]]
    domains = len(relcheck.LANE_PADS) if lanes else 1
    if len(balance) > domains: raise Refused('%d bytes differ from the listing (at most %d checksum bytes are expected): %s' % (len(balance), domains, ['%05X' % i for i in balance[:8]]))
    pos = set(balance)
    for s, e, _ in text: pos.update(range(s, e))
    return dict(text=text, balance=balance, positions=frozenset(pos))


def of_build(img, tree, board):
    """the stamp map of `img`, just built in the export `tree` for boards/<board> (read before any other build in that tree overwrites the listing)"""
    tree = pathlib.Path(tree)
    cfg = json.loads((tree / 'boards' / board / 'board.json').read_text())
    lst = tree / 'build' / cfg['name'] / 'listing.txt'
    ver = tree / 'build' / 'version.inc'
    if not lst.is_file() or not ver.is_file(): raise Refused('no %s or %s: the build left no stamp map' % (lst, ver))
    return derive(img, lst.read_text(errors='replace'), ver.read_text(errors='replace'), cfg.get('balance') == 'lanes')


def excluded(*maps):
    """the union of the maps' positions, with the test knobs applied"""
    if os.environ.get('M15_STAMP_EXCLUDE') == '0': return frozenset()
    w = int(os.environ.get('M15_STAMP_WIDEN', '0') or 0)
    pos = set()
    for m in maps:
        for p in m['positions']: pos.update(range(p - w, p + w + 1))
    return frozenset(pos)


def sdiff(a, b, ma, mb):
    """stamp-neutral difference: -> list of differing offsets outside the union of both stamp maps (a length difference is a difference at every offset)"""
    if len(a) != len(b): return list(range(max(len(a), len(b))))
    ex = excluded(ma, mb)
    return [i for i in range(len(a)) if a[i] != b[i] and i not in ex]


def describe(m):
    return 'text %s; balance %s' % (', '.join('%05X-%05X %s' % (s, e - 1, n) for s, e, n in m['text']), ', '.join('%05X' % i for i in m['balance']) or 'none')
