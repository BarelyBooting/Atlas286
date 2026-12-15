# SPDX-License-Identifier: MIT
"""M14 LIC / D73: every tracked source and script file carries its SPDX-License-Identifier line in its first 5 lines.

The population is derived from `git ls-files` (never typed).  The include / exclude rules live in ONE place, the table below.
  MIT          .py .asm .inc .sh .ps1 .BAT .key .S, .yml .yaml (GitHub workflows and issue forms, added 2026-12-13), plus src/setup/help.txt and src/core/font/font8x8.txt (both accept '#' comment lines),
               bench/AUTHORIZED.example ('#' comments) and bench/card/README (plain text; added M17 2026-10-20)
  CC-BY-4.0    .md  (the line is an HTML comment: <!-- SPDX-License-Identifier: CC-BY-4.0 -->)
  EXCLUDED     results/ (evidence, never edited); binaries (.COM .png .SYS); .json; .SCR (fed to DEBUG, a comment line would be executed);
               .TXT / .txt / .log / .lst (data, logs); .shh (Windows INI); tests/fixtures/ (pinned worlds); .gitignore and .gitattributes (git config; .gitattributes added M17 2026-10-20); LICENSE and docs/LICENSE-DOCS (the licence texts themselves)
An empty population, or a file that is neither included nor excluded by a rule, is a FAIL, not a pass.
M17 (2026-10-20, D115 (a)): S1 and S2 print EVERY offending file, not the first five, and the tree is clean, so test_spdx is no longer an
inherited FAIL in tools/m16_inherited.json.  While it was (M16), a newly added file without the line kept the status at FAIL and the
runner counted that as the inherited result, so it was not seen.
Also checks the two licence files exist and hold the right text."""
import subprocess, pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
MIT_EXT = {'.py', '.asm', '.inc', '.sh', '.ps1', '.bat', '.key', '.s', '.yml', '.yaml'}
MIT_FILES = {'src/setup/help.txt', 'src/core/font/font8x8.txt', 'bench/AUTHORIZED.example', 'bench/card/README'}
DOC_EXT = {'.md'}
EXCLUDE_EXT = {'.com', '.png', '.sys', '.json', '.scr', '.txt', '.log', '.lst', '.shh', '.gitignore', '.gitattributes', 'license', 'license-docs'}
EXCLUDE_PREFIX = ('results/', 'tests/fixtures/')
HEAD_LINES = 5


def classify(rel):
    """-> ('MIT'|'CC-BY-4.0'|'EXCLUDED'|'UNCLASSIFIED', reason)"""
    if rel.startswith(EXCLUDE_PREFIX): return 'EXCLUDED', 'path'
    if rel in MIT_FILES: return 'MIT', 'named'
    ext = pathlib.PurePosixPath(rel).suffix.lower() or pathlib.PurePosixPath(rel).name.lower()
    if ext in MIT_EXT: return 'MIT', ext
    if ext in DOC_EXT: return 'CC-BY-4.0', ext
    if ext in EXCLUDE_EXT: return 'EXCLUDED', ext
    return 'UNCLASSIFIED', ext


def tracked(root=ROOT):
    out = subprocess.run(['git', '-C', str(root), 'ls-files'], capture_output=True, text=True, check=True).stdout
    return [l for l in out.split('\n') if l]


def head(root, rel):
    return b'\n'.join(((root / rel).read_bytes()).split(b'\n')[:HEAD_LINES]).decode('latin-1')


def audit(root=ROOT):
    """-> (counts, missing, unclassified); a file counts as present when the first 5 lines hold 'SPDX-License-Identifier: <id>'"""
    counts = {'MIT': 0, 'CC-BY-4.0': 0, 'EXCLUDED': 0, 'UNCLASSIFIED': 0}
    missing, uncl = [], []
    for rel in tracked(root):
        kind, _ = classify(rel)
        counts[kind] += 1
        if kind == 'UNCLASSIFIED': uncl.append(rel)
        elif kind != 'EXCLUDED' and ('SPDX-License-Identifier: ' + kind) not in head(root, rel): missing.append(rel)
    return counts, missing, uncl


def main():
    fails = 0
    def ck(name, ok, detail=''):
        nonlocal fails
        print('%s %s%s' % ('PASS' if ok else 'FAIL', name, (' (' + detail + ')') if detail else ''))
        if not ok: fails += 1
    counts, missing, uncl = audit()
    inc = counts['MIT'] + counts['CC-BY-4.0']
    ck('S0 the population is not empty (git ls-files gave included files)', inc > 0, 'MIT %d, CC-BY-4.0 %d, excluded %d' % (counts['MIT'], counts['CC-BY-4.0'], counts['EXCLUDED']))
    ck('S1 every tracked file is included or excluded by a rule (no unclassified file)', not uncl, ', '.join(uncl))
    ck('S2 every included file has its SPDX-License-Identifier line in the first %d lines' % HEAD_LINES, not missing, '%d of %d missing: %s' % (len(missing), inc, ', '.join(missing)))
    lic = ROOT / 'LICENSE'
    t = lic.read_text(encoding='utf-8') if lic.exists() else ''
    ck('S3 LICENSE holds the MIT text with the copyright line', 'MIT License' in t and 'Copyright (c) 2026 Tony Atkins' in t and 'Permission is hereby granted, free of charge' in t)
    d = ROOT / 'docs' / 'LICENSE-DOCS'
    t = d.read_text(encoding='utf-8') if d.exists() else ''
    ck('S4 docs/LICENSE-DOCS carries the SPDX id and the CC BY 4.0 legal code', 'SPDX-License-Identifier: CC-BY-4.0' in t and 'Attribution 4.0 International' in t and 'Section 8 -- Interpretation.' in t)
    print('SPDX: %d included (MIT %d, CC-BY-4.0 %d), %d excluded, %d missing, %d unclassified' % (inc, counts['MIT'], counts['CC-BY-4.0'], counts['EXCLUDED'], len(missing), len(uncl)))
    print('%d PASS %d FAIL' % (5 - fails, fails))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
