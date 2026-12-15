# SPDX-License-Identifier: MIT
"""M14 T4 (D65 item 4): every assembled .asm file carries `cpu 286`.  Tests only; no checker is added to the build.
External source: none; this is Atlas's own rule (the project targets a 286, and NASM accepts 386 instructions silently unless told otherwise).
The population comes from `git ls-files`, never from a typed list.  An .asm/.inc file that another tracked file %include's inherits the directive of the file that
includes it, so the rule is checked on the TOP files (included by nobody) and the directive must come before that file's first %include.  In every file
a `cpu` directive naming anything other than 286 is a problem.  An empty population is a refusal.  The guard is driven both ways on the live tree: it passes,
and for every top file in turn a copy of the population without that file's directive (and with the directive moved below its first %include, and with a stray
`cpu 386` in an included file) is rejected.
Usage: python tests/test_m14_cpu286.py"""
import re, subprocess, pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
fails = 0
def check(name, ok, msg=''):
    global fails
    fails += not ok
    print('PASS' if ok else 'FAIL', name, '|', msg)

CPU = re.compile(r'^[ \t]*cpu[ \t]+(\S+)', re.I | re.M)
NL = chr(10)
CPU286_LINE = re.compile(r'^[ \t]*cpu[ \t]+286[^\n]*\n', re.M)
INC = re.compile(r'^[ \t]*%include[ \t]+["\'](.+?)["\']', re.I | re.M)


def tracked_sources():
    out = subprocess.run(['git', 'ls-files', '*.asm', '*.inc'], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    return {f: (ROOT / f).read_text(encoding='latin1') for f in out}


INC_SYM = re.compile(r'^[ \t]*%include[ \t]+([A-Za-z_][A-Za-z0-9_]*)[ \t]*(?:;.*)?$', re.I | re.M)
DEF_STR = re.compile(r'^[ \t]*%define[ \t]+([A-Za-z_][A-Za-z0-9_]*)[ \t]+["\'](.+?)["\']', re.I | re.M)


def tops_of(files):
    """-> (tops, included): `included` are the tracked files some tracked file %include's (by repo-relative path or by path next to the includer).
    M16 K0a: a file may also be included through a name (`%include ATLAS_CHIPSET_BODY`) that some tracked file %define's to a path string."""
    included = set()
    syms = {}
    for t in files.values():
        for m in DEF_STR.finditer(t): syms.setdefault(m.group(1), set()).add(m.group(2))
    for f, t in files.items():
        paths = [m.group(1) for m in INC.finditer(t)]
        for m in INC_SYM.finditer(t): paths.extend(syms.get(m.group(1), ()))
        for p in paths:
            for cand in (p, (pathlib.PurePosixPath(f).parent / p).as_posix()):
                if cand in files: included.add(cand)
    return sorted(set(files) - included), sorted(included)


def problems(files):
    """-> list of problems; an empty population is itself a problem"""
    if not files: return ['no .asm/.inc files in the population: refusal, not a pass']
    tops, included = tops_of(files)
    if not tops: return ['every file is included by another: no top file to check']
    out = []
    for f in sorted(files):
        for m in CPU.finditer(files[f]):
            if m.group(1).split(';')[0].strip() != '286': out.append('%s: `cpu %s` (only cpu 286 is allowed)' % (f, m.group(1)))
    for f in tops:
        t = files[f]
        cpus = [m for m in CPU.finditer(t) if m.group(1) == '286']
        if not cpus: out.append('%s: no `cpu 286` directive' % f); continue
        inc = INC.search(t)
        if inc and inc.start() < cpus[0].start(): out.append('%s: `cpu 286` comes after the first %%include' % f)
    return out


files = tracked_sources()
tops, included = tops_of(files)
pr = problems(files)
check('T4a the live tree: every top file carries `cpu 286` (before its first %%include) and no file names another cpu; %d top files, %d included files, from git ls-files' % (len(tops), len(included)),
      files and tops and not pr, pr)
check('T4b the population is not trivially small (a broken ls-files cannot pass): the BIOS board tops and the bench tools are both in it',
      any(f.startswith('boards/') for f in tops) and any(f.startswith('tools/') for f in tops) and len(tops) >= 10, tops[:3])
check('T4c an empty population is refused, not passed', problems({}) != [], problems({}))

missing, late = [], []
for f in tops:
    mut = dict(files); mut[f] = CPU.sub('; (directive removed by the test)', files[f])
    if not any(p.startswith(f + ':') and 'no `cpu 286`' in p for p in problems(mut)): missing.append(f)
    if INC.search(files[f]):
        t = re.sub(CPU286_LINE, '', files[f], count=1)
        k = INC.search(t).end()
        mut[f] = t[:k] + NL + '        cpu 286' + NL + t[k:]
        if not any(p.startswith(f + ':') and 'after the first' in p for p in problems(mut)): late.append(f)
check('T4d RED: for each of the %d top files, a copy of the population without that file\'s directive is rejected, naming the file' % len(tops), not missing, 'not caught: %s' % missing)
check('T4e RED: for each top file that includes others, moving the directive below its first %include is rejected', not late, 'not caught: %s' % late)
if included:
    mut = dict(files); inc_f = included[0]; mut[inc_f] = files[inc_f] + '\n        cpu 386\n'
    check('T4f RED: a stray `cpu 386` in an included file (%s) is rejected' % inc_f, any(p.startswith(inc_f + ':') and 'cpu 386' in p for p in problems(mut)), problems(mut))
sys.exit(1 if fails else 0)
