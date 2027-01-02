# SPDX-License-Identifier: MIT
"""M15 UXP phase P: text, screen and prompt polish (switch M15_NO_UXP; D83; plan docs/M15-UXP-PHASE-P-PLAN.md). Unicorn (evidence U), NOT 86Box, NOT iron.

Usage: python tests/test_m15_uxp.py [pb686|86box-neat|both] [U1 ... U11]     (default: both boards, every row)

Rows (GREEN on the FULL build; a build that must make the same assertion FAIL = CAUGHT; 'L0' = -DM15_NO_UXP, the group off):
  U1  strings: every `label: db` pair of an `%ifdef M15_NO_UXP` block in src (old branch / FULL branch, DERIVED from the source, never typed) and every
      help text that mkhelp emits differently with the switch: the FULL text is in the FULL image and absent from the L0 image; the old text is in the L0
      image and occurs fewer times in FULL (a definition the FULL branch drops or aliases, UX-19, counts the same way). An empty population is a refusal.
  U3  UX-01: a stub video ROM (tests/fixtures/uxp_vrom.asm) takes INT 10h and leaves its sign-on at row 0: (a) text mode 3 on page 0: the sign-on is still
      there at INT 19h and the banner is below it; (b) graphics mode 12h: the mode set runs (the sign-on is wiped, as before); (c) mode 3 on page 1: the
      mode set runs; (d) INT 11h video bits after POST equal the L0 ones in (a) (equip_fix owns them).   BUG_M15_UXP_ALWAYS_MSET (a), BUG_M15_UXP_ANYMODE (b),
      BUG_M15_UXP_NOPAGE (c); L0 caught on (a)
  U4  POST-CODES: (a) in every M15_NO_UXP block a label's FULL definition FOLLOWS its group-off one (the rule that keeps a last-wins reader honest; per
      block, because board variants of a label in another %if are alternatives); driven both ways on a copy with one block reversed, which it must report; (b) every message text of docs/POST-CODES.md is
      in the FULL image, and a table generated from the L0 branch (gen_postcodes --no-uxp) is caught by the same check
  U5  UX-07: COM1 carries ONE `Memory test (...)` line (the final one), and every POST character printed after it still reaches COM1 (the mirror is put
      back).   BUG_M15_UXP_PROGMIR, BUG_M15_UXP_MIRLOST; L0 caught
  U6  UX-20: with the body focused the current page reads `[Standard]` in the title attribute; with the bar focused, `[Standard]` in reverse video
      BUG_M15_UXP_BRACKETBAR (the old rule); L0 caught
  U7  UX-26: a floppy A: nibble outside the table (7) shows `? (unknown)` in the value column.   BUG_M15_UXP_BLANKENUM; L0 caught
  U8  UX-27: the Exit page legend is `Up/Down select   Enter run ...`; the Standard page keeps `... Left/Right or Enter change ...`   BUG_M15_UXP_K1ALL
  U9  UX-28: Setup on the built-in CGA (tests/c1model.py, a card MODEL): no store into the text buffer while the display is enabled without a retrace
      read ('risky' = 0), Setup drew, and the display is enabled again when Setup waits for a key.   BUG_M15_UXP_NOSYNC, BUG_M15_UXP_LEFTOFF; L0 caught
  U10 UX-35: no keyboard: the reset line and KBD-NA, no enable line; a keyboard whose BAT fails (FA FC) and that refuses F4h: the reset line and
      `Keyboard enable (F4h): no answer, carrying on`.   BUG_M15_UXP_ENDUP (no keyboard), BUG_M15_UXP_ENSILENT (BAT fail); L0 caught
  U11 mkhelp: with -DM15_NO_UXP the generated help.inc has no hs_k1x and the old texts; without it hs_k1x and the new texts.   MKHELP_BUG=uxp; L0 caught
A build that cannot be built, or a run that does not reach its end point, is COULD-NOT-RUN, never PASS. Exit 1 on any FAIL, NOT CAUGHT or COULD-NOT-RUN."""
import sys, os, re, subprocess, tempfile, pathlib, collections
sys.path.insert(0, 'tests'); sys.path.insert(0, 'tools'); sys.path.insert(0, 'tools/b3')
from harness import *
import mkhelp
from screen import setup_any, Screen, CLEAR, setup_attrs, post_attrs
from setupnav import SetupNav

