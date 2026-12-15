# SPDX-License-Identifier: MIT
# Atlas 286 smoke suite v1 (A3): one command from PowerShell. Same arguments as tools\smoke.py (see its header): .\tools\smoke.ps1 [--s0] [--only REGEX] [--freeze --reason "why"] [--red SWITCH --expect-red] [--selftest]
# S1 drives 86Box through Git's bash (tools\*.sh); this wrapper only finds Python and passes the exit code on (0 GREEN, 1 RED, 2 INCOMPLETE, 3 REFUSED).
$ErrorActionPreference = 'Stop'
$env:PYTHONIOENCODING = 'utf-8'
$py = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $py) { Write-Host 'COULD-NOT-RUN: python not found on PATH'; exit 2 }
& $py (Join-Path $PSScriptRoot 'smoke.py') @args
exit $LASTEXITCODE
