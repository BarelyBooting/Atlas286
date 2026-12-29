# SPDX-License-Identifier: MIT
"""0.94: chooses the phrases at the end of src/setup/help.txt.

The ROM keeps a text that Setup or the POST screen draws with its repeated parts as one byte each (tools/mkhelp.py packs them, vstr in setup.asm writes them
out). Which parts pay is a search, not a judgement: grow a set of up to 128 strings, always by the one that
saves the most, then swap members as long as that saves more. A phrase may hold shorter phrases.
The texts are those of one board, the tightest, because a phrase only another board uses costs every board its bytes.

    python tools/help_phrases.py [--board ht22-untested] [--write]      prints the list, or puts it into help.txt
"""
import argparse, pathlib, re, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import mkhelp

P = mkhelp.ROOT / 'src/setup/help.txt'


def texts(board):
    setup = mkhelp.read_setup(str(mkhelp.ROOT / 'src/setup/setup.asm'), board)
    r = mkhelp.resolve(P.read_text(encoding='utf-8'), setup, board)
    return [t for rec in list(r['chosen'].values()) + list(r['schosen'].values()) for t in rec['text']] + [mkhelp.arrows(t) for t in mkhelp.ustrings(setup).values()]


def cost(T, ph):
    return sum(len(mkhelp.pack(t, ph)) + 1 for t in T) + sum(len(p) + 1 for p in mkhelp.phrase_table(ph))


def candidates(T, ph):
    """strings that stand next to each other in the packed texts more than once, with what one code for them would save at a guess"""
    cnt = {}
    for w in [mkhelp.pack(t, ph) for t in T] + mkhelp.phrase_table(ph):
        for n in range(2, 9):
            for i in range(len(w) - n + 1):
                cnt[w[i:i + n]] = cnt.get(w[i:i + n], 0) + 1
    plain = lambda s: ''.join(ph[ord(c) - 0x80] if c > '\x7f' else c for c in s)
    out = sorted(((c * (len(s) - 1) - len(s) - 1, s) for s, c in cnt.items() if c > 1), key=lambda x: (-x[0], x[1]))
    seen, r = set(ph), []
    for g, s in out:
        p = plain(s)
        if g > 0 and p not in seen and min(p) >= ' ' and '"' not in p and "'" not in p:
            seen.add(p)
            r.append(p)
    return r


def search(T):
    ph = []
    while len(ph) < 128:                                 # grow: the best of the dozen most promising, by what the texts then cost
        c = candidates(T, ph)[:12]
        if not c:
            break
        ph.append(min(c, key=lambda p: (cost(T, ph + [p]), p)))
    now, stale = cost(T, ph), 0
    while stale < 2:                                     # swap: each phrase in turn against the best newcomer
        stale += 1
        for p in list(ph):
            q = [x for x in ph if x != p]
            less = cost(T, q)
            new = [(cost(T, q + [x]), x) for x in candidates(T, q)[:6]] if less - now < 14 else []
            k, x = min(new + [(less, None)], key=lambda v: (v[0], v[1] or ''))
            if k < now:
                ph, now, stale = q + ([x] if x else []), k, 0
    use = {p: 0 for p in ph}                             # the ones used most stand first: vstr walks the table
    for w in [mkhelp.pack(t, ph) for t in T] + mkhelp.phrase_table(ph):
        for c in w:
            if c > '\x7f':
                use[ph[ord(c) - 0x80]] += 1
    return sorted(ph, key=lambda p: (-use[p], p))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--board', default='ht22-untested')
    ap.add_argument('--write', action='store_true')
    a = ap.parse_args()
    T = texts(a.board)
    raw = P.read_bytes().decode('utf-8')
    ph = search(T)
    print('%d texts: %d bytes plain, %d with the phrases of help.txt, %d with these %d' % (len(T), cost(T, []), cost(T, mkhelp.phrases(raw)), cost(T, ph), len(ph)), file=sys.stderr)
    out = ['= "%s"' % p for p in ph]
    if not a.write:
        print('\n'.join(out))
        return
    nl = '\r\n' if '\r\n' in raw else '\n'
    keep = [ln for ln in raw.split(nl) if not ln.startswith('= "')]
    while keep and not keep[-1].strip():
        keep.pop()
    P.write_bytes((nl.join(keep + out) + nl).encode('utf-8'))


if __name__ == '__main__':
    main()
