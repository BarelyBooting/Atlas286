; SPDX-License-Identifier: MIT
; Atlas 286 (universal) for Suntac ST62C00x / ST62BC00x boards with the EMS port at 98h. UNTESTED: a CPU model only, no board. One 64 KB image at F0000h, for two 27256
; chips in ROM1 and ROM3 (manual p. 16). Which of the two is even is not in the documents held. There is no code here.
        bits 16
        cpu 286
%include "boards/suntac-98-untested/profile.inc"
        db 0xFF, 0xFF           ; image offsets 0000/0001 reserved, as on the ibm5170: lane pads for the "lanes" balance (board.json)
%include "src/core/rom.asm"
%ifdef SYMMAP
[map symbols build/suntac-98-untested/symbols.map]
%endif
