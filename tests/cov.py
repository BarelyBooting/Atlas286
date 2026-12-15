# SPDX-License-Identifier: MIT
"""M17 T2-2 (D121): execution coverage of the F000 ROM, from the blocks tests/harness.py records (env ATLAS_COV, or cov_attach(sink=...) in-process).
A REPORT, not a gate: nothing here decides a release.  tests/test_cov.py is the suite (its own checks, and --s0 for the whole S0 set).

    labels(board)          -> [(offset, name)] of the .text section of build/<board>/symbols.map (code AND data labels; nasm gives no kind)
    load(dir)              -> {image key: {board, defs, blocks:set}} merged from every <suite>-<pid>.json in dir, plus the per-key suite list
    covered(blocks)        -> set of F000 offsets inside an executed block
    analyse(img, syms_map_text, blocks, inv) -> dict with the per-symbol rows, the unreached error-path labels and the entry-list rows
    report_md(...)         -> the markdown of results/coverage/<commit>.md

Error-path labels are found by NAME (ERR_RE below): a heuristic, stated in the report. A label is 'reached' when its address is the first byte of an executed
instruction or lies inside an executed block (labels of data are never reached; strings s_* and the fixed TABLE labels are left out of the error list)."""
import re, json, pathlib, collections, bisect

ROOT = pathlib.Path(__file__).resolve().parent.parent
ERR_RE = re.compile(r'(err|fail|bad|halt|fatal|abort|timeout|tmo|\bto\d*$|refus|invalid|unsup|nomem|lost|stuck|retry|giveup|absent|nodev|noboot|\.nb$|\.e\d*$|panic|wd_?abort|short)', re.I)


def labels_from_map(text):
    """the .text section of a nasm map: '   Real   Virtual   Name' rows (hex offsets) -> sorted [(offset, name)]"""
    out, on = [], False
    for line in text.splitlines():
        if line.startswith('---- Section .text'): on = True; continue
        if on and line.startswith('---- Section'): break
        if not on: continue
        m = re.match(r'\s*([0-9A-Fa-f]+)\s+([0-9A-Fa-f]+)\s+(\S+)\s*$', line)
        if m: out.append((int(m.group(1), 16), m.group(3)))
    return sorted(out)


def map_text(board):
    import json as _j
    cfg = _j.loads((ROOT / 'boards' / board / 'board.json').read_text())
    return (ROOT / 'build' / cfg['name'] / 'symbols.map').read_text()


def load(d):
    """merge every coverage file of a directory -> ({key: {board, defs, blocks:set}}, {key: [suite names]}, n_files)"""
    agg, who, n = {}, collections.defaultdict(set), 0
    for p in sorted(pathlib.Path(d).glob('*.json')):
        try: doc = json.loads(p.read_text())
        except Exception: continue
        n += 1
        suite = p.stem.rsplit('-', 1)[0]
        for k, v in doc.items():
            e = agg.setdefault(k, {'board': v.get('board', '?'), 'defs': v.get('defs', []), 'blocks': set()})
            e['blocks'].update(tuple(b) for b in v['blocks'])
            who[k].add(suite)
    return agg, {k: sorted(v) for k, v in who.items()}, n


def covered(blocks):
    s = set()
    for a, n in blocks:
        s.update(range(a, min(a + n, 0x10000)))
    return s


def starts(blocks): return {a for a, _ in blocks}


def analyse(img, mtext, blocks, inv):
    """img: the 64 KB image; mtext: its symbols.map; blocks: {(off, size)}; inv: tools/fixedmap.inventory()[0].  -> dict"""
    cov = covered(blocks)
    labs = labels_from_map(mtext)
    names = {n: a for a, n in labs}
    tops = [(a, n) for a, n in labs if '.' not in n]                      # global labels (nasm local labels are global.local; ..@ macro labels have dots too)
    tkeys = [a for a, _ in tops]
    rows = []
    for i, (a, n) in enumerate(tops):
        end = tops[i + 1][0] if i + 1 < len(tops) else 0x10000
        if end <= a: end = a + 1
        nonff = sum(1 for o in range(a, end) if img[o] != 0xFF)
        cb = sum(1 for o in range(a, end) if o in cov)
        loc = [(la, ln) for la, ln in labs if ln.startswith(n + '.') and a <= la < end]
        rows.append(dict(name=n, addr=a, end=end, size=nonff, cov=cb, hit=a in cov, loc=len(loc), loc_hit=sum(1 for la, _ in loc if la in cov)))
    tables = {d['name'] for d in inv.values() if d['kind'] == 'TABLE'}
    def owner(a):
        i = bisect.bisect_right(tkeys, a) - 1
        return tops[i][1] if i >= 0 else '?'
    err = [(a, n) for a, n in labs if a not in cov and ERR_RE.search(n.split('.')[-1] if '.' in n else n) and not n.startswith(('s_', '..@')) and n not in tables
           and not n.split('.')[-1].startswith('s_')]
    # an error label inside a routine that never ran at all is listed apart: the routine is the gap, not its error branch
    run = {r['name'] for r in rows if r['cov']}
    err_rows = [dict(name=n, addr=a, owner=owner(a), owner_ran=owner(a) in run) for a, n in err]
    ent = []
    for a, d in sorted(inv.items()):
        if d['kind'] != 'ENTRY': continue
        h = names.get(d['name'])
        ent.append(dict(addr=a, handler=d['name'], stub=a in cov, handler_hit=(h is not None and h in cov), haddr=h))
    code_bytes = sum(1 for b in img if b != 0xFF)
    return dict(rows=rows, err=err_rows, ent=ent, cov_bytes=len(cov), nonff=code_bytes, labels=len(labs), labels_hit=sum(1 for a, _ in labs if a in cov),
                tops=len(tops), tops_hit=sum(1 for r in rows if r['hit']), tops_any=sum(1 for r in rows if r['cov']), blocks=len(blocks))


