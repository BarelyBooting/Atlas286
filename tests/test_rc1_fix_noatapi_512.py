# SPDX-License-Identifier: MIT
"""rc1 fix tests on every board without an ATAPI driver that has the base-memory locator, at 512 KB of base memory:
python tests/test_rc1_fix_noatapi_512.py

The same run as tests/test_rc1_fix_noatapi.py (read that file) with `--base=512`: every machine of tests/test_rc1_fix.py has its RAM from 512 KB to
640 KB unmapped (open bus), as tests/test_m19_5170mem.py models a 512 KB board, and RC1-BASE checks that POST found 512 KB. The fixed-disk, buffer and
CMOS-interrupt rows run there as they do at 640 KB."""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import test_rc1_fix_noatapi

if __name__ == '__main__':
    sys.exit(test_rc1_fix_noatapi.main(512))
