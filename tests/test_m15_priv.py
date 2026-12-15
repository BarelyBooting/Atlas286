# SPDX-License-Identifier: MIT
"""M15 PRIV-MAP (D70 class 1: tests and records; no ROM source touched).  python tests/test_m15_priv.py
The private block's scratch zone 200h-3FFh and the Atlas CMOS range 38h-3Fh each have ONE declared ledger in tests/priv.py.  This file checks the ledgers against the live tree
(good direction) and drives every check with a RED fixture (bad direction), so none of them is an untested guard.  Exit 1 if a good check fails or a RED is NOT caught.
Population is derived from the tree (src/**/*.asm, *.inc); an empty population is a FAIL."""
import sys, pathlib, copy
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests'))
import priv
tally = {'PASS': 0, 'FAIL': 0, 'RED-CAUGHT': 0, 'RED-MISSED': 0}
def good(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:400])
def red(name, problems, needle):
    """a RED fixture must produce a problem containing `needle`; anything else (no problem, or another problem) is a MISS"""
    ok = any(needle in p for p in problems)
    tally['RED-CAUGHT' if ok else 'RED-MISSED'] += 1
    print('PASS RED' if ok else 'FAIL RED', name, '|', (problems[0] if problems else 'NO PROBLEM REPORTED')[:300])

# ---- the live tree
sp = priv.scratch_problems()
good('PM1 scratch ledger is self-consistent: every field in %03Xh-%03Xh, none overlapping, none overlapping a priv.inc field (%d declared, %d priv.inc fields parsed)' % (priv.SCRATCH_ZONE + (len(priv.SCRATCH_DECL), len(priv.P))),
     not sp and len(priv.SCRATCH_DECL) > 0 and len(priv.P) > 30, sp)
sps, n_eq = priv.scratch_source_problems()
good('PM2 ledger and source agree both ways: each declared field has its equ at the declared offset; every other equ 0x2xx/0x3xx in src is declared or on the not-private list (%d equ lines in the zone found)' % n_eq,
     not sps and n_eq >= len(priv.SCRATCH_DECL) + 1, sps)
cp = priv.cmos_problems()
good('PM3 Atlas CMOS ledger covers every byte 38h-3Fh, no two claims share a bit (%d bytes, %d claims)' % (len(priv.CMOS_LEDGER), sum(len(v) for v in priv.CMOS_LEDGER.values())),
     not cp and len(priv.CMOS_LEDGER) == 8, cp)
base_texts = {p.relative_to(ROOT).as_posix(): p.read_text(errors='replace') for p in sorted((ROOT / 'src').rglob('*')) if p.suffix.lower() in ('.asm', '.inc')}
good('PM4 population is not empty: %d source files read, the declared source files are among them' % len(base_texts),
     len(base_texts) > 20 and all(d[3] in base_texts for d in priv.SCRATCH_DECL.values()), sorted(base_texts)[:3])
good('PM5 priv.inc itself declares nothing in the scratch zone (its parser F2a cannot see that zone; the ledger is the only place)', all(not (priv.SCRATCH_ZONE[0] <= v <= priv.SCRATCH_ZONE[1]) for k, v in priv.P.items() if not k.startswith(('PRIV_', 'TRC_'))), '')

# ---- RED fixtures (each must be caught by the check named)
D = priv.SCRATCH_DECL
def with_(**kw):
    d = dict(D)
    for k, v in kw.items(): d[k] = v
    return d
red('PM1-R1 two fields overlapping in the scratch zone (B3_NB word moved to 23Fh runs into B3_BUF at 240h)',
    priv.scratch_problems(with_(B3_NB=(0x23F, 2, 'RED', 'src/core/m9b.asm'))), 'overlaps')
red('PM1-R2 a new field overlapping the 87h table (a "free" byte taken at 210h)',
    priv.scratch_problems(with_(NEWF=(0x210, 4, 'RED', 'src/core/m9b.asm'))), 'B3_TBL 200h-22Fh overlaps NEWF')
red('PM1-R3 a field running off the end of the block (3FFh, 2 bytes)',
    priv.scratch_problems(with_(NEWF=(0x3FF, 2, 'RED', 'src/core/m9b.asm'))), 'outside the scratch zone')
red('PM1-R4 a field below the zone (1F8h, 16 bytes) straddling the runtime area',
    priv.scratch_problems(with_(NEWF=(0x1F8, 16, 'RED', 'src/core/m9b.asm'))), 'outside the scratch zone')
red('PM1-R5 a priv.inc runtime field placed inside the scratch zone (parsed-field stand-in at 2A0h)',
    priv.scratch_problems(runtime=dict(priv.P, FAKE_RT=0x2A0)), 'priv.inc field FAKE_RT')
def src_with(rel, fn):
    t = dict(base_texts); t[rel] = fn(t[rel]); return t
red('PM2-R1 source: B3_BUF equ moved to 238h (ledger says 240h)',
    priv.scratch_source_problems(texts=src_with('src/core/m9b.asm', lambda s: s.replace('B3_BUF  equ 0x240', 'B3_BUF  equ 0x238')))[0], 'B3_BUF at 240h but')
red('PM2-R2 source: a new group takes a "free" scratch byte, an undeclared equ N2_FLAG = 2A0h',
    priv.scratch_source_problems(texts=src_with('src/core/m9b.asm', lambda s: s + '\nN2_FLAG equ 0x2A0\n'))[0], 'UNDECLARED equ N2_FLAG')
red('PM2-R3 source: an undeclared equ in another file (src/core/priv.inc, 3C0h)',
    priv.scratch_source_problems(texts=src_with('src/core/priv.inc', lambda s: s + '\nMIR_FLG equ 0x3C0\n'))[0], 'UNDECLARED equ MIR_FLG')
red('PM2-R4 source: a declared field deleted from the source (B3_SPK line removed)',
    priv.scratch_source_problems(texts=src_with('src/core/m9b.asm', lambda s: '\n'.join(l for l in s.split('\n') if not l.startswith('B3_SPK'))))[0], 'declared B3_SPK has no')
red('PM2-R5 empty population: no source texts at all must not pass (a ledger with no source behind it)',
    priv.scratch_source_problems(texts={})[0], 'has no `equ')
C = priv.CMOS_LEDGER
c2 = copy.deepcopy(C); c2[0x3D].append((0x80, 'RED owner', 'second claim on bit 7'))
red('PM3-R1 two owners claim bit 7 of CMOS 3Dh', priv.cmos_problems(c2), 'already taken')
c3 = {k: v for k, v in C.items() if k != 0x3B}
red('PM3-R2 CMOS 3Bh left out of the ledger', priv.cmos_problems(c3), '3Bh is in the Atlas range and has no ledger entry')
c4 = dict(C); c4[0x40] = [(0xFF, 'RED', 'past the range')]
red('PM3-R3 a claim on CMOS 40h (outside 38h-3Fh)', priv.cmos_problems(c4), 'outside the Atlas range')

print('PASS %(PASS)d FAIL %(FAIL)d RED-CAUGHT %(RED-CAUGHT)d RED-MISSED %(RED-MISSED)d' % tally)
sys.exit(1 if tally['FAIL'] or tally['RED-MISSED'] else 0)
