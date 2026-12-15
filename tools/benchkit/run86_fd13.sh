#!/bin/bash
# SPDX-License-Identifier: MIT
# M18 FD-13 86Box rig (D177, D224 item 3): a DOS disk on the SECONDARY IDE channel (170h-177h/376h, IRQ 15) of the 86box-neat board (ami286), both directions.
# usage: run86_fd13.sh [seconds]   -> build/fd13rig/<run>.{png,mark,cfg,saved.cfg,run.txt} and build/fd13rig/summary.txt; exit 0 only when every run matches its expectation
# Builds the FULL image and the RED image (-DM18_NO_FD13), then boots a copy of build/m9b/him/rig-himem.img whose AUTOEXEC.BAT writes C:\FD13MARK.TXT.
# A marker pulled back out of the disk = DOS booted from it.  86Box 6.0 keys (from the binary and from the config 86Box re-saves on exit):
#   hdc_1 = ide_isa_2ch   "ISA PC/AT IDE Controller (Dual-Channel)": primary 1F0h/3F6h IRQ 14 and secondary 170h/376h IRQ 15
#   hdc_1 = ide_isa       "ISA PC/AT IDE Controller": primary only (the key control K1: a disk on 1:0 must then be invisible)
#   hdd_01_ide_channel = 1:0   the secondary channel, master
# Uses tools/run-86box.ps1 unchanged (-ExtraCfg carries the storage sections; no -Disk, so it writes none of its own).  86Box-only evidence.
cd "$(dirname "$0")/../.."
sec=${1:-30}
O=build/fd13rig
mkdir -p $O
W="$(cygpath -w "$PWD")"
BASE=build/m9b/him/rig-himem.img
NVR=build/m8/def-nofd.nvr
for f in $BASE $NVR; do [ -f $f ] || { echo "COULD-NOT-RUN: missing $f"; exit 2; }; done

# the two images; M18_NO_* keeps the board.json file name, so each is copied out under its own name and staged by exact path and hash
python tools/build.py boards/86box-neat | tail -1 || { echo "COULD-NOT-RUN: FULL build failed"; exit 2; }
cp build/86box-neat/AMIC206.BIN $O/AMIC206-FULL.BIN
ATLAS_NASM_DEFS=-DM18_NO_FD13 python tools/build.py boards/86box-neat | tail -1 || { echo "COULD-NOT-RUN: RED build failed"; exit 2; }
cp build/86box-neat/AMIC206.BIN $O/AMIC206-NOFD13.BIN
python tools/build.py boards/86box-neat | tail -1    # leave the FULL image in build/86box-neat for later callers
hF=$(sha256sum $O/AMIC206-FULL.BIN | cut -d' ' -f1); hR=$(sha256sum $O/AMIC206-NOFD13.BIN | cut -d' ' -f1)
[ "$hF" != "$hR" ] || { echo "COULD-NOT-RUN: FULL and RED images are identical ($hF)"; exit 2; }
echo "FULL $hF"; echo "RED  $hR"

secs=$(( ($(stat -c %s $BASE) + 511) / 512 ))
spt=$(python -c "import json;print(json.load(open('tools/hdgeom.json'))['spt'])"); hds=$(python -c "import json;print(json.load(open('tools/hdgeom.json'))['heads'])")
cyl=$(( (secs + spt * hds - 1) / (spt * hds) ))

# one 86Box at a time on this PC: wait (bounded, 30 min) while any 86Box runs; run-86box.ps1 also takes Global\Atlas286EmuLock
wait86() {
  local n=0
  while tasklist //FI "IMAGENAME eq 86Box.exe" 2>/dev/null | grep -qi 86box.exe; do
    n=$((n + 1)); [ $n -gt 180 ] && { echo "COULD-NOT-RUN: an 86Box was still running after 30 min"; exit 2; }
    sleep 10
  done
}

