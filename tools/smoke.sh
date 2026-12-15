#!/bin/bash
# SPDX-License-Identifier: MIT
# Atlas 286 smoke suite v1 (A3): one command from Git Bash. Same arguments as tools/smoke.py (see its header): bash tools/smoke.sh [--s0] [--only REGEX] [--freeze --reason "why"] [--red SWITCH --expect-red] [--selftest]
# Exit code: 0 GREEN, 1 RED, 2 INCOMPLETE (could-not-run or partial), 3 REFUSED (empty population, or an input that failed verification; also a refused --freeze).
export PYTHONIOENCODING=utf-8
exec python "$(dirname "$0")/smoke.py" "$@"
