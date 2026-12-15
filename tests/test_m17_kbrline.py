# SPDX-License-Identifier: MIT
"""M17 B1-13 (switch M17_NO_KBRLINE; D143 item 1D, D78 (2), D31/D100 wording gate): POST says how the keyboard reset went.
Unicorn (evidence U: a model of the CPU, the 8042 and a keyboard; NOT 86Box, NOT iron).
    python tests/test_m17_kbrline.py [pb686|86box-neat] [--no-reds]

The owner's strings (D143 1D, verbatim file in Datum RESEARCH, character for character):
    "Keyboard: reset OK"   and   "Keyboard: no answer to reset, carrying on" (AR-96 D281; D143 1D had ", continuing")
Each is one POST line through puts (screen and the COM1 mirror).  Before M17 the cold-POST reset printed nothing on success and, with no byte back,
"Keyboard reset (FFh): no answer, continuing" (M15 KBR/UXP, D100).  The new second string REPLACES that no-answer line (one line per fact; two lines for
one fact is the U10a RED of M15 UXP).  A reset that answers with a fail byte or a resend storm keeps its raw-byte line ("Keyboard reset (FFh): FA FC,
continuing"): the owner's two strings do not cover it.  A warm POST sends no reset, so it prints neither.

Rows (GREEN on the full build; the fallback -DM17_NO_KBRLINE and the mutants must make the discriminating rows FAIL):
  K1  healthy keyboard, cold POST (FAh AAh, and AAh alone): exactly one "Keyboard: reset OK" line on the screen path (putc) and on the mirror path
      (post_mirror), no "Keyboard reset (FFh)" line, no "no answer to reset" line
  K2  keyboard absent, and the 8042 input buffer stuck after the 45h write: exactly one "Keyboard: no answer to reset, carrying on" line on both paths, NOT
      followed by a second reset line ("Keyboard reset (FFh): no answer"), no "reset OK"; POST reaches INT 19h; the KBD-NA line of led_post is still there
  K3  BAT fails (FAh FCh) and FEh x10: the raw-byte line is kept ("Keyboard reset (FFh): FA FC, carrying on" since M18.1), neither new string is printed      (holds on the fallback)
  K4  warm POST (40:72 = 1234h): no FFh, neither new string                                                                                    (holds on the fallback)
  K5  order and timing: the whole sequence of 8042 and keyboard events and the number of port-64h reads equal those of a -DM17_NO_KBRLINE build, in
      the healthy, absent, BAT-fail and warm cases                                                                       (holds on the fallback: it IS the reference)
  K6  wording: each string is in the image exactly once as <text> CR LF NUL (the no-answer one with its comma), and equals the string in the D143
      verbatim ruling file when that file is reachable (else that half is COULD-NOT-RUN, never PASS)
Exit 1 on a FAIL or a RED not caught; 2 if only COULD-NOT-RUN."""
import sys, re, pathlib, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests'))
from harness import *
import test_m15_kbr as KB
from unicorn import UC_HOOK_CODE
from unicorn.x86_const import UC_X86_REG_AX

OK_S = 'Keyboard: reset OK'
NA_S = 'Keyboard: no answer to reset, carrying on'      # AR-96 (D281) superseded D143 1D's ', continuing' (2026-10-31)
OLD_NA = 'Keyboard reset (FFh): no answer'
RULING = pathlib.Path(r'<private ledger folder>')
BOARDS = ('pb686', '86box-neat')
args = sys.argv[1:]
boards = [a for a in args if a in BOARDS] or list(BOARDS)
tally = collections.Counter()
KIND = ['good']
def check(name, ok, msg=''):
    ok = bool(ok)
    if KIND[0] == 'good':
        tally['PASS' if ok else 'FAIL'] += 1
        print('PASS' if ok else 'FAIL', name, '|', str(msg)[:420])
    else:
        print('     (%s) %s' % ('holds' if ok else 'fails', name), '|', str(msg)[:300])
    return ok

def mk(B, **kw):
    m = KB.mk(B, **kw)
    m.mir = []
    a = 0xF0000 + m.syms['post_mirror']
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: m.mir.append(chr(uc.reg_read(UC_X86_REG_AX) & 0xFF)), None, a, a)
    return m
