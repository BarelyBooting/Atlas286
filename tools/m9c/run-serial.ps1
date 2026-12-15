# SPDX-License-Identifier: MIT
# M9c: run a disk image in private offscreen 86Box with COM1 on a named pipe; everything the BIOS (TRACE_SHUT build) sends is appended to -Out. 86Box-only evidence.
# usage: run-serial.ps1 -Out results\m9c\x.trace -Machine ami286|pb286 -Mem 8192 -Disk img -Seconds 120 [-Nvr nvr]
param([string]$Out, [string]$Machine = 'ami286', [string]$Disk, [int]$Seconds = 120, [int]$Mem = 8192, [string]$Pipe = 'atlas86c', [string]$Nvr = '<repo>\build\m8\def-nofd.nvr')
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$bp = '\.\pipe\' + $Pipe
$cfg = "[Ports (COM & LPT)]`nserial1_enabled = 1`nserial1_device = serial_passthrough`n`n[Serial Passthrough (COM) #1]`nmode = named_pipe`n`n[Named Pipe (COM) #1]`npath = $bp`n"
$rd = Start-Process powershell -WindowStyle Hidden -PassThru -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$here\..\m7\pipe-reader.ps1`"", '-Pipe', $Pipe, '-Out', "`"$Out`"", '-Seconds', ($Seconds + 40), '-Send', "`"`"")
& "$here\..\run-86box.ps1" -Seconds $Seconds -Machine $Machine -Mem $Mem -Disk $Disk -Nvr $Nvr -ExtraCfg $cfg
Start-Sleep -Seconds 2
if (-not $rd.HasExited) { Stop-Process -Id $rd.Id -Force }
