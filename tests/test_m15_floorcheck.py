# SPDX-License-Identifier: MIT
"""M15 tooling task 3 (D80, D56 floor; D70 class 1: tools and tests, no ROM source).  python tests/test_m15_floorcheck.py
REWRITTEN 2026-10-24 under D143 T-01 and D144 item 2 (the owner: "This is not loosening a judge to admit a fix; the governing requirement itself changed.").
Until then this suite asserted D80 as a hard failure: on the pb686 FULL image the free bytes in FFh runs of 64 or more had to be >= 12,288 AND the largest contiguous FFh block >= 8,192,
and the tool exited 1 (BREACH) under either.  D143 T-01 repealed that for M17: RT2 alone governs (G, the largest FFh run ending below E05B, must be >= R = 3,072), and D80's 8,192 and
12,288 figures are ADVISORY lines that never change the exit code.  The six rows that asserted the old hard failure (BREACH-TOT, BREACH-TOT1, BREACH-BIG, BREACH-BIG1, plus the -h and --help
usage rows) were rewritten; the old fixtures and the 8,192 / 12,288 numbers are kept below, now proving the new contract.  The M17-specific G fixtures are in tests/test_m17_floorcheck.py.
Exit 0 G >= R, 1 FAIL (G < R), 2 error / could-not-run (missing, empty, unreadable or wrong-size image: never a pass).  Prints the current numbers on every outcome.
Fixtures (synthetic 65,536-byte images, 00h filler, FFh free space), each limit driven on both sides:
  PASS-A      one 11,000 B block + 2,000 B of 100 B runs (total 13,000, largest 11,000)         -> 0, both advisory figures met
  PASS-EDGE   total exactly 12,288 with largest exactly 8,192                                    -> 0, advisory met at the edge
  ADVISORY-TOT  largest 9,000 ok, total 10,000 (< 12,288; was BREACH-TOT)                       -> 0, ADVISORY total-free line with its figure, no FAIL
  ADVISORY-TOT1 total 12,287, largest 8,192 (was BREACH-TOT1)                                    -> 0, ADVISORY "short by 1"
  ADVISORY-BIG  total 13,000 ok, largest 6,500 (< 8,192; was BREACH-BIG)                        -> 0, ADVISORY largest-block line with its figure, no FAIL
  ADVISORY-BIG1 total 12,288, largest 8,191 (was BREACH-BIG1)                                    -> 0, ADVISORY "short by 1"
  RT2-FAIL-BOTH both low and G 3,000 < 3,072 (was BREACH-BOTH)                                   -> 1, FAIL names G and R, both advisory lines still printed
  SHORT-RUNS  many 63 B FFh runs: raw FFh total 20,000 but 0 counted (runs < 64 do not count), G 63 -> 1
  RT2-G-3071 / RT2-G-3072   the hard gate one byte either side                                   -> 1 / 0
  MISSING / EMPTY / SHORT-IMAGE / DIRECTORY                                                      -> 2
  ADVISORY-DROPPED  two mutants of the tool, one with the largest-block ADVISORY line removed and one with the total-free line removed: the advisory assertions must FAIL on each
                    (so the advisory output cannot go silent unnoticed), and PASS on the real tool
plus: the real build (this tree, board pb686) is measured and reported, never pinned (the live population decides)."""
import sys, os, pathlib, subprocess, tempfile, shutil, re
ROOT = pathlib.Path(__file__).resolve().parent.parent
TOOL = ROOT / 'tools' / 'floorcheck.py'
fails = 0
def check(name, ok, msg=''):
    global fails
    fails += (not ok)
    print('PASS' if ok else 'FAIL', name, '|', str(msg).replace('\n', ' / ')[:300])

def image(blocks):
    """65,536 bytes of 00h with FFh runs of the given lengths separated by one 00h byte (so adjacent runs never merge)"""
    b = bytearray(0x10000)
    pos = 1
    for n in blocks:
        b[pos:pos + n] = b'\xff' * n
        pos += n + 1
    assert pos <= 0x10000
    return bytes(b)

