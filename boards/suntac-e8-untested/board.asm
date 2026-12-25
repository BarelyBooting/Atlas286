; SPDX-License-Identifier: MIT
; Atlas 286 (universal) for Suntac ST62C00x / ST62BC00x boards with the EMS port at E8h. UNTESTED: a CPU model only, no board. One 64 KB image at F0000h, for two 27256
; chips: low (even) byte in ROM1 (IC23), high (odd) byte in ROM3 (IC33) (manual p. 2, p. 4, p. 16). There is no code here.
        bits 16
        cpu 286
%include "boards/suntac-e8-untested/profile.inc"
        db 0xFF, 0xFF           ; image offsets 0000/0001 reserved, as on the ibm5170: lane pads for the "lanes" balance (board.json)
%include "src/core/rom.asm"
%ifdef SYMMAP
[map symbols build/suntac-e8-untested/symbols.map]
%endif
