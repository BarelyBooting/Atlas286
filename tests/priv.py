# SPDX-License-Identifier: MIT
"""M9d2: the private-block offsets of src/core/priv.inc, parsed (so tests never hardcode them). P['NAME'] = offset in the private block (PRIV_SEG:offset);
PH(name) = physical address (PRIV_PHYS + offset). PRIV_KB / PRIV_SEG / PRIV_PHYS are parsed from the same file. Since M9d2 nothing private is in the BDA (D18)."""
import re, pathlib
_src = (pathlib.Path(__file__).resolve().parent.parent / 'src/core/priv.inc').read_text()
P = {m.group(1): int(m.group(2), 16) for m in re.finditer(r'^([A-Z][A-Z0-9_]*)\s+equ\s+0x([0-9A-Fa-f]+)', _src, re.M)}
PRIV_KB = int(re.search(r'^PRIV_KB\s+equ\s+(\d+)', _src, re.M).group(1))
PRIV_SEG = PRIV_KB * 64
PRIV_PHYS = PRIV_SEG * 16
def PH(name):
    return PRIV_PHYS + P[name]

# ---------------------------------------------------------------------------------------------------------------------------------------------------------
# M15 PRIV-MAP (D70 class 1: tests and records only; src/core/priv.inc is NOT touched).  The scratch zone 200h-3FFh of the private block is "zero, reserved" in
# priv.inc and the F2a parser (tests/test_m9d.py) does not see fields declared elsewhere.  A field that lives there is declared HERE, in this one ledger, with its
# owner and size, and tests/test_m15_priv.py checks the ledger against the source (both directions) and against the runtime fields parsed above.
SCRATCH_ZONE = (0x200, 0x3FF)                 # inclusive, offsets from PRIV_SEG:0000
# name -> (offset, size in bytes, owner, source file that must carry `NAME equ 0x...`)
SCRATCH_DECL = {
    'B3_TBL':  (0x200, 0x30,  'M15 B3 nmi_scan: the 87h descriptor table', 'src/core/m9b.asm'),
    'B3_NMIF': (0x230, 1,     'M15 B3: NMI_FLG as found',                   'src/core/m9b.asm'),
    'B3_M70':  (0x231, 1,     'M15 B3: nmi_report left port 70h at BCh',     'src/core/m9b.asm'),
    'B3_SPK':  (0x232, 1,     'M15 B3: port 61h speaker bits as found',      'src/core/m9b.asm'),
    'B3_NB':   (0x234, 2,     'M15 B3: extended blocks to read (word)',      'src/core/m9b.asm'),
    'B3_BUF':  (0x240, 0x100, 'M15 B3: 256-byte destination of the 87h pieces (to 33Fh)', 'src/core/m9b.asm'),
}
# equ lines whose value lies in 200h-3FFh but which are NOT private-block offsets (I/O ports and the like); each needs a reason, and the test needs the line to exist
SCRATCH_NOT_PRIVATE = {'M3A_ATA_ALTSTAT': 'ATA alternate-status port 3F6h (src/storage/ata.inc)',
                       'POST_SP': 'POST stack pointer 0200h in segment 0000h (src/core/ivt.asm), not the private block'}
_EQU_RE = re.compile(r'^\s*([A-Za-z_][A-Za-z0-9_]*)\s+equ\s+0x([0-9A-Fa-f]+)\b', re.M)

def scratch_problems(decl=None, zone=SCRATCH_ZONE, runtime=None):
    """the ledger on its own: every field inside the zone, no two fields overlapping, none overlapping a runtime field (offsets below the zone, parsed from priv.inc).
    -> list of problem strings (empty = consistent)."""
    decl = SCRATCH_DECL if decl is None else decl
    runtime = {k: v for k, v in P.items() if not k.startswith(('PRIV_', 'TRC_'))} if runtime is None else runtime
    out = []
    spans = sorted((o, o + s - 1, n) for n, (o, s, *_r) in decl.items())
    for lo, hi, n in spans:
        if lo < zone[0] or hi > zone[1]: out.append('%s %03Xh-%03Xh outside the scratch zone %03Xh-%03Xh' % (n, lo, hi, zone[0], zone[1]))
    for (alo, ahi, an), (blo, bhi, bn) in zip(spans, spans[1:]):
        if blo <= ahi: out.append('%s %03Xh-%03Xh overlaps %s %03Xh-%03Xh' % (an, alo, ahi, bn, blo, bhi))
    for n, v in runtime.items():
        if v >= zone[0] and v <= zone[1]: out.append('priv.inc field %s at %03Xh lies inside the scratch zone' % (n, v))
    return out

