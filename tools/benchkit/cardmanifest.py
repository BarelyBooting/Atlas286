# SPDX-License-Identifier: MIT
"""The card manifest and its three categories (the owner, D61 + addition; own code).

Every entry of the staged card is in EXACTLY ONE category:
  A  STAGED, REPRODUCIBLY BUILT   an executable built by C:\\Program Files\\NASM\\nasm.exe 3.02 (full path), with the `nasm -v` string, the source path and the source commit recorded
  B  STAGED, DATA-ONLY            scripts, text, configuration (.BAT .SYS .KEY .SCR .TXT), each with its CRC-32; never an executable
  C  KNOWN TEST INTENTIONALLY DEFERRED   e.g. DEMO4D: a reason, and NO binary staged
Refused (check() returns the reasons; mkcard.py and --verify-staged exit non-zero): a staged file in none of the categories, an executable filed as data (by extension or by MZ
header), an executable in A without nasm provenance, a deferred item with a binary staged, a file listed in the manifest but not on the card, a CRC that differs.  So a future
card rebuild cannot silently bring DEMO4D, or any other untracked executable, back without the manifest visibly changing.
"""
import re, zlib

EXEC_EXT = ('.COM', '.EXE', '.OVL', '.DRV')
DATA_EXT = ('.BAT', '.SYS', '.KEY', '.SCR', '.TXT')
NASM_REQUIRED = 'version 3.02'


def ext(path):
    p = path.upper()
    return p[p.rfind('.'):] if '.' in p.split('\\')[-1] else ''


def is_executable(path, data):
    e = ext(path)
    return e in ('.COM', '.EXE', '.OVL', '.DRV') or data[:2] in (b'MZ', b'ZM')


def crc(data):
    return '%08X' % (zlib.crc32(data) & 0xFFFFFFFF)


def build(files, built, deferred):
    """files: {DOSPATH: bytes} staged; built: {DOSPATH: {nasm_v, nasm_path, source, source_commit, source_dirty}}; deferred: {DOSPATH: reason}.
    Returns (manifest, refusals).  Categories are decided here from the evidence, never typed."""
    A, B, C, bad = {}, {}, {}, []
    for p, data in sorted(files.items()):
        if p in deferred:
            bad.append('%s: DEFERRED item (%s) has a binary staged' % (p, deferred[p]))
            continue
        if p in built:
            A[p] = dict(built[p], crc=crc(data), size=len(data))
        elif is_executable(p, data):
            bad.append('%s: an executable with no NASM provenance (not in the built list)' % p)
        elif ext(p) in DATA_EXT:
            B[p] = {'crc': crc(data), 'size': len(data)}
        else:
            bad.append('%s: fits none of the three categories' % p)
    for p, why in sorted(deferred.items()):
        C[p] = {'reason': why}
    m = {'A': A, 'B': B, 'C': C}
    m['counts'] = counts(m)
    return m, bad + check(m, files)


def counts(m):
    return {'A': len(m['A']), 'B': len(m['B']), 'C': len(m['C'])}


def count_string(m):
    c = m['counts'] if 'counts' in m else counts(m)
    return 'A%dB%dC%d' % (c['A'], c['B'], c['C'])


def check(m, files):
    """Refusals for a manifest against the files actually staged (or found in a staged folder)."""
    bad = []
    A, B, C = m.get('A', {}), m.get('B', {}), m.get('C', {})
    seen = {}
    for cat, d in (('A', A), ('B', B), ('C', C)):
        for p in d:
            seen.setdefault(p, []).append(cat)
    for p, cats in seen.items():
        if len(cats) != 1:
            bad.append('%s: listed in more than one category %s' % (p, cats))
    for p in files:
        if p not in seen:
            bad.append('%s: on the card but in no category (unlisted extra file)' % p)
    for p, e in A.items():
        if p not in files:
            bad.append('%s: category A entry not on the card' % p); continue
        if ext(p) not in ('.COM', '.EXE'):
            bad.append('%s: category A entry is not an executable' % p)
        if NASM_REQUIRED not in (e.get('nasm_v') or ''):
            bad.append('%s: category A entry without a NASM 3.02 version string (%r)' % (p, e.get('nasm_v')))
        if not e.get('source') or not e.get('source_commit'):
            bad.append('%s: category A entry without source path / source commit' % p)
        if 'nasm.exe' not in (e.get('nasm_path') or '').lower() or not (e.get('nasm_path') or '').upper().startswith('C:\\PROGRAM FILES\\NASM\\'):
            bad.append('%s: category A entry not built by C:\\Program Files\\NASM\\nasm.exe by full path (%r)' % (p, e.get('nasm_path')))
        if crc(files[p]) != e.get('crc'):
            bad.append('%s: CRC-32 differs from the manifest' % p)
    for p, e in B.items():
        if p not in files:
            bad.append('%s: category B entry not on the card' % p); continue
        if is_executable(p, files[p]):
            bad.append('%s: EXECUTABLE filed as data-only (category B)' % p)
        elif ext(p) not in DATA_EXT:
            bad.append('%s: category B entry with a non-data extension' % p)
        if crc(files[p]) != e.get('crc'):
            bad.append('%s: CRC-32 differs from the manifest' % p)
    for p, e in C.items():
        if p in files:
            bad.append('%s: DEFERRED item has a binary staged' % p)
        if not e.get('reason'):
            bad.append('%s: deferred item without a reason' % p)
    if m.get('counts') and m['counts'] != counts(m):
        bad.append('category counts in the manifest %r do not match its entries %r' % (m['counts'], counts(m)))
    return bad
