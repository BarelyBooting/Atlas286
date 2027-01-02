# SPDX-License-Identifier: MIT
"""M9d2: the private-block offsets of src/core/priv.inc, parsed (so tests never hardcode them). P['NAME'] = offset in the private block (PRIV_SEG:offset);
PH(name) = physical address (PRIV_PHYS + offset). PRIV_KB / PRIV_SEG / PRIV_PHYS are parsed from the same file. Since M9d2 nothing private is in the BDA (D18)."""
import os, re, pathlib
_src = (pathlib.Path(__file__).resolve().parent.parent / 'src/core/priv.inc').read_text()
P = {m.group(1): int(m.group(2), 16) for m in re.finditer(r'^([A-Z][A-Z0-9_]*)\s+equ\s+0x([0-9A-Fa-f]+)', _src, re.M)}
PRIV_KB = int(re.search(r'^PRIV_KB\s+equ\s+(\d+)', _src, re.M).group(1))
# v0.95: TEST_BASE_KB=256 (320 ... 640) in the environment runs a suite on a machine with that much base memory: harness.Machine takes the RAM above it away and
# the block's address below follows. For the suites of boards whose block is found at run time; a suite that has 639 or 9FC0h of its own shows it by failing.
BASE_KB = int(os.environ.get('TEST_BASE_KB') or PRIV_KB + 1)
if BASE_KB not in range(256, 641, 64): raise SystemExit('TEST_BASE_KB=%d is not a 64 KB step from 256 to 640' % BASE_KB)
PRIV_KB = BASE_KB - 1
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
    'BS_SAV':  (0x340, 80,    '0.96 bs_ask: the 40 screen cells under its question', 'src/storage/bswarn.inc'),
    'B3_TBL':  (0x200, 0x30,  'M15 B3 nmi_scan: the 87h descriptor table', 'src/core/m9b.asm'),
    'B3_NMIF': (0x230, 1,     'M15 B3: NMI_FLG as found',                   'src/core/m9b.asm'),
    'B3_M70':  (0x231, 1,     'M15 B3: nmi_report left port 70h at BCh',     'src/core/m9b.asm'),
    'B3_SPK':  (0x232, 1,     'M15 B3: port 61h speaker bits as found',      'src/core/m9b.asm'),
    'B3_NB':   (0x234, 2,     'M15 B3: extended blocks to read (word)',      'src/core/m9b.asm'),
    'B3_BUF':  (0x240, 0x100, 'M15 B3: 256-byte destination of the 87h pieces (to 33Fh)', 'src/core/m9b.asm'),
}
# equ lines whose value lies in 200h-3FFh but which are NOT private-block offsets (I/O ports and the like); each needs a reason, and the test needs the line to exist
SCRATCH_NOT_PRIVATE = {'NSZ_LO': 'low memory 0300h in segment 0000h, used while the NEAT code sizes the banks (src/chipset/neat/neat.asm), not the private block',
                       'M3A_ATA_STAT': 'ATA alternate-status port 3F6h (src/storage/ata.inc)',
                       'M3A_ATA_ALTSTAT': 'the same port, for writes (src/storage/ata.inc)',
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
    0x38: [(0xE7, 'cmos.asm', 'signature A2h, or A3h from a development build (the range is ours only with it)'),
           (0x10, 'set97_post / Setup', '0.96: drive write cache Off (0 = the drive\'s default, as every older save has it)'),
           (0x08, 'setup.asm post_setup_hook / Setup', '0.96: pause on the start-up report (0 = no)')],
    0x39: [(0xFF, 'svc.asm INT 19h / Setup', 'boot order: 0 C: then A:, 1 A: then C:, 2 C: only')],
    0x3A: [(0xFF, 'memtest.asm / Setup', 'RAM test mode: 0 Quick, 1 Thorough')],
    0x3B: [(0x01, 'cmos.asm 842 / Setup', 'NUM LOCK at boot'),
           (0x02, 'post.asm post_beep / Setup', 'M17 B2-16: no beep after POST (1 = Off; 0 = beep, so existing CMOS beeps)')],
    0x3C: [(0x07, 'serial.asm / m9b.asm nmi_report', 'serial mirror rate: 0..4 baud steps, 5 = mirror off'),
           (0x10, 'set97_kbd / Setup', '0.96: keyboard repeat Fast (0 = Normal)'),
           (0x08, 'bswarn.inc / Setup', '0.96: boot sector write warning (0 = Off)'),
           (0x20, 'int13.asm hd_unit / Setup', '0.96: no block mode (1 = Off; 0 = Auto, so existing CMOS has it)')],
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

# ---------------------------------------------------------------------------------------------------------------------------------------------------------
# M19, added 2026-11-06.  A board whose profile defines the capability that
# priv.inc turns into M19_BASEMEM (ATLAS_BASE_LOCATE, unless -DM19_NO_5170MEM) does not keep its block at the constant PRIV_SEG: priv_loc (src/core/basemem.asm)
# finds it from a code in CMOS 3Bh bits 6-4, which POST writes on every boot (top_put), and from the header priv_create writes, else it returns the zero block.
# A fixture that skips POST (a shutdown resume, a direct INT call) must therefore seed what POST leaves on such a build, and only there.  Everything below is
# read from src/core/priv.inc, src/core/basemem.asm and src/core/post.asm, never typed.
_root = pathlib.Path(__file__).resolve().parent.parent
_m19 = re.search(r'^%ifdef\s+(\w+)\s*\r?\n%ifndef\s+(\w+)\s*\r?\n%define\s+M19_BASEMEM\b', _src, re.M)
M19_CAP, M19_OFF = _m19.groups() if _m19 else (None, None)      # ('ATLAS_BASE_LOCATE', 'M19_NO_5170MEM') at the time of writing

def _defnames(defs):
    return {d[2:].split('=')[0] for d in defs if d.startswith('-D')}

def m19_basemem(board, defs=()):
    """True when the build of `board` with `defs` has M19_BASEMEM: the board's profile.inc defines M19_CAP (a %define line that is not a comment) or defs
    give it, and defs do not give M19_OFF.  Read from the profile and priv.inc, not from the image, so a suite can check the image against it."""
    if not M19_CAP:
        return False
    if not (_root / 'boards' / board / 'profile.inc').is_file():
        return False
    return M19_CAP in m19_names(board, defs) and M19_OFF not in _defnames(defs)      # v0.95: the pb686 and 86box-neat profiles define it unless M19_NO_LOWMEM

def m19_names(board, defs=()):
    """the M19_* names a build of `board` with `defs` has: `defs`, the profile's %defines, and what the first part of priv.inc (up to the first %macro PV)
    makes of them.  Only %ifdef / %ifndef / %elifdef / %else / %endif / %define are followed, which is all those files use."""
    have = _defnames(defs)
    for text in ((_root / 'boards' / board / 'profile.inc').read_text(errors='replace'), _src[:_src.index('%macro PV 1+')]):
        for ln, _on in _active(text, have):
            mm = re.match(r'\s*%define\s+(\w+)', ln)
            if mm: have.add(mm.group(1))
    return have

def _active(text, have):
    """the lines of `text` that a build with the names in `have` assembles (`have` may grow while the lines are taken)"""
    st = []                                  # [this branch taken, any branch taken so far, the enclosing state]
    for ln in text.splitlines():
        mm = re.match(r'\s*%(ifdef|ifndef|elifdef|elifndef|ifidn|if|elif|else|endif)\b\s*(\w*)', ln)
        if not mm:
            if all(s[0] for s in st): yield ln, True
            continue
        k, n = mm.groups()
        hit = (n in have) if k in ('ifdef', 'elifdef') else (n not in have) if k in ('ifndef', 'elifndef') else False
        if k in ('ifdef', 'ifndef', 'if', 'ifidn'): st.append([hit, hit])
        elif k == 'endif': st.pop()
        else:
            hit = (hit or k == 'else') and not st[-1][1]
            st[-1] = [hit, st[-1][1] or hit]

def m19_topcode(board, defs=()):
    """v0.95: True when the build writes the top's code into CMOS 3Bh bits 6-4 on every boot (M19_TOPCODE); the pb686 and the 86box-neat do not"""
    return m19_basemem(board, defs) and 'M19_TOPCODE' in m19_names(board, defs)

def m19_labels(board=None, defs=()):
    """the top-level labels of src/core/basemem.asm (priv_loc, priv_ds, priv_null and so on): an image built with M19_BASEMEM has the ones its switches leave
    in (give board and defs), any other image none of them (no board: all of the file's)"""
    t = (_root / 'src/core/basemem.asm').read_text(errors='replace')
    if board is not None:
        have = m19_names(board, defs) | {'M19_BASEMEM'}
        t = '\n'.join(ln for ln, _on in _active(t, have))
    return re.findall(r'^([A-Za-z_]\w*):', t, re.M)

def m19_lookup():
    """priv_loc's lookup, read from its source: -> dict(index = the CMOS index it reads (its `mov al, 0xNN` less the NMI bit 80h), mask = its `and al, 0xNN`
    (the code bits), base = its `add ax, 0xNNNN` (the segment of code 0), shift = the lowest bit of the mask).  The segment of code c is
    base + ((c << shift) << 8): priv_loc moves the masked byte into AH and clears AL."""
    t = (_root / 'src/core/basemem.asm').read_text(errors='replace')
    body = t[t.index('\npriv_loc:'):t.index('\npriv_ds:')]
    mask = int(re.search(r'^\s+and\s+al,\s*0x([0-9A-Fa-f]{2})\b', body, re.M).group(1), 16)
    # F-5170-PRIVLOC (2026-11-07): once the run-time locator reads the RAM home, the CMOS read is POST's priv_home (read once); the index is read there
    src = body if re.search(r'^\s+out\s+0x70\b', body, re.M) or '\npriv_home:' not in t else t[t.index('\npriv_home:'):]
    # the index has the NMI bit 80h set; without that test the 0Dh of a RED fixture in priv_loc was taken for it (fixed 2026-12-28)
    return dict(index=int(re.search(r'^\s+mov\s+al,\s*0x([89A-Fa-f][0-9A-Fa-f])\b', src, re.M).group(1), 16) & 0x7F, mask=mask,
                base=int(re.search(r'^\s+add\s+ax,\s*0x([0-9A-Fa-f]{4})\b', body, re.M).group(1), 16), shift=(mask & -mask).bit_length() - 1)

def m19_home():
    """F-5170-PRIVLOC (2026-11-07): the linear address of the RAM home, the byte in which POST keeps the code priv_loc reads at run time
    (`PRIV_HOME equ 0xNN` in src/core/priv.inc, an offset in segment 40h), or None when the source has none (the locator then reads CMOS at run time)"""
    mm = re.search(r'^PRIV_HOME\s+equ\s+0x([0-9A-Fa-f]+)', _src, re.M)
    return 0x400 + int(mm.group(1), 16) if mm else None

def m19_put_code(m, code, lk=None):
    """put `code` where the locator of this source reads it: CMOS bits `mask` of `index` (the other bits kept, the Atlas range checksum recomputed only if it
    was right before, as top_put does) and, when the source has a RAM home, the home byte (the code at the same bit position).  Valid for both designs."""
    lk = lk or m19_lookup()
    c = m.cmos
    was_ok = (c[0x3E] << 8 | c[0x3F]) == sum(c[0x38:0x3E]) & 0xFFFF
    c[lk['index']] = (c[lk['index']] & ~lk['mask'] & 0xFF) | ((code << lk['shift']) & lk['mask'])
    if was_ok:
        s = sum(c[0x38:0x3E]); c[0x3E], c[0x3F] = s >> 8 & 255, s & 255
    h = m19_home()
    if h is not None:
        m.uc.mem_write(h, bytes([(code << lk['shift']) & lk['mask']]))

def m19_seg(code, lk=None):
    """the block segment priv_loc derives from `code`"""
    lk = lk or m19_lookup()
    return (lk['base'] + ((code << lk['shift']) << 8)) & 0xFFFF

def m19_code(seg, lk=None):
    """the code priv_loc turns into block segment `seg`; ValueError when no legal code does (code 0 means not written)"""
    lk = lk or m19_lookup()
    for c in range(1, (lk['mask'] >> lk['shift']) + 1):
        if m19_seg(c, lk) == seg:
            return c
    raise ValueError('no code of priv_loc gives segment %04X' % seg)

def m19_header():
    """the bytes priv_create (src/core/post.asm) writes at the start of the block, from its `mov word [es:N], value` lines, PRIV_SIG_* from priv.inc"""
    t = (_root / 'src/core/post.asm').read_text(errors='replace')
    body = t[t.index('\npriv_create:'):]
    body = body[:body.index('\n        ret')]
    out = {}
    for mm in re.finditer(r'^\s+mov\s+word\s+\[es:(\w+)\],\s*([^;\r\n]+)', body, re.M):
        expr = re.sub(r'\b(PRIV_SIG_LO|PRIV_SIG_HI)\b', lambda x: str(P[x.group(1)]), mm.group(2).strip())
        if not re.fullmatch(r'[0-9A-Fa-fx~&|()+\- ]+', expr):
            raise ValueError('priv_create: cannot read %r' % mm.group(2))
        out[int(mm.group(1), 0)] = eval(expr) & 0xFFFF
    if not out or sorted(out) != list(range(0, 2 * len(out), 2)):
        raise ValueError('priv_create: the header words are not contiguous from offset 0: %r' % out)
    return b''.join(out[k].to_bytes(2, 'little') for k in sorted(out))

def m19_seed(m, seg=PRIV_SEG):
    """Seed into machine m what a full POST leaves for priv_loc on a build with M19_BASEMEM, for the block at `seg` (default PRIV_SEG: a 640 KB machine):
    the code in CMOS bits `mask` of `index` (the other bits kept), the Atlas range checksum 3Eh/3Fh over 38h-3Dh recomputed only if it was right before
    (top_put's rule), and priv_create's header at the block.  -> (code, header).  The caller decides that the build has M19_BASEMEM (m19_basemem)."""
    lk = m19_lookup(); code = m19_code(seg, lk); hdr = m19_header()
    m19_put_code(m, code, lk)            # 2026-11-07 (F-5170-PRIVLOC): CMOS, and the RAM home when the source has one
    m.uc.mem_write(seg * 16, hdr)
    return code, hdr
