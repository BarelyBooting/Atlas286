# SPDX-License-Identifier: MIT
"""rc1 fix tests on every board WITHOUT an ATAPI driver, at 640 KB of base memory: python tests/test_rc1_fix_noatapi.py

tests/test_rc1_fix.py runs on pb686 unless M9E_BOARD names another board, and the CI runner starts a suite with no environment and no arguments. This
file runs it once per board whose profile does not define ATLAS_ATAPI (derived from boards/*/profile.inc, never typed; ibm5170 at the time of writing),
relays every line with the board in front, and adds nothing of its own to the verdicts. tests/test_rc1_fix_noatapi_512.py is the same at 512 KB.
On such a board the CD, Zip and emulated-floppy rows are the NON-EXPOSURE rows described in tests/test_rc1_fix.py; the fixed-disk, diskette, RC1-D7,
RC1-I15, RC1-F4 and RC1-R2 rows are the ordinary ones.
A board is refused, never passed, when its run shows no RC1-BASE line for the size asked or no NOT EXPOSED line (the run was not the one this file is for).
No board without ATLAS_ATAPI, or none with the base-memory locator for a size below 640 KB: COULD-NOT-RUN, exit 2 (an empty population is not a pass).
CI runs this file in two halves on two machines, test_rc1_fix_noatapi_a.py and _b.py (every other board each), because the time grows with each board.
Lines PASS / FAIL / COULD-NOT-RUN; exit 1 on any FAIL, else 2 on any COULD-NOT-RUN."""
import sys, os, re, pathlib, subprocess
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests'))


def boards_without(cap):
    out = []
    for p in sorted((ROOT / 'boards').iterdir()):
        prof = p / 'profile.inc'
        if (p / 'board.json').is_file() and prof.is_file() and not re.search(r'^\s*%%define\s+%s\b' % cap, prof.read_text(errors='replace'), re.M):
            out.append(p.name)
    return out


def main(base_kb=640, part=0, parts=1):
    from priv import m19_basemem
    boards = boards_without('ATLAS_ATAPI')
    if base_kb != 640:
        boards = [b for b in boards if m19_basemem(b, ())]
    if not boards:
        print('COULD-NOT-RUN no board without ATLAS_ATAPI%s under boards/ (an empty population is not a pass)' % ('' if base_kb == 640 else ' that has the base-memory locator'))
        return 2
    every, boards = boards, boards[part::parts]
    print('INFO part %d of %d at %d KB: %d of %d boards: %s' % (part + 1, parts, base_kb, len(boards), len(every), ' '.join(boards)), flush=True)
    if not boards:
        print('COULD-NOT-RUN no board in this part (an empty population is not a pass)')
        return 2
    fail = cnr = 0
    for b in boards:
        env = dict(os.environ, M9E_BOARD=b, PYTHONIOENCODING='utf-8')
        env.pop('RC1_PRETEND_NO_ATAPI', None)
        r = subprocess.run([sys.executable, str(ROOT / 'tests' / 'test_rc1_fix.py'), '--base=%d' % base_kb], cwd=str(ROOT), env=env, capture_output=True, text=True, encoding='utf-8', errors='replace')
        lines = r.stdout.splitlines()
        for line in lines:
            mm = re.match(r'(PASS|FAIL|COULD-NOT-RUN|INFO)\b ?(.*)', line)
            print('%s [%s %d KB] %s' % (mm.group(1), b, base_kb, mm.group(2)) if mm else '     [%s %d KB] %s' % (b, base_kb, line), flush=True)
        if r.stderr.strip():
            print('     [%s %d KB] stderr: %s' % (b, base_kb, r.stderr.strip()[-600:]))
        nf = sum(1 for l in lines if l.startswith('FAIL'))
        base_ok = any(l.startswith('PASS RC1-BASE') and ('with %d KB' % base_kb) in l for l in lines) or (base_kb == 640 and not m19_basemem(b, ()))
        nx = sum(1 for l in lines if l.startswith('PASS') and 'NOT EXPOSED' in l)
        tot = re.search(r'^(\d+) PASS, (\d+) FAIL$', r.stdout, re.M)
        if r.returncode == 1 or nf:
            fail += 1
        elif r.returncode != 0 or not tot or not base_ok or not nx:
            cnr += 1
            print('COULD-NOT-RUN [%s %d KB] exit %d, summary line %s, RC1-BASE line for this size %s, NOT EXPOSED lines %d: not the run this file is for' % (
                b, base_kb, r.returncode, 'present' if tot else 'missing', 'present' if base_ok else 'missing', nx))
        print('INFO [%s %d KB] exit %d, %s' % (b, base_kb, r.returncode, tot.group(0) if tot else 'no summary line'))
    return 1 if fail else (2 if cnr else 0)


if __name__ == '__main__':
    sys.exit(main(640))
