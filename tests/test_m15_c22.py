# SPDX-License-Identifier: MIT
"""M15 C22: full CMOS ownership on a foreign-CMOS board (switch M15_NO_C22; M15Q-08 YES, D79; contract docs/M15-GROUP-CONTRACTS-2026-10-13.md section 6).
Unicorn (U).  Usage: python tests/test_m15_c22.py [W K X I D F B Z]      (default: every group)
                     python tests/test_m15_c22.py --table             (prints the per-byte table that docs/ATLAS286-DESIGN-2026-10-09.md section 4 carries, from the pb686 image)

The ownership model is NOT typed here: the owned set is test_m11b.OWNED_FOREIGN (D38, proved by O1-O6 there) plus CMOS 34h bit 0 (D77 (a), D78 (4): the A1 speed field);
the observation is the mask table the pb686 image carries (symbol c22_own, one byte per CMOS register from 0Eh) and what the image does to a modelled CMOS.
  W  C22-R1/R2 (edge cases 20, 21): every path that writes CMOS (POST valid, POST bad checksum, POST RTC lost power, Setup Load defaults + save, a floppy edit + save, a speed
     edit + save, a boot-order edit + save) with EVERY bit Atlas does not own changed in CMOS under it (at cmos_commit entry): no OUT 71h to a register with no owned bit,
     and every bit that differs between CMOS at commit entry and CMOS at the end is an owned bit.  RED -DBUG_COMMIT_FOREIGN, -DBUG_M15_U_34WHOLE, -DBUG_M15_U_FULLCOMMIT
  K  C22-R3 (edge case 22): after each of those paths both checksums are right for the bytes AS THEY ARE in CMOS (the foreign bytes changed under the save included).
     RED -DBUG_M15_C22_NOREFRESH (the sum takes the stale shadow copy of a foreign byte), -DBUG_M15_C22_SUMDOM (the sum runs one byte past its domain)
  X  C22-R4 (edge case 24): a 64-byte RTC model that wraps 40h-7Fh onto 00h-3Fh: POST and a Setup save never send an index above 3Fh, and 00h-0Dh are never written by
     cmos_commit.  RED -DBUG_CMOS_HIIDX
  I  C22-R5 (edge case 25): the commit stopped after each of its writes in turn: while a checksum domain still holds its old bytes, its checksum is still good (the old
     settings survive), and a state that is neither the old nor the new one is never accepted by the POST check.  RED -DBUG_M15_C22_SUMFIRST (checksums written first)
  D  C22-R6: the mask table in the image = the table in docs/ATLAS286-DESIGN-2026-10-09.md section 4 = the D38 model above.  RED -DBUG_COMMIT_FOREIGN (one mask changed in
     source only: 12h)
  F  C22-R7 (edge case 27): every fallback image (each -DM15_NO_* of src/, derived) POSTs on a CMOS written by a FULL Setup save with no checksum complaint and keeps the
     saved settings.  RED: a FULL whose save leaves the checksums stale (-DBUG_NOSUM) must be refused by every fallback
  B  a board directory that declares no CMOS profile (neither ATLAS_FOREIGN_CMOS nor ATLAS_OWN_CMOS), or both, does not build.  RED -DBUG_M15_C22_NOPROFILE / -DATLAS_OWN_CMOS on pb686
  Z  the 86box-neat image (ATLAS_OWN_CMOS: every byte Atlas's) is byte-identical with and without -DM15_NO_C22; control: the pb686 images differ"""
import sys, os, re, pathlib, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, 'tests'); sys.path.insert(0, 'tools')
from harness import *
from priv import PH
import test_setup as TS
from setupnav import SetupNav
from test_m11b import OWNED_FOREIGN

DOC = ROOT / 'docs/ATLAS286-DESIGN-2026-10-09.md'
FIRST = 0x0E                                  # the table starts at 0Eh; 00h-0Dh are the RTC's (never in cmos_commit)
REGS = range(FIRST, 0x40)
SUMS = (0x2E, 0x2F, 0x3E, 0x3F)

tally = collections.Counter()
CNR = []      # RC1: parts that could not run (the private design document)
KIND = ['good']
def check(name, ok, msg=''):
    ok = bool(ok)
    if KIND[0] == 'good':
        tally['PASS' if ok else 'FAIL'] += 1
        print('PASS' if ok else 'FAIL', name, '|', str(msg)[:400])
    else:
        print('     (%s) %s' % ('holds' if ok else 'fails', name), '|', str(msg)[:300])
    return ok

