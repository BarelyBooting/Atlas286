#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""tools/eprom_check.py, one row per thing a read-back can be.  Made-up ROM files; no programmer, no chip.  Usage: python tests/test_eprom_check.py"""
import hashlib, pathlib, random, subprocess, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
TOOL = ROOT / 'tools' / 'eprom_check.py'
K = 0x8000
rng = random.Random(286)
EVEN, ODD = (bytes(rng.randrange(256) for _ in range(K)) for _ in range(2))
BOTH = bytes(b for p in zip(EVEN, ODD) for b in p)
BLANK = b'\xff' * K


def flip(data, at, bit):
    b = bytearray(data)
    b[at] ^= 1 << bit
    return bytes(b)


def bit_at(data, value):
    return next((i, n) for i in range(100, K) for n in range(8) if data[i] >> n & 1 == value)


n_pass = n_fail = 0


def check(name, chip, dump, code, *words, ref='X-U41-LOW-EVEN.BIN', sums=None):
    global n_pass, n_fail
    with tempfile.TemporaryDirectory() as t:
        d = pathlib.Path(t)
        for n, v in (('X-U41-LOW-EVEN.BIN', EVEN), ('X-U40-HIGH-ODD.BIN', ODD), ('X-COMBINED.BIN', BOTH)):
            (d / n).write_bytes(v)
        if sums is not None:
            (d / 'SHA256SUMS').write_text('%s  %s\n' % (sums, ref))
        if dump is not None:
            (d / 'dump.bin').write_bytes(dump)
        r = subprocess.run([sys.executable, str(TOOL), '--chip', chip, str(d / ref), str(d / 'dump.bin')], capture_output=True, text=True)
    ok = r.returncode == code and all(w in r.stdout for w in words)
    n_pass, n_fail = n_pass + ok, n_fail + (not ok)
    print('PASS' if ok else 'FAIL', name, '| exit %d: %s' % (r.returncode, r.stdout.strip().splitlines()[-1:] or r.stderr.strip()[-200:]))


zero_i, zero_n = bit_at(EVEN, 0)
one_i, one_n = bit_at(EVEN, 1)
q = K // 2
check('good 27C256', '27c256', EVEN, 0, 'RIGHT')
check('good 27C512, the file twice', '27c512', EVEN * 2, 0, 'RIGHT', 'both halves')
check('good odd chip against the odd file', '27c256', ODD, 0, 'RIGHT', ref='X-U40-HIGH-ODD.BIN')
check('good, with a matching SHA256SUMS', '27c256', EVEN, 0, 'matches SHA256SUMS', sums=hashlib.sha256(EVEN).hexdigest())
check('even and odd swapped, 27C256', '27c256', ODD, 1, 'SWAPPED FILES')
check('even and odd swapped, 27C512', '27c512', ODD * 2, 1, 'SWAPPED FILES')
check('16 KB halves exchanged', '27c256', EVEN[q:] + EVEN[:q], 1, 'HALVES SWAPPED')
check('27C512 with only the lower half programmed', '27c512', EVEN + BLANK, 1, 'WRONG CHIP HALF', '8000h-FFFFh is blank')
check('27C512 with only the upper half programmed', '27c512', BLANK + EVEN, 1, 'WRONG CHIP HALF', '0000h-7FFFh is blank')
check('27C512 with the other file in one half', '27c512', EVEN + ODD, 1, 'WRONG CHIP HALF', 'other file')
check('COMBINED burned: first half in a 27C256', '27c256', BOTH[:K], 1, 'COMBINED FILE')
check('COMBINED burned whole into a 27C512', '27c512', BOTH, 1, 'COMBINED FILE')
check('doubled image from a chip called a 27C256', '27c256', EVEN * 2, 1, 'DOUBLED IMAGE')
check('a 27C512 read as 32 KB', '27c512', EVEN, 1, 'WRONG SIZE')
check('each 16 KB repeated', '27c256', EVEN[:q] * 2, 1, 'DOUBLED 16 KB')
check('blank 27C256', '27c256', BLANK, 1, 'BLANK')
check('blank 27C512', '27c512', BLANK * 2, 1, 'BLANK')
check('one bit that did not program', '27c256', flip(EVEN, zero_i, zero_n), 1, 'ONE BIT WRONG at %04Xh' % zero_i, 'program again')
check('one bit that reads 0 for 1', '27c256', flip(EVEN, one_i, one_n), 1, 'ONE BIT WRONG at %04Xh' % one_i, 'erase')
check('one bit in the upper copy of a 27C512', '27c512', EVEN + flip(EVEN, zero_i, zero_n), 1, 'ONE BIT WRONG at %04Xh' % (K + zero_i))
check('many bytes wrong', '27c256', bytes(2000) + EVEN[2000:], 1, 'DIFFERENT')
check('a truncated dump', '27c256', EVEN[:-1], 1, 'WRONG SIZE')
check('no dump file: could not check', '27c256', None, 2, 'COULD NOT CHECK')
check('released file does not match SHA256SUMS: could not check', '27c256', EVEN, 2, 'COULD NOT CHECK', sums='0' * 64)
check('COMBINED given as the released file: could not check', '27c256', EVEN, 2, 'COULD NOT CHECK', ref='X-COMBINED.BIN')
print('RESULT test_eprom_check: %d PASS, %d FAIL' % (n_pass, n_fail))
sys.exit(1 if n_fail or not n_pass else 0)
