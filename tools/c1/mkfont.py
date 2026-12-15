#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""C1 / D18 V2: convert the hand-drawn ASCII-art font source (src/core/font/font8x8.txt) to NASM data.
   python tools/c1/mkfont.py [source] [out.inc]      default: src/core/font/font8x8.txt -> build/font8x8.inc
The source is the ONLY input; there is no other font anywhere in this tool.  Format: see the header of the source file.
Validation (a failure exits 1, so a bad font can never reach an image): exactly the codes 00h..7Fh, each once, in order; each glyph exactly 8 rows
of exactly 8 characters from {'.', '#'}; no stray lines.
M18.1 relabel (AR-85 item 1 D266, AR-88 D267): after the 128 glyphs, a line `%alt <SWITCH>` opens a section of ALTERNATE glyphs for that NASM switch.
The default build assembles the main glyph; a build with -D<SWITCH> assembles the alternate (the include holds `%ifdef <SWITCH>` / `%else` / `%endif`
around each such glyph, so NASM decides it, whether the define comes from ATLAS_NASM_DEFS or NASMENV).  An alternate section is validated too:
a switch name of the form M<n>_NO_<NAME>, each code once per switch in ascending order, 8 rows of 8, and never equal to the main glyph."""
import pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
SRC = ROOT / 'src' / 'core' / 'font' / 'font8x8.txt'


def parse_all(text):
    """-> (main glyphs [(code, name, [8 row strings])], alternates {switch: {code: (name, rows)}}); raises ValueError on any format problem"""
    glyphs, alts, cur, sw = [], {}, None, None
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip('\r\n')
        if not line.strip():
            continue
        if re.fullmatch(r'[.#]{8}', line):
            if cur is None:
                raise ValueError(f'line {n}: pixel row outside a glyph')
            cur[2].append(line)
        elif line.startswith('@'):
            m = re.fullmatch(r'@([0-9A-Fa-f]{2}) (\S.*)', line)
            if not m:
                raise ValueError(f'line {n}: bad glyph header {line!r}')
            cur = (int(m.group(1), 16), m.group(2), [])
            if sw is None:
                glyphs.append(cur)
            else:
                if cur[0] in alts[sw] or (alts[sw] and cur[0] < max(alts[sw])):
                    raise ValueError(f'line {n}: alternate {cur[0]:02X} for {sw}: codes must be ascending, once each')
                alts[sw][cur[0]] = cur
        elif line.startswith('%'):
            m = re.fullmatch(r'%alt (M\d+_NO_[A-Z0-9_]+)', line)
            if not m:
                raise ValueError(f'line {n}: bad alternate section line {line!r} (want `%alt M<n>_NO_<NAME>`)')
            sw = m.group(1)
            if sw in alts:
                raise ValueError(f'line {n}: a second alternate section for {sw}')
            alts[sw], cur = {}, None
        elif line.startswith('#'):
            continue
        else:
            raise ValueError(f'line {n}: unrecognised line {line!r}')
    for code, name, rows in glyphs + [g for a in alts.values() for g in a.values()]:
        if len(rows) != 8:
            raise ValueError(f'glyph {code:02X} {name}: {len(rows)} rows, need 8')
    if [g[0] for g in glyphs] != list(range(0x80)):
        got = [g[0] for g in glyphs]
        raise ValueError(f'codes must be 00..7F once each in order; got {len(got)} glyphs, first mismatch at index '
                         f'{next((i for i, c in enumerate(got) if c != i), len(got))}')
    for sw, a in alts.items():
        if not a:
            raise ValueError(f'alternate section {sw} is empty')
        for code, (c, name, rows) in a.items():
            if code > 0x7F:
                raise ValueError(f'alternate {code:02X} for {sw}: no such code')
            if rows == glyphs[code][2]:
                raise ValueError(f'alternate {code:02X} for {sw} equals the main glyph')
    return glyphs, {sw: {c: (g[1], g[2]) for c, g in a.items()} for sw, a in alts.items()}


def parse(text):
    """-> list of (code, name, [8 row strings]): the main glyphs (what a build with no alternate switch assembles); raises ValueError on any format problem"""
    return parse_all(text)[0]


def with_alts(glyphs, alts, defines=()):
    """the glyph list a build with these NASM switches (names, without -D) assembles"""
    out = list(glyphs)
    for sw, a in alts.items():
        if sw in defines:
            for code, (name, rows) in a.items():
                out[code] = (code, name, rows)
    return out


def to_bytes(glyphs):
    out = bytearray()
    for code, name, rows in glyphs:
        for r in rows:
            out.append(int(r.replace('.', '0').replace('#', '1'), 2))
    return bytes(out)


def load(path=SRC):
    return parse(pathlib.Path(path).read_text(encoding='utf-8'))


def load_all(path=SRC):
    return parse_all(pathlib.Path(path).read_text(encoding='utf-8'))


def _db(rows, comment):
    return '        db ' + ', '.join(f'0x{x:02X}' for x in to_bytes([(0, '', rows)])) + '   ; ' + comment


def render(glyphs, alts=None):
    """NASM source: one 'db' line per glyph with the character name as a comment; a glyph with alternates gets an %ifdef block per switch"""
    alts = alts or {}
    lines = ['; GENERATED by tools/c1/mkfont.py from src/core/font/font8x8.txt on every build: do not edit, do not commit (build/ is not tracked).']
    for code, name, rows in glyphs:
        mine = [(sw, a[code]) for sw, a in sorted(alts.items()) if code in a]
        for i, (sw, (aname, arows)) in enumerate(mine):
            lines.append(('%ifdef ' if i == 0 else '%elifdef ') + sw)
            lines.append(_db(arows, f'{code:02X} {aname} (-D{sw})'))
        if mine:
            lines.append('%else')
        lines.append(_db(rows, f'{code:02X} {name}'))
        if mine:
            lines.append('%endif')
    return '\n'.join(lines) + '\n'


def inc_bytes(inc_text, defines=()):
    """the bytes NASM assembles from a generated include for these switches (names, without -D): the reader the tests use, never NASM itself"""
    out, stack = bytearray(), []        # stack entries: [this branch taken, a branch already taken]
    for l in inc_text.splitlines():
        s = l.strip()
        m = re.match(r'%(ifdef|elifdef)\s+(\S+)', s)
        if m and m.group(1) == 'ifdef':
            t = m.group(2) in defines
            stack.append([t, t]); continue
        if m:
            t = not stack[-1][1] and m.group(2) in defines
            stack[-1] = [t, stack[-1][1] or t]; continue
        if s.startswith('%else'):
            stack[-1] = [not stack[-1][1], True]; continue
        if s.startswith('%endif'):
            stack.pop(); continue
        if s.startswith('db') and all(x[0] for x in stack):
            out += bytes(int(x, 16) for x in re.findall(r'0x([0-9A-Fa-f]{2})', s.split(';')[0]))
    return bytes(out)


if __name__ == '__main__':
    src = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else SRC
    dst = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / 'build' / 'font8x8.inc'
    try:
        g, a = load_all(src)
    except ValueError as e:
        sys.exit(f'FONT SOURCE INVALID: {e}')
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(render(g, a), encoding='ascii')
    print(f'font: {len(g)} glyphs, {len(to_bytes(g))} bytes -> {dst}' + ''.join(f'; {len(x)} alternates for -D{sw}' for sw, x in sorted(a.items())))
