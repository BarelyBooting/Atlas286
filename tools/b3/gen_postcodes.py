#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""B3: generate (or check) the tables of docs/POST-CODES.md from the SOURCE, so the document cannot drift from the ROM.
    python tools/b3/gen_postcodes.py --write     rewrite the generated blocks of docs/POST-CODES.md
    python tools/b3/gen_postcodes.py --check     exit 1 if the document differs from what the source says
The sources of truth: the COND table in src/core/postcodes.asm (conditions) and the `POST 0xNN ; comment` lines of src/core/post.asm (progress checkpoints).
M17 (D129, D130): how a class F row ends is read from src/core/exc.asm too (exc_terminal): its entry stubs' rows end in exc_halt after EXC_BEEPS patterns, every other one in post_fatal.
Message texts are read from the `label: db '...'` lines anywhere under src/. Nothing is typed here."""
import re, sys, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import uxpbranch
DOC = ROOT / 'docs' / 'POST-CODES.md'
B1, E1 = '<!-- BEGIN GENERATED: conditions -->', '<!-- END GENERATED: conditions -->'
B2, E2 = '<!-- BEGIN GENERATED: checkpoints -->', '<!-- END GENERATED: checkpoints -->'

def src_files():
    return sorted(p for p in (ROOT / 'src').rglob('*') if p.suffix in ('.asm', '.inc'))

def labels(no_uxp=False, no_uxp2=False, no_fps1=None):
    """label -> message text (CR LF 0 removed). Reads `name: db 'text', 13, 10, 0` (single line). M15 UXP: only the lines the build assembles as far as
    M15_NO_UXP decides it (tools/uxpbranch.py); the document describes the FULL build (no_uxp=False). no_uxp=True gives the group-off texts (tests only).
    M15 UXP2: no_uxp2 likewise for M15_NO_UXP2 (tests only).
    M17 FPS-1: no_fps1 is passed to uxpbranch as it is (None: M17_NO_FPS1 blocks followed for nesting only, as before; generate() passes False)."""
    out = {}
    for p in src_files():
        for line in uxpbranch.assembled_text(p.read_text(encoding='utf-8', errors='replace'), no_uxp, no_uxp2, no_fps1=no_fps1).splitlines():
            m = re.match(r'^([A-Za-z_][A-Za-z0-9_]*):\s*db\s+(.*)$', line)
            if not m or not m.group(1).startswith('s_'):
                continue
            body = m.group(2).split(';')[0] if "'" not in m.group(2).split(';')[0][-1:] else m.group(2)
            txt = ''
            for tok in re.finditer(r"'((?:[^']|'')*)'|\"([^\"]*)\"|(\d+)", m.group(2)):
                if tok.group(1) is not None: txt += tok.group(1)
                elif tok.group(2) is not None: txt += tok.group(2)
                elif int(tok.group(3)) in (13, 10, 0): pass
                else: txt += '<%s>' % tok.group(3)
            out[m.group(1)] = txt
    return out

def conditions(no_fps1=None):
    """the COND rows of src/core/postcodes.asm. no_fps1=None (the default): every COND line of the file, both branches of the M17_NO_FPS1 block
    (test_b3 S3 counts the lines and forces the M16 seek rows on the M16 build). no_fps1=False / True: only the rows that build assembles
    (tools/uxpbranch.py decides the block); generate() passes False, so the document lists the FULL build's rows and not E3h-E6h of the M16 one."""
    text = (ROOT / 'src/core/postcodes.asm').read_text(encoding='utf-8')
    if no_fps1 is not None:
        text = uxpbranch.assembled_text(text, False, False, no_fps1=no_fps1)
    rows = []
    for m in re.finditer(r"^\s+COND\s+0x([0-9A-Fa-f]{2}),\s*'([FN])',\s*0x([0-9A-Fa-f]{2}),\s*(\d),\s*(\w+),\s*'([^']*)'\s*;\s*when:\s*(.*?)\s*$", text, re.M):
        rows.append(dict(code=int(m.group(1), 16), cls=m.group(2), beeps=int(m.group(3), 16), early=int(m.group(4)), label=m.group(5), id=m.group(6), when=m.group(7)))
    return rows

