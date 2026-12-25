; SPDX-License-Identifier: MIT
; Atlas 286 (universal) for the VLSI VL82C201, VL82C202, VL82C203, VL82C204. UNTESTED on any board. The profile chooses,
; rom.asm lays out the one 64 KB image, for two 27256-type chips (low/even, high/odd); there is no code here.
        bits 16
        cpu 286
%include "boards/vlsi-200-untested/profile.inc"
        db 0xFF, 0xFF           ; image offsets 0000/0001 reserved, as on the ibm5170: tools/relcheck.balance_lanes may use them as lane pads ("lanes" balance, board.json)
%include "src/core/rom.asm"
%ifdef SYMMAP
[map symbols build/vlsi-200-untested/symbols.map]
%endif