BUILDS = {}
def B(defs=(), board='pb686'):
    k = (tuple(defs), board)
    if k not in BUILDS:
        BUILDS[k] = build(('-DM17_NO_S2MARK',) + tuple(defs), board=board)      # M17 S2 (D128): after a development save 38h is A3h, an M17 expectation that tests/test_m17_s2.py owns; this suite keeps the M16 configuration of S2 (D124) (K1, I1)
    return BUILDS[k]

def model_mask(r, a1=True):
    """D38 + its two amendments: FFh for an owned byte, 01h for 34h (the speed bit, an A1 build only), 00h otherwise"""
    if r in OWNED_FOREIGN: return 0xFF
    if r == 0x34 and a1: return 0x01
    return 0x00

def image_masks(img, syms):
    """the c22_own table of the image -> {reg: mask}; None when the image has no table (the narrow C2.2 of L0)"""
    if 'c22_own' not in syms: return None
    o = syms['c22_own']
    return {r: img[o + r - FIRST] for r in REGS}

def fixture():
    """a stock-Phoenix-looking CMOS: every register 0Eh-37h a distinct non-default value, Atlas range valid, RTC powered, both sums right; 34h bit 0 clear (slow)"""
    c = cmos_default()
    for r in [0x0E] + list(range(0x10, 0x38)): c[r] = ((0x6B ^ (r * 7)) | 0x11) & 0xFF
    c[0x10] = 0x22; c[0x14] = 0x41; c[0x15], c[0x16] = 0x80, 0x02; c[0x17], c[0x18] = 0x00, 0x08; c[0x30], c[0x31] = 0x00, 0x08; c[0x32] = 0x20
    c[0x34] = 0xA4
    c[0x38], c[0x39], c[0x3A], c[0x3B], c[0x3C], c[0x3D] = 0xA2, 0, 1, 1, 2, 0x5A
    fix_sums(c)
    return c

def under(c, mask):
    """what the board BIOS does to CMOS while Atlas's save runs: every bit with no owner bit in `mask` gets a new value (assignment, so a second commit call changes nothing more)"""
    for r in REGS:
        keep = mask(r)
        if keep != 0xFF and r != 0x0F:
            c[r] = (c[r] & keep) | (((c[r] ^ 0x5C) + r) & 0xFF & ~keep)

SPEED = [TS.TAB, TS.DN, TS.DN, TS.DN]
PATHS = (('POST valid CMOS', 'post', None),
         ('POST bad checksum', 'post', 'badsum'),
         ('POST RTC lost power', 'post', 'lost'),
         ('Setup Load defaults + save', 'setup', SetupNav().keys('Restore all defaults') + [TS.ENT, TS.KY] + TS.SAVE),
         ('Setup floppy A edit + save', 'setup', SetupNav().keys('Floppy A: drive type') + [TS.RT] + TS.SAVE),
         ('Setup speed edit + save', 'setup', SPEED + [TS.RT] + TS.SAVE),
         ('Setup boot order edit + save', 'setup', [TS.TAB, TS.RT] + TS.SAVE))

def run_path(Bd, c, kind, arg, at_commit=None, cmos=None):
    """-> machine.  at_commit(m) runs at every cmos_commit entry"""
    img, syms = Bd
    if kind == 'post':
        if arg == 'badsum': c[0x2F] ^= 0xFF
        if arg == 'lost': c[0x0D] = 0
        m = Machine(img, syms, c, ram_kb=640); m.add_card(0x3D4)
        if at_commit: m.uc.hook_add(UC_HOOK_CODE, lambda uc, a, sz, ud: at_commit(m), begin=0xF0000 + syms['cmos_commit'], end=0xF0000 + syms['cmos_commit'])
        m.boot(0xF0000 + syms['post_setup_hook'], max_insn=40_000_000)
    else:
        m = TS.setup_machine(img, syms, c, arg)
        if at_commit: m.uc.hook_add(UC_HOOK_CODE, lambda uc, a, sz, ud: at_commit(m), begin=0xF0000 + syms['cmos_commit'], end=0xF0000 + syms['cmos_commit'])
        m.call('setup_main')
    return m

def a1_of(defs): return '-DM15_NO_A1' not in defs