def exc_terminal(text=None):
    """M17 (D129): the bounded terminal path of src/core/exc.asm, read from the source, never typed.  -> {'labels': message labels its entry stubs pass, 'beeps': EXC_BEEPS}.
    The rows whose COND label is one of these do not end in post_fatal: the pattern EXC_BEEPS times, then NMI masked, CLI, exc_halt: HLT / JMP exc_halt.
    Refuses (ValueError) an exc.asm whose halt it cannot see: no exc_halt label, no HLT and JMP exc_halt after it, or no NMI mask (OUT 70h) and CLI just before it."""
    if text is None: text = (ROOT / 'src/core/exc.asm').read_text(encoding='utf-8')
    # D141 (2026-10-23): exc06 now starts with the reset-vector check, so a stub's mov bl / mov si pair may follow other lines; the nearest pair after
    # each excNN: label is that stub's (exc00's pair comes before exc06's label, so a stub never takes the next one's)
    labels = set(re.findall(r'(?ms)^exc[0-9A-Fa-f]{2}:(?:(?!^exc[0-9A-Fa-f]{2}:).)*?\bmov bl, 0x[0-9A-Fa-f]{2}\s*\r?\n\s+mov si, (s_\w+)', text))
    n = re.search(r'(?m)^EXC_BEEPS\s+equ\s+(\d+)', text)
    h = re.search(r'(?m)^exc_halt:', text)
    if not (labels and n and h): raise ValueError('src/core/exc.asm: no entry stubs, EXC_BEEPS or exc_halt label: the bounded path cannot be described')
    after, before = text[h.end():h.end() + 400], text[max(0, h.start() - 400):h.start()]
    if not (re.search(r'(?m)^\s+hlt\b', after) and re.search(r'(?m)^\s+jmp\s+(short\s+)?exc_halt\b', after)):
        raise ValueError('src/core/exc.asm: exc_halt is not HLT / JMP exc_halt')
    if not (re.search(r'(?m)^\s+out 0x70, al', before) and re.search(r'(?m)^\s+cli\s*(;.*)?\n(%endif\s*\n)?\Z', before)):
        raise ValueError('src/core/exc.asm: no NMI mask (OUT 70h) and CLI just before exc_halt')
    return {'labels': labels, 'beeps': int(n.group(1))}

def fatal_cell(r, exc):
    """the Class cell: how the row ends (class N: POST goes on)"""
    if r['cls'] != 'F': return 'non-fatal (continues)'
    if r['label'] in exc['labels']:
        return 'fatal: the pattern %d times, then NMI masked, CLI, HLT for ever (exc_halt; M17 D129)' % exc['beeps']
    return 'fatal: halts silent, interrupts off (post_fatal)' if r['beeps'] == 0 else 'fatal: the pattern for ever, interrupts off (post_fatal)'

def beeps(b):
    if b == 0: return 'none (silent)'
    l, s = b >> 4, b & 15
    return ', '.join(x for x in ((f'{l} long' if l else ''), (f'{s} short' if s else '')) if x)

def render_conditions(rows, labs, exc=None):
    if exc is None: exc = exc_terminal()
    out = ['| Code | Id | Class | Beeps | Screen text | Serial line | When |', '|---|---|---|---|---|---|---|']
    for r in sorted(rows, key=lambda r: -r['code']):
        # a row with no table text: an EARLY row has none because nothing can print yet; any other such row is reported by its own code, which prints
        # its own text (2026-12-21: DFh CMOS-W on ibm5170 was given the early wording, which is false for it: it has a screen line, quoted under When)
        if r['label'] != '0': txt = '`' + labs[r['label']] + '`'
        elif r['early']: txt = '(none: no stack, RAM or video yet)'
        else: txt = '(not in this table: printed by the code that reports it; see When)'
        ser = 'none (before the serial port is set up)' if r['early'] else '`POSTERR %02X %s %s`' % (r['code'], r['cls'], r['id'])
        out.append('| %02Xh | %s | %s | %s | %s | %s | %s |' % (r['code'], r['id'], fatal_cell(r, exc), beeps(r['beeps']), txt, ser, r['when']))
    return '\n'.join(out)

def checkpoints():
    rows = []
    for m in re.finditer(r'^\s+POST 0x([0-9A-Fa-f]{2})\s*(?:;\s*(.*?))?\s*$', (ROOT / 'src/core/post.asm').read_text(encoding='utf-8'), re.M):
        rows.append((int(m.group(1), 16), m.group(2) or ''))
    return rows

def render_checkpoints(rows):
    out = ['| Code | Meaning (comment on the `POST` line in src/core/post.asm) |', '|---|---|']
    seen = set()
    for code, c in rows:
        if code in seen or code >= 0xE0: continue          # F-range / E-range codes are conditions (table above)
        seen.add(code)
        out.append('| %02Xh | %s |' % (code, c.replace('|', '/')))
    return '\n'.join(out)

def generate():
    labs = labels(no_fps1=False)           # M17 FPS-1: the FULL build decides M17_NO_FPS1 (False), so the M16 seek rows E3h-E6h are not listed
    return render_conditions(conditions(no_fps1=False), labs), render_checkpoints(checkpoints())

def current_blocks(doc):
    def blk(b, e):
        i, j = doc.index(b) + len(b), doc.index(e)
        return doc[i:j].strip('\n')
    return blk(B1, E1), blk(B2, E2)

if __name__ == '__main__':
    t1, t2 = generate()
    doc = DOC.read_text(encoding='utf-8')
    if '--write' in sys.argv:
        for b, e, t in ((B1, E1, t1), (B2, E2, t2)):
            i, j = doc.index(b) + len(b), doc.index(e)
            doc = doc[:i] + '\n' + t + '\n' + doc[j:]
        DOC.write_text(doc, encoding='utf-8', newline='\n')
        print('written', DOC)
    else:
        c1, c2 = current_blocks(doc)
        ok = (c1 == t1 and c2 == t2)
        print('OK: docs/POST-CODES.md matches the source' if ok else 'DIFFERS: run python tools/b3/gen_postcodes.py --write')
        sys.exit(0 if ok else 1)