def run(path):
    r = subprocess.run([sys.executable, str(TOOL), str(path)], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr

tmp = pathlib.Path(tempfile.mkdtemp(prefix='floorcheck-'))
try:
    def case(name, data, rc, needles=()):
        p = tmp / (name + '.bin'); p.write_bytes(data)
        got, out = run(p)
        check('%s exit %d' % (name, rc), got == rc and all(n in out for n in needles), 'got %d; %s' % (got, out.strip()))
    NOFAIL = ('FAIL', 'BREACH')
    def adv(name, data, rc, lines, needles=(), absent=()):
        """rc and the ADVISORY lines: each given text must be inside an ADVISORY line (the D80 figure is part of the assertion, not just the word)"""
        p = tmp / (name + '.bin'); p.write_bytes(data)
        got, out = run(p)
        al = [l for l in out.splitlines() if l.startswith('floorcheck: ADVISORY')]
        ok = got == rc and all(any(t in l for l in al) for t in lines) and all(n in out for n in needles) and not any(a in out for a in absent)
        check('%s exit %d with ADVISORY %s' % (name, rc, ' + '.join(lines) or '(none asserted)'), ok, 'got %d; %s' % (got, out.strip()))
        return out
    adv('PASS-A', image([11000] + [100] * 20), 0, ('largest block 11000 >= 8192', 'total free 13000 >= 12288'), ('free>=64=13000', 'largest=11000', 'floorcheck: OK'), NOFAIL)
    adv('PASS-EDGE', image([8192, 4096]), 0, ('largest block 8192 >= 8192', 'total free 12288 >= 12288'), ('free>=64=12288', 'largest=8192'), NOFAIL)
    # D80's old BREACH fixtures: now an ADVISORY with the figure, exit 0
    adv('ADVISORY-TOT', image([9000, 1000]), 0, ('total free 10000 < 12288 (short by 2288)', 'largest block 9000 >= 8192'), ('free>=64=10000', 'floorcheck: OK'), NOFAIL)
    adv('ADVISORY-TOT1', image([8192, 4095]), 0, ('total free 12287 < 12288 (short by 1)',), ('free>=64=12287', 'floorcheck: OK'), NOFAIL)
    adv('ADVISORY-BIG', image([6500, 6500]), 0, ('largest block 6500 < 8192 (short by 1692)', 'total free 13000 >= 12288'), ('largest=6500', 'floorcheck: OK'), NOFAIL)
    adv('ADVISORY-BIG1', image([8191, 4097]), 0, ('largest block 8191 < 8192 (short by 1)',), ('largest=8191', 'floorcheck: OK'), NOFAIL)
    # the hard gate: RT2, G < 3,072
    adv('RT2-FAIL-BOTH', image([3000, 3000]), 1, ('largest block 3000 < 8192', 'total free 6000 < 12288'), ('G=3000', 'floorcheck: FAIL', '3072'))
    adv('SHORT-RUNS', image([63] * 300), 1, ('total free 0 < 12288',), ('free>=64=0', 'G=63', 'floorcheck: FAIL'))
    adv('RT2-G-3071', image([3071]), 1, (), ('G=3071', 'floorcheck: FAIL'))
    adv('RT2-G-3072', image([3072]), 0, ('largest block 3072 < 8192',), ('G=3072', 'floorcheck: OK'), NOFAIL)
    # ADVISORY-DROPPED: the advisory output must not be able to go silent unnoticed.  Two mutants of the real tool, each with one advisory print replaced by a no-op;
    # the advisory assertion must PASS on the real tool and FAIL on each mutant.
    src = TOOL.read_text(encoding='utf-8')
    def advisory_ok(tool):
        p = tmp / 'adv-probe.bin'; p.write_bytes(image([6500, 4000]))              # largest 6,500 < 8,192 and total 10,500 < 12,288: both advisories must print with their figures
        r = subprocess.run([sys.executable, str(tool), str(p)], capture_output=True, text=True)
        al = [l for l in r.stdout.splitlines() if l.startswith('floorcheck: ADVISORY')]
        return r.returncode == 0 and any('largest block 6500 < 8192 (short by 1692)' in l for l in al) and any('total free 10500 < 12288 (short by 1788)' in l for l in al)
    check('ADVISORY-DROPPED real tool: both advisory lines present with their figures', advisory_ok(TOOL), '')
    for label, marker in (('largest-block', "print('floorcheck: ADVISORY D80 largest block"), ('total-free', "print('floorcheck: ADVISORY D80 total free")):
        if src.count(marker) != 1:
            check('ADVISORY-DROPPED %s mutant could be built (marker found once in the tool)' % label, False, 'count %d' % src.count(marker)); continue
        mdir = tmp / ('mut-' + label); mdir.mkdir(); mt = mdir / 'floorcheck.py'
        mt.write_text(src.replace(marker, marker.replace('print(', '(lambda *a: None)(')), encoding='utf-8')
        check('ADVISORY-DROPPED mutant without the %s ADVISORY line is caught by the advisory assertion' % label, not advisory_ok(mt), '')
    # could-not-run family: none may exit 0 or 1
    got, out = run(tmp / 'does-not-exist.bin'); check('MISSING exit 2', got == 2 and 'floorcheck: COULD-NOT-RUN' in out, '%d %s' % (got, out.strip()))
    (tmp / 'empty.bin').write_bytes(b''); got, out = run(tmp / 'empty.bin'); check('EMPTY exit 2', got == 2 and 'floorcheck: COULD-NOT-RUN' in out, '%d %s' % (got, out.strip()))
    (tmp / 'short.bin').write_bytes(b'\xff' * 32768); got, out = run(tmp / 'short.bin'); check('SHORT-IMAGE (32 KB, all FFh) exit 2', got == 2 and 'floorcheck: COULD-NOT-RUN' in out, '%d %s' % (got, out.strip()))
    got, out = run(tmp); check('DIRECTORY exit 2', got == 2 and 'floorcheck: COULD-NOT-RUN' in out, '%d %s' % (got, out.strip()))
    r = subprocess.run([sys.executable, str(TOOL), str(tmp / 'a'), str(tmp / 'b')], capture_output=True, text=True)
    check('two image arguments exit 2 (usage)', r.returncode == 2 and 'usage' in r.stdout + r.stderr, r.returncode)
    # UXP2 UX-T-22: asking for help is not a failure (it used to exit 2 = could-not-run); a wrong argument still is
    for flag in ('-h', '--help'):
        r = subprocess.run([sys.executable, str(TOOL), flag], capture_output=True, text=True)
        check('UX-T-22 floorcheck %s: exit 0, usage and the exit codes' % flag, r.returncode == 0 and 'usage: python tools/floorcheck.py [image]' in r.stdout and 'Exit 0 G >= R; 1 FAIL (G < R); 2 could-not-run' in r.stdout, '%d %s' % (r.returncode, r.stdout))
    # UX-T-22: lint_bda's last line carries a verdict word, and the regex tools/smoke.py uses (`(\d+) violation\(s\) in (\d+) path\(s\)`, unanchored) still matches it.  Both directions: a clean file and a violating one.
    LINT = ROOT / 'tools' / 'lint_bda.py'
    SMOKE_RE = re.compile(r'(\d+) violation\(s\) in (\d+) path\(s\)')
    (tmp / 'clean.asm').write_text('        mov al, [bx]\n', encoding='utf-8')
    (tmp / 'dirty.asm').write_text('        mov byte [0xB0], 1\n', encoding='utf-8')
    r = subprocess.run([sys.executable, str(LINT), str(tmp / 'clean.asm')], capture_output=True, text=True)
    last = r.stdout.strip().splitlines()[-1]
    check('UX-T-22 lint_bda on a clean file: exit 0, the last line ends : CLEAN and smoke.py regex reads 0 violations in 1 path', r.returncode == 0 and last == 'lint_bda: 0 violation(s) in 1 path(s) : CLEAN' and SMOKE_RE.search(last).groups() == ('0', '1'), '%d %s' % (r.returncode, last))
    r = subprocess.run([sys.executable, str(LINT), str(tmp / 'dirty.asm')], capture_output=True, text=True)
    last = r.stdout.strip().splitlines()[-1]
    check('UX-T-22 lint_bda on a violating file: exit 1, the last line ends : VIOLATIONS and smoke.py regex reads 1 violation in 1 path', r.returncode == 1 and last == 'lint_bda: 1 violation(s) in 1 path(s) : VIOLATIONS' and SMOKE_RE.search(last).groups() == ('1', '1'), '%d %s' % (r.returncode, r.stdout.strip()))
    # 2026-12-31: a [map ...] directive is bracketed but is no memory operand (the 200 in build/vlsi-200-untested was read as one).  Both directions: the directive alone is
    # CLEAN, and the same number as an operand, on its own line or behind the directive, is still a violation.
    for name, text, want in (('mapdir.asm', '[map symbols build/vlsi-200-untested/symbols.map]\n', 0), ('mapop.asm', '        mov al, [200]\n', 1),
                             ('mapboth.asm', '[map symbols build/vlsi-200-untested/symbols.map] mov al, [200]\n', 1)):
        (tmp / name).write_text(text, encoding='utf-8')
        r = subprocess.run([sys.executable, str(LINT), str(tmp / name)], capture_output=True, text=True)
        check('lint_bda %s: %d violation(s), exit %d' % (name, want, want), r.returncode == want and '%d violation(s)' % want in r.stdout, '%d %s' % (r.returncode, r.stdout.strip()))
    # the live image: built here by the tool's own default path; report, do not pin
    b = subprocess.run([sys.executable, str(ROOT / 'tools' / 'build.py'), 'boards/pb686'], cwd=ROOT, capture_output=True, text=True, env={k: v for k, v in os.environ.items() if k not in ('ATLAS_NASM_DEFS', 'MKBUILD_BUG', 'ATLAS_STAMP_PLAIN')})
    live = subprocess.run([sys.executable, str(TOOL)], capture_output=True, text=True, cwd=ROOT)
    m = re.search(r'G=(\d+)', live.stdout)
    check('LIVE default image (build/pb686 FULL) measured, exit is 0 or 1 and agrees with G against R = 3,072 (D80 figures are advisory and printed)', b.returncode == 0 and m is not None and
          live.returncode == (0 if int(m.group(1)) >= 3072 else 1) and 'ADVISORY D80 largest block' in live.stdout and 'ADVISORY D80 total free' in live.stdout, '%d %s' % (live.returncode, live.stdout.strip()))
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print('SUMMARY', 'FAILED' if fails else 'ok', 'failures=%d' % fails)
sys.exit(1 if fails else 0)
