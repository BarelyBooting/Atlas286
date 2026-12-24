; SPDX-License-Identifier: MIT
; Atlas 286 (universal) for the Headland HT12 chipset. UNTESTED: a CPU model only, no board and no emulator. The profile chooses, rom.asm lays out the one
; 64 KB image; there is no code here.
        bits 16
        cpu 286
%include "boards/ht12-untested/profile.inc"
%include "src/core/rom.asm"
%ifdef SYMMAP
[map symbols build/ht12-untested/symbols.map]
%endif
