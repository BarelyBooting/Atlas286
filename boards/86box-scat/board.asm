; SPDX-License-Identifier: MIT
; Atlas 286 (universal) - board definition: 86Box SCAT (senorscat286 slot), 64 KB image at F0000h.
; Own code, written from the C&T data book and public AT conventions (D2). File offset == offset in segment F000.
; M2: services first (they fill from offset 0), then POST padded up to the reset entry at E05B.
        bits 16
        cpu 286
%include "boards/86box-scat/profile.inc"   ; this board's capability flags, paths and chipset ops (defines and macros only, no bytes)
%include "src/core/rom.asm"           ; the shared ordered list of modules (the chipset body comes from the profile)
%ifdef SYMMAP
[map symbols build/86box-scat/symbols.map]
%endif
