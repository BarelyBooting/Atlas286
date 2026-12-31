# SPDX-License-Identifier: MIT
"""Where Setup's pages, items and fixed lines are, read from src/setup/setup.asm (the field tables through tools/mkhelp.py), so a suite names an item by its
label and never by a page number, a count of Down keys or a screen row (0.94: the pages and the order of their items changed).

    nav = SetupNav('pb686')                the board decides whether there is a "CPU speed" row
    nav.keys('Boot order')                 the keys from the Standard page's first item: Tab per page, Down per item
    nav.keys('Date (month/day/year)', 1)   its second field (the day)
    nav.row('Boot order')                  its screen row; nav.page('Exit') = the page's number; nav.value(screen, 'Boot order', attrs) = the text beside it
    nav.STATUS, nav.HELP, nav.KEYS         the status line, the first of the two help rows, the key bar
"""
import pathlib, re, sys
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import mkhelp
TAB, DN = 0x0F09, 0x5000
BODY = 4                                                     # the first row of a page (V_... draw code: 4 + the line)


class SetupNav:
    KEYS = 24

    def __init__(self, board='pb686', src=None):
        path = pathlib.Path(src or ROOT / 'src/setup/setup.asm')
        self.setup = mkhelp.read_setup(path, board)
        text = self.setup['text']
        num = lambda n: int(re.search(r'^%s\s+equ\s+(\d+)' % n, text, re.M).group(1))
        self.STATUS, self.HELP, self.VCOL = num('ST_ROW'), num('HP_ROW'), num('VCOL')
        self.pages = [self.setup['labels'][p].strip() for p, _ in self.setup['pages']]
        self.items = [(p, i, lab, int(f[4], 0)) for p, i, lab, f in mkhelp.item_list(self.setup)]
        if len(self.items) < 10 or len(self.pages) < 2: raise RuntimeError('no Setup items found in %s' % path)

    def page(self, name): return self.pages.index(name)
    def labels(self, page): return [(lab, BODY + (pl & 15)) for p, i, lab, pl in self.items if p == (page if isinstance(page, int) else self.page(page))]

    def find(self, label, field=0):
        m = [(p, i, pl) for p, i, lab, pl in self.items if lab.strip() == label]
        if not m: raise KeyError('Setup has no item %r' % label)
        return m[field]

    def keys(self, label, field=0):
        p, i, _ = self.find(label, field)
        return [TAB] * p + [DN] * i

    def checked_keys(self, label, img, syms, cmos):
        """keys(label), after driving them on `img` and finding the cursor on that row. Keys made for another board's pages land on another item
        (0.95 put a Chipset page before Exit on 86box-neat), and the rows that follow then pass or fail without testing what they say."""
        import test_setup as TS                                 # here: test_setup imports this module
        from screen import Screen, setup_any, setup_attrs
        k = self.keys(label)
        m, out = TS.run(img, syms, bytearray(cmos), k)
        scr = Screen.read(m)
        sel = [r for r in range(BODY, self.STATUS) if scr.attr(r, 4) == setup_attrs()[1]]
        got = [scr.row_text(r, setup_any()).strip() for r in sel]
        if out != 'waiting-for-key' or sel != [self.row(label)] or label not in got[0]:
            raise RuntimeError('Setup keys for %r landed elsewhere (%s, cursor rows %s: %s): is SetupNav built for the image\'s board?' % (label, out, sel, got))
        return k

    def row(self, label): return BODY + (self.find(label)[2] & 15)
    def value(self, scr, label, attrs): return scr.row_text(self.row(label), attrs)[self.VCOL:78].strip()
