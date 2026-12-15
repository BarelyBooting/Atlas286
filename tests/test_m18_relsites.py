# SPDX-License-Identifier: MIT
"""tools/relcheck.py: how many `mov si, def_rel` sites an image has (rel_sites), which decides whether an image claims the release CMOS defaults.
Evidence label: U (tool level, real builds, no CPU model).

A site is `mov si, def_rel` (BE lo hi) directly followed by `call def_apply` (src/core/cmos.asm). Until 2026-10-27 relcheck counted the bare 3 bytes BE lo hi,
which also matched across two instructions (the M15_NO_PARCLN 86box-neat build after UX-08: `mov si, BE33h` then `call` gave BE E8 63) and refused a
good fixture build.
  S1  real images: with -DRELEASE_BUILD the count is the number of `mov si, def_rel` lines in src/core/cmos.asm (derived from the source, never
      typed); without it 0. Both boards.
  S2  a planted BE lo hi followed by anything but `call def_apply` in a development image (in an FFh run): not a site.  RED: the superseded bare-pattern
      count (the old rule) calls it one.
  S3  a planted `mov si, def_rel` / `call def_apply` in the same image: one site.  RED: the rule with DEF_APPLY_SPAN = 0 (no call target accepted) misses it.
  S4  the M15_NO_PARCLN build of each board goes through tools/build.py (it was refused on 86box-neat).

Usage: python tests/test_m18_relsites.py     exit 1 on a FAIL or a RED not caught."""
import sys, re, os, subprocess, collections
sys.path.insert(0, 'tests')
sys.path.insert(0, 'tools')
from harness import *
import relcheck

tally = collections.Counter()


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:300])


def red(name, ok, msg=''):
    tally['RED-CAUGHT' if ok else 'RED-MISSED'] += 1
    print('PASS RED' if ok else 'FAIL RED', name, '|', str(msg)[:300])


def old_count(img, off):
    return len(re.findall(re.escape(b'\xbe' + off.to_bytes(2, 'little')), img))


def sites(img):
    return relcheck.cmos_defaults(bytes(img), ROOT)[3]


def asm_sites():
    """`mov si, def_rel` lines in src/core/cmos.asm (each sits under %ifdef RELEASE_BUILD and nothing else; a line under any other condition is refused)"""
    src = (ROOT / 'src/core/cmos.asm').read_text(encoding='utf-8').splitlines()
    n, stack = 0, []
    for ln in src:
        t = ln.split(';')[0].strip()
        if t.startswith(('%ifdef', '%ifndef')):
            stack.append(t)
        elif t.startswith('%endif') and stack:
            stack.pop()
        elif t == 'mov si, def_rel':
            if stack != ['%ifdef RELEASE_BUILD']:
                raise SystemExit('REFUSED: a `mov si, def_rel` under %s: this test cannot derive the expected count' % stack)
            n += 1
    return n


for board in ('pb686', '86box-neat'):
    img_r, _ = build(('-DRELEASE_BUILD',), board=board)
    img_d, syms = build((), board=board)
    want = asm_sites()
    check(f'S1 [{board}] -DRELEASE_BUILD: rel_sites = the {want} `mov si, def_rel` line(s) the board assembles; development: 0',
          want > 0 and sites(img_r) == want and sites(img_d) == 0, f'release {sites(img_r)}, development {sites(img_d)}, source lines {want}')

    base, rel, off, n, mon = relcheck.cmos_defaults(bytes(img_d), ROOT)
    hole = bytes(img_d).find(b'\xff' * 64, 0x100)
    a = bytearray(img_d)
    a[hole:hole + 6] = b'\xbe' + off.to_bytes(2, 'little') + b'\xe8\x63\x01'          # a `call` that lands far from def_apply
    check(f'S2 [{board}] BE lo hi then a call elsewhere (planted at {hole:04X}h): not a site', sites(a) == 0, f'rel_sites {sites(a)}')
    red(f'S2 [{board}] -- the superseded bare-pattern count calls it a site', old_count(bytes(a), off) == 1, f'old count {old_count(bytes(a), off)}')

    b = bytearray(img_d)
    tgt = syms['def_apply'] & 0xFFFF
    rel16 = (tgt - (hole + 6)) & 0xFFFF
    b[hole:hole + 6] = b'\xbe' + off.to_bytes(2, 'little') + b'\xe8' + rel16.to_bytes(2, 'little')
    check(f'S3 [{board}] a planted `mov si, def_rel` / `call def_apply` (def_apply {tgt:04X}h): one site', sites(b) == 1, f'rel_sites {sites(b)}')
    span, relcheck.DEF_APPLY_SPAN = relcheck.DEF_APPLY_SPAN, 0                        # weakened rule: no call target is accepted
    try:
        red(f'S3 [{board}] -- a rule that accepts no call target before def_tab misses it', sites(b) == 0, f'rel_sites {sites(b)}')
    finally:
        relcheck.DEF_APPLY_SPAN = span

    r = subprocess.run([sys.executable, str(ROOT / 'tools/build.py'), 'boards/' + board], env=dict(os.environ, ATLAS_NASM_DEFS='-DM15_NO_PARCLN'),
                       capture_output=True, text=True, cwd=ROOT)
    check(f'S4 [{board}] the -DM15_NO_PARCLN fixture build goes through tools/build.py', r.returncode == 0, (r.stdout + r.stderr).strip().splitlines()[-1:])

print(dict(tally))
sys.exit(1 if tally['FAIL'] or tally['RED-MISSED'] else 0)
