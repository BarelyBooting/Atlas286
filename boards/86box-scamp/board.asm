; SPDX-License-Identifier: MIT
; Atlas 286 (universal) for the VLSI SCAMP in 86Box, machine pc7286. The profile chooses, rom.asm lays out the one 64 KB image; there is no code here.
        bits 16
        cpu 286
%include "boards/86box-scamp/profile.inc"
%include "src/core/rom.asm"
%ifdef SYMMAP
[map symbols build/86box-scamp/symbols.map]
%endif
