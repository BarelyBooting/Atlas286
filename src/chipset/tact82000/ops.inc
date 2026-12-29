; SPDX-License-Identifier: MIT
; PB686 (TI TACT82000) chipset ops (M16 K0a). Macros only: this file emits no bytes where it is included.
; The TACT parts have no software-visible register (tact82000.asm), so every op is empty: the call site assembles to nothing, as the absent board-name branch did.
; Every chipset dir defines the same ops with the same parameter counts (a missing op or a wrong arity is a NASM error).

; CS_A20_PRE: invoked in kbc_a20 (m9b.asm). No chipset A20 gate here.
%macro CS_A20_PRE 0
%endmacro

; CS_MEM_RETRY retry, done: invoked in ext_probe (cmos.asm). No memory relocation to retry: nothing is emitted, ext_probe falls through to its done label.
%macro CS_MEM_RETRY 2
%endmacro

; CS_REPORT: invoked in POST at .privok (post.asm). Prints "Chipset: TI TACT82000" (s_nochip, from ATLAS_CHIPSET_FIXED). Uses SI.
%macro CS_REPORT 0
        mov si, s_nochip        ; no software-visible chipset registers: the name is the board profile's
        call puts
%endmacro

; CS_READBACK_RESTORE / CS_READBACK_SAVE: invoked in base_init (post.asm). No read-back is kept at 0:0600 here: nothing to save or restore.
%macro CS_READBACK_RESTORE 0
%endmacro
%macro CS_READBACK_SAVE 0
%endmacro

; CS_EARLY: invoked first in POST (entry, post.asm), before any RAM access, on EVERY pass through the reset entry: power-on, warm start, and the resumes
; after a CPU reset (CMOS 0Fh), where RAM holds a running program. Contract: docs/CHIPSET-EARLY-OP.md. Empty: nothing to program.
%macro CS_EARLY 0
%endmacro

; CS_SIZE: invoked once on a cold start (post.asm .cold), after chipset_init and before ext_probe; never on a resume or a warm start. Contract:
; docs/CHIPSET-EARLY-OP.md. Empty: nothing to program.
%macro CS_SIZE 0
%endmacro

; CS_QUIET and CS_RESET_PRE (docs/CHIPSET-EARLY-OP.md): empty here, no byte.
%macro CS_QUIET 0
%endmacro
%macro CS_RESET_PRE 0
%endmacro

%define ATLAS_CHIPSET_OPS             ; src/core/rom.asm refuses to build without a chipset ops file