ROOT = pathlib.Path(__file__).resolve().parent.parent
BOARDS = ('pb686', '86box-neat')
args = sys.argv[1:]
boards = [a for a in args if a in BOARDS] or list(BOARDS)
rows = [a for a in args if re.fullmatch(r'U\d+', a)] or ['U1', 'U3', 'U4', 'U5', 'U6', 'U7', 'U8', 'U9', 'U10', 'U11']
L0 = ('-DM15_NO_UXP',)
tally = collections.Counter()
_B = {}


def B(defs, board):
    k = (tuple(defs), board)
    if k not in _B:
        try:
            _B[k] = build(tuple(defs), board=board)
        except SystemExit as e:
            print('     BUILD FAILED', board, defs, str(e)[-300:]); _B[k] = None
    return _B[k]


# ---------------------------------------------------------------- U1: the string pairs, read from the source
def db_bytes(body):
    """the bytes of a `db` operand list of quoted strings and numbers; None if it names a symbol (a build-time token)"""
    out, i = bytearray(), 0
    while i < len(body):                             # quote-aware: a ';' inside a string is text, outside it starts the comment
        c = body[i]
        if c in '\'"':
            j = body.index(c, i + 1)
            out += body[i + 1:j].encode('latin1'); i = j + 1
        elif c == ';':
            break
        elif c.isdigit():
            m = re.match(r'0x[0-9A-Fa-f]+|\d+', body[i:])
            out.append(int(m.group(0), 0) & 255); i += len(m.group(0))
        elif c.isalpha() or c == '_':
            return None                              # a build-time token (ATLAS_VERSION ...): not comparable byte for byte
        else:
            i += 1
    return bytes(out) or None


def uxp_blocks(text):
    """-> [(off_lines, full_lines, first line no)] for every %ifdef/%ifndef M15_NO_UXP block (nested %if blocks inside are kept as lines)"""
    lines, out, i = text.splitlines(), [], 0
    while i < len(lines):
        m = re.match(r'^\s*%(ifdef|ifndef)\s+M15_NO_UXP\b', lines[i])
        if not m:
            i += 1; continue
        start, depth, cur, a, b = i, 0, 0, [], []
        i += 1
        while i < len(lines):
            ln = lines[i]
            if re.match(r'^\s*%if', ln): depth += 1
            elif re.match(r'^\s*%endif', ln):
                if depth == 0: break
                depth -= 1
            elif re.match(r'^\s*%else', ln) and depth == 0:
                cur = 1; i += 1; continue
            (a if cur == 0 else b).append((i + 1, ln))
            i += 1
        off, full = (a, b) if m.group(1) == 'ifdef' else (b, a)
        out.append((off, full, start + 1))
        i += 1
    return out


def defs_in(lines):
    d = {}
    for n, ln in lines:
        m = re.match(r'^([A-Za-z_]\w*):\s*db\s+(.*)$', ln)
        if m: d[m.group(1)] = (n, db_bytes(m.group(2)))
    return d


def src_texts():
    return {p: p.read_text(encoding='utf-8') for p in sorted((ROOT / 'src').rglob('*')) if p.suffix in ('.asm', '.inc')}


def string_pairs():
    pairs = []
    for p, t in src_texts().items():
        for off, full, ln in uxp_blocks(t):
            o, f = defs_in(off), defs_in(full)
            for lab, (n, ob) in o.items():
                fb = f.get(lab, (None, None))[1]
                if ob is None: continue
                pairs.append(('%s:%d %s' % (p.relative_to(ROOT).as_posix(), n, lab), ob, fb))
    return pairs


def mkhelp_out(board, defs, bug=''):
    env = dict(os.environ, ATLAS_NASM_DEFS=' '.join(defs))
    env.pop('MKHELP_BUG', None)
    if bug: env['MKHELP_BUG'] = bug
    with tempfile.TemporaryDirectory() as d:
        r = subprocess.run([sys.executable, str(ROOT / 'tools/mkhelp.py'), '--board', board, '--out', d + '/h.inc'], env=env, capture_output=True, text=True)
        if r.returncode: return None
        return pathlib.Path(d + '/h.inc').read_text()


def help_strings(inc):
    return {m.group(1): mkhelp.expand(db_bytes(m.group(2)) or b'') or None for m in re.finditer(r'^(h[lms]_\w+):\s*db\s+(.*)$', inc or '', re.M)}


