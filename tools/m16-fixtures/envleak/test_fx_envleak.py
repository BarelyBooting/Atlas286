# SPDX-License-Identifier: MIT
import os
# S33: a suite the runner starts must not inherit the run root of the run that started it (a nested premerge would find it held)
print("FAIL M16_RUN_ROOT leaked into the suite: %s" % os.environ["M16_RUN_ROOT"] if os.environ.get("M16_RUN_ROOT") else "PASS fixture: no run root inherited")
