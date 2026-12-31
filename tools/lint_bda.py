#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""D18 source guard (M9d2): no Atlas source may address the BDA bytes 40:A1-FF (nor the physical 0:04A1-04FF).
Usage: python tools/lint_bda.py [dir-or-file ...]   (default: src boards tools/benchkit/atltest.asm is NOT scanned: it only READS 40:A1-FF to judge them)
Exit 0 = clean, 1 = violations (each printed as file:line: text), 2 = refused: the paths held zero .asm/.inc files (D120 (6), 2026-10-21: an empty population is
not CLEAN; before, two nonexistent paths read `0 violation(s) ... : CLEAN`, exit 0).

What it flags, in the code part of a line (comments are ignored): a memory operand "[...]" containing a numeric literal 0A1h-0FFh
(0xA1..0xFF, 0A1h..0FFh, or a decimal 161..255) or a NAME whose equ value (or PF macro offset) is in that range, or any literal 0x4A1..0x4FF (physical BDA address), or "ds:0xA1.." style far forms.
Port numbers are not memory operands (IN/OUT take no brackets), ROM table offsets must use labels. Private fields have names (priv.inc) and live in
the private block above 40:13, so a violation is always a real mistake.

A line carrying the marker "RED-FIXTURE" is skipped, but ONLY inside an %ifdef BUG_* block (a RED fixture build is never a candidate; the Unicorn test
test_m9d2.py drives it with a memory-write hook, so it is still caught there). A marker outside such a block is itself a violation.
Lint is a heuristic on text: it cannot know what DS holds. The dynamic guard (test_m9d2.py, every write by BIOS code to 40:A1-FF) is the authority; this is the cheap early net."""
import sys, re, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
HEXLIT = re.compile(r'(?<![\w.])(?:0[xX]([0-9A-Fa-f]+)|([0-9][0-9A-Fa-f]*)[hH])(?![\w.])')
DECLIT = re.compile(r'(?<![\w.])(\d{3})(?![\w.])')
BRACKET = re.compile(r'\[([^\]]*)\]')


def lits(expr):
    out = []
    for m in HEXLIT.finditer(expr):
        out.append(int(m.group(1) or m.group(2), 16))
    for m in DECLIT.finditer(expr):
        out.append(int(m.group(1)))
    return out


EQU = re.compile(r'^\s*([A-Za-z_.$][\w.$]*)\s+equ\s+(0[xX][0-9A-Fa-f]+|[0-9][0-9A-Fa-f]*[hH]|\d+)', re.M)
PFM = re.compile(r'^\s*PF\s+([A-Za-z_]\w*)\s*,\s*(0[xX][0-9A-Fa-f]+|[0-9][0-9A-Fa-f]*[hH]|\d+)\s*,', re.M)   # the M9d "PF name, offset, old" macro


def _val(t):
    t = t.strip()
    return int(t[2:], 16) if t[:2].lower() == '0x' else (int(t[:-1], 16) if t[-1] in 'hH' else int(t))


def symbols(texts):
    """names of equates (and PF macro fields) whose value lies in 0A1h-0FFh: a memory operand using one addresses 40:A1-FF just as a literal does"""
    out = set()
    for t in texts:
        for m in list(EQU.finditer(t)) + list(PFM.finditer(t)):
            if 0xA1 <= _val(m.group(2)) <= 0xFF:
                out.add(m.group(1))
    return out


def scan_text(text, name, syms=frozenset()):
    bad = []
    stack = []                       # True while inside an %ifdef BUG_* block
    for n, raw in enumerate(text.splitlines(), 1):
        code = re.sub(r'(?i)^\s*\[map\s[^\]]*\]', '', raw.split(';')[0])      # NASM's [map ...] directive is in brackets but is no memory operand: its path named vlsi-200 (2026-12-31)
        s = code.strip()
        if s.startswith('%ifdef') or s.startswith('%ifndef') or s.startswith('%if '):
            stack.append(s.startswith('%ifdef') and 'BUG_' in s)
        elif s.startswith('%endif'):
            if stack: stack.pop()
        elif s.startswith('%else') or s.startswith('%elif'):
            pass
        if 'RED-FIXTURE' in raw:
            if not any(stack):
                bad.append((name, n, 'RED-FIXTURE marker outside an %ifdef BUG_ block: ' + raw.strip()))
            continue
        if s.startswith('%') or not s:
            continue
        hit = False
        for m in BRACKET.finditer(code):
            if any(0xA1 <= v <= 0xFF for v in lits(m.group(1))):
                hit = True
            if syms and any(w in syms for w in re.findall(r'[A-Za-z_.$][\w.$]*', m.group(1))):
                hit = True
        if any(0x4A1 <= v <= 0x4FF for v in lits(code)):
            hit = True
        if hit:
            bad.append((name, n, raw.strip()))
    return bad


def files_of(paths):
    files = []
    for p in paths:
        p = pathlib.Path(p)
        files += [p] if p.is_file() else (sorted(list(p.rglob('*.asm')) + list(p.rglob('*.inc'))) if p.is_dir() else [])
    return files


def scan(paths):
    bad = []
    files = files_of(paths)
    texts = {f: f.read_text(errors='replace') for f in files}
    syms = symbols(texts.values())
    for f, t in texts.items():
        bad += scan_text(t, str(f.relative_to(ROOT)) if ROOT in f.resolve().parents else str(f), syms)
    return bad


if __name__ == '__main__':
    args = sys.argv[1:] or [str(ROOT / 'src'), str(ROOT / 'boards')]
    nfiles = len(files_of(args))
    print(f'lint_bda: scanned {nfiles} file(s)')
    if nfiles == 0:
        print(f'lint_bda: 0 violation(s) in {len(args)} path(s) : REFUSED (0 files scanned: an empty population is not CLEAN)')
        sys.exit(2)
    bad = scan(args)
    for f, n, t in bad:
        print(f'{f}:{n}: {t}')
    print(f'lint_bda: {len(bad)} violation(s) in {len(args)} path(s) : {"VIOLATIONS" if bad else "CLEAN"}')      # UX-T-22: tools/smoke.py reads the count with an unanchored regex, so a suffix is safe
    sys.exit(1 if bad else 0)
