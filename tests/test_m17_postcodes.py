# SPDX-License-Identifier: MIT
"""M17 POST-CODES (D129, D130, D131): python tests/test_m17_postcodes.py   (desk test: no CPU model, no emulator; reads the source and docs/POST-CODES.md)
D129 gave the two CPU-exception rows (EBh EXC-00, ECh EXC-06) their own bounded terminal path in src/core/exc.asm: the row's beep pattern exactly EXC_BEEPS times,
then NMI masked, CLI, and exc_halt: HLT / JMP exc_halt.  Every other class F row still ends in the shared post_fatal: the pattern for ever (or silence), interrupts off.
D129 left post_fatal and the COND table unchanged, so the document's "class F beeps for ever" became untrue for those two rows.  D130/D131: fix it in the GENERATOR
(tools/b3/gen_postcodes.py), never by hand, and change neither the table nor post_fatal.
  1  the generated Class cell of EBh and ECh says the pattern N times then NMI masked, CLI, HLT (exc_halt), with N = EXC_BEEPS read from src/core/exc.asm (derived).
  2  every other class F row says the post_fatal ending (the pattern for ever, or silent), and none of them says "times".
  3  the rows the generator treats as bounded are derived from exc.asm (the message labels its entry stubs pass), not typed: driven both ways on edited copies
     (EXC_BEEPS 5 -> "5 times"; an entry stub removed -> that row goes back to post_fatal wording).
  4  the generator refuses an exc.asm whose halt is not HLT / JMP exc_halt after NMI mask and CLI (it never describes a halt it cannot see).
  5  docs/POST-CODES.md equals the generator (the same check as test_b3 S1, here so this suite fails on its own), and its hand-written section 1 item 4 no longer
     says class F beeps for ever without the exception: it names the Class column and exc_halt."""
import sys, re, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools' / 'b3')); sys.path.insert(0, str(ROOT / 'tools'))
import gen_postcodes as G
tally = {'PASS': 0, 'FAIL': 0}
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:300])

EXC = (ROOT / 'src' / 'core' / 'exc.asm').read_text(encoding='utf-8')
n_src = int(re.search(r'^EXC_BEEPS\s+equ\s+(\d+)', EXC, re.M).group(1))
rows = G.conditions(no_fps1=False); labs = G.labels()      # the rows of the FULL build, the ones the generated table lists (M17 FPS-1: E3h-E6h are M16-only, -DM17_NO_FPS1)
def cls_cells(table):
    out = {}
    for ln in table.splitlines():
        c = [x.strip() for x in ln.split('|')]
        if len(c) > 4 and re.match(r'^[0-9A-F]{2}h$', c[1]): out[c[1]] = (c[2], c[3])
    return out

has_exc = hasattr(G, 'exc_terminal')
check('0 tools/b3/gen_postcodes.py has exc_terminal (reads the bounded path from src/core/exc.asm)', has_exc, '')
t1, _ = G.generate()
cells = cls_cells(t1)
fatal = {r['code']: r for r in rows if r['cls'] == 'F'}
for code, ident in ((0xEB, 'EXC-00'), (0xEC, 'EXC-06')):
    c = cells.get('%02Xh' % code, ('', ''))[1]
    check(f'1 {code:02X}h {ident}: Class says the pattern {n_src} times (EXC_BEEPS from exc.asm), then NMI masked, CLI, HLT (exc_halt)',
          f'{n_src} times' in c and 'NMI masked' in c and 'CLI' in c and 'HLT' in c and 'exc_halt' in c and 'for ever' not in c.split('HLT')[0], c)
others = {('%02Xh' % k): cells.get('%02Xh' % k, ('', ''))[1] for k in fatal if k not in (0xEB, 0xEC)}
check('2 the other class F rows exist (population, derived from the COND table)', len(others) >= 5, len(others))
bad = {k: v for k, v in others.items() if 'post_fatal' not in v or 'times' in v}
check('2 every other class F row says the post_fatal ending and never "times"', others and not bad, bad)
silent = [k for k, r in fatal.items() if r['beeps'] == 0]
check('2 a silent class F row says silent, not a pattern for ever', all('silent' in cells['%02Xh' % k][1] for k in silent), [cells['%02Xh' % k][1] for k in silent])
check('2 class N rows are unchanged: non-fatal (continues)', all(cells['%02Xh' % r['code']][1] == 'non-fatal (continues)' for r in rows if r['cls'] == 'N'), '')

if has_exc:
    e = G.exc_terminal()
    check('3 exc_terminal derives the bounded labels from the entry stubs (s_exc00, s_exc06) and N from EXC_BEEPS', e.get('labels') == {'s_exc00', 's_exc06'} and e.get('beeps') == n_src, e)
    e5 = G.exc_terminal(EXC.replace('EXC_BEEPS equ %d' % n_src, 'EXC_BEEPS equ 5'))
    t5 = G.render_conditions(rows, labs, e5)
    check('3 RED EXC_BEEPS 5 in a copy -> the bounded rows say "5 times" (derived, never typed)', '5 times' in cls_cells(t5)['EBh'][1] and '5 times' in cls_cells(t5)['ECh'][1], cls_cells(t5).get('EBh'))
    no06 = EXC.replace('        mov si, s_exc06\n', '', 1)      # the INT 06h stub no longer passes its row's message label
    e6 = G.exc_terminal(no06)
    t6 = G.render_conditions(rows, labs, e6)
    check('3 RED the INT 06h stub removed from a copy -> ECh goes back to the post_fatal wording, EBh stays bounded',
          'post_fatal' in cls_cells(t6)['ECh'][1] and 'exc_halt' in cls_cells(t6)['EBh'][1], (no06 != EXC, cls_cells(t6).get('ECh')))
    for name, txt in (('no HLT at exc_halt', EXC.replace('exc_halt:                       ; the terminal state', 'exc_halt:  ; x').replace('\n        hlt\n', '\n        nop\n', 1)),
                      ('no CLI before exc_halt', EXC.replace('        cli\n%endif\nexc_halt:', '%endif\nexc_halt:', 1)),
                      ('no exc_halt label', EXC.replace('exc_halt:', 'exc_hal_:').replace('jmp short exc_halt', 'jmp short exc_hal_'))):
        try: G.exc_terminal(txt); refused = False
        except Exception as ex: refused = True
        check(f'4 RED the generator refuses an exc.asm with {name}', refused and txt != EXC, 'fixture applied' if txt != EXC else 'FIXTURE DID NOT APPLY')

doc = (ROOT / 'docs' / 'POST-CODES.md').read_text(encoding='utf-8')
c1, c2 = G.current_blocks(doc)
check('5 docs/POST-CODES.md generated condition table equals the generator', c1 == t1, 'DIFFERS: python tools/b3/gen_postcodes.py --write' if c1 != t1 else '')
item4 = next((l for l in doc.splitlines() if l.startswith('4. **Class F (fatal):**')), '')
check('5 section 1 item 4 (hand-written) names the Class column and exc_halt, so it no longer says every class F beeps for ever', 'Class' in item4 and 'exc_halt' in item4 and 'EBh' in item4, item4[:200])
print('RESULT %d PASS %d FAIL' % (tally['PASS'], tally['FAIL']))
sys.exit(1 if tally['FAIL'] else 0)
