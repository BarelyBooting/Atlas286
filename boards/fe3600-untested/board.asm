; SPDX-License-Identifier: MIT
; Atlas 286 (universal) for the Western Digital FE3600 chipset. UNTESTED: a CPU model only, no board and no emulator. The profile chooses, rom.asm lays out the one
; 64 KB image; there is no code here.
        bits 16
        cpu 286
%include "boards/fe3600-untested/profile.inc"
%include "src/core/rom.asm"
%ifdef SYMMAP
[map symbols build/fe3600-untested/symbols.map]
%endif
