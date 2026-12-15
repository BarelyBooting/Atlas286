# SPDX-License-Identifier: MIT
"""M17 tooling (D143 T-01, 2026-10-25; tools and tests, no ROM source).  python tests/test_m17_floorcheck.py
T-01: RT2 alone governs M17.  G = the largest FFh run that ends below E05B (a run that crosses E05B counts up to E05A); the milestone needs G minus the planned items' high
estimates >= R = 3,072.  The high estimates are a plan quantity, not an image property, so tools/floorcheck.py can only enforce the floor that is always true of an image:
G >= R.  D80's two figures (largest block 8,192, total free 12,288) are printed as ADVISORY lines and never change the exit code.
Exit 0 G >= R; 1 FAIL (G < R, including no FFh run below E05B at all); 2 error / could-not-run (unchanged).
Fixtures (synthetic 65,536-byte images, 00h filler, FFh free space); each limit is driven on both sides:
  (a) A-D80-LOW-ADVISORY  largest 8,000, total 11,000, G 8,000: the old tool FAILed it; now exit 0 with both D80 figures as ADVISORY lines
      A2-TOTAL-ADVISORY      G 4,000 and total 4,000 (far under 12,288): exit 0, ADVISORY on the total
  (b) B-G-3000               G 3,000: exit 1, names G and R        B2-G-3071: exit 1 (one byte under)
  (c) C-G-3072               G exactly 3,072: exit 0               C2-G-3073: exit 0
  (d) D-NO-RUN-BELOW-E05B    no FFh run below E05B (only FFh bytes above it): exit 1 with G=0, no traceback        D2-ALL-ZERO: every byte 00h, exit 1, no traceback
  E-G-NOT-LARGEST            a 7,000 B run above E05B is the largest block, G is the 5,000 B run below it: G is 5,000, the output says they differ, exit 0
  F-CROSSING                 one run that starts below E05B and goes on past it: G counts it up to E05A only
  F2-SHORT-SPLIT             G is the largest run below E05B, not the total of the runs below it (two runs of 2,000 are G 2,000: exit 1)
  MISSING / EMPTY / SHORT-IMAGE / DIRECTORY / two arguments -> 2
plus: the header comment names the ruling (D143 T-01), and the real build (this tree, board pb686) is measured and reported, never pinned (the live population decides)."""
import sys, os, pathlib, subprocess, tempfile, shutil, re
ROOT = pathlib.Path(__file__).resolve().parent.parent
TOOL = ROOT / 'tools' / 'floorcheck.py'
R = 3072
E05B = 0xE05B
fails = 0
def check(name, ok, msg=''):
    global fails
    fails += (not ok)
    print('PASS' if ok else 'FAIL', name, '|', str(msg).replace('\n', ' / ')[:360])

def image(blocks, high=()):
    """65,536 bytes of 00h with FFh runs of the given lengths below E05B (largest first is not required), separated by one 00h byte so adjacent runs never merge;
    `high` is a list of (offset, length) FFh runs placed explicitly (used for the fixed region at or above E05B)"""
    b = bytearray(0x10000)
    pos = 1
    for n in blocks:
        b[pos:pos + n] = b'\xff' * n
        pos += n + 1
    assert pos <= E05B
    for o, n in high:
        b[o:o + n] = b'\xff' * n
    return bytes(b)

