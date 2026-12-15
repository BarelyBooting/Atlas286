# SPDX-License-Identifier: MIT
# C1: a COPY of tools\run-86box.ps1 for the video milestone with its OWN VM directory (build\c1\vm-<Name>) and its OWN emulator lock (Global\Atlas286C1EmuLock-<Name>; runs with different names go in parallel),
# so it never collides with another agent's 86Box runs on the same PC.  Everything else is the parent's convention.  -Video cga | mda | hercules | vga (86Box card names).
# Usage: tools\c1\run-86box-c1.ps1 -Name cga1 -Video cga -Machine ami286 -Disk <img> -Seconds 40   -> build\c1\vm-cga1\{86box.cfg, shot.png, shot0.png, run.txt, disk.img}
# 86Box-only evidence (E); nothing is burned, no COM port, no CF card, no hardware.
param([string]$Name = 'default', [string]$Video2 = '', [int]$Seconds = 20, [string]$Disk = '', [string]$Geom = '', [string]$Type = '', [int]$Mem = 640, [string]$Video = 'vga', [string]$Rom = 'AMIC206.BIN', [string]$Machine = 'ami286', [string]$Floppy = '', [string]$FloppyType = '35_2hd', [string]$Floppy2 = '', [string]$Floppy2Type = '525_2hd', [string]$Nvr = '', [string]$ExtraCfg = '', [string]$Cd = '', [string]$CdChannel = '0:1', [string]$Zip = '', [string]$ZipChannel = '0:1', [string]$ZipType = 'zip_100', [string]$Fpu = '', [string]$ExtraMachine = '', [switch]$StockPb, [string]$KeySeq = '', [int]$PreShot = 0, [string]$RomFiles = $env:ATLAS_ROM_FILES, [string]$RomSha256 = $env:ATLAS_ROM_SHA256)  # M15 SMOKEFIX: exact staging + staged-hash guard, shared with tools\run-86box.ps1 (tools\stagerom.ps1)  # M9c: -KeySeq 'sec:vkhex,sec:vkhex' posts virtual keys at those seconds after start (best effort; e.g. '20:1B' = ESC at 20 s)  # M9c: -StockPb runs 86Box's own installed pb286 ROMs (control run, never committed)  # M9b: -Fpu 287 adds fpu_type to [Machine]; -ExtraMachine adds a raw line there  # M8: -Cd .iso (ATAPI CD-ROM on -CdChannel), -Zip .img (ATAPI Zip), both copied, never modified  # M6: -Floppy raw .img (copied, never modified), -Nvr 128-byte CMOS image staged as nvr\<machine>.nvr  # -Machine pb286: stages build\pb686 even half as LB_V332P.BIN, odd as HB_V332P.BIN (86Box-only; no TACT model)  # -Type: keys to inject after boot, e.g. 'VER' (+Enter); PostMessage, best effort  # -Disk: raw .img (copied into the run dir, never modified in place)
$ErrorActionPreference = 'Stop'
# M12 S1GEOM: the hard-disk geometry comes from tools\hdgeom.json (one place) unless -Geom is given: 86Box reports ATA LBA only for heads > 16 or cylinders >= 1024, and the M12 ROM (D43) refuses a disk without LBA; same sector count as the image
if ($Disk -and -not $Geom) { $hg = Get-Content (Join-Path $PSScriptRoot '..\hdgeom.json') -Raw | ConvertFrom-Json; $secs = [math]::Ceiling((Get-Item $Disk).Length / 512); $Geom = "$($hg.spt), $($hg.heads), $([math]::Max(1, [math]::Ceiling($secs / ($hg.spt * $hg.heads))))" }
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
# M14 T8: ATLAS_86BOX / ATLAS_86BOX_ROMS override the defaults (the rules of tools\toolpaths.py: an empty variable is unset; the roms folder follows 86Box.exe when only that is set)
$emu = if ($env:ATLAS_86BOX) { $env:ATLAS_86BOX } else { '<set ATLAS_86BOX to the full path of 86Box.exe>' }
$src = if ($env:ATLAS_86BOX_ROMS) { $env:ATLAS_86BOX_ROMS } elseif ($env:ATLAS_86BOX) { Join-Path (Split-Path -Parent $env:ATLAS_86BOX) 'roms' } else { '<set ATLAS_86BOX_ROMS to the roms folder>' }
$run = Join-Path $root ("build\c1\vm-" + $Name)
if (Test-Path $run) { Remove-Item -Recurse -Force $run }
New-Item -ItemType Directory -Force -Path "$run\roms\machines\$Machine", "$run\roms\video", "$run\nvr" | Out-Null
Copy-Item "$src\video\*" "$run\roms\video" -Recurse -Force
. (Join-Path (Split-Path -Parent $PSScriptRoot) 'stagerom.ps1')   # M15 SMOKEFIX: exact files, never a glob; staged hashes in staged.json, a mismatch refuses
$stg = Invoke-AtlasRomStage -Root $root -Run $run -Src $src -Machine $Machine -Rom $Rom -StockPb ([bool]$StockPb) -RomFiles $RomFiles -RomSha256 $RomSha256
$stgLine = Format-AtlasRomStage $stg
if (-not $stg.ok) { "REFUSED: $($stg.reason) $stgLine" | Set-Content "$run\run.txt"; Write-Host "REFUSED (the emulator was not started): $($stg.reason)"; exit 3 }
$v2Line = if ($Video2) { "gfxcard_2 = $Video2" } else { '' }   # C1: a second display adapter (86Box gfxcard_2), for the dual-display row
$fpuLine = if ($Fpu) { "fpu_type = $Fpu" } else { '' }
$xm = if ($ExtraMachine) { $ExtraMachine } else { '' }
@"
[General]
confirm_exit = 0
confirm_reset = 0
confirm_save = 0
language = system
vid_renderer = qt_software

