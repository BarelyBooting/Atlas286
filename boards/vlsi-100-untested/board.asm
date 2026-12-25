; SPDX-License-Identifier: MIT
; Atlas 286 (universal) for the VLSI VL82C100, VL82C101B, VL82C102A, VL82C103A, VL82C104. UNTESTED on any board. The profile chooses,
; rom.asm lays out the one 64 KB image, for two 27256-type chips (low/even, high/odd); there is no code here.
        bits 16
        cpu 286
%include "boards/vlsi-100-untested/profile.inc"
        db 0xFF, 0xFF           ; image offsets 0000/0001 reserved, as on the ibm5170: tools/relcheck.balance_lanes may use them as lane pads ("lanes" balance, board.json)
%include "src/core/rom.asm"
%ifdef SYMMAP
[map symbols build/vlsi-100-untested/symbols.map]
%endif
