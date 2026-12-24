; SPDX-License-Identifier: MIT
; Atlas 286 (universal) - board definition: IBM 5170 (PC/AT), discrete AT logic, 64 KB image at F0000h in two 27256-pinout chips (U27 even, U47 odd).
; CANDIDATE, NOT BURNED, never run on a physical 5170 (M19). Every board-specific choice cites its source in boards/ibm5170/profile.inc.
        bits 16
        cpu 286
%include "boards/ibm5170/profile.inc"   ; this board's capability flags, paths and chipset ops (defines and macros only, no bytes)
        db 0xFF, 0xFF           ; image offsets 0000/0001 reserved, as on the pb686: tools/relcheck.balance_lanes may use them as lane pads ("lanes" balance, board.json)
%include "src/core/rom.asm"           ; the shared ordered list of modules (the chipset body comes from the profile)
%ifdef SYMMAP
[map symbols build/ibm5170/symbols.map]
%endif
