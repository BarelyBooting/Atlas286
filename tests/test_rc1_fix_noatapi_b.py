# SPDX-License-Identifier: MIT
"""Half 2 of 2 of tests/test_rc1_fix_noatapi.py (read that file): every other board without an ATAPI driver, at 640 KB of base memory.
The other half is tests/test_rc1_fix_noatapi_a.py. CI needs both. python tests/test_rc1_fix_noatapi_b.py"""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import test_rc1_fix_noatapi

if __name__ == '__main__':
    sys.exit(test_rc1_fix_noatapi.main(640, 1, 2))