def u1(board, full_defs, off_defs):
    bf, bo = B(full_defs, board), B(off_defs, board)
    if bf is None or bo is None: return None
    F, O = mkhelp.expand(bf[0]), mkhelp.expand(bo[0])       # the help texts are packed in the image
    pairs = string_pairs()
    hf, ho = help_strings(mkhelp_out(board, full_defs)), help_strings(mkhelp_out(board, off_defs))
    # by text, not by label: a label is the row's number on its page, and the four rows of 0.96 go with this group, so the rows below them have other numbers
    tf, to = {v: k for k, v in hf.items() if v}, {v: k for k, v in ho.items() if v}
    pairs += [('help.inc ' + to[t], t, None) for t in sorted(set(to) - set(tf), key=to.get)] + [('help.inc ' + tf[t], None, t) for t in sorted(set(tf) - set(to), key=tf.get)]
    if not pairs: return False, 'REFUSED: no M15_NO_UXP string pair in src and no help text that differs with the switch (empty population)'
    bad, seen = [], 0
    for name, ob, fb in pairs:
        if fb is not None:
            if fb in F or fb in O: seen += 1
            if not (F.count(fb) > 0 and O.count(fb) == 0) and (fb in F or fb in O or ob in O):
                bad.append('%s: new text in FULL x%d, in L0 x%d' % (name, F.count(fb), O.count(fb)))
        if ob is not None and ob in O:
            seen += 1
            if not F.count(ob) < O.count(ob):
                bad.append('%s: old text in FULL x%d, in L0 x%d' % (name, F.count(ob), O.count(ob)))
    if not seen: return False, 'REFUSED: %d pairs, none assembled on %s' % (len(pairs), board)
    return not bad, '%d pairs (%d assembled here): %s' % (len(pairs), seen, '; '.join(bad[:6]) or 'every new text only in FULL, every old text fewer times in FULL')


# ---------------------------------------------------------------- U3: UX-01, a stub video ROM
def vrom(mode, page):
    with tempfile.TemporaryDirectory() as d:
        r = subprocess.run([NASM, '-f', 'bin', '-DVMODE=%d' % mode, '-DVPAGE=%d' % page, '-o', d + '/v.bin', str(ROOT / 'tests/fixtures/uxp_vrom.asm')],
                           capture_output=True, text=True)
        if r.returncode: raise SystemExit(r.stdout + r.stderr)
        b = bytearray(pathlib.Path(d + '/v.bin').read_bytes())
    b += bytes(2048 - len(b))
    b[-1] = (-sum(b[:-1])) & 255
    return bytes(b)


def post_with_vrom(board, defs, mode, page):
    b = B(defs, board)
    if b is None: return None
    img, sy = b
    m = Machine(img, sy, cmos_default())
    m.extra = [(0xC0000, vrom(mode, page)), (0xF0000 + sy['post_setup_hook'], bytes([0xC3]))]
    end = m.boot(0xF0000 + sy['int19'], max_insn=60_000_000)
    if end != (0xF000, sy['int19']): return None
    return m


def u3(board, defs):
    res = {}
    for tag, mode, page in (('a', 3, 0), ('b', 0x12, 0), ('c', 3, 1)):
        m = post_with_vrom(board, defs, mode, page)
        if m is None: return None
        s = Screen.read(m)
        res[tag] = (s.where('UXPVROM', 0x07), s.where('Atlas 286 BIOS v', {0x07, post_attrs()[0]}), m.mem(0x410, 1)[0] & 0x30)
    a, b, c = res['a'], res['b'], res['c']
    ok_a = a[0] == (0, 0) and a[1] is not None and a[1][0] >= 1
    ok_b = b[0] is None and b[1] is not None
    ok_c = c[0] is None and c[1] is not None
    return {'a': (ok_a, 'mode 3 page 0: sign-on at %s, banner at %s' % (a[0], a[1])),
            'b': (ok_b, 'mode 12h: sign-on at %s (wiped = None), banner at %s' % (b[0], b[1])),
            'c': (ok_c, 'mode 3 page 1: sign-on at %s (wiped = None), banner at %s' % (c[0], c[1])),
            'bits': a[2]}


