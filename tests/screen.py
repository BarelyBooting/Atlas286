# SPDX-License-Identifier: MIT
"""Shared text-screen reader for the Unicorn tests (M12, D63 item 2: the F1 lesson).

F1 was a real ROM bug that no test saw because the Setup test compared CHARACTERS only (the model text was drawn with attribute 00 beside 1F cells).
So every screen read here returns (character, attribute) cells, and:

  * Screen.has(needle, attr)   a POSITIVE assertion: the needle is on screen AND every cell of one occurrence has the given attribute.
                               `attr` is REQUIRED: an int, or CLEAR (= the attribute of the screen's blank cells, i.e. what the ROM's mode-set clear wrote;
                               the teletype keeps the attribute under it, so POST text must show it), or a set/tuple of ints.
  * Screen.lacks(needle)       a NEGATIVE assertion: the characters are absent whatever their attribute (an invisible 00-attribute message is still printed).
  * Screen.text_noattr(reason) / Screen.rows_noattr(reason): text-only reads. An explicit, named opt-out: `reason` (>= 12 characters, says why no attribute
                               contract exists or why attributes are not what is being tested) is REQUIRED and recorded in OPT_OUTS.
  * `needle in screen`, `screen[...]` and iteration raise TypeError: there is no implicit text-only path.
tests/test_screen_asserts.py is the guard (no raw `[0::2]` video reads outside this module).  Expected Setup attributes come from src/setup/setup.asm itself
(setup_attrs), never typed numbers.  Evidence label U (the cells of the Unicorn model's video memory), no iron.
"""
import re, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
OPT_OUTS = []          # (reason, caller) of every text_noattr / rows_noattr call in this process


class _Clear:
    def __repr__(self): return 'CLEAR'
CLEAR = _Clear()


def _read(m, base, n):
    if hasattr(m, 'mem'): return bytes(m.mem(base, n))
    return bytes(m.uc.mem_read(base, n))