def headline(board, A):
    return ('%s: %d of %d non-FFh bytes inside executed blocks (%.1f%%); %d of %d global labels entered, %d with any byte run; %d of %d labels of any kind reached; '
            '%d unreached error-path labels (%d inside routines that ran)' % (board, A['cov_bytes'], A['nonff'], 100.0 * A['cov_bytes'] / max(1, A['nonff']),
            A['tops_hit'], A['tops'], A['tops_any'], A['labels_hit'], A['labels'], len(A['err']), sum(1 for e in A['err'] if e['owner_ran'])))


def report_md(commit, date, cmd, per_board, scope_lines):
    """per_board: {board: (A, key, suites)}"""
    L = ['<!-- SPDX-License-Identifier: CC-BY-4.0 -->',
         '# Execution coverage of the F000 ROM, %s (M17 T2-2, D121)' % commit, '',
         'Generated %s by `%s`. Evidence label U (Unicorn). **A report, not a gate** (D121 T2-2: the unreached error-path list goes to a ticket list and is not a gate until it is triaged).' % (date, cmd), '',
         '## Headline', '']
    for b, (A, key, suites) in per_board.items():
        L.append('- ' + headline(b, A) + '. Image key `%s`, %d suites contributed.' % (key, len(suites)))
    L += ['', '## Scope and method', ''] + ['- ' + s for s in scope_lines] + [
        '- A block is recorded by a Unicorn UC_HOOK_BLOCK on F0000-FFFFF in every `harness.Machine` (tests/harness.py, env ATLAS_COV). A block counts whole from its first instruction, so a block cut short by `emu_stop`, an `until` address or a fault is a small over-count.',
        '- Only blocks of the candidate image (the `harness.build(())` image of each board, matched by sha1) are counted. Blocks of -DBUG_ / -DM15_NO_* / old images are counted apart (below) and never mixed in.',
        '- Suites that make their own `Uc` outside `harness.Machine`, or end with `os._exit`, contribute nothing.',
        '- "Bytes" are the non-FFh bytes of a global label\'s span (to the next global label); spans include tables and strings, so a percentage is a lower bound for code.',
        '- Error-path labels are picked by name (regex `%s` on the last label component), minus strings `s_*` and the fixed TABLE labels. A heuristic: triage decides which are real error paths.' % ERR_RE.pattern.replace('|', '\\|'), '']
    for b, (A, key, suites) in per_board.items():
        L += ['## %s' % b, '', '### F000 entry list (src/core/entries.asm ENTRY lines)', '', '| address | handler | stub at the fixed address executed | handler executed |', '|---|---|---|---|']
        for e in A['ent']:
            L.append('| F000:%04X | `%s` | %s | %s |' % (e['addr'], e['handler'], 'yes' if e['stub'] else '**no**', 'yes' if e['handler_hit'] else '**NO**'))
        L += ['', '### Unreached error-path labels (%d; the ticket list, untriaged)' % len(A['err']), '',
              '| label | F000 offset | routine | routine ran at all |', '|---|---|---|---|']
        for e in A['err']:
            L.append('| `%s` | %04X | `%s` | %s |' % (e['name'], e['addr'], e['owner'], 'yes' if e['owner_ran'] else 'no'))
        L += ['', '### Per global symbol (%d)' % len(A['rows']), '', '| symbol | F000 offset | entered | bytes run / non-FFh bytes | local labels reached |', '|---|---|---|---|---|']
        for r in A['rows']:
            L.append('| `%s` | %04X | %s | %d / %d | %d / %d |' % (r['name'], r['addr'], 'yes' if r['hit'] else 'no', r['cov'], r['size'], r['loc_hit'], r['loc']))
        L += ['', 'Suites that contributed blocks of this image: ' + ', '.join(suites) + '.', '']
    return '\n'.join(L) + '\n'
