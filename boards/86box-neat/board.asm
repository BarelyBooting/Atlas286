; SPDX-License-Identifier: MIT
; Atlas 286 (universal) - board definition: 86Box NEAT (ami286 slot), 64 KB image at F0000h.
; Own code, written from the kb notes and public AT conventions (D2). File offset == offset in segment F000.
; M2: services first (they fill from offset 0), then POST padded up to the reset entry at E05B.
        bits 16
        cpu 286
%include "boards/86box-neat/profile.inc"   ; M16 K0a: this board's capability flags, paths and chipset ops (defines and macros only, no bytes)
%include "src/core/rom.asm"           ; M16 K0a: the shared ordered list of modules (the chipset body comes from the profile)
%ifdef SYMMAP
[map symbols build/86box-neat/symbols.map]
%endif