# ---------------------------------------------------------------- U4: POST-CODES
def order_violations(texts):
    """a label defined in both branches of an M15_NO_UXP block whose FULL definition comes FIRST (a last-wins reader would take the group-off text).
    Per block, because a label may also have board variants in another %if (u_nospeed): those are alternatives, not a second definition in one build."""
    bad = []
    for p, t in texts.items():
        for off, full, ln0 in uxp_blocks(t):
            o = defs_in(off)
            for lab, (n, _) in defs_in(full).items():
                if lab in o and n < o[lab][0]:
                    bad.append('%s:%d %s (FULL definition at line %d before the group-off one at %d)' % (p.name, ln0, lab, n, o[lab][0]))
    return bad


def reversed_copy(texts):
    """one M15_NO_UXP block with a definition in both branches, written the other way round (FULL first)"""
    for p, t in texts.items():
        lines = t.splitlines()
        for off, full, ln0 in uxp_blocks(t):
            if set(defs_in(off)) & set(defs_in(full)):
                last = max(n for n, _ in off + full)      # 1-based number of the block's last body line; its %endif is the next line
                new = ['%ifndef M15_NO_UXP'] + [l for _, l in full] + ['%else'] + [l for _, l in off]      # FULL first: the wrong order
                c = dict(texts); c[p] = '\n'.join(lines[:ln0 - 1] + new + lines[last:]) + '\n'
                return c, '%s:%d' % (p.name, ln0)
    return None, None


def doc_texts(table):
    return [m.group(1) for m in re.finditer(r'^\|[^|]*\|[^|]*\|[^|]*\|[^|]*\| `([^`]*)` \|', table, re.M)]


def doc_missing(table, img):
    return [t for t in doc_texts(table) if '<' not in t and t.encode('latin1') not in img]


def u4(board):
    texts = src_texts()
    bad = order_violations(texts)
    rc, where = reversed_copy(texts)
    caught = rc is not None and len(order_violations(rc)) > len(bad)
    a = (not bad and caught, 'violations %s; a copy with the block at %s reversed: %s' % (bad[:3] or 'none', where, 'CAUGHT' if caught else 'NOT CAUGHT (or no block with a pair: empty population)'))
    bf = B((), board)
    if bf is None: return None
    import gen_postcodes as G
    t1, _ = G.current_blocks((ROOT / 'docs/POST-CODES.md').read_text(encoding='utf-8'))
    miss = doc_missing(t1, bf[0])
    try:
        g_off = G.render_conditions(G.conditions(), G.labels(no_uxp=True))
        miss_off = doc_missing(g_off, bf[0])
        red = 'a table from the L0 branch: %d texts not in the FULL image (CAUGHT)' % len(miss_off) if miss_off else 'a table from the L0 branch: nothing missing (NOT CAUGHT)'
        red_ok = bool(miss_off)
    except TypeError as e:
        red, red_ok = 'gen_postcodes has no L0 switch (labels(no_uxp=...)): %s' % e, False
    b = (not miss and red_ok and len(doc_texts(t1)) > 0, '%d doc texts, missing from the FULL image: %s; %s' % (len(doc_texts(t1)), miss[:3] or 'none', red))
    return {'a': a, 'b': b}


# ---------------------------------------------------------------- U5: UX-07, the serial mirror
def u5(board, defs):
    import test_m11_serial as S
    b = B(defs, board)
    if b is None: return None
    img, sy = b
    u = S.Uart(0x3F8, '16550')
    m = S.M11(img, sy, cmos_default(), ram_kb=640, uarts=[u])
    scr = []
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, a, s, d: scr.append(uc.reg_read(UC_X86_REG_AX) & 255), None, 0xF0000 + sy['putc'], 0xF0000 + sy['putc'])
    m.boot(0xF0000 + sy['post_setup_hook'], max_insn=60_000_000)
    tx, st = bytes(u.tx), bytes(scr)
    n = tx.count(b'Memory test (')
    k = st.rfind(b' KB OK\r\n')
    if k < 0 or n == 0: return False, 'no memory test line (screen %d, COM1 %d)' % (st.count(b'Memory test ('), n)
    after = st[k + 8:]
    rest = after.replace(b'\r', b'').split(b'\n')
    lost = [l for l in rest if l and l not in tx]
    return n == 1 and not lost, 'COM1: %d memory-test line(s) (screen redraws %d); POST lines after it missing on COM1: %s' % (
        n, st.count(b'Memory test ('), [l[:30] for l in lost[:3]] or 'none')