class Screen:
    def __init__(self, raw, cols=80, rows=25):
        self.raw, self.cols, self.rows = bytes(raw), cols, rows

    # ---- construction
    @classmethod
    def read(cls, m, base=0xB8000, rows=25, cols=80):
        return cls(_read(m, base, rows * cols * 2), cols, rows)

    # ---- cells
    def cell(self, r, c):
        i = (r * self.cols + c) * 2
        return chr(self.raw[i]), self.raw[i + 1]

    def row_cells(self, r):
        return [self.cell(r, c) for c in range(self.cols)]

    def attr(self, r, c): return self.raw[(r * self.cols + c) * 2 + 1]

    def clear_attr(self):
        """the attribute of the screen's blank cells (char 20h or 00h): the most common one; None if there is no blank cell"""
        n = {}
        for i in range(0, len(self.raw), 2):
            if self.raw[i] in (0x20, 0x00): n[self.raw[i + 1]] = n.get(self.raw[i + 1], 0) + 1
        return max(n, key=n.get) if n else None

    def _chars(self):
        return bytes(self.raw[0::2])           # screen-textonly: internal; the public text paths are has / lacks / text_noattr

    def _want(self, attr):
        if attr is CLEAR:
            ca = self.clear_attr()
            return {ca} if ca is not None else set()
        if isinstance(attr, int): return {attr}
        return set(attr)

    # ---- assertions
    def where(self, needle, attr):
        """row/col of the first occurrence of `needle` (a str or bytes, within ONE row) whose cells ALL carry an attribute in `attr`; None if absent or wrong attribute"""
        nb = needle.encode('latin1') if isinstance(needle, str) else bytes(needle)
        want = self._want(attr)
        for r in range(self.rows):
            line = self._chars()[r * self.cols:(r + 1) * self.cols]
            i = line.find(nb)
            while i >= 0:
                if all(self.attr(r, i + k) in want for k in range(len(nb))): return (r, i)
                i = line.find(nb, i + 1)
        return None

    def has(self, needle, attr):
        """positive assertion: characters AND attribute (see module docstring). A needle that spans rows is not supported: use has_flow."""
        return self.where(needle, attr) is not None

    def has_flow(self, needle, attr):
        """like has, for a needle that may wrap across row boundaries (searches the whole screen as one string)"""
        nb = needle.encode('latin1') if isinstance(needle, str) else bytes(needle)
        want = self._want(attr); ch = self._chars(); i = ch.find(nb)
        while i >= 0:
            if all(self.raw[(i + k) * 2 + 1] in want for k in range(len(nb))): return True
            i = ch.find(nb, i + 1)
        return False

    def lacks(self, needle):
        """negative assertion: the characters are absent on the whole screen, whatever their attribute"""
        nb = needle.encode('latin1') if isinstance(needle, str) else bytes(needle)
        return nb not in self._chars()

    def wrong_attr(self, needle, attr):
        """the needle IS present as characters but no occurrence has the wanted attribute (the F1 defect shape); used by RED fixtures"""
        nb = needle.encode('latin1') if isinstance(needle, str) else bytes(needle)
        return nb in self._chars() and not self.has_flow(needle, attr)

    def same_cells(self, other, skip_rows=0):
        """two screens are identical in characters AND attributes from row `skip_rows` on"""
        k = skip_rows * self.cols * 2
        return self.raw[k:] == other.raw[k:]

    def row_text(self, r, attr, a=0, b=None, codec='latin1'):
        """row `r`, columns [a, b), as text; every NON-BLANK cell whose attribute is not in `attr` is returned as NUL (so any text comparison on it fails: characters
        AND attribute are checked in one read). Blank cells (20h/00h) are not checked: a blank has no glyph. `attr` is required (int, CLEAR or a set)."""
        want = self._want(attr); b = self.cols if b is None else b
        out = bytearray()
        for c in range(a, b):
            ch, at = self.cell(r, c)
            out.append(ord(ch) if (ch in ' \x00' or at in want) else 0)
        return bytes(out).decode(codec, 'replace')

    def rows_text(self, attr, r0=0, r1=None, a=0, b=None):
        return [self.row_text(r, attr, a, b) for r in range(r0, self.rows if r1 is None else r1)]

    # ---- explicit text-only opt-outs (reason REQUIRED)
    def text_noattr(self, reason, codec='latin1'):
        _opt_out(reason); return self._chars().decode(codec, 'replace')

    def bytes_noattr(self, reason):
        _opt_out(reason); return self._chars()

    def rows_noattr(self, reason, codec='latin1'):
        _opt_out(reason); ch = self._chars()
        return [ch[r * self.cols:(r + 1) * self.cols].decode(codec, 'replace') for r in range(self.rows)]

    def __contains__(self, x): raise TypeError('Screen: `in` is a text-only read; use .has(needle, attr) / .lacks(needle) / .text_noattr(reason)')
    def __getitem__(self, k): raise TypeError('Screen: indexing is a text-only read; use .row_cells(r) / .text_noattr(reason)')
    def __iter__(self): raise TypeError('Screen: iteration is a text-only read; use .rows_noattr(reason)')


def _opt_out(reason):
    if not isinstance(reason, str) or len(reason.strip()) < 12:
        raise ValueError('a text-only screen read needs a reason of at least 12 characters (why is there no attribute contract here?)')
    import inspect
    f = inspect.stack()[2]
    OPT_OUTS.append((reason, '%s:%d' % (pathlib.Path(f.filename).name, f.lineno)))


# ---- expected Setup attributes, derived from the ROM source (never typed in a test)
def setup_attrs(mono=False):
    """(normal, selected, title) attribute of Setup, parsed from `mov byte [V_AN|V_AS|V_AT], imm` in src/setup/setup.asm; colour block first, then the mono block"""
    src = (ROOT / 'src' / 'setup' / 'setup.asm').read_text(encoding='latin1')
    blocks = []
    for name in ('V_AN', 'V_AS', 'V_AT'):
        blocks.append([int(v, 0) for v in re.findall(r'mov byte \[%s\], (0x[0-9A-Fa-f]+)' % name, src)])
    if not all(len(b) == 2 for b in blocks):
        raise RuntimeError('setup.asm no longer sets V_AN/V_AS/V_AT exactly once per video class (colour, mono): %r' % blocks)
    i = 1 if mono else 0
    return tuple(b[i] for b in blocks)


def setup_any(mono=False):
    """every attribute Setup draws text with (normal, selected, title): the set a Setup text row must belong to"""
    return set(setup_attrs(mono))
