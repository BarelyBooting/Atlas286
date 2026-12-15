# SPDX-License-Identifier: MIT
"""The CMOS default tables of src/core/cmos.asm (def_tab, def_drv, def_rel) as a given set of NASM defines selects them, read from the source.

A judge that needs "what Load defaults / POST defaults write" takes it from here instead of typing the byte, so a contract change in cmos.asm that keeps
its fallback switch (M17 FPS-1 put 3Dh = 40h in def_tab and made def_rel 3Dh = 41h, with -DM17_NO_FPS1 keeping the old tables) moves the expectation
with it, and the fallback build is still judged against the old tables.

The RED switches (BUG_*) are left out of the defines on purpose: a RED build is judged against the CORRECT contract, never against its own broken table.
Only %ifdef / %ifndef / %elifdef / %elifndef / %else / %endif / %define are evaluated; a table line under any other conditional (%if <expr>) is refused,
as is a table found other than exactly once."""
import re, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
CMOS = ROOT / 'src/core/cmos.asm'
TABLES = ('def_tab', 'def_drv', 'def_rel')


class Refused(Exception):
    pass


def names_of(defs, keep_bug=False):
    """('-DFOO', '-DBAR=1') -> {'FOO', 'BAR'}; BUG_* left out unless keep_bug"""
    out = set()
    for d in defs:
        if d.startswith('-D'):
            n = d[2:].split('=', 1)[0]
            if keep_bug or not n.startswith('BUG_'):
                out.add(n)
    return out


def tables(defs=(), text=None, keep_bug=False):
    """-> {'def_tab': [(reg, val), ...], 'def_drv': [...], 'def_rel': [...]} as NASM would assemble them with these defines"""
    names = names_of(defs, keep_bug)
    lines = (text if text is not None else CMOS.read_text(encoding='utf-8')).splitlines()
    stack = []                       # per open conditional: [this branch active, some branch already taken, known (False under %if <expr>)]
    found = {t: [] for t in TABLES}
    for no, ln in enumerate(lines, 1):
        s = ln.strip()
        active = all(f[0] for f in stack)
        known = all(f[2] for f in stack)
        m = re.match(r'%(ifdef|ifndef|elifdef|elifndef|else|endif|if|elif|define)\b\s*(\S*)', s)
        if m:
            kw, arg = m.group(1), m.group(2)
            if kw in ('ifdef', 'ifndef'):
                v = (arg in names) == (kw == 'ifdef')
                stack.append([v, v, True])
            elif kw in ('elifdef', 'elifndef'):
                f = stack[-1]
                v = (not f[1]) and ((arg in names) == (kw == 'elifdef'))
                f[0] = v; f[1] = f[1] or v
            elif kw == 'else':
                f = stack[-1]
                f[0] = not f[1]; f[1] = True
            elif kw == 'endif':
                stack.pop()
            elif kw == 'if':
                stack.append([True, True, False])        # unknown expression: tables below it are refused
            elif kw == 'elif':
                stack[-1][2] = False
            elif kw == 'define' and active:
                names.add(arg)
            continue
        t = re.match(r'^(def_tab|def_drv|def_rel):\s*db\s+([^;]*)', ln)
        if t and active:
            if not known:
                raise Refused('%s at cmos.asm:%d sits under a %%if expression this reader does not evaluate' % (t.group(1), no))
            found[t.group(1)].append([int(v.strip(), 0) for v in t.group(2).split(',') if v.strip()])
    out = {}
    for name in TABLES:
        if len(found[name]) != 1:
            raise Refused('%s: %d active definitions in cmos.asm for defines %s, exactly 1 is required' % (name, len(found[name]), sorted(names)))
        vals, pairs, i = found[name][0], [], 0
        while vals[i] != 0xFF:
            pairs.append((vals[i], vals[i + 1]))
            i += 2
        out[name] = pairs
    return out


def defaults(defs=(), text=None, keep_bug=False):
    """{register: value} that the defaults write: def_tab, then def_rel when RELEASE_BUILD is defined (cmos.asm applies def_rel only there); def_drv is board-dependent and left out"""
    t = tables(defs, text, keep_bug)
    d = dict(t['def_tab'])
    if 'RELEASE_BUILD' in names_of(defs, keep_bug):
        d.update(dict(t['def_rel']))
    return d


def default_of(reg, defs=(), text=None, keep_bug=False):
    """the value the defaults leave in a register (0 when no table names it: the shadow is cleared before the tables are applied)"""
    return defaults(defs, text, keep_bug).get(reg, 0)
