# SPDX-License-Identifier: MIT
import time
# S34: takes 4 s; --timeout 2 must cut it off, --timeout 2 --timeout-scale 3 (6 s) must not
time.sleep(4)
print("PASS fixture: slept 4 s")
