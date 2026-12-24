; SPDX-License-Identifier: MIT
; Atlas 286 (universal) for the VLSI TOPCAT 286 chipset. UNTESTED: a CPU model only, no board and no emulator. The profile chooses, rom.asm lays out the one
; 64 KB image; there is no code here.
        bits 16
        cpu 286
%include "boards/topcat-untested/profile.inc"
%include "src/core/rom.asm"
%ifdef SYMMAP
[map symbols build/topcat-untested/symbols.map]
%endif
