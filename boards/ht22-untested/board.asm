; SPDX-License-Identifier: MIT
; Atlas 286 (universal) for the Headland HT22 chipset. UNTESTED: a CPU model only, no board and no emulator. The profile chooses, rom.asm lays out the one
; 64 KB image, for two 27256-type chips (low/even, high/odd); there is no code here.
        bits 16
        cpu 286
%include "boards/ht22-untested/profile.inc"
        db 0xFF, 0xFF           ; image offsets 0000/0001 reserved, as on the ibm5170: tools/relcheck.balance_lanes may use them as lane pads ("lanes" balance, board.json)
%include "src/core/rom.asm"
%ifdef SYMMAP
[map symbols build/ht22-untested/symbols.map]
%endif