def scratch_source_problems(decl=None, texts=None, root=None):
    """ledger against the source, both ways: (1) every declared field has `NAME equ 0xOFF` in its file with the declared offset; (2) no other `equ 0x2xx/0x3xx` offset in
    src/** lies in the zone unless it is in SCRATCH_NOT_PRIVATE.  texts = {relative path: text} replaces reading the tree (RED fixtures).  -> (problems, n_equ_in_zone)"""
    decl = SCRATCH_DECL if decl is None else decl
    root = pathlib.Path(__file__).resolve().parent.parent if root is None else root
    if texts is None:
        texts = {p.relative_to(root).as_posix(): p.read_text(errors='replace') for p in sorted((root / 'src').rglob('*')) if p.suffix.lower() in ('.asm', '.inc')}
    out, seen = [], {}
    for rel, t in texts.items():
        for m in _EQU_RE.finditer(t):
            v = int(m.group(2), 16)
            if SCRATCH_ZONE[0] <= v <= SCRATCH_ZONE[1]: seen[(rel, m.group(1))] = v
    for n, (o, s, _own, rel) in decl.items():
        if (rel, n) not in seen: out.append('declared %s has no `equ 0x%X` in %s' % (n, o, rel))
        elif seen[(rel, n)] != o: out.append('declared %s at %03Xh but %s says %03Xh' % (n, o, rel, seen[(rel, n)]))
    for (rel, n), v in sorted(seen.items()):
        if n not in decl and n not in SCRATCH_NOT_PRIVATE: out.append('UNDECLARED equ %s = %03Xh in %s lies in the scratch zone (declare it in tests/priv.py SCRATCH_DECL or, if it is not a private offset, in SCRATCH_NOT_PRIVATE)' % (n, v, rel))
    return out, len(seen)

# Atlas CMOS ledger: the 8 bytes 38h-3Fh of the PB686 RTC that Atlas owns (src/core/cmos.asm header, docs/M11b.md).  byte -> list of (bit mask, owner, meaning).  A byte's
# claims must not overlap in bits; 3Eh/3Fh are the checksum of 38h-3Dh.
CMOS_RANGE = (0x38, 0x3F)
CMOS_LEDGER = {
    0x38: [(0xFF, 'cmos.asm', 'signature A2h (the range is ours only with it)')],
    0x39: [(0xFF, 'svc.asm INT 19h / Setup', 'boot order: 0 C: then A:, 1 A: then C:, 2 C: only')],
    0x3A: [(0xFF, 'memtest.asm / Setup', 'RAM test mode: 0 Quick, 1 Thorough')],
    0x3B: [(0x01, 'cmos.asm 842 / Setup', 'NUM LOCK at boot'),
           (0x02, 'post.asm post_beep / Setup', 'M17 B2-16: no beep after POST (1 = Off; 0 = beep, so existing CMOS beeps)')],
    0x3C: [(0xFF, 'serial.asm / m9b.asm nmi_report', 'serial mirror rate: 0..4 baud steps, 5 = mirror off')],
    0x3D: [(0x01, 'cmos.asm def_rel / serial.asm', 'ROM monitor Off (1 = Off)'),
           (0x02, 'serial.asm', 'INT 10h console redirected to COM1 (CON_RED)'),
           (0x0C, 'svc.asm / eltorito.inc', 'CD-ROM boot position bits 3-2'),
           (0x30, 'svc.asm / eltorito.inc', 'Zip boot position bits 5-4'),
           (0x40, 'floppy.inc A12', 'floppy seek at boot'),
           (0x80, 'm9b.asm B2', 'RAM parity check On')],
    0x3E: [(0xFF, 'cmos.asm', 'checksum high byte over 38h-3Dh')],
    0x3F: [(0xFF, 'cmos.asm', 'checksum low byte over 38h-3Dh')],
}
def cmos_problems(ledger=None, rng=CMOS_RANGE):
    ledger = CMOS_LEDGER if ledger is None else ledger
    out = []
    for b in range(rng[0], rng[1] + 1):
        if b not in ledger: out.append('CMOS %02Xh is in the Atlas range and has no ledger entry' % b)
    for b, claims in sorted(ledger.items()):
        if b < rng[0] or b > rng[1]: out.append('CMOS %02Xh is outside the Atlas range %02Xh-%02Xh' % (b, rng[0], rng[1]))
        used = 0
        for mask, owner, what in claims:
            if used & mask: out.append('CMOS %02Xh: %s claims bits %02Xh already taken (%02Xh)' % (b, owner, mask, used & mask))
            used |= mask
    return out
