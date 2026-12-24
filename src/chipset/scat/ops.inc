; SPDX-License-Identifier: MIT
; C&T SCAT (82C235) chipset ops. Macros only: this file emits no bytes where it is included. Page numbers: C&T 82C235 data book, revision 1.1, October 30, 1989.
; Every chipset dir defines the same ops with the same parameter counts (a missing op or a wrong arity is a NASM error).
; Rules for this file: only %ifdef / %ifndef / %if / %elif / %else / %endif (tools/safehw_scan.py follows no others), and no %% labels.

; SCAT index, value: index to 22h, then the value to 23h (p. 63: the data access follows the index write; no unlock step). Uses AL.
%macro SCAT 2
        mov al, %1
        out 0x22, al
        jmp short $+2
        mov al, %2
        out 0x23, al
        jmp short $+2
%endmacro

; CS_A20_PRE: invoked in kbc_a20 (m9b.asm). A20 is the 8042 output; the chip combines it with its own port 92h bit 1 (pp. 38, 78), which Atlas never sets.
%macro CS_A20_PRE 0
%endmacro

; CS_MEM_RETRY retry, done: invoked in ext_probe (cmos.asm). CS_SIZE already chose the layout with 384 KB above 1 MB: nothing to retry.
%macro CS_MEM_RETRY 2
%endmacro

; CS_REPORT: invoked in POST at .privok (post.asm), DS = CS. Prints the chip revision (40h) and the memory layout code (4Dh bits 3-0). Uses AX, SI.
%macro CS_REPORT 0
        call scat_report
%endmacro

; CS_READBACK_RESTORE / CS_READBACK_SAVE: invoked in base_init (post.asm). Nothing is kept in RAM: CS_REPORT reads the chip itself.
%macro CS_READBACK_RESTORE 0
%endmacro
%macro CS_READBACK_SAVE 0
%endmacro

; CS_EARLY: invoked first in POST (entry, post.asm), before any RAM access, on EVERY pass through the reset entry: power-on, warm start, and the resumes
; after a CPU reset (CMOS 0Fh), where RAM holds a running program. Contract: docs/CHIPSET-EARLY-OP.md. Empty: after power-on the chip already answers for one
; 512 KB bank at one wait state (p. 74), and POST masks NMI before it touches RAM on that path. NOT enough for a board wired for encoded RAS lines (pp. 40, 41).
%macro CS_EARLY 0
%endmacro

; CS_SIZE: invoked once on a cold start (post.asm .cold), after chipset_init and before ext_probe; never on a resume or a warm start. Contract: docs/CHIPSET-EARLY-OP.md.
; Finds the fitted DRAM banks and programs the layout.
%macro CS_SIZE 0
        call scat_size
%endmacro

%define ATLAS_CHIPSET_OPS             ; src/core/rom.asm refuses to build without a chipset ops file