# ============================================================================================ W and K
def group_WK(defs=(), tag='C22'):
    res = {}
    def ck(n, ok, msg=''): res[n] = bool(ok); check('%s [%s] %s' % (n, tag, DESC[n]), ok, msg)
    Bd = B(defs)
    mask = lambda r: model_mask(r, a1_of(defs))
    trap, stray, sums, ch, wrote = {}, {}, {}, {}, {}
    for name, kind, arg in PATHS:
        c = fixture()
        snap = {}
        def at_commit(m, snap=snap):
            under(m.cmos, mask)
            if 'entry' not in snap: snap['entry'], snap['w0'] = bytearray(m.cmos), len(m.cmos_writes)
        m = run_path(Bd, c, kind, arg, at_commit)
        if 'entry' not in snap:
            trap[name] = ['commit never ran']; continue
        e, f = snap['entry'], m.cmos
        w = m.cmos_writes[snap['w0']:]
        trap[name] = sorted({'%02X' % r for r, v in w if FIRST <= r < 0x40 and mask(r) == 0})
        stray[name] = ['%02X:%02X' % (r, (e[r] ^ f[r]) & ~mask(r) & 0xFF) for r in REGS if (e[r] ^ f[r]) & ~mask(r) & 0xFF and r not in SUMS]
        ch[name] = ['%02X' % r for r in REGS if e[r] != f[r]]
        wrote[name] = len(w)
        sums[name] = sums_ok(f) and f[0x38] == 0xA2
    ck('W1', not any(trap.values()), 'writes to registers with no owned bit, per path: %s' % ({k: v for k, v in trap.items() if v} or 'none'))
    ck('W2', not any(stray.values()) and all(wrote.values()), 'not-owned bits changed between commit entry and the end (reg:bits), per path: %s; registers written per path %s' % ({k: v for k, v in stray.items() if v} or 'none', wrote))
    ck('W3', all(ch[n] for n in ('Setup floppy A edit + save', 'Setup speed edit + save', 'Setup boot order edit + save')), 'control: the edits did change CMOS: %s' % {k: v for k, v in ch.items() if k.startswith('Setup')})
    ck('K1', all(sums.values()) and len(sums) == len(PATHS), 'both checksums right for CMOS as it is, per path: %s' % sums)
    return res

# ============================================================================================ X
class Wrap64:
    """a 64-byte RTC: indices 40h-7Fh land on 00h-3Fh"""
    def __init__(s, c): s.b = bytearray(c[:64]); s.hi = []
    def __getitem__(s, i): return s.b[i & 0x3F]
    def __setitem__(s, i, v):
        if i >= 0x40: s.hi.append(i)
        s.b[i & 0x3F] = v
    def __len__(s): return 128
    def __iter__(s): return iter(s.b[i & 0x3F] for i in range(128))

def group_X(defs=(), tag='C22'):
    res = {}
    def ck(n, ok, msg=''): res[n] = bool(ok); check('%s [%s] %s' % (n, tag, DESC[n]), ok, msg)
    Bd = B(defs)
    det, ok = {}, True
    for name, kind, arg in (PATHS[0], PATHS[1], PATHS[4], PATHS[6]):
        w = Wrap64(fixture())
        snap = {}
        def at_commit(m, snap=snap):
            if 'w0' not in snap: snap['w0'] = len(m.cmos_writes)
        if kind == 'post':
            if arg == 'badsum': w.b[0x2F] ^= 0xFF
        m = run_path(Bd, w, kind, None if kind == 'post' else arg, at_commit)
        low = sorted({'%02X' % r for r, v in m.cmos_writes[snap.get('w0', 0):] if (r & 0x3F) < FIRST})
        det[name] = (['%02X' % i for i in w.hi], low)
        ok &= not w.hi and not low and 'w0' in snap
    ck('X1', ok, 'per path: (indices >= 40h sent, RTC registers 00h-0Dh written by the commit): %s' % det)
    return res

