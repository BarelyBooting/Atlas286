# SPDX-License-Identifier: MIT
# M7: run the board in a private offscreen 86Box with COM1 on a named pipe, capture what the BIOS sends (86Box-only evidence).
# usage: run-serial.ps1 -Out build\m7\x.txt [-Machine ami286|pb286] [-Disk img] [-Send 'ATLAS!\r'] [-Seconds 30]
param([string]$Out, [string]$Machine = 'ami286', [string]$Disk = '', [int]$Seconds = 30, [string]$Send = '', [string]$Pipe = 'atlas86', [string]$Extra = '', [int]$Mode = 4)
$here = $PSScriptRoot
$bp = '\\.\pipe\' + $Pipe
$cfg = "[Ports (COM & LPT)]`nserial1_enabled = 1`nserial1_device = serial_passthrough`n`n[Serial Passthrough (COM) #1]`nmode = named_pipe`n`n[Named Pipe (COM) #1]`npath = $bp`n" + $Extra
$rd = Start-Process powershell -WindowStyle Hidden -PassThru -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$here\pipe-reader.ps1`"", '-Pipe', $Pipe, '-Out', "`"$Out`"", '-Seconds', ($Seconds + 15), '-Send', "`"$Send`"")
$a = @{ Seconds = $Seconds; Machine = $Machine; ExtraCfg = $cfg }
if ($Disk) { $a.Disk = $Disk }
if ($Machine -eq 'pb286') { $a.Mem = 2048 }
& "$here\..\run-86box.ps1" @a
Start-Sleep -Seconds 2
if (-not $rd.HasExited) { Stop-Process -Id $rd.Id -Force }