def run(path):
    r = subprocess.run([sys.executable, str(TOOL), str(path)], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr

tmp = pathlib.Path(tempfile.mkdtemp(prefix='floorcheck17-'))
try:
    def case(name, data, rc, needles=(), absent=()):
        p = tmp / (name + '.bin'); p.write_bytes(data)
        got, out = run(p)
        check('%s exit %d' % (name, rc), got == rc and all(n in out for n in needles) and not any(a in out for a in absent) and 'Traceback' not in out, 'got %d; %s' % (got, out.strip()))
        return out
    # (a) D80's figures breached, G above R: pass, and say so in ADVISORY lines
    out = case('A-D80-LOW-ADVISORY', image([8000, 3000]), 0, ('free>=64=11000', 'largest=8000', 'G=8000', 'ADVISORY', 'floorcheck: OK'), ('BREACH', 'FAIL'))
    adv = [l for l in out.splitlines() if 'ADVISORY' in l]
    check('A-D80-LOW-ADVISORY: one ADVISORY line names 8192 and one names 12288', any('8192' in l for l in adv) and any('12288' in l for l in adv), adv)
    case('A2-TOTAL-ADVISORY', image([4000]), 0, ('free>=64=4000', 'G=4000', 'ADVISORY', 'floorcheck: OK'), ('BREACH', 'FAIL'))
    # (b) G below R: fail, naming G and R
    case('B-G-3000', image([3000, 3000]), 1, ('G=3000', 'FAIL', '3072'))
    case('B2-G-3071', image([3071, 3071]), 1, ('G=3071', 'FAIL'))
    # (c) G exactly R, and one over: pass
    case('C-G-3072', image([3072]), 0, ('G=3072', 'floorcheck: OK'), ('FAIL',))
    case('C2-G-3073', image([3073]), 0, ('G=3073', 'floorcheck: OK'), ('FAIL',))
    # (d) no FFh run below E05B: a fail, not a crash
    case('D-NO-RUN-BELOW-E05B', image([], [(0xE100, 4000)]), 1, ('G=0', 'FAIL'))
    case('D2-ALL-ZERO', bytes(0x10000), 1, ('G=0', 'FAIL'))
    # E: the largest block is in the fixed region, G is a different (smaller) block
    out = case('E-G-NOT-LARGEST', image([5000], [(0xE100, 7000)]), 0, ('largest=7000', 'G=5000', 'floorcheck: OK'), ('FAIL',))
    check('E-G-NOT-LARGEST: the output says G is not the largest block', 'G=5000' in out and re.search(r'not the (same|largest)|differs', out) is not None, out.strip())
    out = case('E2-G-IS-LARGEST', image([6000], [(0xE100, 500)]), 0, ('largest=6000', 'G=6000'), ('FAIL',))
    check('E2-G-IS-LARGEST: the output says G is the same block as the largest', 'same block' in out, out.strip())
    # F: a run that crosses E05B counts up to E05A only (here 0xD000..0xFFFF is 12,288 B, 4,181 B of it below E05B)
    case('F-CROSSING', image([], [(0xD000, 0x3000)]), 0, ('largest=12288', 'G=%d' % (E05B - 0xD000), 'floorcheck: OK'), ('FAIL',))
    case('F2-SHORT-SPLIT', image([2000, 2000]), 1, ('G=2000', 'FAIL'))
    # could-not-run family: none may exit 0 or 1 (unchanged from M15)
    got, out = run(tmp / 'does-not-exist.bin'); check('MISSING exit 2', got == 2 and 'floorcheck: COULD-NOT-RUN' in out, '%d %s' % (got, out.strip()))
    (tmp / 'empty.bin').write_bytes(b''); got, out = run(tmp / 'empty.bin'); check('EMPTY exit 2', got == 2 and 'floorcheck: COULD-NOT-RUN' in out, '%d %s' % (got, out.strip()))
    (tmp / 'short.bin').write_bytes(b'\xff' * 32768); got, out = run(tmp / 'short.bin'); check('SHORT-IMAGE (32 KB, all FFh) exit 2', got == 2 and 'floorcheck: COULD-NOT-RUN' in out, '%d %s' % (got, out.strip()))
    got, out = run(tmp); check('DIRECTORY exit 2', got == 2 and 'floorcheck: COULD-NOT-RUN' in out, '%d %s' % (got, out.strip()))
    r = subprocess.run([sys.executable, str(TOOL), str(tmp / 'a'), str(tmp / 'b')], capture_output=True, text=True)
    check('two image arguments exit 2 (usage)', r.returncode == 2 and 'usage' in r.stdout + r.stderr, r.returncode)
    # the ruling reference is in the tool's header comment
    head = TOOL.read_text(encoding='utf-8').split('import sys', 1)[0]
    check('floorcheck.py header cites D143 T-01', 'D143' in head and 'T-01' in head, head[:200])
    # the live image: built here by the tool's own default path; report, do not pin
    b = subprocess.run([sys.executable, str(ROOT / 'tools' / 'build.py'), 'boards/pb686'], cwd=ROOT, capture_output=True, text=True, env={k: v for k, v in os.environ.items() if k not in ('ATLAS_NASM_DEFS', 'MKBUILD_BUG', 'ATLAS_STAMP_PLAIN')})
    live = subprocess.run([sys.executable, str(TOOL)], capture_output=True, text=True, cwd=ROOT)
    m = re.search(r'G=(\d+)', live.stdout)
    check('LIVE default image (build/pb686 FULL) measured, exit is 0 or 1 and agrees with G against R', b.returncode == 0 and m is not None and
          live.returncode == (0 if int(m.group(1)) >= R else 1), '%d %s' % (live.returncode, live.stdout.strip()))
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print('SUMMARY', 'FAILED' if fails else 'ok', 'failures=%d' % fails)
sys.exit(1 if fails else 0)
