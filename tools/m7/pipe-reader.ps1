# SPDX-License-Identifier: MIT
# M7: serve the named pipe 86Box's COM1 connects to and append everything received to a file (read-only; sends nothing unless -Send).
param([string]$Pipe = 'atlas', [string]$Out, [int]$Seconds = 45, [string]$Send = '')
$c = New-Object System.IO.Pipes.NamedPipeServerStream($Pipe, [System.IO.Pipes.PipeDirection]::InOut, 1, [System.IO.Pipes.PipeTransmissionMode]::Byte, [System.IO.Pipes.PipeOptions]::Asynchronous)
$end = (Get-Date).AddSeconds($Seconds)
$w = $c.WaitForConnectionAsync()
while (-not $w.IsCompleted -and (Get-Date) -lt $end) { Start-Sleep -Milliseconds 100 }
if (-not $w.IsCompleted) { 'NOT-CONNECTED' | Set-Content $Out; exit 2 }
$fs = [System.IO.File]::Open($Out, 'Create', 'Write', 'Read')
if ($Send) { $b = [Text.Encoding]::ASCII.GetBytes($Send.Replace('\r', "`r")); $c.Write($b, 0, $b.Length); $c.Flush() }
$buf = New-Object byte[] 256
while ((Get-Date) -lt $end) {
  $t = $c.ReadAsync($buf, 0, 256)
  while (-not $t.IsCompleted -and (Get-Date) -lt $end) { Start-Sleep -Milliseconds 50 }
  if ($t.IsCompleted -and $t.Result -gt 0) { $fs.Write($buf, 0, $t.Result); $fs.Flush() } elseif ($t.IsCompleted) { break }
}
$fs.Close()