def lines(chars): return [l for l in ''.join(chars).replace('\r', '').split('\n') if l.strip()]
def count(m, s): return [sum(1 for l in lines(c) if l == s) for c in (m.text, m.mir)]
def anyline(m, prefix): return [sum(1 for l in lines(c) if l.startswith(prefix)) for c in (m.text, m.mir)]
def warm(B):
    m = KB.post(mk(B))
    m.uc.mem_write(0x472, (0x1234).to_bytes(2, 'little')); m.sysflag = True
    m.kev.clear(); m.text.clear(); m.mir.clear(); m.led_mask_got = None; m.marks.clear(); m.n64 = 0
    KB.post(m)
    return m

SCEN = {            # name -> how to run it on a build
    'healthy':  lambda B: KB.post(mk(B)),
    'aa_only':  lambda B: KB.post(mk(B, reset_reply=(0xAA,))),
    'absent':   lambda B: KB.post(mk(B, kbd=False), max_insn=200_000_000),
    'ibfstuck': lambda B: KB.post(mk(B, ibf_stuck_after45=True), max_insn=200_000_000),
    'batfail':  lambda B: KB.post(mk(B, reset_reply=(0xFA, 0xFC))),
    'resend':   lambda B: KB.post(mk(B, resend_n=10)),
    'warm':     warm,
}

LEDGER = pathlib.Path(r'<private ledger folder>')
D281_S = 's_kbrnr and the DDh line end ", carrying on". This supersedes my D143 wording for s_kbrnr'

def ruling_strings():
    """The ruled pair today: D143 1D's two strings as its verbatim file gives them, with AR-96 (D281) item 1 applied to the second (', continuing' ->
    ', carrying on') when the ledger's D281 row holds the owner's words for it.  None when either source is unreachable or has no such text."""
    try: t = RULING.read_text(encoding='utf-8', errors='replace'); led = LEDGER.read_text(encoding='utf-8', errors='replace')
    except OSError: return None
    mm = re.search(r'B1-13:\s*"([^"]*)"\s*and\s*"([^"]*)"', t)
    d281 = [r for r in led.split(chr(10)) if r.startswith('| D281 |')]
    if not mm or len(d281) != 1 or D281_S not in d281[0] or not mm.group(2).endswith(', continuing'): return None
    return (mm.group(1), mm.group(2)[:-len(', continuing')] + ', carrying on')

def run_checks(B, ref, tag, board):
    res = {}
    def ck(name, ok, msg):
        res[name] = bool(ok); check(f'{name} [{tag}] ' + DESC[name], ok, msg)
    M = {k: f(B) for k, f in SCEN.items()}
    R = {k: f(ref) for k, f in SCEN.items()}
    reached = {k: m.reached for k, m in M.items()}
    # K1
    k1 = [(k, count(M[k], OK_S), anyline(M[k], 'Keyboard reset'), count(M[k], NA_S)) for k in ('healthy', 'aa_only')]
    ck('K1', all(M[k].reached for k in ('healthy', 'aa_only')) and all(o == [1, 1] and r == [0, 0] and n == [0, 0] for _, o, r, n in k1), f'(scenario, OK lines [screen, mirror], reset-line prefix count, no-answer lines) = {k1}')
    # K2
    k2 = [(k, count(M[k], NA_S), anyline(M[k], 'Keyboard reset'), count(M[k], OK_S), anyline(M[k], 'Keyboard enable')) for k in ('absent', 'ibfstuck')]
    kna = [anyline(M['absent'], 'Keyboard: no answer (not connected')]
    ck('K2', all(M[k].reached for k in ('absent', 'ibfstuck')) and all(n == [1, 1] and r == [0, 0] and o == [0, 0] and e == [0, 0] for _, n, r, o, e in k2) and kna == [[1, 1]],
       f'(scenario, no-answer-to-reset lines, "Keyboard reset" lines, OK lines, enable lines) = {k2}; KBD-NA line count (absent) = {kna}; reached={reached}')
    # K3
    bl = lines(M['batfail'].text); rs = lines(M['resend'].text)
    ck('K3', M['batfail'].reached and M['resend'].reached and any(l.startswith('Keyboard reset (FFh): FA FC') for l in bl) and any(l.startswith('Keyboard reset (FFh): ') and 'FE' in l for l in rs)
       and all(count(M[k], s) == [0, 0] for k in ('batfail', 'resend') for s in (OK_S, NA_S)), f'BAT-fail lines={[l for l in bl if l.startswith("Keyboard")]} resend lines={[l for l in rs if l.startswith("Keyboard")]}')
    # K4
    w = M['warm']
    ck('K4', w.reached and 'entry.cold' not in w.marks and not KB.kbw(w, 0xFF) and all(count(w, s) == [0, 0] for s in (OK_S, NA_S)), f'reached={w.reached} cold path={"entry.cold" in w.marks} FFh x{len(KB.kbw(w, 0xFF))} OK/NA counts={[count(w, s) for s in (OK_S, NA_S)]}')
    # K5
    diffs = {k: (M[k].kev == R[k].kev, M[k].n64 == R[k].n64, len(M[k].kev), len(R[k].kev), M[k].n64, R[k].n64) for k in SCEN}
    ck('K5', all(a and b for a, b, *_ in diffs.values()) and all(R[k].reached == M[k].reached for k in SCEN), f'(events equal, 64h reads equal, events, ref events, 64h reads, ref reads) = {diffs}')
    # K6
    img, syms = B
    want = lambda s: (s + '\r\n').encode('ascii') + b'\0'
    inimg = {s: img.count(want(s)) for s in (OK_S, NA_S)}
    rs_ = ruling_strings()
    if rs_ is None:
        print('COULD-NOT-RUN K6 (half) | the D143 ruling file or the D281 ledger row is not reachable or does not hold the expected text:', RULING, LEDGER)
        tally['CNR'] += 1
        file_ok = True
    else:
        file_ok = rs_ == (OK_S, NA_S)
    ck('K6', all(v == 1 for v in inimg.values()) and file_ok, f'image occurrences {inimg}; ruling file strings {rs_} equal to the test constants: {file_ok}')
    return res