# ============================================================================================ I
def group_I(defs=(), tag='C22'):
    res = {}
    def ck(n, ok, msg=''): res[n] = bool(ok); check('%s [%s] %s' % (n, tag, DESC[n]), ok, msg)
    Bd = B(defs)
    snap = {}
    def at_commit(m):
        if 'entry' not in snap: snap['entry'], snap['w0'] = bytearray(m.cmos), len(m.cmos_writes)
    m = run_path(Bd, fixture(), 'setup', SetupNav().keys('Floppy A: drive type') + [TS.RT, TS.TAB, TS.RT] + TS.SAVE, at_commit)
    e, w = snap['entry'], m.cmos_writes[snap['w0']:]
    final = bytearray(e)
    for r, v in w: final[r] = v
    doms = (('10h-2Dh', range(0x10, 0x2E), 0x2E, False), ('38h-3Dh', range(0x38, 0x3E), 0x3E, True))
    def good(c, d):
        rng, at, sig = d[1], d[2], d[3]
        return (c[at] << 8 | c[at + 1]) == sum(c[r] for r in rng) & 0xFFFF and (not sig or c[0x38] == 0xA2)
    bad, s = [], bytearray(e)
    for k in range(len(w) + 1):
        if k: s[w[k - 1][0]] = w[k - 1][1]
        for d in doms:
            old = all(s[r] == e[r] for r in d[1]); new = all(s[r] == final[r] for r in d[1])
            if old and not good(s, d) and not (new and good(s, d)):
                bad.append('after write %d: %s old bytes, checksum no longer good' % (k, d[0]))
            if not old and not new and good(s, d):
                bad.append('after write %d: %s mixed, checksum accepted' % (k, d[0]))
    moved = [d[0] for d in doms if any(e[r] != final[r] for r in d[1])]
    ck('I1', not bad and len(moved) == 2 and all(good(final, d) for d in doms), 'domains changed by the save: %s; %d writes; violations: %s' % (moved, len(w), bad[:4] or 'none'))
    return res

# ============================================================================================ D
def doc_rows(text):
    """the C22 table of the design document -> {reg: (owned, preserve)}"""
    out = {}
    sec = text.split('#### C22 per-byte table', 1)
    if len(sec) < 2: return out
    lines = sec[1].splitlines()
    i = next((k for k, l in enumerate(lines) if l.startswith('|')), len(lines))
    while i < len(lines) and lines[i].startswith('|'):
        line = lines[i]; i += 1
        m = re.match(r'\|\s*([0-9A-F]{2})h(?:-([0-9A-F]{2})h)?\s*\|\s*([0-9A-F]{2})h\s*\|\s*([0-9A-F]{2})h\s*\|', line)
        if m:
            a = int(m.group(1), 16); b = int(m.group(2) or m.group(1), 16)
            for r in range(a, b + 1): out[r] = (int(m.group(3), 16), int(m.group(4), 16))
    return out

def group_D(defs=(), tag='C22', text=None):
    res = {}
    def ck(n, ok, msg=''): res[n] = bool(ok); check('%s [%s] %s' % (n, tag, DESC[n]), ok, msg)
    img, syms = B(defs)
    im = image_masks(img, syms)
    if text is None and not DOC.exists():      # RC1 (2026-12-14): the design document is not in the public repository
        doc = None
    else:
        doc = doc_rows(DOC.read_text(encoding='utf-8') if text is None else text)
    model = {r: model_mask(r, a1_of(defs)) for r in REGS}
    if im is None:
        ck('D1', False, 'the image has no c22_own table'); return res
    d_img = ['%02X: image %02X model %02X' % (r, im[r], model[r]) for r in REGS if im[r] != model[r]]
    if doc is None:
        ck('D1', not d_img, 'image vs D38 model: %s; the design-document comparison could not run (document not in this tree)' % (d_img or 'equal'))
        return res
    d_doc = ['%02X: doc %s image %02X' % (r, doc.get(r), im[r]) for r in REGS if doc.get(r) != (im[r], ~im[r] & 0xFF)]
    ck('D1', not d_img and not d_doc and len(doc) == len(REGS), 'image vs D38 model: %s; doc vs image (owned, preserve = NOT owned): %s; %d doc rows' % (d_img or 'equal', d_doc[:4] or 'equal', len(doc)))
    return res

def table_md(img, syms):
    im = image_masks(img, syms)
    rows = ['| CMOS byte | owned mask | preserve mask |', '|---|---|---|']
    grp = []
    for r in REGS:
        if grp and grp[-1][2] == im[r] and grp[-1][1] == r - 1: grp[-1][1] = r
        else: grp.append([r, r, im[r]])
    for a, b, v in grp:
        rows.append('| %s | %02Xh | %02Xh |' % ('%02Xh' % a if a == b else '%02Xh-%02Xh' % (a, b), v, ~v & 0xFF))
    return '\n'.join(rows)

# ============================================================================================ F
def fallbacks():
    txt = ''.join(p.read_text(errors='replace') for p in pathlib.Path(ROOT, 'src').rglob('*') if p.suffix in ('.asm', '.inc'))
    return sorted(set(re.findall(r'\b(M15_NO_[A-Z0-9]+)\b', txt)))