# ---------------------------------------------------------------- U6-U8: Setup screens (the M3 scripted-key machine of tests/test_setup.py)
UP, DN, TAB = 0x4800, 0x5000, 0x0F09
A_N, A_S, A_T = setup_attrs()


def setup_run(img, syms, cmos, keys):
    m = Machine(img, syms, cmos)
    uc = m.uc
    uc.mem_write(0x9100, bytes([0xCF]))
    uc.mem_write(0x10 * 4, (0x9100).to_bytes(2, 'little') + (0).to_bytes(2, 'little'))
    uc.mem_write(0x16 * 4, syms['int16'].to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little'))
    uc.mem_write(0x15 * 4, syms['int15'].to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little'))
    bda = bytearray(0x100)
    bda[0x49] = 3
    for off, v in ((0x1A, 0x1E), (0x80, 0x1E), (0x82, 0x3E)):
        bda[off:off + 2] = v.to_bytes(2, 'little')
    uc.mem_write(0x400, bytes(bda))
    for i, k in enumerate(keys):
        uc.mem_write(0x41E + 2 * i, k.to_bytes(2, 'little'))
    uc.mem_write(0x41C, (0x1E + 2 * len(keys)).to_bytes(2, 'little'))
    m.call('setup_main', max_insn=3_000_000)
    return Screen.read(m)


def scmos():
    c = cmos_default(); c[0x08] = 0x01; c[0x39] = 2; fix_sums(c); return c


def u6(board, defs):
    b = B(defs, board)
    if b is None: return None
    body = setup_run(b[0], b[1], scmos(), [])
    bar = setup_run(b[0], b[1], scmos(), [UP])
    wb, wr = body.where('[Standard]', A_T), bar.where('[Standard]', A_S)
    return wb is not None and wb[0] == 2 and wr is not None and wr[0] == 2, 'body focus: [Standard] in A_T at %s; bar focus: [Standard] in A_S at %s' % (wb, wr)


def u7(board, defs):
    b = B(defs, board)
    if b is None: return None
    c = scmos(); c[0x10] = 0x70; fix_sums(c)
    s = setup_run(b[0], b[1], c, [])
    w = s.where('Floppy A: drive type', [A_N, A_S])      # M18.1 relabel (AR-85 D266): u_fa, 'Floppy drive A:' before
    if w is None: return False, 'no Floppy A: drive type row'
    v = s.row_text(w[0], setup_any(), 38, 60)
    return v.startswith('? (unknown)'), 'Floppy A: drive type (CMOS 10h = 70h) value column reads %r' % v.rstrip()


def u8(board, defs):
    b = B(defs, board)
    if b is None: return None
    NAV = SetupNav(board)                        # per board: since 0.95 the NEAT ROM has a Chipset page before Exit
    ex = setup_run(b[0], b[1], scmos(), [TAB] * NAV.page('Exit'))
    st = setup_run(b[0], b[1], scmos(), [])
    e22, s22 = (x.row_text(NAV.KEYS, setup_any()).strip() for x in (ex, st))
    ok = 'Select   Enter Run' in e22 and 'Change' not in e22 and 'Change' in s22 and 'Run' not in s22 and ex.has('Exit', [A_T, A_S])
    return ok, 'Exit page row 22 %r; Standard page row 22 %r' % (e22[:40], s22[:48])


# ---------------------------------------------------------------- U9: UX-28, Setup on the CGA model
def u9(board, defs):
    import c1model
    b = B(defs, board)
    if b is None: return None
    img, sy = b
    m = c1model.VM(img, sy, bytearray(scmos()), ram_kb=640)
    m.add_card(0x3D4)
    end = m.boot(0xF0000 + sy['post_setup_hook'])
    if end != (0xF000, sy['post_setup_hook']) or int.from_bytes(m.mem(0x42, 2), 'little') != 0xF000 or m.mem(0x449, 1)[0] != 3:
        return None
    m.risky, m.tvw = 0, 0
    try:
        m.call('setup_main', max_insn=6_000_000)
    except UcError:
        return None
    drew = Screen.read(m).has('Atlas 286 Setup', [A_T, A_N, A_S, 0x1E, 0x1F])
    on = bool(m.modectl[0x3D8] & 8)
    return m.risky == 0 and drew and on, 'risky stores %d, display-enabled stores %d, Setup drew %s, display enabled at the key wait %s (3D8h = %02X)' % (
        m.risky, m.tvw, drew, on, m.modectl[0x3D8])


# ---------------------------------------------------------------- U10: UX-35, the keyboard lines
def post_text(board, defs, **kw):
    """POST to INT 19h on the 8042 + keyboard model of tests/test_m15_kbr.py (KBRM); -> the POST text (putc), None if INT 19h is not reached"""
    import test_m15_kbr as KB
    b = B(defs, board)
    if b is None: return None
    refuse_f4 = kw.pop('refuse_f4', False)

    class NoF4(KB.KBRM):                             # the keyboard takes F4h but never acknowledges it (led_poll's three sends all go unanswered)
        def _out(s, uc, port, size, val, ud):
            if port == 0x60 and s.expect is None and val & 255 == 0xF4 and not s.ibf_stuck:
                s.kev.append(('kb', 0xF4)); return
            return super()._out(uc, port, size, val, ud)
    img, syms = b
    m = (NoF4 if refuse_f4 else KB.KBRM)(img, syms, KB.cmos_b1(False), port=0x49, ram_kb=2048, **kw)      # as KB.mk does
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    m.add_card(0x3D4)
    m.syms = syms
    KB.post(m)
    return KB.text(m) if m.reached else None


def u10(board, defs):
    a = post_text(board, defs, kbd=False)
    bt = post_text(board, defs, reset_reply=(0xFA, 0xFC), refuse_f4=True)
    if a is None or bt is None: return None
    # D146: fixture invalidated by an intentional contract change; semantic assertion retained; no acceptance threshold relaxed.
    # Was 'Keyboard reset (FFh): no answer, continuing' and 'Keyboard: no answer'; the second is now also a prefix of the new reset line, so it names the KBD-NA line in full to keep its meaning.
    ok_a = 'Keyboard: no answer to reset, carrying on' in a and 'Keyboard enable (F4h)' not in a and 'Keyboard: no answer (not connected' in a
    ok_b = 'Keyboard reset (FFh): FA FC, carrying on' in bt and 'Keyboard enable (F4h): no answer, carrying on' in bt      # M18.1 relabel (AR-85 D266): s_kbrcr ends these lines
    lines = lambda t: [l for l in t.replace('\r', '').split('\n') if l.startswith(('Keyboard', '8042 interface'))]
    return {'a': (ok_a, 'no keyboard: %s' % lines(a)), 'b': (ok_b, 'BAT fails, F4h refused: %s' % lines(bt))}


# ---------------------------------------------------------------- U11: mkhelp
def u11(board, bug=''):
    full, off = mkhelp_out(board, ()), mkhelp_out(board, L0, bug)
    if full is None or off is None: return False, 'mkhelp refused (FULL %s, L0 %s)' % (full is not None, off is not None)
    full, off = (inc + '\n'.join(mkhelp.expand(db_bytes(b) or b'').decode('latin1') for b in re.findall(r'\bdb\s+(.*)$', inc, re.M)) for inc in (full, off))      # and the texts unpacked
    ok = 'Leave without saving' in full and 'Forget the changes' in off and 'Forget the changes' not in full
    return ok, 'FULL: new Exit text %s; L0: old Exit text %s' % ('Leave without saving' in full, 'Forget the changes' in off)


# ---------------------------------------------------------------- the rows
def line(tag, name, res):
    if res is None: tally['COULD-NOT-RUN'] += 1; print('COULD-NOT-RUN', tag, name); return
    ok, ev = res
    print('PASS' if ok else 'FAIL', tag, name, '|', ev); tally['PASS' if ok else 'FAIL'] += 1


def red(tag, name, res):
    if res is None: tally['COULD-NOT-RUN'] += 1; print('COULD-NOT-RUN', tag, name); return
    ok, ev = res
    print('CAUGHT' if not ok else 'NOT CAUGHT', tag, name, '|', ev); tally['CAUGHT' if not ok else 'NOT CAUGHT'] += 1


def sub(r, k):
    return None if r is None else r[k]


for board in boards:
    if 'U1' in rows:
        line(board + ' FULL', 'U1 strings: new texts only in FULL, old texts fewer times in FULL (pairs derived from src and mkhelp)', u1(board, (), L0))
    if 'U3' in rows:
        f = u3(board, ())
        o = u3(board, L0)
        line(board + ' FULL', 'U3a UX-01: a text-mode ROM sign-on (mode 3, page 0) survives to INT 19h, the banner below it', sub(f, 'a'))
        line(board + ' FULL', 'U3b UX-01: graphics mode 12h: the mode set runs (sign-on wiped)', sub(f, 'b'))
        line(board + ' FULL', 'U3c UX-01: page 1: the mode set runs (sign-on wiped)', sub(f, 'c'))
        line(board + ' FULL', 'U3d UX-01: INT 11h video bits after POST equal the L0 ones (equip_fix owns them)',
             None if f is None or o is None else (f['bits'] == o['bits'], 'FULL %02X, L0 %02X' % (f['bits'], o['bits'])))
        red(board + ' M15_NO_UXP', 'U3a', sub(o, 'a'))
        for k, t in (('BUG_M15_UXP_ALWAYS_MSET', 'a'), ('BUG_M15_UXP_ANYMODE', 'b'), ('BUG_M15_UXP_NOPAGE', 'c')):
            red(board + ' ' + k, 'U3' + t, sub(u3(board, ('-D' + k,)), t))
    if 'U4' in rows:
        r = u4(board)
        line(board, 'U4a in every M15_NO_UXP block the FULL definition follows the group-off one; a reversed block is reported', sub(r, 'a'))
        line(board + ' FULL', 'U4b every docs/POST-CODES.md text is in the FULL image; an L0-branch table is caught', sub(r, 'b'))
    for row, fn, knobs, what in (('U5', u5, ['BUG_M15_UXP_PROGMIR', 'BUG_M15_UXP_MIRLOST'], 'UX-07: one memory-test line on COM1, the mirror back afterwards'),
                                 ('U6', u6, ['BUG_M15_UXP_BRACKETBAR'], 'UX-20: [Standard] in both focus zones (title attribute / reverse video)'),
                                 ('U7', u7, ['BUG_M15_UXP_BLANKENUM'], 'UX-26: an out-of-table value shows ? (unknown)'),
                                 ('U8', u8, ['BUG_M15_UXP_K1ALL'], 'UX-27: the Exit page legend says Enter run'),
                                 ('U9', u9, ['BUG_M15_UXP_NOSYNC', 'BUG_M15_UXP_LEFTOFF'], 'UX-28: no snow on the CGA model, display back on')):
        if row not in rows: continue
        line(board + ' FULL', row + ' ' + what, fn(board, ()))
        if row != 'U8': red(board + ' M15_NO_UXP', row, fn(board, L0))      # 0.94: the key line is one design, not a text of the group; BUG_M15_UXP_K1ALL still breaks U8
        for k in knobs: red(board + ' ' + k, row, fn(board, ('-D' + k,)))
    if 'U10' in rows:
        f, o = u10(board, ()), u10(board, L0)
        line(board + ' FULL', 'U10a UX-35: no keyboard: reset line + KBD-NA, no enable line', sub(f, 'a'))
        line(board + ' FULL', 'U10b UX-35: BAT fails, F4h refused: reset line + "Keyboard enable (F4h): no answer, carrying on"', sub(f, 'b'))
        red(board + ' M15_NO_UXP', 'U10a', sub(o, 'a'))
        red(board + ' BUG_M15_UXP_ENDUP', 'U10a', sub(u10(board, ('-DBUG_M15_UXP_ENDUP',)), 'a'))
        red(board + ' BUG_M15_UXP_ENSILENT', 'U10b', sub(u10(board, ('-DBUG_M15_UXP_ENSILENT',)), 'b'))
    if 'U11' in rows:
        line(board, 'U11 mkhelp follows M15_NO_UXP', u11(board))
        red(board + ' MKHELP_BUG=uxp', 'U11', u11(board, 'uxp'))
    _B.clear()
print('TALLY', dict(tally))
build((), board='pb686')                                        # leave the FULL pb686 test image last (vbuild convention)
sys.exit(1 if tally['FAIL'] or tally['NOT CAUGHT'] or tally['COULD-NOT-RUN'] else 0)