DESC = {
    'K1': 'healthy cold POST (FAh AAh, AAh alone): one "Keyboard: reset OK" line on screen and mirror, no "Keyboard reset" line',
    'K2': 'no keyboard / input buffer stuck: one "Keyboard: no answer to reset, carrying on" line on both paths, no second reset line, POST goes on',
    'K3': 'BAT fail and resend storm keep their raw-byte line; neither new string appears',
    'K4': 'warm POST: no reset sent, neither new string',
    'K5': 'order and timing: 8042/keyboard events and port-64h reads equal the -DM17_NO_KBRLINE build in every scenario',
    'K6': 'wording: each string in the image once as text CR LF NUL, and equal to the D143 ruling file with AR-96 (D281) item 1 applied',
}
REDS = [  # (defines, rows that must FAIL)
    (('-DM17_NO_KBRLINE',), ('K1', 'K2', 'K6')),
    (('-DBUG_M17_KBRLINE_BOTH',), ('K2',)),
    (('-DBUG_M17_KBRLINE_OKFAIL',), ('K3',)),
    (('-DBUG_M17_KBRLINE_COMMA',), ('K6',)),
]
HOLDS = ('K3', 'K4', 'K5')      # rows the fallback is allowed to pass (regression guards for what must not change)

if __name__ == '__main__':
    reds_on = '--no-reds' not in sys.argv
    missed, fb_bad = [], []
    for board in boards:
        ref = build(('-DM17_NO_KBRLINE',), board=board)
        run_checks(build((), board=board), ref, board, board)
    good_fails = tally['FAIL']
    KIND[0] = 'other'
    for board in boards:
        ref = build(('-DM17_NO_KBRLINE',), board=board)
        print(f'---- fallback -DM17_NO_KBRLINE [{board}]')
        r = run_checks(ref, ref, 'FALLBACK ' + board, board)
        for n, v in r.items():
            if v and n not in HOLDS: fb_bad.append(f'{board}:{n}'); print('FAIL FALLBACK', board, n, 'holds on the fallback: it does not tell the change from the old path')
    if reds_on:
        for board in boards:
            ref = build(('-DM17_NO_KBRLINE',), board=board)
            for defs, names in REDS:
                if defs == ('-DM17_NO_KBRLINE',): continue      # the fallback is driven above
                print(f'---- RED {" ".join(defs)} [{board}]')
                r = run_checks(build(defs, board=board), ref, 'RED ' + board + ' ' + ' '.join(d[2:] for d in defs), board)
                for n in names:
                    c = not r.get(n, True)
                    print('PASS RED' if c else 'FAIL RED', board, ' '.join(defs), ('caught by ' if c else 'NOT CAUGHT by ') + n)
                    if not c: missed.append(f'{board}:{" ".join(defs)}:{n}')
    print(f"RESULT good builds {good_fails} FAIL, {tally['PASS']} PASS, {tally['CNR']} COULD-NOT-RUN; fallback rows that do not discriminate: {fb_bad or 'none'}; REDs missed: {missed or ('none' if reds_on else 'NOT RUN (--no-reds)')}")
    sys.exit(1 if good_fails or missed or fb_bad or not reds_on else (2 if tally['CNR'] and not tally['PASS'] else 0))