def group_F(full_defs=(), tag='C22'):
    res = {}
    def ck(n, ok, msg=''): res[n] = bool(ok); check('%s [%s] %s' % (n, tag, DESC[n]), ok, msg)
    fb = fallbacks()
    if not fb:
        ck('F1', False, 'REFUSED: no M15_NO_* switch in src/ (an empty population is a refusal)'); return res
    c = fixture()
    run_path(B(full_defs), c, 'setup', [TS.TAB, TS.RT, TS.DN, TS.DN, TS.DN, TS.RT] + TS.SAVE)   # boot order and speed edited and saved by FULL
    saved = bytearray(c)
    det, ok = {}, True
    for sw in fb:
        img, syms = B(('-D' + sw,))
        cc = bytearray(saved)
        m = Machine(img, syms, cc, ram_kb=640); m.add_card(0x3D4); m.boot(0xF0000 + syms['post_setup_hook'], max_insn=40_000_000)
        st = m.mem(PH('CMOS_ST'), 1)[0]
        kept = cc[0x39] == saved[0x39] and cc[0x34] & 1 == saved[0x34] & 1
        det[sw] = 'CMOS_ST=%02X 39h %02X->%02X 34h %02X->%02X' % (st, saved[0x39], cc[0x39], saved[0x34], cc[0x34])
        ok &= st == 0 and kept
    ck('F1', ok and saved[0x39] != fixture()[0x39], 'FULL saved 34h=%02X 39h=%02X; per fallback: %s' % (saved[0x34], saved[0x39], det))
    return res

# ============================================================================================ B and Z
def builds_ok(defs, board):
    try:
        build(tuple(defs), board=board); return True, ''
    except SystemExit as e:
        return False, ' '.join(l for l in str(e).splitlines() if 'error' in l.lower())[:200]

def group_B(tag='C22'):
    res = {}
    def ck(n, ok, msg=''): res[n] = bool(ok); check('%s [%s] %s' % (n, tag, DESC[n]), ok, msg)
    det, ok = [], True
    for defs, board in ((('-DBUG_M15_C22_NOPROFILE',), '86box-neat'), (('-DBUG_M15_C22_NOPROFILE',), 'pb686'), (('-DATLAS_OWN_CMOS',), 'pb686')):
        b, why = builds_ok(defs, board)
        ok &= not b and 'CMOS profile' in why
        det.append('%s %s: %s' % (board, ' '.join(defs), 'BUILT' if b else 'refused (%s)' % why))
    for board in ('86box-neat', 'pb686'):
        b, why = builds_ok((), board); ok &= b; det.append('%s: %s' % (board, 'builds' if b else 'REFUSED ' + why))
    ck('B1', ok, '; '.join(det))
    return res

def plain(defs, board):
    old = {k: os.environ.get(k) for k in ('ATLAS_STAMP_PLAIN', 'ATLAS_BUILD_DATE')}
    os.environ.update(ATLAS_STAMP_PLAIN='1', ATLAS_BUILD_DATE='2026-10-12')
    try:
        return build(tuple(defs), board=board)[0]
    finally:
        for k, v in old.items():
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v

def group_Z(tag='C22'):
    res = {}
    def ck(n, ok, msg=''): res[n] = bool(ok); check('%s [%s] %s' % (n, tag, DESC[n]), ok, msg)
    nd = lambda a, b: len(a) != len(b) or sum(1 for x, y in zip(a, b) if x != y)
    n0, n1 = plain((), '86box-neat'), plain(('-DM15_NO_C22',), '86box-neat')
    p0, p1 = plain((), 'pb686'), plain(('-DM15_NO_C22',), 'pb686')
    ck('Z1', nd(n0, n1) == 0 and nd(p0, p1) > 0, '86box-neat FULL vs -DM15_NO_C22: %s differing bytes; control pb686: %s' % (nd(n0, n1), nd(p0, p1)))
    return res

