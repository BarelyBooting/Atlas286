#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""M15 tooling (D80, D56 floor), changed for M17 by D143 T-01 (2026-10-25): python tools/floorcheck.py [image | --build]   (default: the pb686 FULL image named in boards/pb686/board.json, under build/pb686)
D143 T-01 (the owner): "RT2 alone governs M17 (G minus high estimates at least R = 3,072). D80's 8,192 B largest-block floor becomes advisory; its 12,288 B total-free figure stays advisory too.
D99 does not carry past M15. floorcheck.py follows as a tool change (advisory lines, not FAIL)."
G = the largest run of FFh that ends below E05B (a run that crosses E05B counts up to E05A); R = 3,072 (RT2: 2,048 defect reserve + 1,024 emergency margin).  The high estimates of the planned
items are a plan quantity the coordinator tracks, not a property of an image, so this tool enforces only the floor every image must clear: G >= R.  An image with no FFh run below E05B has G = 0.
The D80 figures (largest block >= 8,192, total free in runs of 64 or more >= 12,288) are still measured and printed, as ADVISORY lines that never change the exit code.  The line also says
whether G is the same block as the largest block (the largest block can sit in the fixed region E05B-FFFF).
--build (D120 (6), 2026-10-21): first build that image from this tree (tools/build.py boards/pb686, no test defines), then measure it.  This is the floor row of
tools/m16_test.py, so a FAIL on the live image is a FAIL of the loop (the LIVE row of tests/test_m17_floorcheck.py only checks that the exit agrees with G and R).
Free space is measured as docs/M15-BUDGET-2026-10-13.md section 1.1 (runs.py) does: free = bytes in runs of FFh of 64 or more; largest = the longest contiguous run of FFh.
Exit 0 G >= R; 1 FAIL (G < R; the space-recovery decision is the owner's plan, this tool only reports); 2 error / could-not-run (usage, missing, unreadable or
wrong-size image, or an image that is not a file: never a pass).  The numbers are printed on every outcome that measured anything.
The GAPS lines (0.95, D434) show what the declared blocks in the gaps of the fixed region use. They are advisory: a block that is too long stops the build.
It measures; it does not authorise anything."""
import sys, os, json, pathlib, hashlib, subprocess
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import fixedmap

ROOT = pathlib.Path(__file__).resolve().parent.parent
ADVISORY_FREE = 12288          # D80 total-free figure: advisory since D143 T-01
ADVISORY_LARGEST = 8192        # D80 largest-block figure: advisory since D143 T-01
R = 3072                       # RT2: 2,048 B defect reserve + 1,024 B emergency margin
G_LIMIT = 0xE05B               # G counts FFh runs below this offset; E05B-FFFF is the fixed region
RUN_MIN = 64
IMAGE_BYTES = 0x10000


def runs(b, minlen=1):
    """[(offset, length)] of every run of FFh of at least minlen"""
    out, i, n = [], 0, len(b)
    while i < n:
        if b[i] == 0xFF:
            j = i
            while j < n and b[j] == 0xFF:
                j += 1
            if j - i >= minlen:
                out.append((i, j - i))
            i = j
        else:
            i += 1
    return out


def measure(b):
    r = runs(b, RUN_MIN)
    free = sum(n for _, n in r)
    big = max(r, key=lambda x: x[1]) if r else (0, 0)
    return free, big[1], big[0]


def gpile(b):
    """(G, offset): the longest run of FFh below G_LIMIT, a run that crosses G_LIMIT counted up to G_LIMIT - 1; (0, 0) when no byte below G_LIMIT is FFh"""
    best = (0, 0)
    for o, n in runs(b[:G_LIMIT]):
        if n > best[0]:
            best = (n, o)
    return best


def default_image():
    cfg = json.loads((ROOT / 'boards' / 'pb686' / 'board.json').read_text())
    return ROOT / 'build' / cfg['name'] / cfg['output']


def main(argv):
    if argv and argv[0] in ('-h', '--help') and len(argv) == 1:      # UX-T-22: asking for help is not a failure
        print('usage: python tools/floorcheck.py [image]   (default image: the pb686 FULL build)'); print('Exit 0 G >= R; 1 FAIL (G < R); 2 could-not-run'); return 0
    if len(argv) > 1 or (argv and argv[0] in ('-h', '--help')):
        print('usage: python tools/floorcheck.py [image]'); return 2
    if argv == ['--build']:
        env = {k: v for k, v in os.environ.items() if k not in ('ATLAS_NASM_DEFS', 'MKBUILD_BUG', 'MKBUILD_TESTMODE', 'ATLAS_STAMP_PLAIN', 'ATLAS_HELP_FILE', 'MKHELP_BUG')}
        b = subprocess.run([sys.executable, str(ROOT / 'tools' / 'build.py'), 'boards/pb686'], cwd=ROOT, capture_output=True, text=True, env=env)
        if b.returncode:
            print('floorcheck: COULD-NOT-RUN: tools/build.py boards/pb686 exit %d: %s' % (b.returncode, (b.stdout + b.stderr).strip()[-300:])); return 2
        argv = []
    try:
        path = pathlib.Path(argv[0]) if argv else default_image()
        if not path.is_file():
            print('floorcheck: COULD-NOT-RUN: %s is not a file (build the pb686 FULL image first)' % path); return 2
        b = path.read_bytes()
    except (OSError, ValueError, KeyError) as e:
        print('floorcheck: COULD-NOT-RUN: %s' % e); return 2
    if len(b) != IMAGE_BYTES:
        print('floorcheck: COULD-NOT-RUN: %s is %d bytes, an image is %d (an empty or truncated image is never a pass)' % (path, len(b), IMAGE_BYTES)); return 2
    free, largest, at = measure(b)
    g, gat = gpile(b)
    print('floorcheck: %s sha256 %s free>=%d=%d largest=%d at F000:%04X   G=%d at F000:%04X   R=%d   margin G %+d'
          % (path.name, hashlib.sha256(b).hexdigest()[:16], RUN_MIN, free, largest, at, g, gat, R, g - R))
    print('floorcheck: ADVISORY D80 largest block %d %s %d (%s %d)  [advisory since D143 T-01, never fails]'
          % (largest, '>=' if largest >= ADVISORY_LARGEST else '<', ADVISORY_LARGEST, 'margin' if largest >= ADVISORY_LARGEST else 'short by', abs(largest - ADVISORY_LARGEST)))
    print('floorcheck: ADVISORY D80 total free %d %s %d (%s %d)  [advisory since D143 T-01, never fails]'
          % (free, '>=' if free >= ADVISORY_FREE else '<', ADVISORY_FREE, 'margin' if free >= ADVISORY_FREE else 'short by', abs(free - ADVISORY_FREE)))
    if g and gat == at and g == largest:
        print('floorcheck: ADVISORY G is the same block as the largest block (F000:%04X)' % gat)
    else:
        print('floorcheck: ADVISORY G is not the same block as the largest block: G=%d at F000:%04X, largest=%d at F000:%04X (%s)'
              % (g, gat, largest, at, 'the largest block is at or above E05B, the fixed region' if at + largest > G_LIMIT else 'another run below E05B'))
    use = fixedmap.gap_use(b)
    print('floorcheck: GAPS of the fixed region: %d of %d bytes used' % (sum(u for _, _, u, _ in use), sum(n for _, n, _, _ in use)))
    print('floorcheck: GAPS largest free run in each: ' + '  '.join('%04X %d/%d' % (a, f, n) for a, n, _, f in use))
    if g < R:
        print('floorcheck: FAIL: G %d < R %d (short by %d): RT2 admits no further ROM code (D143 T-01)' % (g, R, R - g)); return 1
    print('floorcheck: OK'); return 0

if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
