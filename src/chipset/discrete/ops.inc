; SPDX-License-Identifier: MIT
; Discrete AT logic (IBM 5170) chipset ops (M19, 2026-11-04). Macros only: this file emits no bytes where it is included.
; There is no software-visible chipset register (discrete.asm), so every op is empty except CS_REPORT and CS_RESET_PRE.
; Every chipset dir defines the same ops with the same parameter counts (a missing op or a wrong arity is a NASM error).

; CS_A20_PRE: invoked in kbc_a20 (m9b.asm). No chipset A20 gate here: A20 is the 8042 output port alone.
%macro CS_A20_PRE 0
%endmacro

; CS_MEM_RETRY retry, done: invoked in ext_probe (cmos.asm). No memory relocation to retry: nothing is emitted, ext_probe falls through to its done label.
%macro CS_MEM_RETRY 2
%endmacro

; CS_REPORT: invoked in POST at .privok (post.asm). Prints "Chipset: none" (s_nochip). Uses SI.
%macro CS_REPORT 0
        mov si, s_nochip        ; discrete board, no software-visible chipset registers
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

; CS_QUIET (docs/CHIPSET-EARLY-OP.md): empty here, no byte.
%macro CS_QUIET 0
%endmacro

; CS_RESET_PRE: first in cpu_reset_post (at.asm). F-5170-RSTA20 (2026-12-28): Setup's save came here with A20 closed. The CPU starts at FFFFF0h, which A20 held low
; turns into EFFFF0h, and no record says a 5170 has ROM there (the PB686 reads FFh there, exc.asm). INFERRED, not seen on a 5170: the first instruction would be
; whatever the bus holds. So A20 is opened first, as src/chipset/strapped/ops.inc does; POST closes it again. Uses AX, CX. tests/test_m21_extbus.py row T.
%macro CS_RESET_PRE 0
%ifndef M19_NO_RSTA20           ; tools/m19_changes.json: empty, as before
        mov al, 2
        call kbc_a20
%endif
%endmacro

%define ATLAS_EXTHOLD                 ; at.asm a20_test and cmos.asm ext_probe: drive the data bus before a read-back above 1 MB (F-5170-EXTHOLD); this body only
%define ATLAS_CHIPSET_OPS             ; src/core/rom.asm refuses to build without a chipset ops file