DESC = {
    'W1': 'write trap: no path sends a write to a CMOS register with no owned bit (0Eh, 0Fh, 11h-13h, 19h-2Dh, 33h, 35h-37h), with the board BIOS changing them under the save',
    'W2': 'snapshot diff: every bit that changes between CMOS at cmos_commit entry and the end is an owned bit or a checksum byte (34h bits 7-1 and every foreign byte kept as read)',
    'W3': 'control: the Setup edits changed CMOS (the diff is not vacuous)',
    'K1': 'checksum domains: 2Eh/2Fh = sum of 10h-2Dh and 3Eh/3Fh = sum of 38h-3Dh AS THEY ARE in CMOS after every path (foreign bytes changed under the save included)',
    'X1': '64-byte wrap model: no index above 3Fh is sent and cmos_commit writes none of the RTC registers 00h-0Dh',
    'I1': 'interrupted save: at every cut point a domain that still holds its old bytes keeps a good checksum and a mixed domain is never accepted; the full save is good',
    'D1': 'the image\'s c22_own table = the D38 model (with 34h bit 0 under A1) = the C22 per-byte table of docs/ATLAS286-DESIGN-2026-10-09.md section 4',
    'F1': 'every fallback image (-DM15_NO_*, derived from src/) POSTs on CMOS written by a FULL Setup save with no checksum complaint (CMOS_ST 0) and keeps the saved settings',
    'B1': 'a board declaring no CMOS profile, or both, is refused by the build ("CMOS profile"); both real boards build',
    'Z1': '86box-neat (ATLAS_OWN_CMOS) assembles nothing for C22: FULL and -DM15_NO_C22 are byte-identical (ATLAS_STAMP_PLAIN, pinned date); control: pb686 differs',
}

# ============================================================================================ driver
def red(missed, defs, fn, names, label=None):
    label = label or ' '.join(defs)
    KIND[0] = 'other'
    r = fn(tuple(defs), 'RED ' + label)
    KIND[0] = 'good'
    for n in names:
        c = n in r and not r[n]
        print('PASS RED' if c else 'FAIL RED', label, ('caught by ' if c else 'NOT CAUGHT by ') + n)
        if not c: missed.append('%s:%s' % (label, n))

def run_group(g, results):
    missed = []
    if g in ('W', 'K'):
        if 'WK' in results: return missed
        results['WK'] = group_WK()
        for d, names in (('-DBUG_COMMIT_FOREIGN', ('W1', 'W2')), ('-DBUG_M15_U_34WHOLE', ('W2',)), ('-DBUG_M15_U_FULLCOMMIT', ('W1', 'W2')),
                         ('-DBUG_M15_C22_NOREFRESH', ('K1',)), ('-DBUG_M15_C22_SUMDOM', ('K1',))):
            red(missed, [d], group_WK, names)
        KIND[0] = 'other'; rf = group_WK(('-DM15_NO_A1',), 'A1 OFF (SWP-03)'); KIND[0] = 'good'
        c = all(rf.values())
        print('PASS PAIR' if c else 'FAIL PAIR', '-DM15_NO_A1 with C22 on: W1, W2, W3, K1 hold with 34h owning no bit', rf)
        if not c: missed.append('M15_NO_A1:WK')
    elif g == 'X':
        results['X'] = group_X()
        red(missed, ['-DBUG_CMOS_HIIDX'], group_X, ('X1',))
    elif g == 'I':
        results['I'] = group_I()
        red(missed, ['-DBUG_M15_C22_SUMFIRST'], group_I, ('I1',))
    elif g == 'D':
        results['D'] = group_D()
        red(missed, ['-DBUG_COMMIT_FOREIGN'], group_D, ('D1',))
        if not DOC.exists():
            CNR.append('D doc')
            print('COULD-NOT-RUN D1 [design document] the per-byte table of %s is not in this tree (private record); the image-vs-model half of D1 ran above' % DOC.name)
            return missed
        txt = DOC.read_text(encoding='utf-8')
        bad = re.sub(r'(\| 34h \| )01h \| FEh', r'\g<1>03h | FCh', txt, count=1)
        if bad == txt: missed.append('D1 doc RED: no 34h row to doctor')
        else: red(missed, [], lambda d, t: group_D(d, t, text=bad), ('D1',), label='design document with the 34h row doctored (01h/FEh -> 03h/FCh)')
    elif g == 'F':
        results['F'] = group_F()
        red(missed, ['-DBUG_NOSUM'], group_F, ('F1',))
    elif g == 'B':
        results['B'] = group_B()
    elif g == 'Z':
        results['Z'] = group_Z()
    return missed

if __name__ == '__main__':
    if sys.argv[1:2] == ['--table']:
        print(table_md(*B())); sys.exit(0)
    groups = [a for a in sys.argv[1:] if not a.startswith('-')] or ['W', 'X', 'I', 'D', 'F', 'B', 'Z']
    results, missed = {}, []
    for g in groups:
        missed += run_group(g, results)
    print('RESULT good builds: %d PASS, %d FAIL; REDs missed: %s; could-not-run: %s' % (tally['PASS'], tally['FAIL'], missed or 'none', CNR or 'none'))
    sys.exit(1 if tally['FAIL'] or missed else (2 if CNR else 0))
