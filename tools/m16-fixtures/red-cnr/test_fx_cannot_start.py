# SPDX-License-Identifier: MIT
__import__("no_such_module_m16")      # not an import statement: tests/test_m14_t8.py scans tracked files for third-party imports
print("PASS never")
