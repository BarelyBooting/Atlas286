# SPDX-License-Identifier: MIT
# M15 SMOKEFIX (evidence tooling; no ROM build input): the ONE ROM-staging routine of tools\run-86box.ps1 and tools\c1\run-86box-c1.ps1 (dot-sourced by both).
# Defect it closes (smoke lane, 2026-10-16, measured twice): the rigs staged FIXED names (build\86box-neat\$Rom, build\pb686\*U41-LOW-EVEN.BIN / *U40-HIGH-ODD.BIN), so a
# 'smoke.py --red M15_NO_X' run that SELECTED the -FALLBACK-M15-NO-X files still booted the FULL image beside them (S1 banner rows showed FULL; the staged AMIC206.BIN hashed
# to the FULL 933fbdcc..., not NO-UXP f4ca9318...).  Now:
#   - explicit:  -RomFiles 'a;b' (or env ATLAS_ROM_FILES): EXACTLY these files are staged. ami286: one file -> AMIC206.BIN; pb286: even;odd -> LB_V332P.BIN;HB_V332P.BIN.
#   - legacy (no -RomFiles, for callers outside smoke): the EXACT board.json names in build\ (pb686 even_name / odd_name; 86box-neat build\86box-neat\$Rom); never a glob.
#   - guard:     after the copy every staged file is hashed and written to <run>\staged.json; with -RomSha256 'h1;h2' (or env ATLAS_ROM_SHA256) a staged hash that differs
#                from the selected one REFUSES the run before the emulator starts.  tools\smoke.py also re-hashes the staged files itself after every row (a second measurement).
function Get-AtlasSha256([string]$Path) {   # .NET directly: Get-FileHash fails to autoload in Windows PowerShell when PSModulePath is inherited from pwsh 7 (seen 2026-10-16)
  $sha = [System.Security.Cryptography.SHA256]::Create()
  try { return (($sha.ComputeHash([System.IO.File]::ReadAllBytes($Path)) | ForEach-Object { $_.ToString('x2') }) -join '') } finally { $sha.Dispose() }
}
function Invoke-AtlasRomStage {
  param([string]$Root, [string]$Run, [string]$Src, [string]$Machine, [string]$Rom, [bool]$StockPb, [string]$RomFiles, [string]$RomSha256)
  $isPb = ($Machine -eq 'pb286')
  $dstDir = if ($isPb) { "$Run\roms\machines\pb286" } else { "$Run\roms\machines\ami286" }
  $targets = @(if ($isPb) { 'LB_V332P.BIN', 'HB_V332P.BIN' } else { 'AMIC206.BIN' })   # @(...) around the if: a one-element array assigned from an if-expression unwraps to a string ([0] = 'A'; caught by tools/smoke_stagetest.py A1)
  $want = @(); if ($RomSha256) { $want = @($RomSha256.Split(';') | Where-Object { $_ -ne '' } | ForEach-Object { $_.Trim().ToLower() }) }
  $files = @(); if ($RomFiles) { $files = @($RomFiles.Split(';') | Where-Object { $_ -ne '' } | ForEach-Object { $_.Trim() }) }
  $r = [ordered]@{ ok = $true; reason = ''; machine = $Machine; source = ''; files = @() }
  function refuse([string]$why) { $r.ok = $false; $r.reason = $why; return [pscustomobject]$r }
  if ($StockPb) {                 # 2026-10-25 (D197, D201): an Atlas tool never stages or runs a vendor BIOS; was: the stock 86Box PB286 ROM pair, source 'stock-86box'
    return (refuse '-StockPb: the stock 86Box BIOS is a vendor BIOS; that rung is private-side (D197, D201)')
  } elseif ($files.Count) {
    $r.source = 'explicit'; $srcs = $files
  } elseif ($isPb) {
    $bj = Get-Content (Join-Path $Root 'boards\pb686\board.json') -Raw | ConvertFrom-Json
    $r.source = 'legacy-exact-name'; $srcs = @("$Root\build\pb686\$($bj.even_name)", "$Root\build\pb686\$($bj.odd_name)")
  } else {
    $r.source = 'legacy-exact-name'; $srcs = @("$Root\build\86box-neat\$Rom")
  }
  $srcs = @($srcs)
  if ($srcs.Count -ne $targets.Count) { return (refuse "machine $Machine stages $($targets.Count) file(s) ($($targets -join ', ')) but $($srcs.Count) were given") }
  if ($want.Count -and $want.Count -ne $targets.Count) { return (refuse "$($want.Count) expected sha256 value(s) for $($targets.Count) staged file(s)") }
  for ($i = 0; $i -lt $srcs.Count; $i++) {
    if (-not (Test-Path -LiteralPath $srcs[$i] -PathType Leaf)) { return (refuse "selected image does not exist: $($srcs[$i])") }
  }
  New-Item -ItemType Directory -Force -Path $dstDir | Out-Null
  $bad = @()
  for ($i = 0; $i -lt $srcs.Count; $i++) {
    $dst = Join-Path $dstDir $targets[$i]
    Copy-Item -LiteralPath $srcs[$i] -Destination $dst -Force
    $h = Get-AtlasSha256 $dst
    $e = if ($want.Count) { $want[$i] } else { '' }
    $r.files += [ordered]@{ staged = $targets[$i]; source = (Resolve-Path -LiteralPath $srcs[$i]).Path; sha256 = $h; expected_sha256 = $e; match = $(if ($e) { $h -eq $e } else { $null }) }
    if ($e -and $h -ne $e) { $bad += "$($targets[$i]) staged sha256 $h != selected $e" }
  }
  if ($bad.Count) { $r.ok = $false; $r.reason = 'STAGED-HASH-MISMATCH: ' + ($bad -join '; ') }
  ([pscustomobject]$r | ConvertTo-Json -Depth 5) | Set-Content -Encoding ASCII (Join-Path $Run 'staged.json')
  return [pscustomobject]$r
}
function Format-AtlasRomStage($s) { 'staged=' + (($s.files | ForEach-Object { "$($_.staged):$($_.sha256)" }) -join ',') + " source=$($s.source)" }
