; SPDX-License-Identifier: MIT
; Atlas 286 (universal) - board definition: Packard Bell PB686 (TI TACT82000 set), 64 KB image at F0000h.
; CANDIDATE, NOT BURNED. Every board-specific choice cites its source in docs/M5.md "PB686 burn-readiness".
        bits 16
        cpu 286
%include "boards/pb686/profile.inc"   ; M16 K0a: this board's capability flags, paths and chipset ops (defines and macros only, no bytes)
        db 0xFF, 0xFF           ; M11: image offsets 0000/0001 are reserved, nothing uses them. tools/build.py ("lanes" balance) patches its low-half pad bytes at 7FFC/7FFD
                                ; and, once the code has grown over them (it has, with the Setup help text), here instead.
%include "src/core/rom.asm"           ; M16 K0a: the shared ordered list of modules (the chipset body comes from the profile)
%ifdef SYMMAP
[map symbols build/pb686/symbols.map]
%endif