[Machine]
machine = $Machine
mem_size = $Mem
cpu_use_dynarec = 0
time_sync = disabled
$fpuLine
$xm

[Video]
gfxcard = $Video
$v2Line

[Input devices]
keyboard_type = keyboard_at
mouse_type = none

[Sound]
sndcard = none

[Network]
net_01_link = 0
"@ | Set-Content -Encoding ASCII "$run\86box.cfg"
$fdcd = @()
if ($Disk) {
  Copy-Item $Disk "$run\disk.img"
  Add-Content -Encoding ASCII "$run\86box.cfg" "`n[Storage controllers]`nhdc = ide_isa`n`n[Hard disks]`nhdd_01_fn = disk.img`nhdd_01_ide_channel = 0:0`nhdd_01_parameters = $Geom, 0, ide`nhdd_01_speed = 1997_5400rpm"
} elseif ($Cd -or $Zip) {
  Add-Content -Encoding ASCII "$run\86box.cfg" "`n[Storage controllers]`nhdc = ide_isa"
}
if ($Cd -eq 'empty') {      # an ATAPI CD-ROM with no disc in the tray
  $fdcd += "cdrom_01_type = 86cd", "cdrom_01_parameters = 1, atapi", "cdrom_01_ide_channel = $CdChannel"
} elseif ($Cd) {
  Copy-Item $Cd "$run\cd.iso"
  $fdcd += "cdrom_01_type = 86cd", "cdrom_01_parameters = 1, atapi", "cdrom_01_ide_channel = $CdChannel", "cdrom_01_image_path = cd.iso"
}
if ($Floppy) {
  Copy-Item $Floppy "$run\fd0.img"
  $fdcd += "fdd_01_type = $FloppyType", "fdd_01_fn = fd0.img"
}
if ($Floppy2) {   # M9e: drive B (default a 5.25 inch 1.2 MB: 525_2hd), image copied to fd1.img, never modified in place
  Copy-Item $Floppy2 "$run\fd1.img"
  $fdcd += "fdd_02_type = $Floppy2Type", "fdd_02_fn = fd1.img"
}
if ($fdcd.Count) { Add-Content -Encoding ASCII "$run\86box.cfg" ("`n[Floppy and CD-ROM drives]`n" + ($fdcd -join "`n")) }
if ($Zip) {
  Copy-Item $Zip "$run\zip.img"
  Add-Content -Encoding ASCII "$run\86box.cfg" "`n[Other removable devices]`nzip_01_type = $ZipType`nzip_01_parameters = 1, atapi`nzip_01_ide_channel = $ZipChannel`nzip_01_image_path = zip.img"
}
if ($ExtraCfg) { Add-Content -Encoding ASCII "$run\86box.cfg" "`n$ExtraCfg" }  # M7: e.g. a COM1 named pipe
if ($Nvr) { Copy-Item $Nvr "$run\nvr\$Machine.nvr" }
Add-Type @"
using System; using System.Runtime.InteropServices; using System.Drawing; using System.Drawing.Imaging;
public static class W {
 [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr dc, uint f);
 [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
 [DllImport("user32.dll")] public static extern bool GetWindowPlacement(IntPtr h, ref WP p);
 [DllImport("user32.dll")] public static extern bool SetWindowPlacement(IntPtr h, ref WP p);
 [StructLayout(LayoutKind.Sequential)] public struct PT { public int X, Y; }
 [StructLayout(LayoutKind.Sequential)] public struct WP { public int length, flags, showCmd; public PT min, max; public RECT normal; }
 [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l);
 [DllImport("user32.dll")] public static extern uint MapVirtualKey(uint c, uint t);
 public static void Key(IntPtr h, uint vk) { uint sc = MapVirtualKey(vk, 0); PostMessage(h, 0x100, (IntPtr)vk, (IntPtr)(1 | (sc << 16))); System.Threading.Thread.Sleep(60); PostMessage(h, 0x101, (IntPtr)vk, (IntPtr)(1 | (sc << 16) | (3u << 30))); System.Threading.Thread.Sleep(60); }
 public static void ParkOffscreen(IntPtr h) {
  WP p = new WP(); p.length = Marshal.SizeOf(typeof(WP)); GetWindowPlacement(h, ref p);
  int w = p.normal.R - p.normal.L, ht = p.normal.B - p.normal.T;
  p.normal.L = -30000; p.normal.T = -30000; p.normal.R = -30000 + w; p.normal.B = -30000 + ht; p.showCmd = 4;
  SetWindowPlacement(h, ref p);
 }
 public struct RECT { public int L,T,R,B; }
 public static void Shot(IntPtr h, string path) {
  RECT r; GetWindowRect(h, out r); int w=Math.Max(r.R-r.L,1), ht=Math.Max(r.B-r.T,1);
  using (var bmp = new Bitmap(w, ht)) { using (var g = Graphics.FromImage(bmp)) { IntPtr dc = g.GetHdc(); PrintWindow(h, dc, 2); g.ReleaseHdc(dc); } bmp.Save(path, ImageFormat.Png); }
 }
}
"@ -ReferencedAssemblies System.Drawing
$mutex = New-Object System.Threading.Mutex($false, ('Global\Atlas286C1EmuLock-' + $Name))
$got = $false
try { $got = $mutex.WaitOne(1800000) } catch [System.Threading.AbandonedMutexException] { $got = $true }
if (-not $got) { Write-Host 'COULD-NOT-RUN: emulator lock not granted'; exit 2 }
$p = $null
try {
  $p = Start-Process -FilePath $emu -ArgumentList @('-P', "`"$run`"", '-R', "`"$run\roms`"", '-N', '-L', "`"$run\86box.log`"") -WindowStyle Minimized -PassThru
  $t0 = Get-Date
  if ($KeySeq) {
    foreach ($ks in $KeySeq.Split(',')) {
      $at, $vk = $ks.Split(':'); $w = [int]$at - [int]((Get-Date) - $t0).TotalSeconds; if ($w -gt 0) { Start-Sleep -Seconds $w }
      $p.Refresh(); if (-not $p.HasExited -and $p.MainWindowHandle -ne 0) { [W]::Key($p.MainWindowHandle, [Convert]::ToUInt32($vk, 16)) }
    }
  }
  if ($PreShot -gt 0) { $w = $PreShot - [int]((Get-Date) - $t0).TotalSeconds; if ($w -gt 0) { Start-Sleep -Seconds $w }; $p.Refresh(); if (-not $p.HasExited -and $p.MainWindowHandle -ne 0) { [W]::ParkOffscreen($p.MainWindowHandle); Start-Sleep -Seconds 2; [W]::Shot($p.MainWindowHandle, "$run\shot0.png") } }
  $rest = $Seconds - [int]((Get-Date) - $t0).TotalSeconds; if ($rest -gt 0) { Start-Sleep -Seconds $rest }
  $p.Refresh()
  $info = "pid=$($p.Id) exited=$($p.HasExited) hwnd=$($p.MainWindowHandle) title=$($p.MainWindowTitle) $stgLine"
  if (-not $p.HasExited -and $p.MainWindowHandle -ne 0) { [W]::ParkOffscreen($p.MainWindowHandle); Start-Sleep -Seconds 3; if ($Type) { foreach ($c in $Type.ToCharArray()) { [W]::Key($p.MainWindowHandle, [int][char]::ToUpper($c)) }; [W]::Key($p.MainWindowHandle, 13); Start-Sleep -Seconds 3 }; [W]::Shot($p.MainWindowHandle, "$run\shot.png") }
  $info | Set-Content "$run\run.txt"
  Write-Host $info
} finally {
  if ($p -and -not $p.HasExited) { Stop-Process -Id $p.Id -Force }
  $mutex.ReleaseMutex()
}
Start-Sleep -Milliseconds 500