# run <label> <FULL|RED> <hdc> <channel> <expect BOOT|NOBOOT>
fails=0; cnr=0
: > $O/summary.txt
run() {
  local l=$1 img=$2 hdc=$3 ch=$4 want=$5
  local rom=$O/AMIC206-FULL.BIN h=$hF
  [ $img = RED ] && { rom=$O/AMIC206-NOFD13.BIN; h=$hR; }
  rm -f $O/$l.*
  python tools/m9c/mkhd.py $O/$l.img $BASE --text "AUTOEXEC.BAT=@ECHO OFF|ECHO FD13RIG $l>C:\\FD13MARK.TXT|VER>>C:\\FD13MARK.TXT|ECHO FD13RIG $l: DOS booted from C:" --text "CONFIG.SYS=FILES=30" | tail -1
  printf '[Storage controllers]\r\nhdc_1 = %s\r\n\r\n[Hard disks]\r\nhdd_01_fn = %s\r\nhdd_01_ide_channel = %s\r\nhdd_01_parameters = %s, %s, %s, 0, ide\r\nhdd_01_speed = 1997_5400rpm\r\n' \
    "$hdc" "$W\\build\\fd13rig\\$l.img" "$ch" $spt $hds $cyl > $O/$l.extra.cfg
  wait86
  powershell -ExecutionPolicy Bypass -Command "& '$W\\tools\\run-86box.ps1' -Seconds $sec -Machine ami286 -Nvr '$W\\build\\m8\\def-nofd.nvr' -RomFiles '$W\\$(cygpath -w $rom)' -RomSha256 '$h' -ExtraCfg (Get-Content -Raw '$W\\build\\fd13rig\\$l.extra.cfg')" 2>&1 | head -2
  local R=build/86box-neat/run
  cp $R/86box.generated.cfg $O/$l.cfg 2>/dev/null; cp $R/86box.cfg $O/$l.saved.cfg 2>/dev/null; cp $R/run.txt $O/$l.run.txt 2>/dev/null; cp $R/shot.png $O/$l.png 2>/dev/null
  local got
  if ! grep -q "exited=False" $O/$l.run.txt 2>/dev/null || ! grep -q "staged=AMIC206.BIN:$h " $O/$l.run.txt; then got=COULD-NOT-RUN
  elif ! python tools/fatput.py get $O/$l.img AUTOEXEC.BAT $O/$l.autoexec >/dev/null 2>&1; then got=COULD-NOT-RUN   # the image itself is unreadable
  elif python tools/fatput.py get $O/$l.img FD13MARK.TXT $O/$l.mark 2>/dev/null && grep -q "^FD13RIG $l" $O/$l.mark; then got=BOOT
  else got=NOBOOT; fi
  # the channel 86Box really used: the config it re-saved on exit must still name the controller and channel given
  if [ $got != COULD-NOT-RUN ] && ! { grep -q "^hdc_1 = $hdc\$" $O/$l.saved.cfg && grep -q "^hdd_01_ide_channel = $ch\$" $O/$l.saved.cfg; }; then got=COULD-NOT-RUN; fi
  local v=PASS
  [ $got = COULD-NOT-RUN ] && { v=COULD-NOT-RUN; cnr=$((cnr + 1)); }
  [ $got != COULD-NOT-RUN ] && [ $got != $want ] && { v=FAIL; fails=$((fails + 1)); }
  echo "$v $l image=$img hdc_1=$hdc channel=$ch expect=$want got=$got" | tee -a $O/summary.txt
}

run S1 FULL ide_isa_2ch 1:0 BOOT     # FD-13: the only disk is on the secondary channel; POST finds it as fixed disk 0 and DOS boots from it
run S2 RED  ide_isa_2ch 1:0 NOBOOT   # the RED: the M17 code never looks at the secondary channel
run P1 FULL ide_isa_2ch 0:0 BOOT     # control: the same disk on the primary channel boots with both images
run P2 RED  ide_isa_2ch 0:0 BOOT
run K1 FULL ide_isa     1:0 NOBOOT   # key control: without the dual-channel controller 86Box gives no secondary channel, so the S1 boot is due to hdc_1 = ide_isa_2ch
echo "fails=$fails could-not-run=$cnr" | tee -a $O/summary.txt
[ $cnr -gt 0 ] && exit 2
[ $fails -gt 0 ] && exit 1
exit 0
